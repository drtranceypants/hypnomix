"""Regression tests for the vocal tuning & group alignment ratchet upgrades:
- Chord-context pleasant pitch gravity (harmony.choose_pleasant)
- Zero-stretch phrase macro alignment (stacktime.macro_phrase_align)
- Synchronized phrase release tapering (stacktime.sync_phrase_releases)
- Click-free keep_still crossfading (stacktime.keep_still)
- Single-pass offline Rubber Band R3 pitch+timing (daw_tune_align.apply_note_edits)
"""
from pathlib import Path
import tempfile
import unittest
import numpy as np
import soundfile as sf

from hypnomix.studio import harmony as HM
from hypnomix.studio import stacktime as ST
from hypnomix.app import daw_tune_align as DTA


SR = 44100


def _vocal_burst(dur_s, f0=220.0, amp=0.25, sr=SR):
    n = int(round(dur_s * sr))
    t = np.arange(n) / sr
    # Harmonic-rich voice-like tone with distinct syllable envelope peaks
    y = (np.sin(2 * np.pi * f0 * t)
         + 0.45 * np.sin(2 * np.pi * 2 * f0 * t)
         + 0.2 * np.sin(2 * np.pi * 3 * f0 * t))
    y = y / (np.abs(y).max() + 1e-9) * amp
    env = np.minimum(1.0, np.minimum(t, t[-1] - t) / 0.025)
    # 3 distinct syllables with deep dips so phrase envelope cross-correlation is sharp
    mod = np.maximum(0.08, np.sin(np.pi * t / (dur_s / 3.0)) ** 2)
    return (y * env * mod).astype(np.float32)


class TestChordContextPleasantPitch(unittest.TestCase):
    def test_prefers_chord_tone_over_closer_chromatic_or_avoid(self):
        # C major chord (C=0, E=4, G=7) in C major key; singer sits at 64.58 (58c above E4=64, 42c below F4=65)
        # F4 is the avoid 4th (half-step above major 3rd E4); E4 is a chord tone.
        chord = [0, 4, 7]
        key = [0, 2, 4, 5, 7, 9, 11]
        m, why, verdict, _ = HM.choose_pleasant(64.58, chord, 0.9, key, 0.9)
        self.assertEqual(m, 64)
        self.assertEqual(verdict, "fix")
        self.assertEqual(why, "chord tone")

    def test_tonic_over_sus4_not_treated_as_avoid(self):
        # Key of B major (tonic=11), chord D#sus4 (D#=3, G#=8, A#=10).
        # B (11) is a half-step above A# (10), but B is the key tonic -> should remain "in key", not tension/avoid.
        chord = [3, 8, 10]
        key = [11, 1, 3, 4, 6, 8, 10]
        m, why, verdict, _ = HM.choose_pleasant(71.15, chord, 0.85, key, 0.9)
        self.assertEqual(m, 71)
        self.assertEqual(verdict, "fix")
        self.assertEqual(why, "in key")


class TestMacroPhraseAndReleaseSync(unittest.TestCase):
    def test_macro_phrase_align_snaps_late_phrase_zero_clicks(self):
        # Lead sings a 1.2s phrase at 1.0s; double sings the same phrase 350ms late (at 1.35s) with silence around it.
        total = int(4.0 * SR)
        lead = np.zeros((total, 2), dtype=np.float32)
        dub = np.zeros((total, 2), dtype=np.float32)
        phrase = _vocal_burst(1.2, f0=220.0)
        p_st = np.stack([phrase, phrase], axis=1)
        lead[int(1.0 * SR):int(1.0 * SR) + len(phrase)] = p_st
        dub[int(1.35 * SR):int(1.35 * SR) + len(phrase)] = p_st

        audio = {"lead": lead, "dub": dub}
        out, moves = ST.macro_phrase_align(audio, SR, "lead")
        self.assertTrue(len(moves["dub"]) >= 1, "expected macro move on 350ms-late phrase")
        shift_s = moves["dub"][0][2]
        self.assertAlmostEqual(shift_s, 0.35, delta=0.04)
        # Verify aligned dub envelope overlaps lead closely (high correlation at lag 0)
        e_lead, _ = ST._phrase_env(lead, SR)
        e_before, _ = ST._phrase_env(dub, SR)
        e_after, _ = ST._phrase_env(out["dub"], SR)
        r_before = float(np.corrcoef(e_lead, e_before)[0, 1])
        r_after = float(np.corrcoef(e_lead, e_after)[0, 1])
        self.assertGreater(r_after, r_before + 0.30)
        self.assertGreater(r_after, 0.95)

    def test_macro_phrase_align_respects_protect(self):
        total = int(4.0 * SR)
        lead = np.zeros((total, 2), dtype=np.float32)
        dub = np.zeros((total, 2), dtype=np.float32)
        phrase = _vocal_burst(1.2, f0=220.0)
        p_st = np.stack([phrase, phrase], axis=1)
        lead[int(1.0 * SR):int(1.0 * SR) + len(phrase)] = p_st
        dub[int(1.35 * SR):int(1.35 * SR) + len(phrase)] = p_st

        out, moves = ST.macro_phrase_align({"lead": lead, "dub": dub}, SR, "lead", protect=[(1.0, 2.8)])
        self.assertEqual(moves["dub"], [])
        np.testing.assert_array_equal(out["dub"], dub)

    def test_sync_phrase_releases_tapers_hanging_tail_only(self):
        total = int(4.0 * SR)
        lead = np.zeros((total, 2), dtype=np.float32)
        dub = np.zeros((total, 2), dtype=np.float32)
        # Steady sustained vowel: lead sings 0.5..1.5s; dub holds the same vowel to 2.0s (500ms hanging tail, no new onset)
        def _steady(dur_s):
            n = int(round(dur_s * SR))
            t = np.arange(n) / SR
            y = 0.25 * np.sin(2 * np.pi * 220.0 * t)
            env = np.minimum(1.0, np.minimum(t, t[-1] - t) / 0.03)
            return (y * env).astype(np.float32)
        p_lead = _steady(1.0)
        p_dub = _steady(1.5)
        lead[int(0.5 * SR):int(0.5 * SR) + len(p_lead)] = np.stack([p_lead, p_lead], axis=1)
        dub[int(0.5 * SR):int(0.5 * SR) + len(p_dub)] = np.stack([p_dub, p_dub], axis=1)

        out = ST.sync_phrase_releases({"lead": lead, "dub": dub}, SR, "lead")
        tail_before = float(np.sqrt(np.mean(dub[int(1.70 * SR):int(1.95 * SR)] ** 2)))
        tail_after = float(np.sqrt(np.mean(out["dub"][int(1.70 * SR):int(1.95 * SR)] ** 2)))
        self.assertGreater(tail_before, 0.05)
        self.assertLess(tail_after, tail_before * 0.05)

    def test_keep_still_smooth_crossfade_zero_clicks(self):
        n = int(1.0 * SR)
        t = np.arange(n) / SR
        orig = (0.3 * np.sin(2 * np.pi * 220 * t))[:, None].astype(np.float32)
        # Shifted version (slightly out of phase)
        warped = (0.3 * np.sin(2 * np.pi * 220 * t + 1.2))[:, None].astype(np.float32)
        same = np.ones(n, dtype=bool)
        same[int(0.3 * SR):int(0.7 * SR)] = False
        out, moved = ST.keep_still(orig, warped, same)
        self.assertAlmostEqual(moved, 0.4, delta=0.02)
        self.assertEqual(ST.click_score(orig, out, SR), 0)


class TestSinglePassOfflineTuneAlign(unittest.TestCase):
    def test_combined_pitch_and_timing_edit_zero_clicks(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "in.wav"
            dst = Path(td) / "out.wav"
            total = int(2.0 * SR)
            y = np.zeros((total, 2), dtype=np.float32)
            note = _vocal_burst(0.8, f0=220.0)
            y[int(0.5 * SR):int(0.5 * SR) + len(note)] = np.stack([note, note], axis=1)
            sf.write(str(src), y, SR, subtype="FLOAT")
            rep = DTA.apply_note_edits(
                src, dst,
                [{"t0": 0.5, "t1": 1.3, "shift_cents": 22.0, "nudge_ms": -25.0, "guard_t": 0.0}],
                verify=True,
            )
            self.assertEqual(rep["clicks"], 0)
            self.assertTrue(dst.exists())


class TestGentlePlosiveDefaults(unittest.TestCase):
    def test_gentle_plosive_and_vocal_spike_caps(self):
        from hypnomix.session import smooth as SM
        from hypnomix.studio import prep as PR
        self.assertLessEqual(SM.PLOSIVE_MAX_DIP, 1.5)
        self.assertLessEqual(SM.VOCAL_SPIKE_MAX_DIP, 2.5)
        self.assertLessEqual(SM.SPIKE_MAX_DIP, 4.0)
        # Verify deplosive gently attenuates (<100% removal) instead of hollowing out the sub-150Hz fundamental
        t = np.arange(int(1.0 * SR)) / SR
        y = (0.15 * np.sin(2 * np.pi * 220 * t))[:, None].astype(np.float32)
        # Add a 40ms 80Hz plosive burst at 0.5s
        p0, p1 = int(0.50 * SR), int(0.54 * SR)
        y[p0:p1] += (0.55 * np.sin(2 * np.pi * 80 * t[p0:p1]))[:, None].astype(np.float32)
        log = []
        out = PR.deplosive(y.copy(), SR, log)
        # Some low-end thump is reduced, but at least 40% of the burst energy remains (gentle, not gutted)
        rms_in = float(np.sqrt(np.mean(y[p0:p1] ** 2)))
        rms_out = float(np.sqrt(np.mean(out[p0:p1] ** 2)))
        self.assertLess(rms_out, rms_in)
        self.assertGreater(rms_out, rms_in * 0.40)


if __name__ == "__main__":
    unittest.main()
