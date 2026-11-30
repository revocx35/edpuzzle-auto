"""Process-wide singletons, set once at startup (keeps FastAPI routes thin)."""
from __future__ import annotations

import time
from typing import Any, Optional


class Context:
    store: Any = None
    runner: Any = None
    mcp: Any = None
    started_at: float = 0.0
    extension_version: str = ""


CTX = Context()
CTX.started_at = time.time()


def require() -> Context:
    if CTX.store is None or CTX.runner is None:
        raise RuntimeError("app context not initialised")
    return CTX


def job_summary(job: Optional[dict]) -> Optional[dict]:
    if not job:
        return None
    return {
        "job_id": job["id"],
        "url": job["url"],
        "label": job.get("label") or "",
        "state": job["state"],
        "message": job.get("message") or "",
        "progress": job.get("progress") or "",
        "source": job.get("source") or "ui",
        "created_at": job.get("created_at"),
        "started_at": job.get("started_at"),
        "finished_at": job.get("finished_at"),
        "screenshot": job.get("screenshot") or "",
    }
