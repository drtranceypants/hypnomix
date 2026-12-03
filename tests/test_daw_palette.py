"""Tests for hypnomix.app.daw_palette (Cross-DAW Smart Plugin & Synth Palette Advisor)."""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path


from hypnomix.app import daw_palette as DP


def _make_installed(keys: list[str], ableton_edition: str | None = None) -> dict:
    """Build a deterministic mock `installed` dict matching `scan_installed_plugins()`."""
    by_key: dict[str, dict] = {}
    spec_by_key = {s["key"]: s for s in DP._PLUGIN_SPECS}
    for k in keys:
        spec = spec_by_key[k]
        by_key[k] = {
            "key": k,
            "name": spec["name"],
            "formats": ["VST3"],
            "tier": spec["tier"],
            "licensed": spec["licensed"],
            "category": spec["category"],
            "path": f"/mock/VST3/{spec['name']}.vst3",
        }
    if ableton_edition:
        akey = "ableton_live_suite" if "suite" in ableton_edition.lower() else "ableton_live"
        by_key[akey] = {
            "key": akey,
            "name": ableton_edition,
            "formats": ["DAW"],
            "tier": "licensed",
            "licensed": True,
            "category": "daw",
            "path": f"/Applications/{ableton_edition}.app",
        }
    return {
        "plugins": list(by_key.values()),
        "ableton_edition": ableton_edition,
        "models": {},
        "by_key": by_key,
    }


class DawPaletteTests(unittest.TestCase):
    def _tmp(self):
        td = tempfile.TemporaryDirectory(prefix="hypnomix-")
        self.addCleanup(td.cleanup)
        return Path(td.name)

    def _setattr(self, obj, name, value):
        p = mock.patch.object(obj, name, value)
        p.start()
        self.addCleanup(p.stop)

    def _setenv(self, name, value):
        p = mock.patch.dict(os.environ, {name: value})
        p.start()
        self.addCleanup(p.stop)

    # ---------------------------------------------------------------------------
    # 1. Catalog & Schema Completeness
    # ---------------------------------------------------------------------------

    def test_free_plugin_catalog_required_entries_and_schema(self):
        required = {
            "vital",
            "surge_xt",
            "supermassive",
            "freq_echo",
            "filt_r",
            "gate_12",
            "chow_tape_model",
            "dexed",
            "ob_xd",
            "ott",
            "vinyl",
            "chow_kick",
        }
        assert required.issubset(set(DP.FREE_PLUGIN_CATALOG.keys()))
        for pid, entry in DP.FREE_PLUGIN_CATALOG.items():
            assert entry["id"] == pid
            assert entry["name"]
            assert entry["license"]
            assert entry["url"].startswith("https://")
            assert isinstance(entry["roles"], list) and entry["roles"]
            assert set(entry["roles"]).issubset(set(DP.SOUND_ROLES))
            assert isinstance(entry["genres"], list) and entry["genres"]
            assert set(entry["genres"]).issubset(set(DP.GENRE_IDS))
            assert entry["why"]

    def test_genre_role_rankings_cover_all_7_genres_and_9_roles(self):
        expected_genres = {
            "dubstep", "house", "dnb", "lofi", "synthwave", "trap", "ambient",
            "rock", "alternative", "country", "jazz", "pop", "rnb", "funk", "metal", "hiphop",
        }
        expected_roles = {
            "sub_bass",
            "mid_bass",
            "chords_pad",
            "lead_arp",
            "drums",
            "filter_fx",
            "space_fx",
            "sidechain_fx",
            "color_fx",
        }
        assert set(DP.GENRE_ROLE_RANKINGS.keys()) == expected_genres
        for genre, roles in DP.GENRE_ROLE_RANKINGS.items():
            assert set(roles.keys()) == expected_roles, f"Missing roles in {genre}"
            for role, entries in roles.items():
                assert len(entries) >= 2, f"Too few ranked entries for {genre}.{role}"
                for item in entries:
                    assert len(item) == 4, f"Expected 4-tuple for {genre}.{role}: {item}"
                    pkey, tier, why, preset_hint = item
                    assert pkey and isinstance(pkey, str)
                    assert tier in ("licensed", "free", "stock")
                    assert why and isinstance(why, str)
                    assert preset_hint and isinstance(preset_hint, str)

    # ---------------------------------------------------------------------------
    # 2. Scanner Tests (Synthetic Bundles, Multi-Format, Models, Ableton)
    # ---------------------------------------------------------------------------

    def test_scan_installed_plugins_recognizes_licensed_and_free_bundles(self):
        tmp_path = self._tmp()
        vst3 = tmp_path / "VST3"
        au = tmp_path / "Components"
        clap = tmp_path / "CLAP"
        apps = tmp_path / "Applications"
        models = tmp_path / "models"
        for d in (vst3, au, clap, apps, models):
            d.mkdir()

        # Licensed VSTs (including multi-format + vendor subdir)
        (vst3 / "Equator2.vst3").mkdir()
        (au / "Equator2.component").mkdir()
        (vst3 / "BassRift.vst3").mkdir()
        (vst3 / "ShaperBox 3.vst3").mkdir()
        (vst3 / "RC-20 Retro Color.vst3").mkdir()
        vendor = vst3 / "Vendor Subfolder"
        vendor.mkdir()
        (vendor / "Decapitator.vst3").mkdir()

        # Free / OSS plugins + false-positive guard for OTT
        (vst3 / "Vital.vst3").mkdir()
        (clap / "Surge XT.clap").mkdir()
        (vst3 / "Surge XT Effects.vst3").mkdir()  # should not override Surge XT synth
        (au / "ValhallaSupermassive.component").mkdir()
        (vst3 / "FILT-R.vst3").mkdir()
        (vst3 / "GATE-12.vst3").mkdir()
        (vst3 / "CHOWTapeModel.vst3").mkdir()
        (clap / "ChowKick.clap").mkdir()
        (vst3 / "Dexed.vst3").mkdir()
        (vst3 / "OB-Xd.vst3").mkdir()
        (vst3 / "OTT.vst3").mkdir()
        (vst3 / "BottomEQ.vst3").mkdir()  # must not confuse OTT
        (vst3 / "Vinyl.vst3").mkdir()
        (clap / "wolf-shaper.clap").mkdir()

        # Ableton Live + local AI model
        (apps / "Ableton Live 12 Suite.app").mkdir()
        (models / "ace-step-1.5").mkdir()

        res = DP.scan_installed_plugins(
            extra_paths=[str(vst3), str(au), str(clap)],
            include_system_paths=False,
            apps_dir=apps,
            models_dir=models,
        )

        by_key = res["by_key"]
        assert res["ableton_edition"] == "Ableton Live 12 Suite"
        assert "ableton_live_suite" in by_key
        assert by_key["ableton_live_suite"]["licensed"] is True

        # Licensed checks
        for k in (
            "equator2",
            "bassrift",
            "shaperbox",
            "rc_20",
            "decapitator",
        ):
            assert k in by_key, f"Expected licensed plugin {k}"
            assert by_key[k]["licensed"] is True
            assert by_key[k]["tier"] == "licensed"

        # Multi-format consolidation
        assert by_key["equator2"]["formats"] == ["AU", "VST3"]

        # Free/OSS checks
        for k in (
            "vital",
            "surge_xt",
            "supermassive",
            "filt_r",
            "gate_12",
            "chow_tape_model",
            "chow_kick",
            "dexed",
            "ob_xd",
            "ott",
            "vinyl",
            "wolf_shaper",
        ):
            assert k in by_key, f"Expected free plugin {k}"
            assert by_key[k]["licensed"] is False
            assert by_key[k]["tier"] == "free"

        # AI model detection
        assert res["models"]["ace_step_1_5"]["installed"] is True
        assert res["models"]["ace_step_1_5"]["path"] == str(models / "ace-step-1.5")

    def test_ott_exact_stem_does_not_false_match(self):
        tmp_path = self._tmp()
        (tmp_path / "BottomEQ.vst3").mkdir()
        res = DP.scan_installed_plugins(
            extra_paths=[str(tmp_path)],
            include_system_paths=False,
            models_dir=tmp_path / "no_models",
        )
        assert "ott" not in res["by_key"]

    # ---------------------------------------------------------------------------
    # 3. Licensed VST Priority Over Free / Stock
    # ---------------------------------------------------------------------------

    def test_licensed_vsts_outrank_free_and_stock_in_dubstep(self):
        installed = _make_installed([
            "equator2",
            "bassrift",
            "roli_studio_drums",
            "shaperbox",
            "vital",
            "surge_xt",
            "gate_12",
            "filt_r",
            "supermassive",
        ])
        rec = DP.recommend_for_genre("dubstep", daw_target="ardour", installed=installed)
        chain = rec["selected_chain"]

        assert chain["chords_pad"]["plugin"] == "Equator2"
        assert chain["chords_pad"]["tier"] == "licensed"
        assert chain["chords_pad"]["beats_free"] is True

        assert chain["mid_bass"]["plugin"] == "BassRift"
        assert chain["mid_bass"]["tier"] == "licensed"
        assert chain["mid_bass"]["beats_free"] is True

        assert chain["drums"]["plugin"] == "ROLI Studio Drums"
        assert chain["drums"]["tier"] == "licensed"
        assert chain["drums"]["beats_free"] is True

        assert chain["sidechain_fx"]["plugin"] == "ShaperBox"
        assert chain["sidechain_fx"]["tier"] == "licensed"
        assert chain["sidechain_fx"]["beats_free"] is True

        # Free plugins win where no higher licensed VST is installed
        assert chain["sub_bass"]["plugin"] == "Vital"
        assert chain["sub_bass"]["tier"] == "free"
        assert chain["sub_bass"]["beats_free"] is False

        upgrade_roles = {u["role"]: u for u in rec["licensed_upgrades"]}
        assert "chords_pad" in upgrade_roles
        assert upgrade_roles["chords_pad"]["plugin"] == "Equator2"
        assert upgrade_roles["chords_pad"]["replaces"] in ("Vital", "Surge XT")
        assert "mid_bass" in upgrade_roles
        assert upgrade_roles["mid_bass"]["plugin"] == "BassRift"

    def test_rc20_beats_free_tape_and_vinyl_in_lofi(self):
        installed = _make_installed(["rc_20", "chow_tape_model", "vinyl"])
        rec = DP.recommend_for_genre("lofi", daw_target="studio", installed=installed)
        assert rec["selected_chain"]["color_fx"]["plugin"] == "RC-20"
        assert rec["selected_chain"]["color_fx"]["tier"] == "licensed"
        assert rec["selected_chain"]["color_fx"]["beats_free"] is True

    # ---------------------------------------------------------------------------
    # 4. Missing Free / Open-Source Recommendations (Never Recommends Installed!)
    # ---------------------------------------------------------------------------

    def test_empty_machine_gets_free_download_recommendations_with_urls(self):
        empty = _make_installed([])
        rec = DP.recommend_for_genre("dubstep", daw_target="ardour", installed=empty)
        missing = rec["missing_free_recommendations"]
        assert len(missing) >= 4
        ids = [m["id"] for m in missing]
        assert len(ids) == len(set(ids)), "Duplicate free recommendations found"
        assert "vital" in ids
        assert "supermassive" in ids
        assert "filt_r" in ids
        assert "gate_12" in ids
        for m in missing:
            assert m["url"].startswith("https://")
            assert m["license"]
            assert m["role"] in DP.SOUND_ROLES
            assert m["why"]
        # All roles still resolve to installed=True stock fallbacks
        for role in DP.SOUND_ROLES:
            assert rec["selected_chain"][role]["installed"] is True
            assert rec["selected_chain"][role]["tier"] == "stock"

    def test_never_recommends_already_installed_free_plugins(self):
        for genre in DP.GENRE_IDS:
            with self.subTest(genre=genre):
                all_free = list(DP.FREE_PLUGIN_CATALOG.keys())
                installed = _make_installed(all_free)
                rec = DP.recommend_for_genre(genre, daw_target="ardour", installed=installed)
                assert rec["missing_free_recommendations"] == []
                assert rec["genre"] == genre
                assert rec["summary"]

    def test_all_7_genres_produce_complete_chains_and_summaries(self):
        for genre in DP.GENRE_IDS:
            with self.subTest(genre=genre):
                installed = _make_installed(["equator2", "surge_xt", "supermassive", "filt_r", "gate_12"])
                rec = DP.recommend_for_genre(genre, daw_target="ardour", installed=installed)
                assert set(rec["selected_chain"].keys()) == set(DP.SOUND_ROLES)
                for role, info in rec["selected_chain"].items():
                    assert info["installed"] is True
                    assert info["tier"] in ("licensed", "free", "stock")
                    assert info["plugin"]
                    assert info["why"]
                    assert info["preset_hint"]
                missing_ids = {m["id"] for m in rec["missing_free_recommendations"]}
                assert missing_ids.isdisjoint(set(installed["by_key"].keys()))

    # ---------------------------------------------------------------------------
    # 5. Ableton vs HypnoMix Studio Target Handling
    # ---------------------------------------------------------------------------

    def test_ableton_target_uses_live_suite_devices_while_studio_never_does(self):
        installed = _make_installed(
            ["equator2", "surge_xt", "filt_r", "supermassive", "gate_12"],
            ableton_edition="Ableton Live 12 Suite",
        )

        ableton_rec = DP.recommend_for_genre("dubstep", daw_target="ableton", installed=installed)
        studio_rec = DP.recommend_for_genre("dubstep", daw_target="ardour", installed=installed)

        assert ableton_rec["daw_target"] == "ableton"
        assert studio_rec["daw_target"] == "ardour"

        # Ableton uses native Suite devices where licensed VSTs aren't overriding them
        assert ableton_rec["selected_chain"]["sub_bass"]["plugin"] == "Ableton Operator"
        assert ableton_rec["selected_chain"]["filter_fx"]["plugin"] == "Ableton Auto Filter"
        assert ableton_rec["selected_chain"]["space_fx"]["plugin"] == "Ableton Hybrid Reverb"
        assert ableton_rec["selected_chain"]["color_fx"]["plugin"] == "Ableton Roar"
        # Licensed Equator2 still beats Ableton Wavetable for chords_pad
        assert ableton_rec["selected_chain"]["chords_pad"]["plugin"] == "Equator2"

        # Studio NEVER selects Ableton-only devices
        for role, info in studio_rec["selected_chain"].items():
            assert not info["plugin"].startswith("Ableton "), f"Studio chain leaked Ableton device in {role}"
        assert studio_rec["selected_chain"]["sub_bass"]["plugin"] == "Surge XT"
        assert studio_rec["selected_chain"]["filter_fx"]["plugin"] == "FILT-R"
        assert studio_rec["selected_chain"]["space_fx"]["plugin"] == "ValhallaSupermassive"

    # ---------------------------------------------------------------------------
    # 6. Full Palette Report & Real Scan on This Mac
    # ---------------------------------------------------------------------------

    def test_get_full_palette_report_structure_and_coverage(self):
        installed = _make_installed(["equator2", "bassrift", "surge_xt", "supermassive", "filt_r", "gate_12"])
        rep = DP.get_full_palette_report("dubstep", daw_target="ardour", installed=installed)

        assert "synths" in rep
        assert "models" in rep
        assert "licensed_installed" in rep
        assert "free_installed" in rep
        assert "recommendation" in rep
        assert "all_genres_coverage" in rep

        assert set(rep["all_genres_coverage"].keys()) == set(DP.GENRE_IDS)
        for g, cov in rep["all_genres_coverage"].items():
            assert cov["total_roles"] == len(DP.SOUND_ROLES)
            assert 0 <= cov["ready_roles"] <= cov["total_roles"]
            assert cov["missing_free_count"] >= 0

    def test_real_mac_scan_runs_cleanly_and_never_recommends_installed(self):
        scan = DP.scan_installed_plugins()
        assert isinstance(scan["plugins"], list)
        assert isinstance(scan["by_key"], dict)
        assert isinstance(scan["models"], dict)

        rep = DP.get_full_palette_report("dubstep", daw_target="ardour", installed=scan)
        rec = rep["recommendation"]
        installed_keys = set(scan["by_key"].keys())
        recommended_missing_ids = {m["id"] for m in rec["missing_free_recommendations"]}

        # Crucial invariant: never recommend a plugin that is already installed on this Mac
        assert recommended_missing_ids.isdisjoint(installed_keys)
        assert set(rec["selected_chain"].keys()) == set(DP.SOUND_ROLES)
        assert rec["summary"]


if __name__ == "__main__":
    unittest.main()
