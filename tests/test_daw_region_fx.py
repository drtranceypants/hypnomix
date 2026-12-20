"""Tests for Clip effects (region_fx_*) in the DAW view against the offline mock."""
import json
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
DAW_JS = ROOT / "hypnomix" / "app" / "daw" / "js"


class RegionFxMockTest(unittest.TestCase):
    def test_js_syntax(self):
        for name in ("mock.js", "devices.js", "arrange.js"):
            r = subprocess.run(["node", "--check", str(DAW_JS / name)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
            self.assertEqual(r.returncode, 0, f"{name}: {r.stderr}")

    def test_mock_region_fx_list_add_bypass_param_remove(self):
        script = f"""
const fs = require('fs');
const vm = require('vm');
const ctx = {{ window: {{}}, Float32Array, Math, Object, Array, JSON, Number, String }};
ctx.window = ctx;
ctx.HX = {{
  hash: (s) => {{ let h = 0; for (let i = 0; i < s.length; i++) h = ((h << 5) - h + s.charCodeAt(i)) | 0; return Math.abs(h); }},
  rng: () => () => 0.5,
  findClip: (id) => id === 'c1' ? {{ track: {{ id: 't1', name: 'Lead' }}, clip: ctx._clip }} : null,
  log: () => {{}},
  emit: () => {{}},
}};
ctx._clip = {{ id: 'c1', name: 'Verse 1', fx: [] }};
vm.runInNewContext(fs.readFileSync({json.dumps(str(DAW_JS / "mock.js"))}, 'utf8'), ctx);
const rfx = ctx.HX.mockRegionFx;
const eq = ctx.HX.MOCK_FX_PLUGINS[0];
const comp = ctx.HX.MOCK_FX_PLUGINS[1];
const out = {{}};
out.initial = rfx.list('c1').effects.length;
const fx1 = rfx.add('c1', eq);
const fx2 = rfx.add('c1', comp);
out.afterAdd = rfx.list('c1').effects.map((e) => e.name);
rfx.setEnabled('c1', fx1.id, false);
out.bypassed = rfx.list('c1').effects[0].on;
rfx.setParam('c1', fx1.id, 0, 4.5);
out.paramVal = rfx.list('c1').effects[0].params[0].v;
rfx.remove('c1', fx1.id);
out.afterRemove = rfx.list('c1').effects.map((e) => e.name);
console.log(JSON.stringify(out));
"""
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
        self.assertEqual(r.returncode, 0, f"stderr: {r.stderr}\nstdout: {r.stdout}")
        data = json.loads(r.stdout.strip())
        self.assertEqual(data["initial"], 0)
        self.assertEqual(data["afterAdd"], ["ACE EQ", "ACE Compressor"])
        self.assertFalse(data["bypassed"])
        self.assertAlmostEqual(data["paramVal"], 4.5)
        self.assertEqual(data["afterRemove"], ["ACE Compressor"])

    def test_live_region_fx_adapter_matches_engine_schema(self):
        script = f"""
const fs = require('fs');
const vm = require('vm');
const calls = [];
const ctx = {{ window: {{}}, Float32Array, Math, Object, Array, JSON, Number, String, Promise }};
ctx.window = ctx;
ctx.HX = {{
  hash: () => 1,
  rng: () => () => 0.5,
  findClip: () => null,
  log: () => {{}},
  emit: () => {{}},
  mcp: {{
    connected: true,
    tools: ['region_fx_list', 'region_fx_add', 'region_fx_remove', 'region_fx_set_enabled', 'region_fx_get_description', 'region_fx_set_parameter'],
    async call(name, args) {{
      calls.push({{ name, args }});
      if (name === 'region_fx_list') {{
        return {{ regionId: args.region_id, regionName: 'Demo', fx: [{{ index: 0, name: 'Hypnomix Saturator', plugin_id: 'lv2:urn:hypnomix:saturator', enabled: true }}] }};
      }}
      if (name === 'region_fx_get_description') {{
        return {{ plugin: {{ name: 'Hypnomix Saturator' }}, parameters: [{{ index: 11, controlId: 14, label: 'Range', currentValue: 0, lower: -24, upper: 12, isControl: true, isInput: true, isHidden: false }}] }};
      }}
      return {{ ok: true }};
    }},
  }},
}};
vm.runInNewContext(fs.readFileSync({json.dumps(str(DAW_JS / "mock.js"))}, 'utf8'), ctx);
(async () => {{
  const c = {{ id: 'r1', real: true, fx: [] }};
  await ctx.HX.regionFx.add(null, c, {{ pluginId: 'lv2:urn:hypnomix:saturator', name: 'Hypnomix Saturator' }});
  await ctx.HX.regionFx.setEnabled(null, c, c.fx[0], false);
  await ctx.HX.regionFx.setParam(null, c, c.fx[0], 0, -6);
  await ctx.HX.regionFx.remove(null, c, c.fx[0]);
  console.log(JSON.stringify({{ calls, fxCount: c.fxCount }}));
}})().catch((e) => {{ console.error(e); process.exit(1); }});
"""
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
        self.assertEqual(r.returncode, 0, f"stderr: {r.stderr}\nstdout: {r.stdout}")
        data = json.loads(r.stdout.strip())
        by_name = [(c["name"], c["args"]) for c in data["calls"]]
        self.assertIn(("region_fx_add", {"region_id": "r1", "plugin_id": "lv2:urn:hypnomix:saturator"}), by_name)
        self.assertIn(("region_fx_list", {"region_id": "r1"}), by_name)
        self.assertIn(("region_fx_get_description", {"region_id": "r1", "index": 0}), by_name)
        self.assertIn(("region_fx_set_enabled", {"region_id": "r1", "index": 0, "enabled": False}), by_name)
        self.assertIn(("region_fx_set_parameter", {"region_id": "r1", "index": 0, "control": 14, "value": -6}), by_name)
        self.assertIn(("region_fx_remove", {"region_id": "r1", "index": 0}), by_name)

    def test_engine_tools_shape_includes_region_fx(self):
        shape = json.loads((ROOT / "tests" / "data" / "engine_tools_shape.json").read_text(encoding="utf-8"))
        by_name = {t["name"]: t for t in shape["tools"]}
        expected = {
            "region_fx_list": ["region_id"],
            "region_fx_add": ["region_id", "plugin_id"],
            "region_fx_remove": ["region_id", "index"],
            "region_fx_set_enabled": ["region_id", "index", "enabled"],
            "region_fx_get_description": ["region_id", "index"],
            "region_fx_set_parameter": ["region_id", "index", "control", "value"],
        }
        for name, req in expected.items():
            self.assertIn(name, by_name, f"missing {name} in engine_tools_shape.json")
            self.assertEqual(by_name[name]["required"], req)

    def test_render_clip_ui_undo_redo_and_focus(self):
        script = f"""
const fs = require('fs');
const vm = require('vm');

class El {{
  constructor(tag, cls) {{
    this.tagName = tag.toUpperCase();
    this.className = cls || '';
    this.children = [];
    this.attrs = {{}};
    this.dataset = {{}};
    this.style = {{ setProperty() {{}} }};
    this.listeners = {{}};
    this.textContent = '';
    this.value = '';
    this.classList = {{
      toggle: (c, on) => {{
        const set = new Set(this.className.split(/\\s+/).filter(Boolean));
        if (on === undefined) on = !set.has(c);
        if (on) set.add(c); else set.delete(c);
        this.className = [...set].join(' ');
      }},
      add: (c) => this.classList.toggle(c, true),
      remove: (c) => this.classList.toggle(c, false),
      contains: (c) => this.className.split(/\\s+/).includes(c),
    }};
  }}
  append(...kids) {{
    for (const k of kids) {{
      if (k == null || k === false) continue;
      if (Array.isArray(k)) {{ this.append(...k); continue; }}   /* h() takes lists of children too, as the real one does */
      if (typeof k === 'string' || typeof k === 'number') this.textContent += String(k);
      else {{ k.parentNode = this; this.children.push(k); }}
    }}
  }}
  set innerHTML(v) {{ this.children = []; this.textContent = ''; }}
  get innerHTML() {{ return ''; }}
  remove() {{
    if (this.parentNode) {{
      const i = this.parentNode.children.indexOf(this);
      if (i >= 0) this.parentNode.children.splice(i, 1);
    }}
  }}
  contains(node) {{
    if (node === this) return true;
    return this.children.some((c) => c.contains && c.contains(node));
  }}
  getBoundingClientRect() {{ return {{ left: 10, top: 100, right: 100, bottom: 120, width: 90, height: 20 }}; }}
  addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }}
  focus() {{ doc.activeElement = this; }}
  click() {{ if (this.onclick) this.onclick({{ stopPropagation() {{}}, target: this }}); (this.listeners.click || []).forEach((fn) => fn({{ stopPropagation() {{}}, target: this }})); }}
  matches(sel) {{
    return sel.split(/\\s+/).every((part) => {{
      if (part.startsWith('.')) return this.classList.contains(part.slice(1));
      if (part.startsWith('#')) return this.id === part.slice(1);
      return this.tagName.toLowerCase() === part.toLowerCase();
    }});
  }}
  querySelectorAll(sel) {{
    const parts = sel.trim().split(/\\s+/);
    const out = [];
    const walk = (node, idx) => {{
      for (const c of node.children) {{
        const matched = c.matches(parts[idx]);
        if (matched && idx === parts.length - 1) out.push(c);
        walk(c, matched ? Math.min(idx + 1, parts.length - 1) : idx);
      }}
    }};
    walk(this, 0);
    return out;
  }}
  querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }}
}}

const body = new El('body');
const devRoot = new El('div'); devRoot.id = 'devices';
body.append(devRoot);
const doc = {{
  body,
  activeElement: body,
  addEventListener() {{}},
  querySelector: (s) => (s === '#devices' ? devRoot : body.querySelector(s)),
  querySelectorAll: (s) => body.querySelectorAll(s),
}};

const listeners = {{}};
const ctx = {{
  window: null, document: doc, localStorage: {{ getItem: () => null, setItem() {{}} }},
  innerWidth: 1200, innerHeight: 800,
  Float32Array, Math, Object, Array, JSON, Number, String, Promise, Set, Map, Date,
  setTimeout, clearTimeout, requestAnimationFrame: () => {{}}, addEventListener() {{}}, removeEventListener() {{}},
  performance: {{ now: () => 0 }},
}};
ctx.window = ctx;
ctx.HX = {{
  $: (s, r) => (r || doc).querySelector(s),
  $$: (s, r) => (r || doc).querySelectorAll(s),
  h(spec, attrs, ...kids) {{
    const tag = (spec.match(/^[a-z0-9-]+/i) || ['div'])[0];
    const idm = spec.match(/#([a-z0-9_-]+)/i);
    const cls = (spec.match(/\\.[a-z0-9_-]+/gi) || []).map((c) => c.slice(1)).join(' ');
    const el = new El(tag, cls);
    if (idm) el.id = idm[1];
    if (attrs) {{
      for (const [k, v] of Object.entries(attrs)) {{
        if (k === 'onclick') el.onclick = v;
        else if (k === 'oninput') el.oninput = v;
        else if (k === 'onchange') el.onchange = v;
        else if (k === 'value') el.value = String(v);
        else if (k.startsWith('data-')) el.dataset[k.slice(5)] = String(v);
        else el.attrs[k] = v;
      }}
    }}
    el.append(...kids);
    return el;
  }},
  on(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
  emit(ev, d) {{ (listeners[ev] || []).forEach((fn) => fn(d)); }},
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  prefs: {{ get: (k, d) => d, set() {{}} }},
  hash: (s) => {{ let h = 0; for (let i = 0; i < s.length; i++) h = ((h << 5) - h + s.charCodeAt(i)) | 0; return Math.abs(h); }},
  rng: () => () => 0.5,
  fmtDb: (v) => v.toFixed(1),
  bbtStr: () => '1.1.1',
  beatsToSec: (b) => b * 0.5,
  dbToGain: () => 1,
  bindDrag() {{}},
  dragY() {{}},
  toast() {{}},
  arrange: {{ dirty: false }},
  mcp: {{ connected: false, tools: [], has(n) {{ return this.tools.includes(n); }} }},
  liveEngine: {{ plugins: [], ref() {{}}, send() {{}}, afterChange() {{}}, touch() {{}} }},
}};

for (const f of ['store.js', 'mock.js', 'regions.js', 'devices.js']) {{
  vm.runInNewContext(fs.readFileSync({json.dumps(str(DAW_JS))} + '/' + f, 'utf8'), ctx);
}}

(async () => {{
  const S = ctx.HX.S;
  S.session = ctx.HX.makeMockSession();
  S.ui.trackId = S.session.tracks[0].id;
  S.ui.clipId = S.session.tracks[0].clips[0].id;
  S.ui.bottom = 'clip';
  ctx.HX.mountDevices();

  const out = {{}};
  out.offlineShown = !!devRoot.querySelector('.clip-fx');

  // Connected without region_fx_list -> hidden
  ctx.HX.mcp.connected = true;
  ctx.HX.mcp.tools = ['region_get_info'];
  ctx.HX.renderDevices();
  out.hiddenWithoutTools = !devRoot.querySelector('.clip-fx');

  // Back to offline mock
  ctx.HX.mcp.connected = false;
  ctx.HX.mcp.tools = [];

  // A MIDI clip has no clip effects (the engine runs them on audio regions only)
  const midiT = S.session.tracks.find((t) => t.kind === 'midi' && t.clips.length);
  S.ui.trackId = midiT.id; S.ui.clipId = midiT.clips[0].id;
  ctx.HX.renderDevices();
  out.hiddenOnMidi = !devRoot.querySelector('.clip-fx');
  S.ui.trackId = S.session.tracks[0].id; S.ui.clipId = S.session.tracks[0].clips[0].id;
  ctx.HX.renderDevices();

  // Add effect via UI (+ Add effect -> picker -> first item)
  devRoot.querySelector('.clip-fx-add').click();
  const pickItem = doc.body.querySelector('.pick-item');
  pickItem.click();
  await new Promise((r) => setTimeout(r, 10));
  const clip = ctx.HX.findClip(S.ui.clipId).clip;
  out.afterAddCount = clip.fx.length;
  out.afterAddBadge = clip.fxCount;
  out.initialParam = clip.fx[0].params[0].v;
  out.historyAfterAdd = S.history.length;
  out.focusReturned = doc.activeElement !== doc.body;

  // Bypass via UI
  devRoot.querySelector('.clip-fx-list .dev-on').click();
  await new Promise((r) => setTimeout(r, 10));
  out.afterBypassOn = clip.fx[0].on;

  // Param change via UI
  const range = devRoot.querySelector('.clip-fx-list input');
  range.onchange({{ target: {{ value: '6.5' }} }});
  await new Promise((r) => setTimeout(r, 10));
  out.afterParam = clip.fx[0].params[0].v;

  // Undo param -> undo bypass -> undo add
  await ctx.HX.undo();
  out.afterUndoParam = clip.fx[0].params[0].v;
  await ctx.HX.undo();
  out.afterUndoBypass = clip.fx[0].on;
  await ctx.HX.undo();
  out.afterUndoAddCount = clip.fx.length;
  out.afterUndoAddBadge = clip.fxCount;

  // Redo add
  await ctx.HX.redo();
  out.afterRedoAddCount = clip.fx.length;

  // Remove via UI, then undo remove
  devRoot.querySelector('.clip-fx-list .dev-x').click();
  await new Promise((r) => setTimeout(r, 10));
  out.afterRemoveCount = clip.fx.length;
  await ctx.HX.undo();
  out.afterUndoRemoveCount = clip.fx.length;

  console.log(JSON.stringify(out));
}})().catch((e) => {{ console.error(e); process.exit(1); }});
"""
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
        self.assertEqual(r.returncode, 0, f"stderr: {r.stderr}\nstdout: {r.stdout}")
        data = json.loads(r.stdout.strip())
        self.assertTrue(data["offlineShown"])
        self.assertTrue(data["hiddenWithoutTools"])
        self.assertTrue(data["hiddenOnMidi"])
        self.assertEqual(data["afterAddCount"], 1)
        self.assertEqual(data["afterAddBadge"], 1)
        self.assertEqual(data["historyAfterAdd"], 1)
        self.assertTrue(data["focusReturned"])
        self.assertFalse(data["afterBypassOn"])
        self.assertAlmostEqual(data["afterParam"], 6.5)
        self.assertAlmostEqual(data["afterUndoParam"], data["initialParam"])
        self.assertTrue(data["afterUndoBypass"])
        self.assertEqual(data["afterUndoAddCount"], 0)
        self.assertEqual(data["afterUndoAddBadge"], 0)
        self.assertEqual(data["afterRedoAddCount"], 1)
        self.assertEqual(data["afterRemoveCount"], 0)
        self.assertEqual(data["afterUndoRemoveCount"], 1)

    def test_clip_view_and_arrange_badge_wiring(self):
        dev_src = (DAW_JS / "devices.js").read_text(encoding="utf-8")
        arr_src = (DAW_JS / "arrange.js").read_text(encoding="utf-8")
        reg_src = (DAW_JS / "regions.js").read_text(encoding="utf-8")
        self.assertIn("Effects on this clip only", dev_src)
        self.assertIn("Use for one phrase or one take; the rest of the track is untouched.", dev_src)
        self.assertIn("+ Add effect", dev_src)
        self.assertIn("'FX ' + fxN", arr_src)
        self.assertIn("info.fx_count", reg_src)


if __name__ == "__main__":
    unittest.main()
