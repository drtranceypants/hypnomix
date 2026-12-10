"""Regression tests for safe session loading after plug-in crash loops, missing media detection,
and calm recovery prompts in plugin_health.js."""
import io
import json
import os
import signal
import sys
import tempfile
import textwrap
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from hypnomix.app import daw as DW
from tests.test_daw_keys import FAKE_DOM, TRACKS, run_js
from tests.test_daw_plugin_crash import run_js_after


SESSION_WITH_PLUGINS = """<?xml version="1.0" encoding="UTF-8"?>
<Session version="7003" name="MyTrack" sample-rate="48000">
  <Sources>
    <Source name="kick.wav" type="audio" id="10"/>
  </Sources>
  <Routes>
    <Route id="100" name="Drums">
      <Processor id="101" name="player:Drums" type="diskreader" active="1"/>
      <Processor id="102" name="recorder:Drums" type="diskwriter" active="1"/>
      <Processor id="103" name="Polarity" type="polarity" active="1"/>
      <Processor id="104" name="Trim" type="trim" active="1"/>
      <Processor id="105" name="BadAU" type="au" unique-id="aufx-badd-test" active="1"/>
      <Processor id="106" name="BadAudioUnit" type="audiounit" unique-id="aufx-bad2-test" active="1"/>
      <Processor id="107" name="BadVST3" type="vst3" unique-id="ABCDEF01" active="1"/>
      <Processor id="108" name="BadVST" type="vst" active="1"/>
      <Processor id="109" name="BadLXVST" type="lxvst" active="1"/>
      <Processor id="110" name="BadMacVST" type="macvst" active="1"/>
      <Processor id="111" name="BadMacDashVST" type="mac-vst" active="1"/>
      <Processor id="112" name="BadWinVST" type="windows-vst" active="1"/>
      <Processor id="113" name="StockLua" type="luaproc" active="1"/>
      <Processor id="114" name="StockLV2" type="lv2" active="1"/>
      <Processor id="115" name="TriggerBox" type="triggerbox" active="1"/>
      <Processor id="116" name="IntSend" type="intsend" active="1"/>
      <Processor id="117" name="IntReturn" type="intreturn" active="1"/>
      <Processor id="118" name="AuxSend" type="send" active="1"/>
      <Processor id="119" name="AuxReturn" type="return" active="1"/>
      <Processor id="120" name="Amp" type="amp" active="1"/>
      <Processor id="121" name="meter-Drums" type="meter" active="1"/>
      <Processor id="122" name="MainOuts" type="main-outs" active="1"/>
    </Route>
  </Routes>
</Session>
"""


class WriteSafeSnapshotTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="hypnomix-safe-")
        self.addCleanup(self.td.cleanup)
        self.dir = Path(self.td.name)

    def test_deactivates_all_plugins_preserving_builtins_supports_strip_fallback_and_never_overwrites(self):
        orig = self.dir / "MyTrack.ardour"
        orig.write_text(SESSION_WITH_PLUGINS, encoding="utf-8")
        before_bytes = orig.read_bytes()

        safe1, disabled1 = DW.write_safe_snapshot(orig)
        self.assertEqual(orig.read_bytes(), before_bytes)
        self.assertEqual(safe1.name, "MyTrack (Safe - Plug-ins Off).ardour")
        self.assertTrue(safe1.is_file())
        self.assertEqual(
            disabled1,
            ["BadAU", "BadAudioUnit", "BadVST3", "BadVST", "BadLXVST", "BadMacVST",
             "BadMacDashVST", "BadWinVST", "StockLua", "StockLV2"],
        )

        root1 = ET.parse(safe1).getroot()
        by_name1 = {p.get("name"): p.get("active") for p in root1.findall(".//Processor")}
        # Every plug-in remains in chain with active="0" so user can re-enable one at a time
        for pname in disabled1:
            self.assertEqual(by_name1.get(pname), "0", pname)
        # Internal routing/gain/triggerbox processors remain active="1"
        for internal in ("player:Drums", "Trim", "TriggerBox", "IntSend", "Amp", "MainOuts"):
            self.assertEqual(by_name1.get(internal), "1", internal)

        # Stripping a known offending plug-in keeps all other plug-ins deactivated in place
        safe2, _ = DW.write_safe_snapshot(orig, strip_ids=["BadVST3"])
        self.assertEqual(safe2.name, "MyTrack (Safe - Plug-ins Off) (2).ardour")
        root2 = ET.parse(safe2).getroot()
        names2 = {p.get("name"): p.get("active") for p in root2.findall(".//Processor")}
        self.assertNotIn("BadVST3", names2)
        self.assertEqual(names2.get("BadAU"), "0")

        # mode="strip" fallback strips all third-party plug-ins completely
        safe3, _ = DW.write_safe_snapshot(orig, mode="strip")
        self.assertEqual(safe3.name, "MyTrack (Safe - Plug-ins Off) (3).ardour")
        root3 = ET.parse(safe3).getroot()
        kept_types3 = [p.get("type") for p in root3.findall(".//Processor")]
        self.assertEqual(
            kept_types3,
            ["diskreader", "diskwriter", "polarity", "trim", "luaproc", "lv2", "triggerbox",
             "intsend", "intreturn", "send", "return", "amp", "meter", "main-outs"],
        )
        self.assertTrue(safe1.is_file() and safe2.is_file() and safe3.is_file())

    def test_malformed_or_non_session_xml_raises_value_error_without_writing(self):
        bad = self.dir / "Broken.ardour"
        bad.write_text("<Session><Broken", encoding="utf-8")
        with self.assertRaises(ValueError):
            DW.write_safe_snapshot(bad)
        self.assertFalse((self.dir / "Broken (Safe - Plug-ins Off).ardour").exists())

        wrong_root = self.dir / "Other.ardour"
        wrong_root.write_text("<Project/>", encoding="utf-8")
        with self.assertRaises(ValueError):
            DW.write_safe_snapshot(wrong_root)
        self.assertFalse((self.dir / "Other (Safe - Plug-ins Off).ardour").exists())

        with self.assertRaises(ValueError):
            DW.write_safe_snapshot(self.dir / "Missing.ardour")


class LoadCrashAndOpenSafeTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="hypnomix-loadcrash-")
        self.addCleanup(self.td.cleanup)
        self.dir = Path(self.td.name)
        self.home = self.dir / "hm"
        self.home.mkdir()
        self.env = mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(self.home)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_single_load_crash_and_crash_loop_expose_safe_mode_available(self):
        sess = self.dir / "Crashy.ardour"
        sess.write_text(SESSION_WITH_PLUGINS, encoding="utf-8")

        eng = DW.Engine(binary="/nonexistent/engine")
        eng.session = str(sess)
        eng.mode = "engine"
        eng.state = "starting"
        eng._gen = 1
        restarts = []
        eng.start = lambda **kw: restarts.append(kw)

        eng.log.append("Plug-in 'BadVST3' crashed engine on previous run; added to blocklist.")

        class CrashProc:
            pid = 9191
            stdout = io.StringIO("")
            def wait(self): return -11
            def poll(self): return -11

        eng._read(CrashProc(), 1)
        st1 = eng.status()
        self.assertTrue(st1["load_crashed"])
        self.assertTrue(st1["safe_mode_available"])
        self.assertFalse(st1["safe_mode_active"])
        self.assertEqual(st1["crashed_plugin"], "BadVST3")
        self.assertEqual(len(restarts), 1)

        # Verify crash report marks the crashed plug-in inside isolated HYPNOMIX_HOME/crashes
        from hypnomix.core import report as HR
        recs = HR.crashes()
        self.assertTrue(recs)
        self.assertEqual(recs[0].get("crashed_plugin"), "BadVST3")
        self.assertIn("BadVST3", HR.crash_text(recs[0]))

        # Simulate reaching MAX_RESTARTS while still failing to load -> never dead-end
        for gen in range(2, DW.MAX_RESTARTS + 3):
            eng._gen = gen
            eng.state = "starting"
            eng._read(CrashProc(), gen)
        st_loop = eng.status()
        self.assertEqual(st_loop["state"], "failed")
        self.assertTrue(st_loop["load_crashed"])
        self.assertTrue(st_loop["safe_mode_available"])

        # Even if tier-1 deactivated safe snapshot still crashes, tier-2 fallback stays available (no dead end)
        eng.safe_mode_active = True
        eng._safe_mode_tier = 1
        self.assertTrue(eng.status()["safe_mode_available"])

        # Invalid/missing session file makes safe_mode_available False even when load_crashed is True
        sess.write_text("not xml", encoding="utf-8")
        self.assertFalse(eng.status()["safe_mode_available"])

    def test_normal_ready_or_opening_other_session_clears_load_crashed(self):
        sess_a = self.dir / "A.ardour"
        sess_a.write_text(SESSION_WITH_PLUGINS, encoding="utf-8")
        sess_b = self.dir / "B.ardour"
        sess_b.write_text(SESSION_WITH_PLUGINS, encoding="utf-8")

        eng = DW.Engine(binary="/nonexistent/engine")
        eng.session = str(sess_a)
        eng.load_crashed = True
        eng.load_crashed_at = 100.0
        eng._gen = 1
        eng._want = 45678
        eng.state = "starting"

        class ReadyProc:
            pid = 2222
            args = ["/nonexistent/engine"]
            stdout = io.StringIO('HYPNOMIX-ENGINE READY port=45678 ws=0 backend="CoreAudio"\n')
            def wait(self):
                eng._stopping = True
                return 0
            def poll(self):
                return None

        with mock.patch.object(eng, "_check_pending"), \
             mock.patch.object(eng, "restore_click"), \
             mock.patch.object(eng, "restore_record_format"), \
             mock.patch.object(eng, "_ensure_macos_au_scanned"):
            eng._read(ReadyProc(), 1)
        self.assertEqual(eng.state, "running")
        self.assertFalse(eng.load_crashed)
        self.assertFalse(eng.status()["safe_mode_available"])

        # Opening a different session clears load_crashed and safe_mode_active
        eng.load_crashed = True
        eng.safe_mode_active = True
        eng._safe_snapshot_path = str(sess_a)
        with mock.patch("hypnomix.app.daw.subprocess.Popen") as mp, \
             mock.patch("hypnomix.app.daw.threading.Thread"):
            mp.return_value.pid = 3333
            mp.return_value.poll.return_value = None
            mp.return_value.stdout = io.StringIO("")
            mp.return_value.stderr = io.StringIO("")
            eng._stopping = False
            eng.start(session=sess_b, wait=False)
        self.assertFalse(eng.load_crashed)
        self.assertFalse(eng.safe_mode_active)

    def test_open_safe_post_route_with_mock_engine_start(self):
        sess = self.dir / "Track.ardour"
        sess.write_text(SESSION_WITH_PLUGINS, encoding="utf-8")
        eng = DW.Engine(binary="/nonexistent/engine")
        eng.session = str(sess)
        eng.restarts = [time.time(), time.time()]
        eng.load_crashed = True
        eng.load_crashed_at = 555.0

        started = []
        with mock.patch.object(DW, "ENGINE", eng), \
             mock.patch.object(eng, "start", side_effect=lambda **kw: started.append(kw) or {"state": "starting"}):
            code, body = DW.handle_post("/api/daw/open-safe", {})

        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        safe_p = Path(body["session"])
        self.assertEqual(safe_p.name, "Track (Safe - Plug-ins Off).ardour")
        self.assertTrue(safe_p.is_file())
        self.assertEqual(body["mode"], "deactivate")
        self.assertIn("BadVST3", body["deactivated"])
        self.assertEqual(len(started), 1)
        self.assertEqual(Path(started[0]["session"]), safe_p)
        self.assertFalse(started[0]["wait"])
        st = eng.status()
        self.assertTrue(st["safe_mode_active"])
        self.assertEqual(st["safe_mode_tier"], 1)
        self.assertFalse(st["load_crashed"])
        self.assertFalse(st["safe_mode_available"])
        self.assertEqual(st["restarts"], 0)

        # Simulate tier-1 crash escalating to tier-2 strip mode
        eng.load_crashed = True
        eng.load_crashed_at = 666.0
        self.assertTrue(eng.status()["safe_mode_available"])
        with mock.patch.object(DW, "ENGINE", eng), \
             mock.patch.object(eng, "start", side_effect=lambda **kw: started.append(kw) or {"state": "starting"}):
            code2, body2 = DW.handle_post("/api/daw/open-safe", {"session": str(sess)})
        self.assertEqual(code2, 200)
        self.assertEqual(body2["mode"], "strip")
        self.assertEqual(eng.status()["safe_mode_tier"], 2)

    def test_open_safe_post_route_requires_session(self):
        eng = DW.Engine(binary="/nonexistent/engine")
        with mock.patch.object(DW, "ENGINE", eng):
            code, body = DW.handle_post("/api/daw/open-safe", {})
        self.assertEqual(code, 400)
        self.assertIn("error", body)

    @unittest.skipIf(sys.platform == "win32", "shebang script fake engine requires POSIX")
    def test_end_to_end_crash_loop_then_open_safe_runs_cleanly(self):
        fake_bin = self.dir / "hypnomix-engine"
        fake_bin.write_text(textwrap.dedent(f"""\
            #!{sys.executable}
            import os, sys, http.server
            args = []
            opts = {{"port": 4820}}
            it = iter(sys.argv[1:])
            for a in it:
                if a == "--":
                    args += list(it)
                elif a == "--port": opts["port"] = int(next(it))
                elif a == "--parent-pid": next(it)
                elif a == "-b": next(it)
                elif a in ("--output-device", "--input-device", "-d"): next(it)
            snap = args[1] if len(args) > 1 else ""
            if "Safe - Plug-ins Off" not in snap:
                os.kill(os.getpid(), 11)
            class H(http.server.BaseHTTPRequestHandler):
                def log_message(self, *a): pass
                def do_POST(self):
                    req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    out = b'{{"jsonrpc":"2.0","id":1,"result":{{}}}}'
                    self.send_response(200); self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
            class Srv(http.server.ThreadingHTTPServer):
                def server_bind(self):
                    import socketserver
                    socketserver.TCPServer.server_bind(self)
            srv = Srv(("127.0.0.1", opts["port"]), H)
            print(f'HYPNOMIX-ENGINE READY port={{srv.server_address[1]}} ws=0 backend="None (Dummy)"', flush=True)
            srv.serve_forever()
        """), encoding="utf-8")
        fake_bin.chmod(0o755)

        sess = self.dir / "CrashSong.ardour"
        sess.write_text(SESSION_WITH_PLUGINS, encoding="utf-8")
        eng = DW.Engine(binary=fake_bin, attach_url="http://127.0.0.1:9/mcp")
        self.addCleanup(eng.stop)
        eng.dummy = True

        with mock.patch.object(DW, "ENGINE", eng):
            eng.start(session=sess, wait=False)
            deadline = time.time() + 15.0
            while time.time() < deadline and eng.status()["state"] != "failed":
                time.sleep(0.05)
            st_failed = eng.status()
            self.assertEqual(st_failed["state"], "failed")
            self.assertTrue(st_failed["load_crashed"])
            self.assertTrue(st_failed["safe_mode_available"])

            code, res = DW.handle_post("/api/daw/open-safe", {})
            self.assertEqual(code, 200)
            self.assertTrue(res["ok"])
            deadline = time.time() + 15.0
            while time.time() < deadline and eng.status()["state"] != "running":
                time.sleep(0.05)
            st_safe = eng.status()
            self.assertEqual(st_safe["state"], "running")
            self.assertTrue(st_safe["safe_mode_active"])
            self.assertFalse(st_safe["load_crashed"])
            self.assertFalse(st_safe["safe_mode_available"])
            self.assertEqual(Path(st_safe["session"]), Path(res["session"]))


class MissingMediaCheckTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="hypnomix-media-")
        self.addCleanup(self.td.cleanup)
        self.dir = Path(self.td.name)

    def test_find_missing_media_stat_only_and_deduped(self):
        audio_dir = self.dir / "interchange" / "Song" / "audiofiles"
        audio_dir.mkdir(parents=True)
        (audio_dir / "present.wav").write_bytes(b"RIFF")
        ext_dir = self.dir / "externals"
        ext_dir.mkdir()
        (ext_dir / "ext.wav").write_bytes(b"RIFF")
        abs_file = self.dir / "abs.wav"
        abs_file.write_bytes(b"RIFF")

        sess = self.dir / "Song.ardour"
        sess.write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<Session version="7003" name="Song">
  <Sources>
    <Source name="present.wav" type="audio" id="1"/>
    <Source name="externals/ext.wav" type="audio" id="2"/>
    <Source name="{abs_file}" type="audio" id="3"/>
    <Source name="keys.mid" type="midi" id="4"/>
    <Source name="missing_vox.wav" type="audio" id="5"/>
    <Source name="missing_vox.wav" type="audio" id="6"/>
    <Source name="/nonexistent/folder/missing_bass.wav" type="audio" id="7"/>
  </Sources>
</Session>
""", encoding="utf-8")

        missing = DW.find_missing_media(sess)
        self.assertEqual(missing, ["missing_vox.wav", "missing_bass.wav"])

        eng = DW.Engine(binary="/nonexistent/engine")
        eng.session = str(sess)
        eng.state = "stopped"
        self.assertEqual(eng.status()["missing_media"], [])
        eng.state = "running"
        self.assertEqual(eng.status()["missing_media"], ["missing_vox.wav", "missing_bass.wav"])

    def test_find_missing_media_caps_and_handles_bad_xml(self):
        sources = "".join(f'<Source name="m_{i}.wav" type="audio" id="{i}"/>' for i in range(80))
        sess = self.dir / "Many.ardour"
        sess.write_text(f'<Session><Sources>{sources}</Sources></Session>', encoding="utf-8")
        missing = DW.find_missing_media(sess)
        self.assertEqual(len(missing), DW.MISSING_MEDIA_MAX)
        self.assertEqual(missing[0], "m_0.wav")

        bad = self.dir / "Bad.ardour"
        bad.write_text("<Session><broken", encoding="utf-8")
        self.assertEqual(DW.find_missing_media(bad), [])


class PluginHealthSafeLoadAndMissingMediaJSTest(unittest.TestCase):
    def test_dialog_once_per_episode_survives_reload_and_clears(self):
        r = run_js_after(
            self,
            r"""
var store = {};
var localStorage = {
  getItem: function (k) { return k in store ? store[k] : null; },
  setItem: function (k, v) { store[k] = String(v); },
  removeItem: function (k) { delete store[k]; }
};
""",
            ["store.js", "mock.js", "plugin_health.js"],
            TRACKS
            + r"""
var dialogs = [], posts = [], toasts = [];
HX.toast = function (t) { toasts.push(t); };
HX.api = {
  post: function (url, body) {
    posts.push([url, body]);
    return Promise.resolve({ ok: true, session: '/tmp/A (Safe - Plug-ins Off).ardour', removed: ['BadVST3'] });
  }
};
var nextChoice = 'cancel';
HX.dialog = function (opts) {
  dialogs.push({ title: opts.title, body: opts.body, buttons: opts.buttons.map(function (b) { return b.label; }) });
  return Promise.resolve(nextChoice);
};
function ticks(n) { var p = Promise.resolve(); for (var i = 0; i < n; i++) p = p.then(function () {}); return p; }
var out = {};
HX.emit('engine-app', { state: 'failed', session: '/tmp/A.ardour', load_crashed: true, safe_mode_available: true, load_crashed_at: 101.5, crashed_plugin: 'BadVST3' });
ticks(20).then(function () {
  out.firstDialogs = dialogs.slice();
  /* same crash episode after reload: must NOT pop dialog again */
  eval(PH_SOURCE);
  HX.emit('engine-app', { state: 'failed', session: '/tmp/A.ardour', load_crashed: true, safe_mode_available: true, load_crashed_at: 101.5, crashed_plugin: 'BadVST3' });
  return ticks(20);
}).then(function () {
  out.afterReloadCount = dialogs.length;
  /* different session crashes: must pop dialog */
  nextChoice = 'safe';
  HX.emit('engine-app', { state: 'failed', session: '/tmp/B.ardour', load_crashed: true, safe_mode_available: true, load_crashed_at: 202.0 });
  return ticks(20);
}).then(function () {
  out.afterDiffCount = dialogs.length;
  out.postsAfterSafe = posts.slice();
  /* clear load_crashed, then crash A again -> must pop and call restart on 'retry' */
  HX.emit('engine-app', { state: 'running', session: '/tmp/A.ardour', load_crashed: false, safe_mode_available: false });
  nextChoice = 'retry';
  HX.emit('engine-app', { state: 'crashed', session: '/tmp/A.ardour', load_crashed: true, safe_mode_available: true });
  return ticks(20);
}).then(function () {
  out.finalCount = dialogs.length;
  out.postsAll = posts.slice();
  print(JSON.stringify(out));
});
""",
        )
        self.assertEqual(len(r["firstDialogs"]), 1)
        self.assertIn("Plug-in crash prevented session load", r["firstDialogs"][0]["title"])
        body_txt = " ".join(r["firstDialogs"][0]["body"])
        self.assertIn("untouched", body_txt)
        self.assertIn("BadVST3", body_txt)
        self.assertIn("every other plug-in stays on", body_txt)
        self.assertIn("Open without BadVST3", r["firstDialogs"][0]["buttons"])
        self.assertIn("Try again", r["firstDialogs"][0]["buttons"])
        self.assertEqual(r["afterReloadCount"], 1)
        self.assertEqual(r["afterDiffCount"], 2)
        self.assertEqual(r["postsAfterSafe"], [["/api/daw/open-safe", {}]])
        self.assertEqual(r["finalCount"], 3)
        self.assertEqual(r["postsAll"], [["/api/daw/open-safe", {}], ["/api/daw/restart", {}]])

    def test_no_engine_inline_button_and_fallback_when_dialog_unavailable(self):
        r = run_js(
            self,
            TRACKS
            + r"""
var noEngBtns = HX.h('div#noEngineBtns');
var startBtn = HX.h('button.btn', { type: 'button' }, 'Start the engine');
var againBtn = HX.h('button.btn', { type: 'button' }, 'Look again');
noEngBtns.append(startBtn, againBtn);
document.body.append(noEngBtns);
HX.$ = function (s) { return s === '#noEngineBtns' ? noEngBtns : null; };
HX.dialog = undefined;
var posts = [], toasts = [], notices = [];
HX.toast = function (t) { toasts.push(t); };
HX.showEngineNotice = function (txt, btns) { notices.push([txt, (btns || []).length]); };
HX.api = { post: function (u, b) { posts.push([u, b]); return Promise.resolve({ ok: true, removed: [] }); } };

HX.emit('engine-app', { state: 'failed', session: '/tmp/Song.ardour', load_crashed: true, safe_mode_available: true });
HX.emit('engine-app', { state: 'failed', session: '/tmp/Song.ardour', load_crashed: true, safe_mode_available: true });
var btnLabels1 = noEngBtns.kids.map(function (k) { return k.kids ? k.kids.map(function (c) { return c.text; }).join('') : ''; });
var safeBtn = noEngBtns.kids[1];
safeBtn.click();
Promise.resolve().then(function () {
  HX.emit('engine-app', { state: 'running', session: '/tmp/Song.ardour', load_crashed: false, safe_mode_available: false });
  var btnLabels2 = noEngBtns.kids.map(function (k) { return k.kids ? k.kids.map(function (c) { return c.text; }).join('') : ''; });
  print(JSON.stringify({ btnLabels1: btnLabels1, btnLabels2: btnLabels2, posts: posts, toasts: toasts, notices: notices }));
});
""",
            ["store.js", "mock.js", "plugin_health.js"],
        )
        self.assertEqual(r["btnLabels1"], ["Start the engine", "Open with plug-ins off", "Look again"])
        self.assertEqual(r["btnLabels2"], ["Start the engine", "Look again"])
        self.assertEqual(r["posts"], [["/api/daw/open-safe", {}]])
        self.assertEqual(len(r["notices"]), 1)
        self.assertTrue(any("Plug-in crash prevented session load" in t for t in r["toasts"]))

    def test_missing_media_warns_once_per_session(self):
        r = run_js(
            self,
            TRACKS
            + r"""
var toasts = [];
HX.toast = function (t) { toasts.push(t); };
HX.emit('engine-app', { state: 'running', session: '/tmp/SongA.ardour', missing_media: ['kick.wav', 'vox.wav'] });
HX.emit('engine-app', { state: 'running', session: '/tmp/SongA.ardour', missing_media: ['kick.wav', 'vox.wav'] });
HX.emit('engine-app', { state: 'running', session: '/tmp/SongB.ardour', missing_media: ['bass.wav'] });
print(JSON.stringify({ toasts: toasts }));
""",
            ["store.js", "mock.js", "plugin_health.js"],
        )
        self.assertEqual(len(r["toasts"]), 2)
        self.assertIn("2 audio files", r["toasts"][0])
        self.assertIn("kick.wav, vox.wav", r["toasts"][0])
        self.assertIn("1 audio file", r["toasts"][1])
        self.assertIn("bass.wav", r["toasts"][1])


if __name__ == "__main__":
    unittest.main()
