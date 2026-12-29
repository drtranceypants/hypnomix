"""Unit tests for hypnomix.studio.audio_to_midi and /api/daw/audio-to-midi."""

from __future__ import annotations

import math
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

from hypnomix.app import daw
from hypnomix.studio.audio_to_midi import (
    BASE_SLICE_NOTE,
    DRUM_HAT,
    DRUM_KICK,
    DRUM_SNARE,
    convert_audio_to_midi,
    slice_audio_to_midi,
)


def _sine(freq: float, dur_sec: float, sr: int = 44100, amp: float = 0.8) -> np.ndarray:
    t = np.arange(int(round(dur_sec * sr)), dtype=np.float64) / float(sr)
    return amp * np.sin(2.0 * math.pi * freq * t)


def _perc_hit(freq: float, dur_sec: float, sr: int = 44100, decay: float = 18.0) -> np.ndarray:
    t = np.arange(int(round(dur_sec * sr)), dtype=np.float64) / float(sr)
    env = np.exp(-decay * t)
    return 0.9 * env * np.sin(2.0 * math.pi * freq * t)


class TestSliceAudioToMidi(unittest.TestCase):
    def test_slice_transients_chromatic_notes_and_max_slices(self):
        sr = 22050
        # 4 distinct percussive hits spaced 0.5s apart
        buf = np.zeros(int(2.0 * sr), dtype=np.float64)
        hit = _perc_hit(120.0, 0.15, sr=sr)
        for i in range(4):
            pos = int(i * 0.5 * sr)
            buf[pos : pos + hit.size] += hit

        res = slice_audio_to_midi(buf, sr, mode="transients", bpm=120.0, max_slices=16)
        self.assertEqual(res["mode"], "transients")
        self.assertGreaterEqual(len(res["slices"]), 3)
        self.assertLessEqual(len(res["slices"]), 16)
        self.assertEqual(len(res["slices"]), len(res["notes"]))
        for i, sl in enumerate(res["slices"]):
            self.assertEqual(sl["note"], BASE_SLICE_NOTE + i)
            self.assertEqual(res["notes"][i]["note"], BASE_SLICE_NOTE + i)
            self.assertGreaterEqual(sl["velocity"], 32)
            self.assertLessEqual(sl["velocity"], 127)

    def test_slice_beats_and_bars(self):
        sr = 22050
        # 4 seconds at 120 BPM = 8 beats = 2 bars
        buf = _sine(220.0, 4.0, sr=sr)
        beats = slice_audio_to_midi(buf, sr, mode="beats", bpm=120.0, max_slices=16)
        self.assertEqual(len(beats["slices"]), 8)
        self.assertEqual([n["note"] for n in beats["notes"]], list(range(36, 44)))
        self.assertAlmostEqual(beats["slices"][1]["startSec"], 0.5, places=3)

        bars = slice_audio_to_midi(buf, sr, mode="bars", bpm=120.0, max_slices=16)
        self.assertEqual(len(bars["slices"]), 2)
        self.assertAlmostEqual(bars["slices"][1]["startSec"], 2.0, places=3)

    def test_slice_max_slices_cap(self):
        sr = 22050
        buf = _sine(220.0, 12.0, sr=sr)  # 24 beats at 120 BPM
        res = slice_audio_to_midi(buf, sr, mode="beats", bpm=120.0, max_slices=16)
        self.assertEqual(len(res["slices"]), 16)
        self.assertEqual(res["notes"][0]["note"], 36)   # C1
        self.assertEqual(res["notes"][-1]["note"], 51)  # D#2

    def test_slice_silence_and_stereo(self):
        sr = 22050
        empty = slice_audio_to_midi(np.zeros(sr), sr, mode="transients")
        self.assertEqual(empty["slices"], [])
        self.assertEqual(empty["notes"], [])

        mono = _sine(440.0, 1.0, sr=sr)
        stereo = np.stack([mono, mono], axis=1)
        res = slice_audio_to_midi(stereo, sr, mode="beats", bpm=120.0)
        self.assertEqual(len(res["slices"]), 2)

    def test_slice_validation(self):
        with self.assertRaises(ValueError):
            slice_audio_to_midi(np.ones(100), 44100, mode="invalid")
        with self.assertRaises(ValueError):
            slice_audio_to_midi(np.ones(100), 0, mode="beats")
        with self.assertRaises(ValueError):
            slice_audio_to_midi(np.ones(100), 44100, mode="beats", bpm=-10)
        with self.assertRaises(ValueError):
            slice_audio_to_midi(np.ones(100), 44100, mode="beats", max_slices=0)


class TestConvertAudioToMidi(unittest.TestCase):
    def test_convert_melody_a4_and_c4(self):
        sr = 22050
        a4 = _sine(440.0, 0.5, sr=sr)
        c4 = _sine(261.6256, 0.5, sr=sr)
        ev_a4 = convert_audio_to_midi(a4, sr, mode="melody", bpm=120.0)
        self.assertTrue(ev_a4)
        self.assertEqual(ev_a4[0]["note"], 69)  # A4
        self.assertGreater(ev_a4[0]["lengthBeats"], 0.0)

        ev_c4 = convert_audio_to_midi(c4, sr, mode="melody", bpm=120.0)
        self.assertTrue(ev_c4)
        self.assertEqual(ev_c4[0]["note"], 60)  # C4

    def test_convert_harmony_c_major_triad(self):
        sr = 22050
        # C4 (261.63 Hz) + E4 (329.63 Hz) + G4 (392.00 Hz)
        chord = (
            _sine(261.6256, 0.8, sr=sr, amp=0.3)
            + _sine(329.6276, 0.8, sr=sr, amp=0.3)
            + _sine(391.9954, 0.8, sr=sr, amp=0.3)
        )
        events = convert_audio_to_midi(chord, sr, mode="harmony", bpm=120.0)
        notes = {e["note"] for e in events}
        self.assertTrue({60, 64, 67}.issubset(notes), f"Expected C major triad in {notes}")

    def test_convert_drums_kick_snare_hat(self):
        sr = 22050
        kick = _perc_hit(70.0, 0.25, sr=sr, decay=15.0)
        snare = _perc_hit(600.0, 0.25, sr=sr, decay=20.0)
        hat = _perc_hit(6000.0, 0.25, sr=sr, decay=35.0)

        ev_k = convert_audio_to_midi(kick, sr, mode="drums", bpm=120.0)
        ev_s = convert_audio_to_midi(snare, sr, mode="drums", bpm=120.0)
        ev_h = convert_audio_to_midi(hat, sr, mode="drums", bpm=120.0)

        self.assertEqual(ev_k[0]["note"], DRUM_KICK)
        self.assertEqual(ev_s[0]["note"], DRUM_SNARE)
        self.assertEqual(ev_h[0]["note"], DRUM_HAT)

    def test_drums_that_sound_together_are_all_written(self):
        """A kick or a snare under a hi-hat: one hit used to become one note, so the snares of a song were gone."""
        from tests.test_remix_bars_and_drums import SR, _hat, _kick, _play, _snare
        beat = 0.5                                                    # 120 BPM
        hits = [(i * beat / 2, _hat()) for i in range(16)]
        hits += [(b * beat, _kick(0.9 if b % 4 == 0 else 0.4)) for b in (0, 2, 4, 6)]
        hits += [(b * beat, _snare()) for b in (1, 3, 5, 7)]
        notes = convert_audio_to_midi(_play(hits, 4), SR, mode="drums", bpm=120.0, use_neural=False)
        at = {n: [round(e["startBeats"], 1) for e in notes if e["note"] == n] for n in (DRUM_KICK, DRUM_SNARE, DRUM_HAT)}
        self.assertEqual(at[DRUM_KICK], [0.0, 2.0, 4.0, 6.0])
        self.assertEqual(at[DRUM_SNARE], [1.0, 3.0, 5.0, 7.0])
        self.assertGreaterEqual(len(at[DRUM_HAT]), 14)
        self.assertEqual([e["startBeats"] for e in notes], sorted(e["startBeats"] for e in notes))
        soft = [e["velocity"] for e in notes if e["note"] == DRUM_KICK]
        self.assertGreater(min(soft[0], soft[2]), max(soft[1], soft[3]) + 15, "a soft kick is written softer")

    def test_convert_silence_and_validation(self):
        self.assertEqual(convert_audio_to_midi(np.zeros(4096), 22050, mode="melody"), [])
        with self.assertRaises(ValueError):
            convert_audio_to_midi(np.ones(100), 22050, mode="unknown")


class TestDawAudioToMidiEndpoint(unittest.TestCase):
    def test_api_endpoint_samples_and_wav_path(self):
        sr = 22050
        sig = _sine(440.0, 0.5, sr=sr)

        code, body = daw.handle_post(
            "/api/daw/audio-to-midi",
            {"action": "convert", "mode": "melody", "bpm": 120.0, "sr": sr, "samples": sig.tolist()},
        )
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["notes"][0]["note"], 69)

        with tempfile.TemporaryDirectory() as td:
            wav_path = Path(td) / "test.wav"
            pcm = np.clip(sig * 32767.0, -32768, 32767).astype("<i2")
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(pcm.tobytes())

            code2, body2 = daw.handle_post(
                "/api/daw/audio-to-midi",
                {"action": "slice", "mode": "beats", "bpm": 120.0, "path": str(wav_path), "session_dir": td},
            )
            self.assertEqual(code2, 200)
            self.assertTrue(body2["ok"])
            self.assertGreaterEqual(len(body2["slices"]), 1)

            # Unconfined absolute path without an open session or matching session_dir is rejected
            code_unconfined, body_unconfined = daw.handle_post(
                "/api/daw/audio-to-midi",
                {"action": "slice", "mode": "beats", "bpm": 120.0, "path": str(wav_path)},
            )
            self.assertIn(code_unconfined, (400, 404))
            self.assertNotIn(str(wav_path), body_unconfined.get("error", ""))

        code_err, _ = daw.handle_post("/api/daw/audio-to-midi", {"action": "slice", "mode": "beats"})
        self.assertEqual(code_err, 400)

        code_404, _ = daw.handle_post(
            "/api/daw/audio-to-midi",
            {"action": "slice", "mode": "beats", "path": "/nonexistent/audio.wav"},
        )
        self.assertEqual(code_404, 404)

    def test_audio_to_midi_path_strictly_confined_to_open_session(self):
        import os
        from unittest import mock

        sr = 22050
        sig = _sine(440.0, 0.25, sr=sr)
        pcm = np.clip(sig * 32767.0, -32768, 32767).astype("<i2")

        def _write_wav(path: Path) -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(pcm.tobytes())

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sess_dir = root / "open_session"
            other_dir = root / "outside_dir"
            sess_file = sess_dir / "open_session.ardour"
            in_wav = sess_dir / "audio" / "inside.wav"
            out_wav = other_dir / "secret.wav"
            _write_wav(in_wav)
            _write_wav(out_wav)
            sess_file.write_text("<Session/>", encoding="utf-8")

            escape_link = sess_dir / "audio" / "escape.wav"
            try:
                os.symlink(str(out_wav), str(escape_link))
                has_symlink = True
            except OSError:
                has_symlink = False

            with mock.patch.object(daw.ENGINE, "session", str(sess_file)):
                # Inside open session succeeds (both absolute and bare filename)
                c_ok, b_ok = daw.audio_to_midi_post({
                    "action": "convert", "mode": "melody", "bpm": 120.0, "path": str(in_wav),
                })
                self.assertEqual(c_ok, 200, b_ok)
                self.assertTrue(b_ok["ok"])

                # Absolute path outside open session is rejected even if client passes spoofed session_dir
                c_out, b_out = daw.audio_to_midi_post({
                    "action": "convert", "mode": "melody", "bpm": 120.0,
                    "path": str(out_wav), "session_dir": str(other_dir),
                })
                self.assertIn(c_out, (400, 404))
                self.assertNotIn(str(out_wav), b_out.get("error", ""))

                # Symlink inside open session escaping to outside file is rejected
                if has_symlink:
                    c_sym, b_sym = daw.audio_to_midi_post({
                        "action": "convert", "mode": "melody", "bpm": 120.0, "path": str(escape_link),
                    })
                    self.assertIn(c_sym, (400, 404))
                    self.assertNotIn(str(out_wav), b_sym.get("error", ""))

                # slice_pad_instrument_post also refuses paths outside open session
                c_pad, b_pad = daw.slice_pad_instrument_post({
                    "path": str(out_wav), "session_dir": str(other_dir), "flavor": "clean-chops",
                })
                self.assertIn(c_pad, (400, 404))
                self.assertNotIn(str(out_wav), b_pad.get("error", ""))

            # Size cap check: oversize files are refused cleanly
            with mock.patch.object(daw, "MAX_AUDIO_TO_MIDI_BYTES", 64):
                c_big, b_big = daw.audio_to_midi_post({
                    "action": "slice", "mode": "beats", "path": str(in_wav), "session_dir": str(sess_dir),
                })
                self.assertEqual(c_big, 400, b_big)
                self.assertIn("size", b_big.get("error", "").lower())

            # Symlinked managed dir under HYPNOMIX_APP_HOME is ignored (cannot escape to outside_dir)
            if has_symlink:
                fake_home = root / "app_home"
                fake_home.mkdir()
                os.symlink(str(other_dir), str(fake_home / "clip_files"))
                with mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": str(fake_home)}), \
                        mock.patch.object(daw.ENGINE, "session", str(sess_file)):
                    c_mdir, _ = daw.audio_to_midi_post({
                        "action": "convert", "mode": "melody", "bpm": 120.0, "path": str(out_wav),
                    })
                    self.assertIn(c_mdir, (400, 404))

            # 24-bit WAV exceeding frame cap is rejected via soundfile.info BEFORE dsp.load decodes it
            import soundfile as sf
            from hypnomix.core import dsp
            wav24 = sess_dir / "audio" / "hi24.wav"
            sf.write(str(wav24), sig.astype(np.float32), sr, subtype="PCM_24")
            with mock.patch.object(daw, "MAX_AUDIO_TO_MIDI_FRAMES", 100), \
                    mock.patch.object(dsp, "load", side_effect=AssertionError("dsp.load should not run")):
                with self.assertRaises(ValueError):
                    daw._load_wav_samples(wav24)

    def test_studio_ui_wiring(self):
        root = Path(__file__).resolve().parents[1]
        index_html = (root / "hypnomix/app/daw/index.html").read_text(encoding="utf-8")
        slice_js = (root / "hypnomix/app/daw/js/slice_midi.js").read_text(encoding="utf-8")
        self.assertIn('src="js/slice_midi.js"', index_html)
        self.assertIn("HX.sliceMidi", slice_js)
        self.assertIn("HX.commit", slice_js)
        self.assertIn("/api/daw/audio-to-midi", slice_js)


if __name__ == "__main__":
    unittest.main()
