"""What approved lessons change: where a remix starts, and what the plan says about it. Without one, nothing at all."""
import json
from unittest import mock
import unittest

from hypnomix.app import ai_memory as AM
from hypnomix.app import chat as CH
from hypnomix.app import daw_remix as DR
from hypnomix.app import taste_signals as SIG
from hypnomix.store import taste_memory as TM
from tests.test_taste_memory import Home

BODY = {"genre": "dubstep", "bpm": 140, "bars": 16, "project_name": "Song A"}


class TestRemixStart(Home):
    def said(self, chat, text="the bass is too loud"):
        with mock.patch.object(CH, "send"), mock.patch.dict(CH.CHAT, {"id": chat}), \
                mock.patch.object(CH, "_current_project_name", return_value=""):
            CH.handle_post("/api/chat/send", {"text": text})

    def plan(self):
        return json.dumps(DR.build_remix(dict(BODY)))

    def today(self):
        return json.dumps(DR._build_remix_plan(dict(BODY)))

    def test_without_an_approved_lesson_the_plan_is_byte_for_byte_todays(self):
        self.assertEqual(self.plan(), self.today())
        self.said("one")
        self.assertEqual(AM.list_proposals(), [])                 # one signal is no lesson
        self.assertEqual(self.plan(), self.today())
        self.said("one", "the bass is still too loud")            # the same talk again is the same signal
        self.assertEqual(AM.list_proposals(), [])
        self.said("two")
        self.assertEqual(len(AM.list_proposals()), 1)             # two talks: a lesson, and it waits
        self.assertEqual(self.plan(), self.today())

    def test_after_the_yes_the_next_plan_starts_with_less_bass_and_says_why(self):
        self.said("one")
        self.said("two")
        AM.approve_learning(AM.list_proposals()[0]["id"])
        plan = json.loads(self.plan())
        taste = plan.pop("taste")
        self.assertEqual(json.dumps(plan), self.today())          # only this is new
        self.assertEqual(taste["fader_db"], {"sub_bass": -2.0, "wobble_bass": -2.0})
        self.assertEqual(taste["notes"], ["Bass kept low: you asked for that twice."])
        self.assertNotIn("taste", DR.build_remix(dict(BODY, daw_target="ableton")))      # no faders there
        AM.forget_events(key="bass|less|")
        self.assertEqual(self.plan(), self.today())

    def test_an_agent_that_says_it_ten_times_changes_nothing(self):
        for i in range(10):
            AM.learn("note", "bass", "less", source="agent", words="bass too loud", signal=f"agent-{i}")
            AM.propose_learning(f"Bass too loud {i}", source="agent")
        self.assertEqual([p for p in AM.list_proposals() if p.get("lesson")], [])
        self.assertEqual(self.plan(), self.today())
        for p in AM.list_proposals():
            AM.approve_learning(p["id"])                          # even a yes only keeps the note
        self.assertEqual(self.plan(), self.today())

    def test_a_lesson_without_its_sound_in_the_remix_is_not_mentioned(self):
        for s in "ab":
            TM.record("note", "guitars", "less", signal=s)
        TM.approve("guitars|less|")
        self.assertEqual(json.loads(self.plan())["taste"]["notes"], [])

    def test_a_memory_that_cannot_be_read_never_stops_a_remix(self):
        TM.set_setting("auto", True)
        with mock.patch.object(SIG, "remix_start", side_effect=OSError("busy")):
            self.assertEqual(self.plan(), self.today())

    def test_faders_sent_back_by_the_page_are_checked(self):
        self.assertEqual(DR._taste_faders({"fader_db": {"sub_bass": -2, "pad": 99, "fx": "x", "drums": float("nan"), "a": True}}),
                         {"sub_bass": -2.0, "pad": 6.0})
        for bad in (None, [], {"fader_db": 3}):
            self.assertEqual(DR._taste_faders(bad), {})


class TestListener(Home):
    def test_the_saved_profile_goes_along_and_is_named_before_anything_is_sent(self):
        from hypnomix.ears import critique as L
        with mock.patch.object(L.paths, "PROFILE", self.home / "profile.json"), mock.patch.object(L, "duration", return_value=60.0):
            self.assertEqual(L.own_profile("gemini"), "")
            self.assertEqual(L.context(), "")
            (self.home / "profile.md").write_text("Warm, dark, wide", encoding="utf-8")
            text = L.context(own=L.own_profile("gemini"))
            self.assertIn("Warm, dark, wide", text)
            say = lambda notes: L.describe(L.estimate("x.wav", "gemini", "m", notes), "gemini", "m", "x.wav")
            self.assertIn("your saved style profile", say(text))
            self.assertNotIn("profile", say(""))
            TM.set_setting("cloud", False)
            self.assertEqual(L.own_profile("gemini"), "")
            self.assertEqual(L.own_profile("local"), "Warm, dark, wide")


if __name__ == "__main__":
    unittest.main()
