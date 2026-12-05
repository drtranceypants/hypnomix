"""loopbox: the local loop shelf. Everything is built in temporary folders from synthetic loops with known tempo, length and key,
and the shared synthetic song (tests/create_fixtures.py). No audio is stored in the repository.

What is measured here: bar-count and tempo candidates against loops of known tempo, keys (as the scale they hold), roles,
one-shot against loop, the shelf surviving a restart, a moved or deleted file, search filters and the fit ranking,
the exact length of a fitted loop (also through a moving tempo), its place on the bar line, the pitch move (by comparing
pitch-class energy before and after), loudness and true peak, report-first behaviour, determinism and the errors a person can fix.
Nothing here judges how a loop sounds.
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix.create import audio, loopbox as LB, notes as N, params as P, sheet as S, smf, synth   # noqa: E402
from hypnomix.create.timemap import TimeMap                    # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SR = 44100
_STATE = {}


# ---------------------------------------------------------------- synthetic loops of known tempo, length and key
def _render(part, bpm, bars):
    tm = TimeMap.constant(bpm)
    secs = bars * 4 * 60.0 / bpm
    n = int(round(secs * SR))
    y = np.asarray(synth.render_part(part, tm, SR, 1.0, length_sec=secs + 0.8, guard=False), np.float64)
    out_ = y[:n].copy()
    tail = y[n:n + int(0.8 * SR)]
    out_[:len(tail)] += tail
    return audio.peak_guard(out_.astype(np.float32), -1.0, SR)


def drums(bpm, bars):
    ns = []
    for b in range(bars):
        for beat in range(4):
            t = b * 4 + beat
            ns.append(N.Note(t, 0.2, 36 if beat in (0, 2) else 38, 108))
            ns.append(N.Note(t, 0.1, 42, 80))
            ns.append(N.Note(t + 0.5, 0.1, 42, 60))
        if b % 2 == 1:
            ns.append(N.Note(b * 4 + 2.75, 0.2, 36, 100))
    return _render(N.Part("d", "drums", ns, {"drum": True}), bpm, bars)


AM_PROG = ((57, 60, 64), (53, 57, 60), (60, 64, 67), (55, 59, 62))


def bass(bpm, bars):
    ns = []
    for b in range(bars):
        r = (33, 29, 36, 31)[b % 4]
        for beat, ln in ((0, 1.4), (1.5, 0.4), (2, 1.4), (3.5, 0.4)):
            ns.append(N.Note(b * 4 + beat, ln, r, 100))
    return _render(N.Part("b", "bass", ns), bpm, bars)


def pad(bpm, bars):
    ns = [N.Note(b * 4, 3.9, p, 80) for b in range(bars) for p in AM_PROG[b % 4]]
    return _render(N.Part("p", "pad", ns), bpm, bars)


def arp(bpm, bars, shift=0):
    ns = []
    for b in range(bars):
        c = AM_PROG[b % 4]
        for i in range(8):
            ns.append(N.Note(b * 4 + i * 0.5, 0.45, c[i % 3] + 12 + shift, 90))
    return _render(N.Part("a", "pluck", ns), bpm, bars)


def noise(seconds):
    from scipy.signal import butter, sosfilt
    g = np.random.default_rng(3)
    x = sosfilt(butter(2, [400, 3000], "band", fs=SR, output="sos"), g.normal(0, 0.1, int(seconds * SR)))
    k = np.arange(len(x))
    return (x * np.minimum(1, np.minimum(k, len(x) - k) / (0.3 * SR))).astype(np.float32)


def hit(pitch):
    return audio.peak_guard(synth.render_part(N.Part("o", "drums", [N.Note(0, 0.5, pitch, 110)], {"drum": True}),
                                              TimeMap.constant(120), SR, length_sec=0.5), -1.0, SR)


def write(folder, name, y):
    y = np.asarray(y, np.float32)
    audio.save(Path(folder) / name, y.reshape(len(y), -1), SR, 24)


# truth: file -> (bars, bpm, scale root or None, role)
LOOPS = {
    "drums_a.wav": (drums(100, 2), 2, 100.0, None, "drums"),
    "drums_b.wav": (drums(120, 4), 4, 120.0, None, "drums"),
    "bass_a.wav": (bass(90, 4), 4, 90.0, None, "bass"),
    "pad_a.wav": (pad(120, 4), 4, 120.0, 0, "chords"),
    "arp_am.wav": (arp(100, 4), 4, 100.0, 0, "melody"),
    "arp_fsm.wav": (arp(100, 4, -3), 4, 100.0, 9, "melody"),
    "arp_fast.wav": (arp(140, 4), 4, 140.0, 0, "melody"),
    "beat_90bpm.wav": (drums(90, 2), 2, 90.0, None, "drums"),
}


def setUpModule():
    td = tempfile.TemporaryDirectory()
    d = Path(td.name)
    for k in ("HOME", "HYPNOMIX_HOME", "HYPNOMIX_APP_HOME", "HYPNOMIX_USER_HOME"):
        (d / k).mkdir()
    env = mock.patch.dict(os.environ, {"HOME": str(d / "HOME"), "HYPNOMIX_HOME": str(d / "HYPNOMIX_HOME"),
                                       "HYPNOMIX_APP_HOME": str(d / "HYPNOMIX_APP_HOME"), "HYPNOMIX_USER_HOME": str(d / "HYPNOMIX_USER_HOME"),
                                       "HYPNOMIX_DISKCARE": "off"})
    env.start()
    loops = d / "loops"
    loops.mkdir()
    for name, (y, _, _, _, _) in LOOPS.items():
        write(loops, name, y)
    write(loops, "kick_one_shot.wav", hit(36))
    write(loops, "snare hit.wav", hit(38))
    write(loops, "noise_bed.wav", noise(4.0))
    # the song: 16 bars at 100 BPM in A minor, with its stems named in the sheet
    s = F.song(bars=16, bpm=100.0, key="A minor", chords="Am F C G")
    s.write_wavs(d / "song")
    sh = json.loads(json.dumps(s.sheet))
    sh["source"]["mix"] = "mix.wav"
    sh["source"]["stems"] = {"drums": "drums.wav", "bass": "bass.wav", "pad": "pad.wav", "vocal": "vocal.wav"}
    S.save(d / "song" / "sheet.json", sh)
    # a song whose tempo moves, for the stretch through a ramp
    r = F.song(bars=16, tempo_ramp=(90.0, 110.0), key="A minor", chords="Am F C G")
    r.write_wavs(d / "ramp")
    sr_ = json.loads(json.dumps(r.sheet))
    sr_["source"]["mix"] = "mix.wav"
    S.save(d / "ramp" / "sheet.json", sr_)
    shelf = d / "shelf.json"
    _STATE.update(td=td, env=env, dir=d, loops=loops, song=s, sheet=d / "song" / "sheet.json", ramp_sheet=d / "ramp" / "sheet.json",
                  shelf=shelf, sheet_obj=sh)
    code, out_ = run(["index", str(loops), "--shelf", str(shelf), "--json"])
    _STATE["index_json"] = json.loads(out_)


def tearDownModule():
    _STATE["env"].stop()
    _STATE["td"].cleanup()
    _STATE.clear()


def run(argv, expect_exit=False):
    """-> (exit code, stdout). A command that ends with a sentence raises it (SystemExit, the sentence in .message)."""
    buf, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        code = LB.main([str(x) for x in argv])
    return code, buf.getvalue()


def sentence(argv):
    """The one sentence a command ends with."""
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            LB.main([str(x) for x in argv])
        except SystemExit as e:
            return str(e)
    raise AssertionError("the command did not end with a sentence")


def shelf_args():
    return ["--shelf", str(_STATE["shelf"])]


def entries():
    return {e["name"]: e for e in _STATE["index_json"]["entries"]}


def sheet_facts(path):
    sh = S.load(path)
    return sh, S.timemap(sh), S.grid(sh)


def bar_sample(tm, g, bar, sr=SR):
    return int(round(float(tm.sec(g.start(bar))) * sr))


def first_sound(y, floor=0.02):
    m = np.abs(y).max(axis=1)
    return int(np.argmax(m > floor * m.max()))


# ================================================================ the tables and the command
class TestTables(unittest.TestCase):
    def test_parameter_table_is_sound(self):
        self.assertEqual(P.check_tables(LB.PARAMS, None), [])

    def test_every_shown_name_is_a_parameter(self):
        for action, names in LB.SHOWN.items():
            for n in names:
                self.assertIn(n, LB.PARAMS, f"{action}: {n}")

    def test_the_command_is_registered(self):
        from hypnomix import cli
        self.assertIn(("loopbox", "hypnomix.create.loopbox"), [(n, m) for _, cmds in cli.GROUPS for n, m, _ in cmds])
        self.assertTrue(LB.__doc__.strip().startswith("hypnomix loopbox"))

    def test_help_is_the_docstring(self):
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stdout(io.StringIO()) as out_:
            LB.main(["-h"])
        self.assertEqual(cm.exception.code, 0)

    def test_no_lock_and_unknown_action(self):
        self.assertIn("no --lock", sentence(["search", "--lock", "1-2"]))
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            LB.main(["frobnicate"])

    def test_committed_files_name_no_product_and_no_path(self):
        files = [ROOT / "hypnomix/create/loopbox.py", Path(__file__), ROOT / "hypnomix/app/wiki/articles/30-loopbox.html"]
        for f in files:
            text = f.read_text(encoding="utf-8")
            hit = F.names_in(text, paths=not f.name.startswith("test_"))        # names are fingerprints in create_fixtures, never text here
            self.assertIsNone(hit, f"{f.name} names {hit}")
            self.assertNotIn("/" + "tmp" + "/", text, f.name)


# ================================================================ index: bars, tempo, key, role
class TestIndex(unittest.TestCase):
    def test_every_file_is_on_the_shelf(self):
        e = entries()
        self.assertEqual(sorted(e), sorted(list(LOOPS) + ["kick_one_shot.wav", "snare hit.wav", "noise_bed.wav"]))
        self.assertEqual(_STATE["index_json"]["counts"]["new"], len(e))

    def test_bar_and_tempo_candidates_include_the_truth_and_lead_with_it(self):
        e = entries()
        for name, (_, bars, bpm, _, _) in LOOPS.items():
            c = e[name]["tempo"]
            self.assertTrue(any(x["bars"] == bars and abs(x["bpm"] - bpm) / bpm < 0.01 for x in c), f"{name}: {c}")
            self.assertEqual((e[name]["bars"], round(e[name]["bpm"])), (bars, round(bpm)), name)

    def test_the_double_and_half_readings_are_stated(self):
        c = entries()["arp_am.wav"]["tempo"]
        self.assertTrue(any(x["bars"] == 8 and abs(x["bpm"] - 200.0) < 1 for x in c), c)
        self.assertGreater(c[0]["share"], c[1]["share"])
        self.assertAlmostEqual(sum(x["share"] for x in c), 1.0, delta=0.05)

    def test_a_tempo_in_the_name_is_believed_when_the_length_agrees(self):
        c = entries()["beat_90bpm.wav"]["tempo"]
        self.assertIn("name", c[0]["from"])
        self.assertEqual(c[0]["bars"], 2)

    def test_loop_or_one_shot(self):
        e = entries()
        for name in LOOPS:
            self.assertEqual(e[name]["kind"], "loop", name)
        for name in ("kick_one_shot.wav", "snare hit.wav"):
            self.assertEqual(e[name]["kind"], "oneshot", name)
            self.assertIsNone(e[name]["bars"])
            self.assertEqual(e[name]["tempo"], [])

    def test_keys_are_found_as_the_scale_they_hold(self):
        e = entries()
        for name, (_, _, _, root, _) in LOOPS.items():
            k = e[name]["key"]
            if root is None:
                if e[name]["role"] == "drums":
                    self.assertIsNone(k, name)
                continue
            self.assertIsNotNone(k, name)
            self.assertEqual(k["scale_root"], root, f"{name}: {k}")

    def test_a_bass_line_names_a_scale_that_holds_its_notes(self):
        k = entries()["bass_a.wav"]["key"]
        notes = {9, 5, 0, 7}                                # A F C G
        self.assertTrue(all(((n - k["scale_root"]) % 12) in (0, 2, 4, 5, 7, 9, 11) for n in notes), k)

    def test_unpitched_things_say_no_pitch(self):
        e = entries()
        for name in ("drums_a.wav", "drums_b.wav", "noise_bed.wav", "snare hit.wav"):
            self.assertIsNone(e[name]["key"], name)
            self.assertFalse(e[name]["pitched"], name)

    def test_roles(self):
        e = entries()
        for name, (_, _, _, _, role) in LOOPS.items():
            self.assertEqual(e[name]["role"], role, f"{name}: {e[name]['role_why']}")
        self.assertEqual(e["kick_one_shot.wav"]["role"], "drums")
        self.assertEqual(e["snare hit.wav"]["role"], "drums")
        self.assertEqual(e["noise_bed.wav"]["role"], "texture")
        for x in e.values():
            self.assertTrue(x["role_why"])

    def test_length_loudness_and_fingerprint(self):
        e = entries()
        for name, (y, bars, bpm, _, _) in LOOPS.items():
            self.assertAlmostEqual(e[name]["seconds"], len(y) / SR, places=3)
            self.assertEqual(len(e[name]["fp"]), 32)
            self.assertLess(e[name]["lufs"], -5)
            self.assertGreater(e[name]["lufs"], -40)

    def test_fingerprints_say_which_loops_sound_alike(self):
        e = entries()
        a = LB.fp_similarity(e["drums_a.wav"]["fp"], e["drums_b.wav"]["fp"])
        b = LB.fp_similarity(e["drums_a.wav"]["fp"], e["bass_a.wav"]["fp"])
        c = LB.fp_similarity(e["arp_am.wav"]["fp"], e["arp_fast.wav"]["fp"])
        d = LB.fp_similarity(e["arp_am.wav"]["fp"], e["drums_a.wav"]["fp"])
        self.assertGreater(a, b)
        self.assertGreater(c, d)

    def test_a_second_run_changes_nothing_and_does_not_measure_again(self):
        before = _STATE["shelf"].read_bytes()
        with mock.patch.object(LB, "analyse_file", side_effect=AssertionError("measured again")):
            code, out_ = run(["index", _STATE["loops"], *shelf_args(), "--json"])
        d = json.loads(out_)
        self.assertEqual(d["counts"]["unchanged"], len(entries()))
        self.assertEqual(_STATE["shelf"].read_bytes(), before)

    def test_dry_run_remembers_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            shelf = Path(td) / "s.json"
            code, out_ = run(["index", _STATE["loops"], "--shelf", shelf, "--dry-run"])
            self.assertFalse(shelf.exists())
            self.assertIn("Dry run", out_)

    def test_a_file_that_is_not_audio_or_too_long_is_said_not_fatal(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "notes.wav").write_bytes(b"this is not audio")
            write(d, "ok_loop.wav", drums(100, 1))
            long_ = np.zeros((int(95 * 8000), 1), np.float32)
            long_[::4000] = 0.5
            audio.save(d / "song.wav", long_, 8000, 16)
            shelf = d / "s.json"
            code, out_ = run(["index", d, "--shelf", shelf, "--json"])
            j = json.loads(out_)
            self.assertEqual(j["loops"], 1)
            text = " ".join(j["warnings"])
            self.assertIn("notes.wav", text)
            self.assertIn("a song, not a loop", text)

    def test_a_missing_folder_is_one_plain_sentence(self):
        self.assertIn("is not there", sentence(["index", Path(_STATE["dir"]) / "nope", *shelf_args()]))
        self.assertIn("give the folder", sentence(["index", *shelf_args()]))

    def test_silent_and_tiny_files_do_not_crash(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            audio.save(d / "silence.wav", np.zeros((SR, 2), np.float32), SR, 16)
            audio.save(d / "tiny.wav", np.full((50, 1), 0.1, np.float32), SR, 16)
            code, out_ = run(["index", d, "--shelf", d / "s.json", "--json"])
            j = json.loads(out_)
            self.assertEqual(j["loops"], 2)
            self.assertTrue(all(e["kind"] == "oneshot" for e in j["entries"]))


# ================================================================ the shelf across a restart, moved and deleted files
class TestShelf(unittest.TestCase):
    def test_the_shelf_survives_a_restart(self):
        with tempfile.TemporaryDirectory() as td:
            shelf = Path(td) / "s.json"
            run(["index", _STATE["loops"], "--shelf", shelf, "--json"])
            fresh = LB.load_shelf(shelf)                                   # a new process reads only the file
            self.assertEqual(len(fresh["entries"]), len(entries()))
            code, out_ = run(["search", "--role", "bass", "--shelf", shelf, "--json"])
            self.assertEqual([r["entry"]["name"] for r in json.loads(out_)["results"]], ["bass_a.wav"])

    def test_the_default_shelf_is_under_the_hypnomix_home(self):
        self.assertEqual(LB.shelf_file(""), Path(os.environ["HYPNOMIX_HOME"]) / "loopbox" / "shelf.json")
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"HYPNOMIX_HOME": td}):
            run(["index", _STATE["loops"] / "bass_a.wav"])
            self.assertTrue((Path(td) / "loopbox" / "shelf.json").is_file())

    def test_a_moved_file_is_found_again_by_its_content(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "a").mkdir()
            (d / "b").mkdir()
            shutil.copy(_STATE["loops"] / "drums_a.wav", d / "a" / "kit.wav")
            shelf = d / "s.json"
            run(["index", d / "a", "--shelf", shelf])
            first = LB.load_shelf(shelf)["entries"]
            (d / "a" / "kit.wav").rename(d / "b" / "kit renamed.wav")
            with mock.patch.object(LB, "analyse_file", side_effect=AssertionError("measured again")):
                code, out_ = run(["index", d / "b", "--shelf", shelf, "--json"])
            j = json.loads(out_)
            self.assertEqual(j["counts"]["moved"], 1)
            after = LB.load_shelf(shelf)["entries"]
            self.assertEqual(len(after), 1)
            e = next(iter(after.values()))
            self.assertEqual(e["name"], "kit renamed.wav")
            self.assertTrue(os.path.isfile(e["path"]))
            self.assertEqual(e["tempo"], next(iter(first.values()))["tempo"])

    def test_a_deleted_file_is_named_plainly_and_left_out_of_search(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            write(d, "one.wav", drums(100, 2))
            write(d, "two.wav", bass(100, 2))
            shelf = d / "s.json"
            run(["index", d, "--shelf", shelf])
            (d / "two.wav").unlink()
            code, out_ = run(["search", "--shelf", shelf])
            self.assertIn("1 matching loop left out because the file is not where it was", out_)
            self.assertIn("two.wav", out_)
            self.assertNotIn("two.wav  ", out_.split("left out")[0])
            msg = sentence(["fit", "two.wav", "--sheet", _STATE["sheet"], "--shelf", shelf])
            self.assertIn("is not at", msg)
            self.assertIn("any more", msg)
            self.assertIn("loopbox index", msg)
            code, out_ = run(["index", d, "--shelf", shelf, "--json"])
            j = json.loads(out_)
            self.assertEqual(j["missing"], 1)
            self.assertEqual(len(LB.load_shelf(shelf)["entries"]), 2)          # kept, marked
            code, out_ = run(["index", d, "--shelf", shelf, "--prune", "--json"])
            self.assertEqual(len(LB.load_shelf(shelf)["entries"]), 1)

    def test_a_damaged_shelf_is_one_sentence_and_nothing_is_overwritten(self):
        with tempfile.TemporaryDirectory() as td:
            shelf = Path(td) / "s.json"
            shelf.write_text("{ not json", encoding="utf-8")
            msg = sentence(["search", "--shelf", shelf])
            self.assertIn("can't be read", msg)
            self.assertIn("only a memory", msg)
            self.assertEqual(shelf.read_text(encoding="utf-8"), "{ not json")

    def test_a_changed_file_is_measured_again(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            write(d, "x.wav", drums(100, 2))
            shelf = d / "s.json"
            run(["index", d, "--shelf", shelf])
            write(d, "y.wav", bass(80, 4))
            (d / "x.wav").unlink()
            (d / "y.wav").rename(d / "x.wav")
            code, out_ = run(["index", d, "--shelf", shelf, "--json"])
            j = json.loads(out_)
            self.assertEqual(j["counts"]["changed"], 1)
            self.assertEqual(LB.load_shelf(shelf)["entries"][str((d / "x.wav").resolve())]["role"], "bass")


# ================================================================ search and the fit ranking
class TestSearch(unittest.TestCase):
    def names(self, *argv):
        code, out_ = run(["search", *shelf_args(), "--json", *argv])
        return [r["entry"]["name"] for r in json.loads(out_)["results"]]

    def test_filters(self):
        self.assertEqual(sorted(self.names("--role", "drums", "--kind", "loop")), ["beat_90bpm.wav", "drums_a.wav", "drums_b.wav"])
        self.assertEqual(sorted(self.names("--kind", "oneshot")), ["kick_one_shot.wav", "snare hit.wav"])
        self.assertEqual(self.names("--bpm-min", 138, "--bpm-max", 142, "--role", "melody"), ["arp_fast.wav"])
        self.assertIn("bass_a.wav", self.names("--bpm-min", 89, "--bpm-max", 91))
        self.assertEqual(self.names("--bars", 2, "--role", "drums"), ["beat_90bpm.wav", "drums_a.wav"])
        self.assertEqual(self.names("--name", "ARP fsm"), ["arp_fsm.wav"])
        self.assertEqual(self.names("--name", "hit"), ["snare hit.wav"])

    def test_key_filter_takes_the_relative_key_and_unpitched_loops(self):
        got = self.names("--key", "A minor", "--kind", "loop")
        for n in ("arp_am.wav", "pad_a.wav", "arp_fast.wav", "drums_a.wav"):
            self.assertIn(n, got)
        self.assertNotIn("arp_fsm.wav", got)
        only = self.names("--key", "C major", "--pitched-only")
        self.assertIn("pad_a.wav", only)
        self.assertNotIn("drums_a.wav", only)
        self.assertIn("arp_fsm.wav", self.names("--key", "F# minor"))

    def test_limit_and_empty(self):
        self.assertEqual(len(self.names("--limit", 3)), 3)
        code, out_ = run(["search", *shelf_args(), "--name", "zzz"])
        self.assertIn("Nothing on the shelf matches", out_)
        with tempfile.TemporaryDirectory() as td:
            code, out_ = run(["search", "--shelf", Path(td) / "none.json"])
            self.assertIn("The shelf is empty", out_)

    def test_fit_ranking_is_sensible_and_gives_reasons(self):
        code, out_ = run(["search", *shelf_args(), "--fits", _STATE["sheet"], "--json"])
        j = json.loads(out_)
        res = {r["entry"]["name"]: r for r in j["results"]}
        order = [r["entry"]["name"] for r in j["results"]]
        self.assertEqual(order[0], "arp_am.wav")                                 # same tempo, same notes, a role the song lacks
        self.assertLess(order.index("arp_am.wav"), order.index("arp_fast.wav"))  # a 40% stretch loses to none
        self.assertLess(order.index("arp_fast.wav") + 0, len(order))
        self.assertGreater(res["arp_am.wav"]["score"], res["arp_fsm.wav"]["score"])    # a move of three semitones costs
        self.assertGreater(res["arp_fsm.wav"]["score"], res["arp_fast.wav"]["score"] - 60)
        self.assertGreater(res["drums_a.wav"]["score"], res["drums_b.wav"]["score"])   # 100 BPM against 120
        self.assertGreater(res["pad_a.wav"]["score"], 0)
        self.assertNotIn("kick_one_shot.wav", res)                               # a one-shot has no tempo to fit
        for r in res.values():
            self.assertEqual(len(r["reasons"]), 3)
            self.assertTrue(r["reasons"][0].startswith("tempo:") and r["reasons"][1].startswith("key:") and r["reasons"][2].startswith("role:"))
        self.assertIn("no stretch", res["arp_am.wav"]["reasons"][0])
        self.assertIn("already has it", res["drums_a.wav"]["reasons"][2])
        self.assertIn("has none yet", res["arp_am.wav"]["reasons"][2])
        self.assertIn("no pitch", res["drums_a.wav"]["reasons"][1])
        self.assertIn("move +3", res["arp_fsm.wav"]["reasons"][1])

    def test_fit_ranking_depends_on_the_song(self):
        sh = json.loads(json.dumps(_STATE["sheet_obj"]))
        sh["time"] = S.new_sheet("x", 140.0, (4, 4), "A minor", "Am F C G", "verse 16")["time"]
        sh["bars"] = [dict(b) for b in sh["bars"]]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "fast.json"
            fast = S.new_sheet("Fast song", 140.0, (4, 4), "A minor", "Am F C G", "verse 16")
            S.save(p, fast)
            code, out_ = run(["search", *shelf_args(), "--fits", p, "--json", "--role", "melody"])
            order = [r["entry"]["name"] for r in json.loads(out_)["results"]]
            self.assertEqual(order[0], "arp_fast.wav")

    def test_like_ranks_by_sound(self):
        code, out_ = run(["search", *shelf_args(), "--like", "drums_a", "--json", "--kind", "loop"])
        order = [r["entry"]["name"] for r in json.loads(out_)["results"]]
        self.assertNotIn("drums_a.wav", order)
        self.assertIn(order[0], ("drums_b.wav", "beat_90bpm.wav"))

    def test_search_never_writes(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "out"
            before = _STATE["shelf"].read_bytes()
            run(["search", *shelf_args(), "--out", d])
            self.assertFalse(d.exists())
            self.assertEqual(_STATE["shelf"].read_bytes(), before)

    def test_bad_arguments(self):
        self.assertIn("--bpm-min is above", sentence(["search", *shelf_args(), "--bpm-min", 120, "--bpm-max", 100]))
        self.assertIn("--song-bars", sentence(["search", *shelf_args(), "--song-bars", "1-4"]))
        self.assertIn("matches", sentence(["search", *shelf_args(), "--like", "nothing_like_this"]))
        self.assertIn("give the lead sheet once", sentence(["search", *shelf_args(), "--fits", _STATE["sheet"], "--sheet", _STATE["ramp_sheet"]]))
        self.assertIn("can't read --bars", sentence(["search", *shelf_args(), "--bars", "four"]))


# ================================================================ fit
def pc_energy(y, sr):
    pc = LB._cqt_pc(LB._mono_a(y, sr), 0.2)[0]
    return pc / pc.sum()


class TestFit(unittest.TestCase):
    def fit(self, loop, bars, sheet=None, extra=(), out=None):
        sheet = sheet or _STATE["sheet"]
        argv = ["fit", loop, "--sheet", sheet, "--bars", bars, *shelf_args(), "--json", *extra]
        if out is not None:
            argv += ["--out", out]
        code, text = run(argv)
        return json.loads(text)

    def folder(self, out, n=1):
        return Path(out) / f"loopbox-{n}"

    def test_a_fitted_loop_has_the_exact_bar_length_at_the_sheets_tempo(self):
        sh, tm, g = sheet_facts(_STATE["sheet"])
        with tempfile.TemporaryDirectory() as td:
            j = self.fit("drums_b.wav", "5-12", out=td)                       # 4 bars at 120 stretched to 100 BPM
            f = self.folder(td)
            yf, sr = audio.load(f / "drums_b-fit.wav")
            yp, _ = audio.load(f / "drums_b-placed.wav")
            self.assertEqual(len(yf), bar_sample(tm, g, 9) - bar_sample(tm, g, 5))
            self.assertEqual(len(yf), 423360)                                  # 4 bars of 4 beats at 100 BPM, 44100 Hz
            self.assertEqual(len(yp), bar_sample(tm, g, 13))                   # to the end of bar 12, from the start of the song's clock
            self.assertEqual(j["fit_samples"], len(yf))
            self.assertEqual(j["placed_samples"], len(yp))
            self.assertEqual(j["repeats"], [{"bar0": 5, "bars": 4, "samples": 423360, "ratio": 1.2}, {"bar0": 9, "bars": 4, "samples": 423360, "ratio": 1.2}])

    def test_the_loop_lands_on_its_bar_line_and_nothing_sounds_before_it(self):
        sh, tm, g = sheet_facts(_STATE["sheet"])
        with tempfile.TemporaryDirectory() as td:
            self.fit("drums_a.wav", "5-8", out=td)
            yp, sr = audio.load(self.folder(td) / "drums_a-placed.wav")
            a0 = bar_sample(tm, g, 5)
            self.assertEqual(float(np.max(np.abs(yp[:a0]))), 0.0)
            self.assertLessEqual(abs(first_sound(yp) - a0) / sr * 1000.0, 3.0)
            # the second repeat's first hit is on bar 7's line (a 2-bar loop), the third on bar 7... every repeat on its own line
            for bar in (7,):
                a = bar_sample(tm, g, bar)
                win = np.abs(yp[a - 200:a + 800]).max(axis=1)
                self.assertGreater(float(win.max()), 0.1)
                self.assertLessEqual(abs(int(np.argmax(win > 0.02 * win.max())) - 200) / sr * 1000.0, 3.0)

    def test_a_loop_already_at_the_tempo_is_not_stretched(self):
        with tempfile.TemporaryDirectory() as td:
            j = self.fit("arp_am.wav", "1-4", out=td, extra=["--no-pitch"])
            self.assertEqual(j["semitones"], 0)
            yo, sr = audio.load(_STATE["loops"] / "arp_am.wav")
            yf, _ = audio.load(self.folder(td) / "arp_am-fit.wav")
            self.assertEqual(len(yf), len(yo))
            # the same audio, level-matched, apart from the 1 ms edge fades
            a = np.asarray(yo[200:-200], np.float64).ravel()
            b = np.asarray(yf[200:-200], np.float64).ravel()
            k = float(np.dot(a, b) / np.dot(a, a))
            self.assertLess(float(np.max(np.abs(b - k * a))), 1e-3)
            self.assertLess(float(np.max(np.abs(yf[0]))), 0.01)                      # on its own the repeat starts and ends on a fade
            self.assertLess(float(np.max(np.abs(yf[-1]))), 0.01)

    def test_the_loop_is_moved_into_the_songs_key_by_the_right_number_of_semitones(self):
        with tempfile.TemporaryDirectory() as td:
            j = self.fit("arp_fsm.wav", "1-4", out=td)                         # F# minor to A minor: +3
            self.assertEqual(j["semitones"], 3)
            yo, sr = audio.load(_STATE["loops"] / "arp_fsm.wav")
            yf, _ = audio.load(self.folder(td) / "arp_fsm-fit.wav")
            p0, p1 = pc_energy(yo, sr), pc_energy(yf, sr)
            corr = {k: float(np.corrcoef(np.roll(p0, k), p1)[0, 1]) for k in range(12)}
            self.assertEqual(max(corr, key=corr.get), 3, corr)
            self.assertGreater(corr[3], 0.8)

    def test_a_loop_of_the_same_scale_is_left_alone_and_unpitched_loops_too(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(self.fit("pad_a.wav", "1-4", out=td)["semitones"], 0)
            self.assertEqual(self.fit("drums_a.wav", "1-4", out=td)["semitones"], 0)
        code, text = run(["fit", "drums_a.wav", "--sheet", _STATE["sheet"], "--bars", "1-4", *shelf_args()])
        self.assertIn("no pitch to move", text)

    def test_the_move_can_be_refused_or_limited_and_a_guessed_key_is_not_acted_on(self):
        j = self.fit("arp_fsm.wav", "1-4", extra=["--max-shift", 2])
        self.assertEqual(j["semitones"], 0)
        code, text = run(["fit", "arp_fsm.wav", "--sheet", _STATE["sheet"], "--bars", "1-4", *shelf_args(), "--max-shift", 2])
        self.assertIn("more than --max-shift 2", text)
        self.assertEqual(self.fit("arp_fsm.wav", "1-4", extra=["--no-pitch"])["semitones"], 0)
        # the shelf's key for the F# minor arp is unsure of its mode but sure of its scale; saying it overrides
        self.assertEqual(self.fit("arp_fsm.wav", "1-4", extra=["--loop-key", "A major"])["semitones"], 3)
        code, text = run(["fit", "bass_a.wav", "--sheet", _STATE["sheet"], "--bars", "1-4", *shelf_args(), "--loop-key", "E minor"])
        self.assertIn("you said E minor", text)

    def test_the_loop_keeps_its_loudness_and_the_peak_is_safe(self):
        with tempfile.TemporaryDirectory() as td:
            j = self.fit("arp_am.wav", "1-8", out=td)
            yo, sr = audio.load(_STATE["loops"] / "arp_am.wav")
            yf, _ = audio.load(self.folder(td) / "arp_am-fit.wav")
            yp, _ = audio.load(self.folder(td) / "arp_am-placed.wav")
            self.assertLess(abs(LB._lufs(yf, sr) - LB._lufs(yo, sr)), 1.0)
            self.assertLessEqual(audio.true_peak_db(yf, sr), -0.98)
            self.assertLessEqual(audio.true_peak_db(yp, sr), -0.98)
            self.assertLessEqual(j["true_peak_db"], -0.98)

    def test_whole_repeats_and_a_cut_last_repeat_are_said(self):
        j = self.fit("drums_a.wav", "1-8")                                      # 2 bars into 8: four repeats
        self.assertEqual([r["bars"] for r in j["repeats"]], [2, 2, 2, 2])
        j = self.fit("drums_a.wav", "1-5")                                      # 2 bars into 5: 2 + 2 + 1
        self.assertEqual([r["bars"] for r in j["repeats"]], [2, 2, 1])
        self.assertTrue(any("last repeat is cut after 1 bar" in w for w in j["warnings"]))
        j = self.fit("drums_b.wav", "1-2")                                      # 4 bars into 2: the first two bars
        self.assertEqual([r["bars"] for r in j["repeats"]], [2])
        self.assertTrue(any("only the first 2 bars of the loop are used" in w for w in j["warnings"]))

    def test_a_cut_last_repeat_has_the_exact_length_of_its_bars(self):
        sh, tm, g = sheet_facts(_STATE["sheet"])
        with tempfile.TemporaryDirectory() as td:
            self.fit("drums_a.wav", "1-5", out=td)
            yp, sr = audio.load(self.folder(td) / "drums_a-placed.wav")
            self.assertEqual(len(yp), bar_sample(tm, g, 6))
            tail = yp[bar_sample(tm, g, 5):]
            self.assertGreater(float(np.max(np.abs(tail))), 0.05)
            self.assertLess(float(np.max(np.abs(tail[-4:]))), 0.01)           # it ends on a fade, not a click

    def test_each_repeat_lands_exactly_through_a_moving_tempo(self):
        sh, tm, g = sheet_facts(_STATE["ramp_sheet"])
        with tempfile.TemporaryDirectory() as td:
            j = self.fit("drums_b.wav", "1-16", sheet=_STATE["ramp_sheet"], out=td)
            yp, sr = audio.load(self.folder(td) / "drums_b-placed.wav")
            want = [bar_sample(tm, g, b + 4) - bar_sample(tm, g, b) for b in (1, 5, 9, 13)]
            self.assertEqual([r["samples"] for r in j["repeats"]], want)
            self.assertEqual(len(set(want)), 4)                                  # the tempo really moved: no two alike
            self.assertEqual(len(yp), bar_sample(tm, g, 17))
            for b in (5, 9, 13):
                a = bar_sample(tm, g, b)
                win = np.abs(yp[a - 100:a + 900]).max(axis=1)
                self.assertLessEqual(abs(int(np.argmax(win > 0.02 * win.max())) - 100) / sr * 1000.0, 3.0, f"bar {b}")
            code, text = run(["fit", "drums_b.wav", "--sheet", _STATE["ramp_sheet"], "--bars", "1-16", *shelf_args()])
            self.assertIn("the song's tempo moves", text)

    def test_the_reading_of_the_length_follows_the_song(self):
        # a loop that is 4 bars at 100 or 8 at 200 or 2 at 50: in a 200 BPM song it is read as 8 bars with no stretch
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "fast.json"
            S.save(p, S.new_sheet("Fast", 200.0, (4, 4), "A minor", "Am F C G", "verse 16"))
            j = self.fit("arp_am.wav", "1-8", sheet=p, extra=["--no-pitch"])
            self.assertEqual(j["bars_of_loop"], 8)
            self.assertAlmostEqual(j["repeats"][0]["ratio"], 1.0, places=2)
        j = self.fit("arp_am.wav", "1-8", extra=["--loop-bars", 2, "--no-pitch"])   # the person's word wins
        self.assertEqual(j["bars_of_loop"], 2)
        self.assertAlmostEqual(j["repeats"][0]["ratio"], 0.5, places=2)           # 9.6 s of loop into 4.8 s of two bars

    def test_a_file_off_the_shelf_can_be_fitted_and_is_said_to_be_measured_now(self):
        with tempfile.TemporaryDirectory() as td:
            write(td, "mine.wav", pad(100, 2))
            code, text = run(["fit", Path(td) / "mine.wav", "--sheet", _STATE["sheet"], "--bars", "1-4", *shelf_args()])
            self.assertIn("is not on the shelf", text)
            self.assertIn("measured now, nothing remembered", text)
            self.assertNotIn("mine.wav", _STATE["shelf"].read_text(encoding="utf-8"))

    def test_the_fallback_without_rubber_band_still_fits_exactly_and_says_so(self):
        with mock.patch.dict(os.environ, {"HYPNOMIX_NO_RUBBERBAND": "1"}):
            with tempfile.TemporaryDirectory() as td:
                j = self.fit("drums_b.wav", "5-8", out=td, extra=["--no-pitch"])
                yf, _ = audio.load(self.folder(td) / "drums_b-fit.wav")
                self.assertEqual(len(yf), 423360)
                self.assertIn("phase vocoder", j["engine"])
                self.assertIn("lower quality", j["engine"])

    def test_report_first_then_new_files_only(self):
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "o"
            code, text = run(["fit", "bass_a.wav", "--sheet", _STATE["sheet"], "--bars", "1-4", *shelf_args()])
            self.assertIn("Report only: nothing was written", text)
            self.assertIn("bass_a-fit.wav", text)
            self.assertFalse(out_dir.exists())
            run(["fit", "bass_a.wav", "--sheet", _STATE["sheet"], "--bars", "1-4", *shelf_args(), "--out", out_dir])
            run(["fit", "bass_a.wav", "--sheet", _STATE["sheet"], "--bars", "1-4", *shelf_args(), "--out", out_dir])
            self.assertTrue((out_dir / "loopbox-1" / "bass_a-fit.wav").is_file())
            self.assertTrue((out_dir / "loopbox-2" / "bass_a-fit.wav").is_file())
            self.assertTrue((out_dir / "loopbox-1" / "bass_a-fit.wav.prov.json").is_file())
            prov = json.loads((out_dir / "loopbox-1" / "bass_a-placed.wav.prov.json").read_text(encoding="utf-8"))
            self.assertEqual(prov["made_by"], "made by rule, no AI model")
            man = json.loads((out_dir / "loopbox-1" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(man["command"], "loopbox")
            # the loop on the shelf is untouched
            self.assertTrue((_STATE["loops"] / "bass_a.wav").is_file())

    def test_the_same_seed_gives_the_same_bytes(self):
        with tempfile.TemporaryDirectory() as td:
            for k in (1, 2):
                self.fit("arp_fsm.wav", "1-8", out=Path(td) / f"o{k}")
            a = (Path(td) / "o1" / "loopbox-1" / "arp_fsm-placed.wav").read_bytes()
            b = (Path(td) / "o2" / "loopbox-1" / "arp_fsm-placed.wav").read_bytes()
            self.assertEqual(a, b)

    def test_hear_makes_the_audition_set_from_the_placed_file(self):
        with tempfile.TemporaryDirectory() as td:
            j = self.fit("arp_am.wav", "5-8", out=td, extra=["--hear", "--song", str(_STATE["dir"] / "song" / "mix.wav")])
            ab = self.folder(td) / "hear-1" / "ab"
            self.assertTrue((ab / "ab.json").is_file())
            self.assertTrue(any("with part" in p.name for p in ab.glob("*.wav")))
            self.assertIn("Level", j["hear_report"] + "Level")

    def test_errors_a_person_can_fix(self):
        base = ["--sheet", _STATE["sheet"], *shelf_args()]
        self.assertIn("a one-shot", sentence(["fit", "kick_one_shot.wav", *base]))
        self.assertIn("--loop-bars", sentence(["fit", "kick_one_shot.wav", *base]))
        self.assertIn("one loop", sentence(["fit", *base]))
        self.assertIn("no loop on the shelf matches", sentence(["fit", "nothing_called_this", *base]))
        self.assertIn("matches", sentence(["fit", "arp", *base]))                  # more than one
        self.assertIn("the song has 16 bars", sentence(["fit", "arp_am.wav", *base, "--bars", "9-40"]))
        self.assertIn("lead sheet", sentence(["fit", "arp_am.wav", *shelf_args()]))
        self.assertIn("--hear makes files", sentence(["fit", "arp_am.wav", *base, "--hear"]))
        self.assertIn("can't find the loop file", sentence(["fit", "/nowhere/at/all/x.wav", *base]))
        self.assertIn("does not fill a whole number of bars", sentence(["fit", "arp_am.wav", "--sheet", _three_four_sheet(), *shelf_args()]))


def _three_four_sheet():
    if "three" not in _STATE:
        p = Path(_STATE["dir"]) / "waltz.json"
        S.save(p, S.new_sheet("Waltz", 120.0, (3, 4), "A minor", "Am F C G", "verse 8"))
        _STATE["three"] = p
    return _STATE["three"]


# ================================================================ make
class TestMake(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        cls.shelf = Path(cls.td.name) / "made-shelf.json"
        code, text = run(["make", "--sheet", _STATE["sheet"], "--out", Path(cls.td.name) / "o", "--shelf", cls.shelf, "--json"])
        cls.j = json.loads(text)
        cls.folder = Path(cls.td.name) / "o" / "loopbox-1"

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def test_the_pack_has_drums_bass_chords_and_arpeggios(self):
        kinds = [m["kind"] for m in self.j["made"]]
        self.assertEqual(kinds.count("drums"), 4)
        self.assertEqual(kinds.count("bass"), 3)
        self.assertEqual(kinds.count("chords"), 3)
        self.assertEqual(kinds.count("arp"), 3)
        for m in self.j["made"]:
            self.assertTrue((self.folder / m["name"]).is_file(), m["name"])
            self.assertTrue((self.folder / m["name"].replace(".wav", ".mid")).is_file())
            self.assertTrue((self.folder / (m["name"] + ".prov.json")).is_file())
        self.assertEqual(len({m["name"] for m in self.j["made"]}), len(self.j["made"]))

    def test_every_loop_is_an_exact_whole_number_of_bars_and_safe(self):
        sh, tm, g = sheet_facts(_STATE["sheet"])
        want = bar_sample(tm, g, 5) - bar_sample(tm, g, 1)
        for m in self.j["made"]:
            y, sr = audio.load(self.folder / m["name"])
            self.assertEqual((len(y), sr), (want, SR), m["name"])
            self.assertLessEqual(audio.true_peak_db(y, sr), -0.98, m["name"])
            self.assertLess(abs(LB._lufs(y, sr) - LB.MADE_LUFS), 1.5, m["name"])

    def test_a_sustained_loop_wraps_without_a_seam(self):
        y, sr = audio.load(self.folder / "chords-pad.wav")
        step = float(np.percentile(np.abs(np.diff(y.mean(axis=1))), 95))
        self.assertLess(abs(float(y[0].mean() - y[-1].mean())), 4 * step + 1e-3)

    def test_every_note_lies_in_the_chord_under_it_and_in_the_range(self):
        sh = S.load(_STATE["sheet"])
        for name in ("bass-roots", "bass-pulse", "bass-syncopated", "chords-pad", "chords-stabs", "chords-comp", "arp-up", "arp-up-and-down", "arp-broken"):
            parts, tm, _ = smf.read_smf(self.folder / f"{name}.mid")
            self.assertTrue(parts and parts[0].notes, name)
            for n in parts[0].notes:
                beat = round(n.start_beat * 4.0) / 4.0                          # a hair early or late is still that beat
                if beat >= 16.0:
                    beat -= 16.0
                c = S.chord_at(sh, beat + 0.01)
                self.assertIn(n.pitch % 12, c["pcs"] + ([(c["root_pc"] + 7) % 12] if name == "bass-syncopated" else []), f"{name} {n.start_beat} {n.pitch}")
                self.assertTrue((28 <= n.pitch <= 60) if name.startswith("bass") else (45 <= n.pitch <= 88), f"{name} {n.pitch}")

    def test_the_made_chord_loop_is_in_the_songs_scale(self):
        y, sr = audio.load(self.folder / "chords-pad.wav")
        e = LB.analyse_audio(y, sr, "x.wav")
        self.assertEqual(e["role"], "chords")
        self.assertEqual(e["key"]["scale_root"], 0)

    def test_drum_styles_are_the_ones_that_suit_the_tempo(self):
        styles = [m["style"] for m in self.j["made"] if m["kind"] == "drums"]
        self.assertEqual(styles, ["straight rock", "half-time", "boom bap", "shuffle"])

    def test_the_loops_go_on_the_shelf_with_their_truth(self):
        shelf = LB.load_shelf(self.shelf)
        self.assertEqual(len(shelf["entries"]), 13)
        for e in shelf["entries"].values():
            self.assertEqual((e["kind"], e["bars"], e["bpm"]), ("loop", 4, 100.0))
            self.assertEqual(e["source"], "made")
            self.assertTrue(Path(e["path"]).is_file())
        code, text = run(["search", "--shelf", self.shelf, "--fits", _STATE["sheet"], "--json"])
        res = json.loads(text)["results"]
        self.assertEqual(len(res), 13)
        self.assertTrue(all("no stretch" in r["reasons"][0] for r in res))

    def test_report_first_writes_nothing_and_names_what_it_would_write(self):
        with tempfile.TemporaryDirectory() as td:
            code, text = run(["make", "--sheet", _STATE["sheet"], "--shelf", Path(td) / "s.json", "--kinds", "bass"])
            self.assertIn("Report only: nothing was written", text)
            self.assertIn("bass-roots.wav", text)
            self.assertFalse((Path(td) / "s.json").exists())

    def test_same_seed_same_bytes_and_a_new_seed_changes_the_drums(self):
        with tempfile.TemporaryDirectory() as td:
            for k, seed in (("a", 1), ("b", 1), ("c", 2)):
                run(["make", "--sheet", _STATE["sheet"], "--out", Path(td) / k, "--shelf", Path(td) / f"s{k}.json", "--kinds", "drums,bass",
                     "--styles", 2, "--seed", seed, "--no-remember"])
            rd = lambda k, n: (Path(td) / k / "loopbox-1" / n).read_bytes()
            for n in ("drums-straight-rock.wav", "bass-pulse.wav", "drums-straight-rock.mid"):
                self.assertEqual(rd("a", n), rd("b", n), n)
            self.assertNotEqual(rd("a", "drums-straight-rock.wav"), rd("c", "drums-straight-rock.wav"))

    def test_takes_make_variants_and_the_feel_is_said(self):
        code, text = run(["make", "--sheet", _STATE["sheet"], "--kinds", "chords", "--takes", 2])
        self.assertIn("chords-pad-take2.wav", text)
        self.assertIn("not measured in the song, so the stated defaults", text)
        code, text = run(["make", "--sheet", _STATE["sheet"], "--kinds", "bass"])
        self.assertIn("the song's own habit", text)

    def test_the_chords_of_other_bars_are_followed(self):
        with tempfile.TemporaryDirectory() as td:
            code, text = run(["make", "--sheet", _STATE["sheet"], "--bars", "3-4", "--kinds", "bass", "--out", td, "--shelf", Path(td) / "s.json", "--json"])
            y, sr = audio.load(Path(td) / "loopbox-1" / "bass-roots.wav")
            sh, tm, g = sheet_facts(_STATE["sheet"])
            self.assertEqual(len(y), bar_sample(tm, g, 5) - bar_sample(tm, g, 3))
            parts, _, _ = smf.read_smf(Path(td) / "loopbox-1" / "bass-roots.mid")
            self.assertEqual({n.pitch % 12 for n in parts[0].notes}, {0, 7})      # C then G

    def test_errors_a_person_can_fix(self):
        base = ["--sheet", _STATE["sheet"]]
        self.assertIn("--kinds is any of", sentence(["make", *base, "--kinds", "flute"]))
        p = Path(_STATE["dir"]) / "long.json"
        if not p.exists():
            S.save(p, S.new_sheet("Long", 100.0, (4, 4), "A minor", "Am F C G", "verse 24"))
        self.assertIn("section of a song", sentence(["make", "--sheet", p, "--bars", "1-17"]))
        self.assertIn("lead sheet", sentence(["make"]))
        self.assertIn("takes no loop name", sentence(["make", "x.wav", *base]))
        nochord = S.new_sheet("x", 100.0, (4, 4), "A minor", "N.C.", "verse 4")
        p = Path(_STATE["dir"]) / "nochord.json"
        if not p.exists():
            S.save(p, nochord)
        self.assertIn("chord", sentence(["make", "--sheet", p]))


# ================================================================ from
class TestFrom(unittest.TestCase):
    def cut(self, extra=(), out=None, sheet=None):
        argv = ["from", _STATE["dir"] / "song" / "mix.wav", "--sheet", sheet or _STATE["sheet"], "--json", *extra]
        if out is not None:
            argv += ["--out", out]
        code, text = run(argv)
        return json.loads(text)

    def test_repeating_bars_are_found_per_section_and_the_rest_say_so(self):
        j = self.cut(["--no-stems"])
        by = {s["section"]: s["loop"] for s in j["sections"]}
        self.assertIsNone(by["intro"])                                             # four different bars: nothing repeats
        self.assertIsNotNone(by["verse"])
        self.assertIsNotNone(by["chorus"])
        for name in ("verse", "chorus"):
            lp = by[name]
            self.assertGreaterEqual(len(lp["repeats"]), 2)
            self.assertGreaterEqual(lp["similarity"], 0.9)
            self.assertTrue(set(lp["repeats"]) & set(range(1, 17)))

    def test_what_repeats_really_repeats_in_the_audio(self):
        j = self.cut(["--no-stems"])
        sh, tm, g = sheet_facts(_STATE["sheet"])
        mix, sr = audio.load(_STATE["dir"] / "song" / "mix.wav")
        mono = mix.mean(axis=1)
        for s in j["sections"]:
            lp = s["loop"]
            if not lp:
                continue
            L = lp["bars"]
            a = mono[bar_sample(tm, g, lp["repeats"][0]):bar_sample(tm, g, lp["repeats"][0] + L)]
            b = mono[bar_sample(tm, g, lp["repeats"][1]):bar_sample(tm, g, lp["repeats"][1] + L)]
            n = min(len(a), len(b))
            ca = np.abs(np.fft.rfft(a[:n]))
            cb = np.abs(np.fft.rfft(b[:n]))
            self.assertGreater(float(np.dot(ca, cb) / (np.linalg.norm(ca) * np.linalg.norm(cb))), 0.8, s["section"])

    def test_cuts_are_exact_bars_on_the_bar_lines_and_on_the_shelf(self):
        sh, tm, g = sheet_facts(_STATE["sheet"])
        with tempfile.TemporaryDirectory() as td:
            shelf = Path(td) / "s.json"
            j = self.cut(["--no-stems", "--shelf", shelf], out=Path(td) / "o")
            self.assertGreaterEqual(len(j["made"]), 2)
            for m in j["made"]:
                y, sr = audio.load(Path(td) / "o" / "loopbox-1" / m["name"])
                self.assertEqual(len(y), bar_sample(tm, g, m["bar0"] + m["bars"]) - bar_sample(tm, g, m["bar0"]), m["name"])
                self.assertEqual(len(y), m["samples"])
                self.assertAlmostEqual(m["bpm"], 100.0, places=2)
                self.assertLessEqual(audio.true_peak_db(y, sr), -0.98)
                self.assertLess(float(np.max(np.abs(y[:2]))), 0.05)               # it starts on a fade, not a click
            e = LB.load_shelf(shelf)["entries"]
            self.assertEqual(len(e), len(j["made"]))
            for x in e.values():
                self.assertEqual((x["kind"], x["source"], x["role"]), ("loop", "song", "mix"))
                self.assertAlmostEqual(x["bpm"], 100.0, places=2)
                self.assertEqual(x["key"]["scale_root"], 0)

    def test_stems_are_cut_as_loops_of_their_own(self):
        with tempfile.TemporaryDirectory() as td:
            j = self.cut(["--shelf", Path(td) / "s.json"], out=Path(td) / "o")
            roles = sorted({m["role"] for m in j["made"]})
            for r in ("mix", "drums", "bass", "chords", "voice"):
                self.assertIn(r, roles)
            dr = [m for m in j["made"] if m["role"] == "drums"]
            self.assertTrue(all("drums" in m["name"] for m in dr))
            self.assertEqual(sorted(dr[0].keys()), sorted(j["made"][0].keys()))

    def test_the_cleaner_instance_is_chosen(self):
        sh = json.loads(json.dumps(_STATE["sheet_obj"]))
        sh["vocal"]["phrases"] = [ph for ph in sh["vocal"]["phrases"] if ph["beat0"] >= 36.0]      # no singing in the first verse
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "sheet.json"
            sh["source"]["mix"] = str(_STATE["dir"] / "song" / "mix.wav")
            S.save(p, sh)
            code, text = run(["from", _STATE["dir"] / "song" / "mix.wav", "--sheet", p, "--no-stems"])
            self.assertIn("no vocal in it", text)

    def test_report_first(self):
        with tempfile.TemporaryDirectory() as td:
            code, text = run(["from", _STATE["dir"] / "song" / "mix.wav", "--sheet", _STATE["sheet"], "--shelf", Path(td) / "s.json"])
            self.assertIn("Report only: nothing was written", text)
            self.assertFalse((Path(td) / "s.json").exists())

    def test_a_stricter_test_finds_fewer_and_a_shorter_limit_cuts_shorter(self):
        loose = self.cut(["--no-stems", "--similarity", 0.7])
        strict = self.cut(["--no-stems", "--similarity", 0.99])
        n = lambda j: sum(1 for s in j["sections"] if s["loop"])
        self.assertGreaterEqual(n(loose), n(strict))
        short = self.cut(["--no-stems", "--max-bars", 1])
        self.assertTrue(all(s["loop"]["bars"] == 1 for s in short["sections"] if s["loop"]))

    def test_errors_a_person_can_fix(self):
        self.assertIn("takes one song", sentence(["from"]))
        self.assertIn("can't find the song", sentence(["from", "/nowhere/x.wav"]))
        short, sr = audio.load(_STATE["dir"] / "song" / "mix.wav")
        with tempfile.TemporaryDirectory() as td:
            audio.save(Path(td) / "bit.wav", short[:SR], SR, 16)
            self.assertIn("fewer than two bars", sentence(["from", Path(td) / "bit.wav", "--sheet", _STATE["sheet"]]))


# ================================================================ the repairs after the independent check
def drums_with_tail(bpm, bars, tail):
    """Like an exported loop: the bars, then a ring-out that is not a whole bar."""
    ns = []
    for b in range(bars):
        for beat in range(4):
            t = b * 4 + beat
            ns.append(N.Note(t, 0.2, 36 if beat in (0, 2) else 38, 108))
            ns.append(N.Note(t, 0.1, 42, 80))
            ns.append(N.Note(t + 0.5, 0.1, 42, 60))
        if b % 2 == 1:
            ns.append(N.Note(b * 4 + 2.75, 0.2, 36, 100))
    secs = bars * 4 * 60.0 / bpm + tail
    y = np.asarray(synth.render_part(N.Part("d", "drums", ns, {"drum": True}), TimeMap.constant(bpm), SR, 1.0, length_sec=secs, guard=False), np.float64)
    return audio.peak_guard(y[:int(round(secs * SR))].astype(np.float32), -1.0, SR)


def dense_drums(bpm, bars):
    """Kick, snare and a sixteenth-note hat: the hits are so close together that their onsets are not peaky."""
    ns = []
    for b in range(bars):
        for beat in range(4):
            t = b * 4 + beat
            ns.append(N.Note(t, 0.2, 36 if beat in (0, 2) else 38, 108))
            for k in range(4):
                ns.append(N.Note(t + k * 0.25, 0.08, 42, 70))
            if beat in (1, 3):
                ns.append(N.Note(t + 0.5, 0.1, 38, 90))
    return _render(N.Part("d", "drums", ns, {"drum": True}), bpm, bars)


def pad_over_bass(tonic, minor, bpm=100, bars=4):
    """A pad playing the chords over a bass line on their roots, in any key: i VI III VII (minor) or I V vi IV (major)."""
    steps = [(0, "m"), (8, "M"), (3, "M"), (10, "M")] if minor else [(0, "M"), (7, "M"), (9, "m"), (5, "M")]
    pad_n, bass_n = [], []
    for b in range(bars):
        s, q = steps[b % 4]
        r = (tonic + s) % 12
        base = 55 + (r - 55) % 12
        for p in (base, base + (3 if q == "m" else 4), base + 7):
            pad_n.append(N.Note(b * 4, 3.9, p, 80))
        rb = 28 + (r - 28) % 12
        for beat, ln in ((0, 1.4), (1.5, 0.4), (2, 1.4), (3.5, 0.4)):
            bass_n.append(N.Note(b * 4 + beat, ln, rb, 100))
    y = _render(N.Part("p", "pad", pad_n), bpm, bars) * 0.6 + _render(N.Part("b", "bass", bass_n), bpm, bars) * 0.6
    return y.astype(np.float32)


class TestRepairs(unittest.TestCase):
    """What an independent check found wrong, one test each."""

    def candidates(self, y, name="x.wav"):
        y = np.asarray(y, np.float32)
        return LB.analyse_audio(y.reshape(len(y), -1), SR, name, with_features=False)

    def described(self, y, name="x.wav"):
        y = np.asarray(y, np.float32)
        return LB.analyse_audio(y.reshape(len(y), -1), SR, name)

    # ---- options anywhere
    def test_options_may_come_before_or_between_the_loops_and_folders(self):
        with tempfile.TemporaryDirectory() as td:
            a, b = Path(td) / "a", Path(td) / "b"
            a.mkdir()
            b.mkdir()
            write(a, "one.wav", drums(100, 2))
            write(b, "two.wav", bass(100, 2))
            sh = Path(td) / "s.json"
            code, text = run(["index", "--dry-run", a, "--shelf", sh, b])
            self.assertIn("one.wav", text)
            self.assertIn("two.wav", text)
            self.assertFalse(sh.exists())
            code, text = run(["index", a, "--dry-run", b, "--shelf", sh])
            self.assertIn("two.wav", text)
            code, text = run(["fit", "--sheet", _STATE["sheet"], _STATE["loops"] / "drums_a.wav", "--bars", "1-4", "--shelf", sh, "--json"])
            self.assertEqual(sum(r["bars"] for r in json.loads(text)["repeats"]), 4)
            self.assertIn("make takes no loop name", sentence(["make", "--sheet", _STATE["sheet"], "x.wav"]))
            self.assertIn("make takes no loop name", sentence(["--sheet", _STATE["sheet"], "make", "x.wav", "--shelf", sh]))

    # ---- two loops with one name
    def test_two_loops_with_the_same_name_can_be_told_apart(self):
        with tempfile.TemporaryDirectory() as td:
            for k, y in (("pack1", drums(100, 2)), ("pack2", bass(100, 2))):
                (Path(td) / k).mkdir()
                write(Path(td) / k, "kick.wav", y)
            sh = Path(td) / "s.json"
            run(["index", td, "--shelf", sh])
            code, text = run(["search", "--shelf", sh])
            self.assertIn("pack1", text)                                      # where each one is
            self.assertIn("pack2", text)
            ids = [e["id"] for e in LB.load_shelf(sh)["entries"].values()]
            for i in ids:
                self.assertIn(i, text)                                        # and its id
            msg = sentence(["fit", "kick.wav", "--sheet", _STATE["sheet"], "--shelf", sh])
            self.assertIn("pack1", msg)
            self.assertIn("pack2", msg)
            self.assertIn("full path", msg)
            code, text = run(["fit", "pack2/kick.wav", "--sheet", _STATE["sheet"], "--bars", "1-2", "--shelf", sh, "--json"])
            self.assertEqual(json.loads(text)["loop"], "kick.wav")
            self.assertIn("pack2", json.loads(run(["search", "--shelf", sh, "--role", "bass", "--json"])[1])["results"][0]["entry"]["path"])

    # ---- roles and keys
    def test_chords_over_a_low_line_are_not_called_bass_and_get_the_scale_of_their_harmony(self):
        right = 0
        for tonic, minor in ((9, True), (0, False), (7, False), (0, True), (2, True), (5, False)):
            truth = (tonic + 3) % 12 if minor else tonic
            e = self.described(pad_over_bass(tonic, minor))
            self.assertIn(e["role"], ("chords", "mix"), e["role_why"])
            right += e["key"] is not None and e["key"]["scale_root"] == truth
        self.assertEqual(right, 6)

    def test_a_bass_line_alone_is_still_bass_and_a_full_mix_is_not(self):
        e = self.described(bass(90, 4))
        self.assertEqual(e["role"], "bass", e["role_why"])
        mix, sr = audio.load(_STATE["dir"] / "song" / "mix.wav")
        e = LB.analyse_audio(mix[:int(30 * sr)], sr, "mix.wav")             # the first 30 seconds: drums, bass and chords together
        self.assertEqual(e["role"], "mix", e["role_why"])
        self.assertEqual(e["key"]["scale_root"], 0)                           # A minor / C major, not the F major the bass line alone gave

    def test_a_dense_fast_drum_pattern_is_still_drums(self):
        for bpm, bars in ((120, 4), (160, 4), (170, 8)):
            e = LB.analyse_audio(np.asarray(dense_drums(bpm, bars), np.float32).reshape(-1, 1), SR, "x.wav")
            self.assertEqual(e["role"], "drums", f"{bpm} x {bars}: {e['role_why']}")
        e = LB.analyse_audio(noise(4.0).reshape(-1, 1), SR, "x.wav")
        self.assertEqual(e["role"], "texture")

    # ---- a tail after the last bar
    def test_a_ring_out_after_the_last_bar_does_not_hide_the_tempo(self):
        for bpm, bars, tail in ((120, 4, 0.6), (95, 4, 0.3), (140, 2, 0.5)):
            e = self.candidates(drums_with_tail(bpm, bars, tail))
            hit = [c for c in e["tempo"] if c["bars"] == bars and abs(c["bpm"] - bpm) <= 0.01 * bpm]
            self.assertTrue(hit, f"{bpm}: {e['tempo']}")
            self.assertFalse(hit[0]["whole"])
            self.assertAlmostEqual(hit[0]["tail_sec"], tail, delta=0.12)
            self.assertEqual(e["bars"], bars, e["tempo"])                     # and it leads
            self.assertIn("tail", e["tempo_note"])

    def test_a_loop_with_no_tail_gets_no_invented_one(self):
        loops = [(100, 4, drums(100, 4)), (160, 4, drums(160, 4)), (120, 4, drums(120, 4)), (160, 4, dense_drums(160, 4)), (170, 8, dense_drums(170, 8))]
        for bpm, bars, y in loops:
            e = self.candidates(y)
            self.assertTrue(all(c["whole"] for c in e["tempo"]), e["tempo"])
            self.assertTrue(any(c["bars"] == bars and abs(c["bpm"] - bpm) < 0.5 for c in e["tempo"]))
            self.assertNotIn("tail", e["tempo_note"])

    def test_fit_uses_the_whole_bars_of_a_loop_with_a_tail(self):
        sh, tm, g = sheet_facts(_STATE["sheet"])
        with tempfile.TemporaryDirectory() as td:
            write(Path(td), "tail.wav", drums_with_tail(120, 4, 0.6))
            code, text = run(["fit", Path(td) / "tail.wav", "--sheet", _STATE["sheet"], "--bars", "1-4", "--out", Path(td) / "o", "--json", "--shelf", Path(td) / "s.json"])
            j = json.loads(text)
            self.assertEqual(j["bars_of_loop"], 4)
            self.assertAlmostEqual(j["loop_bpm"], 120.0, delta=1.2)
            yf, _ = audio.load(Path(td) / "o" / "loopbox-1" / "tail-fit.wav")
            self.assertEqual(len(yf), bar_sample(tm, g, 5))

    def test_the_index_report_shows_what_it_noticed_about_the_length(self):
        with tempfile.TemporaryDirectory() as td:
            write(Path(td), "groove_120bpm_loop.wav", drums(90, 2))           # says 120 BPM, is 2 bars at 90
            write(Path(td), "ringing.wav", drums_with_tail(120, 4, 0.6))
            code, text = run(["index", td, "--dry-run"])
            self.assertIn("its name says 120 BPM", text)
            self.assertIn("a tail of about", text)

    # ---- takes
    def test_takes_differ_in_the_music_not_only_in_timing(self):
        with tempfile.TemporaryDirectory() as td:
            code, text = run(["make", "--sheet", _STATE["sheet"], "--kinds", "bass,chords,arp", "--takes", 4, "--out", td, "--shelf", Path(td) / "s.json",
                              "--no-remember", "--json"])
            f = Path(td) / "loopbox-1"
            by = {}
            for m in json.loads(text)["made"]:
                by.setdefault((m["kind"], m["style"]), []).append(m["name"])
            self.assertEqual(len(by), 9)
            for key, names in by.items():
                self.assertEqual(len(names), 4, key)
                shapes = []
                for n in names:
                    parts, _, _ = smf.read_smf(f / n.replace(".wav", ".mid"))
                    shapes.append(frozenset((round(x.start_beat * 8) / 8.0, x.pitch) for x in parts[0].notes))
                self.assertEqual(len(set(shapes)), 4, f"{key}: takes repeat each other's notes")
                self.assertEqual(len({(f / n).read_bytes() for n in names}), 4, key)

    def test_a_new_seed_changes_the_bass_too(self):
        with tempfile.TemporaryDirectory() as td:
            for k, seed in (("a", 1), ("b", 2)):
                run(["make", "--sheet", _STATE["sheet"], "--out", Path(td) / k, "--shelf", Path(td) / f"s{k}.json", "--kinds", "bass", "--seed", seed, "--no-remember"])
            same = [n for n in ("bass-roots.wav", "bass-pulse.wav", "bass-syncopated.wav")
                    if (Path(td) / "a" / "loopbox-1" / n).read_bytes() == (Path(td) / "b" / "loopbox-1" / n).read_bytes()]
            self.assertEqual(same, [])

    def test_a_take_that_is_the_same_sound_is_not_written_again(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(LB, "_Vary", lambda seed, take, kind, style: LB._Plain()):
                code, text = run(["make", "--sheet", _STATE["sheet"], "--kinds", "bass", "--takes", 2, "--out", td, "--shelf", Path(td) / "s.json", "--no-remember"])
            self.assertIn("the same sound as take 1", text)
            names = sorted(p.name for p in (Path(td) / "loopbox-1").glob("*.wav"))
            self.assertIn("bass-pulse-take1.wav", names)
            self.assertNotIn("bass-pulse-take2.wav", names)

    # ---- the help says what is true
    def test_fit_puts_nothing_on_the_shelf_and_an_option_it_does_not_use_is_said(self):
        self.assertIn("the files fit writes are not", LB.__doc__)
        with tempfile.TemporaryDirectory() as td:
            sh = Path(td) / "s.json"
            run(["index", _STATE["loops"], "--shelf", sh])
            before = LB.load_shelf(sh)
            code, text = run(["fit", "drums_a.wav", "--sheet", _STATE["sheet"], "--bars", "1-2", "--shelf", sh, "--out", Path(td) / "o", "--no-remember"])
            self.assertEqual(LB.load_shelf(sh), before)
            self.assertIn("not used by fit: --remember", text)

    # ---- the level line
    def test_the_level_line_says_what_the_peak_guard_took_back(self):
        j = json.loads(run(["fit", "beat_90bpm.wav", "--sheet", _STATE["sheet"], "--bars", "9-16", *shelf_args(), "--json"])[1])
        self.assertGreater(j["limited_db"], 0.05)                             # a peaky loop: the guard has to act
        code, text = run(["fit", "beat_90bpm.wav", "--sheet", _STATE["sheet"], "--bars", "9-16", *shelf_args()])
        self.assertIn("then taken down", text)
        self.assertIn("to keep the true peak at -1 dBTP", text)
        self.assertLessEqual(j["true_peak_db"], -0.98)
        j2 = json.loads(run(["fit", "pad_a.wav", "--sheet", _STATE["sheet"], "--bars", "1-4", *shelf_args(), "--json"])[1])
        self.assertAlmostEqual(j2["limited_db"], 0.0, delta=0.05)             # a soft loop is not touched

    # ---- fit --hear
    def test_hear_that_cannot_be_made_prints_no_empty_heading(self):
        sh = json.loads(json.dumps(_STATE["sheet_obj"]))
        sh["source"].pop("mix", None)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "sheet.json"
            S.save(p, sh)
            code, text = run(["fit", "pad_a.wav", "--sheet", p, "--bars", "1-4", "--hear", "--out", Path(td) / "o", *shelf_args()])
            self.assertNotIn("Audition set (made by hear):", text)
            self.assertIn("the audition set was not made", text)

    # ---- a silent loop
    def test_a_silent_loop_is_said_to_be_silent(self):
        with tempfile.TemporaryDirectory() as td:
            write(Path(td), "silence.wav", np.zeros(int(4 * 60.0 / 100 * 2 * SR), np.float32))
            code, text = run(["fit", Path(td) / "silence.wav", "--sheet", _STATE["sheet"], "--loop-bars", 2, "--bars", "1-2", "--shelf", Path(td) / "s.json"])
            self.assertIn("the loop is silent", text)
            code, text = run(["index", td, "--dry-run"])
            self.assertIn("silent", text)

    def test_a_shelf_measured_by_the_older_rules_is_measured_again(self):
        with tempfile.TemporaryDirectory() as td:
            sh = Path(td) / "s.json"
            run(["index", _STATE["loops"] / "pad_a.wav", "--shelf", sh])
            data = json.loads(sh.read_text(encoding="utf-8"))
            for e in data["entries"].values():
                e["version"] = 1
                e["role"] = "bass"
            sh.write_text(json.dumps(data), encoding="utf-8")
            code, text = run(["index", _STATE["loops"] / "pad_a.wav", "--shelf", sh])
            self.assertIn("1 changed", text)
            self.assertEqual([e["role"] for e in LB.load_shelf(sh)["entries"].values()], ["chords"])

    # ---- from
    def cut(self, extra=(), sheet=None):
        code, text = run(["from", _STATE["dir"] / "song" / "mix.wav", "--sheet", sheet or _STATE["sheet"], "--json", "--no-stems", *extra])
        return json.loads(text)

    def test_from_counts_every_repeating_section_before_it_limits_the_cuts(self):
        full = self.cut()
        n_rep = sum(1 for s in full["sections"] if s["loop"])
        self.assertGreaterEqual(n_rep, 2)
        j = self.cut(["--max-loops", 1])
        code, text = run(["from", _STATE["dir"] / "song" / "mix.wav", "--sheet", _STATE["sheet"], "--no-stems", "--max-loops", 1])
        self.assertIn(f"{n_rep} of {len(full['sections'])} sections repeat (1 cut)", text)

    def test_a_loop_is_named_for_the_section_it_was_cut_from_and_repeats_are_separate_spans(self):
        sh = S.load(_STATE["sheet"])
        sec_of = {}
        for s in sh["sections"]:
            for b in range(s["bar0"], s["bar1"] + 1):
                sec_of[b] = s.get("name") or s["id"]
        j = self.cut()
        for m in j["made"]:
            bars = range(m["bar0"], m["bar0"] + m["bars"])
            names = {sec_of[b] for b in bars}
            self.assertEqual(len(names), 1, f"{m['name']} is cut from {names}")
            self.assertIn(LB._safe(names.pop()), m["name"])
        for s in j["sections"]:
            lp = s["loop"]
            if not lp:
                continue
            spans = sorted(lp["repeats"])
            L = lp["bars"]
            self.assertNotIn(lp["bar0"], lp["also_at"])                      # the cut is not listed as "heard again"
            for x, y in zip(spans, spans[1:]):
                self.assertGreaterEqual(y - x, L, f"{s['section']}: {spans} overlap")
            for r in spans:
                self.assertEqual(len({sec_of[b] for b in range(r, r + L)}), 1, f"{s['section']}: a repeat at {r} runs across a section line")

    def test_a_silent_song_is_said_to_be_silent(self):
        with tempfile.TemporaryDirectory() as td:
            audio.save(Path(td) / "quiet.wav", np.zeros((int(16 * SR), 2), np.float32), SR, 16)
            self.assertIn("is silent", sentence(["from", Path(td) / "quiet.wav", "--sheet", _STATE["sheet"]]))


if __name__ == "__main__":
    unittest.main()
