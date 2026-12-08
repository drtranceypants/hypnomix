"""Every hypnomix CLI command with bad inputs: --help works, bad flags/files/paths exit non-zero
with no Python traceback, and nothing is written outside the isolated temp folder.

Never runs install, device, aligndevice, live, reaper, logic, app, watch, soundcheck, engine, store,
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
from tests import _isolate
from tests.test_one_sentence_errors import BAD_TOKENS, env_for, run_cli

SAFE_HELP_AND_FLAG_ONLY = {
    "install", "device", "aligndevice", "live", "reaper", "logic", "app", "watch",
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

EXTRA_ARGS = {                 # "{names}" is a valid names.json in the fixtures, so `order` reaches its set
    "key": ("--audio",),
    "tighten": ("--track", "Drums"),
    "order": ("--names", "{names}"),
}

# Commands that write audio or reports, and how their output is named: ("dir", --out FOLDER) or ("pos", positional OUT)
OUTPUT_COMMANDS = {
    "measure": "dir", "spectrogram": "dir", "cleanup": "dir", "master": "dir",
    "dehiss": "pos", "deess": "pos", "breaths": "pos",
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
            names = fixtures / "names.json"
            names.write_text('{"tracks": []}', encoding="utf-8")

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
                extra = [str(names) if x == "{names}" else x for x in EXTRA_ARGS.get(cmd, ())]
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


class TestOutputPaths(unittest.TestCase):
    """A read-only output folder and an output path that already exists: one plain refusal (or the existing file
    left as it was), never a traceback, and nothing written into the read-only folder."""

    @_isolate.POSIX_MODES
    def test_read_only_folder_and_existing_output(self):
        import numpy as np
        import soundfile as sf
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            src = base / "tone.wav"
            t = np.arange(3 * 44100) / 44100
            sf.write(str(src), 0.3 * np.sin(2 * np.pi * 220 * t), 44100)
            ro = base / "read-only"
            ro.mkdir()
            existing = base / "existing.wav"
            existing.write_bytes(src.read_bytes())
            keep = existing.read_bytes()
            ro.chmod(0o555)
            try:
                def _run(case):
                    cmd, how, where = case
                    if how == "dir":
                        args = (cmd, src, "--out", ro if where == "ro" else existing)
                    else:
                        args = (cmd, src, ro / "out.wav" if where == "ro" else existing)
                    rc, out, err = run_cli(td, *args)
                    errs = []
                    tok = _has_traceback(out, err)
                    if tok:
                        errs.append(f"{cmd} ({where}): leaked {tok} -> {(err or out).strip()[:160]}")
                    if where == "ro" and rc == 0:
                        errs.append(f"{cmd} (read-only folder): exited 0")
                    if where == "ro" and "can't write to" not in (out + err):
                        errs.append(f"{cmd} (read-only folder): no plain refusal -> {(err or out).strip()[:160]}")
                    return errs

                cases = [(c, how, w) for c, how in OUTPUT_COMMANDS.items() if c in CLI.COMMANDS for w in ("ro", "exists")]
                failures = []
                with concurrent.futures.ThreadPoolExecutor(max_workers=_WORKERS) as pool:
                    for errs in pool.map(_run, cases):
                        failures.extend(errs)
                self.assertEqual(sorted(p.name for p in ro.iterdir()), [], "something was written into the read-only folder")
                self.assertEqual(existing.read_bytes(), keep, "an existing output file was overwritten")
                self.assertEqual(failures, [], "\n".join(failures))
            finally:
                ro.chmod(0o755)

    def test_spectrogram_out_under_a_file_is_one_sentence(self):
        with tempfile.TemporaryDirectory() as td:
            blocker = Path(td) / "a-file"
            blocker.write_text("x", encoding="utf-8")
            rc, out, err = run_cli(td, "spectrogram", Path(td) / "missing.wav", "--out", blocker / "sub")
            self.assertEqual(rc, 2, err)
            self.assertIsNone(_has_traceback(out, err), err)
            self.assertIn("part of that path is a file", err)
            self.assertEqual(len([x for x in err.splitlines() if x.strip()]), 1, err)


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
