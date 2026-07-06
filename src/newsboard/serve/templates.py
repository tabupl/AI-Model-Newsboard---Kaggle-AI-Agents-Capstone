"""Tool-as-template dashboard builders (architecture.md §7).

The LLM's creativity goes into choosing WHAT to show (which models, which
metrics, which template); the A2UI JSON itself is built here, deterministically
— zero malformed payloads, no tokens burned on layout. Every builder returns
the full message triple (createSurface + updateComponents + updateDataModel)
with all data flowing through path bindings into the surface's data model, and
validates against the catalog schema before anything reaches a client.
"""

from __future__ import annotations

import itertools
import json
from typing import Any

from newsboard.serve.catalog import CATALOG_ID, build_catalog

_VERSION = "v0.9"
_counter = itertools.count(1)

_CATALOG = None


def _validator():
    global _CATALOG
    if _CATALOG is None:
        _CATALOG = build_catalog()
    return _CATALOG.validator


def _surface(components: list[dict], data: dict, surface_id: str | None = None) -> list[dict]:
    """Assemble and validate the standard message triple for one dashboard."""
    surface_id = surface_id or f"newsboard-{next(_counter)}"
    messages = [
        {"version": _VERSION, "createSurface": {"surfaceId": surface_id, "catalogId": CATALOG_ID}},
        {"version": _VERSION, "updateComponents": {"surfaceId": surface_id, "components": components}},
        {"version": _VERSION, "updateDataModel": {"surfaceId": surface_id, "path": "/", "value": data}},
    ]
    validator = _validator()
    for message in messages:
        validator.validate(message)
    return messages


def _titled(title_binding: dict, body: dict) -> list[dict]:
    """Card(root) > Column > [Text(title), body] — shared framing."""
    return [
        {"id": "root", "component": "Card", "child": "layout"},
        {"id": "layout", "component": "Column", "children": ["title", body["id"]]},
        {"id": "title", "component": "Text", "text": title_binding, "variant": "h2"},
        body,
    ]


def _clean_title(title: str) -> str:
    """Titles render as plain text, but models habitually emit markdown
    ("## GLM-5.2 vs GPT-5.5", "**Ranking**") — strip the markers."""
    return title.strip().lstrip("#").strip().strip("*").strip()


def comparison_table(title: str, benchmarks: list[dict], models: list[dict]) -> list[dict]:
    """Models × metrics matrix from a compare_models result."""
    columns = (
        [{"key": "model", "label": "Model"}]
        + [
            {"key": b["id"], "label": b["name"], "unit": b.get("unit")}
            for b in benchmarks
        ]
        + [
            {"key": "prompt_usd_mtok", "label": "$ prompt/Mtok"},
            {"key": "completion_usd_mtok", "label": "$ compl/Mtok"},
        ]
    )
    rows = [
        {
            "model": m.get("display_name") or m["id"],
            "prompt_usd_mtok": m.get("prompt_usd_mtok"),
            "completion_usd_mtok": m.get("completion_usd_mtok"),
            **{b["id"]: (m.get("scores") or {}).get(b["id"]) for b in benchmarks},
        }
        for m in models
    ]
    body = {
        "id": "table",
        "component": "DataTable",
        "columns": {"path": "/columns"},
        "rows": {"path": "/rows"},
    }
    return _surface(
        _titled({"path": "/title"}, body),
        {"title": _clean_title(title), "columns": columns, "rows": rows},
    )


def scatter(title: str, points: list[dict], x_label: str, y_label: str) -> list[dict]:
    body = {
        "id": "chart",
        "component": "ScatterChart",
        "points": {"path": "/points"},
        "xLabel": x_label,
        "yLabel": y_label,
    }
    return _surface(_titled({"path": "/title"}, body), {"title": _clean_title(title), "points": points})


def bar(title: str, bars: list[dict], unit: str | None) -> list[dict]:
    body = {
        "id": "chart",
        "component": "BarChart",
        "bars": {"path": "/bars"},
        "unit": unit or "",
    }
    return _surface(_titled({"path": "/title"}, body), {"title": _clean_title(title), "bars": bars})


def timeline(title: str, series: list[dict], y_label: str) -> list[dict]:
    body = {
        "id": "chart",
        "component": "LineChart",
        "series": {"path": "/series"},
        "yLabel": y_label,
    }
    return _surface(_titled({"path": "/title"}, body), {"title": _clean_title(title), "series": series})


def model_card(model: dict[str, Any]) -> list[dict]:
    """Single-model detail panel: facts column + score tiles."""
    scores = model.get("latest_scores") or {}
    pricing = model.get("current_pricing") or {}
    facts = [
        f"Released {model.get('release_date') or 'n/a'}"
        + (f" · {model.get('params_b')}B params" if model.get("params_b") else "")
        + (" · open weights" if model.get("open_weights") else ""),
        f"Built on {model.get('based_on')}" if model.get("based_on") else "",
        f"Context {model.get('context_length'):,} tokens" if model.get("context_length") else "",
        f"${pricing.get('prompt_usd_mtok')}/M prompt · ${pricing.get('completion_usd_mtok')}/M completion"
        if pricing.get("prompt_usd_mtok") is not None
        else "",
        model.get("summary") or "",
    ]
    tiles_row = {"id": "tiles", "component": "Row", "children": []}
    components = [
        {"id": "root", "component": "Card", "child": "layout"},
        {"id": "layout", "component": "Column", "children": ["name", "facts", "tiles"]},
        {"id": "name", "component": "Text", "text": {"path": "/name"}, "variant": "h2"},
        {"id": "facts", "component": "Text", "text": {"path": "/facts"}},
        tiles_row,
    ]
    tile_data = {}
    for i, (bid, entry) in enumerate(sorted(scores.items())[:6]):
        tid = f"tile{i}"
        tiles_row["children"].append(tid)
        components.append(
            {
                "id": tid,
                "component": "StatTile",
                "label": {"path": f"/tiles/{tid}/label"},
                "value": {"path": f"/tiles/{tid}/value"},
            }
        )
        tile_data[tid] = {"label": bid, "value": str(entry.get("value"))}
    return _surface(
        components,
        {
            "name": f"{model.get('display_name')} — {model.get('organization')}",
            "facts": " · ".join(f for f in facts if f),
            "tiles": tile_data,
        },
    )


def to_jsonl(messages: list[dict]) -> str:
    return "\n".join(json.dumps(m, separators=(",", ":")) for m in messages)
