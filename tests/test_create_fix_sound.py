"""The sound group's fixes after the end-to-end run: granulate (silent starts, edge fades, key lock on chords), loopbox (every meter the
drum generator knows, the jitter of `part`, the shelf rule), stack (size, time, --bars, --keep-stages), and the help that says how the
sheet gets the song's kicks.

Everything is measured on synthetic audio built in temporary folders. Nothing here judges how anything sounds.
"""
import contextlib
import io
import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix.create import CreateError, audio, drums as D, granulate as G, loopbox as LB, params as P, part as PT   # noqa: E402
from hypnomix.create import sheet as S, stack as K                                                              # noqa: E402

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
    FX.update(song=s, dir=root, sheet=root / "sheet.json", mix=root / "mix.wav", pad=root / "pad.wav", vocal=root / "vocal.wav")


def tearDownModule():
    _TMP.cleanup()


def cli(mod, argv, expect_exit=False):
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            mod.main([str(a) for a in argv])
    except SystemExit as e:
        if not expect_exit:
            raise
        return str(e)
    return buf.getvalue()


def values(**kw):
    return P.from_dict(kw, G.PARAMS, G.PRESETS)


def tone_after_rest(path, rest_s, tone_s, total_s, f=220.0, amp=0.3):
    y = np.zeros((int(total_s * SR), 2), np.float32)
    t = np.arange(int(tone_s * SR)) / float(SR)
    a = int(rest_s * SR)
    y[a:a + len(t)] = (amp * np.sin(2 * np.pi * f * t))[:, None].astype(np.float32)
    sf.write(str(path), y, SR, subtype="PCM_24")
    return path


# ================================================================ granulate: a source that starts silent
class GranulateSilentStart(unittest.TestCase):
    def test_the_reading_point_starts_where_the_source_has_sound(self):
        with tempfile.TemporaryDirectory() as td:
            src = tone_after_rest(Path(td) / "vox.wav", 9.6, 10.4, 38.0)          # 9.6 s of rest, then a tone, then 18 s of rest
            text = cli(G, [src, "--preset", "bloom", "--out", Path(td) / "o"])
            self.assertIn("Reading from the part of the source that has sound", text)
            self.assertIn("skipped 9.6 s of silence before it", text)
            self.assertNotIn("-120.0 dBTP", text)
            self.assertNotIn("-70.0 LUFS", text)
            files = sorted((Path(td) / "o").glob("granulate-*/take-*.wav"))
            self.assertEqual(len(files), 4)
            for f in files:
                y, sr = sf.read(str(f))
                self.assertEqual(len(y), int(round(38.0 * SR)))                    # the output keeps the region's length
                self.assertGreater(float(np.abs(y).max()), 0.05, f.name)           # and holds sound, not digital silence

    def test_a_preset_position_is_relative_to_the_sounding_part(self):
        with tempfile.TemporaryDirectory() as td:
            src = tone_after_rest(Path(td) / "vox.wav", 9.6, 10.4, 38.0)
            text = cli(G, [src, "--preset", "freeze", "--takes", 1, "--out", Path(td) / "o"])      # freeze reads at position 0.5
            y, _ = sf.read(str(next((Path(td) / "o").glob("granulate-*/take-1.wav"))))
            self.assertGreater(float(np.abs(y).max()), 0.05)
            self.assertIn("work inside that part", text)

    def test_a_source_with_no_long_rests_is_read_whole_and_says_nothing(self):
        text = cli(G, [FX["pad"], "--takes", 1, "--length", 2])
        self.assertNotIn("Reading from the part of the source that has sound", text)

    def test_when_the_result_is_silent_anyway_nothing_is_written_and_one_sentence_says_why(self):
        with tempfile.TemporaryDirectory() as td:
            y = np.zeros((SR * 32, 2), np.float32)                                # sound at the two ends, a long rest between
            t = np.arange(SR) / float(SR)
            y[:SR] = (0.3 * np.sin(2 * np.pi * 220 * t))[:, None]
            y[30 * SR:31 * SR] = (0.3 * np.sin(2 * np.pi * 330 * t))[:, None]
            src = Path(td) / "gap.wav"
            sf.write(str(src), y, SR, subtype="PCM_24")
            out = Path(td) / "o"
            with self.assertRaises(CreateError) as c:
                cli(G, [src, "--preset", "freeze", "--out", out])
            msg = str(c.exception)
            self.assertIn("nothing was written", msg)
            self.assertNotIn("\n", msg)
            self.assertFalse(out.exists() and any(out.iterdir()), "a silent result must not leave files behind")
            with self.assertRaises(CreateError):                                   # the same report-first: it refuses before it would write
                cli(G, [src, "--preset", "freeze"])

    def test_the_per_take_line_never_prints_a_level_for_silence(self):
        with tempfile.TemporaryDirectory() as td:
            y = np.zeros((SR * 10, 2), np.float32)
            y[:SR] = 0.3
            y[9 * SR:] = 0.3
            src = Path(td) / "s.wav"
            sf.write(str(src), y, SR, subtype="PCM_24")
            # a cloud that reads only the rest in the middle is silent, and says so (the command refuses to write it)
            v = values(scan=0.0, position=0.5, spray_ms=5.0, grain_ms=100.0)
            out, info = G.granulate_audio(y, SR, v, n_out=SR * 3)
            self.assertTrue(info["silent"])
            self.assertEqual(float(np.abs(out).max()), 0.0)

    def test_sounding_span(self):
        y = np.zeros((SR * 5, 2), np.float32)
        y[SR * 2:SR * 3] = 0.2
        a, b = G.sounding_span(y, SR)
        self.assertAlmostEqual(a / SR, 2.0, delta=0.011)
        self.assertAlmostEqual(b / SR, 3.0, delta=0.011)
        self.assertEqual(G.sounding_span(np.zeros((SR, 2), np.float32), SR), (0, 0))


# ================================================================ granulate: the edges of a take
class GranulateEdges(unittest.TestCase):
    def test_a_take_starts_and_ends_faded(self):
        src = np.asarray(sf.read(str(FX["mix"]), dtype="float32")[0])
        for preset in ("bloom", "freeze"):
            v = P.from_dict({}, G.PARAMS, G.PRESETS, preset=preset)
            out, _ = G.granulate_audio(src, SR, v, seed=3, n_out=SR * 4)
            self.assertLess(float(np.abs(out[0]).max()), 2e-3, preset)
            self.assertLess(float(np.abs(out[-1]).max()), 2e-3, preset)
            body = float(np.abs(out[SR:3 * SR]).max())
            self.assertGreater(body, 0.01)
            self.assertAlmostEqual(len(out), SR * 4)

    def test_the_fade_is_short(self):
        y = np.ones((SR, 2), np.float32)
        G.edge_fade(y, SR)
        n = int(round(G.FADE_SEC * SR))
        self.assertAlmostEqual(float(y[n + 5, 0]), 1.0, places=5)
        self.assertLess(float(y[0, 0]), 0.05)
        self.assertLess(float(y[-1, 0]), 0.05)
        self.assertLessEqual(G.FADE_SEC, 0.012)


# ================================================================ granulate: key lock on a chord source
class GranulateKeyLock(unittest.TestCase):
    def setUp(self):
        self.sheet = S.load(FX["sheet"])
        self.song = G.Song(self.sheet)

    def _share(self, path, key_lock):
        y, sr = audio.load(path, None, mono=False)
        base = dict(grain_ms=300.0, overlap=4.0, scan=0.1, spray_ms=40.0, pitch_spray=0.0, match=False)
        out, info = G.granulate_audio(y, sr, values(key_lock=key_lock, **base), seed=1, n_out=len(y), song=self.song)
        return G.key_share(out, sr, self.song, 0.0, "chord")[0], info

    def test_chord_lock_moves_a_pad_onto_the_chord_tones(self):
        free, _ = self._share(FX["pad"], "off")
        locked, info = self._share(FX["pad"], "chord")
        self.assertEqual(info["key_lock"]["method"], "content")                    # measured from the pad's own notes
        self.assertGreater(locked, free + 0.05, f"{locked:.2f} against {free:.2f} unlocked")

    def test_chord_lock_helps_a_mix_too_and_the_report_says_how_much(self):
        free, _ = self._share(FX["mix"], "off")
        locked, info = self._share(FX["mix"], "chord")
        self.assertGreater(locked, free + 0.03)
        text = cli(G, [FX["mix"], "--sheet", FX["sheet"], "--key-lock", "chord", "--preset", "bloom", "--takes", 1, "--length", 8])
        self.assertIn("measured on this take", text)
        self.assertIn("chance", text)
        self.assertIn("the source on its own chords", text)

    def test_a_known_single_note_is_still_locked_by_interval(self):
        t = np.arange(SR * 4) / float(SR)
        y = (0.4 * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32)[:, None]
        v = values(key_lock="chord", grain_ms=300.0, overlap=0.5, scatter=0.2, size_spray=0.0, level_spray=0.0, pan_spread=0.0,
                   pitch_spray=12.0, spray_ms=0.0, scan=0.0, match=False)
        _, info = G.granulate_audio(y, SR, v, n_out=SR * 12, song=self.song)
        self.assertEqual(info["key_lock"]["ref"], "detected")
        self.assertEqual(info["key_lock"]["method"], "interval")

    def test_the_limit_is_in_the_help(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit):
            G.main(["-h"])
        text = buf.getvalue()
        self.assertIn("THE LIMIT", text)
        self.assertIn("Do not expect every grain of a pad or a mix to be a chord tone", text)


# ================================================================ loopbox: every meter the drum generator knows
METERS = (("4/4", 100.0, 4.0), ("3/4", 100.0, 3.0), ("6/8", 100.0, 3.0), ("5/4", 100.0, 5.0), ("7/8", 120.0, 3.5), ("12/8", 60.0, 6.0))


class LoopboxMeters(unittest.TestCase):
    def _make(self, td, meter, bpm, extra=()):
        sh = S.new_sheet("T", bpm, meter, "A minor", "Am F C G Am F C G", "verse 8")
        sh["approved"] = True
        p = Path(td) / "sheet.json"
        S.save(p, sh)
        out = Path(td) / "out"
        text = cli(LB, ["make", "--sheet", p, "--bars", "1-4", "--kinds", "drums", "--styles", "1", "--out", out,
                        "--shelf", Path(td) / "shelf.json", *extra])
        return text, out

    def test_every_meter_the_drum_generator_knows_makes_a_drum_loop_of_exact_length(self):
        for meter, bpm, beats in METERS:
            with self.subTest(meter=meter), tempfile.TemporaryDirectory() as td:
                text, out = self._make(td, meter, bpm)
                wavs = sorted(out.glob("loopbox-*/drums-*.wav"))
                self.assertEqual(len(wavs), 1, f"{meter}: {text[:300]}")
                want = int(round(4 * beats * 60.0 / bpm * SR))
                self.assertEqual(sf.info(str(wavs[0])).frames, want, meter)
                self.assertNotIn("pick a style in the song's meter", text)

    def test_seven_eight_is_in_seven_eight(self):
        sh = S.new_sheet("T", 120.0, "7/8", "A minor", "Am F C G", "verse 4")
        mini = LB.mini_sheet(sh, 1, 4, 120.0, None)
        self.assertEqual(tuple(mini["meter"]), (7, 8))
        self.assertAlmostEqual(mini["bars"][0]["beats"], 3.5)

    def test_a_meter_the_drum_generator_does_not_know_says_so_and_still_makes_the_rest(self):
        with tempfile.TemporaryDirectory() as td:
            sh = S.new_sheet("T", 100.0, "9/8", "A minor", "Am F C G", "verse 4")
            p = Path(td) / "sheet.json"
            S.save(p, sh)
            text = cli(LB, ["make", "--sheet", p, "--bars", "1-4", "--kinds", "drums,bass", "--shelf", Path(td) / "s.json"])
            self.assertIn("no drum style is written in 4.5 beats a bar", text)
            self.assertIn("4/4, 3/4, 6/8, 5/4, 7/8 and 12/8", text)
            self.assertIn("bass-roots.wav", text)


class LoopboxJitter(unittest.TestCase):
    def test_the_same_share_and_ceiling_as_part_and_humanise(self):
        from hypnomix.create import feel as FE, humanise as HU
        self.assertEqual(LB.JITTER_SHARE, HU.DEFAULT_AMOUNTS["jitter"])
        self.assertEqual(LB.SD_CAP_MS, FE.SD_CAP_MS)

    def test_the_standard_deviation_is_the_stated_default_times_the_share(self):
        sh = S.new_sheet("T", 100.0, "4/4", "A minor", "Am F C G", "verse 4")
        tm = S.timemap(sh)
        fl = LB._Feeler(sh, "keys", 1, 1, tm, [0.0, 4.0, 8.0, 12.0])
        self.assertFalse(fl.measured)
        self.assertAlmostEqual(fl.sd, S.DEFAULT_JITTER_MS * LB.JITTER_SHARE)
        self.assertIn("of which 60 percent is added", fl.describe())

    def test_measured_looseness_is_capped_and_shared(self):
        sh = F.song(bars=8, bpm=100.0, jitter_ms=14.0).sheet
        tm = S.timemap(sh)
        fl = LB._Feeler(sh, "kick", 1, 1, tm, [0.0, 4.0])
        self.assertTrue(fl.measured)
        self.assertLessEqual(fl.sd, LB.SD_CAP_MS * LB.JITTER_SHARE + 1e-9)

    def test_the_arp_loops_are_no_looser_than_part(self):
        # the tester's measurement: arp loops had an sd of 3.3 ms against part's 1.8 ms at the same defaults
        sh = S.new_sheet("T", 100.0, "4/4", "A minor", "Am F C G Am F C G", "verse 8")
        tm = S.timemap(sh)
        draws = []
        for take in range(1, 9):
            fl = LB._Feeler(sh, "keys", 1, take, tm, [0.0, 4.0, 8.0, 12.0])
            draws += [fl.beat(float(k)) - float(k) for k in range(16)]
        ms = np.asarray(draws) * 60.0 / 100.0 * 1000.0
        self.assertLess(float(np.std(ms)), 2.6)


# ================================================================ loopbox: the shelf rule
class LoopboxShelf(unittest.TestCase):
    def _home(self, td):
        home = Path(td) / "home"
        home.mkdir()
        return home

    def _tree(self, home):
        return sorted(str(p.relative_to(home)) for p in home.rglob("*"))

    def test_the_help_says_where_the_shelf_is_in_its_first_lines(self):
        doc = LB.__doc__
        first = "\n".join(doc.splitlines()[:9])
        self.assertIn("THE SHELF", first)
        self.assertIn("outside --out", first)
        self.assertIn("loopbox/shelf.json", first)
        self.assertIn("--shelf PATH", first)
        self.assertIn("With no --out and no index verb nothing is written anywhere", first)

    def test_nothing_is_written_without_out_and_without_the_index_verb(self):
        with tempfile.TemporaryDirectory() as td:
            home = self._home(td)
            sheet_path = Path(td) / "s.json"
            sh = S.load(FX["sheet"])
            with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(home)}):
                cli(LB, ["make", "--sheet", FX["sheet"], "--bars", "1-4", "--kinds", "bass", "--takes", 1])
                cli(LB, ["search"])
                cli(LB, ["from", FX["mix"], "--sheet", FX["sheet"]])
                cli(LB, ["fit", FX["pad"], "--sheet", FX["sheet"], "--loop-bars", 4, "--loop-bpm", 100])
            self.assertEqual(self._tree(home), [], "report-first: nothing may be written under the hypnomix home")

    def test_a_dry_run_of_index_writes_nothing_at_all(self):
        with tempfile.TemporaryDirectory() as td:
            home = self._home(td)
            loops = Path(td) / "loops"
            loops.mkdir()
            t = np.arange(SR * 2) / float(SR)
            sf.write(str(loops / "a.wav"), (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), SR, subtype="PCM_24")
            with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(home)}):
                cli(LB, ["index", loops, "--dry-run"])
            self.assertEqual(self._tree(home), [], "a dry run must not even keep a measurement cache")

    def test_index_writes_only_the_shelf_it_is_told_to(self):
        with tempfile.TemporaryDirectory() as td:
            home = self._home(td)
            loops = Path(td) / "loops"
            loops.mkdir()
            t = np.arange(SR * 2) / float(SR)
            sf.write(str(loops / "a.wav"), (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), SR, subtype="PCM_24")
            shelf = Path(td) / "mine" / "shelf.json"
            shelf.parent.mkdir()
            with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(home)}):
                text = cli(LB, ["index", loops, "--shelf", shelf])
            self.assertTrue(shelf.is_file())
            self.assertIn(str(shelf), text)
            self.assertFalse((home / "loopbox").exists(), "--shelf PATH keeps the default shelf untouched")


# ================================================================ stack: size, time, bars, stages
class StackFixes(unittest.TestCase):
    def test_near_true_peak_agrees_with_the_full_measurement(self):
        g = np.random.default_rng(5)
        for case in range(4):
            x = (g.standard_normal((SR * 3, 2)) * 0.1).astype(np.float32)
            if case == 1:                                            # a loud tone at a quarter of the sample rate: the worst case for sample peaks
                t = np.arange(SR * 3)
                x = (0.8 * np.sin(2 * np.pi * (SR / 4.0) * t / SR + 0.7)[:, None] * np.ones((1, 2))).astype(np.float32)
            if case == 2:
                x[SR + 100:SR + 160] += 0.6
            if case == 3:
                x = x * 0.0
            full = audio.true_peak_db(x, SR)
            fast = K.near_true_peak_db(x, SR)
            self.assertLessEqual(fast, full + 1e-6, case)
            self.assertGreater(fast, full - 0.05, f"case {case}: {fast:.3f} against {full:.3f}")

    def test_a_stack_writes_two_takes_and_no_stage_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            cli(K, [FX["vocal"], "--sheet", FX["sheet"], "--bars", "5-8", "--voices", 2, "--out", Path(td) / "o"])
            names = sorted(p.name for p in Path(td).glob("o/stack-1/*") if not p.name.endswith(".prov.json"))
            self.assertIn("vocal-take1-stack.wav", names)
            self.assertIn("vocal-take2-stack.wav", names)
            self.assertNotIn("vocal-take3-stack.wav", names)
            self.assertFalse([n for n in names if "carrier" in n], names)

    def test_keep_stages_writes_the_carrier(self):
        with tempfile.TemporaryDirectory() as td:
            cli(K, [FX["vocal"], "--sheet", FX["sheet"], "--bars", "5-8", "--voices", 2, "--takes", 1, "--keep-stages",
                    "--out", Path(td) / "o"])
            self.assertTrue((Path(td) / "o" / "stack-1" / "vocal-carrier.wav").is_file())

    def test_only_the_bars_asked_for_are_worked_on_and_recorded(self):
        with tempfile.TemporaryDirectory() as td:
            text = cli(K, [FX["vocal"], "--sheet", FX["sheet"], "--bars", "5-8", "--voices", 2, "--takes", 1, "--out", Path(td) / "o"])
            self.assertIn("bars 5-8 only", text)
            run = Path(td) / "o" / "stack-1"
            y, sr = sf.read(str(run / "vocal-take1-stack.wav"))
            sh = S.load(FX["sheet"])
            tm = S.timemap(sh)
            t0, t1 = (float(tm.sec(S.beat_of(sh, b))) for b in (5, 9))
            self.assertAlmostEqual(len(y) / sr, t1 - t0, delta=0.002)                    # just those bars, to the sample
            prov = json.loads((run / "vocal-take1-stack.wav.prov.json").read_text(encoding="utf-8"))
            self.assertAlmostEqual(prov["params"]["at_sec"], t0, delta=0.002)              # where land puts them
            self.assertEqual(prov["params"]["bars"], "5-8")

    def test_bars_need_the_sheet_and_one_run_of_bars(self):
        with self.assertRaises(CreateError) as c:
            cli(K, [FX["vocal"], "--mode", "wall", "--bars", "1-4"])
        self.assertIn("--sheet", str(c.exception))
        with self.assertRaises(CreateError) as c:
            cli(K, [FX["vocal"], "--sheet", FX["sheet"], "--bars", "1,3"])
        self.assertIn("one run of bars", str(c.exception))

    def test_the_vowel_colour_pass_leaves_the_rests_alone_and_gives_a_take_of_the_same_length(self):
        sing = FX["song"].stems["vocal"]
        y = np.asarray(sing, np.float32)
        h = K.listen(y, SR)
        moved = K.formant_pass(h, 0.4, True) if audio.rubberband_path() else None
        if moved is None:
            self.skipTest("Rubber Band is not installed")
        self.assertEqual(len(moved), h.n)
        quiet = ~h.mask
        gap = np.zeros(h.n, bool)
        margin = int(K.FORMANT_MARGIN_S * SR)
        for a, b in h.phrases:
            gap[max(0, a - margin):b + margin] = True
        far = ~gap
        if far.any():
            self.assertTrue(np.array_equal(moved[far], h.mono[far]), "the rests are not moved")
        self.assertFalse(np.array_equal(moved[h.mask], h.mono[h.mask]))

    def test_running_the_pitch_passes_side_by_side_gives_the_same_bytes(self):
        if not audio.rubberband_path():
            self.skipTest("Rubber Band is not installed")
        y = np.asarray(FX["song"].stems["vocal"], np.float32)[:SR * 12]
        h = K.listen(y, SR)
        notes = K.notes_of(h)
        cores = K.tile_cores(h, notes)

        def make(workers):
            pcs = K.build_pieces([(a, b, i, False) for a, b, i in cores], notes, lambda p: None, lambda p: 3.0 if p["note"] % 2 else -2.0, 0.0)
            return K.render_pieces(h, h.mono, pcs, 20.0, workers)
        a, b = make(1), make(4)
        self.assertTrue(np.array_equal(a, b))


# ================================================================ the help says how the sheet gets the song's kicks
class KicksHelp(unittest.TestCase):
    def test_drums_help_says_it(self):
        self.assertIn("hypnomix feel take-N.mid --sheet SHEET --out DIR", D.__doc__)
        self.assertIn("a bass (hypnomix part --role bass) can sit on THESE kicks", D.__doc__)

    def test_part_help_says_it(self):
        self.assertIn("hypnomix feel DRUMS --sheet SHEET --out DIR", PT.__doc__)
        self.assertIn("THE SHEET MUST HOLD THE KICKS", PT.__doc__)

    def test_the_part_report_says_it_where_a_person_needs_it(self):
        with tempfile.TemporaryDirectory() as td:
            sh = S.new_sheet("T", 100.0, "4/4", "A minor", "Am F C G Am F C G", "verse 8")
            sh["approved"] = True
            p = Path(td) / "s.json"
            S.save(p, sh)
            text = cli(PT, ["--sheet", p, "--role", "bass", "--takes", 1])
            self.assertIn("the sheet holds no kick hits", text)
            self.assertIn("hypnomix feel DRUMS --sheet SHEET --out DIR", text)
            text = cli(PT, ["--sheet", FX["sheet"], "--role", "bass", "--takes", 1])             # the fixture's sheet has measured kicks
            self.assertNotIn("To give the sheet the song's kicks", text)

    def test_the_drums_report_ends_with_the_next_step(self):
        text = cli(D, ["--bpm", 100, "--bars", 4, "--takes", 1])
        self.assertIn("hypnomix feel take-N.mid --sheet SHEET --out DIR", text)


# ================================================================ the second round: what the checker found
class SecondRound(unittest.TestCase):
    def test_stack_bars_errors_name_the_option_that_was_given(self):
        for bad, want in (("9-4", "--bars bar range '9-4'"), ("0-3", "--bars bar range '0-3'"), ("abc", "in --bars")):
            with self.subTest(bars=bad):
                with self.assertRaises(CreateError) as c:
                    cli(K, [FX["vocal"], "--sheet", FX["sheet"], "--bars", bad])
                self.assertIn(want, str(c.exception))
                self.assertNotIn("--lock", str(c.exception))
        from hypnomix.create import out as O
        with self.assertRaises(CreateError) as c:
            O.parse_lock("9-4")                                                         # --lock keeps its own wording
        self.assertIn("--lock bar range '9-4'", str(c.exception))

    def test_a_take_too_short_for_the_loudness_meter_gets_no_loudness_number(self):
        with tempfile.TemporaryDirectory() as td:
            t = np.arange(int(0.3 * SR)) / float(SR)
            src = Path(td) / "short.wav"
            sf.write(str(src), (0.3 * np.sin(2 * np.pi * 330 * t)).astype(np.float32), SR, subtype="PCM_24")
            text = cli(G, [src, "--sheet", FX["sheet"], "--takes", 1])
            line = [l for l in text.splitlines() if l.startswith("take 1:")][0]
            self.assertIn("too short to measure loudness", line)
            self.assertNotIn("LUFS", line)
            self.assertNotIn("-70.0", text)
            js = json.loads(cli(G, [src, "--sheet", FX["sheet"], "--takes", 1, "--json"]))
            self.assertEqual([t_["lufs"] for t_ in js["takes_info"]], [None])

    def test_a_take_long_enough_still_prints_its_loudness(self):
        with tempfile.TemporaryDirectory() as td:
            src = tone_after_rest(Path(td) / "ok.wav", 0.0, 2.0, 2.0)
            text = cli(G, [src, "--sheet", FX["sheet"], "--takes", 1])
            line = [l for l in text.splitlines() if l.startswith("take 1:")][0]
            self.assertIn(" LUFS", line)
            self.assertNotIn("too short", line)

    def test_loopbox_never_keeps_a_measurement_cache_under_the_home(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            home.mkdir()
            loops = Path(td) / "loops"
            loops.mkdir()
            t = np.arange(SR * 2) / float(SR)
            for i, f in enumerate((220, 330)):
                sf.write(str(loops / f"a{i}.wav"), (0.3 * np.sin(2 * np.pi * f * t)).astype(np.float32), SR, subtype="PCM_24")
            shelf = Path(td) / "mine" / "shelf.json"
            shelf.parent.mkdir()
            with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(home)}):
                cli(LB, ["index", loops, "--shelf", shelf])
                cli(LB, ["make", "--sheet", FX["sheet"], "--bars", "1-4", "--kinds", "bass", "--takes", 1, "--out", Path(td) / "o",
                         "--shelf", shelf])
                cli(LB, ["fit", loops / "a0.wav", "--sheet", FX["sheet"], "--loop-bars", 1, "--loop-bpm", 120, "--bars", "1-4",
                         "--out", Path(td) / "o2", "--shelf", shelf])
            self.assertEqual(sorted(str(p.relative_to(home)) for p in home.rglob("*")), [],
                             "the shelf file is the only thing loopbox keeps outside --out: nothing under the hypnomix home")
            self.assertTrue(shelf.is_file())

    def test_loopbox_files_stay_under_the_ceiling_at_a_finer_meter_too(self):
        # the 12/8 arpeggio loop at 60 BPM read -1.0 dBTP at 8x oversampling and -0.993 at 16x
        from scipy.signal import resample_poly
        with tempfile.TemporaryDirectory() as td:
            sh = S.new_sheet("T", 60.0, "12/8", "A minor", "Am F C G Am F C G", "verse 8")
            sh["approved"] = True
            p = Path(td) / "sheet.json"
            S.save(p, sh)
            cli(LB, ["make", "--sheet", p, "--bars", "1-4", "--kinds", "arp", "--out", Path(td) / "o", "--shelf", Path(td) / "s.json"])
            wavs = sorted((Path(td) / "o").glob("loopbox-*/arp-*.wav"))
            self.assertTrue(wavs)
            for w in wavs:
                y, _ = sf.read(str(w))
                y = y.reshape(len(y), -1)
                for k in (8, 16, 32):
                    tp = 20 * math.log10(float(np.abs(resample_poly(y, k, 1, axis=0)).max()) + 1e-12)
                    self.assertLessEqual(tp, -1.0, f"{w.name} at {k}x oversampling")

    def test_the_guard_leaves_a_file_that_is_already_safe_alone(self):
        y = (0.5 * np.sin(2 * np.pi * 220 * np.arange(SR) / float(SR)))[:, None].astype(np.float32)
        out, tp = LB.guard(y, SR)
        self.assertTrue(np.array_equal(out, y))
        self.assertLess(tp, -1.05)


if __name__ == "__main__":
    unittest.main()
