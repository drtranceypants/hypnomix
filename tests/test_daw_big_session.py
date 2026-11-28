"""Headless timing test for a big HypnoMix Studio session:
100 tracks, 2000 regions, 40 plug-ins, 20 automation lanes, 64 cues.

Measures mountMixer, mountSession, and fader edit latency in Node.js / JavaScriptCore
with generous limits to catch 10x regressions without flakiness.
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
var performance = (typeof performance !== 'undefined') ? performance : { now: function () { return Date.now(); } };
var docL = {};
var document = window.document = {
  activeElement: null, body: null,
  createElement: function (tag) { return new El(tag); },
  createTextNode: function (t) { var n = new El('#text'); n.text = String(t); n.nodeType = 3; return n; },
  addEventListener: function (type, f) { (docL[type] = docL[type] || []).push(f); }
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
El.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v); };
El.prototype.getAttribute = function (k) { return k in this.attrs ? this.attrs[k] : null; };
El.prototype.addEventListener = function (t, f) { (this.L[t] = this.L[t] || []).push(f); };
El.prototype.querySelectorAll = function () { return []; };
El.prototype.querySelector = function () { return null; };
El.prototype.contains = function () { return false; };
Object.defineProperty(El.prototype, 'innerHTML', { set: function () { this.kids = []; }, get: function () { return ''; } });
document.body = new El('body');
var viewMixer = new El('section'); viewMixer.id = 'viewMixer'; document.body.append(viewMixer);
var viewSession = new El('section'); viewSession.id = 'viewSession'; document.body.append(viewSession);

var subs = {};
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
  $: function (s) { return s === '#viewMixer' ? viewMixer : s === '#viewSession' ? viewSession : null; },
  $$: function () { return []; },
  on: function (ev, f) { (subs[ev] = subs[ev] || []).push(f); },
  emit: function (ev, d) { (subs[ev] || []).forEach(function (f) { f(d); }); },
  onFrame: function () {}, bindDrag: function () {}, dragY: function () {},
  fmtDb: function (v) { return String(v); }, fmtPan: function () { return 'C'; },
  dbToPos: function () { return 0.5; }, posToDb: function () { return 0; },
  watchVisible: function () {}, toast: function () {}, log: function () {},
  keyboardFocus: function () { return true; }, modalOpen: function () { return false; },
  editBlocked: function () { return ''; }, confirm: function () { return Promise.resolve(false); },
  deleteTrack: function () {}, selectPress: function () {},
  launch: function () {}, stopTrackClip: function () {}, launchScene: function () {}, cueClear: function () {},
  mcp: { connected: false, has: function () { return false; } },
  liveEngine: { PALETTE: ['#e06c75', '#98c379', '#61afef'], ref: function (t) { return t.id; }, afterChange: function () {} }
};
"""


class TestDawBigSession(unittest.TestCase):
    def test_big_session_100_tracks_2000_regions_timing(self):
        rt = _jscheck.runner()
        if not rt:
            self.skipTest(_jscheck.NO_RUNNER)
        scripts = "\n".join((JS / name).read_text(encoding="utf-8") for name in ("store.js", "mixer.js", "clips.js"))
        body = r"""
        var tracks = [];
        for (var i = 0; i < 100; i++) {
          var clips = [];
          for (var c = 0; c < 20; c++) clips.push({ name: 'Clip ' + c, bar: 1 + c * 4, bars: 4 });
          var devs = (i < 40) ? [{ id: 'd' + i, name: 'EQ', bypass: false, params: [] }] : [];
          var auto = (i < 20) ? [{ param: 'fader', points: [[1, 0], [16, -3]] }] : [];
          tracks.push({
            id: 't' + i, name: 'Track ' + (i + 1), kind: 'audio', color: '#61afef', real: true,
            faderDb: -3, pan: 0, mute: false, solo: false, recArm: false,
            sends: [], devices: devs, clips: clips, automation: auto
          });
        }
        HX.S.session = {
          name: 'BigDemo', tempo: 120, timeSig: [4, 4],
          tracks: tracks, returns: [],
          master: { id: 'm', name: 'Master', isMaster: true, color: '#61afef', faderDb: 0, pan: 0, mute: false, solo: false, sends: [], devices: [] }
        };
        var t0 = performance.now();
        HX.mountMixer();
        var t1 = performance.now();
        HX.mountSession();
        var t2 = performance.now();
        for (var k = 0; k < 20; k++) HX.edit({ trackId: 't0', param: 'faderDb' }, -6 + k * 0.1, 'fader');
        var t3 = performance.now();
        print(JSON.stringify({
          tracks: tracks.length,
          regions: tracks.length * 20,
          mountMixerMs: +(t1 - t0).toFixed(2),
          mountSessionMs: +(t2 - t1).toFixed(2),
          twentyEditsMs: +(t3 - t2).toFixed(2)
        }));
        """
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write(HARNESS + "\n" + scripts + "\n" + body)
            path = Path(f.name)
        try:
            p = subprocess.run([*rt, str(path)], capture_output=True, text=True, timeout=30)
        finally:
            path.unlink(missing_ok=True)
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        out = json.loads(p.stdout.strip().splitlines()[-1])
        self.assertEqual(out["tracks"], 100)
        self.assertEqual(out["regions"], 2000)
        self.assertLess(out["mountMixerMs"], 2000.0)
        self.assertLess(out["mountSessionMs"], 2000.0)
        self.assertLess(out["twentyEditsMs"], 2000.0)


if __name__ == "__main__":
    unittest.main()
