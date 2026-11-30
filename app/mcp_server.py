"""MCP server: an AI agent can queue an Edpuzzle link and watch the job.

Mounted at /mcp (streamable HTTP). Every request needs
`Authorization: Bearer <token>` — the token is in Settings, or API_TOKEN.
"""
from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import FastMCP

from . import llm as llm_mod
from . import urls

INSTRUCTIONS = (
    "Edpuzzle Auto drives a real Firefox session that is signed in to Edpuzzle. "
    "Call solve_edpuzzle with an assignment link; the app opens it, answers every "
    "question with the configured model, presses Submit/Continue and finishes the "
    "assignment. Poll job_status until state is succeeded or failed."
)


def _job_view(job: dict, events: list[dict] | None = None) -> dict[str, Any]:
    out = {
        "job_id": job["id"],
        "state": job["state"],
        "message": job.get("message") or "",
        "progress": job.get("progress") or "",
        "url": job["url"],
        "label": job.get("label") or "",
        "created_at": job.get("created_at"),
        "started_at": job.get("started_at"),
        "finished_at": job.get("finished_at"),
    }
    if events is not None:
        out["events"] = [{"at": e["at"], "level": e["level"], "message": e["message"]}
                         for e in events[-40:]]
    return out


def build(store, runner) -> FastMCP:
    mcp = FastMCP(
        "edpuzzle-auto",
        instructions=INSTRUCTIONS,
        stateless_http=True,
        json_response=True,
        streamable_http_path="/",
    )

    @mcp.tool()
    def solve_edpuzzle(url: str, label: str = "") -> dict:
        """Queue an Edpuzzle assignment link for a hands-free run.

        Returns {job_id, state}. Poll job_status(job_id) for progress.
        """
        try:
            clean = urls.check(url)
        except urls.BadUrl as exc:
            return {"ok": False, "error": str(exc)}
        job = runner.enqueue(clean, label=label, source="mcp")
        return {"ok": True, "job_id": job["id"], "state": job["state"], "url": clean}

    @mcp.tool()
    def job_status(job_id: str) -> dict:
        """Full state of one job: state, message, progress and recent events."""
        job = store.job(job_id)
        if not job:
            return {"ok": False, "error": "no such job"}
        return {"ok": True, **_job_view(job, store.events(job_id, limit=60))}

    @mcp.tool()
    def list_jobs(limit: int = 10) -> dict:
        """Recent jobs, newest first."""
        jobs = store.jobs(limit=max(1, min(int(limit or 10), 50)))
        return {"ok": True, "jobs": [_job_view(j) for j in jobs]}

    @mcp.tool()
    def cancel_job(job_id: str) -> dict:
        """Cancel a queued or running job."""
        return {"ok": runner.cancel(job_id)}

    @mcp.tool()
    def app_status() -> dict:
        """Whether the browser is reachable, whether a model key is set, and what is running."""
        cfg = store.config()
        llm = llm_mod.from_config(cfg)
        return {
            "ok": True,
            "model_configured": llm.configured(),
            "model": cfg.get("llm_model", ""),
            "busy": runner.busy,
            "current_job": runner.current_job_id,
            "message": runner.current_message,
            "queued": sum(1 for j in store.jobs(limit=50) if j["state"] == "queued"),
        }

    return mcp


def describe_tools() -> str:
    return json.dumps(["solve_edpuzzle", "job_status", "list_jobs", "cancel_job", "app_status"])
