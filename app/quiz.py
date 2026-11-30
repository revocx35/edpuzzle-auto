"""Read the canonical question list from Edpuzzle's own same-origin API.

The fetch runs in the page (Marionette `execute_async_script`), so it uses the
signed-in session cookie exactly like the page's own requests. Nothing secret
leaves the page: we only pull question ids, times, text and choices.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

log = logging.getLogger("ea.quiz")

FETCH_JS = r"""
var done = arguments[arguments.length - 1];

function pageData() {
  try { return (window.wrappedJSObject && window.wrappedJSObject.__EDPUZZLE_DATA__) || {}; }
  catch (e) { return {}; }
}
function assignmentId() {
  var m = location.pathname.match(/\/assignments\/([a-z0-9]{4,})/i);
  return m ? m[1] : null;
}
function attachmentId() {
  try { return new URL(location.href).searchParams.get("attachmentId"); } catch (e) { return null; }
}
var csrf = null;
function headers() {
  var d = pageData();
  var h = { "accept": "application/json, text/plain, */*", "x-edpuzzle-referrer": location.href };
  if (d.version) h["x-edpuzzle-web-version"] = String(d.version);
  if (d.token) h["authorization"] = String(d.token);
  if (csrf) h["x-csrf-token"] = csrf;
  return h;
}
function getJson(url) {
  return fetch(url, { credentials: "include", headers: headers() }).then(function (r) {
    if (!r.ok) return r.text().then(function (t) {
      throw new Error("HTTP " + r.status + " " + url + " " + t.slice(0, 120));
    });
    return r.json();
  });
}
async function ensureCsrf() {
  try {
    var r = await fetch("/api/v3/csrf", { credentials: "include", headers: headers() });
    if (r.ok) { var d = await r.json(); csrf = d.CSRFToken || null; }
  } catch (e) { /* GETs work without it */ }
}
function contentId(obj, wanted) {
  if (!obj || typeof obj !== "object") return null;
  var lists = [obj.attachments, obj.assignment && obj.assignment.attachments];
  for (var i = 0; i < lists.length; i += 1) {
    var list = lists[i];
    if (!Array.isArray(list)) continue;
    var m = null;
    if (wanted) m = list.find(function (a) { return a && String(a.id) === String(wanted); });
    if (!m) m = list[0];
    if (m && m.contentId) return m.contentId;
  }
  if (Array.isArray(obj.medias) && obj.medias[0]) return obj.medias[0].contentId || obj.medias[0]._id || null;
  if (Array.isArray(obj.teacherAssignments) && obj.teacherAssignments[0]) return obj.teacherAssignments[0].contentId;
  if (obj.media) return obj.media.contentId || obj.media._id || null;
  return null;
}
function trim(q) {
  if (!q || typeof q !== "object") return null;
  return {
    id: q._id || q.id || null,
    type: q.type || (Array.isArray(q.choices) && q.choices.length ? "multiple-choice" : "open-ended"),
    time: Number(q.time),
    body: q.body || q.text || null,
    choices: Array.isArray(q.choices) ? q.choices.map(function (c) {
      return { id: (c && (c._id || c.id)) || null, body: (c && (c.body || c.text)) || null };
    }) : []
  };
}

(async function () {
  var id = assignmentId();
  if (!id) { done({ ok: false, error: "not an assignment page" }); return; }
  var wanted = attachmentId();
  await ensureCsrf();
  var assignment = null, firstError = null, mode = "legacy";
  try { assignment = await getJson("/api/v3/assignments/" + encodeURIComponent(id)); }
  catch (e) { firstError = e; }
  if (!assignment) {
    try {
      mode = "learning";
      var me = await getJson("/api/v3/users/me");
      var uid = me && (me._id || me.id);
      assignment = await getJson("/api/v3/learning/assignments/" + encodeURIComponent(id) + "/users/" + encodeURIComponent(uid));
    } catch (e) {
      done({ ok: false, error: String(firstError || e) });
      return;
    }
  }
  var cid = contentId(assignment, wanted);
  var media = null;
  if (cid) { try { media = await getJson("/api/v3/media/" + encodeURIComponent(cid)); } catch (e) { media = null; } }
  var questions = media && Array.isArray(media.questions) ? media.questions : null;
  if (!questions) {
    try {
      var qr = await getJson("/api/v3/assignments/" + encodeURIComponent(id) + "/questions");
      if (qr && Array.isArray(qr.questions)) questions = qr.questions;
    } catch (e) { /* ignore */ }
  }
  if (!questions) { done({ ok: false, error: "no questions in this assignment" }); return; }
  done({
    ok: true,
    mode: mode,
    title: String((media && media.title) || (assignment.media && assignment.media.title) || ""),
    source: String((media && media.source) || ""),
    questions: questions.map(trim).filter(Boolean)
  });
})().catch(function (e) { done({ ok: false, error: String((e && e.message) || e) }); });
"""


def _body_text(body: Any) -> str:
    if body is None:
        return ""
    if isinstance(body, str):
        return body
    if isinstance(body, list):
        parts = []
        for part in body:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict):
                for field in ("text", "html", "value"):
                    if isinstance(part.get(field), str) and part[field].strip():
                        parts.append(part[field])
                        break
        return " ".join(parts)
    if isinstance(body, dict):
        for field in ("text", "html", "value"):
            if isinstance(body.get(field), str):
                return body[field]
    return ""


def _strip_html(text: str) -> str:
    import re

    if not text:
        return ""
    if "<" not in text:
        return text.strip()
    text = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]*>", " ", text)
    text = text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    return " ".join(text.split()).strip()


def normalize(raw: dict) -> dict:
    """Turn the page payload into {title, source, questions[{id,time,type,text,options}]}."""
    out = {"title": "", "source": "", "questions": []}
    if not isinstance(raw, dict) or not raw.get("ok"):
        return out
    out["title"] = _strip_html(str(raw.get("title") or ""))
    out["source"] = str(raw.get("source") or "")
    for item in raw.get("questions") or []:
        if not isinstance(item, dict):
            continue
        text = _strip_html(_body_text(item.get("body")))
        if not text:
            continue
        qtype = str(item.get("type") or "")
        if qtype == "note":
            continue
        options = []
        for choice in item.get("choices") or []:
            label = _strip_html(_body_text(choice.get("body") if isinstance(choice, dict) else choice))
            if label:
                options.append(label)
        out["questions"].append({
            "id": item.get("id"),
            "type": qtype or ("multiple-choice" if options else "open-ended"),
            "time": item.get("time") if isinstance(item.get("time"), (int, float)) else None,
            "text": text,
            "options": options,
        })
    out["questions"].sort(key=lambda q: (q["time"] is None, q["time"] or 0))
    return out


def fetch(page: Any, timeout: int = 40) -> tuple[dict, Optional[str]]:
    """Fetch + normalize. Returns (quiz, error). Never raises."""
    try:
        raw = page.js_async(FETCH_JS, timeout=timeout)
    except Exception as exc:  # noqa: BLE001 - the caller degrades to DOM detection
        return {"title": "", "source": "", "questions": []}, str(exc)
    if not isinstance(raw, dict):
        return {"title": "", "source": "", "questions": []}, "no payload"
    if not raw.get("ok"):
        return {"title": "", "source": "", "questions": []}, str(raw.get("error") or "unknown")
    return normalize(raw), None
