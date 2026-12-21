"""Comprehensive validation suite for all HypnoMix Max for Live (.amxd) devices and sidecar JavaScript files."""
import json
import re
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from hypnomix.app import (
    aligndevice as AD,
    device as D,
    entrancerdevice as ED,
    m4l_ab_device as MAB,
    m4l_arranger_device as MAD,
    m4l_chat_device as MCD,
    m4l_remixer_device as MRD,
    masterchain as MC,
    performance_rack_export as PRE,
    probe as PR,
)
from tests import _jscheck
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)


def _write_blank_amxd_template(path: Path) -> Path:
    patch = {
        "patcher": {
            "fileversion": 1,
            "appversion": {"major": 8, "minor": 6, "revision": 0, "architecture": "x64", "modernui": 1},
            "boxes": [
                {
                    "box": {
                        "id": "obj-9",
                        "maxclass": "comment",
                        "hidden": 1,
                        "numinlets": 1,
                        "numoutlets": 0,
                        "patching_rect": [0.0, 170.0, 134.0, 20.0],
                        "text": "Device vertical limit",
                    }
                },
                {
                    "box": {
                        "id": "obj-1",
                        "maxclass": "newobj",
                        "numinlets": 2,
                        "numoutlets": 2,
                        "outlettype": ["signal", "signal"],
                        "patching_rect": [48.0, 34.0, 53.0, 20.0],
                        "text": "plugin~",
                    }
                },
                {
                    "box": {
                        "id": "obj-2",
                        "maxclass": "newobj",
                        "numinlets": 2,
                        "numoutlets": 2,
                        "outlettype": ["signal", "signal"],
                        "patching_rect": [48.0, 114.0, 53.0, 20.0],
                        "text": "plugout~",
                    }
                },
            ],
            "lines": [
                {"patchline": {"source": ["obj-1", 0], "destination": ["obj-2", 0]}},
                {"patchline": {"source": ["obj-1", 1], "destination": ["obj-2", 1]}},
            ],
        }
    }
    body = json.dumps(patch).encode("utf-8") + b"\n\x00"
    head = b"ampf\x04\x00\x00\x00aaaameta\x04\x00\x00\x00\x00\x00\x00\x00"
    path.write_bytes(head + b"ptch" + struct.pack("<I", len(body)) + body)
    return path


def _iter_patchers(patcher, prefix="root"):
    yield prefix, patcher
    for b in patcher.get("boxes", []):
        bx = b["box"]
        if "patcher" in bx:
            sub_name = bx.get("text") or bx.get("id") or "sub"
            yield from _iter_patchers(bx["patcher"], f"{prefix}/{sub_name}")


def _js_defined_functions(js_text: str) -> set[str]:
    return set(re.findall(r"\bfunction\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", js_text))


class TestAllM4LDevices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        root = Path(cls._tmp.name)
        tpl = _write_blank_amxd_template(root / "Max Audio Effect.amxd")

        entrancer_dir = ED.build(root / "HypnoMix Entrancer", tpl)
        hypnomix_dir = D.build(root / "Hypnomix", tpl)
        PR.build(hypnomix_dir, tpl)
        align_dir = AD.build(root / "Hypnomix Align", tpl)
        chat_dir = MCD.build(root / "HypnoMix AI Chat", tpl)
        arr_dir = MAD.build(root / "HypnoMix AI Arranger", tpl)
        rem_dir = MRD.build(root / "HypnoRemix", tpl)
        ab_dir = MAB.build(root / "HypnoMix Snapshot A-B", tpl)

        cls.devices = {
            "HypnoMix Entrancer.amxd": entrancer_dir / "HypnoMix Entrancer.amxd",
            "Hypnomix.amxd": hypnomix_dir / "Hypnomix.amxd",
            "HypnomixProbe.amxd": hypnomix_dir / "HypnomixProbe.amxd",
            "HypnomixMain.amxd": hypnomix_dir / "HypnomixMain.amxd",
            "Hypnomix Align.amxd": align_dir / "Hypnomix Align.amxd",
            MCD.AMXD_NAME: chat_dir / MCD.AMXD_NAME,
            MAD.AMXD_NAME: arr_dir / MAD.AMXD_NAME,
            MRD.AMXD_NAME: rem_dir / MRD.AMXD_NAME,
            MAB.AMXD_NAME: ab_dir / MAB.AMXD_NAME,
        }
        cls.js_files = {
            ED.CHAIN_JS_FILE: entrancer_dir / ED.CHAIN_JS_FILE,
            "hypnomix_device.js": hypnomix_dir / "hypnomix_device.js",
            "hypnomix_probe.js": hypnomix_dir / "hypnomix_probe.js",
            "hypnomix_master.js": hypnomix_dir / "hypnomix_master.js",
            "hypnomix_align.js": align_dir / "hypnomix_align.js",
            MCD.JS_NAME: chat_dir / MCD.JS_NAME,
            MAD.JS_NAME: arr_dir / MAD.JS_NAME,
            MRD.JS_NAME: rem_dir / MRD.JS_NAME,
            MAB.JS_NAME: ab_dir / MAB.JS_NAME,
        }
        cls.patches = {}
        for name, path in cls.devices.items():
            raw = path.read_bytes()
            assert raw[:4] == b"ampf", name
            head, patch = D.read_amxd(path)
            cls.patches[name] = patch["patcher"]

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_zero_gen_objects_in_all_five_devices(self):
        for dev_name, patcher in self.patches.items():
            for scope, sub in _iter_patchers(patcher, dev_name):
                self.assertNotEqual(sub.get("classnamespace"), "dsp.gen", f"{scope} uses dsp.gen")
                for entry in sub.get("boxes", []):
                    bx = entry["box"]
                    txt = str(bx.get("text", ""))
                    self.assertFalse(
                        txt == "gen~" or txt.startswith("gen~ "),
                        f"{scope} box {bx.get('id')} uses gen~: {txt!r}",
                    )
                    self.assertNotEqual(bx.get("maxclass"), "codebox", f"{scope} contains a gen~ codebox")

    def test_every_patchline_has_valid_box_ids_and_inlet_outlet_bounds(self):
        for dev_name, patcher in self.patches.items():
            for scope, sub in _iter_patchers(patcher, dev_name):
                boxes = {b["box"]["id"]: b["box"] for b in sub.get("boxes", [])}
                self.assertEqual(len(boxes), len(sub.get("boxes", [])), f"duplicate box IDs in {scope}")
                for pl in sub.get("lines", []):
                    src_id, src_out = pl["patchline"]["source"]
                    dst_id, dst_in = pl["patchline"]["destination"]
                    self.assertIn(src_id, boxes, f"{scope}: missing source {src_id}")
                    self.assertIn(dst_id, boxes, f"{scope}: missing destination {dst_id}")
                    sbox, dbox = boxes[src_id], boxes[dst_id]
                    if "numoutlets" in sbox:
                        self.assertLess(
                            src_out, sbox["numoutlets"],
                            f"{scope}: {src_id} ({sbox.get('text')}) outlet {src_out} >= {sbox['numoutlets']}",
                        )
                    if "numinlets" in dbox:
                        self.assertLess(
                            dst_in, dbox["numinlets"],
                            f"{scope}: {dst_id} ({dbox.get('text')}) inlet {dst_in} >= {dbox['numinlets']}",
                        )

    def test_audio_passthrough_reaches_plugout_and_never_uses_bare_zero_line(self):
        for dev_name, patcher in self.patches.items():
            boxes = {b["box"]["id"]: b["box"] for b in patcher["boxes"]}
            plugin_id = next(bid for bid, bx in boxes.items() if bx.get("text") == "plugin~")
            plugout_id = next(bid for bid, bx in boxes.items() if bx.get("text") == "plugout~")

            # Check no bare `line~` (which initializes to 0.0 and mutes `*~` pass-throughs) exists anywhere
            for bid, bx in boxes.items():
                txt = str(bx.get("text", "")).strip()
                self.assertNotEqual(txt, "line~", f"{dev_name} {bid} uses bare 'line~' without initial argument")

            # Build MSP audio signal adjacency (including tapin~ -> tapout~ delay links for reachability)
            adj: dict[str, set[str]] = {bid: set() for bid in boxes}
            in_sources: dict[tuple[str, int], list[str]] = {}
            for pl in patcher["lines"]:
                s_id, s_out = pl["patchline"]["source"]
                d_id, d_in = pl["patchline"]["destination"]
                s_otypes = boxes[s_id].get("outlettype", [])
                s_type = s_otypes[s_out] if s_out < len(s_otypes) else ""
                if s_type in ("signal", "tapconnect") or boxes[s_id].get("text") == "plugin~":
                    adj[s_id].add(d_id)
                in_sources.setdefault((d_id, d_in), []).append(s_id)

            # BFS from plugin~ must reach plugout~
            seen = set()
            stack = [plugin_id]
            while stack:
                cur = stack.pop()
                if cur in seen:
                    continue
                seen.add(cur)
                stack.extend(adj.get(cur, ()))
            self.assertIn(plugout_id, seen, f"{dev_name}: plugin~ has no active MSP path to plugout~")

            # Both left (inlet 0) and right (inlet 1) of plugout~ must receive signal cords
            self.assertTrue(in_sources.get((plugout_id, 0)), f"{dev_name}: plugout~ left inlet unwired")
            self.assertTrue(in_sources.get((plugout_id, 1)), f"{dev_name}: plugout~ right inlet unwired")

            # Every `*~ 1.` unity pass-through gain modulated on right inlet 1 by a `line~` must use `line~ 1.`
            for bid, bx in boxes.items():
                if bx.get("text") == "*~ 1.":
                    for mod_src in in_sources.get((bid, 1), []):
                        mod_txt = str(boxes[mod_src].get("text", ""))
                        if mod_txt.startswith("line~"):
                            self.assertEqual(
                                mod_txt, "line~ 1.",
                                f"{dev_name}: unity gain {bid} right inlet driven by {mod_txt!r} instead of 'line~ 1.'",
                            )

        # Also verify Probe and Main wire loadbang -> "1. 0" -> line~ 1.
        for dev_name in ("HypnomixProbe.amxd", "HypnomixMain.amxd"):
            p = self.patches[dev_name]
            boxes = {b["box"]["id"]: b["box"] for b in p["boxes"]}
            edges = {(l["patchline"]["source"][0], l["patchline"]["destination"][0]) for l in p["lines"]}
            lb_id = next(bid for bid, bx in boxes.items() if bx.get("text") == "loadbang")
            msg_id = next(bid for bid, bx in boxes.items() if bx.get("maxclass") == "message" and bx.get("text") == "1. 0")
            ln_id = next(bid for bid, bx in boxes.items() if bx.get("text") == "line~ 1.")
            self.assertIn((lb_id, msg_id), edges)
            self.assertIn((msg_id, ln_id), edges)

    def test_msp_signal_graph_has_zero_direct_signal_loops(self):
        """MSP rejects signal cycles unless broken by tapin~/tapout~ ('tapconnect'); prove strict DAG."""
        for dev_name, patcher in self.patches.items():
            boxes = {b["box"]["id"]: b["box"] for b in patcher["boxes"]}
            sig_adj: dict[str, set[str]] = {bid: set() for bid in boxes}
            for pl in patcher["lines"]:
                s_id, s_out = pl["patchline"]["source"]
                d_id, _ = pl["patchline"]["destination"]
                otypes = boxes[s_id].get("outlettype", [])
                otype = otypes[s_out] if s_out < len(otypes) else ""
                # Only 'signal' cords form single-sample MSP graph dependencies; 'tapconnect' breaks vectors
                if otype == "signal":
                    sig_adj[s_id].add(d_id)

            state: dict[str, int] = {}  # 0/missing=unvisited, 1=visiting, 2=done

            def dfs(node: str, trail: list[str]):
                state[node] = 1
                for nxt in sig_adj.get(node, ()):
                    if state.get(nxt) == 1:
                        self.fail(f"{dev_name}: illegal MSP signal cycle: {' -> '.join(trail + [nxt])}")
                    if state.get(nxt, 0) == 0:
                        dfs(nxt, trail + [nxt])
                state[node] = 2

            for bid in boxes:
                if state.get(bid, 0) == 0:
                    dfs(bid, [bid])

    def test_presentation_controls_are_wired_within_bounds_and_non_overlapping(self):
        interactive = {
            "live.dial", "live.menu", "live.tab", "live.numbox", "live.text", "message", "textedit", "umenu",
        }
        for dev_name, patcher in self.patches.items():
            dev_w = float(patcher["devicewidth"])
            dev_h = 169.0
            boxes = {b["box"]["id"]: b["box"] for b in patcher["boxes"]}
            connected_ids = set()
            for pl in patcher["lines"]:
                connected_ids.add(pl["patchline"]["source"][0])
                connected_ids.add(pl["patchline"]["destination"][0])

            pres_controls = []
            all_non_canvas = []
            for bid, bx in boxes.items():
                if bx.get("presentation") != 1 or "presentation_rect" not in bx:
                    continue
                x, y, w, h = [float(v) for v in bx["presentation_rect"]]
                self.assertGreaterEqual(x, 0.0, f"{dev_name} {bid} x < 0")
                self.assertGreaterEqual(y, 0.0, f"{dev_name} {bid} y < 0")
                self.assertLessEqual(x + w, dev_w, f"{dev_name} {bid} x+w={x + w} > {dev_w}")
                self.assertLessEqual(y + h, dev_h, f"{dev_name} {bid} y+h={y + h} > {dev_h}")

                cls = bx.get("maxclass")
                if cls in interactive:
                    self.assertIn(bid, connected_ids, f"{dev_name}: interactive {cls} {bid} has no patchlines")
                    pres_controls.append((bid, cls, (x, y, w, h)))
                if cls != "jsui":
                    all_non_canvas.append((bid, cls, (x, y, w, h)))

            # Check zero overlap among all non-canvas presentation widgets (controls + labels/comments)
            for i in range(len(all_non_canvas)):
                id1, c1, (x1, y1, w1, h1) = all_non_canvas[i]
                for j in range(i + 1, len(all_non_canvas)):
                    id2, c2, (x2, y2, w2, h2) = all_non_canvas[j]
                    overlaps = (x1 < x2 + w2) and (x2 < x1 + w1) and (y1 < y2 + h2) and (y2 < y1 + h1)
                    self.assertFalse(
                        overlaps,
                        f"{dev_name}: presentation overlap {id1} ({c1} {x1},{y1},{w1},{h1}) vs "
                        f"{id2} ({c2} {x2},{y2},{w2},{h2})",
                    )

    def test_a_jsui_canvas_never_hides_the_widgets_on_top_of_it(self):
        # Live 12 drew HypnoRemix's opaque card backdrop (the first box) over all 32 of its controls. Live draws widgets
        # listed before a jsui over it (Groove Drummer's opaque canvas, listed after its controls, shows them all), and
        # a jsui in Max's background layer sits behind everything.
        for dev_name, patcher in self.patches.items():
            boxes = [b["box"] for b in patcher["boxes"]]
            for i, bx in enumerate(boxes):
                if bx.get("maxclass") != "jsui" or bx.get("presentation") != 1 or bx.get("background") == 1:
                    continue
                x1, y1, w1, h1 = [float(v) for v in bx["presentation_rect"]]
                for j, o in enumerate(boxes):
                    if j <= i or o.get("presentation") != 1 or "presentation_rect" not in o:
                        continue
                    x2, y2, w2, h2 = [float(v) for v in o["presentation_rect"]]
                    if (x1 < x2 + w2) and (x2 < x1 + w1) and (y1 < y2 + h2) and (y2 < y1 + h1):
                        self.fail(f"{dev_name}: jsui {bx['id']} is listed before {o['id']} ({o.get('maxclass')}) and "
                                  "would hide it in Live; set \"background\": 1 on the jsui or list it after")

    def test_every_js_sidecar_is_es5_for_max_js_object(self):
        # Max's [js] object (Live 11/12) runs old JavaScript: `let`, `const`, `class`, arrow functions and template strings
        # stop the device script from loading at all, while Node.js (which the parse test uses) accepts them happily.
        from tests.test_m4l_v210_ableton_suite import _strip_js_comments_and_strings as strip
        for name, path in self.js_files.items():
            code = strip(path.read_text(encoding="utf-8"))
            with self.subTest(script=name):
                m = re.search(r"\b(?:let|const|class)\b|=>|`", code)
                self.assertIsNone(m, f"{name} uses modern-only JavaScript near: {code[max(0, (m.start() if m else 0) - 40):(m.end() if m else 0) + 20]!r}")

    def test_all_sidecar_js_files_parse_and_implement_every_patch_selector(self):
        try:
            problems = _jscheck.parse(self.js_files)
        except _jscheck.Missing as e:
            self.skipTest(str(e))
        self.assertEqual(problems, [], f"JavaScript syntax error in sidecar script: {problems}")

        funcs_by_file = {
            fname: _js_defined_functions(path.read_text(encoding="utf-8"))
            for fname, path in self.js_files.items()
        }

        # Check every js / jsui box across all patchers & subpatchers has its sidecar file in the same folder
        # and defines every message selector sent to it
        for dev_name, patcher in self.patches.items():
            dev_dir = self.devices[dev_name].parent
            send_selectors: dict[str, set[str]] = {}

            # Pass 1: collect send/receive wireless selectors (e.g. prepend floating -> s ---hypnomixfloat)
            for _, sub in _iter_patchers(patcher, dev_name):
                boxes = {b["box"]["id"]: b["box"] for b in sub.get("boxes", [])}
                for pl in sub.get("lines", []):
                    s_bx = boxes[pl["patchline"]["source"][0]]
                    d_bx = boxes[pl["patchline"]["destination"][0]]
                    s_txt = str(s_bx.get("text", ""))
                    d_txt = str(d_bx.get("text", ""))
                    if s_txt.startswith("prepend ") and d_txt.startswith("s "):
                        chan = d_txt.split()[1]
                        sel = s_txt.split()[1]
                        send_selectors.setdefault(chan, set()).add(sel)

            # Pass 2: verify every js and jsui box
            for scope, sub in _iter_patchers(patcher, dev_name):
                boxes = {b["box"]["id"]: b["box"] for b in sub.get("boxes", [])}
                for bid, bx in boxes.items():
                    js_file = None
                    if bx.get("maxclass") == "jsui":
                        js_file = bx.get("filename")
                    elif str(bx.get("text", "")).startswith("js "):
                        js_file = str(bx["text"]).split()[1]
                    if not js_file:
                        continue

                    self.assertTrue(
                        (dev_dir / js_file).is_file(),
                        f"{scope} {bid} references missing sidecar {js_file} in {dev_dir}",
                    )
                    defined = funcs_by_file[js_file]
                    has_anything = "anything" in defined

                    # Trace 1-2 hops upstream into inlet 0 of this js/jsui box
                    in_preds = [
                        pl["patchline"]["source"][0]
                        for pl in sub.get("lines", [])
                        if pl["patchline"]["destination"] == [bid, 0]
                    ]
                    expanded_preds = list(in_preds)
                    for pid in in_preds:
                        if boxes[pid].get("text") == "deferlow":
                            expanded_preds.extend(
                                pl["patchline"]["source"][0]
                                for pl in sub.get("lines", [])
                                if pl["patchline"]["destination"][0] == pid
                            )

                    for pid in expanded_preds:
                        ptxt = str(boxes[pid].get("text", ""))
                        pcls = boxes[pid].get("maxclass")
                        sel = None
                        if ptxt == "live.thisdevice":
                            sel = "bang"
                        elif ptxt.startswith("prepend "):
                            sel = ptxt.split()[1]
                        elif ptxt.startswith("t ") and ptxt.split()[1] not in ("b", "f", "i", "l", "s"):
                            sel = ptxt.split()[1]
                        elif pcls == "message" and ptxt and " " not in ptxt:
                            sel = ptxt
                        elif ptxt.startswith("r "):
                            chan = ptxt.split()[1]
                            for wsel in send_selectors.get(chan, ()):
                                self.assertIn(wsel, defined, f"{scope}->{js_file} missing wireless handler {wsel}()")
                        if sel and not (sel not in defined and has_anything):
                            self.assertIn(sel, defined, f"{scope}->{js_file} missing handler function {sel}()")

        # Explicit check: Hypnomix Align floating subpatcher uses hypnomix_align.js and defines floating()
        self.assertIn("floating", funcs_by_file["hypnomix_align.js"])
        align_sub_jsui = [
            sb["box"]["filename"]
            for b in self.patches["Hypnomix Align.amxd"]["boxes"]
            if "patcher" in b["box"]
            for sb in b["box"]["patcher"]["boxes"]
            if sb["box"].get("maxclass") == "jsui"
        ]
        self.assertEqual(align_sub_jsui, ["hypnomix_align.js"])

    def test_master_js_async_build_while_playing_and_jsliveapi_guards(self):
        runner = _jscheck.need_runner(self)
        harness = r"""
var OUT = [], CALLS = [], TASKS = [], NEXT = 10;
var max = { launchbrowser: function () {} };
function outlet() { OUT.push(Array.prototype.slice.call(arguments)); }
function arrayfromargs(a) { return Array.prototype.slice.call(a); }
function Task(fn, ctx) {
    var self = this;
    this.schedule = function (ms) { TASKS.push({ms: ms, fn: function () { fn.call(ctx || self); }}); };
    this.repeat = function () {};
    this.cancel = function () {};
}
function XMLHttpRequest() {
    this.open = function () {};
    this.send = function () {};
    this.abort = function () {};
}
function P_(n, lo, hi, v, isQ, items) {
    return {
        name: n, original_name: n, min: lo, max: hi, value: v, isQ: isQ ? 1 : 0, items: items || null, id: NEXT++,
        disp: function (x) {
            if (String(x).indexOf("e") >= 0 || String(x).indexOf("E") >= 0) {
                throw new Error("scientific notation passed to str_for_value: " + x);
            }
            return Number(x).toFixed(2);
        }
    };
}
function makeDev(nm, cls) {
    return {
        name: nm, class_name: cls, id: NEXT++, chains: cls == "AudioEffectGroupDevice" ? [
            {name: "DefaultPresetChain", devices: [{name: "OldDev", class_name: "StereoGain", id: NEXT++, params: [P_("Device On", 0, 1, 1, 1, ["off", "on"])]}], id: NEXT++}
        ] : null,
        params: [
            P_("Device On", 0, 1, 1, 1, ["off", "on"]),
            P_("Ratio", 0, 2, 0, 1, ["2", "4", "10"]),
            P_("Attack", 0, 5, 0, 0, null),
            P_("Gain", -24, 24, 0, 0, null),
            P_("Ceiling", -24, 0, -1, 0, null)
        ]
    };
}
var ME = {name: "HypnomixMain", class_name: "MxDeviceAudioEffect", params: [], id: 1, chains: null};
var MAIN = {name: "Main", devices: [ME], id: 2};
var SONG = {is_playing: 1, id: 3};
function resolve(path) {
    var t = path.split(" "), o = null, i = 0, canon = [];
    if (t[0] == "this_device") {
        o = ME; i = 1; canon = ["live_set", "master_track", "devices", String(MAIN.devices.indexOf(ME))];
        if (t[1] == "canonical_parent") { o = MAIN; i = 2; canon = ["live_set", "master_track"]; }
    } else if (t[0] == "live_set" && t[1] == "master_track") {
        o = MAIN; i = 2; canon = ["live_set", "master_track"];
    } else if (t[0] == "live_set") {
        o = SONG; i = 1; canon = ["live_set"];
    }
    for (; i < t.length; i++) {
        var k = t[i];
        if (k == "devices") { o = o.devices[parseInt(t[++i])]; canon.push("devices", t[i]); }
        else if (k == "chains") { o = o.chains[parseInt(t[++i])]; canon.push("chains", t[i]); }
        else if (k == "parameters") { o = o.params[parseInt(t[++i])]; canon.push("parameters", t[i]); }
        if (!o) return [null, ""];
    }
    return [o, canon.join(" ")];
}
function LiveAPI(path) {
    var r = resolve(path), o = r[0];
    this.id = o ? String(o.id) : "0";
    this.unquotedpath = r[1];
    this.getcount = function (k) { return k == "parameters" ? o.params.length : (o[k] || []).length; };
    this.get = function (k) {
        if (k == "can_have_chains") return [o.chains ? 1 : 0];
        if (k == "is_quantized") return [o.isQ];
        if (k == "value_items") {
            if (!o.isQ) throw new Error("Only quantized parameters have value items");
            return o.items || [];
        }
        if (k == "is_enabled") return [1];
        return [o[k]];
    };
    this.set = function (k, v) { o[k] = v; };
    this.call = function (fn, a, b) {
        CALLS.push([fn, a]);
        if (fn == "delete_chain") throw new Error("RackDevice has no delete_chain");
        if (fn == "str_for_value") return o.disp(a);
        if (fn == "stop_playing") { SONG.is_playing = 0; return; }
        if (fn == "continue_playing") { SONG.is_playing = 1; return; }
        if (fn == "delete_device") { o.devices.splice(a, 1); return; }
        if (fn == "insert_device") {
            var cls = a == "Audio Effect Rack" ? "AudioEffectGroupDevice" : (a == "Limiter" ? "Limiter" : "Eq8");
            var d = makeDev(a, cls);
            o.devices.splice(b, 0, d);
            return ["id", d.id];
        }
        if (fn == "insert_chain") { o.chains.push({name: "Chain", devices: [], id: NEXT++}); return; }
    };
}
"""
        test_body = r"""
TASKS = [];
bang();
// Test shown() directly with sub-1e-6 scientific notation float
var dummyParam = new LiveAPI("this_device");
var pTest = P_("Gain", -24, 24, 0, 0, null);
MAIN.devices[0].params.push(pTest);
var lp = new LiveAPI("this_device parameters 0");
shown(lp, 5.960464477539062e-7);
setItem(lp, 30);

CALLS = [];
build();
var stepIntervals = [];
while (TASKS.length > 0) {
    var item = TASKS.shift();
    stepIntervals.push(item.ms);
    item.fn();
}
print(JSON.stringify({
    calls: CALLS.map(function (c) { return c[0]; }),
    intervals: stepIntervals,
    devs: MAIN.devices.map(function (d) { return d.name; }),
    stageCount: MAIN.devices[0].chains[0].devices.length,
    playingEnd: SONG.is_playing
}));
"""
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "master_test.js"
            f.write_text(harness + "\n" + MC.script() + "\n" + test_body, encoding="utf-8")
            res = subprocess.run(runner + [str(f)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["calls"][0], "stop_playing")
        self.assertNotIn("delete_chain", out["calls"])
        self.assertEqual(out["calls"][-1], "continue_playing")
        self.assertEqual(out["devs"], ["HypnoMix Master", "HypnomixMain"])
        self.assertEqual(out["stageCount"], 6)
        self.assertEqual(out["playingEnd"], 1)
        self.assertTrue(all(ms == 65 for ms in out["intervals"]), out["intervals"])
        self.assertGreaterEqual(len(out["intervals"]), 6)

    def test_entrancer_unfold_chain_js_builds_editable_rack_and_zeroes_internal_mix(self):
        runner = _jscheck.need_runner(self)
        harness = r"""
var OUT = [], CALLS = [], TASKS = [], NEXT = 100;
var max = {};
var messagename = "";
function outlet() { OUT.push(Array.prototype.slice.call(arguments)); }
function arrayfromargs(a) { return Array.prototype.slice.call(a); }
function Task(fn, ctx) {
    var self = this;
    this.schedule = function (ms) { TASKS.push({ms: ms, fn: function () { fn.call(ctx || self); }}); };
    this.cancel = function () {};
}
function P_(n, lo, hi, v, isQ, items) {
    return {
        name: n, original_name: n, min: lo, max: hi, value: v, isQ: isQ ? 1 : 0, items: items || null, id: NEXT++,
        disp: function (x) { return Number(x).toFixed(2); }
    };
}
function makeDev(nm) {
    return {
        name: nm, class_name: nm == "Audio Effect Rack" ? "AudioEffectGroupDevice" : nm, id: NEXT++,
        chains: nm == "Audio Effect Rack" ? [{name: "Chain", devices: [], id: NEXT++}] : null,
        params: [P_("Device On", 0, 1, 1, 1, ["off", "on"]), P_("Dry/Wet", 0, 100, 0, 0, null)]
    };
}
var ME = {name: "HypnoMix Entrancer", class_name: "MxDeviceAudioEffect", params: [], id: 10, chains: null};
var TRACK = {name: "Synth Bus", devices: [ME], id: 11};
var SONG = {is_playing: 1, id: 12};
function resolve(path) {
    var t = path.split(" "), o = null, i = 0, canon = [];
    if (t[0] == "this_device") {
        o = ME; i = 1; canon = ["live_set", "tracks", "0", "devices", String(TRACK.devices.indexOf(ME))];
        if (t[1] == "canonical_parent") { o = TRACK; i = 2; canon = ["live_set", "tracks", "0"]; }
    } else if (t[0] == "live_set" && t[1] == "tracks") {
        o = TRACK; i = 3; canon = ["live_set", "tracks", "0"];
    } else if (t[0] == "live_set") {
        o = SONG; i = 1; canon = ["live_set"];
    }
    for (; i < t.length; i++) {
        var k = t[i];
        if (k == "devices") { o = o.devices[parseInt(t[++i])]; canon.push("devices", t[i]); }
        else if (k == "chains") { o = o.chains[parseInt(t[++i])]; canon.push("chains", t[i]); }
        else if (k == "parameters") { o = o.params[parseInt(t[++i])]; canon.push("parameters", t[i]); }
        if (!o) return [null, ""];
    }
    return [o, canon.join(" ")];
}
function LiveAPI(path) {
    var r = resolve(path), o = r[0];
    this.id = o ? String(o.id) : "0";
    this.unquotedpath = r[1];
    this.getcount = function (k) { return k == "parameters" ? o.params.length : (o[k] || []).length; };
    this.get = function (k) {
        if (k == "can_have_chains") return [o.chains ? 1 : 0];
        if (k == "is_quantized") return [o.isQ];
        if (k == "value_items") return o.items || [];
        return [o[k]];
    };
    this.set = function (k, v) { o[k] = v; };
    this.call = function (fn, a, b) {
        CALLS.push([fn, a]);
        if (fn == "delete_chain") throw new Error("delete_chain forbidden");
        if (fn == "str_for_value") return o.disp(a);
        if (fn == "stop_playing") { SONG.is_playing = 0; return; }
        if (fn == "continue_playing") { SONG.is_playing = 1; return; }
        if (fn == "delete_device") { o.devices.splice(a, 1); return; }
        if (fn == "insert_device") { var d = makeDev(a); o.devices.splice(b, 0, d); return ["id", d.id]; }
    };
}
"""
        body = r"""
TASKS = [];
bang();
messagename = "filter_pos"; anything(-0.35);
messagename = "reverb_mix"; anything(0.40);
messagename = "delay_mix"; anything(0.25);
messagename = "pump_depth"; anything(0.35);
unfold();
var intervals = [];
while (TASKS.length > 0) {
    var t = TASKS.shift();
    intervals.push(t.ms);
    t.fn();
}
var mixZeroSent = OUT.some(function (o) { return o[0] === 1 && o[1] === 0; });
print(JSON.stringify({
    devs: TRACK.devices.map(function (d) { return d.name; }),
    fxNames: TRACK.devices[0].chains[0].devices.map(function (d) { return d.name; }),
    intervals: intervals,
    mixZeroSent: mixZeroSent,
    playingEnd: SONG.is_playing
}));
"""
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "unfold_test.js"
            f.write_text(harness + "\n" + ED.chain_script() + "\n" + body, encoding="utf-8")
            res = subprocess.run(runner + [str(f)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["devs"], ["HypnoMix Performance Rack", "HypnoMix Entrancer"])
        self.assertGreaterEqual(len(out["fxNames"]), 10)
        self.assertIn("3-Band Isolator", out["fxNames"])
        self.assertIn("DJ Low-Pass 24dB", out["fxNames"])
        self.assertIn("Shimmer & Hall Reverb", out["fxNames"])
        self.assertTrue(out["mixZeroSent"])
        self.assertEqual(out["playingEnd"], 1)
        self.assertTrue(all(ms == 60 for ms in out["intervals"]), out["intervals"])

    def test_device_jump_clamps_loop_brace_inside_song_length_and_align_handles_floating(self):
        runner = _jscheck.need_runner(self)
        dev_js = self.js_files["hypnomix_device.js"].read_text(encoding="utf-8")
        align_js = self.js_files["hypnomix_align.js"].read_text(encoding="utf-8")

        dev_harness = r"""
var mgraphics = {
    init: function () {}, relative_coords: 0, autofill: 0, redraw: function () {},
    set_source_rgba: function () {}, rectangle: function () {}, fill: function () {},
    select_font_face: function () {}, set_font_size: function () {}, move_to: function () {},
    show_text: function () {}, text_measure: function () { return [20, 10]; }, rectangle_rounded: function () {}
};
var jsarguments = ["hypnomix_device.js"];
function Task() { this.repeat = function () {}; this.cancel = function () {}; }
function XMLHttpRequest() { this.open = function () {}; this.send = function () {}; }
var SONG = { song_length: 64.0, loop_start: 8.0, loop_length: 8.0, current_song_time: 0.0 };
function LiveAPI(path) {
    this.id = "1";
    this.getcount = function (k) { return k == "tracks" ? 1 : 0; };
    this.get = function (k) {
        if (k == "name") return ["Vox"];
        if (k == "arrangement_clips") return [];
        return [SONG[k]];
    };
    this.set = function (k, v) {
        if (k == "loop_start" && v >= SONG.song_length) {
            throw new Error("Cannot set the Loopstart behind the Songlength");
        }
        SONG[k] = v;
    };
    this.call = function () {};
}
"""
        with tempfile.TemporaryDirectory() as td:
            f1 = Path(td) / "dev_jump.js"
            f1.write_text(
                dev_harness + "\n" + dev_js + "\n"
                "bang(); jump({track: 'Vox', start: 96.0, end: 104.0});\n"
                "print(JSON.stringify(SONG));\n",
                encoding="utf-8",
            )
            r1 = subprocess.run(runner + [str(f1)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            song_state = json.loads(r1.stdout.strip().splitlines()[-1])
            self.assertLess(song_state["loop_start"], song_state["song_length"])
            self.assertLessEqual(song_state["loop_start"] + song_state["loop_length"], song_state["song_length"])

            f2 = Path(td) / "align_float.js"
            f2.write_text(
                dev_harness + "\n" + align_js + "\n"
                "floating(1); var a1 = active(); floating(0); var a0 = active();\n"
                "print(JSON.stringify([a1, a0]));\n",
                encoding="utf-8",
            )
            r2 = subprocess.run(runner + [str(f2)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            self.assertEqual(json.loads(r2.stdout.strip().splitlines()[-1]), [False, True])


if __name__ == "__main__":
    unittest.main()
