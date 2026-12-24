"""The optional extras (hypnomix/extras.py) and the skills the desktop-AI setup copies (hypnomix/app/setup.py)."""
import hashlib, io, tarfile, tempfile, time, unittest, wave, zipfile
from pathlib import Path
from unittest import mock

from hypnomix import extras as X
from hypnomix.app import setup as SU


class Extras(unittest.TestCase):
    def test_requirements_follow_pyproject(self):
        with mock.patch.object(X.metadata, "requires", return_value=[
                'numpy>=1.24', 'matchering>=2.0; extra == "reference"', 'pedalboard>=0.9 ; extra == "plugins"']):
            self.assertEqual(X.requirements("reference"), ["matchering>=2.0"])
            self.assertEqual(X.requirements("plugins"), ["pedalboard>=0.9"])
            self.assertEqual(X.requirements("ml"), [])

    def test_bundled_install_goes_to_user_dir_with_pins(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(X, "bundled", return_value=True), \
                mock.patch.object(X, "base_dir", return_value=Path(d)), \
                mock.patch.object(X, "requirements", return_value=["x"]):
            cmds, env = X.commands("ml")
            self.assertEqual(len(cmds), 2)                       # basic-pitch goes in on its own, without TensorFlow
            self.assertIn("--no-deps", cmds[1])
            for c in cmds:
                self.assertIn("--user", c)
                self.assertIn("--constraint", c)
            self.assertEqual(env["PYTHONUSERBASE"], d)
            self.assertNotIn("PYTHONNOUSERSITE", env)
            self.assertTrue((Path(d) / "app-packages.txt").exists())

    def test_included_extras_are_not_installable(self):
        with self.assertRaises(ValueError):
            X.install("assistant")

    def test_status_lists_every_extra(self):
        ids = {e["id"] for e in X.status()["extras"]}
        self.assertEqual(ids, {"stems_native", "hypnojam_ggml", "reference", "plugins", "ml", "ace_flash", "assistant", "critique"})

    def test_hypnojam_ggml_is_hardware_gated_and_installs_on_cuda(self):
        from hypnomix.app import daw_hypnojam as DHJ
        with mock.patch.object(DHJ, "has_cuda_gpu", return_value=False):
            row = next(r for r in X.status()["extras"] if r["id"] == "hypnojam_ggml")
            self.assertFalse(row["supported"])
            self.assertIn("NVIDIA CUDA", row["unsupported_reason"])
            with self.assertRaises(ValueError):
                X.install("hypnojam_ggml")

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            zbuf = io.BytesIO()
            with zipfile.ZipFile(zbuf, "w") as zf:
                zf.writestr("darius/mrt-runtime.dll", b"MZ-FAKE-DLL")
            zip_bytes = zbuf.getvalue()
            zip_sha = hashlib.sha256(zip_bytes).hexdigest()

            class _FakeResp:
                def __init__(self, data: bytes):
                    self._bio = io.BytesIO(data)
                    self.headers = {"Content-Length": str(len(data))}
                def read(self, n=-1): return self._bio.read(n)
                def __enter__(self): return self
                def __exit__(self, *args): return False

            def fake_urlopen(req, timeout=120):
                url = req.full_url if hasattr(req, "full_url") else str(req)
                return _FakeResp(zip_bytes if url.endswith(".zip") else b"GGUF-MRT3")

            fake_assets = {("windows", "x86_64"): (("https://example.test/mrt-cuda.zip", zip_sha),)}
            with mock.patch.dict("os.environ", {"HYPNOMIX_HOME": str(td_p)}, clear=False), \
                    mock.patch.object(DHJ, "has_cuda_gpu", return_value=True), \
                    mock.patch.object(X, "_platform_key", return_value=("windows", "x86_64")), \
                    mock.patch.object(X, "MRT_CPP_RUNTIME_ASSETS", fake_assets), \
                    mock.patch.object(X.urllib.request, "urlopen", side_effect=fake_urlopen):
                X._jobs.pop("hypnojam_ggml", None)
                X.install("hypnojam_ggml")
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    row = next(r for r in X.status()["extras"] if r["id"] == "hypnojam_ggml")
                    if not row["running"]:
                        break
                    time.sleep(0.05)
                self.assertTrue(row["ok"], row["log"])
                self.assertTrue(row["installed"])
                self.assertTrue((td_p / "bin" / "mrt-runtime.dll").is_file())
                for fname, _ in X.MRT_CPP_MODELS:
                    self.assertTrue((td_p / "models" / "mrt3" / fname).is_file())

    def test_ace_flash_native_install_verifies_manifest_and_renders_via_daw_ai_audio(self):
        from hypnomix.app import daw_ai_audio as DAA

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            # Build a fake acemusic-generate script packaged inside a .tar.gz
            fake_script = (
                "#!/usr/bin/env python3\n"
                "import sys, wave\n"
                "from pathlib import Path\n"
                "args = sys.argv[1:]\n"
                "out_dir = Path(args[args.index('--out') + 1])\n"
                "out_dir.mkdir(parents=True, exist_ok=True)\n"
                "with wave.open(str(out_dir / 'output.wav'), 'wb') as wf:\n"
                "    wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(48000)\n"
                "    wf.writeframes(b'\\x00\\x10' * 4800)\n"
            ).encode("utf-8")

            tbuf = io.BytesIO()
            with tarfile.open(fileobj=tbuf, mode="w:gz") as tf:
                ti = tarfile.TarInfo("acemusic/bin/acemusic-generate")
                ti.size = len(fake_script)
                ti.mode = 0o755
                tf.addfile(ti, io.BytesIO(fake_script))
            tar_bytes = tbuf.getvalue()
            tar_sha = hashlib.sha256(tar_bytes).hexdigest()

            payloads = {rel: f"DATA:{rel}".encode("utf-8") for rel in X.ACEMUSIC_MODEL_FILES}
            manifest_lines = [f"{hashlib.sha256(b).hexdigest()}  {rel}" for rel, b in payloads.items()]
            manifest_bytes = ("\r\n".join(manifest_lines) + "\r\n").encode("utf-8")
            manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()

            class _FakeResp:
                def __init__(self, data: bytes):
                    self._bio = io.BytesIO(data)
                    self.headers = {"Content-Length": str(len(data))}
                def read(self, n=-1): return self._bio.read(n)
                def __enter__(self): return self
                def __exit__(self, *args): return False

            def fake_urlopen(req, timeout=120):
                url = req.full_url if hasattr(req, "full_url") else str(req)
                if url.endswith(".tar.gz"):
                    return _FakeResp(tar_bytes)
                if url.endswith("/SHA256SUMS"):
                    return _FakeResp(manifest_bytes)
                for rel, data in payloads.items():
                    if url.endswith("/" + rel):
                        return _FakeResp(data)
                raise AssertionError(f"unexpected URL: {url}")

            fake_assets = {("darwin", "arm64"): (("https://example.test/acemusic.tar.gz", tar_sha),)}
            env = {
                "HYPNOMIX_HOME": str(td_p),
                "HYPNOMIX_ACEMUSIC_BIN": "",
                "HYPNOMIX_ACEMUSIC_MODELS_DIR": "",
            }
            with mock.patch.dict("os.environ", env, clear=False), \
                    mock.patch.object(X, "_platform_key", return_value=("darwin", "arm64")), \
                    mock.patch.object(X, "ACEMUSIC_CPP_BIN_ASSETS", fake_assets), \
                    mock.patch.object(X, "ACEMUSIC_MANIFEST_SHA256", manifest_sha), \
                    mock.patch.object(X, "can_install", return_value=False), \
                    mock.patch.object(X.urllib.request, "urlopen", side_effect=fake_urlopen):
                self.assertFalse(X.installed("ace_flash"))
                X._jobs.pop("ace_flash", None)
                X.install("ace_flash")
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    row = next(r for r in X.status()["extras"] if r["id"] == "ace_flash")
                    if not row["running"]:
                        break
                    time.sleep(0.05)
                self.assertTrue(row["ok"], row["log"])
                self.assertTrue(row["installed"])

                st = DAA.get_local_ai_audio_status()
                ace_row = next(m for m in st["models"] if m["id"] == "ace_music_v1_flash")
                self.assertTrue(ace_row["installed"])
                self.assertEqual(ace_row["backend"], "acemusic.cpp")

                res = DAA.render_local_ai_audio_stem(
                    {"genre": "dubstep", "target_bpm": 140, "bars": 4},
                    model_id="ace_music_v1_flash",
                    out_dir=str(td_p / "out_stem"),
                )
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["render_engine"], "local_ai:ace_music_v1_flash")
                self.assertTrue(Path(res["stems"][0]["path"]).is_file())

    def test_stems_native_install_verifies_sha256_and_installs_binary_and_models(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            # Build a real zip archive containing stems-split
            zbuf = io.BytesIO()
            with zipfile.ZipFile(zbuf, "w") as zf:
                zf.writestr("stems/bin/stems-split", b"#!/bin/sh\necho ok\n")
            zip_bytes = zbuf.getvalue()
            zip_sha = hashlib.sha256(zip_bytes).hexdigest()

            class _FakeResp:
                def __init__(self, data: bytes):
                    self._bio = io.BytesIO(data)
                    self.headers = {"Content-Length": str(len(data))}

                def read(self, n=-1):
                    return self._bio.read(n)

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

            def fake_urlopen(req, timeout=120):
                url = req.full_url if hasattr(req, "full_url") else str(req)
                if url.endswith(".zip"):
                    return _FakeResp(zip_bytes)
                return _FakeResp(b"GGUF-MODEL-BYTES")

            fake_assets = {("darwin", "arm64"): ("https://example.test/stems.zip", zip_sha)}
            with mock.patch.dict("os.environ", {"HYPNOMIX_HOME": str(td_p), "HYPNOMIX_STEMS_BIN": "", "HYPNOMIX_STEMS_MODELS_DIR": ""}, clear=False), \
                    mock.patch.object(X, "_platform_key", return_value=("darwin", "arm64")), \
                    mock.patch.object(X, "STEMS_CPP_BIN_ASSETS", fake_assets), \
                    mock.patch.object(X, "can_install", return_value=False), \
                    mock.patch.object(X.urllib.request, "urlopen", side_effect=fake_urlopen):
                self.assertFalse(X.installed("stems_native"))
                X._jobs.pop("stems_native", None)
                X.install("stems_native")
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    row = next(r for r in X.status()["extras"] if r["id"] == "stems_native")
                    if not row["running"]:
                        break
                    time.sleep(0.05)
                self.assertTrue(row["ok"], row["log"])
                self.assertTrue(row["installed"])
                self.assertTrue((td_p / "bin" / "stems-split").is_file())
                for fname, _ in X.STEMS_CPP_MODELS:
                    self.assertTrue((td_p / "models" / "stems" / fname).is_file())

    def test_qa103_the_python_folder_is_shown_from_home(self):
        home = Path(tempfile.mkdtemp())
        with mock.patch.object(Path, "home", return_value=home), mock.patch.object(X, "bundled", return_value=False), \
                mock.patch.object(X.sys, "prefix", str(home / "hypnomix" / ".venv")):
            self.assertEqual(X.status()["where"].replace("\\", "/"), "~/hypnomix/.venv")


class Skills(unittest.TestCase):
    def test_copy_skills_into_claude_folder(self):
        here = Path(SU.__file__).resolve()
        with tempfile.TemporaryDirectory() as d:
            skills, agents = SU.copy_skills(Path(d), here)
            self.assertIn("first-pass", skills)
            self.assertTrue((Path(d) / ".claude/skills/first-pass/SKILL.md").exists())
            self.assertIn("hypnomix-scanner", agents)
            self.assertTrue((Path(d) / ".claude/agents/hypnomix-scanner.md").exists())
            SU.copy_skills(Path(d), here)                       # again: replaces, doesn't fail


if __name__ == "__main__":
    unittest.main()
