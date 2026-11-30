/*
 * shared.js — pure helpers shared by the content scripts (and testable in Node).
 * No browser.* usage, no DOM mutation. Everything hangs off globalThis.EPAI.
 */
(function (root) {
  "use strict";
  const EPAI = (root.EPAI = root.EPAI || {});

  const ENTITIES = {
    amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " ",
    mdash: "—", ndash: "–", hellip: "…", rsquo: "’", lsquo: "‘",
    ldquo: "“", rdquo: "”", eacute: "é"
  };

  function decodeEntities(s) {
    return String(s).replace(/&(#x?[0-9a-f]+|[a-z]+);/gi, function (m, body) {
      if (body[0] === "#") {
        const code = body[1] === "x" || body[1] === "X"
          ? parseInt(body.slice(2), 16)
          : parseInt(body.slice(1), 10);
        if (isFinite(code) && code > 0 && code < 0x10ffff) {
          try { return String.fromCodePoint(code); } catch (e) { return m; }
        }
        return m;
      }
      const v = ENTITIES[body.toLowerCase()];
      return v === undefined ? m : v;
    });
  }

  function norm(s) {
    return String(s == null ? "" : s)
      .replace(/\u00a0/g, " ")
      .replace(/[\u200b-\u200d\ufeff]/g, "")
      .replace(/\s+/g, " ")
      .trim();
  }

  function stripHtml(html) {
    if (html == null) return "";
    const s = String(html);
    if (!/[<&]/.test(s)) return norm(s);
    const text = decodeEntities(s.replace(/<(script|style)[\s\S]*?<\/\1>/gi, " ").replace(/<[^>]*>/g, " "));
    return norm(text.replace(/\s+([.,!?;:])/g, "$1"));
  }

  function key(s) {
    return norm(s).toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
  }

  function tokens(s) {
    return key(s).split(" ").filter(Boolean);
  }

  function similarity(a, b) {
    const A = new Set(tokens(a));
    const B = new Set(tokens(b));
    if (!A.size || !B.size) return 0;
    let inter = 0;
    for (const t of A) if (B.has(t)) inter += 1;
    return inter / (A.size + B.size - inter);
  }

  function clamp(n, lo, hi) {
    return Math.min(hi, Math.max(lo, n));
  }

  function truncate(s, max) {
    const t = String(s == null ? "" : s);
    if (t.length <= max) return t;
    return t.slice(0, max - 1).trimEnd() + "…";
  }

  function formatTime(sec) {
    const n = Number(sec);
    if (!isFinite(n) || n < 0) return "0:00";
    const m = Math.floor(n / 60);
    const s = Math.floor(n % 60);
    return m + ":" + String(s).padStart(2, "0");
  }

  /** Remove "A", "B.", "Option C" prefixes some players put inside the choice text. */
  function cleanChoice(text) {
    let t = norm(text);
    t = t.replace(/^(?:option\s+)?([A-H])[).:\-]\s+/i, "");
    return norm(t);
  }

  /** Map a free-text answer onto one of the options. Returns index or -1. */
  function matchOption(answer, options) {
    if (!answer || !Array.isArray(options) || !options.length) return -1;
    let a = norm(answer);
    if (!a) return -1;

    const letter = a.match(/^(?:option\s+)?([a-h])(?:\s*[).:\-]|\s*$)/i);
    if (letter) {
      const idx = letter[1].toLowerCase().charCodeAt(0) - 97;
      if (idx >= 0 && idx < options.length) return idx;
    }

    const ka = key(a);
    if (!ka) return -1;
    for (let i = 0; i < options.length; i += 1) {
      if (key(options[i]) === ka) return i;
    }

    // answer contains the option, or the option contains the answer
    let contained = [];
    for (let i = 0; i < options.length; i += 1) {
      const ko = key(options[i]);
      if (!ko) continue;
      if (ka.length >= 4 && (ka.includes(ko) || ko.includes(ka))) contained.push(i);
    }
    if (contained.length === 1) return contained[0];

    let best = -1;
    let bestScore = 0;
    for (let i = 0; i < options.length; i += 1) {
      const score = similarity(a, options[i]);
      if (score > bestScore) {
        bestScore = score;
        best = i;
      }
    }
    return bestScore >= 0.6 ? best : -1;
  }

  /** Tolerant JSON extraction for model output. */
  function parseJsonLoose(text) {
    if (text == null) return null;
    let s = String(text).trim();
    if (!s) return null;
    s = s.replace(/^```(?:json|JSON)?\s*/m, "").replace(/\s*```$/m, "").trim();
    const tryParse = (candidate) => {
      try { return JSON.parse(candidate); } catch (e) { return undefined; }
    };
    let out = tryParse(s);
    if (out !== undefined) return Array.isArray(out) ? (out[0] || null) : out;

    const first = s.indexOf("{");
    const last = s.lastIndexOf("}");
    if (first >= 0 && last > first) {
      out = tryParse(s.slice(first, last + 1));
      if (out !== undefined) return out;
      out = tryParse(s.slice(first, last + 1).replace(/,\s*([}\]])/g, "$1"));
      if (out !== undefined) return out;
    }
    const arrFirst = s.indexOf("[");
    const arrLast = s.lastIndexOf("]");
    if (arrFirst >= 0 && arrLast > arrFirst) {
      out = tryParse(s.slice(arrFirst, arrLast + 1));
      if (out !== undefined) return Array.isArray(out) ? out[0] || null : out;
    }
    return null;
  }

  function asInt(v) {
    if (typeof v === "number" && isFinite(v)) return Math.trunc(v);
    if (typeof v === "string" && /^\s*-?\d+\s*$/.test(v)) return parseInt(v, 10);
    return null;
  }

  /**
   * Turn whatever the model returned into a stable answer object.
   * {indices:[], text, explanation, confidence}
   */
  function coerceAnswer(parsed, options) {
    const out = { indices: [], text: "", explanation: "", confidence: null, parsed: parsed };
    if (!parsed || typeof parsed !== "object") return out;
    options = Array.isArray(options) ? options : [];
    const idx = [];

    const push = (v) => {
      const n = asInt(v);
      if (n !== null && n >= 0 && n < options.length) idx.push(n);
    };

    push(parsed.answer_index);
    if (Array.isArray(parsed.answer_indices)) parsed.answer_indices.forEach(push);
    if (Array.isArray(parsed.answer_indexes)) parsed.answer_indexes.forEach(push);
    if (Array.isArray(parsed.correct_indices)) parsed.correct_indices.forEach(push);
    if (Array.isArray(parsed.answers)) parsed.answers.forEach(push);

    const textCandidates = [];
    if (typeof parsed.answer_text === "string") textCandidates.push(parsed.answer_text);
    if (typeof parsed.answer === "string") textCandidates.push(parsed.answer);
    if (typeof parsed.choice === "string") textCandidates.push(parsed.choice);
    if (Array.isArray(parsed.answer)) {
      parsed.answer.forEach(function (v) { if (typeof v === "string") textCandidates.push(v); });
    }

    for (const cand of textCandidates) {
      const t = norm(cand);
      if (!t) continue;
      const m = matchOption(t, options);
      if (m >= 0) idx.push(m);
      else if (!out.text) out.text = t;
    }
    if (parsed.answer_text && options.length && !out.text) out.text = norm(parsed.answer_text);

    out.indices = Array.from(new Set(idx)).sort(function (a, b) { return a - b; });
    if (!out.indices.length && options.length === 1) out.indices = [0];

    out.explanation = norm(parsed.explanation || parsed.reasoning || parsed.reason || "");
    const c = Number(parsed.confidence);
    if (isFinite(c)) out.confidence = clamp(c > 1 ? c / 100 : c, 0, 1);
    return out;
  }

  function answerLabel(answer, options) {
    if (!answer) return "";
    const parts = [];
    if (Array.isArray(answer.indices) && answer.indices.length && Array.isArray(options)) {
      answer.indices.forEach(function (i) {
        if (options[i] != null) parts.push(cleanChoice(options[i]));
      });
    }
    if (answer.text && !parts.length) parts.push(answer.text);
    if (answer.text && parts.length && answer.text.length < 200 && !parts.some(function (p) { return key(p) === key(answer.text); })) {
      parts.push(answer.text);
    }
    return parts.join(" / ");
  }

  /* ---------------------------------------------------------------- captions */

  function parseVtt(text) {
    const cues = [];
    const blocks = String(text || "").replace(/\r/g, "").split(/\n{2,}/);
    for (const block of blocks) {
      const lines = block.split("\n").filter(Boolean);
      const timeLine = lines.find(function (l) { return /-->/.test(l); });
      if (!timeLine) continue;
      const m = timeLine.match(/(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})\s*-->\s*(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})/);
      if (!m) continue;
      const start = (Number(m[1] || 0) * 3600) + (Number(m[2]) * 60) + Number(m[3]) + Number(m[4]) / 1000;
      const end = (Number(m[5] || 0) * 3600) + (Number(m[6]) * 60) + Number(m[7]) + Number(m[8]) / 1000;
      const body = lines.slice(lines.indexOf(timeLine) + 1).join(" ").replace(/<[^>]*>/g, " ");
      const txt = norm(decodeEntities(body));
      if (txt) cues.push({ start: start, end: end, text: txt });
    }
    return cues;
  }

  /** Best-effort walk of unknown caption JSON into {start,end,text} cues. */
  function collectCues(obj) {
    const out = [];
    const seen = new Set();
    let budget = 6000;
    (function walk(node, depth) {
      if (!node || typeof node !== "object" || depth > 8 || budget <= 0) return;
      budget -= 1;
      if (Array.isArray(node)) {
        node.forEach(function (v) { walk(v, depth + 1); });
        return;
      }
      const startRaw = node.start != null ? node.start : (node.from != null ? node.from : node.offset);
      const textRaw = node.text != null ? node.text : (node.content != null ? node.content : node.body);
      if (typeof startRaw === "number" || (typeof startRaw === "string" && /^\d+(\.\d+)?$/.test(startRaw))) {
        if (typeof textRaw === "string" && norm(textRaw)) {
          let start = Number(startRaw);
          if (!isFinite(start)) return;
          if (start > 100000) start = start / 1000;
          let end = Number(node.end != null ? node.end : (node.to != null ? node.to : start + 4));
          if (!isFinite(end) || end < start) end = start + 4;
          if (end > 100000) end = end / 1000;
          const txt = norm(textRaw);
          const idk = start.toFixed(2) + "|" + txt;
          if (!seen.has(idk)) {
            seen.add(idk);
            out.push({ start: start, end: end, text: txt });
          }
          return;
        }
      }
      for (const k of Object.keys(node)) {
        if (k === "choices" || k === "questions") continue;
        walk(node[k], depth + 1);
      }
    })(obj, 0);
    out.sort(function (a, b) { return a.start - b.start; });
    return out;
  }

  function transcriptWindow(cues, time, beforeSec, afterSec) {
    if (!Array.isArray(cues) || !cues.length) return "";
    const before = beforeSec == null ? 90 : beforeSec;
    const after = afterSec == null ? 5 : afterSec;
    const t = Number(time) || 0;
    const lines = cues
      .filter(function (c) { return c.end >= t - before && c.start <= t + after; })
      .map(function (c) { return "[" + formatTime(c.start) + "] " + c.text; });
    // keep the most recent part if it is long
    let text = lines.join("\n");
    if (text.length > 4000) text = text.slice(text.length - 4000);
    return text;
  }

  /* --------------------------------------------------------------- quiz data */

  function bodyText(body) {
    if (body == null) return "";
    if (typeof body === "string") return stripHtml(body);
    if (Array.isArray(body)) {
      return norm(body.map(function (part) {
        if (part == null) return "";
        if (typeof part === "string") return stripHtml(part);
        if (typeof part.text === "string" && norm(part.text)) return part.text;
        if (typeof part.html === "string") return stripHtml(part.html);
        if (typeof part.value === "string") return stripHtml(part.value);
        return "";
      }).join(" "));
    }
    if (typeof body === "object") {
      if (typeof body.text === "string") return norm(body.text);
      if (typeof body.html === "string") return stripHtml(body.html);
      if (typeof body.value === "string") return stripHtml(body.value);
    }
    return "";
  }

  function normalizeQuestion(q) {
    if (!q || typeof q !== "object") return null;
    const choices = Array.isArray(q.choices) ? q.choices : (Array.isArray(q.options) ? q.options : []);
    const options = choices.map(function (c) {
      return {
        id: c && (c._id || c.id),
        text: bodyText(c && c.body) || bodyText(c && c.text) || bodyText(c),
        isCorrect: c && c.isCorrect === true
      };
    }).filter(function (o) { return o.text; });

    let type = q.type || (options.length ? "multiple-choice" : "open-ended");
    if (type === "note") return null;

    const text = bodyText(q.body) || bodyText(q.text) || bodyText(q.question) || bodyText(q.title);
    if (!text) return null;

    return {
      id: q._id || q.id || null,
      type: type,
      time: isFinite(Number(q.time)) ? Number(q.time) : null,
      text: text,
      options: options,
      raw: q
    };
  }

  function findMedia(json) {
    if (!json || typeof json !== "object") return null;
    if (Array.isArray(json.questions)) return json;
    if (json.media && Array.isArray(json.media.questions)) return json.media;
    if (Array.isArray(json.medias)) {
      const withQuestions = json.medias.find(function (m) { return m && Array.isArray(m.questions); });
      if (withQuestions) return withQuestions;
    }
    if (json.data && json.data.media && Array.isArray(json.data.media.questions)) return json.data.media;
    if (Array.isArray(json.attachments)) {
      const a = json.attachments.find(function (x) { return x && Array.isArray(x.questions); });
      if (a) return a;
    }
    return null;
  }

  /** Normalize anything the page hook returns into {title, source, questions[]}. */
  function normalizeQuiz(payload) {
    const empty = { title: "", source: "", questions: [] };
    if (!payload) return empty;
    const media = findMedia(payload.media) || findMedia(payload.assignment) || findMedia(payload);
    let rawQuestions = null;
    let title = "";
    let source = "";
    if (media) {
      rawQuestions = media.questions;
      title = norm(media.title || (media.media && media.media.title) || "");
      source = norm(media.source || "");
    }
    if (!rawQuestions && Array.isArray(payload.questions)) rawQuestions = payload.questions;
    if (!rawQuestions && payload.media && Array.isArray(payload.media.questions)) rawQuestions = payload.media.questions;
    if (!rawQuestions) return Object.assign({}, empty, { title: title, source: source });

    const questions = rawQuestions.map(normalizeQuestion).filter(Boolean);
    questions.sort(function (a, b) {
      const ta = a.time == null ? 1e9 : a.time;
      const tb = b.time == null ? 1e9 : b.time;
      return ta - tb;
    });
    return { title: title, source: source, questions: questions };
  }

  function questionAt(questions, time, tolerance) {
    if (!Array.isArray(questions) || !questions.length) return null;
    const tol = tolerance == null ? 5 : tolerance;
    let best = null;
    let bestDelta = Infinity;
    for (const q of questions) {
      if (q.time == null) continue;
      const d = Math.abs(q.time - time);
      if (d <= tol && d < bestDelta) {
        best = q;
        bestDelta = d;
      }
    }
    return best;
  }

  /* ------------------------------------------------------------------ prompt */

  const SYSTEM_PROMPT = [
    "You are a precise quiz-solving assistant inside a browser extension.",
    "You receive one question from an educational video, its answer options (if any),",
    "and a few screenshots captured from the video just before the question appeared.",
    "Choose the answer best supported by the screenshots and transcript.",
    "If the visual evidence is thin, use the question text and general knowledge, but do not",
    "pretend the video showed something it did not.",
    "Reply with JSON only. No markdown fences, no commentary outside the JSON object."
  ].join(" ");

  function buildPrompt(o) {
    const opts = Array.isArray(o.options) ? o.options : [];
    const lines = [];
    if (o.title) lines.push("VIDEO TITLE: " + o.title);
    if (o.time != null) lines.push("QUESTION TIMESTAMP: " + formatTime(o.time));
    lines.push("");
    lines.push("QUESTION:");
    lines.push(o.question || "(missing)");
    if (opts.length) {
      lines.push("");
      lines.push("OPTIONS:");
      opts.forEach(function (t, i) { lines.push(i + ") " + cleanChoice(t)); });
    } else {
      lines.push("");
      lines.push("This is a free-response question. Write a concise answer (1-3 sentences) a student could type.");
    }
    if (o.transcript) {
      lines.push("");
      lines.push("TRANSCRIPT EXCERPT (may be partial):");
      lines.push(truncate(o.transcript, 3500));
    }
    lines.push("");
    lines.push(o.imageCount
      ? "ATTACHED: " + o.imageCount + " video frame(s), oldest first."
      : "ATTACHED: no video frames (canvas capture unavailable).");
    lines.push("");
    lines.push("Reply with JSON only:");
    lines.push(opts.length
      ? '{"answer_indices":[0],"answer_text":"exact text of the chosen option","explanation":"1-2 sentences","confidence":0.0}'
      : '{"answer_indices":[],"answer_text":"your answer","explanation":"1-2 sentences","confidence":0.0}');
    lines.push("answer_indices are zero-based indexes into OPTIONS. Use one index unless the question clearly allows several. confidence is between 0 and 1.");
    return { system: SYSTEM_PROMPT, user: lines.join("\n") };
  }

  /* --------------------------------------------------------------- auto mode */

  /*
   * Button labels are the only stable thing about Edpuzzle's hashed markup.
   * Classification is deliberately narrow and anchored: a label must be the
   * whole text of the button, so "Submit answers for review" in a nav bar or
   * "Next video" in a sidebar never matches.
   */
  const ACTION_SUBMIT_RE = /^(submit|submit answer|submit answers|check|check answer|save|save answer)$/i;
  const ACTION_ADVANCE_RE = /^(continue|next|next question|next activity|keep watching|resume|got it)$/i;
  const ACTION_RETRY_RE = /^(try again|retry)$/i;
  const ACTION_FINISH_RE = /^(finish|finish assignment|finish activity|submit assignment|submit answers|turn in|turn in assignment|hand in|see results|view results)$/i;

  function labelKey(text) {
    return norm(text).toLowerCase().replace(/[\u2026.!?:]+$/g, "").replace(/\s+/g, " ").trim();
  }

  /** "submit" | "advance" | "retry" | "" for a button label. */
  function classifyAction(text) {
    const t = labelKey(text);
    if (!t || t.length > 40) return "";
    if (ACTION_RETRY_RE.test(t)) return "retry";
    if (ACTION_SUBMIT_RE.test(t)) return "submit";
    if (ACTION_ADVANCE_RE.test(t)) return "advance";
    return "";
  }

  /** "finish" | "" for the assignment-complete screen. */
  function classifyFinish(text) {
    const t = labelKey(text);
    if (!t || t.length > 40) return "";
    return ACTION_FINISH_RE.test(t) ? "finish" : "";
  }

  /** "correct" | "incorrect" | "" for a short feedback line. */
  function classifyFeedback(text) {
    const t = labelKey(text);
    if (!t || t.length > 90) return "";
    if (/^(correct|correct answer|nice work|great job|you got it|that s right|thats right|exactly|well done)\b/.test(t)) return "correct";
    if (/\b(incorrect|not quite|not right|not correct|try again|that s not|thats not)\b/.test(t)) return "incorrect";
    return "";
  }

  /**
   * Pick the next option to try after Edpuzzle rejected an answer.
   * `declined` holds indices already submitted, so a retry never repeats one.
   */
  function nextChoice(options, declined, answer) {
    const banned = new Set(Array.isArray(declined) ? declined : []);
    const fromAnswer = answer && Array.isArray(answer.indices) ? answer.indices : [];
    for (const i of fromAnswer) {
      if (!banned.has(i)) return i;
    }
    for (let i = 0; i < options.length; i += 1) {
      if (!banned.has(i)) return i;
    }
    return -1;
  }

  /* ------------------------------------------------------------------- misc */

  function uid(prefix) {
    return (prefix || "id") + "-" + Math.random().toString(36).slice(2, 10);
  }

  function sameQuestion(a, b) {
    return key(a) === key(b);
  }

  EPAI.norm = norm;
  EPAI.key = key;
  EPAI.tokens = tokens;
  EPAI.similarity = similarity;
  EPAI.clamp = clamp;
  EPAI.truncate = truncate;
  EPAI.formatTime = formatTime;
  EPAI.stripHtml = stripHtml;
  EPAI.decodeEntities = decodeEntities;
  EPAI.cleanChoice = cleanChoice;
  EPAI.matchOption = matchOption;
  EPAI.parseJsonLoose = parseJsonLoose;
  EPAI.coerceAnswer = coerceAnswer;
  EPAI.answerLabel = answerLabel;
  EPAI.parseVtt = parseVtt;
  EPAI.collectCues = collectCues;
  EPAI.transcriptWindow = transcriptWindow;
  EPAI.bodyText = bodyText;
  EPAI.normalizeQuestion = normalizeQuestion;
  EPAI.normalizeQuiz = normalizeQuiz;
  EPAI.questionAt = questionAt;
  EPAI.buildPrompt = buildPrompt;
  EPAI.SYSTEM_PROMPT = SYSTEM_PROMPT;
  EPAI.classifyAction = classifyAction;
  EPAI.classifyFinish = classifyFinish;
  EPAI.classifyFeedback = classifyFeedback;
  EPAI.nextChoice = nextChoice;
  EPAI.uid = uid;
  EPAI.sameQuestion = sameQuestion;
})(typeof globalThis !== "undefined" ? globalThis : window);
