"""Drive to the first question and dump the card HTML, verbosely."""
import json
import sys
import time

sys.path.insert(0, "/app")
from app.driver import Driver  # noqa: E402

URL = "https://edpuzzle.com/assignments/6abbb33aceac1e53dae6b4e8/watch"

driver = Driver()
driver.connect(attempts=6, delay=1)
driver.navigate(URL, timeout=60)
driver.ensure_bridge()
print("url:", driver.url())
print("enter:", driver.enter_player())
time.sleep(5)
print("video:", driver.video_state())
print("play:", driver.play())

deadline = time.time() + 240
seen = False
while time.time() < deadline:
    poll = driver.poll(None)
    q = poll.get("question")
    video = poll.get("video")
    if q:
        print("QUESTION:", str(q.get("text"))[:100])
        seen = True
        break
    if video:
        print(f"t={video.get('t'):.0f}/{video.get('d'):.0f} paused={video.get('paused')} q=None")
    else:
        print("no video; url:", poll.get("url", "")[:100])
        if "assignments" in (poll.get("url") or "") and "watch" in (poll.get("url") or ""):
            pass
    time.sleep(5)

if seen:
    html = driver.js("""
    var d = __EA__.draft;
    if (!d || !d.el) return "no card";
    var scope = d.el.parentElement || d.el;
    return String(scope.outerHTML || "").slice(0, 24000);
    """, new_sandbox=False)
    open("/data/shots/card.html", "w").write(html or "")
    print("card html bytes:", len(html or ""))
    print(json.dumps(driver.poll(None).get("question"), ensure_ascii=False)[:300])
driver.close()
