"""HypnoMix Studio v1.3.2 Browser E2E, Visual, Responsive, Ergonomics & Safari 15.6 Matrix.

Unconditional cross-platform tests (run in CI without Playwright or a real engine):
  - JS syntax check (`node --check`) across all Studio scripts.
  - Safari 15.6 / Intel macOS 12.7.6 WKWebView JS & CSS compatibility invariants
    (zero regex lookbehind, zero ES2023+ array/groupBy/AbortSignal.timeout hazards,
    balanced CSS braces, `-webkit-user-select` / `-webkit-backdrop-filter` /
    `-webkit-appearance` prefixes, zero native CSS nesting or range media queries,
    zero `:has()` layout dependencies, zero undefined CSS custom properties).
  - Node VM behavioral regressions for owned v1.3.2 Studio modules:
    `looper_view.js`, `controller_companion.js`, `warp_ui.js`, `stem_separate.js`,
    `slice_midi.js`, and `hypnojam.js`.
  - Strict isolation contract check for `scripts/release_e2e_gate.py`.

Opt-in live Real-Chrome + Real-Engine Playwright stress matrix (`HYPNOMIX_LIVE_BROWSER_E2E=1`):
  - Builds a fresh isolated scratch session on port 56981 (Dummy audio backend) with an
    imported stereo 440 Hz test WAV clip, an audio group bus, and a MIDI track with notes.
  - Boots an isolated `hypnomix app --daw --port 18791 --no-open` against that session.
  - Drives real Google Chrome via Playwright (`channel="chrome"`, `headless=True`) across
    every Studio view, workflow, responsive width (1440x900, 1280x800, 900x700, 390x844),
    both dark and light themes, and app pages (`/#create`, `/#store`, `/#wiki`, `/#setup`).
  - Asserts 0 pageerrors, 0 console errors, 0 HTTP >= 400 responses, 0 horizontal overflow,
    0 real home-path or secret leaks in rendered DOM, and reports tab-switch timings.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import wave
from pathlib import Path

from tests import _isolate
from tests._browserjob import needs_browser, skip_or_fail
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"
DAW_JS = DAW / "js"
DAW_CSS = DAW / "css"
NODE = shutil.which("node")

OWNED_JS = (
    "hypnojam.js",
    "stem_separate.js",
    "slice_midi.js",
    "looper_view.js",
    "controller_companion.js",
    "warp_ui.js",
)

OWNED_CSS = (
    "hypnojam.css",
    "looper_view.css",
    "controller_companion.css",
)

ENGINE_SETUP_PORT = 56981
APP_HTTP_PORT = 18791


def _find_installed_engine() -> Path | None:
    env_bin = os.environ.get("HYPNOMIX_E2E_ENGINE")
    if env_bin and Path(env_bin).is_file():
        return Path(env_bin)
    return _isolate.real_engine_binary()


def _strip_css_comments(css: str) -> str:
    return re.sub(r"/\*[\s\S]*?\*/", lambda m: "\n" * m.group(0).count("\n"), css)


def _run_node_json(script: str) -> dict:
    assert NODE is not None
    proc = subprocess.run(
        [NODE, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=_timeouts.scaled(30),
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"Node script failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    out = proc.stdout.strip()
    return json.loads(out) if out else {}


def _write_test_wav(path: Path, sr: int = 48000, secs: float = 2.0, freq: float = 440.0, amp: float = 0.25) -> None:
    n = int(sr * secs)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            env = min(1.0, i / (0.01 * sr), (n - 1 - i) / (0.01 * sr))
            s = int(max(-32767, min(32767, round(32767.0 * amp * env * math.sin(2.0 * math.pi * freq * i / sr)))))
            frames += struct.pack("<hh", s, s)
        wf.writeframes(bytes(frames))


class _RpcClient:
    def __init__(self, url: str):
        self.url = url
        self._id = 0

    def raw(self, method: str, params: dict, timeout: float = 30.0) -> dict:
        self._id += 1
        req = urllib.request.Request(
            self.url,
            data=json.dumps({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())

    def call(self, tool: str, args: dict, timeout: float = 30.0) -> dict:
        r = self.raw("tools/call", {"name": tool, "arguments": args}, timeout=timeout)
        if "error" in r:
            raise RuntimeError(f"{tool} rpc error: {r['error']}")
        res = r.get("result") or {}
        if res.get("isError"):
            raise RuntimeError(f"{tool} tool error: {res}")
        return res.get("structuredContent") or {}


def _wait_http(url: str, timeout_s: float = 30.0) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as r:
                if r.status < 500:
                    return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError(f"Timed out waiting for {url}")


class TestV132Safari15AndStaticInvariants(unittest.TestCase):
    """Static JS/CSS invariants for Safari 15.6 / Intel macOS 12.7.6 WKWebView and gate hygiene."""

    def test_all_daw_js_pass_node_syntax_check(self) -> None:
        if not NODE:
            self.skipTest("node is not installed")
        js_files = sorted(DAW_JS.glob("*.js"))
        self.assertGreaterEqual(len(js_files), 60)
        failures = []
        for path in js_files:
            res = subprocess.run([NODE, "--check", str(path)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
            if res.returncode != 0:
                failures.append(f"{path.name}: {res.stderr.strip()}")
        self.assertEqual(failures, [], f"JS syntax failures: {failures}")

    def test_no_safari156_js_hazards_across_all_daw_js(self) -> None:
        hazards = [
            ("regex_lookbehind", re.compile(r"\(\?<[=!]")),
            ("es2023_array_copy_method", re.compile(r"\.(?:toSorted|toReversed|toSpliced)\s*\(")),
            ("es2024_groupBy", re.compile(r"\b(?:Object|Map)\.groupBy\s*\(")),
            ("es2024_promise_withResolvers", re.compile(r"\bPromise\.withResolvers\s*\(")),
            ("safari16_abortSignal_timeout", re.compile(r"\bAbortSignal\.timeout\s*\(")),
            ("safari17_checkVisibility", re.compile(r"\.checkVisibility\s*\(")),
            ("safari154_array_at", re.compile(r"\.at\s*\(")),
            ("safari164_static_block", re.compile(r"^\s*static\s*\{", re.M)),
        ]
        found = []
        for path in sorted(DAW_JS.glob("*.js")):
            lines = path.read_text(encoding="utf-8").splitlines()
            for idx, line in enumerate(lines, 1):
                stripped = line.strip()
                if stripped.startswith("//") or stripped.startswith("*"):
                    continue
                for label, rx in hazards:
                    if rx.search(line):
                        found.append(f"{path.name}:{idx} ({label}): {stripped[:80]}")
        self.assertEqual(found, [], f"Safari 15.6 JS hazards found: {found}")

    def test_owned_css_safari156_and_responsive_invariants(self) -> None:
        for name in OWNED_CSS:
            raw = (DAW_CSS / name).read_text(encoding="utf-8")
            clean = _strip_css_comments(raw)
            lines = clean.splitlines()

            self.assertEqual(clean.count("{"), clean.count("}"), f"Unbalanced braces in {name}")
            self.assertNotIn("color-mix(", clean, f"{name} must not depend on color-mix() for Safari 15.6")
            self.assertNotIn(":has(", clean, f"{name} must not require :has() for layout")
            self.assertNotIn("light-dark(", clean, f"{name} must not use light-dark()")
            for bad_var in ("var(--sans)", "var(--fs-sm)", "var(--ln)"):
                self.assertNotIn(bad_var, clean, f"{name} uses undefined {bad_var}")

            for idx, line in enumerate(lines, 1):
                prev = lines[idx - 2] if idx >= 2 else ""
                self.assertIsNone(
                    re.search(r"(?:^|[\s{;])&[\s.:#\[>+~]", line),
                    f"Safari 15.6 unsupported CSS nesting in {name}:{idx}: {line.strip()}",
                )
                if "@media" in line:
                    self.assertIsNone(
                        re.search(r"(?:width|height)\s*[<>]=?|[<>]=?\s*\d+px", line),
                        f"Safari 15.6 unsupported media range syntax in {name}:{idx}: {line.strip()}",
                    )
                if re.search(r"(?<!-webkit-)user-select\s*:", line):
                    self.assertTrue(
                        "-webkit-user-select" in line or "-webkit-user-select" in prev,
                        f"Missing -webkit-user-select prefix in {name}:{idx}",
                    )
                if re.search(r"(?<!-webkit-)backdrop-filter\s*:", line):
                    self.assertTrue(
                        "-webkit-backdrop-filter" in line or "-webkit-backdrop-filter" in prev,
                        f"Missing -webkit-backdrop-filter prefix in {name}:{idx}",
                    )
                if re.search(r"(?<!-webkit-)appearance\s*:\s*none", line):
                    self.assertTrue(
                        "-webkit-appearance" in line or "-webkit-appearance" in prev,
                        f"Missing -webkit-appearance prefix in {name}:{idx}",
                    )

        cc_css = (DAW_CSS / "controller_companion.css").read_text(encoding="utf-8")
        self.assertIn("minmax(min(300px, 100%), 1fr)", cc_css)
        self.assertIn(".cc-tour-layer {\n    left: 16px;\n    right: 16px;", cc_css)

    def test_release_e2e_gate_enforces_strict_isolation_and_dummy_backend(self) -> None:
        gate_src = (ROOT / "scripts" / "release_e2e_gate.py").read_text(encoding="utf-8")
        for key in (
            '"HOME": str(fake_home)',
            '"HYPNOMIX_HOME"',
            '"HYPNOMIX_APP_HOME"',
            '"HYPNOMIX_USER_HOME"',
            '"HYPNOMIX_DISKCARE": "off"',
            '"OPENBLAS_NUM_THREADS": "1"',
            '"None (Dummy)"',
        ):
            self.assertIn(key, gate_src, f"release_e2e_gate.py missing {key}")
        for js_name in OWNED_JS:
            self.assertIn(f'"{js_name}"', gate_src, f"release_e2e_gate.py Layer 1 should syntax-check {js_name}")
        self.assertNotIn("port=8791", gate_src)
        self.assertNotIn("port=4820", gate_src)


@unittest.skipUnless(NODE is not None, "requires node")
class TestV132OwnedModulesNodeBehavior(unittest.TestCase):
    """Fast cross-platform Node VM regressions for owned v1.3.2 Studio JS fixes."""

    def test_looper_view_tracks_expanded_slot_count_and_pauses_when_hidden(self) -> None:
        script = f"""
const fs = require('fs');
const vm = require('vm');
let canvasDraws = 0;
function makeClassList() {{
  const s = new Set();
  return {{
    add(...xs) {{ xs.forEach(x => s.add(x)); }},
    remove(...xs) {{ xs.forEach(x => s.delete(x)); }},
    toggle(x, f) {{ if (f === undefined) {{ if (s.has(x)) s.delete(x); else s.add(x); }} else if (f) s.add(x); else s.delete(x); }},
    contains(x) {{ return s.has(x); }},
  }};
}}
function makeCtx() {{
  return {{
    save() {{}}, restore() {{}}, scale() {{}}, setTransform() {{}}, clearRect() {{ canvasDraws++; }},
    beginPath() {{}}, arc() {{}}, closePath() {{}}, stroke() {{}}, fill() {{}},
    moveTo() {{}}, lineTo() {{}}, fillRect() {{}}, fillText() {{}},
    createRadialGradient() {{ return {{ addColorStop() {{}} }}; }},
    createLinearGradient() {{ return {{ addColorStop() {{}} }}; }},
  }};
}}
function makeEl(tag) {{
  const listeners = {{}};
  return {{
    tagName: String(tag || 'div').toUpperCase(), nodeType: 1, children: [], attrs: {{}},
    style: {{ setProperty() {{}} }}, dataset: {{}}, classList: makeClassList(),
    textContent: '', value: '', hidden: false, disabled: false, width: 148, height: 148,
    setAttribute(k, v) {{ this.attrs[k] = String(v); }},
    getAttribute(k) {{ return this.attrs[k] || null; }},
    addEventListener(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
    removeEventListener() {{}},
    dispatchEvent(e) {{ (listeners[e.type] || []).forEach(fn => fn(e)); }},
    click() {{ this.dispatchEvent({{ type: 'click', preventDefault() {{}}, stopPropagation() {{}} }}); }},
    append(...xs) {{ xs.forEach(x => {{ if (x && x.nodeType) this.children.push(x); }}); }},
    appendChild(x) {{ if (x) this.children.push(x); return x; }},
    replaceChildren(...xs) {{ this.children = []; this.append(...xs); }},
    getContext() {{ return makeCtx(); }},
    get options() {{ return this.children; }},
    set className(v) {{ String(v || '').split(/\\s+/).filter(Boolean).forEach(c => this.classList.add(c)); }},
    get className() {{ return ''; }},
  }};
}}
const slots = Array.from({{ length: 16 }}, (_, i) => ({{
  slot: i, state: i === 0 ? 'playing' : 'empty', has_audio: i === 0, layers: i === 0 ? 1 : 0,
  bars: 4, level: 0.85, speed: 1, reverse: false, muted: false, solo: false, can_undo: false,
  assignedSource: 'follow', effectiveInput: 'drums', waveform: new Float32Array(64),
}}));
const listeners = {{}};
let clearSyncSlots = [];
let rafCb = null;
const appEl = makeEl('div');
appEl.dataset.view = 'looper';
const doc = {{
  hidden: false,
  body: makeEl('body'),
  createElement: makeEl,
  createTextNode: (t) => ({{ nodeType: 3, textContent: String(t) }}),
  getElementById: (id) => (id === 'app' ? appEl : null),
  addEventListener() {{}},
  removeEventListener() {{}},
}};
const sandbox = {{
  console, Math, JSON, Number, String, Boolean, Array, Object, Set, Map, Float32Array, Promise,
  document: doc,
  performance: {{ now: () => 1000 }},
  requestAnimationFrame(fn) {{ rafCb = fn; return 1; }},
  cancelAnimationFrame() {{ rafCb = null; }},
  setInterval() {{ return 1; }},
  clearInterval() {{}},
  setTimeout() {{ return 1; }},
  clearTimeout() {{}},
  fetch: (url, opts) => {{
    if (String(url).includes('/api/daw/push/looper') && opts && opts.body) {{
      const b = JSON.parse(opts.body);
      if (b.action === 'clear') clearSyncSlots.push(b.slot);
    }}
    return Promise.resolve({{ ok: true, json: () => Promise.resolve({{}}) }});
  }},
  HX: {{
    S: {{ session: {{ tempo: 120 }} }},
    looperAudio: {{
      getState: () => ({{
        timingMode: 'grid', tempo: 120, globalInput: 'drums', monitor: false, metronome: false,
        cycleOrder: 'rec_play_overdub', defaultBars: 4, quantize: '1 Bar', selectedSlot: 0,
        masterDurationSec: null, impliedBpm: null, availableInputs: [], slots,
      }}),
      on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); return () => {{}}; }},
      clearAll() {{}},
      getSlotPhase: () => 0,
      getSlotPeaks: () => new Float32Array(64),
      getInputLevels: () => ({{ left: 0.2, right: 0.2, peak: 0.2 }}),
      listAudioInputs() {{}},
    }},
  }},
}};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
const ctx = vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(str(DAW_JS / "looper_view.js"))}, 'utf8'), ctx);
const host = makeEl('section');
sandbox.HX.looperView.mount(host);
function findByClass(node, cls) {{
  if (node.classList && node.classList.contains(cls)) return node;
  for (const ch of (node.children || [])) {{
    const r = findByClass(ch, cls);
    if (r) return r;
  }}
  return null;
}}
const badge = findByClass(host, 'lp-meta-pill');
const badgeText = badge ? badge.textContent : '';
const drawsBefore = canvasDraws;
doc.hidden = true;
if (rafCb) rafCb();
const drawsWhileHidden = canvasDraws - drawsBefore;
doc.hidden = false;
appEl.dataset.view = 'arrange';
if (rafCb) rafCb();
const drawsWhileInactiveView = canvasDraws - drawsBefore;
appEl.dataset.view = 'looper';
if (rafCb) rafCb();
const drawsWhileActive = canvasDraws - drawsBefore;
const clearBtn = findByClass(host, 'is-clear');
if (clearBtn) clearBtn.click();
sandbox.HX.looperView.unmount();
process.stdout.write(JSON.stringify({{
  badgeText, drawsWhileHidden, drawsWhileInactiveView, drawsWhileActive, clearSyncCount: clearSyncSlots.length
}}));
"""
        res = _run_node_json(script)
        self.assertEqual(res["badgeText"], "1 / 16 ACTIVE")
        self.assertEqual(res["drawsWhileHidden"], 0)
        self.assertEqual(res["drawsWhileInactiveView"], 0)
        self.assertGreater(res["drawsWhileActive"], 0)
        self.assertEqual(res["clearSyncCount"], 16)

    def test_warp_ui_marker_chip_uses_high_contrast_ink_in_light_theme(self) -> None:
        script = f"""
const fs = require('fs');
const vm = require('vm');
function makeEl(tag) {{
  let _tx = '';
  const el = {{
    tagName: String(tag || 'div').toUpperCase(), kids: [], attrs: {{}}, style: {{}},
    value: '', hidden: false, disabled: false,
    get textContent() {{ return _tx; }},
    set textContent(v) {{ _tx = String(v || ''); if (_tx === '') this.kids = []; }},
    classList: {{ add() {{}}, toggle() {{}}, contains() {{ return false; }} }},
    setAttribute(k, v) {{ this.attrs[k] = String(v); }},
    getAttribute(k) {{ return this.attrs[k] || null; }},
    append(...xs) {{ xs.forEach(x => this.kids.push(x)); }},
    addEventListener() {{}},
  }};
  return el;
}}
const doc = {{
  documentElement: {{ dataset: {{ theme: 'light' }} }},
  createElement: makeEl,
}};
const clip = {{ id: 'c1', name: 'Vox', kind: 'audio', start: 0, len: 4, warped: true, warpMarkers: [{{ sourceBeat: 1, targetBeat: 1 }}] }};
const HX = {{
  S: {{ session: {{ tempo: 120 }} }},
  mcp: {{ connected: false, tools: [] }},
  findClip: () => ({{ clip, track: {{ id: 't1' }} }}),
  h(sel, attrs, ...kids) {{
    const el = makeEl('div');
    if (attrs && attrs.style) el.style = attrs.style;
    kids.flat().forEach(k => {{ if (k) el.append(k); }});
    return el;
  }},
}};
const sandbox = {{ window: null, document: doc, HX, console, Math, Number, Array, Object }};
sandbox.window = sandbox;
const ctx = vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(str(DAW_JS / "warp_ui.js"))}, 'utf8'), ctx);
const rowsLight = HX.warp.inspectorRows({{ id: 't1' }}, clip);
const markerListLight = rowsLight[1].kids[3];
const lightColor = markerListLight.kids[0].style.color;
doc.documentElement.dataset.theme = 'dark';
HX.warp.syncInspector(clip);
const darkColor = markerListLight.kids[0].style.color;
process.stdout.write(JSON.stringify({{ lightColor, darkColor }}));
"""
        res = _run_node_json(script)
        self.assertEqual(res["lightColor"], "#5c4100")
        self.assertEqual(res["darkColor"], "#f2c94c")

    def test_stem_separate_and_slice_midi_expose_all_clip_menu_workflows(self) -> None:
        script = f"""
const fs = require('fs');
const vm = require('vm');
const commits = [];
const tracks = [{{ id: 't1', name: 'Audio 1', kind: 'audio', clips: [{{ id: 'c1', name: 'Loop', kind: 'audio', start: 0, len: 4, sourcePath: '/tmp/sample.wav' }}] }}];
const HX = {{
  S: {{ session: {{ tempo: 120, tracks }}, ui: {{}} }},
  opHandlers: {{}},
  mcp: {{ connected: false, tools: [] }},
  api: {{ inApp: false }},
  select() {{}},
  emit() {{}},
  toast() {{}},
  log() {{}},
  commit(label, ops) {{
    commits.push({{ label, ops }});
    ops.forEach(o => HX.opHandlers[o.param].apply(o, o.after));
    return Promise.resolve();
  }},
}};
const sandbox = {{ window: null, HX, console, Math, Number, Array, Object, Set, Float32Array, Promise, setTimeout }};
sandbox.window = sandbox;
const ctx = vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(str(DAW_JS / "stem_separate.js"))}, 'utf8'), ctx);
vm.runInContext(fs.readFileSync({json.dumps(str(DAW_JS / "slice_midi.js"))}, 'utf8'), ctx);
const menu = HX.sliceMidi.menuItems(tracks[0], tracks[0].clips[0]).map(x => x.label || '---');
(async () => {{
  await HX.stemSeparate.separateClip(tracks[0], tracks[0].clips[0], '4stem');
  const afterStemCount = tracks.length;
  // Undo stem split
  const stemOp = commits[commits.length - 1].ops[0];
  HX.opHandlers[stemOp.param].apply(stemOp, stemOp.before);
  const afterUndoCount = tracks.length;
  await HX.sliceMidi.convertClip(tracks[0], tracks[0].clips[0], 'melody');
  const afterMidiCount = tracks.length;
  process.stdout.write(JSON.stringify({{ menu, afterStemCount, afterUndoCount, afterMidiCount }}));
}})();
"""
        res = _run_node_json(script)
        self.assertIn("Slice to MIDI Track", res["menu"])
        self.assertIn("Audio → Drums", res["menu"])
        self.assertIn("Audio → Melody", res["menu"])
        self.assertIn("Audio → Harmony", res["menu"])
        self.assertIn("Separate Stems (4-Stem: Drums/Bass/Vocals/Other)", res["menu"])
        self.assertIn("Separate Stems (6-Stem: +Guitar/Piano)", res["menu"])
        self.assertIn("Separate Stems (Vocals / Instrumental)", res["menu"])
        self.assertEqual(res["afterStemCount"], 5)
        self.assertEqual(res["afterUndoCount"], 1)
        self.assertEqual(res["afterMidiCount"], 2)

    def test_controller_companion_bypassed_fx_stays_honest_and_hypnojam_lifecycle(self) -> None:
        script = f"""
const fs = require('fs');
const vm = require('vm');
function makeClassList() {{
  const s = new Set();
  return {{
    add(...xs) {{ xs.forEach(x => s.add(x)); }},
    remove(...xs) {{ xs.forEach(x => s.delete(x)); }},
    toggle(x, f) {{ if (f === undefined) {{ if (s.has(x)) s.delete(x); else s.add(x); }} else if (f) s.add(x); else s.delete(x); }},
    contains(x) {{ return s.has(x); }},
    toString() {{ return Array.from(s).join(' '); }},
  }};
}}
function makeEl(tag) {{
  const listeners = {{}};
  const attrs = {{}};
  const node = {{
    tagName: String(tag || 'div').toUpperCase(), nodeType: 1, children: [], parentNode: null,
    style: {{ setProperty() {{}} }}, dataset: {{}}, classList: makeClassList(),
    textContent: '', value: '', hidden: false, disabled: false, checked: false,
    setAttribute(k, v) {{ attrs[k] = String(v); if (k === 'class') String(v).split(/\\s+/).filter(Boolean).forEach(c => this.classList.add(c)); }},
    getAttribute(k) {{ return k in attrs ? attrs[k] : null; }},
    removeAttribute(k) {{ delete attrs[k]; }},
    addEventListener(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
    removeEventListener() {{}},
    dispatchEvent(e) {{ (listeners[e.type] || []).forEach(fn => fn(e)); }},
    click() {{ this.dispatchEvent({{ type: 'click', preventDefault() {{}}, stopPropagation() {{}} }}); }},
    append(...xs) {{ xs.forEach(x => this.appendChild(x)); }},
    appendChild(x) {{
      if (!x) return x;
      if (typeof x === 'string') {{ this.textContent += x; return x; }}
      x.parentNode = this;
      this.children.push(x);
      return x;
    }},
    removeChild(x) {{
      const i = this.children.indexOf(x);
      if (i >= 0) this.children.splice(i, 1);
      if (x) x.parentNode = null;
      return x;
    }},
    replaceChildren(...xs) {{ this.children = []; this.append(...xs); }},
    get firstChild() {{ return this.children[0] || null; }},
    focus() {{}},
    set className(v) {{ String(v || '').split(/\\s+/).filter(Boolean).forEach(c => this.classList.add(c)); }},
    get className() {{ return this.classList.toString(); }},
  }};
  return node;
}}
const body = makeEl('body');
const doc = {{
  readyState: 'complete', hidden: false, body, activeElement: null,
  createElement: makeEl,
  createElementNS: (_, t) => makeEl(t),
  createTextNode: (t) => ({{ nodeType: 3, textContent: String(t) }}),
  getElementById: () => null,
  addEventListener() {{}},
  removeEventListener() {{}},
}};
let clearedIntervals = 0;
const sandbox = {{
  console, Math, JSON, Number, String, Boolean, Array, Object, Set, Map, Promise,
  document: doc,
  localStorage: {{ getItem: () => null, setItem() {{}} }},
  setInterval: () => 42,
  clearInterval: () => {{ clearedIntervals++; }},
  HX: {{ S: {{ session: {{ tracks: [] }} }}, toast() {{}} }},
}};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
const ctx = vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(str(DAW_JS / "hypnojam.js"))}, 'utf8'), ctx);
sandbox.HX.hypnoJam.open();
const opened = sandbox.HX.hypnoJam.getState().open;
sandbox.HX.hypnoJam.setConfig({{ role: 1, prompt: 'warm analog bass', audio_follow: 1.25 }});
const mid = sandbox.HX.hypnoJam.getState();
sandbox.HX.hypnoJam.close();
const closed = !sandbox.HX.hypnoJam.getState().open;
process.stdout.write(JSON.stringify({{
  opened, role: mid.role, prompt: mid.prompt, audio_follow: mid.audio_follow, closed, clearedIntervals
}}));
"""
        res = _run_node_json(script)
        self.assertTrue(res["opened"])
        self.assertEqual(res["role"], 1)
        self.assertEqual(res["prompt"], "warm analog bass")
        self.assertAlmostEqual(res["audio_follow"], 1.25)
        self.assertTrue(res["closed"])
        # Verify controller_companion.js checks current bypass state on slider input
        cc_src = (DAW_JS / "controller_companion.js").read_text(encoding="utf-8")
        self.assertIn("valEl.textContent = curByp ? 'BYP' : formatSmartFxVal(sp, nv);", cc_src)
        self.assertIn("card.classList.toggle('is-engaged', !curByp &&", cc_src)


_LIVE_PLAYWRIGHT_DRIVER = r'''
import json
import sys
import time
from playwright.sync_api import sync_playwright

app_port = int(sys.argv[1])
real_user = sys.argv[2]

report = {
    "pageerrors": [],
    "console_errors": [],
    "http_errors": [],
    "workflows": {},
    "responsive": {},
    "timings_ms": {},
    "app_pages": {},
    "dom_leaks": [],
}

SECRET_MARKERS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "sk-ant-", "BEGIN PRIVATE KEY")

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()

    page.on("pageerror", lambda err: report["pageerrors"].append(str(err)))
    page.on("console", lambda msg: report["console_errors"].append(msg.text) if msg.type == "error" else None)
    page.on("response", lambda resp: report["http_errors"].append({
        "status": resp.status, "url": resp.url, "method": resp.request.method
    }) if resp.status >= 400 else None)

    page.goto(f"http://127.0.0.1:{app_port}/daw/", wait_until="load", timeout=30000)
    page.wait_for_function(
        "() => window.HX && HX.mcp && HX.mcp.connected && HX.S && HX.S.session && HX.S.session.tracks && HX.S.session.tracks.length >= 2",
        timeout=25000,
    )
    page.wait_for_timeout(500)

    # 1. Arrange: clip select, Clip Editor, Clip Gain drag, Clip Mute M toggle, zoom, undo/redo, markers
    arr = page.evaluate("""() => {
        const tracks = HX.S.session.tracks || [];
        const audioTrack = tracks.find(t => t.kind === 'audio' && t.clips && t.clips.length);
        const clip = audioTrack && audioTrack.clips[0];
        if (!audioTrack || !clip) return { ok: false, reason: 'no audio clip' };
        HX.select(audioTrack.id, clip.id);
        const clipTab = document.querySelector('#devices button[data-b="clip"]');
        if (clipTab) clipTab.click();
        const gainSlider = document.querySelector('#devices input[type="range"][aria-label*="Clip gain" i], #devices input[type="range"]');
        const muteBtn = document.getElementById('clipMuteBtn');
        const beforeGain = Number(clip.gainDb || 0);
        if (gainSlider) {
            gainSlider.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
            gainSlider.value = '-6';
            gainSlider.dispatchEvent(new Event('input', { bubbles: true }));
            gainSlider.dispatchEvent(new Event('change', { bubbles: true }));
        }
        const afterGain = Number(clip.gainDb || 0);
        const muteBefore = !!clip.muted;
        if (muteBtn) muteBtn.click();
        const muteAfterBtn = !!clip.muted;
        const undoBtn = document.getElementById('btnUndo');
        const redoBtn = document.getElementById('btnRedo');
        const undoEnabled = undoBtn ? !undoBtn.disabled : false;
        if (undoBtn && !undoBtn.disabled) undoBtn.click();
        const redoEnabled = redoBtn ? !redoBtn.disabled : false;
        if (redoBtn && !redoBtn.disabled) redoBtn.click();
        if (clip.muted && muteBtn) muteBtn.click();
        const zoomBefore = Number(HX.S.ui && HX.S.ui.zoom || 0);
        const zSlider = document.querySelector('#viewArrange input[type="range"]');
        if (zSlider) {
            zSlider.value = String(Math.min(parseFloat(zSlider.max) || 64, (parseFloat(zSlider.value) || 12) + 8));
            zSlider.dispatchEvent(new Event('input', { bubbles: true }));
        }
        const zoomAfter = Number(HX.S.ui && HX.S.ui.zoom || 0);
        const locBefore = (HX.S.session.locators || []).length;
        const locBtn = document.getElementById('btnCreateLocator');
        if (locBtn) locBtn.click();
        else if (HX.locators && typeof HX.locators.add === 'function') HX.locators.add(0, 'Chorus 1');
        const locAfter = (HX.S.session.locators || []).length;
        return {
            ok: true,
            clipTabFound: !!clipTab,
            gainSliderFound: !!gainSlider,
            beforeGain, afterGain,
            muteBtnFound: !!muteBtn, muteBefore, muteAfterBtn,
            undoEnabled, redoEnabled,
            zoomBefore, zoomAfter,
            locBefore, locAfter,
        };
    }""")
    page.keyboard.press("m")
    page.wait_for_timeout(120)
    page.keyboard.press("m")
    report["workflows"]["arrange"] = arr

    # 2. Clip right-click menu (AI Stem Split, Audio-to-MIDI, MIDI Freeze, MPE lanes)
    report["workflows"]["clip_menu_mpe_freeze"] = page.evaluate("""() => {
        const tracks = HX.S.session.tracks || [];
        const audioTrack = tracks.find(t => t.kind === 'audio' && t.clips && t.clips.length);
        const midiTrack = tracks.find(t => t.kind === 'midi' && t.clips && t.clips.length);
        const menuLabels = (audioTrack && HX.sliceMidi && HX.sliceMidi.menuItems)
            ? HX.sliceMidi.menuItems(audioTrack, audioTrack.clips[0]).map(x => x.label || '---')
            : [];
        let mpeVisible = false, mpeLaneTabs = [], mpeSwitchedTo = null;
        if (midiTrack && midiTrack.clips && midiTrack.clips[0]) {
            HX.select(midiTrack.id, midiTrack.clips[0].id);
            const clipTab = document.querySelector('#devices button[data-b="clip"]');
            if (clipTab && !clipTab.classList.contains('on')) clipTab.click();
            const laneBar = document.querySelector('#devices .pr-lane-tabs');
            const tabs = Array.from(document.querySelectorAll('#devices .pr-lane-tab'));
            mpeLaneTabs = tabs.map(b => (b.textContent || '').trim());
            const bendBtn = tabs.find(b => /Pitch Bend/i.test(b.textContent || ''));
            if (bendBtn) bendBtn.click();
            mpeSwitchedTo = HX.pianoRoll && HX.pianoRoll.getExpressionLane ? HX.pianoRoll.getExpressionLane() : null;
            mpeVisible = !!(laneBar && /MPE/i.test(laneBar.getAttribute('aria-label') || '') && bendBtn && mpeSwitchedTo === 'bend');
        }
        return {
            menuLabels,
            hasFreeze: typeof HX.toggleFreeze === 'function',
            hasMidiTrack: !!midiTrack,
            mpeVisible,
            mpeLaneTabs,
            mpeSwitchedTo,
        };
    }""")

    # 3. Simple Mode default -> Advanced toggle, Emulators, Tools menu, Quick Gemini AI card, Device Bar & Picker
    report["workflows"]["device_bar_and_picker"] = page.evaluate("""() => {
        const simpleDefault = document.documentElement.dataset.layoutMode === 'simple';
        const quickAiCardPresent = !!document.getElementById('asQuickAiCard');
        const toolsMenuPresent = !!document.getElementById('btnToolsMenu') && document.querySelectorAll('#toolsPop [data-tool-action]').length >= 14;
        const emuChecks = {};
        if (HX.emulator && typeof HX.emulator.set === 'function') {
            for (const eid of ['gb', 'logic', 'pt', 'ableton', 'default']) {
                HX.emulator.set(eid);
                emuChecks[eid] = (document.documentElement.dataset.emulator || 'default') === eid;
            }
        }
        const simpleBtn = document.getElementById('btnSimpleMode');
        if (simpleBtn && document.documentElement.dataset.layoutMode === 'simple') simpleBtn.click();
        const advancedAfterToggle = document.documentElement.dataset.layoutMode === 'advanced';
        const tracks = HX.S.session.tracks || [];
        const audioTrack = tracks.find(t => t.kind === 'audio');
        if (audioTrack) HX.select(audioTrack.id, null);
        const devTab = document.querySelector('#devices button[data-b="devices"]');
        if (devTab) devTab.click();
        const addBtn = document.querySelector('#devices .dev-add');
        let pickerOpened = false, multiWordItems = 0;
        if (addBtn) {
            addBtn.click();
            const q = document.querySelector('.hx-pick input');
            if (q) {
                pickerOpened = true;
                q.value = 'eq';
                q.dispatchEvent(new Event('input', { bubbles: true }));
                multiWordItems = document.querySelectorAll('.hx-pick .pick-item').length;
            }
            document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
        }
        const plugBtn = Array.from(document.querySelectorAll('#browser button')).find(b => /plug-?ins|audio effects/i.test(b.textContent || ''));
        if (plugBtn) plugBtn.click();
        const draggables = document.querySelectorAll('[draggable="true"]').length;
        const devRect = document.getElementById('devices')?.getBoundingClientRect();
        return {
            simpleDefault, quickAiCardPresent, toolsMenuPresent, emuChecks, advancedAfterToggle,
            pickerOpened, multiWordItems, draggables,
            devW: devRect ? Math.round(devRect.width) : 0,
            devH: devRect ? Math.round(devRect.height) : 0,
        };
    }""")

    def switch_view(view_name):
        t0 = time.perf_counter()
        page.evaluate(f"() => {{ if (HX.setView) HX.setView('{view_name}'); }}")
        page.wait_for_function(f"() => document.getElementById('app').dataset.view === '{view_name}'", timeout=10000)
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        dt = round((time.perf_counter() - t0) * 1000.0, 2)
        report["timings_ms"][f"switch_to_{view_name}"] = dt
        return dt

    # 4. Session View
    switch_view("session")
    page.wait_for_timeout(150)
    report["workflows"]["session_view"] = page.evaluate("""() => {
        const slots = document.querySelectorAll('#viewSession .slot, #viewSession .cslot, #viewSession [data-slot]').length;
        const scenes = document.querySelectorAll('#viewSession .scene-btn, #viewSession .scn-play, #viewSession .scene').length;
        const autoBtn = Array.from(document.querySelectorAll('#viewSession button')).find(b => /Auto Scenes/i.test(b.textContent || ''));
        return {
            slots, scenes,
            hasAutoScenes: !!autoBtn,
            hasCopyPaste: !!(HX.clipClipboard || HX.copyClip || HX.pasteClip || HX.arrangeSessionClipboard),
        };
    }""")

    # 5. Mixer (collapsible groups, faders, pan, mute/solo, sends, meters)
    switch_view("mixer")
    page.wait_for_timeout(150)
    report["workflows"]["mixer"] = page.evaluate("""() => {
        const stripsCollapsed = document.querySelectorAll('#viewMixer .strip').length;
        const foldBtns = document.querySelectorAll('#viewMixer .mx-grp-fold');
        if (foldBtns.length) foldBtns[0].click();
        const stripsExpanded = document.querySelectorAll('#viewMixer .strip').length;
        const labels = Array.from(document.querySelectorAll('#viewMixer .strip button')).map(b => b.textContent.trim());
        const faders = document.querySelectorAll('#viewMixer .fader, #viewMixer input[type="range"]').length;
        const pans = document.querySelectorAll('#viewMixer .pan, #viewMixer [data-info*="Pan" i]').length;
        const sends = document.querySelectorAll('#viewMixer .s-sends').length;
        const meters = document.querySelectorAll('#viewMixer canvas, #viewMixer .meter').length;
        return {
            stripsCollapsed, foldBtns: foldBtns.length, stripsExpanded,
            hasMute: labels.includes('M'), hasSolo: labels.includes('S'),
            faders, pans, sends, meters,
        };
    }""")

    # 6. Review & Record views (including Assistant bar geometry + Topbar More popover hit-test)
    switch_view("review")
    page.wait_for_timeout(150)
    report["workflows"]["review"] = page.evaluate("""() => {
        const vis = el => {
            if (!el || el.hidden) return false;
            const cs = getComputedStyle(el);
            if (cs.display === 'none' || cs.visibility === 'hidden') return false;
            const r = el.getBoundingClientRect();
            return r.width > 0 || r.height > 0;
        };
        const asEl = document.getElementById('assistant');
        const asBtns = asEl ? Array.from(asEl.querySelectorAll('button')).filter(vis) : [];
        const asClipped = asBtns.filter(b => b.scrollWidth > b.clientWidth + 2).map(b => b.id || b.className);
        const asZeroSvg = [];
        for (const b of asBtns) {
            for (const s of b.querySelectorAll('svg')) {
                const sr = s.getBoundingClientRect();
                if (sr.width < 8 || sr.height < 8) asZeroSvg.push(b.id || b.className);
            }
        }
        const topRight = document.getElementById('topbarRight');
        const btnTheme = document.getElementById('btnTheme');
        const themeOnBar = !!(topRight && btnTheme && btnTheme.parentElement === topRight && vis(btnTheme));
        const blockedMoreItems = [];
        const moreBtn = topRight && topRight.querySelector('.hx-more-btn');
        const morePop = topRight && topRight.querySelector('.hx-more-pop');
        if (moreBtn && vis(moreBtn) && morePop) {
            moreBtn.click();
            for (const el of Array.from(morePop.children).filter(vis)) {
                const er = el.getBoundingClientRect();
                const hit = document.elementFromPoint(er.left + er.width / 2, er.top + er.height / 2);
                if (!hit || (!morePop.contains(hit) && hit !== morePop)) blockedMoreItems.push(el.id || el.className);
            }
            moreBtn.click();
        }
        return {
            visible: document.getElementById('app').dataset.view === 'review',
            textLen: (document.getElementById('viewReview')?.textContent || '').trim().length,
            asClipped, asZeroSvg, themeOnBar, blockedMoreItems,
        };
    }""")
    switch_view("record")
    report["workflows"]["record"] = page.evaluate("() => ({ visible: document.getElementById('app').dataset.view === 'record', textLen: (document.getElementById('viewRecord')?.textContent || '').trim().length })")

    # 7. DJ Mode (full-screen FX default, collapsible Dual-Deck Console, Pump, Trance Gate, Genres menu)
    switch_view("dj")
    page.wait_for_timeout(200)
    report["workflows"]["dj_mode"] = page.evaluate("""() => {
        const decksTog = document.getElementById('djDecksToggle');
        const decksCollapsedDefault = decksTog ? !decksTog.classList.contains('active') : false;
        if (decksTog && !decksTog.classList.contains('active')) decksTog.click();
        const crtCanvas = document.querySelector('.dj-hw-crt-slot canvas');
        const crtRect = crtCanvas ? crtCanvas.getBoundingClientRect() : null;
        const genresBtn = document.getElementById('djModeBtnGenres');
        let genresOpened = false, genresMenuItems = 0;
        if (genresBtn) {
            genresBtn.click();
            const menu = document.querySelector('.dj-genres-menu');
            genresOpened = !!(menu && !menu.hidden);
            genresMenuItems = menu ? menu.querySelectorAll('[role="menuitem"]').length : 0;
            genresBtn.click();
        }
        const txt = document.getElementById('viewDj')?.textContent || '';
        if (decksTog && decksTog.classList.contains('active')) decksTog.click();
        return {
            decksCollapsedDefault,
            crtW: crtRect ? Math.round(crtRect.width) : 0,
            crtH: crtRect ? Math.round(crtRect.height) : 0,
            genresOpened, genresMenuItems,
            hasPump: /pump/i.test(txt),
            hasTranceGate: /trance/i.test(txt),
        };
    }""")

    # 8. Looper View (real mouse pointer tap -> recording)
    switch_view("looper")
    page.wait_for_timeout(150)
    page.locator("#viewLooper .lp-wheel-btn").first.click()
    page.wait_for_timeout(120)
    report["workflows"]["looper_view"] = page.evaluate("""() => {
        const wheels = document.querySelectorAll('#viewLooper .lp-wheel-btn').length;
        const drumPads = document.querySelectorAll('#viewLooper .lp-drum-pad').length;
        const st = HX.looperAudio && HX.looperAudio.getState ? HX.looperAudio.getState() : null;
        const state0 = st && st.slots && st.slots[0] ? st.slots[0].state : null;
        if (HX.looperAudio) { HX.looperAudio.stopAll(); HX.looperAudio.clearAll(); }
        return { wheels, drumPads, state0 };
    }""")

    # 9. Modular Rack (full-screen default w/ hidden audition kbd toggle, Follow Song MIDI, Rec to Song, presets, undo/redo)
    switch_view("modular")
    page.wait_for_timeout(200)
    report["workflows"]["modular_rack"] = page.evaluate("""() => {
        const kbdTog = document.querySelector('#viewModular button[aria-label*="Toggle audition keyboard" i]');
        const kbdEl = document.querySelector('#viewModular [aria-label*="Playable mini-keyboard" i]');
        const kbdHiddenDefault = kbdEl ? (kbdEl.hidden || getComputedStyle(kbdEl).display === 'none') : false;
        if (kbdTog) kbdTog.click();
        const kbdVisibleAfter = kbdEl ? (!kbdEl.hidden && getComputedStyle(kbdEl).display !== 'none') : false;
        if (kbdTog) kbdTog.click();
        const followSel = document.querySelector('#viewModular select[aria-label*="Follow Song MIDI Track" i]');
        const followOpts = followSel ? Array.from(followSel.options).map(o => o.textContent) : [];
        const recBtn = document.querySelector('#viewModular button[aria-label*="Record Modular Rack" i]');
        const presetSel = document.querySelector('#viewModular select.mr-preset-select');
        const presetCount = presetSel ? presetSel.options.length : 0;
        if (presetSel && presetSel.options.length > 1) {
            presetSel.selectedIndex = 1;
            presetSel.dispatchEvent(new Event('change', { bubbles: true }));
        }
        const uBtn = document.querySelector('#viewModular button[aria-label*="Undo patch change" i]');
        const rBtn = document.querySelector('#viewModular button[aria-label*="Redo patch change" i]');
        const canUndo = uBtn ? !uBtn.disabled : false;
        if (uBtn && !uBtn.disabled) uBtn.click();
        const canRedo = rBtn ? !rBtn.disabled : false;
        if (rBtn && !rBtn.disabled) rBtn.click();
        return { kbdHiddenDefault, kbdVisibleAfter, followOpts, hasRecBtn: !!recBtn, presetCount, canUndo, canRedo };
    }""")

    # 10. Controller Companion (Push 3 Looper 32-track expansion, Page Right, Armed Record, Smart FX, Master DJ FX, LCD, Tour, Wheel, Scale, External MIDI, bottom toolbar)
    switch_view("controller")
    page.wait_for_timeout(200)
    report["workflows"]["controller_companion"] = page.evaluate("""() => {
        const out = {};
        out.bottomControllersBtn = !!document.getElementById('btnControllers');
        const looperMode = document.querySelector('#viewController .cc-mode-pill[data-push-mode="looper"]');
        if (looperMode) looperMode.click();
        const pageRight = Array.from(document.querySelectorAll('#viewController .cc-looper-page-btn')).find(b => b.textContent.includes('+Track'));
        const pagePill = document.querySelector('#viewController .cc-looper-page-pill');
        out.pageBefore = pagePill ? pagePill.textContent : null;
        if (pageRight) { for (let i = 0; i < 24; i++) pageRight.click(); }
        out.pageAfter = pagePill ? pagePill.textContent : null;
        out.slotCount = HX.looperAudio && HX.looperAudio.getState ? HX.looperAudio.getState().slots.length : 0;
        const armBtn = document.querySelector('#viewController .cc-looper-rec-btn');
        if (armBtn) armBtn.click();
        out.armPressed = armBtn ? armBtn.getAttribute('aria-pressed') : null;
        const tFx = document.querySelector('#viewController [data-looper-fx-btn="track"]');
        const mFx = document.querySelector('#viewController [data-looper-fx-btn="master"]');
        const panel = document.querySelector('#viewController .cc-looper-fx-panel');
        if (tFx) tFx.click();
        out.trackFxOpen = !!(panel && !panel.hidden);
        if (mFx) mFx.click();
        out.masterFxOpen = !!(panel && !panel.hidden);
        if (mFx) mFx.click();
        const lcdBtn = document.querySelector('#viewController [data-looper-lcd-toggle="true"]');
        out.lcdBefore = lcdBtn ? lcdBtn.textContent : null;
        if (lcdBtn) lcdBtn.click();
        out.lcdAfter = lcdBtn ? lcdBtn.textContent : null;
        const tourBtn = document.querySelector('#viewController [data-looper-tour-trigger="true"]');
        if (tourBtn) tourBtn.click();
        out.tourOpened = !!(HX.controllerCompanion && HX.controllerCompanion.getLooperTourState && HX.controllerCompanion.getLooperTourState().open);
        if (HX.controllerCompanion && HX.controllerCompanion.closeLooperTour) HX.controllerCompanion.closeLooperTour(false);
        const enc = document.querySelector('#viewController .cc-enc');
        if (enc) enc.dispatchEvent(new WheelEvent('wheel', { deltaY: -40, bubbles: true, cancelable: true }));
        out.hasWheelEncoder = !!enc;
        out.hasScale = !!(document.querySelector('#viewController .cc-scale-root') && document.querySelector('#viewController .cc-scale-name'));
        const extBtn = Array.from(document.querySelectorAll('#viewController .cc-switch-pill')).find(b => /External/i.test(b.textContent || ''));
        if (extBtn) extBtn.click();
        out.extMounted = !!document.querySelector('#viewController .cc-ext-body');
        out.extToolbar = !!document.querySelector('#viewController .cc-ext-toolbar');
        const p3Btn = Array.from(document.querySelectorAll('#viewController .cc-switch-pill')).find(b => /Push 3/i.test(b.textContent || ''));
        if (p3Btn) p3Btn.click();
        if (HX.looperAudio) { HX.looperAudio.stopAll(); HX.looperAudio.clearAll(); }
        return out;
    }""")

    # 11. HypnoJam MRT3 panel + Export dialog + Setup wizard
    switch_view("arrange")
    report["workflows"]["hypnojam"] = page.evaluate("""() => {
        if (!HX.hypnoJam) return { ok: false };
        HX.hypnoJam.open();
        const drawer = document.getElementById('hypnoJamDrawer');
        const opened = !!(drawer && !drawer.hidden);
        const bassBtn = drawer && drawer.querySelector('[data-role-preset="bass"]');
        if (bassBtn) bassBtn.click();
        const inp = document.getElementById('hjPromptInput');
        if (inp) {
            inp.value = 'warm analog synth bass groove';
            document.getElementById('hjApplyPrompt')?.click();
        }
        const st = HX.hypnoJam.getState();
        HX.hypnoJam.close();
        return { ok: true, opened, role: st.role, prompt: st.prompt, closed: !!(drawer && drawer.hidden) };
    }""")

    report["workflows"]["export_and_setup"] = page.evaluate("""() => {
        document.getElementById('btnQuickExport')?.click();
        const expOverlay = document.getElementById('exportOverlay');
        const exportOpened = !!(expOverlay && !expOverlay.hidden);
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
        if (expOverlay && !expOverlay.hidden) expOverlay.querySelector('button')?.click();
        return { exportOpened };
    }""")

    # 12. Responsive widths x dark/light themes x all 9 views
    views = ["arrange", "session", "mixer", "review", "record", "dj", "looper", "modular", "controller"]
    widths = [(1440, 900), (1280, 800), (900, 700), (390, 844)]
    for theme in ("dark", "light"):
        page.evaluate(f"() => {{ document.documentElement.dataset.theme = '{theme}'; }}")
        for w, h in widths:
            page.set_viewport_size({"width": w, "height": h})
            page.wait_for_timeout(80)
            bucket = f"{theme}_{w}x{h}"
            report["responsive"][bucket] = {}
            for vw in views:
                t_sw = time.perf_counter()
                page.evaluate(f"() => {{ if (HX.setView) HX.setView('{vw}'); }}")
                page.wait_for_function(f"() => document.getElementById('app').dataset.view === '{vw}'", timeout=5000)
                page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
                dt_ms = round((time.perf_counter() - t_sw) * 1000.0, 2)
                meas = page.evaluate("""() => ({
                    docOverflow: Math.round(document.documentElement.scrollWidth - window.innerWidth),
                    bodyOverflow: Math.round(document.body.scrollWidth - window.innerWidth),
                    appOverflow: Math.round((document.getElementById('app')?.scrollWidth || 0) - window.innerWidth),
                    innerText: document.body.innerText || '',
                })""")
                txt = meas.pop("innerText")
                meas["switchMs"] = dt_ms
                report["responsive"][bucket][vw] = meas
                if real_user and f"/Users/{real_user}" in txt:
                    report["dom_leaks"].append({"ctx": f"{bucket}/{vw}", "leak": "real_home_path"})
                for sm in SECRET_MARKERS:
                    if sm in txt:
                        report["dom_leaks"].append({"ctx": f"{bucket}/{vw}", "leak": sm})

    # 13. App pages: Workshop, Store, Wiki, Setup
    page.set_viewport_size({"width": 1440, "height": 900})
    for route in ("create", "store", "wiki", "setup"):
        page.goto(f"http://127.0.0.1:{app_port}/#{route}", wait_until="load", timeout=20000)
        page.wait_for_timeout(350)
        info = page.evaluate("""() => ({
            overflow: Math.round(document.documentElement.scrollWidth - window.innerWidth),
            textLen: (document.body.innerText || '').trim().length,
            innerText: document.body.innerText || '',
        })""")
        txt = info.pop("innerText")
        report["app_pages"][route] = info
        if real_user and f"/Users/{real_user}" in txt:
            report["dom_leaks"].append({"ctx": f"/#{route}", "leak": "real_home_path"})
        for sm in SECRET_MARKERS:
            if sm in txt:
                report["dom_leaks"].append({"ctx": f"/#{route}", "leak": sm})

    browser.close()

print(json.dumps(report))
'''


class TestV132LiveBrowserE2EMatrix(unittest.TestCase):
    """Opt-in live Real-Chrome + Real-Engine Playwright E2E stress matrix."""

    @unittest.skipUnless(
        os.environ.get("HYPNOMIX_LIVE_BROWSER_E2E") == "1" and _find_installed_engine() is not None,
        "set HYPNOMIX_LIVE_BROWSER_E2E=1 with an installed hypnomix-engine to run live Chrome E2E matrix",
    )
    def test_live_chrome_and_engine_full_studio_matrix(self) -> None:
        engine_bin = _find_installed_engine()
        assert engine_bin is not None
        real_user = os.environ.get("USER") or os.environ.get("USERNAME") or ""

        # Put temp scratch under /tmp on POSIX so fakehome never embeds the real user's home path
        tmp_base = "/tmp" if sys.platform != "win32" and Path("/tmp").is_dir() else None
        scratch = Path(tempfile.mkdtemp(prefix="hx-v132-e2e-", dir=tmp_base))
        fakehome = scratch / "fakehome"
        hx_home = scratch / "home"
        hx_work = scratch / "work"
        sess_root = scratch / "session"
        for d in (fakehome, hx_home, hx_work, sess_root):
            d.mkdir(parents=True, exist_ok=True)

        iso_env = {k: v for k, v in os.environ.items() if not k.startswith("HYPNOMIX_")}
        iso_env.update({
            "HOME": str(fakehome),
            "HYPNOMIX_HOME": str(hx_home),
            "HYPNOMIX_APP_HOME": str(hx_work),
            "HYPNOMIX_USER_HOME": str(fakehome),
            "HYPNOMIX_DISKCARE": "off",
            "OPENBLAS_NUM_THREADS": "1",
            "PYTHONPATH": str(ROOT),
        })

        eng_proc = None
        app_proc = None
        try:
            # Step 1: Build & save a fresh scratch session on port 56981 (Dummy backend)
            sess_dir = sess_root / "v132_matrix"
            eng_proc = subprocess.Popen(
                [
                    str(engine_bin),
                    "--port", str(ENGINE_SETUP_PORT),
                    "--no-websockets",
                    "-b", "None (Dummy)",
                    "--new", "--", str(sess_dir), "v132_matrix",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                env=iso_env,
            )
            rpc = _RpcClient(f"http://127.0.0.1:{ENGINE_SETUP_PORT}/mcp")
            tools_list = []
            t0 = time.time()
            while time.time() - t0 < 45.0:
                if eng_proc.poll() is not None:
                    self.fail(f"setup engine exited early: {eng_proc.stdout.read()[-800:]}")
                try:
                    r = rpc.raw("tools/list", {})
                    if "result" in r:
                        tools_list = [t["name"] for t in r["result"].get("tools", [])]
                        break
                except Exception:
                    time.sleep(0.25)
            self.assertGreater(len(tools_list), 50, "engine MCP did not become ready")

            tone = scratch / "tone440.wav"
            _write_test_wav(tone, sr=48000, secs=2.0, freq=440.0, amp=0.25)
            rpc.call("session_import_audio", {"paths": [str(tone)]}, timeout=60.0)
            rpc.call("tracks_add", {"type": "audio", "count": 1, "name": "Pad Layer"})
            rpc.call("tracks_add", {"type": "midi", "count": 1, "name": "Synth Lead"})
            tracks = rpc.call("tracks_list", {}).get("tracks", [])
            audio_tracks = [t for t in tracks if (t.get("kind") or t.get("type")) == "audio_track"]
            midi_trk = next((t for t in tracks if t.get("name") == "Synth Lead"), None)
            self.assertIsNotNone(midi_trk, "MIDI track was not created")

            if "midi_note_import_json_to_new_region_samples" in tools_list:
                rpc.call("midi_note_import_json_to_new_region_samples", {
                    "trackId": str(midi_trk["id"]),
                    "name": "Lead Motif",
                    "startSample": 0,
                    "endSample": 96000,
                    "midi": {
                        "ticks_per_quarter": 960,
                        "time_signature": "4/4",
                        "channel_base": "one",
                        "midi_events": [
                            {"bar": 1, "b": 1.0, "n": 60, "v": 100, "l": 0.5, "channel": 1},
                            {"bar": 1, "b": 2.0, "n": 64, "v": 100, "l": 0.5, "channel": 1},
                            {"bar": 1, "b": 3.0, "n": 67, "v": 100, "l": 0.5, "channel": 1},
                            {"bar": 1, "b": 4.0, "n": 72, "v": 100, "l": 0.5, "channel": 1},
                        ],
                    },
                })
            if "group_create" in tools_list and len(audio_tracks) >= 2:
                rpc.call("group_create", {
                    "name": "Audio Bus Group",
                    "track_ids": [str(audio_tracks[0]["id"]), str(audio_tracks[1]["id"])],
                })
            if "session_save" in tools_list:
                rpc.call("session_save", {})

            eng_proc.terminate()
            try:
                eng_proc.wait(timeout=8)
            except Exception:
                eng_proc.kill()
            if eng_proc.stdout:
                eng_proc.stdout.close()
            eng_proc = None

            sess_files = sorted(sess_dir.glob("*.ardour"))
            self.assertTrue(sess_files, f"saved session file not found in {sess_dir}")

            # Step 2: Boot isolated hypnomix app on port 18791 with managed Dummy engine on that session
            app_env = dict(iso_env)
            app_env["HYPNOMIX_DAW"] = "1"
            app_env["HYPNOMIX_ENGINE"] = str(engine_bin)
            app_env["HYPNOMIX_ENGINE_ARGS"] = '-b "None (Dummy)"'
            app_proc = subprocess.Popen(
                [
                    sys.executable, "-u", "-m", "hypnomix.cli", "app",
                    "--daw", "--port", str(APP_HTTP_PORT), "--no-open",
                    "--home", str(hx_work), "--session", str(sess_files[0]),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                env=app_env,
                cwd=str(ROOT),
            )
            _wait_http(f"http://127.0.0.1:{APP_HTTP_PORT}/daw/", timeout_s=30.0)
            t0 = time.time()
            while time.time() - t0 < 35.0:
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{APP_HTTP_PORT}/api/daw/state", timeout=3.0) as r:
                        st = json.loads(r.read().decode())
                        if st.get("state") in ("running", "attached"):
                            break
                except Exception:
                    pass
                time.sleep(0.25)

            # Step 3: Run real-Chrome Playwright driver (in-process if playwright installed, else via uv)
            driver_path = scratch / "pw_driver.py"
            driver_path.write_text(_LIVE_PLAYWRIGHT_DRIVER, encoding="utf-8")
            try:
                import playwright  # noqa: F401
                cmd = [sys.executable, str(driver_path), str(APP_HTTP_PORT), real_user]
            except ImportError:
                uv = shutil.which("uv")
                if not uv:
                    skip_or_fail("neither Playwright nor uv is available")
                cmd = [uv, "run", "--no-project", "--with", "playwright", "python", str(driver_path), str(APP_HTTP_PORT), real_user]

            run = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=180)
            self.assertEqual(run.returncode, 0, f"Playwright driver failed:\nSTDOUT: {run.stdout[-1200:]}\nSTDERR: {run.stderr[-1200:]}")
            report = json.loads(run.stdout)

            # Assertions
            self.assertEqual(report["pageerrors"], [], f"Uncaught JS pageerrors: {report['pageerrors']}")
            self.assertEqual(report["console_errors"], [], f"Console errors: {report['console_errors']}")
            self.assertEqual(report["http_errors"], [], f"HTTP >= 400 errors: {report['http_errors']}")
            self.assertEqual(report["dom_leaks"], [], f"Home path or secret leaks in DOM: {report['dom_leaks']}")

            wf = report["workflows"]
            # Arrange
            self.assertTrue(wf["arrange"]["ok"])
            self.assertTrue(wf["arrange"]["clipTabFound"])
            self.assertTrue(wf["arrange"]["gainSliderFound"])
            self.assertNotEqual(wf["arrange"]["beforeGain"], wf["arrange"]["afterGain"])
            self.assertTrue(wf["arrange"]["muteBtnFound"])
            self.assertNotEqual(wf["arrange"]["muteBefore"], wf["arrange"]["muteAfterBtn"])
            self.assertTrue(wf["arrange"]["undoEnabled"])
            self.assertGreater(wf["arrange"]["locAfter"], wf["arrange"]["locBefore"])
            # Clip menu, MPE & Freeze
            self.assertIn("Separate Stems (4-Stem: Drums/Bass/Vocals/Other)", wf["clip_menu_mpe_freeze"]["menuLabels"])
            self.assertIn("Slice to MIDI Track", wf["clip_menu_mpe_freeze"]["menuLabels"])
            self.assertTrue(wf["clip_menu_mpe_freeze"]["hasFreeze"])
            self.assertTrue(wf["clip_menu_mpe_freeze"]["mpeVisible"])
            # Device bar, Simple/Advanced mode, Emulators, Tools menu & Quick Gemini AI card
            self.assertTrue(wf["device_bar_and_picker"]["simpleDefault"])
            self.assertTrue(wf["device_bar_and_picker"]["advancedAfterToggle"])
            self.assertTrue(wf["device_bar_and_picker"]["toolsMenuPresent"])
            self.assertTrue(wf["device_bar_and_picker"]["quickAiCardPresent"])
            self.assertEqual(
                wf["device_bar_and_picker"]["emuChecks"],
                {"gb": True, "logic": True, "pt": True, "ableton": True, "default": True},
            )
            self.assertTrue(wf["device_bar_and_picker"]["pickerOpened"])
            self.assertGreater(wf["device_bar_and_picker"]["devW"], 200)
            self.assertGreater(wf["device_bar_and_picker"]["draggables"], 0)
            # Session & Mixer
            self.assertGreater(wf["session_view"]["slots"], 0)
            self.assertTrue(wf["session_view"]["hasAutoScenes"])
            self.assertTrue(wf["session_view"]["hasCopyPaste"])
            self.assertGreaterEqual(wf["mixer"]["foldBtns"], 1)
            self.assertGreater(wf["mixer"]["stripsExpanded"], wf["mixer"]["stripsCollapsed"])
            self.assertTrue(wf["mixer"]["hasMute"] and wf["mixer"]["hasSolo"])
            # Review Assistant bar geometry + More popover hit-test + Theme visibility
            self.assertTrue(wf["review"]["visible"])
            self.assertEqual(wf["review"]["asClipped"], [])
            self.assertEqual(wf["review"]["asZeroSvg"], [])
            self.assertTrue(wf["review"]["themeOnBar"])
            self.assertEqual(wf["review"]["blockedMoreItems"], [])
            # DJ Mode
            self.assertTrue(wf["dj_mode"]["decksCollapsedDefault"])
            self.assertGreater(wf["dj_mode"]["crtW"], 50)
            self.assertGreaterEqual(wf["dj_mode"]["crtH"], 60)
            self.assertTrue(wf["dj_mode"]["genresOpened"])
            self.assertGreater(wf["dj_mode"]["genresMenuItems"], 5)
            self.assertTrue(wf["dj_mode"]["hasPump"] and wf["dj_mode"]["hasTranceGate"])
            # Looper View
            self.assertEqual(wf["looper_view"]["wheels"], 8)
            self.assertEqual(wf["looper_view"]["drumPads"], 24)
            self.assertEqual(wf["looper_view"]["state0"], "recording")
            # Modular Rack
            self.assertTrue(wf["modular_rack"]["kbdHiddenDefault"])
            self.assertTrue(wf["modular_rack"]["kbdVisibleAfter"])
            self.assertTrue(any("Synth Lead" in o for o in wf["modular_rack"]["followOpts"]))
            self.assertTrue(wf["modular_rack"]["hasRecBtn"])
            self.assertGreaterEqual(wf["modular_rack"]["presetCount"], 5)
            self.assertTrue(wf["modular_rack"]["canUndo"] and wf["modular_rack"]["canRedo"])
            # Controller Companion
            self.assertTrue(wf["controller_companion"]["bottomControllersBtn"])
            self.assertEqual(wf["controller_companion"]["slotCount"], 32)
            self.assertIn("32", wf["controller_companion"]["pageAfter"] or "")
            self.assertEqual(wf["controller_companion"]["armPressed"], "true")
            self.assertTrue(wf["controller_companion"]["trackFxOpen"])
            self.assertTrue(wf["controller_companion"]["masterFxOpen"])
            self.assertNotEqual(wf["controller_companion"]["lcdBefore"], wf["controller_companion"]["lcdAfter"])
            self.assertTrue(wf["controller_companion"]["tourOpened"])
            self.assertTrue(wf["controller_companion"]["hasWheelEncoder"])
            self.assertTrue(wf["controller_companion"]["hasScale"])
            self.assertTrue(wf["controller_companion"]["extMounted"] and wf["controller_companion"]["extToolbar"])
            # HypnoJam & Export
            self.assertTrue(wf["hypnojam"]["opened"] and wf["hypnojam"]["closed"])
            self.assertEqual(wf["hypnojam"]["role"], 1)
            self.assertTrue(wf["export_and_setup"]["exportOpened"])

            # Responsive matrix: 0 horizontal overflow across desktop/laptop/phone x dark/light x 9 views
            for bucket, per_view in report["responsive"].items():
                for vw, m in per_view.items():
                    self.assertEqual(m["docOverflow"], 0, f"docOverflow={m['docOverflow']} at {bucket}/{vw}")
                    self.assertEqual(m["appOverflow"], 0, f"appOverflow={m['appOverflow']} at {bucket}/{vw}")

            # App pages
            for route in ("create", "store", "wiki", "setup"):
                self.assertEqual(report["app_pages"][route]["overflow"], 0, f"overflow on /#{route}")
                self.assertGreater(report["app_pages"][route]["textLen"], 100, f"empty /#{route}")

            if os.environ.get("HYPNOMIX_E2E_VERBOSE") == "1":
                resp_ms = {
                    b: {v: m["switchMs"] for v, m in pv.items()}
                    for b, pv in report["responsive"].items()
                }
                print(json.dumps({"timings_ms": report["timings_ms"], "responsive_ms": resp_ms, "workflows": wf}, indent=2))
        finally:
            for proc in (app_proc, eng_proc):
                if proc:
                    if proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(timeout=5)
                        except Exception:
                            proc.kill()
                    if proc.stdout:
                        proc.stdout.close()
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
