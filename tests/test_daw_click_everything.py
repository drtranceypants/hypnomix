"""Headless click-everything check for the HypnoMix Studio page.

Loads the DAW view's scripts in Node.js or JavaScriptCore against a minimal DOM stand-in
(the same pattern as tests/test_daw_keys.py), renders the Mixer and Session views, fires
every button's click handler and verifies no uncaught error is thrown. Also pins the
Mixer colour popover fixes (Escape closes it, view switch closes it, swatches have aria-label).
"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import _jscheck

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "hypnomix" / "app" / "daw" / "js"

HARNESS = r"""
var print = (typeof print === 'function') ? print : function (s) { console.log(s); };
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
window.innerWidth = 1440;
window.innerHeight = 900;
var innerWidth = 1440;
function setTimeout(f, ms) { return 1; }
function clearTimeout() {}
var performance = { now: function () { return 0; } };
var docL = {};
var document = window.document = {
  activeElement: null,
  body: null,
  createElement: function (tag) { return new El(tag); },
  createTextNode: function (t) { var n = new El('#text'); n.text = String(t); n.nodeType = 3; return n; },
  addEventListener: function (type, f) { (docL[type] = docL[type] || []).push(f); },
  fire: function (t, e) {
    e = e || {}; e.type = t; e.preventDefault = function () { e.defaultPrevented = true; };
    var halt = false; e.stopImmediatePropagation = function () { halt = true; };
    (docL[t] || []).forEach(function (f) { if (!halt) f(e); });
    return e;
  }
};
function El(tag) {
  this.tag = tag; this.nodeType = 1; this.cls = []; this.attrs = {}; this.dataset = {};
  this.kids = []; this.parent = null; this.L = {}; this.tabIndex = -1; this.hidden = false;
  var self = this;
  this.style = { setProperty: function (k, v) { self.style[k] = v; } };
  this.classList = {
    add: function () { for (var i = 0; i < arguments.length; i++) if (self.cls.indexOf(arguments[i]) < 0) self.cls.push(arguments[i]); },
    remove: function () { for (var i = 0; i < arguments.length; i++) { var j = self.cls.indexOf(arguments[i]); if (j >= 0) self.cls.splice(j, 1); } },
    contains: function (c) { return self.cls.indexOf(c) >= 0; },
    toggle: function (c, on) { if (on === undefined) on = !this.contains(c); if (on) this.add(c); else this.remove(c); return on; }
  };
}
El.prototype.append = function () {
  for (var i = 0; i < arguments.length; i++) {
    var k = arguments[i]; if (k == null) continue;
    if (typeof k === 'string') k = document.createTextNode(k);
    k.parent = this; this.kids.push(k);
  }
};
El.prototype.remove = function () {
  if (this.parent) {
    var i = this.parent.kids.indexOf(this);
    if (i >= 0) this.parent.kids.splice(i, 1);
    this.parent = null;
  }
};
El.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v); if (k === 'tabindex') this.tabIndex = +v; };
El.prototype.getAttribute = function (k) { return k in this.attrs ? this.attrs[k] : null; };
El.prototype.addEventListener = function (t, f) { (this.L[t] = this.L[t] || []).push(f); };
El.prototype.getBoundingClientRect = function () { return { left: 100, top: 100, right: 140, bottom: 120, width: 40, height: 20 }; };
El.prototype.fire = function (t, e) {
  e = e || {}; e.target = e.target || this; e.type = t; var stop = false;
  e.stopPropagation = function () { stop = true; };
  e.preventDefault = function () { e.defaultPrevented = true; };
  for (var n = this; n && !stop; n = n.parent) (n.L[t] || []).forEach(function (f) { f(e); });
  if (!stop) (docL[t] || []).forEach(function (f) { f(e); });
  return e;
};
El.prototype.click = function () { this.fire('click', {}); };
El.prototype.focus = function () { document.activeElement = this; this.fire('focusin', {}); };
El.prototype.scrollIntoView = function () {};
El.prototype.contains = function (n) { for (; n; n = n.parent) if (n === this) return true; return false; };
function matches(n, sel) {
  return sel.split(',').some(function (s) {
    s = s.trim();
    if (s[0] === '.') return n.cls.indexOf(s.slice(1)) >= 0;
    return n.tag === s;
  });
}
El.prototype.closest = function (sel) { for (var n = this; n; n = n.parent) if (n.nodeType === 1 && matches(n, sel)) return n; return null; };
El.prototype.all = function (f, out) {
  out = out || [];
  this.kids.forEach(function (k) { if (k.nodeType === 1) { if (f(k)) out.push(k); k.all(f, out); } });
  return out;
};
El.prototype.querySelectorAll = function (sel) { return this.all(function (k) { return matches(k, sel); }); };
El.prototype.querySelector = function (sel) { return this.all(function (k) { return matches(k, sel); })[0] || null; };
Object.defineProperty(El.prototype, 'innerHTML', { set: function () { this.kids = []; }, get: function () { return ''; } });
Object.defineProperty(El.prototype, 'lastChild', { get: function () { return this.kids[this.kids.length - 1] || null; } });
document.body = new El('body');

var viewMixer = new El('section'); viewMixer.id = 'viewMixer'; document.body.append(viewMixer);
var viewSession = new El('section'); viewSession.id = 'viewSession'; document.body.append(viewSession);

var subs = {}, errors = [];
var HX = window.HX = {
  h: function (sel, attrs) {
    var m = sel.match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i), el = document.createElement((m && m[1]) || 'div');
    if (m && m[2]) m[2].replace(/([.#])([\w-]+)/g, function (_, t, n) { if (t === '.') el.classList.add(n); else el.id = n; });
    if (attrs) for (var k in attrs) {
      var v = attrs[k]; if (v == null || v === false) continue;
      if (k === 'style') continue;
      else if (k === 'class') String(v).split(/\s+/).forEach(function (c) { if (c) el.classList.add(c); });
      else if (k.indexOf('on') === 0) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? '' : v);
    }
    for (var i = 2; i < arguments.length; i++) {
      var a = [].concat(arguments[i]);
      a.forEach(function (x) { if (x != null && x !== false) el.append(x); });
    }
    return el;
  },
  $: function (s) {
    if (s === '#viewMixer') return viewMixer;
    if (s === '#viewSession') return viewSession;
    return null;
  },
  $$: function (s, r) { return r ? r.querySelectorAll(s) : []; },
  on: function (ev, f) { (subs[ev] = subs[ev] || []).push(f); },
  emit: function (ev, d) { (subs[ev] || []).forEach(function (f) { f(d); }); },
  onFrame: function () {},
  bindDrag: function () {},
  dragY: function () {},
  fmtDb: function (v) { return String(v); },
  fmtPan: function () { return 'C'; },
  dbToPos: function () { return 0.5; },
  posToDb: function () { return 0; },
  watchVisible: function () {},
  toast: function () {},
  log: function () {},
  keyboardFocus: function () { return true; },
  modalOpen: function () { return false; },
  editBlocked: function () { return ''; },
  confirm: function () { return Promise.resolve(false); },
  deleteTrack: function () {},
  selectPress: function () {},
  launch: function () {},
  stopTrackClip: function () {},
  launchScene: function () {},
  cueClear: function () {},
  mcp: { connected: false, has: function () { return false; } },
  liveEngine: { PALETTE: ['#e06c75', '#98c379', '#61afef'], ref: function (t) { return t.id; }, afterChange: function () {} }
};
"""


def _run_js(body):
    rt = _jscheck.runner()
    if not rt:
        raise unittest.SkipTest(_jscheck.NO_RUNNER)
    scripts = "\n".join((JS / name).read_text(encoding="utf-8") for name in ("store.js", "mixer.js", "clips.js"))
    code = HARNESS + "\n" + scripts + "\n" + body
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(code)
        path = Path(f.name)
    try:
        p = subprocess.run([*rt, str(path)], capture_output=True, text=True, timeout=15)
    finally:
        path.unlink(missing_ok=True)
    if p.returncode != 0:
        raise AssertionError(f"JS failed ({p.returncode}):\n{p.stderr}\n{p.stdout}")
    return json.loads(p.stdout.strip().splitlines()[-1])


class TestDawClickEverything(unittest.TestCase):
    def test_wiki_and_app_md_say_escape_closes_the_swatches(self):
        wiki = (ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html").read_text(encoding="utf-8")
        app_md = (ROOT / "docs" / "APP.md").read_text(encoding="utf-8")
        self.assertIn("Escape or switching view closes the swatches", wiki)
        self.assertIn("the swatches close on Escape", app_md)

    def test_click_every_button_in_mixer_and_session(self):
        out = _run_js(r"""
        function trk(id, name, color) {
          return { id: id, name: name, kind: 'audio', color: color, real: true, faderDb: -3, pan: 0, mute: false, solo: false, recArm: false, sends: [], devices: [], clips: [{ name: 'Loop', bar: 1, bars: 4 }] };
        }
        HX.S.session = {
          name: 'Demo', tempo: 120, timeSig: [4, 4],
          tracks: [trk('t1', 'Drums', '#e06c75'), trk('t2', 'Bass', '#98c379')],
          returns: [trk('r1', 'Verb', '#61afef')],
          master: trk('m', 'Master', '#61afef')
        };
        HX.S.session.returns[0].isReturn = true;
        HX.S.session.master.isMaster = true;
        HX.mountMixer();
        HX.mountSession();
        var buttons = document.body.querySelectorAll('button');
        var clicked = 0;
        buttons.forEach(function (b) {
          try { b.click(); clicked++; } catch (e) { errors.push(String(e)); }
        });
        print(JSON.stringify({ clicked: clicked, errors: errors }));
        """)
        self.assertGreater(out["clicked"], 0)
        self.assertEqual(out["errors"], [])

    def test_mixer_colour_popover_escape_and_view_switch(self):
        out = _run_js(r"""
        function trk(id, name, color) {
          return { id: id, name: name, kind: 'audio', color: color, real: true, faderDb: -3, pan: 0, mute: false, solo: false, recArm: false, sends: [], devices: [], clips: [] };
        }
        HX.S.session = {
          name: 'Demo', tempo: 120, timeSig: [4, 4],
          tracks: [trk('t1', 'Drums', '#e06c75')],
          returns: [],
          master: trk('m', 'Master', '#61afef')
        };
        HX.S.session.master.isMaster = true;
        HX.mountMixer();
        var chip = viewMixer.querySelector('.chip');
        var later = 0; document.addEventListener('keydown', function (e) { if (e.key === 'Escape') later++; });   // app.js's Escape (cancel the newest Assistant card) comes after mixer.js
        chip.click();
        var pop1 = document.body.querySelector('.hx-swatches');
        var swatches = pop1 ? pop1.querySelectorAll('button') : [];
        var labels = swatches.map(function (b) { return b.getAttribute('aria-label'); });
        document.fire('keydown', { key: 'Escape' });
        var afterEsc = !!document.body.querySelector('.hx-swatches');
        var escWentOn = later;
        document.fire('keydown', { key: 'Escape' });
        var escNoPop = later;
        chip.click();
        var reopened = !!document.body.querySelector('.hx-swatches');
        HX.emit('view', 'review');
        var afterView = !!document.body.querySelector('.hx-swatches');
        print(JSON.stringify({ opened: !!pop1, labels: labels, afterEsc: afterEsc, escWentOn: escWentOn, escNoPop: escNoPop, reopened: reopened, afterView: afterView }));
        """)
        self.assertTrue(out["opened"])
        self.assertEqual(out["labels"], ["Colour #e06c75", "Colour #98c379", "Colour #61afef"])
        self.assertFalse(out["afterEsc"])
        self.assertEqual(out["escWentOn"], 0)      # the Escape that closed the swatches did not also cancel an Assistant card
        self.assertEqual(out["escNoPop"], 1)       # with the swatches shut, Escape reaches the page's own handler again
        self.assertTrue(out["reopened"])
        self.assertFalse(out["afterView"])


if __name__ == "__main__":
    unittest.main()
