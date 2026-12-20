"""Live device displays in HypnoMix Studio (hypnomix/app/daw/js/devices.js):
frame parsing (spectrum pre/post + peak hold, dynamics 3-second trace), watch/unwatch on open/close/switch,
the 4-watch cap, no drawing while hidden, and no change when the engine's tap tools are missing."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from hypnomix.app import daw as DW, daw_assist as DA
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "hypnomix" / "app" / "daw" / "js"

HARNESS = r"""
globalThis.window = globalThis;
globalThis.document = { hidden: false, addEventListener: function () {}, querySelector: function () { return null; } };
globalThis.HX = {
  _ev: {},
  on: function (k, fn) { (this._ev[k] = this._ev[k] || []).push(fn); },
  emit: function (k, d) { (this._ev[k] || []).forEach(function (fn) { fn(d); }); },
};
var rafQueue = [];
var rafScheduled = 0;
var drawCount = 0;
var mcpCalls = [];
var hiddenFlag = false;

globalThis.requestAnimationFrame = function (fn) {
  rafScheduled++;
  rafQueue.push(fn);
  return rafQueue.length;
};
globalThis.cancelAnimationFrame = function () { rafQueue = []; };
function flushRaf() {
  var q = rafQueue.slice();
  rafQueue = [];
  q.forEach(function (fn) { fn(); });
}

Object.defineProperty(document, 'hidden', { get: function () { return hiddenFlag; }, configurable: true });
document.addEventListener = function () {};
window.addEventListener = function () {};

function makeCanvas() {
  var ops = [];
  var ctx = {
    clearRect: function () { drawCount++; ops.push('clear'); },
    beginPath: function () {},
    moveTo: function () {},
    lineTo: function () {},
    closePath: function () {},
    stroke: function () { ops.push('stroke'); },
    fill: function () { ops.push('fill'); },
    arc: function () { ops.push('arc'); },
    fillRect: function () {},
    fillText: function () {},
    setLineDash: function () {},
    globalAlpha: 1,
    strokeStyle: '',
    fillStyle: '',
    lineWidth: 1,
    font: '',
  };
  return {
    tagName: 'CANVAS',
    isConnected: true,
    clientWidth: 200,
    clientHeight: 110,
    _ops: ops,
    _ctx: ctx,
    classList: { toggle: function () {}, add: function () {}, remove: function () {} },
    style: { setProperty: function () {} },
    addEventListener: function () {},
  };
}

function makeEl(tag) {
  var el = {
    tagName: (tag || 'DIV').toUpperCase(),
    children: [],
    dataset: {},
    isConnected: true,
    style: { setProperty: function () {} },
    classList: { toggle: function () {}, add: function () {}, remove: function () {} },
    append: function () {
      for (var i = 0; i < arguments.length; i++) {
        if (arguments[i] && typeof arguments[i] === 'object') el.children.push(arguments[i]);
      }
    },
    addEventListener: function () {},
    querySelector: function () { return null; },
    querySelectorAll: function () { return []; },
    get innerHTML() { return ''; },
    set innerHTML(v) { el.children = []; },
  };
  return el;
}

var devRoot = makeEl('div');
var devSub = makeEl('span');
HX.$ = function (sel) { return sel === '#devices' ? devRoot : sel === '#devSub' ? devSub : makeEl('div'); };
HX.$$ = function () { return []; };
HX.h = function (sel, attrs) {
  var el = sel.indexOf('canvas') === 0 ? makeCanvas() : makeEl(sel.split('.')[0]);
  for (var i = 2; i < arguments.length; i++) {
    if (arguments[i] && typeof arguments[i] === 'object') el.children.push(arguments[i]);
  }
  return el;
};
HX.fitCanvas = function (cv) { return cv._ctx; };
HX.css = function (k) { return k === '--warn' ? '#e0a030' : '#888'; };
HX.clamp = function (v, a, b) { return Math.max(a, Math.min(b, v)); };
HX.bindDrag = function () {};
HX.loadDeviceParams = function () {};
HX.liveEngine = { plugins: null };
HX.prefs = HX.prefs || { get: function () { return null; }, set: function () {} };

HX.mcp = {
  connected: true,
  tools: ['device_watch', 'device_unwatch', 'device_response', 'meters_get'],
  has: function (n) { return !this.tools.length || this.tools.includes(n); },
  call: function (name, args) {
    mcpCalls.push({ name: name, args: args });
    if (name === 'device_response') {
      return Promise.resolve({ freqs: [20, 1000, 20000], db: [0, 3, -2] });
    }
    return Promise.resolve({ ok: true, watching: 1 });
  },
  beacon: function (name, args) { mcpCalls.push({ name: name, args: args, beacon: true }); },
};

HX.S = HX.S || {};
"""

SETUP_SESSION = r"""
var t1 = {
  id: '101', name: 'Vox', color: '#4af', real: true, clips: [], sends: [],
  devices: [
    { id: 'p0', name: 'ACE EQ', kind: 'plugin', on: true, real: true, index: 0, params: [], outs: [] },
    { id: 'p1', name: 'ACE Compressor', kind: 'plugin', on: true, real: true, index: 1, params: [], outs: [] },
    { id: 'p2', name: 'ACE Delay', kind: 'plugin', on: true, real: true, index: 2, params: [], outs: [] },
    { id: 'p3', name: 'Saturator', kind: 'plugin', on: true, real: true, index: 3, params: [], outs: [] },
    { id: 'p4', name: 'ACE Expander', kind: 'plugin', on: true, real: true, index: 4, params: [], outs: [] },
    { id: 'p5', name: 'Limiter', kind: 'plugin', on: true, real: true, index: 5, params: [], outs: [] },
  ],
};
var t2 = {
  id: '202', name: 'Bass', color: '#fa4', real: true, clips: [], sends: [],
  devices: [
    { id: 'p0', name: 'ACE EQ', kind: 'plugin', on: true, real: true, index: 0, params: [], outs: [] },
  ],
};
HX.S.session = { tracks: [t1, t2], returns: [] };
HX.S.ui.trackId = '101';
HX.S.ui.bottom = 'devices';
"""


def run_devices_js(case, body):
    node = shutil.which("node")
    if not node:
        case.skipTest("node not on PATH")
    src = (
        HARNESS
        + "\n"
        + (JS / "store.js").read_text(encoding="utf-8")
        + "\n"
        + (JS / "devices.js").read_text(encoding="utf-8")
        + "\n"
        + SETUP_SESSION
        + "\n"
        + body
    )
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "t.js"
        p.write_text(src, encoding="utf-8")
        r = subprocess.run([node, str(p)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(15))
        case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])


class LiveDeviceDisplays(unittest.TestCase):
    def test_watch_unwatch_cap_and_switch(self):
        r = run_devices_js(self, r"""
HX.mountDevices();
var watchedAfterOpen = Array.from(HX.liveDevices.watched.keys());
var watchCallsOpen = mcpCalls.filter(function (c) { return c.name === 'device_watch'; });

/* switch track -> unwatches t1 devices, watches t2 device */
HX.S.ui.trackId = '202';
HX.renderDevices();
var watchedAfterSwitch = Array.from(HX.liveDevices.watched.keys());
var unwatchAfterSwitch = mcpCalls.filter(function (c) { return c.name === 'device_unwatch'; });

/* close devices panel (switch to clip tab) -> unwatches all */
HX.S.ui.bottom = 'clip';
HX.renderDevices();
var watchedAfterClose = Array.from(HX.liveDevices.watched.keys());

console.log(JSON.stringify({
  watchedAfterOpen: watchedAfterOpen,
  watchCount: watchCallsOpen.length,
  watchedAfterSwitch: watchedAfterSwitch,
  unwatchCount: unwatchAfterSwitch.length,
  watchedAfterClose: watchedAfterClose,
}));
""")
        # ACE Delay (index 2) is skipped; 4-watch cap picks indices 0, 1, 3, 4 (not 5)
        self.assertEqual(r["watchedAfterOpen"], ["101/0", "101/1", "101/3", "101/4"])
        self.assertEqual(r["watchCount"], 4)
        self.assertEqual(r["watchedAfterSwitch"], ["202/0"])
        self.assertEqual(r["unwatchCount"], 4)
        self.assertEqual(r["watchedAfterClose"], [])

    def test_frame_parsing_and_hidden_guard(self):
        r = run_devices_js(self, r"""
HX.mountDevices();
flushRaf();
drawCount = 0;
rafScheduled = 0;

/* frame without devices -> no tap state recorded */
HX.emit('meter-frame', { type: 'meters', rolling: true, routes: [] });
var noTapSize = HX.liveDevices.tapState.size;

/* spectrum + dynamics frames while visible -> single rAF scheduled for multiple frames */
var bins = [];
for (var i = 0; i < 64; i++) bins.push(-24);
HX.emit('meter-frame', {
  type: 'meters', rolling: true,
  devices: {
    '101/0': { pre: bins, post: bins },
    '101/1': { blocks: [{ in_rms: -18, in_peak: -12, out_rms: -20, out_peak: -14, gr: -2 }] },
  },
});
HX.emit('meter-frame', {
  type: 'meters', rolling: true,
  devices: {
    '101/1': { blocks: [{ in_rms: -16, in_peak: -10, out_rms: -19, out_peak: -13, gr: -3 }] },
  },
});
var rafBeforeFlush = rafScheduled;
flushRaf();
var drawsVisible = drawCount;

/* hidden tab -> no rAF scheduled and no drawing */
hiddenFlag = true;
rafScheduled = 0;
drawCount = 0;
HX.emit('meter-frame', {
  type: 'meters', rolling: true,
  devices: { '101/0': { pre: bins, post: bins } },
});
var rafWhileHidden = rafScheduled;
flushRaf();
var drawsWhileHidden = drawCount;

console.log(JSON.stringify({
  noTapSize: noTapSize,
  rafBeforeFlush: rafBeforeFlush,
  drawsVisible: drawsVisible,
  rafWhileHidden: rafWhileHidden,
  drawsWhileHidden: drawsWhileHidden,
  specPost0: HX.liveDevices.tapState.get('101/0').post[0],
  dynBlocks: HX.liveDevices.tapState.get('101/1').blocks.length,
}));
""")
        self.assertEqual(r["noTapSize"], 0)
        self.assertEqual(r["rafBeforeFlush"], 1)
        self.assertGreater(r["drawsVisible"], 0)
        self.assertEqual(r["rafWhileHidden"], 0)
        self.assertEqual(r["drawsWhileHidden"], 0)
        self.assertEqual(r["specPost0"], -24)
        self.assertEqual(r["dynBlocks"], 2)

    def test_stopping_clears_the_trace_and_unwatching_drops_its_state(self):
        r = run_devices_js(self, r"""
HX.mountDevices();
var bins = [];
for (var i = 0; i < 64; i++) bins.push(-30);
HX.emit('meter-frame', { type: 'meters', rolling: true, devices: {
  '101/0': { pre: bins, post: bins },
  '101/1': { blocks: [{ in_rms: -18, in_peak: -12, out_rms: -20, out_peak: -14, gr: -2 }] } } });
var whilePlaying = HX.liveDevices.tapState.size;
HX.emit('meter-frame', { type: 'meters', rolling: false, routes: [] });
var afterStop = HX.liveDevices.tapState.size;
HX.emit('meter-frame', { type: 'meters', rolling: true, devices: { '101/1': { blocks: [{ in_rms: -18, out_rms: -20, gr: -2 }] } } });
var blocksAfterRestart = HX.liveDevices.tapState.get('101/1').blocks.length;
HX.S.ui.trackId = '202';
HX.renderDevices();
console.log(JSON.stringify({ whilePlaying: whilePlaying, afterStop: afterStop, blocksAfterRestart: blocksAfterRestart,
  afterSwitch: HX.liveDevices.tapState.has('101/1') }));
""")
        self.assertEqual(r["whilePlaying"], 2)
        self.assertEqual(r["afterStop"], 0)
        self.assertEqual(r["blocksAfterRestart"], 1)      # the old run's blocks are not shown as part of the new one
        self.assertFalse(r["afterSwitch"])

    def test_no_change_when_tools_missing(self):
        r = run_devices_js(self, r"""
HX.mcp.tools = ['meters_get', 'tracks_list'];
HX.mountDevices();
flushRaf();
var avail = HX.liveDevices.tapsAvailable();
var watchedCount = HX.liveDevices.watched.size;
var calls = mcpCalls.filter(function (c) { return c.name.indexOf('device_') === 0; }).length;
HX.emit('meter-frame', {
  type: 'meters', rolling: true,
  devices: { '101/0': { pre: [-20], post: [-20] } },
});
console.log(JSON.stringify({
  avail: avail,
  watchedCount: watchedCount,
  calls: calls,
  tapSize: HX.liveDevices.tapState.size,
}));
""")
        self.assertFalse(r["avail"])
        self.assertEqual(r["watchedCount"], 0)
        self.assertEqual(r["calls"], 0)
        self.assertEqual(r["tapSize"], 0)

    def test_assistant_and_mcp_read_only_rules(self):
        for tool in ("device_watch", "device_unwatch", "device_response"):
            self.assertIn(tool, DA.READ_ONLY)
            self.assertIn(tool, DW.READ_ONLY_TOOLS)
        self.assertIn("device_watch", DA.NEVER_OFFERED)
        self.assertIn("device_unwatch", DA.NEVER_OFFERED)
        mcp_src = (JS / "mcp.js").read_text(encoding="utf-8")
        for tool in ("device_watch", "device_unwatch", "device_response"):
            self.assertIn(tool, mcp_src)


if __name__ == "__main__":
    unittest.main()
