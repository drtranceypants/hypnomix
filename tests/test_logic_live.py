"""The live link to the open .logicx project (hypnomix/logic): the stdio MCP client, the typed reads, the approved and
read-back writes, the merge with the saved file, and the CLI, all against a FAKE server (a small Python script speaking
MCP JSON-RPC over stdio, written below). The DAW itself is never needed or touched."""
import contextlib
import io
import json
import math
import os
import stat
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.logic import cli as LC
from hypnomix.logic import client as C
from hypnomix.logic import merge as M
from hypnomix.logic.mcp import McpError, Stdio, _spawn_argv

FAKE = r'''
import json, sys, time
state_path, log_path = sys.argv[1], sys.argv[2]
def load():
    with open(state_path, encoding="utf-8") as _f:
        return json.load(_f)
def save(s):
    with open(state_path, "w", encoding="utf-8") as _f:
        json.dump(s, _f)
def log(m):
    with open(log_path, "a", encoding="utf-8") as _f:
        _f.write(json.dumps(m) + "\n")
def text(obj, err=False):
    return {"content": [{"type": "text", "text": json.dumps(obj)}], "isError": err}
reads = 0
for line in sys.stdin:
    msg = json.loads(line)
    s = load()
    if "id" not in msg:
        continue
    m, p = msg["method"], msg.get("params") or {}
    log({"method": m, "params": p})
    if s.get("sleep_on") == m:
        time.sleep(30)
    if m == "initialize":
        res = {"protocolVersion": p.get("protocolVersion"), "capabilities": {"tools": {}, "resources": {}},
               "serverInfo": {"name": "fake-logic", "version": "0.0.1"}}
    elif m == "resources/read":
        uri = p["uri"]
        if uri == "logic://tracks":
            reads += 1
            drift = s.get("drift")
            if drift and reads > drift["after_reads"]:
                s["tracks"][drift["row"]].update(drift["set"])
                save(s)
            body = {"cache_age_sec": 0, "source": "ax_live", "readable": True, "data": s["tracks"]}
            if s.get("stale_once") and s.get("before_write"):
                body = {"cache_age_sec": 4.0, "source": "ax_live", "readable": True, "data": s.pop("before_write")}
                save(s)
        elif uri == "logic://project/info":
            body = {"source": "ax_live", "data": {"name": "Test", "filePath": s.get("path"), "tempo": 96.0, "trackCount": len(s["tracks"])}}
        elif uri == "logic://transport/state":
            body = {"source": "ax_live", "observed_tempo": 96, "data": {"state": {"tempo": 96.0, "isPlaying": False},
                                                                       "has_document": True}}
        elif uri == "logic://markers":
            body = {"source": "ax_live", "data": [{"id": 0, "name": "Verse", "position": "5 1 1 1"}]}
        elif uri == "logic://system/health":
            body = {"logic_running": True}
        else:
            body = {"error": "unknown"}
        res = {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(body)}]}
    elif m == "tools/call":
        a = p["arguments"]; cmd = a["command"]; prm = a.get("params") or {}
        tool = p["name"]
        if tool == "logic_system" and cmd == "permissions":
            res = text(dict({"operation": "system.permissions"}, **s["permissions"]))
        elif tool == "logic_plugins" and cmd == "get_inventory":
            res = text({"success": True, "plugins": s.get("plugins", {}).get(str(prm["track"]), [])})
        elif tool == "logic_plugins" and cmd == "get_param_verified":
            res = text({"success": True, "verified": True, "state": "A", "observed_raw": 0.4, "raw_unit": "raw_ax_value",
                        "observed_display": "-20.0 dB", "parameter_read_status": "read"})
        elif cmd in ("set_volume", "set_pan", "mute"):
            st = s.get("write_state", "A")
            ref = prm.get("target_ref")
            row = next(r for r in s["tracks"] if r.get("track_ref") == ref) if ref else s["tracks"][prm["track"]]
            if s.get("stale_once"):
                s["before_write"] = json.loads(json.dumps(s["tracks"]))
            if st != "C" and not s.get("lie"):
                if cmd == "set_volume": row["volume"] = prm["value"]
                elif cmd == "set_pan": row["pan"] = prm["value"]
                else: row["isMuted"] = prm["enabled"]
                save(s)
            res = text({"A": {"success": True, "verified": True, "state": "A"},
                        "B": {"success": True, "verified": False, "state": "B", "reason": "readback_unavailable"},
                        "C": {"success": False, "state": "C", "error": "element_not_found"}}[st], err=(st == "C"))
        else:
            res = text({"success": False, "state": "C", "error": "unknown command"}, err=True)
    else:
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "no such method"}}), flush=True)
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": res}), flush=True)
'''

APP_KEY = "automation_" + "daw_app"      # stands in for the server's key named after the DAW
GRANTED = {"accessibility": "granted", APP_KEY: "granted", "automation_system_events": "granted",
           "post_event": "granted", "all_granted": True, "tcc_principal": "Terminal"}


def pos(db):
    return round(C.db_to_position(db), 6)


class Fake:
    def __init__(self, tmp, **state):
        self.dir = Path(tmp)
        self.state = self.dir / "state.json"
        self.log = self.dir / "log.jsonl"
        script = self.dir / "fake_server.py"
        script.write_text(FAKE, encoding="utf-8")
        if sys.platform == "win32":
            self.bin = self.dir / "LogicProMCP.cmd"
            self.bin.write_bytes(
                f'@echo off\r\n"{sys.executable}" "{script}" "{self.state}" "{self.log}"\r\n'.encode("utf-8")
            )
        else:
            self.bin = self.dir / "LogicProMCP"
            self.bin.write_text(f"#!/bin/sh\nexec {json.dumps(sys.executable)} {json.dumps(str(script))} "
                                f"{json.dumps(str(self.state))} {json.dumps(str(self.log))}\n", encoding="utf-8")
            self.bin.chmod(self.bin.stat().st_mode | stat.S_IEXEC)
        base = {"tracks": [
            {"id": 0, "name": "Lead Vox", "type": "audio", "isMuted": False, "isSoloed": False, "isSelected": False,
             "volume": pos(-6.0), "pan": 0.0, "automationMode": "read", "track_ref": "trk_a"},
            {"id": 1, "name": "Bass", "type": "audio", "isMuted": True, "isSoloed": False, "isSelected": False,
             "volume": pos(0.0), "pan": -0.25, "automationMode": "read", "track_ref": "trk_b"}],
            "permissions": GRANTED}
        base.update(state)
        self.state.write_text(json.dumps(base), encoding="utf-8")

    def calls(self, command=None):
        out = []
        if self.log.exists():
            for ln in self.log.read_text(encoding="utf-8").splitlines():
                m = json.loads(ln)
                if m["method"] == "tools/call" and (command is None or m["params"]["arguments"]["command"] == command):
                    out.append(m["params"]["arguments"])
        return out

    def tracks(self):
        return json.loads(self.state.read_text(encoding="utf-8"))["tracks"]


def run_cli(*argv):
    buf = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(buf), mock.patch.object(sys.stdin, "isatty", return_value=False):
        try:
            LC.main(list(argv))
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else (0 if e.code is None else e.code)
    return code, buf.getvalue()


def setUpModule():
    global _running, _front
    _running = mock.patch.object(C, "app_running", return_value=True)     # the stand-in DAW is "running"
    _running.start()
    _front = mock.patch.object(C, "frontmost_bundle", return_value=C.APP_BUNDLE)  # ... and in front
    _front.start()


def tearDownModule():
    _running.stop()
    _front.stop()


class NotRunning(unittest.TestCase):
    def test_nothing_but_the_checks_is_asked_when_the_daw_is_not_running(self):
        """Reading the project when the DAW is closed makes the server start it (measured), so HypnoMix refuses."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(C, "app_running", return_value=False):
            f = Fake(tmp)
            code, out = run_cli("status", "--server", str(f.bin))
            self.assertEqual(code, 0)
            self.assertIn("DAW running: no", out)
            self.assertIn("not running", out)
            code, _ = run_cli("read", "--server", str(f.bin))
            self.assertIn("not running", str(code))
            code, _ = run_cli("set", "Bass", "--mute", "off", "--yes", "--server", str(f.bin))
            self.assertIn("not running", str(code))
            uris = [json.loads(ln)["params"].get("uri") for ln in f.log.read_text(encoding="utf-8").splitlines()]
            self.assertNotIn("logic://project/info", uris)
            self.assertNotIn("logic://tracks", uris)
            self.assertEqual(f.calls("mute"), [])

    def test_cannot_tell_is_a_refusal_too(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(C, "app_running", return_value=None):
            f = Fake(tmp)
            code, _ = run_cli("read", "--server", str(f.bin))
            self.assertIn("cannot tell", str(code))


class FaderLaw(unittest.TestCase):
    def test_measured_points(self):
        """The DAW's own readouts, measured step by step on a live project (raw step -> displayed dB)."""
        for raw, db in ((0, float("-inf")), (1, -95.0), (8, -60.0), (29, -30.0), (83, -12.0), (113, -6.0),
                        (143, -3.0), (163, -1.0), (172, -0.1), (173, 0.0), (203, 3.0), (233, 6.0)):
            self.assertEqual(C.raw_to_db(raw), db, raw)
            if raw:
                self.assertEqual(C.db_to_raw(db), raw)
        self.assertEqual(C.FADER_LAW_SOURCE, "measured")
        self.assertEqual(C.position_to_db(0.7578947368421053), 0.0)        # what the server reports at 0 dB
        self.assertAlmostEqual(C.db_to_position(0.0), 0.7578947368421053, places=9)

    def test_every_step_round_trips(self):
        for raw in range(1, C.RAW_MAX + 1):
            self.assertEqual(C.db_to_raw(C.raw_to_db(raw)), raw)
            self.assertAlmostEqual(C.position_to_raw(C.raw_to_position(raw)), raw, places=6)

    def test_pan_centre_reads_c(self):
        self.assertEqual(C.pan_value(1 / 127), 0)                           # the server's report at the DAW's centre
        self.assertEqual(C.pan_label(0), "C")
        self.assertEqual((C.pan_value(-1.0), C.pan_value(1.0)), (-64, 63))
        self.assertEqual(C.pan_label(C.pan_value(-1.0)), "64 L")
        for v in (-64, -16, -1, 0, 1, 30, 63):
            self.assertEqual(C.pan_value(C.pan_value_to_contract(v)), v)
            self.assertEqual(C.unit_to_pan_value(C.pan_unit(v)), v)
        self.assertEqual(LC._pan(0.0), "C")
        self.assertEqual(C.track_of({"id": 0, "name": "A", "pan": 1 / 127}).pan, 0.0)

    def test_unity_top_and_bottom(self):
        self.assertAlmostEqual(C.position_to_db(C.db_to_position(0.0)), 0.0, places=6)
        self.assertAlmostEqual(C.position_to_db(1.0), C.MAX_DB)
        self.assertAlmostEqual(C.MAX_DB, 6.0, delta=0.1)
        self.assertTrue(math.isinf(C.position_to_db(0.0)))
        self.assertEqual(C.db_to_position(float("-inf")), 0.0)
        self.assertEqual(C.db_to_position(40.0), 1.0)                       # clamped to the fader's top

    def test_round_trip(self):
        for db in (-30.0, -12.0, -6.0, -3.0, -1.5, 0.0, 3.0, 5.9, 6.0):
            self.assertAlmostEqual(C.position_to_db(C.db_to_position(db)), db, places=6)
        self.assertEqual(C.position_to_db(C.db_to_position(-1.04)), -1.0)  # the nearest step the fader can take


class Stdio_(unittest.TestCase):
    def test_initialize_call_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp)
            with Stdio([str(f.bin)], timeout=10) as s:
                self.assertEqual(s.info["serverInfo"]["name"], "fake-logic")
                self.assertEqual(s.read("logic://tracks")["data"][0]["name"], "Lead Vox")
                self.assertEqual(s.call("logic_system", {"command": "permissions", "params": {}})["accessibility"], "granted")
                with self.assertRaises(McpError):
                    s.request("nope/nothing")

    def test_a_server_that_does_not_answer_is_stopped(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp, sleep_on="resources/read")
            s = Stdio([str(f.bin)], timeout=10)
            s.open()
            proc = s.proc
            with self.assertRaises(McpError) as e:
                s.read("logic://tracks", timeout=0.5)
            self.assertIn("no answer", str(e.exception))
            proc.wait(timeout=10)                                            # stopped, not left running
            self.assertIsNotNone(proc.returncode)

    def test_missing_program(self):
        with self.assertRaises(McpError):
            stdio = Stdio(["/nonexistent/LogicProMCP"])
            stdio.open()

    def test_spawn_argv_wraps_batch_files_only_on_windows(self):
        self.assertEqual(_spawn_argv(["C:\\tmp\\LogicProMCP.cmd"], platform="win32"),
                         ["cmd.exe", "/c", "C:\\tmp\\LogicProMCP.cmd"])
        self.assertEqual(_spawn_argv(["C:\\tmp\\LogicProMCP.BAT", "--flag"], platform="win32"),
                         ["cmd.exe", "/c", "C:\\tmp\\LogicProMCP.BAT", "--flag"])
        self.assertEqual(_spawn_argv(["C:\\tmp\\LogicProMCP.exe"], platform="win32"),
                         ["C:\\tmp\\LogicProMCP.exe"])
        self.assertEqual(_spawn_argv(["/tmp/LogicProMCP.cmd"], platform="darwin"),
                         ["/tmp/LogicProMCP.cmd"])
        self.assertEqual(_spawn_argv(["/tmp/LogicProMCP"], platform="darwin"),
                         ["/tmp/LogicProMCP"])

    def test_fake_writes_cmd_wrapper_on_windows(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sys, "platform", "win32"):
            f = Fake(tmp)
            self.assertEqual(f.bin.name, "LogicProMCP.cmd")
            raw = f.bin.read_bytes()
            self.assertTrue(raw.startswith(b"@echo off\r\n"))
            self.assertIn(f'"{sys.executable}"'.encode("utf-8"), raw)
            self.assertNotIn(b"\r\r\n", raw)


class Reads(unittest.TestCase):
    def test_tracks_status_plugins_markers_tempo(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp, plugins={"0": [{"insert": 0, "occupied": True, "read_status": "occupied_readable", "name": "Compressor",
                                          "plugin_id": "logic.stock.effect.compressor", "bypassed": False,
                                          "plugin_insert_ref": "ins_1"},
                                         {"insert": 1, "occupied": False, "read_status": "empty", "name": None}]})
            with C.Logic(server=str(f.bin)) as lg:
                rows, meta = lg.tracks()
                self.assertEqual(meta["source"], "ax_live")
                self.assertEqual([t.name for t in rows], ["Lead Vox", "Bass"])
                self.assertAlmostEqual(rows[0].db, -6.0, delta=0.01)
                self.assertEqual(rows[0].ref, "trk_a")
                self.assertTrue(rows[1].mute)
                st = lg.status()
                self.assertEqual(st["missing_permissions"], [])
                self.assertEqual(st["project"]["tracks"], 2)
                chain, _ = lg.plugins(0)
                self.assertEqual([(p["slot"], p["name"], p["ref"]) for p in chain], [(0, "Compressor", "ins_1")])
                self.assertEqual(lg.params("ins_1", ["threshold"])["threshold"]["display"], "-20.0 dB")
                self.assertEqual(lg.markers()[0], [{"name": "Verse", "position": "5 1 1 1"}])
                self.assertEqual(lg.tempo()["bpm"], 96.0)

    def test_missing_permissions_are_named(self):
        perms = dict(GRANTED, accessibility="not_granted", automation_system_events="not_verifiable", all_granted=False,
                     tcc_principal="LogicProMCP")
        perms[APP_KEY] = "not_granted"
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp, permissions=perms)
            code, out = run_cli("status", "--server", str(f.bin))
            self.assertEqual(code, 1)
            self.assertIn("permissions missing for LogicProMCP", out)
            self.assertIn("Accessibility: not granted", out)
            self.assertIn("Automation: System Events: not verifiable", out)
            self.assertIn("Automation: the DAW: not granted", out)

    def test_a_zero_fader_is_flagged(self):
        t = C.track_of({"id": 3, "name": "X", "type": "audio", "volume": 0.0, "pan": 0.0})
        self.assertTrue(math.isinf(t.db))
        self.assertTrue(any("failed" in n for n in t.notes))
        self.assertIsNone(t.as_dict()["db"])

    def test_no_server_says_how_to_get_one(self):
        with mock.patch.dict(os.environ, {"HYPNOMIX_LOGIC_MCP": ""}), mock.patch.object(C.shutil, "which", return_value=None), \
                mock.patch.object(C, "server_path", return_value=None):
            code, out = run_cli("status")
        self.assertIn("logic-pro-mcp server was not found", str(code))

    def test_env_var_finds_the_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp)
            with mock.patch.dict(os.environ, {"HYPNOMIX_LOGIC_MCP": str(f.bin)}):
                self.assertEqual(C.server_path(), str(f.bin))

    def test_read_cli_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp)
            code, out = run_cli("read", "--server", str(f.bin), "--no-file", "--json")
            self.assertEqual(code, 0)
            d = json.loads(out)
            self.assertEqual(d["tracks"][1]["name"], "Bass")
            self.assertEqual(d["db_law"], C.FADER_LAW_SOURCE)
            self.assertEqual(d["tempo"]["bpm"], 96.0)
            self.assertEqual(f.calls("set_volume"), [])                       # a read writes nothing


class Writes(unittest.TestCase):
    def test_preview_without_approval_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp)
            code, out = run_cli("set", "Lead Vox", "--db", "-1.6", "--server", str(f.bin))
            self.assertEqual(code, 0)
            self.assertIn("fader -6.0 dB → -7.6 dB (-1.6 dB)", out)
            code, out = run_cli("set", "Lead Vox", "--db", "-1.5", "--server", str(f.bin))
            self.assertIn("fader -6.0 dB → -7.4 dB (-1.4 dB, the nearest step the fader takes)", out)
            self.assertIn("nothing written", out)
            self.assertEqual(f.calls("set_volume"), [])

    def test_approved_move_is_written_by_reference_and_read_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp)
            code, out = run_cli("set", "lead vox", "--db", "-1.5", "--yes", "--server", str(f.bin))
            self.assertEqual(code, 0, out)
            self.assertIn("State A: written and read back", out)
            self.assertIn('to put it back: hypnomix logic set "lead vox" --to-db -6.00', out)
            (call,) = f.calls("set_volume")
            self.assertEqual(call["params"], {"target_ref": "trk_a", "value": pos(-7.5)})
            self.assertAlmostEqual(f.tracks()[0]["volume"], pos(-7.5))

    def test_moves_over_the_limit_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp)
            code, out = run_cli("set", "Lead Vox", "--db", "-4", "--yes", "--server", str(f.bin))
            self.assertIn("more than 3 dB", str(code))
            code, _ = run_cli("set", "Bass", "--to-db", "6.5", "--yes", "--server", str(f.bin))
            self.assertIn("more than 3 dB", str(code))
            code, _ = run_cli("set", "Bass", "--pan", "0.5", "--yes", "--server", str(f.bin))
            self.assertIn("pan move", str(code))
            self.assertEqual(f.calls("set_volume") + f.calls("set_pan"), [])

    def test_state_b_is_not_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp, write_state="B")
            code, out = run_cli("set", "Bass", "--pan", "-0.1", "--yes", "--server", str(f.bin))
            self.assertEqual(code, LC.EXIT_UNVERIFIED)
            self.assertIn("State B: attempted, NOT verified (readback_unavailable)", out)

    def test_state_c_is_a_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp, write_state="C")
            code, out = run_cli("set", "2", "--mute", "off", "--yes", "--server", str(f.bin), "--json")
            self.assertEqual(code, 1)
            d = json.loads(out)
            self.assertEqual((d["state"], d["ok"], d["reason"]), ("C", False, "element_not_found"))
            self.assertTrue(f.tracks()[1]["isMuted"])

    def test_server_says_a_but_our_read_disagrees(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp, lie=True)
            code, out = run_cli("set", "Lead Vox", "--to-db", "-5", "--yes", "--server", str(f.bin))
            self.assertEqual(code, LC.EXIT_UNVERIFIED)
            self.assertIn("NOT confirmed", out)

    def test_a_read_from_before_the_write_is_not_taken_as_the_read_back(self):
        """Measured: the server keeps its track read for up to 5 s, so the first read after a write can predate it."""
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp, stale_once=True)
            code, out = run_cli("set", "Lead Vox", "--db", "-1", "--yes", "--server", str(f.bin))
            self.assertEqual(code, 0, out)
            self.assertIn("State A: written and read back (volume now -7.0 dB)", out)

    def test_duplicate_names_are_written_by_row_number(self):
        """Measured: the server refuses a reference to a track whose name another track shares."""
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp)
            st = json.loads(f.state.read_text(encoding="utf-8"))
            st["tracks"][1]["name"] = "Lead Vox"
            f.state.write_text(json.dumps(st), encoding="utf-8")
            code, out = run_cli("set", "1", "--db", "-1", "--yes", "--server", str(f.bin))
            self.assertEqual(code, 0, out)
            (call,) = f.calls("set_volume")
            self.assertEqual(call["params"], {"track": 0, "value": pos(-7.0)})

    def test_mute_by_number(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp)
            code, out = run_cli("set", "2", "--mute", "off", "--yes", "--server", str(f.bin))
            self.assertEqual(code, 0, out)
            self.assertFalse(f.tracks()[1]["isMuted"])
            self.assertIn('--mute on', out)                                  # the way back

    def test_a_move_made_since_the_preview_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp, drift={"after_reads": 1, "row": 0, "set": {"volume": pos(-9.0)}})
            code, _ = run_cli("set", "Lead Vox", "--db", "1", "--yes", "--server", str(f.bin))
            self.assertIn("changed since the preview", str(code))
            self.assertEqual(f.calls("set_volume"), [])

    def test_duplicate_names_need_a_number(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp)
            rows = f.tracks()
            rows[1]["name"] = "Lead Vox"
            st = json.loads(f.state.read_text(encoding="utf-8"))
            st["tracks"] = rows
            f.state.write_text(json.dumps(st), encoding="utf-8")
            code, _ = run_cli("set", "Lead Vox", "--db", "-1", "--yes", "--server", str(f.bin))
            self.assertIn("use the track's number", str(code))

    def test_mute_is_refused_unless_the_daw_is_in_front(self):
        """Mute can fall back to keystrokes, which go to the app in front: refused, nothing sent, the DAW not raised."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(C, "frontmost_bundle", return_value="com.example.chat"):
            f = Fake(tmp)
            code, _ = run_cli("set", "2", "--mute", "off", "--yes", "--server", str(f.bin))
            self.assertIn("keystrokes", str(code))
            self.assertEqual(f.calls("mute"), [])
            self.assertTrue(f.tracks()[1]["isMuted"])
            code, out = run_cli("set", "Bass", "--pan", "-0.1", "--yes", "--server", str(f.bin))   # accessibility only
            self.assertEqual(code, 0, out)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(C, "frontmost_bundle", return_value=None):
            f = Fake(tmp)
            code, _ = run_cli("set", "2", "--mute", "off", "--yes", "--server", str(f.bin))       # cannot tell: refused
            self.assertIn("keystrokes", str(code))
            self.assertEqual(f.calls("mute"), [])

    def test_only_listed_operations_are_asked(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp)
            with C.Logic(server=str(f.bin)) as lg:
                with self.assertRaises(C.LogicError):
                    lg.call("logic_project", "save")
                with self.assertRaises(C.LogicError):
                    lg.read("logic://mixer")
                lg.plugins(0)
            self.assertEqual([c["command"] for c in f.calls()], ["get_inventory"])
            self.assertIs(f.calls()[0]["params"]["reveal_mixer"], False)

    def test_pan_writes_the_daw_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(tmp)
            code, out = run_cli("set", "Lead Vox", "--pan", "0.1", "--yes", "--server", str(f.bin))
            self.assertEqual(code, 0, out)
            self.assertIn("pan C → 6 R", out)
            (call,) = f.calls("set_pan")
            self.assertAlmostEqual(call["params"]["value"], C.pan_value_to_contract(6), places=6)

    def test_write_flags_only_for_set(self):
        code, _ = run_cli("read", "--db", "-1")
        self.assertEqual(code, 2)


class Merge(unittest.TestCase):
    def test_disagreements_are_flagged(self):
        live = [C.track_of({"id": 0, "name": "Lead Vox", "type": "audio", "volume": pos(-6.0), "pan": 0.0, "isMuted": False}),
                C.track_of({"id": 1, "name": "Bass", "type": "audio", "volume": pos(0.0), "pan": -0.25, "isMuted": True}),
                C.track_of({"id": 2, "name": "New", "type": "audio", "volume": pos(0.0), "pan": 0.0, "isMuted": False})]
        project = {"tracks": [{"name": "Bass", "volume": 1.0, "pan": -0.25, "muted": False, "plugins": []},
                              {"name": "Lead Vox", "volume": 10 ** (-3.0 / 20), "pan": 0.0, "muted": False,
                               "plugins": ["Compressor"]}]}
        m = M.merge(live, project)
        by = {r["name"]: r for r in m["tracks"]}
        self.assertEqual(len(by["Lead Vox"]["disagree"]), 1)
        self.assertIn("fader: live -6.0 dB, saved -3.0 dB", by["Lead Vox"]["disagree"][0])
        self.assertEqual(by["Bass"]["disagree"], ["mute: live on, saved off"])
        self.assertEqual(m["only_live"], ["New"])
        self.assertEqual(m["disagreements"], 2)

    def test_same_values_agree(self):
        live = [C.track_of({"id": 0, "name": "A", "type": "audio", "volume": pos(-2.0), "pan": 0.1, "isMuted": False})]
        m = M.merge(live, {"tracks": [{"name": "A", "volume": 10 ** (-2.2 / 20), "pan": 0.12, "muted": False}]})
        self.assertEqual(m["disagreements"], 0)

    def test_duplicate_names_pair_by_position_and_internal_objects_are_apart(self):
        """A new project: every track called the same; the file also lists the preview player, metronome, aux returns
        and output strips, which have no track header."""
        live = [C.track_of({"id": i, "name": "Audio Track", "volume": pos(0.0), "pan": 1 / 127, "isMuted": False})
                for i in range(3)]
        live.append(C.track_of({"id": 3, "name": "Master", "volume": pos(0.0), "pan": 1 / 127, "isMuted": False}))
        same = {"volume": 1.0, "pan": 0.0, "muted": False}
        project = {"tracks": [dict(same, name="Audio Track"), dict(same, name="Audio Track"),
                              dict(same, name="Audio Track", volume=10 ** (-4 / 20)),
                              {"name": "Prelisten"}, dict(same, name="Click"), dict(same, name="Small Ambience"),
                              dict(same, name="Output"), dict(same, name="Master")]}
        m = M.merge(live, project)
        self.assertEqual([(r["index"], r["paired_by"]) for r in m["tracks"]],
                         [(0, "position"), (1, "position"), (2, "position"), (3, "name")])
        self.assertEqual(m["disagreements"], 1)
        self.assertIn("saved -4.0 dB", m["tracks"][2]["disagree"][0])
        self.assertEqual(m["only_live"], [])
        self.assertEqual(m["only_file"], ["Small Ambience"])
        self.assertEqual(m["file_internal"], ["Prelisten", "Click", "Output"])

    def test_plugin_lists(self):
        self.assertEqual(M.compare_plugins([{"name": "Compressor"}], ["compressor"]), [])
        self.assertTrue(M.compare_plugins([{"name": "Compressor"}], ["Channel EQ"]))


if __name__ == "__main__":
    unittest.main()
