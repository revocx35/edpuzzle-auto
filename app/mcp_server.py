"""MCP server: an agent drives Edpuzzle runs and general homework through Rubikon.

Mounted at /mcp (streamable HTTP). Every request needs
`Authorization: Bearer *** — the token is in Settings, or API_TOKEN.
"""
from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import FastMCP

from . import classroom
from . import homework as homework_mod
from . import llm as llm_mod
from . import urls

INSTRUCTIONS = (
    "Rubikon drives a real Firefox session that is signed in to Edpuzzle, and it is the "
    "hand-in desk for other schoolwork. For an Edpuzzle assignment call solve_edpuzzle and "
    "poll job_status until it is succeeded or failed.\n\n"
    "For any other homework: read the task (the classroom_overview tool proxies telerouter's "
    "Google Classroom if configured, otherwise use your own Classroom access) and record each "
    "task you find with discover_homework — the user presses Add to queue on the General tab. "
    "On the next run, call homework_queue, solve the approved items and call submit_homework "
    "with their homework_id plus the full submission text. Rubikon's own model reviews the "
    "submission for human-likeness and completeness. "
    "Poll homework_status: state 'revise' carries review problems — call revise_homework with "
    "the corrected full text and check again; state 'ready' means the review passed and the "
    "submission stays. After the user uploads the finished file, call finish_homework. "
    "Never claim the work is handed in before the job/homework is finished."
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
        "rubikon",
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

    # -------------------------------------------------------------- general
    @mcp.tool()
    def classroom_overview(days: int = 14, past_days: int = 7, include_done: bool = False) -> dict:
        """Due Google Classroom homework through telerouter (pages of Classroom's own text).

        Use it to pick work; read one assignment in full with telerouter's
        classroom_get_coursework/classroom_read_attachment tools.
        """
        cfg = store.config()
        try:
            data = classroom.overview(cfg, days=days, past_days=past_days,
                                      include_done=include_done)
        except classroom.ClassroomError as exc:
            return {"ok": False, "error": str(exc), "code": exc.code}
        return {"ok": True, **data}

    @mcp.tool()
    def discover_homework(title: str, instructions: str = "", subject: str = "", course: str = "",
                          course_id: str = "", coursework_id: str = "", page_url: str = "",
                          due_at: str = "") -> dict:
        """Record a homework you found so the user can approve it into the queue.

        Nothing is solved yet. Deduplicated on coursework_id (or course + title), so
        a repeated classroom pass returns the existing entry with created=false.
        """
        try:
            homework, created = homework_mod.discover(
                store, title=title, instructions=instructions, subject=subject, course=course,
                course_id=course_id, coursework_id=coursework_id, page_url=page_url, due_at=due_at,
            )
        except homework_mod.HomeworkError as exc:
            return {"ok": False, "error": str(exc), "code": exc.code}
        return {"ok": True, "created": created, "homework": homework_mod.view(store, homework)}

    @mcp.tool()
    def homework_queue(limit: int = 25) -> dict:
        """Approved homework waiting to be solved, oldest approval first.

        Call this on a run, solve each item, then submit_homework with its homework_id.
        """
        rows = homework_mod.queue(store, limit=max(1, min(int(limit or 25), 100)))
        return {"ok": True, "homework": [homework_mod.view(store, h) for h in rows]}

    @mcp.tool()
    def submit_homework(title: str = "", submission: str = "", instructions: str = "",
                        subject: str = "", course: str = "", course_id: str = "",
                        coursework_id: str = "", page_url: str = "", due_at: str = "",
                        sources: list[str] | None = None, homework_id: str = "") -> dict:
        """Hand in a solved non-Edpuzzle homework and let Rubikon review it.

        Pass homework_id to fill a queued discovery instead of creating a new record.
        submission is the full text the student would hand in. The review runs
        immediately; the returned homework has state 'ready' (passed, submission
        stays) or 'revise' (fix the listed problems and call revise_homework).
        """
        try:
            homework = homework_mod.submit(
                store, title=title, submission=submission, instructions=instructions,
                subject=subject, course=course, course_id=course_id,
                coursework_id=coursework_id, page_url=page_url, due_at=due_at,
                sources=sources or [], homework_id=homework_id,
            )
        except homework_mod.HomeworkError as exc:
            return {"ok": False, "error": str(exc), "code": exc.code}
        return {"ok": True, "homework": homework_mod.view(store, homework)}

    @mcp.tool()
    def revise_homework(homework_id: str, submission: str, sources: list[str] | None = None,
                        note: str = "") -> dict:
        """Replace the submission text with a revision and review it again."""
        try:
            homework = homework_mod.revise(store, homework_id, submission,
                                           sources=sources, note=note)
        except homework_mod.HomeworkError as exc:
            return {"ok": False, "error": str(exc), "code": exc.code}
        return {"ok": True, "homework": homework_mod.view(store, homework)}

    @mcp.tool()
    def review_homework(homework_id: str) -> dict:
        """Run another review pass on the stored submission."""
        try:
            homework = homework_mod.review_now(store, homework_id)
        except homework_mod.HomeworkError as exc:
            return {"ok": False, "error": str(exc), "code": exc.code}
        return {"ok": True, "homework": homework_mod.view(store, homework)}

    @mcp.tool()
    def homework_status(homework_id: str) -> dict:
        """State, review verdict, problems and recent events of one homework entry."""
        homework = store.homework(homework_id)
        if not homework:
            return {"ok": False, "error": "no such homework"}
        return {"ok": True, "homework": homework_mod.view(
            store, homework, store.homework_events(homework_id, limit=60))}

    @mcp.tool()
    def list_homework(limit: int = 10) -> dict:
        """Recent general homework, newest first."""
        rows = store.homeworks(limit=max(1, min(int(limit or 10), 50)))
        return {"ok": True, "homework": [homework_mod.view(store, h) for h in rows]}

    @mcp.tool()
    def finish_homework(homework_id: str) -> dict:
        """Mark a reviewed homework finished (the user has uploaded the finished file)."""
        try:
            homework = homework_mod.mark_finished(store, homework_id)
        except homework_mod.HomeworkError as exc:
            return {"ok": False, "error": str(exc), "code": exc.code}
        return {"ok": True, "homework": homework_mod.view(store, homework)}

    @mcp.tool()
    def cancel_homework(homework_id: str) -> dict:
        """Cancel a general homework entry."""
        try:
            homework = homework_mod.cancel(store, homework_id)
        except homework_mod.HomeworkError as exc:
            return {"ok": False, "error": str(exc), "code": exc.code}
        return {"ok": True, "homework": homework_mod.view(store, homework)}

    @mcp.tool()
    def app_status() -> dict:
        """Whether the browser is reachable, whether a model key is set, and what is running."""
        cfg = store.config()
        llm = llm_mod.from_config(cfg)
        return {
            "ok": True,
            "model_configured": llm.configured(),
            "model": cfg.get("llm_model", ""),
            "classroom_configured": classroom.configured(cfg),
            "busy": runner.busy,
            "current_job": runner.current_job_id,
            "message": runner.current_message,
            "queued": sum(1 for j in store.jobs(limit=50) if j["state"] == "queued"),
            "homework": store.homework_counts(),
        }

    return mcp


TOOLS = ["solve_edpuzzle", "job_status", "list_jobs", "cancel_job", "classroom_overview",
         "discover_homework", "homework_queue",
         "submit_homework", "revise_homework", "review_homework", "homework_status",
         "list_homework", "finish_homework", "cancel_homework", "app_status"]


def describe_tools() -> str:
    return json.dumps(TOOLS)
