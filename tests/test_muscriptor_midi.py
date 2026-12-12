"""Unit tests for MuScriptor CLI Audio-to-MIDI integration & SMF parser."""

import os
import stat
import sys
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from hypnomix.ears import midi as ears_midi
from hypnomix.studio import audio_to_midi as a2m


def _vlq(n: int) -> bytes:
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def _build_test_smf(path: Path) -> None:
    """Write a minimal valid Type 1 SMF with 2 tracks: Piano (ch 0) and Drums (ch 9) at 120 BPM."""
    tpq = 480
    # Track 1: Piano C4 (60) + E4 (64) at beat 0 for 1 beat
    t1 = bytearray()
    t1 += _vlq(0) + b"\xFF\x51\x03" + struct.pack(">I", 500_000)[1:]  # 120 BPM
    name1 = b"Piano"
    t1 += _vlq(0) + b"\xFF\x03" + _vlq(len(name1)) + name1
    t1 += _vlq(0) + bytes([0x90, 60, 100])
    t1 += _vlq(0) + bytes([0x90, 64, 90])
    t1 += _vlq(tpq) + bytes([0x80, 60, 0])
    t1 += _vlq(0) + bytes([0x80, 64, 0])
    t1 += _vlq(0) + b"\xFF\x2F\x00"

    # Track 2: Drums Kick (36) on channel 9 at beat 0 and beat 1
    t2 = bytearray()
    name2 = b"Drums"
    t2 += _vlq(0) + b"\xFF\x03" + _vlq(len(name2)) + name2
    t2 += _vlq(0) + bytes([0x99, 36, 110])
    t2 += _vlq(tpq // 2) + bytes([0x89, 36, 0])
    t2 += _vlq(tpq // 2) + bytes([0x99, 38, 105])
    t2 += _vlq(tpq // 2) + bytes([0x89, 38, 0])
    t2 += _vlq(0) + b"\xFF\x2F\x00"

    hdr = b"MThd" + struct.pack(">IHHH", 6, 1, 2, tpq)
    trk1 = b"MTrk" + struct.pack(">I", len(t1)) + bytes(t1)
    trk2 = b"MTrk" + struct.pack(">I", len(t2)) + bytes(t2)
    path.write_bytes(hdr + trk1 + trk2)


class TestMuscriptorMidi(unittest.TestCase):
    def test_smf_parser_reads_melodic_and_drum_tracks(self):
        with tempfile.TemporaryDirectory() as td:
            mid = Path(td) / "test.mid"
            _build_test_smf(mid)
            notes = ears_midi._parse_smf_notes(mid, default_bpm=120.0)
            self.assertEqual(len(notes), 4)
            drums = [n for n in notes if n[4]["is_drum"]]
            melodic = [n for n in notes if not n[4]["is_drum"]]
            self.assertEqual(len(drums), 2)
            self.assertEqual(len(melodic), 2)
            self.assertEqual({n[2] for n in drums}, {36, 38})
            self.assertEqual({n[2] for n in melodic}, {60, 64})
            self.assertAlmostEqual(melodic[0][0], 0.0, places=3)
            self.assertAlmostEqual(melodic[0][1], 0.5, places=3)  # 1 beat at 120 BPM = 0.5s

    def test_audio_to_midi_uses_muscriptor_when_available(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            sample_mid = td_path / "fixture.mid"
            _build_test_smf(sample_mid)

            # a fake MuScriptor CLI that copies the fixture to --output: Python, so it runs on Windows too (a .cmd
            # wrapper there, a #! script elsewhere)
            fake_py = td_path / "fake_muscriptor.py"
            fake_py.write_text(
                "import shutil, sys\n"
                "a = sys.argv[1:]\n"
                f"shutil.copyfile({str(sample_mid)!r}, a[a.index('--output') + 1])\n",
                encoding="utf-8",
            )
            if os.name == "nt":
                fake_bin = td_path / "muscriptor.cmd"
                fake_bin.write_text(f'@"{sys.executable}" "{fake_py}" %*\r\n', encoding="utf-8")
            else:
                fake_bin = td_path / "muscriptor"
                fake_bin.write_text(f"#!{sys.executable}\n" + fake_py.read_text(encoding="utf-8"), encoding="utf-8")
                fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IEXEC)

            sr = 22050
            t = np.arange(sr) / sr
            sig = 0.4 * np.sin(2 * np.pi * 261.63 * t)

            with mock.patch.object(ears_midi, "muscriptor_available", return_value=str(fake_bin)):
                harm = a2m.convert_audio_to_midi_result(sig, sr, mode="harmony", bpm=120.0, backend="auto")
                self.assertEqual(harm["engine"], "muscriptor")
                self.assertEqual({n["note"] for n in harm["notes"]}, {60, 64})
                self.assertEqual(harm["notes"][0].get("instrument"), "Piano")

                mel = a2m.convert_audio_to_midi_result(sig, sr, mode="melody", bpm=120.0, backend="muscriptor")
                self.assertEqual(mel["engine"], "muscriptor")
                self.assertEqual(len(mel["notes"]), 1)

                drm = a2m.convert_audio_to_midi_result(sig, sr, mode="drums", bpm=120.0, backend="muscriptor")
                self.assertEqual(drm["engine"], "muscriptor")
                self.assertEqual({n["note"] for n in drm["notes"]}, {36, 38})

    def test_falls_back_cleanly_when_muscriptor_missing(self):
        sr = 22050
        t = np.arange(sr // 2) / sr
        sig = 0.4 * np.sin(2 * np.pi * 440.0 * t)
        with mock.patch.object(ears_midi, "muscriptor_available", return_value=None):
            res = a2m.convert_audio_to_midi_result(sig, sr, mode="melody", bpm=120.0, backend="muscriptor")
            self.assertEqual(res["engine"], "builtin")
            self.assertTrue(len(res["notes"]) >= 1)


if __name__ == "__main__":
    unittest.main()
