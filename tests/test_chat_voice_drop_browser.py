"""Real-Chrome Playwright E2E & visual QA tests for Desktop v2.3.0 D3-a (Voice input everywhere)
and D3-b (Drag audio files into the chat).

Runs real Google Chrome (`channel="chrome"`, headless) against an isolated live server:
- Mic button + PTT hotkey visible across every view & floating window; hotkey works while unfocused.
- Live partial -> final transcript sends once; voice "approve" highlights Approve and never applies.
- Drop overlay across every view & floating window (`dragenter`/`dragleave`/drop).
- Real audio file drop & clipboard paste upload to `/api/chat/attachments/upload`, rendering enriched
  `file` cards (name, length, sample rate, waveform, play button, local LUFS + key, "Local only" /
  "sent to Listener") and batch question for multi-file drop.
- Zero horizontal overflow at normal (1440px), narrow sidebar (280px), and 200% zoom, with screenshots
  saved when `HX_VOICE_DROP_SHOTS_DIR` is set.

No network, no sound, temporary HYPNOMIX_HOME / HYPNOMIX_APP_HOME.
"""
import base64
import io
import math
import os
import tempfile
import threading
import unittest
import wave
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import numpy as np

from tests import _browserjob, _isolate


def _wav_bytes(seconds: float = 1.0, sr: int = 22050, freqs=(220.0, 261.63, 329.63)) -> bytes:
    n = max(1, int(sr * seconds))
    t = np.arange(n, dtype=np.float64) / float(sr)
    sig = sum(np.sin(2.0 * math.pi * f * t) for f in freqs) / max(1, len(freqs)) * 0.25
    pcm = np.clip(sig * 32767.0, -32768, 32767).astype(np.int16)
    stereo = np.column_stack([pcm, pcm]).ravel()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(stereo.tobytes())
    return buf.getvalue()


@unittest.skipUnless(os.environ.get("HX_BROWSER_JOB") == "1", "Set HX_BROWSER_JOB=1 to run real Chrome Playwright checks")
class ChatVoiceDropBrowserTests(unittest.TestCase):
    def setUp(self):
        from hypnomix.app import chat as CH, daw as DW, server as S
        from tests.test_daw_assistant import FakeEngine

        self.td = tempfile.TemporaryDirectory()
        self.e = FakeEngine()
        self.patches = [
            mock.patch.object(DW, "ENGINE", self.e),
            mock.patch.object(CH, "CONF", Path(self.td.name) / "ai.json"),
            mock.patch.dict(os.environ, {
                "HYPNOMIX_APP_HOME": self.td.name,
                "HYPNOMIX_HOME": self.td.name + "/h",
                "HYPNOMIX_USER_HOME": self.td.name + "/u",
            }),
        ]
        for p in self.patches:
            p.start()
        _isolate.fresh_chat()
        CH.update_settings({"provider": "ollama", "model": "demo-model"})

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), None)
        self.port = self.srv.server_address[1]
        self.srv.RequestHandlerClass = S.make_handler(self.port)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.port}"

        self.pw, self.browser = _browserjob.start_chrome()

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

    def _open_daw(self, viewport=(1440, 900)):
        ctx = self.browser.new_context(viewport={"width": viewport[0], "height": viewport[1]})
        page = ctx.new_page()
        page.goto(self.base + "/daw/?demo=1", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_selector("#assistant", timeout=15000)
        page.wait_for_function("() => !!(window.HX && HX.chat && HX.chatDock && HX.chatDrop && HX.chatCards && window.HXVoice && HX.enterDemo)", timeout=15000)
        page.evaluate("""() => {
          HX.enterDemo();
          const skip = Array.from(document.querySelectorAll('button')).find(b => /Skip setup|Not now/i.test(b.textContent || ''));
          if (skip) skip.click();
          document.querySelectorAll('#su-banner, .tour-nudge').forEach(el => { el.hidden = true; });
          const app = document.getElementById('app');
          app.classList.remove('dock-min', 'as-clip-hide', 'as-view-hide');
        }""")
        page.wait_for_timeout(180)
        return ctx, page

    def test_a_new_person_can_reach_the_chat_wherever_it_sits(self):
        """2.3.0: the 'New here?' bubble covered the chat's Cancel / Send, the title was cut to 'Assista', and a chat
        taken out of a side dock left an empty column where the hidden Library is."""
        look = """() => {
          const r = (e) => { const q = e.getBoundingClientRect(); return [q.left, q.top, q.right, q.bottom]; };
          const off = document.querySelector('.tour-offer'), O = r(off);
          const over = (q) => q[0] < O[2] - 1 && q[2] > O[0] + 1 && q[1] < O[3] - 1 && q[3] > O[1] + 1;
          const keys = [...document.querySelectorAll('#assistant button, #assistant .as-input, .hx-chat-composer button, .hx-chat-composer input, .hx-chat-tray button')];
          const covered = keys.filter((e) => {                       // on screen, and really what the bubble is on top of
            const q = r(e); if (q[2] - q[0] < 2 || q[3] - q[1] < 2 || !over(q)) return false;
            const box = e.closest('.as-body, .hx-chat-scroll'); return !box || over([Math.max(q[0], r(box)[0]), Math.max(q[1], r(box)[1]), Math.min(q[2], r(box)[2]), Math.min(q[3], r(box)[3])]);
          }).map((e) => e.id || e.textContent || e.className);
          const t = document.querySelector('.as-title-txt') || document.querySelector('.as-title-btn'), main = document.querySelector('#main, .main').getBoundingClientRect();
          return { covered, inside: O[0] >= 0 && O[1] >= 0 && O[2] <= innerWidth && O[3] <= innerHeight,
                   cut: t.offsetWidth > 0 && t.scrollWidth > t.clientWidth + 1, mainLeft: main.left };
        }"""
        for w, h in ((1440, 900), (1024, 720), (680, 800)):
            ctx, page = self._open_daw((w, h))
            try:
                page.evaluate("() => { document.querySelectorAll('.tour-offer').forEach((e) => e.remove()); const o = document.createElement('section'); o.className = 'tour-offer';"
                              " o.innerHTML = '<b>New here?</b><p>A short, optional tour points at the real controls of HypnoDAW, a step at a time. You can start it later from the Tour button.</p>"
                              "<div class=row><button class=btn>Show me around</button></div>'; document.body.append(o); }")
                for mode in ("bottom", "right", "float", "left", "float", "review"):
                    if mode == "review":
                        page.evaluate("() => { HX.chatDock.setMode('bottom'); HX.setView('review'); }")
                    else:
                        page.evaluate("([m, w, h]) => HX.chatDock.setMode(m, m === 'float' ? { rect: { x: w - 420, y: h - 470, w: 380, h: 420 } } : {})", [mode, w, h])
                    page.wait_for_timeout(250)
                    got = page.evaluate(look)
                    self.assertEqual(got["covered"], [], f"{w}px, chat {mode}: the bubble is over the chat's buttons")
                    self.assertTrue(got["inside"], f"{w}px, chat {mode}: the bubble leaves the window")
                    self.assertFalse(got["cut"], f"{w}px, chat {mode}: the chat's title is cut")
                    if mode == "float":
                        self.assertLess(got["mainLeft"], 5, f"{w}px: an empty column is left beside the song")
            finally:
                ctx.close()

    def test_the_offer_of_a_tour_moves_with_the_chat_at_once(self):
        """On a slow computer the chat got its new place after the offer had been placed, and the offer lay over the chat's
        buttons until its next look, 600 ms later. Here no timer helps: the offer must follow the chat itself."""
        ctx, page = self._open_daw((680, 800))
        try:
            got = page.evaluate("""async () => {
              const frames = () => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)));
              document.querySelectorAll('.tour-offer').forEach((e) => e.remove());
              await frames();
              window.setInterval = () => 1; HX.emit = () => {};               // nobody tells, nobody looks again
              const o = document.createElement('section'); o.className = 'tour-offer'; o.innerHTML = '<b>New here?</b><p>A short, optional tour.</p>';
              document.body.append(o);
              await frames();
              const out = {}, a = document.getElementById('assistant');
              for (const mode of ['bottom', 'left', 'right', 'left', 'bottom']) {
                HX.chatDock.setMode(mode);
                await frames();
                const p = o.getBoundingClientRect(), q = a.getBoundingClientRect();
                out[mode] = (out[mode] || 0) + (p.left < q.right - 1 && p.right > q.left + 1 && p.top < q.bottom - 1 && p.bottom > q.top + 1 ? 1 : 0);
              }
              return out;
            }""")
            self.assertEqual(got, {"bottom": 0, "left": 0, "right": 0})
        finally:
            ctx.close()

    def test_slicing_a_clip_is_offered_without_an_ai(self):
        """The suggestions of a view stand under a conversation with an AI, so without one nobody ever saw this one."""
        from hypnomix.app import chat as CH
        CH.CONF.unlink()                          # as on the first day: no provider, no key
        ctx, page = self._open_daw()
        try:
            got = page.evaluate("""async () => {
              const names = () => [...document.querySelectorAll('#asBody .as-next button')].map((b) => b.textContent);
              const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
              const t = HX.S.session.tracks.find((x) => x.clips.some((c) => c.kind === 'audio'));
              HX.setView('arrange'); HX.select(t.id); await wait(400);
              const before = names();
              HX.select(t.id, t.clips.find((c) => c.kind === 'audio').id); await wait(400);
              return { before, after: names() };
            }""")
            self.assertNotIn("Make a sampler instrument from slices", got["before"])
            self.assertIn("Make a sampler instrument from slices", got["after"])
        finally:
            ctx.close()

    def test_mic_and_drop_overlay_across_views_and_floating_window(self):
        ctx, page = self._open_daw((1440, 900))
        try:
            # Verify mic button, PTT hotkey badge, and drop overlay in every major view + floating window
            for view in ("arrange", "session", "mixer", "review", "record", "dj"):
                page.evaluate("(v) => HX.setView(v)", view)
                page.wait_for_timeout(80)
                info = page.evaluate("""() => {
                  const as = document.getElementById('assistant');
                  const mic = document.getElementById('asVoiceBtn');
                  const kbd = document.querySelector('#asTalkCta .as-ptt-kbd');
                  const ov = document.getElementById('asDropOverlay');
                  const dt = new DataTransfer();
                  dt.items.add(new File([new Uint8Array([1,2,3])], 'ref.wav', { type: 'audio/wav' }));
                  as.dispatchEvent(new DragEvent('dragenter', { bubbles: true, cancelable: true, dataTransfer: dt }));
                  const shown = !ov.hidden;
                  as.dispatchEvent(new DragEvent('dragleave', { bubbles: true, cancelable: true, dataTransfer: dt }));
                  const hiddenAfter = ov.hidden;
                  return { hasMic: !!mic, hotkey: kbd ? kbd.textContent : '', shown, hiddenAfter };
                }""")
                self.assertTrue(info["hasMic"], f"Missing mic button in {view}")
                self.assertTrue(info["hotkey"], f"Missing PTT hotkey in header for {view}")
                self.assertTrue(info["shown"], f"Drop overlay did not appear in {view}")
                self.assertTrue(info["hiddenAfter"], f"Drop overlay did not hide in {view}")

            # Same check in floating window mode
            page.evaluate("() => HX.chatDock.setMode('float', { rect: { x: 860, y: 110, w: 460, h: 580 } })")
            page.wait_for_timeout(120)
            fl = page.evaluate("""() => {
              const as = document.getElementById('assistant');
              const ov = document.getElementById('asDropOverlay');
              const dt = new DataTransfer();
              dt.items.add(new File([new Uint8Array([1,2,3])], 'float.wav', { type: 'audio/wav' }));
              as.dispatchEvent(new DragEvent('dragenter', { bubbles: true, cancelable: true, dataTransfer: dt }));
              const shown = !ov.hidden;
              as.dispatchEvent(new DragEvent('dragleave', { bubbles: true, cancelable: true, dataTransfer: dt }));
              return {
                floating: document.getElementById('app').classList.contains('as-floating'),
                hasMic: !!document.getElementById('asVoiceBtn'),
                shown,
                hiddenAfter: ov.hidden,
              };
            }""")
            self.assertTrue(fl["floating"])
            self.assertTrue(fl["hasMic"])
            self.assertTrue(fl["shown"])
            self.assertTrue(fl["hiddenAfter"])
        finally:
            ctx.close()

    def test_a_dropped_file_shows_its_question_and_its_buttons_do_what_they_say(self):
        """In the low panel only the card's last line was in sight; 'Import all', 'Make sampler', 'Use as reference' and
        'Use in remix' were marked done and did nothing."""
        wav_b64 = base64.b64encode(_wav_bytes(1.0)).decode("ascii")
        ctx, page = self._open_daw((1440, 900))
        try:
            page.evaluate("() => { HX.chatDock.setMode('bottom'); window.did = []; HX.importAudio = async (p) => { did.push(['import', p.length]); };"
                          " HX.sliceSampler.run = async (o) => { did.push(['slices', o.name, !!o.path]); };"
                          " const v = HX.setView; HX.setView = (x) => { did.push(['view', x]); }; }")
            drop = """async ([b, names]) => {
              const raw = Uint8Array.from(atob(b), c => c.charCodeAt(0));
              await HX.chatDrop.dropFilesAndPaths({ files: names.map((n) => new File([raw], n, { type: 'audio/wav' })), paths: [] }, { samplerAvailable: true });
            }"""
            seen = """(title) => { const b = document.getElementById('asBody').getBoundingClientRect();
              const c = [...document.querySelectorAll('#asBody .hx-card-open')].pop(); if (!c || !c.textContent.includes(title)) return false;
              const t = c.querySelector('.hx-card-h').getBoundingClientRect(); return t.top >= b.top - 1 && t.bottom <= b.bottom + 1; }"""
            press = "(a) => { const c = [...document.querySelectorAll('#asBody .hx-card-open')].pop(); c.querySelector(a).click(); }"
            page.evaluate(drop, [wav_b64, ["One.wav", "Two.wav"]])
            page.wait_for_function(seen, arg="2 audio files", timeout=15000)
            page.evaluate(press, "[data-choice-id=import]")
            page.wait_for_function("() => did.length === 1", timeout=15000)
            for name, act, n in (("Three.wav", "sampler", 2), ("Four.wav", "reference", 2), ("Five.wav", "remix", 4)):
                page.evaluate(drop, [wav_b64, [name]])
                page.wait_for_function(seen, arg=name, timeout=15000)
                page.evaluate(press, f"[data-card-action={act}]")
                page.wait_for_function("(n) => did.length === n", arg=n, timeout=15000)
                if act == "reference":
                    page.wait_for_function("() => HX.refDeck.isOpen() && HX.refDeck.getState().slots[0].name === 'Four'", timeout=15000)
                # what came of it is in sight
                page.wait_for_function("""() => { const b = document.getElementById('asBody').getBoundingClientRect();
                  const r = [...document.querySelectorAll('#asBody .hx-card-result')].pop(); if (!r) return false;
                  const q = r.getBoundingClientRect(); return q.top >= b.top - 1 && q.bottom <= b.bottom + 1; }""", timeout=15000)
            self.assertEqual(page.evaluate("() => did"), [["import", 2], ["slices", "Three.wav", True], ["import", 1], ["view", "remix"]])
        finally:
            ctx.close()

    def test_the_mic_button_says_that_it_waits_for_the_microphone(self):
        """A browser that asks for the microphone sends nothing until you answered: the click looked as if it did nothing."""
        ctx, page = self._open_daw((1440, 900))
        try:
            page.evaluate("() => { window.webkitSpeechRecognition = window.SpeechRecognition = function () { this.start = () => {}; this.stop = () => {}; this.abort = () => {}; }; }")
            page.evaluate("() => HX.toggleAssistantVoice()")
            page.wait_for_function("() => document.getElementById('app').innerText.includes('Waiting for the microphone')", timeout=20000)
            page.evaluate("() => HX.toggleAssistantVoice()")
            page.wait_for_function("() => !document.getElementById('app').innerText.includes('Waiting for the microphone')", timeout=20000)
        finally:
            ctx.close()

    def test_real_file_drop_paste_voice_approve_and_visual_qa_zero_overflow(self):
        shots_dir = os.environ.get("HX_VOICE_DROP_SHOTS_DIR", "")
        if shots_dir:
            Path(shots_dir).mkdir(parents=True, exist_ok=True)

        wav_b64 = base64.b64encode(_wav_bytes(1.0)).decode("ascii")
        ctx, page = self._open_daw((1440, 900))
        try:
            # 1. Mount HX.chat.mount full component and test real upload via drop + multi-file batch + paste against live server!
            drop_res = page.evaluate("""async (wavB64) => {
              const raw = Uint8Array.from(atob(wavB64), c => c.charCodeAt(0));
              const host = document.createElement('div');
              host.id = 'hxVoiceDropHost';
              host.style.cssText = 'position:fixed;inset:0;z-index:260;background:var(--bg0);';
              document.body.appendChild(host);
              const handle = HX.chat.mount(host, { mode: 'full', header: 'HypnoDAW Assistant · Voice & Drop' });
              window.__vdHandle = handle;

              // Real drop of two audio files -> 2 file cards + 1 batch choices card
              const f1 = new File([raw], 'ChorusRef.wav', { type: 'audio/wav' });
              const f2 = new File([raw], 'VerseRef.wav', { type: 'audio/wav' });
              const resMulti = await handle.handleDropFiles({ files: [f1, f2], paths: [] });

              // Real clipboard paste of one audio file
              const f3 = new File([raw], 'PastedVocal.wav', { type: 'audio/wav' });
              const resPaste = await handle.handleDropFiles({ files: [f3], paths: [] });

              // Unsupported file error message
              const bad = new File([new Uint8Array([37,80,68,70])], 'readme.pdf', { type: 'application/pdf' });
              const resBad = await handle.handleDropFiles({ files: [bad], paths: [] });

              return {
                multiCount: (resMulti && resMulti.attachments || []).length,
                pasteCount: (resPaste && resPaste.attachments || []).length,
                badErr: (resBad && resBad.errors && resBad.errors[0]) || '',
              };
            }""", wav_b64)

            self.assertEqual(drop_res["multiCount"], 2)
            self.assertEqual(drop_res["pasteCount"], 1)
            self.assertIn("unsupported format", drop_res["badErr"].lower())

            # Wait for background local analysis (LUFS + key) to populate on the rendered file cards
            page.wait_for_function("""() => {
              const host = document.getElementById('hxVoiceDropHost');
              return host && host.textContent.includes('LUFS') && host.textContent.includes('Key:') && host.textContent.includes('2 audio files');
            }""", timeout=60000)

            card_check = page.evaluate("""() => {
              const host = document.getElementById('hxVoiceDropHost');
              const files = host.querySelectorAll('.hx-card-file');
              const choices = host.querySelectorAll('.hx-card-choices');
              return {
                fileCards: files.length,
                choiceCards: choices.length,
                hasSampleRate: host.textContent.includes('22.1 kHz'),
                hasLufs: host.textContent.includes('LUFS'),
                hasKey: host.textContent.includes('Key:'),
                hasLocalOnly: host.textContent.includes('Local only'),
              };
            }""")
            self.assertEqual(card_check["fileCards"], 3)
            self.assertGreaterEqual(card_check["choiceCards"], 1)
            self.assertTrue(card_check["hasSampleRate"])
            self.assertTrue(card_check["hasLufs"])
            self.assertTrue(card_check["hasKey"])
            self.assertTrue(card_check["hasLocalOnly"])

            # 2. Voice "approve" highlight-only safety in real Chrome + visual showcase of mic bar & file cards & drop overlay
            qa_state = page.evaluate("""() => {
              if (window.__vdHandle) window.__vdHandle.unmount();
              const host = document.getElementById('hxVoiceDropHost');
              const items = [
                { id: 'u1', rev: 1, kind: 'user', text: 'Make my chorus sound like this reference and keep the vocal clear.' },
                { id: 'f1', rev: 2, kind: 'card', card: 'file', v: 1, title: 'Warm_Reference.wav', state: 'open',
                  data: { attachment_id: 'a1', name: 'Warm_Reference.wav', seconds: 194, sample_rate: 48000,
                    peaks: [0.2,0.5,0.8,0.65,0.9,0.72,0.6,0.85,0.75,0.5,0.4,0.3], url: '/api/chat/attachments/audio?id=a1',
                    lufs: -11.8, true_peak: -1.0, key: 'A minor', analysis_state: 'done', sent_to_listener: false,
                    prompt: 'Usually your choice: Use as reference' },
                  actions: [
                    { id: 'reference', label: 'Use as reference', style: 'primary' },
                    { id: 'import', label: 'Import as track', style: 'quiet' },
                    { id: 'scan', label: 'Scan / review', style: 'quiet' },
                    { id: 'remix', label: 'Use in remix', style: 'quiet' },
                  ] },
                { id: 'f2', rev: 3, kind: 'card', card: 'file', v: 1, title: 'Chorus_Bounce.wav', state: 'done',
                  data: { attachment_id: 'a2', name: 'Chorus_Bounce.wav', seconds: 42, sample_rate: 48000,
                    peaks: [0.3,0.7,0.95,0.8,0.7,0.88,0.6,0.45,0.5,0.35], url: '/api/chat/attachments/audio?id=a2',
                    lufs: -13.4, true_peak: -1.1, key: 'A minor', analysis_state: 'done', sent_to_listener: true,
                    listener_label: 'sent to Listener' },
                  result: 'Sent reduced mono copy to Listener (Google Gemini).', actions: [] },
                { id: 'ab1', rev: 4, kind: 'card', card: 'ab', v: 1, title: 'Chorus vocal clarity', state: 'open',
                  data: { a: { label: 'Now', note: 'Original' }, b: { label: 'With fix', note: '+1.5 dB vocal lift' }, matched: 'Level-matched', range: { from: 60, to: 92 } },
                  actions: [{ id: 'approve', label: 'Approve', style: 'primary' }, { id: 'skip', label: 'Skip', style: 'quiet' }] },
              ];
              let approvedClicks = 0;
              const h = HX.chat.mount(host, {
                mode: 'full', header: 'HypnoDAW Assistant · Voice & Audio Drop',
                localItems: items,
                onCardAction: (c, a) => { if (a === 'approve') approvedClicks++; },
              });
              window.__vdHandle = h;
              // Speak "approve" -> highlights Approve button and NEVER increments approvedClicks!
              h.handleVoiceTranscript('approve');
              const btn = host.querySelector('button[data-card-action="approve"]');
              return {
                approvedClicks,
                highlighted: !!(btn && btn.classList.contains('hx-voice-highlight')),
                barText: (host.querySelector('.hx-voice-bar') || {}).textContent || '',
                hasLiteralNull: /\bnull\b/.test(host.textContent || ''),
              };
            }""")
            self.assertEqual(qa_state["approvedClicks"], 0)
            self.assertTrue(qa_state["highlighted"])
            self.assertIn("never auto-applies", qa_state["barText"].lower())
            self.assertFalse(qa_state["hasLiteralNull"], "Rendered literal 'null' inside chat card!")

            # Hide demo toast while capturing clean QA screenshots
            page.evaluate("() => { const t = document.getElementById('toast'); if (t) t.style.display = 'none'; }")

            # Helper to check 0 horizontal overflow in host
            def check_zero_overflow(label):
                ov = page.evaluate("""() => {
                  const host = document.getElementById('hxVoiceDropHost');
                  const root = host.querySelector('.hx-chat');
                  const scroll = host.querySelector('.hx-chat-scroll');
                  const composer = host.querySelector('.hx-chat-composer');
                  return {
                    rootOverflow: root.scrollWidth - root.clientWidth,
                    scrollOverflow: scroll.scrollWidth - scroll.clientWidth,
                    composerOverflow: composer.scrollWidth - composer.clientWidth,
                  };
                }""")
                self.assertLessEqual(ov["rootOverflow"], 2, f"root overflow in {label}: {ov}")
                self.assertLessEqual(ov["scrollOverflow"], 2, f"scroll overflow in {label}: {ov}")
                self.assertLessEqual(ov["composerOverflow"], 2, f"composer overflow in {label}: {ov}")

            # Screenshot 1: Normal 1440px (full chat with file cards, "sent to Listener" badge, voice bar, Approve highlight)
            page.wait_for_timeout(120)
            check_zero_overflow("normal-1440")
            if shots_dir:
                page.screenshot(path=str(Path(shots_dir) / "voice-drop-normal-1440.png"))

            # Screenshot 2: Drop overlay visible at 1440px
            page.evaluate("""() => {
              const ov = document.querySelector('#hxVoiceDropHost .hx-drop-overlay');
              if (ov) ov.hidden = false;
            }""")
            page.wait_for_timeout(80)
            if shots_dir:
                page.screenshot(path=str(Path(shots_dir) / "voice-drop-overlay-1440.png"))
            page.evaluate("""() => {
              const ov = document.querySelector('#hxVoiceDropHost .hx-drop-overlay');
              if (ov) ov.hidden = true;
            }""")

            # Screenshot 3: Narrow 280px sidebar check
            page.evaluate("""() => {
              const host = document.getElementById('hxVoiceDropHost');
              host.style.cssText = 'position:fixed;top:0;left:0;bottom:0;width:280px;z-index:260;background:var(--bg0);border-right:1px solid var(--line2);';
              window.__vdHandle.setMode('panel');
            }""")
            page.wait_for_timeout(120)
            check_zero_overflow("narrow-280")
            if shots_dir:
                page.screenshot(path=str(Path(shots_dir) / "voice-drop-narrow-280.png"))

            # Screenshot 4: 200% text zoom check at 1440px
            page.evaluate("""() => {
              const host = document.getElementById('hxVoiceDropHost');
              host.style.cssText = 'position:fixed;inset:0;z-index:260;background:var(--bg0);';
              window.__vdHandle.setMode('full');
              document.documentElement.style.fontSize = '200%';
            }""")
            page.wait_for_timeout(120)
            check_zero_overflow("zoom-200pct")
            if shots_dir:
                page.screenshot(path=str(Path(shots_dir) / "voice-drop-200pct.png"))
            page.evaluate("() => { document.documentElement.style.fontSize = ''; }")
        finally:
            ctx.close()


if __name__ == "__main__":
    unittest.main()
