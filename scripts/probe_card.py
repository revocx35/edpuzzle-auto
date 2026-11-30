"""Dump the live question card: option nodes, their ancestors, and the buttons.

Run while the card is on screen (the failed job leaves it paused there).
"""
import json
import sys

sys.path.insert(0, "/app")
from app.driver import Driver  # noqa: E402

DUMP_JS = """
function attrs(el, depth) {
  var out = [];
  var node = el;
  for (var i = 0; i < depth && node; i += 1) {
    out.push({
      tag: node.tagName,
      cls: String(node.className || '').slice(0, 120),
      role: node.getAttribute && node.getAttribute('role'),
      ariaChecked: node.getAttribute && node.getAttribute('aria-checked'),
      ariaPressed: node.getAttribute && node.getAttribute('aria-pressed'),
      ariaSelected: node.getAttribute && node.getAttribute('aria-selected'),
      dataState: node.getAttribute && node.getAttribute('data-state'),
      inputChecked: (function () {
        var i2 = node.querySelector && node.querySelector('input');
        return i2 ? i2.checked : null;
      })(),
      text: String(node.innerText || node.textContent || '').trim().slice(0, 90)
    });
    node = node.parentElement;
  }
  return out;
}
var d = __EA__.poll(null);
var draft = __EA__.draft;
var out = { question: d.question, selected: d.selected, submit: d.submit, advance: d.advance };
if (draft && draft.options) {
  out.options = draft.options.map(function (o) {
    if (!o.el) return { text: o.text, el: null };
    return {
      text: o.text,
      connected: o.el.isConnected,
      html: (o.el.outerHTML || '').slice(0, 500),
      chain: attrs(o.el.parentElement, 4)
    };
  });
}
// every button inside the card, with its disabled state
out.buttons = [];
var scope = draft && draft.el ? draft.el.parentElement : document.body;
var btns = scope ? scope.querySelectorAll('button,[role="button"]') : [];
for (var i = 0; i < btns.length && i < 12; i += 1) {
  out.buttons.push({
    text: String(btns[i].innerText || '').trim().slice(0, 40),
    disabled: btns[i].disabled === true,
    ariaDisabled: btns[i].getAttribute('aria-disabled'),
    cls: String(btns[i].className || '').slice(0, 80)
  });
}
return out;
"""

driver = Driver()
driver.connect(attempts=6, delay=1)
driver.ensure_bridge()
info = driver.js(DUMP_JS, new_sandbox=False)
print(json.dumps(info, indent=2)[:6000])
driver.screenshot("/data/shots/card.png")
driver.close()
