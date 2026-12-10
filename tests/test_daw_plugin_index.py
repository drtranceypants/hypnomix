"""Effect on/off and effect-parameter edits send the engine's plug-in index, not the page's list position.

The engine's plugin_list_json skips hidden processors while keeping the real loop counter as `index`, so a device at
position 1 in `t.devices` can have engine `index: 2`. HX.describeOp resolves the engine index via opPluginIndex (using
`op.pluginIndex` when set, else `HX.track(op.trackId).devices[pos].index` when numeric, else the list position for
mock-only devices), and each op builder carries `pluginIndex` for real devices."""
import unittest
from pathlib import Path

from tests.test_daw_keys import TRACKS, run_js

JS = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw" / "js"


def read(name):
    return (JS / name).read_text(encoding="utf-8")


class EnginePluginIndexInDescribeOp(unittest.TestCase):
    def _describe_src(self):
        mcp = read("mcp.js")
        start = mcp.index("  function opPluginIndex(")
        end = mcp.index("  mcp.runReversibleBatch =", start) if "  mcp.runReversibleBatch =" in mcp[start:] else mcp.rindex("})();")
        return mcp[start:end]

    def test_describe_op_uses_engine_plugin_index(self):
        r = run_js(self, TRACKS + self._describe_src() + r"""
HX.track('a').devices = [{ index: 0 }, { index: 2 }];
HX.track('b').devices = [{ name: 'MockEQ' }, { name: 'MockComp' }];
var out = {
  devOn: HX.describeOp({ trackId: 'a', param: 'devOn', key: 1, after: false }),
  devParam: HX.describeOp({ trackId: 'a', param: 'devParam', key: [1, 0], after: 0.5 }),
  devParamRealIdx: HX.describeOp({ trackId: 'a', param: 'devParam', key: [1, 0], realIndex: 4, after: 0.5 }),
  explicitOn: HX.describeOp({ trackId: 'a', param: 'devOn', key: 0, pluginIndex: 5, after: true }),
  explicitZero: HX.describeOp({ trackId: 'a', param: 'devOn', key: 1, pluginIndex: 0, after: true }),
  explicitParam: HX.describeOp({ trackId: 'a', param: 'devParam', key: [0, 2], pluginIndex: 6, after: 1.0 }),
  mockOn: HX.describeOp({ trackId: 'b', param: 'devOn', key: 1, after: false }),
  mockParam: HX.describeOp({ trackId: 'b', param: 'devParam', key: [1, 3], after: 0.25 }),
};
print(JSON.stringify(out));
""", ["store.js"])
        self.assertEqual(r["devOn"], {"tool": "plugin_set_enabled", "args": {"id": "a", "pluginIndex": 2, "enabled": False}})
        self.assertEqual(r["devParam"], {"tool": "plugin_set_parameter_by_index_value", "args": {"id": "a", "pluginIndex": 2, "parameterIndex": 0, "value": 0.5}})
        self.assertEqual(r["devParamRealIdx"], {"tool": "plugin_set_parameter_by_index_value", "args": {"id": "a", "pluginIndex": 2, "parameterIndex": 4, "value": 0.5}})
        self.assertEqual(r["explicitOn"]["args"]["pluginIndex"], 5)
        self.assertEqual(r["explicitZero"]["args"]["pluginIndex"], 0)
        self.assertEqual(r["explicitParam"]["args"]["pluginIndex"], 6)
        self.assertEqual(r["mockOn"]["args"]["pluginIndex"], 1)
        self.assertEqual(r["mockParam"]["args"]["pluginIndex"], 1)

    def test_all_five_op_builders_carry_plugin_index(self):
        devices = read("devices.js")
        dev_start = devices.index("function device(t, d, di)")
        dev_fn = devices[dev_start:devices.index("const del = h('button.dev-x'", dev_start)]
        self.assertIn("param: 'devOn'", dev_fn)
        self.assertIn("pluginIndex: d.index", dev_fn)

        ctrl_start = devices.index("function control(t, d, di, p, pi, el, name)")
        ctrl_fn = devices[ctrl_start:devices.index("if (p.toggle)", ctrl_start)]
        self.assertIn("param: 'devParam'", ctrl_fn)
        self.assertIn("pluginIndex: d.index", ctrl_fn)

        live = read("live.js")
        apply_fn = live[live.index("L.applyValues = function"):live.index("L.browserActivate = function")]
        self.assertIn("param: 'devParam'", apply_fn)
        self.assertIn("pluginIndex: d.index", apply_fn)

        assistant = read("assistant.js")
        dev_op_fn = assistant[assistant.index("function devOp("):assistant.index("const clipOp =")]
        self.assertIn("param: 'devParam'", dev_op_fn)
        self.assertIn("pluginIndex: t.devices[di].index", dev_op_fn)

        review = read("review.js")
        fix_ops_fn = review[review.index("function fixOps("):review.index("HX.fixOps = fixOps")]
        self.assertIn("param: 'devParam'", fix_ops_fn)
        self.assertIn("pluginIndex: t.devices[di].index", fix_ops_fn)


if __name__ == "__main__":
    unittest.main()
