"""AI Arranger HTTP routes in hypnomix/app/daw.py, with fake ai_models and ai_arranger modules (the real ones are
other pieces): status, job list and one job, install, stop, submit (202), bad kind, ValueError, cancel, REAPER 403."""
from __future__ import annotations

import sys
import types
import unittest
from unittest import mock

from tests import _isolate  # noqa: F401  (keeps the run away from the person's folders)

from hypnomix.app import daw as DW


class FakeModels(types.ModuleType):
    def __init__(self):
        super().__init__("hypnomix.app.ai_models")
        self.calls = []
        self.raise_value = None

    def _rec(self, name, *a):
        self.calls.append((name,) + a)
        if self.raise_value:
            raise ValueError(self.raise_value)

    def status(self):
        return {"models": [{"id": "ace-step-1.5", "state": "not_installed"}], "active": None, "free_ram_mb": 1, "free_disk_gb": 99.0, "idle_stop_min": 10}

    def install(self, model_id, *size):
        self._rec("install", model_id, *size)
        return {"id": model_id, "state": "installing"}

    def cancel_install(self, model_id):
        self._rec("cancel_install", model_id)
        return {"id": model_id}

    def remove(self, model_id):
        self._rec("remove", model_id)
        return {"id": model_id}

    def stop(self, model_id=None):
        self._rec("stop", model_id)
        return {"stopped": model_id or "ace-step-1.5"}

    def submit(self, kind, params):
        self._rec("submit", kind, params)
        return {"id": "j1", "kind": kind, "state": "queued"}

    def jobs(self, limit=50):
        return [{"id": "j1", "state": "running"}]

    def job(self, job_id):
        return {"id": job_id, "state": "done"} if job_id == "j1" else None

    def cancel(self, job_id):
        self._rec("cancel", job_id)
        return {"id": job_id, "state": "cancelled"}


class FakeArranger(types.ModuleType):
    def __init__(self):
        super().__init__("hypnomix.app.ai_arranger")
        self.registered = 0

    def register(self):
        self.registered += 1


class AiRoutesTests(unittest.TestCase):
    def setUp(self):
        self.models, self.arr = FakeModels(), FakeArranger()
        p = mock.patch.dict(sys.modules, {"hypnomix.app.ai_models": self.models, "hypnomix.app.ai_arranger": self.arr})
        p.start()
        self.addCleanup(p.stop)
        from hypnomix.app import daw as _daw          # runners register once per app run: start each test fresh
        _daw._AI_REGISTERED.clear()
        self.addCleanup(_daw._AI_REGISTERED.clear)
        import hypnomix.app as pkg
        for name, mod in (("ai_models", self.models), ("ai_arranger", self.arr)):
            q = mock.patch.object(pkg, name, mod, create=True)
            q.start()
            self.addCleanup(q.stop)

    def get(self, path, daw="live"):
        return DW.handle_get(path, {"daw": daw}, "tok")

    def post(self, path, body=None, daw="live"):
        b = dict(body or {})
        b["daw"] = daw
        return DW.handle_post(path, b)

    def test_models_jobs_and_one_job(self):
        code, body = self.get("/api/daw/ai/models")
        self.assertEqual(code, 200)
        self.assertEqual(body["models"][0]["state"], "not_installed")
        code, body = self.get("/api/daw/ai/jobs")
        self.assertEqual((code, body["jobs"][0]["id"]), (200, "j1"))
        self.assertEqual(self.get("/api/daw/ai/jobs/j1")[1]["state"], "done")
        self.assertEqual(self.get("/api/daw/ai/jobs/nope")[0], 404)

    def test_install_and_stop(self):
        code, body = self.post("/api/daw/ai/models/install", {"model": "ace-step-1.5"})
        self.assertEqual((code, body["state"]), (200, "installing"))
        self.assertEqual(self.models.calls[-1], ("install", "ace-step-1.5"))
        code, body = self.post("/api/daw/ai/models/stop", {})
        self.assertEqual(code, 200)
        self.assertEqual(self.models.calls[-1], ("stop", None))

    def test_submit_is_202_and_registers_the_runners(self):
        params = {"part": "bass", "count": 2}
        code, body = self.post("/api/daw/ai/jobs", {"kind": "add_part", "params": params})
        self.assertEqual(code, 202)
        self.assertEqual(body["id"], "j1")
        self.assertEqual(self.arr.registered, 1)
        self.assertEqual(self.models.calls[-1], ("submit", "add_part", params))
        code, _ = self.post("/api/daw/ai/jobs", {"kind": "redo_section", "params": {}})
        self.assertEqual(code, 202)

    def test_bad_kind_and_bad_params_are_400(self):
        for body in ({"kind": "remix", "params": {}}, {"params": {}}, {"kind": "add_part"}, {"kind": "add_part", "params": []}):
            code, out = self.post("/api/daw/ai/jobs", body)
            self.assertEqual(code, 400, body)
            self.assertFalse(out["ok"])
        self.assertFalse([c for c in self.models.calls if c[0] == "submit"])

    def test_value_error_from_the_modules_is_400_with_its_message(self):
        self.models.raise_value = "count must be 2 to 4"
        code, out = self.post("/api/daw/ai/jobs", {"kind": "add_part", "params": {"count": 9}})
        self.assertEqual((code, out["error"]), (400, "count must be 2 to 4"))
        code, out = self.post("/api/daw/ai/jobs/j1/cancel")
        self.assertEqual((code, out["error"]), (400, "count must be 2 to 4"))

    def test_cancel(self):
        code, body = self.post("/api/daw/ai/jobs/j1/cancel")
        self.assertEqual((code, body["state"]), (200, "cancelled"))
        self.assertEqual(self.models.calls[-1], ("cancel", "j1"))

    def test_reaper_is_403_on_every_route(self):
        for path in ("/api/daw/ai/models", "/api/daw/ai/jobs", "/api/daw/ai/jobs/j1"):
            code, body = self.get(path, daw="reaper")
            self.assertEqual(code, 403, path)
            self.assertEqual(body["disabled_for_daw"], "reaper")
        for path in ("/api/daw/ai/models/install", "/api/daw/ai/models/stop", "/api/daw/ai/jobs", "/api/daw/ai/jobs/j1/cancel"):
            code, body = self.post(path, {"kind": "add_part", "params": {}}, daw="reaper")
            self.assertEqual(code, 403, path)
        self.assertFalse(self.models.calls)

    def test_native_model_download_routes(self):
        self.assertEqual(DW.handle_post("/api/daw/ai/models/install", {"model": "ace-step-native", "size": "small"})[0], 200)
        self.assertEqual(DW.handle_post("/api/daw/ai/models/cancel-install", {"model": "ace-step-native"})[0], 200)
        self.assertEqual(DW.handle_post("/api/daw/ai/models/remove", {"model": "ace-step-native"})[0], 200)
        self.assertEqual(self.models.calls, [("install", "ace-step-native", "small"), ("cancel_install", "ace-step-native"),
                                             ("remove", "ace-step-native")])
        self.assertEqual(DW.handle_post("/api/daw/ai/models/remove", {})[0], 400)
        code, d = DW.handle_get("/api/daw/ai/models/licences", {}, "tok")[:2]
        self.assertEqual(code, 200)
        self.assertIn("Apache License", d["text"])

    def test_the_new_jobs_are_accepted(self):
        self.assertEqual(DW.handle_post("/api/daw/ai/jobs", {"kind": "remix_clip", "params": {}})[0], 202)
        code, d = DW.handle_post("/api/daw/ai/jobs", {"kind": "make_part", "params": {}})[:2]      # off in this version
        self.assertEqual(code, 400)
        self.assertIn("well enough yet", d["error"])
        with mock.patch("hypnomix.app.ace_native.PARTS", True):
            self.assertEqual(DW.handle_post("/api/daw/ai/jobs", {"kind": "make_part", "params": {}})[0], 202)


if __name__ == "__main__":
    unittest.main()
