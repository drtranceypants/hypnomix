"""Unit & integration tests for HypnoDAW Remix Mode (daw_sample_flip, daw_remix, remix_mode UI)."""
from __future__ import annotations

import math
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.app import daw_remix as DR
from hypnomix.app import daw_sample_flip as DSF
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
DAW_DIR = ROOT / "hypnomix" / "app" / "daw"


def _make_sine_wav(path: Path, freq_hz: float, duration_s: float = 4.0, sr: int = 24000, stereo: bool = True, amp: float = 0.25) -> Path:
    n = int(round(duration_s * sr))
    t = np.arange(n, dtype=np.float64) / sr
    sig = amp * np.sin(2.0 * math.pi * freq_hz * t)
    if stereo:
        arr = np.stack([sig, sig * 0.9], axis=1)
    else:
        arr = sig[:, None]
    sf.write(str(path), arr.astype(np.float32), sr)
    return path


class TestDawSampleFlipDsp(unittest.TestCase):
    def test_reverse_swell_pad_and_guitar_modes(self):
        sr = 24000
        bpm = 120.0
        n = int(4.0 * sr)
        t = np.arange(n, dtype=np.float64) / sr
        src = np.stack([0.25 * np.sin(2 * math.pi * 220 * t), 0.25 * np.sin(2 * math.pi * 330 * t)], axis=1)

        pad_swell = DSF.create_reverse_swell(src, sr=sr, bpm=bpm, mode="pad", chunk_beats=4.0, pump_pattern="boom-bap")
        gtr_swell = DSF.create_reverse_swell(src, sr=sr, bpm=bpm, mode="guitar", chunk_beats=4.0, pump_pattern="none")

        self.assertEqual(pad_swell.shape, (n, 2))
        self.assertEqual(gtr_swell.shape, (n, 2))
        self.assertTrue(np.all(np.isfinite(pad_swell)))
        self.assertTrue(np.all(np.isfinite(gtr_swell)))
        self.assertGreater(float(np.max(np.abs(pad_swell))), 0.01)
        self.assertGreater(float(np.max(np.abs(gtr_swell))), 0.01)
        # Edge fade check: start & end samples should be near zero
        self.assertLess(float(np.max(np.abs(pad_swell[0]))), 1e-3)
        self.assertLess(float(np.max(np.abs(gtr_swell[-1]))), 1e-3)

    def test_chop_melodic_and_beat_shifted_stereo_layer(self):
        sr = 24000
        bpm = 120.0
        bars = 8
        n = int(bars * 2.0 * sr)
        t = np.arange(n, dtype=np.float64) / sr
        env = 0.5 + 0.5 * np.sin(2 * math.pi * 1.5 * t)
        src = np.stack([0.3 * env * np.sin(2 * math.pi * 440 * t), 0.3 * env * np.sin(2 * math.pi * 440 * t)], axis=1)

        chop_low = DSF.chop_melodic_stem(src, sr=sr, bpm=bpm, bars=bars, variation=0.15, seed=7)
        chop_high = DSF.chop_melodic_stem(src, sr=sr, bpm=bpm, bars=bars, variation=0.95, seed=7)
        self.assertEqual(chop_low.shape, (n, 2))
        self.assertEqual(chop_high.shape, (n, 2))
        self.assertFalse(np.allclose(chop_low, chop_high))

        shifted = DSF.make_beat_shifted_stereo_layer(src, sr=sr, bpm=bpm, shift_beats_l=1.0, shift_beats_r=2.0)
        self.assertEqual(shifted.shape, (n, 2))
        # Wide stereo separation from different L/R beat shifts
        self.assertGreater(float(np.max(np.abs(shifted[:, 0] - shifted[:, 1]))), 0.01)

    def test_vocal_harmonies_are_all_summed_never_dropped(self):
        sr = 24000
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            lead_wav = _make_sine_wav(d / "Lead Vocal CLEAN.wav", freq_hz=440.0, duration_s=8.0, sr=sr, stereo=False, amp=0.22)
            harm1_wav = _make_sine_wav(d / "Harmony 1 CLEAN.wav", freq_hz=554.37, duration_s=8.0, sr=sr, stereo=False, amp=0.22)
            harm2_wav = _make_sine_wav(d / "Harmony 2 CLEAN.wav", freq_hz=659.25, duration_s=8.0, sr=sr, stereo=False, amp=0.22)
            gtr_wav = _make_sine_wav(d / "Electric Guitar.wav", freq_hz=330.0, duration_s=8.0, sr=sr, stereo=True, amp=0.25)

            remix = {
                "target_bpm": 120.0,
                "bars": 8,
                "sections": [
                    {"name": "Intro", "role": "intro", "start_bar": 1, "end_bar": 4, "bars": 4},
                    {"name": "Buildup", "role": "buildup", "start_bar": 5, "end_bar": 8, "bars": 4},
                ],
            }

            # Single voice only vs lead + 2 harmonies
            stems_single = DSF.render_sample_flip_stems(
                remix=remix,
                techniques=["vocal_chops", "ratchet_buildups"],
                out_dir=d / "out_single",
                host_audio_paths=[str(lead_wav), str(gtr_wav)],
                sr=sr,
            )
            stems_harm = DSF.render_sample_flip_stems(
                remix=remix,
                techniques=["vocal_chops", "ratchet_buildups"],
                out_dir=d / "out_harm",
                host_audio_paths=[str(lead_wav), str(harm1_wav), str(harm2_wav), str(gtr_wav)],
                sr=sr,
            )
            self.assertEqual(len(stems_single), 1)
            self.assertEqual(len(stems_harm), 1)
            y_single, _ = sf.read(stems_single[0]["path"], dtype="float32")
            y_harm, _ = sf.read(stems_harm[0]["path"], dtype="float32")
            # Summing harmony stems changes the spectral/waveform content significantly vs single lead voice
            self.assertGreater(float(np.mean(np.abs(y_harm - y_single))), 1e-3)

            # Verify scene slicing produces valid bar-exact Session View scenes
            scenes = DSF.slice_stems_to_scenes(
                stems=stems_harm,
                sections=remix["sections"],
                bpm=120.0,
                sr=sr,
                out_dir=d / "out_harm",
                version_prefix="R2",
            )
            self.assertGreaterEqual(len(scenes), 1)
            self.assertTrue(scenes[0]["name"].startswith("R2 · "))
            self.assertTrue(Path(scenes[0]["clips"][0]["path"]).is_file())


class TestDawRemixModeBackend(unittest.TestCase):
    def test_status_exposes_remix_mode_catalogs_and_sample_flip_genre(self):
        st = DR.get_remix_status()
        self.assertTrue(st["ok"])
        self.assertIn("sample_flip", st["genres"])
        self.assertTrue(st["genres"]["sample_flip"]["enabled"])
        self.assertIsInstance(st.get("techniques"), list)
        self.assertGreaterEqual(len(st["techniques"]), 9)
        self.assertIn("structure_modes", st)
        self.assertIn("length_modes", st)
        self.assertIn("instrument_roles", st)
        self.assertTrue(st["defaults"]["keep_vocal_harmonies"])
        self.assertEqual(st["defaults"]["placement_mode"], "append_after")

    def test_build_remix_respects_structure_length_dynamics_and_instruments(self):
        short_res = DR.build_remix({
            "genre": "sample_flip",
            "substyle": "psych_breakbeat",
            "bpm": 106,
            "bars": 32,
            "length_mode": "shorter",
            "structure_mode": "rearrange_structure",
            "variation_amount": 85,
            "add_new_drums": False,
            "add_buildups": False,
            "add_breakdowns": True,
            "techniques": ["reverse_pad_swells", "reverse_guitar_swells", "guitar_chops"],
            "instrument_actions": {"vocals": "keep", "guitars": "sample_flip", "bass": "keep", "drums": "keep"},
            "keep_vocal_harmonies": True,
            "placement_mode": "append_after",
            "start_bar": 85,
            "remix_version": 2,
            "add_to_session_scenes": True,
        })
        self.assertTrue(short_res["ok"])
        self.assertLess(short_res["bars"], 32)
        self.assertEqual(short_res["structure_mode"], "rearrange_structure")
        self.assertEqual(short_res["length_mode"], "shorter")
        self.assertAlmostEqual(short_res["variation_amount"], 0.85, places=2)
        self.assertEqual(short_res["start_bar"], 85)
        self.assertEqual(short_res["remix_version"], 2)
        self.assertTrue(short_res["keep_vocal_harmonies"])
        # Drums & bass should be marked muted_by_default because add_new_drums=False / bass="keep"
        by_role = {t["role"]: t for t in short_res["tracks"]}
        self.assertTrue(by_role["drums"].get("muted_by_default"))
        self.assertTrue(by_role["sub_bass"].get("muted_by_default"))
        # No buildup sections when add_buildups=False
        self.assertTrue(all(s["role"] != "buildup" for s in short_res["sections"]))

        long_res = DR.build_remix({
            "genre": "sample_flip",
            "bpm": 106,
            "bars": 32,
            "length_mode": "longer",
            "structure_mode": "club_extended",
        })
        self.assertGreater(long_res["bars"], 32)
        self.assertEqual(long_res["sections"][0]["name"], "DJ Intro")

    def test_render_blended_stems_generates_sample_flip_stems_and_scenes(self):
        sr = 24000
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            gtr = _make_sine_wav(d / "Electric Guitar.wav", freq_hz=330.0, duration_s=8.0, sr=sr)
            pad = _make_sine_wav(d / "Equator2 Pad.wav", freq_hz=220.0, duration_s=8.0, sr=sr)
            lead = _make_sine_wav(d / "Lead Vocal CLEAN.wav", freq_hz=440.0, duration_s=8.0, sr=sr, stereo=False)
            harm = _make_sine_wav(d / "Harmony 1 CLEAN.wav", freq_hz=554.37, duration_s=8.0, sr=sr, stereo=False)

            res = DR.render_blended_stems({
                "genre": "sample_flip",
                "substyle": "psych_breakbeat",
                "bpm": 120.0,
                "bars": 8,
                "sr": sr,
                "render_engine": "dsp",
                "out_dir": str(d / "stems"),
                "host_audio_paths": [str(gtr), str(pad), str(lead), str(harm)],
                "vocal_paths": [str(lead), str(harm)],
                "techniques": [
                    "reverse_pad_swells",
                    "reverse_guitar_swells",
                    "guitar_chops",
                    "beat_shifted_layers",
                    "vocal_chops",
                    "ratchet_buildups",
                    "sidechain_pump",
                ],
                "instrument_actions": {
                    "vocals": "keep",
                    "guitars": "sample_flip",
                    "keys_pads": "sample_flip",
                    "bass": "replace",
                    "drums": "replace",
                },
                "add_to_session_scenes": True,
                "remix_version": 1,
            })
            self.assertTrue(res.get("ok"))
            stem_roles = {s.get("role") for s in res.get("stems", [])}
            for expected_role in ("reverse_pad", "reverse_guitar", "guitar_chops", "beat_shifted", "vocal_chops"):
                self.assertIn(expected_role, stem_roles)
            self.assertIsInstance(res.get("scenes"), list)
            self.assertGreaterEqual(len(res["scenes"]), 1)
            self.assertTrue(all(Path(c["path"]).is_file() for sc in res["scenes"] for c in sc["clips"]))

    def test_parts_are_named_after_what_they_are_made_of(self):
        """A song with keys and no guitar gets reversed keys, not a "reversed guitar" or "violins" nobody played."""
        def names(files):
            with tempfile.TemporaryDirectory(prefix="hypnomix-names-") as td:
                d = Path(td)
                host = [str(_make_sine_wav(d / f, freq_hz=220.0 * (i + 1), duration_s=8.0, sr=22050, stereo=True)) for i, f in enumerate(files)]
                res = DR.render_blended_stems({
                    "genre": "sample_flip", "substyle": "psych_breakbeat", "bpm": 120.0, "bars": 8, "sr": 22050, "render_engine": "dsp",
                    "out_dir": str(d / "stems"), "host_audio_paths": host, "add_to_session_scenes": False,
                    "techniques": ["reverse_guitar_swells", "guitar_chops", "beat_shifted_layers", "strings_violin_loops"],
                    "instrument_actions": {"guitars": "sample_flip", "keys_pads": "sample_flip", "strings": "sample_flip"}})
                return {s["role"]: (s["name"], s.get("level_words") or "") for s in res["stems"]}
        keys = names(["Keys.wav"])
        self.assertEqual({r: keys[r][0] for r in ("reverse_guitar", "guitar_chops", "beat_shifted", "strings_swells")},
                         {"reverse_guitar": "Reverse Keys Swells", "guitar_chops": "Sample-Flip Keys", "beat_shifted": "Beat-Shifted Keys L/R",
                          "strings_swells": "Long Keys Swells"})
        said = " ".join(w for _, w in keys.values())
        self.assertIn("The new reversed keys sit", said)
        self.assertNotRegex(said.lower(), "guitar|string|violin")
        band = names(["Guitar.wav", "Violin.wav", "Piano.wav"])
        self.assertEqual((band["reverse_guitar"][0], band["guitar_chops"][0], band["strings_swells"][0]),
                         ("Reverse Guitar Swells", "Sample-Flip Guitar", "Violin & Strings Swells"))

    def test_speed_modes_sample_pads_violin_swells_and_reference_track(self):
        import numpy as np
        import soundfile as sf
        from hypnomix.app import daw_remix as DR
        from hypnomix.app import daw_sample_flip as DSF

        st = DR.get_remix_status()
        speed_ids = [m["id"] for m in st.get("speed_modes", [])]
        self.assertEqual(speed_ids, ["fast", "medium", "slow"])
        role_ids = [r["id"] for r in st.get("instrument_roles", [])]
        self.assertIn("strings", role_ids)
        self.assertTrue(st["defaults"]["match_original_levels_fx"])
        self.assertEqual(st["defaults"]["loop_length_bars"], 8)

        sr = 22050
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            t = np.arange(sr * 8, dtype=np.float32) / sr
            violin_wav = td_path / "Solo_Violin.wav"
            guitar_wav = td_path / "Electric_Guitar.wav"
            ref_wav = td_path / "Reference_Track.wav"
            sf.write(str(violin_wav), np.stack([0.25 * np.sin(2 * np.pi * 660 * t), 0.25 * np.sin(2 * np.pi * 663 * t)], axis=1), sr)
            sf.write(str(guitar_wav), np.stack([0.30 * np.sin(2 * np.pi * 330 * t), 0.30 * np.sin(2 * np.pi * 332 * t)], axis=1), sr)
            # Pulsed reference track so BPM autocorrelation & spectral ratios are exercised
            pulse = (0.5 + 0.5 * np.sin(2 * np.pi * 2.0 * t)) * (0.4 * np.sin(2 * np.pi * 90 * t) + 0.15 * np.sin(2 * np.pi * 3200 * t))
            sf.write(str(ref_wav), np.stack([pulse, pulse], axis=1).astype(np.float32), sr)

            prof = DSF.analyze_reference_track(ref_wav, sr=sr)
            self.assertTrue(prof.get("ok"), prof)
            self.assertGreaterEqual(prof["estimated_bpm"], 65.0)
            self.assertLessEqual(prof["estimated_bpm"], 185.0)
            self.assertIn("summary", prof)

            # Fast live-performance build with keep_structure Play-Along + Reference Track (explicitly replacing drums/bass so pockets cut)
            fast_remix = DR.build_remix({
                "genre": "sample_flip",
                "substyle": "psych_breakbeat",
                "speed_mode": "fast",
                "bpm": 106,
                "bars": 16,
                "structure_mode": "keep_structure",
                "instrument_actions": {"drums": "replace", "bass": "replace"},
                "reference_track_path": str(ref_wav),
                "sections": [
                    {"name": "Verse", "role": "verse", "start_bar": 1, "end_bar": 4, "bars": 4, "energy": 0.65},
                    {"name": "Buildup", "role": "buildup", "start_bar": 5, "end_bar": 6, "bars": 2, "energy": 0.80},
                    {"name": "Chorus", "role": "drop", "start_bar": 7, "end_bar": 10, "bars": 4, "energy": 0.95},
                    {"name": "Breakdown", "role": "breakdown", "start_bar": 11, "end_bar": 14, "bars": 4, "energy": 0.35},
                    {"name": "Outro", "role": "outro", "start_bar": 15, "end_bar": 16, "bars": 2, "energy": 0.30},
                ],
            })
            self.assertTrue(fast_remix["ok"])
            self.assertEqual(fast_remix["speed_mode"], "fast")
            self.assertTrue(fast_remix["generate_sample_pads"])
            self.assertTrue(fast_remix["reference_profile"]["ok"])
            self.assertGreaterEqual(len(fast_remix["dropout_plan"]), 2)

            render_res = DR.render_blended_stems({
                "remix": fast_remix,
                "render_engine": "dsp",
                "speed_mode": "fast",
                "sr": sr,
                "out_dir": str(td_path / "out_fast"),
                "host_audio_paths": [str(guitar_wav), str(violin_wav)],
                "techniques": ["guitar_chops", "strings_violin_loops", "match_reverb_fx"],
                "add_to_session_scenes": True,
                "generate_sample_pads": True,
                "remix_version": 2,
            })
            self.assertTrue(render_res.get("ok"))
            roles = {s.get("role") for s in render_res.get("stems", [])}
            self.assertIn("strings_swells", roles)
            pads = render_res.get("sample_pads", [])
            self.assertEqual(len(pads), 64)
            self.assertTrue(all(Path(p["path"]).is_file() and 36 <= p["midi_note"] <= 99 for p in pads))

            # Slow deep craft tier defaults to longer loops & higher variation
            slow_remix = DR.build_remix({"genre": "sample_flip", "speed_mode": "slow", "bpm": 106, "bars": 16})
            self.assertEqual(slow_remix["speed_mode"], "slow")
            self.assertGreaterEqual(slow_remix["loop_length_bars"], 12)
            self.assertGreaterEqual(slow_remix["variation_amount"], 0.75)

    def test_generation_policies_allowed_instruments_and_e2e_mix_master(self):
        import numpy as np
        import soundfile as sf
        from hypnomix.app import daw_remix as DR

        st = DR.get_remix_status()
        policy_ids = [p["id"] for p in st.get("generation_policies", [])]
        self.assertEqual(policy_ids, ["sample_only", "hybrid", "full_generative"])
        self.assertGreaterEqual(len(st.get("allowed_instrument_catalog", [])), 8)
        self.assertIn("layer_overdub", st.get("instrument_action_values", []))
        self.assertIn("replace_midi", st.get("instrument_action_values", []))

        sr = 22050
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            t = np.arange(sr * 6, dtype=np.float32) / sr
            gtr = td_path / "Electric_Guitar.wav"
            sf.write(str(gtr), np.stack([0.28 * np.sin(2 * np.pi * 220 * t), 0.28 * np.sin(2 * np.pi * 222 * t)], axis=1), sr)

            # 1) sample_only policy: zero synthetic stems, all synthetic MIDI tracks muted, e2e mix/master applied
            sample_only = DR.build_remix({
                "genre": "sample_flip",
                "bpm": 106,
                "bars": 8,
                "generation_policy": "sample_only",
                "allow_generative_midi": True,
                "add_new_drums": True,
                "end_to_end_mix_master": True,
                "track_overrides": {"t1": "lock", "t2": "sample_flip"},
            })
            self.assertTrue(sample_only["ok"])
            self.assertEqual(sample_only["generation_policy"], "sample_only")
            self.assertFalse(sample_only["allow_generative_midi"])
            self.assertFalse(sample_only["add_new_drums"])
            self.assertTrue(all(t.get("muted_by_default") for t in sample_only.get("tracks", [])))
            self.assertIn("t1", sample_only.get("untouched_track_ids", []))
            self.assertEqual(sample_only.get("track_overrides"), {"t1": "lock", "t2": "sample_flip"})
            self.assertTrue(sample_only["end_to_end_mix_master"])
            self.assertIsInstance(sample_only.get("mix_master_plan"), dict)
            self.assertGreaterEqual(len(sample_only["mix_master_plan"].get("steps", [])), 4)

            res_so = DR.render_blended_stems({
                "remix": sample_only,
                "render_engine": "dsp",
                "sr": sr,
                "out_dir": str(td_path / "out_sample_only"),
                "host_audio_paths": [str(gtr)],
                "techniques": ["guitar_chops", "reverse_guitar_swells"],
                "generation_policy": "sample_only",
                "allowed_new_instruments": [],  # hidden hybrid chips must NOT strip real sample flips in sample_only
                "end_to_end_mix_master": True,
                "add_to_session_scenes": False,
            })
            self.assertTrue(res_so.get("ok"))
            roles_so = {s.get("role") for s in res_so.get("stems", [])}
            self.assertIn("guitar_chops", roles_so)
            for synth_role in ("drums", "sub_bass", "wobble_bass", "pad", "fx"):
                self.assertNotIn(synth_role, roles_so)
            self.assertTrue(res_so["mix_master_plan"]["applied"])
            self.assertGreaterEqual(res_so["mix_master_plan"]["stems_mastered"], 1)
            for s in res_so.get("stems", []):
                if s.get("path") and Path(s["path"]).is_file():
                    audio_m, _ = sf.read(s["path"], always_2d=True)
                    self.assertLessEqual(float(np.max(np.abs(audio_m))), 0.90)

            # 1b) sample_only with vocals-only host audio must NOT synthesize fallback pad audio
            vox = td_path / "Lead_Vocal.wav"
            sf.write(str(vox), np.stack([0.25 * np.sin(2 * np.pi * 440 * t), 0.25 * np.sin(2 * np.pi * 442 * t)], axis=1), sr)
            res_vox_only = DR.render_blended_stems({
                "remix": sample_only,
                "render_engine": "dsp",
                "sr": sr,
                "out_dir": str(td_path / "out_vox_only"),
                "host_audio_paths": [str(vox)],
                "vocal_paths": [str(vox)],
                "techniques": ["reverse_pad_swells", "guitar_chops", "vocal_chops"],
                "generation_policy": "sample_only",
                "add_to_session_scenes": False,
            })
            roles_vox = {s.get("role") for s in res_vox_only.get("stems", [])}
            self.assertNotIn("reverse_pad", roles_vox)
            self.assertNotIn("guitar_chops", roles_vox)

            # 2) hybrid policy with empty allowed_new_instruments=[] blocks all synthetic stems
            hybrid_empty = DR.build_remix({
                "genre": "dubstep",
                "bpm": 140,
                "bars": 8,
                "generation_policy": "hybrid",
                "allowed_new_instruments": [],
            })
            res_hy_empty = DR.render_blended_stems({
                "remix": hybrid_empty,
                "render_engine": "dsp",
                "sr": sr,
                "out_dir": str(td_path / "out_hybrid_empty"),
                "host_audio_paths": [str(gtr)],
                "techniques": ["guitar_chops"],
                "generation_policy": "hybrid",
                "allowed_new_instruments": [],
                "add_to_session_scenes": False,
            })
            roles_empty = {s.get("role") for s in res_hy_empty.get("stems", [])}
            for synth_role in ("drums", "sub_bass", "wobble_bass", "pad", "fx"):
                self.assertNotIn(synth_role, roles_empty)

            # 3) hybrid policy with only "drums" allowed keeps drums and drops sub_bass/wobble_bass/pad/fx
            hybrid = DR.build_remix({
                "genre": "sample_flip",
                "bpm": 106,
                "bars": 8,
                "generation_policy": "hybrid",
                "allowed_new_instruments": ["drums"],
                "add_new_drums": True,
                "instrument_actions": {
                    "drums": "replace",
                    "bass": "replace_midi",
                    "guitars": "layer_overdub",
                },
            })
            self.assertEqual(hybrid["generation_policy"], "hybrid")
            self.assertEqual(hybrid["allowed_new_instruments"], ["drums"])
            res_hy = DR.render_blended_stems({
                "remix": hybrid,
                "render_engine": "dsp",
                "sr": sr,
                "out_dir": str(td_path / "out_hybrid"),
                "host_audio_paths": [str(gtr)],
                "techniques": ["guitar_chops"],
                "generation_policy": "hybrid",
                "allowed_new_instruments": ["drums"],
                "add_to_session_scenes": False,
            })
            self.assertTrue(res_hy.get("ok"))
            roles_hy = {s.get("role") for s in res_hy.get("stems", [])}
            self.assertIn("drums", roles_hy)
            for synth_role in ("sub_bass", "wobble_bass", "pad", "fx"):
                self.assertNotIn(synth_role, roles_hy)

    def test_selective_structure_aware_dj_fx_plan_and_dsp(self):
        import numpy as np
        from hypnomix.app import daw_remix as DR
        from hypnomix.app import daw_sample_flip as DSF

        st = DR.get_remix_status()
        self.assertEqual(len(st.get("selective_dj_fx", [])), 8)
        self.assertEqual([s["id"] for s in st.get("fx_target_scopes", [])], ["selected_instruments", "per_section_smart", "full_track_master"])
        self.assertEqual([m["id"] for m in st.get("fx_sparsity_modes", [])], ["subtle", "balanced", "dramatic"])

        sections = [
            {"name": "Verse 1", "role": "verse", "start_bar": 1, "end_bar": 4, "bars": 4, "energy": 0.6},
            {"name": "Buildup", "role": "buildup", "start_bar": 5, "end_bar": 6, "bars": 2, "energy": 0.8},
            {"name": "Drop 1", "role": "drop", "start_bar": 7, "end_bar": 10, "bars": 4, "energy": 0.95},
            {"name": "Breakdown", "role": "breakdown", "start_bar": 11, "end_bar": 14, "bars": 4, "energy": 0.35},
            {"name": "Outro", "role": "outro", "start_bar": 15, "end_bar": 16, "bars": 2, "energy": 0.25},
        ]
        # Empty selective_fx -> zero events
        r_none = DR.build_remix({"genre": "sample_flip", "bpm": 120, "bars": 16, "sections": sections, "selective_fx": []})
        self.assertEqual(r_none.get("selective_fx_plan"), [])

        # All 8 selective FX scheduled ONLY at structural windows
        all_fx = [item["id"] for item in st["selective_dj_fx"]]
        r_all = DR.build_remix({
            "genre": "sample_flip",
            "bpm": 120,
            "bars": 16,
            "sections": sections,
            "selective_fx": all_fx,
            "fx_target_scope": "per_section_smart",
            "fx_sparsity": "dramatic",
        })
        plan = r_all.get("selective_fx_plan", [])
        self.assertGreaterEqual(len(plan), 6)
        # Verify bars 1-3 (main body of Verse 1) have NO events — proves FX are occasional, not constant-on!
        for ev in plan:
            self.assertFalse(ev["start_bar"] <= 2 and ev["end_bar"] >= 3, f"Event leaked across verse body: {ev}")

        # DSP verification: untouched bars are bit-exact dry; scheduled bars are modified & bounded
        sr = 22050
        bpm = 120.0
        bar_samps = int(round(2.0 * sr))
        t = np.arange(bar_samps * 16, dtype=np.float64) / sr
        dry = np.stack([0.35 * np.sin(2 * np.pi * 330 * t), 0.35 * np.sin(2 * np.pi * 332 * t)], axis=1)
        proc = DSF.apply_selective_structure_fx(dry, sr=sr, bpm=bpm, fx_events=plan, stem_role="guitar_chops")
        self.assertEqual(proc.shape, dry.shape)
        self.assertTrue(np.all(np.isfinite(proc)))
        self.assertLessEqual(float(np.max(np.abs(proc))), 0.95)
        # Bars 1..3 (samples 0 .. 3*bar_samps) must remain bit-exact untouched dry
        self.assertEqual(float(np.max(np.abs(proc[: 3 * bar_samps] - dry[: 3 * bar_samps]))), 0.0)
        # Buildup window (bars 5..6) MUST be audibly processed
        buildup_diff = float(np.max(np.abs(proc[4 * bar_samps : 6 * bar_samps] - dry[4 * bar_samps : 6 * bar_samps])))
        self.assertGreater(buildup_diff, 0.05)

        # Sub-bass safety: washout/shimmer/dub-delay must NEVER muddy sub_bass
        wash_only = [ev for ev in plan if ev["fx_id"] in ("washout_riser", "shimmer_breakdown", "dub_delay_throws")]
        sub_proc = DSF.apply_selective_structure_fx(dry, sr=sr, bpm=bpm, fx_events=wash_only, stem_role="sub_bass")
        self.assertEqual(float(np.max(np.abs(sub_proc - dry))), 0.0)

    def test_selective_fx_zero_based_hot_dry_safety_and_short_stutter(self):
        import numpy as np
        from hypnomix.app import daw_remix as DR
        from hypnomix.app import daw_sample_flip as DSF

        # 0-based exclusive sections matching normalizer output
        sections_0 = [
            {"label": "Verse", "role": "verse", "start_bar": 0, "end_bar": 4, "bars": 4, "energy": 0.6},
            {"label": "Buildup", "role": "buildup", "start_bar": 4, "end_bar": 6, "bars": 2, "energy": 0.85},
            {"label": "Drop", "role": "drop", "start_bar": 6, "end_bar": 10, "bars": 4, "energy": 0.95},
        ]
        r = DR.build_remix({
            "genre": "sample_flip",
            "bpm": 120,
            "bars": 10,
            "sections": sections_0,
            "selective_fx": ["washout_riser", "filter_sweep", "stutter_gate"],
            "fx_target_scope": "per_section_smart",
            "fx_sparsity": "dramatic",
        })
        plan = r.get("selective_fx_plan", [])
        self.assertTrue(plan)
        sr = 22050
        bpm = 120.0
        bar_samps = int(round(2.0 * sr))
        t = np.arange(bar_samps * 10, dtype=np.float64) / sr
        # Hot dry signal peaking at 0.98 — untouched bars MUST remain bit-exact dry (no whole-stem tanh!)
        hot_dry = np.stack([0.98 * np.sin(2 * np.pi * 220 * t), 0.98 * np.sin(2 * np.pi * 221 * t)], axis=1)
        proc = DSF.apply_selective_structure_fx(hot_dry, sr=sr, bpm=bpm, fx_events=plan, stem_role="guitar_chops")
        self.assertEqual(proc.shape, hot_dry.shape)
        self.assertEqual(float(np.max(np.abs(proc[: 3 * bar_samps] - hot_dry[: 3 * bar_samps]))), 0.0)

        # Short stem ending 100 samples into a stutter-gate window must not crash
        short_len = 4 * bar_samps + 100
        short_dry = hot_dry[:short_len].copy()
        stutter_ev = [{"fx_id": "stutter_gate", "start_bar": 5, "end_bar": 6, "intensity": 0.85, "scope": "full_track"}]
        short_proc = DSF.apply_selective_structure_fx(short_dry, sr=sr, bpm=bpm, fx_events=stutter_ev, stem_role="guitar_chops")
        self.assertEqual(short_proc.shape, short_dry.shape)
        self.assertTrue(np.all(np.isfinite(short_proc)))

    def test_custom_vibe_prompt_steers_techniques_and_selective_fx(self):
        from hypnomix.app import daw_remix as DR
        r = DR.build_remix({
            "genre": "sample_flip",
            "bpm": 110,
            "bars": 16,
            "techniques": ["guitar_chops"],
            "selective_fx": ["washout_riser"],
            "custom_prompt": "warm lo-fi tape with reversed violin strings, glitch stutter fills, and dub echo throws",
        })
        self.assertTrue(r["ok"])
        ps = r.get("prompt_steering") or {}
        self.assertIn("reverse_pad_swells", r["techniques"])
        self.assertIn("reverse_guitar_swells", r["techniques"])
        self.assertIn("strings_violin_loops", r["techniques"])
        self.assertIn("tape_flutter", r["techniques"])
        self.assertIn("stutter_gate", r["selective_fx"])
        self.assertIn("dub_delay_throws", r["selective_fx"])
        self.assertEqual(ps.get("reverb_bias"), "neutral")

        # "washout" must NOT falsely trigger reverb_bias="lush", and wobble maps to canonical "dubstep_wobble_fill"
        r_wo = DR.build_remix({
            "genre": "sample_flip",
            "bpm": 120,
            "bars": 16,
            "selective_fx": ["filter_sweep"],
            "custom_prompt": "big washout riser into dubstep wobble drop",
        })
        self.assertEqual(r_wo["prompt_steering"]["reverb_bias"], "neutral")
        self.assertIn("dubstep_wobble_fill", r_wo["selective_fx"])

        # Explicitly disabling all FX with selective_fx=[] must still be respected even with prompt keywords
        r_dry = DR.build_remix({
            "genre": "sample_flip",
            "bpm": 110,
            "bars": 16,
            "selective_fx": [],
            "custom_prompt": "dry tight stutter glitch",
        })
        self.assertEqual(r_dry["selective_fx"], [])
        self.assertEqual(r_dry["prompt_steering"]["reverb_bias"], "dry")

    def test_two_remix_modes_64pad_push3_and_smooth_harmony_preset(self):
        from hypnomix.app import daw_remix as DR
        st = DR.get_remix_status()
        mode_ids = [m["id"] for m in st.get("remix_iteration_modes", [])]
        self.assertEqual(mode_ids, ["live_performance", "studio_deep"])
        hp = st.get("harmony_preset") or {}
        self.assertEqual(hp.get("mode"), 0)
        self.assertEqual(hp.get("lead_level"), 1.0)
        self.assertEqual(hp.get("vocoder_synth"), 0.0)

        r_live = DR.build_remix({"genre": "sample_flip", "remix_mode": "live_performance", "bpm": 106, "bars": 16})
        self.assertEqual(r_live["remix_mode"], "live_performance")
        self.assertEqual(r_live["sampler_pad_count"], 64)
        self.assertTrue(r_live["generate_sample_pads"])
        self.assertTrue(r_live["add_to_session_scenes"])
        self.assertTrue(r_live["build_on_existing_tracks"])

        r_studio = DR.build_remix({"genre": "sample_flip", "remix_mode": "studio_deep", "humanized_pitch_timing": True, "bpm": 106, "bars": 16})
        self.assertEqual(r_studio["remix_mode"], "studio_deep")
        self.assertEqual(r_studio["sampler_pad_count"], 64)
        self.assertTrue(r_studio["micro_samples_as_midi_sampler"])
        self.assertTrue(r_studio["gentle_vocal_harmony_balance"])
        self.assertTrue(r_studio["humanized_pitch_timing"])

    def test_staged_intro_outro_sparse_micro_and_24bit_master_preservation(self):
        import numpy as np
        import soundfile as sf
        from hypnomix.app import daw_remix as DR
        from hypnomix.app import daw_sample_flip as DSF

        sr = 22050
        bpm = 120.0
        bars = 12
        bar_samps = int(round((4.0 * 60.0 / bpm) * sr))
        t = np.arange(bars * bar_samps, dtype=np.float64) / sr
        tone = np.stack([0.35 * np.sin(2.0 * np.pi * 220.0 * t), 0.35 * np.sin(2.0 * np.pi * 222.0 * t)], axis=1)

        # Staged intro/outro silences bars 0-3 on guitar_chops while keeping mid-song full
        staged_chops = DSF.apply_staged_intro_outro(tone, sr=sr, bpm=bpm, bars=bars, role="guitar_chops")
        self.assertLess(float(np.max(np.abs(staged_chops[: bar_samps * 4]))), 1e-6)
        self.assertGreater(float(np.max(np.abs(staged_chops[bar_samps * 5 : bar_samps * 7]))), 0.30)
        self.assertLess(float(np.max(np.abs(staged_chops[bar_samps * 10 :]))), 1e-6)

        # Sparse micro-sample gate leaves breathing bars silent and keeps turnaround bars (bar 3, 7, 11) full
        sparse = DSF.apply_sparse_micro_gate(tone, sr=sr, bpm=bpm, bars=bars)
        self.assertLess(float(np.max(np.abs(sparse[:bar_samps]))), 1e-6)
        self.assertGreater(float(np.max(np.abs(sparse[bar_samps * 3 + 1000 : bar_samps * 4 - 1000]))), 0.30)

        # End-to-end mix/master preserves PCM_24 subtype instead of silently downgrading to PCM_16
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            gtr_wav = td_path / "Electric_Guitar.wav"
            sf.write(str(gtr_wav), tone[: sr * 4].astype(np.float32), sr, subtype="PCM_24")
            remix = DR.build_remix({
                "genre": "sample_flip",
                "bpm": 120,
                "bars": 12,
                "generation_policy": "sample_only",
                "staged_intro_outro": True,
                "sparse_micro_samples": True,
                "end_to_end_mix_master": True,
            })
            res = DR.render_blended_stems({
                "remix": remix,
                "render_engine": "dsp",
                "sr": sr,
                "out_dir": str(td_path / "out_24bit"),
                "host_audio_paths": [str(gtr_wav)],
                "techniques": ["reverse_guitar_swells", "guitar_chops"],
                "end_to_end_mix_master": True,
            })
            self.assertTrue(res.get("ok"))
            self.assertGreaterEqual(len(res.get("stems", [])), 1)
            for st in res["stems"]:
                info = sf.info(str(st["path"]))
                self.assertEqual(info.subtype, "PCM_24", st)
            # Melodic & rhythmic micro-samples always populate a 64-pad Push 3 MIDI Sampler kit + editable MIDI notes
            self.assertTrue(res.get("micro_samples_as_midi_sampler"))
            self.assertEqual(len(res.get("sample_pads", [])), 64)
            self.assertEqual(res["sample_pads"][0]["midi_note"], 36)
            self.assertEqual(res["sample_pads"][-1]["midi_note"], 99)
            self.assertGreater(len(res.get("microsample_midi_notes", [])), 0)
            # Gentle vocal rider keeps dynamics smooth without crushing original balance
            rided = DSF.apply_gentle_vocal_rider(tone, sr=sr, max_boost_db=2.5, max_cut_db=2.5)
            self.assertEqual(rided.shape, tone.shape)

    def test_wave4a_active_p85_calibration_prevents_sparse_stem_overboost(self):
        sr = 24000
        dur_s = 10.0
        n = int(dur_s * sr)
        t = np.arange(n, dtype=np.float64) / sr
        # Sparse stem: active for only 1.5s (15% of the song) at 0.20 amp, silent for 85%
        sparse = np.zeros((n, 2), dtype=np.float64)
        burst_n = int(1.5 * sr)
        burst = 0.20 * np.sin(2.0 * math.pi * 330.0 * t[:burst_n])
        sparse[sr : sr + burst_n, 0] = burst
        sparse[sr : sr + burst_n, 1] = burst
        # Add one sharp transient spike > max_peak to verify tanh soft-clipping keeps active p85 near target
        sparse[sr + 500, :] = 0.85

        cal = DSF._calibrate_rms(sparse, target_db=-20.0, max_peak=0.88, sr=sr)
        # Active phrase RMS must be near -20 dBFS (NOT boosted +8 dB by silent gaps!)
        active_slice = cal[sr + 2000 : sr + burst_n - 1000]
        active_db = 20.0 * math.log10(max(1e-12, float(np.sqrt(np.mean(active_slice ** 2)))))
        self.assertAlmostEqual(active_db, -20.0, delta=1.5)
        self.assertLessEqual(float(np.max(np.abs(cal))), 0.89)

    def test_wave4a_organic_indie_astral_trance_and_breakdown_guardrails(self):
        st = DR.get_remix_status()
        self.assertIn("organic_indie", st["genres"])
        self.assertIn("astral_trance", st["genres"])
        self.assertIn("breakdown_styles", st)
        self.assertTrue(st["defaults"]["honor_intro_outro_fades"])
        self.assertEqual(st["defaults"]["breakdown_style"], "auto_vary")
        self.assertEqual(st["defaults"]["remix_blend_pct"], 100.0)

        # Organic Indie Folk defaults to organic_only=True
        oi = DR.build_remix({
            "genre": "organic_indie",
            "bpm": 96,
            "bars": 16,
            "remix_version": 2,
            "breakdown_style": "auto_vary",
            "honor_intro_outro_fades": True,
            "remix_blend_pct": 85,
        })
        self.assertTrue(oi["organic_only"])
        self.assertFalse(oi["add_synth_instruments"])
        self.assertTrue(oi["honor_intro_outro_fades"])
        self.assertEqual(oi["breakdown_style"], "auto_vary")
        self.assertEqual(oi["resolved_breakdown_style"], "filter_washout")
        self.assertEqual(oi["remix_blend_pct"], 85.0)
        # Synthetic MIDI tracks are muted when organic_only=True
        self.assertTrue(all(tr.get("muted_by_default") for tr in oi["tracks"]))

        # Astral Trance + arp_drift breakdown keeps pad notes active and never carves backing to silence
        at = DR.build_remix({
            "genre": "astral_trance",
            "bpm": 136,
            "bars": 24,
            "breakdown_style": "arp_drift",
        })
        self.assertFalse(at["organic_only"])
        self.assertEqual(at["resolved_breakdown_style"], "arp_drift")
        brk_secs = [s for s in at["sections"] if s["role"] == "breakdown"]
        self.assertTrue(brk_secs)
        pad_tr = next(t for t in at["tracks"] if t["role"] == "pad")
        brk = brk_secs[0]
        brk_notes = [n for n in pad_tr["notes"] if brk["start_beat"] <= n["start"] < brk["end_beat"]]
        self.assertGreaterEqual(len(brk_notes), 8)
        for dw in at["dropout_plan"]:
            if dw.get("kind") == "breakdown_carve":
                self.assertGreaterEqual(dw["gain_db"], -6.0)


class TestRemixModeFrontendContracts(unittest.TestCase):
    def test_js_syntax_and_index_wiring(self):
        js_path = DAW_DIR / "js" / "remix_mode.js"
        css_path = DAW_DIR / "css" / "remix_mode.css"
        html_path = DAW_DIR / "index.html"
        self.assertTrue(js_path.is_file())
        self.assertTrue(css_path.is_file())

        proc = subprocess.run(["node", "--check", str(js_path)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
        self.assertEqual(proc.returncode, 0, proc.stderr)

        html = html_path.read_text(encoding="utf-8")
        self.assertIn('css/remix_mode.css', html)
        self.assertIn('js/remix_mode.js', html)

        css = css_path.read_text(encoding="utf-8")
        # Safari 15 compatibility: no bare color-mix(), and font sizes >= 10.5px
        self.assertNotIn("color-mix(", css)
        for m in re.finditer(r"font-size\s*:\s*([0-9.]+)px", css):
            self.assertGreaterEqual(float(m.group(1)), 10.5)

        js_src = js_path.read_text(encoding="utf-8")
        for token in ("organic_indie", "astral_trance", "rmxOrganicOnly", "rmxHonorFades", "rmxBreakdownStyle", "rmxBlendPct"):
            self.assertIn(token, js_src)


if __name__ == "__main__":
    unittest.main()
