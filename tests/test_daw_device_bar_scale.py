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
5. The three animation loops of the Device Bar (P31 meters, stock visualizers, modulator cards) ask for no frames
   while nothing moves or nobody can see them (stopped, window hidden, Start screen up, panel folded), and start
   again on play, an edit, a resize, the panel opening or sound arriving.
6. The Modular Rack's Octave, reverb Decay and Ping-Pong reach the sound engine from the panel and read back.
"""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import _jscheck
from tests.test_daw_keys import TRACKS, run_js
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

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


# A small stand-in for the page, for the animation-loop tests: elements, a canvas that accepts any drawing call, page
# and app events, and animation frames that only run when the test steps them (`stepRaf`, `runUntilIdle`).
LOOP_DOM = r"""/* a small stand-in for the page: elements, a canvas that accepts any drawing call, events, and animation frames
   that only run when the test steps them */
const fs = require('fs'), vm = require('vm');
const anything = () => new Proxy(function () {}, { get: (t, k) => (k === Symbol.toPrimitive ? () => 0 : anything()), apply: () => anything(), set: () => true });
function makeEl(tag) {
  const el = { tagName: String(tag).toUpperCase(), nodeType: 1, children: [], parentNode: null, style: { setProperty() {}, removeProperty() {} },
    dataset: {}, attrs: {}, L: {}, clientWidth: 240, clientHeight: 120, width: 240, height: 120, textContent: '', hidden: false };
  const cls = new Set();
  el.classList = { add: (...c) => c.forEach((x) => x && cls.add(x)), remove: (...c) => c.forEach((x) => cls.delete(x)), contains: (c) => cls.has(c),
    toggle: (c, f) => { const on = f !== undefined ? !!f : !cls.has(c); if (on) cls.add(c); else cls.delete(c); return on; } };
  Object.defineProperty(el, 'className', { get: () => Array.from(cls).join(' '), set: (v) => { cls.clear(); String(v).split(/\s+/).forEach((x) => x && cls.add(x)); } });
  Object.defineProperty(el, 'isConnected', { get: () => { for (let n = el; n; n = n.parentNode) if (n === doc.documentElement) return true; return false; } });
  Object.defineProperty(el, 'firstChild', { get: () => el.children[0] || null });
  const adopt = (k) => { if (k == null) return null; if (typeof k !== 'object') k = { nodeType: 3, textContent: String(k), parentNode: null }; if (k.parentNode && k.parentNode.removeChild) k.parentNode.removeChild(k); k.parentNode = el; return k; };
  el.append = (...ks) => ks.forEach((k) => { k = adopt(k); if (k) el.children.push(k); });
  el.appendChild = (k) => { el.append(k); return k; };
  el.prepend = (...ks) => ks.reverse().forEach((k) => { k = adopt(k); if (k) el.children.unshift(k); });
  el.insertBefore = (k, ref) => { k = adopt(k); const i = el.children.indexOf(ref); el.children.splice(i < 0 ? el.children.length : i, 0, k); return k; };
  el.removeChild = (k) => { const i = el.children.indexOf(k); if (i >= 0) el.children.splice(i, 1); k.parentNode = null; return k; };
  el.remove = () => { if (el.parentNode) el.parentNode.removeChild(el); };
  el.setAttribute = (k, v) => { el.attrs[k] = String(v); if (k === 'class') el.className = v; if (k === 'id') el.id = String(v); };
  el.getAttribute = (k) => (k in el.attrs ? el.attrs[k] : null);
  el.removeAttribute = (k) => { delete el.attrs[k]; };
  el.toggleAttribute = (k, on) => { if (on) el.attrs[k] = ''; else delete el.attrs[k]; };
  el.addEventListener = (t, f) => { (el.L[t] = el.L[t] || []).push(f); };
  el.removeEventListener = (t, f) => { el.L[t] = (el.L[t] || []).filter((x) => x !== f); };
  el.dispatchEvent = (e) => { (el.L[e.type] || []).forEach((f) => f(e)); return true; };
  el.getBoundingClientRect = () => ({ left: 0, top: 0, width: el.clientWidth, height: el.clientHeight, right: el.clientWidth, bottom: el.clientHeight });
  el.setPointerCapture = el.releasePointerCapture = el.focus = el.blur = el.scrollIntoView = () => {};
  const hit = (n, sel) => sel.split(',').some((s) => { s = s.trim().split(/\s+/).pop(); const m = s.match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i); if (!m) return false;
    if (m[1] && n.tagName !== m[1].toUpperCase()) return false; let ok = true;
    (m[2] || '').replace(/([.#])([\w-]+)/g, (_, t, name) => { if (t === '.' ? !n.classList.contains(name) : n.id !== name) ok = false; }); return ok; });
  const walk = (n, f, out) => { (n.children || []).forEach((k) => { if (k.nodeType === 1) { if (f(k)) out.push(k); walk(k, f, out); } }); return out; };
  el.querySelectorAll = (sel) => walk(el, (k) => hit(k, sel), []);
  el.querySelector = (sel) => el.querySelectorAll(sel)[0] || null;
  el.closest = (sel) => { for (let n = el; n && n.nodeType === 1; n = n.parentNode) if (hit(n, sel)) return n; return null; };
  el.contains = (n) => { for (; n; n = n.parentNode) if (n === el) return true; return false; };
  el.matches = (sel) => hit(el, sel);
  el.drawn = 0;
  el.getContext = () => { fakeNow += global.drawCostMs || 0; return (el._ctx = el._ctx || new Proxy({}, { get: (t, k) => (k in t ? t[k] : (k === 'canvas' ? el : (...a) => { if (k === 'clearRect' || k === 'fillRect' || k === 'drawImage') el.drawn++; return anything(); })), set: (t, k, v) => { t[k] = v; return true; } })); };
  return el;
}
const docL = {};
const doc = { hidden: false, documentElement: null, body: null, createElement: makeEl, createElementNS: (ns, t) => makeEl(t),
  createTextNode: (t) => ({ nodeType: 3, textContent: String(t), parentNode: null }),
  addEventListener: (t, f) => { (docL[t] = docL[t] || []).push(f); }, removeEventListener() {},
  getElementById: (id) => doc.documentElement.querySelector('#' + id), querySelector: (s) => doc.documentElement.querySelector(s), querySelectorAll: (s) => doc.documentElement.querySelectorAll(s) };
doc.documentElement = makeEl('html'); doc.body = makeEl('body'); doc.documentElement.append(doc.body);
const fireDoc = (type, e) => (docL[type] || []).slice().forEach((f) => f(Object.assign({ type }, e || {})));
const app = makeEl('div'); app.id = 'app'; app.classList.add('app'); doc.body.append(app);
const winL = {};
let rafSeq = 0, fakeNow = 1000; const rafQueue = new Map();
const subs = {};
const observers = [];
global.window = global; global.document = doc; global.devicePixelRatio = 1;
global.addEventListener = (t, f) => { (winL[t] = winL[t] || []).push(f); }; global.removeEventListener = () => {};
const fireWin = (type) => (winL[type] || []).slice().forEach((f) => f({ type }));
global.performance = { now: () => fakeNow };
global.requestAnimationFrame = (cb) => { const id = ++rafSeq; rafQueue.set(id, cb); return id; };
global.cancelAnimationFrame = (id) => { rafQueue.delete(id); };
global.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
global.MutationObserver = class { constructor(cb) { this.cb = cb; observers.push(this); } observe(target) { this.target = target; } disconnect() {} };
global.ResizeObserver = class { observe() {} disconnect() {} unobserve() {} };
global.getComputedStyle = () => ({ getPropertyValue: () => '' });
/* what the page does when #app changes (a panel folds, the Start screen closes): the watchers on it are told */
const appChanged = () => observers.filter((o) => o.target === app).forEach((o) => o.cb([]));
global.HX = { on: (ev, f) => { (subs[ev] = subs[ev] || []).push(f); }, off() {}, emit: (ev, d) => (subs[ev] || []).slice().forEach((f) => f(d)),
  T: { playing: false }, S: { session: { tempo: 120, tracks: [] }, ui: {} }, mode: 'demo',
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)), isVisible: (el) => el._vis !== false, watchVisible() {}, unwatchVisible() {}, css: () => '#888', toast() {},
  prefs: { get: (k, d) => d, set() {} }, fitCanvas: (cv) => cv.getContext('2d') };
/* run one animation frame; returns how many callbacks ran */
function stepRaf(ms) { fakeNow += ms || 16.7; const q = Array.from(rafQueue.values()); rafQueue.clear(); q.forEach((cb) => cb(fakeNow)); return q.length; }
/* run frames until nothing asks for another one (or `max` frames went by); returns how many frames ran */
function runUntilIdle(max) { let n = 0; while (rafQueue.size && n < (max || 2000)) { stepRaf(); n++; } return n; }
function load(p) { vm.runInThisContext(fs.readFileSync(p, 'utf8'), { filename: p }); }
Object.assign(global, { makeEl, doc, app, fireDoc, fireWin, rafQueue, stepRaf, runUntilIdle, appChanged, load });
"""

LFO_PAGE = r"""
var rafQueue = [];
var requestAnimationFrame = function (fn) { rafQueue.push(fn); return rafQueue.length; };
var cancelAnimationFrame = function () { rafQueue.length = 0; };
var clock = 1000;
performance.now = function () { return clock; };
function stepRaf() { clock += 16.7; var q = rafQueue.slice(); rafQueue.length = 0; q.forEach(function (fn) { fn(clock); }); return q.length; }
function runUntilIdle(max) { var n = 0; while (rafQueue.length && n < (max || 2000)) { stepRaf(); n++; } return n; }
var devEl = document.createElement('div'); devEl.id = 'devices'; devEl.dataset = {}; devEl.clientHeight = 230;
var devSub = document.createElement('span');
var appEl = document.createElement('div'); appEl.id = 'app';
document.body.append(appEl); appEl.append(devEl);
document.hidden = false;
document.getElementById = function (id) { return id === 'app' ? appEl : id === 'devices' ? devEl : null; };
var lfoDraws = 0;
El.prototype.getContext = function () { return {}; };
HX.$ = function (s) { return s === '#devices' ? devEl : s === '#devSub' ? devSub : s === '#app' ? appEl : null; };
HX.$$ = function (s, root) { return (root || devEl).querySelectorAll(s); };
HX.clamp = function (v, a, b) { return Math.max(a, Math.min(b, v)); };
HX.fitCanvas = function () {
  return { clearRect: function () { lfoDraws++; }, beginPath: function () {}, moveTo: function () {}, lineTo: function () {}, stroke: function () {},
    fill: function () {}, arc: function () {}, closePath: function () {}, fillText: function () {}, setLineDash: function () {}, strokeRect: function () {}, fillRect: function () {} };
};
HX.css = function () { return '#aaa'; };
HX.prefs = { get: function (k, d) { return d; }, set: function () {} };
HX.liveEngine = {};
HX.mcp = { connected: false, tools: [], has: function () { return false; } };
HX.api = { inApp: false };
HX.getUiScaleValue = function () { return 1; };
"""

LFO_SCENARIO = r"""
HX.S.ui = { bottom: 'devices', trackId: 'a' };
HX.T = HX.T || {}; HX.T.playing = false;
HX.mode = 'demo';
var tr = HX.track('a');
tr.devices = [{ id: 'd1', name: 'Utility', kind: 'util', on: true, params: [{ n: 'Gain', v: 0.5, min: 0, max: 1 }] }];
HX.select('a');
HX.lfo.add('a', { mode: 'lfo' });
HX.mountDevices();
var chain = devEl.all(function (el) { return el.cls.indexOf('dev-chain') >= 0; })[0];
/* the stand-in page matches a class or a tag, not both: find the modulator canvases by their class */
var qsa = chain.querySelectorAll;
chain.querySelectorAll = function (sel) { return qsa.call(chain, sel === 'canvas.lfo-cv' ? '.lfo-cv' : sel); };
var LD = HX.liveDevices, out = {};
out.cards = chain.querySelectorAll('canvas.lfo-cv').length;
HX.emit('devices', 'a');
out.stoppedFrames = runUntilIdle(); out.stoppedRunning = LD.lfoAnimRunning();
HX.T.playing = true; HX.emit('transport');
out.playWakes = LD.lfoAnimRunning();
var before = lfoDraws; for (var i = 0; i < 120; i++) stepRaf();
out.playDraws = lfoDraws - before; out.playStillRunning = LD.lfoAnimRunning();
appEl.classList.add('bottom-min');                      /* the Devices panel folded away during playback */
out.foldedFrames = runUntilIdle(); HX.emit('param', {}); out.foldedRunning = LD.lfoAnimRunning();
appEl.classList.remove('bottom-min'); HX.emit('bottom');
out.reopenedRunning = LD.lfoAnimRunning();
HX.mode = 'noengine';                                   /* the Start screen covers the app */
out.startFrames = runUntilIdle(); HX.emit('transport'); out.startRunning = LD.lfoAnimRunning();
HX.mode = 'demo'; HX.emit('mode', 'demo');
out.afterStartRunning = LD.lfoAnimRunning();
document.hidden = true; (docL.visibilitychange || []).forEach(function (f) { f({}); });
out.hiddenRunning = LD.lfoAnimRunning(); HX.emit('transport'); out.hiddenAfterEvent = LD.lfoAnimRunning();
document.hidden = false; (docL.visibilitychange || []).forEach(function (f) { f({}); });
out.shownRunning = LD.lfoAnimRunning();
HX.T.playing = false; HX.emit('transport');
out.stopFrames = runUntilIdle(); out.stopRunning = LD.lfoAnimRunning();
before = lfoDraws; HX.emit('param', { trackId: 'a' });
out.editFrames = runUntilIdle(); out.editDraws = lfoDraws - before;
print(JSON.stringify(out));
"""


def _loop_node(case, body, *js_files):
    """Run `body` in Node.js after the stand-in page and the given page scripts; returns the JSON it prints last."""
    import shutil
    node = shutil.which("node")
    if not node:
        case.skipTest("node is required")
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "loop.js"
        loads = "".join("load(%s);\n" % json.dumps(str(DAW / "js" / name)) for name in js_files)
        f.write_text(LOOP_DOM + "\n" + loads + body, encoding="utf-8")
        r = subprocess.run([node, str(f)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60))
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class IdleAnimationLoops(unittest.TestCase):
    """Measured in Chrome before the fix: the modulator cards asked for 60 frames a second for ever (stopped, folded
    away, behind the Start screen), and the meters and visualizers kept asking for 60 a second during playback with the
    panel folded or the Start screen up. An old laptop's fan ran for pictures nobody could see."""

    def _common(self, r, tail):
        # stopped and silent: a few frames to draw the resting picture, then not one more
        self.assertLessEqual(r["idleFrames"], tail)
        self.assertFalse(r["idleRunning"])
        # play wakes the loop and it keeps going for as long as the song plays
        self.assertTrue(r["playWakes"])
        self.assertTrue(r["playStillRunning"])
        self.assertGreaterEqual(r["playDraws"], 190)
        # the panel folded away during playback: one look, then nothing; no event starts it while it is folded
        self.assertLessEqual(r["foldedFrames"], 1)
        self.assertFalse(r["foldedRunning"])
        self.assertEqual(r["foldedDraws"], 0)
        self.assertTrue(r["reopenedBySync"])                  # the panel's own redraw on opening / resizing
        self.assertGreater(r["drawnAfterReopen"], 0)
        self.assertTrue(r["reopenedByAppChange"])             # ... and the change on #app itself
        self.assertTrue(r["wokenByResize"])
        # the Start screen covers the app
        self.assertLessEqual(r["startFrames"], 1)
        self.assertFalse(r["startRunning"])
        self.assertTrue(r["afterStart"])
        # the window is hidden: the pending frame is cancelled, and nothing asks for one until it shows again
        self.assertFalse(r["hiddenRunning"])
        self.assertFalse(r["hiddenAfterEvent"])
        self.assertTrue(r["shownRunning"])
        # stop: the pictures fall back to rest and the loop ends by itself
        self.assertFalse(r["settleRunning"])
        self.assertLess(r["settleFrames"], 600)
        # sound arriving on the track while stopped (a live input) starts it again; silence does not
        self.assertFalse(r["silentMeterFrameWakes"])
        self.assertTrue(r["liveMeterFrameWakes"])
        # a slow machine draws every other frame, a fast one every frame
        self.assertFalse(r["fastHalfRate"])
        self.assertTrue(r["slowHalfRate"])
        self.assertTrue(45 <= r["slowDraws"] <= 55, r["slowDraws"])
        self.assertFalse(r["fastAgainHalfRate"])

    SCENARIO = r"""
const host = makeEl('div'); app.append(host);
const quiet = () => ({ l: -100, r: -100, pk: -100, rms: -100 });
const track = { id: 't1', name: 'Lead', mute: false, real: true, monitor: 'in', meter: quiet() };
const device = { id: 'd1', name: 'Compressor', kind: 'comp', on: true, params: [{ n: 'Threshold', v: -18, min: -60, max: 0 },
  { n: 'Ratio', v: 4, min: 1, max: 20 }, { n: 'Attack', v: 10, min: 0.1, max: 100 }, { n: 'Release', v: 120, min: 5, max: 1000 }] };
const w = MOUNT(host, track, device);
const cv = w.el.querySelector('canvas');
const draws = (frames) => { let n = 0; for (let i = 0; i < frames; i++) { const b = cv.drawn; stepRaf(); if (cv.drawn !== b) n++; } return n; };
const out = {};
out.idleFrames = runUntilIdle(); out.idleRunning = API.loopRunning();
HX.T.playing = true; HX.emit('transport'); out.playWakes = API.loopRunning();
out.playDraws = draws(200); out.playStillRunning = API.loopRunning(); out.fastHalfRate = API.halfRate();
w.el.clientWidth = 0;                                   /* .app.bottom-min .devices { display: none } */
out.foldedFrames = runUntilIdle();
const before = cv.drawn; HX.emit('param', {}); HX.emit('transport'); runUntilIdle();
out.foldedRunning = API.loopRunning(); out.foldedDraws = cv.drawn - before;
w.el.clientWidth = 240; w.sync(); out.reopenedBySync = API.loopRunning();
const b2 = cv.drawn; stepRaf(); out.drawnAfterReopen = cv.drawn - b2;
w.el.clientWidth = 0; runUntilIdle(); w.el.clientWidth = 240; appChanged(); out.reopenedByAppChange = API.loopRunning();
w.el.clientWidth = 0; runUntilIdle(); w.el.clientWidth = 240; fireWin('resize'); out.wokenByResize = API.loopRunning();
HX.mode = 'noengine'; out.startFrames = runUntilIdle(); HX.emit('transport'); HX.emit('param', {}); out.startRunning = API.loopRunning();
HX.mode = 'demo'; HX.emit('mode', 'demo'); out.afterStart = API.loopRunning();
doc.hidden = true; fireDoc('visibilitychange'); out.hiddenRunning = API.loopRunning();
HX.emit('transport'); HX.emit('param', {}); out.hiddenAfterEvent = API.loopRunning();
doc.hidden = false; fireDoc('visibilitychange'); out.shownRunning = API.loopRunning();
/* a slow machine: each picture costs 9 ms to draw */
global.drawCostMs = 9; draws(60); out.slowHalfRate = API.halfRate(); out.slowDraws = draws(100);
global.drawCostMs = 0; draws(120); out.fastAgainHalfRate = API.halfRate();
track.meter = { l: -6, r: -6, pk: -3, rms: -9 }; draws(30);
HX.T.playing = false; track.meter = quiet(); HX.emit('transport');
out.settleFrames = runUntilIdle(); out.settleRunning = API.loopRunning();
HX.emit('meter-frame', { type: 'meters' }); out.silentMeterFrameWakes = API.loopRunning();
track.meter = { l: -12, r: -12, pk: -9, rms: -14 }; HX.emit('meter-frame', { type: 'meters' }); out.liveMeterFrameWakes = API.loopRunning();
console.log(JSON.stringify(out));
"""

    def test_p31_meter_loop_runs_only_while_seen_and_moving(self):
        r = _loop_node(self, "const API = HX.crtMeters; const MOUNT = (h, t, d) => API.mount(h, t, d, { variant: 'compact' });\n"
                       + self.SCENARIO, "crt_meters.js")
        self._common(r, 8)
        # the needles and the peak mark really fall back before the loop ends (it does not freeze them half way)
        self.assertGreater(r["settleFrames"], 60)

    def test_stock_visualizer_loop_runs_only_while_seen_and_moving(self):
        r = _loop_node(self, "const API = HX.stockVis; const MOUNT = (h, t, d) => API.mount(h, t, d, {});\n"
                       + self.SCENARIO, "stock_visualizers.js")
        self._common(r, 48)

    def test_modulator_cards_hold_still_when_stopped_folded_or_hidden(self):
        r = run_js(
            self,
            LFO_PAGE + "\n" + read("js/store.js") + "\n" + read("js/mock.js") + "\n" + read("js/auto_shapes_lfo.js") + "\n"
            + read("js/devices.js") + "\n" + TRACKS + LFO_SCENARIO,
            [],
        )
        self.assertEqual(r["cards"], 1)
        # stopped: one still picture, then no frames at all (it used to ask for 60 a second for ever)
        self.assertLessEqual(r["stoppedFrames"], 30)
        self.assertFalse(r["stoppedRunning"])
        # playing: every frame
        self.assertTrue(r["playWakes"])
        self.assertEqual(r["playDraws"], 120)
        self.assertTrue(r["playStillRunning"])
        # folded away, behind the Start screen, in a hidden window: nothing, whatever happens meanwhile
        self.assertLessEqual(r["foldedFrames"], 1)
        self.assertFalse(r["foldedRunning"])
        self.assertTrue(r["reopenedRunning"])
        self.assertLessEqual(r["startFrames"], 1)
        self.assertFalse(r["startRunning"])
        self.assertTrue(r["afterStartRunning"])
        self.assertFalse(r["hiddenRunning"])
        self.assertFalse(r["hiddenAfterEvent"])
        self.assertTrue(r["shownRunning"])
        # stop: it runs out within half a second; an edit while stopped animates for a moment and ends again
        self.assertLessEqual(r["stopFrames"], 30)
        self.assertFalse(r["stopRunning"])
        self.assertTrue(1 <= r["editFrames"] <= 30, r["editFrames"])
        self.assertEqual(r["editDraws"], r["editFrames"])


class ModularRackPanelUnits(unittest.TestCase):
    """The Modular Rack panel shows %, ms and its own short names; the sound engine keeps 0..1 amounts, seconds and its
    own names. Without the bridge a 28 % Mix was clamped to 1.0 (fully wet), a 320 ms delay to 1.2 s, and Res, Sub, Env
    and the wave switches changed nothing."""

    def test_panel_values_reach_the_engine_in_its_units_and_read_back(self):
        import shutil
        node = shutil.which("node")
        if not node:
            self.skipTest("node is required")
        script = """
global.window = global; global.HX = { on() {}, off() {}, emit() {} };
require(process.argv[1]); require(process.argv[2]);
const r = HX.modularRack, a = HX.modularAudio;
const set = [['delay', 'mix', 28], ['delay', 'time', 320], ['delay', 'feedback', 42], ['vcf', 'resonance', 32],
  ['vcf', 'envAmt', -50], ['vco', 'sub', 35], ['vco', 'waveform', 'tri'], ['lfo', 'shape', 'saw'], ['lfo', 'depth', 65],
  ['adsr', 'sustain', 65], ['reverb', 'size', 55], ['reverb', 'preDelay', 18], ['mixer', 'level', 82],
  ['crt', 'persistence', 45], ['drums', 'kickPitch', 60], ['seq', 'octave', 1]];
set.forEach(([m, p, v]) => r.setParam(m, p, v));
const engine = {
  delayMix: a.getParam('delay', 'mix'), delayTime: a.getParam('delay', 'time'), fb: a.getParam('delay', 'feedback'),
  res: a.getParam('vcf', 'res'), cv: a.getParam('vcf', 'cvAmt'), sub: a.getParam('vco', 'subLevel'),
  vcoWave: a.getParam('vco', 'wave'), lfoWave: a.getParam('lfo', 'wave'), depth: a.getParam('lfo', 'depth'),
  sustain: a.getParam('adsr', 'sustain'), size: a.getParam('reverb', 'size'), pre: a.getParam('reverb', 'predelay'),
  master: a.getParam('mixer', 'master'), persist: a.getParam('crt', 'persistence'), kick: a.getParam('drums', 'kickTune'),
};
const panel = set.map(([m, p]) => r.getParam(m, p, null));
console.log(JSON.stringify({ engine, panel }));
"""
        r = subprocess.run([node, "-e", script, str(DAW / "js" / "modular_audio.js"), str(DAW / "js" / "modular_rack.js")],
                           capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        e = out["engine"]
        self.assertAlmostEqual(e["delayMix"], 0.28)
        self.assertAlmostEqual(e["delayTime"], 0.32)
        self.assertAlmostEqual(e["fb"], 0.42)
        self.assertAlmostEqual(e["res"], 0.32)
        self.assertAlmostEqual(e["cv"], -0.5)
        self.assertAlmostEqual(e["sub"], 0.35)
        self.assertEqual(e["vcoWave"], "triangle")
        self.assertEqual(e["lfoWave"], "sawtooth")
        self.assertAlmostEqual(e["depth"], 0.65)
        self.assertAlmostEqual(e["sustain"], 0.65)
        self.assertAlmostEqual(e["size"], 0.2 + 45 * 4.3 / 90)
        self.assertAlmostEqual(e["pre"], 0.018)
        self.assertAlmostEqual(e["master"], 0.82)
        self.assertAlmostEqual(e["persist"], 0.45)
        self.assertEqual(e["kick"], 60)
        # every knob reads back what was set
        self.assertEqual(out["panel"], [28, 320, 42, 32, -50, 35, "tri", "saw", 65, 65, 55, 18, 82, 45, 60, 1])

    def test_octave_decay_and_ping_pong_reach_the_engine_and_read_back(self):
        """Octave, the reverb's Decay and Ping-Pong used to hold a value on the panel with nothing behind it."""
        import shutil
        node = shutil.which("node")
        if not node:
            self.skipTest("node is required")
        script = """
global.window = global; global.HX = { on() {}, off() {}, emit() {} };
require(process.argv[1]); require(process.argv[2]);
const r = HX.modularRack, a = HX.modularAudio;
const specs = {}; a.MODULES.forEach((m) => { specs[m.id] = {}; m.params.forEach((p) => { specs[m.id][p.id] = p; }); });
const out = { spec: { octave: specs.seq.octave, decay: specs.reverb.decay, pingPong: specs.delay.pingPong } };
out.defaults = [a.getParam('seq', 'octave'), a.getParam('delay', 'pingPong')];
r.setParam('seq', 'octave', 1); r.setParam('reverb', 'decay', 4.2); r.setParam('delay', 'pingPong', false);
out.engine = [a.getParam('seq', 'octave'), a.getParam('reverb', 'decay'), a.getParam('delay', 'pingPong')];
out.panel = [r.getParam('seq', 'octave', null), r.getParam('reverb', 'decay', null), r.getParam('delay', 'pingPong', null)];
r.setParam('delay', 'pingPong', true); out.pingBack = [a.getParam('delay', 'pingPong'), r.getParam('delay', 'pingPong', null)];
/* the sequencer plays its steps Octave octaves away from where they are written */
const played = (oct, note) => { a.setParam('seq', 'octave', oct); a.setStep(0, { note, gate: true, accent: false, slide: false });
  a.setPlaying(true); const n = a.getTelemetry().lastMidiNote; a.setPlaying(false); return n; };
out.notes = [played(0, 48), played(1, 48), played(-2, 48), played(2, 84), played(9, 48)];
out.octaveClamped = a.getParam('seq', 'octave');
out.stepKept = a.getSteps()[0].note;
/* a saved patch carries all three */
a.setParam('seq', 'octave', -1); a.setParam('reverb', 'decay', 7.5); a.setParam('delay', 'pingPong', false);
const saved = JSON.parse(JSON.stringify(a.getState()));
a.loadPreset(a.PRESETS[0].id); out.presetDefaults = [a.getParam('seq', 'octave'), a.getParam('delay', 'pingPong')];
a.loadState(saved); out.restored = [a.getParam('seq', 'octave'), a.getParam('reverb', 'decay'), a.getParam('delay', 'pingPong')];
console.log(JSON.stringify(out));
process.exit(0);
"""
        r = subprocess.run([node, "-e", script, str(DAW / "js" / "modular_audio.js"), str(DAW / "js" / "modular_rack.js")],
                           capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual((out["spec"]["octave"]["type"], out["spec"]["octave"]["min"], out["spec"]["octave"]["max"]), ("int", -2, 2))
        self.assertEqual((out["spec"]["decay"]["type"], out["spec"]["decay"]["min"], out["spec"]["decay"]["max"]), ("float", 0.2, 12))
        self.assertEqual(out["spec"]["pingPong"]["type"], "bool")
        self.assertEqual(out["defaults"], [0, True])            # what the engine did before the knobs were wired
        self.assertEqual(out["engine"], [1, 4.2, False])
        self.assertEqual(out["panel"], [1, 4.2, False])
        self.assertEqual(out["pingBack"], [True, True])         # the switch stays a real on / off, never 1 / 0
        # written C3 (48): as written, up one octave, down two; the highest step (C6, 84) up two; Octave stops at 2
        self.assertEqual(out["notes"], [48, 60, 24, 108, 72])
        self.assertEqual(out["octaveClamped"], 2)
        self.assertEqual(out["stepKept"], 48)                   # the written step is never changed, only what sounds
        self.assertEqual(out["presetDefaults"], [0, True])
        self.assertEqual(out["restored"], [-1, 7.5, False])

    def test_the_three_controls_are_in_the_panel_conversion_table(self):
        rack = read("js/modular_rack.js")
        m = re.search(r"const ENGINE_PARAMS = \{(.*?)\n  \};", rack, re.S)
        self.assertIsNotNone(m)
        table = m.group(1)
        self.assertRegex(table, r"seq:\s*\{[^}]*\boctave:\s*SAME")
        self.assertRegex(table, r"delay:\s*\{.*\bpingPong:\s*SAME")
        self.assertRegex(table, r"reverb:\s*\{.*\bdecay:\s*SAME")


class DevicePresetsPartialState(unittest.TestCase):
    """Saving a preset while some values have not arrived leaves them out (not 0), and loading one onto parameters
    with no range yet, or with holes in the list, never writes NaN or throws."""

    def test_save_skips_missing_values_and_apply_never_writes_nan(self):
        r = run_js(
            self,
            r"""
var requestAnimationFrame = function (fn) { return 1; };
var devEl = document.createElement('div'); devEl.id = 'devices'; devEl.dataset = {};
HX.$ = function (s) { return s === '#devices' ? devEl : null; };
HX.$$ = function (s, root) { return (root || devEl).querySelectorAll(s); };
HX.clamp = function (v, a, b) { return Math.max(a, Math.min(b, v)); };
HX.prefs = { get: function (k, d) { return d; }, set: function () {} };
HX.liveEngine = {};
HX.mcp = { connected: false, tools: [], has: function () { return false; } };
HX.api = { inApp: false };
HX.toast = function () {};
"""
            + "\n" + read("js/store.js") + "\n" + read("js/mock.js") + "\n" + read("js/devices.js") + "\n" + TRACKS
            + r"""
var tr = HX.track('a');
var d = { id: 'd1', name: 'Filter', kind: 'filter', on: true, params: [
  { n: 'Cutoff', v: 1200, min: 20, max: 20000 }, { n: 'Res', v: null, min: 0, max: 1 }, null, { n: 'Mix', v: 'x' }] };
tr.devices = [d];
HX.edit = null;
(async function () {
  var saved = await HX.devicePresets.save(tr, d, 'Partial');
  var names = saved && saved.params ? saved.params.map(function (p) { return p.n; }) : null;
  var d2 = { id: 'd2', name: 'Filter', kind: 'filter', on: true, params: [null, { n: 'Cutoff', v: 500 }, { n: 'Res', v: 0.2 }] };
  tr.devices = [d2];
  var threw = null, n = -1;
  try { n = await HX.devicePresets.apply(tr, d2, { title: 'P', params: [{ n: 'Cutoff', v: 900 }, { n: 'Res', v: 0.7, realIndex: 3 }] }); }
  catch (e) { threw = e.message; }
  console.log(JSON.stringify({ names: names, threw: threw, n: n, cutoff: d2.params[1].v, res: d2.params[2].v }));
})();
""",
            [],
        )
        self.assertEqual(r["names"], ["Cutoff"])
        self.assertIsNone(r["threw"])
        self.assertEqual(r["n"], 2)
        self.assertEqual(r["cutoff"], 900)
        self.assertEqual(r["res"], 0.7)


if __name__ == "__main__":
    unittest.main()
