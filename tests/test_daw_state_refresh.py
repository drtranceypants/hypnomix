"""HypnoMix Studio's page after a recording and after a scan (r16 fix-state-refresh): a take shows on the Arrangement
when the recording stops (the armed tracks are read again, no view switch needed), Save and scan clears the unsaved dot,
and the Snapshots list hears of a snapshot the moment Apply has written it.

transport.js runs on the stand-in page of test_daw_keys; live.js, review.js and app.js are held to the source."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from tests.test_daw_transport_loop import ENGINE, run_js
from tests.test_daw_keys import TRACKS
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

JS = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw" / "js"


def read(name):
    return (JS / name).read_text(encoding="utf-8")


STOP = r"""
var timers = [], refreshed = [];
setTimeout = function (f, ms) { timers.push([f, ms]); return 1; };
HX.refreshRegions = function (ids) { refreshed.push(ids.slice()); return Promise.resolve(); };
HX.S.session.tracks[0].arm = true; HX.S.session.tracks[1].arm = true; HX.S.session.tracks[1].real = false;
HX.mcp.stop = function () { return Promise.resolve({}); };
HX.mcp.play = function () { return Promise.resolve({}); };
function settle(f) { var p = Promise.resolve(); for (var i = 0; i < 6; i++) p = p.then(function () {}); p.then(f); }
"""


class StopAfterRecording(unittest.TestCase):
    FILES = ["store.js", "transport.js"]

    def test_stopping_a_recording_reads_the_armed_real_tracks_again_after_300_ms(self):
        r = run_js(self, TRACKS + ENGINE + STOP + r"""
HX.T.playing = true; HX.T.rec = true;
HX.stop();
settle(function () {
  var delays = timers.map(function (t) { return t[1]; }), before = refreshed.length;
  timers.filter(function (t) { return t[1] === 300; }).forEach(function (t) { t[0](); });
  print(JSON.stringify({ delays: delays, before: before, after: refreshed }));
});
""", self.FILES)
        self.assertIn(300, r["delays"])
        self.assertEqual(r["before"], 0)
        self.assertEqual(r["after"], [["a"]])                       # Drums is armed and real; Bass is armed but not the engine's

    def test_a_stop_without_recording_reads_nothing_more(self):
        r = run_js(self, TRACKS + ENGINE + STOP + r"""
HX.T.playing = true; HX.T.rec = false;
HX.stop();
settle(function () { print(JSON.stringify({ delays: timers.map(function (t) { return t[1]; }), n: refreshed.length })); });
""", self.FILES)
        self.assertNotIn(300, r["delays"])
        self.assertEqual(r["n"], 0)

    def test_the_regions_round_always_includes_the_armed_tracks(self):
        live = read("live.js")
        self.assertIn("const armed = withRegions.filter((t) => t.arm);", live)
        self.assertIn("...slice('regions', withRegions, S.ui.trackId), ...armed", live)


class SaveAndScanAndSnapshots(unittest.TestCase):
    def test_the_scan_clears_the_unsaved_dot(self):
        app, rv = read("app.js"), read("review.js")
        self.assertIn("HX.markSaved = function () { HX.dirty = false; dirtyAt = performance.now(); syncSave(); };", app)
        self.assertIn("if (HX.markSaved) HX.markSaved();", rv)

    def test_a_written_snapshot_refreshes_the_snapshots_list(self):
        rv = read("review.js")
        self.assertIn("R.lastOut = r.out; R.confirm = 'open';\n          if (HX.refreshSnapshots) HX.refreshSnapshots()", rv)


def _run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    proc = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_timeouts.scaled(20),
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"node exited {proc.returncode}:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return json.loads(proc.stdout.strip().splitlines()[-1])


class LivePollingReconnectAndStartingTests(unittest.TestCase):
    def _live_harness(self) -> str:
        return r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const JS_DIR = __JS_DIR__;

let nowMs = 1000;
global.performance = { now: () => nowMs };
let nextTid = 1;
const scheduled = [];
global.setTimeout = (fn, ms) => {
  const id = nextTid++;
  scheduled.push({ id, fn, ms, cleared: false });
  return id;
};
global.clearTimeout = (id) => {
  for (const t of scheduled) if (t.id === id) t.cleared = true;
};

const winListeners = {};
const docListeners = {};
global.location = { protocol: 'http:', host: '127.0.0.1:8799' };
global.navigator = { onLine: true };
global.document = {
  hidden: false,
  addEventListener(ev, fn) { (docListeners[ev] = docListeners[ev] || []).push(fn); },
};

const wsInstances = [];
global.WebSocket = function (url) {
  this.url = url;
  this.closed = false;
  this.close = () => { this.closed = true; };
  wsInstances.push(this);
};

const subs = {}, emitted = [], toasts = [], rpcCalls = [];
let rpcImpl = async () => ({ rolling: false, sample: 0 });
global.window = {
  addEventListener(ev, fn) { (winListeners[ev] = winListeners[ev] || []).push(fn); },
  HX: {
    S: {
      session: {
        name: 'Test Song', tempo: 120, sampleRate: 48000, meter: [4, 4],
        loop: { on: false, start: 0, end: 16 }, tracks: [], returns: [], master: { id: 'm', meter: { l: -120, r: -120, pk: -120, pkT: 0 } },
      },
      ui: { trackId: null, bottom: 'devices' }, history: [], future: [],
    },
    T: { playing: false, rec: false, speed: 1, stopBeat: 0, anchorBeat: 0, anchorT: 0, trim: 0 },
    BROWSER: { items: { afx: [], mfx: [], plug: [], hx: [], inst: [], proj: [], user: [], other: [] }, cats: [], places: [] },
    allTracks: () => [],
    track: () => null,
    secToBeats: (s) => s * 2,
    beatsToSec: (b) => b / 2,
    pos: () => 0,
    clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
    $: () => null,
    on(ev, fn) { (subs[ev] = subs[ev] || []).push(fn); },
    emit(ev, d) { emitted.push([ev, d]); (subs[ev] || []).slice().forEach((fn) => fn(d)); },
    toast(m) { toasts.push(m); },
    log() {},
    api: { inApp: true, post: async () => ({}) },
    mcp: {
      endpoint: '/mcp',
      connected: true,
      _starting: false,
      _importing: false,
      tools: ['meters_get', 'transport_get_state', 'tracks_list', 'session_get_info', 'export_status', 'markers_list', 'plugin_list_available'],
      has(n) { return this.tools.includes(n); },
      async rpc(method, params) {
        rpcCalls.push(params && params.name ? params.name : method);
        return rpcImpl(method, params);
      },
      disconnect() { this.connected = false; },
    },
  },
};
global.HX = window.HX;
vm.runInThisContext(fs.readFileSync(path.join(JS_DIR, 'live.js'), 'utf8'), { filename: 'live.js' });
const flush = () => new Promise((r) => setImmediate(r));
function runTimers(filterFn) {
  const ready = scheduled.filter((t) => !t.cleared && (!filterFn || filterFn(t)));
  ready.forEach((t) => { t.cleared = true; });
  for (const t of ready) t.fn();
}
""".replace("__JS_DIR__", json.dumps(str(JS)))

    def test_stream_fresh_resets_fails_and_emits_engine_ok(self):
        res = _run_node(
            self._live_harness()
            + r"""
            (async () => {
              rpcImpl = async (m, p) => {
                if (p && p.name === 'meters_get') throw new Error('HTTP 502');
                return { rolling: false, sample: 0, jobs: [] };
              };
              HX.liveEngine.start();
              await flush();
              // Initial tick failed once (fails=1); 7 more ticks reach fails=8 and emit engine 'lost'
              for (let i = 0; i < 7; i++) {
                runTimers((t) => t.ms === 1000);
                await flush();
              }
              const lostCount = emitted.filter((e) => e[0] === 'engine' && e[1] === 'lost').length;

              // WS meter stream reconnects and delivers a fresh frame
              nowMs = 2000;
              const ws = wsInstances[0];
              ws.onmessage({ data: JSON.stringify({ type: 'meters', routes: [], rolling: false, sample: 0, timeMs: Date.now() }) });
              const okBeforeTick = emitted.filter((e) => e[0] === 'engine' && e[1] === 'ok').length;

              // Next scheduled tick (1000ms from failure #8) sees streamFresh() === true and clears 'lost'
              nowMs = 2100;
              runTimers((t) => t.ms === 1000);
              await flush();
              const okAfterTick = emitted.filter((e) => e[0] === 'engine' && e[1] === 'ok').length;

              // If WS drops later, a single failure leaves fails=1 (it reset to 0)
              nowMs = 4000;
              ws.onclose();
              await flush();
              const lostAfterSingleFail = emitted.filter((e) => e[0] === 'engine' && e[1] === 'lost').length;

              console.log(JSON.stringify({ lostCount, okBeforeTick, okAfterTick, lostAfterSingleFail }));
            })();
            """
        )
        self.assertEqual(res["lostCount"], 1)
        self.assertEqual(res["okBeforeTick"], 0)
        self.assertEqual(res["okAfterTick"], 1)
        self.assertEqual(res["lostAfterSingleFail"], 1)

    def test_polling_and_ws_pause_when_offline_starting_or_down_states(self):
        res = _run_node(
            self._live_harness()
            + r"""
            (async () => {
              const counts = {};
              const measure = async (label, setup) => {
                rpcCalls.length = 0;
                wsInstances.length = 0;
                setup();
                HX.liveEngine.start();
                await flush();
                for (let i = 0; i < 4; i++) {
                  runTimers();
                  await flush();
                }
                counts[label] = { rpc: rpcCalls.length, ws: wsInstances.length };
                HX.liveEngine.stop();
                await flush();
              };

              await measure('offline', () => { navigator.onLine = false; HX.mcp._starting = false; HX.engineState = { state: 'running' }; });
              await measure('startingFlag', () => { navigator.onLine = true; HX.mcp._starting = true; HX.engineState = { state: 'running' }; });
              for (const st of ['starting', 'stopped', 'failed', 'crashed', 'exited']) {
                await measure('state_' + st, () => { navigator.onLine = true; HX.mcp._starting = false; HX.engineState = { state: st }; });
              }

              // Resumes cleanly when returning to running and emitting engine-app
              rpcCalls.length = 0;
              wsInstances.length = 0;
              navigator.onLine = true;
              HX.mcp._starting = false;
              HX.engineState = { state: 'starting' };
              HX.liveEngine.start();
              await flush();
              const whileStarting = { rpc: rpcCalls.length, ws: wsInstances.length };
              HX.engineState = { state: 'running' };
              HX.emit('engine-app', HX.engineState);
              await flush();
              const afterRunning = { rpc: rpcCalls.length, ws: wsInstances.length };

              console.log(JSON.stringify({ counts, whileStarting, afterRunning }));
            })();
            """
        )
        for label, c in res["counts"].items():
            self.assertEqual(c, {"rpc": 0, "ws": 0}, f"Expected zero polls/WS while {label}, got {c}")
        self.assertEqual(res["whileStarting"], {"rpc": 0, "ws": 0})
        self.assertGreater(res["afterRunning"]["rpc"], 0)
        self.assertEqual(res["afterRunning"]["ws"], 1)

    def test_ch04_does_not_emit_live_or_engine_ok_while_starting(self):
        res = _run_node(
            self._live_harness()
            + r"""
            (async () => {
              HX.engineState = { state: 'starting' };
              HX.liveEngine.start();
              await flush();
              const liveWhileStarting = emitted.filter((e) => e[0] === 'live').length;

              // Even if engine-app runs and transitions to running, 'live' only emits once ready
              HX.engineState = { state: 'running' };
              HX.emit('engine-app', HX.engineState);
              await flush();
              const liveAfterRunning = emitted.filter((e) => e[0] === 'live').length;

              // Stray meter frame during starting does not emit 'live'
              HX.liveEngine.stop();
              emitted.length = 0;
              HX.engineState = { state: 'running' };
              HX.liveEngine.start();
              await flush();
              emitted.length = 0;
              HX.engineState = { state: 'starting' };
              wsInstances[wsInstances.length - 1].onmessage({ data: JSON.stringify({ type: 'meters', routes: [] }) });
              const liveOnStrayFrameWhileStarting = emitted.filter((e) => e[0] === 'live').length;

              console.log(JSON.stringify({ liveWhileStarting, liveAfterRunning, liveOnStrayFrameWhileStarting }));
            })();
            """
        )
        self.assertEqual(res["liveWhileStarting"], 0)
        self.assertEqual(res["liveAfterRunning"], 1)
        self.assertEqual(res["liveOnStrayFrameWhileStarting"], 0)

    def test_settings_restart_sets_starting_and_resets_transport_playing(self):
        res = _run_node(
            r"""
            const fs = require('fs');
            const vm = require('vm');
            const path = require('path');
            const JS_DIR = __JS_DIR__;

            global.document = {
              activeElement: null,
              createElement: () => ({ style: {}, classList: { add() {}, remove() {}, toggle() {} }, setAttribute() {}, append() {}, replaceChildren() {}, addEventListener() {} }),
              querySelector: () => null,
              querySelectorAll: () => [],
              addEventListener: () => {},
            };
            const emitted = [], observedDuringRestart = [];
            let guardReply = { ok: true, restarted: true, restart_required: false, settings: { audio: { buffer_size: 128 } } };
            global.window = {
              addEventListener() {},
              HX: {
                $: () => null,
                h: () => ({}),
                T: { playing: true },
                mcp: { connected: true, _starting: false, tools: [] },
                api: { inApp: true, get: async () => ({}), post: async () => ({}) },
                emit(ev, d) { emitted.push([ev, d]); },
                toast() {},
                async guardedPost(url, payload, msg, opts) {
                  if (guardReply === null) return null;
                  if (opts && opts.before) opts.before();
                  observedDuringRestart.push({ starting: window.HX.mcp._starting, playing: window.HX.T.playing, url, restart: payload.restart });
                  return guardReply;
                },
              },
            };
            global.HX = window.HX;
            vm.runInThisContext(fs.readFileSync(path.join(JS_DIR, 'settings.js'), 'utf8'), { filename: 'settings.js' });

            (async () => {
              // 1. Restart confirmed -> _starting is true during POST, false after; T.playing resets to false
              await HX.settings.applyAudio(true);
              const afterRestart = { starting: HX.mcp._starting, playing: HX.T.playing, transportEmits: emitted.filter((e) => e[0] === 'transport').length };

              // 2. Cancelled Save/Discard prompt -> T.playing remains untouched and _starting clears
              HX.T.playing = true;
              emitted.length = 0;
              guardReply = null;
              await HX.settings.applyAudio(true);
              const afterCancel = { starting: HX.mcp._starting, playing: HX.T.playing, transportEmits: emitted.filter((e) => e[0] === 'transport').length };

              console.log(JSON.stringify({ observedDuringRestart, afterRestart, afterCancel }));
            })();
            """.replace("__JS_DIR__", json.dumps(str(JS)))
        )
        self.assertEqual(res["observedDuringRestart"][0], {"starting": True, "playing": False, "url": "/api/daw/audio", "restart": True})
        self.assertEqual(res["afterRestart"]["starting"], False)
        self.assertEqual(res["afterRestart"]["playing"], False)
        self.assertGreaterEqual(res["afterRestart"]["transportEmits"], 1)
        self.assertEqual(res["afterCancel"], {"starting": False, "playing": True, "transportEmits": 0})

    def test_ws_meter_grace_window_and_slow_fallback_when_open(self):
        res = _run_node(
            self._live_harness()
            + r"""
            (async () => {
              const els = {
                '#loudField': { hidden: true },
                '#loudStatus': { hidden: true },
                '#loudM': { textContent: '' },
                '#loudS': { textContent: '' },
                '#loudTP': { textContent: '' },
                '#loudC': { textContent: '' },
              };
              HX.$ = (sel) => els[sel] || null;
              HX.T.playing = true;
              rpcImpl = async () => ({ structuredContent: { rolling: HX.T.playing, sample: 48000, jobs: [] } });

              HX.liveEngine.start();
              await flush();

              // Connect open WS and push a meter frame with LUFS data at t=1000
              const ws = wsInstances[0];
              ws.readyState = 1;
              nowMs = 1000;
              ws.onmessage({
                data: JSON.stringify({
                  type: 'meters',
                  routes: [],
                  master: { id: 'm', peakDb: [-6, -6], rmsDb: [-12, -12], momentaryLufs: -14.0, shortTermLufs: -14.2, integratedLufs: -14.5, truePeakDb: -1.1, maxTruePeakDb: -1.0, correlation: 0.9 },
                  rolling: true,
                  sample: 48000,
                  timeMs: Date.now(),
                }),
              });

              // Fire the initial 25ms tick timer so tick enters streamFresh() branch
              rpcCalls.length = 0;
              nowMs = 1025;
              runTimers((t) => t.ms === 25);
              await flush();

              // Across 2400ms since ST.last (t=1000 -> t=3400), streamFresh holds with 0 HTTP meters_get calls
              for (const t of [1500, 2000, 2500, 3000, 3400]) {
                nowMs = t;
                runTimers((tm) => tm.ms === 500);
                await flush();
              }
              const metersDuringGrace = rpcCalls.filter((n) => n === 'meters_get').length;
              const loudHiddenDuringGrace = els['#loudField'].hidden;
              const masterDuringGrace = !!HX.liveEngine.master;

              // Past 2500ms quiet (t=3600) while WS is still open: one fallback poll, scheduled >= 500ms (not 25ms)
              nowMs = 3600;
              const beforeStaleLen = scheduled.length;
              runTimers((tm) => tm.ms === 500);
              await flush();
              const metersAfterStale = rpcCalls.filter((n) => n === 'meters_get').length;
              const staleTickDelays = scheduled.slice(beforeStaleLen).filter((tm) => tm.ms > 0 && tm.ms < 1000).map((tm) => tm.ms);
              const loudHiddenWhileOpenStale = els['#loudField'].hidden;
              const masterWhileOpenStale = !!HX.liveEngine.master;

              // After ws.onclose(), loudness clears and fast PLAY_MS (25ms) cadence resumes
              nowMs = 4500;
              const beforeCloseLen = scheduled.length;
              ws.readyState = 3;
              ws.onclose();
              await flush();
              const closeTickDelays = scheduled.slice(beforeCloseLen).filter((tm) => tm.ms > 0 && tm.ms < 1000).map((tm) => tm.ms);
              const loudHiddenAfterClose = els['#loudField'].hidden;
              const masterAfterClose = HX.liveEngine.master;

              // When stopped, fast cadence switches cleanly to STOP_MS (120ms)
              HX.T.playing = false;
              const beforeStopLen = scheduled.length;
              runTimers((tm) => tm.ms === 25);
              await flush();
              const stoppedTickDelays = scheduled.slice(beforeStopLen).filter((tm) => tm.ms > 0 && tm.ms < 1000).map((tm) => tm.ms);

              console.log(JSON.stringify({
                metersDuringGrace,
                loudHiddenDuringGrace,
                masterDuringGrace,
                metersAfterStale,
                staleTickDelays,
                loudHiddenWhileOpenStale,
                masterWhileOpenStale,
                closeTickDelays,
                loudHiddenAfterClose,
                masterAfterClose,
                stoppedTickDelays,
              }));
            })();
            """
        )
        self.assertEqual(res["metersDuringGrace"], 0)
        self.assertFalse(res["loudHiddenDuringGrace"])
        self.assertTrue(res["masterDuringGrace"])
        self.assertEqual(res["metersAfterStale"], 1)
        self.assertEqual(res["staleTickDelays"], [500])
        self.assertFalse(res["loudHiddenWhileOpenStale"])
        self.assertTrue(res["masterWhileOpenStale"])
        self.assertEqual(res["closeTickDelays"], [25])
        self.assertTrue(res["loudHiddenAfterClose"])
        self.assertIsNone(res["masterAfterClose"])
        self.assertEqual(res["stoppedTickDelays"], [120])

    def test_read_all_auto_bounded_concurrency_stopped_vs_playing(self):
        res = _run_node(
            self._live_harness()
            + r"""
            (async () => {
              HX.mcp.tools.push('automation_list');
              const tracks = Array.from({ length: 10 }, (_, i) => ({ id: 't' + i, real: true }));
              const autoSet = {};
              HX.allTracks = () => tracks;
              HX.track = (id) => tracks.find((t) => t.id === id) || null;
              HX.setAuto = (id, st) => { autoSet[id] = st; };

              let concurrent = 0, maxConcurrent = 0, totalAuto = 0;
              const pendingAuto = [];
              rpcImpl = async (m, p) => {
                if (p && p.name === 'automation_list') {
                  totalAuto++;
                  concurrent++;
                  if (concurrent > maxConcurrent) maxConcurrent = concurrent;
                  await new Promise((resolve) => pendingAuto.push(resolve));
                  concurrent--;
                  return { structuredContent: { controls: [{ control: 'fader', state: 'manual' }] } };
                }
                return { structuredContent: { rolling: HX.T.playing, sample: 0, jobs: [] } };
              };

              const drainAuto = async () => {
                while (pendingAuto.length) {
                  const batch = pendingAuto.splice(0, pendingAuto.length);
                  batch.forEach((r) => r());
                  await flush();
                }
              };

              // 1. Stopped: runs up to 4 workers concurrently across 10 tracks
              HX.T.playing = false;
              HX.liveEngine.start();
              await flush();
              runTimers((t) => t.ms === 0);
              await flush();
              const initialInFlightStopped = pendingAuto.length;
              await drainAuto();
              const stopped = {
                initialInFlight: initialInFlightStopped,
                maxConcurrent,
                totalAuto,
                autoCount: Object.keys(autoSet).length,
              };

              // 2. Playing: caps concurrency at 1 worker across 10 tracks
              concurrent = 0; maxConcurrent = 0; totalAuto = 0;
              for (const k of Object.keys(autoSet)) delete autoSet[k];
              HX.T.playing = true;
              HX.emit('session');
              await flush();
              runTimers((t) => t.ms === 0);
              await flush();
              const initialInFlightPlaying = pendingAuto.length;
              await drainAuto();
              const playing = {
                initialInFlight: initialInFlightPlaying,
                maxConcurrent,
                totalAuto,
                autoCount: Object.keys(autoSet).length,
              };

              console.log(JSON.stringify({ stopped, playing }));
            })();
            """
        )
        self.assertEqual(res["stopped"]["initialInFlight"], 4)
        self.assertGreater(res["stopped"]["maxConcurrent"], 1)
        self.assertLessEqual(res["stopped"]["maxConcurrent"], 4)
        self.assertEqual(res["stopped"]["totalAuto"], 10)
        self.assertEqual(res["stopped"]["autoCount"], 10)

        self.assertEqual(res["playing"]["initialInFlight"], 1)
        self.assertEqual(res["playing"]["maxConcurrent"], 1)
        self.assertEqual(res["playing"]["totalAuto"], 10)
        self.assertEqual(res["playing"]["autoCount"], 10)

    def test_sl01_ws_close_and_reconnect_do_not_reemit_live(self):
        res = _run_node(
            self._live_harness()
            + r"""
            (async () => {
              const liveCount = () => emitted.filter((e) => e[0] === 'live').length;
              HX.liveEngine.start();
              await flush();
              const afterStart = liveCount();

              // Open WS and deliver multiple meter frames: must not re-emit 'live'
              const ws1 = wsInstances[0];
              ws1.readyState = 1;
              nowMs = 1100;
              ws1.onmessage({ data: JSON.stringify({ type: 'meters', routes: [], rolling: false, sample: 0, timeMs: Date.now() }) });
              nowMs = 1150;
              ws1.onmessage({ data: JSON.stringify({ type: 'meters', routes: [], rolling: false, sample: 0, timeMs: Date.now() }) });
              const afterFirstStream = liveCount();

              // WS closes on sleep/idle (fallback to polling): NEVER emits 'live'
              nowMs = 2000;
              ws1.readyState = 3;
              ws1.onclose();
              await flush();
              const afterWsClose = liveCount();

              // WS reconnects and resumes streaming within same epoch: STILL does not re-emit 'live'
              nowMs = 4500;
              runTimers((t) => t.ms >= 1000 && t.ms <= 30000);
              await flush();
              const ws2 = wsInstances[1];
              if (ws2) {
                ws2.readyState = 1;
                ws2.onmessage({ data: JSON.stringify({ type: 'meters', routes: [], rolling: false, sample: 0, timeMs: Date.now() }) });
              }
              const afterWsReconnect = liveCount();

              // Genuine disconnect + reconnect hydrates once for disconnect and once for new epoch
              HX.mcp.disconnect();
              await flush();
              const afterDisconnect = liveCount();
              HX.mcp.connected = true;
              HX.liveEngine.start();
              await flush();
              const afterNewEpochStart = liveCount();

              console.log(JSON.stringify({
                afterStart,
                afterFirstStream,
                afterWsClose,
                hasSecondWs: !!ws2,
                afterWsReconnect,
                afterDisconnect,
                afterNewEpochStart,
              }));
            })();
            """
        )
        self.assertEqual(res["afterStart"], 1)
        self.assertEqual(res["afterFirstStream"], 1)
        self.assertEqual(res["afterWsClose"], 1)
        self.assertTrue(res["hasSecondWs"])
        self.assertEqual(res["afterWsReconnect"], 1)
        self.assertEqual(res["afterDisconnect"], 2)
        self.assertEqual(res["afterNewEpochStart"], 3)

    def test_sl02_lost_fires_after_three_failures_and_freezes_transport_without_transient_false_alarm(self):
        res = _run_node(
            self._live_harness()
            + r"""
            (async () => {
              let freezeCalls = 0;
              let shouldFail = true;
              HX.T.playing = true;
              HX.freezeTransport = () => {
                freezeCalls++;
                HX.T.playing = false;
              };
              rpcImpl = async (m, p) => {
                if (p && p.name === 'meters_get' && shouldFail) throw new Error('timed out after 4000 ms');
                return { structuredContent: { rolling: HX.T.playing, sample: 0, jobs: [] } };
              };

              // 1. Initial tick fails once (fails=1); 2nd tick fails (fails=2): no 'lost' yet, transport keeps playing
              HX.liveEngine.start();
              await flush();
              runTimers((t) => t.ms === 1000);
              await flush();
              const afterTwoFails = {
                lost: emitted.filter((e) => e[0] === 'engine' && e[1] === 'lost').length,
                freezeCalls,
                playing: HX.T.playing,
              };

              // 2. Transient recovery resets counter so another pair of errors still does not false-alarm
              shouldFail = false;
              runTimers((t) => t.ms === 1000);
              await flush();
              shouldFail = true;
              for (let i = 0; i < 2; i++) {
                runTimers((t) => t.ms === 25 || t.ms === 1000);
                await flush();
              }
              const afterRecoveredThenTwoFails = {
                lost: emitted.filter((e) => e[0] === 'engine' && e[1] === 'lost').length,
                freezeCalls,
                playing: HX.T.playing,
              };

              // 3. 3rd consecutive failure while WS is stale/closed emits 'engine', 'lost' and calls freezeTransport()
              runTimers((t) => t.ms === 1000);
              await flush();
              const afterThreeFails = {
                lost: emitted.filter((e) => e[0] === 'engine' && e[1] === 'lost').length,
                freezeCalls,
                playing: HX.T.playing,
              };

              // 4. 4th failure does not duplicate 'lost'; recovery emits 'ok'
              runTimers((t) => t.ms === 1000);
              await flush();
              const afterFourFailsLost = emitted.filter((e) => e[0] === 'engine' && e[1] === 'lost').length;
              shouldFail = false;
              runTimers((t) => t.ms === 1000);
              await flush();
              const okCount = emitted.filter((e) => e[0] === 'engine' && e[1] === 'ok').length;

              // 5. While WS stream IS fresh, 3+ meters_get errors do NOT emit 'lost'
              emitted.length = 0;
              freezeCalls = 0;
              HX.T.playing = true;
              const ws = wsInstances[0];
              ws.readyState = 1;
              shouldFail = true;
              for (let i = 0; i < 4; i++) {
                nowMs += 100;
                ws.onmessage({ data: JSON.stringify({ type: 'meters', routes: [], rolling: true, sample: 4800, timeMs: Date.now() }) });
                runTimers((t) => t.ms === 25 || t.ms === 120 || t.ms === 500 || t.ms === 1000);
                await flush();
              }
              const lostWhileStreamFresh = emitted.filter((e) => e[0] === 'engine' && e[1] === 'lost').length;

              console.log(JSON.stringify({
                afterTwoFails,
                afterRecoveredThenTwoFails,
                afterThreeFails,
                afterFourFailsLost,
                okCount,
                lostWhileStreamFresh,
              }));
            })();
            """
        )
        self.assertEqual(res["afterTwoFails"], {"lost": 0, "freezeCalls": 0, "playing": True})
        self.assertEqual(res["afterRecoveredThenTwoFails"], {"lost": 0, "freezeCalls": 0, "playing": True})
        self.assertEqual(res["afterThreeFails"], {"lost": 1, "freezeCalls": 1, "playing": False})
        self.assertEqual(res["afterFourFailsLost"], 1)
        self.assertEqual(res["okCount"], 1)
        self.assertEqual(res["lostWhileStreamFresh"], 0)

    def test_spd_bug_a_locate_during_play_protects_from_ws_rolling_false(self):
        res = _run_node(
            r"""
            const fs = require('fs');
            const vm = require('vm');
            const path = require('path');
            const JS_DIR = __JS_DIR__;

            let nowMs = 1000;
            global.performance = { now: () => nowMs };
            let nextTid = 1;
            const scheduled = [];
            global.setTimeout = (fn, ms) => {
              const id = nextTid++;
              scheduled.push({ id, fn, ms, cleared: false });
              return id;
            };
            global.clearTimeout = (id) => {
              for (const t of scheduled) if (t.id === id) t.cleared = true;
            };
            global.requestAnimationFrame = () => 1;
            global.location = { protocol: 'http:', host: '127.0.0.1:8799', port: '8799' };
            global.navigator = { onLine: true };
            global.document = { hidden: false, addEventListener() {} };

            const wsInstances = [];
            global.WebSocket = function (url) {
              this.url = url;
              this.readyState = 1;
              this.close = () => { this.readyState = 3; };
              wsInstances.push(this);
            };

            let resolveLocate = null;
            const rpcHistory = [];
            global.fetch = async (url, init) => {
              const body = JSON.parse(init.body);
              const name = body.params && body.params.name;
              rpcHistory.push({ name, args: body.params && body.params.arguments });
              if (name === 'transport_locate_sample') {
                await new Promise((r) => { resolveLocate = r; });
                return { ok: true, status: 200, text: async () => JSON.stringify({ jsonrpc: '2.0', id: body.id, result: { structuredContent: {} } }) };
              }
              return { ok: true, status: 200, text: async () => JSON.stringify({ jsonrpc: '2.0', id: body.id, result: { structuredContent: { rolling: name === 'transport_play', sample: 192000, jobs: [] } } }) };
            };

            const subs = {};
            global.window = {
              HX_TOKEN: 'tok',
              HX_VERSION: '1.1.0',
              addEventListener() {},
              HX: {
                S: {
                  session: {
                    name: 'Test Song', tempo: 120, sampleRate: 48000, meter: [4, 4], lengthBeats: 64,
                    loop: { on: false, start: 0, end: 16 }, tracks: [], returns: [],
                    master: { id: 'm', faderDb: 0, devices: [], meter: { l: -120, r: -120, pk: -120, pkT: 0 } },
                  },
                  launched: {},
                  ui: { trackId: null, bottom: 'devices', view: 'arrange' }, history: [], future: [],
                },
                allTracks: () => [],
                track: () => null,
                secToBeats: (s) => s * 2,
                beatsToSec: (b) => b / 2,
                clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
                $: () => null,
                on(ev, fn) { (subs[ev] = subs[ev] || []).push(fn); },
                emit(ev, d) { (subs[ev] || []).slice().forEach((fn) => fn(d)); },
                toast() {},
                log() {},
              },
            };
            global.HX = window.HX;
            for (const f of ['mcp.js', 'transport.js', 'live.js']) {
              vm.runInThisContext(fs.readFileSync(path.join(JS_DIR, f), 'utf8'), { filename: f });
            }
            const flush = () => new Promise((r) => setImmediate(r));

            (async () => {
              HX.mcp.connected = true;
              HX.mcp.tools = ['meters_get', 'transport_get_state', 'transport_locate_sample', 'transport_play', 'transport_stop'];
              HX.liveEngine.start();
              await flush();
              const ws = wsInstances[0];

              // Start playback from beat 8 while stopped: transport_locate_sample runs before T.graceUntil is set
              const playPromise = HX.play(8);
              await flush();

              const locatingUntilWhilePending = HX._locatingUntil;
              const playingWhilePending = HX.T.playing;

              // Simulate 20 Hz WS rolling:false frames arriving during the ~100ms locate RPC
              nowMs = 1050;
              ws.onmessage({ data: JSON.stringify({ type: 'meters', routes: [], rolling: false, sample: 0, timeMs: Date.now() }) });
              nowMs = 1100;
              ws.onmessage({ data: JSON.stringify({ type: 'meters', routes: [], rolling: false, sample: 0, timeMs: Date.now() }) });

              const playingAfterWsFrames = HX.T.playing;
              const posAfterWsFrames = HX.pos();

              // Resolve locate -> transport.js must proceed to transport_play and set T.graceUntil
              nowMs = 1120;
              resolveLocate();
              await playPromise;
              await flush();

              // Another rolling:false frame right after locate resolves must also be skipped
              nowMs = 1150;
              ws.onmessage({ data: JSON.stringify({ type: 'meters', routes: [], rolling: false, sample: 192000, timeMs: Date.now() }) });

              console.log(JSON.stringify({
                locatingUntilWhilePending,
                playingWhilePending,
                playingAfterWsFrames,
                posAfterWsFrames,
                playCalls: rpcHistory.filter((c) => c.name === 'transport_play').length,
                locateSample: (rpcHistory.find((c) => c.name === 'transport_locate_sample') || {}).args,
                finalPlaying: HX.T.playing,
                graceUntil: HX.T.graceUntil,
              }));
            })();
            """.replace("__JS_DIR__", json.dumps(str(JS)))
        )
        self.assertGreater(res["locatingUntilWhilePending"], 1000)
        self.assertTrue(res["playingWhilePending"])
        self.assertTrue(res["playingAfterWsFrames"])
        self.assertGreaterEqual(res["posAfterWsFrames"], 8.0)
        self.assertEqual(res["playCalls"], 1)
        self.assertEqual(res["locateSample"], {"sample": 192000})
        self.assertTrue(res["finalPlaying"])
        self.assertGreater(res["graceUntil"], 1120)


if __name__ == "__main__":
    unittest.main()
