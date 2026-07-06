"""`newsboard-seed` entrypoint — populate a database from keyless sources.

Order matters: OpenRouter first (it creates the model docs and the alias
index), then LMArena and Epoch scores are matched against those models by
name. Unmatched leaderboard names are reported, not guessed — wrong joins are
worse than missing scores. Everything writes through the same schema-validated
Store methods the MCP write tools use.

Run for the judge demo:      newsboard-seed --database demo
Run for the live database:   newsboard-seed --database "(default)"
"""

from __future__ import annotations

import argparse
import time
from datetime import datetime, timezone
from pathlib import Path

from newsboard.config import Mode, Settings
from newsboard.registry import BENCHMARKS
from newsboard.schemas import Digest
from newsboard.seed import aa, epoch, lmarena, openrouter
from newsboard.store import Store

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[3] / "data" / "seed" / "epoch"


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the newsboard database")
    parser.add_argument("--database", default="demo")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    args = parser.parse_args()

    base = Settings.from_env()
    store = Store(Settings(mode=Mode.PIPELINE, project=base.project, database=args.database))
    run_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    started = time.monotonic()
    counts: dict[str, int] = {}
    unmatched: dict[str, list[str]] = {}

    print(f"Seeding database '{args.database}' in project '{store._settings.project}'")

    # 1. Benchmark registry — closed-world, so scores validate against it.
    for benchmark in BENCHMARKS:
        store.put_benchmark(benchmark)
    counts["benchmarks"] = len(BENCHMARKS)

    # 2. OpenRouter snapshot: model spine + pricing + AA indices.
    candidates = openrouter.to_candidates(openrouter.fetch_models(), as_of=run_date)
    counts["models"] = len(candidates)
    counts["aa_scores"] = 0
    for i, (model, pricing, scores) in enumerate(candidates, 1):
        store.upsert_model(model)
        if pricing is not None:
            store.record_price(model.id, pricing)
        for score in scores:
            store.record_score(score)
            counts["aa_scores"] += 1
        if i % 50 == 0:
            print(f"  openrouter: {i}/{len(candidates)} models")

    # 3. Name matcher over everything just written (slugs, names, aliases).
    matcher = Store.build_matcher(store.all_models())

    # 4. Leaderboard scores. Resolution first, writes after: two external
    # names can resolve to one model ("o1" exactly, "o1-preview" via a
    # stripped variant) — the tighter match wins, higher value breaks ties.
    tier_rank = {"exact": 0, "variant": 1, "fuzzy": 2}
    pending: dict[tuple[str, str], tuple[int, Score]] = {}
    unmatched = {"lmarena": [], "epoch": [], "aa": []}

    def propose(source_key: str, names: list[str], score: Score) -> None:
        """First matching probe wins; later probes are fallbacks (display
        name, then slug/version stem)."""
        model_id = tier = None
        for name in names:
            if name:
                model_id, tier = matcher.match_tiered(name)
                if model_id:
                    break
        if model_id is None:
            unmatched[source_key].append(names[0])
            return
        key = (model_id, score.benchmark_id)
        candidate = (tier_rank[tier], score.model_copy(update={"model_id": model_id}))
        held = pending.get(key)
        if (
            held is None
            or candidate[0] < held[0]
            or (candidate[0] == held[0] and candidate[1].value > held[1].value)
        ):
            pending[key] = candidate

    for config, benchmark_id in lmarena.CONFIG_TO_BENCHMARK.items():
        for name, score in lmarena.to_scores(lmarena.fetch_rows(config), benchmark_id):
            propose("lmarena", [name], score)
        print(f"  lmarena/{config}: resolved")
    for benchmark_id, rows in epoch.load_scores(args.data_dir).items():
        for row in rows:
            propose("epoch", [row.name, row.version_stem], epoch.to_score(row, benchmark_id))
        print(f"  epoch/{benchmark_id}: resolved")
    # Artificial Analysis: vendored snapshot when present (keyless path stays
    # complete); absent snapshot just means fewer scores, not a failure.
    if aa.SNAPSHOT.exists():
        for probes, score in aa.to_scores(aa.load_snapshot(), as_of=run_date):
            propose("aa", probes, score)
        print("  aa: resolved")

    count_key = {"lmarena": "lmarena_scores", "artificial-analysis": "aa_named_scores"}
    counts["lmarena_scores"] = counts["epoch_scores"] = counts["aa_named_scores"] = 0
    for _, score in pending.values():
        store.record_score(score)
        counts[count_key.get(score.source, "epoch_scores")] += 1
    print(f"  scores written: {len(pending)}")

    # 6. Digest + run record (whats_new and observability are digest-backed).
    body = (
        f"Seed run {run_date}: {counts['models']} models from the OpenRouter "
        f"snapshot with current pricing; {counts['aa_scores']} Artificial Analysis "
        f"index scores; {counts['lmarena_scores']} LMArena Elo ratings; "
        f"{counts['epoch_scores']} named-benchmark scores from Epoch AI; "
        f"{counts['aa_named_scores']} Artificial Analysis benchmark scores."
    )
    store.write_digest(Digest(date=run_date, body=body, counts=counts))
    store.record_ingestion_run(
        f"seed-{run_date}",
        {
            "kind": "seed",
            "date": run_date,
            "counts": counts,
            "unmatched": {k: sorted(set(v)) for k, v in unmatched.items()},
            "duration_s": round(time.monotonic() - started, 1),
        },
    )

    print(f"\nDone in {round(time.monotonic() - started, 1)}s: {counts}")
    for source, names in unmatched.items():
        uniq = sorted(set(names))
        print(f"  unmatched {source}: {len(uniq)}")
        for name in uniq[:15]:
            print(f"    - {name}")


if __name__ == "__main__":
    main()
