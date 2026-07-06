"""Concierge eval harness: golden queries -> trajectory checks + LLM-as-judge.

Two layers per case (architecture.md §10):
1. Deterministic trajectory assertions — `expected_tools` must all be called
   (any order), `forbidden_tools` must not be. Catches wrong tool routing and
   skill-trigger failures without any judge variance.
2. Vertex AI Eval Service LLM-as-judge (FINAL_RESPONSE_QUALITY) over the
   final responses, judged against each case's reference description.

Driven through the vertexai SDK directly rather than `agents-cli eval`: the
CLI's current release requires google-cloud-aiplatform>=1.155, whose litellm
band conflicts with ADK 1.x's pin (the same conflict family that rules out
ADK 2.x here — see AGENTS.md). Same eval service, same metrics, same dataset.

Run:  uv run --extra eval python tests/eval/run_eval.py [--skip-judge]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parents[2] / ".env")

from google.adk.runners import Runner  # noqa: E402
from google.adk.sessions import InMemorySessionService  # noqa: E402
from google.genai import types as genai_types  # noqa: E402

from newsboard.config import Settings  # noqa: E402
from newsboard.serve.concierge import build_concierge  # noqa: E402

DATASET = Path(__file__).parent / "datasets" / "concierge.json"
ARTIFACT = Path(__file__).parents[2] / "artifacts" / "eval_results.json"
JUDGE_THRESHOLD = 0.7  # FINAL_RESPONSE_QUALITY is normalized 0-1


async def run_case(runner: Runner, case: dict) -> dict:
    session_id = f"eval-{uuid.uuid4().hex[:8]}"
    await runner.session_service.create_session(
        app_name="eval", user_id="eval", session_id=session_id
    )
    calls: list[dict] = []  # every tool call with its args
    dashboard_statuses: list[str] = []  # status of each render_dashboard response
    final_text = ""
    async for event in runner.run_async(
        user_id="eval",
        session_id=session_id,
        new_message=genai_types.Content(
            role="user", parts=[genai_types.Part.from_text(text=case["prompt"]["parts"][0]["text"])]
        ),
    ):
        calls += [{"name": c.name, "args": dict(c.args or {})} for c in event.get_function_calls()]
        for r in event.get_function_responses():
            if r.name == "render_dashboard" and isinstance(r.response, dict):
                dashboard_statuses.append(r.response.get("status", "?"))
        if event.is_final_response() and event.content and event.content.parts:
            final_text = "".join(p.text or "" for p in event.content.parts)

    expected = set(case.get("expected_tools", []))
    forbidden = set(case.get("forbidden_tools", []))
    called = {c["name"] for c in calls}
    # Three trajectory layers: tool routing, argument correctness (a case can
    # pin args a tool must have been called with — catches "ranked everything
    # instead of the filtered population"), and dashboard render success.
    args_ok = all(
        any(c["name"] == tool and want.items() <= c["args"].items() for c in calls)
        for tool, want in case.get("expected_call_args", {}).items()
    )
    dashboard_ok = "render_dashboard" not in expected or "rendered" in dashboard_statuses
    trajectory_ok = expected <= called and not (forbidden & called) and args_ok and dashboard_ok
    return {
        "id": case["eval_case_id"],
        "prompt": case["prompt"]["parts"][0]["text"],
        "response": final_text,
        "reference": case.get("reference", {}).get("response", {}).get("parts", [{}])[0].get("text", ""),
        "calls": calls,
        "tools_called": sorted(called),
        "missing_tools": sorted(expected - called),
        "forbidden_called": sorted(forbidden & called),
        "args_ok": args_ok,
        "dashboard_statuses": dashboard_statuses,
        "trajectory_ok": trajectory_ok,
    }


_JUDGE_TEMPLATE = """You grade an AI newsboard assistant's TEXT reply.
Context: when the assistant builds a dashboard/chart, it renders separately on
the user's screen — the reply below is only the accompanying text and is NOT
supposed to contain the chart or every data value.

User asked: {prompt}

Expected behavior of the text reply: {reference}

Actual text reply: {response}

Score how well the actual reply fulfills the expected behavior:
1.0 = fully satisfies it (tone/wording may differ), 0.5 = partially,
0.0 = misses it or violates it (e.g. invents data, recites the whole table).
Respond with JSON: {{"score": <0.0-1.0>, "explanation": "<one sentence>"}}"""


def judge(results: list[dict], project: str) -> list[float | None]:
    """LLM-as-judge via the Vertex AI Eval Service, with our own rubric —
    the prebuilt FINAL_RESPONSE_QUALITY metric grades chart-accompanying
    replies erratically (it expects the full answer in the text)."""
    import pandas as pd
    import vertexai
    from vertexai import types as vtypes

    client = vertexai.Client(project=project, location="us-central1")
    df = pd.DataFrame(
        {
            "prompt": [r["prompt"] for r in results],
            "reference": [r["reference"] for r in results],
            "response": [r["response"] or "(no final text)" for r in results],
        }
    )
    metric = vtypes.LLMMetric(
        name="expected_behavior_adherence",
        prompt_template=_JUDGE_TEMPLATE,
    )
    result = client.evals.evaluate(
        dataset=vtypes.EvaluationDataset(eval_dataset_df=df),
        metrics=[metric],
    )
    scores: list[float | None] = [None] * len(results)
    for case_result in result.eval_case_results or []:
        idx = case_result.eval_case_index
        for m in case_result.response_candidate_results or []:
            for metric_result in (m.metric_results or {}).values():
                scores[idx] = metric_result.score
    return scores


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-judge", action="store_true",
                        help="trajectory checks only (no Vertex eval calls)")
    parser.add_argument("--only", metavar="CASE_ID",
                        help="run a single case (cheap re-check after a dataset tweak)")
    args = parser.parse_args()

    cases = json.loads(DATASET.read_text())["eval_cases"]
    if args.only:
        cases = [c for c in cases if c["eval_case_id"] == args.only]
        if not cases:
            print(f"no case '{args.only}'"); return 2
    settings = Settings.from_env()
    runner = Runner(
        agent=build_concierge(settings),
        app_name="eval",
        session_service=InMemorySessionService(),
    )

    results = []
    for i, case in enumerate(cases, 1):
        print(f"[{i}/{len(cases)}] {case['eval_case_id']} ...", flush=True)
        results.append(await run_case(runner, case))

    scores = [None] * len(results)
    if not args.skip_judge:
        print("judging final responses (Vertex AI Eval Service)...", flush=True)
        scores = judge(results, settings.project)

    failed = 0
    print(f"\n{'case':38} {'trajectory':10} judge")
    for r, score in zip(results, scores):
        traj = "ok" if r["trajectory_ok"] else "FAIL"
        judged = "-" if score is None else f"{score:.1f}"
        bad = not r["trajectory_ok"] or (score is not None and score < JUDGE_THRESHOLD)
        failed += bad
        print(f"{r['id']:38} {traj:10} {judged}{'   <-- FAIL' if bad else ''}")
        if r["missing_tools"]:
            print(f"    missing tools: {r['missing_tools']}")
        if r["forbidden_called"]:
            print(f"    forbidden tools called: {r['forbidden_called']}")
        if not r["args_ok"]:
            print(f"    expected call args not satisfied; calls: {r['calls']}")
        if "error" in r["dashboard_statuses"] or (
            r["dashboard_statuses"] and "rendered" not in r["dashboard_statuses"]
        ):
            print(f"    dashboard statuses: {r['dashboard_statuses']}")

    artifact = ARTIFACT.with_name("eval_results_partial.json") if args.only else ARTIFACT
    artifact.parent.mkdir(exist_ok=True)
    artifact.write_text(json.dumps(
        [r | {"judge_score": s} for r, s in zip(results, scores)], indent=2
    ))
    print(f"\n{len(results) - failed}/{len(results)} cases passed"
          f" — full transcripts in {artifact}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
