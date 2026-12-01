"""Tests ensuring Simple mode is retired and HypnoMix Studio always runs in Full layout."""
import json, re, shutil, subprocess, unittest
from pathlib import Path

from hypnomix.app import daw as DW

ROOT = Path(__file__).resolve().parent.parent
DAW = ROOT / "hypnomix" / "app" / "daw"
NODE = shutil.which("node")


class FullLayoutOnlyTests(unittest.TestCase):
    def test_simple_layout_controls_and_css_are_removed(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        for retired in ("layoutSwitch", "btnLayoutSimple", "btnLayoutFull", "simpleNotice", "HX_TEACHER"):
            self.assertNotIn(retired, html)

        css = (DAW / "css" / "app.css").read_text(encoding="utf-8")
        tour_css = (DAW / "css" / "tour.css").read_text(encoding="utf-8")
        for retired in ('data-layout="simple"', ".layout-seg", ".simple-notice"):
            self.assertNotIn(retired, css)
            self.assertNotIn(retired, tour_css)

        body = DW.page("tok123", "nonce456").decode("utf-8")
        self.assertNotIn("__TEACHER__", body)
        self.assertNotIn("HX_TEACHER", body)

    def test_js_modules_have_no_simple_mode_gates(self):
        for p in sorted((DAW / "js").glob("*.js")):
            src = p.read_text(encoding="utf-8")
            for retired in ("isSimple", "setLayout", "readLayout", "saveLayout", "simpleHiddenFeatures", "syncSimpleNotice", "layoutSwitch"):
                self.assertIsNone(re.search(rf"\b{retired}\b", src), f"{retired} still present in {p.name}")

    @unittest.skipUnless(NODE, "node is needed to run the JS state check")
    def test_store_and_session_view_always_open_full_capabilities(self):
        store_js = json.dumps(str(DAW / "js" / "store.js"))
        takes_js = json.dumps(str(DAW / "js" / "takes.js"))
        script = f"""
const fs = require('fs'), vm = require('vm');
const HX = {{
  on: () => {{}}, emit: () => {{}},
  mcp: {{ connected: false, tools: [] }},
  prefs: {{ get: () => null, set: () => {{}} }},
  renderArrangeHeaders: () => {{}},
  arrange: {{}},
}};
const ctx = vm.createContext({{
  window: {{ HX }},
  HX,
  localStorage: {{ getItem: () => 'simple', setItem: () => {{}} }},
  Map, Set, Promise, Object, Array, Number, String, Boolean, Math, JSON, Date,
  setTimeout, clearTimeout,
}});
vm.runInContext(fs.readFileSync({store_js}, 'utf8'), ctx);
vm.runInContext(fs.readFileSync({takes_js}, 'utf8'), ctx);
HX.S.session = {{
  sampleRate: 48000, tempo: 120,
  tracks: [{{ id: 't1', name: 'Vox', showTakes: true, clips: [], devices: [], sends: [] }}],
  returns: [{{ id: 'r1', name: 'Rev', isReturn: true, clips: [], devices: [], sends: [] }}],
  master: {{ id: 'master', name: 'Master', isMaster: true, clips: [], devices: [], sends: [] }},
}};
HX.takes.data['t1'] = {{ takes: [{{ id: 'k1', name: 'Take 1' }}] }};
console.log(JSON.stringify({{
  hasIsSimple: 'isSimple' in HX,
  hasLayoutState: 'layout' in HX.S.ui,
  allTrackIds: HX.allTracks().map((t) => t.id),
  takeRows: HX.takes.rows(HX.S.session.tracks[0], 0).length,
}}));
"""
        p = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=10, encoding="utf-8")
        self.assertEqual(p.returncode, 0, p.stderr)
        res = json.loads(p.stdout)
        self.assertFalse(res["hasIsSimple"])
        self.assertFalse(res["hasLayoutState"])
        self.assertEqual(res["allTrackIds"], ["t1", "r1", "master"])
        self.assertEqual(res["takeRows"], 1)


if __name__ == "__main__":
    unittest.main()
