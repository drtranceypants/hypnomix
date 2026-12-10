"""Unit tests for startup speedups in hypnomix.app.daw:
- Deferred background AU/VST3/LV2 plug-in scan after session is live & idle.
"""

import io
import os
import threading
import time
import unittest
from unittest import mock

from hypnomix.app import daw


class _FakeProc:
    def __init__(self, stdout_lines, args=None):
        self.args = args or ["/fake/hypnomix-engine"]
        self.pid = 99999
        self.stdout = io.StringIO("".join(stdout_lines))
        self.stderr = io.StringIO("")

    def wait(self, timeout=None):
        return 0

    def poll(self):
        return 0


class StartupSpeedTests(unittest.TestCase):
    def test_default_au_scan_defer_is_at_least_8_seconds(self):
        self.assertGreaterEqual(daw.Engine.AU_SCAN_DEFER_SEC, 8.0)

    def test_schedule_macos_au_scan_defers_and_runs_when_live(self):
        eng = daw.Engine()
        eng._gen = 3
        eng.state = "running"
        eng._stopping = False

        fired = threading.Event()
        called_at = []

        def fake_scan():
            called_at.append(time.monotonic())
            fired.set()
            return True

        eng._ensure_macos_au_scanned = fake_scan
        t0 = time.monotonic()
        timer = eng._schedule_macos_au_scan(gen=3, delay_sec=0.08)
        self.assertIsNotNone(timer)
        self.assertTrue(timer.daemon)
        # Must NOT have fired synchronously on startup
        self.assertFalse(fired.is_set())

        self.assertTrue(fired.wait(timeout=1.0), "deferred AU scan did not run after delay")
        self.assertGreaterEqual(called_at[0] - t0, 0.06)
        self.assertIsNone(eng._au_scan_timer)

    def test_schedule_macos_au_scan_cancelled_on_stop(self):
        eng = daw.Engine()
        eng._gen = 5
        eng.state = "running"
        eng._stopping = False

        called = threading.Event()
        eng._ensure_macos_au_scanned = lambda: called.set()

        timer = eng._schedule_macos_au_scan(gen=5, delay_sec=0.12)
        self.assertIsNotNone(timer)
        eng._cancel_au_scan_timer()
        self.assertIsNone(eng._au_scan_timer)
        self.assertFalse(called.wait(timeout=0.22), "cancelled AU scan timer should not fire")

    def test_schedule_macos_au_scan_skips_stale_generation(self):
        eng = daw.Engine()
        eng._gen = 7
        eng.state = "running"
        eng._stopping = False

        called = threading.Event()
        eng._ensure_macos_au_scanned = lambda: called.set()

        eng._schedule_macos_au_scan(gen=7, delay_sec=0.05)
        # Simulate engine restart advancing generation before timer fires
        eng._gen = 8
        self.assertFalse(called.wait(timeout=0.15), "stale generation scan should not run")

    def test_schedule_macos_au_scan_skips_when_not_running(self):
        eng = daw.Engine()
        eng._gen = 9
        eng.state = "running"
        eng._stopping = False

        called = threading.Event()
        eng._ensure_macos_au_scanned = lambda: called.set()

        eng._schedule_macos_au_scan(gen=9, delay_sec=0.05)
        eng.state = "stopped"
        self.assertFalse(called.wait(timeout=0.15), "scan should not run when engine is no longer running")

    def test_schedule_macos_au_scan_env_override_and_invalid_fallback(self):
        eng = daw.Engine()
        eng._gen = 2
        eng.state = "running"
        eng._stopping = False

        called = threading.Event()
        eng._ensure_macos_au_scanned = lambda: called.set()

        with mock.patch.dict(os.environ, {"HYPNOMIX_AU_SCAN_DEFER_SEC": "0.04"}):
            timer = eng._schedule_macos_au_scan(gen=2)
            self.assertIsNotNone(timer)
            self.assertAlmostEqual(timer.interval, 0.04, places=6)
            self.assertTrue(called.wait(timeout=1.0))

        with mock.patch.dict(os.environ, {"HYPNOMIX_AU_SCAN_DEFER_SEC": "not-a-number"}):
            timer = eng._schedule_macos_au_scan(gen=2)
            self.assertIsNotNone(timer)
            self.assertEqual(timer.interval, daw.Engine.AU_SCAN_DEFER_SEC)
            eng._cancel_au_scan_timer()

    def test_read_ready_schedules_deferred_scan_instead_of_immediate_scan(self):
        eng = daw.Engine()
        eng._gen = 4
        eng._want = 18080
        eng.state = "starting"
        eng._stopping = False
        eng._drained.set()

        proc = _FakeProc(['HYPNOMIX-ENGINE READY port=18080 backend="CoreAudio"\n'])

        scheduled_gens = []
        immediate_calls = []

        with (
            mock.patch.object(eng, "_schedule_macos_au_scan", side_effect=lambda g: scheduled_gens.append(g)),
            mock.patch.object(eng, "_ensure_macos_au_scanned", side_effect=lambda *a, **k: immediate_calls.append(True)),
            mock.patch.object(eng, "_check_pending"),
            mock.patch.object(eng, "restore_click"),
            mock.patch.object(eng, "restore_record_format"),
        ):
            eng._read(proc, gen=4)

        self.assertEqual(scheduled_gens, [4])
        self.assertEqual(immediate_calls, [])


if __name__ == "__main__":
    unittest.main()
