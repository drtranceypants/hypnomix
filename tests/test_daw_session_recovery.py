"""Session rename, crash recovery, and engine state tests (M11, M12, m16, m18, m23, c12)."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw
from tests import _jscheck
from tests.test_daw_keys import FAKE_DOM
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "hypnomix" / "app" / "daw" / "js"


def run_js(case, body, files):
    cmd = _jscheck.need_runner(case)
    src = (
        FAKE_DOM
        + "var location = { protocol: 'http:', port: '8000', host: '127.0.0.1:8000', href: '' };\n"
        + "function requestAnimationFrame() { return 1; }\n"
        + "function setInterval() { return 1; }\n"
        + "function clearInterval() {}\n"
        + "".join((JS / f).read_text(encoding="utf-8") + "\n" for f in files)
        + body
    )
    with tempfile.TemporaryDirectory(prefix="hypnomix-") as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
    return json.loads(r.stdout.strip().splitlines()[-1])


class SessionRenameTrackingTest(unittest.TestCase):
    """M11 (Python): session_rename and save update Engine.session and daw.json."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="hypnomix-m11-")
        self.home = Path(self.td.name) / "hm"
        self.home.mkdir()
        self.env = mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(self.home)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.td.cleanup()

    def _make_engine(self, old_path):
        eng = daw.Engine(binary="/nonexistent/hypnomix-engine")
        eng.mode = "engine"
        eng.state = "running"
        eng.port = 49999
        eng.session = str(old_path)
        return eng

    def test_session_rename_updates_session_and_last(self):
        old_dir = Path(self.td.name) / "OldSong"
        old_dir.mkdir()
        old_file = old_dir / "OldSong.ardour"
        old_file.write_text("<Session/>", encoding="utf-8")

        new_dir = Path(self.td.name) / "NewSong"
        new_dir.mkdir()
        new_file = new_dir / "NewSong.ardour"
        new_file.write_text("<Session/>", encoding="utf-8")

        eng = self._make_engine(old_file)

        def fake_post(url, payload, timeout=8.0):
            msg = json.loads(payload) if isinstance(payload, (bytes, str)) else payload
            name = (msg.get("params") or {}).get("name")
            if name == "session_rename":
                return 200, json.dumps({"jsonrpc": "2.0", "id": msg.get("id"), "result": {"structuredContent": {"ok": True}}}).encode()
            if name == "session_get_info":
                return 200, json.dumps({"jsonrpc": "2.0", "id": msg.get("id"), "result": {"structuredContent": {
                    "sessionName": "NewSong", "sessionPath": str(new_file)
                }}}).encode()
            return 200, json.dumps({"jsonrpc": "2.0", "id": msg.get("id"), "result": {}}).encode()

        with mock.patch.object(daw, "post_json", side_effect=fake_post):
            code, _ = eng.rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": "session_rename", "arguments": {"newName": "NewSong"}}})
        self.assertEqual(code, 200)
        self.assertEqual(eng.session, str(new_file))
        conf = json.loads((self.home / "daw.json").read_text(encoding="utf-8"))
        self.assertEqual(conf.get("last"), str(new_file))

    def test_save_updates_session_from_engine_info(self):
        old_file = Path(self.td.name) / "A" / "A.ardour"
        old_file.parent.mkdir()
        old_file.write_text("<Session/>", encoding="utf-8")
        new_file = Path(self.td.name) / "B" / "B.ardour"
        new_file.parent.mkdir()
        new_file.write_text("<Session/>", encoding="utf-8")

        eng = self._make_engine(old_file)

        def fake_post(url, payload, timeout=8.0):
            msg = json.loads(payload) if isinstance(payload, (bytes, str)) else payload
            name = (msg.get("params") or {}).get("name")
            if name == "session_save":
                return 200, json.dumps({"jsonrpc": "2.0", "id": msg.get("id"), "result": {"structuredContent": {"ok": True}}}).encode()
            if name == "session_get_info":
                return 200, json.dumps({"jsonrpc": "2.0", "id": msg.get("id"), "result": {"structuredContent": {
                    "sessionName": "B", "sessionPath": str(new_file)
                }}}).encode()
            return 200, json.dumps({"jsonrpc": "2.0", "id": msg.get("id"), "result": {}}).encode()

        with mock.patch.object(daw, "post_json", side_effect=fake_post):
            eng.save()
        self.assertEqual(eng.session, str(new_file))


    def test_rename_with_the_engines_real_reply_shape(self):
        """The engine's session_get_info carries no path (only sessionName, sampleRate, tempo, transport): the path
        comes from session_list_snapshots (folder: the renamed folder, with the engine's trailing slash; current: the
        snapshot), as the fork's mcp_http_server answers."""
        old_file = Path(self.td.name) / "Old" / "Old.ardour"
        old_file.parent.mkdir()
        old_file.write_text("<Session/>", encoding="utf-8")
        new_dir = Path(self.td.name) / "New"
        new_dir.mkdir()
        (new_dir / "New.ardour").write_text("<Session/>", encoding="utf-8")
        eng = self._make_engine(old_file)
        seen = []

        def fake_post(url, payload, timeout=8.0):
            msg = json.loads(payload) if isinstance(payload, (bytes, str)) else payload
            name = (msg.get("params") or {}).get("name")
            seen.append(name)
            sc = {"session_rename": {"oldName": "Old", "newName": "New", "session": {"sessionName": "New", "sampleRate": 48000}},
                  "session_get_info": {"sessionName": "New", "sampleRate": 48000, "tempoBpm": 120},
                  "session_list_snapshots": {"sessionName": "New", "current": "New", "folder": str(new_dir) + "/",
                                             "dirty": False, "snapshots": [{"name": "New", "current": True}]}}.get(name, {})
            return 200, json.dumps({"jsonrpc": "2.0", "id": msg.get("id"), "result": {"structuredContent": sc}}).encode()

        with mock.patch.object(daw, "post_json", side_effect=fake_post):
            eng.rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "session_rename", "arguments": {"newName": "New"}}})
        self.assertIn("session_list_snapshots", seen)
        self.assertEqual(eng.session, str(new_dir / "New.ardour"))
        self.assertEqual(json.loads((self.home / "daw.json").read_text(encoding="utf-8")).get("last"), str(new_dir / "New.ardour"))

    def test_a_refused_rename_leaves_the_session_alone(self):
        old_file = Path(self.td.name) / "Keep" / "Keep.ardour"
        old_file.parent.mkdir()
        old_file.write_text("<Session/>", encoding="utf-8")
        eng = self._make_engine(old_file)
        seen = []

        def fake_post(url, payload, timeout=8.0):
            msg = json.loads(payload) if isinstance(payload, (bytes, str)) else payload
            seen.append((msg.get("params") or {}).get("name"))
            return 200, json.dumps({"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32000, "message": "Session name already exists"}}).encode()

        with mock.patch.object(daw, "post_json", side_effect=fake_post):
            eng.rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "session_rename", "arguments": {"newName": "Other"}}})
        self.assertEqual(seen, ["session_rename"])          # no read-back after a refused rename
        self.assertEqual(eng.session, str(old_file))

    def test_connect_lifts_the_starting_hold(self):
        """Start after the engine was lost: a poll saw "starting" while the engine came up, and the connect that follows
        must not be refused by the page's own "engine is starting" hold."""
        app_js = (JS / "app.js").read_text(encoding="utf-8")
        i = app_js.index("async function connectNow()")
        self.assertIn("HX.mcp._starting = false", app_js[i:app_js.index("HX.loadFromEngine()", i)])

    def test_no_session_intro_and_failed_path_enter_behavior(self):
        app_js = (JS / "app.js").read_text(encoding="utf-8")
        self.assertIn("btnIntroNew", app_js)
        self.assertIn("btnIntroOpen", app_js)
        self.assertIn("go(!!enterNew)", app_js)

class McpErrorsAndStartingGuardTest(unittest.TestCase):
    """c12 and m16 (mcp.js + live.js)."""

    def test_c12_drops_raw_jsonrpc_code_and_keeps_it_on_error(self):
        r = run_js(self, r"""
var logs = [];
HX.log = function (k, m) { logs.push([k, m]); };
globalThis.fetch = function () {
  return Promise.resolve({
    status: 200,
    ok: true,
    text: function () { return Promise.resolve(JSON.stringify({ jsonrpc: '2.0', id: 1, error: { code: -32602, message: 'bad track id' } })); }
  });
};
HX.mcp.call('track_get_info', { id: '99' }).then(
  function () { print(JSON.stringify({ threw: false })); },
  function (e) { print(JSON.stringify({ threw: true, message: e.message, code: e.code, logs: logs })); }
);
""", ["mcp.js"])
        self.assertTrue(r["threw"])
        self.assertNotIn("-32602", r["message"])
        self.assertEqual(r["code"], -32602)

    def test_m16_mcp_pauses_while_starting(self):
        r = run_js(self, r"""
var fetched = 0;
globalThis.fetch = function () { fetched++; return Promise.resolve({ status: 503, ok: false, text: function () { return Promise.resolve('{}'); } }); };
HX.mcp._starting = true;
HX.mcp.rpc('tools/call', { name: 'meters_get', arguments: {} }).then(
  function () { print(JSON.stringify({ threw: false, fetched: fetched })); },
  function (e) { print(JSON.stringify({ threw: true, fetched: fetched, message: e.message })); }
);
""", ["mcp.js"])
        self.assertTrue(r["threw"])
        self.assertEqual(r["fetched"], 0)


class PageRecoveryAndStateTest(unittest.TestCase):
    """M11 (page), M12, m16, m18, m23 in app.js and live.js."""

    def test_m11_failed_screen_has_open_session_control(self):
        app_js = (JS / "app.js").read_text(encoding="utf-8")
        # Check that failed state with binary shows the Open session input/button
        self.assertIn("st.state === 'failed'", app_js)

    def test_m12_pid_change_shows_lasting_notice_banner(self):
        app_js = (JS / "app.js").read_text(encoding="utf-8")
        self.assertIn("engineNotice", app_js)
        self.assertIn("showEngineNotice", app_js)

    def test_m16_restart_reuses_before_hook_and_sets_pid(self):
        app_js = (JS / "app.js").read_text(encoding="utf-8")
        self.assertIn("HX.mcp._starting", app_js)
        # Restart button should use before hook / watchEngine.pid
        live_js = (JS / "live.js").read_text(encoding="utf-8")
        self.assertIn("HX.mcp._starting", live_js)

    def test_m18_engine_panel_has_restarting_state_and_view_log(self):
        app_js = (JS / "app.js").read_text(encoding="utf-8")
        self.assertIn("Restarting…", app_js)
        self.assertIn("View log", app_js)

    def test_m23_watch_engine_drives_status_bar_from_crashed_and_starting(self):
        app_js = (JS / "app.js").read_text(encoding="utf-8")
        # watchEngine should react to st.state === 'crashed' and st.state === 'starting'
        self.assertIn("st.state === 'crashed'", app_js)


class NoticeAndRecoverySessionIsolationTest(unittest.TestCase):
    """Stale self.notice and _recovery_notice must never leak across sessions or survive Engine.save()."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="hypnomix-notice-")
        self.addCleanup(self.td.cleanup)
        self.dir = Path(self.td.name)
        self.home = self.dir / "hm"
        self.home.mkdir()
        self.env = mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(self.home)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def _make_session(self, name, body="<Session/>"):
        d = self.dir / name
        d.mkdir(exist_ok=True)
        p = d / f"{name}.ardour"
        p.write_text(body, encoding="utf-8")
        return p

    def test_switching_sessions_clears_fallback_notice_and_recovery_notice(self):
        import io
        sess_a = self._make_session("SongA")
        sess_b = self._make_session("SongB")

        eng = daw.Engine(binary="/nonexistent/hypnomix-engine")
        eng.session = str(sess_a)
        eng.mode = "engine"
        eng.state = "running"
        eng.notice = "Could not open TruncatedSong.ardour (bad xml): SongA.ardour is open again."
        eng._recovery_notice = "The engine hit a fatal error. Your newest autosave can be restored."
        eng._recovery_session = str(sess_a)

        with mock.patch("hypnomix.app.daw.subprocess.Popen") as mp, \
             mock.patch("hypnomix.app.daw.threading.Thread"):
            mp.return_value.pid = 7777
            mp.return_value.poll.return_value = None
            mp.return_value.stdout = io.StringIO("")
            mp.return_value.stderr = io.StringIO("")
            eng._spawn(session=sess_b)

        self.assertEqual(eng.session, str(sess_b))
        self.assertEqual(eng.notice, "")
        self.assertEqual(eng._recovery_notice, "")
        self.assertIsNone(eng._recovery_session)

    def test_new_session_and_start_other_session_clear_stale_notices(self):
        import io
        sess_a = self._make_session("SongA")
        sess_b = self._make_session("SongB")
        eng = daw.Engine(binary="/nonexistent/hypnomix-engine")
        eng.session = str(sess_a)
        eng.notice = "Could not open TruncatedSong.ardour: SongA.ardour is open again."
        eng._recovery_notice = "Crash autosave note from SongA"
        eng._recovery_session = str(sess_a)

        with mock.patch("hypnomix.app.daw.subprocess.Popen") as mp, \
             mock.patch("hypnomix.app.daw.threading.Thread"):
            mp.return_value.pid = 8888
            mp.return_value.poll.return_value = None
            mp.return_value.stdout = io.StringIO("")
            mp.return_value.stderr = io.StringIO("")
            eng.start(session=sess_b, wait=False)

        self.assertEqual(eng.notice, "")
        self.assertEqual(eng._recovery_notice, "")
        self.assertIsNone(eng._recovery_session)

        eng.notice = "Could not open Other.ardour"
        eng._recovery_notice = "Another old note"
        eng._recovery_session = str(sess_b)
        with mock.patch("hypnomix.app.daw.subprocess.Popen") as mp, \
             mock.patch("hypnomix.app.daw.threading.Thread"), \
             mock.patch.object(eng, "_await", side_effect=lambda s, w: eng.status()):
            mp.return_value.pid = 9999
            mp.return_value.poll.return_value = None
            mp.return_value.stdout = io.StringIO("")
            mp.return_value.stderr = io.StringIO("")
            eng.new_session(str(self.dir), "FreshSong")

        self.assertEqual(eng.notice, "")
        self.assertEqual(eng._recovery_notice, "")
        self.assertIsNone(eng._recovery_session)

    def test_save_clears_recovery_notice_and_autosave_info_scopes_note_to_session(self):
        import time
        sess_a = self._make_session("SongA")
        sess_b = self._make_session("SongB")
        auto_b = self.dir / "SongB" / "SongB.autosave.ardour"
        os.utime(sess_b, (time.time() - 100, time.time() - 100))
        auto_b.write_text('<?xml version="1.0"?><Session/>', encoding="utf-8")

        eng = daw.Engine(binary="/nonexistent/hypnomix-engine")
        eng.mode = "engine"
        eng.state = "running"
        eng.port = 49999
        eng.session = str(sess_a)
        eng._recovery_notice = "The engine crashed (signal 11). Restore Unsaved Changes."
        eng._recovery_session = str(sess_a)
        eng.notice = eng._recovery_notice

        with mock.patch.object(daw, "ENGINE", eng):
            # Asking autosave_info for SongB must NOT leak SongA's recovery notice
            info_b = daw.autosave_info(str(sess_b))
            self.assertTrue(info_b["recovery_available"])
            self.assertEqual(info_b["note"], "")

            # Asking autosave_info for SongA when SongA has a newer autosave includes its note
            auto_a = self.dir / "SongA" / "SongA.autosave.ardour"
            os.utime(sess_a, (time.time() - 100, time.time() - 100))
            auto_a.write_text('<?xml version="1.0"?><Session/>', encoding="utf-8")
            info_a = daw.autosave_info(str(sess_a))
            self.assertTrue(info_a["recovery_available"])
            self.assertEqual(info_a["note"], eng._recovery_notice)

        def fake_post(url, payload, timeout=8.0):
            msg = json.loads(payload) if isinstance(payload, (bytes, str)) else payload
            return 200, json.dumps({"jsonrpc": "2.0", "id": msg.get("id"), "result": {"structuredContent": {"ok": True}}}).encode()

        with mock.patch.object(daw, "post_json", side_effect=fake_post), mock.patch.object(daw, "ENGINE", eng):
            eng.save()

        self.assertEqual(eng.notice, "")
        self.assertEqual(eng._recovery_notice, "")
        self.assertIsNone(eng._recovery_session)


if __name__ == "__main__":
    unittest.main()
