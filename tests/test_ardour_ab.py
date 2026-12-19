"""Whole-song A | B: Apply All's snapshot gets a muted "(A)" twin of every track the fixes changed."""
import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from hypnomix.app import dawreview as DR
from hypnomix.project import ardour_ab as AB

XML = """<?xml version="1.0" encoding="UTF-8"?>
<Session version="7003" name="Song" sample-rate="48000" id-counter="500">
  <Sources>
    <Source name="Vox.wav" type="audio" id="100" origin="Vox.wav"/>
    <Source name="Gtr.wav" type="audio" id="101" origin="Gtr.wav"/>
  </Sources>
  <Routes>
    <Route version="7003" id="200" name="Vox" default-type="audio" audio-playlist="300">
      <PresentationInfo order="0" flags="AudioTrack,OrderSet"/>
      <IO name="Vox" id="210" direction="Output"><Port type="audio" name="Vox/audio_out 1"><Connection other="Master/audio_in 1"/></Port></IO>
      <Controllable name="mute" id="211" value="0"/>
      <MuteMaster mute-point="PreFader,PostFader" muted="0"/>
      <Processor id="201" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" id="202" value="1.0"/></Processor>
      <Processor id="203" name="EQ" active="1" type="lv2"/>
    </Route>
    <Route version="7003" id="220" name="Gtr" default-type="audio" audio-playlist="320">
      <PresentationInfo order="1" flags="AudioTrack,OrderSet"/>
      <Controllable name="mute" id="221" value="0"/>
      <Processor id="222" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" id="223" value="1.0"/></Processor>
    </Route>
  </Routes>
  <Playlists>
    <Playlist id="300" name="Vox" type="audio" orig-track-id="200">
      <Region id="400" name="Vox.1" start="a0" length="a96000@a0" source-0="100" master-source-0="100"/>
    </Playlist>
    <Playlist id="320" name="Gtr" type="audio" orig-track-id="220">
      <Region id="420" name="Gtr.1" start="a0" length="a96000@a0" source-0="101" master-source-0="101"/>
    </Playlist>
  </Playlists>
</Session>
"""


def make(tmp):
    orig = Path(tmp) / "Song.ardour"
    orig.write_text(XML, encoding="utf-8")
    fixed = Path(tmp) / "Song (HypnoMix).ardour"
    root = ET.fromstring(XML)
    root.find("./Sources/Source[@id='100']").set("name", "Vox (deess).wav")          # a repaired recording wired in
    root.find("./Routes/Route[@id='200']/Processor/Controllable").set("value", "0.8")   # and a fader move
    ET.ElementTree(root).write(fixed, encoding="UTF-8", xml_declaration=True)
    return orig, fixed


class Twins(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.orig, self.fixed = make(self.td.name)
        self.pairs = AB.add_ab_twins(self.orig, self.fixed)
        self.root = ET.parse(self.fixed).getroot()

    def tearDown(self):
        self.td.cleanup()

    def test_only_the_changed_track_gets_a_twin(self):
        names = [r.get("name") for r in self.root.findall("./Routes/Route")]
        self.assertEqual(names, ["Vox", "Gtr", "Vox (A)"])
        self.assertEqual([(p["b_name"], p["a_name"]) for p in self.pairs], [("Vox", "Vox (A)")])

    def test_ids_are_unique(self):
        ids = [x.get("id") for x in self.root.iter() if x.get("id")]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreater(int(self.root.get("id-counter")), max(int(i) for i in ids))

    def test_a_keeps_the_original_plugins_gain_sources_and_outputs(self):
        a = next(r for r in self.root.findall("./Routes/Route") if r.get("name") == "Vox (A)")
        self.assertEqual([p.get("name") for p in a.findall("Processor")], ["Amp", "EQ"])
        self.assertEqual(a.find("Processor/Controllable").get("value"), "1.0")           # the original gain, not the fixed 0.8
        self.assertEqual(a.find("IO/Port").get("name"), "Vox (A)/audio_out 1")
        self.assertEqual(a.find("IO/Port/Connection").get("other"), "Master/audio_in 1")
        pl = next(p for p in self.root.findall("./Playlists/Playlist") if p.get("id") == a.get("audio-playlist"))
        self.assertEqual(pl.get("name"), "Vox (A)")
        self.assertEqual(pl.get("orig-track-id"), a.get("id"))
        src = {s.get("id"): s.get("name") for s in self.root.findall("./Sources/Source")}
        self.assertEqual(src[pl.find("Region").get("source-0")], "Vox.wav")                  # the original recording
        self.assertEqual(src["100"], "Vox (deess).wav")                                      # B keeps the repaired one
        b_pl = next(p for p in self.root.findall("./Playlists/Playlist") if p.get("id") == "300")
        self.assertNotEqual(pl.find("Region").get("id"), b_pl.find("Region").get("id"))

    def test_a_is_muted_and_b_is_not(self):
        a = next(r for r in self.root.findall("./Routes/Route") if r.get("name") == "Vox (A)")
        self.assertEqual(a.find("Controllable[@name='mute']").get("value"), "1")
        self.assertEqual(a.find("MuteMaster").get("muted"), "1")
        b = next(r for r in self.root.findall("./Routes/Route") if r.get("name") == "Vox")
        self.assertEqual(b.find("MuteMaster").get("muted"), "0")

    def test_pairing_is_stored_in_the_route_and_the_sidecar(self):
        a = next(r for r in self.root.findall("./Routes/Route") if r.get("name") == "Vox (A)")
        self.assertEqual((a.get("hypnomix-ab"), a.get("hypnomix-ab-of")), ("A", "200"))
        side = json.loads(AB.pairs_path(self.fixed).read_text(encoding="utf-8"))
        self.assertEqual(side["pairs"], [dict(b_id="200", b_name="Vox", a_id=a.get("id"), a_name="Vox (A)")])
        self.assertEqual(DR.ab_pairs(str(self.fixed))["pairs"], side["pairs"])

    def test_running_twice_adds_nothing_more(self):
        AB.add_ab_twins(self.orig, self.fixed)
        self.assertEqual(len(ET.parse(self.fixed).getroot().findall("./Routes/Route")), 3)

    def test_second_apply_all_keeps_the_pairs_and_never_twins_a_twin(self):
        second = Path(self.td.name) / "Song (HypnoMix) 2.ardour"
        second.write_text(self.fixed.read_text(encoding="utf-8"), encoding="utf-8")   # the new snapshot copies the first
        AB.pairs_path(second).unlink(missing_ok=True)
        pairs = AB.add_ab_twins(self.fixed, second)
        self.assertEqual([(p["b_name"], p["a_name"]) for p in pairs], [("Vox", "Vox (A)")])
        names = [r.get("name") for r in ET.parse(second).getroot().findall("./Routes/Route")]
        self.assertEqual(names.count("Vox (A)"), 1)
        self.assertNotIn("Vox (A) (A)", names)
        self.assertEqual(DR.ab_pairs(str(second))["pairs"], pairs)

    def test_a_renamed_b_is_still_twinned_only_once(self):
        second = Path(self.td.name) / "Song (HypnoMix) 2.ardour"
        root = ET.parse(self.fixed).getroot()
        root.find("./Routes/Route[@id='200']").set("name", "Lead Vox")             # renamed between two Apply Alls
        ET.ElementTree(root).write(second, encoding="UTF-8", xml_declaration=True)
        AB.pairs_path(second).unlink(missing_ok=True)
        pairs = AB.add_ab_twins(self.fixed, second)
        twins = [r for r in ET.parse(second).getroot().findall("./Routes/Route") if r.get("hypnomix-ab-of") == "200"]
        self.assertEqual(len(twins), 1)
        self.assertEqual([p["b_id"] for p in pairs], ["200"])

    def test_twins_come_from_the_pristine_copy_even_when_the_source_was_saved_live(self):
        td = Path(self.td.name)
        d = td / "scan"
        d.mkdir()
        src = td / "Live.ardour"
        src.write_text(XML, encoding="utf-8")
        pristine = d / "ab-original-1.ardour"
        pristine.write_text(XML, encoding="utf-8")
        out = td / "Live (HypnoMix).ardour"
        root = ET.fromstring(XML)                                   # the live-fixed session, saved into the source...
        root.find("./Routes/Route[@id='200']/Processor/Controllable").set("value", "0.8")
        ET.ElementTree(root).write(src, encoding="UTF-8", xml_declaration=True)
        out.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")   # ...and into the snapshot
        from hypnomix.core import atomic
        atomic.write_json(d / DR.PRISTINE_NOTE, {"source": str(src), "copy": str(pristine)})
        self.assertEqual(AB.add_ab_twins(src, out), [])             # source vs snapshot: identical, no twins (the old bug)
        class Srv:
            JOB = {"log": []}
        DR.ab_twin_step(Srv, src, out, d)[1]()
        r = ET.parse(out).getroot()
        a = next(x for x in r.findall("./Routes/Route") if x.get("name") == "Vox (A)")
        self.assertEqual(a.find("Processor/Controllable").get("value"), "1.0")   # A is the original, not the fixed fader
        self.assertEqual(len(DR.ab_pairs(str(out))["pairs"]), 1)
        self.assertFalse(pristine.exists())

    def test_nothing_changed_means_no_twins_and_no_sidecar(self):
        same = Path(self.td.name) / "Same.ardour"
        same.write_text(XML, encoding="utf-8")
        self.assertEqual(AB.add_ab_twins(self.orig, same), [])
        self.assertFalse(AB.pairs_path(same).exists())
        self.assertEqual(DR.ab_pairs(str(same)), {"pairs": []})


if __name__ == "__main__":
    unittest.main()
