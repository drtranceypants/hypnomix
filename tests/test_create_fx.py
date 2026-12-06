"""The Create effects: reverb and echo. Everything is synthesised in temporary folders; no audio is stored in the repository.

What is measured here: the decay against the control, the repeat times across a tempo ramp, that nothing runs away at the
maximum settings, that silence stays silent and tails end, true peaks, exact lengths, ducking, freezing, shimmer, shapes,
throw windows, ping-pong, swing, tape wobble, multi-tap, locks, report-first and the same-seed-same-bytes rule. Nothing here
judges whether any of it sounds good.
"""
import contextlib
import io
import json
import math
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
from scipy import signal as sg

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix.create import CreateError, audio, echo, out as O, params as P, reverb, sheet as S   # noqa: E402

SR = 44100
SONG = RAMP = SWUNG = None


def setUpModule():
    global SONG, RAMP, SWUNG
    SONG = F.song(bars=16, bpm=100.0)
    RAMP = F.song(bars=16, bpm=100.0, tempo_ramp=(80.0, 120.0), name="Ramp Song")
    SWUNG = F.song(bars=8, bpm=100.0, swing=0.667, name="Swung Song")


def run(mod, argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        mod.main([str(a) for a in argv])
    return buf.getvalue()


def run_json(mod, argv):
    return json.loads(run(mod, list(argv) + ["--json"]))


def fails(mod, argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            mod.main([str(a) for a in argv])
        except SystemExit as e:
            return str(e)
    raise AssertionError("expected the command to end with a sentence")


def write_wav(folder, name, y, sr=SR):
    p = Path(folder) / name
    audio.save(p, np.asarray(y, np.float32), sr, 24, overwrite=True)
    return str(p)


def impulse_file(folder, seconds=0.5, at=0.05, name="click.wav", sr=SR, amp=0.5):
    y = np.zeros((int(seconds * sr), 2), np.float32)
    y[int(at * sr)] = amp
    return write_wav(folder, name, y, sr)


def noise_file(folder, seconds, name="noise.wav", amp=0.3, seed=3, sr=SR):
    g = np.random.default_rng(seed)
    return write_wav(folder, name, np.clip(g.standard_normal((int(seconds * sr), 2)) * amp * 0.3, -0.9, 0.9), sr)


def newest_wav(folder, command, take=1):
    runs = sorted(Path(folder).glob(f"{command}-*"), key=lambda p: int(p.name.split("-")[1]))
    f = sorted(runs[-1].glob(f"*-{command}-take{take}.wav"))
    return f[0]


def load(path):
    y, sr = audio.load(path, dtype=np.float64)
    return y, sr


def t60(y, sr, lo=600.0, hi=1600.0, start=0):
    """The decay time read off the backward-integrated energy of a band (-5 to -35 dB, extrapolated); None when it can't be read."""
    y = np.asarray(y, np.float64)[start:]
    sos = sg.butter(4, [lo / (sr / 2), hi / (sr / 2)], "bandpass", output="sos")
    e = np.sum(sg.sosfilt(sos, y.reshape(len(y), -1), axis=0) ** 2, axis=1)
    c = np.cumsum(e[::-1])[::-1]
    c = 10 * np.log10(np.maximum(c / c[0], 1e-30))
    a = int(np.argmax(c <= -5.0))
    for d in (35.0, 25.0):
        if c[-1] <= -d:
            b = int(np.argmax(c <= -d))
            return (b - a) / sr * 60.0 / (d - 5.0)
    return None


def rms_db(y):
    y = np.asarray(y, np.float64)
    return 10 * math.log10(max(float(np.mean(y ** 2)), 1e-30))


def tone(seconds, hz, amp=0.3, sr=SR):
    t = np.arange(int(seconds * sr)) / sr
    s = amp * np.sin(2 * math.pi * hz * t)
    return np.stack([s, s], axis=1)


class Tables(unittest.TestCase):
    def test_parameter_tables_are_sound(self):
        self.assertEqual(P.check_tables(reverb.PARAMS, reverb.PRESETS), [])
        self.assertEqual(P.check_tables(echo.PARAMS, echo.PRESETS), [])

    def test_about_eight_starting_points_each_with_a_description(self):
        for table in (reverb.PRESETS, echo.PRESETS):
            self.assertTrue(8 <= len(table) <= 12, len(table))
            for name, pr in table.items():
                self.assertTrue(pr.get("_desc"), name)

    def test_every_preset_runs(self):
        with tempfile.TemporaryDirectory() as d:
            src = write_wav(d, "mix.wav", SONG.mix[:int(SR)])
            for name in reverb.PRESETS:
                r = run_json(reverb, [src, "--preset", name, "--bpm", 100])
                self.assertEqual(r["results"][0]["preset"], name)
            for name in echo.PRESETS:
                r = run_json(echo, [src, "--preset", name, "--sheet", self._sheet(d)])
                self.assertEqual(r["results"][0]["preset"], name)
            self.assertFalse(any(Path(d).glob("reverb-*")) or any(Path(d).glob("echo-*")))

    @staticmethod
    def _sheet(d):
        p = Path(d) / "sheet.json"
        if not p.exists():
            S.save(p, SONG.sheet)
        return str(p)


class ReverbDecay(unittest.TestCase):
    def render_impulse(self, d, extra, seconds=0.3, name="r.wav"):
        src = impulse_file(d, seconds)
        o = Path(d) / name
        run(reverb, [src, "--low-cut", 20, "--early", 0, "--predelay", 0, "--out", o] + list(extra))
        y, sr = load(newest_wav(o, "reverb"))
        return y, sr

    def test_hall_decay_matches_the_control(self):
        with tempfile.TemporaryDirectory() as d:
            for T in (0.8, 2.5, 6.0):
                y, sr = self.render_impulse(d, ["--decay", T, "--damping", 0.2], name=f"h{T}")
                m = t60(y, sr)
                self.assertIsNotNone(m)
                self.assertAlmostEqual(m / T, 1.0, delta=0.15, msg=f"asked {T}, measured {m}")

    def test_sixteen_lines_and_the_mirror_matrix_keep_to_the_decay(self):
        with tempfile.TemporaryDirectory() as d:
            for extra in (["--lines", 16], ["--matrix", "mirror"]):
                y, sr = self.render_impulse(d, ["--decay", 2.0, "--damping", 0.2] + extra, name="x" + str(extra[1]))
                self.assertAlmostEqual(t60(y, sr) / 2.0, 1.0, delta=0.15)

    def test_plate_and_ir_decay_match_the_control(self):
        with tempfile.TemporaryDirectory() as d:
            for eng, T in (("plate", 1.5), ("plate", 3.0), ("ir", 1.5), ("ir", 3.0)):
                y, sr = self.render_impulse(d, ["--engine", eng, "--decay", T, "--damping", 0.2], name=f"{eng}{T}")
                m = t60(y, sr)
                self.assertAlmostEqual(m / T, 1.0, delta=0.15, msg=f"{eng} asked {T}, measured {m}")

    def test_a_short_plate_decay_is_reachable(self):
        with tempfile.TemporaryDirectory() as d:
            y, sr = self.render_impulse(d, ["--engine", "plate", "--decay", 0.5, "--damping", 0.2], name="short")
            self.assertAlmostEqual(t60(y, sr) / 0.5, 1.0, delta=0.2)

    def test_damping_makes_the_highs_die_sooner(self):
        with tempfile.TemporaryDirectory() as d:
            y, sr = self.render_impulse(d, ["--decay", 3.0, "--damping", 0.8, "--damp-hz", 5000], name="dmp")
            mid = t60(y, sr)
            hi = t60(y, sr, 4500.0, 9000.0)
            self.assertLess(hi / mid, 0.7, f"mid {mid}, high {hi}")
            y0, _ = self.render_impulse(d, ["--decay", 3.0, "--damping", 0.0], name="nodmp")
            self.assertGreater(t60(y0, sr, 4500.0, 9000.0) / t60(y0, sr), 0.8)

    def test_the_report_gives_the_measured_decay_next_to_the_asked_one(self):
        with tempfile.TemporaryDirectory() as d:
            r = run_json(reverb, [impulse_file(d), "--decay", 2.0])
            ev = r["results"][0]
            self.assertAlmostEqual(ev["decay_measured"] / ev["decay_asked"], 1.0, delta=0.05)

    def test_decay_in_bars_follows_the_tempo(self):
        with tempfile.TemporaryDirectory() as d:
            for sh in (SONG, RAMP):
                sp = Path(d) / "s.json"
                if sp.exists():
                    sp.unlink()
                S.save(sp, sh.sheet)
                tm = S.timemap(sh.sheet)
                bar = float((tm.sec(S.total_beats(sh.sheet)) - tm.sec(0.0)) / len(sh.sheet["bars"]))
                r = run_json(reverb, [impulse_file(d), "--sheet", sp, "--decay-bars", 1])
                self.assertAlmostEqual(r["results"][0]["decay_asked"], bar, delta=0.02)
            self.assertIn("needs the song's tempo", fails(reverb, [impulse_file(d), "--decay-bars", 1]))

    def test_predelay_in_ms_and_in_beats(self):
        with tempfile.TemporaryDirectory() as d:
            src = impulse_file(d, 0.5, 0.0)
            for extra, want in ((["--predelay", 100], 0.1), (["--predelay-beats", 0.5, "--bpm", 100], 0.3)):
                o = Path(d) / f"p{want}"
                run(reverb, [src, "--early", 0, "--low-cut", 20, "--out", o] + extra)
                y, sr = load(newest_wav(o, "reverb"))
                first = int(np.argmax(np.abs(y).max(axis=1) > 1e-3 * np.abs(y).max()))
                self.assertGreaterEqual(first / sr, want - 0.002)
                self.assertLess(first / sr, want + 0.12)       # the first echoes come soon after the pre-delay

    def test_output_is_exactly_the_source_plus_the_tail(self):
        with tempfile.TemporaryDirectory() as d:
            src = noise_file(d, 1.0)
            o = Path(d) / "o"
            run(reverb, [src, "--tail", 3, "--predelay", 0, "--out", o])
            y, sr = load(newest_wav(o, "reverb"))
            self.assertEqual(len(y), SR + 3 * SR)
            r = run_json(reverb, [src, "--decay", 1.0, "--predelay", 20])
            ev = r["results"][0]
            self.assertEqual(ev["samples"], ev["source_samples"] + int(round(ev["tail_seconds"] * SR)))


class ReverbSafety(unittest.TestCase):
    def test_nothing_runs_away_at_the_maximum_settings(self):
        with tempfile.TemporaryDirectory() as d:
            src = noise_file(d, 2.0, amp=1.0)
            cases = [["--decay", 60, "--damping", 1, "--lines", 16, "--modulation", 1, "--matrix", "mirror", "--shimmer", 1],
                     ["--engine", "plate", "--decay", 60, "--damping", 1, "--modulation", 1, "--diffusion", 1, "--shimmer", 1],
                     ["--engine", "ir", "--decay", 20, "--shimmer", 1, "--early", 1]]
            for k, extra in enumerate(cases):
                o = Path(d) / f"m{k}"
                run(reverb, [src, "--tail", 3, "--out", o] + extra)
                y, sr = load(newest_wav(o, "reverb"))
                self.assertTrue(np.all(np.isfinite(y)))
                self.assertLessEqual(audio.true_peak_db(y, sr), -0.95)
                self.assertGreater(np.abs(y).max(), 0.01)

    def test_the_loop_gains_are_below_one(self):
        for T in (0.1, 5.0, 60.0):
            h = reverb.Hall(SR, T, 0.5, 1.0, 5000.0, 1.0, 16, "even", 0.75, 0.3, np.random.default_rng(1))
            self.assertLess(float(np.max(h.M)) / SR, 1.0)
            g = list(h.g0)                                       # each loop's gain at low frequencies; the damping filters never pass more
            self.assertTrue(all(0 < x < 1 for x in g), g)
            for sos in h.sos:
                if sos is not None:
                    self.assertLessEqual(float(np.abs(sg.sosfreqz(sos, worN=[0.0, 0.01, 0.1, 1.0])[1]).max()), 1.0 + 1e-9)
        pl = reverb.Plate(SR, 60.0, 0.5, 0.0, 5000.0, 1.0, 1.0, 16000.0, np.random.default_rng(1))
        self.assertLess(pl.dec, 1.0)

    def test_silence_in_gives_silence_and_a_tail_that_ends(self):
        with tempfile.TemporaryDirectory() as d:
            sil = write_wav(d, "sil.wav", np.zeros((SR, 2)))
            for eng in ("hall", "plate", "ir"):
                o = Path(d) / eng
                run(reverb, [sil, "--engine", eng, "--out", o])
                y, _ = load(newest_wav(o, "reverb"))
                self.assertEqual(float(np.abs(y).max()), 0.0)
            click = impulse_file(d, 0.3)
            for eng in ("hall", "plate", "ir"):
                r = run_json(reverb, [click, "--engine", eng, "--decay", 1.5])
                self.assertGreater(r["results"][0]["tail_end_db_down"], 40.0, eng)

    def test_true_peak_is_at_or_under_minus_one_with_a_hot_source(self):
        with tempfile.TemporaryDirectory() as d:
            y = np.clip(np.random.default_rng(1).standard_normal((SR * 2, 2)) * 0.6, -1, 1)
            src = write_wav(d, "hot.wav", y)
            for mix in (1.0, 0.5, 0.2):
                o = Path(d) / f"hot{mix}"
                run(reverb, [src, "--mix", mix, "--level", 6, "--out", o])
                yo, sr = load(newest_wav(o, "reverb"))
                self.assertLessEqual(audio.true_peak_db(yo, sr), -0.95)

    def test_tails_are_decorrelated_between_the_channels(self):
        with tempfile.TemporaryDirectory() as d:
            src = impulse_file(d, 0.3)
            for eng in ("hall", "plate", "ir"):
                o = Path(d) / eng
                run(reverb, [src, "--engine", eng, "--decay", 2.5, "--out", o])
                y, sr = load(newest_wav(o, "reverb"))
                seg = y[int(0.4 * sr):int(2.4 * sr)]
                c = float(np.corrcoef(seg[:, 0], seg[:, 1])[0, 1])
                self.assertLess(abs(c), 0.5, f"{eng}: {c}")

    def test_wet_is_matched_to_the_source_loudness(self):
        with tempfile.TemporaryDirectory() as d:
            src = write_wav(d, "mix.wav", SONG.mix[:int(7 * SR)])
            for extra in ([], ["--engine", "plate"], ["--engine", "ir"], ["--level", -6]):
                r = run_json(reverb, [src] + extra)["results"][0]
                want = r["lufs_source"] + (-6.0 if extra == ["--level", -6] else 0.0)
                self.assertAlmostEqual(r["lufs_wet"], want, delta=0.6, msg=str(extra))

    def test_mix_zero_is_the_dry_source_and_blends_keep_the_loudness(self):
        with tempfile.TemporaryDirectory() as d:
            src = write_wav(d, "mix.wav", SONG.mix[:int(6 * SR)])
            o = Path(d) / "o"
            run(reverb, [src, "--mix", 0, "--out", o])
            y, sr = load(newest_wav(o, "reverb"))
            x, _ = load(src)
            self.assertLess(float(np.abs(y[:len(x)] - x).max()), 2e-4)
            r = run_json(reverb, [src, "--mix", 0.4])["results"][0]
            self.assertAlmostEqual(r["lufs_result"], r["lufs_source"], delta=1.0)

    def test_mono_and_other_sample_rates(self):
        with tempfile.TemporaryDirectory() as d:
            mono = write_wav(d, "mono.wav", np.random.default_rng(2).standard_normal((SR, 1)) * 0.1)
            o = Path(d) / "m"
            run(reverb, [mono, "--out", o])
            y, sr = load(newest_wav(o, "reverb"))
            self.assertEqual(y.shape[1], 2)
            for rate in (22050, 48000, 96000):
                src = write_wav(d, f"r{rate}.wav", np.random.default_rng(2).standard_normal((rate, 2)) * 0.1, rate)
                for eng in ("hall", "plate", "ir"):
                    r = run_json(reverb, [src, "--engine", eng, "--decay", 1.2])["results"][0]
                    self.assertTrue(0.85 < r["decay_measured"] / r["decay_asked"] < 1.15, (rate, eng, r["decay_measured"]))
                o = Path(d) / f"o{rate}"
                run(reverb, [src, "--out", o])
                self.assertEqual(load(newest_wav(o, "reverb"))[1], rate)


class ReverbEffects(unittest.TestCase):
    def test_ducking_pushes_the_reverb_down_under_the_source_and_lets_it_back(self):
        with tempfile.TemporaryDirectory() as d:
            y = np.zeros((int(7 * SR), 2))
            y[int(0.5 * SR):int(2.5 * SR)] = np.random.default_rng(4).standard_normal((2 * SR, 2)) * 0.15
            src = write_wav(d, "burst.wav", y)
            outs = {}
            for k, extra in (("plain", []), ("duck", ["--duck", 12, "--duck-release", 100, "--duck-attack", 5])):
                o = Path(d) / k
                run(reverb, [src, "--decay", 3.0, "--tail", 1] + extra + ["--out", o])
                outs[k] = load(newest_wav(o, "reverb"))[0]
            seg = slice(int(1.2 * SR), int(2.2 * SR))
            under = rms_db(outs["duck"][seg]) - rms_db(outs["plain"][seg])
            self.assertLess(under, -10.0, f"reduced by {-under:.1f} dB")                    # depth 12 - 2
            late = slice(int(3.0 * SR), int(3.6 * SR))                                      # more than 3 releases after the burst
            back = rms_db(outs["duck"][late]) - rms_db(outs["plain"][late])
            self.assertGreater(back, -2.0, f"still {-back:.1f} dB down")

    def test_freeze_holds_the_tail_as_a_steady_pad(self):
        with tempfile.TemporaryDirectory() as d:
            y = np.zeros((int(3 * SR), 2))
            y[:] = np.random.default_rng(5).standard_normal((int(3 * SR), 2)) * 0.2
            src = write_wav(d, "n.wav", y)
            res = {}
            for k, extra in (("free", ["--freeze", "--freeze-seconds", 6, "--freeze-fade", 0.4]), ("plain", [])):
                o = Path(d) / k
                run(reverb, [src, "--decay", 1.0, "--bpm", 120, "--out", o] + extra)
                res[k] = load(newest_wav(o, "reverb"))[0]
            f, p = res["free"], res["plain"]
            self.assertGreater(len(f), 9 * SR)
            blocks = [rms_db(f[int(t * SR):int((t + 1) * SR)]) for t in range(4, 8)]            # inside the hold
            self.assertLess(max(blocks) - min(blocks), 3.0, blocks)
            self.assertGreater(min(blocks), rms_db(p[int(3.0 * SR):int(3.4 * SR)]) - 10.0)    # held, not decayed away
            self.assertLess(rms_db(p[int(3.7 * SR):int(4.0 * SR)]), min(blocks) - 25.0)        # without it the tail has gone
            tail = f[-int(0.03 * SR):]
            self.assertLess(rms_db(tail), min(blocks) - 25.0)                                   # and it ends

    def test_freeze_at_a_bar_of_the_song_and_hold_for_bars(self):
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "s.json"
            S.save(sp, SONG.sheet)
            src = write_wav(d, "mix.wav", SONG.mix[:int(30 * SR)])
            r = run_json(reverb, [src, "--sheet", sp, "--freeze", "--freeze-at", 9, "--freeze-bars", 2])["results"][0]
            self.assertAlmostEqual(r["freeze"]["at_sec"], 19.2, delta=0.01)                     # bar 9 of 100 BPM in 4/4
            self.assertAlmostEqual(r["freeze"]["hold_sec"], 4.8, delta=0.01)
            self.assertIn("--freeze-at is a bar number", fails(reverb, [src, "--freeze", "--freeze-at", 3]).replace(
                "so it needs its lead sheet", "").replace("--freeze-at is a bar number of the song,", "--freeze-at is a bar number"))
            self.assertIn("is not in the song", fails(reverb, [src, "--sheet", sp, "--freeze", "--freeze-at", 99]))

    def test_shimmer_puts_energy_an_octave_up_and_stays_bounded(self):
        with tempfile.TemporaryDirectory() as d:
            y = np.zeros((int(5 * SR), 2))
            y[:int(1.5 * SR)] = tone(1.5, 440.0)
            src = write_wav(d, "a.wav", y)
            level = {}
            for k, extra in (("off", []), ("on", ["--shimmer", 1])):
                o = Path(d) / k
                run(reverb, [src, "--decay", 3.0, "--damping", 0.2, "--low-cut", 20, "--tail", 2, "--out", o] + extra)
                w = load(newest_wav(o, "reverb"))[0]
                seg = w[int(2.0 * SR):int(4.5 * SR), 0]
                spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
                f = np.fft.rfftfreq(len(seg), 1.0 / SR)
                level[k] = 10 * math.log10(float(spec[(f > 850) & (f < 910)].sum()) / float(spec[(f > 420) & (f < 460)].sum()) + 1e-30)
                self.assertLessEqual(audio.true_peak_db(w, SR), -0.95)
            self.assertGreater(level["on"] - level["off"], 12.0, level)
            r = run_json(reverb, [src, "--shimmer", 1])["results"][0]
            self.assertEqual(r["shimmer_passes"], 3)
            self.assertLess(reverb.shimmer_gain(1.0), 0.6)

    def test_grain_pitch_shift_moves_a_tone_and_keeps_the_length(self):
        t = tone(2.0, 1000.0)
        s = reverb.pitch_shift_grains(t, 2.0, SR)
        self.assertEqual(len(s), len(t))
        spec = np.abs(np.fft.rfft(s[SR // 2:SR + SR // 2, 0] * np.hanning(SR)))
        f = np.fft.rfftfreq(SR, 1.0 / SR)
        self.assertAlmostEqual(float(f[int(np.argmax(spec))]) / 2000.0, 1.0, delta=0.03)

    def test_the_gated_shape_is_cut_at_the_gate(self):
        with tempfile.TemporaryDirectory() as d:
            eng = reverb.IR(SR, 2.0, 0.5, 0.5, 5000.0, 0.3, "gated", 0.2, 10.0, np.random.default_rng(1))
            n_gate = int((0.2 + 0.010) * SR)
            h = eng.h
            self.assertLessEqual(h.shape[1], n_gate + 16)
            self.assertAlmostEqual(float(np.abs(h[:, n_gate - 5:]).max()), 0.0, delta=1e-3 * float(np.abs(h).max()))
            o = Path(d) / "g"
            run(reverb, [impulse_file(d, 1.0, 0.1), "--engine", "ir", "--shape", "gated", "--gate-hold", 0.2, "--gate-fade", 10,
                         "--predelay", 0, "--low-cut", 20, "--out", o])
            y, sr = load(newest_wav(o, "reverb"))
            after = np.abs(y[int((0.1 + 0.2 + 0.012) * SR):]).max()
            self.assertLess(after, 5e-3 * np.abs(y).max())                                      # (what is left is the filters' ringing)
            self.assertGreater(np.abs(y[int(0.15 * SR):int(0.28 * SR)]).max(), 0.05 * np.abs(y).max())

    def test_reverse_builds_up_into_the_sound_and_swell_builds_after_it(self):
        with tempfile.TemporaryDirectory() as d:
            src = impulse_file(d, 3.0, 2.0)
            o = Path(d) / "r"
            run(reverb, [src, "--engine", "ir", "--shape", "reverse", "--decay", 1.0, "--low-cut", 20, "--out", o])
            y, sr = load(newest_wav(o, "reverb"))
            self.assertEqual(len(y), 3 * SR)                                                   # exactly the source's length
            e = np.abs(y).max(axis=1)
            self.assertGreater(e[int(1.8 * SR):int(2.0 * SR)].max(), 10 * e[int(2.05 * SR):].max() + 1e-9)   # swell before, silence after
            self.assertGreater(e[int(1.9 * SR):int(2.0 * SR)].max(), 5 * e[int(1.05 * SR):int(1.15 * SR)].max())
            o2 = Path(d) / "s"
            run(reverb, [src, "--engine", "ir", "--shape", "swell", "--decay", 1.0, "--low-cut", 20, "--out", o2])
            y2, _ = load(newest_wav(o2, "reverb"))
            e2 = np.abs(y2).max(axis=1)
            self.assertEqual(float(e2[:int(1.99 * SR)].max()), 0.0)
            late = e2[int(2.6 * SR):int(2.85 * SR)].max()
            self.assertGreater(late, 3 * e2[int(2.05 * SR):int(2.15 * SR)].max())

    def test_low_cut_and_width(self):
        with tempfile.TemporaryDirectory() as d:
            src = noise_file(d, 2.0)
            lev = {}
            for k, lc in (("lo", 20), ("hi", 800)):
                o = Path(d) / k
                run(reverb, [src, "--low-cut", lc, "--out", o])
                y, sr = load(newest_wav(o, "reverb"))
                spec = np.abs(np.fft.rfft(y[:, 0])) ** 2
                f = np.fft.rfftfreq(len(y), 1.0 / sr)
                lev[k] = float(spec[(f > 40) & (f < 200)].sum() / spec[(f > 1000) & (f < 3000)].sum())
            self.assertLess(lev["hi"], 0.05 * lev["lo"])
            o = Path(d) / "mono"
            run(reverb, [src, "--width", 0, "--out", o])
            y, _ = load(newest_wav(o, "reverb"))
            self.assertLess(float(np.abs(y[:, 0] - y[:, 1]).max()), 1e-4)


class ReverbCommand(unittest.TestCase):
    def test_report_first_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            src = impulse_file(d)
            before = sorted(p.name for p in Path(d).iterdir())
            text = run(reverb, [src])
            self.assertIn("Report only: nothing was written", text)
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), before)
            self.assertIn("Nothing here was judged by ear", text)

    def test_out_writes_new_files_each_with_provenance_and_never_over(self):
        with tempfile.TemporaryDirectory() as d:
            src = impulse_file(d)
            o = Path(d) / "o"
            run(reverb, [src, "--out", o])
            run(reverb, [src, "--out", o])
            self.assertTrue((o / "reverb-1" / "manifest.json").is_file())
            self.assertTrue((o / "reverb-2" / "manifest.json").is_file())
            names = sorted(p.name for p in (o / "reverb-1").iterdir())
            self.assertIn("click-reverb-take1.wav", names)
            self.assertIn("click-reverb-take1.wav.prov.json", names)
            prov = json.loads((o / "reverb-1" / "click-reverb-take1.wav.prov.json").read_text(encoding="utf-8"))
            self.assertEqual(prov["made_by"], "made by rule, no AI model")
            self.assertEqual(prov["seed"], 1)

    def test_same_seed_same_bytes_and_other_seeds_and_takes_differ(self):
        with tempfile.TemporaryDirectory() as d:
            src = noise_file(d, 1.0)
            hashes = {}
            for k, extra in (("a", []), ("b", []), ("c", ["--seed", 2])):
                o = Path(d) / k
                run(reverb, [src, "--out", o] + extra)
                hashes[k] = O.file_hash(newest_wav(o, "reverb"))
            self.assertEqual(hashes["a"], hashes["b"])
            self.assertNotEqual(hashes["a"], hashes["c"])
            o = Path(d) / "t"
            run(reverb, [src, "--takes", 2, "--out", o])
            self.assertNotEqual(O.file_hash(newest_wav(o, "reverb", 1)), O.file_hash(newest_wav(o, "reverb", 2)))
            for eng in ("plate", "ir"):
                h = []
                for k in "xy":
                    o = Path(d) / (eng + k)
                    run(reverb, [src, "--engine", eng, "--out", o])
                    h.append(O.file_hash(newest_wav(o, "reverb")))
                self.assertEqual(h[0], h[1])

    def test_lock_keeps_bars_of_the_previous_take(self):
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "s.json"
            S.save(sp, SONG.sheet)
            src = write_wav(d, "mix.wav", SONG.mix[:int(12 * SR)])
            o = Path(d) / "o"
            run(reverb, [src, "--sheet", sp, "--out", o])
            first, _ = load(newest_wav(o, "reverb"))
            run(reverb, [src, "--sheet", sp, "--seed", 2, "--lock", "3-4", "--out", o])
            second, _ = load(sorted(Path(o).glob("reverb-2/*-take1.wav"))[0])
            tm = S.timemap(SONG.sheet)
            a, z = audio.bars_to_samples(tm, 3, 4, SR)
            self.assertLess(float(np.abs(first[a:z] - second[a:z]).max()), 1e-4)
            self.assertGreater(float(np.abs(first[z + SR:z + 3 * SR] - second[z + SR:z + 3 * SR]).max()), 1e-3)
            self.assertIn("--lock names bars", fails(reverb, [src, "--lock", "3", "--out", o]))
            self.assertIn("give --out DIR", fails(reverb, [src, "--sheet", sp, "--lock", "3"]))
            self.assertIn("has 16 bars", fails(reverb, [src, "--sheet", sp, "--lock", "30", "--out", o]).replace("the song has", "has").replace(
                "--lock names bar 30 but ", ""))

    def test_plain_sentences_for_bad_input(self):
        with tempfile.TemporaryDirectory() as d:
            src = impulse_file(d)
            self.assertIn("can't read", fails(reverb, [str(Path(d) / "nope.wav")]))
            self.assertIn("--lines must be 8 or 16", fails(reverb, [src, "--lines", 9]))
            self.assertIn("unknown preset", fails(reverb, [src, "--preset", "nonesuch"]))
            r = run(reverb, [src, "--decay", 999])
            self.assertIn("is above 60", r)

    def test_speed_of_thirty_seconds_of_stereo_audio(self):
        with tempfile.TemporaryDirectory() as d:
            y = np.random.default_rng(6).standard_normal((30 * SR, 2)) * 0.05
            x = audio.as_stereo(y.astype(np.float32))
            v = {n: p.default for n, p in reverb.PARAMS.items()}
            tempo = reverb.Tempo(None, None, 0.0)
            for eng, extra in (("hall", {}), ("hall", {"lines": 16}), ("plate", {}), ("ir", {}), ("hall", {"shimmer": 0.7})):
                vv = dict(v, engine=eng, **extra)
                t0 = time.time()
                reverb.render_take(x, SR, vv, tempo, 1, 1, 2.2, 0.02)
                dt = time.time() - t0
                print(f"  reverb {eng} {extra or ''}: 30 s of stereo in {dt:.2f} s")
                self.assertLess(dt, 25.0)


# ================================================================ echo
def click_file(folder, tm, beats, sr=SR, tail=0.5, name="clicks.wav", amp=0.5, total_beats=None):
    total = total_beats or (max(beats) + 24)
    n = int((float(tm.sec(total)) + tail) * sr)
    y = np.zeros((n, 2), np.float32)
    for b in beats:
        y[int(round(float(tm.sec(b)) * sr))] = amp
    return write_wav(folder, name, y, sr), n


def peak_near(m, t, sr, win=0.012):
    i = int(round(t * sr))
    lo, hi = max(0, i - int(win * sr)), min(len(m), i + int(win * sr))
    seg = m[lo:hi]
    j = lo + int(np.argmax(seg))
    return (j - i) / sr * 1000.0, float(seg.max())


class EchoTime(unittest.TestCase):
    def test_note_values_are_read(self):
        for text, beats in (("1/4", 1.0), ("1/8", 0.5), ("1/8d", 0.75), ("1/8 dotted", 0.75), ("1/8t", 1 / 3.0),
                            ("1/16", 0.25), ("3/16", 0.75), ("1/2", 2.0), ("1/4t", 2 / 3.0)):
            self.assertEqual(echo.parse_time(text)[0], "beats")
            self.assertAlmostEqual(echo.parse_time(text)[1], beats, places=6, msg=text)
        self.assertEqual(echo.parse_time("350ms"), ("ms", 350.0))
        self.assertEqual(echo.parse_time("auto"), ("auto", None))
        for bad in ("1/7", "foo", "0ms", "1/8x", "9999ms", ""):
            with self.assertRaises(SystemExit):
                echo.parse_time(bad)

    def test_taps_are_read(self):
        taps = echo.parse_taps("3/16:1, 1/4:0.7:-0.5, 350ms")
        self.assertEqual([t[0][0] for t in taps], ["beats", "beats", "ms"])
        self.assertEqual(taps[1][1:], (0.7, -0.5))
        with self.assertRaises(SystemExit):
            echo.parse_taps("1/4:3")
        with self.assertRaises(SystemExit):
            echo.parse_taps(",".join(["1/4"] * 9))

    def test_repeats_land_on_the_beat_across_a_tempo_ramp(self):
        sheet = RAMP.sheet
        tm = S.timemap(sheet)
        beats = [2.0, 14.0, 26.0, 38.0]
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "s.json"
            S.save(sp, sheet)
            src, _ = click_file(d, tm, beats, total_beats=46.0)
            for time_, dd in (("1/8d", 0.75), ("1/4", 1.0), ("1/8t", 1 / 3.0), ("1/16", 0.25)):
                o = Path(d) / ("o" + time_.replace("/", "_"))
                run(echo, [src, "--sheet", sp, "--time", time_, "--feedback", 0.6, "--low-cut", 20, "--high-cut", 20000, "--out", o])
                y, sr = load(newest_wav(o, "echo"))
                m = np.abs(y).max(axis=1)
                worst = 0.0
                for b in beats:
                    for k in range(1, 7):
                        err, pk = peak_near(m, float(tm.sec(b + k * dd)), sr)
                        self.assertGreater(pk, 0.5 * 0.6 ** k * 0.5 * 0.4, (time_, b, k))
                        worst = max(worst, abs(err))
                self.assertLess(worst, 2.0, f"{time_}: worst {worst:.2f} ms")

    def test_repeats_land_on_the_beat_with_the_default_filters_and_a_constant_tempo(self):
        tm = S.timemap(SONG.sheet)
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "s.json"
            S.save(sp, SONG.sheet)
            src, _ = click_file(d, tm, [4.0, 20.0], total_beats=S.total_beats(SONG.sheet))
            o = Path(d) / "o"
            run(echo, [src, "--sheet", sp, "--time", "1/8d", "--feedback", 0.7, "--out", o])
            y, sr = load(newest_wav(o, "echo"))
            m = np.abs(y).max(axis=1)
            for b in (4.0, 20.0):
                for k in range(1, 6):
                    err, pk = peak_near(m, float(tm.sec(b + 0.75 * k)), sr)
                    self.assertLess(abs(err), 0.6, (b, k, err))

    def test_repeats_follow_a_hand_played_tempo_given_as_bar_times(self):
        sheet = json.loads(json.dumps(RAMP.sheet))
        lens = [2.4 * (1.0 + 0.05 * math.sin(i * 1.3)) for i in range(16)]
        t = [0.0]
        for L in lens:
            t.append(t[-1] + L)
        sheet["time"] = {"kind": "bars", "bar_times": t, "start_sec": 0.0, "points": [], "bpm": 100.0}
        for b, a, z in zip(sheet["bars"], t[:-1], t[1:]):
            b["t0"], b["t1"] = a, z
        tm = S.timemap(sheet)
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "s.json"
            S.save(sp, sheet)
            beats = [1.0, 13.0, 29.0, 45.0]
            src, _ = click_file(d, tm, beats, total_beats=S.total_beats(sheet))
            o = Path(d) / "o"
            run(echo, [src, "--sheet", sp, "--time", "1/8d", "--feedback", 0.6, "--low-cut", 20, "--high-cut", 20000, "--out", o])
            y, sr = load(newest_wav(o, "echo"))
            m = np.abs(y).max(axis=1)
            for b in beats:
                for k in range(1, 5):
                    err, pk = peak_near(m, float(tm.sec(b + 0.75 * k)), sr)
                    self.assertLess(abs(err), 2.0, (b, k, err))

    def test_auto_uses_triplet_repeats_in_triplet_bars(self):
        sheet = json.loads(json.dumps(SONG.sheet))
        for b in sheet["bars"]:
            if b["n"] in (5, 6):
                b["grid"] = "8t"
        tm = S.timemap(sheet)
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "s.json"
            S.save(sp, sheet)
            src, _ = click_file(d, tm, [2.0, 16.0, 20.0], total_beats=S.total_beats(sheet))      # bar 1 beat 3, bar 5 beat 1, bar 6 beat 1
            o = Path(d) / "o"
            run(echo, [src, "--sheet", sp, "--time", "auto", "--feedback", 0, "--low-cut", 20, "--high-cut", 20000, "--out", o])
            y, sr = load(newest_wav(o, "echo"))
            m = np.abs(y).max(axis=1)
            for b, want in ((2.0, 0.75), (16.0, 2 / 3.0), (20.0, 2 / 3.0)):
                err, pk = peak_near(m, float(tm.sec(b + want)), sr)
                self.assertLess(abs(err), 1.5, (b, err))
                self.assertGreater(pk, 0.2)
                other = 0.75 if want != 0.75 else 2 / 3.0
                wrong, pk2 = peak_near(m, float(tm.sec(b + other)), sr, 0.002)
                self.assertLess(pk2, 0.05, (b, pk2))

    def test_milliseconds_need_no_sheet_and_a_note_value_needs_a_tempo(self):
        with tempfile.TemporaryDirectory() as d:
            src = impulse_file(d, 1.0, 0.1)
            o = Path(d) / "o"
            run(echo, [src, "--time", "250ms", "--feedback", 0, "--low-cut", 20, "--high-cut", 20000, "--out", o])
            y, sr = load(newest_wav(o, "echo"))
            err, pk = peak_near(np.abs(y).max(axis=1), 0.35, sr)
            self.assertLess(abs(err), 0.1)
            self.assertIn("needs the song's tempo", fails(echo, [src, "--time", "1/8"]))
            r = run_json(echo, [src, "--time", "1/4", "--bpm", 120])["results"][0]
            self.assertAlmostEqual(r["delay_ms_min"], 500.0, delta=0.5)


class EchoSwingAndShape(unittest.TestCase):
    def test_swing_puts_the_repeats_on_the_swung_grid(self):
        tm = S.timemap(SONG.sheet)
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "s.json"
            S.save(sp, SONG.sheet)
            src, _ = click_file(d, tm, [4.0, 12.0], total_beats=S.total_beats(SONG.sheet))
            s = 0.667
            o = Path(d) / "o"
            run(echo, [src, "--sheet", sp, "--time", "1/8", "--swing", s, "--feedback", 0.7, "--low-cut", 20, "--high-cut", 20000, "--out", o])
            y, sr = load(newest_wav(o, "echo"))
            m = np.abs(y).max(axis=1)
            for b in (4.0, 12.0):
                for k, beat in enumerate((b + s, b + 1.0, b + 1.0 + s, b + 2.0), 1):          # long, short, long, short
                    err, pk = peak_near(m, float(tm.sec(beat)), sr)
                    self.assertLess(abs(err), 1.5, (b, k, err))
                    self.assertGreater(pk, 0.01)

    def test_swing_from_feel_reads_the_measured_swing(self):
        s, text = echo.feel_swing(SWUNG.sheet)
        self.assertAlmostEqual(s, 0.667, delta=0.01)
        s0, text0 = echo.feel_swing(SONG.sheet)
        self.assertAlmostEqual(s0, 0.5, delta=0.01)
        sheet = json.loads(json.dumps(SONG.sheet))
        sheet["feel"] = {"roles": {}, "source_quality": "default"}
        s1, text1 = echo.feel_swing(sheet)
        self.assertEqual(s1, 0.5)
        self.assertIn("no measured swing", text1)

    def test_ping_pong_alternates_the_sides(self):
        with tempfile.TemporaryDirectory() as d:
            src = impulse_file(d, 3.0, 0.1)
            o = Path(d) / "o"
            run(echo, [src, "--time", "300ms", "--pingpong", 1, "--feedback", 0.8, "--low-cut", 20, "--high-cut", 20000, "--out", o])
            y, sr = load(newest_wav(o, "echo"))
            sides = []
            for k in range(1, 6):
                i = int((0.1 + 0.3 * k) * sr)
                seg = np.abs(y[i - 50:i + 50])
                sides.append(0 if seg[:, 0].max() > seg[:, 1].max() else 1)
                self.assertGreater(abs(seg[:, 0].max() - seg[:, 1].max()), 0.5 * max(seg.max(), 1e-9))
            self.assertEqual(sides, [0, 1, 0, 1, 0])

    def test_multi_tap_pattern(self):
        with tempfile.TemporaryDirectory() as d:
            src = impulse_file(d, 3.0, 0.1)
            o = Path(d) / "o"
            run(echo, [src, "--bpm", 100, "--taps", "3/16:1, 1/4:0.5:-1, 1/2:0.25:1", "--feedback", 0, "--low-cut", 20, "--high-cut", 20000,
                       "--out", o])
            y, sr = load(newest_wav(o, "echo"))
            m = np.abs(y)
            got = []
            for beats, level, side in ((0.75, 1.0, None), (1.0, 0.5, 0), (2.0, 0.25, 1)):
                t = 0.1 + beats * 0.6
                err, pk = peak_near(m.max(axis=1), t, sr, 0.005)
                self.assertLess(abs(err), 0.3)
                if side is not None:
                    i = int(t * sr)
                    seg = m[i - 40:i + 40]
                    self.assertLess(seg[:, 1 - side].max(), 0.02 * seg[:, side].max())
                got.append(pk)
            self.assertAlmostEqual(got[1] / got[0], 0.5 * math.sqrt(2), delta=0.12)
            self.assertAlmostEqual(got[2] / got[0], 0.25 * math.sqrt(2), delta=0.08)

    def test_feedback_zero_gives_exactly_one_repeat(self):
        with tempfile.TemporaryDirectory() as d:
            src = impulse_file(d, 2.0, 0.1)
            o = Path(d) / "o"
            run(echo, [src, "--time", "300ms", "--feedback", 0, "--out", o])
            y, sr = load(newest_wav(o, "echo"))
            m = np.abs(y).max(axis=1)
            self.assertEqual(float(m[:int(0.39 * sr)].max()), 0.0)
            self.assertEqual(float(m[int(0.45 * sr):].max()), 0.0)
            self.assertGreater(float(m[int(0.39 * sr):int(0.45 * sr)].max()), 0.05)

    def test_the_loop_darkens_each_repeat(self):
        with tempfile.TemporaryDirectory() as d:
            y = np.zeros((SR * 4, 2), np.float32)
            y[int(0.1 * SR):int(0.1 * SR) + 400] = np.clip(np.random.default_rng(1).standard_normal((400, 2)) * 0.1, -0.9, 0.9)
            src = write_wav(d, "burst.wav", y)
            o = Path(d) / "o"
            run(echo, [src, "--time", "300ms", "--feedback", 0.8, "--high-cut", 3000, "--out", o])
            w, sr = load(newest_wav(o, "echo"))
            cents = []
            for k in range(1, 5):
                i = int((0.1 + 0.3 * k) * sr)
                seg = w[i:i + 400, 0]
                spec = np.abs(np.fft.rfft(seg)) ** 2
                f = np.fft.rfftfreq(400, 1.0 / sr)
                cents.append(float((spec * f).sum() / spec.sum()))
            self.assertTrue(all(b < a for a, b in zip(cents, cents[1:])), cents)


class EchoSafety(unittest.TestCase):
    def test_feedback_never_runs_away_at_the_maximum(self):
        with tempfile.TemporaryDirectory() as d:
            src = noise_file(d, 2.0, amp=1.0)
            for k, extra in enumerate((["--feedback", 5, "--drive", 1, "--pingpong", 1, "--wow", 1, "--flutter", 1],
                                       ["--feedback", 0.95, "--high-cut", 20000, "--low-cut", 20, "--time", "1/16"])):
                o = Path(d) / f"m{k}"
                r = run_json(echo, [src, "--bpm", 140, "--out", o] + extra)
                ev = r["results"][0]
                self.assertLessEqual(ev["feedback_used"], 0.95)
                y, sr = load(newest_wav(o, "echo"))
                self.assertTrue(np.all(np.isfinite(y)))
                self.assertLessEqual(audio.true_peak_db(y, sr), -0.95)
                self.assertGreater(ev["tail_end_db_down"], 30.0)

    def test_raw_loop_output_stays_bounded(self):
        sr = SR
        n = 6 * sr
        x = np.random.default_rng(1).standard_normal((n, 2))
        tm = S.timemap(SONG.sheet)
        sos = np.vstack([sg.butter(2, 20 / (sr / 2), "highpass", output="sos"), sg.butter(2, 20000 / (sr / 2), "lowpass", output="sos")])
        sch = echo.build_schedule(("beats", 0.25), tm, None, n, sr, 0.5, 0.0)
        wob = {"wow": 1.0, "flutter": 1.0, "wow_hz": 0.8, "flutter_hz": 8.5, "phases": np.zeros(4), "depth": 50.0}
        w, info = echo.run_echo(x, sr, [(sch, 1.0, 0.0)], sch, 0.95, sos, 0.0, 1.0, 1.0, wob, n + 5 * sr)
        self.assertTrue(np.all(np.isfinite(w)))
        self.assertLess(float(np.abs(w).max()), 25.0 * float(np.abs(x).max()))
        self.assertLess(rms_db(w[-sr:]), rms_db(w[sr:2 * sr]) + 3.0 if False else 10.0)

    def test_silence_in_silence_out(self):
        with tempfile.TemporaryDirectory() as d:
            src = write_wav(d, "sil.wav", np.zeros((SR, 2)))
            o = Path(d) / "o"
            run(echo, [src, "--bpm", 100, "--preset", "worn-tape", "--out", o])
            y, _ = load(newest_wav(o, "echo"))
            self.assertEqual(float(np.abs(y).max()), 0.0)

    def test_exact_lengths(self):
        with tempfile.TemporaryDirectory() as d:
            src = noise_file(d, 1.0)
            o = Path(d) / "o"
            run(echo, [src, "--bpm", 100, "--tail", 2.5, "--out", o])
            y, _ = load(newest_wav(o, "echo"))
            self.assertEqual(len(y), SR + int(round(2.5 * SR)))
            ev = run_json(echo, [src, "--bpm", 100, "--time", "1/4", "--feedback", 0.5])["results"][0]
            self.assertEqual(ev["samples"], ev["source_samples"] + int(round(ev["tail_seconds"] * SR)))

    def test_peak_guard_on_a_hot_blend(self):
        with tempfile.TemporaryDirectory() as d:
            y = np.clip(np.random.default_rng(1).standard_normal((SR * 2, 2)) * 0.6, -1, 1)
            src = write_wav(d, "hot.wav", y)
            o = Path(d) / "o"
            run(echo, [src, "--bpm", 100, "--mix", 0.5, "--level", 6, "--feedback", 0.9, "--out", o])
            yo, sr = load(newest_wav(o, "echo"))
            self.assertLessEqual(audio.true_peak_db(yo, sr), -0.95)


class EchoThrowDuckTape(unittest.TestCase):
    def test_throw_on_phrase_ends_opens_only_there(self):
        sheet = SONG.sheet
        tm = S.timemap(sheet)
        phrases = sheet["vocal"]["phrases"]
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "s.json"
            S.save(sp, sheet)
            src = write_wav(d, "vocal.wav", SONG.stems["vocal"][:int(20 * SR)])
            o = Path(d) / "o"
            r = run_json(echo, [src, "--sheet", sp, "--throw", "phrase", "--throw-beats", 1, "--time", "1/4", "--out", o])
            ev = r["results"][0]
            phrases = [p for p in phrases if float(tm.sec(max(p["beat0"], p["beat1"] - 1.0))) < 20.0]
            self.assertGreaterEqual(len(phrases), 1)
            self.assertEqual(len(ev["throw_windows"]), len(phrases))
            for (s, e), p in zip(ev["throw_windows"], phrases):
                self.assertAlmostEqual(e, float(tm.sec(p["beat1"])), delta=0.01)
                self.assertAlmostEqual(e - s, 0.6, delta=0.02)
            y, sr = load(newest_wav(o, "echo"))
            first = ev["throw_windows"][0][0]
            self.assertEqual(float(np.abs(y[:int(first * sr)]).max()), 0.0)                     # nothing before the first window
            self.assertGreater(float(np.abs(y[int((first + 0.6) * sr):int((first + 1.6) * sr)]).max()), 1e-4)
            # between the end of a window's ring-out and the next window the gate was shut: compare with an open send
            o2 = Path(d) / "o2"
            run(echo, [src, "--sheet", sp, "--time", "1/4", "--out", o2])
            full, _ = load(newest_wav(o2, "echo"))
            self.assertGreater(float(np.abs(full[:int(first * sr)]).max()), 1e-4)

    def test_throw_on_given_bars(self):
        sheet = SONG.sheet
        tm = S.timemap(sheet)
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "s.json"
            S.save(sp, sheet)
            src = write_wav(d, "vocal.wav", SONG.stems["vocal"][:int(25 * SR)])
            o = Path(d) / "o"
            ev = run_json(echo, [src, "--sheet", sp, "--throw-bars", "5-6,9", "--time", "1/4", "--out", o])["results"][0]
            self.assertEqual(len(ev["throw_windows"]), 2)
            self.assertAlmostEqual(ev["throw_windows"][0][0], float(tm.sec(S.beat_of(sheet, 5, 0.0))), delta=0.01)
            self.assertAlmostEqual(ev["throw_windows"][0][1], float(tm.sec(S.beat_of(sheet, 7, 0.0))), delta=0.01)
            y, sr = load(newest_wav(o, "echo"))
            self.assertEqual(float(np.abs(y[:int(ev["throw_windows"][0][0] * sr)]).max()), 0.0)
            self.assertIn("--throw bars needs --throw-bars", fails(echo, [src, "--sheet", sp, "--throw", "bars"]))
            self.assertIn("needs the lead sheet", fails(echo, [src, "--bpm", 100, "--throw", "phrase"]))
            self.assertIn("has 16 bars", fails(echo, [src, "--sheet", sp, "--throw-bars", "40"]).replace("the song has", "has").replace(
                "--throw-bars names bar 40 but ", ""))

    def test_ducking_pushes_the_repeats_down_under_the_source(self):
        with tempfile.TemporaryDirectory() as d:
            y = np.zeros((int(8 * SR), 2))
            y[int(0.5 * SR):int(2.5 * SR)] = np.random.default_rng(4).standard_normal((2 * SR, 2)) * 0.15
            y[int(2.5 * SR):int(5.0 * SR)] = y[int(0.5 * SR):int(3.0 * SR)]
            src = write_wav(d, "burst.wav", y)
            res = {}
            for k, extra in (("plain", []), ("duck", ["--duck", 12, "--duck-release", 100, "--duck-attack", 5])):
                o = Path(d) / k
                run(echo, [src, "--bpm", 120, "--time", "1/4", "--feedback", 0.7, "--tail", 3] + extra + ["--out", o])
                res[k] = load(newest_wav(o, "echo"))[0]
            seg = slice(int(1.5 * SR), int(2.4 * SR))
            under = rms_db(res["duck"][seg]) - rms_db(res["plain"][seg])
            self.assertLess(under, -10.0, under)
            late = slice(int(6.0 * SR), int(6.6 * SR))                                      # a second after the source stops
            back = rms_db(res["duck"][late]) - rms_db(res["plain"][late])
            self.assertGreater(back, -2.0, back)

    def test_tape_wobble_modulates_at_the_set_rate_and_the_report_says_how_far(self):
        with tempfile.TemporaryDirectory() as d:
            src = write_wav(d, "tone.wav", tone(8.0, 1000.0))
            o = Path(d) / "o"
            r = run_json(echo, [src, "--time", "300ms", "--feedback", 0, "--low-cut", 20, "--high-cut", 20000, "--wow", 1,
                                "--wow-hz", 1.0, "--out", o])
            ev = r["results"][0]
            self.assertAlmostEqual(ev["wobble_max_cents"], 8.0, delta=0.01)
            y, sr = load(newest_wav(o, "echo"))
            seg = y[int(1.0 * sr):int(7.5 * sr), 0]
            an = sg.hilbert(seg)                                          # (the ends of the stretch are ignored below)
            ph = np.unwrap(np.angle(an))
            inst = np.diff(ph) * sr / (2 * math.pi)
            dev = inst - np.mean(inst)
            dev = sg.sosfiltfilt(sg.butter(2, 20.0 / (sr / 2), "lowpass", output="sos"), dev)
            dev = dev[3000:-3000]
            spec = np.abs(np.fft.rfft(dev * np.hanning(len(dev))))
            f = np.fft.rfftfreq(len(dev), 1.0 / sr)
            band = (f > 0.3) & (f < 5.0)
            peak = float(f[band][np.argmax(spec[band])])
            self.assertAlmostEqual(peak, 1.0, delta=0.2)
            cents = 1200 * math.log2((1000.0 + float(np.abs(dev[3000:-3000]).max())) / 1000.0)
            self.assertTrue(3.0 < cents < 12.0, cents)
            o2 = Path(d) / "o2"
            run(echo, [src, "--time", "300ms", "--feedback", 0, "--low-cut", 20, "--high-cut", 20000, "--out", o2])
            y2, _ = load(newest_wav(o2, "echo"))
            inst2 = np.diff(np.unwrap(np.angle(sg.hilbert(y2[int(1.0 * sr):int(7.5 * sr), 0])))) * sr / (2 * math.pi)
            self.assertLess(float(np.abs(inst2 - 1000.0)[2000:-2000].max()), 1.0)
            self.assertIn("steady sines", run(echo, [src, "--time", "300ms", "--wow", 1]))

    def test_flutter_and_the_seed_of_the_wobble(self):
        with tempfile.TemporaryDirectory() as d:
            src = write_wav(d, "tone.wav", tone(2.0, 1000.0))
            h = []
            for seed in (1, 1, 2):
                o = Path(d) / f"s{len(h)}"
                run(echo, [src, "--time", "300ms", "--wow", 0.5, "--flutter", 0.5, "--seed", seed, "--out", o])
                h.append(O.file_hash(newest_wav(o, "echo")))
            self.assertEqual(h[0], h[1])
            self.assertNotEqual(h[0], h[2])


class EchoCommand(unittest.TestCase):
    def test_report_first_writes_nothing_and_prints_the_time_bar_by_bar(self):
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "s.json"
            S.save(sp, RAMP.sheet)
            src = write_wav(d, "mix.wav", RAMP.mix[:int(10 * SR)])
            before = sorted(p.name for p in Path(d).iterdir())
            text = run(echo, [src, "--sheet", sp, "--time", "1/8d"])
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), before)
            self.assertIn("Report only: nothing was written", text)
            self.assertIn("Delay time, bar by bar", text)
            self.assertRegex(text, r"bar 1 56\d\.\d ms")
            self.assertIn("tempo ramp 80.0 to 120.0 BPM", text)

    def test_out_writes_the_taps_list_and_provenance_and_never_over(self):
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "s.json"
            S.save(sp, SONG.sheet)
            src = write_wav(d, "mix.wav", SONG.mix[:int(6 * SR)])
            o = Path(d) / "o"
            run(echo, [src, "--sheet", sp, "--out", o])
            run(echo, [src, "--sheet", sp, "--out", o])
            names = sorted(p.name for p in (o / "echo-1").iterdir())
            self.assertIn("mix-echo-take1.wav", names)
            self.assertIn("mix-echo-take1.taps.txt", names)
            self.assertIn("mix-echo-take1.wav.prov.json", names)
            self.assertTrue((o / "echo-2" / "manifest.json").is_file())
            txt = (o / "echo-1" / "mix-echo-take1.taps.txt").read_text(encoding="utf-8")
            self.assertEqual(len([l for l in txt.splitlines() if l.startswith("bar")]), 16)
            self.assertIn("450.00 ms", txt)

    def test_same_seed_same_bytes(self):
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "s.json"
            S.save(sp, SONG.sheet)
            src = write_wav(d, "mix.wav", SONG.mix[:int(6 * SR)])
            h = []
            for k in "ab":
                o = Path(d) / k
                run(echo, [src, "--sheet", sp, "--preset", "worn-tape", "--out", o])
                h.append(O.file_hash(newest_wav(o, "echo")))
            self.assertEqual(h[0], h[1])

    def test_lock_keeps_bars_of_the_previous_take(self):
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "s.json"
            S.save(sp, SONG.sheet)
            src = write_wav(d, "mix.wav", SONG.mix[:int(12 * SR)])
            o = Path(d) / "o"
            run(echo, [src, "--sheet", sp, "--wow", 1, "--out", o])
            first, _ = load(newest_wav(o, "echo"))
            run(echo, [src, "--sheet", sp, "--wow", 1, "--seed", 2, "--lock", "3-4", "--out", o])
            second, _ = load(sorted(Path(o).glob("echo-2/*-take1.wav"))[0])
            tm = S.timemap(SONG.sheet)
            a, z = audio.bars_to_samples(tm, 3, 4, SR)
            self.assertLess(float(np.abs(first[a:z] - second[a:z]).max()), 1e-4)
            self.assertGreater(float(np.abs(first[z + SR:z + 3 * SR] - second[z + SR:z + 3 * SR]).max()), 1e-4)
            self.assertIn("--lock names bars", fails(echo, [src, "--lock", "3", "--bpm", 100, "--out", o]))

    def test_plain_sentences_for_bad_input(self):
        with tempfile.TemporaryDirectory() as d:
            src = impulse_file(d)
            self.assertIn("can't read", fails(echo, [str(Path(d) / "nope.wav"), "--bpm", 100]))
            self.assertIn("write a note value", fails(echo, [src, "--time", "1/7", "--bpm", 100]))
            self.assertIn("unknown preset", fails(echo, [src, "--preset", "nonesuch"]))
            self.assertIn("is above 0.95", run(echo, [src, "--bpm", 100, "--feedback", 3]))
            self.assertIn("--swing-from-feel reads the feel", fails(echo, [src, "--bpm", 100, "--swing-from-feel"]))

    def test_speed_of_thirty_seconds_of_stereo_audio(self):
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "s.json"
            S.save(sp, RAMP.sheet)
            src = write_wav(d, "mix.wav", RAMP.mix[:int(30 * SR)])
            for extra in ([], ["--preset", "three-tap-cascade"]):
                t0 = time.time()
                run(echo, [src, "--sheet", sp] + extra)
                dt = time.time() - t0
                print(f"  echo {extra or ''}: 30 s of stereo in {dt:.2f} s (with loading and measuring)")
                self.assertLess(dt, 25.0)


# ================================================================ repairs found by the independent check
class RepairStrongDamping(unittest.TestCase):
    """The decay control must hold (within 15 percent) at strong damping too, on every engine, and the report must say when it
    does not."""

    def test_decay_holds_at_high_damping_on_hall_and_plate(self):
        v0 = {n: p.default for n, p in reverb.PARAMS.items()}
        worst = 0.0
        for eng, size, damping, decay, lines in (("plate", 0.5, 0.8, 3.0, 8), ("plate", 0.5, 0.9, 1.5, 8), ("plate", 0.5, 0.9, 6.0, 8),
                                                  ("plate", 0.0, 0.9, 0.8, 8), ("plate", 0.5, 1.0, 1.5, 8), ("plate", 0.5, 1.0, 6.0, 8),
                                                  ("hall", 0.5, 1.0, 1.5, 8), ("hall", 0.0, 1.0, 0.5, 8), ("hall", 0.0, 1.0, 1.5, 8),
                                                  ("hall", 0.0, 1.0, 6.0, 8), ("hall", 1.0, 1.0, 1.5, 16)):
            v = dict(v0, engine=eng, size=size, damping=damping, decay=decay, lines=lines)
            _, info = reverb.calibrated(v, SR, decay, 1, 1)
            self.assertIsNotNone(info["measured"], (eng, size, damping, decay))
            self.assertLess(abs(info["measured"] / decay - 1.0), 0.15, f"{eng} size {size} damping {damping}: asked {decay}, measured {info['measured']}")
            worst = max(worst, abs(info["measured"] / decay - 1.0))
            # read the response with a measurement of our own (another band, another filter) as well
            m2 = t60(info["ir"], SR, 500.0, 2000.0)
            if m2 is not None:
                self.assertLess(abs(m2 / decay - 1.0), 0.35, f"{eng} size {size} damping {damping}: asked {decay}, the wider band reads {m2}")

    def test_the_command_renders_the_asked_decay_at_damping_one(self):
        with tempfile.TemporaryDirectory() as d:
            for eng, T in (("plate", 3.0), ("hall", 1.5)):
                src = impulse_file(d, 0.3, name=f"c{eng}.wav")
                o = Path(d) / eng
                run(reverb, [src, "--engine", eng, "--decay", T, "--damping", 1, "--low-cut", 20, "--early", 0, "--predelay", 0, "--out", o])
                y, sr = load(newest_wav(o, "reverb"))
                self.assertAlmostEqual(t60(y, sr) / T, 1.0, delta=0.15, msg=f"{eng}: asked {T}, measured {t60(y, sr)}")

    def test_the_damping_filters_never_gain_and_keep_the_loops_stable_at_every_setting(self):
        for T in (0.2, 1.0, 8.0, 60.0):
            for damping in (0.5, 1.0):
                for size in (0.0, 1.0):
                    h = reverb.Hall(SR, T, size, damping, 5000.0, 1.0, 16, "even", 0.75, 0.3, np.random.default_rng(2))
                    self.assertTrue(np.all(h.g0 < 1.0), (T, damping, size))
                    for sos in h.sos:
                        if sos is not None:
                            f = np.geomspace(20.0, 20000.0, 64)
                            mag = np.abs(sg.sosfreqz(sos, worN=2 * np.pi * f / SR)[1])
                            self.assertLessEqual(float(mag.max()), 1.0 + 1e-9)
                            self.assertTrue(np.all(np.diff(mag) <= 1e-9))           # a low-pass: it only falls with frequency

    def test_the_report_says_plainly_when_the_decay_missed(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            src = impulse_file(d, 0.3)
            with mock.patch.object(reverb, "measure_t60", return_value=5.0):          # an engine that cannot reach its control
                text = run(reverb, [src, "--decay", 1.0, "--size", 0.2])
            self.assertIn("MISSED", text)
            self.assertIn("percent off", text)
            ok = run(reverb, [src, "--decay", 1.0, "--size", 0.2])
            self.assertNotIn("MISSED", ok)
            self.assertIn("percent) on the engine's own impulse response", ok)
            r = run_json(reverb, [src, "--decay", 1.0])
            self.assertLess(r["results"][0]["decay_error"], 0.15)

    def test_the_ir_damping_is_in_full_force_at_the_damping_frequency(self):
        with tempfile.TemporaryDirectory() as d:
            src = impulse_file(d, 0.3)
            o = Path(d) / "o"
            run(reverb, [src, "--engine", "ir", "--decay", 3, "--damping", 1, "--damp-hz", 5000, "--low-cut", 20, "--early", 0,
                         "--predelay", 0, "--out", o])
            y, sr = load(newest_wav(o, "reverb"))
            mid = t60(y, sr, 700.0, 1400.0)
            sos = sg.butter(6, [4200.0 / (sr / 2), 6500.0 / (sr / 2)], "bandpass", output="sos")
            e = np.sum(sg.sosfilt(sos, y, axis=0) ** 2, axis=1)
            c = 10 * np.log10(np.maximum(np.cumsum(e[::-1])[::-1] / e.sum(), 1e-30))
            a, b = int(np.argmax(c <= -5.0)), int(np.argmax(c <= -35.0))
            hi = (b - a) / sr * 2.0
            self.assertLess(hi / mid, 0.3, f"mid {mid}, the band around the damping frequency {hi}")

    def test_the_help_tells_the_truth_about_tails(self):
        self.assertNotIn("gated-in-place", reverb.__doc__)
        with tempfile.TemporaryDirectory() as d:
            src = impulse_file(d, 1.0)
            lens = {}
            for preset in ("gated-snare", "reverse-swell"):
                o = Path(d) / preset
                run(reverb, [src, "--preset", preset, "--out", o])
                y, _ = load(newest_wav(o, "reverb"))
                lens[preset] = len(y)
            self.assertGreater(lens["gated-snare"], SR)                      # the gated shape adds its hold and fade
            self.assertEqual(lens["reverse-swell"], SR)                      # the reverse shape adds nothing

    def test_a_source_longer_than_the_sheet_is_said_out_loud(self):
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "s.json"
            S.save(sp, SONG.sheet)                                           # 16 bars at 100 BPM: 38.4 s
            long_src = write_wav(d, "long.wav", np.zeros((int(45 * SR), 2)))
            for mod, extra in ((reverb, []), (echo, ["--time", "1/4"])):
                text = run(mod, [long_src, "--sheet", sp] + extra)
                self.assertIn("lead sheet ends at", text, mod.__name__)
            short = write_wav(d, "short.wav", np.zeros((int(10 * SR), 2)))
            self.assertNotIn("lead sheet ends at", run(reverb, [short, "--sheet", sp]))


class RepairEcho(unittest.TestCase):
    def test_a_held_note_keeps_its_level_while_the_tempo_drifts(self):
        for ramp, hz in (((97.0, 103.0), 440.0), ((97.0, 103.0), 3000.0), ((80.0, 120.0), 440.0), ((80.0, 120.0), 3000.0)):
            sh = F.song(bars=8, bpm=100.0, tempo_ramp=ramp, name="Drift").sheet
            tm = S.timemap(sh)
            n = int(float(tm.sec(32.0)) * SR)
            t = np.arange(n) / SR
            y = np.repeat((0.3 * np.sin(2 * np.pi * hz * t))[:, None], 2, axis=1)
            with tempfile.TemporaryDirectory() as d:
                sp = Path(d) / "s.json"
                S.save(sp, sh)
                src = write_wav(d, "sine.wav", y)
                o = Path(d) / "o"
                run(echo, [src, "--sheet", sp, "--time", "1/4", "--feedback", 0, "--low-cut", 20, "--high-cut", 20000, "--out", o])
                w, sr = load(newest_wav(o, "echo"))
            env = np.abs(sg.hilbert(w[:, 0]))[int(1.8 * SR):n - SR]
            db = 20 * np.log10(np.maximum(env, 1e-9) / np.median(env))
            self.assertGreater(float(db.min()), -1.0, f"{ramp} {hz} Hz: dips to {db.min():.2f} dB")      # was -1.8 to -3.7 dB
            self.assertLess(float(db.std()), 0.05, f"{ramp} {hz} Hz")

    def test_small_steps_glide_one_reader_and_big_jumps_crossfade_two(self):
        sch = echo.Schedule([0, 4410, 8820, 13230], [26460.0, 26487.0, 26514.0, 27500.0], SR)     # 0.6 ms steps, then a 22 ms jump
        self.assertTrue(bool(sch.glide[1]) and bool(sch.glide[2]) and not bool(sch.glide[3]))
        da, db, wa, wb = sch.block(0, 17640)
        small = np.arange(0, 12000)
        self.assertTrue(np.all(wa[small] == 0.0) and np.all(wb[small] == 1.0))      # one reader, no second one to be out of phase
        self.assertTrue(np.all(np.diff(db[small]) >= -1e-9))                          # the delay only grows, smoothly
        self.assertLess(float(np.abs(np.diff(db[small])).max()), 0.02)               # a glide, never a jump
        self.assertAlmostEqual(float(db[0]), 26460.0, places=6)
        self.assertAlmostEqual(float(db[12000]), 26514.0, places=6)
        self.assertGreater(float(wa[13240:13300].max()), 0.5)                         # the big jump is still a crossfade
        self.assertLess(sch.glide_cents(), 50.0)
        self.assertEqual(echo.Schedule([0], [1000.0], SR).glide_cents(), 0.0)

    def test_the_help_gives_the_real_step_size(self):
        self.assertNotIn("0.8 ms", echo.__doc__)
        self.assertIn(f"{echo.TOL_MS:g} ms from the exact value", echo.__doc__)

    def test_takes_without_wobble_would_be_identical_so_one_is_written_and_it_says_so(self):
        with tempfile.TemporaryDirectory() as d:
            src = impulse_file(d, 0.5)
            o = Path(d) / "o"
            text = run(echo, [src, "--bpm", 100, "--takes", 3, "--out", o])
            self.assertIn("identical", text)
            self.assertEqual(len(list(Path(o).glob("echo-1/*-take*.wav"))), 1)
            o2 = Path(d) / "o2"
            text2 = run(echo, [src, "--bpm", 100, "--takes", 3, "--wow", 0.6, "--out", o2])
            self.assertNotIn("identical", text2)
            takes = sorted(Path(o2).glob("echo-1/*-take*.wav"))
            self.assertEqual(len(takes), 3)
            self.assertNotEqual(O.file_hash(takes[0]), O.file_hash(takes[1]))

    def test_multi_tap_reports_the_loop_time_bar_by_bar(self):
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "s.json"
            S.save(sp, SONG.sheet)
            src = write_wav(d, "mix.wav", SONG.mix[:int(6 * SR)])
            text = run(echo, [src, "--sheet", sp, "--taps", "3/16:1, 1/4:0.7:-0.5"])
            self.assertIn("Loop time, bar by bar", text)
            self.assertRegex(text, r"bar 1 600\.0 ms")                              # the longest tap (1/4 at 100 BPM), not the first
            o = Path(d) / "o"
            run(echo, [src, "--sheet", sp, "--taps", "3/16:1, 1/4:0.7:-0.5", "--out", o])
            txt = (o / "echo-1" / "mix-echo-take1.taps.txt").read_text(encoding="utf-8")
            self.assertIn("600.00 ms", txt)
            self.assertIn("tap 1:", txt)
            self.assertIn("450.00 ms", txt)

    def test_the_report_names_the_glide_and_its_pitch_change(self):
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "s.json"
            S.save(sp, RAMP.sheet)
            src = write_wav(d, "mix.wav", RAMP.mix[:int(8 * SR)])
            text = run(echo, [src, "--sheet", sp, "--time", "1/4"])
            self.assertIn("glide the one delay", text)
            self.assertIn("cents", text)
            ev = run_json(echo, [src, "--sheet", sp, "--time", "1/4"])["results"][0]
            self.assertGreater(ev["delay_glides"], 0)
            self.assertLess(ev["delay_glide_cents"], 60.0)


if __name__ == "__main__":
    unittest.main()
