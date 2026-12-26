"""hypnomix recipe: ready-made chains of Workshop tools, checked on the shared synthetic song.

What is checked, by measurement and never by ear: every recipe's settings exist and are in range for the tool they name; every
recipe runs end to end on the fixture and gives finite, non-silent audio at or under -1 dBTP with the lengths the tools say; the plan
writes nothing; --set, --bars, --fit and --takes do what they say; the same seed gives the same bytes; a tool that cannot be loaded
stops the chain with one sentence and keeps the steps before it; and no recipe text names a product, a brand or a person.
"""
import contextlib
import hashlib
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import create_fixtures as F                                     # noqa: E402

from hypnomix.create import CreateError, audio, recipe as RC, sheet as S      # noqa: E402

REPO = Path(__file__).resolve().parents[1]
# what each kind of input is, in the fixture
INPUT_FOR = {"vocal": "vocal", "instrument": "pad", "drums": "drums", "any": "mix", "none": None}
SPECIAL_INPUT = {"glitch-percussion": "hat"}
# words no committed file may contain (kept as hashes so that this file does not name them either)
RESERVED = {"05f6c4b37d877d9c", "06178141c7c854bb", "062aea7bfd4fd621", "0894a3078e28963f", "098d1b876c5414ea", "139b09b78a6fb505",
            "1483ab74cb304d58", "16a48fe214f6ad46", "1cb1f387c32f7e84", "239aec50c94b6ea3", "2b78da3dc866654e", "37e1d3b955938bd1",
            "394a5cef5a611481", "3d29c96745b25965", "3fba4e6a50adcfbf", "436f604f3bb414c1", "437f2731120e99a8", "445ca6eb84d257e5",
            "49afa9af52654750", "635f6faa80eccaf4", "63cc98599f0a945b", "705d0099fc649383", "762797e24b69307c", "7d3c6b8d51ac8ec7",
            "7fe01e5bce7b57dc", "80537d65d479a2f9", "89f79efa5862e742", "9c6174eaaf2e76a1", "9f45aa99ad9ab5c8", "a067c68e292e2935",
            "a8adf040d5380e11", "bac24813f291d574", "bb2bd7ca4a327f84", "bc31050d72dc7334", "c3d6865cf5f00f2e", "c5a3ad6fce04065b",
            "d4f781faaca288ec", "e3944bff25de79a0", "e4c6b4e7d9217657", "eb81ba5ff779ca24", "ecee035522c9dcf1", "f1168003106c8e9a",
            "f2f61d3e2eab2d3e", "f43c7b93298a0053", "f473cc50b8627e2f", "fc8db96bab2a414d"}

_STATE = {}


def setUpModule():
    td = tempfile.TemporaryDirectory()
    root = Path(td.name)
    song = F.song(bars=8, bpm=120.0, form="intro 2, verse 4, chorus 2")
    fix = root / "fix"
    paths = song.write_wavs(fix)
    sheet_path = fix / "sheet.json"
    S.save(sheet_path, song.sheet)
    _STATE.update(td=td, root=root, song=song, fix=fix, paths=paths, sheet=sheet_path, runs={})


def tearDownModule():
    _STATE["td"].cleanup()


def cli(*argv):
    """Run `hypnomix recipe ...`: (exit message or None, stdout)."""
    buf = io.StringIO()
    msg = None
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        try:
            RC.main(list(map(str, argv)))
        except SystemExit as e:
            msg = str(e) if e.code not in (None, 0) else None
    return msg, buf.getvalue()


def recipe_args(name, extra=(), give_input=None):
    """The command line for a recipe on the fixture: its input is given when the recipe needs one (or `give_input` names a stem)."""
    inp = RC.load_recipes()[name]["input"]
    stem = give_input or ((SPECIAL_INPUT.get(name, INPUT_FOR[inp["kind"]])) if inp["required"] else None)
    args = [name]
    if stem:
        args.append(_STATE["paths"][stem])
    return args + ["--sheet", _STATE["sheet"]] + list(extra)


def run_once(name, tag="main", extra=(), give_input=None):
    """Run a recipe once into a fresh folder and keep the result for every test that needs it."""
    key = (name, tag)
    if key not in _STATE["runs"]:
        out = _STATE["root"] / f"out-{name}-{tag}"
        msg, text = cli(*recipe_args(name, extra, give_input), "--out", out, "--json")
        _STATE["runs"][key] = (msg, json.loads(text) if text.strip().startswith("{") else text, out)
    return _STATE["runs"][key]


def read(path):
    y, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return y, sr


class DataTest(unittest.TestCase):
    def test_every_recipe_is_sound_against_the_tools_own_tables(self):
        """Each recipe's settings exist in its tool's PARAMS, are in range, name a real preset, and every knob and bars entry names a step."""
        self.assertEqual(RC.check_all(), [])

    def test_there_are_at_least_twelve_and_they_cover_the_brief(self):
        recs = RC.load_recipes()
        self.assertGreaterEqual(len(recs), 12)
        for want in ("carrier-choir", "wall-of-doubles", "chopped-hook", "worn-loop", "kick-drone", "dark-pad", "glitch-percussion",
                     "swell-into-chorus", "ghost-voice", "keys-bed", "stutter-intro", "five-step-loop", "seven-step-loop"):
            self.assertIn(want, recs)

    def test_check_recipe_catches_a_wrong_setting_a_bad_range_a_bad_preset_and_an_unknown_tool(self):
        good = json.loads(json.dumps(RC.load_recipes()["carrier-choir"]))
        self.assertEqual(RC.check_recipe("carrier-choir", good), [])
        for mutate, word in (
                (lambda r: r["steps"][0]["params"].update(nope=1), "nope"),
                (lambda r: r["steps"][0]["params"].update(voices=99), "above"),
                (lambda r: r["steps"][0].update(preset="no-such-preset"), "preset"),
                (lambda r: r["steps"][1].update(tool="no-such-tool"), "not one a recipe can use"),
                (lambda r: r["steps"][1].update(id="choir"), "twice"),
                (lambda r: r["knobs"].append(["choir.nope", "x"]), "knob"),
                (lambda r: r.update(desc=""), "desc"),
                (lambda r: r["steps"][0].update(note=""), "note")):
            bad = json.loads(json.dumps(good))
            mutate(bad)
            probs = RC.check_recipe("carrier-choir", bad)
            self.assertTrue(any(word in p for p in probs), (word, probs))
        self.assertTrue(RC.check_recipe("Bad Name", good))

    def test_every_step_names_what_it_does_and_every_input_says_what_it_wants(self):
        for name, rec in RC.load_recipes().items():
            self.assertIn(rec["input"]["kind"], RC.INPUT_KINDS, name)
            self.assertGreater(len(rec["desc"]), 60, name)
            for st in rec["steps"]:
                self.assertGreater(len(st["note"]), 10, (name, st["id"]))

    def test_no_text_names_a_product_a_brand_a_person_or_a_path_on_this_computer(self):
        texts = {"recipes.json": RC.DATA.read_text(encoding="utf-8"), "recipe.py": Path(RC.__file__).read_text(encoding="utf-8"),
                 "this test": Path(__file__).read_text(encoding="utf-8")}
        art = REPO / "hypnomix" / "app" / "wiki" / "articles" / "30-recipe.html"
        if art.exists():
            texts["the article"] = art.read_text(encoding="utf-8")
        for where, text in texts.items():
            words = re.findall(r"[a-z0-9]+", text.lower())
            grams = set(words) | {a + b for a, b in zip(words, words[1:])}
            hit = [w for w in grams if hashlib.sha256(w.encode()).hexdigest()[:16] in RESERVED]
            self.assertEqual(hit, [], f"{where} names something reserved")
            for bad in ("/Us" + "ers/", "/pri" + "vate/", "/tm" + "p/", "/Vol" + "umes/"):
                self.assertNotIn(bad, text, f"{where} holds a path from this computer")

    def test_the_check_command(self):
        msg, text = cli("check")
        self.assertIsNone(msg)
        self.assertIn(f"{len(RC.load_recipes())} recipes checked", text)
        with mock.patch.object(RC, "check_all", return_value=["carrier-choir: step choir: voices 99 is above 16, used 16"]):
            msg, text = cli("check")
        self.assertIn("1 problem", msg or "")
        self.assertIn("voices 99", text)

    def test_a_recipe_whose_own_number_is_out_of_range_is_refused_when_planned(self):
        recs = json.loads(json.dumps(RC.load_recipes()))
        recs["carrier-choir"]["steps"][0]["params"]["voices"] = 99
        with mock.patch.dict(RC._DATA, {str(RC.DATA): recs}):
            with self.assertRaises(CreateError) as cm:
                RC.make_plan("carrier-choir")
        self.assertIn("out of range in step choir", cm.exception.message)
        msg, _ = cli(*recipe_args("carrier-choir"), "--set", "choir.voices=99")          # a person's own number is clipped and said
        self.assertIsNone(msg)

    def test_damaged_data_is_one_sentence(self):
        td = Path(tempfile.mkdtemp())
        try:
            bad = td / "recipes.json"
            bad.write_text("{not json", encoding="utf-8")
            with self.assertRaises(CreateError) as cm:
                RC.load_recipes(bad)
            self.assertIn("recipes.json", cm.exception.message)
        finally:
            shutil.rmtree(td)


class ListAndPlanTest(unittest.TestCase):
    def test_list_names_every_recipe_with_what_to_give_it(self):
        msg, text = cli("list")
        self.assertIsNone(msg)
        for name in RC.load_recipes():
            self.assertIn(name, text)
        self.assertIn("gives it:", text)
        self.assertIn("steps:", text)

    def test_list_json(self):
        msg, text = cli("list", "--json")
        data = json.loads(text)
        self.assertEqual([d["name"] for d in data], list(RC.load_recipes()))
        self.assertTrue(all(d["steps"] and d["input"]["kind"] for d in data))

    def test_the_command_is_registered_and_its_help_is_the_docstring(self):
        from hypnomix import cli as C
        self.assertEqual(C.COMMANDS["recipe"][0], "hypnomix.create.recipe")
        self.assertIn("WHAT A RECIPE IS", RC.__doc__)
        self.assertIn("NEVER", RC.__doc__)

    def test_the_plan_prints_tools_settings_and_files_and_writes_nothing(self):
        out = _STATE["root"] / "plan-only"                 # never given to the command: a plan has no --out
        before = sorted(p.name for p in _STATE["fix"].iterdir())
        msg, text = cli(*recipe_args("carrier-choir"))
        self.assertIsNone(msg)
        for want in ("Chain:", "choir (stack)", "hall (reverb)", "voices 5", "Knobs worth trying", "Report only: nothing was written",
                     "carrier-choir-take1.wav", "no single right answer"):
            self.assertIn(want, text)
        self.assertFalse(out.exists())
        self.assertEqual(sorted(p.name for p in _STATE["fix"].iterdir()), before)

    def test_a_plan_with_no_song_shows_the_steps(self):
        msg, text = cli("kick-drone")
        self.assertIsNone(msg)
        self.assertIn("pulse", text)
        self.assertIn("drone_follow chords", text)
        msg, text = cli("show", "ghost-voice")
        self.assertIsNone(msg)
        self.assertIn("hook (part)", text)
        self.assertIn("reads the input file itself", text)

    def test_json_plan(self):
        msg, text = cli(*recipe_args("worn-loop"), "--json")
        d = json.loads(text)
        self.assertEqual(d["recipe"], "worn-loop")
        self.assertFalse(d["run"])
        self.assertEqual([s["id"] for s in d["plan"]], ["print", "wear"])
        self.assertTrue(d["report_only"])

    def test_plain_sentences_for_mistakes(self):
        cases = [(["no-such-recipe"], "no recipe called"), ([], "say `list`, `check`"), (["list", "x"], "takes nothing"),
                 (["carrier-choir", "a.wav", "b.wav"], "one too many"), (["show"], "which recipe")]
        for argv, word in cases:
            msg, _ = cli(*argv)
            self.assertIn(word, msg or "", argv)
        msg, _ = cli("carrier-choir", _STATE["paths"]["vocal"])
        self.assertIn("lead sheet", msg or "")                                     # a plan for a file needs the sheet
        msg, _ = cli("carrier-choir", _STATE["root"] / "missing.wav", "--sheet", _STATE["sheet"])
        self.assertIn("no such file", msg or "")
        msg, _ = cli("carrier-choir", "--sheet", _STATE["sheet"], "--out", _STATE["root"] / "x")
        self.assertIn("needs an input file", msg or "")
        self.assertFalse((_STATE["root"] / "x").exists())

    def test_set_overrides_and_every_way_it_can_be_wrong(self):
        base = recipe_args("carrier-choir")
        msg, text = cli(*base, "--set", "choir.voices=7", "--set", "hall.decay=9", "--set", "hall.preset=big-hall")
        self.assertIsNone(msg)
        self.assertIn("voices 7  (you set)", text)
        self.assertIn("decay 9  (you set)", text)
        self.assertIn("starting point big-hall", text)
        msg, text = cli(*base, "--set", "reverb.mix=0.1")                          # the tool's name works when only one step uses it
        self.assertIn("mix 0.1  (you set)", text)
        for bad, word in (("choir", "STEP.SETTING=VALUE"), ("nothere.voices=3", "no step"), ("choir.nope=3", "no setting"),
                          ("hall.preset=nope", "no preset"), ("choir.tones=nope", "must be one of")):
            msg, _ = cli(*base, "--set", bad)
            self.assertIn(word, msg or "", bad)
        msg, text = cli(*base, "--set", "choir.voices=99")                        # out of range: clipped and said, not ignored
        self.assertIsNone(msg)
        self.assertIn("above", text)
        msg, _ = cli(*recipe_args("worn-loop"), "--set", "degrade.amount=0.5")     # two steps use degrade: name the step
        self.assertIn("name the step", msg or "")

    def test_bars(self):
        base = recipe_args("chopped-hook")
        msg, text = cli(*base, "--bars", "5-8")
        self.assertIsNone(msg)
        self.assertIn("bars 5-8  (from --bars)", text)
        self.assertIn("at_bar 5", text)                                           # a place step keeps the song's clock
        msg, text = cli(*recipe_args("worn-loop"), "--bars", "3-4")
        self.assertIn("protect 1-2,5-8", text)                                     # worn-loop keeps the other bars clean
        msg, _ = cli(*recipe_args("carrier-choir"), "--bars", "1-2")
        self.assertIn("whole song", msg or "")
        msg, _ = cli(*base, "--bars", "5-40")
        self.assertIn("8 bars", msg or "")
        msg, _ = cli(*base, "--bars", "x")
        self.assertIn("can't read", msg or "")
        msg, _ = cli(*base, "--bars", "2,5")
        self.assertIn("one run of bars", msg or "")

    def test_a_tool_that_cannot_be_loaded_is_named_in_the_plan_not_a_crash(self):
        with mock.patch.dict(RC._MODS, {"reverb": (None, "hypnomix.create.reverb can't be loaded (ImportError: test)")}):
            msg, text = cli(*recipe_args("carrier-choir"))
        self.assertIsNone(msg)
        self.assertIn("NOT AVAILABLE here", text)
        self.assertIn("step 2 (hall) needs reverb", text)


class EveryRecipeTest(unittest.TestCase):
    """Each recipe, run once on the fixture: a result that is finite, not silent, at or under -1 dBTP, with the lengths the steps say."""

    def check(self, name):
        msg, d, out = run_once(name)
        self.assertIsNone(msg, f"{name}: {msg}")
        folder = out / "recipe-1"
        plan = json.loads((folder / "take1-plan.json").read_text(encoding="utf-8"))
        self.assertIsNone(plan["stopped"])
        res = d["results"][0]
        final = folder / res["file"]
        self.assertTrue(final.is_file())
        y, sr = read(final)
        info = sf.info(str(final))
        self.assertEqual(info.frames, res["measured"]["samples"])
        self.assertEqual(info.frames, plan["steps"][-1]["measured"]["samples"])        # the result is the last step's audio, whole
        self.assertTrue(np.isfinite(y).all(), name)
        self.assertGreater(float(np.abs(y).max()), 1e-4, f"{name} is silent")
        self.assertLessEqual(audio.true_peak_db(y, sr), -1.0 + 0.06, name)
        self.assertEqual(y.shape[1], 2)
        # every step's file exists, was measured, and is safe; a step's own folder holds what the tool wrote
        prev_n = None
        for st, spec in zip(plan["steps"], d["plan"]):
            self.assertTrue((folder / st["folder"]).is_dir(), (name, st["id"]))
            if st["audio"]:
                m = st["measured"]
                self.assertTrue(m["finite"] and not m["silent"], (name, st["id"]))
                self.assertLessEqual(m["true_peak_db"], -1.0 + 0.06, (name, st["id"]))
                path = folder / st["folder"] / st["audio"]
                self.assertTrue(path.is_file(), path)
                self.assertEqual(sf.info(str(path)).frames, m["samples"])
                tool = spec["tool"]
                if prev_n is not None and tool in ("stack", "degrade", "granulate", "reverb", "echo"):
                    # a tool that keeps the length keeps it exactly; reverb and echo only add a tail
                    if tool in ("reverb", "echo"):
                        self.assertGreaterEqual(m["samples"], prev_n, (name, st["id"]))
                    else:
                        self.assertEqual(m["samples"], prev_n, (name, st["id"]))
                prev_n = m["samples"]
            self.assertTrue((folder / f"take1-step{plan['steps'].index(st) + 1}-{st['id']}.txt").is_file())
        # provenance beside every file the recipe itself wrote, and a manifest
        self.assertTrue((folder / (res["file"] + ".prov.json")).is_file())
        man = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(man["command"], "recipe")
        self.assertEqual(man["takes"][0]["files"][-1]["kind"], "json")
        return folder, plan, y, sr

    def test_carrier_choir(self):
        folder, plan, y, sr = self.check("carrier-choir")
        self.assertEqual([s["tool"] for s in plan["steps"]], ["stack", "reverb"])
        self.assertGreater(len(y), len(read(_STATE["paths"]["vocal"])[0]))              # the hall's tail makes it longer

    def test_wall_of_doubles(self):
        self.check("wall-of-doubles")

    def test_chopped_hook(self):
        self.check("chopped-hook")

    def test_worn_loop(self):
        folder, plan, y, sr = self.check("worn-loop")
        self.assertEqual(len(y), len(read(_STATE["paths"]["mix"])[0]))                  # worn but exactly as long as it was

    def test_kick_drone(self):
        folder, plan, y, sr = self.check("kick-drone")
        self.assertEqual([s["tool"] for s in plan["steps"]], ["pulse", "reverb"])

    def test_dark_pad(self):
        folder, plan, y, sr = self.check("dark-pad")
        self.assertEqual(len(y), len(read(_STATE["paths"]["pad"])[0]))

    def test_glitch_percussion(self):
        self.check("glitch-percussion")

    def test_swell_into_chorus(self):
        folder, plan, y, sr = self.check("swell-into-chorus")
        self.assertEqual(len(y), len(read(_STATE["paths"]["mix"])[0]))
        chorus = next(s for s in _STATE["song"].sheet["sections"] if s["name"] == "chorus")["bar0"]
        t_chorus = _STATE["song"].sheet["bars"][chorus - 1]["t0"]
        env = np.abs(y).max(axis=1)
        live = np.nonzero(env > 1e-4)[0]
        self.assertGreater(len(live), sr)                                                # there is a swell
        self.assertLess(abs(live[-1] / sr - t_chorus), 0.04)                              # and it stops on the chorus downbeat
        self.assertLess(float(env[int((t_chorus + 0.1) * sr):].max()), 1e-6)             # nothing after it
        faint = np.nonzero(env > 1e-6)[0]
        self.assertGreater(faint[0] / sr, t_chorus - 12.0)                               # it starts a few seconds before, not at the top
        self.assertLess(float(env[:int(faint[0])].max(initial=0.0)), 1e-6)                # and nothing comes before it

    def test_ghost_voice(self):
        folder, plan, y, sr = self.check("ghost-voice")
        self.assertEqual([s["tool"] for s in plan["steps"]], ["part", "sampler", "reverb", "match"])
        self.assertTrue((folder / plan["steps"][0]["folder"] / plan["steps"][0]["midi"]).is_file())

    def test_keys_bed(self):
        folder, plan, y, sr = self.check("keys-bed")
        self.assertEqual([s["tool"] for s in plan["steps"]], ["part", "degrade", "reverb"])

    def test_stutter_intro(self):
        folder, plan, y, sr = self.check("stutter-intro")
        tm, sheet = _STATE["song"].timemap, _STATE["song"].sheet
        a, z = audio.bars_to_samples(tm, 1, 2, sr, len(sheet["bars"]))
        self.assertEqual(len(y), z - a)                                                  # exactly bars 1 and 2

    def test_five_step_loop(self):
        folder, plan, y, sr = self.check("five-step-loop")
        self.assertEqual(plan["steps"][0]["settings"]["cycle"], 5)

    def test_seven_step_loop(self):
        folder, plan, y, sr = self.check("seven-step-loop")
        self.assertEqual(plan["steps"][0]["settings"]["cycle"], 7)

    def test_tape_stop_fills(self):
        self.check("tape-stop-fills")

    def test_last_word_echo(self):
        self.check("last-word-echo")

    def test_slow_bloom(self):
        self.check("slow-bloom")

    def test_the_tests_above_cover_every_recipe(self):
        for name in RC.load_recipes():
            self.assertTrue(hasattr(EveryRecipeTest, "test_" + name.replace("-", "_")), f"no test runs {name}")

    def test_nothing_is_written_over_and_the_inputs_are_untouched(self):
        name = "five-step-loop"
        msg, d, out = run_once(name)
        self.assertEqual(len(list(out.iterdir())), 1)
        before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (_STATE["paths"]["drums"], _STATE["sheet"])}
        out2 = _STATE["root"] / "twice"
        for _ in range(2):                                                               # the same --out twice: a new folder each time
            msg, _ = cli(*recipe_args(name), "--out", out2)
            self.assertIsNone(msg)
        self.assertEqual(sorted(p.name for p in out2.iterdir()), ["recipe-1", "recipe-2"])
        after = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in before}
        self.assertEqual(before, after)

    def test_every_file_written_has_a_prov_file_and_says_no_model(self):
        msg, d, out = run_once("kick-drone")
        files = [p for p in (out / "recipe-1").rglob("*") if p.is_file() and not p.name.endswith(".prov.json") and p.name != "manifest.json"]
        self.assertGreater(len(files), 4)
        for f in files:
            prov = f.with_name(f.name + ".prov.json")
            self.assertTrue(prov.is_file(), f.name)
            self.assertIn("no AI model", json.loads(prov.read_text(encoding="utf-8"))["made_by"])


class DeterminismAndOptionsTest(unittest.TestCase):
    def test_same_seed_same_bytes(self):
        for name in ("kick-drone", "five-step-loop", "swell-into-chorus", "last-word-echo"):
            _, d, out = run_once(name)
            msg, d2, out2 = run_once(name, "again")
            self.assertIsNone(msg)
            a = (out / "recipe-1" / d["results"][0]["file"]).read_bytes()
            b = (out2 / "recipe-1" / d2["results"][0]["file"]).read_bytes()
            self.assertEqual(hashlib.sha256(a).hexdigest(), hashlib.sha256(b).hexdigest(), name)

    def test_same_seed_same_plan_report_and_manifest_files(self):
        """Not only the audio: the plan, every step's report and the manifest hold nothing that changes between two runs (no seconds taken,
        no folder of this computer). The day may change: the two runs can lie on both sides of midnight."""
        def undated(f):
            return re.sub(rb"\d{4}-\d\d-\d\d", b"DAY", f.read_bytes())
        for name in ("kick-drone", "five-step-loop", "swell-into-chorus", "last-word-echo"):
            _, d, out = run_once(name)
            _, d2, out2 = run_once(name, "again")
            a, b = out / "recipe-1", out2 / "recipe-1"
            for f in sorted(a.glob("take1-*.json")) + sorted(a.glob("take1-step*.txt")) + [a / "manifest.json"]:
                self.assertEqual(undated(f), undated(b / f.name), (name, f.name))
            for f in a.glob("take1-step*.txt"):
                self.assertNotIn(str(out), f.read_text(encoding="utf-8"), (name, f.name))
            self.assertNotIn("seconds_taken", (a / "take1-plan.json").read_text(encoding="utf-8"))

    def test_a_different_seed_gives_a_different_result_where_the_tools_use_chance(self):
        _, d, out = run_once("five-step-loop")
        msg, d2, out2 = run_once("five-step-loop", "seed2", ("--seed", "2"))
        self.assertIsNone(msg)
        a = (out / "recipe-1" / d["results"][0]["file"]).read_bytes()
        b = (out2 / "recipe-1" / d2["results"][0]["file"]).read_bytes()
        self.assertNotEqual(hashlib.sha256(a).hexdigest(), hashlib.sha256(b).hexdigest())

    def test_takes(self):
        msg, d, out = run_once("stutter-intro", "takes", ("--takes", "2"))
        self.assertIsNone(msg)
        self.assertEqual([r["take"] for r in d["results"]], [1, 2])
        folder = out / "recipe-1"
        t1, t2 = (folder / r["file"] for r in d["results"])
        self.assertNotEqual(t1.read_bytes(), t2.read_bytes())
        _, d1, out1 = run_once("stutter-intro")
        self.assertEqual(t1.read_bytes(), (out1 / "recipe-1" / d1["results"][0]["file"]).read_bytes())        # take 1 is --seed itself
        self.assertEqual(json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["takes_requested"], 2)

    def test_set_changes_the_step_that_ran(self):
        msg, d, out = run_once("five-step-loop", "seven", ("--set", "cycle.cycle=7"))
        self.assertIsNone(msg)
        plan = json.loads((out / "recipe-1" / "take1-plan.json").read_text(encoding="utf-8"))
        self.assertEqual(plan["steps"][0]["settings"]["cycle"], "7")
        _, d0, out0 = run_once("five-step-loop")
        self.assertNotEqual((out / "recipe-1" / d["results"][0]["file"]).read_bytes(),
                            (out0 / "recipe-1" / d0["results"][0]["file"]).read_bytes())

    def test_fit_source_cuts_the_tail_to_the_inputs_length_with_a_fade(self):
        msg, d, out = run_once("last-word-echo", "fit", ("--fit", "source"))
        self.assertIsNone(msg)
        y, sr = read(out / "recipe-1" / d["results"][0]["file"])
        self.assertEqual(len(y), len(read(_STATE["paths"]["vocal"])[0]))
        self.assertLess(float(np.abs(y[-8:]).max()), 0.02)                                # the last samples are faded out
        _, d0, out0 = run_once("last-word-echo")
        self.assertGreater(d0["results"][0]["measured"]["samples"], len(y))

    def test_bars_run_keeps_the_song_clock(self):
        msg, d, out = run_once("chopped-hook", "bars", ("--bars", "5-8"))
        self.assertIsNone(msg)
        folder = out / "recipe-1"
        plan = json.loads((folder / "take1-plan.json").read_text(encoding="utf-8"))
        self.assertEqual([s["tool"] for s in plan["steps"]], ["chop", "place", "echo"])
        place = plan["steps"][1]
        lead = int(round(_STATE["song"].sheet["bars"][4]["t0"] * 44100))
        y, sr = read(folder / place["folder"] / place["audio"])
        self.assertTrue(np.all(y[:lead - 1] == 0))                                        # silence up to bar 5
        self.assertGreater(float(np.abs(y[lead:]).max()), 1e-3)
        self.assertEqual(len(y), lead + plan["steps"][0]["measured"]["samples"])

    def test_worn_loop_bars_keep_the_other_bars_clean(self):
        msg, d, out = run_once("worn-loop", "bars", ("--bars", "3-4"))
        self.assertIsNone(msg)
        y, sr = read(out / "recipe-1" / d["results"][0]["file"])
        src, _ = read(_STATE["paths"]["mix"])
        tm, n = _STATE["song"].timemap, _STATE["song"].bars
        a, z = audio.bars_to_samples(tm, 1, 1, sr, n)                                       # well inside the protected bar 1
        self.assertLess(float(np.abs(y[a + 2000:z - 2000] - src[a + 2000:z - 2000]).max()), 1e-4)
        a, z = audio.bars_to_samples(tm, 3, 4, sr, n)
        self.assertGreater(float(np.abs(y[a:z] - src[a:z]).max()), 1e-3)                    # and worn inside bars 3-4

    def test_lock_is_not_used_and_says_so(self):
        msg, d, out = run_once("five-step-loop", "lock", ("--lock", "3"))
        self.assertIsNotNone(msg)                                            # one plain sentence from the shared parser, exit 1
        self.assertIn("takes no --lock", msg)
        self.assertIn("bars to keep from an earlier take", msg)

    def test_a_missing_tool_stops_the_chain_with_one_sentence_and_keeps_what_was_made(self):
        out = _STATE["root"] / "stopped"
        with mock.patch.dict(RC._MODS, {"reverb": (None, "hypnomix.create.reverb can't be loaded (ImportError: test)")}):
            msg, text = cli(*recipe_args("wall-of-doubles"), "--out", out)
        self.assertIn("reverb", msg or "")
        self.assertIn("not available", msg or "")
        folder = out / "recipe-1"
        self.assertTrue((folder / "take1-step1-wall").is_dir())
        self.assertTrue(list((folder / "take1-step1-wall").rglob("*-stack.wav")))              # step 1 was kept
        self.assertFalse(list(folder.glob("*-take1.wav")))                                      # no result: the chain did not finish
        plan = json.loads((folder / "take1-plan.json").read_text(encoding="utf-8"))
        self.assertIn("reverb", plan["stopped"])
        self.assertIn("The chain stopped", text)

    def test_a_step_that_raises_stops_the_chain_in_one_sentence(self):
        out = _STATE["root"] / "raised"
        stack, _ = RC.tool_module("stack")
        with mock.patch.object(stack, "main", side_effect=RuntimeError("boom")):
            msg, text = cli(*recipe_args("wall-of-doubles"), "--out", out)
        self.assertIn("boom", msg or "")
        self.assertIn("step 1", msg or "")


class RepairTest(unittest.TestCase):
    """What an independent check found, each one pinned: the swell builds, the ghost voice is level with its input, the tools' own notes
    reach the screen, the plan refuses what the run would refuse, and silence in is said once."""

    def test_the_swell_builds_into_the_chorus_and_a_flat_one_does_not(self):
        def build(d, out):
            y, sr = read(out / "recipe-1" / d["results"][0]["file"])
            t_chorus = _STATE["song"].sheet["bars"][next(s for s in _STATE["song"].sheet["sections"]
                                                         if s["name"] == "chorus")["bar0"] - 1]["t0"]
            env = np.abs(y).max(axis=1)
            a = int(np.nonzero(env > 1e-6)[0][0])
            z = int(round(t_chorus * sr))
            q = (z - a) // 4
            rms = lambda x: float(np.sqrt(np.mean(x.astype(np.float64) ** 2)))          # noqa: E731
            return rms(y[z - q:z]) / max(rms(y[a:a + q]), 1e-12)
        msg, d, out = run_once("swell-into-chorus")
        self.assertIsNone(msg)
        ratio = build(d, out)
        self.assertGreater(ratio, 3.0, "the last quarter of the swell must be clearly louder than the first")
        msg, d, out = run_once("swell-into-chorus", "flat", ("--set", "swell.build_db=0"))
        self.assertIsNone(msg)
        self.assertGreater(ratio, 2.0 * build(d, out))

    def test_the_ghost_voice_is_as_loud_as_the_note_it_was_made_from(self):
        msg, d, out = run_once("ghost-voice")
        self.assertIsNone(msg)
        plan = json.loads((out / "recipe-1" / "take1-plan.json").read_text(encoding="utf-8"))
        self.assertEqual(plan["steps"][-1]["tool"], "match")
        want = RC.measure(*read(_STATE["paths"]["vocal"]))["lufs"]
        got = d["results"][0]["measured"]["lufs"]
        self.assertLess(abs(got - want), 1.5, (got, want))
        self.assertLessEqual(d["results"][0]["measured"]["true_peak_db"], -1.0 + 0.06)
        self.assertFalse(any("quieter than the input" in w for w in d["warnings"]))

    def match(self, source, offset=0.0, max_gain=36.0, gain_db=-30.0):
        ctx = RC.Ctx(S.load(_STATE["sheet"]), _STATE["sheet"], _STATE["paths"]["vocal"], 1, 1, "2026-01-01", False)
        y, sr = read(_STATE["paths"][source])
        d = Path(tempfile.mkdtemp(dir=_STATE["root"]))
        quiet = d / "quiet.wav"
        audio.save(quiet, (y * 10 ** (gain_db / 20.0)).astype(np.float32), sr)
        prev = RC.Out(RC.Step({"id": "x", "tool": "match", "params": {}, "note": "x"}), 1, None)
        prev.audio = quiet
        from hypnomix.create import params as P
        vals = P.from_dict({"offset_db": offset, "max_gain_db": max_gain}, RC.LOCAL_PARAMS["match"], None, None)
        step = RC.Step({"id": "level", "tool": "match", "params": {}, "note": "x"})
        out = RC.LOCAL_RUN["match"](ctx, step, 1, vals, d, prev)
        y2, sr2 = read(out.audio)
        return out, y2, sr2, ctx.reference_lufs()

    def test_the_match_step_sets_the_loudness_keeps_the_length_and_holds_the_ceiling(self):
        out, y, sr, ref = self.match("pad")
        self.assertLess(abs(RC.measure(y, sr)["lufs"] - ref), 0.3)
        self.assertEqual(len(y), len(read(_STATE["paths"]["pad"])[0]))
        out, y, sr, ref = self.match("pad", offset=-6.0)
        self.assertLess(abs(RC.measure(y, sr)["lufs"] - (ref - 6.0)), 0.3)
        out, y, sr, ref = self.match("pad", max_gain=3.0)                          # limited: and it says so
        self.assertTrue(any("over the 3 dB allowed" in n for n in out.notes), out.notes)
        self.assertLess(RC.measure(y, sr)["lufs"], ref - 20.0)
        out, y, sr, ref = self.match("mix", offset=12.0, gain_db=-12.0)           # a loud one: the peak is held, said
        self.assertLessEqual(audio.true_peak_db(y, sr), -1.0 + 0.06)
        self.assertTrue(any("turned down" in n for n in out.notes), out.notes)

    def test_the_tools_own_notes_are_read_from_their_reports(self):
        text = ("hypnomix sampler: x.wav\nNote: the clip has no steady pitch, so it plays from middle C: give --root to say what note it is\n"
                "Part: 14 notes\n  root = (default)\nNotes:\n  - rests in take 1: no room (in 8 places)\n  - second line\nWrote 2 files\n")
        step = RC.Step({"id": "ghost", "tool": "sampler", "params": {}, "note": "x"})
        got = RC.tool_notes(text, step, RC.tables("sampler")[0])
        self.assertEqual(got, ["the clip has no steady pitch, so it plays from middle C: give --set ghost.root=... to say what note it is",
                               "rests in take 1: no room (in 8 places)", "second line"])
        self.assertEqual(RC.tool_notes("nothing to say\n", step, {}), [])

    def test_a_note_a_tool_makes_is_said_on_the_screen_with_the_step_and_how_to_change_it(self):
        msg, d, out = run_once("ghost-voice", "unpitched", give_input="drums")        # a drum stem has no steady pitch
        self.assertIsNone(msg)
        self.assertTrue(any("step 2 (ghost)" in w and "--set ghost.root" in w for w in d["warnings"]), d["warnings"])
        self.assertIn("ghost.root", " ".join(k[0] for k in RC.load_recipes()["ghost-voice"]["knobs"]))
        plan = json.loads((out / "recipe-1" / "take1-plan.json").read_text(encoding="utf-8"))
        self.assertTrue(any("steady pitch" in n for n in plan["steps"][1]["notes"]))

    def test_the_plan_refuses_a_text_setting_the_run_would_refuse(self):
        cases = [("chopped-hook", "throw.time=1/7", "note value"), ("chopped-hook", "throw.time=banana", "can't read"),
                 ("ghost-voice", "ghost.root=H9", "can't read"), ("worn-loop", "wear.protect=abc", "--protect"),
                 ("chopped-hook", "chop.bars=2-99", "8 bars"), ("slow-bloom", "bloom.grain_note=1/0", "can't read"),
                 ("kick-drone", "pulse.hold=banana", "--hold")]
        for name, setting, word in cases:
            msg, text = cli(*recipe_args(name), "--set", setting)                        # no --out: a plan, and it still says no
            self.assertIn(word, msg or "", (setting, msg))
            self.assertIn("step", msg or "", setting)
        msg, _ = cli(*recipe_args("chopped-hook"), "--set", "throw.time=350ms")           # what the tool reads is accepted
        self.assertIsNone(msg)
        msg, _ = cli(*recipe_args("ghost-voice"), "--set", "ghost.root=A3")
        self.assertIsNone(msg)
        self.assertFalse((_STATE["root"] / "refused").exists())
        msg, _ = cli(*recipe_args("chopped-hook"), "--set", "throw.time=1/7", "--out", _STATE["root"] / "refused")
        self.assertIn("note value", msg or "")
        self.assertFalse((_STATE["root"] / "refused").exists())                          # refused before a single step was made

    def test_check_recipe_reads_the_text_settings_too(self):
        good = json.loads(json.dumps(RC.load_recipes()["chopped-hook"]))
        good["steps"][1]["params"]["time"] = "1/7"
        self.assertTrue(any("note value" in p for p in RC.check_recipe("chopped-hook", good)))

    def test_a_cycle_recipe_cannot_be_turned_into_no_cycle(self):
        for name, ok in (("five-step-loop", "5"), ("seven-step-loop", "7")):
            for bad in ("0", "1"):
                msg, _ = cli(*recipe_args(name), "--set", "cycle.cycle=" + bad)
                self.assertIn("cycle", msg or "", (name, bad))
                self.assertIn("2 to 13", msg or "")
            msg, _ = cli(*recipe_args(name), "--set", "cycle.cycle=" + ok)
            self.assertIsNone(msg)
        bad = json.loads(json.dumps(RC.load_recipes()["five-step-loop"]))
        bad["needs"] = [["nothere.cycle", 2, 13, "x"]]
        self.assertTrue(any("needs entry" in p for p in RC.check_recipe("five-step-loop", bad)))

    def test_silence_in_is_said_once_before_anything_is_made(self):
        silent = _STATE["root"] / "silent-in.wav"
        audio.save(silent, np.zeros((44100 * 3, 2), np.float32), 44100)
        for name in ("worn-loop", "last-word-echo", "carrier-choir", "swell-into-chorus"):
            out = _STATE["root"] / f"silent-out-{name}"
            msg, _ = cli(name, silent, "--sheet", _STATE["sheet"], "--out", out)
            self.assertIn("silent", msg or "", name)
            self.assertIn("nothing in it to work on", msg or "", name)
            self.assertFalse(out.exists(), name)
        msg, _ = cli("worn-loop", silent, "--sheet", _STATE["sheet"])                     # the plan says it too
        self.assertIn("silent", msg or "")


class LocalStepsTest(unittest.TestCase):
    """The steps made inside this module (place, swell), on their own."""

    def ctx(self):
        sheet = S.load(_STATE["sheet"])
        return RC.Ctx(sheet, _STATE["sheet"], None, 1, 1, "2026-01-01", False), sheet

    def run_local(self, tool, ctx, prev=None, **kw):
        from hypnomix.create import params as P
        d = Path(tempfile.mkdtemp(dir=_STATE["root"]))
        step = RC.Step({"id": tool, "tool": tool, "params": kw, "note": "x"})
        return RC.LOCAL_RUN[tool](ctx, step, 1, P.from_dict(kw, RC.LOCAL_PARAMS[tool], None, None), d, prev)

    def test_place_puts_exact_silence_in_front(self):
        ctx, sheet = self.ctx()
        prev = RC.Out(RC.Step({"id": "x", "tool": "place", "params": {"at_bar": 1}, "note": "x"}), 1, None)
        prev.audio = _STATE["paths"]["kick"]
        out = self.run_local("place", ctx, prev, at_bar=4)
        y, sr = read(out.audio)
        lead = int(round(sheet["bars"][3]["t0"] * sr))
        self.assertTrue(np.all(y[:lead] == 0))
        self.assertEqual(len(y), lead + len(read(_STATE["paths"]["kick"])[0]))
        with self.assertRaises(RC.StepError):
            self.run_local("place", ctx, prev, at_bar=50)

    def test_swell_needs_a_chorus_and_says_so(self):
        ctx, sheet = self.ctx()
        for s in sheet["sections"]:
            s["name"], s["chorus_like"], s["energy"] = "verse", False, 0.5                 # no chorus, all sections equal
        prev = RC.Out(RC.Step({"id": "x", "tool": "swell", "params": {}, "note": "x"}), 1, None)
        prev.audio = _STATE["paths"]["pad"]
        out = self.run_local("swell", ctx, prev, which="sections")                         # every section after the first
        self.assertTrue(out.audio.is_file())
        sheet["sections"] = sheet["sections"][:1]
        with self.assertRaises(RC.StepError) as cm:
            self.run_local("swell", ctx, prev)
        self.assertIn("to swell into", str(cm.exception))

    def test_a_silent_source_gives_no_swell(self):
        ctx, sheet = self.ctx()
        silent = _STATE["root"] / "silent.wav"
        audio.save(silent, np.zeros((len(read(_STATE["paths"]["pad"])[0]), 2), np.float32), 44100)
        prev = RC.Out(RC.Step({"id": "x", "tool": "swell", "params": {}, "note": "x"}), 1, None)
        prev.audio = silent
        with self.assertRaises(RC.StepError) as cm:
            self.run_local("swell", ctx, prev)
        self.assertIn("silent", str(cm.exception))


class PulseTest(unittest.TestCase):
    def test_the_drone_only_speaks_in_the_moments_after_a_kick(self):
        msg, d, out = run_once("kick-drone")
        self.assertIsNone(msg)
        folder = out / "recipe-1"
        plan = json.loads((folder / "take1-plan.json").read_text(encoding="utf-8"))
        step = plan["steps"][0]
        self.assertEqual(step["tool"], "pulse")
        y, sr = read(folder / step["folder"] / step["audio"])
        n = int(round(_STATE["song"].timemap.sec(_STATE["song"].bars * 4.0) * sr))
        self.assertEqual(len(y), n)                                                       # the drone is as long as the song
        sheet = S.load(_STATE["sheet"])
        tm = _STATE["song"].timemap
        kicks = [float(tm.sec(h["beat"])) + h["offset_ms"] / 1000.0 for h in S.hits(sheet, "kick")]
        self.assertGreater(len(kicks), 4)
        loud = np.nonzero(np.abs(y).max(axis=1) > 1e-3)[0] / float(sr)
        self.assertGreater(len(loud), sr // 10)
        for t in loud[::50]:
            self.assertTrue(any(k - 0.005 <= t <= k + 0.8 for k in kicks), t)               # hold + release + the edge of the pulse
        self.assertLess(float(np.abs(y[:int((kicks[0] - 0.05) * sr)]).max()), 1e-3)         # nothing before the first kick

    def test_a_given_sound_is_gated_instead_of_a_made_drone(self):
        msg, d, out = run_once("kick-drone", "pad", give_input="pad")
        self.assertIsNone(msg)
        folder = out / "recipe-1"
        step = json.loads((folder / "take1-plan.json").read_text(encoding="utf-8"))["steps"][0]
        y, sr = read(folder / step["folder"] / step["audio"])
        self.assertEqual(len(y), len(read(_STATE["paths"]["pad"])[0]))                     # as long as the pad it gated
        self.assertIn("pad-pulse-take1.wav", step["audio"])
        msg2, text = cli("kick-drone", _STATE["paths"]["pad"], "--sheet", _STATE["sheet"])
        self.assertIsNone(msg2)
        self.assertIn("works on the input file if you give one", text)
        self.assertIn("Input: pad.wav", text)


class WikiTest(unittest.TestCase):
    def test_the_article_exists_names_the_command_and_every_recipe(self):
        art = REPO / "hypnomix" / "app" / "wiki" / "articles" / "30-recipe.html"
        self.assertTrue(art.is_file())
        text = art.read_text(encoding="utf-8")
        self.assertIn("<code>recipe</code>", text)
        self.assertIn("group: Workshop", text)
        for name in RC.load_recipes():
            self.assertIn(name, text, f"the article does not mention {name}")


if __name__ == "__main__":
    unittest.main()
