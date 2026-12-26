"""Unit tests for HypnoDAW Ableton Live-style Settings / Preferences Modal (⌘,)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from hypnomix.app import daw_audio
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)
JS_DIR = ROOT / "js"
CSS_DIR = ROOT / "css"


def _run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    proc = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_timeouts.scaled(20),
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
    selected: false,
    tabIndex: 0,
    value: '',
    scrollTop: 0,
    _textContent: '',
    dataset: {},
    style: {
      setProperty(k, v) { this[k] = v; },
      removeProperty(k) { delete this[k]; },
      getPropertyValue(k) { return this[k] || ''; },
    },
    attrs: {},
    children: [],
    parentNode: null,
    parentElement: null,
    _listeners: {},
    classList: {
      _set: new Set(),
      add(...cs) { cs.forEach((c) => { if (c) this._set.add(c); }); },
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
    get textContent() {
      if (this.children.length === 0) return this._textContent;
      return this.children.map((c) => (c.nodeType === 3 ? c.textContent : c.textContent)).join('');
    },
    set textContent(v) {
      this._textContent = String(v == null ? '' : v);
      this.children = [];
    },
    setAttribute(k, v) {
      this.attrs[k] = String(v);
      if (k === 'id') this.id = String(v);
      if (k === 'value') this.value = String(v);
      if (k === 'tabindex') this.tabIndex = Number(v);
      if (k === 'hidden') this.hidden = (v !== false && v !== 'false');
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        this.dataset[camel] = String(v);
      }
    },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    append(...nodes) {
      for (const n of nodes) {
        if (n == null || n === false) continue;
        const child = (n && n.nodeType)
          ? n
          : { nodeType: 3, textContent: String(n), parentNode: this, parentElement: this };
        child.parentNode = this;
        child.parentElement = this;
        this.children.push(child);
      }
    },
    replaceChildren(...nodes) {
      this.children = [];
      this._textContent = '';
      this.append(...nodes);
    },
    addEventListener(ev, fn) { (this._listeners[ev] = this._listeners[ev] || []).push(fn); },
    removeEventListener(ev, fn) {
      this._listeners[ev] = (this._listeners[ev] || []).filter((f) => f !== fn);
    },
    click() { return this.dispatch('click'); },
    dispatch(ev, e) {
      e = Object.assign({
        type: ev,
        target: this,
        defaultPrevented: false,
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
        const attrMatch = p.match(/^\[([a-z0-9-]+)(?:=["']?([^"'\]]+)["']?)?\]$/i);
        if (attrMatch) {
          const ak = attrMatch[1], av = attrMatch[2];
          if (!(ak in n.attrs)) return false;
          return av === undefined ? true : n.attrs[ak] === av;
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
const docEl = makeEl('html');
docEl.dataset.theme = 'dark';
docEl.dataset.scheme = 'amber';
const btnSettings = makeEl('button'); btnSettings.id = 'btnSettings';
const btnConnect = makeEl('button'); btnConnect.id = 'btnConnect';
const btnMono = makeEl('button'); btnMono.id = 'btnMono';
const topCountIn = makeEl('select'); topCountIn.id = 'topCountIn'; topCountIn.value = '1';
const globalQuant = makeEl('select'); globalQuant.id = 'globalQuant'; globalQuant.value = '1 Bar';
const cpuPct = makeEl('span'); cpuPct.id = 'cpuPct'; cpuPct.textContent = '14%';
const settingsOverlay = makeEl('div'); settingsOverlay.id = 'settingsOverlay'; settingsOverlay.hidden = true;
body.append(btnSettings, btnConnect, btnMono, topCountIn, globalQuant, cpuPct, settingsOverlay);

const storageMap = new Map();
global.localStorage = {
  getItem(k) { return storageMap.has(k) ? storageMap.get(k) : null; },
  setItem(k, v) { storageMap.set(k, String(v)); },
  removeItem(k) { storageMap.delete(k); },
};

global.document = {
  body,
  documentElement: docEl,
  activeElement: btnSettings,
  createElement(tag) { return makeEl(tag); },
  createTextNode(t) { return { nodeType: 3, textContent: String(t) }; },
  querySelector(sel) { return body.querySelector(sel); },
  querySelectorAll(sel) { return body.querySelectorAll(sel); },
  getElementById(id) { return body.querySelector('#' + id); },
};

const listeners = {};
const toasts = [];
const apiCalls = { get: [], post: [] };
const toneEvents = [];

class MockAudioContext {
  constructor() {
    this.state = 'running';
    this.currentTime = 0;
    this.destination = { id: 'dest' };
    toneEvents.push('ctx:new');
  }
  createOscillator() {
    const osc = {
      type: 'sine',
      frequency: {
        value: 440,
        setTargetAtTime(v) { this.value = v; toneEvents.push('osc:freq:' + v); },
      },
      connect() { toneEvents.push('osc:connect'); },
      disconnect() { toneEvents.push('osc:disconnect'); },
      start() { toneEvents.push('osc:start:' + this.frequency.value); },
      stop() { toneEvents.push('osc:stop'); },
    };
    return osc;
  }
  createGain() {
    return {
      gain: {
        value: 1,
        setValueAtTime(v) { this.value = v; },
        setTargetAtTime(v) { this.value = v; toneEvents.push('gain:' + Number(v).toFixed(4)); },
      },
      connect() {},
      disconnect() {},
    };
  }
}

const mockPrefs = new Map();
global.window = {
  AudioContext: MockAudioContext,
  addEventListener() {},
  HX: {
    $: (s, r) => (r || document).querySelector(s),
    h(sel, attrs, ...kids) {
      const m = String(sel || 'div').match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i);
      const el = makeEl((m && m[1]) || 'div');
      if (m && m[2]) {
        m[2].replace(/([.#])([\w-]+)/g, (_, t, n) => {
          if (t === '.') el.classList.add(n);
          else el.id = n;
        });
      }
      if (attrs) {
        for (const [k, v] of Object.entries(attrs)) {
          if (v == null || v === false) continue;
          if (k === 'style' && typeof v === 'object') {
            for (const [sk, sv] of Object.entries(v)) if (sv != null) el.style[sk] = sv;
          } else if (k === 'hidden') {
            el.hidden = !!v;
          } else if (k.startsWith('on') && typeof v === 'function') {
            el.addEventListener(k.slice(2), v);
          } else if (k === 'value') {
            el.value = String(v);
            el.setAttribute('value', String(v));
          } else {
            el.setAttribute(k, v === true ? '' : v);
          }
        }
      }
      el.append(...kids.flat(Infinity));
      return el;
    },
    on(ev, fn) {
      (listeners[ev] = listeners[ev] || []).push(fn);
      return () => { listeners[ev] = (listeners[ev] || []).filter((f) => f !== fn); };
    },
    emit(ev, data) { (listeners[ev] || []).slice().forEach((fn) => fn(data)); },
    toast(msg) { toasts.push(msg); },
    prefs: {
      get(k, d) { return mockPrefs.has(k) ? mockPrefs.get(k) : d; },
      set(k, v) { mockPrefs.set(k, v); },
    },
    S: { ui: { countIn: '1', mono: false, followMode: 'page' }, tracks: [] },
    mcp: {
      connected: true,
      tools: ['plugin_rescan', 'plugin_blocklist', 'plugin_scan_status'],
      calls: [],
      has(n) { return this.tools.includes(n); },
      async call(tool, args) {
        this.calls.push({ tool, args });
        if (tool === 'plugin_blocklist' && args && args.action === 'list') {
          return {
            blocklisted: [{ id: 'bad-synth', name: 'CrashSynth', reason: 'Audio thread hang' }],
            bypassed: [{ id: 'heavy-lim', name: 'WatchdogLimiter', reason: 'Timeout' }],
          };
        }
        return { ok: true };
      },
    },
    liveEngine: { plugins: [{ name: 'EQ' }, { name: 'Comp' }, { name: 'Reverb' }] },
    api: {
      inApp: true,
      async get(url) {
        apiCalls.get.push(url);
        return {
          devices: [
            { name: 'MacBook Pro Microphone', inputs: 1, outputs: 0, sample_rate: 48000, default_input: true, default_output: false, transport: 'Built-in', is_headphone_candidate: false },
            { name: 'USB Audio Interface 2x2', inputs: 2, outputs: 2, sample_rate: 48000, default_input: false, default_output: true, transport: 'USB', is_headphone_candidate: true },
            { name: 'External Headphones', inputs: 0, outputs: 2, sample_rate: 48000, default_input: false, default_output: false, transport: 'Built-in', is_headphone_candidate: true },
          ],
          settings: {
            audio: {
              backend: 'CoreAudio',
              input_device: 'USB Audio Interface 2x2',
              output_device: 'USB Audio Interface 2x2',
              headphone_device: 'External Headphones',
              cue_out_pair: '3-4',
              sample_rate: 48000,
              buffer_size: 256,
              driver_error_comp_ms: 0.0,
              test_tone_hz: 440,
              test_tone_db: -12,
            },
          },
          latency: { sample_rate: 48000, buffer_size: 256, input_ms: 5.33, output_ms: 5.33, roundtrip_ms: 10.67, pdc_ms: 0.0, total_ms: 10.67 },
          supported_backends: ['CoreAudio', 'JACK', 'None (Dummy)'],
          supported_sample_rates: [44100, 48000, 88200, 96000],
          supported_buffer_sizes: [32, 64, 128, 256, 512, 1024, 2048],
          restart_required: false,
        };
      },
      async post(url, body) {
        apiCalls.post.push({ url, body });
        return { ok: true, settings: body, restart_required: false };
      },
    },
  },
};
global.HX = window.HX;

const code = fs.readFileSync(path.join(JS_DIR, 'settings.js'), 'utf8');
vm.runInThisContext(code, { filename: 'settings.js' });
"""


class TestDawSettings(unittest.TestCase):
    def test_modal_open_close_toggle_escape_and_focus_trap(self) -> None:
        res = _run_node(
            _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR)))
            + r"""
            (async () => {
              const beforeOpen = HX.settings.isOpen();
              HX.settings.open();
              await new Promise((r) => setTimeout(r, 10));
              const open1 = HX.settings.isOpen();
              const activeAfterOpen = document.activeElement.id;

              const overlay = HX.$('#settingsOverlay');
              overlay.dispatch('keydown', { key: 'Tab', shiftKey: false });
              const afterTab = document.activeElement.id;

              overlay.dispatch('keydown', { key: 'Escape' });
              const openAfterEsc = HX.settings.isOpen();
              const restoredFocus = document.activeElement.id;

              HX.settings.toggle('plugins');
              const toggledOpen = HX.settings.isOpen();
              const toggledTab = HX.settings.getState().activeTab;
              HX.settings.toggle('plugins');
              const toggledClosed = HX.settings.isOpen();

              console.log(JSON.stringify({
                beforeOpen, open1, activeAfterOpen, afterTab,
                openAfterEsc, restoredFocus, toggledOpen, toggledTab, toggledClosed
              }));
            })();
            """
        )
        self.assertFalse(res["beforeOpen"])
        self.assertTrue(res["open1"])
        self.assertEqual(res["activeAfterOpen"], "stSearch")
        self.assertNotEqual(res["afterTab"], "stSearch")
        self.assertFalse(res["openAfterEsc"])
        self.assertEqual(res["restoredFocus"], "btnSettings")
        self.assertTrue(res["toggledOpen"])
        self.assertEqual(res["toggledTab"], "plugins")
        self.assertFalse(res["toggledClosed"])

    def test_all_eight_tabs_render_cleanly_with_controls(self) -> None:
        res = _run_node(
            _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR)))
            + r"""
            (async () => {
              HX.settings.open();
              await new Promise((r) => setTimeout(r, 10));
              const navButtons = HX.$('#settingsOverlay').querySelectorAll('.st-nav-item');
              const results = [];
              for (const tab of HX.settings.TABS) {
                HX.settings.setTab(tab.id);
                await new Promise((r) => setTimeout(r, 5));
                const body = HX.$('#settingsOverlay').querySelector('.st-body');
                const title = body.querySelector('.st-pane-title').textContent;
                const cards = body.querySelectorAll('.st-card').length;
                const rows = body.querySelectorAll('.st-row').length;
                results.push({ id: tab.id, title, cards, rows, hasText: body.textContent.length > 40 });
              }
              HX.settings.close();
              console.log(JSON.stringify({ navCount: navButtons.length, results }));
            })();
            """
        )
        self.assertEqual(res["navCount"], 10)
        self.assertEqual(len(res["results"]), 10)
        for tab_res in res["results"]:
            self.assertGreaterEqual(tab_res["cards"], 1, f"Tab {tab_res['id']} rendered no cards")
            self.assertTrue(tab_res["hasText"], f"Tab {tab_res['id']} rendered empty body")

    def test_live_latency_calculation_and_display_matches_backend(self) -> None:
        res = _run_node(
            _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR)))
            + r"""
            (async () => {
              HX.settings.open('audio');
              await new Promise((r) => setTimeout(r, 15));
              const defLat = HX.settings.computeLatency();
              const defPill = HX.$('#stLatencyText').textContent;
              const defIn = HX.$('#stLatIn').textContent;
              const defRt = HX.$('#stLatRt').textContent;

              // Click Tracking 64 preset button
              const btn64 = HX.$('#settingsOverlay').querySelector('[data-buf-preset="64"]');
              btn64.click();
              const lat64 = HX.settings.computeLatency();
              const pill64 = HX.$('#stLatencyText').textContent;
              const restartAfter64 = HX.settings.isAudioRestartNeeded();

              // Change sample rate to 44100, buffer to 1024, driver error comp to 2.5 ms
              const srSel = HX.$('#stSampleRate');
              srSel.value = '44100';
              srSel.dispatch('change');
              const btn1024 = HX.$('#settingsOverlay').querySelector('[data-buf-preset="1024"]');
              btn1024.click();
              const compNum = HX.$('#stErrCompNum');
              compNum.value = '2.5';
              compNum.dispatch('change');
              const latCustom = HX.settings.computeLatency();
              const rtCustomText = HX.$('#stLatRt').textContent;

              HX.settings.close();
              console.log(JSON.stringify({
                defLat, defPill, defIn, defRt,
                lat64, pill64, restartAfter64,
                latCustom, rtCustomText
              }));
            })();
            """
        )
        py_def = daw_audio.compute_io_latency(48000, 256, 0.0)
        self.assertEqual(res["defLat"]["input_ms"], py_def["input_ms"])
        self.assertEqual(res["defLat"]["output_ms"], py_def["output_ms"])
        self.assertEqual(res["defLat"]["roundtrip_ms"], py_def["roundtrip_ms"])
        self.assertIn("10.7 ms RT", res["defPill"])
        self.assertEqual(res["defIn"], "5.33 ms")
        self.assertEqual(res["defRt"], "10.67 ms")

        py_64 = daw_audio.compute_io_latency(48000, 64, 0.0)
        self.assertEqual(res["lat64"]["roundtrip_ms"], py_64["roundtrip_ms"])
        self.assertIn("64 smp", res["pill64"])
        self.assertTrue(res["restartAfter64"])

        py_custom = daw_audio.compute_io_latency(44100, 1024, 2.5)
        self.assertEqual(res["latCustom"]["input_ms"], py_custom["input_ms"])
        self.assertEqual(res["latCustom"]["roundtrip_ms"], py_custom["roundtrip_ms"])
        self.assertEqual(res["rtCustomText"], f"{py_custom['roundtrip_ms']:.2f} ms")

    def test_audio_api_persistence_restart_and_test_tone(self) -> None:
        res = _run_node(
            _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR)))
            + r"""
            (async () => {
              HX.settings.open('audio');
              await new Promise((r) => setTimeout(r, 15));

              // Populated devices from GET /api/daw/audio
              const inputOptVals = HX.$('#stInputDev').children.map((o) => o.value);

              // Refresh devices button triggers GET /api/daw/audio?refresh=1
              HX.$('#stRefreshAudio').click();
              await new Promise((r) => setTimeout(r, 10));

              // Change buffer to 64 and click Apply & Restart Engine
              HX.$('#settingsOverlay').querySelector('[data-buf-preset="64"]').click();
              HX.$('#stApplyAudio').click();
              await new Promise((r) => setTimeout(r, 10));

              // Test Tone starts, updates, and stops cleanly on modal close
              HX.$('#stTestToneBtn').click();
              const toneOn = HX.settings.isTestToneActive();
              HX.settings.close();
              const toneAfterClose = HX.settings.isTestToneActive();

              console.log(JSON.stringify({
                gets: apiCalls.get,
                posts: apiCalls.post,
                inputOptVals,
                savedBuffer: HX.settings.get('audio', 'buffer_size'),
                toneOn,
                toneAfterClose,
                toneEvents
              }));
            })();
            """
        )
        self.assertIn("/api/daw/audio", res["gets"])
        self.assertIn("/api/daw/audio?refresh=1", res["gets"])
        self.assertIn("USB Audio Interface 2x2", res["inputOptVals"])
        self.assertEqual(res["savedBuffer"], 64)

        restart_posts = [p for p in res["posts"] if p["url"] == "/api/daw/audio" and p["body"].get("restart") is True]
        self.assertEqual(len(restart_posts), 1)
        self.assertEqual(restart_posts[0]["body"]["audio"]["buffer_size"], 64)

        self.assertTrue(res["toneOn"])
        self.assertFalse(res["toneAfterClose"])
        self.assertIn("osc:start:440", res["toneEvents"])
        self.assertIn("osc:stop", res["toneEvents"])

    def test_device_switches_live_only_when_the_engine_can(self) -> None:
        res = _run_node(
            _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR)))
            + r"""
            (async () => {
              const out = {};
              // an engine without audio_set_device: a device choice waits for Apply & Restart
              HX.settings.open('audio');
              await new Promise((r) => setTimeout(r, 15));
              const sel = HX.$('#stOutputDev');
              sel.value = 'External Headphones'; sel.dispatch('change');
              await new Promise((r) => setTimeout(r, 10));
              out.oldPostsAfterPick = apiCalls.post.filter((p) => p.url === '/api/daw/audio').length;
              out.oldRestartNeeded = HX.settings.isAudioRestartNeeded();
              HX.settings.close();

              // an engine with audio_set_device: the choice is switched at once, live, never with a restart
              HX.mcp.tools.push('audio_set_device');
              HX.settings.open('audio');
              await new Promise((r) => setTimeout(r, 15));
              const sel2 = HX.$('#stOutputDev');
              sel2.value = 'External Headphones'; sel2.dispatch('change');
              await new Promise((r) => setTimeout(r, 15));
              const posts = apiCalls.post.filter((p) => p.url === '/api/daw/audio');
              out.newPost = posts[posts.length - 1].body;
              out.newRestartNeeded = HX.settings.isAudioRestartNeeded();
              HX.settings.close();
              console.log(JSON.stringify(out));
            })();
            """
        )
        self.assertEqual(res["oldPostsAfterPick"], 0)
        self.assertTrue(res["oldRestartNeeded"])
        self.assertIs(res["newPost"]["live_swap"], True)
        self.assertIs(res["newPost"]["restart"], False)
        self.assertEqual(res["newPost"]["audio"]["output_device"], "External Headphones")
        self.assertFalse(res["newRestartNeeded"])

    def test_search_filter_and_module_integrations(self) -> None:
        res = _run_node(
            _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR)))
            + r"""
            (async () => {
              const log = [];
              HX.lowLatency = {
                setEnabled(v) { log.push('ll:en:' + v); },
                setThreshold(v) { log.push('ll:thr:' + v); },
                getSummary() { return { bypassedCount: 2, savedMs: 18.4, bypassed: [{ name: 'Pro-L 2' }, { name: 'LinearEQ' }] }; },
              };
              HX.cueMon = {
                setSoloMode(v) { log.push('cue:solo:' + v); },
                setMono(v) { log.push('cue:mono:' + v); },
              };
              HX.midiMap = {
                CONTROL_SURFACES: ['None', 'Ableton Push 2 / 3', 'Generic MIDI'],
                getSurfaces() { return Array.from({ length: 6 }, (_, i) => ({ slot: i + 1, surface: 'None', inputId: '', outputId: '' })); },
                setSurface(slot, p) { log.push('surf:' + slot + ':' + p.surface); },
                getTakeoverMode() { return 'none'; },
                setTakeoverMode(m) { log.push('takeover:' + m); },
                getPorts() { return { inputs: [{ id: 'in1', name: 'Push 2', track: true, sync: false, remote: true }], outputs: [] }; },
                setPortFlag(dir, id, flag, val) { log.push('port:' + dir + ':' + id + ':' + flag + ':' + val); },
                listBindings() { return [{ id: 'b1' }]; },
                clearBindings() { log.push('midi:clear'); },
              };
              HX.keyMap = {
                listBindings() { return [{ id: 'k1' }]; },
                clearBindings() { log.push('key:clear'); },
              };
              HX.themes = {
                getTheme() { return docEl.dataset.theme; },
                getScheme() { return docEl.dataset.scheme; },
                applyTheme(t) { docEl.dataset.theme = t; log.push('theme:' + t); },
                applyScheme(s) { docEl.dataset.scheme = s; log.push('scheme:' + s); },
              };
              HX.setScale = (k) => log.push('scale:' + k);
              HX.setKeymap = (k) => log.push('keymap:' + k);
              HX.applyLayoutPreset = (p) => log.push('layout:' + p);
              HX.batchd = { setCountIn: async (n) => log.push('countin:' + n) };
              HX.launch = { setGlobalQuantize: (q) => log.push('quant:' + q) };
              HX.templates = {
                collectAll() { log.push('tpl:collect'); },
                snapshotCurrentAsDefault() { log.push('tpl:default'); },
                openModal() { log.push('tpl:open'); },
              };

              HX.settings.open('monitoring');
              await new Promise((r) => setTimeout(r, 10));
              const llBypassedText = HX.$('#stLlBypassedCount').textContent;
              const llSavedText = HX.$('#stLlSavedMs').textContent;

              // Toggle Low-Latency Mode & Master Mono
              const llChk = HX.$('#stLlMode');
              llChk.checked = true; llChk.dispatch('change');
              const monoChk = HX.$('#stMasterMono');
              monoChk.checked = true; monoChk.dispatch('change');

              // Tab 3: MIDI surface slot 1 + clear MIDI/Key bindings
              HX.settings.setTab('midi');
              const s1 = HX.$('#stSurf_1');
              s1.value = 'Ableton Push 2 / 3'; s1.dispatch('change');
              HX.$('#stClearMidiMap').click();
              HX.$('#stClearKeyMap').click();

              // Tab 4: Plugins rescan & blocklist
              HX.settings.setTab('plugins');
              await new Promise((r) => setTimeout(r, 10));
              HX.$('#stRescanPlugins').click();
              await new Promise((r) => setTimeout(r, 10));

              // Tab 5: Record & Launch
              HX.settings.setTab('record');
              const lq = HX.$('#stLaunchQuant');
              lq.value = '1/4'; lq.dispatch('change');

              // Tab 6: Look & Feel
              HX.settings.setTab('look');
              HX.$('#settingsOverlay').querySelector('[data-theme-opt="paper"]').click();
              HX.$('#settingsOverlay').querySelector('[data-scheme-opt="cyan"]').click();
              const km = HX.$('#stKeymap');
              km.value = 'logic'; km.dispatch('change');
              HX.$('#stResetLayout').click();

              // Tab 7: Library actions
              HX.settings.setTab('library');
              HX.$('#stCollectAll').click();
              HX.$('#stSaveDefaultTpl').click();

              // Search filter across all tabs
              const srch = HX.$('#stSearch');
              srch.value = 'vst3'; srch.dispatch('input');
              const searchFoundText = HX.$('#settingsOverlay').querySelector('.st-body').textContent;
              srch.value = 'zzzz_no_match_999'; srch.dispatch('input');
              const searchEmptyText = HX.$('#settingsOverlay').querySelector('.st-body').textContent;
              HX.$('#stSearchClear').click();
              const afterClearTitle = HX.$('#settingsOverlay').querySelector('.st-pane-title').textContent;

              HX.settings.close();
              console.log(JSON.stringify({
                log,
                llBypassedText,
                llSavedText,
                mcpToolsCalled: HX.mcp.calls.map((c) => c.tool),
                searchHasVst3: searchFoundText.includes('VST3'),
                searchHasEmpty: searchEmptyText.includes('No settings match'),
                afterClearTitle,
              }));
            })();
            """
        )
        self.assertIn("2 (Pro-L 2, LinearEQ)", res["llBypassedText"])
        self.assertEqual(res["llSavedText"], "18.4 ms")
        for expected in (
            "ll:en:true",
            "cue:mono:true",
            "surf:1:Ableton Push 2 / 3",
            "midi:clear",
            "key:clear",
            "quant:beat",
            "theme:paper",
            "scheme:cyan",
            "keymap:logic",
            "layout:reset",
            "tpl:collect",
            "tpl:default",
        ):
            self.assertIn(expected, res["log"])
        self.assertIn("plugin_rescan", res["mcpToolsCalled"])
        self.assertIn("plugin_blocklist", res["mcpToolsCalled"])
        self.assertTrue(res["searchHasVst3"])
        self.assertTrue(res["searchHasEmpty"])
        self.assertEqual(res["afterClearTitle"], "Library & Files")

    def test_record_count_in_shows_what_the_toolbar_and_engine_use(self) -> None:
        res = _run_node(
            _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR)))
            + r"""
            (async () => {
              HX.T = { countInBars: 1 };                 /* toolbar/engine say 1 bar; the stored setting is still '0' */
              HX.settings.open();
              await new Promise((r) => setTimeout(r, 10));
              HX.settings.setTab('record');
              await new Promise((r) => setTimeout(r, 5));
              const segs = HX.$('#settingsOverlay').querySelectorAll('[aria-label=Count-In]');
              const on = segs.length ? segs[0].querySelectorAll('.on').map((b) => b.textContent) : [];
              HX.settings.close();
              console.log(JSON.stringify({ n: segs.length, on }));
            })();
            """
        )
        self.assertEqual(res["n"], 1)
        self.assertEqual(res["on"], ["1 Bar"])

    def test_no_switch_only_stores_its_value(self) -> None:
        """A row whose handler does nothing but save needs somebody who reads the value: twelve rows had nobody."""
        src = (JS_DIR / "settings.js").read_text(encoding="utf-8")
        others = "".join(f.read_text(encoding="utf-8") for f in JS_DIR.glob("*.js") if f.name != "settings.js")
        others += "".join(f.read_text(encoding="utf-8") for f in ROOT.parent.glob("*.py") if f.name != "daw_audio.py")
        only = set(re.findall(r"\(v\) => patchField\('\w+', '(\w+)', (?:v|Number\(v\))\)", src))
        only |= set(re.findall(r"\(v\) => \{\s*patchField\('\w+', '(\w+)', (?:v|Number\(v\))\);\s*(?:renderBody\(\);\s*)?\}", src))
        self.assertIn("exclusive_solo", only)
        read_here = {k for k in only if re.search(r"\bp\." + k + r"\) formats\.push", src)}      # the rescan reads the formats
        self.assertEqual(sorted(k for k in only - read_here if not re.search(r"\b" + k + r"\b", others)), [])

    def test_the_preferences_speak_in_words_and_name_studio_link(self) -> None:
        from hypnomix.workflow import prefs as P
        res = _run_node(
            _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR)))
            + "const LIST = " + json.dumps([dict(q, value=None) for q in P.QUESTIONS]) + ";"
            + r"""
            (async () => {
              const get = HX.api.get;
              LIST[2].value = -12;                          /* set on the command line, not one of the usual answers */
              HX.api.get = async (u) => (u === '/api/prefs' ? LIST : get(u));
              HX.settings.open();
              HX.settings.setTab('prefs');
              await new Promise((r) => setTimeout(r, 20));
              const body = HX.$('#settingsOverlay').querySelector('.st-body');
              console.log(JSON.stringify({ text: body.textContent, words: LIST.map((q) => HX.settings.prefWords(q)) }));
              HX.settings.close();
            })();
            """
        )
        for q in P.QUESTIONS:
            self.assertNotIn(q["key"], res["text"], "the command line's key is not a title")
        self.assertIn("Which DAW do you work in?", res["text"])
        self.assertIn("Open Studio Link", res["text"])
        self.assertNotIn("`", res["text"])
        self.assertNotRegex(res["text"], r"any (whole )?number", "here one picks from a list, a number can't be typed")
        daw, lufs = res["words"][0], res["words"][2]
        self.assertIn({"value": "ardour", "label": "HypnoDAW"}, daw["options"])
        self.assertEqual(lufs["now"], "-12")
        self.assertIn("-12", [o["value"] for o in lufs["options"]])

    def test_css_structure_and_max_zoom_safety(self) -> None:
        css = (CSS_DIR / "settings.css").read_text(encoding="utf-8")
        required_selectors = [
            "#settingsOverlay",
            ".st-modal",
            ".st-nav",
            ".st-body",
            ".st-row",
            ".st-grid",
            ".ll-badge",
            ".ll-track-lat",
            "#btnLowLatency",
            "#midiLed",
            ".cue-sec",
            ".mon-pills",
            ".mon-pill",
            ".arr-fold-btn",
            ".midi-map-mode",
            ".key-map-mode",
            ".tr-dense",
        ]
        for sel in required_selectors:
            self.assertIn(sel, css, f"Missing required CSS selector {sel} in settings.css")

        self.assertIn("min(920px, 94vw)", css)
        self.assertIn("min(680px, 90vh)", css)
        self.assertIn("overflow-y: auto", css)
        self.assertIn("min-width: 0", css)
        self.assertIn('[data-theme="light"]', css)
        self.assertIn('[data-theme="paper"]', css)


if __name__ == "__main__":
    unittest.main()
