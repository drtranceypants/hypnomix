"""Many clips split one after another (hypnomix/app/daw_stem_batch.py), with a stand-in for the splitter: no model is needed."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

from hypnomix.app import chat_jobs as J, daw_stem_batch as B, daw_stems as DS
from hypnomix.ears import separate as SEP

NAMES = {"4stem": ("Drums", "Bass", "Vocals", "Other"), "vocals": ("Vocals", "Instrumental")}
BATCH = "/api/daw/separate-stems/batch"


def wav(path, tone=1, seconds=0.2, sr=8000):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes(bytes([tone % 256, tone % 60]) * int(sr * seconds))
    return path


class Splitter:
    """Writes small stems. `gate`: each split (or only that of the file `hold`) waits for it. A file whose name has "bad" in it fails."""

    def __init__(self):
        self.seen, self.gate, self.started, self.now, self.most = [], None, threading.Event(), 0, 0
        self.hold = ""

    def __call__(self, src, dest, model="4stem", cancel_event=None, progress_cb=None):
        self.seen.append(Path(src).name)
        self.now += 1
        self.most = max(self.most, self.now)
        try:
            out = {}
            for n in NAMES[model]:
                out[n] = wav(Path(dest) / f"{n}.wav", tone=5)
                progress_cb(0.5, "running")
                self.started.set()
            while self.gate and self.hold in Path(src).name and not self.gate.wait(0.02):
                if cancel_event.is_set():
                    raise RuntimeError("cancelled")
            if "bad" in Path(src).name:
                raise RuntimeError("this file is damaged")
            return out
        finally:
            self.now -= 1


class Case(unittest.TestCase):
    backend = "stems.cpp"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hypnomix-stembatch-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.song = self.tmp / "Song"
        self.song.mkdir()
        self.split = Splitter()
        for p in (mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": str(self.tmp / "app"), "HYPNOMIX_HOME": str(self.tmp / "home")}),
                  mock.patch.object(SEP, "separate_to", self.split),
                  mock.patch.object(DS, "active_backend", lambda *a, **k: self.backend)):
            p.start()
            self.addCleanup(p.stop)
        self.restart()
        self.addCleanup(self.finish)

    def restart(self):
        """The app is started again: only what is on the disk is known."""
        B._LOADED.clear(); B._BATCHES.clear(); B._CLOSING.clear()

    def finish(self):
        if self.split.gate:
            self.split.gate.set()
        for j in list(J.JOBS.values()):
            if j.state in ("run", "paused"):
                j._stop = True
                j._go.set()
            j.ended.wait(10)
        B._LOADED.clear(); B._BATCHES.clear(); B._CLOSING.clear()

    def post(self, action="", **body):
        return DS.handle_post(BATCH + (f"/{action}" if action else ""), body)

    def start(self, *paths, **more):
        items = [p if isinstance(p, dict) else {"path": str(p), "name": p.stem, "clip_id": p.stem} for p in paths]
        code, r = self.post(items=items, session_dir=str(self.song), mode=more.pop("mode", "vocals"), **more)
        self.assertEqual(code, 200, r)
        return r

    def get(self, bid):
        return DS.handle_get(BATCH, {"id": [bid]})[1]

    def until(self, bid, *states, seconds=20):
        end = time.time() + seconds
        while time.time() < end:
            v = self.get(bid)
            if v.get("state") in states:
                return v
            time.sleep(0.02)
        self.fail(f"still {v}")

    def stem_folders(self):
        d = self.song / "stems"
        return sorted(p.name for p in d.iterdir()) if d.is_dir() else []


class Queue(Case):
    def test_one_after_another_and_one_bad_file_stops_nothing(self):
        a, bad, c = (wav(self.tmp / n, i) for i, n in enumerate(("a.wav", "bad.wav", "c.wav"), 1))
        gone = {"path": str(self.tmp / "gone.wav"), "name": "Gone"}
        v = self.until(self.start(a, bad, gone, c)["id"], "done")
        self.assertEqual([it["state"] for it in v["items"]], ["done", "failed", "failed", "done"])
        self.assertEqual((v["done"], v["failed"], v["pct"], v["to_place"]), (2, 2, 100.0, 2))
        self.assertEqual(v["items"][1]["error"], "This file is damaged")
        self.assertEqual(v["items"][2]["error"], "Its audio file is not there any more")
        self.assertEqual(self.split.most, 1)
        self.assertEqual([s["name"] for s in v["items"][0]["stems"]], ["a · Vocals", "a · Instrumental"])
        self.assertEqual(len(self.stem_folders()), 2)     # the bad one left nothing behind
        for f in (self.song / "stems").iterdir():
            self.assertFalse((f / DS.UNFINISHED_MARKER).exists())

    def test_a_failure_is_told_without_the_progress_of_the_splitter(self):
        self.assertEqual(B._plain(RuntimeError("stems-split failed (segment 7/8 | segment 8/8 | error: out of memory)"), {}), "The splitter stopped: out of memory")
        self.assertEqual(B._plain(RuntimeError("stems-split failed (segment 8/8)"), {}), "The splitter stopped before it was done")

    def test_the_chat_shows_the_same_job(self):
        self.split.gate = threading.Event()
        v = self.start(wav(self.tmp / "a.wav"))
        self.assertTrue(self.split.started.wait(10))
        self.assertIn(v["job"], [j["id"] for j in J.running()])
        J.press(v["job"], "cancel")                      # Cancel on its card is Cancel here
        end = time.time() + 20
        while B._BATCHES and time.time() < end:
            time.sleep(0.02)
        self.assertEqual(B._BATCHES, {})                 # nothing was finished, so nothing is left to tell
        self.assertEqual(self.stem_folders(), [])

    def test_the_same_audio_is_split_once(self):
        a = wav(self.tmp / "loop.wav", 3)
        b = Path(shutil.copy(a, self.tmp / "loop copy.wav"))
        other = wav(self.tmp / "other.wav", 4)            # as long as the others, with another sound
        v = self.until(self.start(a, b, other)["id"], "done")
        self.assertEqual(self.split.seen, ["loop.wav", "other.wav"])
        one, two = v["items"][0]["stems"], v["items"][1]["stems"]
        self.assertEqual([s["path"] for s in one], [s["path"] for s in two])
        self.assertEqual([s["name"] for s in two], ["loop copy · Vocals", "loop copy · Instrumental"])

    def test_two_parts_of_one_file_are_two_splits(self):
        a = wav(self.tmp / "long.wav", 3, seconds=2)
        parts = [{"path": str(a), "name": f"part {o}", "clip_id": f"c{o}", "source_offset_s": o, "length_s": 0.5} for o in (0.0, 1.0, 1.0)]
        v = self.until(self.start(*parts)["id"], "done")
        self.assertEqual(len(self.split.seen), 2)
        self.assertEqual([it["seconds"] for it in v["items"]], [0.5, 0.5, 0.5])

    def test_a_folder_stands_for_its_audio_files(self):
        d = self.tmp / "takes"
        wav(d / "b.wav", 2), wav(d / "A.wav", 1), wav(d / ".hidden.wav"), wav(d / "deeper" / "c.wav")
        (d / "notes.txt").write_text("x", encoding="utf-8")
        v = self.start({"path": str(d), "start_beat": 8})
        self.assertEqual([it["name"] for it in v["items"]], ["A", "b"])
        self.assertEqual({it["start_beat"] for it in v["items"]}, {8})          # they come where the folder was dropped
        self.until(v["id"], "done")
        empty = self.tmp / "empty"
        empty.mkdir()
        code, r = self.post(items=[{"path": str(empty)}])
        self.assertEqual((code, r["error"]), (400, "There are no audio files in the folder empty"))

    def test_more_clips_join_the_running_queue_and_a_second_click_adds_nothing(self):
        self.split.gate = threading.Event()
        a, b = wav(self.tmp / "a.wav", 1), wav(self.tmp / "b.wav", 2)
        first = self.start(a)
        self.assertTrue(self.split.started.wait(10))
        code, r = self.post(items=[{"path": str(a), "clip_id": "a"}], session_dir=str(self.song), mode="vocals")
        self.assertEqual((code, r["error"]), (400, "Those clips are in the queue already"))
        second = self.start(b)
        self.assertEqual((second["id"], second["total"], second["added"]), (first["id"], 2, 1))
        self.split.gate.set()
        self.assertEqual(self.until(first["id"], "done")["done"], 2)

    def test_two_songs_are_split_one_at_a_time(self):
        one = self.start(wav(self.tmp / "a.wav", 1), wav(self.tmp / "b.wav", 2))
        self.song = self.tmp / "Other song"
        self.song.mkdir()
        two = self.start(wav(self.tmp / "c.wav", 3))
        self.assertNotEqual(one["id"], two["id"])
        self.until(one["id"], "done"), self.until(two["id"], "done")
        self.assertEqual(self.split.most, 1)


class Hands(Case):
    def test_pause_waits_after_this_clip_and_goes_on(self):
        self.split.gate = threading.Event()
        v = self.start(wav(self.tmp / "a.wav", 1), wav(self.tmp / "b.wav", 2))
        self.assertTrue(self.split.started.wait(10))
        self.assertEqual(self.post("pause", id=v["id"])[1]["state"], "paused")
        self.split.gate.set()
        end = time.time() + 10
        while self.get(v["id"])["done"] < 1 and time.time() < end:
            time.sleep(0.02)
        time.sleep(0.5)
        v = self.get(v["id"])
        self.assertEqual((v["state"], [it["state"] for it in v["items"]]), ("paused", ["done", "waiting"]))
        self.post("resume", id=v["id"])
        self.assertEqual(self.until(v["id"], "done")["done"], 2)

    def test_cancel_keeps_what_is_finished(self):
        self.split.gate, self.split.hold = threading.Event(), "b.wav"
        v = self.start(*(wav(self.tmp / f"{n}.wav", i) for i, n in enumerate("abc", 1)))
        end = time.time() + 20
        while "b.wav" not in self.split.seen and time.time() < end:
            time.sleep(0.01)
        self.post("cancel", id=v["id"])
        v = self.until(v["id"], "cancelled")
        self.assertEqual([it["state"] for it in v["items"]], ["done", "cancelled", "cancelled"])
        self.assertEqual(len(self.stem_folders()), 1)
        self.assertEqual(v["to_place"], 1)

    def test_retry_does_only_the_failed_one(self):
        bad = wav(self.tmp / "bad.wav", 2)
        v = self.until(self.start(wav(self.tmp / "a.wav", 1), bad, mode="4stem")["id"], "done")
        with mock.patch.object(SEP, "separate_to", lambda src, dest, **k: self.split(shutil.copy(src, self.tmp / "good.wav"), dest, **k)):
            self.assertEqual(self.post("retry", id=v["id"], item=v["items"][1]["id"])[0], 200)
            v = self.until(v["id"], "done")
        self.assertEqual([it["state"] for it in v["items"]], ["done", "done"])
        self.assertEqual(self.split.seen, ["a.wav", "bad.wav", "good.wav"])

    def test_one_page_places_the_stems_and_then_the_batch_is_forgotten(self):
        v = self.until(self.start(wav(self.tmp / "a.wav", 1))["id"], "done")
        self.assertTrue(self.post("claim", id=v["id"], page="one")[1]["mine"])
        self.assertFalse(self.post("claim", id=v["id"], page="two")[1]["mine"])
        self.assertTrue(list((self.tmp / "app" / "stem-batches").glob("*.json")))
        self.post("placed", id=v["id"], items=[v["items"][0]["id"]])
        self.assertEqual(DS.handle_get(BATCH)[1]["batches"], [])
        self.assertEqual(list((self.tmp / "app" / "stem-batches").glob("*.json")), [])

    def test_a_page_that_goes_on_with_the_next_clip_keeps_its_claim(self):
        v = self.until(self.start(wav(self.tmp / "a.wav", 1), wav(self.tmp / "b.wav", 2))["id"], "done")
        self.post("claim", id=v["id"], page="one")
        r = self.post("placed", id=v["id"], items=[v["items"][0]["id"]], more=True)[1]
        self.assertEqual(r["to_place"], 1)
        self.assertFalse(self.post("claim", id=v["id"], page="two")[1]["mine"])
        self.assertTrue(self.post("claim", id=v["id"], page="one")[1]["mine"])
        self.post("placed", id=v["id"], items=[v["items"][1]["id"]], more=True)
        self.assertEqual(DS.handle_get(BATCH)[1]["batches"], [])
        self.assertEqual(self.post("placed", id=v["id"], items=[])[0], 200)       # the page says it is through

    def test_a_batch_with_a_failure_stays_until_it_is_dismissed(self):
        v = self.until(self.start(wav(self.tmp / "a.wav", 1), wav(self.tmp / "bad.wav", 2))["id"], "done")
        self.post("placed", id=v["id"])
        self.assertEqual(self.get(v["id"])["to_place"], 0)
        self.post("dismiss", id=v["id"])
        self.assertEqual(DS.handle_get(BATCH)[1]["batches"], [])


class Room(Case):
    def test_a_full_disk_is_said_before_anything_starts(self):
        a, b = wav(self.tmp / "a.wav", 1, seconds=60), wav(self.tmp / "b.wav", 2, seconds=60)
        with mock.patch.object(B, "_free", lambda folder: 300_000_000):
            _, r = self.post(items=[{"path": str(a)}, {"path": str(b)}], session_dir=str(self.song), mode="4stem")
        self.assertFalse(r["ok"])
        self.assertRegex(r["error"], r"^Splitting these 2 clips needs about \d+(\.\d)? [MG]B of free space, and this disk has 0\.3 GB left\.")
        self.assertEqual((self.split.seen, self.stem_folders(), B._BATCHES), ([], [], {}))

    def test_the_size_is_told_without_starting(self):
        a = wav(self.tmp / "a.wav", 1, seconds=60)
        same = Path(shutil.copy(a, self.tmp / "same.wav"))
        _, one = self.post(items=[{"path": str(a)}], session_dir=str(self.song), mode="4stem", check=True)
        _, two = self.post(items=[{"path": str(a)}, {"path": str(same)}], session_dir=str(self.song), mode="4stem", check=True)
        self.assertGreaterEqual(one["need"], 60 * 44100 * 8 * 4 * 2)       # four stems, and the song's copy of each
        self.assertLess(two["need"], one["need"] * 1.7)                    # the same audio needs only a second copy
        self.assertTrue(one["enough"])
        self.assertEqual((self.split.seen, B._BATCHES), ([], {}))


class WithoutTheExtra(Case):
    backend = "none"

    def test_it_says_once_what_to_install(self):
        _, r = self.post(items=[{"path": str(wav(self.tmp / f"{n}.wav", n))} for n in range(3)], session_dir=str(self.song))
        self.assertEqual((r["ok"], r["missing_ml"], r["error"]), (False, True, DS.missing_extra_message("4stem")))
        self.assertEqual(B._BATCHES, {})

    def test_an_extra_that_goes_missing_stops_the_queue_once(self):
        self.backend = "stems.cpp"

        def gone(*a, **k):
            self.split.seen.append("x")
            raise ImportError("no models")
        with mock.patch.object(SEP, "separate_to", gone):
            v = self.until(self.start(wav(self.tmp / "a.wav", 1), wav(self.tmp / "b.wav", 2), mode="4stem")["id"], "stopped")
        self.assertEqual((len(self.split.seen), v["missing_ml"], v["error"]), (1, True, DS.missing_extra_message("4stem")))
        self.assertEqual([it["state"] for it in v["items"]], ["waiting", "waiting"])


class Closing(Case):
    def test_closing_the_app_leaves_no_half_files_and_the_queue_can_go_on(self):
        a, b, c = (wav(self.tmp / f"{n}.wav", i) for i, n in enumerate("abc", 1))
        v = self.start(a)
        self.until(v["id"], "done")
        self.split.gate = threading.Event()
        self.split.started.clear()
        w = self.start(b, c)
        self.assertTrue(self.split.started.wait(10))
        self.assertEqual(len(self.stem_folders()), 2)
        B.shutdown()
        self.assertEqual(len(self.stem_folders()), 1)     # only the finished one
        J.JOBS[w["job"]].ended.wait(10)
        self.restart()
        self.split.gate.set()
        found = {x["id"]: x for x in DS.handle_get(BATCH)[1]["batches"]}
        self.assertEqual((found[v["id"]]["state"], found[v["id"]]["to_place"]), ("done", 1))
        self.assertEqual((found[w["id"]]["state"], found[w["id"]]["waiting"]), ("stopped", 2))
        self.assertEqual(self.split.seen, ["a.wav", "b.wav"])    # nothing starts by itself
        self.assertEqual((v["earlier"], found[v["id"]]["earlier"], found[w["id"]]["earlier"]), (False, True, True))   # so the page asks before it adds these
        self.assertFalse(self.post("resume", id=w["id"])[1]["earlier"])
        self.assertEqual(self.until(w["id"], "done")["done"], 2)

    def test_half_files_of_an_app_that_was_killed_are_removed(self):
        stems = self.song / "stems"
        dead = subprocess.Popen([sys.executable, "-c", ""])
        dead.wait()
        half, kept, own, mine = (stems / n for n in ("a_4stem_0123abcd", "b_4stem_0123abcd", "c_4stem_0123abcd", "My takes"))
        for d in (half, kept, own, mine):
            wav(d / "Drums.wav")
            (d / DS.UNFINISHED_MARKER).write_text(str(dead.pid), encoding="utf-8")
        (kept / DS.UNFINISHED_MARKER).unlink()            # finished
        (own / DS.STEM_MARKER).write_text("{}", encoding="utf-8")    # finished too, the note could not be removed
        self.assertEqual(DS.sweep_unfinished(stems), 1)
        self.assertEqual(self.stem_folders(), sorted([kept.name, own.name, mine.name]))

    def test_a_split_of_a_running_app_is_never_swept(self):
        d = self.song / "stems" / "a_4stem_0123abcd"
        wav(d / "Drums.wav")
        (d / DS.UNFINISHED_MARKER).write_text(str(os.getpid()), encoding="utf-8")
        self.assertEqual(DS.sweep_unfinished(d.parent), 0)
        self.assertTrue(d.is_dir())

    def test_a_damaged_note_is_dropped(self):
        d = self.tmp / "app" / "stem-batches"
        d.mkdir(parents=True)
        (d / "x.json").write_text("{", encoding="utf-8")
        (d / "y.json").write_text(json.dumps({"id": "y"}), encoding="utf-8")
        self.restart()
        self.assertEqual(DS.handle_get(BATCH)[1]["batches"], [])
        self.assertEqual(list(d.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
