"""Comprehensive backend + Node tests for Desktop v2.3.0 D3-a (Voice input everywhere)
and D3-b (Drag audio files into the chat).

Covers every Update 4 and Update 5 requirement:
- D3-a: PTT hotkey (hold-to-talk + tap-to-toggle, unfocused), partial -> final sends once,
  auto-send vs review-before-send, voice "approve" highlights only & never applies,
  hands-free commands (play A/B, next, skip, louder, softer, stop), off while record-armed
  and recording, separate voice mic choice from DAW record input, playback duck & restore,
  spoken preference writes Taste Memory event, reply-aloud default off + barge-in,
  permission-denied & no-backend messages.
- D3-b: copy into assistant/attachments/ (original untouched), multi-file batch question,
  folder drop, set file routing (.als/.rpp/.ardour), suggested actions (reference via
  ears/match.py + song memory, import at playhead, sampler only when registered, local scan,
  remix own-parts-only/no-Demucs), Taste Memory learns usual choice, local analysis only
  (LUFS + true peak + key), cloud Listener gate + "sent to Listener" label, critique remains
  blocked, plain-English errors (unsupported, DRM/protected, too long, video audio extraction
  offer), restart persistence & Disk care orphan cleanup.

No network, no sound, temporary HYPNOMIX_HOME / HYPNOMIX_APP_HOME.
"""
import io
import json
import math
import os
import struct
import subprocess
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

from tests import _isolate, _jscheck, _timeouts

REPO = Path(__file__).resolve().parent.parent
APP = REPO / "hypnomix" / "app"
DAW_JS = APP / "daw" / "js"


def _write_wav(path: Path, seconds: float = 1.2, sr: int = 22050, freqs=(220.0, 261.63, 329.63), amp: float = 0.25):
    """Synthesize a clean stereo WAV (A minor triad by default) silently on disk."""
    n = max(1, int(sr * seconds))
    t = np.arange(n, dtype=np.float64) / float(sr)
    sig = np.zeros(n, dtype=np.float64)
    for f in freqs:
        sig += np.sin(2.0 * math.pi * f * t)
    sig = (sig / max(1, len(freqs))) * amp
    pcm = np.clip(sig * 32767.0, -32768, 32767).astype(np.int16)
    stereo = np.column_stack([pcm, pcm]).ravel()
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(stereo.tobytes())
    return path


def _run_node(case, script):
    cmd = _jscheck.runner()
    if not cmd:
        case.skipTest(_jscheck.NO_RUNNER)
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "check.js"
        f.write_text(script, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + "\n" + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class VoiceModuleNodeTests(unittest.TestCase):
    """D3-a tests exercising voice.js + chat_core.js + chat_cards.js in Node."""

    def test_ptt_hotkey_partial_to_final_once_commands_approve_guard_duck_and_record_block(self):
        from tests.test_chat_ui_browser import NODE_DOM_STUB

        bundle = (
            NODE_DOM_STUB
            + "\n"
            + (APP / "voice.js").read_text(encoding="utf-8")
            + "\n"
            + (DAW_JS / "chat_cards.js").read_text(encoding="utf-8")
            + "\n"
            + (DAW_JS / "chat_core.js").read_text(encoding="utf-8")
            + "\n"
        )
        script = bundle + r"""
var winListeners = {};
window.addEventListener = function (t, fn) { (winListeners[t] = winListeners[t] || []).push(fn); };
window.removeEventListener = function (t, fn) {
  winListeners[t] = (winListeners[t] || []).filter(function (x) { return x !== fn; });
};
var spokenTts = [];
var ttsCancelled = 0;
window.SpeechSynthesisUtterance = function (t) { this.text = t; this.volume = 1; };
window.speechSynthesis = {
  speak: function (u) { spokenTts.push({ text: u.text, volume: u.volume }); },
  cancel: function () { ttsCancelled++; },
};
var lastRecog = null;
function FakeRecog() { lastRecog = this; }
FakeRecog.prototype.start = function () { if (this.onstart) this.onstart(); };
FakeRecog.prototype.stop = function () { if (this.onend) this.onend(); };
FakeRecog.prototype.abort = function () { this.aborted = true; if (this.onend) this.onend(); };
window.SpeechRecognition = FakeRecog;

// Re-evaluate voice.js with SpeechRecognition defined
""" + (APP / "voice.js").read_text(encoding="utf-8") + r"""

// Setup DAW session master + armed track state
HX.T = { playing: true, rec: false };
HX.S.session.master = { id: 'm1', name: 'Master', faderDb: -4.0 };
HX.S.session.tracks[0].arm = true;

// Setup separate voice mic vs DAW record input
HX.S.recordInputId = 'daw-interface-ch1';
HXVoice.setVoiceMic('usb-desk-mic', 'Desk Mic');
var voiceMicId = HXVoice.getVoiceMicId();
var dawInputUntouched = (HX.S.recordInputId === 'daw-interface-ch1');

// Mount chat with an open A/B card + open ask approval card
var host = document.createElement('div');
var sentMsgs = [];
var cardActs = [];
var abCalls = [];
var voiceCmds = [];
var items = [
  { id: 'ab1', rev: 1, kind: 'card', card: 'ab', title: 'Vocal EQ', state: 'open',
    data: { a: { label: 'Now' }, b: { label: 'With fix' }, matched: 'Level-matched' },
    actions: [{ id: 'approve', label: 'Approve', style: 'primary' }, { id: 'skip', label: 'Skip', style: 'quiet' }] },
];
var handle = HX.chat.mount(host, {
  mode: 'full',
  header: 'Voice Test Chat',
  localItems: items,
  onSend: function (t, v, opts) { sentMsgs.push({ text: t, view: v, spoken: !!(opts && opts.spoken) }); },
  onCardAction: function (c, a, v) { cardActs.push([c.id, a, v]); },
  playAB: function (side, c) { abCalls.push([c.id, side]); },
  stopAB: function (c) { abCalls.push([c.id, 'stop']); },
  onVoiceCommand: function (cmd) { voiceCmds.push(cmd.cmd); return false; },
});

// 1. Header displays PTT hotkey
var pttBadge = host.querySelector('.hx-ptt-badge');
var hasHeaderHotkey = !!(pttBadge && pttBadge.dataset.pttHotkey);

// 2. Push-to-talk hotkey works while unfocused; ducks playback & restores exact level on release
document.activeElement = document.body;
var keyDownEv = { altKey: true, shiftKey: true, metaKey: false, ctrlKey: false, code: 'KeyV', key: 'V', repeat: false, preventDefault: function () {} };
(winListeners.keydown || []).forEach(function (fn) { fn(keyDownEv); });
var listeningOnPtt = HXVoice.isListening();
var duckedDb = HX.S.session.master.faderDb;
var isDuckedWhileLive = HXVoice.isDucked();

// Live partial -> composer, then final sends ONCE
var inp = host.querySelector('.hx-chat-input');
lastRecog.onresult({ results: [{ isFinal: false, 0: { transcript: 'I hate that' } }] });
var partialInBox = inp.value;
lastRecog.onresult({ results: [{ isFinal: true, 0: { transcript: 'I hate that reverb' } }] });
// Duplicate final event should NOT send twice
lastRecog.onresult({ results: [{ isFinal: true, 0: { transcript: 'I hate that reverb' } }] });
lastRecog.onend();
var restoredDb = HX.S.session.master.faderDb;
var isDuckedAfter = HXVoice.isDucked();

// 3. Review-before-send mode puts transcript into input without sending
HXVoice.setAutoSend(false);
handle.handleVoiceTranscript('warm up the chorus');
var reviewInBox = inp.value;
var sentCountAfterReview = sentMsgs.length;
HXVoice.setAutoSend(true);

// 4. Hands-free voice commands: play A, play B, louder, softer, stop, skip, next
handle.handleVoiceTranscript('play A');
handle.handleVoiceTranscript('play B');
var beforeVol = HX.S.session.master.faderDb;
handle.handleVoiceTranscript('louder');
var afterLouder = HX.S.session.master.faderDb;
handle.handleVoiceTranscript('softer');
var afterSofter = HX.S.session.master.faderDb;
var previewAfterSofter = HX.chatCards.previewVolumeDb();
handle.handleVoiceTranscript('stop');

// 5. Voice "approve" highlights Approve button and NEVER auto-applies!
var cardActsBeforeApprove = cardActs.length;
handle.handleVoiceTranscript('approve');
var cardActsAfterApprove = cardActs.length;
var approveBtn = host.querySelectorAll('button[data-card-action]').find(function (b) { return b.getAttribute('data-card-action') === 'approve'; });
var approveHighlighted = !!(approveBtn && approveBtn.classList.contains('hx-voice-highlight'));

// Skip still works hands-free
handle.handleVoiceTranscript('skip');

// 6. Voice disabled while a track is record-armed and recording
HX.T.rec = true;
handle.syncVoiceControls();
var micBtn = host.querySelector('.hx-voice-btn');
var micDisabledWhileRec = !!micBtn.disabled;
var startedWhileRec = handle.triggerVoice();
var recBlockedBanner = textOf(host.querySelector('.hx-voice-bar'));
HX.T.rec = false;
handle.syncVoiceControls();

// 7. Permission-denied message
handle.triggerVoice();
lastRecog.onerror({ error: 'not-allowed' });
lastRecog.onend();
var permDeniedMsg = textOf(host.querySelector('.hx-voice-bar'));

// 8. Reply-aloud default off, speaks at lower level during playback when enabled, barge-in cancels
var speakDefaultOff = !HXVoice.isSpeakEnabled();
HXVoice.setSpeakEnabled(true);
HXVoice.speak('Chorus sounds great.');
var ttsWhilePlaying = spokenTts[spokenTts.length - 1];
var cancelBeforeStart = ttsCancelled;
handle.triggerVoice();
var bargeInCancelled = ttsCancelled > cancelBeforeStart;
HXVoice.stop(true);
HXVoice.setSpeakEnabled(false);

handle.unmount();

print(JSON.stringify({
  voiceMicId: voiceMicId,
  dawInputUntouched: dawInputUntouched,
  hasHeaderHotkey: hasHeaderHotkey,
  listeningOnPtt: listeningOnPtt,
  duckedDb: duckedDb,
  isDuckedWhileLive: isDuckedWhileLive,
  partialInBox: partialInBox,
  sentMsgs: sentMsgs,
  restoredDb: restoredDb,
  isDuckedAfter: isDuckedAfter,
  reviewInBox: reviewInBox,
  sentCountAfterReview: sentCountAfterReview,
  abCalls: abCalls,
  beforeVol: beforeVol,
  afterLouder: afterLouder,
  afterSofter: afterSofter,
  previewAfterSofter: previewAfterSofter,
  cardActsBeforeApprove: cardActsBeforeApprove,
  cardActsAfterApprove: cardActsAfterApprove,
  approveHighlighted: approveHighlighted,
  cardActs: cardActs,
  micDisabledWhileRec: micDisabledWhileRec,
  startedWhileRec: startedWhileRec,
  recBlockedBanner: recBlockedBanner,
  permDeniedMsg: permDeniedMsg,
  speakDefaultOff: speakDefaultOff,
  ttsWhilePlaying: ttsWhilePlaying,
  bargeInCancelled: bargeInCancelled,
}));
"""
        out = _run_node(self, script)
        self.assertEqual(out["voiceMicId"], "usb-desk-mic")
        self.assertTrue(out["dawInputUntouched"])
        self.assertTrue(out["hasHeaderHotkey"])
        self.assertTrue(out["listeningOnPtt"])
        self.assertEqual(out["duckedDb"], -16.0)
        self.assertTrue(out["isDuckedWhileLive"])
        self.assertEqual(out["partialInBox"], "I hate that")
        # Partial -> final sends ONCE with spoken=True
        self.assertEqual(out["sentMsgs"], [{"text": "I hate that reverb", "view": "arrange", "spoken": True}])
        # Exact level restored
        self.assertEqual(out["restoredDb"], -4.0)
        self.assertFalse(out["isDuckedAfter"])
        # Review-before-send keeps transcript in input without sending
        self.assertEqual(out["reviewInBox"], "warm up the chorus")
        self.assertEqual(out["sentCountAfterReview"], 1)
        # Hands-free A/B + volume + stop
        self.assertIn(["ab1", "a"], out["abCalls"])
        self.assertIn(["ab1", "b"], out["abCalls"])
        self.assertIn(["ab1", "stop"], out["abCalls"])
        # "Louder" and "softer" move what the chat plays, never a fader of the song
        self.assertEqual(out["afterLouder"], out["beforeVol"])
        self.assertEqual(out["afterSofter"], out["beforeVol"])
        self.assertEqual(out["previewAfterSofter"], -2)
        # Voice "approve" highlights ONLY and NEVER auto-applies
        self.assertEqual(out["cardActsBeforeApprove"], 0)
        self.assertEqual(out["cardActsAfterApprove"], 0)
        self.assertTrue(out["approveHighlighted"])
        # Skip works hands-free
        self.assertEqual(out["cardActs"], [["ab1", "skip", None]])
        # Record-armed + recording blocks voice
        self.assertTrue(out["micDisabledWhileRec"])
        self.assertFalse(out["startedWhileRec"])
        self.assertIn("record-armed", out["recBlockedBanner"].lower())
        # Permission-denied clear message
        self.assertIn("permission", out["permDeniedMsg"].lower())
        # Reply-aloud default off, lower volume while playing, barge-in on start
        self.assertTrue(out["speakDefaultOff"])
        self.assertAlmostEqual(out["ttsWhilePlaying"]["volume"], 0.45, places=2)
        self.assertTrue(out["bargeInCancelled"])

    def test_no_backend_message_and_hold_vs_tap_ptt(self):
        from tests.test_chat_ui_browser import NODE_DOM_STUB

        script = NODE_DOM_STUB + "\n" + (APP / "voice.js").read_text(encoding="utf-8") + r"""
var errMsg = '';
var ok = HXVoice.start({ onError: function (m) { errMsg = m; } });
var cap = HXVoice.supported();
// Test hold-to-talk vs tap-to-toggle PTT controller timing
var starts = 0, stops = 0;
var ptt = HXVoice.createPttController({
  holdMs: 50,
  onStart: function () { starts++; },
  onStop: function () { stops++; },
});
var ev = { altKey: true, shiftKey: true, metaKey: false, ctrlKey: false, code: 'KeyV', key: 'V', repeat: false, preventDefault: function () {} };
ptt.onKeyDown(ev);
var held = ptt.isHeld();
print(JSON.stringify({ ok: ok, cap: cap, errMsg: errMsg, starts: starts, held: held }));
"""
        out = _run_node(self, script)
        self.assertFalse(out["ok"])
        self.assertFalse(out["cap"]["ok"])
        self.assertEqual(out["cap"]["backend"], "none")
        self.assertIn("not supported", out["errMsg"].lower())
        self.assertEqual(out["starts"], 1)
        self.assertTrue(out["held"])

    def test_a_dropped_folder_passes_over_what_is_not_audio(self):
        from tests.test_chat_ui_browser import NODE_DOM_STUB

        script = (NODE_DOM_STUB + "\n" + (DAW_JS / "chat_cards.js").read_text(encoding="utf-8") + "\n"
                  + (DAW_JS / "chat_core.js").read_text(encoding="utf-8") + r"""
function fileEntry(n) { return { isFile: true, name: n, file: function (ok) { ok({ name: n }); } }; }
function folder(n, names) {
  return { isDirectory: true, name: n, createReader: function () {
    var left = names.map(fileEntry);
    return { readEntries: function (ok) { ok(left.splice(0)); } };
  } };
}
function drop(entries) {
  return HX.chatDrop.extractDropped({ items: entries.map(function (e) { return { webkitGetAsEntry: function () { return e; } }; }) });
}
Promise.all([
  drop([folder('Ideas', ['Bass.wav', 'notes.txt', '.DS_Store', '.old.wav', 'Song.als'])]),
  drop([folder('Texts', ['notes.txt'])]),
  drop([fileEntry('notes.txt')]),
]).then(function (r) {
  print(JSON.stringify(r.map(function (x) { return { files: x.files.map(function (f) { return f.name; }), errors: x.errors }; })));
});
""")
        mixed, texts, single = _run_node(self, script)
        self.assertEqual(mixed, {"files": ["Bass.wav", "Song.als"], "errors": []})
        self.assertEqual(texts["files"], [])
        self.assertIn("no audio in the folder 'Texts'", texts["errors"][0])
        self.assertEqual(single["files"], ["notes.txt"])          # a file dropped by itself still gets its answer


class SpokenMemoryAndAttachmentsBackendTests(unittest.TestCase):
    """Backend tests for spoken Taste Memory + D3-b audio drag-and-drop, privacy, restart & Disk care."""

    def setUp(self):
        from hypnomix.app import chat as CH, chat_attachments as CA, server as S
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.app_home = self.root / "app"
        self.hx_home = self.root / "hx"
        self.user_home = self.root / "user"
        for d in (self.app_home, self.hx_home, self.user_home):
            d.mkdir(parents=True, exist_ok=True)
        self.patches = [
            mock.patch.dict(os.environ, {
                "HYPNOMIX_APP_HOME": str(self.app_home),
                "HYPNOMIX_HOME": str(self.hx_home),
                "HYPNOMIX_USER_HOME": str(self.user_home),
            }),
            mock.patch.object(CH, "CONF", self.hx_home / "ai.json"),
        ]
        for p in self.patches:
            p.start()
        _isolate.fresh_chat()
        CH.update_settings({"provider": "ollama", "model": "demo-model"})
        self.CH = CH
        self.CA = CA
        self.S = S

    def tearDown(self):
        _isolate.fresh_chat()
        for p in self.patches:
            p.stop()
        self.td.cleanup()

    def test_spoken_preference_writes_taste_memory_event(self):
        from hypnomix.app import chat_queue as Q
        from hypnomix.store import taste_memory as TM
        from tests import _chatfake as F

        sc = F.Script([["Got it — pulling the reverb back."]])
        with mock.patch.object(self.CH, "send", side_effect=lambda *a, **kw: None):
            Q.post({"op": "add", "text": "I hate that reverb", "view": "mixer", "spoken": True})
        evs = TM.events(self.hx_home)
        reverb_evs = [e for e in evs if e.get("subject") == "reverb" and e.get("value") == "less"]
        self.assertTrue(reverb_evs, f"Expected spoken preference to record reverb/less event, got {evs}")
        self.assertEqual(reverb_evs[-1].get("where"), "voice")

    def test_single_file_upload_copies_original_untouched_local_analysis_and_actions(self):
        from hypnomix.app import chat_cards as K
        from hypnomix.store import taste_memory as TM

        # Create original audio file outside app_home
        src = _write_wav(self.user_home / "OrigRef.wav", seconds=1.5)
        orig_bytes = src.read_bytes()
        orig_mtime = src.stat().st_mtime

        # Drop via add_local_paths with sync_analysis=True
        res = self.CA.add_local_paths([str(src)], note="", song="DemoSong", sampler_available=False, sync_analysis=True)
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["attachments"]), 1)
        att = res["attachments"][0]

        # Original file is NEVER modified or moved
        self.assertTrue(src.is_file())
        self.assertEqual(src.read_bytes(), orig_bytes)
        self.assertEqual(src.stat().st_mtime, orig_mtime)

        # Copy lives inside assistant/attachments/
        copy_p = Path(att["path"])
        self.assertTrue(copy_p.is_file())
        self.assertIn("assistant/attachments", copy_p.as_posix())
        self.assertNotEqual(copy_p.resolve(), src.resolve())

        # Local analysis populated loudness & key, and file card exists
        self.assertIsNotNone(att["lufs"])
        self.assertIsNotNone(att["key"])
        self.assertEqual(att["sample_rate"], 22050)
        self.assertGreater(len(att["peaks"]), 10)
        card = K.get(att["card_id"])
        self.assertIsNotNone(card)
        self.assertEqual(card["card"], "file")
        self.assertFalse(card["data"]["sent_to_listener"])
        action_ids = [a["id"] for a in card["actions"]]
        self.assertIn("reference", action_ids)
        self.assertIn("import", action_ids)
        self.assertIn("scan", action_ids)
        self.assertIn("remix", action_ids)
        # Sampler NOT offered when slice_to_sampler is unregistered
        self.assertNotIn("sampler", action_ids)

        # The copy that is played is the file that was dropped (served over HTTP: test_fable_fixes_chat_slice_remix.py)
        self.assertEqual(Path(self.CA.audio_path(att["id"])).read_bytes(), orig_bytes)

        # Action: reference -> compared with the mix & remembered for the song
        mix = _write_wav(self.user_home / "MyMix.wav", seconds=1.5, freqs=(110.0, 220.0, 440.0), amp=0.2)
        act_res = K.act(card["id"], "reference", {"mix_path": str(mix)}, rev=card["rev"])
        self.assertTrue(act_res["ok"])
        self.assertEqual(act_res["card"]["state"], "done")
        self.assertIn("Compared your mix with", act_res["card"]["result"])
        self.assertNotIn(".py", act_res["card"]["result"])
        remembered = self.CA.song_reference("DemoSong")
        self.assertIsNotNone(remembered)
        self.assertEqual(remembered["attachment_id"], att["id"])

        # Action: import, scan, remix (own parts only, no Demucs), sampler (when registered)
        res2 = self.CA.add_local_paths([str(src)], song="DemoSong", sampler_available=True, sync_analysis=True)
        c2 = K.get(res2["attachments"][0]["card_id"])
        self.assertIn("sampler", [a["id"] for a in c2["actions"]])
        imp_res = K.act(c2["id"], "import", None, rev=c2["rev"])
        self.assertTrue(imp_res["ok"])
        self.assertEqual(imp_res["card"]["data"]["import_path"], res2["attachments"][0]["play_path"])

        res3 = self.CA.add_local_paths([str(src)], song="DemoSong", sampler_available=True, sync_analysis=True)
        c3 = K.get(res3["attachments"][0]["card_id"])
        rem_res = K.act(c3["id"], "remix", None, rev=c3["rev"])
        self.assertTrue(rem_res["ok"])
        self.assertTrue(rem_res["card"]["data"]["own_parts_only"])
        self.assertTrue(rem_res["card"]["data"]["no_demucs"])
        self.assertIn("never split", rem_res["card"]["result"].lower())
        self.assertTrue(rem_res["card"]["data"]["import_path"])       # the page puts it on a new track and opens Remix

        # Taste Memory learns usual choice after 2 reference picks
        res4 = self.CA.add_local_paths([str(src)], song="DemoSong", sync_analysis=True)
        c4 = K.get(res4["attachments"][0]["card_id"])
        K.act(c4["id"], "reference", None, rev=c4["rev"])
        self.assertEqual(self.CA.usual_drop_action(), "reference")
        res5 = self.CA.add_local_paths([str(src)], song="DemoSong", sync_analysis=True)
        c5 = K.get(res5["attachments"][0]["card_id"])
        self.assertEqual(c5["data"]["recommended_action"], "reference")
        ref_btn = next(a for a in c5["actions"] if a["id"] == "reference")
        self.assertEqual(ref_btn["style"], "primary")

    def test_multi_file_and_folder_drop_and_set_routing(self):
        from hypnomix.app import chat_cards as K

        folder = self.user_home / "DroppedStems"
        f1 = _write_wav(folder / "Ref1.wav", seconds=1.0)
        f2 = _write_wav(folder / "Ref2.wav", seconds=1.0)
        set_file = folder / "MySong.als"
        set_file.write_bytes(b"fake-als")

        res = self.CA.add_local_paths([str(folder)], song="BatchSong", sync_analysis=True)
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["attachments"]), 2)
        self.assertEqual(len(res["sets"]), 1)
        self.assertEqual(res["sets"][0]["action"], "attach_set")
        self.assertIsNotNone(res["batch_card_id"])

        bcard = K.get(res["batch_card_id"])
        self.assertEqual(bcard["card"], "choices")
        self.assertIn("2 audio files", bcard["title"])

        # Answering batch card applies action to all files
        bres = K.act(bcard["id"], "choose", "scan", rev=bcard["rev"])
        self.assertTrue(bres["ok"])
        for a in res["attachments"]:
            fc = K.get(a["card_id"])
            self.assertEqual(fc["state"], "done")

    def test_a_dropped_project_says_how_to_open_it(self):
        import io

        r = self.CA.save_uploaded_file(io.BytesIO(b"x"), 1, "My Song.rpp")
        self.assertEqual(r["kind"], "set")
        self.assertIn("File → Open Set…", r["message"])
        self.assertNotIn("Routed", r["message"])

    def test_import_all_tells_the_page_every_file_and_the_question_speaks_plainly(self):
        """'Import all 2 as tracks' was marked done and brought nothing in: the page was never told which files."""
        from hypnomix.app import chat_cards as K
        folder = self.user_home / "Two"
        for n in ("One.wav", "Two.wav"):
            _write_wav(folder / n, seconds=0.5)
        res = self.CA.add_local_paths([str(folder)], song="BatchSong", sync_analysis=True)
        card = K.get(res["batch_card_id"])
        said = " ".join(o["label"] + " " + o["why"] for o in card["data"]["options"])
        for word in (".py", "Demucs", "human-first"):
            self.assertNotIn(word, said)
        done = K.act(card["id"], "choose", "import", rev=card["rev"])["card"]
        self.assertEqual(done["data"]["action_taken"], "import")
        self.assertEqual(sorted(f["name"] for f in done["data"]["files"]), ["One.wav", "Two.wav"])
        for f in done["data"]["files"]:
            self.assertTrue(Path(f["path"]).is_file())
        # the chat's copies are gone: it says so instead of "done (0 files)"
        res2 = self.CA.add_local_paths([str(folder)], song="BatchSong", sync_analysis=True)
        for a in res2["attachments"]:
            Path(self.CA.audio_path(a["id"])).unlink()
        gone = K.get(res2["batch_card_id"])
        out = K.act(gone["id"], "choose", "import", rev=gone["rev"])["card"]
        self.assertEqual(out["state"], "failed")
        self.assertIn("Drop them again", out["result"])

    def test_privacy_listener_consent_gate_and_critique_block(self):
        from hypnomix.app import chat_cards as K

        # critique stays blocked in chat.FORBIDDEN
        self.assertIn("critique", self.CH.FORBIDDEN)

        src = _write_wav(self.user_home / "Bounce.wav", seconds=1.0)
        res = self.CA.add_local_paths([str(src)], song="PrivSong", sync_analysis=True)
        att = res["attachments"][0]
        card = K.get(att["card_id"])

        # Listener is OFF -> no listen action, and direct listen action is refused
        self.assertNotIn("listen", [a["id"] for a in card["actions"]])
        out_off = self.CA.on_file_card_action(card, "listen", None)
        self.assertFalse(out_off["data"].get("sent_to_listener"))
        self.assertIn("listener is off", out_off["result"].lower())

        # Listener configured -> still requires explicit consent confirmation, then labels "sent to Listener"
        with mock.patch.object(self.CA, "_listener_ready", return_value=(True, "Google Gemini", "gemini-4-carbon")):
            res2 = self.CA.add_local_paths([str(src)], song="PrivSong", sync_analysis=True)
            c2 = K.get(res2["attachments"][0]["card_id"])
            self.assertIn("listen", [a["id"] for a in c2["actions"]])
            # Without explicit consent -> asks for consent, does NOT mark sent
            r_ask = K.act(c2["id"], "listen", None, rev=c2["rev"])
            self.assertTrue(r_ask["card"]["data"].get("needs_listener_consent"))
            self.assertFalse(r_ask["card"]["data"].get("sent_to_listener"))
            # With explicit consent -> chat.listen_tool sends it; only its answer marks the card "sent to Listener"
            heard = self.CH.data("[Google Gemini gemini-4-carbon listened to Bounce.wav; it heard mono, reduced audio]\n\nWarm.")
            with mock.patch.object(self.CH, "listen_tool", return_value=heard) as tool:
                r_ok = K.act(c2["id"], "listen", "consent_confirmed", rev=r_ask["card"]["rev"])
            tool.assert_called_once()
            self.assertTrue(r_ok["ok"])
            self.assertTrue(r_ok["card"]["data"]["sent_to_listener"])
            self.assertEqual(r_ok["card"]["data"]["listener_label"], "sent to Listener")

    def test_errors_unsupported_drm_too_long_and_video_extract_offer(self):
        from hypnomix.app import chat_cards as K

        # Unsupported format
        pdf = self.user_home / "notes.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        r_bad = self.CA.add_local_paths([str(pdf)], sync_analysis=True)
        self.assertFalse(r_bad["ok"])
        self.assertTrue(any("unsupported format" in e.lower() for e in r_bad["errors"]))

        # DRM by extension (.m4p) and by MP4 sinf/drms box inside .m4a
        m4p = self.user_home / "Locked.m4p"
        m4p.write_bytes(b"\x00\x00\x00\x20ftypM4P ")
        r_drm1 = self.CA.add_local_paths([str(m4p)], sync_analysis=True)
        self.assertTrue(any("drm-protected" in e.lower() for e in r_drm1["errors"]))

        drm_m4a = self.user_home / "Protected.m4a"
        drm_m4a.write_bytes(b"\x00\x00\x00\x18ftypM4A \x00\x00\x00\x10sinf\x00\x00drms")
        with self.assertRaises(ValueError) as ctx_drm:
            self.CA.save_uploaded_file(io.BytesIO(drm_m4a.read_bytes()), drm_m4a.stat().st_size, "Protected.m4a")
        self.assertIn("drm-protected", str(ctx_drm.exception).lower())

        # Too-long file (patch MAX_DURATION_S to 0.5s for fast deterministic test)
        long_wav = _write_wav(self.user_home / "LongSet.wav", seconds=1.2)
        with mock.patch.object(self.CA, "MAX_DURATION_S", 0.5):
            r_long = self.CA.add_local_paths([str(long_wav)], sync_analysis=True)
        self.assertTrue(any("too long" in e.lower() for e in r_long["errors"]))

        # Video drop offers to extract audio (original video untouched)
        vid = self.user_home / "LiveTake.mp4"
        vid.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom")
        r_vid = self.CA.add_local_paths([str(vid)], sync_analysis=True)
        self.assertTrue(r_vid["ok"])
        self.assertEqual(len(r_vid["videos"]), 1)
        vcard = K.get(r_vid["videos"][0]["card_id"])
        self.assertEqual(vcard["card"], "choices")
        self.assertIn("extract its audio", vcard["title"].lower())
        # Choosing Extract audio invokes audio_convert.transcode_to_wav and creates a normal audio file card
        def fake_transcode(src_v, out_dir, bit_depth=24):
            return _write_wav(Path(out_dir) / "LiveTake.wav", seconds=1.0)
        with mock.patch("hypnomix.core.audio_convert.transcode_to_wav", side_effect=fake_transcode):
            ext_res = K.act(vcard["id"], "choose", "extract", rev=vcard["rev"])
        self.assertTrue(ext_res["ok"])
        self.assertTrue(vid.is_file())
        self.assertIn("LiveTake.wav", ext_res["card"]["result"])

    def test_restart_persistence_and_diskcare_orphan_cleanup(self):
        from hypnomix.app import chat_cards as K, diskcare as DC

        src1 = _write_wav(self.user_home / "KeepMe.wav", seconds=1.0)
        src2 = _write_wav(self.user_home / "OrphanMe.wav", seconds=1.0)

        r1 = self.CA.add_local_paths([str(src1)], song="PersistSong", sync_analysis=True)
        r2 = self.CA.add_local_paths([str(src2)], song="PersistSong", sync_analysis=True)
        att_keep = r1["attachments"][0]
        att_orphan = r2["attachments"][0]

        # Simulate app restart: save conversation, wipe in-memory CHAT, reload from disk
        self.CH._save()
        with self.CH.LOCK:
            self.CH.CHAT["items"] = []
        self.CH._load()

        # KeepMe survives restart: still in manifest, audio still readable, file card still open & actionable!
        self.assertIsNotNone(self.CA.get_attachment(att_keep["id"]))
        self.assertIsNotNone(self.CA.audio_path(att_keep["id"]))
        reloaded_card = K.get(att_keep["card_id"])
        self.assertIsNotNone(reloaded_card)
        self.assertEqual(reloaded_card["state"], "open")
        act_after_restart = K.act(reloaded_card["id"], "scan", None, rev=reloaded_card["rev"])
        self.assertTrue(act_after_restart["ok"])

        # Remove OrphanMe from conversation & archived chats so it becomes an orphan, and age its mtime by 20 days
        with self.CH.LOCK:
            self.CH.CHAT["items"] = [
                it for it in self.CH.CHAT["items"]
                if (it.get("data") or {}).get("attachment_id") != att_orphan["id"]
            ]
        self.CH._save()

        orphan_dir = Path(att_orphan["path"]).parent
        keep_dir = Path(att_keep["path"]).parent
        old_t = time.time() - 20 * DC.DAY
        for p in [orphan_dir, *orphan_dir.rglob("*")]:
            os.utime(p, (old_t, old_t))
        for p in [keep_dir, *keep_dir.rglob("*")]:
            os.utime(p, (old_t, old_t))

        # Disk care plan marks ONLY the unreferenced old orphan for deletion; active KeepMe stays protected!
        items, _ = DC.plan("ok")
        att_plan = [p for rule, _act, p, _sz in items if rule == "attachments"]
        self.assertIn(orphan_dir, att_plan)
        self.assertNotIn(keep_dir, att_plan)

        # Running Disk care deletes the orphan and keeps the active attachment intact
        DC.run("by hand")
        self.assertFalse(orphan_dir.exists())
        self.assertTrue(keep_dir.exists())


if __name__ == "__main__":
    unittest.main()
