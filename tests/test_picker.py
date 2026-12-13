"""Tests for hypnomix.app.picker: macOS osascript, Windows PowerShell dialogs, Linux fallback, and safe argument passing."""
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import tests._isolate  # noqa: F401
from hypnomix.app import picker as P


ROOT = Path(__file__).resolve().parents[1]


class TestPickerMacOS(unittest.TestCase):
    def _run(self, fn, *args, rc=0, stdout="", stderr="", **kwargs):
        calls = []

        def fake(cmd, **kw):
            calls.append((cmd, kw))
            return subprocess.CompletedProcess(cmd, rc, stdout, stderr)

        with mock.patch.object(P.sys, "platform", "darwin"), mock.patch.object(P.subprocess, "run", side_effect=fake):
            res = fn(*args, **kwargs)
        return res, calls[-1]

    def test_open_file_passes_prompt_dir_and_types_as_argv_never_in_script(self):
        tricky_prompt = 'Choose "Demo\'s" song — Café'
        tricky_dir = "/tmp/My 'Songs' \"2026\"/Café 日本語/" + ("a" * 260)
        res, (cmd, kw) = self._run(
            P.open_file,
            tricky_prompt,
            filetypes=[("Projects", ("als", ".rpp", "*.ardour"))],
            initial_dir=tricky_dir,
            stdout="/tmp/Café — Demo's Mix.rpp\n",
        )
        self.assertEqual(res, "/tmp/Café — Demo's Mix.rpp")
        self.assertEqual(cmd[:2], ["osascript", "-e"])
        self.assertEqual(cmd[3], "--")
        self.assertNotIn(tricky_prompt, cmd[2])
        self.assertNotIn(tricky_dir, cmd[2])
        self.assertEqual(cmd[4], tricky_prompt)
        self.assertEqual(cmd[5], tricky_dir)
        self.assertEqual(cmd[6:], ["als", "rpp", "ardour"])
        self.assertEqual(kw["encoding"], "utf-8")

    def test_open_folder_and_save_file_on_macos(self):
        res, (cmd, _) = self._run(P.open_folder, "Pick folder", initial_dir="/tmp/Stems", stdout="/tmp/Stems/Lead\n")
        self.assertEqual(res, "/tmp/Stems/Lead")
        self.assertIn("choose folder", cmd[2])
        self.assertEqual(cmd[4:], ["Pick folder", "/tmp/Stems"])

        res2, (cmd2, _) = self._run(
            P.save_file,
            "Save mix",
            default_name="Demo 'final' — Café.wav",
            initial_dir="/tmp/Out",
            stdout="/tmp/Out/Demo 'final' — Café.wav\n",
        )
        self.assertEqual(res2, "/tmp/Out/Demo 'final' — Café.wav")
        self.assertIn("choose file name", cmd2[2])
        self.assertNotIn("Demo 'final'", cmd2[2])
        self.assertEqual(cmd2[4:], ["Save mix", "Demo 'final' — Café.wav", "/tmp/Out"])

    def test_macos_cancel_returns_none_and_error_raises(self):
        res, _ = self._run(P.open_file, "Pick", rc=1, stderr="execution error: User canceled. (-128)")
        self.assertIsNone(res)
        with self.assertRaises(P.PickUnavailable):
            self._run(P.open_file, "Pick", rc=1, stderr="execution error: no GUI (-1713)")

    def test_open_file_allow_directories_uses_nsopenpanel_for_packages_and_projects(self):
        res, (cmd, _) = self._run(
            P.open_file,
            "Import DAW Project",
            filetypes=[("DAW projects", ("als", "band", "logicx"))],
            initial_dir="/Users/test/Music",
            allow_directories=True,
            stdout="/Users/test/Music/GarageBand/MySong.band\n",
        )
        self.assertEqual(res, "/Users/test/Music/GarageBand/MySong.band")
        self.assertIn("NSOpenPanel", cmd[2])
        self.assertIn("setCanChooseFiles:true", cmd[2])
        self.assertIn("setCanChooseDirectories:true", cmd[2])
        self.assertIn("setTreatsFilePackagesAsDirectories:false", cmd[2])
        self.assertEqual(cmd[4:], ["Import DAW Project", "/Users/test/Music"])


class TestPickerWindows(unittest.TestCase):
    def _run(self, fn, *args, rc=0, stdout="", stderr="", **kwargs):
        calls = []

        def fake(cmd, **kw):
            calls.append((cmd, kw))
            return subprocess.CompletedProcess(cmd, rc, stdout, stderr)

        with (
            mock.patch.object(P.sys, "platform", "win32"),
            mock.patch.object(P, "_powershell_exe", return_value="powershell.exe"),
            mock.patch.object(P.subprocess, "run", side_effect=fake),
        ):
            res = fn(*args, **kwargs)
        return res, calls[-1]

    def test_open_file_uses_hidden_sta_powershell_and_env_args(self):
        tricky_prompt = 'Choose "Demo\'s" $song `Café`'
        tricky_dir = r"C:\Music\Demo\My 'Songs'\Café 日本語\\" + ("x" * 260)
        expected = r"C:\Music\Demo\My 'Songs'\Café 日本語\Demo (mix).wav"
        res, (cmd, kw) = self._run(
            P.open_file,
            tricky_prompt,
            filetypes=[("Audio", ("wav", "flac"))],
            initial_dir=tricky_dir,
            stdout=expected,
        )
        self.assertEqual(res, expected)
        self.assertEqual(cmd[0], "powershell.exe")
        for flag in ("-NoProfile", "-NonInteractive", "-STA", "-WindowStyle", "Hidden", "-Command"):
            self.assertIn(flag, cmd)
        script = cmd[-1]
        self.assertIn("OpenFileDialog", script)
        self.assertIn("UTF8Encoding", script)
        # Nothing from prompt, dir or filter is ever pasted into the PowerShell command string
        self.assertNotIn(tricky_prompt, script)
        self.assertNotIn(tricky_dir, script)
        self.assertEqual(kw["env"]["HYPNOMIX_PICK_PROMPT"], tricky_prompt)
        self.assertEqual(kw["env"]["HYPNOMIX_PICK_DIR"], tricky_dir)
        self.assertEqual(kw["env"]["HYPNOMIX_PICK_FILTER"], "Audio|*.wav;*.flac|All files (*.*)|*.*")
        self.assertEqual(kw["encoding"], "utf-8")

    def test_open_folder_and_save_file_on_windows(self):
        res, (cmd, kw) = self._run(
            P.open_folder,
            "Choose stems",
            initial_dir=r"C:\Music\Stems",
            stdout=r"C:\Music\Stems\Drums",
        )
        self.assertEqual(res, r"C:\Music\Stems\Drums")
        self.assertIn("FolderBrowserDialog", cmd[-1])
        self.assertEqual(kw["env"]["HYPNOMIX_PICK_DIR"], r"C:\Music\Stems")

        res2, (cmd2, kw2) = self._run(
            P.save_file,
            "Save report",
            default_name="Demo — Café.wav",
            filetypes=[("WAV", ("wav",))],
            initial_dir=r"C:\Music\Out",
            stdout=r"C:\Music\Out\Demo — Café.wav",
        )
        self.assertEqual(res2, r"C:\Music\Out\Demo — Café.wav")
        self.assertIn("SaveFileDialog", cmd2[-1])
        self.assertNotIn("Demo — Café.wav", cmd2[-1])
        self.assertEqual(kw2["env"]["HYPNOMIX_PICK_NAME"], "Demo — Café.wav")
        self.assertEqual(kw2["env"]["HYPNOMIX_PICK_FILTER"], "WAV|*.wav|All files (*.*)|*.*")

    def test_windows_cancel_returns_none_and_missing_powershell_raises(self):
        res, _ = self._run(P.open_file, "Pick", rc=0, stdout="")
        self.assertIsNone(res)
        with (
            mock.patch.object(P.sys, "platform", "win32"),
            mock.patch.object(P, "_powershell_exe", return_value=None),
        ):
            with self.assertRaises(P.PickUnavailable):
                P.open_file("Pick")


class TestPickerRoutingAndAvailability(unittest.TestCase):
    def test_no_other_module_calls_osascript_choose_file_or_folder(self):
        picker_path = (ROOT / "hypnomix" / "app" / "picker.py").resolve()
        offenders = []
        for py in (ROOT / "hypnomix").rglob("*.py"):
            if py.resolve() == picker_path:
                continue
            text = py.read_text(encoding="utf-8", errors="replace")
            if "choose file" in text or "choose folder" in text:
                offenders.append(str(py.relative_to(ROOT)))
        self.assertEqual(offenders, [], f"picker calls must go through hypnomix.app.picker, found: {offenders}")

    def test_available_checks_platform_backend(self):
        with mock.patch.object(P.sys, "platform", "darwin"):
            self.assertTrue(P.available())
        with mock.patch.object(P.sys, "platform", "win32"), mock.patch.object(P, "_powershell_exe", return_value="powershell.exe"):
            self.assertTrue(P.available())
        with mock.patch.object(P.sys, "platform", "win32"), mock.patch.object(P, "_powershell_exe", return_value=None):
            self.assertFalse(P.available())

    @unittest.skip("requires an interactive desktop dialog")
    def test_real_system_dialog_interactive(self):
        P.open_file("Choose a file")


if __name__ == "__main__":
    unittest.main()
