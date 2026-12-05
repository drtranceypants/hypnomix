"""The lead sheet, chords, feel and humanise tools, run on the awkward songs the end-to-end testers found: no drums, a pad-only intro,
a tempo ramp, a key change, 3/4 and 7/8, a stems folder that holds the mix, a Live set or a REAPER project that names its audio,
a sheet read from a MIDI file, and a song whose drums swing.

Everything is built in temporary folders from the shared fixture song (tests/create_fixtures.py) or from a few notes rendered by the
synth, so the truth (bar lines, chords, keys, swing) is known and the reading is compared with it by measurement. Nothing here judges
how anything sounds.
"""
import io
import json
import math
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix.create import CreateError, audio, chords as CH, feel as FE, humanise as H, land as LAND, leadsheet as L, sheet as S, synth   # noqa: E402
from hypnomix.create.notes import Note, Part                   # noqa: E402

BAR_TOL_MS = 25.0           # bar lines followed from a recording: good to about one analysis frame
_TMP = []
_CACHE = {}


def measured(line):
    sys.stderr.write("fix-sheet measured: " + line + "\n")


def tmp_dir():
    d = Path(tempfile.mkdtemp(prefix="hypnomix-fixsheet-test-"))
    _TMP.append(d)
    return d


def tearDownModule():
    for d in _TMP:
        shutil.rmtree(d, ignore_errors=True)


def run_json(argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        L.main([str(a) for a in argv] + ["--json"])
    return json.loads(buf.getvalue())


def run_text(argv, tool=L):
    buf = io.StringIO()
    err = None
    with redirect_stdout(buf):
        try:
            tool.main([str(a) for a in argv])
        except CreateError as e:
            err = str(e)
    return buf.getvalue(), err


def song_folder(name, nodrums=False, quiet_intro=False, **kw):
    """The fixture song as files: mix.wav and stems/ (the drums left out of both when `nodrums`; the drums silent for the first four
    bars when `quiet_intro`). Returns (song, folder)."""
    s = F.song(**kw)
    d = tmp_dir() / name
    (d / "stems").mkdir(parents=True)
    stems = dict(s.stems)
    if nodrums:
        stems.pop("drums")
    if quiet_intro:
        n = int(s.truth["bar_t0"][4] * s.sr)
        dr = stems["drums"].copy()
        dr[:n] = 0
        stems["drums"] = dr
    mix = sum(stems.values())
    tp = audio.true_peak_db(mix, s.sr)
    if tp > -1.2:
        mix = mix * np.float32(10 ** ((-1.2 - tp) / 20.0))
    audio.save(d / "mix.wav", mix, s.sr, 24, overwrite=True)
    for k, v in stems.items():
        audio.save(d / "stems" / f"{k}.wav", v, s.sr, 24, overwrite=True)
    return s, d


def read(name, build, extra=()):
    key = (name, tuple(extra))
    if key not in _CACHE:
        if ("song", name) not in _CACHE:
            _CACHE[("song", name)] = build()
        s, d = _CACHE[("song", name)]
        _CACHE[key] = (s, d, run_json([d / "mix.wav", "--stems", d / "stems", *extra])["sheet"])
    return _CACHE[key]


def cached_song(name, build):
    if ("song", name) not in _CACHE:
        _CACHE[("song", name)] = build()
    return _CACHE[("song", name)]


def bar_errors_ms(sheet, truth_times):
    got = np.array([b["t0"] for b in sheet["bars"]] + [sheet["bars"][-1]["t1"]])
    n = min(len(got), len(truth_times))
    return (got[:n] - np.asarray(truth_times)[:n]) * 1000.0


def first_chords(sheet):
    return [b["chords"][0]["label"].rstrip("?") for b in sheet["bars"]]


def chord_roots(sheet):
    """The root letter of each bar's first chord (a pad alone is sometimes read as a major seventh: the root is what the bar line decides)."""
    return [b["chords"][0]["label"][0] for b in sheet["bars"]]


def bar_question(sheet):
    return [q for q in sheet["questions"] if (q["text"] if isinstance(q, dict) else q).startswith("bar lines")]


def nodrums_song():
    return song_folder("nodrums", nodrums=True, bars=12, bpm=100.0)


class NoDrums(unittest.TestCase):
    def test_a_given_tempo_gives_the_right_bars_chords_and_key(self):
        s, d, sh = read("nodrums", nodrums_song, ["--bpm", "100"])
        err = bar_errors_ms(sh, s.truth["bar_t0"])
        self.assertEqual(len(sh["bars"]), 12)                                  # it was 14 bars of 38 s that started seconds late
        self.assertLess(float(np.abs(err).max()), BAR_TOL_MS)
        self.assertEqual(chord_roots(sh), [c[0] for c in s.truth["chords"]])      # F or F major 7 is a coin toss for a pad alone; the root is what the bars decide
        self.assertEqual(sh["bars"][0]["key"]["name"], "A minor")
        self.assertAlmostEqual(sh["time"]["bpm"], 100.0, delta=0.3)
        self.assertEqual(bar_question(sh), [])                                 # a clear bar rhythm at the tempo given: sure
        measured(f"no drums, --bpm 100: 12 of 12 bars, worst bar line {float(np.abs(err).max()):.1f} ms, chords and key right")

    def test_the_bar_lines_are_said_to_come_from_the_chords_not_from_a_beat(self):
        _, _, sh = read("nodrums", nodrums_song, ["--bpm", "100"])
        self.assertIn("where the chords change", sh["leadsheet"]["how"][0])
        self.assertNotIn("followed from the beat", sh["leadsheet"]["how"][0])

    def test_no_tempo_given_finds_it_but_does_not_claim_the_bar_lines_are_checked(self):
        s, d, sh = read("nodrums", nodrums_song)
        err = bar_errors_ms(sh, s.truth["bar_t0"])
        self.assertLess(float(np.abs(err).max()), BAR_TOL_MS)
        self.assertAlmostEqual(sh["time"]["bpm"], 100.0, delta=1.0)
        self.assertEqual(first_chords(sh), s.truth["chords"])
        self.assertEqual(len(bar_question(sh)), 1)                             # it says it is unsure, as a question
        self.assertIn("not sure", sh["leadsheet"]["how"][0])
        self.assertNotIn("checked against the chords", sh["leadsheet"]["how"][0])
        self.assertIn("half or double", bar_question(sh)[0]["text"])
        measured(f"no drums and no tempo: found {sh['time']['bpm']:.2f} BPM, worst bar line {float(np.abs(err).max()):.1f} ms, flagged")

    def test_the_notes_say_nothing_about_a_kit_that_is_not_there(self):
        _, _, sh = read("nodrums", nodrums_song, ["--bpm", "100"])
        notes = " ".join(sh["leadsheet"]["notes"]).lower()
        for word in ("kick", "hat hits", "other hits", "the whole kit"):
            self.assertNotIn(word, notes.replace("no kick, snare or hat was looked for", ""))
        self.assertIn("hold no drums", notes)
        self.assertFalse(any(sh.get("hits", {}).values()))


def nodrums_fast():
    return song_folder("nodrums128", nodrums=True, bars=16, bpm=128.0)


class GivenTempoIsKept(unittest.TestCase):
    def test_a_tempo_given_is_not_replaced_by_one_fitted_to_a_few_weak_hits(self):
        s, d, sh = read("nodrums128", nodrums_fast, ["--bpm", "128"])
        err = bar_errors_ms(sh, s.truth["bar_t0"])
        self.assertAlmostEqual(sh["time"]["bpm"], 128.0, delta=0.005)         # it was 128.646, and 104 ms off by the last bar
        self.assertLess(float(np.abs(err).max()), BAR_TOL_MS)
        self.assertEqual(bar_question(sh), [])
        measured(f"no drums, --bpm 128: {sh['time']['bpm']:.3f} BPM, worst bar line {float(np.abs(err).max()):.1f} ms")

    def test_a_tempo_that_does_not_fit_the_hits_is_kept_but_flagged_and_never_called_checked(self):
        for given in ("128.64", "127.5"):
            s, d, sh = read("nodrums128", nodrums_fast, ["--bpm", given])
            self.assertAlmostEqual(sh["time"]["bpm"], float(given), delta=0.005)
            self.assertEqual(len(bar_question(sh)), 1, given)
            self.assertIn("tempo you gave", bar_question(sh)[0]["text"])
            self.assertNotIn("and checked against the chords", sh["leadsheet"]["how"][0])

    def test_a_fast_drumless_song_with_no_tempo_is_not_read_at_half_or_a_quarter_of_it(self):
        for bpm in (140.0, 150.0):
            s, d, sh = read(f"nodrums{int(bpm)}", lambda b=bpm: song_folder(f"nodrums{int(b)}", nodrums=True, bars=16, bpm=b))
            err = bar_errors_ms(sh, s.truth["bar_t0"])
            self.assertEqual(len(sh["bars"]), 16, bpm)                          # it was 4 bars at 35 BPM
            self.assertAlmostEqual(sh["time"]["bpm"], bpm, delta=1.0)
            self.assertLess(float(np.abs(err).max()), 40.0, bpm)
            self.assertEqual(len(bar_question(sh)), 1)
            self.assertIn("a guess", bar_question(sh)[0]["text"])
            self.assertIn("--bpm", bar_question(sh)[0]["text"])

    def test_two_chords_to_a_bar_or_a_chord_every_two_bars_keeps_the_bar(self):
        s, d, sh = read("slowchords", lambda: song_folder("slowchords", nodrums=True, bars=16, bpm=100.0, chords="Am Am F F C C G G"))
        self.assertEqual(len(sh["bars"]), 16)
        self.assertAlmostEqual(sh["time"]["bpm"], 100.0, delta=1.0)             # it was 5 bars at 33 BPM
        self.assertLess(float(np.abs(bar_errors_ms(sh, s.truth["bar_t0"])).max()), 40.0)


class PadOnlyIntro(unittest.TestCase):
    def test_a_quiet_intro_does_not_move_bar_one(self):
        s, d, sh = read("quiet", lambda: song_folder("quiet", quiet_intro=True, bars=12, bpm=100.0), ["--bpm", "100"])
        err = bar_errors_ms(sh, s.truth["bar_t0"])
        self.assertEqual(len(sh["bars"]), 12)
        self.assertLess(abs(float(err[0])), BAR_TOL_MS)
        self.assertLess(float(np.abs(err).max()), BAR_TOL_MS)
        self.assertEqual(first_chords(sh), s.truth["chords"])

    def test_bar_lines_are_carried_back_to_where_the_music_starts(self):
        starts, added = CH._carry_back([4.8, 7.2, 9.6, 12.0, 14.4], 0.0, 4)
        self.assertEqual(added, 2)
        self.assertAlmostEqual(starts[0], 0.0, places=6)
        self.assertEqual(len(starts), 7)
        starts, added = CH._carry_back([0.05, 2.45, 4.85, 7.25], 0.0, 4)       # the first line is already at the start: nothing added
        self.assertEqual(added, 0)
        starts, added = CH._carry_back([4.8, 7.2, 9.6, 12.0], 4.7, 4)          # the music itself starts there: nothing before it
        self.assertEqual(added, 0)


class TempoRampAndKeyChange(unittest.TestCase):
    def test_a_ramp_with_no_drums_is_never_called_checked(self):
        s, d, sh = read("ramp", lambda: song_folder("ramp", nodrums=True, bars=12, bpm=100.0, tempo_ramp=(90, 110)), ["--bpm", "100"])
        self.assertEqual(len(bar_question(sh)), 1)
        self.assertNotIn("and checked against the chords", sh["leadsheet"]["how"][0])

    def test_a_ramp_with_drums_is_still_followed(self):
        s, d, sh = read("rampdr", lambda: song_folder("rampdr", bars=12, bpm=100.0, tempo_ramp=(90, 110)))
        err = bar_errors_ms(sh, s.truth["bar_t0"])
        self.assertLess(float(np.abs(err).max()), 40.0)
        self.assertEqual(first_chords(sh), s.truth["chords"])

    def test_a_key_change_with_no_drums(self):
        s, d, sh = read("keynd", lambda: song_folder("keynd", nodrums=True, bars=16, bpm=100.0, key_change=(9, "D minor", "Dm Bb F C")), ["--bpm", "100"])
        self.assertEqual(len(sh["bars"]), 16)
        self.assertLess(float(np.abs(bar_errors_ms(sh, s.truth["bar_t0"])).max()), BAR_TOL_MS)
        right = sum(1 for a, b in zip(first_chords(sh), s.truth["chords"]) if a == b)
        self.assertGreaterEqual(right, 15)                                    # 15 of 16 on this fixture (one first chord read as a major seventh)
        self.assertEqual(len({b["key"]["name"] for b in sh["bars"]}), 2)      # and the key moves at the change


def waltz(meter="3/4", bars=12, bpm=90.0, drums=True, quiet_intro=2):
    """A song in 3/4 (or another meter) built from notes: a pad chord every bar, a bass, and a kit from the third bar."""
    num, den = [int(x) for x in meter.split("/")]
    bpb = num * 4.0 / den
    prog = ["Am", "F", "C", "G"] * (bars // 4)
    sh = S.new_sheet("Waltz", bpm, meter, "A minor", " | ".join(prog), None)
    tm = S.timemap(sh)
    pad, bass, kit = [], [], []
    for b in range(bars):
        b0 = b * bpb
        c = sh["bars"][b]["chords"][0]
        root = c["root_pc"]
        for p in c["pcs"][:3]:
            pad.append(Note(b0, bpb - 0.05, 48 + (root - 48) % 12 + (p - root) % 12, 70))
        if b >= quiet_intro:
            bass += [Note(b0, 1.0, 36 + (root - 36) % 12, 95), Note(b0 + bpb / 2.0, 0.5, 36 + (root - 36) % 12, 80)]
            kit.append(Note(b0, 0.2, 36, 110))
            kit += [Note(b0 + k, 0.2, 38 if k == 1 else 42, 100) for k in range(1, int(bpb))]
            kit += [Note(b0 + k + 0.5, 0.1, 42, 60) for k in range(int(bpb))]
    parts = [Part("Pad", "pad", pad, {}), Part("Bass", "bass", bass, {})] + ([Part("Drums", "drums", kit, {"drum": True})] if drums else [])
    sec = float(tm.sec(bars * bpb)) + 0.5
    mix = sum(synth.render_part(p, tm, 44100, 0.6, sec, guard=False) for p in parts)
    tp = audio.true_peak_db(mix, 44100)
    if tp > -1.2:
        mix = mix * np.float32(10 ** ((-1.2 - tp) / 20.0))
    d = tmp_dir()
    audio.save(d / "mix.wav", mix, 44100, 24, overwrite=True)
    truth = [float(tm.sec(S.timemap(sh).bar_beat(i))) for i in range(1, bars + 2)]
    return sh, d, truth, prog


class OddMeters(unittest.TestCase):
    def test_three_four_with_drums_and_a_quiet_intro(self):
        sh, d, truth, prog = waltz("3/4", drums=True)
        out = run_json([d / "mix.wav", "--meter", "3/4"])["sheet"]
        self.assertEqual(len(out["bars"]), 12)
        self.assertEqual(out["meter"], [3, 4])
        self.assertLess(float(np.abs(bar_errors_ms(out, truth)).max()), BAR_TOL_MS)
        self.assertEqual(chord_roots(out), [c[0] for c in prog])

    def test_three_four_with_no_drums_and_no_tempo(self):
        sh, d, truth, prog = waltz("3/4", drums=False)
        out = run_json([d / "mix.wav", "--meter", "3/4"])["sheet"]
        self.assertEqual(len(out["bars"]), 12)
        self.assertLess(float(np.abs(bar_errors_ms(out, truth)).max()), BAR_TOL_MS)
        self.assertEqual(chord_roots(out), [c[0] for c in prog])
        self.assertAlmostEqual(out["time"]["bpm"], 90.0, delta=1.0)
        self.assertEqual(len(bar_question(out)), 1)
        measured(f"3/4, no drums, no tempo: found {out['time']['bpm']:.2f} BPM, worst bar line {float(np.abs(bar_errors_ms(out, truth)).max()):.1f} ms")

    def test_seven_eight_cannot_be_read_from_audio_and_says_why(self):
        sh, d, truth, prog = waltz("3/4", drums=False)
        out, err = run_text([d / "mix.wav", "--meter", "7/8"])
        self.assertIn("whole number of quarter notes", err or "")

    def test_a_song_typed_in_seven_eight_keeps_its_bars_and_a_click_of_exactly_its_length(self):
        out_dir = tmp_dir()
        text, err = run_text(["--new", "Seven", "--bpm", "120", "--meter", "7/8", "--chords", "| Am | F | C | G |", "--click", "--out", out_dir])
        self.assertIsNone(err)
        folder = sorted(out_dir.glob("leadsheet-*"))[0]
        sh = S.load(folder / "sheet.json")
        self.assertEqual(sh["meter"], [7, 8])
        self.assertTrue(all(abs(b["beats"] - 3.5) < 1e-9 for b in sh["bars"]))
        y, sr = audio.load(folder / "click.wav")
        end = float(sh["bars"][-1]["t1"])
        self.assertLessEqual(abs(len(y) - int(round(end * sr))), 1)             # exactly the bars: it was half a second longer
        self.assertLess(float(np.abs(y[-int(0.002 * sr):]).max()), 0.02)        # and it ends on a short fade, not on a sound
        self.assertLessEqual(audio.true_peak_db(y, sr), -1.0 + 0.05)
        self.assertIn("quarter notes", L.__doc__)                                # the help says what the tempo counts in odd meters


class StemsFolderHoldingTheMix(unittest.TestCase):
    def test_the_mix_in_the_stems_folder_is_the_mix_not_an_instrument(self):
        s, d = cached_song("withmix", lambda: song_folder("withmix", bars=12, bpm=100.0))
        shutil.copy(d / "mix.wav", d / "stems" / "mix.wav")
        out = run_json([d / "mix.wav", "--stems", d / "stems", "--bpm", "100"])["sheet"]
        names = {t for r in out["existing_roles"].values() for t in r["tracks"]}
        self.assertNotIn("mix", names)
        self.assertNotIn("other", out["existing_roles"])
        self.assertFalse([q for q in out["questions"] if "what is" in (q["text"] if isinstance(q, dict) else q)])
        self.assertEqual(Path(out["source"]["mix"]).name, "mix.wav")
        self.assertNotIn("mix", out["source"]["stems"])

    def test_a_mix_with_no_name_that_is_the_sum_of_the_others_is_found_by_that(self):
        s, d = cached_song("withmix", lambda: song_folder("withmix", bars=12, bpm=100.0))
        folder = tmp_dir() / "stems"
        folder.mkdir()
        for n in ("drums", "bass", "pad", "vocal"):
            shutil.copy(d / "stems" / f"{n}.wav", folder / f"{n}.wav")
        shutil.copy(d / "mix.wav", folder / "take 7 rough.wav")
        stems = sorted(folder.glob("*.wav"))
        keep, found = L._stems_without_mix(stems, None, lambda m: None)
        self.assertEqual(found.name, "take 7 rough.wav")
        self.assertEqual(len(keep), 4)
        keep, found = L._stems_without_mix([p for p in stems if p.name != "take 7 rough.wav"], None, lambda m: None)
        self.assertIsNone(found)                                                # four stems alone: none of them is the sum of the rest
        self.assertEqual(len(keep), 4)

    def test_a_drum_or_vocal_file_that_is_also_in_the_folder_is_one_track(self):
        s, d = cached_song("withmix", lambda: song_folder("withmix", bars=12, bpm=100.0))
        out = run_json([d / "mix.wav", "--stems", d / "stems", "--drums", d / "stems" / "drums.wav", "--vocal", d / "stems" / "vocal.wav", "--bpm", "100"])["sheet"]
        self.assertEqual(sorted(out["existing_roles"]), ["bass", "drums", "pad", "voice"])
        self.assertEqual(out["existing_roles"]["drums"]["tracks"], ["drums"])

    def test_a_file_left_out_as_a_copy_of_the_mix_is_said_in_the_sheet_not_only_on_the_screen(self):
        s, d = cached_song("withmix", lambda: song_folder("withmix", bars=12, bpm=100.0))
        folder = tmp_dir() / "copy-of-mix"
        shutil.copytree(d, folder)
        shutil.copy(folder / "mix.wav", folder / "stems" / "Wobble final.wav")
        out = run_json([folder / "mix.wav", "--stems", folder / "stems", "--bpm", "100"])["sheet"]
        self.assertTrue([n for n in out["leadsheet"]["notes"] if "Wobble final.wav" in n and "another copy of the mix" in n])
        self.assertEqual(sorted(out["existing_roles"]), ["bass", "drums", "pad", "voice"])

    def test_a_file_named_on_the_command_line_that_the_folder_holds_under_a_name_that_says_nothing_is_one_track(self):
        s, d = cached_song("withmix", lambda: song_folder("withmix", bars=12, bpm=100.0))
        folder = tmp_dir() / "plain-names"
        shutil.copytree(d, folder)
        for old, new in (("drums", "trk1"), ("vocal", "trk2")):
            (folder / "stems" / f"{old}.wav").rename(folder / "stems" / f"{new}.wav")
        plain = run_json([folder / "mix.wav", "--stems", folder / "stems", "--bpm", "100"])["sheet"]
        named = run_json([folder / "mix.wav", "--stems", folder / "stems", "--bpm", "100",
                          "--drums", folder / "stems" / "trk1.wav", "--vocal", folder / "stems" / "trk2.wav"])["sheet"]
        self.assertEqual(len(named["source"]["stems"]), len(plain["source"]["stems"]))          # four files, however they were named
        roles = named["existing_roles"]
        self.assertEqual(roles["drums"]["tracks"], ["trk1"])
        self.assertEqual(roles["voice"]["tracks"], ["trk2"])
        self.assertNotIn("other", roles)
        self.assertEqual(sum(len(v["tracks"]) for v in roles.values()), 4)


class SheetFromASetOrAProject(unittest.TestCase):
    def setUp(self):
        s, d = cached_song("proj", lambda: song_folder("proj", bars=12, bpm=100.0))
        if "proj-files" not in _CACHE:
            _CACHE["proj-files"] = (s.write_als(tmp_dir() / "als"), s.write_rpp(tmp_dir() / "rpp"))
        self.als, self.rpp = _CACHE["proj-files"]

    def test_stems_and_the_mix_beside_the_project_are_recorded(self):
        for proj in (self.als, self.rpp):
            out = run_json([proj])["sheet"]
            src = out["source"]
            self.assertEqual(Path(src["mix"]).name, "mix.wav", proj.name)
            self.assertEqual({Path(v).name for v in src["stems"].values()}, {"drums.wav", "bass.wav", "pad.wav", "vocal.wav"}, proj.name)
            self.assertTrue(all(Path(v).is_file() for v in src["stems"].values()))

    def test_with_no_mix_beside_it_the_sheet_says_so_in_a_plain_note(self):
        folder = tmp_dir() / "alone"
        shutil.copytree(self.als.parent, folder)
        (folder / "mix.wav").unlink()
        out = run_json([folder / self.als.name])["sheet"]
        self.assertEqual(out["source"]["mix"], "")
        self.assertTrue([n for n in out["leadsheet"]["notes"] if "no mix of the song was found beside the project" in n])
        self.assertEqual(len(out["source"]["stems"]), 4)

    def test_a_reaper_tempo_ramp_is_followed_exactly(self):
        s = F.song(bars=12, bpm=100.0, tempo_ramp=(90, 110))
        rpp = s.write_rpp(tmp_dir() / "ramp")
        out = run_json([rpp])["sheet"]
        self.assertEqual(len(out["bars"]), 12)
        self.assertLess(float(np.abs(bar_errors_ms(out, s.truth["bar_t0"])).max()), 1.0)
        self.assertIn("tempo map", out["leadsheet"]["how"][0])

    def test_a_stem_in_a_project_with_no_role_is_named_by_its_track(self):
        proj_inp = L.Inputs()
        proj_inp.tracks = [{"name": "Harmony", "role": "other", "sure": False, "path": str(self.als.parent / "pad.wav")},
                           {"name": "Bass", "role": "bass", "sure": True, "path": str(self.als.parent / "bass.wav")}]
        proj_inp.kind = "als"
        block = L._source_block(proj_inp, {"source": {}})
        self.assertEqual(sorted(block["stems"]), ["Harmony", "bass"])

    def test_a_drum_bounce_and_its_pieces_are_not_both_named(self):
        inp = L.Inputs()
        inp.kind = "audio"
        d = self.als.parent
        inp.files = {"drums": d / "drums.wav", "kick": d / "kick.wav", "snare": d / "snare.wav", "hat": d / "hat.wav", "bass": d / "bass.wav"}
        self.assertEqual(sorted(L._source_block(inp, {"source": {}})["stems"]), ["bass", "drums"])         # hear adds the stems up: no double kit
        inp.files.pop("drums")
        self.assertEqual(sorted(L._source_block(inp, {"source": {}})["stems"]), ["bass", "hat", "kick", "snare"])

    def test_feel_measures_only_the_stems_a_sheet_names_for_a_role(self):
        d = self.als.parent
        sheet = {"source": {"stems": {"Harmony": str(d / "pad.wav"), "bass": str(d / "bass.wav")}, "mix": str(d / "mix.wav")}}
        stems, drums, mix = FE._sheet_source(sheet, None)
        self.assertEqual(sorted(stems), ["bass"])
        self.assertIsNone(drums)
        self.assertEqual(mix.name, "mix.wav")

    def test_the_demo_folders_give_a_sheet_that_names_every_stem(self):
        from hypnomix.studio import demo as DEMO
        out_dir = tmp_dir()
        buf = io.StringIO()
        with redirect_stdout(buf):
            DEMO.main(["--out", str(out_dir / "f"), "--kind", "folder"])
            DEMO.main(["--out", str(out_dir / "r"), "--kind", "reaper"])
        folder = next((out_dir / "f").iterdir())
        sh = run_json([folder, "--no-key-check"])["sheet"]
        self.assertEqual(len(sh["source"]["stems"]), 5)                         # every file, the harmony included
        proj = next((out_dir / "r").rglob("*.rpp"))
        sh2 = run_json([proj, "--no-key-check"])["sheet"]
        self.assertTrue(sh2["source"]["stems"])
        self.assertTrue([n for n in sh2["leadsheet"]["notes"] if "play more than one clip" in n])
        for s in (sh, sh2):
            self.assertGreaterEqual(min(b["t0"] for b in s["bars"]), 0.0)       # bar 1 never starts before the file does
        # and `hear` can play a part over the folder's song: it sums the five stems the sheet names
        from hypnomix.create import hear as HEAR, smf
        sheet_path = out_dir / "demo-sheet.json"
        S.save(sheet_path, sh)
        tm = S.timemap(sh)
        smf.write_smf(out_dir / "bass.mid", [Part("bass", "bass", [Note(0.0, 1.0, 40, 90), Note(4.0, 1.0, 43, 90)], {})], tm)
        text, err = run_text([out_dir / "bass.mid", "--sheet", sheet_path, "--bars", "1-2"], HEAR)
        self.assertIsNone(err, err)
        self.assertIn("sum of its 5 stems", text)
        # a project whose tracks play several clips: the sum leaves those out, and hear says so on its Song line
        sheet_path2 = out_dir / "demo-sheet-rpp.json"
        S.save(sheet_path2, sh2)
        text, err = run_text([out_dir / "bass.mid", "--sheet", sheet_path2, "--bars", "1-2"], HEAR)
        self.assertIsNone(err, err)
        song_line = next(l for l in text.splitlines() if "sum of its" in l)
        self.assertIn("NOT in the sum", song_line)
        self.assertIn("Keys", song_line)


class MidiSheetAndLand(unittest.TestCase):
    def test_a_sheet_read_from_a_midi_file_is_usable_by_land(self):
        s = F.song(bars=8, bpm=100.0)
        d = tmp_dir()
        from hypnomix.create import smf
        smf.write_smf(d / "drums.mid", [s.parts["Kick"], s.parts["Snare"], s.parts["Hat"]], s.timemap, meter=(4, 4))
        sheet_dir = d / "sheet"
        text, err = run_text(["--new", "Night", "--bpm", "100", "--key", "A minor", "--chords", "Am F C G", "--form", "intro 4, verse 4", "--out", sheet_dir])
        self.assertIsNone(err)
        base = sheet_dir / "leadsheet-1" / "sheet.json"
        text, err = run_text([d / "drums.mid", "--sheet", base, "--out", d / "ls2"])
        self.assertIsNone(err)
        made = json.loads((d / "ls2" / "leadsheet-1" / "sheet.json").read_text(encoding="utf-8"))
        self.assertEqual(made["source"]["kind"], "midi")
        text, err = run_text([d / "drums.mid", "--sheet", d / "ls2" / "leadsheet-1" / "sheet.json", "--to", "reaper"], LAND)
        self.assertIsNone(err, err)
        self.assertNotIn("not a Live set", text)

    def test_the_text_of_a_sheet_that_kept_your_chords_and_sections_says_so(self):
        s = F.song(bars=8, bpm=100.0)
        d = tmp_dir()
        from hypnomix.create import smf
        smf.write_smf(d / "drums.mid", [s.parts["Kick"], s.parts["Snare"], s.parts["Hat"]], s.timemap, meter=(4, 4))
        text, err = run_text(["--new", "Night", "--bpm", "100", "--key", "A minor", "--chords", "Am F C G", "--form", "intro 4, verse 4", "--out", d / "n"])
        out, err = run_text([d / "drums.mid", "--sheet", d / "n" / "leadsheet-1" / "sheet.json"])
        self.assertIn("chords: from your lead sheet", out)
        self.assertNotIn("the song is one section", out)
        self.assertNotIn("This is a first draft", out)                          # the sheet is approved: you typed it
        self.assertIn("This sheet is approved", out)


class QuestionsAfterACorrection(unittest.TestCase):
    def test_a_grouped_chord_question_loses_the_bars_a_correction_settled(self):
        sh = S.new_sheet("T", 100, "4/4", "A minor", "Am F C G Am F C G", None)
        for bn in (2, 6):
            sh["bars"][bn - 1]["chords"][0]["conf"] = 0.3
        sh["questions"] = [{"kind": "chord", "text": "bars 2 and 6: F or F major 7? (30% sure)", "bars": [2, 6], "beat": 1.0, "label": "F",
                            "alt": "Fmaj7", "options": ["F", "Fmaj7"], "conf": 0.3}]
        S.set_bar_chords(sh, 2, [(0, "F")])
        sh["bars"][1]["chords"][0]["conf"] = 1.0
        L.prune_questions(sh, 0.6)
        q = sh["questions"][0]
        self.assertEqual(q["bars"], [6])
        self.assertTrue(q["text"].startswith("bar 6: F or F major 7?"))


class SwingFollowsTheSong(unittest.TestCase):
    def arp(self, bars=8):
        return Part("arp", "keys", [Note(b * 4 + e * 0.5, 0.4, 60 + (e % 4) * 3, 90) for b in range(bars) for e in range(8)], {})

    @staticmethod
    def offbeat(part):
        return float(np.mean([n.start_beat % 1.0 for n in part.notes if abs(n.start_beat % 1.0 - 0.5) < 0.2]))

    def test_an_instrument_nobody_measured_is_pulled_onto_the_songs_swing(self):
        pos = {}
        for sw in (0.5, 0.58, 0.66):
            sheet = F.song(bars=8, bpm=100.0, swing=sw).sheet                  # the keys are not measured in this sheet: the kit swings
            out, log = H.apply(self.arp(), sheet, {"feel": 1.0, "jitter": 0.0, "swing": 1.0}, 1)
            pos[sw] = self.offbeat(out)
            self.assertEqual(log["role_feel"]["keys"], "default")
        self.assertAlmostEqual(pos[0.5], 0.5, places=4)
        self.assertAlmostEqual(pos[0.58], 0.58, places=3)
        self.assertAlmostEqual(pos[0.66], 0.66, places=3)
        self.assertGreater(pos[0.66] - pos[0.5], 0.15)                          # two different feels give different timing
        measured("humanise, keys not measured: the off-beat eighth lands at " + ", ".join(f"{pos[k]:.3f} for a song at {k}" for k in pos))

    def test_the_swing_amount_is_a_control(self):
        sheet = F.song(bars=8, bpm=100.0, swing=0.66).sheet
        got = {}
        for amt in (0.0, 0.5, 1.0):
            out, _ = H.apply(self.arp(), sheet, {"feel": 1.0, "jitter": 0.0, "swing": amt}, 1)
            got[amt] = self.offbeat(out)
        self.assertAlmostEqual(got[0.0], 0.5, places=4)
        self.assertAlmostEqual(got[0.5], 0.58, places=3)
        self.assertAlmostEqual(got[1.0], 0.66, places=3)

    def test_a_measured_instrument_keeps_its_own_swing(self):
        sheet = F.song(bars=8, bpm=100.0, swing=0.66).sheet
        sheet["feel"]["roles"]["keys"] = {"slot_offset_ms": [0.0] * 12, "swing": 0.55, "jitter_ms": 0.0, "vel_template": None, "vel_spread": 0.0, "n": 40}
        out, _ = H.apply(self.arp(), sheet, {"feel": 1.0, "jitter": 0.0, "swing": 1.0}, 1)
        self.assertAlmostEqual(self.offbeat(out), 0.55, places=3)

    def test_the_song_swing_comes_from_the_feel_block(self):
        self.assertAlmostEqual(FE.song_swing({"swing": 0.61, "roles": {}}), 0.61)
        self.assertAlmostEqual(FE.song_swing({"roles": {"kick": {"swing": 0.6, "n": 20}, "pad": {"swing": 0.5, "n": 50}}}), 0.6)
        self.assertAlmostEqual(FE.song_swing({"roles": {}}), 0.5)
        self.assertAlmostEqual(FE.song_swing(None), 0.5)

    def test_in_three_four_and_seven_eight_too(self):
        for meter in ("3/4", "7/8"):
            sh = S.new_sheet("S", 120, meter, "A minor", "Am F C G", None)
            sh["feel"] = {"roles": {}, "swing": 0.62, "source_quality": "measured"}
            bpb = sh["bars"][0]["beats"]
            part = Part("arp", "keys", [Note(b * bpb + e * 0.5, 0.4, 60, 90) for b in range(4) for e in range(int(bpb * 2))], {})
            out, _ = H.apply(part, sh, {"feel": 1.0, "jitter": 0.0}, 1)
            inbar = [n.start_beat - math.floor(n.start_beat / bpb + 1e-9) * bpb for n in out.notes]          # where in its own bar each note sits
            off = [x % 1.0 for x in inbar if abs(x % 1.0 - 0.5) < 0.2]
            self.assertAlmostEqual(float(np.mean(off)), 0.62, places=3, msg=meter)


class NoBrandNamesAndNoPaths(unittest.TestCase):
    """Product, brand, hardware and artist names (and this computer's owner) are checked through fingerprints (tests/create_fixtures.py
    `names_in`, built on the lessons' list), never written out here."""

    def test_the_sources_the_articles_and_this_test_hold_no_names_or_absolute_paths(self):
        root = Path(L.__file__).resolve().parents[2]
        files = [Path(m.__file__) for m in (L, CH, FE, H)] + [Path(__file__)]
        files += [root / "hypnomix" / "app" / "wiki" / "articles" / f"30-{stem}.html" for stem in ("leadsheet", "chords", "feel", "humanise")]
        for f in files:
            hit = F.names_in(f.read_text(encoding="utf-8"))
            self.assertIsNone(hit, f"{hit!r} in {f.name}")

    def test_the_parameter_help_holds_no_names_either(self):
        for mod in (L, CH, FE, H):
            for k, par in mod.PARAMS.items():
                self.assertIsNone(F.names_in(str(par.help)), f"{mod.__name__} --{k}")


if __name__ == "__main__":
    unittest.main()
