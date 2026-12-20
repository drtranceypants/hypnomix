"""The Review view's spectrum chart (review.js): draws track and mix curves, shades the problem band, and writes
keyboard / screen-reader text naming the strongest band and its level over the mix."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import _jscheck
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "hypnomix" / "app" / "daw" / "js"

STAGE = r"""
var window = globalThis;
function setTimeout() { return 1; } function clearTimeout() {}
function requestAnimationFrame(fn) { fn(); }
var performance = { now: function () { return 0; } };
window.addEventListener = function () {};
var document = {
  addEventListener: function () {},
  querySelector: function () { return null; },
  querySelectorAll: function () { return []; },
  activeElement: { tagName: 'BODY' },
  createElement: function () {
    return { setAttribute: function () {}, append: function () {}, classList: { add: function () {} }, style: {} };
  }
};
"""

BODY = r"""
HX.S = { session: { name: 'Demo', master: { id: 'm', faderDb: 0 }, tracks: [] }, ui: { view: 'review' }, findings: [] };
HX.css = function (k) { return k === '--mono' ? 'monospace' : '#888'; };
HX.mcp = { connected: false, has: function () { return false; } };
HX.api = { inApp: true, get: function () { return Promise.resolve({}); }, post: function () { return Promise.resolve({}); } };

var ops = [];
var fakeCtx = {
  clearRect: function () { ops.push('clear'); },
  beginPath: function () {},
  moveTo: function () {},
  lineTo: function () {},
  stroke: function () { ops.push('stroke'); },
  setLineDash: function () {},
  fillRect: function (x, y, w, h) { ops.push('fillRect:' + Math.round(w)); },
  fillText: function (t) { ops.push('text:' + t); },
  measureText: function (t) { return { width: String(t).length * 6 }; },
  globalAlpha: 1
};
HX.fitCanvas = function () { return fakeCtx; };

var attrs = {};
var cv = {
  isConnected: true,
  clientWidth: 400,
  clientHeight: 120,
  setAttribute: function (k, v) { attrs[k] = v; }
};

var ev = {
  band: [2500, 5000],
  spectrum: {
    freqs: [100, 1000, 4000, 10000],
    curves: [
      { label: 'Lead', values: [-30, -24, -12, -36] },
      { label: 'mix', values: [-28, -22, -18, -34] }
    ]
  }
};

HX.realReview.paintSpectrum(cv, ev);
var summary = HX.realReview.spectrumSummary(ev);
print(JSON.stringify({ aria: attrs['aria-label'] || '', summary: summary, ops: ops }));
"""


class SpectrumChartJS(unittest.TestCase):
    def test_spectrum_chart_draws_and_sets_aria_summary(self):
        cmd = _jscheck.need_runner(self)
        src = STAGE + (JS / "util.js").read_text(encoding="utf-8") + "\n" + (JS / "review.js").read_text(encoding="utf-8") + "\n" + BODY
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "spec.js"
            f.write_text(src, encoding="utf-8")
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertIn("strongest at", out["aria"])
        self.assertIn("6 dB over the mix", out["aria"])
        self.assertIn("2.5 kHz", out["aria"])
        self.assertEqual(out["aria"], out["summary"])
        self.assertIn("text:100", out["ops"])
        self.assertIn("text:1k", out["ops"])
        self.assertIn("text:10k", out["ops"])
        self.assertTrue(any(o.startswith("fillRect:") for o in out["ops"]))
        self.assertGreaterEqual(out["ops"].count("stroke"), 8)


if __name__ == "__main__":
    unittest.main()
