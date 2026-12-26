"""The Listening Zone's API (hypnomix/app/listening_api.py): the same desk as Studio Link's, on the app's own server, with the
page's own access; sound in parts; no path in any answer; what HypnoMix made is in the list; an order waits while no agent may start."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import access as AC
from hypnomix.app import chat as CH
from hypnomix.app import diskcare as DC
from hypnomix.app import listening_api as LA
from hypnomix.app import listening_places as LP
from hypnomix.app import picker
from hypnomix.app import remix_desk as RD
from hypnomix.app import server as SV
from tests import _chatfake as F
from tests import _isolate
from tests._listening import Library, tone


class Base(Library, unittest.TestCase):
    def setUp(self):
        self.start()
        self.night = self.renders / "Night Drive"
        tone(self.night / "Slow burn.wav")
        tone(self.night / "Bright.wav", hz=330)

    def songs(self):
        return {s["title"]: s for s in self.ok("GET", "overview")["songs"]}

    def versions(self, title):
        return {r["name"]: [v["version"] for v in r["versions"]] for r in self.songs()[title]["remixes"]}


class Access(Base):
    def test_reads_take_the_cookie_or_the_token_and_nothing_else(self):
        for route in ("overview", "jobs", "audio/night-drive/A-v1.wav", "comments/night-drive/A/1", "voice/x"):
            status, answer = self.ask("GET", route, token=False)
            self.assertEqual((status, answer), (403, {"error": "open the app's own page to do this"}), route)
        cookie = {"Cookie": f"{AC.COOKIE_NAME}={AC.new_session()}"}
        self.assertEqual(self.raw("GET", "audio/night-drive/A-v1.wav", headers=cookie, token=False)[0], 200)
        self.assertEqual(self.raw("HEAD", "audio/night-drive/A-v1.wav", token=False)[0], 403)
        self.assertEqual(self.ask("GET", "overview", headers={"X-Hypnomix": "wrong"}, token=False)[0], 403)

    def test_a_write_needs_the_token_header_even_with_the_cookie(self):
        cookie = {"Cookie": f"{AC.COOKIE_NAME}={AC.new_session()}"}
        for method, route in (("POST", "rating/night-drive/A/1"), ("POST", "jobs"), ("POST", "folder"), ("POST", "agent"), ("POST", "upload?name=a.wav"),
                              ("POST", "voice/night-drive/A/1"), ("DELETE", "comments/night-drive/A/1/x"), ("DELETE", "jobs/x")):
            self.assertEqual(self.ask(method, route, {"stars": 5}, cookie, token=False)[0], 403, route)
        self.assertFalse((self.desk.home / "state.json").exists())

    def test_another_website_is_refused(self):
        for h in ({"Origin": "https://example.org"}, {"Origin": "http://127.0.0.1:1"}, {"Sec-Fetch-Site": "cross-site"}, {"Host": "example.org"}):
            for method, route in (("GET", "overview"), ("POST", "rating/night-drive/A/1"), ("DELETE", "jobs/x")):
                self.assertEqual(self.ask(method, route, {} if method != "GET" else None, h)[0], 403, (h, method))
            self.assertEqual(self.raw("HEAD", "audio/night-drive/A-v1.wav", headers=h)[0], 403)

    def test_the_script_needs_no_token_and_the_page_can_load_it(self):
        self.assertIn("/listening.js", AC.GET_PUBLIC_ROUTES)
        self.assertTrue(AC.route_requires_token("GET", "/api/remix/overview"))

    def test_strange_requests(self):
        self.ok("GET", "overview")
        for route in ("", "nothing", "snapshots/night-drive/A/1", "audio/night-drive/..%2f..%2fx.wav", "audio/night-drive", "manifest.json"):
            self.assertEqual(self.ask("GET", route)[0], 404, route)
        self.assertEqual(self.ask("POST", "nothing", {})[0], 404)
        self.assertEqual(self.ask("POST", "snapshots/night-drive/A/1", {"snapshot": {"a": 1}})[0], 404)
        self.assertEqual(self.ask("DELETE", "version/night-drive/A/1")[0], 404)
        self.assertEqual(self.raw("POST", "rating/night-drive/A/1", b"[1]")[0], 400)
        self.assertEqual(self.raw("POST", "rating/night-drive/A/1", b"{")[0], 400)
        self.assertEqual(self.raw("POST", "rating/night-drive/A/1", b"x" * (RD.MAX_JSON + 1))[0], 413)
        self.assertEqual(self.ask("POST", "rating/night-drive/A/1", {"stars": 6})[0], 400)


class Sound(Base):
    def test_whole_part_end_head_and_past_the_end(self):
        data = (self.night / "Bright.wav").read_bytes()
        route = "audio/night-drive/" + self.songs()["Night Drive"]["remixes"][0]["versions"][0]["file"]
        status, h, body = self.raw("GET", route)
        self.assertEqual((status, h["Content-Type"], h["Accept-Ranges"], body), (200, "audio/wav", "bytes", data))
        status, h, body = self.raw("GET", route, headers={"Range": "bytes=10-19"})
        self.assertEqual((status, h["Content-Range"], body), (206, f"bytes 10-19/{len(data)}", data[10:20]))
        self.assertEqual(self.raw("GET", route, headers={"Range": "bytes=-5"})[2], data[-5:])
        status, h, body = self.raw("GET", route, headers={"Range": f"bytes={len(data)}-"})
        self.assertEqual((status, h["Content-Range"]), (416, f"bytes */{len(data)}"))
        status, h, body = self.raw("HEAD", route)
        self.assertEqual((status, h["Content-Length"], h["X-Content-Type-Options"], body), (200, str(len(data)), "nosniff", b""))
        self.assertEqual(self.raw("HEAD", "audio/night-drive/Z-v1.wav")[0], 404)

    def test_aiff_as_wav_and_only_the_last_copies_stay(self):
        for n in range(6):
            tone(self.renders / "Bounces" / f"Take {n}.aif", seconds=0.5, hz=200 + n, subtype="PCM_24")
        for r in self.songs()["Bounces"]["remixes"]:
            file = r["versions"][0]["file"]
            self.assertEqual(self.raw("HEAD", f"audio/bounces/{file}")[1]["Content-Type"], "audio/aiff")
            status, h, body = self.raw("GET", f"audio/bounces/{file}?wav=1")
            self.assertEqual((status, h["Content-Type"], body[:4]), (200, "audio/wav", b"RIFF"))
        copies = list((self.desk.home / "playable").iterdir())
        self.assertEqual(len(copies), 4)
        self.assertEqual(sf.info(str(copies[0])).subtype, "PCM_24")
        (self.renders / "Bounces" / "Broken.aif").write_bytes(b"FORM and nothing")
        os.utime(self.renders / "Bounces" / "Broken.aif", (time.time() - 60,) * 2)
        letter = next(r["letter"] for r in self.songs()["Bounces"]["remixes"] if r["name"] == "Broken")
        status, answer = self.ask("GET", f"audio/bounces/{letter}-v1.aif?wav=1")
        self.assertEqual((status, answer["error"]), (415, "That file cannot be read. It may be damaged."))

    def test_an_m4a_the_browser_cannot_play_becomes_a_wav_or_a_clear_word(self):
        from hypnomix.core import audio_convert as AC
        (self.renders / "Phone").mkdir()
        song = self.renders / "Phone" / "Idea.m4a"
        song.write_bytes(b"not music")
        os.utime(song, (time.time() - 60,) * 2)
        route = "audio/phone/" + self.songs()["Phone"]["remixes"][0]["versions"][0]["file"] + "?wav=1"

        def made(src, out, **kind):
            return tone(Path(out) / "x.wav", 1)
        with mock.patch.object(AC, "find_ffmpeg", return_value=None), mock.patch.object(LA, "AFCONVERT", str(self.root / "none")):
            status, answer = self.ask("GET", route)
            self.assertEqual(status, 415)
            self.assertIn("needs FFmpeg", answer["error"])
            self.assertEqual(self.ok("GET", "loudness/phone/A/1"), {"lufs": None, "peak": None})
        with mock.patch.object(AC, "find_ffmpeg", return_value="ffmpeg"), mock.patch.object(AC, "transcode_to_wav", made):
            status, h, body = self.raw("GET", route)
        self.assertEqual((status, h["Content-Type"], body[:4]), (200, "audio/wav", b"RIFF"))
        self.assertEqual([p.name for p in (self.desk.home / "playable").iterdir() if p.is_dir()], [])
        self.assertEqual(song.read_bytes(), b"not music")

    def test_loudness_is_measured_once_and_again_when_the_file_changes(self):
        loud = tone(self.renders / "Pair" / "Pair v1.wav", 2, 1000, rate=48000)
        got = self.ok("GET", "loudness/pair/A/1")
        self.assertAlmostEqual(got["lufs"], -23.0, delta=0.3)         # a 1 kHz tone of -20 dBFS in one channel
        self.assertAlmostEqual(got["peak"], -20.0, delta=0.1)
        with mock.patch.object(LA, "_measure", side_effect=AssertionError("measured twice")):
            self.assertEqual(self.ok("GET", "loudness/pair/A/1"), got)
        sf.write(str(loud), np.zeros(48000), 48000)
        os.utime(loud, (time.time() - 30,) * 2)
        self.assertEqual(self.ok("GET", "loudness/pair/A/1"), {"lufs": None, "peak": None})
        self.assertEqual(self.ask("GET", "loudness/pair/A/9")[0], 404)
        self.assertEqual(self.ask("GET", "loudness/pair")[0], 404)


class Feedback(Base):
    def test_stars_notes_and_approval_come_back(self):
        self.ok("POST", "rating/night-drive/A/1", {"stars": 4})
        note = self.ok("POST", "comments/night-drive/A/1", {"text": "The voice is too quiet", "t": 1.25})["comment"]
        v = self.songs()["Night Drive"]["remixes"][0]["versions"][0]
        self.assertEqual((v["rating"], v["commentCount"]), (4, 1))
        self.assertEqual(self.ok("GET", "comments/night-drive/A/1")["comments"], [note])
        self.ok("DELETE", f"comments/night-drive/A/1/{note['id']}")
        self.assertEqual(self.ok("GET", "comments/night-drive/A/1")["comments"], [])
        self.ok("POST", "rating/night-drive/A/1", {"stars": None})
        self.assertIsNone(self.songs()["Night Drive"]["remixes"][0]["versions"][0]["rating"])
        self.assertEqual(self.ask("DELETE", "version/night-drive/A/1")[0], 404)
        self.assertTrue((self.night / "Bright.wav").exists())

    def test_a_recording(self):
        status, h, body = self.raw("POST", "voice/night-drive/A/1?t=1.5", b"sound", {"Content-Type": "audio/webm;codecs=opus"})
        answer = json.loads(body)
        self.assertEqual((status, answer["url"], answer["t"]), (201, f"/api/remix/voice/{answer['id']}", 1.5))
        self.ok("POST", "comments/night-drive/A/1", {"text": "Spoken note", "t": 1.5, "voice": answer["id"]})
        self.assertEqual(self.raw("GET", f"voice/{answer['id']}")[::2], (200, b"sound"))
        self.assertEqual(self.raw("POST", "voice/night-drive/A/1", b"x", {"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.raw("POST", "voice/night-drive/A/1", None, {"Content-Type": "audio/webm", "Content-Length": str(RD.MAX_RECORDING + 1)})[0], 413)

    def test_it_is_the_desk_studio_link_has_and_works_with_studio_link_off(self):
        self.assertFalse(self.studio.running)
        self.assertFalse(self.desk.on)
        self.ok("POST", "rating/night-drive/A/1", {"stars": 5})
        self.ok("POST", "comments/night-drive/A/1", {"text": "Lovely"})
        phone = self.studio.desk.answer("GET", "api/owner/overview", {}, {})[1]["songs"]
        self.assertEqual([(v["rating"], v["commentCount"]) for v in phone[0]["remixes"][0]["versions"]], [(5, 1)])
        self.studio.desk.answer("POST", "api/owner/rating/night-drive/A/1", {}, {"stars": 2})
        self.assertEqual(self.songs()["Night Drive"]["remixes"][0]["versions"][0]["rating"], 2)

    def test_studio_link_going_off_leaves_the_pages_watcher_running(self):
        self.ok("GET", "overview")
        self.desk.start()
        thread = self.desk._thread
        self.desk.stop()
        self.assertIs(self.desk._thread, thread)
        self.assertTrue(thread.is_alive())
        self.desk.stop("page")
        self.assertIsNone(self.desk._thread)


class Made(Base):
    """The library with songs HypnoMix made itself."""

    def setUp(self):
        super().setUp()
        out = LP.roots()["out"]
        tone(out / "master" / "Harbor (master).wav", age=300)
        tone(out / "master" / "Harbor (master 2).wav", age=200)
        tone(out / "automix" / "Harbor" / "Harbor (automix).wav", age=400)
        tone(LP.roots()["exports"] / "Skyline.wav", age=100)


class WhatHypnoMixMade(Made):
    def test_a_mix_a_master_and_an_export_are_there_and_a_phone_does_not_see_them(self):
        self.assertEqual(self.versions("Harbor"), {"Mix": ["1"], "Master": ["2", "1"]})
        songs = self.songs()
        self.assertEqual(set(songs), {"Harbor", "Skyline", "Night Drive"})
        self.assertEqual([songs[t]["made"] for t in ("Harbor", "Skyline", "Night Drive")], [True, True, False])
        phone = [s["title"] for s in self.desk.answer("GET", "api/owner/overview", {}, {})[1]["songs"]]
        self.assertEqual(phone, ["Night Drive"])
        file = songs["Harbor"]["remixes"][0]["versions"][0]["file"]
        with self.assertRaises(RD.Refused):
            self.desk.answer("GET", f"audio/{songs['Harbor']['slug']}/{file}", {}, {})
        self.assertEqual(self.raw("GET", f"audio/{songs['Harbor']['slug']}/{file}")[0], 200)

    def test_a_new_version_of_a_master_keeps_every_file_and_its_letter(self):
        song = self.songs()["Harbor"]
        master = next(r for r in song["remixes"] if r["name"] == "Master")
        job = self.ok("POST", "jobs", {"kind": "fix", "slug": song["slug"], "letter": master["letter"], "version": "2", "note": "Less bass", "t": 1})["job"]
        before = {p: p.read_bytes() for p in self.root.rglob("*.wav")}
        self.assertEqual(self.desk.add(job["id"], str(tone(self.root / "agent" / "new.wav", hz=500))), (master["letter"], "3"))
        self.desk.done(job["id"])
        shown = next(j for j in self.ok("GET", "jobs")["jobs"] if j["id"] == job["id"])
        self.assertEqual((shown["status"], shown["resultVersion"]), ("done", "3"))
        after = next(r for r in self.songs()["Harbor"]["remixes"] if r["name"] == "Master")
        self.assertEqual([(v["version"], v["pending"], v["isDefault"]) for v in after["versions"]], [("3", True, False), ("2", False, True), ("1", False, False)])
        self.ok("POST", f"review/{song['slug']}/{master['letter']}/3", {"approve": True})
        self.assertTrue(all(p.read_bytes() == b for p, b in before.items()))

    def test_a_version_waits_for_a_decision_until_there_is_one(self):
        song = self.songs()["Harbor"]
        letter = next(r["letter"] for r in song["remixes"] if r["name"] == "Master")
        waiting = lambda: [(w["song"], w["version"]) for w in self.ok("GET", "waiting")["waiting"]]
        self.assertEqual(waiting(), [])
        job = self.ok("POST", "jobs", {"kind": "fix", "slug": song["slug"], "letter": letter, "version": "2", "note": "Less bass"})["job"]
        self.desk.add(job["id"], str(tone(self.root / "agent" / "new.wav", hz=500)))
        self.desk.done(job["id"])
        self.assertEqual(waiting(), [("Harbor", "3")])
        review = f"review/{song['slug']}/{letter}/3"
        shown = lambda: next(v for r in self.songs()["Harbor"]["remixes"] if r["letter"] == letter for v in r["versions"] if v["version"] == "3")
        self.ok("POST", review, {"approve": False, "declined": True})
        self.assertEqual((waiting(), shown()["declined"], shown()["pending"], shown()["isDefault"]), ([], True, True, False))
        self.ok("POST", review, {"approve": False})                  # Undo
        self.assertEqual((waiting(), "declined" in shown()), ([("Harbor", "3")], False))
        self.ok("POST", review, {"approve": True})
        self.assertEqual((waiting(), shown()["approved"]), ([], True))
        self.ok("POST", review, {"approve": False})
        self.ok("POST", "jobs", {"kind": "fix", "slug": song["slug"], "letter": letter, "version": "3", "note": "Still too loud"})
        self.assertEqual(waiting(), [])                              # sent back

    def test_disk_care_leaves_a_rated_song_alone(self):
        song = self.songs()["Skyline"]
        self.assertNotIn("skyline.wav", DC.listened_to())
        self.ok("POST", f"rating/{song['slug']}/A/1", {"stars": 5})
        self.assertIn("skyline.wav", DC.listened_to())


class WhatTheChatHears(Made):
    """The line the page puts under a message ("[Listening: ...]") says for the AI which file is meant."""

    def test_the_file_and_the_second(self):
        tone(self.night / "Slow burn v2.wav")
        for line, files, at in (('"Night Drive", Slow burn, v2 at 0:01, rated 3 of 5', [self.night / "Slow burn v2.wav"], 1),
                                ('"Night Drive", Bright, v1 at 1:02:03', [self.night / "Bright.wav"], 3723),
                                ('"Harbor", Master, v1 at 0:00', [LP.roots()["out"] / "master" / "Harbor (master).wav"], 0),
                                ('"Skyline", Main version, v1 at 0:07', [LP.roots()["exports"] / "Skyline.wav"], 7)):
            with self.subTest(line):
                found, second = LA.heard(f"Is this too loud?\n\n[Listening: {line}]")
                self.assertEqual(([Path(f).resolve() for f in found], second), ([f.resolve() for f in files], at))

    def test_what_is_not_there_gives_nothing(self):
        for text in ("", None, "Hello", '[Listening: "Night Drive", Bright, v9 at 0:01]', '[Listening: "Nobody", v1 at 0:01]', "[Listening: ../../etc/passwd at 0:01]",
                     'I typed [Listening: "Night Drive", Bright, v1 at 0:01] in the middle'):
            self.assertEqual(LA.heard(text)[0], [], text)
            self.assertEqual(CH._heard_note(text), "", text)

    def test_only_the_ai_reads_the_path(self):
        text = 'Is this too loud?\n\n[Listening: "Night Drive", Bright, v1 at 0:01]'
        note = CH._heard_note(text)
        self.assertIn("Bright.wav", note)
        self.assertIn("start_sec 0, end_sec 11", note)
        with mock.patch.object(LA, "heard", side_effect=OSError("gone")):      # a folder that cannot be read stops no message
            self.assertEqual(CH._heard_note(text), "")
        with tempfile.TemporaryDirectory(prefix="hypnomix-heard-") as td, mock.patch.object(CH, "CONF", Path(td) / "ai.json"):
            _isolate.fresh_chat()
            self.addCleanup(_isolate.fresh_chat)
            CH.update_settings(F.SETTINGS["openai"])
            script = F.Script(["Let me look."])
            for p in script.patches():
                p.start()
                self.addCleanup(p.stop)
            CH.send(text)
            end = time.time() + 20
            while CH.CHAT["busy"] and time.time() < end:
                time.sleep(0.02)
            self.assertIn("Bright.wav", json.dumps(script.seen[0]["messages"]))
            self.assertEqual(next(i["text"] for i in CH.CHAT["items"] if i["kind"] == "user"), text)
            self.assertNotIn("Bright.wav", json.dumps(CH.CHAT["items"]))

    def test_a_file_name_is_shown_on_this_computer_and_not_on_a_phone(self):
        here = self.songs()["Night Drive"]["remixes"][0]["versions"][0]
        self.assertEqual(here["name"], "Bright.wav")
        phone = self.desk.answer("GET", "api/owner/overview", {}, {})[1]["songs"][0]["remixes"][0]["versions"][0]
        self.assertNotIn("name", phone)


class Folder(Base):
    def test_choosing_another_folder_and_going_back(self):
        other = self.root / "Albums"
        tone(other / "Loose one.wav")
        tone(other / "First album" / "Dawn" / "Dawn.wav")
        with mock.patch.object(picker, "open_folder", return_value=str(other)) as window:
            answer = self.ok("POST", "folder", {"choose": True})
        self.assertEqual(window.call_count, 1)
        self.assertEqual(answer["folder"], {"name": "Albums", "standard": False, "there": True, "readable": True})
        self.assertEqual({s["title"] for s in answer["songs"]}, {"Loose one", "Dawn"})
        self.assertEqual([s["title"] for s in self.desk.answer("GET", "api/owner/overview", {}, {})[1]["songs"]], ["Night Drive"])
        with mock.patch.object(picker, "open_folder", return_value=None):
            self.assertTrue(self.ok("POST", "folder", {"choose": True})["cancelled"])
        self.assertEqual(self.ok("GET", "overview")["folder"]["name"], "Albums")
        self.assertEqual({s["title"] for s in self.ok("POST", "folder", {"standard": True})["songs"]}, {"Night Drive"})

    def test_a_folder_that_makes_no_sense(self):
        self.assertEqual(self.ask("POST", "folder", {"folder": str(self.root / "gone")})[0], 400)
        self.assertEqual(self.ask("POST", "folder", {"folder": "music"})[0], 400)
        self.assertEqual(self.ask("POST", "folder", {"folder": Path(self.root).anchor})[0], 400)
        self.assertEqual(self.ask("POST", "folder", {})[0], 400)
        with mock.patch.object(picker, "open_folder", side_effect=picker.PickUnavailable("no")):
            self.assertEqual(self.ask("POST", "folder", {"choose": True})[0], 409)

    def test_an_empty_library_and_a_folder_that_is_gone_are_no_errors(self):
        for f in self.night.iterdir():
            f.unlink()
        self.assertEqual(self.ok("GET", "overview")["songs"], [])
        self.night.rmdir()
        self.renders.rmdir()
        answer = self.ok("GET", "overview")
        self.assertEqual((answer["songs"], answer["folder"]["there"]), ([], False))

    def test_a_dropped_song_is_kept_as_a_new_file(self):
        data = (self.night / "Bright.wav").read_bytes()
        self.night.joinpath("Bright.wav").unlink()
        for f in self.night.iterdir():
            f.unlink()
        self.night.rmdir()
        self.renders.rmdir()                                        # nobody has made it yet
        status, _, body = self.raw("POST", "upload?name=My%20Song%20(master).wav&changed=1700000000000", data)
        self.assertEqual((status, json.loads(body)["song"]), (201, "My Song"))
        kept = self.renders / "My Song" / "My Song (master).wav"
        self.assertEqual((kept.read_bytes(), int(kept.stat().st_mtime)), (data, 1700000000))
        self.assertEqual(self.raw("POST", "upload?name=My%20Song%20(master).wav", data)[0], 201)
        self.assertEqual(sorted(p.name for p in kept.parent.iterdir()), ["My Song (master) (2).wav", "My Song (master).wav"])
        for name in ("x.txt", ".wav", "", "a.exe"):
            self.assertEqual(self.raw("POST", f"upload?name={name}", data)[0], 400, name)
        self.assertEqual(self.raw("POST", "upload?name=a.wav", b"")[0], 400)
        self.assertEqual(self.raw("POST", "upload?name=..%2F..%2Fup.wav", data)[0], 201)
        self.assertTrue((self.renders / "up" / "up.wav").exists())
        self.assertEqual([p for p in self.root.rglob("*.part")], [])


class Orders(Base):
    ORDER = {"kind": "fix", "slug": "night-drive", "letter": "A", "version": "1", "note": "Less bass"}

    def test_with_the_switch_off_an_order_waits_and_starts_once_it_is_on(self):
        self.program = "t3"
        o = self.ok("GET", "overview")["agent"]
        self.assertEqual(o, {"on": False, "ready": False, "found": True, "program": "T3 Code", "folder": ""})
        job = self.ok("POST", "jobs", self.ORDER)["job"]
        with mock.patch.object(RD.Desk, "_run", return_value="thread-1") as run:
            self.desk.start_next()
            self.assertEqual(run.call_count, 0)
            self.assertEqual(self.ok("GET", "jobs")["jobs"][0]["status"], "pending")
            self.assertIsNone(self.ok("GET", "jobs")["runner"])
            self.assertEqual(self.ask("POST", "agent", {"on": True})[0], 409)           # no project folder yet
            answer = self.ok("POST", "agent", {"on": True, "folder": str(self.project)})
            self.assertEqual((answer["on"], answer["ready"], answer["folder"]), (True, True, "project"))
            self.assertFalse(self.desk.on)                                              # phones stay off
            for _ in range(100):
                if self.ok("GET", "jobs")["jobs"][0]["status"] == "claimed":
                    break
                time.sleep(0.05)
            self.assertEqual(run.call_count, 1)
        self.assertEqual(self.ok("GET", "jobs")["jobs"][0]["id"], job["id"])
        prompt = run.call_args[0][3]
        self.assertIn("> Less bass", prompt)
        self.assertIn("from HypnoMix on this computer", prompt)

    def test_a_phones_order_still_needs_the_phones_switch(self):
        self.program = "t3"
        self.desk.set(agent=True, folder=str(self.project))
        self.desk.answer("POST", "api/owner/jobs", {}, self.ORDER)
        with mock.patch.object(RD.Desk, "_run", return_value="") as run:
            self.desk.start_next()
        self.assertEqual(run.call_count, 0)

    def test_choosing_the_agents_folder_and_cancelling(self):
        self.program = "t3"
        with mock.patch.object(picker, "open_folder", return_value=None):
            self.assertTrue(self.ok("POST", "agent", {"on": True, "choose": True})["cancelled"])
        self.assertFalse(self.desk.switches()["agent"])
        self.assertEqual(self.ask("POST", "agent", {"on": "yes"})[0], 400)
        self.program = None
        status, answer = self.ask("POST", "agent", {"on": True, "folder": str(self.project)})
        self.assertEqual((status, answer["error"]), (409, "T3 Code was not found on this computer."))
        self.assertFalse(self.ok("POST", "agent", {"on": False})["on"])

    def test_a_waiting_order_can_be_taken_back_and_the_same_order_twice_is_one(self):
        first = self.raw("POST", "jobs", json.dumps(self.ORDER), {"Idempotency-Key": "k1"})
        self.assertEqual(first[2], self.raw("POST", "jobs", json.dumps(self.ORDER), {"Idempotency-Key": "k1"})[2])
        jobs = self.ok("GET", "jobs")["jobs"]
        self.assertEqual(len(jobs), 1)
        self.ok("DELETE", f"jobs/{jobs[0]['id']}")
        self.assertEqual(self.ok("GET", "jobs")["jobs"], [])


class NoPaths(Made):
    def test_no_answer_holds_a_path(self):
        self.program = str(self.root / "bin" / "t3")
        song = self.songs()["Harbor"]
        place = f"{song['slug']}/A/1"
        said = [self.ok("GET", "overview"), self.ok("POST", f"rating/{place}", {"stars": 3}), self.ok("POST", f"comments/{place}", {"text": "x"}),
                self.ok("GET", f"comments/{place}"), self.ok("POST", "folder", {"folder": str(self.project)}), self.ok("POST", "folder", {"standard": True}),
                self.ok("POST", "agent", {"on": True, "folder": str(self.project)}), self.ok("POST", "agent", {"on": False}),
                self.ok("POST", "jobs", dict(Orders.ORDER, slug=song["slug"])), self.ok("GET", "jobs"),
                self.ask("GET", "audio/x/y.wav"), self.ask("POST", "folder", {"folder": str(self.root / "gone")})]
        text = json.dumps(said)
        for part in (self.root.name, "hypnomix-out", SV.TOKEN):
            self.assertNotIn(part, text)
        self.assertNotIn(str(self.root).replace("\\", "\\\\"), text)


if __name__ == "__main__":
    unittest.main()
