"""Tests for Desktop v2.3.0 D3-e: Make a sampler instrument from slices (HypnoSampler).

Covers:
- Clip slicing in transients, notes, and beats modes + AI mode suggestion
- Whole-track multi-clip stitching and non-destructive slicing
- Human-first separated-stem guard (Demucs/separated stems refused unless explicitly overridden)
- Chat `slices` card emission, Fewer/More/Mode adjustments, clickable slice WAV audition endpoint,
  and approval-gated HypnoSampler build (never silently modifies open session)
- Large-zone (48-zone and 64-zone) HypnoSampler save & reload persistence across JSON state,
  14-field pipe `urn:hypnomix:sampler:zones`, native `kit.json`, LV2 XML, and JS `sampler_ui.js`
- Read-only MCP `slice_sampler_plan` tool
- Real-Chrome Playwright (`channel="chrome"`, headless) verification at 1440 / 960 / 200% zoom
  with 0 horizontal overflow, suggestion chip activation, 64-slice bank paging, audition & build.

No sound played aloud; temporary HOME / HYPNOMIX_HOME / HYPNOMIX_APP_HOME.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import numpy as np

from hypnomix.app import chat as CH, chat_cards as K, chat_queue as Q, daw as DW, daw_slice_sampler as SL
from hypnomix.create import audio as CA
from tests import _browserjob, _isolate, _jscheck, _timeouts
from tests.test_daw_assistant import FakeEngine

REPO = Path(__file__).resolve().parent.parent
DAW_JS = REPO / "hypnomix" / "app" / "daw" / "js"


def _make_drum_wav(path: Path, sr: int = 44100, hits: int = 8, spacing_s: float = 0.5) -> Path:
    """Synthesize a clean percussive loop with sharp transient hits."""
    total = int(round((hits * spacing_s + 0.25) * sr))
    y = np.zeros((total, 2), dtype=np.float32)
    rng = np.random.default_rng(42)
    for i in range(hits):
        start = int(round(i * spacing_s * sr))
        dur = min(int(0.18 * sr), total - start)
        t = np.arange(dur, dtype=np.float32) / float(sr)
        if i % 2 == 0:
            # Kick-like pitch drop
            freq = 130.0 * np.exp(-t * 28.0) + 48.0
            phase = 2.0 * np.pi * np.cumsum(freq) / float(sr)
            hit = 0.72 * np.sin(phase) * np.exp(-t * 18.0)
        else:
            # Snare-like burst
            noise = rng.standard_normal(dur).astype(np.float32)
            hit = (0.45 * noise + 0.35 * np.sin(2.0 * np.pi * 190.0 * t)) * np.exp(-t * 24.0)
        y[start : start + dur, 0] += hit
        y[start : start + dur, 1] += hit * 0.96
    y = CA.peak_guard(y, ceiling_db=-1.5, sr=sr).astype(np.float32)
    CA.save(path, y, sr, bits=16, overwrite=True)
    return path


def _make_melody_wav(path: Path, sr: int = 44100, freqs: tuple[float, ...] = (261.63, 329.63, 392.0, 440.0, 523.25, 392.0), note_s: float = 0.45) -> Path:
    """Synthesize a clean monophonic melodic phrase with distinct pitched notes."""
    parts = []
    for f in freqs:
        n = int(round(note_s * sr))
        t = np.arange(n, dtype=np.float32) / float(sr)
        env = np.minimum(1.0, t / 0.015) * np.exp(-t * 1.4)
        tone = (0.55 * np.sin(2.0 * np.pi * f * t) + 0.18 * np.sin(4.0 * np.pi * f * t)) * env
        parts.append(np.stack([tone, tone], axis=1))
    y = np.concatenate(parts, axis=0).astype(np.float32)
    y = CA.peak_guard(y, ceiling_db=-1.5, sr=sr).astype(np.float32)
    CA.save(path, y, sr, bits=16, overwrite=True)
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _wait(fn, timeout: float = 8.0):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.01)
    return fn()


class SliceSamplerCoreTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.e = FakeEngine()
        base_tools = list(self.e.tools())
        base_tools.append({
            "name": "tracks_add",
            "title": "Tracks Add",
            "description": "Add tracks",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "type": {"type": "string"},
                    "count": {"type": "integer"},
                    "name": {"type": "string"},
                },
            },
        })
        self.e.listed = base_tools
        self.patches = [
            mock.patch.object(DW, "ENGINE", self.e),
            mock.patch.object(CH, "CONF", self.root / "ai.json"),
            mock.patch.dict(os.environ, {
                "HYPNOMIX_APP_HOME": str(self.root / "app"),
                "HYPNOMIX_HOME": str(self.root / "home"),
            }),
        ]
        for p in self.patches:
            p.start()
        _isolate.fresh_chat()
        SL._PREVIEWS.clear()
        SL._BUILT_STATES.clear()
        SL._CARD_HOOK_REGISTERED = False

    def tearDown(self):
        CH.CHAT["queue"] = []
        CH.stop()
        Q.wait_idle(5)
        _isolate.fresh_chat()
        SL._PREVIEWS.clear()
        SL._BUILT_STATES.clear()
        for p in self.patches:
            p.stop()
        self.td.cleanup()

    def test_clip_slicing_transients_notes_beats_and_ai_suggestion(self):
        drums_wav = _make_drum_wav(self.root / "live_drums.wav", hits=8, spacing_s=0.5)
        melody_wav = _make_melody_wav(self.root / "rhodes_phrase.wav")

        # 1. Drums -> AI suggests transients; transients mode catches hits cleanly
        st_d, sr_d, _ = SL.load_source_audio(path=drums_wav)
        sug_d = SL.suggest_slice_mode(st_d, sr_d, bpm=120.0)
        self.assertEqual(sug_d["mode"], "transients")
        self.assertTrue(sug_d["reason"])

        an_t = SL.compute_slice_points(st_d, sr_d, mode="transients", bpm=120.0, max_slices=16)
        self.assertEqual(an_t["mode"], "transients")
        self.assertGreaterEqual(len(an_t["slices"]), 4)
        self.assertEqual(an_t["cuts"], sorted(an_t["cuts"]))
        self.assertEqual(len(an_t["peaks"]), SL.DEFAULT_PEAKS_BINS)

        # 2. Melody -> AI suggests notes; notes mode finds pitch changes cleanly
        st_m, sr_m, _ = SL.load_source_audio(path=melody_wav)
        sug_m = SL.suggest_slice_mode(st_m, sr_m, bpm=120.0)
        self.assertEqual(sug_m["mode"], "notes")

        an_n = SL.compute_slice_points(st_m, sr_m, mode="notes", bpm=120.0, max_slices=16)
        self.assertEqual(an_n["mode"], "notes")
        self.assertGreaterEqual(len(an_n["slices"]), 4)

        # 3. Beats mode -> evenly spaced musical chops
        an_b = SL.compute_slice_points(st_d, sr_d, mode="beats", bpm=120.0, target_count=8)
        self.assertEqual(an_b["mode"], "beats")
        self.assertEqual(len(an_b["slices"]), 8)
        self.assertAlmostEqual(an_b["cuts"][0], 0.0, places=3)

    def test_whole_track_multi_clip_slicing_is_non_destructive(self):
        c1 = _make_drum_wav(self.root / "verse_drums.wav", hits=4, spacing_s=0.5)
        c2 = _make_drum_wav(self.root / "chorus_drums.wav", hits=4, spacing_s=0.5)
        h1_before, h2_before = _sha256(c1), _sha256(c2)

        res = SL.create_preview_session(
            clips=[
                {"path": str(c1), "start_sec": 0.0, "gain_db": 0.0},
                {"path": str(c2), "start_sec": 2.25, "gain_db": -1.5},
            ],
            mode="beats",
            bpm=120.0,
            target_count=12,
            track_name="Acoustic Kit",
            emit_card=True,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["card_data"]["scope"], "track")
        self.assertEqual(res["card_data"]["name"], "Acoustic Kit")
        self.assertEqual(len(res["slices"]), 12)
        self.assertGreater(res["card_data"]["seconds"], 4.0)

        # Original clip files are completely untouched
        self.assertEqual(_sha256(c1), h1_before)
        self.assertEqual(_sha256(c2), h2_before)

    def test_where_the_audio_begins_in_the_song_is_kept_in_the_card_and_after_adjusting(self):
        wav = _make_drum_wav(self.root / "at_loop.wav", hits=8, spacing_s=0.5)
        make = lambda **more: SL.create_preview_session(path=wav, mode="beats", bpm=120.0, target_count=8, emit_card=True, **more)

        res = make(at_sec=50.0)
        self.assertEqual(res["card_data"]["at_sec"], 50.0)
        self.assertEqual(K.get(res["card_id"])["data"]["at_sec"], 50.0)          # the card the page shows says it
        adj = SL.adjust_preview_session(res["preview_id"], target_count=12)
        self.assertEqual(adj["card_data"]["at_sec"], 50.0)                        # More / Fewer / another mode keep it
        adj = SL.adjust_preview_session(res["preview_id"], mode="transients", layout="keys", base_note=48)
        self.assertEqual(adj["card_data"]["at_sec"], 50.0)

        self.assertIsNone(make()["card_data"]["at_sec"])                           # not given: none (the notes start at 0)
        self.assertEqual(make(at_sec=0)["card_data"]["at_sec"], 0.0)
        self.assertEqual(make(at_sec=12.3456789)["card_data"]["at_sec"], 12.345679)
        for odd, want in ((float("nan"), None), (float("inf"), None), (float("-inf"), None), (-5.0, 0.0), (-0.0, 0.0)):
            with self.subTest(at_sec=odd):
                odd_res = make(at_sec=odd)
                self.assertEqual(odd_res["card_data"]["at_sec"], want)
                self.assertEqual(SL.adjust_preview_session(odd_res["preview_id"], target_count=6)["card_data"]["at_sec"], want)

        code, prev = SL.handle_post("/api/daw/slice-sampler/preview", {
            "path": str(wav), "mode": "beats", "bpm": 120.0, "target_count": 8, "at_sec": 50.0, "emit_card": True})
        self.assertEqual(code, 200)
        self.assertEqual(prev["card_data"]["at_sec"], 50.0)
        code, prev = SL.handle_post("/api/daw/slice-sampler/preview", {"path": str(wav), "mode": "beats", "bpm": 120.0, "emit_card": False})
        self.assertEqual((code, prev["card_data"]["at_sec"]), (200, None))
        code, prev = SL.handle_post("/api/daw/slice-sampler/preview", {"path": str(wav), "mode": "beats", "at_sec": -3, "emit_card": False})
        self.assertEqual((code, prev["card_data"]["at_sec"]), (200, 0.0))
        code, prev = SL.handle_post("/api/daw/slice-sampler/preview", {"path": str(wav), "mode": "beats", "at_sec": "nan", "emit_card": False})
        self.assertEqual((code, prev["card_data"]["at_sec"]), (200, None))
        code, err = SL.handle_post("/api/daw/slice-sampler/preview", {"path": str(wav), "mode": "beats", "at_sec": "soon", "emit_card": False})
        self.assertEqual(code, 400)
        self.assertIn("error", err)

    def test_human_first_separated_stem_guard_blocks_demucs_unless_overridden(self):
        demucs_dir = self.root / "htdemucs" / "song_a"
        demucs_dir.mkdir(parents=True)
        stem_wav = _make_drum_wav(demucs_dir / "drums.wav", hits=4, spacing_s=0.5)

        # 1. Path inside htdemucs/ is rejected by default
        with self.assertRaises(ValueError) as ctx:
            SL.create_preview_session(path=stem_wav, emit_card=False)
        self.assertIn("Human-first guard", str(ctx.exception))

        # 2. Metadata flag on an ordinary filename is also rejected
        clean_wav = _make_drum_wav(self.root / "guitar_take.wav", hits=4, spacing_s=0.5)
        with self.assertRaises(ValueError) as ctx2:
            SL.create_preview_session(path=clean_wav, meta={"is_separated_stem": True}, emit_card=False)
        self.assertIn("Human-first guard", str(ctx2.exception))

        # 3. Track name mentioning demucs / separated stem is rejected
        with self.assertRaises(ValueError) as ctx3:
            SL.create_preview_session(path=clean_wav, track_name="Demucs Vocals", emit_card=False)
        self.assertIn("Human-first guard", str(ctx3.exception))

        # 4. Explicit override succeeds
        ok_res = SL.create_preview_session(path=stem_wav, allow_separated_stems=True, emit_card=False)
        self.assertTrue(ok_res["ok"])
        self.assertGreaterEqual(len(ok_res["slices"]), 2)

    def test_slices_card_audition_adjust_and_approval_gated_build(self):
        wav = _make_drum_wav(self.root / "perc_loop.wav", hits=8, spacing_s=0.5)
        code, prev = SL.handle_post("/api/daw/slice-sampler/preview", {
            "path": str(wav),
            "mode": "beats",
            "bpm": 120.0,
            "target_count": 8,
            "clip_name": "Perc Loop",
            "emit_card": True,
        })
        self.assertEqual(code, 200)
        cid = prev["card_id"]
        token = prev["preview_id"]
        self.assertIsNotNone(cid)

        card = K.get(cid)
        self.assertEqual((card["card"], card["state"]), ("slices", "open"))
        self.assertEqual(len(card["data"]["cuts"]), 8)
        self.assertTrue(card["data"]["url"].startswith("/api/daw/slice-sampler/audio?token="))

        # Audition slice 0 and full preview via GET route
        g_code, g_bytes, g_mime = SL.handle_get("/api/daw/slice-sampler/audio", {"token": token, "slice": "0"})
        self.assertEqual((g_code, g_mime), (200, "audio/wav"))
        self.assertTrue(g_bytes.startswith(b"RIFF") and b"WAVE" in g_bytes[:16])

        # Invalid token / path traversal / out-of-range slice refused cleanly
        self.assertEqual(SL.handle_get("/api/daw/slice-sampler/audio", {"token": "../etc/passwd"})[0], 400)
        self.assertEqual(SL.handle_get("/api/daw/slice-sampler/audio", {"token": token, "slice": "999"})[0], 400)

        # Unconfirmed POST /build is refused (approval gate)
        b_code, b_err = SL.handle_post("/api/daw/slice-sampler/build", {"preview_id": token, "confirmed": False})
        self.assertEqual(b_code, 400)
        self.assertIn("Confirmation required", b_err["error"])

        # Card action: "more" doubles slice count while keeping card open
        r_more = K.act(cid, "more", None, K.get(cid)["rev"])
        self.assertTrue(r_more["ok"])
        _wait(lambda: K.get(cid)["state"] == "open")
        self.assertEqual(len(K.get(cid)["data"]["cuts"]), 16)

        # Card action: "mode" cycles Beats -> Transients while staying open
        r_mode = K.act(cid, "mode", None, K.get(cid)["rev"])
        self.assertTrue(r_mode["ok"])
        _wait(lambda: K.get(cid)["state"] == "open")
        self.assertEqual(K.get(cid)["data"]["mode"], "transients")

        # Engine-applying build routes through chat_cards.change -> creates pending `ask` approval card!
        self.assertEqual(self.e.writes(), [])
        t = threading.Thread(
            target=lambda: K.act(cid, "build", {"apply_to_engine": True}, K.get(cid)["rev"]),
            daemon=True,
        )
        t.start()
        pending = _wait(lambda: CH.CHAT["pending"] and dict(CH.CHAT["pending"]))
        self.assertIsNotNone(pending, "Expected approval gate ask card before mutating engine")
        self.assertEqual(self.e.writes(), [], "Engine must NOT be mutated before user clicks Approve!")
        CH.answer(pending["id"], True, digest=pending["digest"])
        t.join(timeout=8.0)
        _wait(lambda: K.get(cid)["state"] == "done")
        final_card = K.get(cid)
        self.assertEqual(final_card["state"], "done")
        self.assertTrue(Path(final_card["data"]["state_path"]).is_file())
        self.assertRegex(final_card["result"], r"12 slices on the notes .*The original '.+' still plays too: mute one of the two")
        self.assertEqual(len(self.e.writes()), 1)
        self.assertEqual(self.e.writes()[0][0], "tracks_add")

    def test_large_zone_48_and_64_save_and_reload_regression(self):
        """CRITICAL regression proof: 48 and 64 HypnoSampler zones save & reload with every field intact."""
        wav = _make_drum_wav(self.root / "long_acoustic_groove.wav", hits=16, spacing_s=0.4)
        st, sr, _ = SL.load_source_audio(path=wav)

        for zone_count in (48, 64):
            with self.subTest(zone_count=zone_count):
                an = SL.compute_slice_points(st, sr, mode="beats", bpm=120.0, max_slices=zone_count, target_count=zone_count)
                self.assertEqual(len(an["slices"]), zone_count)

                # Build instrument preserving exact fractional start/end offsets on a long path,
                # and populate distinct non-default root/range/gain/pan/tune/loop values on every zone!
                deep_dir = self.root / f"project_archive_{zone_count}" / "audio_files" / "recorded_takes" / "session_master_recordings"
                deep_dir.mkdir(parents=True, exist_ok=True)
                long_wav = deep_dir / f"acoustic_session_take_with_long_name_{zone_count}_zones.wav"
                long_wav.write_bytes(wav.read_bytes())

                built = SL.build_sampler_instrument(
                    st,
                    sr,
                    an,
                    self.root / f"built_{zone_count}",
                    name=f"Big Kit {zone_count}",
                    source_path=str(long_wav),
                    base_note=36,
                    layout="pads",
                    write_slice_wavs=False,
                    preserve_slice_offsets=True,
                    bpm=120.0,
                )
                self.assertEqual(built["sliceCount"], zone_count)
                self.assertEqual(len(built["zones"]), zone_count)

                # Stress-test every zone parameter (start, end, root, lo/hi key range, velocity, gain, pan, tune, loop)
                custom_zones = []
                for i, z in enumerate(built["zones"]):
                    cz = dict(z)
                    cz["lo_key"] = 36 + i
                    cz["hi_key"] = min(127, 36 + i)
                    cz["root_key"] = 36 + i
                    cz["lo_vel"] = (i * 2) % 40
                    cz["hi_vel"] = 127 - (i % 15)
                    cz["gain_db"] = round(-12.0 + (i * 0.25), 2)
                    cz["pan"] = round(-0.8 + (i / max(1, zone_count - 1)) * 1.6, 3)
                    cz["tune_cents"] = round(-45.0 + (i * 1.5), 1)
                    cz["loop"] = 1 if (i % 5 == 0) else 0
                    custom_zones.append(cz)

                saved = SL.save_zone_state(self.root / f"persist_{zone_count}", custom_zones, name=f"Stress {zone_count}")
                # Confirm payload is large (well past old 4 KB truncation buffers!)
                self.assertGreater(len(saved["zones_text"]), 5000 if zone_count == 48 else 6500)

                # 1. Reload from sampler_state.json
                reloaded_json = SL.load_zone_state(saved["state_path"])
                # 2. Reload from 14-field pipe zones.txt
                reloaded_txt = SL.load_zone_state(saved["zones_path"])
                # 3. Reload from native CLAP kit.json
                reloaded_kit = SL.load_zone_state(saved["kit_path"])
                # 4. Reload from LV2 XML <Value property="urn:hypnomix:sampler:zones" .../>
                reloaded_xml = SL.decode_lv2_zone_state_xml(saved["lv2_xml"])

                for label, got_zones in (
                    ("sampler_state.json", reloaded_json["zones"]),
                    ("zones.txt", reloaded_txt["zones"]),
                    ("kit.json", reloaded_kit["zones"]),
                    ("lv2_xml", reloaded_xml),
                ):
                    self.assertEqual(len(got_zones), zone_count, f"{label} lost zones!")
                    for i, (exp, got) in enumerate(zip(custom_zones, got_zones)):
                        self.assertEqual(got["path"], exp["path"], f"{label} zone {i} path mismatch")
                        self.assertEqual(got["lo_key"], exp["lo_key"], f"{label} zone {i} lo_key mismatch")
                        self.assertEqual(got["hi_key"], exp["hi_key"], f"{label} zone {i} hi_key mismatch")
                        self.assertEqual(got["root_key"], exp["root_key"], f"{label} zone {i} root_key mismatch")
                        self.assertEqual(got["lo_vel"], exp["lo_vel"], f"{label} zone {i} lo_vel mismatch")
                        self.assertEqual(got["hi_vel"], exp["hi_vel"], f"{label} zone {i} hi_vel mismatch")
                        self.assertAlmostEqual(got["gain_db"], exp["gain_db"], places=2, msg=f"{label} zone {i} gain_db")
                        self.assertAlmostEqual(got["pan"], exp["pan"], places=3, msg=f"{label} zone {i} pan")
                        self.assertAlmostEqual(got["tune_cents"], exp["tune_cents"], places=1, msg=f"{label} zone {i} tune_cents")
                        self.assertAlmostEqual(got["start"], exp["start"], places=4, msg=f"{label} zone {i} start")
                        self.assertAlmostEqual(got["end"], exp["end"], places=4, msg=f"{label} zone {i} end")
                        self.assertEqual(got["loop"], exp["loop"], f"{label} zone {i} loop")

        # 5. Cross-check 64-zone round-trip through frontend JS HX.samplerUI.parseZones -> serializeZones
        cmd = _jscheck.runner()
        if cmd:
            js_payload = json.dumps(saved["zones_text"])
            js_code = (
                "var window = globalThis; window.HX = { h: function(){}, S: { session: {} } };\n"
                + (DAW_JS / "sampler_ui.js").read_text(encoding="utf-8")
                + f"\nvar parsed = HX.samplerUI.parseZones({js_payload});\n"
                + "var reser = HX.samplerUI.serializeZones(parsed);\n"
                + "var reparsed = HX.samplerUI.parseZones(reser);\n"
                + "console.log(JSON.stringify({ count: reparsed.length, first: reparsed[0], last: reparsed[reparsed.length - 1] }));\n"
            )
            with tempfile.TemporaryDirectory() as jtd:
                jf = Path(jtd) / "check64.js"
                jf.write_text(js_code, encoding="utf-8")
                r = subprocess.run(cmd + [str(jf)], capture_output=True, text=True, timeout=_timeouts.scaled(30), encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            jout = json.loads(r.stdout.strip().splitlines()[-1])
            self.assertEqual(jout["count"], 64)
            self.assertEqual(jout["first"]["rootKey"], 36)
            self.assertEqual(jout["last"]["rootKey"], 99)
            self.assertAlmostEqual(jout["last"]["gainDb"], custom_zones[-1]["gain_db"], places=2)
            self.assertAlmostEqual(jout["last"]["start"], custom_zones[-1]["start"], places=4)
            self.assertAlmostEqual(jout["last"]["end"], custom_zones[-1]["end"], places=4)

    def test_mcp_slice_sampler_plan_is_read_only_and_guards_stems(self):
        from hypnomix.app import mcp as MCP

        wav = _make_drum_wav(self.root / "mcp_kit.wav", hits=6, spacing_s=0.45)
        before_files = set(self.root.rglob("*"))

        txt, err = MCP._run("slice_sampler_plan", {})
        self.assertFalse(err)
        self.assertIn("transients", txt)
        self.assertIn("notes", txt)
        self.assertIn("beats", txt)

        txt2, err2 = MCP._run("slice_sampler_plan", {"path": str(wav), "mode": "auto", "bpm": 120, "max_slices": 16})
        self.assertFalse(err2)
        self.assertIn("mcp_kit", txt2)
        self.assertEqual(set(self.root.rglob("*")), before_files, "Read-only MCP tool must write zero files")

        # Demucs stem refused via MCP too
        demucs_dir = self.root / "demucs" / "x"
        demucs_dir.mkdir(parents=True)
        stem = _make_drum_wav(demucs_dir / "bass.wav", hits=4, spacing_s=0.5)
        txt3, err3 = MCP._run("slice_sampler_plan", {"path": str(stem)})
        self.assertTrue(err3)
        self.assertIn("Human-first guard", txt3)


class SliceSamplerChromeBrowserTests(unittest.TestCase):
    """Real Google Chrome (channel='chrome', headless) verification of D3-e suggestion chips,
    slices card rendering (16 and 64 slices) at 1440 / 960 / 200% zoom with 0 overflow, and safe build."""

    @classmethod
    def setUpClass(cls):
        cls._pw, cls.browser = _browserjob.start_chrome(args=["--mute-audio"])

        cls.td = tempfile.TemporaryDirectory()
        cls.root = Path(cls.td.name)
        cls.e = FakeEngine()
        cls.patches = [
            mock.patch.object(DW, "ENGINE", cls.e),
            mock.patch.object(CH, "CONF", cls.root / "ai.json"),
            mock.patch.dict(os.environ, {
                "HYPNOMIX_APP_HOME": str(cls.root / "app"),
                "HYPNOMIX_HOME": str(cls.root / "home"),
            }),
        ]
        for p in cls.patches:
            p.start()
        _isolate.fresh_chat()
        SL._PREVIEWS.clear()
        SL._BUILT_STATES.clear()
        SL._CARD_HOOK_REGISTERED = False

        from hypnomix.app import server as S
        cls.token = S.TOKEN
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), None)
        cls.port = cls.srv.server_address[1]
        cls.srv.RequestHandlerClass = S.make_handler(cls.port)
        cls.srv.daemon_threads = True
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base_url = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "srv", None):
            cls.srv.shutdown()
            cls.srv.server_close()
        if getattr(cls, "browser", None):
            cls.browser.close()
        if getattr(cls, "_pw", None):
            cls._pw.stop()
        _isolate.fresh_chat()
        for p in getattr(cls, "patches", []):
            p.stop()
        if getattr(cls, "td", None):
            cls.td.cleanup()

    def test_chrome_chip_slices_card_responsive_audition_and_build(self):
        wav = _make_drum_wav(self.root / "chrome_drum_loop.wav", hits=16, spacing_s=0.35)

        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        console_errors = []
        page.on("pageerror", lambda err: console_errors.append(str(err)))
        try:
            page.goto(f"{self.base_url}/daw/", wait_until="domcontentloaded", timeout=20000)
            page.wait_for_function("() => !!(window.HX && HX.chatSuggest && HX.chatCards && HX.sliceSampler)", timeout=15000)

            # 1. Verify slice_to_sampler is automatically registered & suggestion chips appear in Arrange, Session, Closeup
            chip_info = page.evaluate("""() => {
              const hasTool = HX.chatSuggest.hasTool('slice_to_sampler');
              const fakeClip = { id: 'c1', name: 'Drum Break', kind: 'audio', len: 8 };
              const fakeTrack = { id: 't1', name: 'Drums', kind: 'audio', clips: [fakeClip] };
              const arr = HX.chatSuggest.get('arrange', { selectedTrack: fakeTrack, selectedClip: fakeClip });
              const ses = HX.chatSuggest.get('session', { selectedTrack: fakeTrack, selectedClip: fakeClip });
              const cu  = HX.chatSuggest.get('closeup', { selectedTrack: fakeTrack, selectedClip: fakeClip });
              const slashHasSlice = HX.chatSlash.list({}).some(c => c.name === 'slice');
              return {
                hasTool,
                arrIds: arr.map(c => c.id),
                arrLabels: arr.map(c => c.label),
                sesIds: ses.map(c => c.id),
                cuIds: cu.map(c => c.id),
                slashHasSlice,
              };
            }""")
            self.assertTrue(chip_info["hasTool"], "slice_to_sampler should be registered by slice_sampler.js")
            self.assertIn("arr_slice_sampler", chip_info["arrIds"])
            self.assertIn("ses_slice_kit", chip_info["sesIds"])
            self.assertIn("cu_slice", chip_info["cuIds"])
            self.assertTrue(any("Drum Break" in lbl for lbl in chip_info["arrLabels"]))

            # 2. Trigger a real backend 64-slice preview card via POST /api/daw/slice-sampler/preview
            preview = page.evaluate("""async (wavPath) => {
              return await HX.api.post('/api/daw/slice-sampler/preview', {
                path: wavPath,
                mode: 'beats',
                bpm: 120,
                max_slices: 64,
                target_count: 64,
                clip_name: 'Acoustic Break 64',
                emit_card: true,
              });
            }""", str(wav))
            self.assertTrue(preview["ok"], preview)
            self.assertEqual(len(preview["slices"]), 64)
            self.assertTrue(preview["card_id"])

            # 3. Mount a chat host showing the live 64-slice card and test audition + bank switching + responsive layout
            page.evaluate("""(cardId) => {
              const old = document.getElementById('hxSliceTestHost');
              if (old) old.remove();
              const host = document.createElement('div');
              host.id = 'hxSliceTestHost';
              host.style.cssText = 'position:fixed;top:16px;right:16px;width:400px;max-width:calc(100vw - 32px);height:640px;z-index:500;background:var(--bg0);border:1px solid var(--line);border-radius:10px;overflow:hidden;';
              document.body.appendChild(host);
              window.__auditionLog = [];
              window.__sliceHostHandle = HX.chat.mount(host, {
                mode: 'panel',
                view: 'arrange',
                header: 'Slice Sampler QA',
                playSlice: (card, idx, range) => { window.__auditionLog.push({ id: card.id, idx, range }); },
              });
              return HX.chat.sync(true);
            }""", preview["card_id"])
            page.wait_for_selector("#hxSliceTestHost .hx-card-slices", timeout=10000)

            # Check bank switching (1-16 -> 49-64) and audition click on slice 64
            aud = page.evaluate("""() => {
              const cardEl = document.querySelector('#hxSliceTestHost .hx-card-slices');
              const banks = Array.from(cardEl.querySelectorAll('[data-slice-bank]'));
              const pillsBefore = Array.from(cardEl.querySelectorAll('.hx-slice-pill')).map(b => b.textContent);
              banks[3].click();
              const pillsBank4 = Array.from(cardEl.querySelectorAll('.hx-slice-pill'));
              pillsBank4[pillsBank4.length - 1].click();
              return {
                bankCount: banks.length,
                bankLabels: banks.map(b => b.textContent),
                pillsBeforeCount: pillsBefore.length,
                lastPillText: pillsBank4[pillsBank4.length - 1].textContent,
                lastPillActive: pillsBank4[pillsBank4.length - 1].classList.contains('on'),
                auditionLog: window.__auditionLog.slice(),
              };
            }""")
            self.assertEqual(aud["bankCount"], 4)
            self.assertEqual(aud["bankLabels"], ["1–16", "17–32", "33–48", "49–64"])
            self.assertEqual(aud["pillsBeforeCount"], 16)
            self.assertEqual(aud["lastPillText"], "64")
            self.assertTrue(aud["lastPillActive"])
            self.assertEqual(aud["auditionLog"][-1]["idx"], 63)

            # 4. Visual QA: 0 horizontal overflow at 1440px, 960px, and 200% zoom!
            shots_dir = os.environ.get("HX_SLICE_SHOTS_DIR")
            if shots_dir:
                Path(shots_dir).mkdir(parents=True, exist_ok=True)

            for label, vp, font_pct in (
                ("1440", {"width": 1440, "height": 900}, ""),
                ("960", {"width": 960, "height": 800}, ""),
                ("200pct", {"width": 1440, "height": 900}, "200%"),
            ):
                page.set_viewport_size(vp)
                page.evaluate("(fp) => { document.documentElement.style.fontSize = fp; }", font_pct)
                page.wait_for_timeout(120)
                geom = page.evaluate("""() => {
                  const card = document.querySelector('#hxSliceTestHost .hx-card-slices');
                  const cr = card.getBoundingClientRect();
                  const children = Array.from(card.querySelectorAll('button, canvas, .hx-slice-strip, .hx-card-actions'));
                  let maxRightOverflow = 0;
                  for (const ch of children) {
                    const r = ch.getBoundingClientRect();
                    if (r.width > 0) {
                      maxRightOverflow = Math.max(maxRightOverflow, Math.round(r.right - cr.right));
                    }
                  }
                  return {
                    cardScrollW: card.scrollWidth,
                    cardClientW: card.clientWidth,
                    maxRightOverflow,
                    cardW: Math.round(cr.width),
                    cardH: Math.round(cr.height),
                  };
                }""")
                self.assertLessEqual(geom["cardScrollW"], geom["cardClientW"] + 1, f"{label} horizontal overflow: {geom}")
                self.assertLessEqual(geom["maxRightOverflow"], 1, f"{label} child overflow: {geom}")
                self.assertGreater(geom["cardW"], 180, f"{label} card collapsed: {geom}")
                if shots_dir:
                    page.locator("#hxSliceTestHost").screenshot(path=str(Path(shots_dir) / f"slices-card-{label}.png"))

            # Reset font zoom before clicking Build
            page.evaluate("() => { document.documentElement.style.fontSize = ''; }")

            # 5. Click Confirm/Build button on the card -> builds 64-zone HypnoSampler cleanly
            page.locator('#hxSliceTestHost .hx-card-slices button[data-card-action="build"]').click()
            page.wait_for_function(
                "() => { const c = document.querySelector('#hxSliceTestHost .hx-card-slices'); return c && c.dataset.cardState === 'done'; }",
                timeout=15000,
            )
            result_text = page.locator("#hxSliceTestHost .hx-card-slices .hx-card-result").text_content()
            self.assertIn("64 slices on the notes C1–D#6", result_text)
            self.assertIn("In your song it is a new track", result_text)      # it said "It is not on a track yet."
            self.assertEqual(console_errors, [], f"Uncaught page errors: {console_errors}")
        finally:
            ctx.close()


if __name__ == "__main__":
    unittest.main()
