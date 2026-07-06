"""Curated benchmark registry (architecture.md §3).

Deliberately closed-world (~10 entries) rather than open-ended: scores are
only comparable across models if everyone is measured on the same named
benchmarks. Sources are all reproducible without paid keys:
- lmarena-*        LMArena leaderboard dataset (CC-BY-4.0, via datasets-server)
- aa-*             Artificial Analysis indices relayed by OpenRouter /models
- epoch-seeded     Epoch AI Benchmarking Hub CSVs (CC-BY, vendored in data/seed)
- mmlu-pro         filled by HF decentralized eval results during ingestion
"""

from newsboard.schemas import Benchmark

BENCHMARKS: list[Benchmark] = [
    Benchmark(
        id="lmarena-text-elo",
        name="LMArena Text Elo",
        unit="elo",
        description="Human-preference Elo from pairwise battles, text arena.",
        source="lmarena-ai/leaderboard-dataset (config=text)",
    ),
    Benchmark(
        id="lmarena-vision-elo",
        name="LMArena Vision Elo",
        unit="elo",
        description="Human-preference Elo, vision arena.",
        source="lmarena-ai/leaderboard-dataset (config=vision)",
    ),
    Benchmark(
        id="lmarena-webdev-elo",
        name="LMArena WebDev Elo",
        unit="elo",
        description="Human-preference Elo, web-development arena.",
        source="lmarena-ai/leaderboard-dataset (config=webdev)",
    ),
    Benchmark(
        id="aa-intelligence-index",
        name="AA Intelligence Index",
        unit="index",
        description="Artificial Analysis composite intelligence index.",
        source="OpenRouter /api/v1/models benchmarks.artificial_analysis",
    ),
    Benchmark(
        id="aa-coding-index",
        name="AA Coding Index",
        unit="index",
        description="Artificial Analysis composite coding index.",
        source="OpenRouter /api/v1/models benchmarks.artificial_analysis",
    ),
    Benchmark(
        id="aa-agentic-index",
        name="AA Agentic Index",
        unit="index",
        description="Artificial Analysis composite agentic index — covers "
        "frontier models within days of release.",
        source="Artificial Analysis API v2 (vendored snapshot / AA_API_KEY)",
    ),
    Benchmark(
        id="gpqa-diamond",
        name="GPQA Diamond",
        unit="percent",
        description="Graduate-level science QA, diamond split.",
        source="Epoch AI Benchmarking Hub (CC-BY)",
    ),
    Benchmark(
        id="swe-bench-verified",
        name="SWE-bench Verified",
        unit="percent",
        description="Real-world software issue resolution, verified subset.",
        source="Epoch AI Benchmarking Hub (CC-BY)",
    ),
    Benchmark(
        id="terminal-bench-2",
        name="Terminal-Bench 2",
        unit="percent",
        description="Agentic terminal/CLI task completion, v2.0 leaderboard. "
        "Best score across agent harnesses.",
        source="Epoch AI Benchmarking Hub (CC-BY) / tbench.ai",
    ),
    Benchmark(
        id="apex-agents",
        name="APEX Agents",
        unit="percent",
        description="Long-horizon agentic task completion (APEX), Pass@1. "
        "Covers frontier models weeks before other agentic leaderboards.",
        source="Epoch AI Benchmarking Hub (CC-BY)",
    ),
    Benchmark(
        id="cursorbench",
        name="CursorBench",
        unit="percent",
        description="Real-repo coding-agent tasks (Cursor's harness). Best "
        "score across reasoning-effort levels.",
        source="Epoch AI Benchmarking Hub (CC-BY) / cursor.com/cursorbench",
    ),
    Benchmark(
        id="mmlu-pro",
        name="MMLU-Pro",
        unit="percent",
        description="Harder multi-task language understanding (10-choice).",
        source="HF decentralized eval results (.eval_results)",
    ),
    Benchmark(
        id="hle",
        name="Humanity's Last Exam",
        unit="percent",
        description="Frontier multi-domain exam of expert-written questions.",
        source="Epoch AI Benchmarking Hub (CC-BY)",
    ),
]

BENCHMARK_ORDER = [b.id for b in BENCHMARKS]
