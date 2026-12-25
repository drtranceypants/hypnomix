"""What lessons change: where a remix starts, and what the plan says about it. Without one, nothing at all."""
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
        with mock.patch.object(TM, "events_path", return_value=self.home / "_missing_events"), \
                mock.patch.object(TM, "state_path", return_value=self.home / "_missing_state"):
            return json.dumps(DR.build_remix(dict(BODY)))

    def test_with_the_switch_off_a_lesson_waits_and_the_plan_is_byte_for_byte_todays(self):
        TM.set_setting("auto", False)
        self.assertEqual(self.plan(), self.today())
        self.said("one")
        self.assertEqual(AM.list_proposals(), [])                 # one signal is no lesson
        self.assertEqual(self.plan(), self.today())
        self.said("one", "the bass is still too loud")            # the same talk again is the same signal
        self.assertEqual(AM.list_proposals(), [])
        self.said("two")
        self.assertEqual(len(AM.list_proposals()), 1)             # two talks: a lesson, and it waits
        self.assertEqual(self.plan(), self.today())

    def test_after_two_talks_the_next_plan_starts_with_less_bass_and_says_why(self):
        self.assertEqual(self.plan(), self.today())
        self.said("one")
        self.assertEqual(self.plan(), self.today())               # one signal changes nothing
        self.said("two")
        self.assertEqual(AM.list_proposals(), [])                 # nobody is asked
        plan = json.loads(self.plan())
        taste = plan.pop("taste")
        self.assertEqual(json.dumps(plan), self.today())          # only this is new
        self.assertEqual(taste["fader_db"], {"sub_bass": -2.0, "wobble_bass": -2.0})
        self.assertEqual(taste["notes"], [{"key": "bass|less|", "text": "Started with less bass, because you asked for that twice."}])
        self.assertNotIn("taste", DR.build_remix(dict(BODY, daw_target="ableton")))      # no faders there
        AM.tab_post("decide_lesson", {"key": "bass|less|", "yes": False})          # Undo this lesson
        self.assertEqual(self.plan(), self.today())
        self.said("three")
        self.assertEqual(self.plan(), self.today())
        self.said("four")
        self.assertIn("taste", json.loads(self.plan()))           # two new ones: it is true again
        self.said("five", "more bass")
        self.assertEqual(self.plan(), self.today())               # now they disagree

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


class TestChatNote(Home):
    """Where the person talks to a cloud AI: one line that their notes go along, once per conversation, with the switch."""

    def setUp(self):
        super().setUp()
        self.p = "anthropic"
        for x in (mock.patch.dict(CH.CHAT, {"id": "c", "items": [], "history": [], "busy": False, "provider": None}),
                  mock.patch.object(CH, "_save"), mock.patch.object(CH, "_session_map_dynamic_note", return_value=""),
                  mock.patch.object(CH, "active", side_effect=lambda *a: (self.p, CH.PROVIDERS[self.p], "m",
                                                                         CH.PROVIDERS[self.p]["base_url"], "k")),
                  mock.patch.object(CH, "_anthropic_turn"), mock.patch.object(CH, "_openai_turn"),
                  mock.patch.object(CH.threading, "Thread", lambda target, daemon: mock.Mock(start=target))):
            x.start()
            self.addCleanup(x.stop)

    def notes(self):
        CH.send("hello")
        return [it["text"] for it in CH.CHAT["items"] if it.get("notes_to")]

    def test_once_per_conversation_and_only_when_something_goes_along(self):
        self.assertEqual(self.notes(), [])                        # nothing saved: nothing to say
        AM.remember("I like dry vocals", source="user")
        (text,) = self.notes()
        self.assertIn("go along with your messages to Claude.", text)
        self.assertIn('Memory & Tastes: "Use my notes with cloud AI"', text)
        self.assertEqual(len(self.notes()), 1)
        CH.CHAT["items"] = []                                     # a new conversation
        self.assertEqual(len(self.notes()), 1)

    def test_not_for_a_model_on_this_computer_nor_with_the_switch_off(self):
        AM.remember("I like dry vocals", source="user")
        self.p = "ollama"
        self.assertEqual(self.notes(), [])
        self.p = "openai"
        TM.set_setting("cloud", False)
        self.assertEqual(self.notes(), [])
        TM.set_setting("cloud", True)
        self.assertEqual(len(self.notes()), 1)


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
