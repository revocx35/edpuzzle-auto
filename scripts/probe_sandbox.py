import sys, json
sys.path.insert(0, "/app")
from app.driver import Driver

d = Driver()
d.connect(attempts=3, delay=1)
d.navigate("https://example.com", timeout=30)
print("set:", d.js("window.__T__ = 41; window.__T__ + 1", new_sandbox=False))
print("get:", d.js("return typeof window.__T__ === 'undefined' ? 'missing' : window.__T__", new_sandbox=False))
print("globalthis:", d.js("globalThis.__G__ = 'g'; return true", new_sandbox=False))
print("globalthis get:", d.js("return typeof globalThis.__G__", new_sandbox=False))
for name in ("shared.js", "scrape.js", "bridge.js"):
    src = open("/app/app/jsvendor/" + name).read()
    try:
        r = d.js(src, new_sandbox=False, timeout=60)
        print(name, "->", r)
    except Exception as exc:
        print(name, "FAILED:", exc)
print("check EPAI:", d.js("return typeof EPAI", new_sandbox=False))
print("check EA:", d.js("return typeof window.__EA__", new_sandbox=False))
d.close()
