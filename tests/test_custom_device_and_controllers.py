"""Unit tests for dynamic Store AI Registry, Custom MIDI Instrument/FX Builder, and verified Controller Profiles."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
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
PROFILES_JS = ROOT / "hypnomix" / "app" / "daw" / "js" / "controller_profiles.js"


class _FakeEngine:
    def __init__(self, connected: bool = True) -> None:
        self._connected = connected
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._next_idx = 0

    def connected(self) -> bool:
        return self._connected

    def tools(self) -> list[dict[str, Any]]:
        return [{"name": "plugin_list_available", "description": "list plugins"}]

    def call(self, method: str, payload: dict[str, Any], timeout: float = 20.0) -> dict[str, Any]:
        assert method == "tools/call"
        name = payload["name"]
        args = dict(payload.get("arguments") or {})
        self.calls.append((name, args))

        if name == "plugin_list_available":
            return {"structuredContent": {"plugins": [
                {"name": "HypnoBass", "uniqueId": "urn:hypnomix:bass", "type": "clap"},
                {"name": "HypnoMix Dubstep", "uniqueId": "HypnoMix Dubstep", "type": "lua"},
                {"name": "ACE EQ", "uniqueId": "urn:ardour:a-eq", "type": "lv2"},
                {"name": "ACE Delay", "uniqueId": "urn:ardour:a-delay", "type": "lv2"},
                {"name": "ACE Reverb", "uniqueId": "urn:ardour:a-reverb", "type": "lv2"},
            ]}}
        if name == "track_add_midi":
            return {"structuredContent": {"id": "401", "name": args.get("name", "MIDI 1")}}
        if name == "instrument_set":
            self._next_idx = 0
            return {"structuredContent": {"pluginIndex": 0}}
        if name in ("plugin_add_by_unique_id", "plugin_add"):
            self._next_idx += 1
            return {"structuredContent": {"pluginIndex": self._next_idx}}
        if name == "plugin_get_description":
            pidx = int(args.get("pluginIndex", 0))
            if pidx == 0:
                return {"structuredContent": {"parameters": [
                    {"index": 0, "label": "Drive", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 1, "label": "Sub", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 2, "label": "Cutoff", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 3, "label": "Resonance", "lower": 0.0, "upper": 1.0, "isInput": True},
                ]}}
            if pidx == 1:
                return {"structuredContent": {"parameters": [
                    {"index": 0, "label": "Wobble", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 1, "label": "Formant", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 2, "label": "Vowel", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 3, "label": "Grit", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 4, "label": "OTT", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 5, "label": "Sub Weight", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 6, "label": "Comb", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 7, "label": "Dub Delay", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 8, "label": "Mix", "lower": 0.0, "upper": 1.0, "isInput": True},
                ]}}
            return {"structuredContent": {"parameters": [
                {"index": 0, "label": "High Pass", "lower": 0.0, "upper": 1.0, "isInput": True},
                {"index": 1, "label": "High Pass Frequency", "lower": 20.0, "upper": 500.0, "isInput": True},
                {"index": 2, "label": "Gain 1", "lower": -12.0, "upper": 12.0, "isInput": True},
                {"index": 3, "label": "Gain 3", "lower": -12.0, "upper": 12.0, "isInput": True},
            ]}}
        if name == "plugin_set_parameter_by_index_value":
            return {"structuredContent": {"ok": True}}
        if name == "rack_create":
            return {"structuredContent": {"rack_id": "rack-401"}}
        if name == "macro_map":
            return {"structuredContent": {"ok": True}}
        if name == "track_set_rec_enable":
            return {"structuredContent": {"ok": True}}
        return {"structuredContent": {"ok": True}}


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
            self.assertEqual(res["track_id"], "401")
            self.assertTrue(res["created_track"])
            self.assertEqual(res["rack_id"], "rack-401")
            self.assertEqual(len(res["added_devices"]), 3)
            self.assertTrue(all(d["loaded"] for d in res["added_devices"]))
            self.assertGreaterEqual(sum(1 for m in res["mapped_macros"] if m["mapped"]), 7)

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
            self.assertIsNotNone(off_res["saved_chain"])

            # Studio control actions route cleanly
            self.assertTrue(DAT.is_read_only("store_recommend_tools"))
            self.assertTrue(DAT.is_read_only("custom_device_plan"))
            self.assertFalse(DAT.is_read_only("custom_device_build"))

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


class VerifiedControllerProfilesTests(unittest.TestCase):
    def test_only_verified_profiles_ship_and_automap_wires_distinct_macros_and_quick_learn(self) -> None:
        if not shutil.which("node"):
            self.skipTest("node not installed")
        script = r"""
const fs = require('fs');
const vm = require('vm');
const listeners = {};
const bindings = [];
let takeover = 'none';
const sandbox = {
  window: {},
  globalThis: {},
  localStorage: {
    _m: {},
    getItem(k) { return Object.prototype.hasOwnProperty.call(this._m, k) ? this._m[k] : null; },
    setItem(k, v) { this._m[k] = String(v); },
  },
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
sandbox.HX = {
  on(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); return () => { listeners[ev] = (listeners[ev] || []).filter((x) => x !== fn); }; },
  emit(ev, data) { (listeners[ev] || []).slice().forEach((fn) => fn(data)); },
  midiMap: {
    setTakeoverMode(m) { takeover = m; },
    getTakeoverMode() { return takeover; },
    listBindings() { return bindings.slice(); },
    addBinding(b) { const item = Object.assign({ id: 'b-' + bindings.length }, b); bindings.push(item); return item; },
    removeBinding(id) { const idx = bindings.findIndex((x) => x.id === id); if (idx >= 0) bindings.splice(idx, 1); },
    syncMappedBadges() {},
    getPorts() { return { inputs: [] }; },
  },
};
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);
const cp = sandbox.HX.controllerProfiles;
const ids = cp.PROFILES.map((p) => p.id);

// Verify Launch Control XL channel 8 (MIDI Ch 9) and X-Touch Mini channel 10 (MIDI Ch 11)
const lcxl = cp.PROFILES.find((p) => p.id === 'novation_launch_control');
const xtm = cp.PROFILES.find((p) => p.id === 'xtouch_mini');

// Verify unverified profiles are removed and narrowed regexes do not mis-match mk2/Key25/MiniLab mkII
const removedIds = ['akai_mpk_full', 'akai_lpd8', 'arturia_beatstep', 'novation_launchkey', 'novation_launchpad', 'korg_keystage', 'pioneer_ddj', 'roland_a_series', 'nektar_impact'];
const removedPresent = removedIds.filter((id) => ids.includes(id));

// Verify autoMapController binds distinct macro keys [0,0]..[0,7] and bipolar filter_pos [-1, 1]
const mapRes = cp.autoMapController({ profileId: 'akai_mpk_mini', mapMacros: true, mapDj: true, djRack: 'entrancer' });
const macroBinds = bindings.filter((b) => b.targetKind === 'macro');
const djFilter = bindings.find((b) => b.targetKind === 'dj' && b.param === 'filter_pos');

// Verify Quick Learn receives real midi_map.js 'midi-activity' CC events
let learned = null;
cp.startQuickLearn('Boutique Synth Box', { count: 4, onDone: (r) => { learned = r; } });
[102, 103, 104, 105].forEach((cc) => sandbox.HX.emit('midi-activity', { status: 0xb0, ch: 0, d1: cc, d2: 64, portName: 'Boutique Synth Box' }));

console.log(JSON.stringify({
  count: ids.length,
  removedPresent,
  lcxlChannel: lcxl && lcxl.channel,
  xtmChannel: xtm && xtm.channel,
  xtmFaders: xtm && xtm.faderCCs,
  matchMpk3: (cp.matchPortName('MPK mini 3') || {}).id || null,
  matchMpk2: (cp.matchPortName('MPK mini mk2') || {}).id || null,
  matchMiniLab3: (cp.matchPortName('Minilab3 MIDI') || {}).id || null,
  matchMiniLab2: (cp.matchPortName('Arturia MiniLab mkII') || {}).id || null,
  matchApcMini: (cp.matchPortName('APC mini') || {}).id || null,
  matchApcKey: (cp.matchPortName('APC Key 25') || {}).id || null,
  macroKeys: macroBinds.map((b) => b.key),
  djFilterRange: djFilter ? [djFilter.min, djFilter.max] : null,
  takeover,
  mapOk: mapRes.ok,
  learnedCcs: learned && learned.profile ? learned.profile.knobCCs : null,
}));
"""
        proc = subprocess.run(
            ["node", "-e", script, str(PROFILES_JS)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
            timeout=30,
        )
        out = json.loads(proc.stdout)
        self.assertEqual(out["count"], 15, out)
        self.assertEqual(out["removedPresent"], [], out)
        self.assertEqual(out["lcxlChannel"], 8, out)
        self.assertEqual(out["xtmChannel"], 10, out)
        self.assertEqual(out["xtmFaders"], [], out)
        self.assertEqual(out["matchMpk3"], "akai_mpk_mini", out)
        self.assertIsNone(out["matchMpk2"], out)
        self.assertEqual(out["matchMiniLab3"], "arturia_minilab", out)
        self.assertIsNone(out["matchMiniLab2"], out)
        self.assertEqual(out["matchApcMini"], "akai_apc_mini", out)
        self.assertIsNone(out["matchApcKey"], out)
        self.assertEqual(out["macroKeys"], [[0, i] for i in range(8)], out)
        self.assertEqual(out["djFilterRange"], [-1, 1], out)
        self.assertEqual(out["takeover"], "pickup", out)
        self.assertEqual(out["learnedCcs"], [102, 103, 104, 105], out)


if __name__ == "__main__":
    unittest.main()
