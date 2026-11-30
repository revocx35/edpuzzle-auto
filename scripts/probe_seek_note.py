"""Open the assignment, seek to just before the note card, and dump the DOM."""
import json
import sys
import time

sys.path.insert(0, "/app")
from app.driver import Driver  # noqa: E402

URL = "https://edpuzzle.com/assignments/6abbb33aceac1e53dae6b4e8/watch"
SEEK_TO = 316.0

SEEK_JS = """
var v = document.querySelector('video');
if (!v) return {found: false};
v.currentTime = %f;
v.play();
return {found: true, t: v.currentTime, paused: v.paused, duration: v.duration};
""" % SEEK_TO

driver = Driver()
driver.connect(attempts=6, delay=1)
driver.navigate(URL, timeout=90)
driver.wait_for_document(60)
driver.ensure_bridge()
print("enter:", json.dumps(driver.enter_player())[:200])
time.sleep(5)
print("play:", json.dumps(driver.play())[:200])
time.sleep(3)

for idx in driver._frame_indices():
    try:
        driver._ensure().switch_to_frame(idx)
        res = driver.js(SEEK_JS, new_sandbox=False)
        print("frame", idx, "->", json.dumps(res)[:160])
    except Exception as exc:  # noqa: BLE001
        print("frame", idx, "error", str(exc)[:120])
    finally:
        try:
            driver._ensure().switch_to_default_content()
        except Exception:  # noqa: BLE001
            pass

time.sleep(10)
SUMMARY = r"""
var out = {};
out.url = String(location.href);
out.bodyText = String(document.body.innerText || "").slice(-900);
var btns = document.querySelectorAll('button,[role="button"]');
out.buttons = [];
for (var i = 0; i < btns.length && i < 30; i += 1) {
  var b = btns[i];
  if (b.closest && b.closest("#epai-root")) continue;
  var t = String(b.innerText || b.getAttribute("aria-label") || "").trim();
  if (!t) continue;
  var r = b.getBoundingClientRect();
  out.buttons.push([t.slice(0, 26), Math.round(r.width), Math.round(r.height),
                    Math.round(r.y), b.getAttribute("data-test-id")]);
}
return out;
"""
print(json.dumps(driver.js(SUMMARY, new_sandbox=False), indent=1)[:2500])
html = driver.js("return String(document.body ? document.body.outerHTML : '')", new_sandbox=False)
open("/data/shots/note.html", "w").write(html or "")
print("body html bytes:", len(html or ""))
driver.screenshot("/data/shots/note.png")
driver.close()
