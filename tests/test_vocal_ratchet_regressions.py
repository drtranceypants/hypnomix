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
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)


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


class TestHalfStepScaleBoundaryAndOverlapComp(unittest.TestCase):
    def test_octave_guide_resolves_half_step_scale_boundary_down_to_f3(self):
        # Bb minor: [Bb, C, Db, Eb, F, Gb, Ab] -> both F (5) and Gb (6) are in scale.
        # Lead sings F3 +55c (53.55), while guide vocal sings F4 (65.0). Must snap DOWN to F3 (53.0), never Gb3 (54.0).
        bb_minor = [10, 0, 1, 3, 5, 6, 8]
        tgt, conf, flag = DTA.choose_harmonic_target(53.55, bb_minor, chord_pcs=None, guide_midi=65.0)
        self.assertEqual(tgt, 53.0)
        self.assertGreaterEqual(conf, 0.80)
        self.assertIsNone(flag)

    def test_active_chord_resolves_half_step_scale_boundary_down_to_f3(self):
        # Over Db major chord {Db=1, F=5, Ab=8}, F3 +55c (53.55) in Bb minor must snap DOWN to F3 (53.0).
        bb_minor = [10, 0, 1, 3, 5, 6, 8]
        db_major = [1, 5, 8]
        tgt, conf, flag = DTA.choose_harmonic_target(53.55, bb_minor, chord_pcs=db_major)
        self.assertEqual(tgt, 53.0)
        self.assertGreaterEqual(conf, 0.80)
        self.assertIsNone(flag)

    def test_unresolved_half_step_scale_boundary_asks_instead_of_guessing(self):
        # Without guide or active chord resolution, F3 +55c (53.55) in Bb minor must ask/flag with shift=0.0.
        bb_minor = [10, 0, 1, 3, 5, 6, 8]
        tgt, conf, flag = DTA.choose_harmonic_target(53.55, bb_minor, chord_pcs=None, guide_midi=None)
        self.assertEqual(tgt, 53.55)
        self.assertEqual(conf, 0.0)
        self.assertIsNotNone(flag)
        self.assertIn("half_step_ambiguity", flag)

        # End-to-end via analyze_clip_notes: produces action='ask', decision=True, suggested_cents=0.0.
        with tempfile.TemporaryDirectory(prefix="hypnomix-halfstep-") as td:
            wav = Path(td) / "lead_ambig.wav"
            t = np.arange(int(0.6 * SR)) / SR
            f_hz = 440.0 * (2.0 ** ((53.55 - 69.0) / 12.0))
            sig = 0.25 * np.sin(2 * np.pi * f_hz * t)
            env = np.minimum(1.0, np.minimum(t / 0.03, (0.6 - t) / 0.05))
            sf.write(str(wav), np.concatenate([sig * env, np.zeros(int(0.15 * SR))]), SR, subtype="FLOAT")
            rep = DTA.analyze_clip_notes(wav, key="Bb minor")
            pitched = [n for n in rep["notes"] if not n["is_breath_or_sibilance"]]
            self.assertEqual(len(pitched), 1)
            self.assertEqual(pitched[0]["action"], "ask")
            self.assertIs(pitched[0]["decision"], True)
            self.assertEqual(pitched[0]["suggested_cents"], 0.0)

    def test_out_of_key_neighbor_snaps_to_in_key_eb3(self):
        # Eb3 -40c (50.60) in Bb minor: D3 (50) is OUT of key, Eb3 (51) is IN key -> snaps to Eb3 (51.0).
        bb_minor = [10, 0, 1, 3, 5, 6, 8]
        tgt, conf, flag = DTA.choose_harmonic_target(50.60, bb_minor, chord_pcs=None)
        self.assertEqual(tgt, 51.0)
        self.assertGreaterEqual(conf, 0.80)
        self.assertIsNone(flag)

    def test_overlap_safe_vocal_comp_preserves_tails_and_applies_cosine_fades(self):
        # Two overlapping vocal phrases with >20 ms overlap (60 ms): both tails preserved, 10-12 ms cosine fades, zero clicks.
        n1 = int(0.50 * SR)
        n2 = int(0.50 * SR)
        t1 = np.arange(n1) / SR
        t2 = np.arange(n2) / SR
        c1 = (0.30 * np.sin(2 * np.pi * 220.0 * t1)).astype(np.float32)
        c2 = (0.30 * np.sin(2 * np.pi * 330.0 * t2)).astype(np.float32)
        with tempfile.TemporaryDirectory(prefix="hypnomix-comp-") as td:
            out_wav = Path(td) / "vocal_comp.wav"
            res = DTA.render_overlap_safe_vocal_comp(
                [
                    {"audio": c1, "sr": SR, "start_s": 0.0},
                    {"audio": c2, "sr": SR, "start_s": 0.44},  # 60 ms overlap (> 20 ms)
                ],
                out_path=out_wav,
                target_sr=SR,
                fade_ms=11.0,
                min_overlap_ms=20.0,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["fade_ms"], 11.0)
            self.assertEqual(len(res["overlaps_preserved"]), 1)
            self.assertGreater(res["overlaps_preserved"][0]["overlap_ms"], 20.0)
            self.assertTrue(out_wav.exists())
            y, sr_out = sf.read(str(out_wav))
            self.assertEqual(sr_out, SR)
            # First sample faded in to 0.0 and last sample faded out to 0.0 (no boundary click)
            self.assertLess(float(np.abs(y[0]).max()), 1e-4)
            self.assertLess(float(np.abs(y[-1]).max()), 1e-4)
            # Overlap window [0.44s..0.50s] carries energy from both phrases (RMS > single-clip tail)
            ov_a, ov_b = int(0.45 * SR), int(0.49 * SR)
            self.assertGreater(float(np.sqrt(np.mean(y[ov_a:ov_b] ** 2))), 0.15)


class TestKeyOnlyBigMovesAsk(unittest.TestCase):
    """Chord check before tuning: a > 45c move is never made on its own with only the key known."""

    def _tone(self, td, midi):
        wav = Path(td) / "tone.wav"
        t = np.arange(int(0.6 * SR)) / SR
        f_hz = 440.0 * (2.0 ** ((midi - 69.0) / 12.0))
        env = np.minimum(1.0, np.minimum(t / 0.03, (0.6 - t) / 0.05))
        sf.write(str(wav), np.concatenate([0.25 * np.sin(2 * np.pi * f_hz * t) * env, np.zeros(int(0.15 * SR))]), SR, subtype="FLOAT")
        return wav

    def test_key_only_out_of_key_neighbour_over_45c_is_flagged_not_fixed(self):
        # Eb3 ~-48c as tracked (50.45 sung) in Bb minor: the selector would pick Eb3, but with no chord or guide a person decides.
        with tempfile.TemporaryDirectory(prefix="hypnomix-keyonly-") as td:
            rep = DTA.analyze_clip_notes(self._tone(td, 50.45), key="Bb minor")
            pitched = [n for n in rep["notes"] if not n["is_breath_or_sibilance"]]
            self.assertEqual(len(pitched), 1)
            self.assertNotEqual(pitched[0]["action"], "fix")
            self.assertIs(pitched[0]["decision"], True)

    def test_normal_level_comp_is_not_coloured_by_the_ceiling(self):
        # A single -3 dBFS phrase: the safety ceiling only acts past -1 dBFS, so the peak is untouched.
        n = int(0.5 * SR)
        clip = (0.7 * np.sin(2 * np.pi * 220.0 * np.arange(n) / SR)).astype(np.float32)
        res = DTA.render_overlap_safe_vocal_comp([{"audio": clip, "sr": SR, "start_s": 0.0}], target_sr=SR)
        self.assertAlmostEqual(float(np.abs(res["audio"]).max()), 0.7, places=3)


class TestTwentyFiveCentBudgetHolds(unittest.TestCase):
    """Fable 5.2 critic round 8: the 25 c budget can't be lifted by a request field, and analysis never suggests more."""

    def test_chord_backed_big_move_in_tight_mode_suggests_at_most_25c(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-budget-") as td:
            wav = TestKeyOnlyBigMovesAsk()._tone(td, 64.5)            # ~47 c flat of E4, over a C chord in C major
            rep = DTA.analyze_clip_notes(wav, key="C major", chords=[{"t0": 0.0, "t1": 1.0, "name": "C"}], mode="tight")
            n = [x for x in rep["notes"] if not x["is_breath_or_sibilance"]][0]
            self.assertEqual(n["action"], "fix")
            self.assertLessEqual(abs(n["suggested_cents"]), rep["humanity_budget"]["max_shift_cents"])

    def test_harmonic_confidence_in_the_request_does_not_raise_the_cap(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-budget-") as td:
            wav = TestKeyOnlyBigMovesAsk()._tone(td, 64.5)
            edit = {"t0": 0.1, "t1": 0.5, "shift_cents": 60.0, "harmonic_confidence": 0.99}
            with self.assertRaises(ValueError):
                DTA.apply_note_edits(wav, Path(td) / "out.wav", [edit])
            self.assertFalse((Path(td) / "out.wav").exists())


    def test_the_unclipped_move_is_kept_for_the_page_to_rescale(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-budget-") as td:
            wav = TestKeyOnlyBigMovesAsk()._tone(td, 64.5)
            rep = DTA.analyze_clip_notes(wav, key="C major", chords=[{"t0": 0.0, "t1": 1.0, "name": "C"}], mode="tight")
            n = [x for x in rep["notes"] if not x["is_breath_or_sibilance"]][0]
            self.assertIn("raw_cents", n)
            self.assertGreater(abs(n["raw_cents"]), abs(n["suggested_cents"]))   # clipped to 25 c, the raw move is bigger

    def test_the_page_scales_the_unclipped_move_and_clamps_last(self):
        import json, subprocess
        from tests import _jscheck
        src = (Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw" / "js" / "tune_align.js").read_text(encoding="utf-8")
        a, b = src.index("  function gentleCents"), src.index("  function formatReviewReason")
        script = ("const MODES = [{ id: 'gentle', frac: 0.25 }, { id: 'natural', frac: 0.35 }];\n"
                  "const clamp = (v, a, b) => Math.max(a, Math.min(b, v)); const r1 = (v) => Math.round(v * 10) / 10;\n"
                  "let cap = 25; const maxShift = () => cap; const st = { data: { mode: 'natural' } };\n" + src[a:b] +
                  "\nconst n = { suggested_cents: -25, raw_cents: -60, cents_off: 80 };\n"
                  "const out = { gentle: gentleCents(n, 0.25), legacy: gentleCents({ suggested_cents: -20, cents_off: 57 }, 0.25) };\n"
                  "cap = 100; out.bigger = gentleCents(n, 0.25);\nconsole.log(JSON.stringify(out));")
        cmd = _jscheck.need_runner(self)
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.js"
            f.write_text(script, encoding="utf-8")
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out["gentle"], -25.0)          # -60 x 0.25/0.35 = -42.9, clamped last (the old way gave -17.9)
        self.assertEqual(out["bigger"], -42.9)          # with "Allow bigger moves" the real move shows
        self.assertEqual(out["legacy"], -14.3)          # an old report without raw_cents still scales its suggestion

class TestDecisionBasisAndGuideNoise(unittest.TestCase):
    """Fable 5.2 critic round: a big move needs the chord or guide to have DECIDED it; a guide between notes decides nothing."""

    def test_out_of_key_neighbour_is_decided_by_the_key(self):
        # C major, C chord, note at 62.52: D wins only because Eb is out of key -> basis 'key', not 'chord'.
        tgt, conf, flag, basis = DTA.choose_harmonic_target(62.52, [0, 2, 4, 5, 7, 9, 11], chord_pcs=[0, 4, 7], return_basis=True)
        self.assertEqual(tgt, 62.0)
        self.assertEqual(basis, "key")
        self.assertEqual(len(DTA.choose_harmonic_target(62.52, [0, 2, 4, 5, 7, 9, 11], chord_pcs=[0, 4, 7])), 3)

    def test_key_decided_big_move_is_not_auto_fixed_even_with_a_chord_track(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-basis-") as td:
            wav = TestKeyOnlyBigMovesAsk()._tone(td, 62.45)
            rep = DTA.analyze_clip_notes(wav, key="C major", chords=[{"t0": 0.0, "t1": 1.0, "name": "C"}])
            n = [x for x in rep["notes"] if not x["is_breath_or_sibilance"]][0]
            self.assertGreater(abs(n["cents_off"]), DTA.FLAG_C)
            self.assertNotEqual(n["action"], "fix")
            self.assertIs(n["decision"], True)

    def test_guide_between_notes_decides_nothing(self):
        self.assertEqual(DTA._resolve_half_step_with_guide([60, 61], 60.45), (None, None))
        self.assertEqual(DTA._resolve_half_step_with_guide([60, 61], 60.55), (None, None))
        self.assertEqual(DTA._resolve_half_step_with_guide([60, 61], 60.9), (61, "fits_guide"))


class TestHypnoRemixDaemonTuning(unittest.TestCase):
    """The Max for Live daemon tunes with HypnoMix's own tuner, gently, and says when nothing was rendered."""

    def test_house_rule_defaults_and_clamps(self):
        from hypnomix.app.hypnoremix_m4l import hypnoremix_dsp as HD
        self.assertEqual(HD.gentle_tune_settings(), (0.35, 20.0, 25.0))
        self.assertEqual(HD.gentle_tune_settings(0.85, 10.0, 60.0), (0.35, 20.0, 25.0))
        self.assertEqual(HD.gentle_tune_settings(0.85, 10.0, 60.0, person_approved=True), (0.85, 10.0, 60.0))
        self.assertEqual(HD.gentle_tune_settings(float("nan"), 10.0, 60.0), (0.35, 20.0, 25.0))

    def test_tune_vocal_runs_on_the_shipped_tuner(self):
        # Before the fix every call with pitched notes raised TypeError (brain/tune.py keywords on hypnomix.studio.tune).
        from unittest import mock
        import os
        from hypnomix.app.hypnoremix_m4l import hypnoremix_dsp as HD
        with tempfile.TemporaryDirectory(prefix="hypnomix-remixd-") as td, \
                mock.patch.dict(os.environ, {"HYPNOMIX_NO_CACHE": "1"}):
            wav = TestKeyOnlyBigMovesAsk()._tone(td, 62.45)
            res = HD.tune_vocal_chord_safe(vocal_path=wav, out_dir=Path(td) / "out", render_audio=False,
                                           amount=0.85, key_str="C major")
            self.assertTrue(res["ok"])
            self.assertEqual(res["settings"]["amount"], 0.35)
            self.assertFalse(res["rendered"])
            self.assertEqual(res["fixed_count"], 0)
            self.assertTrue(Path(res["wav_path"]).exists())

    def test_daemon_comp_is_transparent_below_minus_1_dbfs(self):
        from hypnomix.app.hypnoremix_m4l import hypnoremix_dsp as HD
        n = int(0.5 * SR)
        clip = (0.8 * np.sin(2 * np.pi * 220.0 * np.arange(n) / SR)).astype(np.float32)
        res = HD.render_overlap_safe_vocal_comp([{"audio": clip, "sr": SR, "start_s": 0.0}], target_sr=SR)
        self.assertAlmostEqual(float(np.abs(res["audio"]).max()), 0.8, places=3)


if __name__ == "__main__":
    unittest.main()
