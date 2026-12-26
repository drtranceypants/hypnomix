"""Comprehensive Ableton Live 12 Suite parity tests (v1.4.0 — S3: MIDI, Groove Pool, Session,
Arrangement, Linked Tracks, Accessibility, Video Track, Browser, Similarity, Missing Files,
and WebAudio-to-Engine Bridging)."""
import gzip
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw as DW
from hypnomix.app import daw_groove as DG
from hypnomix.app import daw_sounds as DS
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)
JS_DIR = ROOT / "js"
CSS_DIR = ROOT / "css"


def _run_node(script: str, timeout: int = 20):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    proc = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(timeout))
    if proc.returncode != 0:
        raise AssertionError(f"node failed ({proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
    return json.loads(lines[-1])


def _write_wav(path: Path, freq=220.0, seconds=0.5, sr=44100, pulses=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(round(seconds * sr))
    t = np.arange(n, dtype=np.float64) / sr
    if pulses:
        y = np.zeros(n, dtype=np.float64)
        for p_sec, amp in pulses:
            i0 = int(round(p_sec * sr))
            plen = min(n - i0, int(0.05 * sr))
            if plen > 0 and i0 >= 0:
                pt = np.arange(plen) / sr
                y[i0:i0 + plen] += amp * np.sin(2 * np.pi * freq * pt) * np.exp(-pt * 45.0)
    else:
        y = 0.6 * np.sin(2 * np.pi * freq * t)
    sf.write(str(path), y.astype(np.float32), sr)
    return path


class TestMidiToolsScalesTuningAndGenerators(unittest.TestCase):
    def test_36_scales_fit_to_scale_and_scala_parser(self):
        out = _run_node(f"""
const fs = require('fs');
global.window = global;
global.HX = {{}};
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'midi_tools.js'))}, 'utf8'));
const MT = HX.midiTools;
const scaleKeys = Object.keys(MT.SCALES);
const sclText = `! 19tet.scl
!@ABL NOTE_NAMES C C# Db D
19-tone equal temperament
 19
!
 63.158
 126.316
 189.474
 252.632
 315.789
 378.947
 442.105
 505.263
 568.421
 631.579
 694.737
 757.895
 821.053
 884.211
 947.368
 1010.526
 1073.684
 1136.842
 2/1
`;
const parsed = MT.parseScalaScl(sclText, 'custom19.ascl');
const customId = MT.registerCustomTuning(parsed);
const fitRes = MT.fitToScale([{{ pitch: 61, t: 0, len: 0.5, vel: 100 }}, {{ pitch: 66, t: 1, len: 0.5, vel: 90 }}], {{ root: 0, scale: 'major' }});
const fitted = Array.isArray(fitRes) ? fitRes : fitRes.notes;
const justFreq = MT.midiNoteToFreq(64, 'just', 60);
const eqFreq = MT.midiNoteToFreq(64, '12tet', 60);
const label19 = MT.microtonalPitchLabel(61, '19tet', 60);
console.log(JSON.stringify({{
  scaleCount: scaleKeys.length,
  tuningCount: Object.keys(MT.TUNING_SYSTEMS).length,
  parsedName: parsed.label,
  parsedLen: parsed.cents.length,
  parsedHasAbletonMeta: !!(Array.isArray(parsed.noteNames) && parsed.noteNames.length >= 4),
  customRegistered: !!MT.getTuning(customId),
  fittedPitches: fitted.map((n) => n.pitch),
  justFreq,
  eqFreq,
  label19,
}}));
""")
        self.assertGreaterEqual(out["scaleCount"], 36)
        self.assertGreaterEqual(out["tuningCount"], 9)
        self.assertEqual(out["parsedLen"], 19)
        self.assertTrue(out["parsedHasAbletonMeta"])
        self.assertTrue(out["customRegistered"])
        for p in out["fittedPitches"]:
            self.assertIn(p % 12, {0, 2, 4, 5, 7, 9, 11})
        self.assertNotAlmostEqual(out["justFreq"], out["eqFreq"], places=2)
        self.assertTrue(bool(out["label19"]))

    def test_live12_generators_and_transformations(self):
        out = _run_node(f"""
const fs = require('fs');
global.window = global;
global.HX = {{}};
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'midi_tools.js'))}, 'utf8'));
const MT = HX.midiTools;
const notesOf = (r) => (Array.isArray(r) ? r : (r && r.notes) || []);
const shape = notesOf(MT.generateShape({{ clipLen: 4, root: 0, scale: 'minor', octave: 4, density: 8, points: [0, 0.5, 1, 0.25] }}));
const stacks = notesOf(MT.generateStacks({{ clipLen: 8, root: 0, scale: 'minor', octave: 3, chords: 4, voicing: 'drop2', inversion: 1 }}));
const rhythm = notesOf(MT.generateRhythm({{ clipLen: 4, pitches: [36, 38, 42], density: 8, accent: 0.7, shift: 1 }}));
const seed = notesOf(MT.generateSeed({{ clipLen: 4, root: 0, scale: 'major', count: 8, voices: 2, durMin: 0.25, durMax: 1.0, seed: 7 }}));
const src = [
  {{ t: 0, len: 0.5, pitch: 60, vel: 60 }},
  {{ t: 1, len: 1.0, pitch: 64, vel: 80 }},
  {{ t: 2, len: 0.25, pitch: 67, vel: 100 }},
  {{ t: 3, len: 0.75, pitch: 72, vel: 120 }},
];
const arp = notesOf(MT.arpeggiate(src, {{ step: 0.25, mode: 'updown' }}));
const chopped = notesOf(MT.chop(src, {{ parts: 4 }}));
const recomb = notesOf(MT.recombine(src, {{ target: 'pitch', mode: 'rotate', shift: 1 }}));
const warpedPos = notesOf(MT.timeWarp(src, {{ curve: 0.6, shape: 'exp' }}));
const warpedNeg = notesOf(MT.timeWarp(src, {{ curve: -0.6, shape: 'exp' }}));
const vshaped = notesOf(MT.velocityShaper(src, {{ curve: 'ramp_down', minVel: 30, maxVel: 110 }}));
console.log(JSON.stringify({{
  shapeLen: shape.length,
  stacksLen: stacks.length,
  rhythmPitches: [...new Set(rhythm.map((n) => n.pitch))].sort(),
  seedLen: seed.length,
  arpLen: arp.length,
  chopLen: chopped.length,
  recombPitches: recomb.map((n) => n.pitch),
  warpedPosTimes: warpedPos.map((n) => Math.round(n.t * 1000) / 1000),
  warpedNegTimes: warpedNeg.map((n) => Math.round(n.t * 1000) / 1000),
  vshapedVels: vshaped.map((n) => n.vel),
}}));
""")
        self.assertGreater(out["shapeLen"], 0)
        self.assertGreaterEqual(out["stacksLen"], 12)
        self.assertGreaterEqual(len(out["rhythmPitches"]), 2)
        self.assertGreaterEqual(out["seedLen"], 8)
        self.assertGreater(out["arpLen"], 4)
        self.assertEqual(out["chopLen"], 16)
        self.assertEqual(out["recombPitches"], [72, 60, 64, 67])
        self.assertLess(out["warpedPosTimes"][1], 1.0)
        self.assertGreater(out["warpedNegTimes"][1], 1.0)
        self.assertGreater(out["vshapedVels"][0], out["vshapedVels"][-1])

    def test_pianoroll_unhides_arpeggiate_chop_and_supports_multiclip_and_lanes(self):
        pr_src = (JS_DIR / "pianoroll.js").read_text(encoding="utf-8")
        mpe_src = (JS_DIR / "pr_mpe_multi.js").read_text(encoding="utf-8")
        # Verify applyMidiTool no longer refuses chop or arpeggiate
        apply_fn = pr_src[pr_src.index("function applyMidiTool("):pr_src.index("function applyMidiTool(") + 3200]
        self.assertNotIn("refuseMixedGesture", apply_fn)
        self.assertIn("'arpeggiate'", pr_src)
        self.assertIn("'chop'", pr_src)
        self.assertIn("generateShape", pr_src)
        self.assertIn("generateStacks", pr_src)
        self.assertIn("openQuantizeDialog", pr_src)
        self.assertIn("stretchSelected", pr_src)
        self.assertIn("pr-multiclip-bar", pr_src)
        self.assertIn("release_vel", mpe_src)
        self.assertIn("poly_pressure", mpe_src)
        self.assertIn("hitTestGhostNote", mpe_src)


class TestGroovePoolBackendAndClient(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hx-groove-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self._env = mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(self.tmp / "hx")})
        self._env.start()
        self.addCleanup(self._env.stop)

    def test_groove_library_extract_midi_audio_apply_and_routes(self):
        code, lib = DG.handle_post("/api/daw/groove/library", {})
        self.assertEqual(code, 200)
        ids = [g["id"] for g in lib["grooves"]]
        self.assertIn("mpc_16_58", ids)
        self.assertIn("sp1200_16_62", ids)
        self.assertIn("reggaeton_dembow", ids)
        self.assertIn("funk_16_pocket", ids)

        # Extract groove from MIDI notes
        midi_notes = [
            {"t": 0.0, "len": 0.25, "pitch": 36, "vel": 115},
            {"t": 0.29, "len": 0.25, "pitch": 42, "vel": 72},
            {"t": 0.5, "len": 0.25, "pitch": 38, "vel": 110},
            {"t": 0.79, "len": 0.25, "pitch": 42, "vel": 75},
        ]
        code, ext_m = DG.handle_post("/api/daw/groove/extract", {"kind": "midi", "name": "My Swing", "notes": midi_notes})
        self.assertEqual(code, 200)
        self.assertIn("groove", ext_m)
        self.assertGreater(ext_m["groove"]["steps"][1]["timing_beats"], 0.0)

        # Extract groove from WAV audio pulses
        wav = _write_wav(self.tmp / "beat.wav", freq=180.0, seconds=2.0, sr=44100, pulses=[
            (0.0, 0.95), (0.14, 0.7), (0.25, 0.9), (0.39, 0.65), (0.50, 0.95), (0.75, 0.9),
        ])
        code, ext_a = DG.handle_post("/api/daw/groove/extract", {"audio_path": str(wav), "name": "Audio Beat", "bpm": 120})
        self.assertEqual(code, 200)
        self.assertIn("groove", ext_a)
        self.assertEqual(len(ext_a["groove"]["steps"]), 16)

        # Apply groove at 130% global amount
        straight = [
            {"t": 0.0, "len": 0.25, "pitch": 36, "vel": 100},
            {"t": 0.25, "len": 0.25, "pitch": 42, "vel": 100},
            {"t": 0.5, "len": 0.25, "pitch": 38, "vel": 100},
            {"t": 0.75, "len": 0.25, "pitch": 42, "vel": 100},
        ]
        code, applied = DG.handle_post("/api/daw/groove/apply", {
            "groove_id": "mpc_16_66",
            "notes": straight,
            "global_amount": 130,
            "timing": 100,
            "velocity": 50,
            "random": 0,
        })
        self.assertEqual(code, 200)
        self.assertGreater(applied["notes"][1]["t"], 0.25)

    def test_groove_pool_js_extract_and_commit(self):
        out = _run_node(f"""
const fs = require('fs');
global.window = global;
global.localStorage = {{ getItem: () => null, setItem() {{}} }};
const commits = [];
const clip = {{
  id: 'mc1', name: 'Hats', kind: 'midi', start: 0, len: 4,
  notes: [
    {{ noteId: '1', t: 0, len: 0.25, pitch: 42, vel: 100 }},
    {{ noteId: '2', t: 0.25, len: 0.25, pitch: 42, vel: 100 }},
  ],
}};
const trk = {{ id: 't1', name: 'Drums', kind: 'midi', clips: [clip] }};
global.HX = {{
  S: {{ session: {{ tempo: 120, sampleRate: 48000, tracks: [trk] }}, ui: {{ clipId: 'mc1' }} }},
  mcp: {{ connected: false }},
  h: () => ({{ append() {{}}, classList: {{ toggle() {{}} }}, setAttribute() {{}}, style: {{}} }}),
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  findClip: (id) => (id === 'mc1' ? {{ track: trk, clip }} : null),
  pianoRoll: {{
    commitGesture: (t, c, lbl, before, spec) => {{
      c.notes = spec.afterNotes;
      commits.push({{ lbl, edits: spec.edits }});
      return Promise.resolve();
    }},
  }},
  on() {{}}, emit() {{}}, toast() {{}},
  commit(lbl, ops) {{ commits.push({{ lbl, ops }}); return Promise.resolve(); }},
}};
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'groove_pool.js'))}, 'utf8'));
const gp = HX.groovePool;
gp.setGlobalAmount(120);
gp.assignClipGroove('mc1', 'mpc_16_66');
Promise.resolve(gp.extractGrooveFromClip('mc1')).then((extracted) => {{
  return Promise.resolve(gp.commitGrooveToClip('mc1')).then(() => {{
    console.log(JSON.stringify({{
      globalAmt: gp.state.globalAmount,
      libLen: gp.state.library.length,
      extractedOk: !!(extracted && extracted.steps && extracted.steps.length === 16),
      commitCount: commits.length,
      shiftedT: clip.notes[1].t,
    }}));
  }});
}});
""")
        self.assertEqual(out["globalAmt"], 120)
        self.assertGreaterEqual(out["libLen"], 8)
        self.assertTrue(out["extractedOk"])
        self.assertEqual(out["commitCount"], 1)
        self.assertGreater(out["shiftedT"], 0.25)


class TestSessionAndArrangementParity(unittest.TestCase):
    def test_64_scenes_scene_tempo_and_session_props_wired(self):
        clips_src = (JS_DIR / "clips.js").read_text(encoding="utf-8")
        cues_src = (JS_DIR / "cues.js").read_text(encoding="utf-8")
        launch_src = (JS_DIR / "launch.js").read_text(encoding="utf-8")
        fa_src = (JS_DIR / "follow_actions.js").read_text(encoding="utf-8")
        self.assertIn("MAX_SCENES = 64", clips_src)
        self.assertIn("scene_set_tempo", clips_src)
        self.assertIn("consolidateTimeToNewScene", clips_src)
        self.assertIn("setEmptyStopButton", clips_src)
        self.assertIn("follow_length_beats", cues_src)
        self.assertIn("follow_length_sixteenths", cues_src)
        self.assertIn("semitones", cues_src)
        self.assertIn("loop_start_beats", cues_src)
        self.assertIn("follow_length_beats", launch_src)
        self.assertIn("scene_set_follow_action", fa_src)

    def test_linked_tracks_zoom_stack_ruler_mode_infoview_and_video(self):
        out = _run_node(f"""
const fs = require('fs');
const listeners = {{}}, docListeners = {{}}, commits = [], movedEvents = [];
function mkEl(tag) {{
  return {{
    nodeType: 1, tagName: (tag || 'div').toUpperCase(), style: {{ setProperty() {{}} }}, dataset: {{}}, attrs: {{}}, children: [], value: '',
    hidden: false, clientWidth: 800, clientHeight: 400, scrollTop: 0, innerHTML: '', textContent: '',
    classList: {{ _s: new Set(), add(c) {{ this._s.add(c); }}, remove(c) {{ this._s.delete(c); }}, toggle(c, v) {{ v ? this._s.add(c) : this._s.delete(c); }}, contains(c) {{ return this._s.has(c); }} }},
    addEventListener() {{}}, removeEventListener() {{}}, setPointerCapture() {{}},
    getBoundingClientRect() {{ return {{ left: 0, top: 0, right: 800, bottom: 52, width: 800, height: 52 }}; }},
    setAttribute(k, v) {{ this.attrs[k] = String(v); }}, removeAttribute(k) {{ delete this.attrs[k]; }},
    toggleAttribute() {{}}, append(...k) {{ this.children.push(...k.flat().filter(Boolean)); }},
    replaceChildren(...k) {{ this.children = k.flat().filter(Boolean); }},
    remove() {{}}, focus() {{}}, contains() {{ return false; }}, querySelector() {{ return null; }}, querySelectorAll() {{ return []; }},
  }};
}}
const byId = {{ viewArrange: mkEl('div') }};
global.localStorage = {{ getItem: () => null, setItem() {{}} }};
global.innerWidth = 1280; global.innerHeight = 800;
global.ResizeObserver = class {{ observe() {{}} }};
global.document = {{
  documentElement: {{ dataset: {{ theme: 'dark' }}, classList: {{ toggle() {{}} }}, style: {{ setProperty() {{}} }} }},
  activeElement: {{ tagName: 'BODY', isContentEditable: false }},
  body: mkEl('body'),
  addEventListener(t, fn) {{ (docListeners[t] = docListeners[t] || []).push(fn); }},
}};
global.window = global;
const HX = global.HX = {{
  S: {{
    session: {{
      name: 'LinkTest', tempo: 120, sampleRate: 48000, lengthBeats: 128,
      loop: {{ on: false, start: 0, end: 16 }}, sections: [],
      tracks: [
        {{ id: 't1', name: 'Kick', color: '#f5a623', height: 52, kind: 'audio', clips: [{{ id: 'c1', name: 'K', start: 4, len: 8, kind: 'audio', peaks: [] }}], devices: [], sends: [], meter: {{}} }},
        {{ id: 't2', name: 'Snare', color: '#38bdf8', height: 52, kind: 'audio', clips: [{{ id: 'c2', name: 'S', start: 4, len: 8, kind: 'audio', peaks: [] }}], devices: [], sends: [], meter: {{}} }},
      ],
      returns: [], master: {{ id: 'm1', name: 'Master', isMaster: true, color: '#666', height: 52, clips: [], devices: [], sends: [], meter: {{}} }},
    }},
    findings: [],
    ui: {{ view: 'arrange', trackId: 't1', clipId: 'c1', zoom: 10, scrollX: 0, grid: 'adaptive', triplet: false, snap: true }},
  }},
  T: {{ playing: false }}, mcp: {{ connected: false }}, peaks: {{ hold() {{}} }},
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)), css: () => '#888',
  $: (s) => (s.startsWith('#') ? byId[s.slice(1)] || null : null),
  h(spec, attrs, ...kids) {{
    const el = mkEl(spec.split(/[.#]/)[0] || 'div');
    const idm = spec.match(/#([^.#]+)/); if (idm) byId[idm[1]] = el;
    if (attrs) for (const [k, v] of Object.entries(attrs)) {{ if (k === 'style') Object.assign(el.style, v); else if (k.startsWith('on')) el[k] = v; else if (k === 'hidden') el.hidden = !!v; else el.attrs[k] = v; }}
    el.append(...kids);
    return el;
  }},
  on(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
  emit(ev, d) {{ if (ev === 'clip-moved') movedEvents.push(d); (listeners[ev] || []).forEach((fn) => fn(d)); }},
  onFrame() {{}}, watchVisible() {{}}, unwatchVisible() {{}}, bindDrag() {{}}, markHeld() {{}},
  isTrackSelected: (id) => id === 't1', fmtDb: (v) => String(v), fmtPan: (v) => String(v),
  barOf: (b) => 1 + b / 4,
  allTracks: () => [...HX.S.session.tracks, HX.S.session.master],
  track: (id) => HX.allTracks().find((t) => t.id === id) || null,
  findClip: (cid) => {{ for (const t of HX.S.session.tracks) {{ const c = t.clips.find((x) => x.id === cid); if (c) return {{ track: t, clip: c }}; }} return null; }},
  select: (tid, cid) => {{ HX.S.ui.trackId = tid; HX.S.ui.clipId = cid || null; }},
  pos: () => 8, locate() {{}}, bbtStr: (b) => String(b), modalOpen: () => false, toast() {{}}, info() {{}},
  commit: (lbl, ops) => {{ commits.push({{ lbl, ops }}); return Promise.resolve(); }},
}};
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'trackview.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'arrange.js'))}, 'utf8'));
HX.mountArrange();

// 1. Linked-track split splits BOTH linked tracks in 1 undoable commit
const grp = HX.linkedTracks.link(['t1', 't2']);
HX.S.ui.insertBeat = 8;
const keyEv = {{ key: 'e', metaKey: true, ctrlKey: false, altKey: false, shiftKey: false, defaultPrevented: false, preventDefault() {{ this.defaultPrevented = true; }} }};
(docListeners.keydown || []).forEach((fn) => fn(keyEv));
const splitOps = commits[commits.length - 1].ops;

// 2. Nudge emits 'clip-moved'
HX.arrange.nudgeSelectedClip(1, false);

// 3. 5 adaptive grids + 2/4/8-bar fixed grids
HX.arrange.setGrid('adaptive_narrowest');
const narrowest = HX.arrange.snapBeats(10);
HX.arrange.setGrid('8bar');
const eightBar = HX.arrange.snapBeats(10);

// 4. Zoom-to-selection + Restore
const z0 = HX.S.ui.zoom;
HX.S.ui.timeSel = {{ start: 4, end: 12, trackIds: ['t1'] }};
HX.zoomToSelection();
const zIn = HX.S.ui.zoom;
HX.zoomRestore();
const zRestored = HX.S.ui.zoom;

// 5. Min:Sec ruler, Arrangement Mixer, Info View, Video Track
const rulerMode = HX.arrange.toggleRulerMode();
const mixOpen = HX.toggleArrangeMixer();
const ivOpen = HX.infoView.toggle(true);
const vidOpen = HX.videoTrack.open();

console.log(JSON.stringify({{
  linked: !!grp && HX.linkedTracks.isLinked('t1') && HX.linkedTracks.isLinked('t2'),
  splitTrackIds: splitOps.map((o) => o.trackId).sort(),
  movedEventsCount: movedEvents.length,
  narrowest,
  eightBar,
  z0, zIn, zRestored,
  rulerMode, mixOpen, ivOpen, vidOpen,
}}));
""")
        self.assertTrue(out["linked"])
        self.assertEqual(out["splitTrackIds"], ["t1", "t2"])
        self.assertGreaterEqual(out["movedEventsCount"], 1)
        self.assertAlmostEqual(out["narrowest"], 0.25)
        self.assertAlmostEqual(out["eightBar"], 32.0)
        self.assertGreater(out["zIn"], out["z0"])
        self.assertAlmostEqual(out["zRestored"], out["z0"])
        self.assertEqual(out["rulerMode"], "time")
        self.assertTrue(out["mixOpen"])
        self.assertTrue(out["ivOpen"])
        self.assertTrue(out["vidOpen"])

    def test_takes_supports_midi_comping_and_locators_loop_between_and_high_contrast_theme(self):
        takes_src = (JS_DIR / "takes.js").read_text(encoding="utf-8")
        loc_src = (JS_DIR / "locators.js").read_text(encoding="utf-8")
        themes_src = (JS_DIR / "themes.js").read_text(encoding="utf-8")
        css_src = (CSS_DIR / "live_parity.css").read_text(encoding="utf-8")
        self.assertIn("t.kind !== 'audio' && t.kind !== 'midi'", takes_src)
        self.assertIn("loopBetween", loc_src)
        self.assertIn("locator-flag", loc_src)
        self.assertIn("high-contrast", themes_src)
        self.assertIn('html[data-theme="high-contrast"]', css_src)

        out = _run_node(f"""
const fs = require('fs');
const calls = [];
global.window = global;
global.HX = {{
  S: {{ session: {{ tempo: 120, sampleRate: 48000, sig: [4, 4], locators: [] }}, history: [], future: [] }},
  h: () => ({{}}),
  opHandlers: {{}},
  mcp: {{
    connected: true,
    tools: ['markers_add'],
    call: (tool, args) => {{ calls.push({{ tool, args }}); return Promise.resolve({{ locationId: 7 }}); }},
  }},
  commit: (label, ops) => {{
    let p = Promise.resolve();
    (ops || []).forEach((op) => {{
      const hd = HX.opHandlers[op.param];
      if (hd && hd.apply) hd.apply(op, op.after);
      if (hd && hd.send) p = p.then(() => hd.send(op, op.after));
    }});
    return p;
  }},
  emit: () => {{}},
  log: () => {{}},
}};
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'locators.js'))}, 'utf8'));
HX.locators.add(8, 'Verse').then(() => {{
  console.log(JSON.stringify({{ calls }}));
}});
""")
        self.assertEqual(out["calls"], [{"tool": "markers_add", "args": {"name": "Verse", "bar": 3, "beat": 1}}])


class TestBrowserSimilarityProjectTracksAndMissingFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hx-br-parity-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self._env = mock.patch.dict(os.environ, {
            "HYPNOMIX_HOME": str(self.tmp / "hx"),
            "HYPNOMIX_SOUNDS_OTHER": "",
            "HYPNOMIX_PLUGIN_FOLDERS": "",
        })
        self._env.start()
        self.addCleanup(self._env.stop)
        DS._WALKS.clear()
        self.addCleanup(DS._WALKS.clear)

    def test_warped_vs_raw_disk_preview_and_similarity_search(self):
        loop_wav = _write_wav(DS.user_dir() / "Groove 100bpm.wav", freq=220.0, seconds=1.0, sr=44100)
        low_kick = _write_wav(DS.user_dir() / "SubKick.wav", freq=60.0, seconds=0.4, sr=44100)
        hi_hat = _write_wav(DS.user_dir() / "BrightHat.wav", freq=6000.0, seconds=0.4, sr=44100)

        raw_bytes = DS.preview("file:user|Groove 100bpm.wav", bpm=125.0, warped=False)
        warped_bytes = DS.preview("file:user|Groove 100bpm.wav", bpm=125.0, warped=True)
        y_raw, sr_raw = sf.read(io.BytesIO(raw_bytes))
        y_warp, sr_warp = sf.read(io.BytesIO(warped_bytes))
        self.assertAlmostEqual(len(y_raw) / sr_raw, 1.0, delta=0.03)
        # Stretched from 100 bpm -> 125 bpm => 0.8x duration (~0.8s)
        self.assertAlmostEqual(len(y_warp) / sr_warp, 0.8, delta=0.06)

        # Sound similarity fingerprint & ranking
        code, sim = DS.handle_post("/api/daw/sounds/similar", {"id": "file:user|SubKick.wav", "limit": 8})
        self.assertEqual(code, 200)
        self.assertTrue(sim["ok"])
        self.assertGreater(len(sim["items"]), 0)
        # Fingerprint cache persisted to disk
        self.assertTrue((DS.home() / "fingerprints.json").is_file())
        # Verify low-frequency tone is more similar to itself than high-frequency tone
        fp_low = DS.compute_audio_fingerprint(sf.read(str(low_kick))[0], 44100)
        fp_hi = DS.compute_audio_fingerprint(sf.read(str(hi_hat))[0], 44100)
        self.assertGreater(DS._cosine_sim(fp_low, fp_low), DS._cosine_sim(fp_low, fp_hi))

    def test_project_track_expansion_ardour_and_als(self):
        ard = self.tmp / "Song.ardour"
        ard.write_text("""<?xml version="1.0" encoding="UTF-8"?>
<Session>
  <Sources>
    <Source id="10" type="audio" name="vox.wav" origin="/tmp/vox.wav"/>
  </Sources>
  <Playlists>
    <Playlist name="Vocals">
      <Region id="100" source-0="10"/>
    </Playlist>
  </Playlists>
  <Routes>
    <Route id="1" name="Master" flags="MasterOut" default-type="audio"/>
    <Route id="2" name="Vocals" default-type="audio" playlist="Vocals"/>
    <Route id="3" name="Lead Synth" default-type="midi" playlist="Lead Synth"/>
  </Routes>
</Session>""", encoding="utf-8")
        code, res_a = DS.handle_post("/api/daw/sounds/project_tracks", {"path": str(ard)})
        self.assertEqual(code, 200)
        self.assertEqual([(t["name"], t["kind"], t["clip_count"]) for t in res_a["tracks"]], [
            ("Vocals", "audio", 1),
            ("Lead Synth", "midi", 0),
        ])

        als = self.tmp / "LiveSet.als"
        als_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<Ableton><LiveSet><Tracks>
  <AudioTrack Id="1"><Name><EffectiveName Value="Drums"/></Name>
    <AudioClip Id="11"><SampleRef><FileRef><Path Value="/samples/kick.wav"/></FileRef></SampleRef></AudioClip>
  </AudioTrack>
  <MidiTrack Id="2"><Name><UserName Value="Chords"/></Name>
    <MidiClip Id="21"/>
  </MidiTrack>
</Tracks></LiveSet></Ableton>"""
        als.write_bytes(gzip.compress(als_xml))
        code, res_l = DS.handle_post("/api/daw/sounds/project_tracks", {"path": str(als)})
        self.assertEqual(code, 200)
        self.assertEqual([(t["name"], t["kind"], t["clip_count"]) for t in res_l["tracks"]], [
            ("Drums", "audio", 1),
            ("Chords", "midi", 1),
        ])

    def test_tags_collections_presets_and_missing_file_manager(self):
        # Tags & 7 Collections persistence
        code, t1 = DS.handle_post("/api/daw/sounds/tags", {"action": "toggle_tag", "key": "k1", "tag": "Punchy"})
        self.assertEqual(code, 200)
        self.assertIn("Punchy", t1["tags"]["k1"])
        code, t2 = DS.handle_post("/api/daw/sounds/tags", {"action": "toggle_collection", "key": "k1", "collection": "3"})
        self.assertEqual(code, 200)
        self.assertIn("k1", t2["collections"]["3"])

        # User Library Presets (.alc / default_track)
        code, pr = DS.handle_post("/api/daw/sounds/presets", {"action": "save", "name": "My Arp", "kind": "clip", "payload": {"notes": []}})
        self.assertEqual(code, 200)
        self.assertEqual(pr["preset"]["ext"], ".alc")

        # Missing File Manager scan -> search -> relink
        sess_dir = self.tmp / "MySess"
        af_dir = sess_dir / "interchange" / "MySess" / "audiofiles"
        af_dir.mkdir(parents=True)
        sess_xml = sess_dir / "MySess.ardour"
        sess_xml.write_text("""<Session><Sources>
  <Source id="1" type="audio" name="lost_vocal.wav" origin="/nonexistent/lost_vocal.wav"/>
</Sources></Session>""", encoding="utf-8")
        code, scan = DS.handle_post("/api/daw/sounds/missing", {"action": "scan", "session": str(sess_xml)})
        self.assertEqual(code, 200)
        self.assertEqual([m["name"] for m in scan["missing"]], ["lost_vocal.wav"])

        backup_dir = self.tmp / "backup_drive"
        recovered = _write_wav(backup_dir / "2026" / "lost_vocal.wav", freq=330.0, seconds=0.2)
        code, found = DS.handle_post("/api/daw/sounds/missing", {"action": "search", "missing": scan["missing"], "folder": str(backup_dir)})
        self.assertEqual(code, 200)
        self.assertEqual(len(found["matches"]), 1)
        self.assertEqual(Path(found["matches"][0]["matched_path"]).resolve(), recovered.resolve())

        code, rel = DS.handle_post("/api/daw/sounds/relink", {"session": str(sess_xml), "relinks": found["matches"]})
        self.assertEqual(code, 200)
        self.assertEqual(len(rel["relinked"]), 1)
        self.assertTrue((af_dir / "lost_vocal.wav").is_file())

    def test_browser_multi_word_search_hotswap_and_history(self):
        out = _run_node(f"""
const fs = require('fs');
const listeners = {{}};
function mkEl(tag) {{
  return {{
    nodeType: 1, tagName: (tag || 'div').toUpperCase(), style: {{ setProperty() {{}} }}, dataset: {{}}, attrs: {{}}, children: [], value: '',
    hidden: false, disabled: false, innerHTML: '', textContent: '',
    classList: {{ _s: new Set(), add(c) {{ this._s.add(c); }}, remove(c) {{ this._s.delete(c); }}, toggle(c, v) {{ v ? this._s.add(c) : this._s.delete(c); }}, contains(c) {{ return this._s.has(c); }} }},
    addEventListener() {{}}, removeEventListener() {{}}, getBoundingClientRect() {{ return {{ left: 0, top: 0, right: 240, bottom: 600, width: 240, height: 600 }}; }},
    setAttribute(k, v) {{ this.attrs[k] = String(v); }}, removeAttribute() {{}},
    append(...k) {{ this.children.push(...k.flat().filter(Boolean)); }}, replaceChildren(...k) {{ this.children = k.flat().filter(Boolean); }},
    appendChild(k) {{ this.children.push(k); return k; }}, remove() {{}}, focus() {{}}, contains() {{ return false; }},
    querySelector() {{ return null; }}, querySelectorAll() {{ return []; }},
  }};
}}
const byId = {{ browser: mkEl('div'), sidecol: mkEl('div'), app: mkEl('div') }};
global.localStorage = {{ getItem: () => null, setItem() {{}} }};
global.innerWidth = 1280; global.innerHeight = 800;
global.document = {{
  activeElement: null, body: mkEl('body'),
  createElement: mkEl, createElementNS: (ns, t) => mkEl(t),
  createDocumentFragment: () => mkEl('frag'),
  addEventListener() {{}},
}};
global.window = global;
global.HX = {{
  S: {{ session: {{ tempo: 120, sampleRate: 48000, snapshots: [], tracks: [{{ id: 't1', name: 'Drums', kind: 'audio', clips: [] }}] }}, ui: {{ trackId: 't1' }} }},
  T: {{ playing: false }}, mcp: {{ connected: false }}, api: {{ inApp: false }}, arrange: {{ dirty: false }},
  BROWSER: {{
    cats: [{{ id: 'afx', name: 'Audio FX', n: 1 }}, {{ id: 'samples', name: 'Samples', n: 2 }}],
    places: [{{ id: 'user', name: 'User Library', n: 0 }}],
    items: {{ afx: [{{ name: 'Compressor' }}], samples: [{{ id: 's1', name: 'Deep Kick 808', kind: 'oneshot' }}, {{ id: 's2', name: 'Tight Snare 909', kind: 'oneshot' }}] }},
  }},
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  $: (s) => (s.startsWith('#') ? byId[s.slice(1)] || null : null),
  $$: () => [],
  h(spec, attrs, ...kids) {{
    const el = mkEl(spec.split(/[.#]/)[0] || 'div');
    const idm = spec.match(/#([^.#]+)/); if (idm) byId[idm[1]] = el;
    if (attrs) for (const [k, v] of Object.entries(attrs)) {{ if (k === 'style') Object.assign(el.style, v); else if (k.startsWith('on')) el[k] = v; else el.attrs[k] = v; }}
    el.append(...kids); return el;
  }},
  on(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
  emit() {{}}, toast() {{}}, track: () => HX.S.session.tracks[0],
}};
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'browser.js'))}, 'utf8'));
HX.mountBrowser();
const m1 = HX.browserMatchesQuery('Deep Kick 808 Sub', 'kick 808');
const m2 = HX.browserMatchesQuery('Deep Kick 909 Sub', 'kick 808');
HX.browserTags.toggleTag('s1', 'Punchy');
HX.browserTags.toggleCollection('s1', '1');
const hs1 = HX.hotSwap.toggle();
const hs2 = HX.hotSwap.exit();
console.log(JSON.stringify({{
  m1, m2,
  tags: HX.browserTags.getTags('s1'),
  cols: HX.browserTags.getCollections('s1').map((c) => c.name),
  hs1, hs2,
  warpedDefault: HX.getBrowserPreviewWarped(),
}}));
""")
        self.assertTrue(out["m1"])
        self.assertFalse(out["m2"])
        self.assertIn("Punchy", out["tags"])
        self.assertEqual(out["cols"], ["Red"])
        self.assertTrue(out["hs1"])
        self.assertFalse(out["hs2"])
        self.assertTrue(out["warpedDefault"])


class TestWebAudioBridgingAndSafariCompat(unittest.TestCase):
    def test_mpe_synth_forwards_to_midi_virtual_note(self):
        out = _run_node(f"""
const fs = require('fs');
const mcpCalls = [];
global.window = global;
global.HX = {{
  S: {{
    session: {{ tracks: [{{ id: 'mt1', name: 'Synth', kind: 'midi', arm: true }}] }},
    ui: {{ trackId: 'mt1' }},
  }},
  mcp: {{
    connected: true,
    tools: ['midi_virtual_note', 'midi_virtual_route'],
    has: (n) => n === 'midi_virtual_note' || n === 'midi_virtual_route',
    call: (tool, args) => {{ mcpCalls.push({{ tool, args }}); return Promise.resolve({{ ok: true }}); }},
  }},
}};
eval(fs.readFileSync({json.dumps(str(JS_DIR / 'mpe_synth.js'))}, 'utf8'));
HX.mpeSynth.setForwardToDawTrack(true);
const info = HX.mpeSynth.noteOn('v1', 60, 0.85);
HX.mpeSynth.noteOff(info.voiceId);
console.log(JSON.stringify({{
  calls: mcpCalls,
  mode: HX.mpeSynth.getAudioMode(),
}}));
""")
        self.assertEqual(len(out["calls"]), 3)
        self.assertEqual(out["calls"][0]["tool"], "midi_virtual_route")
        self.assertEqual(out["calls"][0]["args"], {"track_id": "mt1"})
        self.assertEqual(out["calls"][1]["tool"], "midi_virtual_note")
        self.assertEqual(out["calls"][1]["args"]["note"], 60)
        self.assertTrue(out["calls"][1]["args"]["on"])
        self.assertEqual(out["calls"][1]["args"]["channel"], 1)
        self.assertGreaterEqual(out["calls"][1]["args"]["velocity"], 1)
        self.assertEqual(set(out["calls"][1]["args"].keys()), {"note", "velocity", "on", "channel"})
        self.assertEqual(out["calls"][2]["tool"], "midi_virtual_note")
        self.assertFalse(out["calls"][2]["args"]["on"])
        self.assertEqual(out["calls"][2]["args"]["channel"], 1)
        self.assertEqual(out["mode"]["mode"], "engine-bridged")

    def test_safari_15_compatibility_no_lookbehind_and_prefixed_backdrop(self):
        js_files = [
            "pianoroll.js", "pr_mpe_multi.js", "midi_tools.js", "midi_ops.js", "groove_pool.js",
            "clips.js", "cues.js", "launch.js", "launch_ui.js", "launch_scene_pop.js",
            "follow_actions.js", "session_record.js", "arrange.js", "regions.js", "locators.js",
            "takes.js", "shortcuts.js", "themes.js", "browser.js", "mpe_synth.js",
            "modular_rack.js", "looper_view.js",
        ]
        for fname in js_files:
            src = (JS_DIR / fname).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"\(\?<[=!]", src), f"Safari 15.6.1 incompatible RegExp lookbehind in {fname}")
        css_src = (CSS_DIR / "live_parity.css").read_text(encoding="utf-8")
        self.assertEqual(css_src.count("backdrop-filter:") - css_src.count("-webkit-backdrop-filter:"), css_src.count("-webkit-backdrop-filter:"))
        self.assertNotIn("color-mix(", css_src)


if __name__ == "__main__":
    unittest.main()
