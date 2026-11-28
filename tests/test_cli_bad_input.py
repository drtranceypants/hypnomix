"""Every hypnomix CLI command with bad inputs: --help works, bad flags/files/paths exit non-zero
with no Python traceback, and nothing is written outside the isolated temp folder.

Never runs install, device, aligndevice, live, reaper, app, watch, soundcheck, engine, store,
doctor, report, or plugins for real (only --help and bad-flag argument errors).
"""
import concurrent.futures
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

# Commands known to accept a file/path argument (with any required flags in EXTRA_ARGS)
SAMPLE_FILE_COMMANDS = [
    "measure", "qc", "key", "clicks", "spectrogram", "master", "cleanup",
    "dehiss", "deess", "breaths", "tune", "scan", "check", "refs", "handoff",
    "edges", "distortion", "sidechain", "duck", "tidy", "order", "timing",
    "tempomap", "loops", "tighten", "breathe", "variations", "colour",
]

EXTRA_ARGS = {
    "key": ("--audio",),
    "tighten": ("--track", "Drums"),
}

_WORKERS = min(8, os.cpu_count() or 4)


def _has_traceback(out, err):
    combined = (out or "") + "\n" + (err or "")
    for tok in BAD_TOKENS:
        if tok in combined:
            return tok
    return None


def _outside_state(base):
    skip = {"home", "hx", "app"}
    out = set()
    for p in base.rglob("*"):
        rel = p.relative_to(base)
        if rel.parts and rel.parts[0] in skip:
            continue
        out.add(str(rel))
    return out


class TestCliBadInput(unittest.TestCase):
    def test_every_command_help_and_unknown_flag(self):
        with tempfile.TemporaryDirectory() as td:
            def _check(name):
                errs = []
                rc, out, err = run_cli(td, name, "--help")
                if rc != 0:
                    errs.append(f"{name} --help exited {rc}: {err[:120]}")
                tok = _has_traceback(out, err)
                if tok:
                    errs.append(f"{name} --help leaked {tok}")

                rc2, out2, err2 = run_cli(td, name, "--hx-no-such-flag-999")
                if rc2 == 0:
                    errs.append(f"{name} --hx-no-such-flag-999 exited 0")
                tok2 = _has_traceback(out2, err2)
                if tok2:
                    errs.append(f"{name} --hx-no-such-flag-999 leaked {tok2}")
                return errs

            failures = []
            with concurrent.futures.ThreadPoolExecutor(max_workers=_WORKERS) as pool:
                for errs in pool.map(_check, sorted(CLI.COMMANDS)):
                    failures.extend(errs)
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

            before_files = _outside_state(base)
            cases = [
                (cmd, label, arg)
                for cmd in SAMPLE_FILE_COMMANDS
                if cmd in CLI.COMMANDS
                for label, arg in bad_inputs
            ]

            def _run_case(case):
                cmd, label, arg = case
                extra = EXTRA_ARGS.get(cmd, ())
                rc, out, err = run_cli(td, cmd, *extra, arg)
                errs = []
                if rc == 0:
                    errs.append(f"{cmd} ({label}): exited 0 unexpectedly")
                tok = _has_traceback(out, err)
                if tok:
                    errs.append(f"{cmd} ({label}): leaked {tok} -> {(err or out).strip()[:160]}")
                return errs

            failures = []
            with concurrent.futures.ThreadPoolExecutor(max_workers=_WORKERS) as pool:
                for errs in pool.map(_run_case, cases):
                    failures.extend(errs)
            after_files = _outside_state(base)
            extra = sorted(after_files - before_files)
            self.assertEqual(extra, [], f"unexpected files written outside home/hx/app: {extra}")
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
