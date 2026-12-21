"""tools/fasttest.py crash forensics: a child that dies mid-run is named by file, only that file fails, and the files it
never reached still run (in a fresh group) and pass. Also --file-timeout and --shuffle.

Before this, a group whose process died (Mac 3.9: a native crash in numba/librosa) reported "20 failed" with no names:
every file after the crash was counted as failed and none of them ran.
"""
import contextlib
import importlib.util
import io
import os
import re
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

OK = "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n    def test_b(self):\n        pass\n"
CRASH_MID_TEST = ("import os, unittest\nclass T(unittest.TestCase):\n    def test_1_fine(self):\n        pass\n"
                  "    def test_2_dies(self):\n        os._exit(139)\n")
CRASH_AT_IMPORT = "import os\nos._exit(134)\nimport unittest\n"
ABORTS = "import os, unittest\nclass T(unittest.TestCase):\n    def test_abort(self):\n        os.abort()\n"
# a real native crash (a read of address 0: SIGSEGV or SIGBUS on POSIX, an access violation 0xC0000005 on Windows), the
# first time only (CRASHES_ONCE: a marker file says it has crashed) or every time
SEGFAULT = "import faulthandler\nfaulthandler._read_null()\n"
CRASHES_ONCE = ("import os, unittest\nclass T(unittest.TestCase):\n    def test_1_fine(self):\n        pass\n"
                "    def test_2_crashes_once(self):\n"
                "        mark = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'crashed-once.mark')\n"
                "        if not os.path.exists(mark):\n"
                "            open(mark, 'w', encoding='utf-8').close()\n"
                "            " + SEGFAULT.replace("\n", "\n            ").rstrip() + "\n")
CRASHES_ALWAYS = ("import unittest\nclass T(unittest.TestCase):\n    def test_1_fine(self):\n        pass\n"
                  "    def test_2_crashes(self):\n        " + SEGFAULT.replace("\n", "\n        ").rstrip() + "\n")
HANGS = "import time, unittest\nclass T(unittest.TestCase):\n    def test_hang(self):\n        time.sleep(120)\n"


def load():
    spec = importlib.util.spec_from_file_location("fasttest_forensics_under_test", ROOT / "tools" / "fasttest.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def has_pytest():
    try:
        import pytest  # noqa: F401
        return True
    except ImportError:
        return False


class Forensics(unittest.TestCase):
    def setUp(self):
        env = unittest.mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("GITHUB_ACTIONS", None)  # GitHub's CI sets it, and the runner under test then adds ::warning lines
                                                # (only the test that sets it on purpose should see them)

    def run_runner(self, files, extra=(), runner="unittest"):
        """Run fasttest over a throwaway repository holding these test files; return (exit status, its output)."""
        ft = load()
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "tests").mkdir()
            (repo / "tests" / "__init__.py").write_text("", encoding="utf-8")
            for name, text in files.items():
                (repo / "tests" / name).write_text(text, encoding="utf-8")
            ft.REPO, ft.TESTS, ft.DURATIONS = repo, repo / "tests", repo / "tests" / ".durations.json"
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = ft.main(["--runner", runner, "--jobs", "1", *extra])
            return rc, out.getvalue()

    def summary(self, out):
        m = re.search(r"fasttest: (\d+) passed, (\d+) failed, (\d+) skipped", out)
        self.assertIsNotNone(m, out)
        return tuple(int(x) for x in m.groups())

    def failed_lines(self, out):
        return [l.strip() for l in out.split("FAILED:\n", 1)[1].splitlines() if l.startswith("  ")] if "FAILED:\n" in out else []

    def check_mid_test_crash(self, runner):
        files = {"test_a_ok.py": OK, "test_b_crash.py": CRASH_MID_TEST, "test_c_ok.py": OK, "test_d_ok.py": OK}
        rc, out = self.run_runner(files, runner=runner)
        self.assertEqual(rc, 1, out)
        self.assertRegex(out, r"group g1 DIED \(exit (139|-?\d+)\) while running test_b_crash\.py; re-running 2 remaining files")
        bad = self.failed_lines(out)
        self.assertEqual(len(bad), 1, out)
        self.assertTrue(bad[0].startswith("test_b_crash.py::"), bad)
        passed, failed, _ = self.summary(out)
        # a (2) + b's first test (1) + c and d (4), all counted; only the crashed file failed
        self.assertEqual((passed, failed), (7, 1), out)
        self.assertIn("test_c_ok.py", out.split("DIED", 1)[1])
        self.assertNotRegex(out, r"test_[cd]_ok\.py::\(")

    def test_a_crash_in_the_middle_of_a_test_fails_only_that_file_and_the_rest_still_run(self):
        self.check_mid_test_crash("unittest")

    @unittest.skipUnless(has_pytest(), "pytest is not installed (the unittest runner case above covers CI)")
    def test_the_same_with_the_pytest_runner(self):
        self.check_mid_test_crash("pytest")

    @unittest.skipIf(os.name == "nt", "os.abort() raises SIGABRT on POSIX only")
    def test_an_abort_prints_the_faulthandler_stack_and_names_the_file(self):
        rc, out = self.run_runner({"test_a_ok.py": OK, "test_b_aborts.py": ABORTS, "test_c_ok.py": OK})
        self.assertEqual(rc, 1, out)
        self.assertRegex(out, r"group g1 DIED \(exit -?\d+\) while running test_b_aborts\.py; re-running 1 remaining files")
        self.assertIn("Fatal Python error", out, "PYTHONFAULTHANDLER=1 must print the stack of the aborted child")
        self.assertEqual(self.summary(out)[:2], (4, 1), out)

    def test_a_crash_while_importing_is_found_by_halving_and_the_others_pass(self):
        files = {"test_a_ok.py": OK, "test_b_ok.py": OK, "test_c_import_dies.py": CRASH_AT_IMPORT, "test_d_ok.py": OK, "test_e_ok.py": OK}
        rc, out = self.run_runner(files)
        self.assertEqual(rc, 1, out)
        bad = self.failed_lines(out)
        self.assertEqual(len(bad), 1, out)
        self.assertTrue(bad[0].startswith("test_c_import_dies.py::"), bad)
        self.assertIn("while importing or starting this file", bad[0])
        self.assertEqual(self.summary(out)[:2], (8, 1), out)

    def test_a_hung_file_is_stopped_by_the_file_timeout_and_the_rest_run(self):
        rc, out = self.run_runner({"test_a_ok.py": OK, "test_b_hangs.py": HANGS, "test_c_ok.py": OK}, extra=["--file-timeout", "3"])
        self.assertEqual(rc, 1, out)
        self.assertIn("test_b_hangs.py still running after 3s (--file-timeout)", out)
        self.assertRegex(out, r"group g1 TIMED OUT after 3s while running test_b_hangs\.py; re-running 1 remaining files")
        self.assertEqual(self.summary(out)[:2], (4, 1), out)

    def test_a_clean_run_is_unchanged(self):
        rc, out = self.run_runner({"test_a_ok.py": OK, "test_b_ok.py": OK})
        self.assertEqual(rc, 0, out)
        self.assertNotIn("DIED", out)
        self.assertEqual(self.summary(out), (4, 0, 0))

    def test_the_children_run_with_faulthandler_and_unbuffered_output(self):
        ft = load()
        with tempfile.TemporaryDirectory() as td:
            env = ft.child_env(Path(td), Path(td) / "numba", Path(td) / "mpl")
        self.assertEqual(env["PYTHONFAULTHANDLER"], "1")
        self.assertEqual(env["PYTHONUNBUFFERED"], "1")


class CrashRetry(Forensics):
    """A file whose child died of a native crash (the numba segfaults of the 2026-12-20 CI) runs once more on its own: a
    pass then passes the run with a CRASH RETRY line; a second crash, a timeout, an abort or a chosen exit status fail."""

    def test_a_file_that_crashes_once_passes_on_its_retry_and_the_run_says_so(self):
        rc, out = self.run_runner({"test_a_ok.py": OK, "test_b_crash_once.py": CRASHES_ONCE, "test_c_ok.py": OK})
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"group g1 DIED \(exit -?\d+\) while running test_b_crash_once\.py; re-running 1 remaining "
                              r"files and test_b_crash_once\.py once more on its own \((SIGSEGV|SIGBUS|access violation 0xC0000005)\: CRASH RETRY\)")
        self.assertRegex(out, r"CRASH RETRY: test_b_crash_once\.py crashed in group g1 \(\S.*\) and passed when run again on its own")
        # a (2) + c (2) + b's two tests once: the first try's pass is taken back, not counted twice
        self.assertEqual(self.summary(out), (6, 0, 0), out)
        self.assertNotIn("::warning", out.replace("CRASH RETRY", ""), "the GitHub annotation is only for GitHub Actions")

    def test_on_github_actions_the_retry_is_a_warning_on_the_run_page(self):
        with unittest.mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            rc, out = self.run_runner({"test_a_ok.py": OK, "test_b_crash_once.py": CRASHES_ONCE})
        self.assertEqual(rc, 0, out)
        self.assertIn("::warning title=Native crash, passed on retry::test_b_crash_once.py crashed", out)

    def test_a_file_that_crashes_again_fails_the_run(self):
        rc, out = self.run_runner({"test_a_ok.py": OK, "test_b_crashes.py": CRASHES_ALWAYS, "test_c_ok.py": OK})
        self.assertEqual(rc, 1, out)
        self.assertIn("did not pass when run again on its own (group g1c): that fails the run", out)
        bad = self.failed_lines(out)
        self.assertEqual(len(bad), 1, out)
        self.assertTrue(bad[0].startswith("test_b_crashes.py::(group g1c DIED"), bad)
        self.assertEqual(self.summary(out)[:2], (5, 1), out)       # a, c and b's first test (in the retry), b failed once

    def test_a_chosen_exit_status_and_an_abort_are_never_retried(self):
        rc, out = self.run_runner({"test_a_ok.py": OK, "test_b_crash.py": CRASH_MID_TEST})
        self.assertEqual(rc, 1, out)
        self.assertNotIn("CRASH RETRY", out)
        if os.name != "nt":
            rc, out = self.run_runner({"test_a_ok.py": OK, "test_b_aborts.py": ABORTS})
            self.assertEqual(rc, 1, out)
            self.assertNotIn("CRASH RETRY", out)

    def test_only_so_many_files_are_retried_in_one_run(self):
        ft = load()
        files = {f"test_{c}_crash_once.py": CRASHES_ONCE.replace("crashed-once.mark", f"crashed-once-{c}.mark") for c in "abc"}
        rc, out = self.run_runner(files)
        self.assertEqual(ft.MAX_CRASH_RETRIES, 2)
        self.assertEqual(rc, 1, out)
        self.assertEqual(len(re.findall(r"and passed when run again on its own", out.split("=" * 70)[0])), 2, out)
        bad = self.failed_lines(out)
        self.assertEqual(len(bad), 1, out)
        self.assertTrue(bad[0].startswith("test_c_crash_once.py::"), bad)

    def test_native_crash_reads_signals_and_the_windows_code_only(self):
        ft = load()
        import signal
        self.assertEqual(ft.native_crash(-signal.SIGSEGV), "SIGSEGV")
        self.assertEqual(ft.native_crash(3221225477), "access violation 0xC0000005")
        for rc in (0, 1, 139, 134, -getattr(signal, "SIGABRT", 6), -getattr(signal, "SIGKILL", 9), None):
            self.assertIsNone(ft.native_crash(rc), rc)


class Shuffle(unittest.TestCase):
    def test_a_seed_gives_the_same_order_and_another_seed_another(self):
        ft = load()
        files = ["test_00_isolation.py"] + [f"test_{c}.py" for c in "abcdefghijklmnop"]
        one, again, other = ft.shuffled_deal(files, 3, 7), ft.shuffled_deal(files, 3, 7), ft.shuffled_deal(files, 3, 8)
        self.assertEqual(one, again)
        self.assertNotEqual(one, other)
        for g in one:
            self.assertEqual(g[0], "test_00_isolation.py", "the isolation check stays first in every group")
        self.assertEqual(sorted(f for g in one for f in g[1:]), sorted(files[1:]), "every file exactly once")
        self.assertNotEqual([f for g in one for f in g[1:]], sorted(files[1:]), "the order really is shuffled")

    def test_the_runner_takes_shuffle_and_says_the_seed(self):
        rc, out = Forensics.run_runner(Forensics(), {"test_a_ok.py": OK, "test_b_ok.py": OK, "test_c_ok.py": OK}, extra=["--shuffle", "42"])
        self.assertEqual(rc, 0, out)
        self.assertIn("shuffle seed 42", out)


if __name__ == "__main__":
    unittest.main()
