"""Manual crossfades in the Arrangement (js/xfade.js): handle on overlaps/touches only,
drag sets both clips' fade lengths with matching shape, ⌥⌘F default (10 ms), all 5 shapes
accepted by region_set_fades, 'only touch' shortening without extending clips, and vocal note."""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

DAW = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"
TOOLS_SHAPE = Path(__file__).resolve().parents[1] / "tests" / "data" / "engine_tools_shape.json"

STANDINS = r"""
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
var commits = [], toasts = [], localSets = [];
var vocalTrack = {
  id: 't1', name: 'Lead Vocal', kind: 'audio', role: 'vocal', color: '#c84',
  clips: [
    { id: 'c1', name: 'Verse A', kind: 'audio', start: 0, len: 4, fadeIn: 0, fadeOut: 0 },
    { id: 'c2', name: 'Verse B', kind: 'audio', start: 4, len: 4, fadeIn: 0, fadeOut: 0 },
    { id: 'c3', name: 'Chorus',  kind: 'audio', start: 10, len: 4, fadeIn: 0, fadeOut: 0 },
    { id: 'c4', name: 'Chorus B', kind: 'audio', start: 13.5, len: 4, fadeIn: 0, fadeOut: 0 },
  ]
};
var drumTrack = {
  id: 't2', name: 'Drums', kind: 'audio', role: 'drums', color: '#8a6',
  clips: [
    { id: 'd1', name: 'Short A', kind: 'audio', start: 0, len: 0.01, fadeIn: 0, fadeOut: 0 },
    { id: 'd2', name: 'Short B', kind: 'audio', start: 0.01, len: 0.01, fadeIn: 0, fadeOut: 0 },
  ]
};
var midiTrack = {
  id: 't3', name: 'Keys', kind: 'midi', role: 'keys', color: '#68a',
  clips: [
    { id: 'm1', name: 'Chord 1', kind: 'midi', start: 0, len: 4 },
    { id: 'm2', name: 'Chord 2', kind: 'midi', start: 4, len: 4 },
  ]
};
var all = [vocalTrack, drumTrack, midiTrack];
var HX = window.HX = {
  S: { session: { name: 'Demo', tempo: 120, sampleRate: 48000, tracks: all, returns: [], master: null }, ui: { zoom: 20, clipId: 'c1' } },
  h: function () {
    var el = { addEventListener: function () {}, focus: function () {}, value: 'constant_power', removed: false };
    el.remove = function () { el.removed = true; };
    el.contains = function (t) { return t === el; };
    return el;
  },
  arrange: { dirty: false },
  track: function (id) { return all.find(function (t) { return t.id === id; }) || null; },
  findClip: function (id) {
    for (var i = 0; i < all.length; i++) {
      var c = all[i].clips.find(function (x) { return x.id === id; });
      if (c) return { track: all[i], clip: c };
    }
    return null;
  },
  secToBeats: function (s) { return s * 2; },
  beatsToSec: function (b) { return b / 2; },
  toast: function (m) { toasts.push(m); },
  setLocal: function (op, v) {
    localSets.push({ op: op, v: v });
    var f = HX.findClip(op.key);
    if (f) {
      f.clip.fadeIn = v.fin; f.clip.fadeOut = v.fout;
      if (v.shapeIn !== undefined) f.clip.fadeInShape = v.shapeIn;
      if (v.shapeOut !== undefined) f.clip.fadeOutShape = v.shapeOut;
    }
  },
  commit: function (label, ops) {
    ops.forEach(function (o) { HX.setLocal(o, o.after); });
    commits.push({ label: label, ops: ops });
    return Promise.resolve();
  }
};
"""


def run_js(case, body):
    from tests import _jscheck
    cmd = _jscheck.need_runner(case)
    src = STANDINS + (DAW / "js" / "xfade.js").read_text(encoding="utf-8") + "\n" + body
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class Wiring(unittest.TestCase):
    def test_wired_and_clean(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        scripts = re.findall(r'<script src="(js/[^"]+)"', html)
        self.assertIn("js/xfade.js", scripts)
        self.assertGreater(scripts.index("js/xfade.js"), scripts.index("js/regions.js"))
        arr = (DAW / "js" / "arrange.js").read_text(encoding="utf-8")
        for needle in ("HX.xfade.drawTrack", "HX.xfade.hitAt", "HX.xfade.pointerDown", "HX.xfade.info", "HX.xfade.shortcut"):
            self.assertIn(needle, arr)
        self.assertIn("e.code === 'KeyF'", arr)   # Option+F types a different character on a Mac: go by the key's code
        reg = (DAW / "js" / "regions.js").read_text(encoding="utf-8")
        self.assertIn("shape_in", reg)
        self.assertIn("shape_out", reg)
        app = (DAW / "js" / "shortcuts.js").read_text(encoding="utf-8")   # the help table lives in shortcuts.js
        self.assertIn("⌥⌘F", app)
        js = (DAW / "js" / "xfade.js").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", js)
        for line in js.splitlines():
            if "//" in line and "://" not in line:
                self.assertNotRegex(line.split("//", 1)[1], r"(;|\)\s*\{|=>)\s*$", line)

    def test_shapes_match_engine_tools_shape(self):
        data = json.loads(TOOLS_SHAPE.read_text(encoding="utf-8"))
        tool = next(t for t in data["tools"] if t["name"] == "region_set_fades")
        expected = set(tool["properties"]["shape"]["enum"])
        r = run_js(self, "console.log(JSON.stringify(HX.xfade.SHAPE_IDS));")
        self.assertEqual(set(r), expected)


class CrossfadeBehaviour(unittest.TestCase):
    def test_handle_only_on_overlaps_and_touches(self):
        r = run_js(self, r"""
var vPairs = HX.xfade.pairs(vocalTrack).map(function (p) { return { l: p.left.id, r: p.right.id, kind: p.kind }; });
var mPairs = HX.xfade.pairs(midiTrack);
console.log(JSON.stringify({ vPairs: vPairs, mLen: mPairs.length }));
""")
        self.assertEqual(r["vPairs"], [
            {"l": "c1", "r": "c2", "kind": "touch"},
            {"l": "c3", "r": "c4", "kind": "overlap"},
        ])
        self.assertEqual(r["mLen"], 0)

    def test_handle_at_the_foot_leaves_the_top_fade_handles_free(self):
        # a split leaves touching clips with short fades: their own fade handles sit at the seam's top corners
        r = run_js(self, r"""
var pair = HX.xfade.pairs(vocalTrack)[0];
var g = { X: function (b) { return b * 20; }, B: function (x) { return x / 20; } };
var row = { t: vocalTrack, y: 0, hgt: 52 };
var top = HX.xfade.hitAt(row, g.X(pair.center), 15, g);
var foot = HX.xfade.hitAt(row, g.X(pair.center), 44, g);
console.log(JSON.stringify({ top: top, foot: foot && foot.zone }));
""")
        self.assertIsNone(r["top"])
        self.assertEqual(r["foot"], "xfade")

    def test_drag_sends_lengths_to_both_clips(self):
        r = run_js(self, r"""
var listeners = {};
var lanesWrap = {
  setPointerCapture: function () {},
  addEventListener: function (ev, fn) { listeners[ev] = fn; },
  removeEventListener: function (ev) { delete listeners[ev]; }
};
var pair = HX.xfade.pairs(vocalTrack)[1];
var X = function (b) { return b * 20; };
var B = function (x) { return x / 20; };
var hit = { row: { t: vocalTrack, y: 0, hgt: 52 }, pair: pair };
HX.xfade.pointerDown({ pointerId: 1, clientX: X(pair.center), clientY: 18 }, hit, { rect: { left: 0 }, B: B, X: X, lanesWrap: lanesWrap });
listeners.pointermove({ clientX: X(pair.center + 0.25) });
listeners.pointerup();
console.log(JSON.stringify({ commits: commits, c3: vocalTrack.clips[2], c4: vocalTrack.clips[3], toasts: toasts }));
""")
        self.assertEqual(len(r["commits"]), 1)
        ops = r["commits"][0]["ops"]
        self.assertEqual(len(ops), 2)
        self.assertAlmostEqual(ops[0]["after"]["fout"], 0.5, places=6)
        self.assertEqual(ops[0]["after"]["shapeOut"], "constant_power")
        self.assertAlmostEqual(ops[1]["after"]["fin"], 0.5, places=6)
        self.assertEqual(ops[1]["after"]["shapeIn"], "constant_power")
        self.assertTrue(any("comp-edges check" in t for t in r["toasts"]))

    def test_shortcut_default_10ms_and_vocal_note(self):
        r = run_js(self, r"""
HX.S.ui.clipId = 'c1';
var res = HX.xfade.shortcut();
var info = HX.xfade.info({ pair: HX.xfade.pairs(vocalTrack)[0] });
console.log(JSON.stringify({ res: res, commits: commits, toasts: toasts, info: info }));
""")
        self.assertEqual(len(r["commits"]), 1)
        # 10 ms at 120 BPM = 0.02 beats
        self.assertAlmostEqual(r["res"]["lenBeats"], 0.02, places=6)
        self.assertEqual(r["res"]["shape"], "constant_power")
        self.assertTrue(r["res"]["vocal"])
        self.assertIn("comp-edges check", r["info"])
        self.assertTrue(any("comp-edges check" in t for t in r["toasts"]))

    def test_only_touch_shortening_does_not_extend_clips(self):
        r = run_js(self, r"""
HX.S.ui.clipId = 'd1';
var res = HX.xfade.shortcut();
console.log(JSON.stringify({ res: res, d1: drumTrack.clips[0], d2: drumTrack.clips[1], toasts: toasts }));
""")
        # 10 ms = 0.02 beats, but clips are only 0.01 beats (5 ms) each and only touch
        self.assertTrue(r["res"]["shortened"])
        self.assertAlmostEqual(r["res"]["lenBeats"], 0.01, places=6)
        self.assertAlmostEqual(r["d1"]["len"], 0.01, places=6)
        self.assertAlmostEqual(r["d2"]["len"], 0.01, places=6)
        self.assertAlmostEqual(r["d1"]["fadeOut"], 0.01, places=6)
        self.assertAlmostEqual(r["d2"]["fadeIn"], 0.01, places=6)
        self.assertTrue(any("shortened" in t.lower() for t in r["toasts"]))

    def test_all_shapes_apply_matching_shape_in_and_out(self):
        r = run_js(self, r"""
var out = HX.xfade.SHAPE_IDS.map(function (sh) {
  var built = HX.xfade.buildOps(vocalTrack, vocalTrack.clips[0], vocalTrack.clips[1], 0.02, sh);
  return { sh: sh, out: built.ops[0].after.shapeOut, inn: built.ops[1].after.shapeIn };
});
console.log(JSON.stringify(out));
""")
        for item in r:
            self.assertEqual(item["out"], item["sh"])
            self.assertEqual(item["inn"], item["sh"])

    def test_history_label_names_the_shape_in_words(self):
        r = run_js(self, r"""
HX.S.ui.clipId = 'c1';
HX.xfade.shortcut();
console.log(JSON.stringify({ label: commits[0].label }));
""")
        self.assertIn("Equal power", r["label"])
        self.assertNotIn("constant_power", r["label"])


class ShapePicker(unittest.TestCase):
    """⇧⌥⌘F opens the picker by keyboard; a click elsewhere closes it; a cancelled pointer opens nothing."""
    DOC = r"""
var docL = {}, appended = [];
var document = window.document = {
  body: { append: function (el) { appended.push(el); } },
  addEventListener: function (ev, fn) { docL[ev] = fn; },
  removeEventListener: function (ev, fn) { if (docL[ev] === fn) delete docL[ev]; }
};
window.innerWidth = 1200; window.innerHeight = 800;
"""

    def test_keyboard_opens_and_outside_click_closes(self):
        r = run_js(self, self.DOC + r"""
HX.S.ui.clipId = 'c2';
var pair = HX.xfade.pickShape(function (p) { return { x: 100, y: 50 }; });
var opened = appended.length, listening = !!docL.pointerdown;
docL.pointerdown({ target: {} });
console.log(JSON.stringify({ l: pair && pair.left.id, r: pair && pair.right.id, opened: opened, listening: listening,
  closed: appended[0].removed, still: !!docL.pointerdown }));
""")
        self.assertEqual((r["l"], r["r"]), ("c1", "c2"))
        self.assertEqual(r["opened"], 1)
        self.assertTrue(r["listening"])
        self.assertTrue(r["closed"])
        self.assertFalse(r["still"])
        arr = (DAW / "js" / "arrange.js").read_text(encoding="utf-8")
        self.assertIn("HX.xfade.pickShape(near)", arr)
        self.assertIn("⇧⌥⌘F", (DAW / "js" / "shortcuts.js").read_text(encoding="utf-8"))

    def test_pointercancel_opens_nothing(self):
        r = run_js(self, self.DOC + r"""
var listeners = {};
var lanesWrap = { setPointerCapture: function () {}, addEventListener: function (ev, fn) { listeners[ev] = fn; }, removeEventListener: function (ev) { delete listeners[ev]; } };
var pair = HX.xfade.pairs(vocalTrack)[0];
var X = function (b) { return b * 20; }, B = function (x) { return x / 20; };
HX.xfade.pointerDown({ pointerId: 1, clientX: X(pair.center), clientY: 44 }, { row: { t: vocalTrack, y: 0, hgt: 52 }, pair: pair }, { rect: { left: 0 }, B: B, X: X, lanesWrap: lanesWrap });
listeners.pointercancel({ type: 'pointercancel' });
console.log(JSON.stringify({ opened: appended.length, commits: commits.length }));
""")
        self.assertEqual(r, {"opened": 0, "commits": 0})


if __name__ == "__main__":
    unittest.main()
