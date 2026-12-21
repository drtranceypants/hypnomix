"""1221 ratchet: when the HypnoMix folder can't hold its files, the app says so in plain words instead of a traceback."""
import os
import socket
import subprocess
import sys
import tempfile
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
            env = {k: v for k, v in os.environ.items() if not k.startswith(("HYPNOMIX_", "ANTHROPIC", "OPENAI", "GEMINI"))}
            env.update(HOME=str(root / "home"), USERPROFILE=str(root / "home"), HYPNOMIX_HOME=str(root / "hm"),
                       HYPNOMIX_APP_HOME=str(root / "app"), HYPNOMIX_USER_HOME=str(root / "user"),
                       HYPNOMIX_OUT=str(root / "out"), TMPDIR=str(root / "tmp"), TEMP=str(root / "tmp"), TMP=str(root / "tmp"),
                       HYPNOMIX_DAW="0", HYPNOMIX_DISKCARE="off", HYPNOMIX_UPDATE_URL="http://127.0.0.1:9/none",
                       PYTHONIOENCODING="utf-8", NO_PROXY="*", PYTHONPATH=str(ROOT) + os.pathsep + os.environ.get("PYTHONPATH", ""))
            proc = subprocess.run([sys.executable, "-m", "hypnomix.app.server", "--port", str(_free_port()), "--no-open",
                                   "--no-daw", "--home", str(root / "app")], cwd=str(root), env=env, capture_output=True,
                                  text=True, encoding="utf-8", timeout=120)
        out = proc.stdout + proc.stderr
        self.assertNotEqual(proc.returncode, 0, out[-2000:])
        self.assertNotIn("Traceback", out, out[-3000:])
        self.assertIn("HypnoMix can't save its files in", out)
        self.assertIn("not a file", out)


if __name__ == "__main__":
    unittest.main()
