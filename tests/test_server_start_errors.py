"""1221 ratchet: when the HypnoMix folder can't hold its files, the app says so in plain words instead of a traceback."""
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class HomeThatIsAFile(unittest.TestCase):
    def test_a_file_where_the_hypnomix_folder_should_be_gives_a_clear_message(self):
        with tempfile.TemporaryDirectory(prefix="test_server_start_errors_") as td:
            root = Path(td)
            for d in ("home", "app", "tmp", "out", "user"):
                (root / d).mkdir()
            (root / "hm").write_text("not a folder", encoding="utf-8")
            spy = root / "spy"                # every Python this start launches writes a line (its own start is the 1st)
            spy.mkdir()
            (spy / "sitecustomize.py").write_text(
                "import os\nwith open(os.environ['HX_TEST_STARTS'], 'a', encoding='utf-8') as f:\n    f.write(str(os.getpid()) + '\\n')\n",
                encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if not k.startswith(("HYPNOMIX_", "ANTHROPIC", "OPENAI", "GEMINI"))}
            env.update(HOME=str(root / "home"), USERPROFILE=str(root / "home"), HYPNOMIX_HOME=str(root / "hm"),
                       HYPNOMIX_APP_HOME=str(root / "app"), HYPNOMIX_USER_HOME=str(root / "user"),
                       HYPNOMIX_OUT=str(root / "out"), TMPDIR=str(root / "tmp"), TEMP=str(root / "tmp"), TMP=str(root / "tmp"),
                       HYPNOMIX_DAW="0", HYPNOMIX_DISKCARE="off", HYPNOMIX_UPDATE_URL="http://127.0.0.1:9/none",
                       PYTHONIOENCODING="utf-8", NO_PROXY="*", HX_TEST_STARTS=str(root / "starts.log"),
                       PYTHONPATH=os.pathsep.join([str(spy), str(ROOT), os.environ.get("PYTHONPATH", "")]))
            proc = subprocess.run([sys.executable, "-m", "hypnomix.app.server", "--port", str(_free_port()), "--no-open",
                                   "--no-daw", "--home", str(root / "app")], cwd=str(root), env=env, capture_output=True,
                                  text=True, encoding="utf-8", timeout=120)
            time.sleep(1.0)                   # a helper started just before the exit has had time to write its line
            starts = (root / "starts.log").read_text(encoding="utf-8").split()
        out = proc.stdout + proc.stderr
        self.assertEqual(len(starts), 1, f"the failed start launched {len(starts) - 1} more Python process(es), which "
                                         f"keep running in its folder (on Windows that folder then can't be deleted)")
        self.assertNotEqual(proc.returncode, 0, out[-2000:])
        self.assertNotIn("Traceback", out, out[-3000:])
        self.assertIn("HypnoMix can't save its files in", out)
        self.assertIn("not a file", out)


def _load_windows_launcher():
    import importlib.machinery
    import importlib.util
    path = ROOT / "packaging" / "windows" / "launcher.pyw"
    loader = importlib.machinery.SourceFileLoader("win_launcher_start_errors", str(path))
    spec = importlib.util.spec_from_loader("win_launcher_start_errors", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class WindowsLauncherSaysWhy(unittest.TestCase):
    """The Windows "did not start" box only named the log file; the server's own message now shows in it."""

    def setUp(self):
        self.L = _load_windows_launcher()
        self._td = tempfile.TemporaryDirectory(prefix="test_server_start_errors_win_")
        self.log = Path(self._td.name) / "server.log"

    def tearDown(self):
        self._td.cleanup()

    def test_the_servers_own_message_is_shown(self):
        self.log.write_text("HypnoMix can't save its files in C:\\Users\\you\\Música\\.hypnomix (Not a directory).\r\n"
                            "Make sure that is a folder you can write to, not a file (rename or move what is there), "
                            "then open HypnoMix again.\r\n", encoding="utf-8")
        text = self.L.did_not_start_text(self.log)
        self.assertIn("can't save its files in C:\\Users\\you\\Música\\.hypnomix", text)
        self.assertIn("then open HypnoMix again.", text)
        self.assertIn(str(self.log), text)
        self.assertNotIn("\r", text)

    def test_port_in_use_is_shown(self):
        self.log.write_text("port 8791 is in use: is the HypnoMix app already running? (http://127.0.0.1:8791)\n", encoding="utf-8")
        self.assertIn("port 8791 is in use", self.L.did_not_start_text(self.log))

    def test_a_traceback_or_a_missing_log_keeps_the_plain_advice(self):
        self.log.write_text("Traceback (most recent call last):\n  File \"x.py\", line 1\nValueError: boom\n", encoding="utf-8")
        for log in (self.log, self.log.with_name("missing.log")):
            text = self.L.did_not_start_text(log)
            self.assertNotIn("boom", text)
            self.assertIn("What it said is in", text)
            self.assertIn("close it and try again", text)


if __name__ == "__main__":
    unittest.main()
