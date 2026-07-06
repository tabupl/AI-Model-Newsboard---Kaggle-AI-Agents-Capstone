"""`newsboard-ingest` entrypoint — run the daily ingestion pipeline once.

This is the Cloud Run job's process (architecture.md §2): build the agent
graph, run it to completion against the target database, record an
ingestion_runs document (pipeline observability), exit non-zero on total
failure so the job retries.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from datetime import datetime, timezone

from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types as genai_types

from newsboard.config import Mode, Settings
from newsboard.pipeline.agents import build_pipeline
from newsboard.store import Store
from newsboard.telemetry import setup_cloud_trace

APP_NAME = "newsboard_ingest"


def _initial_state(run_date: str, since_days: int) -> dict:
    # Every {placeholder} used in an agent instruction must exist in state
    # before that agent runs; a failed upstream step leaves the default.
    return {
        "run_date": run_date,
        "since_days": str(since_days),
        "hf_list_json": "[]",
        "hf_picks": "",
        "hf_details_json": "[]",
        "hf_candidates": "",
        "openrouter_new": "[]",
        "price_updates": "0",
        "arxiv_raw_json": "[]",
        "arxiv_papers": "",
        "join_proposals": "[]",
        "pulse_targets": "[]",
        "known_model_ids": "[]",
        "curator_report": "",
        "pulse_report": "",
    }


async def _run(settings: Settings, since_days: int) -> None:
    store = Store(settings)
    run_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    run_id = f"ingest-{run_date}"
    started = time.monotonic()

    session_service = InMemorySessionService()
    await session_service.create_session(
        app_name=APP_NAME,
        user_id="pipeline",
        session_id=run_id,
        state=_initial_state(run_date, since_days),
    )
    runner = Runner(
        agent=build_pipeline(settings, store),
        app_name=APP_NAME,
        session_service=session_service,
    )

    print(f"Ingestion {run_id} -> database '{settings.database}'")
    async for event in runner.run_async(
        user_id="pipeline",
        session_id=run_id,
        new_message=genai_types.Content(
            role="user",
            parts=[genai_types.Part.from_text(text=f"Run the daily ingestion for {run_date}.")],
        ),
    ):
        for call in event.get_function_calls():
            print(f"  [{event.author}] tool: {call.name}")
        if event.is_final_response() and event.content and event.content.parts:
            text = (event.content.parts[0].text or "").strip()
            if text:
                print(f"[{event.author}] {text[:400]}")

    session = await session_service.get_session(
        app_name=APP_NAME, user_id="pipeline", session_id=run_id
    )
    state = session.state
    errors = {k: v for k, v in state.items() if k.endswith("_error")}
    payload = {
        "kind": "ingest",
        "date": run_date,
        "since_days": since_days,
        "duration_s": round(time.monotonic() - started, 1),
        "price_updates": int(state.get("price_updates") or 0),
        "curator_report": str(state.get("curator_report"))[:2000],
        "pulse_report": str(state.get("pulse_report"))[:2000],
        "errors": errors,
    }
    store.record_ingestion_run(run_id, payload)
    print(f"\nDone in {payload['duration_s']}s; errors: {list(errors) or 'none'}")
    print(json.dumps({k: payload[k] for k in ("price_updates", "errors")}, default=str))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the newsboard ingestion pipeline")
    parser.add_argument("--database", default=None,
                        help="Firestore database (default: mode-derived live db)")
    parser.add_argument("--since-days", type=int, default=2,
                        help="Lookback window for new releases/papers")
    args = parser.parse_args()

    base = Settings.from_env()
    settings = Settings(
        mode=Mode.PIPELINE,
        project=base.project,
        database=args.database or base.database,
    )
    if setup_cloud_trace(settings.project):
        print("Cloud Trace export: on")
    asyncio.run(_run(settings, args.since_days))


if __name__ == "__main__":
    main()
