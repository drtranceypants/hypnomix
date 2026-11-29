"""Tests for default drum kit assignment on imported MIDI drum tracks (and fallback when unavailable)."""
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from hypnomix.app import daw_sounds as DS
from hypnomix.project import ardour, drum_kit, import_project, importer


def _vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def _mthd(fmt, ntrks, tpq=480):
    return b"MThd" + struct.pack(">IHHH", 6, fmt, ntrks, tpq)


def _mtrk(events):
    body = b"".join(_vlq(dt) + ev for dt, ev in events) + b"\x00\xff\x2f\x00"
    return b"MTrk" + struct.pack(">I", len(body)) + body


def _sf2_keys(path):
    raw = Path(path).read_bytes()
    chunks, at = {}, 12
    while at < len(raw):
        n = struct.unpack("<I", raw[at + 4:at + 8])[0]
        body, sub = raw[at + 12:at + 8 + n], 0
        while sub < len(body):
            m = struct.unpack("<I", body[sub + 4:sub + 8])[0]
            chunks[body[sub:sub + 4].decode()] = body[sub + 8:sub + 8 + m]
            sub += 8 + m + (m & 1)
        at += 8 + n + (n & 1)
    gens = [struct.unpack("<HH", chunks["igen"][i:i + 4]) for i in range(0, len(chunks["igen"]) - 4, 4)]
    return {v & 0xFF for g, v in gens if g == 43}


class DefaultDrumKitImport(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def _project_with_drums_and_piano(self):
        src = self.tmp / "song.logicx"
        src.mkdir()
        return {
            "name": "Beat Song",
            "daw": "Test DAW",
            "source": str(src),
            "bpm": 120.0,
            "num": 4,
            "den": 4,
            "tracks": [
                {
                    "name": "Drums",
                    "kind": "midi",
                    "plugins": ["Missing Drum Kit"],
                    "midi": [{
                        "name": "Beat",
                        "start": 0.0,
                        "length": 4.0,
                        "notes": [
                            {"start": 0.0, "duration": 0.25, "pitch": 36, "velocity": 100},
                            {"start": 1.0, "duration": 0.25, "pitch": 38, "velocity": 100},
                            {"start": 1.5, "duration": 0.25, "pitch": 42, "velocity": 90},
                            {"start": 2.0, "duration": 0.25, "pitch": 44, "velocity": 90},
                            {"start": 2.5, "duration": 0.25, "pitch": 46, "velocity": 90},
                            {"start": 3.0, "duration": 0.25, "pitch": 49, "velocity": 95},
                            {"start": 3.5, "duration": 0.25, "pitch": 51, "velocity": 95},
                        ],
                    }],
                },
                {
                    "name": "Piano",
                    "kind": "midi",
                    "plugins": ["Missing Piano"],
                    "midi": [{
                        "name": "Chords",
                        "start": 0.0,
                        "length": 4.0,
                        "notes": [{"start": 0.0, "duration": 1.0, "pitch": 60, "velocity": 90}],
                    }],
                },
            ],
        }

    def test_imported_drum_track_gets_default_kit_and_gm_mapping(self):
        out = self.tmp / "out-ok"
        f, rep, _ = importer.convert(self._project_with_drums_and_piano(), out, log=lambda *_: None)
        root = ET.parse(f).getroot()
        routes = {rt.get("name"): rt for rt in root.findall("./Routes/Route")}
        self.assertIn("Drums", routes)
        self.assertIn("Piano", routes)

        drums = routes["Drums"]
        procs = [p for p in drums.findall("Processor") if p.get("unique-id") == drum_kit.KIT_PLAYER_URI]
        self.assertEqual(len(procs), 1)
        self.assertEqual(procs[0].get("name"), drum_kit.DEFAULT_KIT_LABEL)
        val = procs[0].find("./lv2/State/Value")
        self.assertIsNotNone(val)
        self.assertEqual(val.get("value"), drum_kit.DEFAULT_KIT_REL)
        self.assertEqual((drums.find("Comment").text or ""), drum_kit.DEFAULT_KIT_LABEL)

        # Audio output is wired to Master so the default kit plays
        out_io = next(io for io in drums.findall("IO") if io.get("direction") == "Output")
        conns = [c.get("other") for c in out_io.findall("./Port/Connection")]
        self.assertEqual(conns, ["Master/audio_in 1", "Master/audio_in 2"])

        # Bundled SoundFont exists in session externals/ and maps GM drum notes (kick, snare, hats, toms, crash, ride)
        sf2 = out / drum_kit.DEFAULT_KIT_REL
        self.assertTrue(sf2.is_file())
        keys = _sf2_keys(sf2)
        self.assertTrue({36, 38, 42, 44, 46, 41, 43, 45, 47, 48, 50, 49, 51, 53, 57, 59} <= keys)

        # Non-drum MIDI track stays silent without the default drum kit
        piano = routes["Piano"]
        self.assertEqual([p for p in piano.findall("Processor") if p.get("unique-id") == drum_kit.KIT_PLAYER_URI], [])

        # IMPORT-REPORT.md documents the default kit
        report_text = rep.read_text(encoding="utf-8")
        self.assertIn("## Default drum kit", report_text)
        self.assertIn("Drums", report_text)
        self.assertIn(drum_kit.DEFAULT_KIT_LABEL, report_text)

        # Session reads back cleanly
        rb = ardour.read(f)
        self.assertIn("Drums", [t.name for t in rb.tracks])

    def test_fallback_when_default_kit_unavailable(self):
        out = self.tmp / "out-fallback"
        with mock.patch.object(DS, "kit_file", side_effect=RuntimeError("sampler not available")):
            f, rep, _ = importer.convert(self._project_with_drums_and_piano(), out, log=lambda *_: None)
        root = ET.parse(f).getroot()
        routes = {rt.get("name"): rt for rt in root.findall("./Routes/Route")}
        drums = routes["Drums"]

        # No a-fluidsynth processor attached
        self.assertEqual([p for p in drums.findall("Processor") if p.get("unique-id") == drum_kit.KIT_PLAYER_URI], [])
        # Silent label explains why
        comment = drums.find("Comment").text or ""
        self.assertIn("Silent", comment)
        self.assertIn("sampler not available", comment)
        # IMPORT-REPORT.md records the fallback and reason
        report_text = rep.read_text(encoding="utf-8")
        self.assertIn("## Default drum kit", report_text)
        self.assertIn("left silent", report_text)
        self.assertIn("sampler not available", report_text)

    def test_midi_file_import_with_drum_track_name_gets_default_kit(self):
        src = self.tmp / "drums.mid"
        trk = _mtrk([
            (0, b"\xff\x03\x05Drums"),
            (0, b"\x99\x24\x64"),
            (240, b"\x89\x24\x00"),
            (0, b"\x99\x26\x64"),
            (240, b"\x89\x26\x00"),
        ])
        src.write_bytes(_mthd(0, 1) + trk)
        out = self.tmp / "out-mid"
        f, rep, _ = import_project.convert(src, out, log=lambda *_: None)
        root = ET.parse(f).getroot()
        routes = {rt.get("name"): rt for rt in root.findall("./Routes/Route") if rt.get("name") != "Master"}
        self.assertEqual(len(routes), 1)
        rt = next(iter(routes.values()))
        self.assertEqual(len([p for p in rt.findall("Processor") if p.get("unique-id") == drum_kit.KIT_PLAYER_URI]), 1)
        self.assertIn("## Default drum kit", rep.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
