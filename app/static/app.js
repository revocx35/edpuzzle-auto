/* Edpuzzle Auto — jobs page. Vanilla JS, one poll loop, no build step. */
const $ = (id) => document.getElementById(id);

const state = {
  selected: null,
  jobs: [],
  status: null,
  timer: null,
  live: false,
};

function fmtTime(ts) {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function esc(text) {
  return String(text == null ? "" : text)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

async function api(path, options) {
  const res = await fetch(path, Object.assign({ headers: { "Content-Type": "application/json" } }, options));
  let body = null;
  try { body = await res.json(); } catch (err) { body = null; }
  if (!res.ok) {
    const detail = (body && (body.detail || body.error)) || res.statusText;
    throw new Error(detail);
  }
  return body;
}

/* ------------------------------------------------------------------ render */
function renderStatus(status) {
  state.status = status;
  const dot = $("browserDot");
  const text = $("browserText");
  if (!status) {
    dot.className = "dot err";
    text.textContent = "app unreachable";
    return;
  }
  if (status.busy) {
    dot.className = "dot warn";
    text.textContent = "running a job";
  } else {
    dot.className = status.model_configured ? "dot ok" : "dot warn";
    text.textContent = status.model_configured ? "browser idle · ready" : "model key missing";
  }
}

function renderNow(detail) {
  const job = detail && detail.job;
  const log = $("log");
  if (!job) {
    $("curState").textContent = "idle";
    $("curState").className = "state";
    $("curProgress").hidden = true;
    $("curMessage").textContent = "Nothing running. Paste a link above, or let an agent push one over MCP.";
    $("curUrlRow").hidden = true;
    $("curActions").hidden = true;
    log.textContent = "waiting…";
    $("shotPanel").hidden = true;
    return;
  }
  $("curState").textContent = job.state;
  $("curState").className = "state " + job.state;
  if (job.progress) {
    $("curProgress").hidden = false;
    $("curProgress").textContent = job.progress;
  } else {
    $("curProgress").hidden = true;
  }
  $("curMessage").textContent = job.message || "…";
  $("curUrlRow").hidden = false;
  $("curUrl").textContent = job.url;
  const active = job.state === "queued" || job.state === "running" || job.state === "starting";
  $("curActions").hidden = !active;

  const events = detail.events || [];
  if (!events.length) {
    log.textContent = "no events yet";
  } else {
    log.innerHTML = events.map((e) =>
      `<div><span class="t">${fmtTime(e.at)}</span> <span class="l-${esc(e.level)}">${esc(e.message)}</span></div>`
    ).join("");
    log.scrollTop = log.scrollHeight;
  }

  if (job.screenshot) {
    $("shotPanel").hidden = false;
    const src = `/api/jobs/${job.job_id}/screenshot?t=${Math.round((job.finished_at || 0))}`;
    if ($("shot").getAttribute("src") !== src) $("shot").setAttribute("src", src);
  } else {
    $("shotPanel").hidden = true;
  }
}

function renderJobs(jobs) {
  state.jobs = jobs;
  const body = $("jobsBody");
  if (!jobs.length) {
    body.innerHTML = `<tr><td colspan="5" class="hint">No jobs yet.</td></tr>`;
    return;
  }
  body.innerHTML = jobs.map((job) => `
    <tr data-id="${esc(job.job_id)}" class="${job.job_id === state.selected ? "selected" : ""}">
      <td class="mono">${fmtTime(job.created_at)}</td>
      <td><span class="state ${esc(job.state)}">${esc(job.state)}</span></td>
      <td class="mono">${esc(job.label || job.url.replace(/^https?:\/\//, ""))}</td>
      <td class="hint">${esc(job.progress || "—")}</td>
      <td class="hint">${esc(job.message || "")}</td>
    </tr>`).join("");
  body.querySelectorAll("tr[data-id]").forEach((row) => {
    row.addEventListener("click", () => select(row.getAttribute("data-id")));
  });
}

/* -------------------------------------------------------------------- poll */
async function refresh() {
  try {
    const [status, jobs] = await Promise.all([api("/api/status"), api("/api/jobs?limit=40")]);
    renderStatus(status);
    renderJobs(jobs.jobs || []);
    const target = state.selected || status.current_job || (jobs.jobs[0] && jobs.jobs[0].job_id);
    if (target) {
      state.selected = target;
      const detail = await api(`/api/jobs/${target}`);
      renderNow(detail);
    } else {
      renderNow(null);
    }
  } catch (err) {
    renderStatus(null);
  }
}

function select(jobId) {
  state.selected = jobId;
  refresh();
}

function startPolling() {
  if (state.timer) clearInterval(state.timer);
  state.timer = setInterval(refresh, 2500);
}

/* ----------------------------------------------------------------- actions */
$("newJob").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("formError").hidden = true;
  const url = $("url").value.trim();
  if (!url) return;
  const button = $("submit");
  button.disabled = true;
  button.textContent = "Queuing…";
  try {
    const res = await api("/api/jobs", {
      method: "POST",
      body: JSON.stringify({ url, label: $("label").value.trim() }),
    });
    state.selected = res.job.job_id;
    $("url").value = "";
    $("label").value = "";
    button.textContent = "Queued";
    setTimeout(() => { button.textContent = "Solve it"; }, 1200);
    refresh();
  } catch (err) {
    $("formError").hidden = false;
    $("formError").textContent = err.message;
    button.textContent = "Solve it";
  } finally {
    button.disabled = false;
  }
});

$("cancelBtn").addEventListener("click", async () => {
  if (!state.selected) return;
  try {
    await api(`/api/jobs/${state.selected}/cancel`, { method: "POST" });
  } catch (err) {
    $("formError").hidden = false;
    $("formError").textContent = err.message;
  }
  refresh();
});

$("signin").addEventListener("click", async (ev) => {
  ev.preventDefault();
  startLiveView();
  liveStatus("Opening the Edpuzzle login in the container…");
  try {
    const res = await api("/api/browser/open", {
      method: "POST",
      body: JSON.stringify({ url: "https://edpuzzle.com/login" }),
    });
    liveStatus(res.ok
      ? "Edpuzzle login is open — sign in with Google in the live view. The session is kept."
      : "Could not open the login page.", res.ok ? "ok" : "err");
  } catch (err) {
    liveStatus(`Could not open the login page: ${err.message}`, "err");
  }
});

/* --------------------------------------------------------------- live view */
function liveStatus(text, kind) {
  const el = $("liveStatus");
  if (!el) return;
  el.textContent = text;
  el.className = "hint" + (kind ? " " + kind : "");
}

function startLiveView() {
  const wrap = $("liveWrap");
  if (state.live && wrap.querySelector("iframe")) return;
  state.live = true;
  const frame = document.createElement("iframe");
  frame.setAttribute("title", "Live Firefox");
  frame.setAttribute("allow", "clipboard-read; clipboard-write");
  // path must be absolute: the viewer is served from /vnc/ and would otherwise
  // resolve it relative to that directory.
  frame.src = "/vnc/vnc.html?autoconnect=true&resize=scale&reconnect=true" +
    "&reconnect_delay=1500&path=%2Fvnc%2Fwebsockify&quality=6&compression=1&show_dot=1";
  wrap.innerHTML = "";
  wrap.appendChild(frame);
  liveStatus("Connecting to the container's screen…");
  frame.addEventListener("load", () => liveStatus("Live view connected. Click inside it to control Firefox."));
}

function stopLiveView() {
  state.live = false;
  const wrap = $("liveWrap");
  wrap.innerHTML = `<div class="live-empty" id="liveEmpty">
      <div><p style="margin:0 0 10px">Live view stopped.</p>
      <button id="showLive" class="small">Start live view</button></div></div>`;
  $("showLive").addEventListener("click", startLiveView);
  liveStatus("Live view is off. Start it to watch or drive the container's Firefox.");
}

document.addEventListener("click", (ev) => {
  if (ev.target && ev.target.id === "showLive") startLiveView();
});
$("hideLive").addEventListener("click", stopLiveView);
$("selftest").addEventListener("click", async () => {
  liveStatus("Starting a rehearsal run against the built-in page…");
  try {
    const res = await api("/api/selftest", { method: "POST" });
    liveStatus(`Rehearsal job ${res.job.id.slice(0, 8)} queued — it answers two questions and presses Finish.`, "ok");
    refresh();
  } catch (err) {
    liveStatus(`Self-test could not start: ${err.message}`, "err");
  }
});

$("snapshot").addEventListener("click", async () => {
  liveStatus("Saving a snapshot of the page…");
  try {
    const res = await api("/api/debug/snapshot", { method: "POST" });
    liveStatus(`Saved ${res.html_file} (${res.html_bytes} bytes) and ${res.png_file} on the server.`, "ok");
  } catch (err) {
    liveStatus(`Snapshot failed: ${err.message}`, "err");
  }
});

$("reloadLive").addEventListener("click", () => {
  state.live = false;
  startLiveView();
});

startPolling();
refresh();
