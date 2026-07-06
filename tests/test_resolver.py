"""Entity-resolution tripwires (_resolve_entities) — no Firestore, no LLM.

The regression scenario: on 2026-07-05 an account called "ArchiveStudio"
re-uploaded the original Qwen3 base weights and the pipeline recorded six
"new releases". The resolver must flag family-name/uploader-org mismatches
for curator review instead of proposing them as new models.
"""

import json

from newsboard.normalize import norm_org
from newsboard.pipeline.agents import _resolve_entities


class _StubStore:
    def __init__(self, models):
        self._models = models

    def all_models(self):
        return self._models


MODELS = [
    {"id": "qwen/qwen3-14b", "display_name": "Qwen3 14B", "aliases": []},
    {"id": "qwen/qwen3-30b-a3b", "display_name": "Qwen3 30B A3B", "aliases": []},
    {"id": "deepseek/deepseek-v4-pro", "display_name": "DeepSeek-V4-Pro", "aliases": []},
    {"id": "liquid/lfm-2-24b-a2b", "display_name": "LFM2-24B-A2B", "aliases": []},
    {"id": "liquid/lfm-2.5-1.2b-instruct", "display_name": "LFM2.5-1.2B-Instruct", "aliases": []},
]


def _proposals_for(candidates):
    state = {
        "hf_candidates": {"candidates": candidates},
        "openrouter_new": [],
    }
    out = _resolve_entities(_StubStore(MODELS), state)
    return {p["candidate"]: p for p in json.loads(out["join_proposals"])}


def test_reupload_of_foreign_family_is_flagged_for_review():
    props = _proposals_for(
        [{"canonical_slug": "archivestudio/qwen3-0.6b-base",
          "display_name": "Qwen3-0.6B-Base"}]
    )
    p = props["archivestudio/qwen3-0.6b-base"]
    assert p["decision"] == "review"
    assert "re-upload" in p["flag"]


def test_own_org_alias_form_is_not_flagged():
    # DeepSeek's HF handle is "deepseek-ai" while the DB uses "deepseek/" —
    # same lab, so no flag, but the slug hint points at the existing prefix.
    props = _proposals_for(
        [{"canonical_slug": "deepseek-ai/deepseek-v4-flash-dspark",
          "display_name": "DeepSeek-V4-Flash-DSpark"}]
    )
    p = props["deepseek-ai/deepseek-v4-flash-dspark"]
    assert "flag" not in p
    assert p["org_slug_hint"] == "deepseek"


def test_new_family_from_new_org_passes_clean():
    # A lab fine-tune shipped under its own name (the Ornith pattern) must
    # not trip the family check.
    props = _proposals_for(
        [{"canonical_slug": "deepreinforce-ai/ornith-1.0-9b",
          "display_name": "Ornith 1.0 9B"}]
    )
    p = props["deepreinforce-ai/ornith-1.0-9b"]
    assert p["decision"] == "new"
    assert "flag" not in p and "org_slug_hint" not in p


def test_org_slug_hint_for_known_org_new_handle():
    props = _proposals_for(
        [{"canonical_slug": "liquidai/lfm2.5-230m", "display_name": "LFM2.5-230M"}]
    )
    p = props["liquidai/lfm2.5-230m"]
    assert p["org_slug_hint"] == "liquid"
    assert "flag" not in p


def test_same_org_new_variant_not_flagged():
    props = _proposals_for(
        [{"canonical_slug": "qwen/qwen3.5-omni", "display_name": "Qwen3.5 Omni"}]
    )
    p = props["qwen/qwen3.5-omni"]
    assert p["decision"] == "new"
    assert "flag" not in p


def test_exact_match_stays_auto():
    props = _proposals_for(
        [{"canonical_slug": "qwen/qwen3-14b", "display_name": "Qwen3 14B"}]
    )
    assert props["qwen/qwen3-14b"]["decision"] == "auto"


def test_norm_org_variants():
    assert norm_org("LiquidAI") == norm_org("liquid")
    assert norm_org("deepseek-ai") == norm_org("DeepSeek")
    assert norm_org("x-ai") == "xai"  # too short to strip the "ai"
