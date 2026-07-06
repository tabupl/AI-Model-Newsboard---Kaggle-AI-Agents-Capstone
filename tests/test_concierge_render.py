"""render_dashboard population filters — no Firestore, stubbed store."""

from newsboard.serve.concierge import _model_pool


class _StubStore:
    def __init__(self, models):
        self._models = models

    def all_models(self):
        return self._models

    def get_model(self, mid):
        return next((m for m in self._models if m["id"] == mid), None)


MODELS = [
    {"id": "meta/llama-5", "open_weights": True, "release_date": "2026-05-01"},
    {"id": "anthropic/claude-sonnet-5", "open_weights": False, "release_date": "2025-11-24"},
    {"id": "mystery/undated", "open_weights": True},  # no release_date
]


def test_pool_unfiltered_is_all_models():
    assert len(_model_pool(_StubStore(MODELS), [], False, "")) == 3


def test_pool_open_weights_only():
    pool = _model_pool(_StubStore(MODELS), [], True, "")
    assert {m["id"] for m in pool} == {"meta/llama-5", "mystery/undated"}


def test_pool_released_after_excludes_undated():
    pool = _model_pool(_StubStore(MODELS), [], False, "2026-01-01")
    assert {m["id"] for m in pool} == {"meta/llama-5"}


def test_explicit_ids_bypass_filters():
    pool = _model_pool(_StubStore(MODELS), ["anthropic/claude-sonnet-5"], True, "2026-01-01")
    assert [m["id"] for m in pool] == ["anthropic/claude-sonnet-5"]


# --- exclusion disclosure: dropped-for-missing-metric models are reported ---

SCORED = [
    {"id": "a/old-scored", "display_name": "Old Scored", "release_date": "2026-01-01",
     "latest_scores": {"terminal-bench-2": {"value": 80.0}},
     "current_pricing": {"prompt_usd_mtok": 5.0}},
    {"id": "a/new-scored", "display_name": "New Scored", "release_date": "2026-05-01",
     "latest_scores": {"terminal-bench-2": {"value": 85.0}},
     "current_pricing": {"prompt_usd_mtok": 4.0}},
    {"id": "a/new-unscored", "display_name": "New Unscored", "release_date": "2026-06-09",
     "latest_scores": {}, "current_pricing": {"prompt_usd_mtok": 10.0}},
]


class _RenderStore(_StubStore):
    def list_benchmarks(self):
        return []


def test_bar_reports_excluded_models_newest_first():
    from newsboard.serve.concierge import _render
    result = _render(_RenderStore(SCORED), "bar", "Ranking", [], [],
                     "", "terminal-bench-2")
    assert result["status"] == "rendered" and result["bars"] == 2
    assert result["excluded_missing_metric"] == ["New Unscored"]


def test_scatter_reports_excluded_models():
    from newsboard.serve.concierge import _render
    result = _render(_RenderStore(SCORED), "scatter", "Tradeoff", [], [],
                     "prompt_price", "terminal-bench-2")
    assert result["status"] == "rendered" and result["points"] == 2
    assert result["excluded_missing_metric"] == ["New Unscored"]


def test_no_exclusion_key_when_all_covered():
    from newsboard.serve.concierge import _render
    result = _render(_RenderStore(SCORED[:2]), "bar", "Ranking", [], [],
                     "", "terminal-bench-2")
    assert "excluded_missing_metric" not in result
