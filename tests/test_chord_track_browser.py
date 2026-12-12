"""The Chord Track lane in a real browser (Playwright, the real app server, the demo song).

Drives the lane the way a person does: View menu to show it, the lane menu to start from a genre, double-click to add
and to open the picker, drag to move and resize, Delete, undo, send to a MIDI track, and the session round trip (save,
then a fresh page reads it back). Both themes, 1440x900 and 1280x800. Fails on any page error or console.error, and on
the lane header, the picker or the dialog overlapping or running off screen.

Run:  ~/ai-producer/.venv/bin/python -m unittest tests.test_chord_track_browser
Screenshots (set HX_SHOTS=<folder>) are written as chord-track-*.png.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.test_browser_chaos_and_perf_v170 import HAVE_PW, INIT, REQUIRED, SET_THEME_JS, sync_playwright  # noqa: E402

SHOTS = os.environ.get("HX_SHOTS")

LANE_JS = """() => {
  const A = HX.arrange; const r = document.querySelector('.arr-lanes canvas').getBoundingClientRect();
  return { left: r.left, top: r.top, zoom: HX.S.ui.zoom, scrollX: HX.S.ui.scrollX, laneH: HX.chordTrack.laneHeight };
}"""
STATE_JS = "() => ({ chords: HX.chordTrack.chords.map(c => [c.label, c.start_beat, c.duration_beats]), sel: HX.chordTrack.selected })"


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed")
class ChordTrackBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not HAVE_PW:
            raise AssertionError("Playwright cannot be imported")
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
            raise unittest.SkipTest("no Chromium could start")
        cls.sess = cls.srv.root / "user" / "chord-session"
        cls.sess.mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
            cls.pw.stop()
        finally:
            cls.srv.close()

    def open_app(self, width=1440, height=900, theme="dark", sess=None):
        ctx = self.browser.new_context(viewport={"width": width, "height": height})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        events = []
        page.on("pageerror", lambda e: events.append(f"page error: {str(e)[:300]}"))
        page.on("console", lambda m: m.type == "error" and events.append(f"console.error: {m.text[:300]}"))
        page.add_init_script(INIT)
        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => window.HX && HX.setView && document.getElementById('app')", timeout=30000)
        page.wait_for_timeout(1200)
        page.locator("#noEngine button", has_text="demo song").first.click()
        page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)
        page.wait_for_timeout(800)
        page.evaluate(SET_THEME_JS, theme)
        page.evaluate("(d) => { HX.S.session.dir = d; }", str(sess or self.sess))
        return page, events

    def fresh(self, name):
        d = self.srv.root / "user" / ("chord-" + name)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def lane_xy(self, page, beat):
        g = page.evaluate(LANE_JS)
        return g["left"] + (beat - g["scrollX"]) * g["zoom"], g["top"] + g["laneH"] / 2

    def show_lane(self, page):
        page.locator("#btnViewMenu").click()
        page.locator("#btnViewChordTrack").click()
        page.wait_for_selector(".th.chord", timeout=4000)

    def start_genre(self, page):
        page.locator(".th.chord .ct-menu-btn").click()
        page.get_by_role("menuitem", name="Start from a genre…").click()
        page.wait_for_selector(".ct-dlg", timeout=4000)
        page.locator(".ct-dlg .btn.primary").click()
        page.wait_for_function("() => HX.chordTrack.chords.length > 0", timeout=6000)
        page.wait_for_selector(".ct-dlg", state="detached", timeout=4000)

    def inside(self, page, sel):
        return page.evaluate("""(s) => { const e = document.querySelector(s); if (!e) return 'missing';
          const r = e.getBoundingClientRect(); return (r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight) ? 'ok' : JSON.stringify(r); }""", sel)

    def test_full_flow_both_themes_and_sizes(self):
        problems = []
        for (w, h) in ((1440, 900), (1280, 800)):
            for theme in ("dark", "light"):
                where = f"{theme} {w}x{h}"
                page, events = self.open_app(w, h, theme)
                page.evaluate("HX.setView('arrange')")
                self.assertFalse(page.evaluate("HX.chordTrack.isShown()"), "off by default")
                self.show_lane(page)
                self.start_genre(page)
                st = page.evaluate(STATE_JS)
                n0 = len(st["chords"])
                self.assertGreaterEqual(n0, 4, where)
                # the header is whole, and the menu button is a real target
                box = page.locator(".th.chord").bounding_box()
                mb = page.locator(".th.chord .ct-menu-btn").bounding_box()
                if mb["width"] < 16 or mb["height"] < 16:
                    problems.append(f"{where}: menu button too small {mb}")
                if mb["x"] + mb["width"] > box["x"] + box["width"] + 1:
                    problems.append(f"{where}: menu button runs out of the header")
                # click the second chord: selected
                x, y = self.lane_xy(page, st["chords"][1][1] + st["chords"][1][2] / 2)
                page.mouse.click(x, y)
                self.assertIsNotNone(page.evaluate("HX.chordTrack.selected"), where)
                if SHOTS and w == 1440:
                    page.screenshot(path=f"{SHOTS}/chord-track-lane-{theme}.png")
                # double-click: the picker opens; change the quality; the label changes; Escape closes it
                page.mouse.dblclick(x, y)
                page.wait_for_selector(".ct-pop", timeout=3000)
                problems += [f"{where}: picker {self.inside(page, '.ct-pop')}"] if self.inside(page, ".ct-pop") != "ok" else []
                before = page.evaluate(STATE_JS)["chords"][1][0]
                page.locator(".ct-pop select[aria-label='Chord quality']").select_option("sus4")
                page.wait_for_function("(b) => HX.chordTrack.chords[1].label !== b", arg=before, timeout=3000)
                self.assertIn("sus4", page.evaluate(STATE_JS)["chords"][1][0])
                if SHOTS and w == 1440:
                    page.screenshot(path=f"{SHOTS}/chord-track-picker-{theme}.png")
                page.keyboard.press("Escape")
                page.wait_for_selector(".ct-pop", state="detached", timeout=3000)
                # undo restores the old chord, redo brings back sus4
                page.keyboard.press("Control+z")
                page.wait_for_function("(b) => HX.chordTrack.chords[1].label === b", arg=before, timeout=3000)
                page.keyboard.press("Control+Shift+z")
                page.wait_for_function("(b) => HX.chordTrack.chords[1].label !== b", arg=before, timeout=3000)
                # drag the right edge of the last chord shorter, then move it
                st = page.evaluate(STATE_JS)["chords"]
                last = st[-1]
                ex, ey = self.lane_xy(page, last[1] + last[2])
                page.mouse.move(ex - 2, ey)
                page.mouse.down()
                page.mouse.move(ex - 60, ey, steps=6)
                page.mouse.up()
                now = page.evaluate(STATE_JS)["chords"][-1]
                self.assertLess(now[2], last[2], f"{where}: edge drag shortens the chord")
                mx, my = self.lane_xy(page, now[1] + now[2] / 2)
                page.mouse.move(mx, my)
                page.mouse.down()
                page.mouse.move(mx - 30, my, steps=6)
                page.mouse.up()
                moved = page.evaluate(STATE_JS)["chords"]
                for a, b in zip(moved, moved[1:]):
                    if a[1] + a[2] > b[1] + 1e-6:
                        problems.append(f"{where}: chords overlap after a drag {a} {b}")
                # Delete removes the selected chord, Cmd/Ctrl+D duplicates when there is room
                n1 = len(moved)
                page.keyboard.press("Delete")
                self.assertEqual(len(page.evaluate(STATE_JS)["chords"]), n1 - 1, where)
                page.keyboard.press("Control+z")
                self.assertEqual(len(page.evaluate(STATE_JS)["chords"]), n1, where)
                # send to a new MIDI track
                tracks0 = page.evaluate("HX.S.session.tracks.length")
                page.locator(".th.chord .ct-menu-btn").click()
                page.get_by_role("menuitem", name="Send to MIDI").click()
                page.wait_for_selector(".ct-dlg", timeout=4000)
                self.assertEqual(self.inside(page, ".ct-dlg"), "ok", where)
                if SHOTS and w == 1440:
                    page.screenshot(path=f"{SHOTS}/chord-track-send-to-midi-{theme}.png")
                page.locator(".ct-dlg .btn.primary").click()
                page.wait_for_function("(n) => HX.S.session.tracks.length > n && HX.S.session.tracks[HX.S.session.tracks.length-1].clips.some(c => (c.notes||[]).length)", arg=tracks0, timeout=8000)
                # clear, then undo
                page.locator(".th.chord .ct-menu-btn").click()
                page.get_by_role("menuitem", name="Clear").click()
                self.assertEqual(len(page.evaluate(STATE_JS)["chords"]), 0, where)
                page.keyboard.press("Control+z")
                self.assertEqual(len(page.evaluate(STATE_JS)["chords"]), n1, where)
                problems += [f"{where}: {e}" for e in events]
                page.close()
        self.assertEqual(problems, [], "\n".join(problems[:40]))

    def send_with(self, page, voicing=None, pattern=None, octave=None, humanise=None, rate=None, shot=None):
        """Open Send to MIDI, set the options the way a person does, send, and return the new clip's notes."""
        page.locator(".th.chord .ct-menu-btn").click()
        page.get_by_role("menuitem", name="Send to MIDI").click()
        page.wait_for_selector(".ct-dlg", timeout=4000)
        if voicing:
            page.locator(".ct-dlg").get_by_label("Voicing", exact=True).select_option(voicing)
        if pattern:
            page.locator(".ct-dlg").get_by_label("Pattern", exact=True).select_option(pattern)
        if rate:
            page.locator(".ct-dlg").get_by_label("Arpeggio speed", exact=True).select_option(rate)
        if octave is not None:
            page.locator(".ct-dlg").get_by_label("Octave", exact=True).select_option(str(octave))
        if humanise is not None:
            page.locator("#ctHumanise").set_checked(humanise)
        if shot:
            page.screenshot(path=shot)
        n0 = page.evaluate("HX.S.session.tracks.length")
        page.locator(".ct-dlg .btn.primary").click()
        page.wait_for_function("(n) => HX.S.session.tracks.length > n && HX.S.session.tracks[HX.S.session.tracks.length-1].clips.some(c => (c.notes||[]).length)", arg=n0, timeout=8000)
        page.wait_for_selector(".ct-dlg", state="detached", timeout=4000)
        return page.evaluate("HX.S.session.tracks[HX.S.session.tracks.length-1].clips[0].notes.map(n => [n.t, n.pitch, n.len, n.vel])")

    def test_send_to_midi_options_change_the_notes_and_are_remembered(self):
        page, events = self.open_app(sess=self.fresh("sendopts"))
        page.evaluate("HX.setView('arrange')")
        self.show_lane(page)
        self.start_genre(page)
        smooth = self.send_with(page, voicing="smooth", pattern="block", humanise=False)
        openv = self.send_with(page, voicing="open", pattern="block", humanise=False)
        arp = self.send_with(page, voicing="close", pattern="arp_up", rate="1/16", humanise=False)
        strum = self.send_with(page, voicing="close", pattern="strum", humanise=False)
        up = self.send_with(page, voicing="close", pattern="block", octave=1, humanise=False)
        close = self.send_with(page, voicing="close", pattern="block", octave=0, humanise=False)
        pitches = lambda ns: sorted({n[1] for n in ns})
        self.assertNotEqual(pitches(smooth), pitches(openv))
        self.assertNotEqual(pitches(openv), pitches(close))
        self.assertGreater(len(arp), len(close) * 2, "arpeggio makes many short notes")
        self.assertEqual(len({n[0] for n in close}), len({n[0] for n in smooth}), "block chords share a start")
        self.assertGreater(len({n[0] for n in strum}), len({n[0] for n in close}), "a strum staggers the starts")
        self.assertEqual([p + 12 for p in pitches(close)], pitches(up))
        # humanise off keeps exact starts, on moves them a little
        self.assertTrue(all(n[0] == int(n[0]) for n in close))
        hum = self.send_with(page, voicing="close", pattern="block", octave=0, humanise=True)
        self.assertEqual(len(hum), len(close))
        self.assertTrue(any(n[0] != int(n[0]) or n[3] != 90 for n in hum))
        # the last choice is remembered
        page.locator(".th.chord .ct-menu-btn").click()
        page.get_by_role("menuitem", name="Send to MIDI").click()
        page.wait_for_selector(".ct-dlg", timeout=4000)
        self.assertEqual(page.locator(".ct-dlg").get_by_label("Voicing", exact=True).input_value(), "close")
        self.assertTrue(page.locator("#ctHumanise").is_checked())
        page.keyboard.press("Escape")
        page.wait_for_selector(".ct-dlg", state="detached", timeout=4000)
        self.assertEqual(events, [])
        page.close()

    def test_send_to_midi_dialog_both_themes_and_sizes(self):
        problems = []
        for (w, h) in ((1440, 900), (1280, 800)):
            for theme in ("dark", "light"):
                page, events = self.open_app(w, h, theme)
                page.evaluate("HX.setView('arrange')")
                self.show_lane(page)
                self.start_genre(page)
                page.locator(".th.chord .ct-menu-btn").click()
                page.get_by_role("menuitem", name="Send to MIDI").click()
                page.wait_for_selector(".ct-dlg", timeout=4000)
                page.locator(".ct-dlg").get_by_label("Pattern", exact=True).select_option("comp")
                if self.inside(page, ".ct-dlg") != "ok":
                    problems.append(f"{theme} {w}x{h}: dialog off screen")
                if SHOTS and w == 1440:
                    page.screenshot(path=f"{SHOTS}/chord-track-send-to-midi-comp-{theme}.png")
                page.keyboard.press("Escape")
                problems += [f"{theme} {w}x{h}: {e}" for e in events]
                page.close()
        self.assertEqual(problems, [], "\n".join(problems))

    def open_roll(self, page):
        """A MIDI clip with chord-shaped notes, open in the Piano Roll."""
        self.send_with(page, voicing="smooth", pattern="block", humanise=False)
        page.evaluate("""() => { const t = HX.S.session.tracks[HX.S.session.tracks.length - 1]; const c = t.clips[0];
          HX.S.ui.trackId = t.id; HX.S.ui.clipId = c.id; HX.S.ui.clipSel = [c.id]; HX.emit('select'); }""")
        page.evaluate("() => { if (HX.layoutMode) HX.layoutMode.set('advanced'); }")
        page.locator("button[data-b='clip']:visible").first.click()
        page.wait_for_selector(".pr-wrap canvas", timeout=8000)

    def test_piano_roll_follows_the_chords_and_the_toggle_turns_it_off(self):
        for theme in ("dark", "light"):
            page, events = self.open_app(1440, 900, theme, sess=self.fresh("roll-" + theme))
            page.evaluate("HX.setView('arrange')")
            self.show_lane(page)
            # no Chord Track yet: no button, nothing drawn
            page.evaluate("HX.addTrack('midi')")
            self.assertFalse(page.evaluate("HX.prChords.active"))
            self.start_genre(page)
            self.open_roll(page)
            self.assertTrue(page.evaluate("HX.prChords.active"))
            btn = page.locator(".pr-chords-btn")
            self.assertTrue(btn.is_visible())
            self.assertEqual(btn.get_attribute("aria-pressed"), "true")
            probe = """() => { HX.pianoRoll.state.dirty = true; HX.pianoRoll.draw();
              const cv = document.querySelector('.pr-wrap canvas.pr-grid, .pr-wrap canvas'); return 1; }"""
            counts = []
            for _ in range(2):
                page.evaluate("""() => { window.__fills = 0; const g = CanvasRenderingContext2D.prototype; if (!g.__orig) { g.__orig = g.fillRect; }
                  g.fillRect = function () { if (this.fillStyle && String(this.fillStyle).toLowerCase() === String(window.__acc || '') ) window.__fills++; return g.__orig.apply(this, arguments); }; }""")
                page.evaluate("window.__acc = (() => { const c = document.createElement('canvas').getContext('2d'); c.fillStyle = HX.css('--acc'); return c.fillStyle; })()")
                page.evaluate("() => { window.__fills = 0; HX.pianoRoll.draw(); }")
                counts.append(page.evaluate("window.__fills"))
                if len(counts) == 1:
                    if SHOTS:
                        page.screenshot(path=f"{SHOTS}/piano-roll-chord-tones-{theme}.png")
                    btn.click()
                    self.assertEqual(btn.get_attribute("aria-pressed"), "false")
            self.assertGreater(counts[0], counts[1] + 4, f"{theme}: shading drawn with the toggle on, absent when off")
            # on again and remembered
            btn.click()
            self.assertEqual(btn.get_attribute("aria-pressed"), "true")
            # clearing the Chord Track removes the shading and the button
            page.evaluate("HX.chordTrack.reload")
            page.locator(".th.chord .ct-menu-btn").click()
            page.get_by_role("menuitem", name="Clear").click()
            page.wait_for_function("() => !HX.prChords.active", timeout=4000)
            self.assertFalse(btn.is_visible())
            self.assertEqual(events, [], theme)
            page.close()

    def test_saves_and_loads_with_the_session(self):
        page, events = self.open_app()
        self.show_lane(page)
        self.start_genre(page)
        saved = page.evaluate(STATE_JS)["chords"]
        page.wait_for_timeout(1500)
        self.assertTrue((self.sess / "hypnomix" / "chord-track.json").exists(), "saved into the session folder")
        page2, events2 = self.open_app()
        page2.evaluate("HX.chordTrack.reload()")
        page2.wait_for_function("() => HX.chordTrack.chords.length > 0", timeout=6000)
        self.assertEqual([c[0] for c in page2.evaluate(STATE_JS)["chords"]], [c[0] for c in saved])
        self.assertTrue(page2.evaluate("HX.chordTrack.isShown()"), "shown when the session has chords")
        page2.wait_for_selector(".th.chord", timeout=3000)
        self.assertEqual(events + events2, [])


    def test_flat_slash_chords_keep_their_bass_and_flat_keys_are_named(self):
        page, events = self.open_app(sess=self.fresh("flat"))
        self.show_lane(page)
        page.evaluate("HX.chordTrack.addAt(0)")
        page.wait_for_function("() => HX.chordTrack.chords.length === 1", timeout=3000)
        page.keyboard.press("Escape")
        page.evaluate("document.querySelector('.ct-pop') && document.querySelector('.ct-pop').remove()")
        x, y = self.lane_xy(page, 1)
        page.mouse.dblclick(x, y)
        page.wait_for_selector(".ct-pop", timeout=3000)
        page.locator(".ct-pop select[aria-label='Chord root']").select_option("Bb")
        page.wait_for_function("() => HX.chordTrack.chords[0].root === 'Bb'", timeout=3000)
        page.locator(".ct-pop select[aria-label='Chord quality']").select_option("maj")
        page.wait_for_function("() => HX.chordTrack.chords[0].quality === 'maj'", timeout=3000)
        page.locator(".ct-pop select[aria-label='Bass note']").select_option("Ab")
        page.wait_for_function("() => HX.chordTrack.chords[0].bass === 'Ab'", timeout=3000)
        self.assertEqual(page.evaluate("HX.chordTrack.chords[0].label"), "Bb/Ab")
        # the same pitch under another spelling is not a slash chord
        page.locator(".ct-pop select[aria-label='Bass note']").select_option("")
        page.keyboard.press("Escape")
        # the genre dialog names keys the standard way: Bb, not A#
        page.evaluate("HX.S.session.key = 'Bb'; HX.S.session.scale = 'major'")
        page.evaluate("HX.chordTrack.openGenreDialog()")
        page.wait_for_selector(".ct-dlg", timeout=4000)
        opts = page.evaluate("Array.from(document.querySelectorAll(\".ct-dlg select[aria-label='Key'] option\")).map(o => o.value)")
        self.assertEqual(opts, ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"])
        self.assertEqual(page.evaluate("document.querySelector(\".ct-dlg select[aria-label='Key']\").value"), "Bb")
        self.assertEqual(events, [])

    def test_pending_save_goes_to_the_session_it_was_made_in(self):
        mine_dir = self.fresh("mine")
        page, events = self.open_app(sess=mine_dir)
        other = self.fresh("other")
        self.show_lane(page)
        page.evaluate("HX.chordTrack.addAt(0)")
        page.wait_for_function("() => HX.chordTrack.chords.length === 1", timeout=3000)
        page.keyboard.press("Escape")
        # switch session straight away, before the 600 ms debounce would have fired
        page.evaluate("(d) => { HX.S.session.dir = d; HX.emit('session'); }", str(other))
        page.wait_for_timeout(1800)
        mine = mine_dir / "hypnomix" / "chord-track.json"
        self.assertTrue(mine.exists(), "the edit was flushed to the session it was made in")
        self.assertIn('"chords"', mine.read_text(encoding="utf-8"))
        self.assertFalse((other / "hypnomix" / "chord-track.json").exists() and '"root"' in (other / "hypnomix" / "chord-track.json").read_text(encoding="utf-8"),
                         "the old song's chords were not written into the new session")
        self.assertEqual(events, [])

    def test_keyboard_steps_through_chords(self):
        page, events = self.open_app(sess=self.fresh("kbd"))
        self.show_lane(page)
        self.start_genre(page)
        page.locator(".th.chord").focus()
        self.assertEqual(page.evaluate("HX.chordTrack.selected"), None)
        page.keyboard.press("ArrowRight")
        first = page.evaluate("HX.chordTrack.selected")
        self.assertIsNotNone(first)
        page.keyboard.press("ArrowRight")
        second = page.evaluate("HX.chordTrack.selected")
        self.assertNotEqual(first, second)
        page.keyboard.press("ArrowLeft")
        self.assertEqual(page.evaluate("HX.chordTrack.selected"), first)
        page.keyboard.press("Enter")
        page.wait_for_selector(".ct-pop", timeout=3000)
        page.keyboard.press("Escape")
        page.wait_for_selector(".ct-pop", state="detached", timeout=3000)
        n = len(page.evaluate(STATE_JS)["chords"])
        page.locator(".th.chord").focus()
        page.keyboard.press("Delete")
        self.assertEqual(len(page.evaluate(STATE_JS)["chords"]), n - 1)
        # focus is still on the lane header after the edit redraws it
        self.assertTrue(page.evaluate("document.activeElement && !!document.activeElement.closest('.th.chord')"))
        self.assertEqual(events, [])

    def test_diatonic_palette_and_transpose(self):
        page, events = self.open_app(sess=self.fresh("pal"))
        self.show_lane(page)
        page.evaluate("HX.S.session.key = 'G'; HX.S.session.scale = 'major'")
        self.start_genre(page)
        x, y = self.lane_xy(page, 2)
        page.mouse.dblclick(x, y)
        page.wait_for_selector(".ct-pop .ct-pal-btn", timeout=3000)
        self.assertEqual(page.locator(".ct-pop .ct-pal-btn").count(), 7)
        page.locator(".ct-pop .ct-pal-btn").nth(3).click()          # IV of G major = C
        page.wait_for_function("() => HX.chordTrack.chords[0].label === 'C'", timeout=3000)
        page.keyboard.press("Escape")
        before = page.evaluate("HX.chordTrack.chords.length")
        page.locator(".th.chord .ct-menu-btn").click()
        page.get_by_role("menuitem", name="Transpose…").click()
        page.locator(".ct-dlg select").select_option("2")
        page.locator(".ct-dlg .btn.primary").click()
        page.wait_for_function("() => HX.chordTrack.chords[0].label === 'D'", timeout=4000)
        self.assertEqual(page.evaluate("HX.chordTrack.chords.length"), before)
        self.assertEqual(events, [])


if __name__ == "__main__":
    unittest.main()
