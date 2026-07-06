"""`newsboard-mcp` entrypoint.

Transports (architecture.md §6): stdio for local MCP clients and internal ADK
toolsets; streamable HTTP for owned/private clients (the public demo FastAPI
service does not mount /mcp). Mode comes from NEWSBOARD_MODE — demo gets the
read-only surface, personal/pipeline the full toolset.
"""

from __future__ import annotations

import argparse

from newsboard.config import Settings
from newsboard.mcp_server.server import build_server


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the newsboard MCP server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default="stdio",
        help="stdio for local clients; http = streamable HTTP at /mcp",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()

    settings = Settings.from_env()
    server = build_server(settings, host=args.host, port=args.port)
    server.run(transport="streamable-http" if args.transport == "http" else "stdio")


if __name__ == "__main__":
    main()
