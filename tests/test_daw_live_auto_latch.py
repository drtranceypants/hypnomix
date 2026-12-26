"""Tests for Ableton Live 12 parity: Global Automation Mode (A) and Momentary Key Latching (A, S, Tab)."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)
REPO = ROOT.parents[2]
JS_DIR = ROOT / "js"


def _run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    proc = subprocess.run(
        [node],
        input=script,
        capture_output=True,
        text=True, encoding="utf-8",
        check=False, timeout=_timeouts.scaled(120),
    )
    if proc.returncode != 0:
        raise AssertionError(f"node failed ({proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    return json.loads(proc.stdout.strip().splitlines()[-1])


class TestDawLiveAutoLatch(unittest.TestCase):
    def test_dom_shortcuts_and_docs_present(self):
        index_html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('id="btnAutoMode"', index_html)

        arrange_js = (JS_DIR / "arrange.js").read_text(encoding="utf-8")
        self.assertIn("#autoModeBtn", arrange_js)
        self.assertIn("'aria-pressed': 'false'", arrange_js)

        automation_js = (JS_DIR / "automation.js").read_text(encoding="utf-8")
        self.assertIn("#autoModeBtn", automation_js)

        shortcuts_js = (JS_DIR / "shortcuts.js").read_text(encoding="utf-8")
        self.assertIn("binds: ['A']", shortcuts_js)
        self.assertIn("hold A to peek", shortcuts_js)
        self.assertIn("hold S to peek", shortcuts_js)
        self.assertIn("action: 'switchView'", shortcuts_js)

        wiki_html = (REPO / "hypnomix/app/wiki/articles/18-daw.html").read_text(encoding="utf-8")
        self.assertIn("global Automation Mode", wiki_html)
        self.assertIn("500 ms", wiki_html)

        app_md = (REPO / "docs/APP.md").read_text(encoding="utf-8")
        self.assertIn("global Automation Mode", app_md)
        self.assertIn("500 ms", app_md)

    def test_automation_mode_and_momentary_latch_behavior(self):
        automation_src = (JS_DIR / "automation.js").read_text(encoding="utf-8")
        app_src = (JS_DIR / "app.js").read_text(encoding="utf-8")

        # Extract the momentary latch + keydown handler section from app.js by running automation.js
        # and verifying both HX.auto.setMode/toggleMode and the exact app.js keydown/keyup latch behavior.
        script = f"""
const fs = require('fs');
const vm = require('vm');

function makeEl(id, tag='BUTTON') {{
  const attrs = {{}};
  const classes = new Set();
  return {{
    id, tagName: tag, hidden: false, style: {{}},
    classList: {{
      toggle(c, force) {{ if (force === undefined) {{ classes.has(c) ? classes.delete(c) : classes.add(c); }} else if (force) classes.add(c); else classes.delete(c); }},
      add(c) {{ classes.add(c); }},
      remove(c) {{ classes.delete(c); }},
      contains(c) {{ return classes.has(c); }},
    }},
    setAttribute(k, v) {{ attrs[k] = String(v); }},
    getAttribute(k) {{ return attrs[k]; }},
    toggleAttribute(k, force) {{ if (force) attrs[k] = ''; else delete attrs[k]; }},
    addEventListener() {{}},
    closest() {{ return null; }},
  }};
}}

const els = {{
  '#btnAutoMode': makeEl('btnAutoMode'),
  '#autoModeBtn': makeEl('autoModeBtn'),
}};
const listeners = {{}};
const winListeners = {{}};
const tracks = [
  {{ id: 't1', name: 'Lead Vocal', role: 'vocal', isMaster: false, solo: false, mute: false, autoShown: [] }},
  {{ id: 't2', name: 'Bass', role: 'bass', isMaster: false, solo: false, mute: false, autoShown: [] }},
  {{ id: 'm', name: 'Master', role: 'master', isMaster: true, solo: false, mute: false, autoShown: [] }},
];
let nowMs = 1000;
let modal = false;
let activeEl = null;
const edits = [];

const HX = {{
  tabTogglesView: () => true,
  S: {{
    ui: {{ view: 'arrange', trackId: 't1', zoom: 10, scrollX: 0 }},
    session: {{ name: 'Test', tempo: 120, lengthBeats: 64, tracks }},
  }},
  mcp: {{ connected: false, tools: [] }},
  api: {{ inApp: false }},
  arrange: {{ dirty: false }},
  $: (sel) => els[sel] || null,
  h: () => makeEl('x'),
  on: () => {{}},
  emit: () => {{}},
  log: () => {{}},
  toast: () => {{}},
  clamp: (v, lo, hi) => Math.max(lo, Math.min(hi, v)),
  dbToPos: (d) => (d + 60) / 66,
  posToDb: (p) => p * 66 - 60,
  fmtDb: (d) => String(d),
  fmtPan: (p) => String(p),
  allTracks: () => tracks,
  track: (id) => tracks.find((t) => t.id === id) || null,
  modalOpen: () => modal,
  noEngineScreen: () => false,
  renderArrangeHeaders: () => {{}},
  setView: (v) => {{ HX.S.ui.view = v; }},
  toggleSessionArrange: () => {{ HX.S.ui.view = HX.S.ui.view === 'session' ? 'arrange' : 'session'; }},
  soloTrack: (t) => HX.edit({{ trackId: t.id, param: 'solo' }}, !t.solo, 'Solo'),
  edit: (target, val, label) => {{
    const t = HX.track(target.trackId);
    if (t) t[target.param] = val;
    edits.push({{ trackId: target.trackId, param: target.param, val, label }});
  }},
  _now: () => nowMs,
}};

const sandbox = {{
  window: {{ HX, addEventListener: (ev, fn) => {{ (winListeners[ev] = winListeners[ev] || []).push(fn); }} }},
  document: {{
    body: {{}},
    get activeElement() {{ return activeEl; }},
    addEventListener: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
  }},
  localStorage: {{ getItem: () => null, setItem: () => {{}} }},
  HX,
  Math, Date, Set, Map, Array, Object, String, Number, Boolean, Promise, JSON, parseInt, parseFloat, isNaN,
}};
sandbox.globalThis = sandbox;
sandbox.window.HX = HX;

// Load automation.js
vm.runInNewContext({json.dumps(automation_src)}, sandbox, {{ filename: 'automation.js' }});

// Verify app.js contains the latch & A mode implementation and run the extracted latch + keydown block
const appSrc = {json.dumps(app_src)};
const startIdx = appSrc.indexOf('/* Momentary key latching');
const endIdx = appSrc.indexOf("HX.on('engine'");
if (startIdx < 0 || endIdx < 0) throw new Error('Could not locate latch/keydown block in app.js');
const keyBlock = appSrc.slice(startIdx, endIdx);

const runnerSrc = `
  const S = HX.S;
  const app = {{ classList: {{ toggle() {{}}, remove() {{}} }} }};
  const typing = () => {{ const a = document.activeElement; return !!(a && (/INPUT|TEXTAREA|SELECT/.test(a.tagName) || a.isContentEditable)); }};
  const keyboardControl = () => false;
  const pop = null;
  const trapTab = () => {{}};
  const closePop = () => {{}};
  HX.pos = () => 0;
  ` + keyBlock;

vm.runInNewContext(runnerSrc, sandbox, {{ filename: 'app_keys_slice.js' }});

function fire(evType, props) {{
  const e = Object.assign({{
    key: '', code: '', metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, repeat: false,
    preventDefault() {{ this.defaultPrevented = true; }},
  }}, props);
  (listeners[evType] || []).forEach((fn) => fn(e));
  return e;
}}

// 1. Tap A (< 500 ms) in Arrangement -> enables Automation Mode and keeps it
fire('keydown', {{ key: 'a' }});
const afterADown = {{
  mode: HX.auto.mode,
  t1Shown: tracks[0].autoShown.slice(),
  t2Shown: tracks[1].autoShown.slice(),
  masterShown: tracks[2].autoShown.slice(),
  btnOn: els['#btnAutoMode'].classList.contains('on'),
  btnPressed: els['#btnAutoMode'].getAttribute('aria-pressed'),
  arrBtnOn: els['#autoModeBtn'].classList.contains('on'),
}};
nowMs += 150;
fire('keyup', {{ key: 'a' }});
const afterATapUp = {{ mode: HX.auto.mode, t1Shown: tracks[0].autoShown.slice() }};

// 2. Tap A again -> disables Automation Mode
nowMs += 100;
fire('keydown', {{ key: 'a' }});
nowMs += 100;
fire('keyup', {{ key: 'a' }});
const afterASecondTap = {{
  mode: HX.auto.mode,
  t1Shown: tracks[0].autoShown.slice(),
  t2Shown: tracks[1].autoShown.slice(),
  btnOn: els['#btnAutoMode'].classList.contains('on'),
  btnPressed: els['#btnAutoMode'].getAttribute('aria-pressed'),
}};

// 3. Hold A (>= 500 ms) with repeats -> toggles ON on down, ignores repeat, reverts to OFF on release
nowMs += 100;
fire('keydown', {{ key: 'a' }});
nowMs += 200;
fire('keydown', {{ key: 'a', repeat: true }});
const duringAHold = HX.auto.mode;
nowMs += 350; // total 550 ms
fire('keyup', {{ key: 'a' }});
const afterAHoldUp = {{ mode: HX.auto.mode, t1Shown: tracks[0].autoShown.slice() }};

// 4. Ignored while typing, in modals, or outside Arrangement
activeEl = {{ tagName: 'INPUT' }};
fire('keydown', {{ key: 'a' }});
const whileTyping = HX.auto.mode;
activeEl = null;
modal = true;
fire('keydown', {{ key: 'a' }});
const whileModal = HX.auto.mode;
modal = false;
HX.S.ui.view = 'review';
fire('keydown', {{ key: 'a' }});
const inReview = HX.auto.mode;
HX.S.ui.view = 'arrange';

// 5. Momentary latch S (solo): tap keeps, hold >= 500 ms reverts
fire('keydown', {{ key: 's' }});
nowMs += 120;
fire('keyup', {{ key: 's' }});
const sAfterTap = tracks[0].solo;
nowMs += 100;
fire('keydown', {{ key: 's' }});
nowMs += 200;
fire('keydown', {{ key: 's', repeat: true }});
const sDuringHold = tracks[0].solo;
nowMs += 350; // 550 ms
fire('keyup', {{ key: 's' }});
const sAfterHold = tracks[0].solo;

// 6. Momentary latch Tab (Arrange/Session): tap keeps, hold >= 500 ms reverts
HX.S.ui.view = 'arrange';
fire('keydown', {{ key: 'Tab' }});
nowMs += 120;
fire('keyup', {{ key: 'Tab' }});
const tabAfterTap = HX.S.ui.view;
nowMs += 100;
fire('keydown', {{ key: 'Tab' }});
nowMs += 200;
fire('keydown', {{ key: 'Tab', repeat: true }});
const tabDuringHold = HX.S.ui.view;
nowMs += 350; // 550 ms
fire('keyup', {{ key: 'Tab' }});
const tabAfterHold = HX.S.ui.view;

console.log(JSON.stringify({{
  afterADown, afterATapUp, afterASecondTap,
  duringAHold, afterAHoldUp,
  whileTyping, whileModal, inReview,
  sAfterTap, sDuringHold, sAfterHold,
  tabAfterTap, tabDuringHold, tabAfterHold,
}}));
"""
        res = _run_node(script)
        self.assertTrue(res["afterADown"]["mode"])
        self.assertEqual(res["afterADown"]["t1Shown"], ["gain"])
        self.assertEqual(res["afterADown"]["t2Shown"], ["gain"])
        self.assertEqual(res["afterADown"]["masterShown"], [])
        self.assertTrue(res["afterADown"]["btnOn"])
        self.assertEqual(res["afterADown"]["btnPressed"], "true")
        self.assertTrue(res["afterADown"]["arrBtnOn"])

        self.assertTrue(res["afterATapUp"]["mode"])
        self.assertFalse(res["afterASecondTap"]["mode"])
        self.assertEqual(res["afterASecondTap"]["t1Shown"], [])
        self.assertEqual(res["afterASecondTap"]["t2Shown"], [])
        self.assertFalse(res["afterASecondTap"]["btnOn"])
        self.assertEqual(res["afterASecondTap"]["btnPressed"], "false")

        self.assertTrue(res["duringAHold"])
        self.assertFalse(res["afterAHoldUp"]["mode"])
        self.assertEqual(res["afterAHoldUp"]["t1Shown"], [])

        self.assertFalse(res["whileTyping"])
        self.assertFalse(res["whileModal"])
        self.assertFalse(res["inReview"])

        self.assertTrue(res["sAfterTap"])
        self.assertFalse(res["sDuringHold"])
        self.assertTrue(res["sAfterHold"])

        self.assertEqual(res["tabAfterTap"], "session")
        self.assertEqual(res["tabDuringHold"], "arrange")
        self.assertEqual(res["tabAfterHold"], "session")


if __name__ == "__main__":
    unittest.main()
