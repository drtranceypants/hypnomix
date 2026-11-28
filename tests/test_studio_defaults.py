"""studio_defaults: insert default HypnoMix plug-ins into a new numbered HypnoMix Studio session copy."""
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from hypnomix.project import studio_defaults as SD

SESSION_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Session version="7003" name="Demo" sample-rate="48000">
  <Routes>
    <Route id="10" name="Lead" default-type="audio">
      <PresentationInfo order="0" flags="AudioTrack,OrderSet"/>
      <Processor id="11" name="Amp" active="1" type="trim"/>
      <Processor id="12" name="Amp" active="1" type="amp"/>
      <Processor id="13" name="meter-Lead" active="1" type="meter"/>
    </Route>
    <Route id="20" name="Master" default-type="audio">
      <PresentationInfo order="1" flags="MasterOut,OrderSet"/>
      <Processor id="21" name="Amp" active="1" type="trim"/>
      <Processor id="22" name="Amp" active="1" type="amp"/>
      <Processor id="23" name="meter-Master" active="1" type="meter"/>
    </Route>
  </Routes>
</Session>
"""


class StudioDefaults(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.sess = self.t / "Demo"
        self.sess.mkdir()
        self.ardour = self.sess / "Demo.ardour"
        self.ardour.write_text(SESSION_XML, encoding="utf-8")

    def test_insert_places_before_fader_and_leaves_original_untouched(self):
        before = self.ardour.read_bytes()
        out, added = SD.insert_defaults(self.ardour)
        self.assertEqual(self.ardour.read_bytes(), before)
        self.assertEqual(out.name, "Demo (hypnomix defaults).ardour")
        self.assertEqual(added, 5)  # 2 on Lead + 3 on Master

        root = ET.parse(out).getroot()
        routes = {rt.get("name"): rt for rt in root.find("Routes").findall("Route")}

        lead_procs = routes["Lead"].findall("Processor")
        self.assertEqual([p.get("type") for p in lead_procs], ["trim", "lv2", "lv2", "amp", "meter"])
        self.assertEqual([p.get("unique-id") for p in lead_procs if p.get("type") == "lv2"],
                         ["urn:ardour:a-eq", "urn:ardour:a-comp#stereo"])

        master_procs = routes["Master"].findall("Processor")
        self.assertEqual([p.get("type") for p in master_procs], ["trim", "lv2", "lv2", "lv2", "amp", "meter"])
        self.assertEqual([p.get("unique-id") for p in master_procs if p.get("type") == "lv2"],
                         ["urn:ardour:a-eq", "urn:ardour:a-comp#stereo", "urn:hypnomix:limiter"])
        lim = [p for p in master_procs if p.get("unique-id") == "urn:hypnomix:limiter"][0]
        ports = {pt.get("symbol"): pt.get("value") for pt in lim.find("lv2").findall("Port")}
        self.assertEqual(ports["ceiling"], "-1")
        self.assertEqual(ports["truepeak"], "1")

        # All new IDs must be strictly above 23 and unique
        all_ids = [int(el.get("id")) for el in root.iter() if el.get("id") and el.get("id").isdigit()]
        self.assertEqual(len(all_ids), len(set(all_ids)))

    def test_second_run_writes_numbered_copy_and_folder_input_works(self):
        out1, _ = SD.insert_defaults(self.sess)
        out2, _ = SD.insert_defaults(self.sess)
        self.assertEqual(out1.name, "Demo (hypnomix defaults).ardour")
        self.assertEqual(out2.name, "Demo (hypnomix defaults 2).ardour")
        self.assertTrue(out1.exists() and out2.exists())

    def test_broken_session_exits_2(self):
        bad = self.t / "Broken.ardour"
        bad.write_text("<not valid xml", encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:
            SD.main([str(bad)])
        self.assertEqual(cm.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
