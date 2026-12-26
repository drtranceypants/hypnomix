"""The chat and the Listening Zone together on the app's own page without HypnoDAW, in a real browser with real clicks: a song is
added from the guided setup, a moment goes along with a message, orders are in both places, two windows keep each other up to
date. The AI is a stand-in, the songs are short test tones, and nothing goes to the network."""
import json
import time
import unittest
from unittest import mock

from tests import _browserjob, _isolate
from tests import _chatfake as F
from tests._listening import Library, tone

try:
    import playwright  # noqa: F401
    HAVE = True
except ImportError:
    HAVE = False


@_browserjob.needs_browser(HAVE, "Playwright is not installed")
class Together(Library, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw, cls.browser = _browserjob.start_chrome(args=["--mute-audio"])

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        from hypnomix.app import chat as CH, cli_provider as CP, daw as DW, setup as SU
        self.CH, self.SU = CH, SU
        self.start()
        for p in (mock.patch.object(CH, "CONF", self.root / "ai.json"), mock.patch.object(SU, "STATE", self.root / "setup.json"),
                  mock.patch.dict(DW.STATE, {"daw": False}), mock.patch.object(CP, "detect_clis", lambda *a, **k: []),
                  mock.patch.object(SU, "ollama_status", lambda *a: dict(found=False, running=False, models=[])),
                  mock.patch.object(SU, "live_status", lambda: dict(installed=False, where="", ableton=False, teach_ready=False)),
                  mock.patch.object(SU, "reaper_status", lambda: dict(found=False, running=False))):
            p.start()
            self.addCleanup(p.stop)
        _isolate.fresh_chat()
        self.addCleanup(_isolate.fresh_chat)
        self.errors = []

    def ready(self, *answers):
        """Somebody with songs, who has set everything up."""
        self.CH.update_settings(F.SETTINGS["openai"])
        self.SU.save(dict(done=True, version=self.SU.VERSION))
        tone(self.renders / "Night Drive" / "Night Drive v1.wav", 12, 220)
        tone(self.renders / "Night Drive" / "Night Drive v2.wav", 12, 330)
        tone(self.renders / "Paper Boats" / "Bright.wav", 8, 440)
        script = F.Script(list(answers))
        for p in script.patches():
            p.start()
            self.addCleanup(p.stop)
        return script

    def open(self, size=(1440, 900), context=None):
        c = context or self.browser.new_context(viewport={"width": size[0], "height": size[1]})
        if context is None:
            self.addCleanup(c.close)
        c.set_default_timeout(15000)
        p = c.new_page()
        p.on("pageerror", lambda e: self.errors.append(str(e)))
        p.goto(f"http://127.0.0.1:{self.port}/", wait_until="domcontentloaded")
        self.until(p, "typeof WS !== 'undefined' && WS && WS.chat() && WS.chat().loaded() && WS.guide && !!window.Listening && !!document.querySelector('.ls-song, .ls-empty')")
        return p

    def until(self, p, js, seconds=20):
        """The page's security rules forbid what wait_for_function does with a string, so this asks again and again."""
        for _ in range(seconds * 20):
            v = p.evaluate(js)
            if v:
                return v
            p.wait_for_timeout(50)
        self.fail("it did not happen in time: " + js)

    def song(self, title):
        return next(s for s in self.ok("GET", "overview")["songs"] if s["title"] == title)

    def play(self, p, title, version, at=0):
        s = self.song(title)
        p.evaluate("([s, l, v, t]) => { Listening.play(s, l, v, t); }", [s["slug"], s["remixes"][0]["letter"], version, at])
        self.until(p, "Listening.now() && Listening.now().playing && Listening.now().t > %s" % at)
        return s

    # ------------------------------------------------------------ the first start
    def test_a_song_added_in_the_guided_setup_is_in_the_listening_zone(self):
        song = tone(self.root / "Downloads" / "First Light.wav", 5)
        p = self.open()
        self.until(p, "WS.guiding()")
        with p.expect_file_chooser() as chosen:
            p.evaluate("Listening.addSong()")
        chosen.value.set_files(str(song))
        p.wait_for_selector("#ws-lz .ls-song:has-text('First Light')")
        self.assertTrue(p.evaluate("WS.guiding()"))                    # the guide is still there
        self.assertEqual(p.locator("#ws-tray .ws-chip:has-text('First Light')").count(), 0)      # and the song hangs on no message
        self.assertEqual((song.exists(), self.errors), (True, []))

    def test_a_file_dropped_in_the_chat_can_become_a_song_and_nothing_is_offered_that_needs_the_daw(self):
        """"Import as track" and "Use in remix" were offered here, said that it was done, and did nothing."""
        drops = self.root / "Downloads"
        one, two, three = (tone(drops / (n + ".wav"), 4) for n in ("First Light", "Low Tide", "High Tide"))
        self.ready()
        p = self.open()
        p.evaluate("f => { WS.dropPaths([f]); }", str(one))
        p.wait_for_selector(".hx-card-file [data-card-action=songs]")
        self.assertEqual(p.locator(".hx-card-file .hx-card-actions button").all_inner_texts(), ["Add to my songs", "Scan / review"])
        p.click("[data-card-action=songs]")
        p.wait_for_selector("#ws-lz .ls-song:has-text('First Light')")
        p.wait_for_selector(".hx-card-file:has-text('is in your songs now.')")
        self.assertIn("'First Light' is in your songs now.", p.inner_text(".hx-card-file"))
        p.evaluate("f => { WS.dropPaths(f); }", [str(two), str(three)])
        p.wait_for_selector(".hx-choice-list")
        self.assertEqual(p.locator(".hx-choice-list .hx-choice-lbl").all_inner_texts(), ["Add all 2 to my songs", "Scan / review these 2"])
        p.click("[data-choice-id=songs]")
        for name in ("Low Tide", "High Tide"):
            p.wait_for_selector(f"#ws-lz .ls-song:has-text('{name}')")
        self.assertEqual(sorted(f.name for f in drops.iterdir()), ["First Light.wav", "High Tide.wav", "Low Tide.wav"])
        self.assertEqual(self.errors, [])

    def test_the_player_keeps_room_for_the_position_and_the_name(self):
        """At 1024 the position bar was 74 pixels wide, and at 700 the name read "Night ..."."""
        self.ready()
        p = self.open()
        self.play(p, "Night Drive", "2")
        p.evaluate("Listening.pause()")
        for size in ((1024, 720), (700, 900)):
            p.set_viewport_size(dict(width=size[0], height=size[1]))
            p.wait_for_timeout(400)
            seek, name = p.evaluate("(() => { const b = document.querySelector('.ls-bar'), n = b.querySelector('.ls-what b'); return [b.querySelector('[data-seek]').clientWidth, n.scrollWidth <= n.clientWidth]; })()")
            self.assertGreater(seek, size[0] / 2)
            self.assertTrue(name, size)
        self.assertEqual(self.errors, [])

    # ------------------------------------------------------------ one moment in the song
    def test_numbered_files_are_one_song_and_the_ai_knows_the_moment(self):
        script = self.ready("I looked at it.")
        p = self.open()
        self.assertIn("2 versions", p.inner_text(".ls-song[data-slug=night-drive]"))
        self.play(p, "Night Drive", "2", 3)
        p.click(".ls-side [aria-label='4 stars']")
        self.until(p, "Listening.now().rating === 4")
        p.evaluate("Listening.pause()")
        p.fill("#ctext", "Is the voice too loud here?")
        p.press("#ctext", "Enter")
        self.until(p, "!WS.chat().store.busy && document.querySelector('#ws-rows').textContent.includes('I looked at it.')")
        sent = json.dumps(script.seen[0]["messages"])
        self.assertIn("Night Drive v2.wav", sent)
        self.assertRegex(sent, r"rated 4 of 5")
        self.assertNotIn("Night Drive v2.wav", p.inner_text("#ws-log"))
        self.assertEqual(self.errors, [])

    def test_beginner_and_advanced_show_a_little_and_everything_and_the_music_goes_on(self):
        self.ready()
        p = self.open()
        p.evaluate("WS.setMode('beginner')")
        self.play(p, "Night Drive", "1")
        p.click(".ls-song[data-slug=night-drive] .ls-openb")
        p.wait_for_selector(".ls-v")
        self.assertEqual(p.locator("#ws-lz [data-file]").count(), 0)
        p.evaluate("WS.setMode('advanced')")
        p.wait_for_selector("#ws-lz [data-file]:has-text('Night Drive v1.wav')")
        self.assertTrue(p.evaluate("Listening.playing()"))
        self.assertEqual(p.evaluate("getComputedStyle(document.querySelector('#ws-lz .ls')).fontSize"), p.evaluate("getComputedStyle(document.querySelector('#ctext')).fontSize"))
        self.assertEqual(self.errors, [])

    def test_the_songs_name_in_the_player_leads_to_the_song(self):
        self.ready()
        p = self.open()
        self.play(p, "Paper Boats", "1")
        p.click("header button.tab[data-view=home]")
        p.click("#ws-bar .ls-what")
        p.wait_for_selector("#ws-lz .ls-v.ls-cur", state="visible")
        self.assertTrue(p.evaluate("Listening.playing()"))
        self.assertEqual(self.errors, [])

    # ------------------------------------------------------------ orders
    def test_an_order_is_shown_in_the_chat_from_waiting_to_the_new_version(self):
        self.ready()
        self.program = "t3"
        p = self.open()
        s = self.play(p, "Night Drive", "2", 1)
        p.click("header button.tab[data-view=chat]")
        job = self.ok("POST", "jobs", {"kind": "fix", "slug": s["slug"], "letter": "A", "version": "2", "note": "Less bass", "t": 1})["job"]["id"]
        p.evaluate("Listening.refresh()")
        row = f"#ws-tray [data-order='{job}']"
        p.wait_for_selector(row + ":has-text('starting an AI agent is off')")
        self.assertEqual(p.locator(row + " button").count(), 0)
        self.desk.add(job, str(tone(self.root / "agent" / "new.wav", 12, 500)))
        self.desk.done(job)
        p.evaluate("Listening.refresh()")
        p.click(row + " >> text=Play new v3", timeout=20000)
        self.until(p, "Listening.now().playing && Listening.now().version === '3'")
        self.until(p, f"!document.querySelector({json.dumps(row)})")
        self.assertEqual(self.errors, [])

    def test_a_failed_order_says_why_and_can_be_put_away_and_no_message_covers_the_text_box(self):
        self.ready()
        self.program = "t3"
        p = self.open()
        s = self.song("Night Drive")
        job = self.ok("POST", "jobs", {"kind": "fix", "slug": s["slug"], "letter": "A", "version": "2", "note": "Less bass", "t": 1})["job"]["id"]
        self.desk.fail(job, "The stems are not here.")
        p.evaluate("Listening.refresh()")
        p.wait_for_selector("#ws-tray [data-order]:has-text('The stems are not here.')")
        p.click("#ws-tray [data-order] [aria-label='Hide this order']")
        self.until(p, "!document.querySelector('#ws-tray [data-order]') && document.activeElement.id === 'ctext'")
        self.play(p, "Night Drive", "1")
        for size in ((1440, 900), (700, 800), (390, 844)):
            p.set_viewport_size({"width": size[0], "height": size[1]})
            p.evaluate("Listening.openSendJob({kind: 'fix', note: 'Again', t: 1})")
            p.click("#ls-box >> text=Send >> nth=-1")
            self.until(p, "!document.querySelector('#ls-box button')")      # the order is in, not only an older message on the screen
            p.wait_for_selector("#ls-toast", state="visible")
            covered = p.evaluate("""() => { const a = document.querySelector('#ls-toast').getBoundingClientRect(), t = document.querySelector('#ctext');
              if (!t.getClientRects().length) return false; const b = t.getBoundingClientRect();
              return Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1; }""")
            self.assertFalse(covered, size)
            end = time.monotonic() + 15                             # the message of the round before may still be there: wait for the new order
            while (job := self.ok("GET", "jobs")["jobs"][0])["status"] != "pending" and time.monotonic() < end:
                time.sleep(0.05)
            self.desk.fail(job["id"], "No.")
            p.evaluate("Listening.refresh()")
        self.assertEqual(self.errors, [])

    # ------------------------------------------------------------ two windows
    def test_two_windows_play_one_at_a_time_and_share_stars_and_notes(self):
        self.ready()
        one = self.open()
        two = self.open(context=one.context)
        s = self.play(one, "Night Drive", "2", 1)
        self.play(two, "Night Drive", "2", 2)
        self.until(one, "!Listening.playing()")
        self.assertTrue(two.evaluate("Listening.playing()"))
        two.click(".ls-side [aria-label='5 stars']")
        self.until(one, "Listening.now().rating === 5")
        for p in (one, two):
            p.click(".ls-side [data-k=more]")
        two.fill(".ls-draft", "The voice is quiet")
        two.click("#ws-lz >> text=Add note")
        one.wait_for_selector(".ls-notes:has-text('The voice is quiet')")
        self.ok("POST", f"comments/{s['slug']}/A/2", {"t": 4, "text": "From somewhere else"})
        one.evaluate("Listening.refresh()")
        one.wait_for_selector(".ls-notes:has-text('From somewhere else')")
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
