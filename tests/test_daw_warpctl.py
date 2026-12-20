"""The DAW view's live-warp controls in the clip detail (js/warpctl.js): Warp state, a Follow tempo button
(aria-pressed, keyboard reachable as a real button) and a Mode select; shown only when the engine lists
region_set_follow_tempo (and with the mock session); each change one undo step with the engine's own step name;
a region with a rendered warp cannot be switched here; the hooks in devices.js, regions.js and live.js."""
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
function El(tag) {
  this.tagName = tag; this.kids = []; this.attrs = {}; this.dataset = {}; this.ev = {}; this.textContent = '';
  this.value = ''; this.disabled = false; var cls = {};
  this.classList = { add: function (n) { cls[n] = 1; }, toggle: function (n, on) { if (on) cls[n] = 1; else delete cls[n]; },
    contains: function (n) { return !!cls[n]; } };
}
El.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v); };
El.prototype.getAttribute = function (k) { return this.attrs[k]; };
El.prototype.append = function (k) { this.kids.push(k); if (this.tagName === 'select' && this.kids.length === 1) this.value = k.attrs.value; };
El.prototype.addEventListener = function (n, f) { this.ev[n] = f; };
var document = { createElement: function (t) { return new El(t); }, createTextNode: function (s) { return { nodeType: 3, text: s }; } };
var HX = window.HX = { S: { session: { tempo: 120 } }, mcp: { connected: false, tools: [] }, commits: [] };
HX.h = function (sel, attrs) {
  var m = sel.match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i), el = document.createElement((m && m[1]) || 'div');
  el.nodeType = 1;
  if (m && m[2]) m[2].replace(/([.#])([\w-]+)/g, function (_, t, n) { if (t === '.') el.classList.add(n); else el.id = n; });
  for (var k in (attrs || {})) { var v = attrs[k]; if (v == null || v === false) continue; if (k === 'text') el.textContent = v; else el.setAttribute(k, v); }
  var kids = Array.prototype.slice.call(arguments, 2).flat();
  for (var i = 0; i < kids.length; i++) if (kids[i] != null) el.append(kids[i]);
  return el;
};
var CLIPS = {};
HX.findClip = function (id) { return CLIPS[id] ? { clip: CLIPS[id], track: { id: 't1' } } : null; };
HX.commit = function (label, ops) {
  HX.commits.push({ label: label, ops: ops.map(function (o) { return { param: o.param, key: o.key, before: o.before, after: o.after }; }) });
  ops.forEach(function (o) { HX.opHandlers[o.param].apply(o, o.after); });
};
"""


def run_js(case, body):
    from tests import _jscheck
    cmd = _jscheck.need_runner(case)
    src = STANDINS + (DAW / "js" / "warpctl.js").read_text(encoding="utf-8") + "\n" + body
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


VIEW = r"""
function view(rows) {
  if (!rows.length) return null;
  var follow = rows[3].kids[0], mode = rows[5].kids[0], state = rows[1].kids[0];
  return { labels: [rows[0].kids[0], rows[2].kids[0], rows[4].kids[0]], state: state.textContent,
    tag: follow.tagName, type: follow.attrs.type, pressed: follow.attrs['aria-pressed'], text: follow.textContent,
    followOff: follow.disabled, modeOff: mode.disabled, mode: mode.value, modes: mode.kids.map(function (o) { return o.attrs.value; }),
    on: follow.classList.contains('on'), info: follow.dataset.info, el: follow, sel: mode };
}
function clean(v) { if (v) { delete v.el; delete v.sel; } return v; }
"""


class Controls(unittest.TestCase):
    def test_follow_toggle_and_mode_in_the_mock(self):
        r = run_js(self, VIEW + r"""
var c = CLIPS.r1 = { id: 'r1', name: 'Lead', kind: 'audio', real: false };
var v0 = view(HX.warpctl.rows({ id: 't1' }, c));
v0.el.ev.click();
var v1 = view([].concat(HX.warpctl.rows({ id: 't1' }, c)));
v1.sel.value = 'Beats'; v1.sel.ev.change();
var midi = HX.warpctl.rows({ id: 't1' }, { id: 'm', kind: 'midi' });
print(JSON.stringify({ v0: clean(v0), v1: clean(v1), commits: HX.commits, mode: c.warpMode, midi: midi.length }));
""")
        v0, v1 = r["v0"], r["v1"]
        self.assertEqual(v0["labels"], ["Warp", "Follow tempo", "Mode"])
        self.assertEqual((v0["tag"], v0["type"]), ("button", "button"))       # a real button: Tab and Space reach it
        self.assertEqual((v0["pressed"], v0["text"], v0["followOff"], v0["modeOff"]), ("false", "Off", False, True))
        self.assertEqual(v0["state"], "not warped")
        self.assertEqual(v0["modes"], ["Beats", "Tones", "Texture", "Re-Pitch", "Complex", "Complex Pro"])
        self.assertEqual((v1["pressed"], v1["text"], v1["on"], v1["modeOff"]), ("true", "On", True, False))
        self.assertEqual(v1["state"], "follows the tempo")
        self.assertEqual(r["commits"], [
            {"label": "Follow tempo: Lead", "ops": [{"param": "regionFollow", "key": "r1", "before": False, "after": True}]},
            {"label": "Warp mode Beats: Lead", "ops": [{"param": "regionWarpMode", "key": "r1", "before": "smooth", "after": "crisp"}]}])
        self.assertEqual(r["mode"], "crisp")
        self.assertEqual(r["midi"], 0)

    def test_rendered_warp_is_not_switched_here(self):
        r = run_js(self, VIEW + r"""
var c = CLIPS.r2 = { id: 'r2', name: 'Gtr', kind: 'audio', real: true, warped: true, warpEngine: 'render', warpRead: true };
var v = view(HX.warpctl.rows({ id: 't1' }, c));
HX.warpctl.toggleFollow({ id: 't1' }, c);
print(JSON.stringify({ v: clean(v), commits: HX.commits.length }));
""")
        self.assertTrue(r["v"]["followOff"])
        self.assertTrue(r["v"]["modeOff"])
        self.assertEqual(r["v"]["state"], "rendered into files")
        self.assertIn("Assistant", r["v"]["info"])
        self.assertEqual(r["commits"], 0)

    def test_gated_on_the_engine_tools(self):
        r = run_js(self, r"""
var c = CLIPS.r3 = { id: 'r3', name: 'Pad', kind: 'audio', real: true, warpRead: true };
HX.mcp.connected = true; HX.mcp.tools = ['region_get_warp'];
var old = HX.warpctl.rows({ id: 't1' }, c).length;
HX.mcp.tools = ['region_get_warp', 'region_set_follow_tempo', 'region_set_warp_mode'];
var now = HX.warpctl.rows({ id: 't1' }, c).length;
print(JSON.stringify({ old: old, now: now }));
""")
        self.assertEqual(r, {"old": 0, "now": 6})

    def test_engine_calls_and_undo_names(self):
        r = run_js(self, r"""
var H = HX.opHandlers, on = { key: 'r9', after: true }, off = { key: 'r9', after: false }, m = { key: 'r9', after: 'mixed' };
print(JSON.stringify({ callOn: H.regionFollow.call(on, true), callOff: H.regionFollow.call(off, false),
  undoOn: H.regionFollow.undo(on, true), undoOff: H.regionFollow.undo(off, false),
  mode: H.regionWarpMode.call(m, 'mixed'), undoMode: H.regionWarpMode.undo, done: typeof H.regionFollow.done }));
""")
        self.assertEqual(r["callOn"], {"tool": "region_set_follow_tempo", "args": {"region_id": "r9", "on": True}})
        self.assertEqual(r["callOff"]["args"]["on"], False)
        self.assertEqual((r["undoOn"], r["undoOff"]), ("follow tempo", "stop following tempo"))
        self.assertEqual(r["mode"], {"tool": "region_set_warp_mode", "args": {"region_id": "r9", "mode": "mixed"}})
        self.assertEqual(r["undoMode"], "warp mode")
        self.assertEqual(r["done"], "function")

    def test_read_back_from_region_get_warp(self):
        r = run_js(self, r"""
var c = CLIPS.r4 = { id: 'r4', name: 'Vox', kind: 'audio', real: true };
HX.mcp.connected = true; HX.mcp.tools = ['region_get_warp', 'region_set_follow_tempo'];
HX.mcp.call = function (tool, args) { HX.called = [tool, args];
  return Promise.resolve({ warped: true, engine: 'live', mode: 'mixed', followTempo: true, clipBpm: 96, outOfRange: false }); };
HX.warpctl.read(c).then(function () { print(JSON.stringify({ called: HX.called, c: c, state: HX.warpctl.state(c) })); });
""")
        self.assertEqual(r["called"], ["region_get_warp", {"region_id": "r4"}])
        self.assertEqual((r["c"]["warpEngine"], r["c"]["warpMode"], r["c"]["followTempo"]), ("live", "mixed", True))
        self.assertEqual(r["state"], "follows the tempo · clip 96 BPM")


class LiveNames(unittest.TestCase):
    def test_live_names_map_to_engine_modes_and_same_mode_is_only_a_label(self):
        r = run_js(self, r"""
var c = CLIPS.r5 = { id: 'r5', name: 'Pad', kind: 'audio', real: false, warped: true, warpEngine: 'live', warpMode: 'smooth' };
var W = HX.warpctl, map = {}, raw = [];
HX.commit = (function (inner) { return function (label, ops) { raw.push(ops[0]); return inner(label, ops); }; })(HX.commit);
W.LIVE.forEach(function (m) { map[m[0]] = W.engineMode(m[0]); });
var shown0 = W.liveName(c);
W.setMode({ id: 't1' }, c, 'Texture');          // smooth -> smooth: the name only
var n1 = HX.commits.length, shown1 = W.liveName(c);
W.setMode({ id: 't1' }, c, 'Re-Pitch');
var rp = HX.commits[HX.commits.length - 1];
H = HX.opHandlers.regionWarpMode;
H.apply(raw[raw.length - 1], 'smooth');                    // undo puts the name back too
var undone = W.liveName(c);
print(JSON.stringify({ map: map, shown0: shown0, n1: n1, shown1: shown1, rp: rp, undone: undone, bad: W.setMode({ id: 't1' }, c, 'Warble') === undefined }));
""")
        self.assertEqual(r["map"], {"Beats": "crisp", "Tones": "mixed", "Texture": "smooth", "Re-Pitch": "repitch",
                                    "Complex": "smooth", "Complex Pro": "smooth"})
        self.assertEqual(r["shown0"], "Complex Pro")
        self.assertEqual((r["n1"], r["shown1"]), (0, "Texture"))
        self.assertEqual(r["rp"]["label"], "Warp mode Re-Pitch: Pad")
        self.assertEqual(r["rp"]["ops"][0]["after"], "repitch")
        self.assertEqual(r["undone"], "Texture")
        self.assertTrue(r["bad"])


class Wiring(unittest.TestCase):
    def test_hooks(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        scripts = re.findall(r'<script src="(js/[^"]+)"', html)
        self.assertGreater(scripts.index("js/warpctl.js"), scripts.index("js/regions.js"))
        self.assertLess(scripts.index("js/warpctl.js"), scripts.index("js/devices.js"))
        self.assertIn("HX.warpctl.rows(t, c)", (DAW / "js" / "devices.js").read_text(encoding="utf-8"))
        reg = (DAW / "js" / "regions.js").read_text(encoding="utf-8")
        self.assertIn("warpEngine: g.warpEngine || null, followTempo: !!g.followTempo", reg)
        live = (DAW / "js" / "live.js").read_text(encoding="utf-8")
        self.assertIn("g.warpEngine || '', !!g.followTempo", live)
        self.assertIn("c.warpEngine || '', !!c.followTempo", live)
        css = (DAW / "css" / "app.css").read_text(encoding="utf-8")
        self.assertIn(".warp-follow.on", css)
        js = (DAW / "js" / "warpctl.js").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", js)
        self.assertNotIn("Ardo" + "ur", js)
        self.assertIsNone(re.search(r"""['"<]\s*\w*\s+on[a-z]+=["']""", js))
        for line in js.splitlines():
            if "//" in line and "://" not in line:
                self.assertNotRegex(line.split("//", 1)[1], r"(;|\)\s*\{|=>)\s*$", line)


if __name__ == "__main__":
    unittest.main()
