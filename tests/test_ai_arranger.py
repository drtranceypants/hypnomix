"""Unit tests for the AI Arranger's musical part (hypnomix/app/ai_arranger.py), against a fake ACE-Step server."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 48000


def tone(freq, secs, sr=SR, amp=0.5):
    t = np.arange(int(secs * sr)) / sr
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def saw(freq, secs, sr=SR, amp=0.5):
    t = np.arange(int(secs * sr)) / sr
    return (amp * (2 * ((t * freq) % 1.0) - 1)).astype(np.float32)


def noise(secs, sr=SR, amp=0.3, seed=1):
    return (amp * np.random.RandomState(seed).randn(int(secs * sr))).astype(np.float32)


def wav_bytes(y, sr=SR):
    import io
    b = io.BytesIO()
    sf.write(b, y, sr, format="WAV", subtype="PCM_24")
    return b.getvalue()


class FakeAce:
    """Minimal ACE-Step stand-in: API.md sections 2 (wrapper), 4 (release_task), 5 (query_result), 11 (/v1/audio)."""

    def __init__(self, plan, polls_pending=0):
        self.plan = plan                # plan(task_index, item_index, body) -> "good"|"noise"|"copy"
        self.polls_pending = polls_pending
        self.bodies, self.tasks, self.blobs, self.queries = [], {}, {}, 0
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, data, ctype="application/json"):
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _wrap(self, data):
                return json.dumps({"data": data, "code": 200, "error": None, "timestamp": 1, "extra": None}).encode()

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/release_task":
                    # Like acestep-api (release_task_audio_paths.py): an absolute source path must sit in the
                    # server's temp folder, which ai_models sets to <home>/ai/work.
                    sp = body.get("src_audio_path")
                    if sp:
                        work = os.path.realpath(os.path.join(os.environ["HYPNOMIX_HOME"], "ai", "work"))
                        if os.path.commonpath([work, os.path.realpath(sp)]) != work:
                            self.send_response(400); self.end_headers()
                            self.wfile.write(b'{"detail":"absolute audio file paths are not allowed"}')
                            return
                    idx = len(outer.bodies)
                    outer.bodies.append(body)
                    tid = "task-%d" % idx
                    outer.tasks[tid] = idx
                    self._send(self._wrap({"task_id": tid, "status": "queued", "queue_position": 1}))
                elif self.path == "/query_result":
                    outer.queries += 1
                    out = []
                    for tid in body["task_id_list"]:
                        idx = outer.tasks[tid]
                        if outer.queries <= outer.polls_pending:
                            out.append({"task_id": tid, "status": 0, "result": "[]"})
                            continue
                        items = outer.make(idx)
                        if items is None:
                            out.append({"task_id": tid, "status": 2, "result": "[]"})
                        else:
                            out.append({"task_id": tid, "status": 1, "result": json.dumps(items)})
                    self._send(self._wrap(out))
                else:
                    self.send_error(404)

            def do_GET(self):
                u = urllib.parse.urlparse(self.path)
                if u.path == "/v1/audio":
                    key = urllib.parse.parse_qs(u.query)["path"][0]
                    self._send(outer.blobs[key], "audio/wav")
                else:
                    self.send_error(404)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def make(self, idx):
        body = self.bodies[idx]
        kinds = [self.plan(idx, i, body) for i in range(body["batch_size"])]
        if "fail" in kinds:
            return None
        src = None
        if body.get("src_audio_path"):
            src, ssr = sf.read(body["src_audio_path"], dtype="float32", always_2d=True)
        items = []
        for i, k in enumerate(kinds):
            n = int(0.0 if src is None else src.shape[0])
            if k == "good":
                y = saw(110, n / SR)
            elif k == "noise":
                y = noise(n / SR, seed=10 + i)
            elif k == "copy":
                y = src[:, 0]
            else:
                raise AssertionError(k)
            key = "t%d_%d" % (idx, i)
            self.blobs[key] = wav_bytes(np.stack([y, y], axis=1))
            items.append({"file": "/v1/audio?path=" + urllib.parse.quote(key), "wave": "", "status": 1,
                          "seed_value": "1", "dit_model": body.get("model")})
        return items

    def close(self):
        self.srv.shutdown()


class Env(unittest.TestCase):
    def setUp(self):
        from hypnomix.app import ai_arranger
        self.m = ai_arranger
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self._home = os.environ.get("HYPNOMIX_HOME")
        os.environ["HYPNOMIX_HOME"] = str(self.dir / "home")
        self._poll = self.m.POLL_S
        self.m.POLL_S = 0.01
        self.fake = None
        self.runners, self.touched, self.dits = {}, [], []
        self.cancel_after = None
        outer = self
        mod = types.ModuleType("hypnomix.app.ai_models")
        mod.ensure_running = lambda mid, dit=None, timeout_s=900: (outer.dits.append(dit), outer.fake.url)[1]
        mod.touch = lambda mid: outer.touched.append(mid)
        mod.register_runner = lambda kind, fn: outer.runners.__setitem__(kind, fn)

        def cancelled(job_id):
            if outer.cancel_after is None:
                return False
            outer.cancel_after -= 1
            return outer.cancel_after < 0
        mod.cancelled = cancelled
        self._saved = sys.modules.get("hypnomix.app.ai_models")
        sys.modules["hypnomix.app.ai_models"] = mod
        import hypnomix.app
        self._attr = getattr(hypnomix.app, "ai_models", None)
        hypnomix.app.ai_models = mod

    def tearDown(self):
        import hypnomix.app
        if self._saved is None:
            sys.modules.pop("hypnomix.app.ai_models", None)
        else:
            sys.modules["hypnomix.app.ai_models"] = self._saved
        if self._attr is None:
            if hasattr(hypnomix.app, "ai_models"):
                del hypnomix.app.ai_models
        else:
            hypnomix.app.ai_models = self._attr
        self.m.POLL_S = self._poll
        if self.fake:
            self.fake.close()
        if self._home is None:
            os.environ.pop("HYPNOMIX_HOME", None)
        else:
            os.environ["HYPNOMIX_HOME"] = self._home
        self.tmp.cleanup()

    def clip(self, name, y, sr=SR, **kw):
        p = self.dir / name
        sf.write(str(p), y, sr, subtype="PCM_16")
        d = {"path": str(p), "position_s": 0.0, "source_offset_s": 0.0, "length_s": len(y) / sr, "gain_db": 0.0, "muted": False}
        d.update(kw)
        return d

    def job(self, params, jid="j1"):
        return {"id": jid, "kind": "x", "params": params}


class ContextTests(Env):
    def test_offsets_gain_mute_and_normalise(self):
        a = self.clip("a.wav", tone(440, 2.0), position_s=1.0, length_s=2.0)
        b = self.clip("b.wav", tone(220, 2.0), position_s=1.0, muted=True)
        out = self.m.build_context([a, b], 0.0, 4.0, self.dir / "c.wav")
        y, sr = sf.read(str(out), always_2d=True)
        self.assertEqual(sr, SR)
        self.assertEqual(y.shape, (4 * SR, 2))
        self.assertLess(np.abs(y[:SR - 10]).max(), 1e-6)          # silent before the clip
        self.assertAlmostEqual(np.abs(y).max(), 10 ** (-1 / 20), places=2)
        self.assertGreater(np.abs(y[SR + 100:3 * SR]).max(), 0.5)
        self.assertLess(np.abs(y[3 * SR + 10:]).max(), 1e-6)

    def test_window_and_source_offset(self):
        # the file is a 1 s tone then 1 s of noise; offset 1 s plays only the noise, window cuts to 0.5 s
        y = np.concatenate([tone(440, 1.0), noise(1.0)])
        a = self.clip("a.wav", y, source_offset_s=1.0, length_s=1.0, position_s=2.0)
        out = self.m.build_context([a], 2.0, 2.5, self.dir / "c.wav")
        z, _ = sf.read(str(out), always_2d=True)
        self.assertEqual(z.shape[0], SR // 2)
        self.assertGreater(self.m.noise_score(z, SR), 0.3)

    def test_gain(self):
        a = self.clip("a.wav", tone(440, 1.0, amp=0.1), gain_db=0.0)
        b = self.clip("b.wav", tone(1000, 1.0, amp=0.1), gain_db=-60.0)
        out = self.m.build_context([a, b], 0, 1, self.dir / "c.wav")
        z, _ = sf.read(str(out))
        spec = np.abs(np.fft.rfft(z[:, 0]))
        self.assertGreater(spec[440], 100 * spec[1000])

    def test_resample_and_mono(self):
        a = self.clip("a.wav", tone(1000, 1.0, sr=44100), sr=44100)          # mono, 44.1 kHz
        out = self.m.build_context([a], 0.0, 1.0, self.dir / "c.wav")
        z, sr = sf.read(str(out), always_2d=True)
        self.assertEqual((sr, z.shape), (SR, (SR, 2)))
        np.testing.assert_allclose(z[:, 0], z[:, 1])
        self.assertEqual(int(np.argmax(np.abs(np.fft.rfft(z[:, 0])))), 1000)

    def test_silent_not_normalised(self):
        a = self.clip("a.wav", np.zeros(SR, dtype=np.float32))
        out = self.m.build_context([a], 0, 1, self.dir / "c.wav")
        z, _ = sf.read(str(out))
        self.assertEqual(float(np.abs(z).max()), 0.0)

    def test_one_file_per_channel_is_put_back_together(self):
        # HypnoDAW keeps an imported stereo file as "song%L.wav" + "song%R.wav": left 440 Hz, right 1000 Hz
        left = self.clip("song%L.wav", tone(440, 1.0))
        right = self.clip("song%R.wav", tone(1000, 1.0))
        src = dict(left, paths=[left["path"], right["path"]])
        out = self.m.build_context([src], 0.0, 1.0, self.dir / "c.wav")
        z, _ = sf.read(str(out), always_2d=True)
        self.assertEqual(int(np.argmax(np.abs(np.fft.rfft(z[:, 0])))), 440)
        self.assertEqual(int(np.argmax(np.abs(np.fft.rfft(z[:, 1])))), 1000)

    def test_cap_600(self):
        a = self.clip("a.wav", tone(440, 1.0), length_s=1.0)
        out = self.m.build_context([a], 0, 1000, self.dir / "c.wav", sr=1000)
        self.assertEqual(sf.info(str(out)).frames, 600 * 1000)


class ScoreTests(Env):
    def test_noise(self):
        self.assertGreater(self.m.noise_score(noise(2), SR), 0.3)
        self.assertLess(self.m.noise_score(tone(220, 2), SR), 0.01)

    def test_copy(self):
        ctx = tone(523, 2) + 0.3 * noise(2, seed=3)
        self.assertGreater(self.m.copy_score(ctx, ctx, SR), 0.9)
        shifted = np.roll(ctx, 100)                      # ~2 ms off still counts as a copy
        self.assertGreater(self.m.copy_score(shifted, ctx, SR), 0.5)
        self.assertLess(self.m.copy_score(saw(110, 2), ctx, SR), 0.3)
        self.assertLess(self.m.copy_score(noise(2, seed=9), ctx, SR), 0.3)


class AddPartTests(Env):
    def setUp(self):
        super().setUp()
        from hypnomix.app import ai_judge
        self.right = mock.patch.object(ai_judge, "share_of", return_value=1.0)        # plain tones here, not instruments
        self.right.start()
        self.addCleanup(self.right.stop)

    def test_another_instrument_is_never_given_out(self):
        from hypnomix.app import ai_judge
        with mock.patch.object(ai_judge, "share_of", side_effect=[0.1, 0.9, 0.9, 0.9]):
            res, _ = self.run_job(self.params(), lambda t, i, b: "good")
        self.assertEqual((len(res["variants"]), [d["reason"] for d in res["dropped"]]), (3, ["instrument"]))
        with mock.patch.object(ai_judge, "share_of", return_value=0.1), self.assertRaisesRegex(RuntimeError, "Couldn't make a good bass part"):
            self.run_job(self.params(), lambda t, i, b: "good")

    def params(self, **kw):
        ctx = self.clip("ctx.wav", tone(523, 2.0), position_s=0.0)
        p = {"part": "bass", "caption": "warm sub bass", "lyrics": None, "count": 3, "bpm": 120, "key": "C Major",
             "start_s": 0.0, "end_s": 2.0, "sources": [ctx], "session_dir": None, "seed": None}
        p.update(kw)
        return p

    def run_job(self, params, plan, **kw):
        self.fake = FakeAce(plan, **kw)
        prog = []
        res = self.m.add_part(self.job(params), lambda f, msg: prog.append((f, msg)))
        return res, prog

    def test_happy_path(self):
        res, prog = self.run_job(self.params(), lambda t, i, b: "good", polls_pending=2)
        self.assertEqual(len(res["variants"]), 3)
        self.assertEqual(res["dropped"], [])
        self.assertEqual(res["dit"], "acestep-v15-base")
        self.assertEqual(self.dits, ["acestep-v15-base"])
        body = self.fake.bodies[0]
        self.assertEqual((body["task_type"], body["track_name"], body["lyrics"], body["batch_size"]),
                         ("lego", "bass", "[Instrumental]", 3))
        self.assertEqual((body["inference_steps"], body["guidance_scale"], body["audio_format"]), (50, 7.0, "wav"))
        self.assertEqual((body["bpm"], body["key_scale"]), (120, "C major"))
        self.assertTrue(os.path.isabs(body["src_audio_path"]))
        for n, v in enumerate(res["variants"], 1):
            self.assertEqual(v["name"], "Bass (AI %d)" % n)
            self.assertEqual(v["color"], self.m.PART_COLORS["bass"])
            self.assertEqual(v["position_s"], 0.0)
            info = sf.info(v["path"])
            self.assertEqual((info.samplerate, info.channels, info.subtype, info.frames), (SR, 2, "PCM_24", 2 * SR))
            self.assertEqual(Path(v["path"]).name, "Bass (AI %d).wav" % n)
            self.assertEqual(Path(v["path"]).parent, Path(os.environ["HYPNOMIX_HOME"]) / "ai" / "parts" / "j1")
        stages = [m for _, m in prog]
        for word in ("Preparing", "Starting", "Generating", "Checking", "Saving"):
            self.assertTrue(any(word in s for s in stages), word)
        self.assertEqual(self.touched[0], "ace-step-1.5")

    def test_session_folder_and_never_overwrite(self):
        sess = self.dir / "MySong"
        p = self.params(session_dir=str(sess), count=2)
        res1, _ = self.run_job(p, lambda t, i, b: "good")
        self.fake.close()
        res2, _ = self.run_job(p, lambda t, i, b: "good")
        folder = sess / "interchange" / "MySong" / "audiofiles" / "AI Parts"
        self.assertEqual(Path(res1["variants"][0]["path"]).parent, folder)
        self.assertEqual(sorted(os.listdir(folder)),
                         ["Bass (AI 1) 2.wav", "Bass (AI 1).wav", "Bass (AI 2) 2.wav", "Bass (AI 2).wav"])

    def test_label_and_lyrics(self):
        res, _ = self.run_job(self.params(part="backing_vocals", lyrics="ooh ah", count=2), lambda t, i, b: "good")
        self.assertEqual(res["variants"][0]["name"], "Backing Vocals (AI 1)")
        self.assertEqual(self.fake.bodies[0]["lyrics"], "ooh ah")
        self.fake.close()
        res, _ = self.run_job(self.params(part="keyboard", count=2), lambda t, i, b: "good")
        self.assertEqual(res["variants"][0]["name"], "Keys (AI 1)")

    def test_noise_retry_succeeds(self):
        # first task: one good, two noisy; the retry (new seed, batch of 2) is all good
        plan = lambda t, i, b: "noise" if (t == 0 and i > 0) else "good"
        res, _ = self.run_job(self.params(seed=5), plan)
        self.assertEqual(len(res["variants"]), 3)
        self.assertEqual(res["retries"], 1)
        self.assertEqual([d["reason"] for d in res["dropped"]], ["noise", "noise"])
        self.assertEqual(self.fake.bodies[1]["batch_size"], 2)
        self.assertNotEqual(self.fake.bodies[0]["seed"], self.fake.bodies[1]["seed"])
        self.assertEqual(self.fake.bodies[0]["seed"], 5)

    def test_noise_gives_up_after_two_retries(self):
        plan = lambda t, i, b: "good" if (t == 0 and i == 0) else "noise"
        res, _ = self.run_job(self.params(count=3), plan)
        self.assertEqual(len(self.fake.bodies), 3)                 # first try + 2 retries
        self.assertEqual(res["retries"], 2)
        self.assertEqual(len(res["variants"]), 1)
        self.assertEqual(len(res["dropped"]), 2 + 2 + 2)
        self.assertTrue(all(d["reason"] == "noise" and d["score"] >= 0.1 for d in res["dropped"]))

    def test_all_dropped_raises_readable(self):
        with self.assertRaises(RuntimeError) as cm:
            self.run_job(self.params(count=2), lambda t, i, b: "noise")
        self.assertIn("quality checks", str(cm.exception))
        self.assertFalse((Path(os.environ["HYPNOMIX_HOME"]) / "ai" / "parts" / "j1").exists())

    def test_copy_dropped(self):
        plan = lambda t, i, b: "copy" if (t == 0 and i == 1) else "good"
        res, _ = self.run_job(self.params(count=2), plan)
        self.assertEqual(len(res["variants"]), 2)
        self.assertEqual(res["dropped"][0]["reason"], "copy")
        self.assertGreater(res["dropped"][0]["score"], 0.3)

    def test_drums_exempt_from_noise(self):
        res, _ = self.run_job(self.params(part="drums", count=2), lambda t, i, b: "noise")
        self.assertEqual(len(res["variants"]), 2)
        self.assertEqual(res["dropped"], [])
        self.assertEqual(res["retries"], 0)

    def test_failure_raises_readable(self):
        with self.assertRaises(RuntimeError) as cm:
            self.run_job(self.params(), lambda t, i, b: "fail")
        self.assertIn("could not make this part", str(cm.exception))

    def test_cancel_mid_poll(self):
        self.cancel_after = 2           # context check passes, then the first poll or two, then cancelled
        res, _ = self.run_job(self.params(), lambda t, i, b: "good", polls_pending=10 ** 6)
        self.assertTrue(res.get("cancelled"))
        self.assertEqual(res["variants"], [])
        self.assertEqual(len(self.fake.bodies), 1)

    def test_validation(self):
        bad = [({"part": "kazoo"}, "instruments"), ({"count": 1}, "2, 3 or 4"), ({"count": 5}, "2, 3 or 4"),
               ({"end_s": 0.0}, "after its start"), ({"start_s": 0.0, "end_s": 601.0}, "10 minutes"),
               ({"sources": []}, "Tick at least one")]
        for over, text in bad:
            with self.assertRaises(ValueError) as cm:
                self.m.add_part(self.job(self.params(**over)), lambda *a: None)
            self.assertIn(text, str(cm.exception))


class RedoTests(Env):
    def test_redo_cut_back(self):
        y = tone(523, 40.0, sr=8000)                   # a 40 s source track; redo 15 s to 18 s
        src = self.clip("t.wav", y, sr=8000, position_s=0.0)
        self.fake = FakeAce(lambda t, i, b: "good")
        # the fake makes a variant as long as the uploaded file (5 + 3 + 10 = 18 s context starting at 5 s)
        p = {"caption": "busier", "count": 2, "start_s": 15.0, "end_s": 18.0, "source": src, "track_name": "Lead Synth",
             "session_dir": None, "seed": None}
        res = self.m.redo_section(self.job(p, "r1"), lambda *a: None)
        body = self.fake.bodies[0]
        self.assertEqual((body["task_type"], body["inference_steps"], body["batch_size"]), ("repaint", 8, 2))
        self.assertEqual(self.dits, ["acestep-v15-turbo"])
        self.assertAlmostEqual(body["repainting_start"], 10.0)
        self.assertAlmostEqual(body["repainting_end"], 13.0)
        self.assertEqual([v["name"] for v in res["variants"]], ["Lead Synth (redo 1)", "Lead Synth (redo 2)"])
        for v in res["variants"]:
            info = sf.info(v["path"])
            self.assertEqual((info.samplerate, info.frames, info.channels, info.subtype), (SR, 3 * SR, 2, "PCM_24"))
            self.assertEqual(v["position_s"], 15.0)

    def test_redo_clamps_at_song_start(self):
        src = self.clip("t.wav", tone(523, 12.0, sr=8000), sr=8000)
        self.fake = FakeAce(lambda t, i, b: "good")
        p = {"caption": "", "count": 2, "start_s": 2.0, "end_s": 4.0, "source": src, "track_name": "T"}
        self.m.redo_section(self.job(p), lambda *a: None)
        self.assertAlmostEqual(self.fake.bodies[0]["repainting_start"], 2.0)
        self.assertAlmostEqual(self.fake.bodies[0]["repainting_end"], 4.0)

    def test_redo_validation(self):
        with self.assertRaises(ValueError):
            self.m.redo_section(self.job({"count": 2, "start_s": 3, "end_s": 2, "source": {"path": "x"}}), lambda *a: None)
        with self.assertRaises(ValueError):
            self.m.redo_section(self.job({"count": 9, "start_s": 1, "end_s": 2, "source": {"path": "x"}}), lambda *a: None)
        with self.assertRaises(ValueError):
            self.m.redo_section(self.job({"count": 2, "start_s": 1, "end_s": 2}), lambda *a: None)


class RegisterTests(Env):
    def test_register(self):
        self.m.register()
        self.assertEqual(set(self.runners), {"add_part", "redo_section", "make_part", "remix_clip"})
        self.assertIs(self.runners["add_part"], self.m.add_part)

    def test_constants(self):
        self.assertEqual(len(self.m.PART_CLASSES), 12)
        self.assertEqual(set(self.m.PART_COLORS), set(self.m.PART_CLASSES))
        self.assertEqual(set(self.m.PART_LABELS), set(self.m.PART_CLASSES))
        self.assertEqual(self.m.PART_LABELS["keyboard"], "Keys")


class ServerCleanupTests(Env):
    def test_drops_downloaded_and_stale_files_only_inside_the_folder(self):
        root = Path(tempfile.mkdtemp()) / "api_audio"
        root.mkdir()
        got, fresh, old = root / "a.wav", root / "b.wav", root / "c.wav"
        outside = root.parent / "keep.wav"
        for f in (got, fresh, old, outside):
            f.write_bytes(b"x")
        os.utime(old, (1, 1))
        os.utime(outside, (1, 1))
        self.m._server_audio_dir = lambda: root.resolve()
        q = urllib.parse.quote
        self.m._drop_server_copy("http://127.0.0.1:1/v1/audio?path=" + q(str(got)))
        self.m._drop_server_copy("http://127.0.0.1:1/v1/audio?path=" + q(str(outside)))
        self.assertFalse(got.exists())
        self.assertFalse(old.exists())
        self.assertTrue(fresh.exists())
        self.assertTrue(outside.exists())

    def test_no_folder_is_fine(self):
        self.m._server_audio_dir = lambda: None
        self.m._drop_server_copy("http://x/v1/audio?path=/etc/hosts")


if __name__ == "__main__":
    unittest.main()
