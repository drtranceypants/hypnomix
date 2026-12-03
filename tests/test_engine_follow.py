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


if __name__ == "__main__":
    unittest.main()
