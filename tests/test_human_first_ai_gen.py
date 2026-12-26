"""Comprehensive tests for HypnoDAW Human-First AI Generation features.

Covers:
  1. HumanFeelProfile persistence, schema_version, validation, project/artist isolation
  2. Feedback-to-guidance adaptation (too_robotic, too_busy, loved_groove,
     keep_my_timing, warmer_tone, more_space) + HTTP route handlers
  3. Selection-based AI stem & sample generation (daw_generate.generate_selection_part)
     with non-destructive take lanes, companion MIDI stubs, and HumanFeelProfile guidance
  4. HypnoJam human-feel profile sync integration (daw_hypnojam)
  5. Local AI Voice Conversion Sidecar (daw_voice_convert): honest capability
     detection, vibrato & breath preservation, non-destructive dry-run plans,
     and refusal to overwrite source recordings or pretend to run when missing
  6. Regressions: concurrent saves, id collisions, corrupt files, untrusted storage
     paths, odd meters, prompt response, sidecar execution, and the browser scripts
     run in Node (honest save status, shared ids, take-lane shape)
"""
from __future__ import annotations

import functools
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import unicodedata
import unittest
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from hypnomix.app import daw_generate as DG
from hypnomix.app import daw_hypnojam as DHJ
from hypnomix.app import daw_voice_convert as DVC
from hypnomix.core import tools
from hypnomix.store import human_profile as HP
from hypnomix.store.human_profile import HumanFeelProfile
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)
from tests._fixtures import FixtureCase, cases


# ---------------------------------------------------------------------------
# 1. HumanFeelProfile Persistence, Isolation & Feedback Adaptation
# ---------------------------------------------------------------------------


NUANCE_FIELDS = ("keep_vibrato", "keep_breath", "human_timing_anchor")


def _post_profile(base: Path, **fields: object) -> tuple[int, dict]:
    res = HP.handle_post(
        "/api/daw/human-feel", {"artist_id": "nick", "project_id": "vox", **fields}, base_dir=base
    )
    assert res is not None
    return res


class HumanProfile(FixtureCase):
    def test_human_profile_defaults_and_utf8_persistence(self) -> None:
        tmp_path = self.tmp_path
        prof = HumanFeelProfile(artist_id="nick", project_id="willow_v5", base_dir=tmp_path)
        assert prof.schema_version == 1
        self.assertAlmostEqual(prof.human_feel_preserve, 0.85)
        assert prof.ai_support_level == "bandmate"
        assert prof.feedback_log == []

        prof.update_preferences(human_feel_preserve=0.92, ai_support_level="whisper")
        assert prof.storage_path.is_file()

        raw = json.loads(prof.storage_path.read_text(encoding="utf-8"))
        assert raw["schema_version"] == 1
        self.assertAlmostEqual(raw["human_feel_preserve"], 0.92)
        assert raw["ai_support_level"] == "whisper"

        reloaded = HumanFeelProfile(artist_id="nick", project_id="willow_v5", base_dir=tmp_path)
        assert reloaded.schema_version == 1
        self.assertAlmostEqual(reloaded.human_feel_preserve, 0.92)
        assert reloaded.ai_support_level == "whisper"

    def test_human_profile_project_and_artist_isolation(self) -> None:
        tmp_path = self.tmp_path
        p_a1 = HumanFeelProfile(artist_id="artist_a", project_id="song_one", base_dir=tmp_path)
        p_a2 = HumanFeelProfile(artist_id="artist_a", project_id="song_two", base_dir=tmp_path)
        p_b1 = HumanFeelProfile(artist_id="artist_b", project_id="song_one", base_dir=tmp_path)

        p_a1.update_preferences(human_feel_preserve=0.40, ai_support_level="co-producer")
        p_a1.record_feedback("selection_generate", "act_1", -1, ["too_busy", "too_robotic"], {"role": "drums"})

        # Reload siblings and confirm zero cross-project or cross-artist bleed
        p_a2.load()
        p_b1.load()
        self.assertAlmostEqual(p_a2.human_feel_preserve, 0.85)
        assert p_a2.ai_support_level == "bandmate"
        assert p_a2.feedback_log == []
        self.assertAlmostEqual(p_b1.human_feel_preserve, 0.85)
        assert p_b1.feedback_log == []

        # Path traversal attempts stay safely contained inside tmp_path/human_profiles
        tricky = HumanFeelProfile(artist_id="../../etc", project_id="../secret", base_dir=tmp_path)
        tricky.save()
        assert tmp_path.resolve() in tricky.storage_path.resolve().parents

    def test_human_profile_validation_rejects_bad_values(self) -> None:
        tmp_path = self.tmp_path
        prof = HumanFeelProfile(artist_id="nick", project_id="validate", base_dir=tmp_path)
        with self.assertRaises(ValueError):
            prof.update_preferences(ai_support_level="autopilot_replace_human")
        with self.assertRaises(ValueError):
            prof.update_preferences(human_feel_preserve=float("nan"))
        with self.assertRaises(ValueError):
            prof.update_preferences(human_feel_preserve=True)  # type: ignore[arg-type]

    def test_feedback_to_guidance_adaptation(self) -> None:
        tmp_path = self.tmp_path
        prof = HumanFeelProfile(artist_id="nick", project_id="adapt_song", base_dir=tmp_path)
        baseline = prof.compute_prompt_guidance(tool="selection_generate", role="drums")
        base_dsp = baseline["dsp_params"]

        # Record concrete negative/positive human-feel feedback
        prof.record_feedback(
            "selection_generate",
            "act_drums_1",
            -1,
            ["too_robotic", "too_busy", "keep_my_timing"],
            {"role": "drums"},
        )
        prof.record_feedback(
            "selection_generate",
            "act_drums_2",
            -1,
            ["too_busy", "warmer_tone", "more_space"],
            {"role": "drums"},
        )
        prof.record_feedback(
            "selection_generate",
            "act_drums_3",
            1,
            ["loved_groove"],
            {"role": "drums"},
        )

        adapted = prof.compute_prompt_guidance(tool="selection_generate", role="drums")
        dsp = adapted["dsp_params"]

        assert dsp["humanize_ms"] > base_dsp["humanize_ms"]
        assert dsp["swing_amount"] > base_dsp["swing_amount"]
        assert dsp["density_cap"] < base_dsp["density_cap"]
        assert dsp["space_ratio"] > base_dsp["space_ratio"]
        assert dsp["warmth_tilt_db"] > base_dsp["warmth_tilt_db"]
        assert dsp["timing_drift_follow"] >= base_dsp["timing_drift_follow"]

        mods = " ".join(adapted["prompt_modifiers"]).lower()
        assert "quantization" in mods or "pocket" in mods
        assert "simpler" in mods or "less busy" in mods
        assert "warm" in mods
        assert "non-destructive" in mods
        assert any("looser pocket" in s.lower() for s in adapted["learned_summary"])

    def test_nuance_switches_persist_and_leave_the_rest_alone(self) -> None:
        tmp_path = self.tmp_path
        prof = HumanFeelProfile("nick", "vox", tmp_path)
        assert [getattr(prof, f) for f in NUANCE_FIELDS] == [True, True, True]
        prof.update_preferences(human_feel_preserve=0.6, ai_support_level="whisper")

        code, body = _post_profile(tmp_path, keep_vibrato=False, human_timing_anchor=False)
        assert code == 200 and body["ok"] is True
        assert [body["profile"][f] for f in NUANCE_FIELDS] == [False, True, False]

        disk = json.loads(prof.storage_path.read_text(encoding="utf-8"))
        assert disk["schema_version"] == 1
        assert [disk[f] for f in NUANCE_FIELDS] == [False, True, False]
        assert (disk["human_feel_preserve"], disk["ai_support_level"]) == (0.6, "whisper")

        # A later save of something else keeps the switches, and another song never sees them
        assert _post_profile(tmp_path, human_feel_preserve=0.7)[1]["profile"]["keep_vibrato"] is False
        got = HP.handle_get("/api/daw/human-feel", {"artist_id": ["nick"], "project_id": ["vox"]}, base_dir=tmp_path)
        assert got is not None and [got[1]["profile"][f] for f in NUANCE_FIELDS] == [False, True, False]
        assert HumanFeelProfile("nick", "other song", tmp_path).keep_vibrato is True

    def test_profiles_saved_before_the_nuance_switches_still_load(self) -> None:
        tmp_path = self.tmp_path
        path = HumanFeelProfile("nick", "vox", tmp_path).storage_path
        path.parent.mkdir(parents=True)
        old = {
            "schema_version": 1, "human_feel_preserve": 0.4, "ai_support_level": "co-producer",
            "feedback_log": [{"tool": "generate", "rating": 1, "tags": ["loved_groove"], "context": {}, "note": "größer 夜"}],
        }
        path.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
        prof = HumanFeelProfile("nick", "vox", tmp_path)
        assert [getattr(prof, f) for f in NUANCE_FIELDS] == [True, True, True]
        prof.update_preferences(keep_breath=False)
        again = HumanFeelProfile("nick", "vox", tmp_path)
        assert (again.keep_breath, again.human_feel_preserve, again.ai_support_level) == (False, 0.4, "co-producer")
        assert again.feedback_log == old["feedback_log"]

        # Damaged values on disk read as the default; they never crash or count as a choice
        path.write_text(json.dumps({**old, "keep_vibrato": "false", "keep_breath": 0, "human_timing_anchor": None}), encoding="utf-8")
        assert [getattr(HumanFeelProfile("nick", "vox", tmp_path), f) for f in NUANCE_FIELDS] == [True, True, True]

    @cases("field", NUANCE_FIELDS)
    @cases("bad", ["false", "", 0, 1, 0.5, [], {}], ids=repr)
    def test_nuance_switches_refuse_anything_but_true_or_false(self, field: str, bad: object) -> None:
        tmp_path = self.tmp_path
        code, body = _post_profile(tmp_path, human_feel_preserve=0.2, **{field: bad})
        assert code == 400 and body["ok"] is False and field in body["error"]
        prof = HumanFeelProfile("nick", "vox", tmp_path)
        assert not prof.storage_path.exists()   # nothing in a refused request is saved
        self.assertAlmostEqual(prof.human_feel_preserve, 0.85)

    def test_parallel_nuance_saves_keep_each_other(self) -> None:
        tmp_path = self.tmp_path
        with ThreadPoolExecutor(max_workers=12) as pool:
            codes = list(pool.map(lambda f: _post_profile(tmp_path, **{f: False})[0], NUANCE_FIELDS * 8))
        assert codes == [200] * 24
        prof = HumanFeelProfile("nick", "vox", tmp_path)
        assert [getattr(prof, f) for f in NUANCE_FIELDS] == [False, False, False]

    def test_guidance_mentions_nuance_only_where_it_matters(self) -> None:
        tmp_path = self.tmp_path
        prof = HumanFeelProfile("nick", "vox", tmp_path)

        def text(tool: str, role: str | None = None) -> str:
            return prof.compute_prompt_guidance(tool, role)["prompt_suffix"]

        for tool, role in (("selection_generate", "lead_vocal"), ("voice_convert", None), ("automix", None), ("generate", "Harmony")):
            assert "natural vibrato" in text(tool, role) and "natural breaths" in text(tool, role), (tool, role)
        for tool, role in (("selection_generate", "drums"), ("generate", "bass"), ("processing", "synth")):
            assert "vibrato" not in text(tool, role) and "breaths" not in text(tool, role), (tool, role)
            assert "performer's own timing" in text(tool, role)

        prof.update_preferences(keep_vibrato=False)
        assert "vibrato" not in text("automix") and "natural breaths" in text("automix")

        # Anchor off: nothing may still ask for the player's timing, whatever earlier feedback said
        prof.record_feedback("generate", "a", -1, ["keep_my_timing", "too_robotic"])
        prof.update_preferences(human_timing_anchor=False)
        off = prof.compute_prompt_guidance("selection_generate", "drums")
        assert "on the grid" in off["prompt_suffix"]
        assert not re.search(r"own timing|micro-timing|rubato", off["prompt_suffix"])
        assert off["dsp_params"]["timing_drift_follow"] == 0.0
        assert [off[f] for f in NUANCE_FIELDS] == [False, True, False]

    def test_human_profile_http_handlers(self) -> None:
        tmp_path = self.tmp_path
        res_get = HP.handle_get(
            "/api/daw/human-feel/profile",
            {"artist_id": ["nick"], "project_id": ["demo"]},
            base_dir=tmp_path,
        )
        assert res_get is not None
        code, body = res_get
        assert code == 200
        assert body["ok"] is True
        self.assertAlmostEqual(body["profile"]["human_feel_preserve"], 0.85)

        res_post = HP.handle_post(
            "/api/daw/human-feel/profile",
            {
                "artist_id": "nick",
                "project_id": "demo",
                "human_feel_preserve": 0.95,
                "ai_support_level": "whisper",
            },
            base_dir=tmp_path,
        )
        assert res_post is not None
        code2, body2 = res_post
        assert code2 == 200
        assert body2["profile"]["ai_support_level"] == "whisper"

        res_fb = HP.handle_post(
            "/api/daw/human-feel/feedback",
            {
                "artist_id": "nick",
                "project_id": "demo",
                "tool": "selection_generate",
                "action_id": "act_99",
                "rating": -1,
                "tags": ["too_robotic", "too_busy"],
                "context": {"role": "drums"},
            },
            base_dir=tmp_path,
        )
        assert res_fb is not None
        code3, body3 = res_fb
        assert code3 == 200
        assert body3["entry"]["tool"] == "selection_generate"
        assert body3["guidance"]["feedback_count"] == 1


# ---------------------------------------------------------------------------
# 2. Selection-Based AI Stem & Sample Generation (daw_generate.py)
# ---------------------------------------------------------------------------


class SelectionGeneration(FixtureCase):
    @cases(
        "role_name",
        ["Drums", "Bass", "Guitar", "Keys", "Synth", "Percussion", "Sample Loop", "One-Shot"],
    )
    def test_selection_generation_supports_all_roles_non_destructively(self, role_name: str) -> None:
        tmp_path = self.tmp_path
        res = DG.generate_selection_part({
            "start_bar": 5,
            "end_bar": 8,
            "role": role_name,
            "genre_preset": "indie",
            "prompt": "organic studio pocket",
            "num_takes": 3,
            "follow_human_groove": True,
            "include_midi": True,
            "bpm": 102,
            "root": "D",
            "scale": "Minor",
            "artist_id": "nick",
            "project_id": "test_roles",
        }, base_dir=tmp_path)
        assert res["ok"] is True
        assert res["non_destructive"] is True
        assert res["overwrite_human_tracks"] is False
        assert res["target_mode"] == "new_take_lane"
        assert res["selection"]["start_bar"] == 5
        assert res["selection"]["end_bar"] == 8
        assert res["selection"]["bars"] == 4
        self.assertAlmostEqual(res["selection"]["start_beat"], 16.0)
        self.assertAlmostEqual(res["selection"]["end_beat"], 32.0)

        lanes = res["take_lanes"]
        assert len(lanes) == 3
        for idx, lane in enumerate(lanes, start=1):
            assert lane["lane_index"] == idx
            assert lane["non_destructive"] is True
            assert lane["overwrite_human_tracks"] is False
            assert lane["target_mode"] == "new_take_lane"
            assert lane["note_count"] >= 1
            assert lane["companion_midi"]["included"] is True
            assert lane["companion_midi"]["editable"] is True
            midi = lane["companion_midi"]
            assert midi["ready"] is True
            assert midi["track_name"] == lane["lane_name"]
            assert midi["notes"] == lane["track"]["notes"]
            assert "transcription_hook" not in midi and "/api/" not in json.dumps(midi)
            # Every note starts inside the selected bar window [16.0, 32.0)
            for n in lane["track"]["notes"]:
                assert 16.0 <= n["start"] < 32.0

    def test_selection_generation_respects_num_takes_and_include_midi_false(self) -> None:
        tmp_path = self.tmp_path
        res = DG.generate_selection_part({
            "start_bar": 1,
            "end_bar": 2,
            "role": "Bass",
            "genre_preset": "lofi",
            "num_takes": 1,
            "follow_human_groove": False,
            "include_midi": False,
        }, base_dir=tmp_path)
        assert len(res["take_lanes"]) == 1
        assert res["take_lanes"][0]["companion_midi"]["included"] is False
        assert res["take_lanes"][0]["companion_midi"]["ready"] is False
        assert res["take_lanes"][0]["companion_midi"]["notes"] == []

    def test_selection_generation_injects_learned_human_profile_guidance(self) -> None:
        tmp_path = self.tmp_path
        # Project A: neutral default profile
        res_neutral = DG.generate_selection_part({
            "start_bar": 1,
            "end_bar": 8,
            "role": "Drums",
            "genre_preset": "funk",
            "num_takes": 2,
            "seed": "consistent_seed_1",
            "artist_id": "nick",
            "project_id": "proj_neutral",
        }, base_dir=tmp_path)

        # Project B: user repeatedly marked drums "too_busy" and "more_space" + Whisper support
        prof_sparse = HumanFeelProfile(artist_id="nick", project_id="proj_sparse", base_dir=tmp_path)
        prof_sparse.update_preferences(human_feel_preserve=0.95, ai_support_level="whisper")
        for i in range(4):
            prof_sparse.record_feedback(
                "selection_generate",
                f"act_{i}",
                -1,
                ["too_busy", "more_space", "too_robotic"],
                {"role": "drums"},
            )

        res_sparse = DG.generate_selection_part({
            "start_bar": 1,
            "end_bar": 8,
            "role": "Drums",
            "genre_preset": "funk",
            "num_takes": 2,
            "seed": "consistent_seed_1",
            "artist_id": "nick",
            "project_id": "proj_sparse",
        }, base_dir=tmp_path)

        neutral_notes = sum(l["note_count"] for l in res_neutral["take_lanes"])
        sparse_notes = sum(l["note_count"] for l in res_sparse["take_lanes"])
        assert sparse_notes < neutral_notes
        assert res_sparse["human_guidance"]["dsp_params"]["density_cap"] < res_neutral["human_guidance"]["dsp_params"]["density_cap"]
        assert "simpler" in res_sparse["effective_prompt"].lower() or "less busy" in res_sparse["effective_prompt"].lower()

    def test_selection_generation_route_helpers(self) -> None:
        tmp_path = self.tmp_path
        g = DG.handle_get("/api/daw/generate/selection/roles")
        assert g is not None and g[0] == 200
        assert len(g[1]["roles"]) == 8

        p = DG.handle_post(
            "/api/daw/generate/selection",
            {
                "start_bar": 2,
                "end_bar": 5,
                "role": "Keys",
                "genre_preset": "neosoul",
            },
            base_dir=tmp_path,
        )
        assert p is not None and p[0] == 200
        assert p[1]["ok"] is True

        bad = DG.handle_post("/api/daw/generate/selection", {"role": "unknown_alien_instrument"}, base_dir=tmp_path)
        assert bad is not None and bad[0] == 400
        assert bad[1]["ok"] is False


# ---------------------------------------------------------------------------
# 3. HypnoJam Human-Feel Profile Integration
# ---------------------------------------------------------------------------


class HypnoJamProfileSync(FixtureCase):
    def test_hypnojam_human_profile_guidance_and_sync(self) -> None:
        tmp_path, monkeypatch = self.tmp_path, self.monkeypatch
        prof = HumanFeelProfile(artist_id="nick", project_id="jam_proj", base_dir=tmp_path)
        prof.update_preferences(human_feel_preserve=0.95, ai_support_level="whisper")
        prof.record_feedback("hypnojam", "jam_1", -1, ["keep_my_timing", "too_robotic"], {"role": "drums"})

        hf = DHJ.apply_human_profile_guidance(
            artist_id="nick",
            project_id="jam_proj",
            role_slug="drums",
            base_dir=tmp_path,
        )
        assert hf["ok"] is True
        assert hf["recommended_config"]["audio_follow"] > 1.0
        assert any("looser" in s.lower() or "pocket" in s.lower() for s in hf["learned_summary"])

        # Syncing writes the module-level config: give this test its own copy, restored afterwards
        monkeypatch.setattr(DHJ, "_CONFIG", dict(DHJ.DEFAULT_CONFIG))
        monkeypatch.setattr(DHJ, "_CONFIG_PENDING", False)
        # Stub daemon HTTP so handle_post never touches a real daemon
        monkeypatch.setattr(DHJ, "_forward_config_to_daemon", lambda patch: (0, {"ok": False, "error": "offline"}))
        res = DHJ.handle_post(
            "/api/daw/hypnojam/human-feel-sync",
            {"artist_id": "nick", "project_id": "jam_proj"},
            base_dir=tmp_path,
        )
        assert res is not None
        code, payload = res
        assert code == 200
        assert payload["ok"] is True
        assert payload["human_feel"]["ai_support_level"] == "whisper"


# ---------------------------------------------------------------------------
# 4. Local AI Voice Conversion Sidecar (daw_voice_convert.py)
# ---------------------------------------------------------------------------


class VoiceConvert(FixtureCase):
    def test_voice_convert_honest_capability_detection_when_missing(self) -> None:
        tmp_path, monkeypatch = self.tmp_path, self.monkeypatch
        # Ensure isolated empty home & simulate missing optional ML modules
        monkeypatch.delenv("HYPNOMIX_SEED_VC_DIR", raising=False)
        monkeypatch.delenv("HYPNOMIX_RVC_V2_DIR", raising=False)
        monkeypatch.setattr(DVC, "_has_module", lambda name: False)

        caps = DVC.detect_voice_convert_capabilities(base_dir=tmp_path)
        assert caps["ok"] is True
        assert caps["any_available"] is False
        assert caps["recommended_backend"] is None
        self.assertAlmostEqual(caps["human_preservation_defaults"]["keep_human_vibrato"], 0.90)
        self.assertAlmostEqual(caps["human_preservation_defaults"]["keep_human_breath"], 0.85)

        for backend_id in ("seed_vc", "rvc_v2"):
            b = caps["backends"][backend_id]
            assert b["available"] is False
            assert len(b["missing_dependencies"]) >= 2
            assert "install" in b["install_hint"].lower()

    def test_voice_convert_dry_run_plans_and_human_preservation(self) -> None:
        tmp_path, monkeypatch = self.tmp_path, self.monkeypatch
        monkeypatch.delenv("HYPNOMIX_SEED_VC_DIR", raising=False)
        monkeypatch.delenv("HYPNOMIX_RVC_V2_DIR", raising=False)
        monkeypatch.setattr(DVC, "_has_module", lambda name: False)

        src_vox = tmp_path / "lead_vocal.wav"
        ref_vox = tmp_path / "target_timbre.wav"
        model_pth = tmp_path / "warm_singer.pth"

        # Seed-VC dry-run plan (default vibrato=0.90, breath=0.85)
        code_s, plan_s = DVC.convert_voice(
            {
                "backend": "seed_vc",
                "source_audio_path": str(src_vox),
                "reference_audio_path": str(ref_vox),
                "dry_run": True,
            },
            base_dir=tmp_path,
        )
        assert code_s == 200
        assert plan_s["ok"] is True
        assert plan_s["dry_run"] is True
        assert plan_s["non_destructive"] is True
        assert plan_s["overwrite_human_tracks"] is False
        assert plan_s["output_path"] != str(src_vox)
        self.assertAlmostEqual(plan_s["human_preservation"]["keep_human_vibrato"], 0.90)
        self.assertAlmostEqual(plan_s["human_preservation"]["keep_human_breath"], 0.85)
        assert plan_s["backend_params"]["f0_condition"] is True
        assert plan_s["backend_params"]["auto_f0_adjust"] is False

        # RVC v2 dry-run plan with custom vibrato/breath settings
        code_r, plan_r = DVC.convert_voice(
            {
                "backend": "rvc_v2",
                "source_audio_path": str(src_vox),
                "model_path": str(model_pth),
                "keep_human_vibrato": 0.95,
                "keep_human_breath": 0.92,
                "pitch_shift_semitones": 2,
                "dry_run": True,
            },
            base_dir=tmp_path,
        )
        assert code_r == 200
        assert plan_r["backend"] == "rvc_v2"
        assert plan_r["backend_params"]["f0_method"] == "rmvpe"
        assert plan_r["backend_params"]["protect"] <= 0.15   # lower protects breaths more
        assert plan_r["backend_params"]["f0_up_key"] == 2
        assert plan_r["output_path"] != str(src_vox)

    def test_voice_convert_refuses_overwrite_and_missing_runtime_execution(self) -> None:
        tmp_path, monkeypatch = self.tmp_path, self.monkeypatch
        monkeypatch.setattr(DVC, "_has_module", lambda name: False)
        src_vox = tmp_path / "human_take.wav"
        ref_vox = tmp_path / "ref.wav"

        # Never allow overwriting original human vocal
        code_ow, body_ow = DVC.convert_voice(
            {
                "backend": "seed_vc",
                "source_audio_path": str(src_vox),
                "reference_audio_path": str(ref_vox),
                "output_path": str(src_vox),
                "dry_run": True,
            },
            base_dir=tmp_path,
        )
        assert code_ow == 400
        assert body_ow["ok"] is False
        assert "never overwrites" in body_ow["error"].lower()

        # Non-dry-run with missing local backend honestly returns 503 + install_hint
        code_run, body_run = DVC.convert_voice(
            {
                "backend": "seed_vc",
                "source_audio_path": str(src_vox),
                "reference_audio_path": str(ref_vox),
                "dry_run": False,
            },
            base_dir=tmp_path,
        )
        assert code_run == 503
        assert body_run["ok"] is False
        assert body_run["executed"] is False
        assert body_run["missing_dependencies"]
        assert "install" in body_run["install_hint"].lower()

    def test_voice_convert_http_handlers(self) -> None:
        tmp_path, monkeypatch = self.tmp_path, self.monkeypatch
        monkeypatch.setattr(DVC, "_has_module", lambda name: False)
        g = DVC.handle_get("/api/daw/voice-convert/capabilities", base_dir=tmp_path)
        assert g is not None and g[0] == 200
        assert "seed_vc" in g[1]["backends"] and "rvc_v2" in g[1]["backends"]

        p = DVC.handle_post(
            "/api/daw/voice-convert/plan",
            {
                "backend": "seed_vc",
                "source_audio_path": str(tmp_path / "vox.wav"),
                "reference_audio_path": str(tmp_path / "ref.wav"),
            },
            base_dir=tmp_path,
        )
        assert p is not None and p[0] == 200
        assert p[1]["dry_run"] is True


# ---------------------------------------------------------------------------
# 5. Profile Store Regressions: Concurrency, Isolation, Corruption, Untrusted Paths
# ---------------------------------------------------------------------------


class ProfileRegressions(FixtureCase):
    def test_forty_concurrent_feedback_posts_all_persist(self) -> None:
        tmp_path = self.tmp_path
        barrier = threading.Barrier(40)

        def post(i: int) -> int:
            barrier.wait(timeout=30)
            res = HP.handle_post(
                "/api/daw/human-feel/feedback",
                {"artist_id": "nick", "project_id": "busy", "tool": "t", "action_id": f"act_{i}",
                 "rating": 1, "tags": ["loved_groove"]},
                base_dir=tmp_path,
            )
            assert res is not None
            return res[0]

        with ThreadPoolExecutor(max_workers=40) as pool:
            codes = list(pool.map(post, range(40)))

        assert codes == [200] * 40
        on_disk = json.loads(
            HumanFeelProfile("nick", "busy", base_dir=tmp_path).storage_path.read_text(encoding="utf-8")
        )
        assert {e["action_id"] for e in on_disk["feedback_log"]} == {f"act_{i}" for i in range(40)}

    def test_stale_instance_does_not_erase_newer_feedback(self) -> None:
        tmp_path = self.tmp_path
        stale = HumanFeelProfile("nick", "song", base_dir=tmp_path)
        HumanFeelProfile("nick", "song", base_dir=tmp_path).record_feedback("t", "first", 1, [], {})
        stale.update_preferences(human_feel_preserve=0.5)
        after = HumanFeelProfile("nick", "song", base_dir=tmp_path)
        assert [e["action_id"] for e in after.feedback_log] == ["first"]
        self.assertAlmostEqual(after.human_feel_preserve, 0.5)

    @cases(
        ("one", "other"),
        [
            ("夜の歌", "朝の歌"),
            ("Song #1", "song_1"),
            ("Song", "song"),
            ("x" * 80 + "_verse", "x" * 80 + "_chorus"),
            ("/srv/artist-a/Take One", "/srv/artist-b/Take One"),
            ("CON", "con_"),
        ],
    )
    def test_similar_ids_never_share_a_profile(self, one: str, other: str) -> None:
        tmp_path = self.tmp_path
        for as_ids in (lambda x: ("nick", x), lambda x: (x, "same_song")):
            a = HumanFeelProfile(*as_ids(one), base_dir=tmp_path)
            a.record_feedback("t", "mine", -1, ["too_busy"], {})
            b = HumanFeelProfile(*as_ids(other), base_dir=tmp_path)
            assert str(a.storage_path).lower() != str(b.storage_path).lower()   # also on case-blind disks
            assert b.feedback_log == []

    def test_slug_is_stable_ascii_and_safe_on_windows(self) -> None:
        assert HP._safe_slug("夜の歌") == HP._safe_slug("夜の歌")
        assert HP._safe_slug("Café") == HP._safe_slug(unicodedata.normalize("NFD", "Café"))
        assert HP._safe_slug("") == HP._safe_slug(None) == HP._safe_slug("default") == "default"
        for raw in ("CON", "nul", "COM1", "夜の歌", "Song #1", "../../etc", "C:\\Songs\\Aux", "y" * 300):
            slug = HP._safe_slug(raw)
            assert re.fullmatch(r"[a-z0-9_-]+_[0-9a-f]{8}", slug), slug
            assert len(slug) <= 64
            assert slug.rsplit("_", 1)[0] not in {"con", "nul", "com1", "aux"}
        # A project path names the file after the project, not after the user's home folder
        assert HP._safe_slug("/srv/someone/Music/Willow").startswith("willow_")

    @cases("version", ['"abc"', "[1]", "1e999", "NaN", "null", "-3", "9" * 400])
    def test_corrupt_schema_version_never_crashes(self, version: str) -> None:
        tmp_path = self.tmp_path
        prof = HumanFeelProfile("nick", "corrupt", base_dir=tmp_path)
        prof.storage_path.parent.mkdir(parents=True, exist_ok=True)
        prof.storage_path.write_text(
            '{"schema_version": %s, "human_feel_preserve": 0.6, "feedback_log": []}' % version, encoding="utf-8"
        )
        loaded = HumanFeelProfile("nick", "corrupt", base_dir=tmp_path)
        assert isinstance(loaded.schema_version, int)
        self.assertAlmostEqual(loaded.human_feel_preserve, 0.6)
        loaded.record_feedback("t", "after", 1, [], {})
        assert len(HumanFeelProfile("nick", "corrupt", base_dir=tmp_path).feedback_log) == 1

    def test_unreadable_profile_is_kept_aside_not_erased(self) -> None:
        tmp_path = self.tmp_path
        prof = HumanFeelProfile("nick", "broken", base_dir=tmp_path)
        prof.storage_path.parent.mkdir(parents=True, exist_ok=True)
        prof.storage_path.write_text("{not json", encoding="utf-8")
        HumanFeelProfile("nick", "broken", base_dir=tmp_path).record_feedback("t", "a", 1, [], {})
        kept = [p for p in prof.storage_path.parent.iterdir() if ".corrupt" in p.name]
        assert [p.read_text(encoding="utf-8") for p in kept] == ["{not json"]

    @cases(
        ("rating", "expected"),
        [(10**400, 1), (-(10**400), -1), (float("inf"), None), (float("nan"), None)],
        ids=["huge", "huge negative", "inf", "nan"],
    )
    def test_extreme_ratings_never_crash(self, rating: object, expected: int | None) -> None:
        tmp_path = self.tmp_path
        res = HP.handle_post(
            "/api/daw/human-feel/feedback",
            {"artist_id": "nick", "project_id": "big", "tool": "t", "action_id": "a", "rating": rating},
            base_dir=tmp_path,
        )
        assert res is not None and res[0] in (200, 400)
        if expected is not None and res[0] == 200:
            assert res[1]["entry"]["rating"] == expected

    def test_failed_disk_write_is_reported_as_not_saved(self) -> None:
        tmp_path = self.tmp_path
        blocked = tmp_path / "blocked"
        blocked.write_text("a file where the folder should be", encoding="utf-8")
        res = HP.handle_post(
            "/api/daw/human-feel/feedback",
            {"artist_id": "nick", "project_id": "x", "tool": "t", "action_id": "a", "rating": 1},
            base_dir=blocked,
        )
        assert res is not None and res[0] == 500
        assert res[1]["ok"] is False and res[1]["error"]

    def test_profile_base_dir_in_http_body_is_ignored(self) -> None:
        tmp_path, monkeypatch = self.tmp_path, self.monkeypatch
        home, attacker = tmp_path / "home", tmp_path / "attacker"
        monkeypatch.setenv("HYPNOMIX_HOME", str(home))
        monkeypatch.setattr(DHJ, "_CONFIG", dict(DHJ.DEFAULT_CONFIG))
        monkeypatch.setattr(DHJ, "_CONFIG_PENDING", False)
        monkeypatch.setattr(DHJ, "_forward_config_to_daemon", lambda patch: (0, {"ok": False, "error": "offline"}))
        ids = {"artist_id": "nick", "project_id": "p"}
        # A readable profile at the attacker's path must not be used either
        HumanFeelProfile("nick", "p", base_dir=attacker).update_preferences(ai_support_level="co-producer")
        before = {p: p.read_bytes() for p in attacker.rglob("*") if p.is_file()}
        evil = {**ids, "profile_base_dir": str(attacker), "base_dir": str(attacker)}

        gen = DG.handle_post("/api/daw/generate/selection", {**evil, "role": "drums"})
        sync = DHJ.handle_post("/api/daw/hypnojam/human-feel-sync", dict(evil))
        pref = HP.handle_post("/api/daw/human-feel/profile", {**evil, "human_feel_preserve": 0.3})
        fb = HP.handle_post(
            "/api/daw/human-feel/feedback", {**evil, "tool": "t", "action_id": "a", "rating": 1, "tags": []}
        )
        for res in (gen, sync, pref, fb):
            assert res is not None and res[0] == 200
        assert gen[1]["human_guidance"]["ai_support_level"] == "bandmate"
        assert sync[1]["human_feel"]["ai_support_level"] == "bandmate"
        assert {p: p.read_bytes() for p in attacker.rglob("*") if p.is_file()} == before
        assert len(HumanFeelProfile("nick", "p", base_dir=home).feedback_log) == 1

    def test_hypnojam_status_reads_the_requested_profile(self) -> None:
        tmp_path = self.tmp_path
        HumanFeelProfile("nick", "夜の歌", base_dir=tmp_path).update_preferences(ai_support_level="whisper")
        levels = {}
        for song in ("夜の歌", "朝の歌"):
            res = DHJ.handle_get(
                "/api/daw/hypnojam/status", {"artist_id": ["nick"], "project_id": [song]}, base_dir=tmp_path
            )
            assert res is not None and res[0] == 200
            levels[song] = res[1]["human_feel"]["ai_support_level"]
        assert levels == {"夜の歌": "whisper", "朝の歌": "bandmate"}


# ---------------------------------------------------------------------------
# 6. Selection Generation Regressions: Meter & Prompt
# ---------------------------------------------------------------------------

ALL_ROLES = ["drums", "bass", "guitar", "keys", "synth", "percussion", "sample_loop", "one_shot"]


def _lane_notes(prompt: str, base_dir: Path, role: str = "drums") -> list[dict]:
    res = DG.generate_selection_part(
        {"start_bar": 1, "end_bar": 4, "role": role, "prompt": prompt, "seed": "fixed", "num_takes": 1},
        base_dir=base_dir,
    )
    return res["take_lanes"][0]["track"]["notes"]


class MeterAndPrompt(FixtureCase):
    @cases("beats_per_bar", [3, 3.5, 4, 5, 6])
    @cases("role", ALL_ROLES)
    def test_every_role_fills_every_bar_in_any_meter(self, role: str, beats_per_bar: float) -> None:
        tmp_path = self.tmp_path
        bars = 4
        res = DG.generate_selection_part(
            {"start_bar": 3, "end_bar": 6, "role": role, "beats_per_bar": beats_per_bar, "num_takes": 3, "seed": "m"},
            base_dir=tmp_path,
        )
        span = bars * beats_per_bar
        self.assertAlmostEqual(res["selection"]["end_beat"] - res["selection"]["start_beat"], span)
        for lane in res["take_lanes"]:
            notes = lane["track"]["notes"]
            self.assertAlmostEqual(lane["start_beat"], 2 * beats_per_bar)
            assert all(0 <= n["local_start"] < span and n["local_start"] + n["dur"] <= span + 1e-6 for n in notes)
            # Every beat of the last bar is reached by a sounding note, so no meter leaves a silent tail
            assert max(n["local_start"] + n["dur"] for n in notes) > span - 1.0
            if role != "one_shot":   # a single hit has no notes in the later bars by definition
                for bar in range(bars):
                    lo, hi = bar * beats_per_bar, (bar + 1) * beats_per_bar
                    assert any(n["local_start"] < hi and n["local_start"] + n["dur"] > lo for n in notes)

    def test_prompt_changes_the_part_with_the_same_seed(self) -> None:
        tmp_path = self.tmp_path
        sparse = _lane_notes("sparse brushes", tmp_path)
        blast = _lane_notes("blast beats", tmp_path)

        def mean_vel(notes: list[dict]) -> float:
            return sum(n["vel"] for n in notes) / len(notes)

        assert len(blast) > 2 * len(sparse)
        assert mean_vel(blast) > mean_vel(sparse) + 10
        assert _lane_notes("sparse brushes", tmp_path) == sparse   # still repeatable
        assert mean_vel(_lane_notes("bright aggressive", tmp_path)) > mean_vel(_lane_notes("warm mellow", tmp_path))
        assert _lane_notes("syncopated funk", tmp_path) != _lane_notes("", tmp_path)


def _bar(root: int, *tones: int, **more: object) -> dict:
    return {"root_pc": root, "quality": "sus4" if (tones[0] - root) % 12 == 5 else "maj", "tones": [root, *tones], "label": f"c{root}", **more}


# E minor, then F with G from beat 3, then C with a fourth, then a bar in which nothing sounds: no style has this progression
_SONG_CHORDS = [_bar(4, 7, 11), _bar(5, 9, 0, second_half=_bar(7, 11, 2)), _bar(0, 5, 7),
                {"root_pc": 0, "quality": "rest", "tones": [], "label": "-"}]


class FollowsTheSong(FixtureCase):
    def takes(self, role: str, **more: object) -> dict:
        return DG.generate_selection_part({"start_bar": 5, "end_bar": 8, "role": role, "root": "A", "scale": "Minor", "bpm": 120,
                                           "num_takes": 3, "seed": "song", **more}, base_dir=self.tmp_path)

    @cases("role", ["bass", "guitar", "keys", "synth", "sample_loop", "one_shot"])
    def test_takes_are_written_to_the_chords_of_the_selected_bars(self, role: str) -> None:
        res = self.takes(role, bar_chords=_SONG_CHORDS, follow_human_groove=False)
        assert res["followed"] == {"chords": True, "groove": False}
        for lane in res["take_lanes"]:
            assert lane["chords"] == ["c4", "c5", "c0", "c0"]
            for n in lane["track"]["notes"]:
                at = n["local_start"] + 0.05
                here = {4, 7, 11} if at < 4 else {5, 9, 0} if at < 6 else {7, 11, 2} if at < 8 else {0, 5, 7}
                assert n["pitch"] % 12 in here, (role, lane["label"], n)
                if role != "one_shot" and at < 6:      # a held note does not run on into the next chord
                    assert n["local_start"] + n["dur"] < (4.3 if at < 4 else 6.3), n
            starts = [(round(n["local_start"], 1), n["pitch"]) for n in lane["track"]["notes"]]
            assert len(starts) == len(set(starts)), "no note twice at one time"
        # without anything heard the style's own progression stays
        plain = self.takes(role, follow_human_groove=False)
        assert plain["followed"]["chords"] is False and plain["take_lanes"][0]["chords"][0] == "Am"

    def test_bad_or_empty_chords_change_nothing(self) -> None:
        plain = self.takes("keys", follow_human_groove=False)["take_lanes"][0]["track"]["notes"]
        for bad in (None, [], "x", [1, None], [{"quality": "rest", "tones": []}]):
            got = self.takes("keys", follow_human_groove=False, bar_chords=bad, drum_groove=bad)
            assert got["take_lanes"][0]["track"]["notes"] == plain, bad

    def test_a_bass_line_is_played_where_a_bass_plays(self) -> None:
        for style in DG.STYLES:
            for root in ("C", "E", "A", "B"):
                for lane in self.takes("bass", genre_preset=style, root=root)["take_lanes"]:
                    pitches = [n["pitch"] for n in lane["track"]["notes"]]
                    assert 28 <= min(pitches) <= 39 and max(pitches) <= 51, (style, root, pitches)
                for lane in self.takes("guitar", genre_preset=style, root=root)["take_lanes"]:
                    assert 52 <= min(n["pitch"] for n in lane["track"]["notes"]) and max(n["pitch"] for n in lane["track"]["notes"]) <= 76

    def test_takes_sit_on_the_hits_of_the_songs_drummer(self) -> None:
        # this drummer is a little late, later on beats 2 and 4, and swings the eighths
        late = {0.0: 0.03, 1.0: 0.07, 2.0: 0.03, 3.0: 0.07}
        row = {"kicks": [0.03, 2.03], "snares": [1.07, 3.07], "hats": [x + 0.05 for x in (0.5, 1.5, 2.5, 3.5)]}
        groove = {"has_user_drums": True, "bars": [row] * 4}
        self.takes("drums")    # makes the profile
        HumanFeelProfile(artist_id="default", project_id="default", base_dir=self.tmp_path).update_preferences(human_feel_preserve=1.0)
        res = self.takes("drums", drum_groove=groove)
        assert res["followed"]["groove"] is True
        off = []
        for n in res["take_lanes"][0]["track"]["notes"]:
            slot = round(n["local_start"] * 4) / 4
            if slot * 2 == round(slot * 2):
                off.append(abs(n["local_start"] - slot - late.get(slot % 4, 0.05)))
            else:      # a sixteenth the drummer does not play lies between his hits
                assert 0.0 < n["local_start"] - slot < 0.12, n
        assert len(off) > 20 and max(off) < 0.025, "every hit lies where the drummer plays that beat"
        grid = self.takes("drums", drum_groove=groove, follow_human_groove=False)
        assert grid["followed"]["groove"] is False
        assert all(abs(n["local_start"] * 4 - round(n["local_start"] * 4)) < 0.1 for n in grid["take_lanes"][0]["track"]["notes"])

    def test_too_busy_always_leaves_fewer_notes(self) -> None:
        for role in ("drums", "keys", "bass"):      # (each its own song: what one part taught counts for the whole song)
            profile = HumanFeelProfile(artist_id="default", project_id=role, base_dir=self.tmp_path)
            counts = [[len(t["track"]["notes"]) for t in self.takes(role, project_id=role)["take_lanes"]]]
            for _ in range(3):
                profile.record_feedback("selection_generate", "a", -1, ["too_busy", "more_space"], {"role": role})
                counts.append([len(t["track"]["notes"]) for t in self.takes(role, project_id=role)["take_lanes"]])
            for a, b in zip(counts, counts[1:]):
                assert all(y <= x for x, y in zip(a, b)), (role, counts)
            assert sum(counts[-1]) < sum(counts[0]), (role, counts)


# ---------------------------------------------------------------------------
# 7. Voice Conversion Regressions: Overwrites, Commands, Real Execution, Honesty
# ---------------------------------------------------------------------------


def _write_wav(path: Path, frames: int = 4410) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"\x10\x00" * frames)
    return path


_FAKE_RENDER = """
import sys, wave
def render(path):
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100); w.writeframes(b"\\x20\\x00" * 4410)
"""


class VoiceConvertCase(FixtureCase):
    @functools.cached_property
    def vc_home(self) -> Path:
        """A home with every optional dependency reported present; runtimes and weights are added per test."""
        tmp_path, monkeypatch = self.tmp_path, self.monkeypatch
        monkeypatch.delenv("HYPNOMIX_SEED_VC_DIR", raising=False)
        monkeypatch.delenv("HYPNOMIX_RVC_V2_DIR", raising=False)
        present = {"torch", "soundfile", "rvc_python"}
        monkeypatch.setattr(DVC, "_has_module", lambda name: name in present)
        monkeypatch.setattr(DVC.shutil, "which", lambda name, *a, **k: f"/usr/bin/{name}" if name == "ffmpeg" else None)
        _write_wav(tmp_path / "take.wav")
        _write_wav(tmp_path / "ref.wav")
        (tmp_path / "voice.pth").write_bytes(b"weights")
        return tmp_path


def _install_seed_vc(home: Path, inference_py: str) -> Path:
    folder = home / "models" / "seed-vc"
    (folder / "checkpoints").mkdir(parents=True)
    (folder / "checkpoints" / "model.pth").write_bytes(b"weights")
    (folder / "inference.py").write_text(inference_py, encoding="utf-8")
    return folder


def _seed_body(home: Path, **extra: object) -> dict:
    return {
        "backend": "seed_vc",
        "source_audio_path": str(home / "take.wav"),
        "reference_audio_path": str(home / "ref.wav"),
        **extra,
    }


def _rvc_body(home: Path, **extra: object) -> dict:
    return {
        "backend": "rvc_v2",
        "source_audio_path": str(home / "take.wav"),
        "model_path": str(home / "voice.pth"),
        **extra,
    }


class VoiceConvertRegressions(VoiceConvertCase):
    def test_voice_convert_refuses_every_existing_output(self) -> None:
        vc_home = self.vc_home
        other = _write_wav(vc_home / "someone_elses_mix.wav")
        hard = vc_home / "hard_link.wav"
        os.link(vc_home / "take.wav", hard)
        targets = [vc_home / "take.wav", vc_home / "ref.wav", other, hard]
        model_wav = vc_home / "model.wav"   # a model path is protected even before the file exists
        cases = [_seed_body(vc_home, output_path=str(p)) for p in targets]
        cases.append(_rvc_body(vc_home, output_path=str(vc_home / "voice.pth")))
        cases.append(_rvc_body(vc_home, model_path=str(model_wav), output_path=str(model_wav)))
        before = {p: p.read_bytes() for p in vc_home.iterdir() if p.is_file()}

        for body in cases:
            for dry in (True, False):
                code, res = DVC.convert_voice({**body, "dry_run": dry}, base_dir=vc_home)
                assert code == 400, body["output_path"]
                assert res["ok"] is False
        assert {p: p.read_bytes() for p in vc_home.iterdir() if p.is_file()} == before

    @unittest.skipIf(sys.platform not in ("darwin", "win32"), "case-blind file systems only")
    def test_voice_convert_refuses_case_variant_of_the_source(self) -> None:
        vc_home = self.vc_home
        # Neither file exists yet, so only the folded comparison can catch it
        code, res = DVC.convert_voice(
            {
                "backend": "seed_vc",
                "source_audio_path": str(vc_home / "Lead.wav"),
                "reference_audio_path": str(vc_home / "ref.wav"),
                "output_path": str(vc_home / "LEAD.WAV"),
                "dry_run": True,
            },
            base_dir=vc_home,
        )
        assert code == 400 and "never overwrites" in res["error"]

    def test_default_output_names_never_repeat(self) -> None:
        vc_home = self.vc_home
        names = {DVC.build_voice_convert_plan(_seed_body(vc_home), base_dir=vc_home)["output_path"] for _ in range(50)}
        assert len(names) == 50
        assert not any(Path(n).exists() for n in names)

    def test_the_new_take_is_called_after_the_vocal_in_the_song(self) -> None:
        vc_home = self.vc_home
        def name(**extra: object) -> str:
            return Path(DVC.build_voice_convert_plan(_seed_body(vc_home, **extra), base_dir=vc_home)["output_path"]).name
        self.assertRegex(name(take_name="Lead Vocal.2"), r"^Lead Vocal\.2 - new voice [0-9a-f]{8}\.wav$")
        self.assertRegex(name(), r"^take - new voice [0-9a-f]{8}\.wav$")
        self.assertRegex(name(take_name="../A/B: C?"), r"^A B C - new voice [0-9a-f]{8}\.wav$")     # never another folder
        self.assertLessEqual(len(name(take_name="x" * 400)), 120)

    def test_voice_convert_defaults_come_from_the_songs_profile(self) -> None:
        vc_home = self.vc_home
        ids = {"artist_id": "nick", "project_id": "/Songs/夜の歌"}
        HumanFeelProfile(**ids, base_dir=vc_home).update_preferences(keep_vibrato=False)

        def kept(**extra: object) -> tuple[float, float]:
            res = DVC.handle_post("/api/daw/voice-convert/plan", _seed_body(vc_home, **extra), base_dir=vc_home)
            assert res is not None and res[0] == 200, res
            human = res[1]["human_preservation"]
            return human["keep_human_vibrato"], human["keep_human_breath"]

        assert kept(**ids) == (0.5, 0.85)
        assert kept(**ids, keep_human_vibrato=None) == (0.5, 0.85)
        assert kept(**ids, keep_human_vibrato=1.0, keep_human_breath=0.0) == (1.0, 0.0)   # the request always wins
        assert kept() == (0.9, 0.85)                                    # no song named
        assert kept(artist_id="nick", project_id="another") == (0.9, 0.85)

        # Switched off still never re-tunes the singer out of the song's key
        plan = DVC.build_voice_convert_plan(_seed_body(vc_home, **ids), base_dir=vc_home)
        assert plan["backend_params"]["f0_condition"] is True and plan["backend_params"]["auto_f0_adjust"] is False

        # The dialog's starting values
        for query, vibrato in (({k: [v] for k, v in ids.items()}, 0.5), (ids, 0.5), (None, 0.9)):
            caps = DVC.handle_get("/api/daw/voice-convert/capabilities", query, base_dir=vc_home)
            assert caps is not None
            assert caps[1]["human_preservation_defaults"] == {"keep_human_vibrato": vibrato, "keep_human_breath": 0.85}

    def test_voice_convert_survives_an_unreadable_profile(self) -> None:
        vc_home = self.vc_home
        path = HumanFeelProfile("nick", "vox", vc_home).storage_path
        path.parent.mkdir(parents=True)
        path.write_text("{ not json", encoding="utf-8")
        plan = DVC.build_voice_convert_plan(_seed_body(vc_home, artist_id="nick", project_id="vox"), base_dir=vc_home)
        assert plan["human_preservation"]["keep_human_vibrato"] == 0.9
        assert path.read_text(encoding="utf-8") == "{ not json"

    def test_rvc_protect_polarity(self) -> None:
        vc_home = self.vc_home
        def protect(breath: float) -> float:
            plan = DVC.build_voice_convert_plan(_rvc_body(vc_home, keep_human_breath=breath), base_dir=vc_home)
            cmd = plan["command_preview"]
            assert float(cmd[cmd.index("-pr") + 1]) == plan["backend_params"]["protect"]
            return plan["backend_params"]["protect"]

        assert protect(1.0) <= 0.15
        assert protect(0.0) >= 0.45
        self.assertAlmostEqual(protect(0.85), 0.12, delta=0.01)
        assert protect(1.0) < protect(0.5) < protect(0.0)

    @cases(
        ("accelerator", "device"), [("mps", "mps"), ("cuda", "cuda:0"), ("cpu", "cpu:0")]
    )
    def test_rvc_command_uses_the_real_cli(self, accelerator: str, device: str) -> None:
        vc_home, monkeypatch = self.vc_home, self.monkeypatch
        info = {**DVC._platform_info(), "accelerator": accelerator}
        monkeypatch.setattr(DVC, "_platform_info", lambda: info)
        plan = DVC.build_voice_convert_plan(_rvc_body(vc_home), base_dir=vc_home)
        cmd = plan["command_preview"]
        assert cmd[:4] == [sys.executable, "-m", "rvc_python", "cli"]
        flags = dict(zip(cmd[4::2], cmd[5::2]))
        assert flags["-i"] == str(vc_home / "take.wav")
        assert flags["-o"] == plan["output_path"]
        assert flags["-mp"] == str(vc_home / "voice.pth")
        assert flags["-de"] == device
        assert flags["-fr"] == str(plan["backend_params"]["filter_radius"])

    def test_seed_vc_run_creates_a_new_take_each_time(self) -> None:
        vc_home = self.vc_home
        script = _FAKE_RENDER + "import os\nout = sys.argv[sys.argv.index('--output') + 1]\n"
        script += "assert os.path.isdir(out) and os.path.isfile('inference.py')\nrender(os.path.join(out, 'vc_take_ref.wav'))\n"
        _install_seed_vc(vc_home, script)
        source = (vc_home / "take.wav").read_bytes()

        outputs = []
        for _ in range(2):
            code, res = DVC.convert_voice(_seed_body(vc_home), base_dir=vc_home)
            assert code == 200, res.get("error")
            assert res["ok"] is True and res["executed"] is True and res["output_created"] is True
            outputs.append(Path(res["output_path"]))
        assert outputs[0] != outputs[1]
        for out in outputs:
            with wave.open(str(out), "rb") as w:
                assert w.getnframes() == 4410
        assert (vc_home / "take.wav").read_bytes() == source
        assert not list(vc_home.glob("hypnomix-work-*"))   # nothing temporary left beside the takes

    @cases(
        "inference_py",
        [
            "print('done')\n",
            "import sys, os\nopen(os.path.join(sys.argv[sys.argv.index('--output') + 1], 'vc.wav'), 'wb').close()\n",
            "import sys\nsys.exit('CUDA exploded')\n",
        ],
        ids=["writes nothing", "writes an empty file", "crashes"],
    )
    def test_seed_vc_run_without_audio_is_a_failure(self, inference_py: str) -> None:
        vc_home = self.vc_home
        _install_seed_vc(vc_home, inference_py)
        code, res = DVC.convert_voice(_seed_body(vc_home), base_dir=vc_home)
        assert code == 500
        assert res["ok"] is False and res["output_created"] is False and res["error"]
        assert not Path(res["output_path"]).exists()
        assert not list(vc_home.glob("hypnomix-work-*"))

    def test_rvc_run_publishes_the_rendered_take(self) -> None:
        vc_home, monkeypatch = self.vc_home, self.monkeypatch
        pkg = vc_home / "fake_site" / "rvc_python"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text("", encoding="utf-8")
        (pkg / "__main__.py").write_text(
            _FAKE_RENDER + "assert sys.argv[1] == 'cli'\nrender(sys.argv[sys.argv.index('-o') + 1])\n", encoding="utf-8"
        )
        monkeypatch.setenv("PYTHONPATH", str(pkg.parent))
        code, res = DVC.convert_voice(_rvc_body(vc_home, output_path=str(vc_home / "new_take.wav")), base_dir=vc_home)
        assert code == 200, res.get("error")
        assert res["output_path"] == str(vc_home / "new_take.wav")
        assert (vc_home / "new_take.wav").stat().st_size > 0

    def test_an_engine_with_its_own_python_environment_is_found_and_run_in_it(self) -> None:
        """The installed app's own Python has no torch and takes no packages: the engine's .venv must count."""
        import venv
        vc_home, monkeypatch = self.vc_home, self.monkeypatch
        monkeypatch.setattr(DVC, "_has_module", lambda name: False)
        script = _FAKE_RENDER + "import os, torch\nassert 'PYTHONPATH' not in os.environ\n"
        script += "render(os.path.join(sys.argv[sys.argv.index('--output') + 1], 'vc.wav'))\n"
        seed = _install_seed_vc(vc_home, script)

        def cap() -> dict:
            return DVC.detect_voice_convert_capabilities(base_dir=vc_home)["backends"]["seed_vc"]

        assert not cap()["available"]
        assert any(".venv" in step and str(seed) in cap()["setup_steps"][1] for step in cap()["setup_steps"])
        venv.create(seed / ".venv", with_pip=False, symlinks=sys.platform != "win32")
        assert not cap()["available"], "an empty environment is not an engine"
        site = next((seed / ".venv").rglob("site-packages"))
        for name in ("torch", "soundfile"):
            (site / f"{name}.py").write_text("", encoding="utf-8")
        monkeypatch.setenv("PYTHONPATH", str(vc_home))
        assert cap()["available"], cap()["missing_dependencies"]
        code, res = DVC.convert_voice(_seed_body(vc_home, output_path=str(vc_home / "own.wav")), base_dir=vc_home)
        assert code == 200, res.get("error")
        assert Path(res["command_preview"][0]).is_relative_to(seed / ".venv")
        assert (vc_home / "own.wav").stat().st_size > 0

    def test_a_file_that_appears_while_rendering_is_kept(self) -> None:
        vc_home = self.vc_home
        target = vc_home / "wanted.wav"
        script = _FAKE_RENDER + "import os\nrender(os.path.join(sys.argv[sys.argv.index('--output') + 1], 'vc.wav'))\n"
        script += f"open({str(target)!r}, 'wb').write(b'recorded meanwhile')\n"
        _install_seed_vc(vc_home, script)
        code, res = DVC.convert_voice(_seed_body(vc_home, output_path=str(target)), base_dir=vc_home)
        assert code == 409 and res["ok"] is False
        assert target.read_bytes() == b"recorded meanwhile"

    def test_capabilities_need_both_runtime_and_model(self) -> None:
        vc_home, monkeypatch = self.vc_home, self.monkeypatch
        def available(backend: str) -> bool:
            return DVC.detect_voice_convert_capabilities(base_dir=vc_home)["backends"][backend]["available"]

        assert not available("rvc_v2")   # rvc_python importable, no voice model
        models = vc_home / "models" / "rvc-v2"
        models.mkdir(parents=True)
        (models / "singer.pth").write_bytes(b"weights")
        assert available("rvc_v2")
        monkeypatch.setattr(DVC, "_has_module", lambda name: name in {"torch", "soundfile"})
        assert not available("rvc_v2")   # a .pth alone cannot run

        seed = vc_home / "models" / "seed-vc"
        (seed / "checkpoints").mkdir(parents=True)
        (seed / "checkpoints" / "model.pth").write_bytes(b"weights")
        assert not available("seed_vc")   # weights without inference.py
        (seed / "inference.py").write_text("", encoding="utf-8")
        assert available("seed_vc")
        (seed / "checkpoints" / "model.pth").unlink()
        assert not available("seed_vc")   # inference.py without weights


# ---------------------------------------------------------------------------
# 8. Browser Scripts in Node: Honest Save Status, Shared Ids, Take-Lane Shape
# ---------------------------------------------------------------------------

JS_DIR = Path(DG.__file__).resolve().parent / "daw" / "js"
NODE = shutil.which("node")
needs_node = unittest.skipIf(NODE is None, "node is required for the browser script checks")

_JS_HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
class El {
  constructor(tag) {
    this.nodeType = 1; this.tagName = String(tag).toUpperCase(); this.id = ''; this.children = [];
    this.parentNode = null; this.attrs = {}; this.L = {}; this.style = {}; this._t = ''; this._c = new Set();
    this.hidden = false; this.disabled = false; this.checked = false; this.value = '';
    const c = this._c;
    this.classList = {
      add: (...k) => k.forEach((x) => c.add(x)), remove: (...k) => k.forEach((x) => c.delete(x)),
      contains: (k) => c.has(k),
      toggle: (k, on) => { const v = on === undefined ? !c.has(k) : !!on; if (v) c.add(k); else c.delete(k); return v; },
    };
  }
  get className() { return [...this._c].join(' '); }
  set className(v) { this._c.clear(); String(v).split(/\s+/).filter(Boolean).forEach((k) => this._c.add(k)); }
  get textContent() { return this.children.length ? this.children.map((k) => k.textContent).join('') : this._t; }
  set textContent(v) { this._t = String(v); this.children = []; }
  set innerHTML(v) { this.textContent = v; }
  get firstChild() { return this.children[0] || null; }
  get isConnected() { return true; }
  appendChild(k) { if (typeof k === 'string') k = { textContent: k, children: [] }; k.parentNode = this; this.children.push(k); return k; }
  append(...ks) { ks.forEach((k) => k != null && this.appendChild(k)); }
  replaceChildren(...ks) { this.children = []; this.append(...ks); }
  removeChild(k) { this.children = this.children.filter((x) => x !== k); return k; }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  setAttribute(k, v) {
    this.attrs[k] = String(v);
    if (k === 'id' || k === 'value') this[k] = String(v);
    if (k === 'class') this.className = v;
    if (['hidden', 'disabled', 'checked'].includes(k)) this[k] = true;
  }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(t, f) { (this.L[t] = this.L[t] || []).push(f); }
  removeEventListener() {}
  focus() {}
  closest() { return null; }
  all() { return this.children.flatMap((k) => (k.all ? [k, ...k.all()] : [])); }
  querySelectorAll() { return []; }
  querySelector(s) { return this.all().find((k) => s[0] === '#' && k.id === s.slice(1)) || null; }
  click() { (this.L.click || []).forEach((f) => f({ type: 'click', target: this, preventDefault() {}, stopPropagation() {} })); }
}
const body = new El('body');
const store = {};
const calls = [];
let reply = () => ({ status: 200, data: { ok: true } });
const win = {
  console, setTimeout, clearTimeout, setInterval: () => 0, clearInterval() {},
  requestAnimationFrame: (f) => setTimeout(f, 0), addEventListener() {}, removeEventListener() {},
  localStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } },
  document: {
    body, head: new El('head'), documentElement: new El('html'), readyState: 'complete', activeElement: null,
    createElement: (t) => new El(t), createTextNode: (t) => ({ nodeType: 3, textContent: String(t), children: [] }),
    getElementById: (id) => body.all().find((k) => k.id === id) || null,
    querySelector: (s) => body.querySelector(s), querySelectorAll: () => [],
    addEventListener() {}, removeEventListener() {},
  },
  fetch: async (url, o) => {
    const call = { url, method: (o && o.method) || 'GET', body: o && o.body ? JSON.parse(o.body) : null };
    calls.push(call);
    const r = reply(call);
    if (!r) throw new Error('network down');
    return { ok: r.status < 400, status: r.status, json: async () => r.data };
  },
};
win.window = win;
win.HX = {
  S: { session: { name: 'Song', tempo: 100, meter: [4, 4], lengthBeats: 8, tracks: [], returns: [{ name: 'Hall' }, { name: 'Echo' }] },
       history: [], future: [1], ui: {} },
  toast() {}, emit() {}, on() {}, select() {},
};
const HX = win.HX;
const ctx = vm.createContext(win);
const load = (...names) => names.forEach((n) => vm.runInContext(fs.readFileSync(process.env.JS_DIR + '/' + n + '.js', 'utf8'), ctx, { filename: n }));
const settle = async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0)); };
const button = (root, text) => root.all().find((k) => k.tagName === 'BUTTON' && k.textContent.includes(text));
const posts = (part) => calls.filter((c) => c.method === 'POST' && c.url.includes(part)).map((c) => c.body);
"""


def _run_js(scenario: str) -> dict:
    assert NODE is not None
    script = _JS_HARNESS + "\n(async () => {\n" + scenario + "\n})().catch((e) => { console.error(e); process.exit(1); });\n"
    proc = subprocess.run(
        [NODE, "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60),
        env={**os.environ, "JS_DIR": str(JS_DIR)}, **tools.no_window_kwargs(),
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


# A small stand-in for the profile store, so the switches are tested against real answers
_JS_PROFILE_SERVER = r"""
const FIELDS = ['keep_vibrato', 'keep_breath', 'human_timing_anchor'];
const db = {};
const row = (id) => (db[id] = db[id] || { keep_vibrato: true, keep_breath: true, human_timing_anchor: true });
let down = null;
const server = (c) => {
  if (down) return down();
  const id = c.body ? c.body.project_id : new URL(c.url, 'http://x').searchParams.get('project_id');
  if (c.body) FIELDS.forEach((f) => { if (f in c.body) row(id)[f] = c.body[f]; });
  return { status: 200, data: { ok: true, profile: Object.assign({}, row(id)) } };
};
reply = server;
const emitted = [];
HX.emit = (name, v) => { if (name === 'human-feel-nuance') emitted.push(v); };
const sw = (id) => body.all().find((k) => k.attrs && k.attrs['data-nuance'] === id);
const note = () => body.all().find((k) => k.classList && k.classList.contains('hx-hf-nuance-status'));
const shown = () => ({ text: note().textContent, error: note().classList.contains('is-error') });
const cache = () => JSON.parse(store[Object.keys(store).find((k) => k.includes('Song'))]);
"""


# A stand-in for the engine: it owns its tracks, as the real one does, and can refuse one tool
_JS_ENGINE = r"""
const eng = { tracks: [], calls: [], refuse: '', next: 100 };
const toasts = [];
HX.toast = (m) => toasts.push(m);
HX.S.session.meter = [3, 4]; HX.S.session.path = '/srv/song/song.ardour';
HX.beatsToSamples = (b) => Math.round(b * 28800);
HX.api = { inApp: true, post: async (u, b) => { eng.calls.push([u, b]); if (eng.noKit === b.id) throw new Error('unknown kit'); return { path: '/srv/kits/' + b.id.split(':').pop() + '.sf2', instrument: 'urn:kit-player', name: 'Kit' }; } };
HX.mcp = {
  connected: true,
  tools: ['track_add_midi', 'track_remove', 'plugin_list_available', 'sf2_load', 'track_set_color', 'track_set_fader_db',
    'midi_note_import_json_to_new_region_samples', 'midi_note_import_json_to_new_region_bbt'],
  has: (n) => HX.mcp.tools.includes(n),
  call: async (name, args) => {
    eng.calls.push([name, JSON.parse(JSON.stringify(args))]);
    await new Promise((r) => setTimeout(r, 0));
    if (eng.refuse === name) throw new Error('refused ' + name);
    if (name === 'track_add_midi') {
      const id = String(eng.next++);
      eng.tracks.push({ id, name: args.name, notes: 0 });
      return { track_id: id, instrument: { processor_id: id + '-p' } };
    }
    if (name === 'track_remove') { eng.tracks = eng.tracks.filter((t) => t.id !== args.track_id); return { ok: true }; }
    if (name === 'plugin_list_available') return { plugins: [{ name: 'Surge XT Effects', pluginId: 'fx', isInstrument: false }, { name: 'Surge XT', pluginId: 'surge', isInstrument: true }] };
    if (name.startsWith('midi_note_import')) {
      const t = eng.tracks.find((x) => x.id === args.trackId);
      t.notes = args.midi.midi_events.length;
      return { region: { regionId: 'r' + t.id } };
    }
    return { ok: true };
  },
};
let queue = Promise.resolve();
HX.serial = (fn) => (queue = queue.then(fn, fn));
// Reading the song again replaces every track object with what the engine has
HX.reloadKeepingHistory = async () => {
  HX.S.session = Object.assign({}, HX.S.session, {
    tracks: eng.tracks.map((t) => ({ id: t.id, name: t.name, kind: 'midi', real: true, clips: t.notes ? [{ id: 'r' + t.id, real: true }] : [] })),
  });
};
const names = () => eng.calls.map((c) => c[0]);
const args = (n) => eng.calls.filter((c) => c[0] === n).map((c) => c[1]);
const ids = () => HX.S.session.tracks.map((t) => t.id);
"""


class BrowserScripts(FixtureCase):
    @needs_node
    @cases("script", ["human_feel", "ask_ai_selection", "gen_sidebar", "hypnojam"])
    def test_browser_scripts_parse(self, script: str) -> None:
        assert NODE is not None
        proc = subprocess.run(
            [NODE, "--check", str(JS_DIR / f"{script}.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30), **tools.no_window_kwargs(),
        )
        assert proc.returncode == 0, proc.stderr

    @needs_node
    def test_human_feel_js_only_says_saved_after_the_app_confirms(self) -> None:
        out = _run_js(r"""
load('human_feel');
await settle();
const bar = HX.humanFeel.renderFeedbackBar('selection_generate', 'a1');
const status = bar.all().find((k) => k.classList.contains('hx-hf-fb-status'));
const out = { failures: [] };
const failures = [
  () => ({ status: 500, data: { ok: false, error: 'Could not save to disk' } }),
  () => ({ status: 200, data: { ok: false, error: 'nope' } }),
  () => ({ status: 404, data: null }),
  () => null,
];
for (const f of failures) {
  reply = f;
  const res = await HX.humanFeel.recordFeedback('t', 'a1', 1, ['loved_groove']);
  button(bar, 'Love').click();
  const pending = status.textContent;
  await settle();
  const pref = await HX.humanFeel.setPreferences({ human_feel_preserve: 0.4 });
  out.failures.push({
    ok: res.ok, error: res.error, pending, shown: status.textContent, isError: status.classList.contains('is-error'),
    count: HX.humanFeel.getState().feedback_count, prefOk: pref.ok, disabled: button(bar, 'Love').disabled,
  });
}
reply = () => ({ status: 200, data: { ok: true, entry: {}, guidance: { feedback_count: 1 } } });
button(bar, 'Love').click();
await settle();
out.success = { shown: status.textContent, isError: status.classList.contains('is-error'), count: HX.humanFeel.getState().feedback_count };
console.log(JSON.stringify(out));
""")
        assert len(out["failures"]) == 4
        for f in out["failures"]:
            assert f["ok"] is False and f["error"]
            assert "saved" not in f["pending"].lower() and "saved" not in f["shown"].lower()
            assert f["shown"] == "Could not save feedback — retry" and f["isError"] is True
            assert f["count"] == 0 and f["prefOk"] is False
            assert f["disabled"] is False   # so the retry can be pressed
        assert out["success"]["shown"].startswith("Saved") and out["success"]["isError"] is False
        assert out["success"]["count"] == 1

    @needs_node
    def test_human_feel_js_restores_and_saves_the_nuance_switches(self) -> None:
        out = _run_js(_JS_PROFILE_SERVER + r"""
row('Song').keep_breath = false;
load('human_feel');
await settle();
HX.humanFeel.open();
await settle();
const out = { restored: HX.humanFeel.getNuance(), breath: sw('breath').attrs['aria-pressed'], idle: shown(), emitted: emitted.slice(),
  postsOnLoad: posts('human-feel').length };
sw('vibrato').click();
out.pending = shown();
await settle();
out.done = shown();
out.posts = posts('human-feel/profile');
out.db = Object.assign({}, row('Song'));
out.unsaved = HX.humanFeel.getState().nuance_unsaved;
console.log(JSON.stringify(out));
""")
        assert out["restored"] == {"vibrato": True, "breath": False, "timing": True}
        assert out["breath"] == "false" and out["postsOnLoad"] == 0
        assert out["emitted"][-1]["breath"] is False   # other panels hear about the restored switch
        assert out["idle"]["text"].startswith("Saved with this song")
        assert out["pending"]["text"].endswith("Saving…") and "Saved" not in out["pending"]["text"]
        assert out["done"] == {"text": "Keep Vibrato is off: Ask AI gets no note about vibrato. Saved with this song.", "error": False}
        assert out["posts"] == [{"artist_id": "default", "project_id": "Song", "keep_vibrato": False}]
        assert out["db"] == {"keep_vibrato": False, "keep_breath": False, "human_timing_anchor": True}
        assert out["unsaved"] == []

    @needs_node
    def test_human_feel_js_never_claims_an_unsaved_nuance_switch(self) -> None:
        out = _run_js(_JS_PROFILE_SERVER + r"""
load('human_feel');
await settle();
HX.humanFeel.open();
await settle();
const out = { failures: [] };
for (const f of [
  () => null,
  () => ({ status: 500, data: { ok: false, error: 'Could not save to disk: No space left' } }),
  () => ({ status: 404, data: null }),
  () => ({ status: 200, data: { ok: true, profile: { human_feel_preserve: 0.85 } } }),   // an app that ignores the switch
]) {
  down = f;
  const res = await HX.humanFeel.setNuance('timing', !HX.humanFeel.getNuance().timing);
  out.failures.push(Object.assign({ ok: res.ok, reason: res.error, unsaved: res.nuance_unsaved, cached: cache().nuance_unsaved }, shown()));
}
await HX.humanFeel.setNuance('timing', false);
down = null;
HX.humanFeel.close();
HX.humanFeel.open();   // tries again by itself
await settle();
out.retried = Object.assign({ db: row('Song').human_timing_anchor, unsaved: HX.humanFeel.getState().nuance_unsaved, on: HX.humanFeel.getNuance().timing }, shown());
console.log(JSON.stringify(out));
""")
        assert len(out["failures"]) == 4
        for f in out["failures"]:
            assert f["ok"] is False and f["reason"] and f["error"] is True
            assert f["text"].startswith("Not saved: Human Timing Anchor (") and "Saved with" not in f["text"]
            assert f["unsaved"] == ["timing"] and f["cached"] == {"timing": True}
        assert "No space left" in out["failures"][1]["text"]
        retried = out["retried"]
        assert (retried["db"], retried["on"], retried["unsaved"], retried["error"]) == (False, False, [], False)
        assert retried["text"].startswith("Saved with this song")

    @needs_node
    def test_human_feel_js_quick_presses_and_late_answers_keep_the_last_choice(self) -> None:
        out = _run_js(_JS_PROFILE_SERVER + r"""
load('human_feel');
await settle();
const held = [];
const plain = win.fetch;
win.fetch = (url, o) => new Promise((go) => { const r = plain(url, o); held.push(() => go(r)); });
const release = async () => { held.shift()(); await settle(); };
const out = {};
// Three presses while the first save is on its way: one request at a time, last press wins
HX.humanFeel.setNuance('breath', false);
HX.humanFeel.setNuance('breath', true);
const last = HX.humanFeel.setNuance('breath', false);
HX.humanFeel.setNuance('vibrato', false);
await settle();
out.atOnce = held.length;
await release();
while (held.length) await release();
out.ok = (await last).ok;
out.quick = { db: Object.assign({}, row('Song')), ui: HX.humanFeel.getNuance(), unsaved: HX.humanFeel.getState().nuance_unsaved };
// A profile asked for before a press, and answered after its save, is out of date
HX.humanFeel.refresh();
await settle();
HX.humanFeel.setNuance('vibrato', true);
await settle();
held.splice(1, 1)[0]();
await settle();
await release();
out.late = { db: row('Song').keep_vibrato, ui: HX.humanFeel.getNuance().vibrato };
// Another song opens while a save is on its way
HX.humanFeel.setNuance('timing', false);
await settle();
HX.S.session.name = 'Second';
HX.humanFeel.refresh();
await settle();
while (held.length) await release();
out.second = { ui: HX.humanFeel.getNuance(), db: row('Second'), first: row('Song').human_timing_anchor };
console.log(JSON.stringify(out));
""")
        assert out["atOnce"] == 1 and out["ok"] is True
        assert out["quick"]["db"] == {"keep_vibrato": False, "keep_breath": False, "human_timing_anchor": True}
        assert out["quick"]["ui"] == {"vibrato": False, "breath": False, "timing": True}
        assert out["quick"]["unsaved"] == []
        assert out["late"] == {"db": True, "ui": True}
        assert out["second"]["ui"] == {"vibrato": True, "breath": True, "timing": True}
        assert out["second"]["db"]["human_timing_anchor"] is True and out["second"]["first"] is False

    @needs_node
    def test_human_feel_js_moves_an_older_computer_only_choice_into_the_profile(self) -> None:
        out = _run_js(_JS_PROFILE_SERVER + r"""
store['hx_human_feel_profile_v1:' + JSON.stringify(['default', 'Song'])] = JSON.stringify({ vocal_nuance: { vibrato: true, breath: false, timing: true } });
load('human_feel');
await settle();
console.log(JSON.stringify({ posts: posts('human-feel/profile'), db: row('Song'), ui: HX.humanFeel.getNuance() }));
""")
        assert out["posts"] == [{"artist_id": "default", "project_id": "Song", "keep_breath": False}]
        assert out["db"]["keep_breath"] is False and out["ui"]["breath"] is False

    @needs_node
    @cases("with_human_feel", [True, False], ids=["human_feel loaded", "human_feel absent"])
    def test_every_script_sends_the_same_ids_and_meter(self, with_human_feel: bool) -> None:
        out = _run_js(("load('human_feel');\n" if with_human_feel else "") + r"""
Object.assign(HX.S.session, { artist_id: 'nick', path: '/Songs/夜の歌', id: 's1', meter: [6, 8] });
HX.getSongKey = () => ({ root: 2, scaleId: 'pent_minor' });
load('hypnojam', 'ask_ai_selection', 'gen_sidebar');
reply = (c) => ({ status: 200, data: { ok: true, config: {}, selection: { start_bar: 1, end_bar: 4 }, take_lanes: [] } });
await HX.hypnoJam.refresh();
await HX.syncHypnoJamHumanFeel();
await HX.genSidebar.regenerateSelectionPart();
HX.askAIForSelection({ kind: 'song' });
button(body, 'Regenerate Selection').click();
await settle();
button(body, 'Too Busy').click();
await settle();
if (HX.humanFeel) await HX.humanFeel.setPreferences({ ai_support_level: 'whisper' });
console.log(JSON.stringify({
  ids: HX.humanFeel ? HX.humanFeel.getContextIds() : null,
  sync: posts('human-feel-sync'), generate: posts('generate/selection'), feedback: posts('human-feel/feedback'),
  profile: posts('human-feel/profile'), status: calls.filter((c) => c.url.includes('hypnojam/status')).map((c) => c.url).pop(),
}));
""")
        expected = {"artist_id": "nick", "project_id": "/Songs/夜の歌"}
        if with_human_feel:
            assert out["ids"] == expected
            assert len(out["profile"]) == 1
        assert len(out["sync"]) == 1 and len(out["generate"]) == 2 and len(out["feedback"]) == 1
        for body in out["sync"] + out["generate"] + out["feedback"] + out["profile"]:
            assert {k: body[k] for k in expected} == expected
        for body in out["generate"]:
            assert body["beats_per_bar"] == 3   # 6/8 in quarter-note beats
            assert (body["root"], body["scale"].lower()) == ("D", "pentatonic minor")
        assert "artist_id=nick" in out["status"] and "project_id=%2FSongs%2F" in out["status"]

    @needs_node
    def test_fallback_feedback_rows_never_claim_an_unsaved_save(self) -> None:
        out = _run_js(r"""
load('ask_ai_selection', 'gen_sidebar');
const result = { ok: true, action_id: 'a', selection: { start_bar: 1, end_bar: 4 }, take_lanes: [{ label: 'Take A', track: { notes: [] } }] };
let feedback = null;
reply = (c) => (c.url.includes('human-feel/feedback') ? feedback() : { status: 200, data: result });
HX.askAIForSelection({ kind: 'song' });
button(body, 'Regenerate Selection').click();
await settle();
const status = body.all().find((k) => k.classList.contains('hx-aai-fb-status'));
const out = [];
for (const f of [() => null, () => ({ status: 500, data: {} }), () => ({ status: 200, data: { ok: false } }), () => ({ status: 200, data: { ok: true } })]) {
  feedback = f;
  button(body, 'Love').click();
  const pending = status.textContent;
  await settle();
  out.push({ pending, shown: status.textContent, isError: status.classList.contains('is-error') });
}
console.log(JSON.stringify({ out }));
""")["out"]
        assert [o["pending"] for o in out] == ["Saving…"] * 4
        assert [o["shown"] for o in out] == ["Could not save feedback — retry"] * 3 + ["Saved (Love)"]
        assert [o["isError"] for o in out] == [True, True, True, False]

    @needs_node
    def test_take_lanes_have_the_studio_track_shape_and_undo(self) -> None:
        tmp_path = self.tmp_path
        lane = DG.generate_selection_part(
            {"start_bar": 3, "end_bar": 4, "role": "drums", "beats_per_bar": 3, "num_takes": 1}, base_dir=tmp_path
        )["take_lanes"][0]
        out = _run_js("const lane = " + json.dumps(lane) + r""";
HX.S.session.tracks.push({ id: 'human', name: 'Lead Vocal', clips: [] });
const human = JSON.stringify(HX.S.session.tracks[0]);
load('ask_ai_selection', 'gen_sidebar');
const added = [HX.addAiTakeLane(lane), HX.genSidebar.applySelectionTakeLane(lane)];
const s = HX.S.session;
const out = {
  added, tracks: JSON.parse(JSON.stringify(s.tracks)), length: s.lengthBeats, history: HX.S.history.length,
  future: HX.S.future.length, humanSame: JSON.stringify(s.tracks[0]) === human,
};
HX.S.history[1].undo(); HX.S.history[0].undo();
out.afterUndo = [s.tracks.length, s.lengthBeats];
HX.S.history[0].redo();
out.afterRedo = [s.tracks.length, s.lengthBeats];
console.log(JSON.stringify(out));
""")
        assert out["added"] == [True, True] and out["humanSame"] is True
        takes = out["tracks"][1:]
        assert len(takes) == 2 and takes[0]["id"] != takes[1]["id"]
        for t in takes:
            assert t["kind"] == t["type"] == "midi"
            assert t["meter"] == {"l": -60, "r": -60, "pk": -60, "clip": False}
            assert [(x["index"], x["name"]) for x in t["sends"]] == [(0, "Hall"), (1, "Echo")]
            assert t["slots"] == [] and t["height"] > 0 and t["drumRack"] is True
            assert (t["pan"], t["mute"], t["solo"], t["arm"]) == (0, False, False, False)
            clip = t["clips"][0]
            assert (clip["start"], clip["len"]) == (6, 6)
            assert len(clip["notes"]) == lane["note_count"]
            assert len({n["id"] for n in clip["notes"]}) == len(clip["notes"])
            for note, src in zip(clip["notes"], lane["track"]["notes"]):
                # Relative to the clip, as the piano roll reads them, under both naming styles
                assert note["t"] == note["start"] == src["local_start"]
                assert note["len"] == note["dur"] == src["dur"]
                assert note["vel"] == note["velocity"] == src["vel"]
                assert note["noteId"] == note["id"] and note["pitch"] == src["pitch"]
        assert out["length"] == 12 and out["history"] == 2 and out["future"] == 0
        assert out["afterUndo"] == [1, 8] and out["afterRedo"] == [2, 12]

    @needs_node
    @cases("role,instrument", [("drums", "urn:kit-player"), ("bass", "surge")])
    def test_take_lane_is_made_in_the_connected_engine_with_sound_and_notes(self, role: str, instrument: str) -> None:
        tmp_path = self.tmp_path
        lane = DG.generate_selection_part(
            {"start_bar": 3, "end_bar": 4, "role": role, "beats_per_bar": 3, "num_takes": 1}, base_dir=tmp_path
        )["take_lanes"][0]
        out = _run_js(_JS_ENGINE + "const lane = " + json.dumps(lane) + r""";
load('ask_ai_selection');
const out = { sync: HX.addAiTakeLane(lane), shownAtOnce: HX.S.session.tracks.length };
await queue;
out.add = args('track_add_midi'); out.kit = args('sf2_load'); out.midi = args('midi_note_import_json_to_new_region_samples');
out.after = ids(); out.engine = eng.tracks.slice(); out.toast = toasts[toasts.length - 1];
await HX.S.history[0].undo();
out.undone = [ids(), eng.tracks.length];
await HX.S.history[0].redo();
out.redone = [ids(), eng.tracks.map((t) => [t.id, t.notes])];
console.log(JSON.stringify(out));
""")
        assert out["sync"] is True and out["shownAtOnce"] == 1
        assert [a["instrument"] for a in out["add"]] == [instrument]
        if role == "drums":
            assert out["kit"] == [{"track_id": "100", "processor_id": "100-p", "path": "/srv/kits/played-tight.sf2"}]
        else:
            assert out["kit"] == []
        (midi,) = out["midi"]
        assert (midi["trackId"], midi["startSample"], midi["endSample"]) == ("100", 6 * 28800, 12 * 28800)
        events = midi["midi"]["midi_events"]
        assert midi["midi"]["time_signature"] == "3/4" and len(events) == lane["note_count"]
        assert {e["channel"] for e in events} == ({10} if role == "drums" else {1})
        # bar and beat count from the start of the clip, in 3/4, and keep the human timing
        got = sorted((round((e["bar"] - 1) * 3 + e["b"] - 1, 6), e["n"], e["v"]) for e in events)
        assert got == sorted((round(n["local_start"], 6), n["pitch"], n["vel"]) for n in lane["track"]["notes"])
        assert out["after"] == ["100"] and out["engine"][0]["notes"] == lane["note_count"]
        assert "no sound" not in out["toast"]
        assert out["undone"] == [[], 0]
        assert out["redone"] == [["101"], [["101", lane["note_count"]]]]

    @needs_node
    def test_drums_for_a_selection_play_on_the_kit_of_their_style(self) -> None:
        from hypnomix.app import daw_drum_kits as DK
        self.assertEqual(set(DG._STYLE_BEAT), set(DG.STYLES))
        lanes = {}
        for genre in DG.STYLES:
            for role in ("drums", "percussion"):
                kit = DG.generate_selection_part({"role": role, "genre_preset": genre, "num_takes": 1}, base_dir=self.tmp_path)["take_lanes"][0]["track"]["drum_kit"]
                self.assertTrue(DK.is_kit(kit), kit)
                played = {n["pitch"] for take in DG.generate_selection_part({"role": role, "genre_preset": genre, "num_takes": 3}, base_dir=self.tmp_path)["take_lanes"]
                          for n in take["track"]["notes"]}
                self.assertEqual(sorted(p for p in played if p not in DK._VOICE_OF), [], f"{genre} {role}: the kit file has no sound for these")
            lanes[genre] = kit
        self.assertEqual((lanes["house"], lanes["trap"], lanes["lofi"], lanes["dubstep"]), ("house", "trap", "played-dusty", "halftime"))
        self.assertNotIn("drum_kit", DG.generate_selection_part({"role": "bass", "num_takes": 1}, base_dir=self.tmp_path)["take_lanes"][0]["track"])
        lane = DG.generate_selection_part({"role": "drums", "genre_preset": "house", "num_takes": 1}, base_dir=self.tmp_path)["take_lanes"][0]
        out = _run_js(_JS_ENGINE + "const lane = " + json.dumps(lane) + r""";
load('ask_ai_selection');
HX.addAiTakeLane(lane); await queue;
eng.noKit = 'gen:drums:house';
HX.addAiTakeLane(lane); await queue;
console.log(JSON.stringify(args('sf2_load').map((a) => a.path)));
""")
        self.assertEqual(out, ["/srv/kits/house.sf2", "/srv/kits/played-studio.sf2"])

    @needs_node
    def test_a_take_stands_on_the_bars_of_a_song_whose_meter_changes(self) -> None:
        lane = DG.generate_selection_part({"start_bar": 2, "end_bar": 4, "role": "drums", "num_takes": 1}, base_dir=self.tmp_path)["take_lanes"][0]
        lane["track"]["notes"] = [{"pitch": 36, "local_start": t, "dur": 0.2, "vel": 90} for t in (0, 3.5, 4, 7.5, 8, 9.5)]
        out = _run_js("const lane = " + json.dumps(lane) + r""";
/* bar 1 and 2 in 4/4, bar 3 in 3/4, 4/4 again from bar 4, and a tempo that is not one number */
const long = [4, 4, 3, 4, 4], q = (bar) => long.slice(0, bar - 1).reduce((a, b) => a + b, 0);
HX.grid = { map: {}, get: () => ({ barToBeat: q }), barLength: (b) => long[b - 1] };
HX.barStart = (bar) => q(bar) * 1.1;
load('ask_ai_selection');
HX.addAiTakeLane(lane);
const c = HX.S.session.tracks[0].clips[0];
console.log(JSON.stringify({ start: c.start, len: c.len, t: c.notes.map((n) => n.t) }));
""")
        self.assertAlmostEqual(out["start"], 4.4)
        self.assertAlmostEqual(out["len"], 11 * 1.1)
        self.assertEqual(out["t"], [0, 3.5, 4, 7, 8.5])         # 7.5 would be beat 4.5 of a bar with three beats

    @needs_node
    def test_take_lane_never_leaves_half_a_track_in_the_engine(self) -> None:
        tmp_path = self.tmp_path
        lane = DG.generate_selection_part(
            {"start_bar": 1, "end_bar": 2, "role": "drums", "num_takes": 1}, base_dir=tmp_path
        )["take_lanes"][0]
        out = _run_js(_JS_ENGINE + "const lane = " + json.dumps(lane) + r""";
load('ask_ai_selection');
const out = {};
eng.refuse = 'midi_note_import_json_to_new_region_samples';
HX.addAiTakeLane(lane); await queue;
out.failed = [HX.S.session.tracks.length, eng.tracks.length, toasts[toasts.length - 1]];
HX.S.history[0].undo && await HX.S.history[0].undo();
out.failedUndone = HX.S.session.tracks.length;
eng.refuse = 'sf2_load';
HX.addAiTakeLane(lane); await queue;
out.silent = [eng.tracks.length, toasts[toasts.length - 1]];
// Two quick clicks, then an undo before the engine has answered
eng.refuse = ''; eng.tracks = []; HX.S.session.tracks = []; HX.S.history = [];
HX.addAiTakeLane(lane); HX.addAiTakeLane(lane);
await HX.S.history[1].undo(); await queue;
out.two = [ids(), eng.tracks.map((t) => t.id)];
// Work added to the lane by hand is kept
HX.S.session.tracks[0].clips.push({ id: 'mine' });
out.kept = await HX.S.history[0].undo().then(() => 'removed', (e) => e.message);
out.keptTracks = eng.tracks.length;
HX.editBlocked = () => 'Wait for the export'; const n = eng.calls.length;
out.blocked = [HX.addAiTakeLane(lane), eng.calls.length - n, toasts[toasts.length - 1]];
HX.editBlocked = () => ''; HX.mcp.connected = false;
out.offline = [HX.addAiTakeLane(lane), eng.calls.length - n, HX.S.session.tracks.length];
console.log(JSON.stringify(out));
""")
        assert out["failed"][:2] == [1, 0] and "not saved" in out["failed"][2]
        assert out["failedUndone"] == 0
        assert out["silent"][0] == 1 and "no sound yet" in out["silent"][1]
        assert out["two"][0] == out["two"][1] and len(out["two"][0]) == 1
        assert "kept" in out["kept"] and out["keptTracks"] == 1
        assert out["blocked"] == [False, 0, "Wait for the export"]
        assert out["offline"] == [True, 0, 2]

    def test_raw_live_room_intent_shapes_velocity_and_timing(self) -> None:
        tmp_path = self.tmp_path
        parsed = DG._parse_prompt_intent("Raw Live Room")
        assert parsed["live_room"] is True
        assert "live_room" in parsed["matched"]

        base = DG.generate_selection_part({
            "start_bar": 1, "end_bar": 4, "role": "Drums", "genre_preset": "indie",
            "prompt": "", "num_takes": 1, "follow_human_groove": False, "seed": "room_seed",
            "artist_id": "nick", "project_id": "room_proj",
        }, base_dir=tmp_path)
        raw_room = DG.generate_selection_part({
            "start_bar": 1, "end_bar": 4, "role": "Drums", "genre_preset": "indie",
            "prompt": "Raw Live Room", "num_takes": 1, "follow_human_groove": False, "seed": "room_seed",
            "artist_id": "nick", "project_id": "room_proj",
        }, base_dir=tmp_path)
        base_notes = base["take_lanes"][0]["track"]["notes"]
        room_notes = raw_room["take_lanes"][0]["track"]["notes"]
        # With follow_human_groove=False, base is on-grid and static; Raw Live Room adds natural timing & velocity variation
        assert [(n["local_start"], n["vel"]) for n in room_notes] != [(n["local_start"], n["vel"]) for n in base_notes]

    @needs_node
    def test_ask_ai_selection_role_labels_and_raw_live_room_tooltip(self) -> None:
        out = _run_js(r"""
load('ask_ai_selection');
HX.askAIForSelection({ kind: 'song' });
const opts = body.all().filter((k) => k.tagName === 'OPTION').map((k) => ({ val: k.value, text: k.textContent }));
const rawBtn = body.all().find((k) => k.tagName === 'BUTTON' && k.textContent === 'Raw Live Room');
console.log(JSON.stringify({
  sampleLoop: opts.find((o) => o.val === 'sample_loop'),
  oneShot: opts.find((o) => o.val === 'one_shot'),
  rawTitle: rawBtn ? rawBtn.attrs.title : '',
}));
""")
        assert out["sampleLoop"] == {"val": "sample_loop", "text": "Loop Pattern (MIDI)"}
        assert out["oneShot"] == {"val": "one_shot", "text": "One-Shot Pattern (MIDI)"}
        assert "does not react" not in out["rawTitle"].lower()
        assert "velocity" in out["rawTitle"].lower() and "timing" in out["rawTitle"].lower()

    def test_voice_convert_capabilities_include_plain_summary_and_setup_steps(self) -> None:
        tmp_path, monkeypatch = self.tmp_path, self.monkeypatch
        monkeypatch.delenv("HYPNOMIX_SEED_VC_DIR", raising=False)
        monkeypatch.delenv("HYPNOMIX_RVC_V2_DIR", raising=False)
        monkeypatch.setattr(DVC, "_has_module", lambda name: False)

        caps = DVC.detect_voice_convert_capabilities(base_dir=tmp_path)
        for bid in ("seed_vc", "rvc_v2"):
            b = caps["backends"][bid]
            assert "optional free local voice engine" in b["summary"].lower()
            assert "nothing is sent to the cloud" in b["summary"].lower()
            assert "terminal setup" in b["summary"].lower()
            assert isinstance(b["setup_steps"], list) and len(b["setup_steps"]) >= 2
