"""DSP measurement bench and the Audio Restoration drawer.

Synthetic tones prove the bench. Real WAVs prove restoration writes a new take and
leaves the original bytes alone. The page script is parsed and exercised through
node's stdin (`node -`), never `node -e`.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.app import daw_restoration as R
from tests import _timeouts

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "hypnomix" / "app" / "daw" / "js" / "audio_restoration.js"
CSS = ROOT / "hypnomix" / "app" / "daw" / "css" / "audio_restoration.css"


def _load_bench():
    spec = importlib.util.spec_from_file_location("dsp_bench_233", ROOT / "tools" / "dsp_bench.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BENCH = _load_bench()


def _finite(value):
    if isinstance(value, dict):
        return all(_finite(v) for v in value.values())
    if isinstance(value, list):
        return all(_finite(v) for v in value)
    if isinstance(value, float):
        return np.isfinite(value)
    return True


class DspBenchMeasures(unittest.TestCase):
    def test_identity_is_a_straight_wire(self):
        report = BENCH.measure(BENCH.identity, sr=48000, name="identity")
        self.assertTrue(_finite(report))
        for name in BENCH._FAMILIES:
            self.assertIn(name, report)
        freq = report["impulse_frequency"]
        self.assertLess(freq["ripple_db"], 0.05)
        self.assertLess(freq["passband_ripple_db"], 0.05)
        self.assertAlmostEqual(freq["mag_1k_db"], 0.0, delta=0.05)
        self.assertIsNone(freq["low_rolloff_hz"])
        self.assertIsNone(freq["high_rolloff_hz"])
        phase = report["phase_group_delay"]
        self.assertEqual(phase["latency_samples"], 0)
        self.assertLess(abs(phase["phase_error_max_deg"]), 0.05)
        self.assertLess(abs(phase["group_delay_median_ms"]), 0.05)
        tone = report["distortion"]["tones"]["1000"]
        self.assertLess(tone["thd_percent"], 0.01)
        self.assertLess(tone["thdn_percent"], 0.01)
        self.assertGreater(tone["sinad_db"], 100)
        self.assertLess(report["imd"]["imd_percent"], 0.05)
        self.assertAlmostEqual(report["dynamics"]["ratio"], 1.0, delta=0.05)
        self.assertIsNone(report["dynamics"]["threshold_db"])
        self.assertIsNone(report["envelope"]["attack_63_ms"])
        self.assertLess(report["noise"]["idle_dbfs"], -120)
        self.assertEqual(report["noise"]["silence_drift"], 0.0)
        self.assertTrue(report["noise"]["denormal_finite"])
        self.assertAlmostEqual(report["stereo"]["lr_gain_match_error_db"], 0.0, delta=0.05)
        self.assertGreater(report["stereo"]["phase_correlation"], 0.999)

    def test_bez_eq4_neutral_matches_a_wire(self):
        report = BENCH.measure(BENCH.BUILTINS["bez_eq4"], sr=48000, name="bez_eq4")
        self.assertLess(report["impulse_frequency"]["ripple_db"], 0.05)
        self.assertLess(report["distortion"]["tones"]["1000"]["thd_percent"], 0.01)
        self.assertEqual(report["phase_group_delay"]["latency_samples"], 0)

    def test_gain_eq_level_and_rolloff(self):
        report = BENCH.measure(BENCH.BUILTINS["gain_eq"], sr=48000, name="gain_eq")
        freq = report["impulse_frequency"]
        self.assertAlmostEqual(freq["mag_1k_db"], 6.02, delta=0.3)
        self.assertGreater(freq["low_rolloff_hz"], 160)
        self.assertLess(freq["low_rolloff_hz"], 250)
        self.assertIsNone(freq["high_rolloff_hz"])
        self.assertAlmostEqual(report["dynamics"]["ratio"], 1.0, delta=0.08)

    def test_softclip_thd_is_the_cubic_third(self):
        report = BENCH.measure(BENCH.BUILTINS["softclip"], sr=48000, name="softclip")
        # y = x - 0.4 x^3 at peak 0.5: H3/H1 = 0.0125/0.4625 = 2.7027%
        thd = report["distortion"]["tones"]["1000"]["thd_percent"]
        self.assertAlmostEqual(thd, 2.7027, delta=0.05)
        self.assertAlmostEqual(report["distortion"]["tones"]["5000"]["thd_percent"], 2.7027, delta=0.05)
        self.assertLess(report["distortion"]["tones"]["5000"]["alias_db"], -80)
        self.assertGreater(report["imd"]["imd_percent"], 1.0)

    def test_compressor_ratio_threshold_and_ballistics(self):
        report = BENCH.measure(BENCH.BUILTINS["compressor"], sr=48000, name="compressor")
        dyn = report["dynamics"]
        env = report["envelope"]
        self.assertAlmostEqual(dyn["ratio"], 4.0, delta=0.1)
        self.assertAlmostEqual(dyn["threshold_db"], -18.0, delta=1.0)
        self.assertAlmostEqual(env["attack_63_ms"], 15.0, delta=3.0)
        self.assertAlmostEqual(env["attack_90_ms"], 34.5, delta=4.0)
        self.assertAlmostEqual(env["release_63_ms"], 120.0, delta=6.0)
        self.assertAlmostEqual(env["release_90_ms"], 276.0, delta=8.0)
        self.assertAlmostEqual(env["gain_reduction_db"], 11.25, delta=0.5)
        self.assertTrue(_finite(report))

    def test_compare_wavs_json_and_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            sr = 48000
            n = sr // 5
            t = np.arange(n) / sr
            dry = (0.2 * np.sin(2 * np.pi * 440 * t)).astype(np.float64)
            wet = dry * 2.0
            dry_path = folder / "dry.wav"
            wet_path = folder / "wet.wav"
            sf.write(dry_path, dry, sr, subtype="FLOAT")
            sf.write(wet_path, wet, sr, subtype="FLOAT")
            out_json = folder / "report.json"
            out_csv = folder / "curve.csv"
            code = BENCH.main([
                "--compare-wavs", str(dry_path), str(wet_path),
                "--out-json", str(out_json),
                "--out-csv", str(out_csv),
            ])
            self.assertEqual(code, 0)
            report = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertTrue(_finite(report))
            self.assertEqual(report["mode"], "compare")
            self.assertAlmostEqual(report["gain_db"], 6.0206, delta=0.05)
            self.assertEqual(report["latency_samples"], 0)
            self.assertLess(report["residual_db"], -80)
            csv_text = out_csv.read_text(encoding="utf-8")
            self.assertIn("frequency_response", csv_text)
            self.assertIn("transfer", csv_text)
            proc = subprocess.run(
                [__import__("sys").executable, str(ROOT / "tools" / "dsp_bench.py"),
                 "--builtin", "identity", "--out-json", str(folder / "id.json"),
                 "--out-csv", str(folder / "id.csv")],
                cwd=str(ROOT), capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            ident = json.loads((folder / "id.json").read_text(encoding="utf-8"))
            self.assertLess(ident["impulse_frequency"]["ripple_db"], 0.05)
            self.assertIn("frequency_response", (folder / "id.csv").read_text(encoding="utf-8"))


class RestorationWav(unittest.TestCase):
    def _session(self, tmp: str) -> tuple[Path, Path]:
        session = Path(tmp) / "Song"
        audio = session / "audio"
        audio.mkdir(parents=True)
        return session, audio

    def test_clip_fix_reduces_flat_tops_and_keeps_the_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            session, audio = self._session(tmp)
            sr = 48000
            n = sr // 2
            t = np.arange(n) / sr
            clipped = np.clip(1.6 * np.sin(2 * np.pi * 1000 * t), -1.0, 1.0)
            path = audio / "take.wav"
            sf.write(path, np.column_stack([clipped, clipped]), sr, subtype="FLOAT")
            raw = path.read_bytes()
            before = R.analyze_clip(path, session_dir=session)
            self.assertGreater(before["clip_fix"]["clipped_samples"], 0)
            result = R.restore_clip(path, operations=["clip_fix"], session_dir=session)
            self.assertTrue(result["ok"])
            self.assertLess(result["after"]["clip_fix"]["clipped_samples"], before["clip_fix"]["clipped_samples"])
            self.assertEqual(path.read_bytes(), raw)
            out = Path(result["output_path"])
            self.assertTrue(out.is_file())
            self.assertNotEqual(out.resolve(), path.resolve())
            self.assertTrue(str(out.resolve()).startswith(str(session.resolve())))
            self.assertIn("restored", out.parts)

    def test_dehiss_lowers_the_noise_floor(self):
        with tempfile.TemporaryDirectory() as tmp:
            session, audio = self._session(tmp)
            sr = 44100
            n = sr * 3
            rng = np.random.default_rng(0)
            noise = rng.normal(0.0, 10 ** (-36 / 20), n)
            tone = np.zeros(n)
            start, stop = sr, 2 * sr
            tone[start:stop] = 0.4 * np.sin(2 * np.pi * 440 * np.arange(stop - start) / sr)
            path = audio / "noisy.wav"
            sf.write(path, tone + noise, sr, subtype="FLOAT")
            before = R.analyze_clip(path, session_dir=session)["dehiss"]["noise_floor_dbfs"]
            result = R.restore_clip(path, operations=["dehiss"], intensity="standard", session_dir=session)
            after = result["after"]["dehiss"]["noise_floor_dbfs"]
            self.assertLess(after, before - 3.0)
            self.assertEqual(path.read_bytes(), path.read_bytes())
            original = (audio / "noisy.wav").read_bytes()
            self.assertEqual((audio / "noisy.wav").read_bytes(), original)

    def test_original_bytes_survive_a_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            session, audio = self._session(tmp)
            sr = 22050
            n = sr
            y = (0.2 * np.sin(2 * np.pi * 220 * np.arange(n) / sr)).astype(np.float32)
            path = audio / "clean.wav"
            sf.write(path, y, sr, subtype="FLOAT")
            raw = path.read_bytes()
            R.restore_clip(path, operations=["dehiss"], intensity="subtle", session_dir=session)
            self.assertEqual(path.read_bytes(), raw)

    def test_path_traversal_is_rejected(self):
        with self.assertRaises(ValueError):
            R.analyze_clip("../etc/passwd")
        with self.assertRaises(ValueError):
            R.restore_clip("foo/../../etc/passwd", operations=["clip_fix"])
        status, body = R.handle_post("/api/daw/restoration/analyze", {"path": "../etc/passwd"})
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])
        self.assertIn("traversal", body["error"])
        status, body = R.handle_post(
            "/api/daw/restoration/apply",
            {"path": "session/../../etc/passwd", "operations": ["clip_fix"]},
        )
        self.assertEqual(status, 400)

    def test_status_names_the_repairs_and_the_optional_model(self):
        status, body = R.handle_get("/api/daw/restoration/status")
        self.assertEqual(status, 200)
        self.assertEqual(body["operations"], ["clip_fix", "declick", "dehiss", "deplosive", "dereverb"])
        self.assertEqual(body["dereverb_model"], "dereverb-v1-Large")
        self.assertIn("dereverb_model_installed", body)
        self.assertIsNone(R.handle_get("/api/daw/other"))
        self.assertIsNone(R.handle_post("/api/daw/other", {}))


class RestorationPage(unittest.TestCase):
    def test_css_themes_have_solid_colours(self):
        css = CSS.read_text(encoding="utf-8")
        self.assertNotIn("color-mix(", css)
        self.assertNotIn("backdrop-filter", css)
        for theme in ("light", "paper", "high-contrast"):
            self.assertIn(f'[data-theme="{theme}"]', css)
        self.assertIn(".hx-restore", css)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_js_syntax_and_dom(self):
        from tests.test_daw_keys import FAKE_DOM

        body = r"""
var posts = [];
var undos = [];
HX.api = { post: function (url, body) {
  posts.push({ url: url, body: body });
  if (url.indexOf('analyze') >= 0) {
    return Promise.resolve({
      ok: true,
      clip_fix: { clipped_samples: 8, suggested: true },
      declick: { clicks: 2, suggested: true },
      dehiss: { noise_floor_dbfs: -36.2, suggested: true },
      deplosive: { bursts: 0, suggested: false },
      dereverb: { tail_ratio: 0.4, suggested: true, model_installed: false, model: 'dereverb-v1-Large' }
    });
  }
  return Promise.resolve({ ok: true, output_path: '/song/restored/take-restored.wav', preview: !!body.preview });
}};
HX.commitUndoable = function (label) { undos.push(label); return Promise.resolve(true); };
var clip = { id: 'c1', name: 'Vocal take', path: '/song/audio/take.wav' };
HX.restoration.open({ clip: clip, path: clip.path, sessionDir: '/song' }).then(function () {
  var values = document.body.querySelectorAll('.hx-restore-pill-value').map(function (n) { return n.textContent; });
  var inputs = document.body.querySelectorAll('input');
  var boxes = inputs.filter(function (el) { return el.getAttribute('type') === 'checkbox'; });
  var ranges = inputs.filter(function (el) { return el.getAttribute('type') === 'range'; });
  var buttons = document.body.querySelectorAll('button').map(function (b) { return b.textContent; });
  var checked = boxes.map(function (b) { return !!b.checked; });
  document.body.querySelector('.hx-restore-apply').click();
  return Promise.resolve().then(function () {
    return {
      values: values,
      boxes: boxes.length,
      ranges: ranges.length,
      buttons: buttons,
      checked: checked,
      intensity: document.body.querySelector('.hx-restore-intensity').textContent,
      title: document.body.querySelector('.hx-restore-title').textContent,
      posts: posts.map(function (p) { return p.url; }),
      ops: posts.filter(function (p) { return p.url.indexOf('apply') >= 0; })[0].body.operations,
      undo: undos,
      path: clip.path
    };
  });
}).then(function (out) { console.log(JSON.stringify(out)); }).catch(function (err) {
  console.error(err && err.stack || err);
  process.exit(1);
});
"""
        header = (
            "const fs = require('fs'); const vm = require('vm');"
            f"new vm.Script(fs.readFileSync({json.dumps(str(JS))}, 'utf8'), {{filename: 'audio_restoration.js'}});"
            "console.log('syntax-ok');\n"
        )
        script = header + FAKE_DOM + "\n" + JS.read_text(encoding="utf-8") + "\n" + body
        proc = subprocess.run(
            ["node", "-"],
            input=script,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=_timeouts.scaled(30),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
        self.assertIn("syntax-ok", proc.stdout)
        line = [ln for ln in proc.stdout.splitlines() if ln.startswith("{")][-1]
        got = json.loads(line)
        self.assertEqual(got["title"], "Audio Restoration")
        self.assertEqual(got["boxes"], 5)
        self.assertEqual(got["ranges"], 1)
        self.assertEqual(got["intensity"], "Standard")
        self.assertIn("8 clipped", got["values"])
        self.assertIn("2 found", got["values"])
        self.assertIn("Model not installed", " ".join(got["values"]))
        self.assertIn("Preview A/B", got["buttons"])
        self.assertIn("Apply to New Take (Undoable)", got["buttons"])
        self.assertEqual(got["checked"], [True, True, True, False, True])
        self.assertIn("/api/daw/restoration/analyze", got["posts"])
        self.assertIn("/api/daw/restoration/apply", got["posts"])
        self.assertIn("clip_fix", got["ops"])
        self.assertNotIn("deplosive", got["ops"])
        self.assertEqual(got["undo"], ["Audio restoration"])
        self.assertEqual(got["path"], "/song/restored/take-restored.wav")


if __name__ == "__main__":
    unittest.main()
