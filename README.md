# Edpuzzle Auto

A docker-compose appliance that runs a real Firefox signed in to Edpuzzle, solves an
assignment link you give it, and submits the answers — with a web UI, a live view of the
browser, and an MCP server so an AI agent can hand it links.

```
you / agent ──► web UI or MCP ──► job queue ──► Firefox (persistent profile)
                                                  │  Edpuzzle extension: detect + auto-submit
                                                  ▼
                                              assignment finished
```

- **Real browser, real session.** One persistent Firefox profile in a volume; you sign in to
  Edpuzzle with Google once, and every run reuses that session.
- **Live view.** The UI embeds the container's screen (noVNC), so you can watch it run, or
  take over to sign in / handle a captcha.
- **MCP server.** `solve_edpuzzle(url)` + `job_status(id)` + `list_jobs` + `cancel_job` +
  `app_status`, over streamable HTTP with a bearer token.
- **Jobs are queued**, one at a time, because there is one browser.

> It submits graded work under your own account. Use it only where that is allowed.

---

## How a run works

1. You paste a link: `https://edpuzzle.com/assignments/<id>/watch`.
2. The worker opens it in the kiosk Firefox, waits for the player.
3. The bundled [edpuzzle_ai](https://github.com/revocx35/edpuzzle_ai) detection code
   (vendored in `app/jsvendor/`) finds each question card and its options in the DOM.
4. The question list is also read from Edpuzzle's own API with your session, so questions
   that share a timestamp still resolve to the right card.
5. The configured model answers; the app clicks the option (or types a free-response
   answer), presses Submit once, reads the verdict, presses Continue, and moves on.
6. After the last question it presses Finish once and the job is done — with a screenshot.

If anything is unexpected it stops on that question and says why in the panel instead of
guessing. The guards are the same ones the extension uses: whole-label button matching
(never "Rewatch"), scoped to the question card, one submit per question, bounded actions.

## Requirements

- Docker + compose v2 on a Linux host with ~1.5 GB RAM free (Firefox + Xvfb).
- An API key for an OpenAI-compatible or Anthropic vision-capable-or-not model.
- An Edpuzzle account that can open the assignment (student session).

## Install

```bash
git clone https://github.com/revocx35/edpuzzle-auto.git
cd edpuzzle-auto
cp .env.example .env          # optional: pin API_TOKEN
docker compose up -d --build
```

Open `http://<host>:8080`.

### First run

1. **Settings → Model**: pick the provider, paste the base URL, model and API key, save,
   then **Test connection**. Without a key every job fails with a clear message.
2. **Jobs → Open the Edpuzzle login**, then use the live view to sign in with Google.
   The container's profile keeps that session across restarts.
3. Paste an assignment link and press **Solve it**.

### Behind a reverse proxy

The app listens on `:8080` and serves the UI, the MCP endpoint and the noVNC websocket on
that one port. Put it behind HTTPS with forward auth for humans and a token for agents:

- gate `/` and `/api/*` with your SSO (authentik forward auth works out of the box);
- leave `/mcp` and `/agent/*` reachable without SSO — they require
  `Authorization: Bearer <token>` themselves. The token is shown in Settings.

## Agent access (MCP)

The endpoint is `https://<host>/mcp/` using the streamable-HTTP transport.

```json
{
  "mcpServers": {
    "edpuzzle-auto": {
      "type": "http",
      "url": "https://solver.example.com/mcp/",
      "headers": { "Authorization": "Bearer <token from Settings>" }
    }
  }
}
```

Tools:

| Tool | Arguments | Returns |
| --- | --- | --- |
| `solve_edpuzzle` | `url`, `label?` | `{ok, job_id, state}` |
| `job_status` | `job_id` | state, message, progress, recent events |
| `list_jobs` | `limit?` | recent jobs, newest first |
| `cancel_job` | `job_id` | `{ok}` |
| `app_status` | — | model configured, busy, current job, queue depth |

REST fallback for agents without MCP: `POST /agent/solve {"url": "…"}` and
`GET /agent/jobs/<id>`, same Bearer token.

## Settings

| Setting | Meaning |
| --- | --- |
| Provider | `openai` (any `/chat/completions`) or `anthropic` (`/v1/messages`) |
| Base URL | API root, e.g. `https://api.openai.com/v1`, `https://openrouter.ai/api/v1`, `http://localhost:11434/v1` |
| Model | e.g. `gpt-4o-mini`, `claude-sonnet-4-5`, `google/gemini-2.5-flash` |
| API key | stored in `/data/app.db` inside the container |
| Max tokens | reply budget per question |
| Give up after | per-job wall-clock limit, default 45 min |

The key never enters the page. Model calls happen in the app process (`app/llm.py`).

## What it cannot do

- **No video frames.** Edpuzzle plays school videos through a cross-origin embed, so the
  video canvas is tainted and cannot be read. Answers come from the question text, the
  options and the video title. That is fine for most comprehension quizzes; it is not
  "watching" the video.
- **No captcha solving.** If Google or Edpuzzle challenges the session, the job fails with
  "sign-in required" — open the live view and handle it yourself.
- **One job at a time.** The browser is shared; extra jobs queue.
- **Not stealthy.** Edpuzzle can see the account, the watch time and the answer timings.

## Troubleshooting

| Symptom | Meaning |
| --- | --- |
| `sign-in required` | the profile lost the Google session — live view → sign in |
| `Model call failed: … 401` | wrong key in Settings |
| `The option never registered as selected` | Edpuzzle changed its card markup — update the vendored jsvendor files |
| job stuck in `running` | container restarted; jobs are marked failed on boot, re-run it |
| live view is black | `x11vnc`/`websockify` failed to start — check `docker compose logs` |

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
.venv/bin/python -m pytest tests -q      # 22 tests, no browser needed
docker compose up -d --build             # the real thing
```

The solver is driven against a `FakePage` in `tests/test_core.py`, which implements the same
contract as the Marionette driver — so the whole question→submit→continue→finish loop is
tested without Firefox.

## Layout

```
app/
  main.py        ASGI assembly, agent auth middleware, mounts
  api.py         HTTP API + the two pages
  mcp_server.py  MCP tools
  runner.py      job queue + the single browser worker
  solver.py      per-question state machine (the heart)
  driver.py      Marionette: navigate, inject the bridge, poll, screenshot
  quiz.py        question list from Edpuzzle's same-origin API (page fetch)
  answers.py     JSON parsing, option matching, prompt
  llm.py         OpenAI-compatible + Anthropic transport
  store.py       SQLite: jobs, events, config
  vnc.py         noVNC viewer + websocket proxy
  jsvendor/      shared.js, scrape.js (from edpuzzle_ai) + bridge.js
  static/        UI
docker/          supervisord, entrypoint, kiosk user.js
ext/             the bundled extension build (see ext/README.md)
tests/           pytest, no browser required
```

## License

MIT.
