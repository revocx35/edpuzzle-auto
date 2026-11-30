"""Why does detect() return nothing on the rehearsal page?"""
import json
import sys
import time

sys.path.insert(0, "/app")
from app.driver import Driver  # noqa: E402

JS = r"""
var out = {};
out.inputs = document.querySelectorAll('input[name="single-choice"]').length;
try { out.detect = JSON.stringify(__EA__.poll(null).question); } catch (e) { out.detect = "err " + e; }
try {
  var d = EPAI.scrape.detect();
  out.scrapeDetect = d ? { text: d.text, options: (d.options || []).length, hasEl: !!d.el } : null;
} catch (e) { out.scrapeDetect = "err " + e; }
out.counts = {
  dataTestIdChoice: document.querySelectorAll('[data-test-id^="choice-"]').length,
  labels: document.querySelectorAll('label').length,
  buttons: Array.prototype.map.call(document.querySelectorAll('button'),
    function (b) { return String(b.innerText || '').slice(0, 12); }),
  testIds: Array.prototype.map.call(document.querySelectorAll('[data-test-id]'),
    function (b) { return b.getAttribute('data-test-id'); })
};
return out;
"""

driver = Driver()
driver.connect(attempts=6, delay=1)
driver.navigate("http://127.0.0.1:8080/fixture", timeout=30)
driver.wait_for_document(20)
driver.ensure_bridge()
print("enter:", json.dumps(driver.call("enterPlayer", default={}))[:160])
time.sleep(2)
print(json.dumps(driver.js(JS, new_sandbox=False), indent=1)[:2500])
driver.screenshot("/data/shots/fixture.png")
driver.close()
