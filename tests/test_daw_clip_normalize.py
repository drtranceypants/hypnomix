"""Clip normalize in HypnoMix Studio (Clip view button + clip right-click menu + dialog):
calls region_normalize with { regionId, targetDb }, enforces -20..0 dBFS, cancel sends nothing,
shows the vocallevel note only on vocal tracks, and records one engine undo step."""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

DAW = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"

STANDINS = r"""
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
var localStorage = { getItem: function () { return null; }, setItem: function () {} };
var performance = { now: function () { return 0; } };
var calls = [], commits = [], toasts = [], dialogs = [], emitted = [];

function makeNode(tag, attrs, children) {
  var listeners = {};
  var node = {
    nodeType: 1,
    tagName: tag.toUpperCase(),
    id: '',
    className: '',
    value: '',
    hidden: false,
    disabled: false,
    attrs: Object.assign({}, attrs || {}),
    children: [],
    addEventListener: function (ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
    dispatch: function (ev) { (listeners[ev] || []).forEach(function (fn) { fn({ target: node }); }); },
    setAttribute: function (k, v) { node.attrs[k] = v; },
  };
  if (attrs && attrs.value !== undefined) node.value = String(attrs.value);
  if (attrs && attrs.hidden !== undefined) node.hidden = !!attrs.hidden;
  (children || []).forEach(function (c) {
    if (c == null || c === false) return;
    if (Array.isArray(c)) c.forEach(function (x) { if (x != null && x !== false) node.children.push(x); });
    else node.children.push(c);
  });
  return node;
}

function collectText(n) {
  if (n == null) return '';
  if (typeof n === 'string' || typeof n === 'number') return String(n);
  if (Array.isArray(n)) return n.map(collectText).join(' ');
  return (n.children || []).map(collectText).join(' ');
}

function findInput(nodes) {
  for (var i = 0; i < nodes.length; i++) {
    var n = nodes[i];
    if (!n || typeof n !== 'object') continue;
    if (n.tagName === 'INPUT') return n;
    var sub = findInput(n.children || []);
    if (sub) return sub;
  }
  return null;
}

var tVocal = { id: 't1', name: 'Lead', role: 'vocal', kind: 'audio', real: true, clips: [
  { id: 'r1', name: 'Verse', kind: 'audio', real: true, start: 0, len: 8, gainDb: 0, fadeIn: 0, fadeOut: 0, peaks: new Float32Array([0.2, 0.5, 0.25]) }
] };
var tDrums = { id: 't2', name: 'Drums', role: 'drums', kind: 'audio', real: true, clips: [
  { id: 'r2', name: 'Beat', kind: 'audio', real: true, start: 0, len: 8, gainDb: -2.0, fadeIn: 0, fadeOut: 0, peaks: new Float32Array([0.4, 0.8, 0.3]) }
] };
var tMidi = { id: 't3', name: 'Keys', role: 'keys', kind: 'midi', real: true, clips: [
  { id: 'r3', name: 'Chords', kind: 'midi', real: true, start: 0, len: 8, gainDb: 0, fadeIn: 0, fadeOut: 0, notes: [] }
] };
var allT = [tVocal, tDrums, tMidi];

var nextDialogAction = null;
var lastOkBtn = null;
var document = {
  querySelector: function (sel) {
    if (sel === '.hx-confirm') {
      return {
        querySelector: function (s) {
          if (s === 'button.btn.primary') return lastOkBtn;
          return null;
        }
      };
    }
    return null;
  }
};

var HX = window.HX = {
  PEAK_RES: 48,
  S: { session: { name: 'Demo', tempo: 120, sampleRate: 48000, tracks: allT, returns: [], master: null }, ui: { clipId: 'r1', trackId: 't1', bottom: 'clip' } },
  h: function (sel, attrs) {
    var parts = sel.split(/[#.]/);
    var tag = parts[0] || 'div';
    var children = Array.prototype.slice.call(arguments, 2);
    return makeNode(tag, attrs, children);
  },
  clamp: function (v, a, b) { return v < a ? a : v > b ? b : v; },
  hash: function () { return 1; },
  on: function () {},
  emit: function (ev, data) { emitted.push({ ev: ev, data: data }); },
  log: function () {},
  toast: function (m) { toasts.push(m); },
  arrange: { dirty: false },
  allTracks: function () { return allT; },
  track: function (id) { return allT.find(function (t) { return t.id === id; }) || null; },
  findClip: function (id) {
    for (var i = 0; i < allT.length; i++) {
      var c = allT[i].clips.find(function (x) { return x.id === id; });
      if (c) return { track: allT[i], clip: c };
    }
    return null;
  },
  mcp: {
    connected: true,
    call: function (tool, args) {
      calls.push({ tool: tool, args: args });
      return Promise.resolve({ ok: true });
    }
  },
  dialog: function (o) {
    lastOkBtn = { disabled: false };
    var inp = findInput(o.body || []);
    var text = collectText(o.body || []);
    var rec = { title: o.title, text: text, defaultValue: inp ? inp.value : null, okDisabledAfterInput: null };
    dialogs.push(rec);
    return new Promise(function (resolve) {
      setTimeout(function () {
        if (nextDialogAction) {
          var res = nextDialogAction(inp, lastOkBtn, rec);
          resolve(res);
        } else {
          resolve(true);
        }
      }, 0);
    });
  },
  commit: function (label, ops) {
    commits.push({ label: label, ops: ops });
    return Promise.all(ops.map(function (op) {
      return HX.sendRegionOp(op, op.after);
    }));
  }
};
"""


def run_js(case, body):
    from tests import _jscheck
    cmd = _jscheck.need_runner(case)
    src = STANDINS + (DAW / "js" / "regions.js").read_text(encoding="utf-8") + "\n" + body
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class Wiring(unittest.TestCase):
    def test_clip_view_and_context_menu_wire_normalize(self):
        dev = (DAW / "js" / "devices.js").read_text(encoding="utf-8")
        self.assertIn("#clipNormBtn", dev)
        self.assertIn("Normalize…", dev)
        self.assertIn("HX.normalizeClip", dev)
        arr = (DAW / "js" / "arrange.js").read_text(encoding="utf-8")
        self.assertIn("contextmenu", arr)
        self.assertIn("Normalize…", arr)
        self.assertIn("HX.normalizeClip", arr)
        reg = (DAW / "js" / "regions.js").read_text(encoding="utf-8")
        self.assertIn("region_normalize", reg)
        self.assertIn("regionId", reg)
        self.assertIn("targetDb", reg)
        self.assertNotIn("innerHTML", reg)
        util = (DAW / "js" / "util.js").read_text(encoding="utf-8")
        self.assertIn(".clip-menu", util)
        css = (DAW / "css" / "app.css").read_text(encoding="utf-8")
        for sel in (".clip-actions", ".norm-field", ".norm-vocal", ".clip-menu"):
            self.assertIn(sel, css)

    def test_engine_tool_args_match_shape_json(self):
        shape = json.loads((Path(__file__).resolve().parent / "data" / "engine_tools_shape.json").read_text(encoding="utf-8"))
        tools = shape.get("tools", shape)
        norm = next(t for t in tools if t["name"] == "region_normalize")
        self.assertEqual(set(norm["properties"].keys()), {"regionId", "targetDb"})


class NormalizeDialog(unittest.TestCase):
    def test_sends_right_args_and_one_undo_step(self):
        r = run_js(self, r"""
(async function () {
  nextDialogAction = function (inp) { inp.value = '-3.5'; inp.dispatch('input'); return true; };
  var ok = await HX.normalizeClip('r2');
  console.log(JSON.stringify({
    ok: ok,
    calls: calls,
    commits: commits.length,
    opsCount: commits[0].ops.length,
    engineUndo: HX.engineUndoOp(commits[0].ops[0]),
    undoName: HX.opHandlers.regionNormalize.undo,
    defaultValue: dialogs[0].defaultValue,
    text: dialogs[0].text
  }));
})();
""")
        self.assertTrue(r["ok"])
        self.assertEqual(r["defaultValue"], "-1.0")
        self.assertEqual(r["calls"], [{"tool": "region_normalize", "args": {"regionId": "r2", "targetDb": -3.5}}])
        self.assertEqual(r["commits"], 1)
        self.assertEqual(r["opsCount"], 1)
        self.assertTrue(r["engineUndo"])
        self.assertEqual(r["undoName"], "normalize region")
        self.assertIn("clip gain only", r["text"].lower())

    def test_range_enforced_and_cancel_sends_nothing(self):
        r = run_js(self, r"""
(async function () {
  nextDialogAction = function (inp, okBtn, rec) {
    inp.value = '1.5'; inp.dispatch('input');
    rec.disabledAbove = okBtn.disabled;
    inp.value = '-25'; inp.dispatch('input');
    rec.disabledBelow = okBtn.disabled;
    return true;
  };
  var outOfRange = await HX.normalizeClip('r2');

  nextDialogAction = function (inp) { inp.value = '-1.0'; return false; };
  var cancelled = await HX.normalizeClip('r2');

  console.log(JSON.stringify({
    outOfRange: outOfRange,
    cancelled: cancelled,
    calls: calls,
    disabledAbove: dialogs[0].disabledAbove,
    disabledBelow: dialogs[0].disabledBelow
  }));
})();
""")
        self.assertFalse(r["outOfRange"])
        self.assertFalse(r["cancelled"])
        self.assertEqual(r["calls"], [])
        self.assertTrue(r["disabledAbove"])
        self.assertTrue(r["disabledBelow"])

    def test_vocal_note_only_on_vocal_tracks_and_does_not_block(self):
        r = run_js(self, r"""
(async function () {
  nextDialogAction = function () { return true; };
  var vocalOk = await HX.normalizeClip('r1');
  var drumsOk = await HX.normalizeClip('r2');
  console.log(JSON.stringify({
    vocalOk: vocalOk,
    drumsOk: drumsOk,
    vocalText: dialogs[0].text,
    drumsText: dialogs[1].text,
    calls: calls
  }));
})();
""")
        self.assertTrue(r["vocalOk"])
        self.assertTrue(r["drumsOk"])
        self.assertIn("vocallevel", r["vocalText"])
        self.assertNotIn("vocallevel", r["drumsText"])
        self.assertEqual(len(r["calls"]), 2)
        self.assertEqual(r["calls"][0]["args"], {"regionId": "r1", "targetDb": -1.0})


if __name__ == "__main__":
    unittest.main()
