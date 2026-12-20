"""Headless timing test for a big HypnoMix Studio session:
100 tracks, 2000 regions, 40 plug-ins, 20 automation lanes, 64 cues.

Builds the session via HX.makeMockSession({ big: true }) in mock.js and
exercises Arrangement mounting + canvas draw + scroll, Mixer mount, Session
mount, Device chain (plug-in) rendering, Automation lanes, and fader edits.
Limits are set near ~10x the measured baseline (with a 50 ms floor for fast
operations) to catch 10x regressions without flakiness; each step counts its best of up to 3 runs.
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import _jscheck
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "hypnomix" / "app" / "daw" / "js"

HARNESS = r"""
var print = (typeof print === 'function') ? print : function (s) { console.log(s); };
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
window.innerWidth = 1440;
window.innerHeight = 900;
window.devicePixelRatio = 1;
window.addEventListener = function () {};
window.removeEventListener = function () {};
var innerWidth = 1440;
function setTimeout(f, ms) { return 1; }
function clearTimeout() {}
function requestAnimationFrame(f) { return 1; }
function ResizeObserver(cb) { this.cb = cb; }
ResizeObserver.prototype.observe = function () {};
ResizeObserver.prototype.disconnect = function () {};
var localStorage = { getItem: function () { return null; }, setItem: function () {} };
var performance = (typeof performance !== 'undefined') ? performance : { now: function () { return Date.now(); } };

var drawCalls = 0;
function MockCtx() {
  this.fillStyle = ''; this.strokeStyle = ''; this.lineWidth = 1;
  this.globalAlpha = 1; this.font = ''; this.textBaseline = 'alphabetic'; this.textAlign = 'left';
}
['fillRect', 'strokeRect', 'fillText', 'clearRect', 'beginPath', 'moveTo', 'lineTo', 'stroke', 'fill', 'rect', 'clip', 'save', 'restore', 'setTransform', 'scale', 'arc', 'setLineDash'].forEach(function (m) {
  MockCtx.prototype[m] = function () { drawCalls++; };
});
MockCtx.prototype.measureText = function (s) { return { width: String(s || '').length * 6 }; };

var docL = {};
function El(tag) {
  this.tag = tag; this.nodeType = 1; this.cls = []; this.attrs = {}; this.dataset = {};
  this.kids = []; this.parent = null; this.L = {}; this.tabIndex = -1; this.hidden = false;
  this.clientWidth = 1200; this.clientHeight = 700; this.scrollTop = 0; this.scrollLeft = 0;
  this.width = 1200; this.height = 700; this.isConnected = true;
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
    if (typeof k === 'string' || typeof k === 'number') k = document.createTextNode(k);
    k.parent = this; this.kids.push(k);
  }
};
El.prototype.setAttribute = function (k, v) {
  this.attrs[k] = String(v);
  if (k.indexOf('data-') === 0) {
    var dk = k.slice(5).replace(/-([a-z])/g, function (_, c) { return c.toUpperCase(); });
    this.dataset[dk] = String(v);
  }
};
El.prototype.getAttribute = function (k) { return k in this.attrs ? this.attrs[k] : null; };
El.prototype.removeAttribute = function (k) { delete this.attrs[k]; };
El.prototype.toggleAttribute = function (k, on) { if (on === undefined) on = !(k in this.attrs); if (on) this.attrs[k] = ''; else delete this.attrs[k]; return on; };
El.prototype.addEventListener = function (t, f) { (this.L[t] = this.L[t] || []).push(f); };
El.prototype.getBoundingClientRect = function () { return { left: 0, top: 0, width: this.clientWidth, height: this.clientHeight, right: this.clientWidth, bottom: this.clientHeight }; };
El.prototype.getContext = function () { return this._ctx || (this._ctx = new MockCtx()); };
El.prototype.closest = function () { return null; };
El.prototype.querySelectorAll = function (sel) {
  var out = [];
  function walk(n) {
    if (!n || !n.kids) return;
    for (var i = 0; i < n.kids.length; i++) {
      var k = n.kids[i];
      if (sel === 'button' && k.tag === 'button') out.push(k);
      else if (sel === '[data-hk]' && k.dataset && k.dataset.hk) out.push(k);
      walk(k);
    }
  }
  walk(this);
  return out;
};
El.prototype.querySelector = function (sel) { return this.querySelectorAll(sel)[0] || null; };
El.prototype.contains = function () { return false; };
Object.defineProperty(El.prototype, 'innerHTML', { set: function () { this.kids = []; }, get: function () { return ''; } });
Object.defineProperty(El.prototype, 'textContent', { set: function (v) { this._text = String(v); }, get: function () { return this._text || ''; } });

var document = window.document = {
  activeElement: null, body: new El('body'), documentElement: new El('html'),
  createElement: function (tag) { return new El(tag); },
  createTextNode: function (t) { var n = new El('#text'); n.text = String(t); n.nodeType = 3; return n; },
  addEventListener: function (type, f) { (docL[type] = docL[type] || []).push(f); },
  querySelector: function () { return null; },
  querySelectorAll: function () { return []; }
};
window.getComputedStyle = function () { return { getPropertyValue: function () { return '#888888'; } }; };

var byId = {};
function reg(tag, id) { var el = new El(tag); el.id = id; byId['#' + id] = el; document.body.append(el); return el; }
reg('section', 'viewArrange');
reg('section', 'viewMixer');
reg('section', 'viewSession');
reg('section', 'devices');
reg('span', 'devSub');

var frameFns = [];
var subs = {};
var HX = window.HX = {
  prefs: { get: function () { return null; }, set: function () {} },
  h: function (sel, attrs) {
    var m = sel.match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i), el = document.createElement((m && m[1]) || 'div');
    if (m && m[2]) m[2].replace(/([.#])([\w-]+)/g, function (_, t, n) {
      if (t === '.') el.classList.add(n);
      else { el.id = n; byId['#' + n] = el; }
    });
    if (attrs) for (var k in attrs) {
      var v = attrs[k]; if (v == null || v === false) continue;
      if (k === 'style') { if (typeof v === 'object') for (var sk in v) el.style[sk] = v[sk]; }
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
  $: function (s) { return byId[s] || null; },
  $$: function (s, root) { return root ? root.querySelectorAll(s) : []; },
  css: function () { return '#888888'; },
  fitCanvas: function (cv, w, hgt) { cv.width = w; cv.height = hgt; return cv.getContext('2d'); },
  on: function (ev, f) { (subs[ev] = subs[ev] || []).push(f); },
  emit: function (ev, d) { (subs[ev] || []).forEach(function (f) { f(d); }); },
  onFrame: function (f) { frameFns.push(f); },
  tickFrame: function (t) { frameFns.forEach(function (f) { f(t || 16); }); },
  bindDrag: function () {}, dragY: function () {},
  clamp: function (v, lo, hi) { return Math.max(lo, Math.min(hi, v)); },
  dbToGain: function (db) { return Math.pow(10, db / 20); },
  fmtDb: function (v) { return String(v); }, fmtPan: function () { return 'C'; },
  dbToPos: function (db) { return Math.max(0, Math.min(1, (db + 60) / 66)); },
  posToDb: function (p) { return p * 66 - 60; },
  hash: function (s) { var h = 2166136261; for (var i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return h >>> 0; },
  rng: function (seed) { var x = seed || 1; return function () { x = (x * 1664525 + 1013904223) >>> 0; return x / 4294967296; }; },
  watchVisible: function () {}, unwatchVisible: function () {},
  isVisible: function () { return true; }, drawMeter: function () {}, drawMeterIfChanged: function () {},
  toast: function () {}, log: function () {},
  keyboardFocus: function () { return true; }, modalOpen: function () { return false; },
  editBlocked: function () { return ''; }, confirm: function () { return Promise.resolve(false); },
  deleteTrack: function () {}, selectPress: function () {},
  launch: function () {}, stopTrackClip: function () {}, launchScene: function () {}, cueClear: function () {},
  pos: function () { return 0; }, T: { playing: false },
  peaks: { hold: function () {}, level: function () { return 256; }, TILE: 256, origin: function () { return 0; }, want: function () {}, tile: function () { return null; } },
  mcp: { connected: false, has: function () { return false; } },
  liveEngine: { PALETTE: ['#e06c75', '#98c379', '#61afef'], ref: function (t) { return t.id; }, afterChange: function () {}, touch: function () {} }
};
"""


class TestDawBigSession(unittest.TestCase):
    def test_big_session_100_tracks_2000_regions_timing(self):
        rt = _jscheck.runner()
        if not rt:
            self.skipTest(_jscheck.NO_RUNNER)
        script_names = ("timemap.js", "mock.js", "store.js", "tempogrid.js", "trackview.js", "automation.js", "devices.js", "mixer.js", "clips.js", "arrange.js")
        scripts = "\n".join((JS / name).read_text(encoding="utf-8") for name in script_names)
        body = r"""
        var tBuild0 = performance.now();
        HX.S.session = HX.makeMockSession({ big: true });
        var sess0 = HX.S.session;
        HX.S.scenes = HX.buildScenes(HX.S.session);
        HX.S.ui.trackId = 't1';
        HX.S.ui.view = 'arrange';
        HX.S.ui.zoom = 4;
        HX.emit('session');
        var tBuild1 = performance.now();

        var tArr0 = performance.now();
        HX.mountArrange();
        HX.arrange.dirty = true;
        HX.tickFrame(16);
        var tArr1 = performance.now();

        // Scroll Arrangement down to exercise viewport culling & redraw
        var arrBody = byId['#viewArrange'].kids[1];
        var tScroll0 = performance.now();
        if (arrBody) arrBody.scrollTop = 1400;
        HX.arrange.dirty = true;
        HX.tickFrame(32);
        var tScroll1 = performance.now();

        var tMix0 = performance.now();
        HX.mountMixer();
        var tMix1 = performance.now();

        var tSes0 = performance.now();
        HX.mountSession();
        var tSes1 = performance.now();

        var tDev0 = performance.now();
        HX.mountDevices();
        for (var d = 1; d <= 10; d++) {
          HX.S.ui.trackId = 't' + d;
          HX.renderDevices();
        }
        var tDev1 = performance.now();

        var hist0 = HX.S.history.length;
        var tEdit0 = performance.now();
        for (var k = 0; k < 20; k++) HX.edit({ trackId: 't1', param: 'fader' }, -6 + k * 0.1, 'fader');
        var tEdit1 = performance.now();
        var faderAfter = HX.track('t1').faderDb, editSteps = HX.S.history.length - hist0;

        // the 64 cues reach the Session grid (one named slot each), not only the session's cue list
        var sceneCues = HX.S.scenes.reduce(function (n, sc) {
          return n + sc.slots.filter(function (s) { return s && /^Cue \d+$/.test(s.name); }).length;
        }, 0);

        var sess = sess0;
        var regions = sess.tracks.reduce(function (n, t) { return n + t.clips.length; }, 0);
        var plugins = sess.tracks.reduce(function (n, t) { return n + t.devices.length; }, 0);
        var autoLanes = Object.keys(HX.auto.data).length;
        var nTracks = sess.tracks.length;
        // the cached HX.track lookup never hands out a moved, removed or replaced track
        var trs = sess0.tracks, t7 = trs[7], fresh = Object.assign({}, trs[8]);
        trs[8] = fresh;
        var lookupOk = HX.track(fresh.id) === fresh;
        sess0.tracks = trs.filter(function (t) { return t !== t7; });
        lookupOk = lookupOk && HX.track(t7.id) === undefined && HX.track('t9') === fresh;
        sess0.tracks.reverse();
        lookupOk = lookupOk && HX.track('t1') === sess0.tracks[sess0.tracks.length - 1] && HX.track('r1') === sess0.returns[0] && HX.track('m') === sess0.master;

        print(JSON.stringify({
          tracks: nTracks,
          sceneCues: sceneCues, lookupOk: lookupOk, faderAfter: faderAfter, editSteps: editSteps,
          regions: regions,
          plugins: plugins,
          autoLanes: autoLanes,
          cues: (sess.cues || []).length,
          drawCalls: drawCalls,
          buildMs: +(tBuild1 - tBuild0).toFixed(2),
          arrangeMountDrawMs: +(tArr1 - tArr0).toFixed(2),
          arrangeScrollDrawMs: +(tScroll1 - tScroll0).toFixed(2),
          mountMixerMs: +(tMix1 - tMix0).toFixed(2),
          mountSessionMs: +(tSes1 - tSes0).toFixed(2),
          devicesRender10Ms: +(tDev1 - tDev0).toFixed(2),
          twentyEditsMs: +(tEdit1 - tEdit0).toFixed(2)
        }));
        """
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".js", delete=False) as f:
            f.write(HARNESS + "\n" + scripts + "\n" + body)
            path = Path(f.name)
        # Limits near 10x the measured baseline (Node and JavaScriptCore on a Mac, 2026-11-28:
        # build 4-10, arrange 10-17, scroll 2-5, mixer 5-8, session 6-17, devices 1-2, edits <1 ms),
        # with a 50 ms floor for the fast steps. Each step's time is the best of up to 5 fresh runs:
        # a GC pause or a busy machine slows one run, a real 10x slowdown slows all of them.
        # On CI (CI=true) the limits are doubled: a hosted runner running three test groups at once measured
        # mountMixerMs over 100 in three runs in a row (v1.6.0 tag run) with no code change. A 10x slowdown is still
        # caught on a developer's computer, and a 25x one on CI.
        scale = 2.0 if os.environ.get("CI") == "true" else 1.0
        limits = {k: v * scale for k, v in {
            "buildMs": 100.0, "arrangeMountDrawMs": 200.0, "arrangeScrollDrawMs": 50.0, "mountMixerMs": 100.0,
            "mountSessionMs": 150.0, "devicesRender10Ms": 50.0, "twentyEditsMs": 50.0}.items()}
        best = {}
        try:
            for _ in range(5):
                p = subprocess.run([*rt, str(path)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
                self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
                out = json.loads(p.stdout.strip().splitlines()[-1])
                self.assertEqual(out["tracks"], 100)
                self.assertEqual(out["regions"], 2000)
                self.assertEqual(out["plugins"], 40)
                self.assertEqual(out["autoLanes"], 20)
                self.assertEqual(out["cues"], 64)
                self.assertEqual(out["sceneCues"], 64)
                self.assertTrue(out["lookupOk"])
                self.assertAlmostEqual(out["faderAfter"], -4.1, places=6)
                self.assertEqual(out["editSteps"], 20)  # one undo step per edit
                self.assertGreater(out["drawCalls"], 100)
                for k in limits:
                    best[k] = min(best.get(k, out[k]), out[k])
                if all(best[k] < v for k, v in limits.items()):
                    break
        finally:
            path.unlink(missing_ok=True)
        for k, v in limits.items():
            self.assertLess(best[k], v, k)

if __name__ == "__main__":
    unittest.main()
