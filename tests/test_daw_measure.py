"""measure_mix (bounce up to 30 s and report peaks and loudness, optionally with a mixer change tried and put back)
and the Assistant's compare-and-set: a change is never proposed over a value the person moved since the model read it,
and never sent over one they moved while its card waited. Stand-in engine and model (tests.test_daw_assistant)."""
import json, os, time, unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import chat as CH, measure_mix as MM
from tests import test_daw_assistant as TA

SR = 48000


class Engine(TA.FakeEngine):
    """The two-track session, with a bounce whose level follows the Drums fader."""

    def __init__(self):
        super().__init__()
        self.rolling, self.auto, self.bounces, self.export_error = False, "off", [], ""

    def _call(self, n, a):
        if n == "transport_get_state":
            sc = {"rolling": self.rolling, "sample": 2 * SR, "speed": 1 if self.rolling else 0}
        elif n == "automation_list":
            sc = {"trackName": "Drums", "controls": [{"control": "gain", "name": "fader", "state": self.auto}]}
        elif n == "track_set_fader_position":
            t = self.tr[str(a["id"])]
            t["fader"].update(position=a["position"], db={0.7: -1.5, 0.78: 0.0}.get(a["position"], t["fader"]["db"]))
            sc = {"ok": True}
        elif n == "session_export_mix":
            if self.export_error:
                return {"isError": True, "content": [{"type": "text", "text": self.export_error}]}
            sr_len = int(a["end_samples"] - a["start_samples"])
            amp = 0.5 * 10 ** ((self.tr["252"]["fader"]["db"] + 1.5) / 20)
            y = amp * np.sin(2 * np.pi * 997 * np.arange(sr_len) / SR)
            sf.write(a["path"], np.stack([y, y], axis=1), SR, subtype="FLOAT")
            self.bounces.append(dict(a))
            sc = {"jobId": "export-1", "state": "done", "analysis": {}}
        else:
            return super()._call(n, a)
        return {"structuredContent": sc, "content": [{"type": "text", "text": json.dumps(sc)}]}

    def writes(self):
        return [c for c in self.calls if c[0].startswith(("track_set_", "plugin_set_"))]


class Base(unittest.TestCase):
    setUp_flow = TA.Flow.setUp
    tearDown = TA.Flow.tearDown
    run_chat, card, done, approve, results = TA.Flow.run_chat, TA.Flow.card, TA.Flow.done, TA.Flow.approve, TA.Flow.results

    def setUp(self):
        with mock.patch.object(TA, "FakeEngine", Engine):
            self.setUp_flow()

    def measure(self, **kw):
        args = dict(start=0, seconds=2, try_changes="")
        args.update(kw)
        self.run_chat("how loud is it?", [[("measure_mix", args)], "Told."])

    def out(self):
        text = self.results()[-1]
        return json.loads(text[text.index("{"):text.rindex("}") + 1])


class Levels(unittest.TestCase):
    def test_a_known_sine_measures_as_itself(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "a.wav"
            y = 0.5 * np.sin(2 * np.pi * 997 * np.arange(3 * SR) / SR)
            sf.write(f, np.stack([y, y], axis=1), SR, subtype="FLOAT")
            m = MM.measure_file(f)
        self.assertAlmostEqual(m["samplePeakDbfs"], -6.0, delta=0.1)
        self.assertAlmostEqual(m["truePeakDbtp"], -6.0, delta=0.1)
        self.assertAlmostEqual(m["rmsDbfs"], -9.0, delta=0.1)
        self.assertAlmostEqual(m["integratedLufs"], -6.0, delta=0.3)      # a 997 Hz sine on both channels
        self.assertFalse(m["clips"])

    def test_silence_has_no_loudness_and_does_not_fail(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "s.wav"
            sf.write(f, np.zeros((SR, 2)), SR, subtype="FLOAT")
            m = MM.measure_file(f)
        self.assertEqual((m["integratedLufs"], m["clips"], m["silent"]), (None, False, True))


class Measure(Base):
    def test_offered_only_with_a_session_open(self):
        self.assertNotIn("measure_mix", [t["name"] for t in CH.anthropic_tools()])

    def test_bounces_the_range_measures_and_deletes_the_file(self):
        self.measure(start=1, seconds=2)
        c = self.card()
        self.assertEqual(c["what"], "measure")
        self.assertEqual(self.e.bounces, [])                                      # nothing before Approve
        self.approve(c)
        self.done()
        (b,) = self.e.bounces
        self.assertEqual((b["start_samples"], b["end_samples"], b["bit_depth"]), (SR, 3 * SR, 32))
        self.assertFalse(Path(b["path"]).exists())
        o = self.out()
        self.assertAlmostEqual(o["asIs"]["truePeakDbtp"], -6.0, delta=0.1)
        self.assertEqual(o["range"], {"startSeconds": 1.0, "seconds": 2.0})
        self.assertEqual(self.e.writes(), [])

    def test_never_more_than_30_seconds_and_minus_one_is_the_playhead(self):
        self.measure(start=-1, seconds=500)
        self.approve(self.card())
        self.done()
        (b,) = self.e.bounces
        self.assertEqual((b["start_samples"], b["end_samples"] - b["start_samples"]), (2 * SR, 30 * SR))

    def test_cancel_bounces_nothing(self):
        self.measure()
        CH.answer(self.card()["id"], False)
        self.done()
        self.assertEqual(self.e.bounces, [])

    def test_a_rolling_transport_is_left_alone(self):
        self.e.rolling = True
        self.measure()
        self.done()
        self.assertEqual(self.e.bounces, [])
        self.assertIn("playing", self.results()[-1])

    def test_a_tried_change_is_measured_and_put_back(self):
        change = [dict(tool="daw_track_set_fader_db", arguments=dict(id="252", db=12))]
        self.measure(try_changes=json.dumps(change))
        c = self.card()
        self.assertIn(dict(what="Drums · fader (tried, then put back)", before="-1.5 dB", after="+12.0 dB"), c["rows"])
        self.assertEqual(self.e.writes(), [])
        self.approve(c)
        self.done()
        o = self.out()
        self.assertFalse(o["asIs"]["clips"])
        self.assertTrue(o["withChanges"]["clips"])
        self.assertGreater(o["withChanges"]["truePeakDbtp"], 7)
        self.assertEqual(self.e.tr["252"]["fader"]["db"], -1.5)

    def test_put_back_when_the_second_bounce_fails(self):
        real = self.e._call

        def fail_second(n, a):
            if n == "session_export_mix" and self.e.bounces:
                self.e.export_error = "disk full"
            return real(n, a)
        self.e._call = fail_second
        self.measure(try_changes=json.dumps([dict(tool="track_set_fader_db", arguments=dict(id="252", db=3))]))
        self.approve(self.card())
        self.done()
        self.assertEqual(self.e.tr["252"]["fader"]["db"], -1.5)
        self.assertIn("disk full", self.results()[-1])

    def test_automation_would_override_a_tried_fader_so_it_is_not_tried(self):
        self.e.auto = "play"
        self.measure(try_changes=json.dumps([dict(tool="track_set_fader_db", arguments=dict(id="252", db=3))]))
        self.done()
        self.assertEqual((self.e.writes(), self.e.bounces), ([], []))
        self.assertIn("automation", self.results()[-1])

    def test_only_mixer_settings_can_be_tried(self):
        self.measure(try_changes=json.dumps([dict(tool="track_remove", arguments=dict(id="252"))]))
        self.done()
        self.assertEqual((self.e.writes(), self.e.bounces), ([], []))

    def test_a_card_for_a_change_measured_as_clipping_says_so(self):
        change = dict(id="252", db=12)
        self.run_chat("louder drums", [
            [("measure_mix", dict(start=0, seconds=2, try_changes=json.dumps([dict(tool="track_set_fader_db", arguments=change)])))],
            [("daw_track_set_fader_db", change)],
            "Done."])
        first = self.card()
        self.approve(first)
        self.assertTrue(TA.wait(lambda: (CH.state()["pending"] or {}).get("id") not in (None, first["id"])))
        c = self.card()
        row = c["rows"][-1]
        self.assertEqual(row["what"], "when tried")
        self.assertIn("CLIPS", row["after"])
        CH.answer(c["id"], False)
        self.done()


class CompareAndSet(Base):
    def test_a_fader_moved_since_the_model_read_it_is_not_proposed_over(self):
        def moved(*a, **k):
            self.e.tr["252"]["fader"]["db"] = -8.0                                # the person, between the model's two steps
            return real(*a, **k)
        real = CH.daw_tool

        def spy(name, inp):
            if name == "daw_track_set_fader_db":
                return moved(name, inp)
            return real(name, inp)
        with mock.patch.object(CH, "daw_tool", spy):
            self.run_chat("drums down 2", [[("daw_track_get_info", dict(id="252"))],
                                           [("daw_track_set_fader_db", dict(id="252", db=-3.5))],
                                           "Told."])
            self.done()
        self.assertEqual(self.e.writes(), [])
        said = self.results()[-1]
        self.assertIn("nothing was proposed", said)
        self.assertIn("-8.0 dB", said)

    def test_a_fader_moved_while_the_card_waits_is_not_overwritten(self):
        self.run_chat("drums down 2", [[("daw_track_set_fader_db", dict(id="252", db=-3.5))], "Told."])
        c = self.card()
        self.e.tr["252"]["fader"]["db"] = -8.0
        self.approve(c)
        items = self.done()
        self.assertEqual(self.e.writes(), [])
        self.assertEqual(self.e.tr["252"]["fader"]["db"], -8.0)
        self.assertEqual(next(i for i in items if i.get("id") == c["id"])["answer"], "failed")
        self.assertIn("-8.0 dB", self.results()[-1])

    def test_the_model_s_own_changes_are_not_taken_for_the_person_s(self):
        self.run_chat("two moves", [[("daw_track_get_info", dict(id="252"))],
                                    [("daw_track_set_fader_db", dict(id="252", db=-3.5))],
                                    [("daw_track_set_fader_db", dict(id="252", db=-4.5))],
                                    "Done."])
        first = self.card()
        self.approve(first)
        self.assertTrue(TA.wait(lambda: (CH.state()["pending"] or {}).get("id") not in (None, first["id"])))
        self.approve(self.card())
        self.done()
        self.assertEqual(self.e.tr["252"]["fader"]["db"], -4.5)

    def test_a_move_by_the_person_after_the_model_s_own_change_is_seen_too(self):
        real = CH.daw_tool
        calls = []

        def spy(name, inp):
            calls.append(name)
            if len(calls) == 2:
                self.e.tr["252"]["fader"]["db"] = -8.0
            return real(name, inp)
        with mock.patch.object(CH, "daw_tool", spy):
            self.run_chat("two moves", [[("daw_track_set_fader_db", dict(id="252", db=-3.5))],
                                        [("daw_track_set_fader_db", dict(id="252", db=-4.5))],
                                        "Told."])
            self.approve(self.card())
            self.done()
        self.assertEqual(self.e.tr["252"]["fader"]["db"], -8.0)
        self.assertIn("nothing was proposed", self.results()[-1])


if __name__ == "__main__":
    unittest.main()
