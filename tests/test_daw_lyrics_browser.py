"""Real-browser Playwright geometry & interactive test for HypnoDAW Lyrics Scanner, Editor & Export .txt."""
from __future__ import annotations

import functools
import http.server
import socketserver
import threading
from pathlib import Path

import os
import unittest

REQUIRED = os.environ.get("HX_BROWSER_JOB") == "1"
try:
    from playwright import sync_api as playwright
    HAVE_PW = True
except Exception:
    HAVE_PW = False
    playwright = None

DAW_DIR = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


def _start_static_server(directory: Path):
    handler = functools.partial(_QuietHandler, directory=str(directory))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, port


VIEWPORTS = [{"width": 1440, "height": 900}, {"width": 1280, "height": 800}]


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed (pip install playwright)")
class LyricsScannerBrowserTest(unittest.TestCase):
    def test_lyrics_scanner_editor_and_export_dialog_browser(self):
        if not HAVE_PW:
            raise AssertionError("HX_BROWSER_JOB=1 but Playwright cannot be imported")
        for viewport in VIEWPORTS:
            with self.subTest(viewport=viewport):
                self._check(viewport)

    def _check(self, viewport):
        srv, port = _start_static_server(DAW_DIR)
        try:
            with playwright.sync_playwright() as p:
                browser = p.chromium.launch()
                page = browser.new_page(viewport=viewport)
                errors = []
                page.on("pageerror", lambda err: errors.append(str(err)))

                page.goto(f"http://127.0.0.1:{port}/index.html", wait_until="domcontentloaded")
                page.wait_for_function("() => !!(window.HX && window.HX.lyrics && window.HX.exportDialog)", timeout=15000)

                # 1. Open View menu and verify Lyrics & Scanner item is hit-testable
                page.click("#btnViewMenu")
                page.wait_for_selector("#viewPop:not([hidden])")
                hit_ok = page.evaluate("""() => {
                    const el = document.querySelector('#btnViewLyrics');
                    if (!el) return false;
                    const r = el.getBoundingClientRect();
                    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
                    return !!(hit && (hit === el || el.contains(hit)));
                }""")
                assert hit_ok is True

                # 2. Open Lyrics Scanner & Editor, scan demo audio, edit a line, toggle timeline lane
                page.click("#btnViewLyrics")
                page.wait_for_selector("#lyricsOverlay:not([hidden])")
                page.click("#lyScanBtn")
                page.wait_for_selector(".ly-row")
                row_count = page.locator(".ly-row").count()
                assert row_count >= 4

                # Edit first lyric line
                first_input = page.locator(".ly-row .ly-text-in").first
                first_input.fill("Edited opening lyric line")
                assert "Edited opening lyric line" in page.evaluate("() => window.HX.lyrics.getText(false)")

                # The bar and time of a line far into a song fit on their button
                cut = page.evaluate("""() => {
                    const b = document.querySelector('.ly-row .ly-time-btn');
                    const was = b.textContent;
                    b.textContent = 'Bar 128 · 10:30.0';
                    const over = b.scrollWidth - b.clientWidth;
                    b.textContent = was;
                    return over;
                }""")
                assert cut <= 0, f"bar and time are cut by {cut} px"

                # A click on a line's bar and time moves the playhead there
                want = page.evaluate("() => window.HX.lyrics.lines[2].start_beat")
                assert want > 0
                page.locator(".ly-row .ly-time-btn").nth(2).click()
                assert abs(page.evaluate("() => window.HX.pos()") - want) < 0.01

                # Ask AI puts the line in the Assistant's own box, for the person to finish
                page.locator(".ly-row").nth(2).get_by_role("button", name="Ask AI").click()
                page.wait_for_function("() => { const a = document.activeElement; return !!a && !!a.closest('#assistant') && a.value.includes(window.HX.lyrics.lines[2].text); }", timeout=4000)
                page.evaluate("() => { const a = document.activeElement; a.value = ''; a.dispatchEvent(new Event('input', { bubbles: true })); a.blur(); window.HX.lyrics.open(); }")
                page.wait_for_selector(".ly-row")

                # Switch to Raw Text tab and verify edited text is present
                page.click("#lyTabRaw")
                page.wait_for_selector("#lyRawTextarea")
                assert "Edited opening lyric line" in page.locator("#lyRawTextarea").input_value()

                # Check no clipped buttons in lyrics dialog
                clipped = page.evaluate("""() => {
                    const dlg = document.querySelector('.lyrics-dlg');
                    return [...dlg.querySelectorAll('button')].filter((b) => {
                        const st = getComputedStyle(b);
                        return st.display !== 'none' && b.offsetWidth > 0 && b.scrollWidth > b.clientWidth + 2;
                    }).map((b) => b.textContent.trim());
                }""")
                assert clipped == [], f"Clipped buttons in Lyrics dialog: {clipped}"

                page.click("#lySaveCloseBtn")
                page.wait_for_selector("#lyricsOverlay[hidden]", state="attached")

                # 3. Open Export dialog, verify Lyrics (.txt) editor & export button
                page.evaluate("() => window.HX.exportDialog.open()")
                page.wait_for_selector("#exportOverlay:not([hidden])")
                assert page.locator("#expLyricsDetails").is_visible()
                assert "Edited opening lyric line" in page.locator("#expLyricsText").input_value()

                # Edit lyrics directly inside Export dialog and click Export Lyrics (.txt)
                page.locator("#expLyricsText").fill("[Verse 1]\nFinal exported lyric text\n")
                page.click("#expLyricsExportBtn")
                page.wait_for_selector("#expSummary:not([hidden])")
                summary_txt = page.locator("#expSummary").inner_text()
                assert "Exported lyrics (.txt)" in summary_txt

                # Verify Export dialog buttons have zero text clipping
                exp_clipped = page.evaluate("""() => {
                    const dlg = document.querySelector('.export-dlg');
                    return [...dlg.querySelectorAll('button')].filter((b) => {
                        const st = getComputedStyle(b);
                        return st.display !== 'none' && b.offsetWidth > 0 && b.scrollWidth > b.clientWidth + 2;
                    }).map((b) => b.textContent.trim());
                }""")
                assert exp_clipped == [], f"Clipped buttons in Export dialog: {exp_clipped}"
                assert errors == [], f"Uncaught page errors: {errors}"
                browser.close()
        finally:
            srv.shutdown()
