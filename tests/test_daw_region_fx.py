"""Tests for Clip effects (region_fx_*) in the DAW view against the offline mock."""
import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DAW_JS = ROOT / "hypnomix" / "app" / "daw" / "js"


class RegionFxMockTest(unittest.TestCase):
    def test_js_syntax(self):
        for name in ("mock.js", "devices.js", "arrange.js"):
            r = subprocess.run(["node", "--check", str(DAW_JS / name)], capture_output=True, text=True)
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
const eq = ctx.HX.MOCK_PLUGINS[0];
const comp = ctx.HX.MOCK_PLUGINS[1];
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
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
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
        return {{ plugin: {{ name: 'Hypnomix Saturator' }}, parameters: [{{ index: 2, label: 'Output', currentValue: 0, lower: -24, upper: 12, isControl: true, isInput: true, isHidden: false }}] }};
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
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
        data = json.loads(r.stdout.strip())
        by_name = [(c["name"], c["args"]) for c in data["calls"]]
        self.assertIn(("region_fx_add", {"region_id": "r1", "plugin_id": "lv2:urn:hypnomix:saturator"}), by_name)
        self.assertIn(("region_fx_list", {"region_id": "r1"}), by_name)
        self.assertIn(("region_fx_get_description", {"region_id": "r1", "index": 0}), by_name)
        self.assertIn(("region_fx_set_enabled", {"region_id": "r1", "index": 0, "enabled": False}), by_name)
        self.assertIn(("region_fx_set_parameter", {"region_id": "r1", "index": 0, "control": 2, "value": -6}), by_name)
        self.assertIn(("region_fx_remove", {"region_id": "r1", "index": 0}), by_name)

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
