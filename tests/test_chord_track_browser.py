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

    def test_playhead_poll_runs_only_while_playing_with_the_lane_on_screen(self):
        """Midnight ratchet wave 2 (lane 6): the lane's 250 ms playhead check ran for the whole life of the page.
        It now runs only while the song plays and the lane is on screen; while stopped, a move of the playhead
        still names the chord under it straight away."""
        page, events = self.open_app(sess=self.fresh("poll"))
        self.show_lane(page)
        self.assertFalse(page.evaluate("() => HX.chordTrack.pollActive()"), "no chords yet: nothing to follow")
        self.start_genre(page)
        self.assertFalse(page.evaluate("() => HX.chordTrack.pollActive()"), "stopped: the timer must be off")

        # stopped: moving the playhead names the chord under it without any timer
        second = page.evaluate("() => { const c = HX.chordTrack.chords[1]; HX.locate(c.start_beat + 0.25); return c.label; }")
        page.wait_for_timeout(120)
        self.assertEqual(page.locator(".th.chord").inner_text().count("now: " + second), 1, page.locator(".th.chord").inner_text())
        self.assertFalse(page.evaluate("() => HX.chordTrack.pollActive()"))

        # count the timer's wake-ups from here on
        page.evaluate("""() => { window.__ctTicks = 0; const real = HX.pos;
          HX.pos = function () { const e = new Error().stack || ''; if (/pollTick/.test(e)) window.__ctTicks++; return real.apply(this, arguments); }; }""")
        page.wait_for_timeout(900)
        self.assertEqual(page.evaluate("() => window.__ctTicks"), 0, "the timer woke up while the song was stopped")

        page.evaluate("() => { HX.locate(0); HX.T.playing = true; HX.T.anchorBeat = 0; HX.T.anchorT = performance.now(); HX.emit('transport'); }")
        self.assertTrue(page.evaluate("() => HX.chordTrack.pollActive()"), "playing in Arrange: the timer runs")
        page.wait_for_timeout(700)
        self.assertGreaterEqual(page.evaluate("() => window.__ctTicks"), 2)

        # another view: the lane is not on screen, so the timer stops although the song still plays
        page.evaluate("() => HX.setView('mixer')")
        self.assertFalse(page.evaluate("() => HX.chordTrack.pollActive()"), "Mixer view: the timer must stop")
        before = page.evaluate("() => window.__ctTicks")
        page.wait_for_timeout(700)
        self.assertEqual(page.evaluate("() => window.__ctTicks"), before)
        page.evaluate("() => HX.setView('arrange')")
        self.assertTrue(page.evaluate("() => HX.chordTrack.pollActive()"), "back in Arrange while playing")

        # hiding the lane, and stopping, both switch it off
        page.evaluate("() => HX.chordTrack.show(false)")
        self.assertFalse(page.evaluate("() => HX.chordTrack.pollActive()"), "lane hidden")
        page.evaluate("() => HX.chordTrack.show(true)")
        self.assertTrue(page.evaluate("() => HX.chordTrack.pollActive()"))
        page.evaluate("() => { HX.T.stopBeat = HX.pos(); HX.T.playing = false; HX.emit('transport'); }")
        self.assertFalse(page.evaluate("() => HX.chordTrack.pollActive()"), "stopped again")
        self.assertEqual(events, [])


# ───────────────────────── Midnight ratchet wave 2 (lane 6): Looper deck + creative tools ─────────────────────────

LOOPER_MEASURE_JS = """() => {
  const grid = document.querySelector('#viewLooper .lp-grid');
  if (!grid) return { err: 'no deck' };
  const cols = getComputedStyle(grid).gridTemplateColumns.split(' ').filter(Boolean).length;
  const cards = [...grid.querySelectorAll('.lp-card')];
  const cut = [], out = [];
  cards.forEach((card, ci) => {
    const cr = card.getBoundingClientRect();
    card.querySelectorAll('.lp-ctl-btn').forEach((b) => {
      const r = b.getBoundingClientRect();
      if (b.scrollWidth > b.clientWidth + 0.5 || r.left < cr.left - 0.5 || r.right > cr.right + 0.5)
        cut.push('loop ' + (ci + 1) + ' ' + b.textContent.trim() + ' ' + Math.round(r.width) + 'px');
    });
    card.querySelectorAll('.lp-card-head *').forEach((e) => {
      const r = e.getBoundingClientRect();
      if (r.width && (r.right > cr.right + 0.5 || r.left < cr.left - 0.5)) out.push('loop ' + (ci + 1) + ' ' + e.className);
    });
  });
  const labels = [...cards[0].querySelectorAll('.lp-ctl-btn')].map((b) => b.textContent.trim());
  return { win: innerWidth, deck: Math.round(grid.getBoundingClientRect().width), cols, cards: cards.length,
    card: Math.round(cards[0].getBoundingClientRect().width), cut, out, labels, fit: grid.classList.contains('lp-fit'),
    library: document.getElementById('togBrowser').getAttribute('aria-pressed') === 'true',
    inspector: document.getElementById('app').classList.contains('logic-inspector-open') };
}"""

# What Safari 15.6 (macOS 12) does with the stylesheets: it drops every @container rule and applies the
# `@supports not (container-type: inline-size)` blocks instead. Done here by hand so any engine can show it.
AS_SAFARI_15_JS = r"""() => {
  let dropped = 0, lifted = 0;
  const walk = (owner) => {
    let rules; try { rules = owner.cssRules; } catch (e) { return; }
    for (let i = rules.length - 1; i >= 0; i--) {
      const r = rules[i], kind = r.constructor.name;
      if (kind === 'CSSContainerRule') { owner.deleteRule(i); dropped++; continue; }
      if (kind === 'CSSSupportsRule' && /not\s*\(\s*container-type/.test(r.conditionText)) {
        const inner = [...r.cssRules].map((x) => x.cssText);
        owner.deleteRule(i);
        inner.forEach((t, k) => { try { owner.insertRule(t, i + k); lifted++; } catch (e) {} });
        continue;
      }
      if (r.cssRules && kind !== 'CSSStyleRule') walk(r);
    }
  };
  for (const sh of document.styleSheets) walk(sh);
  return { dropped, lifted };
}"""


class _CreativeToolsBase(unittest.TestCase):
    ENGINE = "chromium"

    @classmethod
    def setUpClass(cls):
        if not HAVE_PW:
            raise AssertionError("Playwright cannot be imported")
        from tests.test_api_fuzz_and_auth_v170 import AppServer
        cls.srv = AppServer()
        cls.pw = sync_playwright().start()
        cls.browser = None
        tries = ({}, {"channel": "chrome"}) if cls.ENGINE == "chromium" else ({},)
        for how in tries:
            try:
                cls.browser = getattr(cls.pw, cls.ENGINE).launch(headless=True, **how)
                break
            except Exception:
                pass
        if cls.browser is None:
            cls.pw.stop()
            cls.srv.close()
            raise unittest.SkipTest(f"no {cls.ENGINE} could start")
        cls.sess = cls.srv.root / "user" / ("tools-session-" + cls.ENGINE)
        cls.sess.mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
            cls.pw.stop()
        finally:
            cls.srv.close()

    open_app = ChordTrackBrowser.open_app

    def looper_problems(self, widths=(700, 900, 1025, 1100, 1180, 1260, 1280, 1366, 1440, 1920), safari15=False):
        """Every window width x (plain layout, Logic layout with the Inspector open) x (Library as it is, Library
        forced open): the deck never has more than four columns, and no Undo / Mute / Solo / Rev / speed / Clr
        button is cut or pushed out of its card."""
        page, events = self.open_app(width=1280, height=800)
        page.evaluate("() => { if (HX.layoutMode && HX.layoutMode.set) HX.layoutMode.set('advanced'); }")
        problems, seen = [], {}
        for layout in ("default", "logic"):
            page.evaluate("(e) => HX.setEmulator(e)", layout)
            page.wait_for_timeout(250)
            page.evaluate("() => HX.setView('looper')")
            page.wait_for_selector("#viewLooper .lp-grid .lp-card", timeout=8000)
            if layout == "logic":
                page.evaluate("() => { if (!document.getElementById('app').classList.contains('logic-inspector-open')) HX.emulator.toggleLogicInspector(); }")
            if safari15:
                page.evaluate(AS_SAFARI_15_JS)
            for width in widths:
                for force_library in (False, True):
                    page.set_viewport_size({"width": width, "height": 800})
                    page.wait_for_timeout(120)
                    if force_library:
                        page.evaluate("() => { const b = document.getElementById('togBrowser'); if (b.getAttribute('aria-pressed') !== 'true') b.click(); }")
                    page.wait_for_timeout(260)
                    m = page.evaluate(LOOPER_MEASURE_JS)
                    where = f"{self.ENGINE} {layout} {width}px library={'on' if m.get('library') else 'off'} (deck {m.get('deck')}px, {m.get('cols')} columns, card {m.get('card')}px)"
                    if m.get("err"):
                        problems.append(f"{where}: {m['err']}")
                        continue
                    seen[(layout, width, force_library)] = m
                    if m["cards"] != 8 or len(m["labels"]) != 6:
                        problems.append(f"{where}: expected 8 loops with 6 buttons each, got {m['cards']} / {m['labels']}")
                    if not 1 <= m["cols"] <= 4:
                        problems.append(f"{where}: the deck must have 1 to 4 columns")
                    if m["cut"]:
                        problems.append(f"{where}: buttons cut short: {m['cut'][:4]}")
                    if m["out"]:
                        problems.append(f"{where}: card header pushed past the card: {sorted(set(m['out']))[:4]}")
                    # a card keeps room for its six buttons unless the whole deck is narrower than one card
                    if m["card"] < min(220, m["deck"]) - 1:
                        problems.append(f"{where}: card narrower than its 220px minimum")
        self.assertEqual(events, [])
        return problems, seen


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed")
class LooperDeckAndCreativeToolsBrowser(_CreativeToolsBase):
    """Midnight ratchet wave 2 (lane 6).

    Looper: the deck stayed at four columns down to a 1025px window, so with the Library and the Inspector open
    the cards were squeezed until Undo and Mute were cut short; the fix that existed used container queries,
    which Safari 15.6 does not have. The column count now follows the deck's own width (plain grid sizing) and
    the button row wraps instead of cutting.
    Chord Pads, Step Sequencer, Arranger, Groove Drummer: keyboard focus survives a redraw, Escape and Close
    behave, and results that arrive late (a scan for a closed song, a preview that was cancelled) are dropped.
    """

    def test_looper_deck_never_cuts_its_buttons_at_any_width(self):
        problems, seen = self.looper_problems()
        self.assertEqual(problems, [], "\n".join(problems))
        # a wide deck keeps the two rows of four; the 13-inch laptop layout (1280 wide, Library open) keeps them too
        self.assertEqual(seen[("default", 1920, True)]["cols"], 4)
        self.assertEqual(seen[("default", 1280, True)]["cols"], 4)
        self.assertTrue(seen[("default", 1280, True)]["library"])
        # the reported case: Library + Inspector open on a 1025-1260px window used to keep four squeezed columns
        for width in (1025, 1100, 1180, 1260):
            m = seen[("logic", width, True)]
            self.assertTrue(m["inspector"], m)
            if width >= 1180:               # narrower windows fold the Library away by themselves
                self.assertTrue(m["library"], m)
            self.assertLess(m["cols"], 4, f"{width}px with Library + Inspector: deck {m['deck']}px cannot hold four cards")
            self.assertGreaterEqual(m["card"], 220, m)

    def test_looper_deck_without_container_queries_like_safari_15(self):
        problems, seen = self.looper_problems(widths=(1025, 1180, 1260, 1280, 1366, 1440, 1560), safari15=True)
        self.assertEqual(problems, [], "\n".join(problems))
        self.assertEqual(seen[("default", 1280, True)]["cols"], 4)

    def test_looper_button_row_wraps_instead_of_cutting_in_a_very_narrow_card(self):
        page, events = self.open_app(width=1280, height=800)
        page.evaluate("() => HX.setView('looper')")
        page.wait_for_selector("#viewLooper .lp-grid .lp-card", timeout=8000)
        out = page.evaluate("""() => {
          const card = document.querySelector('#viewLooper .lp-card'); const row = card.querySelector('.lp-ctl-row');
          const res = {};
          for (const w of [400, 150, 110]) {
            row.style.width = w + 'px';
            const rr = row.getBoundingClientRect(), btns = [...row.querySelectorAll('.lp-ctl-btn')];
            res[w] = { lines: new Set(btns.map((b) => Math.round(b.getBoundingClientRect().top))).size,
              cut: btns.filter((b) => b.scrollWidth > b.clientWidth + 0.5).length,
              out: btns.filter((b) => { const r = b.getBoundingClientRect(); return r.right > rr.right + 0.5 || r.left < rr.left - 0.5; }).length,
              widths: btns.map((b) => Math.round(b.getBoundingClientRect().width)) };
          }
          row.style.width = '';
          return res;
        }""")
        self.assertEqual(out["400"]["lines"], 1)
        self.assertLessEqual(max(out["400"]["widths"]) - min(out["400"]["widths"]), 1, "a roomy row shares its width equally")
        for width in ("150", "110"):
            self.assertGreater(out[width]["lines"], 1, f"{width}px row must wrap: {out[width]}")
            self.assertEqual((out[width]["cut"], out[width]["out"]), (0, 0), out[width])
        self.assertEqual(events, [])

    def test_chord_pads_focus_escape_and_key_names(self):
        page, events = self.open_app()
        # the song's key, however it is spelled, lands on the right pads
        names = page.evaluate("""() => {
          const out = {};
          for (const key of ['B♭ minor', 'f# minor', 'Cb', 'E#', 'a']) {
            HX.chordPads.close(); HX.S.session.key = key; HX.S.session.scale = ''; HX.emit('song-key');
            HX.chordPads.open();
            const r = document.getElementById('hxCpRootSel'), sc = document.getElementById('hxCpScaleSel');
            out[key] = r.options[r.selectedIndex].textContent.trim() + '|' + sc.value;
          }
          HX.chordPads.close();
          return out;
        }""")
        self.assertEqual(names, {"B♭ minor": "Bb|minor", "f# minor": "F#|minor", "Cb": "B|major", "E#": "F|major", "a": "A|major"})

        page.evaluate("() => { const b = document.getElementById('btnViewMenu'); b.focus(); HX.chordPads.open(); }")
        page.wait_for_selector("#hxChordPads .hx-cp-pad", timeout=4000)
        self.assertTrue(page.evaluate("() => document.activeElement.classList.contains('hx-cp-close')"), "opening moves focus into the drawer")

        # a redraw (every pad press redraws the drawer) keeps focus on the same control; Tab makes it real
        # keyboard focus, which is when the app leaves Enter and Space to the focused control
        page.locator("#hxChordPads .hx-cp-pad").nth(1).focus()
        page.keyboard.press("Tab")
        self.assertEqual(page.evaluate("() => [...document.querySelectorAll('#hxChordPads .hx-cp-pad')].indexOf(document.activeElement)"), 2)
        chips = page.locator("#hxChordPads .hx-cp-chip").count()
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        self.assertEqual(page.locator("#hxChordPads .hx-cp-chip").count(), chips + 1, "Enter on a pad adds its chord")
        self.assertEqual(page.evaluate("() => [...document.querySelectorAll('#hxChordPads .hx-cp-pad')].indexOf(document.activeElement)"), 2)
        page.locator("#hxCpRootSel").focus()
        page.evaluate("() => { const s = document.getElementById('hxCpRootSel'); s.selectedIndex = (s.selectedIndex + 2) % s.options.length; s.dispatchEvent(new Event('change', { bubbles: true })); }")
        page.wait_for_timeout(150)
        self.assertEqual(page.evaluate("() => document.activeElement && document.activeElement.id"), "hxCpRootSel")

        # Escape closes the drawer even while one of its menus has focus, and focus goes back where it was
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        self.assertFalse(page.evaluate("() => HX.chordPads.isOpen()"), "Escape with a drawer menu focused must close the drawer")
        self.assertEqual(page.evaluate("() => document.activeElement && document.activeElement.id"), "btnViewMenu")
        self.assertEqual(events, [])

    def test_step_sequencer_keeps_focus_and_reads_the_time_signature(self):
        page, events = self.open_app()
        page.evaluate("() => HX.stepSequencer.open()")
        page.wait_for_selector(".hx-seq-drawer .hx-seq-pad", timeout=4000)
        # Tab onto the step: real keyboard focus is when the app leaves Enter and Space to the focused control
        page.locator('.hx-seq-drawer .hx-seq-pad[data-r="1"][data-s="4"]').focus()
        page.keyboard.press("Tab")
        self.assertEqual(page.evaluate("() => [document.activeElement.dataset.r, document.activeElement.dataset.s]"), ["1", "5"])
        was_on = page.evaluate("() => !!HX.stepSequencer.getState().rows[1].cells[5].on")
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        self.assertNotEqual(page.evaluate("() => !!HX.stepSequencer.getState().rows[1].cells[5].on"), was_on, "Enter toggles the step")
        self.assertEqual(page.evaluate("() => document.activeElement && [document.activeElement.dataset.r, document.activeElement.dataset.s]"), ["1", "5"],
                         "the redraw after a step change must leave keyboard focus on that step")
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        self.assertEqual(page.evaluate("() => !!HX.stepSequencer.getState().rows[1].cells[5].on"), was_on, "a second Enter reaches the same step")

        meters = page.evaluate("""() => {
          const out = {};
          for (const m of [[4, 4], [3, 4], [6, 8], [7, 8], [12, 8], [0, 0], null]) {
            HX.S.session.meter = m; const r = HX.stepSequencer.sessionMeter(); out[JSON.stringify(m)] = [r.num, r.den, r.bpb, r.perQuarter];
          }
          HX.S.session.meter = [4, 4];
          return out;
        }""")
        self.assertEqual(meters, {"[4,4]": [4, 4, 4, 1], "[3,4]": [3, 4, 3, 1], "[6,8]": [6, 8, 3, 2], "[7,8]": [7, 8, 3.5, 2],
                                  "[12,8]": [12, 8, 6, 2], "[0,0]": [4, 4, 4, 1], "null": [4, 4, 4, 1]})

        # a pattern runs (nothing throws) while the sound device is asleep, and stops cleanly
        page.locator(".hx-seq-drawer .hx-seq-btn", has_text="Play").first.click()
        page.wait_for_timeout(600)
        self.assertTrue(page.evaluate("() => HX.stepSequencer.getState().playing"))
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        page.evaluate("() => HX.stepSequencer.close()")
        self.assertFalse(page.evaluate("() => HX.stepSequencer.getState().playing"), "closing the drawer stops the pattern")
        self.assertEqual(events, [])

    def test_arranger_time_signature_stale_scan_and_stopped_audition(self):
        page, events = self.open_app()
        bpb = page.evaluate("""() => {
          const out = {};
          for (const m of [[4, 4], [3, 4], [6, 8], [7, 8], [12, 8], [2, 2], [5, 4], [0, 4], null]) { HX.S.session.meter = m; out[JSON.stringify(m)] = HX.arranger.sessionBpb(); }
          HX.S.session.meter = [4, 4];
          return out;
        }""")
        self.assertEqual(bpb, {"[4,4]": 4, "[3,4]": 3, "[6,8]": 3, "[7,8]": 7, "[12,8]": 6, "[2,2]": 4, "[5,4]": 5, "[0,4]": 4, "null": 4})

        # the scan sends the song's real bar length
        sent = []

        def slow(route):
            sent.append(route.request.post_data_json)
            page.wait_for_timeout(500)
            route.continue_()

        page.route("**/api/daw/arranger", slow)
        page.evaluate("() => { HX.S.session.meter = [6, 8]; HX.arranger.open(); window.__scan = HX.arranger.scan().then((d) => (d ? 'shown' : 'dropped'), () => 'failed'); }")
        page.wait_for_timeout(150)
        self.assertTrue(page.evaluate("() => HX.arranger.state.scanning"))
        # another song is opened while the scan is out: its answer must not be shown or left "scanning"
        page.evaluate("() => HX.emit('session')")
        self.assertEqual(page.evaluate("() => window.__scan"), "dropped")
        self.assertEqual(page.evaluate("() => [HX.arranger.state.scanning, HX.arranger.state.result]"), [False, None])
        self.assertEqual(sent[0]["bpb"], 3, "6/8 is three quarter-note beats a bar")
        page.unroute("**/api/daw/arranger")

        # an audition that is stopped from the transport puts the song's loop back and clears the lit button
        page.evaluate("() => { HX.S.session.meter = [4, 4]; }")
        got = page.evaluate("""async () => {
          await HX.arranger.scan({ forceMock: true });
          const res = HX.arranger.state.result; const pick = (res.tracks || []).flatMap((t) => t.picks || [])[0];
          const L = HX.S.session.loop; L.on = false; L.start = 2; L.end = 10;
          const realPlay = HX.play, realStop = HX.stop;
          HX.play = (b) => { HX.T.playing = true; HX.T.anchorBeat = b || 0; HX.T.anchorT = performance.now(); HX.emit('transport'); };
          HX.stop = () => { HX.T.stopBeat = 0; HX.T.playing = false; HX.emit('transport'); };
          HX.arranger.toggleAudition(pick);
          const during = { id: HX.arranger.state.auditionId === pick.id, on: L.on, start: L.start };
          HX.stop();                                   // Space / the Stop button, not the panel's own button
          const after = { id: HX.arranger.state.auditionId, on: L.on, start: L.start, end: L.end,
            lit: document.querySelectorAll('.arrg-aud.on').length };
          // playback that never starts must not leave the audition lit either
          HX.play = () => {};
          HX.arranger.toggleAudition(pick);
          const refused = { id: HX.arranger.state.auditionId, on: L.on, start: L.start, end: L.end };
          HX.play = realPlay; HX.stop = realStop;
          return { pickStart: pick.startBeat, during, after, refused };
        }""")
        self.assertTrue(got["during"]["id"] and got["during"]["on"], got)
        self.assertEqual(got["during"]["start"], got["pickStart"], got)
        self.assertEqual(got["after"], {"id": None, "on": False, "start": 2, "end": 10, "lit": 0}, got)
        self.assertEqual(got["refused"], {"id": None, "on": False, "start": 2, "end": 10}, got)
        self.assertEqual(events, [])

    def test_groove_drummer_preview_cannot_double_up_and_the_dialog_keeps_focus(self):
        page, events = self.open_app()
        calls = []

        def slow(route):
            calls.append(1)
            page.wait_for_timeout(450)
            route.fulfill(status=200, content_type="application/json", body='{"ok": false}')

        page.route("**/api/daw/groove_drummer/generate", slow)
        page.evaluate("""() => {
          window.__hits = 0;
          for (const AC of [window.AudioContext, window.webkitAudioContext]) {
            if (!AC || AC.prototype.__counted) continue;
            AC.prototype.__counted = true;
            const real = AC.prototype.createGain;
            AC.prototype.createGain = function () { window.__hits++; return real.apply(this, arguments); };
          }
          document.getElementById('btnViewMenu').focus();
          HX.grooveDrummer.open();
        }""")
        page.wait_for_selector("#grooveDrummerOverlay .gd-modal", timeout=4000)
        self.assertTrue(page.evaluate("() => document.getElementById('grooveDrummerOverlay').contains(document.activeElement)"),
                        "opening the dialog moves keyboard focus into it")
        preview = page.locator("#grooveDrummerOverlay .gd-btn", has_text="Preview")

        # 1. two quick clicks: the second cancels the first while it is still loading; nothing plays
        preview.first.click()
        self.assertTrue(page.evaluate("() => HX.grooveDrummer.state.auditionPending"))
        self.assertIn("Cancel", preview.first.inner_text())
        preview.first.click()
        page.wait_for_timeout(900)
        self.assertEqual(page.evaluate("() => [HX.grooveDrummer.state.auditioning, HX.grooveDrummer.state.auditionPending, window.__hits]"), [False, False, 0])

        # 2. closing the dialog while the pattern loads: the preview never starts behind the closed dialog
        preview.first.click()
        page.wait_for_timeout(80)
        page.keyboard.press("Escape")
        page.wait_for_timeout(900)
        self.assertEqual(page.evaluate("() => [HX.grooveDrummer.state.open, HX.grooveDrummer.state.auditioning, window.__hits]"), [False, False, 0])
        self.assertEqual(page.evaluate("() => document.activeElement && document.activeElement.id"), "btnViewMenu", "closing hands focus back")

        # 3. one click: it plays, and Stop ends it
        page.evaluate("() => HX.grooveDrummer.open()")
        preview.first.click()
        page.wait_for_function("() => HX.grooveDrummer.state.auditioning", timeout=5000)
        self.assertGreater(page.evaluate("() => window.__hits"), 4, "the preview schedules its drum hits")
        self.assertIn("Stop", preview.first.inner_text())
        preview.first.click()
        self.assertFalse(page.evaluate("() => HX.grooveDrummer.state.auditioning"))
        self.assertEqual(len(calls), 3)

        # 4. a redraw keeps keyboard focus and the scroll position of the dialog's body
        page.set_viewport_size({"width": 1100, "height": 560})
        page.evaluate("() => HX.emit('session-light')")     # lay the dialog out afresh at this window size
        page.wait_for_timeout(200)
        kept = page.evaluate("""() => {
          const ov = document.getElementById('grooveDrummerOverlay');
          const body = ov.querySelector('.gd-body'); body.scrollTop = 9999;
          const frame = () => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)));
          return frame().then(async () => {
            const btn = ov.querySelector('#gdSyncBpmBtn'); btn.focus({ preventScroll: true });
            const scrolled = body.scrollTop;                                                 // where the user had scrolled to
            btn.click();                                                                     // redraws the whole dialog
            const again = ov.querySelector('.gd-body');
            const res = { scrolled, focus: document.activeElement && document.activeElement.id, same: again === body };
            await frame(); res.after = ov.querySelector('.gd-body').scrollTop;
            HX.emit('session-light');                                                        // so does any change to the song
            res.focusSession = document.activeElement && document.activeElement.id;
            await frame(); res.afterSession = ov.querySelector('.gd-body').scrollTop;
            return res;
          });
        }""")
        self.assertFalse(kept["same"], "the dialog is rebuilt on a change (that is what loses focus and scroll)")
        self.assertGreater(kept["scrolled"], 0, kept)
        self.assertEqual((kept["after"], kept["afterSession"]), (kept["scrolled"], kept["scrolled"]), kept)
        self.assertEqual((kept["focus"], kept["focusSession"]), ("gdSyncBpmBtn", "gdSyncBpmBtn"), kept)
        page.evaluate("() => HX.grooveDrummer.close()")
        self.assertEqual(events, [])


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed")
class LooperDeckWebKit(_CreativeToolsBase):
    """The same Looper deck checks in WebKit (Safari's engine), with and without container queries."""

    ENGINE = "webkit"

    def test_looper_deck_never_cuts_its_buttons_at_any_width(self):
        problems, seen = self.looper_problems(widths=(900, 1025, 1100, 1180, 1260, 1280, 1366, 1440))
        self.assertEqual(problems, [], "\n".join(problems))
        self.assertEqual(seen[("default", 1280, True)]["cols"], 4)
        for width in (1025, 1100, 1180, 1260):
            self.assertLess(seen[("logic", width, True)]["cols"], 4)

    def test_looper_deck_without_container_queries_like_safari_15(self):
        problems, seen = self.looper_problems(widths=(1025, 1180, 1260, 1280, 1366, 1560), safari15=True)
        self.assertEqual(problems, [], "\n".join(problems))


if __name__ == "__main__":
    unittest.main()
