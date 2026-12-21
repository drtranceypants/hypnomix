"""Regression tests locking in Session View clip-launch latency (< 50 ms median).

Covers:
1. Deterministic UI + Session View engine-client tests (always run in CI with Node.js):
   - Engine-confirmed `cue_launch` reply applies `.playing` directly without waiting
     40 ms for `C.kick()` + `cue_list`, while preserving synchronous `.queued` feedback
     and never showing `.playing` optimistically before the engine confirms.
   - Stale pre-launch `cue_list` responses cannot flicker a confirmed clip back to stopped.
   - Kicks requested while a `cue_list` poll is in flight are queued and run immediately
     on completion instead of being dropped onto the 150 ms / 600 ms timer.
   - `scene_launch` confirms promptly across the audio-buffer boundary without stalling
     for 150 ms when the first poll arrives before the engine flips the slot.
   - Quantized launches (`waiting_to_start` / `queued: true`) stay `.queued` until the
     engine reports running and poll at the faster transitioning cadence (~35 ms).
   - Immediate track stop (`now: true`) clears cleanly, suppresses pre-drain poll flicker,
     and prevents an earlier in-flight `cue_launch` reply from overwriting the stop.
2. App-server proxy hot-path tests (`hypnomix.app.daw`):
   - `_without_meter_switch` avoids JSON round-trips for non-meter-switch RPC dicts.
   - `Engine._remember_click` short-circuits before parsing reply JSON on non-click tools.
3. Live QA engine latency budget test (opt-in via `HYPNOMIX_TEST_ENGINE`):
   - Spawns an isolated `hypnomix-engine` on the Dummy backend (`None (Dummy)`), runs
     `n = 20` alternating launches of slots 0 and 1 (`quantize='none'`) through
     `Engine.rpc`, and locks in median < 50 ms (p95 < 80 ms CI-safe), stop median < 60 ms,
     and quantized beat launch timing with zero regression.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import signal
import socket
import statistics
import struct
import subprocess
import tempfile
import time
import unittest
import wave
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _isolate
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "hypnomix" / "app" / "daw" / "js"


def _pct(vals: list[float], p: float) -> float:
    s = sorted(vals)
    idx = (len(s) - 1) * (p / 100.0)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return s[lo]
    return s[lo] + (s[hi] - s[lo]) * (idx - lo)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _make_wav(path: Path, sr: int = 48000, seconds: float = 1.5, freq: float = 440.0) -> None:
    n = int(sr * seconds)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        buf = bytearray()
        for i in range(n):
            v = int(0.45 * 32767 * math.sin(2.0 * math.pi * freq * i / sr))
            buf += struct.pack("<hh", v, v)
        w.writeframes(bytes(buf))


def _run_node(case: unittest.TestCase, script: str, timeout: int = 25) -> dict:
    node = shutil.which("node")
    if not node:
        case.skipTest("SKIPPED: node not on PATH")
    proc = subprocess.run(
        [node, "-e", script, str(JS / "cues.js"), str(JS / "clips.js")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_timeouts.scaled(timeout),
    )
    case.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
    lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
    return json.loads(lines[-1])


HARNESS_JS = r"""
const fs = require('fs');
const vm = require('vm');
const { performance } = require('perf_hooks');

class El {
  constructor(tag) {
    this.tagName = String(tag || 'div').toUpperCase();
    this.children = [];
    this.parentNode = null;
    this.dataset = {};
    this.style = {
      setProperty(k, v) { this[k] = v; },
      removeProperty(k) { delete this[k]; },
      getPropertyValue(k) { return this[k] || ''; },
    };
    this.attrs = {};
    this.listeners = {};
    this.hidden = false;
    this.value = '';
    this.checked = false;
    this.selected = false;
    this.tabIndex = -1;
    this.draggable = false;
    this._text = '';
    this._classes = new Set();
    const classes = this._classes;
    this.classList = {
      add: (...cs) => cs.forEach((c) => c && classes.add(c)),
      remove: (...cs) => cs.forEach((c) => classes.delete(c)),
      toggle: (c, on) => (on === undefined
        ? (classes.has(c) ? (classes.delete(c), false) : (classes.add(c), true))
        : (on ? (classes.add(c), true) : (classes.delete(c), false))),
      contains: (c) => classes.has(c),
    };
  }
  get className() { return Array.from(this._classes).join(' '); }
  set className(v) { this._classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach((c) => this._classes.add(c)); }
  get textContent() { return this.children.length ? this._text + this.children.map((c) => c.textContent).join('') : this._text; }
  set textContent(v) { this.children = []; this._text = String(v); }
  get innerHTML() { return ''; }
  set innerHTML(v) { this.children.forEach((c) => { c.parentNode = null; }); this.children = []; this._text = ''; }
  get lastChild() { return this.children[this.children.length - 1] || null; }
  remove() {
    if (!this.parentNode) return;
    const i = this.parentNode.children.indexOf(this);
    if (i >= 0) this.parentNode.children.splice(i, 1);
    this.parentNode = null;
  }
  append(...nodes) {
    for (const n of nodes) {
      if (n == null || n === false) continue;
      if (Array.isArray(n)) { this.append(...n); continue; }
      if (typeof n === 'string' || typeof n === 'number') { this._text += String(n); continue; }
      if (n.isFragment) { this.append(...n.children.slice()); continue; }
      if (n.parentNode) n.remove();
      n.parentNode = this;
      this.children.push(n);
    }
  }
  appendChild(n) { this.append(n); return n; }
  replaceChildren(...nodes) { this.innerHTML = ''; this.append(...nodes); }
  setAttribute(k, v) {
    this.attrs[k] = String(v);
    if (k === 'id') this.id = String(v);
    if (k === 'tabindex') this.tabIndex = +v;
    if (k.startsWith('data-')) {
      const dk = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
      this.dataset[dk] = String(v);
    }
  }
  getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(ev, fn) { (this.listeners[ev] || (this.listeners[ev] = [])).push(fn); }
  removeEventListener(ev, fn) {
    const arr = this.listeners[ev];
    if (!arr) return;
    const i = arr.indexOf(fn);
    if (i >= 0) arr.splice(i, 1);
  }
  contains(node) { return node === this || this.children.some((c) => c.contains(node)); }
  matches(sel) {
    if (!sel) return false;
    return sel.split(',').some((part) => {
      const s = part.trim();
      if (!s) return false;
      if (s.startsWith('#')) return this.id === s.slice(1);
      if (s.startsWith('.')) return s.slice(1).split('.').every((c) => this._classes.has(c));
      const m = s.match(/^([a-z0-9]+)?((?:\.[a-z0-9_-]+)*)$/i);
      if (m) {
        if (m[1] && this.tagName !== m[1].toUpperCase()) return false;
        if (m[2]) return m[2].slice(1).split('.').every((c) => this._classes.has(c));
        return true;
      }
      return false;
    });
  }
  closest(sel) { for (let cur = this; cur; cur = cur.parentNode) if (cur.matches(sel)) return cur; return null; }
  querySelectorAll(sel) {
    const out = [];
    const walk = (n) => { for (const c of n.children) { if (c.matches(sel)) out.push(c); walk(c); } };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  focus() {}
  scrollIntoView() {}
  getBoundingClientRect() { return { left: 0, top: 0, width: 120, height: 32, right: 120, bottom: 32 }; }
}

function makeH() {
  return function h(spec, attrs, ...children) {
    const parts = String(spec || 'div').split('.');
    const el = new El(parts[0] || 'div');
    parts.slice(1).forEach((c) => c && el.classList.add(c));
    if (attrs && typeof attrs === 'object') {
      for (const [k, v] of Object.entries(attrs)) {
        if (v == null || v === false) continue;
        if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
        else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2).toLowerCase(), v);
        else el.setAttribute(k, v === true ? '' : String(v));
      }
    }
    el.append(...children);
    return el;
  };
}

function mountHarness(mcpCall) {
  const [cuesPath, clipsPath] = process.argv.slice(1);
  const cuesSrc = fs.readFileSync(cuesPath, 'utf8');
  const clipsSrc = fs.readFileSync(clipsPath, 'utf8');
  const listeners = {};
  const viewSession = new El('div'); viewSession.id = 'viewSession';
  const sesGrid = new El('div'); sesGrid.id = 'sesGrid';
  const sesStrip = new El('div'); sesStrip.id = 'sesStrip';
  const sesBar = new El('div'); sesBar.id = 'sesBar';
  viewSession.append(sesBar, sesGrid, sesStrip);
  const byId = { viewSession, sesGrid, sesStrip, sesBar };
  const S = {
    session: {
      name: 'LatTest', path: '/tmp/LatTest.ardour', tempo: 120, sampleRate: 48000, meter: [4, 4], lengthBeats: 64,
      master: { id: 'm', name: 'Master', isMaster: true, meter: { l: -100, r: -100, pk: -100 } },
      tracks: [{ id: '117', name: 'Synth', kind: 'audio', real: true, color: '#4da3ff', clips: [], meter: { l: -100, r: -100, pk: -100 } }],
      returns: [],
      loop: { on: false, start: 0, end: 16 },
    },
    scenes: [], launched: {}, history: [], future: [],
    ui: { view: 'session', trackId: '117', clipId: null, trackSel: [] },
  };
  const HX = {
    S, h: makeH(), T: { playing: true, rec: false }, pos: () => 0,
    $: (sel) => byId[String(sel || '').replace(/^#/, '')] || null,
    on: (ev, fn) => { (listeners[ev] || (listeners[ev] = [])).push(fn); },
    emit: (ev, d) => { (listeners[ev] || []).forEach((fn) => fn(d)); },
    onFrame: () => {},
    toast: () => {}, log: () => {}, info: () => {},
    prefs: { get: (_, d) => d, set: () => {} },
    track: (id) => S.session.tracks.find((t) => t.id === id) || null,
    select: () => {}, isTrackSelected: () => false,
    bindDrag: () => {}, dragY: () => {}, meterDb: () => -60, fmtDb: () => '0.0', fmtPan: () => 'C',
    dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {},
    mcp: {
      connected: true,
      has: (t) => ['cue_list', 'cue_launch', 'cue_stop', 'scene_launch'].includes(t),
      call: mcpCall,
    },
  };
  const doc = {
    body: new El('body'), documentElement: new El('html'), head: { appendChild: () => {} },
    getElementById: (id) => byId[id] || null, querySelector: () => null, querySelectorAll: () => [],
    createElement: (tag) => new El(tag), createDocumentFragment: () => Object.assign(new El('frag'), { isFragment: true }),
    addEventListener: () => {}, removeEventListener: () => {},
  };
  const win = { HX, addEventListener: () => {}, removeEventListener: () => {}, innerWidth: 1200 };
  const ctx = vm.createContext({
    window: win, document: doc, performance, navigator: {},
    setTimeout, clearTimeout, setInterval, clearInterval, queueMicrotask,
    requestAnimationFrame: (fn) => setTimeout(fn, 0),
    Promise, Object, Array, Set, Map, Number, String, Boolean, JSON, Math, Date, Error, RegExp, console,
  });
  vm.runInContext(cuesSrc, ctx);
  vm.runInContext(clipsSrc, ctx);
  HX.mountSession();
  const slotEl = (n) => viewSession.querySelectorAll('.slot').find((el) => (el.dataset && el.dataset.key === '117:' + n) || el.getAttribute('data-key') === '117:' + n);
  return { HX, slotEl, viewSession };
}
"""


class TestClipLaunchLatencyUI(unittest.TestCase):
    def test_alternating_clip_launch_applies_engine_reply_under_budget(self):
        """20 alternating slot launches apply engine-confirmed cue_launch reply immediately
        without waiting for a slow/stale cue_list poll, keeping reply->UI overhead near zero."""
        out = _run_node(
            self,
            HARNESS_JS
            + r"""
let playingSlot = 1;
let listDelayMs = 5;
let forceStaleSnapshot = null;

function makeList(ps) {
  return {
    rolling: true, sample: 48000, sampleRate: 48000, scenes: 8,
    tracks: [{
      trackId: '117', name: 'Synth', dataType: 'audio', playingSlot: ps,
      slots: [
        { slot: 0, empty: false, name: 'Loop 0', regionId: 'r0', state: ps === 0 ? 'running' : 'stopped', queued: false, quantize: 'none', launchStyle: 'retrigger', lengthSeconds: 2, positionFraction: ps === 0 ? 0.02 : 0 },
        { slot: 1, empty: false, name: 'Loop 1', regionId: 'r1', state: ps === 1 ? 'running' : 'stopped', queued: false, quantize: 'none', launchStyle: 'retrigger', lengthSeconds: 2, positionFraction: ps === 1 ? 0.02 : 0 },
      ],
    }],
  };
}

const { HX, slotEl } = mountHarness(async (name, args) => {
  if (name === 'cue_launch') {
    forceStaleSnapshot = null;   /* a poll that starts after the launch was sent is never stale */
    await new Promise((r) => setTimeout(r, 12));
    playingSlot = args.slot;
    return {
      trackId: '117', slot: args.slot, empty: false, name: 'Loop ' + args.slot,
      state: 'running', playing: true, activelyPlaying: true, queued: false,
      quantize: 'none', launchStyle: 'retrigger', lengthSeconds: 2, positionFraction: 0.01,
    };
  }
  if (name === 'cue_list') {
    const snap = forceStaleSnapshot != null ? forceStaleSnapshot : playingSlot;
    forceStaleSnapshot = null;   /* only the one poll already in flight is stale: a later poll reports the engine's real state */
    await new Promise((r) => setTimeout(r, listDelayMs));
    return makeList(snap);
  }
  return { ok: true };
});

(async () => {
  HX.cues.apply(makeList(1));
  /* Make cue_list artificially slow (120 ms) to prove cue_launch does not wait on poll */
  listDelayMs = 120;
  const queuedMs = [], launchToPlayingMs = [], replyOverheadMs = [];
  let optimisticPlayingViolation = false;
  let otherSlotStillPlaying = false;

  for (let i = 0; i < 20; i++) {
    const slot = i % 2;
    const other = 1 - slot;
    const t0 = performance.now();
    const p = HX.launch('117', slot);
    const tQueued = performance.now() - t0;
    queuedMs.push(tQueued);
    if (slotEl(slot).classList.contains('playing')) optimisticPlayingViolation = true;
    await p;
    const tPlay = performance.now() - t0;
    const tAfter = performance.now();
    const isNowPlaying = slotEl(slot).classList.contains('playing');
    const isOtherStopped = !slotEl(other).classList.contains('playing');
    if (!isNowPlaying) throw new Error('Slot ' + slot + ' not playing immediately after confirmed cue_launch');
    if (!isOtherStopped) otherSlotStillPlaying = true;
    launchToPlayingMs.push(tPlay);
    replyOverheadMs.push(performance.now() - tAfter);
  }

  /* Stale in-flight poll race: poll starts while slot 1 plays, launch switches to slot 0, stale poll lands after.
     First let the loop's slow (120 ms) polls finish, so kick() really starts the stale poll instead of joining one. */
  listDelayMs = 5;
  await new Promise((r) => setTimeout(r, 200));
  HX.cues.apply(makeList(1));
  playingSlot = 1;
  listDelayMs = 45;
  forceStaleSnapshot = 1;
  HX.cues.kick(0);
  await new Promise((r) => setTimeout(r, 8));
  await HX.launch('117', 0);
  const playingBeforeStale = slotEl(0).classList.contains('playing');
  await new Promise((r) => setTimeout(r, 60));
  const playingAfterStale = slotEl(0).classList.contains('playing');

  console.log(JSON.stringify({
    queuedMs, launchToPlayingMs, replyOverheadMs,
    optimisticPlayingViolation, otherSlotStillPlaying,
    playingBeforeStale, playingAfterStale,
  }));
  process.exit(0);
})();
""",
        )
        self.assertFalse(out["optimisticPlayingViolation"], "Must never mark .playing before engine confirms")
        self.assertFalse(out["otherSlotStillPlaying"], "Previous slot on track must clear immediately when new slot confirms")
        self.assertTrue(out["playingBeforeStale"])
        self.assertTrue(out["playingAfterStale"], "Stale pre-launch cue_list poll must not flicker newly playing slot back to stopped")
        med = statistics.median(out["launchToPlayingMs"])
        p95 = _pct(out["launchToPlayingMs"], 95)
        self.assertLess(med, 40.0, f"Median UI launch->playing exceeded CI budget: {med:.1f} ms")
        self.assertLess(p95, 80.0, f"p95 UI launch->playing exceeded CI budget: {p95:.1f} ms")
        self.assertLess(max(out["queuedMs"]), 25.0, f"Synchronous .queued feedback too slow: {out['queuedMs']}")

    def test_poll_started_while_the_launch_is_in_flight_never_unlights_the_confirmed_slot(self):
        """A cue_list poll that STARTS after cue_launch was sent but before the engine switched reads the old slot, and
        can land after the launch reply. It must not switch the confirmed slot back off. In the alternating-launch test
        above this happened only when timers were coarse (Windows CI, 2026-12-20): the poll meant to start before the
        launch started just after it. Here it is made to happen every time."""
        out = _run_node(
            self,
            HARNESS_JS
            + r"""
let playingSlot = 1;
const seen = [];   /* slot 0 lit? right after each cue_list answer was applied */
function makeList(ps) {
  return {
    rolling: true, sample: 48000, sampleRate: 48000, scenes: 8,
    tracks: [{
      trackId: '117', name: 'Synth', dataType: 'audio', playingSlot: ps,
      slots: [
        { slot: 0, empty: false, name: 'Loop 0', regionId: 'r0', state: ps === 0 ? 'running' : 'stopped', queued: false, quantize: 'none', launchStyle: 'retrigger', lengthSeconds: 2, positionFraction: 0 },
        { slot: 1, empty: false, name: 'Loop 1', regionId: 'r1', state: ps === 1 ? 'running' : 'stopped', queued: false, quantize: 'none', launchStyle: 'retrigger', lengthSeconds: 2, positionFraction: 0 },
      ],
    }],
  };
}
let launchSent = false, pollDuringLaunch = false;
/* Ordered by promises, not by timers, so a loaded machine cannot change the order: the launch is sent; a poll starts
   and reads the engine; only then does the engine switch and the launch reply come back; the poll answers after that. */
let pollRead, replyShown;
const pollHasRead = new Promise((r) => { pollRead = r; });
const replyWasShown = new Promise((r) => { replyShown = r; });
const { HX, slotEl } = mountHarness(async (name, args) => {
  if (name === 'cue_launch') {
    launchSent = true;
    HX.cues.kick(0);                                  /* a poll starts while the launch is in flight */
    await pollHasRead;                                /* ... and reads the engine before it switches */
    playingSlot = args.slot;
    return { trackId: '117', slot: args.slot, empty: false, name: 'Loop ' + args.slot, state: 'running', playing: true,
             activelyPlaying: true, queued: false, quantize: 'none', launchStyle: 'retrigger', lengthSeconds: 2, positionFraction: 0 };
  }
  if (name === 'cue_list') {
    const snap = playingSlot;                         /* what the engine plays when the poll is read */
    const started = launchSent && playingSlot !== 0;
    if (started) { pollDuringLaunch = true; pollRead(); await replyWasShown; }   /* answered after the launch reply */
    else await new Promise((r) => setTimeout(r, 2));
    setTimeout(() => seen.push({ during: started, lit: slotEl(0).classList.contains('playing') }), 0);
    return makeList(snap);
  }
  return { ok: true };
});
(async () => {
  HX.cues.apply(makeList(1));
  await new Promise((r) => setTimeout(r, 200));      /* the first polls are done: nothing is in flight */
  const timeout = setTimeout(() => { console.log(JSON.stringify({ hung: true, pollDuringLaunch })); process.exit(0); }, 10000);
  const p = HX.launch('117', 0);
  await p;
  const litAtReply = slotEl(0).classList.contains('playing');
  replyShown();
  await new Promise((r) => setTimeout(r, 300));      /* the in-flight poll lands, then a fresh one */
  clearTimeout(timeout);
  console.log(JSON.stringify({ litAtReply, pollDuringLaunch, seen, litAtEnd: slotEl(0).classList.contains('playing') }));
  process.exit(0);
})();
""",
        )
        self.assertTrue(out["pollDuringLaunch"], f"the harness did not start a poll during the launch: {out}")
        self.assertTrue(out["litAtReply"], out)
        after = [s["lit"] for s in out["seen"] if s["during"]]
        self.assertTrue(after, out)
        self.assertTrue(all(after), f"a poll read before the engine switched turned the confirmed slot off: {out}")
        self.assertTrue(out["litAtEnd"], out)

    def test_inflight_poll_never_drops_kick_and_scene_launch_confirms_without_150ms_stall(self):
        """A kick while cue_list is in flight must re-poll immediately on completion, and
        scene_launch must confirm across a ~22 ms audio buffer without falling into 150 ms polling."""
        out = _run_node(
            self,
            HARNESS_JS
            + r"""
let playingSlot = -1;
let listCalls = 0;
let listDelayMs = 25;

function makeList(ps) {
  return {
    rolling: true, sample: 48000, sampleRate: 48000, scenes: 8,
    tracks: [{
      trackId: '117', name: 'Synth', dataType: 'audio', playingSlot: ps,
      slots: [
        { slot: 0, empty: false, name: 'Loop 0', regionId: 'r0', state: ps === 0 ? 'running' : 'stopped', queued: false, quantize: 'none', launchStyle: 'retrigger', lengthSeconds: 2 },
        { slot: 1, empty: false, name: 'Loop 1', regionId: 'r1', state: ps === 1 ? 'running' : 'stopped', queued: false, quantize: 'none', launchStyle: 'retrigger', lengthSeconds: 2 },
      ],
    }],
  };
}

const { HX, slotEl } = mountHarness(async (name, args) => {
  if (name === 'cue_list') {
    listCalls++;
    const snap = playingSlot;
    await new Promise((r) => setTimeout(r, listDelayMs));
    return makeList(snap);
  }
  if (name === 'scene_launch') {
    /* Engine scene_launch returns in ~1 ms; RT cycle activates the slot ~22 ms later */
    setTimeout(() => { playingSlot = args.scene; }, 22);
    return { scene: args.scene, tempoApplied: false, meterApplied: false };
  }
  return { ok: true };
});

(async () => {
  HX.cues.apply(makeList(-1));

  /* 1. In-flight poll must not drop kick(0) onto the 150/600 ms timer */
  listDelayMs = 30;
  const callsBefore = listCalls;
  HX.cues.kick(0);
  await new Promise((r) => setTimeout(r, 8)); /* poll #1 is now in flight */
  const tKick = performance.now();
  HX.cues.kick(0);
  while (listCalls < callsBefore + 2 && (performance.now() - tKick) < 300) {
    await new Promise((r) => setTimeout(r, 4));
  }
  const inflightRePollMs = performance.now() - tKick;

  /* 2. Scene launch with 22 ms RT delay confirms promptly without 150 ms stall */
  listDelayMs = 2;
  playingSlot = 1;
  HX.cues.apply(makeList(1));
  const tScene = performance.now();
  await HX.launchScene(0);
  while (!slotEl(0).classList.contains('playing') && (performance.now() - tScene) < 300) {
    await new Promise((r) => setTimeout(r, 3));
  }
  const sceneConfirmMs = slotEl(0).classList.contains('playing') ? (performance.now() - tScene) : -1;

  console.log(JSON.stringify({ inflightRePollMs, sceneConfirmMs }));
  process.exit(0);
})();
""",
        )
        self.assertLess(
            out["inflightRePollMs"],
            110.0,
            f"Kick during in-flight poll fell back to idle/busy timer: {out}",
        )
        self.assertGreater(out["sceneConfirmMs"], 0.0, f"scene_launch never confirmed playing: {out}")
        self.assertLess(
            out["sceneConfirmMs"],
            110.0,
            f"scene_launch stalled onto 150 ms poll instead of fast confirm: {out}",
        )

    def test_quantized_launch_stays_queued_and_polls_at_transition_cadence(self):
        """Quantized cue_launch returning waiting_to_start keeps .queued (never .playing early)
        and polls faster than the steady-state 150 ms cadence while transitioning."""
        out = _run_node(
            self,
            HARNESS_JS
            + r"""
let playingSlot = 1;
let queuedSlot = -1;
const pollTimes = [];

function makeList() {
  return {
    rolling: true, sample: 48000, sampleRate: 48000, scenes: 8,
    tracks: [{
      trackId: '117', name: 'Synth', dataType: 'audio', playingSlot,
      slots: [
        { slot: 0, empty: false, name: 'Loop 0', regionId: 'r0', state: playingSlot === 0 ? 'running' : (queuedSlot === 0 ? 'waiting_to_start' : 'stopped'), queued: queuedSlot === 0, quantize: 'beat', launchStyle: 'retrigger', lengthSeconds: 2 },
        { slot: 1, empty: false, name: 'Loop 1', regionId: 'r1', state: playingSlot === 1 ? 'running' : 'stopped', queued: false, quantize: 'beat', launchStyle: 'retrigger', lengthSeconds: 2 },
      ],
    }],
  };
}

const { HX, slotEl } = mountHarness(async (name, args) => {
  if (name === 'cue_launch') {
    await new Promise((r) => setTimeout(r, 10));
    queuedSlot = args.slot;
    return {
      trackId: '117', slot: args.slot, empty: false, name: 'Loop ' + args.slot,
      state: 'waiting_to_start', playing: true, activelyPlaying: false, queued: true,
      quantize: 'beat', launchStyle: 'retrigger', lengthSeconds: 2,
    };
  }
  if (name === 'cue_list') {
    pollTimes.push(performance.now());
    return makeList();
  }
  return { ok: true };
});

(async () => {
  HX.cues.apply(makeList());
  pollTimes.length = 0;
  await HX.launch('117', 0);
  const queuedAfterReply = slotEl(0).classList.contains('queued');
  const playingAfterReply = slotEl(0).classList.contains('playing');
  const prevStillPlaying = slotEl(1).classList.contains('playing');
  await new Promise((r) => setTimeout(r, 130));
  const gaps = [];
  for (let i = 1; i < pollTimes.length; i++) gaps.push(pollTimes[i] - pollTimes[i - 1]);
  /* Now beat boundary fires */
  queuedSlot = -1;
  playingSlot = 0;
  const tBoundary = performance.now();
  while (!slotEl(0).classList.contains('playing') && (performance.now() - tBoundary) < 250) {
    await new Promise((r) => setTimeout(r, 4));
  }
  const boundaryToUiMs = slotEl(0).classList.contains('playing') ? (performance.now() - tBoundary) : -1;
  console.log(JSON.stringify({ queuedAfterReply, playingAfterReply, prevStillPlaying, pollCount: pollTimes.length, gaps, boundaryToUiMs }));
  process.exit(0);
})();
""",
        )
        self.assertTrue(out["queuedAfterReply"], "Quantized launch must show .queued after reply")
        self.assertFalse(out["playingAfterReply"], "Quantized launch must NOT show .playing before beat boundary")
        self.assertTrue(out["prevStillPlaying"], "Previous clip must stay .playing while quantized next clip waits")
        self.assertGreaterEqual(out["pollCount"], 2, f"Expected transitioning poll cadence (<150ms): {out}")
        self.assertLess(min(out["gaps"]), 95.0, f"Transitioning poll gap too slow: {out}")
        self.assertGreater(out["boundaryToUiMs"], -0.1)
        self.assertLess(out["boundaryToUiMs"], 110.0, f"Post-boundary UI switch too slow: {out}")

    def test_immediate_stop_suppresses_stale_poll_flicker_and_supersedes_inflight_launch(self):
        """Immediate stop clears cleanly without RT-drain flicker, and an in-flight cue_launch
        that finishes after stop must never re-light .playing."""
        out = _run_node(
            self,
            HARNESS_JS
            + r"""
let enginePlaying = 0;
let stopRequested = false;

function makeList() {
  return {
    rolling: true, sample: 48000, sampleRate: 48000, scenes: 8,
    tracks: [{
      trackId: '117', name: 'Synth', dataType: 'audio', playingSlot: enginePlaying,
      slots: [
        { slot: 0, empty: false, name: 'Loop 0', regionId: 'r0', state: enginePlaying === 0 ? 'running' : 'stopped', queued: false, quantize: 'none', launchStyle: 'retrigger', lengthSeconds: 2 },
        { slot: 1, empty: false, name: 'Loop 1', regionId: 'r1', state: enginePlaying === 1 ? 'running' : 'stopped', queued: false, quantize: 'none', launchStyle: 'retrigger', lengthSeconds: 2 },
      ],
    }],
  };
}

const { HX, slotEl } = mountHarness(async (name, args) => {
  if (name === 'cue_stop') {
    stopRequested = true;
    /* Simulate engine RT cycle taking 30 ms to drain stop */
    setTimeout(() => { enginePlaying = -1; }, 30);
    return { trackId: '117', now: true };
  }
  if (name === 'cue_launch') {
    await new Promise((r) => setTimeout(r, 35));
    return {
      trackId: '117', slot: args.slot, empty: false, name: 'Loop ' + args.slot,
      state: 'running', playing: true, activelyPlaying: true, queued: false, quantize: 'none',
    };
  }
  if (name === 'cue_list') return makeList();
  return { ok: true };
});

(async () => {
  HX.cues.apply(makeList());
  const tStop = performance.now();
  await HX.stopTrackClip('117', { now: true });
  const stopMs = performance.now() - tStop;
  const stoppedImmediate = !slotEl(0).classList.contains('playing');
  /* Simulate a poll landing at +10 ms while engine RT still reports running */
  HX.cues.apply(makeList(), HX.cues._seq());
  const flickeredDuringDrain = slotEl(0).classList.contains('playing');

  /* Now test launch superseded by stop while cue_launch is in flight */
  await new Promise((r) => setTimeout(r, 45));
  const pLaunch = HX.launch('117', 1);
  await new Promise((r) => setTimeout(r, 8));
  await HX.stopTrackClip('117', { now: true });
  await pLaunch;
  const staleLaunchRelit = slotEl(1).classList.contains('playing');

  console.log(JSON.stringify({ stopMs, stoppedImmediate, flickeredDuringDrain, staleLaunchRelit }));
  process.exit(0);
})();
""",
        )
        self.assertTrue(out["stoppedImmediate"])
        self.assertLess(out["stopMs"], 50.0)
        self.assertFalse(out["flickeredDuringDrain"], "Pre-drain cue_list must not flicker stopped slot back to .playing")
        self.assertFalse(out["staleLaunchRelit"], "In-flight cue_launch resolving after stop must not overwrite stop")


class TestDawProxyHotPath(unittest.TestCase):
    def test_without_meter_switch_avoids_copy_for_cue_launch_and_strips_when_present(self):
        launch_msg = {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "cue_launch", "arguments": {"track_id": "117", "slot": 0}},
        }
        out, stripped = DW._without_meter_switch(launch_msg)
        self.assertIs(out, launch_msg)
        self.assertFalse(stripped)

        meter_plain = {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {"name": "meters_get", "arguments": {"route_ids": ["117"]}},
        }
        out_m, stripped_m = DW._without_meter_switch(meter_plain)
        self.assertIs(out_m, meter_plain)
        self.assertFalse(stripped_m)

        meter_sw = {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"name": "meters_get", "arguments": {"route_ids": ["117"], "ensure_rms": True}},
        }
        out_sw, stripped_sw = DW._without_meter_switch(meter_sw)
        self.assertTrue(stripped_sw)
        self.assertNotIn("ensure_rms", out_sw["params"]["arguments"])
        self.assertIn("ensure_rms", meter_sw["params"]["arguments"])

    def test_remember_click_skips_reply_parse_on_non_click_calls(self):
        eng = DW.Engine()
        launch_msg = {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {"name": "cue_launch", "arguments": {"track_id": "117", "slot": 0}},
        }
        # Must return before touching raw JSON bytes
        eng._remember_click(launch_msg, b"NOT_JSON_AT_ALL")


class TestLiveClipLaunchLatency(unittest.TestCase):
    def test_live_dummy_engine_alternating_clip_launch_under_budget(self):
        """Live Dummy-backend QA check (opt-in via HYPNOMIX_TEST_ENGINE):
        n=20 alternating launches of slots 0 & 1 outside quantize via Engine.rpc must stay
        under 50 ms median (80 ms p95 CI-safe), with no stop or quantize regressions."""
        engine_bin = _isolate.real_engine_binary()
        if engine_bin is None:
            self.skipTest(_isolate.NO_ENGINE)

        port = _free_port()
        scratch = Path(tempfile.mkdtemp(prefix="hx-clip-lat-qa-"))
        sess_dir = scratch / "LatSess"
        log_path = scratch / "engine.log"
        env = os.environ.copy()
        for k, sub in (
            ("HOME", "home"),
            ("HYPNOMIX_HOME", "hm"),
            ("HYPNOMIX_APP_HOME", "app"),
            ("HYPNOMIX_USER_HOME", "user"),
        ):
            d = scratch / sub
            d.mkdir(parents=True, exist_ok=True)
            env[k] = str(d)
        env["HYPNOMIX_DISKCARE"] = "off"

        proc = None
        log_f = None
        try:
            log_f = open(log_path, "w", encoding="utf-8")
            proc = subprocess.Popen(
                [
                    str(engine_bin),
                    "--new",
                    "--rate",
                    "48000",
                    "--backend",
                    "None (Dummy)",
                    "--port",
                    str(port),
                    "--no-websockets",
                    "--parent-pid",
                    str(os.getpid()),
                    str(sess_dir),
                    "LatSess",
                ],
                stdout=log_f,
                stderr=subprocess.STDOUT,
                env=env,
            )
            deadline = time.time() + 60.0
            while time.time() < deadline:
                if log_path.exists() and "HYPNOMIX-ENGINE READY" in log_path.read_text(encoding="utf-8", errors="replace"):
                    break
                if proc.poll() is not None:
                    self.fail(f"Engine exited early ({proc.returncode}): {log_path.read_text(encoding='utf-8', errors='replace')[-1000:]}")
                time.sleep(0.1)
            else:
                self.fail("Timed out waiting for Dummy engine ready")

            eng = DW.Engine(attach_url=f"http://127.0.0.1:{port}/mcp")
            eng.attach()
            rpc_id = [0]

            def call(name: str, arguments: dict) -> tuple[dict, float]:
                rpc_id[0] += 1
                msg = {
                    "jsonrpc": "2.0",
                    "id": rpc_id[0],
                    "method": "tools/call",
                    "params": {"name": name, "arguments": arguments},
                }
                t0 = time.perf_counter()
                code, raw = eng.rpc(msg, timeout=15)
                dt_ms = (time.perf_counter() - t0) * 1000.0
                self.assertEqual(code, 200, f"{name} returned HTTP {code}: {raw!r}")
                data = json.loads(raw.decode("utf-8"))
                self.assertNotIn("error", data, f"RPC error on {name}: {data}")
                res = data["result"]
                self.assertFalse(res.get("isError"), f"Tool error on {name}: {res}")
                sc = res.get("structuredContent")
                return (sc if sc is not None else json.loads(res["content"][0]["text"])), dt_ms

            wav0 = scratch / "s0.wav"
            wav1 = scratch / "s1.wav"
            _make_wav(wav0, freq=440.0)
            _make_wav(wav1, freq=660.0)

            call("tracks_add", {"name": "LatTrack", "type": "audio"})
            tl, _ = call("tracks_list", {})
            tid = str(next(x["id"] for x in tl["tracks"] if x["name"] == "LatTrack"))
            call("cue_set_clip", {"track_id": tid, "slot": 0, "file": str(wav0), "quantize": "none"})
            call("cue_set_clip", {"track_id": tid, "slot": 1, "file": str(wav1), "quantize": "none"})
            call("cue_set_global_quantize", {"quantize": "none"})
            time.sleep(0.1)
            call("transport_play", {})
            time.sleep(0.08)
            call("cue_launch", {"track_id": tid, "slot": 1})
            time.sleep(0.06)

            def wait_playing(slot: int, t0: float) -> float:
                while (time.perf_counter() - t0) < 2.0:
                    cl, _ = call("cue_list", {"track_id": tid})
                    tr = cl["tracks"][0]
                    if tr.get("playingSlot") == slot and tr["slots"][slot].get("state") == "running":
                        return (time.perf_counter() - t0) * 1000.0
                    time.sleep(0.001)
                return -1.0

            def wait_stopped(t0: float) -> float:
                while (time.perf_counter() - t0) < 2.0:
                    cl, _ = call("cue_list", {"track_id": tid})
                    tr = cl["tracks"][0]
                    if tr.get("playingSlot") == -1 and all(s.get("state") == "stopped" and not s.get("queued") for s in tr["slots"]):
                        return (time.perf_counter() - t0) * 1000.0
                    time.sleep(0.001)
                return -1.0

            # n = 20 alternating slots 0 and 1 outside quantize
            launch_ms: list[float] = []
            reply_running = 0
            for i in range(20):
                slot = i % 2
                t0 = time.perf_counter()
                rep, _ = call("cue_launch", {"track_id": tid, "slot": slot})
                if rep.get("state") == "running" and rep.get("playing") is True:
                    reply_running += 1
                launch_ms.append(wait_playing(slot, t0))
                time.sleep(0.05)

            self.assertTrue(all(x > 0 for x in launch_ms), f"Timed out waiting for clip to play: {launch_ms}")
            med_launch = statistics.median(launch_ms)
            p95_launch = _pct(launch_ms, 95)
            self.assertGreaterEqual(reply_running, 16, f"Expected cue_launch replies to confirm running: {reply_running}/20")
            self.assertLess(med_launch, 50.0, f"Alternating clip-launch median >= 50 ms: {med_launch:.2f} ms ({launch_ms})")
            self.assertLess(p95_launch, 80.0, f"Alternating clip-launch p95 >= 80 ms: {p95_launch:.2f} ms ({launch_ms})")

            # Stop latency check (no regression vs ~50 ms)
            stop_ms: list[float] = []
            for i in range(6):
                call("cue_launch", {"track_id": tid, "slot": i % 2})
                wait_playing(i % 2, time.perf_counter())
                time.sleep(0.04)
                t0 = time.perf_counter()
                call("cue_stop", {"track_id": tid, "now": True})
                stop_ms.append(wait_stopped(t0))
                time.sleep(0.04)
            self.assertTrue(all(x > 0 for x in stop_ms), f"Timed out waiting for stop: {stop_ms}")
            self.assertLess(statistics.median(stop_ms), 60.0, f"Stop latency regressed: {stop_ms}")

            # Quantized launch check (no regression in quantized beat timing)
            call("cue_set_props", {"track_id": tid, "slot": 0, "quantize": "beat"})
            call("cue_set_props", {"track_id": tid, "slot": 1, "quantize": "beat"})
            time.sleep(0.06)
            beat_samples = 24000  # 120 BPM at 48 kHz
            for i in range(3):
                slot = i % 2
                cl0, _ = call("cue_list", {"track_id": tid})
                s0 = cl0.get("sample", 0)
                if (s0 % beat_samples) / beat_samples > 0.65:
                    time.sleep(0.2)
                    cl0, _ = call("cue_list", {"track_id": tid})
                    s0 = cl0.get("sample", 0)
                expected_beat = int((math.floor(s0 / beat_samples) + 1) * beat_samples)
                rep_q, _ = call("cue_launch", {"track_id": tid, "slot": slot})
                self.assertFalse(rep_q.get("activelyPlaying"), f"Quantized slot must not start actively playing immediately: {rep_q}")
                self.assertNotEqual(rep_q.get("state"), "running", f"Quantized slot must not already be running: {rep_q}")
                self.assertTrue(
                    rep_q.get("queued") is True or rep_q.get("state") == "waiting_to_start",
                    f"Expected quantized slot to queue for beat boundary: {rep_q}",
                )
                dt_q = wait_playing(slot, time.perf_counter())
                self.assertGreater(dt_q, 0.0)
                cl1, _ = call("cue_list", {"track_id": tid})
                # Must not start early before the beat boundary (allow 1 audio buffer quantization tolerance)
                self.assertGreaterEqual(cl1.get("sample", 0) + 1024, expected_beat)
                time.sleep(0.06)

            call("cue_stop", {"now": True})
            call("transport_stop", {})
        finally:
            if proc and proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    proc.kill()
            if log_f:
                log_f.close()
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
