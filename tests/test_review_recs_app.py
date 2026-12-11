"""The plug-in checklist in the standalone app's review (Live and REAPER songs): advice, ticks kept per scan, and an
Apply that only writes the ticked list into the handoff folder."""
import hashlib
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from tests.test_app import call

RPP = ('<REAPER_PROJECT 0.1\n  <TRACK\n    NAME "Lead Vocal"\n  >\n  <TRACK\n    NAME "Bass"\n  >\n'
       '  <MASTERFXLIST\n    SHOW 0\n  >\n>\n')


class ReviewChecklist(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        os.environ["HYPNOMIX_APP_HOME"] = cls.td.name
        from hypnomix.app import server as S
        cls.S = S
        cls.song = Path(cls.td.name) / "Song.rpp"
        cls.song.write_text(RPP, encoding="utf-8")
        cls.digest = hashlib.sha256(cls.song.read_bytes()).hexdigest()
        d = Path(cls.td.name) / "scan" / "Song"
        d.mkdir(parents=True)
        findings = [dict(id="m1", tool="qc", kind="tone", severity="low", track="Bass", where="", problem="the bass sounds thin",
                         fix="", applies="info")]
        (d / "findings.json").write_text(json.dumps(dict(set=str(cls.song), findings=findings, notes=[])), encoding="utf-8")
        cls.dir = str(d)
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(0))
        port = cls.srv.server_address[1]
        cls.srv.RequestHandlerClass = S.make_handler(port)
        cls.base = f"http://127.0.0.1:{port}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.td.cleanup()
        os.environ.pop("HYPNOMIX_APP_HOME", None)

    def post(self, path, **body):
        code, out, _ = call(self.base, path, dict(dir=self.dir, **body), token=self.S.TOKEN)
        return code, out

    def recs(self):
        return self.S.review_payload(Path(self.dir))["recs"]

    def test_the_review_carries_the_checklist_all_ticked(self):
        r = self.recs()
        by = {c["track"]: [p["id"] for p in c["plugins"]] for c in r["tracks"]}
        self.assertIn("hypnomix-deesser", by["Lead Vocal"])
        self.assertIn("hypnomix-saturator", by["Bass"])              # the thin-bass finding
        self.assertEqual([p["id"] for p in r["master"]["plugins"]], ["hypnomix-limiter"])
        self.assertTrue(all(p["checked"] for c in r["tracks"] + [r["master"]] for p in c["plugins"]))
        self.assertIsNone(self.S.review_payload(Path(self.dir), light=True).get("recs"))

    def test_ticks_are_kept_and_apply_writes_only_the_list(self):
        code, out = self.post("/api/recs-save", unchecked=[dict(track="Bass", id="hypnomix-saturator")])
        self.assertEqual(code, 200)
        bass = next(c for c in self.recs()["tracks"] if c["track"] == "Bass")
        self.assertFalse(next(p for p in bass["plugins"] if p["id"] == "hypnomix-saturator")["checked"])
        code, out = self.post("/api/recs-apply")
        self.assertEqual(code, 200)
        h = Path(self.dir) / "handoff"
        data = json.loads((h / "plugins-to-add.json").read_text(encoding="utf-8"))
        ids = [(r["track"], r["id"]) for r in data["ticked"]]
        self.assertNotIn(("Bass", "hypnomix-saturator"), ids)
        self.assertIn(("Lead Vocal", "hypnomix-deesser"), ids)
        self.assertEqual(out["count"], len(ids))
        self.assertIn("Lead Vocal", (h / "PLUGINS-TO-ADD.md").read_text(encoding="utf-8"))
        self.assertEqual(hashlib.sha256(self.song.read_bytes()).hexdigest(), self.digest)    # the song is untouched
        self.assertEqual(self.post("/api/recs-save", unchecked="x")[0], 400)

    def test_the_page_draws_and_wires_it(self):
        js = (Path(self.S.__file__).parent / "review.js").read_text(encoding="utf-8")
        for needle in ("recsListHTML(R)", "/api/recs-save", "/api/recs-apply", "Tick all", "Untick all", "data-recsapply"):
            self.assertIn(needle, js)


if __name__ == "__main__":
    unittest.main()
