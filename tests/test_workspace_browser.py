"""The workspace of the app without HypnoDAW, in a real browser: layout at three window sizes, the divider, the menus and the
keyboard, a streamed answer with thinking and tool rows, following and scrolling away, Beginner and Advanced, the Listening
Zone's part of the message, a long conversation, and the whole guided setup with a stand-in AI. No network, no key, no sound."""
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from tests import _browserjob, _isolate
from tests import _chatfake as F

SHOTS = os.environ.get("HX_CHAT_SHOTS_DIR", "")
KEY = "AIzaSECRETsecret0123456789"

# The Listening Zone is another file with its own tests: this stands in for what the workspace needs of it.
LISTENING = """
window.Listening = (() => {
  let now = null; const said = [];
  return {said, mount(el, o) { said.push(['mount', !!o.advanced, !!o.compact]); el.innerHTML = '<div id="fake-lz">Zone ' + (o.advanced ? 'advanced' : 'beginner') + '</div>'; },
    unmount() { said.push(['unmount']); }, mountBar(el) { el.innerHTML = '<div id="fake-bar" style="height:56px">Player</div>'; el.firstChild.token = Math.random(); },
    now: () => now, playing: () => !!(now && now.playing), play() {}, pause() {}, refresh() {},
    openSendJob(o) { said.push(['job', o]); },
    set(n) { now = n; document.dispatchEvent(new CustomEvent('listening:now', {detail: n})); }};
})();
"""
NOW = {"slug": "demo", "letter": "A", "version": 2, "song": "Demo Song", "remix": "Remix A", "t": 84, "duration": 200, "rating": 3, "playing": True}

# Text that does not fit its box, parts that cover each other, and controls that something else lies on.
CLEAN = """() => {
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden'; };
  const bad = [], box = e => e.getBoundingClientRect(), name = e => (e.id || e.className || e.tagName) + ':' + (e.textContent || '').trim().slice(0, 24);
  if (document.documentElement.scrollWidth > innerWidth + 1) bad.push('the page is wider than the window');
  const btns = [...document.querySelectorAll('header button, #ws button')].filter(vis);
  btns.forEach(b => {
    const r = box(b), log = b.closest('#ws-log, #ws-listen, #ws-menu, #ws-panel');
    if (b.scrollWidth > b.clientWidth + 2 && getComputedStyle(b).textOverflow !== 'ellipsis' ) bad.push('cut off ' + name(b));
    const nav = b.closest('nav'); if (nav && r.right > nav.getBoundingClientRect().right + 1) bad.push('cut off by the bar ' + name(b));
    const row = b.closest('#ws-tray .ws-chips');           // on a phone this row is pushed sideways with the finger
    if (row && row.scrollWidth > row.clientWidth && getComputedStyle(row).overflowX === 'auto') return;
    if (r.left < -1 || r.right > innerWidth + 1) bad.push('outside ' + name(b));
    if (!log) {
      if (r.bottom > innerHeight + 1) bad.push('below the window ' + name(b));
      const at = document.elementFromPoint((r.left + r.right) / 2, (r.top + r.bottom) / 2);
      if (!at || !(b === at || b.contains(at))) bad.push('covered ' + name(b) + ' by ' + (at ? name(at) : 'nothing'));
    }
  });
  for (let i = 0; i < btns.length; i++) for (let j = i + 1; j < btns.length; j++) {
    const a = box(btns[i]), b = box(btns[j]);
    if (btns[i].contains(btns[j]) || btns[i].parentNode !== btns[j].parentNode) continue;
    if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1) bad.push('overlap ' + name(btns[i]) + ' / ' + name(btns[j]));
  }
  return bad;
}"""


@unittest.skipUnless(os.environ.get("HX_BROWSER_JOB") == "1", "Set HX_BROWSER_JOB=1 to run the real browser checks")
class WorkspaceBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw, cls.browser = _browserjob.start_chrome()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
        finally:
            cls.pw.stop()

    def setUp(self):
        from hypnomix.app import chat as CH, daw as DW, server as S, setup as SU
        from hypnomix.app import cli_provider as CP
        self.CH, self.SU = CH, SU
        self.td = tempfile.TemporaryDirectory(prefix="hypnomix-workspace-")
        self.clis = []
        self.daws = dict(live=False, reaper=False)
        home = Path(self.td.name)
        self.patches = [
            mock.patch.object(CH, "CONF", home / "ai.json"), mock.patch.object(SU, "STATE", home / "setup.json"),
            mock.patch.dict(DW.STATE, {"daw": False}),
            mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": str(home), "HYPNOMIX_HOME": str(home / "h")}),
            mock.patch.object(CP, "detect_clis", lambda *a, **k: [dict(c) for c in self.clis]),
            mock.patch.object(CP, "resolve_cli", lambda i, *a, **k: "/x/" + i),
            mock.patch.object(SU, "ollama_status", lambda *a: dict(found=False, running=False, models=[])),
            mock.patch.object(SU, "live_status", lambda: dict(installed=False, where="", ableton=self.daws["live"], teach_ready=False)),
            mock.patch.object(SU, "reaper_status", lambda: dict(found=self.daws["reaper"], running=False)),
        ]
        for p in self.patches:
            p.start()
        self.addCleanup(self._down)
        _isolate.fresh_chat()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), None)
        self.srv.RequestHandlerClass = S.make_handler(self.srv.server_address[1])
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def _down(self):
        for c in self.browser.contexts:
            c.close()
        self.srv.shutdown()
        self.srv.server_close()
        _isolate.fresh_chat()
        for p in reversed(self.patches):
            p.stop()
        self.td.cleanup()

    # ---------------------------------------------------------------- helpers
    def ready(self, provider="openai"):
        """Somebody who set everything up earlier."""
        self.CH.update_settings(F.SETTINGS[provider])
        self.SU.save(dict(done=True, version=self.SU.VERSION))

    def ai(self, *calls):
        s = F.Script(list(calls))
        for p in s.patches():
            p.start()
            self.addCleanup(p.stop)
        return s

    def open(self, size=(1440, 900), path="/", listening=True, **ctx):
        c = self.browser.new_context(viewport={"width": size[0], "height": size[1]}, **ctx)
        page = c.new_page()
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.route("**/listening.js", lambda r: r.fulfill(status=200, content_type="text/javascript", body=LISTENING) if listening
                   else r.fulfill(status=404, content_type="application/json", body="{}"))
        page.goto(self.base + path, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_function("() => typeof WS !== 'undefined' && WS && WS.chat() && WS.chat().loaded() && WS.guide", timeout=20000)
        return page

    def shot(self, page, name):
        if SHOTS:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            page.wait_for_timeout(150)
            page.screenshot(path=str(Path(SHOTS) / f"{name}.png"))

    def clean(self, page, where):
        self.assertEqual(page.evaluate(CLEAN), [], where)

    def say(self, page, text):
        page.fill("#ctext", text)
        page.press("#ctext", "Enter")

    def idle(self, page):
        page.wait_for_function("() => !WS.chat().store.busy && !document.querySelector('.ws-text.live')", timeout=20000)

    # ---------------------------------------------------------------- the page
    def test_opens_on_the_workspace_and_fits_at_every_size(self):
        self.ready()
        for size, shows in (((1440, 900), "split"), ((1280, 800), "split"), ((390, 844), "chat")):
            for mode in ("beginner", "advanced"):
                with self.subTest(size=size, mode=mode):
                    page = self.open(size)
                    page.evaluate("m => { WS.setMode(m); Listening.set(%s); }" % json.dumps(NOW), mode)
                    page.wait_for_timeout(200)
                    self.assertEqual(page.evaluate("document.querySelector('#ws').dataset.shows"), shows)
                    self.assertTrue(page.is_visible("#ctext") and page.is_visible("#fake-bar"))
                    self.clean(page, f"{size} {mode}")
                    self.shot(page, f"ws-{size[0]}-{mode}")
                    page.click("#ws-more")
                    self.assertTrue(page.is_visible("#ws-menu"))
                    r = page.evaluate("(() => { const r = document.querySelector('#ws-menu').getBoundingClientRect(); return [r.left, r.right, r.bottom]; })()")
                    self.assertTrue(r[0] >= 0 and r[1] <= size[0] and r[2] <= size[1], r)
                    self.assertTrue(page.evaluate("[...document.querySelectorAll('button.tab[data-setup]')].some(b => b.offsetParent)"))
                    self.shot(page, f"ws-{size[0]}-{mode}-more")
                    page.keyboard.press("Escape")
                    self.assertTrue(page.is_hidden("#ws-menu"))
                    self.assertEqual(page.evaluate("document.activeElement.id"), "ws-more")
                    self.assertEqual(self.errors, [])
                    page.context.close()

    def test_old_addresses_still_open_their_page_and_the_player_stays(self):
        self.ready()
        for h, view in (("#home", "home"), ("#prefs", "prefs"), ("#chat", "chat"), ("#wiki", "wiki"), ("#teach", "teach"), ("#live", "live"),
                        ("#tools", "tools"), ("#store", "store"), ("#create", "create"), ("#listening", "listening")):
            with self.subTest(h):
                page = self.open(path="/" + h)
                self.assertEqual(page.evaluate("S.view"), view)
                self.assertEqual(page.is_visible("#ws"), view in ("chat", "listening"))
                self.assertEqual(page.is_visible("#main"), view not in ("chat", "listening"))
                page.context.close()
        page = self.open()
        page.evaluate("n => Listening.set(n)", NOW)
        token = page.evaluate("document.querySelector('#fake-bar').token")
        for b in ("home", "listening", "chat"):
            page.click(f"header button.tab[data-view={b}]")
            page.wait_for_timeout(150)
            self.assertTrue(page.is_visible("#fake-bar"), b)
        self.assertEqual(page.evaluate("document.querySelector('#fake-bar').token"), token, "the player was drawn again: music would stop")
        page.click("header button.tab[data-view=home]")
        page.go_back()
        page.wait_for_function("S.view === 'chat'")

    def test_setup_address_and_button_still_open_setup(self):
        self.ready()
        page = self.open(path="/#setup")
        page.wait_for_selector("#su", timeout=8000)
        self.assertFalse(page.evaluate("WS.guiding()"))

    def test_teacher_mode_still_opens_the_app_on_its_lessons_but_after_the_guided_setup(self):
        self.CH.update_settings(F.SETTINGS["openai"])
        self.SU.save(dict(done=True, version=self.SU.VERSION, teach=True, teach_level="101", daw="reaper"))
        page = self.open()
        page.wait_for_function("() => S.view === 'teach'", timeout=8000)
        page.click("[data-view=chat]")                       # and the chat is one click away, and stays after a reload
        page.wait_for_selector("#ws-log", state="visible")
        page.reload(wait_until="domcontentloaded")
        page.wait_for_function("() => WS.guide && WS.guide.booted")
        page.wait_for_timeout(500)
        self.assertEqual(page.evaluate("S.view"), "chat")
        self.CH.CONF.unlink()
        self.SU.save(dict(done=False, teach=True, teach_level="101", daw="reaper"))
        page = self.open()
        page.wait_for_function("() => WS.guide && WS.guide.booted")
        page.wait_for_timeout(500)
        self.assertEqual((page.evaluate("S.view"), page.evaluate("WS.guiding()")), ("chat", True))
        self.assertEqual(self.errors, [])

    def test_divider_layouts_and_a_missing_listening_zone(self):
        self.ready()
        page = self.open()
        width = lambda: page.evaluate("document.querySelector('#ws-chat').getBoundingClientRect().width")
        page.focus("#ws-div")
        w0, v0 = width(), int(page.get_attribute("#ws-div", "aria-valuenow"))
        page.keyboard.press("ArrowLeft")
        self.assertEqual(int(page.get_attribute("#ws-div", "aria-valuenow")), v0 - 2)
        self.assertLess(width(), w0)
        b = page.locator("#ws-div").bounding_box()
        page.mouse.move(b["x"] + 4, 400)
        page.mouse.down()
        page.mouse.move(700, 400, steps=5)
        page.mouse.up()
        self.assertAlmostEqual(width(), 700, delta=12)
        page.evaluate("document.fonts.ready")
        page.click("[data-ws-lay=chat]")
        self.assertTrue(page.is_hidden("#ws-listen"))
        page.click("[data-ws-lay=listening]")
        self.assertTrue(page.is_hidden("#ws-chat") and page.is_visible("#fake-lz"))
        page.click("[data-ws-lay=split]")
        self.assertTrue(page.is_visible("#ws-chat") and page.is_visible("#fake-lz"))
        self.assertAlmostEqual(width(), 700, delta=12)
        page.reload(wait_until="domcontentloaded")
        page.wait_for_function("() => typeof WS !== 'undefined' && WS.chat() && WS.chat().loaded()")
        self.assertAlmostEqual(width(), 700, delta=12)
        gone = self.open(listening=False)
        gone.wait_for_selector(".ws-empty")
        self.assertTrue(gone.is_hidden("#ws-bar") and gone.is_visible("#ctext"))
        self.assertEqual(self.errors, [])

    # ---------------------------------------------------------------- the conversation
    def test_a_streamed_answer_with_thinking_and_tools(self):
        self.ready()
        go1, go2 = threading.Event(), threading.Event()
        self.addCleanup(go1.set)
        self.addCleanup(go2.set)
        self.ai([("think", "The bass sits a little low. "), ("wait", go1), ("call", "list_songs", {})],
                [("think", "Now the words."), "## Two things\n\n1. Lift the **bass**\n2. Leave `the rest`\n\n", ("wait", go2), "```sh\nhypnomix scan\n```\nDone."])
        page = self.open()
        self.say(page, "What should I change?")
        page.wait_for_selector(".ws-think:not(.done)")
        self.assertIn("Thinking…", page.inner_text(".ws-think .ws-line"))
        self.assertFalse(page.evaluate("document.querySelector('details.ws-think').open"), "thinking is folded for a beginner")
        first = page.inner_text(".ws-think .ws-line")
        page.wait_for_function("t => document.querySelector('.ws-think .ws-line').innerText !== t", arg=first)
        page.click(".ws-think summary")
        self.assertIn("The bass sits a little low.", page.inner_text(".ws-ttext"))
        self.assertTrue(page.is_visible("#cstop"))
        page.fill("#ctext", "half a thought")
        go1.set()
        page.wait_for_selector(".ws-text.live")
        self.assertTrue(page.evaluate("document.querySelector('details.ws-think').open"), "a fold the reader opened stays open")
        page.evaluate("WS.setMode('advanced')")
        page.wait_for_timeout(100)
        self.assertEqual(page.input_value("#ctext"), "half a thought")
        self.assertTrue(page.is_visible(".ws-text.live"), "the running answer is still there")
        self.assertTrue(page.evaluate("[...document.querySelectorAll('details.ws-think')].every(d => d.open)"))
        go2.set()
        self.idle(page)
        page.click(".ws-tool summary")
        tool = page.inner_text(".ws-tool")
        self.assertIn("list_songs", tool)
        self.assertIn("Answer", tool)
        self.assertRegex(page.inner_text(".ws-tool .ws-ms"), r"\d")
        self.shot(page, "answer-advanced")
        page.evaluate("WS.setMode('beginner')")
        page.wait_for_timeout(100)
        self.assertNotIn("list_songs", page.inner_text("#ws-rows"))
        self.assertEqual(page.evaluate("[...document.querySelectorAll('.ws-text ol li')].map(e => e.innerText)"), ["Lift the bass", "Leave the rest"])
        self.assertEqual(page.inner_text(".ws-code pre").strip(), "hypnomix scan")
        self.assertIn("Thought for", page.inner_text(".ws-think"))
        self.assertEqual(page.input_value("#ctext"), "half a thought")
        self.clean(page, "after an answer")
        self.shot(page, "answer-beginner")
        page.reload(wait_until="domcontentloaded")
        page.wait_for_function("() => document.querySelectorAll('.ws-r').length >= 5")
        self.assertEqual(page.input_value("#ctext"), "half a thought", "a draft survives a reload")
        self.assertEqual(self.errors, [])

    def test_follows_the_answer_until_the_reader_scrolls_up(self):
        self.ready()
        more = threading.Event()
        self.addCleanup(more.set)
        self.ai(["\n\n".join(f"Line {i} of the answer." for i in range(60)), ("wait", more), "\n\n" + "\n\n".join(f"Late line {i}." for i in range(30))])
        page = self.open()
        self.say(page, "Tell me a lot")
        low = "() => { const l = document.querySelector('#ws-log'); return l.scrollHeight - l.scrollTop - l.clientHeight < 40; }"
        page.wait_for_function("() => document.querySelector('.ws-text') && document.querySelector('.ws-text').innerText.includes('Line 59')")
        page.wait_for_function(low)
        self.assertTrue(page.is_hidden("#ws-jump"))
        page.hover("#ws-log")
        page.mouse.wheel(0, -900)
        page.wait_for_selector("#ws-jump", state="visible")
        # what the reader sees must stay where it is: a line on the screen, not scrollTop (that grows when a row above gets taller)
        line = """(first) => { const l = document.querySelector('#ws-log').getBoundingClientRect();
          const p = [...document.querySelectorAll('.ws-text p')].find(p => first ? p.textContent === first : p.getBoundingClientRect().top > l.top + 60);
          return {text: p.textContent, y: p.getBoundingClientRect().top}; }"""
        page.wait_for_timeout(300)
        seen = page.evaluate(line, "")
        page.evaluate("document.querySelector('.ws-text').insertAdjacentHTML('beforebegin', '<div style=\"height:23px\">came late</div>')")
        more.set()
        self.idle(page)
        self.assertAlmostEqual(page.evaluate(line, seen["text"])["y"], seen["y"], delta=3)
        self.shot(page, "scrolled-up")
        page.click("#ws-jump")
        page.wait_for_function(low)
        self.assertTrue(page.is_hidden("#ws-jump"))
        self.assertEqual(page.evaluate("document.activeElement.id"), "ctext")

    def test_queue_stop_and_edit(self):
        self.ready()
        hold = threading.Event()
        self.addCleanup(hold.set)
        s = self.ai(["Working on it", ("wait", hold)], "Second answer.", "Third answer.")
        page = self.open()
        self.say(page, "First")
        page.wait_for_selector(".ws-text.live")
        self.assertEqual(page.inner_text("#csend"), "Queue")
        self.say(page, "And then this")
        page.wait_for_selector("#ws-tray >> text=And then this")
        self.clean(page, "with a waiting message")
        page.press("#ctext", "Escape")
        self.idle(page)
        page.wait_for_selector("text=Stopped here")
        self.assertEqual(len(s.seen), 1, "after Stop the waiting message is not sent by itself")
        page.click("[data-cqnow]")
        page.wait_for_selector("text=Second answer.")
        self.idle(page)
        page.hover(".k-user:last-of-type, .ws-r.k-user >> nth=-1")
        page.click("[data-ws-act=edit]")
        page.fill("#ws-again", "And then that")
        page.press("#ws-again", "Enter")
        page.wait_for_selector("text=Third answer.")
        self.idle(page)
        self.assertIn("And then that", page.inner_text("#ws-rows"))

    def test_cards_and_an_approval_fit_and_work_in_dark_and_light(self):
        from hypnomix.app import chat_cards as CC
        self.ready()
        pressed = []
        self.CH.add_item(dict(kind="user", text="Which bass do you mean, and is the second version louder?"))
        cid = CC.add("choices", "Which bass?", dict(question="Which bass should I change?", options=[
            dict(label="The sub bass", why="It carries the first drop.", recommended=True), dict(label="The growl", why="It covers the voice.")]),
            on_action=lambda card, action, value: pressed.append((action, value)) or dict(state="done", result="The sub bass"))
        CC.add("ab", "Compare both", dict(a=dict(label="Before", note="as it was"), b=dict(label="After", note="bass 2 dB up"), matched="Both at the same loudness"))
        CC.add("fixlist", "What I would fix", dict(rows=[dict(what="The voice hides behind the bass", where="1:24", sure="sure"), dict(what="A click", where="2:03", sure="maybe")]),
               actions=[dict(id="all", label="Fix both", style="primary")])
        CC.add("job", "Rendering the new version", dict(pct=40, left=80, note="Remix A"))
        CC.add("file", "Your new mix", dict(name="A mix with quite a long name for the file, version 2.wav", seconds=200, peaks=[abs((i % 40) - 20) / 20 for i in range(400)]))
        for size in ((1440, 900), (390, 844)):
            for theme in ("dark", "session-classic"):
                page = self.open(size)
                page.evaluate("t => { document.documentElement.dataset.theme = t; }", theme)
                page.wait_for_selector("text=The growl")
                with self.subTest(size=size, theme=theme):
                    self.clean(page, f"cards {size} {theme}")
                    wide = page.evaluate("""() => { const l = document.querySelector('#ws-log'); return [l.scrollWidth - l.clientWidth,
                      ...[...l.querySelectorAll('button')].filter(b => b.scrollWidth > b.clientWidth + 2).map(b => b.textContent)]; }""")
                    self.assertEqual(wide, [0])
                    self.shot(page, f"cards-low-{size[0]}-{theme}")
                    page.evaluate("document.querySelector('#ws-log').scrollTop = 0")
                    self.shot(page, f"cards-top-{size[0]}-{theme}")
                    self.assertEqual(self.errors, [])
        page.click("text=The growl")
        page.wait_for_function("() => WS.chat().store.items.some(i => i.id === '" + cid + "' && i.state === 'done')", timeout=8000)
        self.assertEqual(len(pressed), 1)

        # a change waits for the person's click: the question shows the exact command, and a click answers it
        page = self.open()
        self.ai([("call", "run_hypnomix", {"command": "prefs", "args": ["reset"]})], "I left it as it is.")
        self.say(page, "Forget my preferences")
        page.wait_for_function("() => WS.chat().store.pending", timeout=10000)
        no = page.locator("#ws [data-chatno]")
        no.wait_for(timeout=5000)
        self.clean(page, "a question about a change")
        self.shot(page, "approval")
        no.click()
        page.wait_for_selector("text=I left it as it is.")
        self.idle(page)
        self.assertEqual(self.errors, [])

    def test_what_is_playing_goes_along_with_the_message_or_not(self):
        self.ready()
        s = self.ai("One.", "Two.")
        page = self.open()
        self.assertTrue(page.is_hidden("#ws-ctx"))
        page.evaluate("n => Listening.set(n)", NOW)
        self.assertIn("Listening: Demo Song · Remix A · v2 @ 1:24", page.text_content("#ws-ctxt"))
        page.click("[data-ws-act=moment]")
        self.assertIn("1:24", page.input_value("#ctext"))
        page.press("#ctext", "Enter")
        page.wait_for_selector("text=One.")
        self.idle(page)
        self.assertIn('[Listening: "Demo Song", Remix A, v2 at 1:24, rated 3 of 5]', json.dumps(s.seen[0], default=str).replace('\\"', '"'))
        self.assertNotIn("[Listening", page.inner_text("#ws-rows"))
        page.click("#ws-ctxb")
        self.assertEqual(page.get_attribute("#ws-ctxb", "aria-pressed"), "false")
        self.say(page, "Without it")
        page.wait_for_selector("text=Two.")
        self.assertEqual(self.CH.CHAT["items"][-2]["text"] if self.CH.CHAT["items"][-2]["kind"] == "user" else
                         [i["text"] for i in self.CH.CHAT["items"] if i["kind"] == "user"][-1], "Without it")
        page.click("[data-ws-act=fix]")
        self.assertEqual(page.evaluate("Listening.said.filter(x => x[0] === 'job')[0][1]"), {"kind": "fix", "note": "", "t": 84})

    def test_a_long_song_name_never_hides_the_time_that_goes_along(self):
        self.ready()
        page = self.open()
        for width in (1440, 1024, 390):
            page.set_viewport_size({"width": width, "height": 844})
            page.evaluate("n => Listening.set(n)", dict(NOW, song="A very long name of a song that goes on and on " * 3))
            page.wait_for_selector("#ws-ctx", state="visible")
            seen = page.evaluate("""() => { const t = document.querySelector('#ws-ctxt').lastElementChild, r = t.getBoundingClientRect(), b = document.querySelector('#ws-ctxb').getBoundingClientRect();
              return [t.textContent, r.width >= t.scrollWidth - 1 && r.left >= b.left && r.right <= b.right && r.right <= innerWidth]; }""")
            self.assertEqual(seen, [" · v2 @ 1:24", True], width)

    def test_a_table_keeps_the_side_its_columns_ask_for_and_a_short_thought_is_no_zero_seconds(self):
        self.ready()
        self.ai([("think", "Quick look. "), "| Part | Now | Word |\n|---|---:|:-:|\n| Bass | -8.2 dB | ok |\n"])
        page = self.open()
        self.say(page, "Levels?")
        page.wait_for_selector("#ws-rows td >> text=-8.2 dB")
        self.idle(page)
        self.assertEqual(page.evaluate("[...document.querySelectorAll('#ws-rows td')].map(x => getComputedStyle(x).textAlign)")[1:], ["right", "center"])
        self.assertIn("Thought for a moment", page.inner_text("#ws-rows"))

    def test_on_a_phone_a_table_breaks_no_word_and_a_link_is_readable_in_the_gray_theme(self):
        self.ready()
        self.CH.add_item(dict(kind="assistant", text="| Part | Now | After | What you hear |\n|---|---:|---:|---|\n| Piano | -14.0 dB | -14.5 dB | Less mud under the voice |\n\nSee https://example.org/a"))
        page = self.open((390, 844))
        page.evaluate("document.documentElement.dataset.theme = 'session-classic'")
        page.wait_for_selector(".ws-tbl td")
        lines = page.evaluate("() => { const r = document.createRange(); r.selectNodeContents(document.querySelector('.ws-tbl td')); return r.getClientRects().length; }")
        self.assertEqual(lines, 1)                                     # it said "Pia" and "no" below it
        link, words = (page.evaluate(f"getComputedStyle(document.querySelector('{s}')).color") for s in (".ws-text a", ".ws-text"))
        self.assertEqual(link, words)
        self.assertEqual(page.evaluate("document.documentElement.scrollWidth <= innerWidth"), True)
        self.assertEqual(self.errors, [])

    def test_at_twice_the_size_there_is_room_to_read_and_to_write(self):
        self.ready()
        self.CH.add_item(dict(kind="assistant", text="The bass is a little loud.\n\n" * 12))
        page = self.open((720, 450))                                   # a window of 1440 x 900, enlarged to 200 %
        page.click("#ctext")
        page.wait_for_function("() => document.activeElement.id === 'ctext'")
        log, box, bar = (page.evaluate(f"(() => {{ const r = document.querySelector('{s}').getBoundingClientRect(); return [r.top, r.bottom, r.height]; }})()") for s in ("#ws-log", "#ws-comp", "#ws-bar"))
        self.assertGreater(log[2], 100)
        self.assertLessEqual(box[1], bar[0] + 2)                             # with Windows' fonts the heights are not whole: 1.9
        self.assertLessEqual(bar[1], 451)
        self.assertEqual(self.errors, [])

    def test_after_a_failure_one_click_asks_again(self):
        self.ready()
        script = self.ai([("fail", RuntimeError("it broke"))], "Now it works.")
        page = self.open()
        self.say(page, "Is the bass too loud?")
        page.wait_for_selector(".k-error >> text=it broke")
        self.idle(page)
        self.clean(page, "a failure")
        page.click(".k-error >> text=Try again")
        page.wait_for_selector("text=Now it works.")
        self.assertEqual(json.dumps(script.seen[1]["messages"]).count("Is the bass too loud?"), 1)
        self.assertEqual(page.locator("[data-ws-act=again]").count() and page.locator(".ws-r:not(.replaced) [data-ws-act=again]").count(), 0)
        self.assertEqual(self.errors, [])

    def test_the_keyboard_goes_through_in_order(self):
        self.ready()
        page = self.open()
        page.focus("#ws-ai")
        order = []
        for _ in range(16):
            page.keyboard.press("Tab")
            order.append(page.evaluate("(() => { const e = document.activeElement; return e.id || e.dataset.wsLay || e.dataset.wsAct || e.dataset.wsSay || e.tagName; })()"))
        want = ["ws-new", "split", "chat", "listening", "ws-log", "ctext", "ws-attach", "cvoice", "cspeak"]
        self.assertEqual([x for x in order if x in want], want)
        page.click("#ws-ai")
        self.assertTrue(page.evaluate("document.querySelector('#ws-panel').contains(document.activeElement)"))
        self.shot(page, "panel")
        page.keyboard.press("Escape")
        self.assertTrue(page.is_hidden("#ws-panel"))
        self.assertEqual(page.evaluate("document.activeElement.id"), "ws-ai")
        page.focus("#ctext")
        page.keyboard.type("/")
        self.assertTrue(page.is_visible("#ws-slash"))
        page.keyboard.press("Escape")
        self.assertTrue(page.is_hidden("#ws-slash"))
        self.assertEqual(page.input_value("#ctext"), "/")

    def test_a_long_conversation_stays_fast(self):
        self.ready()
        for i in range(400):
            self.CH.add_item(dict(kind="user", text=f"Question {i}", t=time.time()))
            self.CH.add_item(dict(kind="assistant", text=f"Answer {i} with **some** words.\n\n- one\n- two", t=time.time()))
        page = self.open()
        page.wait_for_function("() => document.querySelectorAll('.ws-r').length === 800", timeout=20000)
        got = page.evaluate("""async () => {
          const st = WS.chat().store, id = st.items[799].id, rows = [...document.querySelectorAll('.ws-r')];
          let drawn = 0; const mo = new MutationObserver(l => l.forEach(m => { drawn += m.addedNodes.length; })); mo.observe(document.querySelector('#ws-rows'), {childList: true, subtree: true});
          const frame = () => new Promise(r => requestAnimationFrame(() => setTimeout(r, 0)));
          const took = [];
          for (let i = 0; i < 20; i++) { st.items[799] = Object.assign({}, st.items[799], {text: 'New words ' + i, live: true}); const t = performance.now(); WS.chat().later([id]); await frame(); took.push(performance.now() - t); }
          took.sort((a, b) => a - b);
          return {drawn, half: took[10], same: rows.every((r, i) => document.querySelectorAll('.ws-r')[i] === r)};
        }""")
        self.assertTrue(got["same"])
        self.assertLess(got["drawn"], 120, "one changed row drew the others again")
        self.assertLess(got["half"], 120)
        print(f"\n[800 rows] one new word: {got['half']:.1f} ms, {got['drawn']} nodes for 20 updates")

    # ---------------------------------------------------------------- the guided setup
    def test_the_whole_guided_setup_with_a_key(self):
        s = self.ai([("think", "A newcomer."), "Hello! Shall we look at your song?"])
        self.daws["live"] = True
        tries = []

        def models(*a):
            tries.append(1)
            if len(tries) == 1:
                raise ValueError(f"That key was refused: {KEY}")
            return ["gemini-flash-latest"]
        page = self.open()
        with mock.patch.object(self.CH, "list_models", models), mock.patch.object(self.SU, "setup_live", lambda: dict(log="", live=dict(installed=True))):
            page.wait_for_selector("text=Shall we set things up?")
            self.assertEqual(page.locator("#su, #su-plug").count(), 0, "one guide, not two")
            guide = page.inner_text("#ws-guide")
            self.assertIn("Ableton Live", guide)
            for x in page.evaluate("WHAT_IT_CAN_DO"):      # a newcomer reads what the app does before anything is asked
                self.assertIn(x["title"], guide)
                self.assertIn(x["what"], guide)
            self.assertNotIn("HypnoDAW", page.evaluate("WHAT_IT_CAN_DO.filter(x => x.title !== 'Work beside your DAW').map(x => x.what).join()"))
            self.clean(page, "welcome")
            self.shot(page, "guide-welcome")
            page.click("[data-wg=begin]")
            page.keyboard.press("Tab")
            page.click("[data-wg=keys]")
            page.click("[data-wg='key:gemini']")
            self.assertEqual(page.evaluate("document.activeElement.id"), "wg-key")
            self.assertEqual(page.get_attribute("#wg-key", "type"), "password")
            page.fill("#wg-key", KEY)
            page.press("#wg-key", "Enter")
            page.wait_for_selector(".wg-err:not([hidden])")
            self.assertNotIn(KEY, page.inner_text("body"))
            self.assertEqual(page.input_value("#wg-key"), KEY, "after a refusal the key can be corrected")
            self.clean(page, "a refused key")
            self.shot(page, "guide-key")
            # a reload in the middle: the same step, and the key is not remembered anywhere in the page
            page.reload(wait_until="domcontentloaded")
            page.wait_for_selector("#wg-key")
            self.assertEqual(page.input_value("#wg-key"), "")
            page.fill("#wg-key", KEY)
            page.click("[data-wg=check]")
            page.wait_for_selector("text=Where do you make your music?")
            self.assertIn("Google Gemini is connected", page.inner_text("#ws-guide"))
            self.shot(page, "guide-daw")
            page.click("[data-wg='daw:live']")
            page.click("[data-wg=liveinstall]")
            page.wait_for_selector("text=Now switch it on in Live")
            page.click("[data-wg=dawdone]")
            page.wait_for_selector("text=This is the Listening Zone")
            self.shot(page, "guide-listen")
            page.click("[data-wg=listened]")
            page.wait_for_selector("text=All set")
            self.shot(page, "guide-end")
            page.click("[data-wg=hello]")
            page.wait_for_selector("text=Hello! Shall we look at your song?")
            self.idle(page)
        self.assertEqual(len(s.seen), 1)
        page.wait_for_selector("#ws-ready:not([hidden])")
        skills = page.evaluate("get('/api/chat/skills').then(r => r.skills.length)")
        self.assertRegex(page.inner_text("#ws-ready"), rf"^Ready · Loaded .*\b{skills} skills?")
        self.assertEqual(page.evaluate("document.querySelector('#ws-ready').previousElementSibling.classList.contains('k-user')"), True, "under the first message")
        self.assertIn("Guided setup: finished", page.inner_text("#ws-guide"))
        self.shot(page, "guide-handed-over")
        self.assertNotIn(KEY, page.evaluate("JSON.stringify(localStorage) + document.documentElement.innerHTML"))
        self.assertNotIn(KEY, json.dumps(self.CH.CHAT["items"]) + json.dumps(self.CH.CHAT["history"], default=str))
        st = self.SU.load()
        self.assertTrue(st["done"])
        self.assertEqual((st["daw"], st["mode"]), ("live", "key"))
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("text=Hello! Shall we look at your song?")
        self.assertFalse(page.evaluate("WS.guiding()"))
        self.assertEqual(self.errors, [])

    def test_the_ready_note_comes_once_for_each_ai_that_was_connected(self):
        from hypnomix.app import ai_memory as AM
        self.ready("openai")
        s = self.ai(["One."], ["Two."], ["Three."], ["Four."])
        shown = "() => !document.querySelector('#ws-ready').hidden"

        def ask(text, answer):
            self.say(page, text)
            page.wait_for_selector(f"text={answer}")
            self.idle(page)
            page.wait_for_timeout(400)
        page = self.open()
        self.assertFalse(page.evaluate(shown), "nothing was answered yet")
        ask("First", "One.")
        page.wait_for_function(shown)
        text = page.inner_text("#ws-ready")
        self.assertIn("Taste Memory", text)
        self.assertIn(f"{len(AM.list_skills())} skill", text)
        ask("Second", "Two.")
        self.assertEqual(page.locator("#ws-ready").count(), 1)
        page.reload(wait_until="domcontentloaded")
        page.wait_for_function(shown)
        self.assertEqual(page.inner_text("#ws-ready"), text, "it stays with its message")
        self.assertIn("First", page.evaluate("document.querySelector('#ws-ready').previousElementSibling.innerText"))
        page.click("#ws-new")
        page.wait_for_function("() => !WS.chat().store.items.length")
        ask("Third", "Three.")
        self.assertFalse(page.evaluate(shown), "a new conversation with the same AI says nothing")
        AM.tab_post("setting", {"name": "remember", "on": False})
        self.CH.update_settings(F.SETTINGS["anthropic"])
        page.reload(wait_until="domcontentloaded")
        page.wait_for_function("() => typeof WS !== 'undefined' && WS.chat() && WS.chat().loaded()")
        page.wait_for_timeout(400)
        self.assertFalse(page.evaluate(shown), "the new AI has not answered yet")
        ask("Fourth", "Four.")
        page.wait_for_function(shown)
        self.assertNotIn("Taste Memory", page.inner_text("#ws-ready"), "named only while it is on")
        self.assertIn("Fourth", page.evaluate("document.querySelector('#ws-ready').previousElementSibling.innerText"))
        self.assertEqual(len(s.seen), 4)
        self.assertEqual(self.errors, [])

    def test_what_the_app_can_do_is_in_the_menu_and_in_the_guide(self):
        page = self.open()
        page.wait_for_selector("text=Shall we set things up?")
        page.click("[data-wg=never]")
        page.click("[data-ws-act=can]")
        page.wait_for_selector("#su-can h2")
        page.keyboard.press("Escape")
        page.click("#ws-more")
        page.click("#ws-can")
        page.wait_for_selector("#su-can h2")
        self.assertTrue(page.evaluate("document.querySelector('#ws-menu').hidden"))
        self.assertIn("What HypnoMix can do", page.inner_text("#su-can h2"))
        self.assertEqual(page.locator("#su-can section").count(), 6)
        self.shot(page, "can-do")
        page.keyboard.press("Escape")
        self.assertEqual(page.evaluate("document.activeElement.id"), "ws-more", "the keyboard goes back to where it was")
        page.click("#ws-more")
        page.click("#ws-can")
        page.click("#su-can [data-go=listen]")
        self.assertEqual(page.evaluate("[WS.view(), document.querySelectorAll('#su-can').length].join()"), "listening,0")
        self.assertEqual(self.errors, [])

    def test_the_guide_can_be_skipped_everywhere_and_asked_for_again(self):
        page = self.open((390, 844))
        page.wait_for_selector("text=Shall we set things up?")
        page.click("[data-wg=begin]")
        self.clean(page, "the AI step on a phone")
        self.shot(page, "guide-390")
        for _ in range(3):
            page.click("[data-wg=skip]")
            page.wait_for_timeout(150)
        page.wait_for_selector("text=All set, without an AI for now")
        page.click("[data-wg=close]")
        self.assertFalse(page.evaluate("WS.guiding()"))
        self.assertTrue(self.SU.load()["done"])
        page.reload(wait_until="domcontentloaded")
        page.wait_for_function("() => typeof WS !== 'undefined' && WS.chat() && WS.chat().loaded()")
        page.wait_for_timeout(400)
        self.assertFalse(page.evaluate("WS.guiding()"))
        # a message without an AI: kept in the box, and the guide asks for the AI only
        self.say(page, "Help me")
        page.wait_for_selector("text=Which AI should I use?")
        self.assertEqual(page.input_value("#ctext"), "Help me")
        self.assertNotIn("Step", page.inner_text("#ws-guide"))

    def test_one_click_with_an_installed_program_and_not_now(self):
        self.clis = [dict(id="claude", name="Claude Code", executable="claude", available=True, path="/x/claude", login_cmd="claude")]
        page = self.open()
        page.click("[data-wg=begin]")
        self.assertEqual(page.evaluate("document.activeElement.dataset.wg"), "cli:claude")
        page.keyboard.press("Enter")
        page.wait_for_selector("text=Claude Code is connected")
        self.assertEqual(self.CH.active()[2], "claude")
        page.wait_for_function("() => document.querySelector('#ws-ai-t').innerText === 'Claude Code'")      # said at the top too, a moment later
        page.evaluate("WS.guide.start('')")
        page.click("[data-wg=never]")
        self.assertEqual(page.evaluate("[WS.guiding(), document.activeElement.id].join()"), "false,ctext")

    def test_a_message_without_an_ai_stays_in_the_box_and_the_word_about_it_is_beside_the_box(self):
        page = self.open()
        self.say(page, "Is the bass too loud?")
        page.wait_for_selector("#ws-tray .ws-wants")
        self.assertIn("Connect an AI first", page.inner_text("#ws-tray"))
        self.assertEqual(page.input_value("#ctext"), "Is the bass too loud?")
        self.assertNotIn("Connect an AI first", page.inner_text("#msg"))
        self.clean(page, "a message without an AI")
        page.fill("#ctext", "")
        self.assertEqual(page.locator("#ws-tray .ws-wants").count(), 0)
        self.assertEqual(self.errors, [])

    def test_somebody_who_is_set_up_gets_no_guide(self):
        self.ready()
        page = self.open()
        page.wait_for_timeout(700)
        self.assertFalse(page.evaluate("WS.guiding()"))
        self.assertEqual(page.locator("#su").count(), 0)
        self.assertTrue(page.is_visible("text=What are we working on?"))
        self.shot(page, "empty")


if __name__ == "__main__":
    unittest.main()
