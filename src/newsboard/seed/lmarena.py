"""LMArena leaderboard → human-preference Elo scores.

Official CC-BY-4.0 dataset, fetched as the per-config `latest` parquet files
straight from the hub's resolver bucket. The datasets-server /rows API 429s
after ~50 anonymous pages (hit in practice — the text split is ~9k rows across
27 category slices), while each headline arena is one sub-MB parquet in the
hub's highest-rate-limit bucket (research-notes.md). Three downloads total.
"""

from __future__ import annotations

import io
import os
from collections import Counter
from functools import lru_cache

import httpx
import pyarrow.parquet as pq

from newsboard.schemas import Score

DATASET = "lmarena-ai/leaderboard-dataset"
DATASET_URL = f"https://huggingface.co/datasets/{DATASET}"
TREE_URL = f"https://huggingface.co/api/datasets/{DATASET}/tree/main?recursive=true"
RESOLVE_URL = f"https://huggingface.co/datasets/{DATASET}/resolve/main/"

CONFIG_TO_BENCHMARK = {
    "text": "lmarena-text-elo",
    "vision": "lmarena-vision-elo",
    "webdev": "lmarena-webdev-elo",
}


def _headers() -> dict:
    # Anonymous resolver limits are ample for 3 files; send the token when
    # configured anyway (research-notes.md: "always send HF_TOKEN").
    if token := os.environ.get("HF_TOKEN"):
        return {"Authorization": f"Bearer {token}"}
    return {}


@lru_cache(maxsize=1)
def _repo_files() -> tuple[str, ...]:
    resp = httpx.get(TREE_URL, headers=_headers(), timeout=60)
    resp.raise_for_status()
    return tuple(
        item["path"] for item in resp.json() if item.get("type") == "file"
    )


def fetch_rows(config: str) -> list[dict]:
    """Download every `latest` shard for one arena config (currently one
    sub-MB file each; shard names are resolved from the repo tree so a
    reshard upstream won't break us)."""
    shards = sorted(
        p
        for p in _repo_files()
        if p.startswith(f"{config}/latest-") and p.endswith(".parquet")
    )
    if not shards:
        raise RuntimeError(f"no latest-*.parquet shards found for config '{config}'")
    rows: list[dict] = []
    for path in shards:
        resp = httpx.get(
            RESOLVE_URL + path, headers=_headers(), timeout=120, follow_redirects=True
        )
        resp.raise_for_status()
        rows.extend(pq.read_table(io.BytesIO(resp.content)).to_pylist())
    return rows


def _overall_rows(rows: list[dict]) -> list[dict]:
    """Each config mixes ~27 per-category slices; keep the overall
    leaderboard. Explicit label first, largest slice as fallback."""
    categories = {r.get("category") for r in rows}
    if "overall" in categories:
        return [r for r in rows if r.get("category") == "overall"]
    if not categories or categories == {None}:
        return rows
    biggest = Counter(r.get("category") for r in rows).most_common(1)[0][0]
    return [r for r in rows if r.get("category") == biggest]


def to_scores(rows: list[dict], benchmark_id: str) -> list[tuple[str, Score]]:
    """Returns (display_name, score) pairs; the caller resolves names to
    canonical model ids and drops what it can't match."""
    best_per_model: dict[str, dict] = {}
    for row in _overall_rows(rows):
        name = row.get("model_name")
        if not name or row.get("rating") is None:
            continue
        # A model can appear once per style-control variant; keep the most
        # voted row.
        seen = best_per_model.get(name)
        if seen is None or (row.get("vote_count") or 0) > (seen.get("vote_count") or 0):
            best_per_model[name] = row

    return [
        (
            name,
            Score(
                model_id="",  # filled in after name resolution
                benchmark_id=benchmark_id,
                value=round(float(row["rating"]), 1),
                date=row.get("leaderboard_publish_date"),
                source="lmarena",
                source_url=DATASET_URL,
            ),
        )
        for name, row in sorted(best_per_model.items())
    ]
