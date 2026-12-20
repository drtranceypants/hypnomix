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


class PagesComeFromAThreadedServer(unittest.TestCase):
    """A browser test that serves the DAW folder itself (http.server.SimpleHTTPRequestHandler) does it from a threaded
    server. Chromium opens spare connections next to the ones it uses, and a one-at-a-time socketserver.TCPServer or
    HTTPServer serves one connection at a time: on GitHub's Windows runner some of the page's 130-odd scripts then
    did not load, so HX.layoutMode, HX.setView or HX.emulator never appeared (2.1.1; the Mac happened to cope)."""

    ONE_AT_A_TIME = re.compile(r"\b(?:socketserver\.TCPServer|(?<![A-Za-z_])HTTPServer)\s*\(")

    def test_no_one_at_a_time_static_server(self):
        bad = []
        for p in sorted(TESTS.glob("test_*.py")):
            if p.name == Path(__file__).name:
                continue
            src = p.read_text(encoding="utf-8", errors="replace")
            if "SimpleHTTPRequestHandler" in src and self.ONE_AT_A_TIME.search(src):
                bad.append(p.name)
        self.assertEqual(bad, [], "serve the page with http.server.ThreadingHTTPServer (and protocol_version"
                                  " 'HTTP/1.1' on the handler), as tests/test_daw_ui_geometry_browser.py does")

    def test_the_check_sees_a_one_at_a_time_server(self):
        self.assertTrue(self.ONE_AT_A_TIME.search('srv = socketserver.TCPServer(("127.0.0.1", 0), h)'))
        self.assertTrue(self.ONE_AT_A_TIME.search('srv = http.server.HTTPServer(("127.0.0.1", 0), h)'))
        self.assertFalse(self.ONE_AT_A_TIME.search('srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)'))


class MissingBrowserFailsInTheJob(unittest.TestCase):
    """tests/_browserjob.py: a missing Playwright is a skip on a laptop and a failure in the CI browser job."""

    def run_one(self, required):
        from unittest import mock
        from tests import _browserjob as BJ
        with mock.patch.object(BJ, "REQUIRED", required):
            @BJ.needs_browser(False, "no browser here")
            class T(unittest.TestCase):
                def test_x(self):
                    pass
            r = unittest.TestResult()
            unittest.defaultTestLoader.loadTestsFromTestCase(T).run(r)
        return r

    def test_a_laptop_skips(self):
        r = self.run_one(False)
        self.assertEqual((len(r.skipped), len(r.errors), len(r.failures)), (1, 0, 0))

    def test_the_ci_browser_job_fails(self):
        r = self.run_one(True)
        self.assertEqual(len(r.skipped), 0)
        self.assertTrue(r.errors or r.failures)
        self.assertIn("HX_BROWSER_JOB=1", str(r.errors + r.failures))


if __name__ == "__main__":
    unittest.main()
