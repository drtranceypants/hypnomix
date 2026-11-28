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
window.addEventListener = function () {};
var innerWidth = 1440;
var rejections = [];
if (typeof process !== 'undefined' && process.on) {
  process.on('unhandledRejection', function (r) { rejections.push(String(r)); });
}
function setTimeout(f, ms) { return 1; }
function clearTimeout() {}
function requestAnimationFrame(f) { return 1; }
var performance = { now: function () { return 0; } };
var localStorage = { getItem: function () { return null; }, setItem: function () {} };
function matchMedia() { return { matches: false, addEventListener: function () {} }; }
function getComputedStyle() { return { getPropertyValue: function () { return '#888'; } }; }
function ResizeObserver(cb) { this.observe = function () {}; this.disconnect = function () {}; }
var docL = {};
var document = window.document = {
  activeElement: { tagName: 'BODY' },
  documentElement: { dataset: {} },
  body: null,
  createElement: function (tag) { return new El(tag); },
  createTextNode: function (t) { var n = new El('#text'); n.text = String(t); n.nodeType = 3; return n; },
  addEventListener: function (type, f) { (docL[type] = docL[type] || []).push(f); },
  fire: function (t, e) {
    e = e || {}; e.type = t; e.preventDefault = function () { e.defaultPrevented = true; };
    var halt = false; e.stopImmediatePropagation = function () { halt = true; };
    (docL[t] || []).forEach(function (f) {
      if (!halt) {
        var r = f(e);
        if (r && typeof r.then === 'function') r.catch(function (err) { rejections.push(String(err)); });
      }
    });
    return e;
  }
};
function El(tag) {
  this.tag = tag; this.tagName = String(tag).toUpperCase(); this.nodeType = 1; this.cls = []; this.attrs = {}; this.dataset = {};
  this.kids = []; this.parent = null; this.L = {}; this.tabIndex = -1; this.hidden = false;
  this.clientWidth = 800; this.clientHeight = 400; this.scrollLeft = 0; this.scrollTop = 0;
  this.width = 400; this.height = 120; this.value = '';
  var self = this;
  this.style = { setProperty: function (k, v) { self.style[k] = v; } };
  this.classList = {
    add: function () { for (var i = 0; i < arguments.length; i++) if (self.cls.indexOf(arguments[i]) < 0) self.cls.push(arguments[i]); },
    remove: function () { for (var i = 0; i < arguments.length; i++) { var j = self.cls.indexOf(arguments[i]); if (j >= 0) self.cls.splice(j, 1); } },
    contains: function (c) { return self.cls.indexOf(c) >= 0; },
    toggle: function (c, on) { if (on === undefined) on = !this.contains(c); if (on) this.add(c); else this.remove(c); return on; }
  };
}
El.prototype.getContext = function () {
  var noop = function () {};
  return { save: noop, restore: noop, scale: noop, clearRect: noop, fillRect: noop, strokeRect: noop,
    beginPath: noop, moveTo: noop, lineTo: noop, stroke: noop, fill: noop, closePath: noop, arc: noop,
    fillText: noop, setLineDash: noop, measureText: function () { return { width: 20 }; },
    createLinearGradient: function () { return { addColorStop: noop }; } };
};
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
El.prototype.setAttribute = function (k, v) {
  this.attrs[k] = String(v);
  if (k === 'tabindex') this.tabIndex = +v;
  if (k.indexOf('data-') === 0) {
    var dk = k.slice(5).replace(/-([a-z])/g, function (_, c) { return c.toUpperCase(); });
    this.dataset[dk] = String(v);
  }
};
El.prototype.getAttribute = function (k) { return k in this.attrs ? this.attrs[k] : null; };
El.prototype.addEventListener = function (t, f) { (this.L[t] = this.L[t] || []).push(f); };
El.prototype.getBoundingClientRect = function () { return { left: 100, top: 100, right: 140, bottom: 120, width: 40, height: 20 }; };
El.prototype.fire = function (t, e) {
  e = e || {}; e.target = e.target || this; e.type = t; var stop = false;
  e.stopPropagation = function () { stop = true; };
  e.preventDefault = function () { e.defaultPrevented = true; };
  for (var n = this; n && !stop; n = n.parent) {
    (n.L[t] || []).forEach(function (f) {
      var r = f(e);
      if (r && typeof r.then === 'function') r.catch(function (err) { rejections.push(String(err)); });
    });
  }
  if (!stop) (docL[t] || []).forEach(function (f) {
    var r = f(e);
    if (r && typeof r.then === 'function') r.catch(function (err) { rejections.push(String(err)); });
  });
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
    if (s[0] === '#') return n.id === s.slice(1);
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
Object.defineProperty(El.prototype, 'textContent', {
  set: function (v) { this.kids = [document.createTextNode(v)]; },
  get: function () { return this.kids.map(function (k) { return k.nodeType === 3 ? k.text : k.textContent; }).join(''); }
});
document.body = new El('body');

var viewMixer = new El('section'); viewMixer.id = 'viewMixer'; document.body.append(viewMixer);
var viewSession = new El('section'); viewSession.id = 'viewSession'; document.body.append(viewSession);
var viewArrange = new El('section'); viewArrange.id = 'viewArrange'; document.body.append(viewArrange);
var viewReview = new El('section'); viewReview.id = 'viewReview'; document.body.append(viewReview);
var devicesEl = new El('section'); devicesEl.id = 'devices'; document.body.append(devicesEl);
var helpOverlay = new El('div'); helpOverlay.id = 'helpOverlay'; helpOverlay.hidden = true; document.body.append(helpOverlay);
var reviewBadge = new El('span'); reviewBadge.id = 'reviewBadge'; document.body.append(reviewBadge);

var subs = {}, errors = [], toasts = [];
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
    if (s === '#viewArrange') return viewArrange;
    if (s === '#viewReview') return viewReview;
    if (s === '#devices') return devicesEl;
    if (s === '#helpOverlay') return helpOverlay;
    if (s === '#reviewBadge') return reviewBadge;
    return document.body.querySelector(s);
  },
  $$: function (s, r) { return (r || document.body).querySelectorAll(s); },
  on: function (ev, f) { (subs[ev] = subs[ev] || []).push(f); },
  emit: function (ev, d) { (subs[ev] || []).forEach(function (f) { f(d); }); },
  onEnd: function () {},
  onFrame: function () {},
  bindDrag: function () {},
  dragY: function () {},
  clamp: function (v, a, b) { return Math.max(a, Math.min(b, v)); },
  css: function () { return '#888'; },
  fmtDb: function (v) { return String(v); },
  fmtPan: function () { return 'C'; },
  dbToPos: function () { return 0.5; },
  posToDb: function () { return 0; },
  bbtStr: function (b) { return '1.1.1'; },
  watchVisible: function () {},
  toast: function (m) { toasts.push(String(m)); },
  log: function () {},
  keyboardFocus: function () { return true; },
  modalOpen: function () { return false; },
  noEngineScreen: function () { return false; },
  editBlocked: function () { return ''; },
  confirm: function () { return Promise.resolve(false); },
  deleteTrack: function () {},
  selectPress: function () {},
  launch: function () {},
  stopTrackClip: function () {},
  launchScene: function () {},
  cueClear: function () {},
  setView: function (v) { HX.S.ui.view = v; HX.emit('view', v); },
  locate: function () {},
  play: function () {},
  pos: function () { return 0; },
  T: { playing: false },
  peaks: { hold: function () {} },
  describeOp: function (o) { return { tool: 'mock', args: o }; },
  makeFindings: function () { return []; },
  mcp: { connected: false, has: function () { return false; }, call: function () { return Promise.resolve({}); } },
  api: { inApp: false, get: function () { return Promise.resolve({}); }, post: function () { return Promise.resolve({}); } },
  liveEngine: { PALETTE: ['#e06c75', '#98c379', '#61afef'], ref: function (t) { return t.id; }, afterChange: function () {}, removePlugin: function () {} }
};
"""


def _run_js(body, script_names=("store.js", "mixer.js", "clips.js")):
    rt = _jscheck.runner()
    if not rt:
        raise unittest.SkipTest(_jscheck.NO_RUNNER)
    scripts = "\n".join((JS / name).read_text(encoding="utf-8") for name in script_names)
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
        self.assertIn("On the demo song a removed device cannot be put back, and a message says so.", wiki)
        self.assertIn("On the demo song <b>Rescan</b> asks first as well, also while findings are on screen.", wiki)
        self.assertIn("On the demo song a removed device leaves the page only", app_md)
        self.assertIn("**Rescan** with findings on screen asks **Save and scan** first", app_md)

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

    def test_click_every_button_in_arrange_and_devices(self):
        out = _run_js(r"""
        function trk(id, name, color) {
          return {
            id: id, name: name, kind: 'audio', color: color, real: false, faderDb: -3, pan: 0,
            mute: false, solo: false, recArm: false, sends: [],
            devices: [{ name: 'EQ', kind: 'eq', on: true, real: false, params: [{ name: 'Gain', v: 0, min: -12, max: 12, unit: 'dB' }] }],
            clips: [{ id: 'c1', name: 'Loop', start: 0, len: 4, bar: 1, bars: 4, muted: false }]
          };
        }
        HX.S.session = {
          name: 'Demo', tempo: 120, timeSig: [4, 4], lengthBeats: 32,
          tracks: [trk('t1', 'Drums', '#e06c75'), trk('t2', 'Bass', '#98c379')],
          returns: [],
          master: trk('m', 'Master', '#61afef')
        };
        HX.S.session.master.isMaster = true;
        HX.S.ui.trackId = 't1';
        HX.S.ui.bottom = 'devices';
        HX.mountArrange();
        HX.mountDevices();
        var clicked = 0;
        var buttons = viewArrange.querySelectorAll('button').concat(devicesEl.querySelectorAll('button'));
        buttons.forEach(function (b) {
          try { b.click(); clicked++; } catch (e) { errors.push(String(e)); }
        });
        Promise.resolve().then(function () {
          print(JSON.stringify({ clicked: clicked, errors: errors, rejections: rejections }));
        });
        """, script_names=("store.js", "arrange.js", "devices.js"))
        self.assertGreater(out["clicked"], 0)
        self.assertEqual(out["errors"], [])
        self.assertEqual(out["rejections"], [])

    def test_review_rescan_with_findings_shows_confirm_and_buttons_work(self):
        out = _run_js(r"""
        function trk(id, name, color) {
          return { id: id, name: name, kind: 'audio', color: color, real: false, faderDb: -3, pan: 0, mute: false, solo: false, recArm: false, sends: [], devices: [], clips: [] };
        }
        HX.S.session = {
          name: 'Demo', tempo: 120, timeSig: [4, 4], lengthBeats: 32,
          tracks: [trk('t1', 'Lead', '#e06c75')],
          returns: [],
          master: trk('m', 'Master', '#61afef')
        };
        HX.S.session.master.isMaster = true;
        HX.S.ui.view = 'review';
        HX.S.scanned = true;
        HX.S.findings = [{
          id: 'f1', title: 'Vocal quiet', kind: 'level', sev: 'med', track: 't1', at: 8,
          detail: 'Too quiet', status: 'open', ab: 'A', orig: 2,
          fix: { label: 'Raise fader', tool: 'fader', amount: 2, min: -6, max: 6, step: 0.5, unit: 'dB' }
        }];
        HX.mountReview();
        var rescanBtn = viewReview.querySelectorAll('button').filter(function (b) { return b.textContent.indexOf('Rescan') >= 0; })[0];
        rescanBtn.click();
        var conf1 = viewReview.querySelector('.rv-confirm');
        var confText = conf1 ? conf1.textContent : '';
        var cancelBtn = conf1 ? conf1.querySelectorAll('button').filter(function (b) { return b.textContent.indexOf('Cancel') >= 0; })[0] : null;
        if (cancelBtn) cancelBtn.click();
        var confAfterCancel = !!viewReview.querySelector('.rv-confirm');
        var clicked = 0;
        viewReview.querySelectorAll('button').forEach(function (b) {
          if (b.getAttribute('disabled') !== null) return;
          try { b.click(); clicked++; } catch (e) { errors.push(String(e)); }
        });
        Promise.resolve().then(function () {
          print(JSON.stringify({
            hasConfirm: !!conf1,
            confText: confText,
            confAfterCancel: confAfterCancel,
            clicked: clicked,
            errors: errors,
            rejections: rejections
          }));
        });
        """, script_names=("store.js", "review.js"))
        self.assertTrue(out["hasConfirm"])
        self.assertIn("Save and scan", out["confText"])
        self.assertFalse(out["confAfterCancel"])
        self.assertGreater(out["clicked"], 0)
        self.assertEqual(out["errors"], [])
        self.assertEqual(out["rejections"], [])

    def test_demo_device_remove_toasts_cannot_undo(self):
        out = _run_js(r"""
        var dev = { name: 'Demo EQ', real: false };
        var t = { id: 't1', name: 'Lead', real: false, devices: [dev], clips: [], sends: [] };
        HX.S.session = { name: 'Demo', tempo: 120, timeSig: [4, 4], tracks: [t], returns: [], master: { id: 'm', name: 'Master', isMaster: true, devices: [], clips: [], sends: [] } };
        HX.liveEngine.removePlugin(t, dev).then(function () {
          print(JSON.stringify({ remaining: t.devices.length, toasts: toasts, rejections: rejections }));
        });
        """, script_names=("store.js", "live.js"))
        self.assertEqual(out["remaining"], 0)
        self.assertTrue(any("cannot be undone" in m for m in out["toasts"]), out["toasts"])
        self.assertEqual(out["rejections"], [])

    def test_topbar_and_shortcut_keys(self):
        out = _run_js(r"""
        function trk(id, name, color) {
          return { id: id, name: name, kind: 'audio', color: color, real: false, faderDb: -3, pan: 0, mute: false, solo: false, recArm: false, sends: [], devices: [], clips: [] };
        }
        HX.S.session = {
          name: 'Demo', tempo: 120, timeSig: [4, 4], lengthBeats: 32,
          tracks: [trk('t1', 'Drums', '#e06c75'), trk('t2', 'Bass', '#98c379')],
          returns: [],
          master: trk('m', 'Master', '#61afef')
        };
        HX.S.session.master.isMaster = true;
        HX.S.ui.trackId = 't1';
        HX.S.ui.view = 'arrange';
        HX.mountArrange();
        HX.mountMixer();
        HX.mountSession();
        HX.mountReview();
        var keys = [
          { key: ' ' }, { key: 'Home' }, { key: 'ArrowLeft' }, { key: 'ArrowRight' },
          { key: 'ArrowUp' }, { key: 'ArrowDown' }, { key: 'l' }, { key: 'k' },
          { key: 'z' }, { key: 'f' }, { key: '+' }, { key: '-' }, { key: 'm' }, { key: 's' },
          { key: '?' }, { key: 'Escape' },
          { key: '1', metaKey: true }, { key: '2', metaKey: true }, { key: '3', metaKey: true }, { key: '4', metaKey: true }
        ];
        keys.forEach(function (ev) {
          try { document.fire('keydown', ev); } catch (e) { errors.push(ev.key + ': ' + String(e)); }
        });
        Promise.resolve().then(function () {
          print(JSON.stringify({ keysFired: keys.length, errors: errors, rejections: rejections }));
        });
        """, script_names=("store.js", "arrange.js", "mixer.js", "clips.js", "review.js"))
        self.assertEqual(out["keysFired"], 20)
        self.assertEqual(out["errors"], [])
        self.assertEqual(out["rejections"], [])


if __name__ == "__main__":
    unittest.main()
