"""Tools for the LLM pipeline stages.

Write access goes through the newsboard MCP server over stdio — the pipeline
is itself an MCP client, so every write crosses the same audited, schema-
validated chokepoint external clients use (architecture.md §5). Each agent
gets a toolset filtered to exactly the write tools its job needs
(least-privilege, per-component identity).
"""

from __future__ import annotations

import os
import sys

from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import StdioServerParameters

from newsboard.config import Settings
from newsboard.pipeline import fetchers


def mcp_write_toolset(settings: Settings, tool_filter: list[str]) -> McpToolset:
    env = {
        **os.environ,
        "NEWSBOARD_MODE": "pipeline",
        "NEWSBOARD_DB": settings.database,
        "GOOGLE_CLOUD_PROJECT": settings.project,
    }
    return McpToolset(
        connection_params=StdioConnectionParams(
            server_params=StdioServerParameters(
                command=sys.executable,
                args=["-m", "newsboard.mcp_server.cli"],
                env=env,
            ),
            timeout=60,
        ),
        tool_filter=tool_filter,
    )


def search_hn(model_name: str) -> dict:
    """Search Hacker News for high-signal stories about a model.

    Args:
        model_name: Model name to search for, e.g. "Claude Sonnet 5".

    Returns:
        dict with 'stories': title, url, points, num_comments, created_at,
        and 'object_id' to pass to fetch_hn_thread.
    """
    try:
        return {"status": "success", "stories": fetchers.search_hn_stories(model_name)}
    except Exception as exc:  # tool errors go back to the model, not the run
        return {"status": "error", "message": str(exc)}


def fetch_hn_thread(object_id: str) -> dict:
    """Fetch a Hacker News discussion with its top comments (sanitized).

    Args:
        object_id: The story's object_id from search_hn results.

    Returns:
        dict with 'title', 'points', and 'comments' (list of comment texts).
    """
    try:
        return {"status": "success", **fetchers.fetch_hn_comments(object_id)}
    except Exception as exc:
        return {"status": "error", "message": str(exc)}
