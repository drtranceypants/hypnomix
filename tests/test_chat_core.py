"""The one chat: items that arrive and change (id, rev), a reply shown while it is written, Stop, the queue, the last message
written again, cards, jobs, and the live stream to the page. Stand-in models and a stand-in engine; no network, no sound."""
import http.client
import importlib.util
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from hypnomix.app import chat as CH, chat_cards as K, chat_jobs as J, chat_labels as LB, chat_queue as Q, chat_stream as ST, daw as DW
from tests import _chatfake as F, _isolate
from tests.test_daw_assistant import FakeEngine

HAVE_SDKS = all(importlib.util.find_spec(m) for m in ("anthropic", "openai"))
KEY = "sk-secret-abcdefgh12345678"


def wait(f, t=10):
    end = time.time() + t
    while time.time() < end:
        v = f()
        if v:
            return v
        time.sleep(0.005)
    return f()


class Base(unittest.TestCase):
    provider = "openai"

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.e = FakeEngine()
        self.p = [mock.patch.object(DW, "ENGINE", self.e), mock.patch.object(CH, "CONF", Path(self.td.name) / "ai.json"),
                  mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": self.td.name, "HYPNOMIX_HOME": self.td.name + "/h"})]
        for p in self.p:
            p.start()
        _isolate.fresh_chat()
        CH.update_settings(F.SETTINGS[self.provider])
        self.more = []
        J.JOBS.clear()

    def tearDown(self):
        for j in list(J.JOBS.values()):
            if not j.ended.is_set():
                J.cancel(j.id)
                j.ended.wait(5)
        CH.CHAT["queue"] = []
        CH.stop()
        Q.wait_idle(5)
        _isolate.fresh_chat()
        for p in self.more + self.p:
            p.stop()
        self.td.cleanup()

    def script(self, *calls):
        if not HAVE_SDKS:
            self.skipTest('MISSING EXTRA: uv pip install -e ".[assistant]"')
        s = F.Script(calls)
        for p in s.patches():
            p.start()
            self.more.append(p)
        return s

    def items(self, *kinds):
        with CH.LOCK:
            return [dict(i) for i in CH.CHAT["items"] if (not kinds or i["kind"] in kinds) and not i.get("gone")]

    def texts(self, kind="assistant"):
        return [i["text"] for i in self.items(kind)]

    def idle(self):
        self.assertTrue(Q.wait_idle(10), "still busy")

    def pending(self):
        return wait(lambda: CH.CHAT["pending"] and dict(CH.CHAT["pending"]))

    def said(self, text, kind="assistant"):
        self.assertTrue(wait(lambda: any(text in t for t in self.texts(kind))), f"{text!r} was not shown: {self.items()}")


class Items(Base):
    """What a page is told: new items, and older ones that changed."""

    def test_every_item_has_an_id_and_a_growing_rev_and_a_change_is_sent_again(self):
        a = CH.say("note", "one")
        CH.say("note", "two")
        s = CH.state(0, 0)
        self.assertEqual([i["text"] for i in s["items"]], ["one", "two"])
        self.assertEqual(len({i["id"] for i in s["items"]}), 2)
        self.assertLess(s["items"][0]["rev"], s["items"][1]["rev"])
        self.assertEqual((s["total"], s["rev"], s["changed"]), (2, s["items"][1]["rev"], []))
        again = CH.state(s["total"], s["rev"])
        self.assertEqual((again["items"], again["changed"]), ([], []))
        with CH.LOCK:
            a["text"] = "one, changed"
            CH.touch(a)
        CH.say("note", "three")
        n = CH.state(s["total"], s["rev"])
        self.assertEqual([i["text"] for i in n["items"]], ["three"])
        self.assertEqual([i["text"] for i in n["changed"]], ["one, changed"])
        self.assertGreater(n["rev"], s["rev"])

    def test_items_of_an_old_saved_chat_get_numbers_and_what_ran_is_over(self):
        CH.CHAT["rev"] = 5
        CH.CHAT["items"] = [dict(kind="user", text="hi"), dict(kind="ask", id="x", text="t"), dict(kind="assistant", text="y"),
                            dict(kind="assistant", text="half", live=True), dict(kind="thinking", text="", done=False),
                            dict(kind="tool", name="t", text="t", state="run")]
        CH._settle(CH.CHAT["items"])
        s = CH.state(0, 0)
        self.assertEqual(len({i["id"] for i in s["items"]}), 6)
        self.assertTrue(all(i["rev"] > 0 for i in s["items"]))
        by = s["items"]
        self.assertEqual((by[1]["id"], by[1]["answer"]), ("x", "expired"))
        self.assertTrue(by[3]["stopped"] and "live" not in by[3])
        self.assertTrue(by[4]["done"])
        self.assertEqual(by[5]["state"], "stopped")

    def test_a_page_that_reads_each_item_once_is_never_given_half_an_answer(self):
        go = threading.Event()
        self.script([("think", "Hm."), "Half", ("wait", go), " and whole."])
        CH.send("go")
        self.said("Half")
        s = CH.state(0)
        self.assertEqual([i["kind"] for i in s["items"]], ["user", "thinking"])
        self.assertRegex(s["items"][1]["text"], r"^Thought for \d+ s$")
        self.assertEqual(s["total"], 2)
        go.set()
        self.idle()
        self.assertEqual([i["text"] for i in CH.state(s["total"])["items"]], ["Half and whole."])

    def test_a_saved_chat_opens_again_with_its_cards_and_its_queue(self):
        CH.say("user", "hi")
        K.add("choices", "Which one?", dict(question="Which one?", options=[dict(label="A"), dict(label="B")], reply="chat"))
        mine = K.add("ab", "A or B", dict(a=dict(label="A"), b=dict(label="B")), [dict(id="skip", label="Skip")], on_action=lambda *a: None)
        CH.CHAT["queue"] = [dict(id="q1", text="later", view=None, own=True)]
        CH._save()
        saved = json.loads((CH._store()).read_text(encoding="utf-8"))
        K._ONE.clear()                                               # as after a restart
        items = CH._clean_conversation(saved)["items"]
        CH._settle(items)
        self.assertEqual([i.get("state") for i in items if i["kind"] == "card"], ["open", "expired"])
        self.assertEqual(items[-1]["id"], mine)
        self.assertEqual(CH._clean_conversation(saved)["queue"][0]["text"], "later")


class Pieces(Base):
    """Text that arrives in pieces."""

    def test_a_key_split_over_any_two_pieces_is_never_shown(self):
        text = f"before {KEY} after"
        for cut in range(len(text) + 1):
            s = ST.Scrubber([KEY])
            shown = []
            for piece in (text[:cut], text[cut:]):
                shown.append(s.feed(piece))
                self.assertNotIn(KEY[:12], "".join(shown))
            shown.append(s.end())
            self.assertNotIn(KEY[:12], "".join(shown))
            self.assertTrue("".join(shown).startswith("before ") and "".join(shown).endswith(" after"))

    def test_one_letter_at_a_time_and_a_text_that_only_looks_like_a_key(self):
        s = ST.Scrubber([KEY])
        out = "".join(s.feed(c) for c in "sk-secret-nothing") + s.end()
        self.assertEqual(out, "sk-secret-nothing")
        s = ST.Scrubber([KEY])
        "".join(s.feed(c) for c in "x " + KEY[:15])
        self.assertEqual(s.end(cut=True), "")                        # the reply was stopped inside a key: its start is not shown

    def test_in_the_chat_no_page_ever_sees_a_part_of_it(self):
        CH.update_settings({"provider": "openai", "key": KEY, "model": "m"})
        CH.update_settings(F.SETTINGS["openai"])
        self.script([("think", "the key is " + KEY[:9]), ("think", KEY[9:] + "."), "It is " + KEY[:14], KEY[14:], " there."])
        shown, over = [], threading.Event()

        def watch():
            while not over.is_set():
                shown.append(json.dumps(CH.live_state(0, 0)["items"]))
                time.sleep(0.001)
        t = threading.Thread(target=watch)
        t.start()
        CH.send("what is it?")
        self.idle()
        over.set()
        t.join()
        for s in shown + [json.dumps(CH.CHAT["items"]), json.dumps(CH.CHAT["history"], default=str)]:
            self.assertNotIn(KEY[:12], s)
        self.assertTrue(self.texts()[0].startswith("It is ") and self.texts()[0].endswith(" there."))

    def test_fences_and_think_tags_are_found_however_they_are_cut(self):
        text = "Hello\n```hypnomix_tool\n{\"name\": \"x\"}\n```\nbye ``` done"
        for size in range(1, 30):
            f = ST.Fences()
            out = "".join(f.feed(text[i:i + size]) for i in range(0, len(text), size)) + f.end()
            self.assertNotIn("hypnomix_tool", out)
            self.assertNotIn('"name"', out)
            self.assertEqual("".join(out.split()), "Hellobye```done")
            t = ST.ThinkTags()
            got = {"thinking": "", "text": ""}
            src = "<think>a < b</think>\nThe answer"
            for i in range(0, len(src), size):
                for k, p in t.feed(src[i:i + size]):
                    got[k] += p
            for k, p in t.end():
                got[k] += p
            self.assertEqual((got["thinking"], got["text"].strip()), ("a < b", "The answer"))


class Turn(Base):
    """One message, live: thinking, text, two tools and an approval, in order."""
    thinks = True

    def test_everything_is_shown_in_order_while_it_happens(self):
        go = threading.Event()
        self.script([("think", "I need the "), ("think", "session."), "Let me ", ("wait", go), "look.",
                     ("call", "daw_session_overview", {}), ("call", "daw_track_set_mute", {"id": "149", "value": True})],
                    ["The bass is ", "muted."])
        CH.send("mute the bass")
        self.said("Let me")
        live = self.items("assistant")[-1]
        self.assertTrue(live["live"])
        self.assertNotIn("look", live["text"])
        go.set()
        p = self.pending()
        self.assertEqual(self.items("assistant")[-1]["text"].strip(), "Let me look.")
        rows = self.items("tool")
        self.assertEqual([r["state"] for r in rows], ["ok", "run"])
        self.assertEqual(rows[1]["ask"], p["id"])
        self.assertEqual(self.e.writes(), [])
        CH.answer(p["id"], True, digest=p["digest"])
        self.idle()
        want = ["user"] + ["thinking"] + ["assistant", "tool", "tool", "ask"]
        kinds = [i["kind"] for i in self.items()]
        self.assertEqual(kinds[:len(want)], want)
        self.assertEqual(self.texts()[-1], "The bass is muted.")
        self.assertEqual([r["state"] for r in self.items("tool")], ["ok", "ok"])
        self.assertTrue(all("_" not in r["label"] for r in self.items("tool")), self.items("tool"))
        self.assertEqual(len(self.e.writes()), 1)
        th = self.items("thinking")[0]
        self.assertTrue(th["done"])
        self.assertEqual(th["text"], "I need the session." if self.thinks else "")
        self.assertFalse(any(i.get("live") for i in self.items()))

    def next_works(self):
        CH.send("and now?")
        self.idle()
        self.assertEqual(self.texts()[-1], "done")
        for h in CH.CHAT["history"]:
            self.assertTrue(h.get("content") or h.get("tool_calls"), h)

    def test_stop_while_it_thinks(self):
        go = threading.Event()
        self.script([("think", "Hmm"), ("wait", go), "never"])
        CH.send("a")
        self.assertTrue(wait(lambda: self.items("thinking")))
        CH.stop()
        self.idle()
        go.set()
        time.sleep(0.05)
        self.assertEqual(self.texts(), [])
        self.assertTrue(self.items("thinking")[0]["done"])
        self.assertEqual(self.texts("note"), [CH.STOPPED])
        self.next_works()

    def test_stop_in_the_middle_of_the_text(self):
        go = threading.Event()
        s = self.script(["This much ", ("wait", go), "and no more"])
        CH.send("a")
        self.said("This much")
        CH.stop()
        self.idle()
        go.set()
        time.sleep(0.05)
        it = self.items("assistant")[0]
        self.assertEqual((it["text"].strip(), it["stopped"], "live" in it), ("This much", True, False))
        self.next_works()
        self.assertIn("cut off", json.dumps(s.seen[-1], default=str))         # the model knows it did not finish
        self.assertIn("This much", json.dumps(s.seen[-1], default=str))

    def test_stop_during_a_tool_runs_none_of_the_others(self):
        inside, go = threading.Event(), threading.Event()
        self.script([("call", "list_songs", {}), ("call", "daw_track_set_mute", {"id": "149", "value": True})])
        real = CH.tool

        def slow(name, inp):
            if name == "list_songs":
                inside.set()
                go.wait(10)
            return real(name, inp)
        with mock.patch.object(CH, "tool", slow):
            CH.send("a")
            self.assertTrue(inside.wait(10))
            CH.stop()
            go.set()
            self.idle()
        self.assertEqual([r["name"] for r in self.items("tool")], ["list_songs"])      # it had only to be read to its end
        self.assertEqual(self.e.writes(), [])
        self.assertEqual(self.items("ask"), [])
        self.next_works()

    def test_stop_with_a_card_open_changes_nothing(self):
        self.script([("call", "daw_track_set_mute", {"id": "149", "value": True})])
        CH.send("a")
        p = self.pending()
        CH.stop()
        self.idle()
        self.assertEqual(self.e.writes(), [])
        self.assertEqual(self.items("ask")[0]["answer"], "declined")
        with self.assertRaises(ValueError):
            CH.answer(p["id"], True, digest=p["digest"])                       # the late click
        time.sleep(0.05)
        self.assertEqual(self.e.writes(), [])
        self.next_works()

    def test_stop_right_after_approve_and_before_the_engine(self):
        self.script([("call", "daw_track_set_mute", {"id": "149", "value": True})])
        real = CH.ask_ok

        def ok_then_stop(*a, **k):
            r = real(*a, **k)
            CH.CHAT["stop"] = True
            return r
        with mock.patch.object(CH, "ask_ok", ok_then_stop):
            CH.send("a")
            p = self.pending()
            CH.answer(p["id"], True, digest=p["digest"])
            self.idle()
        self.assertEqual(self.e.writes(), [])
        self.assertNotEqual(self.items("ask")[0]["answer"], "ran")
        self.next_works()

    def test_a_connection_that_breaks_keeps_what_was_said_and_the_next_message_works(self):
        self.script(["So far", ("fail", ConnectionError("peer closed connection without sending complete message body"))])
        CH.send("a")
        self.idle()
        self.assertEqual(self.items("assistant")[0]["text"], "So far")
        self.assertEqual(len(self.items("error")), 1)
        self.next_works()


class TurnClaude(Turn):
    provider = "anthropic"

    def test_a_model_that_refuses_the_summary_setting_is_asked_without_it(self):
        class No(Exception):
            status_code = 400
        s = self.script([("fail", No("thinking.display: not supported"))], ["fine"])
        self.addCleanup(ST._NO_SUMMARY.clear)
        CH.send("a")
        self.idle()
        self.assertEqual(self.texts(), ["fine"])
        self.assertIn("thinking", s.seen[0])
        self.assertNotIn("thinking", s.seen[1])


class TurnCli(Turn):
    provider = "cli"
    thinks = False


class Openers(Base):
    def test_a_service_that_cannot_stream_is_asked_the_plain_way(self):
        class No(Exception):
            status_code = 400
        asked = []

        def create(model, tools, messages, **k):
            asked.append(sorted(k))
            if k:
                raise No("stream is not supported")
            return F.NS(choices=[F.NS(message=F.NS(content="plain", tool_calls=None), finish_reason="stop")], usage=None)
        c = F.NS(base_url="http://nostream", chat=F.NS(completions=F.NS(create=create)))
        self.addCleanup(ST._PLAIN.clear)
        for _ in range(2):
            self.assertEqual(ST.openai_call(c, "m", [], [], ST.Live()).choices[0].message.content, "plain")
        self.assertEqual(asked, [["stream", "stream_options"], [], []])

    def test_a_busy_service_is_asked_again_and_the_first_try_leaves_the_screen(self):
        class Busy(Exception):
            status_code = 503
        self.script(["Hal", ("fail", Busy("overloaded"))], ["Hello."])
        with mock.patch.object(CH, "BUSY_WAITS", (0.01,)):
            CH.send("a")
            self.idle()
        self.assertEqual(self.texts(), ["Hello."])


class Queue(Base):
    def busy(self):
        go = threading.Event()
        s = self.script(["one ", ("wait", go), "two"], ["second answer"], ["third answer"])
        Q.add("first")
        self.said("one")
        return go, s

    def test_what_is_written_meanwhile_waits_can_be_changed_and_goes_in_order(self):
        go, s = self.busy()
        a, b, c = (Q.add(t)["queued"] for t in ("seond", "third", "never mind"))
        Q.edit(a, "second")
        self.assertEqual(Q.remove(c), "never mind")
        v = CH.state(0, 0)["queue"]
        self.assertEqual(([q["text"] for q in v["items"]], v["held"]), (["second", "third"], False))
        go.set()
        self.idle()
        self.assertEqual(self.texts("user"), ["first", "second", "third"])
        self.assertEqual(self.texts(), ["one two", "second answer", "third answer"])
        with self.assertRaises(ValueError):
            Q.edit(a, "too late")

    def test_send_now_stops_the_answer_and_goes_on_with_this_one(self):
        go, s = self.busy()
        Q.add("waits")
        b = Q.add("now")["queued"]
        Q.send_now(b)
        self.idle()
        self.assertEqual(self.texts("user"), ["first", "now", "waits"])
        self.assertTrue(self.items("assistant")[0]["stopped"])
        self.assertEqual(self.texts("note"), [])
        go.set()

    def test_stop_holds_the_queue_and_the_next_message_lets_it_go_on(self):
        go, s = self.busy()
        Q.add("waits")
        CH.stop()
        self.idle()
        go.set()
        time.sleep(0.05)
        self.assertEqual(self.texts("user"), ["first"])
        self.assertTrue(CH.state(0, 0)["queue"]["held"])
        Q.add("mine")
        self.idle()
        self.assertEqual(self.texts("user"), ["first", "mine", "waits"])

    def test_an_error_holds_it_too_and_a_new_chat_keeps_it_as_text(self):
        go = threading.Event()
        self.script([("wait", go), ("fail", ValueError("broken"))])
        Q.add("first")
        self.assertTrue(wait(lambda: CH.CHAT["busy"]))
        Q.add("waits")
        go.set()
        self.idle()
        self.assertTrue(CH.state(0, 0)["queue"]["held"])
        old = CH.CHAT["items"]
        CH.reset()
        self.assertEqual(old[-1]["text"], "Not sent: waits")
        self.assertEqual(CH.state(0, 0)["queue"]["items"], [])

    def test_there_is_an_end_to_it_and_the_route_says_so(self):
        go, s = self.busy()
        for i in range(Q.MAX):
            Q.add(f"m{i}")
        code, out = CH.handle_post("/api/chat/queue", {"op": "add", "text": "one more"})
        self.assertEqual(code, 400)
        self.assertIn("waiting already", out["error"])
        self.assertEqual(CH.handle_post("/api/chat/queue", {"op": "clear"})[1]["queue"]["items"], [])
        self.assertEqual(CH.handle_post("/api/chat/queue", {"op": "add", "text": " "})[0], 400)
        self.assertEqual(CH.handle_post("/api/chat/queue", {"op": "nothing"})[0], 400)
        go.set()

    def test_the_last_message_is_written_again(self):
        s = self.script(["Paris."], ["Rome."])
        Q.add("capital of Frnce?")
        self.idle()
        Q.resend("capital of Italy?")
        self.idle()
        self.assertEqual(self.texts(), ["Paris.", "Rome."])
        self.assertEqual([bool(i.get("replaced")) for i in self.items("user", "assistant")], [True, True, False, False])
        sent = json.dumps(s.seen[-1]["messages"][1:])
        self.assertNotIn("Frnce", sent)
        self.assertNotIn("Paris", sent)
        self.assertIn("Italy", sent)

    def test_written_again_after_a_change_the_model_is_told_that_the_change_is_still_there(self):
        s = self.script([("call", "daw_track_set_mute", {"id": "149", "value": True})], ["Muted."], ["ok"])
        Q.add("mute the bass")
        p = self.pending()
        with self.assertRaises(RuntimeError):
            Q.resend("no")
        CH.answer(p["id"], True, digest=p["digest"])
        self.idle()
        Q.resend("mute the drums")
        self.idle()
        self.assertIn("still in the session", json.dumps(s.seen[-1]["messages"]))


QUESTION = dict(question="Which take?", options=[dict(id="a", label="Take 1", why="Calm", recommended=True), dict(id="b", label="Take 2")])


class Cards(Base):
    def add(self, on=None, **k):
        return K.add("ab", "A or B", dict(a=dict(label="Now"), b=dict(label="New")),
                     [dict(id="ok", label="Approve", style="primary"), dict(id="no", label="Skip")], on_action=on, **k)

    def test_a_press_counts_once_however_often_it_comes(self):
        n, go = [], threading.Event()

        def on(card, action, value):
            n.append(action)
            go.wait(5)
            return dict(state="done", result="Kept the new one")
        i = self.add(on)
        rev = K.get(i)["rev"]
        got = []
        ts = [threading.Thread(target=lambda: got.append(K.act(i, "ok", None, rev))) for _ in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        go.set()
        self.assertTrue(wait(lambda: K.get(i)["state"] == "done"))
        self.assertEqual(n, ["ok"])
        self.assertEqual(sum(g["ok"] for g in got), 1)
        self.assertEqual(K.get(i)["result"], "Kept the new one")
        self.assertFalse(K.act(i, "ok", None, K.get(i)["rev"])["ok"])

    def test_a_press_on_the_card_as_it_was_does_nothing(self):
        n = []
        i = self.add(lambda *a: n.append(1))
        old = K.get(i)["rev"]
        K.update(i, title="Another question")
        r = K.act(i, "ok", None, old)
        self.assertEqual((r["ok"], n, r["card"]["title"]), (False, [], "Another question"))
        for bad in (None, "1", True, 10 ** 9):
            self.assertFalse(K.act(i, "ok", None, bad)["ok"])
        K.update(i, data=dict(note="50 %"), quiet=True)                       # only a number moved: a press still counts
        self.assertTrue(K.act(i, "ok", None, K.get(i)["asked"])["ok"])
        self.assertTrue(wait(lambda: n == [1]))

    def test_a_card_that_fails_says_so(self):
        def on(*a):
            raise ValueError("The file is not there any more.")
        i = self.add(on)
        r = K.act(i, "ok", None, K.get(i)["rev"])
        self.assertEqual((r["ok"], r["card"]["state"], r["card"]["result"]), (False, "failed", "The file is not there any more."))

    def test_an_unknown_action_an_unknown_card_and_an_unknown_type(self):
        i = self.add(lambda *a: None)
        self.assertFalse(K.act(i, "format", None, K.get(i)["rev"])["ok"])
        self.assertIsNone(K.act("nope", "ok", None, 1)["card"])
        with self.assertRaises(ValueError):
            K.add("nosuch", "x")

    def test_fields_are_checked_in_plain_words(self):
        for typ, data in (("choices", dict(question="q", options=[dict(label="a")])),
                          ("choices", dict(question="q", options=[dict(label="a", recommended=True), dict(label="b", recommended=True)])),
                          ("ab", dict(a=dict(label="x"))), ("ab", dict(a=dict(label="x"), b=dict(label="y"), range={"from": 4, "to": 2})),
                          ("slices", dict(seconds=2, cuts=[])), ("file", dict(name="x", url="https://elsewhere.example/x.wav")),
                          ("file", dict(name="x", url="//elsewhere.example/x.wav")), ("job", dict(pct="many"))):
            with self.assertRaises(ValueError, msg=(typ, data)):
                K.add(typ, "t", data)
        self.assertEqual(self.items("card"), [])

    def test_a_question_of_the_model_has_one_answer_and_it_is_the_next_message(self):
        s = self.script([("call", "ask_choice", {"question": "Which take?", "options": ["*Take 1: calm", "Take 2: loud"]})],
                        ["Pick one."], ["Take 2 it is."])
        CH.send("comp it")
        self.idle()
        c = self.items("card")[0]
        self.assertEqual([(o["label"], o["why"], o["recommended"]) for o in c["data"]["options"]], [("Take 1", "calm", True), ("Take 2", "loud", False)])
        r = K.act(c["id"], "choose", "o2", c["rev"])
        self.assertEqual((r["ok"], r["card"]["state"], r["card"]["result"]), (True, "done", "Take 2"))
        self.assertFalse(K.act(c["id"], "choose", "o1", c["rev"])["ok"])
        self.idle()
        self.assertEqual(self.texts("user"), ["comp it", "Take 2"])
        self.assertEqual(self.texts()[-1], "Take 2 it is.")

    def test_something_else_is_free_text(self):
        self.script(["ok"])
        i = K.add("choices", "Which?", dict(QUESTION, reply="chat"))
        r = K.act(i, "other", "both, one after the other", K.get(i)["rev"])
        self.assertTrue(r["ok"], r)
        self.idle()
        self.assertEqual(self.texts("user"), ["both, one after the other"])
        i = K.add("choices", "Which?", dict(QUESTION, reply="chat", other=False))
        self.assertFalse(K.act(i, "other", "x", K.get(i)["rev"])["ok"])

    def test_a_typed_answer_without_an_ai_leaves_the_question_open(self):
        c = CH.load_conf()
        p, d, model, base, _key = CH.active()
        i = K.add("choices", "Which?", dict(QUESTION, reply="chat"))
        with mock.patch.object(CH, "active", lambda provider=None: (p, d, model, base, "")):
            r = K.act(i, "other", "both", K.get(i)["rev"])
        self.assertEqual((r["ok"], r["card"]["state"]), (False, "open"))
        self.assertIn("No AI is connected yet", r["why"])
        self.assertEqual(self.texts("user"), [])
        self.assertEqual(CH.load_conf(), c)
        self.script(["ok"])                                                    # connected now: the same question takes the answer
        self.assertTrue(K.act(i, "other", "both", K.get(i)["rev"])["ok"])
        self.idle()
        self.assertEqual(self.texts("user"), ["both"])

    def test_the_model_can_only_ask_a_question_never_make_a_card_that_acts(self):
        self.assertEqual([t["name"] for t in CH.TOOLS if "card" in t["name"] or "choice" in t["name"]], ["ask_choice"])
        for bad in ({}, {"question": "q", "options": "a, b"}, {"question": "q", "options": ["one"]}, {"question": "", "options": ["a", "b"]}):
            self.assertTrue(K.ask_from_model(bad).startswith("error"), bad)
        self.assertEqual(self.items("card"), [])

    def test_a_card_is_no_way_around_the_approval(self):
        out = []

        def on(card, action, value):
            out.append(K.change("track_set_mute", {"id": "149", "value": True}))
            return dict(state="done" if out[-1][0] else "failed", result=out[-1][1])
        i = self.add(on)
        r = K.act(i, "ok", None, K.get(i)["rev"])
        self.assertEqual(r["card"]["state"], "busy")
        p = self.pending()
        self.assertEqual(self.e.writes(), [])                                  # pressing the card alone changed nothing
        with self.assertRaises(ValueError):
            CH.answer(p["id"], True)                                           # an approval without the digest is none
        time.sleep(0.05)
        self.assertEqual(self.e.writes(), [])
        CH.answer(p["id"], True, digest=p["digest"])
        self.assertTrue(wait(lambda: K.get(i)["state"] == "done"))
        self.assertEqual(self.e.writes(), [("track_set_mute", {"id": "149", "value": True})])
        i = self.add(on)
        K.act(i, "ok", None, K.get(i)["rev"])
        CH.answer(self.pending()["id"], False)
        self.assertTrue(wait(lambda: K.get(i)["state"] == "failed"))
        self.assertEqual(len(self.e.writes()), 1)
        self.idle()

    def test_a_card_changes_nothing_while_the_assistant_works(self):
        go = threading.Event()
        self.script(["a ", ("wait", go), "b"])
        CH.send("x")
        self.said("a")
        self.assertFalse(K.change("track_set_mute", {"id": "149", "value": True})[0])
        go.set()
        self.idle()

    def test_the_route(self):
        i = self.add(lambda c, a, v: dict(state="done", result=f"{a}"))
        code, out = CH.handle_post("/api/chat/card", {"id": i, "action": "no", "rev": K.get(i)["rev"]})
        self.assertEqual((code, out["ok"], out["card"]["result"]), (200, True, "no"))


class Jobs(Base):
    def test_a_job_moves_its_card_can_be_paused_and_says_one_line_without_a_model(self):
        s = self.script()
        step, paused = threading.Semaphore(0), []

        def run(job):
            for n in range(3):
                while not step.acquire(timeout=0.02):
                    job.check()
                job.check()
                job.progress(n * 40, left=10 - n, note=f"Part {n + 1} of 3")
            return "Three versions are ready"
        j = J.start("Making three versions", run, pausable=True)
        c = lambda: K.get(j.card)
        self.assertEqual(c()["actions"][0]["id"], "pause")
        step.release()
        self.assertTrue(wait(lambda: c()["data"]["note"] == "Part 1 of 3"))
        self.assertEqual(CH.state(0, 0)["jobs"][0]["label"], "Making three versions")
        K.act(j.card, "pause", None, c()["asked"])
        self.assertTrue(wait(lambda: c()["data"]["state"] == "paused" and c()["state"] == "open"))
        step.release()
        time.sleep(0.1)
        self.assertEqual(c()["data"]["note"], "Part 1 of 3")
        self.assertEqual(CH.handle_post("/api/chat/job", {"id": j.id, "action": "resume"})[0], 200)
        step.release()
        self.assertTrue(j.ended.wait(5))
        self.assertEqual((c()["state"], c()["data"]["pct"], c()["result"], c()["actions"]), ("done", 100, "Three versions are ready", []))
        self.assertTrue(wait(lambda: self.texts("note") == ["Three versions are ready"]))
        self.assertEqual((s.n, CH.state(0, 0)["jobs"]), (0, []))
        self.assertEqual(CH.handle_post("/api/chat/job", {"id": j.id, "action": "cancel"})[0], 409)

    def test_cancel_and_failure_and_a_follow_up_the_feature_asks_for(self):
        def forever(job):
            while True:
                job.check()
                time.sleep(0.005)
        j = J.start("Long one", forever)
        J.cancel(j.id)
        self.assertTrue(j.ended.wait(5))
        self.assertEqual((K.get(j.card)["state"], K.get(j.card)["result"]), ("expired", "Long one: cancelled"))

        def broken(job):
            raise OSError("the disk is full")
        j = J.start("Broken one", broken)
        self.assertTrue(j.ended.wait(5))
        self.assertIn("the disk is full", K.get(j.card)["result"])
        self.assertEqual(K.get(j.card)["state"], "failed")
        s = self.script(["Here is what I hear."])

        def then(job):
            job.finish("Rendered", ask="Say what changed between the versions.")
        J.start("Render", then).ended.wait(5)
        self.assertTrue(wait(lambda: self.texts()))
        self.assertEqual(self.texts(), ["Here is what I hear."])

    def test_it_goes_on_through_a_new_chat(self):
        go = threading.Event()

        def run(job):
            go.wait(5)
            return "Finished"
        j = J.start("Goes on", run)
        CH.reset()
        self.assertEqual([x["id"] for x in CH.state(0, 0)["jobs"]], [j.id])
        go.set()
        j.ended.wait(5)
        self.assertTrue(wait(lambda: self.texts("note") == ["Finished"]))


class LiveStream(Base):
    """GET /api/chat/stream through the app's own server."""

    def setUp(self):
        super().setUp()
        from hypnomix.app import server as S
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(0))
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.port = self.srv.server_address[1]

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def open(self, page):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", f"/api/chat/stream?since={page.total}&rev={page.rev}")
        return c, c.getresponse()

    def test_a_connection_that_breaks_loses_nothing_and_doubles_nothing(self):
        words = [f"w{i} " for i in range(60)]
        pieces = []
        for w in words:
            pieces += [w, ("sleep", 0.01)]
        self.script([("think", "Hm."), *pieces, ("call", "list_songs", {})], ["The end."])
        CH.send("count")
        page = Page()
        for limit in (3, 2, 4, 10 ** 6):                                      # broken off three times, then to the end
            c, r = self.open(page)
            self.assertEqual(r.getheader("Content-Type"), "text/event-stream; charset=utf-8")
            n = 0
            while n < limit:
                line = r.readline()
                if not line:
                    break
                if line.startswith(b"data: "):
                    page.take(json.loads(line[6:]))
                    n += 1
            c.close()
        self.assertTrue(page.last["idle"])
        self.assertEqual([i["text"] for i in page.items if i["kind"] == "assistant"], ["".join(words).rstrip() + (" " if page.items[2]["text"].endswith(" ") else ""), "The end."])
        self.assertEqual(json.dumps(page.items), json.dumps(CH.state(0, 0)["items"]))

    def test_two_pages_and_a_late_one_show_the_same(self):
        go = threading.Event()
        self.script(["Hello ", ("wait", go), "there."])
        CH.send("hi")
        a, b = Page(), Page()
        ca, ra = self.open(a)
        cb, rb = self.open(b)
        go.set()
        for p, r in ((a, ra), (b, rb)):
            for line in r:
                if line.startswith(b"data: "):
                    p.take(json.loads(line[6:]))
        self.assertEqual(a.items, b.items)
        self.assertEqual(a.items[-1]["text"], "Hello there.")

    def test_an_idle_chat_answers_once_and_closes(self):
        CH.say("note", "x")
        page = Page()
        c, r = self.open(page)
        body = r.read().decode()
        self.assertEqual(body.count("data: "), 1)
        self.assertIn('"idle":true', body)


class Page:
    """What a page does with what it is sent."""

    def __init__(self):
        self.items, self.total, self.rev, self.last = [], 0, 0, None

    def take(self, m):
        at = {i["id"]: n for n, i in enumerate(self.items)}
        for it in m["changed"] + m["items"]:
            if it["id"] in at:
                self.items[at[it["id"]]] = it
            else:
                self.items.append(it)
        self.total, self.rev, self.last = m["total"], m["rev"], m


class Labels(unittest.TestCase):
    def test_every_tool_of_the_app_has_plain_words(self):
        for t in CH.TOOLS:
            s = LB.label(t["name"], {}, {})
            self.assertTrue(s and "_" not in s and s[0].isupper(), (t["name"], s))


if __name__ == "__main__":
    unittest.main()
