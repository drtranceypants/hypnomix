"""Tests for M4L standalone auto-engine-shutdown, lightweight LiveAPI sync, and smooth `/m4l-chat` UI."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from hypnomix.app import chat as CH
from hypnomix.app import daw as DW
from hypnomix.app import device as D
from hypnomix.app import m4l_chat_device as MCD
from hypnomix.app import m4l_chat_ui as MCU
from hypnomix.app import server as S
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)


def _minimal_template(path):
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


class StandaloneEngineShutdownTests(unittest.TestCase):
    def setUp(self):
        MCU.reset_state()
        self.orig_eng = DW.ENGINE
        self.orig_paused = DW._PAUSED_FOR_M4L
        self.orig_inflight = DW._PAUSE_M4L_IN_FLIGHT
        DW._PAUSED_FOR_M4L = False
        DW._PAUSE_M4L_IN_FLIGHT = False

    def tearDown(self):
        DW.ENGINE = self.orig_eng
        DW._PAUSED_FOR_M4L = self.orig_paused
        DW._PAUSE_M4L_IN_FLIGHT = self.orig_inflight
        MCU.reset_state()

    def test_fast_noop_when_engine_is_not_running(self):
        eng = DW.Engine()
        DW.ENGINE = eng
        # Warm once, then verify sub-millisecond O(1) fast path over 1,000 calls
        r0 = DW.pause_engine_for_m4l("m4l")
        self.assertEqual(r0, {"was_running": False, "engine_running": False})
        self.assertFalse(DW._PAUSED_FOR_M4L)

        t0 = time.perf_counter()
        for _ in range(1000):
            DW.pause_engine_for_m4l("m4l")
        avg_us = ((time.perf_counter() - t0) / 1000.0) * 1_000_000.0
        self.assertLess(avg_us, 50.0, f"expected fast O(1) check, got {avg_us:.2f} us/call")

    def test_pause_engine_for_m4l_saves_stops_process_and_blocks_auto_respawn(self):
        eng = DW.Engine()
        DW.ENGINE = eng
        popen_kw = dict(
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        if hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
            popen_kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            **popen_kw,
        )
        saved_calls = []

        def fake_post_json(url, payload, timeout=1.5):
            time.sleep(0.08)  # simulate slow RPC to prove caller returns immediately without blocking
            saved_calls.append((url, payload, timeout))
            return 200, b'{"jsonrpc":"2.0","id":1,"result":{"content":[{"type":"text","text":"ok"}]}}'

        try:
            eng.proc = proc
            eng.mode = "engine"
            eng.state = "running"
            eng.port = 49123

            with mock.patch.object(DW, "post_json", side_effect=fake_post_json):
                t0 = time.perf_counter()
                res = DW.pause_engine_for_m4l("m4l_test")
                elapsed_ms = (time.perf_counter() - t0) * 1000.0

                self.assertTrue(res["was_running"])
                self.assertFalse(res["engine_running"])
                self.assertTrue(res["paused_for_m4l"])
                self.assertTrue(DW._PAUSED_FOR_M4L)
                self.assertLess(elapsed_ms, 25.0, f"pause_engine_for_m4l blocked for {elapsed_ms:.2f} ms")

                # Wait for background daemon shutdown thread to finish saving & stopping proc
                deadline = time.time() + 4.0
                while (proc.poll() is None or DW._PAUSE_M4L_IN_FLIGHT) and time.time() < deadline:
                    time.sleep(0.02)

            self.assertIsNotNone(proc.poll(), "engine subprocess was not terminated")
            self.assertEqual(eng.state, "stopped")
            self.assertIsNone(eng.proc)
            self.assertEqual(len(saved_calls), 1)
            self.assertEqual(saved_calls[0][1]["params"]["name"], "session_save")

            # Crash/exit watcher restart must NOT respawn while _PAUSED_FOR_M4L is True
            with eng._transition():
                self.assertIsNone(eng._spawn(_restart_gen=eng._gen))
            self.assertTrue(DW._PAUSED_FOR_M4L)

            # Explicit user Start via /api/daw/engine/start clears _PAUSED_FOR_M4L
            with mock.patch.object(eng, "_spawn", return_value=None):
                code, st = DW.handle_post("/api/daw/engine/start", {})
                self.assertEqual(code, 200)
                self.assertFalse(DW._PAUSED_FOR_M4L)
                self.assertFalse(st["paused_for_m4l"])
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)
            for pipe in (proc.stdout, proc.stderr):
                if pipe:
                    pipe.close()

    def test_server_m4l_endpoints_trigger_auto_shutdown_and_expose_standalone_status(self):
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
            try:
                with urllib.request.urlopen(r, timeout=5) as resp:
                    raw = resp.read()
                    ct = resp.headers.get("Content-Type", "")
                    return resp.status, (json.loads(raw) if "json" in ct else raw.decode("utf-8", "replace"))
            except urllib.error.HTTPError as err:
                raw = err.read() or b"{}"
                return err.code, json.loads(raw.decode("utf-8", "replace"))

        try:
            hits = []

            def spy_pause(reason="m4l"):
                hits.append(reason)
                return {"was_running": False, "engine_running": False}

            with mock.patch.object(DW, "pause_engine_for_m4l", side_effect=spy_pause):
                for ep in (
                    "/m4l-chat",
                    "/api/m4l/poll?since=-1",
                    "/api/m4l/state",
                    "/api/live/poll?since=-1",
                    "/api/probe/status",
                    "/api/align/state",
                    "/api/master/chains",
                ):
                    before = len(hits)
                    code, _ = req(ep)
                    self.assertEqual(code, 200, ep)
                    self.assertGreater(len(hits), before, f"{ep} did not call pause_engine_for_m4l")

                before = len(hits)
                code, st_post = req("/api/m4l/standalone", {})
                self.assertEqual(code, 200)
                self.assertTrue(st_post["ok"])
                self.assertTrue(st_post["engine_stopped"])
                self.assertGreater(len(hits), before)

                for post_ep, payload in (
                    ("/api/live/step", {"delta": 1}),
                    ("/api/live/decide", {"decision": "skip"}),
                    ("/api/ab/state", {"id": "f1", "state": "A"}),
                    ("/api/probe/card", {"sig": "test-sig"}),
                ):
                    before = len(hits)
                    code, _ = req(post_ep, payload)
                    self.assertIn(code, (200, 400), post_ep)
                    self.assertGreater(len(hits), before, f"POST {post_ep} did not call pause_engine_for_m4l")

            code, poll_data = req("/api/m4l/poll?since=0")
            self.assertEqual(code, 200)
            self.assertTrue(poll_data["engine_stopped"])
            self.assertTrue(poll_data["standalone"])

            code, state_data = req("/api/m4l/state")
            self.assertEqual(code, 200)
            self.assertTrue(state_data["engine_stopped"])
            self.assertTrue(state_data["standalone"])
        finally:
            srv.shutdown()
            srv.server_close()
            td.cleanup()
            if old_home is None:
                os.environ.pop("HYPNOMIX_APP_HOME", None)
            else:
                os.environ["HYPNOMIX_APP_HOME"] = old_home


class M4LDevicePerfAndErrorFreeTests(unittest.TestCase):
    def test_patcher_routes_triggers_via_deferlow_and_intervals_are_tuned(self):
        with tempfile.TemporaryDirectory() as td:
            tpl = Path(td) / "Max Audio Effect.amxd"
            _minimal_template(tpl)
            out = MCD.build(Path(td) / "out", tpl=tpl, port=8791)
            _head, patch = D.read_amxd(out / MCD.AMXD_NAME)
            p = patch["patcher"]

            texts = [b["box"].get("text", "") for b in p["boxes"]]
            self.assertIn("deferlow", texts)
            self.assertIn("route popout poll_tick", texts)

            sub = next(b["box"]["patcher"] for b in p["boxes"] if b["box"].get("text") == "p hypnomix_ai_window")
            sub_texts = [b["box"].get("text", "") for b in sub["boxes"]]
            self.assertIn("deferlow", sub_texts)

            js = (out / MCD.JS_NAME).read_text(encoding="utf-8")
            self.assertIn("immediate = 0;", js)
            self.assertIn("pollTask.interval = 850;", js)
            self.assertIn("winSizeTask.interval = 900;", js)
            self.assertNotIn("st.tickCount % 3 === 0", js)
            self.assertIn("st.tickCount % 7 === 0", js)
            self.assertIn("quickCheckLiveSet()", js)
            for fn in ("onloadstart", "onloadend", "url", "title", "anything"):
                self.assertRegex(js, rf"function\s+{fn}\s*\(")

    @unittest.skipUnless(shutil.which("node"), "Node.js needed to execute M4L JS bridge logic")
    def test_js_bridge_group_arm_guard_jweb_outlets_and_lightweight_quickcheck(self):
        js_src = MCD.render_js(8791)
        harness = r"""
const fs = require('fs');
const vm = require('vm');

let apiReads = [];
let postedSnapshots = [];
let pollReply = { seq: 0, cmds: [], need_sync: false, engine_stopped: true };

const mockTracks = [
  { name: 'Drums Group', can_be_armed: 0, is_foldable: 1, mute: 0, solo: 0, devices: [] },
  { name: 'Lead Vocal', can_be_armed: 1, is_foldable: 0, arm: 1, mute: 0, solo: 0, devices: [{ name: 'Compressor', class_name: 'Compressor2', on: 1 }] },
  { name: 'Synth Bus', can_be_armed: 0, is_foldable: 0, mute: 0, solo: 0, devices: [] }
];
let songState = { tempo: 126.0, is_playing: 1, selected: 'Lead Vocal' };

function LiveAPI(path) {
  this.unquotedpath = path;
  this.id = '1';
  this.getcount = function (prop) {
    apiReads.push(path + ':count:' + prop);
    if (path === 'live_set' && prop === 'tracks') return mockTracks.length;
    if (path === 'live_set' && prop === 'return_tracks') return 1;
    if (prop === 'devices') {
      const m = path.match(/^live_set tracks (\d+)$/);
      return m ? mockTracks[parseInt(m[1], 10)].devices.length : 0;
    }
    return 0;
  };
  this.get = function (prop) {
    apiReads.push(path + ':get:' + prop);
    if (path === 'live_set') {
      if (prop === 'tempo') return songState.tempo;
      if (prop === 'is_playing') return songState.is_playing;
      if (prop === 'signature_numerator' || prop === 'signature_denominator') return 4;
      if (prop === 'current_song_time') return 8.0;
    }
    if (path === 'live_set view selected_track' && prop === 'name') return songState.selected;
    const tm = path.match(/^live_set tracks (\d+)$/);
    if (tm) {
      const tr = mockTracks[parseInt(tm[1], 10)];
      if (prop === 'arm' && (!tr.can_be_armed || tr.is_foldable)) {
        throw new Error("Main, Return, and Group Tracks have no 'Arm' state!");
      }
      return tr[prop] !== undefined ? tr[prop] : 0;
    }
    if (path.indexOf('return_tracks') >= 0 || path === 'live_set master_track') {
      if (prop === 'arm') throw new Error("Main and Return Tracks have no 'Arm' state!");
      if (prop === 'name') return path === 'live_set master_track' ? 'Master' : 'A-Reverb';
      return 0;
    }
    if (prop === 'value') return 0.85;
    if (prop === 'name') return 'Dev';
    if (prop === 'class_name') return 'Eq8';
    return 0;
  };
  this.call = function () { return '0.0 dB'; };
}

function Task(fn, ctx) {
  this.fn = fn;
  this.ctx = ctx;
  this.interval = 0;
  this.repeat = function () {};
  this.cancel = function () {};
}

function XMLHttpRequest() {
  this.open = function (m, u) { this.method = m; this.url = u; };
  this.setRequestHeader = function () {};
  this.send = function (body) {
    this.readyState = 4;
    this.status = 200;
    if (this.url.indexOf('/api/m4l/context') >= 0) {
      const parsed = JSON.parse(body);
      postedSnapshots.push(parsed);
      this.responseText = JSON.stringify({ ok: true, tracks: parsed.track_count, tempo: parsed.tempo });
    } else {
      this.responseText = JSON.stringify(pollReply);
    }
    if (this.onreadystatechange) this.onreadystatechange();
  };
}

const sandbox = {
  jsarguments: ['hypnomix_ai_chat.js'],
  LiveAPI,
  Task,
  XMLHttpRequest,
  outlet: function () {},
  max: { launchbrowser: function () {} },
  mgraphics: {
    init: function () {},
    redraw: function () {},
    set_font_size: function () {},
    text_measure: function () { return [20, 10]; },
    select_font_face: function () {},
    set_source_rgba: function () {},
    move_to: function () {},
    show_text: function () {},
    rectangle: function () {},
    rectangle_rounded: function () {},
    fill: function () {},
    set_line_width: function () {},
    stroke: function () {},
    arc: function () {}
  }
};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sandbox);

// 1. jweb outlet handlers exist and never throw
sandbox.onloadstart('http://127.0.0.1:8791/m4l-chat');
sandbox.url('http://127.0.0.1:8791/m4l-chat');
sandbox.title('HypnoMix AI Assistant');
sandbox.onloadend('http://127.0.0.1:8791/m4l-chat');
sandbox.anything('status', 1);

// 2. Initial bang performs 1 full sync cleanly without touching arm on Group/Return/Master
sandbox.bang();
if (postedSnapshots.length !== 1) throw new Error('expected 1 initial snapshot, got ' + postedSnapshots.length);
const snap0 = postedSnapshots[0];
if (!snap0.tracks[0].is_group || snap0.tracks[0].arm !== false) throw new Error('group track flags wrong');
if (snap0.tracks[1].is_group || snap0.tracks[1].arm !== true) throw new Error('armed audio track flags wrong');
if (snap0.tracks[2].arm !== false) throw new Error('non-armable track flags wrong');

// 3. Ticks 1..6 make ZERO LiveAPI reads (no 1.5s full-set scan!)
apiReads = [];
for (let i = 0; i < 6; i++) sandbox.tick();
if (apiReads.length !== 0) throw new Error('expected 0 LiveAPI reads on ticks 1..6, got ' + apiReads.length);

// 4. Tick 7 runs quickCheckLiveSet() with ONLY 4 LiveAPI reads when track count & selection unchanged
apiReads = [];
sandbox.tick();
if (apiReads.length !== 4) throw new Error('expected exactly 4 LiveAPI reads on tick 7, got ' + apiReads.length + ': ' + apiReads.join(','));
if (postedSnapshots.length !== 1) throw new Error('expected no full sync when nothing changed');

// 5. Server need_sync=true triggers an immediate full sync on next poll
pollReply = { seq: 0, cmds: [], need_sync: true, engine_stopped: true };
sandbox.tick();
if (postedSnapshots.length !== 2) throw new Error('expected full sync on need_sync=true');

console.log('OK');
"""
        with tempfile.TemporaryDirectory() as td:
            js_file = Path(td) / "hypnomix_ai_chat.js"
            runner = Path(td) / "run_check.js"
            js_file.write_text(js_src, encoding="utf-8")
            runner.write_text(harness, encoding="utf-8")
            r = subprocess.run(
                ["node", str(runner), str(js_file)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_timeouts.scaled(15),
            )
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertEqual(r.stdout.strip(), "OK")


class M4LChatUIStandaloneAndPerfTests(unittest.TestCase):
    def setUp(self):
        MCU.reset_state()

    def tearDown(self):
        MCU.reset_state()

    def test_m4l_chat_ui_gpu_scroll_no_heavy_css_and_standalone_badge(self):
        html = MCU.render_m4l_chat_html("tok-test", nonce="n1")
        self.assertIn("DAW Companion Mode · HypnoDAW Engine Off (Low CPU)", html)
        self.assertIn("overscroll-behavior: contain;", html)
        self.assertIn("transform: translateZ(0);", html)
        self.assertIn("overflow-y: auto;", html)
        self.assertNotIn("backdrop-filter", html)
        self.assertNotIn("@keyframes", html)
        self.assertIn("userScrolledUp", html)
        self.assertIn("/api/m4l/state", html)
        self.assertIn("/api/m4l/standalone", html)

    def test_stale_context_sets_need_sync_without_blocking_send(self):
        MCU.handle_post(
            "/api/m4l/context",
            {
                "tempo": 122.0,
                "selected_track": "Kick",
                "tracks": [{"index": 0, "name": "Kick", "is_group": False, "devices": []}],
            },
        )
        # Age context past 10s threshold
        with MCU.LOCK:
            MCU.M4L_STATE["context_at"] = time.time() - 25.0

        prompts = []

        def fake_send(prompt, view=None):
            prompts.append(prompt)
            with CH.LOCK:
                CH.CHAT["items"].append({"kind": "user", "text": prompt})

        with mock.patch.object(CH, "send", fake_send):
            CH.CHAT["items"].clear()
            t0 = time.perf_counter()
            code, res = MCU.handle_post("/api/m4l/send", {"text": "Tighten sub bass"})
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self.assertEqual(code, 200)
            self.assertTrue(res["ok"])
            self.assertTrue(res["live_attached"])
            self.assertTrue(res["need_sync"])
            self.assertLess(elapsed_ms, 250.0, "waiting for Live would take a second or more")
            self.assertEqual(len(prompts), 1)
            self.assertIn("Kick", prompts[0])
            CH.CHAT["items"].clear()

        # Next poll from Max receives need_sync=True once, then resets
        code, p1 = MCU.handle_get("/api/m4l/poll", {"since": "0"})
        self.assertEqual(code, 200)
        self.assertTrue(p1["need_sync"])
        self.assertTrue(p1["engine_stopped"])

        code, p2 = MCU.handle_get("/api/m4l/poll", {"since": "0"})
        self.assertEqual(code, 200)
        self.assertFalse(p2["need_sync"])


if __name__ == "__main__":
    unittest.main()
