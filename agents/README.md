# ADK dev-UI adapters

`adk web` discovers agents as packages exposing `root_agent`; the newsboard
proper is a library (`src/newsboard`) with factory functions, so these thin
adapters exist purely for the local dev console:

```bash
uv run adk web agents        # http://localhost:8000 — pick an agent, chat,
                             # and open the Trace/Graph views to see every
                             # node (agents, tools) and event of a run
```

- **concierge** — the user-facing agent. Note: dashboards won't render here
  (the dev UI has no A2UI renderer — use `newsboard-serve` for that); the
  value is the trace view of tool calls and the agent graph.
- **ingestion** — the full daily pipeline wrapped with a bootstrap step that
  seeds the state the CLI normally provides. ⚠ Running it performs a REAL
  ingestion against the live database (writes are idempotent, but it spends
  real model tokens — same cost as a daily run). Send any message to start.
