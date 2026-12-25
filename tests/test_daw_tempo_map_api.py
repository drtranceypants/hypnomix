"""Backend HTTP & Node JS unit tests for Desktop v2.3.0 D3-c (Arrange audio drop + empty-project tempo mapping)
and D3-d (Tempo Map backend + Arrange Tempo Map lane + Live Follow).

No sound, no network, isolated temp HOME / HYPNOMIX_HOME / HYPNOMIX_APP_HOME.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np
import soundfile as sf

from hypnomix.app import chat, chat_cards, daw_tempo_map as DTM
from tests import _jscheck, _timeouts

REPO = Path(__file__).resolve().parent.parent
DAW_JS = REPO / "hypnomix" / "app" / "daw" / "js"


def _synth_beats_wav(path: Path, bpm_fn, dur_s: float = 16.0, sr: int = 22050, bpb: int = 4, offset_s: float = 0.0):
    """Synthesize a crisp rhythmic click/drum pattern (kick on 1, snare on 2/4, hat on 8ths) with known BPM curve."""
    n = int(round(dur_s * sr))
    y = np.zeros(n, dtype=np.float32)

    def add_kick(t_s, amp=0.85):
        i0 = int(round(t_s * sr))
        L = int(0.11 * sr)
        if i0 < 0 or i0 >= n:
            return
        L = min(L, n - i0)
        tt = np.arange(L, dtype=np.float32) / sr
        f = 55.0 + 95.0 * np.exp(-tt * 32.0)
        ph = 2.0 * math.pi * np.cumsum(f) / sr
        y[i0:i0 + L] += amp * np.sin(ph) * np.exp(-tt * 22.0)

    def add_snare(t_s, amp=0.55):
        i0 = int(round(t_s * sr))
        L = int(0.08 * sr)
        if i0 < 0 or i0 >= n:
            return
        L = min(L, n - i0)
        tt = np.arange(L, dtype=np.float32) / sr
        rng = np.random.default_rng(1234 + i0)
        noise = rng.standard_normal(L).astype(np.float32)
        y[i0:i0 + L] += amp * (0.65 * noise + 0.35 * np.sin(2.0 * math.pi * 210.0 * tt)) * np.exp(-tt * 30.0)

    def add_hat(t_s, amp=0.22):
        i0 = int(round(t_s * sr))
        L = int(0.03 * sr)
        if i0 < 0 or i0 >= n:
            return
        L = min(L, n - i0)
        tt = np.arange(L, dtype=np.float32) / sr
        rng = np.random.default_rng(5678 + i0)
        noise = rng.standard_normal(L).astype(np.float32)
        y[i0:i0 + L] += amp * noise * np.exp(-tt * 75.0)

    t = offset_s
    beat_idx = 0
    while t < dur_s - 0.15:
        bpm = float(bpm_fn(t, beat_idx))
        step = 60.0 / bpm
        in_bar = beat_idx % bpb
        if in_bar == 0:
            add_kick(t, 0.90)
        elif bpb == 4 and in_bar in (1, 3):
            add_snare(t, 0.60)
        elif bpb == 4 and in_bar == 2:
            add_kick(t, 0.65)
        else:
            add_snare(t, 0.45)
        add_hat(t, 0.20)
        if t + 0.5 * step < dur_s - 0.1:
            add_hat(t + 0.5 * step, 0.14)
        t += step
        beat_idx += 1

    peak = float(np.max(np.abs(y))) + 1e-6
    y = 0.85 * y / peak
    sf.write(str(path), y, sr, subtype="PCM_16")
    return path


def _synth_pad_wav(path: Path, dur_s: float = 6.0, sr: int = 22050):
    t = np.arange(int(dur_s * sr), dtype=np.float32) / sr
    y = 0.2 * (np.sin(2.0 * math.pi * 220.0 * t) + 0.5 * np.sin(2.0 * math.pi * 330.0 * t))
    sf.write(str(path), y, sr, subtype="PCM_16")
    return path


def _run_node(case: unittest.TestCase, script: str):
    cmd = _jscheck.runner()
    if not cmd:
        case.skipTest(_jscheck.NO_RUNNER)
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "check.js"
        f.write_text(script, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + "\n" + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class TempoMapBackendAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_api_fuzz_and_auth_v170 import AppServer
        cls.srv = AppServer()
        cls.tmp = tempfile.TemporaryDirectory(prefix="hx-tempo-api-test-")
        cls.td = Path(cls.tmp.name)
        cls.steady_wav = _synth_beats_wav(cls.td / "steady_120.wav", lambda t, b: 120.0, dur_s=14.0, sr=44100)
        cls.human_wav = _synth_beats_wav(cls.td / "human_drift.wav", lambda t, b: 92.0 + 7.5 * math.sin(t * 0.35), dur_s=18.0, sr=22050)
        cls.pad_wav = _synth_pad_wav(cls.td / "ambient_pad.wav", dur_s=5.0, sr=22050)

    @classmethod
    def tearDownClass(cls):
        DTM.clear_cache()
        cls.srv.close()
        cls.tmp.cleanup()

    def _req(self, method: str, path: str, body=None, auth: bool = True):
        headers = {}
        if auth:
            headers["X-Hypnomix"] = self.srv.token
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        req = Request(self.srv.base + path, data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=30) as resp:
                raw = resp.read()
                ct = resp.headers.get("Content-Type", "")
                return resp.status, (json.loads(raw) if "json" in ct else raw)
        except HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except Exception:
                return e.code, raw

    def test_auth_required_and_audio_traversal_blocked(self):
        code, _ = self._req("GET", "/api/daw/tempo-map/live/state", auth=False)
        self.assertEqual(code, 403)
        code2, _ = self._req("POST", "/api/daw/tempo-map/analyze", {"path": str(self.steady_wav)}, auth=False)
        self.assertEqual(code2, 403)
        code3, _ = self._req("GET", "/api/daw/tempo-map/audio?f=/etc/passwd", auth=True)
        self.assertEqual(code3, 404)

    def test_first_file_steady_vs_human_and_multi_file_selection(self):
        code, steady = self._req("POST", "/api/daw/tempo-map/first-file", {"path": str(self.steady_wav)})
        self.assertEqual(code, 200)
        self.assertTrue(steady["steady"])
        self.assertEqual(steady["mode"], "steady")
        self.assertAlmostEqual(steady["bpm"], 120.0, delta=1.5)
        self.assertEqual(len(steady["engine_points"]), 1)
        self.assertEqual(steady["sample_rate"], 44100)

        code_h, human = self._req("POST", "/api/daw/tempo-map/first-file", {"path": str(self.human_wav)})
        self.assertEqual(code_h, 200)
        self.assertFalse(human["steady"])
        self.assertEqual(human["mode"], "follow")
        self.assertGreater(len(human["engine_points"]), 1)
        self.assertGreater(human["wander_pct"], 1.0)

        # Multiple files: rhythmic longer drum file must beat short ambient pad
        code_m, multi = self._req("POST", "/api/daw/tempo-map/first-file", {
            "paths": [str(self.pad_wav), str(self.human_wav)],
        })
        self.assertEqual(code_m, 200)
        self.assertEqual(multi["chosen_name"], "human_drift.wav")
        self.assertEqual(multi["file_count"], 2)

    def test_probe_non_destructive(self):
        code, pr = self._req("POST", "/api/daw/tempo-map/probe", {"path": str(self.steady_wav)})
        self.assertEqual(code, 200)
        self.assertEqual(pr["sample_rate"], 44100)
        self.assertGreater(pr["duration_s"], 13.0)
        self.assertAlmostEqual(pr["bpm"], 120.0, delta=2.0)

    def test_analyze_cached_subsecond_solve_and_all_fix_kinds(self):
        code, a = self._req("POST", "/api/daw/tempo-map/analyze", {"path": str(self.human_wav)})
        self.assertEqual(code, 200)
        key = a["key"]
        self.assertTrue(key)
        base_bpm = a["bpm"]
        self.assertGreater(len(a["bars"]), 3)

        # Drag bar line / pin "one"
        t_pin = a["bars"][1]["start"] + 0.04
        c1, s1 = self._req("POST", "/api/daw/tempo-map/solve", {"key": key, "fixes": [{"kind": "one", "t": t_pin}]})
        self.assertEqual(c1, 200)
        self.assertLess(s1["solve_ms"], 1500.0)
        self.assertTrue(any(abs(b["t"] - t_pin) < 0.05 and b["pinned"] for b in s1["beats"]))

        # Half / double scale
        c2, s_half = self._req("POST", "/api/daw/tempo-map/solve", {"key": key, "fixes": [{"kind": "scale", "factor": 0.5}]})
        self.assertEqual(c2, 200)
        self.assertLess(s_half["bpm"], base_bpm * 0.72)

        c3, s_dbl = self._req("POST", "/api/daw/tempo-map/solve", {"key": key, "fixes": [{"kind": "scale", "factor": 2.0}]})
        self.assertEqual(c3, 200)
        self.assertGreater(s_dbl["bpm"], base_bpm * 1.45)

        # Meter override (3/4)
        c4, s_m = self._req("POST", "/api/daw/tempo-map/solve", {"key": key, "fixes": [{"kind": "meter", "num": 3, "den": 4}]})
        self.assertEqual(c4, 200)
        self.assertEqual(s_m["meter"], [3, 4])

        # Free-time range
        c5, s_free = self._req("POST", "/api/daw/tempo-map/solve", {"key": key, "fixes": [{"kind": "free", "start": 4.0, "end": 7.0}]})
        self.assertEqual(c5, 200)
        self.assertTrue(any(f["start"] <= 4.1 and f["end"] >= 6.9 for f in s_free["free"]))

        # Tap tempo over section
        taps = [2.0, 2.5, 3.0, 3.5, 4.0]
        c6, s_tap = self._req("POST", "/api/daw/tempo-map/solve", {"key": key, "fixes": [{"kind": "taps", "times": taps, "first_is_one": True}]})
        self.assertEqual(c6, 200)
        self.assertGreater(len(s_tap["beats"]), 4)

    def test_click_preview_renders_audio_and_posts_chat_ab_card(self):
        code, a = self._req("POST", "/api/daw/tempo-map/analyze", {"path": str(self.human_wav)})
        self.assertEqual(code, 200)
        c_pv, pv = self._req("POST", "/api/daw/tempo-map/click-preview", {"key": a["key"], "post_card": True})
        self.assertEqual(c_pv, 200)
        self.assertTrue(pv["click_url"].startswith("/api/daw/tempo-map/audio?f="))
        self.assertTrue(pv["dry_url"].startswith("/api/daw/tempo-map/audio?f="))
        self.assertIsNotNone(pv["card_id"])

        # Verify card exists in the live server's chat state via HTTP
        c_st, st = self._req("GET", "/api/chat/state?since=0")
        self.assertEqual(c_st, 200)
        items = st.get("items") or []
        card = next((it for it in items if it.get("id") == pv["card_id"]), None)
        self.assertIsNotNone(card)
        self.assertEqual(card["card"], "ab")
        self.assertEqual(card["title"], "Does the click sit right?")
        self.assertEqual(card["data"]["b"]["url"], pv["click_url"])

        # Stream back click WAV bytes
        c_wav, raw = self._req("GET", pv["click_url"])
        self.assertEqual(c_wav, 200)
        self.assertTrue(isinstance(raw, bytes) and raw[:4] == b"RIFF")

    def test_live_follow_tight_relaxed_lock_and_record_map(self):
        c0, st0 = self._req("POST", "/api/daw/tempo-map/live/start", {"feel": "tight", "sr": 22050, "recording": True})
        self.assertEqual(c0, 200)
        self.assertTrue(st0["active"])
        self.assertEqual(st0["feel"], "tight")

        c1, st1 = self._req("POST", "/api/daw/tempo-map/live/feed", {"path": str(self.steady_wav)})
        self.assertEqual(c1, 200)
        self.assertGreater(st1["beats_count"], 5)
        self.assertGreater(st1["recorded_count"], 5)
        self.assertAlmostEqual(st1["state"]["bpm"], 120.0, delta=6.0)

        # Switch feel to relaxed and lock/freeze tempo
        c2, st2 = self._req("POST", "/api/daw/tempo-map/live/config", {"feel": "relaxed", "frozen": True})
        self.assertEqual(c2, 200)
        self.assertEqual(st2["feel"], "relaxed")
        self.assertTrue(st2["frozen"])
        frozen_bpm = st2["state"]["bpm"]

        # Feeding audio while frozen keeps BPM strictly unchanged
        c3, st3 = self._req("POST", "/api/daw/tempo-map/live/feed", {"path": str(self.human_wav)})
        self.assertEqual(c3, 200)
        self.assertAlmostEqual(st3["state"]["bpm"], frozen_bpm, delta=1e-4)

        # Stop recording & get recorded tempo map
        c4, st4 = self._req("POST", "/api/daw/tempo-map/live/record", {"action": "stop"})
        self.assertEqual(c4, 200)
        rmap = st4.get("recorded_map")
        self.assertIsNotNone(rmap)
        self.assertGreater(len(rmap["engine_points"]), 0)
        self.assertGreater(len(rmap["bars"]), 0)

        c5, st5 = self._req("POST", "/api/daw/tempo-map/live/stop", {})
        self.assertEqual(c5, 200)
        self.assertFalse(st5["active"])


class PreviewFiles(unittest.TestCase):
    """HTTP Range on the click previews, and what an earlier run left in the temp folder."""

    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="hx-tempo-previews-")
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name).resolve()
        p = mock.patch.object(tempfile, "tempdir", str(self.tmp))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(DTM, "_PREVIEW_DIRS", [])
        p.start()
        self.addCleanup(p.stop)

    def _folder(self, name, *files, age=0.0):
        d = self.tmp / name
        d.mkdir()
        for f in files:
            (d / f).write_bytes(bytes(range(100)))
        os.utime(d, (time.time() - age,) * 2)
        return d

    def test_range_whole_part_nothing_and_unknown(self):
        f = str(self._folder(DTM._PREVIEW_PREFIX + "a", "click.wav") / "click.wav")
        whole = bytes(range(100))
        for header, status, body, cr in (
                (None, 200, whole, None), ("bytes=0-9", 206, whole[:10], "bytes 0-9/100"),
                ("bytes=90-", 206, whole[90:], "bytes 90-99/100"), ("bytes=-5", 206, whole[95:], "bytes 95-99/100"),
                ("bytes=-500", 206, whole, "bytes 0-99/100"), ("bytes=50-9999", 206, whole[50:], "bytes 50-99/100"),
                ("bytes=100-", 416, b"", "bytes */100"), ("bytes=-0", 416, b"", "bytes */100"),
                # not one well-formed byte range: ignored, the whole file is right (RFC 9110, 14.2)
                ("bytes=9-3", 200, whole, None), ("bytes=0-1,5-6", 200, whole, None), ("items=0-1", 200, whole, None),
                ("bytes=-", 200, whole, None), ("nonsense", 200, whole, None)):
            with self.subTest(header):
                st, got, ctype, hd = DTM.preview_audio_response(f, header)
                self.assertEqual((st, got, ctype, hd.get("Content-Range")), (status, body, "audio/wav", cr))
                self.assertEqual(hd["Accept-Ranges"], "bytes")
        for bad in (None, "", "/etc/passwd", f.replace("click.wav", "other.wav")):
            st, got, _ct, hd = DTM.preview_audio_response(bad, "bytes=0-1")
            self.assertEqual((st, hd), (404, {}))
            self.assertIn("error", got)

    def test_only_old_preview_folders_of_our_own_are_swept(self):
        day = 2 * 24 * 3600
        pre = DTM._PREVIEW_PREFIX
        old = self._folder(pre + "old", "click.wav", "dry.wav", age=day)
        empty = self._folder(pre + "empty", age=day)
        kept = [self._folder(pre + "new", "click.wav"), self._folder(pre + "notes", "click.wav", "mine.txt", age=day),
                self._folder("somebody-else", "click.wav", age=day), self._folder(pre + "ours", "click.wav", age=day)]
        DTM._PREVIEW_DIRS.append(kept[-1])
        elsewhere = self._folder("target", "click.wav", age=day)
        link = self.tmp / (pre + "link")
        link.symlink_to(elsewhere)
        with mock.patch.object(DTM, "_SWEPT", False):
            DTM.handle("GET", "/api/daw/tempo-map/live/state", {})     # the first request of a run clears them
            self.assertFalse(old.exists() or empty.exists())
            self.assertTrue(all(d.exists() for d in kept + [elsewhere, link]))
            later = self._folder(pre + "later", age=day)
            DTM.handle("GET", "/api/daw/tempo-map/live/state", {})     # only the first one
            self.assertTrue(later.exists())
        DTM._prune_preview_dirs()                                      # and whenever a preview is made
        self.assertFalse(later.exists())


class LiveFollowerRequests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(DTM.handle_live_stop, {})
        t = tempfile.TemporaryDirectory(prefix="hx-tempo-live-")
        self.addCleanup(t.cleanup)
        self.wav = Path(t.name) / "beats.wav"
        _synth_beats_wav(self.wav, lambda t, b: 120.0, dur_s=6.0, sr=22050)

    def test_start_refuses_values_that_make_no_sense(self):
        DTM.handle_live_start({"sr": 22050})
        follower = DTM._LIVE["follower"]
        for bad in ({"sr": 0}, {"sr": -44100}, {"sr": 7999}, {"sr": 10 ** 12}, {"sr": "abc"}, {"sr": math.nan}, {"sr": True},
                    {"sr": [44100]}, {"min_bpm": 0}, {"min_bpm": -5}, {"max_bpm": 1e9}, {"max_bpm": math.inf},
                    {"min_bpm": "x"}, {"min_bpm": 180, "max_bpm": 90}, {"min_bpm": 120, "max_bpm": 120}):
            with self.subTest(bad), self.assertRaises(ValueError):
                DTM.handle_live_start(bad)
        self.assertIs(DTM._LIVE["follower"], follower)                 # a refused start leaves the running one alone
        for good in ({}, {"sr": 8000}, {"sr": 192000}, {"min_bpm": 20, "max_bpm": 400}, {"sr": "48000", "min_bpm": None}):
            with self.subTest(good):
                self.assertTrue(DTM.handle_live_start(good)["active"])
        DTM.handle_live_stop({})
        with self.assertRaises(ValueError):
            DTM.handle_live_feed({"samples": [0.0] * 64, "sr": 1})     # a feed that starts the follower checks it too
        self.assertFalse(DTM._LIVE["active"])

    def test_the_live_state_answers_while_a_file_is_read_and_fed(self):
        DTM.handle_live_start({"sr": 22050, "recording": True})
        reading, fed, go_on = threading.Event(), threading.Event(), threading.Event()
        real_read, real_block, blocks = DTM.sf.read, DTM._feed_block, []

        def slow_read(*a, **k):
            reading.set()
            self.assertTrue(go_on.wait(30))
            return real_read(*a, **k)

        def block(f, b):
            blocks.append(len(b))
            if len(blocks) == 20:
                go_on.clear()
                fed.set()
                self.assertTrue(go_on.wait(30))
            return real_block(f, b)

        out = {}
        with mock.patch.object(DTM.sf, "read", slow_read), mock.patch.object(DTM, "_feed_block", block):
            t = threading.Thread(target=lambda: out.update(DTM.handle_live_feed({"path": str(self.wav)})), daemon=True)
            t.start()
            try:
                self.assertTrue(reading.wait(30))
                self.assertTrue(DTM._LIVE_LOCK.acquire(timeout=5), "the lock is held while the file is read")
                DTM._LIVE_LOCK.release()
                go_on.set()
                self.assertTrue(fed.wait(30))
                self.assertTrue(DTM._LIVE_LOCK.acquire(timeout=5), "the lock is held between two blocks")
                DTM._LIVE_LOCK.release()
                self.assertFalse(DTM.handle_live_stop({})["active"])    # Stop works in the middle of a file
            finally:
                go_on.set()
                t.join(30)
        self.assertFalse(t.is_alive())
        self.assertFalse(out["active"])
        self.assertEqual(len(blocks), 20)                              # and the rest of the file is not fed

    def test_a_whole_file_still_gives_the_same_follower_as_before(self):
        DTM.handle_live_start({"sr": 22050, "recording": True})
        got = DTM.handle_live_feed({"path": str(self.wav)})
        y, sr = DTM.sf.read(str(self.wav), always_2d=True, dtype="float32")
        f = DTM.TF.CausalFollower(sr=sr, min_bpm=60.0, max_bpm=185.0, feel="tight")
        mono = y.mean(axis=1)
        for a in range(0, len(mono), 512):
            f.process(mono[a:a + 512])
        self.assertEqual(got["beats_count"], len(f.beats))
        self.assertEqual(DTM._LIVE["recorded_beats"], [round(float(t), 4) for t in f.beats])
        self.assertEqual(DTM._LIVE["recorded_curve"], [[round(float(t), 4), round(float(b), 3)] for t, b in f.tempo_curve])


class ArrangeDropAndTempoMapNodeLogic(unittest.TestCase):
    """Node-based unit tests verifying D3-c and D3-d frontend state logic deterministically."""

    def _read_js(self, name: str) -> str:
        return (DAW_JS / name).read_text(encoding="utf-8")

    def test_d3c_empty_vs_existing_tempo_rules_end_to_end_below_midi_and_undo(self):
        script = r"""
var window = globalThis;
var document = {
  createElement: function (tag) {
    return {
      tagName: tag.toUpperCase(), nodeType: 1, style: {}, dataset: {}, classList: { _s: new Set(), add: function(c){this._s.add(c)}, remove: function(c){this._s.delete(c)}, toggle: function(c,f){ if(f) this._s.add(c); else this._s.delete(c); } },
      children: [], childNodes: [], attrs: {},
      setAttribute: function(k,v){ this.attrs[k]=String(v); }, getAttribute: function(k){ return this.attrs[k] || null; },
      addEventListener: function(){}, append: function(){ for(var i=0;i<arguments.length;i++){ if(arguments[i]) this.childNodes.push(arguments[i]); } },
    };
  },
  createTextNode: function (s) { return { nodeType: 3, textContent: String(s) }; },
};
var localStorage = { getItem: function(){ return null; }, setItem: function(){}, removeItem: function(){} };
var _toasts = [];
var _mcpCalls = [];
var _apiCalls = [];
var _engineUndo = [];
var _trackSeq = 10;
var _clipSeq = 100;

window.HX = {
  S: {
    session: {
      name: 'Empty', dir: '/tmp/sess', tempo: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 64,
      tracks: [], returns: [], master: { id: 'm', name: 'Master', isMaster: true, clips: [] },
    },
    ui: { view: 'arrange', zoom: 24, scrollX: 0, trackId: null, clipId: null },
    history: [], future: [],
  },
  $: function () { return null; },
  h: function (sel, attrs) { var el = document.createElement('div'); return el; },
  on: function () {},
  emit: function () {},
  log: function () {},
  editBlocked: function () { return null; },
  toast: function (msg, ms, opts) { _toasts.push({ msg: msg, ms: ms, actions: (opts && (opts.actions || (opts.action ? [opts.action] : []))) || [] }); },
  allTracks: function () { return HX.S.session.tracks; },
  track: function (id) { return HX.S.session.tracks.find(function (t) { return t.id === id; }) || null; },
  findClip: function (id) {
    for (var i = 0; i < HX.S.session.tracks.length; i++) {
      var tr = HX.S.session.tracks[i];
      var c = (tr.clips || []).find(function (x) { return x.id === id; });
      if (c) return { track: tr, clip: c };
    }
    return null;
  },
  secToBeats: function (s) { return s * (HX.S.session.tempo || 120) / 60; },
  beatsToSec: function (b) { return b * 60 / (HX.S.session.tempo || 120); },
  grid: {
    map: null,
    set: function (m) { this.map = m; },
  },
  tempo: {
    applyLocalBpm: function (b) { HX.S.session.tempo = b; },
  },
  warpctl: {
    calls: [],
    setSegBpm: function (t, c, bpm) { this.calls.push({ tid: t.id, cid: c.id, bpm: bpm }); c.followTempo = true; c.warped = true; c.clipBpm = bpm; return Promise.resolve(true); },
  },
  loadFromEngine: function () { return Promise.resolve(); },
  preserveHistoryWindow: function () {},
  mcp: {
    connected: true,
    tools: ['session_import_audio', 'track_reorder', 'track_remove', 'tempo_set_points', 'tempo_set_meter', 'session_undo', 'session_redo'],
    has: function (n) { return this.tools.includes(n); },
    call: function (name, args) {
      _mcpCalls.push({ name: name, args: JSON.parse(JSON.stringify(args || {})) });
      if (name === 'session_import_audio') {
        var sr = HX.S.session.sampleRate || 48000;
        var pos = args.position_samples || 0;
        var imp = [];
        (args.paths || []).forEach(function (p) {
          var cname = p.split('/').pop().replace(/\.[^.]+$/, '');
          var durS = p.includes('long') ? 8 : 4;
          var lenSamples = durS * sr;
          var targetTrack;
          if (args.mode === 'to_track') {
            targetTrack = HX.track(args.track_id);
          } else {
            targetTrack = { id: 'tr-' + (++_trackSeq), name: cname, kind: 'audio', real: true, clips: [] };
            HX.S.session.tracks.push(targetTrack);
          }
          var cid = 'cl-' + (++_clipSeq);
          targetTrack.clips.push({ id: cid, name: cname, source: p.split('/').pop(), kind: 'audio', real: true, start: (pos / sr) * (HX.S.session.tempo / 60), len: durS * (HX.S.session.tempo / 60), lenS: lenSamples, warped: false, followTempo: false });
          imp.push({ regionId: cid, path: p, lengthSamples: lenSamples, positionSamples: pos });
        });
        _engineUndo.push('insert file');
        return Promise.resolve({ imported: imp, failed: [] });
      }
      if (name === 'track_reorder') {
        var byId = {};
        HX.S.session.tracks.forEach(function (t) { byId[t.id] = t; });
        HX.S.session.tracks = (args.order || []).map(function (id) { return byId[id]; }).filter(Boolean);
        return Promise.resolve({ ok: true });
      }
      if (name === 'track_remove') {
        HX.S.session.tracks = HX.S.session.tracks.filter(function (t) { return t.id !== args.track_id; });
        return Promise.resolve({ ok: true });
      }
      if (name === 'tempo_set_points' || name === 'tempo_set_meter') _engineUndo.push(name === 'tempo_set_points' ? 'set tempo map' : 'set meter');
      if (name === 'session_undo') {
        // The engine's own undo list: one named step at a time. Taking an import back removes its clip and leaves the track.
        var before = _engineUndo.length, step = _engineUndo.pop() || '';
        for (var i = HX.S.session.tracks.length - 1; step === 'insert file' && i >= 0; i--) {
          if (HX.S.session.tracks[i].clips.length) { HX.S.session.tracks[i].clips.pop(); break; }
        }
        return Promise.resolve({ undoDepthBefore: before, undoDepthAfter: _engineUndo.length, nextRedo: step });
      }
      return Promise.resolve({ ok: true });
    },
  },
  api: {
    post: function (url, body) {
      _apiCalls.push({ url: url, body: body });
      if (url === '/api/daw/tempo-map/first-file') {
        return Promise.resolve({
          chosen_name: 'human_take.wav', chosen_path: body.paths[0], bpm: 92.4, steady: false, mode: 'follow',
          sample_rate: 44100, meter: [4, 4], bar1_s: 0.0,
          engine_points: [{ bar: 1, beat: 1, bpm: 91.5 }, { bar: 2, beat: 1, bpm: 93.2 }],
          engine_meters: [{ bar: 1, divisions_per_bar: 4, note_value: 4 }],
          map: { bpm: 92.4, steady: false, bars: [{ index: 1, start: 0, end: 2.6, bpm: 91.5, num: 4, den: 4, sure: 0.9, kind: 'bar' }], beats: [] },
        });
      }
      if (url === '/api/daw/tempo-map/probe') {
        return Promise.resolve({ path: body.path, name: body.path.split('/').pop(), sample_rate: 44100, duration_s: 4.0, bpm: 128.0, steady: true });
      }
      return Promise.resolve({});
    },
  },
};
""" + self._read_js("regions.js") + "\n" + self._read_js("chat_cards.js") + "\n" + self._read_js("chat_suggest.js") + "\n" + self._read_js("tempo_map_lane.js") + r"""
(async function () {
  var res = {};
  // 1. Empty checks
  res.empty0Tracks = HX.isProjectEmptyForTempoDrop();
  HX.S.session.tracks.push({ id: 'empty-midi', name: 'Synth', kind: 'midi', real: true, clips: [] });
  res.emptyWithEmptyTrack = HX.isProjectEmptyForTempoDrop();
  HX.S.session._userSetTempo = true;
  res.emptyWithTypedTempo = HX.isProjectEmptyForTempoDrop();
  HX.S.session._userSetTempo = false;

  // 2. First drop into empty set (with an empty MIDI track present) -> sets human follow tempo map, never stretches!
  await HX.importAudio(['/tmp/human_take.wav'], { beat: 0, insertBelowTrackId: 'empty-midi', forceNewTracks: true });
  res.afterEmptyDropTempo = HX.S.session.tempo;
  res.afterEmptyDropTracks = HX.S.session.tracks.map(function (t) { return t.id; });
  var firstClip = HX.S.session.tracks[1].clips[0];
  res.firstClipWarped = !!(firstClip.warped || firstClip.followTempo);
  res.emptyDropToast = _toasts[_toasts.length - 1].msg;
  res.emptyDropToastActions = _toasts[_toasts.length - 1].actions.map(function (a) { return a.label; });

  // 3. Undo removes created track AND restores old 120 BPM tempo!
  var entry = HX.S.history[HX.S.history.length - 1];
  await HX.engineUndo(entry, 'undo');
  res.afterUndoTrackIds = HX.S.session.tracks.map(function (t) { return t.id; });
  res.afterUndoTempo = HX.S.session.tempo;

  // 4. Existing project with user-typed tempo (even with 0 clips): NEVER overwrite tempo!
  HX.S.session.tempo = 92;
  HX.S.session._userSetTempo = true;
  _toasts.length = 0;
  await HX.importAudio(['/tmp/loop_128.wav'], { beat: 0 });
  res.typedTempoPreserved = HX.S.session.tempo;
  res.existingMismatchToast = _toasts[_toasts.length - 1].msg;
  res.existingMismatchActions = _toasts[_toasts.length - 1].actions.map(function (a) { return a.label; });
  var loopClip = HX.S.session.tracks[1].clips[0];
  res.existingClipWarped = !!(loopClip.warped || loopClip.followTempo);

  // Explicit opt-in "Match song tempo" action works when clicked
  await _toasts[_toasts.length - 1].actions[0].onClick();
  res.afterOptInMatchWarped = !!loopClip.followTempo;

  // 5. Several files dropped onto one audio track -> placed end to end in name order (never stacked!)
  var audioTrack = HX.S.session.tracks[1];
  _mcpCalls.length = 0;
  await HX.importAudio(['/tmp/02_verse.wav', '/tmp/01_intro.wav'], { trackId: audioTrack.id, beat: 8 });
  var impCalls = _mcpCalls.filter(function (c) { return c.name === 'session_import_audio'; });
  res.endToEndNames = impCalls.map(function (c) { return c.args.paths[0].split('/').pop(); });
  res.endToEndPositions = impCalls.map(function (c) { return c.args.position_samples; });

  // 6. Drop below MIDI track places new audio track directly below MIDI (index 1, not at end!)
  await HX.importAudio(['/tmp/below_midi.wav'], { beat: 0, insertBelowTrackId: 'empty-midi', forceNewTracks: true });
  res.belowMidiTrackOrder = HX.S.session.tracks.map(function (t) { return t.name; });

  // 7. Chat card drag payload on file, ab, slices
  var fc = HX.chatCards.render({ id: 'c1', card: 'file', title: 'Vocal.wav', state: 'open', data: { name: 'Vocal.wav', path: '/tmp/Vocal.wav', seconds: 12.5 } }, {});
  var ac = HX.chatCards.render({ id: 'c2', card: 'ab', title: 'Click', state: 'open', data: { a: { label: 'A', url: '/a.wav' }, b: { label: 'B', url: '/b.wav', path: '/tmp/b.wav' }, seconds: 8 } }, {});
  res.fileCardDraggable = fc.getAttribute('draggable') === 'true';
  res.abCardDraggable = ac.getAttribute('draggable') === 'true';

  // 8. Arrange suggestion chip for human tempo mapping
  var chips = HX.chatSuggest.get('arrange');
  res.tempoChip = chips.find(function (c) { return c.id === 'arr_tempo_map'; }) || null;
  res.midiRefusal = HX.midiRefusal('/tmp/notes.mid');

  console.log(JSON.stringify(res));
})().catch(function (e) { console.error(e.stack || e); process.exit(1); });
"""
        out = _run_node(self, script)
        self.assertTrue(out["empty0Tracks"])
        self.assertTrue(out["emptyWithEmptyTrack"])
        self.assertFalse(out["emptyWithTypedTempo"])
        self.assertAlmostEqual(out["afterEmptyDropTempo"], 91.5, delta=0.5)
        self.assertFalse(out["firstClipWarped"])
        self.assertIn("Tempo set from human_take.wav", out["emptyDropToast"])
        self.assertIn("follows the playing", out["emptyDropToast"])
        self.assertEqual(out["emptyDropToastActions"], ["Undo", "Keep a fixed tempo"])
        # Undo removed created track and restored 120 BPM
        self.assertEqual(out["afterUndoTrackIds"], ["empty-midi"])
        self.assertEqual(out["afterUndoTempo"], 120)
        # User-typed tempo preserved + mismatch opt-in toast
        self.assertEqual(out["typedTempoPreserved"], 92)
        self.assertFalse(out["existingClipWarped"])
        self.assertIn("This file is ~128 BPM; the song is 92", out["existingMismatchToast"])
        self.assertEqual(out["existingMismatchActions"], ["Match song tempo"])
        self.assertTrue(out["afterOptInMatchWarped"])
        # End-to-end sorted by name, strictly advancing sample positions
        self.assertEqual(out["endToEndNames"], ["01_intro.wav", "02_verse.wav"])
        self.assertLess(out["endToEndPositions"][0], out["endToEndPositions"][1])
        # Below MIDI track placed directly after Synth (index 1), not at the end (index 2)
        self.assertEqual(out["belowMidiTrackOrder"][0], "Synth")
        self.assertEqual(out["belowMidiTrackOrder"][1], "below_midi")
        # Chat card drag + Arrange chip + MIDI refusal
        self.assertTrue(out["fileCardDraggable"])
        self.assertTrue(out["abCardDraggable"])
        self.assertIsNotNone(out["tempoChip"])
        self.assertEqual(out["tempoChip"]["label"], "Map the tempo of this song (played without a click)")
        self.assertIn("MIDI", out["midiRefusal"])


if __name__ == "__main__":
    unittest.main()
