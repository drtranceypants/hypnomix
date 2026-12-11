"""Quick Mix & Master: the plug-in checklist (hypnomix/app/dawrecs.py): the recommendations on the scan's findings,
the cleared ticks kept per scan folder, Apply adding only the ticked plug-ins in signal-flow order, and Undo."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import dawrecs as RC
from hypnomix.app import dawreview as DR
from hypnomix.app import server as SV
from tests.test_dawreview_groups import make_studio_session


class FakeStudio:
    """Just enough of the engine's tools for Apply and Undo; every call is kept."""

    def __init__(self, session):
        self.session = str(session)
        self.calls = []
        self.plugins = {"t-harm": [], "t-bass": [], "t-keys": [], "t-drums": [], "t-master": []}
        self.fail = set()

    def connected(self):
        return True

    def call(self, method, params=None, timeout=8.0):
        name, a = params["name"], params.get("arguments", {})
        self.calls.append((name, a))
        if name in self.fail:
            return {"isError": True, "content": [{"text": f"{name} failed"}]}
        out = {}
        if name == "tracks_list":
            out = dict(tracks=[dict(id=k, name=n, isMaster=(k == "t-master")) for k, n in
                               (("t-harm", "Harm"), ("t-keys", "Keys"), ("t-bass", "Bass"), ("t-drums", "Drums"),
                                ("t-master", "Master"))])
        elif name == "track_get_info":
            out = dict(plugins=[dict(index=i, name=n, uniqueId=u) for i, (n, u) in enumerate(self.plugins[a["id"]])])
        elif name == "plugin_add_by_plugin_id":
            pid = a["pluginId"]
            self.plugins[a["id"]].append((pid.split(":", 1)[1], pid.split(":", 1)[1]))
            out = dict(pluginIndex=len(self.plugins[a["id"]]) - 1)
        elif name == "plugin_get_description":
            out = dict(parameters=[dict(index=i, label=l, isInput=True, lower=lo, upper=hi) for i, (l, lo, hi) in enumerate(
                [("Ratio", 1, 20), ("Threshold", -60, 0), ("Attack", 0.1, 100), ("Release", 1, 2000), ("Ceiling", -12, 0),
                 ("True Peak", 0, 1), ("Frequency", 4000, 10000), ("Range", 0, 24), ("High Pass", 0, 1),
                 ("High Pass Frequency", 10, 20000)])])
        elif name == "plugin_remove":
            self.plugins[a["id"]].pop(a["pluginIndex"])
        return {"structuredContent": out}


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.home = Path(self.td.name).resolve()
        self.env = mock.patch.dict("os.environ", {"HYPNOMIX_APP_HOME": str(self.home / "app"),
                                                  "HYPNOMIX_HOME": str(self.home / "hm"), "HOME": str(self.home)})
        self.env.start()
        self.sess = make_studio_session(self.home, "Song")
        self.eng = FakeStudio(self.sess)
        self.p = mock.patch.object(DR, "_engine", lambda: self.eng)
        self.p.start()
        self.d = SV.work() / "scan" / "Song (DAW)"
        self.d.mkdir(parents=True)
        (self.d / "findings.json").write_text(json.dumps({"set": str(self.sess), "notes": [], "findings": []}), encoding="utf-8")
        (self.d / "daw-session.json").write_text(json.dumps(
            dict(session=str(self.sess), when=1, scan_mode="quick_mix", mix="")), encoding="utf-8")

    def tearDown(self):
        self.p.stop(); self.env.stop(); self.td.cleanup()

    def recs(self):
        return DR.handle_get(SV, "/api/dawreview/findings", {"dir": str(self.d)})[1]["recommendations"]

    def post(self, path, **body):
        return DR.handle_post(SV, "/api/dawreview/" + path, dict(body, dir=str(self.d)))[1]


class Recommendations(Base):
    def test_a_quick_mix_scan_carries_the_checklist_with_everything_ticked(self):
        r = self.recs()
        names = {c["track"]: [p["id"] for p in c["plugins"]] for c in r["tracks"]}
        self.assertIn("studio-compressor", names["Harm"])             # a harmony wants a compressor and a de-esser
        self.assertIn("hypnomix-deesser", names["Harm"])
        self.assertEqual(names["Harm"].index("studio-compressor") < names["Harm"].index("hypnomix-deesser"), True)
        self.assertEqual(names["Bass"], ["studio-compressor"])
        self.assertNotIn("Drums", names)
        self.assertEqual([p["id"] for p in r["master"]["plugins"]], ["hypnomix-limiter"])
        self.assertEqual(r["master"]["engine_track"], "Master")
        every = [p for c in r["tracks"] + [r["master"]] for p in c["plugins"]]
        self.assertTrue(every and all(p["checked"] and p["why"] and p["name"] for p in every))
        self.assertEqual(r["count"], len(every))
        for p in every:
            self.assertLessEqual(len(p["why"]), 152)

    def test_other_scan_modes_carry_no_checklist(self):
        (self.d / "daw-session.json").write_text(json.dumps(dict(session=str(self.sess), when=1, scan_mode="mastering")),
                                                 encoding="utf-8")
        self.assertNotIn("recommendations", DR.handle_get(SV, "/api/dawreview/findings", {"dir": str(self.d)})[1])

    def test_a_plug_in_already_on_the_track_is_not_offered(self):
        text = self.sess.read_text(encoding="utf-8")
        proc = ('<Processor id="9001" name="HypnoMix De-esser" active="1" type="lv2" unique-id="urn:hypnomix:deess"'
                ' count="1" custom="0"/>')
        text = text.replace('<Route version="7003" id="200" name="Harm" default-type="audio" audio-playlist="500">',
                            '<Route version="7003" id="200" name="Harm" default-type="audio" audio-playlist="500">' + proc, 1)
        self.sess.write_text(text, encoding="utf-8")
        harm = next(c for c in self.recs()["tracks"] if c["track"] == "Harm")
        self.assertNotIn("hypnomix-deesser", [p["id"] for p in harm["plugins"]])

    def test_thin_and_phase_findings_offer_the_saturator_and_utility(self):
        (self.d / "findings.json").write_text(json.dumps({"set": str(self.sess), "notes": [], "findings": [
            dict(id="1", track="Bass", tool="qc", problem="Sounds thin and dull next to the rest"),
            dict(id="2", track="Main", tool="qc", problem="Bass is out of phase between the sides"),
            dict(id="3", track="Bass", tool="qc", problem="Steady hiss on the track"),
            dict(id="4", track="Ghost", tool="qc", problem="Sounds thin"),
        ]}), encoding="utf-8")
        r = self.recs()
        bass = next(c for c in r["tracks"] if c["track"] == "Bass")
        ids = [p["id"] for p in bass["plugins"]]
        self.assertIn("hypnomix-saturator", ids)
        self.assertLess(ids.index("hypnomix-saturator"), ids.index("studio-compressor"))
        self.assertIn("hypnomix-utility", [p["id"] for p in r["master"]["plugins"]])
        self.assertEqual([p["id"] for p in r["master"]["plugins"]][-1], "hypnomix-limiter")    # the ceiling stays last
        self.assertNotIn("Ghost", [c["track"] for c in r["tracks"]])                         # not in the session
        every = [p["id"] for c in r["tracks"] + [r["master"]] for p in c["plugins"]]
        self.assertFalse([i for i in every if "hiss" in i or "noise" in i])                   # no de-hiss in the engine
        self.assertEqual(RC.gentle_values("saturator", "bass")["Curve"], 0.0)

    def test_every_offered_plug_in_is_a_hypnomix_or_studio_engine_one(self):
        for job, e in RC.CATALOGUE.items():
            self.assertRegex(e["pid"], r"^lv2:urn:(hypnomix|ardour):")
            self.assertIn(job, RC.ORDER)

    def test_an_unreadable_session_gives_an_empty_list_not_an_error(self):
        self.sess.write_text("not xml", encoding="utf-8")
        r = RC.recommendations(SV, self.d, str(self.sess))
        self.assertEqual((r["tracks"], r["master"], r["count"]), ([], None, 0))


class Persistence(Base):
    def test_cleared_ticks_are_kept_per_scan_folder_and_come_back_unchecked(self):
        out = self.post("recs_save", unchecked=[dict(track="Harm", id="hypnomix-deesser"), dict(track="Harm", id="hypnomix-deesser"),
                                                 "junk", dict(track=3, id="x")])
        self.assertEqual(out["unchecked"], [dict(track="Harm", id="hypnomix-deesser")])
        saved = json.loads((self.d / "recs-state.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["unchecked"], [dict(track="Harm", id="hypnomix-deesser")])
        harm = next(c for c in self.recs()["tracks"] if c["track"] == "Harm")
        state = {p["id"]: p["checked"] for p in harm["plugins"]}
        self.assertEqual((state["hypnomix-deesser"], state["studio-compressor"]), (False, True))

    def test_save_refuses_a_list_that_is_not_a_list(self):
        with self.assertRaises(ValueError):
            self.post("recs_save", unchecked="Harm")


class ApplyAndUndo(Base):
    def test_apply_adds_only_the_ticked_ones_in_signal_order_after_a_snapshot(self):
        self.post("recs_save", unchecked=[dict(track="Harm", id="hypnomix-deesser")])
        out = self.post("recs_apply")
        self.assertEqual(self.eng.calls[0][0], "session_quick_snapshot")
        self.assertIs(out["snapshot"], True)
        self.assertEqual(self.eng.calls[0][1].get("switchToSnapshot"), False)
        added = {(a["track"], a["id"]) for a in out["added"]}
        self.assertIn(("Harm", "studio-compressor"), added)
        self.assertNotIn(("Harm", "hypnomix-deesser"), added)
        self.assertEqual([n for n, _ in self.eng.plugins["t-master"]], ["urn:hypnomix:limiter"])
        self.assertEqual(self.eng.plugins["t-harm"], [("urn:ardour:a-comp#stereo",) * 2])
        self.assertEqual(self.eng.plugins["t-drums"], [])
        placed = [a for n, a in self.eng.calls if n == "plugin_set_position"]
        self.assertTrue(placed and all(a["postFader"] is False for a in placed))   # before the fader
        sets = {(a["parameterIndex"], a["value"]) for n, a in self.eng.calls if n == "plugin_set_parameter_by_index_value"}
        self.assertIn((4, -1.0), sets)                                               # the limiter ceiling, gently
        self.assertTrue((self.d / "recs-applied.json").exists())

    def test_the_whole_chain_goes_in_eq_then_compressor_then_deesser(self):
        (self.d / "findings.json").write_text(json.dumps({"set": str(self.sess), "notes": [], "findings": [
            dict(id="x-1", tool="deess", kind="sibilance", track="Harm", severity="medium", problem="harsh S sounds",
                 fix="", applies="info"),
            dict(id="x-2", tool="devices", kind="rumble", track="Harm", severity="medium", problem="rumble below 40 Hz",
                 fix="", applies="info")]}), encoding="utf-8")
        harm = next(c for c in self.recs()["tracks"] if c["track"] == "Harm")
        order = [p["job"] for p in harm["plugins"]]
        self.assertEqual(order, sorted(order, key=RC.ORDER.index))
        self.post("recs_apply")
        names = [n for n, _ in self.eng.plugins["t-harm"]]
        self.assertEqual(names, [{"eq": "ardour:a-eq", "compressor": "ardour:a-comp#stereo", "deess": "hypnomix:deess"}
                                 .get(j, "?").join(["urn:", ""]) for j in order])

    def test_apply_twice_is_refused_and_undo_takes_them_all_away(self):
        self.post("recs_apply")
        with self.assertRaises(ValueError):
            self.post("recs_apply")
        out = self.post("recs_undo")
        self.assertEqual(out["errors"], [])
        self.assertGreater(out["undone"], 0)
        self.assertEqual(sum(len(v) for v in self.eng.plugins.values()), 0)
        self.assertFalse((self.d / "recs-applied.json").exists())
        self.assertEqual(self.post("recs_undo")["undone"], 0)
        self.post("recs_apply")                                       # and it can be applied again

    def test_a_plug_in_that_fails_is_reported_and_the_others_still_go_in(self):
        real = self.eng.call

        def call(method, params=None, timeout=8.0):
            a = params.get("arguments", {})
            if params["name"] == "plugin_add_by_plugin_id" and a.get("pluginId", "").endswith("deess"):
                return {"isError": True, "content": [{"text": "no such plug-in"}]}
            return real(method, params, timeout)
        self.eng.call = call
        out = self.post("recs_apply")
        self.assertTrue(any(s["id"] == "hypnomix-deesser" and "no such" in s["reason"] for s in out["skipped"]))
        self.assertTrue(any(a["id"] == "studio-compressor" for a in out["added"]))

    def test_nothing_ticked_changes_nothing(self):
        every = [dict(track=c["track"], id=p["id"]) for c in self.recs()["tracks"] + [self.recs()["master"]] for p in c["plugins"]]
        out = self.post("recs_apply", unchecked=every)
        self.assertEqual(out["added"], [])
        self.assertEqual([n for n, _ in self.eng.calls if n.startswith("plugin_")], [])
        self.assertFalse((self.d / "recs-applied.json").exists())

    def test_an_engine_that_is_off_is_a_plain_error(self):
        self.eng.connected = lambda: False
        with self.assertRaises(RuntimeError):
            self.post("recs_apply")


if __name__ == "__main__":
    unittest.main()


class QuickMixScanSpeed(unittest.TestCase):
    """The mix group runs its tools side by side, and a Quick Mix & Master scan leaves the translation check out."""

    def _run(self, quick):
        import argparse
        import threading
        import time
        from hypnomix.workflow import scan as SC
        seen, lock = [], threading.Lock()

        def hx(tool, *args, **kw):
            with lock:
                seen.append(tool)
            time.sleep(0.3)
            return 0, f"{tool} ok -14.0 LUFS, TP -1.5 dBTP"
        a = argparse.Namespace(mix="m.wav", like=None, quick_mix=quick, no_profile=True)
        with tempfile.TemporaryDirectory() as td, mock.patch.object(SC, "hx", hx), \
                mock.patch.object(SC, "_prepare_scan_audio", lambda p, od, sub="": Path(p)), \
                mock.patch("hypnomix.ears.sections.analyse", lambda *x, **k: {"findings": []}):
            t0 = time.time()
            f, notes = SC.g_mix("x.ardour", Path(td), a, tempo=120.0)
            return time.time() - t0, seen, f, notes

    def test_tools_overlap_and_order_of_findings_is_unchanged(self):
        secs, seen, f, _ = self._run(False)
        self.assertEqual(sorted(seen), ["measure", "qc", "translate"])
        self.assertLess(secs, 0.8)                                   # three 0.3 s tools: side by side, not 0.9 s in a row
        self.assertEqual([x["id"] for x in f if x["id"].startswith("mix-") and x["id"][4:].isdigit()],
                         ["mix-1", "mix-2", "mix-3"])

    def test_quick_mix_leaves_out_the_translation_check_and_says_so(self):
        _, seen, f, notes = self._run(True)
        self.assertEqual(sorted(seen), ["measure", "qc"])
        self.assertFalse(any(x.get("tool") == "translate" for x in f))
        self.assertTrue(any("translation check" in n for n in notes))

    def test_the_review_passes_quick_mix_to_the_scan_command(self):
        src = Path(DR.__file__).read_text(encoding="utf-8")
        self.assertIn('scan_cmd.append("--quick-mix")', src)
