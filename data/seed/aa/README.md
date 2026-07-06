# Vendored Artificial Analysis snapshot

`language_models.json` is the raw response of
`GET https://artificialanalysis.ai/api/v2/language/models/free`, vendored so
the keyless seed path reproduces our exact benchmark data without an AA
account. Refresh with a free API key (artificialanalysis.ai → Insights
Platform → API keys):

```bash
curl -s -H "x-api-key: $AA_API_KEY" \
  https://artificialanalysis.ai/api/v2/language/models/free \
  > data/seed/aa/language_models.json
```

Only the evaluations mapped in `src/newsboard/seed/aa.py` are consumed
(GPQA Diamond, HLE, and the AA intelligence/coding/agentic indices).
AA's `terminalbench_v2_1` is deliberately not mapped onto our
`terminal-bench-2` column — different harness version, incomparable numbers.

## Attribution

Data source: [Artificial Analysis](https://artificialanalysis.ai) —
attribution is required by their API terms across all tiers. The app's
benchmark registry records AA as the per-score `source`, and score
`source_url`s link back to artificialanalysis.ai model pages.
