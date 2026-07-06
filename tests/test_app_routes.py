"""Serve-app routing contract: public demo exposes chat/dashboard, not HTTP MCP."""

import asyncio

from newsboard.config import Mode, Settings
from newsboard.serve.app import create_app


def _app(mode: Mode):
    return create_app(Settings(mode=mode, project="test-project", database="test"))


def _paths(app) -> set[str]:
    return {route.path for route in app.routes}


def _healthz(app) -> dict:
    endpoint = next(route.endpoint for route in app.routes if route.path == "/healthz")
    return asyncio.run(endpoint())


def test_demo_service_does_not_mount_http_mcp():
    app = _app(Mode.DEMO)

    assert "/mcp" not in _paths(app)
    assert _healthz(app)["http_mcp"] is False


def test_personal_service_mounts_http_mcp():
    app = _app(Mode.PERSONAL)

    assert "/mcp" in _paths(app)
    assert _healthz(app)["http_mcp"] is True
