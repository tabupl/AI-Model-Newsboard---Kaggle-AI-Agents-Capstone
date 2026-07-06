"""The dual-mode security contract: demo mode must not expose write tools —
neither in the registered surface nor past the per-call gate."""

import asyncio

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from newsboard.config import Mode, Settings
from newsboard.mcp_server import policy
from newsboard.mcp_server.server import build_server


def _settings(mode: Mode) -> Settings:
    return Settings(mode=mode, project="test-project", database="test")


def _tool_names(mode: Mode) -> set[str]:
    server = build_server(_settings(mode))
    return {t.name for t in asyncio.run(server.list_tools())}


def test_demo_surface_is_read_only():
    names = _tool_names(Mode.DEMO)
    assert names == policy.READ_TOOLS


def test_personal_and_pipeline_get_full_surface():
    for mode in (Mode.PERSONAL, Mode.PIPELINE):
        assert _tool_names(mode) == policy.READ_TOOLS | policy.WRITE_TOOLS


def test_structural_gate_blocks_demo_writes():
    # Layer 2: even if a write tool were registered by mistake, the per-call
    # check refuses it in demo mode.
    with pytest.raises(ToolError, match="not available in demo mode"):
        policy.assert_write_allowed(Mode.DEMO, "upsert_model")
    policy.assert_write_allowed(Mode.PERSONAL, "upsert_model")


def test_gate_rejects_unknown_tool_names():
    with pytest.raises(ToolError):
        policy.assert_write_allowed(Mode.PERSONAL, "drop_database")
