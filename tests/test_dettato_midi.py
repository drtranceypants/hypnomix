"""Unit tests for KobiMusic Dettato (Apache-2.0) multi-instrument Audio-to-MIDI integration."""
from __future__ import annotations

import struct
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from hypnomix.app import daw as daw_mod
from hypnomix.ears import midi as ears_midi
from hypnomix.studio import audio_to_midi as a2m


def _minimal_smf_bytes() -> bytes:
    trk = b"\x00\xFF\x2F\x00"
    return b"MThd" + struct.pack(">IHHH", 6, 1, 1, 480) + b"MTrk" + struct.pack(">I", len(trk)) + trk


class _FakeTrack:
    def __init__(self, name: str, program: int, is_drum: bool, notes):
        self.name = name
        self.program = program
        self.is_drum = is_drum
        self.notes = notes


class _FakeResult:
    def __init__(self, tracks):
        self.tracks = tracks

    def save_midi(self, path: str) -> None:
        Path(path).write_bytes(_minimal_smf_bytes())


def _fake_dettato_module():
    tracks = [
        _FakeTrack("Acoustic Grand Piano", 0, False, np.array([[0.0, 0.5, 60, 100], [0.0, 0.5, 64, 92]], dtype=np.float32)),
        _FakeTrack("Electric Bass", 33, False, np.array([[0.5, 1.0, 40, 96]], dtype=np.float32)),
        _FakeTrack("Drums", 0, True, np.array([[0.0, 0.1, 36, 112], [0.5, 0.6, 38, 108]], dtype=np.float32)),
    ]
    mod = types.ModuleType("dettato")
    mod.transcribe = lambda path: _FakeResult(tracks)

    class _FakeDettato:
        @classmethod
        def from_pretrained(cls, device: str):
            inst = cls()
            inst.device = device
            return inst

        def transcribe(self, path: str):
            return _FakeResult(tracks)

    mod.Dettato = _FakeDettato
    return mod


class TestDettatoMidi(unittest.TestCase):
    def test_transcribe_dettato_extracts_multitrack_and_drums(self):
        fake_mod = _fake_dettato_module()
        with mock.patch.dict(sys.modules, {"dettato": fake_mod}):
            midi_bytes, notes = ears_midi.transcribe_dettato("song.wav", bpm=120.0)
            self.assertTrue(midi_bytes.startswith(b"MThd"))
            self.assertEqual(len(notes), 5)
            drums = [n for n in notes if n[4]["is_drum"]]
            melodic = [n for n in notes if not n[4]["is_drum"]]
            self.assertEqual({n[2] for n in drums}, {36, 38})
            self.assertEqual({n[2] for n in melodic}, {40, 60, 64})
            self.assertEqual(melodic[0][4]["track"], "Acoustic Grand Piano")
            self.assertEqual(melodic[-1][4]["program"], 33)

            # Explicit device path uses Dettato.from_pretrained
            _, cpu_notes = ears_midi.transcribe_dettato("song.wav", bpm=120.0, device="cpu")
            self.assertEqual(len(cpu_notes), 5)

    def test_audio_to_midi_prefers_dettato_when_installed(self):
        fake_mod = _fake_dettato_module()
        sr = 22050
        t = np.arange(sr) / sr
        sig = 0.4 * np.sin(2 * np.pi * 261.63 * t)

        with mock.patch.dict(sys.modules, {"dettato": fake_mod}), \
                mock.patch.object(ears_midi, "dettato_available", return_value=True):
            harm = a2m.convert_audio_to_midi_result(sig, sr, mode="harmony", bpm=120.0, backend="auto")
            self.assertEqual(harm["engine"], "dettato")
            self.assertEqual({n["note"] for n in harm["notes"]}, {40, 60, 64})
            self.assertEqual(len(harm["tracks"]), 3)

            mel = a2m.convert_audio_to_midi_result(sig, sr, mode="melody", bpm=120.0, backend="dettato")
            self.assertEqual(mel["engine"], "dettato")
            # Simultaneous C4+E4 at beat 0 reduced to 1 monophonic note, plus E2 at beat 1
            self.assertEqual(len(mel["notes"]), 2)

            drm = a2m.convert_audio_to_midi_result(sig, sr, mode="drums", bpm=120.0, backend="dettato")
            self.assertEqual(drm["engine"], "dettato")
            self.assertEqual({n["note"] for n in drm["notes"]}, {36, 38})

            # DAW HTTP handler passes backend="dettato" and returns tracks summary
            status, payload = daw_mod.audio_to_midi_post({
                "action": "convert",
                "mode": "harmony",
                "bpm": 120.0,
                "sr": sr,
                "samples": sig.tolist()[:4096],
                "backend": "dettato",
            })
            self.assertEqual(status, 200)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["engine"], "dettato")
            self.assertEqual(len(payload["tracks"]), 3)

    def test_falls_back_cleanly_when_dettato_missing(self):
        sr = 22050
        t = np.arange(sr // 2) / sr
        sig = 0.4 * np.sin(2 * np.pi * 440.0 * t)
        with mock.patch.object(ears_midi, "dettato_available", return_value=False):
            res = a2m.convert_audio_to_midi_result(sig, sr, mode="melody", bpm=120.0, backend="dettato")
            self.assertEqual(res["engine"], "builtin")
            self.assertTrue(len(res["notes"]) >= 1)

            # mode="multitrack" falls back cleanly to "harmony" when Dettato is unavailable
            res_mt = a2m.convert_audio_to_midi_result(sig, sr, mode="multitrack", bpm=120.0, backend="dettato")
            self.assertEqual(res_mt["engine"], "builtin")
            self.assertEqual(res_mt["mode"], "harmony")
            self.assertTrue(len(res_mt["notes"]) >= 1)

    def test_multitrack_single_pass_mixed_and_drum_only_clips(self):
        sr = 22050
        t = np.arange(sr) / sr
        sig = 0.4 * np.sin(2 * np.pi * 261.63 * t)

        # 1. Mixed clip: returns melodic + drum notes in a SINGLE Dettato inference call
        calls: list[str] = []
        mixed_mod = _fake_dettato_module()
        orig_transcribe = mixed_mod.transcribe

        def _counting_transcribe(path: str):
            calls.append(path)
            return orig_transcribe(path)

        mixed_mod.transcribe = _counting_transcribe

        with mock.patch.dict(sys.modules, {"dettato": mixed_mod}), \
                mock.patch.object(ears_midi, "dettato_available", return_value=True):
            res = a2m.convert_audio_to_midi_result(sig, sr, mode="multitrack", bpm=120.0, backend="dettato")
            self.assertEqual(len(calls), 1, "Dettato must be invoked only ONCE for mode='multitrack'")
            self.assertEqual(res["engine"], "dettato")
            self.assertEqual(res["mode"], "multitrack")
            self.assertEqual(len(res["tracks"]), 3)
            self.assertEqual(len(res["notes"]), 5)
            drums = [n for n in res["notes"] if n.get("is_drum")]
            melodic = [n for n in res["notes"] if not n.get("is_drum")]
            self.assertEqual({n["note"] for n in drums}, {36, 38})
            self.assertEqual({n["note"] for n in melodic}, {40, 60, 64})
            self.assertTrue(all("track_name" in n and "instrument" in n and "program" in n for n in res["notes"]))

            # DAW HTTP handler routes mode="multitrack" in one pass
            status, payload = daw_mod.audio_to_midi_post({
                "action": "convert",
                "mode": "multitrack",
                "bpm": 120.0,
                "sr": sr,
                "samples": sig.tolist()[:4096],
                "backend": "dettato",
            })
            self.assertEqual(status, 200, payload)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["engine"], "dettato")
            self.assertEqual(len(calls), 2)
            self.assertEqual(len(payload["notes"]), 5)

        # 2. Drum-only clip: returns drum notes (is_drum=True) instead of empty/failing
        drum_only_calls: list[str] = []
        drum_only_mod = types.ModuleType("dettato")
        drum_tracks = [_FakeTrack("Drums", 0, True, np.array([[0.0, 0.1, 36, 118], [0.5, 0.6, 38, 110]], dtype=np.float32))]

        def _drum_only_transcribe(path: str):
            drum_only_calls.append(path)
            return _FakeResult(drum_tracks)

        drum_only_mod.transcribe = _drum_only_transcribe

        with mock.patch.dict(sys.modules, {"dettato": drum_only_mod}), \
                mock.patch.object(ears_midi, "dettato_available", return_value=True):
            res_d = a2m.convert_audio_to_midi_result(sig, sr, mode="multitrack", bpm=120.0, backend="dettato")
            self.assertEqual(len(drum_only_calls), 1)
            self.assertEqual(res_d["engine"], "dettato")
            self.assertEqual(len(res_d["notes"]), 2)
            self.assertTrue(all(n["is_drum"] is True for n in res_d["notes"]))
            self.assertEqual({n["note"] for n in res_d["notes"]}, {36, 38})
            self.assertEqual(res_d["notes"][0]["track_name"], "Drums")
            self.assertEqual(len(res_d["tracks"]), 1)
            self.assertTrue(res_d["tracks"][0]["is_drum"])


if __name__ == "__main__":
    unittest.main()
