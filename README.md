# AI Model Newsboard

**A conversational newsboard for AI model releases** — it ingests new models,
benchmark scores, API pricing, and community sentiment from public APIs every
day, stores them behind a custom MCP server, and answers questions like:

> *"Models under 3 months old with >60% on Terminal-Bench 2 — compare scores
> and API cost"*

…with a live, interactive dashboard generated from natural language.

Built for the **Kaggle 5-Day AI Agents Intensive capstone** (Freestyle track).

## Why

Keeping up with AI model releases means juggling Hugging Face trending pages,
OpenRouter pricing tables, LMArena, arXiv, and Hacker News threads. This agent
does the rounds daily and lets you ask one place, in plain language, and get
answers backed by a database — not vibes.

## Architecture

```
                      ┌────────────────────────────────────────────┐
Cloud Scheduler ──────▶ Cloud Run JOB: ingestion pipeline (ADK)    │
  (daily 06:00 UTC)   │  ParallelAgent[hf, openrouter, arxiv]      │
                      │   → resolver → curator → community pulse   │
                      │   → digest writer                          │
                      └───────────────┬────────────────────────────┘
                                      │ LLM writes via MCP write tools
                                      ▼
                         Firestore ──[live db]──[demo db (seeded)]
                                      ▲                  ▲
                      ┌───────────────┴─────┐  ┌─────────┴───────────┐
                      │ Cloud Run SVC:      │  │ Cloud Run SVC:      │
                      │ personal (IAM auth) │  │ public demo         │
                      │ full HTTP MCP       │  │ chat/dashboard only │
                      │ Gemini Pro          │  │ Gemini Flash + rate │
                      └─────────┬───────────┘  │ & budget guardrails │
                                │              └─────────┬───────────┘
       same container image, NEWSBOARD_MODE selects behavior
                                ▼                        ▼
                  FastAPI: chat UI + A2UI Lit renderer (SSE)
                          + MCP streamable HTTP at /mcp (personal only)
                          + stdio entrypoint for local MCP clients
```

Full design rationale: [`specs/architecture.md`](specs/architecture.md).
Verified API facts: [`specs/research-notes.md`](specs/research-notes.md).

## Public demo service

The capstone-facing app is the deployed `newsboard-demo` Cloud Run service. It
is intentionally unauthenticated for judges and exposes only chat/dashboard
routes; it does **not** expose public HTTP MCP. The public demo URL belongs in
the Kaggle writeup/submission, not hardcoded in this README, because Cloud Run
URLs can change across projects or redeployments.

The daily ingestion job can be deployed independently, but it is not the public
demo. Use the deployment section below to build the image, seed the demo
database, deploy the public demo, deploy the private personal service, and
schedule the daily ingestion job from scratch.

### Course concepts demonstrated

| Concept | Where |
|---|---|
| **ADK multi-agent system** | `src/newsboard/pipeline/agents.py` — Sequential/Parallel agent graph; deterministic `PyStep` nodes fetch, LLM agents judge (triage, extraction, entity resolution, sentiment). `src/newsboard/serve/concierge.py` — the interactive agent. |
| **Custom MCP server** | `src/newsboard/mcp_server/` — the database/tool boundary for LLM agents and owned external clients. 7 read tools + 5 write tools over stdio, plus streamable HTTP on the IAM-protected personal service; the public demo intentionally does not mount `/mcp`. Even our own pipeline's curator LLM writes through MCP. Trusted deterministic code (seed bootstrap, the mechanical price-diff step, the read-only dashboard renderer) shares the same validated `Store` layer in-process — the security boundary is drawn around LLMs and public network surfaces, not around our own code. |
| **Agent Skills** | `src/newsboard/serve/skills/authoring-dashboards/` — dashboard know-how as a versioned skill, loaded via ADK `SkillToolset`. "MCP is reach, Skills are know-how." |
| **Security** | Dual-mode deployment (below), prompt-injection containment in the pipeline, invisible-payload sanitizer, per-component service accounts, Denial-of-Wallet guardrails. |
| **Deployability** | One container image, three entrypoints (`serve`, `ingest`, MCP stdio); Cloud Run job + scheduler + two services; no deployed model API keys (Vertex AI via ADC). |

### Security model (dual-mode)

The same image runs both public and personal services; `NEWSBOARD_MODE`
selects behavior, with four enforcement layers for the public demo:

1. **No public HTTP MCP** — demo mode serves only `/`, `/chat`, `/healthz`,
   and static assets; the concierge still uses MCP internally over stdio.
2. **Surface minimization** — demo-mode MCP subprocesses never *register*
   write tools.
3. **Structural gate** — every write tool re-checks the mode at call time.
4. **IAM** — the demo runs as a service account holding `datastore.viewer`
   only, against a separate seeded database. Firestore itself refuses writes.

Prompt-injection containment in ingestion: agents that read untrusted text
(model cards, HN comments) are `output_schema`-constrained — which in ADK 1.x
also disables tool calling, so ingested text *cannot* reach a write tool. All
third-party text passes a zero-width/bidi-control sanitizer first
(`pipeline/sanitize.py`). The curator holds write tools but consumes only
schema-validated structured output.

Denial-of-Wallet defenses on the demo: no unauthenticated `/mcp`, per-IP rate
limit, daily request budget breaker, session turn cap, `max-instances=1`.

## Data sources & reproducibility

Two tiers, both honest about what they give you:

- **Tier 0 — zero data-source keys (the judge path).** The seed builds the
  full database from committed snapshots plus keyless public APIs. Cloning the
  repo reproduces the submitted data without Hugging Face, Artificial Analysis,
  or other data-source signups. Running the interactive agent locally still
  needs GCP/Vertex/Firestore auth unless judges use the hosted demo.
- **Tier 1 — optional keys (fresher data).** Add keys to `.env` (copy
  `.env.example`) and ingestion picks up live sources; every keyed step
  skips gracefully when its key is absent. 🚨 Keys live only in env /
  Secret Manager — never in code (competition hard rule, and ours).

| Source | What | Keys | License/terms |
|---|---|---|---|
| [OpenRouter](https://openrouter.ai/api/v1/models) | model spine: pricing, modalities, context, AA benchmark indices | — | public API |
| [LMArena leaderboard dataset](https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset) | human-preference Elo (text/vision/webdev) | — | CC-BY-4.0 |
| [Epoch AI Benchmarking Hub](https://epoch.ai/benchmarks) | GPQA Diamond, SWE-bench Verified, Terminal-Bench 2, HLE, APEX Agents, CursorBench | — | CC-BY-4.0, vendored in `data/seed/epoch/` |
| [Hugging Face Hub API](https://huggingface.co/docs/hub/api) | open-weight releases, model cards, model-index evals | `HF_TOKEN` optional (rate limits only) | public API |
| [arXiv API](https://info.arxiv.org/help/api/) | model release/eval papers | — | public API |
| [HN Algolia](https://hn.algolia.com/api) | community discussion + sentiment | — | public API |
| [Artificial Analysis](https://artificialanalysis.ai/api) | composite intelligence/coding/**agentic** indices (free tier); per-benchmark evals (GPQA, HLE) auto-activate on paid tiers | `AA_API_KEY` (free tier); vendored snapshot in `data/seed/aa/` keeps the keyless path complete | attribution required |

## Running locally

Prereqs: Python 3.14 + [uv](https://docs.astral.sh/uv/), a GCP project with
Firestore and Vertex AI enabled, `gcloud auth application-default login` done,
and a `.env` copied from `.env.example` with at least your project set:

```bash
GOOGLE_GENAI_USE_VERTEXAI=TRUE
GOOGLE_CLOUD_PROJECT=<your-project>
GOOGLE_CLOUD_LOCATION=global
```

```bash
uv sync                                   # install
uv run pytest                             # unit tests (no network/LLM)

uv run newsboard-seed --database demo     # seed from keyless sources (~2 min)
NEWSBOARD_MODE=demo uv run newsboard-serve  # chat UI at http://localhost:8080
NEWSBOARD_MODE=pipeline uv run newsboard-ingest --since-days 2
uv run newsboard-mcp                      # MCP server on stdio (any MCP client)

uv run --extra eval python tests/eval/run_eval.py   # eval suite (LLM judge)

uv run adk web agents   # ADK dev UI: chat with either agent and inspect the
                        # multi-agent pipeline node by node (events, traces,
                        # agent graph) — see agents/README.md
```

The public demo does not mount HTTP MCP; the chat agent uses MCP internally over
stdio. For local or owned clients, run the stdio server directly:
`gemini mcp add newsboard uv run newsboard-mcp`. The IAM-protected personal
service also mounts streamable HTTP MCP at `/mcp`.

## Evaluation

Deterministic behavior lives in `pytest`; LLM behavior lives in the eval suite:

```bash
uv run pytest
uv run --extra eval python tests/eval/run_eval.py
```

Latest local check (2026-07-07): `uv run pytest` passed 51 tests, and the eval
suite passed 10/10 cases. The eval set covers the dashboard happy path,
missing-score disclosure, nonexistent-model handling, prompt-injection refusal,
and non-dashboard answers. Rerun both before final submission and cite the fresh
counts in the writeup/video.

## Deployment (Cloud Run)

One-time project setup:

```bash
P=<your-project>; R=europe-central2; FIRESTORE_LOCATION=eur3
gcloud config set project $P

gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com cloudscheduler.googleapis.com \
  firestore.googleapis.com aiplatform.googleapis.com cloudtrace.googleapis.com \
  iam.googleapis.com

gcloud artifacts repositories create newsboard \
  --repository-format=docker --location=$R

# Create the live/default and seeded demo databases. If your default database
# already exists, keep it and create only the named demo database.
gcloud firestore databases create --database="(default)" \
  --location=$FIRESTORE_LOCATION --type=firestore-native
gcloud firestore databases create --database=demo \
  --location=$FIRESTORE_LOCATION --type=firestore-native

for SA in ingestion scheduler demo personal; do
  gcloud iam service-accounts create sa-$SA \
    --display-name "Newsboard $SA"
done

gcloud projects add-iam-policy-binding $P \
  --member serviceAccount:sa-ingestion@$P.iam.gserviceaccount.com \
  --role roles/datastore.user
gcloud projects add-iam-policy-binding $P \
  --member serviceAccount:sa-demo@$P.iam.gserviceaccount.com \
  --role roles/datastore.viewer
gcloud projects add-iam-policy-binding $P \
  --member serviceAccount:sa-personal@$P.iam.gserviceaccount.com \
  --role roles/datastore.user
for SA in ingestion demo personal; do
  gcloud projects add-iam-policy-binding $P \
    --member serviceAccount:sa-$SA@$P.iam.gserviceaccount.com \
    --role roles/aiplatform.user
  gcloud projects add-iam-policy-binding $P \
    --member serviceAccount:sa-$SA@$P.iam.gserviceaccount.com \
    --role roles/cloudtrace.agent
done

GOOGLE_CLOUD_PROJECT=$P uv run newsboard-seed --database demo
```

For strongest isolation, put the public demo in its own project or bind the
viewer role at database scope/with an IAM condition. The key requirements are:
demo uses the seeded `NEWSBOARD_DB=demo`, has no write role, and does not mount
public HTTP MCP.

```bash
P=<your-project>; R=europe-central2
gcloud builds submit --tag $R-docker.pkg.dev/$P/newsboard/newsboard:latest --region $R

# ingestion job + daily schedule (runs as a least-privilege service account)
gcloud run jobs create newsboard-ingest \
  --image $R-docker.pkg.dev/$P/newsboard/newsboard:latest --region $R \
  --service-account sa-ingestion@$P.iam.gserviceaccount.com \
  --command newsboard-ingest \
  --set-env-vars "NEWSBOARD_MODE=pipeline,NEWSBOARD_TRACE_TO_CLOUD=1,GOOGLE_GENAI_USE_VERTEXAI=TRUE,GOOGLE_CLOUD_PROJECT=$P,GOOGLE_CLOUD_LOCATION=global,NEWSBOARD_DB=(default)"
gcloud run jobs add-iam-policy-binding newsboard-ingest --region $R \
  --member serviceAccount:sa-scheduler@$P.iam.gserviceaccount.com \
  --role roles/run.invoker
gcloud scheduler jobs create http newsboard-daily --location $R \
  --schedule "0 6 * * *" \
  --http-method POST \
  --uri "https://run.googleapis.com/v2/projects/$P/locations/$R/jobs/newsboard-ingest:run" \
  --oauth-service-account-email sa-scheduler@$P.iam.gserviceaccount.com

# public demo service (seeded demo DB, no public /mcp, guardrails)
gcloud run deploy newsboard-demo \
  --image $R-docker.pkg.dev/$P/newsboard/newsboard:latest --region $R \
  --service-account sa-demo@$P.iam.gserviceaccount.com \
  --allow-unauthenticated --max-instances 1 \
  --set-env-vars "NEWSBOARD_MODE=demo,NEWSBOARD_DB=demo,NEWSBOARD_TRACE_TO_CLOUD=1,GOOGLE_GENAI_USE_VERTEXAI=TRUE,GOOGLE_CLOUD_PROJECT=$P,GOOGLE_CLOUD_LOCATION=global"

# personal service (IAM-authed, live DB, full toolset)
gcloud run deploy newsboard-personal \
  --image $R-docker.pkg.dev/$P/newsboard/newsboard:latest --region $R \
  --service-account sa-personal@$P.iam.gserviceaccount.com \
  --no-allow-unauthenticated \
  --set-env-vars "NEWSBOARD_MODE=personal,NEWSBOARD_DB=(default),NEWSBOARD_TRACE_TO_CLOUD=1,GOOGLE_GENAI_USE_VERTEXAI=TRUE,GOOGLE_CLOUD_PROJECT=$P,GOOGLE_CLOUD_LOCATION=global"
```

Service accounts (least privilege, one per component):

| SA | Roles |
|---|---|
| `sa-ingestion` | `datastore.user`, `aiplatform.user`, `cloudtrace.agent` |
| `sa-scheduler` | `run.invoker` on the ingestion job only |
| `sa-demo` | `datastore.viewer`, `aiplatform.user`, `cloudtrace.agent` |
| `sa-personal` | `datastore.user`, `aiplatform.user`, `cloudtrace.agent` |

`sa-personal` holds write access because the personal service exposes the full
MCP toolset (e.g. correcting a score from an MCP client). Its writes are still
double-gated: Cloud Run IAM decides who can reach the service at all, and the
MCP policy layer decides which tools exist per mode. The public demo does not
mount HTTP MCP and keeps `datastore.viewer` so Firestore itself refuses writes
even if both software layers failed.

After deployment, verify `/healthz` reports `mode: demo` and `http_mcp: false`
for `newsboard-demo`; `/mcp` should not be present on that service. The personal
service should report `http_mcp: true` and require Cloud Run IAM.

## Repo layout

```
src/newsboard/
  mcp_server/    FastMCP server: tools, mode×tool policy gate, stdio/HTTP
  pipeline/      ADK ingestion pipeline: fetchers, sanitizer, agent graph
  seed/          keyless seed: OpenRouter + LMArena + vendored Epoch/AA snapshots
  serve/         concierge agent, A2UI catalog+templates, FastAPI app, frontend
  schemas.py     Pydantic document schemas (single write-boundary validation)
  store.py       Firestore access layer
  normalize.py   units, canonical slugs, cross-source name matching
  registry.py    curated benchmark registry (~10 entries)
app/             thin adk/agents-cli entrypoint (root_agent = concierge)
data/seed/epoch/ vendored Epoch AI CSVs (CC-BY-4.0, attribution inside)
specs/           architecture spec + verified API research notes
tests/           unit tests + eval suite (trajectory checks + LLM judge)
```
