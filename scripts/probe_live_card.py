"""Sample the DOM densely around a question to find the free-response editor."""
import json
import sys
import time

sys.path.insert(0, "/app")
from app.driver import Driver  # noqa: E402

URL = "https://edpuzzle.com/assignments/6abbb33aceac1e53dae6b4e8/watch"

SAMPLE_JS = r"""
var out = {};
var d = __EA__.poll(null);
out.q = d.question ? String(d.question.text).slice(0, 50) : null;
out.opts = d.question ? (d.question.options || []).length : 0;
out.cardEl = !!(__EA__.draft && __EA__.draft.el);
var eds = document.querySelectorAll('textarea,[contenteditable]:not([contenteditable="false"]),input[type="text"],input:not([type])');
out.editors = [];
for (var i = 0; i < eds.length && i < 6; i += 1) {
  var el = eds[i];
  if (el.closest && el.closest("#epai-root")) continue;
  var r = el.getBoundingClientRect();
  out.editors.push([el.tagName, el.getAttribute("contenteditable"), el.type || null,
                    Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height),
                    String(el.className || "").slice(0, 40)]);
}
out.iframes = document.querySelectorAll("iframe").length;
var body = String(document.body ? document.body.innerText : "");
out.bodyLen = body.length;
out.bodyTail = body.slice(-220).replace(/\n/g, " | ");
return out;
"""

driver = Driver()
driver.connect(attempts=6, delay=1)
driver.navigate(URL, timeout=60)
driver.ensure_bridge()
print("enter:", driver.enter_player())
time.sleep(4)
print("play:", driver.play())

deadline = time.time() + 300
seen = False
while time.time() < deadline:
    poll = driver.poll(None)
    if poll.get("question"):
        seen = True
        break
    time.sleep(1)

print("question seen:", seen)
if seen:
    for i in range(24):
        print(i, json.dumps(driver.js(SAMPLE_JS, new_sandbox=False))[:420])
        time.sleep(0.5)
    driver.screenshot("/data/shots/live-card.png")
driver.close()
