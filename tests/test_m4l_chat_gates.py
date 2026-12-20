"""AI Chat device gates: card replay, approval gate, undo by id, role delivery, destructive rules, context source."""
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import chat as CH
from hypnomix.app import m4l_chat_device as MCD
from hypnomix.app import m4l_chat_ui as MCU
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)


def _set_mode(mode):
    return mock.patch.object(CH, "autonomy_mode", return_value=mode)


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._file = Path(self._td.name) / "m4l_decided.json"
        self._p = mock.patch.object(MCU, "_decided_file", return_value=self._file)
        self._p.start()
        self._chat = mock.patch.dict(CH.CHAT, {"id": "convaaaa", "items": []})
        self._chat.start()
        MCU.reset_state()

    def tearDown(self):
        MCU.reset_state()
        self._chat.stop()
        self._p.stop()
        self._td.cleanup()


class CardReplayTests(_Base):
    def test_restart_restores_decisions_and_nothing_may_auto_run(self):
        with _set_mode("never_ask"):
            r = MCU.queue_action({"action": "set_tempo", "bpm": 124, "card_id": "m1_c0_convaaaa"})
            self.assertTrue(r["ok"])
            MCU.skip_action({"card_id": "m1_c1_convaaaa"})
        # Simulate an app restart: memory is gone, the saved file stays.
        MCU.M4L_STATE.update(decided={}, acks={}, conv_id=None, auto_from=None, seq=0, queue=[])
        ctx = MCU.get_context()
        self.assertEqual(ctx["decided"]["m1_c0_convaaaa"]["status"], "approved")
        self.assertTrue(ctx["decided"]["m1_c0_convaaaa"]["restored"])
        self.assertIsNone(ctx["decided"]["m1_c0_convaaaa"]["seq"])
        self.assertEqual(ctx["decided"]["m1_c1_convaaaa"]["status"], "skipped")
        self.assertIsNone(ctx["auto_from_item"])  # no card of an earlier session may run by itself
        self.assertEqual(ctx["acks"], {})

    def test_only_messages_sent_this_session_open_auto_run(self):
        with mock.patch.object(CH, "send") as send:
            CH.CHAT["items"] = [{"kind": "user", "text": "old"}, {"kind": "assistant", "text": "old"}]
            MCU.send_with_live_context("balance my mix")
            send.assert_called_once()
        self.assertEqual(MCU.get_context()["auto_from_item"], 2)

    def test_clear_does_not_leave_old_decisions_for_new_ids(self):
        with _set_mode("never_ask"):
            r = MCU.queue_action({"action": "set_tempo", "bpm": 124, "card_id": "m1_c0"})
            MCU.ack_action({"id": r["seq"], "ok": True, "detail": "ran"})
        self.assertIn("m1_c0", MCU.get_context()["decided"])
        CH.CHAT["id"] = "convbbbb"  # Clear starts a new conversation
        ctx = MCU.get_context()
        self.assertEqual(ctx["decided"], {})
        self.assertEqual(ctx["acks"], {})
        self.assertIsNone(ctx["auto_from_item"])
        self.assertEqual(ctx["conversation_id"], "convbbbb")

    def test_page_only_sends_approval_from_the_apply_click(self):
        html = MCU.render_m4l_chat_html("tok", nonce="n")
        self.assertIn("canAutoRun", html)
        self.assertIn("payload.approved_by_user = true", html)
        self.assertIn("delete autoPayload.approved_by_user", html)
        self.assertIn("Not applied", html)


class ApprovalGateTests(_Base):
    def test_ask_all_needs_approved_by_user(self):
        body = {"action": "set_tempo", "bpm": 120}
        with _set_mode("ask_all"):
            code, res = MCU.handle_post("/api/m4l/action", dict(body))
            self.assertEqual(code, 200)
            self.assertFalse(res["ok"])
            self.assertIn("needs your OK", res["error"])
            self.assertEqual(MCU.M4L_STATE["queue"], [])
            self.assertFalse(MCU.queue_action(dict(body), require_approval=True)["ok"])
            self.assertFalse(MCU.handle_post("/api/m4l/action", dict(body, approved_by_user="yes"))[1]["ok"])
            code, ok = MCU.handle_post("/api/m4l/action", dict(body, approved_by_user=True))
            self.assertTrue(ok["ok"])
        self.assertEqual(len(MCU.M4L_STATE["queue"]), 1)

    def test_never_ask_and_safe_actions_need_no_approval(self):
        with _set_mode("never_ask"):
            self.assertTrue(MCU.handle_post("/api/m4l/action", {"action": "set_tempo", "bpm": 120})[1]["ok"])
        with _set_mode("ask_destructive"):
            self.assertTrue(MCU.handle_post("/api/m4l/action", {"action": "select_track", "track": "Bass"})[1]["ok"])
            self.assertFalse(MCU.handle_post("/api/m4l/action", {"action": "set_tempo", "bpm": 90})[1]["ok"])

    def test_undo_turn_route_still_works_without_approval(self):
        with _set_mode("ask_all"):
            MCU.queue_action({"action": "rename_track", "track": "A", "name": "B"})
            code, res = MCU.handle_post("/api/m4l/undo_turn", {})
        self.assertEqual((code, res["ok"]), (200, True))


class RoleDeliveryTests(_Base):
    def _poll(self, role, since=0):
        return [c["action"] for c in MCU.poll(since, role=role)["cmds"]]

    def test_targeted_command_goes_only_to_its_role(self):
        MCU.queue_action({"action": "create_audio_track", "name": "X", "target_role": "arranger"})
        self.assertEqual(self._poll("chat"), [])
        self.assertEqual(self._poll("remixer"), [])
        self.assertEqual(self._poll("arranger"), ["create_audio_track"])

    def test_untargeted_goes_to_chat_when_chat_is_active(self):
        self._poll("chat", -1)
        self._poll("arranger", -1)
        self._poll("remixer", -1)
        MCU.queue_action({"action": "set_tempo", "bpm": 100})
        self.assertEqual(self._poll("arranger"), [])
        self.assertEqual(self._poll("remixer"), [])
        self.assertEqual(self._poll("chat"), ["set_tempo"])
        self.assertEqual(self._poll("chat"), ["set_tempo"])  # chat keeps it if it asks again

    def test_untargeted_goes_to_one_companion_without_chat(self):
        self._poll("arranger", -1)
        self._poll("remixer", -1)
        MCU.queue_action({"action": "set_tempo", "bpm": 100})
        self.assertEqual(self._poll("remixer"), [])
        self.assertEqual(self._poll("arranger"), ["set_tempo"])

    def test_remixer_gets_it_when_it_is_the_only_one(self):
        self._poll("remixer", -1)
        MCU.queue_action({"action": "set_tempo", "bpm": 100})
        self.assertEqual(self._poll("remixer"), ["set_tempo"])
        # The arranger waking up later must not run it too.
        self.assertEqual(self._poll("arranger"), [])

    def test_stale_chat_is_not_active(self):
        self._poll("chat", -1)
        MCU.M4L_STATE["role_seen"]["chat"] = time.time() - 60
        MCU.queue_action({"action": "set_tempo", "bpm": 100})
        self.assertEqual(self._poll("arranger"), ["set_tempo"])


class DestructiveRuleTests(_Base):
    def setUp(self):
        super().setUp()
        MCU.update_context({
            "tracks": [
                {"index": 0, "name": "Bass", "volume": 0.85, "volume_display": "0.0 dB"},
                {"index": 1, "name": "Gtr", "volume": 0.7, "volume_display": "-6.0 dB", "arm": True},
            ],
        })

    def _asks(self, action, **kw):
        with _set_mode("ask_destructive"):
            return MCU.should_ask_m4l_approval(action, payload=dict(action=action, **kw))

    def test_safe_actions_do_not_ask(self):
        for a in ("select_track", "play", "stop", "jump", "set_track_mute", "set_track_pan", "create_midi_track",
                  "rename_track", "set_loop_range", "set_device_on", "create_scene"):
            self.assertFalse(self._asks(a, track="Bass"), a)

    def test_not_listed_actions_ask(self):
        for a in ("set_tempo", "set_track_arm", "set_device_param", "delete_track", "brand_new_action"):
            self.assertTrue(self._asks(a, track="Bass", bpm=120), a)
        self.assertTrue(MCU.ALLOWED_ACTIONS - MCU.SAFE_ACTIONS)
        self.assertTrue(MCU.SAFE_ACTIONS <= MCU.ALLOWED_ACTIONS)

    def test_three_db_rule(self):
        self.assertFalse(self._asks("set_track_volume", track="Bass", db=-3.0))
        self.assertFalse(self._asks("set_track_volume", track="Bass", db=2.5))
        self.assertTrue(self._asks("set_track_volume", track="Bass", db=-3.5))
        self.assertTrue(self._asks("set_track_volume", track="Gtr", db=-1.0))  # 5 dB up from -6
        self.assertFalse(self._asks("set_track_volume", track="Gtr", db=-4.0))

    def test_unknown_current_level_uses_absolute_limits(self):
        self.assertFalse(self._asks("set_track_volume", track="Nope", db=-12.0))
        self.assertTrue(self._asks("set_track_volume", track="Nope", db=-30.0))
        self.assertTrue(self._asks("set_track_volume", track="Nope", db=4.0))

    def test_overwrite_and_armed_fire_ask(self):
        self.assertFalse(self._asks("create_midi_clip", track="Bass"))
        self.assertTrue(self._asks("create_midi_clip", track="Bass", overwrite=True))
        self.assertFalse(self._asks("fire_clip_slot", track="Bass", slot_index=0))
        self.assertTrue(self._asks("fire_clip_slot", track="Gtr", slot_index=0))
        self.assertTrue(self._asks("fire_scene", scene_index=0))  # a track is armed

    def test_modes(self):
        with _set_mode("ask_all"):
            self.assertTrue(MCU.should_ask_m4l_approval("select_track"))
        with _set_mode("never_ask"):
            self.assertFalse(MCU.should_ask_m4l_approval("set_tempo"))


class ContextSourceTests(_Base):
    def test_arranger_context_never_replaces_chat_context(self):
        MCU.update_context({"tempo": 128, "tracks": [{"index": 0, "name": "Kick", "volume": 0.5, "volume_display": "-10 dB"}],
                            "master_track": {"name": "Master", "volume": 0.85}})
        MCU.update_context({"source": "arranger", "tempo": 90, "tracks": [{"index": 0, "name": "Kick", "volume": 0.85}]})
        ctx = MCU.get_context()["live_set"]
        self.assertEqual(ctx["tempo"], 128)
        self.assertEqual(ctx["tracks"][0]["volume_display"], "-10 dB")
        self.assertIsNotNone(ctx["master_track"])
        self.assertEqual(MCU.M4L_STATE["context_by_source"]["arranger"]["context"]["tempo"], 90)
        with mock.patch.object(CH, "send") as send:
            MCU.send_with_live_context("hi")
        self.assertIn("-10 dB", send.call_args[0][0])

    def test_arranger_context_is_the_fallback(self):
        MCU.update_context({"source": "arranger", "tempo": 90, "tracks": [{"index": 0, "name": "Pad"}]})
        self.assertIsNone(MCU.M4L_STATE["context"])
        self.assertEqual(MCU.get_context()["live_set"]["tempo"], 90)

    def test_plain_body_replaces_as_before(self):
        MCU.update_context({"tempo": 100, "tracks": []})
        MCU.update_context({"tempo": 101, "tracks": []})
        self.assertEqual(MCU.M4L_STATE["context"]["tempo"], 101)


HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const acks = [];
const undoCalls = [];
let nextId = 100;
function mk(name, group) { return { id: String(nextId++), name, can_be_armed: 1, is_foldable: group ? 1 : 0, arm: 0, mute: 0, solo: 0, vol: 0.85, pan: 0, sends: [], devices: [], slots: [{ has_clip: 0, clip: null }] }; }
const tracks = [mk('Drums Group', true), mk('Bass')];
const scenes = [{ id: '50', name: 'Intro' }];
const songState = { tempo: 120.0, loop: 0, loop_start: 0, loop_length: 16 };
function LiveAPI(path) {
  this.unquotedpath = path;
  this.id = '1';
  let m = path.match(/^live_set tracks (\d+)$/);
  if (m) this.id = tracks[+m[1]] ? tracks[+m[1]].id : '0';
  m = path.match(/^live_set scenes (\d+)$/);
  if (m) this.id = scenes[+m[1]] ? scenes[+m[1]].id : '0';
  this.getcount = function (prop) {
    if (path === 'live_set' && prop === 'tracks') return tracks.length;
    if (path === 'live_set' && prop === 'scenes') return scenes.length;
    const t = path.match(/^live_set tracks (\d+)$/);
    if (t && prop === 'clip_slots') return tracks[+t[1]].slots.length;
    return 0;
  };
  this.get = function (prop) {
    const t = path.match(/^live_set tracks (\d+)$/);
    if (t) return tracks[+t[1]][prop] !== undefined ? tracks[+t[1]][prop] : 0;
    if (path === 'live_set') return songState[prop] !== undefined ? songState[prop] : 0;
    return 0;
  };
  this.set = function (prop, val) {
    const t = path.match(/^live_set tracks (\d+)$/);
    if (t) { tracks[+t[1]][prop] = val; return; }
    if (path === 'live_set') songState[prop] = val;
  };
  this.call = function (fn) {
    const args = Array.prototype.slice.call(arguments, 1);
    if (path !== 'live_set') return;
    if (fn === 'create_midi_track') { tracks.push(mk('MIDI')); return; }
    if (fn === 'duplicate_track') { const c = JSON.parse(JSON.stringify(tracks[args[0]])); c.id = String(nextId++); tracks.push(c); return; } // a copy NOT at index + 1
    if (fn === 'delete_track') { tracks.splice(args[0], 1); return; }
    if (fn === 'undo') undoCalls.push(1);
  };
}
function XMLHttpRequest() {
  this.open = function () {}; this.setRequestHeader = function () {};
  this.send = function (body) { if (this.url === undefined) {} try { const b = JSON.parse(body); if (b && b.detail !== undefined) acks.push(b); } catch (e) {} this.readyState = 4; this.status = 200; this.responseText = '{}'; if (this.onreadystatechange) this.onreadystatechange(); };
}
const sb = {
  jsarguments: ['chat.js'], LiveAPI, XMLHttpRequest,
  Task: function () { this.repeat = function () {}; this.cancel = function () {}; },
  outlet: function () {}, max: { launchbrowser: function () {} },
  mgraphics: { init: function () {}, redraw: function () {}, set_font_size: function () {}, text_measure: function () { return [10, 10]; }, select_font_face: function () {}, set_source_rgba: function () {}, move_to: function () {}, show_text: function () {}, rectangle: function () {}, rectangle_rounded: function () {}, fill: function () {}, set_line_width: function () {}, stroke: function () {}, arc: function () {} }
};
vm.createContext(sb);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sb);
sb.bang();
function last() { return acks[acks.length - 1].detail; }
function must(c, msg) { if (!c) throw new Error(msg + ' | ' + JSON.stringify({ tracks: tracks.map((t) => t.name), acks })); }
"""


@unittest.skipUnless(shutil.which("node"), "Node.js needed for the simulated Live tests")
class UndoByIdTests(unittest.TestCase):
    def _run(self, script):
        js = MCD.render_js(8791)
        with tempfile.TemporaryDirectory() as td:
            jf, rf = Path(td) / "chat.js", Path(td) / "run.js"
            jf.write_text(js, encoding="utf-8")
            rf.write_text(HARNESS + script + "\nconsole.log('OK');\n", encoding="utf-8")
            r = subprocess.run(["node", str(rf), str(jf)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_timeouts.scaled(20))
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(r.stdout.strip(), "OK")

    def test_undo_deletes_created_track_by_id_and_never_calls_song_undo(self):
        self._run(r"""
sb.execCmd({ id: 1, turn_id: 'm1', action: 'create_midi_track', name: 'AI Keys' });
must(tracks.length === 3 && tracks[2].name === 'AI Keys', 'track not created');
tracks[1].name = 'Bass (hand edit)';   // the producer's own edit after the turn
sb.execCmd({ id: 2, action: 'undo_turn' });
must(undoCalls.length === 0, 'song.undo was called');
must(tracks.length === 2 && tracks[1].name === 'Bass (hand edit)', 'wrong things undone');
must(last().indexOf('Undid 1 change') === 0, 'bad detail ' + last());
""")

    def test_undo_finds_the_track_after_it_moved(self):
        self._run(r"""
sb.execCmd({ id: 1, turn_id: 'm1', action: 'create_midi_track', name: 'AI Keys' });
tracks.unshift(mk('Inserted by hand'));   // the new track is now at a different index
sb.execCmd({ id: 2, action: 'undo_turn' });
must(tracks.map((t) => t.name).join('|') === 'Inserted by hand|Drums Group|Bass', 'deleted the wrong track');
""")

    def test_undo_reports_a_track_the_producer_already_deleted(self):
        self._run(r"""
sb.execCmd({ id: 1, turn_id: 'm1', action: 'create_midi_track', name: 'AI Keys' });
sb.execCmd({ id: 2, turn_id: 'm1', action: 'set_tempo', bpm: 130 });
tracks.pop();                              // deleted by hand
sb.execCmd({ id: 3, action: 'undo_turn' });
must(songState.tempo === 120, 'tempo not restored');
must(last().indexOf('Undid 1 change; 1 skipped') === 0 && last().indexOf('track was deleted') > 0, 'dishonest detail: ' + last());
""")

    def test_duplicate_group_renames_and_undoes_the_new_track(self):
        self._run(r"""
sb.execCmd({ id: 1, turn_id: 'm1', action: 'duplicate_track', track: 'Drums Group', name: 'Drums Copy' });
must(tracks.length === 3 && tracks[2].name === 'Drums Copy', 'renamed the wrong track');
must(tracks[1].name === 'Bass' && tracks[0].name === 'Drums Group', 'neighbour was renamed');
sb.execCmd({ id: 2, action: 'undo_turn' });
must(tracks.length === 2 && undoCalls.length === 0, 'duplicate not undone by id');
""")

    def test_rename_undo_survives_a_moved_track(self):
        self._run(r"""
sb.execCmd({ id: 1, turn_id: 'm1', action: 'rename_track', track: 'Bass', name: 'Sub' });
tracks.unshift(mk('Inserted'));
sb.execCmd({ id: 2, action: 'undo_turn' });
must(tracks[2].name === 'Bass', 'name not restored on the moved track');
""")

    def test_chat_device_script_has_no_song_undo(self):
        self.assertNotIn('call("undo")', MCD.render_js(8791))


if __name__ == "__main__":
    unittest.main()
