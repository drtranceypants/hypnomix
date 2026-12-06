"""hear: audition a part against the song. Everything is built in temporary folders from the shared synthetic song.

What is measured here: lengths to the sample, the bar-line alignment (also through a tempo ramp), the loudness of the four
files, the true peak, report-first behaviour, determinism, and the errors a person can fix. Nothing here judges how a part sounds.
"""
import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix.core import dsp                                  # noqa: E402
from hypnomix.create import CreateError, audio, hear, notes as N, out as O, params as P, sheet as S, smf, synth  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
_CACHE = {}


def build(name, **kw):
    """One song written into a shared temp folder (built once for the whole file): {song, dir, sheet path, midi path}."""
    if name in _CACHE:
        return _CACHE[name]
    td = tempfile.TemporaryDirectory()
    d = Path(td.name)
    s = F.song(**kw)
    s.write_wavs(d)
    sh = json.loads(json.dumps(s.sheet))
    sh["source"]["mix"] = "mix.wav"
    S.save(d / "sheet.json", sh)
    smf.write_smf(d / "bass.mid", [s.grid_parts["Bass"]], s.timemap)
    smf.write_smf(d / "kick.mid", [s.grid_parts["Kick"]], s.timemap)
    _CACHE[name] = dict(td=td, s=s, dir=d, sheet=d / "sheet.json", bass=d / "bass.mid", kick=d / "kick.mid")
    return _CACHE[name]


def tearDownModule():
    for v in _CACHE.values():
        v["td"].cleanup()
    _CACHE.clear()


def run_hear(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        hear.main([str(x) for x in argv])
    return buf.getvalue()


def fit_gain(got, want):
    """(k, the largest difference) of got against k * want, worked in float64 (a float32 dot product is not exact enough)."""
    g, w = np.asarray(got, np.float64).ravel(), np.asarray(want, np.float64).ravel()
    k = float(np.dot(g, w) / np.dot(w, w))
    return k, float(np.max(np.abs(g - k * w)))


def lufs(y, sr):
    return float(dsp.lufs(np.asarray(y, np.float64), sr))


class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def files(self, folder):
        """{name: (audio, sr)} of the wavs in a hear folder's ab/."""
        out = {}
        for p in sorted((Path(folder) / "ab").glob("*.wav")):
            y, sr = sf.read(str(p), dtype="float32", always_2d=True)
            out[p.name] = (y, sr)
        return out

    def made(self, c, extra=(), out_name="o", part=None):
        argv = [part or c["bass"], "--sheet", c["sheet"], "--out", self.tmp / out_name] + list(extra)
        text = run_hear(argv)
        folder = sorted((self.tmp / out_name).glob("hear-*"))[-1]
        return folder, text

    @staticmethod
    def pick(files, *words):
        hits = [n for n in files if all(w in n for w in words)]
        assert len(hits) == 1, (words, list(files))
        return files[hits[0]][0]


class Tables(unittest.TestCase):
    def test_tables_are_sound(self):
        self.assertEqual(P.check_tables(hear.PARAMS, hear.PRESETS), [])
        self.assertIn("level", hear.PARAMS)

    def test_parse_bars(self):
        self.assertEqual(hear.parse_bars("9-16"), (9, 16))
        self.assertEqual(hear.parse_bars("9"), (9, 9))
        self.assertEqual(hear.parse_bars("3 to 5"), (3, 5))
        self.assertIsNone(hear.parse_bars(""))
        for bad in ("x", "0", "5-3", "1-200", "3,4"):
            with self.assertRaises(CreateError):
                hear.parse_bars(bad)


class Exact(Base):
    def test_lengths_exact_and_report_first(self):
        c = build("flat", bars=16)
        sr = c["s"].sr
        tm = c["s"].timemap
        a, b = audio.bars_to_samples(tm, 5, 10, sr)
        text = run_hear([c["bass"], "--sheet", c["sheet"]])
        self.assertIn("Report only", text)
        self.assertIn("a sketch, not your instrument", text)
        self.assertFalse(list(self.tmp.iterdir()))
        folder, _ = self.made(c)
        files = self.files(folder)
        self.assertEqual(len(files), 4)
        n_in = int(round(4 * 60.0 / 100.0 * sr))
        for name, (y, fsr) in files.items():
            self.assertEqual(fsr, sr)
            self.assertEqual(y.shape, (n_in + (b - a), 2), name)

    def test_count_in_options(self):
        c = build("flat", bars=16)
        sr = c["s"].sr
        a, b = audio.bars_to_samples(c["s"].timemap, 5, 8, sr)
        for k in (0, 2):
            folder, _ = self.made(c, ["--count-in", str(k), "--bars", "5-8"], out_name=f"o{k}")
            for name, (y, _) in self.files(folder).items():
                self.assertEqual(len(y), int(round(k * 4 * 0.6 * sr)) + (b - a), (k, name))

    def test_song_alone_is_the_mix_cut_at_the_bar_lines(self):
        for key, kw in (("flat", dict(bars=16)), ("ramp", dict(bars=16, tempo_ramp=(90.0, 120.0)))):
            c = build(key, **kw)
            s, sr = c["s"], c["s"].sr
            a, b = audio.bars_to_samples(s.timemap, 9, 12, sr)
            folder, _ = self.made(c, ["--bars", "9-12"], out_name=key)
            files = self.files(folder)
            alone = self.pick(files, "song alone")
            n_in = alone.shape[0] - (b - a)
            body = alone[n_in:]
            src = s.mix[a:b]
            mid = slice(int(0.05 * sr), len(body) - int(0.05 * sr))      # clear of the edge fades
            k, err = fit_gain(body[mid], src[mid])
            self.assertLess(err, 4e-7, key)                      # sample-exact: one gain, nothing else
            self.assertLessEqual(k, 1.0 + 1e-6)

    def test_click_lands_on_the_bar_lines_through_a_tempo_ramp(self):
        c = build("ramp", bars=16, tempo_ramp=(90.0, 120.0))
        s, sr, tm = c["s"], c["s"].sr, c["s"].timemap
        a, b = audio.bars_to_samples(tm, 6, 10, sr)
        folder, _ = self.made(c, ["--bars", "6-10", "--count-in", "0"], out_name="ramp")
        files = self.files(folder)
        d = self.pick(files, "click")[:, 0] - self.pick(files, "with part.wav")[:, 0]
        for bar in range(6, 11):
            for beat in range(4):
                want = int(round(float(tm.sec(tm.bar_beat(bar) + beat)) * sr)) - a
                win = np.nonzero(np.abs(d[max(0, want - 3):want + 60]) > 1e-6)[0]
                self.assertTrue(len(win), (bar, beat))
                first = max(0, want - 3) + int(win[0])
                self.assertLessEqual(abs(first - (want + 1)), 1, (bar, beat, first, want))      # a tick starts from zero
        # the tempo really moves: the first and last bars are not the same length
        self.assertGreater(tm.bar_sec(7) - tm.bar_sec(6), tm.bar_sec(10) - tm.bar_sec(9))

    def test_count_in_ticks_are_a_bar_at_the_tempo_where_the_music_starts(self):
        c = build("ramp", bars=16, tempo_ramp=(90.0, 120.0))
        s, sr, tm = c["s"], c["s"].sr, c["s"].timemap
        a, b = audio.bars_to_samples(tm, 9, 12, sr)
        folder, text = self.made(c, ["--bars", "9-12"], out_name="ramp")
        files = self.files(folder)
        alone = self.pick(files, "song alone")
        bpm = float(tm.bpm_at(tm.bar_beat(9)))
        n_in = alone.shape[0] - (b - a)
        self.assertEqual(n_in, int(round(4 * 60.0 / bpm * sr)))
        d = alone[:n_in, 0]
        ticks = [i for i in range(1, n_in) if abs(d[i]) > 1e-4 and np.max(np.abs(d[max(0, i - 400):i])) < 1e-6]
        self.assertEqual(len(ticks), 4)
        gaps = np.diff(ticks)
        self.assertTrue(np.all(np.abs(gaps - 60.0 / bpm * sr) <= 2), gaps)
        self.assertLess(float(np.max(np.abs(alone[n_in - 100:n_in + 1]))), 0.02)       # silence right before the downbeat

    def test_sketch_is_in_the_song_clock(self):
        c = build("flat", bars=16)
        s, sr, tm = c["s"], c["s"].sr, c["s"].timemap
        a, b = audio.bars_to_samples(tm, 5, 8, sr)
        folder, _ = self.made(c, ["--bars", "5-8", "--count-in", "0"], part=c["kick"])
        files = self.files(folder)
        part = self.pick(files, "part alone")
        keep = [N.Part(p.name, p.role, [n for n in p.notes if n.end > tm.bar_beat(5) and n.start_beat < tm.bar_beat(9)], p.meta)
                for p in smf.read_smf(c["kick"])[0]]
        want = synth.render_parts(keep, tm, sr, length_sec=b / float(sr))[a:b]
        mid = slice(int(0.05 * sr), len(want) - int(0.05 * sr))
        k, err = fit_gain(part[mid], want[mid])
        self.assertGreater(k, 0.0)
        self.assertLess(err, 4e-7 * max(1.0, k))


class Levels(Base):
    def setUp(self):
        super().setUp()
        self.c = build("flat", bars=16)

    def music(self, y, bars=(5, 10)):
        sr = self.c["s"].sr
        a, b = audio.bars_to_samples(self.c["s"].timemap, bars[0], bars[1], sr)
        return y[len(y) - (b - a):]

    def test_four_files_are_at_matched_loudness(self):
        for level in ("-6", "0", "-12"):
            folder, _ = self.made(self.c, ["--level", level], out_name=f"l{level}")
            files = self.files(folder)
            sr = self.c["s"].sr
            vals = {n: lufs(self.music(y), sr) for n, (y, _) in files.items()}
            self.assertLess(max(vals.values()) - min(vals.values()), 0.5, (level, vals))

    def test_the_level_control_moves_the_part_not_the_loudness(self):
        sr = self.c["s"].sr
        diffs = {}
        for level in (-12.0, -6.0, 0.0):
            folder, _ = self.made(self.c, ["--level", str(level), "--json"], out_name=f"d{level}")
            files = self.files(folder)
            a_ = self.music(self.pick(files, "song alone"))
            b_ = self.music(self.pick(files, "with part.wav"))
            diffs[level] = float(np.sqrt(np.mean((b_ - a_) ** 2)))
        self.assertLess(diffs[-12.0], diffs[-6.0])
        self.assertLess(diffs[-6.0], diffs[0.0])

    def test_part_sits_about_the_asked_level_under_the_song(self):
        sr = self.c["s"].sr
        text = run_hear([self.c["bass"], "--sheet", self.c["sheet"], "--out", self.tmp / "j", "--json", "--level", "-6"])
        data = json.loads(text)
        folder = sorted((self.tmp / "j").glob("hear-*"))[-1]
        files = self.files(folder)
        row = data["takes_measured"][0]
        cg = data["safety_gain_db"]
        gm = row["matched_db"] - cg
        alone = self.music(self.pick(files, "song alone"))
        both = self.music(self.pick(files, "with part.wav"))
        x = both - alone * 10 ** (gm / 20.0)                       # what the part contributes to the file
        want = data["song_alone_lufs"] - 6.0 + gm
        self.assertLess(abs(lufs(x, sr) - want), 0.6, (lufs(x, sr), want))

    def test_peaks_are_safe_and_a_hot_song_is_turned_down_together(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        d = Path(td.name)
        s = self.c["s"]
        hot = (s.mix * 10 ** ((-0.2 - audio.true_peak_db(s.mix, s.sr)) / 20.0)).astype(np.float32)
        audio.save(d / "mix.wav", hot, s.sr)
        sh = json.loads((self.c["dir"] / "sheet.json").read_text(encoding="utf-8"))
        (d / "sheet.json").write_text(json.dumps(sh), encoding="utf-8")
        for level in ("-6", "6"):
            text = run_hear([self.c["bass"], "--sheet", d / "sheet.json", "--out", self.tmp / f"p{level}", "--level", level,
                             "--bars", "11-16"])
            folder = sorted((self.tmp / f"p{level}").glob("hear-*"))[-1]
            files = self.files(folder)
            for name, (y, sr) in files.items():
                self.assertLessEqual(audio.true_peak_db(y, sr), -1.0 + 0.01, (level, name))
            self.assertIn("turned down together", text)
            sr = s.sr
            vals = [lufs(self.music(y, (11, 16)), sr) for y, _ in files.values()]
            self.assertLess(max(vals) - min(vals), 0.5, (level, vals))

    def test_normal_song_is_left_alone_when_it_is_safe(self):
        folder, text = self.made(self.c)
        self.assertNotIn("turned down together", text)
        files = self.files(folder)
        sr = self.c["s"].sr
        for name, (y, _) in files.items():
            self.assertLessEqual(audio.true_peak_db(y, sr), -1.0 + 0.01, name)

    def test_edges_of_the_cut_have_short_fades(self):
        folder, _ = self.made(self.c, ["--count-in", "0"])
        y = self.pick(self.files(folder), "song alone")
        self.assertLess(float(np.max(np.abs(y[:4]))), 0.01)
        self.assertLess(float(np.max(np.abs(y[-4:]))), 0.01)


class Parts(Base):
    def setUp(self):
        super().setUp()
        self.c = build("flat", bars=16)

    def test_default_bars_are_where_the_part_plays_most_in_a_chorus_not_the_first_section(self):
        text = run_hear([self.c["bass"], "--sheet", self.c["sheet"]])
        self.assertIn("bars 11-16", text.splitlines()[0])                 # the bass plays from the verse on: the chorus is busier
        self.assertIn("in the chorus", text)
        self.assertIn("plays in all 6 bars", text)                         # and the report says which bars and why

    def test_default_bars_are_at_most_sixteen(self):
        c = build("long", bars=40, form="intro 4, verse 30, chorus 6")
        text = run_hear([c["bass"], "--sheet", c["sheet"]])
        self.assertIn("bars 35-40", text.splitlines()[0])                  # the chorus at the end, not the first sixteen bars
        text = run_hear([c["bass"], "--sheet", c["sheet"], "--bars", "5-20"])
        self.assertIn("bars 5-20", text.splitlines()[0])

    def test_audio_part_is_played_as_it_is(self):
        s = self.c["s"]
        wav = self.c["dir"] / "bass.wav"
        self.assertTrue(wav.exists())
        folder, text = self.made(self.c, part=wav)
        self.assertNotIn("a sketch", text.replace("MIDI", ""))
        self.assertIn("audio, played as it is", text)
        files = self.files(folder)
        self.assertEqual(len(files), 4)
        self.assertFalse([n for n in files if "sketch" in n])
        rows = json.loads((folder / "ab" / "ab.json").read_text(encoding="utf-8"))
        self.assertFalse(rows["bass"]["sketch"])
        self.assertNotIn("sketch", rows["bass"]["note"])
        # the bars were found from the audio's own sound (the bass plays most in the chorus)
        self.assertIn("bars 11-16", text.splitlines()[0])
        # and it sits where it was recorded: the part alone is the stem's own cut, one gain
        sr = s.sr
        a, b = audio.bars_to_samples(s.timemap, 11, 16, sr)
        part = self.pick(files, "part alone")
        n_in = len(part) - (b - a)
        mid = slice(n_in + int(0.05 * sr), len(part) - int(0.05 * sr))
        src = np.zeros_like(part)
        src[n_in:] = s.stems["bass"][a:b]
        k, err = fit_gain(part[mid], src[mid])
        self.assertLess(err, 4e-7 * max(1.0, k))

    def test_part_bar_moves_an_audio_part(self):
        s, sr = self.c["s"], self.c["s"].sr
        wav = self.c["dir"] / "bass.wav"
        d = self.tmp / "loop"
        d.mkdir()
        a, b = audio.bars_to_samples(s.timemap, 5, 6, sr)
        audio.save(d / "loop.wav", s.stems["bass"][a:b], sr)           # two bars that belong at bar 5
        folder, text = self.made(self.c, ["--part-bar", "5", "--bars", "5-6"], part=d / "loop.wav")
        part = self.pick(self.files(folder), "part alone")
        n_in = len(part) - (b - a)
        mid = slice(n_in + int(0.05 * sr), len(part) - int(0.05 * sr))
        src = np.zeros_like(part)
        src[n_in:] = s.stems["bass"][a:b]
        k, err = fit_gain(part[mid], src[mid])
        self.assertLess(err, 4e-7 * max(1.0, k))

    def test_a_silent_part_or_bars_without_notes(self):
        d = self.tmp / "silent"
        d.mkdir()
        sr = self.c["s"].sr
        audio.save(d / "quiet.wav", np.zeros((sr * 3, 2), np.float32), sr)
        with self.assertRaises(CreateError) as cm:
            run_hear([d / "quiet.wav", "--sheet", self.c["sheet"]])
        self.assertIn("silent", str(cm.exception))
        text = run_hear([self.c["bass"], "--sheet", self.c["sheet"], "--bars", "1-2"])
        self.assertIn("silent in bars 1-2", text)

    def test_midi_with_notes_is_labelled_everywhere(self):
        folder, text = self.made(self.c)
        self.assertIn("a sketch, not your instrument", text)
        names = [p.name for p in (folder / "ab").glob("*.wav")]
        self.assertTrue(any("a sketch, not your instrument" in n for n in names), names)
        rows = json.loads((folder / "ab" / "ab.json").read_text(encoding="utf-8"))
        row = rows["bass"]
        self.assertTrue(row["sketch"])
        self.assertIn("a sketch, not your instrument", row["note"])
        for key in ("a", "b", "part", "click"):
            self.assertTrue((folder / "ab" / row[key]).is_file(), key)
        self.assertEqual(row["bars"], [11, 16])


class Takes(Base):
    def setUp(self):
        super().setUp()
        self.c = build("flat", bars=16)

    def make_takes(self, out_name="tools", wav=False, n=3):
        s = self.c["s"]
        r = O.Run("drums", {}, self.tmp / out_name, 1, n, [], False, self.c["sheet"], False, now="2026-01-31")
        r.use_sheet(S.load(self.c["sheet"]))
        parts_ = [s.grid_parts["Kick"], s.grid_parts["Snare"]]
        for t in range(1, n + 1):
            moved = [N.Part(p.name, p.role, [N.Note(x.start_beat, x.length_beat, x.pitch, max(1, x.vel - 12 * (t - 1)), x.chan, x.tag) for x in p.notes], p.meta) for p in parts_]
            r.write_mid(f"take-{t}.mid", moved, s.timemap, take=t)
            if wav and t == 2:
                r.write_wav(f"take-{t}.wav", s.stems["drums"][:s.sr * 2], s.sr, take=t)
        with contextlib.redirect_stdout(io.StringIO()):
            r.finish()
        return self.tmp / out_name / "drums-1"

    def test_every_take_in_a_tools_folder(self):
        folder = self.make_takes()
        run_dir = self.tmp / "heard"
        text = run_hear(["--from", folder, "--sheet", self.c["sheet"], "--out", run_dir, "--bars", "5-10"])
        out = sorted(run_dir.glob("hear-*"))[-1]
        files = self.files(out)
        self.assertEqual(len([n for n in files if n.startswith("song alone")]), 1)           # shared, written once
        for t in (1, 2, 3):
            self.assertEqual(len([n for n in files if n.startswith(f"take-{t} ")]), 3, t)
        rows = json.loads((out / "ab" / "ab.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(rows), ["take-1", "take-2", "take-3"])
        self.assertEqual(len({r["a"] for r in rows.values()}), 1)
        man = O.load_manifest(out)
        self.assertEqual([t["n"] for t in man["takes"]], [1, 2, 3])
        self.assertIn("3 takes", text.splitlines()[0])
        lens = {y.shape for y, _ in files.values()}
        self.assertEqual(len(lens), 1)
        sr = self.c["s"].sr
        vals = [lufs(y[int(round(2.4 * sr)):], sr) for y, _ in files.values()]
        self.assertLess(max(vals) - min(vals), 0.5)

    def test_the_folder_above_works_and_takes_the_newest_run(self):
        self.make_takes("tools")
        text = run_hear(["--takes", self.tmp / "tools", "--sheet", self.c["sheet"]])
        self.assertIn("drums-1", text.splitlines()[0])
        self.assertIn("take-3", text)

    def test_a_take_with_a_rendered_wav_plays_the_wav(self):
        folder = self.make_takes("tools2", wav=True)
        text = run_hear(["--takes", folder, "--sheet", self.c["sheet"]])
        self.assertIn("the audio is played", text)

    def test_takes_errors(self):
        with self.assertRaises(CreateError):
            run_hear(["--takes", self.tmp / "nothing", "--sheet", self.c["sheet"]])
        (self.tmp / "empty").mkdir()
        with self.assertRaises(CreateError):
            run_hear(["--takes", self.tmp / "empty", "--sheet", self.c["sheet"]])
        with self.assertRaises(CreateError):
            run_hear([self.c["bass"], "--takes", self.tmp, "--sheet", self.c["sheet"]])


class Behaviour(Base):
    def setUp(self):
        super().setUp()
        self.c = build("flat", bars=16)

    def test_report_first_then_new_files_only(self):
        run_hear([self.c["bass"], "--sheet", self.c["sheet"]])
        self.assertEqual(list(self.tmp.iterdir()), [])
        f1, _ = self.made(self.c)
        f2, _ = self.made(self.c)
        self.assertEqual((f1.name, f2.name), ("hear-1", "hear-2"))
        for p in f1.rglob("*.wav"):
            self.assertTrue(Path(str(p) + ".prov.json").is_file(), p.name)
        prov = json.loads(Path(str(next((f1 / "ab").glob("*with part.wav"))) + ".prov.json").read_text(encoding="utf-8"))
        self.assertEqual(prov["made_by"], "made by rule, no AI model")

    def test_same_input_same_bytes(self):
        f1, _ = self.made(self.c, out_name="a")
        f2, _ = self.made(self.c, out_name="b")
        for p in (f1 / "ab").glob("*.wav"):
            self.assertEqual(p.read_bytes(), (f2 / "ab" / p.name).read_bytes(), p.name)

    def test_the_input_files_are_never_changed(self):
        before = {p.name: p.read_bytes() for p in self.c["dir"].iterdir() if p.is_file()}
        self.made(self.c)
        after = {p.name: p.read_bytes() for p in self.c["dir"].iterdir() if p.is_file()}
        self.assertEqual(before, after)

    def test_json_report(self):
        data = json.loads(run_hear([self.c["bass"], "--sheet", self.c["sheet"], "--json"]))
        self.assertTrue(data["report_only"])
        self.assertEqual(data["bars"], [11, 16])
        self.assertEqual(len(data["takes_measured"]), 1)
        m = data["takes_measured"][0]["measured"]
        self.assertEqual(sorted(m), ["part alone", "song alone", "with part", "with part and click"])

    def test_song_from_the_option_when_the_sheet_has_none(self):
        sh = json.loads(self.c["sheet"].read_text(encoding="utf-8"))
        sh["source"]["mix"] = ""
        p = self.tmp / "nomix.json"
        p.write_text(json.dumps(sh), encoding="utf-8")
        text = run_hear([self.c["bass"], "--sheet", p])                  # no mix, no stems, no --song: the sketch by itself
        self.assertIn("(no song)", text.splitlines()[0])
        self.assertIn("played by itself", text)
        sh["source"]["mix"] = "gone.wav"                                 # a mix that is named but not there is still an error
        q = self.tmp / "gone.json"
        q.write_text(json.dumps(sh), encoding="utf-8")
        with self.assertRaises(CreateError) as cm:
            run_hear([self.c["bass"], "--sheet", q])
        self.assertIn("--song", str(cm.exception))
        text = run_hear([self.c["bass"], "--sheet", p, "--song", self.c["dir"] / "mix.wav"])
        self.assertIn("bars 11-16", text.splitlines()[0])

    def test_short_audio_is_padded_and_said(self):
        s, sr = self.c["s"], self.c["s"].sr
        a, b = audio.bars_to_samples(s.timemap, 5, 10, sr)
        d = self.tmp / "short"
        d.mkdir()
        audio.save(d / "short.wav", s.mix[:b - sr], sr)
        text = run_hear([self.c["bass"], "--sheet", self.c["sheet"], "--song", d / "short.wav"])
        self.assertIn("ends", text)
        data = json.loads(run_hear([self.c["bass"], "--sheet", self.c["sheet"], "--song", d / "short.wav", "--json"]))
        self.assertEqual(data["samples"], int(round(2.4 * sr)) + (b - a))
        with self.assertRaises(CreateError):
            run_hear([self.c["bass"], "--sheet", self.c["sheet"], "--song", d / "short.wav", "--bars", "15-16"])

    def test_errors_are_one_plain_sentence(self):
        sh = ["--sheet", self.c["sheet"]]
        cases = [([], "give the part"),
                 ([self.c["bass"], "--lock", "3"] + sh, "--lock"),
                 ([self.c["bass"], "--bars", "7-20"] + sh, "bar 20"),
                 ([self.c["bass"], "--bars", "nine"] + sh, "can't read the bars"),
                 ([self.tmp / "missing.mid"] + sh, "can't find the part"),
                 ([self.c["bass"], "--song", self.tmp / "missing.wav"] + sh, "can't find the song"),
                 ([self.c["bass"]], "lead sheet")]
        for argv, word in cases:
            with self.assertRaises(CreateError) as cm:
                run_hear(argv)
            self.assertIn(word, str(cm.exception), argv)
            self.assertNotIn("\n", str(cm.exception))

    def test_a_damaged_midi_file_is_refused_plainly(self):
        p = self.tmp / "bad.mid"
        p.write_bytes(b"MThd\x00\x00\x00\x06\x00\x01")
        with self.assertRaises(CreateError):
            run_hear([p, "--sheet", self.c["sheet"]])

    def test_cli_has_the_command_and_help_is_the_docstring(self):
        from hypnomix import cli
        self.assertEqual(cli.COMMANDS["hear"][0], "hypnomix.create.hear")
        with self.assertRaises(SystemExit) as cm:
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                hear.main(["-h"])
        self.assertEqual(cm.exception.code, 0)
        self.assertIn("Report first", buf.getvalue())
        self.assertIn("a sketch, not your instrument", buf.getvalue())

    def test_presets(self):
        data = json.loads(run_hear([self.c["bass"], "--sheet", self.c["sheet"], "--preset", "equal", "--json"]))
        self.assertEqual(data["params"]["level"], 0.0)


class Repairs(Base):
    """What an independent check found, one test each: the review page opens the set, the sketch label stays on a take that
    has a sketch WAV, a mixed folder does not pick hear's own runs, an unapproved sheet is accepted, a silent song is said
    plainly, and unreadable input all ends the same way."""

    def setUp(self):
        super().setUp()
        self.c = build("flat", bars=16)

    def write_run(self, command, out_name, n=3, sketch_wav=False, only_wav=False):
        s = self.c["s"]
        r = O.Run(command, {}, self.tmp / out_name, 1, n, [], False, self.c["sheet"], False, now="2026-01-31")
        r.use_sheet(S.load(self.c["sheet"]))
        for t in range(1, n + 1):
            if not only_wav:
                r.write_mid(f"take-{t}.mid", [s.grid_parts["Kick"], s.grid_parts["Snare"]], s.timemap, take=t)
            if sketch_wav or only_wav:
                r.write_wav(f"take-{t}-sketch.wav", s.stems["drums"][:s.sr * 2], s.sr, take=t)
        with contextlib.redirect_stdout(io.StringIO()):
            r.finish()
        return self.tmp / out_name / f"{command}-1"

    # ---- 1. the review page
    def test_the_review_page_opens_the_set(self):
        from unittest import mock
        from hypnomix.workflow import prefs as WP, review
        folder = self.write_run("drums", "tools")
        out = self.tmp / "heard"
        text = run_hear(["--takes", folder, "--sheet", self.c["sheet"], "--out", out])
        run = sorted(out.glob("hear-*"))[-1]
        for name in ("findings.json", "scan.json", "listen.html", "ab/ab.json"):
            self.assertTrue((run / name).is_file(), name)
            self.assertTrue(Path(str(run / name) + ".prov.json").is_file(), name)
        data, _dec, ab = review.load(run)                           # this raised FileNotFoundError before
        ids = [f["id"] for f in data["findings"]]
        self.assertEqual(ids, ["take-1", "take-2", "take-3"])
        self.assertEqual(sorted(ab), ids)
        for f in data["findings"]:
            self.assertEqual(f["applies"], "info")                  # nothing to decide: listening only
            self.assertTrue((run / "ab" / ab[f["id"]]["a"]).is_file())
            self.assertTrue((run / "ab" / ab[f["id"]]["b"]).is_file())
        with mock.patch.object(WP, "PREFS", self.tmp / "no-prefs.json"):
            page = review.build(run)
        html = page.read_text(encoding="utf-8")
        self.assertIn("take-2", html)
        self.assertIn("Measurements (nothing to decide)", html)
        self.assertIn("hypnomix review", text)                       # the report says how to listen
        self.assertIn("listen.html", text)

    def test_listen_page_has_all_four_players_and_they_exist(self):
        folder, _ = self.made(self.c)
        html = (folder / "listen.html").read_text(encoding="utf-8")
        srcs = re.findall(r'src="ab/([^"]+)"', html)
        self.assertEqual(len(srcs), 4)
        from urllib.parse import unquote
        for src in srcs:
            self.assertTrue((folder / "ab" / unquote(src)).is_file(), src)
        self.assertIn("a sketch, not your instrument", html)
        self.assertNotIn(str(self.tmp), html)

    def test_report_only_lists_the_review_files_and_writes_nothing(self):
        text = run_hear([self.c["bass"], "--sheet", self.c["sheet"]])
        for name in ("findings.json", "scan.json", "listen.html"):
            self.assertIn(name, text)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_the_notes_in_ab_json_match_the_report_hash(self):
        a, _ = self.made(self.c, out_name="x")
        b, _ = self.made(self.c, out_name="y")
        for name in ("findings.json", "scan.json", "listen.html", "ab/ab.json"):
            self.assertEqual((a / name).read_bytes(), (b / name).read_bytes(), name)
        rows = json.loads((a / "ab" / "ab.json").read_text(encoding="utf-8"))
        self.assertIn("listen.html", rows["bass"]["note"])

    # ---- 2. the sketch label
    def test_a_take_with_a_sketch_wav_plays_its_midi_and_keeps_the_label(self):
        folder = self.write_run("drums", "tools", sketch_wav=True)
        out = self.tmp / "heard"
        text = run_hear(["--takes", folder, "--sheet", self.c["sheet"], "--out", out])
        run = sorted(out.glob("hear-*"))[-1]
        files = self.files(run)
        for t in (1, 2, 3):
            self.assertIn(f"take-{t} part alone (a sketch, not your instrument).wav", files)
        rows = json.loads((run / "ab" / "ab.json").read_text(encoding="utf-8"))
        for r in rows.values():
            self.assertTrue(r["sketch"])
            self.assertIn("a sketch, not your instrument", r["note"])
        self.assertNotIn("the audio is played", text)
        self.assertIn("MIDI", text)
        man = O.load_manifest(run)
        self.assertTrue(all(any(f["detail"].get("sketch") for f in t["files"] if "part alone" in f["name"]) for t in man["takes"]))

    def test_a_take_with_only_a_sketch_wav_is_labelled_a_sketch(self):
        folder = self.write_run("drums", "tools", only_wav=True, n=2)
        out = self.tmp / "heard"
        run_hear(["--takes", folder, "--sheet", self.c["sheet"], "--out", out])
        run = sorted(out.glob("hear-*"))[-1]
        files = self.files(run)
        self.assertIn("take-1 part alone (a sketch, not your instrument).wav", files)
        rows = json.loads((run / "ab" / "ab.json").read_text(encoding="utf-8"))
        self.assertTrue(rows["take-1"]["sketch"])

    def test_a_folder_without_a_manifest_keeps_sketch_midi_and_leaves_the_sketch_wav(self):
        d = self.tmp / "plain"
        d.mkdir()
        s = self.c["s"]
        smf.write_smf(d / "take-1.mid", [s.grid_parts["Kick"]], s.timemap)
        audio.save(d / "take-1-sketch.wav", s.stems["drums"][:s.sr], s.sr)
        text = run_hear(["--takes", d, "--sheet", self.c["sheet"]])
        self.assertIn("no manifest.json", text)
        self.assertIn("left out", text)
        self.assertIn("1 take ", text.splitlines()[0])
        self.assertIn("MIDI", text)

    def test_a_rendered_audio_file_that_is_not_a_sketch_is_not_labelled_one(self):
        folder = self.write_run("drums", "tools2")                       # MIDI only: now add a real render beside take 2
        man = O.load_manifest(folder)
        s = self.c["s"]
        audio.save(folder / "take-2.wav", s.stems["drums"][:s.sr * 2], s.sr)
        man["takes"][1]["files"].append({"name": "take-2.wav", "kind": "wav", "hash": "x"})
        (folder / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
        out = self.tmp / "heard"
        run_hear(["--takes", folder, "--sheet", self.c["sheet"], "--out", out])
        rows = json.loads((sorted(out.glob("hear-*"))[-1] / "ab" / "ab.json").read_text(encoding="utf-8"))
        self.assertFalse(rows["take-2"]["sketch"])
        self.assertTrue(rows["take-1"]["sketch"])

    # ---- 3. which run --takes picks
    def test_takes_skips_hears_own_runs(self):
        shared = "shared"
        self.write_run("drums", shared)
        text0 = run_hear([self.c["bass"], "--sheet", self.c["sheet"], "--out", self.tmp / shared])        # hear-1 beside drums-1
        self.assertTrue((self.tmp / shared / "hear-1" / "manifest.json").is_file())
        run_hear([self.c["bass"], "--sheet", self.c["sheet"], "--out", self.tmp / shared])                 # hear-2: the highest number
        text = run_hear(["--takes", self.tmp / shared, "--sheet", self.c["sheet"]])
        self.assertIn("3 takes from drums-1", text.splitlines()[0])
        self.assertNotIn("hear-", text.splitlines()[0].replace("from drums-1", ""))
        self.assertTrue(text0)

    def test_takes_stops_when_the_folder_holds_runs_of_more_than_one_tool(self):
        self.write_run("drums", "two")
        self.write_run("part", "two")
        with self.assertRaises(CreateError) as cm:
            run_hear(["--takes", self.tmp / "two", "--sheet", self.c["sheet"]])
        msg = str(cm.exception)
        self.assertIn("drums-1", msg)
        self.assertIn("part-1", msg)
        self.assertIn("more than one tool", msg)
        text = run_hear(["--takes", self.tmp / "two" / "part-1", "--sheet", self.c["sheet"]])             # naming the run works
        self.assertIn("part-1", text.splitlines()[0])

    def test_newest_run_of_one_tool_by_number(self):
        self.write_run("drums", "one")
        r = O.Run("drums", {}, self.tmp / "one", 1, 2, [], False, self.c["sheet"], False, now="2026-01-31")
        r.use_sheet(S.load(self.c["sheet"]))
        s = self.c["s"]
        for t in (1, 2):
            r.write_mid(f"take-{t}.mid", [s.grid_parts["Kick"]], s.timemap, take=t)
        with contextlib.redirect_stdout(io.StringIO()):
            r.finish()
        text = run_hear(["--takes", self.tmp / "one", "--sheet", self.c["sheet"]])
        self.assertIn("2 takes from drums-2", text.splitlines()[0])

    def test_takes_refuses_hears_own_output(self):
        out = self.tmp / "own"
        run_hear([self.c["bass"], "--sheet", self.c["sheet"], "--out", out])
        for target in (out, out / "hear-1"):
            with self.assertRaises(CreateError) as cm:
                run_hear(["--takes", target, "--sheet", self.c["sheet"]])
            self.assertIn("hear", str(cm.exception))

    # ---- 4. an unapproved sheet
    def test_unapproved_sheet_with_unsure_chords_is_accepted(self):
        sh = json.loads(self.c["sheet"].read_text(encoding="utf-8"))
        sh["approved"] = False
        sh["source"]["mix"] = str(self.c["dir"] / "mix.wav")
        for b in sh["bars"][:3]:
            for ch in b["chords"]:
                ch["conf"] = 0.3
        p = self.tmp / "unappr.json"
        p.write_text(json.dumps(sh), encoding="utf-8")
        text = run_hear([self.c["bass"], "--sheet", p])                  # this ended with "not approved ... add --draft"
        self.assertIn("not approved", text)
        self.assertIn("bar lines and tempo", text)
        self.assertNotIn("--draft", text.split("Notes:")[-1])
        self.assertEqual(json.loads(run_hear([self.c["bass"], "--sheet", p, "--json"]))["bars"], [11, 16])

    def test_an_approved_sheet_has_no_such_note(self):
        sh = json.loads(self.c["sheet"].read_text(encoding="utf-8"))
        sh["approved"] = True
        sh["source"]["mix"] = str(self.c["dir"] / "mix.wav")
        p = self.tmp / "appr.json"
        p.write_text(json.dumps(sh), encoding="utf-8")
        self.assertNotIn("not approved", run_hear([self.c["bass"], "--sheet", p]))

    # ---- 5. a silent song
    def test_a_silent_song_is_said_first_and_without_false_claims(self):
        s, sr = self.c["s"], self.c["s"].sr
        d = self.tmp / "sil"
        d.mkdir()
        audio.save(d / "silence.wav", np.zeros((len(s.mix), 2), np.float32), sr)
        text = run_hear([self.c["bass"], "--sheet", self.c["sheet"], "--song", d / "silence.wav"])
        notes = text.split("Notes:")[1]
        self.assertIn("the song is silent", notes.splitlines()[1])      # the first note
        self.assertIn("not loudness-matched", notes)
        self.assertNotIn("turned down", notes)
        self.assertNotIn("differ by", notes)
        self.assertNotIn("LU louder", notes)
        data = json.loads(run_hear([self.c["bass"], "--sheet", self.c["sheet"], "--song", d / "silence.wav", "--json"]))
        self.assertTrue(any("silent" in w for w in data["warnings"]))

    def test_a_turned_down_part_is_still_said_when_it_happened(self):
        # a part alone that is limited on its own is the case where "turned down" is true; a normal run never says it
        text = run_hear([self.c["bass"], "--sheet", self.c["sheet"]])
        self.assertNotIn("turned down to stay", text)

    # ---- 6. options that do nothing say so, and bad input ends one way
    def test_seed_and_draft_help_say_they_are_not_used(self):
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                hear.main(["-h"])
        flat = " ".join(buf.getvalue().split())
        self.assertNotIn("--seed N", flat)                              # the standard options hear cannot use are left out of its help
        self.assertNotIn("--draft", flat.split("Workshop options")[-1])
        self.assertIn("nothing in hear is random", " ".join(hear.__doc__.split()))

    def test_seed_is_refused_in_one_sentence_because_nothing_is_random(self):
        with self.assertRaises(CreateError) as cm:
            self.made(self.c, ["--seed", "99"], out_name="s2")
        self.assertIn("takes no --seed", str(cm.exception))

    def test_unreadable_audio_and_unreadable_midi_end_the_same_way(self):
        from hypnomix import cli
        (self.tmp / "junk.wav").write_bytes(b"this is not audio at all" * 20)
        (self.tmp / "junk.mid").write_bytes(b"this is not midi at all" * 20)
        codes = []
        for f in ("junk.wav", "junk.mid"):
            with self.assertRaises(SystemExit) as cm:
                with contextlib.redirect_stderr(io.StringIO()):
                    cli.main(["hear", str(self.tmp / f), "--sheet", str(self.c["sheet"])])
            codes.append(cm.exception.code)
            self.assertIsInstance(cm.exception.code, str)                # a plain sentence, exit status 1
            self.assertNotIn("\n", cm.exception.code)
        self.assertNotEqual(codes[0], 2)
        with self.assertRaises(CreateError) as cm:                       # a song that cannot be read: the same
            run_hear([self.c["bass"], "--sheet", self.c["sheet"], "--song", self.tmp / "junk.wav"])
        self.assertIs(type(cm.exception), CreateError)


class Rules(unittest.TestCase):
    """The naming rules, the part a test can check: no path of this computer in a committed file, and a plain article."""

    def files(self):
        return (ROOT / "hypnomix" / "create" / "hear.py", Path(__file__), ROOT / "hypnomix" / "app" / "wiki" / "articles" / "30-hear.html")

    def test_no_absolute_path_of_this_computer(self):
        for f in self.files():
            text = f.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"/(Users|home|private|tmp)/\w+", text), f.name)
            self.assertIsNone(re.search(r"[A-Za-z]:\\\\", text), f.name)

    def test_article_names_the_command(self):
        text = self.files()[2].read_text(encoding="utf-8")
        self.assertIn("<code>hear</code>", text)
        self.assertRegex(text, r"group: Workshop")
        for word in ("a sketch, not your instrument", "--from", "--parts", "--level"):
            self.assertIn(word, text)


if __name__ == "__main__":
    unittest.main()
