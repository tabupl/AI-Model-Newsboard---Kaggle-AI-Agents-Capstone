"""Mode × tool policy gate (architecture.md §6, Day-5 read-only pattern).

Defense in depth, three layers:
1. Surface minimization — demo mode never *registers* write tools (server.py).
2. This structural gate — every write tool re-checks the mode at call time,
   so even a registration bug cannot produce a write in demo mode.
3. IAM — the demo service account only holds datastore.viewer, so Firestore
   itself rejects writes. That layer lives in infrastructure, not here.
"""

from mcp.server.fastmcp.exceptions import ToolError

from newsboard.config import Mode

READ_TOOLS = frozenset(
    {
        "list_models",
        "get_model",
        "compare_models",
        "get_price_history",
        "get_community_pulse",
        "whats_new",
        "list_benchmarks",
    }
)

WRITE_TOOLS = frozenset(
    {
        "upsert_model",
        "record_score",
        "record_price",
        "record_mention",
        "write_digest",
    }
)

WRITE_MODES = frozenset({Mode.PERSONAL, Mode.PIPELINE})


def write_allowed(mode: Mode) -> bool:
    return mode in WRITE_MODES


def assert_write_allowed(mode: Mode, tool_name: str) -> None:
    if tool_name not in WRITE_TOOLS:
        raise ToolError(f"{tool_name} is not a registered write tool")
    if not write_allowed(mode):
        raise ToolError(
            f"policy: write tool '{tool_name}' is not available in {mode} mode"
        )
