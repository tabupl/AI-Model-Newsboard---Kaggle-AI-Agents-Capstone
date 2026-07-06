"""Epoch AI Benchmarking Hub CSVs → named benchmark scores.

The CSVs are CC-BY and vendored in data/seed/epoch/ (quarterly-ish cadence,
so a static snapshot keeps the judge path reproducible with zero keys —
architecture.md §3). Two shapes exist:
- Epoch-run evals (gpqa, swe-bench): score in "Best score (across scorers)"
- external collations (terminal-bench, hle): per-source accuracy columns,
  several rows per model (different agent harnesses) — best row wins.
Values are 0-1 fractions; stored unit is percent.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from newsboard.normalize import norm_name, strip_effort_suffix
from newsboard.schemas import Score

FALLBACK_URL = "https://epoch.ai/benchmarks"

# benchmark id -> (vendored file, value column)
SPECS = {
    "gpqa-diamond": ("gpqa_diamond.csv", "Best score (across scorers)"),
    "swe-bench-verified": ("swe_bench_verified.csv", "Best score (across scorers)"),
    "terminal-bench-2": ("terminalbench_external.csv", "Accuracy mean"),
    "hle": ("hle_external.csv", "Accuracy"),
    # Added 2026-07-06: agentic-coding collations that cover frontier models
    # weeks before terminal-bench runs land (Opus 4.8/Fable 5 gap).
    "apex-agents": ("apex_agents_external.csv", "Pass@1 score"),
    "cursorbench": ("cursorbench_external.csv", "Score"),
}


@dataclass
class EpochRow:
    name: str  # best display name available, for matching
    value: float  # percent
    date: str | None
    source_url: str
    # Fallback probe: newer Epoch files carry short display names ("Fable 5")
    # that no alias knows, while the version stem ("claude-fable-5") matches
    # the canonical slug tail exactly.
    version_stem: str = ""


def _row_date(row: dict) -> str | None:
    """Evaluation date, best-effort ("Release date" is the model's, not the
    eval's, so it is deliberately not used)."""
    if row.get("Run date"):
        return row["Run date"][:10]
    if row.get("Started at"):
        return row["Started at"][:10]
    return None


def load_scores(data_dir: Path) -> dict[str, list[EpochRow]]:
    out: dict[str, list[EpochRow]] = {}
    for benchmark_id, (filename, value_col) in SPECS.items():
        best: dict[str, EpochRow] = {}
        with open(data_dir / filename, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                raw_value = (row.get(value_col) or "").strip()
                version = (row.get("Model version") or "").strip()
                if not raw_value or not version:
                    continue
                name = (row.get("Name") or "").strip() or strip_effort_suffix(version)
                epoch_row = EpochRow(
                    name=name,
                    value=round(float(raw_value) * 100, 2),
                    date=_row_date(row),
                    source_url=(row.get("Source Link") or "").strip() or FALLBACK_URL,
                    version_stem=strip_effort_suffix(version),
                )
                # Best score per model across configs/harnesses.
                key = norm_name(strip_effort_suffix(version))
                if key not in best or epoch_row.value > best[key].value:
                    best[key] = epoch_row
        out[benchmark_id] = list(best.values())
    return out


def to_score(row: EpochRow, benchmark_id: str) -> Score:
    return Score(
        model_id="",  # filled in after name resolution
        benchmark_id=benchmark_id,
        value=row.value,
        date=row.date,
        source="epoch-ai",
        source_url=row.source_url,
    )
