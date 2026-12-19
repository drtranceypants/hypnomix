"""Every test that drives a real browser must run in the `ui-browser-geometry` CI job.

The regular unittest jobs have no Playwright, so a browser test missing from that job's list only skips there and never
runs anywhere in CI. This reads .github/workflows/tests.yml as text and fails for any tests/test_*.py that drives a
browser but is neither in the job's list nor in KNOWN_NOT_IN_CI (with the reason).
"""
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TESTS = REPO / "tests"
WORKFLOW = REPO / ".github" / "workflows" / "tests.yml"

# {file name: why it is not in the job}. Keep this empty if you can: add the file to the job instead.
KNOWN_NOT_IN_CI = {
}

DRIVES_BROWSER = ("sync_playwright", "playwright.sync_api", "_chaos.HAVE_PW", "HAVE_PW", "test_browser_chaos_and_perf_v170")


def job_files():
    text = WORKFLOW.read_text(encoding="utf-8")
    start = text.index("\n  ui-browser-geometry:")
    m = re.search(r"\n  [A-Za-z0-9_-]+:\n", text[start + 1:])
    block = text[start:start + 1 + m.start()] if m else text[start:]
    return set(re.findall(r"tests/(test_[A-Za-z0-9_]+\.py)", block))


class BrowserJobCoverage(unittest.TestCase):
    def test_every_listed_file_exists(self):
        missing = sorted(f for f in job_files() if not (TESTS / f).is_file())
        self.assertEqual(missing, [], "named in the ui-browser-geometry job but not in tests/")

    def test_every_browser_test_is_in_the_job(self):
        listed = job_files()
        self.assertTrue(listed, "found no test files in the ui-browser-geometry job")
        loose = []
        for p in sorted(TESTS.glob("test_*.py")):
            if p.name == Path(__file__).name or p.name in listed or p.name in KNOWN_NOT_IN_CI:
                continue
            src = p.read_text(encoding="utf-8", errors="replace")
            if any(k in src for k in DRIVES_BROWSER):
                loose.append(p.name)
        self.assertEqual(loose, [], "drive a browser but run in no CI job: add to ui-browser-geometry in "
                                    ".github/workflows/tests.yml, or to KNOWN_NOT_IN_CI with a reason")

    def test_known_exceptions_are_real_and_not_listed(self):
        listed = job_files()
        for name, why in KNOWN_NOT_IN_CI.items():
            self.assertTrue((TESTS / name).is_file(), name)
            self.assertNotIn(name, listed, f"{name} is in the job: drop it from KNOWN_NOT_IN_CI")
            self.assertTrue(why.strip(), name)


if __name__ == "__main__":
    unittest.main()
