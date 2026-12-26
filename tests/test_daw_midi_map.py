"""Tests for Ableton-style Global MIDI, Control Surface & Key Map (js/midi_map.js)."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)
MIDI_MAP_JS = str(ROOT / "js/midi_map.js")


def _run_node(script: str):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    res = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_timeouts.scaled(20),
    )
    if res.returncode != 0:
        raise AssertionError(
            f"node failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return json.loads(res.stdout.strip())


def _base_harness(with_dom: bool = True, with_midi: bool = False) -> str:
    return f"""
const fs = require('fs');
global.window = global;

function makeClassList() {{
  const set = new Set();
  return {{
    add(...xs) {{ xs.forEach((x) => set.add(x)); }},
    remove(...xs) {{ xs.forEach((x) => set.delete(x)); }},
    contains(x) {{ return set.has(x); }},
    toggle(x, force) {{
      const on = force === undefined ? !set.has(x) : !!force;
      if (on) set.add(x); else set.delete(x);
      return on;
    }},
    toArray() {{ return Array.from(set); }},
  }};
}}

function makeEl(opts) {{
  const o = opts || {{}};
  const attrs = Object.assign({{}}, o.attrs || {{}});
  const cl = makeClassList();
  (o.classes || []).forEach((c) => cl.add(c));
  const listeners = {{}};
  const el = {{
    tagName: (o.tagName || 'DIV').toUpperCase(),
    id: o.id || '',
    value: o.value !== undefined ? String(o.value) : '',
    textContent: o.textContent || '',
    className: '',
    classList: cl,
    parentNode: null,
    children: [],
    getAttribute(k) {{ return Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null; }},
    setAttribute(k, v) {{ attrs[k] = String(v); }},
    appendChild(child) {{ child.parentNode = this; this.children.push(child); return child; }},
    remove() {{
      if (this.parentNode) {{
        this.parentNode.children = this.parentNode.children.filter((c) => c !== this);
        this.parentNode = null;
      }}
    }},
    addEventListener(type, fn) {{
      (listeners[type] = listeners[type] || []).push(fn);
    }},
    dispatchEvent(ev) {{
      const e = Object.assign({{ target: this }}, ev || {{}});
      const fns = listeners[e.type] || [];
      fns.forEach((fn) => fn(e));
      if (typeof this['on' + e.type] === 'function') this['on' + e.type](e);
    }},
    matches(sel) {{
      return sel.split(',').some((raw) => {{
        const s = raw.trim();
        if (!s) return false;
        if (s.startsWith('#')) return this.id === s.slice(1);
        if (s.startsWith('[') && s.endsWith(']')) {{
          const attr = s.slice(1, -1);
          return Object.prototype.hasOwnProperty.call(attrs, attr);
        }}
        if (s.includes(' ')) {{
          const parts = s.split(/\\s+/);
          const last = parts[parts.length - 1];
          if (!this.matches(last)) return false;
          let cur = this.parentNode;
          const rest = parts.slice(0, -1).join(' ');
          while (cur) {{
            if (cur.matches(rest)) return true;
            cur = cur.parentNode;
          }}
          return false;
        }}
        if (s.startsWith('.')) {{
          const cls = s.slice(1).split('.');
          return cls.every((c) => this.classList.contains(c));
        }}
        if (/^[a-z0-9]+$/i.test(s)) {{
          return this.tagName === s.toUpperCase();
        }}
        return false;
      }});
    }},
    closest(sel) {{
      let cur = this;
      while (cur) {{
        if (cur.matches && cur.matches(sel)) return cur;
        cur = cur.parentNode;
      }}
      return null;
    }},
    querySelectorAll(sel) {{
      const out = [];
      const walk = (node) => {{
        for (const ch of (node.children || [])) {{
          if (ch.matches && ch.matches(sel)) out.push(ch);
          walk(ch);
        }}
      }};
      walk(this);
      return out;
    }},
    querySelector(sel) {{
      return this.querySelectorAll(sel)[0] || null;
    }},
    clicked: 0,
    click() {{
      this.clicked += 1;
      this.dispatchEvent({{ type: 'click', target: this }});
    }},
  }};
  return el;
}}

const storageMap = new Map();
global.localStorage = {{
  getItem(k) {{ return storageMap.has(k) ? storageMap.get(k) : null; }},
  setItem(k, v) {{ storageMap.set(k, String(v)); }},
  removeItem(k) {{ storageMap.delete(k); }},
  clear() {{ storageMap.clear(); }},
}};

const domById = {{}};
const docListeners = {{}};
if ({'true' if with_dom else 'false'}) {{
  const head = makeEl({{ tagName: 'HEAD' }});
  const body = makeEl({{ tagName: 'BODY' }});
  const midiLed = makeEl({{ tagName: 'SPAN', id: 'midiLed' }});
  const btnMidiMap = makeEl({{ tagName: 'BUTTON', id: 'btnMidiMap' }});
  const btnKeyMap = makeEl({{ tagName: 'BUTTON', id: 'btnKeyMap' }});
  const btnLowLatency = makeEl({{ tagName: 'BUTTON', id: 'btnLowLatency' }});
  [midiLed, btnMidiMap, btnKeyMap, btnLowLatency].forEach((e) => {{ domById[e.id] = e; body.appendChild(e); }});
  global.document = {{
    head,
    body,
    activeElement: body,
    getElementById(id) {{ return domById[id] || body.querySelector('#' + id) || head.querySelector('#' + id) || null; }},
    querySelector(sel) {{ return body.querySelector(sel); }},
    querySelectorAll(sel) {{ return body.querySelectorAll(sel); }},
    createElement(tag) {{
      return makeEl({{ tagName: tag }});
    }},
    addEventListener(type, fn, cap) {{
      (docListeners[type] = docListeners[type] || []).push(fn);
    }},
  }};
}}

if ({'true' if with_midi else 'false'}) {{
  const in1 = {{ id: 'in-1', name: 'Launchkey MK3', manufacturer: 'Novation', state: 'connected', connection: 'open', onmidimessage: null }};
  const in2 = {{ id: 'in-2', name: 'APC40 mkII', manufacturer: 'Akai', state: 'connected', connection: 'open', onmidimessage: null }};
  const out1 = {{ id: 'out-1', name: 'Launchkey MK3 Out', manufacturer: 'Novation', state: 'connected', connection: 'open' }};
  const access = {{
    inputs: new Map([['in-1', in1], ['in-2', in2]]),
    outputs: new Map([['out-1', out1]]),
    onstatechange: null,
  }};
  global.__midiAccess = access;
  Object.defineProperty(global, 'navigator', {{
    value: {{
      requestMIDIAccess(opts) {{
        global.__midiOpts = opts;
        return Promise.resolve(access);
      }},
    }},
    configurable: true,
    writable: true,
  }});
}}

function makeHX() {{
  const tracks = [
    {{
      id: 't1', name: 'Drums', kind: 'audio', faderDb: 0, pan: 0, mute: false, solo: false, arm: false,
      sends: [{{ index: 0, name: 'Reverb', db: -193 }}],
      devices: [{{ name: 'EQ Eight', on: true, real: false, params: [{{ n: 'Freq', v: 1000, min: 20, max: 20000 }}, {{ n: 'Gain', v: 500, min: 0, max: 1000 }}] }}],
    }},
    {{
      id: 't2', name: 'Keys', kind: 'midi', faderDb: -6, pan: 0, mute: false, solo: false, arm: false,
      sends: [],
      devices: [],
    }},
  ];
  const master = {{ id: 'master', name: 'Master', isMaster: true, faderDb: 0, pan: 0, sends: [], devices: [] }};
  return {{
    S: {{
      session: {{ tempo: 120, tracks, returns: [], master, crossfader: 0 }},
      ui: {{ trackId: 't1', midiMap: false, keyMap: false, lowLatency: false }},
    }},
    allTracks() {{ return [...this.S.session.tracks, ...this.S.session.returns, this.S.session.master]; }},
    track(id) {{ return this.allTracks().find((t) => t.id === id) || null; }},
    trackByName(n) {{ return this.allTracks().find((t) => t.name.toLowerCase() === String(n).toLowerCase()) || null; }},
    modalOpen() {{ return !!this._modal; }},
    noEngineScreen() {{ return false; }},
    events: [],
    emit(ev, data) {{ this.events.push({{ ev, data }}); }},
    toasts: [],
    toast(msg) {{ this.toasts.push(msg); }},
    infos: [],
    info(msg) {{ this.infos.push(msg); }},
    liveCalls: [],
    live(op, v) {{
      this.liveCalls.push({{ op, v }});
      const t = this.track(op.trackId);
      if (!t) return;
      if (op.param === 'fader') t.faderDb = v;
      else if (op.param === 'pan') t.pan = v;
      else if (op.param === 'send') {{
        const s = t.sends.find((x) => x.index === op.key);
        if (s) s.db = v;
      }} else if (op.param === 'devParam') {{
        t.devices[op.key[0]].params[op.key[1]].v = v;
      }} else if (op.param === 'crossfader') {{
        this.S.session.crossfader = v;
      }}
    }},
    editCalls: [],
    edit(op, after, label) {{
      this.editCalls.push({{ op, after, label }});
      const t = this.track(op.trackId);
      if (t && (op.param === 'mute' || op.param === 'solo' || op.param === 'arm')) t[op.param] = after;
      return Promise.resolve();
    }},
    transportCalls: [],
    toggle() {{ this.transportCalls.push('play'); }},
    stop() {{ this.transportCalls.push('stop'); }},
    toggleRec() {{ this.transportCalls.push('rec'); }},
    toggleLoop() {{ this.transportCalls.push('loop'); }},
    toggleMetro() {{ this.transportCalls.push('metro'); }},
    locate(b) {{ this.transportCalls.push('locate:' + b); }},
    tempo: {{ tap() {{ global.HX.transportCalls.push('tap'); }} }},
    launchedScenes: [],
    launchScene(i) {{ this.launchedScenes.push(i); }},
    capturedNotes: [],
    captureMidi: {{
      noteOn(note, vel, ch) {{ global.HX.capturedNotes.push({{ on: true, note, vel, ch }}); }},
      noteOff(note, ch) {{ global.HX.capturedNotes.push({{ on: false, note, ch }}); }},
    }},
    djState: {{ washout: 0, activePads: {{}} }},
    djRenders: 0,
    renderDj() {{ this.djRenders += 1; }},
    djPushState() {{}},
  }};
}}

global.HX = makeHX();
const MIDI_MAP_SRC = fs.readFileSync({json.dumps(MIDI_MAP_JS)}, 'utf8');
eval(MIDI_MAP_SRC);
"""


class TestDawMidiMap(unittest.TestCase):
    def test_works_cleanly_without_web_midi_or_dom(self):
        out = _run_node(
            _base_harness(with_dom=False, with_midi=False)
            + """
(async () => {
  const ports = await HX.midiMap.init();
  HX.midiMap.setMapMode(true);
  const mapOn = HX.midiMap.isMapMode();
  HX.keyMap.setMode(true);
  const keyOn = HX.keyMap.isMode();
  const mapOffAfterKey = HX.midiMap.isMapMode();
  console.log(JSON.stringify({
    hasMidiMap: !!HX.midiMap,
    hasKeyMap: !!HX.keyMap,
    ports,
    mapOn,
    keyOn,
    mapOffAfterKey,
    surfaceCount: HX.midiMap.getSurfaces().length,
  }));
})();
"""
        )
        self.assertTrue(out["hasMidiMap"])
        self.assertTrue(out["hasKeyMap"])
        self.assertEqual(out["ports"], {"supported": False, "ready": False, "inputs": [], "outputs": []})
        self.assertTrue(out["mapOn"])
        self.assertTrue(out["keyOn"])
        self.assertFalse(out["mapOffAfterKey"])
        self.assertEqual(out["surfaceCount"], 6)

    def test_web_midi_ports_flags_notes_led_and_hotplug(self):
        out = _run_node(
            _base_harness(with_dom=True, with_midi=True)
            + """
(async () => {
  let now = 1000;
  HX.midiMap._setNowFn(() => now);
  const ports0 = await HX.midiMap.init();

  // Add a CC binding on ch 0 CC 7 -> t1 pan
  HX.midiMap.addBinding({
    type: 'cc', ch: 0, num: 7, targetKind: 'track', trackId: 't1', param: 'pan', label: 'Drums Pan', min: -1, max: 1,
  });

  const in1 = __midiAccess.inputs.get('in-1');
  const hadListenerInitially = typeof in1.onmidimessage === 'function';

  // Send Note On + Note Off on in-1 (track: true by default)
  in1.onmidimessage({ data: new Uint8Array([0x90, 60, 110]) });
  const ledOnAfterFirst = document.getElementById('midiLed').classList.contains('on');
  now = 1020; // within 80ms throttle window
  in1.onmidimessage({ data: new Uint8Array([0x80, 60, 0]) });

  // Disable remote on in-1; CC should be ignored while Note On still routes
  HX.midiMap.setPortFlag('input', 'in-1', 'remote', false);
  const savedPorts = JSON.parse(localStorage.getItem('hx.midi.ports'));
  in1.onmidimessage({ data: new Uint8Array([0xb0, 7, 127]) });
  const liveCountWhenRemoteOff = HX.liveCalls.length;

  in1.onmidimessage({ data: new Uint8Array([0x90, 64, 90]) });
  const notesCountAfterRemoteOff = HX.capturedNotes.length;

  // Disable all flags on in-1 -> listener detached
  HX.midiMap.setPortFlag('input', 'in-1', 'track', false);
  HX.midiMap.setPortFlag('input', 'in-1', 'sync', false);
  const listenerAfterAllOff = in1.onmidimessage;

  // Re-enable remote -> listener re-attached and CC dispatches
  HX.midiMap.setPortFlag('input', 'in-1', 'remote', true);
  const listenerAfterReenable = typeof in1.onmidimessage === 'function';
  now = 1200;
  in1.onmidimessage({ data: new Uint8Array([0xb0, 7, 127]) });
  const liveCountAfterReenable = HX.liveCalls.length;

  // Hot-plug a new input via onstatechange
  const in3 = { id: 'in-3', name: 'Push 3', manufacturer: 'Ableton', state: 'connected', connection: 'open', onmidimessage: null };
  __midiAccess.inputs.set('in-3', in3);
  __midiAccess.onstatechange();
  const hotplugAttached = typeof in3.onmidimessage === 'function';
  const portsAfterHotplug = HX.midiMap.getPorts();

  // Test captureMidi.recordNote fallback when noteOn/noteOff are absent
  const recorded = [];
  HX.captureMidi = { recordNote(rec) { recorded.push(rec); } };
  now = 2000;
  in3.onmidimessage({ data: new Uint8Array([0x91, 48, 100]) });
  now = 2400;
  in3.onmidimessage({ data: new Uint8Array([0x91, 48, 0]) }); // velocity 0 = Note Off

  const activityEvents = HX.events.filter((e) => e.ev === 'midi-activity');
  const noteEvents = HX.events.filter((e) => e.ev === 'midi-note');

  console.log(JSON.stringify({
    sysexOpt: __midiOpts,
    supported: ports0.supported,
    ready: ports0.ready,
    inputCount: ports0.inputs.length,
    outputCount: ports0.outputs.length,
    defaultFlags: { track: ports0.inputs[0].track, sync: ports0.inputs[0].sync, remote: ports0.inputs[0].remote },
    hadListenerInitially,
    ledOnAfterFirst,
    savedPortIn1: savedPorts['in-1'],
    liveCountWhenRemoteOff,
    notesCountAfterRemoteOff,
    listenerAfterAllOff,
    listenerAfterReenable,
    liveCountAfterReenable,
    hotplugAttached,
    hotplugInputCount: portsAfterHotplug.inputs.length,
    recorded,
    activityCount: activityEvents.length,
    firstActivity: activityEvents[0].data,
    noteEventCount: noteEvents.length,
    capturedNotes: HX.capturedNotes,
  }));
})();
"""
        )
        self.assertEqual(out["sysexOpt"], {"sysex": False})
        self.assertTrue(out["supported"])
        self.assertTrue(out["ready"])
        self.assertEqual(out["inputCount"], 2)
        self.assertEqual(out["outputCount"], 1)
        self.assertEqual(out["defaultFlags"], {"track": True, "sync": False, "remote": True})
        self.assertTrue(out["hadListenerInitially"])
        self.assertTrue(out["ledOnAfterFirst"])
        self.assertEqual(out["savedPortIn1"]["remote"], False)
        self.assertEqual(out["savedPortIn1"]["track"], True)
        self.assertEqual(out["liveCountWhenRemoteOff"], 0)
        self.assertEqual(out["notesCountAfterRemoteOff"], 3)
        self.assertIsNone(out["listenerAfterAllOff"])
        self.assertTrue(out["listenerAfterReenable"])
        self.assertEqual(out["liveCountAfterReenable"], 1)
        self.assertTrue(out["hotplugAttached"])
        self.assertEqual(out["hotplugInputCount"], 3)
        self.assertEqual(
            out["recorded"],
            [{"pitch": 48, "vel": 100, "ch": 1, "startMs": 2000, "endMs": 2400}],
        )
        self.assertGreaterEqual(out["activityCount"], 5)
        self.assertEqual(out["firstActivity"]["portName"], "Launchkey MK3")
        self.assertEqual(out["noteEventCount"], 5)
        self.assertEqual(
            out["capturedNotes"],
            [
                {"on": True, "note": 60, "vel": 110, "ch": 0},
                {"on": False, "note": 60, "ch": 0},
                {"on": True, "note": 64, "vel": 90, "ch": 0},
            ],
        )

    def test_control_surfaces_catalog_and_persistence(self):
        out = _run_node(
            _base_harness(with_dom=False, with_midi=False)
            + """
const catalog = HX.midiMap.CONTROL_SURFACES.slice();
const initial = HX.midiMap.getSurfaces();

HX.midiMap.setSurface(1, { surface: 'Ableton Push 2 / 3', inputId: 'in-1', outputId: 'out-1' });
HX.midiMap.setSurface(4, { surface: 'Mackie Control Universal (MCU)', inputId: 'in-2', outputId: 'out-2' });
HX.midiMap.setSurface(6, { surface: 'Arturia KeyLab', inputId: 'in-6', outputId: '' });

const rawStored = JSON.parse(localStorage.getItem('hx.midi.surfaces'));

// Simulate reload by re-evaluating midi_map.js against the same localStorage
eval(MIDI_MAP_SRC);
const reloaded = HX.midiMap.getSurfaces();

console.log(JSON.stringify({ catalog, initial, rawStored, reloaded }));
"""
        )
        expected_catalog = [
            "None",
            "Ableton Push 2 / 3",
            "Novation Launchpad Pro / X",
            "Akai APC40 mkII",
            "Mackie Control Universal (MCU)",
            "Akai MPK Mini / 249",
            "Arturia KeyLab",
            "Novation Launchkey",
            "Studio Keyboard Controller",
            "Generic MIDI Controller",
        ]
        self.assertEqual(out["catalog"], expected_catalog)
        self.assertEqual(len(out["initial"]), 6)
        self.assertEqual([s["slot"] for s in out["initial"]], [1, 2, 3, 4, 5, 6])
        self.assertEqual(out["rawStored"][0], {"slot": 1, "surface": "Ableton Push 2 / 3", "inputId": "in-1", "outputId": "out-1"})
        self.assertEqual(out["rawStored"][3], {"slot": 4, "surface": "Mackie Control Universal (MCU)", "inputId": "in-2", "outputId": "out-2"})
        self.assertEqual(out["rawStored"][5], {"slot": 6, "surface": "Arturia KeyLab", "inputId": "in-6", "outputId": ""})
        self.assertEqual(out["reloaded"], out["rawStored"])

    def test_takeover_modes_none_pickup_and_scale(self):
        out = _run_node(
            _base_harness(with_dom=False, with_midi=False)
            + """
// Bind CC 10 Ch 0 -> t1 pan (-1..+1). Pan=0.0 corresponds to norm=0.5.
HX.midiMap.addBinding({
  type: 'cc', ch: 0, num: 10, targetKind: 'track', trackId: 't1', param: 'pan', label: 'Drums Pan', min: -1, max: 1,
});
const port = { id: 'in-1', name: 'Controller' };
const sendCC = (v) => HX.midiMap.handleMidiMessage({ data: new Uint8Array([0xb0, 10, v]) }, port);

// 1. Mode 'none' -> immediate jump
HX.midiMap.setTakeoverMode('none');
HX.track('t1').pan = 0.0; // norm 0.5
sendCC(0); // jump to -1.0
const noneJump = HX.track('t1').pan;

// 2. Mode 'pickup' -> waits until CC crosses current value
HX.midiMap.setTakeoverMode('pickup');
HX.track('t1').pan = 0.0; // norm 0.5
HX.liveCalls.length = 0;
sendCC(10); // ~0.079 (< 0.5) -> blocked
sendCC(40); // ~0.315 (< 0.5) -> blocked
const blockedCalls = HX.liveCalls.length;
const panWhileBlocked = HX.track('t1').pan;
sendCC(70); // ~0.551 (crossed 0.5!) -> picked up
const callsAfterCross = HX.liveCalls.length;
const panAfterCross = HX.track('t1').pan;
sendCC(127); // already picked up -> follows to +1.0
const panAfterFollow = HX.track('t1').pan;

// External edit moves pan back to -0.8 (norm 0.1) while hardware is at 127 (1.0)
HX.track('t1').pan = -0.8;
const callsBeforeReArm = HX.liveCalls.length;
sendCC(100); // ~0.787 -> should NOT jump because pickup re-armed
const callsAfterExternalBlocked = HX.liveCalls.length;
sendCC(10); // ~0.079 -> crossed 0.1! -> picks up
const callsAfterRePickup = HX.liveCalls.length;

// 3. Mode 'scale' -> smoothly scales remaining CC travel to remaining param travel
HX.midiMap.setTakeoverMode('scale');
HX.track('t1').pan = 0.6; // norm 0.8 (remaining upward travel = 0.2)
HX.liveCalls.length = 0;
sendCC(20); // anchor at ccNorm ~= 0.1575 without jumping
const panAfterAnchor = HX.track('t1').pan;
sendCC(74); // ~halfway from 20 to 127 -> norm should move ~halfway from 0.8 to 1.0 (~0.90 -> pan ~0.80)
const panAfterMidScale = HX.track('t1').pan;
sendCC(127); // reaches top -> norm 1.0 -> pan +1.0
const panAfterTopScale = HX.track('t1').pan;

// Scale downward from pan=0.6 (norm 0.8) with CC anchored at 64 (~0.504)
HX.midiMap.setTakeoverMode('scale');
HX.track('t1').pan = 0.6;
sendCC(64);
sendCC(32); // halfway down from 64 to 0 -> norm halves from 0.8 to 0.4 -> pan -0.2
const panAfterDownMid = HX.track('t1').pan;
sendCC(0); // reaches bottom -> norm 0.0 -> pan -1.0
const panAfterDownZero = HX.track('t1').pan;

// Verify localStorage persistence of takeover mode
const storedTakeover = localStorage.getItem('hx.midi.takeover');
eval(MIDI_MAP_SRC);
const reloadedTakeover = HX.midiMap.getTakeoverMode();

console.log(JSON.stringify({
  noneJump,
  blockedCalls,
  panWhileBlocked,
  callsAfterCross,
  panAfterCross,
  panAfterFollow,
  externalBlocked: callsAfterExternalBlocked === callsBeforeReArm,
  rePickedUp: callsAfterRePickup === callsBeforeReArm + 1,
  panAfterAnchor,
  panAfterMidScale,
  panAfterTopScale,
  panAfterDownMid,
  panAfterDownZero,
  storedTakeover,
  reloadedTakeover,
}));
"""
        )
        self.assertAlmostEqual(out["noneJump"], -1.0, places=2)
        self.assertEqual(out["blockedCalls"], 0)
        self.assertAlmostEqual(out["panWhileBlocked"], 0.0, places=2)
        self.assertEqual(out["callsAfterCross"], 1)
        self.assertGreater(out["panAfterCross"], 0.0)
        self.assertAlmostEqual(out["panAfterFollow"], 1.0, places=2)
        self.assertTrue(out["externalBlocked"])
        self.assertTrue(out["rePickedUp"])
        self.assertAlmostEqual(out["panAfterAnchor"], 0.6, places=2)
        self.assertAlmostEqual(out["panAfterMidScale"], 0.8, delta=0.04)
        self.assertAlmostEqual(out["panAfterTopScale"], 1.0, places=2)
        self.assertAlmostEqual(out["panAfterDownMid"], -0.2, delta=0.05)
        self.assertAlmostEqual(out["panAfterDownZero"], -1.0, places=2)
        self.assertEqual(out["storedTakeover"], "scale")
        self.assertEqual(out["reloadedTakeover"], "scale")

    def test_all_six_absolute_and_relative_encoder_protocols(self):
        out = _run_node(
            _base_harness(with_dom=False, with_midi=False)
            + """
const M = HX.midiMap;
const port = { id: 'in-1', name: 'Push 3' };
const sendCC = (cc, val) => M.handleMidiMessage({ data: new Uint8Array([0xb0, cc, val]) }, port);

// 1. Unit check decodeRelativeDelta for all 4 relative modes
const decoded = {
  twos: [1, 5, 63, 0, 64, 127, 125, 65].map((v) => M.decodeRelativeDelta('rel_twos', v)),
  binoffset: [65, 68, 127, 64, 63, 60, 0].map((v) => M.decodeRelativeDelta('rel_binoffset', v)),
  signed: [1, 4, 63, 0, 64, 65, 68, 127].map((v) => M.decodeRelativeDelta('rel_signed', v)),
  signed2: [65, 68, 127, 0, 64, 1, 4, 63].map((v) => M.decodeRelativeDelta('rel_signed2', v)),
};

// 2. Absolute 7-bit ('abs') on devParam [0, 1000]
const bAbs = M.addBinding({
  type: 'cc', ch: 0, num: 10, mode: 'abs',
  targetKind: 'devParam', trackId: 't1', param: 'devParam', key: [0, 1], label: 'EQ Gain', min: 0, max: 1000,
});
sendCC(10, 0);
const abs0 = HX.track('t1').devices[0].params[1].v;
sendCC(10, 127);
const abs127 = HX.track('t1').devices[0].params[1].v;

// 3. Absolute 14-bit ('abs14') MSB CC 1 + LSB CC 33 on devParam [0, 1000]
M.addBinding({
  type: 'cc', ch: 0, num: 1, mode: 'abs14',
  targetKind: 'devParam', trackId: 't1', param: 'devParam', key: [0, 1], label: 'EQ Gain 14b', min: 0, max: 1000,
});
sendCC(1, 0); sendCC(33, 0);
const abs14Zero = HX.track('t1').devices[0].params[1].v;
sendCC(1, 64); // MSB=64, LSB=0 -> 8192/16383 * 1000
const abs14Msb64 = HX.track('t1').devices[0].params[1].v;
sendCC(33, 64); // LSB=64 -> 8256/16383 * 1000
const abs14Msb64Lsb64 = HX.track('t1').devices[0].params[1].v;
sendCC(1, 127); sendCC(33, 127); // 16383/16383 * 1000
const abs14Max = HX.track('t1').devices[0].params[1].v;
sendCC(1, 0); sendCC(33, 127); // 127/16383 * 1000
const abs14FineLow = HX.track('t1').devices[0].params[1].v;

// 4. Relative (2's Comp) with sensitivity 2.0 on t1 pan (-1..+1)
M.addBinding({
  type: 'cc', ch: 0, num: 21, mode: 'rel_twos', sensitivity: 2.0,
  targetKind: 'track', trackId: 't1', param: 'pan', label: 'Pan Twos', min: -1, max: 1,
});
HX.track('t1').pan = 0; // norm 0.5
sendCC(21, 5); // +5 steps * 2 / 127 -> norm +10/127 -> pan +20/127 ~= +0.1575
const relTwosUp = HX.track('t1').pan;
sendCC(21, 123); // -(128-123) = -5 steps -> back to 0
const relTwosDown = HX.track('t1').pan;

// 5. Relative (Bin Offset) on t1 pan
M.addBinding({
  type: 'cc', ch: 0, num: 22, mode: 'rel_binoffset', sensitivity: 1.0,
  targetKind: 'track', trackId: 't1', param: 'pan', label: 'Pan BinOffset', min: -1, max: 1,
});
HX.track('t1').pan = 0;
sendCC(22, 74); // +10 steps -> pan +20/127 ~= +0.1575
const relBinUp = HX.track('t1').pan;
sendCC(22, 54); // -10 steps -> pan 0
const relBinDown = HX.track('t1').pan;

// 6. Relative (Signed Bit) on t1 pan
M.addBinding({
  type: 'cc', ch: 0, num: 23, mode: 'rel_signed', sensitivity: 1.0,
  targetKind: 'track', trackId: 't1', param: 'pan', label: 'Pan Signed', min: -1, max: 1,
});
HX.track('t1').pan = 0;
sendCC(23, 10); // +10 -> pan +20/127
const relSignedUp = HX.track('t1').pan;
sendCC(23, 74); // -(74-64) = -10 -> pan 0
const relSignedDown = HX.track('t1').pan;

// 7. Relative (Signed Bit 2) on t1 pan
M.addBinding({
  type: 'cc', ch: 0, num: 24, mode: 'rel_signed2', sensitivity: 1.0,
  targetKind: 'track', trackId: 't1', param: 'pan', label: 'Pan Signed2', min: -1, max: 1,
});
HX.track('t1').pan = 0;
sendCC(24, 74); // +(74-64) = +10 -> pan +20/127
const relSigned2Up = HX.track('t1').pan;
sendCC(24, 10); // -10 -> pan 0
const relSigned2Down = HX.track('t1').pan;

// 8. Auto-detect endless encoder during MIDI Learn
const detectUnit = {
  twos: M.detectEncoderMode([1, 127]),
  binoffset: M.detectEncoderMode([63, 65]),
  signed: M.detectEncoderMode([1, 65]),
  singleAbs: M.detectEncoderMode([64]),
};
let now = 9000;
M._setNowFn(() => now);
M.setMapMode(true);
// Simulate an endless encoder sending 127 just before arming, then 1 right after arming
sendCC(90, 127);
now = 9100;
M.armLearn({ targetKind: 'track', trackId: 't2', param: 'pan', label: 'Keys Pan', min: -1, max: 1 });
const learnRes = sendCC(90, 1);
M.setMapMode(false);

console.log(JSON.stringify({
  decoded,
  abs0, abs127,
  abs14Zero, abs14Msb64, abs14Msb64Lsb64, abs14Max, abs14FineLow,
  relTwosUp, relTwosDown,
  relBinUp, relBinDown,
  relSignedUp, relSignedDown,
  relSigned2Up, relSigned2Down,
  detectUnit,
  autoLearnedMode: learnRes.learned.mode,
}));
"""
        )
        self.assertEqual(out["decoded"]["twos"], [1, 5, 63, 0, 0, -1, -3, -63])
        self.assertEqual(out["decoded"]["binoffset"], [1, 4, 63, 0, -1, -4, -64])
        self.assertEqual(out["decoded"]["signed"], [1, 4, 63, 0, 0, -1, -4, -63])
        self.assertEqual(out["decoded"]["signed2"], [1, 4, 63, 0, 0, -1, -4, -63])

        self.assertAlmostEqual(out["abs0"], 0.0, places=3)
        self.assertAlmostEqual(out["abs127"], 1000.0, places=3)

        self.assertAlmostEqual(out["abs14Zero"], 0.0, places=3)
        self.assertAlmostEqual(out["abs14Msb64"], (8192 / 16383) * 1000, places=3)
        self.assertAlmostEqual(out["abs14Msb64Lsb64"], (8256 / 16383) * 1000, places=3)
        self.assertAlmostEqual(out["abs14Max"], 1000.0, places=3)
        self.assertAlmostEqual(out["abs14FineLow"], (127 / 16383) * 1000, places=3)

        expected_step = 20 / 127
        self.assertAlmostEqual(out["relTwosUp"], expected_step, places=3)
        self.assertAlmostEqual(out["relTwosDown"], 0.0, places=3)
        self.assertAlmostEqual(out["relBinUp"], expected_step, places=3)
        self.assertAlmostEqual(out["relBinDown"], 0.0, places=3)
        self.assertAlmostEqual(out["relSignedUp"], expected_step, places=3)
        self.assertAlmostEqual(out["relSignedDown"], 0.0, places=3)
        self.assertAlmostEqual(out["relSigned2Up"], expected_step, places=3)
        self.assertAlmostEqual(out["relSigned2Down"], 0.0, places=3)

        self.assertEqual(out["detectUnit"], {"twos": "rel_twos", "binoffset": "rel_binoffset", "signed": "rel_signed", "singleAbs": None})
        self.assertEqual(out["autoLearnedMode"], "rel_twos")

    def test_per_mapping_min_max_inverted_range_and_multi_target_macros(self):
        out = _run_node(
            _base_harness(with_dom=False, with_midi=False)
            + """
const M = HX.midiMap;
const port = { id: 'in-1', name: 'Macro Knob' };
const sendCC = (cc, val) => M.handleMidiMessage({ data: new Uint8Array([0xb0, cc, val]) }, port);

// Bind the SAME CC 74 Ch 0 to TWO different targets simultaneously!
const b1 = M.addBinding({
  type: 'cc', ch: 0, num: 74, mode: 'abs', rangeMin: 0.25, rangeMax: 0.75,
  targetKind: 'track', trackId: 't1', param: 'pan', label: 'Drums Pan', min: -1, max: 1,
});
const b2 = M.addBinding({
  type: 'cc', ch: 0, num: 74, mode: 'abs', rangeMin: 0.0, rangeMax: 1.0,
  targetKind: 'track', trackId: 't2', param: 'pan', label: 'Keys Pan', min: -1, max: 1,
});

// Invert Target 2 so turning knob UP sweeps Keys Pan DOWN (+1 -> -1)
const b2Inverted = M.invertRange(b2.id);

// Re-adding the exact same (ch, cc, target) updates rather than duplicating
M.addBinding({
  type: 'cc', ch: 0, num: 74, mode: 'abs', rangeMin: 0.25, rangeMax: 0.75,
  targetKind: 'track', trackId: 't1', param: 'pan', label: 'Drums Pan', min: -1, max: 1,
});
const bindingCount = M.listBindings().length;

// Sweep CC 74 from 0 -> 127: t1 goes -0.5 -> +0.5 while t2 goes +1.0 -> -1.0 simultaneously!
sendCC(74, 0);
const atZero = { t1: HX.track('t1').pan, t2: HX.track('t2').pan };
sendCC(74, 127);
const atMax = { t1: HX.track('t1').pan, t2: HX.track('t2').pan };

// Inverted range with Relative encoder: turning clockwise (+10) sweeps param DOWN
const bRelInv = M.addBinding({
  type: 'cc', ch: 0, num: 75, mode: 'rel_twos', rangeMin: 1.0, rangeMax: 0.0,
  targetKind: 'track', trackId: 't2', param: 'pan', label: 'Keys Rel Inv', min: -1, max: 1,
});
HX.track('t2').pan = 0.0; // norm 0.5
sendCC(75, 10); // +10 clockwise -> norm moves down by 10/127 -> pan -20/127
const relInvAfterCw = HX.track('t2').pan;

// Verify rangeMin/rangeMax/mode persist across reload
eval(MIDI_MAP_SRC);
const reloaded = HX.midiMap.listBindings();
const reloadedB2 = reloaded.find((x) => x.trackId === 't2' && x.num === 74);

console.log(JSON.stringify({
  bindingCount,
  b2InvertedRange: [b2Inverted.rangeMin, b2Inverted.rangeMax],
  atZero,
  atMax,
  relInvAfterCw,
  reloadedCount: reloaded.length,
  reloadedB2Range: [reloadedB2.rangeMin, reloadedB2.rangeMax],
}));
"""
        )
        self.assertEqual(out["bindingCount"], 2)
        self.assertEqual(out["b2InvertedRange"], [1.0, 0.0])
        self.assertAlmostEqual(out["atZero"]["t1"], -0.5, places=3)
        self.assertAlmostEqual(out["atZero"]["t2"], 1.0, places=3)
        self.assertAlmostEqual(out["atMax"]["t1"], 0.5, places=3)
        self.assertAlmostEqual(out["atMax"]["t2"], -1.0, places=3)
        self.assertAlmostEqual(out["relInvAfterCw"], -(20 / 127), places=3)
        self.assertEqual(out["reloadedCount"], 3)
        self.assertEqual(out["reloadedB2Range"], [1.0, 0.0])

    def test_toggle_vs_momentary_note_and_cc_buttons(self):
        out = _run_node(
            _base_harness(with_dom=False, with_midi=False)
            + """
const M = HX.midiMap;
const port = { id: 'in-1', name: 'Launchpad' };
const send = (s, d1, d2) => M.handleMidiMessage({ data: new Uint8Array([s, d1, d2]) }, port);

// 1. Note Toggle with velocity threshold = 50 -> t1 mute
M.addBinding({
  type: 'note', ch: 0, num: 48, mode: 'toggle', velThreshold: 50,
  targetKind: 'track', trackId: 't1', param: 'mute', label: 'Drums Mute',
});
send(0x90, 48, 30); // below threshold -> ignored
const muteBelowThresh = HX.track('t1').mute;
send(0x90, 48, 100); // toggles ON
const muteAfterOn1 = HX.track('t1').mute;
send(0x80, 48, 0); // Note Off -> ignored in toggle mode
const muteAfterOff1 = HX.track('t1').mute;
send(0x90, 48, 100); // toggles OFF
const muteAfterOn2 = HX.track('t1').mute;

// 2. Note Momentary -> t1 solo
M.addBinding({
  type: 'note', ch: 0, num: 49, mode: 'momentary',
  targetKind: 'track', trackId: 't1', param: 'solo', label: 'Drums Solo',
});
send(0x90, 49, 100); // pressed -> true
const soloPressed = HX.track('t1').solo;
send(0x80, 49, 0); // released -> false
const soloReleased = HX.track('t1').solo;
send(0x90, 49, 100); // pressed -> true
send(0x90, 49, 0); // vel=0 Note Off -> false
const soloReleasedVel0 = HX.track('t1').solo;

// 3. CC Toggle -> t2 mute
M.addBinding({
  type: 'cc', ch: 0, num: 80, mode: 'toggle',
  targetKind: 'track', trackId: 't2', param: 'mute', label: 'Keys Mute',
});
send(0xb0, 80, 127); // rising edge -> true
const ccToggle1 = HX.track('t2').mute;
send(0xb0, 80, 127); // still held >= 64 -> no double-toggle
const ccToggleStillHeld = HX.track('t2').mute;
send(0xb0, 80, 0); // release -> stays true
const ccToggleReleased = HX.track('t2').mute;
send(0xb0, 80, 127); // second press -> toggles false
const ccToggle2 = HX.track('t2').mute;

// 4. CC Momentary -> t2 arm
M.addBinding({
  type: 'cc', ch: 0, num: 81, mode: 'momentary',
  targetKind: 'track', trackId: 't2', param: 'arm', label: 'Keys Arm',
});
send(0xb0, 81, 64); // >= 64 -> true
const ccMomOn = HX.track('t2').arm;
send(0xb0, 81, 63); // < 64 -> false
const ccMomOff = HX.track('t2').arm;

console.log(JSON.stringify({
  muteBelowThresh, muteAfterOn1, muteAfterOff1, muteAfterOn2,
  soloPressed, soloReleased, soloReleasedVel0,
  ccToggle1, ccToggleStillHeld, ccToggleReleased, ccToggle2,
  ccMomOn, ccMomOff,
}));
"""
        )
        self.assertFalse(out["muteBelowThresh"])
        self.assertTrue(out["muteAfterOn1"])
        self.assertTrue(out["muteAfterOff1"])
        self.assertFalse(out["muteAfterOn2"])

        self.assertTrue(out["soloPressed"])
        self.assertFalse(out["soloReleased"])
        self.assertFalse(out["soloReleasedVel0"])

        self.assertTrue(out["ccToggle1"])
        self.assertTrue(out["ccToggleStillHeld"])
        self.assertTrue(out["ccToggleReleased"])
        self.assertFalse(out["ccToggle2"])

        self.assertTrue(out["ccMomOn"])
        self.assertFalse(out["ccMomOff"])

    def test_a_low_latency_button_turns_the_real_mode_on_and_off(self):
        """It changed only a flag of the page: the plug-ins stayed on and the engine was never told."""
        out = _run_node(
            _base_harness(with_dom=False, with_midi=False)
            + "eval(fs.readFileSync(" + json.dumps(str(ROOT / "js/low_latency.js")) + ", 'utf8'));"
            + """
const M = HX.midiMap, LL = HX.lowLatency, t = HX.track('t1');
t.real = true; t.devices = [{ index: 0, name: 'Linear Phase EQ', on: true, enabled: true, real: true }];
const sent = [];
HX.mcp = { connected: true, has: () => true, tools: [], call: async (n, a) => { sent.push(n); return {}; } };
const send = (s, d1, d2) => M.handleMidiMessage({ data: new Uint8Array([s, d1, d2]) }, { id: 'in-1', name: 'Launchpad' });
const rest = () => new Promise((r) => setTimeout(r, 60));
(async () => {
  const seen = [];
  M.addBinding({ type: 'note', ch: 0, num: 50, mode: 'toggle', targetKind: 'action', param: 'lowLatency', label: 'Low Latency' });
  for (let i = 0; i < 2; i++) { send(0x90, 50, 100); await rest(); seen.push([LL.state.enabled, t.devices[0].on]); }
  M.addBinding({ type: 'note', ch: 0, num: 51, mode: 'momentary', targetKind: 'action', param: 'lowLatency', label: 'Low Latency' });
  send(0x90, 51, 100); await rest(); seen.push([LL.state.enabled, t.devices[0].on]);
  send(0x80, 51, 0); await rest(); seen.push([LL.state.enabled, t.devices[0].on]);
  console.log(JSON.stringify({ seen, told: sent.length > 0 }));
})();
"""
        )
        self.assertEqual(out["seen"], [[True, False], [False, True], [True, False], [False, True]])
        self.assertTrue(out["told"])

    def test_mapping_browser_panel_dom_and_badges(self):
        out = _run_node(
            _base_harness(with_dom=True, with_midi=False)
            + """
const strip = makeEl({ classes: ['strip'], attrs: { 'aria-label': 'Drums' } });
const fader = makeEl({ classes: ['fader'] });
strip.appendChild(fader);
document.body.appendChild(strip);

const btnPlay = makeEl({ tagName: 'BUTTON', id: 'btnPlay' });
document.body.appendChild(btnPlay);

const port = { id: 'in-1', name: 'Push 3' };
const mkClick = (target) => ({ target, preventDefault() {}, stopPropagation() {}, stopImmediatePropagation() {} });

// Enter MIDI Map Mode -> panel renders automatically
HX.midiMap.setMapMode(true);
const panelOnOpen = document.getElementById('hxMappingPanel');
const stylesInjected = !!document.getElementById('hxMidiMapStyles');

// Learn CC 74 -> Drums Volume
HX.midiMap.handleDocumentClick(mkClick(fader));
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0xb0, 74, 64]) }, port);

const panelAfterLearn = document.getElementById('hxMappingPanel');
const headers = panelAfterLearn.querySelectorAll('th').map((el) => el.textContent);
const modeSel = panelAfterLearn.querySelector('.hx-map-mode-sel');
const modeOptions = modeSel.querySelectorAll('option').map((el) => el.value);
const faderBadge = fader.querySelector('.hx-map-badge');
const faderBadgeText = faderBadge ? faderBadge.textContent : null;

// Clicking inside panel does NOT arm learn
const panelClickHandled = HX.midiMap.handleDocumentClick(mkClick(modeSel));

// Use UI controls in panel: switch mode -> rel_twos, change Min/Max -> 20%..80%, click Invert -> 80%..20%
modeSel.value = 'rel_twos';
modeSel.dispatchEvent({ type: 'change', target: modeSel });
const panel2 = document.getElementById('hxMappingPanel');
const minInp = panel2.querySelector('.hx-map-min');
minInp.value = '20';
minInp.dispatchEvent({ type: 'change', target: minInp });
const panel3 = document.getElementById('hxMappingPanel');
const maxInp = panel3.querySelector('.hx-map-max');
maxInp.value = '80';
maxInp.dispatchEvent({ type: 'change', target: maxInp });
const panel4 = document.getElementById('hxMappingPanel');
panel4.querySelector('.hx-map-invert').click();

const bindingAfterPanelEdits = HX.midiMap.listBindings()[0];

// Switch Takeover Mode from panel footer
const panel5 = document.getElementById('hxMappingPanel');
const tkSel = panel5.querySelector('.hx-map-takeover');
tkSel.value = 'pickup';
tkSel.dispatchEvent({ type: 'change', target: tkSel });
const takeoverAfterSel = HX.midiMap.getTakeoverMode();

// Delete binding via × button
const panel6 = document.getElementById('hxMappingPanel');
panel6.querySelector('.hx-map-del').click();
const countAfterDel = HX.midiMap.listBindings().length;

// Close via Done (⌘M) button
const panel7 = document.getElementById('hxMappingPanel');
panel7.querySelector('.hx-map-done').click();
const panelAfterDone = document.getElementById('hxMappingPanel');
const badgeAfterDone = fader.querySelector('.hx-map-badge');

// Key Map Mode Browser & live badge
HX.keyMap.setMode(true);
HX.keyMap.handleDocumentClick(mkClick(btnPlay));
HX.keyMap.handleKeyDown({ key: 'q', metaKey: false, ctrlKey: false, altKey: false, repeat: false, target: { tagName: 'DIV' }, preventDefault() {}, stopImmediatePropagation() {} });
const keyPanel = document.getElementById('hxMappingPanel');
const keyPanelKind = keyPanel ? keyPanel.getAttribute('data-map-kind') : null;
const keyHeaders = keyPanel ? keyPanel.querySelectorAll('th').map((el) => el.textContent) : [];
const playBadge = btnPlay.querySelector('.hx-map-badge');
const playBadgeText = playBadge ? playBadge.textContent : null;
keyPanel.querySelector('.hx-map-done').click();
const keyPanelAfterDone = document.getElementById('hxMappingPanel');

console.log(JSON.stringify({
  hasPanelOnOpen: !!panelOnOpen,
  stylesInjected,
  headers,
  modeOptions,
  faderBadgeText,
  panelClickHandled,
  editedMode: bindingAfterPanelEdits.mode,
  editedRange: [bindingAfterPanelEdits.rangeMin, bindingAfterPanelEdits.rangeMax],
  takeoverAfterSel,
  countAfterDel,
  panelRemovedAfterDone: !panelAfterDone,
  badgeRemovedAfterDone: !badgeAfterDone,
  keyPanelKind,
  keyHeaders,
  playBadgeText,
  keyPanelRemovedAfterDone: !keyPanelAfterDone,
}));
"""
        )
        self.assertTrue(out["hasPanelOnOpen"])
        self.assertTrue(out["stylesInjected"])
        self.assertEqual(out["headers"], ["Ch / CC", "Target", "Mode", "Min %", "Max %", "⇄", "×"])
        self.assertEqual(
            out["modeOptions"],
            ["abs", "abs14", "rel_twos", "rel_binoffset", "rel_signed", "rel_signed2", "toggle", "momentary"],
        )
        self.assertEqual(out["faderBadgeText"], "CC 74")
        self.assertFalse(out["panelClickHandled"])
        self.assertEqual(out["editedMode"], "rel_twos")
        self.assertEqual(out["editedRange"], [0.8, 0.2])
        self.assertEqual(out["takeoverAfterSel"], "pickup")
        self.assertEqual(out["countAfterDel"], 0)
        self.assertTrue(out["panelRemovedAfterDone"])
        self.assertTrue(out["badgeRemovedAfterDone"])
        self.assertEqual(out["keyPanelKind"], "key")
        self.assertEqual(out["keyHeaders"], ["Key", "Target", "×"])
        self.assertEqual(out["playBadgeText"], "Key Q")
        self.assertTrue(out["keyPanelRemovedAfterDone"])

    def test_midi_map_learn_dom_targets_and_dispatch(self):
        out = _run_node(
            _base_harness(with_dom=True, with_midi=False)
            + """
// Build mock mixer strip, transport buttons, and device knob
const strip = makeEl({ classes: ['strip'], attrs: { 'aria-label': 'Drums' } });
const fader = makeEl({ classes: ['fader'] });
const muteBtn = makeEl({ tagName: 'BUTTON', classes: ['tog', 'm'] });
const soloBtn = makeEl({ tagName: 'BUTTON', classes: ['tog', 's'] });
const armBtn = makeEl({ tagName: 'BUTTON', classes: ['tog', 'r'] });
strip.appendChild(fader);
strip.appendChild(muteBtn);
strip.appendChild(soloBtn);
strip.appendChild(armBtn);
document.body.appendChild(strip);

const btnPlay = makeEl({ tagName: 'BUTTON', id: 'btnPlay' });
const btnTap = makeEl({ tagName: 'BUTTON', id: 'btnTap' });
const devKnob = makeEl({ classes: ['knob'], attrs: { 'data-track-id': 't1', 'data-dev-idx': '0', 'data-param-idx': '0' } });
document.body.appendChild(btnPlay);
document.body.appendChild(btnTap);
document.body.appendChild(devKnob);

const mkClick = (target) => ({
  target,
  prevented: false,
  stopped: false,
  preventDefault() { this.prevented = true; },
  stopPropagation() { this.stopped = true; },
  stopImmediatePropagation() { this.stopped = true; },
});
const port = { id: 'in-1', name: 'MPK' };

// Enter MIDI Map Mode
HX.midiMap.setMapMode(true);
const bodyHasClass = document.body.classList.contains('midi-map-mode');

// 1. Click fader -> arms learn -> send CC 1 Ch 0 -> binds Drums Volume
const c1 = mkClick(fader);
HX.midiMap.handleDocumentClick(c1);
const pendingAfterFader = HX.midiMap.getPendingTarget();
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0xb0, 1, 64]) }, port);
const faderMappedClass = fader.classList.contains('midi-mapped');

// 2. Click mute -> send Note 36 Ch 0 -> binds Drums Mute
HX.midiMap.handleDocumentClick(mkClick(muteBtn));
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0x90, 36, 127]) }, port);

// 3. Click play -> send Note 37 Ch 0 -> binds Transport Play
HX.midiMap.handleDocumentClick(mkClick(btnPlay));
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0x90, 37, 100]) }, port);

// 4. Click tap -> send CC 64 Ch 0 -> binds Tap Tempo
HX.midiMap.handleDocumentClick(mkClick(btnTap));
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0xb0, 64, 127]) }, port);

// 5. Click device knob -> send CC 20 Ch 0 -> binds EQ Eight Freq
HX.midiMap.handleDocumentClick(mkClick(devKnob));
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0xb0, 20, 64]) }, port);

// Exit MIDI Map Mode
HX.midiMap.setMapMode(false);
const bodyClassCleared = !document.body.classList.contains('midi-map-mode');

const bindingsBefore = HX.midiMap.listBindings();

// Dispatch incoming messages!
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0xb0, 1, 127]) }, port); // fader -> +6.0 dB
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0x90, 36, 100]) }, port); // mute -> true
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0x80, 36, 0]) }, port); // note off -> ignored
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0x90, 37, 100]) }, port); // play
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0xb0, 64, 127]) }, port); // tap
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0xb0, 64, 0]) }, port); // tap release -> ignored
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0xb0, 20, 127]) }, port); // devParam -> 20000

const faderDb = HX.track('t1').faderDb;
const muteState = HX.track('t1').mute;
const freqVal = HX.track('t1').devices[0].params[0].v;
const transportCalls = HX.transportCalls.slice();
const editParams = HX.editCalls.map((c) => ({ param: c.op.param, after: c.after }));

// Test persistence & remove/clear
const persistedCount = JSON.parse(localStorage.getItem('hx.midi.bindings')).length;
const removed = HX.midiMap.removeBinding(bindingsBefore[0].id);
const afterRemoveCount = HX.midiMap.listBindings().length;
HX.midiMap.clearBindings();
const afterClearCount = HX.midiMap.listBindings().length;

console.log(JSON.stringify({
  bodyHasClass,
  clickPrevented: c1.prevented,
  pendingAfterFader,
  faderMappedClass,
  bodyClassCleared,
  bindingCount: bindingsBefore.length,
  bindingSummaries: bindingsBefore.map((b) => ({ type: b.type, ch: b.ch, num: b.num, targetKind: b.targetKind, trackId: b.trackId, param: b.param })),
  faderDb,
  muteState,
  freqVal,
  transportCalls,
  editParams,
  persistedCount,
  removed,
  afterRemoveCount,
  afterClearCount,
}));
"""
        )
        self.assertTrue(out["bodyHasClass"])
        self.assertTrue(out["clickPrevented"])
        self.assertEqual(out["pendingAfterFader"]["param"], "fader")
        self.assertEqual(out["pendingAfterFader"]["trackId"], "t1")
        self.assertTrue(out["faderMappedClass"])
        self.assertTrue(out["bodyClassCleared"])
        self.assertEqual(out["bindingCount"], 5)
        self.assertAlmostEqual(out["faderDb"], 6.0, places=1)
        self.assertTrue(out["muteState"])
        self.assertAlmostEqual(out["freqVal"], 20000.0, places=1)
        self.assertEqual(out["transportCalls"], ["play", "tap"])
        self.assertEqual(out["editParams"], [{"param": "mute", "after": True}])
        self.assertEqual(out["persistedCount"], 5)
        self.assertTrue(out["removed"])
        self.assertEqual(out["afterRemoveCount"], 4)
        self.assertEqual(out["afterClearCount"], 0)

    def test_key_map_learn_dispatch_and_input_guards(self):
        out = _run_node(
            _base_harness(with_dom=True, with_midi=False)
            + """
const strip = makeEl({ classes: ['strip'], attrs: { 'aria-label': 'Drums' } });
const soloBtn = makeEl({ tagName: 'BUTTON', classes: ['tog', 's'] });
strip.appendChild(soloBtn);
document.body.appendChild(strip);

const btnLoop = makeEl({ tagName: 'BUTTON', id: 'btnLoop' });
const sceneBtn = makeEl({ tagName: 'BUTTON', classes: ['scene-btn'], attrs: { 'data-scene': '2' } });
const lowLatBtn = document.getElementById('btnLowLatency');
document.body.appendChild(btnLoop);
document.body.appendChild(sceneBtn);

const mkClick = (target) => ({
  target,
  preventDefault() {},
  stopPropagation() {},
  stopImmediatePropagation() {},
});
const mkKey = (key, extra) => Object.assign({
  key,
  metaKey: false,
  ctrlKey: false,
  altKey: false,
  repeat: false,
  target: { tagName: 'DIV' },
  prevented: false,
  preventDefault() { this.prevented = true; },
  stopImmediatePropagation() {},
}, extra || {});

HX.keyMap.setMode(true);
const bodyHasKeyClass = document.body.classList.contains('key-map-mode');

// Arm solo -> press modifier 'Shift' (ignored) -> press 'q' (binds)
HX.keyMap.handleDocumentClick(mkClick(soloBtn));
const shiftHandled = HX.keyMap.handleKeyDown(mkKey('Shift'));
const qLearnHandled = HX.keyMap.handleKeyDown(mkKey('q'));

// Arm loop -> press 'l'
HX.keyMap.handleDocumentClick(mkClick(btnLoop));
HX.keyMap.handleKeyDown(mkKey('l'));

// Arm scene 2 -> press '3'
HX.keyMap.handleDocumentClick(mkClick(sceneBtn));
HX.keyMap.handleKeyDown(mkKey('3'));

// Arm low-latency -> press 'y'
HX.keyMap.handleDocumentClick(mkClick(lowLatBtn));
HX.keyMap.handleKeyDown(mkKey('y'));

// Exit via Escape
const escHandled = HX.keyMap.handleKeyDown(mkKey('Escape'));
const modeAfterEsc = HX.keyMap.isMode();
const bodyCleared = !document.body.classList.contains('key-map-mode');

// Guard: typing in INPUT should NOT trigger mapped key
const inputHandled = HX.keyMap.handleKeyDown(mkKey('q', { target: { tagName: 'INPUT' } }));
// Guard: modal open should NOT trigger mapped key
HX._modal = true;
const modalHandled = HX.keyMap.handleKeyDown(mkKey('q'));
HX._modal = false;

// Dispatch mapped keys!
const qDisp = HX.keyMap.handleKeyDown(mkKey('q'));
const lDisp = HX.keyMap.handleKeyDown(mkKey('l'));
const sDisp = HX.keyMap.handleKeyDown(mkKey('3'));
const yDisp = HX.keyMap.handleKeyDown(mkKey('y'));

// Persistence check across reload
const storedKeys = JSON.parse(localStorage.getItem('hx.key.bindings'));
eval(MIDI_MAP_SRC);
const reloadedKeys = HX.keyMap.listBindings();
const removedOne = HX.keyMap.removeBinding(reloadedKeys[0].id);
const countAfterRemove = HX.keyMap.listBindings().length;
HX.keyMap.clearBindings();
const countAfterClear = HX.keyMap.listBindings().length;

console.log(JSON.stringify({
  bodyHasKeyClass,
  shiftHandled,
  qLearnHandled,
  escHandled,
  modeAfterEsc,
  bodyCleared,
  inputHandled,
  modalHandled,
  qDisp,
  lDisp,
  sDisp,
  yDisp,
  drumsSolo: HX.track('t1').solo,
  transportCalls: HX.transportCalls,
  launchedScenes: HX.launchedScenes,
  lowLatency: HX.S.ui.lowLatency,
  storedCount: storedKeys.length,
  reloadedCount: reloadedKeys.length,
  removedOne,
  countAfterRemove,
  countAfterClear,
}));
"""
        )
        self.assertTrue(out["bodyHasKeyClass"])
        self.assertFalse(out["shiftHandled"])
        self.assertTrue(out["qLearnHandled"])
        self.assertTrue(out["escHandled"])
        self.assertFalse(out["modeAfterEsc"])
        self.assertTrue(out["bodyCleared"])
        self.assertFalse(out["inputHandled"])
        self.assertFalse(out["modalHandled"])
        self.assertTrue(out["qDisp"])
        self.assertTrue(out["lDisp"])
        self.assertTrue(out["sDisp"])
        self.assertTrue(out["yDisp"])
        self.assertTrue(out["drumsSolo"])
        self.assertEqual(out["transportCalls"], ["loop"])
        self.assertEqual(out["launchedScenes"], [2])
        self.assertTrue(out["lowLatency"])
        self.assertEqual(out["storedCount"], 4)
        self.assertEqual(out["reloadedCount"], 4)
        self.assertTrue(out["removedOne"])
        self.assertEqual(out["countAfterRemove"], 3)
        self.assertEqual(out["countAfterClear"], 0)

    def test_additional_targets_dj_sends_data_midi_target_and_led_throttle(self):
        out = _run_node(
            _base_harness(with_dom=True, with_midi=False)
            + """
let now = 5000;
HX.midiMap._setNowFn(() => now);

// Build mock send knob, pan knob, dj knob, and explicit [data-midi-target]
const strip = makeEl({ classes: ['strip'], attrs: { 'aria-label': 'Drums' } });
const sendsWrap = makeEl({ classes: ['s-sends'] });
const sendKnob = makeEl({ classes: ['knob', 'sm'] });
const panKnob = makeEl({ classes: ['knob', 'sm', 'bi'] });
sendsWrap.appendChild(sendKnob);
sendsWrap.appendChild(panKnob);
strip.appendChild(sendsWrap);
document.body.appendChild(strip);

const djKnob = makeEl({ classes: ['dj-knob'], attrs: { 'data-learn': 'washout' } });
const explicitRec = makeEl({ tagName: 'BUTTON', attrs: { 'data-midi-target': 'transport:rec', 'data-label': 'Custom Rec' } });
document.body.appendChild(djKnob);
document.body.appendChild(explicitRec);

const mkClick = (target) => ({ target, preventDefault() {}, stopPropagation() {}, stopImmediatePropagation() {} });
const port = { id: 'in-1', name: 'Launchpad' };

HX.midiMap.setMapMode(true);
// Learn send knob -> CC 30
HX.midiMap.handleDocumentClick(mkClick(sendKnob));
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0xb0, 30, 0]) }, port);
// Learn DJ knob -> CC 31
HX.midiMap.handleDocumentClick(mkClick(djKnob));
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0xb0, 31, 0]) }, port);
// Learn explicit [data-midi-target] -> Note 40
HX.midiMap.handleDocumentClick(mkClick(explicitRec));
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0x90, 40, 127]) }, port);
HX.midiMap.setMapMode(false);

// Dispatch send, dj, explicit rec
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0xb0, 30, 127]) }, port);
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0xb0, 31, 64]) }, port);
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0x90, 40, 100]) }, port);

// Test LED 80ms throttle: count classList.add('on') calls on #midiLed
const led = document.getElementById('midiLed');
let addCount = 0;
const origAdd = led.classList.add.bind(led.classList);
led.classList.add = (...xs) => { if (xs.includes('on')) addCount += 1; return origAdd(...xs); };
now = 6000;
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0xb0, 99, 10]) }, port); // triggers
now = 6030;
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0xb0, 99, 20]) }, port); // throttled (<80ms)
now = 6079;
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0xb0, 99, 30]) }, port); // throttled (<80ms)
now = 6080;
HX.midiMap.handleMidiMessage({ data: new Uint8Array([0xb0, 99, 40]) }, port); // triggers (>=80ms)

// Invalid takeover mode throws
let invalidTakeoverThrew = false;
try { HX.midiMap.setTakeoverMode('bogus'); } catch (_) { invalidTakeoverThrew = true; }

console.log(JSON.stringify({
  sendDb: HX.track('t1').sends[0].db,
  djWashout: HX.djState.washout,
  djRenders: HX.djRenders,
  transportCalls: HX.transportCalls,
  ledAddCount: addCount,
  invalidTakeoverThrew,
}));
"""
        )
        self.assertAlmostEqual(out["sendDb"], 6.0, places=1)
        self.assertAlmostEqual(out["djWashout"], 0.5, delta=0.02)
        self.assertGreaterEqual(out["djRenders"], 1)
        self.assertEqual(out["transportCalls"], ["rec"])
        self.assertEqual(out["ledAddCount"], 2)
        self.assertTrue(out["invalidTakeoverThrew"])


    def test_push3_preset_channel_one_scenes_encoders_transport(self):
        out = _run_node(
            _base_harness(with_dom=True, with_midi=False)
            + """
const M = HX.midiMap;
const port = { id: 'in-p3', name: 'Ableton Push 3 User Port' };
const scenes = [];
HX.launchScene = (n) => scenes.push(n);
HX.stopAllClips = () => HX.transportCalls.push('stopAll');
HX.djState = HX.djState || {};
HX.djState.filter_pos = 0; HX.djState.washout = 0;
M.addBinding({ type: 'cc', ch: 0, num: 85, targetKind: 'transport', param: 'metro', label: 'Mine', mode: 'toggle' });
M.applyPush3Preset();
const n1 = M.listBindings().filter((b) => b.label.startsWith('Push 3 ')).length;
M.applyPush3Preset();                                  // again: replaces its own, never doubles
const all = M.listBindings();
const n2 = all.filter((b) => b.label.startsWith('Push 3 ')).length;
const send = (s, d1, d2) => M.handleMidiMessage({ data: new Uint8Array([s, d1, d2]) }, port);
send(0xb0, 43, 127);                                   // top scene button, channel 1 -> scene 1
send(0x90, 92, 100);                                   // pad top row first -> scene 1
send(0x90, 84, 100);                                   // pad second row first -> scene 9
send(0xb1, 43, 127);                                   // channel 2: not Push 3 -> nothing
send(0xb0, 73, 5); send(0xb0, 73, 5);                  // encoder 3 up (two's complement) -> washout rises
const wUp = HX.djState.washout;
send(0xb0, 73, 123);                                   // -5 -> back down
send(0xb0, 29, 127);                                   // Stop Clip -> stop all clips
console.log(JSON.stringify({ n1, n2, chans: Array.from(new Set(all.filter((b) => b.label.startsWith('Push 3 ')).map((b) => b.ch))),
  mine: all.some((b) => b.label === 'Mine'), scenes, wUp, wDown: HX.djState.washout, calls: HX.transportCalls }));
"""
        )
        self.assertEqual(out["n1"], 38)
        self.assertEqual(out["n2"], 38)
        self.assertEqual(out["chans"], [0])                 # MIDI channel 1 (status & 0x0f == 0)
        self.assertTrue(out["mine"])                       # a mapping of your own on Play stays
        self.assertEqual(out["scenes"], [0, 0, 8])
        self.assertGreater(out["wUp"], 0)
        self.assertLess(out["wDown"], out["wUp"])
        self.assertIn("stopAll", out["calls"])


if __name__ == "__main__":
    unittest.main()
