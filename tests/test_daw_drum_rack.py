"""16-Pad Drum Rack UI tests (js/drum_rack.js, js/devices.js, index.html, app.css)."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

DAW = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"

STANDINS = r"""
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
function El(tag) {
  this.tagName = tag; this.kids = []; this.attrs = {}; this.dataset = {}; this.ev = {}; this.textContent = '';
  this.style = { _props: {}, setProperty: function (k, v) { this._props[k] = String(v); } };
  this._rect = { top: 0, height: 100, left: 0, width: 68 };
  var cls = {};
  this.classList = {
    add: function (n) { cls[n] = 1; },
    remove: function (n) { delete cls[n]; },
    toggle: function (n, on) { if (on) cls[n] = 1; else delete cls[n]; },
    contains: function (n) { return !!cls[n]; },
  };
}
El.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v); };
El.prototype.getAttribute = function (k) { return this.attrs[k]; };
El.prototype.getBoundingClientRect = function () { return this._rect; };
El.prototype.append = function () {
  for (var i = 0; i < arguments.length; i++) {
    var k = arguments[i];
    if (Array.isArray(k)) { for (var j = 0; j < k.length; j++) this.append(k[j]); continue; }
    if (k == null) continue;
    this.kids.push(k);
  }
};
El.prototype.addEventListener = function (n, f) { this.ev[n] = f; };
var CALLS = [];
var LOGS = [];
var DIRTY = false;
var HX = window.HX = {
  mcp: {
    connected: false,
    tools: [],
    has: function (name) { return this.tools.indexOf(name) >= 0; },
    call: function (name, args, opts) { CALLS.push([name, args, opts || {}]); return Promise.resolve({ ok: true }); },
  },
  log: function (src, msg) { LOGS.push([src, msg]); },
  edit: function () { DIRTY = true; },
  commit: function () { DIRTY = true; },
  markDirty: function () { DIRTY = true; },
};
HX.h = function (sel, attrs) {
  var m = sel.match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i), el = new El((m && m[1]) || 'div');
  if (m && m[2]) m[2].replace(/([.#])([\w-]+)/g, function (_, t, n) { if (t === '.') el.classList.add(n); else el.id = n; });
  for (var k in (attrs || {})) {
    var v = attrs[k]; if (v == null || v === false) continue;
    if (k === 'text') el.textContent = v;
    else if (k === 'onclick') el.ev.click = v;
    else if (k === 'style') el.style = v;
    else el.setAttribute(k, v);
  }
  var kids = Array.prototype.slice.call(arguments, 2);
  for (var i = 0; i < kids.length; i++) el.append(kids[i]);
  return el;
};
function findAll(root, pred, out) {
  out = out || [];
  if (!root || typeof root !== 'object') return out;
  if (pred(root)) out.push(root);
  var kids = root.kids || [];
  for (var i = 0; i < kids.length; i++) findAll(kids[i], pred, out);
  return out;
}
"""


def run_js(case, body):
    from tests import _jscheck
    cmd = _jscheck.need_runner(case)
    src = STANDINS + (DAW / "js" / "drum_rack.js").read_text(encoding="utf-8") + "\n" + body
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class DrumRackUITests(unittest.TestCase):
    def test_index_and_css_wire_drum_rack(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        self.assertIn('src="js/drum_rack.js"', html)
        self.assertLess(html.index('src="js/drum_rack.js"'), html.index('src="js/devices.js"'))
        css = (DAW / "css" / "app.css").read_text(encoding="utf-8")
        for sel in (".drum-rack", ".dr-grid", ".dr-pad", ".dr-pad.hit", ".dr-m.on", ".dr-s.on"):
            self.assertIn(sel, css)

    def test_gm_16_pad_map_and_grid_order(self):
        r = run_js(self, r"""
var dr = HX.drumRack;
var byNote = {};
dr.GM_PADS.forEach(function (p) { byNote[p.note] = p; });
console.log(JSON.stringify({
  count: dr.GM_PADS.length,
  gridLen: dr.GRID_ORDER.length,
  topRow: dr.GRID_ORDER.slice(0, 4),
  bottomRow: dr.GRID_ORDER.slice(12, 16),
  kick: byNote[36],
  snare: byNote[38],
  closedHat: byNote[42],
  ride: byNote[51],
}));
""")
        self.assertEqual(r["count"], 16)
        self.assertEqual(r["gridLen"], 16)
        self.assertEqual(r["topRow"], [48, 49, 50, 51])
        self.assertEqual(r["bottomRow"], [36, 37, 38, 39])
        self.assertEqual(r["kick"], {"note": 36, "label": "C1", "name": "Kick"})
        self.assertEqual(r["snare"], {"note": 38, "label": "D1", "name": "Snare"})
        self.assertEqual(r["closedHat"], {"note": 42, "label": "F#1", "name": "Closed Hat"})
        self.assertEqual(r["ride"], {"note": 51, "label": "D#2", "name": "Ride"})

    def test_drum_track_and_device_detection(self):
        r = run_js(self, r"""
var dr = HX.drumRack;
console.log(JSON.stringify({
  fluidsynth: dr.isDrumDevice({ name: 'ACE Fluid Synth', uid: 'urn:ardour:a-fluidsynth' }),
  hxSampler: dr.isDrumDevice({ name: 'hx-sampler', uid: 'urn:hypnomix:hx-sampler' }),
  eq: dr.isDrumDevice({ name: 'ACE EQ', uid: 'urn:ardour:a-eq' }),
  midiFluid: dr.isDrumTrack({ id: 't1', kind: 'midi', name: 'Synth', devices: [{ name: 'a-fluidsynth' }] }),
  midiDrums: dr.isDrumTrack({ id: 't2', kind: 'midi', name: 'Drums', devices: [] }),
  audioDrums: dr.isDrumTrack({ id: 't3', kind: 'audio', name: 'Drums', devices: [] }),
  midiPiano: dr.isDrumTrack({ id: 't4', kind: 'midi', name: 'Piano', devices: [] }),
}));
""")
        self.assertTrue(r["fluidsynth"])
        self.assertTrue(r["hxSampler"])
        self.assertFalse(r["eq"])
        self.assertTrue(r["midiFluid"])
        self.assertTrue(r["midiDrums"])
        self.assertFalse(r["audioDrums"])
        self.assertFalse(r["midiPiano"])

    def test_velocity_sensitive_click_and_mcp_preview_not_dirty(self):
        r = run_js(self, r"""
HX.mcp.connected = true;
HX.mcp.tools = ['midi_note_preview'];
var track = { id: 't-drums', kind: 'midi', name: 'Drums', devices: [{ name: 'hx-sampler' }] };
var grid = HX.drumRack.buildGrid(track);
var pads = findAll(grid, function (el) { return el.classList.contains('dr-pad'); });
var kickPad = pads.find(function (p) { return p.getAttribute('data-note') === '36'; });
kickPad.ev.click({ clientY: 0 });
var hitAfterTop = kickPad.classList.contains('hit');
kickPad.ev.click({ clientY: 100 });
console.log(JSON.stringify({
  padCount: pads.length,
  hitAfterTop: hitAfterTop,
  calls: CALLS,
  dirty: DIRTY,
}));
""")
        self.assertEqual(r["padCount"], 16)
        self.assertTrue(r["hitAfterTop"])
        self.assertFalse(r["dirty"])
        self.assertEqual(len(r["calls"]), 2)
        self.assertEqual(r["calls"][0][0], "midi_note_preview")
        self.assertEqual(r["calls"][0][1]["note"], 36)
        self.assertEqual(r["calls"][0][1]["channel"], 10)
        self.assertEqual(r["calls"][0][1]["velocity"], 127)
        self.assertEqual(r["calls"][1][1]["velocity"], 24)

    def test_mock_preview_and_mute_solo_behavior(self):
        r = run_js(self, r"""
HX.mcp.connected = false;
var track = { id: 't-mock', kind: 'midi', name: '808 Kit', devices: [] };
var grid = HX.drumRack.buildGrid(track);
var pads = findAll(grid, function (el) { return el.classList.contains('dr-pad'); });
var kickPad = pads.find(function (p) { return p.getAttribute('data-note') === '36'; });
var snarePad = pads.find(function (p) { return p.getAttribute('data-note') === '38'; });
var kickM = findAll(kickPad, function (el) { return el.classList.contains('dr-m'); })[0];
var snareS = findAll(snarePad, function (el) { return el.classList.contains('dr-s'); })[0];

kickPad.ev.click({ clientY: 50 });
var logsAfterKick = LOGS.length;

kickM.ev.click({ stopPropagation: function () {} });
var kickMuted = kickPad.classList.contains('muted');
kickPad.ev.click({ clientY: 50 });
var logsAfterMutedKick = LOGS.length;

kickM.ev.click({ stopPropagation: function () {} });
snareS.ev.click({ stopPropagation: function () {} });
var kickDimOnSnareSolo = kickPad.classList.contains('dim');
kickPad.ev.click({ clientY: 50 });
var logsAfterDimKick = LOGS.length;
snarePad.ev.click({ clientY: 50 });
var logsAfterSoloSnare = LOGS.length;

console.log(JSON.stringify({
  logsAfterKick: logsAfterKick,
  kickMuted: kickMuted,
  logsAfterMutedKick: logsAfterMutedKick,
  kickDimOnSnareSolo: kickDimOnSnareSolo,
  logsAfterDimKick: logsAfterDimKick,
  logsAfterSoloSnare: logsAfterSoloSnare,
  dirty: DIRTY,
}));
""")
        self.assertEqual(r["logsAfterKick"], 1)
        self.assertTrue(r["kickMuted"])
        self.assertEqual(r["logsAfterMutedKick"], 1)
        self.assertTrue(r["kickDimOnSnareSolo"])
        self.assertEqual(r["logsAfterDimKick"], 1)
        self.assertEqual(r["logsAfterSoloSnare"], 2)
        self.assertFalse(r["dirty"])


if __name__ == "__main__":
    unittest.main()
