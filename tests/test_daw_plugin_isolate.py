"""Tests for targeted single-plugin crash detection (.ips) and isolation in safe snapshots."""
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from hypnomix.app import daw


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
      <Processor id="11" name="Pro-Q 3" active="1" type="audiounit" unique-id="aufx-FQ3p-FabF"/>
      <Processor id="12" name="Ozone 12" active="0" type="audiounit" unique-id="aufx-ZBOZ-iZtp"/>
      <Processor id="13" name="ValhallaVintageVerb" active="1" type="audiounit" unique-id="aufx-V3V2-Valh"/>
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
                    {"name": "iZOzone12Core", "path": "/Library/Audio/Plug-Ins/Components/iZOzone12AUHook.component/Contents/Resources/iZOzone12Core.bundle/Contents/MacOS/iZOzone12Core"},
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
            self.assertEqual(plug, "Ozone 12")

            safe_p, affected = daw.write_safe_snapshot(sess, strip_ids=[plug], mode="isolate")
            self.assertEqual(safe_p.name, "Song (Without Ozone 12).ardour")
            self.assertEqual(affected, ["Ozone 12"])

            root = ET.parse(safe_p).getroot()
            procs = [(p.get("name"), p.get("active")) for p in root.iter("Processor")]
            self.assertEqual(procs, [("Pro-Q 3", "1"), ("ValhallaVintageVerb", "1")])


if __name__ == "__main__":
    unittest.main()
