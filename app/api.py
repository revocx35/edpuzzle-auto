"""HTTP API + the two HTML pages."""
from __future__ import annotations

import os
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from . import llm as llm_mod
from . import urls
from .context import CTX, job_summary, require
from .fixture import FIXTURE_HTML

router = APIRouter()
HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")
SHOT_DIR = os.environ.get("SHOT_DIR", "/data/shots")

MASK = "••••••••"


class JobIn(BaseModel):
    url: str
    label: str = ""


class SettingsIn(BaseModel):
    llm_provider: Optional[str] = None
    llm_base_url: Optional[str] = None
    llm_model: Optional[str] = None
    llm_api_key: Optional[str] = None
    max_tokens: Optional[int] = None
    max_minutes: Optional[int] = None


class OpenIn(BaseModel):
    url: str = "https://edpuzzle.com/login"


# ------------------------------------------------------------------- pages
@router.get("/", include_in_schema=False)
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))


@router.get("/settings", include_in_schema=False)
def settings_page():
    return FileResponse(os.path.join(STATIC, "settings.html"))


# ------------------------------------------------------------------ status
@router.get("/api/status")
def status():
    ctx = require()
    cfg = ctx.store.config()
    llm = llm_mod.from_config(cfg)
    jobs = ctx.store.jobs(limit=100)
    return {
        "ok": True,
        "busy": ctx.runner.busy,
        "current_job": ctx.runner.current_job_id,
        "current_message": ctx.runner.current_message,
        "queued": sum(1 for j in jobs if j["state"] == "queued"),
        "running": sum(1 for j in jobs if j["state"] in ("running", "starting")),
        "model": cfg.get("llm_model", ""),
        "provider": cfg.get("llm_provider", "openai"),
        "model_configured": llm.configured(),
        "max_minutes": cfg.get("max_minutes", 45),
        "extension_version": CTX.extension_version,
        "uptime_seconds": int(__import__("time").time() - CTX.started_at),
    }


@router.get("/api/ping")
def ping():
    return {"ok": True, "app": "edpuzzle-auto"}


# -------------------------------------------------------------------- jobs
@router.post("/api/jobs")
def create_job(body: JobIn):
    ctx = require()
    try:
        clean = urls.check(body.url)
    except urls.BadUrl as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    job = ctx.runner.enqueue(clean, label=body.label, source="ui")
    return {"ok": True, "job": job_summary(job)}


@router.get("/api/jobs")
def list_jobs(limit: int = 30):
    ctx = require()
    return {"ok": True, "jobs": [job_summary(j) for j in ctx.store.jobs(limit=max(1, min(limit, 200)))]}


@router.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    ctx = require()
    job = ctx.store.job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="no such job")
    return {
        "ok": True,
        "job": job_summary(job),
        "events": ctx.store.events(job_id, limit=120),
        "busy": ctx.runner.busy,
        "current_job": ctx.runner.current_job_id,
    }


@router.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    ctx = require()
    if not ctx.store.job(job_id):
        raise HTTPException(status_code=404, detail="no such job")
    return {"ok": ctx.runner.cancel(job_id)}


@router.get("/api/jobs/{job_id}/screenshot")
def job_screenshot(job_id: str):
    ctx = require()
    job = ctx.store.job(job_id)
    if not job or not job.get("screenshot"):
        raise HTTPException(status_code=404, detail="no screenshot")
    path = os.path.join(SHOT_DIR, os.path.basename(job["screenshot"]))
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="screenshot missing")
    return FileResponse(path, media_type="image/png")


# ---------------------------------------------------------------- settings
@router.get("/api/settings")
def get_settings():
    ctx = require()
    cfg = ctx.store.config()
    llm = llm_mod.from_config(cfg)
    return {
        "ok": True,
        "llm_provider": cfg.get("llm_provider", "openai"),
        "llm_base_url": cfg.get("llm_base_url", ""),
        "llm_model": cfg.get("llm_model", ""),
        "llm_api_key_set": bool(cfg.get("llm_api_key")),
        "llm_api_key_masked": llm_mod.mask(cfg.get("llm_api_key", "")),
        "max_tokens": cfg.get("max_tokens", 700),
        "max_minutes": cfg.get("max_minutes", 45),
        "model_configured": llm.configured(),
        "api_token": ctx.store.token(),
        "mcp_url": "/mcp/",
        "extension_version": CTX.extension_version,
    }


@router.post("/api/settings")
def save_settings(body: SettingsIn):
    ctx = require()
    patch = body.model_dump(exclude_none=True)
    if "llm_api_key" in patch:
        value = str(patch["llm_api_key"]).strip()
        if not value or value == MASK:
            patch.pop("llm_api_key")
        else:
            patch["llm_api_key"] = value
    if "llm_provider" in patch and patch["llm_provider"] not in ("openai", "anthropic"):
        raise HTTPException(status_code=400, detail="provider must be openai or anthropic")
    if "max_tokens" in patch:
        patch["max_tokens"] = max(64, min(4000, int(patch["max_tokens"])))
    if "max_minutes" in patch:
        patch["max_minutes"] = max(5, min(180, int(patch["max_minutes"])))
    if "llm_base_url" in patch:
        patch["llm_base_url"] = str(patch["llm_base_url"]).strip()
    for k, v in patch.items():
        ctx.store.set(k, v)
    return get_settings()


@router.post("/api/settings/test")
def test_settings():
    ctx = require()
    cfg = ctx.store.config()
    llm = llm_mod.from_config(cfg)
    if not llm.configured():
        raise HTTPException(status_code=400, detail="Add a model and an API key first.")
    try:
        reply = llm.test()
    except llm_mod.LlmError as exc:
        return {"ok": False, "error": str(exc), "code": exc.code}
    return {"ok": True, "reply": reply}


# ----------------------------------------------------------------- browser
@router.post("/api/browser/open")
def browser_open(body: OpenIn):
    """Navigate the shared Firefox (login flow, manual checks). Only when idle."""
    ctx = require()
    if ctx.runner.busy:
        raise HTTPException(status_code=409, detail="a job is running — use the live view")
    try:
        with ctx.runner.driver_session() as driver:
            driver.navigate(body.url, timeout=45)
            driver.ensure_bridge()
            return {
                "ok": True,
                "url": driver.url(),
                "title": driver.title(),
                "login_wall": driver.login_wall(),
            }
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"could not drive Firefox: {exc}") from exc


SELFTEST_URL = "http://127.0.0.1:8080/fixture"


@router.get("/fixture", response_class=HTMLResponse)
def fixture():
    """The rehearsal page a self-test job drives."""
    return HTMLResponse(FIXTURE_HTML)


@router.post("/api/selftest")
def selftest():
    """Run the whole loop against the rehearsal page instead of a real assignment."""
    ctx = require()
    if ctx.runner.busy:
        raise HTTPException(status_code=409, detail="a job is already running")
    job = ctx.runner.enqueue(SELFTEST_URL, label="rehearsal", source="selftest")
    return {"ok": True, "job": job, "url": SELFTEST_URL}


@router.post("/api/debug/snapshot")
def debug_snapshot():
    """Save the current page's HTML + a screenshot for troubleshooting."""
    ctx = require()
    if ctx.runner.busy:
        raise HTTPException(status_code=409, detail="a job is running — snapshot it after it stops")
    import time as _time

    stamp = _time.strftime("%Y%m%d-%H%M%S")
    html_path = os.path.join(SHOT_DIR, f"manual-{stamp}.html")
    png_path = os.path.join(SHOT_DIR, f"manual-{stamp}.png")
    try:
        with ctx.runner.driver_session() as driver:
            driver.ensure_bridge()
            html = driver.js("return String(document.body ? document.body.outerHTML : '')",
                             new_sandbox=False) or ""
            html = str(html)[:400000]
            with open(html_path, "w", encoding="utf-8") as fh:
                fh.write(html or "")
            driver.screenshot(png_path)
            return {
                "ok": True,
                "url": driver.url(),
                "title": driver.title(),
                "html_bytes": len(html or ""),
                "html_file": os.path.basename(html_path),
                "png_file": os.path.basename(png_path),
            }
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"could not snapshot: {exc}") from exc


@router.get("/api/browser/state")
def browser_state():
    ctx = require()
    if ctx.runner.busy:
        return {"ok": True, "busy": True, "url": "", "title": ""}
    try:
        with ctx.runner.driver_session() as driver:
            return {"ok": True, "busy": False, "url": driver.url(), "title": driver.title()}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "busy": False, "error": str(exc)}


# ------------------------------------------------------------- agent (REST)
@router.post("/agent/solve")
def agent_solve(body: JobIn):
    """Same as POST /api/jobs, for agents that speak REST instead of MCP."""
    ctx = require()
    try:
        clean = urls.check(body.url)
    except urls.BadUrl as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    job = ctx.runner.enqueue(clean, label=body.label, source="agent")
    return {"ok": True, "job": job_summary(job)}


@router.get("/agent/jobs/{job_id}")
def agent_job(job_id: str):
    ctx = require()
    job = ctx.store.job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="no such job")
    return {"ok": True, "job": job_summary(job), "events": ctx.store.events(job_id, limit=60)}
