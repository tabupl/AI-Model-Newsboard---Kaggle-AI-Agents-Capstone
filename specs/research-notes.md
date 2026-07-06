# Research Notes — verified API & SDK facts (2026-07-02)

Companion to `architecture.md`. These facts were verified by live API calls or official docs on
2026-07-02; a fresh agent should trust them over training data and NOT re-research unless something
fails. Items marked ⚠ were flagged as unverified or fragile.

## Hugging Face Hub

- List: `GET https://huggingface.co/api/models?pipeline_tag=text-generation&sort=createdAt&direction=-1&limit=100`
  - `sort` ∈ createdAt | lastModified | downloads | likes | trendingScore; `filter=` matches any tag
    (e.g. `filter=model-index`); `expand[]=` repeatable (cardData, createdAt, downloads, …) but
    **cannot combine with `full=true`**.
  - List items: `id`, `likes`, `downloads`, `tags` (incl. `license:*`, `base_model:*`, `arxiv:<id>`),
    `pipeline_tag`, `library_name`, `createdAt`, `trendingScore`.
- Detail: `GET /api/models/{org}/{name}` → `cardData` (parsed YAML incl. `model-index` benchmark
  results: `results[] → {task, dataset, metrics[{type, value, verified}], source}`), `config`,
  `safetensors` (param counts), `gated`, `lastModified`.
- Model card body is NOT in the API — fetch `https://huggingface.co/{org}/{name}/raw/main/README.md`
  (resolver URL = highest rate-limit bucket).
- **Decentralized eval results** (new standard, "work in progress"): model repos store scores in
  `.eval_results/*.yaml` (`dataset.id`, `dataset.task_id`, `value`, `date`, `source`); benchmark
  dataset repos register via `eval.yaml` (MMLU-Pro, GPQA, HLE, GSM8K already registered).
  Docs: https://huggingface.co/docs/hub/eval-results
- Rate limits (per 5-min window, buckets API / resolvers / pages): anon 500/3000/100; free
  authenticated 1000/5000/200. Always send `HF_TOKEN`. 429s carry `RateLimit` headers;
  `huggingface_hub>=1.2.0` auto-retries.
- Open LLM Leaderboard: retired March 2025. Frozen final data: dataset
  `open-llm-leaderboard/contents` (⚠ datasets-server `/rows` with `config=default&split=train`
  returned empty — config name likely differs; only useful for pre-2025 models anyway).

## OpenRouter

- `GET https://openrouter.ai/api/v1/models` — live-verified: 338 models, ~500 KB, **worked without
  auth** (⚠ docs claim bearer required — code must tolerate both).
- Per-model fields: `id`, `canonical_slug` (date-versioned), **`hugging_face_id`** (nullable — our
  entity-resolution join key), `name`, `created` (unix ts — new-model signal for closed models),
  `context_length`, `architecture.modality` (e.g. `"text+image->text"`, plus `input_modalities`/
  `output_modalities`), `pricing` (**strings, USD per single token** — convert to $/Mtok:
  `prompt`, `completion`, `request`, `image`, `input_cache_read`, `input_cache_write`),
  `top_provider.max_completion_tokens`, `supported_parameters`, `knowledge_cutoff`, and
  **`benchmarks`**: `artificial_analysis{intelligence_index, coding_index, agentic_index}` +
  `design_arena` (elo/win_rate/rank).
- Useful params: `q`, `category`, `min_price`/`max_price`, `sort` (`newest`, `most-popular`, …).
  Per-provider pricing: `GET /api/v1/models/{slug}/endpoints`.
- Rankings (personal mode only, needs key): `GET /api/v1/datasets/rankings-daily?start_date=&end_date=`
  → per-day top-50 by `total_tokens`; 30 req/min, 500 req/day.

## LMArena (primary Elo source)

- Official HF dataset `lmarena-ai/leaderboard-dataset`, **CC-BY-4.0**, last updated 2026-06-30.
- Query without downloading:
  `GET https://datasets-server.huggingface.co/rows?dataset=lmarena-ai%2Fleaderboard-dataset&config=text&split=latest&offset=0&length=100`
  - `config` ∈ text | text_style_control | vision | webdev | search | document | … ;
    `split` ∈ latest | full (historical snapshots).
  - Row schema: `model_name`, `organization`, `license`, `rating` (Elo), `rating_lower/upper`,
    `variance`, `vote_count`, `rank`, `category`, `leaderboard_publish_date`.
  - ⚠ `model_name` is a display name — needs fuzzy/LLM matching to our canonical slugs.

## Epoch AI (named-benchmark seed)

- CC-BY CSV/ZIP from https://epoch.ai/benchmarks/use-this-data (also `pip install epochai`).
- Cross-vendor GPQA, SWE-bench Verified, Terminal-Bench scores. ZIP last updated Apr 2026 —
  quarterly-ish cadence → vendor as static seed in `data/seed/`, don't poll.
- Terminal-Bench 2 also has an HF mirror `harborframework/terminal-bench-2-leaderboard`
  (⚠ maintenance cadence unverified) and official leaderboard at tbench.ai.

## arXiv

- `GET https://export.arxiv.org/api/query?search_query=(cat:cs.CL+OR+cat:cs.LG+OR+cat:cs.AI)+AND+(ti:%22language+model%22+OR+abs:LLM)&sortBy=submittedDate&sortOrder=descending&start=0&max_results=100`
- Field prefixes `ti:` `abs:` `au:` `cat:` `all:`; booleans AND/OR/ANDNOT; Atom XML response.
- Etiquette: 1 request / 3 s, single connection, no auth. HF `arxiv:<id>` tags give paper↔model joins.

## Hacker News (Algolia)

- `GET https://hn.algolia.com/api/v1/search_by_date?query="<model name>"&tags=story&numericFilters=points>100&hitsPerPage=20`
  (live-verified). `numericFilters` supports `created_at_i>epoch`, `points>`, `num_comments>`
  (comma = AND); `restrictSearchableAttributes=title` for title-only matching.
- Full thread with comments: `GET /api/v1/items/{objectID}`.
- No auth; courtesy limit 10,000 req/hr/IP.

## Artificial Analysis (post-competition upgrade only)

- `https://artificialanalysis.ai/api/v2`, `x-api-key` header, free tier 1,000 req/day, attribution
  required, some endpoints paid-only. Excluded from judge path (key friction).

## A2UI + ADK integration

- Spec v0.9 current (v1.0 RC pending); repo github.com/a2ui-project/a2ui (~15.6k stars); site a2ui.org.
- v0.8→v0.9 message renames: `beginRendering`→`createSurface`, `surfaceUpdate`→`updateComponents`,
  `dataModelUpdate`→`updateDataModel`; catalog "standard"→"basic"; `MultipleChoice`→`ChoicePicker`.
- Basic catalog = 18 components (Row, Column, List, Text, Image, Icon, Divider, Card, Modal, Tabs,
  Video, AudioPlayer, Button, TextField, CheckBox, Slider, DateTimeInput, ChoicePicker).
  **No table or chart component** → we bring a custom catalog (see architecture.md §7).
- Components are a flat id-referenced adjacency list; `createSurface` names the root; interactivity
  via `action.event.name`; data binding via path refs (`{"text": {"path": "/title"}}`) resolved by
  `updateDataModel` — structure once, data updates thereafter (this is our "live" mechanism).
- PyPI `a2ui-agent-sdk==0.3.0` requires `google-adk>=1.28.1`, `a2ui-core>=0.1.0`,
  `a2a-sdk>=0.3.0,<0.4.0` — consistent with our ADK 1.31.x pin (ADK 2.x conflicts, see AGENTS.md).
- Key classes: `A2uiSchemaManager` (builds catalog-aware system prompt + validator; retry on
  `jsonschema.ValidationError`), `parse_response()` for `<a2ui-json>` blocks, and for
  tool-as-template: `A2aAgentExecutorConfig(event_converter=A2uiPartConverter(catalog,
  bypass_tool_check=True))` — the tool stays a plain Python function returning the A2UI structure.
- Renderers: official Lit web components + Angular (React planned). We use Lit.
- Transport: JSONL over SSE; A2UI is formally an A2A extension but emitting A2UI does NOT require
  publishing an A2A endpoint.
- Worked ADK walkthrough: https://atamel.dev/posts/2026/03-30_a2ui_with_adk/

## Course-whitepaper hooks for the writeup (Day files in .agents/skills/capstone-helper/resources/)

- Day 5 has the ~40-line MCP server example with the read-only guard pattern we mirror; also the
  Policy Server pattern (structural + semantic gating) our dual mode maps to.
- Day 4 threat vocabulary to cite: indirect prompt injection (our ingestion is the canonical case),
  invisible payloads (zero-width/homoglyph — we sanitize), Denial of Wallet (our demo budget
  breaker), confused deputy, MCP spoofing; "Context-as-a-Perimeter".
- Day 2 A2UI security quote: agents "can only request components the renderer's catalog already
  trusts"; tool-vs-LLM UI decision table; "RAG for tools" / small tool surface (Day 3: 18.2%
  accuracy drop from tool proliferation).
- Day 3 skills: `SkillToolset` programmatic loading in ADK; "MCP is reach, Skills are know-how";
  3 positive + 3 negative trigger evals, 90% trigger accuracy target.
- Day 1 lines: "Agent = Model + Harness"; "most agent failures are configuration failures";
  tests verify deterministic parts, evals the non-deterministic.
