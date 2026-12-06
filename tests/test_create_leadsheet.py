"""hypnomix leadsheet: the whole song on one editable page, read from a recording, a Live set or a REAPER project, or made from typed lines.

Everything is built in temporary folders from the foundation's fixture song, whose bar lines, key, chords, sections, feel, drum hits
and vocal rests are known, so the reading is compared with the truth by measurement. Nothing here judges how anything sounds.
"""
import io
import json
import shutil
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix import cli                                       # noqa: E402
from hypnomix.create import CreateError, audio, leadsheet as L, out as O, params as P, sheet as S   # noqa: E402

BAR_TOL_FILE_MS = 1.0          # a Live set or a REAPER project: the tempo map is exact
BAR_TOL_AUDIO_MS = 25.0        # bar lines followed from a recording: good to about one analysis frame of the beat tracker
HIT_TOL_MS = 3.0               # a drum's offset from the grid, read from a stem on exact bar lines
REL_TOL_MS = 4.0               # how far apart two drums sit, read from a recording (the grid cancels out)
_CACHE = {}
_TMP = []


def measured(line):
    sys.stderr.write("leadsheet measured: " + line + "\n")


def tmp_dir():
    d = Path(tempfile.mkdtemp(prefix="hypnomix-leadsheet-test-"))
    _TMP.append(d)
    return d


def tearDownModule():
    for d in _TMP:
        shutil.rmtree(d, ignore_errors=True)


def run(argv):
    """Run `hypnomix leadsheet ...`: returns {"text", "err", "summary"}."""
    buf = io.StringIO()
    res = {"err": None, "summary": None}
    with redirect_stdout(buf):
        try:
            res["summary"] = L.main([str(a) for a in argv])
        except CreateError as e:
            res["err"] = str(e)
    res["text"] = buf.getvalue()
    return res


def read_json(argv):
    r = run(list(argv) + ["--json"])
    assert r["err"] is None, r["err"]
    return json.loads(r["text"])


def song32():
    """32 bars at 140 BPM (55 s): intro 4, verse 8, chorus 8, verse 4, chorus 8, with files for every kind of source."""
    if "song" not in _CACHE:
        s = F.song(bars=32, bpm=140.0)
        d = tmp_dir()
        s.write_wavs(d / "wav")
        (d / "wav" / "stems").mkdir()
        for n in ("drums", "bass", "pad", "vocal"):
            shutil.copy(d / "wav" / f"{n}.wav", d / "wav" / "stems" / f"{n}.wav")
        _CACHE["song"] = (s, d / "wav", s.write_als(d / "als"), s.write_rpp(d / "rpp"))
    return _CACHE["song"]


def read_cached(name, argv):
    if name not in _CACHE:
        t = time.time()
        d = read_json(argv)
        _CACHE[name] = (d["sheet"], d, time.time() - t)
    return _CACHE[name]


def truth_gaps(s):
    return [(g["beat0"], g["beat1"]) for g in s.truth["vocal"]["gaps"] if g["beat1"] - g["beat0"] >= 1.0]


class ParamsAndHelp(unittest.TestCase):
    def test_parameter_tables_are_sound(self):
        self.assertEqual(P.check_tables(L.PARAMS, L.PRESETS), [])

    def test_presets_resolve(self):
        for name in L.PRESETS:
            self.assertEqual(P.resolve({}, L.PARAMS, L.PRESETS, name).preset, name)

    def test_the_help_is_the_module_docstring_and_says_what_it_does_not_do(self):
        ap = L.build_parser()
        self.assertIs(ap.description, L.__doc__)
        for word in ("NOT been measured", "never writes in place", "--approve", "--answer", "--click", "--new", "--set", "stated defaults",
                     "judged by ear", "-1 dBTP"):
            self.assertIn(word, L.__doc__)

    def test_no_forbidden_names_or_absolute_paths_in_the_module_or_the_article(self):
        root = Path(L.__file__).resolve().parents[2]
        for f in (Path(L.__file__), root / "hypnomix" / "app" / "wiki" / "articles" / "30-leadsheet.html"):
            hit = F.names_in(f.read_text(encoding="utf-8"))          # fingerprints in create_fixtures: no name is written out here
            self.assertIsNone(hit, f"{hit!r} in {f.name}")

    def test_it_is_a_registered_command(self):
        names = {n for _, cmds in cli.GROUPS for n, _, _ in cmds}
        self.assertIn("leadsheet", names)

    def test_the_article_names_the_command(self):
        root = Path(L.__file__).resolve().parents[2]
        text = (root / "hypnomix" / "app" / "wiki" / "articles" / "30-leadsheet.html").read_text(encoding="utf-8")
        self.assertIn("<code>leadsheet</code>", text)
        self.assertIn("group: Workshop", text)


class SmallPieces(unittest.TestCase):
    def test_chords_in_words(self):
        self.assertEqual(L.plain_chord("Cmaj7"), "C major 7")
        self.assertEqual(L.plain_chord("Am"), "A minor")
        self.assertEqual(L.plain_chord("F/C"), "F over C")
        self.assertEqual(L.plain_chord("G"), "G")
        self.assertEqual(L.plain_chord("N.C."), "no chord")

    def test_bars_in_words(self):
        self.assertEqual(L.bars_text([17, 18, 19, 20, 21, 22, 23, 24]), "bars 17 to 24")
        self.assertEqual(L.bars_text([5]), "bar 5")
        self.assertEqual(L.bars_text([2, 6, 10]), "bars 2, 6 and 10")
        self.assertIn("more", L.bars_text(list(range(1, 60, 4))))

    def test_section_names_follow_what_comes_back_and_how_loud_it_is(self):
        self.assertEqual(L.name_sections(list("ABCBC"), [.2, .3, .8, .3, .8]), ["intro", "verse", "chorus", "verse", "chorus"])
        self.assertEqual(L.name_sections(list("ABCA"), [.2, .3, .8, .2]), ["intro", "verse", "chorus", "outro"])
        self.assertEqual(L.name_sections(list("AAA"), [.3, .3, .3]), ["verse", "verse", "verse"])
        self.assertEqual(L.name_sections(list("ABCBCDCE"), [.2, .3, .8, .3, .8, .5, .8, .2]),
                         ["intro", "verse", "chorus", "verse", "chorus", "bridge", "chorus", "outro"])

    def test_a_flat_song_has_flat_energy(self):
        R = np.zeros((12, 15))
        R[:, 0] = np.linspace(-4.0, -4.01, 12)
        e = L.bar_energy(R, np.full(12, 4.0) + np.linspace(0, 0.1, 12))
        self.assertTrue(np.all(np.abs(e - 0.5) < 1e-9))

    def test_answers_and_sets_are_plain_sentences(self):
        sh = L.new_song(*self._new_args())
        with self.assertRaises(CreateError) as c:
            L.apply_set(sh, "key 99: C major")
        self.assertIn("no bar 99", str(c.exception))
        with self.assertRaises(CreateError) as c:
            L.apply_set(sh, "section 1-4: Chorus@7")
        self.assertIn("between 0 and 1", str(c.exception))
        with self.assertRaises(CreateError) as c:
            L.apply_set(sh, "role Nothing: keys")
        self.assertIn("no track called", str(c.exception))

    @staticmethod
    def _new_args():
        a = L.build_parser().parse_args(["--new", "T", "--bpm", "100", "--chords", "Am F C G", "--form", "intro 4, verse 8"])
        return a, P.resolve(a, L.PARAMS, L.PRESETS)


class ReadsALiveSet(unittest.TestCase):
    """The set's tempo map gives exact bar lines; everything else is read from the audio its clips play."""

    @classmethod
    def setUpClass(cls):
        cls.s, _, als, _ = song32()
        cls.sh, cls.d, cls.secs = read_cached("als", [als])
        measured(f"reading the 55 s, 32-bar Live set took {cls.secs:.1f} s")

    def test_the_bars_and_the_tempo_map(self):
        sh, s = self.sh, self.s
        self.assertEqual(len(sh["bars"]), 32)
        self.assertEqual(sh["source"]["kind"], "als")
        t0 = np.array([b["t0"] for b in sh["bars"]])
        err = np.abs(t0 - np.array(s.truth["bar_t0"][:-1])).max() * 1000
        measured(f"als: bar lines {err:.3f} ms from the truth")
        self.assertLess(err, BAR_TOL_FILE_MS)
        self.assertEqual(sh["time"]["kind"], "constant")
        self.assertAlmostEqual(sh["time"]["bpm"], 140.0)

    def test_the_key(self):
        keys = {(b["key"]["tonic"], b["key"]["mode"]) for b in self.sh["bars"]}
        self.assertEqual(keys, {(9, "minor")})

    def test_the_sections_and_their_names(self):
        got = [(x["name"], x["bar0"], x["bar1"]) for x in self.sh["sections"]]
        want = [(x["name"], x["bar0"], x["bar1"]) for x in self.s.truth["sections"]]
        self.assertEqual(got, want)
        self.assertEqual([x["id"] for x in self.sh["sections"]], ["intro", "verse1", "chorus1", "verse2", "chorus2"])
        self.assertTrue(all(x["chorus_like"] for x in self.sh["sections"] if x["name"] == "chorus"))
        for b in self.sh["bars"]:
            self.assertEqual(b["section"], next(x["id"] for x in self.sh["sections"] if x["bar0"] <= b["n"] <= x["bar1"]))

    def test_the_energy_follows_how_hard_each_part_plays(self):
        en = {x["name"]: x["energy"] for x in self.sh["sections"] if x["id"] in ("intro", "verse1", "chorus1")}
        self.assertLess(en["intro"], en["verse"])
        self.assertLess(en["verse"], en["chorus"])
        truth = np.array([next(x["energy"] for x in self.s.truth["sections"] if x["bar0"] <= b["n"] <= x["bar1"]) for b in self.sh["bars"]])
        got = np.array([b["energy"] for b in self.sh["bars"]])
        self.assertTrue(np.all((got >= 0) & (got <= 1)))
        corr = float(np.corrcoef(truth, got)[0, 1])
        measured(f"als: bar energy follows the known energy with a correlation of {corr:.3f}")
        self.assertGreater(corr, 0.95)

    def test_the_chords_and_how_sure_each_is(self):
        want = self.s.truth["chords"]
        got = [b["chords"][0]["label"] for b in self.sh["bars"]]
        right = [g == w for g, w in zip(got, want)]
        measured(f"als: {sum(right)} of {len(right)} first chords right")
        self.assertGreaterEqual(sum(right) / len(right), 0.9)
        sure = [(r, b["chords"][0]["conf"]) for r, b in zip(right, self.sh["bars"]) if b["chords"][0]["conf"] >= S.LOW_CONF]
        self.assertGreaterEqual(sum(1 for r, _ in sure if r) / max(1, len(sure)), 0.9)

    def test_the_feel_and_the_drum_hits(self):
        feel = self.sh["feel"]["roles"]
        truth = self.s.truth["offsets_ms"]
        for role in ("kick", "snare", "hat"):
            self.assertGreater(feel[role]["n"], 20, role)
            got = feel[role]["slot_offset_ms"][0]
            self.assertLess(abs(got - truth[role][0]), HIT_TOL_MS, f"{role}: {got} against {truth[role][0]}")
        self.assertIn("bass", feel)
        self.assertEqual(self.sh["feel"]["source_quality"], "measured")
        hits = self.sh["hits"]
        measured("als: hits found " + ", ".join(f"{r} {len(hits[r])} of {len(self.s.truth['hits'][r])}" for r in ("kick", "snare", "hat")))
        for role in ("kick", "snare", "hat"):
            want = len(self.s.truth["hits"][role])
            self.assertGreaterEqual(len(hits[role]), 0.88 * want, role)
            self.assertLessEqual(len(hits[role]), 1.05 * want, role)
        self.assertTrue(all(b["grid"] == "16" for b in self.sh["bars"]))

    def test_where_the_singer_rests(self):
        v = self.sh["vocal"]
        self.assertTrue(v["known"])
        want = self.s.truth["vocal"]["phrases"]
        self.assertEqual(len(v["phrases"]), len(want))
        for w, g in zip(want, v["phrases"]):
            self.assertLess(abs(g["beat0"] - w["beat0"]), 1.0)
            self.assertLess(abs(g["beat1"] - w["beat1"]), 1.0)
            self.assertGreaterEqual(g["pitch_hi"], g["pitch_lo"])
        gaps = [(g["beat0"], g["beat1"]) for g in S.gaps(self.sh, 1.0)]
        want_g = truth_gaps(self.s)
        self.assertEqual(len(gaps), len(want_g))
        for (a, b), (c, d) in zip(want_g, gaps):
            self.assertLess(abs(a - c), 1.0)
            self.assertLess(abs(b - d), 1.0)
        lo = self.sh["existing_roles"]["voice"]
        self.assertLessEqual(abs(lo["midi_lo"] - 60), 3)
        self.assertLessEqual(abs(lo["midi_hi"] - 71), 3)

    def test_what_the_song_has(self):
        roles = self.sh["existing_roles"]
        self.assertEqual(sorted(roles), ["bass", "drums", "pad", "voice"])
        self.assertEqual(roles["drums"]["tracks"], ["Drums"])
        b = roles["bass"]
        self.assertLessEqual(abs(b["midi_lo"] - 36), 3)
        self.assertLessEqual(abs(b["midi_hi"] - 47), 3)

    def test_the_sheet_is_sound_and_not_approved(self):
        self.assertEqual(S.validate(self.sh), [])
        self.assertFalse(self.sh["approved"])
        self.assertGreater(len(self.sh["questions"]), 0)
        self.assertEqual(self.sh["version"], 1)
        self.assertIn("how", self.sh["leadsheet"])


class ReadsAReaperProject(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s, _, _, rpp = song32()
        cls.sh, cls.d, cls.secs = read_cached("rpp", [rpp])

    def test_bars_sections_chords_feel_and_gaps(self):
        sh, s = self.sh, self.s
        self.assertEqual(sh["source"]["kind"], "rpp")
        self.assertEqual(len(sh["bars"]), 32)
        t0 = np.array([b["t0"] for b in sh["bars"]])
        self.assertLess(np.abs(t0 - np.array(s.truth["bar_t0"][:-1])).max() * 1000, BAR_TOL_FILE_MS)
        self.assertEqual([(x["bar0"], x["bar1"]) for x in sh["sections"]], [(x["bar0"], x["bar1"]) for x in s.truth["sections"]])
        got = [b["chords"][0]["label"] for b in sh["bars"]]
        self.assertGreaterEqual(sum(g == w for g, w in zip(got, s.truth["chords"])) / 32.0, 0.9)
        self.assertEqual(sh["key"] if "key" in sh else sh["bars"][0]["key"]["name"], "A minor")
        self.assertLess(abs(sh["feel"]["roles"]["snare"]["slot_offset_ms"][0] - 8.0), HIT_TOL_MS)
        self.assertEqual(len(S.gaps(sh, 1.0)), len(truth_gaps(s)))
        self.assertEqual(sorted(sh["existing_roles"]), ["bass", "drums", "pad", "voice"])


class ReadsARecording(unittest.TestCase):
    """A mix and its stems: the bar lines are followed from the beat, so they are only as good as the tracker (and said so)."""

    @classmethod
    def setUpClass(cls):
        cls.s, wav, _, _ = song32()
        cls.sh, cls.d, cls.secs = read_cached("audio", [wav / "mix.wav", "--stems", wav / "stems"])
        measured(f"reading the 55 s, 32-bar recording with its stems took {cls.secs:.1f} s")

    def test_bar_lines_follow_the_recording(self):
        sh = self.sh
        self.assertEqual(sh["source"]["kind"], "audio")
        self.assertEqual(sh["time"]["kind"], "bars")
        t0 = np.array([b["t0"] for b in sh["bars"]])
        n = min(len(t0), 32)
        err = np.abs(t0[:n] - np.array(self.s.truth["bar_t0"][:n])).max() * 1000
        measured(f"audio: bar lines {err:.1f} ms from the truth (largest of {n})")
        self.assertEqual(len(sh["bars"]), 32)
        self.assertLess(err, BAR_TOL_AUDIO_MS)

    def test_key_sections_chords_and_grid(self):
        sh, s = self.sh, self.s
        self.assertEqual({(b["key"]["tonic"], b["key"]["mode"]) for b in sh["bars"]}, {(9, "minor")})
        got = [x["bar0"] for x in sh["sections"]]
        want = [x["bar0"] for x in s.truth["sections"]]
        self.assertEqual(len(got), len(want))
        for g, w in zip(got, want):
            self.assertLessEqual(abs(g - w), 1)
        self.assertEqual([x["name"] for x in sh["sections"]], ["intro", "verse", "chorus", "verse", "chorus"])
        labels = [b["chords"][0]["label"] for b in sh["bars"]]
        self.assertGreaterEqual(sum(g == w for g, w in zip(labels, s.truth["chords"])) / 32.0, 0.85)
        self.assertTrue(all(b["grid"] == "16" for b in sh["bars"]))

    def test_the_players_sit_where_they_were_put_relative_to_each_other(self):
        feel = self.sh["feel"]["roles"]
        k, sn, h = (feel[r]["slot_offset_ms"][0] for r in ("kick", "snare", "hat"))
        measured(f"audio: snare - kick = {sn - k:.1f} ms (truth 8), kick - hat = {k - h:.1f} ms (truth 4)")
        self.assertLess(abs((sn - k) - 8.0), REL_TOL_MS)
        self.assertLess(abs((k - h) - 4.0), REL_TOL_MS)
        self.assertLess(max(abs(k), abs(sn), abs(h)), 12.0)           # the bar lines were put on the drums

    def test_rests_and_roles(self):
        sh = self.sh
        self.assertTrue(sh["vocal"]["known"])
        self.assertEqual(len(sh["vocal"]["phrases"]), len(self.s.truth["vocal"]["phrases"]))
        self.assertEqual(sorted(sh["existing_roles"]), ["bass", "drums", "pad", "voice"])

    def test_the_notes_say_what_was_done_to_the_bar_lines(self):
        text = " ".join(self.d["warnings"])
        self.assertIn("bar lines", text)

    def test_a_mix_alone_has_no_vocal_and_no_roles_and_says_so(self):
        _, wav, _, _ = song32()
        d = read_json([wav / "mix.wav", "--no-key-check"])
        sh = d["sheet"]
        self.assertFalse(sh["vocal"]["known"])
        self.assertEqual(sh["existing_roles"], {})
        text = " ".join(d["warnings"])
        self.assertIn("singer rests is not known", text)
        self.assertIn("single mix", text)
        self.assertGreater(len(sh["hits"]["snare"]) + len(sh["hits"]["hat"]), 20)           # the drums are pulled out of the mix, roughly


class ASlowerSong(unittest.TestCase):
    def test_bar_lines_followed_from_a_recording_at_100_bpm(self):
        s = F.song(bars=32, bpm=100.0)
        d = tmp_dir()
        s.write_wavs(d)
        t = time.time()
        sh = read_json([d / "mix.wav", "--no-key-check"])["sheet"]
        secs = time.time() - t
        t0 = np.array([b["t0"] for b in sh["bars"]])
        n = min(len(t0), 32)
        err = np.abs(t0[:n] - np.array(s.truth["bar_t0"][:n]))
        measured(f"audio at 100 BPM: bar lines {err.max() * 1000:.1f} ms from the truth at most, {np.median(err) * 1000:.1f} ms in the middle "
                 f"(a mix alone, {secs:.1f} s for {s.seconds:.0f} s of audio)")
        self.assertEqual(len(sh["bars"]), 32)
        self.assertLess(err.max() * 1000, BAR_TOL_AUDIO_MS)
        self.assertEqual([x["bar0"] for x in sh["sections"]], [x["bar0"] for x in s.truth["sections"]])
        self.assertTrue(all(b["grid"] == "16" for b in sh["bars"]))


class ASwungSong(unittest.TestCase):
    def test_a_triplet_feel_is_a_triplet_grid_and_a_measured_swing(self):
        s = F.song(bars=16, bpm=110.0, swing=0.667, form="intro 4, verse 6, chorus 6")
        sh = read_json([s.write_als(tmp_dir()), "--no-key-check"])["sheet"]
        self.assertEqual({b["grid"] for b in sh["bars"]}, {"8t"})
        for role in ("kick", "snare", "hat"):
            self.assertAlmostEqual(sh["feel"]["roles"][role]["swing"], 0.667, delta=0.02, msg=role)
        self.assertIn("eighth-note triplets", L.chart_text(sh))


class TempoRamp(unittest.TestCase):
    def test_a_tempo_map_in_a_live_set_gives_exact_bar_lines(self):
        s = F.song(bars=24, bpm=100.0, tempo_ramp=(90.0, 110.0), form="intro 4, verse 8, chorus 8, outro 4")
        d = tmp_dir()
        als = s.write_als(d)
        sh = read_json([als, "--no-key-check"])["sheet"]
        t0 = np.array([b["t0"] for b in sh["bars"]])
        self.assertEqual(len(sh["bars"]), 24)
        self.assertLess(np.abs(t0 - np.array(s.truth["bar_t0"][:-1])).max() * 1000, BAR_TOL_FILE_MS)
        self.assertEqual(sh["time"]["kind"], "points")
        self.assertEqual([x["bar0"] for x in sh["sections"]], [1, 5, 13, 21])
        self.assertEqual([x["name"] for x in sh["sections"]], ["intro", "verse", "chorus", "outro"])


class KeyChange(unittest.TestCase):
    def test_a_key_change_is_read_and_a_section_holds_its_key(self):
        s = F.song(bars=24, bpm=130.0, form="intro 4, verse 8, chorus 8, outro 4", key_change=(13, "D major", "D Bm G A"))
        d = tmp_dir()
        sh = read_json([s.write_als(d)])["sheet"]
        names = [b["key"]["name"] for b in sh["bars"]]
        self.assertEqual(names[0], "A minor")
        self.assertEqual(names[-1], "D major")
        first = next(i for i, n in enumerate(names) if n == "D major") + 1
        self.assertLessEqual(abs(first - 13), 1)
        chorus = next(x for x in sh["sections"] if x["name"] == "chorus")
        self.assertEqual(chorus["key"], "D major")
        qs = [q for q in sh["questions"] if q["kind"] == "key"]
        self.assertGreaterEqual(len(qs), 1)                         # a relative pair is a question: two keys, two questions


class QuestionsAndAnswers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s, _, als, _ = song32()
        cls.sheet, cls.d, _ = read_cached("als", [als])
        cls.dir = tmp_dir()
        cls.path = cls.dir / "sheet.json"
        cls.path.write_text(json.dumps(cls.sheet), encoding="utf-8")

    def qs(self, sheet=None, kind=None):
        return [(i, q) for i, q in enumerate((sheet or self.sheet)["questions"], 1) if kind is None or q["kind"] == kind]

    def test_an_ambiguous_chord_is_a_question_in_plain_words_and_the_bars_are_grouped(self):
        cq = self.qs(kind="chord")
        self.assertGreaterEqual(len(cq), 1)
        i, q = cq[0]
        self.assertIn(" or ", q["text"])
        self.assertIn("sure", q["text"])
        self.assertTrue(q["text"].startswith("bar"))
        multi = [q for _, q in cq if len(q["bars"]) > 1]
        self.assertTrue(multi, "a chord that repeats with the same doubt is one question, not one per bar")
        self.assertTrue(any("major 7" in q["text"] for _, q in cq))

    def test_the_key_the_notes_cannot_settle_is_a_question(self):
        kq = self.qs(kind="key")
        self.assertEqual(len(kq), 1)
        self.assertEqual(kq[0][1]["options"], ["A minor", "C major"])
        self.assertEqual(kq[0][1]["bars"], list(range(1, 33)))

    def test_the_sections_are_a_question_because_the_names_are_guesses(self):
        sq = self.qs(kind="sections")
        self.assertEqual(len(sq), 1)
        self.assertIn("guesses", sq[0][1]["text"])

    def test_answering_a_chord_question_removes_it_and_sets_the_chords(self):
        i, q = self.qs(kind="chord")[0]
        label = q["alt"]
        r = run([self.path, "--answer", f"{i}={label}", "--json"])
        self.assertIsNone(r["err"])
        sh = json.loads(r["text"])["sheet"]
        self.assertNotIn(q["text"], [x["text"] for x in sh["questions"]])
        self.assertEqual(len(sh["questions"]), len(self.sheet["questions"]) - 1)
        for bn in q["bars"]:
            c = sh["bars"][bn - 1]["chords"][0]
            self.assertEqual(c["label"], label)
            self.assertEqual(c["conf"], 1.0)
        self.assertEqual(sh["leadsheet"]["answers"][-1]["answer"], label)
        self.assertFalse(sh["approved"])
        self.assertEqual(S.validate(sh), [])

    def test_ok_keeps_the_chord_as_heard_and_makes_it_sure(self):
        i, q = self.qs(kind="chord")[0]
        sh = json.loads(run([self.path, "--answer", f"{i}=ok", "--json"])["text"])["sheet"]
        for bn in q["bars"]:
            c = sh["bars"][bn - 1]["chords"][0]
            self.assertEqual(c["label"], q["label"])
            self.assertEqual(c["conf"], 1.0)

    def test_every_answer_refers_to_the_numbering_of_the_sheet_given(self):
        n = len(self.sheet["questions"])
        argv = [self.path] + [x for i, q in self.qs() for x in ("--answer", f"{i}=ok")] + ["--json"]
        sh = json.loads(run(argv)["text"])["sheet"]
        self.assertEqual(sh["questions"], [])
        self.assertEqual(len(sh["leadsheet"]["answers"]), n)

    def test_a_correction_that_settles_a_question_removes_it(self):
        i, q = self.qs(kind="chord")[0]
        sets = [x for bn in q["bars"] for x in ("--set", f"{bn}: {q['label']}")]
        sh = json.loads(run([self.path] + sets + ["--json"])["text"])["sheet"]
        self.assertNotIn(q["text"], [x["text"] for x in sh["questions"]])

    def test_answering_the_key_sets_every_bar(self):
        i, q = self.qs(kind="key")[0]
        sh = json.loads(run([self.path, "--answer", f"{i}=C major", "--json"])["text"])["sheet"]
        self.assertEqual({b["key"]["name"] for b in sh["bars"]}, {"C major"})
        self.assertTrue(all(b["key"]["conf"] == 1.0 for b in sh["bars"]))
        self.assertEqual([x for x in sh["questions"] if x["kind"] == "key"], [])

    def test_bad_answers_are_one_plain_sentence(self):
        for argv, word in ((["--answer", "99=ok"], "no question 99"), (["--answer", "3"], "write it like"), (["--answer", "x=ok"], "number"),
                           (["--answer", "1=ok", "--answer", "1=ok"], "twice")):
            r = run([self.path] + argv)
            self.assertIsNotNone(r["err"], argv)
            self.assertIn(word, r["err"])
            self.assertNotIn("Traceback", r["err"])
        i, q = self.qs(kind="chord")[0]
        r = run([self.path, "--answer", f"{i}=not a chord"])
        self.assertIn("answer with a chord", r["err"])
        i, q = self.qs(kind="sections")[0]
        self.assertIn("--set", run([self.path, "--answer", f"{i}=no"])["err"])

    def test_the_questions_are_printed_first_and_numbered(self):
        text = run([self.path, "--show"])["text"]
        self.assertLess(text.index("QUESTIONS"), text.index("[intro]"))
        self.assertIn("  1. ", text)


class Editing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        a = L.build_parser().parse_args(["--new", "Edit me", "--bpm", "100", "--chords", "Am F C G", "--form", "intro 4, verse 8, chorus 8"])
        cls.sheet = L.new_song(a, P.resolve(a, L.PARAMS, L.PRESETS))
        cls.dir = tmp_dir()
        cls.path = cls.dir / "s.json"
        cls.path.write_text(json.dumps(cls.sheet), encoding="utf-8")

    def edit(self, *argv):
        r = run([self.path, "--json"] + list(argv))
        self.assertIsNone(r["err"], r["err"])
        return json.loads(r["text"])["sheet"]

    def test_chords_keys_and_sections_are_set_in_words(self):
        sh = self.edit("--set", "6.3: F/C", "--set", "5-6: Dm", "--set", "key 9-16: C major", "--set", "section 13-16: bridge@0.7")
        self.assertEqual([c["label"] for c in sh["bars"][4]["chords"]], ["Dm"])
        self.assertEqual(sh["bars"][4]["chords"][0]["conf"], 1.0)
        self.assertEqual(sh["bars"][8]["key"]["name"], "C major")
        self.assertEqual(sh["bars"][7]["key"]["name"], "A minor")
        names = [(s["id"], s["bar0"], s["bar1"]) for s in sh["sections"]]
        self.assertEqual(names, [("intro", 1, 4), ("verse", 5, 12), ("bridge", 13, 16), ("chorus", 17, 20)])
        self.assertAlmostEqual(next(s for s in sh["sections"] if s["id"] == "bridge")["energy"], 0.7)
        self.assertTrue(all(sh["bars"][i]["energy"] == 0.7 for i in range(12, 16)))
        self.assertEqual(S.validate(sh), [])
        self.assertEqual(sh["bars"][12]["section"], "bridge")

    def test_a_section_in_the_middle_cuts_the_one_around_it(self):
        sh = self.edit("--set", "section 7-9: break")
        self.assertEqual([(s["id"], s["bar0"], s["bar1"]) for s in sh["sections"]],
                         [("intro", 1, 4), ("verse1", 5, 6), ("break", 7, 9), ("verse2", 10, 12), ("chorus", 13, 20)])

    def test_the_role_of_a_track_can_be_set(self):
        sh = json.loads(json.dumps(self.sheet))
        sh["existing_roles"] = {"other": {"tracks": ["Track 3"], "midi_lo": None, "midi_hi": None}}
        p = self.dir / "r.json"
        p.write_text(json.dumps(sh), encoding="utf-8")
        out = json.loads(run([p, "--set", "role Track 3: keys", "--json"])["text"])["sheet"]
        self.assertEqual(out["existing_roles"], {"keys": {"tracks": ["Track 3"], "midi_lo": None, "midi_hi": None}})

    def test_an_edit_makes_the_new_sheet_not_approved_and_approve_marks_it(self):
        self.assertTrue(self.sheet["approved"])
        sh = self.edit("--set", "5: Dm")
        self.assertFalse(sh["approved"])
        self.assertNotIn("approval", sh)
        sh2 = self.edit("--set", "5: Dm", "--approve")
        self.assertTrue(sh2["approved"])
        self.assertEqual(sh2["approval"]["content_hash"], L.content_hash(sh2))
        self.assertEqual(L.approval_state(sh2), "approved")

    def test_a_hand_edit_after_approval_is_noticed(self):
        sh = self.edit("--approve")
        self.assertEqual(L.approval_state(sh), "approved")
        sh["bars"][2]["chords"][0]["label"] = "Em"
        sh["bars"][2]["chords"][0]["root_pc"] = 4
        sh["bars"][2]["chords"][0]["quality"] = "min"
        sh["bars"][2]["chords"][0]["pcs"] = [4, 7, 11]
        self.assertEqual(L.approval_state(sh), "changed")
        self.assertIn("approved and then changed", L.chart_text(sh))

    def test_a_bad_set_is_one_plain_sentence(self):
        for text, word in (("99: Am", "no bar 99"), ("foo", "can't read"), ("key x: C major", "can't read the bars"),
                           ("section 1-4: 5chorus", "named in words"), ("role Track 9: keys", "no track called")):
            r = run([self.path, "--set", text])
            self.assertIsNotNone(r["err"], text)
            self.assertIn(word, r["err"], text)

    def test_nothing_is_written_over_the_sheet_you_gave(self):
        before = self.path.read_bytes()
        out = self.dir / "out"
        r = run([self.path, "--set", "5: Dm", "--out", out])
        self.assertIsNone(r["err"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertTrue((out / "leadsheet-1" / "sheet.json").is_file())
        sh = S.load(out / "leadsheet-1" / "sheet.json")
        self.assertEqual(sh["bars"][4]["chords"][0]["label"], "Dm")


class MadeFromNothing(unittest.TestCase):
    CHORDS = "Am F C G"
    FORM = "intro 4, verse 8, chorus 8, verse 8, chorus 8, outro 4"

    def test_a_new_sheet_has_the_bars_the_key_the_form_and_the_stated_feel(self):
        d = read_json(["--new", "Song One", "--bpm", "92", "--key", "A minor", "--chords", self.CHORDS, "--form", self.FORM])
        sh = d["sheet"]
        self.assertEqual(len(sh["bars"]), 40)
        self.assertEqual(sh["name"], "Song One")
        self.assertTrue(sh["approved"])
        self.assertEqual(sh["time"]["kind"], "constant")
        self.assertEqual(sh["time"]["bpm"], 92.0)
        self.assertEqual([s["name"] for s in sh["sections"]], ["intro", "verse", "chorus", "verse", "chorus", "outro"])
        self.assertEqual([b["chords"][0]["label"] for b in sh["bars"][:6]], ["Am", "F", "C", "G", "Am", "F"])
        self.assertEqual({b["key"]["name"] for b in sh["bars"]}, {"A minor"})
        self.assertEqual(sh["feel"]["source_quality"], "default")
        feel, measured_ = S.feel_role(sh, "kick")
        self.assertFalse(measured_)
        self.assertEqual(feel["jitter_ms"], S.DEFAULT_JITTER_MS)
        self.assertEqual(sh["hits"], {"kick": [], "snare": [], "hat": [], "other": []})
        self.assertFalse(sh["vocal"]["known"])
        self.assertIn("stated defaults", d["warnings"] and " ".join(d["warnings"]) or run(["--new", "x", "--bpm", "90", "--chords", "Am"])["text"])
        self.assertEqual(S.validate(sh), [])
        self.assertEqual(L.approval_state(sh), "approved")

    def test_the_report_says_the_feel_is_the_stated_defaults(self):
        r = run(["--new", "Song One", "--bpm", "92", "--chords", self.CHORDS])
        self.assertIn("stated defaults", r["text"])
        self.assertIn("nothing was measured", r["text"])
        self.assertIn("worked out from the chords", r["text"])
        self.assertIn("key A minor", r["text"])

    def test_it_round_trips_through_a_file(self):
        out = tmp_dir()
        r = run(["--new", "Round", "--bpm", "104", "--key", "D major", "--chords", "D A Bm G", "--form", "verse 8, chorus 8", "--out", out])
        self.assertIsNone(r["err"])
        folder = out / "leadsheet-1"
        sh = S.load(folder / "sheet.json")
        again = json.loads(run([folder / "sheet.json", "--json"])["text"])["sheet"]
        self.assertEqual(again["bars"], sh["bars"])
        self.assertEqual(again["sections"], sh["sections"])
        self.assertEqual(again["time"], sh["time"])
        self.assertTrue((folder / "leadsheet.txt").is_file())
        self.assertTrue((folder / "sheet.json.prov.json").is_file())
        self.assertIn("Round", (folder / "leadsheet.txt").read_text(encoding="utf-8"))

    def test_a_waltz_has_bars_of_three_beats(self):
        sh = read_json(["--new", "Waltz", "--bpm", "84", "--meter", "3/4", "--key", "D major", "--chords", "| D | A | Bm | G |"])["sheet"]
        self.assertEqual(sh["meter"], [3, 4])
        self.assertEqual({b["beats"] for b in sh["bars"]}, {3.0})
        tm = S.timemap(sh)
        self.assertAlmostEqual(float(tm.sec(3.0)), 3 * 60 / 84.0, places=6)
        self.assertEqual(len(sh["bars"]), 4)

    def test_two_chords_in_a_bar_and_a_tempo_map(self):
        sh = read_json(["--new", "Two", "--bpm", "100", "--key", "C major", "--chords", "| C . G . | Am | F G |"])["sheet"]
        self.assertEqual([c["label"] for c in sh["bars"][0]["chords"]], ["C", "G"])
        self.assertEqual([c["tw"] for c in sh["bars"][2]["chords"]], [0, 24])

    def test_missing_pieces_are_one_plain_sentence(self):
        self.assertIn("--bpm", run(["--new", "x", "--chords", "Am"])["err"])
        self.assertIn("--chords", run(["--new", "x", "--bpm", "90"])["err"])
        self.assertIn("can't read the meter", run(["--new", "x", "--bpm", "90", "--chords", "Am", "--meter", "wobble"])["err"])
        self.assertIn("can't read the chord", run(["--new", "x", "--bpm", "90", "--chords", "Am Zz"])["err"])
        self.assertIn("nothing to do", run([])["err"])
        f = tmp_dir() / "x.wav"
        f.write_bytes(b"")
        self.assertIn("from nothing", run(["--new", "x", "--bpm", "90", "--chords", "Am", str(f)])["err"])

    def test_chords_beyond_the_form_leave_a_question(self):
        sh = read_json(["--new", "Long", "--bpm", "90", "--key", "A minor", "--chords", "Am F C G Dm Em", "--form", "intro 4"])["sheet"]
        self.assertTrue(sh["questions"])
        self.assertEqual(sh["questions"][0]["kind"], "note")


class ReportFirstAndFiles(unittest.TestCase):
    def test_nothing_is_written_without_out(self):
        d = tmp_dir()
        r = run(["--new", "Quiet", "--bpm", "90", "--chords", "Am F"])
        self.assertIn("Report only: nothing was written", r["text"])
        self.assertEqual(list(d.iterdir()), [])

    def test_out_writes_new_folders_each_time_and_never_over_a_file(self):
        out = tmp_dir() / "o"
        for n in (1, 2):
            self.assertIsNone(run(["--new", "Again", "--bpm", "90", "--chords", "Am F", "--out", out])["err"])
            self.assertTrue((out / f"leadsheet-{n}" / "sheet.json").is_file())
        man = json.loads((out / "leadsheet-1" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(man["command"], "leadsheet")
        prov = json.loads((out / "leadsheet-1" / "sheet.json.prov.json").read_text(encoding="utf-8"))
        self.assertIn("no AI model", prov["made_by"])

    def test_same_input_same_bytes(self):
        a, b = tmp_dir(), tmp_dir()
        for d in (a, b):
            run(["--new", "Same", "--bpm", "90", "--chords", "Am F C G", "--form", "verse 4, chorus 4", "--out", d])
        self.assertEqual((a / "leadsheet-1" / "sheet.json").read_bytes(), (b / "leadsheet-1" / "sheet.json").read_bytes())
        self.assertEqual((a / "leadsheet-1" / "leadsheet.txt").read_bytes(), (b / "leadsheet-1" / "leadsheet.txt").read_bytes())

    def test_reading_the_same_recording_twice_gives_the_same_sheet(self):
        _, _, als, _ = song32()
        sh1, _, _ = read_cached("als", [als])
        sh2 = read_json([als])["sheet"]
        self.assertEqual(json.dumps(sh1, sort_keys=True), json.dumps(sh2, sort_keys=True))

    def test_takes_and_lock_are_refused(self):
        base = ["--new", "x", "--bpm", "90", "--chords", "Am"]
        self.assertIn("--takes", run(base + ["--takes", "3"])["err"])
        self.assertIn("--lock", run(base + ["--lock", "1"])["err"])

    def test_the_json_document_carries_the_sheet_and_the_questions(self):
        d = read_json(["--new", "J", "--bpm", "90", "--chords", "Am F"])
        for k in ("sheet", "questions", "approved", "mode", "files", "warnings"):
            self.assertIn(k, d)
        self.assertEqual(d["mode"], "new")

    def test_a_missing_file_is_one_plain_sentence(self):
        r = run(["nowhere.wav"])
        self.assertIn("can't find", r["err"])
        r = run([tmp_dir() / "x.wav", "--vocal", "nope.wav"])
        self.assertIsNotNone(r["err"])


class Approval(unittest.TestCase):
    """A generator (anything built on out.Run.load_sheet) stops at a sheet nobody has approved that holds doubtful chords."""

    @classmethod
    def setUpClass(cls):
        _, _, als, _ = song32()
        sh, _, _ = read_cached("als", [als])
        cls.dir = tmp_dir()
        cls.path = cls.dir / "draft.json"
        cls.path.write_text(json.dumps(sh), encoding="utf-8")
        cls.approved = cls.dir / "approved"
        run([cls.path, "--approve", "--out", cls.approved])

    def load(self, path, draft=False):
        a = O.parser("stub", "x").parse_args(["--sheet", str(path)] + (["--draft"] if draft else []))
        r = O.Run.from_args("stub", a, {})
        r.load_sheet()
        return r

    def test_a_generator_refuses_the_unapproved_sheet_with_doubtful_chords(self):
        with self.assertRaises(CreateError) as c:
            self.load(self.path)
        self.assertIn("not approved", str(c.exception))
        self.assertIn("--draft", str(c.exception))

    def test_draft_goes_ahead_and_says_so(self):
        r = self.load(self.path, draft=True)
        self.assertTrue(any("going ahead because of --draft" in w for w in r.warnings))

    def test_the_approved_sheet_is_used_as_it_is(self):
        p = self.approved / "leadsheet-1" / "sheet.json"
        r = self.load(p)
        self.assertEqual(r.warnings, [])
        self.assertEqual(L.approval_state(r.sheet), "approved")


class TheClick(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s, _, als, _ = song32()
        cls.sh, _, _ = read_cached("als", [als])
        cls.dir = tmp_dir()
        cls.sheet_path = cls.dir / "sheet.json"
        cls.sheet_path.write_text(json.dumps(cls.sh), encoding="utf-8")
        cls.out = cls.dir / "out"
        t = time.time()
        cls.r = run([cls.sheet_path, "--click", "--song", als, "--out", cls.out])
        cls.secs = time.time() - t
        cls.folder = cls.out / "leadsheet-1"

    def test_the_files_exist_and_stay_at_or_under_minus_one_dbtp(self):
        self.assertIsNone(self.r["err"])
        for name in ("click.wav", "click-with-song.wav"):
            y, sr = audio.load(self.folder / name)
            tp = audio.true_peak_db(y, sr)
            measured(f"{name}: true peak {tp:.2f} dBTP")
            self.assertLessEqual(tp, -1.0 + 1e-6, name)
            self.assertTrue((self.folder / (name + ".prov.json")).is_file())
        y, sr = audio.load(self.folder / "click.wav")
        self.assertGreaterEqual(len(y) / sr, self.sh["bars"][-1]["t1"])
        self.assertIn("a sketch, not your instrument", self.r["text"])

    def test_a_click_sits_on_every_bar_line_and_beat(self):
        from scipy.signal import butter, sosfilt
        y, sr = audio.load(self.folder / "click.wav")
        hp = sosfilt(butter(4, 1200, "highpass", fs=sr, output="sos"), y[:, 0])
        env = np.abs(hp)
        top = float(env.max())
        tm = S.timemap(self.sh)
        bar_hits, beat_hits = [], []
        for b in range(1, 33):
            for k in range(4):
                t = float(tm.sec(tm.bar_beat(b) + k))
                i = int(round(t * sr))
                seg = env[i:i + int(0.006 * sr)]
                (bar_hits if k == 0 else beat_hits).append(float(seg.max()))
        self.assertGreater(min(bar_hits), 0.3 * top)
        self.assertGreater(min(beat_hits), 0.1 * top)
        quiet = float(env[int(round((float(tm.sec(2.5)) + 0.05) * sr)):int(round((float(tm.sec(2.5)) + 0.1) * sr))].max())
        self.assertLess(quiet, 0.05 * top)                          # between clicks there is no click
        measured(f"click: every one of {len(bar_hits)} bar lines carries a click, and every other beat too")

    def test_the_chord_roots_are_the_chords_low_notes(self):
        y, sr = audio.load(self.folder / "click.wav")
        mono = y[:, 0].astype(np.float64)
        tm = S.timemap(self.sh)
        right = 0
        for b in self.sh["bars"]:
            c = b["chords"][0]
            t0 = float(tm.sec(b["beat0"])) + 0.25
            t1 = float(tm.sec(b["beat0"] + 3.5))
            seg = mono[int(t0 * sr):int(t1 * sr)]
            spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
            f = np.fft.rfftfreq(len(seg), 1 / sr)
            lo = (f > 40) & (f < 220)
            hz = float(f[lo][int(np.argmax(spec[lo]))])
            pc = int(round(12 * np.log2(hz / 440.0) + 69)) % 12
            right += int(pc == c["root_pc"])
        measured(f"click: the low note is the chord's root in {right} of 32 bars")
        self.assertGreaterEqual(right, 30)

    def test_the_song_with_the_click_keeps_the_song_at_its_level(self):
        song, sr = audio.load(self.folder / "click-with-song.wav")
        orig = song32()[1] / "mix.wav"
        base, _ = audio.load(orig)
        n = min(len(base), len(song))
        # the song plus a click far under it: the difference is small next to the song
        diff = song[:n].astype(np.float64) - base[:n].astype(np.float64)
        self.assertLess(np.sqrt(np.mean(diff ** 2)), 0.5 * np.sqrt(np.mean(base[:n].astype(np.float64) ** 2)))

    def test_a_click_alone_when_the_song_is_not_found(self):
        out = self.dir / "out2"
        sh = json.loads(json.dumps(self.sh))
        sh["source"] = {"kind": "new", "path": "", "mix": "", "stems": {}}
        p = self.dir / "nosong.json"
        p.write_text(json.dumps(sh), encoding="utf-8")
        r = run([p, "--click", "--out", out])
        self.assertIsNone(r["err"])
        self.assertTrue((out / "leadsheet-1" / "click.wav").is_file())
        self.assertFalse((out / "leadsheet-1" / "click-with-song.wav").exists())
        self.assertIn("--song FILE", r["text"])

    def test_a_click_on_a_new_sheet(self):
        out = tmp_dir()
        r = run(["--new", "Click", "--bpm", "120", "--chords", "Am F C G", "--click", "--out", out])
        self.assertIsNone(r["err"])
        y, sr = audio.load(out / "leadsheet-1" / "click.wav")
        self.assertLessEqual(audio.true_peak_db(y, sr), -1.0 + 1e-6)
        self.assertAlmostEqual(len(y) / sr, 4 * 2.0, delta=0.001)             # exactly the four bars (it used to run half a second on)


class FillingASheetFromChords(unittest.TestCase):
    """hypnomix chords makes bars, key and chords; leadsheet with the same song and that sheet fills the rest and keeps the rest."""

    def test_the_bar_lines_and_chords_of_the_given_sheet_are_kept(self):
        from hypnomix.create import chords as CH
        s = F.song(bars=24, bpm=130.0, form="intro 4, verse 8, chorus 8, outro 4")
        d = tmp_dir()
        s.write_wavs(d / "w")
        buf = io.StringIO()
        with redirect_stdout(buf):
            CH.main([str(d / "w" / "mix.wav"), "--out", str(d / "c")])
        base_path = d / "c" / "chords-1" / "sheet.json"
        base = json.loads(base_path.read_text(encoding="utf-8"))
        self.assertEqual(len(base["sections"]), 1)
        dd = read_json([d / "w" / "mix.wav", "--stems", d / "w", "--sheet", base_path, "--no-key-check"])
        sh = dd["sheet"]
        self.assertEqual(len(sh["bars"]), len(base["bars"]))
        self.assertTrue(all(a["t0"] == b["t0"] and a["t1"] == b["t1"] for a, b in zip(sh["bars"], base["bars"])))
        self.assertEqual([b["chords"] for b in sh["bars"]], [b["chords"] for b in base["bars"]])
        self.assertGreater(len(sh["sections"]), 1)
        self.assertTrue(sh["hits"]["kick"])
        self.assertTrue(sh["vocal"]["known"])
        self.assertFalse(sh["approved"])
        # the questions hypnomix chords left on the sheet are still questions here, and can be answered
        qs = [q for q in dd["sheet"]["questions"] if q["kind"] == "chord"]
        self.assertTrue(qs)
        shown = run([base_path, "--show"])["text"]
        self.assertIn("QUESTIONS", shown)
        self.assertIn("  1. ", shown)
        i = next(n for n, q in enumerate(L.normalise_questions(json.loads(base_path.read_text(encoding="utf-8"))), 1) if q["kind"] == "chord")
        out = json.loads(run([base_path, "--answer", f"{i}=ok", "--json"])["text"])["sheet"]
        self.assertEqual(len(out["questions"]), len(json.loads(base_path.read_text(encoding="utf-8"))["questions"]) - 1)


class OtherSources(unittest.TestCase):
    def test_a_midi_file_gives_exact_chords_a_measured_feel_and_the_sung_rests(self):
        from hypnomix.create import smf
        s = F.song(bars=24, bpm=120.0, form="intro 4, verse 8, chorus 8, outro 4")
        d = tmp_dir()
        mid = d / "song.mid"
        smf.write_smf(mid, list(s.parts.values()), s.timemap, meter=(4, 4), name="song")
        sh = read_json([mid])["sheet"]
        self.assertEqual(len(sh["bars"]), 24)
        self.assertEqual([b["chords"][0]["label"] for b in sh["bars"]], s.truth["chords"])
        self.assertTrue(all(b["chords"][0]["conf"] == 1.0 for b in sh["bars"]))
        self.assertLess(abs(sh["feel"]["roles"]["snare"]["slot_offset_ms"][0] - 8.0), 1.5)
        self.assertEqual(sorted(sh["existing_roles"]), ["bass", "drums", "pad", "voice"])
        self.assertEqual((sh["existing_roles"]["voice"]["midi_lo"], sh["existing_roles"]["voice"]["midi_hi"]), (60, 69))
        self.assertEqual(len(sh["vocal"]["phrases"]), len(s.truth["vocal"]["phrases"]))
        for w, g in zip(s.truth["vocal"]["phrases"], sh["vocal"]["phrases"]):
            self.assertLess(abs(g["beat0"] - w["beat0"]), 0.1)
            self.assertLess(abs(g["beat1"] - w["beat1"]), 0.1)
        self.assertEqual(sh["source"]["kind"], "midi")

    def test_a_track_it_cannot_place_is_a_question_and_the_answer_sets_its_role(self):
        s, wav, _, _ = song32()
        d = tmp_dir()
        for n in ("drums", "bass", "vocal"):
            shutil.copy(wav / f"{n}.wav", d / f"{n}.wav")
        shutil.copy(wav / "pad.wav", d / "Track 3.wav")
        r = read_json([d, "--no-key-check"])
        sh = r["sheet"]
        self.assertEqual(sorted(sh["existing_roles"]), ["bass", "drums", "other", "voice"])
        rq = [(i, q) for i, q in enumerate(sh["questions"], 1) if q["kind"] == "role"]
        self.assertEqual(len(rq), 1)
        self.assertIn("Track 3", rq[0][1]["text"])
        p = d / "sheet.json"
        p.write_text(json.dumps(sh), encoding="utf-8")
        out = json.loads(run([p, "--answer", f"{rq[0][0]}=pad", "--json"])["text"])["sheet"]
        self.assertEqual(sorted(out["existing_roles"]), ["bass", "drums", "pad", "voice"])
        self.assertEqual(out["existing_roles"]["pad"]["tracks"], ["Track 3"])
        self.assertEqual([q for q in out["questions"] if q["kind"] == "role"], [])

    def test_the_key_check_against_the_notes_raises_no_false_alarm_on_a_clean_song(self):
        sh, _, _ = read_cached("als", [song32()[2]])
        self.assertEqual([q for q in sh["questions"] if q["kind"] == "key" and q.get("source") == "notes"], [])

    def test_a_song_not_in_four_is_followed_in_the_meter_given(self):
        s, wav, _, _ = song32()
        sh = read_json([wav / "mix.wav", "--meter", "3/4", "--no-key-check"])["sheet"]
        self.assertEqual(sh["meter"], [3, 4])
        self.assertEqual({b["beats"] for b in sh["bars"]}, {3.0})
        self.assertIn("whole number", run([wav / "mix.wav", "--meter", "7/8"])["err"])

    def test_one_section_when_asked(self):
        _, _, als, _ = song32()
        sh = read_json([als, "--sections", "one", "--no-key-check"])["sheet"]
        self.assertEqual(len(sh["sections"]), 1)
        self.assertEqual([q for q in sh["questions"] if q["kind"] == "sections"], [])

    def test_a_quick_preset_reads_a_chord_a_bar(self):
        _, _, als, _ = song32()
        sh = read_json([als, "--preset", "quick"])["sheet"]
        self.assertTrue(all(len(b["chords"]) == 1 for b in sh["bars"]))

    def test_a_sheet_that_has_its_sections_keeps_them_and_replace_reads_them_again(self):
        s, wav, _, _ = song32()
        base, _, _ = read_cached("audio", [wav / "mix.wav", "--stems", wav / "stems"])
        edited = json.loads(json.dumps(base))
        edited["name"] = "Mine"
        d = tmp_dir()
        pth = d / "mine.json"
        pth.write_text(json.dumps(edited), encoding="utf-8")
        kept = read_json([wav / "mix.wav", "--stems", wav / "stems", "--sheet", pth, "--no-key-check"])["sheet"]
        self.assertEqual(kept["name"], "Mine")
        self.assertEqual([x["name"] for x in kept["sections"]], [x["name"] for x in base["sections"]])
        self.assertEqual([b["chords"] for b in kept["bars"]], [b["chords"] for b in base["bars"]])
        again = read_json([wav / "mix.wav", "--stems", wav / "stems", "--sheet", pth, "--replace", "--no-key-check"])["sheet"]
        self.assertEqual(len(again["bars"]), len(base["bars"]))

    def test_a_silent_or_too_short_recording_is_one_plain_sentence(self):
        d = tmp_dir()
        audio.save(d / "silent.wav", np.zeros((44100 * 3, 2), np.float32), 44100, 24, overwrite=True)
        r = run([d / "silent.wav"])
        self.assertIsNotNone(r["err"])
        self.assertNotIn("Traceback", r["err"])


class SmoothingTheBarLines(unittest.TestCase):
    """The beat tracker gets the first and the last bar line wrong now and then; the smoothing must not carry that into the bars around it."""

    @staticmethod
    def lines_sheet(T):
        from hypnomix.create import chords as CH, timemap as TM
        tm = TM.TimeMap.from_bar_times(list(T))
        return CH.sheet_from_timemap("t", tm, len(T) - 1, {"kind": "audio"})

    SCATTER = {3: 0.025, 7: 0.027, 12: 0.025, 16: -0.004, 20: 0.027, 22: 0.025}      # a tracker's frame scatter: a few lines a frame late

    @classmethod
    def scatter(cls, n, gap):
        """Bar lines on a steady tempo, a few of them pushed by the 23 ms frame of a tracker's analysis (up to 27 ms)."""
        true = np.arange(n) * gap
        T = true.copy()
        for i, v in cls.SCATTER.items():
            T[i] += v
        return true, T

    def test_a_bad_last_line_does_not_drag_the_bars_before_it(self):
        true, T = self.scatter(25, 2.823)
        T[-1] -= 0.351                                         # the tracker puts the final bar line 351 ms early
        sh, notes, moves = self.lines_sheet(T), [], []
        self.assertTrue(L.smooth_bar_times(sh, notes, moves))
        got = np.array(sh["time"]["bar_times"])
        err = (got - true) * 1000.0
        measured(f"smoothing with the last line 351 ms off: worst bar line {np.abs(err).max():.1f} ms from the truth, the last six {np.round(err[-6:], 1).tolist()}")
        self.assertLess(np.abs(err).max(), BAR_TOL_AUDIO_MS)       # six lines with a frame of scatter in the last window: the scatter stays
        self.assertLess(np.abs(err[-6:]).max(), BAR_TOL_AUDIO_MS)
        self.assertEqual([m["line"] for m in moves], [24])
        self.assertAlmostEqual(moves[0]["ms"], 351.0, delta=30.0)
        self.assertTrue(any("the last" in n and "far from the steady tempo" in n for n in notes))

    def test_a_bad_first_line_too(self):
        true, T = self.scatter(25, 3.0)
        T[0] += 0.75                                           # a whole beat late
        sh, moves = self.lines_sheet(T), []
        L.smooth_bar_times(sh, [], moves)
        err = (np.array(sh["time"]["bar_times"]) - true) * 1000.0
        self.assertLess(np.abs(err).max(), 12.0)
        self.assertEqual([m["line"] for m in moves], [0])

    def test_scatter_alone_and_a_real_tempo_drift_are_left_alone_and_raise_no_question(self):
        true, T = self.scatter(25, 2.5)
        moves = []
        L.smooth_bar_times(self.lines_sheet(T), [], moves)
        self.assertEqual(moves, [])
        gaps = np.linspace(2.6, 2.3, 24)                       # an accelerando of 12 percent over the song
        true = np.concatenate([[0.0], np.cumsum(gaps)])
        T = true.copy()
        for i, v in self.SCATTER.items():
            T[i] += v
        sh, moves = self.lines_sheet(T), []
        L.smooth_bar_times(sh, [], moves)
        err = (np.array(sh["time"]["bar_times"]) - true) * 1000.0
        self.assertEqual(moves, [])
        self.assertLess(np.abs(err).max(), 15.0)

    def test_the_question_names_the_line_and_says_what_was_done(self):
        q = L.moves_question([{"line": 24, "ms": 351.0}], 24)
        self.assertEqual(q["kind"], "bars")
        self.assertIn("last bar line", q["text"])
        self.assertIn("351 ms earlier", q["text"])
        self.assertEqual(q["bars"], [24])
        self.assertIsNone(L.moves_question([], 24))

    def test_bar_lines_from_a_recording_at_several_tempos_every_bar_and_the_last_six(self):
        for bpm, bars in ((85.0, 24), (80.0, 24), (95.0, 16), (128.0, 16)):
            s = F.song(bars=bars, bpm=bpm)
            d = tmp_dir()
            s.write_wavs(d)
            r = read_json([d / "mix.wav", "--no-key-check"])
            sh = r["sheet"]
            t0 = np.array([b["t0"] for b in sh["bars"]])
            n = min(len(t0), bars)
            err = (t0[:n] - np.array(s.truth["bar_t0"][:n])) * 1000.0
            measured(f"audio at {bpm:g} BPM ({bars} bars): worst bar line {np.abs(err).max():.1f} ms, the last six {np.round(err[-6:], 0).tolist()}")
            self.assertEqual(len(t0), bars, msg=bpm)
            self.assertLess(np.abs(err).max(), BAR_TOL_AUDIO_MS, msg=bpm)
            self.assertLess(np.abs(err[-6:]).max(), BAR_TOL_AUDIO_MS, msg=bpm)
            moved = [q for q in r["questions"] if "steady tempo of the bars around" in q["text"]]
            if bpm in (85.0, 80.0, 95.0):                      # a last line 120 to 750 ms off is something to ask about
                self.assertEqual(len(moved), 1, msg=bpm)
                self.assertEqual(moved[0]["kind"], "bars")
            else:
                self.assertEqual(moved, [], msg=bpm)


class WhenTheKeyChanges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = F.song(bars=32, bpm=120.0, key_change=(17, "D minor", "Dm Bb F C"))
        cls.sh = read_json([s.write_als(tmp_dir())])["sheet"]

    def test_a_section_that_crosses_the_key_change_says_both_keys(self):
        for sec in self.sh["sections"]:
            names = [b["key"]["name"] for b in self.sh["bars"][sec["bar0"] - 1:sec["bar1"]]]
            self.assertEqual(sec["keys"], list(dict.fromkeys(names)))
            if len(set(names)) == 1:
                self.assertEqual(sec["key"], names[0])
            else:
                self.assertEqual(sec["key"], " then ".join(dict.fromkeys(names)))
        crossing = [s for s in self.sh["sections"] if len(s["keys"]) > 1]
        self.assertEqual(len(crossing), 1)
        self.assertEqual(crossing[0]["keys"], ["A minor", "D minor"])
        self.assertIn("A minor then D minor", L.chart_text(self.sh) + json.dumps(crossing[0]))

    def test_the_loud_last_part_is_not_called_the_outro(self):
        last = self.sh["sections"][-1]
        self.assertGreaterEqual(last["energy"], 0.7)
        self.assertNotEqual(last["name"], "outro")
        self.assertEqual(last["name"], "chorus")

    def test_a_quiet_ending_is_still_an_outro_and_a_loud_last_part_is_not(self):
        self.assertEqual(L.name_sections(list("ABCA"), [.2, .3, .8, .2]), ["intro", "verse", "chorus", "outro"])
        self.assertEqual(L.name_sections(list("ABCD"), [.2, .4, .5, .9])[-1], "chorus")
        names = L.name_sections(list("ABCBCD"), [.2, .3, .8, .3, .8, .75])
        self.assertNotEqual(names[-1], "outro")
        self.assertEqual(L.name_sections(list("ABCBCD"), [.2, .3, .8, .3, .8, .3])[-1], "outro")


class MeaninglessActions(unittest.TestCase):
    """Approving or clicking a sheet with nothing to check must say so, and a typed sheet with an open question is not approved."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tmp_dir()
        sh = read_json(["--new", "Bare", "--bpm", "100", "--key", "A minor", "--chords", "Am F C G", "--form", "verse 8"])["sheet"]
        for b in sh["bars"]:
            b["chords"] = []
        sh["approved"] = False
        sh.pop("approval", None)
        cls.bare = cls.dir / "bare.json"
        cls.bare.write_text(json.dumps(sh), encoding="utf-8")

    def test_approving_a_sheet_with_no_chords_says_there_were_none_to_check(self):
        r = run([self.bare, "--approve"])
        self.assertIsNone(r["err"])
        self.assertIn("no chords to check", r["text"])
        self.assertNotIn("you have checked every chord", r["text"])

    def test_a_click_on_a_sheet_with_no_chords_says_no_roots_were_drawn(self):
        out = self.dir / "o"
        r = run([self.bare, "--click", "--out", out])
        self.assertIsNone(r["err"])
        self.assertIn("no chords, so no chord roots were drawn", r["text"])
        self.assertNotIn("bass sketch of 0", r["text"])
        self.assertTrue((out / "leadsheet-1" / "click.wav").is_file() or any(out.rglob("click.wav")))

    def test_a_new_sheet_with_more_chords_than_form_has_an_open_question_and_is_not_approved(self):
        r = run(["--new", "Long", "--bpm", "100", "--chords", "Am F C G Em Dm", "--form", "verse 4", "--json"])
        sh = json.loads(r["text"])["sheet"]
        self.assertEqual(len(sh["questions"]), 1)
        self.assertFalse(sh["approved"])
        self.assertEqual(L.approval_state(sh), "draft")
        text = run(["--new", "Long", "--bpm", "100", "--chords", "Am F C G Em Dm", "--form", "verse 4"])["text"]
        self.assertIn("NOT approved", text)
        self.assertNotIn("so the sheet is approved", text)
        p = self.dir / "long.json"
        p.write_text(json.dumps(sh), encoding="utf-8")
        fixed = json.loads(run([p, "--answer", "1=ok", "--approve", "--json"])["text"])["sheet"]
        self.assertTrue(fixed["approved"])
        self.assertEqual(fixed["questions"], [])

    def test_a_clean_new_sheet_is_still_approved(self):
        sh = read_json(["--new", "Clean", "--bpm", "100", "--chords", "Am F C G", "--form", "verse 4"])["sheet"]
        self.assertTrue(sh["approved"])
        self.assertEqual(sh["questions"], [])


class Speed(unittest.TestCase):
    def test_reading_thirty_seconds_and_thirty_two_bars(self):
        s = F.song(seconds=30.0, bpm=128.0)
        d = tmp_dir()
        als = s.write_als(d)
        t = time.time()
        sh = read_json([als])["sheet"]
        secs = time.time() - t
        measured(f"reading {s.seconds:.0f} s of audio ({s.bars} bars) from a Live set took {secs:.1f} s")
        self.assertEqual(len(sh["bars"]), s.bars)
        self.assertLess(secs, 60.0)
        t = time.time()
        run(["--new", "Fast", "--bpm", "100", "--chords", "Am F C G", "--form", "intro 4, verse 8, chorus 8, verse 4, chorus 8"])
        self.assertLess(time.time() - t, 3.0)


if __name__ == "__main__":
    unittest.main()
