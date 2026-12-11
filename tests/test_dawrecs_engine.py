"""The plug-in checklist's Apply and Undo against a REAL private HypnoMix Studio engine (silent dummy audio backend,
its own port and home folder; a Studio you have open is never touched). Skipped when the engine is not installed."""
import hashlib
import json
import os
import re
import signal
import subprocess
import tempfile
import unittest
import urllib.request
from pathlib import Path

from tests import _isolate
from hypnomix.app import dawrecs as RC
from hypnomix.app import dawreview as DR

PORT = int(os.environ.get("HYPNOMIX_RECS_TEST_PORT", "47957"))
ENGINE = str(_isolate.real_engine_binary() or "")       # opt in: HYPNOMIX_TEST_ENGINE=/path/to/hypnomix-engine


class Private:
    """The two things dawreview asks of an engine: connected() and call()."""

    def __init__(self, session, home):
        env = dict(os.environ, HOME=str(home))
        self.p = subprocess.Popen([ENGINE, "--port", str(PORT), "--no-websockets", "-b", "None (Dummy)", "-n",
                                   "--parent-pid", str(os.getpid()), str(session)], stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, env=env, text=True, encoding="utf-8", start_new_session=True)
        for line in self.p.stdout:
            if "READY" in line:
                break
            if "ERROR" in line:
                raise RuntimeError(line)
        self.call("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})

    def connected(self):
        return self.p.poll() is None

    def call(self, method, params=None, timeout=60):
        b = {"jsonrpc": "2.0", "id": 1, "method": method}
        if params is not None:
            b["params"] = params
        rq = urllib.request.Request(f"http://127.0.0.1:{PORT}/mcp", json.dumps(b).encode(), {"Content-Type": "application/json"})
        msg = json.loads(urllib.request.urlopen(rq, timeout=timeout).read())
        if msg.get("error"):
            raise RuntimeError(str(msg["error"].get("message") or msg["error"]))
        return msg.get("result")

    def close(self):
        try:
            os.killpg(self.p.pid, signal.SIGTERM)
            self.p.wait(30)
        except Exception:
            try:
                os.killpg(self.p.pid, signal.SIGKILL)
            except Exception:
                pass


class Srv:
    @staticmethod
    def scan_dir(raw):
        return Path(raw)


@unittest.skipUnless(ENGINE and Path(ENGINE).exists(), _isolate.NO_ENGINE)
class RealEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.mkdtemp()
        cls.sess = Path(cls.td) / "Demo"
        (Path(cls.td) / "home").mkdir()
        cls.eng = Private(cls.sess, Path(cls.td) / "home")
        cls._real = DR._engine
        DR._engine = lambda: cls.eng
        T = lambda n, **a: DR._tool(cls.eng, n, a, timeout=60)
        cls.T = staticmethod(T)
        for name in ("Lead Vocal", "Bass"):
            T("tracks_add", type="audio", count=1, name=name)
        T("session_save")
        cls.file = cls.sess / "Demo.ardour"
        cls.scan = Path(cls.td) / "scan"
        cls.scan.mkdir()
        (cls.scan / "findings.json").write_text(json.dumps({"set": str(cls.file), "notes": [], "findings": [
            dict(id="1", track="Bass", tool="qc", problem="the bass sounds thin and dull")]}), encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        DR._engine = cls._real
        cls.eng.close()

    def sha(self):
        return hashlib.sha256(self.file.read_bytes()).hexdigest()

    def chain(self, name):
        tr = next(t for t in self.T("tracks_list", includeHidden=False)["tracks"] if t["name"] == name)
        return [str(x.get("name")) for x in self.T("track_get_info", id=str(tr["id"])).get("plugins") or []]

    def test_apply_and_undo_on_a_real_engine(self):
        before = self.sha()
        snaps0 = sorted(p.name for p in self.sess.glob("*.ardour"))
        out = RC.apply(Srv, {"dir": str(self.scan), "unchecked": [dict(track="Bass", id="hypnomix-saturator")]})
        self.assertTrue(out["applied"], out)
        added = [(a["track"], a["id"]) for a in out["added"]]
        self.assertIn(("Lead Vocal", "hypnomix-deesser"), added)
        self.assertNotIn(("Bass", "hypnomix-saturator"), added)                   # unticked: never goes in
        self.assertTrue(out["snapshot"])
        self.assertEqual([s["reason"] for s in out["skipped"]], [], out["skipped"])
        tr = next(t for t in self.T("tracks_list", includeHidden=False)["tracks"] if t["name"] == "Lead Vocal")
        info = self.T("track_get_info", id=str(tr["id"])).get("plugins") or []
        self.assertTrue(all(x["preFader"] and not x["postFader"] for x in info), info)          # before the fader
        desc = self.T("plugin_get_description", id=str(tr["id"]), pluginIndex=1)
        rng = next(p for p in desc["parameters"] if p["label"] == "Range")
        self.assertEqual(rng["currentValue"], 6)                                               # the gentle setting went in
        lead = self.chain("Lead Vocal")
        self.assertTrue(lead.index(next(n for n in lead if "ompressor" in n)) < lead.index(next(n for n in lead if "e-ess" in n)), lead)
        self.assertFalse([n for n in self.chain("Bass") if "aturator" in n])
        self.assertTrue(any("imiter" in n for n in self.chain("Master")))
        self.assertEqual(self.sha(), before)                                       # the file on disk is as it was until a save
        self.assertGreater(len(sorted(p.name for p in self.sess.glob("*.ardour"))), len(snaps0))   # the backup snapshot
        u = RC.undo(Srv, {"dir": str(self.scan)})
        self.assertEqual(u.get("errors") or [], [])
        for t in ("Lead Vocal", "Bass", "Master"):
            self.assertFalse([n for n in self.chain(t) if re.search(r"ompressor|e-ess|imiter|aturator", n)], (t, self.chain(t)))
        self.assertEqual(self.sha(), before)
        out = RC.apply(Srv, {"dir": str(self.scan), "unchecked": []})                         # ticked again: now it goes in, in order
        bass = self.chain("Bass")
        self.assertLess(next(i for i, n in enumerate(bass) if "aturator" in n), next(i for i, n in enumerate(bass) if "ompressor" in n), bass)
        RC.undo(Srv, {"dir": str(self.scan)})
        self.assertEqual(self.chain("Bass"), [])
        self.assertEqual(self.sha(), before)


if __name__ == "__main__":
    unittest.main()
