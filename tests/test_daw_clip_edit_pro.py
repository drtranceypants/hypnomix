"""Ableton Live 12 Audio Clip Editing (Reverse, Transpose/Detune, Fade Handles & Crossfade) tests."""
import json
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"
WIKI_DAW = ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html"
APP_MD = ROOT / "docs" / "APP.md"


def run_node(js_code: str) -> dict:
    proc = subprocess.run(
        ["node"],
        input=js_code,
        capture_output=True,
        text=True, encoding="utf-8",
        check=True, timeout=_timeouts.scaled(120),
    )
    return json.loads(proc.stdout.strip())


class TestDawClipEditPro(unittest.TestCase):
    def test_clip_inspector_controls_and_shortcuts_present(self):
        devices_js = (DAW / "js" / "devices.js").read_text(encoding="utf-8")
        arrange_js = (DAW / "js" / "arrange.js").read_text(encoding="utf-8")
        app_js = (DAW / "js" / "app.js").read_text(encoding="utf-8")
        shortcuts_js = (DAW / "js" / "shortcuts.js").read_text(encoding="utf-8")

        for token in ("#clipRevBtn", "#clipPitch", "#clipDetune", "#clipFadeIn", "#clipFadeOut"):
            self.assertIn(token, devices_js, f"Missing {token} in devices.js")

        self.assertIn("↺", arrange_js, "Missing reversed badge in arrange.js")
        self.assertIn("bezierCurveTo", arrange_js, "Missing visual fade curves in arrange.js")
        self.assertIn("HX.reverseClip", app_js, "Missing R shortcut wiring in app.js")
        self.assertIn("binds: ['R']", shortcuts_js, "Missing R shortcut entry in shortcuts.js")
        self.assertIn("Mod+Alt+F", shortcuts_js, "Missing Alt+Cmd+F crossfade shortcut in shortcuts.js")

    def test_reverse_transpose_detune_and_fades_ops(self):
        regions_src = (DAW / "js" / "regions.js").read_text(encoding="utf-8")
        batchd_src = (DAW / "js" / "batchd.js").read_text(encoding="utf-8")
        script = f"""
var window = globalThis;
var document = {{ addEventListener: function () {{}}, body: {{ append: function () {{}} }} }};
var LOGS = [];
var COMMITS = [];
var clip = {{ id: 'c1', kind: 'audio', name: 'Lead', start: 0, len: 8, fadeIn: 0, fadeOut: 0, reversed: false, pitch: 0, detune: 0, real: true }};
var track = {{ id: 't1', name: 'Vox', clips: [clip] }};
var HX = window.HX = {{
  S: {{ session: {{ name: 'Song', tempo: 120, sampleRate: 48000, tracks: [track] }}, ui: {{ bottom: 'clip', clipId: 'c1', trackId: 't1' }} }},
  T: {{}},
  mcp: {{ connected: false, tools: [], call: function () {{ return Promise.resolve({{}}); }} }},
  api: {{ inApp: false }},
  arrange: {{ dirty: false }},
  clamp: function (v, lo, hi) {{ return Math.max(lo, Math.min(hi, v)); }},
  beatsToSec: function (b) {{ return (b * 60) / 120; }},
  secToBeats: function (s) {{ return (s * 120) / 60; }},
  track: function (id) {{ return id === 't1' ? track : null; }},
  findClip: function (id) {{ return id === 'c1' ? {{ track: track, clip: clip }} : null; }},
  on: function () {{}},
  emit: function () {{}},
  log: function (src, msg) {{ LOGS.push([src, msg]); }},
  toast: function () {{}},
  commit: function (label, ops) {{
    COMMITS.push({{ label: label, ops: ops }});
    ops.forEach(function (op) {{
      var hd = HX.opHandlers[op.param];
      if (hd && hd.apply) hd.apply(op, op.after);
    }});
    return Promise.resolve();
  }},
}};
{regions_src}
{batchd_src}

// 1. Reverse toggle via HX.reverseClip
HX.reverseClip('c1');
var revAfter = clip.reversed;
var revOp = COMMITS[0].ops[0];
// Undo reverse
HX.opHandlers.regionReverse.apply(revOp, revOp.before);
var revUndone = clip.reversed;

// 2. Transpose (-48..+48) & Detune (-50..+50)
HX.opHandlers.clipPitch.apply({{ key: 'c1' }}, 99);
var pitchClampedHigh = clip.pitch;
HX.opHandlers.clipPitch.apply({{ key: 'c1' }}, -99);
var pitchClampedLow = clip.pitch;
HX.opHandlers.clipPitch.apply({{ key: 'c1' }}, 7);
var pitchDemoCall = HX.opHandlers.clipPitch.call({{ key: 'c1' }}, 7);

HX.opHandlers.clipDetune.apply({{ key: 'c1' }}, 80);
var detuneClampedHigh = clip.detune;
HX.opHandlers.clipDetune.apply({{ key: 'c1' }}, -12);
var detuneDemoCall = HX.opHandlers.clipDetune.call({{ key: 'c1' }}, -12);

// Connected live engine tool routing
HX.mcp.connected = true;
HX.mcp.tools = ['region_set_warp'];
var pitchWarpCall = HX.opHandlers.clipPitch.call({{ key: 'c1' }}, 7);
HX.mcp.tools = ['region_set_pitch'];
var pitchDirectCall = HX.opHandlers.clipPitch.call({{ key: 'c1' }}, 7);
HX.mcp.tools = [];
var pitchNoToolCall = HX.opHandlers.clipPitch.call({{ key: 'c1' }}, 7);

// 3. Fades (region_set_fades)
HX.opHandlers.regionFades.apply({{ key: 'c1' }}, {{ fin: 0.5, fout: 0.25 }});
var fadeCall = HX.opHandlers.regionFades.call({{ key: 'c1' }}, {{ fin: 0.5, fout: 0.25 }});

console.log(JSON.stringify({{
  revAfter: revAfter,
  revUndone: revUndone,
  revParam: revOp.param,
  pitchClampedHigh: pitchClampedHigh,
  pitchClampedLow: pitchClampedLow,
  pitchDemoCall: pitchDemoCall,
  detuneClampedHigh: detuneClampedHigh,
  detuneDemoCall: detuneDemoCall,
  pitchWarpCall: pitchWarpCall,
  pitchDirectCall: pitchDirectCall,
  pitchNoToolCall: pitchNoToolCall,
  fadeIn: clip.fadeIn,
  fadeOut: clip.fadeOut,
  fadeTool: fadeCall.tool,
  arrangeDirty: HX.arrange.dirty
}}));
"""
        res = run_node(script)
        self.assertTrue(res["revAfter"])
        self.assertFalse(res["revUndone"])
        self.assertEqual(res["revParam"], "regionReverse")
        self.assertEqual(res["pitchClampedHigh"], 48)
        self.assertEqual(res["pitchClampedLow"], -48)
        self.assertEqual(res["pitchDemoCall"]["tool"], "region_set_pitch")
        self.assertEqual(res["pitchDemoCall"]["args"]["semitones"], 7)
        self.assertEqual(res["detuneClampedHigh"], 50)
        self.assertEqual(res["detuneDemoCall"]["args"]["cents"], -12)
        self.assertEqual(res["pitchWarpCall"]["tool"], "region_set_warp")
        self.assertEqual(res["pitchDirectCall"]["tool"], "region_set_pitch")
        self.assertIsNone(res["pitchNoToolCall"])
        self.assertEqual(res["fadeIn"], 0.5)
        self.assertEqual(res["fadeOut"], 0.25)
        self.assertEqual(res["fadeTool"], "region_set_fades")
        self.assertTrue(res["arrangeDirty"])

    def test_docs_and_wiki_updated(self):
        wiki_text = WIKI_DAW.read_text(encoding="utf-8")
        app_md = APP_MD.read_text(encoding="utf-8")
        self.assertIn("Transpose", wiki_text)
        self.assertIn("Detune", wiki_text)
        self.assertIn("region_set_fades", wiki_text)
        self.assertIn("#clipRevBtn", app_md)
        self.assertIn("#clipPitch", app_md)
        self.assertIn("#clipDetune", app_md)


if __name__ == "__main__":
    unittest.main()
