"""The AI agent folder at the first start, and "Connect my agent" in Setup."""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from hypnomix.app import agent_files as AF, setup as SU

ROOT = Path(__file__).resolve().parents[1]


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.d = self.root / "songs" / "AI agent"
        env = {"HYPNOMIX_HOME": str(self.root / "home"), "HYPNOMIX_APP_HOME": str(self.root / "songs")}
        for p in (mock.patch.dict(os.environ, env), mock.patch.object(SU, "STATE", self.root / "home" / "setup.json"),
                  mock.patch.object(SU, "shim_path", return_value=self.root / "bin" / "hypnomix")):
            p.start()
            self.addCleanup(p.stop)

    def files(self):
        return {p.relative_to(self.d).as_posix() for p in self.d.rglob("*") if p.is_file()}

    def app_update(self, **changed):
        """The same app, a version later: some of its texts are new."""
        real = AF.wanted
        new = {k.replace("__", "."): v for k, v in changed.items()}
        return mock.patch.object(AF, "wanted", lambda c="": {k: v for k, v in dict(real(c), **new).items() if v is not None})


class AtStart(Folder):
    def test_a_fresh_home_gets_every_file_and_no_command(self):
        got = AF.at_start()
        have = self.files()
        self.assertEqual(got, {"written": len(have) - 1, "kept": []})
        for name in ("AGENTS.md", "CLAUDE.md", "GEMINI.md", "GUIDE.md", "README.txt", ".mcp.json", AF.NOTE,
                     ".claude/agents/hypnomix-scanner.md", *(f".claude/skills/{p.parent.name}/SKILL.md" for p in ROOT.glob("skills/*/SKILL.md"))):
            self.assertIn(name, have)
        self.assertFalse((self.root / "bin").exists())                     # the hypnomix command stays behind its button
        self.assertEqual((self.d / "AGENTS.md").read_bytes(), (ROOT / "AGENTS.md").read_bytes())
        for name in ("CLAUDE.md", "GEMINI.md"):
            text = (self.d / name).read_text(encoding="utf-8")
            self.assertIn("Read AGENTS.md first", text)
            self.assertLess(len(text), 2500)
        self.assertEqual(AF.at_start(), {"written": 0, "kept": []})

    def test_no_text_in_the_folder_sends_the_agent_to_a_document_that_is_not_there(self):
        AF.at_start()
        missing = []
        for f in self.d.rglob("*.md"):
            text = f.read_text(encoding="utf-8")
            for named in set(re.findall(r"(?<![\w/])(docs/(?:guides/)?[A-Z0-9][\w-]*\.md)", text)) - {"docs/guides/NN-id.md"}:
                if not (self.d / named).is_file():
                    missing.append((f.relative_to(self.d).as_posix(), named))
        self.assertEqual(missing, [])
        self.assertTrue((self.d / "docs/guides/10-making-new-parts.md").is_file())

    def test_the_registration_starts_this_apps_server(self):
        AF.at_start()
        e = json.loads((self.d / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["hypnomix"]
        self.assertTrue(Path(e["command"]).is_absolute())
        self.assertEqual(e["args"], ["-m", "hypnomix.cli", "mcp"])
        r = subprocess.run([e["command"], *e["args"]], input=b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n', capture_output=True,
                           timeout=60, env=dict(os.environ, **e["env"], PYTHONPATH=str(ROOT)))
        self.assertEqual(json.loads(r.stdout), {"jsonrpc": "2.0", "id": 1, "result": {}})

    def test_after_an_update_a_changed_file_is_kept_and_the_new_one_put_beside_it(self):
        AF.at_start()
        mine = self.d / "AGENTS.md"
        mine.write_text("my own rules\n", encoding="utf-8")
        self.assertEqual(AF.at_start(), {"written": 1, "kept": ["AGENTS.md"]})
        with self.app_update(AGENTS__md=b"version two\n", GUIDE__md=b"guide two\n"):
            self.assertEqual(AF.at_start(), {"written": 2, "kept": ["AGENTS.md"]})
            self.assertEqual(AF.at_start(), {"written": 0, "kept": ["AGENTS.md"]})
            self.assertEqual(mine.read_text(encoding="utf-8"), "my own rules\n")
            self.assertEqual((self.d / "AGENTS.md.new").read_bytes(), b"version two\n")
            self.assertEqual((self.d / "GUIDE.md").read_bytes(), b"guide two\n")
            mine.write_bytes(b"version two\n")                             # taken over by hand
            self.assertEqual(AF.at_start()["kept"], [])
            self.assertFalse((self.d / "AGENTS.md.new").exists())

    def test_what_the_app_no_longer_has_goes_unless_it_was_changed(self):
        with self.app_update(**{"old__md": b"old\n", "gone/x__md": b"x\n", "mine__md": b"m\n"}):
            AF.at_start()
        (self.d / "mine.md").write_bytes(b"mine now\n")
        (self.d / "never ours.txt").write_bytes(b"notes\n")
        AF.at_start()
        have = self.files()
        self.assertNotIn("old.md", have)
        self.assertFalse((self.d / "gone").exists())
        self.assertLessEqual({"mine.md", "never ours.txt"}, have)

    def test_a_folder_from_an_earlier_version_is_brought_up_to_date_and_nothing_is_lost(self):
        self.d.mkdir(parents=True)
        (self.d / "AGENTS.md").write_bytes(b"from 2.2\n")
        AF.at_start()
        self.assertEqual((self.d / "AGENTS.md").read_bytes(), (ROOT / "AGENTS.md").read_bytes())
        self.assertEqual((self.d / "AGENTS.md.old").read_bytes(), b"from 2.2\n")

    def test_a_deleted_folder_stays_deleted_until_the_button(self):
        import shutil
        AF.at_start()
        shutil.rmtree(self.d)
        self.assertIsNone(AF.at_start())
        self.assertFalse(self.d.exists())
        SU.make_cli()
        self.assertTrue((self.d / "AGENTS.md").exists())
        self.assertIn(str(self.root / "bin" / "hypnomix"), (self.d / "CLAUDE.md").read_text(encoding="utf-8"))

    def test_a_folder_that_cannot_be_made_disturbs_nothing(self):
        (self.root / "songs").mkdir()
        self.d.write_text("a file is in the way", encoding="utf-8")
        with mock.patch("sys.stderr"):
            self.assertIsNone(AF.at_start())
        self.assertEqual(self.d.read_text(encoding="utf-8"), "a file is in the way")

    def test_the_app_makes_it_after_the_window_is_up(self):
        src = (ROOT / "hypnomix" / "app" / "server.py").read_text(encoding="utf-8")
        self.assertLess(src.index("open_web(url)).start()"), src.index("threading.Timer(5.0, AF.at_start)"))
        t = time.perf_counter()
        AF.at_start()
        self.assertLess(time.perf_counter() - t, 5)


class TheRealApp(unittest.TestCase):
    def test_a_first_start_leaves_the_folder_and_answers_connect_my_agent(self):
        from tests.test_api_fuzz_and_auth_v170 import AppServer
        app = AppServer()
        self.addCleanup(app.close)
        d = app.root / "app" / "AI agent"
        self.assertFalse(d.exists())                                       # the window comes first
        code, body, _ = app.get("/api/setup/agent", token=True)
        self.assertEqual((code, len(json.loads(body)["programs"])), (200, 6))
        end = time.time() + 60
        while time.time() < end and not (d / AF.NOTE).exists():
            time.sleep(0.2)
        note = json.loads((d / AF.NOTE).read_text(encoding="utf-8"))
        self.assertTrue(all((d / f).exists() for f in note["files"]))
        self.assertGreater(len(note["files"]), 10)
        self.assertFalse((app.home / ".local").exists())


class Connect(Folder):
    def test_each_program_gets_its_own_text(self):
        _, view = SU.handle_get("/api/setup/agent", {})
        by = {p["id"]: p for p in view["programs"]}
        self.assertEqual(list(by), ["claude", "codex", "gemini", "antigravity", "cursor", "other"])
        for p in view["programs"]:
            self.assertTrue(p["where"] and p["text"])
            self.assertIn("hypnomix", p["text"])
        for i in ("cursor", "other"):
            self.assertEqual(json.loads(by[i]["text"])["mcpServers"]["hypnomix"]["args"], ["-m", "hypnomix.cli", "mcp"])

    @unittest.skipIf(sys.platform == "win32", "the quoting of sh")
    def test_a_folder_name_with_a_space_survives_the_shell(self):
        with mock.patch.object(AF, "python", return_value=Path("/Apps/My Mixes $1/python3")), mock.patch.object(AF, "server_env", return_value={}):
            by = {p["id"]: shlex.split(p["text"]) for p in AF.connect_view()["programs"] if p["id"] in ("claude", "codex", "gemini", "antigravity")}
        run = ["/Apps/My Mixes $1/python3", "-m", "hypnomix.cli", "mcp"]
        self.assertEqual(by["claude"], ["claude", "mcp", "add", "--scope", "user", "hypnomix", "--", *run])
        self.assertEqual(by["codex"], ["codex", "mcp", "add", "hypnomix", "--", *run])
        self.assertEqual(by["gemini"], ["gemini", "mcp", "add", "--scope", "user", "hypnomix", run[0], "--", *run[1:]])
        self.assertEqual(by["antigravity"], ["agy", "mcp", "add", "hypnomix", *run])

    def test_the_test_button_asks_the_real_server(self):
        with mock.patch.dict(os.environ, {"PYTHONPATH": str(ROOT)}):
            code, got = SU.handle_post("/api/setup/agent/test", {"command": "/bin/false"})
        self.assertEqual((code, got["ok"], got["tools"]), (200, True, 15), got)
        self.assertIn("Nothing learned yet", got["text"])

    def test_a_server_that_does_not_answer_is_said_plainly(self):
        with mock.patch.object(AF, "server_entry", return_value={"command": sys.executable, "args": ["-c", "pass"]}):
            self.assertIn("did not answer", AF.test_server()["error"])


if __name__ == "__main__":
    unittest.main()
