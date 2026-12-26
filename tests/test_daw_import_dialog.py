"""The Studio page's Import audio dialog and what an import does to the app: a Choose files button, MIDI turned away in
plain words, the box kept on screen, no engine calls while an import runs, undo taking back the tracks it made, and
the app answering 'busy importing' (and expanding ~) for the engine's one service thread.

The page scripts that can run (regions.js on the stand-in page of test_daw_keys) are RUN; the dialog's own wiring is
held to the source."""
import json
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw as DW
from tests import _pagejs
from tests.test_daw_keys import FAKE_DOM, TRACKS, run_js  # noqa: F401

DAW = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw"


def read(rel):
    return (DAW / rel).read_text(encoding="utf-8")


def call(name, **args):
    return json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}).encode()


class ImportDialogSource(unittest.TestCase):
    def test_choose_files_button_runs_the_upload_then_import_path(self):
        a = read("js/arrange.js")
        self.assertIn("accept: 'audio/*,.wav,.wave,.aif,.aiff,.flac,.mp3,.m4a,.m4b,.aac,.ogg,.opus,.wma,.caf,.mp4,.webm'", a)
        self.assertIn("multiple: true", a)
        self.assertIn("'Choose files…'", a)
        self.assertIn("pick.addEventListener('change'", a)
        self.assertIn("importFiles(list, { trackId: where.value === 'onto' && onto ? onto.id : null", a)
        self.assertIn("importPop.addEventListener('drop'", a)             # the box takes drops too
        self.assertIn("(select an audio track to import onto it)", a)
        self.assertIn("HX.uploadForImport(f,", a[a.index("async function importFiles"):])     # the drop uses the same function

    def test_the_box_stays_on_screen_and_focus_does_not_scroll(self):
        a = read("js/arrange.js")
        self.assertIn("right: Math.max(8, innerWidth - r.right) + 'px'", a)
        self.assertIn("choose.focus({ preventScroll: true })", a)          # choosing files is the first way in
        self.assertIn("ta.focus({ preventScroll: true })", a)              # pasting paths the second, folded away
        self.assertIn("'Paste file paths instead'", a)

    def test_midi_is_refused_before_a_call_and_errors_are_readable(self):
        a = read("js/arrange.js")
        self.assertIn("const mid = paths.find((p) => HX.isMidiFile(p));", a)
        self.assertIn("HX.cleanEngineError(res.failed[0].error || res.failed[0].reason", a)
        self.assertNotIn("JSON.stringify(res.failed[0]) : ''", a)
        self.assertIn("overflow-wrap: anywhere", [l for l in read("css/app.css").splitlines() if l.startswith(".connect-pop .err")][0])

    def test_the_two_import_buttons_say_what_they_import(self):
        self.assertIn("'Import audio…'", read("js/arrange.js"))
        self.assertIn("btn('Import project…'", read("js/app.js"))

    def test_nothing_else_is_sent_while_an_import_runs(self):
        m = read("js/mcp.js")
        self.assertIn("mcp._importing && method === 'tools/call' && params && params.name !== 'session_import_audio'", m)
        self.assertIn("M._importing = (M._importing || 0) + 1;", read("js/regions.js"))
        self.assertIn("HX.mcp._importing", read("js/live.js"))              # the meter poll waiting is not "the engine is lost"


class ImportHelpersRun(unittest.TestCase):
    def test_midi_names_and_error_codes(self):
        r = run_js(self, TRACKS + r"""
print(JSON.stringify({ a: HX.isMidiFile('/x/Keys.MID'), b: HX.isMidiFile('/x/a.midi'), c: HX.isMidiFile('/x/a.smf'), d: HX.isMidiFile('/x/a.wav'),
  msg: HX.midiRefusal('/x/Keys.mid'), err: HX.cleanEngineError('MIDI files are not handled (-32602)'), plain: HX.cleanEngineError('no engine') }));
""", ["store.js", "regions.js"])
        self.assertEqual((r["a"], r["b"], r["c"], r["d"]), (True, True, True, False))
        self.assertEqual(r["msg"], "MIDI files can’t be imported here yet (audio only): Keys.mid")
        self.assertEqual((r["err"], r["plain"]), ("MIDI files are not handled", "no engine"))

    def test_undo_removes_the_empty_tracks_an_import_made(self):
        r = run_js(self, TRACKS + r"""
HX.mcp.connected = true; HX.editBlocked = function () { return null; }; HX.arrange = { dirty: false };
HX.S.session.tempo = 120; HX.S.session.sampleRate = 48000;
var calls = [], made = false;
HX.loadFromEngine = function () {
  HX.S.session.tracks = HX.S.session.tracks.filter(function (t) { return t.id !== 'n1' || made; });
  if (made && !HX.track('n1')) HX.S.session.tracks.push({ id: 'n1', name: 'Lead', kind: 'audio', real: true, clips: [], devices: [], sends: [] });
  return Promise.resolve();
};
HX.mcp.call = function (name, args) {
  calls.push(name);
  if (name === 'session_import_audio') { made = true; return Promise.resolve({ imported: ['/x/Lead.wav'] }); }
  if (name === 'session_undo') return Promise.resolve({ undoDepthBefore: 1, undoDepthAfter: 0, nextRedo: 'insert file' });
  if (name === 'track_remove') { made = false; return Promise.resolve({}); }
  return Promise.resolve({});
};
HX.importAudio(['/x/Lead.wav'], { trackId: null, beat: 0 }).then(function () {
  var e = HX.S.history[0];
  return HX.engineUndo(e, 'undo').then(function (ok) { print(JSON.stringify({ ok: ok, ids: e.ops[0].after.trackIds, calls: calls, gone: !HX.track('n1') })); });
});
""", ["store.js", "regions.js"])
        self.assertTrue(r["ok"])
        self.assertEqual(r["ids"], ["n1"])
        self.assertIn("track_remove", r["calls"])
        self.assertTrue(r["gone"])

    def test_other_calls_are_not_sent_while_an_import_is_in_flight(self):
        a = read("js/mcp.js")
        self.assertEqual(a.count("throw new Error(IMPORTING)"), 2)

    def test_waiting_for_an_import_is_said_plainly_and_is_not_logged_as_a_fault(self):
        r = _pagejs.run(self, """
P.load(['util.js']);
global.location = { protocol: 'http:', port: '8765', hash: '', search: '' };
global.document = { querySelector: () => null, addEventListener() {} };
P.load(['mcp.js']);
run(async () => {
  const logged = []; HX.log = (kind, text) => logged.push([kind, text]);
  const say = async () => { try { await HX.mcp.call('track_rename', { id: '1', newName: 'x' }); return ''; } catch (e) { return e.message; } };
  HX.mcp._importing = 1; const own = await say();
  HX.mcp._importing = 0;
  const reply = (error) => { global.fetch = async () => ({ ok: false, status: 503, text: async () => JSON.stringify({ jsonrpc: '2.0', id: 1, error }) }); };
  reply({ code: -32000, message: 'busy importing; try again' }); const app = await say();
  reply({ code: -32602, message: 'no such track' }); const fault = await say();
  out({ own, app, fault, kinds: logged.map((l) => l[0]) });
});
""")
        self.assertEqual(r["own"], "your audio is still being added to the song. Try again in a moment")
        self.assertEqual(r["app"], r["own"])
        self.assertEqual(r["fault"], "no such track")
        self.assertEqual(r["kinds"], ["mcp", "mcp", "err"])


class AppBusyImporting(unittest.TestCase):
    def engine(self):
        e = DW.Engine(attach_url="http://127.0.0.1:9/mcp")
        e.mode, e.state = "attached", "attached"
        return e

    def test_another_call_gets_503_at_once_and_attached_mode_is_kept(self):
        e = self.engine()
        started, release = __import__("threading").Event(), __import__("threading").Event()

        def slow(url, payload, timeout=8.0):
            if DW._calls_tool(payload, "session_import_audio"):
                started.set()
                release.wait(5)
                raise TimeoutError("slow")
            return 200, b'{"jsonrpc":"2.0","id":1,"result":{}}'

        with mock.patch.object(DW, "post_json", side_effect=slow):
            t = __import__("threading").Thread(target=lambda: e.rpc(call("session_import_audio", paths=["/x/a.wav"])))
            t.start()
            self.assertTrue(started.wait(5))
            code, raw = e.rpc(call("tracks_list"))
            self.assertEqual(code, 503)
            self.assertIn("busy importing; try again", raw.decode())
            release.set()
            t.join(5)
        self.assertEqual(e.mode, "attached")                  # the slow import did not reset it
        self.assertEqual(e._imports, 0)
        with mock.patch.object(DW, "post_json", return_value=(200, b"{}")):
            self.assertEqual(e.rpc(call("tracks_list"))[0], 200)       # and calls go through again

    def test_a_leading_tilde_in_an_import_path_means_home(self):
        e = self.engine()
        seen = []
        with mock.patch.object(DW, "post_json", side_effect=lambda u, p, t=8.0: (seen.append(p), (200, b"{}"))[1]):
            e.rpc(call("session_import_audio", paths=["~/Music/a.wav", "/x/b.wav"]))
        paths = json.loads(seen[0])["params"]["arguments"]["paths"]
        self.assertEqual(paths, [str(Path("~/Music/a.wav").expanduser()), "/x/b.wav"])


if __name__ == "__main__":
    unittest.main()
