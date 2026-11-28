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

    def test_clip_view_and_arrange_badge_wiring(self):
        dev_src = (DAW_JS / "devices.js").read_text(encoding="utf-8")
        arr_src = (DAW_JS / "arrange.js").read_text(encoding="utf-8")
        self.assertIn("Effects on this clip only", dev_src)
        self.assertIn("Use for one phrase or one take; the rest of the track is untouched.", dev_src)
        self.assertIn("+ Add effect", dev_src)
        self.assertIn("'FX ' + c.fx.length", arr_src)


if __name__ == "__main__":
    unittest.main()
