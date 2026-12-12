"""Natural pitch correction (2026-12-11): the harmony under a note decides its target (chord tone > key > nearest, ask on a
clash, leave it when unclear), short notes keep their pitch, the naturalness numbers, the fast pYIN pass, the partial verify,
and the key map that must not crash with no evidence."""
import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.studio import chords as CH
from hypnomix.studio import harmony as HM
from hypnomix.studio import tune

SR = 44100
DT = tune.HOP / tune.SR_A
C_MAJ = frozenset({0, 2, 4, 5, 7, 9, 11})


def tone(f, amp=0.25):
    ph = 2 * np.pi * np.cumsum(f) / SR
    return (amp * sum(h * np.sin((i + 1) * ph) for i, h in enumerate((1.0, 0.5, 0.25)))).astype(np.float32)


class Choose(unittest.TestCase):
    def test_chord_tone_wins(self):
        self.assertEqual(HM.choose(64.2, {0, 4, 7}, 0.9, C_MAJ, 0.9)[:3], (64, "chord tone", "fix"))

    def test_clash_with_a_clear_chord_is_asked_never_guessed(self):
        # sung a bit flat of F over a C major chord where E (a chord tone) is the other neighbour
        t, why, v, sug = HM.choose(64.7, {0, 4, 7}, 0.9, C_MAJ, 0.9)
        self.assertEqual((t, v, sug), (65, "ask", 64))

    def test_halfway_note_goes_to_the_chord_tone(self):
        self.assertEqual(HM.choose(64.52, {0, 4, 7}, 0.9, C_MAJ, 0.9)[:3], (64, "chord tone", "fix"))

    def test_key_decides_when_the_chord_has_neither(self):
        # D over a C chord: a passing note in the key
        self.assertEqual(HM.choose(62.25, {0, 4, 7}, 0.9, C_MAJ, 0.9)[:3], (62, "in key", "fix"))

    def test_out_of_key_nearest_with_in_key_neighbour_is_asked(self):
        t, _, v, sug = HM.choose(61.3, frozenset(), 0.0, C_MAJ, 0.9)       # C# sung, D in key, no chord
        self.assertEqual((v, sug), ("ask", 62))

    def test_unclear_harmony_leaves_the_note(self):
        self.assertEqual(HM.choose(64.3, {0, 4, 7}, 0.1, C_MAJ, 0.2)[2], "unclear")

    def test_low_chord_confidence_falls_back_to_a_clear_key(self):
        self.assertEqual(HM.choose(64.3, {1, 5, 8}, 0.1, C_MAJ, 0.9)[:3], (64, "in key", "fix"))


class Frames(unittest.TestCase):
    TL = [dict(t0=0.0, t1=1.0, chord="C", pcs=frozenset({0, 4, 7}), conf=0.9, key="C major", key_pcs=C_MAJ, key_conf=0.8,
               source="audio", bar=1),
          dict(t0=1.0, t1=2.0, chord="G", pcs=frozenset({7, 11, 2}), conf=0.3, key="C major", key_pcs=C_MAJ, key_conf=0.8,
               source="audio", bar=1)]

    def test_frames_at_and_round_trip(self):
        fr = HM.frames(self.TL)
        pcs, cc, kp, kc = HM.at(fr, 0.1, 0.9)
        self.assertEqual((pcs, round(cc, 2), kp, round(kc, 2)), (frozenset({0, 4, 7}), 0.9, C_MAJ, 0.8))
        self.assertEqual(HM.at(fr, 1.1, 1.9)[0], frozenset({2, 7, 11}))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "h.npz"
            HM.save(p, fr)
            back = HM.load(p)
            self.assertTrue(np.array_equal(back["key_mask"], fr["key_mask"]))
            self.assertTrue(np.array_equal(CH.load(p), fr["chroma"]), "the plain chord check reads the same file")
            CH.save(Path(d) / "plain.npz", fr["chroma"])
            self.assertIsNone(HM.load(Path(d) / "plain.npz"), "an old chord file is not a harmony file")

    def test_take_time_moves_every_array(self):
        fr = HM.frames(self.TL)
        n = int(1.0 / CH.HOP_S) + 1
        t = CH.take_time(fr, [(1.0, 2.0, 0.0, 1.0)], n)            # the take's first second plays at song 1-2 s
        self.assertEqual(HM.at(t, 0.1, 0.9)[0], frozenset({2, 7, 11}))
        self.assertAlmostEqual(HM.at(t, 0.1, 0.9)[1], 0.3, places=2)
        self.assertEqual(t["key_conf"].shape, (n,))


class LengthWeight(unittest.TestCase):
    def test_short_notes_kept_medium_partly_long_fully(self):
        self.assertEqual(tune.length_weight(0.12), 0.0)
        self.assertAlmostEqual(tune.length_weight(0.15), 0.5)
        self.assertAlmostEqual(tune.length_weight(0.275), 0.75)
        self.assertEqual(tune.length_weight(0.5), 1.0)
        self.assertEqual(tune.length_weight(0.05, 0, 0), 1.0, "0 and 0: the behaviour before")


def _args(**kw):
    d = dict(tolerance=20.0, max=25.0, amount=0.35, key="C major", _scales=None, _chords=None, _note_answers=[],
             targets="harmony", ornament=tune.ORNAMENT_S, full_length=tune.FULL_LENGTH_S, confirmed_max=tune.CONFIRMED_MAX_C)
    d.update(kw)
    return SimpleNamespace(**d)


def _note(centre, t0=0.0, dur=1.0):
    return dict(centre=centre, sure=1.0, t0=t0, t1=t0 + dur, k0=int(t0 / DT), k1=int((t0 + dur) / DT))


class ChooseTargets(unittest.TestCase):
    def harmony(self, pcs, conf=0.9):
        return HM.frames([dict(t0=0.0, t1=5.0, chord="x", pcs=frozenset(pcs), conf=conf, key="C major", key_pcs=C_MAJ,
                               key_conf=0.9, source="audio", bar=1)])

    def test_confirmed_note_further_than_max_is_pulled(self):
        a = _args(_harmony=self.harmony({0, 4, 7}))
        n = tune.choose_targets([_note(64.35)], 0.0, (0, "major"), None, a)[0]
        self.assertEqual(n["action"], "fix")
        self.assertAlmostEqual(n["shift"], -0.35 * 0.35, places=3)
        a.confirmed_max = 0.0                                         # the way back: flagged past --max as before
        self.assertEqual(tune.choose_targets([_note(64.35)], 0.0, (0, "major"), None, a)[0]["action"], "flag")

    def test_clash_is_asked_with_the_chord_tone_suggested(self):
        a = _args(_harmony=self.harmony({0, 4, 7}))
        n = tune.choose_targets([_note(64.78)], 0.0, (0, "major"), None, a)[0]   # F 22 c flat over C major
        self.assertEqual(n["action"], "ask")
        self.assertEqual(int(round(n["suggest"])), 64)

    def test_unclear_harmony_without_a_given_key_leaves_the_note(self):
        a = _args(key=None, _harmony=HM.frames([dict(t0=0.0, t1=5.0, chord="x", pcs=frozenset({0, 4, 7}), conf=0.1,
                                                     key="C major", key_pcs=C_MAJ, key_conf=0.1, source="audio", bar=1)]))
        n = tune.choose_targets([_note(64.23)], 0.0, (0, "major"), None, a)[0]
        self.assertEqual((n["action"], n["shift"]), ("unclear", 0.0))

    def test_short_note_keeps_its_pitch_and_the_old_rule_moves_it(self):
        a = _args(_harmony=self.harmony({0, 4, 7}))
        self.assertEqual(tune.choose_targets([_note(64.23, dur=0.13)], 0.0, (0, "major"), None, a)[0]["action"], "short")
        a.ornament = a.full_length = 0.0
        self.assertEqual(tune.choose_targets([_note(64.23, dur=0.13)], 0.0, (0, "major"), None, a)[0]["action"], "fix")

    def test_targets_nearest_ignores_the_harmony(self):
        a = _args(_harmony=self.harmony({0, 4, 7}), targets="nearest")
        n = tune.choose_targets([_note(64.78)], 0.0, (0, "major"), None, a)[0]
        self.assertEqual(n["action"], "fix")                         # the plain rule: nearest (F), no chord source given


class Naturalness(unittest.TestCase):
    def test_decompose_splits_vibrato_from_the_centre(self):
        from hypnomix.ears import naturalness as N
        t = np.arange(int(1.5 / DT)) * DT
        body = 64.2 + 0.3 * np.sin(2 * np.pi * 5.5 * t)
        d = N.decompose(body)
        self.assertAlmostEqual(d["centre"], 64.2, delta=0.03)
        rate, depth = N.vibrato_of(d["vibrato"])
        self.assertAlmostEqual(rate, 5.5, delta=0.3)
        self.assertGreater(depth, 40)
        self.assertTrue(np.allclose(d["centre"] + d["drift"] + d["vibrato"] + d["jitter"], body))

    def test_identical_audio_is_perfectly_natural(self):
        from hypnomix.ears import naturalness as N
        n = int(1.2 * SR)
        t = np.arange(n) / SR
        x = tone(440 * 2 ** ((25 + 30 * np.sin(2 * np.pi * 5.5 * t)) / 1200))
        m = tune.track_pitch(x, SR)
        notes = tune.segment_notes(m)
        for nt in notes:
            nt["action"], nt["target"] = "fix", 69.0
        r = N.compare(x, x.copy(), SR, notes, m, m.copy())
        self.assertEqual(r["untouched_share"], 1.0)
        self.assertAlmostEqual(r["vibrato_depth_retained"], 1.0)
        self.assertEqual(r["formant_shift_db"], 0.0)
        self.assertEqual((r["worst_level_dip_db"], r["worst_hf_burst_db"]), (0.0, 0.0))

    def test_envelope_shift_tells_a_formant_change(self):
        from hypnomix.ears import naturalness as N
        from scipy.signal import lfilter
        n = int(0.8 * SR)
        src = tone(np.full(n, 150.0)) + 1e-4 * np.random.default_rng(0).standard_normal(n).astype(np.float32)

        def vowel(fs):
            y = np.zeros(n)
            for fc in fs:
                r, th = np.exp(-np.pi * 100 / SR), 2 * np.pi * fc / SR
                y += lfilter([1 - r], [1, -2 * r * np.cos(th), r * r], src)
            return y
        a, b = vowel((700, 1200)), vowel((500, 1800))
        self.assertLess(N.envelope_shift(a, a, SR), 0.01)
        self.assertGreater(N.envelope_shift(a, b, SR), 3.0)

    def test_dip_counts_only_loud_windows_against_the_take(self):
        from hypnomix.ears import naturalness as N
        x = tone(np.full(SR, 220.0))
        y = x.copy()
        y[SR // 2:SR // 2 + 882] *= 0.5                       # a 6 dB hole in the loud part
        self.assertLess(N.artifacts(x, y, SR)[0], -4.0)
        q = 0.05 * x                                          # the same hole in a quiet stretch
        self.assertEqual(N.artifacts(q, q * np.where(y == x, 1, 0.5), SR, loud_ref=1.0)[0], 0.0)

    def test_cli_compares_only_the_notes_that_moved(self):
        from hypnomix.ears import naturalness as N
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        a = np.concatenate([tone(np.full(SR // 2, 220.0)), np.zeros(SR // 4, np.float32), tone(np.full(SR // 2, 330.0))])
        b = a.copy()
        b[-SR // 2:] = tone(np.full(SR // 2, 330.0 * 2 ** (20 / 1200)))   # only the second note moved, 20 cents
        sf.write(d / "a.wav", a, SR)
        sf.write(d / "b.wav", b, SR)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            N.main([str(d / "a.wav"), str(d / "b.wav")])
        self.assertIn("1 moved notes (of 2)", out.getvalue())


class FastViterbi(unittest.TestCase):
    def test_same_path_as_librosa(self):
        import librosa
        rng = np.random.default_rng(2)
        t = np.arange(int(3 * tune.SR_A)) / tune.SR_A
        f = 220 * 2 ** (0.5 * np.sin(2 * np.pi * 0.7 * t))
        seg = (0.3 * np.sin(2 * np.pi * np.cumsum(f) / tune.SR_A) * (np.sin(2 * np.pi * 0.4 * t) > -0.3)
               + 0.02 * rng.standard_normal(len(t))).astype(np.float32)
        with mock.patch.dict("os.environ", {"HYPNOMIX_TUNE_FAST_VITERBI": "1"}):
            fast = tune._pyin_region(seg)
        with mock.patch.dict("os.environ", {"HYPNOMIX_TUNE_FAST_VITERBI": "0"}):
            slow = tune._pyin_region(seg)
        self.assertTrue(np.array_equal(np.isnan(fast), np.isnan(slow)))
        self.assertTrue(np.array_equal(np.nan_to_num(fast), np.nan_to_num(slow)), "the same pitch track to the last bit")
        self.assertIs(librosa.sequence.viterbi, tune._ORIG_VITERBI, "librosa is given its own decoder back")

    def _pyin_like(self, n=40, T=120, seed=3):
        import librosa
        rng = np.random.default_rng(seed)
        trans = librosa.sequence.transition_local(n, 7, window="triangle", wrap=False)
        trans = np.kron(librosa.sequence.transition_loop(2, 0.99), trans)
        prob = rng.random((2 * n, T)) ** 4
        prob /= prob.sum(0, keepdims=True)
        return prob[None], trans, np.full(2 * n, 1 / (2 * n))

    def test_every_option_librosa_passes_is_taken(self):
        """1.5.1 crashed on every pitch track: librosa 1.0's pYIN passes `transition_min_prob`. Whatever the installed
        librosa's own decoder accepts, the fast one must accept too, and give the same path."""
        import inspect
        import librosa
        orig = tune._ORIG_VITERBI or librosa.sequence.viterbi
        tune._ORIG_VITERBI = orig
        mine = set(inspect.signature(tune.banded_viterbi).parameters)
        theirs = inspect.signature(orig).parameters
        has_var_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in inspect.signature(tune.banded_viterbi).parameters.values())
        for name in theirs:
            self.assertTrue(name in mine or has_var_kw, f"librosa's viterbi takes {name!r}; the fast one must too")
        prob, trans, p0 = self._pyin_like()
        mins = [None]
        if "transition_min_prob" in theirs:
            mins += [0, 1e-4, 1e-2]
        for m in mins:
            kw = {} if m is None else {"transition_min_prob": m}
            a = tune.banded_viterbi(prob, trans, p_init=p0, **kw)
            b = orig(prob, trans, p_init=p0, **kw)
            self.assertTrue(np.array_equal(a, b), f"same path with transition_min_prob={m}")

    def test_an_option_it_does_not_know_goes_to_librosa(self):
        import librosa
        tune._ORIG_VITERBI = tune._ORIG_VITERBI or librosa.sequence.viterbi
        prob, trans, p0 = self._pyin_like(T=20)
        seen = {}
        with mock.patch.object(tune, "_ORIG_VITERBI", side_effect=lambda *a, **k: seen.update(k) or np.zeros(20, np.uint16)):
            tune.banded_viterbi(prob, trans, p_init=p0, some_future_option=7)
        self.assertEqual(seen.get("some_future_option"), 7)


class PartialVerify(unittest.TestCase):
    def test_only_changed_stretches_are_tracked_again(self):
        n = int(1.0 * SR)
        gap = np.zeros(int(1.5 * SR), np.float32)
        x = np.concatenate([tone(np.full(n, 440.0)), gap, tone(np.full(n, 330.0))])
        y = x.copy()
        y[-n:] = tone(np.full(n, 330.0 * 2 ** (20 / 1200)))
        m = tune._track_pitch(x, SR)
        calls = []
        real = tune._pyin_region
        with mock.patch.object(tune, "_pyin_region", side_effect=lambda s: calls.append(len(s)) or real(s)):
            notes = tune.segment_notes(m)
            for nt in notes:
                nt["target"] = round(nt["centre"])
            tune.verify(y, SR, notes, m, x)
        self.assertEqual(len(calls), 1, "only the changed phrase")
        whole = tune._track_pitch(y, SR)
        part = tune._track_pitch(y, SR, regions=[r for r in tune.active_regions(x, SR) if r[0] > 1.2], base=m)
        self.assertTrue(np.array_equal(np.nan_to_num(whole), np.nan_to_num(part)))


@unittest.skipUnless(shutil.which("rubberband"), "needs Rubber Band")
class EndToEndHarmony(unittest.TestCase):
    def test_tune_with_a_harmony_file_reports_naturalness(self):
        n = int(1.2 * SR)
        t = np.arange(n) / SR
        x = tone(440 * 2 ** ((30 + 25 * np.sin(2 * np.pi * 5.5 * t)) / 1200))      # A, 30 c sharp, with vibrato
        x = (x * np.minimum(1, np.minimum(t, t[-1] - t) / 0.05)).astype(np.float32)
        pad = np.zeros(int(0.3 * SR), np.float32)
        with tempfile.TemporaryDirectory() as d:
            src, out, h = Path(d) / "in.wav", Path(d) / "out.wav", Path(d) / "h.npz"
            sf.write(str(src), np.concatenate([pad, x, pad]), SR, subtype="FLOAT")
            HM.save(h, HM.frames([dict(t0=0.0, t1=3.0, chord="A", pcs=frozenset({9, 1, 4}), conf=0.9, key="A major",
                                       key_pcs=frozenset({9, 11, 1, 2, 4, 6, 8}), key_conf=0.9, source="audio", bar=1)]))
            argv = ["tune", str(src), str(out), "--tuning", "0", "--chords", str(h)]
            buf = io.StringIO()
            with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(buf):
                tune.main()
            report = (Path(d) / "out.notes.txt").read_text(encoding="utf-8")
        self.assertIn("chord tone", report)
        self.assertIn("naturalness:", report)
        self.assertIn("1 moved", buf.getvalue())


class KeyWithoutEvidence(unittest.TestCase):
    def test_section_map_says_so_instead_of_crashing(self):
        from hypnomix.ears import key as K
        with mock.patch.object(K, "midi_notes", return_value=([], 69.0)):
            with self.assertRaises(SystemExit) as cm:
                K.section_map("set.als", None)
        self.assertIn("no key evidence", str(cm.exception.code))

    def test_whole_song_key_is_not_made_up(self):
        from hypnomix.ears import key as K
        with mock.patch.object(K, "midi_evidence", return_value=(np.zeros(12), np.zeros(12), 0)), \
                mock.patch.object(sys, "argv", ["key", "--set", "set.als"]), contextlib.redirect_stdout(io.StringIO()) as out:
            with self.assertRaises(SystemExit) as cm:
                K.main()
        self.assertIn("no key evidence", str(cm.exception.code))
        self.assertNotIn("C major", out.getvalue())


if __name__ == "__main__":
    unittest.main()
