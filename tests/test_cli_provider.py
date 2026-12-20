"""Unit tests for the local AI CLI subprocess provider (claude / codex / gemini).

Uses lightweight fake shim scripts in a temporary directory on PATH so no real
CLI or network service is ever invoked.
"""

from __future__ import annotations

import os
from pathlib import Path
import stat
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from hypnomix.app import chat as CH
from hypnomix.app import cli_provider as CP
from hypnomix.app import setup as SU


def _make_shim(directory: Path, name: str, body: str) -> Path:
    if sys.platform == "win32":
        py = directory / f"_{name}_shim.py"
        py.write_text(f"{body}\n", encoding="utf-8")
        cmd = directory / f"{name}.cmd"
        cmd.write_text(f'@echo off\r\n"{sys.executable}" "{py}"\r\n', encoding="utf-8")
        return cmd
    p = directory / name
    p.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return p


def _shim_env(bin_dir: Path) -> dict[str, str]:
    env = {"PATH": str(bin_dir)}
    if sys.platform == "win32":
        for k in ("SYSTEMROOT", "COMSPEC", "PATHEXT", "WINDIR"):
            if k in os.environ:
                env[k] = os.environ[k]
    return env


class TestCLIDetection(unittest.TestCase):
    def test_detect_found_and_missing(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            home_dir = Path(td) / "home"
            home_dir.mkdir()
            claude_path = _make_shim(bin_dir, "claude", "print('ok')")

            env = _shim_env(bin_dir)
            with mock.patch.object(CP, "_extra_bin_dirs", return_value=[]):
                clis = {c["id"]: c for c in CP.detect_clis(env=env, home=home_dir, platform=sys.platform)}
            self.assertTrue(clis["claude"]["available"])
            self.assertEqual(Path(clis["claude"]["path"]).resolve(), claude_path.resolve())
            self.assertFalse(clis["codex"]["available"])
            self.assertEqual(clis["codex"]["path"], "")
            self.assertFalse(clis["gemini"]["available"])

    def test_detect_windows_cmd_resolution(self):
        with tempfile.TemporaryDirectory() as td:
            npm_dir = Path(td) / "AppData" / "Roaming" / "npm"
            npm_dir.mkdir(parents=True)
            codex_cmd = npm_dir / "codex.cmd"
            codex_cmd.write_text("@echo off\r\necho ok\r\n", encoding="utf-8")
            gemini_exe = npm_dir / "gemini.exe"
            gemini_exe.write_text("stub", encoding="utf-8")

            env = {"PATH": str(npm_dir), "PATHEXT": ".COM;.EXE;.BAT;.CMD"}
            home_dir = Path(td) / "home"
            home_dir.mkdir()

            clis = {c["id"]: c for c in CP.detect_clis(env=env, home=home_dir, platform="win32")}
            self.assertTrue(clis["codex"]["available"])
            self.assertEqual(Path(clis["codex"]["path"]).name, "codex.cmd")
            self.assertTrue(clis["gemini"]["available"])
            self.assertEqual(Path(clis["gemini"]["path"]).name, "gemini.exe")
            self.assertFalse(clis["claude"]["available"])

    def test_detect_nvm_node_bin_picks_newest(self):
        if sys.platform == "win32":
            return
        with tempfile.TemporaryDirectory() as td:
            home_dir = Path(td) / "home"
            old_bin = home_dir / ".nvm" / "versions" / "node" / "v18.20.0" / "bin"
            new_bin = home_dir / ".nvm" / "versions" / "node" / "v22.11.0" / "bin"
            old_bin.mkdir(parents=True)
            new_bin.mkdir(parents=True)
            _make_shim(old_bin, "codex", "print('old')")
            newest = _make_shim(new_bin, "codex", "print('new')")

            resolved = CP.resolve_cli("codex", env={"PATH": "/usr/bin:/bin"}, home=home_dir, platform="darwin")
            self.assertEqual(Path(resolved).resolve(), newest.resolve())
            child = CP._child_env(resolved, env={"PATH": "/usr/bin:/bin"}, home=home_dir, platform="darwin")
            self.assertIn(str(new_bin), child["PATH"].split(os.pathsep))

    def test_detect_cli_under_current_fnm_and_custom_nvm_dir(self):
        # 2.1.2 ratchet: only the old ~/.fnm and ~/.nvm were searched
        if sys.platform == "win32":
            self.skipTest("POSIX shims")
        cases = [
            ("darwin", {}, Path("Library/Application Support/fnm/aliases/default/bin")),
            ("linux", {}, Path(".local/share/fnm/aliases/default/bin")),
            ("linux", {"FNM_DIR": "{root}/myfnm"}, Path("../myfnm/aliases/default/bin")),
            ("darwin", {"NVM_DIR": "{root}/home/.config/nvm"}, Path(".config/nvm/versions/node/v22.1.0/bin")),
            ("linux", {"MISE_DATA_DIR": "{root}/mise"}, Path("../mise/shims")),
        ]
        for plat, extra, rel in cases:
            with self.subTest(plat=plat, extra=extra), tempfile.TemporaryDirectory() as td:
                home_dir = Path(td) / "home"
                env = {"PATH": "/usr/bin:/bin", **{k: v.format(root=td) for k, v in extra.items()}}
                bin_dir = (home_dir / rel).resolve()
                bin_dir.mkdir(parents=True)
                shim = _make_shim(bin_dir, "codex", "print('ok')")
                resolved = CP.resolve_cli("codex", env=env, home=home_dir, platform=plat)
                self.assertIsNotNone(resolved)
                self.assertEqual(Path(resolved).resolve(), shim.resolve())

    def test_windows_fnm_default_is_searched(self):
        dirs = CP._extra_bin_dirs(home=Path("C:/Users/me"), env={"APPDATA": "C:/Users/me/AppData/Roaming"},
                                  platform="win32")
        self.assertIn(Path("C:/Users/me/AppData/Roaming/fnm/aliases/default"), dirs)

    def test_build_argv_uses_explicit_list(self):
        self.assertEqual(
            CP.build_argv("claude", "/bin/claude", "hello", "sys"),
            ["/bin/claude", "-p", "--tools", "", "--strict-mcp-config", "--system-prompt", "sys", "--", "hello"],
        )
        self.assertEqual(
            CP.build_argv("codex", "/bin/codex", "hello", "sys"),
            [
                "/bin/codex",
                "exec",
                "--skip-git-repo-check",
                "-c",
                f"developer_instructions={CP._CODEX_TOOL_INSTRUCTIONS}",
                "--",
                "sys\n\nhello",
            ],
        )
        self.assertEqual(
            CP.build_argv("codex", "/bin/codex", "hello", ""),
            ["/bin/codex", "exec", "--skip-git-repo-check", "--", "hello"],
        )
        self.assertEqual(
            CP.build_argv("gemini", "/bin/gemini", "hello", ""),
            ["/bin/gemini", "--prompt=hello"],
        )
        self.assertEqual(
            CP.build_argv("agy", "/bin/agy", "hello", "sys"),
            ["/bin/agy", "--disable-slash-commands", "--output-format", "text", "-p", "sys\n\nhello"],
        )
        # a message that starts with "-" can't be read as an option by agy or opencode (no "--" support to rely on)
        self.assertEqual(CP.build_argv("opencode", "/bin/opencode", "--help me", ""), ["/bin/opencode", "run", " --help me"])
        self.assertEqual(CP.build_argv("agy", "/bin/agy", "-v louder", "")[-1], " -v louder")
        self.assertEqual(CP.build_argv("opencode", "/bin/opencode", "hello", ""), ["/bin/opencode", "run", "hello"])


class TestCLISubprocess(unittest.TestCase):
    def test_streaming_and_success(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            home_dir = Path(td) / "home"
            home_dir.mkdir()
            _make_shim(
                bin_dir,
                "claude",
                "import sys, time\n"
                "print('part one', flush=True)\n"
                "time.sleep(0.05)\n"
                "print('part two', flush=True)\n",
            )
            chunks: list[str] = []
            out = CP.run_cli(
                "claude",
                "hello",
                on_chunk=chunks.append,
                env=_shim_env(bin_dir),
                home=home_dir,
                platform=sys.platform,
                timeout=5.0,
            )
            self.assertEqual(out, "part one\npart two\n")
            self.assertEqual(chunks, ["part one\n", "part two\n"])

    def test_cancellation(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            home_dir = Path(td) / "home"
            home_dir.mkdir()
            _make_shim(
                bin_dir,
                "codex",
                "import time\n"
                "print('starting', flush=True)\n"
                "time.sleep(10)\n",
            )
            stop_flag = False

            def trigger_stop():
                nonlocal stop_flag
                time.sleep(0.15)
                stop_flag = True

            t = threading.Thread(target=trigger_stop, daemon=True)
            t.start()
            t0 = time.monotonic()
            with self.assertRaises(CP.CLICancelledError):
                CP.run_cli(
                    "codex",
                    "long task",
                    should_stop=lambda: stop_flag,
                    env=_shim_env(bin_dir),
                    home=home_dir,
                    platform=sys.platform,
                    timeout=10.0,
                )
            self.assertLess(time.monotonic() - t0, 3.0)

    def test_timeout(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            home_dir = Path(td) / "home"
            home_dir.mkdir()
            _make_shim(
                bin_dir,
                "gemini",
                "import time\ntime.sleep(5)\n",
            )
            t0 = time.monotonic()
            with self.assertRaises(CP.CLITimeoutError):
                CP.run_cli(
                    "gemini",
                    "hang",
                    env=_shim_env(bin_dir),
                    home=home_dir,
                    platform=sys.platform,
                    timeout=0.25,
                )
            self.assertLess(time.monotonic() - t0, 3.0)

    def test_auth_failure_one_sentence_message(self):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            home_dir = Path(td) / "home"
            home_dir.mkdir()
            _make_shim(
                bin_dir,
                "codex",
                "import sys\nsys.stderr.write('Error: 401 Unauthorized - not logged in\\n')\nsys.exit(1)\n",
            )
            with self.assertRaises(CP.CLIAuthError) as ctx:
                CP.run_cli(
                    "codex",
                    "hi",
                    env=_shim_env(bin_dir),
                    home=home_dir,
                    platform=sys.platform,
                    timeout=5.0,
                )
            self.assertEqual(
                str(ctx.exception),
                "OpenAI Codex CLI is not signed in. Open a terminal, run 'codex login' to sign in once, then try again.",
            )


class TestChatAndSetupIntegration(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.bin_dir = Path(self._tmp.name) / "bin"
        self.bin_dir.mkdir()
        self.orig_conf = CH.CONF
        CH.CONF = Path(self._tmp.name) / "ai.json"
        self.addCleanup(setattr, CH, "CONF", self.orig_conf)
        CH.reset()

    def _wait_idle(self, timeout=5.0):
        deadline = time.monotonic() + timeout
        while CH.CHAT["busy"] and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertFalse(CH.CHAT["busy"], "assistant did not become idle in time")

    def test_state_and_setup_expose_clis(self):
        _make_shim(self.bin_dir, "claude", "print('hello')")
        with mock.patch.dict(os.environ, {"PATH": str(self.bin_dir)}):
            st = CH.state(0)
            self.assertIn("clis", st)
            self.assertIn("clis", st["settings"])
            by_id = {c["id"]: c for c in st["clis"]}
            self.assertTrue(by_id["claude"]["available"])

            sv = SU.state_view()
            self.assertIn("clis", sv)
            code, res = SU.connect({"provider": "cli", "model": "claude"})
            self.assertEqual(code, 200)
            self.assertTrue(res["ok"])
            self.assertEqual(res["model"], "claude")

    def test_mutating_tool_still_requires_user_approval(self):
        # First call proposes a mutating run_hypnomix fix; second call acknowledges cancellation.
        state_file = Path(self._tmp.name) / "step.txt"
        _make_shim(
            self.bin_dir,
            "claude",
            f"from pathlib import Path\n"
            f"sf = Path({str(state_file)!r})\n"
            f"if not sf.exists():\n"
            f"    sf.write_text('1')\n"
            f"    print('I will propose a fix.')\n"
            f"    print('```hypnomix_tool')\n"
            f"    print('{{\"name\": \"run_hypnomix\", \"arguments\": {{\"command\": \"fix\", \"args\": [\"--apply\"]}}}}')\n"
            f"    print('```')\n"
            f"else:\n"
            f"    print('Understood, nothing was changed.')\n",
        )
        with mock.patch.dict(os.environ, {"PATH": str(self.bin_dir)}):
            CH.update_settings({"provider": "cli", "model": "claude"})
            CH.send("apply fixes please")

            # Wait for the approval card to appear
            deadline = time.monotonic() + 5.0
            while not CH.CHAT.get("pending") and time.monotonic() < deadline:
                time.sleep(0.02)
            pend = CH.CHAT.get("pending")
            self.assertIsNotNone(pend, "mutating tool call must wait for user approval")
            self.assertEqual(pend["command"], "fix")

            # Decline it
            CH.answer(pend["id"], False)
            self._wait_idle()

            texts = [it.get("text", "") for it in CH.CHAT["items"] if it.get("kind") == "assistant"]
            self.assertTrue(any("nothing was changed" in t.lower() for t in texts))


if __name__ == "__main__":
    unittest.main()
