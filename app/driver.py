"""Marionette driver: navigate the kiosk Firefox and call the injected bridge.

Firefox runs in this container with `marionette.enabled=true`; we talk to it on
127.0.0.1:2828. The page-side brain is jsvendor/shared.js + scrape.js + bridge.js,
injected after every navigation. Nothing here needs an extension or host
permissions, and no key ever enters the page.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import time
from typing import Any, Optional

from marionette_driver.errors import (
    InvalidSessionIdException,
    MarionetteException,
    NoSuchWindowException,
)
from marionette_driver.marionette import Marionette

log = logging.getLogger("ea.driver")

HERE = os.path.dirname(os.path.abspath(__file__))
JS_DIR = os.path.join(HERE, "jsvendor")
BRIDGE_FILES = ("shared.js", "scrape.js", "bridge.js")

_JS_CACHE: dict[str, str] = {}

VIDEO_STATE_JS = """
var v = document.querySelector('video');
if (!v) return null;
return {t: Number(v.currentTime)||0, d: Number(v.duration)||0,
        paused: !!v.paused, ended: !!v.ended};
"""

HAS_BRIDGE_JS = "return typeof __EA__ !== 'undefined' && typeof __EA__.poll === 'function';"

PLAY_JS = """
var sel = ['[aria-label*="play" i]', 'button[title*="play" i]', '.ytp-large-play-button',
           '.ytp-play-button', '[data-testid*="play" i]', 'button.play', '.vjs-big-play-button'];
// A visible play button is the most reliable gesture target (an embed refuses a
// bare play() call, and Edpuzzle shows its own poster button).
for (var i = 0; i < sel.length; i += 1) {
  var btn = document.querySelector(sel[i]);
  if (btn) {
    var r = btn.getBoundingClientRect();
    if (r && r.width > 0 && r.height > 0) {
      try { btn.click(); } catch (e) {}
      var vv = document.querySelector('video');
      if (vv) { vv.muted = true; try { vv.play(); } catch (e) {} }
      return {ok:true, via: sel[i], paused: vv ? !!vv.paused : null};
    }
  }
}
var v = document.querySelector('video');
if (!v) return {ok:false, reason:'no video'};
if (!v.paused && !v.ended) return {ok:true, already:true};
v.muted = true;
try { var p = v.play(); if (p && p.catch) p.catch(function(){}); } catch (e) {}
try { v.click(); } catch (e) {}
return {ok:true, via:'video', paused: !!v.paused, t: Number(v.currentTime)||0};
"""


def _read(name: str) -> str:
    if name not in _JS_CACHE:
        with open(os.path.join(JS_DIR, name), "r", encoding="utf-8") as fh:
            _JS_CACHE[name] = fh.read()
    return _JS_CACHE[name]


class BrowserError(RuntimeError):
    pass


class Driver:
    def __init__(self, port: int = 2828, host: str = "127.0.0.1", socket_timeout: int = 120):
        self.host = host
        self.port = port
        self.socket_timeout = socket_timeout
        self.client: Optional[Marionette] = None
        self._frames_cache: list[int] = []

    # ------------------------------------------------------------- connection
    def connect(self, attempts: int = 30, delay: float = 1.0) -> None:
        last: Optional[Exception] = None
        for _ in range(attempts):
            try:
                client = Marionette(
                    host=self.host,
                    port=self.port,
                    socket_timeout=self.socket_timeout,
                    startup_timeout=60,
                )
                client.start_session()
                self.client = client
                log.info("marionette session started")
                return
            except Exception as exc:  # noqa: BLE001 - the port may not be open yet
                last = exc
                time.sleep(delay)
        raise BrowserError(f"cannot reach Firefox marionette on {self.host}:{self.port}: {last}")

    def close(self) -> None:
        if not self.client:
            return
        try:
            self.client.delete_session()
        except Exception:  # noqa: BLE001
            pass
        self.client = None

    def _ensure(self) -> Marionette:
        if not self.client:
            self.connect()
        assert self.client is not None
        return self.client

    def _reconnect(self) -> Marionette:
        self.close()
        self.connect(attempts=20)
        return self._ensure()

    def _run(self, fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (InvalidSessionIdException, NoSuchWindowException):
            client = self._reconnect()
            return getattr(client, fn.__name__)(*args, **kwargs)
        except MarionetteException as exc:
            raise BrowserError(str(exc)) from exc

    # ------------------------------------------------------------------- pages
    def navigate(self, url: str, timeout: int = 60) -> None:
        client = self._ensure()
        try:
            client.navigate(url)
        except MarionetteException as exc:
            # A slow page load throws here; the page is often usable anyway.
            if "timeout" not in str(exc).lower():
                raise BrowserError(f"navigation failed: {exc}") from exc
        self.wait_for_document(timeout=timeout)
        self.ensure_bridge()

    def wait_for_document(self, timeout: int = 60) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                state = self.js("return document.readyState", new_sandbox=False)
                if state in ("interactive", "complete"):
                    return
            except BrowserError:
                pass
            time.sleep(0.5)

    def url(self) -> str:
        try:
            return str(self.js("return String(location.href)", new_sandbox=False) or "")
        except BrowserError:
            try:
                return str(self._ensure().get_url() or "")
            except Exception:  # noqa: BLE001
                return ""

    def title(self) -> str:
        try:
            return str(self.js("return String(document.title)", new_sandbox=False) or "")
        except BrowserError:
            return ""

    # --------------------------------------------------------------------- js
    def js(self, script: str, *args: Any, new_sandbox: bool = False, timeout: int = 30) -> Any:
        client = self._ensure()
        return self._run(
            client.execute_script,
            script,
            script_args=list(args),
            new_sandbox=new_sandbox,
            script_timeout=timeout * 1000,
        )

    def js_async(self, script: str, *args: Any, timeout: int = 60) -> Any:
        client = self._ensure()
        return self._run(
            client.execute_async_script,
            script,
            script_args=list(args),
            new_sandbox=False,
            script_timeout=timeout * 1000,
        )

    # ----------------------------------------------------------------- bridge
    def ensure_bridge(self) -> bool:
        # Marionette's content sandbox has its own global object, so the helpers
        # live on `__EA__` / `EPAI`, not on the page's `window`.
        if self._bridge_present():
            return True
        for name in BRIDGE_FILES:
            self.js(_read(name), new_sandbox=False, timeout=60)
        return self._bridge_present()

    def _bridge_present(self) -> bool:
        try:
            return bool(self.js(HAS_BRIDGE_JS, new_sandbox=False))
        except BrowserError:
            return False

    def call(self, method: str, *args: Any, default: Any = None) -> Any:
        """Call __EA__.<method>(...args). Re-injects the bridge if the page lost it."""
        script = (f"if (typeof __EA__ === 'undefined' || typeof __EA__.{method} !== 'function') "
                  f"return null; return __EA__.{method}.apply(null, arguments);")
        try:
            result = self.js(script, *args, new_sandbox=False)
        except BrowserError:
            result = None
        if result is None:
            if self.ensure_bridge():
                try:
                    result = self.js(script, *args, new_sandbox=False)
                except BrowserError:
                    result = default
            else:
                result = default
        return result if result is not None else default

    def poll(self, time_hint: Optional[float] = None) -> dict:
        data = self.call("poll", time_hint if time_hint is not None else None, default={})
        return data if isinstance(data, dict) else {}

    # -------------------------------------------------- native (trusted) clicks
    def _native_click(self, selector: str) -> bool:
        from marionette_driver import By

        try:
            element = self._ensure().find_element(By.CSS_SELECTOR, selector)
            element.click()
            return True
        except Exception as exc:  # noqa: BLE001
            log.info("native click failed for %s: %s", selector, exc)
            return False

    def native_click_option(self, index: int, attempt: int = 1) -> bool:
        """Real WebDriver click on option `index`.

        First attempt targets the radio/checkbox inside the row (Edpuzzle's row
        itself ignores clicks), later attempts fall back to the row element.
        """
        if not self.call("markOptions", default=0):
            return False
        selectors = [f'[data-ea-opt="{index}"]']
        if attempt < 2:
            selectors.insert(0, f'[data-ea-input="{index}"]')
        for selector in selectors:
            if self._native_click(selector):
                return True
        return False

    def native_click(self, what: str) -> bool:
        marked = self.call("markAction", what, default=False)
        if not marked:
            return False
        return self._native_click(f'[data-ea-act="{what}"]')

    def dump_card_html(self, question_text: str = "", limit: int = 24000) -> str:
        try:
            html = self.js("""
            var q = String(arguments[0] || "");
            var d = __EA__.draft;
            if (d && d.el) {
              var scope = d.el.parentElement || d.el;
              return String(scope.outerHTML || "").slice(0, 24000);
            }
            // No card element: find the smallest container holding the prompt.
            var probe = q.toLowerCase().slice(0, 40);
            var best = null;
            if (probe) {
              var nodes = document.querySelectorAll("div,section,main,article");
              for (var i = 0; i < nodes.length; i += 1) {
                var el = nodes[i];
                if (el.closest && el.closest("#epai-root")) continue;
                var t = String(el.textContent || "").toLowerCase();
                if (t.indexOf(probe) < 0 || t.length > 12000) continue;
                if (!best || t.length < best.len) best = { el: el, len: t.length };
              }
            }
            if (best) return String(best.el.outerHTML || "").slice(0, 24000);
            return String(document.body ? document.body.innerHTML : "").slice(0, 6000);
            """, question_text, new_sandbox=False)
            return str(html or "")[:limit]
        except Exception:  # noqa: BLE001
            return ""

    def dump_card(self) -> dict:
        result = self.call("dumpCard", default={})
        return result if isinstance(result, dict) else {}

    def has_video(self) -> bool:
        return self.video_state() is not None

    def enter_player(self) -> dict:
        """Click Resume / Start / the video tile on the assignment overview."""
        result = self.call("enterPlayer", default={})
        return result if isinstance(result, dict) else {}

    def configure_quiz(self, quiz: dict) -> int:
        return int(self.call("configure", quiz, default=0) or 0)

    def page_state(self) -> dict:
        state = self.call("pageState", default={}) or {}
        return state if isinstance(state, dict) else {}

    def login_wall(self) -> bool:
        return bool(self.call("loginWall", default=False))

    # ------------------------------------------------------------------ video
    def _frame_indices(self) -> list[int]:
        try:
            count = int(self.js("return window.frames.length", new_sandbox=False) or 0)
        except BrowserError:
            return []
        return list(range(min(count, 8)))

    def video_state(self) -> Optional[dict]:
        try:
            state = self.js(VIDEO_STATE_JS, new_sandbox=False)
        except BrowserError:
            state = None
        if isinstance(state, dict):
            return state
        for idx in self._frame_indices():
            try:
                self._ensure().switch_to_frame(idx)
                state = self.js(VIDEO_STATE_JS, new_sandbox=False)
            except Exception:  # noqa: BLE001
                state = None
            finally:
                try:
                    self._ensure().switch_to_default_content()
                except Exception:  # noqa: BLE001
                    pass
            if isinstance(state, dict):
                return state
        return None

    def play(self) -> dict:
        """Start playback: top document first, then every iframe that has a video."""
        result = self.call("play", default=None)
        if isinstance(result, dict) and result.get("ok"):
            return result
        for idx in self._frame_indices():
            try:
                self._ensure().switch_to_frame(idx)
                played = self.js(PLAY_JS, new_sandbox=False)
            except Exception:  # noqa: BLE001
                played = None
            finally:
                try:
                    self._ensure().switch_to_default_content()
                except Exception:  # noqa: BLE001
                    pass
            if isinstance(played, dict) and played.get("ok"):
                played["frame"] = idx
                return played
        return result if isinstance(result, dict) else {"ok": False, "reason": "no playable video"}

    # -------------------------------------------------------------- artefacts
    def screenshot(self, path: str) -> bool:
        try:
            client = self._ensure()
            data = client.screenshot(format="base64", full=False)
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(base64.b64decode(data))
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("screenshot failed: %s", exc)
            return False

    def debug_dump(self) -> str:
        try:
            return json.dumps({
                "url": self.url(),
                "title": self.title(),
                "frames": self._frame_indices(),
                "video": self.video_state(),
            })
        except Exception as exc:  # noqa: BLE001
            return f'{{"error": "{exc}"}}'
