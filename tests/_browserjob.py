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
