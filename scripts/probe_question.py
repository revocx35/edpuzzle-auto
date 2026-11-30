"""Fresh run to the first question card, then dump its real markup."""
import json
import sys
import time

sys.path.insert(0, "/app")
from app import quiz  # noqa: E402
from app.driver import Driver  # noqa: E402

URL = "https://edpuzzle.com/assignments/6abbb33aceac1e53dae6b4e8/watch"

SUMMARY_JS = """
var d = __EA__.poll(null);
var draft = __EA__.draft;
function short(el) {
  if (!el) return null;
  return {
    tag: el.tagName,
    cls: String(el.className || '').slice(0, 70),
    role: el.getAttribute('role'),
    ariaChecked: el.getAttribute('aria-checked'),
    ariaPressed: el.getAttribute('aria-pressed'),
    ariaSelected: el.getAttribute('aria-selected'),
    dataState: el.getAttribute('data-state'),
    input: (function () { var i = el.querySelector && el.querySelector('input'); return i ? {type: i.type, checked: i.checked} : null; })()
  };
}
return {
  url: String(location.href).slice(0, 120),
  question: d.question,
  selected: d.selected,
  submit: d.submit,
  advance: d.advance,
  draftEl: draft && draft.el ? short(draft.el) : null,
  optionNodes: draft && draft.options ? draft.options.map(function (o) {
    return { text: String(o.text).slice(0, 60), connected: o.el ? o.el.isConnected : false,
             node: short(o.el), parent: o.el ? short(o.el.parentElement) : null,
             html: o.el ? String(o.el.outerHTML).slice(0, 220) : null };
  }) : [],
  allButtons: (function () {
    var out = [];
    var scope = draft && draft.el ? (draft.el.parentElement || draft.el) : document.body;
    var btns = scope.querySelectorAll('button,[role="button"],label,input');
    for (var i = 0; i < btns.length && i < 16; i += 1) {
      var b = btns[i];
      if (b.closest && b.closest('#epai-root')) continue;
      out.push({ tag: b.tagName, type: b.type || null, text: String(b.innerText || b.value || '').trim().slice(0, 36),
                 disabled: b.disabled === true, ariaDisabled: b.getAttribute('aria-disabled'),
                 cls: String(b.className || '').slice(0, 50) });
    }
    return out;
  })()
};
"""

driver = Driver()
driver.connect(attempts=6, delay=1)
driver.navigate(URL, timeout=60)
driver.ensure_bridge()
print("entered player:", driver.enter_player())
time.sleep(4)
print("play:", driver.play())
deadline = time.time() + 200
while time.time() < deadline:
    poll = driver.poll(None)
    if poll.get("question"):
        print("QUESTION SEEN")
        break
    time.sleep(1)
else:
    print("no question within the window; current:", json.dumps(poll)[:300])

info = driver.js(SUMMARY_JS, new_sandbox=False)
print(json.dumps(info, indent=2)[:4500])
driver.screenshot("/data/shots/question.png")
driver.close()
