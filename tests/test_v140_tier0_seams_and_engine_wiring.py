"""Comprehensive v1.4.0 Tier-0 seams, WKWebView, hardware, mixing, export, collect-all & packaging tests."""
from __future__ import annotations

import gzip
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw as DW
from hypnomix.app import daw_audio as DA
from hypnomix.app import push3_midi as P3
from hypnomix.project import als2ardour as A2A
from hypnomix.project import collect_all as CA
from hypnomix.project import export_project as EP
from hypnomix.project import import_project as IP
from hypnomix.store import install as SI
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

REPO = Path(__file__).resolve().parent.parent
DAW_DIR = REPO / "hypnomix" / "app" / "daw"
JS_DIR = DAW_DIR / "js"


def _run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    proc = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_timeouts.scaled(25),
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"node exited {proc.returncode}:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _tone(path: Path, seconds: float = 1.0, sr: int = 48000, freq: float = 220.0) -> Path:
    t = np.arange(int(seconds * sr)) / sr
    y = 0.25 * np.sin(2.0 * np.pi * freq * t)
    sf.write(str(path), np.stack([y, y], axis=1), sr)
    return path


class TestArea1TimeOps(unittest.TestCase):
    def test_insert_delete_arg_keys_marquee_and_ripple(self) -> None:
        js = f"""
const fs = require('fs');
const path = require('path');
const calls = [];
const listeners = {{}};
global.window = global;
global.document = {{ addEventListener() {{}}, body: {{ append() {{}} }}, querySelector() {{ return null; }}, querySelectorAll() {{ return []; }} }};
global.HX = {{
  S: {{
    session: {{
      tempo: 120, sampleRate: 48000, sig: [4, 4],
      loop: {{ on: true, start: 4, end: 8 }},
      locators: [{{ id: 'l1', name: 'Chorus', beat: 6 }}],
      tracks: [{{
        id: 't1', name: 'Vox', kind: 'audio', real: true,
        clips: [
          {{ id: 'c1', name: 'A', start: 0, len: 2, real: true }},
          {{ id: 'c2', name: 'B', start: 4, len: 2, real: true }},
        ],
      }}],
      returns: [], master: {{ id: 'm', isMaster: true, clips: [] }},
    }},
    ui: {{ timeSel: {{ start: 2, end: 4 }}, trackId: 't1', clipId: 'c1' }},
  }},
  $: () => null,
  h: (t, a, ...k) => ({{ tag: t, attrs: a || {{}}, children: k, classList: {{ add(){{}}, remove(){{}}, toggle(){{}} }}, append(){{}}, addEventListener(){{}}, remove(){{}} }}),
  on(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
  emit(ev, d) {{ (listeners[ev] || []).forEach((fn) => fn(d)); }},
  allTracks: () => HX.S.session.tracks,
  track: (id) => HX.S.session.tracks.find((x) => x.id === id) || null,
  selectedClip: () => HX.S.session.tracks[0].clips[0],
  beatsToSec: (b) => b * 0.5,
  secToBeats: (s) => s * 2,
  editBlocked: () => '',
  toast() {{}},
  log() {{}},
  loadFromEngine: async () => {{}},
  commit: async (label, ops) => {{
    for (const op of ops) {{
      const hd = HX.opHandlers && HX.opHandlers[op.param];
      if (hd && hd.apply) hd.apply(op, op.after);
      if (hd && hd.send) await hd.send(op, op.after);
    }}
  }},
  mcp: {{
    connected: true,
    tools: ['session_insert_time', 'session_delete_time'],
    has: (n) => ['session_insert_time', 'session_delete_time'].includes(n),
    call: async (tool, args) => {{ calls.push({{ tool, args }}); return {{ ok: true }}; }},
  }},
}};
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'time_ops.js'))}, 'utf8'));
(async () => {{
  const r = HX.timeOps.getRange();
  await HX.timeOps.insertSilence();
  await HX.timeOps.deleteTime();
  // Ripple edit mode offline test
  HX.mcp.connected = false;
  HX.timeOps.setRippleMode(true);
  const rippleOn = HX.timeOps.rippleMode;
  const moved = HX.timeOps.rippleShiftAfter(2, 2);
  console.log(JSON.stringify({{
    range: r,
    calls,
    rippleOn,
    moved,
    clipBStart: HX.S.session.tracks[0].clips[1].start,
    locBeat: HX.S.session.locators[0].beat,
  }}));
}})();
"""
        res = _run_node(js)
        self.assertEqual(res["range"]["source"], "marquee")
        self.assertEqual(res["range"]["start"], 2)
        self.assertEqual(res["range"]["end"], 4)
        ins = next(c for c in res["calls"] if c["tool"] == "session_insert_time")
        self.assertIn("at_sample", ins["args"])
        self.assertIn("length_samples", ins["args"])
        self.assertNotIn("start_samples", ins["args"])
        self.assertEqual(ins["args"]["at_sample"], 48000)
        self.assertEqual(ins["args"]["length_samples"], 48000)
        dele = next(c for c in res["calls"] if c["tool"] == "session_delete_time")
        self.assertIn("start_sample", dele["args"])
        self.assertIn("end_sample", dele["args"])
        self.assertNotIn("start_samples", dele["args"])
        self.assertEqual(dele["args"]["start_sample"], 48000)
        self.assertEqual(dele["args"]["end_sample"], 96000)
        self.assertTrue(res["rippleOn"])
        self.assertEqual(res["clipBStart"], 6)
        self.assertEqual(res["locBeat"], 8)


class TestArea2StoreAndUndo(unittest.TestCase):
    def test_track_delay_ms_follow_action_vol_alias_pan_xfade_and_commit_undoable(self) -> None:
        js = f"""
const fs = require('fs');
const calls = [];
const listeners = {{}};
global.window = global;
global.location = {{ protocol: 'http:', port: '8000' }};
global.performance = {{ now: () => Date.now() }};
global.localStorage = {{ getItem: () => null, setItem() {{}} }};
global.document = {{ addEventListener() {{}} }};
global.HX = {{
  on(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
  emit(ev, d) {{ (listeners[ev] || []).forEach((fn) => fn(d)); }},
  log() {{}}, toast() {{}},
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  dbToGain: (db) => Math.pow(10, db / 20),
}};
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'mcp.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'mock.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'store.js'))}, 'utf8'));
(async () => {{
  HX.mcp.connected = true;
  HX.mcp.tools = [
    'track_set_delay', 'track_set_fader_db', 'track_set_pan_mode',
    'track_set_pan_width', 'track_set_crossfade_assign', 'session_set_crossfader',
  ];
  HX.mcp.has = (n) => HX.mcp.tools.includes(n);
  HX.mcp.call = async (tool, args) => {{ calls.push({{ tool, args }}); return {{ ok: true }}; }};
  HX.S.session = {{
    name: 'Test', tempo: 120, sig: [4, 4], sampleRate: 48000, crossfader: 0, crossfaderCurve: 'constant_power',
    tracks: [{{
      id: 't1', name: 'Drums', kind: 'audio', real: true, faderDb: 0, pan: 0, panMode: 'stereo', panL: -1, panR: 1, panWidth: 1,
      mute: false, solo: false, arm: false, delayMs: 0, crossfadeAssign: null,
      clips: [], sends: [], devices: [], meter: {{ l: -60, r: -60, pk: -60 }},
      cueSlots: [{{
        slot: 0, name: 'Loop', empty: false,
        followAction: 'jump', followAction2: 'stop', followProbability: 30,
        jumpTargets: [2, 3], jumpTargets2: [0],
      }}],
    }}],
    returns: [],
    master: {{ id: 'master', name: 'Master', isMaster: true, faderDb: 0, pan: 0, clips: [], sends: [], devices: [] }},
  }};
  HX.cues = {{
    slot: (tid, idx) => (tid === 't1' && idx === 0 ? {{
      slot: 0, name: 'Loop', empty: false,
      followAction: 'jump', followAction2: 'stop', followProbability: 30,
      jumpTargets: [2, 3], jumpTargets2: [0],
    }} : null),
  }};
  await HX.edit({{ trackId: 't1', param: 'trackDelay' }}, 12.5, 'Delay');
  await HX.edit({{ trackId: 't1', param: 'vol' }}, -4.5, 'Vol alias');
  await HX.edit({{ trackId: 't1', param: 'panMode' }}, 'split', 'Split pan');
  await HX.edit({{ trackId: 't1', param: 'panWidth' }}, 1.5, 'Width');
  await HX.edit({{ trackId: 't1', param: 'crossfadeAssign' }}, 'A', 'XF A');
  await HX.edit({{ trackId: 'master', param: 'crossfader' }}, -0.5, 'XF pos');
  const cueHit = HX.findClip('cue:t1:0');

  let x = 1;
  await HX.commitUndoable('Custom Op', () => {{ x = 2; }}, () => {{ x = 1; }});
  const afterDo = x;
  await HX.undo();
  const afterUndo = x;
  await HX.redo();
  const afterRedo = x;

  console.log(JSON.stringify({{
    calls,
    faderAfterVol: HX.track('t1').faderDb,
    follow: cueHit && cueHit.clip && cueHit.clip.launch && cueHit.clip.launch.follow,
    afterDo, afterUndo, afterRedo,
  }}));
}})();
"""
        res = _run_node(js)
        delay_call = next(c for c in res["calls"] if c["tool"] == "track_set_delay")
        self.assertEqual(delay_call["args"], {"id": "t1", "ms": 12.5})
        self.assertNotIn("delay_ms", delay_call["args"])
        self.assertEqual(res["faderAfterVol"], -4.5)
        self.assertEqual(res["follow"]["actionA"], "jump")
        self.assertEqual(res["follow"]["chanceA"], 70)  # 100 - 30
        self.assertEqual(res["follow"]["jumpTargetsA"], [2, 3])
        tool_names = [c["tool"] for c in res["calls"]]
        self.assertIn("track_set_pan_mode", tool_names)
        self.assertIn("track_set_pan_width", tool_names)
        self.assertIn("track_set_crossfade_assign", tool_names)
        self.assertIn("session_set_crossfader", tool_names)
        pan_mode_call = next(c for c in res["calls"] if c["tool"] == "track_set_pan_mode")
        self.assertEqual(pan_mode_call["args"]["mode"], "split_stereo")
        pan_width_call = next(c for c in res["calls"] if c["tool"] == "track_set_pan_width")
        self.assertEqual(pan_width_call["args"]["width"], 1.0)
        xf_call = next(c for c in res["calls"] if c["tool"] == "session_set_crossfader")
        self.assertEqual(set(xf_call["args"].keys()), {"position", "curve"})
        self.assertEqual(xf_call["args"]["position"], -0.5)
        self.assertEqual((res["afterDo"], res["afterUndo"], res["afterRedo"]), (2, 1, 2))


class TestArea3CaptureMidi(unittest.TestCase):
    def test_engine_capture_wiring_and_auto_tempo(self) -> None:
        js = f"""
const fs = require('fs');
const calls = [];
const listeners = {{}};
global.window = global;
global.addEventListener = () => {{}};
global.removeEventListener = () => {{}};
global.performance = {{ now: () => 10000 }};
global.document = {{ addEventListener() {{}}, querySelector() {{ return null; }}, getElementById() {{ return null; }} }};
global.HX = {{
  S: {{
    session: {{
      tempo: 120, sampleRate: 48000, sig: [4, 4],
      tracks: [{{ id: 'm1', name: 'Keys', kind: 'midi', real: true, clips: [] }}],
      returns: [], master: {{ id: 'M', isMaster: true, clips: [] }},
    }},
    ui: {{ trackId: 'm1' }},
  }},
  $: () => null,
  on(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
  emit(ev, d) {{ (listeners[ev] || []).forEach((fn) => fn(d)); }},
  allTracks: () => HX.S.session.tracks,
  track: (id) => HX.S.session.tracks.find((x) => x.id === id) || null,
  toast() {{}}, log() {{}},
  mcp: {{
    connected: true,
    tools: ['midi_capture_status', 'midi_capture', 'midi_capture_clear'],
    has: (n) => ['midi_capture_status', 'midi_capture', 'midi_capture_clear'].includes(n),
    call: async (tool, args) => {{
      calls.push({{ tool, args }});
      if (tool === 'midi_capture_status') return {{ capturable: true, noteOns: 4, events: 8, spanSeconds: 2.0 }};
      if (tool === 'midi_capture') return {{ regionId: 'r_cap_1', name: 'Captured', trackId: 'm1', startSample: 0, lengthSamples: 96000, noteOns: 4 }};
      return {{ ok: true }};
    }},
  }},
}};
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'capture_midi.js'))}, 'utf8'));
(async () => {{
  const st = await HX.captureMidi.pollEngineStatus();
  const capRes = await HX.captureMidi.capture();
  // Auto-tempo estimation at 128 BPM (468.75 ms per beat)
  const step = 60000 / 128;
  const evs = [0, 1, 2, 3, 4, 5].map((i) => ({{ type: 'on', pitch: 60 + i, vel: 100, startMs: 1000 + i * step }}));
  const bpm = HX.captureMidi.detectTempo(evs);
  console.log(JSON.stringify({{ calls, st, capRes, bpm }}));
}})();
"""
        res = _run_node(js)
        tools = [c["tool"] for c in res["calls"]]
        self.assertIn("midi_capture_status", tools)
        self.assertIn("midi_capture", tools)
        self.assertTrue(res["st"]["capturable"])
        self.assertIsNotNone(res["bpm"])
        self.assertAlmostEqual(res["bpm"]["bpm"], 128.0, delta=0.5)


class TestArea4MidiMapAndSwift(unittest.TestCase):
    def test_swift_cmd_m_and_second_window(self) -> None:
        swift = (REPO / "macapp" / "Hypnomix.swift").read_text(encoding="utf-8")
        # performMiniaturize must NOT use plain ⌘M (moved to ⌥⌘M)
        self.assertIn("performMiniaturize", swift)
        self.assertIn("openSecondWindow", swift)
        self.assertIn("/daw/?view=session&popout=1", swift)
        self.assertIn(".option", swift)

    def test_midi_map_engine_mcp_learn_without_web_midi_and_new_targets(self) -> None:
        js = f"""
const fs = require('fs');
const calls = [];
const listeners = {{}};
global.window = global;
global.navigator = {{}}; // WKWebView: NO requestMIDIAccess
global.localStorage = {{ _m: {{}}, getItem(k){{ return this._m[k] || null; }}, setItem(k,v){{ this._m[k]=String(v); }} }};
global.document = {{
  head: {{ append() {{}} }},
  body: {{ append() {{}}, classList: {{ toggle(){{}}, add(){{}}, remove(){{}} }} }},
  addEventListener() {{}},
  createElement: (t) => ({{ tagName: t.toUpperCase(), style: {{}}, dataset: {{}}, classList: {{ add(){{}}, remove(){{}}, toggle(){{}}, contains(){{ return false; }} }}, setAttribute(){{}}, getAttribute(){{ return null; }}, append(){{}}, addEventListener(){{}}, querySelector(){{ return null; }}, querySelectorAll(){{ return []; }} }}),
  querySelector: () => null,
  querySelectorAll: () => [],
}};
global.HX = {{
  S: {{ session: {{ name: 'T', tempo: 120, tracks: [], returns: [], master: {{ id: 'M', isMaster: true }} }}, ui: {{}} }},
  $: () => null,
  h: (t, a, ...k) => document.createElement(String(t || 'div').split(/[.#]/)[0] || 'div'),
  on(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
  emit(ev, d) {{ (listeners[ev] || []).forEach((fn) => fn(d)); }},
  toast() {{}}, log() {{}},
  mcp: {{
    connected: true,
    tools: ['midi_map_learn_start', 'midi_map_learn_cancel', 'midi_map_list', 'midi_map_set', 'midi_map_remove', 'midi_map_clear'],
    has: (n) => ['midi_map_learn_start', 'midi_map_learn_cancel', 'midi_map_list', 'midi_map_set', 'midi_map_remove', 'midi_map_clear'].includes(n),
    call: async (tool, args) => {{
      calls.push({{ tool, args }});
      if (tool === 'midi_map_list') {{
        return {{ mappings: [{{ id: 'em1', channel: 1, number: 74, kind: 'cc', target: 'track:t1:gain', min: 0, max: 1 }}] }};
      }}
      return {{ ok: true, id: 'em1' }};
    }},
  }},
}};
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'midi_map.js'))}, 'utf8'));
(async () => {{
  await HX.midiMap.syncEngineMappings();
  const synced = HX.midiMap.listBindings();
  await HX.midiMap.clearBindings();
  const sels = HX.midiMap.MAPPABLE_SELECTORS || '';
  console.log(JSON.stringify({{ calls, synced, sels }}));
}})();
"""
        res = _run_node(js)
        tools = [c["tool"] for c in res["calls"]]
        self.assertIn("midi_map_list", tools)
        self.assertIn("midi_map_clear", tools)
        # Engine channel 1 -> 0-based ch 0
        self.assertEqual(res["synced"][0]["ch"], 0)
        self.assertEqual(res["synced"][0]["num"], 74)
        for token in (".dev-on", ".loc-flag", ".rack-macro", "#xfSlider", "#tempoVal"):
            self.assertIn(token, res["sels"])


class TestArea5PushAndCompanion(unittest.TestCase):
    def test_no_param_vol_in_push_or_companion(self) -> None:
        pb = (JS_DIR / "push_bridge.js").read_text(encoding="utf-8")
        cc = (JS_DIR / "controller_companion.js").read_text(encoding="utf-8")
        self.assertNotIn("param: 'vol'", pb)
        self.assertNotIn("param: 'vol'", cc)

    def test_push3_session_mixer_pads_and_cross_platform(self) -> None:
        b = P3.Push3MidiBridge()
        b.update_session_grid([
            {
                "id": "t1", "name": "Drums", "color": "#e05a54",
                "mute": False, "solo": False, "arm": True,
                "slots": [
                    {"empty": False, "state": "stopped", "name": "Beat 1", "color": "#5bc98c"},
                    {"empty": True, "state": "empty", "name": ""},
                ],
            },
        ])
        b.set_mode("session", manual=True)
        # Top row (row 7) = Scene 0, col 0 = Track 0 -> launch clip
        ev_launch = b._handle_pad(7, 0, 100, True, 0)
        self.assertEqual(ev_launch["kind"], "session_pad")
        self.assertEqual(ev_launch["action"], "launch")
        self.assertEqual(b.session_grid["tracks"][0]["slots"][0]["state"], "playing")
        # Second press stops it
        ev_stop = b._handle_pad(7, 0, 100, True, 0)
        self.assertEqual(ev_stop["action"], "stop")
        # Armed empty slot (row 6 = Scene 1) triggers record
        ev_rec = b._handle_pad(6, 0, 100, True, 0)
        self.assertEqual(ev_rec["action"], "record")

        # Mixer mode rows 0-2 toggle Arm / Solo / Mute
        b.set_mode("mixer", manual=True)
        ev_mute = b._handle_pad(2, 0, 100, True, 0)
        self.assertEqual(ev_mute["action"], "mute")
        self.assertTrue(b.mixer_tracks[0]["mute"])
        ev_solo = b._handle_pad(1, 0, 100, True, 0)
        self.assertEqual(ev_solo["action"], "solo")
        self.assertTrue(b.mixer_tracks[0]["solo"])
        ev_arm = b._handle_pad(0, 0, 100, True, 0)
        self.assertEqual(ev_arm["action"], "arm")
        self.assertFalse(b.mixer_tracks[0]["arm"])

        # Cross-platform fallback never crashes on win32/linux
        with mock.patch.object(P3.sys, "platform", "win32"):
            disc = P3.CoreMidiPortDiscovery()
            self.assertEqual(disc.backend, "winmm")
            self.assertIsInstance(disc.list_ports(), dict)
        with mock.patch.object(P3.sys, "platform", "linux"):
            disc_l = P3.CoreMidiPortDiscovery()
            self.assertIsInstance(disc_l.list_ports(), dict)


class TestArea6SyncCueRoutingMixerGroupsSidechainLowLatency(unittest.TestCase):
    def test_sync_uses_midi_ports_list_and_exposes_mtc_ltc(self) -> None:
        js = f"""
const fs = require('fs');
const calls = [];
global.window = global;
global.localStorage = {{ getItem: () => null, setItem() {{}} }};
global.document = {{ addEventListener() {{}}, querySelector: () => null, querySelectorAll: () => [] }};
global.HX = {{
  S: {{ session: {{ tempo: 120 }} }},
  $: () => null, h: () => ({{}}), on() {{}}, emit() {{}}, toast() {{}}, log() {{}},
  mcp: {{
    connected: true,
    tools: ['midi_ports_list'],
    has: (n) => n === 'midi_ports_list',
    call: async (tool, args) => {{
      calls.push({{ tool, args }});
      return {{ inputs: [{{ port: 'MIDI In 1', label: 'MIDI In 1' }}], outputs: [{{ port: 'MIDI Out 1', label: 'MIDI Out 1' }}] }};
    }},
  }},
}};
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'sync.js'))}, 'utf8'));
(async () => {{
  await HX.sync.refreshPorts();
  console.log(JSON.stringify({{ calls, sources: HX.sync.SYNC_SOURCES.map((s) => s.value), midiInputs: HX.sync.state.midiInputs, midiOutputs: HX.sync.state.midiOutputs }}));
}})();
"""
        res = _run_node(js)
        self.assertEqual(res["calls"][0]["tool"], "midi_ports_list")
        self.assertNotIn("midi_list_ports", (JS_DIR / "sync.js").read_text(encoding="utf-8"))
        self.assertNotIn("transport_set_tempo", (JS_DIR / "midi_map.js").read_text(encoding="utf-8"))
        self.assertNotIn("track_get_regions', { track_id", (JS_DIR / "time_ops.js").read_text(encoding="utf-8"))
        self.assertIn("mtc", res["sources"])
        self.assertIn("ltc", res["sources"])
        self.assertEqual(len(res["midiInputs"]), 1)
        self.assertEqual(len(res["midiOutputs"]), 1)

    def test_cue_monitor_order_and_click_sound_subdivision(self) -> None:
        js = f"""
const fs = require('fs');
const calls = [];
global.window = global;
global.localStorage = {{ getItem: () => null, setItem() {{}} }};
global.document = {{ addEventListener() {{}}, querySelector: () => null, querySelectorAll: () => [] }};
global.HX = {{
  S: {{ session: {{ tempo: 120, tracks: [], returns: [], master: {{ id: 'M', isMaster: true }} }} }},
  $: () => null, h: () => ({{}}), on() {{}}, emit() {{}}, toast() {{}}, log() {{}},
  mcp: {{
    connected: true,
    tools: ['session_set_monitor_section', 'session_set_solo_mode', 'transport_set_click'],
    has: (n) => ['session_set_monitor_section', 'session_set_solo_mode', 'transport_set_click'].includes(n),
    call: async (tool, args) => {{ calls.push({{ tool, args }}); return {{ ok: true }}; }},
  }},
}};
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'cue_monitor.js'))}, 'utf8'));
(async () => {{
  await HX.cueMon.setSoloMode('cue');
  await HX.cueMon.setMetronomeSound('wood');
  await HX.cueMon.setMetronomeSubdivision('eighth');
  console.log(JSON.stringify({{ calls }}));
}})();
"""
        res = _run_node(js)
        tools = [c["tool"] for c in res["calls"]]
        idx_mon = tools.index("session_set_monitor_section")
        idx_solo = tools.index("session_set_solo_mode")
        self.assertLess(idx_mon, idx_solo)
        click_calls = [c for c in res["calls"] if c["tool"] == "transport_set_click"]
        self.assertTrue(any(c["args"].get("sound") == "wood" for c in click_calls))
        self.assertTrue(any(c["args"].get("subdivision") == "eighth" for c in click_calls))

    def test_io_routing_track_to_track_and_resampling_auto_sends_only(self) -> None:
        js = f"""
const fs = require('fs');
const calls = [];
const t1 = {{ id: 't1', name: 'Vox', kind: 'audio', real: true, isMaster: false, isReturn: false }};
const t2 = {{ id: 't2', name: 'Drums', kind: 'audio', real: true, isMaster: false, isReturn: false }};
const master = {{ id: 'm', name: 'Master', kind: 'audio', real: true, isMaster: true }};
global.localStorage = {{ getItem: () => null, setItem() {{}} }};
global.window = {{
  HX: {{
    S: {{ session: {{ tracks: [t1, t2], returns: [], master }} }},
    h: () => ({{ append(){{}}, addEventListener(){{}} }}),
    track: (id) => [t1, t2, master].find((x) => x.id === id) || null,
    on() {{}}, emit() {{}}, log() {{}}, toast() {{}},
    mcp: {{
      connected: true,
      tools: ['track_set_audio_from', 'route_disconnect_output', 'track_connect_input', 'track_disconnect_input', 'track_get_io'],
      has: (n) => ['track_set_audio_from', 'route_disconnect_output', 'track_connect_input', 'track_disconnect_input', 'track_get_io'].includes(n),
      call: async (tool, args) => {{
        calls.push({{ tool, args }});
        if (tool === 'track_get_io') return {{ inputs: [[], []], outputs: [['hypnomix:Master/audio_in 1']] }};
        return {{ ok: true }};
      }},
    }},
    liveEngine: {{ send: async () => ({{}}) }},
    describeOp: (op) => op,
    commit: async (l, ops) => {{
      for (const op of ops) {{
        window.HX.opHandlers[op.param].apply(op, op.after);
        await window.HX.liveEngine.send(op, op.after);
      }}
    }},
  }},
}};
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'io_routing.js'))}, 'utf8'));
(async () => {{
  const fromOpts = window.HX.ioRouting.listAudioFromOptions(t1).map((o) => o.value);
  await window.HX.ioRouting.setRouting(t1, {{ audioFrom: 'track:t2', audioFromTap: 'pre_fx' }});
  await window.HX.ioRouting.setRouting(t1, {{ audioFrom: 'resampling' }});
  console.log(JSON.stringify({{ fromOpts, state: window.HX.ioRouting.getState(t1), calls }}));
}})();
"""
        res = _run_node(js)
        self.assertIn("track:t2", res["fromOpts"])
        self.assertEqual(res["state"]["audioTo"], "sends-only")
        self.assertTrue(any(c["tool"] == "track_set_audio_from" and c["args"]["tap"] == "pre_fx" for c in res["calls"]))
        self.assertTrue(any(c["tool"] == "route_disconnect_output" for c in res["calls"]))

    def test_mixer_curves_flatten_groups_nested_and_low_latency_060(self) -> None:
        js = f"""
const fs = require('fs');
const calls = [];
const listeners = {{}};
global.window = global;
global.localStorage = {{ _m: {{}}, getItem(k){{ return this._m[k] || null; }}, setItem(k,v){{ this._m[k]=String(v); }} }};
global.document = {{ addEventListener() {{}}, getElementById: () => null, body: {{ append(){{}} }}, querySelector: () => null, querySelectorAll: () => [] }};
global.HX = {{
  S: {{
    session: {{
      name: 'Mix', tempo: 120, sampleRate: 48000, dir: '/tmp/mix', crossfader: 0, crossfaderCurve: 'constant_power',
      tracks: [
        {{ id: 'gOuter', name: 'All Music', kind: 'bus', isGroup: true, real: true, faderDb: 0, pan: 0, clips: [], sends: [], devices: [], meter: {{ l: -60, r: -60, pk: -60 }} }},
        {{ id: 'gInner', name: 'Drums', kind: 'bus', isGroup: true, real: true, faderDb: 0, pan: 0, clips: [], sends: [], devices: [], meter: {{ l: -60, r: -60, pk: -60 }} }},
        {{ id: 'm1', name: 'Synth', kind: 'midi', real: true, faderDb: 0, pan: 0, clips: [{{ start: 0, len: 4 }}], sends: [], devices: [], meter: {{ l: -60, r: -60, pk: -60 }} }},
      ],
      returns: [], master: {{ id: 'M', isMaster: true, faderDb: 0, pan: 0, clips: [], sends: [], devices: [], meter: {{ l: -60, r: -60, pk: -60 }} }},
    }},
    ui: {{ trackId: 'm1' }},
  }},
  $: () => null,
  h: (t, a, ...k) => ({{ tag: t, attrs: a || {{}}, children: k, style: {{}}, dataset: {{}}, classList: {{ add(){{}}, remove(){{}}, toggle(){{}}, contains(){{ return false; }} }}, setAttribute(){{}}, getAttribute(){{ return null; }}, append(){{}}, addEventListener(){{}}, querySelector(){{ return null; }}, querySelectorAll(){{ return []; }} }}),
  on(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
  emit(ev, d) {{ (listeners[ev] || []).forEach((fn) => fn(d)); }},
  allTracks: () => HX.S.session.tracks.concat([HX.S.session.master]),
  track: (id) => HX.allTracks().find((x) => x.id === id) || null,
  onFrame() {{}}, toast() {{}}, log() {{}}, modalOpen: () => false, editBlocked: () => '',
  selectedTrackIds: () => ['m1'], select(id) {{ HX.S.ui.trackId = id; }},
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  mcp: {{
    connected: true,
    tools: ['session_set_crossfader', 'track_flatten', 'session_set_reduced_latency_monitoring', 'group_list', 'group_create'],
    has: (n) => ['session_set_crossfader', 'track_flatten', 'session_set_reduced_latency_monitoring', 'group_list', 'group_create'].includes(n),
    call: async (tool, args) => {{
      calls.push({{ tool, args }});
      if (tool === 'group_list') {{
        return {{ groups: [
          {{ groupId: 'go', name: 'All Music', busId: 'gOuter', folded: true, members: [{{ trackId: 'gInner' }}] }},
          {{ groupId: 'gi', name: 'Drums', busId: 'gInner', folded: false, members: [{{ trackId: 'm1' }}] }},
        ] }};
      }}
      return {{ ok: true }};
    }},
  }},
  liveEngine: {{ quiet: (t, a) => HX.mcp.call(t, a), send: () => undefined }},
}};
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'mixer.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'groups.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'low_latency.js'))}, 'utf8'));
(async () => {{
  const gLin = HX.crossfaderGains(0, 'linear');
  const gCut = HX.crossfaderGains(0, 'cut');
  await HX.applyCrossfaderToEngine(0.5, {{ immediate: true }});
  await HX.bounceTrackInPlace(HX.track('m1'), {{ flatten: true }});
  await HX.groups.read();
  const depthM1 = HX.groups.depth(HX.track('m1'));
  const hiddenM1 = HX.groups.hidden(HX.track('m1')); // hidden because outer ancestor is folded
  const isCycleBlocked = HX.groups.isAncestor(HX.groups.byBus.get('gOuter'), 'm1');
  await HX.lowLatency.setEnabled(true);
  const llSummary = HX.lowLatency.getSummary();
  console.log(JSON.stringify({{ gLin, gCut, calls, depthM1, hiddenM1, isCycleBlocked, llSummary }}));
}})();
"""
        res = _run_node(js)
        self.assertAlmostEqual(res["gLin"]["a"], 0.5)
        self.assertAlmostEqual(res["gLin"]["b"], 0.5)
        self.assertEqual(res["gCut"]["a"], 1.0)
        self.assertEqual(res["gCut"]["b"], 1.0)
        tools = [c["tool"] for c in res["calls"]]
        self.assertIn("session_set_crossfader", tools)
        self.assertIn("track_flatten", tools)
        self.assertIn("session_set_reduced_latency_monitoring", tools)
        xf_call = next(c for c in res["calls"] if c["tool"] == "session_set_crossfader")
        self.assertEqual(set(xf_call["args"].keys()), {"position", "curve"})
        self.assertEqual(xf_call["args"]["position"], 0.5)
        flat_call = next(c for c in res["calls"] if c["tool"] == "track_flatten")
        self.assertEqual(set(flat_call["args"].keys()), {"track_id", "keep_original", "wait_ms"})
        ll_call = next(c for c in res["calls"] if c["tool"] == "session_set_reduced_latency_monitoring")
        self.assertEqual(ll_call["args"], {"enabled": True})
        self.assertEqual(res["depthM1"], 2)
        self.assertTrue(res["hiddenM1"])
        self.assertTrue(res["isCycleBlocked"])
        self.assertTrue(res["llSummary"]["nativeReducedLatency"])


class TestArea7ExportAlsAndCollectAll(unittest.TestCase):
    def test_export_dialog_uses_session_sample_rate_and_new_options(self) -> None:
        js = f"""
const fs = require('fs');
const body = {{ children: [], append(n){{ this.children.push(n); }}, querySelector(){{ return null; }}, querySelectorAll(){{ return []; }} }};
function mkEl(tag) {{
  const el = {{
    nodeType: 1, tagName: String(tag || 'div').toUpperCase(), id: '', hidden: false, disabled: false, checked: false,
    value: '', textContent: '', attrs: {{}}, style: {{}}, children: [],
    classList: {{ _s: new Set(), add(...c){{ c.forEach(x=>this._s.add(x)); }}, toggle(){{}}, contains(){{ return false; }} }},
    setAttribute(k, v) {{ this.attrs[k] = String(v); if (k === 'id') this.id = String(v); if (k === 'value') this.value = String(v); }},
    getAttribute(k) {{ return this.attrs[k] || null; }},
    append(...xs) {{ for (const x of xs) if (x && x.nodeType) this.children.push(x); }},
    replaceChildren(...xs) {{ this.children = []; this.append(...xs); }},
    addEventListener() {{}}, focus() {{}},
    querySelector(s) {{ return this.querySelectorAll(s)[0] || null; }},
    querySelectorAll(s) {{
      const out = [];
      const walk = (n) => {{ for (const c of n.children || []) {{ if (s.startsWith('#') && c.id === s.slice(1)) out.push(c); walk(c); }} }};
      walk(this); return out;
    }},
  }};
  return el;
}}
const overlay = mkEl('div'); overlay.id = 'exportOverlay'; overlay.hidden = true;
body.append(overlay);
global.document = {{ body, activeElement: null, querySelector: (s) => (s === '#exportOverlay' ? overlay : overlay.querySelector(s)), querySelectorAll: () => [] }};
global.window = {{
  HX: {{
    $: (s) => document.querySelector(s),
    h(spec, attrs, ...kids) {{
      const el = mkEl(String(spec || 'div').split(/[.#]/)[0] || 'div');
      if (attrs) for (const [k, v] of Object.entries(attrs)) {{
        if (k === 'hidden') el.hidden = !!v;
        else if (k === 'value') el.value = String(v);
        else if (k.startsWith('on')) el[k] = v;
        else el.setAttribute(k, v);
      }}
      el.append(...kids);
      return el;
    }},
    beatsToSec: (b) => b * 0.5,
    allTracks: () => [{{ id: 't1', name: 'Vox', isMaster: false }}],
    S: {{
      session: {{ name: 'Song', bpm: 120, timeSig: [4, 4], sampleRate: 48000, lengthBeats: 32, loop: {{ enabled: true, start: 4, end: 12 }} }},
      ui: {{ trackId: 't1' }},
      tracks: [{{ id: 't1', name: 'Vox', isMaster: false }}],
    }},
    mcp: {{ connected: false, has: () => true, call: async () => ({{}}) }},
    live: {{ on: false }},
  }},
}};
global.HX = window.HX;
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'export_dialog.js'))}, 'utf8'));
HX.exportDialog.open({{ renderedTrack: 'master', sampleRate: 96000, dither: 'rectangular', convertMono: true, realtime: true, tailSeconds: 2.5 }});
const mp = HX.exportDialog.buildPayload();
HX.exportDialog.close();
HX.exportDialog.open({{ renderedTrack: 'all', sampleRate: 96000, includeMasterChain: true, tailSeconds: 1.5 }});
const sp = HX.exportDialog.buildPayload();
HX.exportDialog.close();
console.log(JSON.stringify({{ mp, sp }}));
"""
        res = _run_node(js)
        # 4 beats = 2.0 s @ 48 kHz session SR -> 96000 samples (NOT 192000 from target 96 kHz!)
        self.assertEqual(res["mp"]["args"]["start_samples"], 96000)
        # to beat 12 (6.0 s) and the tail of 2.5 s: the engine's mix export knows no "tail_seconds"
        self.assertEqual(res["mp"]["args"]["end_samples"], 288000 + 120000)
        self.assertNotIn("tail_seconds", res["mp"]["args"])
        self.assertEqual(res["mp"]["args"]["sample_rate"], 96000)
        self.assertEqual(res["mp"]["args"]["dither"], "rectangular")
        self.assertTrue(res["mp"]["args"]["mono"])
        self.assertTrue(res["mp"]["args"]["realtime"])
        self.assertTrue(res["sp"]["args"]["include_master_chain"])
        self.assertEqual(res["sp"]["args"]["tail_seconds"], 1.5)

    def test_export_als_valid_gzip_xml_and_daw_endpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            src_dir = td / "src"
            src_dir.mkdir()
            _tone(src_dir / "kick.wav", seconds=2.0)
            dp_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Project version="1.0"><Application name="T" version="1"/>'
                '<Transport><Tempo unit="bpm" value="124"/><TimeSignature numerator="4" denominator="4"/></Transport>'
                '<Structure>'
                '<Track contentType="audio" name="Kick" id="t1"><Channel role="regular" id="c1" destination="c_m">'
                '<Volume unit="linear" value="0.8"/><Pan unit="normalized" value="0.5"/><Mute value="false"/>'
                '<Sends><Send destination="c_fx" type="post"><Volume unit="linear" value="0.3"/></Send></Sends>'
                '</Channel></Track>'
                '<Track contentType="notes" name="Lead" id="t2"><Channel role="regular" id="c2" destination="c_m"/></Track>'
                '<Track contentType="audio" name="Verb" id="t3"><Channel role="effect" id="c_fx" destination="c_m"/></Track>'
                '<Channel role="master" id="c_m"><Volume unit="linear" value="1.0"/></Channel>'
                '</Structure>'
                '<Arrangement id="a1"><Markers><Marker time="0" name="Intro"/><Marker time="2" name="Drop"/></Markers>'
                '<Lanes timeUnit="beats">'
                '<Lanes track="t1"><Clips><Clip time="0" duration="4" playStart="0"><Audio channels="2" sampleRate="48000" duration="2"><File path="audio/kick.wav"/></Audio></Clip></Clips></Lanes>'
                '<Lanes track="t2"><Clips><Clip time="0" duration="4" playStart="0"><Notes><Note time="0" duration="1" channel="0" key="60" vel="0.8"/></Notes></Clip></Clips></Lanes>'
                '</Lanes></Arrangement></Project>'
            )
            dp = src_dir / "demo.dawproject"
            with zipfile.ZipFile(dp, "w") as z:
                z.writestr("project.xml", dp_xml)
                z.write(src_dir / "kick.wav", "audio/kick.wav")
            sess, _, _ = IP.convert(dp, td / "session", log=lambda *a: None)

            out_dir = td / "als_out"
            out_dir.mkdir()
            als_path = out_dir / "exported.als"
            written, rep, summary = EP.export_als(sess, als_path)
            self.assertEqual(written, als_path.resolve())
            self.assertTrue(als_path.is_file())
            self.assertTrue(rep.is_file())
            self.assertIn("als:", summary)
            # Valid gzipped Ableton Live 12 XML
            raw_xml = gzip.decompress(als_path.read_bytes())
            root = ET.fromstring(raw_xml)
            self.assertEqual(root.tag, "Ableton")
            self.assertIn("12.0", root.get("MinorVersion", ""))
            # Readable back by als2ardour.read_set!
            parsed = A2A.read_set(als_path)
            self.assertAlmostEqual(parsed["tempo"].bpm_at(0), 124.0, places=2)
            self.assertEqual((parsed["num"], parsed["den"]), (4, 4))
            names = [t["name"] for t in parsed["tracks"]]
            self.assertIn("Kick", names)
            self.assertIn("Lead", names)
            self.assertIn("Verb", names)
            self.assertEqual([n for _, n in parsed["locators"]], ["Intro", "Drop"])
            self.assertTrue((out_dir / "Samples" / "Imported").is_dir())

            # Test /api/daw/export-project endpoint
            ep_dir = td / "ep_out"
            ep_dir.mkdir()
            code, body = DW.export_project_handle({"format": "als", "session": str(sess), "folder": str(ep_dir), "name": "MySet"})
            self.assertEqual(code, 200)
            self.assertTrue(body["ok"])
            self.assertTrue(Path(body["path"]).is_file())

    def test_collect_all_hx_simpler_sampler_zones_conv_ir_and_sfz_samples(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ext = base / "ext_media"
            (ext / "sfz_pack" / "samples").mkdir(parents=True)
            simpler_wav = ext / "one_shot.wav"
            simpler_wav.write_bytes(b"RIFF-simpler")
            sampler_wav = ext / "root_note.wav"
            sampler_wav.write_bytes(b"RIFF-sampler")
            zone1 = ext / "zone_low.wav"
            zone1.write_bytes(b"RIFF-zone1")
            zone2 = ext / "zone_hi.flac"
            zone2.write_bytes(b"fLaC-zone2")
            ir_wav = ext / "hall_ir.wav"
            ir_wav.write_bytes(b"RIFF-ir")
            sfz_wav = ext / "sfz_pack" / "samples" / "piano_c4.wav"
            sfz_wav.write_bytes(b"RIFF-sfz-c4")
            sfz_ogg = ext / "sfz_pack" / "samples" / "piano_c5.ogg"
            sfz_ogg.write_bytes(b"OggS-sfz-c5")
            sfz_file = ext / "sfz_pack" / "piano.sfz"
            sfz_file.write_text(
                "<control>\ndefault_path=samples/\n<region> lokey=48 hikey=59 sample=piano_c4.wav\n"
                "<region> lokey=60 hikey=72 sample=piano_c5.ogg\n",
                encoding="utf-8",
            )

            sess = base / "Sess"
            sess.mkdir()
            zones_json = json.dumps([
                {"lo": 36, "hi": 48, "sample": str(zone1)},
                {"lo": 49, "hi": 72, "sample": str(zone2)},
            ]).replace('"', "&quot;")
            ardour_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<Session version="7003" name="Sess" sample-rate="48000">\n'
                '  <Sources/>\n'
                '  <Routes>\n'
                '    <Route id="10" name="Inst">\n'
                '      <Processor id="11" type="lv2" unique-id="urn:hypnomix:simpler">\n'
                '        <lv2><State>'
                f'<Value property="urn:hypnomix:simpler:sample" type="http://lv2plug.in/ns/ext/atom#Path" value="{simpler_wav}"/>'
                f'<Value property="urn:hypnomix:sampler:sample" type="http://lv2plug.in/ns/ext/atom#Path" value="{sampler_wav}"/>'
                f'<Value property="urn:hypnomix:sampler:zones" type="http://lv2plug.in/ns/ext/atom#String" value="{zones_json}"/>'
                f'<Value property="urn:hypnomix:conv:ir" type="http://lv2plug.in/ns/ext/atom#Path" value="{ir_wav}"/>'
                f'<Value property="urn:sfizz:sfzfile" type="http://lv2plug.in/ns/ext/atom#Path" value="{sfz_file}"/>'
                '</State></lv2>\n'
                '      </Processor>\n'
                '    </Route>\n'
                '  </Routes>\n'
                '</Session>\n'
            )
            (sess / "Sess.ardour").write_text(ardour_xml, encoding="utf-8")

            summary = CA.collect_all_and_save(sess)
            self.assertEqual(summary["missing"], [])
            self.assertTrue((sess / "externals" / "one_shot.wav").is_file())
            self.assertTrue((sess / "externals" / "root_note.wav").is_file())
            self.assertTrue((sess / "externals" / "zone_low.wav").is_file())
            self.assertTrue((sess / "externals" / "zone_hi.flac").is_file())
            self.assertTrue((sess / "externals" / "hall_ir.wav").is_file())
            self.assertTrue((sess / "externals" / "piano.sfz").is_file())
            # Preserved relative paths beside piano.sfz!
            self.assertTrue((sess / "externals" / "samples" / "piano_c4.wav").is_file())
            self.assertTrue((sess / "externals" / "samples" / "piano_c5.ogg").is_file())
            # Zones XML rewritten to relative externals/ paths
            xml_after = (sess / "Sess.ardour").read_text(encoding="utf-8")
            self.assertIn("externals/zone_low.wav", xml_after)
            self.assertIn("externals/zone_hi.flac", xml_after)


class TestArea8SettingsTemplatesStorePackaging(unittest.TestCase):
    def test_settings_surfaces_and_honest_engine_capabilities(self) -> None:
        caps_old = DA.get_engine_param_capabilities([])
        self.assertFalse(caps_old["control_surfaces"]["writable"])
        self.assertEqual(caps_old["driver_error_comp_ms"]["mode"], "readout_offset_only")
        caps_new = DA.get_engine_param_capabilities([
            "surface_list", "surface_set_active", "surface_set_ports",
            "session_set_reduced_latency_monitoring",
        ])
        self.assertTrue(caps_new["control_surfaces"]["writable"])
        self.assertTrue(caps_new["reduced_latency_monitoring"]["writable"])

        js = f"""
const fs = require('fs');
const calls = [];
global.window = global;
global.localStorage = {{ _m: {{}}, getItem(k){{ return this._m[k] || null; }}, setItem(k,v){{ this._m[k]=String(v); }} }};
global.document = {{ addEventListener() {{}}, getElementById: () => null, body: {{ append(){{}} }}, querySelector: () => null, querySelectorAll: () => [] }};
global.HX = {{
  S: {{ session: {{ name: 'MySong', tempo: 128, sig: [4, 4], tracks: [{{ id: 't1', name: 'Lead', kind: 'midi', devices: [{{ name: 'Synth', on: true }}], sends: [] }}] }} }},
  on() {{}}, emit() {{}}, toast() {{}},
  mcp: {{
    connected: true,
    tools: ['surface_list', 'surface_set_active', 'surface_set_ports', 'session_set_reduced_latency_monitoring', 'session_save_template', 'session_list_templates'],
    has: (n) => ['surface_list', 'surface_set_active', 'surface_set_ports', 'session_set_reduced_latency_monitoring', 'session_save_template', 'session_list_templates'].includes(n),
    call: async (tool, args) => {{
      calls.push({{ tool, args }});
      if (tool === 'surface_list') return {{ surfaces: [{{ name: 'Mackie Control Universal', active: true, input_port: 'MCU In', output_port: 'MCU Out' }}] }};
      if (tool === 'session_list_templates') return {{ templates: [{{ name: 'EDM Club', description: '128 BPM club' }}] }};
      return {{ ok: true }};
    }},
  }},
}};
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'settings.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'templates.js'))}, 'utf8'));
(async () => {{
  const surfs = await HX.settings.refreshEngineSurfaces();
  const caps = HX.settings.getEngineCapabilities();
  const tpls = await HX.templates.listEngineTemplates();
  const defTpl = HX.templates.snapshotCurrentAsDefault();
  await new Promise((r) => setTimeout(r, 10));
  console.log(JSON.stringify({{ surfs, caps, tpls, defTpl, calls }}));
}})();
"""
        res = _run_node(js)
        self.assertEqual(res["surfs"][0]["name"], "Mackie Control Universal")
        self.assertTrue(res["caps"]["surfaces"])
        self.assertTrue(res["caps"]["reducedLatencyMonitoring"])
        self.assertEqual(res["tpls"][0]["name"], "EDM Club")
        self.assertTrue(res["defTpl"]["engineTemplate"])
        tools = [c["tool"] for c in res["calls"]]
        self.assertIn("surface_list", tools)
        self.assertIn("session_list_templates", tools)
        self.assertIn("session_save_template", tools)

    def test_store_install_windows_and_linux_paths_and_packaging(self) -> None:
        with mock.patch.dict(os.environ, {
            "HYPNOMIX_STORE_ROOT": "",
            "CommonProgramFiles": "/fake/CommonFiles",
            "APPDATA": "/fake/AppData/Roaming",
        }):
            self.assertTrue(SI.supported("win32"))
            self.assertTrue(SI.supported("linux"))
            self.assertTrue(SI.supported("darwin"))
            self.assertEqual(SI.plugin_dir_for_ext(".vst3", platform="win32"), Path("/fake/CommonFiles/VST3"))
            self.assertEqual(SI.plugin_dir_for_ext(".lv2", platform="win32"), Path("/fake/AppData/Roaming/LV2"))
            self.assertEqual(SI.target_for_bundle(Path("Vital.vst3"), platform="win32"), Path("/fake/CommonFiles/VST3/Vital.vst3"))
            self.assertEqual(SI.plugin_dir_for_ext(".vst3", platform="linux"), Path.home() / ".vst3")
            self.assertEqual(SI.plugin_dir_for_ext(".lv2", platform="linux"), Path.home() / ".lv2")

        ps1 = (REPO / "packaging" / "windows" / "build.ps1").read_text(encoding="utf-8")
        self.assertIn("$NativePluginsDir", ps1)
        self.assertIn("HYPNOMIX_NATIVE_PLUGINS_DIR", ps1)
        self.assertIn("$App\\plugins", ps1)           # the plug-ins go inside the app, not in a loose folder

        yml = (REPO / ".github" / "workflows" / "installers.yml").read_text(encoding="utf-8")
        # PowerShell named-parameter splatting must use a hashtable (@{ ... }), never a positional array (@("-Edition", ...)).
        self.assertIn("NativePluginsDir", yml)
        self.assertIn('@{ Edition =', yml)
        self.assertNotIn('@("-Edition"', yml)
        self.assertIn("--bundle-native-plugins", yml)


if __name__ == "__main__":
    unittest.main()
