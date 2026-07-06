"""Artificial Analysis mapping: evaluations → registry scores (no network)."""

from newsboard.seed import aa

PAYLOAD = [
    {
        "id": "m1",
        "name": "Claude Fable 5",
        "slug": "claude-fable-5",
        "release_date": "2026-06-09",
        "evaluations": {
            "gpqa_diamond": 0.92,          # fraction -> percent
            "hle": 0.41,
            "artificial_analysis_intelligence_index": 59.9,  # index stays raw
            "artificial_analysis_agentic_index": 62.4,
            "terminalbench_v2_1": 0.81,    # deliberately unmapped (v2.1 != v2.0)
            "mmmu_pro": 0.77,              # not in registry -> ignored
        },
    },
    {
        "id": "m2",
        "name": "GPT-5.5",
        "slug": "gpt-5-5",
        "evaluations": {"gpqa_diamond": 0.9066, "artificial_analysis_coding_index": 74.9},
    },
    {"id": "m3", "name": "No Evals", "slug": "no-evals", "evaluations": {}},
]


def _scores_for(name):
    return {
        s.benchmark_id: s
        for probes, s in aa.to_scores(PAYLOAD, as_of="2026-07-06")
        if probes[0] == name
    }


def test_fractions_become_percent_and_indices_stay_raw():
    fable = _scores_for("Claude Fable 5")
    assert fable["gpqa-diamond"].value == 92.0
    assert fable["hle"].value == 41.0
    assert fable["aa-intelligence-index"].value == 59.9
    assert fable["aa-agentic-index"].value == 62.4


def test_unmapped_evaluations_are_ignored():
    fable = _scores_for("Claude Fable 5")
    assert "terminal-bench-2" not in fable  # v2.1 must not pollute the v2.0 column
    assert all(b in aa.EVAL_TO_BENCHMARK.values() for b in fable)


def test_score_provenance():
    s = _scores_for("GPT-5.5")["gpqa-diamond"]
    assert s.value == 90.66
    assert s.source == "artificial-analysis"
    assert s.source_url.endswith("/models/gpt-5-5")
    assert s.date == "2026-07-06"
    assert s.model_id == ""  # resolution happens against the DB, not here


def test_percent_scale_passthrough_when_already_percent():
    # If AA ever ships percent-scaled values, the whole-column detection
    # must not multiply them again.
    payload = [
        {"name": "A", "slug": "a", "evaluations": {"gpqa_diamond": 92.0}},
        {"name": "B", "slug": "b", "evaluations": {"gpqa_diamond": 88.5}},
    ]
    scores = aa.to_scores(payload, as_of="2026-07-06")
    assert {s.value for _, s in scores} == {92.0, 88.5}


def test_slug_rides_along_as_fallback_probe():
    probes, _ = aa.to_scores(PAYLOAD, as_of="2026-07-06")[0]
    assert probes == ["Claude Fable 5", "claude-fable-5"]


def test_models_without_evals_yield_nothing():
    assert _scores_for("No Evals") == {}
