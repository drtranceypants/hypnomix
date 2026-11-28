"""Every hypnomix CLI command with bad inputs: --help works, bad flags/files/paths exit non-zero
with no Python traceback, and nothing is written outside the isolated temp folder.

Never runs install, device, aligndevice, live, reaper, app, watch, soundcheck, engine, store,
doctor, report, or plugins for real (only --help and bad-flag argument errors).
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from hypnomix import cli as CLI
from tests.test_one_sentence_errors import BAD_TOKENS, env_for, run_cli

SAFE_HELP_AND_FLAG_ONLY = {
    "install", "device", "aligndevice", "live", "reaper", "app", "watch",
    "soundcheck", "engine", "store", "doctor", "report", "plugins", "prefs",
    "demo", "taste", "profile",
}

# Commands known to accept a file/path as first positional argument
SAMPLE_FILE_COMMANDS = [
    "measure", "qc", "key", "clicks", "spectrogram", "master", "cleanup",
    "dehiss", "deess", "breaths", "tune", "scan", "check", "refs", "handoff",
    "edges", "distortion", "sidechain", "duck", "tidy", "order", "timing",
    "tempomap", "loops", "tighten", "breathe", "variations", "colour",
]


def _has_traceback(out, err):
    combined = (out or "") + "\n" + (err or "")
    for tok in BAD_TOKENS:
        if tok in combined:
            return tok
    return None


class TestCliBadInput(unittest.TestCase):
    def test_every_command_help_and_unknown_flag(self):
        with tempfile.TemporaryDirectory() as td:
            failures = []
            for name in sorted(CLI.COMMANDS):
                rc, out, err = run_cli(td, name, "--help")
                if rc != 0:
                    failures.append(f"{name} --help exited {rc}: {err[:120]}")
                tok = _has_traceback(out, err)
                if tok:
                    failures.append(f"{name} --help leaked {tok}")

                rc2, out2, err2 = run_cli(td, name, "--hx-no-such-flag-999")
                if rc2 == 0:
                    failures.append(f"{name} --hx-no-such-flag-999 exited 0")
                tok2 = _has_traceback(out2, err2)
                if tok2:
                    failures.append(f"{name} --hx-no-such-flag-999 leaked {tok2}")
            self.assertEqual(failures, [], "\n".join(failures))

    def test_bad_file_inputs_no_tracebacks(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            fixtures = base / "fixtures"
            fixtures.mkdir()
            folder = fixtures / "a_folder"
            folder.mkdir()
            empty = fixtures / "empty.wav"
            empty.write_bytes(b"")
            fake_wav = fixtures / "fake.wav"
            fake_wav.write_text("not a wav file\n", encoding="utf-8")
            fake_als = fixtures / "fake.als"
            fake_als.write_text("not an als file\n", encoding="utf-8")
            fake_rpp = fixtures / "fake.rpp"
            fake_rpp.write_text("not an rpp file\n", encoding="utf-8")
            fake_ard = fixtures / "fake.ardour"
            fake_ard.write_text("not an ardour file\n", encoding="utf-8")
            uni_dir = fixtures / "spacé 🎵"
            uni_dir.mkdir()
            missing_uni = uni_dir / "missing.wav"

            bad_inputs = [
                ("missing", str(fixtures / "does-not-exist.wav")),
                ("folder", str(folder)),
                ("empty", str(empty)),
                ("fake_wav", str(fake_wav)),
                ("fake_als", str(fake_als)),
                ("fake_rpp", str(fake_rpp)),
                ("fake_ardour", str(fake_ard)),
                ("unicode_missing", str(missing_uni)),
            ]

            before_files = set(fixtures.rglob("*"))
            failures = []
            for cmd in SAMPLE_FILE_COMMANDS:
                if cmd not in CLI.COMMANDS:
                    continue
                for label, arg in bad_inputs:
                    rc, out, err = run_cli(td, cmd, arg)
                    if rc == 0 and not (cmd == "distortion" and label == "folder"):
                        failures.append(f"{cmd} ({label}): exited 0 unexpectedly")
                    tok = _has_traceback(out, err)
                    if tok:
                        failures.append(f"{cmd} ({label}): leaked {tok} -> {(err or out).strip()[:160]}")
            after_files = set(fixtures.rglob("*"))
            extra = sorted(str(p.relative_to(fixtures)) for p in (after_files - before_files))
            self.assertEqual(extra, [], f"unexpected files written in fixtures: {extra}")
            self.assertEqual(failures, [], "\n".join(failures))


class TestRefusedBeforeAnything(unittest.TestCase):
    """In-process, so they do not depend on whether Live happens to be running: a typo or a flag on `live` and
    any option on `doctor` end in one sentence before Live is asked anything or a check runs."""

    def test_live_refuses_unknown_option_or_command_before_asking_live(self):
        from unittest import mock
        from hypnomix.live import osc
        for bad in ("--hx-no-such-flag-999", "-x", "bogus"):
            with mock.patch.object(osc, "Live") as live:
                with self.assertRaises(SystemExit) as cm:
                    osc._cli([bad])
            self.assertIsInstance(cm.exception.code, str, bad)
            self.assertIn(bad, cm.exception.code)
            self.assertEqual(len(cm.exception.code.splitlines()), 1, cm.exception.code)
            live.assert_not_called()

    def test_live_command_list_matches_its_dispatch(self):
        import inspect
        import re
        from hypnomix.live import osc
        src = inspect.getsource(osc._cli)
        found = set(re.findall(r'cmd == "(\w+)"', src))
        for group in re.findall(r"cmd in \(([^)]*)\)", src):
            found |= set(re.findall(r'"(\w+)"', group))
        self.assertEqual(found, osc._CLI_COMMANDS)

    def test_doctor_refuses_an_option_without_running_its_checks(self):
        from unittest import mock
        from hypnomix import install
        with mock.patch.object(install, "doctor_rows") as rows:
            with self.assertRaises(SystemExit) as cm:
                install.doctor(["--hx-no-such-flag-999"])
        self.assertIsInstance(cm.exception.code, str)
        self.assertIn("--hx-no-such-flag-999", cm.exception.code)
        self.assertEqual(len(cm.exception.code.splitlines()), 1, cm.exception.code)
        rows.assert_not_called()


if __name__ == "__main__":
    unittest.main()
