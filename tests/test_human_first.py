"""Tests for D1-c: human-first starting taste, Remix Mode human-first defaults, part_levels audio measurement,
and guided first sessions (app, Assistant, CLI and MCP)."""
from __future__ import annotations

import contextlib
import io
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import ai_memory as AM
from hypnomix.app import chat as CH
from hypnomix.app import daw_remix as DR
from hypnomix.app import guidance as GD
from hypnomix.app import taste_signals as SIG
from hypnomix.session import part_levels as PL
from hypnomix.store import human_first as HF
from hypnomix.store import taste_memory as TM
from tests.test_taste_memory import Home

ROOT = Path(__file__).resolve().parents[1]


def _tone(sr: int, sec: float, hz: float, amp: float = 0.25, stereo: bool = True) -> np.ndarray:
    t = np.arange(int(round(sr * sec)), dtype=np.float64) / sr
    sig = amp * np.sin(2.0 * math.pi * hz * t)
    return np.stack([sig, sig * 0.96], axis=1) if stereo else sig[:, None]


def _write_wav(path: Path, arr: np.ndarray, sr: int = 24000) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.asarray(arr, dtype=np.float32), sr)
    return path


def _measured_lu(audio: np.ndarray, sr: int, bar_s: float) -> float:
    prof = PL.profile(audio, sr, bar_s)
    plays = PL._plays(prof["k"])
    return float(PL._mean_lu(prof["k"], plays))


class TestStartingTasteTable(Home):
    """Every line of store/human_first.py: defaults, switches, AGENTS.md parity, zero signal pollution."""

    def test_table_has_six_plain_lines_and_never_creates_signals(self):
        self.assertEqual(len(HF.LINES), 6)
        self.assertEqual(set(HF.IDS), {
            "own_parts_stay", "no_separated_stems", "natural",
            "players_are_the_grid", "level_beside", "nothing_lost",
        })
        for x in HF.LINES:
            self.assertTrue(x["say"].strip())
            self.assertTrue(x["why"].strip())
            self.assertTrue(x["agent"].strip())
            self.assertIsInstance(x["sets"], dict)
            self.assertIsInstance(x["off"], dict)
        # Reading defaults never writes signals or lessons
        _ = HF.settings(self.home)
        _ = HF.view(self.home)
        self.assertEqual(TM.events(self.home), [])
        self.assertEqual(TM.lessons(self.home), [])
        self.assertEqual(HF.prompt_line(self.home), "")

    def test_agents_md_matches_table_word_for_word(self):
        agents_md = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        for x in HF.LINES:
            self.assertIn(x["say"], agents_md, f"AGENTS.md missing say for {x['id']}")
            self.assertIn(x["agent"], agents_md, f"AGENTS.md missing agent rule for {x['id']}")

    def test_switching_each_line_off_flips_settings_and_prompt_line(self):
        for x in HF.LINES:
            lid = x["id"]
            self.assertTrue(HF.on(lid, self.home))
            rows = HF.switch(lid, False, self.home)
            self.assertFalse(next(r for r in rows if r["id"] == lid)["on"])
            self.assertFalse(HF.on(lid, self.home))
            st = HF.settings(self.home)
            for k, v in x["off"].items():
                self.assertEqual(st[k], v, f"off setting mismatch for {lid}.{k}")
            self.assertIn(x["say"], HF.prompt_line(self.home))
            self.assertTrue(AM.goes_along(self.home))
            HF.switch(lid, True, self.home)
            self.assertTrue(HF.on(lid, self.home))
        self.assertEqual(HF.prompt_line(self.home), "")

    def test_memory_tab_exposes_and_switches_starting_taste(self):
        tv = AM.tab_view(self.home)
        self.assertEqual(len(tv["first"]), 6)
        self.assertTrue(all(r["on"] for r in tv["first"]))
        res = AM.tab_post("first", {"id": "natural", "on": False}, self.home)
        self.assertTrue(res["ok"])
        self.assertFalse(HF.on("natural", self.home))
        self.assertIn("Natural and organic", AM.memory_prompt_block(home=self.home))
        with self.assertRaises(ValueError):
            AM.tab_post("first", {"id": "unknown_line", "on": False}, self.home)
        with self.assertRaises(ValueError):
            AM.tab_post("first", {"id": "natural", "on": "no"}, self.home)


class TestRemixHumanFirstLines(Home):
    """A test for every line of the starting taste table: breaking any one fails."""

    def test_line1_own_parts_stay_and_three_plain_lines(self):
        plan = DR.build_remix({"bpm": 108, "bars": 16, "song_parts": ["vocals", "guitars", "bass", "drums"]})
        self.assertEqual(plan["genre"], "sample_flip")
        self.assertEqual(plan["structure_mode"], "keep_structure")
        self.assertEqual(plan["instrument_actions"]["vocals"], "keep")
        self.assertEqual(plan["instrument_actions"]["bass"], "keep")
        self.assertEqual(plan["instrument_actions"]["drums"], "layer_overdub")
        self.assertEqual(plan["instrument_actions"]["guitars"], "layer_overdub")
        self.assertTrue(all(plan["preferences"]["keep_stems"].values()))
        self.assertEqual(plan["dropout_plan"], [])
        self.assertNotIn("sub_bass", plan["allowed_new_instruments"])
        self.assertNotIn("synth_bass", plan["allowed_new_instruments"])
        by_role = {t["role"]: t for t in plan["tracks"]}
        self.assertTrue(by_role["sub_bass"]["muted_by_default"])
        self.assertTrue(by_role["wobble_bass"]["muted_by_default"])
        says = plan["start"]["says"]
        self.assertEqual(len(says), 3)
        self.assertIn("every part of it is kept and heard", says[0])
        self.assertIn("No second bass", says[2])
        # Bold choices stay one click away, no warnings
        bold = DR.build_remix({
            "genre": "dubstep", "bpm": 140, "bars": 16,
            "structure_mode": "club_extended",
            "instrument_actions": {"drums": "replace", "bass": "replace"},
        })
        self.assertEqual(bold["structure_mode"], "club_extended")
        self.assertEqual(bold["instrument_actions"]["bass"], "replace")
        self.assertFalse(bold["preferences"]["keep_stems"]["bass"])
        self.assertIn("sub_bass", bold["allowed_new_instruments"])

    def test_line2_no_separated_stems_in_remix_without_asking(self):
        sr = 24000
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            real_gtr = _write_wav(d / "Acoustic Guitar.wav", _tone(sr, 4.0, 330.0), sr)
            split_dir = d / "stems" / "song_htdemucs_deadbeef"
            sep_vox = _write_wav(split_dir / "Vocals.wav", _tone(sr, 4.0, 440.0, stereo=False), sr)
            _write_wav(split_dir / "_source_original.wav", _tone(sr, 4.0, 220.0), sr)
            self.assertTrue(DR.separated_stem(sep_vox))
            self.assertFalse(DR.separated_stem(real_gtr))

            # Default: separated vocal stem is left out of sample flips
            res = DR.render_blended_stems({
                "bpm": 120.0, "bars": 4, "sr": sr, "render_engine": "dsp",
                "out_dir": str(d / "out_default"),
                "host_audio_paths": [str(real_gtr), str(sep_vox)],
                "vocal_paths": [str(sep_vox)],
                "techniques": ["guitar_chops", "vocal_chops"],
                "add_to_session_scenes": False, "generate_sample_pads": False,
                "judge_mix": False,
            })
            self.assertTrue(res["ok"])
            self.assertGreaterEqual(res.get("separated_left_out", 0), 1)
            roles = {s["role"] for s in res["stems"]}
            self.assertNotIn("vocal_chops", roles)
            self.assertIn("guitar_chops", roles)

            # When explicitly asked (use_separated_stems=True), it is allowed
            res_asked = DR.render_blended_stems({
                "bpm": 120.0, "bars": 4, "sr": sr, "render_engine": "dsp",
                "out_dir": str(d / "out_asked"),
                "host_audio_paths": [str(real_gtr), str(sep_vox)],
                "vocal_paths": [str(sep_vox)],
                "techniques": ["guitar_chops", "vocal_chops"],
                "use_separated_stems": True,
                "add_to_session_scenes": False, "generate_sample_pads": False,
                "judge_mix": False,
            })
            self.assertIn("vocal_chops", {s["role"] for s in res_asked["stems"]})

    def test_line3_natural_defaults_and_switch_off(self):
        plan = DR.build_remix({"bpm": 100, "bars": 16})
        self.assertEqual(plan["fx_sparsity"], "subtle")
        self.assertEqual(plan["selective_fx"], ["shimmer_breakdown"])
        self.assertNotIn("pads", plan["allowed_new_instruments"])
        self.assertNotIn("fx_risers", plan["allowed_new_instruments"])
        HF.switch("natural", False, self.home)
        plan_off = DR.build_remix({"bpm": 100, "bars": 16})
        self.assertEqual(plan_off["fx_sparsity"], "balanced")
        self.assertIn("pads", plan_off["allowed_new_instruments"])

    def test_line4_players_are_the_grid_follows_drifting_drummer(self):
        # Invented drummer: 16 bars at nominal 120 BPM, gradually drifting late by ~0.025 beats per beat
        bars = 16
        true_beats = [b + 0.025 * b for b in range(4 * bars + 1)]
        groove_bars = []
        for bar in range(bars):
            base_b = 4 * bar
            kicks = [round(true_beats[base_b + off] - 4 * bar, 4) for off in (0, 2)]
            snares = [round(true_beats[base_b + off] - 4 * bar, 4) for off in (1, 3)]
            groove_bars.append({"bar": bar, "kicks": kicks, "snares": snares, "hats": [0.5, 1.5, 2.5, 3.5]})
        groove = {"has_user_drums": True, "bars": groove_bars}
        played = DR.played_beats(groove, bars)
        self.assertIsNotNone(played)
        # By beat 40, the drummer is ~1.0 beat late; played_beats tracks the drift closely
        self.assertAlmostEqual(played[40], true_beats[40], delta=0.15)
        self.assertGreater(abs(played[40] - 40.0), 0.7)

        plan = DR.build_remix({"bpm": 120.0, "bars": bars, "drum_groove": groove})
        self.assertEqual(plan["drum_groove_mode"], "match_user_drums")
        self.assertTrue(plan["follow_players"])
        self.assertIsNotNone(plan["played_beats"])
        drum_notes = next(t for t in plan["tracks"] if t["role"] == "drums")["notes"]
        plan_grid = DR.build_remix({"bpm": 120.0, "bars": bars, "drum_groove": groove, "follow_players": False})
        grid_notes = next(t for t in plan_grid["tracks"] if t["role"] == "drums")["notes"]
        # Late-song notes follow the drifted beats rather than staying on the steady click grid
        self.assertGreater(max(n["start"] for n in drum_notes) - max(n["start"] for n in grid_notes), 0.7)
        self.assertIn("follows your drummer", plan["start"]["says"][1])

    def test_line6_nothing_lost_placement_default_and_switch_off(self):
        self.assertEqual(DR.build_remix({"bpm": 110, "bars": 8})["placement_mode"], "append_after")
        HF.switch("nothing_lost", False, self.home)
        self.assertEqual(DR.build_remix({"bpm": 110, "bars": 8})["placement_mode"], "overlay_existing")

    def test_lesson_overrides_starting_taste_and_plan_names_it(self):
        # Two separate signals for more bass -> lesson overrides "no second bass"
        AM.learn("note", "bass", "more", home=self.home, signal="s1")
        AM.learn("note", "bass", "more", home=self.home, signal="s2")
        plan = DR.build_remix({"bpm": 108, "bars": 16})
        self.assertEqual(plan["instrument_actions"]["bass"], "layer_overdub")
        self.assertIn("sub_bass", plan["allowed_new_instruments"])
        self.assertTrue(any("bass" in line.lower() for line in (plan["start"]["yours"] + [n["text"] for n in plan.get("taste", {}).get("notes", [])])))


class TestPartLevelsRenderedAudio(Home):
    """Line 5 (`level_beside`): measured on rendered audio, not only plan numbers."""

    def test_same_kind_group_lead_and_finished_song_measured_on_audio(self):
        sr, bar_s, bars = 24000, 2.0, 4
        dur = bar_s * bars
        # User guitar around -18 LU; new guitar starts 10 dB hotter
        user_gtr = _tone(sr, dur, 330.0, amp=0.14)
        new_gtr = _tone(sr, dur, 440.0, amp=0.45)
        own = [{"role": "guitars", "name": "your guitar", "profile": PL.profile(user_gtr, sr, bar_s, bars)}]
        res = PL.place({"guitar_chops": PL.profile(new_gtr, sr, bar_s, bars)}, own, under=2.0)["guitar_chops"]
        rendered = PL.ride(new_gtr, sr, bar_s, res["sections"]) * (10.0 ** (res["gain_db"] / 20.0))
        diff_lu = _measured_lu(user_gtr, sr, bar_s) - _measured_lu(rendered, sr, bar_s)
        self.assertGreaterEqual(diff_lu, 1.5)
        self.assertLessEqual(diff_lu, 2.6)
        self.assertIn("2 dB under your guitar", res["words"])
        # Asking for negative "under" (louder than user) is clamped to 0..3 LU under
        clamped = PL.place({"guitar_chops": PL.profile(new_gtr, sr, bar_s, bars)}, own, under=-5.0)["guitar_chops"]
        rendered_c = new_gtr * (10.0 ** (clamped["gain_db"] / 20.0))
        self.assertGreaterEqual(_measured_lu(user_gtr, sr, bar_s) - _measured_lu(rendered_c, sr, bar_s), -0.3)

        # Group fallback: new strings beside guitar + keys
        user_keys = _tone(sr, dur, 261.6, amp=0.14)
        new_str = _tone(sr, dur, 660.0, amp=0.35)
        own_g = own + [{"role": "keys_pads", "name": "your keys", "profile": PL.profile(user_keys, sr, bar_s, bars)}]
        r_grp = PL.place({"strings_swells": PL.profile(new_str, sr, bar_s, bars)}, own_g, under=2.0)["strings_swells"]
        self.assertEqual(r_grp["relation"], "group")

        # Lead fallback: only vocals present -> 3 LU under lead
        lead = _tone(sr, dur, 1800.0, amp=0.18)
        own_v = [{"role": "vocals", "name": "your voice", "profile": PL.profile(lead, sr, bar_s, bars)}]
        r_lead = PL.place({"pad": PL.profile(new_gtr, sr, bar_s, bars)}, own_v)["pad"]
        self.assertEqual(r_lead["relation"], "lead")
        self.assertGreaterEqual(r_lead["under_lu"], 2.8)

        # Finished song fallback -> ~7 LU under the finished song
        own_s = [{"role": "song", "name": "", "profile": PL.profile(user_gtr, sr, bar_s, bars)}]
        r_song = PL.place({"pad": PL.profile(new_gtr, sr, bar_s, bars)}, own_s)["pad"]
        self.assertEqual(r_song["relation"], "song")
        self.assertGreaterEqual(r_song["under_lu"], 6.5)

    def test_quiet_verse_and_loud_chorus_handled_per_section_without_pumping(self):
        sr, bar_s, bars = 24000, 2.0, 8
        n_bar = int(round(sr * bar_s))
        # Verse (bars 1-4) quiet (-12 dB vs chorus), Chorus (bars 5-8) loud
        verse = _tone(sr, 4 * bar_s, 330.0, amp=0.05)
        chorus = _tone(sr, 4 * bar_s, 330.0, amp=0.25)
        user_gtr = np.concatenate([verse, chorus], axis=0)
        steady_new = _tone(sr, 8 * bar_s, 440.0, amp=0.18)
        secs = [
            {"name": "Verse", "start_bar": 1, "end_bar": 4, "bars": 4},
            {"name": "Chorus", "start_bar": 5, "end_bar": 8, "bars": 4},
        ]
        own = [{"role": "guitars", "name": "your guitar", "profile": PL.profile(user_gtr, sr, bar_s, bars)}]
        r = PL.place({"guitar_chops": PL.profile(steady_new, sr, bar_s, bars)}, own, sections=secs, under=2.0)["guitar_chops"]
        out = PL.ride(steady_new, sr, bar_s, r["sections"]) * (10.0 ** (r["gain_db"] / 20.0))
        # Measure interior of verse (bars 2-3) and chorus (bars 6-7), away from the 1-bar transition
        v_user = _measured_lu(user_gtr[n_bar:3 * n_bar], sr, bar_s)
        v_new = _measured_lu(out[n_bar:3 * n_bar], sr, bar_s)
        c_user = _measured_lu(user_gtr[5 * n_bar:7 * n_bar], sr, bar_s)
        c_new = _measured_lu(out[5 * n_bar:7 * n_bar], sr, bar_s)
        self.assertGreater(c_new - v_new, 8.0)              # follows loud chorus vs quiet verse
        self.assertLessEqual(v_new, v_user - 1.0)           # stays under quiet verse
        self.assertLessEqual(c_new, c_user - 1.0)           # stays under loud chorus
        # Flat within verse interior (no pumping)
        bar2 = _measured_lu(out[n_bar:2 * n_bar], sr, bar_s)
        bar3 = _measured_lu(out[2 * n_bar:3 * n_bar], sr, bar_s)
        self.assertLess(abs(bar2 - bar3), 0.1)

    def test_lead_voice_1_to_4khz_stays_clear(self):
        sr, bar_s, bars = 24000, 2.0, 4
        dur = bar_s * bars
        # Lead voice carries 2 kHz clarity; added keys sit right in 2 kHz too, loud
        voice = _tone(sr, dur, 2000.0, amp=0.12)
        user_gtr = _tone(sr, dur, 300.0, amp=0.25)
        clashing_keys = _tone(sr, dur, 2200.0, amp=0.30)
        own = [
            {"role": "vocals", "name": "your voice", "profile": PL.profile(voice, sr, bar_s, bars)},
            {"role": "guitars", "name": "your guitar", "profile": PL.profile(user_gtr, sr, bar_s, bars)},
        ]
        r = PL.place({"keys": PL.profile(clashing_keys, sr, bar_s, bars)}, own, under=1.0)["keys"]
        self.assertGreater(r["held_for_voice_db"], 1.0)
        self.assertIn("voice needs the room", r["words"])
        out = PL.ride(clashing_keys, sr, bar_s, r["sections"]) * (10.0 ** (r["gain_db"] / 20.0))
        p_vox = PL.profile(voice, sr, bar_s, bars)["mid"]
        p_out = PL.profile(out, sr, bar_s, bars)["mid"]
        clearance_db = 10.0 * math.log10(float(np.mean(p_vox)) / max(1e-12, float(np.mean(p_out))))
        self.assertGreaterEqual(clearance_db, PL.LEAD_CLEAR_DB - 0.3)

    def test_what_is_typed_with_no_ai_connected_is_heard_too(self):
        """HypnoDAW's Assistant answers plain requests by itself until an AI is connected: "less reverb" there was lost."""
        AM.tab_post("said", {"text": "less reverb"}, self.home)
        AM.tab_post("said", {"text": "what is a send?"}, self.home)
        self.assertEqual([(e["subject"], e["value"], e["words"]) for e in TM.events(self.home)], [("reverb", "less", "less reverb")])

    def test_user_moved_fader_is_locked_and_recorded_as_signal(self):
        sr = 24000
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            stem = _write_wav(d / "drums.wav", _tone(sr, 4.0, 120.0, amp=0.20), sr)
            host = _write_wav(d / "guitar.wav", _tone(sr, 4.0, 330.0, amp=0.20), sr)
            stems = [{"id": "drums", "role": "drums", "name": "Drums", "path": str(stem), "user_fader_db": -9.5}]
            from hypnomix.app import daw_render as DREN
            g = DR.judge_remix_mix(stems, render_mod=DREN, host_audio_paths=[str(host)], sr=sr)
            self.assertTrue(g["ran"])
            self.assertEqual(stems[0]["fader_db"], -9.5)    # user's fader was never moved
        # Fader move >= 1.5 dB creates a Taste Memory signal
        AM.tab_post("fader_moved", {"role": "drums", "delta_db": -3.0, "track_name": "R1 · Drums", "signal": "f1"}, self.home)
        AM.tab_post("fader_moved", {"role": "drums", "delta_db": -2.5, "track_name": "R2 · Drums", "signal": "f2"}, self.home)
        used = TM.used(home=self.home)
        self.assertTrue(any(x["subject"] == "drums" and x["direction"] == "less" for x in used))

    def test_cli_levels_command(self):
        sr = 24000
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            yours = _write_wav(d / "yours.wav", _tone(sr, 4.0, 330.0, amp=0.14), sr)
            added = _write_wav(d / "new.wav", _tone(sr, 4.0, 440.0, amp=0.40), sr)
            voice = _write_wav(d / "voice.wav", _tone(sr, 4.0, 2000.0, amp=0.15), sr)
            env = dict(os.environ, PYTHONPATH=str(ROOT))
            r = subprocess.run(
                [sys.executable, "-m", "hypnomix.cli", "levels", str(added), "--beside", str(yours), "--lead", str(voice), "--json"],
                env=env, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            out = json.loads(r.stdout)
            self.assertTrue(out["ok"])
            self.assertLess(out["gain_db"], 0.0)
            self.assertGreaterEqual(out["under_db"], 1.5)


class TestInventedSongsDefaultRemix(Home):
    """Verify default remixes on invented songs clearly differ from original while keeping originals recognisable and under."""

    def test_two_invented_songs_default_remix_rendered_and_measured(self):
        sr = 24000
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            # Song 1: full band (drums + bass + guitar + lead vocal)
            s1 = d / "band_song"
            dur = 8.0
            t = np.arange(int(sr * dur), dtype=np.float64) / sr
            beat_env = np.exp(-((t % 0.5) * 18.0))
            drums = _write_wav(s1 / "Drums.wav", np.stack([0.22 * beat_env * np.sin(2 * math.pi * 80 * t),
                                                           0.22 * beat_env * np.sin(2 * math.pi * 80 * t)], axis=1), sr)
            bass = _write_wav(s1 / "Bass.wav", _tone(sr, dur, 98.0, amp=0.18), sr)
            gtr = _write_wav(s1 / "Electric Guitar.wav", _tone(sr, dur, 330.0, amp=0.16), sr)
            vox = _write_wav(s1 / "Lead Vocal.wav", _tone(sr, dur, 1600.0, amp=0.18, stereo=False), sr)
            res1 = DR.render_blended_stems({
                "bpm": 120.0, "bars": 4, "sr": sr, "render_engine": "dsp",
                "out_dir": str(s1 / "out"),
                "host_audio_paths": [str(drums), str(bass), str(gtr), str(vox)],
                "drum_paths": [str(drums)], "vocal_paths": [str(vox)],
                "add_to_session_scenes": False, "generate_sample_pads": False,
            })
            self.assertTrue(res1["ok"])
            active1 = [s for s in res1["stems"] if not s.get("muted_by_default")]
            self.assertGreaterEqual(len(active1), 2)
            self.assertNotIn("sub_bass", {s["role"] for s in active1})
            self.assertNotIn("wobble_bass", {s["role"] for s in active1})
            self.assertTrue(any(s.get("level_words") for s in active1))
            # Rendered remix stems are audible (remix differs from original) and peak-safe
            for st in active1:
                y, _ = sf.read(st["path"], dtype="float32", always_2d=True)
                self.assertGreater(float(np.max(np.abs(y))), 0.005)
                self.assertLessEqual(float(np.max(np.abs(y))), 1.0)
            # Measured beside original parts: added stems never exceed their reference
            for role, info in (res1.get("levels") or {}).items():
                self.assertGreaterEqual(info["under_lu"], -0.3, f"{role} louder than original")

            # Song 2: keys + strings + vocal ballad (no drummer)
            s2 = d / "ballad_song"
            keys = _write_wav(s2 / "Piano Keys.wav", _tone(sr, dur, 261.6, amp=0.16), sr)
            strings = _write_wav(s2 / "Violin Strings.wav", _tone(sr, dur, 523.25, amp=0.14), sr)
            vox2 = _write_wav(s2 / "Lead Vocal.wav", _tone(sr, dur, 1800.0, amp=0.18, stereo=False), sr)
            res2 = DR.render_blended_stems({
                "bpm": 96.0, "bars": 4, "sr": sr, "render_engine": "dsp",
                "out_dir": str(s2 / "out"),
                "host_audio_paths": [str(keys), str(strings), str(vox2)],
                "vocal_paths": [str(vox2)],
                "add_to_session_scenes": False, "generate_sample_pads": False,
            })
            self.assertTrue(res2["ok"])
            active2 = [s for s in res2["stems"] if not s.get("muted_by_default")]
            self.assertIn("reverse_pad", {s["role"] for s in active2})
            self.assertIn("strings_swells", {s["role"] for s in active2})


class TestGuidedFirstSessions(Home):
    def test_next_says_that_guided_questions_are_off_and_how_to_turn_them_on(self):
        def said(*args):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(GD.main(["next", *args]), 0)
            return out.getvalue()
        self.assertNotIn("are off", said("--kind", "remix"))
        GD.stop()
        self.assertIn('Guided questions are off. To turn them on, switch on "Guide me" in Memory & Tastes', said("--kind", "remix"))
        self.assertFalse(json.loads(said("--kind", "remix", "--json"))["guide"])
        TM.set_setting("remember", False)
        self.assertIn('"Remember what I do" and "Guide me"', said("--kind", "remix"))

    """guidance.py, Assistant prompt/card/heard, CLI `hypnomix guide`, and MCP `guide_next`/`guide_answer`."""

    def test_opening_the_page_does_not_use_up_a_question(self):
        """Remix mode shows the same question until it is answered, or until a remix was made without an answer."""
        from hypnomix.app import ai_memory as AM
        ctx = {"has": ["vocals", "drums", "bass"]}
        look = lambda n: AM.tab_post("guide_next", {"kind": "remix", "context": ctx, "session": f"open{n}", "mark": False},
                                   self.home)["question"]["id"]
        self.assertEqual({look(n) for n in range(5)}, {"remix_drums"})
        AM.tab_post("guide_finished", {"kind": "remix", "session": "open4", "has": ctx["has"], "asked": "remix_drums"}, self.home)
        after = look(5)
        self.assertNotEqual(after, "remix_drums")
        AM.tab_post("guide_answer", {"id": after, "choice": "decide", "session": "open5"}, self.home)
        self.assertNotEqual(look(5), after)
        js = (Path(GD.__file__).parent / "daw" / "js" / "remix_mode.js").read_text(encoding="utf-8")
        self.assertIn("mark: false,", js[js.index("action: 'guide_next'"):][:80])
        self.assertIn("asked: state.guideQuestion ? state.guideQuestion.id : undefined,", js)

    def test_first_three_remixes_ask_up_to_three_then_fourth_asks_none(self):
        ctx = {"has": ["vocals", "drums", "bass", "guitars"]}
        # Session 1: up to 3 unique questions, never the same twice
        seen = []
        for _ in range(4):
            q = GD.next_question("remix", "", ctx, session="r1", home=self.home)
            if q is not None:
                seen.append(q["id"])
        self.assertEqual(len(seen), 3)
        self.assertEqual(len(set(seen)), 3)
        GD.finished("remix", "r1", ctx["has"], home=self.home)
        GD.finished("remix", "r2", ctx["has"], home=self.home)
        GD.finished("remix", "r3", ctx["has"], home=self.home)
        self.assertEqual(GD.sessions("remix", self.home), 3)
        # 4th remix with nothing new -> None
        self.assertIsNone(GD.next_question("remix", "", ctx, session="r4", home=self.home))
        # Unless request touches an unknown taste (effects) without already answering it
        q_new = GD.next_question("remix", "do something with the fx into the chorus", ctx, session="r4", home=self.home)
        self.assertIsNotNone(q_new)
        self.assertEqual(q_new["id"], "remix_effects")
        # Or there is only one finished mix
        q_one = GD.next_question("remix", "", {"one_file": True}, session="r5", home=self.home)
        self.assertIsNotNone(q_one)
        self.assertEqual(q_one["id"], "remix_one_file")

    def test_decide_is_no_signal_and_stop_works_everywhere(self):
        q = GD.next_question("master", "", session="m1", home=self.home)
        self.assertIsNotNone(q)
        res = GD.answer(q["id"], "decide", session="m1", home=self.home)
        self.assertFalse(res["kept"])
        self.assertEqual(TM.events(self.home), [])

        # Answer with stop -> turns off everywhere at once
        q2 = GD.next_question("master", "", session="m1", home=self.home)
        self.assertIsNotNone(q2)
        res_stop = GD.answer(q2["id"], "stop", session="m1", home=self.home)
        self.assertEqual(res_stop["chosen"], "stop")
        self.assertFalse(GD.on(self.home))
        self.assertFalse(TM.settings(self.home)["guide"])
        self.assertIsNone(GD.next_question("remix", "", session="r1", home=self.home))
        self.assertIsNone(GD.next_question("generate", "", session="g1", home=self.home))

    def test_existing_user_counts_start_from_visible_history_and_news_shown_once(self):
        chats = AM.chats_dir(Path(os.environ["HYPNOMIX_APP_HOME"]))
        chats.mkdir(parents=True, exist_ok=True)
        for i in range(3):
            (chats / f"chat{i}.json").write_text("{}", encoding="utf-8")
        self.assertEqual(GD.sessions("mix", self.home), 3)
        self.assertIsNone(GD.next_question("mix", "", session="x1", home=self.home))
        self.assertEqual(GD.news(self.home), GD.NEWS)
        GD.told(self.home)
        self.assertEqual(GD.news(self.home), "")

    def test_assistant_prompt_token_budget_card_and_heard(self):
        with mock.patch.dict(CH.CHAT, {"id": "c1", "items": [{"kind": "user", "text": "hello there"}], "history": [], "in_studio": False}):
            self.assertEqual(GD.chat_line("", self.home), "")      # unrelated message -> 0 tokens
        with mock.patch.dict(CH.CHAT, {"id": "c2", "items": [{"kind": "user", "text": "master this track for streaming"}], "history": [], "in_studio": False}):
            line = GD.chat_line("", self.home)
            self.assertIn("master_loud", line)
            self.assertLess(len(line), 900)
            block = AM.memory_prompt_block(home=self.home)
            self.assertIn("master_loud", block)
            self.assertLessEqual(len(block), AM.MAX_MEMORY_PROMPT_CHARS)
            # Tool card flow
            asked_args = []
            def fake_ask(cmd, args, **kw):
                asked_args.append((cmd, args, kw))
                return "open"
            out = GD.chat_tool("master_loud", fake_ask)
            self.assertIn("Open", out)
            self.assertEqual(asked_args[0][0], "guide")
            self.assertEqual(len(asked_args[0][2]["options"]), 5)  # 3 options + You decide + Stop asking me

    def test_cli_and_mcp_guide_keep_agent_mark_and_only_the_person_stops_everywhere(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8")
        r = subprocess.run([sys.executable, "-m", "hypnomix.cli", "guide", "next", "--kind", "remix", "--json"],
                           env=env, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        q = json.loads(r.stdout)["question"]
        self.assertIsNotNone(q)
        opt_id = q["options"][0]["id"]
        r2 = subprocess.run([sys.executable, "-m", "hypnomix.cli", "guide", "answer", q["id"], opt_id, "--json"],
                            env=env, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        evs = TM.events(self.home)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["source"], "agent")               # outside agent keeps mark 'agent'

        # guide_answer("stop") over MCP ends that session's questions; it never touches the person's own switch
        meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {},
                "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"}}
        req1 = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "guide_next", "arguments": {"kind": "master"}, "_meta": meta}}
        p1 = subprocess.run([sys.executable, "-m", "hypnomix.cli", "mcp"], env=env, cwd=ROOT,
                            input=(json.dumps(req1) + "\n").encode("utf-8"), capture_output=True, timeout=60)
        q_mcp = json.loads(json.loads(p1.stdout.decode("utf-8"))["result"]["content"][0]["text"])["question"]
        self.assertIsNotNone(q_mcp)

        req2 = {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "guide_answer", "arguments": {"id": q_mcp["id"], "choice": "stop"}, "_meta": meta}}
        p2 = subprocess.run([sys.executable, "-m", "hypnomix.cli", "mcp"], env=env, cwd=ROOT,
                            input=(json.dumps(req2) + "\n").encode("utf-8"), capture_output=True, timeout=60)
        self.assertFalse(json.loads(p2.stdout.decode("utf-8"))["result"]["isError"])
        self.assertTrue(TM.settings(self.home)["guide"])
        r4 = subprocess.run([sys.executable, "-m", "hypnomix.cli", "guide", "next", "--kind", "master", "--json"],
                            env=env, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertIsNone(json.loads(r4.stdout)["question"])
        # The command that says it by name switches the questions off everywhere
        r5 = subprocess.run([sys.executable, "-m", "hypnomix.cli", "guide", "stop", "--json"],
                            env=env, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r5.returncode, 0, r5.stderr)
        r3 = subprocess.run([sys.executable, "-m", "hypnomix.cli", "guide", "next", "--kind", "remix", "--json"],
                            env=env, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertIsNone(json.loads(r3.stdout)["question"])


if __name__ == "__main__":
    unittest.main()
