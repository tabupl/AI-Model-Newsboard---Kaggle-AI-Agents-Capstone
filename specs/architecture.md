# Architecture Spec — AI Model Newsboard Agent

> Source of truth for system design. Code is disposable; this spec is not.
> Status: v1 agreed 2026-07-02; wording reviewed 2026-07-07 to distinguish implemented v1 behavior from post-v1 stretch work.

## 1. Why (one paragraph)

Keeping up with AI model releases means juggling HF trending pages, OpenRouter pricing tables,
leaderboards, arXiv, and HN threads. This agent ingests all of it daily into one database, fronted by
a custom MCP server, and answers questions like *"LLMs under 3 months old with >60% on
Terminal-Bench 2 — compare scores and API cost"* with an interactive comparison dashboard generated
from natural language (A2UI). Rubric concepts demonstrated: ADK multi-agent system, MCP server,
Agent Skills, Security features (dual-mode deployment), Deployability (Cloud Run) — plus Antigravity
for the capstone video.

## 2. System topology

```
                       ┌──────────────────────────────────────────────┐
 Cloud Scheduler ──────▶ Cloud Run JOB: ingestion pipeline (ADK)      │
   (daily 06:00 UTC)   │  ParallelAgent[hf, openrouter, arxiv]        │
                       │   → curator (entity resolution, normalize)   │
                       │   → community-pulse (HN)  → digest writer    │
                       └───────────────┬──────────────────────────────┘
                                       │ writes via MCP write tools
                                       ▼
                          Firestore  ──[live db]───[demo db (seeded snapshot)]
                                       ▲                    ▲
                       ┌───────────────┴──────┐  ┌──────────┴───────────┐
                       │ Cloud Run SVC:       │  │ Cloud Run SVC:       │
                       │ personal (IAM auth)  │  │ public demo (no auth)│
                       │ full HTTP MCP        │  │ chat/dashboard only  │
                       │ Gemini Pro           │  │ Gemini Flash,        │
                       └──────────┬───────────┘  │ rate+budget limits   │
                                  │              └──────────┬───────────┘
        same container image, MODE env selects behavior     │
                                  ▼                         ▼
                   FastAPI app: chat UI + A2UI Lit renderer (SSE/JSONL)
                                + MCP streamable-HTTP at /mcp (personal)
                                + stdio entrypoint for local MCP clients
```

One container image, three entrypoints: `serve` (both services, `NEWSBOARD_MODE=demo|personal`),
`ingest` (job), `mcp-stdio` (local MCP clients, post-competition daily use).

## 3. Data sources & ingestion (decided)

All API-only, no scraping. Verified endpoints as of 2026-07-02:

```yaml
sources:
  huggingface_hub:            # open-weight releases + metadata
    discover: GET /api/models?sort=createdAt&direction=-1  (+ trendingScore pass)
    detail:   GET /api/models/{org}/{name}   # cardData, safetensors params, model-index, tags
    card:     GET /{org}/{name}/raw/main/README.md   # resolver bucket = highest rate limit
    eval_yaml: planned post-v1: .eval_results/*.yaml  # HF decentralized eval results
    auth: HF_TOKEN (free tier, 1000 req / 5 min — ample for daily job)
    joins: tags carry arxiv:<id> and license:*; OpenRouter carries hugging_face_id
  openrouter:                 # THE signal for closed/frontier models + pricing + free benchmarks
    models: GET /api/v1/models      # created ts, pricing per token, modalities, context,
                                    # benchmarks{artificial_analysis, design_arena}, hugging_face_id
    note: works anonymously today; docs claim bearer auth — code must tolerate either
    rankings: /api/v1/datasets/rankings-daily  # needs key → personal mode only, optional
  lmarena:                    # human-preference Elo, official + no keys
    dataset: lmarena-ai/leaderboard-dataset (CC-BY-4.0) via datasets-server
    query: GET https://datasets-server.huggingface.co/rows?dataset=...&config=text&split=latest
    configs: [text, vision, webdev]   # keep it to three headline arenas
  epoch_ai:                   # named-benchmark scores (GPQA, SWE-bench V, Terminal-Bench...)
    access: CC-BY CSV download, quarterly-ish cadence
    role: vendored seed snapshot in repo (data/seed/) — judge-reproducible without keys
  arxiv:                      # papers
    query: export.arxiv.org/api/query?search_query=(cat:cs.CL OR cs.LG OR cs.AI)...&sortBy=submittedDate
    etiquette: 1 req / 3 s — trivial at daily cadence
  hackernews_algolia:         # community opinions
    query: /api/v1/search_by_date?query="<model name>"&tags=story&numericFilters=points>50
    thread: /api/v1/items/{id}   # top comments → LLM sentiment summary
  artificial_analysis_api:    # OPTIONAL personal-mode upgrade post-competition (free key, 1k req/day)
    status: deliberately excluded from judge path (key friction)
```

Benchmark strategy (the hard problem, decided): **LMArena dataset (primary, fresh, official) +
OpenRouter `benchmarks` field (AA indices, zero extra calls) + vendored Epoch AI CSV seed (named
benchmarks incl. Terminal-Bench 2)** — all reproducible by judges with zero paid keys. HF
`model-index` is ingested opportunistically for open-weight models; `.eval_results` YAML ingestion
is a post-v1 extension. Curated benchmark registry (~10 entries) rather than open-ended:
lmarena-text-elo, lmarena-vision-elo, lmarena-webdev-elo, aa-intelligence-index, aa-coding-index,
gpqa-diamond, swe-bench-verified, terminal-bench-2, mmlu-pro, hle. (Epoch's zip has no MMLU-Pro
file — verified 2026-07-02 — so `mmlu-pro` is registry-ready but sparse/null until a source such as
HF `.eval_results` or AA paid-tier data is wired; Epoch seeds gpqa-diamond, swe-bench-verified,
terminal-bench-2, hle.)

## 4. Data model (Firestore, native mode)

Dataset is small (10³ docs); design for cheap reads, not scale. The MCP server may over-fetch and
filter in Python — avoids composite-index sprawl and Firestore's join-free query limits.

```yaml
collections:
  models:                 # id = canonical slug "anthropic/claude-sonnet-5"; stored doc id
                          # encodes "/" as "__" (Firestore doc ids can't contain slashes)
    display_name: str
    organization: str
    release_date: date          # best-of: OR created ts, HF createdAt, paper date
    modalities: {input: [text, image, ...], output: [...]}
    open_weights: bool
    params_b: float | null      # from HF safetensors
    license: str | null
    context_length: int
    summary: str                # LLM-written, 2-3 sentences, from model card / announcement
    aliases: [str]              # names seen across sources; feeds get_model(id_or_alias)
                                # and the cross-source matcher (repeat runs converge)
    source_ids: {hf: str|null, openrouter: str|null, lmarena: str|null, arxiv: [str]}
    current_pricing: {prompt_usd_mtok, completion_usd_mtok, cache_read_usd_mtok, as_of}
    latest_scores: {<benchmark_id>: {value, date, source_url}}   # denormalized for 1-read compares
    first_seen: ts
    last_updated: ts
  models/{id}/price_history:  # {date, prompt_usd_mtok, completion_usd_mtok, source}
  benchmarks:             # curated registry, doc id = benchmark slug
    name: str; unit: enum[percent, elo, index]; higher_is_better: bool; description: str; source: str
  scores:                 # append-only flat log; latest denormalized onto models
    model_id: str; benchmark_id: str; value: float; date: date; source: str; source_url: str
  mentions:               # community & papers
    model_id: str; kind: enum[hn_thread, arxiv_paper]; title: str; url: str
    points: int|null; num_comments: int|null; published_at: ts
    sentiment: str|null   # LLM summary, hn only
  digests:                # doc id = run date; "what's new" narrative + counts
  ingestion_runs:         # per-source status/counts/errors — observability + debugging
```

Units normalized at write time: all pricing stored **USD per million tokens** (OpenRouter reports
per-token strings — curator converts).

## 5. Ingestion pipeline (ADK multi-agent, rubric item 1)

Design principle ("shift intelligence left", Day 1/3): deterministic fetching lives in plain Python
tools; LLM steps do only judgment work — novelty triage, field extraction from prose, entity
resolution, sentiment. Structure:

```yaml
pipeline: SequentialAgent
  - gather: ParallelAgent
      hf_gatherer:        tools=[fetch_new_models, fetch_model_detail, fetch_card]
                          llm_job: triage which repos are genuine new model releases (not finetunes/
                                   quants unless notable), extract structured candidate records
      openrouter_gatherer: tools=[fetch_or_models]
                          llm_job: none for diffing (pure code); LLM only summarizes descriptions
      arxiv_gatherer:     tools=[fetch_arxiv]
                          llm_job: triage model-release papers vs general ML papers
      # each gatherer: output_schema-constrained (Pydantic) → session state; NO write tools
  - curate: curator_agent
      llm_job: entity resolution (join key: openrouter.hugging_face_id; else canonical-slug
               matching; LLM adjudicates ambiguous cases), normalize units, merge with existing
      tools: MCP write tools ONLY (upsert_model, record_score, record_price) — schema-validated
  - enrich: community_pulse_agent
      input: models new-or-updated in this run + models < 90 days old
      tools: [search_hn, fetch_hn_thread, record_mention]
      llm_job: pick the real discussion threads, summarize sentiment from top comments
  - report: digest_agent → writes digests/{date}
```

Prompt-injection containment (Day 4 vocabulary — ingested third-party text is the canonical
indirect-injection vector): gatherer agents read untrusted text (READMEs, HN comments) but hold
**no write tools**; their outputs are schema-constrained data, not instructions. The curator holds
write tools but consumes only structured gatherer output. Sanitizer strips zero-width/homoglyph
characters ("invisible payloads") from all ingested text before any LLM sees it. Every
LLM-initiated write — including our own pipeline's curator — goes through the MCP contract,
one audited chokepoint; deterministic code (seed, price-diff) shares the validated `Store`
layer beneath it.

## 6. MCP server (rubric item 2)

Python `mcp` SDK (FastMCP). **The only DB access path for LLM agents and external clients.**
Trusted deterministic code (seed bootstrap, mechanical price diff, read-only dashboard rendering)
may use the same validated `Store` layer in-process. Small tool surface (attention-dilution
guidance); all parameters are structured/typed — no raw query strings, so no query injection by
construction.

```yaml
read_tools:   # registered in BOTH modes
  list_models: {released_after?, released_before?, modality?, open_weights?,
                max_prompt_price?, min_score_benchmark?+min_score_value? (flat — friendlier
                for LLM callers than a nested object), sort?, limit<=50}
  get_model: {id_or_alias}          # full detail + latest_scores + pricing + top mentions
  compare_models: {model_ids[2..8], benchmark_ids?}   # aligned matrix — dashboards bind to this
  get_price_history: {model_id}
  get_community_pulse: {model_id}
  whats_new: {since_days<=30}       # digest-backed
  list_benchmarks: {}
write_tools:  # registered ONLY when NEWSBOARD_MODE=personal|pipeline
  upsert_model / record_score / record_price / record_mention / write_digest
transports:
  - stdio (local dev, any MCP client, post-competition daily use)
  - streamable HTTP mounted at /mcp on the IAM-protected personal service
    (the unauthenticated public demo intentionally does not mount HTTP MCP)
enforcement:  # defense in depth, Day-5 read-only pattern
  - demo mode: no public /mcp route; browser users reach only chat/dashboard
  - demo mode: write tools never registered (surface minimization)
  - per-call policy check: structural gate (mode × tool matrix) rejects writes regardless
  - IAM: demo service account has no write role; strongest read isolation is a separate demo
    project or a database-scoped/conditioned viewer binding
```

## 7. Dashboards — NL → live A2UI (the wow factor)

Decision: **tool-as-template** pattern (Day 2 Table 2: "Show me my dashboard → UI built by a tool"),
not free-form LLM-emitted UI, for v1. The LLM's creativity goes into *choosing what to show*
(queries, template, fields); the UI JSON itself is built deterministically by a tool → zero
malformed payloads, no tokens burned on layout, always validates. LLM-emitted A2UI via
`A2uiSchemaManager` is a stretch goal, not on the critical path.

```yaml
flow:
  1. user NL request → concierge agent (ADK LlmAgent)
  2. concierge calls MCP read tools (list_models / compare_models)
  3. concierge calls render_dashboard(template, title, data, options)
  4. tool builds A2UI v0.9 JSON with PATH DATA BINDINGS ({"text": {"path": "/rows/0/name"}}),
     validates against catalog JSON-Schema, returns hybrid {data, ui, ui_available: true}
  5. FastAPI callback extracts the A2UI payload and streams JSONL messages to the renderer over SSE
templates:      # small parametric set; each ~1 function
  comparison_table   # models × metrics matrix (the flagship)
  scatter            # e.g. cost (x) vs benchmark score (y), point per model
  bar                # single-metric ranking
  timeline           # price_history or Elo over time
  model_card         # single-model detail panel
catalog:        # BYO catalog — basic catalog has NO table/chart component
  custom_components: [DataTable, ScatterChart, BarChart, LineChart, StatTile]
  implementation: Lit web components wrapping ECharts, registered alongside basic catalog
  security_story: agent can only request trusted catalog components — never emits code (A2UI's
                  declarative-vs-generated-code rationale, quote Day 2 in writeup)
liveness:       # what "live" means here, honestly
  - v1 emits a complete message triple (createSurface + updateComponents + updateDataModel)
    for each rendered dashboard turn; the frontend prepends the resulting surface.
  - Update-only refinements ("drop models older than 6 months") and refresh actions that push
    updateDataModel without rebuilding structure are post-v1 polish. Daily-cadence data means true
    streaming is not meaningful and not claimed.
frontend: minimal FastAPI-served page — chat pane + A2UI surface pane, official Lit renderer
```

## 8. Security — dual-mode deployment (rubric item 4)

Map to Day-4/Day-5 vocabulary in writeup: context-as-perimeter, confused deputy, Denial of Wallet,
MCP read-only pattern, Policy-Server structural gating, per-component agentic identity.

```yaml
public_demo:
  auth: none (judges must reach it without login)
  data: separate Firestore database "demo", seeded snapshot (repo ships seed script + data)
  model: gemini-flash        # cost containment
  tools: chat/dashboard only; concierge uses read-only MCP internally over stdio
  guardrails:
    - no unauthenticated HTTP MCP mount
    - per-IP rate limit (middleware) + daily global request budget breaker  # DoW defense
    - row/limit caps on every tool (limit<=50)
    - session turn cap
personal:
  auth: Cloud Run IAM (invoker role) — no unauthenticated access
  data: live Firestore database
  model: gemini-pro tier; full MCP toolset, including HTTP /mcp for owned clients
identities:    # least privilege, one SA per component
  sa-ingestion: datastore.user on live DB
  sa-demo:      datastore.viewer, pointed at seeded demo DB (strongest isolation: separate project
                or database-scoped/conditioned binding)
  sa-personal:  datastore.user on live DB because personal HTTP MCP includes write tools
secrets: deployed services use Vertex AI ADC — zero API keys in code or image. Optional local-only
         .env keys are for data-source freshness and must never be committed.
```

## 9. Agent Skills (rubric item 3)

- Dev-time: the seven `google-agents-cli-*` skills drive scaffold/eval/deploy (worth showing in the
  video).
- Runtime (code-demonstrable): project-authored skill `authoring-dashboards`
  (`SKILL.md` + template-choice heuristics + binding rules) loaded into the concierge via ADK
  `SkillToolset` — dashboard know-how lives in a versioned skill, not the system prompt.
  Story for writeup: "MCP is reach, Skills are know-how."

## 10. Evaluation & observability (writeup support)

- Custom eval harness (`uv run --extra eval python tests/eval/run_eval.py`): golden queries,
  trajectory checks, and Vertex Eval Service LLM-as-judge scoring. The current suite covers
  dashboard happy path, missing-data disclosure, nonexistent models, prompt-injection refusal, and
  prose-only answers; latest local run on 2026-07-07 passed 10/10.
- Cloud Trace via ADK built-in; `ingestion_runs` collection doubles as pipeline observability.

## 11. Scope guardrails (v1 vs post-submission)

In: everything above. Out (post-competition): Artificial Analysis API integration, OpenRouter
rankings ingestion, LLM-emitted free-form A2UI, Canvas interactions, Reddit/X sources, A2A
endpoint exposure. If time runs short, cut in this order: timeline template → StatTile →
community-pulse sentiment (keep raw HN links) → personal-service polish (demo service is what
judges grade).

## 12. Original build order

1. **Day 1 (Jul 2–3):** Firestore schema + MCP server (read+write tools, stdio + HTTP) + seed
   script (Epoch CSV + LMArena pull + OpenRouter snapshot) → `list_models`/`compare_models`
   working against seeded data.
2. **Day 2 (Jul 3–4):** ingestion pipeline agents end-to-end against live APIs; Cloud Run job +
   scheduler.
3. **Day 3 (Jul 4–5):** concierge + render_dashboard templates + Lit catalog/frontend; deploy both
   services; eval suite.
4. **Day 4 (Jul 5–6):** README + diagrams, writeup (≤2,500 words), video (≤5 min), seed-data
   freshness pass, submission.
