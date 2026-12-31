"""Localhost dashboard server. Bind to 127.0.0.1 by default."""

from __future__ import annotations

import logging
from pathlib import Path

from aiohttp import web

from pumpfun_bot.dashboard_state import DashboardState

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parent / "static"
STATE_KEY = web.AppKey("state", DashboardState)


def create_app(state: DashboardState) -> web.Application:
    app = web.Application()
    app[STATE_KEY] = state
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/snapshot", handle_snapshot)
    app.router.add_get("/api/health", handle_health)
    app.router.add_static("/static/", STATIC_DIR, show_index=False)
    return app


async def handle_index(request: web.Request) -> web.FileResponse:
    return web.FileResponse(STATIC_DIR / "index.html")


async def handle_snapshot(request: web.Request) -> web.Response:
    state: DashboardState = request.app[STATE_KEY]
    return web.json_response(state.snapshot())


async def handle_health(request: web.Request) -> web.Response:
    return web.json_response({"ok": True})


class DashboardServer:
    def __init__(self, state: DashboardState, host: str, port: int) -> None:
        self.state = state
        self.host = host
        self.port = port
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None

    @property
    def url(self) -> str:
        display_host = "127.0.0.1" if self.host in {"0.0.0.0", "::"} else self.host
        return f"http://{display_host}:{self.port}"

    async def start(self) -> None:
        app = create_app(self.state)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, self.host, self.port)
        await self._site.start()

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
            self._site = None
