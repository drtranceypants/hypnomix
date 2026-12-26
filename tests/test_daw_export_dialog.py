"""Tests for HypnoDAW Export Audio dialog (⇧⌘R / Export… button)."""
import json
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
        text=True,
        encoding="utf-8",
        timeout=_timeouts.scaled(15),
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"node exited {proc.returncode}:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return json.loads(proc.stdout)


_HARNESS = r"""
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
    checked: false,
    tabIndex: 0,
    value: '',
    textContent: '',
    dataset: {},
    style: {},
    attrs: {},
    children: [],
    parentNode: null,
    parentElement: null,
    _listeners: {},
    classList: {
      _set: new Set(),
      add(...cs) { cs.forEach((c) => this._set.add(c)); },
      remove(...cs) { cs.forEach((c) => this._set.delete(c)); },
      toggle(c, f) {
        if (f === undefined) {
          if (this._set.has(c)) { this._set.delete(c); return false; }
          this._set.add(c); return true;
        }
        if (f) this._set.add(c); else this._set.delete(c);
        return !!f;
      },
      contains(c) { return this._set.has(c); },
    },
    setAttribute(k, v) {
      this.attrs[k] = String(v);
      if (k === 'id') this.id = String(v);
      if (k === 'value') this.value = String(v);
      if (k === 'tabindex') this.tabIndex = Number(v);
      if (k === 'hidden') this.hidden = (v !== false && v !== 'false');
    },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    append(...nodes) {
      for (const n of nodes) {
        if (n == null || n === false) continue;
        const child = (n && n.nodeType) ? n : { nodeType: 3, textContent: String(n), parentNode: this, parentElement: this };
        child.parentNode = this;
        child.parentElement = this;
        this.children.push(child);
      }
    },
    replaceChildren(...nodes) {
      this.children = [];
      this.append(...nodes);
    },
    addEventListener(ev, fn) { (this._listeners[ev] = this._listeners[ev] || []).push(fn); },
    dispatch(ev, e) {
      e = Object.assign({
        type: ev, target: this, defaultPrevented: false,
        preventDefault() { this.defaultPrevented = true; },
        stopPropagation() { this._stopped = true; },
      }, e || {});
      for (const fn of (this._listeners[ev] || []).slice()) fn(e);
      if (ev === 'click' && typeof this.onclick === 'function') this.onclick(e);
      if (ev === 'keydown' && typeof this.onkeydown === 'function') this.onkeydown(e);
      if (ev === 'change' && typeof this.onchange === 'function') this.onchange(e);
      if (ev === 'input' && typeof this.oninput === 'function') this.oninput(e);
      return e;
    },
    focus() { document.activeElement = this; },
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
    querySelectorAll(sel) {
      const parts = sel.split(',').map((s) => s.trim()).filter(Boolean);
      const out = [];
      const matchesOne = (n, p) => {
        if (!n || n.nodeType !== 1) return false;
        if (p.endsWith(':not([hidden])')) {
          if (n.hidden) return false;
          p = p.slice(0, -':not([hidden])'.length);
        }
        if (p.startsWith('#')) return n.id === p.slice(1);
        if (p.startsWith('.')) return n.classList.contains(p.slice(1));
        if (p === 'a[href]') return n.tagName === 'A' && 'href' in n.attrs;
        if (p === '[tabindex]') return 'tabindex' in n.attrs;
        return n.tagName === p.toUpperCase();
      };
      const walk = (n) => {
        for (const c of (n.children || [])) {
          if (c.nodeType === 1) {
            if (parts.some((p) => matchesOne(c, p))) out.push(c);
            walk(c);
          }
        }
      };
      walk(this);
      return out;
    },
  };
  return el;
}

const body = makeEl('body');
const btnExport = makeEl('button'); btnExport.id = 'btnExport';
const exportOverlay = makeEl('div'); exportOverlay.id = 'exportOverlay'; exportOverlay.hidden = true;
body.append(btnExport, exportOverlay);

global.document = {
  body,
  activeElement: btnExport,
  createElement(tag) { return makeEl(tag); },
  querySelector(sel) { return body.querySelector(sel); },
  querySelectorAll(sel) { return body.querySelectorAll(sel); },
};

const listeners = {};
const toasts = [];
global.window = {
  HX: {
    $: (s) => document.querySelector(s),
    h(spec, attrs, ...kids) {
      const m = /^([a-z0-9-]+)?(.*)$/i.exec(spec || 'div');
      const el = makeEl(m[1] || 'div');
      (m[2] || '').split('.').filter(Boolean).forEach((c) => el.classList.add(c));
      if (attrs) {
        for (const [k, v] of Object.entries(attrs)) {
          if (k === 'hidden') el.hidden = !!v;
          else if (k.startsWith('on') && typeof v === 'function') el[k] = v;
          else if (k === 'value') el.value = String(v);
          else el.setAttribute(k, v);
        }
      }
      el.append(...kids);
      return el;
    },
    on(ev, fn) {
      (listeners[ev] = listeners[ev] || []).push(fn);
      return () => { listeners[ev] = (listeners[ev] || []).filter((f) => f !== fn); };
    },
    emit(ev, data) { (listeners[ev] || []).slice().forEach((fn) => fn(data)); },
    toast(msg) { toasts.push(msg); },
    beatsToSec(b) { return (b * 60) / (window.HX.S.session.bpm || 120); },
    allTracks() { return window.HX.S.tracks; },
    S: {
      session: {
        name: 'Midnight Pulse',
        bpm: 120,
        timeSig: [4, 4],
        sampleRate: 48000,
        lengthBeats: 64,
        loop: { enabled: true, start: 8, end: 24 },
      },
      ui: { trackId: 't1', selectedTracks: ['t1', 't2'] },
      tracks: [
        { id: 't1', name: 'Drums', isMaster: false },
        { id: 't2', name: 'Bass', isMaster: false },
        { id: 't3', name: 'Synth', isMaster: false },
        { id: 'm', name: 'Master', isMaster: true },
      ],
    },
    mcp: { connected: false, has: () => true, call: async () => ({}) },
    live: { on: false, readExport: () => {} },
  },
};
global.HX = window.HX;

const code = fs.readFileSync(path.join(JS_DIR, 'export_dialog.js'), 'utf8');
vm.runInThisContext(code, { filename: 'export_dialog.js' });
"""


class TestDawExportDialog(unittest.TestCase):
    def test_index_and_shortcuts_wiring(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="btnExport"', html)
        self.assertIn('id="exportOverlay"', html)
        self.assertIn('js/export_dialog.js', html)

        shortcuts_js = (JS_DIR / "shortcuts.js").read_text(encoding="utf-8")
        self.assertIn("Mod+Shift+R", shortcuts_js)
        self.assertIn("⇧⌘R", shortcuts_js)

        util_js = (JS_DIR / "util.js").read_text(encoding="utf-8")
        self.assertIn("#exportOverlay:not([hidden])", util_js)

    def test_defaults_escape_and_focus_trap(self):
        res = _run_node(
            _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR)))
            + r"""
            HX.exportDialog.open();
            const openLoop = HX.exportDialog.getOptions();
            const isOpen1 = HX.exportDialog.isOpen();

            // Tab cycles focus inside dialog
            const overlay = HX.$('#exportOverlay');
            const firstFocus = document.activeElement.id;
            overlay.dispatch('keydown', { key: 'Tab', shiftKey: false });
            const secondFocus = document.activeElement.id;

            // Escape closes and restores focus to #btnExport
            overlay.dispatch('keydown', { key: 'Escape' });
            const isOpen2 = HX.exportDialog.isOpen();
            const restoredFocus = document.activeElement.id;

            // With loop disabled, defaults to full song
            HX.S.session.loop.enabled = false;
            HX.exportDialog.open();
            const openSong = HX.exportDialog.getOptions();
            HX.exportDialog.close();

            console.log(JSON.stringify({
              openLoop, openSong, isOpen1, isOpen2, firstFocus, secondFocus, restoredFocus
            }));
            """
        )
        self.assertTrue(res["isOpen1"])
        self.assertFalse(res["isOpen2"])
        self.assertEqual(res["openLoop"]["startBeat"], 8)
        self.assertEqual(res["openLoop"]["lengthBeats"], 16)
        self.assertEqual(res["openLoop"]["sampleRate"], 48000)
        self.assertEqual(res["openLoop"]["bitDepth"], 24)
        self.assertEqual(res["openLoop"]["name"], "Midnight Pulse")
        self.assertEqual(res["openSong"]["startBeat"], 0)
        self.assertEqual(res["openSong"]["lengthBeats"], 64)
        self.assertNotEqual(res["firstFocus"], res["secondFocus"])
        self.assertEqual(res["restoredFocus"], "btnExport")

    def test_export_ends_with_the_song_and_not_with_the_empty_room_after_it(self):
        res = _run_node(
            _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR)))
            + r"""
            HX.S.session.loop.enabled = false;
            HX.S.session.lengthBeats = 96;                       // the Arrange view: the last clip and four bars of room
            const out = {};
            for (const end of [64, 61.5, 0]) {
              HX.timeOps = { songEndBeats: () => end, sessionLengthBeats: () => 96 };
              HX.exportDialog.open();
              out[end] = HX.exportDialog.getOptions().lengthBeats;
              HX.exportDialog.close();
            }
            console.log(JSON.stringify(out));
            """
        )
        self.assertEqual(res["64"], 68, "sixteen bars of music: one bar more to ring out, no more")
        self.assertEqual(res["61.5"], 68, "a last bar that is not full is exported whole")
        self.assertEqual(res["0"], 96, "an empty song keeps the length of the view")

    def test_payloads_and_32bit_dither_rule(self):
        res = _run_node(
            _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR)))
            + r"""
            HX.exportDialog.open({ renderedTrack: 'master', sampleRate: 96000, bitDepth: 16, dither: 'triangular', normalize: true, format: 'flac' });
            const masterPayload = HX.exportDialog.buildPayload();
            HX.exportDialog.close();

            HX.exportDialog.open({ renderedTrack: 'all', sampleRate: 44100, bitDepth: 32, dither: 'shaped', format: 'wav' });
            const allPayload = HX.exportDialog.buildPayload();
            const ditherDisabledOn32 = HX.$('#expDither').disabled;
            HX.exportDialog.close();

            HX.exportDialog.open({ renderedTrack: 'selected', format: 'mp3' });
            const selPayload = HX.exportDialog.buildPayload();
            HX.exportDialog.close();

            console.log(JSON.stringify({ masterPayload, allPayload, selPayload, ditherDisabledOn32 }));
            """
        )
        self.assertEqual(res["masterPayload"]["tool"], "session_export_mix")
        self.assertEqual(res["masterPayload"]["args"]["sample_rate"], 96000)
        self.assertEqual(res["masterPayload"]["args"]["bit_depth"], 16)
        self.assertEqual(res["masterPayload"]["args"]["dither"], "triangular")
        self.assertTrue(res["masterPayload"]["args"]["normalize"])
        self.assertTrue(res["masterPayload"]["args"]["path"].endswith("Midnight Pulse.flac"))

        self.assertEqual(res["allPayload"]["tool"], "stems_export")
        self.assertEqual(res["allPayload"]["meta"]["scope"], "all")
        self.assertEqual(res["allPayload"]["args"]["tracks"], ["t1", "t2", "t3"])
        self.assertEqual(res["allPayload"]["args"]["dither"], "none")
        self.assertTrue(res["ditherDisabledOn32"])

        self.assertEqual(res["selPayload"]["tool"], "stems_export")
        self.assertEqual(res["selPayload"]["meta"]["scope"], "selected")
        self.assertEqual(res["selPayload"]["args"]["tracks"], ["t1", "t2"])

        # Regression (v1.0.3 QA): the range must use the engine's plural names, or the
        # engine ignores it and exports the whole song.
        for key in ("masterPayload", "allPayload", "selPayload"):
            args = res[key]["args"]
            self.assertNotIn("start_sample", args)
            self.assertNotIn("end_sample", args)
            self.assertIsInstance(args["start_samples"], int)
            self.assertGreater(args["end_samples"], args["start_samples"])
        self.assertTrue(res["selPayload"]["args"]["folder"])
        self.assertIn("{name}", res["selPayload"]["args"]["name_pattern"])

    def test_payload_range_matches_engine_schema(self):
        shape = json.loads((Path(__file__).parent / "data" / "engine_tools_shape.json").read_text(encoding="utf-8"))
        props = {t["name"]: set(t["properties"]) for t in shape["tools"]}
        res = _run_node(
            _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR)))
            + r"""
            HX.exportDialog.open({ renderedTrack: 'master', sampleRate: 48000 });
            const m = HX.exportDialog.buildPayload();
            HX.exportDialog.close();
            HX.exportDialog.open({ renderedTrack: 'all', sampleRate: 48000 });
            const a = HX.exportDialog.buildPayload();
            HX.exportDialog.close();
            console.log(JSON.stringify({ m, a }));
            """
        )
        for p in (res["m"], res["a"]):
            for key in ("start_samples", "end_samples"):
                self.assertIn(key, props[p["tool"]])
                self.assertIn(key, p["args"])
        # stems_export rejects unknown keys ("Unknown argument: directory"), so send only its schema's keys.
        self.assertLessEqual(set(res["a"]["args"]), props["stems_export"])
        for key in ("tracks", "folder"):
            self.assertIn(key, res["a"]["args"])

    def test_demo_and_live_export_flows(self):
        res = _run_node(
            _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR)))
            + r"""
            (async () => {
              const calls = [];
              HX.mcp.call = async (tool, args) => {
                calls.push({ tool, args });
                if (tool === 'session_export_mix') return { jobId: 'j1' };
                if (tool === 'export_status') return { jobs: [{ jobId: 'j1', state: 'done', progress: 1 }] };
                return { ok: true };
              };

              // 1. Demo mode: no RPC call, mock summary shown
              HX.exportDialog.open({ renderedTrack: 'master' });
              await HX.exportDialog.run();
              const demoSummaryVisible = !HX.$('#expSummary').hidden;
              const demoCalls = calls.length;
              HX.exportDialog.close();

              // 2. Live engine mode: calls session_export_mix + export_status
              HX.mcp.connected = true;
              HX.live.on = true;
              HX.exportDialog.open({ renderedTrack: 'master' });
              // The progress and the place of the file are at the end of a dialog that is taller than the screen.
              const dialog = HX.$('#expSummary').parentNode;
              dialog.scrollHeight = 1018;
              dialog.scrollTop = 0;
              await HX.exportDialog.run();
              const scrolledTo = dialog.scrollTop;
              const liveSummaryVisible = !HX.$('#expSummary').hidden;
              const liveCalls = calls.map((c) => c.tool);
              const said = {}, words = (n) => (n.children && n.children.length ? n.children.map(words).join(' | ') : String(n.textContent || n.nodeValue || ''));
              for (const [name, format, depth] of [['wav', 'wav', '24'], ['float', 'wav', '32'], ['flac', 'flac', '32'], ['mp3', 'mp3', '24']]) {
                HX.exportDialog.close();
                HX.exportDialog.open({ renderedTrack: 'master', format, bitDepth: depth });
                await HX.exportDialog.run();
                said[name] = words(HX.$('#expSummary'));
              }
              HX.exportDialog.close();

              console.log(JSON.stringify({ demoSummaryVisible, demoCalls, liveSummaryVisible, liveCalls, scrolledTo, said }));
            })();
            """
        )
        self.assertTrue(res["demoSummaryVisible"])
        self.assertEqual(res["demoCalls"], 0)
        self.assertTrue(res["liveSummaryVisible"])
        self.assertEqual(res["scrolledTo"], 1018)
        self.assertIn("session_export_mix", res["liveCalls"])
        self.assertIn("export_status", res["liveCalls"])
        # what the file is, in words a person knows: an MP3 has no bit depth, a FLAC holds 24 bits, no name of an engine call
        said = res["said"]
        self.assertIn("WAV · 48000 Hz · 24-bit", said["wav"])
        self.assertIn("32-bit float", said["float"])
        self.assertIn("FLAC · 48000 Hz · 24-bit", said["flac"])
        self.assertIn("MP3 · 48000 Hz · 320 kbps", said["mp3"])
        self.assertNotIn("-bit", said["mp3"])
        for text in said.values():
            self.assertIn("the whole mix", text)
            self.assertNotIn("session_export", text)

    def test_quick_export_double_click_does_not_close_overlay_via_backdrop(self):
        res = _run_node(
            _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR)))
            + r"""
            let fakeNow = 1000;
            Date.now = () => fakeNow;

            HX.exportDialog.open();
            const overlay = HX.$('#exportOverlay');
            const dlg = overlay.querySelector('.export-dlg');
            const openInitial = HX.exportDialog.isOpen();

            // Click 2 from double-clicking #btnQuickExport lands on backdrop <350ms after open
            fakeNow = 1080;
            overlay.dispatch('pointerdown', { target: overlay });
            overlay.dispatch('mousedown', { target: overlay });
            overlay.dispatch('click', { target: overlay });
            const openAfterDoubleClick = HX.exportDialog.isOpen();

            // Stray backdrop click without fresh pointerdown/mousedown does not close even after 350ms
            fakeNow = 1500;
            overlay.dispatch('click', { target: overlay });
            const openAfterClickWithoutDown = HX.exportDialog.isOpen();

            // Drag starting inside dialog and releasing on backdrop does not close
            fakeNow = 1600;
            overlay.dispatch('pointerdown', { target: dlg });
            overlay.dispatch('click', { target: overlay });
            const openAfterDragOut = HX.exportDialog.isOpen();

            // Genuine backdrop click >=350ms after open closes cleanly
            fakeNow = 1700;
            overlay.dispatch('pointerdown', { target: overlay });
            overlay.dispatch('mousedown', { target: overlay });
            overlay.dispatch('click', { target: overlay });
            const openAfterRealBackdropClick = HX.exportDialog.isOpen();

            console.log(JSON.stringify({
              openInitial,
              openAfterDoubleClick,
              openAfterClickWithoutDown,
              openAfterDragOut,
              openAfterRealBackdropClick,
            }));
            """
        )
        self.assertTrue(res["openInitial"])
        self.assertTrue(res["openAfterDoubleClick"])
        self.assertTrue(res["openAfterClickWithoutDown"])
        self.assertTrue(res["openAfterDragOut"])
        self.assertFalse(res["openAfterRealBackdropClick"])


if __name__ == "__main__":
    unittest.main()
