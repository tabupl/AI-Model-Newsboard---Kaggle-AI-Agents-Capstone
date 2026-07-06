"""Sanitize third-party text before any LLM sees it.

Ingested content (HF model cards, HN comments, arXiv abstracts) is the
canonical indirect-prompt-injection vector (Day-4 threat model). This module
neutralizes the "invisible payload" variant: zero-width and bidi-control
characters that hide instructions from human review while staying visible to
a model. NFKC folds compatibility characters; it does not catch cross-script
homoglyphs, which are a display-spoofing issue rather than a hidden-text one.

Containment is layered: sanitized text only ever reaches gatherer agents that
hold no write tools (architecture.md §5) — this scrub is the belt, the
no-write-tools rule is the suspenders.
"""

from __future__ import annotations

import html
import re
import unicodedata

# Zero-width chars, word joiners, bidi controls, soft hyphen, BOM —
# written as escapes so the pattern itself stays human-auditable.
_INVISIBLE = re.compile(
    "[\u200b-\u200f\u2060-\u2064\u202a-\u202e\u2066-\u2069\u00ad\ufeff]"
)
# C0/C1 controls except \t and \n.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_TAG = re.compile(r"<[^>]{0,300}>")


def sanitize_text(text: str | None, max_chars: int = 6000) -> str:
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    text = _INVISIBLE.sub("", text)
    text = _CONTROL.sub(" ", text)
    if len(text) > max_chars:
        text = text[:max_chars] + " ...[truncated]"
    return text.strip()


def sanitize_html(text: str | None, max_chars: int = 6000) -> str:
    """For HTML-ish sources (HN comments): unescape entities, drop tags,
    then apply the standard scrub."""
    if not text:
        return ""
    text = html.unescape(text)
    text = _TAG.sub(" ", text)
    text = re.sub(r"\s{2,}", " ", text)
    return sanitize_text(text, max_chars=max_chars)
