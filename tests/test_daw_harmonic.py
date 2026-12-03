"""Tests for V4 SOTA Beat-Aligned Half-Bar Chord & Direct Bassline Extractor."""
from __future__ import annotations

import unittest

import numpy as np

from hypnomix.app import daw_harmonic as DH

SR = 22050


def _midi_to_hz(midi_note: int) -> float:
    return 440.0 * (2.0 ** ((midi_note - 69) / 12.0))


def _synth_chord_segment(
    midi_notes: list[int],
    dur_sec: float,
    sr: int = SR,
    amp: float = 0.25,
    with_click: bool = False,
) -> np.ndarray:
    n = int(round(dur_sec * sr))
    if n <= 0:
        return np.zeros(0, dtype=np.float32)
    t = np.arange(n, dtype=np.float64) / float(sr)
    sig = np.zeros(n, dtype=np.float64)
    for m in midi_notes:
        f = _midi_to_hz(m)
        # Warm electric-piano / guitar-like harmonic stack
        sig += 0.65 * np.sin(2.0 * np.pi * f * t)
        sig += 0.25 * np.sin(2.0 * np.pi * 2.0 * f * t)
        sig += 0.10 * np.sin(2.0 * np.pi * 3.0 * f * t)
    if midi_notes:
        sig /= float(len(midi_notes))
    # Smooth attack/release envelope
    fade = min(int(0.015 * sr), n // 4)
    if fade > 0:
        sig[:fade] *= np.linspace(0.0, 1.0, fade)
        sig[-fade:] *= np.linspace(1.0, 0.0, fade)
    if with_click and n > 200:
        # Short percussive pick/transient click at onset to exercise HPSS
        rng = np.random.default_rng(42)
        click_len = min(int(0.012 * sr), n)
        sig[:click_len] += 0.35 * rng.standard_normal(click_len) * np.exp(-np.linspace(0, 6, click_len))
    return (amp * sig).astype(np.float32)


def _synth_bass_segment(
    midi_note: int | None,
    dur_sec: float,
    sr: int = SR,
    amp: float = 0.45,
) -> np.ndarray:
    n = int(round(dur_sec * sr))
    if n <= 0 or midi_note is None:
        return np.zeros(max(0, n), dtype=np.float32)
    t = np.arange(n, dtype=np.float64) / float(sr)
    f = _midi_to_hz(midi_note)
    # Punchy sub + 2nd harmonic bass
    sig = 0.78 * np.sin(2.0 * np.pi * f * t) + 0.22 * np.sin(2.0 * np.pi * 2.0 * f * t)
    fade = min(int(0.012 * sr), n // 4)
    if fade > 0:
        sig[:fade] *= np.linspace(0.0, 1.0, fade)
        sig[-fade:] *= np.linspace(1.0, 0.0, fade)
    return (amp * sig).astype(np.float32)


def _synth_kick_pulse(dur_sec: float, sr: int = SR, amp: float = 0.5) -> np.ndarray:
    n = int(round(dur_sec * sr))
    t = np.arange(n, dtype=np.float64) / float(sr)
    # Pitch-dropping 110 -> 50 Hz kick over 90 ms
    k_len = min(int(0.09 * sr), n)
    kt = t[:k_len]
    freq = 50.0 + 60.0 * np.exp(-kt * 45.0)
    phase = 2.0 * np.pi * np.cumsum(freq) / float(sr)
    out = np.zeros(n, dtype=np.float64)
    out[:k_len] = amp * np.sin(phase) * np.exp(-kt * 25.0)
    return out.astype(np.float32)


class DawHarmonicTests(unittest.TestCase):
    def _tmp(self):
        td = tempfile.TemporaryDirectory(prefix="hypnomix-")
        self.addCleanup(td.cleanup)
        return Path(td.name)

    def _setattr(self, obj, name, value):
        p = mock.patch.object(obj, name, value)
        p.start()
        self.addCleanup(p.stop)

    def _setenv(self, name, value):
        p = mock.patch.dict(os.environ, {name: value})
        p.start()
        self.addCleanup(p.stop)

    def test_half_bar_chord_change_bbm_to_fsharp(self):
        """(a) Half-bar chord change Bbm -> F# within a single bar is detected accurately."""
        bpm = 120.0
        half_bar_sec = 2.0 * 60.0 / bpm  # 1.0 s per half-bar, 2.0 s per bar

        # 4 bars (8 half-bars):
        # Bar 0: Bbm (hb 0) -> F# (hb 1)
        # Bar 1: Ab  (hb 2) -> Ab (hb 3)
        # Bar 2: Bbm (hb 4) -> F# (hb 5)
        # Bar 3: Ab  (hb 6) -> Bbm (hb 7)
        bbm = [58, 61, 65]  # Bb3, Db4, F4
        fsh = [54, 58, 61]  # F#3, Bb3, C#4
        abm = [56, 60, 63]  # Ab3, C4, Eb4

        hb_chords_spec = [
            (bbm, 34),  # Bbm, Bb1
            (fsh, 30),  # F#,  F#1
            (abm, 32),  # Ab,  Ab1
            (abm, 32),  # Ab,  Ab1
            (bbm, 34),  # Bbm, Bb1
            (fsh, 30),  # F#,  F#1
            (abm, 32),  # Ab,  Ab1
            (bbm, 34),  # Bbm, Bb1
        ]

        y_harm = np.concatenate([
            _synth_chord_segment(notes, half_bar_sec, with_click=True)
            for notes, _ in hb_chords_spec
        ])
        y_bass = np.concatenate([
            _synth_bass_segment(bmidi, half_bar_sec)
            for _, bmidi in hb_chords_spec
        ])

        res = DH.analyze_harmony_subbar(y_harm, y_bass, sr=SR, bpm=bpm, bars=4, cap_bars=True)

        # Required schema keys
        for key in (
            "bpm", "downbeat_offset_sec", "beat_times", "bars", "root", "root_pc",
            "scale", "ivs", "half_bar_chords", "bar_chords", "chords", "bass_midi_notes", "method",
        ):
            assert key in res, f"Missing key: {key}"

        assert res["bars"] == 4
        assert len(res["half_bar_chords"]) == 8
        assert len(res["bar_chords"]) == 4

        hb_labels = [c["label"] for c in res["half_bar_chords"]]
        assert hb_labels[0] == "Bbm", f"Expected Bbm on hb0, got {hb_labels}"
        assert hb_labels[1] == "F#", f"Expected F# on hb1, got {hb_labels}"
        assert hb_labels[2] == "Ab", f"Expected Ab on hb2, got {hb_labels}"
        assert hb_labels[3] == "Ab", f"Expected Ab on hb3, got {hb_labels}"
        assert hb_labels[4] == "Bbm", f"Expected Bbm on hb4, got {hb_labels}"
        assert hb_labels[5] == "F#", f"Expected F# on hb5, got {hb_labels}"
        assert hb_labels[6] == "Ab", f"Expected Ab on hb6, got {hb_labels}"
        assert hb_labels[7] == "Bbm", f"Expected Bbm on hb7, got {hb_labels}"

        # Backward-compatible bar_chords must preserve primary chord + second_half when changed
        assert res["bar_chords"][0]["label"] == "Bbm"
        assert "second_half" in res["bar_chords"][0]
        assert res["bar_chords"][0]["second_half"]["label"] == "F#"

        # Bar 1 has no chord change (Ab -> Ab), so no second_half
        assert res["bar_chords"][1]["label"] == "Ab"
        assert res["bar_chords"][1].get("second_half") is None

    def test_leading_silence_offset_no_smearing(self):
        """(b) A 1.5-second leading silence offset is handled cleanly without smearing chords."""
        bpm = 120.0
        half_bar_sec = 2.0 * 60.0 / bpm  # 1.0 s
        lead_sec = 1.5
        lead_silence = np.zeros(int(round(lead_sec * SR)), dtype=np.float32)

        bbm = [58, 61, 65]
        fsh = [54, 58, 61]
        abm = [56, 60, 63]
        ebm = [51, 54, 58]  # Ebm

        hb_spec = [
            (bbm, 34),
            (fsh, 30),
            (abm, 32),
            (abm, 32),
            (ebm, 39),
            (ebm, 39),
            (fsh, 30),
            (bbm, 34),
        ]

        y_harm_body = np.concatenate([_synth_chord_segment(n, half_bar_sec) for n, _ in hb_spec])
        y_bass_body = np.concatenate([_synth_bass_segment(m, half_bar_sec) for _, m in hb_spec])

        y_harm = np.concatenate([lead_silence, y_harm_body])
        y_bass = np.concatenate([lead_silence, y_bass_body])

        res = DH.analyze_harmony_subbar(y_harm, y_bass, sr=SR, bpm=bpm, bars=4, cap_bars=True)

        # Downbeat offset must lock onto the 1.5s start (not 0.0s!)
        assert abs(res["downbeat_offset_sec"] - lead_sec) <= 0.08, (
            f"Expected downbeat_offset_sec ~ {lead_sec}s, got {res['downbeat_offset_sec']}"
        )

        hb_labels = [c["label"] for c in res["half_bar_chords"]]
        assert hb_labels[:4] == ["Bbm", "F#", "Ab", "Ab"], f"Chords smeared by leading silence: {hb_labels}"
        assert hb_labels[4] == "Ebm", f"Expected Ebm on hb4, got {hb_labels}"
        assert hb_labels[6] == "F#", f"Expected F# on hb6, got {hb_labels}"
        assert hb_labels[7] == "Bbm", f"Expected Bbm on hb7, got {hb_labels}"

    def test_pickup_beat_downbeat_phase_detection(self):
        """Downbeat phase estimation detects bar-1 downbeat after a soft 1-beat pickup."""
        bpm = 120.0
        beat_sec = 60.0 / bpm  # 0.5 s

        # 1 soft high pickup beat at t=0.0s, followed by 4 bars (16 beats) where beat 0 of every bar has a strong low kick
        beats = []
        # Soft pickup (high tone, no low energy)
        t_pick = np.arange(int(round(beat_sec * SR)), dtype=np.float64) / float(SR)
        pickup = (0.08 * np.sin(2.0 * np.pi * 880.0 * t_pick) * np.exp(-t_pick * 10.0)).astype(np.float32)
        beats.append(pickup)

        for b in range(16):
            if b % 4 == 0:
                beats.append(_synth_kick_pulse(beat_sec, amp=0.75))
            else:
                # Lighter mid-range click on off-beats
                t_b = np.arange(int(round(beat_sec * SR)), dtype=np.float64) / float(SR)
                beats.append((0.10 * np.sin(2.0 * np.pi * 600.0 * t_b) * np.exp(-t_b * 18.0)).astype(np.float32))

        y = np.concatenate(beats)
        grid = DH.extract_beat_grid(y, sr=SR, bpm_hint=bpm)

        # Bar 1 downbeat is at t = 0.5s (after the 1-beat pickup)
        assert abs(grid["downbeat_offset_sec"] - beat_sec) <= 0.12, (
            f"Expected downbeat after pickup (~{beat_sec}s), got {grid['downbeat_offset_sec']}"
        )

    def test_direct_bassline_extraction_exact_pitches_and_rests(self):
        """(c) Direct bassline extraction recovers exact bass MIDI pitches Bb1 -> F#1 -> Ab1 and rests."""
        bpm = 120.0
        half_bar_sec = 2.0 * 60.0 / bpm  # 1.0 s

        # 2 bars = 4 half-bars: Bb1 (34) -> F#1 (30) -> Ab1 (32) -> rest (None)
        expected_midi = [34, 30, 32, None]
        y_bass = np.concatenate([_synth_bass_segment(m, half_bar_sec) for m in expected_midi])
        beat_times = [i * 0.5 for i in range(8)]

        res = DH.extract_bassline(y_bass, sr=SR, beat_times=beat_times, bpm=bpm, bars=2)

        assert res["half_bar_bass_midi"] == expected_midi, (
            f"Expected {expected_midi}, got {res['half_bar_bass_midi']}"
        )
        assert res["half_bar_bass_pc"] == [10, 6, 8, None]

        notes = res["bass_midi_notes"]
        assert [n["pitch"] for n in notes] == [34, 30, 32], f"Unexpected bass_midi_notes: {notes}"
        assert [n["start"] for n in notes] == [0.0, 2.0, 4.0]
        assert all(26 <= n["pitch"] <= 48 for n in notes)
        assert all(n["dur"] > 0 and 1 <= n["vel"] <= 127 for n in notes)
        # Strictly mono (non-overlapping)
        for a, b in zip(notes, notes[1:]):
            assert a["start"] + a["dur"] <= b["start"] + 1e-6

    def test_silence_rest_gating_and_y_bass_none_fallback(self):
        """Silent half-bars emit quality='rest' / 'N.C.', and y_bass=None extracts bass from y_harm."""
        bpm = 120.0
        half_bar_sec = 1.0

        # Bar 0: C major (hb0) + silence (hb1); Bar 1: G major (hb2) + G major (hb3)
        c_maj = [36, 60, 64, 67]  # C2 + C4 E4 G4
        g_maj = [43, 55, 59, 62]  # G2 + G3 B3 D4
        silence = np.zeros(int(round(half_bar_sec * SR)), dtype=np.float32)

        y_harm = np.concatenate([
            _synth_chord_segment(c_maj, half_bar_sec),
            silence,
            _synth_chord_segment(g_maj, half_bar_sec),
            _synth_chord_segment(g_maj, half_bar_sec),
        ])

        res = DH.analyze_harmony_subbar(y_harm, y_bass=None, sr=SR, bpm=bpm, bars=2, cap_bars=True)
        hb = res["half_bar_chords"]
        assert hb[0]["label"] == "C"
        assert hb[1]["quality"] == "rest"
        assert hb[1]["label"] == "N.C."
        assert hb[2]["label"] == "G"
        assert hb[3]["label"] == "G"
        # Bass notes recovered from low-passed y_harm and resting on silent hb1
        assert any(n["pitch"] == 36 for n in res["bass_midi_notes"])
        assert any(n["pitch"] == 43 for n in res["bass_midi_notes"])

    def test_empty_and_silent_audio_safe(self):
        """Empty and all-silent inputs return valid schema without raising."""
        empty = np.zeros(0, dtype=np.float32)
        grid = DH.extract_beat_grid(empty, sr=SR, bpm_hint=110.0)
        assert grid["bpm"] == 110.0
        assert grid["downbeat_offset_sec"] == 0.0

        silent = np.zeros(SR * 2, dtype=np.float32)
        bass = DH.extract_bassline(silent, sr=SR, beat_times=[], bpm=120.0, bars=1)
        assert bass["half_bar_bass_pc"] == [None, None]
        assert bass["half_bar_bass_midi"] == [None, None]
        assert bass["bass_midi_notes"] == []

        res = DH.analyze_harmony_subbar(silent, silent, sr=SR, bpm=120.0, bars=2, cap_bars=True)
        assert res["bars"] == 2
        assert all(c["quality"] == "rest" for c in res["half_bar_chords"])
        assert res["bass_midi_notes"] == []


if __name__ == "__main__":
    unittest.main()
