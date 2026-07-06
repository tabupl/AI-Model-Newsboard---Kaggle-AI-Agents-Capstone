"""OpenRouter /models snapshot → the model spine of the database.

OpenRouter is the one keyless source that covers closed/frontier models with
pricing, modalities, context, and relayed Artificial Analysis benchmark
indices — plus `hugging_face_id`, our entity-resolution join key to HF.
Endpoint facts verified in specs/research-notes.md; do not re-research.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone

import httpx

from newsboard.normalize import price_per_token_to_mtok
from newsboard.schemas import Modalities, ModelDoc, Pricing, Score, SourceIds

MODELS_URL = "https://openrouter.ai/api/v1/models"

# benchmarks.artificial_analysis field -> registry benchmark id
AA_BENCHMARKS = {
    "intelligence_index": "aa-intelligence-index",
    "coding_index": "aa-coding-index",
}


def fetch_models() -> list[dict]:
    """Live-verified to work anonymously; docs claim bearer auth is required,
    so send a key when one is configured (research-notes.md)."""
    headers = {}
    if key := os.environ.get("OPENROUTER_API_KEY"):
        headers["Authorization"] = f"Bearer {key}"
    resp = httpx.get(MODELS_URL, headers=headers, timeout=60)
    resp.raise_for_status()
    return resp.json()["data"]


def _base_id(openrouter_id: str) -> str:
    """Variant suffixes (":free", ":extended") are serving tiers of the same
    model — collapse them onto the base slug."""
    return openrouter_id.split(":")[0]


def _split_display_name(name: str, slug_org: str) -> tuple[str, str]:
    """OpenRouter names look like "Anthropic: Claude Sonnet 5"."""
    if ": " in name:
        org, model = name.split(": ", 1)
        return org.strip(), model.strip()
    return slug_org.replace("-", " ").title(), name.strip()


def _short_summary(description: str | None) -> str | None:
    """Deterministic 2-sentence summary from OpenRouter's description. The
    ingestion curator (LLM) will overwrite this with a written summary."""
    if not description:
        return None
    sentences = re.split(r"(?<=[.!?])\s+", description.strip())
    return " ".join(sentences[:2])[:500] or None


def to_candidates(
    raw_models: list[dict], as_of: str
) -> list[tuple[ModelDoc, Pricing | None, list[Score]]]:
    """Convert the raw snapshot into validated write candidates."""
    # Prefer the unsuffixed entry when a model appears in several variants.
    by_base: dict[str, dict] = {}
    for m in raw_models:
        org = m["id"].split("/", 1)[0]
        if org == "openrouter":  # router pseudo-models ("openrouter/auto")
            continue
        base = _base_id(m["id"])
        if base not in by_base or m["id"] == base:
            by_base[base] = m

    candidates = []
    for base, m in sorted(by_base.items()):
        slug_org = base.split("/", 1)[0]
        org_display, model_display = _split_display_name(m.get("name", base), slug_org)
        arch = m.get("architecture") or {}
        release_date = (
            # `created` is when OpenRouter listed the model — for frontier
            # models that tracks the release announcement closely; HF/arXiv
            # ingestion refines it for open-weight models.
            datetime.fromtimestamp(m["created"], tz=timezone.utc).strftime("%Y-%m-%d")
            if m.get("created")
            else None
        )

        pricing_raw = m.get("pricing") or {}
        pricing = Pricing(
            prompt_usd_mtok=price_per_token_to_mtok(pricing_raw.get("prompt")),
            completion_usd_mtok=price_per_token_to_mtok(pricing_raw.get("completion")),
            cache_read_usd_mtok=price_per_token_to_mtok(
                pricing_raw.get("input_cache_read")
            ),
            as_of=as_of,
        )
        if pricing.prompt_usd_mtok is None and pricing.completion_usd_mtok is None:
            pricing = None

        model = ModelDoc(
            id=base,
            display_name=model_display,
            organization=org_display,
            release_date=release_date,
            modalities=Modalities(
                input=arch.get("input_modalities") or ["text"],
                output=arch.get("output_modalities") or ["text"],
            ),
            # Heuristic: models with a linked HF repo are open-weight; HF
            # ingestion confirms and adds license/params.
            open_weights=bool(m.get("hugging_face_id")) or None,
            context_length=m.get("context_length"),
            summary=_short_summary(m.get("description")),
            aliases=[a for a in {m.get("name"), m.get("canonical_slug")} if a],
            source_ids=SourceIds(
                openrouter=m["id"], hf=m.get("hugging_face_id") or None
            ),
        )

        scores = []
        aa = (m.get("benchmarks") or {}).get("artificial_analysis") or {}
        for field, benchmark_id in AA_BENCHMARKS.items():
            if aa.get(field) is not None:
                scores.append(
                    Score(
                        model_id=base,
                        benchmark_id=benchmark_id,
                        value=float(aa[field]),
                        date=as_of,
                        source="openrouter/artificial_analysis",
                        source_url=f"https://openrouter.ai/{base}",
                    )
                )
        candidates.append((model, pricing, scores))
    return candidates
