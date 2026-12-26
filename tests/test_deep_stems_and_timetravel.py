"""Comprehensive tests for Deep Stem Separation Cascades and Time Travel Visual Version History."""
from __future__ import annotations

import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import types
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

from hypnomix.app import daw_remix_snapshots as DRS
from hypnomix.app import daw_stems
from hypnomix.ears import separate as ears_separate
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

HYPNOMIX_ROOT = Path(__file__).resolve().parents[1]
# The companion ai-producer checkout: AI_PRODUCER_ROOT, or the folder next to this one. Its test is skipped without it.
AI_PRODUCER_ROOT = Path(os.environ.get("AI_PRODUCER_ROOT") or HYPNOMIX_ROOT.parent / "ai-producer")
AI_PRODUCER_SEPARATE = AI_PRODUCER_ROOT / "ears" / "separate.py"
DAW_JS_DIR = HYPNOMIX_ROOT / "hypnomix" / "app" / "daw" / "js"


def _write_wav(path: Path, freq: float = 440.0, dur_sec: float = 0.12, sr: int = 22050, channels: int = 2) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(round(dur_sec * sr))
    t = np.arange(n, dtype=np.float64) / float(sr)
    sig = 0.35 * np.sin(2.0 * math.pi * freq * t)
    if channels == 2:
        sig = np.stack([sig, sig * 0.85], axis=1)
    pcm = np.clip(np.round(sig * 32767.0), -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


def _make_cascade_mock(calls_log: list[tuple[str, str, str]]):
    """Return a mock separate_to function supporting Stage 1 and Stage 2 models."""
    outputs_by_model = {
        "4stem": ("Drums", "Bass", "Vocals", "Other"),
        "6stem": ("Drums", "Bass", "Vocals", "Guitar", "Piano", "Other"),
        "vocals": ("Vocals", "Instrumental"),
        "drum_explode": ("Kick", "Snare", "Toms", "Hi-Hat", "Crash", "Ride"),
        # Deliberately return raw UVR model tags to verify mode-aware role normalization!
        "vocal_split": ("Vocals", "Instrumental"),
        "de_reverb": ("No Reverb", "Reverb"),
    }

    def _fake(src: str, dest: str, model: str = "4stem", **_kwargs) -> dict[str, Path]:
        calls_log.append((str(src), str(dest), str(model)))
        dest_p = Path(dest)
        dest_p.mkdir(parents=True, exist_ok=True)
        out: dict[str, Path] = {}
        for idx, name in enumerate(outputs_by_model[model]):
            fname = name.replace(" ", "_") + ".wav"
            wav_p = _write_wav(dest_p / fname, freq=110.0 + idx * 55.0)
            out[name] = wav_p
        return out

    return _fake


def _stage2_installed(yes: bool = True):
    """Pretend the second-step runner is (or is not) on this computer, whatever is really installed."""
    return mock.patch.object(ears_separate, "runner_available", return_value=yes)


class TestDeepStemSeparationCascade(unittest.TestCase):
    def test_metadata_endpoint_exposes_all_stage1_and_stage2_modes(self):
        code, body = daw_stems.handle_get("/api/daw/separate-stems", {})
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        modes = body["modes"]
        for expected in ("4stem", "6stem", "vocals", "drum_explode", "vocal_split", "de_reverb"):
            self.assertIn(expected, modes)
        self.assertEqual(modes["drum_explode"]["stage"], 2)
        self.assertEqual(modes["drum_explode"]["cascade_from"], "4stem")
        self.assertEqual(
            modes["drum_explode"]["roles"],
            ["kick", "snare", "toms", "hihat", "crash", "ride"],
        )
        self.assertEqual(modes["vocal_split"]["roles"], ["lead_vocal", "backing_vocals"])
        self.assertEqual(modes["de_reverb"]["roles"], ["dry_vocal", "room"])

    def test_drum_explode_two_stage_cascade_and_non_destructive_parent(self):
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "GrooveSession"
            src = _write_wav(sess / "interchange" / "GrooveSession" / "audiofiles" / "human_take.wav")
            orig_bytes = src.read_bytes()
            calls: list[tuple[str, str, str]] = []

            with _stage2_installed(), \
                    mock.patch.object(ears_separate, "separate_to", side_effect=_make_cascade_mock(calls)):
                res = daw_stems.run_separation(
                    src,
                    mode="drum_explode",
                    session_dir=sess,
                    clip_name="Human Take",
                    preserve_source_copy=True,
                )

            self.assertTrue(res["ok"], res)
            self.assertEqual(res["status"], "done")
            self.assertEqual(res["cascade_stages"], ["4stem", "drum_explode"])
            self.assertTrue(res["non_destructive"])
            self.assertEqual(res["parent_action"], "mute_and_group")
            self.assertEqual(
                [s["role"] for s in res["stems"]],
                ["kick", "snare", "toms", "hihat", "crash", "ride"],
            )
            # Stage 1 ran on original source; Stage 2 ran on isolated Drums.wav
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][2], "4stem")
            self.assertEqual(calls[1][2], "drum_explode")
            self.assertTrue(calls[1][0].endswith("Drums.wav"))
            # Temp _stage1 folder was cleaned up after cascade completed
            out_dir = Path(res["output_dir"])
            self.assertEqual(list(out_dir.glob("_stage1*")), [])
            # CoW source copy created without ever touching original human file
            self.assertTrue((out_dir / "_source_original.wav").is_file())
            self.assertIn(res["cow_copies"][0], ("cloned", "copied"))
            self.assertEqual(src.read_bytes(), orig_bytes)

    def test_vocal_split_and_de_reverb_cascades_and_companion_cow_copy(self):
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "VocalSession"
            src = _write_wav(sess / "audio" / "lead_chorus.wav")
            orig_bytes = src.read_bytes()

            for mode, expected_roles in (
                ("vocal_split", ["lead_vocal", "backing_vocals"]),
                ("de_reverb", ["dry_vocal", "room"]),
            ):
                calls: list[tuple[str, str, str]] = []
                with _stage2_installed(), \
                        mock.patch.object(ears_separate, "separate_to", side_effect=_make_cascade_mock(calls)):
                    res = daw_stems.run_separation(
                        src,
                        mode=mode,
                        session_dir=sess,
                        clip_name="Lead Chorus",
                        include_companion_stems=True,
                    )
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["cascade_stages"], ["vocals", mode])
                roles = [s["role"] for s in res["stems"]]
                self.assertEqual(roles[:2], expected_roles)
                # Companion instrumental stem from Stage 1 was CoW-copied into output folder
                self.assertIn("instrumental", roles)
                self.assertTrue(res.get("cow_copies"))
                self.assertEqual(calls[0][2], "vocals")
                self.assertEqual(calls[1][2], mode)
                self.assertTrue(calls[1][0].endswith("Vocals.wav"))

            self.assertEqual(src.read_bytes(), orig_bytes)

    def test_skip_stage1_auto_detected_via_clip_role_in_post_handler(self):
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "KitSession"
            drum_stem = _write_wav(sess / "audio" / "Drums.wav")
            calls: list[tuple[str, str, str]] = []

            with _stage2_installed(), \
                    mock.patch.object(ears_separate, "separate_to", side_effect=_make_cascade_mock(calls)):
                code, body = daw_stems.handle_post(
                    "/api/daw/separate-stems",
                    {
                        "path": str(drum_stem),
                        "mode": "drum_explode",
                        "session_dir": str(sess),
                        "clip_role": "drums",
                        "sync": True,
                    },
                )

            self.assertEqual(code, 200)
            self.assertTrue(body["ok"], body)
            self.assertTrue(body["skip_stage1"])
            self.assertEqual(body["cascade_stages"], ["drum_explode"])
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][2], "drum_explode")

    def _post(self, sess: Path, src: Path, calls: list, **extra) -> dict:
        with _stage2_installed(), \
                mock.patch.object(ears_separate, "separate_to", side_effect=_make_cascade_mock(calls)):
            code, body = daw_stems.handle_post(
                "/api/daw/separate-stems",
                {"path": str(src), "session_dir": str(sess), "sync": True, **extra},
            )
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"], body)
        return body

    def test_a_name_never_skips_the_first_split(self):
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "Names"
            src = _write_wav(sess / "audio" / "Lead Guitar.wav")
            for mode, name, role in (
                ("vocal_split", "Lead Guitar", ""),
                ("vocal_split", "Lead Guitar", "lead guitar"),
                ("vocal_split", "Vocal Bus", "vocal bus"),
                ("drum_explode", "Beat Kit", "drum loop"),
                ("drum_explode", "Drums", "vocals"),
            ):
                with self.subTest(mode=mode, name=name, role=role):
                    calls: list[tuple[str, str, str]] = []
                    body = self._post(sess, src, calls, mode=mode, clip_name=name, clip_role=role)
                    self.assertFalse(body["skip_stage1"])
                    self.assertEqual([c[2] for c in calls], [daw_stems.STEM_MODES[mode]["cascade_from"], mode])

    def test_the_first_split_is_skipped_when_the_person_says_so(self):
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "Told"
            src = _write_wav(sess / "audio" / "take.wav")
            calls: list[tuple[str, str, str]] = []
            self.assertTrue(self._post(sess, src, calls, mode="vocal_split", skip_stage1=True)["skip_stage1"])
            self.assertEqual([c[2] for c in calls], ["vocal_split"])
            calls.clear()
            self.assertFalse(self._post(sess, src, calls, mode="vocal_split", skip_stage1="false")["skip_stage1"])

    def test_missing_second_step_is_refused_before_the_first_step_runs(self):
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "NoMl"
            src = _write_wav(sess / "audio" / "take.wav")
            for mode in ("drum_explode", "vocal_split", "de_reverb"):
                for skip in (False, True):
                    with self.subTest(mode=mode, skip=skip):
                        with _stage2_installed(False), \
                                mock.patch.object(ears_separate, "python_runner_installed", return_value=False), \
                                mock.patch.object(ears_separate, "separate_to") as sep:
                            res = daw_stems.run_separation(src, mode=mode, session_dir=sess, skip_stage1=skip)
                        sep.assert_not_called()
                        self.assertFalse(res["ok"])
                        self.assertEqual(res["status"], "error")
                        self.assertTrue(res["missing_ml"])
                        self.assertRegex(res["error"].lower(), r"install|setup")
                        self.assertEqual(res["stems"], [])
            self.assertFalse((sess / "stems").exists())      # not even an empty folder

    def test_a_failed_split_leaves_no_stems_folder(self):
        def _no_models(_s, _d, model="4stem", **_kw):
            raise ImportError("no separation backend")

        def _breaks(_s, dest, model="4stem", **_kw):
            _write_wav(Path(dest) / "half.wav")
            raise RuntimeError("the model broke")

        def _nothing(_s, _d, model="4stem", **_kw):
            return {}

        for name, fake, missing in (("no models", _no_models, True), ("breaks", _breaks, False), ("no files", _nothing, False)):
            for mode in ("4stem", "vocals", "vocal_split"):
                with self.subTest(case=name, mode=mode), tempfile.TemporaryDirectory() as td:
                    sess = Path(td) / "Song"
                    src = _write_wav(sess / "audio" / "take.wav")
                    before = sorted(p.relative_to(sess) for p in sess.rglob("*"))
                    with _stage2_installed(), mock.patch.object(ears_separate, "separate_to", side_effect=fake):
                        res = daw_stems.run_separation(src, mode=mode, session_dir=sess)
                    self.assertFalse(res["ok"])
                    self.assertEqual(res["missing_ml"], missing)
                    self.assertEqual(sorted(p.relative_to(sess) for p in sess.rglob("*")), before)
                    # a stems folder from before stays, empty or not
                    (sess / "stems").mkdir()
                    with _stage2_installed(), mock.patch.object(ears_separate, "separate_to", side_effect=fake):
                        daw_stems.run_separation(src, mode=mode, session_dir=sess)
                    self.assertEqual(list((sess / "stems").iterdir()), [])

    def test_only_the_part_a_trimmed_clip_plays_is_split(self):
        import soundfile as sf

        sr = 8000
        ramp = np.arange(sr) / sr
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "Trim"
            folder = sess / "audio"
            folder.mkdir(parents=True)
            left, right, whole = folder / "take%L.wav", folder / "take%R.wav", folder / "whole.wav"
            sf.write(left, ramp, sr, subtype="PCM_24")
            sf.write(right, -ramp, sr, subtype="PCM_24")
            sf.write(whole, np.c_[ramp, ramp], sr, subtype="PCM_16")
            seen: list[tuple[str, np.ndarray]] = []

            def fake(src, dest, model="4stem", **_kw):
                seen.append((str(src), sf.read(src, always_2d=True)[0]))
                return _make_cascade_mock([])(src, dest, model=model, **_kw)

            def split(**body):
                seen.clear()
                with mock.patch.object(ears_separate, "separate_to", side_effect=fake):
                    return daw_stems.handle_post("/api/daw/separate-stems", {
                        "session_dir": str(sess), "mode": "4stem", "sync": True, **body})

            code, reply = split(path=str(left), paths=[str(left), str(right)], source_offset_s=0.25, length_s=0.5)
            self.assertEqual([code, reply["status"]], [200, "done"], reply)
            sent, audio = seen[0]
            self.assertEqual(audio.shape, (sr // 2, 2))
            np.testing.assert_allclose(audio[[0, -1], 0], ramp[[sr // 4, 3 * sr // 4 - 1]], atol=1e-4)
            np.testing.assert_allclose(audio[:, 1], -audio[:, 0], atol=1e-4)
            self.assertFalse(Path(sent).exists())                              # the working copy is gone again
            self.assertEqual(reply["source_path"], str(left.resolve()))

            split(path=str(whole), source_offset_s=0, length_s=1.0)            # the whole file: read as it is
            self.assertEqual(seen[0][0], str(whole.resolve()))

            code, reply = split(path=str(whole), source_offset_s=4)
            self.assertEqual([code, reply["status"], reply["stems"], seen], [200, "error", [], []])
            self.assertIn("after the end", reply["error"])
            for bad in ({"source_offset_s": -1}, {"length_s": "long"}, {"paths": []}, {"paths": ["../x.wav"]}):
                self.assertEqual(split(path=str(whole), **bad)[0], 400, bad)

    def test_runner_available_knows_the_second_step_models(self):
        for mode, checkpoint in daw_stems.STAGE2_CHECKPOINTS.items():
            self.assertEqual(ears_separate.MODELS[mode], checkpoint)
        with mock.patch.dict(os.environ, {"HYPNOMIX_STEMS_BACKEND": "python"}):
            with mock.patch.object(ears_separate, "python_runner_installed", return_value=True):
                self.assertTrue(ears_separate.runner_available("drum_explode"))
                self.assertFalse(ears_separate.runner_available("no_such_model"))
            with mock.patch.object(ears_separate, "python_runner_installed", return_value=False):
                self.assertFalse(ears_separate.runner_available("drum_explode"))
        with mock.patch.dict(os.environ, {"HYPNOMIX_STEMS_BACKEND": "native"}), \
                mock.patch.object(ears_separate, "native_available", return_value=False), \
                mock.patch.object(ears_separate, "python_runner_installed", return_value=True):
            self.assertFalse(ears_separate.runner_available("drum_explode"))
        with self.assertRaisesRegex(ValueError, "unknown stem model"):
            ears_separate.separate_to("a.wav", "out", model="no_such_model")

    def test_progress_never_goes_back_between_the_two_steps(self):
        plain = _make_cascade_mock([])

        def _reporting(src, dest, model="4stem", *, cancel_event=None, progress_cb=None):
            for frac in (0.30, 0.6, 0.85):
                progress_cb(frac, "running")
            return plain(src, dest, model=model)

        with tempfile.TemporaryDirectory() as td:
            src = _write_wav(Path(td) / "take.wav")
            seen: list[float] = []
            with _stage2_installed(), mock.patch.object(ears_separate, "separate_to", side_effect=_reporting):
                res = daw_stems.run_separation(src, mode="drum_explode", progress_cb=lambda v, _s: seen.append(v))
        self.assertTrue(res["ok"], res)
        self.assertEqual(seen, sorted(seen))
        self.assertTrue(any(0.58 < v < 0.85 for v in seen), seen)     # the second step reports too

    def test_cancel_during_either_step_stops_and_leaves_nothing(self):
        for stop_in in ("4stem", "drum_explode"):
            with self.subTest(stop_in=stop_in), tempfile.TemporaryDirectory() as td:
                src = _write_wav(Path(td) / "take.wav")
                stop = threading.Event()
                calls: list[tuple[str, str, str]] = []
                plain = _make_cascade_mock(calls)

                def _sep(s, d, model="4stem", **kw):
                    self.assertIs(kw["cancel_event"], stop)
                    out = plain(s, d, model=model)
                    if model == stop_in:
                        stop.set()
                    return out

                with _stage2_installed(), mock.patch.object(ears_separate, "separate_to", side_effect=_sep):
                    res = daw_stems.run_separation(src, mode="drum_explode", cancel_event=stop)
                self.assertTrue(res.get("cancelled"), res)
                self.assertEqual(calls[-1][2], stop_in)
                self.assertFalse(Path(res["output_dir"]).exists())

    def test_python_runner_checks_cancel_and_reports_progress(self):
        stop = threading.Event()
        steps: list[str] = []

        class _Separator:
            def __init__(self, **kw):
                self.out = Path(kw["output_dir"])

            def load_model(self, model_filename):
                steps.append(model_filename)

            def separate(self, _src):
                steps.append("separate")
                return [str(_write_wav(self.out / f"x_({t})_m.wav")) for t in ("kick", "snare")]

        fake = types.ModuleType("audio_separator.separator")
        fake.Separator = _Separator
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(os.environ, {"HYPNOMIX_STEMS_BACKEND": "python"}), \
                mock.patch.object(ears_separate, "MODEL_DIR", Path(td) / "models"), \
                mock.patch.dict("sys.modules", {"audio_separator": types.ModuleType("audio_separator"),
                                                "audio_separator.separator": fake}):
            src = _write_wav(Path(td) / "Drums.wav")
            seen: list[float] = []
            out = daw_stems._run_stage2_audio_separator(
                str(src), str(Path(td) / "out"), "drum_explode", cancel_event=stop,
                progress_cb=lambda v, _s: seen.append(v))
            self.assertEqual(set(out), {"kick", "snare"})
            self.assertEqual(steps, [daw_stems.STAGE2_CHECKPOINTS["drum_explode"], "separate"])
            self.assertEqual(seen, sorted(seen))
            self.assertGreaterEqual(len(seen), 3)

            steps.clear()                                     # cancelled while the model loads: it is never run
            with self.assertRaisesRegex(RuntimeError, "cancelled"):
                daw_stems._run_stage2_audio_separator(
                    str(src), str(Path(td) / "out2"), "drum_explode", cancel_event=stop,
                    progress_cb=lambda v, _s: stop.set())
            self.assertNotIn("separate", steps)

    def test_a_folder_that_was_there_before_is_never_cleared(self):
        with tempfile.TemporaryDirectory() as td:
            src = _write_wav(Path(td) / "take.wav")
            there = Path(td) / "my stems"
            there.mkdir()
            keep = there / "my notes.txt"
            keep.write_text("do not lose", encoding="utf-8")

            def _fails(_s, _d, model="4stem", **_kw):
                raise RuntimeError(f"{model} broke")

            with _stage2_installed(), \
                    mock.patch.object(daw_stems, "build_output_dir", return_value=there), \
                    mock.patch.object(ears_separate, "separate_to", side_effect=_fails):
                for mode in ("vocals", "4stem", "vocal_split"):
                    with self.subTest(mode=mode):
                        self.assertFalse(daw_stems.run_separation(src, mode=mode)["ok"])
                        self.assertEqual([p.name for p in there.iterdir()], [keep.name])
            self.assertEqual(keep.read_text(encoding="utf-8"), "do not lose")

    def test_ai_producer_ears_separate_two_stage_cascade(self):
        if not AI_PRODUCER_SEPARATE.is_file():
            self.skipTest("ai-producer/ears/separate.py not found")
        spec = importlib.util.spec_from_file_location("ai_producer_ears_separate", AI_PRODUCER_SEPARATE)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        for key in ("4stem", "6stem", "drum_explode", "vocal_split", "de_reverb"):
            self.assertIn(key, mod.MODELS)

        loaded_models: list[str] = []

        class _FakeSeparator:
            def __init__(self, **_kwargs):
                self.output_dir = ""
                self.model_instance = None
                self._model = ""

            def load_model(self, model_filename: str):
                self._model = model_filename
                loaded_models.append(model_filename)

            def separate(self, _src: str):
                out_dir = Path(self.output_dir)
                out_dir.mkdir(parents=True, exist_ok=True)
                if "htdemucs" in self._model:
                    tags = ("Drums", "Bass", "Vocals", "Other")
                elif "DrumSep" in self._model:
                    tags = ("kick", "snare", "toms", "hh", "crash", "ride")
                else:
                    tags = ("Vocals", "Instrumental")
                paths = []
                for tag in tags:
                    p = _write_wav(out_dir / f"track_({tag})_model.wav")
                    paths.append(str(p))
                return paths

        with tempfile.TemporaryDirectory() as td:
            src = _write_wav(Path(td) / "song.wav")
            dest = Path(td) / "out_drums"
            out = mod.separate_to(
                src,
                dest,
                model="drum_explode",
                keep_companions=True,
                separator_cls=_FakeSeparator,
            )
            self.assertEqual(len(loaded_models), 2)
            self.assertIn("htdemucs_ft.yaml", loaded_models[0])
            self.assertIn("MDX23C-DrumSep", loaded_models[1])
            for piece in ("Kick", "Snare", "Toms", "Hi-Hat", "Crash", "Ride"):
                self.assertIn(piece, out)
                self.assertTrue(out[piece].is_file())
            # Companion Stage 1 stems kept via CoW copy
            self.assertIn("Bass", out)
            self.assertFalse((dest / "_stage1").exists())


class TestTimeTravelVersionHistory(unittest.TestCase):
    def test_create_list_utf8_and_12h_timestamp(self):
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "Midnight_Café"
            sess.mkdir()
            ardour = sess / "Midnight_Café.ardour"
            ardour.write_text("<Session name='Midnight_Café' version='1'/>\n", encoding="utf-8")
            preview = _write_wav(Path(td) / "preview_v1.wav")
            orig_preview_bytes = preview.read_bytes()

            res1 = DRS.create_timetravel_snapshot(
                sess,
                "manual",
                "Initial Human Take — Café 🎵",
                3,
                preview_wav_path=preview,
            )
            self.assertTrue(res1["ok"])
            snap1 = res1["snapshot"]
            self.assertIsNone(snap1["parent_id"])
            self.assertFalse(snap1["is_branch"])
            self.assertEqual(snap1["trigger"], "manual")
            self.assertEqual(snap1["human_edits_count"], 3)
            self.assertRegex(snap1["timestamp_12h"], r"^(1[0-2]|[1-9]):[0-5][0-9] (AM|PM)$")
            self.assertTrue(snap1["preview_relpath"].startswith(".hypnodaw_timetravel/previews/"))
            self.assertNotIn("\\", snap1["preview_relpath"])

            # Original preview file untouched, and resolved preview matches byte-for-byte
            self.assertEqual(preview.read_bytes(), orig_preview_bytes)
            resolved_prev = DRS.resolve_timetravel_preview(sess, snap1["id"])
            self.assertIsNotNone(resolved_prev)
            self.assertEqual(resolved_prev.read_bytes(), orig_preview_bytes)

            # Second snapshot chains parent_id automatically
            ardour.write_text("<Session name='Midnight_Café' version='2'/>\n", encoding="utf-8")
            res2 = DRS.create_timetravel_snapshot(sess, "stem_separate", "Exploded Drums", 5)
            self.assertEqual(res2["snapshot"]["parent_id"], snap1["id"])

            listed = DRS.list_timetravel_snapshots(sess)
            self.assertTrue(listed["ok"])
            self.assertEqual(listed["count"], 2)
            self.assertEqual(listed["active_id"], res2["snapshot"]["id"])
            # Newest first
            self.assertEqual(listed["snapshots"][0]["id"], res2["snapshot"]["id"])
            self.assertEqual(listed["snapshots"][1]["summary"], "Initial Human Take — Café 🎵")

    def test_restore_always_auto_backups_current_human_work_first(self):
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "AcousticSong"
            sess.mkdir()
            ardour = sess / "AcousticSong.ardour"
            ardour.write_text("<Session state='take_1'/>\n", encoding="utf-8")

            s1 = DRS.create_timetravel_snapshot(sess, "manual", "Take 1 Baseline", 2)["snapshot"]

            # Human makes precious unsaved edits after Take 1
            ardour.write_text("<Session state='precious_human_edits'/>\n", encoding="utf-8")

            restored = DRS.restore_snapshot(sess, s1["id"])
            self.assertTrue(restored["ok"], restored)
            self.assertEqual(restored["active_id"], s1["id"])
            # Active .ardour is now Take 1
            self.assertEqual(ardour.read_text(encoding="utf-8"), "<Session state='take_1'/>\n")

            # Backup snapshot MUST exist and contain the human's precious edits!
            backup = restored["backup_snapshot"]
            self.assertEqual(backup["trigger"], "pre_restore_backup")
            # back to that backup, and back to the backup of that: the names stay short enough to read
            names = [backup["summary"]]
            for _ in range(2):
                backup = DRS.restore_snapshot(sess, backup["id"])["backup_snapshot"]
                names.append(backup["summary"])
            self.assertEqual(names, ["Auto-backup before restoring 'Take 1 Baseline'"]
                             + ["Auto-backup before restoring the backup made before 'Take 1 Baseline'"] * 2)
            backup_file = sess / Path(backup["session_snapshot_relpath"])
            self.assertTrue(backup_file.is_file())
            self.assertEqual(backup_file.read_text(encoding="utf-8"), "<Session state='precious_human_edits'/>\n")

            # And the human can restore that auto-backup right back!
            recovered = DRS.restore_snapshot(sess, backup["id"])
            self.assertTrue(recovered["ok"])
            self.assertEqual(ardour.read_text(encoding="utf-8"), "<Session state='precious_human_edits'/>\n")

    def test_branch_snapshot_non_destructive_and_collision_safe(self):
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "IndieTrack"
            sess.mkdir()
            ardour = sess / "IndieTrack.ardour"
            ardour.write_text("<Session version='original'/>\n", encoding="utf-8")
            preview = _write_wav(Path(td) / "p.wav")

            s1 = DRS.create_timetravel_snapshot(sess, "manual", "Original Arrangement", 4, preview_wav_path=preview)["snapshot"]
            ardour.write_text("<Session version='later_edits'/>\n", encoding="utf-8")

            b1 = DRS.branch_snapshot(sess, s1["id"], "Acoustic Alt")
            self.assertTrue(b1["ok"], b1)
            self.assertEqual(b1["parent_id"], s1["id"])
            self.assertTrue(b1["branch"]["is_branch"])
            self.assertEqual(b1["branch_name"], "Acoustic Alt")
            b1_path = Path(b1["branch_path"])
            self.assertTrue(b1_path.is_file())
            # Branch reflects s1's state, NOT later_edits, and leaves main .ardour untouched!
            self.assertEqual(b1_path.read_text(encoding="utf-8"), "<Session version='original'/>\n")
            self.assertEqual(ardour.read_text(encoding="utf-8"), "<Session version='later_edits'/>\n")
            # Preview carried forward to branch
            self.assertIsNotNone(DRS.resolve_timetravel_preview(sess, b1["branch"]["id"]))

            # Branching again with same name never overwrites first branch
            b2 = DRS.branch_snapshot(sess, s1["id"], "Acoustic Alt")
            self.assertTrue(b2["ok"])
            self.assertNotEqual(b2["branch_name"], b1["branch_name"])
            self.assertTrue(Path(b2["branch_path"]).is_file())

    def test_timetravel_http_route_handlers(self):
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "RouteTest"
            sess.mkdir()
            (sess / "RouteTest.ardour").write_text("<Session v='1'/>\n", encoding="utf-8")
            prev = _write_wav(Path(td) / "audition.wav")

            code, created = DRS.handle_timetravel_post(
                "/api/daw/timetravel/snapshot",
                {
                    "session_dir": str(sess),
                    "trigger": "mix_edit",
                    "summary": "Vocal Up +2 dB",
                    "human_edits_count": 7,
                    "preview_wav_path": str(prev),
                },
            )
            self.assertEqual(code, 200)
            snap_id = created["snapshot"]["id"]

            code_l, listed = DRS.handle_timetravel_get(
                "/api/daw/timetravel/list",
                {"session_dir": str(sess)},
            )
            self.assertEqual(code_l, 200)
            self.assertEqual(listed["count"], 1)

            code_p, prev_res = DRS.handle_timetravel_get(
                "/api/daw/timetravel/preview",
                {"session_dir": str(sess), "snapshot_id": snap_id},
            )
            self.assertEqual(code_p, 200)
            self.assertTrue(Path(prev_res["path"]).is_file())

            code_b, branched = DRS.handle_timetravel_post(
                "/api/daw/timetravel/branch",
                {"session_dir": str(sess), "snapshot_id": snap_id, "new_name": "Radio Edit"},
            )
            self.assertEqual(code_b, 200)
            self.assertEqual(branched["branch_name"], "Radio Edit")

            code_r, restored = DRS.handle_timetravel_post(
                "/api/daw/timetravel/restore",
                {"session_dir": str(sess), "snapshot_id": snap_id},
            )
            self.assertEqual(code_r, 200)
            self.assertTrue(restored["ok"])
            self.assertEqual(restored["backup_snapshot"]["trigger"], "pre_restore_backup")

            # Traversal rejected with 400; missing snapshot returns 404
            code_bad, _ = DRS.handle_timetravel_get("/api/daw/timetravel/list", {"session_dir": f"{td}/../escape"})
            self.assertEqual(code_bad, 400)
            code_404, _ = DRS.handle_timetravel_post(
                "/api/daw/timetravel/restore",
                {"session_dir": str(sess), "snapshot_id": "tt_does_not_exist"},
            )
            self.assertEqual(code_404, 404)


class _SavingEngine:
    """A running engine whose latest edits are only in its memory until session_save writes them."""

    def __init__(self, session: Path, memory: str, *, fail_save: str = "", fail_open: str = ""):
        self.state, self.session, self.memory = "running", str(session), memory
        self.fail_save, self.fail_open = fail_save, fail_open
        self.calls: list[str] = []

    def connected(self) -> bool:
        return self.state == "running"

    def call(self, _method, params, timeout=25.0):
        self.calls.append(params["name"])
        if params["name"] == "session_save":
            if self.fail_save:
                return {"isError": True, "content": [{"text": self.fail_save}]}
            Path(self.session).write_text(self.memory, encoding="utf-8")
        return {"content": [{"text": "{}"}]}

    def open(self, path):
        self.calls.append("open")
        if self.fail_open:
            raise RuntimeError(self.fail_open)
        self.session = str(path)
        self.memory = Path(path).read_text(encoding="utf-8")
        return {"state": "running", "session": str(path)}


class TestTimeTravelSafety(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sess = self.root / "Song"
        self.sess.mkdir()
        self.ardour = self.sess / "Song.ardour"
        self.ardour.write_text("saved", encoding="utf-8")
        self.tt = self.sess / DRS.TIMETRAVEL_DIR_NAME

    def _get(self, what, **q):
        return DRS.handle_timetravel_get(f"/api/daw/timetravel/{what}", q)

    def _post(self, what, engine=None, **body):
        return DRS.handle_timetravel_post(
            f"/api/daw/timetravel/{what}", {"session_dir": str(self.sess), **body}, engine=engine)

    def _snap(self, summary="one", **kw):
        return DRS.create_timetravel_snapshot(self.sess, "manual", summary, **kw)["snapshot"]

    def _blob(self, snap) -> str:
        return (self.sess / snap["session_snapshot_relpath"]).read_text(encoding="utf-8")

    # -- the live engine is saved first
    def test_snapshot_saves_the_live_engine_first(self):
        eng = _SavingEngine(self.ardour, "edits not saved yet")
        code, res = self._post("snapshot", eng, summary="live")
        self.assertEqual(code, 200, res)
        self.assertEqual(eng.calls, ["session_save"])
        self.assertEqual(self._blob(res["snapshot"]), "edits not saved yet")

    def test_snapshot_uses_the_app_engine_own_save(self):
        class _AppEngine(_SavingEngine):
            def save(self):
                self.calls.append("save()")
                Path(self.session).write_text(self.memory, encoding="utf-8")

        eng = _AppEngine(self.ardour, "newest")
        self.assertEqual(self._blob(self._snap(engine=eng)), "newest")
        self.assertEqual(eng.calls, ["save()"])

    def test_snapshot_fails_out_loud_when_the_save_fails(self):
        eng = _SavingEngine(self.ardour, "unsaved", fail_save="disk full")
        code, res = self._post("snapshot", eng)
        self.assertEqual(code, 409)
        self.assertFalse(res["ok"])
        self.assertIn("disk full", res["error"])
        self.assertFalse(self.tt.exists())

    def test_a_stopped_engine_is_not_asked_to_save(self):
        eng = _SavingEngine(self.ardour, "old memory", fail_save="not running")
        eng.state = "stopped"
        self.assertEqual(self._blob(self._snap(engine=eng)), "saved")
        self.assertEqual(eng.calls, [])

    def test_snapshot_copies_the_version_that_is_open(self):
        other = self.sess / "Song V2.ardour"
        other.write_text("v2", encoding="utf-8")
        snap = self._snap(engine=_SavingEngine(other, "v2 edited"))
        self.assertEqual(self._blob(snap), "v2 edited")
        # ... and it goes back into that version, not into the main one
        other.write_text("v2 later", encoding="utf-8")
        res = DRS.restore_snapshot(self.sess, snap["id"])
        self.assertTrue(res["ok"], res)
        self.assertEqual(other.read_text(encoding="utf-8"), "v2 edited")
        self.assertEqual(self.ardour.read_text(encoding="utf-8"), "saved")
        self.assertEqual(self._blob(res["backup_snapshot"]), "v2 later")

    # -- the list of versions itself
    def test_a_damaged_history_is_read_from_its_copy_and_no_version_is_forgotten(self):
        ids = [self._snap(n)["id"] for n in ("one", "two", "three")]
        f = self.tt / DRS.TIMETRAVEL_INDEX_FILE
        f.write_text(f.read_text(encoding="utf-8")[:200], encoding="utf-8")            # cut off, as by a power cut
        listed = [x["id"] for x in DRS.list_timetravel_snapshots(self.sess)["snapshots"]]
        self.assertEqual(listed, ids[1::-1])                                           # all but the newest one
        self._snap("four")
        self.assertEqual(DRS.list_timetravel_snapshots(self.sess)["count"], 3)

    # -- restore
    def test_restore_stops_when_the_save_fails(self):
        first = self._snap()
        latest = self._snap("two")
        self.ardour.write_text("on disk", encoding="utf-8")
        eng = _SavingEngine(self.ardour, "precious", fail_save="read-only disk")
        code, res = self._post("restore", eng, snapshot_id=first["id"])
        self.assertEqual(code, 409)
        self.assertFalse(res["ok"])
        self.assertIn("read-only disk", res["error"])
        self.assertNotIn("open", eng.calls)
        self.assertEqual(self.ardour.read_text(encoding="utf-8"), "on disk")
        listed = DRS.list_timetravel_snapshots(self.sess)
        self.assertEqual((listed["count"], listed["active_id"]), (2, latest["id"]))

    def test_restore_backs_up_what_was_only_in_the_engine(self):
        first = self._snap()
        eng = _SavingEngine(self.ardour, "precious")
        code, res = self._post("restore", eng, snapshot_id=first["id"])
        self.assertEqual(code, 200, res)
        self.assertEqual(eng.calls, ["session_save", "open"])
        self.assertEqual(self._blob(res["backup_snapshot"]), "precious")
        self.assertEqual((self.ardour.read_text(encoding="utf-8"), eng.memory), ("saved", "saved"))

    def test_restore_puts_the_file_back_when_the_engine_cannot_open_it(self):
        first = self._snap()
        latest = self._snap("two")
        eng = _SavingEngine(self.ardour, "precious", fail_open="bad plug-in")
        code, res = self._post("restore", eng, snapshot_id=first["id"])
        self.assertEqual(code, 409)
        self.assertIn("bad plug-in", res["error"])
        self.assertEqual(self.ardour.read_text(encoding="utf-8"), "precious")
        self.assertEqual(DRS.list_timetravel_snapshots(self.sess)["active_id"], latest["id"])

    def test_restore_refuses_a_snapshot_whose_file_is_gone(self):
        snap = self._snap()
        (self.sess / snap["session_snapshot_relpath"]).unlink()
        code, res = self._post("restore", snapshot_id=snap["id"])
        self.assertEqual((code, res["ok"]), (404, False))
        self.assertEqual(DRS.list_timetravel_snapshots(self.sess)["count"], 1)

    # -- reading creates nothing
    def test_list_creates_nothing(self):
        code, res = self._get("list", session_dir=str(self.sess))
        self.assertEqual((code, res["snapshots"], res["count"]), (200, [], 0))
        self.assertFalse(self.tt.exists())
        gone = self.root / "No Such Song"
        for what, extra in (("list", {}), ("preview", {"snapshot_id": "tt_1"})):
            self.assertEqual(self._get(what, session_dir=str(gone), **extra)[0], 404)
            self.assertEqual(self._get(what, session_dir="relative/song", **extra)[0], 400)
        self.assertEqual(self._post("snapshot", session_dir=str(gone))[0], 404)
        self.assertFalse(gone.exists())
        self.assertFalse(Path("relative").exists())
        self.assertEqual([p.name for p in self.sess.iterdir()], ["Song.ardour"])

    # -- previews
    def test_an_unsaved_song_is_refused_in_plain_words(self):
        answers = {"list": self._get("list"), "preview": self._get("preview", snapshot_id="tt_1"),
                   "snapshot": DRS.handle_timetravel_post("/api/daw/timetravel/snapshot", {}),
                   "restore": DRS.handle_timetravel_post("/api/daw/timetravel/restore", {"snapshot_id": "tt_1"}),
                   "branch": DRS.handle_timetravel_post("/api/daw/timetravel/branch", {"snapshot_id": "tt_1", "new_name": "A"})}
        for what, (code, res) in answers.items():
            with self.subTest(what):
                self.assertEqual((code, res["ok"], res["code"]), (400, False, "session_unsaved"))
                self.assertTrue(res["error"].startswith("Save your song first"), res["error"])
        self.assertEqual(answers["snapshot"][1]["error"], "Save your song first to capture a live Time Travel milestone.")
        for bad in ("relative/song", f"{self.sess}/../elsewhere"):
            code, res = self._get("list", session_dir=bad)
            self.assertEqual(code, 400)
            self.assertNotIn("session_dir", res["error"])

    def test_only_audio_is_taken_as_a_preview(self):
        secret = self.root / "secret.txt"
        secret.write_text("private", encoding="utf-8")
        for bad in (secret, self.root / "not there.txt", self.root / "no_extension", ["a.wav"], 7):
            with self.subTest(bad=bad):
                code, res = self._post("snapshot", preview_wav_path=str(bad) if isinstance(bad, Path) else bad)
                self.assertEqual((code, res["ok"]), (400, False))
        self.assertFalse(self.tt.exists())
        for ext in (".wav", ".flac", ".mp3", ".ogg", ".m4a", ".aif", ".aiff", ".opus", ".WAV"):
            with self.subTest(ext=ext):
                f = self.root / f"take{ext}"
                f.write_bytes(b"audio")
                snap = self._snap(preview_wav_path=f)
                path, mime = DRS.resolve_timetravel_preview_bytes_or_path(self.sess, snap["id"])
                self.assertEqual(path.read_bytes(), b"audio")
                self.assertRegex(mime, r"^audio/")

    def test_a_link_named_like_audio_is_not_a_way_around(self):
        secret = self.root / "secret.txt"
        secret.write_text("private", encoding="utf-8")
        link = self.root / "take.wav"
        try:
            link.symlink_to(secret)
        except (OSError, NotImplementedError):
            self.skipTest("no symbolic links here")
        self.assertEqual(self._post("snapshot", preview_wav_path=str(link))[0], 400)

    def test_preview_never_leaves_the_history_folder(self):
        snap = self._snap(preview_wav_path=_write_wav(self.root / "p.wav"))
        path, mime = DRS.resolve_timetravel_preview_bytes_or_path(self.sess, snap["id"])
        self.assertEqual(mime, "audio/wav")
        self.assertIn(self.tt.resolve(), path.parents)
        _write_wav(self.sess / "outside.wav")
        (self.tt / "previews" / "notes.txt").write_text("x", encoding="utf-8")
        idx = self.tt / DRS.TIMETRAVEL_INDEX_FILE
        for rel in ("outside.wav", "../p.wav", str(self.root / "p.wav"),
                    f"{DRS.TIMETRAVEL_DIR_NAME}/previews/notes.txt"):
            with self.subTest(rel=rel):
                data = json.loads(idx.read_text(encoding="utf-8"))
                data["snapshots"][0]["preview_relpath"] = rel
                idx.write_text(json.dumps(data), encoding="utf-8")
                self.assertIsNone(DRS.resolve_timetravel_preview_bytes_or_path(self.sess, snap["id"]))
                self.assertEqual(self._get("preview", session_dir=str(self.sess), snapshot_id=snap["id"])[0], 404)

    # -- branches
    def test_branch_leaves_the_active_version_alone(self):
        first, latest = self._snap(), self._snap("two")
        code, res = self._post("branch", snapshot_id=first["id"], new_name="Radio")
        self.assertEqual((code, res["switched"], res["active_id"]), (200, False, latest["id"]))
        self.assertEqual(DRS.list_timetravel_snapshots(self.sess)["active_id"], latest["id"])
        eng = _SavingEngine(self.ardour, "unsaved work")
        res = DRS.branch_snapshot(self.sess, first["id"], "Live", engine=eng, switch_to_branch=True)
        self.assertTrue(res["switched"], res)
        self.assertEqual(eng.calls, ["session_save", "open"])
        self.assertEqual(self.ardour.read_text(encoding="utf-8"), "unsaved work")
        self.assertEqual(DRS.list_timetravel_snapshots(self.sess)["active_id"], res["branch"]["id"])

    def test_branch_never_writes_a_stand_in_session(self):
        self.ardour.unlink()
        snap = self._snap()
        before = sorted(p.name for p in self.sess.iterdir())
        res = DRS.branch_snapshot(self.sess, snap["id"], "Radio")
        self.assertEqual((res["ok"], res["error"]), (False, "Source session .ardour file not found"))
        self.assertEqual(self._post("branch", snapshot_id=snap["id"], new_name="Radio")[0], 404)
        self.assertEqual(sorted(p.name for p in self.sess.iterdir()), before)

    # -- input
    def test_edit_count_must_be_a_whole_number(self):
        bad = [[], {}, [3], True, "many", -1, 2.5] + json.loads("[1e400, -1e400, NaN]")
        for val in bad:
            with self.subTest(val=val):
                code, res = self._post("snapshot", human_edits_count=val)
                self.assertEqual((code, res["ok"]), (400, False))
        self.assertFalse(self.tt.exists())
        for val, want in ((None, 0), (0, 0), (7, 7), (7.0, 7), ("7", 7)):
            self.assertEqual(self._post("snapshot", human_edits_count=val)[1]["snapshot"]["human_edits_count"], want)

    def test_version_names_keep_every_script_and_work_on_windows(self):
        clean = DRS.sanitize_snapshot_name
        for same in ("é漢字", "Acoustic Alt", "Willow_V14_Lean", "Песня 2"):
            self.assertEqual(clean(same), same)
        self.assertNotEqual(clean("🎵"), clean("🎶"))
        self.assertEqual(clean("Mix 🎵"), clean("Mix 🎵"))
        self.assertRegex(clean("Mix 🎵"), r"^Mix_[0-9a-f]{6}$")
        for dev in ("CON", "con", "PRN", "AUX", "NUL", "COM1", "lpt9", "NUL.old", "../CON"):
            with self.subTest(dev=dev):
                self.assertNotIn(clean(dev).split(".")[0].upper(), DRS._WINDOWS_RESERVED)
        for long in ("x" * 500, "漢" * 500, "🎵" + "漢" * 500):
            self.assertLessEqual(len(clean(long).encode("utf-8")), DRS._MAX_SNAP_BYTES)
        snap = self._snap()
        self.assertEqual(self._post("branch", snapshot_id=snap["id"], new_name="CON")[1]["branch_name"], "Remix_CON")
        res = self._post("branch", snapshot_id=snap["id"], new_name="é漢字")[1]
        self.assertTrue((self.sess / "é漢字.ardour").is_file(), res)


# A page small enough for node: elements, a document and localStorage.
_JS_PAGE = r"""
const window = globalThis;
const store = {};
window.localStorage = {
  getItem: (k) => (k in store ? store[k] : null),
  setItem: (k, v) => { store[k] = String(v); },
};
function makeEl(tag) {
  const attrs = {};
  const listeners = {};
  const classes = new Set();
  const el = {
    tagName: String(tag || 'div').toUpperCase(),
    nodeType: 1,
    isConnected: true,
    hidden: false,
    disabled: false,
    id: '',
    className: '',
    value: '',
    children: [],
    style: {},
    dataset: {},
    classList: {
      add(c) { classes.add(c); },
      remove(c) { classes.delete(c); },
      contains(c) { return classes.has(c); },
    },
    setAttribute(k, v) { attrs[k] = String(v); if (k === 'id') this.id = String(v); },
    getAttribute(k) { return attrs[k] || null; },
    append(...kids) {
      for (const k of kids) {
        if (k && typeof k === 'object') { k.parentNode = this; this.children.push(k); }
        else if (k != null) { this._text = (this._text || '') + String(k); }
      }
    },
    appendChild(k) { this.append(k); return k; },
    replaceChildren(...kids) { this.children = []; this._text = ''; this.append(...kids); },
    contains(node) {
      if (node === this) return true;
      return this.children.some((c) => c && typeof c.contains === 'function' && c.contains(node));
    },
    addEventListener(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const c of (n.children || [])) {
          if (sel === '[data-action]' && c.getAttribute && c.getAttribute('data-action')) out.push(c);
          if (sel === '.hx-tt-item' && (String(c.className || '').includes('hx-tt-item') || (c.classList && c.classList.contains('hx-tt-item')))) out.push(c);
          walk(c);
        }
      };
      walk(this);
      return out;
    },
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
  };
  return el;
}
globalThis.document = {
  readyState: 'complete',
  activeElement: null,
  body: makeEl('body'),
  documentElement: makeEl('html'),
  createElement: makeEl,
  createTextNode: (t) => String(t),
  getElementById: () => null,
  querySelector: () => null,
  querySelectorAll: () => [],
  addEventListener: () => {},
};
"""


def _run_node(script: str) -> dict:
    """Run a script in node and return the JSON it prints on its last line. The script goes in as a file: a command
    line holds only 32 kB on Windows."""
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "check.js"
        f.write_text(script, encoding="utf-8")
        proc = subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
    if proc.returncode != 0:
        raise AssertionError(proc.stderr)
    return json.loads(proc.stdout.strip().splitlines()[-1])


@unittest.skipUnless(shutil.which("node"), "node is required for JS checks")
class TestFrontendStemsAndTimeTravelJs(unittest.TestCase):
    def test_no_double_slash_comments_in_edited_js(self):
        for fname in ("stem_separate.js", "snapshots.js", "mix_snapshots.js"):
            text = (DAW_JS_DIR / fname).read_text(encoding="utf-8")
            for lineno, line in enumerate(text.splitlines(), 1):
                self.assertNotIn("//", line, f"{fname}:{lineno} contains '//'")

    def test_stem_separate_deep_modes_parent_mute_and_selector(self):
        js_src = (DAW_JS_DIR / "stem_separate.js").read_text(encoding="utf-8")
        script = r"""
const window = globalThis;
const autoSnaps = [];
function makeEl(tag) {
  const attrs = {};
  const listeners = {};
  const el = {
    tagName: String(tag || 'div').toUpperCase(),
    className: '',
    textContent: '',
    children: [],
    parentNode: null,
    _html: '',
    set innerHTML(v) { this._html = String(v); if (v === '') this.children = []; },
    get innerHTML() { return this._html; },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k]; },
    appendChild(c) { c.parentNode = this; this.children.push(c); return c; },
    removeChild(c) { const i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); },
    addEventListener(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
    click() { (listeners.click || []).forEach((fn) => fn()); },
  };
  return el;
}
globalThis.document = {
  body: makeEl('body'),
  createElement: makeEl,
};
const HX = window.HX = {
  S: {
    session: {
      tempo: 120,
      sampleRate: 48000,
      tracks: [
        { id: 't1', name: 'Live Drums', kind: 'audio', mute: false, clips: [{ id: 'c1', name: 'Drum Kit Take', kind: 'audio', start: 0, len: 8 }] },
      ],
    },
    ui: { trackId: 't1', clipId: 'c1', trackSel: ['t1'], clipSel: ['c1'] },
    history: [],
    future: [],
  },
  opHandlers: {},
  api: { inApp: false },
  mcp: { connected: false },
  timeTravel: { autoSnapshot: (t, s, o) => autoSnaps.push({ t, s, o }) },
  toast: () => {},
  emit: () => {},
  log: () => {},
  track: (id) => HX.S.session.tracks.find((t) => t.id === id),
  select: (tid, cid) => { HX.S.ui.trackId = tid; HX.S.ui.clipId = cid || null; },
  commit: async (label, ops) => {
    for (const o of ops) { HX.opHandlers[o.param].apply(o, o.after); }
    HX.S.history.push({ label, ops });
  },
  undo: async () => {
    const entry = HX.S.history.pop();
    for (const o of [...entry.ops].reverse()) { HX.opHandlers[o.param].apply(o, o.before); }
  },
};
__JS__
(async () => {
  const tr = HX.S.session.tracks[0];
  const cl = tr.clips[0];
  const deep = HX.stemSeparate.deepMenuItems(tr, cl);
  const ctx = HX.stemSeparate.clipContextActions(tr, cl);
  const created = await HX.stemSeparate.separateClip(tr, cl, 'drum_explode');
  const parentMutedAfter = [tr.mute, !!cl.muted];
  const parentStillExists = HX.S.session.tracks.some((t) => t.id === 't1');
  const groupParents = created.map((t) => t.groupParentId);
  const roles = created.map((t) => t.stemRole);

  await HX.undo();
  const parentMutedAfterUndo = [tr.mute, !!cl.muted];

  const container = makeEl('div');
  HX.stemSeparate.renderModeSelector(container, { track: tr, clip: cl });
  const selectorCount = container.children[0].children[1].children.length;

  console.log(JSON.stringify({
    deepLabels: deep.map((d) => d.label),
    ctxCount: ctx.length,
    roles,
    parentMutedAfter,
    parentStillExists,
    groupParents,
    parentMutedAfterUndo,
    autoSnapsCount: autoSnaps.length,
    selectorCount,
  }));
})().catch((e) => { console.error(e); process.exit(1); });
""".replace("__JS__", js_src)
        out = _run_node(script)
        self.assertEqual(out["roles"], ["kick", "snare", "toms", "hihat", "crash", "ride"])
        self.assertTrue(out["parentStillExists"])
        self.assertEqual(out["parentMutedAfter"], [False, True])        # the clip that was split, not its track
        self.assertEqual(out["parentMutedAfterUndo"], [False, False])
        self.assertEqual(out["groupParents"], ["t1"] * 6)
        self.assertEqual(out["autoSnapsCount"], 1)
        self.assertEqual(out["selectorCount"], 6)
        # Beginner-friendly labels: zero engineering jargon
        for lbl in out["deepLabels"]:
            self.assertNotIn("MDX23C", lbl)
            self.assertNotIn("Roformer", lbl)

    def test_timetravel_drawer_render_restore_branch_and_audition(self):
        util_src = (DAW_JS_DIR / "util.js").read_text(encoding="utf-8")
        snap_src = (DAW_JS_DIR / "snapshots.js").read_text(encoding="utf-8")
        mix_src = (DAW_JS_DIR / "mix_snapshots.js").read_text(encoding="utf-8")
        script = r"""
__PAGE__
globalThis.HX = window.HX = {
  S: {
    session: { name: 'Demo Song', path: '/tmp/demo', tracks: [], snapshots: [] },
    history: [{ label: 'Fader tweak' }],
  },
  mcp: { connected: false },
  api: { inApp: false },
  allTracks: () => [],
  toast: () => {},
  log: () => {},
};
__UTIL__
__SNAP__
__MIX__
(async () => {
  const s1 = await HX.timeTravel.createSnapshot('stem_separate', 'Exploded Drums', 4, null);
  const s2 = await HX.timeTravel.createSnapshot('mix_edit', 'Vocal Up +2 dB', 6, null);
  const restored = await HX.timeTravel.restore(s1.snapshot.id);
  const branched = await HX.timeTravel.branch(s1.snapshot.id, 'Acoustic_Version');

  await HX.timeTravelDrawer.open();
  const drawer = document.body.children.find((c) => c.id === 'hxMixSnaps');
  const ttItems = drawer.querySelectorAll('.hx-tt-item');

  /* Audition toggles playing state on and off */
  HX.timeTravelDrawer.audition(s1.snapshot);
  const playingId = HX.timeTravelDrawer.state.ttAuditionId;
  HX.timeTravelDrawer.stopAudition();
  const afterStopId = HX.timeTravelDrawer.state.ttAuditionId;

  /* Mix Snapshots open still defaults to mix tab */
  HX.mixSnapshots.open();
  const mixTab = HX.mixSnapshots.state.tab;

  console.log(JSON.stringify({
    restoredOk: restored.ok,
    backupTrigger: restored.backup_snapshot.trigger,
    branchIsBranch: branched.branch.is_branch,
    branchName: branched.branch_name,
    renderedItemCount: ttItems.length,
    time12h: s1.snapshot.timestamp_12h,
    playingIdMatches: playingId === s1.snapshot.id,
    afterStopId,
    mixTab,
  }));
})().catch((e) => { console.error(e); process.exit(1); });
""".replace("__PAGE__", _JS_PAGE).replace("__UTIL__", util_src).replace("__SNAP__", snap_src).replace("__MIX__", mix_src)
        out = _run_node(script)
        self.assertTrue(out["restoredOk"])
        self.assertEqual(out["backupTrigger"], "pre_restore_backup")
        self.assertTrue(out["branchIsBranch"])
        self.assertEqual(out["branchName"], "Acoustic_Version")
        self.assertGreaterEqual(out["renderedItemCount"], 4)
        self.assertRegex(out["time12h"], r"^(1[0-2]|[1-9]):[0-5][0-9] (AM|PM)$")
        self.assertTrue(out["playingIdMatches"])
        self.assertIsNone(out["afterStopId"])
        self.assertEqual(out["mixTab"], "mix")

    def _live_page(self, body: str) -> dict:
        """Run `body` on a page inside the app: HX.api answers from `reply(method, url)`, an Error is thrown."""
        script = r"""
__PAGE__
const toasts = [], posted = [], emitted = [];
let reply = () => ({ ok: true });
const answer = async (method, url, data) => {
  posted.push({ method, url, data });
  const r = reply(method, url);
  if (r instanceof Error) throw r;
  return r;
};
globalThis.HX = window.HX = {
  S: { session: { name: 'Song', path: '/songs/Song', tracks: [], snapshots: [] }, history: [] },
  mcp: { connected: false, disconnect() { this.connected = false; } },
  api: { inApp: true, get: (u) => answer('GET', u), post: (u, b) => answer('POST', u, b) },
  allTracks: () => [],
  toast: (m) => toasts.push(m),
  log: () => {},
};
__UTIL__
HX.toast = (m) => toasts.push(m);
HX.log = () => {};
const realEmit = HX.emit;
HX.emit = (n, d) => { emitted.push(n); return realEmit ? realEmit(n, d) : undefined; };
__SNAP__
__MIX__
const textOf = (n) => (n._text || '') + (n.children || []).map(textOf).join(' ');
const drawerText = () => textOf(document.body.children.find((c) => c.id === 'hxMixSnaps'));
const settle = () => new Promise((r) => setTimeout(r, 20));
(async () => {
  const out = {};
__BODY__
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        for key, fname in (("__UTIL__", "util.js"), ("__SNAP__", "snapshots.js"), ("__MIX__", "mix_snapshots.js")):
            script = script.replace(key, (DAW_JS_DIR / fname).read_text(encoding="utf-8"))
        return _run_node(script.replace("__PAGE__", _JS_PAGE).replace("__BODY__", body))

    def test_in_the_app_a_failure_is_never_replaced_by_the_demo(self):
        out = self._live_page(r"""
  const TT = HX.timeTravel;
  out.runs = [];
  for (const r of [new Error('disk full'), { ok: false, error: 'disk full' }, null]) {
    reply = () => r;
    out.runs.push({
      list: await TT.list(),
      snap: await TT.createSnapshot('manual', 'Take', 2, null),
      auto: await TT.autoSnapshot('auto', 'Take'),
      restore: await TT.restore('tt_1'),
      branch: await TT.branch('tt_1', 'Alt'),
    });
  }
  out.runsEmitted = emitted.filter((n) => n === 'timetravel').length;
  out.stored = Object.keys(store).length;
  HX.S.session = { name: 'Never saved', tracks: [] };   /* no folder yet: short-circuit cleanly without firing a doomed HTTP 400 */
  posted.length = 0;
  reply = () => new Error('should not be called');
  out.noFolder = await TT.list();
  out.noFolderSnap = await TT.createSnapshot('manual', 'Take', 1, null);
  out.noFolderCalls = posted.length;
  out.storedAfter = Object.keys(store).length;
""")
        for i, run in enumerate(out["runs"]):
            for what, res in run.items():
                with self.subTest(i=i, what=what):
                    self.assertIs(res["ok"], False)
                    self.assertTrue(res["error"])
                    self.assertNotIn("demo", res)
                    self.assertNotIn("Initial Human Take", json.dumps(res))
                    if i < 2:
                        self.assertEqual(res["error"], "disk full")
            self.assertEqual(run["list"]["snapshots"], [])
        self.assertEqual((out["stored"], out["runsEmitted"]), (0, 0))
        self.assertEqual(out["noFolderCalls"], 0)
        self.assertIs(out["noFolder"]["unsaved"], True)
        self.assertIn("Save your song first", out["noFolder"]["notice"])
        self.assertIs(out["noFolderSnap"]["ok"], False)
        self.assertEqual(out["noFolderSnap"]["code"], "session_unsaved")
        self.assertEqual(out["storedAfter"], 0)

    def test_an_unsaved_song_gets_a_next_step_and_never_a_parameter_name(self):
        """The app's own answers for a song with no folder, shown in the drawer: friendly words, no `session_dir`."""
        replies = {
            "list": DRS.handle_timetravel_get("/api/daw/timetravel/list", {"session_dir": ""})[1],
            **{what: DRS.handle_timetravel_post(f"/api/daw/timetravel/{what}", {"session_dir": ""})[1]
               for what in ("snapshot", "restore", "branch")},
        }
        old = {what: {"ok": False, "error": "session_dir is required (or open and save a session first)"} for what in replies}
        for name, answers in (("this app", replies), ("raw words from the API", old)):
            for thrown in (False, True):         # HX.api throws on a 400 and puts the answer on the error's `body`
                with self.subTest(name, thrown=thrown):
                    out = self._live_page(r"""
  const answers = __ANSWERS__, thrown = __THROWN__;
  reply = (method, url) => {
    const a = answers[url.split('?')[0].split('/').pop()];
    return thrown ? Object.assign(new Error(a.error), { status: 400, body: a }) : a;
  };
  HX.S.session = { name: 'Untitled', tracks: [], snapshots: [] };
  const D = HX.timeTravelDrawer;
  await D.open();
  out.opened = drawerText();
  D.state.ttNameDraft = 'Chorus';
  const refused = await D.captureNow('Chorus');
  await D.captureNow('');
  out.refused = [refused.ok, D.state.ttNameDraft];
  out.toasts = toasts.slice();
  const id = D.state.ttSnapshots[0].id;
  posted.length = 0;
  out.practice = [(await HX.timeTravel.restore(id)).ok, (await HX.timeTravel.branch(id, 'Alt')).ok, posted.length];
  await HX.timeTravel.restore('tt_1');
  await HX.timeTravel.branch('tt_1', 'Alt');
  out.auto = await HX.timeTravel.autoSnapshot('stem_separate', 'Split');
  await D.refresh();
  out.all = drawerText() + ' ' + toasts.join(' ') + ' ' + JSON.stringify(out.auto);
""".replace("__ANSWERS__", json.dumps(answers)).replace("__THROWN__", json.dumps(thrown)))
                    self.assertIn("Save your song first to track live Time Travel milestones — "
                                  "Practice Preview snapshots are available below.", out["opened"])
                    self.assertIn("Initial Human Take", out["opened"])       # there is a snapshot below, as it says
                    self.assertNotIn("Could not read your version history", out["opened"])
                    self.assertNotIn("the demo song", out["opened"])
                    self.assertEqual(out["toasts"], ["Save your song first to capture a live Time Travel milestone."] * 2)
                    self.assertEqual(out["refused"], [False, "Chorus"])      # nothing saved; the typed name stays
                    self.assertEqual(out["practice"], [True, True, 0])       # practice snapshots never go to the app
                    self.assertNotIn("session_dir", out["opened"] + out["all"])

    def test_the_milestone_you_just_saved_can_be_restored(self):
        """Save a milestone, try something bold, go back: the newest milestone's button works too."""
        out = self._live_page(r"""
  const snap = { id: 'tt_1', summary: 'Before', trigger: 'manual', timestamp_12h: '8:00 PM' };
  reply = (m, url) => url.includes('/list') ? { ok: true, snapshots: [snap], active_id: 'tt_1' } : { ok: true, active_id: 'tt_1' };
  const D = HX.timeTravelDrawer;
  await D.open();
  const drawer = document.body.children.find((c) => c.id === 'hxMixSnaps');
  const btn = drawer.querySelectorAll('[data-action]').find((b) => b.getAttribute('data-action') === 'tt-restore-tt_1');
  out.label = textOf(btn).trim();
  out.disabled = !!btn.disabled || btn.getAttribute('disabled') !== null;
""")
        self.assertEqual((out["label"], out["disabled"]), ("Restore", False))

    def test_the_drawer_shows_failures_and_keeps_the_typed_name(self):
        out = self._live_page(r"""
  const D = HX.timeTravelDrawer;
  reply = () => new Error('history is unreadable');
  await D.open();
  out.drawer = drawerText();
  await D.captureNow('Chorus');
  out.toasts = toasts.slice();
  D.state.ttBranchingId = 'tt_1';
  D.state.ttBranchDraft = 'Alt';
  await D.branch('tt_1', 'Alt');
  out.draft = [D.state.ttBranchingId, D.state.ttBranchDraft];
""")
        self.assertIn("history is unreadable", out["drawer"])
        self.assertNotIn("No Time Travel milestones yet", out["drawer"])
        self.assertTrue(any("not saved" in t and "history is unreadable" in t for t in out["toasts"]), out["toasts"])
        self.assertFalse(any(t.startswith("Saved") for t in out["toasts"]))
        self.assertEqual(out["draft"], ["tt_1", "Alt"])

    def test_a_live_restore_connects_to_the_engine_again(self):
        out = self._live_page(r"""
  let connects = 0;
  const during = [];
  HX.refreshSnapshots = async () => [];
  HX.connectEngine = async () => { connects++; HX.mcp.connected = true; };
  const go = async (r) => {
    HX.mcp.connected = true;
    connects = 0;
    reply = () => { during.push(HX.reopening); return r; };
    const res = await HX.timeTravel.restore('tt_1');
    return [res.ok, connects, HX.reopening];
  };
  out.good = await go({ ok: true });
  out.saveFailed = await go(Object.assign(new Error('not saved'), { body: { code: 'save_failed' } }));
  out.openFailed = await go(Object.assign(new Error('not opened'), { body: { code: 'engine_open_failed' } }));
  out.during = during;
""")
        self.assertEqual(out["good"], [True, 1, False])
        self.assertEqual(out["saveFailed"], [False, 0, False])
        self.assertEqual(out["openFailed"], [False, 1, False])
        self.assertEqual(out["during"], [True, True, True])

    def test_audition_says_why_it_cannot_play(self):
        out = self._live_page(r"""
  const D = HX.timeTravelDrawer;
  const players = [];
  globalThis.Audio = class {
    constructor() { this.on = {}; players.push(this); }
    addEventListener(ev, fn) { this.on[ev] = fn; }
    play() { return refuse ? Promise.reject(new Error('NotSupportedError')) : Promise.resolve(); }
    pause() {}
  };
  let refuse = true;
  const respond = (status, type, body) => {
    globalThis.fetch = async () => ({ ok: status < 400, status, headers: { get: () => type }, json: async () => body });
  };
  const snap = { id: 'tt_1', summary: 'Take', preview_relpath: 'x/p.wav' };
  const listen = async () => { toasts.length = 0; D.audition(snap); await settle(); return [toasts.slice(), D.state.ttAuditionId]; };
  respond(404, 'application/json', { ok: false, error: 'No preview audio found' });
  out.json = await listen();
  respond(200, 'application/json; charset=utf-8', { ok: true, path: '/x' });
  out.pathOnly = await listen();
  respond(200, 'text/html', null);
  out.html = await listen();

  refuse = false;                                         /* one that plays, then is stopped by hand: nothing to say */
  toasts.length = 0;
  D.audition(snap);
  out.playing = D.state.ttAuditionId;
  const last = players[players.length - 1];
  D.stopAudition();
  last.on.error();
  await settle();
  out.afterStop = [toasts.slice(), D.state.ttAuditionId];

  const before = players.length;                          /* nothing was recorded: said, not replaced by a chime */
  toasts.length = 0;
  D.audition({ id: 'tt_2', summary: 'Take' });
  out.none = [toasts.slice(), D.state.ttAuditionId, players.length - before];
""")
        for key, want in (("json", "No preview audio found"), ("pathOnly", "did not send audio"), ("html", "did not send audio")):
            with self.subTest(key=key):
                self.assertEqual(len(out[key][0]), 1, out[key])
                self.assertIn(want, out[key][0][0])
                self.assertIsNone(out[key][1])
        self.assertEqual(out["playing"], "tt_1")
        self.assertEqual(out["afterStop"], [[], None])
        self.assertIn("No audio preview", out["none"][0][0])
        self.assertEqual(out["none"][1:], [None, 0])

    def _live_split(self, body: str) -> dict:
        """Run `body` on a page whose engine keeps its own tracks, mutes included: a reload shows only what it knows."""
        script = r"""
const window = globalThis;
const toasts = [], calls = [], jobs = [];
let fail = '';
let nextId = 101;
let engine = [{ id: 'src', name: 'Lead Guitar', mute: false }];
const clip = { id: 'c1', name: 'Lead Guitar', kind: 'audio', start: 0, len: 8, path: '/a/take.wav' };
const page = () => engine.map((t) => ({ id: t.id, name: t.name, kind: 'audio', mute: t.mute, clips: t.id === 'src' ? [clip] : [] }));
const HX = window.HX = {
  S: { session: { name: 'Song', path: '/songs/Song', tempo: 120, sampleRate: 48000, tracks: page() }, ui: {}, history: [] },
  opHandlers: {},
  api: {
    inApp: true,
    post: async (u, b) => {
      jobs.push(b);
      return { ok: true, status: 'done', job_id: 'j', stems: [{ role: 'vocals', path: '/a/v.wav' }, { role: 'instrumental', path: '/a/i.wav' }] };
    },
    get: async () => ({}),
  },
  mcp: {
    connected: true,
    tools: ['tracks_add', 'session_import_audio', 'track_remove', 'track_set_mute'],
    call: async (name, a) => {
      calls.push([name, a.id || a.track_id || a.name, a.value]);
      if (fail === name) throw new Error(name + ' refused');
      if (name === 'tracks_add') { const id = 'eng-' + nextId++; engine.push({ id, name: a.name, mute: false }); return { id }; }
      if (name === 'track_set_mute') engine.find((t) => t.id === a.id).mute = a.value;
      if (name === 'track_remove') engine = engine.filter((t) => t.id !== a.track_id);
      return {};
    },
  },
  toast: (m) => toasts.push(m),
  log: () => {}, emit: () => {}, select: () => {},
  track: (id) => HX.S.session.tracks.find((t) => t.id === id),
  reloadKeepingHistory: async () => { HX.S.session.tracks = page(); },
  commit: async (label, ops) => {                        /* as store.js: apply, send, and put back what was refused */
    const [o] = ops, h = HX.opHandlers[o.param];
    h.apply(o, o.after);
    try { await h.send(o, o.after); HX.S.history.push(o); }
    catch (e) { o.failed = true; h.apply(o, o.before); toasts.push('Engine refused: ' + e.message); }
  },
  undo: async () => {
    const o = HX.S.history[HX.S.history.length - 1], h = HX.opHandlers[o.param];
    h.apply(o, o.before);
    try { await h.send(o, o.before); HX.S.history.pop(); } catch (e) { h.apply(o, o.after); }
  },
};
__JS__
const srcMutes = () => [engine[0].mute, HX.track('src').mute];
const ids = () => [engine.map((t) => t.id), HX.S.session.tracks.map((t) => t.id)];
const split = (mode, opts) => HX.stemSeparate.separateClip(HX.track('src'), clip, mode || 'vocals', opts);
(async () => {
  const out = {};
__BODY__
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        js = (DAW_JS_DIR / "stem_separate.js").read_text(encoding="utf-8")
        return _run_node(script.replace("__JS__", js).replace("__BODY__", body))

    def test_a_live_split_mutes_the_original_in_the_engine_and_undo_unmutes_it(self):
        out = self._live_split(r"""
  const made = await split();
  out.made = made.length;
  out.first = calls[0];
  out.muted = srcMutes();
  out.roles = HX.S.session.tracks.slice(1).map((t) => [t.stemRole, t.groupParentId]);
  calls.length = 0;
  await HX.undo();
  out.undoFirst = calls[0];
  out.unmuted = srcMutes();
  out.ids = ids();
""")
        self.assertEqual(out["made"], 2)
        self.assertEqual(out["first"], ["track_set_mute", "src", True])      # before any stem can sound
        self.assertEqual(out["muted"], [True, True])                          # and still so after the reload
        self.assertEqual(out["roles"], [["vocals", "src"], ["instrumental", "src"]])
        self.assertEqual(out["undoFirst"], ["track_set_mute", "src", False])
        self.assertEqual(out["unmuted"], [False, False])
        self.assertEqual(out["ids"], [["src"], ["src"]])

    def test_the_new_tracks_play_as_loud_and_where_the_original_did(self):
        out = self._live_split(r"""
  HX.mcp.tools.push('track_set_fader_db', 'track_set_pan');
  const call = HX.mcp.call, set = [];
  HX.mcp.call = (name, a) => { if (/fader|pan/.test(name)) set.push([name, a.id, a.db !== undefined ? a.db : a.position]); return call(name, a); };
  Object.assign(HX.track('src'), { faderDb: -7.5, pan: 0.5 });
  await split();
  out.set = set;
""")
        self.assertEqual(out["set"], [[tool, track, value] for track in ("eng-101", "eng-102")
                                      for tool, value in (("track_set_fader_db", -7.5), ("track_set_pan", 0.25))])

    def test_a_split_of_one_clip_leaves_the_tracks_other_clips_heard(self):
        out = self._live_split(r"""
  HX.mcp.tools.push('region_mute');
  const second = { id: 'c2', name: 'Lead Guitar.2', kind: 'audio', start: 8, len: 8, path: '/a/take.wav' };
  HX.reloadKeepingHistory = async () => { HX.S.session.tracks = page(); HX.track('src').clips = [clip, second]; };
  const call = HX.mcp.call, regions = [];
  HX.mcp.call = (name, a) => { if (name === 'region_mute') regions.push([a.region_id, a.muted]); return call(name, a); };
  await HX.reloadKeepingHistory();
  await split();
  out.split = [srcMutes(), !!clip.muted, !!second.muted, HX.S.session.tracks.length];
  await HX.undo();
  out.undone = [srcMutes(), !!clip.muted, !!second.muted, HX.S.session.tracks.length];
  second.muted = true;                                  /* nothing else is heard on the track: still only the clip */
  await split();
  out.alone = [srcMutes(), !!clip.muted];
  out.regions = regions.slice();
""")
        self.assertEqual(out["split"], [[False, False], True, False, 3])
        self.assertEqual(out["undone"], [[False, False], False, False, 1])
        self.assertEqual(out["alone"], [[False, False], True])
        self.assertEqual(out["regions"], [["c1", True], ["c1", False], ["c1", True]])

    def test_the_split_picker_closes_with_escape_or_a_click_elsewhere(self):
        js = (DAW_JS_DIR / "stem_separate.js").read_text(encoding="utf-8")
        for event, handler in (("keydown", "onPickerKey"), ("pointerdown", "onPickerOutside")):
            for verb in ("add", "remove"):
                self.assertIn(f"document.{verb}EventListener('{event}', {handler}, true)", js)

    def test_a_track_muted_by_the_person_stays_muted_after_undo(self):
        out = self._live_split(r"""
  engine[0].mute = true;
  await HX.reloadKeepingHistory();
  await split();
  await HX.undo();
  out.mutes = srcMutes();
  out.sent = calls.filter((c) => c[0] === 'track_set_mute').length;
""")
        self.assertEqual(out, {"mutes": [True, True], "sent": 0})

    def test_a_refused_live_split_leaves_the_session_as_it_was(self):
        for tool in ("track_set_mute", "session_import_audio"):
            with self.subTest(tool=tool):
                out = self._live_split(r"""
  fail = '__TOOL__';
  out.made = await split();
  out.mutes = srcMutes();
  out.ids = ids();
  out.toasts = toasts;
""".replace("__TOOL__", tool))
                self.assertIsNone(out["made"])
                self.assertEqual(out["mutes"], [False, False])
                self.assertEqual(out["ids"], [["src"], ["src"]])
                self.assertTrue(any("refused" in t for t in out["toasts"]))
                self.assertFalse(any(t.startswith("Separated") for t in out["toasts"]), out["toasts"])

    def test_an_undo_the_engine_refuses_keeps_the_original_muted(self):
        out = self._live_split(r"""
  await split();
  fail = 'track_remove';
  await HX.undo();
  out.mutes = srcMutes();
  out.ids = ids();
  fail = '';
  await HX.undo();
  out.after = [srcMutes(), ids()];
""")
        both = ["src", "eng-101", "eng-102"]
        self.assertEqual(out["mutes"], [True, True])
        self.assertEqual([sorted(x) for x in out["ids"]], [sorted(both)] * 2)
        self.assertEqual(out["after"], [[False, False], [["src"], ["src"]]])

    def test_the_page_never_guesses_a_role_from_a_name(self):
        out = self._live_split(r"""
  const S = HX.stemSeparate;
  out.roles = ['Lead Guitar', 'Beat Kit', 'Drums', 'Vocals'].map((name) => S.inferClipRole({ name }, { name }));
  out.told = S.inferClipRole({ name: 'x', stemRole: 'Vocals' }, { name: 'x' });
  const send = async (role, mode, opts) => {
    HX.track('src').stemRole = role;
    await split(mode, opts);
    await HX.undo();
    const j = jobs.pop();
    return [j.skip_stage1 || false, j.clip_role || ''];
  };
  out.named = await send('', 'vocal_split');
  out.stem = await send('vocals', 'vocal_split');
  out.ticked = await send('', 'vocal_split', { skipStage1: true });
  out.unticked = await send('vocals', 'vocal_split', { skipStage1: false });
""")
        self.assertEqual(out["roles"], ["", "", "", ""])
        self.assertEqual(out["told"], "vocals")
        self.assertEqual(out["named"], [False, ""])
        self.assertEqual(out["stem"], [False, "vocals"])         # the app skips on the exact role
        self.assertEqual(out["ticked"], [True, ""])
        self.assertEqual(out["unticked"], [False, ""])


    # ---- a song that was opened again: the page knows a clip's id, not its file
    REOPENED = r"""
  delete clip.path;
  Object.assign(clip, { id: 'region-77', real: true, source: 'take%L.wav', pos: 0, lenS: 192000, offS: 0 });
  HX.mcp.tools.push('region_get_info');
  const engineCall = HX.mcp.call, asked = [];
  let info = { regionId: 'region-77', sourceFiles: ['/songs/Song/interchange/Song/audiofiles/take%L.wav', '/songs/Song/interchange/Song/audiofiles/take%R.wav'],
    sourceStartSamples: 24000, startSample: 0, lengthSamples: 96000 };
  HX.mcp.call = async (name, a, o) => {
    if (name !== 'region_get_info') return engineCall(name, a, o);
    asked.push(a.regionId);
    if (!info) throw new Error('no such region');
    return info;
  };
  const urls = [], post = HX.api.post;
  HX.api.post = async (u, b) => { urls.push(u); return post(u, b); };
"""

    def test_a_reopened_song_asks_the_engine_for_the_clips_file(self):
        out = self._live_split(self.REOPENED + r"""
  out.made = (await split('4stem')).map((t) => t.isLiveStem);
  out.asked = asked; out.urls = urls; out.job = jobs[0];
""")
        self.assertEqual(out["asked"], ["region-77"])
        self.assertEqual(out["urls"], ["/api/daw/separate-stems"])
        self.assertEqual(out["job"]["path"], "/songs/Song/interchange/Song/audiofiles/take%L.wav")
        self.assertEqual(len(out["job"]["paths"]), 2)                          # both channels of a stereo import
        self.assertEqual([out["job"]["source_offset_s"], out["job"]["length_s"]], [0.5, 2])
        self.assertEqual(out["made"], [True, True])                            # the app's own stems, not sample ones

    def test_a_reopened_song_without_the_models_says_so_and_adds_no_track(self):
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "Song"
            src = _write_wav(sess / "interchange" / "Song" / "audiofiles" / "take.wav")
            before = src.read_bytes()
            missing = ImportError("stem separation: uv pip install -e '.[ml]' (or give stems you already have with --stems DIR)")
            for mode in ("4stem", "drum_explode"):
                with self.subTest(mode=mode), _stage2_installed(False), \
                        mock.patch.object(ears_separate, "python_runner_installed", return_value=False), \
                        mock.patch.object(ears_separate, "separate_to", side_effect=missing):
                    code, reply = daw_stems.handle_post("/api/daw/separate-stems", {
                        "path": str(src), "session_dir": str(sess), "mode": mode, "sync": True,
                        "source_offset_s": 0.02, "length_s": 0.05})
                    self.assertEqual(code, 200)
                    extra, size = (("“Stem separation and audio to MIDI”", "about 1 GB, plus a 440 MB model") if mode == "drum_explode"
                                   else ("“Fast stem separation”", "about 615 MB"))
                    for part in (extra, size, "Setup → Extras", "Your song was not changed"):
                        self.assertIn(part, reply["error"])
                    self.assertTrue(reply["missing_ml"])
                    out = self._live_split(self.REOPENED + r"""
  const reply = __REPLY__;
  HX.api.post = async (u, b) => { urls.push(u); jobs.push(b); return reply; };
  window.openSetup = (step) => { out.opened = step; };
  const said = HX.toast;
  HX.toast = (m, ms, o) => { said(m); if (o && o.action) o.action.onClick(); };
  out.made = await split('__MODE__');
  out.asked = asked; out.urls = urls; out.toasts = toasts;
  out.ids = ids(); out.mutes = srcMutes(); out.history = HX.S.history.length;
""".replace("__REPLY__", json.dumps(reply)).replace("__MODE__", mode))
                    self.assertIsNone(out["made"])
                    self.assertEqual(out["asked"], ["region-77"])
                    self.assertEqual(out["urls"], ["/api/daw/separate-stems"])
                    self.assertEqual([out["toasts"][-1], out["opened"]], [reply["error"], "extras"])
                    self.assertFalse(any(t.startswith("Separated") for t in out["toasts"]), out["toasts"])
                    self.assertEqual(out["ids"], [["src"], ["src"]])
                    self.assertEqual([out["mutes"], out["history"]], [[False, False], 0])
            self.assertEqual(src.read_bytes(), before)
            self.assertEqual([p for p in sess.rglob("*") if p.is_file()], [src])   # nothing half-made is left

    def test_in_the_app_sample_stems_never_stand_in_for_a_clip_without_a_file(self):
        out = self._live_split(self.REOPENED + r"""
  const run = async (prepare) => {
    toasts.length = urls.length = 0;
    prepare();
    const made = await split('4stem');
    return [made, toasts.slice(), urls.slice(), ids(), srcMutes(), HX.S.history.length];
  };
  delete clip.source;
  out.unknown = await run(() => { info = null; });
  out.demoSong = await run(() => { HX.userMock = true; HX.mcp.connected = false; });
  out.noSong = await run(() => { HX.userMock = false; delete HX.S.session.path; clip.source = 'Take 1.wav'; });
  out.engineOnly = await run(() => { HX.api.inApp = false; HX.mcp.connected = true; });
""")
        hint = "Open a song and select an audio clip first to split stems"
        for key, want in (("unknown", "could not be found"), ("demoSong", hint), ("noSong", hint), ("engineOnly", "needs HypnoDAW")):
            with self.subTest(key=key):
                made, toasts, urls, ids, mutes, history = out[key]
                self.assertIsNone(made)
                self.assertEqual(len(toasts), 1, toasts)
                self.assertIn(want, toasts[0])
                self.assertEqual([urls, ids, mutes, history], [[], [["src"], ["src"]], [False, False], 0])

    def test_a_printed_amp_track_mutes_the_dry_track_and_undo_takes_both_back(self):
        out = self._live_split(r"""
  const file = { path: '/songs/Song/amp-prints/Lead Guitar - Tweed.wav', name: 'Lead Guitar · Tweed', label: 'Tweed' };
  const print = () => HX.stemSeparate.addCompanionTrack(HX.track('src'), clip, file, 'Print Amp Tone');
  out.made = !!(await print());
  out.names = engine.map((t) => t.name); out.mutes = srcMutes(); out.calls = calls.map((c) => c[0]);
  await HX.undo();
  out.undone = [engine.map((t) => t.name), srcMutes(), HX.S.history.length];
  fail = 'session_import_audio';
  out.refused = [await print(), engine.map((t) => t.name), srcMutes()];
""")
        self.assertTrue(out["made"])
        self.assertEqual(out["names"], ["Lead Guitar", "Lead Guitar · Tweed"])
        self.assertEqual(out["mutes"], [True, True])
        self.assertIn("session_import_audio", out["calls"])
        self.assertEqual(out["undone"], [["Lead Guitar"], [False, False], 0])
        self.assertEqual(out["refused"], [None, ["Lead Guitar"], [False, False]])

    def test_a_second_request_for_the_same_clip_waits_for_the_first(self):
        out = self._live_split(self.REOPENED + r"""
  const both = await Promise.all([split('4stem'), split('4stem')]);
  out.made = both.map((m) => (m ? m.length : null));
  out.jobs = jobs.length; out.toasts = toasts;
""")
        self.assertEqual([out["made"], out["jobs"]], [[2, None], 1])
        self.assertTrue(any("already being separated" in t for t in out["toasts"]))

    def test_timetravel_hides_play_button_when_milestone_has_no_preview(self):
        out = self._live_page(r"""
  reply = (method, url) => {
    if (url.includes('/timetravel/list')) {
      return {
        ok: true,
        active_id: 'tt_no_prev',
        count: 3,
        snapshots: [
          { id: 'tt_no_prev', trigger: 'manual', summary: 'No Preview Take', timestamp_12h: '2:10 PM', preview_relpath: null, has_preview: false },
          { id: 'tt_rel_prev', trigger: 'manual', summary: 'Has Relpath Preview', timestamp_12h: '2:05 PM', preview_relpath: '.hypnodaw_timetravel/previews/p.wav' },
          { id: 'tt_flag_prev', trigger: 'manual', summary: 'Has Flag Preview', timestamp_12h: '2:00 PM', has_preview: true },
        ],
      };
    }
    return { ok: true };
  };
  await HX.timeTravelDrawer.open();
  const drawer = document.body.children.find((c) => c.id === 'hxMixSnaps');
  const actions = drawer.querySelectorAll('[data-action]').map((n) => n.getAttribute('data-action'));
  out.playActions = actions.filter((a) => a && a.startsWith('tt-play-'));
""")
        self.assertNotIn("tt-play-tt_no_prev", out["playActions"])
        self.assertIn("tt-play-tt_rel_prev", out["playActions"])
        self.assertIn("tt-play-tt_flag_prev", out["playActions"])

    def test_restore_and_open_branch_hold_the_meter_stream_and_always_let_it_go(self):
        out = self._live_page(r"""
  let log = [], connectFails = false;
  HX.refreshSnapshots = async () => [];
  HX.liveEngine = { holdStream: () => log.push('hold ' + HX.reopening), resume: () => log.push('resume ' + HX.reopening) };
  HX.connectEngine = async () => { log.push('connect ' + HX.reopening); if (connectFails) throw new Error('no engine'); HX.mcp.connected = true; };
  HX.guardedPost = async (url, body, what, opts) => { opts.before(); log.push('open'); const r = reply('POST', url); if (r instanceof Error) throw r; return r; };
  const go = async (what, r, fails) => {
    log = []; connectFails = !!fails; HX.mcp.connected = true; reply = () => r;
    if (what === 'restore') await HX.timeTravel.restore('tt_1');
    else await HX.switchSnapshot({ name: 'Alt', file: '/songs/Song/Alt.ardour', current: false });
    return log.concat(String(HX.reopening));
  };
  out.restore = await go('restore', { ok: true });
  out.restoreFails = await go('restore', new Error('disk full'));
  out.branch = await go('branch', { connected: true });
  out.cancelled = await go('branch', null);
  out.branchFails = await go('branch', new Error('HTTP 500'));
  out.connectFails = await go('branch', { connected: true }, true);
""")
        self.assertEqual(out["restore"], ["hold true", "connect true", "resume false", "false"])
        self.assertEqual(out["restoreFails"], ["hold true", "resume false", "false"])
        self.assertEqual(out["branch"], ["hold true", "open", "connect true", "resume false", "false"])
        for key in ("cancelled", "branchFails"):
            self.assertEqual(out[key], ["hold true", "open", "resume false", "false"], key)
        self.assertEqual(out["connectFails"], out["branch"])

    def test_timetravel_branch_toast_offers_one_click_open_branch(self):
        out = self._live_page(r"""
  const toastCalls = [];
  const switched = [];
  HX.toast = (msg, ms, opts) => { toastCalls.push({ msg, ms, opts }); };
  HX.switchSnapshot = async (snap) => { switched.push(snap); return true; };
  reply = (method, url) => {
    if (url.includes('/timetravel/branch')) {
      return { ok: true, branch_name: 'Acoustic Alt', branch_path: '/songs/Song/Acoustic Alt.ardour', active_id: 'tt_1' };
    }
    return { ok: true, snapshots: [] };
  };
  const res = await HX.timeTravel.branch('tt_1', 'Acoustic Alt');
  out.ok = !!(res && res.ok);
  const last = toastCalls[toastCalls.length - 1];
  out.msg = last && last.msg;
  out.actionLabel = last && last.opts && last.opts.action && last.opts.action.label;
  if (last && last.opts && last.opts.action && last.opts.action.onClick) {
    await last.opts.action.onClick();
  }
  out.switched = switched;
  /* Fallback when switchSnapshot is not present */
  HX.switchSnapshot = null;
  await HX.timeTravel.branch('tt_1', 'Acoustic Alt');
  out.fallbackMsg = toastCalls[toastCalls.length - 1].msg;
""")
        self.assertTrue(out["ok"])
        self.assertIn("Acoustic Alt.ardour", out["msg"])
        self.assertEqual(out["actionLabel"], "Open Branch")
        self.assertEqual(out["switched"], [{"name": "Acoustic Alt", "file": "/songs/Song/Acoustic Alt.ardour", "current": False}])
        self.assertIn("Acoustic Alt.ardour", out["fallbackMsg"])
        self.assertIn("File", out["fallbackMsg"])


if __name__ == "__main__":
    unittest.main()
