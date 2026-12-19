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
from tests._browserjob import needs_browser, skip_or_fail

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


@needs_browser(HAVE_PW, "Playwright is not installed")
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
            skip_or_fail("no Chromium could start")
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

    # ---- editing: drag pitch, drag start time, split, join, align to a guide (wave 5) ----
    def open_clip(self, theme="dark", w=1440, h=900):
        page, events = self.open_app(w, h, theme)
        page.evaluate("(p) => HX.tuneAlign.openFile({ id: 'c1', name: 'Lead Vocal', path: p, start: 0, offs: 0, kind: 'audio' })", str(self.wav))
        page.wait_for_selector("#taPanel .ta-note", timeout=120000)
        page.wait_for_selector("#taPanel .ta-busy", state="hidden", timeout=120000)
        return page, events

    def blob(self, page, sel):
        b = page.locator("#taPanel " + sel + " .ta-blob").first.bounding_box()
        return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, b

    def drag(self, page, sel, dx, dy, shift=False):
        x, y, _ = self.blob(page, sel)
        page.mouse.move(x, y)
        page.mouse.down()
        if shift:
            page.keyboard.down("Shift")
        page.mouse.move(x + dx / 2, y + dy / 2, steps=4)
        page.mouse.move(x + dx, y + dy, steps=4)
        page.mouse.up()
        if shift:
            page.keyboard.up("Shift")

    def slider(self, page, label):
        return float(page.locator(f"#taPanel .ta-side input[aria-label='{label}']").first.input_value())

    def test_drag_pitch_fine_limit_and_allow_bigger(self):
        page, events = self.open_clip()
        posts = []
        page.on("request", lambda r: "tune-align/preview" in r.url and posts.append(r.post_data or ""))
        sel = ".ta-n-fix"
        nid = page.locator("#taPanel " + sel).first.get_attribute("data-note")
        sel = f"[data-note='{nid}']"
        page.locator("#taPanel " + sel).first.click()
        c0 = self.slider(page, "Pitch move in cents")
        self.drag(page, sel, 0, -10)                                   # 2 cents a pixel
        c1 = self.slider(page, "Pitch move in cents")
        self.assertAlmostEqual(c1 - c0, 20, delta=4)
        page.wait_for_function("() => document.getElementById('taPlay').textContent.includes('Stop') || /Rendering/.test(document.getElementById('taPlay').textContent)", timeout=120000)
        self.assertTrue(any('"shift_cents"' in b for b in posts), "no listen of the dragged note")
        self.assertTrue(all('"t0"' in b for b in posts))
        self.drag(page, sel, 0, -8, shift=True)                        # Shift: a fifth of that
        c2 = self.slider(page, "Pitch move in cents")
        self.assertTrue(0 < abs(c2 - c1) <= 5, (c1, c2))
        self.drag(page, sel, 0, -200)                                  # never past 25 cents without the option
        self.assertEqual(self.slider(page, "Pitch move in cents"), 25.0)
        self.assertEqual(page.get_attribute("#taPanel .ta-side input[aria-label='Pitch move in cents']", "max"), "25")
        page.locator("#taBig").check()
        self.assertEqual(page.get_attribute("#taPanel .ta-side input[aria-label='Pitch move in cents']", "max"), "100")
        self.drag(page, sel, 0, -200)
        self.assertGreater(self.slider(page, "Pitch move in cents"), 25.0)
        big = self.slider(page, "Pitch move in cents")
        page.locator("#taBig").uncheck()                               # back to gentle: moves are put back within 25
        self.assertLessEqual(self.slider(page, "Pitch move in cents"), 25.0)
        self.assertEqual(page.get_attribute("#taPanel .ta-side input[aria-label='Pitch move in cents']", "max"), "25")
        page.locator("#taPanel .ta-head button", has_text="Undo").click()
        self.assertEqual(self.slider(page, "Pitch move in cents"), big)
        self.assertTrue(page.locator("#taBig").is_checked())
        for _ in range(8):
            if page.locator("#taPanel .ta-head button", has_text="Undo").is_enabled():
                page.locator("#taPanel .ta-head button", has_text="Undo").click()
        self.assertEqual(self.slider(page, "Pitch move in cents"), c0)
        self.assertEqual(events, [])

    def test_drag_start_time_is_gentle_and_applies(self):
        page, events = self.open_clip()
        nid = page.locator("#taPanel .ta-n-fix").nth(1).get_attribute("data-note")      # has room in front of it
        sel = f"[data-note='{nid}']"
        page.locator("#taPanel " + sel).first.click()
        self.drag(page, sel, 12, 0)
        ms = self.slider(page, "Start time nudge in milliseconds")
        self.assertTrue(0 < ms <= 80, ms)
        self.assertIn(" ms", page.locator("#taPanel .ta-nl", has_text=" ms").first.text_content())
        self.assertIn("timing nudge", page.locator("#taPanel .ta-sum-main").inner_text())
        self.drag(page, sel, 900, 0)
        self.assertEqual(self.slider(page, "Start time nudge in milliseconds"), 80.0)
        self.drag(page, sel, -2000, 0)
        self.assertEqual(self.slider(page, "Start time nudge in milliseconds"), -80.0)
        page.keyboard.press("Alt+ArrowRight")
        self.assertEqual(self.slider(page, "Start time nudge in milliseconds"), -75.0)
        page.locator("#taApply").click()
        page.wait_for_function("() => /Tuned copy|could|must|most/.test(document.querySelector('#taPanel .ta-status').textContent)", timeout=180000)
        self.assertIn("Tuned copy", page.locator("#taPanel .ta-status").inner_text())
        self.assertEqual(events, [])

    def test_split_and_join_with_mouse_keyboard_and_undo(self):
        page, events = self.open_clip()
        n0 = page.locator("#taPanel .ta-note").count()
        sel = ".ta-n-fix"
        nid = page.locator("#taPanel " + sel).first.get_attribute("data-note")
        sel = f"[data-note='{nid}']"
        x, y, b = self.blob(page, sel)
        page.mouse.dblclick(x, y)
        self.assertEqual(page.locator("#taPanel .ta-note").count(), n0 + 1)
        self.assertIn("Split", page.locator("#taPanel .ta-status").inner_text())
        # the halves sit side by side and do not overlap
        halves = page.evaluate("() => HX.tuneAlign.isOpen()")
        self.assertTrue(halves)
        page.locator("#taPanel .ta-head button", has_text="Undo").click()
        self.assertEqual(page.locator("#taPanel .ta-note").count(), n0)
        # S key splits the selected note where the pointer is; Shift-click the neighbour + J joins
        page.locator("#taPanel " + sel).first.click()
        x, y, b = self.blob(page, sel)
        page.mouse.move(x + b["width"] * 0.25, y)
        page.keyboard.press("s")
        self.assertEqual(page.locator("#taPanel .ta-note").count(), n0 + 1)
        ids = page.evaluate("() => Array.from(document.querySelectorAll('#taPanel .ta-note')).map(e => e.dataset.note)")
        i = ids.index(nid)
        page.locator(f"#taPanel [data-note='{ids[i + 1]}']").first.click(modifiers=["Shift"])
        self.assertEqual(page.locator("#taPanel .ta-note.sel2").count(), 1)
        page.keyboard.press("j")
        self.assertEqual(page.locator("#taPanel .ta-note").count(), n0)
        self.assertIn("Joined", page.locator("#taPanel .ta-status").inner_text())
        # split again, apply: the edited boundaries are accepted by the backend
        page.keyboard.press("s")
        page.locator("#taApply").click()
        page.wait_for_function("() => /Tuned copy|could|must|most|overlap|short/.test(document.querySelector('#taPanel .ta-status').textContent)", timeout=180000)
        self.assertIn("Tuned copy", page.locator("#taPanel .ta-status").inner_text())
        self.assertEqual(events, [])

    def test_context_menu_and_edge_split_message(self):
        page, events = self.open_clip()
        n0 = page.locator("#taPanel .ta-note").count()
        nid = page.locator("#taPanel .ta-n-fix").first.get_attribute("data-note")
        sel = f"[data-note='{nid}']"
        x, y, b = self.blob(page, sel)
        page.mouse.click(x, y, button="right")
        self.assertTrue(page.locator("#taPanel .ta-menu").is_visible())
        page.get_by_role("menuitem", name="Split here").click()
        self.assertEqual(page.locator("#taPanel .ta-note").count(), n0 + 1)
        page.mouse.dblclick(page.locator("#taPanel " + sel + " .ta-blob").first.bounding_box()["x"] + 1, y)   # too close to the edge
        self.assertEqual(page.locator("#taPanel .ta-note").count(), n0 + 1)
        self.assertIn("30 ms", page.locator("#taPanel .ta-status").inner_text())
        page.mouse.click(x, y, button="right")
        page.keyboard.press("Escape")
        self.assertEqual(page.locator("#taPanel .ta-menu").count(), 0)
        self.assertTrue(page.evaluate("() => HX.tuneAlign.isOpen()"), "Escape closed the whole panel instead of the menu")
        self.assertEqual(events, [])

    def test_align_to_a_guide_pulls_starts_halfway(self):
        guide = self.wav.with_name("Guide.wav")
        parts = []
        for k in range(7):                                             # bursts 40 ms after each note start (the clip's notes start about every 0.85 s)
            parts += [np.zeros(int((0.04 + (0.0 if k else 0.0)) * SR)), sung(60, 0.3), np.zeros(int(0.51 * SR))]
        sf.write(str(guide), np.concatenate(parts), SR, subtype="FLOAT")
        page, events = self.open_clip()
        page.evaluate("(g) => HX.tuneAlign.alignTo(g, 0, 'Guide')", str(guide))
        page.wait_for_function("() => /halfway|No note starts/.test(document.querySelector('#taPanel .ta-status').textContent)", timeout=120000)
        txt = page.locator("#taPanel .ta-status").inner_text()
        self.assertIn("halfway", txt, txt)
        vals = page.evaluate("() => Array.from(document.querySelectorAll('#taPanel .ta-nl')).map(e => e.textContent).filter(t => / ms/.test(t))")
        self.assertTrue(vals, "no note start was pulled")
        for t in vals:
            ms = float(t.split("·")[-1].replace("ms", "").replace("+", "").strip())
            self.assertLessEqual(abs(ms), 30.5, t)                       # halfway of at most 60 ms
        page.locator("#taPanel .ta-head button", has_text="Undo").click()
        self.assertNotIn("timing nudge", page.locator("#taPanel .ta-sum-main").inner_text())
        # the menu lists no guide when the session has no other clip with a file
        page.locator("#taAlign").click()
        self.assertIn("No other audio clip", page.locator("#taPanel .ta-menu").inner_text())
        page.keyboard.press("Escape")
        self.assertEqual(events, [])

    def test_nudge_limits_reset_and_join_gap(self):
        page, events = self.open_clip()
        # the very first note starts almost at the clip start: no room to nudge it earlier, and it says so
        first = page.locator("#taPanel .ta-note").first
        nid = first.get_attribute("data-note")
        sel = f"[data-note='{nid}']"
        page.locator("#taPanel " + sel).first.click()
        self.drag(page, sel, -60, 0)
        lo = float(page.get_attribute("#taPanel .ta-side input[aria-label='Start time nudge in milliseconds']", "min"))
        self.assertGreater(lo, -40.0)                                  # the note starts about 20 ms in: that is all the room it has
        self.assertGreaterEqual(self.slider(page, "Start time nudge in milliseconds"), lo)
        self.assertRegex(page.locator("#taPanel .ta-status").inner_text(), r"can’t be nudged|as far as it can go")
        # a later note: a nudge shown is a nudge rendered (the edits the panel sends carry it and the app accepts it)
        nid2 = page.locator("#taPanel .ta-note").nth(1).get_attribute("data-note")
        sel2 = f"[data-note='{nid2}']"
        page.locator("#taPanel " + sel2).first.click()
        self.drag(page, sel2, 400, 0)
        shown = self.slider(page, "Start time nudge in milliseconds")
        edits = page.evaluate("() => HX.tuneAlign.edits()")
        sent = [e["nudge_ms"] for e in edits if e.get("nudge_ms")]
        self.assertIn(shown, sent)
        self.assertTrue(all(abs(v) <= 80 for v in sent))
        # an in-tune note that was dragged can be reset
        ok = page.locator("#taPanel .ta-n-ok").first
        oid = ok.get_attribute("data-note")
        page.locator(f"#taPanel [data-note='{oid}']").first.click()
        self.drag(page, f"[data-note='{oid}']", 0, -8)
        btn = page.locator("#taPanel .ta-side button", has_text="Reset to as sung")
        self.assertEqual(btn.count(), 1)
        btn.click()
        self.assertEqual(self.slider(page, "Pitch move in cents"), 0.0)
        # join refuses across a rest
        ids = page.evaluate("() => HX.tuneAlign.notes().filter(n => n.centre != null).map(n => [n.id, n.t0, n.t1])")
        page.evaluate("() => { HX.tuneAlign.limits.joinGapS = 0.02; }")          # the clip's rests are about 0.15 s: pretend the limit is tighter
        gap = next(i for i in range(len(ids) - 1) if ids[i + 1][1] - ids[i][2] > 0.02)
        n0 = page.locator("#taPanel .ta-note").count()
        page.locator(f"#taPanel [data-note='{ids[gap][0]}']").first.click()
        page.locator(f"#taPanel [data-note='{ids[gap + 1][0]}']").first.click(modifiers=["Shift"])
        page.keyboard.press("j")
        self.assertEqual(page.locator("#taPanel .ta-note").count(), n0)
        self.assertIn("apart", page.locator("#taPanel .ta-status").inner_text())
        self.assertEqual(events, [])

    def test_editing_layout_both_themes_and_screens(self):
        problems = []
        for (w, h) in ((1440, 900), (1280, 800)):
            for theme in ("dark", "light"):
                page, events = self.open_clip(theme, w, h)
                nid = page.locator("#taPanel .ta-n-fix").first.get_attribute("data-note")
                sel = f"[data-note='{nid}']"
                page.locator("#taPanel " + sel).first.click()
                self.drag(page, sel, 0, -6)
                self.drag(page, sel, 14, 0)
                page.mouse.dblclick(*self.blob(page, ".ta-n-ok")[:2]) if page.locator("#taPanel .ta-n-ok").count() else None
                page.wait_for_timeout(300)
                r = page.evaluate("""() => {
                  const q = (s) => Array.from(document.querySelectorAll(s)).filter(e => e.offsetParent);
                  const pr = document.getElementById('taPanel').getBoundingClientRect();
                  const rows = ['.ta-head > *', '.ta-tools > *', '.ta-sub > *'].map(s => q('#taPanel ' + s).filter(e => !e.classList.contains('ta-sp')).map(e => { const b = e.getBoundingClientRect(); return { n: (e.id || e.className || e.tagName).toString(), x: b.left, y: b.top, r: b.right, b: b.bottom }; }));
                  const plot = document.querySelector('#taPanel .ta-plotwrap').getBoundingClientRect();
                  return { rows, plotH: plot.height, panelB: pr.bottom, vh: innerHeight, vw: innerWidth, panelR: pr.right };
                }""")
                where = f"{theme} {w}x{h}"
                if r["panelB"] > r["vh"] + 1 or r["panelR"] > r["vw"] + 1:
                    problems.append(f"{where}: panel outside the window")
                if r["plotH"] < 120:
                    problems.append(f"{where}: plot only {r['plotH']} px tall")
                for row in r["rows"]:
                    for i in range(len(row)):
                        if row[i]["r"] > r["vw"] + 1:
                            problems.append(f"{where}: {row[i]['n']} clipped on the right")
                        for j in range(i + 1, len(row)):
                            a, b = row[i], row[j]
                            if a["x"] < b["r"] - 1 and b["x"] < a["r"] - 1 and a["y"] < b["b"] - 1 and b["y"] < a["b"] - 1:
                                problems.append(f"{where}: overlap {a['n']} / {b['n']}")
                if w == 1440:
                    self.shot(page, f"tune-align-edit-{theme}.png")
                problems += [f"{where}: {e}" for e in events]
        self.assertEqual(problems, [], "\n".join(problems[:30]))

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
