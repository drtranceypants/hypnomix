"""Arrangement Locators / Cue Markers (js/locators.js, HX.locators):
Set / Prev / Next toolbar controls, ruler flags with click-to-jump and right-click rename/delete,
single reversible undo steps via HX.commit, and markers_* MCP wiring (mock in Demo mode)."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

DAW = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"

STANDINS = r"""
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
var HX = window.HX = {
  S: { session: { tempo: 120, sampleRate: 48000, locators: [] }, history: [], future: [] },
  mcp: { connected: false, tools: [], calls: [], call: function (tool, args) {
    HX.mcp.calls.push({ tool: tool, args: args });
    if (tool === 'markers_add') return Promise.resolve({ locationId: 42 });
    return Promise.resolve({ ok: true });
  } },
  arrange: { dirty: false },
  logs: [],
  commits: [],
  located: [],
  _pos: 0,
  pos: function () { return HX._pos; },
  locate: function (b) { HX._pos = b; HX.located.push(b); },
  beatsToSec: function (b) { return (b * 60) / HX.S.session.tempo; },
  log: function (src, msg) { HX.logs.push({ src: src, msg: msg }); },
  emit: function () {},
  commit: function (label, ops) {
    HX.commits.push({ label: label, ops: ops });
    ops.forEach(function (o) { HX.opHandlers[o.param].apply(o, o.after); });
    return Promise.all(ops.map(function (o) { return HX.opHandlers[o.param].send(o, o.after); }));
  },
  undoLast: function () {
    var entry = HX.commits.pop();
    if (!entry) return Promise.resolve();
    entry.ops.forEach(function (o) { HX.opHandlers[o.param].apply(o, o.before); });
    return Promise.all(entry.ops.map(function (o) { return HX.opHandlers[o.param].send(o, o.before); }));
  },
};
"""


def run_js(case, body):
    from tests import _jscheck
    cmd = _jscheck.need_runner(case)
    src = STANDINS + (DAW / "js" / "locators.js").read_text(encoding="utf-8") + "\n" + body
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class Wiring(unittest.TestCase):
    def test_index_loads_locators_before_arrange(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        i_loc = html.find('src="js/locators.js"')
        i_arr = html.find('src="js/arrange.js"')
        self.assertGreater(i_loc, 0)
        self.assertGreater(i_arr, i_loc)

    def test_arrange_has_toolbar_controls_and_ruler_hooks(self):
        arr = (DAW / "js" / "arrange.js").read_text(encoding="utf-8")
        for token in ("#locPrevBtn", "#locSetBtn", "#locNextBtn", "HX.locators.draw", "HX.locators.hitAt", "HX.locators.openMenu"):
            self.assertIn(token, arr)


class LocatorsBehavior(unittest.TestCase):
    def test_add_rename_remove_and_undo_in_demo_mode(self):
        r = run_js(self, r"""
HX.locators.add(16, 'Chorus');
HX.locators.add(0, 'Intro');
HX.locators.add(8);
var afterAdd = HX.locators.list().map(function (l) { return { beat: l.beat, name: l.name }; });
var chorusId = HX.locators.list()[2].id;
HX.locators.rename(chorusId, 'Big Chorus');
var afterRename = HX.locators.list().map(function (l) { return l.name; });
HX.undoLast();
var afterUndoRename = HX.locators.list().map(function (l) { return l.name; });
HX.locators.remove(chorusId);
var afterRemove = HX.locators.list().map(function (l) { return l.name; });
HX.undoLast();
var afterUndoRemove = HX.locators.list().map(function (l) { return l.name; });
print(JSON.stringify({
  afterAdd: afterAdd,
  afterRename: afterRename,
  afterUndoRename: afterUndoRename,
  afterRemove: afterRemove,
  afterUndoRemove: afterUndoRemove,
  mcpCalls: HX.mcp.calls.length,
  mockLogs: HX.logs.length,
  dirty: HX.arrange.dirty,
}));
""")
        self.assertEqual(r["afterAdd"], [
            {"beat": 0, "name": "Intro"},
            {"beat": 8, "name": "Locator 3"},
            {"beat": 16, "name": "Chorus"},
        ])
        self.assertEqual(r["afterRename"], ["Intro", "Locator 3", "Big Chorus"])
        self.assertEqual(r["afterUndoRename"], ["Intro", "Locator 3", "Chorus"])
        self.assertEqual(r["afterRemove"], ["Intro", "Locator 3"])
        self.assertEqual(r["afterUndoRemove"], ["Intro", "Locator 3", "Chorus"])
        self.assertEqual(r["mcpCalls"], 0)
        self.assertGreaterEqual(r["mockLogs"], 5)
        self.assertTrue(r["dirty"])

    def test_jump_prev_next_and_to(self):
        r = run_js(self, r"""
HX.locators.add(4, 'A');
HX.locators.add(12, 'B');
HX.locators.add(24, 'C');
HX._pos = 10;
var n1 = HX.locators.jumpNext();
var n2 = HX.locators.jumpNext();
var n3 = HX.locators.jumpNext();
var p1 = HX.locators.jumpPrev();
var p2 = HX.locators.jumpPrev();
var p3 = HX.locators.jumpPrev();
var j = HX.locators.jumpTo(HX.locators.list()[2].id);
print(JSON.stringify({
  n1: n1 && n1.name, n2: n2 && n2.name, n3: n3,
  p1: p1 && p1.name, p2: p2 && p2.name, p3: p3,
  j: j && j.name,
  located: HX.located,
}));
""")
        self.assertEqual(r["n1"], "B")
        self.assertEqual(r["n2"], "C")
        self.assertIsNone(r["n3"])
        self.assertEqual(r["p1"], "B")
        self.assertEqual(r["p2"], "A")
        self.assertIsNone(r["p3"])
        self.assertEqual(r["j"], "C")
        self.assertEqual(r["located"], [12, 24, 12, 4, 24])

    def test_engine_mcp_tools_called_when_connected(self):
        r = run_js(self, r"""
HX.mcp.connected = true;
HX.mcp.tools = ['markers_add', 'markers_rename_by_location_id', 'markers_delete_by_location_id'];
HX.locators.add(8, 'Verse').then(function () {
  var id = HX.locators.list()[0].id;
  return HX.locators.rename(id, 'Verse 1').then(function () {
    return HX.locators.remove(id);
  });
}).then(function () {
  print(JSON.stringify({ calls: HX.mcp.calls }));
});
""")
        tools = [c["tool"] for c in r["calls"]]
        self.assertEqual(tools, ["markers_add", "markers_rename_by_location_id", "markers_delete_by_location_id"])
        self.assertEqual(r["calls"][0]["args"]["name"], "Verse")
        self.assertEqual(r["calls"][0]["args"]["bar"], 3)
        self.assertEqual(r["calls"][0]["args"]["beat"], 1)
        self.assertEqual(r["calls"][1]["args"], {"locationId": 42, "newName": "Verse 1"})
        self.assertEqual(r["calls"][2]["args"], {"locationId": 42})

    def test_hit_at_detects_flag_in_ruler_band(self):
        r = run_js(self, r"""
HX.locators.add(10, 'Drop');
var X = function (b) { return b * 10; };
var hit = HX.locators.hitAt(105, 16, X, 12, 16);
var missBand = HX.locators.hitAt(105, 4, X, 12, 16);
var missX = HX.locators.hitAt(250, 16, X, 12, 16);
print(JSON.stringify({ hit: hit && hit.name, missBand: missBand, missX: missX }));
""")
        self.assertEqual(r["hit"], "Drop")
        self.assertIsNone(r["missBand"])
        self.assertIsNone(r["missX"])


if __name__ == "__main__":
    unittest.main()
