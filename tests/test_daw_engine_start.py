"""Studio engine start: the no-engine screen and the top button tell the same state, Start waits for an engine that is
already starting, the engine panel dims Start and Connect with no session, and python -m hypnomix works. The page's
app.js cannot run on the stand-in page, so it is held to the source here."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = (ROOT / "hypnomix" / "app" / "daw" / "js" / "app.js").read_text(encoding="utf-8")
DAWPY = (ROOT / "hypnomix" / "app" / "daw.py").read_text(encoding="utf-8")


class EngineStartScreen(unittest.TestCase):
    def test_a_starting_engine_is_not_shown_as_not_running(self):
        i = APP.index("function renderNoEngine")
        body = APP[i:APP.index("HX.enterDemo = ")]
        self.assertLess(body.index("st.state === 'starting'"), body.index("The engine is not running"))
        # a reload with the engine up: the middle says it is connecting, as the top bar does, never "not running"
        self.assertLess(body.index("st.connected && st.state === 'running'"), body.index("The engine is not running"))
        self.assertIn("Connecting to the engine…", body)
        starting = body[body.index("st.state === 'starting'"):body.index("} else if (st.binary && !(st.session")]
        self.assertIn("Starting the engine", starting)
        self.assertIn("btns.replaceChildren(again, demo)", starting)
        self.assertNotIn("Start the engine", starting)

    def test_new_and_open_hold_the_poll_while_they_wait(self):
        go = APP[APP.index("const go = async (isNew)"):APP.index("where.addEventListener('keydown'")]
        self.assertIn("watchEngine.busy = true", go)
        self.assertIn("finally { watchEngine.busy = false", go)
        self.assertLess(go.index("watchEngine.busy = true"), go.index("HX.api.post("))

    def test_start_again_waits_for_a_starting_engine(self):
        sa = APP[APP.index("async function startAgain()"):APP.index("HX.startAgain = startAgain")]
        self.assertIn("st.state === 'starting'", sa)
        self.assertIn("HX.api.get('/api/daw/state')", sa)

    def test_the_engine_panel_dims_start_and_connect_with_no_session(self):
        self.assertIn("st.binary && !(st.session || st.new) && !st.connected", APP)
        self.assertIn("for (const b of [startBtn, go]) if (b) { b.disabled = true;", APP)
        self.assertIn("No session is open yet: type a folder and name above and press New", APP)
        self.assertIn("else if (st.state === 'stopped' && st.error) throw new Error(st.error)", APP)

    def test_the_engine_panel_status_follows_the_connection(self):
        sc = APP[APP.index("function setConn("):APP.index("const tf = HX.$('#tempo')")]
        self.assertIn("pop.stEl.textContent", sc)

    def test_no_file_menu_wording_in_the_web_messages(self):
        for src in (APP, DAWPY):
            self.assertNotIn("File → New Session…, or", src)
            self.assertNotIn("File → New Session… or Open Session…", src)
        self.assertIn("click New session or Open session (or use the Engine panel)", DAWPY)
        self.assertIn("click New session or Open session (or use the Engine panel)", APP)


class ModuleEntry(unittest.TestCase):
    def test_python_m_hypnomix_help_exits_0(self):
        with tempfile.TemporaryDirectory() as t:
            env = dict(os.environ, HOME=t, HYPNOMIX_HOME=t + "/hm", HYPNOMIX_APP_HOME=t + "/app", HYPNOMIX_DISKCARE="off")
            r = subprocess.run([sys.executable, "-m", "hypnomix", "--help"], capture_output=True, text=True, encoding="utf-8", env=env, cwd=ROOT, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
