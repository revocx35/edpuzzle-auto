"""Locate the free-response editor for the question currently on screen."""
import json
import sys

sys.path.insert(0, "/app")
from app.driver import Driver  # noqa: E402

JS = r"""
var d = __EA__.poll(null);
var q = d.question ? d.question.text : "";
var out = { question: String(q).slice(0, 90), poll_el: !!(__EA__.draft && __EA__.draft.el) };

function chain(el, n) {
  var out2 = [];
  var node = el;
  for (var i = 0; i < n && node && node.tagName; i += 1) {
    out2.push({
      tag: node.tagName,
      cls: String(node.className || "").slice(0, 50),
      id: node.id || null,
      testid: node.getAttribute ? node.getAttribute("data-test-id") : null,
      role: node.getAttribute ? node.getAttribute("role") : null
    });
    node = node.parentElement;
  }
  return out2;
}

var editors = document.querySelectorAll(
  'textarea,[contenteditable=""],[contenteditable="true"],[contenteditable="plaintext-only"],' +
  '[role="textbox"],.ProseMirror,[data-test-id*="answer" i],[data-test-id*="response" i],' +
  '[class*="editor" i],[class*="answer" i]');
out.editors = [];
for (var i = 0; i < editors.length && i < 20; i += 1) {
  var el = editors[i];
  if (el.closest && el.closest("#epai-root")) continue;
  var r = el.getBoundingClientRect();
  out.editors.push({
    tag: el.tagName, cls: String(el.className || "").slice(0, 60),
    testid: el.getAttribute("data-test-id"), ce: el.getAttribute("contenteditable"),
    role: el.getAttribute("role"), placeholder: el.getAttribute("placeholder"),
    rect: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)],
    chain: chain(el, 4)
  });
}

out.iframes = [];
var frames = document.querySelectorAll("iframe");
for (var j = 0; j < frames.length && j < 6; j += 1) {
  var f = frames[j];
  var fr = f.getBoundingClientRect();
  out.iframes.push({ src: String(f.src).slice(0, 100), rect: [Math.round(fr.width), Math.round(fr.height)], chain: chain(f, 4) });
}

// where does the prompt text live?
out.promptNodes = [];
if (q) {
  var probe = String(q).slice(0, 40).toLowerCase();
  var walker = document.querySelectorAll("div,p,span,section");
  for (var k = 0; k < walker.length && out.promptNodes.length < 4; k += 1) {
    var n = walker[k];
    if (n.closest && n.closest("#epai-root")) continue;
    var t = String(n.textContent || "").toLowerCase();
    if (t.indexOf(probe) >= 0 && t.length < probe.length + 400) {
      out.promptNodes.push({ tag: n.tagName, cls: String(n.className || "").slice(0, 40), chain: chain(n, 3) });
    }
  }
}
return out;
"""

driver = Driver()
driver.connect(attempts=6, delay=1)
driver.ensure_bridge()
print(json.dumps(driver.js(JS, new_sandbox=False), indent=1)[:5000])
driver.close()
