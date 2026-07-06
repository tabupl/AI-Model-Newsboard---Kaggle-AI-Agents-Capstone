"""The newsboard MCP server (architecture.md §6).

The ONLY access path to the model database — used by the runtime agents, the
ingestion pipeline, and external MCP clients alike. The tool surface is kept
small and every parameter is structured/typed: there are no raw query strings,
so there is no query injection by construction.

Tool docstrings double as the descriptions LLM callers see — they are written
for the model, not just for humans.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from newsboard.config import Settings
from newsboard.mcp_server import policy
from newsboard.registry import BENCHMARK_ORDER
from newsboard.schemas import Digest, Mention, ModelDoc, Pricing, Score
from newsboard.store import Store

INSTRUCTIONS = """\
Newsboard tracks AI model releases: metadata, benchmark scores, API pricing,
and community discussion. Model ids are canonical "org/model" slugs
(e.g. "anthropic/claude-sonnet-5"); display names and common aliases also
resolve. Prices are USD per million tokens. Use list_benchmarks to discover
valid benchmark ids before filtering or comparing on scores.
"""


def _model_row(m: dict) -> dict:
    """Compact projection for list/compare responses (dashboards bind to it)."""
    pricing = m.get("current_pricing") or {}
    return {
        "id": m["id"],
        "display_name": m.get("display_name"),
        "organization": m.get("organization"),
        "release_date": m.get("release_date"),
        "open_weights": m.get("open_weights"),
        "context_length": m.get("context_length"),
        "prompt_usd_mtok": pricing.get("prompt_usd_mtok"),
        "completion_usd_mtok": pricing.get("completion_usd_mtok"),
        "scores": {
            bid: entry.get("value")
            for bid, entry in (m.get("latest_scores") or {}).items()
        },
    }


def _ordered_benchmarks(benchmark_ids: set[str]) -> list[str]:
    """Registry order first (stable columns), unknown ids appended sorted."""
    ordered = [b for b in BENCHMARK_ORDER if b in benchmark_ids]
    ordered += sorted(benchmark_ids - set(ordered))
    return ordered


def build_server(
    settings: Settings | None = None,
    host: str = "127.0.0.1",
    port: int = 8080,
) -> FastMCP:
    settings = settings or Settings.from_env()
    store = Store(settings)
    mcp = FastMCP(
        "newsboard",
        instructions=INSTRUCTIONS,
        host=host,
        port=port,
    )

    # -- read tools (registered in every mode) -------------------------------

    @mcp.tool()
    def list_models(
        released_after: str | None = None,
        released_before: str | None = None,
        modality: str | None = None,
        open_weights: bool | None = None,
        max_prompt_price: float | None = None,
        min_score_benchmark: str | None = None,
        min_score_value: float | None = None,
        sort: Literal["release_date", "prompt_price", "score"] = "release_date",
        limit: int = 25,
    ) -> dict:
        """Filter and rank tracked AI models.

        Dates are ISO "YYYY-MM-DD". `modality` matches input or output
        (e.g. "image", "audio"). `max_prompt_price` is USD per million prompt
        tokens. To filter by benchmark, set BOTH min_score_benchmark (a
        benchmark id from list_benchmarks) and min_score_value; models without
        that score are excluded. sort="score" ranks by min_score_benchmark
        (descending), "prompt_price" ascending, "release_date" newest first.
        Returns at most `limit` (cap 50) rows plus the total match count.
        """
        if (min_score_benchmark is None) != (min_score_value is None):
            raise ToolError(
                "min_score_benchmark and min_score_value must be set together"
            )
        if sort == "score" and min_score_benchmark is None:
            raise ToolError("sort='score' requires min_score_benchmark")
        limit = max(1, min(limit, 50))  # row cap: demo-mode cost containment

        models = store.all_models()
        selected = []
        for m in models:
            if released_after and (m.get("release_date") or "") <= released_after:
                continue
            if released_before and (m.get("release_date") or "~") >= released_before:
                continue
            if modality is not None:
                mods = m.get("modalities") or {}
                if modality not in mods.get("input", []) + mods.get("output", []):
                    continue
            if open_weights is not None and m.get("open_weights") != open_weights:
                continue
            if max_prompt_price is not None:
                price = (m.get("current_pricing") or {}).get("prompt_usd_mtok")
                if price is None or price > max_prompt_price:
                    continue
            if min_score_benchmark is not None:
                entry = (m.get("latest_scores") or {}).get(min_score_benchmark)
                if entry is None or entry.get("value", 0) < min_score_value:
                    continue
            selected.append(m)

        if sort == "prompt_price":
            selected.sort(
                key=lambda m: (
                    (m.get("current_pricing") or {}).get("prompt_usd_mtok") is None,
                    (m.get("current_pricing") or {}).get("prompt_usd_mtok") or 0,
                )
            )
        elif sort == "score":
            selected.sort(
                key=lambda m: m["latest_scores"][min_score_benchmark]["value"],
                reverse=True,
            )
        else:
            selected.sort(key=lambda m: m.get("release_date") or "", reverse=True)

        return {
            "total_matches": len(selected),
            "models": [_model_row(m) for m in selected[:limit]],
        }

    @mcp.tool()
    def get_model(id_or_alias: str) -> dict:
        """Full detail for one model: metadata, latest benchmark scores,
        current pricing, and top community mentions. Accepts a canonical
        "org/model" slug, a display name, or a known alias."""
        model = store.get_model(id_or_alias)
        if model is None:
            raise ToolError(f"no model found for '{id_or_alias}'")
        model["top_mentions"] = store.get_mentions(model["id"], limit=5)
        return model

    @mcp.tool()
    def compare_models(
        model_ids: list[str], benchmark_ids: list[str] | None = None
    ) -> dict:
        """Aligned comparison matrix for 2-8 models — the payload comparison
        dashboards bind to. Each id may be a slug, display name, or alias.
        Without benchmark_ids, compares on every benchmark any of the models
        has a score for. Unresolvable ids are reported in "not_found"."""
        if not 2 <= len(model_ids) <= 8:
            raise ToolError("compare_models takes between 2 and 8 model ids")

        resolved, not_found = [], []
        for mid in model_ids:
            model = store.get_model(mid)
            (resolved if model else not_found).append(model or mid)
        if len(resolved) < 2:
            raise ToolError(f"fewer than 2 ids resolved; unknown: {not_found}")

        if benchmark_ids is None:
            benchmark_ids = _ordered_benchmarks(
                {bid for m in resolved for bid in (m.get("latest_scores") or {})}
            )
        registry = {b["id"]: b for b in store.list_benchmarks()}
        return {
            "benchmarks": [
                {
                    "id": bid,
                    "name": registry.get(bid, {}).get("name", bid),
                    "unit": registry.get(bid, {}).get("unit"),
                    "higher_is_better": registry.get(bid, {}).get(
                        "higher_is_better", True
                    ),
                }
                for bid in benchmark_ids
            ],
            "models": [
                _model_row(m)
                | {
                    "scores": {
                        bid: ((m.get("latest_scores") or {}).get(bid) or {}).get(
                            "value"
                        )
                        for bid in benchmark_ids
                    }
                }
                for m in resolved
            ],
            "not_found": not_found,
        }

    @mcp.tool()
    def get_price_history(model_id: str) -> dict:
        """Dated API pricing history for one model (USD per million tokens),
        oldest first. Feeds price-over-time timelines."""
        model = store.get_model(model_id)
        if model is None:
            raise ToolError(f"no model found for '{model_id}'")
        return {"model_id": model["id"], "history": store.get_price_history(model["id"])}

    @mcp.tool()
    def get_community_pulse(model_id: str) -> dict:
        """Community discussion for one model: Hacker News threads (with
        sentiment summaries where available) and related arXiv papers,
        highest-signal first."""
        model = store.get_model(model_id)
        if model is None:
            raise ToolError(f"no model found for '{model_id}'")
        return {"model_id": model["id"], "mentions": store.get_mentions(model["id"])}

    @mcp.tool()
    def whats_new(since_days: int = 7) -> dict:
        """What changed recently: daily ingestion digests plus models first
        seen in the window. since_days is capped at 30."""
        since_days = max(1, min(since_days, 30))
        now = datetime.now(timezone.utc)
        cutoff_date = (now - timedelta(days=since_days)).strftime("%Y-%m-%d")
        new_models = [
            _model_row(m)
            for m in store.all_models()
            if (m.get("first_seen") or "") >= cutoff_date
        ]
        new_models.sort(key=lambda m: m.get("release_date") or "", reverse=True)
        return {
            "since": cutoff_date,
            "digests": store.digests_since(cutoff_date),
            "new_models": new_models[:50],
        }

    @mcp.tool()
    def list_benchmarks() -> dict:
        """The curated benchmark registry: valid benchmark ids with name,
        unit (percent | elo | index), direction, and data source. Call this
        before filtering or comparing on scores."""
        benchmarks = store.list_benchmarks()
        order = {bid: i for i, bid in enumerate(BENCHMARK_ORDER)}
        benchmarks.sort(key=lambda b: order.get(b["id"], len(order)))
        return {"benchmarks": benchmarks}

    # -- write tools (surface-minimized: never registered in demo mode) ------

    if policy.write_allowed(settings.mode):

        @mcp.tool()
        def upsert_model(model: ModelDoc) -> dict:
            """Create or update a model record. Merge-safe: aliases and
            source ids accumulate, None fields never erase existing data.
            `id` must be the canonical "org/model" slug."""
            policy.assert_write_allowed(settings.mode, "upsert_model")
            return store.upsert_model(model)

        @mcp.tool()
        def record_score(score: Score) -> dict:
            """Append a benchmark score. benchmark_id must exist in the
            registry (see list_benchmarks). The latest dated score per
            (model, benchmark) is denormalized for comparisons."""
            policy.assert_write_allowed(settings.mode, "record_score")
            if score.benchmark_id not in {b["id"] for b in store.list_benchmarks()}:
                raise ToolError(
                    f"unknown benchmark_id '{score.benchmark_id}' — "
                    "scores are only accepted for registry benchmarks"
                )
            return store.record_score(score)

        @mcp.tool()
        def record_price(model_id: str, pricing: Pricing) -> dict:
            """Record current API pricing (USD per million tokens) for a
            model; keeps dated history and refreshes current_pricing."""
            policy.assert_write_allowed(settings.mode, "record_price")
            store.record_price(model_id, pricing)
            return {"model_id": model_id, "as_of": pricing.as_of}

        @mcp.tool()
        def record_mention(mention: Mention) -> dict:
            """Record a community mention (HN thread or arXiv paper) for a
            model. Idempotent per (model, kind, url)."""
            policy.assert_write_allowed(settings.mode, "record_mention")
            store.record_mention(mention)
            return {"model_id": mention.model_id, "url": mention.url}

        @mcp.tool()
        def write_digest(digest: Digest) -> dict:
            """Write the daily 'what's new' digest (doc id = ISO date)."""
            policy.assert_write_allowed(settings.mode, "write_digest")
            store.write_digest(digest)
            return {"date": digest.date}

    return mcp
