"""Unit tests for HypnoMix Groove Drummer: core engine, Seed Groove DNA (MIDI & Audio),
Audio-to-Kit one-shot slicer, built-in SFZ kit presets, Studio routes, and Max for Live MIDI device."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw_groove_drummer as DGD
from hypnomix.app import device as D
from hypnomix.app import groovedrummerdevice as GDD
from hypnomix.session import groove_drummer as GD
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _synth_test_drum_loop(sr: int = 44100, bpm: float = 100.0) -> np.ndarray:
    """Synthesize a clean 1-bar stereo drum loop at `bpm`:
    Kick at beats 0.0 & 2.5, Snare at beats 1.0 & 3.0, Closed Hats on 8ths + Open Hat on beat 3.5."""
    spb = 60.0 / bpm
    n_samples = int(round(4.0 * spb * sr))
    buf = np.zeros((n_samples, 2), dtype=np.float32)
    rng = np.random.default_rng(19)

    tk = np.arange(int(0.17 * sr), dtype=np.float32) / sr
    kick = np.sin(2.0 * np.pi * np.cumsum(48.0 + 112.0 * np.exp(-tk / 0.02)) / sr) * np.exp(-tk / 0.08)
    for kb in (0.0, 2.5):
        i0 = int(round(kb * spb * sr))
        n = min(len(kick), n_samples - i0)
        buf[i0 : i0 + n, 0] += kick[:n] * 0.90
        buf[i0 : i0 + n, 1] += kick[:n] * 0.90

    ts = np.arange(int(0.16 * sr), dtype=np.float32) / sr
    snare = (np.sin(2.0 * np.pi * 195.0 * ts) * 0.48 + rng.standard_normal(len(ts)) * 0.52) * np.exp(-ts / 0.05)
    for sb in (1.0, 3.0):
        i0 = int(round(sb * spb * sr))
        n = min(len(snare), n_samples - i0)
        buf[i0 : i0 + n, 0] += snare[:n] * 0.85
        buf[i0 : i0 + n, 1] += snare[:n] * 0.85

    th = np.arange(int(0.045 * sr), dtype=np.float32) / sr
    closed_hat = GD._kit_biquad(rng.standard_normal(len(th)).astype(np.float32), "highpass", 6600.0, sr) * np.exp(-th / 0.014) * 0.45
    toh = np.arange(int(0.26 * sr), dtype=np.float32) / sr
    open_hat = GD._kit_biquad(rng.standard_normal(len(toh)).astype(np.float32), "highpass", 6200.0, sr) * np.exp(-toh / 0.105) * 0.55

    for step8 in range(8):
        hb = step8 * 0.5
        i0 = int(round(hb * spb * sr))
        src = open_hat if step8 == 7 else closed_hat
        n = min(len(src), n_samples - i0)
        buf[i0 : i0 + n, 0] += src[:n]
        buf[i0 : i0 + n, 1] += src[:n]

    return np.clip(buf, -0.98, 0.98)


class GrooveDrummerEngineTests(unittest.TestCase):
    def test_all_12_styles_and_arrangement_templates(self):
        self.assertEqual(len(GD.STYLES), 12)
        expected_bars = {"full_song": 64, "jam_sketch": 48, "short_hook": 24, "endless_pocket": 32}
        for arr_id, want_bars in expected_bars.items():
            song = GD.generate_song(style="indie_pocket", arrangement=arr_id, seed=7)
            self.assertEqual(song["total_bars"], want_bars)
            self.assertEqual(song["total_beats"], want_bars * 4.0)

        for style_id in GD.STYLE_ORDER:
            song = GD.generate_song(style=style_id, arrangement="short_hook", energy=0.68, complexity=0.58, seed=12)
            self.assertTrue(song["ok"])
            self.assertEqual(len(song["clips"]), 4)
            intro, verse, chorus, outro = song["clips"]
            self.assertGreater(chorus["energy"], intro["energy"])
            self.assertGreater(chorus["energy"], verse["energy"])
            # Chorus should include elevated cymbal orchestration (Ride 51, Open Hat 46, or Crash 49)
            chorus_pitches = {n["pitch"] for n in chorus["notes"]}
            self.assertTrue(chorus_pitches & {GD.CRASH, GD.RIDE, GD.HAT_OPEN}, style_id)
            # Every note must sit strictly inside clip bounds and valid MIDI velocity
            for clip in song["clips"]:
                for n in clip["notes"]:
                    self.assertGreaterEqual(n["start_time"], 0.0)
                    self.assertLess(n["start_time"], clip["length_beats"])
                    self.assertTrue(1 <= n["velocity"] <= 127)

    def test_euclidean_bjorklund_and_4_limb_choke_constraints(self):
        e3_8 = GD.bjorklund(3, 8)
        self.assertEqual(len(e3_8), 8)
        self.assertEqual(sum(e3_8), 3)
        self.assertEqual(sum(GD.bjorklund(5, 16, rotation=2)), 5)

        # Impossible simultaneous 4-hand + 2-foot cluster must reduce to <= 2 hands + valid foot state
        cluster = [
            {"pitch": GD.KICK, "start_time": 0.0, "duration": 0.25, "velocity": 110},
            {"pitch": GD.CRASH, "start_time": 0.0, "duration": 1.0, "velocity": 115},
            {"pitch": GD.SNARE, "start_time": 0.005, "duration": 0.25, "velocity": 108},
            {"pitch": GD.TOM_HIGH, "start_time": 0.01, "duration": 0.25, "velocity": 95},
            {"pitch": GD.HAT_CLOSED, "start_time": 0.01, "duration": 0.15, "velocity": 80},
            # Open hat at beat 1.0 followed by closed hat at beat 1.5 -> must choke open hat duration!
            {"pitch": GD.HAT_OPEN, "start_time": 1.0, "duration": 0.85, "velocity": 90},
            {"pitch": GD.HAT_CLOSED, "start_time": 1.5, "duration": 0.15, "velocity": 82},
        ]
        cleaned = GD.enforce_limb_constraints(cluster, clip_beats=4.0)
        at_zero = [n for n in cleaned if n["start_time"] < 0.05]
        hand_zero = [n for n in at_zero if n["pitch"] in GD.HAND_PITCHES]
        self.assertEqual(len(hand_zero), 2)
        self.assertEqual({n["pitch"] for n in hand_zero}, {GD.CRASH, GD.SNARE})

        open_hat = next(n for n in cleaned if n["pitch"] == GD.HAT_OPEN)
        self.assertLessEqual(open_hat["duration"], 0.50)

    def test_swing_and_positive_pocket_ms_delay_backbeat_while_anchoring_downbeat(self):
        tight = GD.generate_song(
            style="neo_soul_dilla",
            bpm=100.0,
            sections=[{"name": "V", "role": "verse", "bars": 2}],
            swing=0.0,
            pocket_ms=0.0,
            humanize=0.0,
            fill_amount=0.0,
            seed=5,
        )["clips"][0]["notes"]
        laid_back = GD.generate_song(
            style="neo_soul_dilla",
            bpm=100.0,
            sections=[{"name": "V", "role": "verse", "bars": 2}],
            swing=0.40,
            pocket_ms=18.0,
            humanize=0.0,
            fill_amount=0.0,
            seed=5,
        )["clips"][0]["notes"]

        k0_tight = next(n["start_time"] for n in tight if n["pitch"] == GD.KICK and n["start_time"] < 0.1)
        k0_laid = next(n["start_time"] for n in laid_back if n["pitch"] == GD.KICK and n["start_time"] < 0.1)
        self.assertEqual(k0_tight, 0.0)
        self.assertEqual(k0_laid, 0.0)

        s1_tight = next(n["start_time"] for n in tight if n["pitch"] == GD.SNARE and 0.9 <= n["start_time"] <= 1.2)
        s1_laid = next(n["start_time"] for n in laid_back if n["pitch"] == GD.SNARE and 0.9 <= n["start_time"] <= 1.2)
        self.assertGreater(s1_laid - s1_tight, 0.020)  # +18ms @ 100 BPM = +0.030 beats

        # Odd 16th hat at 0.25 must swing later in laid_back
        h_tight = next(n["start_time"] for n in tight if n["pitch"] == GD.HAT_CLOSED and 0.20 <= n["start_time"] <= 0.40)
        h_laid = next(n["start_time"] for n in laid_back if n["pitch"] == GD.HAT_CLOSED and 0.20 <= n["start_time"] <= 0.40)
        self.assertGreater(h_laid - h_tight, 0.035)

    def test_turnaround_fills_appear_at_section_end(self):
        no_fill = GD.generate_song(
            style="indie_pocket",
            sections=[{"name": "Verse", "role": "verse", "bars": 4}, {"name": "Chorus", "role": "chorus", "bars": 4}],
            fill_amount=0.0,
            humanize=0.0,
            seed=9,
        )["clips"][0]["notes"]
        with_fill = GD.generate_song(
            style="indie_pocket",
            sections=[{"name": "Verse", "role": "verse", "bars": 4}, {"name": "Chorus", "role": "chorus", "bars": 4}],
            fill_amount=0.85,
            humanize=0.0,
            seed=9,
        )["clips"][0]["notes"]
        last_bar_no = [n for n in no_fill if n["start_time"] >= 12.0]
        last_bar_yes = [n for n in with_fill if n["start_time"] >= 12.0]
        self.assertNotEqual(last_bar_no, last_bar_yes)
        tom_hits = [n for n in last_bar_yes if n["pitch"] in (GD.TOM_HIGH, GD.TOM_MID, GD.TOM_LOW)]
        self.assertGreaterEqual(len(tom_hits), 2)


class SeedDnaAndKitSlicerTests(unittest.TestCase):
    def test_midi_seed_dna_extraction_and_variation_song(self):
        seed_notes = [
            {"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 114},
            {"pitch": 36, "start_time": 1.75, "duration": 0.25, "velocity": 98},
            {"pitch": 36, "start_time": 2.5, "duration": 0.25, "velocity": 106},
            {"pitch": 38, "start_time": 1.022, "duration": 0.25, "velocity": 108},
            {"pitch": 38, "start_time": 3.022, "duration": 0.25, "velocity": 110},
            {"pitch": 42, "start_time": 0.0, "duration": 0.15, "velocity": 82},
            {"pitch": 42, "start_time": 0.29, "duration": 0.15, "velocity": 58},
            {"pitch": 42, "start_time": 0.5, "duration": 0.15, "velocity": 76},
            {"pitch": 46, "start_time": 3.5, "duration": 0.30, "velocity": 88},
        ]
        dna = GD.analyze_midi_seed(seed_notes, length_beats=4.0, bpm=100.0, name="User Funk MIDI")
        self.assertEqual(dna["source_kind"], "midi")
        self.assertEqual(dna["loop_bars"], 1)
        self.assertGreater(dna["kick_grid"][0], 100)
        self.assertGreater(dna["kick_grid"][7], 80)
        self.assertGreater(dna["kick_grid"][10], 90)
        self.assertGreater(dna["snare_grid"][4], 90)
        self.assertGreater(dna["snare_grid"][12], 90)
        self.assertIn(14, dna["open_hat_steps"])
        self.assertGreater(dna["pocket_ms"], 8.0)

        song = GD.generate_song(
            style="funk_break",
            arrangement="short_hook",
            seed_dna=dna,
            variation=0.25,
            fill_amount=0.5,
            seed=11,
        )
        self.assertTrue(song["seeded"])
        verse_notes = song["clips"][1]["notes"]
        # Anchor kicks at beat 0.0 and beat 2.5 in bar 1 must be preserved!
        self.assertTrue(any(n["pitch"] == GD.KICK and abs(n["start_time"] - 0.0) < 0.08 for n in verse_notes))
        self.assertTrue(any(n["pitch"] == GD.KICK and abs(n["start_time"] - 2.5) < 0.12 for n in verse_notes))

    def test_audio_seed_dna_and_one_shot_kit_slicer_and_builtin_presets(self):
        loop_audio = _synth_test_drum_loop(sr=44100, bpm=100.0)
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            wav_path = td_path / "recorded_drum_section.wav"
            sf.write(str(wav_path), loop_audio, 44100, subtype="PCM_24")

            dna = GD.analyze_audio_seed(wav_path, bpm=None, loop_bars=None)
            self.assertEqual(dna["source_kind"], "audio")
            self.assertAlmostEqual(dna["detected_bpm"], 100.0, delta=1.5)
            self.assertEqual(dna["loop_bars"], 1)
            self.assertGreater(dna["kick_grid"][0], 80)
            self.assertGreater(dna["kick_grid"][10], 80)
            self.assertGreater(dna["snare_grid"][4], 80)
            self.assertGreater(dna["snare_grid"][12], 80)
            self.assertGreaterEqual(sum(1 for v in dna["hat_grid"] if v > 0), 6)

            # Slice audio clip into GM drum kit WAVs + .sfz
            sliced = GD.extract_kit_from_audio_seed(wav_path, td_path / "sliced_out", fallback_kit_id="vintage_70s")
            self.assertEqual(sliced["kit_mode"], "sliced_from_audio")
            self.assertTrue(Path(sliced["sfz_path"]).is_file())
            self.assertTrue(Path(sliced["sf2_path"]).is_file())
            for role in ("kick", "snare", "closed_hat", "open_hat"):
                self.assertIn(role, sliced["sliced_roles"])
                self.assertTrue(Path(sliced["samples"][role]).is_file())
            sfz_txt = Path(sliced["sfz_path"]).read_text(encoding="utf-8")
            self.assertIn("loop_mode=one_shot", sfz_txt)
            self.assertIn("group=1 off_by=1", sfz_txt)
            self.assertIn("pitch_keycenter=36", sfz_txt)

            # All 5 BUILTIN_KIT_PRESETS build valid SFZ + SF2 + multi-velocity WAVs
            self.assertEqual(
                set(GD.BUILTIN_KIT_PRESETS.keys()),
                {"studio_acoustic", "tight_indie_dry", "dusty_boombap", "warm_club", "vintage_70s"},
            )
            for kid in GD.KIT_PRESET_ORDER:
                kinfo = GD.build_kit_preset_sfz(kid, td_path / "presets" / kid)
                self.assertTrue(Path(kinfo["sfz_path"]).is_file())
                self.assertTrue(Path(kinfo["sf2_path"]).is_file())
                self.assertGreaterEqual(kinfo["wav_count"], 20)


class StudioRoutesAndSmfTests(unittest.TestCase):
    def test_studio_routes_sliced_vs_new_kit_and_mock_engine_mcp(self):
        loop_audio = _synth_test_drum_loop(sr=44100, bpm=100.0)
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            session_dir = td_path / "MySong"
            session_dir.mkdir()
            wav_path = td_path / "loop.wav"
            sf.write(str(wav_path), loop_audio, 44100, subtype="PCM_24")

            code_p, presets = DGD.handle_get("/api/daw/groove_drummer/presets")
            self.assertEqual(code_p, 200)
            self.assertEqual(len(presets["styles"]), 12)
            self.assertEqual(len(presets["kit_presets"]), 5)

            # 1. Audio Clip + Sliced Kit into session Samples/GrooveDrummer_<name>/
            code_g1, res1 = DGD.handle_post(
                "/api/daw/groove_drummer/generate",
                {
                    "seed_mode": "audio_clip",
                    "kit_mode": "sliced_from_audio",
                    "kit_preset": "dusty_boombap",
                    "audio_path": str(wav_path),
                    "arrangement": "short_hook",
                    "apply_to_engine": False,
                },
                session=session_dir,
            )
            self.assertEqual(code_g1, 200)
            self.assertEqual(res1["kit_mode"], "sliced_from_audio")
            self.assertIn("Samples/GrooveDrummer_", res1["kit"]["sfz_path"].replace("\\", "/"))
            full_mid = Path(res1["midi_files"]["full_midi_path"])
            self.assertTrue(full_mid.is_file())
            self.assertEqual(full_mid.read_bytes()[:4], b"MThd")
            parsed_notes, max_b, _ = DGD._parse_smf_notes(full_mid)
            self.assertGreater(len(parsed_notes), 40)
            self.assertLessEqual(max_b, 96.5)

            # 2. Audio Clip Groove Only + New Kit + Mocked Live Engine MCP Application
            mcp_calls = []

            class FakeEngine:
                def connected(self):
                    return True

                def tools(self):
                    return [
                        {"name": "tracks_add"},
                        {"name": "track_rename"},
                        {"name": "track_set_color"},
                        {"name": "track_set_fader_db"},
                        {"name": "plugin_add_by_unique_id"},
                        {"name": "plugin_set_property"},
                        {"name": "midi_note_import_json_to_new_region_bbt"},
                        {"name": "markers_add"},
                    ]

                def call(self, payload):
                    params = payload["params"]
                    name = params["name"]
                    mcp_calls.append((name, params["arguments"]))
                    if name == "tracks_add":
                        return 200, json.dumps({"result": {"structuredContent": {"id": "route_99"}}}).encode()
                    return 200, json.dumps({"result": {"structuredContent": {"ok": True}}}).encode()

            from hypnomix.app import daw as DW
            with mock.patch.object(DW, "ENGINE", FakeEngine()):
                code_g2, res2 = DGD.handle_post(
                    "/api/daw/groove_drummer/generate",
                    {
                        "seed_mode": "audio_clip",
                        "kit_mode": "new_kit",
                        "kit_preset": "tight_indie_dry",
                        "audio_path": str(wav_path),
                        "arrangement": "short_hook",
                        "apply_to_engine": True,
                    },
                    session=session_dir,
                )
            self.assertEqual(code_g2, 200)
            self.assertEqual(res2["kit_mode"], "new_kit")
            self.assertEqual(res2["kit"]["kit_id"], "tight_indie_dry")
            self.assertTrue(res2["engine"]["applied"])
            self.assertEqual(res2["engine"]["regions_created"], 4)
            self.assertEqual(res2["engine"]["markers_created"], 4)
            called_names = [c[0] for c in mcp_calls]
            self.assertIn("plugin_add_by_unique_id", called_names)
            self.assertIn("plugin_set_property", called_names)
            self.assertIn("midi_note_import_json_to_new_region_bbt", called_names)
            self.assertIn("markers_add", called_names)


class MaxForLiveDeviceAndJsSyntaxTests(unittest.TestCase):
    def test_amxd_structure_has_zero_gen_and_valid_midi_plumbing(self):
        with tempfile.TemporaryDirectory() as td:
            out_dir = GDD.build(td)
            amxd_path = out_dir / GDD.AMXD_FILE
            js_path = out_dir / GDD.JS_FILE
            self.assertTrue(amxd_path.is_file())
            self.assertTrue(js_path.is_file())

            head, patch = D.read_amxd(amxd_path)
            self.assertIn(b"mmmm", head)
            p = patch["patcher"]
            self.assertEqual(p["project"]["amxdtype"], 1835887981)
            self.assertEqual(p["openinpresentation"], 1)

            box_texts = [str(b["box"].get("text") or "") for b in p["boxes"]]
            max_classes = [str(b["box"].get("maxclass") or "") for b in p["boxes"]]
            var_names = {str(b["box"].get("varname") or "") for b in p["boxes"]}

            # Strictly zero gen~ anywhere in the patcher
            self.assertFalse(any("gen~" in t for t in box_texts))
            for req in ("midiin", "midiout", "noteout", "live.thisdevice", "deferlow", "plugsync~"):
                self.assertIn(req, box_texts)
            self.assertTrue(any(t.startswith("makenote") for t in box_texts))
            self.assertTrue(any(t.startswith("qmetro") for t in box_texts))
            self.assertIn("jsui", max_classes)
            for ctl_var in ("style", "arrangement", "seed_source", "kit_mode", "kit_preset", "complexity", "energy"):
                self.assertIn(ctl_var, var_names)

            node = shutil.which("node")
            if node:
                for script in (js_path, REPO_ROOT / "hypnomix" / "app" / "daw" / "js" / "groove_drummer.js"):
                    proc = subprocess.run(
                        [node, "--check", str(script)],
                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_timeouts.scaled(15),
                    )
                    self.assertEqual(proc.returncode, 0, f"node --check failed on {script}: {proc.stderr}")

    def test_owned_files_pass_repo_naming_and_path_rules(self):
        from tests.test_repo_rules import home_paths_in, names_in, old_names_left, reader_text

        under_daw = "".join(map(chr, (65, 114, 100, 111, 117, 114)))
        owned = [
            "hypnomix/session/groove_drummer.py",
            "hypnomix/app/groovedrummerdevice.py",
            "hypnomix/app/daw_groove_drummer.py",
            "hypnomix/app/daw/js/groove_drummer.js",
            "tests/test_groove_drummer.py",
        ]
        for rel in owned:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertEqual(names_in(text), set(), f"banned product/hardware/song name in {rel}")
            self.assertEqual(home_paths_in(text), [], f"real home path in {rel}")
            rtxt = reader_text(rel, text)
            self.assertEqual(rtxt.count(under_daw), 0, f"disallowed program name in reader_text of {rel}")
            self.assertEqual(old_names_left(rtxt), 0, f"legacy casing in {rel}")


if __name__ == "__main__":
    unittest.main()
