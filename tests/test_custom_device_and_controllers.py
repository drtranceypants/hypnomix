"""Unit tests for dynamic Store AI Registry, Custom MIDI Instrument/FX Builder, and verified Controller Profiles."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from hypnomix.app import daw_app_tools as DAT
from hypnomix.app import daw_chains as FXC
from hypnomix.app import daw_custom_device as DCD
from hypnomix.store import ai_registry as AIR

ROOT = Path(__file__).resolve().parents[1]


_SHAPE = {t["name"]: t for t in json.loads((ROOT / "tests" / "data" / "engine_tools_shape.json").read_text(encoding="utf-8"))["tools"]}
_BUILTIN = json.loads((ROOT / "tests" / "data" / "engine_builtin_plugins.json").read_text(encoding="utf-8"))


class _FakeEngine:
    """Answers like the real HypnoDAW engine. Arguments are checked against the engine's recorded tool schema
    (tests/data/engine_tools_shape.json): an unknown or missing argument is refused, as the engine refuses it, and
    daw.Engine.call turns that into a RuntimeError. Plug-ins and their parameters are the ones a real engine lists
    (tests/data/engine_builtin_plugins.json). `hooks[tool](args)` may raise or return a reply of its own."""

    def __init__(self, connected: bool = True, plugins: list[dict[str, Any]] | None = None) -> None:
        self._connected = connected
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.hooks: dict[str, Any] = {}
        self.catalog = list(_BUILTIN["plugins"] if plugins is None else plugins)
        self.tracks: dict[str, dict[str, Any]] = {"23": {"name": "Master", "type": "bus", "plugins": []}}
        self.racks: dict[str, str] = {}
        self.macros: dict[str, dict[int, list[dict[str, Any]]]] = {}
        self._n = 100

    def connected(self) -> bool:
        return self._connected

    def tools(self) -> list[dict[str, Any]]:
        return [{"name": n} for n in _SHAPE]

    def add_track(self, name: str, plugins: tuple[str, ...] = ()) -> str:
        self._n += 1
        tid = str(self._n)
        self.tracks[tid] = {"name": name, "type": "audio", "plugins": list(plugins)}
        return tid

    def _track(self, tid: Any) -> dict[str, Any]:
        t = self.tracks.get(str(tid))
        if t is None:
            raise RuntimeError("Track not found")
        return t

    def _plugin(self, key: str, field: str = "uniqueId") -> dict[str, Any]:
        for p in self.catalog:
            if p[field] == key:
                return p
        raise RuntimeError(f"Plugin not found: {key}")

    def _params(self, tid: str, idx: Any) -> list[dict[str, Any]]:
        pl = self._track(tid)["plugins"]
        if not isinstance(idx, int) or not 0 <= idx < len(pl):
            raise RuntimeError("Invalid plugin index")
        return _BUILTIN["parameters"].get(pl[idx], [])

    def call(self, method: str, payload: dict[str, Any], timeout: float = 20.0) -> Any:
        assert method == "tools/call"
        name = payload["name"]
        args = dict(payload.get("arguments") or {})
        self.calls.append((name, args))
        spec = _SHAPE.get(name)
        if spec is None:
            raise RuntimeError(f"Unknown tool: {name}")
        unknown = sorted(set(args) - set(spec["properties"]))
        missing = sorted(set(spec["required"]) - set(args))
        if unknown:
            raise RuntimeError(f"Unknown argument: {unknown[0]}")
        if missing:
            raise RuntimeError(f"Missing required argument: {missing[0]}")
        if name in self.hooks:
            got = self.hooks[name](args)
            if got is not None:
                return got
        return {"structuredContent": self._answer(name, args)}

    def _answer(self, name: str, a: dict[str, Any]) -> dict[str, Any]:
        if name == "plugin_list_available":
            return {"plugins": self.catalog}
        if name == "tracks_list":
            return {"tracks": [{"id": k, "name": v["name"]} for k, v in self.tracks.items()]}
        if name == "track_get_info":
            t = self._track(a["id"])
            return {"id": a["id"], "name": t["name"], "plugins": [{"index": i, "name": u} for i, u in enumerate(t["plugins"])]}
        if name == "track_add_midi":
            p = self._plugin(a["instrument"]) if a.get("instrument") else None
            if p is not None and not p.get("isInstrument"):
                raise RuntimeError("Plugin is not an instrument")
            tid = self.add_track(a.get("name") or "MIDI 1", (p["uniqueId"],) if p else ())
            self.tracks[tid]["type"] = "midi"
            return {"trackId": tid, "instrument": {"pluginIndex": 0, "uniqueId": p["uniqueId"]} if p else None}
        if name == "plugin_add_by_unique_id":
            t = self._track(a["id"])
            p = self._plugin(a["uniqueId"])
            if p["type"] != a["type"]:
                raise RuntimeError("Invalid plugin type")
            t["plugins"].append(p["uniqueId"])
            return {"id": a["id"], "pluginIndex": len(t["plugins"]) - 1}
        if name == "plugin_add_by_plugin_id":
            t = self._track(a["id"])
            t["plugins"].append(self._plugin(a["pluginId"], "pluginId")["uniqueId"])
            return {"id": a["id"], "pluginIndex": len(t["plugins"]) - 1}
        if name == "plugin_get_description":
            return {"parameters": self._params(a["id"], a["pluginIndex"])}
        if name == "plugin_set_parameter_by_index_value":
            if not 0 <= a["parameterIndex"] < len(self._params(a["id"], a["pluginIndex"])):
                raise RuntimeError("Invalid parameter index")
            return {"ok": True}
        if name == "plugin_remove":
            self._params(a["id"], a["pluginIndex"])
            self._track(a["id"])["plugins"].pop(a["pluginIndex"])
            return {"ok": True}
        if name == "track_remove":
            self._track(a["track_id"])
            del self.tracks[a["track_id"]]
            self.macros.pop(a["track_id"], None)               # its racks and macros go with it, as on the engine
            self.racks = {r: t for r, t in self.racks.items() if t != a["track_id"]}
            return {"removed": True}
        if name == "rack_create":
            for i in a["plugin_indices"]:
                self._params(a["track_id"], i)
            rid = f"r-{a['track_id']}-{len(self.racks) + 1}"
            self.racks[rid] = a["track_id"]
            return {"rackId": rid}
        if name == "rack_delete":
            self.racks.pop(a["rack_id"])
            return {"ok": True}
        if name == "macro_map":
            params = self._params(a["track_id"], a["plugin_index"])
            if not 0 <= a.get("parameter_index", 0) < len(params):
                raise RuntimeError("Invalid parameter index")
            bank = self.macros.setdefault(a["track_id"], {})
            mid = f"m{a['macro_index']}_{len(bank.get(a['macro_index'], [])) + 1}"
            bank.setdefault(a["macro_index"], []).append({"mappingId": mid})
            return {"mappingId": mid, "macroIndex": a["macro_index"]}
        if name == "macro_unmap":
            bank = self.macros.get(a["track_id"], {})
            bank[a["macro_index"]] = [t for t in bank.get(a["macro_index"], []) if t["mappingId"] != a["mapping_id"]]
            return {"ok": True}
        if name == "macro_list":
            bank = self.macros.get(a["track_id"], {})
            return {"macros": [{"index": i, "targets": list(bank.get(i, []))} for i in range(8)]}
        return {"ok": True}

    def leftovers(self) -> dict[str, Any]:
        return {"tracks": sorted(self.tracks), "racks": sorted(self.racks),
                "mapped": sum(len(v) for b in self.macros.values() for v in b.values())}


class StoreAiRegistryTests(unittest.TestCase):
    def test_quality_gate_dedup_paid_and_platform_honesty(self) -> None:
        # Zero network calls while querying Store registry
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("no network calls allowed")):
            res = AIR.recommend_for_intent(
                "heavy dubstep growl wavetable bass",
                feature="custom_instrument",
                installed_names=[],
                platform="macos_arm64",
            )
            self.assertTrue(res["ok"])
            self.assertGreaterEqual(res["total_catalogue_items"], 50)
            self.assertTrue(res["store_install_supported"])
            self.assertGreaterEqual(len(res["recommended"]), 1)
            for item in res["recommended"]:
                self.assertGreaterEqual(item["rating"], AIR.DEFAULT_MIN_RATING)
                self.assertGreaterEqual(item["popularity"], AIR.DEFAULT_MIN_POPULARITY)
                self.assertFalse(item["installed"])
                self.assertTrue(item["free"])
                self.assertFalse(item["paid"])
                self.assertTrue(item["installable"])

            # Deduplicates already-installed plug-ins
            top_name = res["recommended"][0]["name"]
            res_inst = AIR.recommend_for_intent(
                "heavy dubstep growl wavetable bass",
                feature="custom_instrument",
                installed_names=[top_name],
                platform="macos_arm64",
            )
            rec_names = [x["name"] for x in res_inst["recommended"]]
            already_names = [x["name"] for x in res_inst["already_installed_matches"]]
            self.assertNotIn(top_name, rec_names)
            self.assertIn(top_name, already_names)

            # On Windows, Store one-click install is Mac-only: never silently suggest unavailable installs
            res_win = AIR.recommend_for_intent(
                "heavy dubstep growl wavetable bass",
                feature="custom_instrument",
                installed_names=[],
                platform="windows",
            )
            self.assertFalse(res_win["store_install_supported"])
            self.assertEqual(res_win["recommended"], [])
            self.assertIn("Mac-only", res_win["platform_note"])

    def test_dynamic_catalogue_filters_low_rated_paid_unavailable_and_incompatible(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hypnomix-aireg-") as td:
            cat_file = Path(td) / "catalogue.json"
            cat_file.write_text(
                json.dumps({
                    "schema": 1,
                    "version": "2026.12.21",
                    "items": [
                        {
                            "id": "nova-wavetable",
                            "name": "Nova Wavetable",
                            "kind": "synth",
                            "vendor": "OpenDSP",
                            "licence": "MIT",
                            "open_source": True,
                            "formats": ["CLAP", "VST3"],
                            "macos_arm64": True,
                            "homepage": "https://example.org/nova",
                            "about": "High-definition wavetable synth for dubstep growl basses.",
                            "source": {"type": "url", "url": "https://example.org/nova.zip", "version": "1.0"},
                            "method": "bundles",
                            "tags": ["synth", "wavetable", "dubstep"],
                            "rating": 4.9,
                            "popularity": 94,
                        },
                        {
                            "id": "paid-wavetable",
                            "name": "Paid Wavetable",
                            "kind": "synth",
                            "vendor": "PayCo",
                            "licence": "commercial",
                            "paid": True,
                            "price": "$199",
                            "open_source": False,
                            "formats": ["VST3"],
                            "macos_arm64": True,
                            "homepage": "https://example.org/paid",
                            "about": "Commercial wavetable dubstep synth.",
                            "source": {"type": "url", "url": "https://example.org/paid.zip", "version": "1.0"},
                            "method": "bundles",
                            "tags": ["synth", "wavetable", "dubstep"],
                            "rating": 4.9,
                            "popularity": 98,
                        },
                        {
                            "id": "unavailable-wavetable",
                            "name": "Unavailable Wavetable",
                            "kind": "synth",
                            "vendor": "GoneCo",
                            "licence": "MIT",
                            "open_source": True,
                            "available": False,
                            "formats": ["VST3"],
                            "macos_arm64": True,
                            "homepage": "https://example.org/unavail",
                            "about": "Unavailable wavetable dubstep synth.",
                            "source": {"type": "url", "url": "https://example.org/u.zip", "version": "1.0"},
                            "method": "bundles",
                            "tags": ["synth", "wavetable", "dubstep"],
                            "rating": 4.9,
                            "popularity": 96,
                        },
                        {
                            "id": "mediocre-synth",
                            "name": "Mediocre Synth",
                            "kind": "synth",
                            "vendor": "Demo",
                            "licence": "MIT",
                            "open_source": True,
                            "formats": ["VST3"],
                            "macos_arm64": True,
                            "homepage": "https://example.org/med",
                            "about": "Wavetable dubstep synth.",
                            "source": {"type": "url", "url": "https://example.org/med.zip", "version": "1.0"},
                            "method": "bundles",
                            "tags": ["synth", "wavetable", "dubstep"],
                            "rating": 3.8,
                            "popularity": 45,
                        },
                        {
                            "id": "intel-only-synth",
                            "name": "Intel Only Synth",
                            "kind": "synth",
                            "vendor": "Legacy",
                            "licence": "MIT",
                            "open_source": True,
                            "formats": ["VST3"],
                            "macos_arm64": False,
                            "homepage": "https://example.org/intel",
                            "about": "Wavetable dubstep synth.",
                            "source": {"type": "url", "url": "https://example.org/intel.zip", "version": "1.0"},
                            "method": "bundles",
                            "tags": ["synth", "wavetable", "dubstep"],
                            "rating": 4.9,
                            "popularity": 95,
                        },
                    ],
                }),
                encoding="utf-8",
            )
            dyn = AIR.recommend_for_intent(
                "dubstep wavetable bass",
                feature="custom_instrument",
                platform="macos_arm64",
                catalogue_path=cat_file,
            )
            self.assertEqual([x["id"] for x in dyn["recommended"]], ["nova-wavetable"])

            # If caller explicitly requests allow_paid=True, paid item must be marked paid=True and installable=False
            dyn_paid = AIR.recommend_for_intent(
                "dubstep wavetable bass",
                feature="custom_instrument",
                platform="macos_arm64",
                allow_paid=True,
                catalogue_path=cat_file,
            )
            paid_hits = [x for x in dyn_paid["recommended"] if x["id"] == "paid-wavetable"]
            self.assertEqual(len(paid_hits), 1)
            self.assertTrue(paid_hits[0]["paid"])
            self.assertFalse(paid_hits[0]["installable"])
            self.assertIn("Paid", paid_hits[0]["availability_note"])


class CustomDeviceBuilderTests(unittest.TestCase):
    def test_plan_build_persistence_and_rest_routes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hypnomix-cdb-") as td, \
                mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": td}):
            # Quality priority prompts for top-rated free Store upgrades on macOS arm64
            plan_q = DCD.plan_custom_device(
                "Create a dirty talking dubstep wobble bass",
                kind="instrument_rack",
                installed_plugins=[],
                quality_priority="quality",
                key="F minor",
                platform="macos_arm64",
            )
            self.assertTrue(plan_q["ok"])
            self.assertEqual(plan_q["archetype_id"], "dubstep_growl")
            self.assertEqual(len(plan_q["macros"]), 8)
            self.assertGreaterEqual(len(plan_q["audition_notes"]), 4)
            self.assertTrue(plan_q["store_upgrade"]["prompt_user"])
            self.assertTrue(all(o["rating"] >= 4.6 and o["free"] and o["installable"] for o in plan_q["store_upgrade"]["offers"]))

            # Fast priority (decline) skips Store completely and works offline
            with mock.patch("urllib.request.urlopen", side_effect=AssertionError("offline fast mode must not touch network")):
                plan_fast = DCD.plan_custom_device(
                    "Create a dirty talking dubstep wobble bass",
                    kind="instrument_rack",
                    installed_plugins=[],
                    quality_priority="fast",
                    platform="macos_arm64",
                )
            self.assertFalse(plan_fast["store_upgrade"]["prompt_user"])
            self.assertEqual(plan_fast["store_upgrade"]["offers"], [])
            self.assertEqual(len(plan_fast["macros"]), 8)

            # Windows platform never prompts unavailable Mac-only Store installs
            plan_win = DCD.plan_custom_device(
                "Create a dirty talking dubstep wobble bass",
                kind="instrument_rack",
                installed_plugins=[],
                quality_priority="quality",
                platform="windows",
            )
            self.assertFalse(plan_win["store_upgrade"]["prompt_user"])
            self.assertIn("Mac-only", plan_win["store_upgrade"]["platform_note"])

            # Build against fake live engine
            eng = _FakeEngine(connected=True)
            res = DCD.build_custom_device({"plan": plan_q}, engine=eng, save_to_library=True)
            self.assertTrue(res["ok"])
            self.assertTrue(res["applied_to_engine"])
            self.assertTrue(res["built"])
            self.assertIn(res["track_id"], eng.tracks)
            self.assertTrue(res["created_track"])
            self.assertIn(res["rack_id"], eng.racks)
            self.assertEqual(len(res["added_devices"]), len(plan_q["devices"]))
            self.assertTrue(all(d["loaded"] for d in res["added_devices"]))
            self.assertEqual(sum(1 for m in res["mapped_macros"] if m["mapped"]), 8)

            # Persisted in daw_chains with kind + macros + audition_notes + export/import round-trip
            saved = res["saved_chain"]
            self.assertIsNotNone(saved)
            self.assertEqual(saved["kind"], "instrument_rack")
            self.assertEqual(len(saved["macros"]), 8)
            self.assertGreaterEqual(len(saved["audition_notes"]), 4)

            listed = FXC.list_chains()
            found = [c for c in listed["chains"] if c["id"] == saved["id"]]
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["kind"], "instrument_rack")
            self.assertEqual(len(found[0]["macros"]), 8)

            bundle = FXC.export_chains([saved["id"]])
            self.assertEqual(bundle["chains"][0]["kind"], "instrument_rack")
            self.assertEqual(len(bundle["chains"][0]["macros"]), 8)

            # Offline build (no engine) saves cleanly to Library
            off_res = DCD.build_custom_device({"plan": plan_fast}, engine=None, save_to_library=True)
            self.assertTrue(off_res["ok"])
            self.assertFalse(off_res["applied_to_engine"])
            self.assertFalse(off_res["built"])
            self.assertIn("nothing was put on a track", off_res["offline_note"])
            self.assertIsNotNone(off_res["saved_chain"])

            # Studio control actions route cleanly
            self.assertTrue(DAT.is_read_only("store_recommend_tools"))
            self.assertTrue(DAT.is_read_only("custom_device_plan"))
            self.assertFalse(DAT.is_read_only("custom_device_build"))

            # The Store always uses this computer's platform, never one the caller names, and its
            # installable offers are Mac-only, so pin a Mac host: on a Windows runner this came back empty.
            with mock.patch.object(AIR, "_detect_platform", lambda override=None: "macos_arm64"):
                sc_rec = DAT.execute("store_recommend_tools", {"prompt": "warm vintage tape reverb", "feature": "custom_fx", "platform": "macos_arm64"}, engine=eng)
            self.assertTrue(sc_rec["ok"])
            self.assertGreaterEqual(len(sc_rec["recommended"]), 1)

            sc_plan = DAT.execute("custom_device_plan", {"prompt": "classic 80s analog poly synth", "platform": "macos_arm64"}, engine=eng)
            self.assertTrue(sc_plan["ok"])
            self.assertEqual(sc_plan["archetype_id"], "classic_analog_synth")

            # REST routes
            st_a, body_a = DCD.handle("GET", "/api/daw/custom-device/archetypes", {}, engine=eng)
            self.assertEqual(st_a, 200)
            self.assertEqual(len(body_a["archetypes"]), 13)

            st_p, body_p = DCD.handle("POST", "/api/daw/custom-device/plan", {"prompt": "acid 303 bass", "quality_priority": "fast"}, engine=eng)
            self.assertEqual(st_p, 200)
            self.assertEqual(body_p["archetype_id"], "acid_303_bass")

    def test_verify_and_refine_metrics(self) -> None:
        ok_res = DCD.verify_and_refine_metrics({"rms_db": -16.0, "peak_db": -3.2})
        self.assertEqual(ok_res["status"], "pass")
        quiet_res = DCD.verify_and_refine_metrics({"rms_db": -68.0, "peak_db": -55.0})
        self.assertEqual(quiet_res["status"], "refine")
        self.assertEqual(quiet_res["adjustments"][0]["action"], "raise_filter_and_gain")
        clip_res = DCD.verify_and_refine_metrics({"rms_db": -6.0, "peak_db": 0.4})
        self.assertEqual(clip_res["status"], "refine")
        self.assertEqual(clip_res["adjustments"][0]["action"], "trim_output_headroom")


class CustomDeviceEngineContractTests(unittest.TestCase):
    """The build against an engine that answers like the real one (see _FakeEngine). Each test failed on d594d2d4."""

    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory(prefix="hypnomix-cdb-")
        self._env = mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": self._td.name,
                                                 "HYPNOMIX_HOME": os.path.join(self._td.name, "hm")})
        self._env.start()

    def tearDown(self) -> None:
        self._env.stop()
        self._td.cleanup()

    def _user_chains(self) -> list[dict[str, Any]]:
        return [c for c in FXC.list_chains()["chains"] if not c.get("builtin")]

    def _build(self, eng: _FakeEngine, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        return DCD.handle("POST", "/api/daw/custom-device/build", body, engine=eng)

    def test_every_archetype_builds_with_the_engines_own_argument_names(self) -> None:
        # B1: on d594d2d4 instrument_set lacked `instrument`, its fallback lacked `type`, rack_create/macro_map used
        # camelCase names, macro_map sent `label`: a 500 after a track was already made.
        for arch in DCD.ARCHETYPES:
            with self.subTest(arch=arch["id"]):
                eng = _FakeEngine()
                body: dict[str, Any] = {"archetype_id": arch["id"], "prompt": arch["name"], "quality_priority": "fast"}
                if arch["kind"] == "fx_rack":
                    body["track_id"] = eng.add_track("Lead Vocal", ("urn:ardour:a-comp#stereo",))
                st, res = self._build(eng, body)
                self.assertEqual(st, 200, res.get("error"))
                self.assertTrue(res["built"])
                self.assertEqual(res["summary"], f"{len(arch['devices'])} of {len(arch['devices'])} devices loaded, "
                                                 "8 of 8 knobs connected")
                self.assertEqual(res["skipped_params"], [])
                used = {n for n, _ in eng.calls}
                self.assertTrue({"rack_create", "macro_map", "macro_set", "macro_list"} <= used)
                self.assertNotIn("instrument_set", used)          # a new track gets its instrument from track_add_midi

    def test_failure_halfway_removes_the_new_track_and_saves_nothing(self) -> None:
        # B2: on d594d2d4 macro_map errors were swallowed, the result said ok and the Library got a copy each try.
        eng = _FakeEngine()

        def refuse(a: dict[str, Any]) -> None:
            if a["macro_index"] == 3:
                raise RuntimeError("Invalid parameter index")
        eng.hooks["macro_map"] = refuse
        before = eng.leftovers()
        for _ in range(3):                                         # retrying never stacks tracks or Library entries
            st, res = self._build(eng, {"prompt": "acid 303 bass", "quality_priority": "fast"})
            self.assertEqual(st, 422)
            self.assertFalse(res["ok"])
            self.assertFalse(res["built"])
            self.assertIn("Not built", res["error"])
            self.assertIn("3 of 8 knobs connected", res["error"])
            self.assertIn("Nothing was left behind", res["error"])
            self.assertEqual(eng.leftovers(), before)
        self.assertEqual(self._user_chains(), [])

    def test_failed_effect_leaves_the_users_own_track_as_it_was(self) -> None:
        eng = _FakeEngine()
        vox = eng.add_track("Vox", ("urn:ardour:a-comp#stereo",))
        eng.hooks["macro_list"] = lambda a: ({"structuredContent": {"macros": []}}
                                             if not any(n == "macro_set" for n, _ in eng.calls) else
                                             {"structuredContent": {"macros": [{"index": 0, "targets": []}]}})
        st, res = self._build(eng, {"prompt": "lush vocal reverb fx rack", "track_id": vox, "quality_priority": "fast"})
        self.assertEqual(st, 422)
        self.assertIn("does not show its target when read back", res["error"])
        self.assertEqual(eng.tracks[vox]["plugins"], ["urn:ardour:a-comp#stereo"])
        self.assertEqual(eng.leftovers()["racks"], [])
        self.assertEqual(eng.leftovers()["mapped"], 0)
        self.assertTrue(all(c["ok"] for c in res["cleanup"]))
        self.assertEqual(self._user_chains(), [])

    def test_an_effect_needs_a_track_and_never_lands_on_the_first_one(self) -> None:
        # S1: on d594d2d4 an effect with no track went onto the first non-master track without a word.
        eng = _FakeEngine()
        lead = eng.add_track("Lead Vocal")
        st, res = self._build(eng, {"prompt": "lush vocal reverb fx rack", "quality_priority": "fast"})
        self.assertEqual(st, 400)
        self.assertIn("Pick the track for this effect first", res["error"])
        self.assertEqual(eng.tracks[lead]["plugins"], [])

    def test_an_effect_on_a_track_whose_macros_are_in_use_is_refused_before_anything_changes(self) -> None:
        eng = _FakeEngine()
        tid = eng.add_track("Bass", ("urn:ardour:a-eq",))
        eng.macros[tid] = {0: [{"mappingId": "m0_1"}]}
        st, res = self._build(eng, {"prompt": "dubstep wobble fx rack", "track_id": tid, "quality_priority": "fast"})
        self.assertEqual(st, 400)
        self.assertIn("Macro knobs are already in use", res["error"])
        self.assertEqual(eng.tracks[tid]["plugins"], ["urn:ardour:a-eq"])

    def test_a_reply_that_is_not_an_object_is_a_plain_error_not_a_500(self) -> None:
        # S2: on d594d2d4 a list or a string from the engine raised AttributeError -> 500.
        for tool, reply in (("track_add_midi", ["401"]), ("plugin_list_available", "plugins"),
                            ("rack_create", {"structuredContent": ["r-1"]})):
            with self.subTest(tool=tool):
                eng = _FakeEngine()
                eng.hooks[tool] = lambda a, reply=reply: reply
                before = eng.leftovers()
                st, res = self._build(eng, {"prompt": "classic analog poly synth", "quality_priority": "fast"})
                self.assertEqual(st, 422, res)
                self.assertIn("could not read", res["error"])
                self.assertEqual(eng.leftovers(), before)
                self.assertEqual(self._user_chains(), [])

    def test_a_device_the_engine_does_not_have_builds_nothing(self) -> None:
        eng = _FakeEngine(plugins=[p for p in _BUILTIN["plugins"] if p["name"] != "ACE Reverb"])
        st, res = self._build(eng, {"prompt": "warm chorus pad", "quality_priority": "fast"})
        self.assertEqual(st, 422)
        self.assertIn("does not have ACE Reverb", res["error"])
        self.assertEqual([n for n, _ in eng.calls], ["plugin_list_available"])

    def test_a_stuck_plugin_times_out_in_plain_words_and_is_cleaned_up(self) -> None:
        # S6: on d594d2d4 each of 40+ calls had its own 20 s limit and there was no overall one.
        import time as _t
        eng = _FakeEngine()
        eng.hooks["plugin_get_description"] = lambda a: _t.sleep(0.15)
        before = eng.leftovers()
        with mock.patch.object(DCD, "BUILD_DEADLINE_SEC", 0.4):
            st, res = self._build(eng, {"prompt": "trance supersaw lead", "quality_priority": "fast"})
        self.assertEqual(st, 422)
        self.assertIn("took too long", res["error"])
        self.assertEqual(eng.leftovers(), before)

    def test_a_plan_without_kind_or_devices_is_a_400(self) -> None:
        # N2: on d594d2d4 {"plan": {"name": "x"}} raised KeyError 'kind' -> 500.
        for plan in ({"name": "x"}, {"name": "x", "kind": "fx_rack"}, {"name": "x", "kind": "instrument_rack",
                                                                       "devices": [{"name": "ACE EQ", "role": "fx"}]}):
            st, res = self._build(_FakeEngine(), {"plan": plan, "track_id": "101"})
            self.assertEqual(st, 400, res)

    def test_building_the_same_device_again_updates_its_library_entry(self) -> None:
        eng = _FakeEngine()
        for _ in range(2):
            st, res = self._build(eng, {"prompt": "acid 303 bass", "name": "My Acid", "quality_priority": "fast"})
            self.assertEqual(st, 200, res.get("error"))
        self.assertEqual([c["name"] for c in self._user_chains()], ["My Acid"])

    def test_a_library_that_cannot_save_still_says_built(self) -> None:
        # review r2 S2: the build had finished on the engine, then a full Library made the reply a failure, so the user
        # built it again and got another track each time
        eng = _FakeEngine()
        tracks_before = len(eng.leftovers()["tracks"])
        with mock.patch.object(DCD, "_save_plan_to_library", side_effect=ValueError("the library is full (500 chains)")):
            st, res = self._build(eng, {"prompt": "acid 303 bass", "quality_priority": "fast"})
            via_assistant = DAT.execute("custom_device_build", {"prompt": "acid 303 bass", "quality_priority": "fast"},
                                        engine=eng)
        self.assertEqual(st, 200, res.get("error"))
        self.assertTrue(res["built"])
        self.assertIsNone(res["saved_chain"])
        self.assertIn("not saved to your Library: the library is full", res["library_note"])
        self.assertTrue(via_assistant["built"], via_assistant)
        self.assertEqual(self._user_chains(), [])
        self.assertEqual(len(eng.leftovers()["tracks"]), tracks_before + 2, "each build kept its track (it is built)")

    def test_an_installed_synth_is_offered_never_swapped_in(self) -> None:
        # S4: on d594d2d4 OB-Xd replaced the instrument while 4 of the 8 knobs still pointed at the old one.
        plan = DCD.plan_custom_device("warm analog poly synth", installed_plugins=["Surge XT", "OB-Xd"])
        self.assertEqual(plan["devices"][0]["name"], "HypnoMix Synth")
        self.assertIsNone(plan["upgraded_with_installed"])
        self.assertTrue(plan["installed_instrument_options"])
        names = {d["name"] for d in plan["devices"]}
        self.assertTrue(all(m["target_device"] in names for m in plan["macros"]))

    def test_store_plugins_already_installed_are_recognised(self) -> None:
        # S5: on d594d2d4 SI.installed() did not exist, so nothing ever counted as installed.
        sd = Path(os.environ["HYPNOMIX_HOME"]) / "store"
        sd.mkdir(parents=True)
        (sd / "manifest.json").write_text(json.dumps({"items": {"surge-xt": {"paths": []}}}), encoding="utf-8")
        with mock.patch("hypnomix.store.install.root", return_value=None):
            self.assertIn("surge-xt", AIR._store_installed_ids())

    def test_the_page_cannot_choose_the_platform(self) -> None:
        # N3: on d594d2d4 the page or the Assistant could say "macos_arm64" on Windows and get install offers.
        here = AIR._detect_platform(None)
        other = "windows" if here.startswith("macos") else "macos_arm64"
        _, mine = DCD.handle("POST", "/api/daw/custom-device/plan", {"prompt": "dubstep growl bass"})
        _, spoof = DCD.handle("POST", "/api/daw/custom-device/plan", {"prompt": "dubstep growl bass", "platform": other})
        self.assertEqual(spoof["store_upgrade"]["store_install_supported"], mine["store_upgrade"]["store_install_supported"])
        self.assertEqual(spoof["store_upgrade"]["prompt_user"], mine["store_upgrade"]["prompt_user"])

    def test_the_assistant_hears_a_failed_build_as_a_failure(self) -> None:
        eng = _FakeEngine()
        eng.hooks["rack_create"] = lambda a: (_ for _ in ()).throw(RuntimeError("Invalid plugin index"))
        res = DAT.execute("custom_device_build", {"prompt": "acid 303 bass", "quality_priority": "fast"}, engine=eng)
        self.assertFalse(res["ok"])
        self.assertFalse(res["built"])
        self.assertIn("Not built", res["error"])


class NoControllerAutoMapClaimTests(unittest.TestCase):
    """B3: controller auto-map never moved an engine parameter, so it is out of
    this release. Nothing in the app may claim a controller was mapped."""

    JS = ROOT / "hypnomix" / "app" / "daw" / "js"

    def test_controller_auto_map_is_gone_from_the_app(self):
        self.assertFalse((self.JS / "controller_profiles.js").exists())
        index = (ROOT / "hypnomix" / "app" / "daw" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("controller_profiles.js", index)
        for name in ("command_palette.js", "custom_device_builder.js", "browser.js"):
            text = (self.JS / name).read_text(encoding="utf-8")
            with self.subTest(file=name):
                self.assertNotIn("Auto-mapped", text)
                self.assertNotIn("autoMapController", text)
                self.assertNotIn("controllerProfiles", text)
                self.assertNotIn("Quick Learn", text)

    def test_the_wiki_does_not_promise_auto_map(self):
        wiki = (ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html").read_text(encoding="utf-8")
        for phrase in ("Auto-Mapping", "auto-map", "Quick Learn", "Pick-Up"):
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase, wiki)


if __name__ == "__main__":
    unittest.main()
