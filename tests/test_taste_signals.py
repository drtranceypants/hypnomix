"""Where Taste Memory gets its signals: each place arrives in the record, shows in the tab, and can be forgotten everywhere."""
import json
from unittest import mock
import unittest

from hypnomix.app import ai_memory as AM
from hypnomix.app import chat as CH
from hypnomix.app import dawreview as DR
from hypnomix.app import server as SV
from hypnomix.app import taste_signals as SIG
from hypnomix.store import taste_memory as TM
from tests.test_taste_memory import Home

FINDINGS = [
    dict(id="timing-1", tool="timing", kind="late", severity="medium", track="Bass", applies="audio", where="w", problem="p", fix="f",
         edit=dict(op="move", t0=1.0, t1=1.2, db=4.0)),
    dict(id="clips-1", tool="clips", kind="spike", severity="low", track="Drums", applies="set", where="w", problem="p", fix="f",
         edit=dict(op="dip", t0=1.0, t1=1.2, db=4.0)),
    dict(id="clips-2", tool="clips", kind="spike", severity="low", track="Bass", applies="set", where="w", problem="p", fix="f",
         edit=dict(op="dip", t0=2.0, t1=2.2, db=4.0)),
]


class Signals(Home):
    def scan(self, name="Song A"):
        d = self.home / "scan" / name
        d.mkdir(parents=True)
        (d / "findings.json").write_text(json.dumps({"findings": FINDINGS}), encoding="utf-8")
        return d

    def arrived(self, n=1):
        """n events, all shown in the tab; returns them, oldest first."""
        shown = AM.taste_view()["events"]
        self.assertEqual(len(shown), n, shown)
        return shown[::-1]

    def forgotten(self, *traces):
        """Forgetting them all leaves nothing in the tab and no trace in any file of the memory."""
        AM.forget_events([e["id"] for e in AM.taste_view()["events"]])
        self.assertEqual(AM.taste_view()["events"], [])
        left = "\n".join(p.read_text(encoding="utf-8") for p in self.home.rglob("*")
                         if p.is_file() and "scan" not in p.relative_to(self.home).parts)
        for t in traces:
            self.assertNotIn(t, left)


class TestSources(Signals):
    def test_what_the_person_writes_to_the_assistant(self):
        with mock.patch.object(CH, "send"), mock.patch.dict(CH.CHAT, {"id": "chat-one"}):
            CH.handle_post("/api/chat/send", {"text": "Make me a nice remix please"})
            self.arrived(0)                                       # says nothing about the sound
            CH.handle_post("/api/chat/send", {"text": "The bass is too loud"})
        e, = self.arrived()
        self.assertEqual((e["source"], e["where"], e["subject"], e["value"]), ("person", "chat", "bass", "less"))
        self.forgotten("too loud")

    def test_what_the_person_says_from_the_live_device(self):
        from hypnomix.app import m4l_chat_ui as M
        with mock.patch.object(CH, "send") as send:
            M.send_with_live_context("too much reverb")
        self.assertTrue(send.called)
        e, = self.arrived()
        self.assertEqual((e["subject"], e["value"], e["words"]), ("reverb", "less", "too much reverb"))
        self.forgotten("too much reverb")

    def test_undo_of_the_assistants_last_turn(self):
        SIG.undid_turn([{"title": "Turn down Sub Bass"}], "t1", "Song A")
        e, = self.arrived()
        self.assertEqual((e["kind"], e["subject"], e["value"], e["project"]), ("undo", "bass", "", "Song A"))
        self.assertEqual(TM.lessons(), [])                        # which way it was wrong nobody said
        self.forgotten("Sub Bass")

    def test_an_edit_by_hand_after_the_assistants_edit_counts_once(self):
        lt = {"turn_id": "t2", "changes": [{"title": "x"}]}
        with mock.patch.dict(CH.CHAT, {"last_turn": lt, "user_deltas": []}):
            CH.mark_user_edit("Moved the Drums fader")
            CH.mark_user_edit("Moved the Drums fader again")
        e, = self.arrived()
        self.assertEqual((e["kind"], e["subject"]), ("own_change", "drums"))
        with mock.patch.dict(CH.CHAT, {"last_turn": None, "user_deltas": []}):
            CH.mark_user_edit("Moved the Keys fader")             # their own work, no answer to an edit of the Assistant
        self.arrived(1)
        self.forgotten("Drums fader")

    def test_decisions_in_the_review(self):
        d = self.scan()
        with mock.patch.object(SV, "scan_dir", return_value=d):
            DR.handle_post(SV, "/api/dawreview/decide_batch", {"dir": str(d), "ids": ["clips-1", "clips-2"], "decision": "approve"})
            e, = self.arrived()                                   # one click is one line
            self.assertEqual((e["kind"], e["subject"]), ("accept", "clips"))
            DR.handle_post(SV, "/api/dawreview/decide_batch", {"dir": str(d), "ids": ["clips-1"], "decision": "clear"})
            self.arrived(1)
        SIG.decided(d, "timing-1", "approve", "", 20)
        self.assertEqual([(e["subject"], e["value"]) for e in self.arrived(2)][1], ("timing", "less"))
        SIG.decided(d, "clips-1", "skip", "too much compression")
        self.assertIn(("compression", "less"), [(e["subject"], e["value"]) for e in self.arrived(4)])
        self.forgotten("compression", "timing-1", "clips")

    def test_undo_of_review_fixes(self):
        d = self.scan()
        SIG.undid_fix({"dir": str(d), "undone": ["timing-1"]})
        e, = self.arrived()
        self.assertEqual((e["kind"], e["subject"], e["value"]), ("undo", "timing", "less"))
        self.forgotten("timing-1")

    def test_a_blind_pick_and_a_kept_take(self):
        SIG.chose("fix", "after", "clips-1", "Song A")
        SIG.chose("part", "kept", "take-3", "Song A")
        self.assertEqual([(e["kind"], e["subject"], e["value"]) for e in self.arrived(2)],
                         [("choice", "fix", "after"), ("choice", "part", "kept")])
        self.assertEqual(TM.lessons(), [])
        self.forgotten("take-3")

    def test_human_feel_feedback_goes_from_the_profile_too(self):
        from hypnomix.app import daw
        code, res = daw._human_first_post("/api/daw/human-feel/feedback", {
            "tool": "groove", "action_id": "a1", "rating": "down", "tags": ["too_robotic"], "note": "the drums are too loud"}, {}, None, None)
        self.assertEqual(code, 200, res)
        got = {(e["subject"], e["value"]) for e in self.arrived(3)}
        self.assertEqual(got, {("groove", -1), ("drums", "less"), ("timing", "less")})
        self.assertIn("the drums are too loud", self.files())
        self.forgotten("the drums are too loud", res["entry"]["id"])

    def test_traits_kept_after_training(self):
        SIG.kept_traits({"t1": True, "t2": False, "gone": True}, {"traits": [{"id": "t1", "text": "Bright top"}, {"id": "t2", "text": "Wide"}]})
        self.assertEqual([(e["kind"], e["about"]) for e in self.arrived(2)], [("accept", "Bright top"), ("reject", "Wide")])
        self.forgotten("Bright top")

    def test_stars_for_a_remix_and_a_fix(self):
        self.assertTrue(SIG.rate({"what": "remix", "stars": 2, "id": "r1", "about": "House at 1"}, "Song A")["ok"])
        e, = self.arrived()
        self.assertEqual((e["kind"], e["subject"], e["value"]), ("rating", "remix", 2))
        self.assertEqual(TM.lessons(), [])                        # about that one result only
        SIG.rate({"what": "fix", "stars": 1, "id": "t1", "words": "bass too loud"}, "Song A")
        self.assertIn(("bass", "less"), {(e["subject"], e["value"]) for e in self.arrived(3)})
        SIG.rate({"what": "fix", "stars": 2, "id": "t1", "words": "bass too loud"}, "Song A")      # other stars, same words
        self.assertEqual([(e["subject"], e["value"]) for e in self.arrived(3)], [("remix", 2), ("bass", "less"), ("fix", 2)])
        for bad in ({"what": "remix", "stars": 0}, {"what": "remix", "stars": True}, {"what": "song", "stars": 3}, {"what": "fix"}):
            with self.assertRaises(ValueError):
                SIG.rate(bad)
        self.forgotten("House at 1", "too loud")

    def test_switched_off_nothing_is_kept_and_nothing_breaks(self):
        TM.set_setting("remember", False)
        self.assertEqual(SIG.rate({"what": "remix", "stars": 5, "id": "r1"}), {"ok": False, "off": True})
        SIG.said("the bass is too loud", "c")
        SIG.undid_fix({"nothing": 1})                             # a broken answer does not stop the undo it belongs to
        self.arrived(0)


class TestStarts(Signals):
    def two(self):
        for s in ("a", "b"):
            TM.record("own_change", "timing", "less", signal=s)
        AM.sync_lessons()

    def prefs(self):
        from hypnomix.workflow import prefs as P
        return P.get(P.load(self.home / "preferences.json"), "taste.timing_amount")

    def test_a_timing_lesson_moves_the_saved_amount_after_a_yes_and_back_when_forgotten(self):
        TM.set_setting("auto", False)
        self.two()
        self.assertIsNone(self.prefs())
        prop, = AM.list_proposals()
        self.assertIn("75% instead of 100%", prop["reason"])
        AM.approve_learning(prop["id"])
        self.assertEqual(self.prefs(), 75)
        AM.sync_lessons()
        self.assertEqual(self.prefs(), 75)                        # once, not again each time
        AM.forget_events(key="timing|less|")
        self.assertIsNone(self.prefs())

    def test_an_amount_the_person_set_since_stays(self):
        from hypnomix.workflow import prefs as P
        self.two()
        self.assertEqual(self.prefs(), 75)                        # in use at once
        p = P.load(self.home / "preferences.json")
        P.put(p, "taste.timing_amount", 40)
        P.save(p, self.home / "preferences.json")
        AM.forget_events(key="timing|less|")
        self.assertEqual(self.prefs(), 40)


class TestTab(Signals):
    def post(self, **body):
        return CH.handle_post("/api/chat/memory", body)

    def lesson(self):
        for s in ("a", "b"):
            TM.record("note", "bass", "less", words="bass too loud", signal=s)
        AM.sync_lessons()

    def test_the_tab_answers_edits_forgets_and_exports(self):
        self.lesson()
        code, mem = CH.handle_get("/api/chat/memory", {})
        self.assertEqual(code, 200)
        self.assertEqual([x["state"] for x in mem["lessons"]], ["lesson"])
        self.assertEqual(len(mem["lessons"][0]["evidence"]), 2)
        self.assertEqual(self.post(action="decide_lesson", key="bass|less|", yes=True)[1]["memory"]["lessons"][0]["used"], True)
        self.assertEqual(self.post(action="decide_lesson", key="bass|less|", yes=False)[1]["memory"]["lessons"][0]["used"], False)
        note = self.post(action="add", text="Warm low end")[1]["entry"]
        code, res = self.post(action="edit", id=note["id"], text="Warm tape sound")
        self.assertEqual([n["text"] for n in res["memory"]["global"]], ["Warm tape sound"])
        self.assertNotIn("Warm low end", self.files())
        self.assertEqual(self.post(action="edit", id="mem_gone", text="x")[0], 400)
        text = self.post(action="export")[1]["text"]
        self.assertIn("Warm tape sound", text)
        self.assertIn("bass too loud", text)
        ev = mem["events"][0]["id"]
        self.assertEqual(len(self.post(action="forget_event", id=ev)[1]["memory"]["events"]), 2)      # one signal and the note
        self.assertEqual(self.post(action="forget_lesson", key="bass|less|")[1]["memory"]["lessons"], [])
        self.assertNotIn("bass too loud", self.files())

    def test_the_switches(self):
        self.assertEqual(self.post(action="setting", name="remember", on=False)[1]["memory"]["settings"]["remember"], False)
        self.assertEqual(self.post(action="setting", name="other", on=False)[0], 400)
        self.assertEqual(self.post(action="setting", name="auto", on="yes")[0], 400)
        self.post(action="setting", name="remember", on=True)
        self.post(action="setting", name="auto", on=False)
        self.lesson()
        self.assertEqual(len(AM.list_proposals()), 1)
        got = self.post(action="setting", name="auto", on=True)[1]["memory"]
        self.assertEqual((got["proposals"], got["lessons"][0]["used"]), ([], True))
        self.assertEqual(self.post(action="rate", what="fix", stars=4, id="t")[1], {"ok": True, "off": False})

    def test_notes_stay_away_from_cloud_ai_when_switched_off(self):
        AM.remember("I love a warm low end", source="user")
        with mock.patch.object(CH, "active", return_value=("anthropic", {}, "m", "", "k")):
            self.assertIn("warm low end", CH.dynamic_system_prompt())
            TM.set_setting("cloud", False)
            self.assertNotIn("warm low end", CH.dynamic_system_prompt())
            for act in ("list", "proposals", "forget"):
                self.assertEqual(CH.tool("memory", {"action": act, "arg": "warm"}), CH.NOTES_CLOSED)
            with mock.patch("hypnomix.core.paths.HOME", self.home):
                self.assertEqual(CH.tool("read_file", {"path": str(self.home / "memory.md")}), CH.NOTES_CLOSED)
        with mock.patch.object(CH, "active", return_value=("ollama", {}, "m", "http://localhost:11434/v1", "k")):
            self.assertIn("warm low end", CH.dynamic_system_prompt())

    def test_the_assistant_cannot_say_yes_for_the_person(self):
        TM.set_setting("auto", False)
        self.lesson()
        AM.propose_learning("Always use loud drums", source="agent")
        for p in AM.list_proposals():
            for act in ("approve_proposal", "dismiss_proposal"):
                self.assertIn("Only the person", CH.tool("memory", {"action": act, "arg": p["id"]}))
        self.assertEqual(len(AM.list_proposals()), 2)


if __name__ == "__main__":
    unittest.main()
