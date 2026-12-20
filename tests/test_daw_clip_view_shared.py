"""The Clip view's waveform is shared by two editors: the gain envelope (js/envelope.js) and the warp
markers (js/warp.js). Both mount on the same canvas, so the canvas must end up inside both wrappers,
and the warp overlay must not cover the waveform the envelope takes its clicks on."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

DAW = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"

PAGE = r"""
const fs = require('fs');
const vm = require('vm');
function El(tag) {
  this.tag = tag; this.children = []; this.parentNode = null; this.attrs = {}; this.style = {}; this.dataset = {};
  this.cls = new Set(); this._l = {};
  const self = this;
  this.classList = { add: (c) => self.cls.add(c), remove: (c) => self.cls.delete(c), contains: (c) => self.cls.has(c),
    toggle: (c, on) => { if (on === undefined ? !self.cls.has(c) : on) self.cls.add(c); else self.cls.delete(c); } };
}
El.prototype.append = function () {
  for (const k of Array.from(arguments).flat()) {
    if (k == null || k === false) continue;
    if (k instanceof El) { if (k.parentNode) k.parentNode.children = k.parentNode.children.filter((x) => x !== k); k.parentNode = this; }
    this.children.push(k);
  }
};
El.prototype.replaceChild = function (n, o) {
  const i = this.children.indexOf(o);
  if (i < 0) throw new Error('replaceChild: not a child');
  if (n.parentNode) n.parentNode.children = n.parentNode.children.filter((x) => x !== n);
  this.children[i] = n; n.parentNode = this; o.parentNode = null;
};
El.prototype.setAttribute = function (k, v) { this.attrs[k] = v; };
El.prototype.getAttribute = function (k) { return this.attrs[k]; };
El.prototype.addEventListener = function (ev, fn) { (this._l[ev] = this._l[ev] || []).push(fn); };
El.prototype.querySelector = function (sel) {
  const want = sel.replace(/^\./, '');
  const walk = (e) => { for (const k of e.children) { if (!(k instanceof El)) continue; if (k.cls.has(want)) return k; const r = walk(k); if (r) return r; } return null; };
  return walk(this);
};
El.prototype.focus = function () {};
El.prototype.getBoundingClientRect = function () { return { left: 0, top: 0, width: 400, height: 120 }; };
El.prototype.getContext = function () { return null; };
Object.defineProperty(El.prototype, 'isConnected', { get() { return true; } });
Object.defineProperty(El.prototype, 'clientWidth', { get() { return 400; } });
Object.defineProperty(El.prototype, 'clientHeight', { get() { return 120; } });
Object.defineProperty(El.prototype, 'innerHTML', { set(v) { this.children.forEach((k) => { if (k instanceof El) k.parentNode = null; }); this.children = []; } });
Object.defineProperty(El.prototype, 'textContent', { set(v) { this._text = String(v); }, get() { return this._text || ''; } });
function h(sel, attrs) {
  const m = sel.match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i);
  const el = new El((m && m[1]) || 'div');
  if (m && m[2]) m[2].replace(/([.#])([\w-]+)/g, (_, t, n) => { if (t === '.') el.cls.add(n); else el.id = n; });
  if (attrs) for (const k in attrs) {
    const v = attrs[k];
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v); else if (k !== 'style') el.attrs[k] = v;
  }
  el.append.apply(el, Array.from(arguments).slice(2));
  return el;
}
const storage = {};
const win = { devicePixelRatio: 1, localStorage: { getItem: (k) => (k in storage ? storage[k] : null), setItem: (k, v) => { storage[k] = String(v); } },
  addEventListener: () => {}, removeEventListener: () => {} };
win.window = win;
const tr = { id: 't1', name: 'Lead', kind: 'audio', clips: [] };
const clip = { id: 'r1', name: 'Verse 1', start: 4, len: 8, kind: 'audio', gainDb: 0, fadeIn: 0, fadeOut: 0 };
tr.clips.push(clip);
win.HX = {
  S: { session: { name: 'Demo', tempo: 120, sampleRate: 48000, tracks: [tr], returns: [] }, ui: { zoom: 10, clipId: 'r1', trackId: 't1', bottom: 'clip' } },
  h: h, on: () => {}, emit: () => {}, log: () => {}, toast: () => {},
  mcp: { connected: false, tools: [], has: () => false, call: () => Promise.resolve({}) },
  arrange: { dirty: false }, track: () => tr, allTracks: () => [tr], findClip: () => ({ track: tr, clip: clip }),
  modalOpen: () => false, clamp: (v, a, b) => (v < a ? a : v > b ? b : v), secToBeats: (s) => s * 2, beatsToSec: (b) => b / 2,
  hash: () => 1, rng: () => () => 0.5, commit: () => Promise.resolve(true), pos: () => 6, T: {},
};
const ctx = vm.createContext({ window: win, HX: win.HX, localStorage: win.localStorage, console: console, document: { addEventListener: () => {} },
  requestAnimationFrame: () => 0, setTimeout: setTimeout, clearTimeout: clearTimeout, Float32Array: Float32Array, Promise: Promise });
for (const f of [%(env)s, %(warp)s]) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx, { filename: f });
const HX = win.HX;
const wrap = h('div.clipd');
const cv = h('canvas');
wrap.append(h('div.props'), cv);
HX.envelope.mount(wrap, cv, tr, clip, () => {});
const w = HX.warp.mountClip(wrap, cv, tr, clip);
const chain = (e) => { const out = []; for (let p = e.parentNode; p; p = p.parentNode) out.push(Array.from(p.cls).join('.')); return out; };
const col = wrap.querySelector('clipd-env-wrap');
const stage = wrap.querySelector('warp-stage');
console.log(JSON.stringify({
  canvasParents: chain(cv),
  stageInColumn: !!(stage && col && stage.parentNode === col),
  overlayInStage: !!(w && w.overlay.parentNode === stage),
  barStillThere: !!wrap.querySelector('clipd-env-bar'),
  envelopeListens: Object.keys(cv._l).sort(),
  overlayListens: Object.keys(w.overlay._l).sort(),
}));
"""


def run_page(case):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    src = PAGE % {"env": json.dumps(str(DAW / "js" / "envelope.js")), "warp": json.dumps(str(DAW / "js" / "warp.js"))}
    res = subprocess.run([node, "-e", src], capture_output=True, text=True, encoding="utf-8", check=False, timeout=_timeouts.scaled(120))
    case.assertEqual(res.returncode, 0, res.stdout + res.stderr)
    return json.loads(res.stdout.strip().splitlines()[-1])


class SharedWaveform(unittest.TestCase):
    def test_both_editors_mount_on_one_canvas(self):
        r = run_page(self)
        # canvas -> warp stage -> envelope column -> Clip panel: neither wrapper is left without it
        self.assertEqual(r["canvasParents"], ["warp-stage", "clipd-env-wrap", "clipd"])
        self.assertTrue(r["stageInColumn"])
        self.assertTrue(r["overlayInStage"])
        self.assertTrue(r["barStillThere"])
        # the envelope's pointer handlers are on the canvas, the warp's on its own overlay
        for ev in ("pointerdown", "pointermove", "pointerup", "keydown"):
            self.assertIn(ev, r["envelopeListens"])
        for ev in ("dblclick", "keydown"):
            self.assertIn(ev, r["overlayListens"])

    def test_the_envelope_is_mounted_before_the_warp_strip(self):
        dev = (DAW / "js" / "devices.js").read_text(encoding="utf-8")
        self.assertLess(dev.index("HX.envelope.mount(wrap, cv"), dev.index("HX.warp.mountClip(wrap, cv"))
        warp = (DAW / "js" / "warp.js").read_text(encoding="utf-8")
        # the stage replaces the canvas in whichever element holds it, not only the Clip panel itself
        self.assertIn("holder.replaceChild(stage, cv)", warp)
        self.assertNotIn("cv.parentNode === wrap", warp)

    def test_the_warp_overlay_is_a_strip_and_leaves_the_waveform_to_the_envelope(self):
        css = (DAW / "css" / "app.css").read_text(encoding="utf-8")
        rule = re.search(r"^\.warp-overlay \{([^}]*)\}", css, re.M)
        self.assertIsNotNone(rule)
        body = rule.group(1)
        self.assertNotIn("inset", body)
        self.assertNotRegex(body, r"(?<![-\w])bottom\s*:")
        height = re.search(r"\bheight:\s*(\d+)px", body)
        self.assertIsNotNone(height, body)
        self.assertLessEqual(int(height.group(1)), 20)
        # marker lines still run down the waveform and never take the pointer
        line = re.search(r"^\.warp-line \{([^}]*)\}", css, re.M).group(1)
        self.assertIn("pointer-events: none", line)
        stage = re.search(r"^\.warp-stage \{([^}]*)\}", css, re.M).group(1)
        self.assertIn("overflow: hidden", stage)


if __name__ == "__main__":
    unittest.main()
