"""Unit tests for the Ableton Live 12 style Live CPU & Disk Overload Meter (#cpuMeter, HX.cpuMeter)."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


class DawCpuMeterStatic(unittest.TestCase):
    def test_index_has_cpu_meter_markup_and_script(self):
        html = read("index.html")
        for needle in (
            'id="cpuMeter"',
            'id="cpuBar"',
            'id="cpuPct"',
            'id="cpuDisk"',
            '<script src="js/cpu_meter.js"></script>',
        ):
            self.assertIn(needle, html)
        self.assertLess(
            html.index('js/cpu_meter.js'),
            html.index('js/app.js'),
            "cpu_meter.js must load before app.js",
        )

    def test_css_has_thresholds_and_disk_overload_styles(self):
        css = read("css/app.css")
        for needle in (
            '.cpu[data-level="warn"]',
            '.cpu[data-level="high"]',
            ".cpu-pct",
            ".cpu-disk",
            ".cpu-disk.overload",
        ):
            self.assertIn(needle, css)


class DawCpuMeterRuntime(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is required for JS runtime tests")
    def test_thresholds_overload_latch_clear_stream_poll_and_demo(self):
        js_path = ROOT / "js/cpu_meter.js"
        harness = r"""
const fs = require('fs');
const vm = require('vm');

function makeEl(id) {
  const classes = new Set();
  const attrs = {};
  const listeners = {};
  return {
    id,
    dataset: {},
    style: {},
    textContent: '',
    title: '',
    classList: {
      toggle(c, force) {
        if (force === undefined) {
          if (classes.has(c)) { classes.delete(c); return false; }
          classes.add(c); return true;
        }
        if (force) classes.add(c); else classes.delete(c);
        return !!force;
      },
      contains(c) { return classes.has(c); },
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k]; },
    addEventListener(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
    click() { (listeners.click || []).forEach((fn) => fn({ stopPropagation() {} })); },
  };
}

const els = {
  '#cpuMeter': makeEl('cpuMeter'),
  '#cpuBar': makeEl('cpuBar'),
  '#cpuPct': makeEl('cpuPct'),
  '#cpuDisk': makeEl('cpuDisk'),
};

const bus = {};
let frameCb = null;
const mcpCalls = [];

const sandbox = {
  console,
  performance: { now: () => 10000 },
  setInterval: () => 1,
  clearInterval: () => {},
  document: {
    readyState: 'complete',
    addEventListener() {},
  },
  window: {},
};
sandbox.window = sandbox;
sandbox.HX = {
  $: (sel) => els[sel] || null,
  on(ev, fn) { (bus[ev] = bus[ev] || []).push(fn); },
  emit(ev, payload) { (bus[ev] || []).forEach((fn) => fn(payload)); },
  onFrame(fn) { frameCb = fn; },
  store: { transport: { playing: true } },
  mcp: {
    connected: false,
    has: (name) => name === 'engine_get_latency' || name === 'session_get_info',
    call: async (name) => {
      mcpCalls.push(name);
      if (name === 'engine_get_latency') return { dspLoad: 68, xruns: 2 };
      return {};
    },
  },
  api: { inApp: false },
};

vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);
const cm = sandbox.HX.cpuMeter;

(async () => {
  const out = {};
  out.levels = [
    cm.levelFor(-5),
    cm.levelFor(0),
    cm.levelFor(59.9),
    cm.levelFor(60),
    cm.levelFor(84.9),
    cm.levelFor(85),
    cm.levelFor(120),
  ];

  cm.setHigh(70);
  out.levels70 = [cm.levelFor(44), cm.levelFor(45), cm.levelFor(69), cm.levelFor(70)];
  cm.setHigh('nonsense');
  out.levelsKept = cm.levelFor(70);
  cm.setHigh(85);

  // Demo mode frame step
  frameCb(1, 0.016, 1000);
  out.demoPct = cm.state().pct;
  out.demoMode = cm.state().mode;

  // dspLoad is a percent + meter-frame
  sandbox.HX.mcp.connected = true;
  sandbox.HX.emit('meter-frame', { dspLoad: 42, xruns: 0 });
  out.streamNormal = {
    pct: els['#cpuPct'].textContent,
    bar: els['#cpuBar'].style.width,
    level: els['#cpuMeter'].dataset.level,
    overload: els['#cpuDisk'].classList.contains('overload'),
  };

  // High threshold + diskOverload latch
  cm.ingest({ cpuPct: 91, diskOverload: true }, 'stream');
  out.highLatched = {
    pct: els['#cpuPct'].textContent,
    level: els['#cpuMeter'].dataset.level,
    overload: els['#cpuDisk'].classList.contains('overload'),
    ariaPressed: els['#cpuDisk'].getAttribute('aria-pressed'),
  };

  // Clear on click
  els['#cpuDisk'].click();
  out.afterClear = {
    overload: els['#cpuDisk'].classList.contains('overload'),
    ariaPressed: els['#cpuDisk'].getAttribute('aria-pressed'),
  };

  // Poll engine_get_latency when stream is stale
  sandbox.performance.now = () => 20000;
  await cm.poll();
  out.afterPoll = {
    calls: mcpCalls,
    pct: els['#cpuPct'].textContent,
    level: els['#cpuMeter'].dataset.level,
    overload: els['#cpuDisk'].classList.contains('overload'),
  };

  // Clear again, same xrun count should not re-latch
  els['#cpuDisk'].click();
  cm.ingest({ dspLoad: 25, xruns: 2 }, 'stream');
  out.sameXrunsNoRelatch = els['#cpuDisk'].classList.contains('overload');

  console.log(JSON.stringify(out));
})();
"""
        proc = subprocess.run(
            ["node", "-e", harness, str(js_path)],
            check=True,
            capture_output=True,
            text=True, encoding="utf-8", timeout=_timeouts.scaled(120),
        )
        data = json.loads(proc.stdout)
        self.assertEqual(data["levels70"], ["normal", "warn", "warn", "high"])      # Settings: High CPU Warning Threshold
        self.assertEqual(data["levelsKept"], "high")
        self.assertEqual(
            data["levels"],
            ["normal", "normal", "normal", "warn", "warn", "high", "high"],
        )
        self.assertEqual(data["demoMode"], "demo")
        self.assertGreaterEqual(data["demoPct"], 1)
        self.assertLessEqual(data["demoPct"], 35)
        self.assertEqual(
            data["streamNormal"],
            {"pct": "42%", "bar": "42%", "level": "normal", "overload": False},
        )
        self.assertEqual(
            data["highLatched"],
            {"pct": "91%", "level": "high", "overload": True, "ariaPressed": "true"},
        )
        self.assertEqual(
            data["afterClear"],
            {"overload": False, "ariaPressed": "false"},
        )
        self.assertIn("engine_get_latency", data["afterPoll"]["calls"])
        self.assertEqual(data["afterPoll"]["pct"], "68%")
        self.assertEqual(data["afterPoll"]["level"], "warn")
        self.assertTrue(data["afterPoll"]["overload"])
        self.assertFalse(data["sameXrunsNoRelatch"])


if __name__ == "__main__":
    unittest.main()
