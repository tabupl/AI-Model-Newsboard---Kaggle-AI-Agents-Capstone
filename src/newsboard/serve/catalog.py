"""The newsboard A2UI component catalog (architecture.md §7).

BYO catalog: the basic catalog has no table or chart component, so we extend
it with five custom ones. The same catalog id is registered by the browser
renderer (static/app.js) — the agent can only ever request components this
trusted catalog defines; it never emits code (A2UI's declarative security
rationale, Day 2).

Props that carry data use DataBinding (a JSON-pointer into the surface's data
model) — structure is pushed once via updateComponents, data flows through
updateDataModel. Titles/labels use DynamicString (literal or binding).
"""

from __future__ import annotations

import copy

from a2ui.basic_catalog.provider import BundledCatalogProvider
from a2ui.schema.catalog import A2uiCatalog
from a2ui.schema.constants import (
    COMMON_TYPES_SCHEMA_KEY,
    SERVER_TO_CLIENT_SCHEMA_KEY,
    SPEC_VERSION_MAP,
)
from a2ui.schema.utils import load_from_bundled_resource

SPEC_VERSION = "0.9"  # loader key; messages carry "v0.9"
CATALOG_ID = "https://newsboard.example/catalogs/newsboard/v1/catalog.json"

_COMMON = "https://a2ui.org/specification/v0_9/common_types.json"
_BINDING = {"$ref": f"{_COMMON}#/$defs/DataBinding"}
_DYN_STRING = {"$ref": f"{_COMMON}#/$defs/DynamicString"}


def _component(name: str, props: dict, required: list[str]) -> dict:
    """Mirror the basic catalog's component-schema shape."""
    return {
        "type": "object",
        "allOf": [
            {"$ref": f"{_COMMON}#/$defs/ComponentCommon"},
            {"$ref": "#/$defs/CatalogComponentCommon"},
            {
                "type": "object",
                "properties": {"component": {"const": name}, **props},
                "required": ["component", *required],
            },
        ],
    }


CUSTOM_COMPONENTS: dict[str, dict] = {
    # models × metrics matrix — the flagship comparison view
    "DataTable": _component(
        "DataTable",
        {
            "columns": {
                **_BINDING,
                "description": "Binding to a list of {key, label, unit?} column specs.",
            },
            "rows": {
                **_BINDING,
                "description": "Binding to a list of row objects keyed by column key.",
            },
        },
        ["columns", "rows"],
    ),
    # e.g. cost (x) vs benchmark score (y), one point per model
    "ScatterChart": _component(
        "ScatterChart",
        {
            "points": {
                **_BINDING,
                "description": "Binding to a list of {x, y, label} points.",
            },
            "xLabel": _DYN_STRING,
            "yLabel": _DYN_STRING,
        },
        ["points"],
    ),
    # single-metric ranking
    "BarChart": _component(
        "BarChart",
        {
            "bars": {
                **_BINDING,
                "description": "Binding to a list of {label, value} bars, ranked.",
            },
            "unit": _DYN_STRING,
        },
        ["bars"],
    ),
    # price history / score-over-time
    "LineChart": _component(
        "LineChart",
        {
            "series": {
                **_BINDING,
                "description": "Binding to a list of {name, points: [{x, y}]} series.",
            },
            "yLabel": _DYN_STRING,
        },
        ["series"],
    ),
    # single highlighted number
    "StatTile": _component(
        "StatTile",
        {"label": _DYN_STRING, "value": _DYN_STRING, "hint": _DYN_STRING},
        ["label", "value"],
    ),
}


def build_catalog() -> A2uiCatalog:
    schema = copy.deepcopy(BundledCatalogProvider(SPEC_VERSION).load())
    schema["catalogId"] = CATALOG_ID
    schema["components"].update(copy.deepcopy(CUSTOM_COMPONENTS))
    schema["$defs"]["anyComponent"]["oneOf"] += [
        {"$ref": f"#/components/{name}"} for name in CUSTOM_COMPONENTS
    ]
    return A2uiCatalog(
        version=SPEC_VERSION,
        name="newsboard",
        catalog_schema=schema,
        s2c_schema=load_from_bundled_resource(
            SPEC_VERSION, SERVER_TO_CLIENT_SCHEMA_KEY, SPEC_VERSION_MAP
        ),
        common_types_schema=load_from_bundled_resource(
            SPEC_VERSION, COMMON_TYPES_SCHEMA_KEY, SPEC_VERSION_MAP
        ),
    )
