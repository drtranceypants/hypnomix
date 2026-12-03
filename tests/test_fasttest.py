"""tools/fasttest.py (the parallel runner CI uses): it reads every result, and it fails loudly when it cannot."""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load():
    spec = importlib.util.spec_from_file_location("fasttest_under_test", ROOT / "tools" / "fasttest.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Reader(unittest.TestCase):
    def run_runner(self, files):
        """Run the unittest runner over a throwaway repository holding these test files; return (exit status, its output)."""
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
                rc = ft.main(["--runner", "unittest", "--jobs", "1"])
            return rc, out.getvalue()

    def test_a_test_that_prints_between_its_name_and_its_result_is_counted(self):
        rc, out = self.run_runner({"test_chatty.py": (
            "import unittest\n"
            "class T(unittest.TestCase):\n"
            "    def test_a(self):\n        print('some text')\n"
            "    def test_b(self):\n        print('\\nmore text')\n        self.skipTest('no')\n"
            "    def test_c(self):\n        pass\n")})
        self.assertEqual(rc, 0, out)
        self.assertIn("2 passed, 0 failed, 1 skipped", out)

    def test_a_file_that_cannot_be_imported_or_holds_no_test_fails_the_run(self):
        rc, out = self.run_runner({
            "test_good.py": "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n",
            "test_broken.py": "import a_module_that_is_not_there\n",
            "test_empty.py": "def test_bare_function():\n    assert True\n"})
        self.assertEqual(rc, 1, out)
        self.assertIn("test_broken.py::(no test of this file reported", out)
        self.assertIn("test_empty.py::(no test of this file reported", out)

    def test_a_failing_test_is_reported_by_name(self):
        rc, out = self.run_runner({"test_bad.py": (
            "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.fail('x')\n")})
        self.assertEqual(rc, 1, out)
        self.assertIn("test_bad.py::tests.test_bad.T", out)


if __name__ == "__main__":
    unittest.main()
