"""Note channels and per-note expression in project imports (.dawproject -> MPE, channel preservation, and honest
not-carried lines for .logicx and .ptx). All files are made here; no real DAW project is used."""
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mpe_testset as T                                   # noqa: E402
import test_import_project as TIP                         # noqa: E402
from hypnomix import project as PJ                        # noqa: E402
from hypnomix.project import import_project, importer     # noqa: E402
from hypnomix.project import live_mpe as LM               # noqa: E402
from hypnomix.project import mpe as MP                    # noqa: E402


def _dp_zip(path, xml_text):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("project.xml", xml_text)
    return path


EXPR_XML = '''<?xml version="1.0" encoding="UTF-8"?>
<Project version="1.0"><Application name="Test Host" version="1.0"/>
<Transport><Tempo unit="bpm" value="120" min="20" max="999"/><TimeSignature numerator="4" denominator="4"/></Transport>
<Structure>
 <Track contentType="notes" name="Expressive" id="t1"><Channel role="regular" id="c1" destination="c_m"/></Track>
 <Track contentType="notes" name="Channels" id="t2"><Channel role="regular" id="c2" destination="c_m"/></Track>
 <Track contentType="notes" name="Clamped" id="t3"><Channel role="regular" id="c3" destination="c_m"/></Track>
 <Channel role="master" id="c_m"><Volume unit="linear" value="1.0" min="0" max="2"/></Channel>
</Structure>
<Arrangement id="a1">
 <Lanes timeUnit="beats">
  <Lanes track="t1"><Clips>
   <Clip time="0" duration="4" playStart="0">
    <Notes>
     <Note time="0.25" duration="2.0" channel="0" key="60" vel="0.8">
      <Points>
       <Target expression="pressure"/>
       <RealPoint time="0" value="0.0"/>
       <RealPoint time="1.0" value="0.5"/>
      </Points>
      <Points>
       <Target expression="timbre"/>
       <RealPoint time="0" value="0.25"/>
      </Points>
      <Points>
       <Target expression="pitchBend"/>
       <RealPoint time="0" value="0.0"/>
       <RealPoint time="1.0" value="6.0"/>
      </Points>
     </Note>
     <Note time="0.75" duration="2.0" channel="0" key="64" vel="0.7">
      <Lanes>
       <Points>
        <Target expression="pressure"/>
        <RealPoint time="0" value="0.75"/>
       </Points>
       <Points>
        <Target expression="timbre"/>
        <RealPoint time="0" value="0.5"/>
        <RealPoint time="0.5" value="1.0"/>
       </Points>
       <Points>
        <Target expression="pitchBend"/>
        <RealPoint time="0" value="-12.0"/>
       </Points>
       <Points>
        <Target expression="gain"/>
        <RealPoint time="0" value="0.5"/>
       </Points>
      </Lanes>
     </Note>
     <Note time="1.25" duration="2.0" channel="0" key="67" vel="0.6">
      <Points>
       <Target expression="pressure"/>
       <RealPoint time="0" value="1.0"/>
      </Points>
      <Points>
       <Target expression="timbre"/>
       <RealPoint time="0" value="0.0"/>
      </Points>
      <Points>
       <Target expression="pitchBend"/>
       <RealPoint time="0" value="3.0"/>
      </Points>
     </Note>
    </Notes>
   </Clip>
  </Clips></Lanes>
  <Lanes track="t2"><Clips>
   <Clip time="0" duration="4" playStart="0">
    <Notes>
     <Note time="0.5" duration="1.0" channel="2" key="60" vel="0.8"/>
     <Note time="1.5" duration="1.0" channel="5" key="64" vel="0.7"/>
    </Notes>
   </Clip>
  </Clips></Lanes>
  <Lanes track="t3"><Clips>
   <Clip time="0" duration="4" playStart="0">
    <Notes>
     <Note time="0.5" duration="2.0" channel="0" key="62" vel="0.8">
      <Points>
       <Target expression="pitchBend"/>
       <RealPoint time="0" value="60.0"/>
       <RealPoint time="1.0" value="-55.0"/>
      </Points>
     </Note>
    </Notes>
   </Clip>
  </Clips></Lanes>
 </Lanes>
</Arrangement></Project>'''


class DAWprojectExpression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="hx-imp-expr-"))
        cls.src = _dp_zip(cls.tmp / "expr.dawproject", EXPR_XML)
        cls.f, cls.rep, _ = import_project.convert(cls.src, cls.tmp / "out", log=lambda *a: None)
        cls.root = ET.parse(cls.f).getroot()
        cls.routes = {r.get("name"): r for r in cls.root.iter("Route")}
        cls.report = cls.rep.read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _mid(self, prefix):
        return next((self.f.parent / "interchange" / "out" / "midifiles").glob(f"{prefix}*.mid"))

    def test_three_overlapping_notes_have_exact_mpe_values(self):
        mid = self._mid("Expressive")
        ev = T.events_of(mid)
        # At beat 1.75: all three notes (60, 64, 67) are sounding and have reached their targets
        s = {d["key"]: d for d in T.state_at(ev, int(1.75 * LM.TICKS))}
        self.assertEqual(set(s), {60, 64, 67})
        chans = {d["ch"] for d in s.values()}
        self.assertEqual(len(chans), 3)
        self.assertNotIn(0, chans)
        # Note 60: pressure 0.5 -> 64, timbre 0.25 -> 32, pitchBend +6 st -> 8192 + 1024 = 9216
        self.assertEqual((s[60]["bend"], s[60]["pressure"], s[60]["slide"]), (9216, 64, 32))
        # Note 64: pressure 0.75 -> 95, timbre 1.0 -> 127, pitchBend -12 st -> 8192 - 2048 = 6144
        self.assertEqual((s[64]["bend"], s[64]["pressure"], s[64]["slide"]), (6144, 95, 127))
        # Note 67: pressure 1.0 -> 127, timbre 0.0 -> 0, pitchBend +3 st -> 8192 + 512 = 8704
        self.assertEqual((s[67]["bend"], s[67]["pressure"], s[67]["slide"]), (8704, 127, 0))

    def test_expressive_source_has_48_discrete_styles_and_route_has_mpe(self):
        mid = self._mid("Expressive")
        src = next(x for x in self.root.iter("Source") if x.get("name") == mid.name)
        styles = MP.styles(src)
        self.assertEqual(len(styles), 48)
        self.assertTrue(all(v == "Discrete" for v in styles.values()))
        m = self.routes["Expressive"].find("MPE")
        self.assertIsNotNone(m)
        self.assertEqual((m.get("zone"), m.get("members"), m.get("member-bend-range"), m.get("global-bend-range")),
                         ("lower", "15", "48", "2"))

    def test_mpe_checks_find_nothing_wrong(self):
        found, _ = MP.checks(PJ.load(self.f))
        bad = [x["kind"] for x in found if x["track"] == "Expressive" and x["kind"] != "clip-start"]
        self.assertEqual(bad, [])

    def test_channels_without_expression_kept_and_no_mpe(self):
        mid = self._mid("Channels")
        ev = T.events_of(mid)
        s0 = T.state_at(ev, int(0.75 * LM.TICKS))
        s1 = T.state_at(ev, int(1.75 * LM.TICKS))
        self.assertEqual([(d["ch"], d["key"]) for d in s0], [(2, 60)])
        self.assertEqual([(d["ch"], d["key"]) for d in s1], [(5, 64)])
        self.assertIsNone(self.routes["Channels"].find("MPE"))
        src = next(x for x in self.root.iter("Source") if x.get("name") == mid.name)
        self.assertEqual(len(MP.styles(src)), 0)

    def test_out_of_range_bend_clamped_and_counted_in_report(self):
        mid = self._mid("Clamped")
        ev = T.events_of(mid)
        s0 = T.state_at(ev, int(0.5 * LM.TICKS))
        s1 = T.state_at(ev, int(1.75 * LM.TICKS))
        self.assertEqual(s0[0]["bend"], 16383)
        self.assertEqual(s1[0]["bend"], 0)
        self.assertIn("2 pitch bend point(s) past +/-48 semitones clamped", self.report)
        self.assertIn("1 other per-note expression list(s) left out", self.report)


UNIT_XML = '''<?xml version="1.0" encoding="UTF-8"?>
<Project version="1.0"><Application name="Test Host" version="1.0"/>
<Transport><Tempo unit="bpm" value="120" min="20" max="999"/><TimeSignature numerator="4" denominator="4"/></Transport>
<Structure>
 <Track contentType="notes" name="Odd" id="t1"><Channel role="regular" id="c1" destination="c_m"/></Track>
 <Track contentType="notes" name="Semis" id="t2"><Channel role="regular" id="c2" destination="c_m"/></Track>
 <Channel role="master" id="c_m"><Volume unit="linear" value="1.0" min="0" max="2"/></Channel>
</Structure>
<Arrangement id="a1">
 <Lanes timeUnit="beats">
  <Lanes track="t1"><Clips>
   <Clip time="0" duration="4" playStart="0">
    <Notes>
     <Note time="0.5" duration="2.0" channel="0" key="62" vel="0.8">
      <Points unit="normalized"><Target expression="pitchBend"/><RealPoint time="0" value="0.75"/></Points>
      <Points unit="semitones"><Target expression="transpose"/><RealPoint time="0" value="2.0"/></Points>
     </Note>
    </Notes>
   </Clip>
  </Clips></Lanes>
  <Lanes track="t2"><Clips>
   <Clip time="0" duration="4" playStart="0">
    <Notes>
     <Note time="0.5" duration="2.0" channel="0" key="62" vel="0.8">
      <Points unit="semitones"><Target expression="pitchBend"/><RealPoint time="0" value="12.0"/></Points>
      <Points unit="percent"><Target expression="pressure"/><RealPoint time="0" value="50"/></Points>
     </Note>
    </Notes>
   </Clip>
  </Clips></Lanes>
 </Lanes>
</Arrangement></Project>'''


class DAWprojectUnits(unittest.TestCase):
    """A list is read only in the unit it is known in; the rest is left out and the report says so, even when
    nothing in the clip was carried."""

    def test_units(self):
        with tempfile.TemporaryDirectory(prefix="hx-imp-units-") as td:
            d = Path(td)
            src = _dp_zip(d / "units.dawproject", UNIT_XML)
            f, rep, _ = import_project.convert(src, d / "out", log=lambda *a: None)
            report = rep.read_text(encoding="utf-8")
            routes = {r.get("name"): r for r in ET.parse(f).getroot().iter("Route")}
            self.assertIsNone(routes["Odd"].find("MPE"))
            self.assertIn("Odd: 1 other per-note expression list(s) left out; 1 per-note list(s) in a unit this "
                          "reader does not convert left out", report)
            self.assertIsNotNone(routes["Semis"].find("MPE"))
            self.assertIn("1 per-note list(s) in a unit this reader does not convert left out", report.split("Semis")[-1])
            mid = next((f.parent / "interchange" / "out" / "midifiles").glob("Semis*.mid"))
            s = T.state_at(T.events_of(mid), int(1.0 * LM.TICKS))
            self.assertEqual((s[0]["bend"], s[0]["pressure"]), (8192 + 2048, 0))


class ImporterMPEFlag(unittest.TestCase):
    def test_writer_writes_mpe_element_only_when_flag_is_set(self):
        with tempfile.TemporaryDirectory(prefix="hx-imp-mpe-") as td:
            d = Path(td)
            (d / "in").mkdir()
            src = d / "in" / "dummy.src"
            src.write_text("x", encoding="utf-8")
            model = dict(
                name="Test", source=src, daw="test", rate=48000, bpm=120.0, tempo=[], num=4, den=4,
                markers=[], not_carried=[], warnings=[], roots=[],
                tracks=[
                    dict(name="WithMPE", kind="midi", mpe=True, regions=[],
                         midi=[dict(name="c", position=0.0, length=2.0, notes=[(0.0, 1.0, 60, 100)])]),
                    dict(name="Plain", kind="midi", regions=[],
                         midi=[dict(name="c", position=0.0, length=2.0, notes=[(0.0, 1.0, 60, 100)])]),
                ],
            )
            f, _, _ = importer.convert(model, d / "out", log=lambda *a: None)
            _, routes = TIP.route_by_name(f)
            m = routes["WithMPE"].find("MPE")
            self.assertIsNotNone(m)
            self.assertEqual((m.get("zone"), m.get("members"), m.get("member-bend-range"), m.get("global-bend-range")),
                             ("lower", "15", "48", "2"))
            self.assertIsNone(routes["Plain"].find("MPE"))


class OtherReadersReportLines(unittest.TestCase):
    def test_logicx_reports_controllers_and_expression_not_read(self):
        with tempfile.TemporaryDirectory(prefix="hx-imp-logic-expr-") as td:
            d = Path(td)
            pkg = TIP.make_logic(d)
            _, rep, _ = import_project.convert(pkg, d / "out", log=lambda *a: None)
            text = rep.read_text(encoding="utf-8")
            self.assertIn("MIDI controllers and per-note expression are not read from .logicx projects", text)

    def test_ptx_reports_controllers_and_expression_not_read(self):
        with tempfile.TemporaryDirectory(prefix="hx-imp-ptx-expr-") as td:
            d = Path(td)
            (d / "in").mkdir()
            ptx = d / "in" / "song.ptx"
            ptx.write_bytes(b"\x03" + b"\x00" * 32)
            fake = dict(version=12, rate=48000, tracks=[], miditracks=[
                dict(name="Keys", index=0, region=dict(name="c", start=0, length=960000, notes=[(0, 480000, 60, 100)]))
            ])
            with mock.patch("hypnomix.project.engine_tools.run", return_value=fake):
                _, rep, _ = import_project.convert(ptx, d / "out", kind="ptx", log=lambda *a: None)
            text = rep.read_text(encoding="utf-8")
            self.assertIn("MIDI controllers and per-note expression are not read from .ptx sessions", text)


if __name__ == "__main__":
    unittest.main()
