"""Tests for hypnomix.app.daw_remix and dubstep/gate extensions in daw_generate."""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock
import gzip
import math
import struct
import wave
import xml.etree.ElementTree as ET
from pathlib import Path


from hypnomix.app import daw_generate as DG
from hypnomix.app import daw_remix as DR
from hypnomix.project import als as ALS


# ---------------------------------------------------------------------------
# 9. Real Full-Song Harmonic Scanner, Drum Groove Extractor & Groove Modes
# ---------------------------------------------------------------------------

def _midi_to_hz(midi_note: int) -> float:
    return 440.0 * (2.0 ** ((midi_note - 69) / 12.0))


def _write_mono_wav(path: Path, samples, sr: int = 22050) -> None:
    import numpy as np

    clipped = np.clip(samples, -1.0, 1.0)
    pcm = (clipped * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


class DawRemixTests(unittest.TestCase):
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
    # 1. Strict REAPER Gate (`is_generative_allowed`)
    # ---------------------------------------------------------------------------

    def test_is_generative_allowed_explicit_daws(self):
        assert DR.is_generative_allowed("reaper") == (False, "reaper")
        assert DR.is_generative_allowed("REAPER") == (False, "reaper")
        assert DR.is_generative_allowed("ardour") == (True, "ardour")
        assert DR.is_generative_allowed("studio") == (True, "ardour")
        assert DR.is_generative_allowed("live") == (True, "live")
        assert DR.is_generative_allowed("ableton") == (True, "live")

    def test_is_generative_allowed_reads_prefs_and_defaults_to_ardour(self):
        from hypnomix.workflow import prefs as P

        self._setattr(P, "daw", lambda: "reaper")
        assert DR.is_generative_allowed() == (False, "reaper")
        assert DG.is_generative_allowed() == (False, "reaper")

        self._setattr(P, "daw", lambda: "live")
        assert DR.is_generative_allowed() == (True, "live")

        self._setattr(P, "daw", lambda: "")
        assert DR.is_generative_allowed() == (True, "ardour")

    # ---------------------------------------------------------------------------
    # 2. Genre Registry & Status
    # ---------------------------------------------------------------------------

    def test_genre_profiles_dubstep_enabled_and_future_genres_placeholder(self):
        assert "dubstep" in DR.GENRE_PROFILES
        dub = DR.GENRE_PROFILES["dubstep"]
        assert dub["enabled"] is True
        assert dub["default_substyle"] == "melodic_chill"

        expected_subs = {
            "melodic_chill": 140,
            "deep_atmospheric": 140,
            "future_bass": 145,
            "heavy_brostep": 150,
        }
        for sub_id, bpm in expected_subs.items():
            assert sub_id in dub["substyles"]
            assert dub["substyles"][sub_id]["bpm"] == bpm
        self.assertAlmostEqual(dub["substyles"]["melodic_chill"]["preserve_default"], 0.80, delta=1e-6 * max(1.0, abs(0.80)))

        for future_id in (
            "house", "dnb", "lofi", "synthwave", "trap", "ambient",
            "rock", "alternative", "country", "jazz", "pop", "rnb", "funk", "metal", "hiphop",
        ):
            assert future_id in DR.GENRE_PROFILES
            assert DR.GENRE_PROFILES[future_id]["enabled"] is True
            assert DR.GENRE_PROFILES[future_id]["coming_soon"] is False

    def test_get_remix_status_for_studio_live_and_reaper(self):
        st_studio = DR.get_remix_status("ardour")
        assert st_studio["ok"] is True
        assert st_studio["allowed"] is True
        assert st_studio["active_daw"] == "ardour"
        assert st_studio["disabled_for_daw"] is None
        assert st_studio["default_genre"] == "sample_flip"
        assert st_studio["default_substyle"] == "psych_breakbeat"
        assert st_studio["engines"] == ["daw_native", "hybrid", "audio_accompaniment"]
        assert st_studio["defaults"]["daw_target"] == "studio"

        st_live = DR.get_remix_status("live")
        assert st_live["allowed"] is True
        assert st_live["active_daw"] == "live"
        assert st_live["defaults"]["daw_target"] == "live"

        st_reaper = DR.get_remix_status("reaper")
        assert st_reaper["ok"] is True
        assert st_reaper["allowed"] is False
        assert st_reaper["active_daw"] == "reaper"
        assert st_reaper["disabled_for_daw"] == "reaper"

    # ---------------------------------------------------------------------------
    # 3. Synth & AI Model Palette Scanner
    # ---------------------------------------------------------------------------

    def test_scan_synth_palette_detects_plugins_and_models(self):
        tmp_path = self._tmp()
        vst3_dir = tmp_path / "VST3"
        au_dir = tmp_path / "Components"
        apps_dir = tmp_path / "Applications"
        models_dir = tmp_path / "models"
        for d in (vst3_dir, au_dir, apps_dir, models_dir):
            d.mkdir()

        (vst3_dir / "Surge XT.vst3").mkdir()
        (vst3_dir / "ValhallaSupermassive.vst3").mkdir()
        (au_dir / "FILT-R.component").mkdir()
        (apps_dir / "Ableton Live 12 Suite.app").mkdir()

        tf_dir = models_dir / "tangoflux"
        tf_dir.mkdir()
        (tf_dir / "weights.safetensors").write_bytes(b"mock")

        pal = DR.scan_synth_palette(
            plugin_dirs=[vst3_dir, au_dir],
            apps_dir=apps_dir,
            models_dir=models_dir,
        )
        assert "Ableton Live 12 Suite" in pal["installed_synths"]
        assert "Surge XT" in pal["installed_synths"]
        assert "ValhallaSupermassive" in pal["installed_synths"]
        assert "FILT-R" in pal["installed_synths"]
        assert "Vital" not in pal["installed_synths"]

        synth_names = {s["name"] for s in pal["synths"]}
        for expected in (
            "Ableton Live 12 Suite", "Surge XT", "Equator2", "Vital",
            "BassRift", "ValhallaSupermassive", "FILT-R", "GATE-12",
        ):
            assert expected in synth_names

        model_names = {m["name"] for m in pal["ai_models"]}
        assert {"ACE-Step 1.5", "TangoFlux", "Stable Audio Open", "MusicGen-Melody"} <= model_names
        assert "TangoFlux" in pal["ready_models"]

    # ---------------------------------------------------------------------------
    # 4. Song Analysis (Metadata Fallback & WAV Audio)
    # ---------------------------------------------------------------------------

    def test_analyze_song_metadata_fallback(self):
        # Real session BPM supplied without conform_tempo defaults to conform_tempo=False (locks to real BPM)
        res = DR.analyze_song({"bpm": 128, "root": "F#", "scale": "Minor", "bars": 32})
        assert res["ok"] is True
        assert res["source"] == "metadata"
        assert res["detected_from_audio"] is False
        bp = res["blueprint"]
        assert bp["bpm"] == 128.0
        assert bp["target_bpm"] == 128.0
        assert bp["root"] == "F#"
        assert bp["scale"] == "Minor"
        assert bp["bars"] == 32
        assert len(bp["chords"]) == 32
        assert len(bp["bar_chords"]) == 32

        # Explicit conform_tempo=True snaps target_bpm to the substyle's 140 BPM
        res_conf = DR.analyze_song({"bpm": 128, "root": "F#", "scale": "Minor", "bars": 32, "conform_tempo": True})
        assert res_conf["blueprint"]["target_bpm"] == 140.0

        roles = [s["role"] for s in bp["sections"]]
        assert "intro" in roles
        assert "buildup" in roles
        assert "drop" in roles
        assert "breakdown" in roles
        assert bp["sections"][0]["start_bar"] == 0
        assert bp["sections"][-1]["end_bar"] == 32

    def test_analyze_song_real_wav_file(self):
        tmp_path = self._tmp()
        wav_path = tmp_path / "test_loop.wav"
        sr = 22050
        dur = 2.0
        n_samples = int(sr * dur)
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            frames = bytearray()
            for i in range(n_samples):
                val = int(12000 * math.sin(2.0 * math.pi * 220.0 * i / sr))
                frames.extend(struct.pack("<h", val))
            wf.writeframes(bytes(frames))

        res = DR.analyze_song({"audio_path": str(wav_path), "bpm": 120, "bars": 16})
        assert res["ok"] is True
        assert res["detected_from_audio"] is True
        bp = res["blueprint"]
        assert bp["target_bpm"] == 120.0
        assert bp["bars"] >= 8
        assert len(bp["sections"]) >= 1
        assert len(bp["chords"]) == bp["bars"]
        assert len(bp["bar_chords"]) == bp["bars"]

    # ---------------------------------------------------------------------------
    # 5. Build Remix (All 4 Sub-styles, Automation, DAW Chains, Hybrid AI)
    # ---------------------------------------------------------------------------

    def test_build_remix_all_dubstep_substyles(self):
        for substyle in ["melodic_chill", "deep_atmospheric", "future_bass", "heavy_brostep"]:
            with self.subTest(substyle=substyle):
                res = DR.build_remix({
                    "genre": "dubstep",
                    "substyle": substyle,
                    "root": "A",
                    "scale": "Minor",
                    "bars": 32,
                    "preserve_amount": 80,
                    "keep_stems": {"vocals": True, "other": True, "bass": False, "drums": False},
                    "wobble_rate": "dynamic",
                    "daw_target": "studio",
                })
                assert res["ok"] is True
                assert res["substyle"] == substyle
                self.assertAlmostEqual(res["preferences"]["preserve_amount"], 0.80, delta=1e-6 * max(1.0, abs(0.80)))

                track_names = [t["name"] for t in res["tracks"]]
                assert track_names == [
                    "Dubstep Drums",
                    "Mono Sub-Bass",
                    "Melodic Wobble Bass",
                    "Atmospheric Pad",
                    "Risers & FX",
                ]
                for tr in res["tracks"]:
                    assert tr["kind"] == "midi"
                    assert len(tr["notes"]) > 0
                    for n in tr["notes"]:
                        assert 0 <= n["pitch"] <= 127
                        assert n["dur"] > 0
                        assert 1 <= n["vel"] <= 127

                # Mono Sub-Bass stays in clean sub octave 1-2 (MIDI 26..42 => 36.7-92.5 Hz, within 35-95 Hz)
                sub_tr = next(t for t in res["tracks"] if t["name"] == "Mono Sub-Bass")
                assert sub_tr["mono"] is True
                assert sub_tr["crossover_hz"] == 110
                assert sub_tr["lowpass_hz"] == 110
                assert all(26 <= n["pitch"] <= 42 for n in sub_tr["notes"])
                # Strictly mono: no overlapping notes
                for a, b in zip(sub_tr["notes"], sub_tr["notes"][1:]):
                    assert a["start"] + a["dur"] <= b["start"] + 1e-4

                # Top-level convenience fields & sorted clamped notes on every track
                assert res["bars"] == res["blueprint"]["bars"] == 32
                assert res["target_bpm"] == res["blueprint"]["target_bpm"]
                assert res["sections"] == res["blueprint"]["sections"]
                max_start = res["bars"] * 4.0 - 0.125
                for tr in res["tracks"]:
                    keys = [(n["start"], n["pitch"]) for n in tr["notes"]]
                    assert keys == sorted(keys)
                    assert all(0.0 <= n["start"] <= max_start for n in tr["notes"])
                    assert tr.get("preset_hints")

                # Verify all 5 continuous automation curves are time-ordered
                auto = res["automation"]
                for cname in ("filter_cutoff_hz", "reverb_wash_send", "sidechain_duck_db", "wobble_lfo_rate", "riser_gain"):
                    curve = auto[cname]
                    assert len(curve) >= 2
                    beats = [pt["beat"] for pt in curve]
                    assert beats == sorted(beats)
                    assert all("beat" in pt and "value" in pt for pt in curve)

    def test_build_remix_daw_device_recommendations(self):
        res_ableton = DR.build_remix({"daw_target": "ableton", "bars": 16})
        ableton_devs = {d for lst in res_ableton["devices"].values() for d in lst}
        assert {"Wavetable", "Operator", "Auto Filter", "Hybrid Reverb", "Compressor", "Drum Rack"} <= ableton_devs

        res_studio = DR.build_remix({"daw_target": "studio", "bars": 16})
        studio_devs = {d for lst in res_studio["devices"].values() for d in lst}
        assert {"Surge XT", "Equator2", "ValhallaSupermassive", "FILT-R", "GATE-12"} <= studio_devs

    def test_build_remix_hybrid_and_audio_accompaniment_highpass_and_fallback(self):
        tmp_path = self._tmp()
        self._setenv("HYPNOMIX_HOME", str(tmp_path / "empty_home"))

        res_hyb = DR.build_remix({"engine_mode": "hybrid", "bars": 16})
        plan_hyb = res_hyb["audio_accompaniment"]
        assert plan_hyb["requested_mode"] == "hybrid"
        assert plan_hyb["highpass_hz"] == 120
        assert plan_hyb["fallback_to_daw_native"] is True
        assert len(plan_hyb["assets"]) >= 1
        assert all(a["highpass_hz"] == 120 for a in plan_hyb["assets"])

        res_acc = DR.build_remix({"engine_mode": "audio_accompaniment", "bars": 16})
        plan_acc = res_acc["audio_accompaniment"]
        assert plan_acc["requested_mode"] == "audio_accompaniment"
        assert plan_acc["highpass_hz"] == 120
        assert plan_acc["fallback_to_daw_native"] is True
        assert any(a["kind"] == "ai_accompaniment_stem" for a in plan_acc["assets"])

    def test_build_remix_all_seven_genres_and_unknown_fallback(self):
        fb = DR.build_remix({"genre": "polka_metal", "bars": 8})
        assert fb["ok"] is True and fb["genre"] == "dubstep"

        from hypnomix.app import daw_palette as DP
        all_16 = (
            "dubstep", "house", "dnb", "lofi", "synthwave", "trap", "ambient",
            "rock", "alternative", "country", "jazz", "pop", "rnb", "funk", "metal", "hiphop",
        )
        for gid in all_16:
            res = DR.build_remix({"genre": gid, "bars": 16, "root": "A", "scale": "Minor"})
            assert res["ok"] is True
            assert res["genre"] == gid
            assert len(res["tracks"]) == 5
            assert all(len(t["notes"]) > 0 for t in res["tracks"])
            rec = DP.recommend_for_genre(gid, daw_target="studio", installed={"plugins": [], "models": {}, "ableton_edition": None})
            assert rec["genre"] == gid
            assert len(rec["missing_free_recommendations"]) >= 3
            assert all(m.get("url") and m.get("name") for m in rec["missing_free_recommendations"])

    # ---------------------------------------------------------------------------
    # 6. Ableton Live .als Exporter
    # ---------------------------------------------------------------------------

    def test_export_ableton_als_valid_xml_never_overwrites_and_roundtrips(self):
        tmp_path = self._tmp()
        out_file = tmp_path / "my_dubstep_remix.als"
        res1 = DR.export_ableton_als({
            "song_name": "Midnight Rain",
            "substyle": "melodic_chill",
            "target_bpm": 140,
            "root": "A",
            "scale": "Minor",
            "bars": 32,
            "output_path": str(out_file),
        })
        assert res1["ok"] is True
        assert res1["daw_target"] == "live"
        assert res1["tracks_written"] == 5
        assert res1["automation_points"] > 0
        assert Path(res1["path"]) == out_file
        assert out_file.exists()

        # Exporting again to the same requested path must NOT overwrite the existing file
        res2 = DR.export_ableton_als({
            "substyle": "melodic_chill",
            "bars": 16,
            "output_path": str(out_file),
        })
        assert res2["ok"] is True
        assert Path(res2["path"]) != out_file
        assert Path(res2["path"]).exists()

        # Validate gzipped XML structure
        with gzip.open(out_file, "rb") as gz:
            root = ET.fromstring(gz.read())
        assert root.tag == "Ableton"
        tempo_val = float(root.find(".//Tempo/Manual").get("Value"))
        self.assertAlmostEqual(tempo_val, 140.0, delta=1e-6 * max(1.0, abs(140.0)))

        locators = root.findall(".//Locators/Locators/Locator")
        loc_names = [loc.find("./Name").get("Value") for loc in locators]
        assert "Intro" in loc_names
        assert "Buildup" in loc_names
        assert "Drop" in loc_names
        assert "Breakdown" in loc_names

        midi_tracks = root.findall(".//Tracks/MidiTrack")
        assert len(midi_tracks) == 5
        note_events = root.findall(".//MidiNoteEvent")
        assert len(note_events) > 20
        float_events = root.findall(".//AutomationEnvelopes//FloatEvent")
        assert len(float_events) == res1["automation_points"]

        # Round-trip through hypnomix.project.als.read()
        proj = ALS.read(out_file)
        assert proj.daw == "live"
        self.assertAlmostEqual(proj.tempo, 140.0, delta=1e-6 * max(1.0, abs(140.0)))
        assert len(proj.tracks) == 5
        assert any(tr.envelopes for tr in proj.tracks)

    # ---------------------------------------------------------------------------
    # 7. daw_generate Extensions (dubstep style, gate, TangoFlux & ACE-Step 1.5)
    # ---------------------------------------------------------------------------

    def test_daw_generate_dubstep_style_and_status(self):
        assert "dubstep" in DG.STYLES
        assert DG.STYLES["dubstep"]["bpm"] == 140

        gen = DG.generate({"mode": "song", "style": "dubstep", "root": "A", "scale": "Minor", "bars": 8})
        assert gen["ok"] is True
        assert gen["style"] == "dubstep"
        assert gen["bpm"] == 140.0
        assert len(gen["takes"]) == 3
        drums = next(t for t in gen["takes"][0]["tracks"] if t["instrument"] == "drums")
        assert any(n["pitch"] == 36 for n in drums["notes"])
        assert any(n["pitch"] == 38 for n in drums["notes"])

        st = DG.get_status("ardour")
        assert st["allowed"] is True
        assert st["disabled_for_daw"] is None
        eng_by_id = {e["id"]: e for e in st["engines"]}
        assert "ACE-Step 1.5" in eng_by_id["ace-step"]["name"]
        assert "tangoflux" in eng_by_id
        assert "TangoFlux" in eng_by_id["tangoflux"]["name"]

        st_reaper = DG.get_status("reaper")
        assert st_reaper["allowed"] is False
        assert st_reaper["disabled_for_daw"] == "reaper"

    # ---------------------------------------------------------------------------
    # 8. Pro Melodic Dubstep Sound Design, Automation, Multi-Genre & Palette
    # ---------------------------------------------------------------------------

    def test_open_spread_voicings_strum_and_velocity_shaping(self):
        res = DR.build_remix({
            "genre": "dubstep",
            "substyle": "melodic_chill",
            "root": "A",
            "scale": "Minor",
            "bars": 32,
        })
        pad = next(t for t in res["tracks"] if t["name"] == "Atmospheric Pad")
        assert pad["voicing_style"] == "open_spread_7th_9th_sus2"
        assert pad["highpass_hz"] == 120

        # Inspect bar 0 chord (intro) and first drop bar chord
        drop_sec = next(s for s in res["sections"] if s["role"] == "drop")
        for bar_start in (0.0, drop_sec["start_beat"]):
            chord_notes = [n for n in pad["notes"] if bar_start <= n["start"] < bar_start + 1.0]
            assert len(chord_notes) >= 5
            pitches = [n["pitch"] for n in chord_notes]
            # Spread across 2-3 octaves (>= 24 semitones), NOT cramped root-position triads
            assert max(pitches) - min(pitches) >= 24

            # 10-20 ms upward strum (+0.025-0.05 beat stagger)
            by_start = sorted(chord_notes, key=lambda x: (x["start"], x["pitch"]))
            diffs = [round(by_start[i + 1]["start"] - by_start[i]["start"], 4) for i in range(len(by_start) - 1)]
            assert all(0.025 <= d <= 0.05 for d in diffs)

            # Expressive velocity shaping: top-line melody brighter than low anchor
            assert by_start[-1]["vel"] > by_start[0]["vel"]

    def test_four_bar_buildup_acceleration_and_pre_drop_vacuum(self):
        res = DR.build_remix({
            "genre": "dubstep",
            "substyle": "melodic_chill",
            "root": "A",
            "scale": "Minor",
            "bars": 32,
        })
        buildup = next(s for s in res["sections"] if s["role"] == "buildup")
        drop = next(s for s in res["sections"] if s["role"] == "drop")
        assert buildup["bars"] == 4

        drums = next(t for t in res["tracks"] if t["name"] == "Dubstep Drums")["notes"]
        sub = next(t for t in res["tracks"] if t["name"] == "Mono Sub-Bass")["notes"]
        wobble = next(t for t in res["tracks"] if t["name"] == "Melodic Wobble Bass")
        assert wobble["highpass_hz"] == 110
        assert wobble["crossover_hz"] == 110

        # Check 4-bar snare acceleration: Bar 1-2 (1 snare/bar) -> Bar 3 (8th-note = 8) -> Bar 4 (16th + 32nd = 16)
        b0 = buildup["start_beat"]
        bar_snares = [
            [n for n in drums if n["pitch"] == 38 and (b0 + k * 4.0) <= n["start"] < (b0 + (k + 1) * 4.0)]
            for k in range(4)
        ]
        assert len(bar_snares[0]) == 1
        assert len(bar_snares[1]) == 1
        assert len(bar_snares[2]) == 8
        assert len(bar_snares[3]) == 16
        # Rising velocity across the 4-bar snare roll (55..125)
        assert bar_snares[0][0]["vel"] < bar_snares[2][0]["vel"] < bar_snares[3][-1]["vel"]
        assert 50 <= bar_snares[0][0]["vel"] <= 75
        assert 115 <= bar_snares[3][-1]["vel"] <= 125

        # STRICT 1-beat pre-drop vacuum: last beat of buildup [end_beat - 1.0, end_beat) is silent on drums & bass
        vac_start = buildup["end_beat"] - 1.0
        vac_end = buildup["end_beat"]
        assert not [n for n in drums if vac_start <= n["start"] < vac_end]
        assert not [n for n in sub if vac_start <= n["start"] < vac_end]
        assert not [n for n in wobble["notes"] if vac_start <= n["start"] < vac_end]
        assert all(n["start"] + n["dur"] <= vac_start + 1e-4 for n in wobble["notes"] if n["start"] < vac_start)

        # Drop half-time checks: snare (38) EXCLUSIVELY on beat 3 (2.0), kick on beat 1 (0.0) + ghost, ghost perc vel 30-55
        d0 = drop["start_beat"]
        d1 = drop["end_beat"]
        drop_drums = [n for n in drums if d0 <= n["start"] < d1]
        drop_snares = [n for n in drop_drums if n["pitch"] == 38]
        assert len(drop_snares) == drop["bars"]
        assert all(abs((n["start"] % 4.0) - 2.0) < 1e-4 for n in drop_snares)

        drop_kicks = [n for n in drop_drums if n["pitch"] == 36]
        kick_beats = {round(n["start"] % 4.0, 2) for n in drop_kicks}
        assert 0.0 in kick_beats
        assert 1.5 in kick_beats or 3.25 in kick_beats

        ghost_perc = [n for n in drop_drums if n["pitch"] in (37, 44, 54)]
        assert len(ghost_perc) > 0
        assert all(30 <= n["vel"] <= 55 for n in ghost_perc)

        # Wobble bass pairs long sustained call notes (>=1.9 beats) with faster call-and-response fills (>=1.0 beat)
        drop_wob = [n for n in wobble["notes"] if d0 <= n["start"] < d1]
        wob_beats = {round(n["start"] % 4.0, 2) for n in drop_wob}
        assert 0.0 in wob_beats
        assert any(n["dur"] >= 3.5 for n in drop_wob)
        assert all(n["dur"] >= 1.0 for n in drop_wob)

    def test_washout_to_hard_cut_automation_curves(self):
        res = DR.build_remix({
            "genre": "dubstep",
            "substyle": "melodic_chill",
            "bars": 32,
        })
        buildup = next(s for s in res["sections"] if s["role"] == "buildup")
        drop = next(s for s in res["sections"] if s["role"] == "drop")
        auto = res["automation"]

        # filter_cutoff_hz: 180 Hz -> 2400 Hz during buildup, snaps open on Drop Beat 1
        filt = auto["filter_cutoff_hz"]
        b_filt = [pt for pt in filt if buildup["start_beat"] <= pt["beat"] < buildup["end_beat"]]
        self.assertAlmostEqual(b_filt[0]["value"], 180.0, delta=1e-6 * max(1.0, abs(180.0)))
        self.assertAlmostEqual(b_filt[-1]["value"], 2400.0, delta=1e-6 * max(1.0, abs(2400.0)))
        drop_filt = next(pt for pt in filt if abs(pt["beat"] - drop["start_beat"]) < 1e-4)
        assert drop_filt["value"] >= 14000.0

        # reverb_wash_send: 0.05 -> 0.72 across buildup, HARD-CUTS to 0.0 on Drop Beat 1!
        wash = auto["reverb_wash_send"]
        b_wash = [pt for pt in wash if buildup["start_beat"] <= pt["beat"] < buildup["end_beat"]]
        self.assertAlmostEqual(b_wash[0]["value"], 0.05, delta=1e-6 * max(1.0, abs(0.05)))
        self.assertAlmostEqual(b_wash[-1]["value"], 0.72, delta=1e-6 * max(1.0, abs(0.72)))
        drop_wash = next(pt for pt in wash if abs(pt["beat"] - drop["start_beat"]) < 1e-4)
        self.assertAlmostEqual(drop_wash["value"], 0.0, delta=1e-6 * max(1.0, abs(0.0)))

        # sidechain_duck_db: tight -10 dB ducking aligned to drop kick (beat 1) & snare (beat 3)
        duck = auto["sidechain_duck_db"]
        d0 = drop["start_beat"]
        kick_duck = next(pt for pt in duck if abs(pt["beat"] - d0) < 1e-4)
        snare_duck = next(pt for pt in duck if abs(pt["beat"] - (d0 + 2.0)) < 1e-4)
        self.assertAlmostEqual(kick_duck["value"], -10.0, delta=1e-6 * max(1.0, abs(-10.0)))
        assert snare_duck["value"] <= -8.0

        # riser_gain: ramps in buildup, hard-cuts to 0.0 on Drop Beat 1
        riser = auto["riser_gain"]
        b_riser = [pt for pt in riser if buildup["start_beat"] <= pt["beat"] < buildup["end_beat"]]
        self.assertAlmostEqual(b_riser[0]["value"], 0.05, delta=1e-6 * max(1.0, abs(0.05)))
        self.assertAlmostEqual(b_riser[-1]["value"], 1.0, delta=1e-6 * max(1.0, abs(1.0)))
        drop_riser = next(pt for pt in riser if abs(pt["beat"] - drop["start_beat"]) < 1e-4)
        self.assertAlmostEqual(drop_riser["value"], 0.0, delta=1e-6 * max(1.0, abs(0.0)))

    def test_multi_genre_profiles_complete_for_future_flag_flip(self):
        enabled = [gid for gid, g in DR.GENRE_PROFILES.items() if g["enabled"]]
        all_19 = [
            "dubstep", "house", "dnb", "lofi", "synthwave", "trap", "ambient",
            "rock", "alternative", "country", "jazz", "pop", "rnb", "funk", "metal", "hiphop",
            "sample_flip", "organic_indie", "astral_trance",
        ]
        assert enabled == all_19

        for gid in all_19:
            g = DR.GENRE_PROFILES[gid]
            assert isinstance(g["bpm_range"], list) and len(g["bpm_range"]) == 2
            assert g["bpm_range"][0] <= g["default_bpm"] <= g["bpm_range"][1]
            assert isinstance(g["drum_grid"], dict) and "kick_beats" in g["drum_grid"]
            assert isinstance(g["swing_pct"], (int, float))
            assert isinstance(g["bass_crossover_hz"], int) and 70 <= g["bass_crossover_hz"] <= 130
            assert isinstance(g["voicing_style"], str) and g["voicing_style"]
            assert isinstance(g["plugin_roles"], dict) and "sub_bass" in g["plugin_roles"]
            assert isinstance(g["substyles"], dict) and len(g["substyles"]) >= 1

    def test_palette_report_integration_in_status_and_build(self):
        # Verify both live/fallback and custom daw_palette report wiring
        class _FakePalette:
            @staticmethod
            def get_full_palette_report(genre_id="dubstep", daw_target="ardour", installed=None):
                rec = {
                    "genre": genre_id,
                    "daw_target": daw_target,
                    "selected_chain": {
                        "chords_pad": {
                            "plugin": "Equator2",
                            "tier": "licensed",
                            "installed": True,
                            "beats_free": True,
                            "why": "MPE atmospheric pad",
                            "preset_hint": "Cosmic Spread Pad",
                        },
                        "mid_bass": {
                            "plugin": "BassRift",
                            "tier": "licensed",
                            "installed": True,
                            "beats_free": True,
                            "why": "Mono sub / wide mid bass splitter",
                            "preset_hint": "110 Hz Split Reese",
                        },
                    },
                    "licensed_upgrades": [
                        {"role": "mid_bass", "plugin": "BassRift", "replaces": "Surge XT", "why": "Pro bass split"}
                    ],
                    "missing_free_recommendations": [
                        {
                            "id": "vital",
                            "name": "Vital",
                            "role": "mid_bass",
                            "license": "Free/GPLv3",
                            "url": "https://vital.audio",
                            "why": "Spectral wavetable wobble synth",
                        }
                    ],
                    "summary": "Pro Studio chain with Equator2 and BassRift.",
                }
                return {
                    "synths": [],
                    "models": {},
                    "licensed_installed": ["Equator2", "BassRift"],
                    "free_installed": ["Surge XT"],
                    "recommendation": rec,
                    "all_genres_coverage": {},
                }

        self._setattr(DR, "DP", _FakePalette)

        st = DR.get_remix_status("ardour")
        assert "palette_report" in st
        pr = st["palette_report"]
        for key in ("licensed_upgrades", "missing_free_recommendations", "selected_chain", "summary"):
            assert key in pr
        assert pr["licensed_upgrades"][0]["plugin"] == "BassRift"
        assert pr["missing_free_recommendations"][0]["name"] == "Vital"

        res = DR.build_remix({"genre": "dubstep", "daw_target": "studio", "bars": 16,
                              "instrument_actions": {"bass": "replace"}})
        assert "palette_report" in res
        assert res["palette_report"]["summary"] == "Pro Studio chain with Equator2 and BassRift."
        wob = next(t for t in res["tracks"] if t["name"] == "Melodic Wobble Bass")
        assert wob["devices"][0] == "BassRift"
        assert wob["preset_hints"]["BassRift"] == "110 Hz Split Reese"
        pad = next(t for t in res["tracks"] if t["name"] == "Atmospheric Pad")
        assert pad["devices"][0] == "Equator2"
        assert pad["preset_hints"]["Equator2"] == "Cosmic Spread Pad"

    def test_analyze_song_real_harmonic_chords_key_rest_and_sections(self):
        tmp_path = self._tmp()
        import numpy as np

        sr = 22050
        bpm = 120.0
        bar_sec = 4.0 * 60.0 / bpm  # 2.0 sec/bar
        bar_n = int(round(sr * bar_sec))

        # 8-bar progression in F# Minor with clear energy arc and a silent rest bar (bar 6)
        # MIDI: F#3=54, A3=57, C#4=61 | D3=50, F#3=54, A3=57 | E3=52, G#3=56, B3=59
        bar_specs = [
            ([42, 54, 57, 61, 66], 0.25),  # Bar 0: F#m (intro quiet)
            ([42, 54, 57, 61, 66], 0.28),  # Bar 1: F#m (intro quiet)
            ([38, 50, 54, 57, 62], 0.55),  # Bar 2: D   (buildup med)
            ([40, 52, 56, 59, 64], 0.62),  # Bar 3: E   (buildup med)
            ([42, 54, 57, 61, 66], 0.95),  # Bar 4: F#m (drop loud!)
            ([38, 50, 54, 57, 62], 0.95),  # Bar 5: D   (drop loud!)
            ([], 0.0),                      # Bar 6: silence -> rest!
            ([42, 54, 57, 61, 66], 0.25),  # Bar 7: F#m (outro quiet)
        ]

        t_bar = np.arange(bar_n, dtype=np.float64) / sr
        chunks = []
        for midi_notes, amp in bar_specs:
            if not midi_notes or amp <= 0.0:
                chunks.append(np.zeros(bar_n, dtype=np.float64))
                continue
            sig = np.zeros(bar_n, dtype=np.float64)
            for m in midi_notes:
                f = _midi_to_hz(m)
                sig += np.sin(2.0 * np.pi * f * t_bar) + 0.25 * np.sin(2.0 * np.pi * 2.0 * f * t_bar)
            sig /= max(1.0, float(np.max(np.abs(sig))))
            chunks.append(sig * amp)

        full = np.concatenate(chunks)
        wav_path = tmp_path / "fsharp_minor_song.wav"
        _write_mono_wav(wav_path, full, sr=sr)

        res = DR.analyze_song({
            "harmonic_paths": [{"path": str(wav_path), "start_sec": 0.0, "name": "Guitar"}],
            "bpm": bpm,
        })
        assert res["ok"] is True
        assert res["source"] == "audio"
        assert res["detected_from_audio"] is True
        bp = res["blueprint"]
        assert bp["bpm"] == 120.0
        assert bp["target_bpm"] == 120.0  # conform_tempo defaults False for real session
        assert bp["bars"] == 8
        assert bp["root"] == "F#"
        assert bp["scale"] == "Minor"

        bcs = bp["bar_chords"]
        assert len(bcs) == 8
        # Bar 0 & 1: F#m (root_pc=6, min)
        assert bcs[0]["root_pc"] == 6 and bcs[0]["quality"] == "min"
        assert bcs[1]["root_pc"] == 6 and bcs[1]["quality"] == "min"
        # Bar 2: D major (root_pc=2, maj)
        assert bcs[2]["root_pc"] == 2 and bcs[2]["quality"] == "maj"
        # Bar 3: E major (root_pc=4, maj)
        assert bcs[3]["root_pc"] == 4 and bcs[3]["quality"] == "maj"
        # Bar 4: F#m, Bar 5: D
        assert bcs[4]["root_pc"] == 6 and bcs[4]["quality"] == "min"
        assert bcs[5]["root_pc"] == 2 and bcs[5]["quality"] == "maj"
        # Bar 6: silent rest!
        assert bcs[6]["quality"] == "rest"
        assert bcs[6]["tones"] == []
        # Bar 7: F#m
        assert bcs[7]["root_pc"] == 6 and bcs[7]["quality"] == "min"

        # Real energy sections: loud bars 4-5 should be classified as "drop"
        drop_secs = [s for s in bp["sections"] if s["role"] == "drop"]
        assert len(drop_secs) >= 1
        assert any(s["start_bar"] <= 4 < s["end_bar"] for s in drop_secs)

    def test_analyze_song_extracts_drum_kicks_snares_and_swing(self):
        tmp_path = self._tmp()
        import numpy as np
        from scipy.signal import butter, sosfilt

        sr = 22050
        bpm = 120.0
        bars = 4
        beat_sec = 60.0 / bpm  # 0.5 sec/beat
        total_n = int(round(bars * 4 * beat_sec * sr))
        y = np.zeros(total_n, dtype=np.float64)

        rng = np.random.default_rng(42)

        def add_kick(beat_pos: float) -> None:
            i0 = int(round(beat_pos * beat_sec * sr))
            dur_n = int(0.14 * sr)
            t = np.arange(dur_n, dtype=np.float64) / sr
            # Pitch-dropping sub kick (110 Hz -> 48 Hz, strictly <150 Hz)
            phase = 2.0 * np.pi * (48.0 * t + (62.0 / 28.0) * (1.0 - np.exp(-28.0 * t)))
            env = np.exp(-t * 22.0)
            sig = 0.95 * np.sin(phase) * env
            end = min(total_n, i0 + dur_n)
            y[i0:end] += sig[: end - i0]

        def add_snare(beat_pos: float) -> None:
            i0 = int(round(beat_pos * beat_sec * sr))
            dur_n = int(0.12 * sr)
            t = np.arange(dur_n, dtype=np.float64) / sr
            noise = rng.standard_normal(dur_n)
            sos = butter(4, [350.0 / (0.5 * sr), 2600.0 / (0.5 * sr)], btype="bandpass", output="sos")
            body = sosfilt(sos, noise)
            body /= max(1e-6, float(np.max(np.abs(body))))
            sig = 0.85 * body * np.exp(-t * 28.0)
            end = min(total_n, i0 + dur_n)
            y[i0:end] += sig[: end - i0]

        def add_hat(beat_pos: float) -> None:
            i0 = int(round(beat_pos * beat_sec * sr))
            dur_n = int(0.05 * sr)
            t = np.arange(dur_n, dtype=np.float64) / sr
            noise = rng.standard_normal(dur_n)
            sos = butter(4, 6500.0 / (0.5 * sr), btype="highpass", output="sos")
            hh = sosfilt(sos, noise)
            hh /= max(1e-6, float(np.max(np.abs(hh))))
            sig = 0.50 * hh * np.exp(-t * 60.0)
            end = min(total_n, i0 + dur_n)
            y[i0:end] += sig[: end - i0]

        for b in range(bars):
            bo = b * 4.0
            # Kicks on 0.0 and 2.5; Snares on 1.0 and 3.0; Swung hats on +0.05 offbeats
            add_kick(bo + 0.0)
            add_kick(bo + 2.5)
            add_snare(bo + 1.0)
            add_snare(bo + 3.0)
            for off in (0.30, 0.80, 1.30, 1.80, 2.30, 2.80, 3.30, 3.80):
                add_hat(bo + off)

        drum_wav = tmp_path / "user_drums.wav"
        _write_mono_wav(drum_wav, y, sr=sr)

        res = DR.analyze_song({
            "drum_paths": [{"path": str(drum_wav), "start_sec": 0.0, "name": "Drum Kit"}],
            "bpm": bpm,
            "bars": bars,
        })
        assert res["ok"] is True
        dg = res["drum_groove"]
        assert dg["has_user_drums"] is True
        assert dg["source"] == "drum_tracks"
        assert dg["total_kicks"] >= 6
        assert dg["total_snares"] >= 6
        assert len(dg["bars"]) == bars

        # Verify detected kick/snare offsets align closely with 0.0/2.5 and 1.0/3.0
        for row in dg["bars"]:
            assert any(abs(k - 0.0) < 0.12 for k in row["kicks"])
            assert any(abs(k - 2.5) < 0.12 for k in row["kicks"])
            assert any(abs(s - 1.0) < 0.12 for s in row["snares"])
            assert any(abs(s - 3.0) < 0.12 for s in row["snares"])
        # Positive swing measured from +0.05 swung hats
        assert dg["avg_offbeat_shift"] > 0.01

    def test_build_remix_locks_bass_and_pad_to_bar_chords_and_rests(self):
        bar_chords = [
            {"bar": 0, "root_pc": 6, "quality": "min", "label": "F#m", "tones": [6, 9, 1], "energy": 0.8, "confidence": 0.95},
            {"bar": 1, "root_pc": 2, "quality": "maj", "label": "D", "tones": [2, 6, 9], "energy": 0.8, "confidence": 0.95},
            {"bar": 2, "root_pc": 9, "quality": "maj", "label": "A", "tones": [9, 1, 4], "energy": 0.85, "confidence": 0.95},
            {"bar": 3, "root_pc": 4, "quality": "maj", "label": "E", "tones": [4, 8, 11], "energy": 0.9, "confidence": 0.95},
            {"bar": 4, "root_pc": 11, "quality": "min", "label": "Bm", "tones": [11, 2, 6], "energy": 0.9, "confidence": 0.95},
            {"bar": 5, "root_pc": 7, "quality": "maj", "label": "G", "tones": [7, 11, 2], "energy": 0.9, "confidence": 0.95},
            {"bar": 6, "root_pc": 6, "quality": "rest", "label": "N.C.", "tones": [], "energy": 0.0, "confidence": 1.0},
            {"bar": 7, "root_pc": 6, "quality": "min", "label": "F#m", "tones": [6, 9, 1], "energy": 0.85, "confidence": 0.95},
        ]
        sections = [
            {"role": "drop", "label": "Drop", "start_bar": 0, "end_bar": 8, "bars": 8, "start_beat": 0.0, "end_beat": 32.0, "energy": 1.0}
        ]
        res = DR.build_remix({
            "genre": "dubstep",
            "substyle": "melodic_chill",
            "bpm": 106,
            "conform_tempo": False,
            "bars": 8,
            "root": "F#",
            "scale": "Minor",
            "sections": sections,
            "bar_chords": bar_chords,
        })
        assert res["ok"] is True
        assert res["target_bpm"] == 106.0
        assert res["preferences"]["conform_tempo"] is False

        sub_notes = next(t for t in res["tracks"] if t["name"] == "Mono Sub-Bass")["notes"]
        wob_notes = next(t for t in res["tracks"] if t["name"] == "Melodic Wobble Bass")["notes"]
        pad_notes = next(t for t in res["tracks"] if t["name"] == "Atmospheric Pad")["notes"]

        for b, bc in enumerate(bar_chords):
            b0, b1 = b * 4.0, (b + 1) * 4.0
            sub_bar = [n for n in sub_notes if b0 <= n["start"] < b1]
            wob_bar = [n for n in wob_notes if b0 <= n["start"] < b1]
            pad_bar = [n for n in pad_notes if b0 <= n["start"] < b1]

            if bc["quality"] == "rest":
                assert sub_bar == [], f"Expected silent sub on rest bar {b}"
                assert wob_bar == [], f"Expected silent wobble on rest bar {b}"
                assert pad_bar == [], f"Expected silent pad on rest bar {b}"
            else:
                assert sub_bar and sub_bar[0]["pitch"] % 12 == bc["root_pc"]
                assert wob_bar and wob_bar[0]["pitch"] % 12 == bc["root_pc"]
                pad_pcs = {n["pitch"] % 12 for n in pad_bar}
                assert set(bc["tones"]).issubset(pad_pcs)

    def test_build_remix_match_user_drums_vs_ai_sets_groove(self):
        user_groove = {
            "has_user_drums": True,
            "source": "drum_tracks",
            "total_kicks": 16,
            "total_snares": 16,
            "total_hats": 32,
            "avg_offbeat_shift": 0.04,
            "bars": [
                {"bar": b, "kicks": [0.0, 1.25], "snares": [1.0, 3.0], "hats": [0.29, 0.79, 1.29, 1.79]}
                for b in range(8)
            ],
        }
        sections = [
            {"role": "buildup", "label": "Buildup", "start_bar": 0, "end_bar": 4, "bars": 4, "start_beat": 0.0, "end_beat": 16.0, "energy": 0.78},
            {"role": "drop", "label": "Drop", "start_bar": 4, "end_bar": 8, "bars": 4, "start_beat": 16.0, "end_beat": 32.0, "energy": 1.0},
        ]

        # Mode 1: match_user_drums (default)
        res_match = DR.build_remix({
            "genre": "dubstep",
            "bpm": 106,
            "bars": 8,
            "sections": sections,
            "drum_groove": user_groove,
            "drum_groove_mode": "match_user_drums",
            "instrument_actions": {"drums": "replace"},
        })
        assert res_match["drum_groove_mode"] == "match_user_drums"
        assert res_match["user_drum_align_plan"] is None
        drums_m = next(t for t in res_match["tracks"] if t["name"] == "Dubstep Drums")["notes"]
        drop_drums_m = [n for n in drums_m if 16.0 <= n["start"] < 32.0]
        drop_kick_offs = {round(n["start"] % 4.0, 2) for n in drop_drums_m if n["pitch"] == 36}
        drop_snare_offs = {round(n["start"] % 4.0, 2) for n in drop_drums_m if n["pitch"] == 38}
        assert drop_kick_offs == {0.0, 1.25}
        assert drop_snare_offs == {1.0, 3.0}

        # Sidechain ducking in match_user_drums locks to user kick/snare beats (e.g. 16.0, 17.0, 17.25, 19.0)
        sc_m = res_match["automation"]["sidechain_duck_db"]
        for expected_beat in (16.0, 17.0, 17.25, 19.0):
            pt = next((p for p in sc_m if abs(p["beat"] - expected_beat) < 1e-3), None)
            assert pt is not None and pt["value"] < -5.0, f"Expected sidechain duck at beat {expected_beat}"

        # Mode 2: ai_sets_groove
        res_ai = DR.build_remix({
            "genre": "dubstep",
            "bpm": 106,
            "bars": 8,
            "sections": sections,
            "drum_groove": user_groove,
            "drum_groove_mode": "ai_sets_groove",
            "instrument_actions": {"drums": "replace"},
        })
        assert res_ai["drum_groove_mode"] == "ai_sets_groove"
        drums_ai = next(t for t in res_ai["tracks"] if t["name"] == "Dubstep Drums")["notes"]
        drop_drums_ai = [n for n in drums_ai if 16.0 <= n["start"] < 32.0]
        drop_snare_offs_ai = {round(n["start"] % 4.0, 2) for n in drop_drums_ai if n["pitch"] == 38}
        assert drop_snare_offs_ai == {2.0}  # Fresh AI half-time snare on beat 3

        plan = res_ai["user_drum_align_plan"]
        assert isinstance(plan, dict)
        assert plan["mode"] == "ai_sets_groove"
        assert plan["target_bpm"] == 106.0
        assert plan["action"] == "align_and_carve_user_drums"
        assert plan["hpf_hz_during_drop"] == 180
        assert plan["duck_db_during_drop"] == -6.0
        assert len(plan["target_kick_beats"]) > 0
        assert len(plan["target_snare_beats"]) > 0
        assert isinstance(plan["summary"], str) and len(plan["summary"]) > 10

    # ---------------------------------------------------------------------------
    # 10. V4 Half-Bar Chords, Direct Bassline Anchoring & render_blended_stems
    # ---------------------------------------------------------------------------

    def test_build_remix_follows_half_bar_chords_and_anchors_bass_midi_notes(self):
        """Verify 2-beat half_bar_chords changes (e.g. Bbm -> F# inside a single bar)
        drive Mono Sub-Bass, Melodic Wobble Bass, and Atmospheric Pad, and that
        bass_midi_notes anchor Mono Sub-Bass pitches directly."""
        # 4-bar drop section with half-bar chord changes: Bbm (pc=10) -> F# (pc=6) in bar 0, Ab (pc=8) -> Eb (pc=3) in bar 1
        half_bar_chords = [
            {"half_bar": 0, "bar": 0, "half": 0, "start_beat": 0.0, "dur_beats": 2.0, "root_pc": 10, "quality": "min", "label": "Bbm", "tones": [10, 1, 5]},
            {"half_bar": 1, "bar": 0, "half": 1, "start_beat": 2.0, "dur_beats": 2.0, "root_pc": 6, "quality": "maj", "label": "F#", "tones": [6, 10, 1]},
            {"half_bar": 2, "bar": 1, "half": 0, "start_beat": 4.0, "dur_beats": 2.0, "root_pc": 8, "quality": "maj", "label": "Ab", "tones": [8, 0, 3]},
            {"half_bar": 3, "bar": 1, "half": 1, "start_beat": 6.0, "dur_beats": 2.0, "root_pc": 3, "quality": "maj", "label": "Eb", "tones": [3, 7, 10]},
            {"half_bar": 4, "bar": 2, "half": 0, "start_beat": 8.0, "dur_beats": 2.0, "root_pc": 10, "quality": "min", "label": "Bbm", "tones": [10, 1, 5]},
            {"half_bar": 5, "bar": 2, "half": 1, "start_beat": 10.0, "dur_beats": 2.0, "root_pc": 6, "quality": "maj", "label": "F#", "tones": [6, 10, 1]},
            {"half_bar": 6, "bar": 3, "half": 0, "start_beat": 12.0, "dur_beats": 2.0, "root_pc": 8, "quality": "maj", "label": "Ab", "tones": [8, 0, 3]},
            {"half_bar": 7, "bar": 3, "half": 1, "start_beat": 14.0, "dur_beats": 2.0, "root_pc": 8, "quality": "rest", "label": "N.C.", "tones": []},
        ]
        sections = [
            {"role": "drop", "label": "Drop", "start_bar": 0, "end_bar": 4, "bars": 4, "start_beat": 0.0, "end_beat": 16.0},
        ]
        # Direct bassline override: Bb1 (34) -> F#1 (30) -> Ab1 (32) -> Eb1 (27)
        bass_midi_notes = [
            {"pitch": 34, "start": 0.0, "dur": 2.0, "vel": 110},
            {"pitch": 30, "start": 2.0, "dur": 2.0, "vel": 110},
            {"pitch": 32, "start": 4.0, "dur": 2.0, "vel": 110},
            {"pitch": 27, "start": 6.0, "dur": 2.0, "vel": 110},
        ]

        res = DR.build_remix({
            "genre": "dubstep",
            "bpm": 120.0,
            "bars": 4,
            "root": "Bb",
            "scale": "Minor",
            "sections": sections,
            "half_bar_chords": half_bar_chords,
            "bass_midi_notes": bass_midi_notes,
            "downbeat_offset_sec": 0.25,
            "instrument_actions": {"bass": "replace"},
        })

        assert res["ok"] is True
        assert len(res["half_bar_chords"]) == 8
        self.assertAlmostEqual(res["downbeat_offset_sec"], 0.25, delta=1e-6 * max(1.0, abs(0.25)))
        assert len(res["bass_midi_notes"]) == 4

        sub = next(t for t in res["tracks"] if t["name"] == "Mono Sub-Bass")["notes"]
        wob = next(t for t in res["tracks"] if t["name"] == "Melodic Wobble Bass")["notes"]
        pad = next(t for t in res["tracks"] if t["name"] == "Atmospheric Pad")["notes"]

        # Sub-bass follows exact bass_midi_notes pitches on 2-beat half-bar boundaries
        sub_b0_h0 = [n for n in sub if 0.0 <= n["start"] < 2.0]
        sub_b0_h1 = [n for n in sub if 2.0 <= n["start"] < 4.0]
        sub_b1_h0 = [n for n in sub if 4.0 <= n["start"] < 6.0]
        sub_b1_h1 = [n for n in sub if 6.0 <= n["start"] < 8.0]
        assert sub_b0_h0[0]["pitch"] == 34  # Bb1
        assert sub_b0_h1[0]["pitch"] == 30  # F#1
        assert sub_b1_h0[0]["pitch"] == 32  # Ab1
        assert sub_b1_h1[0]["pitch"] == 27  # Eb1
        # Rest half-bar (bar 3 second half: beats 14..16) stays silent!
        assert not [n for n in sub if 14.0 <= n["start"] < 16.0]

        # Wobble bass follows Bbm on beat 0 and F# on beat 2.0
        wob_b0_h0 = [n for n in wob if 0.0 <= n["start"] < 2.0]
        wob_b0_h1 = [n for n in wob if 2.0 <= n["start"] < 4.0]
        assert wob_b0_h0[0]["pitch"] % 12 == 10  # Bb
        assert any(n["pitch"] % 12 == 6 for n in wob_b0_h1)  # F#

        # Atmospheric Pad re-voices on beat 0.0 (Bbm) and beat 2.0 (F#), silent on rest half-bar (14..16)
        pad_b0_h0 = [n for n in pad if 0.0 <= n["start"] < 2.0]
        pad_b0_h1 = [n for n in pad if 2.0 <= n["start"] < 4.0]
        assert len(pad_b0_h0) >= 5 and min(n["pitch"] for n in pad_b0_h0) % 12 == 10
        assert len(pad_b0_h1) >= 5 and min(n["pitch"] for n in pad_b0_h1) % 12 == 6
        assert not [n for n in pad if 14.0 <= n["start"] < 16.0]

    def test_render_blended_stems_one_call_bridge(self):
        tmp_path = self._tmp()
        """Verify daw_remix.render_blended_stems builds & renders 5 WAV stems in one call."""
        out_dir = tmp_path / "one_call_stems"
        res = DR.render_blended_stems({
            "genre": "dubstep",
            "substyle": "melodic_chill",
            "root": "A",
            "scale": "Minor",
            "bpm": 140.0,
            "bars": 8,
            "instrument_actions": {"bass": "replace", "drums": "replace"},
            "out_dir": str(out_dir),
        })
        assert res["ok"] is True
        assert Path(res["stem_dir"]) == out_dir
        assert len(res["stems"]) == 5
        for st in res["stems"]:
            assert Path(st["path"]).is_file()
            assert st["peak_dbfs"] <= -1.0
            assert st["lufs"] < res["host_lufs"]

    def test_transform_existing_tracks_fx_all_seven_genres(self):
        """Verify Transform Existing Tracks (Insert FX) plans genre-tailored FX across all 7 genres."""
        session_tracks = [
            {"id": "t1", "name": "Bass Guitar", "kind": "audio", "devices": []},
            {"id": "t2", "name": "Guitar 1", "kind": "audio", "devices": []},
            {"id": "t3", "name": "Lead Vox", "kind": "audio", "devices": []},
            {"id": "t4", "name": "Drum Kit", "kind": "audio", "devices": []},
            {"id": "t5", "name": "Dubstep Drums", "kind": "audio", "devices": []},  # must be skipped
            {"id": "m", "name": "Master", "kind": "master", "devices": []},        # must be skipped
        ]
        available = [
            {"name": "BassRift", "pluginId": "vst3:bassrift", "type": "vst3"},
            {"name": "ValhallaSupermassive", "pluginId": "vst3:supermassive", "type": "vst3"},
            {"name": "GATE-12", "pluginId": "vst3:gate12", "type": "vst3"},
            {"name": "FILT-R", "pluginId": "vst3:filtr", "type": "vst3"},
            {"name": "Starlight", "pluginId": "au:starlight", "type": "au"},
            {"name": "ACE Compressor", "pluginId": "lv2:acecomp", "type": "lv2"},
        ]

        for gid in (
            "dubstep", "house", "dnb", "lofi", "synthwave", "trap", "ambient",
            "rock", "alternative", "country", "jazz", "pop", "rnb", "funk", "metal", "hiphop",
        ):
            plan = DR.build_track_fx_transform_plan({
                "genre": gid,
                "tracks": session_tracks,
                "available_plugins": available,
            })
            assert plan["ok"] is True
            assert plan["genre"] == gid
            t_names = [t["track_name"] for t in plan["tracks_transformed"]]
            assert "Dubstep Drums" not in t_names
            assert "Master" not in t_names
            assert "Bass Guitar" in t_names
            assert plan["total_inserts"] >= 3

        # Dubstep bass specifically inserts BassRift with WOBBLE flow (3.0) + FOLD heat (2.0) + mono_safe_bass
        dub_plan = DR.build_track_fx_transform_plan({
            "genre": "dubstep",
            "tracks": session_tracks,
            "available_plugins": available,
        })
        bass_item = next(t for t in dub_plan["tracks_transformed"] if t["track_name"] == "Bass Guitar")
        br_ins = bass_item["inserts"][0]
        assert br_ins["plugin_name"] == "BassRift"
        pmap = {p["match"]: p["value"] for p in br_ins["params"]}
        assert pmap["type_flow"] == 3.0
        assert pmap["type_heat"] == 2.0
        assert pmap["mono_safe_bass"] == 100.0


if __name__ == "__main__":
    unittest.main()
