/* Rubikon — General tab. Homework list, review findings, finished-file upload. */
const $ = (id) => document.getElementById(id);

const state = { timer: null, busy: false };

function esc(text) {
  return String(text == null ? "" : text)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function fmtWhen(ts) {
  if (!ts) return "—";
  return new Date(ts * 1000).toLocaleString([], { dateStyle: "short", timeStyle: "short" });
}

async function api(path, options) {
  const res = await fetch(path, options);
  let body = null;
  try { body = await res.json(); } catch (err) { body = null; }
  if (!res.ok) throw new Error((body && (body.detail || body.error)) || res.statusText);
  return body;
}

/* ---------------------------------------------------------------- classroom */
async function loadClassroom() {
  $("classroomState").textContent = "Reading Classroom through telerouter…";
  $("classroom").innerHTML = "";
  try {
    const done = $("includeDone").checked ? "&include_done=true" : "";
    const data = await api(`/api/general/classroom?days=14&past_days=7${done}`);
    if (!data.ok) {
      $("classroomState").textContent = data.configured
        ? `Could not read Classroom: ${data.error}`
        : "telerouter is not configured — add it in Settings.";
      return;
    }
    $("classroomState").textContent = data.account
      ? `Account ${data.account}. ${data.note || ""}`
      : (data.note || "Classroom answered.");
    if (!data.pages.length) {
      $("classroom").innerHTML = `<p class="hint">Nothing due in this window.</p>`;
      return;
    }
    $("classroom").innerHTML = data.pages.map((page, i) => `
      <details class="classroom-page"${i === 0 ? " open" : ""}>
        <summary>${esc(page.title || page.view || "Classroom")} — <span class="mono">${esc(page.url || "")}</span></summary>
        <pre>${esc(page.text || "")}</pre>
      </details>`).join("");
  } catch (err) {
    $("classroomState").textContent = `Could not read Classroom: ${err.message}`;
  }
}

/* ----------------------------------------------------------------- homework */
function reviewBlock(hw) {
  const review = hw.review || {};
  if (!hw.review) return "";
  const problems = review.problems || [];
  const passed = hw.verdict === "pass";
  const items = problems.map((p) => {
    const where = p.where ? `<strong>${esc(p.where)}</strong> — ` : "";
    const fix = p.fix ? ` <em>Fix: ${esc(p.fix)}</em>` : "";
    return `<li>${where}${esc(p.issue)}${fix}</li>`;
  }).join("");
  const notes = review.notes ? `<div>${esc(review.notes)}</div>` : "";
  return `<div class="hw-review${passed ? " pass" : ""}">
    <div>${passed ? "Review passed." : "Review asks for changes."}
      ${hw.review_score != null ? `<span class="score">score ${esc(hw.review_score)}</span>` : ""}</div>
    ${notes}${items ? `<ul>${items}</ul>` : ""}
  </div>`;
}

function actions(hw) {
  const parts = [];
  if (hw.state === "ready" || hw.state === "uploaded") {
    parts.push(`<input type="file" data-upload="${esc(hw.homework_id)}"
      accept=".pdf,.png,.jpg,.jpeg,.webp,.txt,.md,.docx,.odt,.pptx,.xlsx">`);
    if (hw.state === "uploaded") {
      parts.push(`<button class="primary small" data-finish="${esc(hw.homework_id)}">Mark finished</button>`);
      parts.push(`<a class="small" href="${esc(hw.finished_url)}">Download uploaded file</a>`);
    }
  }
  if (hw.state === "revise" || hw.state === "submitted") {
    parts.push(`<button class="small" data-review="${esc(hw.homework_id)}">Review again</button>`);
  }
  if (hw.state !== "finished" && hw.state !== "cancelled") {
    parts.push(`<button class="small ghost" data-cancel="${esc(hw.homework_id)}">Cancel</button>`);
  }
  return `<div class="hw-actions">${parts.join("")}</div>`;
}

function card(hw) {
  const meta = [hw.course, hw.subject, hw.due_at ? `due ${hw.due_at}` : ""]
    .filter(Boolean).map(esc).join(" · ");
  return `<article class="hw" data-id="${esc(hw.homework_id)}">
    <div class="hw-head">
      <span class="state ${esc(hw.state)}">${esc(hw.state)}</span>
      <h3>${esc(hw.title)}</h3>
      ${hw.revision ? `<span class="score">revision ${esc(hw.revision)}/${esc(hw.max_revisions)}</span>` : ""}
    </div>
    <div class="hw-meta">${meta || "no course set"} · submitted ${fmtWhen(hw.created_at)}</div>
    <div class="hw-body">
      ${reviewBlock(hw)}
      <details><summary class="hw-meta">Submission</summary>
        <div class="hw-preview">${esc(hw.submission)}</div></details>
      ${actions(hw)}
      <div class="hw-meta" data-note></div>
    </div>
  </article>`;
}

async function refresh() {
  try {
    const data = await api("/api/homework?limit=60");
    const rows = data.homework || [];
    $("hwCount").textContent = rows.length
      ? `${rows.length} entr${rows.length === 1 ? "y" : "ies"} — ready ones wait for your upload`
      : "";
    $("hwList").innerHTML = rows.length
      ? rows.map(card).join("")
      : `<p class="hint">Nothing submitted yet. An agent hands work in over MCP.</p>`;
    bind();
  } catch (err) {
    $("hwList").innerHTML = `<p class="notice err">Could not load homework: ${esc(err.message)}</p>`;
  }
}

function note(id, message, kind) {
  const el = document.querySelector(`.hw[data-id="${id}"] [data-note]`);
  if (!el) return;
  el.textContent = message;
  el.className = "hw-meta " + (kind || "");
}

function bind() {
  document.querySelectorAll("[data-review]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.getAttribute("data-review");
      btn.disabled = true;
      note(id, "Reviewing…");
      try {
        await api(`/api/homework/${id}/review`, { method: "POST" });
        await refresh();
      } catch (err) {
        note(id, err.message);
        btn.disabled = false;
      }
    });
  });

  document.querySelectorAll("[data-cancel]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.getAttribute("data-cancel");
      try {
        await api(`/api/homework/${id}/cancel`, { method: "POST" });
        await refresh();
      } catch (err) {
        note(id, err.message);
      }
    });
  });

  document.querySelectorAll("[data-finish]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.getAttribute("data-finish");
      try {
        await api(`/api/homework/${id}/finish`, { method: "POST" });
        await refresh();
      } catch (err) {
        note(id, err.message);
      }
    });
  });

  document.querySelectorAll("[data-upload]").forEach((input) => {
    input.addEventListener("change", async () => {
      const id = input.getAttribute("data-upload");
      if (!input.files || !input.files.length) return;
      const body = new FormData();
      body.append("file", input.files[0]);
      note(id, "Uploading…");
      try {
        await api(`/api/homework/${id}/upload`, { method: "POST", body });
        await refresh();
        note(id, "Uploaded — press Mark finished when it is really done.");
      } catch (err) {
        note(id, err.message);
      }
    });
  });
}

$("loadClassroom").addEventListener("click", loadClassroom);
$("includeDone").addEventListener("change", loadClassroom);

state.timer = setInterval(refresh, 5000);
refresh();
