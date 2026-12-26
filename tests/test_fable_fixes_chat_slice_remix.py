"""Regression tests for the audit of 2.3.0: chat, slice to sampler, remix and dubstep, voice, names of other artists.

One class per finding (H3-H7, M2-M6, M9, M10 and the small ones). No network, no sound, temporary folders only.
"""
import ast
import io
import json
import os
import re
import tempfile
import threading
import time
import tokenize
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import numpy as np

from hypnomix.app import chat as CH, chat_attachments as CA, chat_cards as K, chat_queue as Q, daw as DW
from hypnomix.app import daw_palette as DP, daw_slice_sampler as SL, daw_stems as DS, daw_vst_render as VR, guidance as GD
from hypnomix.session import dubstep_fx as DFX
from hypnomix.store import taste_memory as TM
from tests import _isolate
from tests.test_chat_ui_browser import NODE_DOM_STUB
from tests.test_chat_voice_drop import _run_node, _write_wav
from tests.test_daw_assistant import FakeEngine

REPO = Path(__file__).resolve().parent.parent
APP = REPO / "hypnomix" / "app"
DAW_JS = APP / "daw" / "js"


def _js(*names):
    return "\n".join((DAW_JS / n).read_text(encoding="utf-8") for n in names) + "\n"


def _wait(fn, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.01)
    return fn()


class _Backend(unittest.TestCase):
    """The app's own folders in a temporary place, an empty chat and a stand-in engine."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name).resolve()
        self.app, self.home, self.user = self.root / "app", self.root / "home", self.root / "user"
        for d in (self.app, self.home, self.user):
            d.mkdir()
        self.patches = [
            mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": str(self.app), "HYPNOMIX_HOME": str(self.home),
                                         "HYPNOMIX_USER_HOME": str(self.user)}),
            mock.patch.object(CH, "CONF", self.home / "ai.json"),
            mock.patch.object(DW, "ENGINE", FakeEngine()),
        ]
        for p in self.patches:
            p.start()
        _isolate.fresh_chat()
        CH.update_settings({"provider": "ollama", "model": "demo-model"})
        SL._PREVIEWS.clear()
        SL._BUILT_STATES.clear()
        SL._CARD_HOOK_REGISTERED = False

    def tearDown(self):
        CH.CHAT["queue"] = []
        CH.stop()
        Q.wait_idle(5)
        _isolate.fresh_chat()
        SL._PREVIEWS.clear()
        SL._BUILT_STATES.clear()
        for p in self.patches:
            p.stop()
        self.td.cleanup()

    def told(self):
        """Everything the model was told so far."""
        return json.dumps(CH.CHAT, default=str)


# ── H3 ──
class ListenerIsOnlyCalledSentWhenItWas(_Backend):
    def setUp(self):
        super().setUp()
        ready = mock.patch.object(CA, "_listener_ready", return_value=(True, "Google Gemini", "gemini-x"))
        ready.start()
        self.addCleanup(ready.stop)
        src = _write_wav(self.user / "Bounce.wav", seconds=0.6)
        self.att = CA.add_local_paths([str(src)], song="S", sync_analysis=True)["attachments"][0]

    def confirm(self, **tool):
        card = K.get(self.att["card_id"])
        asked = K.act(card["id"], "listen", None, rev=card["rev"])["card"]
        with mock.patch.object(CH, "listen_tool", **tool) as t:
            K.act(card["id"], "listen", "consent_confirmed", rev=asked["rev"])
            _wait(lambda: K.get(card["id"])["state"] != "busy")
        return K.get(card["id"]), t

    def assert_not_sent(self, card):
        self.assertFalse(card["data"].get("sent_to_listener"))
        self.assertNotEqual(card["data"].get("listener_label"), "sent to Listener")
        self.assertFalse(CA.get_attachment(self.att["id"]).get("sent_to_listener"))
        self.assertNotIn("Sent reduced mono copy", card.get("result") or "")
        self.assertNotIn("The person approved it and the Listener", self.told())
        self.assertFalse(CH.CHAT["busy"])

    def test_asking_alone_sends_nothing(self):
        card = K.get(self.att["card_id"])
        with mock.patch.object(CH, "listen_tool") as t:
            K.act(card["id"], "listen", None, rev=card["rev"])
        t.assert_not_called()
        self.assert_not_sent(K.get(card["id"]))

    def test_a_real_listen_is_sent_and_its_notes_are_shown(self):
        answer = CH.data("[Google Gemini gemini-x listened to Bounce.wav; it heard mono, reduced audio]\n\nThe bass is warm.")
        card, tool = self.confirm(return_value=answer)
        self.assertEqual(Path(tool.call_args[0][0]["audio"]).name, "Bounce.wav")
        self.assertTrue(card["data"]["sent_to_listener"])
        self.assertEqual(card["data"]["listener_label"], "sent to Listener")
        self.assertTrue(any("The bass is warm." in (i.get("text") or "") for i in CH.CHAT["items"]))

    def test_declined_failed_or_switched_off_is_never_called_sent(self):
        for name, tool in (
            ("declined", {"return_value": "The person chose not to send the audio. Carry on from HypnoMix's measurements."}),
            ("error", {"return_value": "error: the service is not reachable"}),
            ("off", {"return_value": "Listening is off. Tell the person they can set up a Listener."}),
            ("raises", {"side_effect": RuntimeError("boom")}),
        ):
            with self.subTest(name):
                card, _ = self.confirm(**tool)
                self.assertEqual(card["state"], "open")
                self.assertRegex(card["result"], r"^(Not sent|The Listener did not hear)")
                self.assert_not_sent(card)

    def test_saved_notes_are_not_called_sent_now(self):
        answer = CH.data("[Google Gemini gemini-x listened to Bounce.wav earlier; these are the saved notes]\n\nWarm.")
        card, _ = self.confirm(return_value=answer)
        self.assertFalse(card["data"].get("sent_to_listener"))
        self.assertIn("Nothing was sent now", card["result"])

    def test_the_ear_stays_forbidden_to_the_model(self):
        self.assertIn("critique", CH.FORBIDDEN)


# ── H4 ──
class SeparatedStemsAreKnownByWhatTheSplitWrote(_Backend):
    BLOCKED = (
        "/Users/me/Music/MySong/stems/MySong_4stem_ab12cd34/drums.wav",
        "/Users/me/Music/MySong/stems/MySong_6stem_ab12cd34/guitar.wav",
        "/Users/me/Music/MySong/stems/MySong_vocals_ab12cd34/Instrumental.wav",
        "/Users/me/Music/MySong/stems/MySong_drums_ab12cd34/kick.wav",
        "/Users/me/separated/htdemucs/song/bass.wav",
    )
    ALLOWED = (
        "/Users/me/Music/My Demucs-free take/guitar.wav",
        "/Users/me/Music/Separated Ways (live)/vox.wav",
        "/Users/me/Music/MySong/stems/my own drum mics/kick.wav",
        "/Users/me/Music/MySong/stems/MySong_4stem_ab12cd34/_source_original.wav",
    )

    def test_paths(self):
        for p in self.BLOCKED:
            self.assertTrue(SL.is_separated_stem(p)[0], p)
        for p in self.ALLOWED:
            self.assertFalse(SL.is_separated_stem(p)[0], p)

    def test_names_that_are_the_persons_own_words(self):
        for n in ("My Demucs-free take", "Separated Ways (live)", "MySong drums"):
            self.assertFalse(SL.is_separated_stem(None, track_name=n, clip_name=n)[0], n)
        self.assertTrue(SL.is_separated_stem(None, track_name="Demucs Vocals")[0])

    def test_every_split_the_app_makes_is_recognised(self):
        take = _write_wav(self.user / "My Take.wav", seconds=0.3)
        for mode in DS.STEM_MODES:
            out = DS.build_output_dir(take, mode, session_dir=self.root / "Song")
            self.assertTrue(SL.is_separated_stem(out / "x.wav")[0], str(out))

    def test_the_note_the_split_leaves_marks_any_folder(self):
        folder = self.root / "renamed by the person"
        folder.mkdir()
        wav = _write_wav(folder / "drums.wav", seconds=1.0)
        self.assertFalse(SL.is_separated_stem(wav)[0])
        DS.write_stem_marker(folder, "4stem", "m", [{"path": str(wav)}])
        self.assertTrue((folder / DS.STEM_MARKER).is_file())
        self.assertTrue(SL.is_separated_stem(wav)[0])
        self.assertFalse(SL.is_separated_stem(folder / "my own guitar.wav")[0])

    def test_a_split_leaves_the_note(self):
        from hypnomix.ears import separate
        from tests.test_deep_stems_and_timetravel import _make_cascade_mock, _stage2_installed
        take = _write_wav(self.root / "Song" / "take.wav", seconds=1.0)
        with _stage2_installed(), mock.patch.object(separate, "separate_to", side_effect=_make_cascade_mock([])):
            res = DS.run_separation(take, mode="drum_explode", session_dir=self.root / "Song", preserve_source_copy=True)
        self.assertTrue(res["ok"], res)
        note = json.loads((Path(res["output_dir"]) / DS.STEM_MARKER).read_text(encoding="utf-8"))
        self.assertEqual(sorted(note["files"]), sorted(Path(x["path"]).name for x in res["stems"]))
        self.assertTrue(all(SL.is_separated_stem(x["path"])[0] for x in res["stems"]))
        self.assertFalse(SL.is_separated_stem(Path(res["output_dir"]) / "_source_original.wav")[0])

    def test_the_sessions_copy_of_a_stem_is_still_a_stem(self):
        song = self.root / "Song"
        folder = song / "stems" / "Take_4stem_ab12cd34"
        stem = _write_wav(folder / "Bass.wav", seconds=1.0)
        DS.write_stem_marker(folder, "4stem", "m", [{"path": str(stem)}])
        audio = song / "interchange" / "Song" / "audiofiles"
        copy = _write_wav(audio / "Bass-1.wav", seconds=1.0)
        own = _write_wav(audio / "Bass-2.wav", seconds=2.0)       # the person's own bass has another length
        self.assertTrue(SL.is_separated_stem(copy)[0])
        self.assertFalse(SL.is_separated_stem(own)[0])

    def test_blocked_unless_the_person_says_so(self):
        wav = _write_wav(self.root / "S" / "stems" / "S_4stem_ab12cd34" / "drums.wav", seconds=1.5)
        with self.assertRaisesRegex(ValueError, "Human-first guard"):
            SL.create_preview_session(path=wav, emit_card=False)
        self.assertTrue(SL.create_preview_session(path=wav, allow_separated_stems=True, emit_card=False)["ok"])

    def test_the_page_uses_the_same_rules(self):
        out = _run_node(self, NODE_DOM_STUB + _js("chat_cards.js", "slice_sampler.js") + f"""
var S = HX.sliceSampler.isSeparatedSource;
print(JSON.stringify({{
  blocked: {json.dumps(self.BLOCKED)}.map(function (p) {{ return S(null, {{ name: 'x', path: p }}); }}),
  allowed: {json.dumps(self.ALLOWED)}.map(function (p) {{ return S(null, {{ name: 'x', path: p }}); }}),
  names: ['My Demucs-free take', 'Separated Ways (live)'].map(function (n) {{ return S({{ name: n }}, {{ name: n }}); }}),
  flag: S(null, {{ name: 'Bass', isSeparatedStem: true }}),
}}));
""")
        self.assertEqual(out["blocked"], [True] * len(self.BLOCKED))
        self.assertEqual(out["allowed"], [False] * len(self.ALLOWED))
        self.assertEqual(out["names"], [False, False])
        self.assertTrue(out["flag"])

    def test_the_stems_page_flags_what_it_imports(self):
        js = _js("stem_separate.js")
        self.assertEqual(js.count("isSeparatedStem: true"), 2)          # the clip and its track


# ── H5 ──
class AnAnswerAboutOneSongStaysWithIt(_Backend):
    def test_a_full_drop_for_one_song_never_moves_another(self):
        from hypnomix.app import daw_remix as DR
        clean, _ = DR._with_start({"genre": "house", "project_name": "Song B"})
        GD.answer("remix_dubstep_scope", "full_drop", project="Song A", session="s1")
        for song in ("Song A", "Song B"):
            self.assertFalse([m for m in GD.remix_moves(song) if "genre" in m["sets"] or "dubstep_style" in m["sets"]], song)
        full, _ = DR._with_start({"genre": "house", "project_name": "Song B"})
        self.assertEqual(full, clean)
        self.assertNotEqual(full["instrument_actions"].get("bass"), "replace")
        self.assertNotEqual(full["instrument_actions"].get("drums"), "replace")
        st = DR.remix_start("Song B")["settings"]
        self.assertNotEqual(st.get("genre"), "dubstep")
        self.assertFalse(st.get("dubstep_style"))

    def test_bass_only_does_not_force_dubstep_either(self):
        from hypnomix.app import daw_remix as DR
        GD.answer("remix_dubstep_scope", "bass_only", project="Song A", session="s1")
        self.assertNotEqual(DR.remix_start("Song B")["settings"].get("genre"), "dubstep")

    def test_no_replayed_answer_carries_a_style(self):
        for q in GD.QUESTIONS:
            if q["kind"] != "remix":
                continue
            for o in q["options"]:
                GD.answer(q["id"], o["id"], project="Song A", session="s1")
                for m in GD.remix_moves("Song B"):
                    self.assertFalse({"genre", "dubstep_style"} & set(m["sets"]), (q["id"], o["id"]))


class AnotherProgramCannotSwitchTheQuestionsOff(_Backend):
    def test_stop_from_an_agent_ends_its_session_only(self):
        q = GD.next_question("remix", "flip this", {"has": ["drums"]}, session="s1", home=self.home)
        res = GD.answer(q["id"], "stop", source="agent", session="s1", home=self.home)
        self.assertTrue(TM.settings(self.home)["guide"])
        self.assertFalse(res["kept"])
        self.assertIn("Memory & Tastes", res["say"])
        self.assertIsNone(GD.next_question("remix", "flip this", {"has": ["drums"]}, session="s1", home=self.home))
        self.assertIsNotNone(GD.next_question("remix", "flip this", {"has": ["drums"]}, session="s2", home=self.home))

    def test_stop_from_the_person_still_holds_everywhere(self):
        q = GD.next_question("remix", "flip this", {"has": ["drums"]}, session="s1", home=self.home)
        GD.answer(q["id"], "stop", session="s1", home=self.home)
        self.assertFalse(TM.settings(self.home)["guide"])

    def test_the_door_for_agents_passes_the_right_source(self):
        src = (APP / "mcp.py").read_text(encoding="utf-8")
        self.assertRegex(src, r'source="agent"')
        self.assertNotIn("stop asking everywhere", src)


# ── H6 ──
class ASlowBuildStillAddsItsTrack(_Backend):
    PAGE = r"""
var added = [];
HX.opHandlers = { sliceMidiTrack: {} };
HX.commit = function (label, ops) { added.push(ops[0].after.name); };
var timers = [];
window.setTimeout = function (fn) { timers.push(fn); return timers.length; };
window.fetch = function () { return new Promise(function () {}); };
var ZONES = 'a.wav|0|60|60|60|0|127|1|0|0|0|0|1|0';
function card(state, rev, id, built) {
  var d = { preview_id: 'slc_0123456789', name: 'Loop', cuts: [0, 0.5], seconds: 1 };
  if (state === 'done') { d.built_id = built || 'b1'; d.zones_text = ZONES; d.zone_count = 1; d.track_name = 'Loop Kit'; }
  return { id: id || 'k1', kind: 'card', card: 'slices', title: 'Slice Loop', state: state, rev: rev, data: d,
    actions: state === 'open' ? [{ id: 'build', label: 'Build HypnoSampler', style: 'primary' }] : [] };
}
function press(c, answer) {
  var el = HX.chatCards.render(c, { act: function () { return Promise.resolve(answer); } });
  el.querySelectorAll('button[data-card-action]').filter(function (b) { return b.getAttribute('data-card-action') === 'build'; })[0].click();
}
function later(fn) { return new Promise(function (r) { setImmediate(function () { setImmediate(function () { r(fn && fn()); }); }); }); }
"""

    def page(self, body):
        return _run_node(self, NODE_DOM_STUB + _js("chat_cards.js", "chat_core.js", "slice_sampler.js") + self.PAGE + body)

    def test_the_finished_card_of_a_later_poll_adds_the_track_once(self):
        out = self.page(r"""
HX.chat.applyDelta({ run: 'r', id: 'c', total: 1, rev: 1, items: [card('open', 1)] });
press(card('open', 1), { ok: true, card: card('busy', 2) });
later().then(function () {
  var whileBusy = added.length;
  HX.chat.applyDelta({ total: 1, rev: 2, changed: [card('busy', 2)] });
  HX.chat.applyDelta({ total: 1, rev: 3, changed: [card('done', 3)] });
  var afterDone = added.length;
  HX.chat.applyDelta({ total: 1, rev: 4, changed: [card('done', 4)] });
  HX.chat.applyDelta({ run: 'r2', id: 'c', total: 1, rev: 1, items: [card('done', 4)] });
  print(JSON.stringify({ whileBusy: whileBusy, afterDone: afterDone, end: added.length, waits: timers.length }));
});
""")
        self.assertEqual((out["whileBusy"], out["afterDone"], out["end"]), (0, 1, 1))
        self.assertGreaterEqual(out["waits"], 1)            # it also asks by itself when the chat is closed

    def test_a_quick_build_adds_it_from_the_answer_and_not_again_from_the_poll(self):
        out = self.page(r"""
HX.chat.applyDelta({ run: 'r', id: 'c', total: 1, rev: 1, items: [card('open', 1)] });
press(card('open', 1), { ok: true, card: card('done', 3) });
later().then(function () {
  var fromAnswer = added.length;
  HX.chat.applyDelta({ total: 1, rev: 3, changed: [card('done', 3)] });
  print(JSON.stringify({ fromAnswer: fromAnswer, end: added.length }));
});
""")
        self.assertEqual((out["fromAnswer"], out["end"]), (1, 1))

    def test_old_and_failed_builds_add_nothing(self):
        out = self.page(r"""
HX.chat.applyDelta({ run: 'r', id: 'c', total: 1, rev: 1, items: [card('done', 5, 'old')] });
HX.chat.applyDelta({ total: 2, rev: 2, items: [card('open', 1, 'k2')] });
press(card('open', 1, 'k2'), { ok: true, card: card('busy', 2, 'k2') });
later().then(function () {
  HX.chat.applyDelta({ total: 2, rev: 3, changed: [card('failed', 3, 'k2')] });
  HX.chat.applyDelta({ total: 2, rev: 4, changed: [card('done', 6, 'old')] });
  print(JSON.stringify({ end: added.length }));
});
""")
        self.assertEqual(out["end"], 0)

    def test_an_answer_that_begins_later_than_the_page_knows_reads_the_whole_chat(self):
        """The dock had read 2 messages and handed on the third: the Review page kept only that one, for good."""
        out = self.page(r"""
var all = [1, 2, 3].map(function (n) { return { id: 'm' + n, kind: 'note', text: 'n' + n, rev: n }; }), asked = [];
HX.api = { inApp: true, get: function (u) {
  asked.push(u);
  var since = Number(/since=(\d+)/.exec(u)[1]);
  return Promise.resolve({ run: 'r', id: 'c', total: 3, rev: 3, items: all.slice(since) });
} };
HX.chat.applyDelta({ run: 'r', id: 'c', total: 3, rev: 3, items: [all[2]] });
HX.chat.applyDelta({ run: 'r', id: 'c', total: 3, rev: 3, items: [], changed: [all[2]] });
later().then(function () { return later(); }).then(function () {
  print(JSON.stringify({ ids: HX.chat.getState().items.map(function (i) { return i.id; }), asked: asked.length }));
});
""")
        self.assertEqual(out["ids"], ["m1", "m2", "m3"])
        self.assertEqual(out["asked"], 1)

    def test_the_assistant_page_hands_the_answer_on(self):
        src = _js("assistant.js")
        a = src.index("act: (action, value) => HX.api.post('/api/chat/card'")
        fn = src[a + len("act: "):src.index("}),\n", a) + 2]
        out = _run_node(self, "var HX = { api: { post: function () { return Promise.resolve({ ok: true, card: { state: 'done', data: {} } }); } } };\n"
                        "var it = { id: 'k', rev: 1 }; function realPoll() {}\n"
                        f"var act = {fn};\n"
                        "act('build').then(function (r) { console.log(JSON.stringify({ got: r || null })); });")
        self.assertEqual(out["got"]["card"]["state"], "done")

    def test_the_app_answers_busy_first_and_done_with_the_zones(self):
        wav = _write_wav(self.user / "loop.wav", seconds=2.0)
        prev = SL.create_preview_session(path=wav, mode="beats", target_count=4, emit_card=True)
        real = SL.confirm_and_build_preview

        def slow(*a, **k):
            time.sleep(K.QUICK + 0.4)
            return real(*a, **k)
        with mock.patch.object(SL, "confirm_and_build_preview", side_effect=slow):
            card = K.get(prev["card_id"])
            first = K.act(card["id"], "build", None, card["rev"])
            self.assertEqual(first["card"]["state"], "busy")
            done = _wait(lambda: K.get(card["id"])["state"] == "done" and K.get(card["id"]))
        self.assertTrue(done["data"]["built_id"])
        self.assertTrue(done["data"]["zones_text"])
        self.assertGreater(done["rev"], first["card"]["rev"])


# ── H7 ──
class NoOtherArtistsNames(unittest.TestCase):
    # In pieces, so that this file does not hold the names it looks for
    NAMES = ["".join(p) for p in (
        ("skri", "llex"), ("sub", "tronics"), ("virtual", " riot"), ("exci", "sion"), ("svd", "den"), ("noi", "sia"),
        ("sk", "ream"), ("rus", "ko"), ("cas", "pa"), ("seven", " lions"), ("scary", " monsters"), ("modern", " talking"),
        ("nice", " sprites"), ("first of", " the year"), ("right", " in`"), ("kyo", "to"), ("`sum", "mit`"))] + ["ma" + "la /"]
    FILES = ("hypnomix/app/daw/js/dubstep.js", "hypnomix/session/dubstep_fx.py",
             "native/the-hypnotizer-daw/src/hx_hypnotizer_core.h", "native/hypnobass/README.md")

    def test_names_and_titles_are_gone(self):
        for f in self.FILES:
            text = (REPO / f).read_text(encoding="utf-8")
            text = re.sub(r"PRESET_ALIASES = \{.*?\n\s*\};?", "", text, flags=re.S)        # old ids live on here only
            text = text.lower().replace("_", " ")
            for n in self.NAMES:
                self.assertNotIn(n, text, f)

    def test_old_effect_presets_still_sound_the_same(self):
        x = np.random.default_rng(3).standard_normal((24000, 2)).astype(np.float32) * 0.1
        self.assertEqual(len(DFX.PRESET_ALIASES), 2)
        for old, new in DFX.PRESET_ALIASES.items():
            self.assertNotIn(old, DFX.PRESETS)
            self.assertIn(new, DFX.PRESETS)
            a, b = DFX.process_dubstep(x, 48000, preset=old), DFX.process_dubstep(x, 48000, preset=new)
            np.testing.assert_array_equal(a, b)
            self.assertFalse(np.array_equal(a, DFX.process_dubstep(x, 48000)), old)        # not the default sound

    def test_old_page_presets_still_open(self):
        src = _js("dubstep.js")
        block = src[src.index("const PRESET_ALIASES"):src.index("function findPreset")]
        pairs = re.findall(r"(v4_\w+): '(v4_\w+)'", block)
        self.assertEqual(len(pairs), 5)
        a, b = src.index("  // PRESETS-BEGIN"), src.index("  // PRESETS-END")
        end = src.index("\n  }\n", src.index("function findPreset")) + 5
        out = _run_node(self, "var HX = {};\n" + src[a:b] + src[src.index("  const PRESET_ALIASES"):end] +
                        f"\nconsole.log(JSON.stringify({json.dumps(pairs)}.map(function (p) {{ var x = findPreset(p[0]); return !!x && x.id === p[1]; }})"
                        ".concat([findPreset('toString') === null, !!findPreset('classic_wobble')])));")
        self.assertEqual(out, [True] * 7)
        self.assertIn("const p = findPreset(presetId);", src)


class NoOtherBrandsInOurWords(unittest.TestCase):
    """What the Studio pages and the remix renderer say in our own words. The names of real plug-ins stay where they find or show
    what a person has installed: file names, scan patterns, catalogue entries and the matching code of the page."""
    ARTISTS = NoOtherArtistsNames.NAMES + ["".join(p) for p in (("zeds", " dead"), ("j ", "dilla"))]
    PAGES = ("gen_sidebar.js", "browser.js", "emulator.js", "emulator_behaviors.js")
    MODULES = ("daw_vst_render.py", "daw_palette.py", "daw_ai_audio.py")
    PLUGINS = re.compile(r"\b(?:" + "|".join("".join(w) for w in (
        ("vi", "tal"), ("surge", " xt"), ("ob-", "xd"), ("equa", "tor2"), ("bass", " ?rift"), ("bass", " ?xxl"), ("val", r"halla\w*"),
        ("star", "light"), ("ro", "li"), ("xf", "er"), ("o", "tt"))) + r")\b", re.I)

    def test_no_artist_names(self):
        for path in [DAW_JS / n for n in self.PAGES] + [APP / n for n in self.MODULES]:
            text = path.read_text(encoding="utf-8").lower().replace("_", " ")
            for n in self.ARTISTS:
                self.assertFalse(n in text, f"{path.name} names {n!r}")

    def test_the_loop_browser_has_its_own_name(self):
        for n in self.PAGES:
            self.assertNotIn("Apple" + " Loops", _js(n), n)
        self.assertEqual(_js("browser.js").count("['samp', 'Loops', 'samp']"), 2)
        for pattern in ("/loop|sample|audio/i", "/sample|loop|groove/i"):       # the layouts' buttons look the row up by its words
            self.assertIn(pattern, _js("emulator.js", "emulator_behaviors.js"))

    def test_the_sidebar_names_no_plugin_product(self):
        for no, line in enumerate(_js("gen_sidebar.js").splitlines(), 1):
            if "_findPluginFromPalette(" in line or "_findAvailablePlugin(" in line or "pickControlObj(" in line or ".test(" in line:
                continue                                                        # matching what is installed
            self.assertIsNone(self.PLUGINS.search(line), f"gen_sidebar.js:{no}: {line.strip()}")
        src = (APP / "daw_ai_audio.py").read_text(encoding="utf-8")
        self.assertIsNone(self.PLUGINS.search(src))

    def test_renderer_docstrings_and_comments_name_no_plugin_product(self):
        src = (APP / "daw_vst_render.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        said = [ast.get_docstring(n) or "" for n in ast.walk(tree)
                if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))]
        said += [t.string for t in tokenize.generate_tokens(io.StringIO(src).readline) if t.type == tokenize.COMMENT]
        self.assertGreater(len(said), 40)
        for text in said:
            self.assertIsNone(self.PLUGINS.search(text), text)

    def test_installed_plugins_are_still_found(self):
        self.assertEqual(VR._VST3_FILENAMES, {
            "vital": "Vital.vst3", "surge_xt": "Surge XT.vst3", "ob_xd": "OB-Xd.vst3", "starlight": "Starlight.vst3",
            "supermassive": "ValhallaSupermassive.vst3", "bass_rift": "BassRift.vst3"})
        specs = {s["key"]: s for s in DP._PLUGIN_SPECS}
        for key, name, pattern in (("vital", "Vital", "vital"), ("bassrift", "BassRift", "bassrift"),
                                   ("bass_xxl", "Bass XXL", "bass xxl"), ("ott", "OTT", "ott")):
            self.assertEqual(specs[key]["name"], name)
            self.assertIn(pattern, specs[key]["patterns"])


# ── M2 ──
class OneDragListenerAndNoOldDrag(unittest.TestCase):
    def test_drawing_a_card_again_ends_its_drag(self):
        out = _run_node(self, NODE_DOM_STUB + _js("chat_cards.js") + r"""
function file(rev) { return { id: 'f1', card: 'file', rev: rev, title: 'a.wav', state: 'open', actions: [],
  data: { name: 'a.wav', path: '/tmp/a.wav', url: '/x', seconds: 2, attachment_id: 'att1', peaks: [0.1, 0.2] } }; }
var ctx = { act: function () { return Promise.resolve(); } };
function start(el) {
  var sent = {};
  (el._listeners.dragstart || []).forEach(function (fn) { fn({ dataTransfer: { setData: function (t, v) { sent[t] = v; } } }); });
  return sent;
}
var el = HX.chatCards.render(file(1), ctx);
var listeners = (el._listeners.dragstart || []).length;
var sent = start(el);
var during = HX._dragChatCard && HX._dragChatCard.cardId;
var again = HX.chatCards.render(file(2), ctx);
var afterRender = HX._dragChatCard;
start(again);
HX.chatCards.render({ id: 'other', card: 'file', rev: 1, state: 'open', title: 'b', data: { name: 'b' }, actions: [] }, ctx);
var otherKeeps = !!HX._dragChatCard;
HX.chatCards.update(again, file(3), ctx);
print(JSON.stringify({ listeners: listeners, during: during, afterRender: afterRender, otherKeeps: otherKeeps, afterUpdate: HX._dragChatCard,
  forChat: JSON.parse(sent['application/x-hypnomix-audio'] || '{}') }));
""")
        self.assertEqual(out["listeners"], 1)
        self.assertEqual(out["during"], "f1")
        self.assertIsNone(out["afterRender"])
        self.assertTrue(out["otherKeeps"])
        self.assertIsNone(out["afterUpdate"])
        self.assertEqual((out["forChat"]["path"], out["forChat"]["attachment_id"]), ("/tmp/a.wav", "att1"))


# ── M3 ──
class ADropHasLimits(_Backend):
    def stored(self):
        root = CA.attachments_root()
        return [p for p in root.rglob("*") if p.is_file() and p.suffix in (".wav", ".mp4")] if root.exists() else []

    def test_an_empty_path_is_refused_and_nothing_is_walked(self):
        here = Path.cwd()
        try:
            os.chdir(self.user)
            _write_wav(self.user / "private.wav", seconds=0.3)
            with mock.patch.object(CA.os, "walk", side_effect=AssertionError("walked")):
                for bad in ("", "   ", ".", "./private.wav", "a\x00b"):
                    res = CA.add_local_paths([bad], sync_analysis=True)
                    self.assertFalse(res["ok"], bad)
                    self.assertTrue(res["errors"], bad)
        finally:
            os.chdir(here)
        self.assertEqual(self.stored(), [])

    def test_too_many_files_or_bytes_or_names_copies_nothing(self):
        folder = self.user / "many"
        for i in range(4):
            _write_wav(folder / f"{i}.wav", seconds=0.2)
        for limit, value, words in (("MAX_DROP_FILES", 3, "more than 3 files"), ("MAX_WALK_ENTRIES", 2, "more than 2 items"),
                                    ("MAX_DROP_BYTES", 1000, "nothing was copied"), ("MAX_WALK_SECONDS", -1.0, "too long")):
            with self.subTest(limit), mock.patch.object(CA, limit, value):
                with self.assertRaisesRegex(ValueError, words):
                    CA.add_local_paths([str(folder)], sync_analysis=True)
                self.assertEqual(self.stored(), [])

    def test_a_folder_link_that_loops_ends(self):
        folder = self.user / "loop"
        _write_wav(folder / "a.wav", seconds=0.3)
        os.symlink(folder, folder / "again", target_is_directory=True)
        self.assertEqual(len(CA.add_local_paths([str(folder)], sync_analysis=True)["attachments"]), 1)

    def test_one_file_that_fails_leaves_nothing_and_spares_the_rest(self):
        a, b, c = (_write_wav(self.user / f"{n}.wav", seconds=0.4) for n in "abc")
        real = CA._ingest_copy

        def breaks(src, name, **k):
            if name == "b.wav":
                raise OSError(28, "No space left on device", str(src))
            return real(src, name, **k)
        with mock.patch.object(CA, "_ingest_copy", side_effect=breaks):
            res = CA.add_local_paths([str(a), str(b), str(c)], sync_analysis=True)
        self.assertEqual([x["name"] for x in res["attachments"]], ["a.wav", "c.wav"])
        self.assertEqual(len(res["errors"]), 1)
        self.assertNotIn(str(self.root), res["errors"][0])
        self.assertEqual(sorted(p.name for p in self.stored()), ["a.wav", "c.wav"])
        self.assertTrue(b.is_file())

    def test_a_failure_after_the_row_was_written_takes_the_row_and_the_card_too(self):
        src = _write_wav(self.user / "late.wav", seconds=0.4)
        with mock.patch.object(CA, "_run_local_analysis", side_effect=MemoryError()):
            res = CA.add_local_paths([str(src)], sync_analysis=True)
        self.assertFalse(res["attachments"])
        self.assertEqual(self.stored(), [])
        self.assertEqual(CA._load_manifest(), {})
        self.assertFalse([i for i in CH.CHAT["items"] if i.get("card") == "file" and i.get("state") == "open"])


# ── M4 ──
class AttachmentsAreReadOnceAndStreamed(_Backend):
    def test_the_file_is_not_read_twice_nor_whole(self):
        src = _write_wav(self.user / "once.wav", seconds=0.8)
        reads = []
        real = CA._read_audio_fast

        def count(p, *a, **k):
            reads.append(p)
            return real(p, *a, **k)
        with mock.patch.object(CA, "_read_audio_fast", side_effect=count), \
                mock.patch.object(Path, "read_bytes", side_effect=AssertionError("whole file read into memory")):
            res = CA.add_local_paths([str(src)], sync_analysis=True)
        self.assertEqual(len(res["attachments"]), 1, res["errors"])
        self.assertEqual(len(reads), 1)

    def test_ranges(self):
        for header, want in (("", None), ("bytes=0-", (0, 99)), ("bytes=10-19", (10, 19)), ("bytes=90-500", (90, 99)),
                             ("bytes=-10", (90, 99)), ("bytes=-500", (0, 99)), ("bytes=100-", False), ("bytes=-0", False),
                             ("bytes=9-3", None), ("bytes=5-2", None), ("bytes=-", None), ("bytes=0-1,5-6", None), ("junk", None)):
            self.assertEqual(CA.byte_range(header, 100), want, header)

    def test_over_http(self):
        from hypnomix.app import server as S
        src = _write_wav(self.user / "play.wav", seconds=2.0)
        att = CA.add_local_paths([str(src)], sync_analysis=True)["attachments"][0]
        whole = src.read_bytes()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), None)
        port = srv.server_address[1]
        srv.RequestHandlerClass = S.make_handler(port)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

        def get(rng=None, id_=att["id"], origin=""):
            r = urllib.request.Request(f"http://127.0.0.1:{port}/api/chat/attachments/audio?id={id_}")
            r.add_header("X-Hypnomix", S.TOKEN)
            if origin:
                r.add_header("Origin", origin)
            if rng:
                r.add_header("Range", rng)
            try:
                with urllib.request.urlopen(r, timeout=20) as f:
                    return f.status, f.read(), f.headers
            except urllib.error.HTTPError as e:
                return e.code, e.read(), e.headers

        with mock.patch.object(CA, "AUDIO_CHUNK", 1000):
            code, body, hdr = get()
            self.assertEqual((code, body, hdr["Accept-Ranges"]), (200, whole, "bytes"))
            code, body, hdr = get("bytes=100-4199")
            self.assertEqual((code, body), (206, whole[100:4200]))
            self.assertEqual(hdr["Content-Range"], f"bytes 100-4199/{len(whole)}")
            self.assertEqual(get("bytes=-50")[:2], (206, whole[-50:]))
            code, body, hdr = get(f"bytes={len(whole)}-")
            self.assertEqual((code, body, hdr["Content-Range"]), (416, b"", f"bytes */{len(whole)}"))
        self.assertEqual(get(id_="nothing")[0], 404)
        self.assertEqual(get(id_="../../etc/passwd")[0], 404)
        self.assertEqual(get(origin="https://elsewhere.example")[0], 403)          # behind the same door as before


# ── M5 ──
class BassOnlyTakesTheWholeDropBack(unittest.TestCase):
    def test_full_drop_then_bass_only(self):
        src = _js("remix_mode.js").replace("  HX.remixMode = {", "  HX.remixMode = { pick: selectDubstepStyle, genre: enterGenre,")
        out = _run_node(self, NODE_DOM_STUB + "HX.h = function () { return makeEl('div'); };\n" + src + r"""
var R = HX.remixMode, p = R.state.prefs;
function now() { return { bass: p.instrument_actions.bass, drums: p.instrument_actions.drums, build: p.add_buildups,
  newDrums: p.add_new_drums, riser: p.allowed_new_instruments.fx_risers, drumsIn: p.allowed_new_instruments.drums, cat: p.dubstep_style_category }; }
R.genre('dubstep');
var first = now();
R.pick('drop_melodic_anthem_supersaw');
var full = now();
R.pick('hypnobass_yoi_growl');
print(JSON.stringify({ first: first, full: full, back: now() }));
""")
        self.assertEqual((out["full"]["bass"], out["full"]["drums"], out["full"]["riser"]), ("replace", "replace", True))
        self.assertEqual(out["back"], {"bass": "layer_overdub", "drums": "keep", "build": False, "newDrums": False, "riser": False,
                                       "drumsIn": False, "cat": "bass_only"})
        self.assertEqual(out["first"], out["back"])


# ── M6 ──
class LouderAndSofterLeaveTheSongAlone(unittest.TestCase):
    def test_both_chats(self):
        out = _run_node(self, NODE_DOM_STUB + _js("chat_cards.js") + r"""
var commits = 0;
HX.commit = HX.edit = HX.gesture = function () { commits++; };
HX.S.session.master = { faderDb: -3 };
var a = HX.chatCards.usePreviewVolume({ volume: 1 });
var top = HX.chatCards.nudgePreviewVolume(2);
var softer = HX.chatCards.nudgePreviewVolume(-2);
var vol = a.volume;
var next = HX.chatCards.usePreviewVolume({ volume: 1 }).volume;
HX.chatCards.nudgePreviewVolume(2);
print(JSON.stringify({ top: top, softer: softer, vol: vol, next: next, back: HX.chatCards.previewVolumeDb(), fader: HX.S.session.master.faderDb, commits: commits }));
""")
        self.assertIn("already at their loudest", out["top"])
        self.assertIn("The mix was not changed", out["softer"])
        self.assertAlmostEqual(out["vol"], 10 ** (-2 / 20), places=4)
        self.assertAlmostEqual(out["next"], out["vol"], places=6)
        self.assertEqual((out["back"], out["fader"], out["commits"]), (0, -3, 0))

    def test_no_voice_code_writes_the_master_fader(self):
        for f in (DAW_JS / "assistant.js", DAW_JS / "chat_core.js", APP / "voice.js"):
            src = f.read_text(encoding="utf-8")
            for m in re.finditer(r"['\"]louder['\"]", src):
                self.assertNotIn("faderDb", src[m.start():m.start() + 700], f.name)


# ── M9 ──
class ARequestCannotChooseWhereToWrite(_Backend):
    def preview(self, **k):
        t = np.arange(48000 * 2) / 48000
        y = (0.3 * np.sin(2 * np.pi * 110 * t) * (np.mod(t, 0.5) < 0.12)).astype(np.float32)
        return SL.create_preview_session(samples=y, sr=48000, clip_name="clip", emit_card=False, mode="beats", target_count=4, **k)

    def test_out_dir(self):
        token = self.preview()["preview_id"]
        outside = self.root / "elsewhere"
        for bad in (str(outside / "any" / "dir"), str(self.app / ".." / "elsewhere"), "relative/dir", "../x"):
            with self.subTest(bad):
                with self.assertRaisesRegex(ValueError, "out_dir must be"):
                    SL.confirm_and_build_preview(token, confirmed=True, out_dir=bad)
                code, body = SL.handle_post("/api/daw/slice-sampler/build", {"preview_id": token, "confirmed": True, "out_dir": bad})
                self.assertEqual(code, 400)
                self.assertIn("out_dir", body["error"])
        self.assertFalse(outside.exists())
        ok = SL.confirm_and_build_preview(token, confirmed=True, out_dir=str(self.app / "my kits"))
        self.assertTrue(Path(ok["outDir"]).resolve().is_relative_to(self.app))

    def test_a_link_out_of_the_app_folder_is_followed_and_refused(self):
        outside = self.root / "elsewhere"
        outside.mkdir()
        os.symlink(outside, self.app / "link", target_is_directory=True)
        token = self.preview()["preview_id"]
        with self.assertRaises(ValueError):
            SL.confirm_and_build_preview(token, confirmed=True, out_dir=str(self.app / "link" / "x"))
        self.assertEqual(list(outside.iterdir()), [])

    def test_session_dir(self):
        with self.assertRaisesRegex(ValueError, "session_dir must be"):
            self.preview(session_dir=str(self.root / "elsewhere"))
        song = self.root / "Open Song"
        song.mkdir()
        with mock.patch.object(SL, "_active_session_dir", return_value=song):
            token = self.preview(session_dir=str(song))["preview_id"]
            built = SL.confirm_and_build_preview(token, confirmed=True)
        self.assertTrue(Path(built["outDir"]).resolve().is_relative_to(song))


# ── M10 ──
class PreviewsAreSmallAndCleanedUp(_Backend):
    def small(self, name="p"):
        t = np.arange(48000) / 48000
        y = (0.3 * np.sin(2 * np.pi * 220 * t) * (np.mod(t, 0.25) < 0.1)).astype(np.float32)
        return SL.create_preview_session(samples=y, sr=48000, clip_name=name, emit_card=False, mode="beats", target_count=4)["preview_id"]

    def folder(self, token):
        SL.handle_get("/api/daw/slice-sampler/audio", {"token": token, "slice": "0"})
        return SL._preview_root_path() / token

    def test_a_long_file_is_refused_by_its_header(self):
        wav = _write_wav(self.user / "long.wav", seconds=2.0)
        with mock.patch.object(SL, "MAX_AUDIO_SECONDS", 1.0), \
                mock.patch.object(SL.CA, "load", side_effect=AssertionError("audio was read")):
            with self.assertRaisesRegex(ValueError, "Clip is longer than"):
                SL.load_source_audio(path=wav)
            with self.assertRaisesRegex(ValueError, "Track is longer than"):
                SL.load_source_audio(clips=[{"path": str(wav), "start_sec": 0.0}])

    def test_old_previews_go_with_their_files(self):
        with mock.patch.object(SL, "MAX_PREVIEW_SESSIONS", 2):
            first = self.small("a")
            f1 = self.folder(first)
            self.assertTrue(f1.is_dir())
            second = self.small("b")
            third = self.small("c")
            self.assertEqual(list(SL._PREVIEWS), [second, third])
        self.assertFalse(f1.exists())

    def test_the_audio_held_in_memory_has_a_limit(self):
        self.assertLessEqual(SL.MAX_PREVIEW_SESSIONS, 8)
        with mock.patch.object(SL, "MAX_PREVIEW_BYTES", 1):
            self.small("a")
            last = self.small("b")
            self.assertEqual(list(SL._PREVIEWS), [last])

    def test_folders_of_an_earlier_run_go_and_nothing_else(self):
        root = SL._preview_work_root()
        old, young, other = root / "slc_00000000aa", root / "slc_00000000bb", root / "my things"
        for d in (old, young, other):
            d.mkdir(parents=True)
        long_ago = time.time() - 3 * 86400
        os.utime(old, (long_ago, long_ago))
        os.utime(other, (long_ago, long_ago))
        self.small()
        self.assertEqual((old.exists(), young.exists(), other.exists()), (False, True, True))


# ── The small ones ──
class SmallOnes(_Backend):
    def test_the_pages_send_the_header_the_server_reads(self):
        self.assertIn('headers.get("X-Hypnomix")', (APP / "access.py").read_text(encoding="utf-8"))
        for f in (DAW_JS / "chat_core.js", APP / "chat.js"):
            src = f.read_text(encoding="utf-8")
            self.assertNotIn("X-HypnoMix-Token", src, f.name)
            self.assertIn("'X-Hypnomix'", src, f.name)

    def test_the_page_token_is_never_in_an_address(self):
        src = _js("chat_core.js")
        line = next(x for x in src.splitlines() if "/api/chat/stream?" in x)
        self.assertNotIn("TOKEN", line)
        self.assertNotRegex(src, r"[?&](?:t|token)='\s*\+\s*(?:encodeURIComponent\()?window\.HX_TOKEN")

    def test_file_addresses(self):
        cases = {
            "file:///Users/me/a%20b.wav": "/Users/me/a b.wav", "file://localhost/Users/me/a.wav": "/Users/me/a.wav",
            "file:///C:/Music/a%20b.wav": "C:/Music/a b.wav", "file:///d|/x.wav": "d:/x.wav",
            "file://nas/share/x.wav": "//nas/share/x.wav", "file:///Users/me/100%.wav": "/Users/me/100%.wav",
            "https://example.com/a.wav": "", "": "",
        }
        out = _run_node(self, NODE_DOM_STUB + _js("chat_cards.js", "chat_core.js") +
                        f"print(JSON.stringify({json.dumps(list(cases))}.map(HX.chatDrop.fileUriToPath)));")
        self.assertEqual(out, list(cases.values()))

    def test_a_late_cancel_does_not_delete_the_extracted_audio(self):
        vid = self.user / "Take.mp4"
        vid.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom")
        offer = CA.add_local_paths([str(vid)], sync_analysis=True)["videos"][0]
        card = K.get(offer["card_id"])
        with CA._LOCK:                                          # the other window already chose "extract"
            man = CA._load_manifest()
            vid_id = next(k for k, r in man.items() if r.get("video_pending"))
            man[vid_id].pop("video_pending")
            CA._save_manifest(man)
        kept = Path(man[vid_id]["path"])
        CA.on_video_choice(card, "choose", "cancel")
        self.assertTrue(kept.is_file())
        self.assertIn(vid_id, CA._load_manifest())

    def test_a_cancel_in_time_deletes_the_copy_only(self):
        vid = self.user / "Take.mp4"
        vid.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom")
        offer = CA.add_local_paths([str(vid)], sync_analysis=True)["videos"][0]
        copy = Path(next(iter(CA._load_manifest().values()))["path"])
        self.assertTrue(copy.is_file())
        CA.on_video_choice(K.get(offer["card_id"]), "choose", "cancel")
        self.assertFalse(copy.exists())
        self.assertTrue(vid.is_file())

    def test_the_model_is_not_told_full_paths(self):
        told = []
        with mock.patch.object(CH, "tell_model", side_effect=lambda t, *a, **k: told.append(t)):
            als = self.user / "My Set" / "song.als"
            als.parent.mkdir()
            als.write_bytes(b"x")
            CA.add_local_paths([str(als)], sync_analysis=True)
            src = _write_wav(self.user / "own.wav", seconds=0.5)
            card = K.get(CA.add_local_paths([str(src)], sync_analysis=True)["attachments"][0]["card_id"])
            K.act(card["id"], "import", None, rev=card["rev"])
            _wait(lambda: K.get(card["id"])["state"] != "busy")
        self.assertTrue(any("song.als" in t for t in told), told)
        self.assertTrue(any("own.wav" in t for t in told), told)
        self.assertNotIn(str(self.root), "\n".join(told))


if __name__ == "__main__":
    unittest.main()
