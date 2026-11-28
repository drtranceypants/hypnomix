"""Smooth pitch corrections: the shift glides in and out, short gaps stay shifted, joins do not click or dip."""
import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.studio import tune

SR = 44100
DT = tune.HOP / tune.SR_A


def tone(freq, sr=SR, harmonics=(1.0, 0.5, 0.25), amp=0.25):
    """A phase-continuous tone following `freq` (Hz per sample)."""
    ph = 2 * np.pi * np.cumsum(freq) / sr
    return (amp * sum(h * np.sin((i + 1) * ph) for i, h in enumerate(harmonics))).astype(np.float32)


def level_db(x, sr=SR, s=0.004):
    from scipy.ndimage import gaussian_filter1d
    return 10 * np.log10(gaussian_filter1d(x.astype(np.float64) ** 2, s * sr) + 1e-12)


def cents(x, sr=SR, hop=256):
    import librosa
    return 1200 * np.log2(librosa.yin(x, fmin=200, fmax=900, sr=sr, frame_length=2048, hop_length=hop) / 440.0)


class Curve(unittest.TestCase):
    def test_glides_in_and_out_and_is_zero_on_notes_left_alone(self):
        raw = np.full(300, np.nan)
        still = np.zeros(300, bool)
        still[50:100] = True                              # a note left alone, touching the moved note
        raw[100:160] = -0.4
        c = tune.soften_curve(raw, still)
        self.assertTrue(np.all(c[:100] == 0), "nothing moves inside the note that stays as sung")
        self.assertAlmostEqual(c[130], -0.4, places=6)
        self.assertLess(np.abs(np.diff(c)).max(), 0.4 * 0.3, "an S-curve over ~80 ms, not a step")
        self.assertTrue(np.all(c[180:] == 0))
        self.assertTrue(np.all(np.diff(c[95:125]) <= 1e-12) and np.all(np.diff(c[150:180]) >= -1e-12), "one smooth glide each way")

    def test_short_gap_between_moved_notes_stays_shifted(self):
        raw = np.full(300, np.nan)
        raw[50:120] = -0.4
        raw[128:200] = -0.3                               # 80 ms later
        c = tune.soften_curve(raw)
        self.assertLess(c[115:133].max(), -0.29, "no drop back to the original pitch in the gap")

    def test_long_gap_returns_to_zero(self):
        raw = np.full(400, np.nan)
        raw[50:120] = -0.4
        raw[220:300] = -0.3
        c = tune.soften_curve(raw)
        self.assertTrue(np.all(c[140:200] == 0))
        self.assertEqual(len(tune.curve_spans(c, SR)), 2)

    def test_note_to_keep_inside_a_gap_is_not_bridged(self):
        raw = np.full(300, np.nan)
        still = np.zeros(300, bool)
        raw[50:120] = -0.4
        still[122:126] = True
        raw[128:200] = -0.3
        c = tune.soften_curve(raw, still)
        self.assertTrue(np.all(c[122:126] == 0))


    def test_no_step_between_neighbouring_notes_moved_by_different_amounts(self):
        raw = np.full(400, np.nan)
        still = np.zeros(400, bool)
        raw[40:100], raw[100:170], raw[176:240], raw[300:360] = -0.3, 0.2, -0.45, 0.5
        still[240:300] = True
        c = tune.soften_curve(raw, still)
        self.assertLess(np.abs(np.diff(c)).max(), 0.08, "the offset never changes by more than 8 cents in 10 ms")
        self.assertLess(np.abs(np.diff(c, 2)).max(), 0.03, "and never turns a corner")
        self.assertTrue(np.all(c[240:300] == 0))
        for a, b, v in ((55, 85, -0.3), (118, 150, 0.2), (195, 222, -0.45), (325, 345, 0.5)):
            self.assertTrue(np.allclose(c[a:b], v, atol=0.01), "each note's middle gets its own full move")

    def test_short_note_between_notes_left_alone_still_gets_its_whole_move(self):
        raw = np.full(200, np.nan)
        still = np.zeros(200, bool)
        still[40:80] = still[106:140] = True
        raw[80:106] = 0.24                                # 260 ms, boxed in on both sides
        c = tune.soften_curve(raw, still)
        self.assertGreaterEqual(int((np.abs(c - 0.24) < 0.02).sum()), 14, "over half the note at the full move")
        self.assertLess(np.abs(np.diff(c)).max(), 0.08)
        self.assertTrue(np.all(c[still] == 0))


class Measure(unittest.TestCase):
    """Where a note sits, and how sure that is."""

    def test_centre_is_the_settled_part_not_the_scoop_into_it(self):
        body = np.concatenate([np.linspace(58.6, 60.25, 30), np.full(40, 60.25)])   # 300 ms scoop, 400 ms held
        centre, sure = tune.note_centre(body)
        self.assertAlmostEqual(centre, 60.25, delta=0.03)
        self.assertGreater(sure, 0.9)

    def test_vibrato_does_not_move_the_centre(self):
        t = np.arange(90) * DT
        centre, sure = tune.note_centre(60.3 + 0.35 * np.sin(2 * np.pi * 5.5 * t + 1.0))
        self.assertAlmostEqual(centre, 60.3, delta=0.05)
        self.assertGreater(sure, 0.5)

    def test_short_or_sliding_note_is_not_trusted(self):
        self.assertLess(tune.note_centre(np.linspace(59.5, 60.4, 12))[1], 0.25, "120 ms, never settles")
        self.assertLess(tune.note_centre(np.linspace(59.0, 61.0, 60))[1], 0.25, "a slide is not a note")

    def test_octave_slips_are_folded_back(self):
        m = np.full(200, 60.2)
        m[80:85] = 72.2                                   # 50 ms an octave up: the tracker, not the singer
        m[120:160] = 72.2                                 # 400 ms an octave up: a real note
        m[10:14] = np.nan
        f = tune.fold_octave_slips(m.copy())
        self.assertTrue(np.allclose(f[80:85], 60.2))
        self.assertTrue(np.allclose(f[120:160], 72.2))
        self.assertTrue(np.isnan(f[10:14]).all())


class Splice(unittest.TestCase):
    """The join itself, with a stand-in for the shifter: the same tone, lower in the middle."""

    def _case(self, f0=220.0, down=0.975, n=SR * 2):
        t = np.arange(n) / SR
        src = tone(np.full(n, f0))
        sa, sb = int(0.7 * SR), int(1.3 * SR)
        ramp = np.clip(np.minimum((t - 0.7) / 0.08, (1.3 - t) / 0.08), 0, 1)
        y = tone(f0 * (1 + (down - 1) * (0.5 - 0.5 * np.cos(np.pi * ramp))))   # ends at an arbitrary phase
        return src[:, None].copy(), y[:, None], sa, sb

    def test_no_dip_no_click_and_bit_identical_outside(self):
        for f0 in (196.0, 220.0, 233.1, 329.6):
            src, y, sa, sb = self._case(f0)
            out = src.copy()
            a0, b1, bias, missed = tune.splice(out, y, 0, sa, sb, SR, move_c=44.0)
            self.assertEqual(missed, 0)
            self.assertLess(abs(bias), 8.0)
            self.assertTrue(np.array_equal(out[:a0], src[:a0]) and np.array_equal(out[b1:], src[b1:]))
            self.assertLess(b1 - sb, 0.06 * SR)
            self.assertLess(sa - a0, 0.12 * SR)
            d = level_db(out[:, 0]) - level_db(src[:, 0])
            self.assertLess(np.abs(d[2000:-2000]).max(), 0.5, f"level steps at the joins ({f0} Hz)")
            self.assertLess(np.abs(np.diff(out[:, 0])).max(), 1.1 * np.abs(np.diff(src[:, 0])).max(), "a click")

    def test_plain_crossfade_dips_on_the_same_signal(self):
        """What the old join did (10 ms linear crossfade at the note edge): this is the artifact."""
        worst = 0.0
        for f0 in (196.0, 220.0, 233.1, 329.6):
            src, y, sa, sb = self._case(f0)
            out = src.copy()
            tune.crossfade_in(out, y, sa - int(0.02 * SR), sb + int(0.02 * SR), SR)
            d = level_db(out[:, 0]) - level_db(src[:, 0])
            worst = min(worst, d[2000:-2000].min())
        self.assertLess(worst, -2.0)

    def test_small_nudge_lines_up_by_going_a_little_further_toward_the_target(self):
        """8 cents over this note leaves the two waves half a period apart at the far join: lining up means
        8 cents less (no correction left) or 8 more. With room left before the target, more is taken."""
        down = 2 ** (-8 / 1200)
        src, y, sa, sb = self._case(180.0, down)
        out = src.copy()
        _, _, bias, missed = tune.splice(out, y, 0, sa, sb, SR, move_c=-8.0)
        self.assertEqual((bias, missed), (0.0, 1), "no room: the timing is kept and the join is a plain crossfade")
        out = src.copy()
        _, _, bias, missed = tune.splice(out, y, 0, sa, sb, SR, move_c=-8.0, room_c=15.0)
        self.assertEqual(missed, 0)
        self.assertTrue(-15.0 <= bias < 0, f"{bias:.1f} cents: further down, never past the room")
        d = level_db(out[:, 0]) - level_db(src[:, 0])
        self.assertLess(np.abs(d[2000:-2000]).max(), 0.5)

    def test_quiet_join_needs_no_lining_up(self):
        src, y, sa, sb = self._case()
        fade = np.clip((1.312 - np.arange(len(src)) / SR) / 0.02, 0, 1)[:, None].astype(np.float32)
        src, y = src * fade, y * fade                      # the note ends: silence at the second join
        out = src.copy()
        _, _, bias, missed = tune.splice(out, y, 0, sa, sb, SR, move_c=44.0)
        self.assertEqual((bias, missed), (0.0, 0))


@unittest.skipUnless(shutil.which("rubberband"), "needs Rubber Band")
class EndToEnd(unittest.TestCase):
    def _run(self, x, *extra):
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d) / "in.wav", Path(d) / "out.wav"
            pad = np.zeros(int(0.3 * SR), np.float32)      # a take starts and ends in silence
            sf.write(str(src), np.concatenate([pad, x, pad]), SR, subtype="FLOAT")
            argv = ["tune", str(src), str(out), "--tuning", "0", "--key", "A major", "--no-chord-check", *extra]
            with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()):
                tune.main()
            y, _ = sf.read(str(out), dtype="float32")
            q = int(0.025 * SR)                            # the last 25 ms before an attack may hold a trace of it
            self.assertLess(max(np.abs(y[:len(pad) - q]).max(), np.abs(y[-len(pad) + q:]).max()), 1e-4, 'sound added to the silence')
            y = y[len(pad):-len(pad)]
            report = (Path(d) / "out.notes.txt").read_text()
        return y, report

    def _checks(self, x, y):
        loud = level_db(x) > level_db(x).max() - 15      # the notes themselves, attacks included
        d = (level_db(y) - level_db(x))[loud]
        self.assertLess(np.abs(d).max(), 2.0, "a level step or dip")   # the old joins dipped 3 to 9 dB
        self.assertLess(np.abs(np.diff(y)).max(), 1.25 * np.abs(np.diff(x)).max(), "a click")

    def test_sharp_held_note_between_in_tune_notes(self):
        """Legato, no gaps: the joins fall inside sounding notes."""
        n = int(0.9 * SR)
        for sharp, extra, lo, hi in ((32, ("--amount", "1", "--max", "50"), -8, 8), (23, (), 10, 20)):
            f = np.concatenate([np.full(n, 440.0), np.full(n, 493.88 * 2 ** (sharp / 1200)), np.full(n, 440.0)])
            k = np.hanning(int(0.03 * SR) | 1)             # a 30 ms slide from note to note
            f = np.convolve(np.pad(f, len(k) // 2, mode="edge"), k / k.sum(), "valid")
            i = np.arange(len(f))
            x = tone(f) * np.minimum(1, np.minimum(i, len(f) - i) / (0.05 * SR)).astype(np.float32)
            y, report = self._run(x, *extra)
            self._checks(x, y)
            self.assertNotIn("could not be lined up", report)
            changed = np.flatnonzero(y != x)
            self.assertGreater(changed[0], int(0.6 * SR), "the first note is the original, bit for bit")
            self.assertLess(changed[-1], int(2.05 * SR), "so is the last")
            c = cents(y)[int(1.2 * SR / 256):int(1.6 * SR / 256)] - 200
            self.assertTrue(lo < np.median(c) < hi, f"sharp note ends {np.median(c):.1f} cents off")

    def test_tracker_dropout_inside_a_sharp_note_has_no_pitch_spike(self):
        """The pitch tracker loses a held sharp note for 80 ms (a bow change, a breathy moment), so it sees two
        notes with a gap. The gap must stay shifted: dropping back to the sung pitch there is a 40 cent spike."""
        n = int(2.4 * SR)
        t = np.arange(n) / SR
        x = (tone(np.full(n, 440.0 * 2 ** (40 / 1200))) * np.minimum(1, np.minimum(t, t[-1] - t) / 0.05)).astype(np.float32)
        real = tune.track_pitch

        def dropout(y, sr):
            m = real(y, sr)
            m[int(1.46 / DT):int(1.54 / DT)] = np.nan      # 1.16-1.24 s into the note (the take has 0.3 s of silence first)
            return m

        with mock.patch.object(tune, "track_pitch", dropout):
            y, _ = self._run(x, "--amount", "1", "--max", "50")
        self._checks(x, y)
        k = slice(int(0.3 * SR / 256), int(2.1 * SR / 256))
        moved = (cents(y) - cents(x))[k]
        self.assertLess(moved.max(), -30, "the pitch never jumps back toward the sharp original")
        self.assertLess(np.abs(np.diff(moved)).max(), 6, "a continuous pitch curve")

    def test_vibrato_depth_is_kept(self):
        n = int(2.4 * SR)
        t = np.arange(n) / SR
        for centre, extra in ((35, ("--amount", "1", "--max", "50")), (23, ())):
            x = tone(440.0 * 2 ** ((centre + 30 * np.sin(2 * np.pi * 5.5 * t)) / 1200))
            x = (x * np.minimum(1, np.minimum(t, t[-1] - t) / 0.05)).astype(np.float32)
            y, _ = self._run(x, *extra)
            self._checks(x, y)
            k = slice(int(0.5 * SR / 256), int(1.9 * SR / 256))
            cx, cy = cents(x)[k], cents(y)[k]
            self.assertLess(abs(np.std(cy) / np.std(cx) - 1), 0.1, "vibrato depth changed")
            self.assertLess(np.abs((cy - cy.mean()) - (cx - cx.mean())).max(), 6, "vibrato shape changed")
            self.assertLess(cy.mean(), cx.mean() - 6)
            rate = [np.abs(np.fft.rfft((c - c.mean()) * np.hanning(len(c)), 8192))[1:].argmax() for c in (cx, cy)]
            self.assertLessEqual(abs(rate[0] - rate[1]), 1, "vibrato rate changed")   # one bin is 0.02 Hz
            ups = [int(np.sum((c[:-1] < c.mean()) & (c[1:] >= c.mean()))) for c in (cx, cy)]
            self.assertEqual(ups[0], ups[1], "a vibrato cycle was added or lost")

    def test_notes_within_tolerance_are_not_touched(self):
        n = int(0.8 * SR)
        f = np.concatenate([np.full(n, 440.0 * 2 ** (12 / 1200)), np.full(n, 493.88 * 2 ** (-15 / 1200))])
        i = np.arange(len(f))
        x = tone(f) * np.minimum(1, np.minimum(i, len(f) - i) / (0.05 * SR)).astype(np.float32)
        for extra in ((), ("--amount", "1", "--max", "50")):
            y, _ = self._run(x, *extra)
            self.assertTrue(np.array_equal(y, x), "12 and 15 cents off is in tune: the file comes back bit for bit")

    def test_passing_note_too_short_to_measure_is_left_alone(self):
        n, m = int(0.8 * SR), int(0.11 * SR)
        f = np.concatenate([np.full(n, 440.0), np.full(m, 493.88 * 2 ** (40 / 1200)), np.full(n, 440.0)])
        k = np.hanning(int(0.03 * SR) | 1)
        f = np.convolve(np.pad(f, len(k) // 2, mode="edge"), k / k.sum(), "valid")
        i = np.arange(len(f))
        x = tone(f) * np.minimum(1, np.minimum(i, len(f) - i) / (0.05 * SR)).astype(np.float32)
        y, report = self._run(x, "--amount", "1", "--max", "50")
        self.assertTrue(np.array_equal(y, x), "nothing is moved on a guess")


if __name__ == "__main__":
    unittest.main()
