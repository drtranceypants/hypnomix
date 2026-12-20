"""Tests for Audio-to-MIDI neural Basic Pitch integration, fallback, real engine MIDI write,
clip full-path preservation, and Stem Separation clip context menu wiring.
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

from hypnomix.studio import audio_to_midi as a2m
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "hypnomix" / "app" / "daw" / "js"


def _sine(freq: float, dur_sec: float, sr: int = 22050, amp: float = 0.8) -> np.ndarray:
    t = np.arange(int(round(dur_sec * sr)), dtype=np.float64) / float(sr)
    return amp * np.sin(2.0 * math.pi * freq * t)


def _perc_hit(freq: float, dur_sec: float, sr: int = 22050, decay: float = 18.0) -> np.ndarray:
    t = np.arange(int(round(dur_sec * sr)), dtype=np.float64) / float(sr)
    return 0.9 * np.exp(-decay * t) * np.sin(2.0 * math.pi * freq * t)


def _write_wav(path: Path, samples: np.ndarray, sr: int = 22050) -> None:
    pcm = np.clip(samples * 32767.0, -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def _run_node(case: unittest.TestCase, script: str, args: list[str] | None = None) -> dict:
    node = shutil.which("node")
    if not node:
        case.skipTest("node is not on PATH")
    proc = subprocess.run(
        [node, "-e", script, *(args or [])],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_timeouts.scaled(30),
    )
    case.assertEqual(proc.returncode, 0, f"node failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    return json.loads(lines[-1])


class TestAudioToMidiNeuralAndFallback(unittest.TestCase):
    def test_basic_pitch_melody_from_wav_path_and_monophonic_reduction(self) -> None:
        sr = 22050
        sig = _sine(440.0, 1.0, sr=sr)
        seen_paths: list[str] = []

        def fake_transcribe(audio, bpm=120, **kwargs):
            seen_paths.append(str(audio))
            # Two simultaneous notes at t=0.0 (pitch 60 weaker, pitch 69 stronger), plus t=0.5 (pitch 72)
            return None, [
                (0.0, 0.5, 60, 0.35, None),
                (0.0, 0.5, 69, 0.85, None),
                (0.5, 1.0, 72, 0.75, None),
            ]

        with tempfile.TemporaryDirectory(prefix="hypnomix-a2m-test-") as td:
            wav_path = Path(td) / "lead.wav"
            _write_wav(wav_path, sig, sr=sr)
            with mock.patch("hypnomix.ears.midi.transcribe", side_effect=fake_transcribe):
                res = a2m.convert_audio_to_midi_result(
                    sig, sr, mode="melody", bpm=120.0, audio_path=wav_path, use_neural=True
                )
                meta_res = a2m.convert_audio_to_midi(
                    sig, sr, mode="melody", bpm=120.0, audio_path=wav_path, use_neural=True, return_meta=True
                )
                list_res = a2m.convert_audio_to_midi(
                    sig, sr, mode="melody", bpm=120.0, audio_path=wav_path, use_neural=True
                )

        self.assertEqual(res["engine"], "basic_pitch")
        self.assertEqual(meta_res["engine"], "basic_pitch")
        self.assertIsInstance(list_res, list)
        self.assertEqual(seen_paths[0], str(wav_path))
        self.assertEqual([n["note"] for n in res["notes"]], [69, 72])
        self.assertAlmostEqual(res["notes"][0]["startBeats"], 0.0, places=3)
        self.assertAlmostEqual(res["notes"][1]["startBeats"], 1.0, places=3)
        self.assertGreaterEqual(res["notes"][0]["velocity"], 90)
        self.assertEqual(list_res, res["notes"])

    def test_basic_pitch_harmony_via_temp_wav_preserves_polyphony(self) -> None:
        sr = 22050
        chord = _sine(261.6256, 0.8, sr=sr, amp=0.3) + _sine(329.6276, 0.8, sr=sr, amp=0.3) + _sine(391.9954, 0.8, sr=sr, amp=0.3)
        checked_wav: list[tuple[bool, int]] = []

        def fake_transcribe(audio, bpm=120, **kwargs):
            p = Path(audio)
            exists = p.is_file()
            rate = 0
            if exists:
                with wave.open(str(p), "rb") as wf:
                    rate = wf.getframerate()
            checked_wav.append((exists, rate))
            return None, [
                (0.0, 0.75, 60, 0.7, None),
                (0.0, 0.75, 64, 0.65, None),
                (0.0, 0.75, 67, 0.6, None),
            ]

        with mock.patch("hypnomix.ears.midi.transcribe", side_effect=fake_transcribe):
            res = a2m.convert_audio_to_midi_result(chord, sr, mode="harmony", bpm=120.0, use_neural=True)

        self.assertEqual(res["engine"], "basic_pitch")
        self.assertEqual(checked_wav, [(True, sr)])
        self.assertEqual({n["note"] for n in res["notes"]}, {60, 64, 67})

    def test_seamless_fallback_to_builtin_on_missing_error_or_empty(self) -> None:
        sr = 22050
        a4 = _sine(440.0, 0.5, sr=sr)

        with mock.patch("hypnomix.ears.midi.transcribe", side_effect=ImportError("basic_pitch missing")):
            res_import = a2m.convert_audio_to_midi_result(a4, sr, mode="melody", bpm=120.0, use_neural=True)
        self.assertEqual(res_import["engine"], "builtin")
        self.assertEqual(res_import["notes"][0]["note"], 69)

        with mock.patch("hypnomix.ears.midi.transcribe", side_effect=RuntimeError("inference failed")):
            res_err = a2m.convert_audio_to_midi_result(a4, sr, mode="melody", bpm=120.0, use_neural=True)
        self.assertEqual(res_err["engine"], "builtin")
        self.assertEqual(res_err["notes"][0]["note"], 69)

        with mock.patch("hypnomix.ears.midi.transcribe", return_value=(None, [])):
            res_empty = a2m.convert_audio_to_midi_result(a4, sr, mode="melody", bpm=120.0, use_neural=True)
        self.assertEqual(res_empty["engine"], "builtin")
        self.assertEqual(res_empty["notes"][0]["note"], 69)

    def test_use_neural_false_drums_and_slice_report_builtin(self) -> None:
        sr = 22050
        a4 = _sine(440.0, 0.5, sr=sr)
        kick = _perc_hit(70.0, 0.25, sr=sr, decay=15.0)

        with mock.patch("hypnomix.ears.midi.transcribe", side_effect=AssertionError("must not call Basic Pitch")):
            res_mel = a2m.convert_audio_to_midi_result(a4, sr, mode="melody", bpm=120.0, use_neural=False)
            res_drums = a2m.convert_audio_to_midi_result(kick, sr, mode="drums", bpm=120.0, use_neural=True)
            res_slice = a2m.slice_audio_to_midi(a4, sr, mode="beats", bpm=120.0)
            res_silent = a2m.slice_audio_to_midi(np.zeros(sr), sr, mode="beats", bpm=120.0)

        self.assertEqual(res_mel["engine"], "builtin")
        self.assertEqual(res_mel["notes"][0]["note"], 69)
        self.assertEqual(res_drums["engine"], "builtin")
        self.assertEqual(res_drums["notes"][0]["note"], a2m.DRUM_KICK)
        self.assertEqual(res_slice["engine"], "builtin")
        self.assertEqual(res_silent["engine"], "builtin")


class TestRegionsPathAndStemMenuWiring(unittest.TestCase):
    def test_regions_preserves_full_audio_path_and_hooks_stem_separate_menu(self) -> None:
        script = r"""
const fs = require('fs');
const vm = require('vm');
const [regionsPath, slicePath] = process.argv.slice(1);
const noop = () => {};
const listeners = {};
const track1 = { id: 't1', name: 'Vox', kind: 'audio', real: true, clips: [] };
const infoResponses = {
  r1: { sourceName: 'lead_vox.wav', audio: { gainDb: -1.5 } },
  r2: { sourceName: 'drum_loop.wav', audio: { filePath: '/tmp/sess/audiofiles/drum_loop.wav', fileName: 'drum_loop.wav', gainDb: 0 } },
};
const regionList = [
  { regionId: 'r1', name: 'Vox', startSample: 0, lengthSamples: 96000, sourceName: 'lead_vox.wav', type: 'audio' },
  { regionId: 'r2', name: 'Drums', startSample: 96000, lengthSamples: 96000, sourceName: 'drum_loop.wav', type: 'audio' },
];
const HX = {
  S: {
    ui: { view: 'arrange', trackId: 't1', clipId: null },
    session: { name: 'Song', path: '/tmp/sess', tempo: 120, sampleRate: 48000, tracks: [track1], returns: [], master: null },
    history: [], future: [],
  },
  T: { playing: false },
  PEAK_RES: 48,
  hash: () => 1,
  clamp: (v, a, b) => (v < a ? a : v > b ? b : v),
  dbToGain: () => 1,
  h: () => ({}),
  on(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
  emit: noop,
  log: noop,
  toast: noop,
  allTracks: () => HX.S.session.tracks,
  track: (id) => HX.S.session.tracks.find((t) => t.id === id) || null,
  findClip: (id) => {
    for (const t of HX.S.session.tracks) {
      for (const c of (t.clips || [])) if (c.id === id) return { track: t, clip: c };
    }
    return null;
  },
  opHandlers: {},
  mcp: {
    connected: true,
    tools: ['region_get_info', 'track_get_regions'],
    has: () => true,
    trackRegions: async () => ({ regions: regionList }),
    call: async (tool, args) => (tool === 'region_get_info' ? infoResponses[args.regionId] : {}),
  },
};
const sandbox = {
  window: null, globalThis: null, HX,
  localStorage: { getItem: () => null, setItem: noop },
  performance: { now: () => 1000 },
  setTimeout: () => 0, clearTimeout: noop,
  Promise, Map, Set, Array, Object, Number, String, Math, JSON, Date, RegExp, Error, Float32Array, console,
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(regionsPath, 'utf8'), sandbox, { filename: 'regions.js' });
vm.runInContext(fs.readFileSync(slicePath, 'utf8'), sandbox, { filename: 'slice_midi.js' });

(async () => {
  // 1. regionToClip keeps basename on c.source AND full disk path on c.path & c.sourcePath
  const c1 = HX.regionToClip(
    { regionId: 'r1', name: 'Vox', startSample: 0, lengthSamples: 96000, sourceName: '/tmp/sess/audiofiles/lead_vox.wav', type: 'audio' },
    48000, 120, 'Song'
  );
  const c2 = HX.regionToClip(
    { regionId: 'r2', name: 'Drums', startSample: 96000, lengthSamples: 96000, sourceName: 'drum_loop.wav', type: 'audio' },
    48000, 120, 'Song'
  );
  track1.clips.push(c1, c2);

  // 2. readRegionInfo does NOT clobber full path with bare basename, and upgrades bare basename to full path
  await HX.readRegionInfo(c1);
  await HX.readRegionInfo(c2);

  // 3. refreshRegions keeps full path even when track_get_regions returns bare sourceName
  await HX.refreshRegions(['t1'], { fromEngineOp: true });

  // 4. importAudio preserves real disk paths on newly created audio clips when engine returns only basenames
  HX.editBlocked = () => '';
  HX.loadFromEngine = async () => {
    const importedClip = HX.regionToClip(
      { regionId: 'r3', name: 'SynthLead', startSample: 0, lengthSamples: 96000, sourceName: 'SynthLead.wav', type: 'audio' },
      48000, 120, 'Song'
    );
    track1.clips.push(importedClip);
    return HX.S.session;
  };
  HX.mcp.call = async (tool, args) => {
    if (tool === 'session_import_audio') return { imported: ['/tmp/imports/SynthLead.wav'] };
    if (tool === 'region_get_info') return infoResponses[args.regionId] || null;
    return {};
  };
  await HX.importAudio(['/tmp/imports/SynthLead.wav'], { trackId: 't1', beat: 0, deferFadeoutWarn: true });
  const c3 = track1.clips.find((c) => c.id === 'r3');

  // 5. Stem separation menu hook (both regions.js helper and sliceMidi.menuItems used by arrange.js)
  const menuWithoutStem = HX.audioClipMenuItems ? HX.audioClipMenuItems(track1, c1).map((x) => x.label || 'SEP') : null;
  HX.stemSeparate = {
    menuItems: (t, c) => (c && c.kind === 'audio' ? [{ label: 'Separate Stems (4-Stem)…', run: () => t.id + ':' + c.id }] : []),
  };
  const regionMenu = HX.audioClipMenuItems ? HX.audioClipMenuItems(track1, c1) : null;
  const sliceMenu = HX.sliceMidi.menuItems(track1, c1);
  const midiMenu = HX.audioClipMenuItems ? HX.audioClipMenuItems(track1, { id: 'm1', kind: 'midi' }) : null;

  console.log(JSON.stringify({
    c1: { source: c1.source, sourcePath: c1.sourcePath, path: c1.path },
    c2: { source: c2.source, sourcePath: c2.sourcePath, path: c2.path },
    c3: c3 ? { source: c3.source, sourcePath: c3.sourcePath, path: c3.path } : null,
    menuWithoutStem,
    regionMenuLabels: regionMenu && regionMenu.map((x) => x.label || 'SEP'),
    sliceMenuLabels: sliceMenu.map((x) => x.label || 'SEP'),
    midiMenuLen: midiMenu ? midiMenu.length : -1,
  }));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = _run_node(self, script, [str(JS / "regions.js"), str(JS / "slice_midi.js")])
        self.assertEqual(res["c1"]["source"], "lead_vox.wav")
        self.assertEqual(res["c1"]["sourcePath"], "/tmp/sess/audiofiles/lead_vox.wav")
        self.assertEqual(res["c1"]["path"], "/tmp/sess/audiofiles/lead_vox.wav")

        self.assertEqual(res["c2"]["source"], "drum_loop.wav")
        self.assertEqual(res["c2"]["sourcePath"], "/tmp/sess/audiofiles/drum_loop.wav")
        self.assertEqual(res["c2"]["path"], "/tmp/sess/audiofiles/drum_loop.wav")

        self.assertIsNotNone(res["c3"])
        self.assertEqual(res["c3"]["source"], "SynthLead.wav")
        self.assertEqual(res["c3"]["sourcePath"], "/tmp/imports/SynthLead.wav")
        self.assertEqual(res["c3"]["path"], "/tmp/imports/SynthLead.wav")

        self.assertIsNotNone(res["regionMenuLabels"])
        self.assertIn("Slice to MIDI Track", res["regionMenuLabels"])
        self.assertEqual(res["regionMenuLabels"].count("Separate Stems (4-Stem)…"), 1)
        self.assertEqual(res["sliceMenuLabels"].count("Separate Stems (4-Stem)…"), 1)
        self.assertNotIn("Separate Stems (4-Stem)…", res["menuWithoutStem"])
        self.assertEqual(res["midiMenuLen"], 0)


class TestSliceMidiPayloadAndRealEngineWrite(unittest.TestCase):
    def test_posts_full_path_session_dir_and_writes_real_midi_notes_and_undoes(self) -> None:
        script = r"""
const fs = require('fs');
const vm = require('vm');
const slicePath = process.argv[1];
const noop = () => {};
const posts = [];
const mcpCalls = [];
const toasts = [];
const selected = [];
let nextResponseEngine = 'basic_pitch';

const srcTrack = { id: 't-aud', name: 'Lead Vox', kind: 'audio', real: true, clips: [] };
const audioClip = {
  id: 'clip-1',
  name: 'Lead Hook',
  kind: 'audio',
  start: 4,
  len: 8,
  source: 'lead_hook.wav',
  sourcePath: '/tmp/my-song/audiofiles/lead_hook.wav',
  path: '/tmp/my-song/audiofiles/lead_hook.wav',
};
srcTrack.clips.push(audioClip);

const HX = {
  S: {
    ui: { trackId: 't-aud', clipId: 'clip-1' },
    session: {
      name: 'MySong',
      path: '/tmp/my-song/MySong.session',
      tempo: 120,
      sampleRate: 48000,
      sig: [4, 4],
      tracks: [srcTrack],
    },
  },
  h: () => ({}),
  emit: noop,
  log: noop,
  toast: (m) => toasts.push(String(m)),
  select: (tid, cid) => selected.push({ tid, cid }),
  beatsToSamples: (b) => Math.max(0, Math.round(b * 24000)),
  opHandlers: {},
  api: {
    inApp: true,
    post: async (url, body) => {
      posts.push({ url, body: JSON.parse(JSON.stringify(body)) });
      return {
        ok: true,
        engine: nextResponseEngine,
        notes: [
          { note: 69, startBeats: 0, lengthBeats: 1, velocity: 108 },
          { note: 72, startBeats: 1.5, lengthBeats: 0.5, velocity: 96 },
        ],
      };
    },
  },
  mcp: {
    connected: true,
    tools: ['tracks_add', 'track_rename', 'midi_note_import_json_to_new_region_samples', 'track_remove'],
    has(name) { return this.tools.includes(name); },
    call: async (tool, args) => {
      mcpCalls.push({ tool, args: JSON.parse(JSON.stringify(args || {})) });
      if (tool === 'tracks_add') return { created: { routes: [{ id: 'eng-t-7' }] } };
      if (tool === 'track_rename') return { ok: true };
      if (tool === 'midi_note_import_json_to_new_region_samples') {
        return { createdRegion: true, region: { regionId: 'eng-reg-42' }, importedNotes: 2 };
      }
      if (tool === 'track_remove') return { ok: true };
      return {};
    },
  },
  commit: async (label, ops) => {
    const op = ops[0];
    const h = HX.opHandlers[op.param];
    h.apply(op, op.after);
    await h.send(op, op.after);
    HX._lastOp = op;
  },
};

const sandbox = {
  window: null, globalThis: null, HX,
  Promise, Map, Set, Array, Object, Number, String, Math, JSON, Date, RegExp, Error, console,
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(slicePath, 'utf8'), sandbox, { filename: 'slice_midi.js' });

(async () => {
  // 1. Run melody conversion with Basic Pitch response
  const track1 = await HX.sliceMidi.convertClip(srcTrack, audioClip, 'melody');
  const op1 = HX._lastOp;
  const afterCommit = {
    trackId: track1.id,
    trackReal: track1.real,
    clipId: track1.clips[0].id,
    clipReal: track1.clips[0].real,
    toast: toasts[toasts.length - 1],
  };

  // 2. Undo should remove the real engine track cleanly
  const h = HX.opHandlers.sliceMidiTrack;
  h.apply(op1, null);
  await h.send(op1, null);

  // 3. Test BBT fallback + builtin engine toast
  nextResponseEngine = 'builtin';
  HX.mcp.tools = ['tracks_add', 'track_rename', 'midi_note_import_json_to_new_region_bbt', 'track_remove'];
  HX.mcp.call = async (tool, args) => {
    mcpCalls.push({ tool, args: JSON.parse(JSON.stringify(args || {})) });
    if (tool === 'tracks_add') return { id: 'eng-t-8' };
    if (tool === 'midi_note_import_json_to_new_region_bbt') return { regionId: 'eng-bbt-9' };
    return { ok: true };
  };
  const track2 = await HX.sliceMidi.convertClip(srcTrack, audioClip, 'harmony');
  const afterBbt = {
    trackId: track2.id,
    trackReal: track2.real,
    clipId: track2.clips[0].id,
    clipReal: track2.clips[0].real,
    toast: toasts[toasts.length - 1],
  };

  // 4. Test two-step midi_region_add_bbt + midi_note_import_json_into_region fallback
  HX.mcp.tools = ['tracks_add', 'midi_region_add_bbt', 'midi_note_import_json_into_region', 'track_remove'];
  HX.mcp.call = async (tool, args) => {
    mcpCalls.push({ tool, args: JSON.parse(JSON.stringify(args || {})) });
    if (tool === 'tracks_add') return { id: 'eng-t-9' };
    if (tool === 'midi_region_add_bbt') return { regionId: 'eng-2step-11' };
    if (tool === 'midi_note_import_json_into_region') return { regionId: 'eng-2step-11', importedNotes: 2 };
    return { ok: true };
  };
  const track3 = await HX.sliceMidi.sliceClip(srcTrack, audioClip, 'transients');
  const afterTwoStep = {
    trackId: track3.id,
    trackReal: track3.real,
    clipId: track3.clips[0].id,
    clipReal: track3.clips[0].real,
  };

  console.log(JSON.stringify({ posts, mcpCalls, afterCommit, afterBbt, afterTwoStep, selected }));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = _run_node(self, script, [str(JS / "slice_midi.js")])

        # Verify POST payload carried full path and session_dir
        self.assertGreaterEqual(len(res["posts"]), 1)
        p0 = res["posts"][0]
        self.assertEqual(p0["url"], "/api/daw/audio-to-midi")
        self.assertEqual(p0["body"]["path"], "/tmp/my-song/audiofiles/lead_hook.wav")
        self.assertEqual(p0["body"]["session_dir"], "/tmp/my-song")

        # Verify engine calls for first commit + undo
        calls = res["mcpCalls"]
        tools = [c["tool"] for c in calls[:4]]
        self.assertEqual(
            tools,
            ["tracks_add", "track_rename", "midi_note_import_json_to_new_region_samples", "track_remove"],
        )
        self.assertEqual(calls[0]["args"]["type"], "midi")
        self.assertEqual(calls[1]["args"]["id"], "eng-t-7")
        self.assertIn("Lead Hook", calls[1]["args"]["newName"])

        imp = calls[2]["args"]
        self.assertEqual(imp["trackId"], "eng-t-7")
        self.assertEqual(imp["startSample"], 4 * 24000)
        self.assertEqual(imp["endSample"], 12 * 24000)
        evs = imp["midi"]["midi_events"]
        self.assertEqual(len(evs), 2)
        self.assertEqual([e["n"] for e in evs], [69, 72])
        self.assertEqual(evs[0]["bar"], 1)
        self.assertAlmostEqual(evs[0]["b"], 1.0, places=3)
        self.assertAlmostEqual(evs[1]["b"], 2.5, places=3)

        # Verify undo called track_remove with the real engine track id
        self.assertEqual(calls[3]["args"], {"track_id": "eng-t-7", "confirm": True})

        # Verify persisted state + Basic Pitch toast
        self.assertEqual(res["afterCommit"]["trackId"], "eng-t-7")
        self.assertTrue(res["afterCommit"]["trackReal"])
        self.assertEqual(res["afterCommit"]["clipId"], "eng-reg-42")
        self.assertTrue(res["afterCommit"]["clipReal"])
        self.assertIn("Basic Pitch", res["afterCommit"]["toast"])

        # Verify BBT fallback + built-in toast
        bbt_call = next(c for c in calls if c["tool"] == "midi_note_import_json_to_new_region_bbt")
        self.assertEqual(bbt_call["args"]["trackId"], "eng-t-8")
        self.assertEqual(bbt_call["args"]["startBar"], 2)
        self.assertEqual(bbt_call["args"]["endBar"], 4)
        self.assertEqual(res["afterBbt"]["clipId"], "eng-bbt-9")
        self.assertTrue(res["afterBbt"]["trackReal"])
        self.assertTrue(res["afterBbt"]["clipReal"])
        self.assertRegex(res["afterBbt"]["toast"], r"(?i)built[- ]?in")

        # Verify two-step fallback
        self.assertTrue(any(c["tool"] == "midi_region_add_bbt" for c in calls))
        imp2 = next(c for c in calls if c["tool"] == "midi_note_import_json_into_region")
        self.assertEqual(imp2["args"]["regionId"], "eng-2step-11")
        self.assertEqual(len(imp2["args"]["midi"]["midi_events"]), 2)
        self.assertEqual(res["afterTwoStep"]["clipId"], "eng-2step-11")
        self.assertTrue(res["afterTwoStep"]["trackReal"])
        self.assertTrue(res["afterTwoStep"]["clipReal"])


if __name__ == "__main__":
    unittest.main()
