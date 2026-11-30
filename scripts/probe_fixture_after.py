"""What does poll() look like right after an open-ended submit on the rehearsal page?"""
import json
import sys
import time

sys.path.insert(0, "/app")
from app.driver import Driver  # noqa: E402

driver = Driver()
driver.connect(attempts=6, delay=1)
driver.navigate("http://127.0.0.1:8080/fixture", timeout=30)
driver.wait_for_document(20)
driver.ensure_bridge()
driver.call("enterPlayer", default={})
time.sleep(1.5)

# answer question one, continue, then answer question two
print("native select:", driver.native_click_option(0))
time.sleep(0.8)
print("after select:", json.dumps(driver.poll(None).get("submit"))[:120])
print("native submit 1:", driver.native_click("submit"))
time.sleep(1.2)
print("native advance 1:", driver.native_click("advance"))
time.sleep(3.0)

print("fill:", driver.call("fillText", "It releases energy as heat and a pressure wave.", default={}))
time.sleep(0.8)
print("native submit 2:", driver.native_click("submit"))
time.sleep(1.5)

poll = driver.poll(None)
print(json.dumps({k: poll.get(k) for k in ("question", "submit", "advance", "feedback",
                                          "already_answered", "finish")}, indent=1)[:1600])
print("buttons:", driver.js("""return Array.prototype.map.call(
  document.querySelectorAll('button'), function (b) {
    var r = b.getBoundingClientRect();
    return [String(b.innerText||''), b.disabled, Math.round(r.width), Math.round(r.height)];
  });""", new_sandbox=False))
driver.screenshot("/data/shots/fixture-after.png")
driver.close()
