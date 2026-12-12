"""Tune & Align editor in a real browser (v1.7.0 wave 3): opens on a short synthetic sung clip, lists its notes, takes
real clicks on a note, accept / leave as sung, mode, Original / Tuned playback, the checkbox options, Undo and Apply,
in both themes at 1440x900 and 1280x800, with zero console or page errors and no overlapping header controls.

Runs the real app server (no engine) and drives /daw/ in headless Chromium with Playwright. Screenshots of the finished
editor go to handoffs/orchestrator/w3-shots/ when HX_SHOTS is set to that folder.

Run with:  ~/ai-producer/.venv/bin/python -m unittest tests.test_tune_align_ui_browser
"""
from __future__ import annotations

import hashlib
import os
import sys
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.test_browser_chaos_and_perf_v170 import HAVE_PW, INIT, SET_THEME_JS, sync_playwright   # noqa: E402

SR = 44100
SHOTS = os.environ.get("HX_SHOTS", "")


def sung(midi, dur, amp=0.3, vib=25.0, rate=5.5):
    t = np.arange(int(dur * SR)) / SR
    f = 440 * 2 ** ((midi - 69) / 12) * 2 ** ((vib / 1200) * np.sin(2 * np.pi * rate * t))
    ph = 2 * np.pi * np.cumsum(f) / SR
    y = sum((1 / k) * np.sin(k * ph) * (1 if k < 6 else 0.5) for k in range(1, 12))
    return amp * y / 3 * np.minimum(1, np.minimum(t / 0.03, (dur - t) / 0.05))


def make_clip(path: Path) -> None:
    gap = np.zeros(int(0.15 * SR))
    # notes a little sharp or flat (35, 30, -28 cents), two in tune, one loud one
    parts = []
    for midi, off, amp in ((60, 0.35, 0.3), (62, -0.30, 0.3), (64, 0.0, 0.3), (65, 0.28, 0.3), (67, 0.02, 0.5), (69, 0.0, 0.3), (71, 0.47, 0.3)):
        parts += [sung(midi + off, 0.7, amp), gap]
    sf.write(str(path), np.concatenate(parts), SR, subtype="FLOAT")


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@unittest.skipUnless(HAVE_PW, "Playwright is not installed")
class TuneAlignBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_api_fuzz_and_auth_v170 import AppServer
        cls.srv = AppServer()
        cls.pw = sync_playwright().start()
        cls.browser = None
        for how in ({"args": ["--autoplay-policy=no-user-gesture-required"]},
                    {"channel": "chrome", "args": ["--autoplay-policy=no-user-gesture-required"]}):
            try:
                cls.browser = cls.pw.chromium.launch(headless=True, **how)
                break
            except Exception:
                pass
        if cls.browser is None:
            cls.pw.stop()
            cls.srv.close()
            raise unittest.SkipTest("no Chromium could start")
        cls.wav = cls.srv.root / "user" / "Lead Vocal.wav"
        make_clip(cls.wav)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
            cls.pw.stop()
        finally:
            cls.srv.close()

    def open_app(self, w, h, theme):
        ctx = self.browser.new_context(viewport={"width": w, "height": h})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        events = []
        page.on("pageerror", lambda e: events.append(f"page error: {str(e)[:300]}"))
        page.on("console", lambda m: m.type == "error" and events.append(f"console.error: {m.text[:300]}"))
        page.on("response", lambda r: r.status >= 500 and events.append(f"HTTP {r.status}: {r.url[-100:]}"))
        page.add_init_script(INIT)
        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => window.HX && HX.setView && document.getElementById('app')", timeout=30000)
        page.wait_for_timeout(1500)
        page.locator("#noEngine button", has_text="demo song").first.click()
        page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)
        page.wait_for_timeout(800)
        page.evaluate(SET_THEME_JS, theme)
        return page, events

    def shot(self, page, name):
        if SHOTS:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(Path(SHOTS) / name))

    def test_editor_both_themes_and_sizes(self):
        problems = []
        for (w, h) in ((1440, 900), (1280, 800)):
            for theme in ("dark", "light"):
                where = f"{theme} {w}x{h}"
                page, events = self.open_app(w, h, theme)
                page.evaluate("(p) => HX.tuneAlign.openFile({ id: 'c1', name: 'Lead Vocal', path: p, start: 0, offs: 0, kind: 'audio' })", str(self.wav))
                page.wait_for_selector("#taPanel .ta-note", timeout=120000)
                notes = page.locator("#taPanel .ta-note")
                self.assertGreaterEqual(notes.count(), 5, where)
                # panel sits inside the window and the header controls do not overlap
                boxes = page.evaluate("""() => {
                  const p = document.getElementById('taPanel').getBoundingClientRect();
                  const kids = Array.from(document.querySelectorAll('#taPanel .ta-head > *')).filter(e => e.offsetParent && !e.classList.contains('ta-sp'))
                    .map(e => { const r = e.getBoundingClientRect(); return { n: (e.id || e.className || e.tagName), x: r.left, y: r.top, r: r.right, b: r.bottom }; });
                  return { p: { l: p.left, r: p.right, t: p.top, b: p.bottom, vw: innerWidth, vh: innerHeight }, kids };
                }""")
                p = boxes["p"]
                if p["l"] < -1 or p["r"] > p["vw"] + 1 or p["b"] > p["vh"] + 1:
                    problems.append(f"{where}: panel outside the window {p}")
                k = boxes["kids"]
                for i in range(len(k)):
                    for j in range(i + 1, len(k)):
                        a, b = k[i], k[j]
                        if a["x"] < b["r"] - 1 and b["x"] < a["r"] - 1 and a["y"] < b["b"] - 1 and b["y"] < a["b"] - 1:
                            problems.append(f"{where}: header controls overlap: {a['n']} / {b['n']}")
                # click a real note; the inspector names it
                notes.nth(1).click()
                title = page.locator("#taPanel .ta-ins-title").inner_text()
                self.assertRegex(title, r"[A-G]", where)
                # all limits shown and respected by the sliders
                self.assertIn("25 cents", page.locator("#taPanel .ta-limits").inner_text())
                sl = page.locator("#taPanel .ta-side input[type=range]").first
                if sl.count():
                    self.assertEqual(sl.get_attribute("max"), "25")
                    self.assertEqual(sl.get_attribute("min"), "-25")
                # a far-off note is a decision: red "!" note, a callout, a gentle nudge on request, nothing moved before
                flag = page.locator("#taPanel .ta-n-flag").first
                flag.click()
                self.assertIn("Far off", page.locator("#taPanel .ta-callout.flag").inner_text())
                s0 = page.locator("#taPanel .ta-summary .ta-sum-main").inner_text()
                nud = page.locator("#taPanel .ta-side button[data-target]")
                self.assertEqual(nud.count(), 2, where + ": a far-off note offers both neighbours")
                self.assertIn("partway", nud.nth(0).inner_text())
                sl = page.locator("#taPanel .ta-side input[type=range]").first
                self.assertEqual(sl.get_attribute("max"), "25", where + ": slider shown for a far-off note")
                nud.nth(0).click()
                low = float(page.locator("#taPanel .ta-side input[type=range]").first.input_value())
                # focus stays inside the inspector after the redraw
                self.assertTrue(page.evaluate("() => !!document.activeElement.closest('.ta-side')"), where + ": focus lost")
                nud.nth(1).click()
                up = float(page.locator("#taPanel .ta-side input[type=range]").first.input_value())
                self.assertTrue(low < 0 < up and abs(low) <= 25 and abs(up) <= 25, f"{where}: lower {low}, upper {up}")
                page.locator("#taPanel .ta-head button", has_text="Undo").click()
                page.locator("#taPanel .ta-head button", has_text="Undo").click()
                self.assertEqual(page.locator("#taPanel .ta-summary .ta-sum-main").inner_text(), s0, where)
                txt = page.locator("#taPanel .ta-side").inner_text()
                self.assertNotRegex(txt, r"\b1 cents\b|\b0 cents (flat|sharp)", where)
                notes.nth(1).click()
                # leave as sung, then undo (the editor's own undo)
                before = page.locator("#taPanel .ta-summary .ta-sum-main").inner_text()
                page.locator("#taPanel .ta-side button", has_text="Leave as sung").click()
                after = page.locator("#taPanel .ta-summary .ta-sum-main").inner_text()
                self.assertNotEqual(before, after, where)
                page.locator("#taPanel .ta-head button", has_text="Undo").click()
                self.assertEqual(page.locator("#taPanel .ta-summary .ta-sum-main").inner_text(), before, where)
                # mode + options + keyboard
                page.locator("#taPanel [data-mode=gentle]").click()
                page.locator("#taPanel .ta-head button", has_text="Undo").click()
                self.assertEqual(page.get_attribute("#taPanel [data-mode=natural]", "aria-pressed"), "true", where + ": Undo did not bring the mode back")
                self.assertTrue(page.locator("#taMix").is_disabled(), where + ": Play with mix needs the engine")
                self.assertIn("engine", page.get_attribute("#taMix", "data-info"))
                page.locator("#taFixLevel").uncheck()
                page.locator("#taFixLevel").check()
                page.keyboard.press("ArrowRight")
                # play the tuned version, then the original
                page.locator("#taFormants").uncheck()
                posted = []
                page.on("request", lambda r: "tune-align/preview" in r.url and posted.append(r.post_data or ""))
                page.locator("#taPlay").click()
                page.wait_for_function("() => document.getElementById('taPlay').textContent.includes('Stop')", timeout=120000)
                self.assertTrue(any('"keep_formants": false' in b or '"keep_formants":false' in b for b in posted), where + ": preview ignored Keep voice character")
                page.locator("#taFormants").check()
                page.wait_for_timeout(900)
                x0 = page.evaluate("() => +(document.querySelector('#taPanel .ta-play').getAttribute('transform') || 'translate(0 0)').match(/translate\\(([\\d.]+)/)[1]")
                page.locator("#taPanel [data-ab=original]").click()
                page.wait_for_function("() => document.getElementById('taPlay').textContent.includes('Stop')", timeout=120000)
                page.wait_for_timeout(300)
                x1 = page.evaluate("() => +(document.querySelector('#taPanel .ta-play').getAttribute('transform') || 'translate(0 0)').match(/translate\\(([\\d.]+)/)[1]")
                self.assertGreaterEqual(x1, x0 - 4, f"{where}: Original/Tuned switch jumped back ({x0} -> {x1})")
                page.locator("#taPlay").click()
                self.assertIn("Play", page.locator("#taPlay").inner_text())
                page.locator("#taPanel [data-ab=tuned]").click()
                page.wait_for_timeout(200)
                if theme == "dark" and w == 1440:
                    page.locator("#taPanel .ta-n-flag").first.click()
                    self.shot(page, "tune-align-dark.png")
                if theme == "light" and w == 1440:
                    self.shot(page, "tune-align-light.png")
                problems += [f"{where}: {e}" for e in events]
                events.clear()
                # Escape closes
                page.keyboard.press("Escape")
                page.wait_for_function("() => document.getElementById('taPanel').hidden", timeout=3000)
        self.assertEqual(problems, [], "\n".join(problems[:40]))

    def test_apply_writes_a_new_file_and_never_touches_the_original(self):
        page, events = self.open_app(1440, 900, "dark")
        before = sha(self.wav)
        page.evaluate("(p) => HX.tuneAlign.openFile({ id: 'c1', name: 'Lead Vocal', path: p, start: 0, offs: 0, kind: 'audio' })", str(self.wav))
        page.wait_for_selector("#taPanel .ta-note", timeout=120000)
        self.assertTrue(page.locator("#taApply").is_enabled())
        page.locator("#taApply").click()
        page.wait_for_function("() => /Tuned copy/.test(document.querySelector('#taPanel .ta-status').textContent)", timeout=180000)
        out = self.wav.with_name("Lead Vocal (tuned).wav")
        self.assertTrue(out.is_file())
        self.assertEqual(sha(self.wav), before, "the original file changed")
        first = sha(out)
        page.evaluate("(p) => HX.tuneAlign.openFile({ id: 'c1', name: 'Lead Vocal (tuned)', path: p, start: 0, offs: 0, kind: 'audio' })", str(out))
        page.wait_for_selector("#taPanel .ta-note", timeout=120000)
        page.locator("#taApply").click()
        page.wait_for_function("() => /Tuned copy/.test(document.querySelector('#taPanel .ta-status').textContent)", timeout=180000)
        self.assertEqual(sha(out), first, "re-tuning overwrote the earlier tuned file")
        self.assertTrue(self.wav.with_name("Lead Vocal (tuned 2).wav").is_file())
        self.assertNotEqual(sha(out), before)
        self.assertEqual(events, [])

    def test_closing_mid_render_and_rapid_switching_are_quiet(self):
        page, events = self.open_app(1440, 900, "dark")
        page.evaluate("(p) => HX.tuneAlign.openFile({ id: 'c1', name: 'Lead Vocal', path: p, start: 0, offs: 0, kind: 'audio' })", str(self.wav))
        page.wait_for_selector("#taPanel .ta-note", timeout=120000)
        page.locator("#taPlay").click()
        page.keyboard.press("Escape")                        # close while the preview is still rendering
        page.wait_for_function("() => document.getElementById('taPanel').hidden", timeout=3000)
        page.wait_for_timeout(2500)
        self.assertEqual(page.evaluate("() => HX.tuneAlign.isOpen()"), False)
        page.evaluate("(p) => HX.tuneAlign.openFile({ id: 'c1', name: 'Lead Vocal', path: p, start: 0, offs: 0, kind: 'audio' })", str(self.wav))
        page.wait_for_selector("#taPanel .ta-note", timeout=120000)
        page.locator("#taPlay").click()
        for _ in range(4):                                   # A/B as fast as a person can click
            page.locator("#taPanel [data-ab=original]").click()
            page.locator("#taPanel [data-ab=tuned]").click()
        page.wait_for_function("() => document.getElementById('taPlay').textContent.includes('Stop')", timeout=120000)
        page.wait_for_timeout(500)
        self.assertEqual(events, [])

    def test_preview_route_serves_only_preview_files(self):
        import urllib.error
        import urllib.request
        for f in (str(self.wav), "/etc/passwd", "../../etc/passwd"):
            req = urllib.request.Request(self.srv.base + "/api/daw/tune-align/audio?f=" + urllib.request.quote(f),
                                         headers={"X-Hypnomix": self.srv.token})
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(req, timeout=20)
            self.assertIn(cm.exception.code, (403, 404))


if __name__ == "__main__":
    unittest.main()
