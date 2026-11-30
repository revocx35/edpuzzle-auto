# Architecture

## Goal

Take an Edpuzzle assignment link and finish the assignment inside a real Firefox that is
signed in as the user: answer every question with a model, press Submit/Continue/Finish,
report progress to a web UI and to an MCP agent.

## Hard rules

1. **One browser, one job.** The Firefox instance is shared state; the worker runs jobs
   strictly in order and the API refuses live navigation while a job owns the browser.
2. **The model key stays in the app.** It lives in `/data/app.db`, is used only by
   `app/llm.py`, and is never injected into the page, logged or returned unmasked.
3. **Agent endpoints are token-gated.** `/mcp` and `/agent/*` require a bearer token even
   when the site sits behind SSO, because agents cannot complete an SSO flow.
4. **Never guess a button.** Every synthetic click is classified by whole-label match
   (Submit / Check / Continue / Next question / Try again / Finish) and scoped to the
   question card. "Rewatch", nav links and anything else is unreachable.
5. **Bounded actions.** One Submit per question, at most `retries_per_question` retries,
   a per-question action cap, a per-job deadline, and a stop-with-a-reason path.

## Processes (one container)

| Process | Role |
| --- | --- |
| `Xvfb :99` | virtual display, 1600×1000 |
| `x11vnc` | VNC server on 127.0.0.1:5900 |
| `websockify` | noVNC websocket on 127.0.0.1:6080 (proxied by the app) |
| `firefox-esr` | the kiosk browser, persistent profile at `/data/firefox/profile` |
| `uvicorn app.main:app` | UI, API, MCP, noVNC proxy |

Supervisor keeps all five alive; `docker compose logs` shows them line by line.

## Data flow

```
UI / MCP ──POST /api/jobs | solve_edpuzzle──► Store (SQLite, state=queued)
                                              │
                                    Runner thread (FIFO)
                                              ▼
                                    Driver (Marionette, 127.0.0.1:2828)
                                              │  navigate + inject bridge
                                              ▼
                          Edpuzzle page: jsvendor (shared.js, scrape.js, bridge.js)
                                              │  __EA__.poll() / click() / play()
                                              ▼
                                    Solver state machine ──► LLM (app/llm.py)
                                              │
                                   Store: events + progress + screenshot
```

## Why these choices

**Firefox ESR, not release Firefox.** The bundled extension is unsigned. Release Firefox
enforces signatures unconditionally; ESR honours `xpinstall.signatures.required=false`, and
the XPI is dropped straight into `<profile>/extensions/`, so no policy file, no AMO account
and no user gesture is involved.

**Marionette, not WebDriver via Selenium.** Selenium would need a driver process, a session
per job and a separate profile (losing the login). Marionette is built into Firefox, speaks
JSON over a local socket, and — with `dom.webdriver.enabled=false` — does not stamp
`navigator.webdriver`, which Google's sign-in flow otherwise notices.

**Reuse `edpuzzle_ai`'s detection code, not its extension runtime.** `jsvendor/shared.js`
and `scrape.js` are vendored byte-for-byte from
[edpuzzle_ai](https://github.com/revocx35/edpuzzle_ai) v1.1.0 (hashed in `ext/README.md`).
They own every DOM heuristic: card detection by type label, `detectForText`, option
matching, action classification, selection state. `bridge.js` is the only new page code and
is a thin JSON-serialisable surface over those functions. The extension in `ext/` is still
installed: it is what presses Submit/Continue/Finish inside the page when the app is not
driving, and it is the fallback if the bridge cannot inject.

**Question list from the API, not just the DOM.** Edpuzzle's current card uses CSS-module
hash class names and several questions can share one timestamp. `quiz.py` fetches
`/api/v3/assignments/<id>` (or the `/learning/assignments/...` variant) and
`/api/v3/media/<contentId>` with the page's own cookies, then `bridge.js` uses the canonical
text to locate the visible card via `detectForText`. Without the API the app still works
from `scrape.detect()` alone.

**No video frames.** The player is a cross-origin YouTube embed; the canvas is tainted, so
frames cannot be captured and `tabs.captureVisibleTab` does not exist outside an extension.
The prompt therefore carries the question, the options and the video title. This is a
deliberate trade: a frame pipeline would need a screenshot channel from VNC into the model.

## Job state machine

```
queued ─► starting ─► running ─┬─► succeeded
                               ├─► failed      (message says why)
                               └─► cancelled
```

Per question (`app/solver.py`):

```
answer  ── click option / type text ──►  submit  ── click Submit once ──►  wait
   ▲                                        │                               │
   │                                        └──── Submit still disabled ────►│
   └──── Try again (retries left) ◄──────────────── feedback incorrect ──────┤
                                                                            ▼
                                                        advance ── click Continue
```

Then `current` clears, the next question becomes visible when the video resumes, and after
the last one `finishIfReady` presses Finish exactly once.

## Security model

- SSO (authentik forward auth) in front of the UI and API; `/mcp` and `/agent/*` bypass SSO
  but require `Authorization: Bearer <token>` — generated on first boot, shown in Settings,
  rotatable by clearing the row or setting `API_TOKEN`.
- The Google session lives only in the container volume. Anyone who reaches the UI or the
  live view controls that session — keep both behind SSO and HTTPS.
- The app never stores Edpuzzle credentials; it reuses the browser's cookies.
- No telemetry, no outbound calls except the configured model endpoint and Edpuzzle itself.

## Failure modes

| Failure | Behaviour |
| --- | --- |
| Profile lost the Google session | job fails with `sign-in required`; live view lets you fix it |
| Extension missing from the profile | the app still drives the page through the bridge |
| API question list unavailable | degrades to DOM detection, logs a warning |
| Model 401/429/timeout | job fails with the provider's message |
| Submit never enables | bounded wait, then stop with a reason on that question |
| Finish pressed but still on screen | fails after 8 s and asks for a manual submit |
| Container restart mid-job | todos marked failed at boot (`requeue_running`) |
| Two links at once | queued; the worker takes them in order |

## Tests

- `tests/test_core.py` — URL validation, model JSON coercion and option matching, store
  lifecycle, and the solver against a scripted `FakePage`: select → submit → correct →
  continue → finish, plus a wrong-answer retry and the login-wall stop.
- `tests/test_api.py` — pages render, bad links rejected, settings masking, agent 401s and
  the MCP mount.
- No browser is needed: `Driver` and `FakePage` share one small contract
  (`navigate`, `poll`, `call`, `play`, `video_state`, `login_wall`).
