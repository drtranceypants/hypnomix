"""How long a test waits for a program it starts (Node.js running a page or device script), sized for the machine.

A test's limit is written for a quiet laptop. On a CI runner the same script can take several times as long: the
Windows runners have four slow cores and tools/fasttest.py runs three test groups on them at once, and a new script
file is scanned by the virus checker before Node.js may read it. In the v2.1.1 CI a page script that takes about a
second on a laptop ran past test_ai_arranger_panel.py's 20-second limit, and the test failed on the load, not on the app.

    subprocess.run([node, path], ..., timeout=_timeouts.scaled(20))

`scaled(seconds)` is the limit as written on a laptop, and SCALE times it on CI (CI=true): 3, or what
HX_TEST_TIMEOUT_SCALE says. A real hang still fails, only later, and never later than CEILING seconds, so it fails
inside the test (with what the script printed) before tools/fasttest.py's per-file limit (300 s, 420 s on Windows)
stops the whole file. tests/test_test_hygiene.py checks that every test that starts Node.js goes through here.
"""
import os

SCALE_ENV = "HX_TEST_TIMEOUT_SCALE"
CI_SCALE = 3.0
CEILING = 240.0       # under tools/fasttest.py's 300 s per-file limit


def scale(environ=None):
    """How much longer than on a laptop a program may take here: 1 on a laptop, 3 on CI (or HX_TEST_TIMEOUT_SCALE)."""
    env = os.environ if environ is None else environ
    raw = env.get(SCALE_ENV, "").strip()
    if raw:
        try:
            return max(1.0, float(raw))
        except ValueError:
            pass
    return CI_SCALE if env.get("CI", "").strip().lower() in ("1", "true", "yes") else 1.0


def scaled(seconds, environ=None):
    """The limit for a program a test starts: `seconds` on a laptop, longer on CI, never past CEILING (unless the
    limit as written is already longer)."""
    s = float(seconds)
    return max(s, min(s * scale(environ), CEILING))
