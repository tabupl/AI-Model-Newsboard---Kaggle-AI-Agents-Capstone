"""Firestore document schemas (architecture.md §4).

Pydantic validates at the write boundary: the MCP write tools and the seed
script share these models, so a malformed record cannot reach the database
regardless of which path tried to write it.

Conventions:
- Dates are ISO "YYYY-MM-DD" strings, timestamps ISO 8601 UTC strings —
  lexicographic order equals chronological order, which keeps Firestore
  range filters and Python sorting trivial for a dataset this small.
- All pricing is USD per million tokens (normalized at write time; OpenRouter
  reports strings in USD per single token).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Unit = Literal["percent", "elo", "index"]
MentionKind = Literal["hn_thread", "arxiv_paper"]


class Modalities(BaseModel):
    input: list[str] = Field(default_factory=lambda: ["text"])
    output: list[str] = Field(default_factory=lambda: ["text"])


class Pricing(BaseModel):
    prompt_usd_mtok: float | None = None
    completion_usd_mtok: float | None = None
    cache_read_usd_mtok: float | None = None
    as_of: str  # ISO date this price was observed


class ScoreEntry(BaseModel):
    """Denormalized latest score for one benchmark (models.latest_scores)."""

    value: float
    date: str | None = None
    source_url: str | None = None


class SourceIds(BaseModel):
    """Join keys back to each upstream source; the curator's entity-resolution
    output. OpenRouter's hugging_face_id is the primary hf<->openrouter join."""

    hf: str | None = None
    openrouter: str | None = None
    lmarena: str | None = None
    epoch: str | None = None
    arxiv: list[str] = Field(default_factory=list)


class ModelDoc(BaseModel):
    """One AI model. `id` is the canonical slug ("org/model", lowercase).

    Firestore document ids cannot contain "/", so the stored doc id is the
    slug with "/" encoded as "__" (normalize.doc_id_for / slug_for).
    """

    id: str
    display_name: str
    organization: str
    release_date: str | None = None
    modalities: Modalities = Field(default_factory=Modalities)
    open_weights: bool | None = None
    params_b: float | None = None
    license: str | None = None
    context_length: int | None = None
    summary: str | None = None
    # Lineage: the model this one is derived from (fine-tune/distillation),
    # when a source states it — so the board can say "built on Qwen3.5"
    # instead of presenting a derivative as original work.
    based_on: str | None = None
    # Alternate names seen across sources; feeds get_model(id_or_alias) and
    # the cross-source matcher so repeated ingestion runs converge.
    aliases: list[str] = Field(default_factory=list)
    source_ids: SourceIds = Field(default_factory=SourceIds)
    current_pricing: Pricing | None = None
    latest_scores: dict[str, ScoreEntry] = Field(default_factory=dict)
    first_seen: str | None = None
    last_updated: str | None = None


class Benchmark(BaseModel):
    """Curated registry entry (registry.py) — deliberately ~10 benchmarks,
    not open-ended, so scores stay comparable across models."""

    id: str
    name: str
    unit: Unit
    higher_is_better: bool = True
    description: str
    source: str


class Score(BaseModel):
    """Append-only score log; the latest per (model, benchmark) is
    denormalized onto the model doc for one-read comparisons."""

    model_id: str
    benchmark_id: str
    value: float
    date: str | None = None
    source: str
    source_url: str | None = None


class Mention(BaseModel):
    """Community/paper reference to a model (HN thread or arXiv paper)."""

    model_id: str
    kind: MentionKind
    title: str
    url: str
    points: int | None = None
    num_comments: int | None = None
    published_at: str | None = None
    sentiment: str | None = None  # LLM summary, hn_thread only


class Digest(BaseModel):
    """Per-run "what's new" narrative; doc id = run date."""

    date: str
    body: str
    counts: dict[str, int] = Field(default_factory=dict)
