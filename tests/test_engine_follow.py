"""The app follows engine 0.4.0 (autosave during playback, recovery copies, dropout count, name errors) and still works
with engine 0.3.0. A fake engine stands in for the real one; none is started."""
import os, tempfile, time, unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw as DW
from tests.test_daw_autosave import FakeEngine, XML
from tests.test_studio_ui_fixes import run


class AutosaveDuringPlayback(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.dir = Path(self.td.name)
        self.main = self.dir / "Song.ardour"
        self.main.write_text(XML % "<saved/>", encoding="utf-8")
        os.utime(self.main, (time.time() - 100, time.time() - 100))
        self.auto = self.dir / "Song.autosave.ardour"

    def test_call_shape_is_an_absolute_path_only(self):
        e = FakeEngine(self.dir, {"session_autosave": "ok"})
        seen = []
        orig = e.call
        e.call = lambda m, p=None, timeout=8.0: (seen.append(p), orig(m, p, timeout))[1]
        with mock.patch.object(DW, "ENGINE", e):
            code, res = DW.autosave_handle({"action": "tick", "session": str(self.main)})
        self.assertTrue(res["saved"])
        self.assertEqual(seen, [{"name": "session_autosave", "arguments": {"path": str(self.auto)}}])

    def test_page_waits_for_the_transport_only_without_session_autosave(self):
        out = run(["util.js"], r"""
var W = HX.autosaveWaitsForTransport, play = { playing: true }, rec = { recording: true }, idle = { playing: false };
print([W(play, ['session_autosave']), W(rec, ['session_autosave']), W(play, ['session_quick_snapshot']),
       W(rec, []), W(play, undefined), W(idle, []), W(null, [])].join(','));
""")
        self.assertEqual(out.strip(), "false,false,true,true,true,false,false")

    def test_app_uses_the_helper(self):
        src = (Path(DW.__file__).parent / "daw" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn("HX.autosaveWaitsForTransport(HX.T, HX.mcp.tools)", src)


class _Proc:
    def __init__(self, lines):
        import io
        self.stderr = io.StringIO("\n".join(lines) + "\n")


class RecoveryAfterEngineStops(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.dir = Path(self.td.name)
        self.main = self.dir / "Song.ardour"
        self.main.write_text(XML % "<saved/>", encoding="utf-8")
        os.utime(self.main, (time.time() - 100, time.time() - 100))
        self.auto = self.dir / "Song.autosave.ardour"
        self.pend = self.dir / "Song.pending"

    def write(self, path, age):
        path.write_text(XML % "<edits/>", encoding="utf-8")
        os.utime(path, (time.time() - age, time.time() - age))

    def test_newest_valid_copy_wins(self):
        c = lambda: DW.recovery_choice(str(self.main))
        self.assertIsNone(c())
        self.write(self.pend, 10)
        self.assertEqual(c(), "pending")
        self.write(self.auto, 10)                       # same age: the engine's copy, which it loads by itself
        self.assertEqual(c(), "pending")
        self.write(self.auto, 2)                        # clearly newer: the autosave
        self.assertEqual(c(), "autosave")
        self.pend.write_text("", encoding="utf-8")      # a broken .pending is not a copy
        self.assertEqual(c(), "autosave")
        self.pend.unlink()
        self.write(self.auto, 500)                      # older than the saved file
        self.assertIsNone(c())

    def test_causes_are_plain_and_never_say_lost_when_a_copy_exists(self):
        for code, word in ((3, "disconnected"), (4, "sample rate"), (9, "fatal"), (70, "unexpected"), (75, "plug-in")):
            n = DW.restart_notice(DW.exit_cause(code), "pending", True)
            self.assertIn(word, n)
            self.assertIn("kept and is back", n)
            self.assertNotIn("lost", n)
        self.assertIn("signal 11", DW.exit_cause(-11))
        self.assertIn("signal 6", DW.exit_cause(None, None, 6))
        self.assertIn("newest autosave", DW.restart_notice(DW.exit_cause(-11), "autosave", True, time.time()))
        self.assertNotIn("were lost", DW.restart_notice("", "autosave", True))
        self.assertEqual(DW.restart_notice(DW.exit_cause(-11), None, True), DW.LOST_NOTICE)   # no copy at all: plainly lost
        self.assertEqual(DW.restart_notice(DW.exit_cause(3), None, False), "")              # nothing unsaved: no notice

    def test_the_engines_stderr_line_is_read(self):
        e = DW.Engine()
        e._say = lambda line: None
        e._drain(_Proc(['[ERROR]: hypnomix-engine exiting with code 75: plug-in hung; unsaved work kept in "/x/Song.pending" ...']), 0)
        self.assertEqual(e._exit_line, (75, None))
        e._drain(_Proc(["[FATAL]: hypnomix-engine crashed: signal 11"]), 0)
        self.assertEqual(e._exit_line, (None, 11))
        self.assertTrue(e._drained.is_set())

    def _engine_with(self, tools):
        e = DW.Engine()
        e.session, e.mode, e.state, e.port, e.gen = str(self.main), "engine", "running", 1, 0
        e._pending_expected = True
        e.tools = lambda ttl=30.0: [{"name": t} for t in tools]
        return e

    def test_040_loads_the_pending_copy_so_the_badge_stays_on_and_the_banner_stays_quiet(self):
        self.write(self.pend, 10)
        self.write(self.auto, 10)
        e = self._engine_with(["session_autosave"])
        with mock.patch.object(DW, "ENGINE", e):
            self.assertFalse(DW.autosave_info(str(self.main))["recovery_available"])    # while it starts
            e._check_pending(e._gen)
            self.assertTrue(e._pending_loaded and e.dirty)
            self.assertFalse(DW.autosave_info(str(self.main))["recovery_available"])    # the engine restored it: no second offer

    def test_030_ignores_the_pending_copy_so_the_app_banner_still_works(self):
        self.write(self.pend, 10)
        self.write(self.auto, 10)
        e = self._engine_with(["session_quick_snapshot"])
        with mock.patch.object(DW, "ENGINE", e):
            e._check_pending(e._gen)
            self.assertFalse(e._pending_loaded or e.dirty)
            self.assertTrue(DW.autosave_info(str(self.main))["recovery_available"])

    def test_recover_removes_the_older_pending_copy(self):
        self.write(self.pend, 30)
        self.write(self.auto, 2)
        e = FakeEngine(self.dir, {})
        with mock.patch.object(DW, "ENGINE", e):
            code, res = DW.autosave_handle({"action": "recover", "session": str(self.main)})
        self.assertTrue(res["recovered"])
        self.assertFalse(self.pend.exists())

    def test_the_page_keeps_recovered_work_unsaved(self):
        src = (Path(DW.__file__).parent / "daw" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn("HX.dirty = !!st.dirty; dirtyAt = performance.now(); syncSave();   /* recovered work", src)
        self.assertNotIn("HX.dirty = false; dirtyAt = performance.now(); syncSave();\n          setConn('on', 'Engine');", src)


def run_meter(body):
    """cpu_meter.js against stand-in page elements."""
    pre = r"""
var window = globalThis;
var mk = function () { return { hidden: false, textContent: '', title: '', style: {}, dataset: {}, classList: { toggle: function () {}, add: function () {}, remove: function () {}, contains: function () { return false; } },
  setAttribute: function () {}, addEventListener: function () {} }; };
var els = { '#cpuMeter': mk(), '#cpuBar': mk(), '#cpuPct': mk(), '#cpuDisk': mk(), '#cpuDrops': mk() };
window.HX = { S: {}, $: function (q) { return els[q] || null; }, on: function () {}, mcp: { connected: false }, T: {} };
var document = { readyState: 'complete', addEventListener: function () {} }; window.document = document;
var performance = { now: function () { return 0; } };
var print = function (s) { console.log(s); };
var setInterval = function () { return 0; };
"""
    return run_with(pre, ["cpu_meter.js"], body)


def run_with(pre, files, body):
    from tests import _jscheck
    import subprocess
    cmd = _jscheck.runner()
    if not cmd:
        raise unittest.SkipTest(_jscheck.NO_RUNNER)
    js = Path(DW.__file__).parent / "daw" / "js"
    src = [pre] + [(js / f).read_text(encoding="utf-8") for f in files] + [body]
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write("\n;\n".join(src))
        path = Path(f.name)
    try:
        r = subprocess.run([*cmd, str(path)], capture_output=True, text=True, encoding="utf-8", timeout=20)
        if r.returncode != 0:
            raise AssertionError(f"JS failed ({r.returncode}):\n{r.stdout}\n{r.stderr}")
        return r.stdout
    finally:
        path.unlink(missing_ok=True)


class HealthMeter(unittest.TestCase):
    def test_dsp_load_is_always_a_percent(self):
        out = run_meter(r"""
var r = [];
[0.4, 0.5, 1, 12.5, 100, 250].forEach(function (v) { HX.cpuMeter.ingest({ dsp_load: v, xruns: 0 }, 'x'); r.push(els['#cpuPct'].textContent); });
HX.cpuMeter.ingest({ dspLoad: 0.4 }, 'x'); r.push(els['#cpuPct'].textContent);
print(r.join(','));
""")
        self.assertEqual(out.strip(), "0%,1%,1%,13%,100%,100%,0%")

    def test_no_dropout_counter_in_top_bar(self):
        # the owner removed the dropout counter from the top bar (2026-12-04): not needed
        root = Path(DW.__file__).parent / "daw"
        self.assertNotIn('cpuDrops', (root / "index.html").read_text(encoding="utf-8"))
        self.assertNotIn('cpuDrops', (root / "js" / "cpu_meter.js").read_text(encoding="utf-8"))
        self.assertNotIn('.cpu-drops', (root / "css" / "app.css").read_text(encoding="utf-8"))


class NameErrorsAreShown(unittest.TestCase):
    """Engine 0.4.0 refuses bad session, snapshot and template names with a plain error: the page passes that text on."""
    PRE = r"""
var window = globalThis; window.HX = { S: {}, log: function () {}, markDirty: function () {} };
var location = { protocol: 'http:', port: '1234' }; window.HX_TOKEN = 'tok'; window.HX_VERSION = '1';
var performance = { now: function () { return 0; } };
var print = function (s) { console.log(s); };
var reply;
var fetch = function () { return Promise.resolve({ status: 200, ok: true, text: function () { return Promise.resolve(JSON.stringify(reply)); } }); };
var AbortController = function () { this.signal = {}; this.abort = function () {}; };
"""

    def test_both_kinds_of_engine_error_reach_the_person(self):
        out = run_with(self.PRE, ["mcp.js"], r"""
(async function () {
  var r = [];
  reply = { jsonrpc: '2.0', id: 1, error: { code: -32602, message: 'new_name must not contain / or a backslash' } };
  try { await HX.mcp.call('session_rename', { new_name: 'a/b' }); } catch (e) { r.push(e.message); }
  reply = { jsonrpc: '2.0', id: 2, result: { isError: true, content: [{ type: 'text', text: 'Snapshot name is too long (300 bytes; the limit is 255)' }] } };
  try { await HX.mcp.save('x'.repeat(300)); } catch (e) { r.push(e.message); }
  print(r.join('|'));
})();
""")
        self.assertEqual(out.strip(), "new_name must not contain / or a backslash|Snapshot name is too long (300 bytes; the limit is 255)")

    def test_a_rename_shows_the_new_name_at_once(self):
        out = run_with(self.PRE, ["mcp.js"], r"""
var el = { textContent: 'Demo Song' };
var document = { getElementById: function (id) { return id === 'sessionName' ? el : null; } };
HX.S.session = { name: 'Demo Song' };
(async function () {
  reply = { jsonrpc: '2.0', id: 1, result: { content: [{ type: 'text', text: '{"ok":true}' }] } };
  await HX.mcp.call('session_rename', { newName: 'Mégamix N°7 x y ' });
  print(HX.S.session.name + '|' + el.textContent);
})();
""")
        self.assertEqual(out.strip(), "Mégamix N°7 x y|Mégamix N°7 x y")

    def test_save_as_and_templates_show_the_error_text(self):
        root = Path(DW.__file__).parent / "daw" / "js"
        self.assertIn("HX.toast('Not saved: ' + e.message, 5000)", (root / "app.js").read_text(encoding="utf-8"))
        self.assertIn("'Could not save template: ' + e.message", (root / "batchd.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
