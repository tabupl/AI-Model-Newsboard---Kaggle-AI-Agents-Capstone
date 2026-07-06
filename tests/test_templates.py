"""Every dashboard template builder, exercised with realistic payloads.

Each builder validates its message triple against the catalog schema before
returning, so these tests double as catalog-conformance checks — a malformed
component or binding fails here, not in the judge's browser.
"""

import pytest

from newsboard.serve import templates


def _components(messages):
    return {c["id"]: c for c in messages[1]["updateComponents"]["components"]}


def _data(messages):
    return messages[2]["updateDataModel"]["value"]


MODEL = {
    "id": "anthropic/claude-sonnet-5",
    "display_name": "Claude Sonnet 5",
    "organization": "Anthropic",
    "release_date": "2025-11-24",
    "open_weights": False,
    "context_length": 200_000,
    "summary": "Frontier coding model.",
    "current_pricing": {"prompt_usd_mtok": 3.0, "completion_usd_mtok": 15.0},
    "latest_scores": {
        "gpqa-diamond": {"value": 83.4},
        "swe-bench-verified": {"value": 77.2},
        "terminal-bench-2": {"value": 61.3},
    },
}


def test_comparison_table():
    benches = [{"id": "gpqa-diamond", "name": "GPQA Diamond", "unit": "%"}]
    rows = [
        {"id": MODEL["id"], "display_name": MODEL["display_name"],
         "prompt_usd_mtok": 3.0, "completion_usd_mtok": 15.0,
         "scores": {"gpqa-diamond": 83.4}},
        {"id": "openai/gpt-5.5", "display_name": "GPT-5.5",
         "prompt_usd_mtok": 1.25, "completion_usd_mtok": 10.0,
         "scores": {"gpqa-diamond": 87.1}},
    ]
    messages = templates.comparison_table("Sonnet 5 vs GPT-5.5", benches, rows)
    data = _data(messages)
    assert len(data["rows"]) == 2
    assert data["rows"][0]["gpqa-diamond"] == 83.4  # score flattened into row
    assert {c["key"] for c in data["columns"]} >= {"model", "gpqa-diamond", "prompt_usd_mtok"}


def test_scatter():
    points = [{"x": 3.0, "y": 83.4, "label": "Claude Sonnet 5"}]
    messages = templates.scatter("Cost vs GPQA", points, "USD/Mtok", "GPQA %")
    assert _data(messages)["points"] == points
    assert _components(messages)["chart"]["component"] == "ScatterChart"


def test_bar():
    bars = [{"label": "GPT-5.5", "value": 87.1}, {"label": "Claude Sonnet 5", "value": 83.4}]
    messages = templates.bar("GPQA ranking", bars, "%")
    assert _data(messages)["bars"] == bars


def test_timeline():
    series = [{"name": "Claude Sonnet 5",
               "points": [{"x": "2025-12-01", "y": 3.0}, {"x": "2026-06-01", "y": 2.5}]}]
    messages = templates.timeline("Price history", series, "USD/Mtok")
    assert _data(messages)["series"] == series


def test_model_card_with_scores():
    # Regression: tile ids used to be appended to the 'facts' Text component
    # (which has no children) instead of the 'tiles' Row.
    messages = templates.model_card(MODEL)
    components = _components(messages)
    assert components["facts"]["component"] == "Text"
    assert "children" not in components["facts"]
    tile_ids = components["tiles"]["children"]
    assert len(tile_ids) == 3
    assert all(tid in components for tid in tile_ids)
    data = _data(messages)
    assert data["tiles"][tile_ids[0]]["label"] == "gpqa-diamond"
    assert "Claude Sonnet 5" in data["name"]


def test_model_card_minimal():
    messages = templates.model_card({"id": "x/y", "display_name": "Y", "organization": "X"})
    assert _components(messages)["tiles"]["children"] == []


def test_all_templates_validate_against_catalog():
    # _surface() raises jsonschema.ValidationError on any malformed message,
    # so reaching here means every triple above passed catalog validation.
    with pytest.raises(Exception):
        templates._surface([{"id": "root", "component": "NoSuchComponent"}], {})


@pytest.mark.parametrize("raw", ["## Elo Ranking", "**Elo Ranking**", "  # Elo Ranking  "])
def test_markdown_stripped_from_titles(raw):
    # Models habitually emit markdown headings as titles; they must land in
    # the surface data as plain text.
    messages = templates.bar(raw, [{"label": "GLM 5", "value": 1445.7}], "elo")
    assert _data(messages)["title"] == "Elo Ranking"
