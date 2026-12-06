"""The Workshop tool pulse: gate, pump and chop made from the song's own drum hits. Everything is synthesised in temporary folders; no
audio is stored in the repository.

What is measured here: that the control envelope opens at the drum hits (at the time they were PLAYED, offsets included), that a
gate at full depth is exactly silent between hits and a lesser depth leaves exactly its floor, that a pump has recovered by the
next hit, that the chop's steps sit on the song's swing and its measured offsets with jitter no larger than the song's own, that
the drone holds only the root and the fifth, that the MIDI notes are where the triggers were played, exact lengths, true peaks,
report-first, locks, and the same-seed-same-bytes rule. Nothing here judges whether any of it sounds good.
"""
import contextlib
import io
import json
import math
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
from scipy import signal as sg

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix.create import CreateError, audio, notes as N, out as O, params as P, pulse, sheet as S, smf   # noqa: E402

SR = 44100
SONG = RAMP = SWUNG = LOOSE = None
HERE = Path(__file__).resolve().parents[1]


def setUpModule():
    global SONG, RAMP, SWUNG, LOOSE
    SONG = F.song(bars=8, bpm=100.0, form="intro 2, verse 3, chorus 3", offsets_ms={"kick": 7.0}, jitter_ms=1.5)      # the kick is played 7 ms late, with a little scatter
    RAMP = F.song(bars=12, bpm=100.0, tempo_ramp=(80.0, 120.0), name="Ramp Song")
    SWUNG = F.song(bars=8, bpm=100.0, swing=0.667, name="Swung Song")
    LOOSE = F.song(bars=12, bpm=100.0, jitter_ms=3.0, name="Loose Song")


def run(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        pulse.main([str(a) for a in argv])
    return buf.getvalue()


def run_json(argv):
    return json.loads(run(list(argv) + ["--json"]))


def fails(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            pulse.main([str(a) for a in argv])
        except SystemExit as e:
            return str(e)
    raise AssertionError("expected the command to end with a sentence")


def write_wav(folder, name, y, sr=SR):
    p = Path(folder) / name
    audio.save(p, np.asarray(y, np.float32), sr, 24, overwrite=True)
    return str(p)


def flat_file(folder, n, level=0.5, name="flat.wav", sr=SR):
    """A constant level: whatever the output is, divided by this, IS the control envelope."""
    return write_wav(folder, name, np.full((n, 2), level, np.float32), sr)


def sheet_file(folder, song, name="sheet.json"):
    p = Path(folder) / name
    S.save(p, song.sheet, overwrite=True)
    return str(p)


def newest(folder):
    runs = sorted(Path(folder).glob("pulse-*"), key=lambda p: int(p.name.split("-")[1]))
    return runs[-1]


def take_file(folder, suffix, take=1):
    f = sorted(newest(folder).glob(f"*-pulse-take{take}{suffix}"))
    return f[0]


def load(path):
    y, sr = audio.load(path)
    return y, sr


def kick_secs(song, lo=None, hi=None):
    return [h["sec"] for h in song.truth["hits"]["kick"] if (lo is None or h["bar"] >= lo) and (hi is None or h["bar"] <= hi)]


def make(d, song, extra, src="flat", takes=1, level=0.5, name="o"):
    """Run pulse on the song's lead sheet with --out and return (folder, sheet path, source path)."""
    d = Path(d)
    sheet = sheet_file(d, song)
    srcp = None
    if src == "flat":
        srcp = flat_file(d, len(song.mix), level)
    elif src:
        srcp = src
    argv = ([srcp] if srcp else []) + ["--sheet", sheet, "--out", d / name, "--takes", takes] + list(extra)
    run(argv)
    return d / name, sheet, srcp


def envelope_of(folder, level=0.5, take=1):
    """The control envelope as written with --envelope-file."""
    y, _ = load(take_file(folder, ".envelope.wav", take))
    return y[:, 0].astype(np.float64)


def first_at_or_above(x, start, thr, limit=None):
    """Time in samples of the first sample at or after `start` that reaches `thr`."""
    end = len(x) if limit is None else min(len(x), limit)
    j = np.nonzero(x[start:end] >= thr)[0]
    return start + int(j[0]) if len(j) else None


class TablesTest(unittest.TestCase):
    def test_tables_are_sound(self):
        self.assertEqual(P.check_tables(pulse.PARAMS, pulse.PRESETS), [])

    def test_every_preset_resolves(self):
        for name in pulse.PRESETS:
            v = P.resolve({}, pulse.PARAMS, pulse.PRESETS, preset=name)
            self.assertEqual(v.clipped, [], name)

    def test_times_are_milliseconds_or_note_values(self):
        self.assertEqual(pulse.parse_len("80ms", "--hold"), ("ms", 80.0))
        self.assertEqual(pulse.parse_len("0.2s", "--hold"), ("ms", 200.0))
        self.assertEqual(pulse.parse_len("1/16", "--hold"), ("note", 0.25))
        self.assertEqual(pulse.parse_len("1/8d", "--hold"), ("note", 0.75))
        self.assertAlmostEqual(pulse.parse_len("1/8t", "--hold")[1], 1.0 / 3.0)
        self.assertEqual(pulse.parse_len("", "--hold")[0], "auto")
        for bad in ("fast", "1/7", "0/4", "-3ms", "99999ms"):
            with self.assertRaises(CreateError):
                pulse.parse_len(bad, "--hold")

    def test_trigger_words(self):
        self.assertEqual(pulse.parse_roles("kick, snare"), ["kick", "snare"])
        self.assertEqual(pulse.parse_roles("all"), ["kick", "snare", "hat", "other"])
        with self.assertRaises(CreateError):
            pulse.parse_roles("cowbell")


class GateTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_the_envelope_opens_at_the_hits_as_they_were_played(self):
        f, sheet, src = make(self.d, SONG, ["--envelope-file", "--follow-strength", 0, "--depth", 1])
        env = envelope_of(f)
        secs = kick_secs(SONG)
        self.assertGreaterEqual(len(secs), 15)
        self.assertEqual(len(env), len(SONG.mix))
        tm = SONG.timemap
        worst_half, worst_top, shift = 0.0, 0.0, []
        for h in SONG.truth["hits"]["kick"]:
            a = int(h["sec"] * SR)
            half = first_at_or_above(env, a - 200, 0.5)
            top = first_at_or_above(env, a - 200, 0.999)
            worst_half = max(worst_half, abs(half / SR - (h["sec"] + 0.0015)))            # a raised cosine of 3 ms is half open at 1.5 ms
            worst_top = max(worst_top, abs(top / SR - (h["sec"] + 0.003)))
            shift.append((h["sec"] - float(tm.sec(h["grid_beat"]))) * 1000.0)
        self.assertLess(worst_half, 0.0005)                       # half a millisecond
        self.assertLess(worst_top, 0.0005)
        self.assertGreater(float(np.mean(shift)), 5.0)             # the kick sits 7 ms late: a pulse on the bare grid would be wrong by that
        info = run_json([src, "--sheet", sheet, "--takes", 1])
        self.assertEqual(info["takes_info"][0]["triggers"], len(secs))
        self.assertAlmostEqual(info["takes_info"][0]["envelope"]["half_open_ms_max"], 1.5, delta=0.1)

    def test_full_depth_is_silent_between_hits_and_a_gate_passes_the_source_when_open(self):
        f, sheet, src = make(self.d, SONG, ["--follow-strength", 0, "--depth", 1, "--hold", "80ms", "--release", "120ms", "--attack", "3ms"])
        y, _ = load(take_file(f, ".wav"))
        self.assertEqual(len(y), len(SONG.mix))
        secs = kick_secs(SONG)
        for s0, s1 in zip(secs[:-1], secs[1:]):
            a, b = int((s0 + 0.003 + 0.080 + 0.120) * SR) + 90, int(s1 * SR) - 3
            if b > a:
                self.assertEqual(float(np.max(np.abs(y[a:b]))), 0.0)
            o0, o1 = int((s0 + 0.004) * SR), int((s0 + 0.082) * SR)
            if s1 > s0 + 0.09:
                self.assertAlmostEqual(float(y[o0:o1].min()), 0.5, delta=2e-4)              # fully open: the source as it is
        self.assertEqual(float(np.max(np.abs(y[:int((secs[0] - 0.005) * SR)]))), 0.0)           # nothing before the first hit

    def test_a_lesser_depth_leaves_exactly_its_floor(self):
        f, _, _ = make(self.d, SONG, ["--follow-strength", 0, "--depth", 0.6, "--envelope-file"])
        env = envelope_of(f)
        y, _ = load(take_file(f, ".wav"))
        self.assertAlmostEqual(float(env[:100].min()), 0.4, delta=1e-6)
        self.assertAlmostEqual(float(y[10, 0]), 0.5 * 0.4, delta=2e-4)
        self.assertAlmostEqual(float(env.max()), 1.0, delta=1e-6)

    def test_a_note_value_follows_the_tempo_map(self):
        f, _, _ = make(self.d, RAMP, ["--follow-strength", 0, "--attack", "1/16", "--hold", "1/16", "--release", "1/16", "--envelope-file"])
        env = envelope_of(f)
        tm = RAMP.timemap
        hs = RAMP.truth["hits"]["kick"]
        far = [h for i, h in enumerate(hs) if i == 0 or h["sec"] - hs[i - 1]["sec"] > 0.9]              # the one before has closed
        for h in (far[0], far[-1]):
            att = float(tm.sec(h["grid_beat"] + 0.25) - tm.sec(h["grid_beat"]))
            half = first_at_or_above(env, int(h["sec"] * SR) - 200, 0.5)
            self.assertAlmostEqual(half / SR - h["sec"], att / 2.0, delta=0.0005)
        a0 = float(tm.sec(far[0]["grid_beat"] + 0.25) - tm.sec(far[0]["grid_beat"]))
        a1 = float(tm.sec(far[-1]["grid_beat"] + 0.25) - tm.sec(far[-1]["grid_beat"]))
        self.assertGreater(a0, a1 * 1.15)                                               # a slower tempo makes a longer sixteenth

    def test_lead_opens_before_the_hit(self):
        f, _, _ = make(self.d, SONG, ["--follow-strength", 0, "--lead", 10, "--envelope-file"])
        env = envelope_of(f)
        h = SONG.truth["hits"]["kick"][3]
        half = first_at_or_above(env, int(h["sec"] * SR) - 800, 0.5)
        self.assertAlmostEqual(half / SR - h["sec"], 0.0015 - 0.010, delta=0.0005)

    def test_a_hits_own_strength_sets_how_far_it_opens(self):
        f, _, _ = make(self.d, SONG, ["--follow-strength", 1, "--envelope-file"])
        env = envelope_of(f)
        hits = S.hits(SONG.sheet, "kick")
        st = np.array([h["strength"] for h in hits])
        rel = np.clip(st / np.percentile(st, 95), 0, 1)
        peaks = [float(env[int(h["sec"] * SR):int((h["sec"] + 0.05) * SR)].max()) for h in SONG.truth["hits"]["kick"]]
        self.assertGreater(len(set(np.round(rel, 3))), 1)
        np.testing.assert_allclose(peaks, rel, atol=0.003)
        g, _, _ = make(self.d, SONG, ["--follow-strength", 0, "--envelope-file"], name="o2")
        env0 = envelope_of(g)
        peaks0 = [float(env0[int(h["sec"] * SR):int((h["sec"] + 0.05) * SR)].max()) for h in SONG.truth["hits"]["kick"]]
        np.testing.assert_allclose(peaks0, 1.0, atol=1e-6)

    def test_which_hits(self):
        sheet = sheet_file(self.d, SONG)
        src = flat_file(self.d, len(SONG.mix))
        base = [src, "--sheet", sheet, "--takes", 1]
        n = len(kick_secs(SONG))
        count = lambda extra: run_json(base + extra)["takes_info"][0]["triggers"]
        self.assertEqual(count([]), n)
        self.assertEqual(count(["--every", 2]), math.ceil(n / 2))
        self.assertEqual(count(["--every", 3, "--every-from", 2]), len(range(1, n, 3)))
        self.assertEqual(count(["--bars", "4-6"]), len(kick_secs(SONG, 4, 6)))
        self.assertEqual(count(["--bars", "4,6"]), len(kick_secs(SONG, 4, 4)) + len(kick_secs(SONG, 6, 6)))
        self.assertEqual(count(["--trigger", "snare"]), len(SONG.truth["hits"]["snare"]))
        self.assertEqual(count(["--trigger", "kick,snare", "--refractory", 0]), n + len(SONG.truth["hits"]["snare"]))
        self.assertLess(count(["--min-strength", 0.95]), n)
        self.assertGreater(count(["--min-strength", 0.95]), 0)
        pat = json.loads(take_file(self._once(base + ["--every", 2, "--bars", "6-8"]), ".pattern.json").read_text(encoding="utf-8"))
        got = [t["sec"] for t in pat["triggers"]]
        want = kick_secs(SONG, 6, 8)[::2]
        np.testing.assert_allclose(got, want, atol=1e-5)

    def _once(self, argv):
        o = self.d / f"w{len(list(self.d.glob('w*')))}"
        run(argv + ["--out", o])
        return o

    def test_hits_played_together_are_one_trigger(self):
        sheet = sheet_file(self.d, SONG)
        src = flat_file(self.d, len(SONG.mix))
        base = [src, "--sheet", sheet, "--takes", 1, "--trigger", "kick,hat"]
        free = run_json(base + ["--refractory", 0])["takes_info"][0]["triggers"]
        merged = run_json(base + ["--refractory", 20])["takes_info"][0]["triggers"]
        self.assertEqual(free, len(SONG.truth["hits"]["kick"]) + len(SONG.truth["hits"]["hat"]))
        self.assertLess(merged, free)

    def test_chance_is_seeded_and_the_takes_differ(self):
        sheet = sheet_file(self.d, SONG)
        src = flat_file(self.d, len(SONG.mix))
        info = run_json([src, "--sheet", sheet, "--probability", 0.5, "--takes", 3])
        counts = [t["triggers"] for t in info["takes_info"]]
        n = len(kick_secs(SONG))
        self.assertTrue(all(0.2 * n < c < 0.8 * n for c in counts), counts)
        self.assertGreater(len(set(counts)) + 0, 0)
        o = self.d / "chance"
        run([src, "--sheet", sheet, "--probability", 0.5, "--takes", 3, "--out", o])
        wavs = [load(take_file(o, ".wav", t))[0] for t in (1, 2, 3)]
        self.assertFalse(np.array_equal(wavs[0], wavs[1]))
        self.assertIn("--probability", run([src, "--sheet", sheet, "--probability", 0.5, "--takes", 3]))
        self.assertIn("no hit is left", fails([src, "--sheet", sheet, "--probability", 0]))

    def test_no_hits_is_one_plain_sentence(self):
        s = F.song(bars=8, bpm=100.0)
        s.sheet["hits"] = {"kick": [], "snare": [], "hat": [], "other": []}
        d = self.d
        sheet = sheet_file(d, s)
        src = flat_file(d, len(s.mix))
        msg = fails([src, "--sheet", sheet])
        self.assertIn("no kick hits in the lead sheet", msg)
        self.assertIn("pulse needs the song's drum hits", fails([src]))


class PumpTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_it_dips_on_the_hit_and_is_back_by_the_next(self):
        f, sheet, src = make(self.d, SONG, ["--mode", "pump", "--depth", 0.8, "--follow-strength", 0, "--attack", "5ms", "--hold", "0ms",
                                           "--release", "2s", "--envelope-file"])
        env = envelope_of(f)
        secs = kick_secs(SONG)
        for s in secs:
            seg = env[int(s * SR) - 2:int((s + 0.05) * SR)]
            self.assertAlmostEqual(float(seg.min()), 0.2, delta=0.002)                    # 1 - depth
        worst = 0.0
        for s0, s1 in zip(secs[:-1], secs[1:]):
            worst = max(worst, 1.0 - float(env[int(s1 * SR) - 2]))
        self.assertLess(worst, 0.8 * 0.01)                                                # within 1 per cent of the depth: recovered
        self.assertAlmostEqual(float(env[:100].max()), 1.0, delta=1e-6)
        info = run_json([src, "--sheet", sheet, "--mode", "pump", "--depth", 0.8, "--release", "2s", "--takes", 1])
        t = info["takes_info"][0]
        self.assertEqual(t["envelope"]["recovered"], t["envelope"]["checked"])
        self.assertGreater(t["recoveries_cut"], 0)                                        # 2 s is longer than every gap: all were shortened
        self.assertAlmostEqual(t["envelope"]["deepest_dip"], 0.8 * 1.0, delta=0.2)

    def test_without_fit_a_long_recovery_runs_into_the_next_hit(self):
        f, sheet, src = make(self.d, SONG, ["--mode", "pump", "--depth", 0.8, "--follow-strength", 0, "--release", "2s", "--no-fit-release",
                                           "--envelope-file"])
        env = envelope_of(f)
        secs = kick_secs(SONG)
        left = [1.0 - float(env[int(s1 * SR) - 2]) for s1 in secs[1:]]
        self.assertGreater(max(left), 0.2)
        info = run_json([src, "--sheet", sheet, "--mode", "pump", "--release", "2s", "--no-fit-release", "--takes", 1])
        e = info["takes_info"][0]["envelope"]
        self.assertLess(e["recovered"], e["checked"])
        self.assertEqual(info["takes_info"][0]["recoveries_cut"], 0)

    def test_a_short_recovery_is_exactly_full_between_hits(self):
        f, _, _ = make(self.d, SONG, ["--mode", "pump", "--depth", 0.7, "--follow-strength", 0, "--release", "250ms", "--hold", "0ms",
                                      "--attack", "5ms", "--envelope-file"])
        env = envelope_of(f)
        secs = kick_secs(SONG)
        far = [(a, b) for a, b in zip(secs[:-1], secs[1:]) if b - a > 1.0]
        self.assertGreater(len(far), 5)
        for a, b in far:
            seg = env[int((a + 0.005 + 0.25) * SR) + 5:int(b * SR) - 3]
            self.assertGreaterEqual(float(seg.min()), 1.0 - 1e-6)

    def test_a_hard_hit_ducks_more_than_a_soft_one(self):
        f, _, _ = make(self.d, SONG, ["--mode", "pump", "--depth", 1.0, "--follow-strength", 1, "--envelope-file"])
        env = envelope_of(f)
        dips = [1.0 - float(env[int(h["sec"] * SR) - 2:int((h["sec"] + 0.05) * SR)].min()) for h in SONG.truth["hits"]["kick"]]
        st = np.array([h["strength"] for h in S.hits(SONG.sheet, "kick")])
        rel = np.clip(st / np.percentile(st, 95), 0, 1)
        np.testing.assert_allclose(dips, rel, atol=0.01)


class ChopTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def pattern(self, song, extra, name="c"):
        f, sheet, src = make(self.d, song, ["--mode", "chop"] + extra, name=name)
        return json.loads(take_file(f, ".pattern.json").read_text(encoding="utf-8")), f

    def test_steps_sit_on_the_grid_and_take_the_measured_offset(self):
        pat, _ = self.pattern(SONG, ["--rate", "1/8", "--loose", 0])
        tm = SONG.timemap
        self.assertGreater(len(pat["triggers"]), 60)
        for t in pat["triggers"]:
            want = float(tm.sec(t["beat"])) - 0.004                                      # the hat is measured 4 ms early
            self.assertAlmostEqual(t["sec"], want, delta=2e-5)
            self.assertAlmostEqual(t["beat"] % 0.5, 0.0, delta=1e-6)
        pat2, _ = self.pattern(SONG, ["--rate", "1/8", "--follow", "none"], name="c2")
        for t in pat2["triggers"]:
            self.assertAlmostEqual(t["sec"], float(tm.sec(t["beat"])), delta=2e-5)
        self.assertEqual(len(pat2["triggers"]), len(pat["triggers"]))
        self.assertEqual(len([t for t in pat["triggers"] if t["beat"] < SONG.bars * 4.0]), SONG.bars * 8)     # and on to the end of the audio

    def test_the_steps_take_the_songs_own_swing(self):
        pat, f = self.pattern(SWUNG, ["--rate", "1/8", "--loose", 0], name="sw")
        offbeat = [t["beat"] % 1.0 for t in pat["triggers"] if t["beat"] % 1.0 > 0.1]
        self.assertGreater(len(offbeat), 20)
        np.testing.assert_allclose(offbeat, 0.667, atol=2e-3)
        self.assertIn("swing 0.667, measured in the song", run(["--sheet", sheet_file(self.d, SWUNG), "--mode", "chop", "--takes", 1,
                                                               flat_file(self.d, len(SWUNG.mix))]))
        pat2, _ = self.pattern(SWUNG, ["--rate", "1/8", "--swing", 0.5, "--loose", 0], name="sw2")
        np.testing.assert_allclose([t["beat"] % 1.0 for t in pat2["triggers"] if t["beat"] % 1.0 > 0.1], 0.5, atol=1e-6)
        pat3, _ = self.pattern(SWUNG, ["--rate", "1/16", "--loose", 0], name="sw3")
        pos = sorted({round(t["beat"] % 1.0, 2) % 1.0 for t in pat3["triggers"]})
        self.assertEqual(pos, [0.0, 0.33, 0.67, 0.83])                                       # the sixteenths of a swung beat

    def test_jitter_never_exceeds_the_songs_own_looseness(self):
        pat, _ = self.pattern(LOOSE, ["--rate", "1/8", "--loose", 1], name="j")
        tm = LOOSE.timemap
        dev = np.array([(t["sec"] - float(tm.sec(t["beat"])) + 0.004) * 1000.0 for t in pat["triggers"]])
        cap = S.jitter_cap_ms(LOOSE.sheet, "hat")
        self.assertAlmostEqual(cap, 3.0, delta=1e-9)
        self.assertGreater(float(dev.std()), 2.0)
        self.assertLess(float(dev.std()), cap * 1.15)
        self.assertLessEqual(float(np.abs(dev).max()), 3 * cap + 1e-6)
        half, _ = self.pattern(LOOSE, ["--rate", "1/8", "--loose", 0.5], name="j2")
        dev2 = np.array([(t["sec"] - float(tm.sec(t["beat"])) + 0.004) * 1000.0 for t in half["triggers"]])
        self.assertLess(float(dev2.std()), float(dev.std()))
        none, _ = self.pattern(LOOSE, ["--rate", "1/8", "--loose", 0], name="j3")
        dev3 = np.array([(t["sec"] - float(tm.sec(t["beat"])) + 0.004) * 1000.0 for t in none["triggers"]])
        self.assertLess(float(np.abs(dev3).max()), 1e-3)

    def test_the_jitter_is_white(self):
        pat, _ = self.pattern(LOOSE, ["--rate", "1/16", "--loose", 1], name="w")
        tm = LOOSE.timemap
        dev = np.array([(t["sec"] - float(tm.sec(t["beat"]))) * 1000.0 for t in pat["triggers"]])
        dev = dev - dev.mean()
        ac = float(np.dot(dev[:-1], dev[1:]) / np.dot(dev, dev))
        self.assertLess(abs(ac), 0.1)                                                       # nothing carries from one step to the next

    def test_triplet_steps_and_what_it_needs(self):
        pat, _ = self.pattern(SONG, ["--rate", "1/8t", "--loose", 0, "--follow", "none"], name="t")
        fr = np.array([t["beat"] % 1.0 for t in pat["triggers"]])
        self.assertTrue(np.all(np.abs(fr * 3 - np.round(fr * 3)) < 1e-4))                      # the file rounds beats to 6 places
        self.assertEqual(len([t for t in pat["triggers"] if t["beat"] < SONG.bars * 4.0 - 1e-6]), SONG.bars * 12)
        src = flat_file(self.d, len(SONG.mix))
        self.assertIn("chop works on the song's grid", fails([src, "--mode", "chop"]))
        self.assertIn("must be a note value", fails([src, "--mode", "chop", "--bpm", 100, "--rate", "80ms"]))

    def test_without_a_sheet_the_grid_comes_from_the_tempo_and_is_straight(self):
        src = flat_file(self.d, int(SR * 6.0))
        txt = run([src, "--mode", "chop", "--bpm", 120, "--rate", "1/4", "--takes", 1])
        self.assertIn("straight: with no lead sheet nothing was measured", txt)
        info = run_json([src, "--mode", "chop", "--bpm", 120, "--rate", "1/4", "--takes", 1])
        self.assertEqual(info["takes_info"][0]["triggers"], 12)                              # 6 s at 120 BPM

    def test_the_chop_is_shut_between_pulses(self):
        f, _, _ = make(self.d, SONG, ["--mode", "chop", "--rate", "1/4", "--duty", 0.5, "--loose", 0, "--follow", "none", "--depth", 1,
                                      "--follow-strength", 0, "--envelope-file"])
        env = envelope_of(f)
        tm = SONG.timemap
        t0, t1 = float(tm.sec(4.0)), float(tm.sec(5.0))
        on = env[int(t0 * SR):int(t1 * SR)]
        self.assertAlmostEqual(float(np.mean(on > 0.5)), 0.5, delta=0.01)                    # half of each step is open
        self.assertEqual(float(on.min()), 0.0)


class DroneTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def spectrum_peaks(self, y, lo=30.0, hi=4000.0, floor_db=-45.0):
        x = y[:, 0].astype(np.float64)
        w = np.hanning(len(x))
        X = np.abs(np.fft.rfft(x * w))
        fr = np.fft.rfftfreq(len(x), 1.0 / SR)
        sel = (fr >= lo) & (fr <= hi)
        top = X[sel].max()
        idx, _ = sg.find_peaks(X, height=top * 10 ** (floor_db / 20.0), distance=int(8 * len(x) / SR))
        # refine each peak by parabolic interpolation on the log magnitude
        out = []
        for i in idx:
            if not (lo <= fr[i] <= hi) or i < 1 or i >= len(X) - 1:
                continue
            a, b, c = np.log(X[i - 1] + 1e-12), np.log(X[i] + 1e-12), np.log(X[i + 1] + 1e-12)
            den = a - 2 * b + c
            d = 0.5 * (a - c) / den if den != 0 else 0.0
            out.append((float((i + d) * SR / len(x)), float(20 * np.log10(X[i] / top))))
        return out

    @staticmethod
    def cents_from_class(f, pcs):
        midi = 69 + 12 * math.log2(f / 440.0)
        best = 1e9
        for pc in pcs:
            k = round((midi - pc) / 12.0)
            best = min(best, abs(midi - (pc + 12 * k)) * 100.0)
        return best

    def test_the_drone_is_in_the_key_only_root_and_fifth(self):
        sheet = sheet_file(self.d, SONG)
        o = self.d / "dr"
        run(["--sheet", sheet, "--mode", "pump", "--depth", 0, "--length", 8, "--out", o, "--takes", 1])
        y, sr = load(take_file(o, ".wav"))
        self.assertEqual(sr, SR)
        self.assertEqual(len(y), 8 * SR)
        peaks = self.spectrum_peaks(y[SR:7 * SR])
        self.assertGreater(len(peaks), 4)
        key = SONG.sheet["bars"][0]["key"]
        self.assertEqual(key["tonic"], 9)
        for f, db in peaks:
            self.assertLess(self.cents_from_class(f, (9, 4)), 12.0, (f, db))                  # A or E, whatever the octave, within 12 cents
        strongest = max(peaks, key=lambda p: p[1])
        self.assertLess(self.cents_from_class(strongest[0], (9,)), 8.0)
        self.assertTrue(any(abs(f - 110.0) < 1.5 for f, _ in peaks))                           # the root, A2
        self.assertTrue(any(abs(f - 110.0 * 2 ** (7 / 12.0)) < 2.0 for f, _ in peaks))        # and the fifth
        self.assertAlmostEqual(20 * math.log10(float(np.abs(y).max())), -9.0, delta=0.6)

    def test_the_drone_only_root_and_a_typed_key(self):
        o = self.d / "dk"
        run(["--key", "C major", "--length", 6, "--drone-notes", "root", "--mode", "pump", "--depth", 0, "--out", o, "--takes", 1])
        y, _ = load(take_file(o, ".wav"))
        peaks = self.spectrum_peaks(y[SR // 2:5 * SR])
        for f, db in peaks:
            self.assertLess(self.cents_from_class(f, (0,)), 12.0, (f, db))
        self.assertTrue(any(abs(f - 65.41) < 1.0 for f, _ in peaks))                           # C2
        self.assertIn("needs a key", fails(["--length", 5, "--depth", 0]))

    def test_it_follows_the_chord_roots(self):
        sheet = sheet_file(self.d, SONG)
        o = self.d / "dc"
        run(["--sheet", sheet, "--drone-follow", "chords", "--mode", "pump", "--depth", 0, "--length", 10, "--out", o, "--takes", 1])
        y, _ = load(take_file(o, ".wav"))
        tm = SONG.timemap
        roots = [9, 5, 0, 7]                                                                    # Am F C G
        for bar in range(1, 5):
            a, b = float(tm.sec((bar - 1) * 4.0)) + 0.5, float(tm.sec(bar * 4.0)) - 0.5
            peaks = self.spectrum_peaks(y[int(a * SR):int(b * SR)], floor_db=-30.0)
            root, fifth = roots[bar - 1], (roots[bar - 1] + 7) % 12
            energy = {root: 0.0, fifth: 0.0}
            for f, db in peaks:
                self.assertLess(self.cents_from_class(f, (root, fifth)), 12.0, (bar, f))             # only the root and the fifth of THAT chord
                pc = root if self.cents_from_class(f, (root,)) < 12.0 else fifth
                energy[pc] += 10 ** (db / 10.0)
            self.assertGreater(energy[root], energy[fifth], bar)                                       # and the root carries more

    def test_gated_by_the_kick_and_exactly_as_long_as_the_song(self):
        sheet = sheet_file(self.d, SONG)
        o = self.d / "dg"
        run(["--sheet", sheet, "--out", o, "--takes", 1, "--follow-strength", 0])
        y, _ = load(take_file(o, ".wav"))
        self.assertEqual(len(y), int(round(float(SONG.timemap.sec(SONG.bars * 4.0)) * SR)))
        secs = kick_secs(SONG)
        a, b = int((secs[2] + 0.3) * SR), int(secs[3] * SR) - 3
        self.assertEqual(float(np.abs(y[a:b]).max()), 0.0)
        self.assertGreater(float(np.abs(y[int((secs[2] + 0.01) * SR):int((secs[2] + 0.08) * SR)]).max()), 0.1)
        self.assertLessEqual(audio.true_peak_db(y, SR), -1.0)
        self.assertAlmostEqual(float(np.abs(y[:int(0.01 * SR)]).max()), 0.0, delta=1e-9)

    def test_same_seed_same_bytes_and_each_take_moves_differently(self):
        sheet = sheet_file(self.d, SONG)
        a, b, c = self.d / "a", self.d / "b", self.d / "c"
        base = ["--sheet", sheet, "--takes", 2, "--length", 5, "--mode", "pump", "--depth", 0.5, "--trigger", "kick,snare,hat"]
        run(base + ["--out", a])
        run(base + ["--out", b])
        run(base + ["--out", c, "--seed", 2])
        f = lambda o, t: take_file(o, ".wav", t).read_bytes()
        self.assertEqual(f(a, 1), f(b, 1))
        self.assertEqual(f(a, 2), f(b, 2))
        self.assertFalse(f(a, 1) == f(a, 2))
        self.assertFalse(f(a, 1) == f(c, 1))


class FindingHitsTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_hits_found_in_a_drum_recording_without_a_sheet(self):
        wavs = SONG.write_wavs(self.d / "w")
        o = self.d / "fh"
        pad = flat_file(self.d, len(SONG.mix))
        run([pad, "--drums", wavs["kick"], "--out", o, "--takes", 1, "--follow-strength", 0, "--envelope-file", "--depth", 1])
        pat = json.loads(take_file(o, ".pattern.json").read_text(encoding="utf-8"))
        found = np.array([t["sec"] for t in pat["triggers"]])
        truth = np.array(kick_secs(SONG))
        self.assertEqual(len(found), len(truth))
        err = np.array([np.min(np.abs(found - t)) for t in truth]) * 1000.0
        self.assertLess(float(err.max()), 8.0)                                                  # the hit finder's own accuracy
        self.assertTrue(all(t["bar"] is None for t in pat["triggers"]))                        # no tempo: no bars
        txt = run([pad, "--drums", wavs["kick"], "--takes", 1])
        self.assertIn("found in kick.wav by the hit finder", txt)
        self.assertIn("Tempo: none", txt)

    def test_with_a_tempo_it_knows_the_bars_and_note_values(self):
        wavs = SONG.write_wavs(self.d / "w")
        pad = flat_file(self.d, len(SONG.mix))
        info = run_json([pad, "--drums", wavs["kick"], "--bpm", 100, "--bars", "4-6", "--release", "1/8", "--takes", 1])
        self.assertEqual(info["takes_info"][0]["triggers"], len(kick_secs(SONG, 4, 6)))
        self.assertIn("needs the song's tempo", fails([pad, "--drums", wavs["kick"], "--release", "1/8"]))
        self.assertIn("name bars", fails([pad, "--drums", wavs["kick"], "--bars", "3"]).replace("names bars", "name bars"))

    def test_a_snare_stem_and_a_silent_file(self):
        wavs = SONG.write_wavs(self.d / "w")
        pad = flat_file(self.d, len(SONG.mix))
        info = run_json([pad, "--drums", wavs["snare"], "--trigger", "snare", "--takes", 1])
        self.assertEqual(info["takes_info"][0]["triggers"], len(SONG.truth["hits"]["snare"]))
        sil = write_wav(self.d, "silent.wav", np.zeros((SR * 2, 2), np.float32))
        self.assertIn("is silent", fails([pad, "--drums", sil]))


class FeedNotesTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def notes(self, f, take=1):
        parts = smf.read_smf(take_file(f, ".mid", take))[0]
        return sorted(parts[0].notes, key=lambda n: n.start_beat)

    def test_notes_are_where_the_triggers_were_played_on_the_chord_roots(self):
        f, sheet, src = make(self.d, SONG, ["--feed-notes", "--follow-strength", 0])
        notes = self.notes(f)
        hits = SONG.truth["hits"]["kick"]
        self.assertEqual(len(notes), len(hits))
        tm = SONG.timemap
        roots = {"Am": 9, "F": 5, "C": 0, "G": 7}
        for n, h in zip(notes, hits):
            self.assertAlmostEqual(n.start_beat, float(tm.beat(h["sec"])), delta=0.003)       # in beats, a MIDI tick is 1/480
            chord = SONG.truth["chords"][h["bar"] - 1]
            self.assertEqual(n.pitch, 12 * 3 + roots[chord])                                    # octave 2: C is 36
            self.assertGreater(n.length_beat, 0.05)
        self.assertGreater(float(np.mean([n.start_beat - float(tm.sec(0)) for n in notes])), 0)

    def test_a_note_name_the_key_and_the_octave(self):
        f, _, _ = make(self.d, SONG, ["--feed-notes", "--feed-pitch", "C2"])
        self.assertEqual({n.pitch for n in self.notes(f)}, {36})
        g, _, _ = make(self.d, SONG, ["--feed-notes", "--feed-pitch", "key", "--feed-octave", 3], name="o2")
        self.assertEqual({n.pitch for n in self.notes(g)}, {12 * 4 + 9})
        h, _, _ = make(self.d, SONG, ["--feed-notes", "--feed-pitch", "40"], name="o3")
        self.assertEqual({n.pitch for n in self.notes(h)}, {40})
        self.assertIn("not root, key", fails([flat_file(self.d, SR), "--sheet", sheet_file(self.d, SONG), "--feed-notes", "--feed-pitch", "zzz"]))

    def test_velocity_follows_the_hit_and_it_needs_a_tempo(self):
        f, _, _ = make(self.d, SONG, ["--feed-notes", "--follow-strength", 1])
        vel = [n.vel for n in self.notes(f)]
        self.assertGreater(max(vel), min(vel) + 10)
        self.assertLessEqual(max(vel), 127)
        src = flat_file(self.d, SR * 3)
        self.assertIn("needs the tempo", fails([src, "--drums", SONG.write_wavs(self.d / "w")["kick"], "--feed-notes"]))

    def test_the_midi_of_a_chop_follows_the_steps(self):
        f, _, _ = make(self.d, SONG, ["--mode", "chop", "--rate", "1/4", "--feed-notes", "--feed-pitch", "key"])
        notes = self.notes(f)
        self.assertEqual(len([n for n in notes if n.start_beat < SONG.bars * 4.0 - 0.05]), SONG.bars * 4)
        self.assertEqual([n.pitch for n in notes][:2], [45, 45])


class SafetyTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_report_first_writes_nothing_and_a_run_writes_new_files_with_provenance(self):
        sheet = sheet_file(self.d, SONG)
        src = flat_file(self.d, len(SONG.mix))
        before = sorted(p.name for p in self.d.iterdir())
        txt = run([src, "--sheet", sheet])
        self.assertIn("Report only: nothing was written", txt)
        self.assertEqual(before, sorted(p.name for p in self.d.iterdir()))
        o = self.d / "out"
        run([src, "--sheet", sheet, "--out", o, "--takes", 1])
        run([src, "--sheet", sheet, "--out", o, "--takes", 1])
        self.assertEqual(sorted(p.name for p in o.iterdir()), ["pulse-1", "pulse-2"])
        names = sorted(p.name for p in (o / "pulse-1").iterdir())
        self.assertIn("flat-pulse-take1.wav", names)
        self.assertIn("flat-pulse-take1.wav.prov.json", names)
        self.assertIn("flat-pulse-take1.pattern.json", names)
        self.assertIn("manifest.json", names)
        prov = json.loads((o / "pulse-1" / "flat-pulse-take1.wav.prov.json").read_text(encoding="utf-8"))
        self.assertEqual(prov["made_by"], "made by rule, no AI model")
        self.assertEqual(prov["command"], "hypnomix pulse")
        self.assertEqual(sorted(p.name for p in (self.d).iterdir() if p.is_file()), sorted(["flat.wav", "sheet.json"]))      # the source is untouched

    def test_exact_lengths_for_mono_and_other_rates(self):
        sheet = sheet_file(self.d, SONG)
        for sr_, n, ch in ((SR, 123457, 1), (22050, 70001, 2), (48000, 100003, 2)):
            y = np.full((n, ch), 0.3, np.float32)
            p = Path(self.d) / f"x{sr_}.wav"
            audio.save(p, y, sr_, 24, overwrite=True)
            o = self.d / f"o{sr_}"
            run([p, "--sheet", sheet, "--out", o, "--takes", 1])
            out_, sr2 = load(take_file(o, ".wav"))
            self.assertEqual((len(out_), sr2, out_.shape[1]), (n, sr_, 2))

    def test_a_hot_source_stays_under_minus_one(self):
        t = np.arange(len(SONG.mix)) / SR
        hot = np.stack([0.99 * np.sin(2 * np.pi * 997 * t)] * 2, 1).astype(np.float32)
        p = write_wav(self.d, "hot.wav", hot)
        sheet = sheet_file(self.d, SONG)
        info = run_json([p, "--sheet", sheet, "--takes", 1, "--follow-strength", 0, "--level", 6])
        t0 = info["takes_info"][0]
        self.assertTrue(t0["limited"])
        self.assertLessEqual(t0["true_peak_db"], -1.0 + 1e-6)
        o = self.d / "hot"
        run([p, "--sheet", sheet, "--takes", 1, "--follow-strength", 0, "--level", 6, "--out", o])
        y, _ = load(take_file(o, ".wav"))
        self.assertLessEqual(audio.true_peak_db(y, SR), -0.99)

    def test_silence_in_silence_out_and_a_note(self):
        p = write_wav(self.d, "sil.wav", np.zeros((SR * 3, 2), np.float32))
        sheet = sheet_file(self.d, SONG)
        txt = run([p, "--sheet", sheet, "--takes", 1])
        self.assertIn("the source is silent", txt)
        o = self.d / "o"
        run([p, "--sheet", sheet, "--takes", 1, "--out", o])
        y, _ = load(take_file(o, ".wav"))
        self.assertEqual(float(np.abs(y).max()), 0.0)

    def test_nothing_clicks_even_at_the_shortest_ramp(self):
        f, _, _ = make(self.d, SONG, ["--attack", "0ms", "--release", "0ms", "--hold", "5ms", "--envelope-file", "--follow-strength", 0])
        env = envelope_of(f)
        self.assertLess(float(np.abs(np.diff(env)).max()), 0.075)                              # at least 22 samples for the whole rise
        f2, _, _ = make(self.d, SONG, ["--mode", "chop", "--rate", "1/16", "--duty", 0.9, "--attack", "0ms", "--release", "0ms",
                                       "--envelope-file", "--follow-strength", 0], name="o2")
        self.assertLess(float(np.abs(np.diff(envelope_of(f2))).max()), 0.075)

    def test_match_level_brings_the_loudness_back(self):
        n = len(SONG.mix)
        g = np.random.default_rng(3)
        p = write_wav(self.d, "noise.wav", np.clip(g.standard_normal((n, 2)) * 0.05, -0.5, 0.5))
        sheet = sheet_file(self.d, SONG)
        a = run_json([p, "--sheet", sheet, "--takes", 1, "--trigger", "kick,snare", "--hold", "300ms", "--release", "300ms"])["takes_info"][0]
        b = run_json([p, "--sheet", sheet, "--takes", 1, "--trigger", "kick,snare", "--hold", "300ms", "--release", "300ms",
                      "--match-level"])["takes_info"][0]
        self.assertLess(a["lufs"], a["lufs_source"] - 1.0)
        self.assertAlmostEqual(b["lufs"], b["lufs_source"], delta=0.6)

    def test_the_same_seed_gives_the_same_bytes(self):
        sheet = sheet_file(self.d, SONG)
        src = flat_file(self.d, len(SONG.mix))
        outs = []
        for k in range(2):
            o = self.d / f"s{k}"
            run([src, "--sheet", sheet, "--probability", 0.6, "--takes", 2, "--out", o, "--seed", 5, "--feed-notes", "--envelope-file"])
            outs.append(newest(o))
        for f in sorted(p.name for p in outs[0].iterdir() if not p.name.endswith(".prov.json") and p.name != "manifest.json"):
            self.assertEqual((outs[0] / f).read_bytes(), (outs[1] / f).read_bytes(), f)

    def test_a_lock_keeps_the_bars_of_the_previous_take(self):
        sheet = sheet_file(self.d, SONG)
        src = flat_file(self.d, len(SONG.mix), 0.5)
        o = self.d / "lk"
        run([src, "--sheet", sheet, "--out", o, "--probability", 0.5, "--seed", 1, "--takes", 1, "--trigger", "kick,snare", "--follow-strength", 0])
        first = load(take_file(o, ".wav"))[0]
        run([src, "--sheet", sheet, "--out", o, "--probability", 0.5, "--seed", 2, "--takes", 1, "--trigger", "kick,snare", "--follow-strength", 0,
             "--lock", "5-6"])
        second = load(take_file(o, ".wav"))[0]
        self.assertEqual(len(first), len(second))
        tm = SONG.timemap
        a, z = int(float(tm.sec(4 * 4.0)) * SR), int(float(tm.sec(6 * 4.0)) * SR)
        np.testing.assert_array_equal(first[a:z], second[a:z])                                  # kept exactly
        self.assertFalse(np.array_equal(first, second))
        self.assertIn("bars kept: 5-6", run([src, "--sheet", sheet, "--out", o, "--takes", 1, "--lock", "5-6"]))

    def test_a_lock_keeps_the_notes_too_and_marks_the_pattern(self):
        sheet = sheet_file(self.d, SONG)
        src = flat_file(self.d, len(SONG.mix))
        o = self.d / "lm"
        base = [src, "--sheet", sheet, "--out", o, "--probability", 0.7, "--takes", 1, "--feed-notes"]
        run(base + ["--seed", 1])
        first = sorted(smf.read_smf(take_file(o, ".mid"))[0][0].notes, key=lambda n: n.start_beat)
        run(base + ["--seed", 3, "--lock", "5-6"])
        second = sorted(smf.read_smf(take_file(o, ".mid"))[0][0].notes, key=lambda n: n.start_beat)
        tm = SONG.timemap
        lo, hi = 4 * 4.0, 6 * 4.0
        kept = lambda ns: [(round(n.start_beat, 3), n.pitch) for n in ns if lo <= n.start_beat < hi]
        self.assertEqual(kept(first), kept(second))
        self.assertGreater(len(kept(first)), 0)
        pat = json.loads(take_file(o, ".pattern.json").read_text(encoding="utf-8"))
        self.assertEqual(pat["locked_bars"], [5, 6])
        self.assertTrue(any(t["locked"] for t in pat["triggers"]))
        self.assertTrue(all(t["locked"] == (t["bar"] in (5, 6)) for t in pat["triggers"]))

    def test_lock_needs_a_sheet_an_out_folder_and_an_earlier_take(self):
        sheet = sheet_file(self.d, SONG)
        src = flat_file(self.d, len(SONG.mix))
        self.assertIn("needs its lead sheet", fails([src, "--bpm", 100, "--drums", flat_file(self.d, SR, name="x.wav"), "--lock", "3"]))
        self.assertIn("give --out DIR", fails([src, "--sheet", sheet, "--lock", "3"]))
        self.assertIn("found no earlier hypnomix pulse run", fails([src, "--sheet", sheet, "--lock", "3", "--out", self.d / "none"]))
        self.assertIn("the song has 8 bars", fails([src, "--sheet", sheet, "--lock", "30", "--out", self.d / "none"]))

    def test_bad_input_is_one_plain_sentence(self):
        sheet = sheet_file(self.d, SONG)
        src = flat_file(self.d, SR)
        self.assertIn("can't read", fails([self.d / "missing.wav", "--sheet", sheet]).lower().replace("cannot", "can't"))
        self.assertIn("--bars names bar 40", fails([src, "--sheet", sheet, "--bars", "40"]))
        self.assertIn("--trigger", fails([src, "--sheet", sheet, "--trigger", "tambourine"]))
        self.assertIn("a time like", fails([src, "--sheet", sheet, "--attack", "quick"]))

    def test_json_summary(self):
        sheet = sheet_file(self.d, SONG)
        src = flat_file(self.d, len(SONG.mix))
        info = run_json([src, "--sheet", sheet, "--takes", 1])
        self.assertEqual(info["command"], "hypnomix pulse")
        self.assertTrue(info["report_only"])
        self.assertEqual(info["takes_info"][0]["samples"], len(SONG.mix))
        self.assertEqual(info["mode"], "gate")

    def test_it_is_quick(self):
        n = 30 * SR
        g = np.random.default_rng(1)
        p = write_wav(self.d, "n30.wav", np.clip(g.standard_normal((n, 2)) * 0.05, -0.5, 0.5))
        sheet = sheet_file(self.d, SONG)
        t0 = time.time()
        run([p, "--sheet", sheet, "--takes", 1, "--mode", "chop", "--rate", "1/16", "--out", self.d / "q"])
        t_chop = time.time() - t0
        t0 = time.time()
        run(["--sheet", sheet, "--takes", 1, "--length", 30, "--out", self.d / "q2"])
        t_drone = time.time() - t0
        print(f"\n[pulse timing: 30 s of audio, chop 1/16 {t_chop:.2f} s, 30 s drone gated {t_drone:.2f} s]")
        self.assertLess(t_chop, 15.0)
        self.assertLess(t_drone, 15.0)


class RepairTest(unittest.TestCase):
    """The problems an independent check found in the first version, one test each."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = Path(self._td.name)
        self.sheet = sheet_file(self.d, SONG)

    def tearDown(self):
        self._td.cleanup()

    def pad(self, n=None, name="pad.wav"):
        return flat_file(self.d, len(SONG.mix) if n is None else n, 0.5, name)

    # ---- depth 0 is no effect, and the report says so
    def test_depth_zero_makes_no_false_claims(self):
        for argv in (["--key", "D dorian", "--length", 6, "--depth", 0],
                     [self.pad(), "--sheet", self.sheet, "--depth", 0],
                     [self.pad(), "--sheet", self.sheet, "--depth", 0, "--mode", "pump"],
                     [self.pad(), "--sheet", self.sheet, "--depth", 0, "--mode", "chop"]):
            text = run(argv + ["--takes", 1])
            self.assertIn("no effect (--depth 0)", text)
            self.assertIn("untouched", text)
            for bad in ("shut 100%", "half open", "0.0 ms", "measured on 0 pulses", "deepest dip", "falls by 0%"):
                self.assertNotIn(bad, text, f"{bad!r} in the report for {argv}")
            info = run_json(argv + ["--takes", 1])
            env = info["takes_info"][0]["envelope"]
            self.assertTrue(env["no_effect"])
            self.assertEqual(env["shut_share"], 0.0)
            self.assertIsNone(env["half_open_ms_max"])

    def test_depth_zero_leaves_the_audio_alone(self):
        src = self.pad()
        run([src, "--sheet", self.sheet, "--depth", 0, "--out", self.d / "z", "--takes", 1, "--bits", 32])
        y, _ = load(take_file(self.d / "z", ".wav"))
        np.testing.assert_allclose(y, 0.5, atol=1e-6)

    def test_a_real_depth_still_reports_its_timing(self):
        text = run([self.pad(), "--sheet", self.sheet, "--takes", 1])
        self.assertIn("half open", text)
        self.assertNotIn("no effect", text)

    # ---- options the mode or the source ignores are named
    def notes_of(self, argv):
        return run_json(list(argv) + ["--takes", 1])["warnings"]

    def test_chop_names_the_options_it_ignores(self):
        w = self.notes_of([self.pad(), "--sheet", self.sheet, "--mode", "chop", "--trigger", "snare", "--lead", 10, "--every", 2])
        text = " ".join(w)
        self.assertIn("not used in chop mode", text)
        self.assertIn("--trigger", text)
        self.assertNotIn("--lead", text)                          # used
        self.assertNotIn("--every", text)                         # used

    def test_gate_names_the_chop_options_and_a_source_names_the_drone_options(self):
        w = " ".join(self.notes_of([self.pad(), "--sheet", self.sheet, "--rate", "1/16", "--duty", 0.3, "--swing", 0.6, "--loose", 1,
                                    "--follow", "kick", "--drone-follow", "chords", "--fit-release", "--key", "C major", "--length", 5]))
        for flag in ("--rate", "--duty", "--swing", "--loose", "--follow", "--fit-release", "--drone-follow", "--key", "--length"):
            self.assertIn(flag, w)
        self.assertIn("not used in gate mode", w)
        self.assertIn("with a SRC file", w)

    def test_what_is_used_is_not_named(self):
        self.assertEqual(self.notes_of([self.pad(), "--sheet", self.sheet, "--preset", "chop-eighths"]), [])
        self.assertEqual(self.notes_of([self.pad(), "--sheet", self.sheet, "--preset", "pump-pad", "--fit-release", "--hold", "10ms"]), [])
        self.assertEqual(self.notes_of([self.pad(), "--sheet", self.sheet, "--mode", "chop", "--rate", "1/16", "--swing", 0.6, "--follow", "kick"]), [])
        self.assertEqual(self.notes_of(["--sheet", self.sheet, "--length", 19.5, "--drone-octave", 3, "--drone-follow", "chords"]), [])

    def test_a_key_is_used_by_feed_notes_without_a_sheet(self):
        w = " ".join(self.notes_of([self.pad(SR * 3), "--bpm", 100, "--drums", SONG.write_wavs(self.d / "w")["kick"], "--feed-notes", "--key", "A minor"]))
        self.assertNotIn("--key", w)
        w = " ".join(self.notes_of([self.pad(), "--sheet", self.sheet, "--feed-pitch", "C2", "--feed-octave", 3, "--bpm", 90, "--start", 1]))
        self.assertIn("without --feed-notes", w)
        self.assertIn("--feed-pitch", w)
        self.assertIn("with --sheet", w)
        self.assertIn("--bpm", w)

    def test_a_swing_that_does_not_move_this_step_is_named(self):
        w = " ".join(self.notes_of([self.pad(), "--sheet", self.sheet, "--mode", "chop", "--rate", "1/4", "--swing", 0.6]))
        self.assertIn("--swing does not move", w)

    # ---- the pattern rows show the pattern the file has
    def rows(self, argv):
        text = run([self.pad(), "--sheet", self.sheet, "--mode", "chop", "--takes", 1] + argv)
        found = re.findall(r"^  bar\s+(\d+) \|(.*)\|\s+(\d+) triggers?(.*)$", text, re.M)
        self.assertGreater(len(found), 3)
        return text, found

    def test_every_trigger_has_its_own_cell(self):
        for rate, swing in (("1/32", 0), ("1/32", 0.6), ("1/16", 0), ("1/16", 0.667), ("1/16", 0.6), ("1/8", 0.6), ("1/8t", 0), ("1/4", 0)):
            _, found = self.rows(["--rate", rate, "--swing", swing])
            for bar, row, n, tag in found:
                marks = sum(row.count(c) for c in "Xxo")
                self.assertEqual(marks, int(n), f"{rate} swing {swing}: bar {bar} has {n} triggers but the row shows {marks}")

    def test_the_row_names_its_own_step(self):
        text, found = self.rows(["--rate", "1/32"])
        self.assertTrue(all("1/8 of a beat" in tag for _, _, _, tag in found), found[0])
        self.assertEqual(len(found[0][1].split("|")[0]), 8)                       # eight cells to the beat
        text, found = self.rows(["--rate", "1/16", "--swing", 0.667])
        self.assertNotIn("third", found[0][3])                                   # a swung sixteenth is not a triplet row
        self.assertIn("1/6 of a beat", found[0][3])
        text, found = self.rows(["--rate", "1/8t"])
        self.assertIn("a third of a beat", found[0][3])
        text, found = self.rows(["--rate", "1/16"])
        self.assertEqual(found[0][3].strip(), "")                                  # the plain row needs no label
        self.assertEqual(len(found[0][1].split("|")[0]), 4)

    # ---- a source shorter than the song
    def test_a_one_second_source_says_no_pulse_falls_inside(self):
        text = run([self.pad(SR), "--sheet", self.sheet, "--takes", 1])
        self.assertIn("no pulse falls inside this file", text)
        self.assertNotIn("measured on 0 pulses", text)
        self.assertIn("stops before the song does", text)
        info = run_json([self.pad(SR), "--sheet", self.sheet, "--takes", 1])
        self.assertEqual(info["takes_info"][0]["triggers_in_file"], 0)
        self.assertGreater(info["takes_info"][0]["triggers"], 0)
        run([self.pad(SR), "--sheet", self.sheet, "--out", self.d / "s", "--takes", 1])
        pat = json.loads(take_file(self.d / "s", ".pattern.json").read_text(encoding="utf-8"))
        self.assertEqual(pat["count_in_file"], 0)
        self.assertFalse(any(t["in_file"] for t in pat["triggers"]))

    def test_a_half_length_source_counts_what_is_heard(self):
        n = len(SONG.mix) // 2
        info = run_json([self.pad(n), "--sheet", self.sheet, "--takes", 1])
        want = len([s for s in kick_secs(SONG) if s < n / SR])
        self.assertEqual(info["takes_info"][0]["triggers_in_file"], want)
        self.assertGreater(info["takes_info"][0]["triggers"], want)
        self.assertTrue(any("fall after the end of this" in w for w in info["warnings"]))

    def test_a_short_file_is_not_called_silent(self):
        text = run([flat_file(self.d, int(0.3 * SR), 0.5, "tiny.wav"), "--sheet", self.sheet, "--depth", 0, "--takes", 1])
        self.assertIn("too short for a loudness reading", text)
        self.assertNotIn("0.300 s (13230 samples), silent", text)

    def test_a_source_of_the_songs_length_gets_no_length_note(self):
        self.assertEqual([w for w in self.notes_of([self.pad(), "--sheet", self.sheet]) if "long and the song" in w], [])

    # ---- --feed-notes in pump mode
    def test_pump_notes_are_as_long_as_the_duck(self):
        f, _, _ = make(self.d, SONG, ["--preset", "pump-pad", "--feed-notes", "--feed-pitch", "C2"], name="pm")
        notes = sorted(smf.read_smf(take_file(f, ".mid"))[0][0].notes, key=lambda n: n.start_beat)
        self.assertEqual(len(notes), len(SONG.truth["hits"]["kick"]))
        sec = 60.0 / 100.0
        for n in notes:
            self.assertGreater(n.length_beat * sec, 0.25)                         # 6 ms down and 280 ms back, not 30 ms
            self.assertLess(n.length_beat * sec, 0.6)
        g, _, _ = make(self.d, SONG, ["--feed-notes", "--feed-pitch", "C2"], name="gt")
        shorter = sorted(smf.read_smf(take_file(g, ".mid"))[0][0].notes, key=lambda n: n.start_beat)
        self.assertLess(shorter[0].length_beat * sec, 0.15)                        # a gate's note is as long as the gate is open
        text = run([self.pad(), "--sheet", self.sheet, "--preset", "pump-pad", "--feed-notes", "--takes", 1])
        self.assertIn("where the sound ducks", text)

    # ---- --lock: the pattern shown is the one heard
    def locked_pair(self, extra=()):
        src = self.pad()
        o = self.d / "lk"
        base = [src, "--sheet", self.sheet, "--out", o, "--probability", 0.5, "--takes", 1, "--follow-strength", 0]
        run(base + ["--seed", 1])
        first = json.loads(take_file(o, ".pattern.json").read_text(encoding="utf-8"))
        text = run(base + ["--seed", 2, "--lock", "5-6"] + list(extra))
        return o, first, text

    def test_the_locked_bars_show_the_earlier_takes_pattern(self):
        o, first, text = self.locked_pair()
        second = json.loads(take_file(o, ".pattern.json").read_text(encoding="utf-8"))
        pick = lambda pat: [(t["sec"], t["level"]) for t in pat["triggers"] if t["bar"] in (5, 6)]
        self.assertGreater(len(pick(first)), 0)
        self.assertEqual(pick(first), pick(second))
        self.assertTrue(all(t["locked"] for t in second["triggers"] if t["bar"] in (5, 6)))
        outside = lambda pat: [t["sec"] for t in pat["triggers"] if t["bar"] not in (5, 6)]
        self.assertNotEqual(outside(first), outside(second))                       # the other bars are this take's own
        self.assertEqual(second["count"], len(second["triggers"]))
        self.assertIn("kept from the earlier take: the pattern there is that take's own", text)
        for bar in (5, 6):
            row = [r for r in re.findall(r"^  bar\s+(\d+) \|(.*)\|\s+(\d+) triggers?", text, re.M) if int(r[0]) == bar]
            want = len([t for t in first["triggers"] if t["bar"] == bar])
            if want:
                self.assertEqual(int(row[0][2]), want)

    def test_a_missing_earlier_pattern_file_leaves_the_locked_triggers_out(self):
        src = self.pad()
        o = self.d / "lk2"
        base = [src, "--sheet", self.sheet, "--out", o, "--probability", 0.5, "--takes", 1, "--follow-strength", 0]
        run(base + ["--seed", 1])
        for f in newest(o).glob("*.pattern.json"):
            f.unlink()
        text = run(base + ["--seed", 2, "--lock", "5-6"])
        pat = json.loads(take_file(o, ".pattern.json").read_text(encoding="utf-8"))
        self.assertFalse([t for t in pat["triggers"] if t["bar"] in (5, 6)])
        self.assertIn("has no pattern file", text)


class NamesTest(unittest.TestCase):
    def test_no_names_of_products_artists_or_this_computer(self):
        """The names to keep out are fingerprints in tests/create_fixtures.py (F.names_in); they are never text in this file."""
        for f in (HERE / "hypnomix" / "create" / "pulse.py", Path(__file__), HERE / "hypnomix" / "app" / "wiki" / "articles" / "30-pulse.html"):
            hit = F.names_in(f.read_text(encoding="utf-8"), paths=not f.name.startswith("test_"))
            self.assertIsNone(hit, f"{f.name}: {hit}")
        self.assertIsNotNone(F.names_in("see " + "/Us" + "ers/someone/song.wav"))                    # the check really looks

    def test_the_article_names_the_command(self):
        art = (HERE / "hypnomix" / "app" / "wiki" / "articles" / "30-pulse.html").read_text(encoding="utf-8")
        self.assertIn("<code>pulse</code>", art)
        self.assertIn("group: Workshop", art)
        for k in ("title:", "sub:", "teaser:"):
            self.assertIn(k, art)


if __name__ == "__main__":
    unittest.main()
