"""Regression tests for the AI Arranger and Snapshot A-B Max for Live devices (simulated Live in Node)."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import m4l_ab_device as MAB
from hypnomix.app import m4l_arranger_device as MAD
from hypnomix.app import m4l_arranger_ui as MAU
from hypnomix.app import m4l_chat_ui as MCU
from hypnomix.core import paths as HP
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

# A tiny simulated Live Set shared by the Snapshot A-B harnesses. Expects globals `tracks`, `returns`, `master`:
# {name, vol, pan, mute, solo, sends: [..], devices: [{id?, params: [{value, is_enabled?}]}]}.
# Every object gets a stable id that follows the object (not its position), like real Live.
AB_WORLD_JS = r"""
let nextId = 100;
const registry = {};
function idFor(obj, key) {
  if (key === 'self' && obj.id !== undefined) { registry[obj.id] = { obj, key }; return String(obj.id); }
  obj._ids = obj._ids || {};
  if (!obj._ids[key]) { obj._ids[key] = String(nextId++); registry[obj._ids[key]] = { obj, key }; }
  return obj._ids[key];
}
function trackOf(path) {
  let m = path.match(/^live_set tracks (\d+)/);
  if (m) return tracks[parseInt(m[1], 10)];
  m = path.match(/^live_set return_tracks (\d+)/);
  if (m) return returns[parseInt(m[1], 10)];
  if (path.indexOf('live_set master_track') === 0) return master;
  return null;
}
function alive(obj) { return tracks.indexOf(obj) >= 0 || returns.indexOf(obj) >= 0 || obj === master; }
function parsePath(path) {
  if (path === 'this_device') return { obj: { id: '9999' }, key: 'self' };
  if (path === 'live_set') return { obj: songObj, key: 'song' };
  const idm = path.match(/^id (\d+)$/);
  if (idm) {
    const r = registry[idm[1]];
    if (!r) return null;
    const owner = r.owner || r.obj;
    return (r.obj === songObj || alive(r.obj)) ? r : null;
  }
  const tr = trackOf(path);
  if (!tr) return null;
  let m = path.match(/ devices (\d+) parameters (\d+)$/);
  if (m) return { obj: tr, key: 'dev' + m[1] + 'p' + m[2] };
  m = path.match(/ devices (\d+)$/);
  if (m) return { obj: tr, key: 'dev' + m[1] };
  m = path.match(/ mixer_device sends (\d+)$/);
  if (m) return { obj: tr, key: 'send' + m[1] };
  if (/ mixer_device volume$/.test(path)) return { obj: tr, key: 'vol' };
  if (/ mixer_device panning$/.test(path)) return { obj: tr, key: 'pan' };
  if (/ mixer_device$/.test(path)) return { obj: tr, key: 'mixer' };
  return { obj: tr, key: 'self' };
}
const songObj = { id: '1' };
let apiObjectsMade = 0;
function LiveAPI(path) {
  apiObjectsMade++;
  const self = this;
  this.goto = function (p) { self.path = p; resolve(); };
  function resolve() {
    const r = parsePath(self.path);
    self.target = r;
    self.id = r ? (r.key === 'song' ? '1' : idFor(r.obj, r.key)) : '0';
    if (r && r.key !== 'song' && r.key !== 'self') {
      // make sure the registry knows this object under its own key
      registry[self.id] = r;
    }
  }
  this.path = path;
  resolve();
  this.unquotedpath = path;
  this.getcount = function (prop) {
    const r = this.target;
    if (!r) return 0;
    if (r.key === 'song') return prop === 'tracks' ? tracks.length : (prop === 'return_tracks' ? returns.length : 0);
    if (r.key === 'self') {
      if (prop === 'devices') return r.obj.devices.length;
      return 0;
    }
    if (r.key === 'mixer' && prop === 'sends') return (r.obj.sends || []).length;
    const dm = r.key.match(/^dev(\d+)$/);
    if (dm && prop === 'parameters') return r.obj.devices[parseInt(dm[1], 10)].params.length;
    return 0;
  };
  this.get = function (prop) {
    const r = this.target;
    if (!r) return 0;
    const o = r.obj;
    let m = r.key.match(/^dev(\d+)p(\d+)$/);
    if (m) { const pr = o.devices[parseInt(m[1], 10)].params[parseInt(m[2], 10)]; return pr[prop] !== undefined ? pr[prop] : 0; }
    m = r.key.match(/^send(\d+)$/);
    if (m) return prop === 'value' ? o.sends[parseInt(m[1], 10)] : 0;
    if (r.key === 'vol') return prop === 'value' ? o.vol : 0;
    if (r.key === 'pan') return prop === 'value' ? o.pan : 0;
    if (r.key === 'self' || r.key === 'song') return o[prop] !== undefined ? o[prop] : 0;
    if (/^dev\d+$/.test(r.key)) return prop === 'name' ? 'Device' : 0;
    return 0;
  };
  this.set = function (prop, val) {
    const r = this.target;
    if (!r) return;
    const o = r.obj;
    let m = r.key.match(/^dev(\d+)p(\d+)$/);
    if (m && prop === 'value') { o.devices[parseInt(m[1], 10)].params[parseInt(m[2], 10)].value = val; return; }
    m = r.key.match(/^send(\d+)$/);
    if (m && prop === 'value') { o.sends[parseInt(m[1], 10)] = val; return; }
    if (r.key === 'vol' && prop === 'value') { o.vol = val; return; }
    if (r.key === 'pan' && prop === 'value') { o.pan = val; return; }
    if (r.key === 'self') o[prop] = val;
  };
}
"""

AB_SANDBOX_JS = r"""
const fs = require('fs');
const vm = require('vm');
const outlets = [];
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
function flashText() { return vm.runInContext('st.flash', sb); }
"""


def _mk_tracks_js():
    return r"""
function mkTrack(name, vol) {
  return { name: name, vol: vol, pan: 0.0, mute: 0, solo: 0, sends: [0.1, 0.2],
           devices: [{ params: [{ value: 1 }, { value: 0.5, is_enabled: 1 }, { value: 0.3, is_enabled: 1 }] }] };
}
const tracks = [mkTrack('Drums', 0.8), mkTrack('Bass', 0.7), mkTrack('Keys', 0.6)];
const returns = [];
const master = { name: 'Master', vol: 0.85, pan: 0, mute: 0, solo: 0, sends: [], devices: [] };
"""


def _run_node(body, script_src_name, js_src):
    with tempfile.TemporaryDirectory() as td:
        jf = Path(td) / script_src_name
        rf = Path(td) / "run.js"
        jf.write_text(js_src, encoding="utf-8")
        rf.write_text(body, encoding="utf-8")
        return subprocess.run(
            ["node", str(rf), str(jf)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_timeouts.scaled(30)
        )


@unittest.skipUnless(shutil.which("node"), "Node.js needed to run the device scripts")
class SnapshotABFixTests(unittest.TestCase):
    def run_ab(self, scenario):
        body = _mk_tracks_js() + AB_WORLD_JS + AB_SANDBOX_JS + scenario
        r = _run_node(body, "ab.js", MAB.render_js())
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "OK")

    def test_autowatch_off_and_no_unmeasured_claims(self):
        js = MAB.render_js()
        self.assertRegex(js, r"autowatch\s*=\s*0\s*;")
        self.assertNotIn("autowatch = 1", js)
        self.assertNotIn("30 ms", MAB.__doc__)
        self.assertIn("last until this Live set is closed", js)

    def test_dial_is_driven_and_routed_in_the_patch(self):
        patch = {"patcher": {"boxes": [], "lines": []}}
        MAB.build_patch(patch)
        boxes = {b["box"]["id"]: b["box"] for b in patch["patcher"]["boxes"]}
        self.assertEqual(boxes["obj-45"]["text"], "route trim_amp dial")
        self.assertEqual(boxes["obj-45"]["numoutlets"], 3)
        lines = [(l["patchline"]["source"], l["patchline"]["destination"]) for l in patch["patcher"]["lines"]]
        self.assertIn((["obj-45", 1], ["obj-50", 0]), lines)

    def test_recall_sends_trim_to_the_dial(self):
        self.run_ab(r"""
sb.captureSlot('A');
sb.trim_db(-4.0);          // slot A trim -4 dB (dial moved by hand)
sb.captureSlot('B');
sb.trim_db(2.5);           // slot B trim +2.5 dB
outlets.length = 0;
sb.recallSlot('A');
const dialMsgs = outlets.filter((o) => o[1] === 'dial');
if (dialMsgs.length !== 1 || Math.abs(dialMsgs[0][2] - (-4.0)) > 1e-9) throw new Error('dial not driven: ' + JSON.stringify(outlets));
console.log('OK');
""")

    def test_recall_restores_a_moved_fader(self):
        self.run_ab(r"""
sb.captureSlot('A');
tracks[0].vol = 0.2;
tracks[1].mute = 1;
tracks[2].devices[0].params[2].value = 0.9;
sb.recallSlot('A');
if (Math.abs(tracks[0].vol - 0.8) > 1e-9) throw new Error('fader not restored: ' + tracks[0].vol);
if (tracks[1].mute !== 0) throw new Error('mute not restored');
if (Math.abs(tracks[2].devices[0].params[2].value - 0.3) > 1e-9) throw new Error('param not restored');
if (flashText().indexOf('Recalled A: 3 changes') !== 0) throw new Error('message: ' + flashText());
// second recall changes nothing
sb.recallSlot('A');
if (flashText().indexOf('Recalled A: 0 changes') !== 0) throw new Error('message2: ' + flashText());
console.log('OK');
""")

    def test_recall_follows_track_ids_when_a_track_is_inserted_or_deleted(self):
        self.run_ab(r"""
sb.captureSlot('A');
const drums = tracks[0], bass = tracks[1], keys = tracks[2];
// user inserts a new track at the top, then changes every fader
tracks.unshift(mkTrack('New', 0.5));
drums.vol = 0.1; bass.vol = 0.1; keys.vol = 0.1; tracks[0].vol = 0.33;
sb.recallSlot('A');
if (Math.abs(drums.vol - 0.8) > 1e-9 || Math.abs(bass.vol - 0.7) > 1e-9 || Math.abs(keys.vol - 0.6) > 1e-9) {
  throw new Error('values landed on the wrong tracks: ' + [drums.vol, bass.vol, keys.vol]);
}
if (Math.abs(tracks[0].vol - 0.33) > 1e-9) throw new Error('the new track must be left alone');
if (flashText().indexOf('0 skipped') >= 0 || flashText().indexOf('skipped') >= 0) throw new Error('nothing should be skipped: ' + flashText());

// a track vanishes, another is renamed
tracks.splice(tracks.indexOf(bass), 1);
keys.name = 'Keys 2';
keys.vol = 0.1;
drums.vol = 0.4;
sb.recallSlot('A');
if (Math.abs(drums.vol - 0.8) > 1e-9) throw new Error('drums not restored');
if (Math.abs(keys.vol - 0.1) > 1e-9) throw new Error('renamed track must be skipped');
if (flashText().indexOf('2 skipped (tracks moved or deleted)') < 0) throw new Error('skip message: ' + flashText());
console.log('OK');
""")

    def test_empty_slot_never_captures_silently(self):
        self.run_ab(r"""
sb.captureSlot('A');
tracks[0].vol = 0.33;
sb.flip_ab();   // A is active -> wants B, which is empty
if (flashText() !== 'Slot B is empty: press Store B first') throw new Error(flashText());
if (vm.runInContext('st.snapshots.B', sb) !== null) throw new Error('B was captured silently');
if (vm.runInContext('st.activeSlot', sb) !== 'A') throw new Error('active slot changed');
sb.recallSlot('C');
if (flashText() !== 'Slot C is empty: press Store C first') throw new Error(flashText());
if (vm.runInContext('st.snapshots.C', sb) !== null) throw new Error('C was captured silently');
console.log('OK');
""")

    def test_capture_reuses_live_api_objects(self):
        self.run_ab(r"""
const before = apiObjectsMade;
sb.captureSlot('A');
const made = apiObjectsMade - before;
if (made > 6) throw new Error('capture built ' + made + ' LiveAPI objects');
console.log('OK');
""")


ARR_WORLD_JS = r"""
let nextId = 10;
const trackList = [];   // {id, name, clips: [], kind}
function addTrack(name) { const t = { id: String(nextId++), name: name, clips: [], is_foldable: 0 }; trackList.push(t); return t; }
const byIdMap = () => { const m = {}; trackList.forEach((t) => { m[t.id] = t; }); return m; };
const acks = [];
const requests = [];
const songState = { tempo: 120, is_playing: 0, loop: 0, loop_start: 0, loop_length: 16, signature_numerator: 4, signature_denominator: 4, song_length: 0, current_song_time: 0 };
function resolveTrack(path) {
  let m = path.match(/^live_set tracks (\d+)/);
  if (m) return trackList[parseInt(m[1], 10)] || null;
  m = path.match(/^id (\d+)$/);
  if (m) return byIdMap()[m[1]] || null;
  return null;
}
function LiveAPI(path) {
  const self = this;
  this.path = path;
  this.unquotedpath = path;
  function resolve() {
    if (self.path === 'live_set') { self.kind = 'song'; self.id = '1'; return; }
    if (self.path === 'live_app') { self.kind = 'app'; self.id = '2'; return; }
    if (self.path === 'live_set view') { self.kind = 'view'; self.id = '3'; return; }
    const t = resolveTrack(self.path);
    if (t && !/ mixer_device| clip_slots| devices/.test(self.path)) { self.kind = 'track'; self.t = t; self.id = t.id; return; }
    const mix = self.path.match(/^live_set tracks (\d+) mixer_device (volume|panning)$/);
    if (mix && trackList[parseInt(mix[1], 10)]) { self.kind = mix[2]; self.t = trackList[parseInt(mix[1], 10)]; self.id = '5' + self.t.id; return; }
    self.kind = 'none'; self.id = '0';
  }
  resolve();
  this.goto = function (p) { self.path = p; resolve(); };
  this.getcount = function (prop) {
    if (this.kind === 'song' && prop === 'tracks') return trackList.length;
    return 0;
  };
  this.get = function (prop) {
    if (this.kind === 'song') {
      if (prop === 'tracks') { const o = []; trackList.forEach((t) => { o.push('id'); o.push(parseInt(t.id, 10)); }); return o; }
      return songState[prop] !== undefined ? songState[prop] : 0;
    }
    if (this.kind === 'track') {
      if (prop === 'name') return this.t.name;
      if (prop === 'arrangement_clips') { const o = []; this.t.clips.forEach((c) => { o.push('id'); o.push(c); }); return o; }
      return this.t[prop] !== undefined ? this.t[prop] : 0;
    }
    if (this.kind === 'volume') return this.t.vol !== undefined ? this.t.vol : 0.5;
    if (this.kind === 'panning') return 0;
    return 0;
  };
  this.set = function (prop, val) {
    if (this.kind === 'track' && prop === 'name') this.t.name = val;
    if (this.kind === 'song') songState[prop] = val;
  };
  this.call = function (fn) {
    const args = Array.prototype.slice.call(arguments, 1);
    if (this.kind === 'app' && fn === 'get_major_version') return 12;
    if (this.kind === 'app' && fn === 'get_minor_version') return 1;
    if (this.kind === 'song' && fn === 'create_audio_track') { addTrack('Audio'); return; }
    if (this.kind === 'track' && fn === 'create_audio_clip') {
      if (globalThis.failClip) throw new Error('boom');
      if (globalThis.silentClipFailure) return;
      this.t.clips.push(1000 + this.t.clips.length);
      this.t.lastClip = args[0];
      return;
    }
  };
}
function XMLHttpRequest() {
  this.open = function (m, u) { this.method = m; this.url = u; };
  this.setRequestHeader = function () {};
  this.abort = function () {};
  this.send = function (body) {
    requests.push({ method: this.method, url: this.url, body: body ? JSON.parse(body) : null });
    if (this.url.indexOf('/api/m4l/ack') >= 0) acks.push(JSON.parse(body));
    this.readyState = 4; this.status = 200;
    this.responseText = JSON.stringify(globalThis.serverReply ? globalThis.serverReply(this.url) : { ok: true });
    if (this.onreadystatechange) this.onreadystatechange();
  };
}
const fs = require('fs');
const vm = require('vm');
const sb = {
  jsarguments: ['hypnomix_ai_arranger.js'],
  LiveAPI,
  Task: function () { this.repeat = function () {}; this.cancel = function () {}; this.interval = 0; },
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
"""


@unittest.skipUnless(shutil.which("node"), "Node.js needed to run the device scripts")
class ArrangerFixTests(unittest.TestCase):
    def run_arr(self, scenario):
        r = _run_node(ARR_WORLD_JS + scenario, "arr.js", MAD.render_js(8791))
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "OK")

    def test_new_track_clip_goes_on_the_created_track_not_a_same_named_one(self):
        self.run_arr(r"""
const mine = addTrack('Bass');
mine.clips.push(77);       // the user's own audio
sb.bang();
requests.length = 0;
sb.execCmd({ id: 5, action: 'create_audio_clip', new_track: true, track: 'Bass', name: 'Bass', wav_path: '/x/bass.wav', position_beats: 8 });
if (mine.clips.length !== 1) throw new Error('clip landed on the user track');
if (trackList.length !== 2) throw new Error('no new track');
const made = trackList[1];
if (made.name !== 'Bass' || made.clips.length !== 1 || made.lastClip !== '/x/bass.wav') throw new Error('clip not on new track');
const ack = acks[acks.length - 1];
if (!ack.ok || ack.detail.indexOf('Placed audio clip') !== 0) throw new Error(JSON.stringify(ack));
console.log('OK');
""")

    def test_placed_is_only_claimed_when_the_clip_really_exists(self):
        self.run_arr(r"""
sb.bang();
globalThis.silentClipFailure = true;
sb.execCmd({ id: 1, action: 'create_audio_clip', new_track: true, track: 'X', name: 'X', wav_path: '/x/a.wav', position_beats: 0 });
let ack = acks[acks.length - 1];
if (ack.detail.indexOf('Placed') >= 0) throw new Error('claimed placed: ' + ack.detail);
globalThis.silentClipFailure = false; globalThis.failClip = true;
sb.execCmd({ id: 2, action: 'create_audio_clip', new_track: true, track: 'Y', name: 'Y', wav_path: '/x/b.wav', position_beats: 0 });
ack = acks[acks.length - 1];
if (ack.detail.indexOf('Placed') >= 0) throw new Error('claimed placed after error: ' + ack.detail);
console.log('OK');
""")

    def test_server_restart_resets_seq_and_first_command_runs(self):
        self.run_arr(r"""
sb.bang();
let seqNow = 50;
let cmds = [];
globalThis.serverReply = function (url) {
  if (url.indexOf('/api/m4l/poll') >= 0) {
    const since = parseInt(url.match(/since=(-?\d+)/)[1], 10);
    return { seq: seqNow, cmds: cmds.filter((c) => c.id > since), connected: true };
  }
  return { ok: true };
};
sb.tick();                       // first poll learns seq 50
if (vm.runInContext('st.seq', sb) !== 50) throw new Error('seq not learned');
// the app restarts: numbering starts again and a command arrives straight away
seqNow = 1; cmds = [{ id: 1, action: 'set_loop_range', loop_start: 4, loop_length: 8 }];
sb.tick();                       // sees the lower seq and resets
sb.tick();                       // picks up command 1
if (songState.loop_start !== 4 || songState.loop_length !== 8) throw new Error('first command after restart skipped');
console.log('OK');
""")

    def test_context_body_is_marked_arranger_with_real_volume(self):
        self.run_arr(r"""
const t = addTrack('Pad'); t.vol = 0.42;
addTrack('NoMix');
sb.bang();
const posts = requests.filter((r) => r.method === 'POST' && r.url.indexOf('/api/m4l/context') >= 0);
if (!posts.length) throw new Error('no context posted');
const body = posts[0].body;
if (body.source !== 'arranger') throw new Error('source missing');
if (Math.abs(body.tracks[0].volume - 0.42) > 1e-4) throw new Error('volume not read: ' + body.tracks[0].volume);
console.log('OK');
""")

    def test_song_time_alone_does_not_trigger_a_full_post(self):
        self.run_arr(r"""
addTrack('A');
sb.bang();
const count = () => requests.filter((r) => r.method === 'POST' && r.url.indexOf('/api/m4l/context') >= 0).length;
const n0 = count();
songState.is_playing = 1;
sb.syncLiveSet(false);           // is_playing really changed: one post
const n1 = count();
if (n1 !== n0 + 1) throw new Error('state change not sent');
songState.current_song_time = 12.5;
sb.syncLiveSet(false);
songState.current_song_time = 40.25;
sb.syncLiveSet(false);
if (count() !== n1) throw new Error('playhead movement caused a re-post');
console.log('OK');
""")

    def test_status_strip_shows_real_state(self):
        js = MAD.render_js(8791)
        self.assertNotIn("Live 12", js)
        self.assertNotIn("ACE-Step 1.5 & Lyria 4 ready", js)
        self.run_arr(r"""
sb.bang();
const v = vm.runInContext('st.liveVersion', sb);
if (v !== '12.1') throw new Error('live version: ' + v);
console.log('OK');
""")


class ArrangerServerTests(unittest.TestCase):
    def setUp(self):
        MCU.reset_state()

    def tearDown(self):
        MCU.reset_state()

    def test_create_track_queues_one_new_track_clip_command(self):
        MCU.handle_post("/api/m4l/context", {"tempo": 120.0, "tracks": [], "audio_clips": []})
        with tempfile.TemporaryDirectory() as td:
            home_dir = Path(td)
            wav = home_dir / "ai" / "bass.wav"
            wav.parent.mkdir(parents=True, exist_ok=True)
            sf.write(str(wav), np.zeros((4800, 2), dtype=np.float32), 48000)
            with mock.patch.object(HP, "HOME", home_dir):
                res = MAU.create_track_in_live({"name": "Bass", "path": str(wav), "position_s": 2.0})
        self.assertTrue(res["ok"])
        code, p = MCU.handle_get("/api/m4l/poll", {"since": "0", "role": "arranger"})
        self.assertEqual([c["action"] for c in p["cmds"]], ["create_audio_clip"])
        self.assertTrue(p["cmds"][0]["new_track"])

    def test_device_posts_context_marked_as_arranger(self):
        js = MAD.render_js(8791)
        self.assertRegex(js, r'source:\s*"arranger"')
        self.assertNotIn("volume: 0.85", js)
        self.assertNotRegex(re.sub(r"//.*", "", js), r"\blet\b|\bconst\b|=>")


class DevicePagesHiddenTest(unittest.TestCase):
    def test_hidden_always_wins_on_every_device_page(self):
        # The Arranger's Gemini key box was "hidden" with an inline display:flex, so it always showed: every device
        # page carries a rule that makes the hidden attribute win over any display setting.
        from hypnomix.app import m4l_arranger_ui as A, m4l_chat_ui as C, m4l_remixer_ui as R
        for name, html in (("arranger", A.render_m4l_arranger_html("t", nonce="n")),
                           ("chat", C.render_m4l_chat_html("t", nonce="n")),
                           ("remixer", R.render_m4l_remixer_html("t", nonce="n"))):
            with self.subTest(page=name):
                self.assertRegex(html, r"\[hidden\]\s*\{\s*display:\s*none\s*!important")


if __name__ == "__main__":
    unittest.main()
