"""Walk the frame tree of whatever the kiosk Firefox has open.

Prints, per document: url, title, whether it has a <video>, a play button, and
how many child frames it has. Used to find where Edpuzzle actually puts the
player, which is not the top document.
"""
import json
import sys

sys.path.insert(0, "/app")
from app.driver import Driver  # noqa: E402

INFO_JS = """
var v = document.querySelector('video');
var playBtn = document.querySelector('.ytp-large-play-button, [aria-label*="play" i], button[title*="play" i]');
return {
  url: String(location.href).slice(0, 160),
  title: String(document.title).slice(0, 80),
  frames: window.frames.length,
  videos: document.querySelectorAll('video').length,
  playButton: playBtn ? (playBtn.className || playBtn.getAttribute('aria-label') || 'yes').slice(0, 60) : null,
  bodyStart: String((document.body && document.body.innerText) || '').slice(0, 120).replace(/\\n/g, ' ')
};
"""


def walk(driver, depth=0, index=None):
    pad = "  " * depth
    label = "top" if index is None else f"frame[{index}]"
    try:
        info = driver.js(INFO_JS, new_sandbox=False)
    except Exception as exc:  # noqa: BLE001
        print(f"{pad}{label}: <error {type(exc).__name__}>")
        return
    print(f"{pad}{label}: {json.dumps(info, ensure_ascii=False)}")
    if not isinstance(info, dict):
        return
    for i in range(min(int(info.get("frames") or 0), 6)):
        try:
            driver.client.switch_to_frame(i)
        except Exception as exc:  # noqa: BLE001
            print(f"{pad}  -> frame[{i}] switch failed: {exc}")
            continue
        walk(driver, depth + 1, i)
        try:
            driver.client.switch_to_parent_frame()
        except Exception:  # noqa: BLE001
            driver.client.switch_to_default_content()


driver = Driver()
driver.connect(attempts=6, delay=1)
print("window size:", driver.js("return [window.innerWidth, window.innerHeight]"))
walk(driver)
driver.screenshot("/data/shots/frames.png")
driver.close()
print("screenshot written")
