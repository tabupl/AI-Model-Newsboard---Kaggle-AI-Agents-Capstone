"""The interactive concierge agent (architecture.md §7).

Answers NL queries over the newsboard via the MCP read tools and renders
comparison dashboards through the tool-as-template `render_dashboard` — the
LLM picks what to show; deterministic code builds and validates the UI JSON.
The agent is read-only by construction in every mode: its MCP toolset is
filtered to read tools, and render_dashboard only reads.
"""

from __future__ import annotations

import os
import re

from pathlib import Path

from google.adk.agents import Agent
from google.adk.skills import load_skill_from_dir
from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from google.adk.tools.skill_toolset import SkillToolset
from mcp import StdioServerParameters

from newsboard.config import Mode, Settings
from newsboard.registry import BENCHMARK_ORDER
from newsboard.serve import templates
from newsboard.store import Store

# The key app.py scans tool responses for; everything under it is validated
# A2UI JSON ready to stream to the renderer.
A2UI_MESSAGES_KEY = "a2ui_messages"

READ_TOOL_FILTER = [
    "list_models",
    "get_model",
    "compare_models",
    "get_price_history",
    "get_community_pulse",
    "whats_new",
    "list_benchmarks",
]


def _concierge_model(mode: Mode) -> str:
    if override := os.environ.get("NEWSBOARD_CONCIERGE_MODEL"):
        return override
    # Demo runs the cheap model (cost containment, §8); personal gets the
    # stronger tier.
    return "gemini-3.5-flash" if mode == Mode.DEMO else "gemini-3.1-pro-preview"


def _mcp_read_toolset(settings: Settings) -> McpToolset:
    import sys

    env = {
        **os.environ,
        "NEWSBOARD_MODE": settings.mode.value,
        "NEWSBOARD_DB": settings.database,
        "GOOGLE_CLOUD_PROJECT": settings.project,
    }
    return McpToolset(
        connection_params=StdioConnectionParams(
            server_params=StdioServerParameters(
                command=sys.executable,
                args=["-m", "newsboard.mcp_server.cli"],
                env=env,
            ),
            timeout=60,
        ),
        tool_filter=READ_TOOL_FILTER,
    )


def make_render_dashboard(store: Store):
    """Bind the dashboard tool to a read-only store view."""

    def render_dashboard(
        template: str,
        title: str,
        model_ids: list[str],
        benchmark_ids: list[str],
        x_metric: str,
        y_metric: str,
        open_weights_only: bool,
        released_after: str,
    ) -> dict:
        """Render an interactive dashboard for the user. Choose the template:

        - "comparison_table": models x metrics matrix. Needs model_ids (2-8);
          benchmark_ids optional ([] = all benchmarks any model has).
        - "scatter": one point per model. Needs model_ids (or [] for all
          models with data), x_metric and y_metric — each is a benchmark id
          or "prompt_price" / "completion_price".
        - "bar": single-metric ranking. Needs y_metric (benchmark id or
          "prompt_price") and model_ids (or [] = top 12 by that metric).
        - "timeline": price history over time. Needs model_ids (1-5).
        - "model_card": single-model detail. Needs model_ids with exactly 1.

        When model_ids is [] and the user constrained the population
        ("open-weight models", "models from the last 3 months"), set
        open_weights_only=true and/or released_after="YYYY-MM-DD" — they
        filter the candidate pool. Both are ignored when model_ids is given.

        Pass "" for unused string params, [] for unused list params, and
        false/"" for unused filters. Returns status and the row/point count;
        the dashboard itself is streamed to the user's screen automatically.
        After calling, give a 1-2 sentence takeaway — do not repeat the
        table contents in text.
        """
        try:
            title = re.sub(r"^[\s#]+", "", title).strip()  # models love md headings
            return _render(store, template, title, model_ids, benchmark_ids,
                           x_metric, y_metric, open_weights_only, released_after)
        except Exception as exc:
            return {"status": "error", "message": str(exc)[:300]}

    return render_dashboard


def _metric_value(model: dict, metric: str):
    pricing = model.get("current_pricing") or {}
    if metric == "prompt_price":
        return pricing.get("prompt_usd_mtok")
    if metric == "completion_price":
        return pricing.get("completion_usd_mtok")
    entry = (model.get("latest_scores") or {}).get(metric)
    return entry.get("value") if entry else None


def _metric_label(metric: str) -> str:
    return {
        "prompt_price": "USD / M prompt tokens",
        "completion_price": "USD / M completion tokens",
    }.get(metric, metric)


def _resolve_models(store: Store, model_ids: list[str]) -> tuple[list[dict], list[str]]:
    resolved, missing = [], []
    for mid in model_ids:
        model = store.get_model(mid)
        (resolved if model else missing).append(model or mid)
    return resolved, missing


def _model_pool(store: Store, model_ids: list[str],
                open_weights_only: bool, released_after: str) -> list[dict]:
    """Candidate models for pool templates (scatter/bar): explicit ids win;
    otherwise all models, narrowed by the population filters. Same semantics
    as the MCP list_models filters — unknown release dates are excluded when
    a date filter is active."""
    if model_ids:
        return _resolve_models(store, model_ids)[0]
    models = store.all_models()
    if open_weights_only:
        models = [m for m in models if m.get("open_weights")]
    if released_after:
        models = [m for m in models if (m.get("release_date") or "") > released_after]
    return models


def _excluded_names(dropped: list[dict], cap: int = 6) -> list[str]:
    """Pool models silently dropped for a missing metric, newest first.
    Surfaced in the tool result so the agent can disclose the gap — a chart
    that quietly omits famous models reads as wrong, not as incomplete."""
    dropped = sorted(dropped, key=lambda m: m.get("release_date") or "", reverse=True)
    return [m.get("display_name") or m["id"] for m in dropped[:cap]]


def _render(store, template, title, model_ids, benchmark_ids, x_metric, y_metric,
            open_weights_only: bool = False, released_after: str = "") -> dict:
    registry = {b["id"]: b for b in store.list_benchmarks()}

    if template == "comparison_table":
        models, missing = _resolve_models(store, model_ids)
        if len(models) < 2:
            return {"status": "error", "message": f"need >=2 resolvable models; unknown: {missing}"}
        bids = benchmark_ids or sorted(
            {b for m in models for b in (m.get("latest_scores") or {})},
            key=lambda b: BENCHMARK_ORDER.index(b) if b in BENCHMARK_ORDER else 99,
        )
        rows = [
            {
                "id": m["id"],
                "display_name": m.get("display_name"),
                "prompt_usd_mtok": (m.get("current_pricing") or {}).get("prompt_usd_mtok"),
                "completion_usd_mtok": (m.get("current_pricing") or {}).get("completion_usd_mtok"),
                "scores": {b: _metric_value(m, b) for b in bids},
            }
            for m in models
        ]
        benches = [
            {"id": b, "name": registry.get(b, {}).get("name", b),
             "unit": registry.get(b, {}).get("unit")}
            for b in bids
        ]
        messages = templates.comparison_table(title, benches, rows)
        return {"status": "rendered", "rows": len(rows), "not_found": missing,
                A2UI_MESSAGES_KEY: messages}

    if template == "scatter":
        models = _model_pool(store, model_ids, open_weights_only, released_after)
        points, dropped = [], []
        for m in models:
            x, y = _metric_value(m, x_metric), _metric_value(m, y_metric)
            if x is not None and y is not None:
                points.append({"x": x, "y": y, "label": m.get("display_name") or m["id"]})
            else:
                dropped.append(m)
        if not points:
            return {"status": "error", "message": "no models have both metrics"}
        messages = templates.scatter(
            title, points, _metric_label(x_metric), _metric_label(y_metric)
        )
        result = {"status": "rendered", "points": len(points), A2UI_MESSAGES_KEY: messages}
        if dropped:
            result["excluded_missing_metric"] = _excluded_names(dropped)
        return result

    if template == "bar":
        models = _model_pool(store, model_ids, open_weights_only, released_after)
        dropped = [m for m in models if _metric_value(m, y_metric) is None]
        bars = sorted(
            (
                {"label": m.get("display_name") or m["id"], "value": v}
                for m in models
                if (v := _metric_value(m, y_metric)) is not None
            ),
            key=lambda b: b["value"],
            reverse=y_metric not in ("prompt_price", "completion_price"),
        )[:12]
        if not bars:
            return {"status": "error", "message": f"no models have metric '{y_metric}'"}
        messages = templates.bar(title, bars, registry.get(y_metric, {}).get("unit"))
        result = {"status": "rendered", "bars": len(bars), A2UI_MESSAGES_KEY: messages}
        if dropped:
            result["excluded_missing_metric"] = _excluded_names(dropped)
        return result

    if template == "timeline":
        models, missing = _resolve_models(store, model_ids)
        series = []
        for m in models[:5]:
            history = store.get_price_history(m["id"])
            pts = [
                {"x": h["as_of"], "y": h.get("prompt_usd_mtok")}
                for h in history
                if h.get("prompt_usd_mtok") is not None
            ]
            if pts:
                series.append({"name": m.get("display_name") or m["id"], "points": pts})
        if not series:
            return {"status": "error", "message": "no price history for these models"}
        messages = templates.timeline(title, series, "USD / M prompt tokens")
        return {"status": "rendered", "series": len(series), A2UI_MESSAGES_KEY: messages}

    if template == "model_card":
        models, missing = _resolve_models(store, model_ids)
        if not models:
            return {"status": "error", "message": f"unknown model: {missing}"}
        messages = templates.model_card(models[0])
        return {"status": "rendered", A2UI_MESSAGES_KEY: messages}

    return {"status": "error", "message": f"unknown template '{template}'"}


_INSTRUCTION = """You are the Newsboard concierge — an expert guide to a live database of AI
model releases, benchmark scores, API pricing, and community sentiment.

Data access: only through your tools. Model ids are "org/model" slugs; display
names and aliases also resolve. Prices are USD per million tokens. When
filtering or comparing by benchmark, call list_benchmarks first if you are not
certain of the benchmark id — only registry ids exist.

Dashboards: whenever the user asks to compare, rank, or explore models — or
whenever a table/chart would answer better than prose — call render_dashboard.
It draws on the user's screen automatically. Unless the template choice is
completely obvious, load the "authoring-dashboards" skill first — it holds
the template decision table and metric naming rules. After rendering, reply
with a 1-2 sentence insight (the interesting takeaway, not a restatement of
the data).

Honesty: if data is missing (no score recorded, model unknown), say so plainly.
Never invent numbers. Community sentiment reflects public discussion, not fact.
When render_dashboard reports "excluded_missing_metric", tell the user which
notable models the chart omits and why (no published score for that metric
yet) — a silently incomplete chart misleads. Offer a better-covered metric
when one exists (e.g. apex-agents or aa-coding-index for very new models).

Keep text answers concise. Today's data was ingested by the daily pipeline;
whats_new shows the latest digest."""


def build_concierge(settings: Settings, store: Store | None = None) -> Agent:
    store = store or Store(settings)
    # Dashboard know-how ships as a versioned Agent Skill, not system-prompt
    # sprawl ("MCP is reach, Skills are know-how" — architecture.md §9).
    skills = SkillToolset(
        skills=[load_skill_from_dir(str(Path(__file__).parent / "skills" / "authoring-dashboards"))]
    )
    return Agent(
        name="newsboard_concierge",
        model=_concierge_model(settings.mode),
        description="Conversational guide to the AI-model newsboard.",
        instruction=_INSTRUCTION,
        tools=[_mcp_read_toolset(settings), make_render_dashboard(store), skills],
    )
