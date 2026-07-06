"""Unit normalization, canonical slugs, and cross-source model matching.

Every source names models differently (OpenRouter "anthropic/claude-opus-4.7",
Epoch "claude-opus-4-7_high", LMArena "Claude Opus 4.7 (thinking)"), so all
matching happens on a normalized key. Deterministic matching lives here; the
ingestion pipeline's curator LLM only adjudicates cases this module can't.
"""

from __future__ import annotations

import re
from decimal import Decimal
from difflib import get_close_matches


def price_per_token_to_mtok(price: str | float | None) -> float | None:
    """OpenRouter pricing strings are USD per SINGLE token ("0.000003");
    stored unit is USD per million tokens. Decimal avoids float artifacts."""
    if price in (None, ""):
        return None
    return float(Decimal(str(price)) * 1_000_000)


def doc_id_for(slug: str) -> str:
    """Firestore doc ids cannot contain '/' — encode the canonical slug."""
    return slug.replace("/", "__")


def norm_org(org: str) -> str:
    """Collapse an org handle to a comparison key. The same lab appears as
    "deepseek" (OpenRouter) and "deepseek-ai" (HF), "liquid" and "LiquidAI" —
    lowercase, drop separators, strip one trailing "ai"."""
    s = re.sub(r"[\s/_.-]+", "", org.lower().strip())
    if len(s) > 4 and s.endswith("ai"):
        s = s[:-2]
    return s


def slug_for(doc_id: str) -> str:
    return doc_id.replace("__", "/")


# Reasoning-effort / config suffixes appended by leaderboards to model names
# (Epoch: "glm-5.2_max"; LMArena: "...-thinking"). They denote a run config,
# not a distinct model, so matching strips them.
_EFFORT_TOKENS = {
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
    "minimal",
    "unknown",
    "none",
    "default",
    "thinking",
    "nonthinking",
    "non-thinking",
    "no-thinking",
}


def strip_effort_suffix(model_version: str) -> str:
    """Epoch's "Model version" encodes run config after the last underscore."""
    if "_" in model_version:
        base, suffix = model_version.rsplit("_", 1)
        if suffix.lower() in _EFFORT_TOKENS:
            return base
    return model_version


def norm_name(name: str) -> str:
    """Collapse a model name to a matching key: lowercase, parentheticals
    dropped, all separators ('/', '_', '.', spaces, ':') unified to '-'.
    "Claude Opus 4.7" and "anthropic/claude-opus-4.7" tail both -> "claude-opus-4-7".
    """
    s = name.lower().strip()
    s = re.sub(r"\(.*?\)", " ", s)
    s = s.replace(":", " ")
    s = re.sub(r"[\s/_.]+", "-", s)
    s = re.sub(r"-{2,}", "-", s)
    return s.strip("-")


# Trailing tokens that mark a serving/release flavor of the same model line
# ("gemini-3.1-pro-preview", "Kimi-K2-Instruct"). Stripped variants are only
# ever used for EXACT lookups — feeding them into fuzzy matching is how
# "qwen-14b-chat" ends up wrongly joined to "qwen3-14b".
_MARKETING_SUFFIXES = {
    "preview",
    "instruct",
    "chat",
    "exp",
    "experimental",
    "it",
    "hf",
    "reasoning",
}


def strip_marketing_suffix(key: str) -> str:
    """One trailing marketing token off an already-normalized key. The
    min-length guard keeps degenerate stems ("o1-preview" -> "o1") from
    claiming or matching a different model."""
    head, _, tail = key.rpartition("-")
    if head and tail in _MARKETING_SUFFIXES and len(head) >= 4:
        return head
    return key


def _match_variants(name: str) -> list[str]:
    """Progressively looser keys tried in order for one external name."""
    keys = [norm_name(name)]
    stripped = norm_name(strip_effort_suffix(name))
    if stripped not in keys:
        keys.append(stripped)
    # Trailing date-version ("claude-sonnet-5-20260114"), effort tokens as
    # '-'-separated tails, and marketing suffixes.
    for key in list(keys):
        undated = re.sub(r"-20\d{6}$", "", key)
        if undated not in keys:
            keys.append(undated)
        head, _, tail = key.rpartition("-")
        if head and tail in _EFFORT_TOKENS and head not in keys:
            keys.append(head)
    for key in list(keys):
        demarketed = strip_marketing_suffix(key)
        if demarketed not in keys:
            keys.append(demarketed)
    return keys


class ModelMatcher:
    """Resolves external display names to canonical model doc ids.

    Built from the models already in the database: each model contributes its
    slug, slug tail (name without org), display name, and stored aliases.
    Exact normalized lookup first, then a conservative fuzzy fallback
    (difflib, cutoff high enough that "gpt-5.5" won't match "gpt-5").

    First registration wins on key collisions, so callers must add keys in
    trust order (Store.build_matcher: canonical names, then their stripped
    variants, then aliases). match_tiered reports how loose the winning
    lookup was so callers can rank competing joins.
    """

    def __init__(self) -> None:
        self._index: dict[str, str] = {}

    def add(self, model_id: str, names: list[str]) -> None:
        for key in self._keys_for(names):
            self._index.setdefault(key, model_id)

    def add_stripped(self, model_id: str, names: list[str]) -> None:
        """Register marketing-stripped variants ("gemini-3.1-pro-preview"
        also answers to "gemini-3.1-pro"). Kept as a separate pass so a
        stripped stem can never outrank another model's canonical name."""
        for key in self._keys_for(names):
            self._index.setdefault(strip_marketing_suffix(key), model_id)

    @staticmethod
    def _keys_for(names: list[str]) -> list[str]:
        keys = []
        for name in names:
            if not name:
                continue
            keys.append(norm_name(name))
            if "/" in name:  # slug-shaped alias: the tail is a name too
                keys.append(norm_name(name.split("/", 1)[-1]))
        return keys

    def match_tiered(self, name: str) -> tuple[str | None, str | None]:
        """Returns (model_id, tier); tier is "exact" for a direct normalized
        hit, "variant" for effort/date/marketing-stripped hits, "fuzzy" for
        the difflib fallback."""
        for i, key in enumerate(_match_variants(name)):
            if key in self._index:
                return self._index[key], ("exact" if i == 0 else "variant")
        # Fuzzy only sees the pure normalized name, never stripped variants.
        candidates = get_close_matches(
            norm_name(name), self._index.keys(), n=1, cutoff=0.93
        )
        if candidates:
            return self._index[candidates[0]], "fuzzy"
        return None, None

    def match(self, name: str) -> str | None:
        return self.match_tiered(name)[0]
