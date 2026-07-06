"""Artificial Analysis v2 API → named benchmark scores.

Free-tier endpoint (auth: `x-api-key`): GET /api/v2/language/models/free
returns {"data": [{id, name, slug, release_date, model_creator{...},
evaluations{...}, price_1m_*...}]}. Attribution required (data/seed/aa/README).

Two consumption paths share this module's mapping:
- seed: the vendored data/seed/aa/language_models.json snapshot, so the
  keyless judge path reproduces our exact data without an AA account;
- pipeline: a live fetch when AA_API_KEY is set (step skips gracefully
  otherwise) — AA publishes frontier-model evals within days of release,
  weeks before leaderboard collations catch up.

Only evaluations that correspond 1:1 to registry benchmarks are mapped.
AA's terminalbench_v2_1 is deliberately NOT folded into terminal-bench-2:
different harness version — the closed registry exists precisely to keep a
column's numbers comparable. Pricing is ignored (OpenRouter is the pricing
spine; two sources fighting over current_pricing helps nobody).

Free-tier reality (verified 2026-07-06): the response carries only the three
composite indices; gpqa_diamond/hle appear on paid tiers — the mapping picks
them up with zero code change if the key is ever upgraded.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx

from newsboard.registry import BENCHMARKS
from newsboard.schemas import Score

AA_API = "https://artificialanalysis.ai/api/v2/language/models/free"
SNAPSHOT = Path(__file__).resolve().parents[3] / "data" / "seed" / "aa" / "language_models.json"

EVAL_TO_BENCHMARK = {
    "gpqa_diamond": "gpqa-diamond",
    "hle": "hle",
    "artificial_analysis_intelligence_index": "aa-intelligence-index",
    "artificial_analysis_coding_index": "aa-coding-index",
    "artificial_analysis_agentic_index": "aa-agentic-index",
}

_UNITS = {b.id: b.unit for b in BENCHMARKS}


def fetch_models(api_key: str | None = None) -> list[dict]:
    key = api_key or os.environ.get("AA_API_KEY")
    if not key:
        raise RuntimeError("AA_API_KEY not set")
    resp = httpx.get(AA_API, headers={"x-api-key": key}, timeout=60)
    resp.raise_for_status()
    return resp.json()["data"]


def load_snapshot(path: Path = SNAPSHOT) -> list[dict]:
    return json.loads(path.read_text())["data"]


def _fraction_keys(models: list[dict]) -> set[str]:
    """Percent-unit evaluations whose values arrive as 0-1 fractions —
    detected per key across the whole payload, never per row."""
    fractions = set()
    for key, benchmark_id in EVAL_TO_BENCHMARK.items():
        if _UNITS.get(benchmark_id) != "percent":
            continue
        values = [
            v for m in models
            if isinstance(v := (m.get("evaluations") or {}).get(key), (int, float))
        ]
        if values and max(values) <= 1.5:
            fractions.add(key)
    return fractions


def to_scores(models: list[dict], as_of: str) -> list[tuple[list[str], Score]]:
    """([name probes], Score) pairs — display name first, slug as fallback;
    model_id is resolved by the caller against the models already in the
    database — AA never creates models."""
    fractions = _fraction_keys(models)
    out = []
    for m in models:
        name = (m.get("name") or m.get("slug") or "").strip()
        evaluations = m.get("evaluations") or {}
        if not name:
            continue
        for key, benchmark_id in EVAL_TO_BENCHMARK.items():
            value = evaluations.get(key)
            if not isinstance(value, (int, float)):
                continue
            out.append(
                (
                    [name, (m.get("slug") or "").strip()],
                    Score(
                        model_id="",  # filled in after name resolution
                        benchmark_id=benchmark_id,
                        value=round(value * 100, 2) if key in fractions else round(float(value), 2),
                        date=as_of,
                        source="artificial-analysis",
                        source_url=f"https://artificialanalysis.ai/models/{m.get('slug', '')}",
                    ),
                )
            )
    return out
