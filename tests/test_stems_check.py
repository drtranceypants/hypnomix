"""Tests for hypnomix.session.stemcheck: sum-to-mix null check on synthetic stems."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.core import dsp
from hypnomix.session import stemcheck as SC
from tests import _isolate

SR = 44100
SECONDS = 8.0


def _make_stems(seed=0, seconds=SECONDS, sr=SR):
    rng = np.random.default_rng(seed)
    n = int(seconds * sr)
    t = np.arange(n) / sr
    beat = 0.5
    drums = np.zeros(n)
    for b in range(int(seconds / beat)):
        i = int(b * beat * sr)
        k = int(0.04 * sr)
        if i + k <= n:
            drums[i:i + k] += (0.6 if b % 4 == 0 else 0.3) * np.exp(-np.arange(k) / (0.006 * sr)) * rng.standard_normal(k)
    bass = 0.2 * np.sin(2 * np.pi * 55 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.5 * t) ** 2)
    pad = sum(0.04 * np.sin(2 * np.pi * f * t + p) for f, p in ((220, 0), (277, 1), (330, 2)))
    lead = 0.16 * np.sin(2 * np.pi * 440 * t) * (np.sin(2 * np.pi * 0.25 * t) > -0.3).astype(float)
    mk = lambda x, w: np.stack([x * (1 - w), x * (1 + w)], axis=1)
    st = {
        "Drums": mk(drums, 0.0),
        "Bass": mk(bass, 0.0),
        "Pad": mk(pad, 0.25),
        "Lead": mk(lead, 0.0),
    }
    tot = sum(st.values())
    g = dsp.undb(-4.0 - dsp.true_peak(tot, sr))
    return {k: v * g for k, v in st.items()}


def _write_wavs(folder, st, sr=SR, subtype="PCM_24"):
    folder.mkdir(parents=True, exist_ok=True)
    for k, y in st.items():
        sf.write(str(folder / f"{k}.wav"), y, sr, subtype=subtype)
    return folder


def _run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with mock.patch.object(sys, "argv", ["hypnomix stemcheck"] + [str(a) for a in argv]), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            SC.main()
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
    return code, out.getvalue(), err.getvalue()


class StemCheckTests(unittest.TestCase):

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_exact_stems_null_below_minus_90_db_and_updates_stems_json(self):
        st_dir = _write_wavs(self.root / "stems", _make_stems())
        # Read back 24-bit quantized stems and sum them as the exact mix
        st_read = [sf.read(str(p), always_2d=True)[0] for p in sorted(st_dir.glob("*.wav"))]
        mix = sum(st_read)
        mix_path = self.root / "mix.wav"
        sf.write(str(mix_path), mix, SR, subtype="PCM_24")
        (st_dir / "stems.json").write_text(json.dumps({"daw": "Demo", "stems": ["Drums", "Bass", "Pad", "Lead"]}), encoding="utf-8")

        res = SC.check_stems(st_dir, mix_path, bpm=120)
        self.assertEqual(res["verdict"], "add up")
        self.assertTrue(res["adds_up"])
        self.assertEqual(res["cause"], "none")
        self.assertLess(res["residual_db"], -90.0)
        self.assertTrue(len(res["sections"]) >= 1)
        for s in res["sections"]:
            self.assertLess(s["residual_db"], -90.0)

        saved = json.loads((st_dir / "stems.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["daw"], "Demo")
        self.assertEqual(saved["null_check"]["verdict"], "add up")

    def test_missing_stem_detected(self):
        st = _make_stems()
        st_dir = _write_wavs(self.root / "stems", {k: v for k, v in st.items() if k != "Lead"})
        mix = sum(st.values())
        mix_path = self.root / "mix.wav"
        sf.write(str(mix_path), mix, SR, subtype="PCM_24")

        res = SC.check_stems(st_dir, mix_path, bpm=120)
        self.assertFalse(res["adds_up"])
        self.assertEqual(res["cause"], "missing_stem")
        self.assertGreater(res["residual_db"], -30.0)

    def test_master_limiter_soft_clip_detected(self):
        st = _make_stems()
        st_dir = _write_wavs(self.root / "stems", st)
        tot = sum(st.values())
        # Soft-clip / master limiter on the mix peaks
        thresh = 0.25
        mix = np.where(np.abs(tot) > thresh, np.sign(tot) * (thresh + 0.12 * np.tanh((np.abs(tot) - thresh) / 0.12)), tot)
        mix_path = self.root / "mix.wav"
        sf.write(str(mix_path), mix, SR, subtype="PCM_24")

        res = SC.check_stems(st_dir, mix_path, bpm=120)
        self.assertFalse(res["adds_up"])
        self.assertEqual(res["cause"], "master_chain")

    def test_one_sample_offset_detected(self):
        st_dir = _write_wavs(self.root / "stems", _make_stems())
        st_read = [sf.read(str(p), always_2d=True)[0] for p in sorted(st_dir.glob("*.wav"))]
        tot = sum(st_read)
        # Shift mix later by 1 sample
        mix = np.vstack([np.zeros((1, 2)), tot[:-1]])
        mix_path = self.root / "mix.wav"
        sf.write(str(mix_path), mix, SR, subtype="PCM_24")

        res = SC.check_stems(st_dir, mix_path, bpm=120)
        self.assertEqual(res["verdict"], "offset")
        self.assertEqual(res["cause"], "offset")
        self.assertEqual(res["offset_samples"], 1)
        self.assertLess(res["aligned_residual_db"], -90.0)

    def test_sample_rate_mismatch_48k_vs_44k1(self):
        st = _make_stems()
        st_dir = self.root / "stems"
        st_dir.mkdir(parents=True, exist_ok=True)
        for k, y in st.items():
            sr_i = 48000 if k == "Drums" else SR
            sf.write(str(st_dir / f"{k}.wav"), y, sr_i, subtype="PCM_24")
        mix_path = self.root / "mix.wav"
        sf.write(str(mix_path), sum(st.values()), SR, subtype="PCM_24")

        res = SC.check_stems(st_dir, mix_path, bpm=120)
        self.assertEqual(res["verdict"], "no")
        self.assertFalse(res["adds_up"])
        self.assertEqual(res["cause"], "sample_rate")
        self.assertIn("48000", res["text"])
        self.assertIn("44100", res["text"])

    def test_dithered_16bit_stems_detected(self):
        rng = np.random.default_rng(42)
        st = _make_stems()
        st_dir = self.root / "stems"
        st_dir.mkdir(parents=True, exist_ok=True)
        lsb = 1.0 / 32768.0
        for k, y in st.items():
            # TPDF dither before 16-bit write
            dither = (rng.uniform(-1, 1, size=y.shape) + rng.uniform(-1, 1, size=y.shape)) * lsb
            sf.write(str(st_dir / f"{k}.wav"), np.clip(y + dither, -1.0, 1.0), SR, subtype="PCM_16")
        mix_path = self.root / "mix.wav"
        sf.write(str(mix_path), sum(st.values()), SR, subtype="PCM_24")

        res = SC.check_stems(st_dir, mix_path, bpm=120)
        self.assertEqual(res["verdict"], "dither")
        self.assertEqual(res["cause"], "dither")
        self.assertTrue(res["adds_up"])

    def test_separation_fallback_note_in_stems_json(self):
        st = _make_stems()
        st_dir = _write_wavs(self.root / "stems", {k: v for k, v in st.items() if k != "Lead"})
        (st_dir / "stems.json").write_text(json.dumps({"source": "separation"}), encoding="utf-8")
        mix_path = self.root / "mix.wav"
        sf.write(str(mix_path), sum(st.values()), SR, subtype="PCM_24")

        res = SC.check_stems(st_dir, mix_path, bpm=120)
        self.assertTrue(any("source separation" in n for n in res["notes"]))

    def test_cli_json_and_missing_folder_exit_2(self):
        code, out, err = _run_cli([self.root / "nope", "--mix", self.root / "mix.wav"])
        self.assertEqual(code, 2)
        self.assertIn("no such folder", err)

    def test_makeup_gain_then_limiter_is_master_chain(self):
        st = _make_stems()
        st_dir = _write_wavs(self.root / "stems", st)
        tot = sum(st.values())
        mix_path = self.root / "mix.wav"
        sf.write(str(mix_path), np.clip(tot * dsp.undb(6.0), -0.89, 0.89), SR, subtype="PCM_24")
        res = SC.check_stems(st_dir, mix_path, bpm=120, write_json=False)
        self.assertFalse(res["adds_up"])
        self.assertEqual(res["cause"], "master_chain")

    def test_small_leftover_is_nearly_not_a_contradiction(self):
        st = _make_stems()
        st_dir = _write_wavs(self.root / "stems", st)
        tot = sum(st.values())
        rms = float(np.sqrt(np.mean(tot ** 2)))
        mix = tot + np.random.default_rng(3).standard_normal(tot.shape) * rms * dsp.undb(-60.0)
        mix_path = self.root / "mix.wav"
        sf.write(str(mix_path), mix, SR, subtype="FLOAT")
        res = SC.check_stems(st_dir, mix_path, bpm=120, write_json=False)
        self.assertEqual((res["verdict"], res["cause"], res["adds_up"]), ("nearly", "small_difference", False))
        self.assertFalse(any("version" in n.lower() for n in res["notes"]))

    def test_16bit_mix_with_a_quiet_missing_stem_is_not_dither(self):
        st = _make_stems()
        st["Pad"] = st["Pad"] * 0.05
        st_dir = _write_wavs(self.root / "stems", {k: v for k, v in st.items() if k != "Pad"}, subtype="PCM_16")
        mix_path = self.root / "mix.wav"
        sf.write(str(mix_path), sum(st.values()), SR, subtype="PCM_16")
        res = SC.check_stems(st_dir, mix_path, bpm=120, write_json=False)
        self.assertFalse(res["adds_up"])
        self.assertNotEqual(res["cause"], "dither")

    def test_mono_mix_of_stereo_stems_names_channels(self):
        st = _make_stems()
        st_dir = _write_wavs(self.root / "stems", st)
        mix_path = self.root / "mix.wav"
        sf.write(str(mix_path), sum(st.values()).mean(axis=1), SR, subtype="PCM_24")
        res = SC.check_stems(st_dir, mix_path, bpm=120, write_json=False)
        self.assertEqual(res["cause"], "channels")

    def test_broken_inputs_are_refused_in_one_sentence(self):
        st = _make_stems(seconds=2.0)
        st_dir = _write_wavs(self.root / "stems", st)
        mix_path = self.root / "mix.wav"
        mix_path.write_text("not audio", encoding="utf-8")
        code, out, err = _run_cli([st_dir, "--mix", mix_path])
        self.assertEqual(code, 2)
        self.assertIn("can't read mix.wav as audio", err)
        self.assertNotIn("Traceback", err)
        sf.write(str(mix_path), np.zeros((SR, 2)), SR, subtype="PCM_24")
        code, out, err = _run_cli([st_dir, "--mix", mix_path])
        self.assertEqual(code, 2)
        self.assertIn("silent", err)
        sf.write(str(mix_path), sum(st.values()), SR, subtype="PCM_24")
        (st_dir / "Broken.wav").write_text("junk", encoding="utf-8")
        code, out, err = _run_cli([st_dir, "--mix", mix_path])
        self.assertEqual(code, 2)
        self.assertIn("Broken.wav", err)
        (st_dir / "Broken.wav").unlink()
        (st_dir / "stems.json").write_text("[1, 2]", encoding="utf-8")
        code, out, err = _run_cli([st_dir, "--mix", mix_path])
        self.assertEqual(code, 2)
        self.assertIn("JSON object", err)

    @_isolate.POSIX_MODES
    def test_read_only_folder_still_reports(self):
        st = _make_stems(seconds=2.0)
        st_dir = _write_wavs(self.root / "stems", st)
        mix_path = self.root / "mix.wav"
        sf.write(str(mix_path), sum(st.values()), SR, subtype="PCM_24")
        st_dir.chmod(0o555)
        try:
            res = SC.check_stems(st_dir, mix_path)
        finally:
            st_dir.chmod(0o755)
        self.assertFalse(res["stems_json_written"])
        self.assertTrue(any("Could not write stems.json" in n for n in res["notes"]))
        self.assertEqual(sorted(p.name for p in st_dir.iterdir()), sorted(f"{k}.wav" for k in st))


if __name__ == "__main__":
    unittest.main()
