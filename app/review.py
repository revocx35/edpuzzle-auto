"""AI review of a general-homework submission.

The agent solves the work and submits it through the MCP; before anything is
shown to the user as ready, this module asks the configured model whether the
submission reads like a real student wrote it for this assignment. The verdict is
deliberately harsh: a single blocking problem sends it back for a revision.

The review is advisory to the flow, but deterministic in shape: `parse_review`
normalises whatever the model returned into `{verdict, score, problems, notes}`
so the state machine never has to guess.
"""
from __future__ import annotations

import json
from typing import Any

from . import answers

SYSTEM_PROMPT = (
    "You are the submission checker of a school homework app. A student's work was "
    "solved by an AI agent and will be handed in as theirs. Judge two things, in this order:\n"
    "1) Does it look like a real student wrote and formatted it for this exact assignment?\n"
    "2) Does it actually fulfil the instructions (every part, right length and format)?\n"
    "Flag as problems, with concrete fixes: text that reads machine-generated (uniform sentence "
    "length, 'In conclusion', 'Furthermore', em-dash overuse, bullet lists where prose was asked, "
    "perfectly parallel phrasing), answers that miss a sub-question, wrong format (essay vs table, "
    "missing working, missing citations), invented facts or quotes, and anything a teacher would "
    "mark down. Ignore minor style nits when the work is already good.\n"
    "Reply with JSON only, no markdown fences, no text outside the object."
)

_VERDICTS = {"pass": "pass", "ok": "pass", "accept": "pass", "accepted": "pass",
             "revise": "revise", "revise!": "revise", "fail": "revise", "reject": "revise"}


def build_prompt(homework: dict) -> str:
    lines = [
        f"COURSE: {homework.get('course') or '(unknown)'}",
        f"SUBJECT: {homework.get('subject') or '(unknown)'}",
        f"ASSIGNMENT TITLE: {homework.get('title') or '(untitled)'}",
    ]
    if homework.get("due_at"):
        lines.append(f"DUE: {homework['due_at']}")
    lines += [
        "",
        "TEACHER'S INSTRUCTIONS:",
        (homework.get("instructions") or "(none given)")[:12000],
        "",
        "THE STUDENT'S SUBMISSION:",
        (homework.get("submission") or "(empty)")[:20000],
    ]
    sources = homework.get("sources") or []
    if isinstance(sources, str):
        try:
            sources = json.loads(sources)
        except ValueError:
            sources = [sources]
    if sources:
        lines += ["", "SOURCES THE AGENT USED:"] + [f"- {s}" for s in sources[:20]]
    lines += [
        "",
        "Reply with JSON only:",
        '{"verdict":"pass|revise","score":0-100,"problems":[{"where":"...","issue":"...","fix":"..."}],'
        '"notes":"one or two sentences"}',
        "pass means it can be handed in as a human student's work. score is human-likeness and "
        "completeness combined. Any blocking problem means revise.",
    ]
    return "\n".join(lines)


def _text(value: Any) -> str:
    return answers.norm(value)


def parse_review(raw: Any) -> dict:
    """Normalise a model reply into a stable verdict object."""
    parsed = answers.parse_json_loose(raw)
    if not isinstance(parsed, dict):
        parsed = {}
    verdict = _VERDICTS.get(_text(parsed.get("verdict")).lower(), "")
    problems: list[dict] = []
    for item in parsed.get("problems") or []:
        if isinstance(item, dict):
            issue = _text(item.get("issue") or item.get("problem") or item.get("detail"))
            if issue:
                problems.append({
                    "where": _text(item.get("where") or item.get("location")),
                    "issue": issue,
                    "fix": _text(item.get("fix") or item.get("suggestion")),
                })
        elif isinstance(item, str) and _text(item):
            problems.append({"where": "", "issue": _text(item), "fix": ""})
    try:
        raw_score = parsed.get("score")
        score = float(raw_score) if raw_score is not None else None
    except (TypeError, ValueError):
        score = None
    if score is not None:
        score = max(0.0, min(100.0, score))
    if not verdict:
        verdict = "revise" if problems else "pass"
    if problems and verdict == "pass":
        # A listed blocking problem outranks a lenient headline.
        verdict = "revise"
    if score is not None and score < 60 and verdict == "pass":
        verdict = "revise"
    return {
        "verdict": verdict,
        "score": score,
        "problems": problems,
        "notes": _text(parsed.get("notes") or parsed.get("summary") or parsed.get("explanation")),
    }


def decide(parsed: dict, min_score: int) -> str:
    """The stored verdict: pass only when the review is clean and scores high enough."""
    if parsed["verdict"] != "pass" or parsed["problems"]:
        return "revise"
    if parsed["score"] is not None and parsed["score"] < min_score:
        return "revise"
    return "pass"


def warnings(parsed: dict) -> list[str]:
    """Non-blocking observations worth showing the user."""
    if parsed.get("notes"):
        return [parsed["notes"]]
    return []
