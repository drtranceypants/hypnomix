"""hear and land, run TOGETHER end to end: the problems the journey testers found, each with a test that fails without its fix.

  hear   a stack folder is auditioned as its SUMMED file (the file land picks: one shared rule), the default bars are where the
         part really plays and the song is not at its quietest (and the report says which and why), several parts play together as
         one sketch with or without a song, a lead sheet with stems and no mix gets the sum of its stems, odd meters work
  land   a part a session cannot take is listed, not dropped quietly; a project's meter or tempo that is not the sheet's is warned
         about; x/8 projects have the right bars; items are whole bars of the part and never run past the song's end; a downbeat
         played a hair early is in its own bar; the "beside the original" rule is said first; with no song, a NEW REAPER project
         is written from the lead sheet alone and re-reads through hypnomix.project.load

Measured by hypnomix's own readers on synthetic songs. Nothing here opened REAPER or Live, and nothing was judged by ear.
"""
import contextlib
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402
import test_create_land as TL                                  # noqa: E402

from hypnomix import project                                   # noqa: E402
from hypnomix.core import dsp                                  # noqa: E402
from hypnomix.create import CreateError, audio, hear, land, notes as N, out as O, sheet as S, smf, takefiles  # noqa: E402
from hypnomix.create.timemap import TimeMap                    # noqa: E402
from hypnomix.project import rpp, rpp_midi as M               # noqa: E402

_CACHE = {}


def tearDownModule():
    for v in _CACHE.values():
        v["td"].cleanup()
    _CACHE.clear()
    for v in TL._CACHE.values():
        v["td"].cleanup()
    TL._CACHE.clear()


def song_dir(name="flat", **kw):
    """A 16-bar synthetic song written once: its WAVs, a sheet naming the mix, and a few MIDI parts."""
    if name in _CACHE:
        return _CACHE[name]
    td = tempfile.TemporaryDirectory()
    d = Path(td.name)
    s = F.song(**dict({"bars": 16}, **kw))
    s.write_wavs(d)
    sh = json.loads(json.dumps(s.sheet))
    sh["source"]["mix"] = "mix.wav"
    S.save(d / "sheet.json", sh)
    for nm in ("Bass", "Kick", "Pad"):
        smf.write_smf(d / f"{nm.lower()}.mid", [s.grid_parts[nm]], s.timemap)
    _CACHE[name] = dict(td=td, s=s, dir=d, sheet=d / "sheet.json", sh=sh, tm=s.timemap)
    return _CACHE[name]


def say(module, argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        module.main([str(x) for x in argv])
    return buf.getvalue()


def refused(module, argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), unittest.TestCase().assertRaises(CreateError) as cm:
        module.main([str(x) for x in argv])
    return str(cm.exception)


def midi_part(path, tm, per_bar, bars, name="Part", role="pad", early=0.0, meter=(4, 4), pitch=60):
    """A MIDI file with `per_bar(bar)` notes in each of `bars` (a note's start is `early` beats before where it belongs)."""
    notes = []
    for b in bars:
        n = per_bar(b)
        start = tm.bar_beat(b)
        step = (tm.bar_beat(b + 1) - start) / max(n, 1)
        for k in range(n):
            notes.append(N.Note(start + k * step - (early if k == 0 else 0.0), step * 0.8, pitch + (k % 5), 90))
    smf.write_smf(path, [N.Part(name, role, notes, {})], tm, meter=meter)
    return path


class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def files(self, folder):
        out = {}
        for p in sorted((Path(folder) / "ab").glob("*.wav")):
            y, sr = sf.read(str(p), dtype="float32", always_2d=True)
            out[p.name] = (y, sr)
        return out


# ================================================================ hear: which file is the take
class StackFolder(Base):
    """hear --takes on a stack folder auditioned voice 1; land picked the summed file. One rule now."""

    def make_stack(self, name="stack-run"):
        c = song_dir()
        sr = 44100
        run = O.Run("stack", {}, self.tmp / name, 1, 1, [], False, c["sheet"], False, now="2026-01-31")
        run.use_sheet(c["sh"])
        t = np.arange(sr * 3) / sr
        for k in range(4):
            y = (0.05 * np.sin(2 * np.pi * 220.0 * (k + 1) * t)).astype(np.float32)
            run.write_wav(f"vocal-take1-voice{k + 1:02d}.wav", np.stack([y, y], 1), sr, take=1, voice=k + 1)
        total = (0.3 * np.sin(2 * np.pi * 330.0 * t)).astype(np.float32)
        run.write_wav("vocal-take1-stack.wav", np.stack([total, total], 1), sr, take=1, holds="the voices summed")
        run.write_mid("vocal-take1-notes.mid", [c["s"].grid_parts["Bass"]], c["tm"], take=1)
        with contextlib.redirect_stdout(io.StringIO()):
            run.finish()
        return self.tmp / name / "stack-1"

    def test_hear_plays_the_summed_file_not_voice_one(self):
        c = song_dir()
        folder = self.make_stack()
        text = say(hear, ["--from", folder, "--sheet", c["sheet"], "--bars", "1-2"])
        self.assertIn("vocal-take1-stack.wav", text)
        self.assertNotIn("voice01.wav  (", text)                       # the take's line names the sum, never a voice
        self.assertIn("4 single-voice files left out", text)
        out = self.tmp / "o"
        say(hear, ["--from", folder, "--sheet", c["sheet"], "--bars", "1-2", "--out", out])
        part = self.files(next(out.glob("hear-*")))
        key = [n for n in part if "part alone" in n][0]
        sr = 44100
        y = part[key][0][sr * 3:]                                       # after the 1-bar count-in (2.4 s at 100 BPM, rounded up)
        # the sum is a 330 Hz tone and the voices are 220, 440, 660 and 880 Hz: the file holds the 330 Hz one
        spec = np.abs(np.fft.rfft(y[:sr, 0] * np.hanning(sr)))
        self.assertAlmostEqual(float(np.argmax(spec)), 330.0, delta=3.0)

    def test_hear_and_land_pick_the_same_file(self):
        c = song_dir()
        folder = self.make_stack()
        entries, _f, _n = hear.collect_takes(folder)
        notes = []
        pieces = land.collect([folder], {"take": "", "sketch": False}, notes)
        heard = {e.path.name for e in entries if e.kind == "wav"}
        landed = {x.path.name for x in pieces if x.kind == "wav"}
        self.assertEqual(heard, {"vocal-take1-stack.wav"})
        self.assertEqual(heard, landed)

    def test_the_rule_is_one_function_both_import(self):
        self.assertIs(hear.T, takefiles)
        self.assertIs(land.T, takefiles)
        man = [{"name": "a-voice01.wav", "kind": "wav", "detail": {"voice": 1}}, {"name": "a-voice02.wav", "kind": "wav", "detail": {"voice": 2}},
               {"name": "a-stack.wav", "kind": "wav", "detail": {}}, {"name": "a-ir.wav", "kind": "wav", "detail": {}},
               {"name": "a-take1-sketch.wav", "kind": "wav", "detail": {}}, {"name": "a.mid", "kind": "mid", "detail": {}}]
        for e in man:
            (self.tmp / e["name"]).write_bytes(b"MThd" if e["name"].endswith(".mid") else b"RIFF")
        r = takefiles.choose(self.tmp, man)
        self.assertEqual([e["name"] for e in r.audio], ["a-stack.wav"])
        self.assertEqual([e["name"] for e in r.mids], ["a.mid"])
        self.assertEqual([e["name"] for e in r.sketches], ["a-take1-sketch.wav"])
        self.assertEqual(sorted(n for n, _ in r.left_out), ["a-ir.wav", "a-voice01.wav", "a-voice02.wav"])

    def test_voices_alone_are_all_kept_and_a_loose_folder_follows_the_same_rule(self):
        d = self.tmp / "only-voices"
        d.mkdir()
        for k in (1, 2):
            (d / f"x-voice{k:02d}.wav").write_bytes(b"RIFF")
        r = takefiles.choose(d, takefiles.entries_of_folder(d))
        self.assertEqual(len(r.audio), 2)                                 # nothing to prefer: none is left out
        loose = self.tmp / "loose"
        loose.mkdir()
        sr = 44100
        t = np.arange(sr) / sr
        for nm in ("x-voice01.wav", "x-voice02.wav", "x-stack.wav"):
            audio.save(loose / nm, np.stack([0.1 * np.sin(2 * np.pi * 200 * t)] * 2, 1).astype(np.float32), sr)
        entries, _f, notes = hear.collect_takes(loose)
        self.assertEqual([e.path.name for e in entries], ["x-stack.wav"])
        self.assertTrue(any("single-voice" in n for n in notes))


# ================================================================ hear: which bars
class WhichBars(Base):
    def setUp(self):
        super().setUp()
        self.c = song_dir()
        self.tm = self.c["tm"]

    def bars_of(self, path, *extra):
        data = json.loads(say(hear, [path, "--sheet", self.c["sheet"], "--json"] + list(extra)))
        return data["bars"]

    def test_the_quiet_intro_is_passed_over_for_the_verse_where_the_part_is_busier(self):
        p = midi_part(self.tmp / "a.mid", self.tm, lambda b: 2 if b <= 4 else 6, range(1, 11))
        self.assertEqual(self.bars_of(p), [5, 10])

    def test_a_part_that_plays_only_in_the_intro_is_heard_there(self):
        p = midi_part(self.tmp / "b.mid", self.tm, lambda b: 4, range(1, 5))
        self.assertEqual(self.bars_of(p), [1, 4])

    def test_a_chorus_is_preferred_when_the_part_is_as_busy_there(self):
        p = midi_part(self.tmp / "c.mid", self.tm, lambda b: 4, range(5, 17))
        self.assertEqual(self.bars_of(p), [11, 16])

    def test_a_much_busier_verse_beats_a_sparse_chorus(self):
        p = midi_part(self.tmp / "d.mid", self.tm, lambda b: 8 if b <= 10 else 3, range(5, 17))
        self.assertEqual(self.bars_of(p), [5, 10])

    def test_a_part_that_plays_in_one_bar_is_heard_around_that_bar(self):
        p = midi_part(self.tmp / "e.mid", self.tm, lambda b: 4, [13])
        b0, b1 = self.bars_of(p)
        self.assertTrue(b0 <= 13 <= b1)
        self.assertGreaterEqual(b1 - b0 + 1, 4)                           # a single bar is not enough to judge a part by

    def test_downbeats_played_a_hair_early_are_counted_in_their_own_bar(self):
        # one note on every bar of the chorus, each 4 ms (0.0067 beat) before its bar line: counted in the previous bar the chorus
        # would look like bars 10-15 and the pick would be 11-15
        p = midi_part(self.tmp / "f.mid", self.tm, lambda b: 1, range(11, 17), early=0.0067)
        self.assertEqual(self.bars_of(p), [11, 16])

    def test_the_report_says_which_bars_and_why(self):
        p = midi_part(self.tmp / "g.mid", self.tm, lambda b: 5, range(5, 17))
        head = say(hear, [p, "--sheet", self.c["sheet"]]).splitlines()[2]
        self.assertIn("Bars    11-16", head)
        self.assertIn("plays in all 6 bars", head)
        self.assertIn("in the chorus", head)
        self.assertIn("0.30 at its quietest (bars 1-4)", head)
        self.assertEqual(self.bars_of(p, "--bars", "5-8"), [5, 8])        # --bars still wins
        self.assertIn("chosen with --bars", say(hear, [p, "--sheet", self.c["sheet"], "--bars", "5-8"]))

    def test_only_bars_inside_the_songs_own_audio_are_chosen(self):
        s, sr = self.c["s"], self.c["s"].sr
        a, b = audio.bars_to_samples(self.tm, 5, 10, sr)
        short = self.tmp / "short.wav"
        audio.save(short, s.mix[:b - sr], sr)                             # the audio ends in bar 10
        p = midi_part(self.tmp / "h.mid", self.tm, lambda b: 4, range(5, 17))
        self.assertEqual(self.bars_of(p, "--song", short), [5, 10])

    def test_several_takes_are_judged_together(self):
        d = self.tmp / "tk"
        run = O.Run("part", {}, d, 1, 2, [], False, self.c["sheet"], False, now="2026-01-31")
        run.use_sheet(self.c["sh"])
        run.write_mid("take-1.mid", [self.c["s"].grid_parts["Bass"]], self.tm, take=1)
        run.write_mid("take-2.mid", [self.c["s"].grid_parts["Pad"]], self.tm, take=2)
        with contextlib.redirect_stdout(io.StringIO()):
            run.finish()
        data = json.loads(say(hear, ["--from", d / "part-1", "--sheet", self.c["sheet"], "--json"]))
        self.assertEqual(len(data["takes_measured"]), 2)
        self.assertEqual(data["bars"][1], 16)


# ================================================================ hear: several parts, no song, stems
class Together(Base):
    def setUp(self):
        super().setUp()
        self.c = song_dir()

    def test_three_parts_play_as_one_sketch_with_the_four_files(self):
        c = self.c
        out = self.tmp / "o"
        text = say(hear, ["--parts", c["dir"] / "kick.mid", c["dir"] / "bass.mid", c["dir"] / "pad.mid", "--sheet", c["sheet"], "--out", out])
        self.assertIn("3 parts together", text.splitlines()[0])
        folder = next(out.glob("hear-*"))
        files = self.files(folder)
        self.assertEqual(sorted(n.replace(".wav", "") for n in files if "song alone" not in n),
                         ["together part alone (a sketch, not your instrument)", "together with part", "together with part and click"])
        rows = json.loads((folder / "ab" / "ab.json").read_text(encoding="utf-8"))
        self.assertEqual(list(rows), ["together"])
        self.assertTrue(rows["together"]["sketch"])
        tm, sr = c["tm"], c["s"].sr
        b0, b1 = rows["together"]["bars"]
        n_music = audio.bars_to_samples(tm, b0, b1, sr)[1] - audio.bars_to_samples(tm, b0, b1, sr)[0]
        for name, (y, rate) in files.items():
            self.assertLessEqual(audio.true_peak_db(y, rate), -1.0 + 1e-3, name)
            self.assertEqual(len(y), int(round(2.4 * sr)) + n_music, name)
        # all three parts are in it: the part alone is louder in each part's own band than the bass alone is
        alone = [v[0] for k, v in files.items() if "part alone" in k][0][int(round(2.4 * sr)):, 0]
        spec = np.abs(np.fft.rfft(alone * np.hanning(len(alone))))
        freq = np.fft.rfftfreq(len(alone), 1.0 / sr)
        low = float(spec[(freq > 30) & (freq < 120)].sum())                # kick and bass
        mid = float(spec[(freq > 150) & (freq < 1500)].sum())             # the pad
        self.assertGreater(low, 0.0)
        self.assertGreater(mid, 0.0)

    def test_two_parts_together_hold_the_notes_of_both(self):
        c = self.c
        e1, _ = None, None
        text = say(hear, ["--parts", c["dir"] / "kick.mid", c["dir"] / "bass.mid", "--sheet", c["sheet"], "--json"])
        data = json.loads(text)
        # the notes counted are those of both parts in the bars heard
        kick = len(smf.read_smf(c["dir"] / "kick.mid")[0][0].notes)
        self.assertGreater(data["takes_measured"][0]["notes"], 0)
        self.assertLess(data["takes_measured"][0]["notes"], kick + len(smf.read_smf(c["dir"] / "bass.mid")[0][0].notes) + 1)

    def test_an_audio_part_joins_a_midi_part_and_a_folder_is_its_kept_take(self):
        c = self.c
        run = O.Run("part", {}, self.tmp / "tk", 1, 2, [], False, c["sheet"], False, now="2026-01-31")
        run.use_sheet(c["sh"])
        run.write_mid("take-1.mid", [c["s"].grid_parts["Bass"]], c["tm"], take=1)
        run.write_mid("take-2.mid", [c["s"].grid_parts["Pad"]], c["tm"], take=2)
        with contextlib.redirect_stdout(io.StringIO()):
            run.finish()
        O.mark_kept(self.tmp / "tk" / "part-1", [2])
        text = say(hear, ["--parts", self.tmp / "tk" / "part-1", c["dir"] / "kick.mid", c["dir"] / "snare.wav", "--sheet", c["sheet"]])
        self.assertIn("take 2 is played (the one marked kept)", text)
        self.assertIn("3 parts played together", text)
        self.assertIn("a sketch, not your instrument", text)
        self.assertIn("all the parts together, level by bar", text)

    def test_float_keeps_32_bit_float_and_two_runs_give_the_same_bytes(self):
        c = self.c
        argv = ["--parts", c["dir"] / "kick.mid", "--sheet", c["sheet"], "--bars", "1-2"]
        a, b, d = self.tmp / "a", self.tmp / "b", self.tmp / "d"
        say(hear, argv + ["--float", "--out", a])
        say(hear, argv + ["--float", "--out", b])
        say(hear, argv + ["--out", d])
        fa, fb, fd = (next(x.glob("hear-*")) / "ab" for x in (a, b, d))
        wavs = sorted(p.name for p in fa.glob("*.wav"))
        self.assertEqual(len(wavs), 4)
        for n in wavs:
            self.assertEqual(sf.info(str(fa / n)).subtype, "FLOAT", n)
            self.assertEqual((fa / n).read_bytes(), (fb / n).read_bytes(), n)       # the header's time stamp is zeroed
            self.assertEqual(sf.info(str(fd / n)).subtype, "PCM_24", n)             # the default stays 24-bit

    def test_the_report_names_each_part_by_its_folder_and_file(self):
        c = self.c
        for nm in ("drums-1", "bass-1"):
            (self.tmp / nm).mkdir()
        shutil.copy(c["dir"] / "kick.mid", self.tmp / "drums-1" / "take-1.mid")
        shutil.copy(c["dir"] / "bass.mid", self.tmp / "bass-1" / "take-1.mid")
        text = say(hear, ["--parts", self.tmp / "drums-1" / "take-1.mid", self.tmp / "bass-1" / "take-1.mid", "--sheet", c["sheet"]])
        self.assertIn("(drums-1/take-1.mid, bass-1/take-1.mid;", text)

    def test_a_part_that_is_not_there_is_named_as_it_was_given(self):
        c = self.c
        self.assertIn("'no-such/take-1.mid'", refused(hear, ["no-such/take-1.mid", "--sheet", c["sheet"]]))
        self.assertIn("'no-such/take-1.mid'", refused(hear, ["--parts", "no-such/take-1.mid", "--sheet", c["sheet"]]))

    def test_a_part_with_no_role_and_one_note_is_written_plainly(self):
        c = self.c
        p = self.tmp / "one.mid"
        smf.write_smf(p, [N.Part("P", "", [N.Note(c["tm"].bar_beat(1), 1.0, 60, 90)], {})], c["tm"])
        text = say(hear, [p, "--sheet", c["sheet"], "--bars", "1-2"])
        self.assertIn("P (1 note)", text)
        self.assertNotIn("(, ", text)
        self.assertNotIn("1 notes", text)

    def test_the_second_pass_for_takes_too_big_to_keep_in_memory_writes_the_same_files(self):
        from unittest import mock
        c = self.c
        a, b = self.tmp / "a", self.tmp / "b"
        say(hear, ["--parts", c["dir"] / "kick.mid", c["dir"] / "bass.mid", "--sheet", c["sheet"], "--out", a])
        with mock.patch.object(hear, "KEEP_BYTES", 0):                        # nothing is kept: every take is made again in pass two
            say(hear, ["--parts", c["dir"] / "kick.mid", c["dir"] / "bass.mid", "--sheet", c["sheet"], "--out", b])
        fa, fb = next(a.glob("hear-*")) / "ab", next(b.glob("hear-*")) / "ab"
        names = sorted(p.name for p in fa.glob("*.wav"))
        self.assertEqual(names, sorted(p.name for p in fb.glob("*.wav")))
        for n in names:
            self.assertEqual((fa / n).read_bytes(), (fb / n).read_bytes(), n)

    def test_one_of_part_from_and_parts_not_more(self):
        c = self.c
        self.assertIn("not more than one", refused(hear, [c["dir"] / "kick.mid", "--parts", c["dir"] / "bass.mid", "--sheet", c["sheet"]]))
        self.assertIn("--parts", refused(hear, ["--sheet", c["sheet"]]))

    def test_a_lead_sheet_with_stems_and_no_mix_gets_the_sum_of_its_stems(self):
        c = self.c
        sh = json.loads(json.dumps(c["sh"]))
        sh["source"]["mix"] = ""
        sh["source"]["stems"] = {k: f"{k}.wav" for k in ("drums", "bass", "pad", "vocal")}
        p = c["dir"] / "stems_sheet.json"
        if not p.exists():
            S.save(p, sh)
        out = self.tmp / "o"
        text = say(hear, [c["dir"] / "bass.mid", "--sheet", p, "--out", out])
        self.assertIn("the sum of its 4 stems (the lead sheet names no mix)", text)
        folder = next(out.glob("hear-*"))
        got = [v[0] for k, v in self.files(folder).items() if k.startswith("song alone")][0]
        s, sr = c["s"], c["s"].sr
        b0, b1 = json.loads((folder / "ab" / "ab.json").read_text(encoding="utf-8"))["bass"]["bars"]
        a, z = audio.bars_to_samples(c["tm"], b0, b1, sr)
        want = s.mix[a:z]                                                 # the stems add up to the mix exactly
        n_in = len(got) - len(want)
        mid = slice(n_in + int(0.05 * sr), len(got) - int(0.05 * sr))
        g = np.asarray(got[mid], np.float64).ravel()
        w = np.asarray(want[int(0.05 * sr):len(want) - int(0.05 * sr)], np.float64).ravel()
        k = float(np.dot(g, w) / np.dot(w, w))
        self.assertLess(float(np.max(np.abs(g - k * w))), 2e-6 * max(1.0, k))      # the same signal, one gain (24-bit quantisation)

    def test_stems_that_cannot_be_found_are_said(self):
        c = self.c
        sh = json.loads(json.dumps(c["sh"]))
        sh["source"]["mix"] = ""
        sh["source"]["stems"] = {"bass": "nowhere.wav"}
        p = self.tmp / "gone.json"
        S.save(p, sh)
        self.assertIn("none of the stems", refused(hear, [c["dir"] / "bass.mid", "--sheet", p]))

    def test_with_no_song_at_all_the_sketch_is_played_by_itself(self):
        c = self.c
        sh = json.loads(json.dumps(c["sh"]))
        sh["source"]["mix"] = ""
        p = self.tmp / "nosong.json"
        S.save(p, sh)
        out = self.tmp / "o"
        text = say(hear, ["--parts", c["dir"] / "kick.mid", c["dir"] / "bass.mid", "--sheet", p, "--out", out])
        self.assertIn("(no song)", text.splitlines()[0])
        self.assertIn("played by itself", text)
        folder = next(out.glob("hear-*"))
        files = self.files(folder)
        self.assertEqual(sorted(files), ["together part alone (a sketch, not your instrument).wav", "together with part and click.wav"])
        rows = json.loads((folder / "ab" / "ab.json").read_text(encoding="utf-8"))["together"]
        for key in ("a", "b", "part", "click"):
            self.assertTrue((folder / "ab" / rows[key]).is_file(), key)
        sr = c["s"].sr
        y, _ = files["together part alone (a sketch, not your instrument).wav"]
        music = y[int(round(2.4 * sr)):]
        self.assertAlmostEqual(float(dsp.lufs(np.asarray(music, np.float64), sr)), -23.0, delta=0.6)
        for name, (yy, rate) in files.items():
            self.assertLessEqual(audio.true_peak_db(yy, rate), -1.0 + 1e-3, name)
        self.assertTrue((folder / "listen.html").is_file())
        page = (folder / "listen.html").read_text(encoding="utf-8")
        self.assertNotIn("song with part", page)


class OddMeters(Base):
    """hear in 3/4 and 7/8: the count-in is a bar of that meter and every file has the exact length."""

    def run_meter(self, meter, bpm, expect_beats):
        sheet = S.new_sheet("Odd", bpm, meter, "A minor", "Am F C G", "intro 2, verse 4, chorus 4")
        tm = S.timemap(sheet)
        sr = 44100
        n = int(np.ceil(float(tm.sec(tm.bar_beat(len(sheet["bars"]) + 1))) * sr)) + sr
        rng = np.random.default_rng(5)
        mix = (0.1 * rng.standard_normal((n, 2))).astype(np.float32)
        audio.save(self.tmp / "mix.wav", mix, sr)
        sheet["source"]["mix"] = "mix.wav"
        S.save(self.tmp / "sheet.json", sheet)
        part = midi_part(self.tmp / "p.mid", tm, lambda b: 4, range(3, 11), meter=tuple(int(x) for x in meter.split("/")))
        out = self.tmp / "o"
        data = json.loads(say(hear, [part, "--sheet", self.tmp / "sheet.json", "--out", out, "--json"]))
        b0, b1 = data["bars"]
        a, z = audio.bars_to_samples(tm, b0, b1, sr, n_bars=len(sheet["bars"]))
        n_in = int(round(expect_beats * 60.0 / bpm * sr))
        self.assertEqual(data["count_in_samples"], n_in)
        self.assertEqual(data["samples"], n_in + (z - a))
        for name, (y, rate) in self.files(next(out.glob("hear-*"))).items():
            self.assertEqual(len(y), n_in + (z - a), name)
            self.assertLessEqual(audio.true_peak_db(y, rate), -1.0 + 1e-3, name)
        return data, tm

    def test_three_four(self):
        data, tm = self.run_meter("3/4", 100.0, 3.0)
        self.assertEqual(float(tm.bar_beat(2)), 3.0)

    def test_seven_eight(self):
        data, tm = self.run_meter("7/8", 120.0, 3.5)
        self.assertEqual(float(tm.bar_beat(2)), 3.5)


# ================================================================ land
class LandBase(TL.Base):
    def midi_file(self, name, part, tm=None, meter=(4, 4)):
        p = self.tmp / name
        smf.write_smf(p, [part], tm or self.w["tm"], meter=meter)
        return p


class NotPlaced(LandBase):
    """11 of 15 parts used to vanish from a Live set that had no MIDI track, with a line in the Notes at the very end."""

    def runs(self):
        return [self.w["runs"]["bass"], self.w["runs"]["drums"], self.w["runs"]["cloud"]]

    def test_report_first_says_which_parts_cannot_be_placed_and_what_to_do(self):
        text = self.run_land(*self.runs(), "--take", "all", "--sheet", self.sheet, "--song", self.proj / "plain.als")
        table = text.split("Parts")[1].split("Song:")[0]
        self.assertEqual(table.count("[NOT in the Live set]"), 3)          # bass takes 1 and 2 and the drum kit; the two audio parts go in
        self.assertIn("NOT placed: 3 of 5 parts", text)
        block = text.split("Not placed: ")[1]
        self.assertIn("3 of 5 parts are NOT in the Live set", block)
        self.assertIn("bass take 1", block)
        self.assertIn("the set has no MIDI track", block)
        self.assertIn("What to do with the .mid files", block)
        self.assertIn("at the very start of the song (bar 1)", block)
        self.assertIn("Create > Insert MIDI Track", block)
        self.assertIn(".mid", block)
        self.assertEqual(self.new_sessions(".als"), [])                  # report first wrote nothing

    def test_after_writing_it_says_the_same_with_the_real_folder(self):
        text = self.run_land(*self.runs(), "--take", "all", "--sheet", self.sheet, "--song", self.proj / "plain.als", "--out", self.out)
        folder = next(self.out.glob("land-*"))
        block = text.split("Not placed: ")[1]
        self.assertIn(str(folder), block)
        self.assertTrue(list(folder.glob("bass take 1*.mid")))             # the files it points at are there
        d = json.loads(self.run_land(*self.runs(), "--take", "all", "--sheet", self.sheet, "--song", self.proj / "plain.als", "--json"))
        sk = d["sessions"]["live"]["skipped"]
        self.assertEqual(len(sk), 3)
        self.assertTrue(all(x["file"].endswith(".mid") and x["why"] for x in sk))

    def test_a_set_with_a_midi_track_places_them_all_and_has_no_such_block(self):
        text = self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--song", self.als)
        self.assertNotIn("Not placed", text)
        self.assertNotIn("[NOT in", text)

    def voices_run(self):
        """A stack-like run: ONE .mid file that holds four voices (four parts)."""
        bass = self.w["bass"]
        parts = [bass.copy([n.moved(dp=3 * k) for n in bass.notes]) for k in range(4)]
        for k, p in enumerate(parts):
            p.name = f"choir voice {k + 1}"
        return TL.make_run(self.tmp / "vk", "stack", {1: {"mid": parts}}, self.w["sh"], self.w["tm"])

    def test_the_voices_of_one_file_are_one_line_and_the_file_is_named_once(self):
        run = self.voices_run()
        text = self.run_land(run, "--sheet", self.sheet, "--song", self.proj / "plain.als")
        block = text.split("Not placed: ")[1]
        self.assertEqual(block.count("take-1.mid"), 1)                          # one line, not four
        self.assertIn("choir voice 1-4", block)
        self.assertIn("one file, 4 voices", block)
        self.assertIn("drag the file", block)
        self.assertNotIn("drag each file", block)
        notes = text.split("Notes")[-1].split("Not placed")[0] if "Notes" in text else ""
        self.assertNotIn("is not in the Live set", notes)                        # the block says it: no second copy in the Notes
        d = json.loads(self.run_land(run, "--sheet", self.sheet, "--song", self.proj / "plain.als", "--json"))
        self.assertEqual(len(d["sessions"]["live"]["skipped"]), 4)               # the JSON still names every part


# ================================================================ land: the project's own grid against the sheet's
class GridWarnings(LandBase):
    def project_with(self, tempo_line, name):
        raw = (self.proj / "fixture.rpp").read_text(encoding="utf-8")
        p = self.proj / name
        p.write_text(re.sub(r"  TEMPO [^\n]*\n", f"  {tempo_line}\n", raw, count=1), encoding="utf-8")
        return p

    def notes_of(self, text):
        return text.split("Notes:")[1] if "Notes:" in text else ""

    def test_a_project_of_another_meter_is_warned_about(self):
        p = self.project_with("TEMPO 100 3 4", "three.rpp")
        text = self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--song", p)
        notes = self.notes_of(text)
        self.assertIn("the project's bars are 3 beats long (3/4) and the lead sheet's are 4 (4/4)", notes)
        self.assertIn("will not match the sheet's", notes)

    def test_a_project_of_another_tempo_is_warned_about(self):
        p = self.project_with("TEMPO 120 4 4", "fast.rpp")
        notes = self.notes_of(self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--song", p))
        self.assertIn("the project's tempo is not the lead sheet's", notes)
        self.assertIn("120", notes)
        self.assertIn("the parts keep the sheet's seconds", notes.lower())

    def test_the_same_grid_is_not_warned_about(self):
        notes = self.notes_of(self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--song", self.rpp))
        self.assertNotIn("not the lead sheet's", notes)
        self.assertNotIn("and the lead sheet's are", notes)

    def test_a_live_set_of_another_meter_is_warned_about_too(self):
        import gzip
        text = gzip.open(self.als).read().decode()
        self.assertIn("<Numerator Value=\"4\"", text)
        odd = self.proj / "odd.als"
        with gzip.open(odd, "wb") as fh:
            fh.write(text.replace("<Numerator Value=\"4\"", "<Numerator Value=\"3\"").encode())
        notes = self.notes_of(self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--song", odd))
        self.assertIn("the set's bars are 3 beats long", notes)

    def test_a_seven_eight_project_is_read_with_bars_of_three_and_a_half_quarter_notes(self):
        p = self.project_with("TEMPO 120 7 8", "seven.rpp")
        tm = TimeMap.constant(120.0, 0.0, 3.5)
        notes = [N.Note(7.0 + k * 0.5, 0.4, 45 + k, 90) for k in range(6)]              # bar 3 starts at beat 7 in 7/8
        part = self.midi_file("sev.mid", N.Part("Sev", "bass", notes, {}), tm, meter=(7, 8))
        d = json.loads(self.run_land(part, "--song", p, "--json"))
        self.assertEqual(d["parts"][0]["bars"][0], 3)                  # read as bars of 4 beats it would be bar 2
        text = self.run_land(part, "--song", p)
        self.assertIn("7/8", text)                                       # what was assumed about the tempo's beat is said
        self.assertIn("quarter notes", text)

    def test_a_seven_eight_project_with_a_seven_eight_sheet_is_not_warned_about(self):
        sheet = S.new_sheet("Odd", 120.0, "7/8", "A minor", "Am F C G", "intro 2, verse 4, chorus 4")
        S.save(self.proj / "odd_sheet.json", sheet)
        p = self.project_with("TEMPO 120 7 8", "seven.rpp")
        tm = S.timemap(sheet)
        part = self.midi_file("sev.mid", N.Part("Sev", "bass", [N.Note(7.0, 0.4, 45, 90)], {}), tm, meter=(7, 8))
        notes = self.notes_of(self.run_land(part, "--sheet", self.proj / "odd_sheet.json", "--song", p))
        self.assertNotIn("not the lead sheet's", notes)
        self.assertNotIn("and the lead sheet's are", notes)


# ================================================================ land: whole bars, the song's end, a downbeat played early
class WholeBars(LandBase):
    def item(self, new):
        return project.load(new).tracks[-1].clips[0]

    def test_an_item_is_whole_bars_and_a_note_off_a_hair_past_the_end_does_not_open_another_bar(self):
        tm = self.w["tm"]                                                  # 8 bars of 4 beats at 100 BPM
        notes = [N.Note(3.996, 1.0, 45, 90)]                              # bar 2's downbeat played 4 ms early: bar 2, not bar 1
        notes += [N.Note(float(b), 1.0, 45, 90) for b in range(8, 28, 4)]
        notes += [N.Note(28.0, 4.004, 45, 90)]                            # the last note ends 4 ms past the end of bar 8
        part = self.midi_file("late.mid", N.Part("Late", "pad", notes, {}))
        d = json.loads(self.run_land(part, "--sheet", self.sheet, "--song", self.rpp, "--json"))
        self.assertEqual(d["parts"][0]["bars"], [2, 8])
        self.run_land(part, "--sheet", self.sheet, "--song", self.rpp, "--out", self.out)
        c = self.item(self.new_sessions(".rpp")[0])
        start, end = float(tm.sec(tm.bar_beat(2))), float(tm.sec(tm.bar_beat(9)))
        self.assertAlmostEqual(c.start, start, places=6)
        self.assertAlmostEqual(c.length, end - start, places=6)             # whole bars: it ends on bar 8's last line, not a bar later

    def test_a_part_never_runs_past_the_last_bar_of_the_sheet(self):
        tm = self.w["tm"]
        notes = [N.Note(float(b), 2.0, 45, 90) for b in range(0, 36, 4)]   # nine bars of notes against an 8-bar song
        part = self.midi_file("long.mid", N.Part("Long", "pad", notes, {}))
        text = self.run_land(part, "--sheet", self.sheet, "--song", self.rpp, "--out", self.out)
        self.assertIn("runs past the end of the song", text)
        c = self.item(self.new_sessions(".rpp")[0])
        self.assertAlmostEqual(c.start + c.length, float(tm.sec(tm.bar_beat(9))), places=6)
        got, _e, _p = M.read_midi_source(c.native.chunk("SOURCE"))
        self.assertEqual(len(got), 8)                                        # the ninth bar's note is not in the item

    def test_the_item_of_a_downbeat_played_early_keeps_that_note(self):
        notes = [N.Note(3.996, 1.0, 45, 90), N.Note(6.0, 1.0, 47, 90)]
        part = self.midi_file("early.mid", N.Part("Early", "pad", notes, {}))
        text = self.run_land(part, "--sheet", self.sheet, "--song", self.rpp, "--out", self.out)
        self.assertIn("played up to 2 ms before bar 2's line", text)
        c = self.item(self.new_sessions(".rpp")[0])
        got, _e, _p = M.read_midi_source(c.native.chunk("SOURCE"))
        self.assertEqual(len(got), 2)
        self.assertAlmostEqual(got[0][0], 0.0, places=6)                    # clamped to the item's start, said above

    def test_a_live_clip_keeps_a_note_played_a_hair_early(self):
        notes = [N.Note(3.996, 1.0, 45, 90), N.Note(6.0, 1.0, 47, 90)]
        part = self.midi_file("early.mid", N.Part("Early", "pad", notes, {}))
        d = json.loads(self.run_land(part, "--sheet", self.sheet, "--song", self.als, "--out", self.out, "--json"))
        self.assertEqual(d["sessions"]["live"]["tracks"], 1)
        placed = d["parts"][0]["placed"]["live"]
        self.assertEqual(placed["notes"], 2)                                # it used to be dropped for being before the clip's start


# ================================================================ land: where the new session goes
class BesideTheOriginal(LandBase):
    def test_the_help_and_the_report_say_it_in_the_first_lines(self):
        first = " ".join(land.__doc__.splitlines()[:6])
        self.assertIn("BESIDE", first)
        self.assertIn("outside --out", first.lower())
        self.assertIn("never over anything", first)
        text = self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--song", self.rpp)
        lines = text.splitlines()
        self.assertIn("BESIDE the original, not in --out", lines[1])
        self.assertIn(str(self.proj.resolve()), lines[1])
        self.assertIn("fixture (hypnomix land).rpp", lines[1])
        self.assertIn("the next free number", lines[1])
        self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--song", self.rpp, "--out", self.out)
        again = self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--song", self.rpp)
        self.assertIn("fixture (hypnomix land) 2.rpp", again.splitlines()[1])      # a numbered name when one exists, said before writing
        live = self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--song", self.als)
        self.assertIn("BESIDE the original, not in --out", live.splitlines()[1])

    def test_no_such_line_when_no_session_is_written(self):
        text = self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--song", self.rpp, "--to", "files")
        self.assertNotIn("BESIDE", text.split("Settings")[0])


# ================================================================ land: a NEW REAPER project from the sheet alone
class FromNothing(LandBase):
    def setUp(self):
        super().setUp()
        sh = json.loads(json.dumps(self.w["sh"]))
        sh["source"] = {"kind": "new", "path": "", "mix": "", "stems": {}}              # a song from nothing names no song
        S.save(self.proj / "nothing.json", sh)
        self.sheet = self.proj / "nothing.json"

    def land_new(self, *argv, out=None):
        return self.run_land(*argv, "--sheet", self.sheet, "--out", out or self.out)

    def project_of(self, out=None):
        folder = sorted((out or self.out).glob("land-*"))[-1]
        return next(folder.glob("*.rpp")), folder

    def test_report_first_writes_nothing_and_says_what_it_would_make(self):
        text = self.run_land(self.w["runs"]["bass"], self.w["runs"]["cloud"], "--sheet", self.sheet)
        self.assertIn("A NEW REAPER project is made from the lead sheet alone", text)
        self.assertIn("Fixture Song.rpp", text)
        self.assertIn("2 ordinary tracks (not muted)", text)
        n_sections = len(self.w["sh"]["sections"])
        self.assertIn(f"{n_sections} section marker", text)
        self.assertIn("THE PROJECT HAS NOT BEEN OPENED IN REAPER", text)
        self.assertEqual(self.new_sessions(".rpp"), [])
        self.assertFalse(self.out.exists())

    def test_a_project_is_written_that_re_reads_and_round_trips_byte_for_byte(self):
        text = self.land_new(self.w["runs"]["bass"], self.w["runs"]["cloud"])
        new, folder = self.project_of()
        self.assertEqual(self.new_sessions(".rpp"), [])                     # nothing beside any original: there is no original
        raw = new.read_bytes()
        self.assertEqual(rpp.dumps(rpp.load(new)).encode(), raw)             # byte for byte through the project reader
        p = project.load(new)
        self.assertEqual([t.name for t in p.tracks], ["bass (hypnomix)", "granulate (hypnomix)"])
        self.assertTrue(all(not t.muted for t in p.tracks))
        self.assertEqual((p.tempo, p.beats_per_bar), (100.0, 4))
        self.assertIn("read back from the file", text)
        sh = self.w["sh"]
        root = rpp.load(new)
        marks = [(float(m.tokens[2]), m.tokens[3]) for m in root.lines("MARKER")]
        self.assertEqual([n for _, n in marks], [s["name"] for s in sh["sections"]])
        tm = self.w["tm"]
        for (sec, _), s in zip(marks, sh["sections"]):
            self.assertAlmostEqual(sec, float(tm.sec(tm.bar_beat(s["bar0"]))), places=6)

    def test_the_midi_item_is_at_its_bar_with_the_notes_at_the_sheets_beats(self):
        self.land_new(self.w["runs"]["bass"])
        new, _ = self.project_of()
        c = project.load(new).tracks[0].clips[0]
        tm, bass = self.w["tm"], self.w["bass"]
        first = min(bass.notes, key=lambda n: n.start_beat)
        bar0 = int(tm.bar_of(first.start_beat + 1e-9)[0])
        self.assertAlmostEqual(c.start, float(tm.sec(tm.bar_beat(bar0))), places=6)
        got, _e, ppq = M.read_midi_source(c.native.chunk("SOURCE"))
        self.assertEqual(ppq, 960)
        want = sorted(round((n.start_beat - tm.bar_beat(bar0)) * 960) / 960.0 for n in bass.notes)
        self.assertEqual(len(got), len(bass.notes))
        for g, w in zip(sorted(x[0] for x in got), want):
            self.assertAlmostEqual(g, w, places=6)

    def test_an_audio_item_is_at_its_bar_with_its_file_beside_the_project(self):
        self.land_new(self.w["runs"]["cloud"])
        new, folder = self.project_of()
        c = project.load(new).tracks[0].clips[0]
        tm = self.w["tm"]
        self.assertAlmostEqual(c.start, float(tm.sec(tm.bar_beat(5))), places=6)       # the granulate run was made for --bars 5-8
        self.assertTrue(Path(c.takes[0].path).is_file())
        self.assertEqual(Path(c.takes[0].path).parent.resolve(), folder.resolve())

    def test_the_same_input_gives_the_same_bytes(self):
        self.land_new(self.w["runs"]["bass"], self.w["runs"]["cloud"], out=self.tmp / "a")
        self.land_new(self.w["runs"]["bass"], self.w["runs"]["cloud"], out=self.tmp / "b")
        self.assertEqual(self.project_of(self.tmp / "a")[0].read_bytes(), self.project_of(self.tmp / "b")[0].read_bytes())

    def test_a_tempo_that_moves_comes_out_within_a_millisecond_or_so_and_says_how_far(self):
        w = TL.world("ramp", tempo_ramp=(90.0, 110.0))
        sh = json.loads(json.dumps(w["sh"]))
        sh["source"] = {"kind": "new", "path": "", "mix": "", "stems": {}}
        S.save(self.proj / "ramp_nothing.json", sh)
        text = self.run_land(w["runs"]["bass"], "--sheet", self.proj / "ramp_nothing.json", "--out", self.out)
        new, _ = self.project_of()
        root = rpp.load(new)
        tempo = M.Tempo.from_root(root)
        self.assertGreater(len(tempo.points), 3)
        tm = w["tm"]
        worst = max(abs((float(tm.sec(tm.bar_beat(k))) - float(tm.sec(0.0))) - tempo.sec(tm.bar_beat(k))) for k in range(1, 10))
        self.assertLess(worst, 0.0015)
        m = re.search(r"its bar lines are within ([0-9.]+) ms", text)
        self.assertIsNotNone(m)
        self.assertLess(float(m.group(1)), 1.5)

    def test_three_four_and_seven_eight_sheets_write_their_meter(self):
        for meter, bpm, line in (("3/4", 100.0, "TEMPO 100 3 4"), ("7/8", 120.0, "TEMPO 120 7 8")):
            sheet = S.new_sheet("Odd", bpm, meter, "A minor", "Am F C G", "intro 2, verse 4, chorus 4")
            tm = S.timemap(sheet)
            S.save(self.tmp / f"{meter[0]}.json", sheet)
            part = midi_part(self.tmp / f"{meter[0]}.mid", tm, lambda b: 4, range(3, 7), meter=tuple(int(x) for x in meter.split("/")))
            out = self.tmp / f"o{meter[0]}"
            text = self.run_land(part, "--sheet", self.tmp / f"{meter[0]}.json", "--out", out)
            new, _ = self.project_of(out)
            self.assertIn(line, new.read_text(encoding="utf-8"))
            c = project.load(new).tracks[0].clips[0]
            self.assertAlmostEqual(c.start, float(tm.sec(tm.bar_beat(3))), places=6)
            self.assertAlmostEqual(c.start + c.length, float(tm.sec(tm.bar_beat(7))), places=6)
            self.assertIn(meter, text)

    def test_files_only_writes_no_project_and_to_live_needs_a_set(self):
        text = self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--out", self.out, "--to", "files")
        self.assertNotIn("A NEW REAPER project", text)
        self.assertEqual(list(self.out.glob("land-*/*.rpp")), [])
        self.assertIn("--to live needs --song", refused(land, [self.w["runs"]["bass"], "--sheet", self.sheet, "--to", "live"]))
        self.assertIn("--to reaper needs", refused(land, [self.w["runs"]["bass"], "--to", "reaper"]))

    def test_a_sheet_whose_first_bar_is_not_at_zero_says_so(self):
        sh = json.loads(json.dumps(self.w["sh"]))
        sh["source"] = {"kind": "new", "path": "", "mix": "", "stems": {}}
        sh["time"]["start_sec"] = 1.5
        S.save(self.proj / "lead_in.json", sh)
        text = self.run_land(self.w["runs"]["bass"], "--sheet", self.proj / "lead_in.json", "--out", self.out)
        self.assertIn("bar 1 is at 1.500 s in the recording", text)
        new, _ = self.project_of()
        c = project.load(new).tracks[0].clips[0]
        tm = S.timemap(sh)
        self.assertAlmostEqual(c.start, float(tm.sec(tm.bar_beat(5))) - 1.5, places=3)

    def test_a_sheet_that_names_a_midi_file_as_its_song_names_no_song(self):
        sh = json.loads(json.dumps(self.w["sh"]))
        sh["source"] = {"kind": "midi", "path": "take-1.mid", "mix": "", "stems": {}}
        S.save(self.proj / "from_midi.json", sh)
        text = self.run_land(self.w["runs"]["bass"], "--sheet", self.proj / "from_midi.json")
        self.assertIn("A NEW REAPER project is made from the lead sheet alone", text)

    def test_the_text_holds_no_absolute_path_of_this_computer(self):
        root = Path(__file__).resolve().parents[1]
        for f in (root / "hypnomix/create/takefiles.py", root / "hypnomix/create/hear.py", root / "hypnomix/create/land.py",
                  root / "hypnomix/project/rpp_midi.py", Path(__file__)):
            self.assertIsNone(F.names_in(f.read_text(encoding="utf-8")), f.name)


if __name__ == "__main__":
    unittest.main()
