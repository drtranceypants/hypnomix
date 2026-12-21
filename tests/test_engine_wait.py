"""Waiting for a headless engine we started: a busy computer can take more than a minute, and the wait must not give up
while the engine process is still alive (stem import fell back to the offline renderer after a fixed 60 s).

No real sleeping: time.monotonic and time.sleep are a fake clock that a sleep moves forward."""
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import _isolate  # noqa: F401
from hypnomix.app import daw as DW
from hypnomix.project import stem_import as SI


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, sec):
        self.now += max(float(sec), 0.0)


class FakeProc:
    """An engine process that is alive until `exit_at` (fake clock seconds after start), then ends with `code`."""

    def __init__(self, clock, exit_at=None, code=1):
        self.clock, self.t0, self.exit_at, self.code = clock, clock.now, exit_at, code
        self.returncode = None
        self.stdout = self.stderr = None
        self.terminated = False

    def poll(self):
        if self.exit_at is not None and self.clock.now - self.t0 >= self.exit_at:
            self.returncode = self.code
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.returncode = -9

    def wait(self, timeout=None):
        return self.returncode


def _clocked(clock):
    return mock.patch.multiple(time, monotonic=clock.monotonic, sleep=clock.sleep)


class WaitEngineReady(unittest.TestCase):
    def test_keeps_waiting_past_a_minute_while_the_engine_is_alive(self):
        clock = FakeClock()
        proc = FakeProc(clock)
        said = []
        with _clocked(clock):
            t0 = clock.now
            ok, why = DW.wait_engine_ready(proc, lambda: clock.now - t0 >= 95.0, say=said.append)
        self.assertTrue(ok, why)
        self.assertGreaterEqual(clock.now - t0, 95.0)
        self.assertEqual(len(said), 1, said)                       # one plain note after the first minute
        self.assertIn("still starting", said[0])

    def test_gives_up_at_the_limit_with_a_plain_reason(self):
        clock = FakeClock()
        with _clocked(clock):
            t0 = clock.now
            ok, why = DW.wait_engine_ready(FakeProc(clock), lambda: False, limit=300.0)
        self.assertFalse(ok)
        self.assertIn("300 s", why)
        self.assertLess(clock.now - t0, 301.0)

    def test_ends_at_once_when_the_engine_process_stops(self):
        clock = FakeClock()
        with _clocked(clock):
            t0 = clock.now
            ok, why = DW.wait_engine_ready(FakeProc(clock, exit_at=3.0, code=7), lambda: False)
        self.assertFalse(ok)
        self.assertIn("exit code 7", why)
        self.assertLess(clock.now - t0, 4.0)

    def test_a_probe_that_raises_is_not_ready_yet(self):
        clock = FakeClock()

        def probe():
            if clock.now < 1010.0:
                raise ConnectionRefusedError("not listening yet")
            return True
        with _clocked(clock):
            ok, _ = DW.wait_engine_ready(FakeProc(clock), probe)
        self.assertTrue(ok)


class StemImportWaitsForASlowEngine(unittest.TestCase):
    """_render_via_engine on an engine that answers only after 90 s: it must export with the engine, not fall back."""

    def run_import(self, ready_after, exit_at=None, tools=("stems_export",)):
        clock = FakeClock()
        proc = FakeProc(clock, exit_at=exit_at)
        t0 = clock.now
        calls, logs = [], []

        def mcp_call(url, method, params, req_id, timeout=60.0):
            clock.sleep(min(timeout, 0.5))                 # a refused or slow connection takes a little time
            if clock.now - t0 < ready_after:
                raise ConnectionRefusedError("engine not listening yet")
            if method == "tools/list":
                return {"tools": [{"name": n} for n in tools]}
            return {}

        def mcp_tool(url, name, args, req_id, timeout=60.0):
            calls.append(name)
            raise RuntimeError("stop after the export was asked for")

        with _clocked(clock), \
                mock.patch.object(SI.subprocess, "Popen", return_value=proc), \
                mock.patch.object(SI, "_prepare_dry_session_xml"), \
                mock.patch.object(SI, "_mcp_call", side_effect=mcp_call), \
                mock.patch.object(SI, "_mcp_tool", side_effect=mcp_tool), \
                mock.patch.object(DW, "free_port", return_value=5419), \
                mock.patch.object(DW, "engine_env", return_value={}):
            out = SI._render_via_engine(Path("/nonexistent/hypnomix-engine"), Path("/nonexistent/S/S.ardour"),
                                        Path("/nonexistent/stems"), [{"rid": "1", "name": "Vox"}], "stems-dry", 48000,
                                        logs.append)
        return out, calls, logs, clock.now - t0, proc

    def test_an_engine_that_takes_90_s_to_start_still_exports(self):
        out, calls, logs, waited, proc = self.run_import(ready_after=90.0)
        self.assertIn("stems_export", calls, logs)
        self.assertFalse(any("did not become ready" in line for line in logs), logs)
        self.assertTrue(any("still starting" in line for line in logs), logs)
        self.assertTrue(proc.terminated)

    def test_an_engine_that_never_answers_is_given_up_after_the_limit(self):
        out, calls, logs, waited, proc = self.run_import(ready_after=10_000.0)
        self.assertIsNone(out)
        self.assertEqual(calls, [])
        self.assertTrue(any("using offline renderer" in line for line in logs), logs)
        self.assertGreaterEqual(waited, DW.ENGINE_WAIT_LIMIT_SEC)
        self.assertLess(waited, DW.ENGINE_WAIT_LIMIT_SEC + 10.0)

    def test_an_engine_that_exits_early_is_not_waited_for(self):
        out, calls, logs, waited, proc = self.run_import(ready_after=10_000.0, exit_at=5.0)
        self.assertIsNone(out)
        self.assertTrue(any("exited early" in line for line in logs), logs)
        self.assertLess(waited, 10.0)

    def test_an_engine_without_stems_export_is_not_waited_for_5_minutes(self):
        # an engine that answers but has no stems_export tool (an older one): fall back after a minute, as before
        out, calls, logs, waited, proc = self.run_import(ready_after=2.0, tools=("track_list",))
        self.assertIsNone(out)
        self.assertEqual(calls, [])
        self.assertTrue(any("no stems_export" in line for line in logs), logs)
        # it answered, so it is not "still starting": the busy-computer note must not appear
        self.assertFalse(any("still starting" in line for line in logs), logs)
        self.assertLess(waited, 75.0)
        self.assertTrue(proc.terminated)


if __name__ == "__main__":
    unittest.main()
