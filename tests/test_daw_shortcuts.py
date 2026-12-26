"""Tests for HypnoDAW keyboard shortcuts (⌘R rename, ⌘L loop to clip, '?' help overlay, and drift check)."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)
JS_DIR = ROOT / "js"


def _run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    proc = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True, encoding="utf-8",
        timeout=_timeouts.scaled(15),
    )
    if proc.returncode != 0:
        raise AssertionError(f"node exited {proc.returncode}:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    return json.loads(proc.stdout)


# Minimal DOM harness that lets us load util.js, mock.js, mcp.js, store.js, transport.js, shortcuts.js, and arrange.js
# in Node and exercise real DOM + event behavior without a browser.
_DOM_HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');

const JS_DIR = __JS_DIR__;

function makeEl(tag) {
  const el = {
    nodeType: 1,
    tagName: String(tag || 'div').toUpperCase(),
    id: '',
    hidden: false,
    disabled: false,
    tabIndex: 0,
    value: '',
    textContent: '',
    isContentEditable: false,
    dataset: {},
    style: { setProperty(k, v) { this[k] = v; } },
    attrs: {},
    children: [],
    parentElement: null,
    parentNode: null,
    _listeners: {},
    classList: {
      _set: new Set(),
      add(...cs) { cs.forEach((c) => this._set.add(c)); },
      remove(...cs) { cs.forEach((c) => this._set.delete(c)); },
      toggle(c, f) { if (f === undefined) { if (this._set.has(c)) { this._set.delete(c); return false; } this._set.add(c); return true; } if (f) this._set.add(c); else this._set.delete(c); return !!f; },
      contains(c) { return this._set.has(c); },
    },
    setAttribute(k, v) {
      this.attrs[k] = String(v);
      if (k === 'id') this.id = String(v);
      if (k === 'value') this.value = String(v);
      if (k.startsWith('data-')) {
        const dk = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        this.dataset[dk] = String(v);
      }
    },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    removeAttribute(k) { delete this.attrs[k]; },
    toggleAttribute(k, f) { const on = f === undefined ? !(k in this.attrs) : !!f; if (on) this.attrs[k] = ''; else delete this.attrs[k]; return on; },
    append(...nodes) {
      for (const n of nodes) {
        if (n == null || n === false) continue;
        const child = (n && n.nodeType) ? n : { nodeType: 3, textContent: String(n), parentNode: this, parentElement: this };
        child.parentNode = this;
        child.parentElement = this;
        this.children.push(child);
      }
    },
    insertBefore(node, ref) {
      node.parentNode = this;
      node.parentElement = this;
      const i = this.children.indexOf(ref);
      if (i >= 0) this.children.splice(i, 0, node);
      else this.children.push(node);
      return node;
    },
    replaceChildren(...nodes) {
      this.children = [];
      this.append(...nodes);
    },
    remove() {
      if (this.parentNode && this.parentNode.children) {
        const i = this.parentNode.children.indexOf(this);
        if (i >= 0) this.parentNode.children.splice(i, 1);
      }
      this.parentNode = null;
      this.parentElement = null;
    },
    addEventListener(ev, fn) { (this._listeners[ev] = this._listeners[ev] || []).push(fn); },
    removeEventListener(ev, fn) { if (this._listeners[ev]) this._listeners[ev] = this._listeners[ev].filter((f) => f !== fn); },
    dispatch(ev, e) {
      e = Object.assign({ type: ev, target: this, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this._stopped = true; } }, e || {});
      for (const fn of (this._listeners[ev] || []).slice()) fn(e);
      if (ev === 'click' && typeof this.onclick === 'function') this.onclick(e);
      return e;
    },
    focus() { document.activeElement = this; },
    blur() { if (document.activeElement === this) document.activeElement = document.body; this.dispatch('blur', {}); },
    select() { this._selected = true; },
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
    querySelectorAll(sel) {
      const out = [];
      const match = (n) => {
        if (!n || n.nodeType !== 1) return false;
        if (sel.startsWith('#')) return n.id === sel.slice(1);
        if (sel.startsWith('.')) return n.classList.contains(sel.slice(1));
        if (sel.includes('.')) {
          const [t, c] = sel.split('.');
          return (!t || n.tagName === t.toUpperCase()) && n.classList.contains(c);
        }
        return n.tagName === sel.toUpperCase();
      };
      const walk = (n) => {
        for (const c of (n.children || [])) {
          if (match(c)) out.push(c);
          walk(c);
        }
      };
      walk(this);
      return out;
    },
    closest() { return null; },
    contains(n) { while (n) { if (n === this) return true; n = n.parentNode; } return false; },
    matches() { return false; },
    getBoundingClientRect() { return { left: 0, top: 0, right: 100, bottom: 30, width: 100, height: 30 }; },
    getContext() { return { setTransform() {}, clearRect() {}, fillRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {}, fillText() {}, save() {}, restore() {} }; },
  };
  return el;
}

const body = makeEl('body');
const helpOverlay = makeEl('div'); helpOverlay.id = 'helpOverlay'; helpOverlay.hidden = true;
const toast = makeEl('div'); toast.id = 'toast'; toast.hidden = true;
const viewArrange = makeEl('section'); viewArrange.id = 'viewArrange';
const selStatus = makeEl('span'); selStatus.id = 'selStatus';
const triggerBtn = makeEl('button'); triggerBtn.id = 'btnHelp';
body.append(helpOverlay, toast, viewArrange, selStatus, triggerBtn);

const document = {
  body,
  documentElement: makeEl('html'),
  activeElement: triggerBtn,
  createElement: makeEl,
  createTextNode: (t) => ({ nodeType: 3, textContent: String(t) }),
  querySelector(sel) {
    if (sel === '#helpOverlay:not([hidden])') return helpOverlay.hidden ? null : helpOverlay;
    if (sel.includes('#helpOverlay:not([hidden])')) return helpOverlay.hidden ? null : helpOverlay;
    return body.querySelector(sel);
  },
  querySelectorAll(sel) { return body.querySelectorAll(sel); },
  _listeners: {},
  addEventListener(ev, fn) { (this._listeners[ev] = this._listeners[ev] || []).push(fn); },
  removeEventListener(ev, fn) { if (this._listeners[ev]) this._listeners[ev] = this._listeners[ev].filter((f) => f !== fn); },
};

const window = {
  document,
  devicePixelRatio: 1,
  HX_TOKEN: '',
  HX_VERSION: '0.0.0-test',
  addEventListener() {},
  requestAnimationFrame() { return 0; },
  performance: { now: () => 1000 },
  getComputedStyle: () => ({ getPropertyValue: () => '' }),
  matchMedia: () => ({ matches: false }),
  localStorage: { getItem: () => null, setItem() {} },
};

const ctx = vm.createContext({
  window, document, console, Math, Date, JSON, Object, Array, Set, Map, Promise, Error, Number, String, Boolean, RegExp, Float32Array,
  setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0,
  requestAnimationFrame: () => 0, performance: window.performance,
  getComputedStyle: window.getComputedStyle, localStorage: window.localStorage,
  location: { protocol: 'http:', port: '8765', pathname: '/daw/', search: '', hash: '' },
  ResizeObserver: function () { return { observe() {}, disconnect() {} }; },
});

function load(name) {
  const code = fs.readFileSync(path.join(JS_DIR, name), 'utf8');
  vm.runInContext(code, ctx, { filename: name });
}
"""


class ShortcutsBehavior(unittest.TestCase):
    def test_help_overlay_opens_closes_and_restores_focus(self):
        script = _DOM_HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
load('util.js');
load('shortcuts.js');
const HX = window.HX;
const before = document.querySelector('#btnHelp');
before.focus();

HX.showHelp();
const overlay = document.querySelector('#helpOverlay');
const openHidden = overlay.hidden;
const modalOpenWhileShown = HX.modalOpen();
const groups = overlay.querySelectorAll('.grp').map((el) => el.children[0].textContent);
const focusedWhenOpen = document.activeElement && document.activeElement.classList.contains('help-close');

HX.hideHelp();
const closedHidden = overlay.hidden;
const modalOpenAfterClose = HX.modalOpen();
const focusRestored = document.activeElement === before;

console.log(JSON.stringify({
  openHidden, modalOpenWhileShown, groups, focusedWhenOpen,
  closedHidden, modalOpenAfterClose, focusRestored,
}));
"""
        res = _run_node(script)
        self.assertFalse(res["openHidden"])
        self.assertTrue(res["modalOpenWhileShown"])
        self.assertTrue(res["focusedWhenOpen"])
        for grp in ("Transport", "Editing", "Views", "Browser", "Assistant"):
            self.assertIn(grp, res["groups"])
        self.assertTrue(res["closedHidden"])
        self.assertFalse(res["modalOpenAfterClose"])
        self.assertTrue(res["focusRestored"])

    def test_loop_to_selected_clip_calls_toggle_only_when_off(self):
        script = _DOM_HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
load('util.js');
load('mock.js');
load('mcp.js');
load('store.js');
load('transport.js');
const HX = window.HX;
HX.loadMock();

/* 1. No clip selected */
HX.S.ui.clipId = null;
const noClipOk = HX.loopToSelectedClip();

/* 2. Clip selected, loop OFF, playing -> sets range AND toggles loop on */
HX.T.playing = true;
const clip = HX.S.session.tracks[0].clips[0];
HX.S.ui.clipId = clip.id;
HX.S.session.loop.on = false;
const calls = [];
HX.mcp.connected = true;
HX.mcp.loopRange = (s, e) => { calls.push(['range', Math.round(s), Math.round(e)]); return Promise.resolve(); };
HX.mcp.loopToggle = (en) => { calls.push(['toggle', en]); return Promise.resolve(); };

const ok1 = HX.loopToSelectedClip();
const loopAfter1 = Object.assign({}, HX.S.session.loop);

Promise.resolve().then(() => {
  const callsAfter1 = calls.slice();
  calls.length = 0;

  /* 3. Clip selected, loop ALREADY ON -> sets range ONLY, does NOT call loopToggle */
  const clip2 = HX.S.session.tracks[0].clips[1];
  HX.S.ui.clipId = clip2.id;
  const ok2 = HX.loopToSelectedClip();
  const loopAfter2 = Object.assign({}, HX.S.session.loop);

  Promise.resolve().then(() => {
    const callsAfter2 = calls.splice(0);
    /* 4. Stopped: only the range goes out. The engine's loop switch would start playback. */
    HX.T.playing = false;
    HX.S.session.loop.on = false;
    HX.loopToSelectedClip();
    console.log(JSON.stringify({
      noClipOk, ok1, loopAfter1, callsAfter1,
      ok2, loopAfter2, callsAfter2,
      stopped: calls.map((c) => c[0]), stoppedOn: HX.S.session.loop.on,
      clip1Range: [clip.start, clip.start + clip.len],
      clip2Range: [clip2.start, clip2.start + clip2.len],
    }));
  });
});
"""
        res = _run_node(script)
        self.assertFalse(res["noClipOk"])
        self.assertTrue(res["ok1"])
        self.assertTrue(res["loopAfter1"]["on"])
        self.assertEqual([res["loopAfter1"]["start"], res["loopAfter1"]["end"]], res["clip1Range"])
        self.assertEqual([c[0] for c in res["callsAfter1"]], ["range", "toggle"])
        self.assertEqual(res["callsAfter1"][1], ["toggle", True])

        self.assertTrue(res["ok2"])
        self.assertTrue(res["loopAfter2"]["on"])
        self.assertEqual([res["loopAfter2"]["start"], res["loopAfter2"]["end"]], res["clip2Range"])
        self.assertEqual([c[0] for c in res["callsAfter2"]], ["range"])
        self.assertEqual((res["stopped"], res["stoppedOn"]), (["range"], True))

    def test_inline_track_rename_commit_cancel_and_master_guard(self):
        script = _DOM_HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
load('util.js');
load('mock.js');
load('mcp.js');
load('store.js');
load('transport.js');
load('trackview.js');
load('arrange.js');
const HX = window.HX;
HX.loadMock();
HX.mountArrange();

/* 1. Rename selected track via Enter */
const t1 = HX.S.session.tracks[0];
const origName = t1.name;
HX.S.ui.trackId = t1.id;
let redrawn = 0;
HX.on('session-light', () => { redrawn++; });
const started = HX.renameSelectedTrack();
const inp = document.querySelector('input.th-rename');
const inputPresent = !!inp;
inp.value = 'Lead Vox';
inp.dispatch('keydown', { key: 'Enter' });
const nameAfterEnter = t1.name;
const inputGoneAfterEnter = !document.querySelector('input.th-rename');
const redrawnAfterEnter = redrawn;

/* 2. Cancel rename via Escape */
HX.renameSelectedTrack();
const inp2 = document.querySelector('input.th-rename');
inp2.value = 'Should Not Stick';
inp2.dispatch('keydown', { key: 'Escape' });
const nameAfterEsc = t1.name;

/* 3. Master cannot be renamed */
HX.S.ui.trackId = HX.S.session.master.id;
const masterAllowed = HX.renameSelectedTrack();

/* setImmediate runs after every waiting promise step, however many the call chain takes on this Node version. */
setImmediate(() => setImmediate(() => {
  const mockLogHasRename = HX.S.log.some((l) => l.text.includes('track_rename') && l.text.includes('Lead Vox'));
  console.log(JSON.stringify({
    origName, started, inputPresent, nameAfterEnter, mockLogHasRename,
    inputGoneAfterEnter, nameAfterEsc, masterAllowed, redrawnAfterEnter,
  }));
}));
"""
        res = _run_node(script)
        self.assertTrue(res["started"])
        self.assertTrue(res["inputPresent"])
        self.assertEqual(res["nameAfterEnter"], "Lead Vox")
        self.assertTrue(res["mockLogHasRename"])
        self.assertTrue(res["inputGoneAfterEnter"])
        self.assertEqual(res["nameAfterEsc"], "Lead Vox")
        self.assertFalse(res["masterAllowed"])
        # the Mixer and the other views show the new name too (they re-draw on session-light)
        self.assertGreaterEqual(res["redrawnAfterEnter"], 1)


class ShortcutsDrift(unittest.TestCase):
    def test_every_handled_key_appears_in_shortcuts_table(self):
        """Every key handled in app.js, arrange.js, clips.js, groups.js, browser.js must appear in HX.SHORTCUTS."""
        script = _DOM_HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
load('util.js');
load('shortcuts.js');
console.log(JSON.stringify(window.HX.SHORTCUTS));
"""
        table = _run_node(script)
        binds = set()
        groups = set()
        for entry in table:
            groups.add(entry["group"])
            for b in entry.get("binds", []):
                binds.add(b)

        # Required groups
        for g in ("Transport", "Editing", "Views", "Browser", "Assistant"):
            self.assertIn(g, groups, f"missing group {g} in HX.SHORTCUTS")

        # Mod+C/X/V and Mod+D are all implemented clip-editing shortcuts.

        # Expected keys extracted from app.js, arrange.js, clips.js, groups.js, browser.js
        files = {
            "app.js": (JS_DIR / "app.js").read_text(encoding="utf-8"),
            "arrange.js": (JS_DIR / "arrange.js").read_text(encoding="utf-8"),
            "clips.js": (JS_DIR / "clips.js").read_text(encoding="utf-8"),
            "groups.js": (JS_DIR / "groups.js").read_text(encoding="utf-8"),
            "browser.js": (JS_DIR / "browser.js").read_text(encoding="utf-8"),
        }

        # Statically scan for e.key === '...' / (in app.js & clips.js where const k = e.key) k === '...' / e.key.toLowerCase() === '...'
        expected = set()
        for fname, src in files.items():
            for m in re.finditer(r"mod\s*&&\s*(?:![^&]+&&\s*)*e\.key\.toLowerCase\(\)\s*===\s*'([a-z])'", src):
                expected.add("Mod+" + m.group(1).upper())
            for m in re.finditer(r"\(e\.metaKey\s*\|\|\s*e\.ctrlKey\)\s*&&\s*(?:![^&]+&&\s*)*e\.key\.toLowerCase\(\)\s*===\s*'([a-z])'", src):
                expected.add("Mod+" + m.group(1).upper())
            for m in re.finditer(r"mod\s*&&\s*e\.altKey\s*&&\s*e\.code\s*===\s*'Key([A-Z])'", src):
                expected.add("Mod+Alt+" + m.group(1))
            mod_key_spans = []
            for m in re.finditer(r"(?<!\!)\bmod\s*&&\s*(?:![^&]+&&\s*)*e\.key\s*===\s*'([^']+)'", src):
                expected.add("Mod+" + m.group(1))
                mod_key_spans.append((m.start(), m.end()))
            key_pat = r"\b(?:e\.key|k)\s*===\s*'([^']+)'" if fname in ("app.js", "clips.js") else r"\be\.key\s*===\s*'([^']+)'"
            for m in re.finditer(key_pat, src):
                if any(s <= m.start() and m.end() <= e for s, e in mod_key_spans):
                    continue
                val = m.group(1)
                if val == " ":
                    expected.add("Space")
                elif len(val) == 1 and val.isalpha():
                    expected.add("Shift+" + val if val == "T" else val.upper())
                else:
                    expected.add(val)

        # Also check digit ranges in app.js
        if "/^[1-4]$/.test(e.key)" in files["app.js"]:
            expected.update({"Mod+1", "Mod+2", "Mod+3", "Mod+4"})
        if "/^[1-5]$/.test(e.key)" in files["app.js"]:
            expected.update({"Mod+1", "Mod+2", "Mod+3", "Mod+4", "Mod+5"})
        if "/^[1-8]$/.test(k)" in files["app.js"]:
            expected.update({str(i) for i in range(1, 9)})

        missing = sorted(expected - binds)
        self.assertEqual(missing, [], f"Keys handled in JS but missing from HX.SHORTCUTS: {missing}")


if __name__ == "__main__":
    unittest.main()
