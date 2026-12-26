"""AI model manager + job queue, against a fake ACE-Step server (tests/fixtures/fake_acestep_server.py)."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from tests import _isolate
from tests._isolate import POSIX_ONLY

FAKE = str(Path(__file__).parent / "fixtures" / "fake_acestep_server.py")


def wait_for(fn, timeout=10, step=0.05):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


def fake_launch(extra=None, script=FAKE):
    def launch(spec, port, dit):
        env = dict(os.environ)
        env["ACESTEP_CONFIG_PATH"] = dit or ""
        return [sys.executable, script, "--host", "127.0.0.1", "--port", str(port)] + (extra or []), os.getcwd(), env
    return launch


def make_spec(M, mid="fake-a", **kw):
    kw.setdefault("launch", fake_launch())
    kw.setdefault("installed", lambda s: True)
    kw.setdefault("default_dit", "dit-1")
    return M.ModelSpec(mid, mid, "MIT", "https://example.invalid/x", "0" * 40, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        from hypnomix.app import ai_models as M
        self.M = M
        self.home = tempfile.mkdtemp(prefix="aimodels-")
        self.patches = [mock.patch.object(M.paths, "HOME", Path(self.home)),
                        mock.patch.object(M, "REGISTRY", {}),
                        mock.patch.object(M, "KILL_AFTER_S", 3.0),
                        mock.patch.object(M, "WATCHDOG_S", 0.1)]
        for p in self.patches:
            p.start()
        M._RT.clear()
        with M._S:
            M._J["jobs"] = None
            M._J["thread"] = None
            M._J["runners"] = {}

    def tearDown(self):
        M = self.M
        for mid in list(M._RT):
            try:
                M.stop(mid)
            except Exception:
                pass
        for p in self.patches:
            p.stop()
        M._RT.clear()
        # a worker thread left over from this test must not pick up the next one's jobs
        with M._S:
            M._J["jobs"] = None
            M._J["thread"] = None
            M._J["cv"].notify_all()


@POSIX_ONLY
class ModelTests(Base):
    def test_import_starts_no_threads(self):
        code = ("import threading;n=threading.active_count();import hypnomix.app.ai_models as m;"
                "assert threading.active_count()==n,'thread at import';m.status();"
                "assert threading.active_count()==n,'thread at status'")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(Path(__file__).parent.parent), encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_status_with_nothing_installed(self):
        M = self.M
        M.REGISTRY["ace-step-1.5"] = M.ModelSpec("ace-step-1.5", "ACE-Step 1.5", "MIT", M.ACE_STEP_REPO, M.ACE_STEP_PIN)
        st = M.status()
        self.assertEqual(st["models"][0]["state"], "not_installed")
        self.assertIsNone(st["active"])
        self.assertEqual(st["idle_stop_min"], 10)
        self.assertGreater(st["free_disk_gb"], 0)
        with self.assertRaises(RuntimeError):
            M.ensure_running("ace-step-1.5")

    def test_real_launch_line(self):
        M = self.M
        argv, cwd, env = M.REGISTRY.get("ace-step-1.5", M.ModelSpec("ace-step-1.5", "x", "MIT", M.ACE_STEP_REPO, M.ACE_STEP_PIN)) \
            .build_launch(4321, None)
        self.assertEqual(argv[:3], ["uv", "run", "acestep-api"])          # no .venv yet: the uv fallback
        self.assertIn("4321", argv)
        self.assertEqual(env["ACESTEP_CONFIG_PATH"], "acestep-v15-turbo")
        self.assertTrue(cwd.endswith("ace-step-1.5"))
        # acestep-api only takes source audio from its own temp folder: the Arranger writes there.
        self.assertEqual(env["TMPDIR"], str(M.work_root()))
        self.assertEqual(env["HF_HUB_DISABLE_XET"], "1")

    def test_launch_uses_the_installed_environment(self):
        M = self.M
        spec = M.ModelSpec("ace-step-1.5", "x", "MIT", M.ACE_STEP_REPO, M.ACE_STEP_PIN)
        exe = spec.install_dir() / ".venv" / "bin" / "acestep-api"
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_text("#!/bin/sh\n", encoding="utf-8")
        argv, _, _ = spec.build_launch(4321, None)
        self.assertEqual(argv[0], str(exe))
        self.assertNotIn("uv", argv[:2])

    def test_install_fetches_the_weights_up_front(self):
        M = self.M
        steps = [a for a, _ in M.ModelSpec("ace-step-1.5", "x", "MIT", M.ACE_STEP_REPO, M.ACE_STEP_PIN).build_install_steps()]
        self.assertEqual(steps[2], ["uv", "sync"])
        self.assertEqual(steps[3], ["uv", "run", "acestep-download"])
        self.assertEqual(steps[4], ["uv", "run", "acestep-download", "--model", "acestep-v15-base", "--skip-main"])

    def test_install_refuses_low_disk(self):
        M = self.M
        M.REGISTRY["m"] = make_spec(M, "m", installed=lambda s: False)
        with mock.patch.object(M, "_free_disk_gb", return_value=3.0):
            e = M.install("m")
        self.assertNotEqual(e["state"], "installing")
        self.assertIn("25 GB", e["error"])

    def test_install_runs_steps_in_background(self):
        M = self.M
        done = {"v": False}
        steps = lambda s: [(["echo", "hello"], Path(self.home))]
        M.REGISTRY["m"] = make_spec(M, "m", installed=lambda s: done["v"], install_steps=steps)
        with mock.patch.object(M, "_free_disk_gb", return_value=100.0):
            M.install("m")
            done["v"] = True
            wait_for(lambda: not M._RT["m"]["installing"])
        self.assertIn("hello", M.status()["models"][0]["install_log_tail"])
        self.assertIsNone(M.status()["models"][0]["error"])

    def test_start_health_and_reuse(self):
        M = self.M
        M.REGISTRY["a"] = make_spec(M, "a")
        url = M.ensure_running("a")
        with urllib.request.urlopen(url + "/health", timeout=10) as r:
            self.assertEqual(r.status, 200)
        e = M.status()["models"][0]
        self.assertEqual((e["state"], e["dit"]), ("running", "dit-1"))
        self.assertGreater(e["rss_mb"], 0)
        self.assertEqual(M.status()["active"], "a")
        pid = M._RT["a"]["proc"].pid
        self.assertEqual(M.ensure_running("a"), url)
        self.assertEqual(M._RT["a"]["proc"].pid, pid)
        self.assertEqual(os.getpgid(pid), pid)          # its own process group
        M.stop()
        self.assertEqual(M.status()["models"][0]["state"], "stopped")

    def test_mutual_exclusion(self):
        M = self.M
        M.REGISTRY["a"] = make_spec(M, "a")
        M.REGISTRY["b"] = make_spec(M, "b")
        M.ensure_running("a")
        pa = M._RT["a"]["proc"]
        M.ensure_running("b")
        self.assertIsNotNone(pa.poll())
        st = {m["id"]: m["state"] for m in M.status()["models"]}
        self.assertEqual(st, {"a": "stopped", "b": "running"})
        self.assertEqual(M.status()["active"], "b")

    def test_dit_change_restarts(self):
        M = self.M
        M.REGISTRY["a"] = make_spec(M, "a")
        u1 = M.ensure_running("a")
        p1 = M._RT["a"]["proc"]
        u2 = M.ensure_running("a", dit="dit-2")
        self.assertIsNotNone(p1.poll())
        self.assertEqual(M.status()["models"][0]["dit"], "dit-2")
        with urllib.request.urlopen(u2 + "/v1/models", timeout=10) as r:
            self.assertIn("dit-2", r.read().decode())
        self.assertTrue(u1 and u2)

    def test_health_timeout_is_error(self):
        M = self.M
        sleeper = lambda spec, port, dit: ([sys.executable, "-c", "import time;time.sleep(60)"], os.getcwd(), dict(os.environ))
        M.REGISTRY["a"] = make_spec(M, "a", launch=sleeper)
        with self.assertRaises(RuntimeError) as cm:
            M.ensure_running("a", timeout_s=1)
        self.assertIn("did not become ready", str(cm.exception))
        e = M.status()["models"][0]
        self.assertEqual(e["state"], "error")
        self.assertIn("did not become ready", e["error"])
        self.assertIsNone(M._RT["a"]["proc"])

    def test_server_exits_while_starting(self):
        M = self.M
        dies = lambda spec, port, dit: ([sys.executable, "-c", "raise SystemExit(3)"], os.getcwd(), dict(os.environ))
        M.REGISTRY["a"] = make_spec(M, "a", launch=dies)
        with self.assertRaises(RuntimeError):
            M.ensure_running("a", timeout_s=20)
        self.assertEqual(M.status()["models"][0]["state"], "error")

    def test_watchdog_marks_killed_server(self):
        M = self.M
        M.REGISTRY["a"] = make_spec(M, "a")
        M.ensure_running("a")
        proc = M._RT["a"]["proc"]
        os.killpg(proc.pid, 9)
        self.assertTrue(wait_for(lambda: M.status()["models"][0]["state"] == "error"))
        self.assertIn("stopped unexpectedly", M.status()["models"][0]["error"])

    def test_idle_stop(self):
        M = self.M
        M.REGISTRY["a"] = make_spec(M, "a")
        (Path(self.home) / "ai").mkdir()
        (Path(self.home) / "ai" / "settings.json").write_text(json.dumps({"idle_stop_min": 0.02}), encoding="utf-8")      # 1.2 s
        M.ensure_running("a")
        proc = M._RT["a"]["proc"]
        self.assertTrue(wait_for(lambda: proc.poll() is not None, timeout=15))
        # The watchdog sets state="stopped" right after terminating proc; wait for the state update too.
        self.assertTrue(wait_for(lambda: M.status()["models"][0]["state"] == "stopped", timeout=15))

    def test_idle_stop_waits_for_jobs(self):
        M = self.M
        M.REGISTRY["a"] = make_spec(M, "a")
        (Path(self.home) / "ai").mkdir()
        (Path(self.home) / "ai" / "settings.json").write_text(json.dumps({"idle_stop_min": 0.02}), encoding="utf-8")
        gate = __import__("threading").Event()
        M.register_runner("slow", lambda j, p: (gate.wait(10), {})[1])
        M.ensure_running("a")
        proc = M._RT["a"]["proc"]
        M.submit("slow", {})
        time.sleep(2.5)
        self.assertIsNone(proc.poll())
        M.touch("a")
        gate.set()
        self.assertTrue(wait_for(lambda: proc.poll() is not None, timeout=15))


class JobTests(Base):
    def test_order_progress_and_persist(self):
        M = self.M
        seen = []

        def runner(j, progress):
            progress(0.5, "halfway")
            seen.append(j["params"]["n"])
            return {"n": j["params"]["n"]}
        M.register_runner("t", runner)
        ids = [M.submit("t", {"n": i})["id"] for i in range(4)]
        self.assertTrue(wait_for(lambda: all(M.job(i)["state"] == "done" for i in ids)))
        self.assertEqual(seen, [0, 1, 2, 3])
        self.assertEqual(M.job(ids[0])["result"], {"n": 0})
        self.assertEqual(M.job(ids[0])["progress"], 1.0)
        on_disk = json.loads((Path(self.home) / "ai" / "jobs.json").read_text(encoding="utf-8"))
        self.assertEqual([j["id"] for j in on_disk], ids)
        self.assertEqual(M.jobs()[0]["id"], ids[-1])        # newest first

    def test_progress_updates_visible_while_running(self):
        M = self.M
        gate = __import__("threading").Event()

        def runner(j, progress):
            progress(0.4, "mid")
            gate.wait(10)
            return {}
        M.register_runner("t", runner)
        i = M.submit("t", {})["id"]
        self.assertTrue(wait_for(lambda: M.job(i)["progress"] == 0.4))
        self.assertEqual(M.job(i)["label"], "mid")
        gate.set()
        wait_for(lambda: M.job(i)["state"] == "done")

    def test_restart_requeues_running(self):
        M = self.M
        (Path(self.home) / "ai").mkdir()
        (Path(self.home) / "ai" / "jobs.json").write_text(json.dumps([
            {"id": "a", "kind": "t", "params": {}, "state": "running", "progress": 0.3},
            {"id": "b", "kind": "t", "params": {}, "state": "done", "progress": 1.0}]), encoding="utf-8")
        M._J["jobs"] = None
        self.assertEqual(M.job("a")["state"], "queued")
        self.assertEqual(M.job("b")["state"], "done")
        ran = []
        M.register_runner("t", lambda j, p: ran.append(j["id"]) or {})
        M.submit("t", {})
        self.assertTrue(wait_for(lambda: M.job("a")["state"] == "done"))
        self.assertEqual(ran[0], "a")

    def test_cancel_queued(self):
        M = self.M
        gate = __import__("threading").Event()
        M.register_runner("t", lambda j, p: gate.wait(10) and {})
        first = M.submit("t", {})["id"]
        wait_for(lambda: M.job(first)["state"] == "running")
        second = M.submit("t", {})["id"]
        self.assertEqual(M.cancel(second)["state"], "cancelled")
        gate.set()
        wait_for(lambda: M.job(first)["state"] == "done")
        self.assertEqual(M.job(second)["state"], "cancelled")

    def test_cancel_running(self):
        M = self.M

        def runner(j, p):
            while not M.cancelled(j["id"]):
                time.sleep(0.02)
            return {"stopped": True}
        M.register_runner("t", runner)
        i = M.submit("t", {})["id"]
        wait_for(lambda: M.job(i)["state"] == "running")
        self.assertTrue(M.cancel(i)["cancel_requested"])
        self.assertTrue(wait_for(lambda: M.job(i)["state"] == "cancelled"))

    def test_failed_runner_and_unknown_kind(self):
        M = self.M

        def boom(j, p):
            raise ValueError("bad input")
        M.register_runner("boom", boom)
        a = M.submit("boom", {})["id"]
        b = M.submit("nothing", {})["id"]
        self.assertTrue(wait_for(lambda: M.job(b)["state"] == "failed"))
        self.assertEqual(M.job(a)["state"], "failed")
        self.assertEqual(M.job(a)["error"], "bad input")          # the runner's own words, no exception name
        M.register_runner("ok", lambda j, p: {})
        c = M.submit("ok", {})["id"]
        self.assertTrue(wait_for(lambda: M.job(c)["state"] == "done"))        # the queue went on

    def test_file_trimmed_at_200(self):
        M = self.M
        M.register_runner("t", lambda j, p: {})
        first = [M.submit("t", {"i": i})["id"] for i in range(210)]
        self.assertTrue(wait_for(lambda: M.job(first[-1])["state"] == "done", timeout=30))
        M.submit("t", {})
        on_disk = json.loads((Path(self.home) / "ai" / "jobs.json").read_text(encoding="utf-8"))
        self.assertLessEqual(len(on_disk), 200)
        self.assertIsNone(M.job(first[0]))
        self.assertIsNotNone(M.job(first[-1]))


if __name__ == "__main__":
    unittest.main()


class ResumeTests(Base):
    def test_resume_runs_a_job_left_running_by_a_closed_app(self):
        M = self.M
        M.ai_dir().mkdir(parents=True, exist_ok=True)
        M.atomic.write_json(M._jobs_file(), [{"id": "restart1", "kind": "later", "params": {}, "state": "running",
                                              "progress": 0.4, "label": "Generating", "created_at": 1.0}])
        done = []
        M.register_runner("later", lambda job, progress: done.append(job["id"]) or {"ok": True})
        M.resume()
        import time as _t
        for _ in range(100):
            if M.job("restart1")["state"] == "done":
                break
            _t.sleep(0.05)
        self.assertEqual(done, ["restart1"])
        self.assertEqual(M.job("restart1")["state"], "done")
