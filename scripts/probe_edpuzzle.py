import sys, json
sys.path.insert(0, "/app")
from app.driver import Driver
from app import quiz

d = Driver()
d.connect(attempts=6, delay=1)
url = "https://edpuzzle.com/assignments/5f8f8f8f8f8f8f8f8f8f8f8f/watch"
d.navigate(url, timeout=45)
print("url:", d.url())
print("title:", d.title())
print("bridge:", d.ensure_bridge())
print("login_wall:", d.login_wall())
poll = d.poll(None)
print("poll keys:", sorted(poll.keys()))
print("question:", poll.get("question"))
print("video:", poll.get("video"))
print("body:", (poll.get("body") or "")[:160].replace("\n", " "))
q, err = quiz.fetch(d)
print("quiz questions:", len(q.get("questions") or []), "error:", err)
print("shot:", d.screenshot("/data/shots/edpuzzle.png"))
d.close()
