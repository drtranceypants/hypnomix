"""Tests for PhaseIt v1.0 tempomap integration, DAW Tempo Map API pass-through,
extras metadata, and Producer Style-DNA Studio UI drawer.

No sound, no network, isolated temporary directories.
"""
from __future__ import annotations

import contextlib
import io
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix import extras as X
from hypnomix.app import daw_tempo_map as DTM
from hypnomix.session import phaseit_grid as PG
from hypnomix.session import tempomap as TM
from tests import _pagejs, _timeouts

ROOT = Path(__file__).resolve().parents[1]
STYLE_DNA_JS = ROOT / "hypnomix" / "app" / "daw" / "js" / "style_dna_panel.js"
STYLE_DNA_CSS = ROOT / "hypnomix" / "app" / "daw" / "css" / "style_dna_panel.css"


def _write_click_wav(path: Path, bpm: float = 120.0, dur_s: float = 10.0, sr: int = 22050) -> Path:
    """Synthesize a crisp rhythmic WAV (no playback, offline file only)."""
    n = int(round(dur_s * sr))
    y = np.zeros(n, dtype=np.float32)
    step = 60.0 / bpm
    t_cur = 0.0
    beat_i = 0
    while t_cur < dur_s - 0.1:
        i0 = int(round(t_cur * sr))
        L = min(int(0.08 * sr), n - i0)
        if L > 0:
            tt = np.arange(L, dtype=np.float32) / sr
            freq = 90.0 if (beat_i % 4 == 0) else 220.0
            amp = 0.85 if (beat_i % 4 == 0) else 0.55
            y[i0:i0 + L] += amp * np.sin(2.0 * math.pi * freq * tt) * np.exp(-tt * 28.0)
        t_cur += step
        beat_i += 1
    sf.write(str(path), y, sr, subtype="PCM_16")
    return path


def _make_phaseit_grid(bpm: float, meter: int, n_bars: int = 4) -> PG.PhaseItGrid:
    """Build a synthetic PhaseItGrid for odd or standard meters (e.g. 5/4 or 7/8)."""
    ibi = 60.0 / bpm
    beats = [round(0.25 + i * ibi, 4) for i in range(n_bars * meter)]
    downbeats = [beats[i * meter] for i in range(n_bars)]
    bar_bpms = [round(bpm, 2) for _ in range(max(1, n_bars - 1))]
    return PG.PhaseItGrid(
        beats=beats,
        downbeats=downbeats,
        bpm_median=round(bpm, 2),
        bar_bpms=bar_bpms,
        meter=meter,
        meter_confidence=0.96,
        backend="phaseit",
        notes=[f"synthetic_{meter}_grid"],
    )


class TestPhaseItTempomapIntegration(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="hx-t1-phaseit-")
        self.td = Path(self._td.name)
        self.wav = _write_click_wav(self.td / "groove.wav", bpm=120.0, dur_s=10.0)

    def tearDown(self):
        DTM.clear_cache()
        self._td.cleanup()

    def test_phaseit_backend_odd_meters_5_4_and_7_8(self):
        for bpm, meter_int, expected_meter_str, expected_tuple in (
            (116.0, 5, "5/4", (5, 4)),
            (144.0, 7, "7/8", (7, 8)),
        ):
            with self.subTest(meter=expected_meter_str):
                fake_grid = _make_phaseit_grid(bpm=bpm, meter=meter_int, n_bars=4)
                expected_qpm = bpm * (4.0 / expected_tuple[1])
                with mock.patch.object(PG, "analyze_audio", return_value=fake_grid) as m_an:
                    res_m = TM.detect_tempo_map(self.wav, backend="phaseit")
                m_an.assert_called_once()
                self.assertEqual(res_m["backend"], "phaseit")
                self.assertEqual(res_m["meter"], expected_meter_str)
                self.assertEqual(res_m["meter_tuple"], expected_tuple)
                self.assertEqual(res_m["bpb"], meter_int)
                self.assertAlmostEqual(res_m["bpm"], expected_qpm, places=2)
                self.assertEqual(len(res_m["beats"]), 4 * meter_int)
                self.assertEqual(len(res_m["downbeats"]), 4)
                self.assertEqual(len(res_m["bar_bpms"]), 4)
                for b_bpm in res_m["bar_bpms"]:
                    self.assertAlmostEqual(b_bpm, expected_qpm, delta=0.5)

                tmap = res_m["map"]
                self.assertEqual(tmap["backend"], "phaseit")
                self.assertEqual(tmap["meter"], expected_meter_str)
                self.assertEqual(tmap["meters"][0]["num"], expected_tuple[0])
                self.assertEqual(tmap["meters"][0]["den"], expected_tuple[1])
                self.assertEqual(len(tmap["downbeats"]), 4)
                self.assertEqual(len(tmap["bar_bpms"]), 4)
                json.dumps(tmap, allow_nan=False)

    def test_phaseit_non_steady_7_8_quarter_note_bpm_no_double_jump_and_nan_guards(self):
        from hypnomix.session import tempo_grid as TG

        # Non-steady 7/8 with eighth-note rates 220, 236, 250 -> 110, 118, 125 QPM
        beats = []
        downs = []
        t = 0.0
        for eighth_bpm in (220.0, 236.0, 250.0, 240.0):
            downs.append(round(t, 4))
            ibi = 60.0 / eighth_bpm
            for _ in range(7):
                beats.append(round(t, 4))
                t += ibi
        grid = PG.PhaseItGrid(
            beats=beats,
            downbeats=downs,
            bpm_median=236.0,
            bar_bpms=[220.0, 236.0, 250.0],
            meter=7,
            meter_confidence=float("nan"),
            backend="phaseit",
            notes=[],
        )
        res = TM.phaseit_grid_to_tempomap(grid, duration=float("inf"), bpb=0)
        tmap = res["map"]
        # JSON must be strictly finite (no NaN / Inf)
        json.dumps(tmap, allow_nan=False)
        self.assertAlmostEqual(res["bpm"], 118.0, delta=1.0)
        for b in tmap["bars"]:
            self.assertLess(b["bpm"], 140.0)
            self.assertGreater(b["bpm"], 100.0)
        built = TG.build(tmap)
        for pt in built["points"]:
            self.assertLess(pt["bpm"], 140.0, built["points"])
            self.assertGreater(pt["bpm"], 100.0, built["points"])

    def test_phaseit_backend_cli_writes_json_with_odd_meter(self):
        out_json = self.td / "out_7_8.json"
        fake_grid = _make_phaseit_grid(bpm=138.0, meter=7, n_bars=4)
        buf = io.StringIO()
        with mock.patch.object(PG, "analyze_audio", return_value=fake_grid), contextlib.redirect_stdout(buf):
            rc = TM.main([str(self.wav), "--backend", "phaseit", "--json", str(out_json)])
        self.assertEqual(rc, 0)
        self.assertIn("meter: 7/8", buf.getvalue())
        payload = json.loads(out_json.read_text(encoding="utf-8"))
        self.assertEqual(payload["backend"], "phaseit")
        self.assertEqual(payload["meter"], "7/8")
        self.assertAlmostEqual(payload["bpm"], 69.0, places=2)
        self.assertEqual(payload["meters"][0]["num"], 7)
        self.assertEqual(payload["meters"][0]["den"], 8)

    def test_phaseit_backend_raises_clear_runtime_error_without_silent_download(self):
        with mock.patch.dict(sys.modules, {"onnxruntime": None}), \
                mock.patch.object(PG.urllib.request, "urlopen", side_effect=AssertionError("must never auto-download")):
            with self.assertRaises(RuntimeError) as ctx:
                TM.detect_tempo_map(self.wav, backend="phaseit")
            self.assertIn("onnxruntime", str(ctx.exception))

    def test_dsp_backend_runs_existing_path_unchanged(self):
        with mock.patch.object(PG, "analyze_audio", side_effect=AssertionError("phaseit must not run for dsp")):
            res_m = TM.detect_tempo_map(self.wav, backend="dsp")
        self.assertEqual(res_m["backend"], "dsp")
        self.assertEqual(res_m["map"]["backend"], "dsp")
        self.assertAlmostEqual(res_m["bpm"], 120.0, delta=2.0)

    def test_auto_backend_default_and_opt_in_with_honest_fallback(self):
        # Default auto (no opt-in): runs DSP without invoking PhaseIt
        with mock.patch.object(PG, "analyze_audio", side_effect=AssertionError("auto without opt-in must not run phaseit")):
            res_default = TM.detect_tempo_map(self.wav, backend="auto")
        self.assertEqual(res_default["backend"], "dsp")

        # Auto with opt-in and ready PhaseIt: runs PhaseIt
        fake_grid = _make_phaseit_grid(bpm=125.0, meter=5, n_bars=4)
        with mock.patch.object(PG, "phaseit_available", return_value={"ready": True}), \
                mock.patch.object(PG, "analyze_audio", return_value=fake_grid):
            res_opt = TM.detect_tempo_map(self.wav, backend="auto", phaseit_opt_in=True)
        self.assertEqual(res_opt["backend"], "phaseit")
        self.assertEqual(res_opt["meter"], "5/4")

        # Auto with opt-in when PhaseIt fails: falls back cleanly and honestly to DSP
        with mock.patch.object(PG, "phaseit_available", return_value={"ready": True}), \
                mock.patch.object(PG, "analyze_audio", side_effect=RuntimeError("corrupt onnx weights")), \
                self.assertLogs(TM._LOG, level="WARNING") as log_cm:
            res_fb = TM.detect_tempo_map(self.wav, backend="auto", phaseit_opt_in=True)
        self.assertTrue(any("corrupt onnx weights" in line for line in log_cm.output))
        self.assertEqual(res_fb["backend"], "dsp")
        self.assertIn("fallback_reason", res_fb)
        self.assertIn("corrupt onnx weights", res_fb["fallback_reason"])
        self.assertTrue(any("fell back to built-in DSP" in r for r in res_fb["map"]["reasons"]))

        # Invalid backend raises ValueError
        with self.assertRaises(ValueError):
            TM.detect_tempo_map(self.wav, backend="unknown_engine")


class TestDawTempoMapPhaseItPassThrough(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="hx-t1-daw-api-")
        self.td = Path(self._td.name)
        self.wav = _write_click_wav(self.td / "session_drums.wav", bpm=120.0, dur_s=10.0)
        DTM.clear_cache()

    def tearDown(self):
        DTM.clear_cache()
        self._td.cleanup()

    def test_phaseit_status_helper_and_route(self):
        fake_st = {
            "ready": True,
            "onnxruntime": True,
            "model_present": True,
            "model_path": "/tmp/phaseit.onnx",
            "model_bytes": PG.PHASEIT_ONNX_BYTES,
            "license": "Apache-2.0",
        }
        with mock.patch.object(PG, "phaseit_available", return_value=fake_st), \
                mock.patch.object(PG.urllib.request, "urlopen", side_effect=AssertionError("zero network")):
            st = DTM.phaseit_status()
            code, route_st = DTM.handle("GET", "/api/daw/tempo-map/phaseit/status")
        self.assertTrue(st["ok"])
        self.assertTrue(st["ready"])
        self.assertTrue(st["available"])
        self.assertEqual(code, 200)
        self.assertEqual(route_st["license"], "Apache-2.0")

    def test_analyze_and_first_file_pass_through_phaseit_odd_meter(self):
        fake_grid = _make_phaseit_grid(bpm=132.0, meter=7, n_bars=4)
        with mock.patch.object(PG, "analyze_audio", return_value=fake_grid):
            code, analyzed = DTM.handle("POST", "/api/daw/tempo-map/analyze", {
                "path": str(self.wav),
                "backend": "phaseit",
            })
            code_ff, first = DTM.handle("POST", "/api/daw/tempo-map/first-file", {
                "path": str(self.wav),
                "backend": "phaseit",
            })
        self.assertEqual(code, 200, analyzed)
        self.assertEqual(analyzed["backend"], "phaseit")
        self.assertEqual(analyzed["meter"], [7, 8])
        self.assertAlmostEqual(analyzed["bpm"], 66.0, delta=0.5)
        self.assertEqual(len(analyzed["downbeats"]), 4)
        self.assertEqual(len(analyzed["bar_bpms"]), 4)
        self.assertTrue(any(m["divisions_per_bar"] == 7 and m["note_value"] == 8 for m in analyzed["engine_meters"]))

        self.assertEqual(code_ff, 200, first)
        self.assertEqual(first["backend"], "phaseit")
        self.assertEqual(first["meter"], [7, 8])

    def test_analyze_phaseit_missing_runtime_surfaces_clear_400_error(self):
        with mock.patch.dict(sys.modules, {"onnxruntime": None}), \
                mock.patch.object(PG.urllib.request, "urlopen", side_effect=AssertionError("zero network")):
            code, payload = DTM.handle("POST", "/api/daw/tempo-map/analyze", {
                "path": str(self.wav),
                "backend": "phaseit",
            })
        self.assertEqual(code, 400)
        self.assertIn("onnxruntime", payload["error"])
        self.assertNotIn("that audio file could not be read", payload["error"])

    def test_analyze_dsp_backend_preserves_default_behavior(self):
        with mock.patch.object(PG, "analyze_audio", side_effect=AssertionError("must not call phaseit")):
            code, analyzed = DTM.handle("POST", "/api/daw/tempo-map/analyze", {
                "path": str(self.wav),
                "backend": "dsp",
            })
        self.assertEqual(code, 200, analyzed)
        self.assertEqual(analyzed["backend"], "dsp")
        self.assertAlmostEqual(analyzed["bpm"], 120.0, delta=2.0)

    def test_extras_phaseit_entry_lists_tempomap_command(self):
        meta = X.EXTRAS["phaseit"]
        self.assertEqual(meta["commands"], ["tempomap"])
        self.assertEqual(meta["modules"], ["onnxruntime"])
        self.assertIn("never auto-downloads", meta["what"])


class TestStyleDnaStudioUI(unittest.TestCase):
    def test_static_hygiene_xss_and_css_contrast_rules(self):
        js_src = STYLE_DNA_JS.read_text(encoding="utf-8")
        css_src = STYLE_DNA_CSS.read_text(encoding="utf-8")

        # Zero HTML injection sinks and zero HX.mcp.call usage
        for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "HX.mcp.call"):
            self.assertNotIn(forbidden, js_src, f"style_dna_panel.js must not contain {forbidden}")

        # Uses real existing routes only
        self.assertIn("/api/daw/phaseit/status", js_src)
        self.assertIn("/api/daw/style-dna/scan", js_src)
        self.assertIn("/api/daw/style-dna/save-profile", js_src)
        self.assertIn("X-Hypnomix", js_src)

        # Solid WCAG AA themes, zero color-mix / backdrop-filter
        self.assertNotIn("color-mix(", css_src)
        self.assertNotIn("backdrop-filter", css_src)
        for theme in ("light", "paper", "high-contrast"):
            self.assertIn(f'[data-theme="{theme}"]', css_src)
        self.assertIn("prefers-reduced-motion", css_src)
        self.assertIn(".hx-sdna", css_src)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_node_syntax_check(self):
        proc = subprocess.run(
            ["node", "--check", str(STYLE_DNA_JS)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=_timeouts.scaled(30),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)

    def test_pagejs_api_surface_and_zero_mcp_calls(self):
        got = _pagejs.run(self, r"""
P.load(['style_dna_panel.js']);
const calls = [];
HX.api = {
  get: async (url) => {
    calls.push(['GET', url]);
    return { ok: true, available: false, ready: false, onnxruntime: false, model_present: false };
  },
  post: async (url, body) => {
    calls.push(['POST', url, body]);
    if (url === '/api/daw/style-dna/scan') {
      return {
        ok: true,
        report: {
          projects_scanned: 3,
          daws: { ableton: 2, flp: 1 },
          bpm_median: 124.0,
          bpm_min: 118.0,
          bpm_max: 128.0,
          top_meters: [['4/4', 2], ['7/8', 1]],
          top_keys: [['A Minor', 2]],
          top_plugins: [['Glow Synth', 3]],
          top_sections: [['Intro', 3], ['Drop', 2]]
        },
        music_md: '# MUSIC.md - Producer\n'
      };
    }
    return { ok: true, path: '/profiles/producer_MUSIC.md', bytes: 22, slug: 'producer' };
  }
};
run(async () => {
  const apiKeys = Object.keys(HX.styleDna).sort();
  await HX.styleDna.open({ folder: '/projects/demo', producerName: 'Nova' });
  const scanRes = await HX.styleDna.scan();
  const saveRes = await HX.styleDna.saveProfile();
  const openBefore = HX.styleDna.state().open;
  HX.styleDna.close();
  const openAfter = HX.styleDna.state().open;
  out({
    apiKeys,
    calls,
    scanOk: !!(scanRes && scanRes.ok),
    saveOk: !!(saveRes && saveRes.ok),
    openBefore,
    openAfter,
    mcpCalls: E.calls.length
  });
});
""")
        for fn_name in ("open", "close", "toggle", "scan", "saveProfile", "refreshPhaseitStatus"):
            self.assertIn(fn_name, got["apiKeys"])
        self.assertTrue(got["scanOk"])
        self.assertTrue(got["saveOk"])
        self.assertTrue(got["openBefore"])
        self.assertFalse(got["openAfter"])
        self.assertEqual(got["mcpCalls"], 0)
        self.assertEqual(got["calls"][0], ["GET", "/api/daw/phaseit/status"])
        self.assertEqual(got["calls"][1][0], "POST")
        self.assertEqual(got["calls"][1][1], "/api/daw/style-dna/scan")
        self.assertEqual(got["calls"][2][0], "POST")
        self.assertEqual(got["calls"][2][1], "/api/daw/style-dna/save-profile")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_dom_rendering_xss_safety_phaseit_badge_and_escape_close(self):
        from tests.test_daw_keys import FAKE_DOM

        body = r"""
var reqs = [];
var phaseitReady = false;
globalThis.HX_TOKEN = 'tok-secret-123';
globalThis.fetch = function (url, opts) {
  reqs.push({ url: url, method: (opts && opts.method) || 'GET', headers: (opts && opts.headers) || {}, body: opts && opts.body });
  if (url === '/api/daw/phaseit/status') {
    return Promise.resolve({
      ok: true,
      status: 200,
      json: function () {
        return Promise.resolve({
          ok: true,
          available: phaseitReady,
          ready: phaseitReady,
          onnxruntime: phaseitReady,
          model_present: phaseitReady,
          license: 'Apache-2.0'
        });
      }
    });
  }
  if (url === '/api/daw/style-dna/scan') {
    return Promise.resolve({
      ok: true,
      status: 200,
      json: function () {
        return Promise.resolve({
          ok: true,
          report: {
            projects_scanned: 4,
            daws: { ableton: 2, reaper: 1, flp: 1 },
            bpm_median: 126.5,
            bpm_min: 118.0,
            bpm_max: 134.0,
            bpm_sweet_spot: [122.0, 128.0],
            avg_track_count: 18.5,
            top_meters: [['4/4', 3], ['5/4', 1]],
            top_keys: [['F Minor', 2]],
            top_plugins: [['<img src=x onerror=1>', 4], ['Warm Verb', 2]],
            top_sections: [['<script>alert(1)</script>', 3], ['Chorus', 2]],
            top_flows: [['Intro -> Build -> Drop', 2]]
          },
          music_md: '# MUSIC.md - <img src=x onerror=1>\n- Median 126.5 BPM\n'
        });
      }
    });
  }
  if (url === '/api/daw/style-dna/save-profile') {
    return Promise.resolve({
      ok: true,
      status: 200,
      json: function () {
        return Promise.resolve({
          ok: true,
          path: '/profiles/nova_MUSIC.md',
          bytes: 58,
          slug: 'nova'
        });
      }
    });
  }
  return Promise.resolve({ ok: false, status: 404, json: function () { return Promise.resolve({ error: 'not found' }); } });
};

function allNodes(rootNode) {
  var list = [];
  (function walk(n) {
    if (!n) return;
    list.push(n);
    var kids = n.kids || n.children || [];
    for (var i = 0; i < kids.length; i++) walk(kids[i]);
  })(rootNode);
  return list;
}

HX.styleDna.open({ folder: '/projects/studio', producerName: 'Nova' }).then(function () {
  var badgeBefore = document.body.querySelector('.hx-sdna-phaseit-badge').textContent;
  phaseitReady = true;
  return HX.styleDna.refreshPhaseitStatus().then(function () {
    var badgeAfter = document.body.querySelector('.hx-sdna-phaseit-badge').textContent;
    return HX.styleDna.scan().then(function () {
      var nodes = allNodes(document.body);
      var imgCount = nodes.filter(function (n) { return String(n.tag || n.tagName || '').toLowerCase() === 'img'; }).length;
      var scriptCount = nodes.filter(function (n) { return String(n.tag || n.tagName || '').toLowerCase() === 'script'; }).length;
      var cardTitles = document.body.querySelectorAll('.hx-sdna-card-title').map(function (n) { return n.textContent; });
      var chipTexts = document.body.querySelectorAll('.hx-sdna-chip').map(function (n) { return n.textContent; });
      var previewText = document.body.querySelector('.hx-sdna-preview').textContent;
      return HX.styleDna.saveProfile().then(function () {
        var statusAfterSave = document.body.querySelector('.hx-sdna-status').textContent;
        (docL.keydown || []).forEach(function (fn) { fn({ key: 'Escape' }); });
        var openAfterEscape = HX.styleDna.state().open;
        HX.styleDna.toggle({ folder: '/projects/studio' });
        var openAfterToggleOn = HX.styleDna.state().open;
        HX.styleDna.toggle();
        var openAfterToggleOff = HX.styleDna.state().open;
        return {
          badgeBefore: badgeBefore,
          badgeAfter: badgeAfter,
          imgCount: imgCount,
          scriptCount: scriptCount,
          cardTitles: cardTitles,
          chipTexts: chipTexts,
          previewText: previewText,
          statusAfterSave: statusAfterSave,
          openAfterEscape: openAfterEscape,
          openAfterToggleOn: openAfterToggleOn,
          openAfterToggleOff: openAfterToggleOff,
          tokensSent: reqs.map(function (r) { return r.headers['X-Hypnomix'] || ''; })
        };
      });
    });
  });
}).then(function (res) {
  console.log(JSON.stringify(res));
}).catch(function (err) {
  console.error(err && err.stack || err);
  process.exit(1);
});
"""
        script = FAKE_DOM + "\n" + STYLE_DNA_JS.read_text(encoding="utf-8") + "\n" + body
        proc = subprocess.run(
            ["node", "-"],
            input=script,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=_timeouts.scaled(30),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
        line = [ln for ln in proc.stdout.splitlines() if ln.startswith("{")][-1]
        got = json.loads(line)

        self.assertEqual(got["badgeBefore"], "Optional Extra — Install in Setup → Extras")
        self.assertEqual(got["badgeAfter"], "Ready")
        # XSS defense: malicious payloads rendered as literal text, ZERO <img> or <script> nodes
        self.assertEqual(got["imgCount"], 0)
        self.assertEqual(got["scriptCount"], 0)
        self.assertIn("<img src=x onerror=1> (4)", got["chipTexts"])
        self.assertIn("<script>alert(1)</script> (3)", got["chipTexts"])
        self.assertIn("<img src=x onerror=1>", got["previewText"])
        # All 6 structured summary cards rendered
        self.assertEqual(
            got["cardTitles"],
            ["DAWs", "Median BPM", "Meters", "Keys", "Signature Plugins", "Common Sections"],
        )
        self.assertIn("nova_MUSIC.md", got["statusAfterSave"])
        self.assertFalse(got["openAfterEscape"])
        self.assertTrue(got["openAfterToggleOn"])
        self.assertFalse(got["openAfterToggleOff"])
        # X-Hypnomix token sent on every fetch request
        self.assertTrue(got["tokensSent"])
        self.assertTrue(all(t == "tok-secret-123" for t in got["tokensSent"]))


if __name__ == "__main__":
    unittest.main()
