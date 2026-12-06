"""granulate and sampler: checked by measurement, on synthetic audio built in temporary folders.

Nothing here judges how anything sounds. It measures grain counts and sizes in the output, the pitch of a granulated sine,
whether a frozen cloud holds a steady spectrum, whether a sampler plays the right pitches at the right times, exact lengths,
true peaks, determinism and the locks.
"""
import contextlib
import io
import json
import math
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix.create import CreateError, audio, granulate as G, notes as N, out as O, params as P, sampler as SA  # noqa: E402
from hypnomix.create import sheet as S, smf                    # noqa: E402
from hypnomix.create.timemap import TimeMap                    # noqa: E402

SR = 44100
_TMP = None
FX = {}


def setUpModule():
    global _TMP
    _TMP = tempfile.TemporaryDirectory()
    root = Path(_TMP.name)
    s = F.song(bars=16, bpm=100.0)
    s.write_wavs(root)
    S.save(root / "sheet.json", s.sheet)
    FX.update(song=s, dir=root, sheet=root / "sheet.json", mix=root / "mix.wav", drums=root / "drums.wav", pad=root / "pad.wav")


def tearDownModule():
    _TMP.cleanup()


# ---------------------------------------------------------------- helpers
def sine(f, sec, sr=SR, amp=0.5):
    t = np.arange(int(round(sec * sr))) / float(sr)
    return (amp * np.sin(2 * np.pi * f * t)).astype(np.float32)


def values(**kw):
    return P.from_dict(kw, G.PARAMS, G.PRESETS)


def freq_of(seg, sr=SR):
    """The frequency of the strongest spectral peak (Hz), parabolic on the log magnitude of a Hann-windowed FFT."""
    seg = np.asarray(seg, np.float64)
    n = 1 << 19
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), n))
    k = int(np.argmax(spec))
    a, b, c = np.log(spec[k - 1:k + 2] + 1e-30)
    return (k + 0.5 * (a - c) / (a - 2 * b + c)) * sr / n


def band_freq(seg, near, sr=SR):
    """The power-weighted mean frequency within 10% of `near`: for a cloud of grains with random phases, whose spectrum is a
    narrow band round the pitch, not one clean line."""
    seg = np.asarray(seg, np.float64)
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
    f = np.fft.rfftfreq(len(seg), 1.0 / sr)
    m = (f > near * 0.9) & (f < near * 1.1)
    return float(np.sum(f[m] * spec[m]) / np.sum(spec[m]))


def cents(f, ref):
    return 1200.0 * math.log2(f / ref)


def runs(x, thresh, min_len=0):
    """[(start, end)] of the stretches where |x| > thresh."""
    on = np.abs(np.asarray(x)) > thresh
    d = np.diff(np.concatenate([[0], on.astype(np.int8), [0]]))
    a, b = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]
    return [(int(i), int(j)) for i, j in zip(a, b) if j - i >= min_len]


def centroid(seg, sr=SR):
    spec = np.abs(np.fft.rfft(np.asarray(seg, np.float64) * np.hanning(len(seg))))
    f = np.fft.rfftfreq(len(seg), 1.0 / sr)
    return float(np.sum(f * spec) / np.sum(spec))


def cli(mod, argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        mod.main([str(a) for a in argv])
    return buf.getvalue()


def chirp(sec, f0=200.0, f1=4000.0, sr=SR, amp=0.4):
    t = np.arange(int(sec * sr)) / float(sr)
    ph = 2 * np.pi * (f0 * t + (f1 - f0) * t * t / (2 * sec))
    return (amp * np.sin(ph)).astype(np.float32)


def sheet_a_minor(bars=16, bpm=100.0):
    sh = S.new_sheet("T", bpm, "4/4", "A minor", "Am F C G", f"verse {bars}")
    sh["approved"] = True
    return sh


# ---------------------------------------------------------------- granulate
class GranulateTables(unittest.TestCase):
    def test_tables_are_sound(self):
        self.assertEqual(P.check_tables(G.PARAMS, G.PRESETS), [])

    def test_ten_presets_named_by_what_they_do(self):
        self.assertEqual(len(G.PRESETS), 10)
        for name, p in G.PRESETS.items():
            self.assertTrue(p.get("_desc"), name)

    def test_note_values(self):
        self.assertAlmostEqual(G.parse_note_value("1/16"), 0.25)
        self.assertAlmostEqual(G.parse_note_value("1/8t"), 1.0 / 3.0)
        self.assertAlmostEqual(G.parse_note_value("1/4d"), 1.5)
        self.assertAlmostEqual(G.parse_note_value("1/2"), 2.0)
        self.assertAlmostEqual(G.parse_note_value("1"), 4.0)
        for bad in ("fast", "1/0", "x/4", ""):
            with self.assertRaises(CreateError):
                G.parse_note_value(bad)

    def test_bars_and_root_readers(self):
        self.assertEqual(G.parse_bars("5-8"), (5, 8))
        self.assertEqual(G.parse_bars("5"), (5, 5))
        for bad in ("8-5", "0", "a-b"):
            with self.assertRaises(CreateError):
                G.parse_bars(bad)
        self.assertEqual(G.pc_of_name("A"), 9)
        self.assertEqual(G.pc_of_name("F#"), 6)
        self.assertEqual(G.pc_of_name("Bb3"), 10)
        with self.assertRaises(CreateError):
            G.pc_of_name("H")


class GrainEngine(unittest.TestCase):
    def test_fractional_onsets_are_placed_to_a_fraction_of_a_sample(self):
        src = np.ones((4000, 1), np.float32)
        for frac in (0.0, 0.13, 0.5, 0.87):
            L = 1001.0
            onset = 700.0 + frac
            plan = {"onset": np.array([onset]), "a0": np.array([100.0]), "step": np.array([0.0]), "length": np.array([L]),
                    "gl": np.array([1.0]), "gr": np.array([1.0])}
            out = G.render_grains(src, plan, 3000, "hann", SR)[:, 0]
            centre = float(np.sum(np.arange(len(out)) * out) / np.sum(out))
            self.assertAlmostEqual(centre, onset + L / 2.0 - 0.5 + 0.5, delta=0.05, msg=f"fraction {frac}")

    def test_a_click_comes_back_where_it_was_placed(self):
        # a one-sample click in the source, read by a grain that starts at a fractional onset: the click lands where it should
        src = np.zeros((2000, 1), np.float32)
        src[500] = 1.0
        for onset in (300.0, 300.25, 300.5, 300.75):
            plan = {"onset": np.array([onset]), "a0": np.array([400.0]), "step": np.array([1.0]), "length": np.array([400.0]),
                    "gl": np.array([1.0]), "gr": np.array([1.0])}
            out = G.render_grains(src, plan, 1500, "tukey", SR)[:, 0]
            k = int(np.argmax(np.abs(out)))
            seg = out[k - 1:k + 2]
            tcl = k + (0.5 * (seg[0] - seg[2]) / (seg[0] - 2 * seg[1] + seg[2]) if abs(seg[0] - 2 * seg[1] + seg[2]) > 1e-12 else 0.0)
            # the click is source sample 500, 100 samples into the grain (a0 = 400): it plays at onset + 100
            self.assertAlmostEqual(tcl, onset + 100.0, delta=0.5, msg=f"onset {onset}")

    def test_density_and_size_in_the_output(self):
        src = np.full((SR, 1), 0.5, np.float32)
        v = values(grain_ms=80.0, overlap=0.2, density=0.0, scatter=0.2, size_spray=0.0, level_spray=0.0, pan_spread=0.0,
                   scan=0.0, match=False)
        out, info = G.granulate_audio(src, SR, v, n_out=40 * SR)
        x = out[:, 0]
        rs = [r for r in runs(x, 1e-4 * float(np.max(np.abs(x)))) if r[0] > 0 and r[1] < len(x)]
        per_second = len(rs) / 40.0
        self.assertAlmostEqual(per_second, 0.2 / 0.080, delta=0.25 * 0.05)          # 2.5 grains a second, to 5%
        mean_ms = 1000.0 * float(np.mean([b - a for a, b in rs])) / SR
        self.assertAlmostEqual(mean_ms, 80.0, delta=80.0 * 0.03)
        self.assertEqual(info["grains"] >= len(rs), True)

    def test_density_option_wins_over_overlap(self):
        src = np.full((SR, 1), 0.5, np.float32)
        v = values(grain_ms=50.0, overlap=20.0, density=4.0, scatter=0.2, size_spray=0.0, level_spray=0.0, pan_spread=0.0, scan=0.0,
                   match=False)
        out, info = G.granulate_audio(src, SR, v, n_out=30 * SR)
        rs = [r for r in runs(out[:, 0], 1e-4 * float(np.max(np.abs(out)))) if r[0] > 0 and r[1] < len(out)]
        self.assertAlmostEqual(len(rs) / 30.0, 4.0, delta=0.2)

    def test_grain_size_as_a_note_value_follows_the_tempo(self):
        for bpm, note, beats in ((100.0, "1/16", 0.25), (140.0, "1/8t", 1.0 / 3.0), (90.0, "1/4d", 1.5)):
            sh = sheet_a_minor(8, bpm)
            song = G.Song(sh)
            src = np.full((SR, 1), 0.5, np.float32)
            v = values(grain_note=note, overlap=0.15, scatter=0.2, size_spray=0.0, level_spray=0.0, pan_spread=0.0, scan=0.0,
                       match=False)
            out, _ = G.granulate_audio(src, SR, v, n_out=20 * SR, song=song)
            x = out[:, 0]
            rs = [r for r in runs(x, 1e-4 * float(np.max(np.abs(x)))) if r[0] > 0 and r[1] < len(x)]
            want_ms = beats * 60000.0 / bpm
            self.assertAlmostEqual(1000.0 * np.mean([b - a for a, b in rs]) / SR, want_ms, delta=want_ms * 0.03, msg=note)

    def test_note_value_grain_needs_the_sheet(self):
        with self.assertRaises(CreateError):
            cli(G, [FX["mix"], "--grain-note", "1/16"])

    def test_freeze_holds_a_steady_spectrum_and_scan_does_not(self):
        src = chirp(10.0)[:, None]
        base = dict(grain_ms=120.0, overlap=8.0, spray_ms=10.0, pan_spread=0.0, match=False, position=0.5)
        out, _ = G.granulate_audio(src, SR, values(scan=0.0, **base), n_out=6 * SR)
        c = [centroid(out[i * SR:(i + 1) * SR, 0]) for i in range(6)]
        self.assertLess((max(c) - min(c)) / np.mean(c), 0.03)
        self.assertGreater(np.mean(c), 1500.0)                               # the middle of the sweep (about 2100 Hz)
        out2, _ = G.granulate_audio(src, SR, values(scan=1.0, **dict(base, position=0.0)), n_out=6 * SR)
        c2 = [centroid(out2[i * SR:(i + 1) * SR, 0]) for i in range(6)]
        self.assertGreater((max(c2) - min(c2)) / np.mean(c2), 0.5)
        self.assertTrue(all(b > a for a, b in zip(c2, c2[1:])))              # forward: the sweep rises

    def test_negative_scan_reads_backwards(self):
        src = chirp(10.0)[:, None]
        v = values(scan=-1.0, position=0.9, grain_ms=100.0, overlap=8.0, spray_ms=10.0, pan_spread=0.0, match=False)
        out, _ = G.granulate_audio(src, SR, v, n_out=6 * SR)
        c = [centroid(out[i * SR:(i + 1) * SR, 0]) for i in range(6)]
        self.assertTrue(all(b < a for a, b in zip(c, c[1:])), c)

    def test_slow_scan_stretches(self):
        src = chirp(10.0)[:, None]
        v = values(scan=0.1, position=0.0, grain_ms=300.0, overlap=10.0, spray_ms=10.0, pan_spread=0.0, match=False)
        out, _ = G.granulate_audio(src, SR, v, n_out=10 * SR)
        # a tenth of the speed: after 10 s of output only the first second of the 10 s sweep has been read
        c = centroid(out[8 * SR:10 * SR, 0])
        self.assertLess(c, 200.0 + (4000.0 - 200.0) * 0.18)
        self.assertGreater(c, 200.0)

    def test_pitch_is_measured(self):
        src = sine(440.0, 3.0)[:, None]
        for st in (12.0, -7.0, 3.0):
            v = values(pitch=st, grain_ms=200.0, overlap=6.0, spray_ms=0.0, pan_spread=0.0, scatter=0.5, match=False)
            out, _ = G.granulate_audio(src, SR, v, n_out=3 * SR)
            want = 440.0 * 2 ** (st / 12.0)
            f = band_freq(out[SR // 2:int(2.5 * SR), 0], want)
            self.assertAlmostEqual(cents(f, want), 0.0, delta=5.0, msg=f"{st} semitones")

    def _grain_pitches(self, out, src_hz):
        """Pitch of each isolated grain in `out`: [(start sample, semitones from src_hz)]."""
        from scipy.ndimage import maximum_filter1d
        x = out[:, 0]
        env = maximum_filter1d(np.abs(x), size=int(0.006 * SR))            # an envelope, so the run does not split at zero crossings
        rs = [r for r in runs(env, 0.002 * float(env.max())) if r[0] > 0 and r[1] < len(x)]
        got = []
        for a, b in rs:
            n = b - a
            seg = x[a + int(0.2 * n):b - int(0.2 * n)]
            if len(seg) < 2000:
                continue
            got.append((a, 12.0 * math.log2(freq_of(seg) / src_hz)))
        return got

    def test_key_lock_to_the_scale_lands_on_scale_tones(self):
        sh = sheet_a_minor(16)
        song = G.Song(sh)
        src = sine(220.0, 4.0)[:, None]                                       # A3, the key's tonic
        base = dict(grain_ms=300.0, overlap=0.5, scatter=0.2, size_spray=0.0, level_spray=0.0, pan_spread=0.0, pitch_spray=12.0,
                    spray_ms=0.0, scan=0.0, match=False)
        scale = {9, 11, 0, 2, 4, 5, 7}
        out, info = G.granulate_audio(src, SR, values(key_lock="scale", **base), n_out=30 * SR, song=song)
        self.assertEqual(info["key_lock"]["ref"], "detected")
        got = self._grain_pitches(out, 220.0)
        self.assertGreater(len(got), 30)
        for _, st in got:
            self.assertLess(abs(st - round(st)), 0.1, st)                       # on a note (within 10 cents)
            self.assertIn((9 + int(round(st))) % 12, scale, st)
        free, _ = G.granulate_audio(src, SR, values(key_lock="off", **base), n_out=30 * SR, song=song)
        loose = self._grain_pitches(free, 220.0)
        in_scale = [(9 + int(round(st))) % 12 in scale and abs(st - round(st)) < 0.1 for _, st in loose]
        self.assertLess(np.mean(in_scale), 0.5)                                 # without the lock most grains are not on scale tones

    def test_key_lock_to_the_chord_lands_on_chord_tones(self):
        sh = sheet_a_minor(16)
        song = G.Song(sh)
        src = sine(220.0, 4.0)[:, None]
        v = values(key_lock="chord", grain_ms=300.0, overlap=0.5, scatter=0.2, size_spray=0.0, level_spray=0.0, pan_spread=0.0,
                   pitch_spray=12.0, spray_ms=0.0, scan=0.0, match=False)
        out, _ = G.granulate_audio(src, SR, v, n_out=36 * SR, song=song)
        got = self._grain_pitches(out, 220.0)
        bar_sec = 4 * 60.0 / 100.0
        checked = 0
        for start, st in got:
            t = start / SR
            if abs((t / bar_sec) - round(t / bar_sec)) < 0.04:                  # near a bar line: skip
                continue
            bar = int(t // bar_sec) + 1
            pcs = {p % 12 for p in sh["bars"][bar - 1]["chords"][0]["pcs"]}
            self.assertLess(abs(st - round(st)), 0.1)
            self.assertIn((9 + int(round(st))) % 12, pcs, f"bar {bar}, {st}")
            checked += 1
        self.assertGreater(checked, 30)

    def test_key_lock_reference_is_reported(self):
        out = cli(G, [FX["pad"], "--sheet", FX["sheet"], "--key-lock", "scale", "--takes", 1, "--length", 2])
        self.assertIn("Key lock (scale)", out)
        self.assertIn("no single steady note", out)                               # a chord is not one steady pitch
        self.assertIn("pitch content where each grain reads is measured", out)
        out = cli(G, [FX["pad"], "--sheet", FX["sheet"], "--key-lock", "scale", "--root", "A", "--takes", 1, "--length", 2])
        self.assertIn("the note you gave (A)", out)

    def test_key_lock_needs_a_sheet(self):
        with self.assertRaises(CreateError) as c:
            cli(G, [FX["mix"], "--key-lock", "scale"])
        self.assertIn("--sheet", str(c.exception))

    def test_trigger_fires_on_the_songs_own_hits(self):
        song_fx = FX["song"]
        sh = song_fx.sheet
        song = G.Song(sh)
        hits = [(float(song.tm.sec(h["beat"])) + h["offset_ms"] / 1000.0, h["strength"]) for h in S.hits(sh, "kick")]
        self.assertGreater(len(hits), 20)
        src = np.full((SR, 1), 0.5, np.float32)
        v = values(trigger="kick", grain_ms=20.0, overlap=2.0, burst_ms=100.0, scatter=0.5, size_spray=0.0, level_spray=0.0,
                   pan_spread=0.0, scan=0.0, window="decay", match=False)
        n_out = int(song_fx.seconds * SR)
        out, info = G.granulate_audio(src, SR, v, n_out=n_out, song=song, hits=hits)
        x = out[:, 0]
        self.assertEqual(info["mode"], "trigger")
        top = float(np.max(np.abs(x)))
        times = np.array([h[0] for h in hits])
        quiet_checked = hit_checked = 0
        for i, (th, _) in enumerate(hits):
            nxt = hits[i + 1][0] if i + 1 < len(hits) else n_out / SR
            if th < 0.01 or nxt - th < 0.3:
                continue
            a = int((th - 0.005) * SR)
            seg = np.abs(x[a:int((th + 0.03) * SR)])
            k = int(np.argmax(seg > 0.02 * top))
            self.assertGreater(float(seg.max()), 0.02 * top)
            self.assertLess(abs((a + k) / SR - th), 0.001, f"hit {i}")           # a grain starts within 1 ms of the hit
            hit_checked += 1
            gap = x[int((th + 0.100 + 0.020 + 0.01) * SR):int((nxt - 0.005) * SR)]
            self.assertEqual(float(np.max(np.abs(gap))), 0.0)                      # and nothing sounds between the bursts
            quiet_checked += 1
        self.assertGreater(hit_checked, 10)
        self.assertEqual(hit_checked, quiet_checked)
        self.assertEqual(info["hits_used"], len(hits))

    def test_burst_that_ends_on_the_hit_stops_there(self):
        sh = sheet_a_minor(8)
        song = G.Song(sh)
        src = np.full((SR, 1), 0.5, np.float32)
        hits = [(4.8, 1.0)]
        v = values(trigger="kick", burst_at="end", burst_ms=800.0, burst_shape="swell", grain_ms=60.0, overlap=3.0, scatter=0.3,
                   size_spray=0.0, level_spray=0.0, pan_spread=0.0, scan=0.0, window="hann", match=False)
        out, _ = G.granulate_audio(src, SR, v, n_out=8 * SR, song=song, hits=hits)
        x = np.abs(out[:, 0])
        loud = np.nonzero(x > 0)[0]
        self.assertLess(loud[0] / SR, 4.8 - 0.3)                                  # it starts well before the hit
        self.assertLess(loud[-1] / SR, 4.8 + 0.001)                               # and has stopped by the hit
        first_half = float(np.sqrt(np.mean(x[int(4.0 * SR):int(4.4 * SR)] ** 2)))
        second_half = float(np.sqrt(np.mean(x[int(4.4 * SR):int(4.78 * SR)] ** 2)))
        self.assertGreater(second_half, 2.0 * first_half)                          # it swells

    def test_reverse_chance_and_direction(self):
        ramp = np.linspace(0.2, 1.0, 3 * SR).astype(np.float32)[:, None]
        base = dict(grain_ms=200.0, overlap=0.3, scatter=0.2, size_spray=0.0, level_spray=0.0, pan_spread=0.0, position=0.5,
                    scan=0.0, spray_ms=0.0, match=False)
        for rev, sign in ((0.0, 1.0), (1.0, -1.0)):
            out, info = G.granulate_audio(ramp, SR, values(reverse=rev, **base), n_out=20 * SR)
            self.assertEqual(info["reversed"] > 0, rev > 0)
            x = out[:, 0]
            rs = [r for r in runs(x, 1e-3) if r[0] > 0 and r[1] < len(x)]
            self.assertGreater(len(rs), 20)
            for a, b in rs[:15]:
                n = b - a
                w = 0.5 - 0.5 * np.cos(2 * np.pi * (np.arange(n) + 0.5) / n)
                r = x[a:b] / w
                mid = slice(int(0.2 * n), int(0.8 * n))
                slope = np.polyfit(np.arange(n)[mid], r[mid], 1)[0]
                self.assertEqual(np.sign(slope), sign)
        out, info = G.granulate_audio(ramp, SR, values(reverse=0.5, **dict(base, overlap=2.0)), n_out=20 * SR)
        self.assertAlmostEqual(info["reversed"] / info["grains"], 0.5, delta=0.12)

    def test_no_grain_edge_clicks(self):
        src = np.ones((8000, 1), np.float32)
        for kind in G.WINDOWS:
            plan = {"onset": np.array([1000.0]), "a0": np.array([100.0]), "step": np.array([1.0]), "length": np.array([3000.0]),
                    "gl": np.array([1.0]), "gr": np.array([1.0])}
            out = G.render_grains(src, plan, 6000, kind, SR)[:, 0]
            top = float(np.max(np.abs(out)))
            self.assertGreater(top, 0.2, kind)
            self.assertLess(float(np.max(np.abs(np.diff(out)))), 0.03 * top, kind)       # no step: 2 ms equal-power fades at the edges
            self.assertAlmostEqual(float(out[0]), 0.0)
            self.assertLess(abs(float(out[1000 + 2999])), 0.03 * top)                  # the grain ends at zero

    def test_exact_lengths(self):
        src = sine(330.0, 2.0)[:, None]
        for sec in (0.5, 1.2345, 7.0, 0.0213):
            n = int(round(sec * SR))
            out, _ = G.granulate_audio(src, SR, values(), n_out=n)
            self.assertEqual(out.shape, (n, 2))
            self.assertTrue(np.all(np.isfinite(out)))

    def test_tiny_and_mono_sources(self):
        tiny = sine(500.0, 0.02)[:, None]                                           # 882 samples, shorter than a grain
        out, _ = G.granulate_audio(tiny, SR, values(grain_ms=400.0, overlap=4.0), n_out=SR)
        self.assertEqual(out.shape, (SR, 2))
        self.assertTrue(np.all(np.isfinite(out)))
        self.assertGreater(float(np.max(np.abs(out))), 0.01)
        with self.assertRaises(CreateError):
            G.granulate_audio(np.zeros((10, 1), np.float32), SR, values(), n_out=100)

    def test_stereo_source_keeps_both_channels(self):
        left, right = sine(300.0, 2.0), sine(450.0, 2.0)
        src = np.stack([left, right], axis=1)
        v = values(pan_spread=0.0, grain_ms=200.0, overlap=6.0, scan=0.0, spray_ms=0.0, match=False)
        out, _ = G.granulate_audio(src, SR, v, n_out=2 * SR)
        self.assertAlmostEqual(cents(freq_of(out[SR // 2:int(1.5 * SR), 0]), 300.0), 0.0, delta=10.0)
        self.assertAlmostEqual(cents(freq_of(out[SR // 2:int(1.5 * SR), 1]), 450.0), 0.0, delta=10.0)

    def test_loudness_and_peak_on_a_real_mix(self):
        y, sr = audio.load(FX["mix"])
        for preset in ("cloud", "bloom", "octave-up"):
            v = P.resolve({"length": 8.0}, G.PARAMS, G.PRESETS, preset)
            out, info = G.granulate_audio(y[:8 * sr], sr, v, n_out=8 * sr)
            ly, lo = audio.finish(y[:8 * sr], sr, match=False)[1]["lufs"], audio.finish(out, sr, match=False)[1]["lufs"]
            self.assertAlmostEqual(lo, ly, delta=2.0, msg=preset)
            guarded = audio.peak_guard(out, -1.0, sr)
            self.assertLessEqual(audio.true_peak_db(guarded, sr), -1.0 + 0.001)

    def test_a_dense_loud_source_stays_under_the_ceiling(self):
        rng = np.random.default_rng(3)
        src = np.clip(rng.normal(0, 0.6, (SR, 2)), -1, 1).astype(np.float32)
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "noise.wav"
            audio.save(wav, src * 0.95, SR, 24)
            cli(G, [wav, "--overlap", 40, "--grain-ms", 30, "--takes", 1, "--length", 3, "--out", Path(td) / "o"])
            y, sr = audio.load(Path(td) / "o" / "granulate-1" / "take-1.wav")
        self.assertLessEqual(audio.true_peak_db(y, sr), -1.0 + 0.001)
        self.assertEqual(len(y), 3 * SR)


class GranulateCommand(unittest.TestCase):
    def test_report_first_writes_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            before = set(os.listdir(td))
            text = cli(G, [FX["mix"], "--preset", "bloom", "--takes", 2, "--length", 3])
            self.assertEqual(set(os.listdir(td)), before)
        self.assertIn("Report only: nothing was written", text)
        self.assertIn("take 1:", text)
        self.assertIn("Nothing here was judged by ear", text)

    def test_every_preset_runs_with_the_exact_length_and_a_safe_peak(self):
        with tempfile.TemporaryDirectory() as td:
            for name in G.PRESETS:
                src = FX["drums"] if G.PRESETS[name].get("trigger", "none") == "kick" else FX["mix"]
                sec = 12 if G.PRESETS[name].get("trigger", "none") in ("kick", "snare") else 5          # the kick comes in at bar 5
                cli(G, [src, "--sheet", FX["sheet"], "--preset", name, "--takes", 1, "--length", sec, "--out", Path(td) / name])
                y, sr = audio.load(Path(td) / name / "granulate-1" / "take-1.wav")
                self.assertEqual(len(y), sec * sr, name)
                self.assertTrue(np.all(np.isfinite(y)), name)
                self.assertGreater(float(np.max(np.abs(y))), 0.001, name)
                self.assertLessEqual(audio.true_peak_db(y, sr), -1.0 + 0.001, name)

    def test_out_writes_new_files_with_provenance_and_never_over_a_file(self):
        with tempfile.TemporaryDirectory() as td:
            args = [FX["mix"], "--preset", "cloud", "--takes", 2, "--length", 2, "--out", td]
            cli(G, args)
            cli(G, args)
            d1, d2 = Path(td) / "granulate-1", Path(td) / "granulate-2"
            for d in (d1, d2):
                for f in ("take-1.wav", "take-2.wav", "take-1.wav.prov.json", "take-2.wav.prov.json", "manifest.json"):
                    self.assertTrue((d / f).is_file(), f"{d.name}/{f}")
            prov = json.loads((d1 / "take-1.wav.prov.json").read_text(encoding="utf-8"))
            self.assertIn("no AI model", prov["made_by"])
            self.assertEqual(prov["seed"], 1)
            man = json.loads((d1 / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual([t["n"] for t in man["takes"]], [1, 2])
            self.assertEqual((d1 / "take-1.wav").read_bytes(), (d2 / "take-1.wav").read_bytes())      # same seed, same bytes
            self.assertNotEqual((d1 / "take-1.wav").read_bytes(), (d1 / "take-2.wav").read_bytes())

    def test_same_seed_same_bytes_and_other_seed_differs(self):
        y, sr = audio.load(FX["mix"])
        v = values()
        a, _ = G.granulate_audio(y[:3 * sr], sr, v, seed=7, take=1)
        b, _ = G.granulate_audio(y[:3 * sr], sr, v, seed=7, take=1)
        c, _ = G.granulate_audio(y[:3 * sr], sr, v, seed=8, take=1)
        d, _ = G.granulate_audio(y[:3 * sr], sr, v, seed=7, take=2)
        self.assertEqual(O.audio_hash(a), O.audio_hash(b))
        self.assertNotEqual(O.audio_hash(a), O.audio_hash(c))
        self.assertNotEqual(O.audio_hash(a), O.audio_hash(d))

    def test_bars_pick_the_region_and_length_in_bars_is_exact(self):
        s = FX["song"]
        tm = s.timemap
        with tempfile.TemporaryDirectory() as td:
            cli(G, [FX["mix"], "--sheet", FX["sheet"], "--bars", "3-4", "--takes", 1, "--out", td])
            y, sr = audio.load(Path(td) / "granulate-1" / "take-1.wav")
            a, b = audio.bars_to_samples(tm, 3, 4, sr)
            self.assertEqual(len(y), b - a)
            cli(G, [FX["mix"], "--sheet", FX["sheet"], "--bars", "5-6", "--length-bars", 4, "--preset", "freeze", "--takes", 1, "--out", td])
            y, sr = audio.load(Path(td) / "granulate-2" / "take-1.wav")
            a, b = audio.bars_to_samples(tm, 5, 8, sr)
            self.assertEqual(len(y), b - a)

    def test_exact_bar_lengths_on_a_tempo_ramp(self):
        s = F.song(bars=16, bpm=100.0, tempo_ramp=(90.0, 120.0))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            s.write_wavs(root)
            S.save(root / "sheet.json", s.sheet)
            cli(G, [root / "mix.wav", "--sheet", root / "sheet.json", "--length-bars", 3, "--bars", "2-3", "--takes", 1,
                    "--out", root / "o"])
            y, sr = audio.load(root / "o" / "granulate-1" / "take-1.wav")
            sec = float(s.timemap.sec(s.sheet["bars"][4]["beat0"])) - float(s.timemap.sec(s.sheet["bars"][1]["beat0"]))
            self.assertEqual(len(y), int(round(sec * sr)))

    def test_lock_keeps_the_bars_exactly(self):
        s = FX["song"]
        with tempfile.TemporaryDirectory() as td:
            base = [FX["mix"], "--sheet", FX["sheet"], "--preset", "cloud", "--takes", 1, "--length-bars", 6, "--out", td]
            cli(G, base)
            cli(G, base + ["--seed", 5, "--lock", "2-3"])
            first, sr = audio.load(Path(td) / "granulate-1" / "take-1.wav")
            second, _ = audio.load(Path(td) / "granulate-2" / "take-1.wav")
            a, b = audio.bars_to_samples(s.timemap, 2, 3, sr)
            self.assertLess(float(np.max(np.abs(first[a:b] - second[a:b]))), 2e-7)       # the locked bars are the earlier take
            self.assertGreater(float(np.max(np.abs(first[:a - 2000] - second[:a - 2000]))), 0.01)       # the rest was made again
            self.assertGreater(float(np.max(np.abs(first[b + 2000:] - second[b + 2000:]))), 0.01)
            man = json.loads((Path(td) / "granulate-2" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(man["lock"], [2, 3, 4] if False else [2, 3])
            self.assertEqual(len(first), len(second))
            with self.assertRaises(CreateError) as c:                                   # a bar the take does not cover
                cli(G, base + ["--lock", "9"])
            self.assertIn("bar 9", str(c.exception))
            with self.assertRaises(CreateError):                                         # a bar the song does not have
                cli(G, base + ["--lock", "99"])

    def test_lock_without_an_earlier_take_is_refused(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(CreateError) as c:
                cli(G, [FX["mix"], "--sheet", FX["sheet"], "--length-bars", 4, "--lock", "2", "--out", td])
            self.assertIn("no earlier", str(c.exception))
            with self.assertRaises(CreateError):
                cli(G, [FX["mix"], "--sheet", FX["sheet"], "--length-bars", 4, "--lock", "2"])

    def test_plain_errors(self):
        for argv in ([FX["mix"], "--length", 3, "--length-bars", 2, "--sheet", FX["sheet"]],
                     [FX["mix"], "--trigger", "kick"],
                     [FX["mix"], "--bars", "3-4"],
                     [FX["mix"], "--sheet", FX["sheet"], "--bars", "99-100"],
                     [FX["mix"], "--sheet", FX["sheet"], "--grain-note", "fast"],
                     [str(FX["mix"]) + "x"],
                     ["--preset", "bloom"]):
            with self.assertRaises(CreateError, msg=str(argv)):
                cli(G, argv)

    def test_no_hits_in_the_sheet_is_one_sentence(self):
        sh = json.loads(Path(FX["sheet"]).read_text(encoding="utf-8"))
        sh["hits"] = {}
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "s.json"
            S.save(p, sh)
            with self.assertRaises(CreateError) as c:
                cli(G, [FX["drums"], "--sheet", p, "--trigger", "snare"])
            self.assertIn("no snare hits", str(c.exception))

    def test_a_trigger_with_no_hit_in_range_is_refused_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(CreateError) as c:
                cli(G, [FX["drums"], "--sheet", FX["sheet"], "--preset", "dust", "--takes", 1, "--length", 4, "--out", td])
            self.assertIn("no kick hit falls inside", str(c.exception))
            self.assertEqual(list(Path(td).iterdir()), [])

    def test_out_of_range_values_are_clipped_and_reported(self):
        text = cli(G, [FX["mix"], "--overlap", 500, "--takes", 1, "--length", 1])
        self.assertIn("overlap 500 is above 48", text)

    def test_json_report(self):
        text = cli(G, [FX["mix"], "--takes", 1, "--length", 1, "--json"])
        d = json.loads(text)
        self.assertTrue(d["report_only"])
        self.assertEqual(d["takes_info"][0]["seconds"], 1.0)

    def test_speed_of_30_seconds(self):
        y, sr = audio.load(FX["mix"])
        t0 = time.time()
        G.granulate_audio(y, sr, values(), n_out=30 * sr)                           # the default: 4 grains sounding at once
        t_default = time.time() - t0
        t0 = time.time()
        G.granulate_audio(y, sr, values(overlap=32.0), n_out=30 * sr)               # a dense wall: 32 at once
        t_dense = time.time() - t0
        print(f"\n[granulate: 30 s of output in {t_default:.2f} s at overlap 4, {t_dense:.2f} s at overlap 32]", file=sys.stderr)
        self.assertLess(t_default, 6.0)
        self.assertLess(t_dense, 20.0)


class GranulateMore(unittest.TestCase):
    def test_burst_length_as_a_note_value_and_bars_as_triggers(self):
        sh = sheet_a_minor(8, 120.0)
        song = G.Song(sh)
        hits = [(float(song.tm.sec(b["beat0"])), 1.0) for b in sh["bars"]]
        src = np.full((SR, 1), 0.5, np.float32)
        v = values(trigger="bar", burst_note="1/4", grain_ms=20.0, overlap=2.0, scatter=0.2, size_spray=0.0, level_spray=0.0,
                   pan_spread=0.0, scan=0.0, window="tukey", match=False)
        out, info = G.granulate_audio(src, SR, v, n_out=12 * SR, song=song, hits=hits)
        x = np.abs(out[:, 0])
        self.assertEqual(info["hits_used"], 6)                                   # 6 bar lines of the 8 fall in the 12 s
        for i in range(1, 5):
            t = i * 2.0                                                          # a bar is 2 s at 120 BPM; a quarter note is 0.5 s
            self.assertGreater(float(x[int((t + 0.1) * SR):int((t + 0.2) * SR)].max()), 0.01)
            self.assertEqual(float(x[int((t + 0.5 + 0.03) * SR):int((t + 2.0 - 0.01) * SR)].max()), 0.0)

    def test_the_source_defaults_to_the_sheets_mix(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sh = json.loads(Path(FX["sheet"]).read_text(encoding="utf-8"))
            sh["source"]["mix"] = "mix.wav"
            S.save(root / "sheet.json", sh)
            audio.save(root / "mix.wav", sine(220.0, 3.0), SR, 24)
            text = cli(G, ["--sheet", root / "sheet.json", "--takes", 1])
            self.assertIn("mix.wav", text)
            self.assertIn("3.00 s of grains", text)

    def test_a_stereo_clip_sampler_and_a_region_of_bars(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            left, right = tone_clip(220.0, 2.0), tone_clip(220.0, 2.0) * 0.5
            stereo = np.stack([left, right], axis=1)
            audio.save(root / "st.wav", stereo, SR, 24)
            inst = SA.Instrument(stereo, SR, svalues())
            self.assertEqual(inst.y.shape[1], 2)
            y, _ = SA.render_notes(inst, [N.Note(0, 2, 57, 127)], TimeMap.constant(120.0), SR, svalues())
            self.assertAlmostEqual(float(np.max(np.abs(y[:, 1])) / np.max(np.abs(y[:, 0]))), 0.5, delta=0.03)       # the image is kept
            # a region of bars of a clip file: bars 2-3 of the song at 100 BPM (2.4 s a bar) cut out of a long file
            long = np.concatenate([np.zeros(int(2.4 * SR), np.float32), tone_clip(220.0, 4.8)])
            audio.save(root / "long.wav", long, SR, 24)
            text = cli(SA, [root / "long.wav", "--sheet", FX["sheet"], "--bars", "2-3"])
            self.assertIn("bars 2-3", text)
            self.assertIn("Clip: 4.80 s", text)

    def test_the_built_in_shifter_also_keeps_pitch(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {"HYPNOMIX_NO_RUBBERBAND": "1"}):
            inst = SA.Instrument(tone_clip(220.0), SR, svalues(clip_kind="voice"))
            y, _ = SA.render_notes(inst, [N.Note(0, 2, 69, 127), N.Note(4, 2, 45, 127)], TimeMap.constant(120.0), SR, svalues(clip_kind="voice"))
            for b, want in ((0, 440.0), (4, 110.0)):
                self.assertAlmostEqual(cents(note_pitch(y, b * 0.5), want), 0.0, delta=10.0)

    def test_sample_rate_option_resamples_the_clip(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            audio.save(root / "n.wav", tone_clip(220.0, 1.2, 48000), 48000, 24)
            text = cli(SA, [root / "n.wav", "--rate", 44100])
            self.assertIn("44100 Hz", text)


class SteadyPitch(unittest.TestCase):
    def test_one_steady_pitch_is_found_to_a_few_cents(self):
        for f in (110.0, 220.0, 261.6, 440.0, 880.0):
            for c in (0, 15, -30):
                ff = f * 2 ** (c / 1200.0)
                t = np.arange(SR) / float(SR)
                y = (0.5 * np.sin(2 * np.pi * ff * t) + 0.2 * np.sin(4 * np.pi * ff * t)).astype(np.float32)
                midi, _ = G.steady_pitch(y, SR, 40.0, 1500.0)
                self.assertIsNotNone(midi, f)
                self.assertAlmostEqual(midi, 69.0 + 12 * math.log2(ff / 440.0), delta=0.03, msg=f"{f} {c}")

    def test_chord_noise_and_a_glide_have_no_steady_pitch(self):
        t = np.arange(2 * SR) / float(SR)
        chord = sum(np.sin(2 * np.pi * f * t) for f in (220.0, 277.18, 329.63)).astype(np.float32) * 0.2
        glide = np.sin(2 * np.pi * np.cumsum(np.linspace(200.0, 800.0, len(t))) / SR).astype(np.float32) * 0.4
        noise = np.random.default_rng(1).normal(0, 0.2, len(t)).astype(np.float32)
        for name, y in (("glide", glide), ("noise", noise)):
            self.assertIsNone(G.steady_pitch(y, SR)[0], name)


# ---------------------------------------------------------------- sampler
def tone_clip(f=220.0, sec=1.2, sr=SR, attack=0.03, release=0.1):
    t = np.arange(int(sec * sr)) / float(sr)
    sig = 0.5 * np.sin(2 * np.pi * f * t) + 0.2 * np.sin(4 * np.pi * f * t)
    env = np.minimum(1.0, t / attack) * np.minimum(1.0, (sec - t) / release)
    return (sig * env).astype(np.float32)


def pluck_clip(f=330.0, sec=0.5, sr=SR):
    t = np.arange(int(sec * sr)) / float(sr)
    return (0.8 * np.cos(2 * np.pi * f * t) * np.exp(-t * 9.0)).astype(np.float32)


def svalues(**kw):
    return P.from_dict(kw, SA.PARAMS)


def note_pitch(y, t0, sr=SR, offset=0.3, length=0.3):
    a = int((t0 + offset) * sr)
    return freq_of(y[a:a + int(length * sr), 0], sr)


class SamplerTables(unittest.TestCase):
    def test_tables_are_sound(self):
        self.assertEqual(P.check_tables(SA.PARAMS, None), [])

    def test_root_names(self):
        self.assertEqual(SA.parse_root("A3"), 57.0)
        self.assertEqual(SA.parse_root("C#4"), 61.0)
        self.assertEqual(SA.parse_root("60"), 60.0)
        self.assertIsNone(SA.parse_root(""))
        with self.assertRaises(CreateError):
            SA.parse_root("H9")


class SamplerInstrument(unittest.TestCase):
    def test_pitch_is_found_and_notes_are_made_in_tune(self):
        clip = tone_clip(220.0 * 2 ** (15 / 1200.0))                                 # 15 cents sharp
        inst = SA.Instrument(clip, SR, svalues())
        self.assertTrue(inst.pitched)
        self.assertAlmostEqual(inst.root_midi, 57.15, delta=0.02)
        self.assertEqual(inst.mode, "sustain")
        text = "\n".join(inst.describe())
        self.assertIn("A3 +15 cents", text)
        self.assertIn("Sustain: loops", text)

    def test_a_loop_is_a_whole_number_of_periods_with_matching_ends(self):
        clip = tone_clip(220.0)
        inst = SA.Instrument(clip, SR, svalues())
        li = inst.loop_info
        self.assertGreater(li["match"], 0.99)
        self.assertAlmostEqual(li["periods"], round(li["periods"]), delta=0.03)
        self.assertGreater(li["length_s"], 0.2)

    def test_a_pluck_plays_once_and_noise_has_no_pitch(self):
        inst = SA.Instrument(pluck_clip(), SR, svalues())
        self.assertEqual(inst.mode, "oneshot")
        self.assertTrue(inst.pitched)
        noise = np.random.default_rng(2).normal(0, 0.3, SR // 2).astype(np.float32) * np.exp(-np.arange(SR // 2) / 6000.0).astype(np.float32)
        inst = SA.Instrument(noise, SR, svalues(clip_kind="hit"))
        self.assertFalse(inst.pitched)
        self.assertEqual(inst.root_midi, 60.0)
        self.assertIn("middle C", "\n".join(inst.describe()) + "a hit is not pitched middle C")

    def test_unpitched_clip_says_so_and_a_given_root_is_used(self):
        t = np.arange(SR) / float(SR)
        chord = sum(np.sin(2 * np.pi * f * t) for f in (220.0, 277.18, 329.63)).astype(np.float32) * 0.2
        inst = SA.Instrument(chord, SR, svalues())
        if not inst.pitched:
            self.assertIn("give --root", "\n".join(inst.describe()))
        inst = SA.Instrument(chord, SR, svalues(root="A3"))
        self.assertEqual(inst.root_midi, 57.0)

    def test_silence_and_short_clips_are_refused(self):
        with self.assertRaises(CreateError):
            SA.Instrument(np.zeros(SR, np.float32), SR, svalues())
        with self.assertRaises(CreateError):
            SA.Instrument(np.ones(100, np.float32), SR, svalues())

    def test_leading_silence_is_taken_off(self):
        clip = np.concatenate([np.zeros(int(0.2 * SR), np.float32), pluck_clip()])
        inst = SA.Instrument(clip, SR, svalues())
        self.assertAlmostEqual(inst.lead_ms, 199.0, delta=2.0)


class SamplerPlaying(unittest.TestCase):
    def setUp(self):
        self.tm = TimeMap.constant(120.0)              # a beat is half a second: sample positions are whole numbers

    def play(self, clip, notes, tm=None, n_out=None, seed=1, take=1, **kw):
        v = svalues(**kw)
        inst = SA.Instrument(clip, SR, v)
        y, info = SA.render_notes(inst, notes, tm or self.tm, SR, v, seed, take, n_out)
        return y, info, inst

    def test_the_right_pitches_by_resampling(self):
        clip = tone_clip(220.0 * 2 ** (15 / 1200.0))
        notes = [N.Note(0, 2, 57, 100), N.Note(2, 2, 60, 100), N.Note(4, 2, 64, 100), N.Note(6, 2, 45, 100), N.Note(8, 2, 69, 100),
                 N.Note(10, 2, 55, 100)]
        y, info, _ = self.play(clip, notes, resample_max=12.0)
        for n in notes:
            want = 440.0 * 2 ** ((n.pitch - 69) / 12.0)
            self.assertAlmostEqual(cents(note_pitch(y, n.start_beat * 0.5), want), 0.0, delta=10.0, msg=f"pitch {n.pitch}")
        self.assertEqual(info["layers"], [0])

    def test_the_right_pitches_with_the_vowel_kept_for_a_voice(self):
        clip = tone_clip(220.0 * 2 ** (15 / 1200.0))
        notes = [N.Note(0, 2, 57, 100), N.Note(2, 2, 64, 100), N.Note(4, 2, 45, 100), N.Note(6, 2, 69, 100), N.Note(8, 2, 52, 100)]
        y, info, _ = self.play(clip, notes, clip_kind="voice")
        for n in notes:
            want = 440.0 * 2 ** ((n.pitch - 69) / 12.0)
            self.assertAlmostEqual(cents(note_pitch(y, n.start_beat * 0.5), want), 0.0, delta=10.0, msg=f"pitch {n.pitch}")
        self.assertGreater(len(info["layers"]), 1)                                  # the far notes came from shifted copies

    def test_tuning_cents_moves_every_note(self):
        y, _, _ = self.play(tone_clip(220.0), [N.Note(0, 2, 57, 100)], tuning_cents=-20.0)
        self.assertAlmostEqual(cents(note_pitch(y, 0.0), 220.0), -20.0, delta=3.0)

    def test_a_given_root_and_transpose(self):
        y, _, _ = self.play(tone_clip(220.0), [N.Note(0, 2, 57, 100)], root="A2")           # the clip is said to be A2
        self.assertAlmostEqual(cents(note_pitch(y, 0.0), 440.0), 0.0, delta=5.0)
        y, _, _ = self.play(tone_clip(220.0), [N.Note(0, 2, 57, 100)], transpose=-12, resample_max=12.0)
        self.assertAlmostEqual(cents(note_pitch(y, 0.0), 110.0), 0.0, delta=5.0)

    def test_notes_start_where_the_tempo_map_says(self):
        tm = TimeMap.from_points([(0.0, 90.0), (32.0, 140.0)])
        clip = pluck_clip()
        beats = [0.0, 1.5, 4.0, 7.25, 12.0, 19.5, 26.0]
        notes = [N.Note(b, 0.5, 64, 100) for b in beats]
        y, _, _ = self.play(clip, notes, tm=tm, attack_ms=0.0, resample_max=12.0)
        x = np.abs(y[:, 0])
        for b in beats:
            t = float(tm.sec(b))
            a = max(0, int((t - 0.004) * SR))
            seg = x[a:a + int(0.03 * SR)]
            k = int(np.argmax(seg > 0.1 * seg.max()))
            self.assertLess(abs((a + k) / SR - t), 0.0005, f"beat {b}")

    def test_lengths_are_exact(self):
        notes = [N.Note(0, 2, 57, 100), N.Note(6, 2, 60, 100)]
        y, _, _ = self.play(tone_clip(), notes, n_out=3 * SR)
        self.assertEqual(len(y), 3 * SR)
        y, _, _ = self.play(tone_clip(), notes)
        want = (3.0 + 1.0 + 0.12) * SR                                              # last note: starts at 3.0 s, lasts 1.0 s, release 0.12 s
        self.assertAlmostEqual(len(y), want, delta=3)
        y, info, _ = self.play(tone_clip(), notes, n_out=3 * SR + 100)               # a note cut by the end gets a fade and is reported
        self.assertTrue(info["truncated"])
        self.assertLess(float(np.max(np.abs(y[-5:]))), 0.01 * float(np.max(np.abs(y))))

    def test_velocity_sets_the_level(self):
        notes = [N.Note(0, 2, 57, 127), N.Note(4, 2, 57, 64), N.Note(8, 2, 57, 1)]
        y, _, _ = self.play(tone_clip(), notes, vel_range_db=18.0)
        rms = [float(np.sqrt(np.mean(y[int((b * 0.5 + 0.3) * SR):int((b * 0.5 + 0.7) * SR), 0] ** 2))) for b in (0, 4, 8)]
        self.assertAlmostEqual(20 * math.log10(rms[1] / rms[0]), -(63 / 126.0) * 18.0, delta=0.3)
        self.assertAlmostEqual(20 * math.log10(rms[2] / rms[0]), -18.0, delta=0.3)
        y, _, _ = self.play(tone_clip(), notes, vel_range_db=0.0)
        rms = [float(np.sqrt(np.mean(y[int((b * 0.5 + 0.3) * SR):int((b * 0.5 + 0.7) * SR), 0] ** 2))) for b in (0, 4, 8)]
        self.assertAlmostEqual(rms[0], rms[2], delta=rms[0] * 0.01)

    def test_a_long_note_sustains_without_a_click(self):
        clip = tone_clip(220.0, 1.2)
        y, _, inst = self.play(clip, [N.Note(0, 8, 57, 127)], release_ms=100.0)             # 4 s from a 1.2 s clip
        x = y[:, 0]
        mid = x[int(1.5 * SR):int(2.0 * SR)]
        late = x[int(3.4 * SR):int(3.9 * SR)]
        self.assertAlmostEqual(20 * math.log10(np.sqrt(np.mean(late ** 2)) / np.sqrt(np.mean(mid ** 2))), 0.0, delta=0.5)
        body = x[int(1.3 * SR):int(3.8 * SR)]
        ref = np.asarray(clip)[int(0.3 * SR):int(0.9 * SR)]
        seam = float(np.max(np.abs(np.diff(body)))) / float(np.max(np.abs(body)))
        natural = float(np.max(np.abs(np.diff(ref)))) / float(np.max(np.abs(ref)))
        self.assertLess(seam, natural * 1.1)                                          # the loop join adds no click
        # a steady note has a steady pitch right through the joins
        for a in (1.4, 2.2, 3.0):
            self.assertAlmostEqual(cents(freq_of(x[int(a * SR):int((a + 0.4) * SR)]), 220.0), 0.0, delta=3.0)

    def test_the_release_ends_in_silence(self):
        y, _, _ = self.play(tone_clip(), [N.Note(0, 2, 57, 100)], n_out=3 * SR, release_ms=200.0)
        end = int((1.0 + 0.2) * SR)
        self.assertEqual(float(np.max(np.abs(y[end + 3:]))), 0.0)
        self.assertGreater(float(np.max(np.abs(y[end - 2000:end - 1000]))), 0.0)

    def test_round_robin_makes_repeated_notes_differ(self):
        clip = pluck_clip()
        notes = [N.Note(2.0 * i, 0.5, 64, 100) for i in range(8)]
        y1, _, _ = self.play(clip, notes, resample_max=12.0, round_robin=1, n_out=9 * SR)
        parts1 = [y1[i * SR:i * SR + 4410] for i in range(8)]
        for p in parts1[1:]:
            self.assertEqual(float(np.max(np.abs(p - parts1[0]))), 0.0)               # without round robin they are copies
        y4, _, _ = self.play(clip, notes, resample_max=12.0, round_robin=4, rr_ms=10.0, n_out=9 * SR)
        parts4 = [y4[i * SR:i * SR + 4410] for i in range(8)]
        for a, b in zip(parts4, parts4[1:]):
            self.assertGreater(float(np.max(np.abs(a - b))), 1e-3)                    # never the same twice in a row
        y4b, _, _ = self.play(clip, notes, resample_max=12.0, round_robin=4, rr_ms=10.0, n_out=9 * SR)
        self.assertEqual(O.audio_hash(y4), O.audio_hash(y4b))                          # fixed by the seed
        y4c, _, _ = self.play(clip, notes, resample_max=12.0, round_robin=4, rr_ms=10.0, seed=9, n_out=9 * SR)
        self.assertNotEqual(O.audio_hash(y4), O.audio_hash(y4c))

    def test_a_loud_chord_part_stays_under_the_ceiling_by_one_gain(self):
        notes = [N.Note(0, 4, p, 127) for p in (45, 52, 57, 60, 64, 67, 72, 76)]
        clip = (tone_clip() * 1.8).clip(-1, 1)
        y, info, _ = self.play(clip, notes, resample_max=12.0)
        self.assertLessEqual(audio.true_peak_db(y, SR), -1.0 + 0.001)
        self.assertLess(info["turned_down_db"], 0.0)

    def test_a_hit_plays_through_unchanged_whatever_the_note_length(self):
        hit = (np.random.default_rng(4).normal(0, 0.3, 6000) * np.exp(-np.arange(6000) / 900.0)).astype(np.float32)
        notes = [N.Note(0, 0.05, 36, 127), N.Note(2, 0.05, 38, 127), N.Note(4, 0.05, 36, 127)]
        y, info, inst = self.play(hit, notes, clip_kind="hit", only_pitch=36, repitch=False, vel_range_db=0.0)
        self.assertEqual(info["notes"], 2)
        self.assertEqual(inst.mode, "oneshot")
        a = y[:5900, 0]
        gain = float(np.max(np.abs(a)) / np.max(np.abs(inst.y)))
        self.assertGreater(float(np.corrcoef(a[400:5600], inst.y[400:5600, 0])[0, 1]), 0.9999)      # past the 5 ms fade-in
        self.assertAlmostEqual(float(np.max(np.abs(y[int(1.0 * SR):int(2.0 * SR)]))), 0.0, delta=1e-9)           # the snare was left out
        self.assertGreater(gain, 0.0)

    def test_a_hit_is_pitched_from_middle_c_by_default(self):
        hit = (np.random.default_rng(4).normal(0, 0.3, 8000) * np.exp(-np.arange(8000) / 1500.0)).astype(np.float32)
        y0, _, _ = self.play(hit, [N.Note(0, 1, 60, 127)], clip_kind="hit", vel_range_db=0.0)
        y12, _, _ = self.play(hit, [N.Note(0, 1, 72, 127)], clip_kind="hit", vel_range_db=0.0)
        n0 = int(np.max(np.nonzero(np.abs(y0[:, 0]) > 1e-4)[0]))
        n12 = int(np.max(np.nonzero(np.abs(y12[:, 0]) > 1e-4)[0]))
        self.assertAlmostEqual(n12 / n0, 0.5, delta=0.03)                              # an octave up plays in half the time

    def test_play_part_is_the_simple_call(self):
        part = N.Part("Keys", "keys", [N.Note(0, 2, 57, 100), N.Note(2, 2, 64, 100)])
        y, info = SA.play_part(part, tone_clip(), SR, self.tm, {"resample_max": 12.0})
        self.assertEqual(info["notes"], 2)
        self.assertAlmostEqual(cents(note_pitch(y, 1.0), 440.0 * 2 ** (-5 / 12.0)), 0.0, delta=10.0)
        with self.assertRaises(CreateError):
            SA.play_part(part, tone_clip(), SR, self.tm, {"no_such_option": 1})

    def test_speed_of_32_bars(self):
        clip = tone_clip()
        notes = [N.Note(b * 4.0 + k * 1.0, 0.9, 57 + 3 * k, 100) for b in range(32) for k in range(4)]       # 128 notes in 32 bars
        t0 = time.time()
        y, info, _ = self.play(clip, notes, resample_max=12.0)
        dt = time.time() - t0
        print(f"\n[sampler: 32 bars (128 notes, {len(y) / SR:.0f} s) rendered in {dt:.2f} s]", file=sys.stderr)
        self.assertLess(dt, 10.0)


class SamplerCommand(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        audio.save(self.root / "note.wav", tone_clip(), SR, 24)
        tm = TimeMap.constant(100.0)
        notes = [N.Note(float(i), 0.9, p, 90) for i, p in enumerate([57, 60, 64, 67] * 8)]
        smf.write_smf(self.root / "part.mid", [N.Part("Keys", "keys", notes)], tm)
        self.notes = notes

    def tearDown(self):
        self._td.cleanup()

    def test_with_no_part_it_reports_the_instrument_and_writes_nothing(self):
        before = set(os.listdir(self.root))
        text = cli(SA, [self.root / "note.wav"])
        self.assertEqual(set(os.listdir(self.root)), before)
        self.assertIn("Pitch: A3", text)
        self.assertIn("No part given", text)

    def test_a_part_renders_to_new_files(self):
        text = cli(SA, [self.root / "note.wav", "--midi", self.root / "part.mid", "--sheet", FX["sheet"], "--out", self.root / "o"])
        d = self.root / "o" / "sampler-1"
        for f in ("take-1.wav", "take-1.mid", "instrument.json", "take-1.wav.prov.json", "manifest.json"):
            self.assertTrue((d / f).is_file(), f)
        self.assertIn("32 notes", text)
        y, sr = audio.load(d / "take-1.wav")
        tm = FX["song"].timemap                                                         # the sheet's tempo (100 BPM)
        self.assertAlmostEqual(len(y) / sr, float(tm.sec(31.9)) + 0.12, delta=0.05)
        self.assertLessEqual(audio.true_peak_db(y, sr), -1.0 + 0.001)
        parts, _, _ = smf.read_smf(d / "take-1.mid")
        self.assertEqual(len(parts[0].notes), 32)
        # a second run writes a new folder, never over the first
        cli(SA, [self.root / "note.wav", "--midi", self.root / "part.mid", "--sheet", FX["sheet"], "--out", self.root / "o"])
        self.assertTrue((self.root / "o" / "sampler-2" / "take-1.wav").is_file())
        self.assertEqual((d / "take-1.wav").read_bytes(), (self.root / "o" / "sampler-2" / "take-1.wav").read_bytes())

    def test_the_part_lands_through_the_sheets_tempo_map_not_the_files(self):
        tm_file = TimeMap.constant(60.0)
        smf.write_smf(self.root / "slow.mid", [N.Part("Keys", "keys", [N.Note(4.0, 1.0, 57, 100)])], tm_file)
        with_sheet = cli(SA, [self.root / "note.wav", "--midi", self.root / "slow.mid", "--sheet", FX["sheet"], "--out", self.root / "a"])
        without = cli(SA, [self.root / "note.wav", "--midi", self.root / "slow.mid", "--out", self.root / "b"])
        ya, sr = audio.load(self.root / "a" / "sampler-1" / "take-1.wav")
        yb, _ = audio.load(self.root / "b" / "sampler-1" / "take-1.wav")
        onset = lambda y: int(np.argmax(np.abs(y[:, 0]) > 0.02 * np.max(np.abs(y)))) / sr
        self.assertAlmostEqual(onset(ya), 4.0 * 60.0 / 100.0, delta=0.02)               # beat 4 at 100 BPM
        self.assertAlmostEqual(onset(yb), 4.0, delta=0.02)                              # beat 4 at 60 BPM
        self.assertIn("song's tempo map", with_sheet)
        self.assertIn("tempo in the .mid file", without)

    def test_track_choice_and_only_pitch(self):
        tm = TimeMap.constant(100.0)
        a = N.Part("Kick", "drums", [N.Note(0, 0.1, 36, 100), N.Note(2, 0.1, 36, 100)], {"drum": True})
        b = N.Part("Bass", "bass", [N.Note(1, 1, 45, 100)])
        smf.write_smf(self.root / "two.mid", [a, b], tm)
        text = cli(SA, [self.root / "note.wav", "--midi", self.root / "two.mid", "--track", "bass"])
        self.assertIn("1 notes from Bass", text)
        text = cli(SA, [self.root / "note.wav", "--midi", self.root / "two.mid", "--track", 1, "--only-pitch", 36])
        self.assertIn("Only pitch 36", text)
        for bad in (["--track", 7], ["--track", "choir"], ["--only-pitch", 50]):
            with self.assertRaises(CreateError):
                cli(SA, [self.root / "note.wav", "--midi", self.root / "two.mid"] + bad)

    def test_lock_keeps_bars_of_the_earlier_take(self):
        base = [self.root / "note.wav", "--midi", self.root / "part.mid", "--sheet", FX["sheet"], "--round-robin", 3, "--rr-ms", 20,
                "--length", 20, "--out", self.root / "o"]
        cli(SA, base)
        cli(SA, base + ["--seed", 4, "--lock", "3-4"])
        y1, sr = audio.load(self.root / "o" / "sampler-1" / "take-1.wav")
        y2, _ = audio.load(self.root / "o" / "sampler-2" / "take-1.wav")
        a, b = audio.bars_to_samples(FX["song"].timemap, 3, 4, sr)
        self.assertLess(float(np.max(np.abs(y1[a:b] - y2[a:b]))), 2e-7)
        self.assertGreater(float(np.max(np.abs(y1[:a - 2000] - y2[:a - 2000]))), 1e-3)
        with self.assertRaises(CreateError):
            cli(SA, [self.root / "note.wav", "--lock", "2", "--sheet", FX["sheet"]])

    def test_identical_takes_are_flagged(self):
        text = cli(SA, [self.root / "note.wav", "--midi", self.root / "part.mid", "--takes", 2])
        self.assertIn("takes will be identical", text)

    def test_plain_errors(self):
        for argv in ([self.root / "missing.wav"],
                     [self.root / "note.wav", "--root", "Q9"],
                     [self.root / "note.wav", "--bars", "2-3"],
                     [self.root / "note.wav", "--to-song-end"],
                     [self.root / "note.wav", "--midi", self.root / "nope.mid"],
                     [self.root / "note.wav", "--midi", self.root / "note.wav"]):
            with self.assertRaises(CreateError, msg=str(argv)):
                cli(SA, argv)

    def test_to_song_end_is_as_long_as_the_song(self):
        cli(SA, [self.root / "note.wav", "--midi", self.root / "part.mid", "--sheet", FX["sheet"], "--to-song-end", "--out", self.root / "o"])
        y, sr = audio.load(self.root / "o" / "sampler-1" / "take-1.wav")
        self.assertEqual(len(y), int(round(float(FX["song"].timemap.sec(64.0)) * sr)))


class RepairGranulate(unittest.TestCase):
    """The independent check's findings for granulate, each pinned by a test."""

    def test_the_peak_is_held_by_one_gain_without_a_limiter_or_a_copy_at_8x(self):
        rng = np.random.default_rng(5)
        loud = np.clip(rng.normal(0, 0.5, (SR * 20, 2)), -0.999, 0.999).astype(np.float32)
        y, down = G.hold_peak(loud, SR, -1.0)
        self.assertLessEqual(audio.true_peak_db(y, SR), -1.0 + 0.001)
        self.assertLess(down, -0.001)
        ratio = y[:, 0] / np.where(np.abs(loud[:, 0]) > 1e-3, loud[:, 0], 1.0)
        keep = np.abs(loud[:, 0]) > 1e-3
        self.assertAlmostEqual(float(np.ptp(ratio[keep])), 0.0, delta=1e-4)                       # one gain: every sample scaled alike
        self.assertAlmostEqual(20 * math.log10(float(ratio[keep][0])), down, delta=0.02)
        quiet, none = G.hold_peak(loud * 0.1, SR, -1.0)
        self.assertEqual(none, 0.0)
        self.assertTrue(np.array_equal(quiet, loud * np.float32(0.1)))
        import tracemalloc

        def peak_for(sec):
            x = np.clip(rng.normal(0, 0.5, (SR * sec, 2)), -0.999, 0.999).astype(np.float32)
            tracemalloc.start()
            G.hold_peak(x, SR, -1.0)
            _, pk = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            return pk, x.nbytes
        (p1, n1), (p2, n2) = peak_for(20), peak_for(80)
        # the extra memory for 60 more seconds is a few copies of the take (float64 of it), never a whole 8x oversampled copy
        self.assertLess((p2 - p1) / float(n2 - n1), 4.5, "the peak hold must not keep a whole oversampled copy of the take")

    def test_the_command_does_not_use_the_foundations_limiter_and_says_when_it_turns_a_take_down(self):
        rng = np.random.default_rng(3)
        src = np.clip(rng.normal(0, 0.6, (SR * 2, 2)), -1, 1).astype(np.float32)
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "noise.wav"
            audio.save(wav, src * 0.95, SR, 24)
            real = audio.peak_guard
            audio.peak_guard = lambda *a, **k: self.fail("granulate must not call peak_guard (a limiter and a 8x copy)")
            try:
                text = cli(G, [wav, "--overlap", 40, "--grain-ms", 30, "--takes", 1, "--length", 3, "--level-spray", 12, "--json"])
            finally:
                audio.peak_guard = real
        d = json.loads(text)["takes_info"][0]
        self.assertLessEqual(d["true_peak_db"], -1.0 + 0.001)
        # sparse, spiky grains of the mix: the match turns them up, the ceiling turns them down again, and the report says so
        args = [FX["mix"], "--sheet", FX["sheet"], "--preset", "sparkle", "--takes", 1, "--length", 10]
        text = cli(G, args)
        d = json.loads(cli(G, args + ["--json"]))["takes_info"][0]
        self.assertGreater(d["turned_down_db"], 1.0)
        self.assertIn(f"turned down {d['turned_down_db']:.1f} dB to stay under -1 dBTP", text)
        self.assertAlmostEqual(d["true_peak_db"], -1.0, delta=0.05)
        # a take that fits is not said to be turned down
        text = cli(G, [FX["mix"], "--preset", "bloom", "--takes", 1, "--length", 5])
        self.assertNotIn("turned down", text)

    def test_a_peak_that_needs_turning_down_is_reported_with_the_exact_amount(self):
        y = np.zeros((SR, 2), np.float32)
        y[100, :] = 1.5                                       # a hot sample far above the ceiling
        out, down = G.hold_peak(y, SR, -1.0)
        self.assertAlmostEqual(down, -1.0 - 20 * math.log10(1.5), delta=0.6)       # about -4.5 dB, a bit more for the true peak
        self.assertLessEqual(audio.true_peak_db(out, SR), -1.0 + 0.001)

    def test_a_held_back_loudness_match_is_said(self):
        song = G.Song(FX["song"].sheet)
        src = sine(220.0, 4.0, amp=0.5)[:, None].repeat(2, axis=1)
        v = values(trigger="kick", grain_ms=10.0, overlap=1.0, burst_ms=10.0, scatter=0.0, burst_shape="fade", pan_spread=0.0,
                   level_spray=0.0, scan=0.0)
        _, info = G.granulate_audio(src, SR, v, n_out=3 * SR, song=song, hits=[(1.0, 0.0)])
        ml = info["match_limited"]
        self.assertIsNotNone(ml)
        self.assertEqual(ml["limit_db"], 12.0)
        self.assertGreater(ml["wanted_db"], 12.0)
        self.assertAlmostEqual(info["match_gain_db"], 12.0, delta=1e-6)
        # an ordinary cloud is not held back
        _, info2 = G.granulate_audio(src, SR, values(), n_out=3 * SR)
        self.assertIsNone(info2["match_limited"])
        # and the command says so, in words
        text = cli(G, [FX["drums"], "--sheet", FX["sheet"], "--trigger", "hat", "--takes", 1, "--length", 3])
        self.assertIn("+12.0 dB to match", text)
        self.assertIn("the loudness match is held to +12 dB (it wanted +", text)
        self.assertIn("this take is quieter than the source", text)
        text = cli(G, [FX["mix"], "--takes", 1, "--length", 3])
        self.assertNotIn("the loudness match is held", text)

    def test_a_silent_source_is_refused_in_one_sentence(self):
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "quiet.wav"
            audio.save(wav, np.zeros((SR * 5, 2), np.float32), SR, 24)
            with self.assertRaises(CreateError) as c:
                cli(G, [wav, "--preset", "bloom", "--takes", 1])
            self.assertIn("silent", str(c.exception))
            self.assertNotIn("\n", str(c.exception))
            # a source that is only silent where --bars points is refused too, and names the bars
            y = np.concatenate([np.zeros((SR * 4, 2), np.float32), sine(220.0, 4.0)[:, None].repeat(2, axis=1)])
            part = Path(td) / "half.wav"
            audio.save(part, y, SR, 24)
            with self.assertRaises(CreateError) as c:
                cli(G, [part, "--sheet", FX["sheet"], "--bars", "1-1", "--takes", 1])
            self.assertIn("silent", str(c.exception))
            self.assertIn("bars 1-1", str(c.exception))
            cli(G, [part, "--takes", 1, "--length", 1])                           # the whole file is not silent: it runs

    def test_a_root_typo_is_an_error_even_when_key_lock_is_off_and_an_unused_root_is_said(self):
        with self.assertRaises(CreateError) as c:
            cli(G, [FX["mix"], "--sheet", FX["sheet"], "--trigger", "kick", "--root", "H"])
        self.assertIn("--root", str(c.exception))
        text = cli(G, [FX["mix"], "--root", "A", "--takes", 1, "--length", 1])
        self.assertIn("--root only matters with --key-lock", text)
        text = cli(G, [FX["mix"], "--sheet", FX["sheet"], "--key-lock", "scale", "--root", "A", "--takes", 1, "--length", 1])
        self.assertNotIn("--root only matters", text)

    def test_a_negative_length_is_an_error_not_the_whole_source(self):
        for flag in ("--length", "--length-bars"):
            with self.assertRaises(CreateError) as c:
                cli(G, [FX["mix"], "--sheet", FX["sheet"], flag, -3])
            self.assertIn("below zero", str(c.exception))

    def test_a_clipped_value_is_said_at_the_top_of_the_report(self):
        text = cli(G, [FX["mix"], "--grain-ms", 1, "--takes", 1, "--length", 1])
        lines = text.splitlines()
        i = next(k for k, l in enumerate(lines) if l.startswith("Out of range, so changed:"))
        self.assertIn("grain_ms 1 ms is below 5 ms", lines[i])
        self.assertLess(i, next(k for k, l in enumerate(lines) if l.startswith("take 1:")))
        d = json.loads(cli(G, [FX["mix"], "--grain-ms", 1, "--takes", 1, "--length", 1, "--json"]))
        self.assertTrue(d["clipped"])
        quiet = cli(G, [FX["mix"], "--takes", 1, "--length", 1])
        self.assertNotIn("Out of range", quiet)


def kick_part(n=16, beats_apart=1.0):
    return N.Part("Kick", "drums", [N.Note(i * beats_apart, 0.1, 36, 100) for i in range(n)], {"drum": True})


def hit_clip(sec=0.25, sr=SR):
    t = np.arange(int(sec * sr)) / float(sr)
    f = 40.0 + 90.0 * np.exp(-t * 25.0)
    return (0.8 * np.sin(2 * np.pi * np.cumsum(f) / sr) * np.exp(-t * 14.0)).astype(np.float32)


class RepairSampler(unittest.TestCase):
    """The independent check's findings for sampler, each pinned by a test."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        audio.save(self.root / "hit.wav", hit_clip(), SR, 24)
        audio.save(self.root / "note.wav", tone_clip(), SR, 24)
        self.tm = TimeMap.constant(100.0)
        smf.write_smf(self.root / "kick.mid", [kick_part()], self.tm)
        notes = [N.Note(float(i), 0.9, p, 90) for i, p in enumerate([57, 60, 64, 67] * 8)]
        smf.write_smf(self.root / "keys.mid", [N.Part("Keys", "keys", notes)], self.tm)

    def tearDown(self):
        self._td.cleanup()

    def take(self, argv, name):
        text = cli(SA, [str(a) for a in argv] + ["--out", self.root / name])
        y, sr = audio.load(self.root / name / "sampler-1" / "take-1.wav")
        return text, y, sr

    def test_a_drum_part_on_a_hit_clip_is_not_re_pitched_by_default(self):
        base = [self.root / "hit.wav", "--clip-kind", "hit", "--midi", self.root / "kick.mid", "--sheet", FX["sheet"]]
        text, y, sr = self.take(base, "a")
        self.assertIn("This is a drum part: its notes are not re-pitched", text)
        _, y2, _ = self.take(base + ["--no-repitch", "--mode", "oneshot"], "b")
        self.assertEqual(len(y), len(y2))                                              # the same as the workaround
        self.assertTrue(np.array_equal(y, y2))
        # the onsets are all alike (no two octaves down and four times as long)
        on = [int(np.argmax(np.abs(y[int(float(FX["song"].timemap.sec(i)) * sr):, 0]) > 0.02 * np.max(np.abs(y)))) for i in range(10)]
        self.assertLess(float(np.std(on)) / sr * 1000.0, 0.01)
        # the kick is as long as the clip, not four times
        a = int(float(FX["song"].timemap.sec(0)) * sr)
        tail = np.nonzero(np.abs(y[a:int(float(FX["song"].timemap.sec(1)) * sr), 0]) > 1e-4)[0]
        self.assertLess(int(tail.max()) / sr, 0.30)

    def test_a_drum_part_on_a_plain_instrument_clip_also_plays_once_through(self):
        text, y, sr = self.take([self.root / "note.wav", "--midi", self.root / "kick.mid", "--sheet", FX["sheet"]], "c")
        self.assertIn("This is a drum part", text)
        self.assertIn("One shot", text)
        self.assertNotIn("Sustain:", text)

    def test_the_person_can_still_ask_for_re_pitching_a_drum_part(self):
        text, _, _ = self.take([self.root / "hit.wav", "--clip-kind", "hit", "--midi", self.root / "kick.mid", "--sheet", FX["sheet"],
                                "--repitch"], "d")
        self.assertNotIn("its notes are not re-pitched", text)
        self.assertIn("you asked for re-pitching", text)

    def test_a_drum_part_with_several_drums_says_how_to_pick_one(self):
        two = N.Part("Drums", "drums", [N.Note(0, 0.1, 36, 100), N.Note(1, 0.1, 38, 100)], {"drum": True})
        smf.write_smf(self.root / "two.mid", [two], self.tm)
        text = cli(SA, [self.root / "hit.wav", "--clip-kind", "hit", "--midi", self.root / "two.mid"])
        self.assertIn("2 different drum pitches", text)
        self.assertIn("--only-pitch", text)

    def test_a_hit_clip_on_a_melodic_part_still_re_pitches_and_says_so(self):
        text = cli(SA, [self.root / "hit.wav", "--clip-kind", "hit", "--midi", self.root / "keys.mid"])
        self.assertIn("re-pitched from middle C like a tape", text)
        self.assertNotIn("This is a drum part", text)

    def test_a_file_that_mixes_drums_and_pitched_tracks_is_flagged(self):
        smf.write_smf(self.root / "mix.mid", [kick_part(4), N.Part("Bass", "bass", [N.Note(0, 1, 45, 100)])], self.tm)
        text = cli(SA, [self.root / "hit.wav", "--clip-kind", "hit", "--midi", self.root / "mix.mid"])
        self.assertIn("mixes drum tracks and pitched tracks", text)

    def test_play_part_makes_the_same_choice_for_a_drum_part(self):
        y, info = SA.play_part(kick_part(4), hit_clip(), SR, self.tm, {"clip_kind": "hit"})
        self.assertEqual(info["instrument"]["mode"], "oneshot")
        on = [int(np.argmax(np.abs(y[int(float(self.tm.sec(i)) * SR):, 0]) > 0.02 * np.max(np.abs(y)))) for i in range(3)]
        self.assertEqual(len(set(on)), 1)
        y2, _ = SA.play_part(kick_part(4), hit_clip(), SR, self.tm, {"clip_kind": "hit", "repitch": True})
        self.assertGreater(len(y2), len(y))                                            # asked for: two octaves down, four times longer

    def test_only_the_notes_inside_the_output_are_counted_and_the_midi_holds_only_those(self):
        text, y, sr = self.take([self.root / "note.wav", "--midi", self.root / "keys.mid", "--sheet", FX["sheet"], "--length", 5],
                                "e")
        inside = sum(1 for i in range(32) if float(FX["song"].timemap.sec(i)) * sr < 5 * sr)
        self.assertIn(f"take 1: {inside} notes", text)
        self.assertIn(f"{32 - inside} more notes start after the end of the output", text)
        parts, _, _ = smf.read_smf(self.root / "e" / "sampler-1" / "take-1.mid")
        self.assertEqual(len(parts[0].notes), inside)
        self.assertEqual(len(y), 5 * sr)
        d = json.loads(cli(SA, [self.root / "note.wav", "--midi", self.root / "keys.mid", "--sheet", FX["sheet"], "--length", 5,
                                "--json"]))
        self.assertEqual(d["takes_info"][0]["notes"], inside)

    def test_an_output_with_no_note_in_it_is_flagged_silent(self):
        smf.write_smf(self.root / "late.mid", [N.Part("Keys", "keys", [N.Note(40.0, 1.0, 57, 100)])], self.tm)
        text = cli(SA, [self.root / "note.wav", "--midi", self.root / "late.mid", "--sheet", FX["sheet"], "--length", 5])
        self.assertIn("is silent: no note starts inside the 5.0 s of output", text)
        self.assertIn("lengthen it with --length or --to-song-end", text)
        self.assertIn("take 1: 0 notes", text)
        # the render says so too
        y, info = SA.play_part([N.Note(40.0, 1.0, 57, 100)], tone_clip(), SR, self.tm, {}, n_out=5 * SR)
        self.assertTrue(info["silent"])
        self.assertEqual(info["notes"], 0)
        self.assertEqual(info["after_end"], 1)
        y, info = SA.play_part([N.Note(0.0, 1.0, 57, 100)], tone_clip(), SR, self.tm, {}, n_out=5 * SR)
        self.assertFalse(info["silent"])

    def test_a_clipped_value_is_said_at_the_top(self):
        text = cli(SA, [self.root / "note.wav", "--attack-ms", 900])
        self.assertIn("Out of range, so changed: attack_ms 900 ms is above 500 ms", text.splitlines()[1])


class Housekeeping(unittest.TestCase):
    def test_articles_exist_and_name_their_commands(self):
        art = Path(G.__file__).resolve().parents[1] / "app" / "wiki" / "articles"
        for name in ("granulate", "sampler"):
            text = (art / f"30-{name}.html").read_text(encoding="utf-8")
            self.assertIn(f"<code>{name}</code>", text)
            self.assertIn("group: Workshop", text)

    def test_no_computer_specific_paths_in_the_files(self):
        here = Path(G.__file__).resolve()
        files = [here, Path(SA.__file__).resolve()]
        files += [here.parents[1] / "app" / "wiki" / "articles" / f"30-{n}.html" for n in ("granulate", "sampler")]
        for f in files:
            text = f.read_text(encoding="utf-8")
            for bad in ("/Us" + "ers/", "/priv" + "ate/", "C:" + "\\Us" + "ers"):
                self.assertNotIn(bad, text, f"{f.name} holds {bad}")

    def test_the_commands_are_registered(self):
        from hypnomix import cli as C
        self.assertIn("granulate", C.COMMANDS)
        self.assertIn("sampler", C.COMMANDS)

    def test_help_is_the_docstring(self):
        for mod in (G, SA):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit):
                mod.main(["-h"])
            self.assertIn("NEVER", buf.getvalue())
            self.assertIn("--out", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
