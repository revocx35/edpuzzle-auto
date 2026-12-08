"""ASGI assembly: store, worker, UI routes, MCP mount, noVNC, agent auth."""
from __future__ import annotations

import logging
import os
import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import api, context, mcp_server, vnc
from .runner import Runner
from .store import Store

log = logging.getLogger("rubikon.main")
HERE = os.path.dirname(os.path.abspath(__file__))

AGENT_PREFIXES = ("/mcp", "/agent")


def create_app() -> FastAPI:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    store = Store(os.environ.get("DB_PATH", "/data/app.db"))
    runner = Runner(store)
    context.CTX.store = store
    context.CTX.runner = runner
    context.CTX.extension_version = os.environ.get("EXTENSION_VERSION", "1.1.0")

    mcp = mcp_server.build(store, runner)
    mcp_app = mcp.streamable_http_app()
    context.CTX.mcp = mcp

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        os.makedirs(os.environ.get("UPLOAD_DIR", "/data/uploads"), exist_ok=True)
        runner.start()
        log.info("worker started")
        async with mcp.session_manager.run():
            yield
        runner.stop()

    app = FastAPI(
        title="Rubikon",
        version=os.environ.get("APP_VERSION", "2.3.1"),
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.middleware("http")
    async def agent_auth(request, call_next):
        path = request.url.path
        if path.startswith(AGENT_PREFIXES):
            expected = store.token()
            supplied = ""
            header = request.headers.get("authorization") or ""
            if header.lower().startswith("bearer "):
                supplied = header[7:].strip()
            if not supplied:
                supplied = (request.headers.get("x-api-key") or "").strip()
            if not expected or not supplied or not secrets.compare_digest(supplied, expected):
                return JSONResponse(
                    {"ok": False, "error": "unauthorized — send Authorization: Bearer <token>"},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
        return await call_next(request)

    app.include_router(api.router)

    # The noVNC viewer resolves its socket path differently per build, so accept
    # every websocket under /vnc/ before the static mount sees it (Starlette's
    # StaticFiles asserts on a websocket scope and returns nothing useful).
    app.add_api_websocket_route("/vnc/websockify", vnc.websocket_proxy)
    app.add_api_websocket_route("/vnc/{path:path}", vnc.websocket_proxy)

    if os.path.isdir(vnc.NOVNC_DIR):
        app.mount("/vnc", StaticFiles(directory=vnc.NOVNC_DIR, html=True), name="novnc")
    else:
        log.warning("noVNC not installed at %s — live view disabled", vnc.NOVNC_DIR)
    app.mount("/mcp", mcp_app)
    app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")

    return app


app = create_app()
