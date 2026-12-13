"""Run the real-browser geometry tests the way CI runs them: with Playwright's own Chromium, never Google Chrome.

On a developer's Mac the tests launch Google Chrome first (channel="chrome") and only fall back to Playwright's Chromium,
so a layout that only breaks in Chromium (as v1.6.0's tag run found) passes locally. This refuses the Chrome channel, so
every test takes the fallback, like the CI runner. Used by tools/release_preflight.sh before a release is tagged:

    uv run --no-project --with playwright --with pytest python -m playwright install chromium
    uv run --no-project --with-editable . --with playwright --with pytest python tools/browser_ci_check.py
"""
import os
import sys

import pytest
from playwright.sync_api._generated import BrowserType

TESTS = [
    "tests/test_daw_ui_geometry_browser.py",
    "tests/test_daw_emulator_geometry_browser.py",
    "tests/test_button_corners.py",
    "tests/test_theme_contrast_browser.py",
    "tests/test_step_sequencer_browser.py",
    "tests/test_arranger_vca_notes_browser.py",
    "tests/test_tuner_gen_browser.py",
    "tests/test_master_analyzer_browser.py",
    "tests/test_tempo_calc_browser.py",
    "tests/test_full_app_7views_8menus_browser.py",
    "tests/test_interactive_controls_ci_v180.py",
    "tests/test_review_user_edit_protection_browser.py",
    "tests/test_remix_mode_browser.py",
    "tests/test_studio_tools_e2e_v180.py",
]

_launch = BrowserType.launch


def _no_chrome(self, *args, **kwargs):
    if kwargs.get("channel"):
        raise RuntimeError("browser_ci_check: Google Chrome is refused here, as on the CI runner")
    return _launch(self, *args, **kwargs)


BrowserType.launch = _no_chrome

if __name__ == "__main__":
    os.environ.setdefault("CI", "true")
    # the tests move HOME to a scratch folder (tests/_isolate.py), where Playwright would not find its browser
    if "PLAYWRIGHT_BROWSERS_PATH" not in os.environ:
        home = os.path.expanduser("~")
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = (
            os.path.join(home, "Library", "Caches", "ms-playwright") if sys.platform == "darwin"
            else os.path.join(os.environ.get("LOCALAPPDATA", home), "ms-playwright") if os.name == "nt"
            else os.path.join(home, ".cache", "ms-playwright"))
    args = sys.argv[1:]
    paths = [a for a in args if not a.startswith("-")]
    sys.exit(pytest.main(["-q", *[a for a in args if a.startswith("-")], *(paths or TESTS)]))
