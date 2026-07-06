# Vendored Epoch AI benchmark data

Six CSVs from the Epoch AI **AI Benchmarking Hub**, retrieved 2026-07-06 from
<https://epoch.ai/data/benchmark_data.zip> and vendored here so the seed
pipeline is reproducible without any API keys (see `specs/architecture.md` §3).
Epoch publishes updates roughly quarterly; refresh by re-downloading the zip
and replacing these files.

| File | Feeds benchmark |
| --- | --- |
| `gpqa_diamond.csv` | `gpqa-diamond` |
| `swe_bench_verified.csv` | `swe-bench-verified` |
| `terminalbench_external.csv` | `terminal-bench-2` (tbench.ai 2.0 leaderboard collation) |
| `hle_external.csv` | `hle` |
| `apex_agents_external.csv` | `apex-agents` (covers frontier releases fastest) |
| `cursorbench_external.csv` | `cursorbench` (per reasoning-effort rows; best wins) |

## License & attribution

Data © Epoch AI, licensed [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/).

> Epoch AI, 'AI Benchmarking Hub'. Published online at epoch.ai.
> Retrieved from <https://epoch.ai/benchmarks> [online resource].
