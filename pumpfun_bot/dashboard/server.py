"""Localhost dashboard server. Bind to 127.0.0.1 by default."""

from __future__ import annotations

import base64
import logging
import secrets
from pathlib import Path

from aiohttp import web

from pumpfun_bot.dashboard_state import DashboardState

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parent / "static"
STATE_KEY = web.AppKey("state", DashboardState)
AUTH_USER_KEY = web.AppKey("auth_user", str)
AUTH_HASH_KEY = web.AppKey("auth_hash", str)


def _verify_bcrypt(password: str, password_hash: str) -> bool:
    try:
        import bcrypt
    except ImportError:
        logger.error("bcrypt no instalado; no se puede validar DASHBOARD_PASSWORD_HASH")
        return False
    try:
        return bcrypt.checkpw(
            password.encode("utf-8"),
            password_hash.encode("utf-8"),
        )
    except Exception as exc:
        logger.warning("Hash bcrypt inválido para el panel: %s", exc)
        return False


@web.middleware
async def basic_auth_middleware(request: web.Request, handler):
    # Health checks stay open for docker/k8s probes.
    if request.path == "/api/health":
        return await handler(request)
    user = request.app.get(AUTH_USER_KEY) or ""
    password_hash = request.app.get(AUTH_HASH_KEY) or ""
    if not user or not password_hash:
        return await handler(request)

    header = request.headers.get("Authorization", "")
    ok = False
    if header.startswith("Basic "):
        try:
            decoded = base64.b64decode(header[6:]).decode("utf-8")
            provided_user, provided_password = decoded.split(":", 1)
            if secrets.compare_digest(provided_user, user):
                ok = _verify_bcrypt(provided_password, password_hash)
        except Exception:
            ok = False
    if not ok:
        return web.Response(
            status=401,
            text="Authentication required",
            headers={"WWW-Authenticate": 'Basic realm="trading-bot"'},
        )
    return await handler(request)


def create_app(
    state: DashboardState,
    *,
    basic_auth_user: str = "",
    basic_auth_password_hash: str = "",
) -> web.Application:
    middlewares = []
    if basic_auth_user and basic_auth_password_hash:
        middlewares.append(basic_auth_middleware)
    app = web.Application(middlewares=middlewares)
    app[STATE_KEY] = state
    app[AUTH_USER_KEY] = basic_auth_user or ""
    app[AUTH_HASH_KEY] = basic_auth_password_hash or ""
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
    def __init__(
        self,
        state: DashboardState,
        host: str,
        port: int,
        *,
        basic_auth_user: str = "",
        basic_auth_password_hash: str = "",
    ) -> None:
        self.state = state
        self.host = host
        self.port = port
        self.basic_auth_user = basic_auth_user
        self.basic_auth_password_hash = basic_auth_password_hash
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None

    @property
    def url(self) -> str:
        display_host = "127.0.0.1" if self.host in {"0.0.0.0", "::"} else self.host
        return f"http://{display_host}:{self.port}"

    async def start(self) -> None:
        app = create_app(
            self.state,
            basic_auth_user=self.basic_auth_user,
            basic_auth_password_hash=self.basic_auth_password_hash,
        )
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, self.host, self.port)
        await self._site.start()

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
            self._site = None
