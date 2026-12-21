"""HypnoRemix Max for Live companion: the local daemon, the Node for Max bridge and the Live script it writes.

Everything runs in a throw-away home and a throw-away exports folder; servers listen on ephemeral ports; Ableton Live
is never started. The Live script and the bridge are run with Node.js (or JavaScriptCore) against stand-ins.
"""
import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from tests import _jscheck

ROOT = Path(__file__).resolve().parent.parent
M4L_DIR = ROOT / "hypnomix" / "app" / "hypnoremix_m4l"
if str(M4L_DIR) not in sys.path:
    sys.path.append(str(M4L_DIR))

import hypnoremix_server as srv  # noqa: E402
from hypnomix.app import m4l_remixer_device as MRD  # noqa: E402
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)


def write_tone(path, secs=3.0, amp=0.2, sr=48000, silent=False):
    t = np.arange(int(secs * sr)) / sr
    y = np.zeros_like(t) if silent else amp * (np.sin(2 * np.pi * 110 * t) + 0.5 * np.sin(2 * np.pi * 440 * t))
    sf.write(str(path), np.stack([y, y], axis=1).astype(np.float32), sr, subtype="PCM_24")
    return Path(path)


class Isolated(unittest.TestCase):
    """A temp home, a temp exports folder, and no way to touch the real Desktop or Music folder."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        env = {
            "HOME": str(self.tmp / "home"),
            "HYPNOMIX_HOME": str(self.tmp / "hm"),
            "HYPNOMIX_APP_HOME": str(self.tmp / "app"),
            "HYPNOMIX_DISKCARE": "off",
            "NUMBA_CACHE_DIR": str(self.tmp / "numba"),
            "HYPNOREMIX_SAMPLER_KIT_DIR": str(self.tmp / "kits" / "latest_64pad"),
            "HYPNOREMIX_EXPORT_ROOT": str(self.tmp / "exports"),
        }
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        r = mock.patch.object(srv, "DESKTOP_ROOT", self.tmp / "exports")
        r.start()
        self.addCleanup(r.stop)
        self.addCleanup(self._tmp.cleanup)
        self.exports = self.tmp / "exports" / "Ableton_Live_M4L"

    def start_server(self):
        httpd = srv.ThreadingHTTPServer(("127.0.0.1", 0), srv.HypnoRemixHandler)
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        self.addCleanup(lambda: (httpd.shutdown(), httpd.server_close()))
        return httpd.server_address[1]

    def request(self, port, method, path, body=None, headers=None, host=None, length=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        try:
            data = json.dumps(body).encode("utf-8") if body is not None else None
            conn.putrequest(method, path, skip_host=host is not None)
            if host is not None:
                conn.putheader("Host", host)
            for k, v in (headers or {}).items():
                conn.putheader(k, v)
            if data is not None or length is not None:
                conn.putheader("Content-Type", "application/json")
                conn.putheader("Content-Length", str(length if length is not None else len(data)))
            conn.endheaders()
            if data is not None and length is None:
                conn.send(data)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8") or "{}"
            return resp.status, json.loads(raw)
        finally:
            conn.close()


class NonFiniteReadings(unittest.TestCase):
    def test_an_all_nan_capture_reads_as_silent_and_nan_samples_are_left_out(self):
        self.assertEqual(srv._rms_dbfs(np.full((4800, 2), np.nan)), -120.0)
        self.assertLess(srv._rms_dbfs(np.full((4800, 2), np.nan)), srv.SILENT_DBFS)
        y = np.full((4800, 2), 0.5)
        y[::7] = np.nan
        y[3] = np.inf
        self.assertAlmostEqual(srv._rms_dbfs(y), 20 * np.log10(0.5), places=6)

    def test_numpy_numbers_count_and_numpy_nan_does_not(self):
        self.assertTrue(srv._finite(np.float32(-1.5)))
        self.assertTrue(srv._finite(np.int64(3)))
        self.assertFalse(srv._finite(np.float32("nan")))
        self.assertFalse(srv._finite(np.float64("inf")))
        self.assertFalse(srv._finite(np.bool_(True)))
        self.assertFalse(srv._finite(True))


class HttpSecurity(Isolated):
    def test_host_and_origin_rejected_and_loopback_allowed(self):
        port = self.start_server()
        self.assertEqual(self.request(port, "GET", "/health")[0], 200)
        # DNS rebinding: a real browser sends the attacker's name in Host
        for bad_host in ("evil.example", "evil.example:56780", "127.0.0.1.evil.com"):
            code, res = self.request(port, "GET", "/health", host=bad_host)
            self.assertEqual(code, 403, bad_host)
            self.assertFalse(res["ok"])
        for bad_origin in ("https://evil.com", "http://127.0.0.1.evil.com", "http://localhost.evil.com", "null"):
            code, res = self.request(port, "GET", "/health", headers={"Origin": bad_origin})
            self.assertEqual(code, 403, bad_origin)
        self.assertEqual(self.request(port, "GET", "/health", headers={"Origin": "http://localhost:3000"})[0], 200)

    def test_payload_over_10_mb_is_refused(self):
        port = self.start_server()
        code, res = self.request(port, "POST", "/remix/plan", length=srv.MAX_BODY_BYTES + 1)
        self.assertEqual(code, 413)
        self.assertFalse(res["ok"])
        self.assertEqual(srv.MAX_BODY_BYTES, 10 * 1024 * 1024)

    def test_paths_that_escape_the_working_folder_give_403(self):
        port = self.start_server()
        root = self.tmp / "exports"
        work = root / "Song" / "_working"
        work.mkdir(parents=True)
        outside = self.tmp / "outside"
        outside.mkdir()
        (work / "link").symlink_to(outside, target_is_directory=True)
        vox = write_tone(self.tmp / "vox.wav", 0.6)
        bad = [str(work / ".." / "escape"), str(work / "link"), str(work / "link" / "deeper"), "/tmp/evil", str(root / "Song")]
        for out_dir in bad:
            code, res = self.request(port, "POST", "/tune/vocal", {"vocal_path": str(vox), "out_dir": out_dir, "render_audio": False})
            self.assertEqual(code, 403, out_dir)
            self.assertFalse(res["ok"])
        with self.assertRaises(srv.PathValidationError):
            srv._validate_working_or_kit_dir(str(work / "link"), [work])
        self.assertEqual(list(outside.iterdir()), [], "nothing was written through the symlink")


class HardenedServer(Isolated):
    def start_remote_server(self, token="s3cret"):
        httpd = srv.ThreadingHTTPServer(("127.0.0.1", 0), srv.HypnoRemixHandler)
        httpd.allow_remote = True
        httpd.token = token
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        self.addCleanup(lambda: (httpd.shutdown(), httpd.server_close()))
        return httpd.server_address[1]

    def test_cross_site_fetch_and_foreign_origin_are_refused_on_post(self):
        port = self.start_server()
        plan = {"set_info": {}, "config": {}}
        code, _ = self.request(port, "POST", "/remix/plan", plan, headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(code, 403)
        code, _ = self.request(port, "POST", "/remix/plan", plan, headers={"Sec-Fetch-Site": "same-site"})
        self.assertEqual(code, 403)
        code, _ = self.request(port, "POST", "/remix/plan", plan, headers={"Origin": "http://localhost:9999"})
        self.assertEqual(code, 403)
        self.assertEqual(self.request(port, "POST", "/remix/plan", plan)[0], 200)  # Max / curl: no Origin
        for origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
            self.assertEqual(self.request(port, "POST", "/remix/plan", plan, headers={"Origin": origin})[0], 200)

    def test_allow_remote_needs_a_token(self):
        with mock.patch.dict(os.environ, {"HYPNOREMIX_TOKEN": ""}):
            with self.assertRaises(ValueError):
                srv.serve("127.0.0.1", 0, allow_remote=True)
            with mock.patch.object(sys, "argv", ["hypnoremix_server", "--allow-remote"]):
                self.assertEqual(srv.main(), 2)
        port = self.start_remote_server()
        plan = {"set_info": {}, "config": {}}
        self.assertIn(self.request(port, "POST", "/remix/plan", plan)[0], (401, 403))
        self.assertIn(self.request(port, "POST", "/remix/plan", plan, headers={"X-HypnoRemix-Token": "nope"})[0], (401, 403))
        self.assertEqual(self.request(port, "POST", "/remix/plan", plan, headers={"X-HypnoRemix-Token": "s3cret"})[0], 200)

    def test_bad_body_paths_give_400_and_nothing_runs(self):
        port = self.start_server()
        folder = self.tmp / "afolder.wav"
        folder.mkdir()
        text = self.tmp / "notes.txt"
        text.write_text("x", encoding="utf-8")
        good = write_tone(self.tmp / "ok.wav", 0.2)
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, Path(__file__).resolve().parent)
        bad = [str(self.tmp / "missing.wav"), str(folder), str(text), "-flag.wav"]
        with mock.patch.object(srv.subprocess, "run") as run, mock.patch.object(srv.dsp, "tune_vocal_chord_safe") as tune:
            for path in bad:
                for route, body in (
                    ("/master/export", {"capture_wav": path}),
                    ("/critic/ratchet", {"capture_wav": path}),
                    ("/remix/generate", {"set_info": {}, "config": {"reference_path": path}}),
                    ("/remix/generate", {"set_info": {}, "config": {"source_stems": [{"name": "a", "path": path}]}}),
                    ("/tune/vocal", {"vocal_path": path}),
                    ("/tune/vocal", {"vocal_path": str(good), "guide_path": path}),
                ):
                    code, res = self.request(port, "POST", route, body)
                    if path.endswith(("missing.wav", "-flag.wav")) and "capture_wav" in body:
                        # a capture not made yet keeps its friendly "capture first" answer; nothing runs either way
                        self.assertIn(code, (200, 400), (route, path))
                        self.assertIn("apture", json.dumps(res))
                    else:
                        self.assertEqual(code, 400, (route, path))
                    self.assertFalse(res["ok"])
            run.assert_not_called()
            tune.assert_not_called()

    def test_master_gets_an_absolute_capture_path(self):
        port = self.start_server()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, Path(__file__).resolve().parent)
        cap = write_tone(self.tmp / "-cap.wav", 1.0)
        seen = []

        def fake_run(self_cmd, *a, **k):
            seen.append(self_cmd)
            return mock.Mock(returncode=1, stderr="stop", stdout="")

        with mock.patch.object(srv, "_hypnomix_pythonpath", return_value=""), mock.patch.object(srv.subprocess, "run", side_effect=fake_run):
            self.request(port, "POST", "/master/export", {"capture_wav": "-cap.wav"})
        self.assertTrue(seen)
        self.assertEqual(seen[0][3], str(cap.resolve()))

    def test_too_long_audio_is_refused_before_it_is_read(self):
        port = self.start_server()
        cap = write_tone(self.tmp / "long.wav", 1.0)
        long_info = mock.Mock(frames=48000 * 901, samplerate=48000)
        with mock.patch.object(srv.sf, "info", return_value=long_info), mock.patch.object(srv.sf, "read") as rd:
            for route in ("/master/export", "/critic/ratchet"):
                code, res = self.request(port, "POST", route, {"capture_wav": str(cap)})
                self.assertEqual(code, 400, route)
                self.assertIn("minutes", res["error"])
            code, _ = self.request(port, "POST", "/remix/generate", {"set_info": {}, "config": {"reference_path": str(cap)}})
            self.assertEqual(code, 400)
            rd.assert_not_called()

    def test_mirror_copy_does_not_follow_a_planted_symlink(self):
        host = np.stack([0.1 * np.sin(2 * np.pi * 110 * np.arange(48000 * 3) / 48000)] * 2, axis=1)
        first = self.tmp / "kit1"
        r1 = srv.dsp.export_64pad_sampler_kit(host, 48000, 120.0, 110.0, first, style="House", fast_mode=True, mirror_dir=self.tmp / "m1")
        names = [Path(p["wav_path"]).name for p in r1["pads"]] if "pads" in r1 else sorted(x.name for x in (self.tmp / "m1").glob("*.wav"))
        victim = self.tmp / "victim.txt"
        victim.write_text("keep me", encoding="utf-8")
        mirror = self.tmp / "m2"
        mirror.mkdir()
        (mirror / names[0]).symlink_to(victim)
        (mirror / "kit.json").symlink_to(victim)
        srv.dsp.export_64pad_sampler_kit(host, 48000, 120.0, 110.0, self.tmp / "kit2", style="House", fast_mode=True, mirror_dir=mirror)
        self.assertEqual(victim.read_text(encoding="utf-8"), "keep me")
        self.assertFalse((mirror / names[0]).is_symlink())
        self.assertFalse((mirror / "kit.json").is_symlink())
        self.assertTrue((mirror / "kit.json").read_text(encoding="utf-8").startswith("{"))

    def _host(self):
        return np.stack([0.1 * np.sin(2 * np.pi * 110 * np.arange(48000 * 3) / 48000)] * 2, axis=1)

    def test_mirror_clears_the_app_kits_old_pads_and_keeps_other_files(self):
        mirror = self.tmp / "shared"
        mirror.mkdir()
        old = mirror / "01_drums_clean.wav"
        mine = mirror / "02_my_loop.wav"
        for f in (old, mine):
            sf.write(str(f), np.zeros((480, 2), dtype=np.float32), 48000)
        (mirror / "kit.json").write_text(json.dumps({"pads": [{"file": "01_drums_clean.wav"}]}), encoding="utf-8")
        srv.dsp.export_64pad_sampler_kit(self._host(), 48000, 120.0, 110.0, self.tmp / "k", style="House", fast_mode=True, mirror_dir=mirror)
        self.assertFalse(old.exists())
        self.assertTrue(mine.exists())
        listed = [Path(p["wav_path"]).name for p in json.loads((mirror / "kit.json").read_text(encoding="utf-8"))["pads"]]
        self.assertTrue(listed and all((mirror / n).is_file() for n in listed))
        self.assertTrue((mirror / ".kit.lock").exists())

    def test_mirror_copy_that_fails_partway_leaves_the_old_kit(self):
        import shutil as _sh
        mirror = self.tmp / "shared"
        srv.dsp.export_64pad_sampler_kit(self._host(), 48000, 120.0, 110.0, self.tmp / "k1", style="House", fast_mode=True, mirror_dir=mirror)
        before = {p.name: p.read_bytes() for p in mirror.iterdir()}
        real = _sh.copy2
        calls = {"n": 0}

        def flaky(a, b, *k, **kw):
            if Path(str(b)).parent == mirror:
                calls["n"] += 1
                if calls["n"] == 3:
                    raise OSError(28, "No space left on device")
            return real(a, b, *k, **kw)

        with mock.patch("shutil.copy2", flaky), self.assertRaises(OSError):
            srv.dsp.export_64pad_sampler_kit(self._host() * 0.5, 48000, 128.0, 98.0, self.tmp / "k2", style="House", fast_mode=True, mirror_dir=mirror)
        self.assertEqual(before, {p.name: p.read_bytes() for p in mirror.iterdir()})

    def test_primary_kit_pad_link_is_replaced_not_written_through(self):
        kit = self.tmp / "k"
        r1 = srv.dsp.export_64pad_sampler_kit(self._host(), 48000, 120.0, 110.0, kit, style="House", fast_mode=True)
        name = Path(r1["pads"][0]["wav_path"]).name if "pads" in r1 else sorted(x.name for x in kit.glob("*.wav"))[0]
        victim = self.tmp / "victim.bin"
        victim.write_bytes(b"precious")
        (kit / name).unlink()
        (kit / name).symlink_to(victim)
        srv.dsp.export_64pad_sampler_kit(self._host(), 48000, 120.0, 110.0, kit, style="House", fast_mode=True)
        self.assertEqual(victim.read_bytes(), b"precious")
        self.assertFalse((kit / name).is_symlink())

    def test_a_capture_not_made_yet_keeps_the_capture_first_note(self):
        body = {"capture_wav": str(self.tmp / "not_yet.wav")}
        srv._sanitize_body_paths(body)
        self.assertEqual(body["capture_wav"], str((self.tmp / "not_yet.wav").resolve()))
        folder = self.tmp / "folder.wav"
        folder.mkdir()
        with self.assertRaises(srv.PayloadValidationError):
            srv._sanitize_body_paths({"capture_wav": str(folder)})
        with self.assertRaises(srv.PayloadValidationError):
            srv._sanitize_body_paths({"vocal_path": str(self.tmp / "not_yet.wav")})
        res = srv.master_and_export({}, body["capture_wav"], {})
        self.assertFalse(res["ok"])
        self.assertIn("Capture WAV missing", res["error"])

    def test_gate_stem_paths_are_checked_and_long_inputs_refused(self):
        text = self.tmp / "notes.txt"
        text.write_text("x", encoding="utf-8")
        with self.assertRaises(srv.PayloadValidationError):
            srv._sanitize_body_paths({"vocal_stem_path": str(text)})
        with self.assertRaises(srv.PayloadValidationError):
            srv._sanitize_body_paths({"backing_stem_path": str(self.tmp)})
        body = {"vocal_stem_path": str(self.tmp / "not_there.wav")}
        srv._sanitize_body_paths(body)   # a missing gate stem is simply left out later, as before
        vocal = write_tone(self.tmp / "vocal.wav", 2.0)
        with mock.patch.object(srv, "MAX_INPUT_AUDIO_SECONDS", 1.0):
            for key in ("vocal_path", "guide_path", "vocal_stem_path"):
                with self.assertRaises(srv.PayloadValidationError):
                    srv._sanitize_body_paths({key: str(vocal)})
            with self.assertRaises(srv.PayloadValidationError):
                srv._sanitize_body_paths({"vocal_clips": [{"path": str(vocal)}]})

    def test_mirror_sweeps_old_temp_files_and_a_failed_rename_leaves_none(self):
        mirror = self.tmp / "shared"
        mirror.mkdir()
        stale = mirror / ".tmp-ab12cd34.wav"
        stale.write_bytes(b"x")
        mine = mirror / ".tmp-notes.txt"
        mine.write_bytes(b"keep")
        srv.dsp.export_64pad_sampler_kit(self._host(), 48000, 120.0, 110.0, self.tmp / "k1", style="House", fast_mode=True, mirror_dir=mirror)
        self.assertFalse(stale.exists())
        self.assertTrue(mine.exists())
        real = os.replace
        calls = {"n": 0}

        def flaky(a, b, *k, **kw):
            if Path(str(b)).parent == mirror:
                calls["n"] += 1
                if calls["n"] == 2:
                    raise OSError(5, "I/O error")
            return real(a, b, *k, **kw)

        with mock.patch.object(srv.dsp.os, "replace", flaky), self.assertRaises(OSError):
            srv.dsp.export_64pad_sampler_kit(self._host(), 48000, 128.0, 98.0, self.tmp / "k2", style="House", fast_mode=True, mirror_dir=mirror)
        self.assertEqual([f.name for f in mirror.iterdir() if f.name.startswith(".tmp-") and f.suffix == ".wav"], [])

    def test_a_link_planted_at_the_kit_lock_is_not_followed(self):
        mirror = self.tmp / "shared"
        mirror.mkdir()
        target = self.tmp / "created_elsewhere.lock"
        (mirror / ".kit.lock").symlink_to(target)
        srv.dsp.export_64pad_sampler_kit(self._host(), 48000, 120.0, 110.0, self.tmp / "k", style="House", fast_mode=True, mirror_dir=mirror)
        self.assertFalse(target.exists())
        self.assertFalse((mirror / ".kit.lock").is_symlink())

    def test_mirror_sweeps_the_apps_temps_but_never_without_the_lock(self):
        mirror = self.tmp / "shared"
        mirror.mkdir()
        app_tmp = mirror / ".01_drums_clean.wav.0123abcd.tmp"
        app_tmp.write_bytes(b"x")
        with mock.patch.object(srv.dsp, "_open_kit_lock", lambda d: None):
            srv.dsp.export_64pad_sampler_kit(self._host(), 48000, 120.0, 110.0, self.tmp / "k1", style="House", fast_mode=True, mirror_dir=mirror)
        self.assertTrue(app_tmp.exists())   # no folder lock: another writer's staged file could be in flight
        srv.dsp.export_64pad_sampler_kit(self._host(), 48000, 120.0, 110.0, self.tmp / "k2", style="House", fast_mode=True, mirror_dir=mirror)
        self.assertFalse(app_tmp.exists())

    def test_a_directory_equal_to_the_allowed_root_is_rejected(self):
        root = self.tmp / "kits"
        root.mkdir()
        with self.assertRaises(srv.PathValidationError):
            srv._validate_working_or_kit_dir(str(root), [root], reject_root=True)
        self.assertEqual(srv._validate_working_or_kit_dir(str(root / "sub"), [root], reject_root=True), (root / "sub").resolve())


class MasterVerified(Isolated):
    """The finished master goes through the Release Gate, and the MP3 is measured after decoding."""

    def setUp(self):
        super().setUp()
        e = mock.patch.dict(os.environ, {"HYPNOREMIX_NO_EXTERNAL_CLI": "1"})   # HypnoMaster off: the Quick master runs
        e.start()
        self.addCleanup(e.stop)
        self.cap = write_tone(self.tmp / "cap.wav", 4.0, 0.6)       # hot: the soft clip alone would leave true-peak overshoots

    def test_quick_master_has_a_release_gate_report_and_respects_the_true_peak_ceiling(self):
        res = srv.master_and_export({}, str(self.cap), {"export_mp3": False, "style": "Verify Song"})
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["master_kind"], "quick")
        self.assertIn("release_gate", res)
        self.assertNotIn("release_gate_error", res, res.get("release_gate_error"))
        for key in ("ok", "failed_checks", "failures", "listen", "metrics"):
            self.assertIn(key, res["release_gate"])
        y, sr = sf.read(res["wav_path"], dtype="float64", always_2d=True)
        self.assertLessEqual(srv._true_peak_dbtp(y, sr), -1.0 + 0.02)

    def test_a_gate_error_never_fails_the_export(self):
        with mock.patch.object(srv, "evaluate_audio_release_gate", side_effect=RuntimeError("boom")):
            res = srv.master_and_export({}, str(self.cap), {"export_mp3": False, "style": "Verify Song"})
        self.assertTrue(res["ok"])
        self.assertIsNone(res["release_gate"])
        self.assertIn("boom", res["release_gate_error"])
        self.assertTrue(Path(res["wav_path"]).exists())

    @unittest.skipUnless(__import__("shutil").which("ffmpeg"), "ffmpeg not installed")
    def test_mp3_true_peak_is_measured_after_decoding(self):
        res = srv.master_and_export({}, str(self.cap), {"export_mp3": True, "style": "Verify Song"})
        self.assertTrue(res["ok"], res)
        self.assertIsNotNone(res["mp3_path"])
        self.assertIsInstance(res["mp3_true_peak_dbtp"], float, res.get("mp3_true_peak_error"))

    def test_a_decoded_mp3_over_0_dbtp_adds_a_plain_note(self):
        with mock.patch.object(srv, "_decoded_true_peak", return_value=0.4), \
             mock.patch.object(srv, "_encode_mp3", lambda src, dst: Path(dst).write_bytes(b"mp3")), \
             mock.patch.object(srv.shutil, "which", lambda name: "/fake/ffmpeg"):
            res = srv.master_and_export({}, str(self.cap), {"export_mp3": True, "style": "Verify Song"})
        self.assertEqual(res["mp3_true_peak_dbtp"], 0.4)
        self.assertIn("overshoots 0 dBTP after decoding", res["master_note"])


class Exports(Isolated):
    def setUp(self):
        super().setUp()
        self.cap = write_tone(self.tmp / "cap.wav", 3.0, 0.2)
        # no ffmpeg needed: a stand-in encoder writes the MP3
        self.fake_encode = lambda src, dst: Path(dst).write_bytes(b"mp3:" + Path(src).read_bytes()[:16])
        self.which = mock.patch.object(srv.shutil, "which", lambda name: "/fake/ffmpeg" if name == "ffmpeg" else None)
        self.which.start()
        self.addCleanup(self.which.stop)

    def master(self, **cfg):
        with mock.patch.object(srv, "_encode_mp3", self.fake_encode):
            return self.master_unpatched(**cfg)

    def master_unpatched(self, **cfg):
        """For threads: the caller already holds the patch (threads must not each patch and unpatch;
        tests/test_test_hygiene.py checks it)."""
        config = {"target_lufs": -11.0, "export_mp3": True, "prefer_external_cli": False, "style": "Test Song"}
        config.update(cfg)
        return srv.master_and_export({}, str(self.cap), config)

    def test_quick_master_is_labelled_and_measured(self):
        res = self.master()
        self.assertTrue(res["ok"])
        self.assertEqual(res["master_kind"], "quick")
        self.assertEqual(res["master_label"], "Quick master")
        self.assertIn("QuickMaster", Path(res["wav_path"]).name)
        m = res["measured"]
        self.assertIsInstance(res["master_lufs"], float)
        self.assertEqual(res["master_lufs"], m["lufs"])
        self.assertIsNotNone(m["sample_peak_dbfs"])
        self.assertLessEqual(m["sample_peak_dbfs"], -0.9)
        # a measurement, not the requested target echoed back
        y, sr = sf.read(res["wav_path"], dtype="float64", always_2d=True)
        self.assertEqual(sr, 48000)
        self.assertEqual(sf.info(res["wav_path"]).subtype, "PCM_24")
        self.assertAlmostEqual(res["master_lufs"], srv.measure_audio(y, sr)["lufs"], places=1)

    def test_real_hypnomaster_runs_by_default_when_available(self):
        if srv._hypnomix_pythonpath() is None:
            self.skipTest("the HypnoMix engine is not next to this daemon")
        res = self.master(prefer_external_cli=True)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["master_kind"], "hypnomaster", res.get("master_note"))
        self.assertIn("HypnoMaster", Path(res["wav_path"]).name)
        self.assertIsNone(res["master_note"])
        self.assertLessEqual(res["measured"]["sample_peak_dbfs"], -0.5)

    def test_hypnomaster_failure_falls_back_and_says_so(self):
        with mock.patch.object(srv, "_run_hypnomaster", return_value="HypnoMaster failed: test"):
            res = self.master(prefer_external_cli=True)
        self.assertEqual(res["master_kind"], "quick")
        self.assertIn("HypnoMaster failed", res["master_note"])

    def test_wav_and_mp3_share_one_version_and_nothing_is_overwritten(self):
        self.exports.mkdir(parents=True)
        old = self.exports / "Test_Song_QuickMaster.mp3"
        old.write_bytes(b"keep me")                       # only the MP3 of the pair exists
        r1 = self.master()
        self.assertEqual(old.read_bytes(), b"keep me")
        self.assertEqual(Path(r1["wav_path"]).name, "Test_Song_QuickMaster_v2.wav")
        self.assertEqual(Path(r1["mp3_path"]).name, "Test_Song_QuickMaster_v2.mp3")
        r2 = self.master()
        self.assertEqual(Path(r2["wav_path"]).stem, "Test_Song_QuickMaster_v3")
        self.assertEqual(Path(r2["mp3_path"]).stem, "Test_Song_QuickMaster_v3")
        self.assertEqual(old.read_bytes(), b"keep me")

    def test_ffmpeg_failure_leaves_no_partial_files(self):
        def broken(src, dst):
            Path(dst).write_bytes(b"half")
            raise subprocess.CalledProcessError(1, "ffmpeg")
        with mock.patch.object(srv, "_encode_mp3", broken):
            res = srv.master_and_export({}, str(self.cap), {"export_mp3": True, "prefer_external_cli": False, "style": "Test Song"})
        self.assertTrue(res["ok"])
        self.assertIsNone(res["mp3_path"])
        self.assertIn("MP3", res["mp3_error"])
        names = sorted(p.name for p in self.exports.iterdir() if p.is_file())
        self.assertEqual(names, ["Test_Song_QuickMaster.wav"])      # no .mp3, no .part

    def test_failed_publish_removes_what_it_made(self):
        real_replace = os.replace
        calls = []

        def flaky(a, b):
            calls.append(b)
            if len(calls) == 2:
                raise OSError("disk full")
            return real_replace(a, b)
        with mock.patch.object(srv.os, "replace", flaky):
            with self.assertRaises(OSError):
                self.master()
        left = [p.name for p in self.exports.iterdir() if p.is_file()]
        self.assertEqual(left, [], "the first file of the pair is taken back when the second cannot land")

    def test_concurrent_exports_get_different_names_and_clean_up(self):
        results, errors = [], []

        def go():
            try:
                results.append(self.master_unpatched())
            except Exception as exc:                        # pragma: no cover
                errors.append(exc)
        # One patch around all four threads: four overlapping patches could unpatch out of order and leave the fake
        # encoder in place for later tests (on Windows CI it did, and a real MP3 test then read the 20-byte stand-in).
        threads = [threading.Thread(target=go) for _ in range(4)]
        with mock.patch.object(srv, "_encode_mp3", self.fake_encode):
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(srv._encode_mp3.__name__, "_encode_mp3", "the real encoder is back")
        self.assertEqual(errors, [])
        wavs = [r["wav_path"] for r in results]
        self.assertEqual(len(set(wavs)), 4)
        for r in results:
            self.assertEqual(Path(r["wav_path"]).stem, Path(r["mp3_path"]).stem)
        work = self.exports / "_working"
        self.assertEqual([p.name for p in work.iterdir() if p.name.startswith("master_")], [], "master temp folders are removed")

    def test_export_root_can_be_set_by_environment(self):
        env = dict(os.environ, HYPNOREMIX_EXPORT_ROOT=str(self.tmp / "elsewhere"), PYTHONPATH=str(M4L_DIR))
        out = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r); import hypnoremix_server as s; print(s.DESKTOP_ROOT)" % str(M4L_DIR)],
                             capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertEqual(out.stdout.strip(), str(self.tmp / "elsewhere"), out.stderr)

    def test_silent_capture_is_refused_everywhere(self):
        silent = write_tone(self.tmp / "silent.wav", 2.0, silent=True)
        res = srv.master_and_export({}, str(silent), {"prefer_external_cli": False})
        self.assertFalse(res["ok"])
        self.assertIn("Capture was silent", res["error"])
        crit = srv.evaluate_and_recommend_mix({"tracks": []}, str(silent), {})
        self.assertFalse(crit["ok"])
        self.assertIn("Capture was silent — play the song while capturing", crit["findings"])
        port = self.start_server()
        code, body = self.request(port, "POST", "/remix/generate", {"set_info": {"tempo": 120}, "capture_wav": str(silent),
                                                                    "config": {"speed_tier": "fast"}})
        self.assertEqual(code, 422)
        self.assertIn("Capture was silent", body["error"])
        self.assertFalse((self.exports / "_working").exists() and any((self.exports / "_working").iterdir()),
                         "no near-silent stems were written")


def fake_gate(failed=(), checks_run=("a", "b"), full=False, c9=None, advisory=(), listen=(), tp=-3.0, metrics_by=None):
    checks = {n: {"ok": False, "metrics": dict((metrics_by or {}).get(n, {})), **({"advisory": True} if n in advisory else {})}
              for n in failed}
    if "clicks_clipping_and_true_peak" not in checks:
        checks["clicks_clipping_and_true_peak"] = {"ok": True, "metrics": {}}
    if c9:
        checks["vocal_snr_and_anti_acapella"] = c9

    def gate(*_a, **_k):
        live = [k for k, v in checks.items() if not v["ok"] and not v.get("advisory")]
        return {"ok": not live, "status": "x", "failures": [f"{k} failed" for k in live], "checks_by_name": checks,
                "failed_checks": live, "checks_run": list(checks_run), "full_gate": full, "listen": [dict(x) for x in listen],
                "metrics": {"integrated_lufs": -12.0, "sample_peak_dbfs": -3.0, "true_peak_dbtp": tp, "crest_factor_db": 10.0}}
    return gate


class Critic(Isolated):
    def setUp(self):
        super().setUp()
        self.cap = write_tone(self.tmp / "cap.wav", 3.0, 0.2)

    def critic(self, tracks, gate, **cfg):
        with mock.patch.object(srv, "evaluate_audio_release_gate", gate):
            return srv.evaluate_and_recommend_mix({"tracks": tracks}, str(self.cap), cfg)

    def test_gate_text_says_exactly_what_ran(self):
        self.assertEqual(srv.gate_pass_text(2, False), "2 basic checks passed — full Release Gate not installed")
        self.assertEqual(srv.gate_pass_text(10, True).split(" —")[0], "All 10 Release Gate checks passed")
        res = self.critic([], fake_gate(checks_run=("clicks", "loudness"), full=False))
        self.assertIn("2 basic checks passed — full Release Gate not installed", res["findings"])
        self.assertFalse(any("All 10" in f for f in res["findings"]))
        self.assertEqual(res["release_gate"]["checks_run"], ["clicks", "loudness"])
        self.assertFalse(res["release_gate"]["full_gate"])

    def test_built_in_gate_really_runs_two_checks(self):
        if srv.FULL_RELEASE_GATE:
            self.skipTest("the full Release Gate is installed here")
        out = srv.evaluate_audio_release_gate(str(self.cap))
        self.assertEqual(len(out["checks_run"]), 2)
        self.assertEqual(sorted(out["checks_by_name"]), sorted(out["checks_run"]))
        self.assertFalse(out["full_gate"])

    def test_total_move_over_five_passes_stays_within_3_db(self):
        # the daemon is told each track's saved level; five passes of -2 dB never go past -3 dB in total
        base = -8.0
        tracks = [{"index": 0, "id": 10, "name": "[HypnoRemix] Warm Pad", "is_remix": True, "volume_db": base, "baseline_db": base}]
        # the true-peak move only happens on real headroom trouble (above -0.5 dBTP); +3.0 dBTP asks for the 2.5 dB maximum each pass
        gate = fake_gate(failed=("clicks_clipping_and_true_peak",), tp=3.0)
        level = base
        for _ in range(5):
            tracks[0]["volume_db"] = level
            res = self.critic(tracks, gate)
            for mv in res["moves"]:
                self.assertEqual(mv["track_id"], 10)
                level += mv["delta_db"]
            self.assertGreaterEqual(level, base - 3.0 - 1e-9)
            self.assertLessEqual(level, base + 3.0 + 1e-9)
        self.assertAlmostEqual(level, base - 3.0, places=1)

    def test_vocal_group_and_its_children_are_not_both_moved(self):
        c9 = {"ok": False, "metrics": {"median_vocal_to_backing_snr_db": -20.0, "min_snr_threshold_db": -9.0}}
        tracks = [
            {"index": 0, "id": 1, "name": "Vocals", "is_foldable": True, "group_id": None},
            {"index": 1, "id": 2, "name": "Lead Vocal", "group_id": 1},
            {"index": 2, "id": 3, "name": "Harmony 1", "group_id": 1},
            {"index": 3, "id": 4, "name": "Lead Guitar"},
            {"index": 4, "id": 5, "name": "[HypnoRemix] Pad", "is_remix": True},
        ]
        res = self.critic(tracks, fake_gate(c9=c9))
        moved = {m["track_index"]: m["delta_db"] for m in res["moves"]}
        # SNR 11 dB under the threshold: half the excess is 5.5 dB, capped at 2.5 dB per pass (was a fixed 1.5 dB)
        self.assertEqual(moved.get(0), 2.5, "the group is lifted once")
        self.assertNotIn(1, moved)
        self.assertNotIn(2, moved)
        self.assertNotIn(3, moved, "Lead Guitar is not a vocal")

    def critic_with(self, tracks, gate, data, **cfg):
        with mock.patch.object(srv, "evaluate_audio_release_gate", gate):
            return srv.evaluate_and_recommend_mix({"tracks": tracks}, str(self.cap), cfg, data)

    def test_with_no_vocal_track_to_lift_the_remix_makes_the_whole_vocal_move(self):
        # before: the remix took half (-1.25 dB) and the other half was a vocal lift with no vocal to lift,
        # so a buried vocal needed extra capture passes
        c9 = {"ok": False, "metrics": {"median_vocal_to_backing_snr_db": -20.0, "min_snr_threshold_db": -9.0}}
        pad = {"index": 0, "id": 5, "name": "[HypnoRemix] Pad", "is_remix": True}
        moved = {m["track_index"]: m["delta_db"] for m in self.critic([pad], fake_gate(c9=c9))["moves"]}
        self.assertEqual(moved.get(0), -2.5)
        vox = {"index": 1, "id": 6, "name": "Lead Vocal"}
        moved = {m["track_index"]: m["delta_db"] for m in self.critic([pad, vox], fake_gate(c9=c9))["moves"]}
        self.assertEqual((moved.get(0), moved.get(1)), (-1.25, 2.5), "with a vocal to lift the split is unchanged")

    def test_what_the_song_already_fails_gets_a_note_not_a_move(self):
        pad = {"index": 0, "id": 5, "name": "[HypnoRemix] Pad", "is_remix": True}
        gate = fake_gate(failed=("clicks_clipping_and_true_peak",), tp=0.5)
        self.assertTrue(self.critic_with([pad], gate, {})["moves"], "a remix that pushes the peak over still moves")
        song = {"song_metrics": {"true_peak": -0.5}}          # the song alone already peaks at +0.5 dBTP
        res = self.critic_with([pad], gate, song)
        self.assertEqual(res["moves"], [])
        self.assertEqual(res["verdict"], "review", "nothing a remix fader can fix: the loop stops")
        self.assertTrue(any("Your song already has this" in f for f in res["findings"]), res["findings"])
        # the song's own peak must not hide what the remix adds on top: +2.0 dBTP is 1.5 dB worse than the song
        worse = self.critic_with([pad], fake_gate(failed=("clicks_clipping_and_true_peak",), tp=2.0), song)
        self.assertTrue(worse["moves"], "a remix that makes the song's peak worse still moves")

    def test_the_remix_may_not_bury_the_vocal_more_than_the_song_does(self):
        pad = {"index": 0, "id": 5, "name": "[HypnoRemix] Pad", "is_remix": True}
        c9 = {"ok": False, "metrics": {"median_vocal_to_backing_snr_db": -14.0, "min_snr_threshold_db": -9.0}}
        song = lambda snr: {"song_failed_checks": ["vocal_snr_and_anti_acapella"], "song_vocal_snr_db": snr,
                            "song_metrics": {"vocal_snr": snr}}
        self.assertEqual(self.critic_with([pad], fake_gate(c9=c9), song(-13.5))["moves"], [])
        moved = self.critic_with([pad], fake_gate(c9=c9), song(-10.0))["moves"]
        # 4 dB worse than the song: half of that, not half of the 5 dB to the -9 dB line (it was -2.5)
        self.assertEqual([m["delta_db"] for m in moved], [-2.0])

    def test_a_vocal_the_song_already_buries_is_only_brought_back_to_the_song(self):
        # review #11: song -15 dB, remix -16.2 dB: the remix is 1.2 dB to blame, so it moves 0.6 dB, not 2.5 dB
        pad = {"index": 0, "id": 5, "name": "[HypnoRemix] Pad", "is_remix": True}
        c9 = {"ok": False, "metrics": {"median_vocal_to_backing_snr_db": -16.2, "min_snr_threshold_db": -9.0}}
        data = {"song_failed_checks": ["vocal_snr_and_anti_acapella"], "song_vocal_snr_db": -15.0,
                "song_metrics": {"vocal_snr": -15.0}}
        self.assertEqual([m["delta_db"] for m in self.critic_with([pad], fake_gate(c9=c9), data)["moves"]], [-0.6])

    def test_a_quiet_unmastered_song_is_a_loudness_note_never_squashed(self):
        # review #1: a clean song under -16 LUFS fails check 4 on loudness alone; that is the master's job
        c4 = {"integrated_lufs": -20.75, "crest_factor_db": 14.0, "min_crest_factor_db": 8.0,
              "low_end_crest_db": 11.0, "min_low_end_crest_db": 6.5}
        pad = {"index": 0, "id": 5, "name": "[HypnoRemix] Pad", "is_remix": True}
        bass = {"index": 1, "id": 6, "name": "[HypnoRemix] Sub Bass", "is_remix": True}
        song = {"song_failed_checks": ["loudness_and_crest"], "song_metrics": {"low_end_crest": 11.0}}
        res = self.critic_with([pad], fake_gate(failed=("loudness_and_crest",), metrics_by={"loudness_and_crest": c4}), song)
        self.assertEqual(res["verdict"], "pass", res)
        self.assertNotIn(4, res["release_gate"]["failed_checks"])
        self.assertFalse(any("squashed" in f for f in res["findings"]), res["findings"])
        self.assertTrue(any(f.startswith("Loudness before mastering") for f in res["findings"]), res["findings"])
        # the remix crushing the low end of that same quiet song is still the remix's to fix
        crushed = dict(c4, low_end_crest_db=5.0)
        res = self.critic_with([pad, bass], fake_gate(failed=("loudness_and_crest",),
                                                      metrics_by={"loudness_and_crest": crushed}), song)
        self.assertEqual({m["track_index"]: m["delta_db"] for m in res["moves"]}, {1: -1.5})

    def test_a_move_that_changed_nothing_is_not_repeated(self):
        # before: mud from the user's own tracks cost a 20 s capture and another -0.5..-1.25 dB on the remix every pass
        pad = {"index": 0, "id": 5, "name": "[HypnoRemix] Pad", "is_remix": True, "volume_db": -8.0, "baseline_db": -8.0}
        muddy = lambda mud: fake_gate(failed=("tonal_balance_corridor",),
                                      metrics_by={"tonal_balance_corridor": {"bands_rel_mid_db": {"low_mid_mud_250_500": mud}}})
        first = self.critic_with([pad], muddy(8.0), {})
        self.assertEqual([m["delta_db"] for m in first["moves"]], [-1.2])
        self.assertEqual(first["progress"]["moved"], ["mud"])
        pad2 = dict(pad, volume_db=-9.2)
        same = self.critic_with([pad2], muddy(8.0), {"previous": first["progress"]})
        self.assertEqual(same["moves"], [])
        self.assertEqual(same["verdict"], "review", "the loop stops instead of capturing again for nothing")
        self.assertTrue(any("didn't change this" in f for f in same["findings"]), same["findings"])
        better = self.critic_with([pad2], muddy(6.8), {"previous": first["progress"]})
        self.assertEqual([m["delta_db"] for m in better["moves"]], [-0.6], "a move that helped goes on")

    def test_a_stalled_check_stays_stalled_for_the_rest_of_the_run(self):
        # review #3: mud from the song stalled on pass 2; on pass 3 it came back and cost another capture
        pad = {"index": 0, "id": 5, "name": "[HypnoRemix] Pad", "is_remix": True, "volume_db": -8.0, "baseline_db": -8.0}

        def gate(snr):
            c9 = {"ok": snr >= -9.0, "metrics": {"median_vocal_to_backing_snr_db": snr, "min_snr_threshold_db": -9.0}}
            return fake_gate(failed=("tonal_balance_corridor",), c9=c9,
                             metrics_by={"tonal_balance_corridor": {"bands_rel_mid_db": {"low_mid_mud_250_500": 8.0}}})
        p1 = self.critic_with([pad], gate(-14.0), {})
        self.assertEqual(sorted(p1["progress"]["moved"]), ["mud", "vocal_snr"])
        p2 = self.critic_with([dict(pad, volume_db=-9.5)], gate(-11.0), {"previous": p1["progress"]})
        self.assertEqual([m["reason"] for m in p2["moves"]], ["vocal_snr_headroom"], "mud stalled, the vocal goes on")
        p3 = self.critic_with([dict(pad, volume_db=-10.0)], gate(-8.5), {"previous": p2["progress"]})
        self.assertEqual(p3["moves"], [], "the stalled mud must not wake up again")
        self.assertEqual(p3["verdict"], "review")

    def test_a_band_that_improves_is_not_stalled_by_one_that_cannot_be_fixed(self):
        # review #4: thin sub with no bass layer pinned the whole tonal score, so 2 dB less mud read as no change
        pad = {"index": 0, "id": 5, "name": "[HypnoRemix] Pad", "is_remix": True, "volume_db": -8.0, "baseline_db": -8.0}
        tonal = lambda mud: fake_gate(failed=("tonal_balance_corridor",), metrics_by={"tonal_balance_corridor": {
            "bands_rel_mid_db": {"low_mid_mud_250_500": mud, "sub_bass_35_120": -20.0}}})
        p1 = self.critic_with([pad], tonal(8.0), {})
        self.assertEqual([m["delta_db"] for m in p1["moves"]], [-1.2])
        p2 = self.critic_with([dict(pad, volume_db=-9.2)], tonal(6.0), {"previous": p1["progress"]})
        self.assertEqual([m["delta_db"] for m in p2["moves"]], [-0.5], "the mud improved 2 dB: keep going")

    def test_a_move_cancelled_by_an_opposite_move_does_not_count_as_made(self):
        # review #12: -1.5 dB for a squashed low end and +2.5 dB for a thin sub net +1.0 dB on the bass: the low-end
        # crest move was not made, so next pass it must not read as "moved and changed nothing"
        bass = {"index": 0, "id": 6, "name": "[HypnoRemix] Sub Bass", "is_remix": True}
        gate = fake_gate(failed=("loudness_and_crest", "tonal_balance_corridor"), metrics_by={
            "loudness_and_crest": {"crest_factor_db": 12.0, "min_crest_factor_db": 8.0, "low_end_crest_db": 5.0,
                                   "min_low_end_crest_db": 6.5},
            "tonal_balance_corridor": {"bands_rel_mid_db": {"sub_bass_35_120": -20.0}}})
        res = self.critic_with([bass], gate, {})
        self.assertEqual([m["delta_db"] for m in res["moves"]], [1.0])
        self.assertEqual(res["progress"]["moved"], ["sub_thin"])

    def test_a_nan_measurement_makes_no_move(self):
        # review N9: a NaN low-end crest got the largest move (-1.5 dB) and a NaN mud band the 2.5 dB cap
        bass = {"index": 0, "id": 6, "name": "[HypnoRemix] Sub Bass", "is_remix": True}
        pad = {"index": 1, "id": 5, "name": "[HypnoRemix] Warm Pad", "is_remix": True}
        nan = float("nan")
        gate = fake_gate(failed=("loudness_and_crest", "tonal_balance_corridor"), tp=nan, metrics_by={
            "loudness_and_crest": {"crest_factor_db": 12.0, "min_crest_factor_db": 8.0, "low_end_crest_db": nan,
                                   "min_low_end_crest_db": 6.5},
            "tonal_balance_corridor": {"bands_rel_mid_db": {"low_mid_mud_250_500": nan, "sub_bass_35_120": float("inf"),
                                                            "harshness_2500_5500": nan}}})
        res = self.critic_with([bass, pad], gate, {})
        self.assertEqual(res["moves"], [])
        self.assertEqual(srv.critic_progress(gate()["checks_by_name"], gate()["metrics"]), {})

    def test_a_capture_of_only_nan_samples_counts_as_silent(self):
        y = np.full((48000 * 2, 2), np.nan, dtype=np.float32)
        sf.write(str(self.cap), y, 48000, subtype="FLOAT")
        bass = {"index": 0, "id": 6, "name": "[HypnoRemix] Sub Bass", "is_remix": True}
        res = srv.evaluate_and_recommend_mix({"tracks": [bass]}, str(self.cap), {})
        self.assertEqual(res["moves"], [])
        self.assertEqual(res["verdict"], "silent")

    def test_a_capture_too_short_to_judge_makes_no_move_and_says_so(self):
        # review N10: a 0.25 s capture was judged and got a -2.5 dB move
        pad = {"index": 0, "id": 5, "name": "[HypnoRemix] Pad", "is_remix": True}
        bad = fake_gate(failed=("tonal_balance_corridor",),
                        metrics_by={"tonal_balance_corridor": {"bands_rel_mid_db": {"low_mid_mud_250_500": 8.0}}})
        for secs in (0.25, 2.95):
            write_tone(self.cap, secs, 0.2)
            res = self.critic_with([pad], bad, {"previous": {"metrics": {}, "moved": [], "stalled": ["mud"]}})
            self.assertFalse(res["ok"], secs)
            self.assertEqual(res["verdict"], "too_short")
            self.assertEqual(res["moves"], [])
            self.assertNotIn("progress", res, "a capture that was not judged must not start or extend a stalled state")
            self.assertIn("Too short to judge: record at least 3 seconds", res["error"])
            self.assertEqual(res["findings"], [res["error"]])
        write_tone(self.cap, 3.0, 0.2)
        res = self.critic_with([pad], bad, {})
        self.assertTrue(res["ok"], "a capture exactly at the minimum is judged")
        self.assertTrue(res["moves"])

    def test_the_device_shows_a_too_short_capture_like_a_silent_one(self):
        # hypnoremix_bridge.js: ok === false -> setStatus(res.error) and the ratchet stops, with no moves applied
        js = (Path(srv.__file__).parent / "hypnoremix_bridge.js").read_text(encoding="utf-8")
        self.assertIn("if (res && res.ok === false)", js)
        self.assertIn("setStatus(res.error ||", js)

    def test_lifting_pads_for_bare_a_cappella_gaps_stops_when_it_does_not_help(self):
        # review #12: the +1.5 dB pad lift for bare a cappella gaps was never checked, so it repeated to +3 dB
        pad = {"index": 0, "id": 5, "name": "[HypnoRemix] Warm Pad", "is_remix": True, "volume_db": -8.0, "baseline_db": -8.0}
        c9 = {"ok": False, "metrics": {"median_vocal_to_backing_snr_db": -5.0, "min_snr_threshold_db": -9.0,
                                       "bare_acapella_dropouts": [{"start_s": 2.0}, {"start_s": 9.0}]}}
        p1 = self.critic_with([pad], fake_gate(c9=c9), {})
        self.assertEqual([m["delta_db"] for m in p1["moves"]], [1.5])
        p2 = self.critic_with([dict(pad, volume_db=-6.5)], fake_gate(c9=c9), {"previous": p1["progress"]})
        self.assertEqual(p2["moves"], [], "the gaps did not close: no second lift")

    def test_thin_low_end_lifts_only_a_bass_layer(self):
        # before: with no bass layer the pad was lifted 2.5 dB, which added mids and measured thinner still
        thin = fake_gate(failed=("tonal_balance_corridor",),
                         metrics_by={"tonal_balance_corridor": {"bands_rel_mid_db": {"sub_bass_35_120": -20.0}}})
        pad = {"index": 0, "id": 5, "name": "[HypnoRemix] Pad", "is_remix": True}
        self.assertEqual(self.critic([pad], thin)["moves"], [])
        bass = {"index": 1, "id": 6, "name": "[HypnoRemix] Sub Bass", "is_remix": True}
        moved = {m["track_index"]: m["delta_db"] for m in self.critic([pad, bass], thin)["moves"]}
        self.assertEqual(moved, {1: 2.5})

    def test_a_move_clamped_away_is_not_counted_as_made(self):
        pad = {"index": 0, "id": 5, "name": "[HypnoRemix] Pad", "is_remix": True, "volume_db": -11.0, "baseline_db": -8.0}
        gate = fake_gate(failed=("tonal_balance_corridor",),
                         metrics_by={"tonal_balance_corridor": {"bands_rel_mid_db": {"low_mid_mud_250_500": 8.0}}})
        res = self.critic_with([pad], gate, {})
        self.assertEqual(res["moves"], [])
        self.assertEqual(res["progress"]["moved"], [])

    def test_vocal_selection_rules(self):
        names = lambda tr: [t["name"] for t in srv.select_vocal_tracks(tr)]
        self.assertEqual(names([{"index": 0, "id": 1, "name": "Lead Guitar"}, {"index": 1, "id": 2, "name": "Lead Synth"},
                                {"index": 2, "id": 3, "name": "Lead Vocal"}, {"index": 3, "id": 4, "name": "Lead Vox"},
                                {"index": 4, "id": 5, "name": "Lead"}, {"index": 5, "id": 6, "name": "Keys Lead"},
                                {"index": 6, "id": 7, "name": "Harmonica"}]),
                         ["Lead Vocal", "Lead Vox"])
        mixed = [{"index": 0, "id": 1, "name": "Vocals", "is_foldable": True},
                 {"index": 1, "id": 2, "name": "Lead Vocal", "group_id": 1},
                 {"index": 2, "id": 3, "name": "Guitar DI", "group_id": 1}]
        self.assertEqual(names(mixed), ["Lead Vocal"], "a group that holds a non-vocal is never moved as a whole")
        nested = [{"index": 0, "id": 1, "name": "Vocals", "is_foldable": True},
                  {"index": 1, "id": 2, "name": "Backing Vocals", "is_foldable": True, "group_id": 1},
                  {"index": 2, "id": 3, "name": "Harmony 1", "group_id": 2}]
        self.assertEqual(names(nested), ["Vocals"])

    def test_pad_and_reverb_moves_only_touch_remix_tracks(self):
        bands = {"low_mid_mud_250_500": 9.0}
        gate = fake_gate(failed=("tonal_balance_corridor",))
        base = gate()
        base["checks_by_name"]["tonal_balance_corridor"]["metrics"] = {"bands_rel_mid_db": bands}
        tracks = [{"index": 0, "id": 1, "name": "Pad Strings", "is_remix": False},
                  {"index": 1, "id": 2, "name": "Chord Piano", "is_remix": False},
                  {"index": 2, "id": 3, "name": "[HypnoRemix] Warm Pad", "is_remix": True}]
        res = self.critic(tracks, lambda *a, **k: base)
        self.assertEqual([m["track_index"] for m in res["moves"]], [2])


class CriticTechnique(Critic):
    """Moves follow mixing technique, not loudness; advisory checks and listen items are findings only."""

    PADS = [{"index": 0, "id": 1, "name": "[HypnoRemix] Warm Pad", "is_remix": True},
            {"index": 1, "id": 2, "name": "[HypnoRemix] Strings", "is_remix": True},
            {"index": 2, "id": 3, "name": "Lead Vocal"},
            {"index": 3, "id": 4, "name": "Harmony 1"}]

    def test_advisory_failure_is_a_finding_but_no_move(self):
        gate = fake_gate(failed=("tonal_balance_corridor",), advisory=("tonal_balance_corridor",),
                         metrics_by={"tonal_balance_corridor": {"bands_rel_mid_db": {"low_mid_mud_250_500": 9.0}}})
        res = self.critic(self.PADS, gate)
        self.assertEqual(res["moves"], [])
        self.assertEqual(res["verdict"], "pass")
        self.assertEqual(res["release_gate"]["failed_checks"], [])

    def test_listen_item_becomes_a_timed_finding_and_does_not_block_a_pass(self):
        gate = fake_gate(full=True, checks_run=tuple(f"c{i}" for i in range(10)),
                         listen=[{"check": "x", "id": 7, "time_s": 63.2, "note": "possible click"}, {"check": "y", "id": 8, "note": "check the ending"}])
        res = self.critic([], gate)
        self.assertIn("Listen at 1:03 \u2014 possible click", res["findings"])
        self.assertIn("check the ending", res["findings"])
        self.assertEqual(res["verdict"], "pass")
        self.assertIn("2 spots to check by ear", res["findings"][0])
        self.assertEqual(len(res["release_gate"]["listen"]), 2)
        self.assertAlmostEqual(res["score"], 9.1, places=1)     # 9.5 - 2 x 0.2

    def test_mud_excess_of_2_db_moves_pads_by_minus_1_db(self):
        gate = fake_gate(failed=("tonal_balance_corridor",),
                         metrics_by={"tonal_balance_corridor": {"bands_rel_mid_db": {"low_mid_mud_250_500": 7.5}}})
        res = self.critic(self.PADS, gate)
        self.assertEqual({m["track_index"]: m["delta_db"] for m in res["moves"]}, {0: -1.0, 1: -1.0})

    def test_vocal_snr_4_db_under_threshold_lifts_vocals_and_tucks_layers(self):
        c9 = {"ok": False, "metrics": {"median_vocal_to_backing_snr_db": -13.0, "min_snr_threshold_db": -9.0}}
        res = self.critic(self.PADS, fake_gate(c9=c9))
        moved = {m["track_index"]: m["delta_db"] for m in res["moves"]}
        self.assertEqual(moved, {0: -1.0, 1: -1.0, 2: 2.0, 3: 2.0})

    def test_loudness_only_failure_moves_nothing(self):
        for lufs, crest in ((-6.0, 10.0), (-20.0, 10.0), (-11.0, 4.0)):
            gate = fake_gate(failed=("loudness_and_crest",), metrics_by={"loudness_and_crest": {
                "integrated_lufs": lufs, "target_lufs_range": [-14.5, -8.5], "crest_factor_db": crest, "min_crest_factor_db": 8.5,
                "low_end_crest_db": 10.0, "min_low_end_crest_db": 6.5}})
            res = self.critic(self.PADS, gate)
            self.assertEqual(res["moves"], [])
            self.assertTrue(res["findings"])
            if crest >= 8.5:
                # the capture is the mix before mastering: its loudness alone is a note, not a failure
                self.assertEqual(res["verdict"], "pass")
                self.assertEqual(res["release_gate"]["failed_checks"], [])
                self.assertIn(f"Loudness before mastering: {lufs:.1f} LUFS. The master export brings it to your loudness target.",
                              res["findings"])
                self.assertFalse(any(f.startswith("loudness_and_crest") for f in res["findings"]))
            else:
                # a squashed mix is a real fault a fader cannot fix: stop and say so instead of capturing again
                self.assertEqual(res["verdict"], "review")
                self.assertEqual(res["release_gate"]["failed_checks"], ["loudness_and_crest"])

    def test_no_moves_left_ends_the_ratchet_with_review(self):
        gate = fake_gate(failed=("silence_and_automation_mutes",))
        res = self.critic(self.PADS, gate)
        self.assertEqual(res["moves"], [])
        self.assertEqual(res["verdict"], "review")
        self.assertIn("silence_and_automation_mutes failed", res["findings"])

    def test_true_peak_move_is_proportional_and_only_for_real_headroom_trouble(self):
        quiet = self.critic(self.PADS, fake_gate(failed=("clicks_clipping_and_true_peak",), tp=-0.8))
        self.assertEqual(quiet["moves"], [])
        hot = self.critic(self.PADS, fake_gate(failed=("clicks_clipping_and_true_peak",), tp=1.0))
        self.assertEqual({m["track_index"]: m["delta_db"] for m in hot["moves"]}, {0: -1.0, 1: -1.0})

    def test_full_gate_comes_from_the_hypnomix_package(self):
        self.assertTrue(srv.FULL_RELEASE_GATE)
        self.assertEqual(srv.evaluate_audio_release_gate.__module__, "hypnomix.ears.release_gate")
        self.assertIn("All 10 Release Gate checks passed", srv.gate_pass_text(10, True))
        self.assertIn("3 spots to check by ear", srv.gate_pass_text(10, True, 3))
        self.assertNotIn("by ear", srv.gate_pass_text(10, True))


class CriticSection(Isolated):
    """A critic capture is a 20 s section: its first and last moments are not the song's intro and ending."""
    def setUp(self):
        super().setUp()
        self.cap = write_tone(self.tmp / "cap.wav", 3.0, 0.2)

    def gate(self):
        def g(*_a, **_k):
            checks = {"intro_outro_envelope": {"id": 10, "ok": False, "metrics": {}, "reasons": ["Abrupt hard-chopped ending"]},
                      "clicks_clipping_and_true_peak": {"id": 3, "ok": True, "metrics": {}}}
            return {"ok": False, "status": "FAIL", "failed_checks": ["intro_outro_envelope"],
                    "failures": ["[#10 intro_outro_envelope] Abrupt hard-chopped ending: final 100 ms RMS is -12.03 dBFS"],
                    "checks_by_name": checks, "checks_run": ["clicks_clipping_and_true_peak", "intro_outro_envelope"],
                    "full_gate": True,
                    "listen": [{"check": "silence_and_automation_mutes", "id": 2, "time_s": 0.0,
                                "note": "The song starts with 6.0 seconds of near-silence; trim it unless the quiet start is intended."},
                               {"check": "sudden_volume_jumps", "id": 5, "time_s": 8.0, "note": "The level jumps up by 9 dB at 0:08."}],
                    "metrics": {"integrated_lufs": -12.0, "sample_peak_dbfs": -3.0, "true_peak_dbtp": -3.0, "crest_factor_db": 10.0}}
        return g

    def run_critic(self, **cfg):
        with mock.patch.object(srv, "evaluate_audio_release_gate", self.gate()):
            return srv.evaluate_and_recommend_mix({"tracks": []}, str(self.cap), cfg)

    def test_section_skips_the_ending_check_and_edge_silence_notes(self):
        r = self.run_critic()
        self.assertEqual(r["verdict"], "pass")
        self.assertFalse(any("Abrupt" in f for f in r["findings"]))
        self.assertFalse(any("starts with" in f for f in r["findings"]))
        self.assertTrue(any("0:08" in f for f in r["findings"]), "mid-section listen notes stay")
        self.assertEqual(r["findings"][0].split(" \u2014")[0],
                         "All 1 checks for this section passed; Master checks the song's start and end")

    def test_full_song_capture_keeps_the_ending_check(self):
        r = self.run_critic(full_song=True)
        self.assertNotEqual(r["verdict"], "pass")
        self.assertTrue(any("Abrupt" in f for f in r["findings"]))

    def test_gate_as_section_leaves_the_original_alone(self):
        g = self.gate()()
        s = srv.gate_as_section(g)
        self.assertTrue(s["ok"])
        self.assertEqual(s["status"], "PASS")
        self.assertTrue(s["checks_by_name"]["intro_outro_envelope"]["skipped"])
        self.assertFalse(g["checks_by_name"]["intro_outro_envelope"]["ok"])
        self.assertEqual(g["failed_checks"], ["intro_outro_envelope"])


class TuneDefaults(Isolated):
    def test_defaults_and_clamps(self):
        t = srv._tune_settings({}, {})
        self.assertEqual((t["amount"], t["tolerance"], t["max_cents"]), (0.35, 20.0, 25.0))
        t = srv._tune_settings({"amount": 0.85, "tolerance": 10, "max_cents": 60}, {})
        self.assertEqual((t["amount"], t["tolerance"], t["max_cents"]), (0.35, 20.0, 25.0))
        t = srv._tune_settings({"amount": 0.2, "tolerance": 30, "max_cents": 10}, {})
        self.assertEqual((t["amount"], t["tolerance"], t["max_cents"]), (0.2, 30.0, 10.0))
        t = srv._tune_settings({"amount": 0.85, "tolerance": 10, "max_cents": 60, "person_approved": True}, {})
        self.assertEqual((t["amount"], t["tolerance"], t["max_cents"], t["person_approved"]), (0.85, 10.0, 60.0, True))
        t = srv._tune_settings({}, {"tune_amount": 0.9}, amount_keys=("tune_amount", "amount"))
        self.assertEqual(t["amount"], 0.35)

    def test_endpoint_passes_only_clamped_numbers_to_the_dsp(self):
        seen = {}

        def fake(**kw):
            seen.update(kw)
            return {"ok": True}
        vox = write_tone(self.tmp / "v.wav", 0.6)
        with mock.patch.object(srv.dsp, "tune_vocal_chord_safe", fake):
            res = srv.tune_vocal_endpoint({"vocal_path": str(vox), "amount": 0.85, "tolerance": 10, "max_cents": 60,
                                           "out_dir": str(self.tmp / "exports" / "S" / "_working" / "t")})
        self.assertEqual((seen["amount"], seen["tolerance"], seen["max_cents"]), (0.35, 20.0, 25.0))
        self.assertEqual(res["tuning_limits"]["max_cents"], 25.0)


class LegacyFolder(Isolated):
    def setUp(self):
        super().setUp()
        self.fx = self.tmp / "home" / "Library" / "Max Audio Effect"
        self.old = self.fx / "HypnoMix Remixer"
        self.old.mkdir(parents=True)
        self.notes = []

    def test_our_old_files_are_moved_to_a_backup_not_deleted(self):
        (self.old / "HypnoMix Remixer.amxd").write_bytes(b"x")
        (self.old / "hypnomix_remixer.js").write_text("// js", encoding="utf-8")
        dest = MRD.retire_legacy_folder(self.fx, self.tmp / "bk", say=self.notes.append)
        self.assertFalse(self.old.exists())
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["HypnoMix Remixer.amxd", "hypnomix_remixer.js"])
        self.assertTrue(str(dest).startswith(str(self.tmp / "bk")))
        self.assertEqual(len(self.notes), 1)

    def test_a_folder_with_anything_else_is_left_alone(self):
        (self.old / "HypnoMix Remixer.amxd").write_bytes(b"x")
        (self.old / "my notes.txt").write_text("mine", encoding="utf-8")
        self.assertIsNone(MRD.retire_legacy_folder(self.fx, self.tmp / "bk", say=self.notes.append))
        self.assertTrue((self.old / "my notes.txt").exists())
        self.assertEqual(len(self.notes), 1)
        self.assertIn("my notes.txt", self.notes[0])
        self.assertFalse((self.tmp / "bk").exists())

    def test_nothing_to_do_without_the_old_folder(self):
        self.old.rmdir()
        self.assertIsNone(MRD.retire_legacy_folder(self.fx, self.tmp / "bk", say=self.notes.append))
        self.assertEqual(self.notes, [])

    def test_update_of_the_device_retires_it(self):
        text = (ROOT / "hypnomix" / "app" / "plugin_updates.py").read_text(encoding="utf-8")
        self.assertIn("retire_legacy_folder", text)
        self.assertIn("retire_legacy_folder", Path(MRD.__file__).read_text(encoding="utf-8"))


FAKE_LIVE = r"""
var SET = {tracks: [
  {id: 11, name: "Vocals", fold: 1, group: 0, vol: 0.85, pan: 0, mute: 0},
  {id: 12, name: "Lead Vocal", fold: 0, group: 11, vol: 0.775, pan: 0, mute: 0},
  {id: 13, name: "Drums", fold: 0, group: 0, vol: 0.7, pan: -0.2, mute: 0}]};
var out = [], statusLog = [];
function outlet() { var a = [].slice.call(arguments); out.push(a); if (a[0] == 2) statusLog.push(a[2]); }
function find(id) { for (var i = 0; i < SET.tracks.length; i++) if (SET.tracks[i].id == id) return SET.tracks[i]; return null; }
function LiveAPI(path) {
  this.path = path; this.id = "0"; this.kind = "";
  var m = /^live_set tracks (\d+)(?: mixer_device (volume|panning))?$/.exec(path);
  if (path == "live_set") { this.id = "1"; this.kind = "song"; }
  else if (/^id (\d+)$/.test(path)) { this.t = find(path.split(" ")[1]); if (this.t) { this.id = String(this.t.id); this.kind = "track"; } }
  else if (m && SET.tracks[+m[1]]) { this.t = SET.tracks[+m[1]]; this.kind = m[2] || "track"; this.id = m[2] ? "900" + m[1] : String(this.t.id); }
  this.get = function (k) {
    if (this.kind == "song") {
      if (k == "tracks") { var r = []; SET.tracks.forEach(function (t) { r.push("id"); r.push(t.id); }); return r; }
      if (k == "tempo") return [120]; if (k == "loop") return [0];
      return [0];
    }
    if (this.kind == "track") {
      if (k == "name") return [this.t.name]; if (k == "is_foldable") return [this.t.fold];
      if (k == "group_track") return ["id", this.t.group]; if (k == "mute") return [this.t.mute]; return [0];
    }
    if (this.kind == "volume") return [this.t.vol];
    if (this.kind == "panning") return [this.t.pan];
    return [0];
  };
  this.set = function (k, v) {
    if (this.kind == "volume" && k == "value") this.t.vol = v;
    if (this.kind == "panning" && k == "value") this.t.pan = v;
    if (this.kind == "track" && k == "mute") this.t.mute = v;
  };
  this.getcount = function () { return SET.tracks.length; };
}
function Task() { this.repeat = function () {}; this.cancel = function () {}; }
var mgraphics = {init: function () {}, redraw: function () {}};
"""


class LiveScript(Isolated):
    def run_js(self, body):
        runner = _jscheck.need_runner(self)
        js = FAKE_LIVE + MRD.render_js(8791) + "\n" + body
        f = self.tmp / "live_test.js"
        f.write_text(js, encoding="utf-8")
        r = subprocess.run(runner + [str(f)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_fader_mapping(self):
        out = self.run_js("print(JSON.stringify({z: dbToLiveGain(0), m3: dbToLiveGain(-3), p6: dbToLiveGain(6), p9: dbToLiveGain(9),"
                          "m18: dbToLiveGain(-18), m36: dbToLiveGain(-36), off: dbToLiveGain(-90),"
                          "back: [liveGainToDb(0.85), liveGainToDb(0.775), liveGainToDb(1.0), liveGainToDb(0.4), liveGainToDb(dbToLiveGain(-30))]}));")
        self.assertAlmostEqual(out["z"], 0.85, places=6)
        self.assertAlmostEqual(out["m3"], 0.775, places=6)
        self.assertAlmostEqual(out["p6"], 1.0, places=6)
        self.assertEqual(out["p9"], 1.0)
        self.assertAlmostEqual(out["m18"], 0.40, places=6)
        self.assertTrue(0.0 < out["m36"] < 0.40)
        self.assertEqual(out["off"], 0.0)
        for got, want in zip(out["back"], (0.0, -3.0, 6.0, -18.0, -30.0)):
            self.assertAlmostEqual(got, want, places=4)

    # Read back from Live 12 on 2026-12-19: (fader value, Live's own display in dB) on a real track.
    LIVE_READINGS = ((1.0, 6.0), (0.85, 0.0), (0.775, -2.998), (0.45, -16.0), (0.40, -18.0), (0.375, -19.176),
                     (0.35, -20.6), (0.30, -24.2), (0.25, -28.8), (0.20, -34.4), (0.15, -41.0), (0.10, -48.6),
                     (0.07, -53.64), (0.05, -57.2), (0.03, -60.92), (0.02, -63.373), (0.01, -66.4))

    def test_fader_mapping_matches_lives_own_display(self):
        vals = [v for v, _ in self.LIVE_READINGS]
        dbs = [d for _, d in self.LIVE_READINGS]
        out = self.run_js("var V = %s, D = %s;"
                          "print(JSON.stringify({db: V.map(liveGainToDb), v: D.map(dbToLiveGain)}));" % (json.dumps(vals), json.dumps(dbs)))
        for (v, want_db), got_db, got_v in zip(self.LIVE_READINGS, out["db"], out["v"]):
            self.assertAlmostEqual(got_db, want_db, delta=0.06, msg=f"fader {v}")      # Live shows 0.1 dB steps
            self.assertAlmostEqual(got_v, v, delta=0.002, msg=f"{want_db} dB")
        from hypnomix.app import m4l_chat_ui as MCU
        for v, want_db in self.LIVE_READINGS:
            self.assertAlmostEqual(MCU._slider_to_db(v), want_db, delta=0.06, msg=f"chat fallback, fader {v}")

    def test_group_tracks_are_not_asked_for_arrangement_clips_and_a_closed_app_is_polled_slowly(self):
        # Found in Live 12 (2026-12-19): asking a group track for arrangement_clips logged "Main, Group and Return
        # Tracks have no arrangement clips" every sync, and with the app closed the device asked port 8791 every 0.9 s.
        out = self.run_js(
            "var asked = [], Orig = LiveAPI;"
            "LiveAPI = function (p) { var o = new Orig(p), g = o.get;"
            "  o.get = function (k) { if (k == 'arrangement_clips') asked.push(p); return g.call(o, k); }; return o; };"
            "collectAudioClips('live_set tracks 0', 'Vocals'); collectAudioClips('live_set tracks 2', 'Drums');"
            "LiveAPI = Orig;"
            "var opened = 0;"
            "XMLHttpRequest = function () { this.open = function () { opened++; }; this.setRequestHeader = function () {};"
            "  this.send = function () {}; };"
            "var closed = []; for (var i = 0; i < 12; i++) { st.busy = false; tick(); closed.push(opened); }"
            "var before = opened; for (var j = 0; j < 4; j++) { st.busy = false; st.lastOk = now(); tick(); }"
            "print(JSON.stringify({asked: asked, closed: closed, open: opened - before}));")
        self.assertEqual(out["asked"], ["live_set tracks 2"])
        self.assertEqual(out["closed"], [1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 3, 3])      # every 5th tick while closed
        self.assertEqual(out["open"], 4)                                            # every tick once it answers
        from hypnomix.app import m4l_arranger_device, m4l_chat_device
        for mod in (m4l_arranger_device, m4l_chat_device):
            src = Path(mod.__file__).read_text(encoding="utf-8")
            self.assertIn("var due = connected() || st.tickCount % 5 === 1;", src, mod.__name__)
        self.assertIn('if (readBool(trk, "is_foldable")) return clips;', Path(m4l_arranger_device.__file__).read_text(encoding="utf-8"))

    def test_restore_goes_back_to_the_first_snapshot_and_follows_track_ids(self):
        out = self.run_js(
            "snapshot_mix();"                                           # the original mix
            "SET.tracks[2].vol = 0.6; snapshot_mix();"                  # a later Generate/Ratchet must NOT overwrite it
            "SET.tracks[2].vol = 0.5; SET.tracks[0].vol = 0.9;"
            "var t0 = SET.tracks[0]; SET.tracks[0] = SET.tracks[2]; SET.tracks[2] = t0;"   # tracks reordered
            "restore_mix();"
            "var after = {};"
            "SET.tracks.forEach(function (t) { after[t.id] = t.vol; });"
            "var kept = statusLog.slice();"
            "restore_mix();"                                            # nothing saved any more
            "print(JSON.stringify({after: after, last: statusLog[statusLog.length - 1], snap: mixSnapshot}));")
        self.assertAlmostEqual(out["after"]["13"], 0.7, places=6)
        self.assertAlmostEqual(out["after"]["11"], 0.85, places=6)
        self.assertAlmostEqual(out["after"]["12"], 0.775, places=6)
        self.assertIsNone(out["snap"])
        self.assertIn("No mix snapshot", out["last"])

    def test_restore_skips_a_track_that_was_deleted(self):
        out = self.run_js("snapshot_mix(); SET.tracks.splice(1, 1); SET.tracks[0].vol = 0.5; restore_mix();"
                          "print(JSON.stringify({v: SET.tracks[0].vol, n: SET.tracks.length, msg: statusLog[statusLog.length - 1]}));")
        self.assertAlmostEqual(out["v"], 0.85, places=6)
        self.assertIn("1 no longer in the set", out["msg"])

    def test_five_passes_never_move_a_track_more_than_3_db(self):
        out = self.run_js(
            "var mv = JSON.stringify({moves: [{track_index: 2, track_id: 13, delta_db: -3}, {track_index: 0, track_id: 11, delta_db: 3}]});"
            "var d2 = liveGainToDb(SET.tracks[2].vol), d0 = liveGainToDb(SET.tracks[0].vol);"
            "snapshot_mix();"
            "for (var p = 0; p < 5; p++) apply_mix_moves(mv);"
            "print(JSON.stringify({d2: d2, d0: d0, n2: liveGainToDb(SET.tracks[2].vol), n0: liveGainToDb(SET.tracks[0].vol)}));")
        self.assertAlmostEqual(out["n2"] - out["d2"], -3.0, places=3)
        self.assertAlmostEqual(out["n0"] - out["d0"], 3.0, places=3)

    def test_moves_without_a_prior_snapshot_still_limit_the_total(self):
        out = self.run_js(
            "var mv = JSON.stringify({moves: [{track_index: 2, delta_db: -2}]});"
            "var d2 = liveGainToDb(SET.tracks[2].vol);"
            "for (var p = 0; p < 5; p++) apply_mix_moves(mv);"
            "print(JSON.stringify({d: liveGainToDb(SET.tracks[2].vol) - d2}));")
        self.assertGreaterEqual(out["d"], -3.0001)

    def test_summary_carries_group_and_baseline_for_the_daemon(self):
        out = self.run_js("print(JSON.stringify(getTracksSummary().tracks.map(function (t) { return [t.id, t.group_id, t.is_foldable, t.baseline_db]; })));")
        self.assertEqual(out[0][2], True)
        self.assertEqual(out[1][1], 11)
        self.assertIsNone(out[0][1])


class ScriptsParse(Isolated):
    def test_bridge_and_generated_live_script_parse(self):
        live = self.tmp / "hypnoremix_live.js"
        live.write_text(MRD.render_js(8791), encoding="utf-8")
        built = self.tmp / "bridge.js"
        built.write_text((M4L_DIR / "hypnoremix_bridge.js").read_text(encoding="utf-8").replace('"__PYTHON__"', json.dumps(sys.executable)),
                         encoding="utf-8")
        try:
            problems = _jscheck.parse({"hypnoremix_bridge.js": M4L_DIR / "hypnoremix_bridge.js", "built bridge": built, "hypnoremix_live.js": live})
        except _jscheck.Missing as e:
            self.skipTest(str(e))
        self.assertEqual(problems, [])

    def test_python_path_is_quoted_safely_in_the_built_bridge(self):
        src = (M4L_DIR / "hypnoremix_bridge.js").read_text(encoding="utf-8")
        self.assertEqual(src.count('"__PYTHON__"'), 1)
        self.assertNotIn("__PYTHON__", MRD.__dict__.get("JS", ""))


BRIDGE_HARNESS = r"""
const Module = require("module");
const handlers = {}, outs = [];
const stub = { addHandler: (n, f) => { handlers[n] = f; }, outlet: (...a) => outs.push(a), post: () => {} };
const orig = Module._load;
Module._load = function (req, ...rest) { return req === "max-api" ? stub : orig.call(this, req, ...rest); };
const b = require(process.argv[2]);
const status = () => outs.filter((o) => o[0] === "status").map((o) => o[2]);
const done = (o) => { console.log(JSON.stringify(o)); process.exit(0); };
"""


class Bridge(Isolated):
    def run_node(self, body):
        node = __import__("shutil").which("node")
        if not node:
            self.skipTest(_jscheck.NO_RUNNER)
        f = self.tmp / "bridge_test.js"
        f.write_text(BRIDGE_HARNESS + body, encoding="utf-8")
        r = subprocess.run([node, str(f), str(M4L_DIR / "hypnoremix_bridge.js")], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30),
                           env=dict(os.environ, HYPNOREMIX_PYTHON=""))
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_missing_python_does_not_crash_node_for_max(self):
        out = self.run_node("""
            b.spawnPython('/no/such/python-for-hypnoremix-test', '/x.py').then((ok) => {
                setTimeout(() => done({ ok, alive: true }), 300);   // an unhandled 'error' event would have killed us by now
            });""")
        self.assertFalse(out["ok"])
        self.assertTrue(out["alive"])

    def test_unbuilt_placeholder_and_missing_baked_path_are_skipped(self):
        out = self.run_node("done({ c: b.pythonCandidates() });")
        self.assertNotIn("__PYTHON__", out["c"])
        self.assertIn("python3", out["c"])

    def test_each_critic_pass_sends_what_the_last_one_measured(self):
        out = self.run_node("""
            const bodies = [];
            const replies = [
                { ok: true, verdict: "refine", moves: [{ track_index: 0, delta_db: -1.0 }], findings: [], progress: { metrics: { a: 1 }, moved: ["a"] } },
                { ok: true, verdict: "review", moves: [], findings: ["x"], progress: { metrics: { a: 1.1 }, moved: [] } },
            ];
            const http = require("http");
            http.request = (opts, cb) => {
                let body = "";
                const EE = require("events");
                const req = new EE();
                req.write = (d) => { body += d; };
                req.destroy = () => {};
                req.end = () => setImmediate(() => {
                    let reply = { ok: true };
                    if (opts.path === "/critic/ratchet") { bodies.push(JSON.parse(body)); reply = replies[bodies.length - 1]; }
                    const res = new EE(); res.statusCode = 200; cb(res);
                    res.emit("data", Buffer.from(JSON.stringify(reply))); res.emit("end");
                });
                return req;
            };
            b.state.last_critic_progress = { metrics: { stale: 1 }, moved: ["stale"] };   // left over from an earlier ratchet
            handlers.action_ratchet();
            setTimeout(() => {
                handlers.lom_reply("capture_done", "{}");
                setTimeout(() => {
                    handlers.lom_reply("capture_done", "{}");
                    setTimeout(() => done({ prev: bodies.map((x) => x.previous) }), 900);
                }, 2200);
            }, 500);""")
        self.assertEqual(out["prev"], [None, {"metrics": {"a": 1}, "moved": ["a"]}])

    def test_after_moving_faders_the_next_pass_reads_them_again(self):
        # review #8: the set was read once per ratchet, so pass 2 on sent pass 1's levels: the critic could not see a
        # track already at its 3 dB limit, asked for moves Live refused, and then blamed the user's tracks
        out = self.run_node("""
            const replies = [
                { ok: true, verdict: "refine", moves: [{ track_index: 0, delta_db: -1.0 }], findings: [], progress: null },
                { ok: true, verdict: "review", moves: [], findings: ["x"], progress: null },
            ];
            let n = 0;
            const http = require("http");
            http.request = (opts, cb) => {
                const EE = require("events");
                const req = new EE();
                req.write = () => {};
                req.destroy = () => {};
                req.end = () => setImmediate(() => {
                    const reply = opts.path === "/critic/ratchet" ? replies[n++] : { ok: true };
                    const res = new EE(); res.statusCode = 200; cb(res);
                    res.emit("data", Buffer.from(JSON.stringify(reply))); res.emit("end");
                });
                return req;
            };
            handlers.action_ratchet();
            setTimeout(() => {
                handlers.lom_reply("capture_done", "{}");
                setTimeout(() => done({ lom: outs.filter((o) => o[0] === "lom").map((o) => o[1]) }), 900);
            }, 500);""")
        lom = out["lom"]
        self.assertIn("apply_mix_moves", lom)
        self.assertIn("inspect_set", lom[lom.index("apply_mix_moves") + 1:], lom)

    def test_a_ratchet_click_during_a_capture_changes_nothing(self):
        out = self.run_node("""
            b.state.capturing = true;
            b.state.ratchet_remaining = 2;
            b.state.last_critic_progress = { metrics: { a: 1 }, moved: ["a"] };
            handlers.action_ratchet();
            setTimeout(() => done({ left: b.state.ratchet_remaining, prev: b.state.last_critic_progress }), 400);""")
        self.assertEqual(out["left"], 2)
        self.assertEqual(out["prev"], {"metrics": {"a": 1}, "moved": ["a"]})

    def test_master_captures_first_and_refuses_without_a_fresh_capture(self):
        out = self.run_node("""
            handlers.lom_reply("set_info", JSON.stringify({ tempo: 120, song_length_beats: 64, loop_on: false, loop_start_beats: 0 }));
            handlers.action_master();
            setTimeout(() => {
                const cap = outs.filter((o) => o[0] === "lom" && o[1] === "start_capture");
                handlers.lom_reply("capture_done", "{}");          // nothing was recorded: the file does not exist
                setTimeout(() => done({ cap, status: status(), fetched: outs.some((o) => o[1] === "add_remix_tracks") }), 900);
            }, 600);""")
        self.assertEqual(len(out["cap"]), 1)
        self.assertIn("_master.wav", out["cap"][0][2])
        self.assertNotIn("/tmp/hypnoremix_capture.wav", out["cap"][0][2])
        self.assertEqual(out["cap"][0][3], 0)
        self.assertTrue(any("No fresh capture" in s for s in out["status"]), out["status"])
        self.assertTrue(any("Capturing the whole song" in s for s in out["status"]), out["status"])

    def test_master_capture_plan_is_the_whole_song_or_the_loop(self):
        out = self.run_node("""
            b.state.last_set_info = { tempo: 120, song_length_beats: 240, loop_on: false };
            const whole = b.masterCapturePlan();
            b.state.last_set_info = { tempo: 60, song_length_beats: 240, loop_on: true, loop_start_beats: 16, loop_length_beats: 32 };
            const loop = b.masterCapturePlan();
            b.state.last_set_info = { tempo: 120, song_length_beats: 0, loop_on: false };
            done({ whole, loop, none: b.masterCapturePlan() });""")
        self.assertEqual(out["whole"]["start"], 0)
        self.assertAlmostEqual(out["whole"]["secs"], 240 * 0.5 + 1.5)
        self.assertEqual(out["loop"]["start"], 16)
        self.assertAlmostEqual(out["loop"]["secs"], 32 + 1.5)
        self.assertIsNone(out["none"])

    def test_a_long_status_fits_the_device_box_and_drops_check_ids(self):
        # seen in Live 12: a 110-character "fix by hand" note ran over the Score and LUFS lines
        long = ("Ratchet done, fix by hand: [#6 tonal_balance_corridor] Excessive sub-bass boom (35\u2013120 Hz is "
                "+38.75 dB relative to 800\u20132000 Hz; max +12 dB)")
        out = self.run_node("done({ cut: b.fitStatus(%s), short: b.fitStatus('Capturing live Master audio...') });"
                            % json.dumps(long))
        self.assertLessEqual(len(out["cut"]), 80)
        self.assertTrue(out["cut"].startswith("Ratchet done, fix by hand: Excessive sub-bass boom"), out["cut"])
        self.assertTrue(out["cut"].endswith("..."), out["cut"])
        self.assertEqual(out["short"], "Capturing live Master audio...")

    def test_device_names_are_per_instance_temp_files(self):
        out = self.run_node("done({ a: b.state.last_capture_path, m: b.state.master_capture_path });")
        self.assertNotEqual(out["a"], out["m"])
        # The folder is node's os.tmpdir(). Windows can spell it with an 8.3 short name (RUNNER~1), another case and
        # forward slashes, and realpath does not always expand the short name, so compare the folder itself (samefile
        # stats both) with every temp folder the child could have read.
        import tempfile
        cands = {c for c in (tempfile.gettempdir(), os.environ.get("TEMP"), os.environ.get("TMP"), os.environ.get("TMPDIR")) if c}
        def same(d, c):
            try:
                return os.path.samefile(d, c)
            except OSError:
                return os.path.normcase(os.path.realpath(d)) == os.path.normcase(os.path.realpath(c))
        for p in out.values():
            self.assertTrue(any(same(os.path.dirname(p), c) for c in cands), (p, sorted(cands)))


if __name__ == "__main__":
    unittest.main()
