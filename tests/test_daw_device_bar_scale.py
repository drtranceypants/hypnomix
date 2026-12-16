"""Regression tests for responsive Device Bar scaling across all devices.

Verifies:
1. CSS rules allow visualizers (.sv-root, .viz, .viz.real), P31 CRT scopes
   (.hx-crt-compact), sampler waveforms (.hx-sampler-panel), and knob grids
   (.params) to stretch to 100% of available .dev-b height with no dead vertical
   gaps, no 168px max-height cap, no 180px max-width clipping on .sv-root tabs,
   and no wrapping knobs underneath visualizers.
2. .sv-stage > .sv-canvas and .hx-crt-canvas are positioned inset: 0 so canvases
   never fight flexbox growth/shrink.
3. All stock visualizers in stock_visualizers.js read parent stage dimensions
   via stageSize(cv, ...) rather than raw cv.clientWidth/cv.clientHeight.
4. Runtime behavioral check (Node): syncDevScale dynamically computes per-card
   --dev-knob, --dev-scale, --dev-col-w, and --eff-rows across skinny (100px),
   compact (150px), normal (230px), and tall (340px) device bars, giving smaller
   1- and 2-row devices proportionally larger knobs than dense 3-row cards when
   vertical room is available, and redrawing _viz, _stockVis, _hxCrtWidget, and
   _samplerRedraw on resize.
"""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import _jscheck
from tests.test_daw_keys import TRACKS, run_js

ROOT = Path(__file__).resolve().parent.parent
DAW = ROOT / "hypnomix" / "app" / "daw"


def read(rel: str) -> str:
    return (DAW / rel).read_text(encoding="utf-8")


class DeviceBarScaleCSS(unittest.TestCase):
    def test_visualizers_and_crt_fill_full_height_without_wrapping(self):
        app_css = read("css/app.css")
        live_css = read("css/live.css")
        sv_css = read("css/stock_visualizers.css")
        hw_css = read("css/hardware_craft.css")

        # .dev keeps its 820px desktop cap so wide devices (Limiter/De-esser) never clip knobs or readouts
        self.assertRegex(app_css, r"\.dev\s*\{[^}]*max-width:\s*min\(820px,\s*100%\);")

        # .dev-b lays visualizers and parameter columns side-by-side without wrapping
        self.assertRegex(app_css, r"\.dev-b\s*\{[^}]*flex-wrap:\s*nowrap;[^}]*align-items:\s*stretch;")

        # Old 168px max-height visualizer cap is gone
        self.assertNotIn("max-height: 168px;", app_css)

        # .sv-root beside knobs has enough width for segmented tabs (Curve | Activity | GR | Peak) and full height
        m = re.search(
            r"\.sv-root:not\(\.sv-expanded\)\s*\{([^}]+)\}",
            app_css,
        )
        self.assertIsNotNone(m, "Missing .sv-root:not(.sv-expanded) rule in app.css")
        body = m.group(1)
        self.assertIn("max-height: none;", body)
        self.assertIn("height: 100%;", body)
        self.assertIn("min-width: 224px;", body)
        self.assertNotIn("max-width: 180px;", body)

        # .params uses column-major CSS Grid filling 100% height in both app.css and live.css
        for label, css in (("app.css", app_css), ("live.css", live_css)):
            self.assertIn("grid-auto-flow: column;", css, label)
            self.assertIn("repeat(var(--eff-rows, var(--dev-rows, 2)), minmax(0, 1fr))", css, label)

        # .pgroup stretches full height instead of height: auto
        self.assertRegex(live_css, r"\.pgroup\s*\{[^}]*height:\s*100%;")

        # .sv-canvas is positioned inset: 0 inside .sv-stage so canvas tracks stage size cleanly
        self.assertRegex(sv_css, r"\.sv-stage\s*\{[^}]*flex:\s*1\s+1\s+0;")
        self.assertRegex(sv_css, r"\.sv-canvas\s*\{[^}]*position:\s*absolute;[^}]*inset:\s*0;")

        # .hx-crt-compact stretches full height without the old 148px max-height cap,
        # while still preserving --dev-scale (and not redefining --dev-scale on :root).
        self.assertRegex(
            hw_css,
            r"\.dev-b\s*>\s*\.hx-crt-widget\.hx-crt-compact\s*\{[^}]*height:\s*100%;[^}]*max-height:\s*none;",
        )
        self.assertRegex(hw_css, r"\.hx-crt-canvas\s*\{[^}]*position:\s*absolute;[^}]*inset:\s*0;")
        self.assertIn("--dev-scale", hw_css)

        # Sampler panel sits side-by-side at full height inside .dev-b
        self.assertIn(".dev-b > .hx-sampler-panel", app_css)

    def test_stock_visualizers_read_stage_dimensions(self):
        sv_js = read("js/stock_visualizers.js")
        self.assertIn("function stageSize(cv, fallbackW, fallbackH)", sv_js)
        # All 9 non-EQ/non-modular canvas draw() loops use stageSize(cv, ...)
        self.assertGreaterEqual(sv_js.count("stageSize(cv,"), 9)
        self.assertNotIn("Math.round(cv.clientWidth || 240)", sv_js)


class DeviceBarScaleBehavior(unittest.TestCase):
    def test_sync_dev_scale_adapts_knobs_and_rows_across_heights(self):
        r = run_js(
            self,
            r"""
var rafQueue = [];
var requestAnimationFrame = function (fn) { rafQueue.push(fn); return rafQueue.length; };
function flushRaf() {
  var q = rafQueue.slice();
  rafQueue.length = 0;
  q.forEach(function (fn) { fn(16); });
}
var devEl = document.createElement('div');
devEl.id = 'devices';
devEl.dataset = {};
devEl.clientHeight = 230;
var devSub = document.createElement('span');
devSub.id = 'devSub';
document.body.append(devEl);

HX.$ = function (s) { return s === '#devices' ? devEl : s === '#devSub' ? devSub : null; };
HX.$$ = function (s, root) { return (root || devEl).querySelectorAll(s); };
HX.clamp = function (v, a, b) { return Math.max(a, Math.min(b, v)); };
HX.fitCanvas = function () {
  return {
    clearRect: function () {}, beginPath: function () {}, moveTo: function () {},
    lineTo: function () {}, stroke: function () {}, fill: function () {},
    closePath: function () {}, fillText: function () {}, setLineDash: function () {},
    strokeRect: function () {}, fillRect: function () {},
  };
};
HX.css = function () { return '#aaa'; };
HX.prefs = { get: function (k, d) { return d; }, set: function () {} };
HX.liveEngine = {};
HX.mcp = { connected: false, tools: [], has: function () { return false; } };
HX.api = { inApp: false };
HX.getUiScaleValue = function () { return 1; };
"""
            + "\n"
            + read("js/store.js")
            + "\n"
            + read("js/mock.js")
            + "\n"
            + read("js/devices.js")
            + "\n"
            + TRACKS
            + r"""
function makeParams(n) {
  var out = [];
  for (var i = 0; i < n; i++) {
    out.push({ n: 'P' + (i + 1), v: 0.5, min: 0, max: 1, unit: '', def: 0.5 });
  }
  return out;
}
HX.S.ui = { bottom: 'devices', trackId: 'a' };
var tr = HX.track('a');
tr.devices = [
  { id: 'd_small', name: 'Utility', kind: 'util', on: true, params: makeParams(3) },
  { id: 'd_med', name: 'Quad', kind: 'dyn', on: true, params: makeParams(4) },
  { id: 'd_dense', name: 'De-esser', kind: 'dyn', on: true, params: makeParams(6) },
];
HX.select('a');
HX.mountDevices();

var chain = devEl.all(function (el) { return el.cls.indexOf('dev-chain') >= 0; })[0];
var cards = chain.all(function (el) { return el.cls.indexOf('dev') >= 0 && el.cls.indexOf('dev-add') < 0; });

var crtSynced = 0, svSynced = 0, smpRedrawn = 0;
cards[0]._hxCrtWidget = { sync: function () { crtSynced++; } };
cards[1]._stockVis = { sync: function () { svSynced++; } };
cards[2]._samplerRedraw = function () { smpRedrawn++; };

function measure(barH) {
  devEl.clientHeight = barH;
  chain.clientHeight = barH - 26;
  devEl._syncDevScale();
  flushRaf();
  var readCard = function (c) {
    var ps = c.all(function (el) { return el.cls.indexOf('params') >= 0; })[0];
    return {
      knob: parseFloat((c.style && c.style['--dev-knob']) || chain.style['--dev-knob']),
      scale: parseFloat((c.style && c.style['--dev-scale']) || chain.style['--dev-scale']),
      effRows: parseInt(ps && ps.style && ps.style['--eff-rows'], 10),
    };
  };
  return {
    density: devEl.dataset.density,
    baseKnob: parseFloat(chain.style['--dev-knob']),
    baseScale: parseFloat(chain.style['--dev-scale']),
    small: readCard(cards[0]),
    med: readCard(cards[1]),
    dense: readCard(cards[2]),
  };
}

var out = {
  skinny: measure(100),
  compact: measure(150),
  normal: measure(230),
  tall: measure(340),
  crtSynced: crtSynced,
  svSynced: svSynced,
  smpRedrawn: smpRedrawn,
};
print(JSON.stringify(out));
""",
            [],
        )

        self.assertEqual(r["skinny"]["density"], "skinny")
        self.assertEqual(r["compact"]["density"], "compact")
        self.assertEqual(r["normal"]["density"], "normal")
        self.assertEqual(r["tall"]["density"], "normal")

        # Knobs and scale grow monotonically with bar height
        self.assertGreater(r["tall"]["baseScale"], r["normal"]["baseScale"])
        self.assertGreater(r["normal"]["baseScale"], r["compact"]["baseScale"])
        self.assertGreater(r["tall"]["med"]["knob"], r["compact"]["med"]["knob"])
        self.assertGreaterEqual(r["tall"]["small"]["knob"], 40)

        # Row counts adapt to parameter count and height:
        # 3-knob stays 1 spacious row; 4-knob stays 2 rows; 6-knob uses 2 rows at compact/normal-short and 3 rows when tall
        self.assertEqual(r["normal"]["small"]["effRows"], 1)
        self.assertEqual(r["normal"]["med"]["effRows"], 2)
        self.assertEqual(r["tall"]["med"]["effRows"], 2)
        self.assertEqual(r["tall"]["dense"]["effRows"], 3)

        # At tall bar height, a 2-row card scales knobs at least as large as a 3-row dense card
        self.assertGreaterEqual(r["tall"]["med"]["knob"], r["tall"]["dense"]["knob"])
        self.assertGreater(r["normal"]["small"]["knob"], r["normal"]["med"]["knob"])

        # Resize triggers redraw on CRT widget, stock visualizer, and sampler waveform
        self.assertEqual(r["crtSynced"], 4)
        self.assertEqual(r["svSynced"], 4)
        self.assertEqual(r["smpRedrawn"], 4)

    def test_device_bar_visualizers_and_knobs_fill_space_in_real_browser(self):
        chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        if not Path(chrome).is_file():
            self.skipTest("Google Chrome is not installed")
        src = (DAW / "index.html").resolve().as_uri()
        harness = """<!doctype html><meta charset="utf-8"><body style="margin:0"><script>
var SRC = __SRC__;
function wait(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
function measure(d) {
  var cards = Array.from(d.querySelectorAll('#devices .dev-chain .dev:not(.dev-add)'));
  return cards.map(function (card) {
    var titleEl = card.querySelector('.dev-t b');
    var body = card.querySelector('.dev-b');
    var bRect = body.getBoundingClientRect();
    var bCs = d.defaultView.getComputedStyle(body);
    var padTop = parseFloat(bCs.paddingTop) || 0;
    var padBot = parseFloat(bCs.paddingBottom) || 0;
    var innerH = Math.max(1, bRect.height - padTop - padBot);
    var visEls = Array.from(body.querySelectorAll(':scope > .sv-root, :scope > .viz, :scope > .hx-crt-compact'));
    var visuals = visEls.map(function (v) {
      var r = v.getBoundingClientRect();
      var bar = v.querySelector('.sv-bar');
      var stage = v.querySelector('.sv-stage');
      var cv = v.querySelector('.sv-canvas') || (v.tagName === 'CANVAS' ? v : v.querySelector('canvas'));
      var stR = stage ? stage.getBoundingClientRect() : null;
      var cvR = cv ? cv.getBoundingClientRect() : null;
      return {
        cls: v.className,
        w: Math.round(r.width * 10) / 10,
        h: Math.round(r.height * 10) / 10,
        top: Math.round((r.top - bRect.top) * 10) / 10,
        fillRatio: Math.round((r.height / innerH) * 1000) / 1000,
        barSw: bar ? bar.scrollWidth : 0,
        barCw: bar ? bar.clientWidth : 0,
        stageFillH: (stR && cvR && stR.height > 0) ? Math.round((cvR.height / stR.height) * 1000) / 1000 : 1,
        stageFillW: (stR && cvR && stR.width > 0) ? Math.round((cvR.width / stR.width) * 1000) / 1000 : 1,
      };
    });
    var pg = body.querySelector(':scope > .pgroup, :scope > .params');
    var pgR = pg ? pg.getBoundingClientRect() : null;
    var params = Array.from(body.querySelectorAll('.param'));
    var clippedBottom = 0;
    var knobSizes = [];
    params.forEach(function (p) {
      var pr = p.getBoundingClientRect();
      if (pr.bottom > bRect.bottom + 2) clippedBottom++;
      var k = p.querySelector('.knob');
      if (k) knobSizes.push(Math.round(k.getBoundingClientRect().width * 10) / 10);
    });
    return {
      title: titleEl ? titleEl.textContent.trim() : '',
      cardW: Math.round(card.getBoundingClientRect().width * 10) / 10,
      innerH: Math.round(innerH * 10) / 10,
      bSw: body.scrollWidth,
      bCw: body.clientWidth,
      pgTop: pgR ? Math.round((pgR.top - bRect.top) * 10) / 10 : null,
      visuals: visuals,
      paramCount: params.length,
      clippedBottom: clippedBottom,
      knobMin: knobSizes.length ? Math.min.apply(null, knobSizes) : 0,
      knobMax: knobSizes.length ? Math.max.apply(null, knobSizes) : 0,
    };
  });
}
(async function () {
  var f = document.createElement('iframe');
  f.style.cssText = 'display:block;border:0;width:1440px;height:900px';
  document.body.appendChild(f);
  await new Promise(function (ok) { f.onload = ok; f.src = SRC; });
  await wait(1000);
  if (f.contentWindow && f.contentWindow.HX && f.contentWindow.HX.layoutMode && typeof f.contentWindow.HX.layoutMode.set === 'function') {
    f.contentWindow.HX.layoutMode.set('advanced', { silent: true });
    await wait(250);
  }
  var d = f.contentDocument;
  var out = {};
  var appEl = d.getElementById('app') || d.documentElement;
  var devEl = d.getElementById('devices');
  appEl.style.setProperty('--bottom-h', '240px');
  if (devEl && devEl._syncDevScale) devEl._syncDevScale();
  await wait(250);
  out.normal = measure(d);

  // Resize bottom device bar taller (380px) and re-measure
  appEl.style.setProperty('--bottom-h', '380px');
  if (devEl && devEl._syncDevScale) devEl._syncDevScale();
  await wait(250);
  out.tall = measure(d);

  var pre = document.createElement('pre');
  pre.id = 'OUT';
  pre.textContent = JSON.stringify(out);
  document.body.appendChild(pre);
})();
</script></body>""".replace("__SRC__", json.dumps(src))

        with tempfile.TemporaryDirectory() as t:
            page = Path(t) / "device_bar_scale.html"
            page.write_text(harness, encoding="utf-8")
            p = subprocess.run(
                [
                    chrome,
                    "--headless=new",
                    "--disable-gpu",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--use-mock-keychain",
                    "--password-store=basic",
                    "--user-data-dir=" + str(Path(t) / "prof"),
                    "--window-size=1600,1000",
                    "--virtual-time-budget=15000",
                    "--allow-file-access-from-files",
                    "--dump-dom",
                    page.as_uri(),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=90,
            )
        m = re.search(r'<pre id="OUT">([^<]*)</pre>', p.stdout)
        self.assertIsNotNone(m, f"headless Chrome gave no measurement (rc={p.returncode}, err={p.stderr[-400:]})")
        data = json.loads(m.group(1))

        for mode in ("normal", "tall"):
            cards = data[mode]
            self.assertGreaterEqual(len(cards), 3, f"{mode}: expected >=3 Lead Vocal devices, got {cards}")
            for card in cards:
                self.assertLessEqual(card["cardW"], 820.5, f"{mode} {card['title']} exceeded 820px: {card}")
                self.assertLessEqual(card["bSw"], card["bCw"] + 1, f"{mode} {card['title']} body overflowed: {card}")
                self.assertEqual(card["clippedBottom"], 0, f"{mode} {card['title']} clipped knobs off bottom: {card}")
                for v in card["visuals"]:
                    self.assertGreaterEqual(
                        v["fillRatio"],
                        0.92,
                        f"{mode} {card['title']} visualizer did not fill available height: {v} (card={card})",
                    )
                    self.assertGreaterEqual(v["stageFillH"], 0.95, f"{mode} {card['title']} canvas height mismatch: {v}")
                    self.assertGreaterEqual(v["stageFillW"], 0.95, f"{mode} {card['title']} canvas width mismatch: {v}")
                    if v["barCw"]:
                        self.assertLessEqual(
                            v["barSw"],
                            v["barCw"] + 1,
                            f"{mode} {card['title']} visualizer tab bar clipped: {v}",
                        )
                # Parameter group must sit on the same top row as the visualizers (never wrapped underneath!)
                if card["visuals"] and card["pgTop"] is not None:
                    self.assertLessEqual(
                        abs(card["pgTop"] - card["visuals"][0]["top"]),
                        4.0,
                        f"{mode} {card['title']} knobs wrapped below visualizers: pgTop={card['pgTop']} visTop={card['visuals'][0]['top']}",
                    )

        # In tall mode (360px bar), knobs scale larger than or equal to normal mode
        norm_comp = next((c for c in data["normal"] if "Comp" in c["title"]), None)
        tall_comp = next((c for c in data["tall"] if "Comp" in c["title"]), None)
        self.assertIsNotNone(norm_comp)
        self.assertIsNotNone(tall_comp)
        self.assertGreaterEqual(tall_comp["knobMax"], norm_comp["knobMax"])
        self.assertGreater(tall_comp["visuals"][0]["h"], norm_comp["visuals"][0]["h"])


if __name__ == "__main__":
    unittest.main()
