"""The optional extras (hypnomix/extras.py) and the skills the desktop-AI setup copies (hypnomix/app/setup.py)."""
import hashlib, io, tempfile, time, unittest, zipfile
from pathlib import Path
from unittest import mock

from hypnomix import extras as X
from hypnomix.app import setup as SU


def _fake_model_sums(models):
    """The checksums of the stand-in bytes the fake downloads below give for every model."""
    return {fname: hashlib.sha256(b"GGUF-MODEL-BYTES").hexdigest() for fname, _ in models}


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
        self.assertEqual(ids, {"stems_native", "hypnojam_ggml", "reference", "plugins", "ml", "dettato", "stem_fission", "phaseit", "assistant", "critique"})

    def test_dettato_extra_is_gated_on_python_310(self):
        with mock.patch.object(X.sys, "version_info", (3, 9, 19)):
            row = next(r for r in X.status()["extras"] if r["id"] == "dettato")
            self.assertFalse(row["supported"])
            self.assertIn("3.10", row["unsupported_reason"])
            with self.assertRaises(ValueError):
                X.install("dettato")
        with mock.patch.object(X.sys, "version_info", (3, 12, 4)):
            row = next(r for r in X.status()["extras"] if r["id"] == "dettato")
            self.assertTrue(row["supported"])

    def test_hypnojam_ggml_is_hardware_gated_and_installs_cross_platform(self):
        from hypnomix.app import daw_hypnojam as DHJ
        # Unsupported Intel Mac and CPU-only Windows are rejected cleanly
        with mock.patch.object(X, "_platform_key", return_value=("darwin", "x86_64")), \
                mock.patch.object(DHJ, "has_cuda_gpu", return_value=False), \
                mock.patch.object(DHJ, "has_vulkan_gpu", return_value=False):
            row = next(r for r in X.status()["extras"] if r["id"] == "hypnojam_ggml")
            self.assertFalse(row["supported"])
            self.assertIn("Apple Silicon", row["unsupported_reason"])
            with self.assertRaises(ValueError):
                X.install("hypnojam_ggml")

        with mock.patch.object(X, "_platform_key", return_value=("windows", "x86_64")), \
                mock.patch.object(DHJ, "has_cuda_gpu", return_value=False), \
                mock.patch.object(DHJ, "has_vulkan_gpu", return_value=False):
            row = next(r for r in X.status()["extras"] if r["id"] == "hypnojam_ggml")
            self.assertFalse(row["supported"])

        # Windows Vulkan fallback selects the Vulkan archive instead of CUDA when CUDA is absent
        with mock.patch.object(DHJ, "has_cuda_gpu", return_value=False), \
                mock.patch.object(DHJ, "has_vulkan_gpu", return_value=True):
            sel = X._select_mrt_runtime_assets(("windows", "x86_64"))
            self.assertEqual(len(sel), 2)
            self.assertIn("windows-x64-core.zip", sel[0][0])
            self.assertIn("windows-x64-vulkan.zip", sel[1][0])

        # Apple Silicon macOS Metal installs .dylib, .metallib, mrt-generate, darius-server & GGUF models
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            zbuf = io.BytesIO()
            with zipfile.ZipFile(zbuf, "w") as zf:
                zf.writestr("darius/libmrt-runtime.dylib", b"MACHO-DYLIB")
                zf.writestr("darius/default.metallib", b"MTLB-SHADER")
                zf.writestr("darius/default-bf16.metallib", b"MTLB-BF16")
                zf.writestr("darius/mrt-generate", b"#!/bin/sh\n")
                zf.writestr("darius/darius-server", b"#!/bin/sh\n")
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
                return _FakeResp(zip_bytes if url.endswith(".zip") else b"GGUF-MODEL-BYTES")

            fake_assets = {("darwin", "arm64"): (("https://example.test/mrt-macos.zip", zip_sha),)}
            with mock.patch.dict("os.environ", {"HYPNOMIX_HOME": str(td_p)}, clear=False), \
                    mock.patch.object(X, "_platform_key", return_value=("darwin", "arm64")), \
                    mock.patch.object(X, "MRT_CPP_RUNTIME_ASSETS", fake_assets), \
                    mock.patch.object(X, "MODEL_SHA256", _fake_model_sums(X.MRT_CPP_MODELS)), \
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
                self.assertTrue((td_p / "bin" / "libmrt-runtime.dylib").is_file())
                self.assertTrue((td_p / "bin" / "default.metallib").is_file())
                self.assertTrue((td_p / "bin" / "default-bf16.metallib").is_file())
                self.assertTrue((td_p / "bin" / "mrt-generate").is_file())
                self.assertTrue((td_p / "bin" / "darius-server").is_file())
                for fname, _ in X.MRT_CPP_MODELS:
                    self.assertTrue((td_p / "models" / "mrt3" / fname).is_file())

        # Windows CUDA install path still works identically
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            zbuf = io.BytesIO()
            with zipfile.ZipFile(zbuf, "w") as zf:
                zf.writestr("darius/mrt-runtime.dll", b"MZ-FAKE-DLL")
                zf.writestr("darius/mrt-generate.exe", b"MZ-FAKE-EXE")
            zip_bytes = zbuf.getvalue()
            zip_sha = hashlib.sha256(zip_bytes).hexdigest()

            class _FakeResp2:
                def __init__(self, data: bytes):
                    self._bio = io.BytesIO(data)
                    self.headers = {"Content-Length": str(len(data))}
                def read(self, n=-1): return self._bio.read(n)
                def __enter__(self): return self
                def __exit__(self, *args): return False

            def fake_urlopen2(req, timeout=120):
                url = req.full_url if hasattr(req, "full_url") else str(req)
                return _FakeResp2(zip_bytes if url.endswith(".zip") else b"GGUF-MODEL-BYTES")

            fake_assets = {("windows", "x86_64"): (("https://example.test/mrt-cuda.zip", zip_sha),)}
            with mock.patch.dict("os.environ", {"HYPNOMIX_HOME": str(td_p)}, clear=False), \
                    mock.patch.object(DHJ, "has_cuda_gpu", return_value=True), \
                    mock.patch.object(X, "_platform_key", return_value=("windows", "x86_64")), \
                    mock.patch.object(X, "MRT_CPP_RUNTIME_ASSETS", fake_assets), \
                    mock.patch.object(X, "MODEL_SHA256", _fake_model_sums(X.MRT_CPP_MODELS)), \
                    mock.patch.object(X.urllib.request, "urlopen", side_effect=fake_urlopen2):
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
                self.assertTrue((td_p / "bin" / "mrt-generate.exe").is_file())
                for fname, _ in X.MRT_CPP_MODELS:
                    self.assertTrue((td_p / "models" / "mrt3" / fname).is_file())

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
                    mock.patch.object(X, "MODEL_SHA256", _fake_model_sums(X.STEMS_CPP_MODELS)), \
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

    def test_a_model_file_that_is_not_the_known_one_is_never_kept(self):
        """A model comes from another website and a native program reads it: a changed or cut-short file is refused."""
        class _Resp(io.BytesIO):
            headers = {"Content-Length": "5"}
        for fname, url in X.STEMS_CPP_MODELS + X.MRT_CPP_MODELS:
            self.assertRegex(X.MODEL_SHA256[fname], r"\A[0-9a-f]{64}\Z")
            self.assertRegex(url, r"\Ahttps://huggingface\.co/[^/]+/[^/]+/resolve/[0-9a-f]{40}/")     # one revision, never "main"
        bins = {("darwin", "arm64"): ("https://example.test/none.zip", "0" * 64)}
        with tempfile.TemporaryDirectory(prefix="hypnomix-extras-") as td:
            env = {"HYPNOMIX_HOME": td, "HYPNOMIX_STEMS_BIN": "", "HYPNOMIX_STEMS_MODELS_DIR": ""}
            job = {"log": "", "running": True}
            (Path(td) / "bin").mkdir()
            from hypnomix.ears import separate
            with mock.patch.dict("os.environ", env, clear=False), mock.patch.object(X, "STEMS_CPP_BIN_ASSETS", bins), \
                    mock.patch.object(separate, "find_native_binary", return_value=Path(td) / "bin" / "stems-split"), \
                    mock.patch.dict(X._jobs, {"stems_native": job}), \
                    mock.patch.object(X.urllib.request, "urlopen", side_effect=lambda *a, **k: _Resp(b"other")):
                X._run_stems_native("stems_native")
            self.assertFalse(job["ok"])
            self.assertIn("SHA-256 mismatch", str(job["log"]))
            self.assertEqual([p.name for p in Path(td).rglob("*.gguf*")], [])

    def test_qa103_the_python_folder_is_shown_from_home(self):
        home = Path(tempfile.mkdtemp())
        with mock.patch.object(Path, "home", return_value=home), mock.patch.object(X, "bundled", return_value=False), \
                mock.patch.object(X.sys, "prefix", str(home / "hypnomix" / ".venv")):
            self.assertEqual(X.status()["where"].replace("\\", "/"), "~/hypnomix/.venv")


if __name__ == "__main__":
    unittest.main()
