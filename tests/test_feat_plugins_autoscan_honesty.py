"""Tests for native HypnoMix plugin metadata, rescan cache refresh, auto-check, honesty pass, and DMG staging hook."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from hypnomix.app import daw_plugins as P
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
DAW_JS = ROOT / "hypnomix" / "app" / "daw" / "js"
BUILD_DMG = ROOT / "packaging" / "mac" / "build_dmg.sh"


def _run_node(case, script):
    node = shutil.which("node")
    if not node:
        case.skipTest("node is not installed")
    with tempfile.TemporaryDirectory(prefix="hx-feat-w4-") as td:
        f = Path(td) / "check.js"
        f.write_text(script, encoding="utf-8")
        proc = subprocess.run(
            [node, str(f)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=_timeouts.scaled(60),
        )
    case.assertEqual(proc.returncode, 0, f"node failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    return json.loads(lines[-1])


_DOM_HARNESS = r"""
const fs = require('fs');
const window = globalThis;
window.window = window;
window.innerWidth = 1280;
window.innerHeight = 800;
window.addEventListener = function () {};
window.removeEventListener = function () {};
window.requestAnimationFrame = function (fn) { return setTimeout(fn, 0); };
window.cancelAnimationFrame = function (id) { clearTimeout(id); };
window.localStorage = { _d: {}, getItem: function (k) { return k in this._d ? this._d[k] : null; }, setItem: function (k, v) { this._d[k] = String(v); } };
window.performance = window.performance || { now: function () { return Date.now(); } };

function makeEl(tag) {
  const attrs = Object.create(null);
  const listeners = Object.create(null);
  const style = Object.create(null);
  const cls = new Set();
  let txt = '';
  const el = {
    nodeType: 1,
    tagName: String(tag || 'div').toUpperCase(),
    kids: [],
    children: [],
    parentNode: null,
    attrs,
    dataset: Object.create(null),
    style: new Proxy(style, {
      get(t, k) {
        if (k === 'setProperty') return function (pk, pv) { t[pk] = String(pv); };
        return t[k] || '';
      },
      set(t, k, v) { t[k] = String(v); return true; },
    }),
    hidden: false,
    disabled: false,
    value: '',
    tabIndex: 0,
    classList: {
      add: function () { for (let i = 0; i < arguments.length; i++) if (arguments[i]) cls.add(arguments[i]); },
      remove: function () { for (let i = 0; i < arguments.length; i++) cls.delete(arguments[i]); },
      toggle: function (c, force) {
        const on = force !== undefined ? !!force : !cls.has(c);
        if (on) cls.add(c); else cls.delete(c);
        return on;
      },
      contains: function (c) { return cls.has(c); },
      toArray: function () { return Array.from(cls); },
    },
    get className() { return Array.from(cls).join(' '); },
    set className(v) { cls.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach(function (c) { cls.add(c); }); },
    get firstChild() { return el.children[0] || null; },
    get isConnected() {
      let cur = el;
      while (cur) {
        if (cur === document.body) return true;
        cur = cur.parentNode;
      }
      return false;
    },
    get textContent() {
      if (el.children.length) {
        return el.children.map(function (c) { return c.nodeType === 3 ? c.textContent : c.textContent; }).join('');
      }
      return txt;
    },
    set textContent(v) {
      txt = String(v == null ? '' : v);
      el.kids = [];
      el.children = [];
    },
    get innerHTML() { return ''; },
    set innerHTML(_v) { el.kids = []; el.children = []; txt = ''; },
    setAttribute: function (k, v) {
      attrs[k] = String(v);
      if (k === 'class') el.className = String(v);
      if (k === 'id') el.id = String(v);
      if (k === 'value') el.value = String(v);
      if (k === 'title') el.title = String(v);
      if (k.startsWith('data-')) {
        const dk = k.slice(5).replace(/-([a-z])/g, function (_, ch) { return ch.toUpperCase(); });
        el.dataset[dk] = String(v);
      }
    },
    getAttribute: function (k) { return k in attrs ? attrs[k] : null; },
    hasAttribute: function (k) { return k in attrs; },
    append: function () {
      for (let i = 0; i < arguments.length; i++) {
        const arg = arguments[i];
        if (arg == null || arg === false) continue;
        if (Array.isArray(arg)) { el.append.apply(el, arg); continue; }
        const node = typeof arg === 'object' && arg.nodeType ? arg : { nodeType: 3, textContent: String(arg), parentNode: null };
        node.parentNode = el;
        el.kids.push(node);
        el.children.push(node);
        if (el.tagName === 'SELECT' && node.nodeType === 1 && el.children.length === 1 && !el.value) {
          el.value = node.value || (node.attrs && node.attrs.value) || '';
        }
      }
    },
    appendChild: function (child) { el.append(child); return child; },
    removeChild: function (child) {
      const idx = el.children.indexOf(child);
      if (idx >= 0) { el.children.splice(idx, 1); el.kids.splice(idx, 1); child.parentNode = null; }
      return child;
    },
    remove: function () { if (el.parentNode) el.parentNode.removeChild(el); },
    replaceChildren: function () { el.kids = []; el.children = []; el.append.apply(el, arguments); },
    addEventListener: function (ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
    removeEventListener: function (ev, fn) { if (listeners[ev]) listeners[ev] = listeners[ev].filter(function (f) { return f !== fn; }); },
    dispatchEvent: function (ev) {
      const list = (listeners[ev.type] || []).slice();
      list.forEach(function (fn) { fn(ev); });
    },
    click: function () {
      const ev = { type: 'click', target: el, currentTarget: el, button: 0, preventDefault: function () {}, stopPropagation: function () {} };
      if (typeof el.onclick === 'function') el.onclick(ev);
      el.dispatchEvent(ev);
    },
    fire: function (type, extra) {
      const ev = Object.assign({ type, target: el, currentTarget: el, preventDefault: function () {}, stopPropagation: function () {} }, extra || {});
      if (typeof el['on' + type] === 'function') el['on' + type](ev);
      el.dispatchEvent(ev);
      return ev;
    },
    focus: function () {},
    blur: function () {},
    getBoundingClientRect: function () { return { left: 0, top: 0, right: 240, bottom: 200, width: 240, height: 200 }; },
    contains: function (other) {
      let cur = other;
      while (cur) { if (cur === el) return true; cur = cur.parentNode; }
      return false;
    },
    closest: function () { return null; },
    querySelectorAll: function (sel) {
      const out = [];
      const matchOne = function (n) {
        if (!n || n.nodeType !== 1) return false;
        if (sel.startsWith('.')) return n.classList.contains(sel.slice(1));
        if (sel.startsWith('#')) return n.id === sel.slice(1);
        const attrM = sel.match(/^\[([a-zA-Z0-9_-]+)(?:="([^"]*)")?\]$/);
        if (attrM) return attrM[2] !== undefined ? n.getAttribute(attrM[1]) === attrM[2] : n.hasAttribute(attrM[1]);
        return n.tagName.toLowerCase() === sel.toLowerCase();
      };
      const walk = function (n) {
        (n.children || []).forEach(function (c) {
          if (c.nodeType === 1) {
            if (matchOne(c)) out.push(c);
            walk(c);
          }
        });
      };
      walk(el);
      return out;
    },
    querySelector: function (sel) { return el.querySelectorAll(sel)[0] || null; },
    findAll: function (pred) {
      const out = [];
      const walk = function (n) {
        (n.children || []).forEach(function (c) {
          if (c.nodeType === 1) {
            if (pred(c)) out.push(c);
            walk(c);
          }
        });
      };
      walk(el);
      return out;
    },
  };
  return el;
}

const document = window.document = {
  hidden: false,
  body: makeEl('body'),
  createElement: makeEl,
  createElementNS: function (_ns, tag) { return makeEl(tag); },
  createTextNode: function (t) { return { nodeType: 3, textContent: String(t), parentNode: null }; },
  addEventListener: function () {},
  removeEventListener: function () {},
  querySelector: function (sel) { return document.body.querySelector(sel); },
  querySelectorAll: function (sel) { return document.body.querySelectorAll(sel); },
  getElementById: function (id) { return document.body.querySelector('#' + id); },
};

function makeH(sel, attrs) {
  const m = String(sel).match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i);
  const el = document.createElement((m && m[1]) || 'div');
  if (m && m[2]) {
    m[2].replace(/([.#])([\w-]+)/g, function (_, t, n) {
      if (t === '.') el.classList.add(n); else el.id = n;
    });
  }
  if (attrs) {
    Object.keys(attrs).forEach(function (k) {
      const v = attrs[k];
      if (v == null || v === false) return;
      if (k === 'text') el.textContent = v;
      else if (k === 'hidden') el.hidden = !!v;
      else if (k === 'disabled') el.disabled = !!v;
      else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
      else if (k.startsWith('on') && typeof v === 'function') { el[k] = v; el.addEventListener(k.slice(2), v); }
      else el.setAttribute(k, v === true ? '' : v);
    });
  }
  for (let i = 2; i < arguments.length; i++) el.append(arguments[i]);
  return el;
}
"""


class NativePluginSuiteMetadataTests(unittest.TestCase):
    EXPECTED_PLUGINS = {
        "HypnoMaster": {
            "category": "Mastering",
            "terms": ["5-band", "M/S EQ", "Low-End Focus", "Exciter", "4-band Dynamics", "Stereo Imager", "True-Peak Maximizer"],
        },
        "HypnoChannel": {
            "category": "Audio Effects",
            "terms": ["HPF/Gate", "Spectral Sculpt", "4-band Dynamic EQ", "Transient Shaper", "Exciter", "Console Comp", "Soft Clipper"],
        },
        "HypnoVocal": {
            "category": "Audio Effects",
            "terms": ["Breath Gate", "Auto-Level Rider", "Split-Band De-Esser", "4-band EQ", "Dual Comp", "Tube Sat", "Doubler", "Plate", "Ping-Pong Delay"],
        },
        "HypnoBalance": {
            "category": "Mastering",
            "terms": ["32-band", "4-band", "ITU-R BS.1770", "LUFS", "True Peak", "Phase Correlation"],
        },
        "HypnoBass": {
            "category": "Instruments",
            "terms": ["MPE", "wavetable", "6-op FM", "ZDF", "3-band OTT", "16-stage Disperser", "DJ FX"],
        },
        "The Hypnotizer": {
            "category": "Audio Effects",
            "terms": ["Key Shift", "Drive", "Filter", "Stutter/Pump", "Echo", "Wash", "Auto Mode"],
        },
        "HypnoJam": {
            "category": "AI Accompaniment",
            "terms": ["Magenta RealTime 3", "audio-to-audio", "accompaniment"],
        },
    }
    VALID_CATEGORIES = {"Instruments", "Audio Effects", "Mastering", "AI Accompaniment"}

    def test_all_seven_native_plugins_present_with_rich_metadata(self):
        self.assertTrue(hasattr(P, "NATIVE_PLUGINS"), "daw_plugins.NATIVE_PLUGINS must exist")
        native = P.NATIVE_PLUGINS
        categories_seen = set()
        for name, spec in self.EXPECTED_PLUGINS.items():
            self.assertIn(name, native, f"Missing native plugin metadata for {name}")
            entry = native[name]
            self.assertTrue(1 <= len(entry["what"].split()) <= 3, (name, entry["what"]))
            self.assertIn(entry["category"], self.VALID_CATEGORIES, (name, entry["category"]))
            self.assertEqual(entry["category"], spec["category"], name)
            categories_seen.add(entry["category"])
            self.assertIsInstance(entry["tags"], (list, tuple))
            self.assertGreaterEqual(len(entry["tags"]), 3, (name, entry["tags"]))
            desc = entry["description"]
            for term in spec["terms"]:
                self.assertIn(term.lower(), desc.lower(), f"{name} description missing {term!r}: {desc!r}")
        self.assertEqual(categories_seen, self.VALID_CATEGORIES)

    def test_describe_and_catalogue_enrich_native_plugins_across_formats(self):
        sample_plugins = []
        for idx, (name, fmt) in enumerate([
            ("HypnoMaster", "CLAP"),
            ("HypnoChannel", "VST3"),
            ("HypnoVocal", "AU"),
            ("HypnoBalance", "CLAP"),
            ("HypnoBass", "VST3"),
            ("The Hypnotizer", "AU"),
            ("HypnoJam", "CLAP"),
        ]):
            info = {"pluginId": f"{fmt.lower()}:hx-{idx}", "uniqueId": f"hx-{idx}", "typeLabel": fmt, "name": name, "category": "Plugin"}
            what, src = P.describe(info)
            self.assertEqual(src, "native", name)
            self.assertTrue(1 <= len(what.split()) <= 3, (name, what))
            sample_plugins.append(info)

        cat = P.catalogue(sample_plugins, dirs=[])
        json.dumps(cat)
        for info in sample_plugins:
            entry = cat["what"][info["pluginId"]]
            self.assertEqual(entry["from"], "native", info["name"])
            self.assertTrue(entry.get("description"), info["name"])
            self.assertIn(entry.get("category"), self.VALID_CATEGORIES, info["name"])
            self.assertTrue(entry.get("tags"), info["name"])


class LiveAndBrowserRescanRefreshTests(unittest.TestCase):
    def test_live_refresh_plugins_functional_categories_and_browser_rescan_check_new(self):
        script = _DOM_HARNESS + f"""
const listeners = Object.create(null);
const events = [];
const posts = [];
const mcpCalls = [];
const toasts = [];
let scanMode = 'sync';
let pollStep = 0;
let availablePlugins = [
  {{ pluginId: 'lv2:ace-eq', uniqueId: 'ace-eq', type: 'lv2', typeLabel: 'LV2', name: 'ACE EQ', isEffect: true, isInstrument: false, creator: 'Engine' }},
  {{ pluginId: 'lua:simpler', uniqueId: 'simpler', type: 'lua', typeLabel: 'Lua', name: 'HypnoMix Simpler', isEffect: false, isInstrument: true, creator: 'HypnoMix' }},
  {{ pluginId: 'lua:sampler', uniqueId: 'sampler', type: 'lua', typeLabel: 'Lua', name: 'HypnoMix Sampler', isEffect: false, isInstrument: true, creator: 'HypnoMix' }},
  {{ pluginId: 'clap:hm', uniqueId: 'hm', type: 'clap', typeLabel: 'CLAP', name: 'HypnoMaster', isEffect: true, isInstrument: false, creator: 'HypnoMix' }},
  {{ pluginId: 'clap:hc', uniqueId: 'hc', type: 'clap', typeLabel: 'CLAP', name: 'HypnoChannel', isEffect: true, isInstrument: false, creator: 'HypnoMix' }},
  {{ pluginId: 'clap:hv', uniqueId: 'hv', type: 'clap', typeLabel: 'CLAP', name: 'HypnoVocal', isEffect: true, isInstrument: false, creator: 'HypnoMix' }},
  {{ pluginId: 'clap:hb', uniqueId: 'hb', type: 'clap', typeLabel: 'CLAP', name: 'HypnoBalance', isEffect: true, isInstrument: false, creator: 'HypnoMix' }},
  {{ pluginId: 'clap:hyp', uniqueId: 'hyp', type: 'clap', typeLabel: 'CLAP', name: 'The Hypnotizer', isEffect: true, isInstrument: false, creator: 'HypnoMix' }},
  {{ pluginId: 'clap:hj', uniqueId: 'hj', type: 'clap', typeLabel: 'CLAP', name: 'HypnoJam', isEffect: true, isInstrument: false, creator: 'HypnoMix' }},
];

const browserEl = makeEl('div');
browserEl.id = 'browser';
const sidecol = makeEl('div');
sidecol.id = 'sidecol';
const appEl = makeEl('div');
appEl.id = 'app';
sidecol.append(browserEl);
appEl.append(sidecol);
document.body.append(appEl);

const HX = window.HX = {{
  h: makeH,
  $: function (s) {{ return s === '#browser' ? browserEl : s === '#sidecol' ? sidecol : s === '#app' ? appEl : null; }},
  $$: function (s, root) {{ return (root || document.body).querySelectorAll(s); }},
  on: function (ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
  emit: function (ev, data) {{ events.push(ev); (listeners[ev] || []).forEach(function (fn) {{ fn(data); }}); }},
  clamp: function (v, a, b) {{ return Math.max(a, Math.min(b, v)); }},
  toast: function (m) {{ toasts.push(m); }},
  log: function () {{}},
  prefs: {{ get: function (_k, d) {{ return d; }}, set: function () {{}} }},
  arrange: {{ dirty: false }},
  T: {{ playing: false, speed: 1, trim: 0 }},
  S: {{
    ui: {{ trackId: 'a', bottom: 'devices' }},
    session: {{ tempo: 120, sampleRate: 48000, tracks: [{{ id: 'a', name: 'Vox', kind: 'audio', real: true, clips: [], devices: [], sends: [] }}], returns: [], master: {{ id: 'm', name: 'Master', isMaster: true, clips: [], devices: [], sends: [] }}, snapshots: [] }},
    history: [],
    future: [],
  }},
  api: {{
    inApp: true,
    get: function () {{ return Promise.resolve({{ items: [] }}); }},
    post: function (url, body) {{
      posts.push({{ url, body }});
      if (url === '/api/daw/plugins') {{
        const what = {{}};
        availablePlugins.forEach(function (p) {{
          what[p.pluginId] = {{ what: p.name + ' short', from: 'native', description: p.name + ' full description', category: 'Audio Effects', tags: ['hypnomix'] }};
        }});
        return Promise.resolve({{ what, meta: {{}} }});
      }}
      if (url === '/api/daw/plugins/check-new') {{
        return Promise.resolve({{ ok: true, new_plugins: [{{ name: 'HypnoBass', path: '/Library/Audio/Plug-Ins/CLAP/HypnoBass.clap', format: 'clap', mtime: 1 }}], rescan_started: true }});
      }}
      if (url === '/api/daw/sounds/list') {{
        return Promise.resolve({{
          cats: {{ sounds: [], drums: [], clips: [], samples: [], proj: [], user: [], other: [] }},
          places: [{{ id: 'proj', name: 'This Project', kind: 'session' }}],
          packs: [], plugins: [], other_apps: {{ on: false, found: [] }}, folders: {{ user: '/u' }},
        }});
      }}
      return Promise.resolve({{ ok: true }});
    }},
  }},
  mcp: {{
    connected: true,
    endpoint: '/mcp',
    tools: ['plugin_list_available', 'plugin_rescan', 'plugin_scan_status', 'plugin_blocklist'],
    has: function (n) {{ return this.tools.includes(n); }},
    disconnect: function () {{ this.connected = false; }},
    rpc: function (_m, p) {{
      mcpCalls.push(p.name);
      if (p.name === 'plugin_list_available') return Promise.resolve({{ structuredContent: {{ plugins: availablePlugins.slice() }} }});
      return Promise.resolve({{ structuredContent: {{}} }});
    }},
    call: function (name) {{
      mcpCalls.push(name);
      if (name === 'plugin_list_available') return Promise.resolve({{ plugins: availablePlugins.slice() }});
      if (name === 'plugin_blocklist') return Promise.resolve({{ entries: [] }});
      if (name === 'plugin_rescan') {{
        if (scanMode === 'sync') {{
          if (!availablePlugins.some(function (x) {{ return x.name === 'HypnoBass'; }})) {{
            availablePlugins.push({{ pluginId: 'clap:hbass', uniqueId: 'hbass', type: 'clap', typeLabel: 'CLAP', name: 'HypnoBass', isEffect: false, isInstrument: true, creator: 'HypnoMix' }});
          }}
          return Promise.resolve({{ ok: true, scanning: false, total: availablePlugins.length }});
        }}
        pollStep = 0;
        return Promise.resolve({{ started: true, scanning: true, total: availablePlugins.length + 1 }});
      }}
      if (name === 'plugin_scan_status') {{
        if (scanMode === 'async') {{
          pollStep++;
          if (pollStep === 1) return Promise.resolve({{ scanning: true, scanned: 5, total: 10, current: 'HypnoBass' }});
          if (!availablePlugins.some(function (x) {{ return x.name === 'AsyncSynth'; }})) {{
            availablePlugins.push({{ pluginId: 'vst3:as', uniqueId: 'as', type: 'vst3', typeLabel: 'VST3', name: 'AsyncSynth', isEffect: false, isInstrument: true, creator: 'Test' }});
          }}
          return Promise.resolve({{ scanning: false, scanned: 10, total: 10, current: '' }});
        }}
        return Promise.resolve({{ scanning: false, scanned: availablePlugins.length, total: availablePlugins.length, current: '' }});
      }}
      return Promise.resolve({{}});
    }},
  }},
}};

eval(fs.readFileSync({json.dumps(str(DAW_JS / 'mock.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(DAW_JS / 'store.js'))}, 'utf8'));
HX.S.session = {{ tempo: 120, sampleRate: 48000, tracks: [{{ id: 'a', name: 'Vox', kind: 'audio', real: true, clips: [], devices: [], sends: [] }}], returns: [], master: {{ id: 'm', name: 'Master', isMaster: true, clips: [], devices: [], sends: [] }}, snapshots: [] }};
HX.S.ui.trackId = 'a';
HX.S.ui.bottom = 'devices';
eval(fs.readFileSync({json.dumps(str(DAW_JS / 'live.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(DAW_JS / 'browser.js'))}, 'utf8'));

function namesOf(arr) {{
  return (arr || []).map(function (x) {{ return typeof x === 'string' ? x : x.name; }});
}}
function wait(ms) {{ return new Promise(function (r) {{ setTimeout(r, ms); }}); }}

(async function () {{
  const liveIsFn = typeof HX.live === 'function';
  const hasLiveRefresh = typeof (HX.live && HX.live.refreshPlugins) === 'function';
  HX.mountBrowser();
  await HX.live.refreshPlugins();

  const initialInst = namesOf(HX.BROWSER.items.inst);
  const initialAfx = namesOf(HX.BROWSER.items.afx);
  const initialPlug = namesOf(HX.BROWSER.items.plug);
  const initialHx = namesOf(HX.BROWSER.items.hx);
  const refreshedCount1 = events.filter(function (e) {{ return e === 'plugins-refreshed'; }}).length;

  /* 1. Sync rescan refreshes ALL categories including inst (HypnoBass newly discovered) */
  scanMode = 'sync';
  await HX.rescanBrowserPlugins();
  const afterSyncInst = namesOf(HX.BROWSER.items.inst);
  const afterSyncPlug = namesOf(HX.BROWSER.items.plug);
  const refreshedCount2 = events.filter(function (e) {{ return e === 'plugins-refreshed'; }}).length;

  /* 2. Async poll rescan (scanning: true -> false) refreshes ALL categories (AsyncSynth newly discovered) */
  scanMode = 'async';
  await HX.rescanBrowserPlugins();
  await wait(450);
  const afterAsyncInst = namesOf(HX.BROWSER.items.inst);
  const refreshedCount3 = events.filter(function (e) {{ return e === 'plugins-refreshed'; }}).length;

  /* 3. checkNewPlugins on initial engine connect ('live' event) calls POST /api/daw/plugins/check-new */
  scanMode = 'sync';
  const postsBeforeLive = posts.filter(function (p) {{ return p.url === '/api/daw/plugins/check-new'; }}).length;
  HX.emit('live');
  await wait(300);
  const checkNewCallsAfterLive = posts.filter(function (p) {{ return p.url === '/api/daw/plugins/check-new'; }}).length;
  const refreshedCount4 = events.filter(function (e) {{ return e === 'plugins-refreshed'; }}).length;

  /* 4. checkNewPlugins is quiet when HX.api.inApp is false */
  HX.api.inApp = false;
  await HX.checkNewPlugins(true);
  const checkNewCallsOffline = posts.filter(function (p) {{ return p.url === '/api/daw/plugins/check-new'; }}).length;

  console.log(JSON.stringify({{
    liveIsFn,
    hasLiveRefresh,
    initialInst,
    initialAfx,
    initialPlug,
    initialHx,
    afterSyncInst,
    afterSyncPlug,
    afterAsyncInst,
    refreshedCounts: [refreshedCount1, refreshedCount2, refreshedCount3, refreshedCount4],
    postsBeforeLive,
    checkNewCallsAfterLive,
    checkNewCallsOffline,
    toasts,
  }}));
}})().catch(function (e) {{ console.error(e); process.exit(1); }});
"""
        res = _run_node(self, script)
        self.assertTrue(res["liveIsFn"], "HX.live must remain callable as a function from store.js")
        self.assertTrue(res["hasLiveRefresh"], "HX.live.refreshPlugins must be exported")
        for inst_name in ("HypnoMix Simpler", "HypnoMix Sampler"):
            self.assertIn(inst_name, res["initialInst"])
        for fx_name in ("HypnoMaster", "HypnoChannel", "HypnoVocal", "HypnoBalance", "The Hypnotizer", "HypnoJam"):
            self.assertIn(fx_name, res["initialAfx"], f"{fx_name} missing from Audio Effects")
            self.assertIn(fx_name, res["initialHx"], f"{fx_name} missing from HypnoMix Tools")
            self.assertTrue(any(p.startswith(fx_name) for p in res["initialPlug"]), f"{fx_name} missing from Plug-ins")

        self.assertIn("HypnoBass", res["afterSyncInst"], "Sync rescan must refresh Instruments via HX.live.refreshPlugins")
        self.assertTrue(any(p.startswith("HypnoBass") for p in res["afterSyncPlug"]))
        self.assertIn("AsyncSynth", res["afterAsyncInst"], "Async poll rescan transition true->false must refresh all categories")
        c1, c2, c3, c4 = res["refreshedCounts"]
        self.assertGreaterEqual(c1, 1)
        self.assertGreater(c2, c1)
        self.assertGreater(c3, c2)
        self.assertGreater(c4, c3)
        self.assertEqual(res["checkNewCallsAfterLive"], res["postsBeforeLive"] + 1)
        self.assertEqual(res["checkNewCallsOffline"], res["checkNewCallsAfterLive"])
        self.assertEqual(res["toasts"], [])


class HonestyPassUiTests(unittest.TestCase):
    def test_devices_window_hides_fake_meters_and_unbacked_dsp_in_live_engine(self):
        script = _DOM_HARNESS + f"""
const devEl = makeEl('div'); devEl.id = 'devices';
const devSub = makeEl('span'); devSub.id = 'devSub';
document.body.append(devEl, devSub);
const HX = window.HX = {{
  h: makeH,
  $: function (s) {{ return s === '#devices' ? devEl : s === '#devSub' ? devSub : null; }},
  $$: function (s, root) {{ return (root || document.body).querySelectorAll(s); }},
  on: function () {{}},
  emit: function () {{}},
  clamp: function (v, a, b) {{ return Math.max(a, Math.min(b, v)); }},
  fitCanvas: function () {{ return {{ clearRect: function () {{}}, beginPath: function () {{}}, moveTo: function () {{}}, lineTo: function () {{}}, stroke: function () {{}}, fill: function () {{}}, closePath: function () {{}}, fillText: function () {{}}, setLineDash: function () {{}} }}; }},
  css: function () {{ return '#aaa'; }},
  prefs: {{ get: function (_k, d) {{ return d; }}, set: function () {{}} }},
  liveEngine: {{}},
  api: {{ inApp: false }},
  mcp: {{ connected: true, tools: ['plugin_editor_open', 'plugin_editor_close', 'plugin_editor_state'], has: function (n) {{ return this.tools.includes(n); }} }},
  S: {{ ui: {{ trackId: 't1', bottom: 'devices' }}, session: {{ tracks: [], returns: [], master: null }} }},
}};
eval(fs.readFileSync({json.dumps(str(DAW_JS / 'devices.js'))}, 'utf8'));

const tr = {{ id: 't1', name: 'Vox', kind: 'audio', real: true, clips: [], sends: [], devices: [] }};
const dNoMix = {{ id: 'p0', name: 'ACE Compressor', kind: 'comp', on: true, real: true, index: 0, params: [{{ n: 'Threshold', v: -18, min: -60, max: 0, unit: 'dB' }}] }};
const dWithMix = {{ id: 'p1', name: 'ACE Reverb', kind: 'reverb', on: true, real: true, index: 1, params: [{{ n: 'Mix', v: 40, min: 0, max: 100, unit: '%' }}] }};
tr.devices = [dNoMix, dWithMix];
HX.S.session.tracks = [tr];
HX.track = function () {{ return tr; }};

let rafCalls = 0;
window.requestAnimationFrame = function (fn) {{ rafCalls++; return setTimeout(fn, 50); }};
HX.openInAppDeviceWindow(tr, dNoMix, 0);
const ov1 = document.body.querySelector('.dev-win-ov');
const liveNoMix = {{
  hasMeters: !!ov1.querySelector('.dw-io-meters'),
  rafCalls: rafCalls,
  settingGrps: ov1.querySelectorAll('.dw-setting-grp').length,
  chipBtns: ov1.querySelectorAll('.dw-chip-btn').length,
  dspKnobs: ov1.querySelector('.dev-win-dsp').querySelectorAll('.dw-knob-cell').length,
  hintText: (ov1.querySelector('.dw-preview-hint') && ov1.querySelector('.dw-preview-hint').textContent) || '',
  hintBacked: ov1.querySelector('.dw-preview-hint') ? ov1.querySelector('.dw-preview-hint').getAttribute('data-engine-backed') : null,
}};

HX.openInAppDeviceWindow(tr, dWithMix, 1);
const ov2 = document.body.querySelector('.dev-win-ov');
const dspRightKnobs = ov2.querySelector('.dev-win-dsp').querySelectorAll('.dw-knob-cell');
const liveWithMix = {{
  hasMeters: !!ov2.querySelector('.dw-io-meters'),
  rafCalls: rafCalls,
  settingGrps: ov2.querySelectorAll('.dw-setting-grp').length,
  chipBtns: ov2.querySelectorAll('.dw-chip-btn').length,
  dspKnobs: dspRightKnobs.length,
  mixLabel: dspRightKnobs[0] ? dspRightKnobs[0].querySelector('.dw-klbl').textContent : '',
  mixBacked: dspRightKnobs[0] ? dspRightKnobs[0].getAttribute('data-engine-backed') : null,
}};

HX.mcp.connected = false;
HX.openInAppDeviceWindow(tr, dNoMix, 0);
const ov3 = document.body.querySelector('.dev-win-ov');
const demoState = {{
  unbackedCount: ov3.querySelector('.dev-win-dsp').findAll(function (el) {{ return el.getAttribute('data-engine-backed') === 'false'; }}).length,
  hasHint: !!ov3.querySelector('.dw-preview-hint'),
}};
if (HX.closeDeviceWindow) HX.closeDeviceWindow();

console.log(JSON.stringify({{ liveNoMix, liveWithMix, demoState }}));
"""
        res = _run_node(self, script)
        self.assertFalse(res["liveNoMix"]["hasMeters"], "Fake IN/OUT meters must not render in live engine mode")
        self.assertEqual(res["liveNoMix"]["rafCalls"], 0, "Fake meter animation RAF must not run in live engine mode")
        self.assertEqual(res["liveNoMix"]["settingGrps"], 0)
        self.assertEqual(res["liveNoMix"]["chipBtns"], 0)
        self.assertEqual(res["liveNoMix"]["dspKnobs"], 0)
        self.assertEqual(res["liveNoMix"]["hintBacked"], "false")
        self.assertIn("UI preview", res["liveNoMix"]["hintText"])

        self.assertFalse(res["liveWithMix"]["hasMeters"])
        self.assertEqual(res["liveWithMix"]["settingGrps"], 0)
        self.assertEqual(res["liveWithMix"]["chipBtns"], 0)
        self.assertEqual(res["liveWithMix"]["dspKnobs"], 1)
        self.assertEqual(res["liveWithMix"]["mixLabel"], "Dry/Wet")
        self.assertEqual(res["liveWithMix"]["mixBacked"], "true")

        self.assertGreaterEqual(res["demoState"]["unbackedCount"], 4)
        self.assertTrue(res["demoState"]["hasHint"])

    def test_clip_envelopes_badge_non_gain_targets_as_preview_only(self):
        script = _DOM_HARNESS + f"""
const HX = window.HX = {{
  h: makeH,
  S: {{ session: {{ tempo: 120, sampleRate: 48000, tracks: [] }}, history: [], future: [], ui: {{}} }},
  opHandlers: {{}},
  mcp: {{ connected: true, has: function (t) {{ return t === 'region_set_envelope'; }}, call: function () {{ return Promise.resolve({{}}); }} }},
  findClip: function () {{ return {{ track: tr, clip: clip }}; }},
  commit: function (_l, ops) {{ ops.forEach(function (o) {{ HX.opHandlers[o.param].apply(o, o.after); }}); return Promise.resolve(); }},
}};
eval(fs.readFileSync({json.dumps(str(DAW_JS / 'clip_envelopes.js'))}, 'utf8'));

const clip = {{ id: 'c1', name: 'Lead', len: 8, real: true }};
const tr = {{ id: 't1', clips: [clip], devices: [{{ name: 'Filter', params: [{{ n: 'Cutoff', min: 20, max: 20000, v: 1000 }}] }}] }};
const host = makeEl('div');
document.body.append(host);
const sec = HX.clipEnv.mount(host, tr, clip);
const sel = sec.querySelector('.clip-env-target');
const badge = sec.querySelector('.clip-env-badge');
const pills = sec.querySelectorAll('.clip-env-pill').map(function (b) {{
  return {{ id: b.getAttribute('data-env-target'), backed: b.getAttribute('data-engine-backed') }};
}});

const states = {{}};
['gain', 'pan', 'transpose', 'filter', 'modulation', 'dev:0:0'].forEach(function (tg) {{
  sel.value = tg;
  sel.fire('change', {{ target: sel }});
  states[tg] = {{
    secBacked: sec.getAttribute('data-engine-backed'),
    badgeBacked: badge ? badge.getAttribute('data-engine-backed') : null,
    badgeHidden: badge ? !!badge.hidden : null,
    badgeText: badge ? badge.textContent : '',
  }};
}});
console.log(JSON.stringify({{ pills, states }}));
"""
        res = _run_node(self, script)
        pill_map = {p["id"]: p["backed"] for p in res["pills"]}
        self.assertEqual(pill_map["gain"], "true")
        for tg in ("pan", "transpose", "filter", "modulation"):
            self.assertEqual(pill_map[tg], "false", tg)

        self.assertEqual(res["states"]["gain"]["secBacked"], "true")
        self.assertTrue(res["states"]["gain"]["badgeHidden"])
        for tg in ("pan", "transpose", "filter", "modulation", "dev:0:0"):
            st = res["states"][tg]
            self.assertEqual(st["secBacked"], "false", tg)
            self.assertEqual(st["badgeBacked"], "false", tg)
            self.assertFalse(st["badgeHidden"], tg)
            self.assertEqual(st["badgeText"], "Preview only (Gain writes to engine)", tg)

    def test_warp_ui_surfaces_four_engine_modes_and_marks_unbacked_formants_envelope(self):
        script = _DOM_HARNESS + f"""
const CLIPS = {{}};
const HX = window.HX = {{
  h: makeH,
  S: {{ session: {{ tempo: 120 }} }},
  mcp: {{ connected: true, tools: ['region_set_warp', 'region_clear_warp', 'region_set_follow_tempo', 'region_set_warp_mode'] }},
  arrange: {{ dirty: false }},
  beatsToSec: function (b) {{ return b * 0.5; }},
  findClip: function (id) {{ return CLIPS[id] ? {{ clip: CLIPS[id], track: {{ id: 't1' }} }} : null; }},
  commit: function (_label, ops) {{ ops.forEach(function (o) {{ HX.opHandlers[o.param].apply(o, o.after); }}); }},
}};
eval(fs.readFileSync({json.dumps(str(DAW_JS / 'warpctl.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(DAW_JS / 'warp_ui.js'))}, 'utf8'));

const c = CLIPS.c1 = {{ id: 'c1', name: 'Vox', kind: 'audio', real: true, start: 0, len: 8 }};
const rows = HX.warp.inspectorRows({{ id: 't1' }}, c);
const wrap = rows[1];
HX.warp.setWarped(c, true);
HX.warp.setMode(c, 'Complex Pro');

const cproBox = wrap.kids[2];
const formantsIn = cproBox.querySelector('.warp-cpro-formants');
const envelopeIn = cproBox.querySelector('.warp-cpro-envelope');
const modeGroup = wrap.querySelector('.warp-engine-modes');
const modeLabels = modeGroup ? modeGroup.querySelectorAll('.warp-engine-mode-btn').map(function (b) {{ return b.textContent; }}) : [];

console.log(JSON.stringify({{
  engineModesConst: (HX.warp.ENGINE_WARP_MODES || []).map(function (m) {{ return m.label; }}),
  modeLabels,
  modeGroupBacked: modeGroup ? modeGroup.getAttribute('data-engine-backed') : null,
  cproHidden: cproBox.hidden,
  cproBacked: cproBox.getAttribute('data-engine-backed'),
  formantsBacked: formantsIn.getAttribute('data-engine-backed'),
  formantsTitle: formantsIn.getAttribute('title'),
  formantsDisabled: !!formantsIn.disabled,
  envelopeBacked: envelopeIn.getAttribute('data-engine-backed'),
  envelopeTitle: envelopeIn.getAttribute('title'),
  envelopeDisabled: !!envelopeIn.disabled,
}}));
"""
        res = _run_node(self, script)
        self.assertEqual(res["engineModesConst"], ["Crisp", "Mixed", "Smooth", "Re-Pitch"])
        self.assertEqual(res["modeLabels"], ["Crisp", "Mixed", "Smooth", "Re-Pitch"])
        self.assertEqual(res["modeGroupBacked"], "true")
        self.assertFalse(res["cproHidden"])
        self.assertEqual(res["cproBacked"], "false")
        self.assertEqual(res["formantsBacked"], "false")
        self.assertEqual(res["formantsTitle"], "Not supported by current engine warp mode")
        self.assertTrue(res["formantsDisabled"])
        self.assertEqual(res["envelopeBacked"], "false")
        self.assertEqual(res["envelopeTitle"], "Not supported by current engine warp mode")
        self.assertTrue(res["envelopeDisabled"])


class DmgNativePluginsStagingAndSyntaxTests(unittest.TestCase):
    def test_build_dmg_syntax_and_help_mentions_native_plugins_hook(self):
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash not found")
        syn = subprocess.run([bash, "-n", str(BUILD_DMG)], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(syn.returncode, 0, syn.stderr)
        hlp = subprocess.run([bash, str(BUILD_DMG), "--help"], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(hlp.returncode, 0, hlp.stderr)
        self.assertIn("HYPNOMIX_NATIVE_PLUGINS_DIR", hlp.stdout)
        self.assertIn("--bundle-native-plugins", hlp.stdout)

    def test_stage_native_plugins_copies_only_supported_bundles_and_noop_when_unset(self):
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash not found")
        script_text = BUILD_DMG.read_text(encoding="utf-8")
        self.assertIn("stage_native_plugins()", script_text)
        self.assertIn("HYPNOMIX_NATIVE_PLUGINS_DIR", script_text)
        self.assertIn("--bundle-native-plugins", script_text)

        start = script_text.index("stage_native_plugins() {")
        end = script_text.index("\n}\n", start) + 3
        fn_src = script_text[start:end]

        with tempfile.TemporaryDirectory(prefix="hx-dmg-stage-") as td:
            root = Path(td)
            src = root / "native_src"
            (src / "HypnoMaster.clap").mkdir(parents=True)
            (src / "HypnoMaster.clap" / "Contents").mkdir()
            (src / "HypnoBass.vst3").mkdir(parents=True)
            (src / "HypnoVocal.component").mkdir(parents=True)
            mrt = src / "hypnomix-mrt3d"
            mrt.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            (src / "ignore.txt").write_text("do not copy", encoding="utf-8")

            stage_on = root / "stage_on"
            stage_off = root / "stage_off"
            stage_on.mkdir()
            stage_off.mkdir()

            cmd = (
                "set -euo pipefail\n"
                + fn_src
                + f'\nstage_native_plugins "" "{stage_off}"\n'
                + f'stage_native_plugins "{src}" "{stage_on}"\n'
            )
            r = subprocess.run([bash, "-c", cmd], capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

            self.assertFalse((stage_off / "HypnoMix Plugins").exists(), "unset dir must have zero effect")
            plug_dst = stage_on / "HypnoMix Plugins"
            self.assertTrue(plug_dst.is_dir())
            copied = sorted(p.name for p in plug_dst.iterdir())
            self.assertEqual(copied, ["HypnoBass.vst3", "HypnoMaster.clap", "HypnoVocal.component", "hypnomix-mrt3d"])
            self.assertTrue(os.access(plug_dst / "hypnomix-mrt3d", os.X_OK))

    def test_owned_js_files_pass_node_syntax_check(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not found")
        for name in ("live.js", "browser.js", "devices.js", "clip_envelopes.js", "warp_ui.js"):
            r = subprocess.run([node, "--check", str(DAW_JS / name)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
            self.assertEqual(r.returncode, 0, f"{name}: {r.stderr}")


if __name__ == "__main__":
    unittest.main()
