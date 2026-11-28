"""Tests for hypnomix.session.groove (pure maths, Studio, REAPER, Live, audio, CLI)."""
import gzip
import io
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.project import rpp, rpp_edit
from hypnomix.session import groove


def _swung_notes(swing=0.06, bars=1):
    """Synthetic 16th-note pattern where every odd 16th is pushed late by `swing` beats,
    with accented downbeats (vel 120) and softer offbeats (vel 80)."""
    notes = []
    for i in range(16 * bars):
        beat = i * 0.25 + (swing if i % 2 == 1 else 0.0)
        vel = 120 if i % 4 == 0 else 80
        notes.append({"beat": beat, "duration": 0.2, "pitch": 36 if i % 4 == 0 else 42, "velocity": vel})
    return notes


def _straight_notes(bars=1, velocity=100):
    return [
        {"beat": i * 0.25, "duration": 0.2, "pitch": 60, "velocity": velocity}
        for i in range(16 * bars)
    ]


def _make_rpp(path, notes, ppq=960):
    lines = [
        '<REAPER_PROJECT 0.1 "7.0" 1700000000',
        "  TEMPO 120 4 4",
        "  <TRACK",
        '    NAME "Drums"',
        "    <ITEM",
        "      POSITION 0",
        "      LENGTH 4",
        "      <SOURCE MIDI",
        f"        HASDATA 1 {ppq} QN",
    ]
    events = []
    for n in notes:
        t0 = int(round(n["beat"] * ppq))
        dur = int(round(n.get("duration", 0.2) * ppq))
        events.append((t0, "90", f"{n['pitch']:02x}", f"{n['velocity']:02x}"))
        events.append((t0 + dur, "80", f"{n['pitch']:02x}", "00"))
    events.sort(key=lambda e: e[0])
    prev = 0
    for t, st, d1, d2 in events:
        lines.append(f"        E {t - prev} {st} {d1} {d2}")
        prev = t
    lines += [
        "      >",
        "    >",
        "  >",
        ">",
    ]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _make_als(path, notes, tempo=120.0):
    root = ET.Element("Ableton", {"MajorVersion": "5", "MinorVersion": "12.0_12049"})
    ls = ET.SubElement(root, "LiveSet")
    mt = ET.SubElement(ls, "MasterTrack")
    dc = ET.SubElement(mt, "DeviceChain")
    mx = ET.SubElement(dc, "Mixer")
    tp = ET.SubElement(mx, "Tempo")
    ET.SubElement(tp, "Manual", {"Value": str(tempo)})

    tracks = ET.SubElement(ls, "Tracks")
    tr = ET.SubElement(tracks, "MidiTrack", {"Id": "1"})
    nm = ET.SubElement(tr, "Name")
    ET.SubElement(nm, "EffectiveName", {"Value": "Keys"})
    tdc = ET.SubElement(tr, "DeviceChain")
    ms = ET.SubElement(tdc, "MainSequencer")
    ct = ET.SubElement(ms, "ClipTimeable")
    aa = ET.SubElement(ct, "ArrangerAutomation")
    evs = ET.SubElement(aa, "Events")
    clip = ET.SubElement(evs, "MidiClip", {"Id": "0"})
    ET.SubElement(clip, "CurrentStart", {"Value": "0"})
    ET.SubElement(clip, "CurrentEnd", {"Value": "4"})
    ET.SubElement(clip, "Name", {"Value": "Demo"})
    notes_el = ET.SubElement(clip, "Notes")
    kts = ET.SubElement(notes_el, "KeyTracks")
    kt = ET.SubElement(kts, "KeyTrack", {"Id": "0"})
    kn = ET.SubElement(kt, "Notes")
    for idx, n in enumerate(notes):
        ET.SubElement(kn, "MidiNoteEvent", {
            "Time": str(n["beat"]),
            "Duration": str(n.get("duration", 0.2)),
            "Velocity": str(n["velocity"]),
            "IsEnabled": "true",
            "NoteId": str(idx + 1),
        })
    xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    with gzip.open(path, "wb") as f:
        f.write(xml_bytes)


class GroovePureMathsTest(unittest.TestCase):
    def test_extract_and_apply_swing(self):
        swing = 0.06
        swung = _swung_notes(swing=swing, bars=1)
        g = groove.extract(swung, grid=16, bars=1, name="swing-test")
        self.assertEqual(len(g["timing"]), 16)
        self.assertEqual(len(g["velocity"]), 16)
        for i in range(16):
            expected_off = swing if i % 2 == 1 else 0.0
            self.assertAlmostEqual(g["timing"][i], expected_off, places=5)

        straight = _straight_notes(bars=1, velocity=100)

        # timing=1.0 matches the swing exactly
        full = groove.apply(straight, g, timing=1.0, velocity=0.0)
        for i, n in enumerate(full):
            self.assertAlmostEqual(n["beat"], swung[i]["beat"], places=5)
            self.assertEqual(n["velocity"], 100)

        # timing=0.5 goes halfway
        half = groove.apply(straight, g, timing=0.5, velocity=0.0)
        for i, n in enumerate(half):
            expected = i * 0.25 + (swing * 0.5 if i % 2 == 1 else 0.0)
            self.assertAlmostEqual(n["beat"], expected, places=5)

        # timing=0.0 changes nothing
        none = groove.apply(straight, g, timing=0.0, velocity=0.0)
        for i, n in enumerate(none):
            self.assertAlmostEqual(n["beat"], straight[i]["beat"], places=6)
            self.assertEqual(n["velocity"], 100)

    def test_velocity_accents_scale(self):
        swung = _swung_notes(swing=0.04, bars=1)
        g = groove.extract(swung, grid=16, bars=1)
        straight = _straight_notes(bars=1, velocity=100)

        v_full = groove.apply(straight, g, timing=0.0, velocity=1.0)
        v_half = groove.apply(straight, g, timing=0.0, velocity=0.5)
        v_zero = groove.apply(straight, g, timing=0.0, velocity=0.0)

        # Downbeats (index 0) should be louder than offbeats (index 1)
        self.assertGreater(v_full[0]["velocity"], v_full[1]["velocity"])
        self.assertGreater(v_full[0]["velocity"], v_half[0]["velocity"])
        self.assertGreater(v_half[0]["velocity"], v_zero[0]["velocity"])
        self.assertEqual(v_zero[0]["velocity"], 100)

    def test_two_bar_groove_and_random_humanise(self):
        notes = _swung_notes(swing=0.05, bars=2)
        g = groove.extract(notes, grid=16, bars=2)
        self.assertEqual(len(g["timing"]), 32)

        straight = _straight_notes(bars=2)
        r1 = groove.apply(straight, g, timing=0.5, velocity=0.5, random=0.5, seed=7)
        r2 = groove.apply(straight, g, timing=0.5, velocity=0.5, random=0.5, seed=7)
        self.assertEqual(r1, r2)
        # Randomisation perturbs at least one note relative to random=0
        no_rand = groove.apply(straight, g, timing=0.5, velocity=0.5, random=0.0)
        self.assertNotEqual([n["beat"] for n in r1], [n["beat"] for n in no_rand])

    def test_save_load_list_in_hypnomix_home(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": td}):
                g = groove.extract(_swung_notes(0.05), name="pocket-1")
                dest = groove.save_groove(g)
                self.assertTrue(dest.is_file())
                self.assertEqual(dest.parent, Path(td) / "grooves")
                self.assertEqual(groove.list_grooves(), ["pocket-1"])
                loaded = groove.load_groove("pocket-1")
                self.assertEqual(loaded["timing"], g["timing"])

    def test_extract_from_audio_onsets(self):
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "demo.wav"
            sr = 22050
            bpm = 120.0
            spb = 60.0 / bpm
            dur_s = 4 * spb + 0.5
            y = np.zeros(int(sr * dur_s), dtype=np.float32)
            # Short percussive clicks on beats 0, 1, 2, 3
            click = np.exp(-np.linspace(0, 6, 400)) * np.sin(2 * np.pi * 800 * np.arange(400) / sr)
            for b in (0.0, 1.0, 2.0, 3.0):
                idx = int(b * spb * sr)
                y[idx:idx + len(click)] += click.astype(np.float32)
            sf.write(str(wav), y, sr)
            g = groove.extract_from_audio(wav, bpm=bpm, bars=1)
            self.assertEqual(len(g["timing"]), 16)
            self.assertEqual(g["name"], "demo")


class _MockEngine:
    def __init__(self, notes, has_nudge=True):
        self.notes = notes
        self.has_nudge = has_nudge
        self.calls = []

    def has(self, *tools):
        if "midi_note_nudge" in tools:
            return self.has_nudge
        return True

    def call(self, name, args=None):
        self.calls.append((name, args or {}))
        if name == "midi_note_list":
            return {"notes": self.notes}
        return {"ok": True}


class GrooveStudioTest(unittest.TestCase):
    def test_studio_uses_nudge_when_available(self):
        swung = _swung_notes(swing=0.06)
        g = groove.extract(swung)
        engine = _MockEngine(
            [{"id": i, "beat": i * 0.25, "duration": 0.2, "pitch": 60, "velocity": 100} for i in range(4)],
            has_nudge=True,
        )
        n = groove.apply_to_studio(engine, "reg-1", g, timing=1.0, velocity=0.0)
        self.assertGreater(n, 0)
        names = [c[0] for c in engine.calls]
        self.assertEqual(names, ["midi_note_list", "midi_note_nudge"])
        payload = engine.calls[1][1]
        self.assertEqual(payload["region_id"], "reg-1")
        # Odd 16th (id=1, beat=0.25) should move by +0.06
        moved_by_id = {row["id"]: row for row in payload["notes"]}
        self.assertAlmostEqual(moved_by_id[1]["beat"], 0.31, places=5)

    def test_studio_falls_back_to_midi_note_edit(self):
        g = groove.extract(_swung_notes(swing=0.06))
        engine = _MockEngine(
            [{"id": i, "beat": i * 0.25, "duration": 0.2, "pitch": 60, "velocity": 100} for i in range(4)],
            has_nudge=False,
        )
        n = groove.apply_to_studio(engine, "reg-2", g, timing=1.0, velocity=0.0)
        self.assertEqual(n, 2)  # slots 1 and 3 moved
        names = [c[0] for c in engine.calls]
        self.assertEqual(names, ["midi_note_list", "midi_note_edit", "midi_note_edit"])


class GrooveReaperTest(unittest.TestCase):
    def test_reaper_rpp_extract_and_apply(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            src_swung = td / "swung.rpp"
            src_straight = td / "straight.rpp"
            out_rpp = td / "straight (grooved).rpp"
            _make_rpp(src_swung, _swung_notes(swing=0.06))
            _make_rpp(src_straight, _straight_notes(velocity=100))

            g = groove.extract_from_rpp(src_swung, track_name="Drums")
            self.assertAlmostEqual(g["timing"][1], 0.06, places=2)

            moved = groove.apply_to_rpp(src_straight, out_rpp, g, track_name="Drums", timing=1.0, velocity=0.0)
            self.assertEqual(moved, 16)
            self.assertTrue(out_rpp.is_file())

            # Original untouched
            orig_notes = rpp_edit.read_midi_item(rpp.load(src_straight).chunks("TRACK")[0].chunks("ITEM")[0])
            self.assertAlmostEqual(orig_notes[1]["beat"], 0.25, places=3)

            # New copy has the swung offset
            new_notes = rpp_edit.read_midi_item(rpp.load(out_rpp).chunks("TRACK")[0].chunks("ITEM")[0])
            self.assertAlmostEqual(new_notes[1]["beat"], 0.31, places=2)


class GrooveLiveTest(unittest.TestCase):
    def test_live_als_extract_and_apply(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            src_swung = td / "swung.als"
            src_straight = td / "straight.als"
            out_als = td / "straight (grooved).als"
            _make_als(src_swung, _swung_notes(swing=0.06))
            _make_als(src_straight, _straight_notes(velocity=100))

            g = groove.extract_from_als(src_swung, track_name="Keys")
            self.assertAlmostEqual(g["timing"][1], 0.06, places=4)

            moved = groove.apply_to_als(src_straight, out_als, g, track_name="Keys", timing=1.0, velocity=0.0)
            self.assertEqual(moved, 16)
            self.assertTrue(out_als.is_file())

            with gzip.open(out_als, "rb") as f:
                root = ET.fromstring(f.read())
            times = [float(ev.get("Time")) for ev in root.findall(".//MidiNoteEvent")]
            self.assertAlmostEqual(times[1], 0.31, places=4)


class GrooveCliTest(unittest.TestCase):
    def test_cli_roundtrip_and_bad_input_exit_2(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            src = td / "demo.rpp"
            out = td / "demo (grooved).rpp"
            _make_rpp(src, _swung_notes(swing=0.05))
            with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(td / "hm")}):
                groove.main(["extract", str(src), "--name", "demo-swing"])
                groove.main(["list"])
                groove.main(["show", "demo-swing"])
                groove.main(["apply", str(src), "--groove", "demo-swing", "--out", str(out)])
                self.assertTrue(out.is_file())
                with self.assertRaises(SystemExit) as cm:
                    groove.main(["extract", str(td / "missing.xyz")])
                self.assertEqual(cm.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
