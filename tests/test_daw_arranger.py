"""Tests for HypnoMix Studio Arranger: toolbar button, slide-out panel, POST /api/daw/arranger,
Demo mock scan, audition loop-play, one-undo Send to Session (HX.commit), and Assistant tool."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw as DW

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
        timeout=20,
    )
    if proc.returncode != 0:
        raise AssertionError(f"node exited {proc.returncode}:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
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
    value: '',
    tabIndex: 0,
    isContentEditable: false,
    dataset: {},
    style: {
      setProperty(k, v) { this[k] = v; },
      removeProperty(k) { delete this[k]; },
    },
    attrs: {},
    children: [],
    parentNode: null,
    _listeners: {},
    classList: {
      _set: new Set(),
      add(...cs) { cs.forEach((c) => this._set.add(c)); },
      remove(...cs) { cs.forEach((c) => this._set.delete(c)); },
      toggle(c, f) { const on = f === undefined ? !this._set.has(c) : !!f; if (on) this._set.add(c); else this._set.delete(c); return on; },
      contains(c) { return this._set.has(c); },
    },
    setAttribute(k, v) {
      this.attrs[k] = String(v);
      if (k === 'id') this.id = String(v);
      if (k.startsWith('data-')) {
        const dk = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        this.dataset[dk] = String(v);
      }
    },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    append(...nodes) {
      for (const n of nodes) {
        if (n == null || n === false) continue;
        const c = (n && n.nodeType) ? n : { nodeType: 3, textContent: String(n), parentNode: this };
        c.parentNode = this;
        this.children.push(c);
      }
    },
    prepend(...nodes) {
      for (const n of nodes.reverse()) {
        if (n == null || n === false) continue;
        const c = (n && n.nodeType) ? n : { nodeType: 3, textContent: String(n), parentNode: this };
        c.parentNode = this;
        this.children.unshift(c);
      }
    },
    insertBefore(n, ref) {
      if (!n) return n;
      n.parentNode = this;
      const i = ref ? this.children.indexOf(ref) : -1;
      if (i >= 0) this.children.splice(i, 0, n);
      else this.children.push(n);
      return n;
    },
    remove() {
      if (this.parentNode && this.parentNode.children) {
        const i = this.parentNode.children.indexOf(this);
        if (i >= 0) this.parentNode.children.splice(i, 1);
      }
      this.parentNode = null;
    },
    contains(t) {
      if (t === this) return true;
      for (const c of this.children) if (c && c.contains && c.contains(t)) return true;
      return false;
    },
    addEventListener(ev, fn) { (this._listeners[ev] = this._listeners[ev] || []).push(fn); },
    dispatch(ev, e) {
      e = Object.assign({ type: ev, target: this, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() {} }, e || {});
      for (const fn of (this._listeners[ev] || []).slice()) fn(e);
      if (ev === 'click' && typeof this.onclick === 'function') this.onclick(e);
      if (ev === 'change' && typeof this.onchange === 'function') this.onchange(e);
      return e;
    },
    click() { return this.dispatch('click'); },
    focus() { document.activeElement = this; },
    blur() {},
    select() {},
    getBoundingClientRect() { return { left: 0, top: 0, bottom: 700, right: 340, width: parseFloat(this.style.width) || 340, height: 700 }; },
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
    querySelectorAll(sel) {
      const out = [];
      const matchOne = (c) => {
        if (sel.startsWith('#')) return c.id === sel.slice(1);
        if (sel.startsWith('.')) return c.classList && c.classList.contains(sel.slice(1));
        if (sel === 'button') return c.tagName === 'BUTTON';
        if (sel === 'input') return c.tagName === 'INPUT';
        return c.tagName === sel.toUpperCase();
      };
      const walk = (n) => {
        for (const c of (n.children || [])) {
          if (c.nodeType === 1) {
            if (matchOne(c)) out.push(c);
            walk(c);
          }
        }
      };
      walk(this);
      return out;
    },
  };
  Object.defineProperty(el, 'textContent', {
    get() { return el.children.map((c) => c.textContent || '').join(''); },
    set(v) { el.children = v ? [{ nodeType: 3, textContent: String(v), parentNode: el }] : []; },
  });
  Object.defineProperty(el, 'innerHTML', {
    get() { return el._html || ''; },
    set(v) { el._html = String(v || ''); el.children = []; },
  });
  return el;
}

const body = makeEl('body');
const appEl = makeEl('div'); appEl.id = 'app';
const toolsEl = makeEl('div'); toolsEl.classList.add('arr-tools');
const dummyTool = makeEl('button'); dummyTool.id = 'followBtn';
toolsEl.append(dummyTool);
const assistantEl = makeEl('section'); assistantEl.id = 'assistant';
appEl.append(toolsEl, assistantEl);
body.append(appEl);

const docListeners = {};
const winListeners = {};
global.document = {
  body,
  activeElement: body,
  documentElement: { dataset: { theme: 'dark' } },
  createElement: (tag) => makeEl(tag),
  createElementNS: (_, tag) => makeEl(tag),
  createTextNode: (t) => ({ nodeType: 3, textContent: String(t) }),
  querySelector: (sel) => body.querySelector(sel),
  querySelectorAll: (sel) => body.querySelectorAll(sel),
  addEventListener(ev, fn) { (docListeners[ev] = docListeners[ev] || []).push(fn); },
};
global.window = global;
global.location = { protocol: 'file:', port: '', hostname: '', href: 'file:///daw/' };
global.innerWidth = 1280;
global.innerHeight = 800;
global.localStorage = { _d: {}, getItem(k) { return this._d[k] ?? null; }, setItem(k, v) { this._d[k] = String(v); } };
global.matchMedia = () => ({ matches: false });
global.requestAnimationFrame = () => 1;
global.cancelAnimationFrame = () => {};
global.addEventListener = (ev, fn) => { (winListeners[ev] = winListeners[ev] || []).push(fn); };
global.removeEventListener = () => {};
global.setTimeout = (fn) => { return 1; };
global.clearTimeout = () => {};
global.setInterval = () => 1;
global.clearInterval = () => {};

function load(name) {
  const src = fs.readFileSync(path.join(JS_DIR, name), 'utf8');
  vm.runInThisContext(src, { filename: name });
}

load('util.js');
load('timemap.js');
load('mock.js');
load('mcp.js');
load('store.js');

const toasts = [];
const transportCalls = [];
let activeView = 'arrange';
HX.toast = (msg) => toasts.push(msg);
HX.info = () => {};
HX.arrange = { dirty: false };
HX.T = { playing: false };
HX.pos = () => 0;
HX.setView = (v) => { activeView = v; HX.S.ui.view = v; };
HX.setLoopRange = (s, e, en) => transportCalls.push({ fn: 'setLoopRange', s, e, en });
HX.locate = (b) => transportCalls.push({ fn: 'locate', b });
HX.play = (b) => { HX.T.playing = true; transportCalls.push({ fn: 'play', b }); };
HX.stop = () => { HX.T.playing = false; transportCalls.push({ fn: 'stop' }); };

load('arranger.js');
load('assistant.js');

HX.loadMock();
"""


class ArrangerBackendTests(unittest.TestCase):
    def test_post_arranger_defaults_and_schema(self):
        code, res = DW.handle_post("/api/daw/arranger", {"demo": True})
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])
        self.assertEqual(res["source"], "studio-stub")
        self.assertEqual(res["bars"], [2, 4, 8])
        self.assertEqual(res["per_track"], 6)
        self.assertEqual(res["rows"], 8)
        self.assertGreaterEqual(len(res["tracks"]), 1)
        self.assertGreaterEqual(len(res["parts"]), 2)
        self.assertGreaterEqual(len(res["scenes"]), 1)
        for tr in res["tracks"]:
            self.assertEqual(len(tr["picks"]), 6)
            for p in tr["picks"]:
                self.assertIn("part", p)
                self.assertIn("startBeat", p)
                self.assertIn("lenBeats", p)
                self.assertIn("tune_score", p)
                self.assertIn("timing_score", p)
                self.assertNotIn("bpm", p["name"].lower())
        for sc in res["scenes"]:
            self.assertNotIn("bpm", sc["name"].lower())
            self.assertIn("·", sc["name"])

    def test_post_arranger_custom_params_and_tracks(self):
        code, res = DW.handle_post("/api/daw/arranger", {
            "demo": True,
            "tracks": [
                {"id": "t1", "name": "Bass", "kind": "audio", "takes": 3, "clips": [{"id": "c1", "start": 0, "len": 128}]},
                {"id": "t2", "name": "Synth", "kind": "midi", "takes": 2, "clips": [{"id": "c2", "start": 0, "len": 128}]},
            ],
            "bars": [4, 8],
            "per_track": 4,
            "rows": 10,
            "tempo": 124,
            "bpb": 4,
        })
        self.assertEqual(code, 200)
        self.assertEqual(res["tempo"], 124.0)
        self.assertEqual(res["bars"], [4, 8])
        self.assertEqual(res["per_track"], 4)
        self.assertEqual(res["rows"], 10)
        self.assertEqual([t["name"] for t in res["tracks"]], ["Bass", "Synth"])
        self.assertEqual(len(res["tracks"][0]["picks"]), 4)
        self.assertTrue(all(p["bars"] in (4, 8) for p in res["tracks"][0]["picks"]))

    def test_post_arranger_validation(self):
        self.assertEqual(DW.handle_post("/api/daw/arranger", "bad")[0], 400)
        self.assertEqual(DW.handle_post("/api/daw/arranger", {"bars": []})[0], 400)
        self.assertEqual(DW.handle_post("/api/daw/arranger", {"bars": [3]})[0], 400)
        self.assertEqual(DW.handle_post("/api/daw/arranger", {"per_track": 0})[0], 400)
        self.assertEqual(DW.handle_post("/api/daw/arranger", {"rows": 99})[0], 400)
        self.assertEqual(DW.handle_post("/api/daw/arranger", {"tempo": 10})[0], 400)
        self.assertEqual(DW.handle_post("/api/daw/arranger", {"set_path": "/nonexistent/song.als"})[0], 404)

    def test_post_arranger_uses_loopset_json_when_available_and_falls_back_when_absent(self):
        fake_loopset = {
            "tempo": 128.0,
            "bpb": 4,
            "tracks": [{
                "id": "10",
                "name": "Bass",
                "takes": 2,
                "picks": [{
                    "rank": 1,
                    "part": "Chorus",
                    "abs_bar": 17,
                    "bars": 4,
                    "take": 1,
                    "score": 0.94,
                    "seam": 0.96,
                    "tune_score": 0.93,
                    "timing_score": 0.92,
                    "name": "Chorus 1 · 4b",
                    "file": "/tmp/bass_chorus.wav",
                }],
            }],
        }
        with tempfile.TemporaryDirectory() as td:
            als = Path(td) / "takes.als"
            als.write_bytes(b"stub")
            with mock.patch.object(DW, "_run_loopset_json", return_value=fake_loopset) as m_run:
                code, res = DW.handle_post("/api/daw/arranger", {"set_path": str(als), "bars": [2, 4, 8], "rows": 8})
            self.assertEqual(code, 200)
            self.assertEqual(res["source"], "loopset")
            self.assertEqual(res["tempo"], 128.0)
            self.assertEqual(res["tracks"][0]["picks"][0]["startBeat"], 64.0)
            self.assertEqual(res["tracks"][0]["picks"][0]["part"], "Chorus")
            self.assertEqual(res["scenes"][0]["name"], "Chorus 1 · 4b")
            m_run.assert_called_once()

            with mock.patch.object(DW, "_run_loopset_json", return_value=None):
                code2, res2 = DW.handle_post("/api/daw/arranger", {"set_path": str(als)})
            self.assertEqual(code2, 200)
            self.assertEqual(res2["source"], "studio-stub")
            self.assertTrue(any("--json" in w for w in res2["warnings"]))


class ArrangerFrontendTests(unittest.TestCase):
    def test_toolbar_button_panel_controls_audition_and_one_undo_send(self):
        script = _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
(async () => {
  // 1. Button mounted at right end of .arr-tools
  const btn = document.querySelector('#arrangerBtn');
  const lastTool = toolsEl.children[toolsEl.children.length - 1];

  // 2. Default long-take track detection (add a short track to prove it is skipped by default)
  HX.S.session.tracks.push({ id: 't_short', name: 'FX Riser', kind: 'audio', clips: [{ id: 'cs1', name: 'Riser', start: 0, len: 4 }] });
  HX.arranger.open();
  const panel = document.querySelector('#arrangerPanel');
  const defaultSelected = [...HX.arranger.state.selectedTrackIds];

  // 3. Add row (+ Row button)
  const rowsBefore = HX.arranger.state.rows;
  document.querySelector('#arrgAddRow').click();
  const rowsAfter = HX.arranger.state.rows;

  // 4. Scan in Demo mode (mock results grouped by song part)
  const scanRes = await HX.arranger.scan({ forceMock: true });
  const parts = scanRes.parts;
  const firstPick = scanRes.tracks[0].picks[0];

  // 5. Audition loop-plays window and restores prior loop on stop
  const prevLoop = Object.assign({}, HX.S.session.loop);
  HX.arranger.toggleAudition(firstPick);
  const loopWhileAud = Object.assign({}, HX.S.session.loop);
  const playingWhileAud = HX.T.playing;
  HX.arranger.stopAudition(true);
  const loopAfterStop = Object.assign({}, HX.S.session.loop);

  // 6. Send to Session fills rows in ONE undo step via HX.commit
  const scenesBefore = HX.S.scenes.map((s) => s.name);
  const histBefore = HX.S.history.length;
  const sent = await HX.arranger.sendToSession({ switchView: true });
  const histAfterSend = HX.S.history.length;
  const scenesAfterSend = HX.S.scenes.map((s) => s.name);
  const viewAfterSend = activeView;

  // 7. Undo restores exact prior scenes in one step; Redo puts them back
  await HX.undo();
  const scenesAfterUndo = HX.S.scenes.map((s) => s.name);
  await HX.redo();
  const scenesAfterRedo = HX.S.scenes.map((s) => s.name);

  console.log(JSON.stringify({
    btnText: btn && btn.textContent,
    isLastTool: btn === lastTool,
    panelOpen: !panel.hidden,
    panelMin: HX.arranger.PANEL_MIN,
    panelMax: HX.arranger.PANEL_MAX,
    shortSkipped: !defaultSelected.includes('t_short'),
    longIncluded: defaultSelected.length >= 4,
    rowsBefore,
    rowsAfter,
    parts,
    loopStartMatch: loopWhileAud.start === firstPick.startBeat && loopWhileAud.end === firstPick.startBeat + firstPick.lenBeats && loopWhileAud.on === true,
    playingWhileAud,
    loopRestored: loopAfterStop.start === prevLoop.start && loopAfterStop.end === prevLoop.end && loopAfterStop.on === prevLoop.on,
    sentOk: sent.ok,
    sentRows: sent.rows,
    histDelta: histAfterSend - histBefore,
    viewAfterSend,
    scenesChanged: JSON.stringify(scenesAfterSend) !== JSON.stringify(scenesBefore),
    undoExact: JSON.stringify(scenesAfterUndo) === JSON.stringify(scenesBefore),
    redoExact: JSON.stringify(scenesAfterRedo) === JSON.stringify(scenesAfterSend),
  }));
})();
"""
        out = _run_node(script)
        self.assertEqual(out["btnText"], "Arranger")
        self.assertTrue(out["isLastTool"])
        self.assertTrue(out["panelOpen"])
        self.assertEqual(out["panelMin"], 260)
        self.assertEqual(out["panelMax"], 520)
        self.assertTrue(out["shortSkipped"])
        self.assertTrue(out["longIncluded"])
        self.assertEqual(out["rowsBefore"], 8)
        self.assertEqual(out["rowsAfter"], 9)
        self.assertIn("Chorus", out["parts"])
        self.assertIn("Verse", out["parts"])
        self.assertTrue(out["loopStartMatch"])
        self.assertTrue(out["playingWhileAud"])
        self.assertTrue(out["loopRestored"])
        self.assertTrue(out["sentOk"])
        self.assertEqual(out["sentRows"], 9)
        self.assertEqual(out["histDelta"], 1)
        self.assertEqual(out["viewAfterSend"], "session")
        self.assertTrue(out["scenesChanged"])
        self.assertTrue(out["undoExact"])
        self.assertTrue(out["redoExact"])

    def test_assistant_arrange_loops_tool_and_chat_intent(self):
        script = _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
(async () => {
  const hasTool = !!(HX.assistantTools && HX.assistantTools['arrange loops']);
  const palNames = HX._assistant.commands().map((c) => c.n);
  const reply = HX._assistant.brain('find my best loops and put them in Session view');
  const histBefore = HX.S.history.length;
  const actionRes = await reply.card.action();
  const histAfter = HX.S.history.length;
  console.log(JSON.stringify({
    hasTool,
    hasPaletteCmd: palNames.includes('Arrange loops'),
    hasCard: !!reply.card,
    cardTitle: reply.card && reply.card.title,
    actionRes,
    histDelta: histAfter - histBefore,
    sceneCount: HX.S.scenes.length,
    firstSceneName: HX.S.scenes[0] && HX.S.scenes[0].name,
    view: activeView,
  }));
})();
"""
        out = _run_node(script)
        self.assertTrue(out["hasTool"])
        self.assertTrue(out["hasPaletteCmd"])
        self.assertTrue(out["hasCard"])
        self.assertIn("Arrange loops", out["cardTitle"])
        self.assertIn("Session scenes", out["actionRes"])
        self.assertEqual(out["histDelta"], 1)
        self.assertEqual(out["sceneCount"], 8)
        self.assertIn("·", out["firstSceneName"])
        self.assertEqual(out["view"], "session")


class ArrangerStaticWiringTests(unittest.TestCase):
    def test_index_html_loads_arranger_before_assistant(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn('src="js/arranger.js"', html)
        self.assertLess(html.index('src="js/arranger.js"'), html.index('src="js/assistant.js"'))

    def test_css_respects_sidebar_min_max_and_right_end_placement(self):
        css = (ROOT / "css" / "app.css").read_text(encoding="utf-8")
        self.assertIn(".arr-tools .arr-arranger-btn { margin-left: auto; }", css)
        self.assertIn("min-width: 260px;", css)
        self.assertIn("max-width: min(520px, calc(100vw - 360px));", css)
        self.assertRegex(css, r"\.arrg-panel")


if __name__ == "__main__":
    unittest.main()
