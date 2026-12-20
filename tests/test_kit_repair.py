"""Drum kits an older import loaded into `a-fluidsynth` as a `.sf2` that was never written (only the `.sfz` kit
exists) play silence: the write-time guard and `repair_missing_kits` point them at the kit that is there."""
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hypnomix.project import drum_kit as DK  # noqa: E402

SESSION = """<?xml version="1.0" encoding="UTF-8"?>
<Session version="7004" name="T">
  <Routes>
    <Route id="1" name="Kit">
      <Processor id="318" name="1-Fly Situation Kit (10/10 Ableton kit samples)" active="1" type="lv2"
                 unique-id="urn:ardour:a-fluidsynth" count="1" custom="0">
        <lv2 last-preset-uri="" state-dir="state1">
          <State><Value property="urn:ardour:a-fluidsynth:sf2file" type="http://lv2plug.in/ns/ext/atom#Path"
                        value="externals/1-fly-situation-kit-kit.sf2"/></State>
        </lv2>
      </Processor>
      <Processor id="400" name="Clean Kit" active="1" type="lv2" unique-id="urn:ardour:a-fluidsynth" count="1" custom="0">
        <lv2><State><Value property="urn:ardour:a-fluidsynth:sf2file" type="http://lv2plug.in/ns/ext/atom#Path"
                           value="externals/default-drum-kit.sf2"/></State></lv2>
      </Processor>
    </Route>
  </Routes>
</Session>
"""


class KitRepairTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.d = Path(self.td.name)
        (self.d / "externals").mkdir()
        (self.d / "externals/1-fly-situation-kit-kit.sfz").write_text("<region> sample=x.wav\n", encoding="utf-8")
        (self.d / "externals/default-drum-kit.sf2").write_bytes(b"RIFF")
        self.sess = self.d / "T.ardour"
        self.sess.write_text(SESSION, encoding="utf-8")

    def tearDown(self):
        self.td.cleanup()

    def test_dry_run_reports_without_changing(self):
        before = self.sess.read_text(encoding="utf-8")
        fixes = DK.repair_missing_kits(self.sess, apply=False)
        self.assertEqual(fixes, [("1-Fly Situation Kit (10/10 Ableton kit samples)",
                                  "externals/1-fly-situation-kit-kit.sf2", "externals/1-fly-situation-kit-kit.sfz")])
        self.assertEqual(self.sess.read_text(encoding="utf-8"), before)
        self.assertFalse((self.d / "T.ardour.pre-kit-repair.bak").exists())

    def test_repair_switches_to_sfizz_and_keeps_working_kits(self):
        fixes = DK.repair_missing_kits(self.sess)
        self.assertEqual(len(fixes), 1)
        self.assertTrue((self.d / "T.ardour.pre-kit-repair.bak").exists())
        procs = {p.get("id"): p for p in ET.parse(self.sess).getroot().iter("Processor")}
        fixed = procs["318"]
        self.assertEqual(fixed.get("unique-id"), DK.SFIZZ_URI)
        vals = list(fixed.find("lv2/State"))
        self.assertEqual([(v.get("property"), v.get("value")) for v in vals],
                         [(DK.SFIZZ_PROP_URI, "externals/1-fly-situation-kit-kit.sfz")])
        ttl = (self.d / "plugins/318/state1/state.ttl").read_text(encoding="utf-8")
        self.assertIn(DK.SFIZZ_PROP_URI, ttl)
        self.assertIn("1-fly-situation-kit-kit.sfz", ttl)
        # the Clean Kit's SoundFont is there: left alone
        self.assertEqual(procs["400"].get("unique-id"), DK.KIT_PLAYER_URI)
        # a second pass has nothing to do and writes no new backup
        self.assertEqual(DK.repair_missing_kits(self.sess), [])

    def test_missing_kit_with_no_sibling_is_left_alone(self):
        (self.d / "externals/1-fly-situation-kit-kit.sfz").unlink()
        self.assertEqual(DK.repair_missing_kits(self.sess), [])

    def test_unreadable_session_is_ignored(self):
        bad = self.d / "bad.ardour"
        bad.write_text("<Session", encoding="utf-8")
        self.assertEqual(DK.repair_missing_kits(bad), [])
        self.assertEqual(DK.repair_missing_kits(self.d / "nope.ardour"), [])

    def test_attach_uses_the_kit_file_that_exists(self):
        rt = ET.Element("Route")
        ET.SubElement(rt, "Processor", {"type": "amp"})
        n = iter(range(900, 999))
        p = DK.attach_default_kit(rt, lambda: next(n), "externals/1-fly-situation-kit-kit.sf2", label="Kit",
                                  session_dir=self.d)
        self.assertEqual(p.get("unique-id"), DK.SFIZZ_URI)
        self.assertEqual(p.find("lv2/State/Value").get("value"), "externals/1-fly-situation-kit-kit.sfz")
        self.assertEqual(p.find("lv2/State/Value").get("property"), DK.SFIZZ_PROP_URI)

    def test_attach_without_session_dir_is_unchanged(self):
        rt = ET.Element("Route")
        n = iter(range(900, 999))
        p = DK.attach_default_kit(rt, lambda: next(n), "externals/x-kit.sf2", label="Kit")
        self.assertEqual(p.get("unique-id"), DK.KIT_PLAYER_URI)
        self.assertEqual(p.find("lv2/State/Value").get("value"), "externals/x-kit.sf2")


if __name__ == "__main__":
    unittest.main()
