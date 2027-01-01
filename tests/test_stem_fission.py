"""Unit tests for Meta Stem Fission (MIT) optional stem separation + vocal de-reverb backend."""
from __future__ import annotations

import json
import math
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import types
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

from hypnomix import extras as X
from hypnomix.app import daw_slice_sampler as SL
from hypnomix.app import daw_stems
from hypnomix.core import paths
from hypnomix.ears import separate as ears_separate
from tests import _timeouts

ROOT = Path(__file__).resolve().parents[1]
STEM_JS_PATH = ROOT / "hypnomix" / "app" / "daw" / "js" / "stem_separate.js"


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


def _make_fake_stem_fission_module(recorder: dict) -> types.ModuleType:
    """Create a lightweight in-memory mock of `stem_fission` that never touches the network."""
    mod = types.ModuleType("stem_fission")

    class _FakeStemSeparator:
        def __init__(self, model_name: str, stems=None, weights_dir=None):
            self.model_name = model_name
            self.stems = list(stems) if stems is not None else None
            self.weights_dir = weights_dir

        @classmethod
        def from_pretrained(cls, model_name: str, *, stems=None, weights_dir=None):
            recorder["from_pretrained_calls"].append(
                {"model": model_name, "stems": list(stems) if stems is not None else None, "weights_dir": weights_dir}
            )
            return cls(model_name, stems=stems, weights_dir=weights_dir)

        def separate(self, waveform, sample_rate: int):
            recorder["separate_calls"].append({"model": self.model_name, "sr": sample_rate})
            if self.model_name == "dereverb-v1-Large":
                keys = ("vocals", "reverb")
            else:
                keys = ("vocals", "drums", "bass", "other")
            if self.stems:
                keys = tuple(k for k in keys if k in self.stems)
            return {k: waveform for k in keys}

    def _load_audio(audio_path: str):
        recorder["loaded_paths"].append(str(audio_path))
        return np.zeros((2048, 2), dtype=np.float32), 22050

    def _save_wav(out_path: str, waveform, sample_rate: int):
        recorder["saved_paths"].append(str(out_path))
        _write_wav(Path(out_path), freq=330.0, dur_sec=0.1, sr=int(sample_rate), channels=2)

    mod.StemSeparator = _FakeStemSeparator
    mod.load_audio = _load_audio
    mod.save_wav = _save_wav
    return mod


def _run_node_stdin(script: str) -> dict:
    """Run JS in Node.js via stdin (`node -`), avoiding Windows WinError 206 command-line limits."""
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("MISSING TOOL: node")
    res = subprocess.run(
        [node, "-"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_timeouts.scaled(20),
    )
    if res.returncode != 0:
        raise AssertionError(f"node failed (exit {res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    lines = [ln for ln in res.stdout.splitlines() if ln.strip()]
    return json.loads(lines[-1])


class TestStemFissionExtrasAndMetadata(unittest.TestCase):
    def test_pyproject_declares_stem_fission_optional_extra(self):
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertRegex(pyproject, r"""(?m)^stem-fission\s*=\s*\["stem-fission;\s*python_version\s*>=\s*'3\.11'"\]""")

    def test_extras_metadata_documents_mit_models_sizes_and_py311_gate(self):
        self.assertIn("stem_fission", X.EXTRAS)
        meta = X.EXTRAS["stem_fission"]
        self.assertEqual(meta["modules"], ["stem_fission"])
        self.assertEqual(meta["commands"], ["separate"])
        self.assertTrue(meta.get("requires_py311"))
        self.assertIn("MIT", meta["license"])
        self.assertIn("v1-Small", meta["size"])
        self.assertIn("1.8 GB", meta["size"])
        self.assertIn("4 GB VRAM", meta["size"])
        self.assertIn("40x", meta["size"])
        self.assertIn("v1-Large", meta["size"])
        self.assertIn("4.1 GB", meta["size"])
        self.assertIn("7 GB VRAM", meta["size"])
        self.assertIn("dereverb-v1-Large", meta["size"])
        self.assertIn("3.6 GB", meta["size"])
        self.assertIn("3.11", meta["what"])

    def test_extras_requirements_and_hint_normalize_hyphen_underscore(self):
        with mock.patch.object(
            X.metadata,
            "requires",
            return_value=[
                'stem-fission; python_version >= "3.11" and extra == "stem-fission"',
                'dettato>=2.0; python_version >= "3.10" and extra == "dettato"',
            ],
        ):
            self.assertEqual(X.requirements("stem_fission"), ["stem-fission"])
            self.assertEqual(X.requirements("stem-fission"), ["stem-fission"])
        with mock.patch.object(X, "bundled", return_value=False):
            self.assertIn(".[stem-fission]", X.hint("stem_fission"))
        with mock.patch.object(X, "bundled", return_value=True):
            self.assertIn("Setup", X.hint("stem_fission"))
            self.assertIn("Stem Fission", X.hint("stem_fission"))

    def test_extras_python_311_guard_blocks_older_python(self):
        with mock.patch.object(X.sys, "version_info", (3, 10, 14)):
            row = next(r for r in X.status()["extras"] if r["id"] == "stem_fission")
            self.assertFalse(row["supported"])
            self.assertIn("3.11", row["unsupported_reason"])
            with self.assertRaises(ValueError) as ctx:
                X.install("stem_fission")
            self.assertIn("3.11", str(ctx.exception))

        with mock.patch.object(X.sys, "version_info", (3, 11, 9)):
            row = next(r for r in X.status()["extras"] if r["id"] == "stem_fission")
            self.assertTrue(row["supported"])
            self.assertEqual(row["unsupported_reason"], "")


class TestStemFissionAvailabilityAndConfinement(unittest.TestCase):
    def test_weights_dir_defaults_to_paths_home_and_supports_env_override(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            with mock.patch.dict(os.environ, {"HYPNOMIX_STEM_FISSION_MODELS_DIR": ""}, clear=False), \
                    mock.patch.object(paths, "HOME", td_p):
                wdir = ears_separate.stem_fission_weights_dir()
                self.assertEqual(wdir, td_p / "models" / "stem-fission")
                # Must never auto-create directory or download weights on lookup
                self.assertFalse(wdir.exists())

            custom = td_p / "custom-fission-weights"
            with mock.patch.dict(os.environ, {"HYPNOMIX_STEM_FISSION_MODELS_DIR": str(custom)}, clear=False):
                self.assertEqual(ears_separate.stem_fission_weights_dir(), custom)
                self.assertFalse(custom.exists())

    def test_weights_dir_rejects_traversal_and_nul(self):
        for bad in ("../escape", "/tmp/a/../b", "foo\\..\\bar", "bad\x00dir"):
            if "\x00" not in bad:
                with mock.patch.dict(os.environ, {"HYPNOMIX_STEM_FISSION_MODELS_DIR": bad}, clear=False):
                    with self.assertRaises(ValueError):
                        ears_separate.stem_fission_weights_dir()
            else:
                with mock.patch.object(ears_separate.os.environ, "get", side_effect=lambda k, d="": bad if k == "HYPNOMIX_STEM_FISSION_MODELS_DIR" else d):
                    with self.assertRaises(ValueError):
                        ears_separate.stem_fission_weights_dir()
            with self.assertRaises(ValueError):
                ears_separate.separate_to_stem_fission("in.wav", "out", model="fission_fast", weights_dir=bad)

    def test_availability_detection_and_python_lt_311_guard(self):
        with mock.patch.object(ears_separate, "find_stem_fission_cli", return_value=None):
            # Missing on Python 3.11+
            with mock.patch.object(ears_separate.sys, "version_info", (3, 11, 5)), \
                    mock.patch.object(ears_separate.importlib.util, "find_spec", return_value=None):
                self.assertFalse(ears_separate.stem_fission_python_installed())
                self.assertFalse(ears_separate.stem_fission_available())
                self.assertFalse(ears_separate.runner_available("fission_fast"))
                self.assertFalse(ears_separate.runner_available("fission_studio"))
                self.assertFalse(ears_separate.runner_available("fission_dereverb"))

            # Present on Python 3.10 -> blocked by Python < 3.11 guard
            with mock.patch.object(ears_separate.sys, "version_info", (3, 10, 12)), \
                    mock.patch.object(ears_separate.importlib.util, "find_spec", return_value=object()):
                self.assertFalse(ears_separate.stem_fission_python_installed())
                self.assertFalse(ears_separate.stem_fission_available())
                self.assertFalse(ears_separate.runner_available("fission_fast"))

            # Present on Python 3.11+ -> available
            with mock.patch.object(ears_separate.sys, "version_info", (3, 11, 5)), \
                    mock.patch.object(ears_separate.importlib.util, "find_spec", return_value=object()):
                self.assertTrue(ears_separate.stem_fission_python_installed())
                self.assertTrue(ears_separate.stem_fission_available())
                self.assertTrue(ears_separate.runner_available("fission_fast"))
                self.assertTrue(ears_separate.runner_available("fission_studio"))
                self.assertTrue(ears_separate.runner_available("fission_dereverb"))

        # Standalone CLI binary makes Stem Fission available even if Python module is absent
        with mock.patch.object(ears_separate, "stem_fission_python_installed", return_value=False), \
                mock.patch.object(ears_separate, "find_stem_fission_cli", return_value=Path("/usr/local/bin/stem-fission")):
            self.assertTrue(ears_separate.stem_fission_available())
            self.assertTrue(ears_separate.runner_available("fission_studio"))

    def test_missing_extra_error_message_is_crisp_and_preserves_other_backends(self):
        with tempfile.TemporaryDirectory() as td:
            src = _write_wav(Path(td) / "song.wav")
            dest = Path(td) / "out"
            with mock.patch.object(ears_separate, "stem_fission_python_installed", return_value=False), \
                    mock.patch.object(ears_separate, "find_stem_fission_cli", return_value=None):
                with mock.patch.object(ears_separate.sys, "version_info", (3, 11, 8)):
                    with self.assertRaises(ImportError) as ctx:
                        ears_separate.separate_to(src, dest, model="fission_fast")
                    self.assertIn("Setup → Extras → Stem Fission", str(ctx.exception))
                    self.assertIn("3.11", str(ctx.exception))

                with mock.patch.object(ears_separate.sys, "version_info", (3, 10, 14)):
                    with self.assertRaises(ImportError) as ctx310:
                        ears_separate.separate_to(src, dest, model="fission_studio")
                    self.assertIn("Python 3.11", str(ctx310.exception))
                    self.assertIn("Setup → Extras → Stem Fission", str(ctx310.exception))

                # Classic stems.cpp / audio-separator detection remains 100% intact
                with mock.patch.object(ears_separate, "native_available", return_value=True):
                    self.assertTrue(ears_separate.runner_available("4stem"))
                    daw_stems.clear_backend_cache()
                    self.assertEqual(daw_stems.active_backend("4stem", fresh=True), "stems.cpp")
                    self.assertEqual(daw_stems.active_backend("fission_fast", fresh=True), "none")


class TestStemFissionExecutionAndModes(unittest.TestCase):
    def test_python_api_routes_all_three_modes_and_subset_stems(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            src = _write_wav(td_p / "mix.wav")
            wdir = td_p / "weights"

            recorder = {"from_pretrained_calls": [], "separate_calls": [], "loaded_paths": [], "saved_paths": []}
            fake_mod = _make_fake_stem_fission_module(recorder)

            with mock.patch.dict(sys.modules, {"stem_fission": fake_mod}), \
                    mock.patch.dict(os.environ, {"HYPNOMIX_STEM_FISSION_MODELS_DIR": str(wdir), "HYPNOMIX_STEM_FISSION_RUNNER": "python"}, clear=False), \
                    mock.patch.object(ears_separate.sys, "version_info", (3, 11, 8)), \
                    mock.patch.object(ears_separate.importlib.util, "find_spec", return_value=object()):
                # 1. fission_fast -> v1-Small, 4 stems
                out_fast = ears_separate.separate_to(src, td_p / "out_fast", model="fission_fast")
                self.assertEqual(set(out_fast), {"Vocals", "Drums", "Bass", "Other"})
                self.assertEqual(recorder["from_pretrained_calls"][-1]["model"], "v1-Small")
                self.assertEqual(recorder["from_pretrained_calls"][-1]["weights_dir"], str(wdir))
                self.assertIsNone(recorder["from_pretrained_calls"][-1]["stems"])

                # 2. fission_studio with stems=["vocals"] subset optimization -> v1-Large, vocals only
                out_vox = ears_separate.separate_to(src, td_p / "out_vox", model="fission_studio", stems=["vocals"])
                self.assertEqual(set(out_vox), {"Vocals"})
                self.assertEqual(recorder["from_pretrained_calls"][-1]["model"], "v1-Large")
                self.assertEqual(recorder["from_pretrained_calls"][-1]["stems"], ["vocals"])
                self.assertEqual(recorder["from_pretrained_calls"][-1]["weights_dir"], str(wdir))

                # 3. fission_dereverb -> dereverb-v1-Large, Vocals + Reverb
                out_dr = ears_separate.separate_to(src, td_p / "out_dr", model="fission_dereverb")
                self.assertEqual(set(out_dr), {"Vocals", "Reverb"})
                self.assertEqual(recorder["from_pretrained_calls"][-1]["model"], "dereverb-v1-Large")
                self.assertEqual(recorder["from_pretrained_calls"][-1]["weights_dir"], str(wdir))

                # 4. Invalid stem subset rejected cleanly
                with self.assertRaises(ValueError):
                    ears_separate.separate_to(src, td_p / "out_bad", model="fission_studio", stems=["kazoo"])

                # 5. Cancellation aborts immediately before running model
                cancel_ev = threading.Event()
                cancel_ev.set()
                with self.assertRaisesRegex(RuntimeError, "cancelled"):
                    ears_separate.separate_to(src, td_p / "out_cancel", model="fission_fast", cancel_event=cancel_ev)

    def test_cli_subprocess_invocation_and_weights_dir_flags(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            src = _write_wav(td_p / "song.wav")
            wdir = td_p / "cli-weights"
            dest = td_p / "cli-out"
            log_file = td_p / "cli_args.json"

            # Portable fake CLI executable invoked via sys.executable wrapper script
            fake_cli = td_p / ("fake_fission.bat" if sys.platform == "win32" else "fake_fission.sh")
            helper_py = td_p / "fake_fission_impl.py"
            helper_py.write_text(
                "import json, sys, wave\n"
                "from pathlib import Path\n"
                "args = sys.argv[1:]\n"
                f"Path({str(log_file)!r}).write_text(json.dumps(args), encoding='utf-8')\n"
                "out_dir = Path(args[args.index('--output-dir') + 1]) / 'song'\n"
                "out_dir.mkdir(parents=True, exist_ok=True)\n"
                "model = args[args.index('--model') + 1]\n"
                "stems = ['vocals', 'reverb'] if model == 'dereverb-v1-Large' else ['vocals', 'drums', 'bass', 'other']\n"
                "if '--stems' in args:\n"
                "    idx = args.index('--stems') + 1\n"
                "    stems = []\n"
                "    while idx < len(args) and not args[idx].startswith('--'):\n"
                "        stems.append(args[idx]); idx += 1\n"
                "for s in stems:\n"
                "    with wave.open(str(out_dir / f'{s}.wav'), 'wb') as wf:\n"
                "        wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(22050)\n"
                "        wf.writeframes(b'\\x00\\x00' * 100)\n",
                encoding="utf-8",
            )
            if sys.platform == "win32":
                fake_cli.write_text(f'@echo off\r\n"{sys.executable}" "{helper_py}" %*\r\n', encoding="utf-8")
            else:
                fake_cli.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{helper_py}" "$@"\n', encoding="utf-8")
                fake_cli.chmod(fake_cli.stat().st_mode | stat.S_IXUSR)

            env = {
                "HYPNOMIX_STEM_FISSION_BIN": str(fake_cli),
                "HYPNOMIX_STEM_FISSION_MODELS_DIR": str(wdir),
                "HYPNOMIX_STEM_FISSION_RUNNER": "cli",
            }
            with mock.patch.dict(os.environ, env, clear=False):
                self.assertTrue(ears_separate.stem_fission_available())
                out = ears_separate.separate_to(src, dest, model="fission_studio", stems=["vocals"])
                self.assertEqual(set(out), {"Vocals"})
                self.assertTrue(out["Vocals"].is_file())
                argv = json.loads(log_file.read_text(encoding="utf-8"))
                self.assertIn("--model", argv)
                self.assertEqual(argv[argv.index("--model") + 1], "v1-Large")
                self.assertIn("--weights-dir", argv)
                self.assertEqual(argv[argv.index("--weights-dir") + 1], str(wdir))
                self.assertIn("--stems", argv)
                self.assertEqual(argv[argv.index("--stems") + 1], "vocals")
                self.assertIn("--", argv)
                src_arg = argv[argv.index("--") + 1]
                self.assertEqual(src_arg, str(src.resolve()))

                # Filenames starting with '-' are safely preceded by '--' and resolved to absolute paths
                dash_src = _write_wav(td_p / "-leading-dash.wav")
                out_dash = ears_separate.separate_to(dash_src, td_p / "cli-out-dash", model="fission_fast")
                self.assertEqual(set(out_dash), {"Vocals", "Drums", "Bass", "Other"})
                argv_dash = json.loads(log_file.read_text(encoding="utf-8"))
                self.assertIn("--", argv_dash)
                dash_arg = argv_dash[argv_dash.index("--") + 1]
                self.assertFalse(dash_arg.startswith("-"))
                self.assertEqual(dash_arg, str(dash_src.resolve()))

    def test_validate_dir_path_rejects_symlinks_and_invalid_bin_never_mislabels_audio_separator(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            real_dir = td_p / "real_weights"
            real_dir.mkdir()
            sym_dir = td_p / "sym_weights"
            os.symlink(str(real_dir), str(sym_dir))

            with self.assertRaises(ValueError):
                ears_separate._validate_dir_path(str(sym_dir), "weights_dir")
            with self.assertRaises(ValueError):
                ears_separate._validate_dir_path(str(sym_dir / "nested"), "weights_dir")

            # Invalid HYPNOMIX_STEM_FISSION_BIN (traversal or symlink) must NOT fall through
            # to mislabel fission_fast as 'audio-separator' even when audio_separator is installed!
            for bad_bin in ("../escape/stem-fission", str(sym_dir)):
                with mock.patch.dict(os.environ, {"HYPNOMIX_STEM_FISSION_BIN": bad_bin}, clear=False), \
                        mock.patch.object(ears_separate, "stem_fission_python_installed", return_value=False), \
                        mock.patch.object(daw_stems.importlib.util, "find_spec", side_effect=lambda name: object() if name == "audio_separator" else None):
                    self.assertIsNone(ears_separate.find_stem_fission_cli())
                    self.assertFalse(ears_separate.stem_fission_available())
                    daw_stems.clear_backend_cache()
                    self.assertEqual(daw_stems.active_backend("fission_fast", fresh=True), "none")


class TestDawStemsFissionIntegrationAndMarkers(unittest.TestCase):
    def test_metadata_endpoint_lists_stem_fission_modes(self):
        code, body = daw_stems.handle_get("/api/daw/separate-stems", {})
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertIn("stem_fission_available", body)
        modes = body["modes"]
        self.assertEqual(modes["fission_fast"]["label"], "Stem Fission Fast — 4 Stems, MIT")
        self.assertEqual(modes["fission_fast"]["roles"], ["drums", "bass", "vocals", "other"])
        self.assertEqual(modes["fission_studio"]["label"], "Stem Fission Studio — 4 Stems, MIT")
        self.assertEqual(modes["fission_studio"]["roles"], ["drums", "bass", "vocals", "other"])
        self.assertEqual(modes["fission_dereverb"]["label"], "Vocal De-Reverb (Stem Fission, MIT)")
        self.assertEqual(modes["fission_dereverb"]["roles"], ["dry_vocal", "room"])
        self.assertEqual(modes["fission_dereverb"]["stage"], 2)

    def test_daw_stems_writes_separated_stem_marker_and_triggers_human_first_guard(self):
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "FissionSong"
            src = _write_wav(sess / "audio" / "human_mix.wav")
            orig_bytes = src.read_bytes()
            wdir = Path(td) / "weights"
            recorder = {"from_pretrained_calls": [], "separate_calls": [], "loaded_paths": [], "saved_paths": []}
            fake_mod = _make_fake_stem_fission_module(recorder)

            with mock.patch.dict(sys.modules, {"stem_fission": fake_mod}), \
                    mock.patch.dict(os.environ, {"HYPNOMIX_STEM_FISSION_MODELS_DIR": str(wdir), "HYPNOMIX_STEM_FISSION_RUNNER": "python"}, clear=False), \
                    mock.patch.object(ears_separate.sys, "version_info", (3, 11, 8)), \
                    mock.patch.object(ears_separate.importlib.util, "find_spec", return_value=object()):
                for mode, expected_roles in (
                    ("fission_fast", ["drums", "bass", "vocals", "other"]),
                    ("fission_studio", ["drums", "bass", "vocals", "other"]),
                ):
                    code, body = daw_stems.handle_post(
                        "/api/daw/separate-stems",
                        {
                            "path": str(src),
                            "mode": mode,
                            "session_dir": str(sess),
                            "clip_name": "Human Mix",
                            "preserve_source_copy": True,
                            "sync": True,
                        },
                    )
                    self.assertEqual(code, 200, body)
                    self.assertTrue(body["ok"], body)
                    self.assertEqual(body["backend"], "stem-fission")
                    self.assertEqual([s["role"] for s in body["stems"]], expected_roles)

                    out_dir = Path(body["output_dir"])
                    marker_path = out_dir / daw_stems.STEM_MARKER
                    self.assertTrue(marker_path.is_file())
                    marker = json.loads(marker_path.read_text(encoding="utf-8"))
                    self.assertEqual(marker["mode"], mode)
                    self.assertEqual(sorted(marker["files"]), sorted(Path(s["path"]).name for s in body["stems"]))

                    # Human-first slice-to-sampler guard recognizes every Stem Fission stem, not the original copy
                    for s in body["stems"]:
                        self.assertTrue(daw_stems.separated_stem_reason(s["path"]))
                        self.assertTrue(SL.is_separated_stem(s["path"])[0])
                    self.assertFalse(SL.is_separated_stem(out_dir / "_source_original.wav")[0])

                # Stage-2 Vocal De-Reverb on already-isolated vocal (skip_stage1 via clip_role="vocals")
                code_dr, body_dr = daw_stems.handle_post(
                    "/api/daw/separate-stems",
                    {
                        "path": str(src),
                        "mode": "fission_dereverb",
                        "session_dir": str(sess),
                        "clip_role": "vocals",
                        "sync": True,
                    },
                )
                self.assertEqual(code_dr, 200, body_dr)
                self.assertTrue(body_dr["ok"], body_dr)
                self.assertTrue(body_dr["skip_stage1"])
                self.assertEqual([s["role"] for s in body_dr["stems"]], ["dry_vocal", "room"])
                self.assertTrue((Path(body_dr["output_dir"]) / daw_stems.STEM_MARKER).is_file())

                # Stage-2 Vocal De-Reverb cascade on full mix when ONLY Stem Fission is installed
                # -> Stage 1 automatically uses fission_studio with stems=["vocals"]!
                with mock.patch.object(ears_separate, "native_available", return_value=False), \
                        mock.patch.object(ears_separate, "python_runner_installed", return_value=False):
                    recorder["from_pretrained_calls"].clear()
                    res_cas = daw_stems.run_separation(src, mode="fission_dereverb", session_dir=sess)
                    self.assertTrue(res_cas["ok"], res_cas)
                    self.assertEqual(res_cas["cascade_stages"], ["fission_studio", "fission_dereverb"])
                    self.assertEqual(recorder["from_pretrained_calls"][0]["model"], "v1-Large")
                    self.assertEqual(recorder["from_pretrained_calls"][0]["stems"], ["vocals"])
                    self.assertEqual(recorder["from_pretrained_calls"][1]["model"], "dereverb-v1-Large")
                    self.assertEqual([s["role"] for s in res_cas["stems"]], ["dry_vocal", "room"])

            self.assertEqual(src.read_bytes(), orig_bytes)

    def test_daw_stems_returns_graceful_missing_extra_error_when_uninstalled(self):
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "MissingFission"
            src = _write_wav(sess / "audio" / "song.wav")
            with mock.patch.object(ears_separate, "stem_fission_python_installed", return_value=False), \
                    mock.patch.object(ears_separate, "find_stem_fission_cli", return_value=None):
                for mode in ("fission_fast", "fission_studio", "fission_dereverb"):
                    res = daw_stems.run_separation(src, mode=mode, session_dir=sess)
                    self.assertFalse(res["ok"], mode)
                    self.assertEqual(res["status"], "error", mode)
                    self.assertTrue(res["missing_ml"], mode)
                    self.assertIn("Setup → Extras → Stem Fission", res["error"])
                    self.assertIn("3.11", res["error"])
                    self.assertEqual(res["stems"], [])
            # No empty stems/ folder left behind
            self.assertFalse((sess / "stems").exists())


class TestStemFissionJsUiWiring(unittest.TestCase):
    def test_stem_separate_js_exposes_fission_modes_menus_selector_and_batch_compat(self):
        js_src = STEM_JS_PATH.read_text(encoding="utf-8")
        harness = r"""
globalThis.window = globalThis;
const makeEl = (tag) => {
  const el = {
    tagName: String(tag || 'div').toUpperCase(),
    className: '',
    textContent: '',
    type: '',
    checked: false,
    children: [],
    attrs: {},
    listeners: {},
    appendChild(ch) { this.children.push(ch); ch.parentNode = this; return ch; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); },
    click() { (this.listeners.click || []).forEach((fn) => fn()); },
  };
  Object.defineProperty(el, 'innerHTML', {
    get() { return ''; },
    set() { this.children = []; },
  });
  return el;
};
globalThis.document = {
  createElement: makeEl,
  body: makeEl('body'),
  activeElement: null,
};
const toasts = [];
globalThis.HX = window.HX = {
  PEAK_RES: 16,
  S: {
    session: {
      tempo: 120,
      sampleRate: 48000,
      tracks: [
        { id: 't1', name: 'Vox', kind: 'audio', stemRole: 'vocals', clips: [{ id: 'c1', name: 'Lead Vox', kind: 'audio', start: 0, len: 8, stemRole: 'vocals' }] },
      ],
    },
    ui: { trackId: 't1', clipId: 'c1', trackSel: ['t1'], clipSel: ['c1'] },
    history: [],
    future: [],
  },
  toast: (m) => toasts.push(m),
  emit: () => {},
  track: (id) => HX.S.session.tracks.find((t) => t.id === id),
  select: (tid, cid) => { HX.S.ui.trackId = tid; HX.S.ui.clipId = cid || null; },
  commit: async (label, ops) => {
    for (const o of ops) HX.opHandlers[o.param].apply(o, o.after);
    HX.S.history.push({ label, ops });
  },
  undo: async () => {
    const entry = HX.S.history.pop();
    for (const o of [...entry.ops].reverse()) HX.opHandlers[o.param].apply(o, o.before);
  },
};
""" + js_src + r"""
(async () => {
  const tr = HX.S.session.tracks[0];
  const cl = tr.clips[0];
  const modes = HX.stemSeparate.STEM_MODES;
  const fissionMenu = HX.stemSeparate.fissionMenuItems(tr, cl);
  const fullMenu = HX.stemSeparate.menuItems(tr, cl, { includeDeep: true });
  const ctx = HX.stemSeparate.clipContextActions(tr, cl);

  // Render mode selector and verify standard 6 + fission 3 sections
  const container = makeEl('div');
  const picked = [];
  HX.stemSeparate.renderModeSelector(container, {
    track: tr,
    clip: cl,
    onSelect: (modeId, spec, skip1) => picked.push({ modeId, skip1 }),
  });
  const wrap = container.children[0];
  const standardCount = wrap.children[1].children.length;
  const fissionSection = wrap.children[2];
  const fissionBtns = fissionSection.children[1].children;
  // Click Vocal De-Reverb button on a vocals-role clip -> skip1 should be true
  fissionBtns[2].click();

  // Demo separation for fission_fast + undo
  const createdFast = await HX.stemSeparate.separateClip(tr, cl, 'fission_fast');
  const fastMarked = createdFast.every((t) => t.isSeparatedStem === true && t.clips[0].isSeparatedStem === true);
  await HX.undo();
  const countAfterUndo = HX.S.session.tracks.length;

  // Demo separation for fission_dereverb
  const createdDr = await HX.stemSeparate.separateClip(tr, cl, 'fission_dereverb');

  console.log(JSON.stringify({
    modeKeys: Object.keys(modes),
    labels: {
      fission_fast: modes.fission_fast.label,
      fission_studio: modes.fission_studio.label,
      fission_dereverb: modes.fission_dereverb.label,
    },
    fissionMenuLabels: fissionMenu.map((m) => m.label),
    fullMenuHasFission: fissionMenu.every((fm) => fullMenu.some((m) => m.label === fm.label)),
    ctxHasFission: fissionMenu.every((fm) => ctx.some((m) => m.label === fm.label)),
    standardCount,
    fissionBtnModes: fissionBtns.map((b) => b.attrs['data-mode']),
    fissionBtnBadges: fissionBtns.map((b) => b.children[1].textContent),
    standardStage2Badges: wrap.children[1].children.filter((b) => modes[b.attrs['data-mode']].stage === 2).map((b) => b.children[1].textContent),
    picked,
    fastRoles: createdFast.map((t) => t.stemRole),
    fastMarked,
    countAfterUndo,
    dereverbRoles: createdDr.map((t) => t.stemRole),
  }));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        out = _run_node_stdin(harness)
        self.assertIn("fission_fast", out["modeKeys"])
        self.assertIn("fission_studio", out["modeKeys"])
        self.assertIn("fission_dereverb", out["modeKeys"])
        self.assertEqual(out["labels"]["fission_fast"], "Stem Fission Fast — 4 Stems, MIT")
        self.assertEqual(out["labels"]["fission_studio"], "Stem Fission Studio — 4 Stems, MIT")
        self.assertEqual(out["labels"]["fission_dereverb"], "Vocal De-Reverb (Stem Fission, MIT)")
        self.assertTrue(out["fullMenuHasFission"])
        self.assertTrue(out["ctxHasFission"])
        self.assertEqual(out["standardCount"], 6)
        self.assertEqual(out["fissionBtnModes"], ["fission_fast", "fission_studio", "fission_dereverb"])
        self.assertEqual(out["fissionBtnBadges"], ["MIT · Fission", "MIT · Fission", "MIT · Fission"])
        self.assertEqual(out["standardStage2Badges"], ["Deep Split", "Deep Split", "Deep Split"])
        self.assertEqual(out["picked"], [{"modeId": "fission_dereverb", "skip1": True}])
        self.assertEqual(out["fastRoles"], ["drums", "bass", "vocals", "other"])
        self.assertTrue(out["fastMarked"])
        self.assertEqual(out["countAfterUndo"], 1)
        self.assertEqual(out["dereverbRoles"], ["dry_vocal", "room"])


if __name__ == "__main__":
    unittest.main()
