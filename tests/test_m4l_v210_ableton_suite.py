"""End-to-end verification for Wave 5A HypnoDAW v2.1.0 Ableton Live Max for Live Suite."""
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import access as AC
from hypnomix.app import ai_models as AIM
from hypnomix.app import chat as CH
from hypnomix.app import daw as DW
from hypnomix.app import device as D
from hypnomix.app import m4l_ab_device as MAB
from hypnomix.app import m4l_arranger_device as MAD
from hypnomix.app import m4l_arranger_ui as MAU
from hypnomix.app import m4l_chat_device as MCD
from hypnomix.app import m4l_chat_ui as MCU
from hypnomix.app import m4l_remixer_device as MRD
from hypnomix.app import m4l_remixer_ui as MRU
from hypnomix.app import plugin_updates as PU
from hypnomix.app import server as S
from hypnomix.core import paths as HP
from hypnomix import cli as CLI
from tests import _jscheck
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)


def _minimal_template(path: Path) -> Path:
    blank = {
        "patcher": {
            "boxes": [
                {"box": {"id": "obj-1", "maxclass": "newobj", "numinlets": 2, "numoutlets": 2, "outlettype": ["signal", "signal"], "text": "plugin~"}},
                {"box": {"id": "obj-2", "maxclass": "newobj", "numinlets": 2, "numoutlets": 0, "outlettype": [], "text": "plugout~"}},
                {"box": {"id": "obj-9", "maxclass": "comment", "text": "Device vertical limit"}},
            ],
            "lines": [
                {"patchline": {"destination": ["obj-2", 0], "source": ["obj-1", 0]}},
                {"patchline": {"destination": ["obj-2", 1], "source": ["obj-1", 1]}},
            ],
            "openinpresentation": 0,
            "devicewidth": 0.0,
        }
    }
    D.write_amxd(path, b"ampf\x04\x00\x00\x00aaaameta\x04\x00\x00\x00\x00\x00\x00\x00", blank)
    return path


def _strip_js_comments_and_strings(src: str) -> str:
    """Strip comments and string literals so ES6 token checks never trigger on UI copy."""
    out = []
    i, n = 0, len(src)
    while i < n:
        ch = src[i]
        if src.startswith("//", i):
            nl = src.find("\n", i)
            i = n if nl < 0 else nl
        elif src.startswith("/*", i):
            end = src.find("*/", i + 2)
            i = n if end < 0 else end + 2
        elif ch in ('"', "'"):
            j = i + 1
            while j < n and src[j] != ch:
                j += 2 if src[j] == "\\" else 1
            out.append(" ")
            i = j + 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


class M4LV210RegistrationAndES5Tests(unittest.TestCase):
    def test_all_four_devices_registered_in_plugin_updates_and_cli(self):
        ids = {d[0] for d in PU.DEVICES}
        for want in ("live-chat", "live-arranger", "live-remixer", "live-ab"):
            self.assertIn(want, ids)
        for cmd in ("chatdevice", "arrangerdevice", "remixerdevice", "abdevice"):
            self.assertIn(cmd, CLI.COMMANDS)

    def test_all_four_sidecar_scripts_are_strict_es5_and_parse(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tpl = _minimal_template(root / "Max Audio Effect.amxd")
            d_chat = MCD.build(root / "chat", tpl)
            d_arr = MAD.build(root / "arr", tpl)
            d_rem = MRD.build(root / "rem", tpl)
            d_ab = MAB.build(root / "ab", tpl)

            scripts = {
                MCD.JS_NAME: d_chat / MCD.JS_NAME,
                MAD.JS_NAME: d_arr / MAD.JS_NAME,
                MRD.JS_NAME: d_rem / MRD.JS_NAME,
                MAB.JS_NAME: d_ab / MAB.JS_NAME,
            }
            try:
                problems = _jscheck.parse(scripts)
            except _jscheck.Missing as e:
                self.skipTest(str(e))
            self.assertEqual(problems, [])

            for name, p in scripts.items():
                code = _strip_js_comments_and_strings(p.read_text(encoding="utf-8"))
                self.assertIsNone(re.search(r"\b(?:let|const|class)\b", code), f"{name} uses ES6 keyword")
                self.assertNotIn("=>", code, f"{name} uses ES6 arrow function")
                self.assertNotIn("`", p.read_text(encoding="utf-8"), f"{name} uses template literal")

            # Snapshot A-B must be 100% standalone (zero HTTP / XMLHttpRequest)
            ab_src = (d_ab / MAB.JS_NAME).read_text(encoding="utf-8")
            self.assertNotIn("XMLHttpRequest", ab_src)
            self.assertNotIn("127.0.0.1", ab_src)


class M4LChatV210ParityTests(unittest.TestCase):
    def setUp(self):
        MCU.reset_state()

    def tearDown(self):
        MCU.reset_state()

    def test_autonomy_3tier_and_expanded_allowed_actions(self):
        expected = {
            "jump", "select_track", "set_tempo", "play", "stop",
            "set_track_mute", "set_track_solo", "set_track_arm",
            "set_track_volume", "set_track_pan", "set_send_level",
            "set_device_on", "set_device_param",
            "create_midi_track", "create_audio_track", "duplicate_track",
            "rename_track", "create_midi_clip", "fire_clip_slot",
            "fire_scene", "create_scene", "set_loop_range", "undo_turn",
        }
        self.assertTrue(expected.issubset(MCU.ALLOWED_ACTIONS))

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(CH, "CONF", Path(td) / "ai.json"):
                for mode in ("ask_all", "ask_destructive", "never_ask"):
                    code, res = MCU.handle_post("/api/m4l/autonomy", {"autonomy": mode})
                    self.assertEqual((code, res["ok"], res["autonomy"]), (200, True, mode))
                    self.assertEqual(CH.autonomy_mode(), mode)

                MCU.handle_post("/api/m4l/autonomy", {"autonomy": "ask_destructive"})
                self.assertFalse(MCU.should_ask_m4l_approval("set_track_volume"))
                self.assertFalse(MCU.should_ask_m4l_approval("create_midi_clip"))
                self.assertTrue(MCU.should_ask_m4l_approval("delete_track"))
                self.assertTrue(MCU.should_ask_m4l_approval("set_track_volume", payload={"destructive": True}))

                MCU.handle_post("/api/m4l/autonomy", {"autonomy": "ask_all"})
                self.assertTrue(MCU.should_ask_m4l_approval("set_track_volume"))

                MCU.handle_post("/api/m4l/autonomy", {"autonomy": "never_ask"})
                self.assertFalse(MCU.should_ask_m4l_approval("delete_track"))

        # Validate & queue new actions + undo_turn
        code, q_trk = MCU.handle_post("/api/m4l/action", {"action": "create_midi_track", "name": "64-Pad Kit", "card_id": "m5_c0", "approved_by_user": True})
        self.assertEqual((code, q_trk["ok"]), (200, True))
        code, q_clip = MCU.handle_post(
            "/api/m4l/action",
            {
                "action": "create_midi_clip",
                "track": "64-Pad Kit",
                "slot_index": 0,
                "length_beats": 16,
                "notes": [
                    {"pitch": 36, "start_time": 0.0, "duration": 0.25, "velocity": 100, "mute": 0},
                    {"pitch": 99, "start_time": 3.5, "duration": 0.5, "velocity": 88, "mute": 0},
                ],
                "card_id": "m5_c1",
                "approved_by_user": True,
            },
        )
        self.assertEqual((code, q_clip["ok"]), (200, True))
        self.assertEqual(len(q_clip["cmd"]["notes"]), 2)
        self.assertEqual(q_clip["cmd"]["notes"][1]["pitch"], 99)

        code, ctx = MCU.handle_get("/api/m4l/state", {})
        self.assertEqual(code, 200)
        self.assertTrue(ctx["last_turn"]["can_undo"])
        self.assertEqual(ctx["last_turn"]["count"], 2)

        code, undo_res = MCU.handle_post("/api/m4l/undo_turn", {})
        self.assertEqual((code, undo_res["ok"]), (200, True))
        self.assertEqual(undo_res["cmd"]["action"], "undo_turn")

        # Second undo in a row refuses cleanly
        code, undo_again = MCU.handle_post("/api/m4l/undo_turn", {})
        self.assertEqual((code, undo_again["ok"]), (200, False))

        # HTML includes autonomy selector, Undo Turn button, and passes node --check
        html = MCU.render_m4l_chat_html("tok-1", nonce="n-1")
        self.assertIn("autonomyPick", html)
        self.assertIn("btnUndoTurn", html)
        self.assertIn("/api/m4l/undo_turn", html)
        m = re.search(r"<script[^>]*>([\s\S]*?)</script>", html)
        self.assertIsNotNone(m)
        if shutil.which("node"):
            with tempfile.TemporaryDirectory() as td:
                jp = Path(td) / "chat_inline.js"
                jp.write_text(m.group(1), encoding="utf-8")
                r = subprocess.run(["node", "--check", str(jp)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_timeouts.scaled(15))
                self.assertEqual(r.returncode, 0, r.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js needed for LiveAPI execution & undo tests")
    def test_chat_js_executes_expanded_actions_and_atomic_undo_with_hand_edit_guard(self):
        js_src = MCD.render_js(8791)
        harness = r"""
const fs = require('fs');
const vm = require('vm');

const acks = [];
const undoCalls = [];
const fired = [];
let nextId = 100;
const tracks = [
  {
    id: '10', name: 'Lead Vocal', can_be_armed: 1, is_foldable: 0, arm: 0, mute: 0, solo: 0,
    vol: 0.85, pan: 0.0, sends: [0.1, 0.2],
    devices: [{ name: 'EQ Eight', params: [{ name: 'Device On', min: 0, max: 1, value: 1 }, { name: '1 Gain A', min: -15, max: 15, value: 0 }] }],
    slots: [{ has_clip: 0, clip: null }, { has_clip: 0, clip: null }]
  }
];
const scenes = [{ id: '50', name: 'Intro' }];
const songState = { tempo: 120.0, is_playing: 0, loop: 0, loop_start: 0.0, loop_length: 16.0 };

function LiveAPI(path) {
  this.unquotedpath = path;
  this.id = '1';
  if (path === 'live_set master_track') this.id = '99';
  const idm = path.match(/^live_set tracks (\d+)$/);
  if (idm) this.id = tracks[parseInt(idm[1], 10)] ? tracks[parseInt(idm[1], 10)].id : '0';
  const idsc = path.match(/^live_set scenes (\d+)$/);
  if (idsc) this.id = scenes[parseInt(idsc[1], 10)] ? scenes[parseInt(idsc[1], 10)].id : '0';
  this.getcount = function (prop) {
    if (path === 'live_set' && prop === 'tracks') return tracks.length;
    if (path === 'live_set' && prop === 'return_tracks') return 0;
    if (path === 'live_set' && prop === 'scenes') return scenes.length;
    const m = path.match(/^live_set tracks (\d+)$/);
    if (m) {
      const tr = tracks[parseInt(m[1], 10)];
      if (prop === 'clip_slots') return tr.slots.length;
      if (prop === 'sends') return tr.sends.length;
      if (prop === 'devices') return tr.devices.length;
    }
    const mm = path.match(/^live_set tracks (\d+) mixer_device$/);
    if (mm && prop === 'sends') return tracks[parseInt(mm[1], 10)].sends.length;
    const dm = path.match(/^live_set tracks (\d+) devices (\d+)$/);
    if (dm && prop === 'parameters') return tracks[parseInt(dm[1], 10)].devices[parseInt(dm[2], 10)].params.length;
    return 0;
  };
  this.get = function (prop) {
    if (path === 'live_set') return songState[prop] !== undefined ? songState[prop] : 0;
    const tm = path.match(/^live_set tracks (\d+)$/);
    if (tm) {
      const tr = tracks[parseInt(tm[1], 10)];
      return tr[prop] !== undefined ? tr[prop] : 0;
    }
    const vm2 = path.match(/^live_set tracks (\d+) mixer_device (volume|panning)$/);
    if (vm2) {
      const tr = tracks[parseInt(vm2[1], 10)];
      return prop === 'value' ? (vm2[2] === 'volume' ? tr.vol : tr.pan) : 0;
    }
    const sm = path.match(/^live_set tracks (\d+) mixer_device sends (\d+)$/);
    if (sm) {
      const tr = tracks[parseInt(sm[1], 10)];
      return prop === 'value' ? tr.sends[parseInt(sm[2], 10)] : ('Send ' + sm[2]);
    }
    const csm = path.match(/^live_set tracks (\d+) clip_slots (\d+)$/);
    if (csm) return tracks[parseInt(csm[1], 10)].slots[parseInt(csm[2], 10)][prop] || 0;
    const clm = path.match(/^live_set tracks (\d+) clip_slots (\d+) clip$/);
    if (clm) return tracks[parseInt(clm[1], 10)].slots[parseInt(clm[2], 10)].clip[prop] || '';
    const pm = path.match(/^live_set tracks (\d+) devices (\d+) parameters (\d+)$/);
    if (pm) {
      const p = tracks[parseInt(pm[1], 10)].devices[parseInt(pm[2], 10)].params[parseInt(pm[3], 10)];
      return p[prop] !== undefined ? p[prop] : 0;
    }
    const scm = path.match(/^live_set scenes (\d+)$/);
    if (scm) return scenes[parseInt(scm[1], 10)].name;
    return 0;
  };
  this.set = function (prop, val) {
    if (path === 'live_set') { songState[prop] = val; return; }
    const tm = path.match(/^live_set tracks (\d+)$/);
    if (tm) { tracks[parseInt(tm[1], 10)][prop] = val; return; }
    const vm2 = path.match(/^live_set tracks (\d+) mixer_device (volume|panning)$/);
    if (vm2 && prop === 'value') {
      if (vm2[2] === 'volume') tracks[parseInt(vm2[1], 10)].vol = val;
      else tracks[parseInt(vm2[1], 10)].pan = val;
      return;
    }
    const sm = path.match(/^live_set tracks (\d+) mixer_device sends (\d+)$/);
    if (sm && prop === 'value') { tracks[parseInt(sm[1], 10)].sends[parseInt(sm[2], 10)] = val; return; }
    const clm = path.match(/^live_set tracks (\d+) clip_slots (\d+) clip$/);
    if (clm) { tracks[parseInt(clm[1], 10)].slots[parseInt(clm[2], 10)].clip[prop] = val; return; }
    const pm = path.match(/^live_set tracks (\d+) devices (\d+) parameters (\d+)$/);
    if (pm && prop === 'value') { tracks[parseInt(pm[1], 10)].devices[parseInt(pm[2], 10)].params[parseInt(pm[3], 10)].value = val; return; }
    const scm = path.match(/^live_set scenes (\d+)$/);
    if (scm) { scenes[parseInt(scm[1], 10)][prop] = val; }
  };
  this.call = function (fn) {
    const args = Array.prototype.slice.call(arguments, 1);
    if (path === 'live_set' && fn === 'create_midi_track') {
      tracks.push({ id: String(nextId++), name: 'MIDI', can_be_armed: 1, is_foldable: 0, arm: 0, mute: 0, solo: 0, vol: 0.85, pan: 0, sends: [0, 0], devices: [], slots: [{ has_clip: 0, clip: null }] });
      return;
    }
    if (path === 'live_set' && fn === 'create_audio_track') {
      tracks.push({ id: String(nextId++), name: 'Audio', can_be_armed: 1, is_foldable: 0, arm: 0, mute: 0, solo: 0, vol: 0.85, pan: 0, sends: [0, 0], devices: [], slots: [{ has_clip: 0, clip: null }] });
      return;
    }
    if (path === 'live_set' && fn === 'duplicate_track') {
      const cp = JSON.parse(JSON.stringify(tracks[args[0]])); cp.id = String(nextId++); tracks.splice(args[0] + 1, 0, cp);
      return;
    }
    if (path === 'live_set' && fn === 'create_scene') {
      scenes.push({ id: String(nextId++), name: 'Scene' });
      return;
    }
    if (path === 'live_set' && fn === 'delete_track') { tracks.splice(args[0], 1); return; }
    if (path === 'live_set' && fn === 'delete_scene') { scenes.splice(args[0], 1); return; }
    if (path === 'live_set' && fn === 'undo') {
      undoCalls.push('undo');
      return;
    }
    const csm = path.match(/^live_set tracks (\d+) clip_slots (\d+)$/);
    if (csm && fn === 'create_clip') {
      const slot = tracks[parseInt(csm[1], 10)].slots[parseInt(csm[2], 10)];
      slot.has_clip = 1;
      slot.clip = { name: '', length: args[0], notes: [] };
      return;
    }
    if (csm && fn === 'fire') { fired.push(path); return; }
    const clm = path.match(/^live_set tracks (\d+) clip_slots (\d+) clip$/);
    if (clm && fn === 'add_new_notes') {
      tracks[parseInt(clm[1], 10)].slots[parseInt(clm[2], 10)].clip.notes = args[0].notes;
      return;
    }
    const scm = path.match(/^live_set scenes (\d+)$/);
    if (scm && fn === 'fire') { fired.push(path); return; }
  };
}

function XMLHttpRequest() {
  this.open = function (m, u) { this.url = u; };
  this.setRequestHeader = function () {};
  this.send = function (body) {
    if (this.url.indexOf('/api/m4l/ack') >= 0) acks.push(JSON.parse(body));
    this.readyState = 4; this.status = 200;
    this.responseText = JSON.stringify({ ok: true });
    if (this.onreadystatechange) this.onreadystatechange();
  };
}

const sb = {
  jsarguments: ['hypnomix_ai_chat.js'],
  LiveAPI,
  Task: function () { this.repeat = function () {}; this.cancel = function () {}; },
  XMLHttpRequest,
  outlet: function () {},
  max: { launchbrowser: function () {} },
  mgraphics: {
    init: function () {}, redraw: function () {}, set_font_size: function () {},
    text_measure: function () { return [20, 10]; }, select_font_face: function () {},
    set_source_rgba: function () {}, move_to: function () {}, show_text: function () {},
    rectangle: function () {}, rectangle_rounded: function () {}, fill: function () {},
    set_line_width: function () {}, stroke: function () {}, arc: function () {}
  }
};
vm.createContext(sb);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sb);
sb.bang();

// Turn 1: mix tweaks + structural creation + 64-pad MIDI clip
sb.execCmd({ id: 1, turn_id: 'm1', action: 'set_track_volume', track: 'Lead Vocal', value: 0.62 });
sb.execCmd({ id: 2, turn_id: 'm1', action: 'set_send_level', track: 'Lead Vocal', send_index: 0, value: 0.45 });
sb.execCmd({ id: 3, turn_id: 'm1', action: 'set_track_arm', track: 'Lead Vocal', arm: true });
sb.execCmd({ id: 4, turn_id: 'm1', action: 'set_loop_range', loop_start: 8, loop_length: 8, loop: true });
sb.execCmd({ id: 5, turn_id: 'm1', action: 'create_midi_track', name: '64-Pad Kit' });
sb.execCmd({
  id: 6, turn_id: 'm1', action: 'create_midi_clip', track: '64-Pad Kit', length_beats: 16,
  notes: [{ pitch: 36, start_time: 0, duration: 0.5, velocity: 100, mute: 0 }, { pitch: 99, start_time: 2, duration: 0.5, velocity: 90, mute: 0 }]
});
sb.execCmd({ id: 7, turn_id: 'm1', action: 'create_scene', name: 'Drop 1' });
sb.execCmd({ id: 8, turn_id: 'm1', action: 'fire_scene', scene_index: 0 });
sb.execCmd({ id: 9, turn_id: 'm1', action: 'fire_clip_slot', track: '64-Pad Kit', slot_index: 0 });

if (Math.abs(tracks[0].vol - 0.62) > 1e-4) throw new Error('volume not applied');
if (Math.abs(tracks[0].sends[0] - 0.45) > 1e-4) throw new Error('send not applied');
if (tracks[0].arm !== 1) throw new Error('arm not applied');
if (tracks[1].name !== '64-Pad Kit') throw new Error('midi track not created/named');
if (tracks[1].slots[0].clip.notes.length !== 2 || tracks[1].slots[0].clip.notes[1].pitch !== 99) throw new Error('64-pad notes missing');
if (fired.length !== 2) throw new Error('fire_scene / fire_clip_slot did not fire');

// Producer hand-moves Lead Vocal fader AFTER Turn 1 -> undo_turn must NOT clobber their hand edit!
tracks[0].vol = 0.77;
sb.execCmd({ id: 10, action: 'undo_turn' });
if (Math.abs(tracks[0].vol - 0.77) > 1e-4) throw new Error('undo_turn clobbered hand-edited fader!');
if (Math.abs(tracks[0].sends[0] - 0.1) > 1e-4) throw new Error('undo_turn did not revert untouched send');
if (tracks[0].arm !== 0) throw new Error('undo_turn did not revert arm');
if (songState.loop_start !== 0.0 || songState.loop_length !== 16.0) throw new Error('undo_turn did not revert loop');
if (undoCalls.length !== 0) throw new Error('undo_turn must not call song.undo, got ' + undoCalls.length);
if (tracks.length !== 1 || tracks[0].name !== 'Lead Vocal') throw new Error('undo_turn did not delete the created track');
if (scenes.length !== 1) throw new Error('undo_turn did not delete the created scenes');
const lastAck = acks[acks.length - 1];
if (!lastAck || lastAck.detail.indexOf('hand-edited') < 0) throw new Error('missing hand-edit skip warning: ' + JSON.stringify(lastAck));

console.log('OK');
"""
        with tempfile.TemporaryDirectory() as td:
            jf = Path(td) / "chat.js"
            rf = Path(td) / "run.js"
            jf.write_text(js_src, encoding="utf-8")
            rf.write_text(harness, encoding="utf-8")
            r = subprocess.run(["node", str(rf), str(jf)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_timeouts.scaled(15))
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertEqual(r.stdout.strip(), "OK")


class M4LArrangerTests(unittest.TestCase):
    def setUp(self):
        MCU.reset_state()

    def tearDown(self):
        MCU.reset_state()

    def test_arranger_html_and_create_track_bridge(self):
        html = MAU.render_m4l_arranger_html("tok-arr", nonce="n-arr")
        for needle in (
            "Bass", "Drums", "Chords / Pad", "Guitar", "Synth", "Harmony",
            "Redo Loop Section", "ACE-Step 1.5", "Google Lyria 4 BYOK",
            "Unload Model", "Create Track in Live", "Reveal WAV",
        ):
            self.assertIn(needle, html)
        self.assertIsNone(re.search(r"\son(?:click|change|submit)\s*=", html, re.I))
        m = re.search(r"<script[^>]*>([\s\S]*?)</script>", html)
        self.assertIsNotNone(m)
        if shutil.which("node"):
            with tempfile.TemporaryDirectory() as td:
                jp = Path(td) / "arr_inline.js"
                jp.write_text(m.group(1), encoding="utf-8")
                r = subprocess.run(["node", "--check", str(jp)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_timeouts.scaled(15))
                self.assertEqual(r.returncode, 0, r.stderr)

        MCU.handle_post("/api/m4l/context", {"tempo": 125.0, "tracks": [], "audio_clips": []})
        with tempfile.TemporaryDirectory() as td:
            home_dir = Path(td)
            ai_wav = home_dir / "ai" / "bass.wav"
            ai_wav.parent.mkdir(parents=True, exist_ok=True)
            sf.write(str(ai_wav), np.zeros((4800, 2), dtype=np.float32), 48000)
            with mock.patch.object(HP, "HOME", home_dir):
                code, res = MAU.handle_post("/api/m4l/arranger/create_track", {"name": "Bass (AI 1)", "path": str(ai_wav), "position_s": 4.8})
                self.assertEqual((code, res["ok"]), (200, True))
                self.assertEqual(res["position_beats"], 10.0)

        code, p = MCU.handle_get("/api/m4l/poll", {"since": "0", "role": "arranger"})
        self.assertEqual(code, 200)
        self.assertEqual([c["action"] for c in p["cmds"]], ["create_audio_clip"])

        code, st = MAU.handle_get("/api/m4l/arranger/state", {})
        self.assertEqual(code, 200)
        self.assertIn("models", st)
        self.assertIn("lyria_key", st)


class M4LRemixerAnd64PadKitTests(unittest.TestCase):
    def setUp(self):
        MCU.reset_state()

    def tearDown(self):
        MCU.reset_state()

    def test_remixer_html_and_build_64pad_kit_with_active_p85_and_live_queue(self):
        html = MRU.render_m4l_remixer_html("tok-rem", nonce="n-rem")
        for needle in (
            "Organic Indie Folk", "Astral Trance", "Dubstep", "House", "Hip-Hop", "Lo-Fi", "Ambient",
            "Organic Recordings Only", "Honor Original Intro &amp; Outro Fades",
            "Warm Pad &amp; Shimmer Bridge", "Filter Washout -&gt; Drop", "Half-Time Pocket", "Chord-Locked Arp Drift",
            "Remix Layer Blend", "Build 64-Pad Kit",
        ):
            self.assertIn(needle, html)
        self.assertIsNone(re.search(r"\son(?:click|change|submit)\s*=", html, re.I))
        m = re.search(r"<script[^>]*>([\s\S]*?)</script>", html)
        self.assertIsNotNone(m)
        if shutil.which("node"):
            with tempfile.TemporaryDirectory() as td:
                jp = Path(td) / "rem_inline.js"
                jp.write_text(m.group(1), encoding="utf-8")
                r = subprocess.run(["node", "--check", str(jp)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_timeouts.scaled(15))
                self.assertEqual(r.returncode, 0, r.stderr)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sr = 48000
            t = np.linspace(0.0, 4.0, sr * 4, endpoint=False)
            # Sparse rhythmic guitar + drum audio fixture
            y = np.stack([0.25 * np.sin(2 * math.pi * 220 * t), 0.25 * np.sin(2 * math.pi * 330 * t)], axis=1).astype(np.float32)
            # Add silent gaps to exercise active-p85 RMS calibration
            y[: sr // 2] = 0.0
            src_wav = root / "acoustic_guitar.wav"
            sf.write(str(src_wav), y, sr, subtype="PCM_24")

            MCU.handle_post(
                "/api/m4l/context",
                {
                    "tempo": 108.0,
                    "tracks": [],
                    "audio_clips": [{"track": "Guitar", "name": "Guitar Loop", "file_path": str(src_wav), "length": 8.0}],
                },
            )
            code, res = MRU.handle_post(
                "/api/m4l/remixer/build_64pad_kit",
                {
                    "genre": "organic_indie",
                    "organic_only": True,
                    "honor_intro_outro_fades": True,
                    "breakdown_style": "warm_pad_bridge",
                    "remix_blend_pct": 100.0,
                    "bars": 8,
                },
            )
            self.assertEqual((code, res["ok"], res["pad_count"]), (200, True, 64))
            self.assertEqual(res["calibration"], "active_p85")

            kit_dir = Path(res["kit_dir"])
            self.assertTrue((kit_dir / "kit.json").is_file())
            wavs = sorted(kit_dir.glob("*.wav"))
            self.assertEqual(len(wavs), 64)
            kit = json.loads((kit_dir / "kit.json").read_text(encoding="utf-8"))
            self.assertEqual(kit["pad_count"], 64)
            self.assertEqual(kit["pads"][0]["midi_note"], 36)
            self.assertEqual(kit["pads"][63]["midi_note"], 99)
            self.assertTrue(all(-26.0 <= p["p85_rms_db"] <= -10.0 for p in kit["pads"]))

            # Queued MIDI track + 64-pad groove clip on /api/m4l/poll
            code, p = MCU.handle_get("/api/m4l/poll", {"since": "0"})
            self.assertEqual(code, 200)
            self.assertEqual([c["action"] for c in p["cmds"]], ["create_midi_track", "create_midi_clip"])
            self.assertEqual(p["cmds"][0]["name"], "64-Pad Remix Sampler")
            notes = p["cmds"][1]["notes"]
            self.assertGreater(len(notes), 0)
            self.assertTrue(all(36 <= n["pitch"] <= 99 for n in notes))


class M4LSnapshotABTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js needed to verify standalone Snapshot A-B speed & accuracy")
    def test_standalone_4_slot_capture_recall_sub_30ms_and_gain_match(self):
        js_src = MAB.render_js()
        from tests.test_m4l_arranger_ab_fixes import AB_WORLD_JS
        harness = r"""
const fs = require('fs');
const vm = require('vm');

const outlets = [];
const tracks = [];
for (let i = 0; i < 16; i++) {
  const params = [{ value: 1 }];
  for (let p = 1; p <= 20; p++) params.push({ value: 0.25 + p * 0.01, is_enabled: 1 });
  tracks.push({
    vol: 0.85, pan: 0.0, mute: 0, solo: 0, sends: [0.1, 0.2],
    devices: [{ id: String(1000 + i), params }]
  });
}
const returns = [{ vol: 0.8, pan: 0.0, mute: 0, solo: 0, sends: [], devices: [] }];
const master = { vol: 0.85, devices: [{ id: '9999', params: [{ value: 1 }, { value: 0.5 }] }] };

/*WORLD*/

const sb = {
  LiveAPI,
  outlet: function () { outlets.push(Array.prototype.slice.call(arguments)); },
  mgraphics: {
    init: function () {}, redraw: function () {}, set_font_size: function () {},
    text_measure: function () { return [20, 10]; }, select_font_face: function () {},
    set_source_rgba: function () {}, move_to: function () {}, show_text: function () {},
    rectangle: function () {}, rectangle_rounded: function () {}, fill: function () {},
    set_line_width: function () {}, stroke: function () {}
  }
};
vm.createContext(sb);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sb);
sb.bang();

sb.captureSlot('A');
tracks[0].vol = 0.55; tracks[0].mute = 1; tracks[0].sends[1] = 0.72;
tracks[0].devices[0].params[4].value = 0.91;
sb.captureSlot('B');
sb.trim_db(-3.0);

const t0 = Date.now();
sb.flip_ab(); // B -> A
const dt = Date.now() - t0;
if (dt >= 30) throw new Error('Snapshot switch took too long: ' + dt + 'ms');
if (Math.abs(tracks[0].vol - 0.85) > 1e-5 || tracks[0].mute !== 0 || Math.abs(tracks[0].devices[0].params[4].value - 0.29) > 1e-5) {
  throw new Error('Snapshot A recall mismatch');
}

sb.flip_ab(); // A -> B (must also restore B's -3.0 dB trim!)
if (Math.abs(tracks[0].vol - 0.55) > 1e-5 || tracks[0].mute !== 1 || Math.abs(tracks[0].devices[0].params[4].value - 0.91) > 1e-5) {
  throw new Error('Snapshot B recall mismatch');
}
const lastTrim = outlets.filter((o) => o[1] === 'trim_amp').pop();
if (!lastTrim || Math.abs(lastTrim[2] - Math.pow(10, -3.0 / 20)) > 1e-4) {
  throw new Error('Gain-match trim_amp mismatch: ' + JSON.stringify(lastTrim));
}

sb.captureSlot('C');
sb.captureSlot('D');
sb.copyAtoB();
sb.recallSlot('B');
if (Math.abs(tracks[0].vol - 0.85) > 1e-5) throw new Error('Copy A->B failed');
console.log('OK');
""".replace("/*WORLD*/", AB_WORLD_JS)
        with tempfile.TemporaryDirectory() as td:
            jf = Path(td) / "ab.js"
            rf = Path(td) / "run.js"
            jf.write_text(js_src, encoding="utf-8")
            rf.write_text(harness, encoding="utf-8")
            r = subprocess.run(["node", str(rf), str(jf)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_timeouts.scaled(15))
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertEqual(r.stdout.strip(), "OK")


class M4LSuiteServerIntegrationTests(unittest.TestCase):
    def test_server_routes_for_arranger_remixer_autonomy_and_undo(self):
        MCU.reset_state()
        td = tempfile.TemporaryDirectory()
        old_home = os.environ.get("HYPNOMIX_APP_HOME")
        os.environ["HYPNOMIX_APP_HOME"] = td.name
        srv = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(0))
        port = srv.server_address[1]
        srv.RequestHandlerClass = S.make_handler(port)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{port}"

        def req(path, body=None):
            headers = {"X-Hypnomix": S.TOKEN}
            data = None
            if body is not None:
                headers["Content-Type"] = "application/json"
                data = json.dumps(body).encode("utf-8")
            r = urllib.request.Request(base + path, data=data, headers=headers, method="POST" if body is not None else "GET")
            with urllib.request.urlopen(r, timeout=5) as resp:
                raw = resp.read()
                ct = resp.headers.get("Content-Type", "")
                return resp.status, (json.loads(raw) if "json" in ct else raw.decode("utf-8", "replace"))

        try:
            with mock.patch.object(DW, "pause_engine_for_m4l", return_value={"was_running": False, "engine_running": False}):
                for pg in ("/m4l-chat", "/m4l-arranger", "/m4l-remixer"):
                    st_code, html = req(pg)
                    self.assertEqual(st_code, 200)
                    self.assertIn(S.TOKEN, html)

                c1, r1 = req("/api/m4l/arranger/state")
                self.assertEqual(c1, 200)
                self.assertIn("models", r1)

                c2, r2 = req("/api/m4l/remixer/state")
                self.assertEqual(c2, 200)
                self.assertEqual(len(r2["genres"]), 7)

                c3, r3 = req("/api/m4l/action", {"action": "set_tempo", "bpm": 132.0, "approved_by_user": True})
                self.assertEqual((c3, r3["ok"]), (200, True))
                c4, r4 = req("/api/m4l/undo_turn", {})
                self.assertEqual((c4, r4["ok"]), (200, True))
        finally:
            srv.shutdown()
            srv.server_close()
            td.cleanup()
            if old_home is None:
                os.environ.pop("HYPNOMIX_APP_HOME", None)
            else:
                os.environ["HYPNOMIX_APP_HOME"] = old_home
            MCU.reset_state()


class M4LSecurityAndAutonomyRegressionTests(unittest.TestCase):
    def setUp(self):
        MCU.reset_state()

    def tearDown(self):
        MCU.reset_state()

    def test_fix1_reveal_path_confined_and_no_symlink_leak(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home_dir = root / "home"
            ai_dir = home_dir / "ai"
            kits_dir = home_dir / "ableton_kits" / "latest_64pad"
            outside_dir = root / "outside"
            ai_dir.mkdir(parents=True)
            kits_dir.mkdir(parents=True)
            outside_dir.mkdir(parents=True)

            ai_wav = ai_dir / "part.wav"
            kit_json = kits_dir / "kit.json"
            variant_wav = outside_dir / "recorded_variant.wav"
            secret_file = outside_dir / "super_secret_target.wav"
            bad_ext = ai_dir / "notes.txt"
            for f in (ai_wav, variant_wav, secret_file):
                sf.write(str(f), np.zeros((480, 2), dtype=np.float32), 48000)
            kit_json.write_text("{}", encoding="utf-8")
            bad_ext.write_text("hi", encoding="utf-8")
            sym_escape = ai_dir / "escape.wav"
            sym_escape.symlink_to(secret_file)

            fake_jobs = [{"id": "j1", "result": {"variants": [{"path": str(variant_wav)}]}}]
            with mock.patch.object(HP, "HOME", home_dir), \
                 mock.patch.object(AIM, "jobs", return_value=fake_jobs), \
                 mock.patch.object(MCU.subprocess, "Popen") as popen_mock:
                # Allowed: ai/*.wav, ableton_kits/*/kit.json, recorded job variant
                for ok_path in (ai_wav, kit_json, variant_wav):
                    code, res = MCU.handle_post("/api/m4l/reveal", {"path": str(ok_path)})
                    self.assertEqual((code, res["ok"]), (200, True))
                self.assertEqual(popen_mock.call_count, 3)

                # Rejected: outside file, directory, disallowed ext, symlink escape
                for bad_path in (outside_dir / "unlisted.wav", kits_dir, bad_ext, sym_escape, "/etc/passwd"):
                    code, err = MCU.handle_post("/api/m4l/reveal", {"path": str(bad_path)})
                    self.assertEqual(code, 403, f"expected 403 for {bad_path}, got {code}")
                    self.assertNotIn("super_secret_target", json.dumps(err))
                    self.assertNotIn(str(outside_dir), json.dumps(err))
                    with self.assertRaises(ValueError):
                        MCU.reveal_path({"path": str(bad_path)})

    def test_fix2_remixer_out_dir_confined_and_only_01_64_slices_unlinked_and_audio_sources_only(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home_dir = root / "home"
            kits_root = home_dir / "ableton_kits"
            kits_root.mkdir(parents=True)
            outside = root / "outside"
            outside.mkdir()
            outside_wav = outside / "01_precious.wav"
            sf.write(str(outside_wav), np.ones((4800, 2), dtype=np.float32) * 0.2, 48000)

            src_wav = root / "loop.wav"
            sf.write(str(src_wav), np.ones((48000, 2), dtype=np.float32) * 0.2, 48000)
            bad_txt = root / "not_audio.txt"
            bad_txt.write_text("not audio", encoding="utf-8")

            with mock.patch.object(HP, "HOME", home_dir):
                # _collect_source_paths must exclude directories, missing files, and non-audio files
                collected = MRU._collect_source_paths({"audio_paths": [str(root), str(bad_txt), str(src_wav), str(root / "missing.wav")]})
                self.assertEqual(collected, [src_wav.resolve()])

                # Traversal out_dir must raise ValueError and never touch outside_wav
                for bad_out in (str(outside), str(kits_root / ".." / "outside"), str(kits_root)):
                    with self.assertRaises(ValueError):
                        MRU.build_64pad_kit({"audio_paths": [str(src_wav)], "out_dir": bad_out})
                self.assertTrue(outside_wav.is_file())

                # Inside ableton_kits: only pads named in the previous kit.json are replaced; other WAVs preserved
                custom_dir = kits_root / "custom_kit"
                custom_dir.mkdir()
                keep_wav = custom_dir / "keep_me.wav"
                extra_num_wav = custom_dir / "99_keep_me.wav"
                old_slice_wav = custom_dir / "01_old_slice.wav"
                for p in (keep_wav, extra_num_wav, old_slice_wav):
                    sf.write(str(p), np.zeros((480, 2), dtype=np.float32), 48000)

                res = MRU.build_64pad_kit({"audio_paths": [str(src_wav)], "out_dir": str(custom_dir), "bars": 4})
                self.assertTrue(res["ok"])
                self.assertTrue(keep_wav.is_file())
                self.assertTrue(extra_num_wav.is_file())
                self.assertTrue(old_slice_wav.exists())  # not listed in a previous kit.json: left alone

    def _kit_env(self, td):
        root = Path(td)
        home_dir = root / "home"
        (home_dir / "ableton_kits").mkdir(parents=True)
        src = root / "loop.wav"
        sf.write(str(src), np.ones((48000, 2), dtype=np.float32) * 0.2, 48000)
        return root, home_dir, src

    def test_w12_failed_build_leaves_existing_kit_untouched(self):
        with tempfile.TemporaryDirectory() as td:
            root, home_dir, src = self._kit_env(td)
            silent = root / "silent.wav"
            sf.write(str(silent), np.zeros((48000, 2), dtype=np.float32), 48000)
            with mock.patch.object(HP, "HOME", home_dir):
                kit = home_dir / "ableton_kits" / "k"
                MRU.build_64pad_kit({"audio_paths": [str(src)], "out_dir": str(kit), "bars": 4})
                before = {p.name: p.read_bytes() for p in kit.iterdir()}
                self.assertIn("kit.json", before)
                self.assertGreater(len(before), 1)
                with self.assertRaises(ValueError):
                    MRU.build_64pad_kit({"audio_paths": [str(silent)], "out_dir": str(kit)})
                after = {p.name: p.read_bytes() for p in kit.iterdir()}
                self.assertEqual(before, after)

    def test_w12_own_numbered_wav_survives_rebuild(self):
        with tempfile.TemporaryDirectory() as td:
            root, home_dir, src = self._kit_env(td)
            with mock.patch.object(HP, "HOME", home_dir):
                kit = home_dir / "ableton_kits" / "k"
                kit.mkdir()
                mine = kit / "01_kick.wav"
                sf.write(str(mine), np.zeros((480, 2), dtype=np.float32), 48000)
                data = mine.read_bytes()
                res = MRU.build_64pad_kit({"audio_paths": [str(src)], "out_dir": str(kit), "bars": 4})
                MRU.build_64pad_kit({"audio_paths": [str(src)], "out_dir": str(kit), "bars": 4})
                self.assertTrue(res["ok"])
                self.assertEqual(mine.read_bytes(), data)

    def test_w12_symlinks_at_pad_and_kit_json_names_are_not_written_through(self):
        with tempfile.TemporaryDirectory() as td:
            root, home_dir, src = self._kit_env(td)
            outside = root / "outside.bin"
            outside.write_bytes(b"precious")
            with mock.patch.object(HP, "HOME", home_dir):
                kit = home_dir / "ableton_kits" / "k"
                first = MRU.build_64pad_kit({"audio_paths": [str(src)], "out_dir": str(kit), "bars": 4})
                pad_name = first["pads"][0]["file"]
                (kit / pad_name).unlink()
                (kit / pad_name).symlink_to(outside)
                (kit / "kit.json").unlink()
                (kit / "kit.json").symlink_to(outside)
                # also plant a link where a not-yet-listed pad would land
                MRU.build_64pad_kit({"audio_paths": [str(src)], "out_dir": str(kit), "bars": 4})
                self.assertEqual(outside.read_bytes(), b"precious")
                self.assertFalse((kit / "kit.json").is_symlink())
                self.assertFalse((kit / pad_name).is_symlink())

    def test_w12_too_long_source_is_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            root, home_dir, src = self._kit_env(td)
            other = root / "other.wav"
            sf.write(str(other), np.ones((96000, 2), dtype=np.float32) * 0.2, 48000)
            with mock.patch.object(HP, "HOME", home_dir), mock.patch.object(MRU, "_MAX_SOURCE_SEC", 1.5):
                res = MRU.build_64pad_kit({"audio_paths": [str(src), str(other)], "out_dir": str(home_dir / "ableton_kits" / "k")})
                self.assertEqual(len(res["skipped"]), 1)
                self.assertIn("other.wav", res["skipped"][0])
                with self.assertRaises(ValueError):
                    MRU.build_64pad_kit({"audio_paths": [str(other)], "out_dir": str(home_dir / "ableton_kits" / "k2")})

    def test_r13_hypnoremix_kit_pads_are_cleared_by_wav_file_name(self):
        with tempfile.TemporaryDirectory() as td:
            root, home_dir, src = self._kit_env(td)
            with mock.patch.object(HP, "HOME", home_dir):
                kit = home_dir / "ableton_kits" / "k"
                kit.mkdir()
                old = kit / "01_kick_01.wav"
                sf.write(str(old), np.zeros((480, 2), dtype=np.float32), 48000)
                (kit / "kit.json").write_text(json.dumps({"pads": [{"wav_file": "01_kick_01.wav"}]}), encoding="utf-8")
                MRU.build_64pad_kit({"audio_paths": [str(src)], "out_dir": str(kit), "bars": 4})
                self.assertFalse(old.exists())

    def test_r13_a_copy_that_fails_partway_leaves_the_old_kit(self):
        import shutil as _sh
        with tempfile.TemporaryDirectory() as td:
            root, home_dir, src = self._kit_env(td)
            with mock.patch.object(HP, "HOME", home_dir):
                kit = home_dir / "ableton_kits" / "k"
                MRU.build_64pad_kit({"audio_paths": [str(src)], "out_dir": str(kit), "bars": 4})
                before = {p.name: p.read_bytes() for p in kit.iterdir()}
                real = _sh.copyfile
                calls = {"n": 0}

                def flaky(a, b, *k, **kw):
                    if Path(str(b)).parent == kit:
                        calls["n"] += 1
                        if calls["n"] == 2:
                            raise OSError(28, "No space left on device")
                    return real(a, b, *k, **kw)

                other = root / "other.wav"
                sf.write(str(other), np.ones((48000, 2), dtype=np.float32) * 0.1, 48000)
                with mock.patch("shutil.copyfile", flaky), self.assertRaises(OSError):
                    MRU.build_64pad_kit({"audio_paths": [str(other)], "out_dir": str(kit), "bars": 4, "variation": 0.9})
                after = {p.name: p.read_bytes() for p in kit.iterdir()}
                self.assertEqual(before, after)

    def test_r13_a_folder_at_a_pad_name_stops_before_anything_changes(self):
        with tempfile.TemporaryDirectory() as td:
            root, home_dir, src = self._kit_env(td)
            with mock.patch.object(HP, "HOME", home_dir):
                kit = home_dir / "ableton_kits" / "k"
                first = MRU.build_64pad_kit({"audio_paths": [str(src)], "out_dir": str(kit), "bars": 4})
                name = first["pads"][0]["file"]
                (kit / name).unlink()
                (kit / name).mkdir()
                before = sorted(p.name for p in kit.iterdir())
                with self.assertRaises(ValueError):
                    MRU.build_64pad_kit({"audio_paths": [str(src)], "out_dir": str(kit), "bars": 4})
                self.assertEqual(before, sorted(p.name for p in kit.iterdir()))

    def test_r13_unreadable_source_is_skipped_and_named(self):
        with tempfile.TemporaryDirectory() as td:
            root, home_dir, src = self._kit_env(td)
            bad = root / "voice.m4a"
            bad.write_bytes(b"not audio at all" * 64)
            with mock.patch.object(HP, "HOME", home_dir):
                res = MRU.build_64pad_kit({"audio_paths": [str(src), str(bad)], "out_dir": str(home_dir / "ableton_kits" / "k")})
                self.assertTrue(res["ok"])
                self.assertTrue(any("voice.m4a" in s for s in res["skipped"]))
                with self.assertRaises(ValueError) as cm:
                    MRU.build_64pad_kit({"audio_paths": [str(bad)], "out_dir": str(home_dir / "ableton_kits" / "k2")})
                self.assertIn("voice.m4a", str(cm.exception))

    def test_r13_default_kit_folder_linked_outside_is_refused(self):
        with tempfile.TemporaryDirectory() as td:
            root, home_dir, src = self._kit_env(td)
            elsewhere = root / "elsewhere"
            elsewhere.mkdir()
            (home_dir / "ableton_kits" / "latest_64pad").symlink_to(elsewhere)
            with mock.patch.object(HP, "HOME", home_dir):
                with self.assertRaises(ValueError):
                    MRU.build_64pad_kit({"audio_paths": [str(src)]})
            self.assertEqual(list(elsewhere.iterdir()), [])

    def test_r13_stale_temp_files_are_swept(self):
        with tempfile.TemporaryDirectory() as td:
            root, home_dir, src = self._kit_env(td)
            with mock.patch.object(HP, "HOME", home_dir):
                kit = home_dir / "ableton_kits" / "k"
                kit.mkdir()
                stale = kit / ".01_drums_clean.wav.0123abcd.tmp"
                stale.write_bytes(b"x")
                mine = kit / ".notes.tmp"
                mine.write_bytes(b"keep")
                MRU.build_64pad_kit({"audio_paths": [str(src)], "out_dir": str(kit), "bars": 4})
                self.assertFalse(stale.exists())
                self.assertTrue(mine.exists())

    def test_r14_kit_lock_link_is_not_followed_and_helper_temps_are_swept(self):
        with tempfile.TemporaryDirectory() as td:
            root, home_dir, src = self._kit_env(td)
            with mock.patch.object(HP, "HOME", home_dir):
                kit = home_dir / "ableton_kits" / "k"
                kit.mkdir()
                target = root / "created_elsewhere.lock"
                (kit / ".kit.lock").symlink_to(target)
                helper_tmp = kit / ".tmp-ab12cd34.wav"
                helper_tmp.write_bytes(b"x")
                MRU.build_64pad_kit({"audio_paths": [str(src)], "out_dir": str(kit), "bars": 4})
                self.assertFalse(target.exists())
                self.assertFalse((kit / ".kit.lock").is_symlink())
                self.assertFalse(helper_tmp.exists())

    def test_r15_no_sweep_without_the_folder_lock(self):
        with tempfile.TemporaryDirectory() as td:
            root, home_dir, src = self._kit_env(td)
            with mock.patch.object(HP, "HOME", home_dir):
                kit = home_dir / "ableton_kits" / "k"
                kit.mkdir()
                helper_tmp = kit / ".tmp-ab12cd34.wav"
                helper_tmp.write_bytes(b"x")
                with mock.patch.object(MRU, "_open_kit_lock", lambda d: None):
                    MRU.build_64pad_kit({"audio_paths": [str(src)], "out_dir": str(kit), "bars": 4})
                self.assertTrue(helper_tmp.exists())

    def test_r16_windows_kit_lock_path_locks_unlocks_and_drops_a_planted_link(self):
        """Windows has no flock and no O_NOFOLLOW: run that branch here with a stand-in msvcrt, for both writers."""
        import errno
        import importlib.util
        import sys
        import types
        spec = importlib.util.spec_from_file_location(
            "_hr_dsp_r16", Path(MRU.__file__).parent / "hypnoremix_m4l" / "hypnoremix_dsp.py")
        dsp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dsp)
        for mod, lock_cm in ((MRU, MRU._kit_lock), (dsp, dsp._kit_dir_lock)):
            calls = []
            busy = [2]

            def locking(fd, mode, n, calls=calls, busy=busy):
                if mode == "L" and busy[0]:
                    busy[0] -= 1
                    raise OSError(errno.EDEADLK, "busy")   # another process holds it: keep waiting
                calls.append((mode, n, os.lseek(fd, 0, os.SEEK_CUR)))

            fake = types.SimpleNamespace(LK_LOCK="L", LK_UNLCK="U", locking=locking)
            with tempfile.TemporaryDirectory() as td, \
                    mock.patch.dict(sys.modules, {"fcntl": None, "msvcrt": fake}):
                kit = Path(td) / "kit"
                kit.mkdir()
                target = Path(td) / "elsewhere.lock"
                (kit / ".kit.lock").symlink_to(target)
                with lock_cm(kit) as locked:
                    self.assertTrue(locked, mod.__name__)
                    self.assertFalse((kit / ".kit.lock").is_symlink())
                    self.assertTrue((kit / ".kit.lock").is_file())
                self.assertFalse(target.exists())
                self.assertEqual(calls, [("L", 1, 0), ("U", 1, 0)], mod.__name__)

            def refuse(fd, mode, n):
                raise OSError(errno.EBADF, "no")   # not contention: give up, unlocked

            fake = types.SimpleNamespace(LK_LOCK="L", LK_UNLCK="U", locking=refuse)
            with tempfile.TemporaryDirectory() as td, \
                    mock.patch.dict(sys.modules, {"fcntl": None, "msvcrt": fake}):
                with lock_cm(Path(td)) as locked:
                    self.assertFalse(locked, mod.__name__)

    def test_w12_take_preview_content_type_from_suffix(self):
        with tempfile.TemporaryDirectory() as td:
            home_dir = Path(td) / "home"
            (home_dir / "ai").mkdir(parents=True)
            flac = home_dir / "ai" / "take.flac"
            sf.write(str(flac), np.zeros((4800, 2), dtype=np.float32), 48000, format="FLAC")
            with mock.patch.object(HP, "HOME", home_dir), mock.patch.object(MCU, "_ensure_standalone", lambda *a, **k: None):
                r = MAU.handle_get("/api/m4l/arranger/audio", {"path": str(flac)})
                self.assertEqual(r[0], 200)
                self.assertEqual(r[2], "audio/flac")
                with mock.patch.object(MAU, "_MAX_PREVIEW_BYTES", 10):
                    self.assertEqual(MAU.handle_get("/api/m4l/arranger/audio", {"path": str(flac)})[0], 413)

    def test_fix3_arranger_and_chat_validate_audio_clip_paths(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home_dir = root / "home"
            ai_dir = home_dir / "ai"
            ai_dir.mkdir(parents=True)
            ai_wav = ai_dir / "stem.wav"
            outside_wav = root / "outside.wav"
            bad_txt = ai_dir / "notes.txt"
            sf.write(str(ai_wav), np.zeros((4800, 2), dtype=np.float32), 48000)
            sf.write(str(outside_wav), np.zeros((4800, 2), dtype=np.float32), 48000)
            bad_txt.write_text("hi", encoding="utf-8")

            with mock.patch.object(HP, "HOME", home_dir):
                for bad in ("/tmp/does_not_exist.wav", str(outside_wav), str(bad_txt)):
                    with self.assertRaises(ValueError):
                        MAU.create_track_in_live({"name": "Bad", "path": bad})
                ok = MAU.create_track_in_live({"name": "Good", "path": str(ai_wav)})
                self.assertTrue(ok["ok"])

                for bad_clip in ("/tmp/missing.wav", str(bad_txt)):
                    with self.assertRaises(ValueError):
                        MCU.handle_post("/api/m4l/action", {"action": "create_audio_clip", "track": "Audio", "wav_path": bad_clip, "approved_by_user": True})
                code, q = MCU.handle_post("/api/m4l/action", {"action": "create_audio_clip", "track": "Audio", "wav_path": str(outside_wav), "approved_by_user": True})
                self.assertEqual((code, q["ok"]), (200, True))

    def test_fix4_unlock_page_allows_m4l_routes_and_rejects_evil_target(self):
        for pg in ("/m4l-chat", "/m4l-chat/", "/m4l-arranger", "/m4l-arranger/", "/m4l-remixer", "/m4l-remixer/"):
            html = AC.unlock_page(pg, nonce="n1")
            self.assertIn(f"const NEXT={pg!r};", html)
        bad_html = AC.unlock_page("//evil.example/phish", nonce="n1")
        self.assertIn("const NEXT='/';", bad_html)

    def test_fix5_and_fix6_overwrite_destructive_gate_and_xss_escape(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(CH, "CONF", Path(td) / "ai.json"):
                MCU.handle_post("/api/m4l/autonomy", {"autonomy": "ask_destructive"})
                self.assertFalse(MCU.should_ask_m4l_approval("create_midi_clip", payload={"action": "create_midi_clip"}))
                self.assertTrue(MCU.is_destructive_action("create_midi_clip", payload={"overwrite": True}))
                self.assertTrue(MCU.should_ask_m4l_approval("create_midi_clip", payload={"action": "create_midi_clip", "overwrite": True}))

        html = MCU.render_m4l_chat_html("tok-xss", nonce="n-xss")
        self.assertIn("act === 'set_track_arm') return esc(trk)", html)
        self.assertIn("a.overwrite", html)

        if shutil.which("node"):
            for js_src in (MCD.render_js(8791), MRD.render_js(8791)):
                harness = r"""
const fs = require('fs');
const vm = require('vm');
let deleteClipCalls = 0;
let createSceneCalls = 0;
const tracks = [
  { name: 'Kit', can_be_armed: 1, is_foldable: 0, arm: 0, mute: 0, solo: 0, vol: 0.85, pan: 0, sends: [], devices: [],
    slots: [{ has_clip: 1, clip: { name: 'Existing', length: 4, notes: [] } }] }
];
const scenes = [{ name: 'S1' }];
function LiveAPI(path) {
  this.unquotedpath = path;
  this.id = '1';
  this.getcount = function (prop) {
    if (path === 'live_set' && prop === 'tracks') return tracks.length;
    if (path === 'live_set' && prop === 'scenes') return scenes.length;
    const m = path.match(/^live_set tracks (\d+)$/);
    if (m && prop === 'clip_slots') return tracks[parseInt(m[1], 10)].slots.length;
    return 0;
  };
  this.get = function (prop) {
    const tm = path.match(/^live_set tracks (\d+)$/);
    if (tm) return tracks[parseInt(tm[1], 10)][prop] || 0;
    const csm = path.match(/^live_set tracks (\d+) clip_slots (\d+)$/);
    if (csm) return tracks[parseInt(csm[1], 10)].slots[parseInt(csm[2], 10)][prop] || 0;
    return 0;
  };
  this.set = function (prop, val) {
    const clm = path.match(/^live_set tracks (\d+) clip_slots (\d+) clip$/);
    if (clm) tracks[parseInt(clm[1], 10)].slots[parseInt(clm[2], 10)].clip[prop] = val;
  };
  this.call = function (fn) {
    const args = Array.prototype.slice.call(arguments, 1);
    if (path === 'live_set' && fn === 'create_scene') {
      createSceneCalls++;
      scenes.push({ name: 'Scene' });
      tracks.forEach((t) => t.slots.push({ has_clip: 0, clip: null }));
      return;
    }
    const csm = path.match(/^live_set tracks (\d+) clip_slots (\d+)$/);
    if (csm && fn === 'delete_clip') {
      deleteClipCalls++;
      const s = tracks[parseInt(csm[1], 10)].slots[parseInt(csm[2], 10)];
      s.has_clip = 0; s.clip = null;
      return;
    }
    if (csm && fn === 'create_clip') {
      const s = tracks[parseInt(csm[1], 10)].slots[parseInt(csm[2], 10)];
      s.has_clip = 1; s.clip = { name: '', length: args[0], notes: [] };
      return;
    }
    const clm = path.match(/^live_set tracks (\d+) clip_slots (\d+) clip$/);
    if (clm && fn === 'add_new_notes') {
      tracks[parseInt(clm[1], 10)].slots[parseInt(clm[2], 10)].clip.notes = args[0].notes;
    }
  };
}
const sb = {
  jsarguments: ['dev.js'], LiveAPI,
  Task: function () { this.repeat = function () {}; this.cancel = function () {}; },
  XMLHttpRequest: function () { this.open = function () {}; this.setRequestHeader = function () {}; this.send = function () {}; },
  outlet: function () {}, max: { launchbrowser: function () {} },
  mgraphics: { init: function () {}, redraw: function () {}, set_font_size: function () {}, text_measure: function () { return [10,10]; }, select_font_face: function () {}, set_source_rgba: function () {}, move_to: function () {}, show_text: function () {}, rectangle: function () {}, rectangle_rounded: function () {}, fill: function () {}, set_line_width: function () {}, stroke: function () {}, arc: function () {} }
};
vm.createContext(sb);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sb);
sb.bang();
// Slot 0 is occupied and explicit slot_index=0 without overwrite must NOT delete_clip; must create_scene(-1)
sb.execCmd({ id: 1, action: 'create_midi_clip', track: 'Kit', slot_index: 0, length_beats: 8, notes: [{ pitch: 36, start_time: 0, duration: 0.5, velocity: 100, mute: 0 }] });
if (deleteClipCalls !== 0) throw new Error('Silently deleted occupied clip!');
if (createSceneCalls !== 1) throw new Error('Expected create_scene(-1) when slots occupied, got ' + createSceneCalls);
if (tracks[0].slots[0].clip.name !== 'Existing') throw new Error('Original slot 0 clip was altered!');
if (!tracks[0].slots[1].has_clip) throw new Error('New clip was not created in newly appended scene slot!');
// Explicit overwrite: true is permitted to replace slot 0
sb.execCmd({ id: 2, action: 'create_midi_clip', track: 'Kit', slot_index: 0, overwrite: true, clip_name: 'Replaced', length_beats: 4, notes: [] });
if (deleteClipCalls !== 1 || tracks[0].slots[0].clip.name !== 'Replaced') throw new Error('Explicit overwrite:true failed');
console.log('OK');
"""
                with tempfile.TemporaryDirectory() as td2:
                    jf = Path(td2) / "dev.js"
                    rf = Path(td2) / "run.js"
                    jf.write_text(js_src, encoding="utf-8")
                    rf.write_text(harness, encoding="utf-8")
                    r = subprocess.run(["node", str(rf), str(jf)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_timeouts.scaled(15))
                    self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
                    self.assertEqual(r.stdout.strip(), "OK")


class FirstLoudFrame(unittest.TestCase):
    """The 64-pad kit's leading-silence trim reads block by block and finds the same frame as a whole-file scan."""

    def test_same_frame_as_the_whole_scan(self):
        import numpy as np
        from hypnomix.app import m4l_remixer_ui as RU
        th = 10.0 ** (-55.0 / 20.0)
        rng = np.random.default_rng(3)
        for start in (0, 5, (1 << 16) - 1, 1 << 16, (1 << 16) + 7, 200_000):
            y = np.zeros((250_000, 2), np.float32)
            y[start:, 1] = rng.normal(0, 0.1, 250_000 - start).astype(np.float32)
            y[start, 1] = 0.5
            nz = np.where(np.max(np.abs(y), axis=1) > th)[0]
            self.assertEqual(RU._first_loud(y, th, block=1 << 16), int(nz[0]), start)
        self.assertEqual(RU._first_loud(np.zeros((1000, 2), np.float32), th), -1)     # all silent: nothing trimmed


if __name__ == "__main__":
    unittest.main()
