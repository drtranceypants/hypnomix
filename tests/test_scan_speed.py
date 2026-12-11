"""Scan speed and the numba cache: the cache folder's name, who sets it, one writer at a time, light imports,
and a scan command that hangs or crashes."""
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def run_py(code, **env):
    e = {**os.environ, "PYTHONPATH": str(ROOT), **env}
    for k in [k for k, v in env.items() if v is None]:
        e.pop(k, None)
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", env=e)


class CacheFolder(unittest.TestCase):
    def test_name_holds_the_versions_that_built_the_code(self):
        from hypnomix.core import numbacache as NC
        versions = {"numba": "9.1.2", "llvmlite": "8.3.4", "numpy": "7.5.6"}
        with mock.patch.object(NC, "_version", side_effect=lambda n: versions[n]):
            t = NC.tag()
        self.assertEqual(t, f"py{sys.version_info[0]}{sys.version_info[1]}-nb9.1.2-ll8.3.4-np7.5.6")

    def test_a_new_version_gets_a_new_folder(self):
        from hypnomix.core import numbacache as NC
        with mock.patch.object(NC, "_version", return_value="1.0"):
            a = NC.tag()
        with mock.patch.object(NC, "_version", return_value="1.1"):
            b = NC.tag()
        self.assertNotEqual(a, b)

    def test_folder_is_under_the_hypnomix_home(self):
        from hypnomix.core import numbacache as NC
        with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": "/nowhere/hm"}):
            self.assertEqual(NC.cache_dir(), Path("/nowhere/hm") / "numba" / NC.tag())

    def test_importing_hypnomix_sets_it_when_you_have_not(self):
        with tempfile.TemporaryDirectory() as td:
            r = run_py("import os, hypnomix; print(os.environ['NUMBA_CACHE_DIR'])", HYPNOMIX_HOME=td, NUMBA_CACHE_DIR=None)
            self.assertEqual(r.returncode, 0, r.stderr)
            from hypnomix.core import numbacache as NC
            self.assertEqual(r.stdout.strip(), str(Path(td) / "numba" / NC.tag()))

    def test_your_own_setting_wins(self):
        with tempfile.TemporaryDirectory() as td:
            r = run_py("import os, hypnomix; print(os.environ['NUMBA_CACHE_DIR'])", HYPNOMIX_HOME=td, NUMBA_CACHE_DIR="/mine")
            self.assertEqual(r.stdout.strip(), "/mine")


class OneWriterAtATime(unittest.TestCase):
    def fake_numba(self, folder):
        saved = []

        class IndexDataCacheFile:
            def __init__(self):
                self._cache_path = folder
                self.index = {}

            def _load_index(self):
                return dict(self.index)

            def save(self, key, data):
                saved.append((key, data))
                self.index[key] = data

        return types.SimpleNamespace(IndexDataCacheFile=IndexDataCacheFile), saved

    def test_nothing_is_written_until_the_command_ends_and_an_existing_entry_stays(self):
        from hypnomix.core import numbacache as NC
        with tempfile.TemporaryDirectory() as td, mock.patch("atexit.register") as reg:
            mod, saved = self.fake_numba(td)
            NC.lock_saves(mod)
            self.assertTrue(mod.IndexDataCacheFile.save._hypnomix_locked)
            f = mod.IndexDataCacheFile()
            f.index["old"] = "by another command"
            f.save("new", "mine")
            f.save("old", "mine too")
            self.assertEqual(saved, [])                       # kept in memory
            self.assertEqual(reg.call_count, 1)               # written when the command ends
            mod.IndexDataCacheFile.save._hypnomix_flush()
            self.assertEqual(saved, [("new", "mine")])        # "old" was written first by someone else: left as it is
            self.assertEqual(f.index["old"], "by another command")
            self.assertTrue(os.path.exists(os.path.join(td, ".hypnomix-save.lock")))

    def test_it_is_only_installed_once(self):
        from hypnomix.core import numbacache as NC
        with tempfile.TemporaryDirectory() as td:
            mod, _ = self.fake_numba(td)
            NC.lock_saves(mod)
            first = mod.IndexDataCacheFile.save
            NC.lock_saves(mod)
            self.assertIs(mod.IndexDataCacheFile.save, first)

    def test_the_hook_changes_the_real_numba_when_it_loads(self):
        try:
            import numba  # noqa: F401
        except ImportError:
            self.skipTest("numba is not installed")
        r = run_py("import hypnomix\nfrom numba.core import caching\nprint(getattr(caching.IndexDataCacheFile.save, '_hypnomix_locked', False))")
        self.assertEqual(r.stdout.strip(), "True", r.stderr)


class LightImports(unittest.TestCase):
    def test_importing_the_cli_loads_no_heavy_library(self):
        r = run_py("import sys, hypnomix.cli; print(','.join(m for m in ('scipy', 'librosa', 'numba', 'soundfile', 'pedalboard') if m in sys.modules))")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "")

    def test_modules_that_only_needed_scipy_signal_inside_a_function_do_not_load_it(self):
        r = run_py("import sys, hypnomix.engineer.align, hypnomix.engineer.stages, hypnomix.engineer.sidechain, "
                   "hypnomix.workflow.scan; print('scipy.signal' in sys.modules)")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "False")


class ScanCommands(unittest.TestCase):
    def test_a_command_that_hangs_is_stopped_and_says_so(self):
        from hypnomix.workflow import scan as S
        with mock.patch.object(S.subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 120)):
            code, out = S.hx("tune", "a.wav", timeout=120)
        self.assertEqual(code, 124)
        self.assertIn("timed out", out)
        self.assertIn("2 minutes", out)

    def test_a_native_crash_is_run_once_more_with_a_private_cache(self):
        from hypnomix.workflow import scan as S
        calls = []

        def fake(cmd, env=None, **kw):
            calls.append(env)
            if env is None:
                return types.SimpleNamespace(returncode=-11, stdout="", stderr="")
            return types.SimpleNamespace(returncode=0, stdout="fine", stderr="")

        with mock.patch.object(S.subprocess, "run", side_effect=fake):
            code, out = S.hx("tune", "a.wav")
        self.assertEqual((code, out), (0, "fine"))
        self.assertEqual(len(calls), 2)
        private = calls[1]["NUMBA_CACHE_DIR"]
        self.assertTrue(Path(private).name.startswith("hypnomix-work-"))
        self.assertFalse(Path(private).exists())             # removed afterwards

    def test_an_ordinary_failure_is_not_run_again(self):
        from hypnomix.workflow import scan as S
        with mock.patch.object(S.subprocess, "run", return_value=types.SimpleNamespace(returncode=2, stdout="o", stderr="")) as m:
            code, out = S.hx("tune", "a.wav")
        self.assertEqual((code, out, m.call_count), (2, "o", 1))

    def test_a_crash_that_repeats_is_reported_as_it_was(self):
        from hypnomix.workflow import scan as S
        with mock.patch.object(S.subprocess, "run", return_value=types.SimpleNamespace(returncode=-11, stdout="", stderr="")) as m:
            code, out = S.hx("tune", "a.wav")
        self.assertEqual((code, m.call_count), (-11, 2))


class ScanSpeedChoices(unittest.TestCase):
    def test_the_track_roles_command_gets_the_jobs_setting(self):
        from hypnomix.workflow import scan as S
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(S, "hx", return_value=(1, "")) as h:
                S.roles(Path(td) / "x.als", Path(td), 3)
                S.roles(Path(td) / "x.als", Path(td))
        first, second = h.call_args_list
        self.assertEqual(list(first.args[-2:]), ["--jobs", 3])
        self.assertNotIn("--jobs", second.args)

    def test_the_slowest_checks_are_started_first(self):
        from hypnomix.workflow import scan as S
        order = sorted(S.GROUPS, key=lambda g: S.SLOW_FIRST.index(g) if g in S.SLOW_FIRST else len(S.SLOW_FIRST))
        self.assertEqual(order[0], "vocals")
        self.assertEqual(sorted(order), sorted(S.GROUPS))                 # nothing dropped, nothing doubled

    def test_the_render_cache_cap_follows_the_disk(self):
        from hypnomix.session import render as R
        free = lambda n: types.SimpleNamespace(free=n, total=n, used=0)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HYPNOMIX_RENDER_CACHE_MB", None)
            with mock.patch.object(R.shutil, "disk_usage", return_value=free(500e9)):
                self.assertEqual(R._cap_bytes(), 6144e6)
            with mock.patch.object(R.shutil, "disk_usage", return_value=free(10e9)):
                self.assertEqual(R._cap_bytes(), 2048e6)
            os.environ["HYPNOMIX_RENDER_CACHE_MB"] = "100"                  # your own setting wins
            self.assertEqual(R._cap_bytes(), 100e6)


if __name__ == "__main__":
    unittest.main()
