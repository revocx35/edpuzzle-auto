"""Dump the question card's HTML so the click target can be chosen from facts."""
import sys

sys.path.insert(0, "/app")
from app.driver import Driver  # noqa: E402

driver = Driver()
driver.connect(attempts=6, delay=1)
driver.ensure_bridge()
poll = driver.poll(None)
print("question:", (poll.get("question") or {}).get("text", "")[:120])
html = driver.js("""
var d = __EA__.draft;
if (!d || !d.el) return "no card";
var scope = d.el.parentElement || d.el;
return String(scope.outerHTML || "").slice(0, 20000);
""", new_sandbox=False)
open("/data/shots/card.html", "w").write(html or "")
print("html bytes:", len(html or ""))
driver.close()
