# AGENTS.md — working on Edpuzzle Auto

Guidance for AI coding agents (and humans) changing this repo.

## Non-negotiable rules

1. **One browser, one job.** Firefox is shared state. Do not start a second driver session
   while a job runs; use `Runner.driver_session()` (which locks) and refuse with 409 when
   busy. Two sessions on one Marionette port fail in confusing ways.
2. **The key never leaves the app.** `llm_api_key` must not be injected into the page,
   written to a job record, logged, or returned unmasked by any endpoint.
3. **Every click is classified, not guessed.** Use `__EA__.click("submit"|"advance"|
   "finish"|"retry")` and `__EA__.clickOption(i)`. Never add a raw
   `document.querySelector(...).click()` in Python. New labels go into
   `jsvendor/shared.js` (`classifyAction` / `classifyFinish`) as whole-string matches.
4. **Bounded automation.** A new step needs a cap (actions per question, wall clock, retry
   count) and a stop-with-message path. Never let a loop run unbounded on a page.
5. **No secrets, hosts or paths in the repo.** The image installs nothing outside the
   Dockerfile; the app reads only `DB_PATH`, `SHOT_DIR`, `API_TOKEN`, `LOG_LEVEL`.

## Layout

- `app/solver.py` — the per-question state machine. All pacing and decisions live here;
  keep it free of DOM knowledge (it only speaks the page contract).
- `app/driver.py` — Marionette transport and the bridge injection. It is the only place
  that talks to Firefox; it must keep the same small contract as `tests/test_core.py`'s
  `FakePage` (`navigate`, `poll`, `call`, `play`, `video_state`, `login_wall`, `title`).
- `app/jsvendor/` — **vendored** from `edpuzzle_ai` (see `ext/README.md`). Do not hand-edit
  detection logic here; change it upstream, release, then re-copy and update the hashes.
  `bridge.js` is ours and may change freely.
- `app/quiz.py` — page-context fetch of Edpuzzle's API. Any new endpoint guess goes here,
  with a fallback, never as the only path.
- `app/api.py` / `app/mcp_server.py` — HTTP and MCP surfaces. Both must return
  `{ok: false, error}` rather than raising for user errors.
- `app/store.py` — SQLite. `update_job` whitelists columns on purpose; keep it that way.
- `docker/` — supervisord, entrypoint, kiosk `user.js`. Prefs that matter: ESR signature
  bypass, `marionette.enabled`, `dom.webdriver.enabled=false`, autoplay, mute, no telemetry.

## Commands

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
.venv/bin/python -m pytest tests -q     # 22 tests, no browser needed
docker compose up -d --build            # build + run the real thing
docker compose logs -f app              # supervisord output for all five processes
```

Run the tests before every commit. A change to `solver.py` needs a `FakePage` scenario; a
change to `driver.py` needs a live run on a real assignment.

## Conventions

- Plain Python 3.11+ (the image has 3.13), FastAPI, no ORM, no build step for the UI.
- Two-space indent in HTML/CSS/JS, four in Python; double quotes in Python.
- UI text is plain English, sentence case; numeric ids in `mono`.
- Jobs are the unit of truth: every user-visible step must also be a store event, so the UI
  and `job_status` show the same story.

## Domain notes that save time

- Assignment URL: `https://edpuzzle.com/assignments/<id>/watch`, optional
  `?attachmentId=<id>` for new-style assignments. `app/urls.py` is the only validator.
- The player is a YouTube embed (`youtubeeducation.com`), so `document.querySelector('video')`
  is empty in the top document: `Driver.play()` and `video_state()` walk the frames.
- Edpuzzle pauses at `question.time` (seconds, float). Several questions can share a
  timestamp — `bridge.js` prefers the card whose text matches, exactly like `edpuzzle_ai`.
- The question card uses CSS-module hashes; never add a class selector. Text and aria state
  only.
- `navigator.webdriver` must stay false (`dom.webdriver.enabled=false`), or Google's
  sign-in flow refuses the browser.
- Root inside the container: Firefox runs as root with `--profile /data/firefox/profile`;
  the entrypoint refreshes `user.js` and the XPI on every start.

## Verified-by-hand list (keep it true)

- Live: container boots, all five processes `RUNNING`, `:8080` answers.
- Live: Google/Edpuzzle sign-in survives a `docker compose restart`.
- Live: one real assignment runs to `succeeded` with a screenshot.
- Live: `/mcp/` with the token lists 5 tools; without it, 401.
