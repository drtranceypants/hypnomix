"""Tests for the Clip-to-Pad Sampler Instrument engine, DAW endpoints, and create presets."""
from __future__ import annotations

import base64
import math
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from hypnomix.app import daw
from hypnomix.create import audio as A, chop, degrade, granulate, pad_sampler as PS
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)


def _make_musical_clip(path: Path, sr: int = 44100, sec: float = 4.0) -> Path:
    """Synthesize a 4-second rhythmic harmonic clip (guitar-like plucks) for deterministic testing."""
    n = int(sr * sec)
    y = np.zeros((n, 2), dtype=np.float32)
    freqs = (220.0, 277.18, 329.63, 440.0, 329.63, 277.18, 246.94, 220.0)
    step = n // len(freqs)
    for i, f in enumerate(freqs):
        s = i * step
        e = min(n, s + step)
        lt = np.arange(e - s, dtype=np.float32) / sr
        env = np.exp(-lt * 5.0) * np.minimum(1.0, lt / 0.005)
        sig = (0.5 * np.sin(2 * math.pi * f * lt) + 0.25 * np.sin(4 * math.pi * f * lt)) * env
        y[s:e, 0] += sig * (0.85 if i % 2 == 0 else 0.65)
        y[s:e, 1] += sig * (0.65 if i % 2 == 0 else 0.85)
    y = A.peak_guard(y, ceiling_db=-2.0, sr=sr).astype(np.float32)
    return A.save(path, y, sr, bits=24, overwrite=True)


class TestPadSampler(unittest.TestCase):
    def test_build_pad_instrument_all_flavors(self):
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            src = _make_musical_clip(tmp_path / "src.wav")
            for flavor in PS.PAD_FLAVORS.keys():
                with self.subTest(flavor=flavor):
                    manifest = PS.build_pad_instrument(
                        src, tmp_path / f"out_{flavor}", flavor=flavor, bpm=120.0, clip_name="Test Guitar"
                    )
                    self.assertIs(manifest["ok"], True)
                    self.assertEqual(manifest["flavor"], flavor)
                    self.assertEqual(len(manifest["pads"]), 16)
                    lines = [ln for ln in manifest["zonesText"].splitlines() if ln.strip()]
                    self.assertEqual(len(lines), 16)

                    for i, pad in enumerate(manifest["pads"]):
                        self.assertEqual(pad["note"], 36 + i)
                        p = Path(pad["path"])
                        self.assertTrue(p.is_file())
                        y, sr = A.load(p, dtype=np.float32)
                        self.assertEqual(sr, 44100)
                        self.assertTrue(np.all(np.isfinite(y)))
                        self.assertGreater(float(np.max(np.abs(y))), 1e-3)
                        self.assertLessEqual(float(np.max(np.abs(y))), 1.0)
                        fields = lines[i].split("|")
                        self.assertEqual(len(fields), 14)
                        self.assertEqual(int(fields[1]), 36 + i)
                        self.assertEqual(int(fields[2]), 36 + i)
                        self.assertEqual(int(fields[3]), 36 + i)

    def test_daw_endpoints_pad_flavors_and_slice_from_path_and_samples(self):
        code, body = daw.handle_get("/api/daw/pad-flavors", {}, "")
        self.assertEqual(code, 200)
        self.assertIs(body["ok"], True)
        ids = {f["id"] for f in body["flavors"]}
        self.assertTrue(
            {"op1-varispeed", "messina-harmony", "cavern-delay", "broken-tape", "micro-stutter", "clean-chops"} <= ids
        )

        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            src = _make_musical_clip(tmp_path / "loop.wav")
            code, res = daw.slice_pad_instrument_post({
                "path": str(src),
                "flavor": "op1-varispeed",
                "bpm": 120.0,
                "clip_name": "Live Loop",
                "session_dir": str(tmp_path),
            })
            self.assertEqual(code, 200)
            self.assertIs(res["ok"], True)
            self.assertEqual(len(res["pads"]), 16)
            self.assertTrue(Path(res["outDir"]).is_dir())

            y, sr = A.load(src, dtype=np.float32)
            code2, res2 = daw.slice_pad_instrument_post({
                "samples": y[:, 0].tolist(),
                "sr": sr,
                "flavor": "messina-harmony",
                "bpm": 120.0,
                "clip_name": "Looper Slot 1",
                "session_dir": str(tmp_path),
            })
            self.assertEqual(code2, 200)
            self.assertIs(res2["ok"], True)
            self.assertEqual(len(res2["pads"]), 16)

            code_bad, _ = daw.slice_pad_instrument_post({"path": str(src), "flavor": "nonexistent"})
            self.assertEqual(code_bad, 400)

            pcm = np.clip(y * 32767.0, -32768, 32767).astype("<i2")
            b64 = base64.b64encode(pcm.tobytes()).decode("ascii")
            code_b64, res_b64 = daw.slice_pad_instrument_post({
                "samples_b64": b64,
                "channels": 2,
                "sr": sr,
                "flavor": "cavern-delay",
                "bpm": 120.0,
                "base_note": 120,
                "clip_name": "Stereo Looper",
            })
            self.assertEqual(code_b64, 200)
            self.assertIs(res_b64["ok"], True)
            self.assertLessEqual(max(p["note"] for p in res_b64["pads"]), 127)

            code_nan, _ = daw.slice_pad_instrument_post({"path": str(src), "bpm": "abc"})
            self.assertEqual(code_nan, 400)
            code_inf, _ = daw.slice_pad_instrument_post({"path": str(src), "bpm": float("inf")})
            self.assertEqual(code_inf, 400)
            code_scalar, _ = daw.slice_pad_instrument_post({"samples": 1.0})
            self.assertEqual(code_scalar, 400)
            code_3d, _ = daw.slice_pad_instrument_post({"samples": [[[0.1]]]})
            self.assertEqual(code_3d, 400)

            silent = np.zeros((sr, 2), dtype=np.float32)
            silent_path = A.save(tmp_path / "silent.wav", silent, sr, bits=24, overwrite=True)
            code_sil, _ = daw.slice_pad_instrument_post({"path": str(silent_path), "flavor": "clean-chops"})
            self.assertEqual(code_sil, 400)

    def test_the_presets_say_what_they_do_and_old_names_still_work(self):
        from hypnomix.create import params as P
        for table, new, old in ((chop, "tape-cuts", "bon-iver-op1"), (chop, "tape-varispeed", "bon-iver-varispeed"),
                                (degrade, "redline-tape", "april-base-redline"), (degrade, "varispeed-reel", "22-over-soon-varispeed"),
                                (granulate, "micro-glitch", "bon-iver-micro-glitch"), (granulate, "prism-cloud", "33-god-prism-cloud")):
            self.assertIn(new, table.PRESETS)
            self.assertNotIn(old, table.PRESETS)
            self.assertEqual(dict(P.resolve({}, table.PARAMS, table.PRESETS, preset=old)),
                             dict(P.resolve({}, table.PARAMS, table.PRESETS, preset=new)))

    def test_no_label_names_an_artist_or_a_song(self):
        app_js = Path(daw.__file__).resolve().parent / "daw" / "js"
        text = "".join((app_js / n).read_text(encoding="utf-8") for n in ("slice_midi.js", "looper_view.js", "review_intake.js"))
        text += Path(PS.__file__).read_text(encoding="utf-8") + repr(PS.list_pad_flavors())
        for name in ("Bon Iver", "Messina", "33 GOD", "dEAThbREasT", "iMi ", "22 Over Soon", "OP-1"):
            self.assertNotIn(name, text)

    def test_js_syntax_slice_midi_and_looper_view(self):
        app_js = Path(daw.__file__).resolve().parent / "daw" / "js"
        for name in ("slice_midi.js", "looper_view.js", "looper_audio.js"):
            r = subprocess.run(["node", "--check", str(app_js / name)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
            self.assertEqual(r.returncode, 0, f"node --check failed on {name}: {r.stderr}")

        # Verify sliceToPadInstrument invokes HX.api.post('/api/daw/slice-pad-instrument') and preserves zonesText
        probe = r"""
const fs = require('fs');
const vm = require('vm');
let postedUrl = null;
let postedBody = null;
const ctx = {
  console, Math, Date, Number, String, Array, Object, Boolean, Promise, JSON, setTimeout, clearTimeout,
  window: {},
  document: { querySelector: () => null, createElement: () => ({ style: {}, classList: { add() {}, toggle() {} }, appendChild() {} }) },
};
ctx.window = ctx;
ctx.HX = {
  S: { session: { tempo: 106, tracks: [] }, ui: { trackId: 't1', clipId: 'c1' } },
  api: {
    inApp: true,
    post: async (url, body) => {
      postedUrl = url;
      postedBody = body;
      return {
        ok: true,
        flavor: body.flavor,
        zonesText: '/tmp/pad0.wav|36|36|36|0|127|0|0|-1.5|0.25|12|0|1|0',
        pads: [{ note: 36, path: '/tmp/pad0.wav', label: 'Pad 1', gainDb: -1.5, pan: 0.25, tuneCents: 12 }],
      };
    },
  },
  toast: () => {},
  log: () => {},
  emit: () => {},
  commit: (label, ops) => {
    for (const op of (ops || [])) {
      if (op && op.param === 'sliceMidiTrack' && op.after) ctx.HX.S.session.tracks.push(op.after);
    }
    return Promise.resolve(true);
  },
  renderArrangeHeaders: () => {},
  arrange: {},
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
(async () => {
  await ctx.HX.sliceMidi.sliceToPadInstrument(
    { id: 't1', name: 'Guitar' },
    { id: 'c1', name: 'Gtr Take', kind: 'audio', path: '/tmp/gtr.wav' },
    'op1-varispeed',
    {}
  );
  if (postedUrl !== '/api/daw/slice-pad-instrument') throw new Error('Wrong URL: ' + postedUrl);
  if (!postedBody || postedBody.flavor !== 'op1-varispeed') throw new Error('Bad body');
  const tr = ctx.HX.S.session.tracks[0];
  if (!tr || !tr.devices || !tr.devices[0]) throw new Error('Track not created');
  console.log('SLICE_RUNTIME_OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = subprocess.run(["node", "-e", probe, str(app_js / "slice_midi.js")], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertIn("SLICE_RUNTIME_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
