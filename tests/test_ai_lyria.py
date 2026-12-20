"""AI Arranger cloud engine (hypnomix/app/ai_lyria.py), against a fake Gemini/Lyria server. No real network."""
from __future__ import annotations

import importlib.util
import json
import os
import stat
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from tests import _isolate  # noqa: F401

SR = 48000
KEY = "AIzaSyTESTKEY0123456789abcdefWXYZ"

_spec = importlib.util.spec_from_file_location("fake_lyria_server", Path(__file__).parent / "fixtures" / "fake_lyria_server.py")
FL = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(FL)


class Env(unittest.TestCase):
    def setUp(self):
        from hypnomix.app import ai_arranger, ai_lyria
        from hypnomix.core import paths
        self.A, self.L, self.paths = ai_arranger, ai_lyria, paths
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self._env = {k: os.environ.get(k) for k in ("HYPNOMIX_HOME", "HYPNOMIX_LYRIA_BASE")}
        os.environ["HYPNOMIX_HOME"] = str(self.dir / "home")
        self._home = paths.HOME
        paths.HOME = self.dir / "home"
        self._poll, self._inline = ai_lyria.POLL_S, ai_lyria.INLINE_MAX_BYTES
        ai_lyria.POLL_S = 0.01
        self.fake = FL.FakeLyria(KEY)
        os.environ["HYPNOMIX_LYRIA_BASE"] = self.fake.url
        self.cancel_after = None
        outer = self
        mod = types.ModuleType("hypnomix.app.ai_models")
        mod.ensure_running = lambda *a, **k: (_ for _ in ()).throw(AssertionError("ACE must not start"))
        mod.touch = lambda mid: None
        mod.register_runner = lambda kind, fn: None

        def cancelled(job_id):
            if outer.cancel_after is None:
                return False
            outer.cancel_after -= 1
            return outer.cancel_after < 0
        mod.cancelled = cancelled
        import hypnomix.app
        self._saved = sys.modules.get("hypnomix.app.ai_models")
        sys.modules["hypnomix.app.ai_models"] = mod
        self._attr = getattr(hypnomix.app, "ai_models", None)
        hypnomix.app.ai_models = mod

    def tearDown(self):
        import hypnomix.app
        if self._saved is None:
            sys.modules.pop("hypnomix.app.ai_models", None)
        else:
            sys.modules["hypnomix.app.ai_models"] = self._saved
        if self._attr is None:
            if hasattr(hypnomix.app, "ai_models"):
                del hypnomix.app.ai_models
        else:
            hypnomix.app.ai_models = self._attr
        self.L.POLL_S, self.L.INLINE_MAX_BYTES = self._poll, self._inline
        self.paths.HOME = self._home
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.fake.close()
        self.tmp.cleanup()

    def clip(self, secs=8.0, seed=1):
        y = (0.15 * np.random.RandomState(seed).randn(int(secs * SR))).astype(np.float32)
        p = self.dir / "ctx.wav"
        sf.write(str(p), y, SR, subtype="PCM_16")
        return y, {"path": str(p), "position_s": 0.0, "source_offset_s": 0.0, "length_s": secs, "gain_db": 0.0, "muted": False}

    def job(self, params, jid="j1"):
        return {"id": jid, "kind": "x", "params": params}

    def prog(self):
        return lambda f, m: None

    def add_params(self, **kw):
        _, src = self.clip()
        p = {"engine": "lyria-4", "part": "synth", "count": 2, "start_s": 0.0, "end_s": 8.0, "sources": [src],
             "caption": "warm pad", "bpm": 120, "key": "C major", "session_dir": str(self.dir / "sess")}
        p.update(kw)
        return p


class KeyTests(Env):
    def test_set_status_clear(self):
        self.assertEqual(self.L.key_status(), {"set": False, "hint": None})
        st = self.L.set_key("  " + KEY + "\n")
        self.assertEqual(st, {"set": True, "hint": "…" + KEY[-4:]})
        self.assertNotIn(KEY, json.dumps(st))
        f = self.dir / "home" / "ai" / "lyria-key"
        if os.name != "nt":  # Windows has no POSIX modes
            self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)
        self.assertEqual(self.L.get_key(), KEY)
        self.assertEqual(self.L.clear_key(), {"set": False, "hint": None})
        self.assertFalse(f.exists())

    def test_invalid_keys_rejected(self):
        for bad in ("", "short", "has a space in it but is long enough", None):
            with self.assertRaises(ValueError) as c:
                self.L.set_key(bad)
            self.assertEqual(str(c.exception), "That doesn't look like a Gemini API key.")
        self.assertFalse(self.L.key_status()["set"])


class AddPartTests(Env):
    def setUp(self):
        super().setUp()
        self.L.set_key(KEY)

    def test_end_to_end(self):
        y, _ = self.clip()
        p = self.add_params()
        r = self.A.add_part(self.job(p), self.prog())
        self.assertEqual(len(r["variants"]), 2)
        self.assertEqual((r["engine"], r["model"], r["requests"], r["cost_usd"]), ("lyria-4", "lyria-4", 4, 0.4))
        posts = [e for e in self.fake.log if e["path"] == "/v1beta/interactions"]
        self.assertEqual(len(posts), 4)
        first, second = posts[0]["body"], posts[1]["body"]
        self.assertEqual(posts[0]["revision"], "2026-05-20")
        self.assertEqual(first["response_format"], {"type": "audio", "mime_type": "audio/wav"})
        self.assertTrue(first["background"])
        txt = first["input"][0]["text"]
        self.assertIn("Add a synth part to this instrumental: warm pad.", txt)
        self.assertIn("120 BPM", txt)
        self.assertIn("C major", txt)
        self.assertEqual(first["input"][1]["type"], "audio")
        self.assertNotIn("previous_interaction_id", first)
        self.assertTrue(second["previous_interaction_id"].startswith("int-"))
        self.assertIn("Isolate the synth", second["input"])
        v = r["variants"][0]
        self.assertEqual(v["name"], "Synth (Lyria 1)")
        out, sr = sf.read(v["path"], dtype="float32", always_2d=True)
        self.assertEqual((sr, out.shape[0]), (SR, 8 * SR))
        want = FL.sine(8 * SR)
        n = 8 * SR - int(0.05 * SR)          # the last 20 ms moved out of the end
        self.assertLess(float(np.max(np.abs(out[:n, 0] - want[:n]))), 0.01)
        self.assertEqual(self.dir.joinpath("home", "ai", "work", "j1").exists(), False)

    def test_align_removes_shift(self):
        y, _ = self.clip(3.0)
        d = int(0.02 * SR)
        late = np.concatenate([np.zeros((d,)), y])[:y.shape[0]]
        out, lag = self.L._align(y, late, SR)
        self.assertLessEqual(abs(lag - d), 3)
        self.assertLess(float(np.max(np.abs(out[:-d] - y[:-d]))), 0.05)

    def test_inline_vs_files_api(self):
        self.A.add_part(self.job(self.add_params(count=2)), self.prog())
        self.assertFalse([e for e in self.fake.log if e.get("upload")])
        inline = [e["body"]["input"][1] for e in self.fake.log if e["path"] == "/v1beta/interactions" and
                  isinstance(e["body"]["input"], list)]
        self.assertTrue(all("data" in b for b in inline))
        self.fake.log.clear()
        self.L.INLINE_MAX_BYTES = 1000
        self.A.add_part(self.job(self.add_params(count=2), "j2"), self.prog())
        ups = [e for e in self.fake.log if e.get("upload")]
        self.assertEqual(len(ups), 2)          # one upload (start + finalize) for both variants
        self.assertEqual(ups[1]["command"], "upload, finalize")
        big = [e["body"]["input"][1] for e in self.fake.log if e["path"] == "/v1beta/interactions" and
               isinstance(e["body"]["input"], list)]
        self.assertTrue(all("uri" in b and "data" not in b for b in big))

    def test_vocal_part_sends_the_lyrics(self):
        self.A.add_part(self.job(self.add_params(part="vocals", lyrics="hold on to me", count=2), "jv"), self.prog())
        first = [e["body"]["input"][0]["text"] for e in self.fake.log if e["path"] == "/v1beta/interactions" and
                 isinstance(e["body"]["input"], list)]
        self.assertTrue(first and all("Sing these lyrics: hold on to me" in t for t in first))

    def test_validation(self):
        for kw in ({"part": "kazoo"}, {"count": 9}, {"end_s": 1.0}, {"end_s": 400.0, "start_s": 0.0}, {"sources": []}):
            with self.assertRaises(ValueError, msg=str(kw)):
                self.A.add_part(self.job(self.add_params(**kw)), self.prog())
        with self.assertRaises(ValueError) as c:
            self.A.add_part(self.job(self.add_params(end_s=1.0)), self.prog())
        self.assertIn("3 seconds to 5 minutes", str(c.exception))
        self.assertFalse(self.fake.log)

    def test_prohibited_content(self):
        with self.assertRaises(RuntimeError) as c:
            self.A.add_part(self.job(self.add_params(caption="VOCALS")), self.prog())
        self.assertIn("only accepts instrumental audio", str(c.exception))
        self.assertNotIn("billed", str(c.exception))

    def test_bad_key_and_billing(self):
        self.L.set_key("x" * 30)
        with self.assertRaises(RuntimeError) as c:
            self.A.add_part(self.job(self.add_params()), self.prog())
        self.assertEqual(str(c.exception), "Google did not accept your Gemini API key. Check it in the AI Arranger.")
        self.L.set_key(KEY)
        self.fake.billing_error = True
        with self.assertRaises(RuntimeError) as c:
            self.A.add_part(self.job(self.add_params()), self.prog())
        self.assertIn("billing turned on", str(c.exception))

    def test_background_failure_mentions_billed_requests(self):
        # first interaction completes, then the service starts failing the second request
        orig = self.fake.make
        state = {"n": 0}

        def make(body, texts):
            state["n"] += 1
            if state["n"] == 2:
                self.fake.fail_status = {"code": "safety", "message": "no"}
            return orig(body, texts)
        self.fake.make = make
        with self.assertRaises(RuntimeError) as c:
            self.A.add_part(self.job(self.add_params()), self.prog())
        self.assertIn("Google declined this request (safety)", str(c.exception))

    def test_no_key(self):
        self.L.clear_key()
        with self.assertRaises(RuntimeError) as c:
            self.A.add_part(self.job(self.add_params()), self.prog())
        self.assertEqual(str(c.exception), "Add your Gemini API key first (AI Arranger → Engine → Google Lyria 4).")
        self.assertFalse(self.fake.log)

    def test_cancel_mid_poll(self):
        self.fake.polls_pending = 50
        self.cancel_after = 3
        r = self.A.add_part(self.job(self.add_params()), self.prog())
        self.assertTrue(r["cancelled"])
        self.assertEqual(r["variants"], [])
        self.assertEqual(len([e for e in self.fake.log if e["path"] == "/v1beta/interactions"]), 1)

    def test_key_never_leaks(self):
        p = self.add_params()
        r = self.A.add_part(self.job(p), self.prog())
        blob = json.dumps([p, r, self.fake.log], default=str)
        self.assertNotIn(KEY, blob)
        self.L.set_key("y" * 30)
        with self.assertRaises(RuntimeError) as c:
            self.A.add_part(self.job(self.add_params()), self.prog())
        self.assertNotIn("y" * 30, str(c.exception))

    def test_dispatch_rules(self):
        with self.assertRaises(ValueError) as c:
            self.A.add_part(self.job(self.add_params(engine="nope")), self.prog())
        self.assertEqual(str(c.exception), "Unknown AI engine.")
        with self.assertRaises(ValueError):
            self.A.redo_section(self.job({"engine": "nope", "count": 2}), self.prog())
        with mock.patch.object(self.L, "add_part", return_value={"ok": 1}) as m:
            self.assertEqual(self.A.add_part(self.job(self.add_params()), self.prog()), {"ok": 1})
            self.assertEqual(m.call_count, 1)


class RedoTests(Env):
    def setUp(self):
        super().setUp()
        self.L.set_key(KEY)

    def test_redo(self):
        y, src = self.clip(30.0)
        p = {"engine": "lyria-4", "count": 2, "start_s": 12.0, "end_s": 20.0, "source": src, "track_name": "Lead",
             "caption": "busier", "session_dir": str(self.dir / "sess")}
        r = self.A.redo_section(self.job(p), self.prog())
        self.assertEqual((r["requests"], r["cost_usd"], r["engine"]), (2, 0.2, "lyria-4"))
        posts = [e for e in self.fake.log if e["path"] == "/v1beta/interactions"]
        self.assertEqual(len(posts), 2)
        self.assertNotIn("previous_interaction_id", posts[0]["body"])
        t = posts[0]["body"]["input"][0]["text"]
        self.assertIn("Between 0:10 and 0:18, play a new version of this part: busier.", t)
        self.assertIn("Keep everything before 0:10 and after 0:18 identical", t)
        v = r["variants"][0]
        self.assertEqual(v["name"], "Lead (Lyria redo 1)")
        out, _ = sf.read(v["path"], dtype="float32", always_2d=True)
        self.assertEqual(out.shape[0], 8 * SR)
        want = y[12 * SR:20 * SR] + FL.sine(30 * SR + 0)[10 * SR:18 * SR]
        n = 8 * SR - int(0.05 * SR)
        self.assertLess(float(np.max(np.abs(out[:n, 0] - want[:n]))), 0.02)


class RouteTests(unittest.TestCase):
    def setUp(self):
        from hypnomix.core import paths
        self.paths = paths
        self.tmp = tempfile.TemporaryDirectory()
        self._home = paths.HOME
        paths.HOME = Path(self.tmp.name)
        self.models = types.ModuleType("hypnomix.app.ai_models")
        self.models.submit = lambda kind, params: {"id": "j1"}
        p = mock.patch.dict(sys.modules, {"hypnomix.app.ai_models": self.models})
        p.start()
        self.addCleanup(p.stop)
        import hypnomix.app as pkg
        q = mock.patch.object(pkg, "ai_models", self.models, create=True)
        q.start()
        self.addCleanup(q.stop)

    def tearDown(self):
        self.paths.HOME = self._home
        self.tmp.cleanup()

    def get(self, path, daw="live"):
        from hypnomix.app import daw as DW
        return DW.handle_get(path, {"daw": daw}, "tok")

    def post(self, path, body=None, daw="live"):
        from hypnomix.app import daw as DW
        return DW.handle_post(path, dict(body or {}, daw=daw))

    def test_key_routes(self):
        self.assertEqual(self.get("/api/daw/ai/lyria/key"), (200, {"set": False, "hint": None}))
        code, body = self.post("/api/daw/ai/lyria/key", {"key": KEY})
        self.assertEqual((code, body["set"], body["hint"]), (200, True, "…" + KEY[-4:]))
        self.assertNotIn(KEY, json.dumps(self.get("/api/daw/ai/lyria/key")[1]))
        code, body = self.post("/api/daw/ai/lyria/key", {"key": "bad"})
        self.assertEqual((code, body["error"]), (400, "That doesn't look like a Gemini API key."))
        self.assertEqual(self.post("/api/daw/ai/lyria/key/delete")[1], {"set": False, "hint": None})

    def test_reaper_refused(self):
        self.assertEqual(self.get("/api/daw/ai/lyria/key", daw="reaper")[0], 403)
        self.assertEqual(self.post("/api/daw/ai/lyria/key", {"key": KEY}, daw="reaper")[0], 403)
        self.assertEqual(self.post("/api/daw/ai/lyria/key/delete", daw="reaper")[0], 403)
        self.assertFalse((Path(self.tmp.name) / "ai" / "lyria-key").exists())

    def test_key_in_job_params_rejected(self):
        self.post("/api/daw/ai/lyria/key", {"key": KEY})
        for params in ({"api_key": KEY}, {"key": KEY}, {"caption": "x " + KEY}, {"sources": [{"note": KEY}]},
                       {"key": "AIzaSyFakeFakeFakeFakeFakeFake"}):
            code, body = self.post("/api/daw/ai/jobs", {"kind": "add_part", "params": dict(params, engine="lyria-4")})
            self.assertEqual(code, 400, params)
            self.assertNotIn(KEY, json.dumps(body))

    def test_musical_key_is_not_a_secret(self):
        from hypnomix.app import daw
        self.post("/api/daw/ai/lyria/key", {"key": KEY})
        self.assertFalse(daw._ai_params_hold_secret({"engine": "lyria-4", "key": "C major", "bpm": 106}))
        self.assertFalse(daw._ai_params_hold_secret({"engine": "lyria-4", "key": None}))


if __name__ == "__main__":
    unittest.main()
