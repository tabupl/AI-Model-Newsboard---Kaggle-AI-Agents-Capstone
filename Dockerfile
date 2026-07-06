# One container image, three entrypoints (architecture.md §2):
#   serve     — Cloud Run services (demo/personal FastAPI app; personal also
#               mounts the MCP streamable-HTTP server at /mcp)
#   ingest    — Cloud Run job: override command with `newsboard-ingest`
#   mcp-stdio — local MCP clients: `newsboard-mcp`
# Behavior is selected by NEWSBOARD_MODE (demo|personal|pipeline), not by
# building different images — the dual-mode security story depends on the
# demo and personal services running the exact same artifact.

FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv

WORKDIR /app

# Layer-cache deps separately from source.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY data ./data
RUN uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

# Cloud Run provides $PORT; default matches local dev. The serve app carries
# the chat UI and A2UI renderer; in personal mode it also mounts MCP at /mcp.
# The ingestion job overrides the command with `newsboard-ingest`.
CMD ["newsboard-serve"]
