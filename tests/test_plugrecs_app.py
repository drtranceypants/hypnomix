"""The first pass's plug-in advice: the two new steps and the plugrecs.json the Review page carries."""
import json
import tempfile
import unittest
from pathlib import Path

from tests import _isolate  # noqa: F401  (keeps the run away from the person's own folders)
from hypnomix.app import server as S


def names(steps):
    return [s[0] for s in steps]


class Steps(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.d = self.t / "scan"

    def test_live_set_with_devices(self):
        src = self.t / "a.als"
        src.write_bytes(b"")
        steps = S.scan_steps(src, self.d, {"devices": True}, False)
        n = names(steps)
        self.assertEqual(n[1], "Listing your plug-ins")
        self.assertEqual(steps[1][1:], (["plugins", "--save"], False))
        self.assertEqual(n[-1], "Recommending plug-ins for each track and Main")
        self.assertFalse(steps[-1][2])
        self.assertLess(n.index("A copy of the set with the HypnoMix devices on every track"), len(n) - 1)
        # the flag is decided when the step runs: only when the copy with the devices was written
        S.JOB["log"] = ["$ hypnomix probe insert a.als", "wrote a (probes).als"]
        self.assertEqual(steps[-1][1](), [("Recommending plug-ins for each track and Main",
                                           ["plugrecs", str(src), "--scan", str(self.d), "--with-defaults"], False)])
        S.JOB["log"] = ["$ hypnomix probe insert a.als", "(A copy of the set with the HypnoMix devices on every track: exit code 2)"]
        self.assertEqual(steps[-1][1]()[0][1], ["plugrecs", str(src), "--scan", str(self.d)])
        S.JOB["log"] = []

    def test_reaper_project_with_devices(self):
        src = self.t / "a.rpp"
        src.write_bytes(b"")
        steps = S.scan_steps(src, self.d, {"devices": True}, False)
        n = names(steps)
        i = n.index("A copy of the project with the HypnoMix plug-ins on every track")
        self.assertEqual(steps[i][1], ["reaper", "probes", "insert", str(src)])
        self.assertLess(i, len(n) - 1)
        S.JOB["log"] = []
        self.assertEqual(steps[-1][1]()[0][1], ["plugrecs", str(src), "--scan", str(self.d), "--with-defaults"])
        S.JOB["log"] = ["(A copy of the project with the HypnoMix plug-ins on every track: exit code 1)"]
        self.assertNotIn("--with-defaults", steps[-1][1]()[0][1])
        S.JOB["log"] = []

    def test_a_rescan_removes_the_earlier_advice(self):
        src = self.t / "c.als"
        src.write_bytes(b"")
        self.d.mkdir()
        (self.d / "plugrecs.json").write_text("{}", encoding="utf-8")
        (self.d / "PLUGRECS.md").write_text("old", encoding="utf-8")
        steps = S.scan_steps(src, self.d, {}, False)
        self.assertEqual(steps[0][0], "Getting ready")
        steps[0][1]()
        self.assertFalse((self.d / "plugrecs.json").exists())
        self.assertFalse((self.d / "PLUGRECS.md").exists())

    def test_no_defaults_flag_without_devices(self):
        for ext in (".als", ".rpp"):
            src = self.t / ("b" + ext)
            src.write_bytes(b"")
            steps = S.scan_steps(src, self.d, {}, False)
            self.assertNotIn("--with-defaults", steps[-1][1])
            self.assertEqual(len(names(steps)), len(names(S.scan_steps(src, self.d, {"devices": True}, False))) - 1)

    def test_studio_session_folder(self):
        sess = self.t / "Song"
        sess.mkdir()
        (sess / "Song.ardour").write_text("<Session/>", encoding="utf-8")
        steps = S.scan_steps(sess, self.d, {"devices": True}, False)
        n = names(steps)
        self.assertIn("Listing your plug-ins", n)
        i = n.index("A copy of the session with the HypnoMix plug-ins on every track")
        self.assertEqual(steps[i][1], ["studiodefaults", str(sess)])
        self.assertLess(i, len(n) - 1)
        self.assertTrue(callable(steps[-1][1]))         # --with-defaults only once the copy was really written
        self.assertEqual(steps[-1][1]()[0][1], ["plugrecs", str(sess), "--scan", str(self.d), "--with-defaults"])
        self.assertEqual(n[-1], "Recommending plug-ins for each track and Main")

        steps_off = S.scan_steps(sess, self.d, {"devices": False}, False)
        n_off = names(steps_off)
        self.assertFalse([x for x in n_off if x.startswith("A copy of")])
        self.assertNotIn("--with-defaults", steps_off[-1][1])

    def test_folder_of_recordings_gets_neither(self):
        rec = self.t / "takes"
        rec.mkdir()
        (rec / "v.wav").write_bytes(b"")
        n = names(S.scan_steps(rec, self.d, {"devices": True}, False))
        self.assertNotIn("Listing your plug-ins", n)
        self.assertFalse([x for x in n if x.startswith("Recommending")])


class Payload(unittest.TestCase):
    def test_plugrecs_of(self):
        d = Path(tempfile.mkdtemp())
        self.assertIsNone(S.plugrecs_of(d))
        (d / "plugrecs.json").write_text("{not json", encoding="utf-8")
        self.assertIsNone(S.plugrecs_of(d))
        (d / "plugrecs.json").write_text("[1]", encoding="utf-8")
        self.assertIsNone(S.plugrecs_of(d))
        fake = {"version": 1, "nothing_more": False, "tracks": [{"track": "Vox", "role": "lead vocal", "kind": "audio", "has": [], "recs": []}]}
        (d / "plugrecs.json").write_text(json.dumps(fake), encoding="utf-8")
        self.assertEqual(S.plugrecs_of(d), fake)

    def test_plugrecs_of_keeps_only_what_the_page_can_draw(self):
        d = Path(tempfile.mkdtemp())
        good = {"job": "eq", "label": "EQ", "why": "w", "installed": [{"name": "A"}], "stock": "S", "store": {"id": "i", "name": "n"}}
        odd = {"version": 1, "tracks": [None, "x", {"track": "T1", "recs": "many"}, {"track": "T2", "recs": [
            None, dict(good), dict(good, installed="A", store="i"), dict(good, installed=[None, {"name": "B"}])]}]}
        (d / "plugrecs.json").write_text(json.dumps(odd), encoding="utf-8")
        v = S.plugrecs_of(d)
        self.assertEqual([t["track"] for t in v["tracks"]], ["T2"])
        recs = v["tracks"][0]["recs"]
        self.assertEqual(len(recs), 3)
        self.assertEqual(recs[0], good)
        self.assertEqual((recs[1]["installed"], recs[1]["store"]), ([], None))
        self.assertEqual(recs[2]["installed"], [{"name": "B"}])

    def test_the_page_guards_the_advice_section(self):
        js = (Path(S.__file__).parent / "review.js").read_text(encoding="utf-8")
        self.assertIn("try { return plugrecsDraw(R, P); } catch (e) { return ''; }", js)

    def test_review_payload_carries_it(self):
        d = Path(tempfile.mkdtemp())
        (d / "findings.json").write_text(json.dumps({"set": "", "findings": [], "notes": []}), encoding="utf-8")
        self.assertIsNone(S.review_payload(d)["plugrecs"])
        (d / "plugrecs.json").write_text("garbage", encoding="utf-8")
        self.assertIsNone(S.review_payload(d)["plugrecs"])
        fake = {"version": 1, "nothing_more": True, "tracks": []}
        (d / "plugrecs.json").write_text(json.dumps(fake), encoding="utf-8")
        self.assertEqual(S.review_payload(d)["plugrecs"], fake)


if __name__ == "__main__":
    unittest.main()
