"""Real-browser check of Share with bandmates (Share & Mobile Collab) in the DAW.

On the real app server (isolated home), in Playwright's Chromium: a Studio Wi-Fi link is made, a bandmate leaves a note
and the page is loaded again. The panel shows the same link, its QR code and the note, not an empty form.
A song that follows its playing is shared too: on the phone page and on the collab site's desktop page (when that site is
checked out: HYPNOMIX_COLLAB_SITE) the bars, the jumps, the loop and the click are where HypnoDAW's own ruler has them."""
from __future__ import annotations

import json
import mimetypes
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
class CollabPanelBrowser(unittest.TestCase):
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

    def test_the_link_is_still_there_after_the_page_is_loaded_again(self) -> None:
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        try:
            page.goto(f"{self.srv.base}/daw/", wait_until="domcontentloaded")
            page.wait_for_function("() => window.HX && HX.collab && HX.S && HX.S.session && HX.S.session.name", timeout=30000)
            page.evaluate("() => { HX.collab.open(); }")
            made = page.evaluate("async () => { await HX.collab.shareNow({ mode: 'lan', withoutSound: true, hostNote: 'Bar 5' }); return HX.collab.getState(); }")
            self.assertTrue(made["mobileUrl"], made["lastError"])
            sid = made["sessionId"]
            page.evaluate("""(id) => fetch(`/api/daw/collab/sessions/${id}/comments`, { method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-Hypnomix': window.HX_TOKEN },
                body: JSON.stringify({ author: 'Mia', text: 'Louder here', timeSec: 3 }) }).then((r) => r.json())""", sid)
            page.close()
            page = ctx.new_page()
            page.goto(f"{self.srv.base}/daw/", wait_until="domcontentloaded")
            page.wait_for_function("() => window.HX && HX.collab && HX.S && HX.S.session && HX.S.session.name", timeout=30000)
            page.evaluate("() => { HX.collab.open(); }")
            page.wait_for_selector("#hxCollabQr .hx-collab-url", timeout=8000)
            self.assertEqual(page.evaluate("HX.collab.getState().mobileUrl"), made["mobileUrl"])
            self.assertEqual(page.locator("#hxCollabQr svg").count(), 1)
            self.assertIn("Louder here", page.locator("#hxCollabComments").inner_text())
            self.assertEqual(page.locator("#hxCollabHostNote").input_value(), "Bar 5")
        finally:
            ctx.close()

    def test_the_panel_lets_go_of_the_link_when_another_song_is_opened(self) -> None:
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        try:
            page.goto(f"{self.srv.base}/daw/", wait_until="domcontentloaded")
            page.wait_for_function("() => window.HX && HX.collab && HX.S && HX.S.session && HX.S.session.name", timeout=30000)
            page.evaluate("() => { HX.S.session.name = 'River'; HX.collab.open(); }")
            sid = page.evaluate("""async () => { await HX.collab.shareNow({ mode: 'lan', withoutSound: true, hostNote: 'Bar 5' });
                HX.emit('session'); return HX.collab.getState().sessionId; }""")
            self.assertTrue(sid, "the same song read again keeps its link")
            page.evaluate("() => { HX.S.session.name = 'Hills'; HX.emit('session'); }")
            self.assertEqual(page.evaluate("HX.collab.getState().sessionId"), "")
            self.assertEqual(page.evaluate("HX.collab.getState().mobileUrl"), "")
            page.evaluate("() => { HX.S.session.name = 'River'; HX.collab.close(); HX.collab.open(); }")
            page.wait_for_function("(id) => HX.collab.getState().sessionId === id", arg=sid, timeout=8000)
        finally:
            ctx.close()

    # A 0.8 s lead-in (a bar 1 of one beat), then 60 bars between 90 and 98 BPM, on the ruler of the open song
    PLAYED_SONG = """() => {
      const tempos = [{ bbt: { bar: 1, beat: 1 }, bpm: 75, ramped: false }];
      for (let i = 0; i < 60; i++) tempos.push({ bbt: { bar: i + 2, beat: 1 }, bpm: 94 + 4 * Math.sin(i * 1.7), ramped: false });
      tempos.push({ bbt: { bar: 62, beat: 1 }, bpm: 94, ramped: false });
      HX.S.session.tempo = 75; HX.S.session.meter = [4, 4];
      HX.grid.set({ tempos, meters: [{ bar: 1, divisionsPerBar: 1, noteValue: 4 }, { bar: 2, divisionsPerBar: 4, noteValue: 4 }] });
      return null; }"""
    # where the ruler has the start, the middle and the end: every beat of three bars, and where the ruler says it is
    RULER = """() => [1, 2, 3, 30, 31, 32, 59, 60, 61].flatMap((bar) => {
      const tm = HX.grid.get(), m = tm.meterAtBar(bar), out = [];
      for (let d = 0; d < m.divisionsPerBar; d++) {
        const sec = tm.beatToSec(tm.barToBeat(bar) + d * m.divQ), at = HX.grid.where(HX.secToBeats(sec + 0.004));
        out.push({ bar, sec, shown: at.bar + '.' + at.beat });
      }
      return out; })"""
    # the clicks a guest page plays from a second on, in seconds of the song
    CLICKS = """async (from) => {
      const e = window.guest, heard = [], real = e._scheduleClick;
      e._scheduleClick = (when) => heard.push(when - e.playStartCtxTime + e.playStartOffsetSec);
      e.clickEnabled = true;
      await e.play(from); await new Promise((r) => setTimeout(r, 2200)); e.stop();
      e._scheduleClick = real;
      return heard; }"""

    def _on_the_ruler(self, page, ruler, bar_text) -> None:
        """The open guest page (its engine is window.guest) against HypnoDAW's ruler."""
        page.evaluate("() => { window.guest.durationSec = 1000; }")   # no sound was shared, and nobody seeks past the end
        for at in ruler:
            page.evaluate("(sec) => window.guest.seek(sec)", at["sec"] + 0.004)
            self.assertEqual(page.evaluate(bar_text), at["shown"])
            page.evaluate("(sec) => window.guest.seek(sec)", max(0, at["sec"] - 0.004))
            self.assertEqual(page.evaluate(bar_text) == at["shown"], at["sec"] == 0, "not before the beat")
        starts = [a for a in ruler if a["shown"].endswith(".1")]
        for at in starts:
            self.assertAlmostEqual(page.evaluate("(bar) => window.guest.barToSec(bar)", at["bar"]), at["sec"], delta=0.001)
        page.locator("body").click(position={"x": 2, "y": 2})
        for first in (0, 9, 21):                                # the start, the middle and the end of the song
            heard = page.evaluate(self.CLICKS, ruler[first]["sec"])
            self.assertGreaterEqual(len(heard), 3)
            for got, want in zip(heard, ruler[first:]):
                self.assertAlmostEqual(got, want["sec"], delta=0.005)

    def _open_guest(self, page, address, script) -> None:
        def with_engine(route) -> None:
            res = route.fetch()
            route.fulfill(response=res, body=res.text() + "\nwindow.guest = engine;")
        if script:
            page.route(script, with_engine)
        page.goto(address, wait_until="domcontentloaded")
        page.wait_for_function("() => window.guest && window.guest.tempoMap", timeout=15000)

    def test_a_song_that_follows_its_playing_has_the_same_bars_on_the_guests_pages(self) -> None:
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900}, service_workers="block")
        page = ctx.new_page()
        try:
            page.goto(f"{self.srv.base}/daw/", wait_until="domcontentloaded")
            page.wait_for_function("() => window.HX && HX.collab && HX.S && HX.S.session && HX.S.session.name", timeout=30000)
            page.evaluate("() => { HX.S.session.name = 'Played'; HX.collab.open(); }")
            page.evaluate(self.PLAYED_SONG)
            ruler = page.evaluate(self.RULER)
            self.assertEqual([ruler[0]["shown"], ruler[1]["shown"], round(ruler[1]["sec"], 6)], ["1.1", "2.1", 0.8])
            made = page.evaluate("async () => { await HX.collab.shareNow({ mode: 'lan', withoutSound: true }); return HX.collab.getState(); }")
            self.assertTrue(made["mobileUrl"], made["lastError"])

            phone = ctx.new_page()
            # AppServer binds 127.0.0.1, whereas LAN mode advertises the host's LAN IP (blocked by macOS Firewall on self-hosted runners).
            guest_url = self.srv.base + "/" + made["mobileUrl"].split("://", 1)[1].split("/", 1)[1]
            self._open_guest(phone, guest_url, "**/mobile.js")
            self.assertEqual(phone.locator("#mInfoBpm").text_content(), "about 94 BPM")
            self.assertEqual(phone.locator("#mInfoSig").text_content(), "4/4")
            self._on_the_ruler(phone, ruler, "() => document.getElementById('mBar').textContent.replace('Bar ', '')")
            phone.evaluate("""() => { const s = document.getElementById('mLoopStartBar'), e = document.getElementById('mLoopEndBar');
                s.value = 30; e.value = 32; e.dispatchEvent(new Event('change')); }""")
            loop = phone.evaluate("() => [window.guest.loopStartSec, window.guest.loopEndSec]")
            for got, bar in zip(loop, (30, 32)):
                self.assertAlmostEqual(got, next(a["sec"] for a in ruler if a["bar"] == bar), delta=0.001)

            # a bandmate's note at 40 s: the click on it puts HypnoDAW's playhead at 40 s
            sent = page.evaluate("""async (id) => {
                await fetch(`/api/daw/collab/sessions/${id}/comments`, { method: 'POST',
                  headers: { 'Content-Type': 'application/json', 'X-Hypnomix': window.HX_TOKEN },
                  body: JSON.stringify({ author: 'Mia', text: 'Louder here', timeSec: 40 }) });
                HX.collab.close(); HX.collab.open(); }""", made["sessionId"])
            self.assertIsNone(sent)
            page.wait_for_selector("#hxCollabComments [data-jump-sec]", timeout=8000)
            self.assertAlmostEqual(page.evaluate("""() => { let sec; const real = HX.locate; HX.locate = (b) => { sec = HX.beatsToSec(b); };
                document.querySelector('#hxCollabComments [data-jump-sec]').click(); HX.locate = real; return sec; }"""), 40, delta=0.001)

            site = os.environ.get("HYPNOMIX_COLLAB_SITE")
            if not site:
                return                                          # the desktop guest page is in another repository
            session = page.evaluate("(id) => fetch(`/api/daw/collab/sessions/${id}`, { headers: { 'X-Hypnomix': window.HX_TOKEN } }).then((r) => r.json())",
                                    made["sessionId"])["session"]
            public = Path(site) / "public"

            def serve(route) -> None:
                host, _, path = route.request.url.split("?")[0].partition("//")[2].partition("/")
                path = "/" + path if host == "collab.test" else "/not-here"        # nothing is asked of the internet
                file = public / (path.strip("/") or "index.html")
                if path.startswith("/api/"):
                    route.fulfill(content_type="application/json", body=json.dumps({"session": session, "peers": [], "comments": []}))
                elif file.is_file():
                    text = file.read_text(encoding="utf-8") + ("\nwindow.guest = engine;" if file.name == "app.js" else "")
                    route.fulfill(content_type=mimetypes.guess_type(file.name)[0], body=text)
                else:
                    route.fulfill(status=404, body="")
            desk = ctx.new_page()
            desk.route("**/*", serve)
            self._open_guest(desk, "https://collab.test/?session=" + made["sessionId"], None)
            self.assertIn("about 94 BPM · 4/4", desk.locator("#session-stats").text_content())
            self.assertTrue(desk.locator("#bpm-input").is_disabled())
            self._on_the_ruler(desk, ruler, "() => document.getElementById('bar-display').textContent")
        finally:
            ctx.close()

    def test_a_steady_song_is_shared_with_its_own_time_signature_and_no_map(self) -> None:
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        sent = []
        page.on("request", lambda r: sent.append(r.post_data_json) if r.url.endswith("/collab/share") else None)
        try:
            page.goto(f"{self.srv.base}/daw/", wait_until="domcontentloaded")
            page.wait_for_function("() => window.HX && HX.collab && HX.S && HX.S.session && HX.S.session.name", timeout=30000)
            page.evaluate("() => { HX.S.session.name = 'Steady'; }")
            share = """async ([bpm, num, den, tempos]) => { HX.S.session.tempo = bpm; HX.S.session.meter = [num, den];
                HX.grid.set(tempos ? { tempos, meters: [{ bar: 1, divisionsPerBar: num, noteValue: den }] } : null);
                await HX.collab.shareNow({ mode: 'lan', withoutSound: true }); }"""
            page.evaluate(share, [93.5, 3, 4, None])
            page.evaluate(share, [120, 4, 4, [{"bbt": {"bar": 1, "beat": 1}, "bpm": 120, "ramped": False}]])
            page.evaluate(share, [90, 6, 8, None])
            page.evaluate(share, [120, 4, 4, [{"bbt": {"bar": 1, "beat": 1}, "bpm": 120, "ramped": False},
                                              {"bbt": {"bar": 5, "beat": 1}, "bpm": 60, "ramped": False}]])
            self.assertEqual([[s["bpm"], s["timeSigNum"], s["timeSigDen"], "tempoMap" in s] for s in sent[:2]],
                             [[93.5, 3, 4, False], [120, 4, 4, False]])
            self.assertEqual([sent[2]["bpm"], sent[2]["timeSigNum"], sent[2]["timeSigDen"], sent[2]["tempoMap"][0]],
                             [90, 6, 8, [0, 0, 90, 6, 8]])
            self.assertEqual(sent[3]["tempoMap"][:2], [[0, 0, 120, 4, 4], [8, 16, 60, 4, 4]])
            self.assertEqual(len(sent[3]["tempoMap"]), 3, "only where the tempo changes, and the end")
        finally:
            ctx.close()


if __name__ == "__main__":
    unittest.main()
