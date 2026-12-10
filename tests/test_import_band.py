"""End-to-end tests for the dedicated .band importer (`hypnomix.project.import_band`).

Covers all three .band package layouts (modern `Alternatives/NNN/ProjectData` binary, root-level mobile binary
`projectData`/`ProjectData`, and legacy plain or gzipped-XML `projectData`), zipped `.band.zip` archives,
built-in `.band` plug-in stand-ins, `Media/Freeze Files/` handling, compressed audio (`.m4a` and ALAC `.caf`)
transcoding, path-traversal/symlink/DTD security guards, and clean error handling on damaged or empty packages.
"""
import gzip
import os
import plistlib
import shutil
import struct
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf

from tests import _isolate  # noqa: F401
from hypnomix.project import ardour, import_band, import_logic, import_project
from tests.test_import_logic_stock_plugins import insert as stock_insert
from tests.test_import_project import (
    END, MAGIC, SR, auco, aufl, aurg, envi, gain_of, place, rec, route_by_name, tempo_ev, tone,
)

FFMPEG = import_band._find_ffmpeg()


def _quiet(*_a, **_kw):
    pass


def _midi_place(tick, row, gid, loop=0x3FFFFFFF):
    e = bytearray(80)
    e[0] = 0x20
    struct.pack_into("<I", e, 4, 34560 + tick)
    e[0x14] = row
    struct.pack_into("<I", e, 0x1c, loop)
    struct.pack_into("<I", e, 0x20, gid)
    return bytes(e)


def _midi_note(beat, dur_beats, key, vel=100):
    n1 = bytearray(16)
    n1[0] = 0x90
    struct.pack_into("<I", n1, 4, 38400 + int(round(beat * 960)))
    n1[0x0b] = vel
    n1[0x0c] = key
    n2 = bytearray(16)
    n2[0x07] = 0x89
    struct.pack_into("<I", n2, 0x0c, int(round(dur_beats * 960)))
    return bytes(n1 + n2)


def _pack_project_data(body):
    head = bytearray(24)
    head[0:4] = MAGIC
    struct.pack_into("<I", head, 0x10, len(body))
    return bytes(head) + body


def _make_modern_band(root_dir, name="ModernSong", sr=SR, with_midi=True, with_plugins=True, extra_recs=(),
                      audio_filename="bass.wav", audio_path=None):
    """Build a modern binary .band package (`Alternatives/000/ProjectData`)."""
    b = Path(root_dir) / f"{name}.band"
    (b / "Media" / "Audio Files").mkdir(parents=True)
    alt = b / "Alternatives" / "000"
    alt.mkdir(parents=True)
    if audio_path is not None:
        shutil.copy2(audio_path, b / "Media" / "Audio Files" / audio_filename)
        dur_samples = int(round(sf.info(str(audio_path)).duration * sr)) if audio_filename.endswith(".wav") else 2 * sr
    else:
        tone(b / "Media" / "Audio Files" / audio_filename, seconds=4.0, sr=sr)
        dur_samples = 4 * sr
    tone(b / "Media" / "Audio Files" / "lead.wav", seconds=2.0, sr=sr, f=220.0)

    meter = bytearray(0x30)
    meter[0x0b], meter[0x0c] = 2, 3                          # 3/4
    vbass = 90.0 * 10 ** (-6.0 / 40.0)

    recs = [
        rec("MSeq", b"Tempo\0" + bytes(40), cls=3),
        rec("EvSq", tempo_ev(112.0, (3, 124.0)), cls=3),
        rec("EvSq", bytes(meter) + END, cls=1),
        rec("Envi", envi("Bass", 1), group=0x58),
        rec("Envi", envi("Lead", 2), group=0x5c),
        rec("AuCO", auco("Audio 1", vbass, pan=0), group=0x24, index=0),
        rec("AuCO", auco("Audio 2", 90.0, pan=127, mute=1, solo=1), group=0x24, index=1),
        rec("AuFl", aufl(audio_filename), group=0),
        rec("AuRg", aurg(0, min(dur_samples, 2 * sr), "bass_take"), group=0, index=0),
        rec("AuFl", aufl("lead.wav"), group=4),
        rec("AuRg", aurg(0, 2 * sr, "lead_take"), group=4, index=0),
    ]
    if with_plugins:
        recs.extend([
            rec("AuCU", stock_insert("Visual EQ", position=0), group=0x24, index=0, sub=4),
            rec("AuCU", stock_insert("Compressor", position=1), group=0x24, index=0, sub=5),
            rec("AuCU", stock_insert("Master Reverb", position=2), group=0x24, index=0, sub=6),
            rec("AuCU", stock_insert("Master Echo", position=3), group=0x24, index=0, sub=7),
            rec("AuCU", stock_insert("Stereo Delay", position=0), group=0x24, index=1, sub=4),
            rec("AuCU", stock_insert("Track Reverb", position=1), group=0x24, index=1, sub=5),
        ])
    if with_midi:
        recs.extend([
            rec("Envi", envi("Keys", 3), group=0x60),
            rec("AuCO", auco("Inst 1", 90.0), group=0x24, index=2),
            rec("MSeq", b"KeysSeq\0" + bytes(0x50), cls=0x17, group=9),
            rec("EvSq", _midi_note(0.0, 1.0, 60, 100) + _midi_note(1.0, 1.0, 64, 96) + _midi_note(2.0, 1.0, 67, 92) + END,
                cls=0x17, group=9),
        ])

    recs.append(rec("MSeq", f"{name}\0".encode() + bytes(40), cls=0x17, group=4))
    recs.append(rec("Trak", bytes([1]) + bytes(7) + struct.pack("<I", 0x58) + bytes(45)))
    recs.append(rec("Trak", bytes([1]) + bytes(7) + struct.pack("<I", 0x5c) + bytes(45)))
    if with_midi:
        recs.append(rec("Trak", bytes([1]) + bytes(7) + struct.pack("<I", 0x60) + bytes(45)))

    arr_events = place(0, 1, 0, 0, gain=3, fade_in=20, fade_out=40) + place(960, 2, 4, 0)
    if with_midi:
        arr_events += _midi_place(0, 3, 9)
    recs.append(rec("EvSq", arr_events + END, cls=0x17, group=4))
    recs.extend(extra_recs)

    (alt / "ProjectData").write_bytes(_pack_project_data(b"".join(recs)))
    (alt / "MetaData.plist").write_bytes(plistlib.dumps(dict(
        SampleRate=sr, BeatsPerMinute=112, SongSignatureNumerator=3, SongSignatureDenominator=4, SongKey="A minor",
    )))
    (b / "Resources").mkdir()
    (b / "Resources" / "ProjectInformation.plist").write_bytes(plistlib.dumps(dict(LastSavedFrom="10.4.11")))
    return b


def _make_mobile_binary_band(root_dir, name="MobileSong", pd_name="projectData", sr=44100, with_meta=True):
    """Build a root-level mobile binary .band package (no `Alternatives/` directory)."""
    b = Path(root_dir) / f"{name}.band"
    (b / "Media").mkdir(parents=True)
    tone(b / "Media" / "vocal.wav", seconds=3.0, sr=sr, f=330.0)
    tone(b / "Media" / "drums.wav", seconds=2.0, sr=sr, f=110.0)
    meter = bytearray(0x30)
    meter[0x0b], meter[0x0c] = 2, 4                          # 4/4
    body = b"".join([
        rec("MSeq", b"Tempo\0" + bytes(40), cls=3),
        rec("EvSq", tempo_ev(120.0), cls=3),
        rec("EvSq", bytes(meter) + END, cls=1),
        rec("Envi", envi("Vocal", 1), group=0x58),
        rec("Envi", envi("Drums", 2), group=0x5c),
        rec("AuCO", auco("Audio 1", 90.0, pan=64), group=0x24, index=0),
        rec("AuCO", auco("Audio 2", 90.0, pan=96), group=0x24, index=1),
        rec("AuFl", aufl("vocal.wav"), group=0),
        rec("AuRg", aurg(0, 3 * sr, "vocal_main"), group=0, index=0),
        rec("AuFl", aufl("drums.wav"), group=4),
        rec("AuRg", aurg(0, 2 * sr, "drums_loop"), group=4, index=0),
        rec("MSeq", f"{name}\0".encode() + bytes(40), cls=0x17, group=4),
        rec("Trak", bytes([1]) + bytes(7) + struct.pack("<I", 0x58) + bytes(45)),
        rec("Trak", bytes([1]) + bytes(7) + struct.pack("<I", 0x5c) + bytes(45)),
        rec("EvSq", place(0, 1, 0, 0) + place(1920, 2, 4, 0) + END, cls=0x17, group=4),
    ])
    (b / pd_name).write_bytes(_pack_project_data(body))
    if with_meta:
        (b / "MetaData.plist").write_bytes(plistlib.dumps(dict(
            SampleRate=sr, BeatsPerMinute=120, SongSignatureNumerator=4, SongSignatureDenominator=4,
        )))
    return b


def _make_xml_band(root_dir, name="LegacySong", xml_text=None, gzipped=True, sr=44100):
    """Build a legacy XML or gzipped-XML .band package (`projectData` at bundle root)."""
    b = Path(root_dir) / f"{name}.band"
    (b / "Media").mkdir(parents=True)
    tone(b / "Media" / "guitar.wav", seconds=4.0, sr=sr, f=220.0)
    tone(b / "Media" / "vocal.wav", seconds=3.0, sr=sr, f=440.0)
    if xml_text is None:
        xml_text = '''<?xml version="1.0" encoding="UTF-8"?>
<song tempo="108" sampleRate="44100">
  <timeSignature numerator="6" denominator="8"/>
  <key>D minor</key>
  <master volumeDb="-2.0"/>
  <markers>
    <marker name="Chorus" position="6"/>
  </markers>
  <tracks>
    <track name="Guitar" type="audio" volumeDb="-6.0" pan="-0.5" mute="false" solo="false">
      <effects>
        <effect name="Visual EQ"/>
        <effect name="Track Echo"/>
      </effects>
      <regions>
        <region name="Gtr Riff" file="guitar.wav" position="4" startOffset="0.5" durationSec="2.0" fadeIn="0.05" fadeOut="0.1"/>
      </regions>
    </track>
    <track name="Vocal" type="audio" volume="0.8" pan="0.25" muted="true" solo="true">
      <regions>
        <region name="Vox Take" file="Media/vocal.wav" startTime="1.5" durationSec="2.0"/>
      </regions>
    </track>
    <track name="Synth" type="midi" volume="1.0" pan="0.0">
      <regions>
        <midiRegion name="Lead Line" position="0" duration="4">
          <notes>
            <note time="0" duration="1" key="62" velocity="100"/>
            <note time="1" duration="1" key="65" velocity="0.75"/>
            <note time="2" duration="2" key="69" velocity="90"/>
          </notes>
        </midiRegion>
      </regions>
    </track>
  </tracks>
</song>
'''
    raw = xml_text.encode("utf-8")
    (b / "projectData").write_bytes(gzip.compress(raw) if gzipped else raw)
    return b


def _encode_ffmpeg(wav_path, out_path, codec, extra=()):
    cmd = [FFMPEG, "-nostdin", "-y", "-loglevel", "error", "-i", str(wav_path), "-c:a", codec, *extra, str(out_path)]
    subprocess.run(cmd, check=True, capture_output=True)
    return out_path


class BandDetectionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hx-band-det-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_kind_of_detects_all_band_variants_and_zipped_archives(self):
        modern = _make_modern_band(self.tmp, name="Mod")
        self.assertEqual(import_project.kind_of(modern), "band")

        mobile = _make_mobile_binary_band(self.tmp, name="Mob")
        self.assertEqual(import_project.kind_of(mobile), "band")

        # Renamed folder without .band extension holding root projectData
        renamed = self.tmp / "RenamedMobileProject"
        shutil.copytree(mobile, renamed)
        self.assertEqual(import_project.kind_of(renamed), "band")

        # Zipped .band archive
        zpath = self.tmp / "Mod.band.zip"
        with zipfile.ZipFile(zpath, "w") as zf:
            for p in modern.rglob("*"):
                if p.is_file():
                    zf.write(p, f"Mod.band/{p.relative_to(modern).as_posix()}")
        self.assertEqual(import_project.kind_of(zpath), "band")
        self.assertEqual(import_project.default_out(zpath), self.tmp / "Mod (HypnoMix)")
        self.assertEqual(import_project.default_out(modern), self.tmp / "Mod (HypnoMix)")

        # Unrelated zip is NOT classified as a .band project
        other_zip = self.tmp / "random.zip"
        with zipfile.ZipFile(other_zip, "w") as zf:
            zf.writestr("readme.txt", "hello")
        self.assertIsNone(import_project.kind_of(other_zip))


class BandVariant1ModernBinaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hx-band-v1-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_modern_binary_band_roundtrip_with_stock_plugins_and_midi(self):
        src = _make_modern_band(self.tmp, name="ModernTrack")
        before_pd = (src / "Alternatives" / "000" / "ProjectData").read_bytes()
        before_files = sorted(str(p.relative_to(src)) for p in src.rglob("*"))

        f, rep, summary = import_project.convert(src, self.tmp / "out", log=_quiet)
        self.assertTrue(f.is_file())
        self.assertIn(".band", summary)
        self.assertNotIn(".logicx", summary)

        # Read back with HypnoMix's own session reader
        proj = ardour.read(f)
        self.assertAlmostEqual(proj.tempo, 112.0, places=3)
        self.assertEqual(proj.meter, (3, 4))
        bass = proj.track("Bass")
        lead = proj.track("Lead")
        keys = proj.track("Keys")
        self.assertEqual(len(bass.clips), 1)
        self.assertAlmostEqual(bass.clips[0].fade_in, 0.02, places=3)
        self.assertAlmostEqual(bass.clips[0].fade_out, 0.04, places=3)
        self.assertEqual(len(lead.clips), 1)
        self.assertTrue(lead.muted)
        self.assertTrue(lead.solo)
        self.assertEqual(keys.kind, "midi")
        self.assertEqual(len(keys.clips), 1)

        # Check mapped .band stock plug-in stand-ins in written XML
        root, routes = route_by_name(f)
        self.assertAlmostEqual(gain_of(routes["Bass"]), 10 ** (-6.0 / 20.0), places=3)
        bass_chain = [p for p in routes["Bass"] if p.tag == "Processor"]
        bass_lv2 = [p.get("unique-id") for p in bass_chain if p.get("type") == "lv2"]
        self.assertEqual(
            bass_lv2,
            ["urn:ardour:a-eq", "urn:ardour:a-comp#stereo", "urn:hypnomix:reverb", "urn:ardour:a-delay"],
        )
        amp_idx = [p.get("type") for p in bass_chain].index("amp")
        self.assertTrue(all(bass_chain.index(p) < amp_idx for p in bass_chain if p.get("type") == "lv2"))
        lead_lv2 = [p.get("unique-id") for p in routes["Lead"] if p.tag == "Processor" and p.get("type") == "lv2"]
        self.assertEqual(lead_lv2, ["urn:ardour:a-delay", "urn:hypnomix:reverb"])

        tempos = [float(t.get("npm")) for t in root.iter("Tempo")]
        self.assertEqual(tempos, [112.0, 124.0])

        report = rep.read_text(encoding="utf-8")
        self.assertIn("(.band)", report)
        self.assertIn("Visual EQ", report)
        self.assertIn("ACE EQ", report)
        self.assertIn("ACE Delay", report)
        self.assertIn("3 notes", report)

        # Source package must remain strictly unmodified
        self.assertEqual((src / "Alternatives" / "000" / "ProjectData").read_bytes(), before_pd)
        self.assertEqual(sorted(str(p.relative_to(src)) for p in src.rglob("*")), before_files)

    def test_freeze_files_carried_for_midi_and_empty_tracks_and_unmatched_reported(self):
        # Create a clean project with Guitar (empty) + Keys (MIDI) + Bass (audio)
        b = self.tmp / "FreezePkg.band"
        (b / "Media" / "Audio Files").mkdir(parents=True)
        (b / "Media" / "Freeze Files").mkdir(parents=True)
        (b / "Alternatives" / "000").mkdir(parents=True)
        tone(b / "Media" / "Audio Files" / "bass.wav", seconds=2.0, sr=SR)
        tone(b / "Media" / "Freeze Files" / "Keys_freeze.wav", seconds=3.0, sr=SR, f=523.25)
        tone(b / "Media" / "Freeze Files" / "02_Guitar_bip.wav", seconds=2.5, sr=SR, f=196.0)
        tone(b / "Media" / "Freeze Files" / "UnmatchedMystery.wav", seconds=1.5, sr=SR, f=300.0)

        meter = bytearray(0x30)
        meter[0x0b], meter[0x0c] = 2, 4
        recs = [
            rec("MSeq", b"Tempo\0" + bytes(40), cls=3),
            rec("EvSq", tempo_ev(120.0), cls=3),
            rec("EvSq", bytes(meter) + END, cls=1),
            rec("Envi", envi("Bass", 1), group=0x58),
            rec("Envi", envi("Guitar", 2), group=0x5c),
            rec("Envi", envi("Keys", 3), group=0x60),
            rec("AuCO", auco("Audio 1", 90.0), group=0x24, index=0),
            rec("AuCO", auco("Audio 2", 90.0), group=0x24, index=1),
            rec("AuCO", auco("Inst 1", 90.0), group=0x24, index=2),
            rec("AuFl", aufl("bass.wav"), group=0),
            rec("AuRg", aurg(0, 2 * SR, "bass"), group=0, index=0),
            rec("MSeq", b"KeysSeq\0" + bytes(0x50), cls=0x17, group=9),
            rec("EvSq", _midi_note(0.0, 1.0, 60, 100) + END, cls=0x17, group=9),
            rec("MSeq", b"FreezePkg\0" + bytes(40), cls=0x17, group=4),
            rec("Trak", bytes([1]) + bytes(7) + struct.pack("<I", 0x58) + bytes(45)),
            rec("Trak", bytes([1]) + bytes(7) + struct.pack("<I", 0x5c) + bytes(45)),
            rec("Trak", bytes([1]) + bytes(7) + struct.pack("<I", 0x60) + bytes(45)),
            rec("EvSq", place(0, 1, 0, 0) + _midi_place(0, 3, 9) + END, cls=0x17, group=4),
        ]
        (b / "Alternatives" / "000" / "ProjectData").write_bytes(_pack_project_data(b"".join(recs)))
        (b / "Alternatives" / "000" / "MetaData.plist").write_bytes(plistlib.dumps(dict(SampleRate=SR)))

        f, rep, _ = import_project.convert(b, self.tmp / "out-freeze", log=_quiet)
        proj = ardour.read(f)
        # Empty track Guitar gets its matched freeze file directly
        gtr = proj.track("Guitar")
        self.assertEqual(gtr.kind, "audio")
        self.assertEqual(len(gtr.clips), 1)
        self.assertAlmostEqual(gtr.clips[0].length, 2.5, places=2)
        # MIDI track Keys keeps its MIDI notes AND gets a companion "Keys (Freeze)" audio track
        keys = proj.track("Keys")
        self.assertEqual(keys.kind, "midi")
        keys_frz = proj.track("Keys (Freeze)")
        self.assertEqual(keys_frz.kind, "audio")
        self.assertEqual(len(keys_frz.clips), 1)
        self.assertAlmostEqual(keys_frz.clips[0].length, 3.0, places=2)
        # Unmatched freeze file is clearly reported in IMPORT-REPORT.md
        report = rep.read_text(encoding="utf-8")
        self.assertIn("UnmatchedMystery.wav", report)
        self.assertIn("Freeze Files", report)


class BandVariant2MobileBinaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hx-band-v2-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_mobile_root_level_binary_band_roundtrip(self):
        src = _make_mobile_binary_band(self.tmp, name="MobileJam", pd_name="projectData", sr=44100, with_meta=True)
        self.assertEqual(import_project.kind_of(src), "band")

        f, rep, summary = import_project.convert(src, self.tmp / "out-mob", log=_quiet)
        self.assertIn("(.band)", summary)
        self.assertEqual(ET.parse(f).getroot().get("sample-rate"), "44100")
        proj = ardour.read(f)
        self.assertAlmostEqual(proj.tempo, 120.0, places=3)
        self.assertEqual([t.name for t in proj.tracks if t.kind == "audio"], ["Vocal", "Drums"])
        self.assertAlmostEqual(proj.track("Vocal").clips[0].start, 0.0, places=3)
        self.assertAlmostEqual(proj.track("Vocal").clips[0].length, 3.0, places=2)
        self.assertAlmostEqual(proj.track("Drums").clips[0].start, 1.0, places=3)   # 2 beats at 120 BPM = 1.0s
        self.assertIn("(.band)", rep.read_text(encoding="utf-8"))

    def test_mobile_root_binary_without_metadata_plist_infers_audio_sample_rate(self):
        src = _make_mobile_binary_band(self.tmp, name="NoMeta", pd_name="ProjectData", sr=44100, with_meta=False)
        f, _, _ = import_project.convert(src, self.tmp / "out-nometa", log=_quiet)
        self.assertEqual(ET.parse(f).getroot().get("sample-rate"), "44100")
        proj = ardour.read(f)
        self.assertEqual(len(proj.track("Vocal").clips), 1)


class BandVariant3LegacyXmlTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hx-band-v3-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_legacy_gzipped_xml_band_full_roundtrip(self):
        src = _make_xml_band(self.tmp, name="OldGzipped", gzipped=True, sr=44100)
        self.assertEqual(import_project.kind_of(src), "band")

        f, rep, summary = import_project.convert(src, self.tmp / "out-xml-gz", log=_quiet)
        self.assertIn("legacy gzipped-XML (.band)", summary)
        self.assertEqual(ET.parse(f).getroot().get("sample-rate"), "44100")

        proj = ardour.read(f)
        self.assertAlmostEqual(proj.tempo, 108.0, places=3)
        self.assertEqual(proj.meter, (6, 8))

        gtr = proj.track("Guitar")
        vox = proj.track("Vocal")
        syn = proj.track("Synth")
        self.assertEqual(len(gtr.clips), 1)
        # Beat 4 at 108 BPM = 4 * 60 / 108 = 2.2222s
        self.assertAlmostEqual(gtr.clips[0].start, 4.0 * 60.0 / 108.0, places=3)
        self.assertAlmostEqual(gtr.clips[0].take.offset, 0.5, places=3)
        self.assertAlmostEqual(gtr.clips[0].length, 2.0, places=3)
        self.assertAlmostEqual(gtr.clips[0].fade_in, 0.05, places=3)
        self.assertAlmostEqual(gtr.clips[0].fade_out, 0.1, places=3)

        self.assertTrue(vox.muted)
        self.assertTrue(vox.solo)
        self.assertAlmostEqual(vox.clips[0].start, 1.5, places=3)

        self.assertEqual(syn.kind, "midi")
        self.assertEqual(len(syn.clips), 1)

        root, routes = route_by_name(f)
        self.assertAlmostEqual(gain_of(routes["Guitar"]), 10 ** (-6.0 / 20.0), places=3)
        self.assertAlmostEqual(gain_of(routes["Master"]), 10 ** (-2.0 / 20.0), places=3)
        pan_vals = [float(c.get("value")) for c in routes["Guitar"].iter("Controllable") if c.get("name") == "pan-azimuth"]
        # pan -0.5 maps to Ardour azimuth 0.25 (0=L, 0.5=C, 1=R)
        self.assertTrue(pan_vals)
        self.assertAlmostEqual(pan_vals[0], 0.25, places=2)
        gtr_lv2 = [p.get("unique-id") for p in routes["Guitar"] if p.tag == "Processor" and p.get("type") == "lv2"]
        self.assertEqual(gtr_lv2, ["urn:ardour:a-eq", "urn:ardour:a-delay"])
        marks = [l.get("name") for l in root.iter("Location") if l.get("flags") == "IsMark"]
        self.assertEqual(marks, ["Chorus"])
        report = rep.read_text(encoding="utf-8")
        self.assertIn("3 notes", report)

    def test_legacy_plain_xml_with_media_table(self):
        xml = '''<?xml version="1.0" encoding="UTF-8"?>
<song bpm="95">
  <media>
    <file id="m1" name="guitar.wav" path="Media/guitar.wav"/>
  </media>
  <tracks>
    <track name="Acoustic" type="audio" volume="1.0" pan="0">
      <regions>
        <region name="Verse" fileId="m1" startBeat="0" durationSec="2.5"/>
      </regions>
    </track>
  </tracks>
</song>
'''
        src = _make_xml_band(self.tmp, name="PlainXml", xml_text=xml, gzipped=False, sr=44100)
        f, _, summary = import_project.convert(src, self.tmp / "out-plain", log=_quiet)
        self.assertIn("legacy XML (.band)", summary)
        proj = ardour.read(f)
        self.assertAlmostEqual(proj.tempo, 95.0, places=3)
        self.assertAlmostEqual(proj.track("Acoustic").clips[0].length, 2.5, places=3)

    def test_minimal_or_unreadable_xml_falls_back_cleanly_to_output_or_media(self):
        # Case A: minimal XML with valid Output/Output.wav bounce
        b1 = self.tmp / "MinimalBounce.band"
        (b1 / "Output").mkdir(parents=True)
        tone(b1 / "Output" / "Output.wav", seconds=2.5, sr=44100, f=330.0)
        (b1 / "projectData").write_bytes(gzip.compress(b'<?xml version="1.0"?><song tempo="96"/>'))

        f1, rep1, summary1 = import_project.convert(b1, self.tmp / "out-fb-output", log=_quiet)
        self.assertIn("fallback (.band)", summary1)
        proj1 = ardour.read(f1)
        self.assertAlmostEqual(proj1.tempo, 96.0, places=3)
        self.assertEqual(len(proj1.track("Output Bounce").clips), 1)
        self.assertAlmostEqual(proj1.track("Output Bounce").clips[0].length, 2.5, places=2)
        report1 = rep1.read_text(encoding="utf-8")
        self.assertIn("Output/Output.wav", report1)
        self.assertIn("no decodable arrangement regions", report1)

        # Case B: malformed XML with valid Media/ stem
        b2 = self.tmp / "MalformedWithStem.band"
        (b2 / "Media").mkdir(parents=True)
        tone(b2 / "Media" / "piano_stem.wav", seconds=2.0, sr=44100, f=261.6)
        (b2 / "projectData").write_bytes(b"<?xml version='1.0'?><song><tracks><broken")

        f2, rep2, _ = import_project.convert(b2, self.tmp / "out-fb-media", log=_quiet)
        proj2 = ardour.read(f2)
        self.assertEqual(len(proj2.track("piano_stem").clips), 1)
        self.assertIn("could not be parsed", rep2.read_text(encoding="utf-8"))


@unittest.skipUnless(FFMPEG, "ffmpeg is required to generate compressed .m4a / ALAC .caf fixtures")
class BandCompressedAudioTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hx-band-m4a-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_m4a_inside_modern_binary_band_transcodes_to_playable_wav(self):
        raw_wav = tone(self.tmp / "src_lead.wav", seconds=2.0, sr=44100, f=440.0)
        m4a = _encode_ffmpeg(raw_wav, self.tmp / "lead.m4a", "aac", extra=("-b:a", "128k"))

        src = _make_modern_band(
            self.tmp, name="CompressedBinary", sr=44100, with_midi=False, with_plugins=False,
            audio_filename="lead.m4a", audio_path=m4a,
        )
        before_files = sorted(str(p.relative_to(src)) for p in src.rglob("*"))

        out_dir = self.tmp / "out-m4a-bin"
        f, rep, _ = import_project.convert(src, out_dir, log=_quiet)
        proj = ardour.read(f)
        bass = proj.track("Bass")
        self.assertEqual(len(bass.clips), 1)
        self.assertGreater(bass.clips[0].length, 1.5)

        audio_dir = out_dir / "interchange" / out_dir.name / "audiofiles"
        wavs = sorted(audio_dir.glob("lead*.wav"))
        self.assertGreaterEqual(len(wavs), 1)
        y, sr = sf.read(str(wavs[0]))
        self.assertEqual(sr, 44100)
        self.assertTrue(np.isfinite(y).all())
        self.assertGreater(float(np.sqrt(np.mean(y ** 2))), 0.05)

        self.assertIn("transcoded from compressed audio", rep.read_text(encoding="utf-8"))
        # Source .band must never be modified
        self.assertEqual(sorted(str(p.relative_to(src)) for p in src.rglob("*")), before_files)

    def test_m4a_and_alac_caf_inside_legacy_xml_band_transcode_cleanly(self):
        raw_wav = tone(self.tmp / "src_a.wav", seconds=2.0, sr=44100, f=330.0)
        b = self.tmp / "CompressedXml.band"
        (b / "Media").mkdir(parents=True)
        _encode_ffmpeg(raw_wav, b / "Media" / "synth.m4a", "aac", extra=("-b:a", "128k"))
        _encode_ffmpeg(raw_wav, b / "Media" / "pad.caf", "alac")

        xml = '''<?xml version="1.0" encoding="UTF-8"?>
<song tempo="120">
  <tracks>
    <track name="Synth" type="audio">
      <regions><region name="SynthClip" file="synth.m4a" position="0"/></regions>
    </track>
    <track name="Pad" type="audio">
      <regions><region name="PadClip" file="pad.caf" position="2" durationSec="1.5"/></regions>
    </track>
  </tracks>
</song>
'''
        (b / "projectData").write_bytes(gzip.compress(xml.encode("utf-8")))

        out_dir = self.tmp / "out-m4a-xml"
        f, rep, _ = import_project.convert(b, out_dir, log=_quiet)
        proj = ardour.read(f)
        self.assertGreater(proj.track("Synth").clips[0].length, 1.5)
        self.assertAlmostEqual(proj.track("Pad").clips[0].length, 1.5, places=2)
        report = rep.read_text(encoding="utf-8")
        self.assertIn("synth.m4a: transcoded from compressed audio", report)
        self.assertIn("pad.caf: transcoded from compressed audio", report)


class BandZippedArchiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hx-band-zip-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_zipped_band_imports_cleanly_and_ignores_zip_slip_entries(self):
        src = _make_xml_band(self.tmp, name="ZippedSong", gzipped=True, sr=44100)
        zpath = self.tmp / "ZippedSong.band.zip"
        with zipfile.ZipFile(zpath, "w") as zf:
            for p in src.rglob("*"):
                if p.is_file():
                    zf.write(p, f"ZippedSong.band/{p.relative_to(src).as_posix()}")
            zf.writestr("../../escaped_slip.txt", "should never be extracted")

        self.assertEqual(import_project.kind_of(zpath), "band")
        out_dir = self.tmp / "out-zip"
        f, _, summary = import_project.convert(zpath, out_dir, log=_quiet)
        self.assertIn("(.band)", summary)
        proj = ardour.read(f)
        self.assertEqual(len(proj.track("Guitar").clips), 1)
        self.assertFalse((self.tmp / "escaped_slip.txt").exists())


class BandSecurityAndErrorsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hx-band-sec-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_path_traversal_and_symlink_escape_refused_in_xml(self):
        outside = tone(self.tmp / "outside_secret.wav", seconds=2.0, sr=44100, f=660.0)
        b = self.tmp / "HostileXml.band"
        (b / "Media").mkdir(parents=True)
        tone(b / "Media" / "safe.wav", seconds=2.0, sr=44100, f=220.0)
        symlink_made = False
        try:
            (b / "Media" / "escape.wav").symlink_to(outside)
            symlink_made = True
        except OSError:
            pass

        xml = '''<?xml version="1.0" encoding="UTF-8"?>
<song tempo="120">
  <tracks>
    <track name="Safe" type="audio">
      <regions>
        <region name="OK" file="safe.wav" position="0" durationSec="1.5"/>
        <region name="DotDot" file="../../etc/passwd" position="2" durationSec="1.0"/>
        <region name="BackslashDotDot" file="..\\..\\outside_secret.wav" position="4" durationSec="1.0"/>
        <region name="UpAudio" file="../outside_secret.wav" position="6" durationSec="1.0"/>
        <region name="SymlinkEscape" file="escape.wav" position="8" durationSec="1.0"/>
      </regions>
    </track>
  </tracks>
</song>
'''
        (b / "projectData").write_bytes(xml.encode("utf-8"))

        # Even with allow_outside=True, relative traversal and escaping symlinks MUST be refused!
        out_dir = self.tmp / "out-sec-xml"
        f, rep, _ = import_project.convert(b, out_dir, allow_outside=True, log=_quiet)
        proj = ardour.read(f)
        self.assertEqual([c.name for c in proj.track("Safe").clips], ["OK"])
        audiofiles = [p.name for p in (out_dir / "interchange" / out_dir.name / "audiofiles").iterdir()]
        self.assertTrue(all("outside_secret" not in n and "passwd" not in n and "escape" not in n for n in audiofiles))
        report = rep.read_text(encoding="utf-8")
        self.assertIn("refused unsafe audio file path", report)
        if symlink_made:
            self.assertIn("refused symlink", report)

    def test_path_traversal_refused_in_binary_aufl(self):
        b = _make_modern_band(
            self.tmp, name="HostileBin", with_midi=False, with_plugins=False,
            extra_recs=[
                rec("AuFl", aufl("../../etc/passwd"), group=99),
                rec("AuRg", aurg(0, SR, "evil_reg"), group=99, index=0),
            ],
        )
        # Add a placement referencing group 99 (the traversal file)
        alt = b / "Alternatives" / "000"
        recs = import_logic.records((alt / "ProjectData").read_bytes())
        rebuilt = []
        for r in recs:
            if r.tag == "EvSq" and r.cls == 0x17 and r.group == 4:
                rebuilt.append(rec("EvSq", r.data[:-16] + place(1920, 1, 99, 0) + END, cls=0x17, group=4))
            else:
                rebuilt.append(rec(r.tag, r.data, cls=r.cls, group=r.group, index=r.index, sub=r.sub))
        (alt / "ProjectData").write_bytes(_pack_project_data(b"".join(rebuilt)))

        out_dir = self.tmp / "out-sec-bin"
        f, rep, _ = import_project.convert(b, out_dir, allow_outside=True, log=_quiet)
        proj = ardour.read(f)
        self.assertEqual(len(proj.track("Bass").clips), 1)
        report = rep.read_text(encoding="utf-8")
        self.assertIn("refused unsafe audio file path", report)
        self.assertIn("../../etc/passwd", report)

    def test_xml_doctype_entity_bomb_refused_even_when_output_audio_exists(self):
        b = self.tmp / "XmlBomb.band"
        (b / "Output").mkdir(parents=True)
        tone(b / "Output" / "Output.wav", seconds=1.0, sr=44100)
        bomb = b'<?xml version="1.0"?><!DOCTYPE song [<!ENTITY x "boom">]><song>&x;</song>'
        (b / "projectData").write_bytes(gzip.compress(bomb))

        out_dir = self.tmp / "out-bomb"
        with self.assertRaises(SystemExit) as cm:
            import_project.convert(b, out_dir, log=_quiet)
        self.assertIn("refused", str(cm.exception).lower())
        self.assertFalse(out_dir.exists())

    def test_corrupted_binary_empty_and_non_project_band_clean_errors(self):
        # 1. Truncated modern binary ProjectData
        bad_modern = _make_modern_band(self.tmp, name="TruncMod")
        pd = bad_modern / "Alternatives" / "000" / "ProjectData"
        pd.write_bytes(pd.read_bytes()[:-9])
        with self.assertRaises(SystemExit):
            import_project.convert(bad_modern, self.tmp / "out-bad-mod", log=_quiet)
        self.assertFalse((self.tmp / "out-bad-mod").exists())

        # 2. Truncated mobile root binary projectData
        bad_mob = _make_mobile_binary_band(self.tmp, name="TruncMob")
        mpd = bad_mob / "projectData"
        mpd.write_bytes(mpd.read_bytes()[:-9])
        with self.assertRaises(SystemExit):
            import_project.convert(bad_mob, self.tmp / "out-bad-mob", log=_quiet)
        self.assertFalse((self.tmp / "out-bad-mob").exists())

        # 3. Empty .band directory
        empty = self.tmp / "Empty.band"
        empty.mkdir()
        with self.assertRaises(SystemExit):
            import_project.convert(empty, self.tmp / "out-empty", log=_quiet)
        self.assertFalse((self.tmp / "out-empty").exists())

        # 4. Garbage projectData with no audio anywhere
        garbage = self.tmp / "Garbage.band"
        garbage.mkdir()
        (garbage / "projectData").write_bytes(b"\x00\x01\x02not a project")
        with self.assertRaises(SystemExit):
            import_project.convert(garbage, self.tmp / "out-garbage", log=_quiet)
        self.assertFalse((self.tmp / "out-garbage").exists())

        # 5. Plain text file masquerading as .band
        fake = self.tmp / "Fake.band"
        fake.write_text("not a package", encoding="utf-8")
        with self.assertRaises(SystemExit):
            import_project.convert(fake, self.tmp / "out-fake", log=_quiet)
        self.assertFalse((self.tmp / "out-fake").exists())

        # 6. Output folder inside the .band bundle refused
        valid = _make_mobile_binary_band(self.tmp, name="GuardCheck")
        with self.assertRaises(SystemExit):
            import_project.convert(valid, valid / "inside_out", log=_quiet)

    def test_cli_main_with_from_band_flag(self):
        import contextlib
        import io
        src = _make_mobile_binary_band(self.tmp, name="CliSong")
        out_dir = self.tmp / "cli-out"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            import_project.main([str(src), str(out_dir), "--from", "band", "--sr", "48000"])
        f = next(out_dir.glob("*.ardour"))
        self.assertEqual(ET.parse(f).getroot().get("sample-rate"), "48000")
        self.assertIn("(.band)", buf.getvalue())

    def test_stock_plugin_stand_in_mapping_table(self):
        expected = {
            "Visual EQ": "urn:ardour:a-eq",
            "Channel EQ": "urn:ardour:a-eq",
            "Compressor": "urn:ardour:a-comp#stereo",
            "Master Reverb": "urn:hypnomix:reverb",
            "Track Reverb": "urn:hypnomix:reverb",
            "Space Designer": "urn:hypnomix:reverb",
            "Master Echo": "urn:ardour:a-delay",
            "Track Echo": "urn:ardour:a-delay",
            "Stereo Delay": "urn:ardour:a-delay",
        }
        for pname, want_uri in expected.items():
            got, note = import_band._carry_band_plugin(dict(name=pname, stock=True))
            self.assertIsInstance(got, dict, pname)
            self.assertEqual(got["uri"], want_uri, pname)
            self.assertFalse(got["active"], pname)
            self.assertTrue(note, pname)


if __name__ == "__main__":
    unittest.main()
