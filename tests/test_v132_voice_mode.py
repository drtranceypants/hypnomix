"""Tests for AI Assistant Voice Mode (`hypnomix/app/voice.js`, Studio `assistant.js`,
Standalone `chat.js`, `/voice.js` route, and native macOS Swift Speech bridge).
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

import tests._isolate  # noqa: F401
from hypnomix.app import access, chat
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
VOICE_JS = ROOT / "hypnomix" / "app" / "voice.js"
ASSISTANT_JS = ROOT / "hypnomix" / "app" / "daw" / "js" / "assistant.js"
CHAT_JS = ROOT / "hypnomix" / "app" / "chat.js"
SWIFT = ROOT / "macapp" / "Hypnomix.swift"
NODE = shutil.which("node")


class TestVoiceMode(unittest.TestCase):
    def test_voice_js_route_and_public_allowlist(self):
        res = chat.handle_get("/voice.js", {})
        self.assertIsNotNone(res)
        code, body, ctype = res
        self.assertEqual(code, 200)
        self.assertIn("javascript", ctype)
        self.assertIn(b"window.HXVoice", body)
        self.assertIn("/voice.js", access.GET_PUBLIC_ROUTES)

    def test_js_syntax_and_wiring_present(self):
        self.assertIsNotNone(NODE, "node is required")
        for p in (VOICE_JS, ASSISTANT_JS, CHAT_JS):
            r = subprocess.run([NODE, "--check", str(p)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(20))
            self.assertEqual(r.returncode, 0, f"{p.name}: {r.stderr}")
        as_txt = ASSISTANT_JS.read_text(encoding="utf-8")
        self.assertIn("#asVoiceBtn", as_txt)
        self.assertIn("#asSpeakBtn", as_txt)
        self.assertIn("HX.toggleAssistantVoice", as_txt)
        self.assertIn("window.HXVoice", as_txt)
        ch_txt = CHAT_JS.read_text(encoding="utf-8")
        self.assertIn('id="cvoice"', ch_txt)
        self.assertIn('id="cspeak"', ch_txt)
        self.assertIn("window.HXVoice", ch_txt)
        sw_txt = SWIFT.read_text(encoding="utf-8")
        self.assertIn("NativeVoiceController", sw_txt)
        self.assertIn('"hxVoice"', sw_txt)
        self.assertIn("SFSpeechRecognizer", sw_txt)

    def test_voice_controller_native_mac_and_web_speech_behavior(self):
        self.assertIsNotNone(NODE, "node is required")
        harness = r"""
const fs = require('fs'), vm = require('vm');
const code = fs.readFileSync(process.argv[1], 'utf8');

function runScenario(mode) {
  const posted = [];
  const spoken = [];
  let canceledTts = 0;
  const docListeners = {};
  const winListeners = {};
  const store = new Map();
  let lastRecog = null;

  class FakeSpeechRecognition {
    constructor() { lastRecog = this; this.stopped = false; this.aborted = false; }
    start() { if (this.onstart) this.onstart(); }
    stop() { this.stopped = true; if (this.onend) this.onend(); }
    abort() { this.aborted = true; if (this.onend) this.onend(); }
  }

  const windowObj = {
    localStorage: { getItem: (k) => store.get(k) || null, setItem: (k, v) => store.set(k, String(v)) },
    navigator: { language: 'en-US' },
    SpeechSynthesisUtterance: function (t) { this.text = t; },
    speechSynthesis: {
      speak: (u) => spoken.push(u.text),
      cancel: () => { canceledTts += 1; },
    },
    addEventListener: (t, fn) => { (winListeners[t] = winListeners[t] || []).push(fn); },
  };
  if (mode === 'native-mac') {
    windowObj.webkit = { messageHandlers: { hxVoice: { postMessage: (m) => posted.push(m) } } };
  } else if (mode === 'web-speech') {
    windowObj.webkitSpeechRecognition = FakeSpeechRecognition;
  }
  const documentObj = {
    hidden: false,
    addEventListener: (t, fn) => { (docListeners[t] = docListeners[t] || []).push(fn); },
  };
  const ctx = Object.assign({}, windowObj, { window: windowObj, document: documentObj, console });
  vm.runInNewContext(code, ctx);
  const V = windowObj.HXVoice;
  const cap = V.supported();
  const events = [];

  if (mode === 'native-mac') {
    V.setSpeakEnabled(true);
    V.speak('Turn **Lead Vocal** up `2 dB`.\n```json\n{"a":1}\n``` https://example.com');
    const started = V.start({
      onStart: (b) => events.push(['start', b]),
      onStatus: (s) => events.push(['status', s]),
      onPartial: (t) => events.push(['partial', t]),
      onFinal: (t) => events.push(['final', t]),
      onEnd: () => events.push(['end']),
      onError: (e) => events.push(['error', e]),
    });
    V._onNative({ type: 'status', text: 'Waiting for macOS permission' });
    V._onNative({ type: 'ready' });
    V._onNative({ type: 'partial', text: 'turn the bass' });
    V._onNative({ type: 'final', text: 'turn the bass down 2 dB' });
    return { cap, started, posted, spoken, canceledTts, events, listeningAfter: V.isListening() };
  }

  if (mode === 'web-speech') {
    const started = V.start({
      onStart: (b) => events.push(['start', b]),
      onPartial: (t) => events.push(['partial', t]),
      onFinal: (t) => events.push(['final', t]),
      onEnd: () => events.push(['end']),
      onError: (e) => events.push(['error', e]),
    });
    lastRecog.onresult({ results: [{ isFinal: false, 0: { transcript: 'solo the' } }] });
    lastRecog.onresult({ results: [{ isFinal: true, 0: { transcript: 'solo the vocal' } }] });
    lastRecog.onend();
    // Verify hidden tab aborts an active session
    V.start({ onEnd: () => events.push(['aborted_end']) });
    documentObj.hidden = true;
    (docListeners.visibilitychange || []).forEach((fn) => fn());
    return { cap, started, events, aborted: lastRecog.aborted, listeningAfter: V.isListening() };
  }

  const started = V.start({ onError: (e) => events.push(['error', e]) });
  return { cap, started, events };
}

console.log(JSON.stringify({
  nativeMac: runScenario('native-mac'),
  webSpeech: runScenario('web-speech'),
  none: runScenario('none'),
}));
"""
        r = subprocess.run([NODE, "-e", harness, str(VOICE_JS)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(20))
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout.strip())

        nm = data["nativeMac"]
        self.assertEqual(nm["cap"]["backend"], "native-mac")
        self.assertTrue(nm["started"])
        self.assertEqual(nm["posted"], [{"op": "start", "sessionId": 1, "lang": "en-US"}])
        self.assertEqual(nm["spoken"], ["Turn Lead Vocal up 2 dB. link"])
        self.assertGreaterEqual(nm["canceledTts"], 2)  # speak + barge-in on start
        self.assertIn(["partial", "turn the bass"], nm["events"])
        self.assertIn(["final", "turn the bass down 2 dB"], nm["events"])
        self.assertFalse(nm["listeningAfter"])

        ws = data["webSpeech"]
        self.assertEqual(ws["cap"]["backend"], "web-speech")
        self.assertTrue(ws["started"])
        self.assertIn(["partial", "solo the"], ws["events"])
        self.assertIn(["final", "solo the vocal"], ws["events"])
        self.assertTrue(ws["aborted"])
        self.assertFalse(ws["listeningAfter"])

        nn = data["none"]
        self.assertFalse(nn["cap"]["ok"])
        self.assertFalse(nn["started"])
        self.assertEqual(nn["events"][0][0], "error")


if __name__ == "__main__":
    unittest.main()
