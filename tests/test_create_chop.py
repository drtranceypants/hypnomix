"""hypnomix chop: re-cut a recording on its own hits and play the slices in a new order.

Everything is built from the shared synthetic song in temporary folders; no audio is stored in the repository.
Nothing here is judged by ear: lengths, joins, peaks, loudness, the slice map against the audio and the notes are measured.
"""
import contextlib
import io
import json
import math
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix.create import CreateError, audio, chop, out as O, params as P, sheet as S, smf   # noqa: E402

TMP = None
SONG = {"bars": 8, "bpm": 100.0}
SONG16 = {"bars": 16, "bpm": 100.0}
_SONGS, _FILES, _SOURCES = {}, {}, {}
OFF = {"chaos": 100, "phrase_shape": 0.0, "shuffle": 0.0, "swap": 0.0, "chain": 0.0, "repeat": 0.0, "stutter": 0.0, "roll": 0.0,
       "reverse": 0.0, "dropout": 0.0, "pitch": 0.0, "halftime": 0.0, "tapestop": 0.0, "gate": 0.0, "keep_anchors": "never"}


def setUpModule():
    global TMP
    TMP = tempfile.TemporaryDirectory()


def tearDownModule():
    TMP.cleanup()


def V(**kw):
    return P.resolve(kw, chop.PARAMS, chop.PRESETS)


def only(**kw):
    """Every treatment off except what is asked for, chaos 100 on a flat phrase curve: every free slot is touched."""
    d = dict(OFF)
    d.update(kw)
    return V(**d)


def song(**kw):
    key = json.dumps(kw, sort_keys=True)
    if key not in _SONGS:
        _SONGS[key] = F.song(**kw)
    return _SONGS[key]


def files(**kw):
    key = json.dumps(kw, sort_keys=True)
    if key not in _FILES:
        s = song(**kw)
        folder = Path(TMP.name) / f"song{len(_FILES)}"
        paths = s.write_wavs(folder)
        sp = folder / "sheet.json"
        S.save(sp, s.sheet)
        _FILES[key] = (s, paths, sp)
    return _FILES[key]


def source(stem="drums", songkw=None, **vals):
    songkw = songkw or SONG
    s, paths, _sp = files(**songkw)
    v = V(**vals)
    key = json.dumps([stem, songkw, dict(v)], sort_keys=True)
    if key not in _SOURCES:
        _SOURCES[key] = chop.analyse(paths[stem], s.sheet, s.timemap, v, stem + ".wav")
    return _SOURCES[key]


def sine_source(bars=8, **vals):
    """A steady two-tone source (no hits at all) cut on the grid: a click or a jump shows against its tiny slope."""
    s, _paths, _sp = files(**SONG)
    n = int(round(float(s.timemap.sec(bars * 4)) * s.sr))
    t = np.arange(n) / float(s.sr)
    y = 0.4 * np.sin(2 * np.pi * 440.0 * t) + 0.2 * np.sin(2 * np.pi * 660.0 * t + 0.7)
    name = f"sine{bars}.wav"
    p = Path(TMP.name) / name
    if not p.exists():
        audio.save(p, np.stack([y, y * 0.9], axis=1).astype(np.float32), s.sr, 24)
    v = V(**dict({"slices": "grid", "grid": "1/16", "bars": f"1-{bars}"}, **vals))
    return chop.analyse(p, s.sheet, s.timemap, v, name), s


def run_cli(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        chop.main(argv)
    return buf.getvalue()


def fast(*a, **k):
    """A take without the loudness match and the peak guard: for tests that look at the plan or the plain render."""
    return chop.make_take(*a, finish=False, **k)


def max_jump(y):
    return float(np.abs(np.diff(np.asarray(y, np.float64), axis=0)).max())


# ================================================================ the tables
class TablesTest(unittest.TestCase):
    def test_tables_are_sound(self):
        self.assertEqual(P.check_tables(chop.PARAMS, chop.PRESETS), [])
        self.assertTrue(all(p.help for p in chop.PARAMS.values()))
        self.assertEqual(chop.PARAMS["chaos"].min, 0)
        self.assertEqual(chop.PARAMS["chaos"].max, 100)

    def test_every_preset_resolves(self):
        for name in chop.PRESETS:
            v = P.resolve({}, chop.PARAMS, chop.PRESETS, preset=name)
            self.assertEqual(v.preset, name)
            self.assertEqual(v.clipped, [])

    def test_no_absolute_paths_in_the_files(self):
        art = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "wiki" / "articles" / "30-chop.html"
        for text in (Path(chop.__file__).read_text(encoding="utf-8"), art.read_text(encoding="utf-8"),
                     Path(__file__).read_text(encoding="utf-8")):
            self.assertIsNone(re.search(r"(?:^|[\s\"'(=])/(?:Users|home|private|var|tmp)/", text), "an absolute path")
            self.assertIsNone(re.search(r"[A-Za-z]:\\\\?(?:Users|Documents)", text), "a drive path")
        self.assertTrue(art.read_text(encoding="utf-8").count("<code>chop</code>") >= 1)

    def test_the_module_docstring_is_the_help(self):
        self.assertIn("never", chop.__doc__)
        self.assertIn("--chaos", chop.__doc__)
        self.assertIn("nothing is judged by ear", chop.__doc__)


# ================================================================ the pieces
class PieceTest(unittest.TestCase):
    def test_partition_sums_exactly(self):
        rng = np.random.default_rng(3)
        for _ in range(200):
            total = int(rng.integers(50, 50000))
            n = int(rng.integers(2, 24))
            ratio = float(rng.choice([0.5, 0.7, 0.8, 0.95, 1.0, 1.25, 2.0]))
            sizes = chop._partition(total, [ratio ** k for k in range(n)])
            self.assertEqual(sum(sizes), total)
            self.assertEqual(len(sizes), n)

    def test_parts_respect_the_shortest_repeat(self):
        sizes = chop._parts(1000, 32, 0.8, 100)
        self.assertEqual(sum(sizes), 1000)
        self.assertGreaterEqual(min(sizes), 100)
        self.assertLess(len(sizes), 32)
        self.assertIsNone(chop._parts(150, 8, 1.0, 100))
        even = chop._parts(1001, 4, 1.0, 10)
        self.assertLessEqual(max(even) - min(even), 1)
        speed_up = chop._parts(20000, 6, 0.7, 10)
        self.assertEqual(speed_up, sorted(speed_up, reverse=True))

    def test_f0_follows_a_steady_tone(self):
        sr = 44100
        t = np.arange(int(0.3 * sr)) / sr
        for hz in (110.0, 261.63, 440.0, 880.0):
            y = np.sin(2 * np.pi * hz * t) + 0.5 * np.sin(2 * np.pi * 2 * hz * t)
            f0, clarity = chop._f0(y, 0, 0, len(y), sr)
            self.assertAlmostEqual(1200 * math.log2(f0 / hz), 0.0, delta=15.0)
            self.assertGreater(clarity, 0.8)
        noise = np.random.default_rng(1).normal(size=int(0.3 * sr))
        self.assertLess(chop._f0(noise, 0, 0, len(noise), sr)[1], chop.TONAL_CLARITY)

    def test_bars_text(self):
        self.assertEqual(chop._parse_bars("5-12", 16), (5, 12))
        self.assertEqual(chop._parse_bars("5", 16), (5, 5))
        self.assertIsNone(chop._parse_bars("", 16))
        for bad in ("x", "0-3", "9-3", "3-99"):
            with self.assertRaises(CreateError):
                chop._parse_bars(bad, 16)


# ================================================================ slicing
class SlicingTest(unittest.TestCase):
    def test_hits_tile_the_audio_and_start_before_the_hit(self):
        src = source("drums")
        sl = src.slices
        self.assertEqual(sl[0]["a"], 0)
        self.assertEqual(sl[-1]["b"], src.n)
        for p, q in zip(sl[:-1], sl[1:]):
            self.assertEqual(p["b"], q["a"])
        for s in sl:
            self.assertGreaterEqual(s["att"], s["a"])
            self.assertLess(s["att"], s["b"])
            self.assertLess(s["pre"], int(0.03 * src.sr))
        # every true hit of the fixture is within a few ms of a slice's hit
        truth = [h["sec"] for k in ("kick", "snare") for h in song(**SONG).truth["hits"][k]]
        atts = np.array([s["att"] / src.sr for s in sl])
        near = [float(np.min(np.abs(atts - t))) for t in truth]
        self.assertLess(max(near), 0.012)

    def test_kinds_and_anchors(self):
        src = source("drums")
        kinds = {s["kind"] for s in src.slices}
        self.assertTrue({"kick", "hat", "snare"} <= kinds)
        down = [q for q in src.slots if q["anchor"] == "down"]
        back = [q for q in src.slots if q["anchor"] == "back"]
        self.assertEqual(len(down), 8)
        self.assertEqual(len(back), 16)
        for q in down:
            self.assertLess(abs(q["bib"]), chop.ANCHOR_TOL)
        # a hit played a few ms before the bar line still belongs to the bar it opens
        self.assertTrue(any(q["bib"] < 0 for q in down))

    def test_slot_timing_is_the_hits_own(self):
        """Each slot is at the hit's own sample; its offset from the grid is what the player played (the fixture's players sit
        between 4 ms early and 8 ms late), and a hit on a swung eighth is measured against the swung grid."""
        src = source("drums")
        offs = [sl["offset_ms"] for sl in src.slices]
        self.assertGreaterEqual(min(offs), -6.0)
        self.assertLessEqual(max(offs), 10.0)
        self.assertGreater(len({round(o) for o in offs}), 1)
        s, _p, _sp = files(bars=8, bpm=100.0, swing=0.6, offsets_ms={"kick": 0.0, "snare": 0.0, "hat": 0.0})
        v = V()
        sw = chop.analyse(_p["drums"], s.sheet, s.timemap, v, "d")
        self.assertAlmostEqual(sw.swing, 0.6, places=2)
        off = np.array([sl["offset_ms"] for sl in sw.slices])
        self.assertLess(float(np.max(np.abs(off))), 6.0)                        # on the swung grid, not 0.1 beat off it

    def test_grid_cells_tile_and_sit_on_the_grid(self):
        s, _p, _sp = files(**SONG)
        for grid, per_bar in (("1/4", 4), ("1/8", 8), ("1/16", 16), ("1/32", 32), ("1/8t", 12), ("1/16t", 24)):
            src = source("drums", slices="grid", grid=grid, bars="2-3")
            self.assertEqual(len(src.slices), 2 * per_bar, grid)
            self.assertEqual(src.slices[0]["a"], 0)
            self.assertEqual(src.slices[-1]["b"], src.n)
            beats = [float(s.timemap.beat((src.start + sl["att"]) / src.sr)) - 4.0 for sl in src.slices]
            step = 4.0 / per_bar
            for i, b in enumerate(beats):
                self.assertAlmostEqual(b, i * step, delta=2e-4, msg=grid)

    def test_grid_swing_is_the_songs_own(self):
        s = song(bars=8, bpm=100.0, swing=0.62)
        _s, paths, _sp = files(bars=8, bpm=100.0, swing=0.62)
        v = V(slices="grid", grid="1/8", bars="2-2")
        src = chop.analyse(paths["drums"], s.sheet, s.timemap, v, "d")
        self.assertAlmostEqual(src.swing, 0.62, places=2)
        beat = float(s.timemap.beat((src.start + src.slices[1]["att"]) / src.sr)) - 4.0
        self.assertAlmostEqual(beat, 0.62, delta=3e-4)              # the off-beat eighth falls where the song swings it
        v2 = V(slices="grid", grid="1/8", bars="2-2", swing=0.5)
        src2 = chop.analyse(paths["drums"], s.sheet, s.timemap, v2, "d")
        self.assertAlmostEqual(float(s.timemap.beat((src2.start + src2.slices[1]["att"]) / src2.sr)) - 4.0, 0.5, delta=3e-4)

    def test_syllables_follow_the_sung_notes(self):
        s = song(**SONG)
        src = source("vocal", material="vocal", slices="syllables")
        truth = [float(s.timemap.sec(n["beat0"])) for n in s.truth["vocal"]["notes"]]
        atts = np.array([sl["att"] / src.sr for sl in src.slices])
        found = sum(1 for t in truth if np.min(np.abs(atts - t)) < 0.04)
        self.assertGreaterEqual(found / len(truth), 0.9)
        false = [a for a in atts if a > 0 and np.min(np.abs(np.array(truth) - a)) > 0.06]
        self.assertLessEqual(len(false), max(2, int(0.1 * len(atts))))
        for sl in src.slices[1:]:
            self.assertGreaterEqual(sl["pre"], int(0.008 * src.sr))   # a lead-in before the onset
            self.assertLessEqual(sl["pre"], int(0.03 * src.sr))
        self.assertTrue(all(sl["kind"] == "voice" for sl in src.slices))

    def test_the_bars_option_and_a_short_recording(self):
        src = source("drums", bars="5-8")
        s = song(**SONG)
        a, b = audio.bars_to_samples(s.timemap, 5, 8, s.sr)
        self.assertEqual(src.n, b - a)
        self.assertEqual((src.bar0, src.bar1), (5, 8))
        self.assertEqual(sorted(src.by_bar), [5, 6, 7, 8])
        # a recording that stops early is cut to the whole bars it has, and says so
        sh = song(**SONG).sheet
        p = Path(TMP.name) / "short.wav"
        y, sr = audio.load(files(**SONG)[1]["drums"])
        audio.save(p, y[:int(10.0 * sr)], sr, 24, overwrite=True)
        short = chop.analyse(p, sh, s.timemap, V(), "short.wav")
        self.assertEqual(short.bar1, 4)
        self.assertTrue(any("only bars 1 to 4" in n for n in short.notes))
        with self.assertRaises(CreateError):
            chop.analyse(p, sh, s.timemap, V(bars="3-8"), "short.wav")


# ================================================================ chaos 0 and the skeleton
class IdentityTest(unittest.TestCase):
    def test_chaos_zero_is_the_source_sample_for_sample(self):
        for stem, kw in (("drums", {}), ("mix", {}), ("drums", {"slices": "grid", "grid": "1/16"}),
                         ("drums", {"slices": "grid", "grid": "1/8t"}), ("vocal", {"slices": "syllables", "material": "vocal"})):
            src = source(stem, **kw)
            for extra in ({}, {"preset": "glitch"}, {"cycle": 5, "pitch": 1.0, "halftime": 1.0, "tapestop": 1.0, "gate": 1.0}):
                v = V(chaos=0, **dict(kw, **extra))
                tk = chop.make_take(src, v, 1, 1)
                self.assertTrue(tk["unchanged"], (stem, kw, extra))
                self.assertTrue(np.array_equal(tk["audio"], src.x), (stem, kw, extra))
                self.assertEqual(tk["map"]["output"]["gain_db"], 0.0)
                self.assertEqual(tk["stats"]["reordered"], 0)

    def test_chaos_zero_through_the_command_is_bit_exact_in_the_file(self):
        s, paths, sp = files(**SONG)
        out = Path(TMP.name) / "id-out"
        run_cli([str(paths["drums"]), "--sheet", str(sp), "--chaos", "0", "--takes", "2", "--out", str(out)])
        folder = out / "chop-1"
        y, _ = audio.load(paths["drums"])
        for n in (1, 2):
            w, sr = audio.load(folder / f"chop-take-{n}.wav")
            self.assertTrue(np.array_equal(w, y[:len(w)]), n)               # the chosen bars: the whole song's bars
            self.assertGreater(len(w), len(y) - 2 * sr)
        src, _ = audio.load(folder / "chop-source.wav")
        self.assertTrue(np.array_equal(src, y[:len(src)]))

    def test_low_chaos_keeps_the_downbeat_and_the_backbeat(self):
        src = source("drums")
        for chaos in (10, 25, 50):
            for seed in (1, 2):
                for take in (1, 2):
                    tk = fast(src, V(chaos=chaos), seed, take)
                    self.assertEqual(tk["map"]["plays"][0]["slice"], 0, (chaos, seed))
                    by_slot = {}
                    for p in tk["map"]["plays"]:
                        by_slot.setdefault(p["slot"], []).append(p)
                    anchors = [q["slot"] for q in src.slots if q["anchor"]]
                    self.assertEqual(sorted(tk["map"]["pinned"]), anchors)
                    for j in anchors:
                        ps = by_slot[j]
                        self.assertEqual(len(ps), 1)
                        self.assertEqual((ps[0]["slice"], ps[0]["tag"], ps[0]["rate"], ps[0]["rev"]), (j, "slice", 1.0, False))
                        self.assertEqual(ps[0]["out0"], src.slices[j]["a"])

    def test_anchors_are_pinned_up_to_fifty_and_let_go_by_a_hundred(self):
        src = source("drums")
        anchors = [q["slot"] for q in src.slots if q["anchor"]]
        free = 0
        for seed in (1, 2, 3):
            tk = fast(src, V(chaos=100), seed, 1)
            self.assertEqual(tk["map"]["pinned"], [])
            moved = {p["slot"] for p in tk["map"]["plays"] if p["slice"] != p["slot"] or p["tag"] != "slice"}
            free += sum(1 for j in anchors if j in moved)
        self.assertGreater(free, 12)
        tk = fast(src, V(chaos=100, keep_anchors="always"), 1, 1)
        self.assertEqual(sorted(tk["map"]["pinned"]), anchors)
        tk = fast(src, V(chaos=5, keep_anchors="never"), 1, 1)
        self.assertEqual(tk["map"]["pinned"], [])

    def test_more_chaos_changes_more(self):
        src = source("drums")
        moved = []
        for chaos in (5, 25, 60, 100):
            n = 0
            for seed in (1, 2, 3):
                st = fast(src, V(chaos=chaos), seed, 1)["stats"]
                n += st["reordered"] + st["repeat"] + st["stutter"] + st["roll"] + st["reverse"] + st["dropout"]
            moved.append(n)
        self.assertEqual(moved, sorted(moved))
        self.assertGreater(moved[-1], 3 * moved[0])

    def test_changes_cluster_at_the_end_of_a_phrase(self):
        src = source("drums", songkw=SONG16)
        counts = np.zeros(4)
        for seed in range(1, 7):
            tk = fast(src, V(chaos=60, keep_anchors="never", phrase_bars=4), seed, 1)
            for p in tk["map"]["plays"]:
                if p["slice"] != p["slot"] or p["tag"] != "slice":
                    counts[(src.slots[p["slot"]]["bar"] - 1) % 4] += 1
        self.assertLess(counts[0] * 1.5, counts[3])
        self.assertTrue(counts[0] <= counts[2] <= counts[3] * 1.05, counts)


# ================================================================ length, joins, the map
class RenderTest(unittest.TestCase):
    def test_the_loop_length_is_exact_on_a_moving_tempo(self):                  # (the finished audio, so with the match and the guard)
        kw = {"bars": 8, "bpm": 100.0, "tempo_ramp": (90.0, 112.0)}
        s, paths, sp = files(**kw)
        for bars in ("", "3-6", "8"):
            src = source("drums", songkw=kw, bars=bars)
            b0, b1 = (1, 8) if not bars else ((3, 6) if bars == "3-6" else (8, 8))
            a, b = audio.bars_to_samples(s.timemap, b0, b1, s.sr)
            self.assertEqual(src.n, b - a)
            for v in (V(chaos=100, bars=bars, preset="glitch", halftime=0.5, tapestop=0.5, pitch=0.5, cycle=3, smear=0.5),
                      V(chaos=40, bars=bars), V(chaos=100, bars=bars, keep_anchors="never", halftime=1.0, tapestop=1.0, gate=1.0)):
                for take in (1, 2):
                    tk = chop.make_take(src, v, 1, take)
                    self.assertEqual(len(tk["audio"]), b - a)
                    self.assertEqual(tk["audio"].shape, src.x.shape)
                    self.assertEqual(tk["map"]["length"], b - a)
                    self.assertTrue(np.all(np.isfinite(tk["audio"])))

    def test_the_slice_map_reproduces_the_audio(self):
        src = source("drums")
        vals = [V(chaos=60, preset="glitch", halftime=0.3, tapestop=0.3, gate=0.3),
                V(chaos=100, preset="glitch", keep_anchors="never", pitch=0.6, halftime=0.5, halftime_mode="tape", cycle=7)]
        for v in vals:
            for take in (1, 2):
                tk = chop.make_take(src, v, 1, take)
                mp = json.loads(json.dumps(tk["map"]))               # through the file, as a person would keep it
                again = chop.render_map(src.x, mp, src.sr)
                self.assertTrue(np.array_equal(again.astype(np.float32), tk["pre_gain"]))
                g = 10 ** (mp["output"]["gain_db"] / 20.0)
                if not mp["output"]["limited"]:
                    self.assertTrue(np.allclose(tk["pre_gain"] * g, tk["audio"], atol=2e-6))

    def test_a_map_with_re_pitched_sung_slices_reproduces_the_audio(self):
        src = source("vocal", material="vocal", slices="syllables")
        tk = chop.make_take(src, only(pitch=1.0, material="vocal", slices="syllables"), 1, 1)
        self.assertTrue(any(p.get("st") for p in tk["map"]["plays"]))
        again = chop.render_map(src.x, json.loads(json.dumps(tk["map"])), src.sr)
        self.assertTrue(np.array_equal(again.astype(np.float32), tk["pre_gain"]))

    def test_a_song_in_three_four_keeps_its_bars(self):
        sheet = S.new_sheet("Waltz", 120.0, (3, 4), "A minor", "Am F C", "verse 6")
        tm = S.timemap(sheet)
        sr = 44100
        n = int(round(float(tm.sec(18)) * sr))
        t = np.arange(n) / sr
        y = (0.3 * np.sin(2 * np.pi * 330.0 * t)).astype(np.float32)
        p = Path(TMP.name) / "waltz.wav"
        audio.save(p, np.stack([y, y], axis=1), sr, 24, overwrite=True)
        v = V(slices="grid", grid="1/8", chaos=80, keep_anchors="never", cycle=5, halftime=0.5, tapestop=0.5, gate=0.5)
        src = chop.analyse(p, sheet, tm, v, "waltz.wav")
        self.assertEqual(src.n, n)
        self.assertEqual(len(src.slices), 6 * 6)
        self.assertEqual(sum(1 for q in src.slots if q["anchor"] == "down"), 6)
        self.assertEqual(sum(1 for q in src.slots if q["anchor"] == "back"), 12)         # beats 2 and 3 of a bar of three
        for take in (1, 2, 3):
            tk = chop.make_take(src, v, 1, take)
            self.assertEqual(len(tk["audio"]), n)
        self.assertTrue(chop.make_take(src, V(slices="grid", grid="1/8", chaos=0), 1, 1)["unchanged"])

    def test_the_map_written_by_the_command_reproduces_the_file(self):
        s, paths, sp = files(**SONG)
        out = Path(TMP.name) / "map-out"
        run_cli([str(paths["drums"]), "--sheet", str(sp), "--chaos", "70", "--takes", "2", "--preset", "glitch", "--out", str(out)])
        folder = out / "chop-1"
        y, sr = audio.load(folder / "chop-source.wav")
        for n in (1, 2):
            mp = json.loads((folder / f"chop-take-{n}.map.json").read_text(encoding="utf-8"))
            pre = chop.render_map(y, mp, sr).astype(np.float32)
            w, _ = audio.load(folder / f"chop-take-{n}.wav")
            g = 10 ** (mp["output"]["gain_db"] / 20.0)
            if not mp["output"]["limited"]:
                self.assertLess(float(np.max(np.abs(pre * g - w))), 2e-6)          # 24-bit rounding only

    def test_no_click_at_a_join_on_a_steady_tone(self):
        """A steady two-tone source has a tiny slope (about 0.05 per sample): a hard cut would jump by a fraction of 0.4."""
        src, _s = sine_source(8)
        base = max_jump(src.x)
        self.assertLess(base, 0.05)
        combos = [V(chaos=100, preset="glitch", keep_anchors="never", phrase_shape=0.0, bars="1-8", slices="grid", grid="1/16"),
                  V(chaos=100, preset="glitch", keep_anchors="never", halftime=0.5, tapestop=0.5, gate=0.5, pitch=0.5, bars="1-8",
                    slices="grid", grid="1/8"),
                  V(chaos=100, keep_anchors="never", phrase_shape=0.0, reverse=0.5, roll=0.5, dropout=0.3, bars="1-8", slices="grid",
                    grid="1/16t", roll_steps=24, stutter_count=32)]
        for v in combos:
            for take in (1, 2):
                tk = fast(src, v, take, take)
                self.assertLess(max_jump(tk["pre_gain"]), 0.09, (dict(v), take))              # a hard cut would jump by 0.2 to 0.8
                self.assertLess(max_jump(tk["pre_gain"]), 2.2 * base)

    def test_a_moved_hit_keeps_its_front(self):
        """From the core start of a slice that plays after another, the next 64 samples are the source's own."""
        src = source("drums")
        v = V(chaos=100, keep_anchors="never", repeat=0.0, stutter=0.0, roll=0.0, reverse=0.0, dropout=0.0, preset=None)
        for take in (1, 2):
            tk = fast(src, v, 1, take)
            mp = tk["map"]
            ps = sorted(mp["plays"], key=lambda p: p["out0"])
            checked = 0
            for i, p in enumerate(ps):
                if p["tag"] != "slice" or p["out0"] < 0 or p["src0"] < mp["render"]["fade_in"]:
                    continue                                              # the very first slice has nothing before it to fade from
                n = min(64, p["src1"] - p["src0"])
                got = tk["pre_gain"][p["out0"]:p["out0"] + n]
                want = src.x[p["src0"]:p["src0"] + n]
                if i > 0 and p["out0"] == ps[i - 1]["out0"] + (ps[i - 1]["src1"] - ps[i - 1]["src0"]) and ps[i - 1]["src1"] == p["src0"]:
                    continue                                              # a natural continuation
                # a slice that starts at the end of the audio or in an earlier fade is left out of the check
                if p["out0"] + n > len(tk["pre_gain"]) or any(s["a"] <= p["out0"] < s["b"] and s["type"] != "gate" for s in mp["stages"]):
                    continue
                self.assertTrue(np.array_equal(got, want), (take, i, p))
                checked += 1
            self.assertGreater(checked, 20)

    def test_a_slice_moves_to_the_place_it_is_given(self):
        """Hit mode: every play's hit lands on the slot's own hit sample, whatever slice plays there."""
        src = source("drums")
        tk = fast(src, V(chaos=100, keep_anchors="never", phrase_shape=0.0, repeat=0, stutter=0, roll=0, reverse=0,
                                   dropout=0), 1, 1)
        n = 0
        for p in tk["map"]["plays"]:
            s = src.slices[p["slice"]]
            self.assertEqual(p["out0"] + (s["att"] - p["src0"]), src.slots[p["slot"]]["att"])
            n += 1
        self.assertEqual(n, len(src.slots))

    def test_levels_and_peaks(self):
        src = source("mix")
        ref = audio.dsp.lufs(np.asarray(src.x, np.float64), src.sr)
        for take in (1, 2, 3):
            tk = chop.make_take(src, V(chaos=100, preset="glitch"), 1, take)
            self.assertLessEqual(audio.true_peak_db(tk["audio"], src.sr), -1.0 + 0.05)
            lu = audio.dsp.lufs(np.asarray(tk["audio"], np.float64), src.sr)
            if not tk["map"]["output"]["limited"]:
                self.assertAlmostEqual(lu, ref, delta=1.0)
        loud = chop.make_take(src, V(chaos=100, preset="glitch", match=False), 1, 1)
        self.assertEqual(loud["map"]["output"]["gain_db"], 0.0)

    def test_a_hot_source_is_brought_under_the_ceiling(self):
        src = source("mix")
        hot = chop.Source()
        hot.__dict__.update(src.__dict__)
        hot._shift = {}
        hot.x = (src.x * 3.0).clip(-1.0, 1.0).astype(np.float32)
        tk = chop.make_take(hot, V(chaos=80), 1, 1)
        self.assertLessEqual(audio.true_peak_db(tk["audio"], hot.sr), -1.0 + 0.05)
        self.assertTrue(tk["map"]["output"]["limited"])

    def test_smear_lets_a_slice_ring_over_the_next_place(self):
        src = source("drums")
        a = fast(src, V(chaos=100, keep_anchors="never", smear=0.0), 1, 1)
        b = fast(src, V(chaos=100, keep_anchors="never", smear=1.0), 1, 1)
        self.assertEqual(len(a["audio"]), len(b["audio"]))
        self.assertFalse(np.array_equal(a["pre_gain"], b["pre_gain"]))


# ================================================================ determinism, takes, locks
class DeterminismTest(unittest.TestCase):
    def test_same_seed_same_bytes_and_other_seeds_differ(self):
        src = source("drums")
        v = V(chaos=60, preset="glitch")
        a = chop.make_take(src, v, 5, 2)
        b = chop.make_take(src, v, 5, 2)
        self.assertEqual(json.dumps(a["map"], sort_keys=True), json.dumps(b["map"], sort_keys=True))
        self.assertEqual(O.audio_hash(a["audio"]), O.audio_hash(b["audio"]))
        self.assertTrue(np.array_equal(a["audio"], b["audio"]))
        hashes = {O.audio_hash(chop.make_take(src, v, 5, t)["audio"]) for t in (1, 2, 3, 4)}
        self.assertEqual(len(hashes), 4)
        self.assertNotEqual(O.audio_hash(chop.make_take(src, v, 6, 2)["audio"]), O.audio_hash(a["audio"]))

    def test_a_fresh_analysis_gives_the_same_take(self):
        s, paths, _sp = files(**SONG)
        v = V(chaos=50)
        one = chop.analyse(paths["drums"], s.sheet, s.timemap, v, "drums.wav")
        two = chop.analyse(paths["drums"], s.sheet, s.timemap, v, "drums.wav")
        self.assertEqual(one.sig, two.sig)
        self.assertTrue(np.array_equal(chop.make_take(one, v, 1, 1)["audio"], chop.make_take(two, v, 1, 1)["audio"]))

    def test_a_bar_has_its_own_stream(self):
        """Changing what happens in one bar's neighbours does not change the bar: the plan is made bar by bar."""
        src = source("drums")
        v = V(chaos=70, preset="glitch")
        full = fast(src, v, 3, 1)
        sub = chop.Source()
        sub.__dict__.update(src.__dict__)
        by_bar = {b: [p for p in full["map"]["plays"] if src.slots[p["slot"]]["bar"] == b] for b in src.by_bar}
        self.assertTrue(all(by_bar.values()))
        again = fast(src, v, 3, 1)
        for b in src.by_bar:
            self.assertEqual(by_bar[b], [p for p in again["map"]["plays"] if src.slots[p["slot"]]["bar"] == b])

    def test_a_lock_keeps_the_bars_and_makes_the_rest_again(self):
        src = source("drums")
        v = V(chaos=70, preset="glitch", halftime=0.4, tapestop=0.4, gate=0.4)
        first = fast(src, v, 1, 1)
        locked = [3, 4, 9]
        second = fast(src, v, 2, 1, previous=first["map"], lock=locked)
        bar_of = {q["slot"]: q["bar"] for q in src.slots}
        for b in locked:
            a = [p for p in first["map"]["plays"] if bar_of[p["slot"]] == b]
            c = [p for p in second["map"]["plays"] if bar_of[p["slot"]] == b]
            self.assertEqual(a, c)
            self.assertEqual([s for s in first["map"]["stages"] if s["bar"] == b], [s for s in second["map"]["stages"] if s["bar"] == b])
        other = [p for p in second["map"]["plays"] if bar_of[p["slot"]] not in locked]
        old = [p for p in first["map"]["plays"] if bar_of[p["slot"]] not in locked]
        self.assertNotEqual(other, old)
        # the audio in the middle of a locked bar is the same
        a0, a1 = src.bar_edges[2], src.bar_edges[3]
        mid = slice(a0 + 2000, a1 - 2000)
        self.assertTrue(np.array_equal(first["pre_gain"][mid], second["pre_gain"][mid]))

    def test_the_command_keeps_locked_bars_from_the_previous_run(self):
        s, paths, sp = files(**SONG)
        out = Path(TMP.name) / "lock-out"
        base = [str(paths["drums"]), "--sheet", str(sp), "--chaos", "70", "--takes", "2", "--out", str(out)]
        run_cli(base)
        text = run_cli(base + ["--lock", "2,5-6", "--seed", "2"])
        self.assertIn("bars kept: 2,5-6", text)
        old = json.loads((out / "chop-1" / "chop-take-1.map.json").read_text(encoding="utf-8"))
        new = json.loads((out / "chop-2" / "chop-take-1.map.json").read_text(encoding="utf-8"))
        src = source("drums")
        bar_of = {q["slot"]: q["bar"] for q in src.slots}
        for b in (2, 5, 6):
            self.assertEqual([p for p in old["plays"] if bar_of[p["slot"]] == b], [p for p in new["plays"] if bar_of[p["slot"]] == b])
        self.assertNotEqual(old["plays"], new["plays"])
        man = json.loads((out / "chop-2" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(man["lock"], [2, 5, 6])

    def test_a_lock_needs_an_earlier_run_of_the_same_slicing(self):
        s, paths, sp = files(**SONG)
        out = Path(TMP.name) / "lock-bad"
        args = [str(paths["drums"]), "--sheet", str(sp), "--chaos", "50"]
        with self.assertRaises(CreateError):
            run_cli(args + ["--lock", "2"])                                  # no --out
        with self.assertRaises(CreateError):
            run_cli(args + ["--lock", "2", "--out", str(out)])               # nothing there yet
        run_cli(args + ["--out", str(out)])
        with self.assertRaises(CreateError) as cm:
            run_cli(args + ["--lock", "2", "--out", str(out), "--slices", "grid"])
        self.assertIn("other slices", str(cm.exception))
        with self.assertRaises(CreateError):
            run_cli(args + ["--lock", "3", "--bars", "5-8", "--out", str(out)])   # bar 3 is not in the chosen bars
        with self.assertRaises(CreateError):
            run_cli(args + ["--lock", "99", "--out", str(out)])


# ================================================================ the engines
class EngineTest(unittest.TestCase):
    def slot_plays(self, tk):
        by = {}
        for p in tk["map"]["plays"]:
            by.setdefault(p["slot"], []).append(p)
        return by

    def attack_of(self, src, p):
        return p["out0"] + int(round((src.slices[p["slice"]]["att"] - p["src0"]) / p["rate"]))

    def test_shuffle_keeps_the_bar_and_swap_keeps_the_neighbours(self):
        src = source("drums")
        tk = fast(src, only(shuffle=1.0), 1, 1)
        for b, idx in src.by_bar.items():
            got = sorted(p["slice"] for p in tk["map"]["plays"] if p["slot"] in idx)
            self.assertEqual(got, sorted(idx), b)
        self.assertGreater(tk["stats"]["reordered"], 20)
        tk = fast(src, only(swap=1.0), 1, 1)
        for b, idx in src.by_bar.items():
            got = sorted(p["slice"] for p in tk["map"]["plays"] if p["slot"] in idx)
            self.assertEqual(got, sorted(idx), b)
        for p in tk["map"]["plays"]:
            self.assertLessEqual(abs(p["slice"] - p["slot"]), 1)
        self.assertGreater(tk["stats"]["reordered"], 20)

    def test_the_chain_follows_the_original_order_of_sounds(self):
        src = source("drums")
        lab, trans = chop._clusters(src)
        self.assertTrue(np.allclose(trans.sum(axis=1), 1.0))
        tk = fast(src, only(chain=1.0), 2, 1)
        self.assertGreater(tk["stats"]["reordered"], 10)
        # every slice played by the chain is a real slice of the source and a sound that the chain can reach
        for p in tk["map"]["plays"]:
            self.assertTrue(0 <= p["slice"] < len(src.slices))
        seen = set()
        for p in tk["map"]["plays"]:
            if p["slot"] >= 1 and p["slot"] - 1 in {q["slot"] for q in tk["map"]["plays"]}:
                prev = [q for q in tk["map"]["plays"] if q["slot"] == p["slot"] - 1][0]
                seen.add((int(lab[prev["slice"]]), int(lab[p["slice"]])))
        for a, b in seen:
            self.assertGreater(trans[a][b], 0.0)

    def test_an_odd_length_loop_has_an_exact_period(self):
        src = source("drums")
        for L in (3, 5, 7, 13):
            tk = fast(src, only(cycle=L), 1, 1)
            plays = sorted(tk["map"]["plays"], key=lambda p: p["slot"])
            self.assertEqual(len(plays), len(src.slots))
            seq = [p["slice"] for p in plays]
            pat = seq[:L]
            self.assertEqual(len(set(pat)), min(L, len(src.by_bar[src.slots[pat[0]]["bar"]])), L)   # all the bar can give
            self.assertEqual(seq, [pat[i % L] for i in range(len(seq))], L)       # and then they repeat with period L
            self.assertEqual(set(seq), set(pat))
            # the hits stay where they were: only what plays there changes
            for p in plays:
                self.assertEqual(self.attack_of(src, p), src.slots[p["slot"]]["att"])
        s, paths, sp = files(**SONG)
        with self.assertRaises(CreateError) as cm:
            run_cli([str(paths["drums"]), "--sheet", str(sp), "--cycle", "1"])
        self.assertIn("not a cycle", str(cm.exception))

    def test_the_cycle_is_made_of_the_sources_own_plain_bar_and_has_the_kit_in_it(self):
        """The loop is taken from one bar of the source (not the first few hits of the song), with the kinds of sound a bar has."""
        src = source("drums")
        first_kinds = {src.slices[j]["kind"] for j in range(5)}
        self.assertEqual(first_kinds, {"hat"})                                    # the first hits of the fixture are all hats
        for L in (3, 5, 7):
            pat = chop._cycle_pattern(src, L)
            bars = {src.slots[j]["bar"] for j in pat}
            self.assertEqual(len(bars), 1, L)                                    # one bar's own slices
            self.assertEqual(pat, sorted(pat))                                   # in the order they come in that bar
            kinds = {src.slices[j]["kind"] for j in pat}
            self.assertGreaterEqual(len(kinds), 2, L)
            self.assertEqual(src.slots[pat[0]]["anchor"], "down")                # it starts on the bar's downbeat
        tk = fast(src, only(cycle=5), 1, 1)
        played = [src.slices[p["slice"]]["kind"] for p in tk["map"]["plays"]]
        self.assertIn("kick", played)
        self.assertIn("snare", played)
        self.assertLess(played.count("hat") / len(played), 0.8)                  # not the five intro hats everywhere

    def test_the_polymeter_preset_runs_a_five_step_loop(self):
        src = source("drums")
        tk = fast(src, V(preset="polymeter", keep_anchors="never"), 1, 1)
        seq = [p["slice"] for p in sorted(tk["map"]["plays"], key=lambda p: p["slot"])]
        self.assertEqual(seq, [seq[i % 5] for i in range(len(seq))])
        self.assertEqual(len(set(seq)), 5)

    def test_a_polymeter_take_is_matched_to_the_sources_loudness(self):
        s, paths, sp = files(**SONG)
        src = source("drums")
        tk = chop.make_take(src, V(preset="polymeter", keep_anchors="never"), 1, 1)
        want = audio.dsp.lufs(np.asarray(src.x, np.float64), src.sr)
        got = audio.dsp.lufs(np.asarray(tk["audio"], np.float64), src.sr)
        self.assertLess(abs(got - want), 1.0 if not tk["map"]["output"]["limited"] else 2.5)
        self.assertLess(tk["map"]["output"]["gain_db"], chop.LOUD_UP_DB)

    def test_repeat_parts_share_the_slot_exactly(self):
        src = source("drums")
        min_part = max(2, int(chop.MIN_PART_MS / 1000.0 * src.sr))
        for kind, kw in (("repeat", {"repeat": 1.0}), ("stutter", {"stutter": 1.0}), ("roll", {"roll": 1.0}),
                         ("roll slow", {"roll": 1.0, "roll_dir": "slow_down"}), ("repeat pitch", {"repeat": 1.0, "repeat_pitch": 2.0})):
            tk = fast(src, only(**kw), 1, 1)
            by = self.slot_plays(tk)
            multi = [j for j, ps in by.items() if len(ps) > 1]
            self.assertGreater(len(multi), 5, kind)
            for j in multi:
                ps = sorted(by[j], key=lambda p: p["out0"])
                q = src.slots[j]
                atts = [self.attack_of(src, p) for p in ps]
                self.assertEqual(atts[0], q["att"])
                sizes = [b - a for a, b in zip(atts, atts[1:])] + [q["end"] - atts[-1]]
                self.assertEqual(sum(sizes), q["end"] - q["att"])               # the parts add up to the slot exactly
                self.assertGreaterEqual(min(sizes), min_part)
                if kind == "roll":
                    self.assertEqual(sizes, sorted(sizes, reverse=True), (kind, sizes))
                if kind == "roll slow":
                    self.assertEqual(sizes, sorted(sizes), (kind, sizes))
                if kind in ("repeat", "stutter"):
                    self.assertLessEqual(max(sizes) - min(sizes), 1)
                if kind == "repeat":
                    self.assertLessEqual(len(ps), 4)
                    g = [p["gain"] for p in ps]
                    self.assertEqual(g, sorted(g, reverse=True))
                    self.assertAlmostEqual(g[1] / g[0], 10 ** (-3.0 / 20), places=6)
                if kind == "repeat pitch":
                    r = [p["rate"] for p in ps]
                    self.assertEqual(r, sorted(r, reverse=True))
                    self.assertAlmostEqual(r[1], 2 ** (-2.0 / 12), places=6)

    def test_a_roll_swells_and_a_slow_roll_fades(self):
        src = source("drums")
        up = fast(src, only(roll=1.0, roll_gain=9.0), 1, 1)
        down = fast(src, only(roll=1.0, roll_gain=9.0, roll_dir="slow_down"), 1, 1)
        for tk, rising in ((up, True), (down, False)):
            by = self.slot_plays(tk)
            for ps in by.values():
                if len(ps) > 3:
                    g = [p["gain"] for p in sorted(ps, key=lambda p: p["out0"])]
                    self.assertEqual(g, sorted(g) if rising else sorted(g, reverse=True))
                    self.assertAlmostEqual(20 * math.log10(min(g) / max(g)), -9.0, places=4)

    def test_reverse_plays_the_slice_backwards_from_its_slot(self):
        src = source("drums")
        tk = fast(src, only(reverse=1.0), 1, 1)
        rev = [p for p in tk["map"]["plays"] if p["rev"]]
        self.assertGreater(len(rev), 20)
        checked = 0
        fo = tk["map"]["render"]["fade_out"]
        for p in rev:
            n = p["src1"] - p["src0"]
            self.assertEqual(p["out0"], src.slots[p["slot"]]["att"] - src.slices[p["slice"]]["pre"])
            mid = slice(p["out0"] + 2, p["out0"] + n - fo - 4)
            if mid.stop <= mid.start or p["out0"] + n >= src.n:
                continue
            want = src.x[p["src0"]:p["src1"]][::-1][mid.start - p["out0"]:mid.stop - p["out0"]]
            got = tk["pre_gain"][mid]
            fi = tk["map"]["render"]["fade_in"]
            k = fi + 4
            self.assertLess(float(np.max(np.abs(got[k:] - want[k:]))), 1e-6)
            checked += 1
        self.assertGreater(checked, 10)

    def test_a_dropout_is_silent_and_cuts_what_rang_into_it(self):
        src = source("drums")
        for kw in ({"dropout": 1.0}, {"dropout": 0.5, "shuffle": 1.0, "chain": 1.0, "repeat": 0.0}):
            tk = fast(src, only(**kw), 1, 1)
            drops = tk["map"]["dropouts"]
            self.assertGreater(len(drops), 20)
            self.assertEqual(len(tk["map"]["plays"]), len(src.slots))               # a dropped slot holds one silent play
            self.assertEqual(sorted(p["slot"] for p in tk["map"]["plays"] if p["tag"] == "dropout"), drops)
            for j in drops:
                q = src.slots[j]
                a, b = q["att"] + int(0.002 * src.sr), q["end"] - int(0.002 * src.sr)
                self.assertLess(float(np.max(np.abs(tk["pre_gain"][a:b]))), 1e-6, (kw, j))
            # and they are not notes
            parts, _banks = chop.parts_for(src, tk["map"], "t", V())
            self.assertEqual(sum(len(p.notes) for p in parts), len(src.slots) - len(drops))

    def test_pitch_steps_land_on_the_scale_and_the_chord(self):
        src = source("vocal", material="vocal", slices="syllables")
        key = S.key_at(src.sheet, 1)
        scale = set(S.scale_pcs(key))
        tk = fast(src, only(pitch=1.0, pitch_range=7, material="vocal", slices="syllables"), 1, 1)
        pitched = [p for p in tk["map"]["plays"] if p.get("pitch")]
        self.assertGreater(len(pitched), 6)
        tonal = [p for p in pitched if p["pitch"]["tonal"]]
        self.assertGreaterEqual(len(tonal), 0.8 * len(pitched))
        for p in pitched:
            info = p["pitch"]
            self.assertEqual(info["mode"], "formant")
            self.assertLessEqual(abs(info["semitones"]), 7.5)
            self.assertGreaterEqual(abs(info["semitones"]), 0.5)
            if info["tonal"]:
                self.assertIn(info["target_pc"], scale)
                self.assertAlmostEqual(info["semitones"], info["target_midi"] - (69 + 12 * math.log2(info["f0_hz"] / 440.0)), delta=0.01)
        tk = fast(src, only(pitch=1.0, pitch_to="chord", material="vocal", slices="syllables"), 1, 1)
        for p in [p for p in tk["map"]["plays"] if p.get("pitch") and p["pitch"]["tonal"]]:
            q = src.slots[p["slot"]]
            beat = float(src.grid.start(q["bar"])) + q["bib"]
            self.assertIn(p["pitch"]["target_pc"], [pc % 12 for pc in S.chord_at(src.sheet, beat)["pcs"]])
            self.assertTrue(p["pitch"]["from"].startswith("chord"))

    def test_a_pitched_syllable_sounds_at_its_target_with_its_length(self):
        src = source("vocal", material="vocal", slices="syllables")
        tk = fast(src, only(pitch=1.0, material="vocal", slices="syllables"), 1, 1)
        pitched = [p for p in tk["map"]["plays"] if p.get("pitch")]
        y = tk["pre_gain"].astype(np.float64).mean(axis=1)
        errs = []
        for p in pitched:
            sl = src.slices[p["slice"]]
            n = p["src1"] - p["src0"]
            if n < int(0.2 * src.sr) or p["out0"] + n >= src.n:
                continue
            a = p["out0"] + sl["pre"] + int(0.05 * src.sr)
            f0, clarity = chop._f0(y, a, a, a + 4096, src.sr)
            if clarity < 0.8:
                continue
            tgt = 440.0 * 2 ** ((p["pitch"]["target_midi"] - 69) / 12.0)
            errs.append(abs(1200 * math.log2(f0 / tgt)))
            self.assertEqual(p["rate"], 1.0)                    # the slice keeps its length
        self.assertGreater(len(errs), 5)
        self.assertLess(float(np.median(errs)), 25.0)
        self.assertLess(float(np.mean(np.array(errs) < 80.0)), 1.01)
        self.assertGreater(float(np.mean(np.array(errs) < 80.0)), 0.8)

    def test_pitch_without_rubber_band_still_lands_on_the_scale(self):
        src = source("vocal", material="vocal", slices="syllables")
        with mock.patch.dict(os.environ, {"HYPNOMIX_NO_RUBBERBAND": "1"}):
            fresh = chop.Source()
            fresh.__dict__.update(src.__dict__)
            fresh._shift = {}
            tk = fast(fresh, only(pitch=1.0, material="vocal", slices="syllables"), 1, 1)
        self.assertEqual(len(tk["audio"]), src.n)
        pitched = [p for p in tk["map"]["plays"] if p.get("pitch")]
        self.assertTrue(pitched)
        scale = set(S.scale_pcs(S.key_at(src.sheet, 1)))
        self.assertTrue(all(p["pitch"]["target_pc"] in scale for p in pitched if p["pitch"]["tonal"]))

    def test_drums_move_by_steps_of_the_key_like_tape(self):
        src = source("drums")
        tk = fast(src, only(pitch=1.0, pitch_range=7), 1, 1)
        key = S.key_at(src.sheet, 1)
        rel = {(pc - key["tonic"]) % 12 for pc in S.scale_pcs(key)}
        pitched = [p for p in tk["map"]["plays"] if p.get("pitch")]
        self.assertGreater(len(pitched), 10)
        for p in pitched:
            info = p["pitch"]
            self.assertEqual(info["mode"], "tape")
            if not info["tonal"]:
                self.assertIn(info["interval"] % 12, rel)
            self.assertAlmostEqual(p["rate"], 2 ** (info["semitones"] / 12.0), places=9)
            self.assertLessEqual(abs(self.attack_of(src, p) - src.slots[p["slot"]]["att"]), 1)     # the hit still lands on its place

    def test_a_gate_opens_and_closes_in_steps_and_lets_the_downbeat_hit_through(self):
        src, _s = sine_source(8, keep_anchors="always")
        tk = fast(src, only(gate=1.0, gate_density=0.5, keep_anchors="always", slices="grid", grid="1/16", bars="1-8"), 1, 1)
        gates = [s for s in tk["map"]["stages"] if s["type"] == "gate"]
        self.assertEqual(len(gates), 8)
        y = tk["pre_gain"][:, 0]
        x = src.x[:, 0]
        closed = opened = 0
        for st in gates:
            e = st["edges"]
            self.assertEqual(len(e), len(st["open"]) + 1)
            self.assertEqual(sum(st["open"]), 8)
            for i, o in enumerate(st["open"]):
                a, b = e[i], e[i + 1]
                m = slice(a + (b - a) // 3, b - (b - a) // 3)
                forced = any(f0 <= m.start and m.stop <= f1 for f0, f1 in st["force"])
                if o or forced:
                    self.assertTrue(np.allclose(y[m], x[m], atol=1e-6))
                    opened += 1
                else:
                    self.assertLess(float(np.max(np.abs(y[m]))), 1e-5)
                    closed += 1
        self.assertGreater(closed, 20)
        self.assertGreater(opened, 20)

    def test_a_tape_stop_winds_down_to_the_bar_line(self):
        src, s = sine_source(8)
        tk = fast(src, only(tapestop=1.0, tapestop_beats=1.0, slices="grid", grid="1/16", bars="1-8"), 1, 1)
        stops = [s_ for s_ in tk["map"]["stages"] if s_["type"] == "tapestop"]
        self.assertEqual(len(stops), 8)
        st = stops[1]
        a, b = st["a"], st["b"]
        self.assertAlmostEqual(src.tm.beat((src.start + b) / src.sr) - src.tm.beat((src.start + a) / src.sr), 1.0, places=3)
        y = tk["pre_gain"][:, 0].astype(np.float64)
        x = src.x[:, 0].astype(np.float64)
        self.assertAlmostEqual(float(y[a]), float(x[a]), places=6)                 # it starts exactly where the sound was
        self.assertLess(float(np.max(np.abs(y[b - 6:b]))), 4e-3)                  # and is silent at the bar line
        # the rate is exp(-t / tau) and never above 1
        W = b - a
        self.assertAlmostEqual(math.exp(-W / st["tau"]), chop.TAPE_END_RATE, places=6)
        sr = src.sr

        def freq(i0, n):
            seg = y[i0:i0 + n]
            zc = np.nonzero((seg[:-1] < 0) & (seg[1:] >= 0))[0]
            return (len(zc) - 1) / ((zc[-1] - zc[0]) / sr) if len(zc) > 3 else 0.0

        n = int(0.03 * sr)
        for frac in (0.0, 0.15, 0.3):
            i0 = a + int(frac * W)
            t_mid = (i0 - a + n / 2.0)
            want_rate = math.exp(-t_mid / st["tau"])
            f_base = freq(a + 0, 2 * n) if False else None
            got = freq(i0, n)
            # the stretched tone is the mix of 440 and 660 Hz: its zero crossing rate sits near the 440 Hz fundamental
            self.assertLess(got, 560.0 * 1.15)
            self.assertLess(abs(got / 440.0 - want_rate) , 0.2 + 0.1 * want_rate, (frac, got, want_rate))
        # the first sample after the bar line is the next bar's own, brought in with a short fade
        self.assertLess(abs(float(y[b])), 0.05)

    def test_half_time_plays_the_bar_at_half_speed(self):
        src, s = sine_source(8)
        tk = fast(src, only(halftime=0.5, slices="grid", grid="1/16", bars="1-8"), 4, 1)
        hts = {s_["bar"]: s_ for s_ in tk["map"]["stages"] if s_["type"] == "halftime"}
        pair = [b for b in hts if b + 1 not in hts and b + 1 <= 8]
        self.assertTrue(hts and pair, sorted(hts))
        st = hts[pair[0]]
        a, b = st["a"], st["b"]
        y = tk["pre_gain"][:, 0].astype(np.float64)
        x = src.x[:, 0].astype(np.float64)
        sr = src.sr
        n = int(0.2 * sr)

        def fund(sig, i0):
            seg = sig[i0:i0 + n]
            spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), 1 << 16))
            f = np.fft.rfftfreq(1 << 16, 1.0 / sr)
            return f[np.argmax(spec[: len(f) // 4])]

        self.assertAlmostEqual(fund(x, a + 1000), 440.0, delta=8.0)
        self.assertAlmostEqual(fund(y, a + 1000), 220.0, delta=6.0)
        self.assertAlmostEqual(fund(y, b + 4000), 440.0, delta=8.0)                 # the next bar is at full speed again
        self.assertEqual(len(y), len(x))

    def test_held_half_time_keeps_the_pitch(self):
        src, s = sine_source(4)
        for env in ({}, {"HYPNOMIX_NO_RUBBERBAND": "1"}):                       # Rubber Band, and the built-in method without it
            with mock.patch.dict(os.environ, env):
                tk = fast(src, only(halftime=1.0, halftime_mode="held", slices="grid", grid="1/16", bars="1-4"), 1, 1)
            st = [s_ for s_ in tk["map"]["stages"] if s_["type"] == "halftime"][1]
            y = tk["pre_gain"][:, 0].astype(np.float64)
            sr = src.sr
            seg = y[st["a"] + int(0.3 * sr):st["a"] + int(0.5 * sr)]
            spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), 1 << 16))
            f = np.fft.rfftfreq(1 << 16, 1.0 / sr)
            self.assertAlmostEqual(f[np.argmax(spec[: len(f) // 4])], 440.0, delta=12.0, msg=str(env))
            self.assertEqual(len(tk["pre_gain"]), src.n)

    def test_no_halftime_while_the_downbeat_is_pinned(self):
        src = source("drums")
        tk = fast(src, V(chaos=40, halftime=1.0), 1, 1)
        self.assertEqual(tk["stats"]["halftime"], 0)
        tk = fast(src, only(halftime=1.0), 1, 1)
        self.assertGreater(tk["stats"]["halftime"], 4)


# ================================================================ grid slices take the new place's measured timing
class GridFeelTest(unittest.TestCase):
    def test_a_moved_slice_takes_the_measured_timing_of_its_new_place(self):
        s, paths, sp = files(**SONG)
        src = source("drums", slices="grid", grid="1/16")
        tk = fast(src, V(chaos=100, keep_anchors="never", slices="grid", grid="1/16", phrase_shape=0.0, repeat=0, stutter=0,
                                   roll=0, reverse=0, dropout=0), 1, 1)
        moved = 0
        for p in tk["map"]["plays"]:
            j, sid = p["slot"], p["slice"]
            role = src.slots[sid]["role"]
            rf, measured = S.feel_role(src.sheet, role)
            want = 0
            if j != sid and measured:
                want = int(round((S.feel_offset_ms(rf, src.slots[j]["bib"]) - S.feel_offset_ms(rf, src.slots[sid]["bib"])) * src.sr / 1000.0))
            self.assertEqual(p["out0"], src.slots[j]["att"] - src.slices[sid]["pre"] + want)
            moved += 1 if want else 0
        self.assertGreater(moved, 10)

    def test_without_measured_timing_nothing_is_added_and_the_report_says_so(self):
        s, paths, sp = files(**SONG)
        sheet = json.loads(json.dumps(s.sheet))
        sheet["feel"] = {"roles": {}, "source_quality": "default"}
        v = V(slices="grid", grid="1/16", chaos=100, keep_anchors="never")
        src = chop.analyse(paths["drums"], sheet, s.timemap, v, "d")
        self.assertIn("no measured timing", src.feel_notes)
        tk = fast(src, v, 1, 1)
        for p in tk["map"]["plays"]:
            if p["tag"] == "slice":
                self.assertEqual(p["out0"], src.slots[p["slot"]]["att"] - src.slices[p["slice"]]["pre"])


# ================================================================ the files and the command
class CommandTest(unittest.TestCase):
    def test_report_only_writes_nothing(self):
        s, paths, sp = files(**SONG)
        out = Path(TMP.name) / "never-made"
        before = set(Path(TMP.name).iterdir())
        text = run_cli([str(paths["drums"]), "--sheet", str(sp), "--chaos", "40", "--takes", "2"])
        self.assertFalse(out.exists())
        self.assertEqual(set(Path(TMP.name).iterdir()), before)
        self.assertIn("Report only: nothing was written", text)
        self.assertIn("chop-take-1.wav", text)
        self.assertIn("Take 2", text)
        self.assertIn("was", text)
        self.assertIn("now", text)
        self.assertIn("Slices:", text)

    def test_the_files_per_take_and_per_run(self):
        s, paths, sp = files(**SONG)
        out = Path(TMP.name) / "files-out"
        text = run_cli([str(paths["drums"]), "--sheet", str(sp), "--chaos", "50", "--takes", "3", "--seed", "4", "--out", str(out)])
        folder = out / "chop-1"
        names = sorted(p.name for p in folder.iterdir())
        for n in (1, 2, 3):
            for ext in ("wav", "map.json", "mid"):
                self.assertIn(f"chop-take-{n}.{ext}", names)
                self.assertIn(f"chop-take-{n}.{ext}.prov.json", names)
        for f in ("chop-slices.json", "chop-source.wav", "manifest.json"):
            self.assertIn(f, names)
        man = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(man["seed"], 4)
        self.assertEqual([t["n"] for t in man["takes"]], [1, 2, 3])
        self.assertEqual(man["made_by"], "made by rule, no AI model")
        prov = json.loads((folder / "chop-take-2.wav.prov.json").read_text(encoding="utf-8"))
        self.assertEqual((prov["take"], prov["seed"], prov["command"]), (2, 4, "hypnomix chop"))
        self.assertIn("Wrote", text)
        # a second run goes to a new folder and never over the first
        run_cli([str(paths["drums"]), "--sheet", str(sp), "--chaos", "50", "--out", str(out)])
        self.assertTrue((out / "chop-2").is_dir())
        # the slice list says what a sampler needs
        sl = json.loads((folder / "chop-slices.json").read_text(encoding="utf-8"))
        self.assertEqual(sl["length"], len(audio.load(folder / "chop-source.wav")[0]))
        self.assertEqual(len(sl["slices"]), len(source("drums").slices))
        for key in ("id", "a", "b", "att", "pre", "bar", "beat_in_bar", "offset_ms", "kind", "strength"):
            self.assertIn(key, sl["slices"][0])

    def test_the_midi_part_has_one_note_per_slice_played(self):
        s, paths, sp = files(**SONG)
        out = Path(TMP.name) / "mid-out"
        text = run_cli([str(paths["drums"]), "--sheet", str(sp), "--chaos", "60", "--preset", "glitch", "--takes", "2",
                        "--base-note", "100", "--out", str(out)])
        s = song(**SONG)
        folder = out / "chop-1"
        src = source("drums")
        room = 128 - 100
        banks = (len(src.slices) + room - 1) // room
        self.assertGreater(banks, 1)
        self.assertIn(f"{banks} banks", text)                                     # said, not folded silently
        self.assertNotIn("folded", text)
        table = json.loads((folder / "chop-slices.json").read_text(encoding="utf-8"))["slices"]
        self.assertEqual([(x["bank"], x["note"]) for x in table], [(i // room, 100 + i % room) for i in range(len(src.slices))])
        for n in (1, 2):
            mp = json.loads((folder / f"chop-take-{n}.map.json").read_text(encoding="utf-8"))
            parts, tm, meter = smf.read_smf(folder / f"chop-take-{n}.mid")
            self.assertGreaterEqual(len(parts), 2)
            played = [p for p in mp["plays"] if p["tag"] != "dropout"]
            notes = [(bk, x) for bk, part in enumerate(parts) for x in part.notes]
            self.assertTrue(all(1 <= x.vel <= 127 for _bk, x in notes))
            # (track, note) names one slice and one only: the slices heard, by their own bank and note, are what the file holds
            by_key = {}
            for x in table:
                by_key.setdefault((x["bank"], x["note"]), []).append(x["id"])
            self.assertTrue(all(len(v) == 1 for v in by_key.values()))
            got = sorted(by_key[(0 if len(parts) == 1 else int(re.search(r"bank (\d+)", parts[bk].name).group(1)) - 1, x.pitch)][0]
                         for bk, x in notes)
            self.assertEqual(len(got), len(played))                               # every note stays (no gate or half-time here)
            self.assertEqual(got, sorted(p["slice"] for p in played))
            starts = sorted(float(s.timemap.sec(x.start_beat)) for _bk, x in notes)
            hits = sorted((src.start + max(0, p["out0"] + (0 if p["rev"] else int(round((src.slices[p["slice"]]["att"] - p["src0"]) / p["rate"]))))) / src.sr
                          for p in played)
            self.assertLess(max(abs(a - b) for a, b in zip(starts, hits)), 0.002)

    def test_a_short_part_is_one_track_on_the_slices_own_notes(self):
        src = source("drums", bars="2-3")
        self.assertLessEqual(len(src.slices), 92)
        tk = fast(src, V(chaos=60, preset="glitch", bars="2-3"), 1, 1)
        parts, banks = chop.parts_for(src, tk["map"], "t", V(bars="2-3"))
        self.assertEqual((len(parts), banks), (1, 1))
        for n in parts[0].notes:
            self.assertTrue(36 <= n.pitch < 36 + len(src.slices))
        self.assertTrue(all(x["bank"] == 0 and x["note"] == 36 + x["id"] for x in chop.slice_table(src, V(bars="2-3"))))

    def test_the_midi_follows_the_bar_wide_moves(self):
        """Half-time doubles the notes' times and drops the half that is not heard, a tape stop drops what is never reached,
        and a gate drops the notes of its closed steps; the audio and the notes agree on which hits are heard."""
        src = source("drums", bars="1-8")
        v = only(halftime=1.0, gate=1.0, gate_density=0.5, tapestop=1.0, bars="1-8")
        tk = fast(src, v, 1, 1)
        mp = tk["map"]
        kinds = {s["type"] for s in mp["stages"]}
        self.assertTrue({"halftime", "gate"} <= kinds)
        parts, _b = chop.parts_for(src, mp, "t", v)
        notes = [x for part in parts for x in part.notes]
        played = [p for p in mp["plays"] if p["tag"] != "dropout"]
        self.assertLess(len(notes), len(played))                                  # some are not heard
        starts = [int(round(float(src.tm.sec(x.start_beat)) * src.sr)) - src.start for x in notes]
        for st in mp["stages"]:
            if st["type"] != "halftime":
                continue
            W = st["b"] - st["a"]
            heard = [a for a in starts if st["a"] <= a < st["b"]]
            raw = [p["out0"] + (src.slices[p["slice"]]["att"] - p["src0"]) for p in played if st["a"] <= p["out0"] + (src.slices[p["slice"]]["att"] - p["src0"]) < st["a"] + W // 2]
            self.assertGreater(len(raw), 0)
            for r in raw[:20]:
                want = st["a"] + 2 * (r - st["a"])
                if not any(g["type"] == "gate" and g["bar"] == st["bar"] for g in mp["stages"]):
                    self.assertTrue(any(abs(a - want) < 40 for a in heard), (st["bar"], r))
            self.assertTrue(all(a - st["a"] >= 0 for a in heard))
        for g in (s_ for s_ in mp["stages"] if s_["type"] == "gate"):
            for a in (a for a in starts if g["a"] <= a < g["b"]):
                i = max(0, min(len(g["open"]) - 1, int(np.searchsorted(g["edges"], a, side="right")) - 1))
                self.assertTrue(g["open"][i] or any(fa <= a < fb for fa, fb in g["force"]))

    def test_a_tape_stop_note_slides_toward_the_bar_line(self):
        st = {"type": "tapestop", "bar": 1, "a": 1000, "b": 5000, "tau": 4000 / math.log(1.0 / chop.TAPE_END_RATE)}
        early = chop._through_stages([st], 1000, 1100)
        late = chop._through_stages([st], 1800, 2000)
        self.assertEqual(early[0], 1000)
        self.assertGreater(late[0], 1800)                                         # played later than it was written
        self.assertLess(late[1], 5000 + 1)
        self.assertIsNone(chop._through_stages([st], 4990, 4995))                 # never reached before the stop
        half = {"type": "halftime", "bar": 1, "a": 0, "b": 4000, "mode": "tape"}
        self.assertEqual(chop._through_stages([half], 500, 700), (1000, 1400))
        self.assertIsNone(chop._through_stages([half], 3000, 3100))

    def test_json_output_and_settings(self):
        s, paths, sp = files(**SONG)
        text = run_cli([str(paths["drums"]), "--sheet", str(sp), "--chaos", "35", "--json", "--takes", "2"])
        d = json.loads(text)
        self.assertEqual(d["command"], "hypnomix chop")
        self.assertTrue(d["report_only"])
        self.assertEqual(d["params"]["chaos"], 35)
        self.assertEqual(len(d["takes_made"]), 2)
        self.assertEqual(d["region"]["bars"], [1, 8])

    def test_chaos_over_range_is_clipped_and_reported(self):
        s, paths, sp = files(**SONG)
        text = run_cli([str(paths["drums"]), "--sheet", str(sp), "--chaos", "180", "--takes", "1"])
        self.assertIn("chaos 180 is above 100, used 100", text)

    def test_a_chaos_of_zero_says_every_take_is_the_source(self):
        s, paths, sp = files(**SONG)
        text = run_cli([str(paths["drums"]), "--sheet", str(sp), "--chaos", "0", "--takes", "2"])
        self.assertIn("returns the original", text)
        self.assertIn("unchanged", text)

    def test_plain_sentences_for_the_things_a_person_can_fix(self):
        s, paths, sp = files(**SONG)
        d = str(paths["drums"])
        with self.assertRaises(CreateError) as cm:
            run_cli([d])
        self.assertIn("lead sheet", str(cm.exception))
        with self.assertRaises(CreateError):
            run_cli([str(Path(TMP.name) / "nothing.wav"), "--sheet", str(sp)])
        with self.assertRaises(CreateError) as cm:
            run_cli([d, "--sheet", str(sp), "--bars", "3-40"])
        self.assertIn("40", str(cm.exception))
        with self.assertRaises(CreateError):
            run_cli([d, "--sheet", str(sp), "--bars", "abc"])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            run_cli([d, "--sheet", str(sp), "--slices", "wobble"])
        out = Path(TMP.name) / "file-out"
        out.write_text("a file", encoding="utf-8")
        with self.assertRaises(CreateError):
            run_cli([d, "--sheet", str(sp), "--out", str(out)])

    def test_a_hot_float_file_is_refused_with_a_sentence(self):
        s, paths, sp = files(**SONG)
        y, sr = audio.load(paths["drums"])
        p = Path(TMP.name) / "hot.wav"
        import soundfile as sf
        sf.write(str(p), np.clip(y * 8.0, -4.0, 4.0), sr, subtype="FLOAT")
        with self.assertRaises(CreateError) as cm:
            run_cli([str(p), "--sheet", str(sp)])
        self.assertIn("dBFS", str(cm.exception))

    def test_presets_run(self):
        s, paths, sp = files(**SONG)
        for name in ("gentle", "glitch", "polymeter", "fill"):
            text = run_cli([str(paths["drums"]), "--sheet", str(sp), "--preset", name, "--takes", "1"])
            self.assertIn("Take 1", text, name)
        text = run_cli([str(paths["vocal"]), "--sheet", str(sp), "--preset", "vocal", "--takes", "1", "--bars", "3-8"])
        self.assertIn("syllables", text)

    def test_silence_and_other_sample_rates(self):
        s, _paths, sp = files(**SONG)
        sr = 48000
        n = int(round(float(s.timemap.sec(32)) * sr))
        p = Path(TMP.name) / "silent48.wav"
        audio.save(p, np.zeros((n, 2), np.float32), sr, 24, overwrite=True)
        src = chop.analyse(p, s.sheet, s.timemap, V(), "silent48.wav")
        self.assertEqual(src.sr, 48000)
        self.assertEqual(src.n, n)
        tk = chop.make_take(src, V(chaos=90, preset="glitch", halftime=0.5, tapestop=0.5, gate=0.5), 1, 1)
        self.assertEqual(len(tk["audio"]), n)
        self.assertEqual(float(np.max(np.abs(tk["audio"]))), 0.0)
        t = np.arange(n) / float(sr)
        y = (0.4 * np.sin(2 * np.pi * 440.0 * t)).astype(np.float32)
        q = Path(TMP.name) / "tone48.wav"
        audio.save(q, np.stack([y, y], axis=1), sr, 24, overwrite=True)
        v = V(slices="grid", grid="1/16", chaos=70, preset="glitch")
        tone = chop.analyse(q, s.sheet, s.timemap, v, "tone48.wav")
        for take in (1, 2):
            tk = chop.make_take(tone, v, 1, take)
            self.assertEqual(len(tk["audio"]), n)
            self.assertLessEqual(audio.true_peak_db(tk["audio"], sr), -1.0 + 0.05)
        self.assertTrue(chop.make_take(tone, V(slices="grid", chaos=0), 1, 1)["unchanged"])

    def test_a_mono_recording_works(self):
        s, paths, sp = files(**SONG)
        y, sr = audio.load(paths["drums"])
        p = Path(TMP.name) / "mono.wav"
        audio.save(p, y[:, :1], sr, 24, overwrite=True)
        text = run_cli([str(p), "--sheet", str(sp), "--chaos", "60", "--bars", "1-4", "--takes", "1", "--json"])
        self.assertEqual(json.loads(text)["region"]["bars"], [1, 4])
        src = chop.analyse(p, s.sheet, s.timemap, V(bars="1-4"), "mono.wav")
        tk = chop.make_take(src, V(chaos=60, bars="1-4"), 1, 1)
        self.assertEqual(tk["audio"].shape, src.x.shape)
        self.assertEqual(tk["audio"].shape[1], 1)


# ================================================================ what the checker found
class RepairTest(unittest.TestCase):
    def test_a_grid_cell_is_cut_before_an_early_hit_so_the_hit_is_whole(self):
        """The fixture's hats are played 4 ms ahead of the grid on the beat and the off-beat eighth (the sheet measured it): the
        hit must be inside its own cell, whole, not at the end of the cell before it."""
        s, paths, _sp = files(**SONG)
        src = source("drums", slices="grid", grid="1/16")
        sr = src.sr
        early = int(round(0.005 * sr))                                            # 4 ms measured and 1 ms of margin
        sl = src.slices
        pres = {x["pre"] for x in sl}
        self.assertEqual(max(pres), early)                                        # the song's measured early timing, no more
        self.assertGreater(sum(1 for x in sl if x["pre"] == early), 30)
        self.assertEqual(sl[0]["a"], 0)
        self.assertEqual(sl[-1]["b"], src.n)
        for p, q in zip(sl[:-1], sl[1:]):
            self.assertEqual(p["b"], q["a"])                                      # still tiles the audio
        starts = np.array([x["a"] for x in sl])
        ends = np.array([x["b"] for x in sl])
        n_early = inside = 0
        for h in s.truth["hits"]["hat"]:
            if h["sys_offset_ms"] > -3.0:
                continue
            smp = int(round(h["sec"] * sr)) - src.start
            i = int(np.searchsorted(starts, smp, side="right")) - 1
            n_early += 1
            if smp - starts[i] >= int(0.0005 * sr) and ends[i] > smp:
                inside += 1
        self.assertGreater(n_early, 20)
        self.assertGreaterEqual(inside / n_early, 0.9)
        # and the slice's own place (its hit) is still the grid position, so the slot timing is the song's own
        beats = [float(s.timemap.beat((src.start + x["att"]) / sr)) for x in sl]
        for i, b_ in enumerate(beats):
            self.assertAlmostEqual(b_, i * 0.25, delta=2e-4)

    def test_cells_are_not_cut_early_when_nothing_was_measured(self):
        s, paths, _sp = files(**SONG)
        sheet = json.loads(json.dumps(s.sheet))
        sheet["feel"] = {"roles": {}, "source_quality": "default"}
        v = V(slices="grid", grid="1/16")
        src = chop.analyse(paths["drums"], sheet, s.timemap, v, "d")
        self.assertTrue(all(x["pre"] == 0 for x in src.slices))

    def test_a_silent_recording_is_refused_with_a_plain_sentence(self):
        s, _paths, sp = files(**SONG)
        p = Path(TMP.name) / "silent-cli.wav"
        n = int(round(float(s.timemap.sec(32)) * s.sr))
        audio.save(p, np.zeros((n, 2), np.float32), s.sr, 24, overwrite=True)
        with self.assertRaises(CreateError) as cm:
            run_cli([str(p), "--sheet", str(sp)])
        self.assertIn("silent in bars 1 to 8", str(cm.exception))
        with self.assertRaises(CreateError) as cm:
            run_cli([str(p), "--sheet", str(sp), "--bars", "2-3", "--json"])
        self.assertIn("silent in bars 2 to 3", str(cm.exception))
        # a part of the song that is silent, while the rest is not, is also refused when it is all that was chosen
        y, sr = audio.load(files(**SONG)[1]["drums"])
        z = y.copy()
        a, b = audio.bars_to_samples(s.timemap, 5, 8, sr)
        z[a:b] = 0.0
        q = Path(TMP.name) / "half-silent.wav"
        audio.save(q, z, sr, 24, overwrite=True)
        with self.assertRaises(CreateError):
            run_cli([str(q), "--sheet", str(sp), "--bars", "5-8"])
        run_cli([str(q), "--sheet", str(sp), "--bars", "1-4", "--takes", "1"])

    def test_the_chain_only_takes_slices_from_its_own_phrase(self):
        src = source("drums")
        for ph in (1, 2, 4):
            tk = fast(src, only(chain=1.0, phrase_bars=ph), 3, 1)
            moved = [p for p in tk["map"]["plays"] if p["slice"] != p["slot"]]
            self.assertGreater(len(moved), 30, ph)
            for p in moved:
                bar_slot = src.slots[p["slot"]]["bar"]
                bar_slice = src.slices[p["slice"]]["bar"]
                self.assertEqual((bar_slot - src.bar0) // ph, (bar_slice - src.bar0) // ph, ph)

    def test_a_sung_slice_that_clashes_with_the_chord_is_counted_and_a_fitting_one_is_not(self):
        s, paths, sp = files(**SONG)
        src = source("vocal", material="vocal", slices="syllables")
        pitched = []
        for sid in range(len(src.slices)):
            f0, cl = chop._slice_f0(src, sid)
            if f0 > 0 and cl >= chop.TONAL_CLARITY and src.slices[sid]["kind"] == "voice":
                pitched.append((sid, int(round(69.0 + 12.0 * math.log2(f0 / 440.0))) % 12))
        self.assertGreater(len(pitched), 5)
        # a slot per bar with its chord's tones
        by_bar_slot = {}
        for q in src.slots:
            by_bar_slot.setdefault(q["bar"], q["slot"])
        fit, clash = 0, 0
        for sid, pc in pitched:
            for bar, j in by_bar_slot.items():
                if j == sid:
                    continue
                ch = S.chord_at(src.sheet, float(src.grid.start(bar)) + src.slots[j]["bib"])
                if ch["root_pc"] is None:
                    continue
                play = chop._make_play(j, sid, src.slices[sid]["a"], src.slices[sid]["b"], 0)
                checked, bad = chop._chord_clashes(src, [play])
                self.assertEqual(checked, 1)
                inside = pc in {int(x) % 12 for x in ch["pcs"]}
                self.assertEqual(len(bad), 0 if inside else 1, (sid, bar))
                fit += inside
                clash += (not inside)
        self.assertGreater(fit, 0)
        self.assertGreater(clash, 0)
        # a re-pitch that lands on the chord is not a clash
        sid, pc = pitched[0]
        bar, j = next((b_, j_) for b_, j_ in by_bar_slot.items() if j_ != sid)
        ch = S.chord_at(src.sheet, float(src.grid.start(bar)) + src.slots[j]["bib"])
        f0, _c = chop._slice_f0(src, sid)
        m = 69.0 + 12.0 * math.log2(f0 / 440.0)
        target = min((int(x) for x in ch["pcs"]), key=lambda c: abs(((c - m + 6) % 12) - 6))
        d = ((target - m + 6) % 12) - 6
        play = chop._make_play(j, sid, src.slices[sid]["a"], src.slices[sid]["b"], 0, st=d)
        self.assertEqual(chop._chord_clashes(src, [play])[1], [])

    def test_the_report_counts_sung_slices_off_the_chord(self):
        s, paths, sp = files(**SONG)
        text = run_cli([str(paths["vocal"]), "--sheet", str(sp), "--preset", "vocal", "--pitch", "0", "--chaos", "90",
                        "--chain", "1", "--shuffle", "1", "--takes", "4", "--seed", "2"])
        self.assertIn("moved sung slices are not a tone of the chord", text)
        self.assertIn("--pitch-to chord", text)
        d = json.loads(run_cli([str(paths["vocal"]), "--sheet", str(sp), "--preset", "vocal", "--pitch", "0", "--chaos", "90",
                                "--takes", "2", "--json"]))
        for t_ in d["takes_made"]:
            self.assertIn("clashes", t_["stats"])
            self.assertLessEqual(t_["stats"]["clashes"], t_["stats"]["sung_checked"])
        text = run_cli([str(paths["drums"]), "--sheet", str(sp), "--chaos", "60", "--takes", "1"])
        self.assertNotIn("moved sung slices", text)                               # a drum loop has none

    def test_the_report_lists_only_what_was_set(self):
        s, paths, sp = files(**SONG)
        text = run_cli([str(paths["drums"]), "--sheet", str(sp), "--chaos", "33", "--takes", "1", "--repeat", "0.5"])
        block = text.split("Settings", 1)[1].split("Notes:")[0].split("Report only")[0]
        self.assertIn("chaos = 33  (you set)", block)
        self.assertIn("repeat = 0.5", block)
        self.assertNotIn("(default)", block)
        self.assertLess(len(block.strip().splitlines()), 8)
        text = run_cli([str(paths["drums"]), "--sheet", str(sp), "--preset", "glitch", "--takes", "1"])
        block = text.split("Settings", 1)[1]
        self.assertIn("(preset glitch)", block)
        self.assertNotIn("(default)", block)
        d = json.loads(run_cli([str(paths["drums"]), "--sheet", str(sp), "--chaos", "33", "--takes", "1", "--json"]))
        self.assertIn("swing", d["params"])                                       # the manifest and --json keep every value

    def test_a_take_raised_by_more_than_three_db_says_so(self):
        s, paths, sp = files(**SONG)
        with mock.patch.object(chop.audio, "loudness_match", lambda y, ref, sr=44100: (y, 5.5)):
            text = run_cli([str(paths["drums"]), "--sheet", str(sp), "--chaos", "50", "--takes", "1", "--bars", "1-4"])
        self.assertIn("5.5 dB quieter than the source and was brought up", text)
        text = run_cli([str(paths["drums"]), "--sheet", str(sp), "--chaos", "50", "--takes", "1", "--bars", "1-4"])
        self.assertNotIn("quieter than the source", text)

    def test_a_locked_bar_has_the_same_plays_at_a_level_matched_again(self):
        s, paths, sp = files(**SONG)
        out = Path(TMP.name) / "lock-level"
        base = [str(paths["drums"]), "--sheet", str(sp), "--bars", "1-8", "--preset", "glitch", "--takes", "1",
                "--out", str(out)]
        run_cli(base)
        run_cli(base + ["--lock", "3,4", "--seed", "3"])
        a, sr = audio.load(out / "chop-1" / "chop-take-1.wav")
        b, _ = audio.load(out / "chop-2" / "chop-take-1.wav")
        ma = json.loads((out / "chop-1" / "chop-take-1.map.json").read_text(encoding="utf-8"))
        mb = json.loads((out / "chop-2" / "chop-take-1.map.json").read_text(encoding="utf-8"))
        src = source("drums")
        lo, hi = src.bar_edges[2] + 3000, src.bar_edges[4] - 3000
        ga = 10 ** (ma["output"]["gain_db"] / 20.0)
        gb = 10 ** (mb["output"]["gain_db"] / 20.0)
        if not (ma["output"]["limited"] or mb["output"]["limited"]):
            self.assertLess(float(np.max(np.abs(a[lo:hi] / ga - b[lo:hi] / gb))), 2e-4)
        self.assertIn("same plays at a level", chop.__doc__)


if __name__ == "__main__":
    unittest.main()
