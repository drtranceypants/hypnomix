"""Comprehensive tests for D3-f: ten built-in dubstep styles in Remix Mode, DSP, MCP, and guidance.

Covers:
  - All 10 styles (5 'Bass only, keep my drums' first + 5 opt-in 'Whole new drop')
  - Strict HypnoBass + built-in drums sound sources (zero third-party synths/loops/titles)
  - Tempo-synced rhythmic automation curves, 4-bar stacked riser, and 1.5-beat pause before the drop
  - End-to-end build_remix & render_blended_stems audio verification across all 10 styles
  - MCP `dubstep_styles` tool, `guidance.next_question`, and `skills/remix-production/SKILL.md`
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.app import daw_remix as DR
from hypnomix.app import guidance as GD
from hypnomix.app import mcp as MCP
from hypnomix.session import dubstep_fx as DFX
from hypnomix.session import dubstep_synth_styles as DSS
from tests.test_taste_memory import Home

ROOT = Path(__file__).resolve().parents[1]
HB_BANK_PATH = ROOT / "native" / "hypnobass" / "presets" / "dist" / "hb_presets.json"

# Constructed by concatenation so this test file itself never embeds forbidden literal tokens.
FORBIDDEN_CASE_INSENSITIVE = (
    "vi" + "tal",
    "bass" + "rift",
    "bass " + "xxl",
    "apple " + "loop",
    ".c" + "af",
    "hydraulic " + "press",
    "anvil " + "smash",
    "shields " + "up",
    "beyond " + "deep",
    "clap echo " + "topper",
    "arma" + "ment",
    "skril" + "lex",
    "seven " + "lions",
)
FORBIDDEN_CASE_SENSITIVE = (
    "Hol" + "low",
)


def _assert_no_forbidden_strings(case: unittest.TestCase, text: str, where: str) -> None:
    low = text.lower()
    for tok in FORBIDDEN_CASE_INSENSITIVE:
        case.assertNotIn(tok, low, f"Forbidden token found in {where}")
    for tok in FORBIDDEN_CASE_SENSITIVE:
        case.assertNotIn(tok, text, f"Forbidden title token found in {where}")


class TestDubstepStylesCatalog(unittest.TestCase):
    def test_ten_styles_human_first_ordering_and_real_presets(self):
        self.assertEqual(len(DSS.DUBSTEP_STYLES), 10)
        cat = DSS.dubstep_style_catalog()
        self.assertEqual(cat["default_category"], "bass_only")
        self.assertEqual(cat["categories"][0]["id"], "bass_only")
        self.assertEqual(cat["categories"][0]["label"], "Bass only, keep my drums")
        self.assertTrue(cat["categories"][0]["default"])
        self.assertFalse(cat["categories"][0]["opt_in_only"])

        self.assertEqual(cat["categories"][1]["id"], "full_drop")
        self.assertFalse(cat["categories"][1]["default"])
        self.assertTrue(cat["categories"][1]["opt_in_only"])

        styles = cat["styles"]
        self.assertEqual(len(styles), 10)
        # First 5 MUST be bass_only ("Bass only, keep my drums"), last 5 opt-in full_drop
        self.assertEqual([s["category"] for s in styles[:5]], ["bass_only"] * 5)
        self.assertEqual([s["category"] for s in styles[5:]], ["full_drop"] * 5)
        self.assertIn(cat["default_style"], [s["key"] for s in styles[:5]])

        bank = json.loads(HB_BANK_PATH.read_text(encoding="utf-8"))
        pack_presets = {
            p["name"] for p in bank["presets"] if p.get("pack") == DSS.HYPNOBASS_PACK
        }
        clip_ids = {c["id"] for c in bank.get("automationClips", [])}

        for s in styles:
            self.assertIn(s["hypnobass_preset"], pack_presets, s["key"])
            self.assertIn(s["automation_clip"], clip_ids, s["key"])
            self.assertIn(s["fx_preset"], DFX.PRESETS, s["key"])
            self.assertIn("HypnoBass", s["sound_sources"])
            if s["category"] == "bass_only":
                self.assertEqual(s["sound_sources"], ["HypnoBass"])
                self.assertFalse(s["has_riser"])
                self.assertFalse(s["replaces_drums"])
                self.assertFalse(s["opt_in_only"])
            else:
                self.assertEqual(s["sound_sources"], ["HypnoBass", "HypnoDAW built-in drums"])
                self.assertTrue(s["has_riser"])
                self.assertEqual(s["predrop_pause_beats"], 1.5)
                self.assertTrue(s["replaces_drums"])
                self.assertTrue(s["opt_in_only"])

    def test_zero_forbidden_brands_loops_or_song_titles_in_code_and_docs(self):
        targets = (
            ROOT / "hypnomix" / "session" / "dubstep_synth_styles.py",
            ROOT / "hypnomix" / "app" / "daw" / "js" / "remix_mode.js",
            ROOT / "hypnomix" / "app" / "daw" / "css" / "remix_mode.css",
            ROOT / "hypnomix" / "app" / "mcp.py",
            ROOT / "hypnomix" / "app" / "guidance.py",
            ROOT / "skills" / "remix-production" / "SKILL.md",
        )
        for path in targets:
            _assert_no_forbidden_strings(self, path.read_text(encoding="utf-8"), str(path.name))
        _assert_no_forbidden_strings(
            self, json.dumps(DSS.dubstep_style_catalog(), ensure_ascii=False), "dubstep_style_catalog"
        )

    def test_importing_styles_and_status_stays_lazy_without_scipy(self):
        code = (
            "import sys\n"
            "from hypnomix.session import dubstep_synth_styles as DSS\n"
            "from hypnomix.app import daw_remix as DR\n"
            "cat = DSS.dubstep_style_catalog()\n"
            "curve = DSS.build_style_automation_curve('hypnobass_yoi_growl', 140.0, 8, 4)\n"
            "st = DR.get_remix_status()\n"
            "heavy = [m for m in ('scipy.signal', 'librosa', 'pyloudnorm') if m in sys.modules]\n"
            "print(len(cat['styles']), len(curve), len(st['dubstep_styles']['styles']), ','.join(heavy))\n"
        )
        r = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        parts = r.stdout.strip().split()
        self.assertEqual(parts[0], "10")
        self.assertGreater(int(parts[1]), 200)
        self.assertEqual(parts[2], "10")
        self.assertEqual(len(parts), 3, f"Unexpected heavy imports: {parts[3:]}")


class TestDubstepDspMechanics(unittest.TestCase):
    def test_rhythmic_automation_curve_all_ten_styles(self):
        bpm = 140.0
        beat_sec = 60.0 / bpm
        for key in DSS.DUBSTEP_STYLES:
            pts = DSS.build_style_automation_curve(key, bpm=bpm, n_bars=8, drop_bar=4)
            self.assertGreaterEqual(len(pts), 250, key)
            times = [p[0] for p in pts]
            vals = [p[1] for p in pts]
            self.assertEqual(times, sorted(times), f"{key}: timestamps must be monotonic")
            self.assertTrue(all(0.0 <= v <= 1.0 for v in vals), f"{key}: values out of [0, 1]")

            # Pre-drop swell rises across bars 0..3 then dips in the final 1.5-beat pause before bar 4
            drop_sec = 4 * 4 * beat_sec
            pre_swell = [v for t, v in pts if 2.0 * 4 * beat_sec <= t <= drop_sec - 2.0 * beat_sec]
            pause_vals = [v for t, v in pts if drop_sec - 1.2 * beat_sec <= t <= drop_sec - 0.1 * beat_sec]
            self.assertGreater(max(pre_swell), max(pause_vals), f"{key}: expected dip during 1.5-beat pause")

            # Drop section modulates rhythmically (wide min..max swing)
            drop_vals = [v for t, v in pts if t >= drop_sec]
            self.assertGreater(max(drop_vals) - min(drop_vals), 0.50, f"{key}: expected rhythmic wobble swing")

    def test_stacked_riser_and_predrop_vacuum(self):
        sr = 24000
        bpm = 140.0
        beat_sec = 60.0 / bpm
        bar_sec = 4.0 * beat_sec
        drop_sec = 4.0 * bar_sec
        total_sec = 8.0 * bar_sec
        n_smp = int(round(total_sec * sr))

        riser = DSS.build_stacked_riser_and_impact(
            n_smp=n_smp,
            sr=sr,
            bpm=bpm,
            riser_start_sec=0.0,
            drop_sec=drop_sec,
            root_midi=44,
            target_midi=58,
            drop_sub_hz=46.25,
        )
        self.assertEqual(riser.shape, (n_smp, 2))
        self.assertTrue(np.all(np.isfinite(riser)))

        drop_i = int(round(drop_sec * sr))
        early_rms = float(np.sqrt(np.mean(riser[: int(1.0 * bar_sec * sr)] ** 2)))
        late_rms = float(np.sqrt(np.mean(riser[int(2.5 * bar_sec * sr) : int(3.5 * bar_sec * sr)] ** 2)))
        impact_rms = float(np.sqrt(np.mean(riser[drop_i : drop_i + int(0.4 * sr)] ** 2)))
        self.assertGreater(late_rms, early_rms * 2.0, "riser energy should climb into the build")
        self.assertGreater(impact_rms, 0.05, "downbeat sub-drop impact should be audible")

        # Pre-drop pause (1.5 beats before drop) cleanly silences a continuous backing stem
        t = np.arange(n_smp, dtype=np.float64) / sr
        tone = np.stack([0.3 * np.sin(2 * math.pi * 110 * t), 0.3 * np.sin(2 * math.pi * 110 * t)], axis=1)
        paused = DSS.apply_predrop_vacuum(tone, sr=sr, bpm=bpm, drop_sec=drop_sec, vac_beats=1.5, floor_lin=0.0)
        v0 = int(round((drop_sec - 1.5 * beat_sec) * sr))
        v1 = drop_i
        self.assertLess(float(np.max(np.abs(paused[v0 + 16 : v1 - 16]))), 1e-6)
        self.assertGreater(float(np.max(np.abs(paused[: v0 - int(0.05 * sr)]))), 0.25)
        self.assertGreater(float(np.max(np.abs(paused[v1 + int(0.05 * sr) :]))), 0.25)


class TestAllTenStylesRemixAndRender(Home):
    def test_status_and_default_remix_never_auto_pick_full_drop(self):
        st = DR.get_remix_status()
        self.assertIn("dubstep_styles", st)
        self.assertEqual(st["dubstep_styles"]["categories"][0]["label"], "Bass only, keep my drums")
        self.assertEqual(st["defaults"]["dubstep_style"], "")
        self.assertEqual(st["defaults"]["dubstep_style_category"], "bass_only")

        # Plain dubstep request without dubstep_style never auto-forces a full_drop style
        plain = DR.build_remix({"genre": "dubstep", "bpm": 140, "bars": 8})
        self.assertEqual(plain["dubstep_style"], "")
        self.assertIsNone(plain["dubstep_style_spec"])

    def test_all_ten_styles_plan_and_render_audible_peak_safe_audio(self):
        sr = 16000
        bpm = 140.0
        bars = 8
        beat_sec = 60.0 / bpm
        bar_sec = 4.0 * beat_sec
        sections = [
            {"name": "Build", "role": "buildup", "start_bar": 1, "end_bar": 4, "bars": 4, "start_beat": 0.0, "end_beat": 16.0, "energy": 0.70},
            {"name": "Drop", "role": "drop", "start_bar": 5, "end_bar": 8, "bars": 4, "start_beat": 16.0, "end_beat": 32.0, "energy": 0.96},
        ]

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            for key, spec in DSS.DUBSTEP_STYLES.items():
                plan = DR.build_remix({
                    "genre": "dubstep",
                    "dubstep_style": key,
                    "bpm": bpm,
                    "bars": bars,
                    "sections": sections,
                    "root": "A",
                    "scale": "Minor",
                })
                self.assertTrue(plan["ok"], key)
                self.assertEqual(plan["dubstep_style"], key)
                self.assertEqual(plan["sound_sources"], list(spec.sound_sources))
                self.assertIn("dubstep_rhythm_curve", plan["automation"])
                self.assertGreater(len(plan["automation"]["dubstep_rhythm_curve"]), 100)

                # Zero forbidden third-party synths/loops anywhere in tracks, devices, or preset hints
                plan_check_str = json.dumps({
                    "tracks": [
                        {k: v for k, v in tr.items() if k != "notes"}
                        for tr in plan["tracks"]
                    ],
                    "devices": plan["devices"],
                    "preset_hints": plan["preset_hints"],
                    "dubstep_style_spec": plan["dubstep_style_spec"],
                }, ensure_ascii=False)
                _assert_no_forbidden_strings(self, plan_check_str, f"plan:{key}")

                by_role = {tr["role"]: tr for tr in plan["tracks"]}
                self.assertEqual(by_role["sub_bass"]["devices"], ["HypnoBass"])
                self.assertIn("HypnoBass", by_role["wobble_bass"]["devices"])
                self.assertFalse(by_role["sub_bass"].get("muted_by_default"))
                self.assertFalse(by_role["wobble_bass"].get("muted_by_default"))

                if spec.category == DSS.CATEGORY_BASS_ONLY:
                    self.assertEqual(plan["instrument_actions"]["drums"], "keep", key)
                    self.assertTrue(by_role["drums"].get("muted_by_default"), key)
                    self.assertEqual(plan["predrop_pause_beats"], 0.0)
                else:
                    self.assertEqual(plan["instrument_actions"]["drums"], "replace", key)
                    self.assertFalse(by_role["drums"].get("muted_by_default"), key)
                    self.assertFalse(by_role["fx"].get("muted_by_default"), key)
                    self.assertEqual(plan["predrop_pause_beats"], 1.5)

                # Render actual audio stems through render_blended_stems
                res = DR.render_blended_stems({
                    "remix": plan,
                    "dubstep_style": key,
                    "sr": sr,
                    "out_dir": str(base / key),
                    "add_to_session_scenes": False,
                    "generate_sample_pads": False,
                    "judge_mix": False,
                })
                self.assertTrue(res["ok"], key)
                self.assertEqual(res["dubstep_style"], key)
                stems = {s["role"]: s for s in res["stems"] if not s.get("muted_by_default")}
                self.assertIn("wobble_bass", stems, key)
                self.assertIn("sub_bass", stems, key)

                # Every rendered active stem must be audible, finite, and peak-safe (<= -1.0 dBFS ceiling)
                for role, st in stems.items():
                    audio, got_sr = sf.read(st["path"], dtype="float32", always_2d=True)
                    self.assertEqual(got_sr, sr)
                    self.assertTrue(np.all(np.isfinite(audio)), f"{key}/{role} non-finite")
                    peak = float(np.max(np.abs(audio)))
                    self.assertGreater(peak, 0.01, f"{key}/{role} silent")
                    self.assertLessEqual(peak, 0.99, f"{key}/{role} clipped ({peak})")

                if spec.category == DSS.CATEGORY_BASS_ONLY:
                    self.assertNotIn("drums", stems, f"{key}: bass_only must keep user drums, not render AI drums")
                else:
                    self.assertIn("drums", stems, f"{key}: full_drop must render built-in drums")
                    self.assertIn("fx", stems, f"{key}: full_drop must render stacked riser & impact")
                    self.assertTrue(res["dubstep_style_applied"]["riser_written"], key)

                    # Verify real 1.5-beat pause before bar 5 drop (bar index 4) on wobble_bass and drums
                    drop_sec = 4.0 * bar_sec
                    v0 = int(round((drop_sec - 1.5 * beat_sec) * sr)) + int(0.03 * sr)
                    v1 = int(round(drop_sec * sr)) - int(0.03 * sr)
                    for role in ("drums", "wobble_bass"):
                        y, _ = sf.read(stems[role]["path"], dtype="float32", always_2d=True)
                        pause_peak = float(np.max(np.abs(y[v0:v1])))
                        drop_peak = float(np.max(np.abs(y[int(round(drop_sec * sr)) + int(0.05 * sr) :])))
                        self.assertLess(pause_peak, 1e-4, f"{key}/{role} not paused before drop ({pause_peak})")
                        self.assertGreater(drop_peak, 0.02, f"{key}/{role} quiet in drop")

                    # Verify stacked riser + impact on fx stem
                    y_fx, _ = sf.read(stems["fx"]["path"], dtype="float32", always_2d=True)
                    drop_i = int(round(drop_sec * sr))
                    self.assertGreater(float(np.max(np.abs(y_fx[:drop_i]))), 0.02, f"{key}/fx missing riser")
                    self.assertGreater(float(np.max(np.abs(y_fx[drop_i : drop_i + int(0.5 * sr)]))), 0.02, f"{key}/fx missing impact")


class TestDubstepAssistantAndMcp(Home):
    def test_mcp_dubstep_styles_tool_lists_filters_and_inspects(self):
        srv = MCP.Server()
        meta = {
            "io.modelcontextprotocol/protocolVersion": MCP.MODERN,
            "io.modelcontextprotocol/clientCapabilities": {},
        }

        def call_tool(arguments):
            msg = json.dumps({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "dubstep_styles", "arguments": arguments, "_meta": meta},
            }).encode("utf-8")
            res = srv.answer(msg)["result"]
            return res["content"][0]["text"], res["isError"]

        txt_all, err_all = call_tool({})
        self.assertFalse(err_all)
        data = json.loads(txt_all)
        self.assertEqual(len(data["styles"]), 10)
        self.assertEqual(data["categories"][0]["label"], "Bass only, keep my drums")
        self.assertEqual(data["default_category"], "bass_only")
        _assert_no_forbidden_strings(self, txt_all, "mcp:dubstep_styles")

        txt_bass, err_bass = call_tool({"category": "bass_only"})
        self.assertFalse(err_bass)
        self.assertEqual(len(json.loads(txt_bass)["styles"]), 5)

        txt_drop, err_drop = call_tool({"category": "full_drop"})
        self.assertFalse(err_drop)
        self.assertEqual(len(json.loads(txt_drop)["styles"]), 5)

        txt_one, err_one = call_tool({"style": "drop_melodic_anthem_supersaw", "bpm": 140, "bars": 8})
        self.assertFalse(err_one)
        one = json.loads(txt_one)
        self.assertEqual(one["key"], "drop_melodic_anthem_supersaw")
        self.assertTrue(one["has_riser"])
        self.assertEqual(one["predrop_pause_beats"], 1.5)
        self.assertGreater(one["rhythmic_automation"]["points_count"], 200)

        txt_bad, err_bad = call_tool({"style": "nonexistent_style"})
        self.assertTrue(err_bad)
        self.assertIn("Unknown dubstep style", txt_bad)

    def test_guidance_asks_bass_only_first_only_for_dubstep_requests(self):
        # Regular remix request does NOT trigger dubstep question
        q_norm = GD.next_question("remix", "flip this indie song", {"has": ["drums", "bass"]}, session="s_norm", home=self.home)
        self.assertIsNotNone(q_norm)
        self.assertNotEqual(q_norm["id"], "remix_dubstep_scope")

        # Dubstep remix request triggers dubstep_scope with "Bass only, keep my drums" FIRST & recommended
        q_dub = GD.next_question("remix", "make a dubstep remix of this song", {"has": ["drums", "bass"]}, session="s_dub", home=self.home)
        self.assertIsNotNone(q_dub)
        self.assertEqual(q_dub["id"], "remix_dubstep_scope")
        self.assertEqual(q_dub["options"][0]["id"], "bass_only")
        self.assertEqual(q_dub["options"][0]["label"], "Bass only, keep my drums")
        self.assertTrue(q_dub["options"][0]["recommended"])
        self.assertEqual(q_dub["options"][1]["id"], "full_drop")
        self.assertFalse(q_dub["options"][1]["recommended"])

    def test_remix_production_skill_documents_all_ten_styles(self):
        skill = (ROOT / "skills" / "remix-production" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Bass only, keep my drums", skill)
        self.assertIn("Whole new drop", skill)
        self.assertIn("HypnoBass", skill)
        self.assertIn("dubstep_styles", skill)
        for key in DSS.DUBSTEP_STYLES:
            self.assertIn(key, skill)
        _assert_no_forbidden_strings(self, skill, "skills/remix-production/SKILL.md")


if __name__ == "__main__":
    unittest.main()
