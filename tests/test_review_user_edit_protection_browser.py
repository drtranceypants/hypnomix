"""Real-browser E2E gate for Review User-Edit Protection (v1.8.0).

Verifies that manual edits made AFTER a review is applied are NEVER silently
overwritten by a subsequent review's default 'Apply All' button:
  1. First review scan + Apply All succeeds.
  2. Subsequent manual edit (e.g. Lead Vocal fader via HX.edit) is tracked.
  3. Next review scan shows #rvUserEditProtectBanner asking the user whether
     to allow AI override or keep their edits, and excludes protected findings
     from default Apply All.
  4. Clicking #rvAllowAiOverride unlocks the protected finding(s) on demand.
  5. Clicking #rvKeepUserEdits marks protected finding(s) skipped and dismisses
     the prompt while keeping user edits untouched.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

REQUIRED = os.environ.get("HX_BROWSER_JOB") == "1"


def _real_home() -> Path:
    real = os.environ.get("HX_TESTS_REAL_HOME")
    return Path(real) if real else Path.home()


def _point_playwright_at_real_cache() -> None:
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return
    home = _real_home()
    for c in (
        home / "Library" / "Caches" / "ms-playwright",
        home / ".cache" / "ms-playwright",
        Path(os.environ.get("LOCALAPPDATA", str(home))) / "ms-playwright",
    ):
        if c.is_dir():
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(c)
            return


try:
    _point_playwright_at_real_cache()
    from playwright.sync_api import sync_playwright
    HAVE_PW = True
except Exception:
    HAVE_PW = False
    sync_playwright = None


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed")
class TestReviewUserEditProtectionBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not HAVE_PW:
            raise AssertionError("HX_BROWSER_JOB=1 but Playwright cannot be imported")
        from tests.test_api_fuzz_and_auth_v170 import AppServer
        cls.srv = AppServer()
        cls.pw = sync_playwright().start()
        cls.browser = None
        for how in ({}, {"channel": "chrome"}):
            try:
                cls.browser = cls.pw.chromium.launch(headless=True, **how)
                break
            except Exception:
                pass
        if cls.browser is None:
            cls.pw.stop()
            cls.srv.close()
            if REQUIRED:
                raise AssertionError("No Chromium could start")
            raise unittest.SkipTest("No Chromium could start")

    @classmethod
    def tearDownClass(cls) -> None:
        for obj, meth in ((getattr(cls, "browser", None), "close"), (getattr(cls, "pw", None), "stop"), (getattr(cls, "srv", None), "close")):
            if obj is not None:
                try:
                    getattr(obj, meth)()
                except Exception:
                    pass

    def test_manual_edits_after_review_are_protected_from_apply_all(self) -> None:
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        try:
            page.goto(f"{self.srv.base}/daw/", wait_until="domcontentloaded")
            page.wait_for_selector("#noEngine button", timeout=15000)
            page.locator("#noEngine button", has_text="demo song").click()
            page.wait_for_function("() => !!(window.HX && window.HX.reviewProtection && window.HX.runScan)", timeout=15000)

            # Reset any leftover protection state
            page.evaluate("() => window.HX.reviewProtection.reset()")

            # 1. Run first review scan & apply all (in the Advanced layout, which has the list and Apply all)
            page.evaluate("() => { window.HX.guidedReview.setLayout('advanced', { localOnly: true }); window.HX.setView('review'); window.HX.runScan(true); }")
            page.wait_for_function("() => window.HX.S.findings && window.HX.S.findings.length >= 5", timeout=15000)
            page.wait_for_selector("#rvApplyAll:not([disabled])", timeout=10000)
            page.click("#rvApplyAll")
            page.wait_for_function(
                "() => window.HX.S.findings.every(f => f.status === 'applied')",
                timeout=10000,
            )

            # 2. User makes a manual edit on Lead Vocal (t1) level AFTER review applied
            page.evaluate(
                "() => window.HX.edit({ trackId: 't1', param: 'fader' }, -1.5, 'Manual Lead Vocal level')"
            )
            prot_edits = page.evaluate("() => window.HX.reviewProtection.getProtectedEdits()")
            self.assertGreaterEqual(len(prot_edits), 1, "Manual edit after review must be recorded")

            # 3. User runs a second review scan
            page.evaluate("() => window.HX.runScan(true)")
            page.wait_for_function(
                "() => window.HX.S.findings && window.HX.S.findings.length >= 5 && window.HX.S.findings.some(f => f.status === 'open')",
                timeout=15000,
            )

            # Banner must appear asking whether to let AI override manual edits
            banner = page.locator("#rvUserEditProtectBanner")
            banner.wait_for(state="visible", timeout=10000)
            banner_txt = banner.inner_text()
            self.assertIn("ignored to protect your manual edits", banner_txt)
            self.assertIn("Apply All will not overwrite", banner_txt)

            # f1 (Lead Vocal level) must be protected
            f1_protected = page.evaluate(
                "() => { const f1 = window.HX.S.findings.find(f => f.id === 'f1'); return !!(f1 && window.HX.reviewProtection.isFindingProtected(f1)); }"
            )
            self.assertTrue(f1_protected, "Lead Vocal level finding f1 must be protected")

            # Clicking default Apply All MUST NOT apply f1, while applying unprotected findings
            page.click("#rvApplyAll")
            page.wait_for_function(
                "() => window.HX.S.findings.some(f => f.id === 'f2' && f.status === 'applied')",
                timeout=10000,
            )
            f1_status_after_apply_all = page.evaluate(
                "() => (window.HX.S.findings.find(f => f.id === 'f1') || {}).status"
            )
            self.assertNotEqual(
                f1_status_after_apply_all,
                "applied",
                "Default Apply All must NEVER overwrite protected manual user edits",
            )

            # 4. User clicks 'Allow AI Override' -> f1 unlocks and can now be applied
            page.click("#rvAllowAiOverride")
            page.wait_for_function(
                "() => !document.querySelector('#rvUserEditProtectBanner')",
                timeout=5000,
            )
            f1_still_protected = page.evaluate(
                "() => { const f1 = window.HX.S.findings.find(f => f.id === 'f1'); return !!(f1 && window.HX.reviewProtection.isFindingProtected(f1)); }"
            )
            self.assertFalse(f1_still_protected, "Allow AI Override must unlock f1")

            # 5. Run another scan and test 'Keep My Edits'
            page.evaluate("() => window.HX.runScan(true)")
            page.wait_for_selector("#rvUserEditProtectBanner", state="visible", timeout=15000)
            page.click("#rvKeepUserEdits")
            page.wait_for_function(
                "() => !document.querySelector('#rvUserEditProtectBanner')",
                timeout=5000,
            )
            f1_status_kept = page.evaluate(
                "() => (window.HX.S.findings.find(f => f.id === 'f1') || {}).status"
            )
            self.assertEqual(f1_status_kept, "skipped", "Keep My Edits must skip protected finding")

            self.assertEqual(errors, [], f"Zero pageerrors expected, got: {errors}")
        finally:
            ctx.close()


if __name__ == "__main__":
    unittest.main()
