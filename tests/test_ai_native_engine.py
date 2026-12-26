"""The AI Arranger's jobs on the native engine, from the request to the saved files, with a stand-in for `ace-server`
(tests/fixtures/fake_ace_server.py) run as a real process by the real model manager. No model and no program is needed."""
import hashlib
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import ace_native as N
from hypnomix.app import ai_arranger as A
from hypnomix.app import ai_models as M
from hypnomix.core import loopback

FAKE = str(Path(__file__).parent / "fixtures" / "fake_ace_server.py")
SR = 48000


def wait_for(fn, timeout=30, step=0.05):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


SHIPPED = N.PARTS, N.REDO


class Base(unittest.TestCase):
    ram = 32.0
    parts = redo = True                                 # the way it works when it is switched on

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        real = N.launch

        def launch(spec, port, dit):
            argv, cwd, env = real(spec, port, dit)
            return [argv[0], "-B", FAKE] + argv[1:], cwd, env
        self.have = {"native": True, "python": False}
        native = M.ModelSpec(N.MODEL_ID, N.NAME, "MIT", "https://example.invalid", "0" * 40, default_dit=None, launch=launch,
                             installed=lambda s: self.have["native"], native=N)
        python = M.ModelSpec("ace-step-1.5", "ACE-Step 1.5", "MIT", "https://example.invalid", "0" * 40,
                             installed=lambda s: self.have["python"])
        for p in (mock.patch.object(M.paths, "HOME", self.home), mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(self.home)}),
                  mock.patch.object(M, "REGISTRY", {N.MODEL_ID: native, "ace-step-1.5": python}),
                  mock.patch.object(M, "KILL_AFTER_S", 3.0), mock.patch.object(M, "WATCHDOG_S", 0.2),
                  mock.patch.object(N, "find_program", lambda: sys.executable), mock.patch.object(N, "POLL_S", 0.02),
                  mock.patch.object(N, "installed_set", lambda folder: "full"), mock.patch.object(N, "PARTS", self.parts), mock.patch.object(N, "REDO", self.redo),
                  mock.patch.object(N, "total_ram_gb", lambda: self.ram)):
            p.start()
            self.addCleanup(p.stop)
        native.install_dir().mkdir(parents=True, exist_ok=True)
        M._RT.clear()
        with M._S:
            M._J.update(jobs=None, thread=None, runners={})
        A.register()
        self.addCleanup(self.quiet)
        self.song = self.home / "Song"
        self.src = self.wav("bass.wav", 8.0)

    def quiet(self):
        for j in M.jobs():
            if j["state"] in ("queued", "running"):
                M.cancel(j["id"])
        M.shutdown()                                    # a job on a server that will not stop ends with it
        wait_for(lambda: not any(j["state"] in ("queued", "running") for j in M.jobs()))
        M._RT.clear()
        with M._S:
            M._J.update(jobs=None, thread=None)
            M._J["cv"].notify_all()

    def wav(self, name, secs, hz=220.0, amp=0.4):
        t = np.arange(int(secs * SR)) / SR
        y = (amp * np.sin(2 * np.pi * hz * t)).astype("float32")
        p = self.home / name
        sf.write(str(p), np.stack([y, y], 1), SR, subtype="PCM_24")
        return p

    def source(self, at=0.0, secs=8.0):
        return {"path": str(self.src), "position_s": at, "source_offset_s": 0.0, "length_s": secs, "gain_db": 0.0, "muted": False}

    def run_job(self, kind, **params):
        base = {"start_s": 2.0, "end_s": 6.0, "caption": "warm and simple", "bpm": 96, "key": "A minor", "timesignature": "4",
                "count": 1, "seed": 7, "session_dir": str(self.song)}
        j = M.submit(kind, dict(base, **params))
        return wait_for(lambda: (lambda x: x if x["state"] in ("done", "failed", "cancelled") else None)(M.job(j["id"])))

    def seen(self):
        with loopback.urlopen("http://127.0.0.1:%d/seen" % M._rt(N.MODEL_ID)["port"], timeout=10) as r:
            return json.loads(r.read().decode())

    def check_file(self, v, secs):
        y, sr = sf.read(v["path"], always_2d=True)
        self.assertEqual((sr, y.shape), (SR, (int(round(secs * SR)), 2)))
        self.assertEqual(sf.info(v["path"]).subtype, "PCM_24")
        self.assertGreater(np.abs(y).max(), 0.01)
        self.assertLess(np.abs(y).max(), 0.999)
        self.assertEqual(Path(v["path"]).parent.name, "AI Parts")
        return y


class JobTests(Base):
    def test_make_a_part(self):
        before = hashlib.sha256(self.src.read_bytes()).hexdigest()
        j = self.run_job("make_part", part="bass", count=3, sources=[self.source()])
        self.assertEqual(j["state"], "done", j.get("error"))
        vs = j["result"]["variants"]
        self.assertEqual([v["name"] for v in vs], ["Bass (AI 1)", "Bass (AI 2)", "Bass (AI 3)"])
        for v in vs:
            y = self.check_file(v, 4.0)
            self.assertEqual(v["position_s"], 2.0)
            self.assertIsNotNone(v["seed"])
            # a little under the song's own track (a sine of amplitude 0.4), not at full level
            under = 20 * np.log10(A._level_of(y) / (0.4 / 2 ** 0.5))
            self.assertTrue(-4.0 < under < -0.5, under)
        self.assertEqual(j["result"]["wanted"], 3)
        asked = self.seen()
        self.assertEqual([a["request"]["synth_batch_size"] for a in asked], [2, 2])     # two at a time with 32 GB
        r = asked[0]["request"]
        self.assertEqual((r["task_type"], r["bpm"], r["keyscale"], r["timesignature"], r["output_format"]),
                         ("cover-nofsq", 96, "A minor", "4", "wav32"))
        self.assertIn("solo electric bass guitar", r["caption"])
        self.assertIn("warm and simple", r["caption"])
        self.assertIn("-turbo-", r["synth_model"])
        self.assertEqual(asked[0]["parts"], ["audio", "request"])
        self.assertEqual(asked[0]["frames"], A.PART_LEAST_S * SR)       # it plays more than the four seconds that are kept
        self.assertEqual(hashlib.sha256(self.src.read_bytes()).hexdigest(), before)
        self.assertFalse(list((self.home / "ai" / "work").glob("*")))

    def test_make_a_part_with_no_track_ticked(self):
        j = self.run_job("make_part", part="synth", sources=[])
        self.assertEqual(j["state"], "done", j.get("error"))
        self.check_file(j["result"]["variants"][0], 4.0)

    def test_what_make_a_part_refuses(self):
        self.assertIn("instruments", self.run_job("make_part", part="vocals")["error"])
        self.assertIn("Describe", self.run_job("make_part", part="bass", caption="  ")["error"])
        self.assertTrue(self.run_job("make_part", part="bass", count=5)["error"])

    def test_silence_is_not_kept_but_tried_again(self):
        j = self.run_job("make_part", part="bass", caption="ONCE-SILENT", sources=[self.source()])
        self.assertEqual(j["state"], "done", j.get("error"))
        self.assertEqual([d["reason"] for d in j["result"]["dropped"]], ["silent", "silent"])     # two takes at a time
        self.assertEqual(j["result"]["retries"], 1)
        with mock.patch.object(A, "PART_LIMIT_S", 0.001):
            self.assertEqual(self.run_job("make_part", part="bass", caption="SILENT", sources=[self.source()])["state"], "failed")

    def test_a_part_that_does_not_fit_is_never_given_out(self):
        with mock.patch.object(A, "PART_LIMIT_S", 0.001):
            for part, words in (("synth", "OFFKEY"), ("guitar", "RUMBLE"), ("drums", "OFFKEY")):
                j = self.run_job("make_part", part=part, caption=words, sources=[self.source()])
                self.assertEqual(j["state"], "failed")
                self.assertIn("Couldn't make a good %s part this time: %d takes" % (A.PART_LABELS[part].lower(), 2 * A.PART_ROUNDS), j["error"])
                self.assertTrue(any(j["error"].endswith(t) for t in A.TRY_NEXT.values()), j["error"])
        self.assertFalse(list(self.song.rglob("*.wav")))

    def test_the_songs_audio_never_goes_to_the_model(self):
        """Given the song, the model played the song's instruments back; it gets the notes the app wrote."""
        heard = []
        real = A._NativeServer.generate

        def generate(eng, req, *a, **k):
            heard.append(sf.read(req["src_audio_path"], always_2d=True)[0])
            return real(eng, req, *a, **k)
        with mock.patch.object(A._NativeServer, "generate", generate):
            self.assertEqual(self.run_job("make_part", part="drums", sources=[self.source()])["state"], "done")
        song = sf.read(str(self.src), always_2d=True)[0]
        self.assertLess(A.copy_score(heard[0], song, SR), 0.2)

    def test_the_part_follows_the_songs_own_beats(self):
        """A tempo map from the page: the beats speed up, and so do the notes."""
        from hypnomix.app import ai_guide as G
        times = [0.0]
        while times[-1] < 40:
            times.append(times[-1] + 0.7 - 0.004 * len(times))
        got = {}
        real = G.write

        def write(part, words, start_s, end_s, grid, *a, **k):
            got["grid"], got["notes"] = grid, real(part, words, start_s, end_s, grid, *a, **k)
            return got["notes"]
        with mock.patch.object(G, "write", write):
            j = self.run_job("make_part", part="drums", beats={"first": 0, "times": times}, sources=[self.source()])
        self.assertEqual(j["state"], "done", j.get("error"))
        kicks = [n[0] for n in got["notes"] if n[2] == "kick" and n[0] > 0]
        self.assertGreater(len(kicks), 4)
        for t in kicks:
            b = got["grid"].beat(t) * 2
            self.assertLess(abs(b - round(b)), 0.08)

    def test_add_a_part_and_redo_a_section_use_the_same_engine(self):
        j = self.run_job("add_part", part="keyboard", count=2, sources=[self.source()])
        self.assertEqual(j["state"], "done", j.get("error"))
        self.assertEqual(j["result"]["model"], N.MODEL_ID)
        j = self.run_job("redo_section", count=2, source=self.source(), track_name="Gtr: L/R")
        self.assertEqual(j["state"], "done", j.get("error"))
        for v in j["result"]["variants"]:
            self.check_file(v, 4.0)
            self.assertNotRegex(Path(v["path"]).name, r'[<>:"/\\|?*]')
        r = self.seen()[-1]["request"]
        self.assertEqual((r["task_type"], r["repainting_start"], r["repainting_end"]), ("repaint", 2.0, 6.0))
        self.assertIn("-turbo-", r["synth_model"])

    def test_remix_every_strength(self):
        before = hashlib.sha256(self.src.read_bytes()).hexdigest()
        for k, s in enumerate(A.REMIX_STRENGTHS, 1):
            j = self.run_job("remix_clip", strength=s, sources=[self.source()], track_name="Bass")
            self.assertEqual(j["state"], "done", j.get("error"))
            v = j["result"]["variants"][0]
            self.assertEqual((v["name"], v["position_s"]), ("Bass (remix %d)" % k, 2.0))          # the numbers go on
            self.assertEqual(Path(v["path"]).stem, v["name"])
            self.check_file(v, 4.0)
            r = self.seen()[-1]["request"]
            self.assertEqual(r["task_type"], A.REMIX_STRENGTHS[s]["task_type"])
            self.assertIn("-turbo-", r["synth_model"])
        self.assertEqual(hashlib.sha256(self.src.read_bytes()).hexdigest(), before)

    def test_a_remix_stays_close_unless_it_is_told_otherwise(self):
        self.assertEqual(list(A.REMIX_STRENGTHS), ["close", "free", "freest"])
        self.assertEqual(self.run_job("remix_clip", sources=[self.source()])["result"]["strength"], "close")

    def test_a_clip_with_nothing_around_it_goes_round(self):
        """The model fades out at the end of what it gets, so it gets more than is kept, on both sides."""
        t = np.arange(4 * SR) / SR
        ramp = (0.05 + 0.1 * t).astype("float32")                          # louder and louder: every place can be told
        f = self.home / "ramp.wav"
        sf.write(str(f), np.stack([ramp, ramp], 1), SR, subtype="FLOAT")
        got = A._go_round(f, 10.0, 14.0, 10.0, 14.0, 600.0)
        y = sf.read(str(f))[0][:, 0]
        self.assertEqual((got, len(y)), (4.0, 12 * SR))
        for k in range(3):
            np.testing.assert_allclose(y[4 * SR * k:4 * SR * (k + 1)], ramp, atol=1e-4)
        sf.write(str(f), np.stack([ramp, ramp], 1), SR, subtype="FLOAT")
        self.assertEqual(A._go_round(f, 11.0, 12.0, 9.0, 13.0, 4.0), 2.0)  # no room for more
        self.assertEqual(sf.info(str(f)).frames, 4 * SR)

    def test_a_remix_with_a_hole_is_not_given_out(self):
        j = self.run_job("remix_clip", caption="HOLE", end_s=8.0, sources=[self.source()])
        self.assertEqual(j["state"], "failed")
        self.assertIn("Try again", j["error"])
        self.assertEqual(len(self.seen()), A.REMIX_ROUNDS)

    def test_a_rest_in_the_clip_stays_a_rest(self):
        """The model fills the bars where the clip does not play yet. Close and Free keep them silent, Freest is new music."""
        for s, silent in (("close", True), ("free", True), ("freest", False)):
            j = self.run_job("remix_clip", strength=s, caption="RUMBLE", start_s=0.0, end_s=8.0, sources=[self.source(at=3.0)])
            self.assertEqual(j["state"], "done", j.get("error"))
            y = sf.read(j["result"]["variants"][0]["path"])[0]
            self.assertEqual(float(np.abs(y[:int(2.9 * SR)]).max()) == 0.0, silent, s)
            self.assertGreater(float(np.abs(y[int(3.05 * SR):int(3.5 * SR)]).max()), 0.05, s)

    def test_a_hole_shows_also_when_the_clip_has_a_rest_as_long(self):
        j = self.run_job("remix_clip", caption="HOLE", start_s=0.0, end_s=12.0, sources=[self.source(at=4.0)])
        self.assertEqual(j["state"], "failed")
        self.assertEqual(self.run_job("remix_clip", start_s=0.0, end_s=12.0, sources=[self.source(at=4.0)])["state"], "done")

    def test_only_long_rests_count(self):
        y = np.ones((8 * SR, 2), dtype="float32") * 0.2
        y[2 * SR:int(2.6 * SR)] = 0.0                                       # a breath between two notes
        y[4 * SR:6 * SR] = 0.0                                              # two seconds of rest
        g = A._rests(y)
        self.assertTrue((g[:4 * SR] == 1.0).all())
        self.assertTrue(0.0 < g[int(4.2 * SR)] < 1.0)                       # rings out
        self.assertTrue((g[int(4.4 * SR):int(5.96 * SR)] == 0.0).all())
        self.assertTrue((g[6 * SR:] == 1.0).all())

    def test_what_a_remix_refuses(self):
        self.assertIn("style", self.run_job("remix_clip", caption="", sources=[self.source()])["error"])
        self.assertIn("Select a clip", self.run_job("remix_clip", sources=[])["error"])
        self.assertIn("how close", self.run_job("remix_clip", strength="11", sources=[self.source()])["error"])
        self.assertIn("no sound", self.run_job("remix_clip", sources=[self.source(at=60.0)])["error"])

    def test_cancel_stops_the_servers_work_and_the_next_job_runs(self):
        j = M.submit("remix_clip", {"start_s": 0, "end_s": 4, "caption": "SLOW", "count": 1, "sources": [self.source()],
                                    "session_dir": str(self.song)})
        wait_for(lambda: (M.job(j["id"])["progress"] or 0) > 0.12)
        port = M._rt(N.MODEL_ID)["port"]
        M.cancel(j["id"])
        self.assertEqual(wait_for(lambda: M.job(j["id"])["state"] == "cancelled" and "cancelled"), "cancelled")

        def state():
            with loopback.urlopen("http://127.0.0.1:%d/job?id=1" % port, timeout=10) as r:
                return json.loads(r.read().decode())["status"]
        self.assertEqual(wait_for(lambda: state() == "cancelled" and "cancelled"), "cancelled")
        self.assertFalse(list(self.song.rglob("*.wav")))
        k = self.run_job("remix_clip", sources=[self.source()])
        self.assertEqual(k["state"], "done", k.get("error"))
        self.assertEqual(M._rt(N.MODEL_ID)["port"], port)           # the same server, still well

    def test_a_server_that_ignores_cancel_is_stopped(self):
        with mock.patch.object(N, "CANCEL_GRACE_S", 0.3):
            j = M.submit("remix_clip", {"start_s": 0, "end_s": 4, "caption": "STUCK", "count": 1, "sources": [self.source()]})
            wait_for(lambda: (M.job(j["id"])["progress"] or 0) > 0.12)
            proc = M._rt(N.MODEL_ID)["proc"]
            M.cancel(j["id"])
            self.assertIsNotNone(wait_for(lambda: proc.poll() is not None or None))

    def test_errors_reach_the_person(self):
        self.assertIn("out of memory", self.run_job("remix_clip", caption="BROKEN", sources=[self.source()])["error"])
        self.assertIn("Invalid request", self.run_job("remix_clip", caption="REFUSE", sources=[self.source()])["error"])

    def test_the_app_ends_the_server_when_it_quits(self):
        self.run_job("make_part", part="bass")
        proc = M._rt(N.MODEL_ID)["proc"]
        self.assertIsNone(proc.poll())
        self.assertIn(N.MODEL_ID, json.loads((self.home / "ai" / "servers.json").read_text(encoding="utf-8")))
        M.shutdown()
        self.assertIsNotNone(wait_for(lambda: proc.poll() is not None or None))
        self.assertNotIn(N.MODEL_ID, json.loads((self.home / "ai" / "servers.json").read_text(encoding="utf-8")))


class PartsOffTests(Base):
    """As it ships: the checked parts of this engine stay off until nine in ten requests end well."""
    parts = redo = False

    def test_no_new_parts_from_this_engine(self):
        self.assertEqual(SHIPPED, (False, False))
        self.assertEqual([N.offer(self.home)[k] for k in ("parts", "redo")], [False, False])
        for kind in ("make_part", "add_part"):
            for part in ("bass", "vocals")[:1 if kind == "make_part" else 2]:
                j = self.run_job(kind, part=part, count=2, sources=[self.source()])
                self.assertEqual((j["state"], j["error"]), ("failed", N.NO_PARTS))
        j = self.run_job("redo_section", count=2, source=self.source(), track_name="Bass")
        self.assertEqual((j["state"], j["error"]), ("failed", N.NO_REDO))
        self.assertIsNone(M._rt(N.MODEL_ID).get("proc"))                       # refused before a model is started
        self.assertFalse(list(self.song.rglob("*.wav")))

    def test_the_python_engine_still_adds_parts_and_redoes_sections(self):
        self.have.update(python=True)
        self.assertEqual((A._part_engine(M, "bass").id, A._redo_engine(M).id), ("ace-step-1.5", "ace-step-1.5"))
        self.assertEqual(A._ace(M).id, N.MODEL_ID)                              # remix stays with the native one
        with mock.patch.object(N, "REDO", True):
            self.assertEqual(A._redo_engine(M).id, N.MODEL_ID)

    def test_remix_works(self):
        self.assertEqual(self.run_job("remix_clip", sources=[self.source()])["state"], "done")


class ChoiceTests(Base):
    def test_which_engine_does_the_work(self):
        self.assertEqual(A._ace(M).id, N.MODEL_ID)
        self.have.update(python=True)
        self.assertEqual(A._ace(M).id, N.MODEL_ID)
        with mock.patch.object(N, "find_program", lambda: None):
            self.assertEqual(A._ace(M).id, "ace-step-1.5")
        self.have.update(native=False)
        self.assertEqual(A._ace(M).id, "ace-step-1.5")
        for kind, more in (("make_part", {"part": "bass"}), ("remix_clip", {"sources": [self.source()]})):
            self.assertIn("native music model", self.run_job(kind, **more)["error"])

    def test_a_short_part_hears_more_of_the_song(self):
        src = [self.source(0.0, 60.0)]
        lo, hi = A._window(30.0, 34.0, src, 24.0, 600.0)
        self.assertAlmostEqual(hi - lo, 24.0)
        self.assertTrue(lo <= 30.0 and hi >= 34.0)
        self.assertEqual(A._window(0.0, 4.0, [], 24.0, 600.0), (0.0, 4.0))
        lo, hi = A._window(0.0, 4.0, src, 24.0, 600.0)
        self.assertEqual(lo, 0.0)
        self.assertLessEqual(hi, 60.0)


class SmallComputerTests(Base):
    ram = 8.0

    def test_length_and_batch(self):
        j = self.run_job("make_part", part="bass", start_s=0, end_s=200)
        self.assertIn("120 seconds", j["error"])
        j = self.run_job("make_part", part="bass", count=2)
        self.assertEqual(j["state"], "done", j.get("error"))
        self.assertEqual([a["request"]["synth_batch_size"] for a in self.seen()], [1, 1])


class InstallTests(Base):
    def setUp(self):
        super().setUp()
        self.have["native"] = False
        self.stop = {"seen": False}

    def test_download_cancel_and_remove_through_the_manager(self):
        def slow(spec, choice, say, progress, cancelled):
            say("File 1 of 3")
            progress(5, 10)
            while not cancelled():
                time.sleep(0.01)
            raise N.Cancelled()
        with mock.patch.object(N, "download", slow), mock.patch.object(M, "_free_disk_gb", lambda: 100.0):
            e = M.install(N.MODEL_ID, "small")
            self.assertEqual(e["state"], "installing")
            e = wait_for(lambda: (lambda m: m if (m["download"] or {}).get("done") == 5 else None)(M._entry(N.MODEL_ID)))
            self.assertEqual(e["download"], {"done": 5, "total": 10, "choice": "small"})
            with self.assertRaises(ValueError):
                M.remove(N.MODEL_ID)
            M.cancel_install(N.MODEL_ID)
            self.assertTrue(wait_for(lambda: M._entry(N.MODEL_ID)["state"] != "installing"))
            self.assertIsNone(M._entry(N.MODEL_ID)["error"])
        folder = M.REGISTRY[N.MODEL_ID].install_dir()
        (folder / "x.gguf.part").write_bytes(b"1")
        M.remove(N.MODEL_ID)
        self.assertFalse(folder.exists())

    def test_no_download_without_room_or_memory_or_with_a_wrong_size(self):
        with mock.patch.object(N, "download", side_effect=AssertionError("must not start")):
            with mock.patch.object(M, "_free_disk_gb", lambda: 3.0):
                self.assertIn("Not enough free disk", M.install(N.MODEL_ID)["error"])
            with self.assertRaises(ValueError):
                M.install(N.MODEL_ID, "huge")
            self.ram = 4.0
            self.assertIn("needs 8 GB", M.install(N.MODEL_ID)["error"])

    def test_the_python_engine_keeps_its_own_rules(self):
        for fn in (M.cancel_install, M.remove):
            with self.assertRaises(ValueError):
                fn("ace-step-1.5")


class LoudnessTests(unittest.TestCase):
    def test_a_few_high_hits_do_not_make_the_whole_remix_quiet(self):
        t = np.arange(4 * SR) / SR
        ref = np.stack([0.3 * np.sin(2 * np.pi * 220 * t)] * 2, 1).astype(np.float32)
        y = 0.1 * ref
        for at in range(SR // 2, len(y), SR):                       # one hit a second, 9 dB over what the file can hold
            y[at:at + 96] = 0.25 * np.hanning(96)[:, None]
        rms = lambda x: 20 * np.log10(np.sqrt(np.mean(np.square(x, dtype=np.float64))))
        out = A._loud_as(y.astype(np.float32), ref)
        self.assertLessEqual(float(np.max(np.abs(out))), A.PEAK + 1e-4)
        self.assertLess(abs(rms(out) - rms(ref)), 3.5)              # 9 dB softer before
        self.assertLess(float(np.max(np.abs(out[:SR // 4] / np.maximum(np.abs(y[:SR // 4]), 1e-6)))), 12)

    def test_what_fits_is_only_set_to_the_clips_level(self):
        t = np.arange(SR) / SR
        y = np.stack([0.1 * np.sin(2 * np.pi * 220 * t)] * 2, 1).astype(np.float32)
        np.testing.assert_allclose(A._loud_as(y, 3 * y), 3 * y, atol=1e-5)


class RegistryTests(unittest.TestCase):
    def test_the_native_engine_is_offered_first(self):
        self.assertEqual(list(M.REGISTRY), ["ace-step-native", "ace-step-1.5"])
        self.assertIsNone(M.REGISTRY["ace-step-1.5"].native)
        self.assertIs(M.REGISTRY["ace-step-native"].native, N)


class LeftOverTests(Base):
    def test_a_server_whose_app_was_killed_is_ended_by_the_next_start(self):
        import subprocess
        old = subprocess.Popen([sys.executable, "-B", FAKE, "--host", "127.0.0.1", "--port", "0"], stdout=subprocess.DEVNULL,
                               start_new_session=sys.platform != "win32")
        self.addCleanup(lambda: (old.kill(), old.wait()))
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        (self.home / "ai").mkdir(parents=True, exist_ok=True)
        note = self.home / "ai" / "servers.json"
        note.write_text(json.dumps({N.MODEL_ID: {"pid": old.pid, "app": gone.pid, "port": "9"}}), encoding="utf-8")
        M._reap_left_over()
        self.assertIsNone(old.poll())                   # another port: not the process that was written down
        if not M._command_of(old.pid):
            self.skipTest("SKIPPED: this computer does not tell a process's command line, so nothing is ended")
        note.write_text(json.dumps({N.MODEL_ID: {"pid": old.pid, "app": gone.pid, "port": "0"}}), encoding="utf-8")
        M._reap_left_over()
        self.assertIsNotNone(wait_for(lambda: old.poll() is not None or None, 10))


if __name__ == "__main__":
    unittest.main()
