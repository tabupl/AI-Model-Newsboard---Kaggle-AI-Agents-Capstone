---
name: authoring-dashboards
description: How to pick and configure the right newsboard dashboard template (comparison_table, scatter, bar, timeline, model_card) for a user request. Load this before calling render_dashboard whenever the choice of template, metrics, or models is not completely obvious.
---

# Authoring newsboard dashboards

The `render_dashboard` tool builds validated UI from a small template set.
Your job is choosing WHAT to show; the tool handles layout. Work through:

## 1. Pick the template from the user's intent

| User intent sounds like | Template | Notes |
|---|---|---|
| "compare X, Y, Z", "side by side", "which is better across…" | `comparison_table` | 2–8 models. The flagship view — default for any multi-model, multi-metric ask. |
| "is it worth the price", "cost vs quality", "tradeoff", two numeric metrics | `scatter` | one point per model; needs x_metric AND y_metric. |
| "rank", "top N", "leaderboard", "which is cheapest/best" (ONE metric) | `bar` | y_metric only; [] model_ids = top 12 automatically. |
| "over time", "history", "how did pricing change" | `timeline` | price history; 1–5 models. |
| "tell me about X", "details", "profile" (ONE model) | `model_card` | exactly one model id. |

If the answer is a single number or a yes/no, do NOT render — answer in prose.

## 2. Metric naming rules

- Benchmark metrics must be registry ids (call `list_benchmarks` when unsure):
  lmarena-text-elo, lmarena-vision-elo, lmarena-webdev-elo,
  aa-intelligence-index, aa-coding-index, gpqa-diamond, swe-bench-verified,
  terminal-bench-2, apex-agents, cursorbench, mmlu-pro, hle.
- Score coverage varies by recency: the newest frontier models often have
  apex-agents/cursorbench/aa-* scores weeks before terminal-bench-2 or
  swe-bench runs are published. If a requested metric excludes models the
  user clearly cares about, say so and offer the better-covered metric.
- Price metrics are pseudo-ids: `prompt_price`, `completion_price`
  (USD per million tokens). Valid anywhere a metric is accepted.
- For scatter, put price on x and capability on y (cost→quality reads
  left-to-right); models missing either metric are dropped automatically.

## 3. Choosing models

- Ids, display names, and aliases all resolve ("Claude Sonnet 5" works).
- For bar with [] model_ids the tool auto-selects the top 12 — prefer that
  over hand-picking when the user asked for a general ranking.
- If the user constrained the population, [] model_ids alone is WRONG — it
  ranks every model. Pass the filters: "open-weight/open-source models" →
  open_weights_only=true; "recent / last N months" → released_after with the
  cutoff date. Both apply only when model_ids is [].
- For constraints the filters can't express (modality, org, score floor),
  call `list_models` with the right arguments first and pass the returned
  ids; do not guess slugs.

## 4. Titles

Short, factual, no markdown syntax: "Terminal-Bench 2 vs prompt price",
"Frontier models: benchmarks & pricing". Never prefix with # characters.

## 5. After rendering

The dashboard streams to the user's screen automatically. Reply with one or
two sentences of INSIGHT (the outlier, the tradeoff, the winner) — never
recite the table row by row. If the tool reports models it could not
resolve, tell the user which ones.
