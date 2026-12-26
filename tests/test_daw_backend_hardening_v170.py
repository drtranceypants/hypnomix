"""v1.7.0 backend hardening: M4L pause safety, M4L-vs-web-app detection, capped .als reads in Sounds, batched /mcp
deadlines, unknown device sample rates, and the FX chain / plug-in preset library (daw_chains)."""
import gzip
import json
import os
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

from hypnomix.app import daw as DW
from hypnomix.app import daw_audio
from hypnomix.app import daw_sounds
from hypnomix.app import server as S


def _sleeper():
    kw = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], **kw)


def _wait(cond, secs=4.0):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


OK_SAVE = b'{"jsonrpc":"2.0","id":1,"result":{"content":[{"type":"text","text":"ok"}]}}'


class _PauseBase(unittest.TestCase):
    def setUp(self):
        self.orig_eng = DW.ENGINE
        self.orig_paused = DW._PAUSED_FOR_M4L
        self.orig_inflight = DW._PAUSE_M4L_IN_FLIGHT
        DW._PAUSED_FOR_M4L = False
        DW._PAUSE_M4L_IN_FLIGHT = False
        self.eng = DW.Engine()
        DW.ENGINE = self.eng
        self.proc = _sleeper()
        self.eng.proc = self.proc
        self.eng.mode = "engine"
        self.eng.state = "running"
        self.eng.port = 49123

    def tearDown(self):
        _wait(lambda: not DW._PAUSE_M4L_IN_FLIGHT, 4.0)
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=2)
        DW.ENGINE = self.orig_eng
        DW._PAUSED_FOR_M4L = self.orig_paused
        DW._PAUSE_M4L_IN_FLIGHT = self.orig_inflight


class PauseOpLockTests(_PauseBase):
    """P1: never call _stop when the engine's op lock could not be taken (a start/restart is in progress)."""

    def test_pause_aborts_without_stopping_when_op_lock_is_busy(self):
        self.eng._op.acquire()                       # a start / restart holds it
        try:
            with mock.patch.object(DW, "_PAUSE_OP_WAIT", 0.1), \
                    mock.patch.object(DW, "post_json", return_value=(200, OK_SAVE)) as pj, \
                    mock.patch.object(self.eng, "_stop", wraps=self.eng._stop) as stop:
                res = DW.pause_engine_for_m4l("m4l")
                self.assertTrue(res["was_running"])
                self.assertTrue(_wait(lambda: not DW._PAUSE_M4L_IN_FLIGHT))
                stop.assert_not_called()
                pj.assert_not_called()                # nothing saved or stopped mid-start
        finally:
            self.eng._op.release()
        self.assertIsNone(self.proc.poll(), "engine process was killed mid-start")
        self.assertFalse(self.eng._stopping)
        self.assertFalse(DW._PAUSED_FOR_M4L)
        self.assertEqual(self.eng.notice, DW.M4L_PAUSE_BUSY_NOTICE)
        self.assertTrue(any("not paused" in ln.lower() for ln in self.eng.log))


class PauseSaveTests(_PauseBase):
    """P1: the pre-pause save uses a real timeout and is checked; a failed save never stops the engine."""

    def _run(self, reply=None, exc=None):
        calls = []

        def fake(url, payload, timeout=None):
            calls.append(timeout)
            if exc:
                raise exc
            return reply

        with mock.patch.object(DW, "post_json", side_effect=fake), mock.patch.object(DW, "end_preview"):
            DW.pause_engine_for_m4l("m4l")
            self.assertTrue(_wait(lambda: not DW._PAUSE_M4L_IN_FLIGHT))
        return calls

    def _assert_kept_running(self):
        self.assertIsNone(self.proc.poll(), "engine was stopped although its save failed")
        self.assertEqual(self.eng.state, "running")
        self.assertFalse(self.eng._stopping)
        self.assertFalse(DW._PAUSED_FOR_M4L)
        self.assertEqual(self.eng.notice, DW.M4L_PAUSE_SAVE_FAILED_NOTICE)

    def test_save_uses_full_rpc_timeout_and_stops_after_success(self):
        calls = self._run(reply=(200, OK_SAVE))
        self.assertEqual(calls, [DW.RPC_TIMEOUT])
        self.assertTrue(_wait(lambda: self.proc.poll() is not None))
        self.assertEqual(self.eng.state, "stopped")
        self.assertEqual(self.eng.notice, DW.M4L_PAUSE_NOTICE)
        self.assertTrue(DW._PAUSED_FOR_M4L)

    def test_http_error_keeps_engine_running(self):
        self._run(reply=(500, b"boom"))
        self._assert_kept_running()

    def test_jsonrpc_error_keeps_engine_running(self):
        self._run(reply=(200, b'{"jsonrpc":"2.0","id":1,"error":{"code":-32000,"message":"disk full"}}'))
        self._assert_kept_running()

    def test_tool_is_error_keeps_engine_running(self):
        self._run(reply=(200, b'{"jsonrpc":"2.0","id":1,"result":{"isError":true,"content":[{"type":"text","text":"no"}]}}'))
        self._assert_kept_running()

    def test_timeout_keeps_engine_running(self):
        self._run(exc=TimeoutError("timed out"))
        self._assert_kept_running()
        self.assertTrue(any("save" in ln.lower() for ln in self.eng.log))


class PauseRaceTests(_PauseBase):
    """P2: the in-flight check-and-set is atomic: concurrent device polls start one pause worker."""

    def test_concurrent_pauses_start_one_worker(self):
        started = []
        gate = threading.Event()

        def fake_start(fn):
            started.append(fn)
            gate.wait(2.0)                           # keep it "in flight" until every caller has run

        old = sys.getswitchinterval()
        sys.setswitchinterval(1e-6)
        try:
            with mock.patch.object(DW, "_start_pause_worker", side_effect=fake_start):
                barrier = threading.Barrier(24)

                def hit():
                    barrier.wait()
                    DW.pause_engine_for_m4l("m4l")

                ts = [threading.Thread(target=hit) for _ in range(24)]
                for t in ts:
                    t.start()
                time.sleep(0.3)
                gate.set()
                for t in ts:
                    t.join(3)
        finally:
            sys.setswitchinterval(old)
            DW._PAUSE_M4L_IN_FLIGHT = False
        self.assertEqual(len(started), 1)

    def test_lock_exists(self):
        self.assertTrue(hasattr(DW, "_PAUSE_M4L_LOCK"))
        self.assertTrue(DW._PAUSE_M4L_LOCK.acquire(timeout=0.5))
        DW._PAUSE_M4L_LOCK.release()


class M4LDetectionTests(unittest.TestCase):
    """P2: the main web app's own calls to /api/ab/, /api/master/, /api/align/, /api/probe/ never pause the engine;
    the Max for Live devices (Max's XMLHttpRequest: no browser fetch metadata) still do."""

    BROWSER = {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors"}

    def test_rule(self):
        f = S._is_m4l_request
        for p in ("/api/ab/remake", "/api/master/chains", "/api/align/state", "/api/probe/status", "/api/live/jump"):
            self.assertTrue(f(p, {}), p)                                   # a device (no browser headers)
            self.assertFalse(f(p, self.BROWSER), p)                        # the app's own page
            self.assertFalse(f(p, {"Origin": "http://127.0.0.1:8765"}), p)
            self.assertTrue(f(p, {"X-HypnoMix-Client": "m4l", **self.BROWSER}), p)
            self.assertFalse(f(p, {"X-HypnoMix-Client": "web"}), p)
        for p in ("/m4l-chat", "/api/m4l/poll"):                            # jweb chat surface: always a device
            self.assertTrue(f(p, self.BROWSER), p)
        self.assertFalse(f("/api/daw/status", {}))
        self.assertFalse(f("/api/app/state", {}))
        # a page loaded inside a device's jweb (/m4l-chat) is still Max for Live
        self.assertTrue(f("/api/probe/status", {"Sec-Fetch-Mode": "cors", "Referer": "http://127.0.0.1:8765/m4l-chat"}))

    def test_server_review_remake_does_not_pause_engine(self):
        td = tempfile.TemporaryDirectory()
        old_home = os.environ.get("HYPNOMIX_APP_HOME")
        os.environ["HYPNOMIX_APP_HOME"] = td.name
        srv = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(0))
        port = srv.server_address[1]
        srv.RequestHandlerClass = S.make_handler(port)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{port}"

        def req(path, body=None, extra=None):
            h = {"X-Hypnomix": S.TOKEN, **(extra or {})}
            data = None
            if body is not None:
                h["Content-Type"] = "application/json"
                data = json.dumps(body).encode()
            r = urllib.request.Request(base + path, data=data, headers=h, method="POST" if body is not None else "GET")
            try:
                with urllib.request.urlopen(r, timeout=5) as resp:
                    return resp.status
            except urllib.error.HTTPError as e:
                e.read()
                return e.code

        hits = []
        try:
            with mock.patch.object(DW, "pause_engine_for_m4l", side_effect=lambda reason="m4l": hits.append(reason) or {}):
                browser = {**self.BROWSER, "Origin": base, "Referer": base + "/"}
                req("/api/ab/remake", {"dir": "", "id": "x"}, browser)
                req("/api/probe/status", None, browser)
                req("/api/master/chains", None, browser)
                req("/api/align/state", None, browser)
                self.assertEqual(hits, [], "the app's own page paused the Studio engine")
                req("/api/ab/state", {"id": "f1", "state": "A"})            # the Live device: no browser headers
                self.assertEqual(len(hits), 1)
                req("/api/m4l/state", None, browser)                          # the jweb chat: still a device
                self.assertGreater(len(hits), 1)
        finally:
            srv.shutdown()
            srv.server_close()
            if old_home is None:
                os.environ.pop("HYPNOMIX_APP_HOME", None)
            else:
                os.environ["HYPNOMIX_APP_HOME"] = old_home
            td.cleanup()


ALS_XML = b"""<?xml version="1.0" encoding="UTF-8"?><Ableton><LiveSet><Tracks>
<AudioTrack Id="1"><Name><EffectiveName Value="Vox"/><UserName Value=""/></Name></AudioTrack>
</Tracks></LiveSet></Ableton>"""


class ProjectTracksCapTests(unittest.TestCase):
    """P2: Sounds' project_tracks reads .als through the capped gzip reader and refuses oversized plain XML."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.dir = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_gzip_als_still_parses(self):
        p = self.dir / "song.als"
        p.write_bytes(gzip.compress(ALS_XML))
        r = daw_sounds.project_tracks(str(p))
        self.assertTrue(r["ok"])
        self.assertEqual([t["name"] for t in r["tracks"]], ["Vox"])

    def test_gzip_bomb_is_refused_through_read_gz(self):
        p = self.dir / "bomb.als"
        p.write_bytes(gzip.compress(ALS_XML + b" " * (3 << 20)))
        with mock.patch.object(daw_sounds, "PROJECT_GZ_CAP", 1 << 20):
            with self.assertRaises(ValueError) as cm:
                daw_sounds.project_tracks(str(p))
        self.assertIn("unpacks to more than", str(cm.exception))

    def test_gzip_goes_through_core_read_gz(self):
        p = self.dir / "song.als"
        p.write_bytes(gzip.compress(ALS_XML))
        with mock.patch.object(daw_sounds, "read_gz", wraps=daw_sounds.read_gz) as rg, \
                mock.patch.object(daw_sounds.gzip, "decompress", side_effect=AssertionError("uncapped decompress")):
            daw_sounds.project_tracks(str(p))
        rg.assert_called_once()

    def test_plain_xml_size_guard(self):
        p = self.dir / "plain.als"
        p.write_bytes(ALS_XML + b" " * 4096)
        self.assertTrue(daw_sounds.project_tracks(str(p))["ok"])
        with mock.patch.object(daw_sounds, "PROJECT_XML_CAP", 1024):
            with self.assertRaises(ValueError) as cm:
                daw_sounds.project_tracks(str(p))
        self.assertIn("too large", str(cm.exception))

    def test_route_returns_400_for_bomb(self):
        p = self.dir / "bomb.als"
        p.write_bytes(gzip.compress(ALS_XML + b" " * (3 << 20)))
        with mock.patch.object(daw_sounds, "PROJECT_GZ_CAP", 1 << 20):
            code, body = daw_sounds.handle_post("/api/daw/sounds/project_tracks", {"path": str(p)})
        self.assertEqual(code, 400)


class BatchRpcTests(unittest.TestCase):
    """P2: a JSON-RPC batch shares one deadline, never yields `[,{...}]`, and reports partial progress on failure."""

    def setUp(self):
        self.eng = DW.Engine()
        self.eng.mode, self.eng.state, self.eng.port = "engine", "running", 49123

    def _item(self, i, notify=False):
        m = {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "track_set_mute", "arguments": {"id": i, "mute": True}}}
        if not notify:
            m["id"] = i
        return m

    def test_notification_replies_are_dropped(self):
        def fake(url, item, timeout=None):
            if "id" not in item:
                return 202, b""
            return 200, json.dumps({"jsonrpc": "2.0", "id": item["id"], "result": {"content": []}}).encode()

        with mock.patch.object(DW, "post_json", side_effect=fake):
            code, raw = self.eng._rpc_send(self.eng.url(), [self._item(1, True), self._item(2), self._item(3, True)], 8.0, 0)
        self.assertEqual(code, 200)
        msg = json.loads(raw)
        self.assertEqual([m["id"] for m in msg], [2])

    def test_all_notifications_give_valid_json(self):
        with mock.patch.object(DW, "post_json", return_value=(202, b"")):
            code, raw = self.eng._rpc_send(self.eng.url(), [self._item(1, True), self._item(2, True)], 8.0, 0)
        self.assertIn(code, (200, 202))
        self.assertEqual(json.loads(raw or b"[]"), [])

    def test_one_overall_deadline(self):
        timeouts = []

        def fake(url, item, timeout=None):
            timeouts.append(timeout)
            time.sleep(0.15)
            return 200, json.dumps({"jsonrpc": "2.0", "id": item["id"], "result": {}}).encode()

        batch = [self._item(i) for i in range(1, 11)]
        t0 = time.monotonic()
        with mock.patch.object(DW, "post_json", side_effect=fake):
            code, raw = self.eng._rpc_send(self.eng.url(), batch, 0.5, 0)
        took = time.monotonic() - t0
        self.assertLess(took, 1.2, "batch held the request past its one deadline")
        self.assertTrue(all(t <= 0.5 + 1e-6 for t in timeouts))
        self.assertTrue(all(b <= a + 1e-6 for a, b in zip(timeouts, timeouts[1:])), "per-item timeout must shrink")
        self.assertEqual(code, 504)
        err = json.loads(raw)["error"]
        self.assertEqual(err["data"]["total"], 10)
        self.assertGreaterEqual(err["data"]["applied"], 1)
        self.assertLess(err["data"]["applied"], 10)

    def test_mid_batch_error_reports_partial_progress(self):
        n = {"i": 0}

        def fake(url, item, timeout=None):
            n["i"] += 1
            if n["i"] == 3:
                raise TimeoutError("timed out")
            return 200, json.dumps({"jsonrpc": "2.0", "id": item["id"], "result": {}}).encode()

        with mock.patch.object(DW, "post_json", side_effect=fake):
            code, raw = self.eng._rpc_send(self.eng.url(), [self._item(i) for i in range(1, 6)], 8.0, 0)
        self.assertEqual(code, 502)
        err = json.loads(raw)["error"]
        self.assertEqual(err["data"]["applied"], 2)
        self.assertEqual(err["data"]["total"], 5)
        self.assertEqual([r["id"] for r in err["data"]["replies"]], [1, 2])
        self.assertTrue(self.eng.dirty)                     # the two applied changes count as unsaved

    def test_single_message_unchanged(self):
        with mock.patch.object(DW, "post_json", return_value=(200, b'{"jsonrpc":"2.0","id":1,"result":{}}')) as pj:
            code, raw = self.eng._rpc_send(self.eng.url(), self._item(1), 8.0, 0)
        self.assertEqual(code, 200)
        self.assertEqual(pj.call_args[0][2], 8.0)


class UnknownSampleRateTests(unittest.TestCase):
    """P3: a device that does not report its rate is recorded as None and is never 'matched' against a made-up 48 kHz."""

    def test_system_profiler_missing_rate_is_none(self):
        data = {"SPAudioDataType": [{"_items": [
            {"_name": "Mystery Out", "coreaudio_device_output": 2, "coreaudio_device_transport": "coreaudio_device_type_bluetooth"},
        ]}]}
        devs = daw_audio._parse_system_profiler_audio(json.dumps(data))
        dev = [d for d in devs if d["name"] == "Mystery Out"][0]
        self.assertIsNone(dev["sample_rate"])

    def test_bluetooth_with_unknown_rate_keeps_chosen_rate(self):
        devices = [{"name": "BT Speaker", "inputs": 0, "outputs": 2, "sample_rate": None, "transport": "Bluetooth"}]
        out, notes = daw_audio.resolve_device_compatibility({"output_device": "BT Speaker", "sample_rate": 44100, "buffer_size": 512}, devices)
        self.assertEqual(out["sample_rate"], 44100)
        self.assertFalse(any("sample rate" in n for n in notes))

    def test_bluetooth_with_known_rate_still_snaps(self):
        devices = [{"name": "BT Speaker", "inputs": 0, "outputs": 2, "sample_rate": 44100, "transport": "Bluetooth"}]
        with mock.patch.object(daw_audio.sys, "platform", "linux"):
            out, notes = daw_audio.resolve_device_compatibility({"output_device": "BT Speaker", "sample_rate": 48000, "buffer_size": 512}, devices)
        self.assertEqual(out["sample_rate"], 44100)


class FxChainLibraryTests(unittest.TestCase):
    """The FX chain / plug-in preset library: factory starters, atomic user saves, export/import, safe ids."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": self.td.name})
        self.env.start()
        from hypnomix.app import daw_chains as C
        self.C = C

    def tearDown(self):
        self.env.stop()
        self.td.cleanup()

    def _chain(self, name="My Vocal", **kw):
        d = {"name": name, "category": "vocal", "tags": ["warm", "lead"],
             "devices": [{"name": "ACE Compressor", "unique_id": "urn:ardour:a-comp", "format": "lv2", "bypassed": False,
                          "params": {"Ratio": 3.0, "Attack": 10.0}}]}
        d.update(kw)
        return d

    def test_factory_chains(self):
        lst = self.C.list_chains()["chains"]
        fac = [c for c in lst if c["builtin"]]
        self.assertGreaterEqual(len(fac), 6)
        names = {c["name"] for c in fac}
        for n in ("Warm Vocal Chain", "Punchy Drum Bus", "Clean Acoustic Polish", "Wide Synth Pad", "Tight Sub Bass", "Gentle Master Glue"):
            self.assertIn(n, names)
        for c in fac:
            self.assertTrue(c["devices"])
            self.assertTrue(c["description"])
            for d in c["devices"]:
                self.assertTrue(d["name"] and d["format"])

    def test_save_list_delete_roundtrip(self):
        c = self.C.save_chain(self._chain())
        self.assertFalse(c["builtin"])
        self.assertTrue(c["id"].startswith("user-"))
        f = Path(self.td.name) / "fx_chains" / f"{c['id']}.json"
        self.assertTrue(f.is_file())
        self.assertEqual(json.loads(f.read_text(encoding="utf-8"))["name"], "My Vocal")
        self.assertIn(c["id"], [x["id"] for x in self.C.list_chains()["chains"]])
        c2 = self.C.save_chain(dict(self._chain(name="Renamed"), id=c["id"]))   # update in place
        self.assertEqual(c2["id"], c["id"])
        self.assertEqual(len([x for x in self.C.list_chains()["chains"] if not x["builtin"]]), 1)
        self.C.delete_chain(c["id"])
        self.assertFalse(f.exists())
        self.assertEqual([x for x in self.C.list_chains()["chains"] if not x["builtin"]], [])
        self.assertEqual([p.name for p in f.parent.iterdir()], [])          # no temp files left

    def test_sanitizes_and_validates(self):
        c = self.C.save_chain(self._chain(name="  <b>Evil</b>\x00 name " + "x" * 300, category="nonsense",
                                          tags=["ok"] * 40 + [5, None]))
        self.assertLessEqual(len(c["name"]), 80)
        self.assertNotIn("\x00", c["name"])
        self.assertEqual(c["category"], "other")
        self.assertLessEqual(len(c["tags"]), 12)
        for bad in ({}, {"name": "x", "devices": []}, {"name": "", "devices": [{"name": "a"}]},
                    {"name": "x", "devices": "nope"}, {"name": "x", "devices": [{"name": "a"}] * 100}):
            with self.assertRaises(ValueError):
                self.C.save_chain(bad)
        with self.assertRaises(ValueError):
            self.C.save_chain(self._chain(devices=[{"name": "a", "params": {"k": {"nested": 1}}}]))
        with self.assertRaises(ValueError):
            self.C.save_chain(self._chain(devices=[{"name": "a", "params": {"k": float("nan")}}]))

    def test_path_traversal_ids_refused(self):
        outside = Path(self.td.name) / "secret.json"
        outside.write_text("{}", encoding="utf-8")
        for bad in ("../secret", "..\\secret", "/etc/passwd", "user-../../x", "", "a" * 200, "user-x/y", "user-\x00"):
            with self.assertRaises(ValueError, msg=bad):
                self.C.delete_chain(bad)
            if bad:                                                            # (an empty id just means "new")
                with self.assertRaises(ValueError, msg=bad):
                    self.C.save_chain(dict(self._chain(), id=bad))
        self.assertTrue(outside.exists())

    def test_builtin_cannot_be_deleted_or_overwritten(self):
        fid = [c for c in self.C.list_chains()["chains"] if c["builtin"]][0]["id"]
        with self.assertRaises(ValueError):
            self.C.delete_chain(fid)
        c = self.C.save_chain(dict(self._chain(), id=fid))                   # saved as a user copy instead
        self.assertNotEqual(c["id"], fid)
        self.assertFalse(c["builtin"])

    def test_unknown_delete(self):
        with self.assertRaises(KeyError):
            self.C.delete_chain("user-nothing-here")

    def test_size_cap(self):
        big = {"name": "a", "params": {f"p{i}": "x" * 250 for i in range(256)}}
        with self.assertRaises(ValueError):
            self.C.save_chain(self._chain(devices=[big] * 30))

    def test_corrupt_files_are_skipped(self):
        d = Path(self.td.name) / "fx_chains"
        d.mkdir(parents=True)
        (d / "user-broken.json").write_text("{not json", encoding="utf-8")
        (d / "notes.txt").write_text("hi", encoding="utf-8")
        lst = self.C.list_chains()
        self.assertTrue(all(c["builtin"] for c in lst["chains"]))

    def test_export_import_roundtrip(self):
        a = self.C.save_chain(self._chain(name="A"))
        self.C.save_chain(self._chain(name="B"))
        bundle = self.C.export_chains([a["id"]])
        self.assertEqual(bundle["format"], self.C.BUNDLE_FORMAT)
        self.assertEqual([c["name"] for c in bundle["chains"]], ["A"])
        allb = self.C.export_chains(None)
        self.assertEqual(sorted(c["name"] for c in allb["chains"]), ["A", "B"])
        for c in allb["chains"]:
            self.C.delete_chain(c["id"])
        r = self.C.import_chains(json.loads(json.dumps(allb)))
        self.assertEqual(r["imported"], 2)
        users = [c for c in self.C.list_chains()["chains"] if not c["builtin"]]
        self.assertEqual(sorted(c["name"] for c in users), ["A", "B"])
        r2 = self.C.import_chains(allb)                     # importing again never overwrites: fresh ids
        self.assertEqual(r2["imported"], 2)
        self.assertEqual(len([c for c in self.C.list_chains()["chains"] if not c["builtin"]]), 4)

    def test_import_rejects_bad_bundles_and_skips_bad_chains(self):
        with self.assertRaises(ValueError):
            self.C.import_chains({"format": "something-else", "chains": []})
        with self.assertRaises(ValueError):
            self.C.import_chains("nope")
        r = self.C.import_chains({"format": self.C.BUNDLE_FORMAT, "version": 1,
                                  "chains": [self._chain(name="Good"), {"name": "bad", "devices": []}, "junk"]})
        self.assertEqual(r["imported"], 1)
        self.assertEqual(r["skipped"], 2)

    def test_handle_routes(self):
        C = self.C
        code, body = C.handle("GET", "/api/daw/fx-chains", {})
        self.assertEqual(code, 200)
        code, body = C.handle("POST", "/api/daw/fx-chains", self._chain())
        self.assertEqual(code, 200)
        cid = body["chain"]["id"]
        code, body = C.handle("POST", "/api/daw/fx-chains/export", {"ids": [cid]})
        self.assertEqual(code, 200)
        bundle = body["bundle"]
        code, body = C.handle("DELETE", f"/api/daw/fx-chains/{cid}", {})
        self.assertEqual(code, 200)
        code, body = C.handle("DELETE", f"/api/daw/fx-chains/{cid}", {})
        self.assertEqual(code, 404)
        code, body = C.handle("POST", "/api/daw/fx-chains/import", {"bundle": bundle})
        self.assertEqual((code, body["imported"]), (200, 1))
        code, body = C.handle("POST", "/api/daw/fx-chains", {"name": ""})
        self.assertEqual(code, 400)
        self.assertIsNone(C.handle("GET", "/api/daw/other", {}))


class FxChainServerTests(unittest.TestCase):
    """The REST routes through the real HTTP handler, with the page's token."""

    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        cls.env = mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": cls.td.name})
        cls.env.start()
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(0))
        cls.port = cls.srv.server_address[1]
        cls.srv.RequestHandlerClass = S.make_handler(cls.port)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.env.stop()
        cls.td.cleanup()

    def req(self, method, path, body=None, token=True):
        h = {"X-Hypnomix": S.TOKEN} if token else {}
        data = None
        if body is not None:
            h["Content-Type"] = "application/json"
            data = json.dumps(body).encode()
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=h, method=method)
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_rest_flow(self):
        code, body = self.req("GET", "/api/daw/fx-chains")
        self.assertEqual(code, 200)
        self.assertGreaterEqual(len(body["chains"]), 6)
        chain = {"name": "Server Chain", "category": "drums", "tags": [],
                 "devices": [{"name": "ACE EQ", "unique_id": "urn:ardour:a-eq", "format": "lv2", "bypassed": True, "params": {"Gain 1": 1.5}}]}
        code, body = self.req("POST", "/api/daw/fx-chains", chain)
        self.assertEqual(code, 200, body)
        cid = body["chain"]["id"]
        code, body = self.req("POST", "/api/daw/fx-chains/export", {"ids": [cid]})
        self.assertEqual(code, 200)
        bundle = body["bundle"]
        code, body = self.req("DELETE", f"/api/daw/fx-chains/{cid}")
        self.assertEqual(code, 200, body)
        code, body = self.req("DELETE", f"/api/daw/fx-chains/{cid}")
        self.assertEqual(code, 404)
        code, body = self.req("DELETE", "/api/daw/fx-chains/..%2F..%2Fescape")
        self.assertIn(code, (400, 404))
        code, body = self.req("POST", "/api/daw/fx-chains/import", {"bundle": bundle})
        self.assertEqual((code, body.get("imported")), (200, 1))

    def test_token_required(self):
        for method, path, body in (("GET", "/api/daw/fx-chains", None), ("POST", "/api/daw/fx-chains", {"name": "x"}),
                                   ("DELETE", "/api/daw/fx-chains/user-x", None),
                                   ("POST", "/api/daw/fx-chains/import", {"bundle": {}}),
                                   ("POST", "/api/daw/fx-chains/export", {})):
            code, _ = self.req(method, path, body, token=False)
            self.assertEqual(code, 403, f"{method} {path}")

    def test_the_list_of_stem_batches_asks_for_the_token(self):
        """It names files and song folders, so another program of this computer does not get it for the asking."""
        path = "/api/daw/separate-stems/batch"
        self.assertEqual(self.req("GET", path, token=False)[0], 403)
        self.assertEqual(self.req("GET", path)[0], 200)

    def test_delete_other_paths_not_allowed(self):
        code, _ = self.req("DELETE", "/api/daw/status")
        self.assertIn(code, (404, 405, 501))


if __name__ == "__main__":
    unittest.main()
