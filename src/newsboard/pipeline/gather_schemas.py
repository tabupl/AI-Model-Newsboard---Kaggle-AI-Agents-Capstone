"""Output schemas for the gatherer LLM steps.

ADK 1.x disables tool calling on schema-constrained agents, which is exactly
the containment we want (architecture.md §5): agents that read untrusted text
can only emit data shaped like these models — never tool calls, never free
text that downstream agents would obey.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class HfPick(BaseModel):
    repo_id: str = Field(description="Exact repo id from the input list")
    reason: str = Field(description="Why this is a genuine new model release")


class HfTriage(BaseModel):
    """Which fresh HF repos deserve a detail fetch."""

    picks: list[HfPick] = Field(
        default_factory=list,
        description="At most 8 repos that are genuine new model releases",
    )


class EvalScore(BaseModel):
    benchmark: str = Field(description="Benchmark name as stated by the source")
    value: float


class HfCandidate(BaseModel):
    """Structured record for one open-weight release, extracted from HF
    metadata and the model card."""

    hf_id: str
    canonical_slug: str = Field(description='Lowercase "org/model-name" slug')
    display_name: str
    organization: str
    release_date: str | None = None
    params_b: float | None = None
    based_on: str | None = Field(
        default=None,
        description="Base model this is derived from (fine-tune/merge), when "
        "base_model tags or the card state it; null for original models",
    )
    license: str | None = None
    context_length: int | None = None
    input_modalities: list[str] = Field(default_factory=lambda: ["text"])
    output_modalities: list[str] = Field(default_factory=lambda: ["text"])
    summary: str = Field(description="2-3 factual sentences from the card")
    arxiv_ids: list[str] = Field(default_factory=list)
    eval_scores: list[EvalScore] = Field(default_factory=list)


class HfExtract(BaseModel):
    candidates: list[HfCandidate] = Field(default_factory=list)


class ArxivPick(BaseModel):
    arxiv_id: str
    title: str
    model_names: list[str] = Field(
        description="Model names this paper introduces or directly evaluates"
    )
    kind: str = Field(description='"release", "tech-report", or "evaluation"')


class ArxivTriage(BaseModel):
    """Papers announcing or rigorously evaluating specific models — not
    general ML methodology papers."""

    papers: list[ArxivPick] = Field(default_factory=list)
