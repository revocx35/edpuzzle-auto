"""ASGI assembly: store, worker, UI routes, MCP mount, noVNC, agent auth."""
from __future__ import annotations

import asyncio
import logging
import os
import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import api, classroom, context, homework as homework_mod, mcp_server, vnc
from .runner import Runner
from .store import Store

log = logging.getLogger("rubikon.main")
HERE = os.path.dirname(os.path.abspath(__file__))

AGENT_PREFIXES = ("/mcp", "/agent")
# How often Classroom is asked whether a draft was turned in. One call covers every entry.
WATCH_SECONDS = int(os.environ.get("CLASSROOM_WATCH_SECONDS", "90"))


async def watch_turned_in(store) -> None:
    """Move a drafted entry to finished when Classroom says the work was turned in.

    Work the agent produced (submitted … uploaded) is a candidate; discovered/queued work
    is left alone, so nothing closes behind the user's back: he presses Turn in on
    Classroom, and this reads the result.
    """
    while True:
        await asyncio.sleep(WATCH_SECONDS)
        try:
            cfg = store.config()
            if not classroom.configured(cfg):
                continue
            rows = [h for h in store.homeworks(limit=60)
                    if h["state"] in homework_mod.TURNED_IN_STATES]
            if not rows:
                continue
            pairs = await asyncio.to_thread(classroom.turned_in, cfg)
            if not pairs:
                continue
            for row in rows:
                key = (classroom.course_id_in(row["course_id"]), classroom.course_id_in(row["coursework_id"]))
                if key in pairs:
                    homework_mod.mark_turned_in(store, row["id"])
                    log.info("homework %s turned in on Classroom", row["id"])
        except classroom.ClassroomError as exc:
            log.info("classroom watch: %s", exc)
        except Exception:  # noqa: BLE001 - the watcher must never die
            log.exception("classroom watch failed")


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
        watcher = asyncio.create_task(watch_turned_in(store))
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            watcher.cancel()
        runner.stop()

    app = FastAPI(
        title="Rubikon",
        version=os.environ.get("APP_VERSION", "2.7.0"),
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
