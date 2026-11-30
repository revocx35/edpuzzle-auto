"""Dump everything needed to understand the card that is on screen right now."""
import json
import sys

sys.path.insert(0, "/app")
from app.driver import Driver  # noqa: E402

SUMMARY = r"""
var out = {};
out.url = String(location.href);
out.bodyText = String(document.body.innerText || "").slice(-700);
var btns = document.querySelectorAll('button,[role="button"],a');
out.buttons = [];
for (var i = 0; i < btns.length && i < 40; i += 1) {
  var b = btns[i];
  if (b.closest && b.closest("#epai-root")) continue;
  var t = String(b.innerText || b.getAttribute("aria-label") || "").trim();
  if (!t) continue;
  var r = b.getBoundingClientRect();
  out.buttons.push({ text: t.slice(0, 28), w: Math.round(r.width), h: Math.round(r.height),
                     y: Math.round(r.y), testid: b.getAttribute("data-test-id"),
                     disabled: b.disabled === true });
}
var v = document.querySelector('video');
out.video = v ? { t: v.currentTime, d: v.duration, paused: v.paused, ended: v.ended } : null;
out.noteish = [];
var nodes = document.querySelectorAll("div,section,aside");
for (var j = 0; j < nodes.length && out.noteish.length < 8; j += 1) {
  var n = nodes[j];
  if (n.closest && n.closest("#epai-root")) continue;
  var txt = String(n.innerText || "");
  if (txt.length > 300) continue;
  if (!/^Note\b/i.test(txt.trim())) continue;
  out.noteish.push({ tag: n.tagName, cls: String(n.className || "").slice(0, 60),
                     testid: n.getAttribute("data-test-id"), text: txt.replace(/\n/g, " | ").slice(0, 160) });
}
return out;
"""

driver = Driver()
driver.connect(attempts=6, delay=1)
driver.ensure_bridge()
print(json.dumps(driver.js(SUMMARY, new_sandbox=False), indent=1)[:4000])
html = driver.js("return String(document.body ? document.body.outerHTML : '')", new_sandbox=False)
open("/data/shots/note.html", "w").write(html or "")
print("body html bytes:", len(html or ""))
driver.screenshot("/data/shots/note.png")
driver.close()
