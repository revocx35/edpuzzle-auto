"""General-homework service: submit, AI review, revise, upload, finish.

Homework is not driven by the browser. An agent reads Google Classroom, solves
the work and submits the text here; the app's model reviews it for
human-likeness and completeness; a failing review goes back to the agent for a
revision; a passing one parks the entry as `ready`, where the user picks up the
finished file, uploads it and marks the entry finished.

Every transition is stored as an event, so the General tab and MCP show the same
story.
"""
from __future__ import annotations

import json
import time
from typing import Any, Optional

from . import llm as llm_mod
from . import review as review_mod

SUBMITTED = "submitted"
REVIEWING = "reviewing"
REVISE = "revise"
READY = "ready"
UPLOADED = "uploaded"
FINISHED = "finished"
CANCELLED = "cancelled"
# Found by an agent, waiting for the user to approve it into the queue.
DISCOVERED = "discovered"
# Approved by the user; the next agent run picks it up.
QUEUED = "queued"

ACTIVE_STATES = (DISCOVERED, QUEUED, SUBMITTED, REVIEWING, REVISE, READY, UPLOADED)
TERMINAL_STATES = (FINISHED, CANCELLED)
# States where the user can hand in the finished file.
UPLOAD_STATES = (READY, UPLOADED)
# States a submission may start from.
SUBMIT_STATES = (DISCOVERED, QUEUED, REVISE)
QUEUE_CAP = 25


class HomeworkError(RuntimeError):
    def __init__(self, message: str, code: str = "homework_error"):
        super().__init__(message)
        self.code = code


def view(store, homework: dict, events: Optional[list[dict]] = None) -> dict[str, Any]:
    try:
        sources = json.loads(homework.get("sources") or "[]")
    except ValueError:
        sources = []
    out = {
        "homework_id": homework["id"],
        "title": homework.get("title") or "",
        "subject": homework.get("subject") or "",
        "course": homework.get("course") or "",
        "course_id": homework.get("course_id") or "",
        "coursework_id": homework.get("coursework_id") or "",
        "page_url": homework.get("page_url") or "",
        "due_at": homework.get("due_at") or "",
        "instructions": homework.get("instructions") or "",
        "submission": homework.get("submission") or "",
        "sources": sources,
        "state": homework.get("state") or "",
        "verdict": homework.get("verdict") or "",
        "review": _review_json(homework),
        "review_score": homework.get("review_score"),
        "revision": homework.get("revision") or 0,
        "max_revisions": _max_revisions(store),
        "finished_file": homework.get("finished_file") or "",
        "finished_url": (f"/api/homework/{homework['id']}/finished"
                         if homework.get("finished_file") else ""),
        "created_at": homework.get("created_at"),
        "updated_at": homework.get("updated_at"),
        "finished_at": homework.get("finished_at"),
    }
    if events is not None:
        out["events"] = [{"at": e["at"], "level": e["level"], "message": e["message"]}
                         for e in events[-60:]]
    return out


def _review_json(homework: dict) -> Optional[dict]:
    raw = homework.get("review") or ""
    if not raw:
        return None
    try:
        out = json.loads(raw)
    except ValueError:
        return None
    return out if isinstance(out, dict) else None


def _max_revisions(store) -> int:
    try:
        return int(store.get("max_revisions", 6))
    except (TypeError, ValueError):
        return 6


def _get(store, homework_id: str) -> dict:
    homework = store.homework(homework_id)
    if not homework:
        raise HomeworkError("no such homework", "not_found")
    return homework


def discover(store, **fields: Any) -> tuple[dict, bool]:
    """Record a homework an agent found. Returns (homework, created).

    Deduplicated on the Classroom coursework id, else on course + title, so a
    second pass over the same list does not pile up duplicates.
    """
    title = str(fields.get("title") or "").strip()
    if not title:
        raise HomeworkError("A title is required.", "bad_request")
    coursework_id = str(fields.get("coursework_id") or "").strip()
    course_id = str(fields.get("course_id") or "").strip()
    course = str(fields.get("course") or "").strip()

    for existing in store.homeworks(limit=300):
        if existing["state"] in TERMINAL_STATES:
            continue
        if coursework_id and existing.get("coursework_id") == coursework_id:
            return existing, False
        if (not coursework_id and existing.get("title", "").lower() == title.lower()
                and existing.get("course", "").lower() == course.lower()
                and existing.get("course_id", "") == course_id):
            return existing, False

    homework = store.create_homework(
        title=title[:300],
        subject=str(fields.get("subject") or "").strip()[:120],
        course=course[:200],
        course_id=course_id[:200],
        coursework_id=coursework_id[:200],
        page_url=str(fields.get("page_url") or "").strip()[:500],
        due_at=str(fields.get("due_at") or "").strip()[:80],
        instructions=str(fields.get("instructions") or "").strip()[:20000],
    )
    store.update_homework(homework["id"], state=DISCOVERED)
    store.homework_event(homework["id"], "Found by an agent — waiting for approval.", level="info")
    return _get(store, homework["id"]), True


def enqueue(store, homework_id: str) -> dict:
    """The user's Add to queue: discovered/review changes become queued."""
    homework = _get(store, homework_id)
    if homework["state"] in TERMINAL_STATES:
        raise HomeworkError(f"Homework is {homework['state']}; find it again.", "bad_state")
    if homework["state"] == QUEUED:
        return homework
    if homework["state"] not in (DISCOVERED, REVISE, SUBMITTED):
        raise HomeworkError(f"Homework is {homework['state']}; it is already past the queue.",
                            "bad_state")
    queued = [h for h in store.homeworks(limit=500, states=[QUEUED])]
    if len(queued) >= QUEUE_CAP:
        raise HomeworkError(f"The queue is full ({QUEUE_CAP}). Finish or remove one first.",
                            "queue_full")
    store.update_homework(homework_id, state=QUEUED)
    store.homework_event(homework_id, "Added to the queue by the user.", level="ok")
    return _get(store, homework_id)


def dequeue(store, homework_id: str) -> dict:
    """Take a queued entry back out; it returns to the discovered list."""
    homework = _get(store, homework_id)
    if homework["state"] != QUEUED:
        raise HomeworkError("Only a queued homework can be removed from the queue.", "bad_state")
    store.update_homework(homework_id, state=DISCOVERED)
    store.homework_event(homework_id, "Removed from the queue.", level="warn")
    return _get(store, homework_id)


def queue(store, limit: int = 25) -> list[dict]:
    """The work an agent should pick up on its next run, oldest approval first."""
    rows = store.homeworks(limit=limit, states=[QUEUED])
    return sorted(rows, key=lambda h: h.get("updated_at") or h.get("created_at") or 0)


def submit(store, **fields: Any) -> dict:
    """Create the entry from an agent submission and review it once.

    With `homework_id` the submission fills an existing discovered/queued entry
    instead of creating a second record for the same task.
    """
    title = str(fields.get("title") or "").strip()
    submission = str(fields.get("submission") or "").strip()
    if not submission:
        raise HomeworkError("The submission text is empty — solve the work first.", "bad_request")

    sources = fields.get("sources") or []
    if isinstance(sources, str):
        sources = [sources]
    sources = [str(s).strip() for s in sources if str(s).strip()][:50]

    homework_id = str(fields.get("homework_id") or "").strip()
    if homework_id:
        homework = _get(store, homework_id)
        if homework["state"] in TERMINAL_STATES:
            raise HomeworkError(f"Homework is {homework['state']}; find it again.", "bad_state")
        patch = {
            "submission": submission[:40000],
            "sources": json.dumps(sources),
            "state": SUBMITTED,
        }
        if title:
            patch["title"] = title[:300]
        if str(fields.get("instructions") or "").strip():
            patch["instructions"] = str(fields["instructions"]).strip()[:20000]
        store.update_homework(homework_id, **patch)
        store.homework_event(homework_id, "Submission filled in by the agent.", level="info")
        try:
            review_now(store, homework_id)
        except HomeworkError:
            pass
        return _get(store, homework_id)

    if not title:
        raise HomeworkError("A title is required.", "bad_request")

    homework = store.create_homework(
        title=title[:300],
        subject=str(fields.get("subject") or "").strip()[:120],
        course=str(fields.get("course") or "").strip()[:200],
        course_id=str(fields.get("course_id") or "").strip()[:200],
        coursework_id=str(fields.get("coursework_id") or "").strip()[:200],
        page_url=str(fields.get("page_url") or "").strip()[:500],
        due_at=str(fields.get("due_at") or "").strip()[:80],
        instructions=str(fields.get("instructions") or "").strip()[:20000],
        submission=submission[:40000],
        sources=json.dumps(sources),
    )
    store.homework_event(homework["id"], "Submitted by an agent.", level="info")
    try:
        review_now(store, homework["id"])
    except HomeworkError:
        pass  # stored as submitted with the failure event; the caller reports it
    return _get(store, homework["id"])


def revise(store, homework_id: str, submission: str, sources: Optional[list[str]] = None,
           note: str = "") -> dict:
    homework = _get(store, homework_id)
    if homework["state"] in TERMINAL_STATES:
        raise HomeworkError(f"Homework is {homework['state']}; start a new submission.", "bad_state")
    text = (submission or "").strip()
    if not text:
        raise HomeworkError("The revised submission is empty.", "bad_request")
    revision = int(homework.get("revision") or 0) + 1
    store.update_homework(homework_id, submission=text[:40000], revision=revision,
                          finished_file="", state=REVISE)
    if sources is not None:
        cleaned = [str(s).strip() for s in sources if str(s).strip()][:50]
        store.update_homework(homework_id, sources=json.dumps(cleaned))
    message = f"Revision {revision} submitted" + (f": {note.strip()}" if note.strip() else ".")
    store.homework_event(homework_id, message, level="info")
    try:
        review_now(store, homework_id)
    except HomeworkError:
        pass
    return _get(store, homework_id)


def review_now(store, homework_id: str) -> dict:
    """Run one review pass and store its verdict.

    Returns the homework row. A provider failure leaves the entry in `submitted`
    (or `revise`) with a stored error event instead of losing the work.
    """
    homework = _get(store, homework_id)
    if homework["state"] in TERMINAL_STATES:
        raise HomeworkError(f"Homework is {homework['state']}; it cannot be reviewed.", "bad_state")

    cfg = store.config()
    if int(homework.get("revision") or 0) > _max_revisions(store):
        store.homework_event(
            homework_id,
            f"Revision cap reached ({_max_revisions(store)}) — mark finished or start over.",
            level="warn",
        )

    llm = llm_mod.from_config(cfg)
    if not llm.configured():
        store.update_homework(homework_id, state=SUBMITTED)
        store.homework_event(homework_id, "No model configured — review skipped.", level="warn")
        raise HomeworkError("No model configured. Add one in Settings, then review again.",
                            "not_configured")

    store.update_homework(homework_id, state=REVIEWING, finished_file="")
    store.homework_event(homework_id, "Review started.", level="info")
    try:
        raw = llm.complete(review_mod.SYSTEM_PROMPT, review_mod.build_prompt(homework))
    except llm_mod.LlmError as exc:
        fallback = REVISE if homework["state"] in (REVISE, READY, UPLOADED) else SUBMITTED
        store.update_homework(homework_id, state=fallback)
        store.homework_event(homework_id, f"Review failed: {exc}", level="error")
        raise HomeworkError(str(exc), exc.code) from exc

    parsed = review_mod.parse_review(raw)
    verdict = review_mod.decide(parsed, int(cfg.get("review_min_score", 78) or 78))
    store.update_homework(
        homework_id,
        verdict=verdict,
        review=json.dumps(parsed),
        review_score=parsed["score"],
        state=READY if verdict == "pass" else REVISE,
    )
    if verdict == "pass":
        store.homework_event(
            homework_id,
            "Review passed — submission stays. Upload the finished homework, then mark it finished.",
            level="ok",
        )
    else:
        count = len(parsed["problems"])
        store.homework_event(
            homework_id,
            f"Review asked for changes ({count} problem{'s' if count != 1 else ''}).",
            level="warn",
        )
    return _get(store, homework_id)


def attach_finished(store, homework_id: str, filename: str) -> dict:
    homework = _get(store, homework_id)
    if homework["state"] not in UPLOAD_STATES:
        raise HomeworkError(
            "Upload the file only after the review passed (state ready).", "bad_state"
        )
    store.update_homework(homework_id, finished_file=filename, state=UPLOADED)
    store.homework_event(homework_id, f"Finished file uploaded: {filename}", level="ok")
    return _get(store, homework_id)


def mark_finished(store, homework_id: str) -> dict:
    homework = _get(store, homework_id)
    if homework["state"] not in UPLOAD_STATES:
        raise HomeworkError("Only a reviewed submission can be marked finished.", "bad_state")
    if not homework.get("finished_file"):
        raise HomeworkError("Upload the finished homework first.", "upload_required")
    store.update_homework(homework_id, state=FINISHED, finished_at=time.time())
    store.homework_event(homework_id, "Marked finished.", level="ok")
    return _get(store, homework_id)


def cancel(store, homework_id: str) -> dict:
    homework = _get(store, homework_id)
    if homework["state"] in TERMINAL_STATES:
        return homework
    store.update_homework(homework_id, state=CANCELLED)
    store.homework_event(homework_id, "Cancelled.", level="warn")
    return _get(store, homework_id)
