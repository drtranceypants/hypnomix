"""Synth patch IPC (hypnomix/app/daw_synth_ipc.py) and its Studio drawer (hypnomix/app/daw/js/synth_patch_agent.js).

The patch is the contract between HypnoDAW and an agent: these tests pin its validation (NaN, Inf, booleans, unknown
keys and oversized payloads refused; numbers clamped), the before -> after audit trail of a delta, the saved-patch bank's
confinement to HOME/patches (traversal, drive letters, backslashes, symbolic links and Windows device names refused;
built-in patches never deleted), the route handlers, and the drawer's API, A/B toggle and XSS-safe rendering in Node.js.
No sound is made anywhere here.
"""
import copy
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw_synth_ipc as S
from hypnomix.core import paths
from tests import _timeouts

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "hypnomix" / "app" / "daw" / "js" / "synth_patch_agent.js"
CSS = ROOT / "hypnomix" / "app" / "daw" / "css" / "synth_patch_agent.css"
PY = ROOT / "hypnomix" / "app" / "daw_synth_ipc.py"
NODE = shutil.which("node")


def _raises(test, fn, *args, **kwargs):
    with test.assertRaises(S.PatchError) as cm:
        fn(*args, **kwargs)
    return cm.exception


# ------------------------------------------------------------------------------------------------------------ schema
class ValidatePatch(unittest.TestCase):
    def test_an_empty_patch_is_the_default_patch(self):
        self.assertEqual(S.validate_patch({}), S.DEFAULT_PATCH)
        self.assertEqual(S.PATCH_SCHEMA_VERSION, 1)
        self.assertEqual(S.validate_patch({})["schema"], 1)

    def test_validation_is_idempotent_and_never_changes_its_input(self):
        raw = {"filter": {"cutoff_hz": 50000, "type": "bp"}, "osc": {"unison": 2.6}, "tags": ["A", "A", "B"]}
        snapshot = copy.deepcopy(raw)
        once = S.validate_patch(raw)
        self.assertEqual(raw, snapshot)
        self.assertEqual(S.validate_patch(once), once)
        self.assertEqual(once["tags"], ["A", "B"])

    def test_numbers_are_clamped_to_their_ranges(self):
        p = S.validate_patch({
            "osc": {"unison": 99, "detune_cents": -4, "wt_pos": 1.5, "fm_amount": -1},
            "filter": {"cutoff_hz": 50000, "resonance": 7, "env_amount": -5},
            "env": {"attack_ms": -10, "release_ms": 1e9},
            "lfo": {"rate_hz": 0, "depth": 2},
            "macros": {"macro1": 3, "macro2": {"value": -1}},
        })
        self.assertEqual(p["osc"]["unison"], 7)
        self.assertEqual(p["osc"]["detune_cents"], 0.0)
        self.assertEqual(p["osc"]["wt_pos"], 1.0)
        self.assertEqual(p["osc"]["fm_amount"], 0.0)
        self.assertEqual(p["filter"]["cutoff_hz"], 20000.0)
        self.assertEqual(p["filter"]["resonance"], 1.0)
        self.assertEqual(p["filter"]["env_amount"], -1.0)
        self.assertEqual(p["env"]["attack_ms"], 0.0)
        self.assertEqual(p["env"]["release_ms"], 10000.0)
        self.assertEqual(p["lfo"]["rate_hz"], 0.01)
        self.assertEqual(p["lfo"]["depth"], 1.0)
        self.assertEqual(p["macros"]["macro1"]["value"], 1.0)
        self.assertEqual(p["macros"]["macro2"]["value"], 0.0)
        self.assertEqual(S.validate_patch({"osc": {"unison": 2.6}})["osc"]["unison"], 3)
        self.assertEqual(S.validate_patch({"filter": {"cutoff_hz": 5}})["filter"]["cutoff_hz"], 20.0)

    def test_nan_and_infinity_are_refused_everywhere(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            _raises(self, S.validate_patch, {"filter": {"cutoff_hz": bad}})
            _raises(self, S.validate_patch, {"macros": {"macro1": bad}})
            _raises(self, S.validate_patch, {"macros": {"macro1": {"value": 0.5, "targets": [{"param": "lfo.depth", "amount": bad}]}}})

    def test_booleans_are_never_numbers(self):
        _raises(self, S.validate_patch, {"filter": {"cutoff_hz": True}})
        _raises(self, S.validate_patch, {"osc": {"unison": False}})
        _raises(self, S.validate_patch, {"macros": {"macro3": True}})
        _raises(self, S.validate_patch, {"schema": True})

    def test_strings_and_nulls_are_not_numbers(self):
        _raises(self, S.validate_patch, {"filter": {"cutoff_hz": "420"}})
        _raises(self, S.validate_patch, {"env": {"sustain": None}})
        _raises(self, S.validate_patch, {"osc": {"unison": [3]}})

    def test_enums_are_strict(self):
        for t in ("lp", "bp", "hp", "notch"):
            self.assertEqual(S.validate_patch({"filter": {"type": t}})["filter"]["type"], t)
        for bad in ("lowpass", "LP", "", None, 1, "comb"):
            _raises(self, S.validate_patch, {"filter": {"type": bad}})
        _raises(self, S.validate_patch, {"osc": {"waveform": "piano"}})
        _raises(self, S.validate_patch, {"lfo": {"target": "reverb"}})
        _raises(self, S.validate_patch, {"engine": "other-synth"})

    def test_sync_division_is_a_known_division_or_null(self):
        for div in ("1/4", "1/8T", "1/16", "1/1", "1/32"):
            self.assertEqual(S.validate_patch({"lfo": {"sync_div": div}})["lfo"]["sync_div"], div)
        self.assertIsNone(S.validate_patch({"lfo": {"sync_div": None}})["lfo"]["sync_div"])
        for bad in ("1/5", "1/4.", "quarter", 4, True):
            _raises(self, S.validate_patch, {"lfo": {"sync_div": bad}})

    def test_unknown_keys_are_refused_at_every_level(self):
        _raises(self, S.validate_patch, {"oscillator": {}})
        _raises(self, S.validate_patch, {"filter": {"cutoff": 400}})
        _raises(self, S.validate_patch, {"macros": {"macro5": 0.2}})
        _raises(self, S.validate_patch, {"macros": {"macro1": {"value": 0.2, "curve": "exp"}}})
        _raises(self, S.validate_patch, {"macros": {"macro1": {"targets": [{"param": "os.system", "amount": 1}]}}})
        _raises(self, S.validate_patch, {"schema": 2})

    def test_sections_must_be_objects_and_the_patch_a_dict(self):
        for bad in (None, [], "patch", 3, True):
            _raises(self, S.validate_patch, bad)
        _raises(self, S.validate_patch, {"filter": [1, 2]})
        _raises(self, S.validate_patch, {"macros": "loud"})
        _raises(self, S.validate_patch, {"tags": "bass"})

    def test_oversized_payloads_are_refused(self):
        _raises(self, S.validate_patch, {f"k{i}": i for i in range(S.MAX_KEYS + 1)})                  # too many keys
        _raises(self, S.validate_patch, {"description": "x" * (S.MAX_STRING + 1)})                    # a long string
        _raises(self, S.validate_patch, {"tags": ["t"] * 40})                                          # a long list
        deep = {}
        node = deep
        for _ in range(S.MAX_DEPTH + 2):
            node["a"] = {}
            node = node["a"]
        _raises(self, S.validate_patch, deep)                                                          # too deep
        wide = {f"k{i}": [f"{j:0>180}" for j in range(30)] for i in range(20)}
        err = _raises(self, S.validate_patch, wide)                                                    # too big
        self.assertIn("too", str(err))
        _raises(self, S.validate_patch, {"description": object()})                                     # not JSON

    def test_text_is_cleaned_and_capped(self):
        p = S.validate_patch({"name": "  Dark\x00 Bass\x1b  ", "tags": ["x" * 40], "description": "ok\u200b"})
        self.assertEqual(p["name"], "Dark Bass")
        self.assertEqual(p["tags"], ["x" * S.MAX_TAG_LEN])
        self.assertEqual(p["description"], "ok")
        self.assertEqual(S.validate_patch({"name": "   "})["name"], S.DEFAULT_PATCH["name"])

    def test_macro_targets_name_real_numeric_parameters(self):
        p = S.validate_patch({"macros": {"macro2": {"label": "Growl", "value": 0.3,
                                                    "targets": [{"param": "filter.drive", "amount": 2}]}}})
        self.assertEqual(p["macros"]["macro2"], {"value": 0.3, "label": "Growl", "targets": [{"param": "filter.drive", "amount": 1.0}]})
        self.assertIn("filter.cutoff_hz", S.MACRO_PARAMS)
        self.assertNotIn("filter.type", S.MACRO_PARAMS)
        _raises(self, S.validate_patch, {"macros": {"macro1": {"targets": [{"param": "filter.type"}]}}})
        _raises(self, S.validate_patch, {"macros": {"macro1": {"targets": [{"param": "lfo.depth"}] * 7}}})

    def test_the_schema_description_matches_the_fields(self):
        d = S.describe_schema()
        self.assertEqual(d["version"], 1)
        self.assertEqual(set(d["sections"]), {"osc", "filter", "env", "lfo"})
        self.assertEqual(d["sections"]["filter"]["cutoff_hz"], {"type": "float", "min": 20.0, "max": 20000.0})
        self.assertEqual(d["sections"]["filter"]["type"]["values"], ["lp", "bp", "hp", "notch"])
        self.assertTrue(d["sections"]["lfo"]["sync_div"]["nullable"])
        self.assertEqual(d["macro_ids"], ["macro1", "macro2", "macro3", "macro4"])
        json.dumps(d, allow_nan=False)


# ------------------------------------------------------------------------------------------------------------- delta
class ApplyPatchDelta(unittest.TestCase):
    def setUp(self):
        self.base = S.builtin_patch("acid_303")

    def test_the_example_delta_gives_an_exact_audit_trail(self):
        new, changes = S.apply_patch_delta(self.base, {"filter": {"cutoff_hz": 420}, "macros": {"macro1": 0.75}})
        self.assertEqual(changes, [
            {"path": "filter.cutoff_hz", "before": 340.0, "after": 420.0},
            {"path": "macros.macro1.value", "before": 0.6, "after": 0.75},
        ])
        self.assertEqual(new["filter"]["cutoff_hz"], 420.0)
        self.assertEqual(new["macros"]["macro1"]["value"], 0.75)
        self.assertEqual(new["id"], "acid_303")

    def test_the_base_patch_is_never_changed(self):
        snapshot = copy.deepcopy(self.base)
        new, _ = S.apply_patch_delta(self.base, {"filter": {"cutoff_hz": 1000}, "osc": {"unison": 5}, "tags": ["X"]})
        self.assertEqual(self.base, snapshot)
        new["filter"]["cutoff_hz"] = 1
        new["macros"]["macro1"]["targets"].append({"param": "lfo.depth", "amount": 1})
        self.assertEqual(self.base, snapshot, "the result shares no objects with the base")
        self.assertEqual(S.BUILTIN_PATCHES["acid_303"], snapshot, "the built-in bank is untouched")

    def test_a_failing_delta_changes_nothing(self):
        snapshot = copy.deepcopy(self.base)
        _raises(self, S.apply_patch_delta, self.base, {"filter": {"cutoff_hz": 500, "type": "wah"}})
        _raises(self, S.apply_patch_delta, self.base, {"filter": {"cutoff_hz": float("nan")}})
        _raises(self, S.apply_patch_delta, self.base, {"env": {"attack_ms": True}})
        self.assertEqual(self.base, snapshot)

    def test_a_delta_that_changes_nothing_reports_nothing(self):
        new, changes = S.apply_patch_delta(self.base, {"filter": {"cutoff_hz": 340}, "macros": {"macro1": 0.6}})
        self.assertEqual(changes, [])
        self.assertEqual(new, S.validate_patch(self.base))
        self.assertEqual(S.apply_patch_delta(self.base, {})[1], [])

    def test_clamped_values_say_what_was_asked_for(self):
        _, changes = S.apply_patch_delta(self.base, {"filter": {"cutoff_hz": 99999}, "macros": {"macro2": {"value": -3}}})
        self.assertEqual(changes, [
            {"path": "filter.cutoff_hz", "before": 340.0, "after": 20000.0, "requested": 99999, "clamped": True},
            {"path": "macros.macro2.value", "before": 0.5, "after": 0.0, "requested": -3, "clamped": True},
        ])

    def test_text_enum_and_label_changes_are_tracked(self):
        _, changes = S.apply_patch_delta(self.base, {"name": "Acid Two", "filter": {"type": "bp"}, "lfo": {"sync_div": None},
                                                     "macros": {"macro4": {"label": "Dirt"}}})
        self.assertEqual({c["path"]: (c["before"], c["after"]) for c in changes}, {
            "name": ("Acid Squelch Line", "Acid Two"),
            "filter.type": ("lp", "bp"),
            "lfo.sync_div": ("1/16", None),
            "macros.macro4.label": ("Grit", "Dirt"),
        })

    def test_a_delta_cannot_change_identity_or_be_oversized(self):
        _raises(self, S.apply_patch_delta, self.base, {"id": "../../evil"})
        _raises(self, S.apply_patch_delta, self.base, {"schema": 1})
        _raises(self, S.apply_patch_delta, self.base, [("filter", {})])
        _raises(self, S.apply_patch_delta, self.base, {f"k{i}": 0 for i in range(40)})
        _raises(self, S.apply_patch_delta, self.base, {"unknown": 1})

    def test_the_base_is_validated_too(self):
        _raises(self, S.apply_patch_delta, {"filter": {"cutoff_hz": float("inf")}}, {"filter": {"cutoff_hz": 100}})
        new, changes = S.apply_patch_delta({}, {"osc": {"waveform": "fm"}})
        self.assertEqual(changes, [{"path": "osc.waveform", "before": "saw", "after": "fm"}])


# ------------------------------------------------------------------------------------------------- HypnoBass mapping
class HypnoBassMapping(unittest.TestCase):
    def test_the_patch_maps_onto_hypnobass_parameter_keys_and_ranges(self):
        p = S.validate_patch({"osc": {"waveform": "reese", "unison": 5, "detune_cents": 28, "fm_amount": 0.4},
                              "filter": {"type": "notch", "cutoff_hz": 20000, "resonance": 1.0},
                              "env": {"attack_ms": 0, "decay_ms": 9000, "release_ms": 120},
                              "lfo": {"sync_div": "1/8T", "depth": 0.6, "target": "wt_pos"},
                              "macros": {"macro3": 0.9}})
        m = S.to_hypnobass_params(p)
        hb = m["params"]
        self.assertEqual(hb["osc1.wt"], 7)                       # Reese Wall
        self.assertEqual(hb["osc1.uni"], 5)
        self.assertEqual(hb["osc1.detune"], 0.28)
        self.assertEqual((hb["osc1.warp_mode"], hb["osc1.warp_amt"]), (1, 0.4))
        self.assertEqual(hb["flt.type"], 7)                      # Double Notch
        self.assertEqual(hb["flt.cutoff"], 18000.0)              # HypnoBass's own ceiling
        self.assertEqual(hb["flt.res"], 0.96)
        self.assertEqual(hb["env1.atk"], 0.001)
        self.assertEqual(hb["env1.dec"], 4.0)
        self.assertEqual(hb["env1.rel"], 0.12)
        self.assertEqual(hb["lfo1.div"], S.SYNC_DIVS.index("1/8T"))
        self.assertEqual((hb["lfo1.to_wt"], hb["lfo1.to_cut"], hb["lfo1.to_amp"]), (0.6, 0.0, 0.0))
        self.assertEqual(hb["macro.3"], 0.9)
        self.assertEqual(m["unmapped"], [])

    def test_what_hypnobass_cannot_do_is_named(self):
        m = S.to_hypnobass_params({"filter": {"type": "hp"}, "lfo": {"target": "pitch", "depth": 0.2}})
        self.assertNotIn("flt.type", m["params"])
        self.assertEqual(m["unmapped"], ["filter.type", "lfo.target"])

    def test_a_free_rate_becomes_the_nearest_division(self):
        at = lambda hz, bpm: S.to_hypnobass_params({"lfo": {"sync_div": None, "rate_hz": hz}}, bpm=bpm)["params"]["lfo1.div"]
        self.assertEqual(S.SYNC_DIVS[at(140 / 60 * 2, 140)], "1/8")       # two cycles a beat
        self.assertEqual(S.SYNC_DIVS[at(120 / 60, 120)], "1/4")
        self.assertEqual(S.SYNC_DIVS[at(0.01, 140)], "1/1")
        self.assertEqual(S.SYNC_DIVS[at(40, 140)], "1/32")
        _raises(self, S.to_hypnobass_params, {}, bpm=float("nan"))


# -------------------------------------------------------------------------------------------------------- built-ins
class BuiltinBank(unittest.TestCase):
    REQUIRED = ("warm_sub", "acid_303", "reese_neuro", "wobble_lfo", "pluck_fm", "glass_pad")

    def test_the_starter_bank_has_the_six_curated_patches(self):
        self.assertGreaterEqual(len(S.BUILTIN_PATCHES), 6)
        for pid in self.REQUIRED:
            self.assertIn(pid, S.BUILTIN_PATCHES)
            p = S.BUILTIN_PATCHES[pid]
            self.assertEqual(p["id"], pid)
            self.assertEqual(S.validate_patch(p), p, pid)
            self.assertTrue(p["name"] and p["description"], pid)

    def test_the_patches_are_distinct(self):
        sounds = [json.dumps({k: p[k] for k in ("osc", "filter", "env", "lfo")}, sort_keys=True) for p in S.BUILTIN_PATCHES.values()]
        self.assertEqual(len(set(sounds)), len(sounds))
        self.assertGreaterEqual(len({p["osc"]["waveform"] for p in S.BUILTIN_PATCHES.values()}), 5)

    def test_builtin_patch_gives_a_copy(self):
        a = S.builtin_patch("warm_sub")
        a["filter"]["cutoff_hz"] = 1
        self.assertEqual(S.BUILTIN_PATCHES["warm_sub"]["filter"]["cutoff_hz"], 190.0)
        with self.assertRaises(S.PatchNotFound):
            S.builtin_patch("nope")

    def test_no_banned_name_in_the_new_files(self):
        from tests.test_repo_rules import home_paths_in, names_in
        text = json.dumps(list(S.BUILTIN_PATCHES.values()))
        self.assertEqual(names_in(text), set())
        for f in (PY, JS, CSS, Path(__file__)):
            body = f.read_text(encoding="utf-8")
            self.assertEqual(names_in(body), set(), f.name)
            self.assertEqual(home_paths_in(body), [], f.name)


# -------------------------------------------------------------------------------------------------------- saved bank
class _TempStore(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.home = Path(self._td.name)
        self.root = self.home / "patches"
        self.store = S.PatchBankStore(self.root)
        self.outside = self.home / "outside.json"

    def tearDown(self):
        self._td.cleanup()

    def symlink(self, target, link, is_dir=False):
        try:
            os.symlink(str(target), str(link), target_is_directory=is_dir)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symbolic links are not available here: {exc}")

    def everything(self):
        return sorted(str(p.relative_to(self.home)) for p in self.home.rglob("*"))


class PatchBankStoreTests(_TempStore):
    def test_save_load_list_delete_round_trip(self):
        tweaked, _ = S.apply_patch_delta(S.builtin_patch("wobble_lfo"), {"lfo": {"sync_div": "1/16"}})
        res = self.store.save(tweaked, name="My Wobble!")
        self.assertEqual(res["id"], "my_wobble")
        self.assertEqual(Path(res["path"]), self.root / "my_wobble.json")
        self.assertEqual(res["patch"]["name"], "My Wobble!")
        self.assertEqual(res["evicted"], [])
        loaded = self.store.load("my_wobble")
        self.assertEqual(loaded, res["patch"])
        self.assertEqual(loaded["lfo"]["sync_div"], "1/16")
        listed = self.store.list()
        self.assertEqual([(s["id"], s["name"], s["engine"]) for s in listed], [("my_wobble", "My Wobble!", "hypnobass")])
        self.assertRegex(listed[0]["updated"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")
        self.assertEqual(self.store.delete("my_wobble"), "my_wobble")
        self.assertEqual(self.store.list(), [])
        with self.assertRaises(S.PatchNotFound):
            self.store.load("my_wobble")
        with self.assertRaises(S.PatchNotFound):
            self.store.delete("my_wobble")

    def test_the_file_is_utf8_json_written_atomically_and_privately(self):
        self.store.save(S.builtin_patch("glass_pad"), name="Pad \u00e9t\u00e9 \u2192 air")
        files = sorted(p.name for p in self.root.iterdir())
        self.assertEqual(files, ["pad_ete_air.json"], "no temporary file is left behind")
        data = json.loads((self.root / "pad_ete_air.json").read_text(encoding="utf-8"))
        self.assertEqual(data["name"], "Pad \u00e9t\u00e9 \u2192 air")
        if os.name == "posix":
            self.assertEqual((self.root / "pad_ete_air.json").stat().st_mode & 0o777, 0o600)

    def test_saving_the_same_id_replaces_it(self):
        self.store.save(S.builtin_patch("warm_sub"), patch_id="sub")
        self.store.save(S.apply_patch_delta(S.builtin_patch("warm_sub"), {"filter": {"cutoff_hz": 90}})[0], patch_id="sub")
        self.assertEqual(self.store.load("sub")["filter"]["cutoff_hz"], 90.0)
        self.assertEqual(len(self.store.list()), 1)

    def test_the_default_folder_is_home_patches(self):
        self.assertEqual(S.PatchBankStore().root, Path(paths.HOME) / "patches")
        with mock.patch.object(paths, "HOME", self.home):
            store = S.PatchBankStore()
            res = store.save(S.builtin_patch("pluck_fm"), name="Pluck Two")
        self.assertEqual(Path(res["path"]), self.home / "patches" / "pluck_two.json")
        self.assertTrue((self.home / "patches" / "pluck_two.json").is_file())

    def test_traversal_and_unsafe_ids_are_refused_and_nothing_is_written(self):
        bad_ids = ["../evil", "..", ".", "a/b", "a\\b", "..\\..\\evil", "C:evil", "c:", "C:\\Windows\\x", "/abs",
                   "evil.json", ".hidden", "-lead", "", " ", "x" * 49, "UPPER", "sp ace", "nul\x00", "con", "nul",
                   "prn", "aux", "com1", "lpt9", 7, None, True, ["a"]]
        for pid in bad_ids:
            with self.assertRaises(S.PatchError, msg=repr(pid)):
                S.check_patch_id(pid)
            with self.assertRaises(S.PatchError, msg=repr(pid)):
                self.store.load(pid)
            with self.assertRaises(S.PatchError, msg=repr(pid)):
                self.store.delete(pid)
            if pid not in ("", None):              # an empty id means "make one from the name"
                with self.assertRaises(S.PatchError, msg=repr(pid)):
                    self.store.save(S.builtin_patch("warm_sub"), patch_id=pid)
        self.assertEqual([p for p in self.everything() if not p.startswith("patches")], [])
        self.assertFalse((self.home.parent / "evil.json").exists())

    def test_names_become_safe_slugs_inside_the_folder(self):
        cases = {"../../etc/passwd": "etc_passwd", "C:\\Windows\\System32": "c_windows_system32", "con": "patch_con",
                 "NUL": "patch_nul", "Warm Sub": "warm_sub_mine", "": "patch", "\u2192\u2192": "patch",
                 "Reese / Neuro: v2": "reese_neuro_v2"}
        for name, slug in cases.items():
            self.assertEqual(S.slugify(name), slug, name)
            res = self.store.save(S.builtin_patch("warm_sub"), name=name or None)
            self.assertEqual(Path(res["path"]).parent, self.root, name)
        self.assertTrue(all(p.startswith("patches") for p in self.everything()))

    def test_builtin_patches_are_never_deleted_or_shadowed(self):
        for pid in S.BUILTIN_PATCHES:
            with self.assertRaises(S.BuiltinPresetError):
                self.store.delete(pid)
            with self.assertRaises(S.BuiltinPresetError):
                self.store.save(S.builtin_patch(pid), patch_id=pid)
        self.assertEqual(set(S.BUILTIN_PATCHES), set(BuiltinBank.REQUIRED))

    def test_a_symlinked_file_is_never_read_written_through_or_deleted(self):
        self.store.save(S.builtin_patch("warm_sub"), patch_id="real")
        self.outside.write_text(json.dumps(S.builtin_patch("acid_303")), encoding="utf-8")
        before = self.outside.read_bytes()
        self.symlink(self.outside, self.root / "evil.json")
        with self.assertRaises(S.PatchError):
            self.store.load("evil")
        with self.assertRaises(S.PatchError):
            self.store.save(S.builtin_patch("glass_pad"), patch_id="evil")
        with self.assertRaises(S.PatchError):
            self.store.delete("evil")
        self.assertEqual([s["id"] for s in self.store.list()], ["real"], "a link is not listed")
        self.assertEqual(self.outside.read_bytes(), before)
        self.assertTrue(os.path.islink(self.root / "evil.json"))

    def test_a_symlinked_patches_folder_is_refused(self):
        elsewhere = self.home / "elsewhere"
        elsewhere.mkdir()
        self.symlink(elsewhere, self.root, is_dir=True)
        with self.assertRaises(S.PatchError):
            self.store.save(S.builtin_patch("warm_sub"), patch_id="x")
        with self.assertRaises(S.PatchError):
            self.store.list()
        with self.assertRaises(S.PatchError):
            self.store.load("x")
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_damaged_or_oversized_files_are_refused_and_left_out_of_the_list(self):
        self.store.save(S.builtin_patch("warm_sub"), patch_id="good")
        (self.root / "broken.json").write_text("{not json", encoding="utf-8")
        (self.root / "nan.json").write_text('{"filter": {"cutoff_hz": NaN}}', encoding="utf-8")
        (self.root / "huge.json").write_bytes(b" " * (S.MAX_FILE_BYTES + 10) + b"{}")
        (self.root / "Not_A_Slug.json").write_text("{}", encoding="utf-8")
        (self.root / "notes.txt").write_text("{}", encoding="utf-8")
        (self.root / "dir.json").mkdir()
        for pid in ("broken", "nan", "huge"):
            with self.assertRaises(S.PatchError, msg=pid):
                self.store.load(pid)
        self.assertEqual([s["id"] for s in self.store.list()], ["good"])

    def test_the_count_cap_removes_the_least_recently_saved(self):
        store = S.PatchBankStore(self.root, max_saved=3)
        now = time.time()
        for i, pid in enumerate(("one", "two", "three")):
            store.save(S.builtin_patch("warm_sub"), patch_id=pid)
            os.utime(str(self.root / f"{pid}.json"), (now - 100 + i, now - 100 + i))
        res = store.save(S.builtin_patch("acid_303"), patch_id="four")
        self.assertEqual(res["evicted"], ["one"])
        self.assertEqual(sorted(s["id"] for s in store.list()), ["four", "three", "two"])
        res = store.save(S.builtin_patch("acid_303"), patch_id="two")        # replacing one evicts nothing
        self.assertEqual(res["evicted"], [])
        self.assertEqual(len(store.list()), 3)

    def test_a_missing_folder_is_an_empty_bank_and_is_not_created_by_reading(self):
        self.assertEqual(self.store.list(), [])
        with self.assertRaises(S.PatchNotFound):
            self.store.load("anything")
        self.assertFalse(self.root.exists())


# ---------------------------------------------------------------------------------------------------- route handlers
class RouteHandlers(_TempStore):
    def test_routes_are_named_under_one_prefix(self):
        self.assertEqual({k: v[0] for k, v in S.ROUTES.items()},
                         {"list": "GET", "get": "GET", "tweak": "POST", "save": "POST", "delete": "POST"})
        self.assertTrue(all(p.startswith("/api/daw/synth-patches") for _, p in S.ROUTES.values()))

    def test_list(self):
        self.store.save(S.builtin_patch("warm_sub"), name="Mine")
        r = S.handle_list(self.store)
        self.assertTrue(r["ok"])
        self.assertEqual([p["id"] for p in r["presets"]], list(S.BUILTIN_PATCHES))
        self.assertEqual([s["id"] for s in r["saved"]], ["mine"])
        self.assertEqual(r["schema"]["version"], 1)
        json.dumps(r, allow_nan=False)
        r["presets"][0]["filter"]["cutoff_hz"] = 1
        self.assertEqual(S.BUILTIN_PATCHES["warm_sub"]["filter"]["cutoff_hz"], 190.0)

    def test_get(self):
        r = S.handle_get("reese_neuro", self.store)
        self.assertTrue(r["ok"] and r["builtin"])
        self.assertEqual(r["patch"], S.BUILTIN_PATCHES["reese_neuro"])
        self.assertIn("flt.cutoff", r["hypnobass"]["params"])
        self.store.save(S.builtin_patch("warm_sub"), patch_id="saved_one")
        r = S.handle_get("saved_one", self.store)
        self.assertTrue(r["ok"])
        self.assertFalse(r["builtin"])
        self.assertEqual(S.handle_get("missing", self.store)["status"], 404)
        for bad in ("../x", "a\\b", None, "con"):
            r = S.handle_get(bad, self.store)
            self.assertEqual((r["ok"], r["status"]), (False, 400), bad)

    def test_tweak_by_id_and_by_patch(self):
        r = S.handle_tweak({"id": "acid_303", "delta": {"filter": {"cutoff_hz": 420}, "macros": {"macro1": 0.75}}}, self.store)
        self.assertTrue(r["ok"])
        self.assertEqual(r["before"], S.BUILTIN_PATCHES["acid_303"])
        self.assertEqual(r["patch"]["filter"]["cutoff_hz"], 420.0)
        self.assertEqual([c["path"] for c in r["changes"]], ["filter.cutoff_hz", "macros.macro1.value"])
        self.assertEqual(r["hypnobass"]["params"]["flt.cutoff"], 420.0)
        # A/B and undo: tweaking "before" with the reverse of the changes gives back the original
        undo = S.handle_tweak({"patch": r["patch"], "delta": {"filter": {"cutoff_hz": 340}, "macros": {"macro1": 0.6}}}, self.store)
        self.assertEqual(undo["patch"], r["before"])
        self.assertEqual(S.handle_tweak({"patch_id": "glass_pad", "delta": {}}, self.store)["changes"], [])

    def test_tweak_errors(self):
        cases = [
            ({"id": "acid_303"}, 400),                                             # no delta
            ({"id": "acid_303", "delta": [1]}, 400),
            ({"delta": {"filter": {"cutoff_hz": 1}}}, 400),                        # no base
            ({"id": "acid_303", "delta": {"filter": {"cutoff_hz": float("nan")}}}, 400),
            ({"id": "acid_303", "delta": {"filter": {"cutoff_hz": True}}}, 400),
            ({"id": "../../x", "delta": {}}, 400),
            ({"id": "nope", "delta": {}}, 404),
            ({"patch": {"filter": {"type": "wah"}}, "delta": {}}, 400),
        ]
        for body, status in cases:
            r = S.handle_tweak(body, self.store)
            self.assertEqual((r["ok"], r["status"]), (False, status), body)
            self.assertTrue(r["error"])
        self.assertEqual(S.handle_tweak("not a dict", self.store)["status"], 400)
        self.assertEqual(S.handle_tweak(None, self.store)["status"], 400)

    def test_save(self):
        r = S.handle_save({"name": "Agent Wobble", "patch": S.builtin_patch("wobble_lfo")}, self.store)
        self.assertTrue(r["ok"])
        self.assertEqual(r["id"], "agent_wobble")
        self.assertEqual(Path(r["path"]).parent, self.root)
        self.assertEqual(r["patch"]["name"], "Agent Wobble")
        self.assertFalse(r["display_path"].startswith(str(Path.home())) and str(Path.home()) != "/")
        self.assertEqual(S.handle_save({"id": "exact_id", "patch": {}}, self.store)["id"], "exact_id")
        for body in ({"patch": "x"}, {"name": 3, "patch": {}}, {"id": "../up", "patch": {}}, {"id": "con", "patch": {}},
                     {"patch": {"filter": {"cutoff_hz": float("inf")}}}):
            r = S.handle_save(body, self.store)
            self.assertEqual((r["ok"], r["status"]), (False, 400), body)
        self.assertEqual(S.handle_save({"id": "warm_sub", "patch": {}}, self.store)["status"], 403)
        big = {"patch": {}, "pad": [["y" * 190] * 30] * 10}
        self.assertEqual(S.handle_save(big, self.store)["status"], 400)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["agent_wobble.json", "exact_id.json"])

    def test_delete(self):
        S.handle_save({"id": "gone_soon", "patch": {}}, self.store)
        self.assertEqual(S.handle_delete({"id": "gone_soon"}, self.store), {"ok": True, "deleted": "gone_soon"})
        self.assertEqual(S.handle_delete({"id": "gone_soon"}, self.store)["status"], 404)
        self.assertEqual(S.handle_delete({"id": "acid_303"}, self.store)["status"], 403)
        self.outside.write_text("{}", encoding="utf-8")
        for bad in ("../outside", "..\\outside", "C:outside", "", None, "nul"):
            self.assertEqual(S.handle_delete({"id": bad}, self.store)["status"], 400, bad)
        self.assertTrue(self.outside.exists())
        self.assertEqual(S.handle_delete([], self.store)["status"], 400)

    def test_an_os_error_is_a_500_without_details(self):
        with mock.patch.object(S.PatchBankStore, "list", side_effect=PermissionError("/secret/path")):
            r = S.handle_list(self.store)
        self.assertEqual(r["status"], 500)
        self.assertNotIn("secret", r["error"])


# ---------------------------------------------------------------------------------------------------------- the page
HARNESS = r"""
'use strict';
const fs = require('fs');
const vm = require('vm');
const created = [];
const events = [];
const requests = [];
class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase(); this.children = []; this.attrs = {}; this.listeners = {};
    this._text = ''; this.style = {}; this.dataset = {}; this.hidden = false; this.value = ''; this.className = '';
    const s = new Set();
    this.classList = { add: (c) => s.add(c), remove: (c) => s.delete(c), contains: (c) => s.has(c),
      toggle: (c, f) => { const on = f === undefined ? !s.has(c) : !!f; if (on) s.add(c); else s.delete(c); return on; } };
    created.push(this);
  }
  set innerHTML(v) { throw new Error('innerHTML was set'); }
  get innerHTML() { throw new Error('innerHTML was read'); }
  set outerHTML(v) { throw new Error('outerHTML was set'); }
  insertAdjacentHTML() { throw new Error('insertAdjacentHTML was called'); }
  get textContent() { return this.children.length ? this.children.map((c) => c.textContent).join('') : this._text; }
  set textContent(v) { this.children = []; this._text = String(v); }
  appendChild(c) { this.children.push(c); c.parentNode = this; return c; }
  append(...cs) { cs.forEach((c) => this.appendChild(c)); }
  replaceChildren(...cs) { this.children = []; cs.forEach((c) => this.appendChild(c)); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  removeEventListener(t, f) { this.listeners[t] = (this.listeners[t] || []).filter((g) => g !== f); }
  fire(t, ev) { (this.listeners[t] || []).forEach((f) => f(ev || { type: t })); }
  all() { return [this].concat(...this.children.map((c) => c.all())); }
}
const docListeners = {};
const document = {
  body: new El('body'), documentElement: new El('html'), createElement: (t) => new El(t),
  addEventListener: (t, f) => { (docListeners[t] = docListeners[t] || []).push(f); },
  removeEventListener: (t, f) => { docListeners[t] = (docListeners[t] || []).filter((g) => g !== f); },
  key: (key) => (docListeners.keydown || []).slice().forEach((f) => f({ key, code: key, preventDefault() {} })),
};
globalThis.document = document;
globalThis.window = globalThis;
globalThis.HX = {};
globalThis.CustomEvent = class { constructor(type, o) { this.type = type; this.detail = o && o.detail; } };
globalThis.dispatchEvent = (e) => { events.push(e.type); return true; };
globalThis.AudioContext = function () { throw new Error('the drawer must not make sound'); };
let server = null;      // (method, url, body) -> response object, or null: offline
globalThis.fetch = async (url, init) => {
  const method = (init && init.method) || 'GET';
  const body = init && init.body ? JSON.parse(init.body) : undefined;
  requests.push({ method, url, body });
  if (!server) throw new Error('offline');
  const data = server(method, url, body);
  return { ok: data.ok !== false, status: data.ok === false ? 400 : 200, json: async () => data };
};
const BASE = created.length;      // the stub's own body and html elements
vm.runInThisContext(fs.readFileSync(process.argv[2], 'utf8'), { filename: 'synth_patch_agent.js' });
const A = HX.synthPatchAgent;
const INPUT = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const out = {};
(async () => {
  try {
    await (async function scenario() { SCENARIO })();
  } catch (err) {
    out.error = String(err && err.stack || err);
  }
  process.stdout.write(JSON.stringify(out));
})();
"""


@unittest.skipUnless(NODE, "MISSING TOOL: node (the drawer's Node.js checks are skipped)")
class DrawerInNode(unittest.TestCase):
    def run_js(self, scenario, data=None):
        with tempfile.TemporaryDirectory() as td:
            h = Path(td) / "harness.js"
            h.write_text(HARNESS.replace("SCENARIO", scenario), encoding="utf-8")
            i = Path(td) / "input.json"
            i.write_text(json.dumps(data or {}), encoding="utf-8")
            r = subprocess.run([NODE, str(h), str(JS), str(i)], capture_output=True, encoding="utf-8",
                               timeout=_timeouts.scaled(30))
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        out = json.loads(r.stdout)
        self.assertNotIn("error", out, out.get("error"))
        return out

    def test_the_script_parses(self):
        r = subprocess.run([NODE, "--check", str(JS)], capture_output=True, encoding="utf-8", timeout=_timeouts.scaled(20))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_the_api_and_the_fallback_data_match_the_python_side(self):
        out = self.run_js("""
          out.api = ['open', 'close', 'toggle', 'loadBank', 'applyPatch', 'toggleAB', 'savePatch'].map((k) => typeof A[k]);
          out.presets = A.FALLBACK_PRESETS; out.schema = A.FALLBACK_SCHEMA; out.routes = A.ROUTES;
          out.openAtLoad = A.getState().open; out.createdAtLoad = created.length - BASE;
        """)
        self.assertEqual(out["api"], ["function"] * 7)
        self.assertEqual(out["presets"], [S.BUILTIN_PATCHES[k] for k in S.BUILTIN_PATCHES])
        self.assertEqual(out["schema"], S.describe_schema()["sections"])
        self.assertEqual(out["routes"], {k: p for k, (_, p) in S.ROUTES.items()})
        self.assertFalse(out["openAtLoad"])
        self.assertEqual(out["createdAtLoad"], 0, "nothing is built until the drawer opens")

    def test_offline_the_built_in_bank_still_works(self):
        out = self.run_js("""
          A.open();
          await A.loadBank();
          const s = A.getState();
          out.offline = s.offline; out.presets = s.presets; out.current = s.currentId; out.open = s.open;
          out.sliders = created.filter((e) => e.tagName === 'INPUT' && e.type === 'range').length > 20;
          out.status = s.status;
        """)
        self.assertTrue(out["offline"])
        self.assertEqual(out["presets"], list(S.BUILTIN_PATCHES))
        self.assertEqual(out["current"], "warm_sub")
        self.assertTrue(out["open"] and out["sliders"])
        self.assertIn("Offline", out["status"])

    def test_ab_toggle_restores_the_previous_patch_cleanly(self):
        out = self.run_js("""
          A.open(); await A.loadBank();
          const original = A.getState().patch;
          const res = A.applyPatch({ filter: { cutoff_hz: 420 }, macros: { macro1: 0.75 } });
          out.changes = res.changes;
          out.before = A.toggleAB();
          out.shownBefore = A.getState().patch;
          out.original = original;
          out.after = A.toggleAB();
          out.shownAfter = A.getState().patch;
          out.forced = A.toggleAB('before') + ',' + A.toggleAB('before') + ',' + A.toggleAB('after');
          const ab = created.find((e) => String(e.className).indexOf('hx-spatch-ab') >= 0);
          A.toggleAB('before'); out.abLabel = ab.textContent; out.abPressed = ab.getAttribute('aria-pressed');
          A.toggleAB('after');
          const clamp = A.applyPatch({ filter: { cutoff_hz: 99999, resonance: 'abc', drive: true }, osc: { unison: 99 },
                                       lfo: { sync_div: '1/5' }, macros: { macro2: NaN } });
          out.clamped = clamp.patch;
          out.clampBefore = clamp.before;
          out.events = events.filter((e) => e === 'hx:synth-patch-change').length;
        """)
        self.assertEqual(out["changes"], [
            {"path": "filter.cutoff_hz", "before": 190, "after": 420},
            {"path": "macros.macro1.value", "before": 0.5, "after": 0.75},
        ])
        self.assertEqual(out["before"], "before")
        self.assertEqual(out["shownBefore"], out["original"], "Before is exactly the patch before the tweak")
        self.assertEqual(out["after"], "after")
        self.assertEqual(out["shownAfter"]["filter"]["cutoff_hz"], 420)
        self.assertEqual(out["shownAfter"]["macros"]["macro1"]["value"], 0.75)
        self.assertEqual(out["forced"], "before,before,after")
        self.assertEqual((out["abLabel"], out["abPressed"]), ("A/B: Before", "true"))
        c = out["clamped"]
        self.assertEqual(c["filter"]["cutoff_hz"], 20000)
        self.assertEqual(c["filter"]["resonance"], out["clampBefore"]["filter"]["resonance"])
        self.assertEqual(c["filter"]["drive"], out["clampBefore"]["filter"]["drive"])
        self.assertEqual(c["osc"]["unison"], 7)
        self.assertEqual(c["lfo"]["sync_div"], out["clampBefore"]["lfo"]["sync_div"])
        self.assertEqual(c["macros"]["macro2"]["value"], out["clampBefore"]["macros"]["macro2"]["value"])
        self.assertEqual(S.validate_patch(c)["filter"]["cutoff_hz"], 20000.0, "what the page keeps, the app accepts")
        self.assertGreater(out["events"], 3)

    def test_a_slider_edited_while_before_is_shown_starts_after_from_before(self):
        out = self.run_js("""
          A.open(); await A.loadBank();
          A.applyPatch({ filter: { cutoff_hz: 420 } });
          A.toggleAB('before');
          const slider = created.filter((e) => e.id === 'hx-spatch-env-sustain').pop();
          slider.value = '250'; slider.fire('input');
          const s = A.getState();
          out.showing = s.showing; out.sustain = s.after.env.sustain; out.cutoff = s.after.filter.cutoff_hz;
          out.changes = s.changes.map((c) => c.path);
        """)
        self.assertEqual(out["showing"], "after")
        self.assertEqual(out["sustain"], 0.25)
        self.assertEqual(out["cutoff"], 190)
        self.assertEqual(out["changes"], ["env.sustain"])

    def test_names_from_the_server_are_rendered_as_text_never_as_html(self):
        evil = '<img src=x onerror="alert(1)"><script>alert(2)</script>'
        listing = S.handle_list(S.PatchBankStore(Path(tempfile.gettempdir()) / "no-such-bank-here"))
        listing["saved"] = [{"id": "xss", "name": evil, "engine": "hypnobass", "tags": [], "updated": ""}]
        out = self.run_js("""
          server = (m, u) => u === A.ROUTES.list ? INPUT.listing : { ok: false, error: 'nope' };
          A.open(); await A.loadBank();
          const opts = created.filter((e) => e.tagName === 'OPTION' && e.value === 'xss');
          out.optionText = opts.length ? opts[opts.length - 1].textContent : null;
          A.applyPatch({ name: INPUT.evil, macros: { macro1: { label: INPUT.evil } } });
          const pre = created.filter((e) => e.tagName === 'PRE').pop();
          out.preHasRaw = pre.textContent.indexOf('<img src=x') >= 0;
          out.macroLabel = created.filter((e) => e.tagName === 'LABEL' && e.attrs.for === 'hx-spatch-macros-macro1').pop().textContent;
          out.tags = Array.from(new Set(created.map((e) => e.tagName))).sort();
          out.offline = A.getState().offline;
        """, {"listing": listing, "evil": evil})
        self.assertFalse(out["offline"])
        self.assertEqual(out["optionText"], evil)
        self.assertTrue(out["preHasRaw"])
        self.assertEqual(out["macroLabel"], evil[:24])
        self.assertNotIn("IMG", out["tags"])
        self.assertNotIn("SCRIPT", out["tags"])

    def test_escape_closes_and_toggle_reopens(self):
        out = self.run_js("""
          A.open(); await A.loadBank();
          const root = created.find((e) => String(e.className).indexOf('hx-spatch-drawer') >= 0);
          out.openHidden = root.hidden;
          document.key('Escape');
          out.afterEsc = A.getState().open; out.hiddenAfterEsc = root.hidden;
          out.toggled = A.toggle(); out.toggledAgain = A.toggle();
          document.key('Escape'); out.stillClosed = A.getState().open;
          out.role = root.getAttribute('role');
        """)
        self.assertFalse(out["openHidden"])
        self.assertFalse(out["afterEsc"])
        self.assertTrue(out["hiddenAfterEsc"])
        self.assertEqual((out["toggled"], out["toggledAgain"], out["stillClosed"]), (True, False, False))
        self.assertEqual(out["role"], "dialog")

    def test_save_sends_a_body_the_app_accepts(self):
        out = self.run_js("""
          server = (m, u, b) => {
            if (u === A.ROUTES.list) return { ok: true, presets: A.FALLBACK_PRESETS, saved: [], schema: null };
            if (u === A.ROUTES.save) return { ok: true, id: 'night_wobble', patch: b.patch, display_path: '~/.hypnomix/patches/night_wobble.json' };
            return { ok: false, error: 'unexpected' };
          };
          A.open(); await A.loadBank();
          await A.selectPreset('wobble_lfo');
          A.applyPatch({ lfo: { sync_div: '1/16' } });
          const res = await A.savePatch('Night Wobble');
          out.res = res; out.body = requests.filter((r) => r.url === A.ROUTES.save).pop().body;
          out.status = A.getState().status; out.current = A.getState().currentId;
          server = () => ({ ok: false, error: 'disk full' });
          out.fail = await A.savePatch('Again');
        """)
        self.assertTrue(out["res"]["ok"])
        self.assertEqual(out["current"], "night_wobble")
        self.assertIn("Saved as", out["status"])
        self.assertEqual((out["fail"]["ok"], out["fail"]["error"]), (False, "disk full"))
        body = out["body"]
        self.assertEqual(body["name"], "Night Wobble")
        with tempfile.TemporaryDirectory() as td:
            r = S.handle_save(body, S.PatchBankStore(Path(td) / "patches"))
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["id"], "night_wobble")
        self.assertEqual(r["patch"]["lfo"]["sync_div"], "1/16")


class DrawerSource(unittest.TestCase):
    """What the drawer's source may not do, and the style sheet's guard against horizontal overflow."""

    @classmethod
    def setUpClass(cls):
        cls.js = JS.read_text(encoding="utf-8")
        cls.css = CSS.read_text(encoding="utf-8")

    def test_no_html_injection_no_engine_mcp_and_no_sound(self):
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                    "HX.mcp", "mcp.call", "AudioContext", "new Audio", ".play(", "setHTML"):
            self.assertNotIn(bad, self.js, bad)
        self.assertIn("createElement", self.js)
        self.assertIn("textContent", self.js)
        self.assertRegex(self.js, r"HX\.synthPatchAgent\s*=\s*\{")
        self.assertTrue(self.js.lstrip().startswith("/*") and "(() => {" in self.js and self.js.rstrip().endswith("})();"))

    def test_escape_is_handled(self):
        self.assertIn("'Escape'", self.js)

    def test_the_drawer_cannot_overflow_a_1280_or_1440_wide_window(self):
        drawer = re.search(r"\.hx-spatch-drawer\s*\{([^}]*)\}", self.css).group(1)
        self.assertRegex(drawer, r"width:\s*min\(440px,\s*calc\(100vw - 28px\)\)")
        self.assertRegex(drawer, r"right:\s*14px")
        self.assertRegex(drawer, r"overflow:\s*hidden")
        for vw in (1280, 1440):
            self.assertLessEqual(14 + min(440, vw - 28), vw)
        for cls in ("hx-spatch-body", "hx-spatch-pre"):
            block = re.search(r"\." + cls + r"\s*\{([^}]*)\}", self.css).group(1)
            self.assertRegex(block, r"overflow-x:\s*hidden", cls)
        self.assertIn("overflow-wrap: anywhere", self.css)
        widths = [int(w) for w in re.findall(r"(?<![\w-])(?:min-)?width:\s*(\d+)px", self.css)]
        self.assertTrue(all(w <= 440 for w in widths), widths)
        self.assertNotIn("nowrap;\n  min-width", self.css)

    def test_every_css_variable_has_a_fallback(self):
        self.assertEqual(re.findall(r"var\(--[\w-]+\)", self.css), [])


class NoSoundAnywhere(unittest.TestCase):
    def test_the_module_imports_no_audio_library(self):
        src = PY.read_text(encoding="utf-8")
        for mod in ("sounddevice", "pyaudio", "simpleaudio", "soundfile", "numpy", "subprocess", "afplay"):
            self.assertNotIn(mod, src, mod)


if __name__ == "__main__":
    unittest.main()
