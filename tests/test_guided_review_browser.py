"""Real-Chrome Playwright visual & interactive QA for Guided Review (2.3.0 D2).

Verifies in real Google Chrome (`channel="chrome"`, headless):
1. New user opens Review -> renders full-window Guided Review chat (`mode: 'full', view: 'review'`) by default.
2. Quick Listen in the demo shows its example findings and says so: no progress chip, no "level-matched", no made-up reply.
3. A/B card interaction: click A / B / Approve / Undo / Change it (with amount slider + text) updates shared state.
4. Advanced layout toggle switches cleanly to Advanced layout preserving all decisions; switching back keeps them.
5. Floating chat in Review reveals Advanced layout underneath.
6. Existing user (legacy localStorage) stays in Advanced layout with one-time dismissible 'Try guided Review' banner.
7. Visual QA screenshots & DOM geometry checks at 1440px, 960px, and 200% zoom: 0 horizontal overflow, 0 clipped buttons.
8. With a real scan folder: the chip shows the job's own percentage, Pause turns into Resume and back, Cancel and the end of the
   scan clear it; A/B clips play from a folder named "Salt & Sand #2"; "I prefer B" reaches Taste Memory and playing does not.
9. The layout is known before the first paint and does not change afterwards.
10. A drag left over from a chat card never takes a file dropped on a clip slot.

Run with:
  HX_BROWSER_JOB=1 PYTHONPATH=$PWD uv run --no-project --python 3.12 --with playwright --with numpy --with scipy --with soundfile python -m unittest tests.test_guided_review_browser
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
import wave
from http.server import ThreadingHTTPServer
from unittest import mock

from tests import _browserjob, _isolate


@unittest.skipUnless(os.environ.get("HX_BROWSER_JOB") == "1", "set HX_BROWSER_JOB=1 to run real-Chrome browser QA")
class GuidedReviewBrowserQA(unittest.TestCase):
    def setUp(self):
        from hypnomix.app import chat as CH, guided_review as GR, server as S

        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.home = self.root / "home"
        self.app_home = self.root / "app_home"
        self.work_dir = self.root / "work"
        for d in (self.home, self.app_home, self.work_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.patches = [
            mock.patch.dict(os.environ, {
                "HOME": str(self.root),
                "HYPNOMIX_HOME": str(self.home),
                "HYPNOMIX_APP_HOME": str(self.app_home),
                "HYPNOMIX_WORK": str(self.work_dir),
            }),
            mock.patch.object(S, "work", return_value=self.work_dir),
        ]
        for p in self.patches:
            p.start()
        _isolate.fresh_chat()
        with GR._LOCK:
            GR._SESSIONS.clear()
            GR._JOBS_BY_ID.clear()
        CH.update_settings({"provider": "ollama", "model": "demo-model"})

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), None)
        self.port = self.srv.server_address[1]
        self.srv.RequestHandlerClass = S.make_handler(self.port)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.port}"

        self.pw, self.browser = _browserjob.start_chrome(args=["--mute-audio"])

    def tearDown(self):
        try:
            self.browser.close()
        finally:
            self.pw.stop()
        self.srv.shutdown()
        self.srv.server_close()
        _isolate.fresh_chat()
        for p in self.patches:
            p.stop()
        self.td.cleanup()

    def _open_daw(self, viewport=(1440, 900), pre_init_js=""):
        ctx = self.browser.new_context(viewport={"width": viewport[0], "height": viewport[1]})
        page = ctx.new_page()
        if pre_init_js:
            page.add_init_script(pre_init_js)
        page.goto(self.base + "/daw/?demo=1", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_function("() => !!(window.HX && HX.guidedReview && HX.chat && HX.chatCards && HX.enterDemo)", timeout=15000)
        page.evaluate("""() => {
          HX.enterDemo();
          const skip = Array.from(document.querySelectorAll('button')).find(b => /Skip setup|Not now/i.test(b.textContent || ''));
          if (skip) skip.click();
          document.querySelectorAll('#su-banner, .tour-nudge').forEach(el => { el.hidden = true; });
        }""")
        page.wait_for_timeout(200)
        return ctx, page

    def _assert_no_overflow_or_clipping(self, page, label):
        report = page.evaluate("""() => {
          const shell = document.getElementById('guidedReviewShell') || document.getElementById('viewReview');
          const sr = shell.getBoundingClientRect();
          const horizOverflow = Math.max(0, Math.round(shell.scrollWidth - shell.clientWidth));
          const btns = Array.from(shell.querySelectorAll('#grTopBar button, .hx-card-actions button')).filter(b => !b.hidden && b.offsetParent !== null);
          const clipped = [];
          for (const b of btns) {
            const r = b.getBoundingClientRect();
            if (r.width <= 0 || r.height <= 0) clipped.push({ text: b.textContent.trim(), reason: 'zero-size' });
            else if (r.right > sr.right + 2 || r.left < sr.left - 2) clipped.push({ text: b.textContent.trim(), reason: 'clipped-x', right: Math.round(r.right), srRight: Math.round(sr.right) });
          }
          return { horizOverflow, btnCount: btns.length, clipped };
        }""")
        self.assertEqual(report["horizOverflow"], 0, f"{label}: horizontal overflow {report}")
        self.assertEqual(report["clipped"], [], f"{label}: clipped buttons {report}")
        self.assertGreater(report["btnCount"], 0, f"{label}: expected visible buttons")

    def test_guided_review_default_ab_cards_deep_chip_and_layout_switch(self):
        shots_dir = os.environ.get("HX_GUIDED_SHOTS_DIR", "")
        if shots_dir:
            Path(shots_dir).mkdir(parents=True, exist_ok=True)

        ctx, page = self._open_daw((1440, 900))
        try:
            # 1. New user enters Review -> full-window Guided Review by default
            page.evaluate("() => HX.setView('review')")
            page.wait_for_selector("#guidedReviewShell", timeout=10000)
            self.assertEqual(page.evaluate("() => HX.guidedReview.getLayout()"), "guided")
            self.assertTrue(page.locator("#grChatHost .hx-chat.mode-full").is_visible())

            # 2. Click Quick Listen -> top 3 A/B cards, marked as the demo's examples; no scan is running, so nothing says one is
            page.locator("#grQuickListenBtn").click()
            page.wait_for_selector("#grChatHost .hx-card-ab", timeout=10000)
            self.assertGreaterEqual(page.locator("#grChatHost .hx-card-ab").count(), 1)
            page.wait_for_timeout(1200)
            self.assertFalse(page.locator("#grDeepChip").is_visible())
            said = page.locator("#grChatHost").inner_text()
            self.assertIn("This is the demo", said)
            self.assertIn("EXAMPLE", said.upper())
            for made_up in ("level-matched", "scan + listener", "deep scan done", "quick listen finished"):
                self.assertNotIn(made_up, said.lower())

            # 3. Interact with first A/B card: play A, play B, Approve -> Undo appears
            first_card = page.locator("#grChatHost .hx-card-ab").first
            first_card.locator('[data-ab-side="b"]').click()
            self.assertEqual(first_card.locator('[data-ab-side="b"]').get_attribute("aria-pressed"), "true")
            first_card.locator('button[data-card-action="approve"]').click()
            page.wait_for_timeout(150)
            self.assertTrue(first_card.locator('button[data-card-action="undo"]').is_visible())

            # The dock under it stays closed, whatever asks for the Assistant: opening it left an empty strip along the bottom
            strip = """() => { const e = document.querySelector('.bottom-row'), s = document.getElementById('guidedReviewShell').getBoundingClientRect(),
              f = document.querySelector('footer.status').getBoundingClientRect();
              return { row: e ? e.getBoundingClientRect().height : 0, gap: Math.round(f.top - s.bottom) }; }"""
            closed = page.evaluate(strip)
            self.assertEqual(closed["row"], 0)
            self.assertLessEqual(closed["gap"], 2, closed)
            for asks in ("HX.toggleDock()", "HX.focusAssistant()", "HX.assistantAsk('what changed?')", "HX.layoutMode.set('advanced')",
                         "HX.layoutMode.set('simple')", "document.getElementById('togAssistant').click()"):
                page.evaluate("() => { document.activeElement && document.activeElement.blur(); " + asks + "; }")
                page.wait_for_timeout(120)
                self.assertEqual(page.evaluate(strip), closed, f"after {asks}")
                if "focus" in asks or "togAssistant" in asks:
                    self.assertTrue(page.evaluate("() => !!document.activeElement.closest('#grChatHost')"), f"{asks} goes to the chat in Review")

            # 4. Check geometry & capture 1440px Guided Review screenshot
            self._assert_no_overflow_or_clipping(page, "guided-1440")
            if shots_dir:
                page.screenshot(path=str(Path(shots_dir) / "guided_1440.png"))

            # 5. Switch to Advanced layout -> approved decision is preserved!
            page.locator("#rvLayoutToggleAdvanced").click()
            page.wait_for_selector("#rvLayoutToggleGuided", timeout=10000)
            self.assertEqual(page.evaluate("() => HX.guidedReview.getLayout()"), "advanced")
            approved_n = page.evaluate("() => (HX.S.findings || []).filter(f => f.status === 'approved').length")
            self.assertGreaterEqual(approved_n, 1)
            if shots_dir:
                page.screenshot(path=str(Path(shots_dir) / "advanced_1440.png"))

            # 6. Switch back to Guided Review -> Undo works and resets decision
            page.locator("#rvLayoutToggleGuided").click()
            page.wait_for_selector("#guidedReviewShell", timeout=10000)
            first_card = page.locator("#grChatHost .hx-card-ab").first
            first_card.locator('button[data-card-action="undo"]').click()
            page.wait_for_timeout(150)
            self.assertTrue(first_card.locator('button[data-card-action="approve"]').is_visible())

            # 7. Floating chat in Review reveals Advanced layout underneath
            page.locator("#grFloatChatBtn").click()
            page.wait_for_selector("#rvLayoutToggleGuided", timeout=10000)
            self.assertTrue(page.evaluate("() => document.getElementById('app').classList.contains('as-floating')"))
            # Switch back to Guided
            page.locator("#rvLayoutToggleGuided").click()
            page.wait_for_selector("#guidedReviewShell", timeout=10000)

            # 8. Visual QA at 960px width
            page.set_viewport_size({"width": 960, "height": 800})
            page.wait_for_timeout(200)
            self._assert_no_overflow_or_clipping(page, "guided-960")
            if shots_dir:
                page.screenshot(path=str(Path(shots_dir) / "guided_960.png"))

            # 9. Visual QA at 200% zoom (CSS zoom / 720px effective width with 2x text scale)
            page.set_viewport_size({"width": 1440, "height": 900})
            page.evaluate("() => { document.documentElement.style.setProperty('--ui-scale', '2'); document.documentElement.style.fontSize = '200%'; }")
            page.wait_for_timeout(250)
            self._assert_no_overflow_or_clipping(page, "guided-200pct")
            if shots_dir:
                page.screenshot(path=str(Path(shots_dir) / "guided_200pct.png"))
        finally:
            ctx.close()

    def test_new_cards_are_read_from_the_first_not_from_the_last(self):
        """Quick Listen brings a message, three fixes and a question: together taller than the window. The chat stood at the end,
        so a new person met "That's the big stuff" before the first fix."""
        ctx, page = self._open_daw((1200, 800))
        tops = """() => { const s = document.querySelector('#grChatHost .hx-chat-scroll, #grChatHost .hx-scroll') || document.getElementById('grChatHost');
          const y = s.getBoundingClientRect(); return [...document.querySelectorAll('#grChatHost .hx-item')].map(e => {
            const r = e.getBoundingClientRect(); return { text: e.innerText.trim().slice(0, 16), top: Math.round(r.top - y.top), seen: r.top < y.bottom - 40 && r.bottom > y.top + 40 }; }); }"""
        try:
            page.evaluate("() => HX.setView('review')")
            page.wait_for_selector("#grQuickListenBtn", timeout=10000)
            page.locator("#grQuickListenBtn").click()
            page.wait_for_selector("#grChatHost .hx-card-ab", timeout=10000)
            page.wait_for_timeout(800)
            rows = page.evaluate(tops)
            self.assertTrue(rows[0]["text"].startswith("This is the demo") and rows[0]["seen"], rows)
            self.assertTrue(rows[1]["seen"], rows)
            self.assertFalse(rows[-1]["seen"], rows)
            page.locator("#grChatHost .hx-jump-latest").click()                  # and the button still goes to the end
            page.wait_for_timeout(200)
            self.assertTrue(page.evaluate(tops)[-1]["seen"])
            page.locator("#grChatHost .hx-item button", has_text="Next 5").click()  # five more: their first one is in view
            page.wait_for_timeout(500)
            more = page.evaluate(tops)
            self.assertEqual(len(more), len(rows) + 5, more)
            self.assertTrue(more[len(rows)]["seen"], more)
            self.assertFalse(more[-1]["seen"], more)
        finally:
            ctx.close()

    def test_existing_user_keeps_advanced_layout_with_one_time_try_note(self):
        ctx, page = self._open_daw(
            (1440, 900),
            pre_init_js="window.localStorage.setItem('hx.review.autoApply', '0');",
        )
        try:
            page.evaluate("() => HX.setView('review')")
            page.wait_for_selector("#rvTryGuidedBanner", timeout=10000)
            self.assertEqual(page.evaluate("() => HX.guidedReview.getLayout()"), "advanced")
            self.assertIn("Try guided Review", page.locator("#rvTryGuidedBanner").inner_text())

            # Clicking 'Try guided Review' switches to Guided Review and dismisses banner
            page.locator("#rvSwitchToGuided").click()
            page.wait_for_selector("#guidedReviewShell", timeout=10000)
            self.assertEqual(page.evaluate("() => HX.guidedReview.getLayout()"), "guided")
        finally:
            ctx.close()

    # ------------------------------------------------ with a real scan folder
    def _scan(self, name="Salt & Sand #2"):
        sd = self.work_dir / "scan" / name
        (sd / "ab").mkdir(parents=True)
        rows = [{"id": "f1", "tool": "clicks", "track": "Lead Vox", "at_s": 5.0, "severity": "high", "problem": "Click at 0:05", "fix": "Repair it"},
                {"id": "f2", "tool": "deess", "track": "Lead Vox", "bar": 9, "severity": "low", "problem": "Harsh S sounds", "fix": "Gentle de-ess"}]
        (sd / "findings.json").write_text(json.dumps({"song": name, "findings": rows}), encoding="utf-8")
        (sd / "ab_manifest.json").write_text(json.dumps({"f1": {"a": "a&1.wav", "b": "b#1.wav", "matched_db": 0.8}}), encoding="utf-8")
        for n in ("a&1.wav", "b#1.wav"):
            with wave.open(str(sd / "ab" / n), "wb") as w:                       # silence
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\0" * 16000)
        return sd

    def _open_scan(self, page, sd):
        """Review as it is with this scan open (no engine runs here, so the page itself would show the demo song)."""
        page.evaluate("""(dir) => {
          const real = HX.guidedReview.renderInto;
          HX.guidedReview.renderInto = (el, ctx) => real(el, Object.assign({}, ctx, { dir, songName: 'Salt & Sand #2' }));
          HX.guidedReview._state.layout = 'guided';
          HX.setView('review');
        }""", str(sd))

    def _chip(self, page, what, timeout=8000):
        page.wait_for_function("(re) => { const c = document.querySelector('#grDeepChip'); return c && !c.hidden && new RegExp(re).test(c.innerText); }", arg=what, timeout=timeout)

    def test_the_chip_follows_the_real_scan(self):
        from hypnomix.app import guided_hooks as GH, guided_review as GR
        sd, at, end = self._scan(), [20], threading.Event()

        def scan(_dir, _snap, job, mode="deep", hold=None):
            while not end.is_set():
                job.check()
                job.progress(at[0], note="Checking the timing")
                time.sleep(0.02)
            return GH.Found([{"id": "n1", "tool": "timing", "track": "Drums", "bar": 30, "severity": "low", "problem": "Late snare", "fix": "Nudge it"}])
        with mock.patch.object(GH, "deep_scan", scan), mock.patch.object(GH, "is_recording", return_value=False):
            ctx, page = self._open_daw()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            try:
                self._open_scan(page, sd)
                page.wait_for_selector("#grQuickListenBtn")
                self.assertFalse(page.locator("#grDeepChip").is_visible())
                page.locator("#grQuickListenBtn").click()
                self._chip(page, "Deep scan 20%")
                at[0] = 63
                self._chip(page, "Deep scan 63%")
                hold = page.locator("#grDeepPause")
                self.assertEqual(hold.is_visible(), os.name != "nt")          # Windows has no signal that stops a process
                for _ in range(2 if os.name != "nt" else 0):
                    self.assertEqual(hold.inner_text(), "Pause")
                    hold.click()
                    self._chip(page, r"\(paused\)[\s\S]*Resume")
                    self.assertEqual(hold.get_attribute("aria-label"), "Resume deep scan")
                    self.assertEqual(GR.job_status(GR.load_guided_session(sd)["deep_job_id"])["state"], "paused")
                    hold.click()
                    self._chip(page, r"63%…[\s\S]*Pause")
                shots = os.environ.get("HX_GUIDED_SHOTS_DIR", "")
                if shots:
                    Path(shots).mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(Path(shots) / "guided_real_scan.png"))
                self._assert_no_overflow_or_clipping(page, "real-scan")
                page.locator("#grDeepCancel").click()
                page.wait_for_function("() => document.querySelector('#grDeepChip').hidden", timeout=8000)
                self.assertEqual(GR.load_guided_session(sd)["deep_state"], "cancelled")

                at[0] = 40
                page.locator("#grQuickListenBtn").click()
                self._chip(page, "Deep scan 40%")
                end.set()
                page.wait_for_function("() => document.querySelector('#grDeepChip').hidden", timeout=8000)
                page.wait_for_function("() => document.querySelector('#grChatHost').innerText.includes('Deep scan done: 1 new thing worth a look')", timeout=8000)
                self.assertEqual(errors, [])
            finally:
                end.set()
                ctx.close()

    def test_clips_play_from_any_folder_and_only_a_choice_is_kept(self):
        from hypnomix.store import taste_memory as TM
        sd = self._scan()
        ctx, page = self._open_daw()
        try:
            self._open_scan(page, sd)
            page.evaluate("(dir) => HX.api.post('/api/review/guided/start', { dir, background_deep: false }).then(() => HX.chat.sync(false))", str(sd))
            card = page.locator("#grChatHost .hx-card-ab").first
            card.wait_for(timeout=10000)
            self.assertIn("Click at 0:05", card.inner_text())
            self.assertFalse(card.locator('[data-ab-pick="b"]').is_visible())
            with page.expect_response(lambda r: "/audio?" in r.url) as got:
                card.locator('[data-ab-side="b"]').click()
            self.assertIn("Salt%20%26%20Sand%20%232", got.value.url)
            self.assertIn("b%231.wav", got.value.url)
            self.assertIn(got.value.status, (200, 206))
            page.wait_for_timeout(300)
            self.assertEqual(TM.events(), [])
            card.locator('[data-ab-pick="b"]').click()
            page.wait_for_function("() => document.querySelector('.hx-ab-picked')?.textContent === 'Noted: you prefer B'", timeout=5000)
            self.assertEqual([(e["kind"], e["source"]) for e in TM.events()], [("ab_choice", "person")])
        finally:
            ctx.close()

    def test_a_card_drawn_again_goes_on_where_the_old_one_was(self):
        """The chat draws a card again whenever the server has news of it: on a slow computer "I prefer B" was gone
        before the person could press it (Windows, December 25, 2026)."""
        ctx, page = self._open_daw()
        try:
            out = page.evaluate("""async () => {
              const card = (rev, b) => ({ id: 'again1', card: 'ab', state: 'open', rev, title: 'Harsh', actions: [{ id: 'change', label: 'Change it' }],
                data: { guided_review: true, clips: true, finding_id: 'f1', scan_dir: '/nowhere', a: { url: '/a.wav' }, b: { url: b || '/b.wav' } } });
              const act = { playAB: () => HX.chatCards.stopLocalAudio(), stopAB: () => {}, act: () => Promise.resolve() };
              const host = document.body.appendChild(document.createElement('div'));
              const q = (s) => host.querySelector(s);
              const look = () => ({ b: q('[data-ab-side="b"]').getAttribute('aria-pressed'), asks: !q('.hx-ab-keep').hidden,
                change: !q('.hx-ab-change').hidden, note: q('.hx-ab-change input[type="text"]').value, amount: q('.hx-ab-amt-val').textContent,
                typing: document.activeElement === q('.hx-ab-change input[type="text"]'), said: q('.hx-ab-picked').textContent,
                off: q('[data-ab-pick="b"]').disabled });
              const again = async (rev, b) => { HX.chatCards.update(host.firstElementChild, card(rev, b), act); await new Promise((r) => setTimeout(r, 20)); return look(); };
              const out = {}, kept = HX.guidedReview.pickAB;
              host.append(HX.chatCards.render(card(1), act));
              out.first = look();
              q('[data-ab-side="b"]').click();
              q('[data-card-action="change"]').click();
              const inp = q('.hx-ab-change input[type="text"]');
              inp.value = 'half as much'; inp.dispatchEvent(new Event('input'));
              const amt = q('.hx-ab-amt-slider');
              amt.value = '30'; amt.dispatchEvent(new Event('input'));
              out.played = await again(2);
              let answer; HX.guidedReview.pickAB = () => new Promise((r) => { answer = r; });
              HX.chatCards.update(host.firstElementChild, card(3), act);
              q('[data-ab-pick="b"]').click();
              out.asking = await again(4);
              answer(); await new Promise((r) => setTimeout(r, 20));
              out.picked = look();
              HX.chatCards.stopLocalAudio();
              out.stopped = look();
              out.newClips = await again(5, '/b2.wav');
              HX.guidedReview.pickAB = kept; host.remove();
              return out;
            }""")
        finally:
            ctx.close()
        fresh = {"b": "false", "asks": False, "change": False, "note": "", "amount": "65%", "typing": False, "said": "", "off": False}
        kept = {"b": "true", "asks": True, "change": True, "note": "half as much", "amount": "30%", "typing": True, "said": "", "off": False}
        self.assertEqual(out["first"], fresh)
        self.assertEqual(out["played"], kept)
        self.assertEqual({**out["asking"], "typing": True}, {**kept, "off": True})
        self.assertEqual({**out["picked"], "typing": True}, {**kept, "off": True, "said": "Noted: you prefer B"})
        self.assertEqual(out["stopped"]["b"], "false")
        self.assertTrue(out["stopped"]["asks"])
        self.assertEqual(out["newClips"], fresh)

    def test_the_layout_is_there_before_the_first_paint_and_stays(self):
        self._scan()                                            # someone who scanned songs before, in a browser that remembers nothing
        ctx, page = self._open_daw()
        try:
            page.route("**/api/review/guided/state*", lambda route: (time.sleep(0.5), route.continue_()))
            page.evaluate("""() => {
              window.__seen = [];
              const look = () => window.__seen.push(document.getElementById('guidedReviewShell') ? 'guided' : 'advanced');
              HX.setView('review'); look();
              new MutationObserver(look).observe(document.getElementById('viewReview'), { childList: true, subtree: true });
            }""")
            self.assertEqual(page.evaluate("() => HX.guidedReview.getLayout()"), "advanced")
            page.evaluate("() => HX.guidedReview.loadServerState('')")
            page.wait_for_timeout(1200)
            self.assertEqual(set(page.evaluate("() => window.__seen")), {"advanced"})
        finally:
            ctx.close()

    def _song(self, page, scanned, live=None):
        """The page on a real song: the engine's answers are made up, the pages are the real ones."""
        page.evaluate("""([scanned, live]) => {
          const F = [{ id: 'mask-2', tool: 'masking', track: 'Harmony', at_s: 3, severity: 'low', problem: 'Harmony covers the lead', fix: 'Cut a little', handling: 'written', applies: 'set', edit: { op: 'eq-cut' }, group_key: 'masking:cut', group_title: 'Masking' },
                     { id: 'timing-1', tool: 'timing', track: 'Drums', at_s: 5, severity: 'high', problem: 'Late hit', fix: 'By hand', handling: 'manual', applies: 'manual', group_key: 'timing:beat', group_title: 'Timing' }];
          const T = window.__t = { scanned, live: live || {}, dec: { 'mask-2': { decision: 'approve' }, 'timing-1': { decision: 'approve' } }, posts: [], started: [] };
          const get = HX.api.get.bind(HX.api), post = HX.api.post.bind(HX.api);
          HX.api.get = (u) => {
            if (u.startsWith('/api/dawreview/state')) return Promise.resolve({ connected: true, session: '/x/Song.ardour', scanned: T.scanned, dir: T.scanned ? '/x/scan' : '', dirty: false });
            if (u.startsWith('/api/dawreview/findings')) return Promise.resolve({ dir: '/x/scan', song: 'Song', findings: F, decisions: T.dec, live_applied: T.live });
            if (u.startsWith('/api/dawreview/abstate')) return Promise.resolve({ built: false });
            if (u.startsWith('/api/job')) return Promise.resolve(T.job || null);
            return get(u);
          };
          HX.api.post = (u, b) => {
            if (/dawreview/.test(u)) T.posts.push([u, b]);
            if (u === '/api/dawreview/apply_live') { b.ids.forEach((i) => { T.live[i] = { strength: 100 }; }); return Promise.resolve({ applied: b.ids.map((id) => ({ id, track: 'Harmony' })), skipped: [], errors: [], live_applied: T.live }); }
            if (u === '/api/dawreview/undo_live') { const un = Object.keys(T.live); T.live = {}; return Promise.resolve({ undone: un, errors: [], live_applied: {} }); }
            if (u.startsWith('/api/review/guided/start')) { T.started.push(b); return Promise.resolve({ ok: true }); }
            return post(u, b);
          };
          HX.guidedReview._state.layout = 'guided';
          HX.setView('review');
          HX.realReview.reset();
          HX.realReview.refresh(true);
        }""", [scanned, live])

    def test_a_song_without_a_scan_is_offered_one_on_the_guided_page(self):
        ctx, page = self._open_daw()
        try:
            self._song(page, False)
            box = page.locator("#grStart")
            box.wait_for(timeout=8000)
            self.assertIn("Find what needs fixing", box.inner_text())
            box.locator("button.primary").click()
            page.wait_for_function("() => document.querySelector('#grStart.gr-start-only')", timeout=5000)
            self.assertTrue(page.evaluate("() => document.querySelector('#grChatHost').hidden"))
            page.wait_for_function("() => document.querySelectorAll('#grStart button.btn').length > 1", timeout=5000)       # drawn again when the song has been asked for its state
            page.evaluate("() => { window.__t.scanned = true; HX.emit('review', { what: 'scanned', dir: '/x/scan' }); }")     # the scan is done: straight on to the fixes
            page.wait_for_function("() => window.__t.started.length === 1", timeout=5000)
        finally:
            ctx.close()

    def test_approved_fixes_go_into_the_song_from_the_guided_page(self):
        ctx, page = self._open_daw()
        try:
            self._song(page, True)
            bar = page.locator("#grApply")
            bar.wait_for(timeout=8000)
            self.assertIn("1 approved fix is not in your song yet.", bar.inner_text())      # the late hit is for Tune & Align: it does not count
            bar.locator("button", has_text="Put it in the song").click()
            page.wait_for_function("() => /1 fix is in your song/.test(document.querySelector('#grApply')?.innerText || '')", timeout=5000)
            self.assertEqual(page.evaluate("() => window.__t.posts[0]"), ["/api/dawreview/apply_live", {"dir": "/x/scan", "ids": ["mask-2"]}])
            self._assert_no_overflow_or_clipping(page, "apply-bar")
            page.locator("#grApply button", has_text="Take it out").click()
            page.wait_for_function("() => /not in your song yet/.test(document.querySelector('#grApply')?.innerText || '')", timeout=5000)
            page.evaluate("() => { window.__t.dec = {}; HX.emit('chat-card-action', { card: { data: { guided_review: true } } }); }")
            page.wait_for_function("() => !document.querySelector('#grApply')", timeout=5000)
        finally:
            ctx.close()

    def test_a_card_says_who_makes_the_fix_when_there_is_nothing_to_play(self):
        ctx, page = self._open_daw()
        try:
            said = page.evaluate("""() => ['song', 'file', 'tune', 'hand'].map((made_by) => {
              const el = HX.chatCards.render({ id: 'c-' + made_by, card: 'ab', state: 'open', title: 'T', actions: [], data: { guided_review: true, finding_id: made_by, clips: false, made_by, a: {}, b: {} } }, { act() {} });
              return [!!el.querySelector('[data-ab-side]'), el.querySelector('.hx-ab-how').innerText || el.querySelector('.hx-ab-how').textContent];
            })""")
            self.assertEqual([x[0] for x in said], [False] * 4)
            for (_, text), words in zip(said, ("put it in your song", "Make the A/B", "Tune & Align", "do this one yourself")):
                self.assertIn(words, text)
        finally:
            ctx.close()

    def test_a_leftover_card_drag_does_not_take_a_file_dropped_on_a_slot(self):
        ctx, page = self._open_daw()
        try:
            r = page.evaluate("""async () => {
              const T = 'application/x-hypnomix-chat-card', out = {}, asked = [];
              const dt = (types, data) => ({ types, files: [], items: [], getData: (t) => (data || {})[t] || '' });
              const old = () => { HX._dragChatCard = { cardId: 'old', name: 'Old.wav', path: '/chat/Old.wav', seconds: 2 }; };
              old(); out.finder = HX.chatCards.readDragPayload(dt(['Files']));
              out.none = HX.chatCards.readDragPayload(null);
              out.card = (HX.chatCards.readDragPayload(dt([T], { [T]: JSON.stringify({ name: 'New.wav', path: '/chat/New.wav' }) })) || {}).name;
              const real = HX.chatCards.readDragPayload;
              HX.chatCards.readDragPayload = (d) => { asked.push(d.types.join()); return null; };
              old(); try { await HX.cueDrop(HX.S.session.tracks[0].id, 0, { dataTransfer: dt(['Files']), preventDefault() {}, stopPropagation() {} }); } catch (_) {}
              HX.chatCards.readDragPayload = real;
              out.asked = asked; out.left = HX._dragChatCard;
              return out;
            }""")
            self.assertEqual(r, {"finder": None, "none": None, "card": "New.wav", "asked": [], "left": None})
        finally:
            ctx.close()


if __name__ == "__main__":
    unittest.main()
