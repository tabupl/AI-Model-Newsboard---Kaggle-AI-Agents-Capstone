"""The `serve` entrypoint: chat UI + A2UI renderer.

One FastAPI app serves both Cloud Run services; NEWSBOARD_MODE picks the
behavior (architecture.md §2, §8):
- POST /chat     — concierge conversation, JSONL over SSE
                   (events: {type: text|a2ui|error|done})
- GET  /         — the chat + dashboard-surface frontend (static)
- /mcp           — the newsboard MCP server, streamable HTTP (non-demo only)

Demo-mode guardrails (Denial-of-Wallet defense): the public demo does not
mount HTTP MCP at all; browser users can only reach the chat/dashboard surface,
which has a per-IP rate limit, daily request budget breaker, and per-session
turn cap. Counters are in-memory by design — the demo service pins
max-instances=1, and a cold-start reset only ever *grants* a fresh budget for
the day, it cannot exceed the per-minute rate cap; the hard platform ceiling is
the Vertex quota.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types as genai_types

from newsboard.config import Mode, Settings
from newsboard.mcp_server.server import build_server
from newsboard.serve.concierge import A2UI_MESSAGES_KEY, build_concierge
from newsboard.store import Store
from newsboard.telemetry import setup_cloud_trace

APP_NAME = "newsboard"
STATIC_DIR = Path(__file__).parent / "static"


class DemoGuards:
    """In-process budget/rate gate for the keyless public demo."""

    def __init__(self) -> None:
        self.rate_per_min = int(os.environ.get("NEWSBOARD_RATE_PER_MIN", "8"))
        self.daily_budget = int(os.environ.get("NEWSBOARD_DAILY_BUDGET", "400"))
        self.turn_cap = int(os.environ.get("NEWSBOARD_TURN_CAP", "20"))
        self._per_ip: dict[str, deque] = defaultdict(deque)
        self._turns: dict[str, int] = defaultdict(int)
        self._day = ""
        self._spent = 0

    def check(self, ip: str, session_id: str) -> str | None:
        now = time.time()
        day = time.strftime("%Y-%m-%d", time.gmtime(now))
        if day != self._day:
            self._day, self._spent = day, 0

        if self._spent >= self.daily_budget:
            return "The demo's daily request budget is spent — come back tomorrow!"

        window = self._per_ip[ip]
        while window and window[0] < now - 60:
            window.popleft()
        if len(window) >= self.rate_per_min:
            return "Rate limit: a few requests per minute — try again shortly."

        if self._turns[session_id] >= self.turn_cap:
            return "This demo session hit its turn cap — refresh for a new session."

        window.append(now)
        self._turns[session_id] += 1
        self._spent += 1
        return None


# State key the SSE loop watches. Deliberately NOT "temp:"-prefixed — ADK
# strips temp: keys from event state deltas, and the delta is our transport.
A2UI_STATE_KEY = "a2ui_out"


def strip_a2ui_from_tool_response(tool, args, tool_context, tool_response):
    """after_tool_callback: dashboards go to the browser, not back into the
    model's context — move the (validated) UI JSON onto the event's state
    delta and hand the LLM just the status."""
    if isinstance(tool_response, dict) and A2UI_MESSAGES_KEY in tool_response:
        tool_context.state[A2UI_STATE_KEY] = tool_response[A2UI_MESSAGES_KEY]
        return {k: v for k, v in tool_response.items() if k != A2UI_MESSAGES_KEY}
    return None


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    setup_cloud_trace(settings.project)  # no-op unless NEWSBOARD_TRACE_TO_CLOUD
    store = Store(settings)

    concierge = build_concierge(settings, store)
    concierge.after_tool_callback = strip_a2ui_from_tool_response

    session_service = InMemorySessionService()
    runner = Runner(agent=concierge, app_name=APP_NAME, session_service=session_service)

    # Public demo users do not need direct MCP access: the concierge talks to
    # the MCP server internally over stdio. Keeping /mcp off the unauthenticated
    # demo service avoids a separate public resource-spend surface while the
    # IAM-protected personal service still exposes HTTP MCP for owned clients.
    mcp_server = None
    mcp_app = None
    if settings.mode != Mode.DEMO:
        mcp_server = build_server(settings)
        mcp_server.settings.streamable_http_path = "/"  # mounted below at /mcp
        mcp_app = mcp_server.streamable_http_app()

    guards = DemoGuards() if settings.mode == Mode.DEMO else None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if mcp_server is None:
            yield
        else:
            async with mcp_server.session_manager.run():
                yield

    app = FastAPI(title="newsboard", lifespan=lifespan)
    if mcp_app is not None:
        app.mount("/mcp", mcp_app)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    async def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/healthz")
    async def healthz():
        # Demo mode advertises its guardrails so the frontend can disclose
        # them up front — a rate-limit hit should read as a designed
        # Denial-of-Wallet defense, not a broken app.
        payload = {"mode": settings.mode.value, "http_mcp": mcp_app is not None}
        if guards is not None:
            payload["limits"] = {
                "rate_per_min": guards.rate_per_min,
                "daily_budget": guards.daily_budget,
                "turn_cap": guards.turn_cap,
            }
        return payload

    @app.post("/chat")
    async def chat(request: Request):
        body = await request.json()
        message = str(body.get("message", ""))[:2000].strip()
        session_id = str(body.get("session_id", ""))[:80] or "anon"
        if not message:
            return JSONResponse({"error": "empty message"}, status_code=400)

        if guards is not None:
            ip = (request.headers.get("x-forwarded-for") or request.client.host or "?").split(",")[0]
            if refusal := guards.check(ip, session_id):
                return JSONResponse({"error": refusal}, status_code=429)

        if await session_service.get_session(
            app_name=APP_NAME, user_id="web", session_id=session_id
        ) is None:
            await session_service.create_session(
                app_name=APP_NAME, user_id="web", session_id=session_id
            )

        async def stream():
            def sse(payload: dict) -> str:
                return f"data: {json.dumps(payload)}\n\n"

            try:
                async for event in runner.run_async(
                    user_id="web",
                    session_id=session_id,
                    new_message=genai_types.Content(
                        role="user", parts=[genai_types.Part.from_text(text=message)]
                    ),
                ):
                    delta = (event.actions.state_delta or {}) if event.actions else {}
                    for a2ui_message in delta.get(A2UI_STATE_KEY) or []:
                        yield sse({"type": "a2ui", "message": a2ui_message})
                    if event.content and event.content.parts:
                        for part in event.content.parts:
                            if part.text and event.is_final_response():
                                yield sse({"type": "text", "text": part.text})
            except Exception as exc:
                yield sse({"type": "error", "error": str(exc)[:300]})
            yield sse({"type": "done"})

        return StreamingResponse(stream(), media_type="text/event-stream")

    return app


def main() -> None:
    import uvicorn

    uvicorn.run(
        create_app(),
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8080")),
        log_level="info",
    )


if __name__ == "__main__":
    main()
