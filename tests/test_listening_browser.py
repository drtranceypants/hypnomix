"""The Listening Zone's page script (hypnomix/app/listening.js) in a real browser, with real clicks: on a small page of its own
that has the app's own colours and rules, at a big, a middle and a phone-sized window. The songs are short test tones."""
import os
import re
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import listening_api as LA
from hypnomix.app import listening_places as LP
from hypnomix.app import picker
from hypnomix.app import remix_desk as RD
from hypnomix.app import server as SV
from hypnomix.app import ui
from hypnomix.core import audio_convert as AUC
from tests import _browserjob
from tests._listening import Library, tone

try:
    import playwright  # noqa: F401
    HAVE = True
except ImportError:
    HAVE = False

SIZES = {"big": (1440, 900), "middle": (1280, 800), "phone": (390, 844)}
SHOTS = os.environ.get("HX_LISTENING_SHOTS")        # a folder: pictures of every state are kept there

# What the app's page has: its style, its token, a header, a main part and a place for the bar at the bottom.
HTML = """<!doctype html><html lang="en" data-theme="dark"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Zone</title>
<style>%s</style><style>main{padding-bottom:260px!important}#foot{position:fixed;left:0;right:0;bottom:0;z-index:20}</style></head>
<body><main id="main"><div id="one"></div><div id="two"></div></main><div id="foot"></div>
<script>const TOKEN = "%s"; window.heard = []; window.orders = 0; document.addEventListener('listening:now', e => { heard.push([performance.now(), e.detail]); });
document.addEventListener('listening:jobs', () => { orders++; });</script><script src="/listening.js"></script></body></html>"""

# Everything of the zone that can be pressed or read and is on the screen: it lies in the window, is not covered, and nothing in it is cut off.
WRONG = """() => {
  const out = [], W = document.documentElement.clientWidth, parts = [...document.querySelectorAll('.ls,.ls-bar,#ls-box,#ls-toast')];
  if (document.documentElement.scrollWidth > W) out.push('the page can be scrolled sideways: ' + document.documentElement.scrollWidth);
  const what = n => (n.getAttribute('aria-label') || n.textContent || n.className).trim().slice(0, 40);
  for (const part of parts) for (const n of part.querySelectorAll('button,input,textarea,h3,p,li,small,b')) {
    const r = n.getBoundingClientRect(); if (!r.width || !r.height || n.closest('.ls-sr')) continue;
    if (r.left < -0.5 || r.right > W + 0.5) out.push('outside the window: ' + what(n));
    if (n.matches('button') && !n.matches('.ls-what,.ls-folder') && (n.scrollWidth > n.clientWidth + 1 || n.scrollHeight > n.clientHeight + 1)) out.push('cut off: ' + what(n));
    if (!n.matches('button,input,textarea') || n.disabled) continue;
    if (Math.min(r.width, r.height) < 24 && !n.matches('[type=checkbox],[type=radio]')) out.push('too small to hit: ' + what(n) + ' ' + r.width + 'x' + r.height);
    const x = r.left + r.width / 2, y = r.top + r.height / 2; if (y < 0 || y > innerHeight) continue;
    const hit = document.elementFromPoint(x, y);
    if (hit && !n.contains(hit) && !(n.labels && [...n.labels].some(l => l.contains(hit)))) {
      const over = hit.closest('#ls-box,#ls-toast,.ls-bar'); if (over && !over.contains(n)) continue;     // the box, a message and the bar lie over the page
      out.push('covered: ' + what(n) + ' by ' + hit.className);
    }
  }
  return out;
}"""


@_browserjob.needs_browser(HAVE, "Playwright is not installed")
class Zone(Library, unittest.TestCase):
    WEBKIT = False                      # there the songs play without Web Audio: no level meter, nothing is made louder

    @classmethod
    def setUpClass(cls):
        cls.pw, cls.browser = _browserjob.start_chrome(args=["--mute-audio", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.start()
        self.contexts = []
        self.addCleanup(lambda: [c.close() for c in self.contexts])

    def library(self):
        out = LP.roots()["out"]                                        # one song HypnoMix mixed once and mastered three times
        tone(out / "automix" / "Night Drive" / "Night Drive (automix).wav", 12, 196, age=990000)
        for n, name in enumerate(("master", "master 2", "master 3")):
            tone(out / "master" / f"Night Drive ({name}).wav", 12, 220 + 20 * n, age=900000 - 300000 * n)
        tone(self.renders / "Paper Boats" / "Bright and early.wav", 6, 330, age=7000)
        tone(self.renders / "A song with a rather long name that goes on for quite a while (rehearsal, second evening)" / "Warm.wav", 5, 392, age=90000)

    def page(self, size="big", where="one", bar=True, theme=None, scale=None, mode=None, **more):
        w, h = SIZES[size]
        c = self.browser.new_context(viewport={"width": w, "height": h}, **more)
        self.contexts.append(c)
        c.set_default_timeout(15000)
        p = c.new_page()
        p.wrong = []
        p.on("pageerror", lambda e: p.wrong.append(str(e)))
        style = re.search(r"<style>(.*?)</style>", ui.PAGE, re.S).group(1)
        p.route("**/zone", lambda r: r.fulfill(content_type="text/html", body=HTML % (style, SV.TOKEN)))
        p.goto(f"http://127.0.0.1:{self.port}/")                      # the app's page gives the cookie the sound needs
        self.show = lambda: (p.goto(f"http://127.0.0.1:{self.port}/zone"),
                             theme and p.evaluate("t => document.documentElement.dataset.theme = t", theme),
                             scale and p.evaluate("t => document.documentElement.dataset.scale = t", scale),
                             bar and p.evaluate("Listening.mountBar(document.getElementById('foot'))"),
                             p.evaluate("([w, m]) => Listening.mount(document.getElementById(w), m ? {mode: m} : {})", [where, mode]),
                             p.wait_for_selector(".ls-song, .ls-empty"))
        self.show()
        return p

    def shot(self, p, name):
        if SHOTS:
            p.screenshot(path=str(Path(SHOTS) / f"{name}.png"))

    def fine(self, p, name):
        self.shot(p, name)
        self.assertEqual(p.evaluate(WRONG), [], name)
        self.assertEqual(p.wrong, [], name)

    def now(self, p):
        return p.evaluate("Listening.now()")

    def runs(self, p, version=None, past=0.0):
        p.wait_for_function("([v, t]) => { const n = Listening.now(); return n && n.playing && n.t > t && (!v || n.version === v); }", arg=[version, past])
        return self.now(p)

    def open(self, p, title="Night Drive"):
        p.click(f".ls-song:has(b:text-is('{title}')) .ls-openb")
        p.wait_for_selector(".ls-v")

    # ------------------------------------------------------------ how it looks
    def test_nothing_is_cut_off_or_covered_at_any_size(self):
        self.library()
        for size in SIZES:
            with self.subTest(size):
                p = self.page(size)
                self.fine(p, f"{size}-1-list")
                self.open(p)
                p.click(".ls-v button[aria-label^='Play']")
                self.runs(p)
                self.fine(p, f"{size}-2-playing")
                p.fill(".ls-draft", "The voice is a little quiet here")
                p.click("text=Add note")
                p.wait_for_selector(".ls-notes li")
                self.fine(p, f"{size}-3-note")
                p.click(".ls-bar >> text=Send to fix")
                p.wait_for_selector("#ls-box textarea")
                self.fine(p, f"{size}-4-order")
                p.keyboard.press("Escape")
                p.click(".ls-seg >> text=Radio")
                p.wait_for_selector(".ls-meter" if not self.WEBKIT else ".ls-side .ls-big")
                p.wait_for_timeout(300)
                self.fine(p, f"{size}-5-radio")
                p.evaluate("Listening.mount(document.getElementById('one'), {mode: 'browser', compact: true})")
                p.click(".ls-folder")
                p.wait_for_selector("text=Close")
                self.fine(p, f"{size}-6-folder")

    def test_light_and_high_contrast_and_small_text(self):
        self.library()
        for theme, size, scale in (("light", "big", None), ("high-contrast", "big", None), ("paper", "middle", "compact")):
            with self.subTest(theme):
                p = self.page(size, theme=theme, scale=scale)
                self.open(p)
                p.click(".ls-v button[aria-label^='Play']")
                self.runs(p)
                p.click(".ls-v .ls-stars button >> nth=3")
                self.fine(p, f"theme-{theme}")
                low = p.evaluate("""() => {
                  const c = document.createElement('canvas').getContext('2d', {willReadFrequently: true}); c.canvas.width = c.canvas.height = 1;
                  const over = (col, under) => { c.fillStyle = under; c.fillRect(0, 0, 1, 1); c.fillStyle = col; c.fillRect(0, 0, 1, 1); const d = c.getImageData(0, 0, 1, 1).data; return `rgb(${d[0]},${d[1]},${d[2]})`; };
                  const lum = s => { const v = s.match(/\\d+/g).map(x => { x /= 255; return x <= .04045 ? x / 12.92 : Math.pow((x + .055) / 1.055, 2.4); }); return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]; };
                  const out = [];
                  for (const n of document.querySelectorAll('.ls *,.ls-bar *')) {
                    if (![...n.childNodes].some(x => x.nodeType === 3 && x.data.trim()) || !n.getClientRects().length || n.closest(':disabled')) continue;
                    const up = []; for (let e = n; e; e = e.parentElement) up.unshift(getComputedStyle(e).backgroundColor);
                    const bg = up.reduce((u, x) => over(x, u), 'rgb(255,255,255)'), fg = over(getComputedStyle(n).color, bg), a = lum(fg), b = lum(bg), r = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
                    if (r < 4.5) out.push(n.textContent.trim().slice(0, 30) + ' ' + fg + ' on ' + bg + ' ' + r.toFixed(2));
                  }
                  return out;
                }""")
                self.assertEqual(low, [], "text that is hard to read")

    def test_an_empty_library_is_a_friendly_start_and_takes_a_dropped_song(self):
        for size in SIZES:
            p = self.page(size)
            self.assertIn("Drop a song here", p.inner_text(".ls-empty"))
            self.fine(p, f"{size}-0-empty")
        song = tone(self.root / "elsewhere" / "First light.wav", 4)
        with p.expect_file_chooser() as fc:
            p.click(".ls-empty >> text=Pick a song")
        fc.value.set_files(str(song))
        p.click("#ls-toast >> text=Play")
        self.assertEqual(self.runs(p)["song"], "First light")
        self.assertTrue(song.exists())
        # the same with a drop on the zone
        p.evaluate("""() => { const d = new DataTransfer(); d.items.add(new File([new Uint8Array(20)], 'words.txt')); document.querySelector('.ls').dispatchEvent(new DragEvent('drop', {dataTransfer: d, bubbles: true, cancelable: true})); }""")
        p.wait_for_selector("#ls-toast.ls-err")
        self.assertIn("WAV", p.inner_text("#ls-toast"))

    # ------------------------------------------------------------ listening
    def test_another_version_of_the_same_song_goes_on_at_the_same_second(self):
        self.library()
        p = self.page()
        self.open(p)
        p.click(f"[data-c='{self.master()}/3'][data-a=version]")
        self.runs(p, "3", 1.0)
        p.evaluate("heard.length = 0")
        p.click(f"[data-c='{self.master()}/1'][data-a=version]")
        self.runs(p, "1", 2.5)
        steps = p.evaluate("heard.map(x => [x[0] / 1000, x[1].t, x[1].version, x[1].playing])")
        self.assertTrue(all(x[3] for x in steps))
        first = steps[0]
        for at, t, _, _ in steps:                                      # the song's clock runs with the wall clock, across the change
            self.assertAlmostEqual(t - first[1], at - first[0], delta=0.35, msg=str(steps))
        self.assertIn("1", {x[2] for x in steps})
        # what was chosen by hand stays chosen: back to v3 with Compare, and to v1 again
        p.click(".ls-side >> text=Compare with")
        n = self.runs(p)
        self.assertNotEqual((n["version"], n["remix"]), ("1", "Master"))
        p.click(".ls-side >> text=Back to")
        self.runs(p, "1")

    def test_versions_play_equally_loud_and_never_over_full_scale_and_it_can_be_switched_off(self):
        t = np.arange(20 * 44100) / 44100
        for n, amp in ((1, 0.25), (2, 0.8)):                             # 10 dB apart
            path = self.renders / "Pair" / f"Pair v{n}.wav"
            path.parent.mkdir(exist_ok=True)
            sf.write(str(path), amp * np.sin(2 * np.pi * 500 * t), 44100)
            os.utime(path, (time.time() - 100 + n,) * 2)
        before = {f.name: f.read_bytes() for f in (self.renders / "Pair").iterdir()}
        p = self.page()
        p.evaluate("""() => {                                            // what reaches the loudspeaker, before the volume slider
          const was = AudioNode.prototype.connect;
          AudioNode.prototype.connect = function (to, ...more) {
            if (to === this.context.destination) { const a = window.tap = this.context.createAnalyser(); a.fftSize = 8192; was.call(this, a); }
            return was.call(this, to, ...more); };
          window.topNow = () => { const b = new Float32Array(8192); tap.getFloatTimeDomainData(b); return Math.max(...b.map(Math.abs)) / 0.81; }; }""")
        self.open(p, "Pair")
        if self.WEBKIT:
            return self.turned_down(p)
        c = self.ok("GET", "overview")["songs"][0]["slug"] + "/A"

        def heard(v):
            p.click(f"[data-c='{c}/{v}'][data-a=version]")
            self.runs(p, v, 0.3)
            p.wait_for_timeout(1700)
            return p.evaluate("topNow()")
        p.click(f"[data-c='{c}/1'][data-a=version]")
        p.wait_for_selector(".ls-db:has-text('dB')")
        p.evaluate("""() => { window.most = 0; setInterval(() => { most = Math.max(most, topNow()); }, 20); }""")
        two, one = heard("2"), heard("1")
        self.assertAlmostEqual(two, one, delta=0.02)
        self.assertAlmostEqual(one, 0.8, delta=0.05)                    # the quiet one is lifted as far as there is room
        self.assertLessEqual(p.evaluate("most"), 1.0)
        self.assertRegex(p.inner_text(".ls-side [data-a=even]"), r"Same loudness\s+\+\d+\.\d dB")
        p.click(".ls-side [data-a=even]")
        self.assertEqual(p.get_attribute(".ls-side [data-a=even]", "aria-pressed"), "false")
        self.assertAlmostEqual(heard("2"), 0.8, delta=0.03)
        self.assertAlmostEqual(heard("1"), 0.25, delta=0.02)
        self.show()
        p.wait_for_selector(".ls-side [data-a=even][aria-pressed=false]")
        self.assertEqual({f.name: f.read_bytes() for f in (self.renders / "Pair").iterdir()}, before)
        self.assertEqual(p.wrong, [])

    def turned_down(self, p):
        p.evaluate("""() => { const was = HTMLMediaElement.prototype.play; window.sounds = []; HTMLMediaElement.prototype.play = function () { sounds.push(this); return was.call(this); }; }""")
        c, seen = self.ok("GET", "overview")["songs"][0]["slug"] + "/A", {}
        for v in ("1", "2"):
            p.click(f"[data-c='{c}/{v}'][data-a=version]")
            self.runs(p, v, 0.3)
            p.wait_for_selector(".ls-db:has-text('dB')")
            p.wait_for_timeout(1700)
            seen[v] = p.evaluate("sounds.filter(a => !a.paused).map(a => a.volume)")
        self.assertEqual([len(x) for x in seen.values()], [1, 1])
        self.assertAlmostEqual(seen["1"][0], 0.81, delta=0.01)
        self.assertAlmostEqual(seen["2"][0], 0.81 * 0.25 / 0.8, delta=0.01)
        self.assertEqual(p.wrong, [])

    def test_a_file_the_browser_cannot_play_says_why(self):
        (self.renders / "Phone").mkdir()
        song = self.renders / "Phone" / "Idea.m4a"
        song.write_bytes(b"not music")
        os.utime(song, (time.time() - 60,) * 2)
        with mock.patch.object(AUC, "find_ffmpeg", return_value=None), mock.patch.object(LA, "AFCONVERT", str(self.root / "none")):
            p = self.page()
            p.click("[aria-label='Play Phone']")
            p.wait_for_selector("#ls-toast:has-text('needs FFmpeg')")
        self.assertFalse(p.evaluate("Listening.playing()"))

    def master(self, title="Night Drive"):
        """slug/letter of that song's master."""
        song = next(s for s in self.ok("GET", "overview")["songs"] if s["title"] == title)
        return song["slug"] + "/" + next(r["letter"] for r in song["remixes"] if r["name"] == "Master")

    def test_the_music_goes_on_when_the_zone_moves_or_goes_away(self):
        self.library()
        p = self.page()
        p.click(".ls-song >> nth=0 >> .ls-row button >> nth=0")
        t = self.runs(p, past=0.4)["t"]
        p.evaluate("Listening.mount(document.getElementById('two'), {compact: true})")
        self.assertEqual(p.locator("#two .ls").count(), 1)
        self.assertEqual(p.locator(".ls").count(), 1)
        t = self.runs(p, past=t + 0.3)["t"]
        p.evaluate("Listening.unmount()")
        self.assertEqual(p.locator(".ls").count(), 0)
        self.runs(p, past=t + 0.3)
        p.click(".ls-bar [aria-label=Pause]")
        self.assertFalse(p.evaluate("Listening.playing()"))
        self.assertTrue(p.evaluate("Listening.play('paper-boats')"))
        self.assertEqual(self.runs(p)["song"], "Paper Boats")
        p.evaluate("Listening.pause()")
        self.assertFalse(self.now(p)["playing"])
        gaps = p.evaluate("(() => { const a = heard.filter(x => x[1] && x[1].playing).map(x => x[0]); return a.length / ((a[a.length - 1] - a[0]) / 1000); })()")
        self.assertLess(gaps, 9)

    def test_radio_goes_on_with_the_next_song_and_the_buttons_and_loop_work(self):
        self.library()
        p = self.page(mode="radio")
        p.click(".ls-side [aria-label=Play]")
        first = self.runs(p)["song"]
        p.evaluate("(() => { const s = document.querySelector('.ls-side [data-seek]'); s.value = s.max - 0.6; s.dispatchEvent(new Event('input', {bubbles: true})); s.dispatchEvent(new Event('change', {bubbles: true})); })()")
        p.wait_for_function("s => { const n = Listening.now(); return n.playing && n.song !== s; }", arg=first)
        second = self.now(p)
        self.assertLess(second["t"], 2)
        p.click(".ls-side [aria-label=Previous]")
        p.wait_for_function("s => Listening.now().song === s", arg=first)
        p.click("[aria-label='Loop is off']")
        p.click("[aria-label='Loop all songs']")
        p.click("[aria-label='Loop this song']")
        p.click("[aria-label='Loop is off']")
        p.click("[aria-label='Shuffle']")
        self.assertEqual(p.get_attribute("[aria-label='Shuffle']", "aria-pressed"), "true")
        self.assertEqual(self.now(p)["song"], first)
        seen = set()
        for _ in range(4):
            seen.add((self.now(p)["song"], self.now(p)["remix"]))
            before = self.now(p)
            p.click(".ls-side [aria-label=Next]")
            p.wait_for_function("b => { const n = Listening.now(); return n.song !== b.song || n.remix !== b.remix; }", arg=before)
        self.assertEqual(len(seen), 4)
        if self.WEBKIT:
            self.assertEqual(p.locator(".ls-meter").count(), 0)
            return
        lit = p.evaluate("""async () => { await new Promise(r => setTimeout(r, 400)); const c = document.querySelector('.ls-meter'), g = c.getContext('2d').getImageData(2, 0, 1, 27).data; return [5, 21].map(y => [...g.slice(y * 4, y * 4 + 3)]); }""")
        self.assertEqual(lit, [[245, 166, 35]] * 2)

    def test_the_meter_rests_when_someone_wants_less_motion(self):
        self.library()
        p = self.page(mode="radio", reduced_motion="reduce")
        self.assertEqual(p.locator(".ls-meter").count(), 0)

    # ------------------------------------------------------------ feedback
    def test_stars_and_the_place_are_still_there_after_a_reload(self):
        self.library()
        p = self.page()
        self.open(p)
        v = f"{self.master()}/3"
        p.click(f"[data-a=version][data-c='{v}']")
        self.runs(p, past=1.0)
        p.click(f".ls-list [data-c='{v}/4']")
        p.wait_for_function("Listening.now().rating === 4")
        p.click(".ls-bar [aria-label=Pause]")
        at = self.now(p)["t"]
        p.wait_for_timeout(200)
        self.show()
        p.wait_for_function("Listening.now()")
        n = self.now(p)
        self.assertEqual((n["version"], n["rating"], n["playing"]), ("3", 4, False))
        self.assertAlmostEqual(n["t"], at, delta=0.3)
        self.assertEqual(p.get_attribute(".ls-bar .ls-stars", "aria-label"), "Rated 4 of 5 stars")
        p.click(".ls-bar [aria-label=Play]")
        self.assertGreater(self.runs(p, past=at)["t"], at)
        p.click(".ls-pills >> text=4–5★")
        self.assertEqual(p.locator(".ls-song").count(), 1)
        p.click(".ls-bar [aria-label='4 stars']")                       # the same star again takes them away
        p.wait_for_function("Listening.now().rating === null")
        p.click(".ls-pills >> text=Has notes")
        p.click("text=Show all songs")
        p.fill("[data-q]", "boats")
        self.assertEqual(p.locator(".ls-song").count(), 1)
        self.assertEqual(p.evaluate("document.activeElement.dataset.q"), "")

    def test_a_note_keeps_its_second_and_a_click_on_it_goes_there(self):
        self.library()
        p = self.page()
        p.evaluate("([s, l]) => Listening.play(s, l, 'v3', 4)", self.master().split("/"))
        self.runs(p, past=4.1)
        p.click(".ls-draft")
        p.keyboard.type("t")
        at = self.now(p)["t"]
        p.keyboard.type("oo loud 1 2 3 ")                              # digits and spaces are text here, not stars and Pause
        self.assertTrue(p.evaluate("Listening.playing()"))
        self.assertIsNone(self.now(p)["rating"])
        self.runs(p, past=at + 1)
        p.click("text=Add note")
        p.wait_for_selector(".ls-notes li")
        self.assertEqual(p.inner_text(".ls-notes li p"), "too loud 1 2 3")
        note = self.ok("GET", f"comments/{self.master()}/3")["comments"][0]
        self.assertAlmostEqual(note["t"], at, delta=0.4)
        p.click(".ls-bar [aria-label=Pause]")
        p.evaluate("Listening.play(null)")
        p.keyboard.press("Tab")
        self.runs(p, past=at + 1)
        p.click(".ls-at")
        p.wait_for_function("t => Math.abs(Listening.now().t - t) < 1", arg=note["t"])
        p.click("[aria-label='Delete this note']")
        p.click(".ls-notes >> text=Delete")
        p.wait_for_selector(".ls-notes li", state="detached")

    def test_a_spoken_note_is_kept_with_its_second_and_can_be_heard(self):
        self.library()                                                 # the browser's own test microphone: beeps, no person
        p = self.page(permissions=["microphone"])
        p.evaluate("([s, l]) => Listening.play(s, l, '3', 3)", self.master().split("/"))
        self.runs(p, past=3.1)
        p.click(".ls-side >> text=Speak")
        p.wait_for_selector("[data-spoken]:text('0:01')")
        self.assertTrue(p.evaluate("Listening.playing()"))
        p.click(".ls-side >> text=Stop")
        p.wait_for_selector(".ls-notes [aria-label='Hear the recording']")
        note = self.ok("GET", f"comments/{self.master()}/3")["comments"][0]
        self.assertAlmostEqual(note["t"], 3.3, delta=0.8)
        self.assertIn("Spoken note", note["text"])
        status, _, sound = self.raw("GET", "voice/" + note["voice"])
        self.assertEqual(status, 200)
        self.assertGreater(len(sound), 500)
        p.click("[aria-label='Hear the recording']")
        p.wait_for_selector("[aria-label='Stop the recording']")
        p.wait_for_selector("[aria-label='Hear the recording']")        # it ended by itself
        self.assertEqual(p.locator("#ls-toast.ls-err").count(), 0)

    def test_it_works_on_the_apps_own_page_with_its_security_rules(self):
        self.library()
        c = self.browser.new_context(viewport={"width": 1440, "height": 900})
        self.contexts.append(c)
        p = c.new_page()
        refused = []
        p.on("console", lambda m: refused.append(m.text) if "Content Security Policy" in m.text else None)
        p.goto(f"http://127.0.0.1:{self.port}/")
        p.click("header button.tab[data-view=listening]")              # the first start's guide in the chat is no obstacle
        p.click("#ws-lz .ls-song >> nth=0 >> .ls-row button >> nth=0")
        for good in (lambda n: n["playing"] and n["t"] > 0.5, lambda n: n["rating"] == 5):      # wait_for_function is what the rules forbid
            for _ in range(100):
                if good(self.now(p) or {"playing": False, "rating": None}):
                    break
                p.wait_for_timeout(100)
            self.assertTrue(good(self.now(p)), self.now(p))
            if self.now(p)["rating"] is None:
                p.click("#ws-lz .ls-side [aria-label='5 stars']")
        self.assertEqual(p.evaluate("getComputedStyle(document.querySelector('#ws-lz .ls-song .ls-openb')).display"), "flex")
        self.shot(p, "real-page")
        self.assertEqual(refused, [])

    def test_approve_and_make_default_can_be_taken_back_and_no_file_changes(self):
        self.library()
        files = {f: f.read_bytes() for f in self.root.rglob("*.wav")}
        p = self.page()
        was = next(r for s in self.ok("GET", "overview")["songs"] for r in s["remixes"] if r["name"] == "Master")["default"]
        p.evaluate("([s, l]) => Listening.play(s, l, '1')", self.master().split("/"))
        self.runs(p, "1")
        p.click("text=Make default")
        p.wait_for_selector("#ls-toast >> text=plays first")
        p.click("#ls-toast >> text=Undo")
        p.wait_for_function("t => document.querySelector('#ls-toast').textContent.includes(t)", arg=f"Version {was} plays first")
        self.assertTrue(p.evaluate("Listening.playing()"))
        self.assertEqual({f: f.read_bytes() for f in self.root.rglob("*.wav")}, files)

    # ------------------------------------------------------------ the same decision in HypnoDAW
    def test_hypnodaw_says_that_a_version_waits_and_the_decision_is_made_there(self):
        self.library()
        slug, letter = self.master().split("/")
        job = self.ok("POST", "jobs", {"kind": "fix", "slug": slug, "letter": letter, "version": "3", "note": "Less bass"})["job"]
        self.desk.add(job["id"], str(tone(self.root / "agent" / "new.wav", 12, 500)))
        self.desk.done(job["id"])
        p = self.page(bar=False)
        p.goto(f"http://127.0.0.1:{self.port}/daw/")
        p.wait_for_selector("#hxWaiting >> text=A new version waits for your OK", timeout=20000)
        self.assertIn("version 4", p.inner_text("#hxWaiting"))
        self.shot(p, "daw-card")
        p.click("#hxWaiting >> text=Listen and decide")
        p.wait_for_selector("#listenOverlay .ls-now >> text=Waiting for your OK")
        self.assertFalse(p.evaluate("Listening.playing()"))           # nothing sounds before Play
        self.assertTrue(p.evaluate("HX.modalOpen()"))
        self.assertEqual(p.locator("#listenOverlay .ls-now >> text=/^Compare with/").count(), 1)
        self.shot(p, "daw-window")
        p.click("#listenOverlay .ls-now >> text=Send back with a note")
        p.keyboard.type("More air")
        self.assertEqual(p.input_value("#listenOverlay #ls-box textarea"), "More air")
        p.keyboard.press("Escape")                                    # closes the box, not the window
        self.assertEqual((p.locator("#ls-box").count(), p.is_visible("#listenOverlay")), (0, True))
        p.click("#listenOverlay .ls-now >> text=Not this one")
        p.wait_for_selector("#listenOverlay #ls-toast >> text=does not play by itself")
        self.assertEqual(self.ok("GET", "waiting")["waiting"], [])
        p.click("#listenOverlay #ls-toast >> text=Undo")
        p.wait_for_selector("#listenOverlay .ls-now >> text=Waiting for your OK")
        p.click("#listenOverlay .ls-now >> text=Approve")
        p.wait_for_selector("#listenOverlay #ls-toast >> text=approved")
        p.keyboard.press("Escape")
        self.assertFalse(p.is_visible("#listenOverlay"))
        p.wait_for_function("document.getElementById('hxWaiting').hidden")
        self.assertEqual(self.ok("GET", "waiting")["waiting"], [])
        self.assertEqual(p.wrong, [])

    # ------------------------------------------------------------ orders
    def test_an_order_is_sent_while_the_music_plays_and_its_result_is_one_click_away(self):
        self.library()
        self.program = "t3"                                            # it is on this computer, but may not be started
        p = self.page()
        p.evaluate("([s, l]) => Listening.play(s, l, '3', 2)", self.master().split("/"))
        self.runs(p, past=2.2)
        p.evaluate("Listening.openSendJob({kind: 'fix', note: 'Less bass', t: 2.5})")
        self.assertIn("off", p.inner_text("#ls-box .ls-agent"))
        self.assertTrue(p.is_checked("[data-boxt]"))
        self.assertEqual(p.input_value("#ls-box textarea"), "Less bass")
        p.keyboard.type(" please, 5 dB")
        p.click("#ls-box >> text=Send >> nth=-1")
        p.wait_for_selector("[data-job]")
        self.assertTrue(p.evaluate("Listening.playing()"))
        self.assertIsNone(self.now(p)["rating"])
        self.assertIn("waits", p.inner_text("[data-job]"))
        job = self.ok("GET", "jobs")["jobs"][0]
        self.assertEqual((job["status"], job["note"]), ("pending", "At 0:02: Less bass please, 5 dB"))
        self.fine(p, "order-waits")
        self.desk.add(job["id"], str(tone(self.root / "agent" / "new.wav", 12, 500)))
        self.desk.done(job["id"])
        p.click("[data-job] >> text=Play new v4", timeout=20000)
        self.assertEqual(self.runs(p, "4")["remix"], "Master")
        self.assertGreaterEqual(p.evaluate("orders"), 2)
        self.assertEqual(p.locator("[data-job]").count(), 0)
        p.click(".ls-side >> text=Approve")
        p.wait_for_selector("#ls-toast >> text=approved")
        self.assertIn("Approved", p.inner_text(".ls-side"))
        p.click("#ls-toast >> text=Undo")
        p.wait_for_selector(".ls-side >> text=Waiting for your OK")

    def test_the_agent_can_be_switched_on_from_the_order_box_with_a_folder(self):
        self.library()
        self.program = "t3"
        with mock.patch.object(picker, "open_folder", return_value=None), mock.patch.object(picker, "available", return_value=True), \
                mock.patch.object(RD.Desk, "_run", return_value="thread-1") as run:
            p = self.page()
            p.evaluate("Listening.play()")
            self.runs(p)
            p.evaluate("Listening.openSendJob({kind: 'next', note: 'Slower'})")
            with p.expect_response("**/api/remix/agent"):               # the folder window was closed again: it stays off
                p.click("#ls-box >> text=Turn it on and choose")
            self.assertFalse(self.desk.switches()["agent"])
            picker.open_folder.return_value = str(self.project)
            p.click("#ls-box >> text=Turn it on and choose")
            p.wait_for_selector("#ls-box >> text=starts right away")
            self.assertIn("project", p.inner_text("#ls-box .ls-agent"))
            self.assertEqual(p.input_value("#ls-box textarea"), "Slower")
            self.fine(p, "order-agent-on")
            p.click("#ls-box >> text=Send >> nth=-1")
            p.wait_for_selector("[data-job][data-status=claimed]", timeout=20000)
            self.assertEqual(run.call_count, 1)
            self.desk.progress(self.ok("GET", "jobs")["jobs"][0]["id"], "Listening to the chorus")
            p.wait_for_selector("text=Listening to the chorus", timeout=20000)
            self.fine(p, "order-works")

    def test_an_order_needs_words_and_can_be_taken_back(self):
        self.library()
        p = self.page("phone")
        p.click(".ls-song >> nth=0 >> .ls-row button >> nth=0")
        self.runs(p)
        p.click(".ls-bar >> text=Send to fix")
        p.click("#ls-box >> text=Send >> nth=-1")
        self.assertIn("Write what to change", p.inner_text("#ls-box [role=alert]"))
        self.fine(p, "phone-order-empty")
        p.fill("#ls-box textarea", "Warmer")
        p.click("#ls-box >> text=Send >> nth=-1")
        self.assertIn("was not found", p.inner_text("[data-job]"))       # so there is no switch to offer
        self.assertEqual(p.locator("[data-job] >> text=Switch it on").count(), 0)
        p.click("[data-job] >> text=Take it back")
        p.wait_for_selector("[data-job]", state="detached")
        self.assertEqual(self.ok("GET", "jobs")["jobs"], [])

    # ------------------------------------------------------------ keys and screen readers
    def test_keys(self):
        self.library()
        p = self.page()
        p.evaluate("([s, l]) => Listening.play(s, l, '3', 1)", self.master().split("/"))
        self.runs(p, past=1.1)
        p.evaluate("document.activeElement.blur()")
        p.keyboard.press("Space")
        p.wait_for_function("!Listening.playing()")
        at = self.now(p)["t"]
        p.keyboard.press("ArrowRight")
        self.assertAlmostEqual(self.now(p)["t"], at + 5, delta=0.2)
        p.keyboard.press("ArrowLeft")
        self.assertAlmostEqual(self.now(p)["t"], at, delta=0.2)
        p.keyboard.press("5")
        p.wait_for_function("Listening.now().rating === 5")
        p.keyboard.press("0")
        p.wait_for_function("Listening.now().rating === null")
        p.keyboard.press("Space")
        self.runs(p)
        p.focus(".ls-bar [aria-label=Pause]")
        p.keyboard.press("Space")                                      # once: the button's own press, not both
        p.wait_for_function("!Listening.playing()")
        self.assertEqual(p.evaluate("document.activeElement.getAttribute('aria-label')"), "Play")
        p.focus(".ls-openb")
        p.keyboard.press("ArrowDown")
        self.assertTrue(p.evaluate("document.activeElement.matches('.ls-list .ls-step')"))

    def test_every_control_has_a_name_and_the_tab_key_reaches_it(self):
        self.library()
        p = self.page()
        self.open(p)
        p.click(".ls-v button[aria-label^='Play']")
        self.runs(p)
        self.assertEqual(p.evaluate("""() => [...document.querySelectorAll('.ls button,.ls input,.ls textarea,.ls-bar button,.ls-bar input')]
          .filter(n => n.getClientRects().length && !((n.getAttribute('aria-label') || n.textContent).trim())).map(n => n.outerHTML)"""), [])
        double = p.evaluate("(() => { const k = [...document.querySelectorAll('.ls [data-k]')].map(n => n.dataset.k); return k.filter((x, i) => k.indexOf(x) !== i); })()")
        self.assertEqual(double, [])
        p.evaluate("document.body.tabIndex = -1; document.body.focus()")
        seen, want = set(), p.evaluate("[...document.querySelectorAll('.ls button,.ls input,.ls textarea,.ls-bar button,.ls-bar input')].filter(n => n.getClientRects().length && !n.disabled).length")
        for _ in range(want):
            p.keyboard.press("Alt+Tab" if self.WEBKIT else "Tab")      # on a Mac, WebKit's Tab alone goes to text fields
            k = p.evaluate("""() => { const a = document.activeElement, s = getComputedStyle(a); return [a.closest('.ls-bar') ? 'bar' : 'zone', a.dataset.k, s.outlineStyle, parseFloat(s.outlineWidth)]; }""")
            self.assertEqual(k[2], "solid", k)
            self.assertGreaterEqual(k[3], 2, k)
            seen.add((k[0], k[1]))
        self.assertEqual(len(seen), want)


@unittest.skipUnless(HAVE and "webkit" in os.environ.get("HX_UI_ENGINES", ""), "WebKit is not asked for (HX_UI_ENGINES)")
class ZoneInWebKit(Zone):
    """What the installed app's window on a Mac is made of, and what differs there: how a song plays, and how controls look."""
    WEBKIT = True

    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.webkit.launch(headless=True)


for _name in [n for n in vars(Zone) if n.startswith("test_") and n not in (
        "test_nothing_is_cut_off_or_covered_at_any_size", "test_another_version_of_the_same_song_goes_on_at_the_same_second",
        "test_versions_play_equally_loud_and_never_over_full_scale_and_it_can_be_switched_off", "test_radio_goes_on_with_the_next_song_and_the_buttons_and_loop_work",
        "test_stars_and_the_place_are_still_there_after_a_reload", "test_every_control_has_a_name_and_the_tab_key_reaches_it")]:
    setattr(ZoneInWebKit, _name, None)      # the same there: once is enough


if __name__ == "__main__":
    unittest.main()
