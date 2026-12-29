"""v2.3.2 performance, security and real-bug ratchet (R2): every test here failed before its fix.

Covers: the shipped HypnoJam copy (the engine is a 1.9 GB optional download, not "25 GB, not released"), a lazy
scipy.signal import in the renderer, the stem-batch queue (damaged notes, "~user" paths, big folders, the running
queue's limit, a paused batch holding the one-split turn, an item stuck "running", a leaked file handle), the unlock
code (owner's token never locked out, a loop of page loads can not push the code out), Studio Link's per-device
connection cap, the Remix Desk's Idempotency-Key answers, HypnoJam's prompt / file names / partial renders / GPU
probes / daemon error replies, and the amp modeler's tone-match confinement and sample-rate check.
"""
import io
import json
import os
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import wave
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import access as AC
from hypnomix.app import daw_amp_modeler as amp
from hypnomix.app import daw_hypnojam as HJ
from hypnomix.app import daw_stem_batch as B
from hypnomix.app import daw_stems as DS
from hypnomix.app import native_plugins as NP
from hypnomix.app import remix_desk as RD
from hypnomix.app import studio_link as SL
from tests.test_stem_batch import BATCH, Case as StemCase, wav

ROOT = Path(__file__).resolve().parent.parent


def _tmpdir(case):
    d = Path(tempfile.mkdtemp(prefix="hypnomix-r2-")).resolve()
    case.addCleanup(shutil.rmtree, d, True)
    return d


# ---------------------------------------------------------------- 1. shipped product truth
class HypnoJamCopyIsTrue(unittest.TestCase):
    def test_plugins_json_says_the_engine_is_a_1_9_gb_optional_download(self):
        cat = json.loads((ROOT / "native" / "plugins.json").read_text(encoding="utf-8"))
        jam = next(p for p in cat["plugins"] if p["id"] == "hypnojam")
        eng = next(o for o in cat["optional"] if o["id"] == "hypnojam-engine")
        for text in (jam["description"], eng["description"], eng["size_text"]):
            self.assertNotIn("25 GB", text)
            self.assertNotIn("not released", text)
        self.assertEqual(eng["size_text"], "about 1.9 GB")
        self.assertIn("1.9 GB", jam["description"])
        from hypnomix import extras
        self.assertIn(eng["via_extra"], extras.EXTRAS)
        self.assertIn("1.9 GB", extras.EXTRAS[eng["via_extra"]]["size"])

    def test_setup_row_points_to_setup_extras_instead_of_not_published(self):
        cat = json.loads((ROOT / "native" / "plugins.json").read_text(encoding="utf-8"))
        eng = next(o for o in cat["optional"] if o["id"] == "hypnojam-engine")
        with mock.patch.object(NP, "platform_supported", return_value=True):
            view = NP._optional_view(eng)
        self.assertFalse(view["published"])
        self.assertTrue(view["message"].startswith("Download it in Setup > Extras > HypnoJam"), view["message"])
        self.assertNotIn("Not published yet", view["message"])
        # an entry without via_extra keeps the old answer
        with mock.patch.object(NP, "platform_supported", return_value=True):
            self.assertIn("Not published yet", NP._optional_view({"id": "x", "files": []})["message"])

    def test_store_and_wiki_no_longer_say_the_engine_is_unreleased(self):
        cat = json.loads((ROOT / "hypnomix" / "store" / "catalogue.json").read_text(encoding="utf-8"))
        found = []

        def walk(node):
            if isinstance(node, dict):
                if node.get("id") == "hypnojam":
                    found.append(node)
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)

        walk(cat)
        jam = found
        self.assertTrue(jam)
        for it in jam:
            self.assertNotIn("not released", it.get("about", "") + it.get("note", ""))
        for art in ("18-setup.html", "26-features.html"):
            text = (ROOT / "hypnomix" / "app" / "wiki" / "articles" / art).read_text(encoding="utf-8")
            self.assertNotIn("about 25 GB", text, art)
            self.assertNotRegex(text, r"HypnoJam[^<]{0,200}not released yet", art)

    def test_unavailable_details_fallback_points_to_setup_extras_not_unreleased(self):
        with mock.patch.object(HJ, "_engine_offer", return_value=""):
            reason, hint = HJ._unavailable_details(True, None, None, backend="mlx")
        self.assertNotIn("not released", reason.lower())
        self.assertNotIn("not released", hint.lower())
        self.assertIn("engine binary", reason)
        self.assertIn("Setup → Extras → HypnoJam AI Bandmate", hint)
        self.assertIn("1.9 GB", hint)


# ---------------------------------------------------------------- 2. measured start-up win
class RendererImportsScipySignalLazily(unittest.TestCase):
    def test_importing_the_renderer_does_not_load_scipy_signal(self):
        """`from scipy.signal import resample_poly` at the top cost ~0.55 s for `hypnomix names`, sources and every
        command that imports the renderer but never resamples (measured 669 ms -> 90 ms)."""
        code = "import sys, hypnomix.session.render, hypnomix.session.sources; print('scipy.signal' in sys.modules)"
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        out = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=env, capture_output=True, text=True,
                             encoding="utf-8", timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "False")


# ---------------------------------------------------------------- 3. stem batch queue
class StemBatchFixes(StemCase):
    def notes_folder(self):
        d = self.tmp / "app" / "stem-batches"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def test_a_note_without_a_state_or_with_odd_items_is_dropped_and_the_rest_still_load(self):
        d = self.notes_folder()
        now = time.time()
        (d / "a1.json").write_text(json.dumps({"id": "a1", "created": now, "items": []}), encoding="utf-8")
        (d / "a2.json").write_text(json.dumps({"id": "a2", "created": now, "state": "done", "items": [1]}), encoding="utf-8")
        older = {"id": "z9", "created": now, "state": "done", "items": [{"state": "done", "name": "Kept"}]}   # an older version's item
        (d / "z9.json").write_text(json.dumps(older), encoding="utf-8")
        self.restart()
        code, r = DS.handle_get(BATCH)
        self.assertEqual(code, 200)
        self.assertEqual([b["id"] for b in r["batches"]], ["z9"])
        self.assertEqual((r["batches"][0]["items"][0]["name"], r["batches"][0]["items"][0]["placed"]), ("Kept", False))
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["z9.json"])

    def test_a_path_of_an_unknown_user_is_a_bad_request_not_a_crash(self):
        code, r = self.post(items=[{"path": "~no_such_user_hx_r2/a.wav"}], session_dir=str(self.song))
        self.assertEqual(code, 400, r)
        self.assertFalse(r["ok"])

    def test_a_folder_over_the_limit_is_refused_before_any_file_is_read(self):
        d = self.tmp / "big"
        for i in range(5):
            wav(d / f"{i}.wav", i)
        with mock.patch.object(B, "MAX_ITEMS", 2), mock.patch.object(B, "_item", wraps=B._item) as item:
            code, r = self.post(items=[{"path": str(d)}], session_dir=str(self.song))
        self.assertEqual(code, 400)
        self.assertIn("more than 2 clips", r["error"])
        self.assertEqual(item.call_count, 0)

    def test_the_running_queue_keeps_the_same_limit(self):
        self.split.gate = threading.Event()
        a, b, c = (wav(self.tmp / f"{n}.wav", i) for i, n in enumerate("abc", 1))
        with mock.patch.object(B, "MAX_ITEMS", 2):
            first = self.start(a)
            self.assertTrue(self.split.started.wait(10))
            code, r = self.post(items=[{"path": str(p), "clip_id": p.stem} for p in (b, c)], session_dir=str(self.song), mode="vocals")
            self.assertEqual(code, 400, r)
            self.assertEqual(self.get(first["id"])["total"], 1)
        self.split.gate.set()
        self.until(first["id"], "done")

    def test_a_paused_batch_lets_go_of_the_one_split_turn(self):
        self.split.gate = threading.Event()
        v = self.start(wav(self.tmp / "a.wav", 1), wav(self.tmp / "b.wav", 2))
        self.assertTrue(self.split.started.wait(10))
        self.assertEqual(self.post("pause", id=v["id"])[1]["state"], "paused")
        self.split.gate.set()
        end = time.time() + 10
        while self.get(v["id"])["done"] < 1 and time.time() < end:
            time.sleep(0.02)
        self.assertTrue(B._TURN.acquire(timeout=5), "a paused batch still holds the turn: another song's batch never starts")
        B._TURN.release()
        self.post("resume", id=v["id"])
        self.assertEqual(self.until(v["id"], "done")["done"], 2)

    def test_an_item_is_never_left_running_when_the_run_stops_early(self):
        calls = []

        def tell(b, it, job):
            calls.append(it["name"])
            if len(calls) == 1:
                raise RuntimeError("the chat card could not be updated")

        with mock.patch.object(B, "_tell", side_effect=tell):
            v = self.until(self.start(wav(self.tmp / "a.wav", 1))["id"], "stopped")
            self.assertEqual([it["state"] for it in v["items"]], ["waiting"])
            self.post("resume", id=v["id"])
            self.assertEqual(self.until(v["id"], "done")["done"], 1)


class ClipExcerptClosesWhatItOpened(unittest.TestCase):
    def test_a_second_file_that_fails_to_open_does_not_leave_the_first_open(self):
        tmp = _tmpdir(self)
        first = mock.MagicMock()
        infos = [SimpleNamespace(samplerate=8000, channels=1, frames=8000, subtype="PCM_16")] * 2
        with mock.patch("soundfile.info", side_effect=infos), \
                mock.patch("soundfile.SoundFile", side_effect=[first, RuntimeError("it went away")]):
            with self.assertRaises(RuntimeError):
                DS._write_clip_excerpt([tmp / "L.wav", tmp / "R.wav"], 0.5, None, tmp / "out")
        first.close.assert_called_once_with()


# ---------------------------------------------------------------- 4. unlock code
class UnlockCode(unittest.TestCase):
    def setUp(self):
        self.home = _tmpdir(self)
        p = mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(self.home)})
        p.start()
        self.addCleanup(p.stop)
        self.clean()
        self.addCleanup(self.clean)

    @staticmethod
    def clean():
        AC.reset_unlock_rate_limit()
        AC._ONE_TIME_CODES.clear()
        if hasattr(AC, "_LAST_ISSUED"):
            AC._LAST_ISSUED.update(code="", at=0.0)

    def test_wrong_guesses_by_someone_else_never_lock_out_the_owners_token(self):
        for i in range(AC.UNLOCK_MAX_FAILURES + 2):
            self.assertIsNone(AC.consume_unlock_code(f"BAD0-000{i}", "tok-owner-123"))
        self.assertTrue(AC.unlock_rate_limited())
        self.assertIsNotNone(AC.consume_unlock_code("tok-owner-123", "tok-owner-123"))
        AC.reset_unlock_rate_limit()
        for i in range(AC.UNLOCK_MAX_FAILURES):
            AC.consume_unlock_code(f"BAD0-000{i}", "tok-owner-123")
        otc = AC.new_unlock_code()
        self.assertIsNone(AC.consume_unlock_code(otc, "tok-owner-123"))     # one-time codes stay rate-limited

    def test_a_loop_of_page_loads_can_not_push_the_owners_code_out(self):
        with redirect_stdout(io.StringIO()) as said:
            first = AC.issue_unlock_code(port=1)
            for _ in range(AC.MAX_ONE_TIME_CODES + 4):
                again = AC.issue_unlock_code(port=1)
        self.assertEqual(again, first)
        self.assertEqual(said.getvalue().count("one-time access code"), 1)
        self.assertEqual(AC.unlock_code_path(port=1).read_text(encoding="utf-8").strip(), first)
        self.assertIsNotNone(AC.consume_unlock_code(first, "tok"))
        with redirect_stdout(io.StringIO()):
            self.assertNotEqual(AC.issue_unlock_code(port=1), first)          # once used, the next load makes a new one

    def test_parallel_issue_unlock_code_returns_single_live_code_without_eviction(self):
        n_threads = 24
        barrier = threading.Barrier(n_threads)
        results = []
        res_lock = threading.Lock()
        errors = []

        def worker():
            try:
                barrier.wait()
                code = AC.issue_unlock_code(port=1)
                with res_lock:
                    results.append(code)
            except BaseException as exc:
                with res_lock:
                    errors.append(exc)

        with redirect_stdout(io.StringIO()) as said:
            threads = [threading.Thread(target=worker) for _ in range(n_threads)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), n_threads)
        self.assertEqual(len(set(results)), 1)
        self.assertEqual(len(AC._ONE_TIME_CODES), 1)
        self.assertEqual(said.getvalue().count("one-time access code"), 1)
        self.assertIsNotNone(AC.consume_unlock_code(results[0], "tok"))


# ---------------------------------------------------------------- 5. Studio Link connections
class StudioLinkPerDevice(unittest.TestCase):
    def server(self):
        srv = SL.LinkServer.__new__(SL.LinkServer)                 # its slots only: no socket, no thread
        srv._room = threading.BoundedSemaphore(SL.MAX_CONNECTIONS)
        srv._live, srv._live_lock, srv._closed = set(), threading.Lock(), False
        srv._per_address = {}
        srv.shutdown_request = mock.Mock()
        return srv

    def test_one_device_can_not_take_every_connection(self):
        srv = self.server()
        with mock.patch.object(socketserver.ThreadingMixIn, "process_request", lambda self, r, a: None), \
                mock.patch.object(socketserver.ThreadingMixIn, "process_request_thread", lambda self, r, a: None):
            for i in range(SL.MAX_PER_ADDRESS):
                srv.process_request(object(), ("10.0.0.5", i))
            srv.shutdown_request.assert_not_called()
            srv.process_request(object(), ("10.0.0.5", 99))
            self.assertEqual(srv.shutdown_request.call_count, 1)
            srv.process_request(object(), ("10.0.0.6", 1))           # another phone still gets in
            for i in range(SL.MAX_PER_ADDRESS + 2):                  # this computer itself is not capped per address
                srv.process_request(object(), ("127.0.0.1", i))
            self.assertEqual(srv.shutdown_request.call_count, 1)
            for i in range(SL.MAX_PER_ADDRESS):                      # room for the device again once it hangs up
                srv.process_request_thread(object(), ("10.0.0.5", i))
            self.assertNotIn("10.0.0.5", srv._per_address)
            srv.process_request(object(), ("10.0.0.5", 100))
            self.assertEqual(srv.shutdown_request.call_count, 1)

    def test_failed_thread_start_releases_counter_and_semaphore(self):
        srv = self.server()
        req = object()
        with mock.patch.object(socketserver.ThreadingMixIn, "process_request", side_effect=RuntimeError("can't start new thread")):
            with self.assertRaises(RuntimeError):
                srv.process_request(req, ("10.0.0.9", 4321))
        self.assertNotIn("10.0.0.9", srv._per_address)
        self.assertNotIn(req, srv._live)
        # All MAX_CONNECTIONS permits must still be free
        acquired = 0
        while srv._room.acquire(blocking=False):
            acquired += 1
        self.assertEqual(acquired, SL.MAX_CONNECTIONS)
        for _ in range(acquired):
            srv._room.release()


# ---------------------------------------------------------------- 6. Remix Desk Idempotency-Key answers
class RemixDeskAnswers(unittest.TestCase):
    def setUp(self):
        self.home = _tmpdir(self)
        p = mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(self.home)})
        p.start()
        self.addCleanup(p.stop)
        self.desk = RD.Desk()
        self.answers = self.desk.home / "answers"

    def kept(self):
        return sorted(self.answers.iterdir()) if self.answers.is_dir() else []

    def test_two_phones_with_the_same_key_each_get_their_own_answer(self):
        n = []

        def write(method, parts, query, body, kind):
            n.append(body["text"])
            return 201, {"text": body["text"]}

        with mock.patch.object(self.desk, "_write", side_effect=write):
            a = self.desk.answer("POST", "api/owner/comments/x", {}, {"text": "a"}, key="K", device="d1")
            b = self.desk.answer("POST", "api/owner/comments/x", {}, {"text": "b"}, key="K", device="d2")
            again = self.desk.answer("POST", "api/owner/comments/x", {}, {"text": "b"}, key="K", device="d2")
        self.assertEqual((a[1]["text"], b[1]["text"], again[1]["text"]), ("a", "b", "b"))
        self.assertEqual(n, ["a", "b"])                                # the same phone's repeat is still answered once

    def test_requests_refused_as_asked_leave_nothing_behind(self):
        with mock.patch.object(self.desk, "_write", side_effect=RD.Refused(404, "No such route")):
            for i in range(20):
                with self.assertRaises(RD.Refused):
                    self.desk.answer("POST", "api/owner/nope", {}, {}, key=f"k{i}")
        self.assertEqual(self.kept(), [])

    def test_the_kept_answers_are_capped(self):
        with mock.patch.object(RD, "MAX_ANSWERS", 3), \
                mock.patch.object(self.desk, "_write", return_value=(201, {"ok": True})):
            for i in range(6):
                self.desk.answer("POST", "api/owner/comments/x", {}, {}, key=f"k{i}")
                time.sleep(0.01)
        self.assertEqual(len(self.kept()), 3)

    def test_500_refused_is_not_cached_and_can_be_retried_with_same_key(self):
        calls = []

        def flaky(method, parts, query, body, kind):
            calls.append(len(calls) + 1)
            if len(calls) == 1:
                raise RD.Refused(500, "transient disk error")
            return 201, {"attempt": len(calls)}

        with mock.patch.object(self.desk, "_write", side_effect=flaky):
            with self.assertRaises(RD.Refused) as ctx:
                self.desk.answer("POST", "api/owner/comments/x", {}, {"text": "hi"}, key="retry-500")
            self.assertEqual(ctx.exception.status, 500)
            self.assertEqual(self.kept(), [])
            st, out = self.desk.answer("POST", "api/owner/comments/x", {}, {"text": "hi"}, key="retry-500")
            self.assertEqual((st, out), (201, {"attempt": 2}))
            # Completed 2xx response IS cached on subsequent replay
            st2, out2 = self.desk.answer("POST", "api/owner/comments/x", {}, {"text": "hi"}, key="retry-500")
            self.assertEqual((st2, out2), (201, {"attempt": 2}))
        self.assertEqual(calls, [1, 2])

    def test_start_next_handles_disappeared_order_without_stopiteration(self):
        job = {"id": "job-vanish-1", "status": "pending", "here": True, "kind": "fix",
               "slug": "song", "letter": "A", "version": "1", "song": "Song", "comments": [], "note": ""}
        self.desk._save("jobs", [job])

        def vanish_and_return(*args):
            self.desk._save("jobs", [])
            return "thread-vanished"

        with mock.patch.object(self.desk, "runner", return_value=("fake-t3", str(self.home))), \
                mock.patch.object(self.desk, "prompt", return_value="prompt text"), \
                mock.patch.object(self.desk, "_run", side_effect=vanish_and_return):
            # Must not raise StopIteration when order disappears before runner finishes
            self.desk.start_next()

    def test_enter_raises_refused_when_remix_letter_missing_from_list(self):
        song_dir = self.home / "song"
        song_dir.mkdir()
        wav_path = song_dir / "take.wav"
        wav_path.write_bytes(b"RIFFdata")
        fake_song = {"slug": "song", "folder": song_dir, "own": True, "key": "k", "roots": [song_dir]}
        order = {"id": "j1", "slug": "song", "letter": "Z", "kind": "fix"}
        self.desk._save("lists", {"k": {"remixes": [{"letter": "A", "name": "Remix A", "versions": []}]}})
        with mock.patch.object(self.desk, "_find", return_value=(fake_song, None, None)):
            with self.assertRaises(RD.Refused) as ctx:
                self.desk._enter(order, wav_path, None, "deadbeef", "", "")
        self.assertEqual(ctx.exception.status, 404)


# ---------------------------------------------------------------- 7. HypnoJam
class HypnoJamFixes(unittest.TestCase):
    def setUp(self):
        self.tmp = _tmpdir(self)
        self.calls = []
        for p in (mock.patch.object(HJ, "find_mrt_generate_binary", return_value="/opt/mrt/mrt-generate"),
                  mock.patch.object(HJ, "find_gguf_models", return_value=("model.gguf", "codec.gguf")),
                  mock.patch.object(HJ, "find_mrt2_model", return_value=("mrt2.gguf", "codec.gguf")),
                  mock.patch.object(HJ, "compute_backend", return_value="cpu"),
                  mock.patch.object(HJ, "_hypnomix_home", return_value=self.tmp / "home")):
            p.start()
            self.addCleanup(p.stop)
        self.clip = self.tmp / "clip.wav"
        self.clip.write_bytes(b"RIFF")

    def fake_run(self, rc=0, write=True):
        def run(cmd, **kw):
            self.calls.append(list(cmd))
            out = cmd[cmd.index("--wav") + 4] if "--wav" in cmd else cmd[cmd.index("--generate") + 3]
            if write:
                Path(out).write_bytes(b"RIFF partial")
            return subprocess.CompletedProcess(cmd, rc, "", "boom" if rc else "")
        return run

    def test_a_prompt_with_a_nul_or_control_character_is_refused(self):
        for bad in ("a\x00b", "drums\x1b[2J", "x\x7f"):
            with self.assertRaises(ValueError):
                HJ._parse_prompt(bad)
        self.assertEqual(HJ._parse_prompt("  warm\tfunk\n "), "warm\tfunk")

    def test_two_renders_in_the_same_millisecond_never_share_a_file(self):
        with mock.patch.object(HJ.time, "time", return_value=1_700_000_000.0), \
                mock.patch.object(HJ.subprocess, "run", side_effect=self.fake_run()):
            a = HJ.render_accompaniment({"input_path": str(self.clip)})
            b = HJ.render_accompaniment({"input_path": str(self.clip)})
            notes = [{"start": 0.0, "duration": 0.5, "pitch": 60}]
            c = HJ.generate_from_midi({"seconds": 4, "notes": notes})
            d = HJ.generate_from_midi({"seconds": 4, "notes": notes})
        self.assertEqual((a[0], b[0], c[0], d[0]), (200, 200, 200, 200), (a, b, c, d))
        self.assertNotEqual(a[1]["output_path"], b[1]["output_path"])
        self.assertNotEqual(c[1]["output_path"], d[1]["output_path"])
        note_files = [cmd[cmd.index("--notes") + 1] for cmd in self.calls if "--notes" in cmd]
        self.assertEqual(len(set(note_files)), 2)

    def test_a_failed_render_leaves_no_half_written_wav(self):
        with mock.patch.object(HJ.subprocess, "run", side_effect=self.fake_run(rc=3)):
            code, _ = HJ.render_accompaniment({"input_path": str(self.clip)})
            code2, _ = HJ.generate_from_midi({"seconds": 4})
        self.assertEqual((code, code2), (500, 500))
        renders = self.tmp / "home" / "hypnojam-renders"
        self.assertEqual(sorted(p.name for p in renders.iterdir()), [])

        def timeout(cmd, **kw):
            Path(cmd[cmd.index("--wav") + 4]).write_bytes(b"half")
            raise subprocess.TimeoutExpired(cmd, 600)

        with mock.patch.object(HJ.subprocess, "run", side_effect=timeout):
            self.assertEqual(HJ.render_accompaniment({"input_path": str(self.clip)})[0], 504)
        self.assertEqual(sorted(p.name for p in renders.iterdir()), [])

    def test_a_relative_input_starting_with_a_dash_is_passed_as_an_absolute_path(self):
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.tmp)
        (self.tmp / "-x.wav").write_bytes(b"RIFF")
        with mock.patch.object(HJ.subprocess, "run", side_effect=self.fake_run()):
            code, out = HJ.render_accompaniment({"input_path": "-x.wav"})
        self.assertEqual(code, 200, out)
        given = self.calls[0][self.calls[0].index("--wav") + 3]
        self.assertTrue(Path(given).is_absolute(), given)

    def test_note_times_are_bounded(self):
        for bad in ({"start": 1e300, "duration": 1.0, "pitch": 60}, {"start": 0.0, "duration": 1e300, "pitch": 60}):
            self.assertEqual(HJ.generate_from_midi({"seconds": 4, "notes": [bad]})[0], 400)

    def test_gpu_probes_run_once_per_minute_not_on_every_status_poll(self):
        ran = []

        def run(cmd, **kw):
            ran.append(os.path.basename(cmd[0]))
            return subprocess.CompletedProcess(cmd, 1, "", "")

        getattr(HJ, "_GPU_PROBES", {}).clear()
        self.addCleanup(lambda: getattr(HJ, "_GPU_PROBES", {}).clear())
        env = {k: v for k, v in os.environ.items() if k not in ("HYPNOMIX_MRT3_COMPUTE", "HYPNOMIX_MRT3_BACKEND")}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(HJ.sys, "platform", "linux"), \
                mock.patch.object(HJ, "is_apple_silicon", return_value=False), \
                mock.patch.object(HJ.shutil, "which", lambda name: "/usr/bin/" + name), \
                mock.patch.object(HJ.subprocess, "run", side_effect=run):
            for _ in range(3):                                         # three status polls
                self.assertEqual(HJ.preferred_backend(), "unsupported")
        self.assertEqual(ran.count("nvidia-smi"), 1, ran)
        self.assertEqual(ran.count("vulkaninfo"), 1, ran)

    def test_daemon_error_replies_are_closed(self):
        for call in (lambda: HJ._daemon_http_get("/status"), lambda: HJ._daemon_http_post("/config", {"a": 1})):
            fp = io.BytesIO(b'{"error": "busy"}')
            err = urllib.error.HTTPError("http://127.0.0.1:1/x", 503, "busy", {}, fp)
            with mock.patch.object(HJ.loopback, "urlopen", side_effect=err):
                code, data = call()
            self.assertEqual((code, data), (503, {"error": "busy"}))
            self.assertTrue(fp.closed)


# ---------------------------------------------------------------- 8. amp modeler
class AmpModelerConfinement(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(_tmpdir(self)))
        lib = self.tmp / "amps"
        lib.mkdir()
        self.song = self.tmp / "Song"
        (self.song / "audio").mkdir(parents=True)
        for p in (mock.patch.dict(os.environ, {"HYPNOMIX_AMPS_DIR": str(lib), "HYPNOMIX_TONE3000_DIR": str(lib / "t3k")}),
                  mock.patch.object(amp, "_open_session_dir", lambda: self.song)):
            p.start()
            self.addCleanup(p.stop)

    @staticmethod
    def tone(path, sr=48000, sec=0.5):
        t = np.arange(int(sr * sec)) / sr
        sf.write(str(path), (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), sr, subtype="FLOAT")
        return path

    def test_tone_match_reads_a_clip_only_from_inside_the_open_song(self):
        outside = self.tone(self.tmp / "elsewhere.wav")
        code, reply = amp.handle("POST", "/api/daw/amp-modeler/tone-match", {"audio_path": str(outside)})
        self.assertEqual(code, 400, reply)
        self.assertNotIn("analysis", reply)
        inside = self.tone(self.song / "audio" / "di.wav")
        code, reply = amp.handle("POST", "/api/daw/amp-modeler/tone-match", {"audio_path": str(inside)})
        self.assertEqual(code, 200, reply)
        self.assertIn("analysis", reply)

    def test_an_unusable_sample_rate_is_refused_before_the_audio_is_read(self):
        clip = self.song / "audio" / "fast.wav"
        with wave.open(str(clip), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(384000)
            w.writeframes(b"\x00\x01" * 384000)
        real_read = sf.SoundFile.read
        with mock.patch.object(sf.SoundFile, "read", autospec=True, side_effect=real_read) as read:
            with self.assertRaises(amp.AmpError):
                amp._session_clip({"audio_path": str(clip)}, 15.0)
        read.assert_not_called()


class ServerUnlockRoute(unittest.TestCase):
    def test_owner_token_unlocks_over_http_even_after_rate_limit(self):
        import urllib.error
        import urllib.request
        from tests.test_api_fuzz_and_auth_v170 import AppServer
        from hypnomix.app import access as AC

        AC.reset_unlock_rate_limit()
        srv = AppServer()
        self.addCleanup(srv.close)
        self.addCleanup(AC.reset_unlock_rate_limit)

        def post_unlock(code):
            req = urllib.request.Request(
                srv.base + "/api/access/unlock",
                data=json.dumps({"code": code}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, json.loads(r.read().decode("utf-8")), r.headers.get("Set-Cookie", "")
            except urllib.error.HTTPError as e:
                try:
                    return e.code, json.loads(e.read().decode("utf-8")), ""
                finally:
                    e.close()

        for _ in range(AC.UNLOCK_MAX_FAILURES):
            st, _, _ = post_unlock("BAD0-0000")
            self.assertIn(st, (403, 429))
        st_bad, _, _ = post_unlock("BAD0-0001")
        self.assertEqual(st_bad, 429)

        # Owner's full token still unlocks cleanly and clears lockout
        st_ok, body, cookie = post_unlock(srv.token)
        self.assertEqual(st_ok, 200, body)
        self.assertTrue(body.get("unlocked"))
        self.assertIn("hypnomix_session=", cookie)
        self.assertFalse(AC.unlock_rate_limited())


if __name__ == "__main__":
    unittest.main()
