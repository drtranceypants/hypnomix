"""Regression tests for HypnoMix 1.1.1 Goal C: Break-It Testing & Windows / Intel Mac Platform Audit."""
import base64
import errno
import importlib.util
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from tests import _isolate  # noqa: F401

REPO = Path(__file__).resolve().parents[1]


def _load_windows_launcher():
    import importlib.machinery
    p = REPO / "packaging" / "windows" / "launcher.pyw"
    loader = importlib.machinery.SourceFileLoader("win_launcher_mod", str(p))
    spec = importlib.util.spec_from_loader("win_launcher_mod", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class TestEngineAddonPlatformAudit(unittest.TestCase):
    """Tests for engine_addon.py: prerelease ordering, native Ed25519 verify, Rosetta sysctl path, Windows swap."""

    def test_vkey_orders_prerelease_stages_correctly(self):
        from hypnomix.app import engine_addon as EA

        ordered = [
            "0.5.0-dev1",
            "0.5.0-alpha1",
            "0.5.0-alpha2",
            "0.5.0-beta1",
            "0.5.0-beta2",
            "0.5.0-pre1",
            "0.5.0-rc1",
            "0.5.0-rc2",
            "0.5.0",
            "0.5.1-beta1",
            "0.5.1",
        ]
        for a, b in zip(ordered, ordered[1:]):
            self.assertLess(EA._vkey(a), EA._vkey(b), f"Expected {a} < {b}")
        # Specifically beta2 must sort strictly before rc1
        self.assertLess(EA._vkey("0.5.0-beta2"), EA._vkey("0.5.0-rc1"))

    def test_verify_signature_ed25519_works_without_openssl(self):
        """Ed25519 verification must work on Windows (no openssl) and macOS LibreSSL (no pkeyutl -rawin)."""
        from hypnomix.app import _ed25519
        from hypnomix.app import engine_addon as EA

        seed = bytes(range(32))
        pub_raw = _ed25519.public_key(seed)
        spki_prefix = bytes.fromhex("302a300506032b6570032100")
        pem_b64 = base64.b64encode(spki_prefix + pub_raw).decode("ascii")
        pub_pem = f"-----BEGIN PUBLIC KEY-----\n{pem_b64}\n-----END PUBLIC KEY-----\n"

        payload = b"hypnomix engine test archive payload"
        sig_bytes = _ed25519.sign(seed, payload)
        sig_str = "ed25519:" + base64.b64encode(sig_bytes).decode("ascii")

        with tempfile.TemporaryDirectory() as td:
            arc = Path(td) / "engine.tar.gz"
            arc.write_bytes(payload)
            # Even when subprocess.run would fail (no openssl on Windows or LibreSSL on macOS),
            # pure-Python Ed25519 verification must succeed for valid signatures and reject tampered ones.
            with mock.patch.object(EA.subprocess, "run", side_effect=FileNotFoundError("no openssl")):
                self.assertTrue(EA.verify_signature(arc, "", sig_str, public_key=pub_pem))
                tampered = Path(td) / "tampered.tar.gz"
                tampered.write_bytes(payload + b"X")
                self.assertFalse(EA.verify_signature(tampered, "", sig_str, public_key=pub_pem))

    def test_is_rosetta_uses_usr_sbin_sysctl_when_present(self):
        """Finder-launched macOS apps may have minimal PATH without /usr/sbin; _is_rosetta must still find sysctl."""
        from hypnomix.app import engine_addon as EA

        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            m = mock.Mock(returncode=0, stdout="1\n")
            return m

        with mock.patch.object(EA.os.path, "isfile", side_effect=lambda p: p == "/usr/sbin/sysctl"), \
             mock.patch.object(EA.subprocess, "run", side_effect=fake_run):
            self.assertTrue(EA._is_rosetta())
        self.assertTrue(calls, "Expected sysctl invocation")
        self.assertEqual(calls[0][0], "/usr/sbin/sysctl")

    def test_swap_uses_atomic_replace_for_windows_retries(self):
        from hypnomix.app import engine_addon as EA
        from hypnomix.core import atomic

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kit = root / "kit"
            kit.mkdir()
            final = root / "0.5.0"
            called = []
            real_replace = atomic.replace

            def spy(a, b):
                called.append((Path(a), Path(b)))
                return real_replace(a, b)

            with mock.patch.object(atomic, "replace", side_effect=spy):
                EA._swap(kit, final)
            self.assertEqual(called, [(kit, final)])
            self.assertTrue(final.is_dir())


class TestServerBreakItFixes(unittest.TestCase):
    """Tests for server.py: /audio RFC 9110 Range handling, Windows reserved names in safe(), teardown hooks."""

    def test_safe_avoids_windows_reserved_device_names(self):
        from hypnomix.app import server as SV

        for bad in ("CON", "con", "PRN", "AUX", "NUL", "COM1", "com9", "LPT1", "lpt9", "CON.txt", "nul.wav"):
            got = SV.safe(bad)
            stem = got.split(".", 1)[0].upper()
            self.assertNotIn(stem, {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)},
                             f"safe({bad!r}) returned Windows reserved name {got!r}")
        # Trailing dots/spaces are stripped cleanly on Windows
        self.assertFalse(SV.safe("my song... ").endswith((".", " ")))

    def test_forty_connections_can_wait_while_the_app_is_busy(self):
        """Pages open six connections each. With room for five to wait, macOS reset or stalled the others on a busy computer,
        and a page came up with a script missing (seen in a CI run: 'HX.mountBrowser is not a function')."""
        from http.server import BaseHTTPRequestHandler
        from hypnomix.app import daw_collab_bridge as CB
        from hypnomix.app.hypnoremix_m4l import hypnoremix_server as HR
        from hypnomix.core.serve import LocalServer

        class Quiet(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(204)
                self.end_headers()

        for own in (HR._Server, CB.LanGuestServer, LocalServer):       # their own number, not the one tests/__init__.py gives
            self.assertGreaterEqual(vars(own).get("request_queue_size", 0), 40, own.__name__)
        srv, clients = LocalServer(("127.0.0.1", 0), Quiet), []       # listening, but nobody takes a connection yet
        try:
            for i in range(40):
                clients.append(socket.create_connection(srv.server_address[:2], timeout=5))
                clients[-1].sendall(b"GET / HTTP/1.0\r\n\r\n")
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            for c in clients:
                self.assertIn(b" 204 ", c.recv(200))
            srv.shutdown()
        finally:
            for c in clients:
                c.close()
            srv.server_close()

    def test_audio_range_handling_rfc9110(self):
        """GET /audio must handle suffix ranges, ranges that end before they start, out-of-bounds, and 0-byte WAVs per RFC 9110."""
        from hypnomix.app import server as SV
        from hypnomix.core.serve import LocalServer

        with tempfile.TemporaryDirectory() as td:
            work_dir = Path(td) / "app"
            scan_d = work_dir / "scan" / "DemoScan"
            (scan_d / "ab").mkdir(parents=True)
            (scan_d / "findings.json").write_text('{"findings": []}', encoding="utf-8")
            payload = bytes(range(100))
            (scan_d / "ab" / "clip.wav").write_bytes(payload)
            (scan_d / "ab" / "zero.wav").write_bytes(b"")

            with mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": str(work_dir)}):
                srv = LocalServer(("127.0.0.1", 0), SV.make_handler(0))
                port = srv.server_address[1]
                srv.RequestHandlerClass = SV.make_handler(port)
                th = threading.Thread(target=srv.serve_forever, daemon=True)
                th.start()
                try:
                    def fetch(fname, rng):
                        url = f"http://127.0.0.1:{port}/audio?dir={urllib.request.quote(str(scan_d))}&f={fname}"
                        req = urllib.request.Request(url, headers={"Range": rng, "X-Hypnomix": SV.TOKEN})
                        try:
                            with urllib.request.urlopen(req, timeout=5) as r:
                                return r.status, r.read(), dict(r.headers)
                        except urllib.error.HTTPError as e:
                            return e.code, e.read(), dict(e.headers)

                    # Suffix range bytes=-10 must return the LAST 10 bytes (90..99)
                    code, body, hdrs = fetch("clip.wav", "bytes=-10")
                    self.assertEqual(code, 206)
                    self.assertEqual(body, payload[-10:])
                    self.assertEqual(hdrs.get("Content-Range"), "bytes 90-99/100")

                    # Out-of-bounds range must return 416
                    code, _, hdrs = fetch("clip.wav", "bytes=9999-")
                    self.assertEqual(code, 416)
                    self.assertEqual(hdrs.get("Content-Range"), "bytes */100")

                    # A range that ends before it starts is not a valid range: RFC 9110 14.1.1 says to ignore it (the whole file)
                    code, body, hdrs = fetch("clip.wav", "bytes=50-10")
                    self.assertEqual((code, body), (200, payload))

                    # Zero-byte suffix range must return 416
                    code, _, hdrs = fetch("clip.wav", "bytes=-0")
                    self.assertEqual(code, 416)

                    # Any range on 0-byte file must return 416 (never bytes 0--1/0)
                    for rng in ("bytes=0-10", "bytes=-10", "bytes=99-"):
                        code, _, hdrs = fetch("zero.wav", rng)
                        self.assertEqual(code, 416, f"zero.wav {rng} should be 416, got {code} {hdrs}")
                        self.assertEqual(hdrs.get("Content-Range"), "bytes */0")
                finally:
                    srv.shutdown()
                    srv.server_close()


class TestCreateApiBreakItFixes(unittest.TestCase):
    """Tests for create_api.py: bar range validation, Windows reserved slugs, non-string name, POSIX rel paths, log lock."""

    def test_slug_of_guards_windows_reserved_names(self):
        from hypnomix.app import create_api as CA

        for bad in ("CON", "prn", "AUX", "NUL", "COM1", "LPT9"):
            got = CA.slug_of(bad)
            self.assertNotEqual(got.upper(), bad.upper(), f"slug_of({bad!r}) returned reserved name {got!r}")
            self.assertTrue(CA.SLUG.match(got))

    def test_new_song_rejects_non_string_name(self):
        from hypnomix.app import create_api as CA

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": td}):
                with self.assertRaises(ValueError):
                    CA.new_song({"name": ["bad"], "tempo": 120, "chords": "Am F C G"})

    def test_start_make_rejects_inverted_and_out_of_range_hear_bars(self):
        from hypnomix.app import create_api as CA

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": td}):
                slug = CA.new_song({"name": "RangeCheck", "tempo": 120, "chords": "Am F C G"})
                for bad_bars in ("0", "0-2", "4-2", "1-99", "10"):
                    with self.assertRaises(ValueError, msg=f"hear_bars={bad_bars!r} should be rejected"):
                        CA.start_make({"song": slug, "card": "drums", "hear_bars": bad_bars, "draft": True})

    def test_rel_and_tidy_handle_windows_backslash_separators(self):
        from hypnomix.app import create_api as CA

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": td}):
                slug = CA.new_song({"name": "SlashCheck", "tempo": 120, "chords": "Am F C G"})
                st, d = CA.load_song(slug)
                run_dir = d / "runs" / "1"
                (run_dir / "drums-1").mkdir(parents=True)
                keep_file = run_dir / "drums-1" / "take-1.mid"
                keep_file.write_bytes(b"MThd")
                # rel() returns POSIX forward slashes on every platform
                self.assertEqual(CA.rel(d, run_dir / "drums-1"), "runs/1/drums-1")
                # Even if an existing Windows song.json recorded backslashes in take["folder"],
                # tidy() must recognize the take belongs to runs/1 and NOT delete the run directory!
                st["makes"] = [{"id": 1, "run": "runs/1", "status": "failed"}]
                st["takes"] = {"m1t1": {"id": "m1t1", "make": 1, "n": 1, "state": "kept",
                                        "folder": r"runs\1\drums-1", "files": [{"name": "take-1.mid", "kind": "mid"}]}}
                CA.save_song(d, st)
                res = CA.tidy({"song": slug})
                self.assertEqual(res["runs"], 0, "tidy() must not delete a run folder referenced via backslash path")
                self.assertTrue(keep_file.is_file())

    def test_sh_trims_job_log_with_dropped_count(self):
        from hypnomix.app import create_api as CA
        from hypnomix.app import server as SV

        fake_proc = mock.Mock()
        fake_proc.stdout = io.StringIO("".join(f"line-{i}\n" for i in range(4200)))
        fake_proc.wait.return_value = 0

        old_job = dict(SV.JOB)
        try:
            SV.JOB.update(log=[], dropped=0, stopped=False)
            with mock.patch.object(SV, "popen_job", return_value=fake_proc):
                code, _ = CA.sh(["dummy"])
            self.assertEqual(code, 0)
            self.assertGreater(SV.JOB["dropped"], 0)
            total, _, _ = SV.log_since(0)
            # 1 command header line + 4200 output lines = 4201 total lines tracked accurately
            self.assertEqual(total, 4201)
        finally:
            SV.JOB.clear()
            SV.JOB.update(old_job)


class TestCrossPlatformCoreAndTools(unittest.TestCase):
    """Tests for numbacache.py Windows lock loop and engine_tools.py Windows DLL PATH."""

    def test_numbacache_windows_lock_does_not_infinite_loop_on_oserror(self):
        """file_lock on Windows must never spin forever when msvcrt.locking fails with non-contention OSError."""
        from hypnomix.core import numbacache as NC

        calls = [0]

        class FakeMsvcrt:
            LK_LOCK = 1
            LK_UNLCK = 0

            @staticmethod
            def locking(fd, mode, nbytes):
                calls[0] += 1
                if calls[0] > 20:
                    raise AssertionError("Infinite busy-loop in numbacache.file_lock!")
                raise OSError(errno.EINVAL, "locking unsupported on this filesystem")

        real_import = __import__

        def fake_import(name, *args, **kwargs):
            if name == "fcntl":
                raise ImportError("no fcntl on Windows")
            if name == "msvcrt":
                return FakeMsvcrt
            return real_import(name, *args, **kwargs)

        with tempfile.TemporaryDirectory() as td:
            lock_p = Path(td) / ".hypnomix-save.lock"
            with mock.patch("builtins.__import__", side_effect=fake_import):
                with NC.file_lock(str(lock_p)):
                    entered = True
            self.assertTrue(entered)
            self.assertEqual(calls[0], 1, "Non-contention EINVAL should bail out immediately, not loop")

    def test_engine_tools_reader_env_windows_includes_kit_dll_dirs(self):
        """On Windows, reader_env must include the reader's bin/ and sibling lib/ on PATH so kit DLLs load."""
        from hypnomix.project import engine_tools as ET

        with tempfile.TemporaryDirectory() as td:
            kit = Path(td)
            (kit / "bin").mkdir()
            (kit / "lib").mkdir()
            exe = kit / "bin" / "hypnomix-ptdump.exe"
            exe.write_bytes(b"")
            env = ET.reader_env(windows=True, exe_path=exe)
            path_parts = env["PATH"].split(os.pathsep)
            self.assertIn(str(kit / "bin"), path_parts)
            self.assertIn(str(kit / "lib"), path_parts)


class TestPackagingAndWorkflowAudit(unittest.TestCase):
    """Tests for Windows launcher/installer, macOS check_kit.sh, and engine-release.yml CI fixes."""

    def test_windows_launcher_honors_no_daw_and_ignores_hidden_engine_dirs(self):
        mod = _load_windows_launcher()
        with tempfile.TemporaryDirectory() as td:
            hx = Path(td) / "hx"
            old_dir = hx / "engine" / ".old-abcd" / "bin"
            old_dir.mkdir(parents=True)
            (old_dir / "hypnomix-engine.exe").write_bytes(b"")
            with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(hx), "HYPNOMIX_ENGINE": ""}, clear=False), \
                 mock.patch.object(mod, "HERE", Path(td) / "install"):
                self.assertFalse(mod._engine_installed(), ".old-* staging dir must not count as installed engine")

        # Verify --no-daw is forwarded to hypnomix.cli app when daw=False
        captured_cmd = []

        def fake_popen(cmd, **kw):
            captured_cmd.append(cmd)
            p = mock.Mock()
            p.pid = 12345
            p.poll.return_value = None
            return p

        with tempfile.TemporaryDirectory() as td:
            state_dir = Path(td) / "state"
            with mock.patch.object(mod, "STATE", state_dir), \
                 mock.patch.object(mod, "PID", state_dir / "server.pid"), \
                 mock.patch.object(mod, "LOG", state_dir / "server.log"), \
                 mock.patch.object(mod, "up", side_effect=[False, True]), \
                 mock.patch.object(mod.subprocess, "Popen", side_effect=fake_popen):
                mod.start(show=False, daw=False)
        self.assertTrue(captured_cmd)
        self.assertIn("--no-daw", captured_cmd[0])

    def test_inno_setup_passes_force_when_stopping_silently(self):
        iss = (REPO / "packaging" / "windows" / "hypnomix.iss").read_text(encoding="utf-8")
        self.assertIn("--force", iss, "hypnomix.iss must pass --force to launcher.pyw --stop on silent upgrades/uninstall")

    def test_check_kit_sh_allows_github_runner_paths(self):
        script = (REPO / "packaging" / "mac" / "check_kit.sh").read_text(encoding="utf-8")
        self.assertIn("runner", script, "check_kit.sh must allow GitHub runner build accounts matching engine_addon.py")

    def test_engine_release_workflow_fixes(self):
        wf = (REPO / ".github" / "workflows" / "engine-release.yml").read_text(encoding="utf-8")
        # 1. Must NOT corrupt binary openssl signature via [Text.Encoding]::Default.GetBytes
        self.assertNotIn("Text.Encoding]::Default.GetBytes", wf)
        # 2. Must preserve beta and min_os metadata in draft-release manifest generation
        self.assertIn('"beta"', wf)
        self.assertIn('"min_os"', wf)
        # 3. Must NOT interpolate inputs directly into Python string literals
        self.assertNotIn('ver = "${{ inputs.engine_version }}"', wf)
        self.assertNotIn('tag = "${{ inputs.release_tag }}"', wf)


if __name__ == "__main__":
    unittest.main()
