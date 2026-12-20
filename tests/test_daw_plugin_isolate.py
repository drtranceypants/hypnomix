"""Tests for targeted single-plugin crash detection (.ips) and isolation in safe snapshots."""
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from hypnomix.app import daw
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)


class TestPluginCrashIsolation(unittest.TestCase):
    def test_ips_detects_crashing_plugin_and_isolates_only_that_plugin(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            sess = td_p / "Song.ardour"
            sess.write_text(
                """<?xml version="1.0" encoding="UTF-8"?>
<Session version="7004" name="Song" sample-rate="48000">
  <Routes>
    <Route id="10" name="Master">
      <Processor id="11" name="Channel EQ 3" active="1" type="audiounit" unique-id="aufx-CEQ3-Test"/>
      <Processor id="12" name="Master Suite 12" active="0" type="audiounit" unique-id="aufx-MS12-Test"/>
      <Processor id="13" name="Hall Verb" active="1" type="audiounit" unique-id="aufx-HVRB-Test"/>
    </Route>
  </Routes>
</Session>
""",
                encoding="utf-8",
            )
            ips_dir = td_p / "DiagnosticReports"
            ips_dir.mkdir()
            ips_body = {
                "faultingThread": 0,
                "usedImages": [
                    {"name": "libardour.dylib", "path": "/Applications/Hypnomix.app/Contents/Resources/engine/lib/libardour.dylib"},
                    {"name": "izMasterSuite12Core", "path": "/Library/Audio/Plug-Ins/Components/izMasterSuite12AUHook.component/Contents/Resources/izMasterSuite12Core.bundle/Contents/MacOS/izMasterSuite12Core"},
                ],
                "threads": [
                    {"frames": [{"imageIndex": 1}, {"imageIndex": 0}]}
                ],
            }
            (ips_dir / "hypnomix-engine-2026-12-10-044717.ips").write_text(
                '{"app_name":"hypnomix-engine"}\n' + json.dumps(ips_body),
                encoding="utf-8",
            )

            plug = daw._detect_crashed_plugin_from_ips(session_path=sess, report_dir=ips_dir)
            self.assertEqual(plug, "Master Suite 12")

            safe_p, affected = daw.write_safe_snapshot(sess, strip_ids=[plug], mode="isolate")
            self.assertEqual(safe_p.name, "Song (Without Master Suite 12).ardour")
            self.assertEqual(affected, ["Master Suite 12"])

            root = ET.parse(safe_p).getroot()
            procs = [(p.get("name"), p.get("active")) for p in root.iter("Processor")]
            self.assertEqual(procs, [("Channel EQ 3", "1"), ("Hall Verb", "1")])


JS = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw" / "js"


class TestPartialPluginStateIsolation(unittest.TestCase):
    """A device whose state is half-sent (missing, null or text values) must not throw out of its visualizer, which
    would stop the device bar redrawing every card after it."""

    def test_stock_visualizers_survive_partial_and_null_params(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node is required")
        from tests.test_daw_stock_visualizers import _run_node
        out = _run_node(r"""
const host = document.createElement('div'); document.body.append(host);
const errs = [];
HX.log = (src, text) => errs.push(String(text));
const names = [['ACE Compressor', 'comp'], ['Turnaround', 'hx'], ['Some VST', 'plugin'], ['Tuner', 'tuner'],
  ['EQ Eight', 'eq'], ['Auto Filter', 'filter'], ['ACE Delay', 'delay'], ['The Entrancer', 'hx']];
const shapes = [
  null,
  [null, { n: 'Mix' }, { n: 'Freq', v: NaN }, { n: 'Gain', v: null, min: null, max: null }, { v: 3 }],
  [{ n: 'Threshold', v: 'abc' }, { n: 'Ratio', v: undefined }, { n: 'Phrase', v: 'x' }],
];
let mountedKinds = 0;
for (const params of shapes) {
  for (const [name, kind] of names) {
    const d = { id: 'x', name, kind, on: true, params };
    const tr = { id: 't', name: 'T', devices: [d] };
    let h = null;
    try { h = HX.stockVis.mount(host, tr, d, { deviceIndex: 0, allowFallback: true }); }
    catch (e) { errs.push('mount ' + name + ': ' + e.message); continue; }
    if (!h) continue;
    mountedKinds++;
    try { h.sync(); } catch (e) { errs.push('sync threw ' + name + ': ' + e.message); }
    Array.from(_rafQueue.values()).forEach((fn) => fn(2000));
    h.destroy();
  }
}
const win = HX.stockVis.turnaroundWindows({ params: [{ n: 'Phrase', v: 'x' }, null] }, 0, 8);
return { errs, mountedKinds, left: HX.stockVis.mountedCount, phrase: win.phrase, nWin: win.windows.length };
""")
        self.assertEqual(out["errs"], [])
        self.assertGreaterEqual(out["mountedKinds"], 20)
        self.assertEqual(out["left"], 0)
        self.assertEqual(out["phrase"], 4)       # a text Phrase reads as the default, not NaN
        self.assertGreater(out["nWin"], 0)

    def test_plugin_health_keeps_saved_choices_when_the_browser_copy_is_damaged(self):
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node is required")
        script = """
global.window = global;
global.localStorage = { getItem: () => '{"not": "a list"}', setItem() {}, removeItem() {} };
global.HX = { on() {}, prefs: { get: (k) => (k === 'pluginHealthKeptOff' ? ['blocklisted:Old Comp'] : null), set() {} } };
require(process.argv[1]);
const PH = HX.pluginHealth;
const text = PH.describeIssue(null);
console.log(JSON.stringify({ kept: PH.seen.has('blocklisted:Old Comp'), text }));
"""
        r = subprocess.run([node, "-e", script, str(JS / "plugin_health.js")], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertTrue(out["kept"])
        self.assertIn("Your session is safe.", out["text"])


if __name__ == "__main__":
    unittest.main()
