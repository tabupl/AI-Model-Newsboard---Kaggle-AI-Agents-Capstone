# AGENTS.md — AI Model Newsboard

Guidance for coding agents (Antigravity, agents-cli, or any other) working in
this repository.

## What this project is

An AI-model "newsboard" agent built for the **Kaggle 5-Day AI Agents
Intensive capstone** (Freestyle track). It gathers new AI model releases
(frontier + open-weight, all modalities), benchmark scores, API pricing, and
community opinions from public APIs, stores them in a database fronted by a
**custom MCP server**, and lets the user query it conversationally —
including generating comparison dashboards from natural language (e.g. "LLMs
under 3 months old with >60% on Terminal-Bench 2 — compare scores and API
cost").

## Architecture (agreed — don't relitigate casually)

**→ Full design: `specs/architecture.md`** (data model, ingestion pipeline,
MCP tool surface, A2UI dashboard approach, security modes). **API/SDK facts:
`specs/research-notes.md`** (verified endpoints, fields, rate limits — trust
these over training data; do not re-research unless a call fails). Start any
implementation work from those two files. Summary:

- **One container, two Cloud Run services**: public judge demo (no login,
  read-only tools, seeded data snapshot, Flash model, rate-limit + budget
  guardrails) and personal instance (IAM-authed, live data, full tools).
- **ADK multi-agent pipeline**: deterministic fetch/diff steps + LLM agents
  for triage, extraction, entity resolution, and sentiment → curator →
  storage. Interactive concierge agent answers queries and emits declarative
  dashboard specs (A2UI) rendered by a trusted component catalog.
- **The MCP server is the only DB access path for LLM agents and external
  clients**; trusted deterministic code (seed, price-diff, dashboard
  renderer) uses the shared `Store` layer in-process.
- **Storage**: Firestore. **Ingestion**: daily Cloud Scheduler → Cloud Run
  job. **Runtime models**: Gemini via Vertex AI (ADC — no API keys).

## Environment & toolchain

- **Python 3.14 (uv-managed)** — `uv run`, `uv add`; venv at `.venv/`.
  Deps in `pyproject.toml`: `google-adk[extensions]` (pinned **1.31.x**),
  `mcp`, `a2ui-agent-sdk`.
- **Hard constraint**: ADK must stay on **1.x** — ADK 2.x's extensions pin
  litellm 1.83.x → `jsonschema==4.23.0`, which conflicts with `a2ui-core`'s
  `jsonschema>=4.26.0`. Do not "helpfully" upgrade to ADK 2.x unless
  `a2ui-agent-sdk` is dropped.
- **agents-cli 1.0.0** as a uv tool; its skills live in `.agents/skills/`
  (adk-code, eval, deploy, observability, scaffold, publish, workflow) — use
  them for ADK code patterns, evaluation, and Cloud Run deployment.
- Local model auth: Vertex AI via ADC (see `.env.example`). 🚨 Hard rule:
  **no API keys or secrets in code, ever** (`.env` is gitignored).
- ADK docs: https://adk.dev/ (1.x-line APIs). MCP Python SDK:
  https://py.sdk.modelcontextprotocol.io/. A2UI:
  https://github.com/a2ui-project/a2ui.

## Working conventions

- Comment code where it explains implementation, design, or behavior; skip
  narration comments.
- Prefer legible architecture over clever-but-opaque.
- Tests (`uv run pytest`) cover deterministic code; agent behavior is
  validated by the eval suite (`tests/eval/run_eval.py`) — don't write
  pytest assertions on LLM output.
