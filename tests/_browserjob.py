"""Browser tests skip where Playwright or a browser is missing, except in the CI browser job (HX_BROWSER_JOB=1), where
a skip would say OK about a test that never ran: there it is a failure."""
import functools
import os
import unittest

REQUIRED = os.environ.get("HX_BROWSER_JOB") == "1"


def skip_or_fail(reason):
    """Raise SkipTest normally, AssertionError in the CI browser job. Works in setUpClass and in a test."""
    if REQUIRED:
        raise AssertionError("HX_BROWSER_JOB=1 but " + reason)
    raise unittest.SkipTest(reason)


def needs_browser(available, reason):
    """Like unittest.skipUnless(available, reason), for a class or a test; a failure in the CI browser job."""
    if available or not REQUIRED:
        return unittest.skipUnless(available, reason)

    def deco(obj):
        if isinstance(obj, type):
            obj.setUpClass = classmethod(lambda cls: skip_or_fail(reason))
            return obj

        @functools.wraps(obj)
        def failing(*a, **k):
            skip_or_fail(reason)
        return failing
    return deco


def start_chrome(**launch):
    """(playwright, browser): Google Chrome, or the Chromium that comes with Playwright when Chrome does not start.

    A Playwright that is left running after a failed launch makes every later browser test of the same process fail
    ("Sync API inside the asyncio loop": one Chrome that would not start on Windows took 24 tests with it), so it is
    always stopped here before the test is told."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        skip_or_fail(f"Playwright cannot be imported: {e}")
    pw = sync_playwright().start()
    why = []
    for how in ({"channel": "chrome"}, {"channel": "chrome"}, {}):
        try:
            return pw, pw.chromium.launch(headless=True, **how, **launch)
        except Exception as e:
            why.append(str(e).splitlines()[0] if str(e) else type(e).__name__)
    pw.stop()
    skip_or_fail("no Chrome and no Chromium starts: " + " | ".join(why))


# ---- a pytest plugin for the CI browser job (`python -m pytest -p tests._browserjob ...` in .github/workflows/tests.yml):
# at the end it prints how many seconds each test file took (setUpClass and every test, all engines), and the same as one
# line of JSON after HX_FILE_SECONDS, which tools/browser_groups.py reads back from a run's logs to rebalance the job's
# groups. pytest's own -q output names no file, so without this the log says only how long the whole group took.
_FILE_SECONDS = {}


def pytest_runtest_logreport(report):
    f = report.nodeid.split("::", 1)[0]
    _FILE_SECONDS[f] = _FILE_SECONDS.get(f, 0.0) + float(getattr(report, "duration", 0.0) or 0.0)


def pytest_terminal_summary(terminalreporter):
    if not _FILE_SECONDS:
        return
    import json
    tr = terminalreporter
    tr.write_sep("-", "seconds per test file")
    for f, s in sorted(_FILE_SECONDS.items(), key=lambda kv: -kv[1]):
        tr.write_line(f"{s:8.1f}s  {f}")
    tr.write_line("HX_FILE_SECONDS " + json.dumps({f: round(s, 1) for f, s in sorted(_FILE_SECONDS.items())}))
