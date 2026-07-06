"""AI-model newsboard: ingestion + MCP server + dashboard agent.

Package map (see specs/architecture.md for the full design):
- config      — runtime mode (demo/personal/pipeline) and Firestore target
- schemas     — Pydantic document schemas; the single write-boundary validation
- store       — Firestore access layer; everything above it is storage-agnostic
- registry    — curated benchmark registry (~10 entries, not open-ended)
- normalize   — units, canonical slugs, cross-source model-name matching
- mcp_server  — FastMCP server: the ONLY access path to the database
- seed        — keyless seed pipeline (OpenRouter + LMArena + vendored Epoch AI)
"""

__version__ = "0.1.0"
