"""hypnomix export-project: export a HypnoMix Studio session (.ardour) to .dawproject and .rpp and read it back."""
import math
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.project import export_project, import_dawproject, import_project, import_reaper, rpp
from tests import _isolate  # noqa: F401

SR = 48000


def _tone(path, seconds=4.0, sr=SR, channels=2, f=220.0):
    t = np.arange(int(seconds * sr)) / sr
    y = 0.25 * np.sin(2 * np.pi * f * t)
    sf.write(str(path), np.stack([y] * channels, 1) if channels > 1 else y, sr)
    return path


def _db(g):
    return 20.0 * math.log10(max(g, 1e-12))


DP_XML = '''<?xml version="1.0" encoding="UTF-8"?>
<Project version="1.0"><Application name="Test Host" version="1.0"/>
<Transport><Tempo unit="bpm" value="100" min="20" max="999"/><TimeSignature numerator="3" denominator="4"/></Transport>
<Structure>
 <Track contentType="tracks" name="Drums" id="f1" color="#ff0000">
   <Channel role="submix" id="c_f1" destination="c_m"><Volume unit="linear" value="0.5" min="0" max="2"/></Channel>
   <Track contentType="audio" name="Kick" id="t1" color="#00ff00"><Channel role="regular" id="c1" destination="c_f1">
     <Mute value="false"/><Pan unit="normalized" value="0.25" min="0" max="1"/>
     <Sends><Send destination="c_fx" type="post"><Volume unit="linear" value="0.25" min="0" max="2"/></Send></Sends>
     <Volume unit="decibel" value="-6" min="-60" max="6"/></Channel></Track>
 </Track>
 <Track contentType="audio" name="Lead" id="t2"><Channel role="regular" id="c2" destination="c_m" solo="true"><Mute value="true"/></Channel></Track>
 <Track contentType="notes" name="Keys" id="t3"><Channel role="regular" id="c3" destination="c_m"/></Track>
 <Track contentType="audio" name="Verb" id="t4"><Channel role="effect" id="c_fx" destination="c_m"/></Track>
 <Channel role="master" id="c_m"><Volume unit="linear" value="0.75" min="0" max="2"/></Channel>
</Structure>
<Arrangement id="a1">
 <TempoAutomation unit="bpm" timeUnit="beats"><Target/><RealPoint time="0" value="100" interpolation="hold"/><RealPoint time="8" value="120" interpolation="hold"/></TempoAutomation>
 <Markers><Marker time="0" name="Intro"/><Marker time="8" name="Verse"/></Markers>
 <Lanes timeUnit="beats">
  <Lanes track="t1"><Clips>
    <Clip time="0" duration="4" playStart="0" fadeTimeUnit="seconds" fadeInTime="0.02" fadeOutTime="0.05"><Audio channels="2" sampleRate="48000" duration="4"><File path="audio/kick.wav"/></Audio></Clip>
    <Clip time="8" duration="2" contentTimeUnit="seconds" playStart="1.0"><Audio channels="2" sampleRate="48000" duration="4"><File path="audio/kick.wav"/></Audio></Clip>
  </Clips></Lanes>
  <Lanes track="t2"><Clips>
    <Clip time="4" duration="4" enable="false"><Audio channels="2" sampleRate="48000" duration="4"><File path="audio/lead.wav"/></Audio></Clip>
  </Clips></Lanes>
  <Lanes track="t3"><Clips>
    <Clip time="0" duration="4" playStart="0"><Notes><Note time="0" duration="0.5" channel="0" key="60" vel="0.787402"/><Note time="1" duration="1.5" channel="0" key="64" vel="0.5"/></Notes></Clip>
  </Clips></Lanes>
 </Lanes>
</Arrangement></Project>'''


def _make_dawproject(d):
    d = Path(d)
    _tone(d / "kick.wav")
    _tone(d / "lead.wav", f=330.0)
    p = d / "demo.dawproject"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("project.xml", DP_XML)
        z.write(d / "kick.wav", "audio/kick.wav")
        z.write(d / "lead.wav", "audio/lead.wav")
    return p


def _inject_plugin(session_file, track_name="Kick", plugin_name="Demo EQ"):
    """Add a named LV2 Processor to a Route in an .ardour file so export-project sees a plug-in."""
    tree = ET.parse(session_file)
    root = tree.getroot()
    for rt in root.iter("Route"):
        if rt.get("name") == track_name:
            ET.SubElement(rt, "Processor", id="9999", name=plugin_name, active="1", type="lv2",
                          **{"unique-id": "urn:demo:eq"})
            break
    tree.write(session_file, encoding="utf-8", xml_declaration=True)


def _make_rpp(d):
    d = Path(d)
    _tone(d / "drums.wav")
    _tone(d / "bass.wav", f=110.0)
    root = rpp.Chunk(["REAPER_PROJECT", 0.1, "7.0", 0])
    root.add(rpp.Line(["TEMPO", 120, 4, 4]))
    root.add(rpp.Line(["SAMPLERATE", SR, 0, 0]))
    root.add(rpp.Line(["MASTER_VOLUME", 0.8, 0]))
    root.add(rpp.Line(["MARKER", 1, 0.0, "Start", 0]))
    root.add(rpp.Line(["MARKER", 2, 2.0, "Chorus", 1]))
    root.add(rpp.Line(["MARKER", 2, 4.0, "", 1]))
    tenv = rpp.Chunk(["TEMPOENVEX"])
    tenv.add(rpp.Line(["PT", 0.0, 120.0, 1]))
    tenv.add(rpp.Line(["PT", 2.0, 130.0, 1]))
    root.add(tenv)

    # Folder + child track
    tr_bus = rpp.Chunk(["TRACK"])
    tr_bus.add(rpp.Line(["NAME", "Band"]))
    tr_bus.add(rpp.Line(["VOLPAN", 0.7, 0, -1, -1, 1]))
    tr_bus.add(rpp.Line(["MUTESOLO", 0, 0, 0]))
    tr_bus.add(rpp.Line(["ISBUS", 1, 1]))
    root.add(tr_bus)

    tr_d = rpp.Chunk(["TRACK"])
    tr_d.add(rpp.Line(["NAME", "Drums"]))
    tr_d.add(rpp.Line(["VOLPAN", 0.5, -0.25, -1, -1, 1]))
    tr_d.add(rpp.Line(["MUTESOLO", 0, 1, 0]))
    tr_d.add(rpp.Line(["ISBUS", 2, -1]))
    it = rpp.Chunk(["ITEM"])
    it.add(rpp.Line(["POSITION", 0.5]))
    it.add(rpp.Line(["LENGTH", 2.0]))
    it.add(rpp.Line(["LOOP", 0]))
    it.add(rpp.Line(["MUTE", 0, 0]))
    it.add(rpp.Line(["FADEIN", 0, 0.03, 0, 1, 0, 0, 0]))
    it.add(rpp.Line(["FADEOUT", 0, 0.04, 0, 1, 0, 0, 0]))
    it.add(rpp.Line(["VOLPAN", 1.0, 0, 0.5, 0]))
    it.add(rpp.Line(["SOFFS", 0.25]))
    it.add(rpp.Line(["NAME", "Drums Take"]))
    src = rpp.Chunk(["SOURCE", "WAVE"])
    src.add(rpp.Line(["FILE", "drums.wav"]))
    it.add(src)
    tr_d.add(it)
    root.add(tr_d)

    tr_b = rpp.Chunk(["TRACK"])
    tr_b.add(rpp.Line(["NAME", "Bass"]))
    tr_b.add(rpp.Line(["VOLPAN", 0.9, 0.2, -1, -1, 1]))
    tr_b.add(rpp.Line(["MUTESOLO", 1, 0, 0]))
    it2 = rpp.Chunk(["ITEM"])
    it2.add(rpp.Line(["POSITION", 1.0]))
    it2.add(rpp.Line(["LENGTH", 1.5]))
    it2.add(rpp.Line(["LOOP", 0]))
    it2.add(rpp.Line(["MUTE", 1, 0]))
    it2.add(rpp.Line(["NAME", "Bass Line"]))
    src2 = rpp.Chunk(["SOURCE", "WAVE"])
    src2.add(rpp.Line(["FILE", "bass.wav"]))
    it2.add(src2)
    tr_b.add(it2)
    root.add(tr_b)

    out = d / "demo.rpp"
    rpp.save(root, out)
    return out


class ExportProjectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hx-exp-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_roundtrip_dawproject(self):
        src_dir = self.tmp / "src"
        src_dir.mkdir(exist_ok=True)
        src = _make_dawproject(src_dir)
        sess, _, _ = import_project.convert(src, self.tmp / "session", log=lambda *a: None)
        _inject_plugin(sess, "Kick", "Demo EQ")

        before_files = sorted(str(p.relative_to(sess.parent)) for p in sess.parent.rglob("*"))

        out_dir = self.tmp / "exported_dp"
        out_dir.mkdir()
        out_file = out_dir / "out.dawproject"
        exported, rep, summary = export_project.export_session(sess, out_file)

        self.assertEqual(exported, out_file.resolve())
        self.assertTrue(out_file.is_file())
        self.assertTrue(rep.is_file())
        self.assertEqual(rep.name, "EXPORT-REPORT.md")
        self.assertIn("dawproject", summary)

        # Nothing written into the session folder
        after_files = sorted(str(p.relative_to(sess.parent)) for p in sess.parent.rglob("*"))
        self.assertEqual(before_files, after_files)

        # Audio paths inside the zip are relative under audio/
        with zipfile.ZipFile(out_file) as zf:
            names = zf.namelist()
            self.assertIn("project.xml", names)
            self.assertTrue(any(n.startswith("audio/") for n in names))

        # EXPORT-REPORT.md lists plug-ins
        report_text = rep.read_text(encoding="utf-8")
        self.assertIn("Demo EQ", report_text)

        # Re-import both original and exported with import_dawproject.read and compare
        orig_model = import_dawproject.read(src, media_dir=self.tmp / "m_orig")
        exp_model = import_dawproject.read(out_file, media_dir=self.tmp / "m_exp")

        self.assertEqual(exp_model["num"], orig_model["num"])
        self.assertEqual(exp_model["den"], orig_model["den"])
        self.assertAlmostEqual(exp_model["bpm"], orig_model["bpm"], places=3)
        self.assertAlmostEqual(_db(exp_model["master_volume"]), _db(orig_model["master_volume"]), delta=0.01)

        # Tempo points
        self.assertEqual(len(exp_model["tempo_points"]), len(orig_model["tempo_points"]))
        for (b1, v1), (b2, v2) in zip(orig_model["tempo_points"], exp_model["tempo_points"]):
            self.assertAlmostEqual(b1, b2, places=3)
            self.assertAlmostEqual(v1, v2, places=3)

        # Markers
        self.assertEqual([m["name"] for m in exp_model["markers"]], [m["name"] for m in orig_model["markers"]])
        for m1, m2 in zip(orig_model["markers"], exp_model["markers"]):
            self.assertAlmostEqual(m1["time"], m2["time"], delta=1.0 / SR)

        # Tracks
        orig_by = {t["name"]: t for t in orig_model["tracks"]}
        exp_by = {t["name"]: t for t in exp_model["tracks"]}
        self.assertEqual(set(exp_by), set(orig_by))

        for name, ot in orig_by.items():
            et = exp_by[name]
            self.assertEqual(et["kind"], ot["kind"])
            self.assertAlmostEqual(_db(et["volume"]), _db(ot["volume"]), delta=0.01)
            self.assertAlmostEqual(et["pan"], ot["pan"], delta=1e-4)
            self.assertEqual(et["muted"], ot["muted"])
            self.assertEqual(et["solo"], ot["solo"])
            if ot.get("rgba") is not None:
                self.assertEqual(et.get("rgba"), ot["rgba"])

        # Audio regions on Kick: times to 1 sample
        ok_regs = orig_by["Kick"]["regions"]
        ek_regs = exp_by["Kick"]["regions"]
        self.assertEqual(len(ek_regs), len(ok_regs))
        for r1, r2 in zip(ok_regs, ek_regs):
            self.assertAlmostEqual(r2["position"], r1["position"], delta=1.0 / SR)
            self.assertAlmostEqual(r2["start"], r1["start"], delta=1.0 / SR)
            self.assertAlmostEqual(r2["length"], r1["length"], delta=1.0 / SR)
            self.assertAlmostEqual(r2["fade_in"], r1["fade_in"], delta=1.0 / SR)
            self.assertAlmostEqual(r2["fade_out"], r1["fade_out"], delta=1.0 / SR)

        # Aux sends on Kick
        self.assertEqual(len(exp_by["Kick"].get("sends", [])), 1)
        self.assertAlmostEqual(_db(exp_by["Kick"]["sends"][0]["gain"]), _db(0.25), delta=0.01)

        # MIDI notes on Keys
        self.assertEqual(len(exp_by["Keys"]["midi"]), 1)
        self.assertEqual(len(exp_by["Keys"]["midi"][0]["notes"]), 2)
        self.assertEqual([n[2] for n in exp_by["Keys"]["midi"][0]["notes"]], [60, 64])

    def test_roundtrip_rpp(self):
        src_dir = self.tmp / "rpp_src"
        src_dir.mkdir()
        src = _make_rpp(src_dir)
        sess, _, _ = import_project.convert(src, self.tmp / "rpp_session", log=lambda *a: None)
        _inject_plugin(sess, "Drums", "Demo Comp")

        out_dir = self.tmp / "exported_rpp"
        out_dir.mkdir()
        out_file = out_dir / "out.rpp"
        exported, rep, summary = export_project.export_session(sess, out_file)

        self.assertEqual(exported, out_file.resolve())
        self.assertTrue(out_file.is_file())
        self.assertIn("rpp", summary)
        self.assertIn("Demo Comp", rep.read_text(encoding="utf-8"))

        # Audio paths in .rpp are relative
        rpp_text = out_file.read_text(encoding="utf-8")
        self.assertIn("out-audio/", rpp_text)
        self.assertNotIn(str(self.tmp), rpp_text)

        orig_model = import_reaper.read(src)
        exp_model = import_reaper.read(out_file)

        self.assertAlmostEqual(exp_model["bpm"], orig_model["bpm"], places=3)
        self.assertEqual(exp_model["num"], orig_model["num"])
        self.assertEqual(exp_model["den"], orig_model["den"])
        self.assertAlmostEqual(_db(exp_model["master_volume"]), _db(orig_model["master_volume"]), delta=0.01)

        # Markers & ranges
        self.assertEqual(len(exp_model["markers"]), len(orig_model["markers"]))
        for m1, m2 in zip(orig_model["markers"], exp_model["markers"]):
            self.assertEqual(m2["name"], m1["name"])
            self.assertAlmostEqual(m2["time"], m1["time"], delta=1.0 / SR)
            if m1["end"] is not None:
                self.assertAlmostEqual(m2["end"], m1["end"], delta=1.0 / SR)

        # Tempo points
        self.assertEqual(len(exp_model["tempo_points"]), len(orig_model["tempo_points"]))

        # Tracks & regions (times to 1 sample, gains to 0.01 dB)
        orig_by = {t["name"]: t for t in orig_model["tracks"]}
        exp_by = {t["name"]: t for t in exp_model["tracks"]}
        self.assertEqual(set(exp_by), set(orig_by))
        for name, ot in orig_by.items():
            et = exp_by[name]
            self.assertEqual(et["kind"], ot["kind"])
            self.assertAlmostEqual(_db(et["volume"]), _db(ot["volume"]), delta=0.01)
            self.assertAlmostEqual(et["pan"], ot["pan"], delta=1e-4)
            self.assertEqual(et["muted"], ot["muted"])
            self.assertEqual(et["solo"], ot["solo"])
            self.assertEqual(len(et["regions"]), len(ot["regions"]))
            for r1, r2 in zip(ot["regions"], et["regions"]):
                self.assertAlmostEqual(r2["position"], r1["position"], delta=1.0 / SR)
                self.assertAlmostEqual(r2["start"], r1["start"], delta=1.0 / SR)
                self.assertAlmostEqual(r2["length"], r1["length"], delta=1.0 / SR)
                self.assertAlmostEqual(_db(r2["gain"]), _db(r1["gain"]), delta=0.01)
                self.assertAlmostEqual(r2["fade_in"], r1["fade_in"], delta=1.0 / SR)
                self.assertAlmostEqual(r2["fade_out"], r1["fade_out"], delta=1.0 / SR)
                self.assertEqual(r2["muted"], r1["muted"])

    def test_refuses_existing_output_and_session_folder(self):
        src_dir = self.tmp / "ref_src"
        src_dir.mkdir()
        src = _make_rpp(src_dir)
        sess, _, _ = import_project.convert(src, self.tmp / "ref_session", log=lambda *a: None)

        existing = self.tmp / "taken.rpp"
        existing.write_text("keep", encoding="utf-8")
        with self.assertRaises(SystemExit):
            export_project.export_session(sess, existing)
        self.assertEqual(existing.read_text(encoding="utf-8"), "keep")

        existing_dp = self.tmp / "taken.dawproject"
        existing_dp.write_bytes(b"keep")
        with self.assertRaises(SystemExit):
            export_project.export_session(sess, existing_dp)

        with self.assertRaises(SystemExit):
            export_project.export_session(sess, sess.parent / "inside.rpp")

        with self.assertRaises(SystemExit):
            export_project.export_session(sess, self.tmp / "bad.als")

    def test_split_stereo_keeps_bit_depth_and_unset_colour_stays_unset(self):
        src_dir = self.tmp / "bd_src"
        src_dir.mkdir()
        tt = np.arange(2 * SR) / SR
        y = 0.25 * np.sin(2 * np.pi * 220 * tt)
        sf.write(str(src_dir / "pad.wav"), np.stack([y, y], 1), SR, subtype="PCM_24")
        xml = ('<?xml version="1.0" encoding="UTF-8"?><Project version="1.0"><Application name="T" version="1"/>'
               '<Transport><Tempo unit="bpm" value="120"/><TimeSignature numerator="4" denominator="4"/></Transport>'
               '<Structure><Track contentType="audio" name="Pad" id="t1"><Channel role="regular" id="c1" '
               'destination="c_m"/></Track><Channel role="master" id="c_m"/></Structure><Arrangement id="a">'
               '<Lanes timeUnit="seconds"><Lanes track="t1"><Clips><Clip time="0" duration="2" playStart="0">'
               '<Audio channels="2" sampleRate="48000" duration="2"><File path="audio/pad.wav"/></Audio></Clip>'
               '</Clips></Lanes></Lanes></Arrangement></Project>')
        src = src_dir / "bd.dawproject"
        with zipfile.ZipFile(src, "w") as z:
            z.writestr("project.xml", xml)
            z.write(src_dir / "pad.wav", "audio/pad.wav")
        sess, _, _ = import_project.convert(src, self.tmp / "bd_session", log=lambda *a: None)
        out_dir = self.tmp / "bd_out"
        out_dir.mkdir()
        export_project.export_session(sess, out_dir / "bd.rpp")
        wavs = list((out_dir / "bd-audio").iterdir())
        self.assertEqual(len(wavs), 1)
        self.assertNotIn("%", wavs[0].name)
        info = sf.info(str(wavs[0]))
        self.assertEqual((info.channels, info.subtype), (2, "PCM_24"))
        self.assertNotIn("PEAKCOL", (out_dir / "bd.rpp").read_text(encoding="utf-8"))
        _, rep, _ = export_project.export_session(sess, out_dir / "bd.dawproject")
        with zipfile.ZipFile(out_dir / "bd.dawproject") as zf:
            self.assertNotIn('color="#000000"', zf.read("project.xml").decode("utf-8"))
        self.assertNotIn("tempo map", rep.read_text(encoding="utf-8"))
