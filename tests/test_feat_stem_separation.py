"""Unit tests for 1-Click In-Timeline AI Stem Separation (daw_stems.py + js/stem_separate.js)."""
from __future__ import annotations

import json
import math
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

import numpy as np

from hypnomix.app import daw_stems
from hypnomix.ears import separate as ears_separate
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
STEM_JS_PATH = ROOT / "hypnomix" / "app" / "daw" / "js" / "stem_separate.js"


def _write_test_wav(path: Path, freq: float = 440.0, dur_sec: float = 0.25, sr: int = 22050, channels: int = 1) -> Path:
    """Write a real PCM-16 WAV file for deterministic tests."""
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(round(dur_sec * sr))
    t = np.arange(n, dtype=np.float64) / float(sr)
    sig = 0.4 * np.sin(2.0 * math.pi * freq * t)
    if channels == 2:
        sig = np.stack([sig, sig * 0.8], axis=1)
    pcm = np.clip(np.round(sig * 32767.0), -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


def _fake_separate_to(src: str, dest: str, model: str = "4stem") -> dict[str, Path]:
    """Mock replacement for hypnomix.ears.separate.separate_to generating real WAV stems."""
    dest_dir = Path(dest)
    dest_dir.mkdir(parents=True, exist_ok=True)
    freqs = {
        "Drums": 110.0,
        "Bass": 82.4,
        "Vocals": 523.25,
        "Guitar": 329.63,
        "Piano": 261.63,
        "Other": 392.0,
        "Instrumental": 220.0,
    }
    by_mode = {
        "4stem": ("Drums", "Bass", "Vocals", "Other"),
        "6stem": ("Drums", "Bass", "Vocals", "Guitar", "Piano", "Other"),
        "vocals": ("Vocals", "Instrumental"),
    }
    names = by_mode[model]
    out: dict[str, Path] = {}
    for name in names:
        wav_file = dest_dir / f"{name}.wav"
        _write_test_wav(wav_file, freq=freqs[name], dur_sec=0.15, sr=22050, channels=2)
        out[name] = wav_file
    return out


class TestStemSeparationValidationAndPaths(unittest.TestCase):
    def test_invalid_mode_and_missing_or_traversal_path_return_400(self):
        with tempfile.TemporaryDirectory() as td:
            wav = _write_test_wav(Path(td) / "clip.wav")

            # Invalid mode -> 400
            code, body = daw_stems.handle_post(
                "/api/daw/separate-stems",
                {"path": str(wav), "mode": "99stem", "sync": True},
            )
            self.assertEqual(code, 400)
            self.assertFalse(body["ok"])
            self.assertIn("invalid mode", body["error"].lower())

            # Missing path -> 400
            code_no_path, body_no_path = daw_stems.handle_post(
                "/api/daw/separate-stems",
                {"mode": "4stem"},
            )
            self.assertEqual(code_no_path, 400)
            self.assertFalse(body_no_path["ok"])

            # Path traversal (relative and absolute) -> 400
            for bad_path in ("../secret.wav", "audio/../../outside.wav", f"{td}/../other.wav", "a\x00b.wav"):
                code_tr, body_tr = daw_stems.handle_post(
                    "/api/daw/separate-stems",
                    {"path": bad_path, "mode": "4stem", "session_dir": td},
                )
                self.assertEqual(code_tr, 400, f"expected 400 for {bad_path!r}")
                self.assertFalse(body_tr["ok"])

            # Traversal in session_dir -> 400
            code_sd, _ = daw_stems.handle_post(
                "/api/daw/separate-stems",
                {"path": "clip.wav", "mode": "4stem", "session_dir": f"{td}/../escape"},
            )
            self.assertEqual(code_sd, 400)

            # Nonexistent file -> 404
            code_404, body_404 = daw_stems.handle_post(
                "/api/daw/separate-stems",
                {"path": str(Path(td) / "missing_track.wav"), "mode": "4stem"},
            )
            self.assertEqual(code_404, 404)
            self.assertFalse(body_404["ok"])

            # Directory instead of file -> 400
            code_dir, _ = daw_stems.handle_post(
                "/api/daw/separate-stems",
                {"path": td, "mode": "4stem"},
            )
            self.assertEqual(code_dir, 400)

            # Non-audio extension -> 400
            txt_file = Path(td) / "notes.txt"
            txt_file.write_text("not audio", encoding="utf-8")
            code_txt, _ = daw_stems.handle_post(
                "/api/daw/separate-stems",
                {"path": str(txt_file), "mode": "4stem"},
            )
            self.assertEqual(code_txt, 400)

    def test_relative_path_resolution_inside_session_folders(self):
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "MySong"
            inter_wav = _write_test_wav(sess / "interchange" / "MySong" / "audiofiles" / "lead_vox.wav")
            audio_wav = _write_test_wav(sess / "audio" / "drum_loop.wav")

            resolved_inter = daw_stems.resolve_audio_path("lead_vox.wav", session_dir=sess)
            self.assertEqual(resolved_inter, inter_wav.resolve())

            resolved_audio = daw_stems.resolve_audio_path("drum_loop.wav", session_dir=sess)
            self.assertEqual(resolved_audio, audio_wav.resolve())

            # Engine object carrying .session resolves the same way
            class FakeEngine:
                session = str(sess)

            resolved_via_engine = daw_stems.resolve_audio_path("lead_vox.wav", engine=FakeEngine())
            self.assertEqual(resolved_via_engine, inter_wav.resolve())

            # Missing bare file inside session folder -> AudioNotFoundError (404 via handle_post)
            code_missing, _ = daw_stems.handle_post(
                "/api/daw/separate-stems",
                {"path": "does_not_exist.wav", "mode": "4stem", "session_dir": str(sess)},
            )
            self.assertEqual(code_missing, 404)

    def test_get_status_validation_and_unknown_routes(self):
        code_missing, _ = daw_stems.handle_get("/api/daw/separate-stems/status", {})
        self.assertEqual(code_missing, 400)

        code_unknown, _ = daw_stems.handle_get("/api/daw/separate-stems/status", {"job_id": ["no-such-job"]})
        self.assertEqual(code_unknown, 404)

        self.assertIsNone(daw_stems.handle_get("/api/daw/unrelated", {}))
        self.assertIsNone(daw_stems.handle_post("/api/daw/unrelated", {}))


class TestStemSeparationExecution(unittest.TestCase):
    def test_sync_separation_writes_real_wav_stems_non_destructively(self):
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "ClubTrack"
            src = _write_test_wav(sess / "interchange" / "ClubTrack" / "audiofiles" / "full_mix.wav", freq=330.0)
            orig_bytes = src.read_bytes()

            with mock.patch.object(ears_separate, "separate_to", side_effect=_fake_separate_to):
                for mode, expected_roles in (
                    ("4stem", ["drums", "bass", "vocals", "other"]),
                    ("6stem", ["drums", "bass", "vocals", "guitar", "piano", "other"]),
                    ("vocals", ["vocals", "instrumental"]),
                ):
                    code, body = daw_stems.handle_post(
                        "/api/daw/separate-stems",
                        {
                            "path": "full_mix.wav",
                            "mode": mode,
                            "session_dir": str(sess),
                            "clip_name": "Full Mix",
                            "sync": True,
                        },
                    )
                    self.assertEqual(code, 200)
                    self.assertTrue(body["ok"])
                    self.assertEqual(body["status"], "done")
                    self.assertEqual(body["progress"], 1.0)
                    self.assertEqual(body["mode"], mode)
                    self.assertEqual([s["role"] for s in body["stems"]], expected_roles)

                    out_dir = Path(body["output_dir"])
                    self.assertTrue(out_dir.is_dir())
                    # Non-destructive: written under <session>/stems/<safe_stem>_<mode>_<shortid>/ and NOT interchange/
                    self.assertEqual(out_dir.parent.name, "stems")
                    self.assertEqual(out_dir.parent.parent.resolve(), sess.resolve())
                    self.assertNotIn("interchange", out_dir.parts)
                    self.assertRegex(out_dir.name, rf"^Full_Mix_{mode}_[0-9a-f]{{8}}$")

                    for stem in body["stems"]:
                        sp = Path(stem["path"])
                        self.assertTrue(sp.is_file(), f"missing WAV: {sp}")
                        self.assertTrue(stem["color"].startswith("#"))
                        self.assertTrue(stem["name"])
                        with wave.open(str(sp), "rb") as wf:
                            self.assertGreater(wf.getnframes(), 0)
                            self.assertEqual(wf.getframerate(), 22050)

            # Source WAV must remain byte-for-byte untouched
            self.assertEqual(src.read_bytes(), orig_bytes)

    def test_vocals_mode_falls_back_to_2stem_when_bs_roformer_unavailable(self):
        with tempfile.TemporaryDirectory() as td:
            src = _write_test_wav(Path(td) / "song.wav")

            def flaky_sep(src_p: str, dest_p: str, model: str = "4stem"):
                if model == "vocals":
                    raise RuntimeError("bs_roformer checkpoint unavailable offline")
                return _fake_separate_to(src_p, dest_p, model="4stem")

            with mock.patch.object(ears_separate, "separate_to", side_effect=flaky_sep):
                res = daw_stems.run_separation(src, mode="vocals", clip_name="Song")

            self.assertTrue(res["ok"])
            self.assertEqual(res["status"], "done")
            self.assertTrue(res.get("fallback"))
            self.assertEqual([s["role"] for s in res["stems"]], ["vocals", "instrumental"])
            for s in res["stems"]:
                with wave.open(s["path"], "rb") as wf:
                    self.assertGreater(wf.getnframes(), 0)

    def test_async_polling_lifecycle_running_to_done(self):
        with tempfile.TemporaryDirectory() as td:
            src = _write_test_wav(Path(td) / "loop.wav")
            gate_started = threading.Event()
            gate_release = threading.Event()

            def gated_sep(src_p: str, dest_p: str, model: str = "4stem"):
                gate_started.set()
                gate_release.wait(timeout=5.0)
                return _fake_separate_to(src_p, dest_p, model=model)

            with mock.patch.object(ears_separate, "separate_to", side_effect=gated_sep):
                code, started = daw_stems.handle_post(
                    "/api/daw/separate-stems",
                    {"path": str(src), "mode": "4stem"},
                )
                self.assertEqual(code, 200)
                job_id = started["job_id"]
                self.assertTrue(job_id)
                self.assertIn(started["status"], ("queued", "running"))

                self.assertTrue(gate_started.wait(timeout=3.0), "background worker did not start")

                poll_code, running_state = daw_stems.handle_get(
                    "/api/daw/separate-stems/status",
                    {"job_id": [job_id]},
                )
                self.assertEqual(poll_code, 200)
                self.assertEqual(running_state["status"], "running")
                self.assertGreater(running_state["progress"], 0.0)
                self.assertLess(running_state["progress"], 1.0)

                gate_release.set()

                final_state = running_state
                deadline = time.time() + 5.0
                while time.time() < deadline:
                    _, final_state = daw_stems.handle_get(
                        "/api/daw/separate-stems/status",
                        {"job_id": job_id},
                    )
                    if final_state["status"] in ("done", "error"):
                        break
                    time.sleep(0.02)

            self.assertEqual(final_state["status"], "done")
            self.assertEqual(final_state["progress"], 1.0)
            self.assertEqual(len(final_state["stems"]), 4)
            self.assertIsNone(final_state["error"])

    def test_missing_ml_extra_returns_clean_error_never_500(self):
        with tempfile.TemporaryDirectory() as td:
            src = _write_test_wav(Path(td) / "vox.wav")

            def raise_missing(*_args, **_kwargs):
                raise ImportError("stem separation: this needs the optional extra 'ml': uv pip install -e '.[ml]'")

            with mock.patch.object(ears_separate, "separate_to", side_effect=raise_missing):
                code, body = daw_stems.handle_post(
                    "/api/daw/separate-stems",
                    {"path": str(src), "mode": "4stem", "sync": True},
                )

            self.assertEqual(code, 200)
            self.assertFalse(body["ok"])
            self.assertEqual(body["status"], "error")
            self.assertTrue(body.get("missing_ml"))
            self.assertIn("setup", body["error"].lower())
            self.assertIn("extras", body["error"].lower())
            self.assertNotIn("pip", body["error"].lower())
            self.assertNotIn("--stems", body["error"].lower())
            self.assertEqual(body["stems"], [])
            # Empty output directory was cleaned up cleanly
            self.assertFalse(Path(body["output_dir"]).exists())


@unittest.skipUnless(shutil.which("node"), "node is required for JS runtime checks")
class TestStemSeparateJsRuntime(unittest.TestCase):
    def _run_node(self, script_body: str) -> dict:
        js_src = STEM_JS_PATH.read_text(encoding="utf-8")
        full = (
            "const window = globalThis;\n"
            + script_body.replace("__STEM_SEPARATE_JS__", js_src)
        )
        # A script file, not `node -e`: avoids Windows' 32,767-char command-line limit.
        fd, tmp = tempfile.mkstemp(suffix=".js")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(full)
            proc = subprocess.run(
                ["node", tmp],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=_timeouts.scaled(15),
            )
        finally:
            os.unlink(tmp)
        self.assertEqual(proc.returncode, 0, f"node failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
        return json.loads(lines[-1])

    def test_menu_items_and_demo_mode_commit_undo_redo(self):
        harness = r"""
const toasts = [];
const events = [];
const selectCalls = [];
const HX = window.HX = {
  S: {
    session: {
      tempo: 128,
      sampleRate: 48000,
      tracks: [
        { id: 't1', name: 'Full Mix', kind: 'audio', clips: [{ id: 'c1', name: 'Chorus Loop', kind: 'audio', start: 8, len: 16 }] },
        { id: 't2', name: 'Synth MIDI', kind: 'midi', clips: [{ id: 'c2', name: 'Chords', kind: 'midi', start: 0, len: 8 }] },
      ],
      returns: [],
      master: null,
    },
    ui: { trackId: 't1', clipId: 'c1', trackSel: ['t1'], clipSel: ['c1'] },
    history: [],
    future: [],
  },
  opHandlers: {},
  api: { inApp: false },
  mcp: { connected: false },
  toast: (msg) => toasts.push(msg),
  emit: (ev) => events.push(ev),
  log: () => {},
  track: (id) => HX.S.session.tracks.find((t) => t.id === id),
  select: (tid, cid) => {
    selectCalls.push({ tid, cid });
    HX.S.ui.trackId = tid;
    HX.S.ui.clipId = cid || null;
  },
  commit: async (label, ops) => {
    for (const o of ops) {
      const hd = HX.opHandlers[o.param];
      if (hd && hd.apply) hd.apply(o, o.after);
      if (hd && hd.send) await hd.send(o, o.after);
    }
    HX.S.history.push({ label, ops });
    HX.S.future = [];
  },
  undo: async () => {
    const entry = HX.S.history.pop();
    if (!entry) return;
    for (const o of [...entry.ops].reverse()) {
      const hd = HX.opHandlers[o.param];
      if (hd && hd.apply) hd.apply(o, o.before);
      if (hd && hd.send) await hd.send(o, o.before);
    }
    HX.S.future.push(entry);
  },
  redo: async () => {
    const entry = HX.S.future.pop();
    if (!entry) return;
    for (const o of entry.ops) {
      const hd = HX.opHandlers[o.param];
      if (hd && hd.apply) hd.apply(o, o.after);
      if (hd && hd.send) await hd.send(o, o.after);
    }
    HX.S.history.push(entry);
  },
};

__STEM_SEPARATE_JS__

(async () => {
  const audioTrack = HX.S.session.tracks[0];
  const audioClip = audioTrack.clips[0];
  const midiTrack = HX.S.session.tracks[1];
  const midiClip = midiTrack.clips[0];

  const midiItems = HX.stemSeparate.menuItems(midiTrack, midiClip);
  const nullItems = HX.stemSeparate.menuItems(audioTrack, null);
  const audioItems = HX.stemSeparate.menuItems(audioTrack, audioClip);

  // Trigger 4-stem Demo separation via the first menu item's run()
  const created = await audioItems[0].run();
  const tracksAfterCommit = HX.S.session.tracks.map((t) => ({
    id: t.id, name: t.name, color: t.color, role: t.stemRole || null,
    clipStart: t.clips[0] ? t.clips[0].start : null,
    clipLen: t.clips[0] ? t.clips[0].len : null,
  }));
  const selAfterCommit = { trackId: HX.S.ui.trackId, trackSel: HX.S.ui.trackSel.slice(), historyLen: HX.S.history.length };

  // Undo in one step
  await HX.undo();
  const trackCountAfterUndo = HX.S.session.tracks.length;
  const selAfterUndo = { trackId: HX.S.ui.trackId, clipId: HX.S.ui.clipId };

  // Redo in one step
  await HX.redo();
  const trackCountAfterRedo = HX.S.session.tracks.length;

  // Also test 6-stem mode count
  const six = await HX.stemSeparate.separateClip(audioTrack, audioClip, '6stem');

  console.log(JSON.stringify({
    hasHandler: !!HX.opHandlers.separateStemsTracks,
    midiItemsLen: midiItems.length,
    nullItemsLen: nullItems.length,
    audioLabels: audioItems.map((i) => i.label),
    createdCount: created.length,
    tracksAfterCommit,
    selAfterCommit,
    trackCountAfterUndo,
    selAfterUndo,
    trackCountAfterRedo,
    sixCount: six.length,
    toastsCount: toasts.length,
  }));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        out = self._run_node(harness)
        self.assertTrue(out["hasHandler"])
        self.assertEqual(out["midiItemsLen"], 0)
        self.assertEqual(out["nullItemsLen"], 0)
        self.assertEqual(out["audioLabels"], [
            "Separate Stems (4-Stem: Drums/Bass/Vocals/Other)",
            "Separate Stems (6-Stem: +Guitar/Piano)",
            "Separate Stems (Vocals / Instrumental)",
        ])
        self.assertEqual(out["createdCount"], 4)
        self.assertEqual(len(out["tracksAfterCommit"]), 6)  # 2 original + 4 stems
        stem_rows = [r for r in out["tracksAfterCommit"] if r["role"]]
        self.assertEqual([r["role"] for r in stem_rows], ["drums", "bass", "vocals", "other"])
        for row in stem_rows:
            self.assertEqual(row["clipStart"], 8)
            self.assertEqual(row["clipLen"], 16)
            self.assertTrue(row["color"].startswith("#"))
        self.assertEqual(out["selAfterCommit"]["historyLen"], 1)
        self.assertEqual(len(out["selAfterCommit"]["trackSel"]), 4)
        self.assertEqual(out["trackCountAfterUndo"], 2)
        self.assertEqual(out["selAfterUndo"], {"trackId": "t1", "clipId": "c1"})
        self.assertEqual(out["trackCountAfterRedo"], 6)
        self.assertEqual(out["sixCount"], 6)
        self.assertGreaterEqual(out["toastsCount"], 2)

    def test_live_api_polling_and_mcp_import_and_undo(self):
        harness = r"""
const toasts = [];
const apiPosts = [];
const apiGets = [];
const mcpCalls = [];
let pollNum = 0;
let nextEngineId = 100;

const HX = window.HX = {
  S: {
    session: {
      tempo: 120,
      sampleRate: 48000,
      path: '/tmp/test_session',
      tracks: [
        { id: 't1', name: 'Lead', kind: 'audio', clips: [{ id: 'c1', name: 'VoxTake', kind: 'audio', start: 4, len: 8, source: 'vox_take.wav' }] },
      ],
      returns: [],
      master: null,
    },
    ui: { trackId: 't1', clipId: 'c1', trackSel: ['t1'], clipSel: ['c1'] },
    history: [],
    future: [],
  },
  opHandlers: {},
  api: {
    inApp: true,
    post: async (url, body) => {
      apiPosts.push({ url, body });
      return { ok: true, job_id: 'job-42', status: 'queued', progress: 0.0, mode: body.mode, stems: [] };
    },
    get: async (url) => {
      apiGets.push(url);
      pollNum++;
      if (pollNum === 1) {
        return { ok: true, job_id: 'job-42', status: 'running', progress: 0.5, mode: 'vocals', stems: [] };
      }
      return {
        ok: true,
        job_id: 'job-42',
        status: 'done',
        progress: 1.0,
        mode: 'vocals',
        stems: [
          { role: 'vocals', label: 'Vocals', name: 'VoxTake · Vocals', path: '/tmp/test_session/stems/vox/Vocals.wav', color: '#cf72b2' },
          { role: 'instrumental', label: 'Instrumental', name: 'VoxTake · Instrumental', path: '/tmp/test_session/stems/vox/Instrumental.wav', color: '#4fb3a9' },
        ],
      };
    },
  },
  mcp: {
    connected: true,
    tools: ['tracks_add', 'session_import_audio', 'track_rename', 'track_set_color', 'track_remove'],
    has: (name) => HX.mcp.tools.includes(name),
    call: async (tool, args) => {
      mcpCalls.push({ tool, args });
      if (tool === 'tracks_add') {
        const id = 'eng-' + (++nextEngineId);
        return { id };
      }
      return { ok: true, imported: args.paths || [] };
    },
  },
  toast: (msg) => toasts.push(msg),
  emit: () => {},
  log: () => {},
  track: (id) => HX.S.session.tracks.find((t) => t.id === id),
  select: (tid, cid) => { HX.S.ui.trackId = tid; HX.S.ui.clipId = cid || null; },
  commit: async (label, ops) => {
    for (const o of ops) {
      const hd = HX.opHandlers[o.param];
      if (hd && hd.apply) hd.apply(o, o.after);
      if (hd && hd.send) await hd.send(o, o.after);
    }
    HX.S.history.push({ label, ops });
    HX.S.future = [];
  },
  undo: async () => {
    const entry = HX.S.history.pop();
    if (!entry) return;
    for (const o of [...entry.ops].reverse()) {
      const hd = HX.opHandlers[o.param];
      if (hd && hd.apply) hd.apply(o, o.before);
      if (hd && hd.send) await hd.send(o, o.before);
    }
    HX.S.future.push(entry);
  },
};

__STEM_SEPARATE_JS__

(async () => {
  const track = HX.S.session.tracks[0];
  const clip = track.clips[0];
  const made = await HX.stemSeparate.separateClip(track, clip, 'vocals', { pollIntervalMs: 5 });
  const trackIdsAfter = HX.S.session.tracks.map((t) => t.id);

  // Undo should call track_remove on both created engine tracks
  await HX.undo();
  const trackIdsAfterUndo = HX.S.session.tracks.map((t) => t.id);

  // Now simulate missing-ML error from server (should toast and add zero tracks)
  HX.api.post = async () => ({
    ok: false,
    status: 'error',
    error: 'Install the ML extra to enable AI stem separation.',
    stems: [],
  });
  const errRes = await HX.stemSeparate.separateClip(track, clip, '4stem', { pollIntervalMs: 5 });

  console.log(JSON.stringify({
    apiPosts,
    apiGets,
    mcpCalls,
    madeCount: made.length,
    trackIdsAfter,
    trackIdsAfterUndo,
    errRes,
    toasts,
  }));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        out = self._run_node(harness)
        self.assertEqual(len(out["apiPosts"]), 1)
        self.assertEqual(out["apiPosts"][0]["url"], "/api/daw/separate-stems")
        self.assertEqual(out["apiPosts"][0]["body"]["path"], "vox_take.wav")
        self.assertEqual(out["apiPosts"][0]["body"]["mode"], "vocals")
        self.assertEqual(out["apiPosts"][0]["body"]["session_dir"], "/tmp/test_session")

        self.assertEqual(out["apiGets"], [
            "/api/daw/separate-stems/status?job_id=job-42",
            "/api/daw/separate-stems/status?job_id=job-42",
        ])

        self.assertEqual(out["madeCount"], 2)
        self.assertEqual(out["trackIdsAfter"], ["t1", "eng-101", "eng-102"])
        self.assertEqual(out["trackIdsAfterUndo"], ["t1"])

        # 4 beats at 120 BPM, 48000 Hz = 96000 samples
        import_calls = [c for c in out["mcpCalls"] if c["tool"] == "session_import_audio"]
        self.assertEqual(len(import_calls), 2)
        self.assertEqual(import_calls[0]["args"]["track_id"], "eng-101")
        self.assertEqual(import_calls[0]["args"]["position_samples"], 96000)
        self.assertEqual(import_calls[1]["args"]["track_id"], "eng-102")
        self.assertEqual(import_calls[1]["args"]["position_samples"], 96000)

        add_calls = [c for c in out["mcpCalls"] if c["tool"] == "tracks_add"]
        self.assertEqual(len(add_calls), 2)

        rem_calls = [c for c in out["mcpCalls"] if c["tool"] == "track_remove"]
        self.assertEqual([c["args"]["track_id"] for c in rem_calls], ["eng-102", "eng-101"])

        # Progress toast and error toast both emitted
        self.assertTrue(any("50%" in t for t in out["toasts"]), out["toasts"])
        self.assertIsNone(out["errRes"])
        self.assertTrue(any("ML extra" in t for t in out["toasts"]), out["toasts"])


class TestNativeStemsCppBackend(unittest.TestCase):
    def _make_fake_stems_bin(self, bin_path: Path, *, sleep_s: float = 0.0) -> Path:
        """A stand-in for the stems-split program: a script this system can start. Returns the file to start."""
        script = f"""#!/usr/bin/env python3
import os, sys, time, wave
from pathlib import Path

args = sys.argv[1:]
Path({str(bin_path)!r} + ".pid").write_text(str(os.getpid()), encoding="utf-8")
out_dir = Path(args[args.index("--out") + 1])
out_dir.mkdir(parents=True, exist_ok=True)
model_name = Path(args[args.index("--model") + 1]).name

sys.stderr.write("[stems] segment 1/2\\r")
sys.stderr.flush()
if {sleep_s!r} > 0:
    half_written = open(out_dir / "drums.wav", "wb")       # Windows cannot delete it while this program runs
    half_written.write(b"RIFF")
    half_written.flush()
    time.sleep({sleep_s!r})
    half_written.close()
sys.stderr.write("[stems] segment 2/2\\n")
sys.stderr.flush()

stems = ("vocals", "instrumental") if "roformer" in model_name else ("drums", "bass", "other", "vocals")
for name in stems:
    p = out_dir / f"{{name}}.wav"
    with wave.open(str(p), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b"\\x00\\x00" * 4410)
    print(str(p))
"""
        if os.name == "nt":                    # Windows starts no script by its first line: a .cmd file starts Python with it
            py_path = bin_path.with_name(bin_path.name + "_impl.py")
            py_path.write_text(script, encoding="utf-8")
            cmd_path = bin_path.with_name(bin_path.name + ".cmd")
            cmd_path.write_bytes(f'@echo off\r\n"{sys.executable}" "{py_path}" %*\r\n'.encode("utf-8"))
            return cmd_path
        bin_path.write_text(script, encoding="utf-8")
        bin_path.chmod(0o755)
        return bin_path

    def _is_running(self, pid: int) -> bool:
        if os.name == "nt":
            listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=60)
            return f'"{pid}"' in listed.stdout
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True

    def test_native_discovery_progress_and_daw_stems_integration(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            fake_bin = self._make_fake_stems_bin(td_p / "stems-split")
            models_dir = td_p / "models"
            models_dir.mkdir()
            (models_dir / "htdemucs-42M-v1.0-F16.gguf").write_bytes(b"GGUF")
            (models_dir / "mel_band_roformer_kim-0.2B-v1.0-F16.gguf").write_bytes(b"GGUF")
            src = _write_test_wav(td_p / "song.wav", sr=44100, channels=2)

            env = {
                "HYPNOMIX_STEMS_BIN": str(fake_bin),
                "HYPNOMIX_STEMS_MODELS_DIR": str(models_dir),
                "HYPNOMIX_STEMS_BACKEND": "auto",
            }
            with mock.patch.dict("os.environ", env, clear=False):
                # ml_available() must be True even when audio_separator/demucs are absent
                with mock.patch("importlib.util.find_spec", return_value=None):
                    self.assertTrue(ears_separate.native_available("4stem"))
                    self.assertTrue(ears_separate.native_available("vocals"))
                    self.assertTrue(daw_stems.ml_available())
                    self.assertEqual(daw_stems.active_backend(), "stems.cpp")

                seen_progress: list[float] = []
                res = daw_stems.run_separation(
                    src,
                    mode="vocals",
                    clip_name="Lead",
                    progress_cb=lambda frac, _state: seen_progress.append(frac),
                )
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["backend"], "stems.cpp")
                self.assertEqual(res["model"], "mel_band_roformer_kim")
                self.assertEqual([s["role"] for s in res["stems"]], ["vocals", "instrumental"])
                # Segment 1/2 (0.575) and 2/2 (0.85) should have been reported
                self.assertTrue(any(0.50 < p < 0.85 for p in seen_progress), seen_progress)

                # Backend override to python disables native discovery
                with mock.patch.dict("os.environ", {"HYPNOMIX_STEMS_BACKEND": "python"}, clear=False):
                    self.assertFalse(ears_separate.native_available("4stem"))

    def test_native_subprocess_terminates_promptly_on_cancel(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            fake_bin = self._make_fake_stems_bin(td_p / "stems-split", sleep_s=15.0)
            models_dir = td_p / "models"
            models_dir.mkdir()
            (models_dir / "htdemucs-42M-v1.0-F16.gguf").write_bytes(b"GGUF")
            src = _write_test_wav(td_p / "slow.wav", sr=44100, channels=2)

            env = {
                "HYPNOMIX_STEMS_BIN": str(fake_bin),
                "HYPNOMIX_STEMS_MODELS_DIR": str(models_dir),
                "HYPNOMIX_STEMS_BACKEND": "native",
            }
            cancel = threading.Event()
            pid_file = td_p / "stems-split.pid"
            t0 = [time.monotonic()]

            def cancel_once_it_runs() -> None:
                # A busy computer takes seconds to start Python: cancelling before that would test nothing
                until = time.monotonic() + 60.0
                while not list(td_p.rglob("drums.wav")) and time.monotonic() < until:
                    time.sleep(0.02)
                t0[0] = time.monotonic()
                cancel.set()

            canceller = threading.Thread(target=cancel_once_it_runs, daemon=True)
            canceller.start()
            with mock.patch.dict("os.environ", env, clear=False):
                res = daw_stems.run_separation(src, mode="4stem", cancel_event=cancel)
            elapsed = time.monotonic() - t0[0]
            canceller.join(60.0)
            self.assertFalse(res["ok"])
            self.assertTrue(res.get("cancelled"), res)
            self.assertLess(elapsed, 4.0, f"cancel took too long: {elapsed:.2f}s")
            self.assertFalse(Path(res["output_dir"]).exists())
            pid = int(pid_file.read_text(encoding="utf-8"))
            self.assertFalse(self._is_running(pid), "the program behind the wrapper is still running")

    def test_cancel_on_windows_ends_the_whole_process_tree_first(self):
        steps: list[str] = []

        class Wrapper:
            pid, ended = 4321, False

            def poll(self):
                return 1 if self.ended else None

            def wait(self, timeout=None):
                if not self.ended:
                    raise subprocess.TimeoutExpired("stems-split.cmd", timeout)

            def terminate(self):
                steps.append("terminate")
                self.ended = True

            def kill(self):
                steps.append("kill")
                self.ended = True

        def taskkill(cmd, **_kw):
            steps.append(" ".join(cmd))
            proc.ended = works

        for works, want in ((True, ["taskkill /F /T /PID 4321"]), (False, ["taskkill /F /T /PID 4321", "terminate"])):
            with self.subTest(taskkill_works=works):
                proc = Wrapper()
                steps.clear()
                with mock.patch.object(ears_separate.sys, "platform", "win32"), \
                        mock.patch.object(ears_separate.subprocess, "run", taskkill):
                    ears_separate.tools.stop_process(proc)
                    ears_separate.tools.stop_process(proc)          # it has ended: nothing more is done
                self.assertEqual(steps, want)


if __name__ == "__main__":
    unittest.main()
