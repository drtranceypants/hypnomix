"""Comprehensive verification suite for the HypnoMix Turnaround Deep Overhaul:
  1. Native Max/MSP .amxd architecture (ZERO gen~, valid signal graph, all 18 dials + Mode + 16 presets + Fill now)
  2. Node.js execution of hypnomix_turnaround.js (instant Fill now when stopped, all 18 knobs & 3 modes)
  3. Python turnaround_fx.py Predictable, Random, and Echo Throws modes across all 18 effects & 16 presets
  4. Full parameter & preset parity across turnaround_fx.py, turnarounddevice.py, hypnomix_turnaround.lua, and browser.js
"""
import json
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from hypnomix.app import daw_plugins, device as D, turnarounddevice as TD
from hypnomix.session import turnaround_fx as TFX
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
LUA_PATH = ROOT / "hypnomix" / "ardour" / "lua" / "hypnomix_turnaround.lua"
BROWSER_JS = ROOT / "hypnomix" / "app" / "daw" / "js" / "browser.js"


def _write_fake_template(path: Path) -> Path:
    patch = {
        "patcher": {
            "fileversion": 1,
            "appversion": {"major": 8, "minor": 6, "revision": 0, "architecture": "x64", "modernui": 1},
            "boxes": [
                {"box": {"id": "obj-1", "maxclass": "newobj", "text": "plugin~", "numinlets": 2, "numoutlets": 2,
                         "outlettype": ["signal", "signal"]}},
                {"box": {"id": "obj-2", "maxclass": "newobj", "text": "plugout~", "numinlets": 2, "numoutlets": 2,
                         "outlettype": ["signal", "signal"]}},
            ],
            "lines": [],
        }
    }
    body = json.dumps(patch).encode("utf-8")
    head = b"ampf" + struct.pack("<I", 4) + b"aaaa" + b"meta" + struct.pack("<I", 4) + b"\x00\x00\x00\x00" + b"ptch"
    path.write_bytes(head + struct.pack("<I", len(body)) + body)
    return path


def _test_loop(sr=44100, bpm=120.0, bars=8):
    step_n = int(round((60.0 / bpm / 4.0) * sr))
    n = bars * 16 * step_n
    x = np.zeros((n, 2), dtype=np.float64)
    for st in range(bars * 16):
        i0, i1 = st * step_n, (st + 1) * step_n
        t = np.arange(i1 - i0, dtype=np.float64) / sr
        f_hi = 260.0 + (st % 8) * 90.0
        sub = 0.25 * np.sin(2 * np.pi * 65.0 * t)
        hit = 0.42 * np.exp(-t * 16.0) * (np.sin(2 * np.pi * f_hi * t) + 0.5 * np.sin(2 * np.pi * 2.3 * f_hi * t))
        x[i0:i1, 0] = sub + hit
        x[i0:i1, 1] = sub + hit * 0.9
    return x


class TestTurnaroundNativeMspDevice(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        tpl = _write_fake_template(self.root / "Max Audio Effect.amxd")
        self.out = self.root / TD.DEVICE_NAME
        TD.build(self.out, tpl)
        _, self.patch = D.read_amxd(self.out / TD.DEVICE_FILE)

    def tearDown(self):
        self._td.cleanup()

    def test_zero_gen_tilde_boxes_anywhere_in_amxd(self):
        def walk_patcher(pt):
            for entry in pt.get("boxes", []):
                bx = entry["box"]
                txt = str(bx.get("text", ""))
                self.assertFalse(txt.startswith("gen~"), f"unexpected gen~ box: {bx}")
                self.assertNotEqual(bx.get("classnamespace"), "dsp.gen")
                if "patcher" in bx:
                    walk_patcher(bx["patcher"])

        walk_patcher(self.patch["patcher"])

    def test_valid_patchlines_and_native_msp_signal_chain(self):
        p = self.patch["patcher"]
        boxes = {b["box"]["id"]: b["box"] for b in p["boxes"]}
        lines = p["lines"]

        # Every patchline endpoint exists and respects numinlets / numoutlets
        for ln in lines:
            src, so = ln["patchline"]["source"]
            dst, di = ln["patchline"]["destination"]
            self.assertIn(src, boxes, f"missing source box {src}")
            self.assertIn(dst, boxes, f"missing dest box {dst}")
            self.assertTrue(0 <= so < boxes[src]["numoutlets"], f"bad outlet {src}[{so}]")
            self.assertTrue(0 <= di < boxes[dst]["numinlets"], f"bad inlet {dst}[{di}]")

        # Verify key native MSP DSP objects are present
        texts = [str(b.get("text", "")) for b in boxes.values()]
        for prefix in ("cross~ 150.", "tapin~ 12000", "tapout~ 0.", "svf~ 18000.",
                       "degrade~ 0.125 7", "tapin~ 5000", "tapout~ 375.", "tanh~", "clip~"):
            self.assertTrue(any(t.startswith(prefix) for t in texts), f"missing MSP object {prefix}")

        # Verify pure signal graph (excluding tapconnect links, which break MSP vector loops) is acyclic
        # and reaches plugout~ from plugin~ on both L and R channels.
        plugin_id = next(bid for bid, b in boxes.items() if b.get("text") == "plugin~")
        plugout_id = next(bid for bid, b in boxes.items() if b.get("text") == "plugout~")
        sig_adj = {bid: set() for bid in boxes}
        full_adj = {bid: set() for bid in boxes}
        for ln in lines:
            src, so = ln["patchline"]["source"]
            dst, _ = ln["patchline"]["destination"]
            outs = boxes[src].get("outlettype") or []
            otype = outs[so] if so < len(outs) else ""
            if otype in ("signal", "tapconnect"):
                full_adj[src].add(dst)
            if otype == "signal":
                sig_adj[src].add(dst)

        # Reachability from plugin~ to plugout~
        seen = set()
        stack = [plugin_id]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(full_adj[cur] - seen)
        self.assertIn(plugout_id, seen, "plugout~ not reachable from plugin~")

        # Acyclicity of pure 'signal' cords (tapin~ -> tapout~ uses 'tapconnect')
        visiting, visited = set(), set()

        def dfs(u):
            visiting.add(u)
            for v in sig_adj[u]:
                self.assertNotIn(v, visiting, f"illegal MSP signal cycle through {u} -> {v}")
                if v not in visited:
                    dfs(v)
            visiting.remove(u)
            visited.add(u)

        for bid in boxes:
            if bid not in visited:
                dfs(bid)

    def test_all_18_dials_mode_presets_and_fillnow_wired(self):
        p = self.patch["patcher"]
        boxes = {b["box"]["id"]: b["box"] for b in p["boxes"]}
        edges = {(l["patchline"]["source"][0], l["patchline"]["destination"][0]) for l in p["lines"]}

        self.assertIn("c-mode", boxes)
        mode_enum = boxes["c-mode"]["saved_attribute_attributes"]["valueof"]["parameter_enum"]
        self.assertEqual(mode_enum, ["Predictable", "Random", "Echo Throws"])
        self.assertEqual(boxes["c-mode"]["saved_attribute_attributes"]["valueof"]["parameter_initial"], [0])
        self.assertIn(("c-mode-p", "t-ui"), edges)

        self.assertIn("c-fillnow", boxes)
        self.assertIn(("c-fillnow", "c-fillnow-s"), edges)
        self.assertIn(("c-fillnow-s", "c-fillnow-m"), edges)
        self.assertIn(("c-fillnow-m", "c-fillnow-p"), edges)
        self.assertIn(("c-fillnow-p", "t-ui"), edges)

        for _, wname, _, _ in TD.EFFECTS:
            self.assertIn(f"c-{wname}", boxes)
            self.assertIn((f"c-{wname}-p", "t-ui"), edges)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestTurnaroundJsuiController(unittest.TestCase):
    def test_jsui_fillnow_works_stopped_and_all_18_knobs_drive_msp(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tpl = _write_fake_template(root / "Max Audio Effect.amxd")
            out_dir = TD.build(root / TD.DEVICE_NAME, tpl)
            js_src = (out_dir / TD.JS_FILE).read_text(encoding="utf-8")

            harness = r"""
var SENT = [];
var mgraphics = {
    init: function () {},
    relative_coords: 0,
    autofill: 0,
    redraw: function () {},
    set_source_rgba: function () {},
    rectangle: function () {},
    fill: function () {},
    move_to: function () {},
    line_to: function () {},
    stroke: function () {},
    select_font_face: function () {},
    set_font_size: function () {},
    show_text: function () {}
};
function Task(fn, ctx) { this.interval = 16; this.repeat = function () {}; this.cancel = function () {}; }
function outlet(idx, msg) { SENT.push(msg); }
var messagename = "";
function arrayfromargs(args) { return Array.prototype.slice.call(args); }
function sendMsg(name, val) { messagename = name; anything(val); }
""" + js_src + r"""
// 1. Initialize fillnow baseline while transport is STOPPED (playing == 0)
bang();
sendMsg("playing", 0);
sendMsg("tempo", 124.0);
sendMsg("fillnow", 0);
SENT = [];
// Pressing Fill now while stopped must IMMEDIATELY emit active DSP envelopes without waiting for play or beat wrap!
sendMsg("fillnow", 1);
var fillTags = SENT.map(function (m) { return m[0]; });
var immediateFillOk = fillTags.indexOf("amt") >= 0 || fillTags.indexOf("tgate") >= 0;

// 2. Test every single one of the 18 effect dials in Predictable mode (mode=0)
var knobResults = {};
sendMsg("mode", 0);
sendMsg("level", 1);
sendMsg("chance", 1.0);
var allNames = WN.slice(1);
for (var idx = 0; idx < allNames.length; idx++) {
    for (var z = 0; z < allNames.length; z++) sendMsg(allNames[z], 0);
    sendMsg(allNames[idx], 8);
    SENT = [];
    sendMsg("fillnow", idx + 10);
    knobResults[allNames[idx]] = SENT.map(function (m) { return m[0]; });
}

// 3. Test Echo Throws mode (mode=2): amt must NOT open above 0 (dry groove unchopped), tgate MUST open!
sendMsg("mode", 2);
sendMsg("w_dub", 6);
sendMsg("w_pingpong", 5);
SENT = [];
sendMsg("fillnow", 99);
var echoMsgs = SENT.slice();

console.log(JSON.stringify({
    immediateFillOk: immediateFillOk,
    knobResults: knobResults,
    echoMsgs: echoMsgs
}));
"""
            script_path = root / "run_jsui.js"
            script_path.write_text(harness, encoding="utf-8")
            res = subprocess.run(["node", str(script_path)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(20))
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            data = json.loads(res.stdout.strip().splitlines()[-1])

            self.assertTrue(data["immediateFillOk"], "Fill now did not fire immediately while transport was stopped")

            # Every single one of the 18 knobs must emit its corresponding MSP DSP control envelopes
            expected_tag_for_knob = {
                "w_repeat": "dl", "w_roll": "dl", "w_reverse": "dl", "w_tapestop": "dl",
                "w_halftime": "dl", "w_drop": "ggain", "w_filter": "ffreq", "w_gate": "ggain",
                "w_crush": "cmix", "w_echo": "tgate", "w_rearrange": "dl",
                "w_tape": "wowdep", "w_pingpong": "ppx", "w_dub": "ehc", "w_spiral": "edl",
                "w_backspin": "dl", "w_scratch": "lfohz", "w_jet": "dl",
            }
            for kname, tag in expected_tag_for_knob.items():
                self.assertIn(tag, data["knobResults"][kname], f"Knob {kname} did not drive MSP tag {tag}")

            # Echo Throws mode leaves insert amt untouched (or 0) and triggers tgate > 0
            tgate_msgs = [m for m in data["echoMsgs"] if m[0] == "tgate"]
            self.assertTrue(tgate_msgs and max(v for m in tgate_msgs for v in m[1:]) > 0.5,
                            f"Echo Throws mode did not open tgate: {tgate_msgs}")
            amt_msgs = [m for m in data["echoMsgs"] if m[0] == "amt" and max(m[1:]) > 0.01]
            self.assertEqual(amt_msgs, [], f"Echo Throws mode chopped dry signal via amt: {amt_msgs}")


class TestTurnaroundModesAndParity(unittest.TestCase):
    def test_predictable_mode_deterministic_and_all_18_effects_audible(self):
        sr, bpm = 44100, 120.0
        x = _test_loop(sr=sr, bpm=bpm, bars=8)
        step_n = int(round((60.0 / bpm / 4.0) * sr))

        # Predictable mode with evolve=0, grow=False produces identical fills on phrase 0 and phrase 1
        s0 = TFX.pattern(1, 0, 8, level=3, chance=1.0, evolve=0, mode="predictable")
        s1 = TFX.pattern(1, 1, 8, level=3, chance=1.0, evolve=0, mode="predictable")
        self.assertEqual(s0, s1)
        self.assertTrue(len(s0) >= 2)

        # Every single one of the 18 effects (including the 7 right-hand Delay/DJ knobs) produces audible changes
        outputs = {}
        for eid in range(1, 19):
            ename = TFX.EFFECTS[eid]
            wts = {TFX.EFFECTS[k]: (8 if k == eid else 0) for k in range(1, 19)}
            y = TFX.render(x, sr, bpm, mode="predictable", cycle=4, where=8, grow=False,
                           level=2, chance=1.0, evolve=0, keep_lows=False, humanise_ms=0.0, weights=wts)
            diff = float(np.abs(y - x).max())
            self.assertGreater(diff, 1e-2, f"Effect {eid} ({ename}) produced no audible change in Predictable mode")
            outputs[ename] = y

            # Delay effects (10, 12..15) must ring audibly past bar 4 (step 64) into bar 5
            if eid in TFX.CORE_DELAYS:
                b_downbeat = 64 * step_n
                tail_diff = float(np.abs(y[b_downbeat + 100:b_downbeat + 4 * step_n] -
                                         x[b_downbeat + 100:b_downbeat + 4 * step_n]).max())
                self.assertGreater(tail_diff, 1e-3, f"Delay effect {ename} did not ring across Beat 1")

        # Right-hand delay modes are audibly distinct from each other
        for a, b in (("tape", "pingpong"), ("dub", "spiral"), ("backspin", "scratch"), ("scratch", "jet")):
            self.assertFalse(np.allclose(outputs[a], outputs[b], atol=1e-3), f"{a} and {b} rendered identically")

    def test_echo_throws_mode_and_delay_randomizer_presets(self):
        sr, bpm = 44100, 120.0
        x = _test_loop(sr=sr, bpm=bpm, bars=9)
        step_n = int(round((60.0 / bpm / 4.0) * sr))

        # Evolving Echo Throws mode randomizes short-lived delay throws across phrases while keeping only DELAYS
        seen_fx = set()
        for fi in range(12):
            segs = TFX.pattern(7, fi, 8, level=2, chance=1.0, evolve=1, mode="echo_throws",
                               weights={"dub": 4, "pingpong": 4, "tape": 4, "spiral": 4, "echo": 3})
            self.assertTrue(len(segs) >= 1)
            for s in segs:
                self.assertIn(s["effect"], TFX.DELAYS)
                self.assertLessEqual(s["length"], 4, "Echo Throws mode throw should be short-lived (<= 1 beat on W=8)")
                seen_fx.add(s["name"])
        self.assertGreaterEqual(len(seen_fx), 3, f"Expected randomized delay variety, got {seen_fx}")

        # Verify all Echo Throws presets ring across downbeat while leaving pre-window groove 100% bit-identical
        for pname in ("echo_throw_randomizer", "ping_pong_scatter", "tape_echo_throws", "spiral_echo_riser", "dub_throw"):
            y = TFX.render(x, sr, bpm, preset=pname, seed=3, humanise_ms=0.0)
            cyc = TFX.PRESETS[pname]["cycle"]
            where = TFX.PRESETS[pname]["where"]
            win_start = (cyc * 16 - where) * step_n
            downbeat = cyc * 16 * step_n
            self.assertTrue(np.array_equal(y[:win_start], x[:win_start]), pname)
            tail_diff = float(np.abs(y[downbeat + 100:downbeat + 4 * step_n] -
                                     x[downbeat + 100:downbeat + 4 * step_n]).max())
            self.assertGreater(tail_diff, 1e-3, f"Echo throw preset {pname} did not ring across Beat 1")

    def test_cross_engine_parity_lua_m4l_python_browser(self):
        # 1. Python vs M4L preset catalog parity
        self.assertEqual(tuple(TFX.PRESETS.keys()), TD.PRESET_NAMES)
        self.assertEqual(len(TD.PRESET_NAMES), 16)
        self.assertEqual(len(TD.PRESET_LABELS), 16)

        # 2. Studio Lua metadata & backwards-compatible parameter indices
        meta = daw_plugins.lua_script(LUA_PATH)
        self.assertIsNotNone(meta)
        names = meta["names"]
        self.assertEqual(len(names), 32)
        self.assertEqual(names[10], "Fill Now")
        self.assertEqual(names[22], "Preset")
        self.assertEqual(names[23], "Tempo (BPM)")
        self.assertEqual(names[24:31], [
            "Weight: Tape Echo", "Weight: Ping-Pong", "Weight: Dub", "Weight: Spiral",
            "Weight: Backspin", "Weight: Scratch", "Weight: Jet",
        ])
        self.assertEqual(names[31], "Mode")
        self.assertEqual(meta["params"]["31"]["def"], 0)
        self.assertEqual([p["name"] for p in meta["presets"]], list(TD.PRESET_LABELS))

        # 3. Browser TA.PRESETS & index parity
        bjs = BROWSER_JS.read_text(encoding="utf-8")
        self.assertIn("PRESET_INDEX: 22, FILL_INDEX: 10, FILL_MAX: 1000", bjs)
        for label in ("Custom", *TD.PRESET_LABELS):
            self.assertIn(f"'{label}'", bjs)

        # 4. Lua syntax check if luac is installed
        luac = shutil.which("luac")
        if luac:
            r = subprocess.run([luac, "-p", str(LUA_PATH)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
