"""Review 2.1.2 R8 and N12: HypnoDAW Remix's Release Gate judge compares the remix with the song as the session plays
it (every clip at its place, from its trim, for its length, at its track fader plus clip gain and pan; muted tracks and
clips left out), not with the song's files summed at unity from 0 s. Plain path strings still work as before. And the
critic module is always imported under its lock."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

from hypnomix.app import daw_remix as DR
from hypnomix.app import daw_render as DREN

SR = 48000
JS = (Path(DR.__file__).resolve().parent / "daw" / "js" / "remix_mode.js").read_text(encoding="utf-8")
PARTS_JS = (Path(DR.__file__).resolve().parent / "daw" / "js" / "song_parts.js").read_text(encoding="utf-8")


def _write(path: Path, arr: np.ndarray, sr: int = SR) -> str:
    sf.write(str(path), np.asarray(arr, dtype="float32"), sr, subtype="FLOAT")
    return str(path)


def _ramp(dur: float) -> np.ndarray:
    """A stereo file whose every sample says where it is (left = time, right = -time), so placement is checkable."""
    t = (np.arange(int(SR * dur)) + 1) / (SR * dur) * 0.5
    return np.stack([t, -t], 1)


def _voice(dur: float, amp: float) -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    v = sum(np.sin(2 * np.pi * 330.0 * h * t) * 0.85 ** h for h in range(1, 8))
    v = v / np.max(np.abs(v))
    return np.stack([v, v], 1) * amp


def _band(dur: float, amp: float, freqs=(110.0, 220.0, 277.0)) -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    x = sum(np.sin(2 * np.pi * f * t) for f in freqs)
    x = x / np.max(np.abs(x))
    return np.stack([x, x * 0.98], 1) * amp


def _rms_db(x: np.ndarray) -> float:
    return 20.0 * np.log10(float(np.sqrt(np.mean(np.square(np.asarray(x, dtype=np.float64))))) + 1e-12)


class HostLoaderPlacesEachClip(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = Path(self._td.name)
        self.src = _ramp(3.0)
        self.path = _write(self.d / "song.wav", self.src)

    def tearDown(self):
        self._td.cleanup()

    def load(self, entries, n=SR * 4):
        out, _ = DREN._load_and_sum_host_audio(host_audio_paths=entries, host_audio_path=None, sr=SR, target_len=n,
                                               with_lufs=False)
        return out

    def test_plain_strings_still_read_whole_at_unity(self):
        out = self.load([self.path])
        self.assertTrue(np.array_equal(out[: self.src.shape[0]], self.src.astype("float32").astype(np.float64)))
        self.assertFalse(np.any(out[self.src.shape[0]:]))

    def test_track_fader_gain_is_applied(self):
        out = self.load([{"path": self.path, "gain_db": -10.0}])
        ref = self.load([self.path])
        self.assertAlmostEqual(_rms_db(out) - _rms_db(ref), -10.0, places=3)

    def test_a_clip_is_placed_at_its_start(self):
        out = self.load([{"path": self.path, "start_s": 1.0}])
        self.assertFalse(np.any(out[:SR]), "nothing plays before the clip starts")
        np.testing.assert_allclose(out[SR:SR + self.src.shape[0]], self.src, atol=1e-7)

    def test_offset_and_length_are_honoured(self):
        out = self.load([{"path": self.path, "start_s": 0.5, "offset_s": 1.0, "length_s": 0.75}])
        a, b = int(0.5 * SR), int(1.25 * SR)
        self.assertFalse(np.any(out[:a]))
        np.testing.assert_allclose(out[a:b], self.src[SR:SR + (b - a)], atol=1e-7)
        self.assertFalse(np.any(out[b:]), "the clip stops at its length, not at the file's end")

    def test_a_clip_that_starts_before_the_remix_loses_its_front(self):
        out = self.load([{"path": self.path, "start_s": -1.0, "length_s": 1.5}])
        np.testing.assert_allclose(out[: int(0.5 * SR)], self.src[SR:SR + int(0.5 * SR)], atol=1e-7)
        self.assertFalse(np.any(out[int(0.5 * SR):]))

    def test_muted_or_silent_entries_are_left_out(self):
        self.assertIsNone(self.load([{"path": self.path, "muted": True}]))
        self.assertIsNone(self.load([{"path": self.path, "gain_db": -193.0}]))
        both = self.load([self.path, {"path": self.path, "start_s": 0.0, "gain_db": 0.0, "muted": True}])
        self.assertTrue(np.array_equal(both, self.load([self.path])))

    def test_pan_and_a_stereo_pair_of_mono_files(self):
        left = _write(self.d / "song%L.wav", self.src[:, :1])
        right = _write(self.d / "song%R.wav", self.src[:, 1:] * 0.5)
        out = self.load([{"paths": [left, right]}])
        np.testing.assert_allclose(out[: self.src.shape[0], 0], self.src[:, 0], atol=1e-7)
        np.testing.assert_allclose(out[: self.src.shape[0], 1], self.src[:, 1] * 0.5, atol=1e-7)
        hard_right = self.load([{"path": self.path, "pan": 1.0}])
        self.assertFalse(np.any(hard_right[:, 0]), "panned hard right: nothing on the left")
        np.testing.assert_allclose(hard_right[: self.src.shape[0], 1], self.src[:, 1], atol=1e-7)

    def test_a_mono_session_clip_follows_the_engines_minus_3_db_pan_law(self):
        mono = _write(self.d / "vox.wav", self.src[:, :1])
        n = self.src.shape[0]
        centre = self.load([{"path": mono}])
        side_db = 20.0 * np.log10(np.abs(centre[n // 2]) / abs(self.src[n // 2, 0]))
        np.testing.assert_allclose(side_db, [-3.0, -3.0], atol=1e-3)   # centred: each side 3 dB down, as it plays
        left = self.load([{"path": mono, "pan": -1.0}])
        np.testing.assert_allclose(left[:n, 0], self.src[:, 0], atol=1e-7)   # hard left: full level on the left
        self.assertFalse(np.any(left[:, 1]))
        plain = self.load([mono])                                     # a plain path is still read as is
        np.testing.assert_allclose(plain[:n, 0], self.src[:, 0], atol=1e-7)
        np.testing.assert_allclose(plain[:n, 1], self.src[:, 0], atol=1e-7)


class JudgeHearsTheSessionMix(unittest.TestCase):
    """What the gate is given: the vocal and the song as the session plays them."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = Path(self._td.name)
        dur = 6.0
        self.backing = _write(self.d / "Keys.wav", _band(dur, 0.12))
        self.vocal = _write(self.d / "Lead Vocal.wav", _voice(dur, 0.3))
        self.stems = [{"role": "pad", "name": "pad", "path": _write(self.d / "pad.wav", _band(dur, 0.05, (220.0, 330.0)))}]

    def tearDown(self):
        self._td.cleanup()

    def run_judge(self, **kw):
        critic = DR._remix_critic_module()
        seen: dict[str, float] = {}
        real = critic.evaluate_and_recommend_mix

        def capture(set_info, path, config, data):
            if "vocal_db" not in seen:
                vp = data.get("vocal_stem_path")
                seen["vocal_db"] = _rms_db(sf.read(vp, dtype="float32")[0]) if vp else float("-inf")
                seen["mix_db"] = _rms_db(sf.read(path, dtype="float32")[0])
            return real(set_info, path, config, data)

        with mock.patch.object(critic, "evaluate_and_recommend_mix", capture):
            out = DR.judge_remix_mix([dict(s) for s in self.stems], render_mod=DREN, sr=SR, **kw)
        return out, seen

    def test_a_vocal_at_minus_10_db_is_measured_10_db_lower_than_before(self):
        before, seen_before = self.run_judge(host_audio_paths=[self.backing, self.vocal], vocal_paths=[self.vocal])
        now, seen_now = self.run_judge(host_mix=[
            {"path": self.backing, "start_s": 0.0, "length_s": 6.0, "gain_db": 0.0},
            {"path": self.vocal, "start_s": 0.0, "length_s": 6.0, "gain_db": -10.0, "vocal": True},
        ])
        self.assertTrue(before["ran"] and now["ran"], (before, now))
        self.assertAlmostEqual(seen_now["vocal_db"] - seen_before["vocal_db"], -10.0, places=2)
        self.assertEqual(before["reference"], "source_files")
        self.assertIn("without your faders", before["reference_note"])
        self.assertEqual(now["reference"], "session_mix")
        self.assertIn("at their faders, without their effects", now["reference_note"])

    def test_an_approved_lesson_moves_where_the_judge_starts(self):
        plain, _ = self.run_judge(host_audio_paths=[self.backing])
        less, _ = self.run_judge(host_audio_paths=[self.backing], taste_fader_db={"pad": -2.0, "drums": 2.0})
        self.assertAlmostEqual(less["fader_start_db"]["pad"] - plain["fader_start_db"]["pad"], -2.0, places=6)
        self.assertNotIn("drums", less["fader_start_db"])

    def test_a_muted_track_is_left_out_of_the_song(self):
        loud = _write(self.d / "Loud Synth.wav", _band(6.0, 0.6, (440.0, 880.0)))
        base = [{"path": self.backing, "gain_db": 0.0}, {"path": self.vocal, "gain_db": 0.0, "vocal": True}]
        _, without = self.run_judge(host_mix=base)
        _, muted = self.run_judge(host_mix=base + [{"path": loud, "gain_db": 0.0, "muted": True}])
        _, heard = self.run_judge(host_mix=base + [{"path": loud, "gain_db": 0.0}])
        self.assertAlmostEqual(muted["mix_db"], without["mix_db"], places=4)
        self.assertGreater(heard["mix_db"], without["mix_db"] + 3.0)

    def test_render_passes_the_session_mix_to_the_judge(self):
        got: dict = {}

        def fake(stems_list, **kw):
            got.update(kw)
            return {"ran": False, "reason": "test"}

        mix = [{"path": self.backing, "start_s": 0.0, "gain_db": -3.0}]
        with mock.patch.object(DR, "judge_remix_mix", fake):
            DR.render_blended_stems({
                "genre": "dubstep", "bpm": 120.0, "bars": 2, "sr": SR, "render_engine": "dsp",
                "out_dir": str(self.d / "stems"), "host_audio_paths": [self.backing], "host_mix": mix,
                "add_to_session_scenes": False, "generate_sample_pads": False,
            })
        self.assertEqual(got.get("host_mix"), mix)


class PanelSendsTheSessionMix(unittest.TestCase):
    def _node(self, script: str) -> str:
        node = shutil.which("node")
        if not node:
            self.skipTest("node required")
        out = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8",
                             timeout=_timeouts.scaled(60))
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.strip()

    def test_every_heard_clip_with_its_place_trim_and_levels(self):
        script = r"""
const window = {}, HX = window.HX = { mcp: { connected: true, call: async (tool, a) => {
  if (a.regionId === 'r3') return { sourceFiles: ['/s/v%L.wav', '/s/v%R.wav'], sourceStartSamples: 24000, startSample: 96000, lengthSamples: 48000 };
  if (a.regionId === 'r5') throw new Error('gone');
  return {};
} } };
""" + PARTS_JS + r"""
const tracks = [
  { id: 't1', name: 'Keys', faderDb: -6, pan: -0.5, clips: [
      { id: 'r1', kind: 'audio', real: true, sourcePath: '/s/keys.wav', pos: 0, lenS: 96000, gainDb: 2, start: 0, len: 4 },
      { id: 'r2', kind: 'audio', real: true, sourcePath: '/s/keys.wav', pos: 192000, lenS: 48000, gainDb: 0, muted: true, start: 8, len: 2 },
      { id: 'r5', kind: 'audio', real: true, sourcePath: '/s/keys2.wav', pos: 240000, lenS: 48000, start: 10, len: 2 } ] },
  { id: 't2', name: 'Lead Vocal', faderDb: -10, clips: [ { id: 'r3', kind: 'audio', real: true, gainDb: -1, pos: 0, lenS: 1, start: 0, len: 1 } ] },
  { id: 't3', name: 'Drums', faderDb: 0, mute: true, clips: [ { id: 'r4', kind: 'audio', real: true, sourcePath: '/s/drums.wav', pos: 0, lenS: 48000 } ] },
  { id: 't4', name: 'Bus', type: 'bus', clips: [] },
  { id: 't5', name: 'R1 · Pad', kind: 'audio', generated: true, clips: [ { id: 'r6', kind: 'audio', sourcePath: '/s/pad.wav', pos: 0, lenS: 48000 } ] },
];
const collectHostMix = () => HX.songParts.clips(tracks, { sr: 48000, bpm: 120, skip: (tr) => !!tr.generated, keep: (tr) => tr.id === 't1' });
(async () => {
  const all = await collectHostMix();
  tracks[1].solo = true;
  const solo = await collectHostMix();
  console.log(JSON.stringify({ all, solo }));
})();
"""
        res = json.loads(self._node(script))
        all_ = res["all"]
        self.assertEqual([e["path"] for e in all_], ["/s/keys.wav", "/s/keys2.wav", "/s/v%L.wav"],
                         "the muted clip and the muted track are left out; every other clip is sent")
        keys = all_[0]
        self.assertEqual((keys["start_s"], keys["length_s"], keys["offset_s"], keys["gain_db"], keys["pan"], keys["vocal"]),
                         (0, 2, 0, -4, -0.5, False))
        self.assertEqual([(e["track"], e["name"], e.get("keep")) for e in all_],
                         [("t1", "Keys", True), ("t1", "Keys", True), ("t2", "Lead Vocal", None)])
        self.assertEqual(all_[1]["start_s"], 5, "a clip the engine can't describe keeps the page's own place")
        vox = all_[2]
        self.assertEqual(vox["paths"], ["/s/v%L.wav", "/s/v%R.wav"])
        self.assertEqual((vox["start_s"], vox["offset_s"], vox["length_s"], vox["gain_db"], vox["vocal"]),
                         (2, 0.5, 1, -11, True), "the engine's place, trim and length win; fader plus clip gain")
        self.assertEqual([e["path"] for e in res["solo"]], ["/s/v%L.wav"], "a solo leaves the other tracks out")

    def test_the_render_request_carries_it_and_the_note_names_the_reference(self):
        self.assertIn("host_mix: Array.isArray(sources.host_mix)", JS)
        start = JS.index("  const GATE_PLAIN = {")
        end = JS.index("  async function generateAndAddRemix() {")
        script = JS[start:end] + r"""
console.log(JSON.stringify(remixGateNote({ran: true, verdict: 'review', failed_checks: [9], fader_db: {pad: -6.5},
  fader_start_db: {pad: -6.5}, reference_note: 'Compared with your tracks at their faders, without their effects.'})));"""
        self.assertTrue(json.loads(self._node(script)).endswith("at their faders, without their effects."))


class CriticImportIsAlwaysLocked(unittest.TestCase):
    def test_a_module_in_sys_modules_is_not_taken_while_another_thread_imports(self):
        name = "hypnomix.app.hypnoremix_m4l.hypnoremix_server"
        real = DR._remix_critic_module()
        half = types.ModuleType(name)                    # what another thread's import has put there so far
        got: list = []
        DR._CRITIC_IMPORT_LOCK.acquire()
        try:
            with mock.patch.dict(sys.modules, {name: half}):
                t = threading.Thread(target=lambda: got.append(DR._remix_critic_module()), daemon=True)
                t.start()
                t.join(0.5)
                self.assertEqual(got, [], "it must wait for the import under way, not take the half-made module")
                sys.modules[name] = real                 # the other thread's import finishes
        finally:
            DR._CRITIC_IMPORT_LOCK.release()
        t.join(_timeouts.scaled(10))
        self.assertEqual(len(got), 1)
        self.assertTrue(hasattr(got[0], "evaluate_and_recommend_mix"))


if __name__ == "__main__":
    unittest.main()
