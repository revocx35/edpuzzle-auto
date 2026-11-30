/*
 * scrape.js — finds the quiz overlay Edpuzzle renders on top of the player.
 *
 * Edpuzzle ships hashed CSS-module class names that change every deploy, so this
 * module deliberately avoids hard-coded selectors. It scores visible containers
 * by structure (a prompt + 2..8 clickable choices) and by generic signals such as
 * role="dialog" and class names containing "question"/"quiz".
 */
(function (root) {
  "use strict";
  const EPAI = root.EPAI;

  const ROOT_SELECTOR = [
    '[role="dialog"]',
    "dialog",
    '[class*="question" i]',
    '[class*="quiz" i]',
    '[class*="modal" i]',
    '[class*="overlay" i]',
    '[class*="popup" i]',
    '[data-testid*="question" i]'
  ].join(",");

  const OPTION_SELECTOR = [
    "button",
    '[role="button"]',
    '[role="radio"]',
    '[role="checkbox"]',
    '[role="option"]',
    "label",
    "li",
    '[class*="choice" i]',
    '[class*="option" i]',
    '[class*="answer" i]'
  ].join(",");

  const ACTION_RE = /^(submit|continue|check|next|skip|replay|rewatch|done|finish|try again|see results?|close|back)$/i;
  const ACTION_PREFIX_RE = /^(submit|continue|check answer|next question|rewatch)\b/i;
  const NEGATIVE_RE = /(settings|search|comment|transcript|caption|header|nav|toolbar|sidebar|notification|chat)/i;
  const POSITIVE_RE = /(question|quiz|prompt|assessment)/i;
  const TYPE_LABEL_RE = /^(multiple[\s-]?choice|open[\s-]?ended|true[\s-]?false)\s+question$/i;

  let highlightBadges = [];
  let highlightEls = [];

  function topDoc() {
    return document;
  }

  function isVisible(el) {
    if (!el || !el.isConnected || el.nodeType !== 1) return false;
    const cs = getComputedStyle(el);
    if (!cs) return false;
    if (cs.display === "none" || cs.visibility === "hidden" || cs.visibility === "collapse") return false;
    const opacity = cs.opacity === "" || cs.opacity == null ? 1 : Number(cs.opacity);
    if (isFinite(opacity) && opacity < 0.05) return false;
    const r = el.getBoundingClientRect();
    if (!r || r.width < 30 || r.height < 14) return false;
    if (r.bottom < 0 || r.right < 0 || r.top > (window.innerHeight || 0) + 50) return false;
    return true;
  }

  function textOf(el) {
    if (!el) return "";
    const t = el.innerText != null ? el.innerText : el.textContent;
    return EPAI.norm(t);
  }

  function classSig(el) {
    const cls = typeof el.className === "string" ? el.className : "";
    return cls + " " + (el.id || "") + " " + (el.getAttribute("data-testid") || "");
  }

  function isAction(el) {
    const t = textOf(el);
    if (!t) return false;
    if (ACTION_RE.test(t)) return true;
    return ACTION_PREFIX_RE.test(t) && t.length < 30;
  }

  /**
   * Edpuzzle's current question card has no semantic classes, but it does carry
   * a visible type label ("MULTIPLE-CHOICE QUESTION"). Use that as an anchor and
   * climb to the card that contains the answer rows.
   */
  function labelRoots() {
    const out = [];
    const nodes = document.querySelectorAll("div,span,p,h1,h2,h3,h4,h5,section,article,strong");
    for (const el of nodes) {
      if (el.closest && el.closest("#epai-root")) continue;
      const t = textOf(el);
      if (!t || t.length > 40 || !TYPE_LABEL_RE.test(t)) continue;
      if (!isVisible(el)) continue;
      let node = el;
      for (let i = 0; i < 7 && node && node !== document.body; i += 1) {
        node = node.parentElement;
        if (!node) break;
        if (collectCandidates(node).length >= 2) {
          out.push(node);
          break;
        }
      }
    }
    return out;
  }

  function collectCandidates(container) {
    const nodes = Array.from(container.querySelectorAll(OPTION_SELECTOR));
    const raw = [];
    for (const el of nodes) {
      if (el.closest && el.closest("#epai-root")) continue;
      if (!isVisible(el)) continue;
      const text = EPAI.cleanChoice(textOf(el));
      if (!text || text.length > 400) continue;
      if (isAction(el)) continue;
      raw.push({ el: el, text: text });
    }

    // Drop wrappers that contain several candidate answers (e.g. ".options").
    const isContainer = (cand) => {
      let inner = 0;
      for (const other of raw) {
        if (other !== cand && cand.el.contains(other.el) && other.text.length <= 400) inner += 1;
      }
      return inner >= 2;
    };
    const compact = raw.filter(function (c) { return !isContainer(c); });

    // Keep outermost non-container candidates, dedupe by text.
    const kept = [];
    for (const c of compact) {
      if (kept.some(function (k) { return k.el === c.el || k.el.contains(c.el); })) continue;
      if (kept.some(function (k) { return EPAI.key(k.text) === EPAI.key(c.text); })) continue;
      kept.push(c);
    }
    return kept.slice(0, 10);
  }

  function headingText(container, options) {
    const optionEls = options.map(function (o) { return o.el; });
    const nodes = container.querySelectorAll('h1,h2,h3,h4,h5,h6,p,[class*="title" i],[class*="prompt" i],[class*="question" i]');
    let best = "";
    for (const el of nodes) {
      if (!isVisible(el)) continue;
      let inside = false;
      for (const oel of optionEls) {
        if (oel === el || oel.contains(el) || el.contains(oel)) { inside = true; break; }
      }
      if (inside) continue;
      const t = textOf(el);
      if (t.length < 8 || t.length > 500) continue;
      if (isAction(el)) continue;
      if (t.length > best.length) best = t;
    }
    return best;
  }

  function questionText(container, options) {
    let raw = container.innerText != null ? container.innerText : container.textContent || "";
    for (const o of options) {
      if (o.text) raw = raw.split(o.text).join("\n");
    }
    raw = raw.replace(/\b(submit|continue|check answer|next|skip|replay|rewatch|finish)\b/gi, "\n");
    const parts = raw.split(/[\n•]+/).map(EPAI.norm).filter(function (s) {
      return s.length >= 8 && s.length <= 600 && !ACTION_RE.test(s);
    });
    parts.sort(function (a, b) { return b.length - a.length; });
    return parts[0] || "";
  }

  function scoreCandidate(el, options, qtext) {
    const sig = classSig(el);
    let score = 0;
    if (POSITIVE_RE.test(sig)) score += 3;
    if (el.getAttribute("role") === "dialog" || el.tagName === "DIALOG") score += 3;
    if (/modal|overlay|popup|dialog/i.test(sig)) score += 1;
    if (NEGATIVE_RE.test(sig)) score -= 4;
    const cs = getComputedStyle(el);
    if (cs && (cs.position === "fixed" || cs.position === "absolute")) score += 1;
    if (cs && parseInt(cs.zIndex || "0", 10) >= 10) score += 1;
    score += Math.min(options.length, 5) * 0.7;
    if (qtext) score += 1;
    if (qtext.length >= 12) score += 0.5;
    return score;
  }

  /**
   * Detect the currently visible question.
   * @returns {{text:string, options:Array<{text:string, el:Element}>, el:Element,
   *            signature:string, score:number}|null}
   */
  function detect() {
    const doc = topDoc();
    if (!doc || !doc.body) return null;
    const roots = Array.from(doc.querySelectorAll(ROOT_SELECTOR));
    let labeled = new Set();
    try {
      labeled = new Set(labelRoots());
      labeled.forEach(function (el) { if (roots.indexOf(el) < 0) roots.push(el); });
    } catch (err) { /* ignore */ }
    let best = null;

    for (const el of roots) {
      if (el === doc.body || el === doc.documentElement) continue;
      if (el.closest && el.closest("#epai-root")) continue;
      if (!isVisible(el)) continue;
      const r = el.getBoundingClientRect();
      if (r.width * r.height < 9000) continue;
      if (r.width * r.height > (window.innerWidth || 1) * (window.innerHeight || 1) * 0.98) continue;

      const options = collectCandidates(el);
      if (options.length < 2 || options.length > 8) continue;
      const qtext = headingText(el, options) || questionText(el, options);
      if (!qtext || qtext.length < 6) continue;
      const score = scoreCandidate(el, options, qtext) + (labeled.has(el) ? 5 : 0);
      if (score < 4) continue;
      if (!best || score > best.score) {
        best = {
          text: qtext,
          options: options,
          el: el,
          score: score,
          signature: EPAI.key(qtext) + "|" + options.map(function (o) { return EPAI.key(o.text); }).join("|")
        };
      }
    }
    return best;
  }

  let lastRun = 0;
  let scheduled = null;
  let lastSignature = "";

  function watch(callback) {
    const run = function () {
      const now = Date.now();
      if (now - lastRun < 300) {
        if (!scheduled) {
          scheduled = setTimeout(function () { scheduled = null; run(); }, 320);
        }
        return;
      }
      lastRun = now;
      let draft = null;
      try { draft = detect(); } catch (err) { draft = null; }
      const sig = draft ? draft.signature : "";
      if (sig !== lastSignature) {
        lastSignature = sig;
        callback(draft);
      }
    };

    const schedule = function () {
      if (scheduled) return;
      scheduled = setTimeout(function () { scheduled = null; run(); }, 120);
    };

    if (typeof MutationObserver !== "undefined" && document.body) {
      const mo = new MutationObserver(schedule);
      mo.observe(document.body, {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ["class", "style", "hidden", "aria-hidden", "data-state"]
      });
    }
    setInterval(run, 900);
    setTimeout(run, 400);
    return run;
  }

  function clearHighlight() {
    for (const el of highlightEls) {
      try {
        el.classList.remove("epai-picked");
        el.style.removeProperty("outline");
        el.style.removeProperty("outline-offset");
        delete el.dataset.epaiPick;
      } catch (err) { /* ignore */ }
    }
    for (const badge of highlightBadges) {
      try { badge.remove(); } catch (err) { /* ignore */ }
    }
    highlightEls = [];
    highlightBadges = [];
  }

  function makeBadge(rect) {
    const badge = document.createElement("div");
    badge.className = "epai-pick-badge";
    badge.textContent = "AI PICK";
    badge.style.cssText = [
      "position:fixed",
      "z-index:2147483647",
      "pointer-events:none",
      "background:#7c5cff",
      "color:#fff",
      "font:600 10px/1 -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif",
      "letter-spacing:.06em",
      "padding:4px 6px",
      "border-radius:6px",
      "box-shadow:0 2px 8px rgba(0,0,0,.35)",
      "top:" + Math.max(2, rect.top - 9) + "px",
      "left:" + Math.max(2, rect.left + 6) + "px"
    ].join(";");
    document.documentElement.appendChild(badge);
    return badge;
  }

  /** Outline the chosen option elements without clicking anything. */
  function highlight(elements, indices) {
    clearHighlight();
    if (!Array.isArray(elements) || !Array.isArray(indices)) return 0;
    let count = 0;
    for (const i of indices) {
      const el = elements[i];
      if (!el || !el.isConnected) continue;
      try {
        el.classList.add("epai-picked");
        el.style.setProperty("outline", "3px solid #7c5cff", "important");
        el.style.setProperty("outline-offset", "2px", "important");
        el.dataset.epaiPick = "1";
        highlightEls.push(el);
        const rect = el.getBoundingClientRect();
        if (rect && rect.width > 0) highlightBadges.push(makeBadge(rect));
        count += 1;
      } catch (err) { /* ignore */ }
    }
    return count;
  }

  /** Find the DOM element whose text best matches a canonical (API) choice. */
  function matchElements(optionTexts, candidates) {
    return optionTexts.map(function (text) {
      let best = null;
      let bestScore = 0;
      for (const cand of candidates || []) {
        const s = EPAI.similarity(text, cand.text);
        if (s > bestScore) {
          bestScore = s;
          best = cand.el;
        }
      }
      return bestScore >= 0.5 ? best : null;
    });
  }

  function clickElement(el) {
    if (!el) return false;
    try {
      if (typeof el.scrollIntoView === "function") el.scrollIntoView({ block: "center" });
      // PointerEvent is missing in some embedded webviews and in jsdom; the
      // mouse events plus el.click() still drive React's handlers.
      const Pointer = typeof PointerEvent === "function" ? PointerEvent : null;
      if (Pointer) el.dispatchEvent(new Pointer("pointerdown", { bubbles: true }));
      el.dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
      if (Pointer) el.dispatchEvent(new Pointer("pointerup", { bubbles: true }));
      el.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
      el.click();
      return true;
    } catch (err) {
      return false;
    }
  }

  /* ------------------------------------------------------------- auto actions */

  const ACTION_SELECTOR = 'button,[role="button"],a,input[type="submit"],input[type="button"]';
  const TEXT_INPUT_SELECTOR = 'textarea,input[type="text"],input:not([type]),[contenteditable="true"],[role="textbox"]';

  function actionLabel(el) {
    if (!el) return "";
    if (el.tagName === "INPUT") return EPAI.norm(el.value);
    return EPAI.norm(el.innerText != null ? el.innerText : el.textContent);
  }

  /**
   * A button is unusable when it is disabled or the page hides it from the
   * pointer. Opacity is deliberately not checked: an empty computed opacity is
   * opaque, and Edpuzzle fades buttons it is still enabling.
   */
  function isEnabled(el) {
    if (!el) return false;
    try {
      if (el.disabled === true) return false;
      if (el.getAttribute("aria-disabled") === "true") return false;
      if (el.getAttribute("disabled") != null) return false;
      const cs = getComputedStyle(el);
      if (cs && cs.pointerEvents === "none") return false;
      return true;
    } catch (err) {
      return false;
    }
  }

  /**
   * Laid out at all? Action buttons live at the bottom of a tall card and are
   * often below the fold; a WebDriver click scrolls them into view, so the
   * viewport test used for detection must not hide them here.
   */
  function hasSize(el) {
    if (!el || !el.isConnected || el.nodeType !== 1) return false;
    let cs = null;
    try { cs = getComputedStyle(el); } catch (err) { return false; }
    if (!cs) return false;
    if (cs.display === "none" || cs.visibility === "hidden" || cs.visibility === "collapse") return false;
    const r = el.getBoundingClientRect();
    return !!r && r.width >= 8 && r.height >= 8;
  }

  /** Every classified button in a container, whether enabled or not. */
  function collectActions(container) {
    if (!container || !container.querySelectorAll) return [];
    const out = [];
    for (const el of container.querySelectorAll(ACTION_SELECTOR)) {
      if (el.closest && el.closest("#epai-root")) continue;
      if (!hasSize(el)) continue;
      const label = actionLabel(el);
      const kind = EPAI.classifyAction(label);
      if (!kind) continue;
      out.push({ el: el, label: label, kind: kind, enabled: isEnabled(el) });
    }
    return out;
  }

  /**
   * The question card is often the smallest node that holds the prompt and the
   * options only, with the Submit row as a sibling. Search the card first, then
   * a few ancestors, and stop at the nearest scope that has a matching button.
   */
  function actionScopes(card, depth) {
    const max = Math.max(1, Number(depth) || 4);
    const scopes = [];
    let node = card;
    for (let i = 0; node && i < max; i += 1) {
      scopes.push(node);
      node = node.parentElement;
      if (!node || node === document.body) break;
    }
    return scopes;
  }

  /**
   * Find a submit / advance / retry button near the card.
   * @param {Element} card
   * @param {string} kind
   * @param {{enabledOnly?: boolean, depth?: number}} [opts]
   */
  function findAction(card, kind, opts) {
    if (!card) return null;
    const enabledOnly = !(opts && opts.enabledOnly === false);
    const scopes = actionScopes(card, opts && opts.depth);
    for (const scope of scopes) {
      const matches = collectActions(scope).filter(function (a) { return a.kind === kind; });
      if (!matches.length) continue;
      const ready = matches.find(function (a) { return a.enabled; });
      if (ready) return ready;
      if (!enabledOnly) return matches[0];
    }
    return null;
  }

  /** True when an option looks chosen (aria state, nested input or class). */
  function isSelected(el) {
    if (!el) return false;
    try {
      const input = el.matches && el.matches("input")
        ? el
        : el.querySelector('input[type="radio"],input[type="checkbox"]');
      if (input && input.checked) return true;
    } catch (err) { /* ignore */ }
    try {
      for (const attr of ["aria-checked", "aria-selected", "aria-pressed", "data-state"]) {
        const v = String(el.getAttribute(attr) || "").toLowerCase();
        if (v === "true" || v === "checked" || v === "selected" || v === "on" || v === "active") return true;
      }
      // Edpuzzle's own class tokens only. Our highlight adds "epai-picked";
      // treating that as a selection made auto mode skip the option click.
      const marked = function (node) {
        if (!node) return false;
        const cls = typeof node.className === "string" ? node.className : "";
        return cls.toLowerCase().split(/\s+/).filter(function (t) {
          return t && t.indexOf("epai-") !== 0;
        }).some(function (t) {
          return t === "selected" || t === "checked" || t === "active" ||
            t === "picked" || t === "chosen" ||
            /[-_](selected|checked|active|picked|chosen)$/.test(t);
        });
      };
      if (marked(el)) return true;
      if (el.parentElement && marked(el.parentElement)) return true;
    } catch (err) { /* ignore */ }
    return false;
  }

  /**
   * Free-response input inside (or above) the card. Edpuzzle uses a styled
   * textarea, a contenteditable editor or a role=textbox depending on the
   * question, and the box can sit below the fold, so layout is judged by size.
   */
  function findTextInput(card) {
    if (!card) return null;
    const selector = TEXT_INPUT_SELECTOR + ',[contenteditable="true"],[role="textbox"],.ProseMirror';
    for (const scope of actionScopes(card, 14)) {
      for (const el of scope.querySelectorAll(selector)) {
        if (el.closest && el.closest("#epai-root")) continue;
        if (el.type === "hidden") continue;
        if (!hasSize(el)) continue;
        const r = el.getBoundingClientRect();
        if (!r || r.height < 14) continue;
        try {
          el.scrollIntoView({ block: "center" });
        } catch (err) { /* ignore */ }
        return el;
      }
    }
    return null;
  }

  /** Write into a React-controlled field so the framework sees the change. */
  function setTextValue(el, text) {
    if (!el) return false;
    const value = String(text == null ? "" : text);
    try {
      el.focus();
      if (el.isContentEditable) {
        el.textContent = value;
        el.dispatchEvent(new InputEvent("input", { bubbles: true, data: value }));
      } else {
        const proto = el.tagName === "TEXTAREA"
          ? HTMLTextAreaElement.prototype
          : HTMLInputElement.prototype;
        const desc = Object.getOwnPropertyDescriptor(proto, "value");
        if (desc && desc.set) desc.set.call(el, value);
        else el.value = value;
        el.dispatchEvent(new Event("input", { bubbles: true }));
        el.dispatchEvent(new Event("change", { bubbles: true }));
      }
      el.blur();
      return true;
    } catch (err) {
      return false;
    }
  }

  function readTextValue(el) {
    if (!el) return "";
    if (el.isContentEditable) return EPAI.norm(el.textContent);
    return String(el.value == null ? "" : el.value);
  }

  /**
   * Feedback line after a submit ("Correct!", "Not quite. …"). Buttons are
   * skipped so a "Try again" label is not mistaken for the verdict.
   */
  function findFeedback() {
    const nodes = document.querySelectorAll("div,span,p,h1,h2,h3,h4,h5,strong,label");
    for (const el of nodes) {
      if (el.closest && el.closest("#epai-root")) continue;
      if (el.closest && el.closest(ACTION_SELECTOR)) continue;
      const t = textOf(el);
      if (!t || t.length > 90) continue;
      const kind = EPAI.classifyFeedback(t);
      if (!kind) continue;
      if (!isVisible(el)) continue;
      return { kind: kind, text: t, el: el };
    }
    return null;
  }

  /** Finish / turn-in button on the assignment-complete screen. */
  function findDocumentAction(kind) {
    const want = kind || "finish";
    const nodes = document.querySelectorAll(ACTION_SELECTOR);
    for (const el of nodes) {
      if (el.closest && el.closest("#epai-root")) continue;
      if (!isVisible(el)) continue;
      const label = actionLabel(el);
      const cls = EPAI.classifyFinish(label);
      if (cls !== want) continue;
      if (!isEnabled(el)) continue;
      return { el: el, label: label, kind: cls };
    }
    return null;
  }

  /**
   * Find the element that represents each option text, by text rather than by
   * class name (Edpuzzle's question card is built from hashed CSS modules).
   */
  function matchOptionElements(container, optionTexts) {
    if (!container || !Array.isArray(optionTexts)) return [];
    const nodes = Array.from(container.querySelectorAll(
      'button,[role="button"],[role="radio"],[role="checkbox"],label,li,div,span,p,a'
    ));
    const used = new Set();
    return optionTexts.map(function (text) {
      const want = EPAI.key(text);
      if (!want) return null;
      let best = null;
      let bestScore = 0;
      for (const el of nodes) {
        if (used.has(el)) continue;
        if (el.closest && el.closest("#epai-root")) continue;
        const raw = el.textContent || "";
        if (!raw || raw.length > 240) continue;
        const k = EPAI.key(raw);
        if (!k) continue;
        let score = 0;
        if (k === want) score = 1;
        else if (k.length > 3 && want.length > 3 && (k.indexOf(want) >= 0 || want.indexOf(k) >= 0)) {
          const ratio = Math.min(k.length, want.length) / Math.max(k.length, want.length);
          if (ratio >= 0.6) score = 0.8;
        }
        if (!score) score = EPAI.similarity(text, raw);
        if (score < 0.72) continue;
        const r = el.getBoundingClientRect();
        if (!r || r.width < 20 || r.height < 12) continue;
        let clickable = el.closest('button,[role="button"],[role="radio"],[role="checkbox"],label,a');
        if (clickable) {
          const ck = EPAI.key(clickable.textContent || "");
          if (ck.length > want.length * 2 + 12) clickable = null;
        }
        const target = clickable || el;
        const adj = score + (clickable ? 0.05 : 0) + (raw.length === text.length ? 0.02 : 0);
        if (adj > bestScore) {
          bestScore = adj;
          best = target;
        }
      }
      if (best) used.add(best);
      return best || null;
    });
  }

  /**
   * Locate a visible question card by its text when no semantic selector
   * matches (Edpuzzle's current React card has only hashed class names).
   */
  function detectForText(questionText, optionTexts) {
    if (!questionText || !Array.isArray(optionTexts) || optionTexts.length < 2) return null;
    const keyText = EPAI.key(questionText);
    const words = keyText.split(" ").slice(0, 8);
    if (!words.length) return null;
    const probe = words.slice().sort(function (a, b) { return b.length - a.length; })[0];
    if (!probe || probe.length < 4) return null;
    const needle = words.slice(0, 6).join(" ");

    const roots = document.body.querySelectorAll("div,section,main,form,aside,article");
    let best = null;
    for (const el of roots) {
      if (el.closest && el.closest("#epai-root")) continue;
      const raw = el.textContent || "";
      if (raw.length < keyText.length || raw.length > 6000) continue;
      if (raw.toLowerCase().indexOf(probe) < 0) continue;
      if (EPAI.key(raw).indexOf(needle) < 0) continue;
      if (!isVisible(el)) continue;
      const els = matchOptionElements(el, optionTexts);
      const found = els.filter(Boolean).length;
      if (found < 2) continue;
      const r = el.getBoundingClientRect();
      const area = r.width * r.height;
      if (!best || area < best.area) best = { el: el, els: els, area: area };
    }
    if (!best) return null;
    return {
      text: questionText,
      options: optionTexts.map(function (t, i) {
        return { text: t, el: best.els[i] || null };
      }),
      el: best.el,
      score: 50,
      signature: "text:" + keyText
    };
  }

  /**
   * A free-response question has no options to match on, so anchor the card by
   * its prompt text plus the presence of an answer editor inside the container.
   */
  function detectByPrompt(questionText) {
    if (!questionText) return null;
    const keyText = EPAI.key(questionText);
    const words = keyText.split(" ").filter(Boolean);
    if (words.length < 3) return null;
    const needle = words.slice(0, 8).join(" ");
    const editor = 'textarea,[contenteditable="true"],[role="textbox"],.ProseMirror';
    let best = null;
    const roots = document.body.querySelectorAll("div,section,main,form,article");
    for (const el of roots) {
      if (el.closest && el.closest("#epai-root")) continue;
      const raw = el.textContent || "";
      if (raw.length < keyText.length || raw.length > 8000) continue;
      if (EPAI.key(raw).indexOf(needle) < 0) continue;
      if (!hasSize(el)) continue;
      if (!el.querySelector(editor)) continue;
      const r = el.getBoundingClientRect();
      const area = r.width * r.height;
      if (!best || area < best.area) best = { el: el, area: area };
    }
    if (!best) return null;
    return { text: questionText, options: [], el: best.el, score: 40, signature: "text:" + keyText };
  }

  EPAI.scrape = {
    detect: detect,
    detectForText: detectForText,
    detectByPrompt: detectByPrompt,
    watch: watch,
    highlight: highlight,
    clearHighlight: clearHighlight,
    matchElements: matchElements,
    matchOptionElements: matchOptionElements,
    clickElement: clickElement,
    findAction: findAction,
    collectActions: collectActions,
    isSelected: isSelected,
    isEnabled: isEnabled,
    findTextInput: findTextInput,
    setTextValue: setTextValue,
    readTextValue: readTextValue,
    findFeedback: findFeedback,
    findDocumentAction: findDocumentAction,
    actionLabel: actionLabel,
    isVisible: isVisible,
    hasSize: hasSize,
    _collectCandidates: collectCandidates
  };
})(typeof globalThis !== "undefined" ? globalThis : window);
