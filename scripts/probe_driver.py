import sys, time
sys.path.insert(0, "/app")
from app.driver import Driver

d = Driver()
d.connect(attempts=8, delay=1)
print("session ok")
d.navigate("https://example.com", timeout=30)
print("title:", d.title())
print("url:", d.url())
print("bridge:", d.ensure_bridge())
print("screenshot:", d.screenshot("/data/shots/probe.png"))
d.close()
print("done")
