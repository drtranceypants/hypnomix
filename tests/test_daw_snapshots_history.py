"""Save As, snapshots, and undo history in the HypnoMix Studio DAW view (hypnomix/app/daw/).

Runs both static checks and a Node.js behavioral harness against the real page scripts
(util.js, mock.js, mcp.js, store.js, snapshots.js, history.js) with the mock engine."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def run_node(js_body):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    p = subprocess.run([node, "-e", js_body], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(15))
    if p.returncode != 0:
        raise AssertionError(f"node exited {p.returncode}:\nSTDOUT:\n{p.stdout}\nSTDERR:\n{p.stderr}")
    return json.loads(p.stdout.strip().splitlines()[-1])


HARNESS = r"""
const fs = require('fs');
const path = require('path');
const ROOT = %s;

function makeEl(tag) {
  const listeners = {};
  const attrs = {};
  const classes = new Set();
  const el = {
    tagName: String(tag || 'div').toUpperCase(),
    nodeType: 1,
    children: [],
    style: { setProperty(k, v) { this[k] = v; } },
    dataset: {},
    tabIndex: 0,
    hidden: false,
    disabled: false,
    _text: '',
    get textContent() { return this._text; },
    set textContent(v) { this._text = String(v); },
    get innerHTML() { return this._html || ''; },
    set innerHTML(v) { this._html = String(v); if (v === '') this.children = []; },
    classList: {
      add(c) { classes.add(c); },
      remove(c) { classes.delete(c); },
      toggle(c, on) { if (on === undefined) on = !classes.has(c); on ? classes.add(c) : classes.delete(c); },
      contains(c) { return classes.has(c); },
    },
    setAttribute(k, v) { attrs[k] = String(v); if (k === 'tabindex') this.tabIndex = Number(v); },
    getAttribute(k) { return attrs[k]; },
    append(...kids) { for (const k of kids) { if (k && typeof k === 'object') { k.parentElement = this; this.children.push(k); } else if (k != null) { this._text += String(k); } } },
    addEventListener(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
    dispatch(ev, e) { (listeners[ev] || []).forEach((fn) => fn(e)); },
    focus() { global.document.activeElement = this; },
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const c of (n.children || [])) {
          if (sel === 'button' && c.tagName === 'BUTTON') out.push(c);
          walk(c);
        }
      };
      walk(this);
      return out;
    },
  };
  return el;
}

const byId = { toast: makeEl('div') };
global.window = global;
global.location = { protocol: 'http:', port: '8080', href: 'http://127.0.0.1:8080/daw/' };
global.performance = { now: () => Date.now() };
global.document = {
  activeElement: null,
  body: makeEl('body'),
  documentElement: makeEl('html'),
  createElement: makeEl,
  createTextNode: (t) => String(t),
  querySelector: (s) => (s.startsWith('#') ? byId[s.slice(1)] || makeEl('div') : null),
  querySelectorAll: () => [],
  addEventListener: () => {},
  removeEventListener: () => {},
};
global.HX_TOKEN = 'test-token';
global.HX_VERSION = '0.0.1';

for (const f of ['util.js', 'mock.js', 'mcp.js', 'store.js', 'snapshots.js', 'history.js']) {
  eval(fs.readFileSync(path.join(ROOT, 'js', f), 'utf8'));
}
""" % json.dumps(str(ROOT))


class StaticChecks(unittest.TestCase):
    def test_markup_and_scripts_wired(self):
        html = read("index.html")
        self.assertIn('id="btnSaveAs"', html)
        self.assertIn('src="js/snapshots.js"', html)
        self.assertIn('src="js/history.js"', html)

    def test_no_double_slash_comments_in_new_scripts(self):
        for rel in ("js/snapshots.js", "js/history.js"):
            text = read(rel)
            for i, line in enumerate(text.splitlines(), 1):
                self.assertNotIn("//", line, f"{rel}:{i} contains // comment")


class MockEngineBehavior(unittest.TestCase):
    def test_save_as_passes_snapshot_name_through(self):
        res = run_node(HARNESS + r"""
(async () => {
  HX.loadMock();
  const calls = [];
  HX.mcp.connected = true;
  HX.mcp.call = async (name, args) => {
    calls.push({ name, args });
    return HX.mockCall(name, args);
  };
  const r = await HX.mcp.save('Demo v2');
  const list = await HX.refreshSnapshots();
  console.log(JSON.stringify({ calls, r, names: list.map((s) => s.name) }));
})();
""")
        self.assertEqual(res["calls"][0], {
            "name": "session_save",
            "args": {"snapshotName": "Demo v2", "switchToSnapshot": False},
        })
        self.assertIn("Demo v2", res["names"])

    def test_snapshot_list_and_new_snapshot(self):
        res = run_node(HARNESS + r"""
(async () => {
  HX.loadMock();
  const calls = [];
  HX.mcp.connected = true;
  HX.mcp.call = async (name, args) => {
    calls.push({ name, args });
    return HX.mockCall(name, args);
  };
  const before = await HX.refreshSnapshots();
  const beforeCount = before.length;
  const curBefore = before.filter((s) => s.current).map((s) => s.name);
  const ok = await HX.newSnapshot();
  const after = HX.S.session.snapshots.map((s) => s.name);
  console.log(JSON.stringify({ calls, curBefore, ok, beforeCount, afterCount: after.length }));
})();
""")
        self.assertTrue(res["ok"])
        self.assertEqual(res["curBefore"], ["Practice Song"])
        self.assertEqual(res["afterCount"], res["beforeCount"] + 1)
        tool_names = [c["name"] for c in res["calls"]]
        self.assertIn("session_list_snapshots", tool_names)
        self.assertIn("session_quick_snapshot", tool_names)

    def test_switch_snapshot_with_unsaved_asks_first(self):
        res = run_node(HARNESS + r"""
(async () => {
  HX.loadMock();
  HX.mcp.connected = true;
  HX.dirty = true;
  const asked = [];
  const posted = [];
  HX.guardedPost = async (url, body, what) => {
    asked.push({ url, body, what });
    /* simulate user cancelling when unsaved */
    return null;
  };
  const target = HX.S.session.snapshots[1];
  const cancelled = await HX.switchSnapshot(target);

  /* now simulate user confirming (save or discard) and engine opening */
  HX.guardedPost = async (url, body, what) => {
    posted.push({ url, body, what });
    return { connected: true, state: 'running' };
  };
  let reconnected = false;
  HX.connectEngine = async () => { reconnected = true; };
  const switched = await HX.switchSnapshot(target);
  console.log(JSON.stringify({ asked, cancelled, posted, switched, reconnected }));
})();
""")
        self.assertFalse(res["cancelled"])
        self.assertEqual(len(res["asked"]), 1)
        self.assertEqual(res["asked"][0]["url"], "/api/daw/open")
        self.assertIn("rough 3", res["asked"][0]["body"]["path"])
        self.assertTrue(res["switched"])
        self.assertTrue(res["reconnected"])
        self.assertEqual(res["posted"][0]["url"], "/api/daw/open")

    def test_history_jump_undo_redo_and_stops_on_failure(self):
        res = run_node(HARNESS + r"""
(async () => {
  HX.loadMock();
  HX.mcp.connected = true;
  const undoCalls = [];
  let failOnCall = -1;
  HX.engineUndoOp = () => true;
  HX.engineUndo = async (entry, dir) => {
    undoCalls.push({ dir, label: entry.label });
    if (failOnCall === undoCalls.length) return false;
    return true;
  };
  HX.S.history = [
    { label: 'Step 1', ops: [{ trackId: 't1', param: 'regionMove', before: 0, after: 4 }] },
    { label: 'Step 2', ops: [{ trackId: 't1', param: 'regionMove', before: 4, after: 8 }] },
    { label: 'Step 3', ops: [{ trackId: 't1', param: 'regionMove', before: 8, after: 12 }] },
  ];
  HX.S.future = [];

  const items0 = HX.historyItems();
  /* newest at top: Step 3 (current), Step 2 (undo 1), Step 1 (undo 2), Initial state (undo 3) */
  const order0 = items0.map((it) => [it.label, it.kind, it.steps]);

  /* jump back 2 steps to Step 1 */
  const rUndo = await HX.jumpHistory(items0[2]);
  const histAfterUndo = HX.S.history.map((e) => e.label);
  const futAfterUndo = HX.S.future.map((e) => e.label);

  /* jump forward 2 steps to Step 3 (future[0] is Step 3) */
  const items1 = HX.historyItems();
  const rRedo = await HX.jumpHistory(items1[0]);
  const histAfterRedo = HX.S.history.map((e) => e.label);

  /* now fail on the 2nd undo of a 3-step jump back to Initial state */
  undoCalls.length = 0;
  failOnCall = 2;
  const items2 = HX.historyItems();
  const rFail = await HX.jumpHistory(items2[items2.length - 1]);
  console.log(JSON.stringify({
    order0, rUndo, histAfterUndo, futAfterUndo, rRedo, histAfterRedo,
    rFail, failUndoCalls: undoCalls.length, histAfterFail: HX.S.history.map((e) => e.label),
  }));
})();
""")
        self.assertEqual(res["order0"], [
            ["Step 3", "current", 0],
            ["Step 2", "past", 1],
            ["Step 1", "past", 2],
            ["Initial state", "past", 3],
        ])
        self.assertEqual(res["rUndo"], {"ok": True, "done": 2, "total": 2})
        self.assertEqual(res["histAfterUndo"], ["Step 1"])
        self.assertEqual(res["futAfterUndo"], ["Step 3", "Step 2"])
        self.assertEqual(res["rRedo"], {"ok": True, "done": 2, "total": 2})
        self.assertEqual(res["histAfterRedo"], ["Step 1", "Step 2", "Step 3"])
        self.assertFalse(res["rFail"]["ok"])
        self.assertEqual(res["rFail"]["done"], 1)
        self.assertEqual(res["rFail"]["total"], 3)
        self.assertEqual(res["failUndoCalls"], 2)
        self.assertEqual(res["histAfterFail"], ["Step 1", "Step 2"])

    def test_history_keyboard_navigation_and_enter_jump(self):
        res = run_node(HARNESS + r"""
(async () => {
  HX.loadMock();
  HX.S.history = [
    { label: 'Mute Lead', ops: [{ trackId: 't1', param: 'mute', before: false, after: true }] },
    { label: 'Solo Drums', ops: [{ trackId: 't4', param: 'solo', before: false, after: true }] },
  ];
  HX.S.future = [];
  const box = makeEl('div');
  HX.renderHistory(box);
  const list = box.children[0];
  const rows = list.children;
  /* focus starts on current (index 0: Solo Drums), ArrowDown moves to index 1 (Mute Lead), Enter jumps */
  rows[0].focus();
  let stopped = false, prevented = false;
  list.dispatch('keydown', { key: 'ArrowDown', preventDefault: () => { prevented = true; }, stopPropagation: () => { stopped = true; } });
  const focusedAfterDown = rows.indexOf(document.activeElement);
  const tabAfterDown = rows.map((r) => r.tabIndex);
  let jumped = null;
  HX.jumpHistory = async (it) => { jumped = { label: it.label, steps: it.steps, dir: it.dir }; };
  list.dispatch('keydown', { key: 'Enter', preventDefault: () => {}, stopPropagation: () => {} });
  console.log(JSON.stringify({ prevented, stopped, focusedAfterDown, tabAfterDown, jumped }));
})();
""")
        self.assertTrue(res["prevented"])
        self.assertTrue(res["stopped"])
        self.assertEqual(res["focusedAfterDown"], 1)
        self.assertEqual(res["tabAfterDown"], [-1, 0, -1])
        self.assertEqual(res["jumped"], {"label": "Mute Lead", "steps": 1, "dir": "undo"})

    def test_history_double_click_jumps_once(self):
        """a second click while a jump is on its way is ignored: never twice as far"""
        res = run_node(HARNESS + r"""
(async () => {
  HX.loadMock();
  HX.mcp.connected = true;
  let calls = 0;
  HX.engineUndoOp = () => true;
  HX.engineUndo = async () => { calls++; await new Promise((r) => setTimeout(r, 5)); return true; };
  HX.S.history = [1, 2, 3, 4].map((n) => ({ label: 'Step ' + n, ops: [{ trackId: 't1', param: 'regionMove', before: n - 1, after: n }] }));
  HX.S.future = [];
  const items = HX.historyItems();
  const a = HX.jumpHistory(items[2]);
  const b = HX.jumpHistory(items[2]);
  const ra = await a, rb = await b;
  /* the stale item from the old list: still counted from where its step is now */
  const stale = await HX.jumpHistory(items[2]);
  console.log(JSON.stringify({ calls, ra, rb, stale, hist: HX.S.history.map((e) => e.label) }));
})();
""")
        self.assertEqual(res["calls"], 2)
        self.assertEqual(res["ra"], {"ok": True, "done": 2, "total": 2})
        self.assertEqual(res["rb"]["error"], "busy")
        self.assertEqual(res["stale"], {"ok": True, "done": 0, "total": 0})
        self.assertEqual(res["hist"], ["Step 1", "Step 2"])

    def test_save_as_refusals_and_replace_question(self):
        """app.js's HX.saveAsSession, lifted out with its two neighbours stood in: refusals send nothing, another
        snapshot's name asks before it is written over"""
        src = read("js/app.js")
        a = src.index("  HX.saveAsSession = async function")
        b = src.index("  HX.on('live', syncSave);", a)
        fn = src[a:b]
        res = run_node(HARNESS + "let saving = false; const syncSave = () => {}; const h = HX.h, S = HX.S;\n" + fn + r"""
(async () => {
  HX.loadMock();
  const calls = [], dialogs = [];
  HX.mcp.connected = true;
  HX.mcp.call = async (name, args) => { calls.push({ name, args }); return HX.mockCall(name, args); };
  let answer = null;
  HX.dialog = async (o) => { dialogs.push(o.title); return answer; };
  const out = {};
  out.slash = await HX.saveAsSession('a/b');
  out.colon = await HX.saveAsSession('a:b');
  out.own = await HX.saveAsSession('Practice Song');
  out.otherCancel = await HX.saveAsSession('Practice Song — rough 3');
  answer = 'replace';
  out.otherReplace = await HX.saveAsSession('Practice Song — rough 3');
  out.fresh = await HX.saveAsSession('Demo v2');
  console.log(JSON.stringify({ out, dialogs, saves: calls.filter((c) => c.name === 'session_save').map((c) => c.args) }));
})();
""")
        self.assertEqual(res["out"], {"slash": False, "colon": False, "own": False, "otherCancel": False, "otherReplace": True, "fresh": True})
        self.assertEqual(res["dialogs"], ["Replace snapshot?", "Replace snapshot?"])
        self.assertEqual(res["saves"], [
            {"snapshotName": "Practice Song — rough 3", "switchToSnapshot": False},
            {"snapshotName": "Demo v2", "switchToSnapshot": False},
        ])

if __name__ == "__main__":
    unittest.main()
