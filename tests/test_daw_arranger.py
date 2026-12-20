"""Tests for HypnoMix Studio Arranger: toolbar button, slide-out panel, POST /api/daw/arranger,
Demo mock scan, audition loop-play, one-undo Send to Session (HX.commit), and Assistant tool."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)
JS_DIR = ROOT / "js"


def _run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    proc = subprocess.run(
        [node],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_timeouts.scaled(20),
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
      if (k === 'disabled' || k === 'hidden') this[k] = true;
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
      e = Object.assign({ type: ev, target: this, defaultPrevented: false, propagationStopped: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.propagationStopped = true; } }, e || {});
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
const mainEl = makeEl('main'); mainEl.id = 'main'; mainEl.classList.add('main');
mainEl.getBoundingClientRect = () => ({ left: 280, top: 82, bottom: 760, right: 1280, width: 1000, height: 678 });
const toolsEl = makeEl('div'); toolsEl.classList.add('arr-tools');
const dummyTool = makeEl('button'); dummyTool.id = 'followBtn';
toolsEl.append(dummyTool);
const assistantEl = makeEl('section'); assistantEl.id = 'assistant';
mainEl.append(toolsEl);
appEl.append(mainEl, assistantEl);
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
        self.assertEqual(DW.handle_post("/api/daw/arranger", {"session": 123})[0], 400)
        code_missing, res_missing = DW.handle_post("/api/daw/arranger", {"session": "/nonexistent/x.ardour"})
        self.assertEqual(code_missing, 404)
        self.assertIn("session not found", res_missing["error"])
        with tempfile.TemporaryDirectory() as td:
            bad_set = Path(td) / "Song.ardour"
            bad_set.write_text("<Session/>", encoding="utf-8")
            code_bad, res_bad = DW.handle_post("/api/daw/arranger", {"set_path": str(bad_set)})
        self.assertEqual(code_bad, 400)
        self.assertIn(".als", res_bad["error"])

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

    def test_part_family_word_boundaries_python(self):
        # True positives
        self.assertEqual(DW._arranger_part_family("Chorus 2"), "Chorus")
        self.assertEqual(DW._arranger_part_family("Pre-Chorus"), "Chorus")
        self.assertEqual(DW._arranger_part_family("chorus_1"), "Chorus")
        self.assertEqual(DW._arranger_part_family("Main Drop"), "Chorus")
        self.assertEqual(DW._arranger_part_family("Hook A"), "Chorus")
        self.assertEqual(DW._arranger_part_family("Verse 1 B"), "Verse")
        self.assertEqual(DW._arranger_part_family("Bridge"), "Bridge")
        self.assertEqual(DW._arranger_part_family("Break 1"), "Bridge")
        self.assertEqual(DW._arranger_part_family("Guitar Solo"), "Bridge")
        self.assertEqual(DW._arranger_part_family("Intro"), "Intro")
        self.assertEqual(DW._arranger_part_family("Outro"), "Outro")
        self.assertEqual(DW._arranger_part_family("The End"), "Outro")
        # False positives rejected by word boundaries
        for label in ("Weekend", "Legend", "Daybreak", "Backdrop", "Raindrop", "Reverse", "Universe"):
            self.assertEqual(DW._arranger_part_family(label), "Section", label)

    def test_r_b3_8_concurrent_arranger_requests_do_not_clobber_stdout(self):
        from hypnomix.session import loopset as LS

        orig_stdout = sys.stdout
        barrier = threading.Barrier(8, timeout=10)
        seen_orig = []
        results = [None] * 8
        errors = []
        idx_lock = threading.Lock()
        counter = [0]

        def fake_run(stems_dir, **kwargs):
            with idx_lock:
                my_idx = counter[0]
                counter[0] += 1
            seen_orig.append(sys.stdout is orig_stdout)
            barrier.wait()
            time.sleep(0.004 * my_idx)
            return {
                "tempo": 120.0,
                "bpb": 4,
                "tracks": [],
                "scenes": [],
                "warnings": [],
            }, Path(stems_dir)

        with tempfile.TemporaryDirectory() as td:
            stems_dir = Path(td) / "stems"
            stems_dir.mkdir()
            after_orig = False
            try:
                with mock.patch.object(LS, "run", side_effect=fake_run):
                    def worker(slot):
                        try:
                            results[slot] = DW.handle_post(
                                "/api/daw/arranger",
                                {"stems_dir": str(stems_dir), "demo": False, "bars": [2], "per_track": 1, "rows": 2},
                            )
                        except BaseException as exc:
                            errors.append(exc)

                    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
                    for t in threads:
                        t.start()
                    for t in threads:
                        t.join(timeout=15)
                after_orig = (sys.stdout is orig_stdout)
            finally:
                sys.stdout = orig_stdout

        self.assertEqual(errors, [])
        self.assertTrue(after_orig, "concurrent /api/daw/arranger clobbered sys.stdout")
        self.assertEqual(len(seen_orig), 8)
        self.assertTrue(all(seen_orig), f"sys.stdout was swapped inside handler: {seen_orig}")
        for code, payload in results:
            self.assertEqual(code, 200, payload)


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

  // 4. Scan in Demo mode (mock results grouped by song part, banner shown, no % scores)
  const scanRes = await HX.arranger.scan({ forceMock: true });
  const parts = scanRes.parts;
  const firstPick = scanRes.tracks[0].picks[0];
  const demoBanner = document.querySelector('#arrgBanner');
  const demoResultsText = document.querySelector('.arrg-results').textContent;
  const demoPickTitles = document.querySelectorAll('.arrg-pick').map((el) => el.getAttribute('title'));

  // 5. Audition loop-plays window and restores prior loop on stop
  const prevLoop = Object.assign({}, HX.S.session.loop);
  HX.arranger.toggleAudition(firstPick);
  const loopWhileAud = Object.assign({}, HX.S.session.loop);
  const playingWhileAud = HX.T.playing;
  HX.arranger.stopAudition(true);
  const loopAfterStop = Object.assign({}, HX.S.session.loop);

  // 6. Send to Session fills rows in ONE undo step via HX.commit (mock/demo local-only behaviour)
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
    panelDockedInMain: panel.parentNode === mainEl,
    mainHasArrgOpen: mainEl.classList.contains('arrg-open'),
    panelOpen: panel.classList.contains('open') && panel.getAttribute('aria-hidden') === 'false',
    panelMin: HX.arranger.PANEL_MIN,
    panelMax: HX.arranger.PANEL_MAX,
    shortSkipped: !defaultSelected.includes('t_short'),
    longIncluded: defaultSelected.length >= 4,
    rowsBefore,
    rowsAfter,
    parts,
    demoBannerText: demoBanner && demoBanner.textContent,
    demoHasPercent: demoResultsText.includes('%'),
    demoHasTooltip: demoPickTitles.some((t) => !!t),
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
        self.assertTrue(out["panelDockedInMain"])
        self.assertTrue(out["mainHasArrgOpen"])
        self.assertTrue(out["panelOpen"])
        self.assertEqual(out["panelMin"], 260)
        self.assertEqual(out["panelMax"], 520)
        self.assertTrue(out["shortSkipped"])
        self.assertTrue(out["longIncluded"])
        self.assertEqual(out["rowsBefore"], 8)
        self.assertEqual(out["rowsAfter"], 9)
        self.assertIn("Chorus", out["parts"])
        self.assertIn("Verse", out["parts"])
        self.assertEqual(out["demoBannerText"], "Demo results: placeholder loops")
        self.assertFalse(out["demoHasPercent"])
        self.assertFalse(out["demoHasTooltip"])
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

    def test_in_app_studio_stub_banner_no_fake_scores_and_real_loopset_scores(self):
        script = _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
(async () => {
  HX.mcp.connected = true;
  HX.api = {
    inApp: true,
    async post(path, payload) {
      if (payload && payload._mode === 'real') return null;
      return {
        ok: true,
        source: 'studio-stub',
        tempo: 120,
        bpb: 4,
        bars: [4],
        per_track: 1,
        rows: 8,
        parts: ['Chorus'],
        tracks: [{
          id: HX.S.session.tracks[0].id,
          name: HX.S.session.tracks[0].name,
          kind: 'audio',
          takes: 1,
          picks: [{
            id: HX.S.session.tracks[0].id + ':1',
            trackId: HX.S.session.tracks[0].id,
            track: HX.S.session.tracks[0].name,
            rank: 1,
            part: 'Chorus',
            bar: 9,
            abs_bar: 9,
            startBeat: 32,
            bars: 4,
            lenBeats: 16,
            take: 1,
            score: 0.96,
            seam: 0.98,
            tune_score: 0.95,
            timing_score: 0.97,
            clipId: 'c1',
            name: 'Chorus 1 · 4b',
            file: null,
            flags: [],
          }],
        }],
        scenes: [{ index: 0, name: 'Chorus 1 · 4b', part: 'Chorus', rank: 1, bars: 4, slots: {} }],
        warnings: ['loopset --json mode not available yet; using Studio Arranger stub schema'],
      };
    },
  };
  HX.arranger.open();
  await HX.arranger.scan();
  const stubBanner = document.querySelector('#arrgBanner');
  const stubBannerText = stubBanner && stubBanner.textContent;
  const stubResultsText = document.querySelector('.arrg-results').textContent;
  const stubPickTitle = document.querySelector('.arrg-pick').getAttribute('title');

  // Now simulate a real loopset scan: no preview banner, score % and Seam/Tune/Timing tooltip shown
  HX.api.post = async () => ({
    ok: true,
    source: 'loopset',
    tempo: 120,
    bpb: 4,
    bars: [4],
    per_track: 1,
    rows: 8,
    parts: ['Chorus'],
    tracks: [{
      id: HX.S.session.tracks[0].id,
      name: HX.S.session.tracks[0].name,
      kind: 'audio',
      takes: 1,
      picks: [{
        id: HX.S.session.tracks[0].id + ':1',
        trackId: HX.S.session.tracks[0].id,
        track: HX.S.session.tracks[0].name,
        rank: 1,
        part: 'Chorus',
        bar: 9,
        abs_bar: 9,
        startBeat: 32,
        bars: 4,
        lenBeats: 16,
        take: 1,
        score: 0.94,
        seam: 0.96,
        tune_score: 0.93,
        timing_score: 0.92,
        clipId: 'c1',
        name: 'Chorus 1 · 4b',
        file: '/tmp/loop_chorus.wav',
        flags: [],
      }],
    }],
    scenes: [{ index: 0, name: 'Chorus 1 · 4b', part: 'Chorus', rank: 1, bars: 4, slots: {} }],
    warnings: [],
  });
  await HX.arranger.scan();
  const realBanner = document.querySelector('#arrgBanner');
  const realScoreEl = document.querySelector('.arrg-pick-score');
  const realPickTitle = document.querySelector('.arrg-pick').getAttribute('title');

  console.log(JSON.stringify({
    stubBannerText,
    stubHasPercent: stubResultsText.includes('%'),
    stubPickTitle,
    realHasBanner: !!realBanner,
    realScoreText: realScoreEl && realScoreEl.textContent,
    realPickTitle,
  }));
})();
"""
        out = _run_node(script)
        self.assertIn("Preview only: the real take scan isn't wired yet; these are placeholder windows", out["stubBannerText"])
        self.assertIn("loopset --json mode not available yet", out["stubBannerText"])
        self.assertFalse(out["stubHasPercent"])
        self.assertIsNone(out["stubPickTitle"])
        self.assertFalse(out["realHasBanner"])
        self.assertEqual(out["realScoreText"], "#1 · 94%")
        self.assertIn("Seam 96%", out["realPickTitle"])
        self.assertIn("Tune 93%", out["realPickTitle"])
        self.assertIn("Timing 92%", out["realPickTitle"])

    def test_quick_select_none_and_scan_button_label_reset_and_live_error_banner(self):
        script = _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
(async () => {
  HX.arranger.open();
  const quickBtns = () => document.querySelector('.arrg-quick').querySelectorAll('button');
  const findQuick = (label) => quickBtns().find((b) => b.textContent === label);

  // BUG-03: clicking "None" must keep 0 tracks selected and #arrgScanBtn disabled
  const initialCount = HX.arranger.state.selectedTrackIds.size;
  findQuick('None').click();
  const afterNoneCount = HX.arranger.state.selectedTrackIds.size;
  const afterNoneTouched = HX.arranger.state.tracksTouched;
  const afterNoneScanDisabled = document.querySelector('#arrgScanBtn').disabled;
  const afterNoneHeader = document.querySelector('.arrg-sec-h').textContent;
  const scanWhenNone = await HX.arranger.scan();
  const countAfterScanAttempt = HX.arranger.state.selectedTrackIds.size;

  // Manually checking one track enables Scan, and unchecking the last track keeps 0 selected
  const firstCb = document.querySelector('.arrg-tracks').querySelectorAll('input')[0];
  firstCb.checked = true;
  firstCb.dispatch('change');
  const countAfterOneCheck = HX.arranger.state.selectedTrackIds.size;
  const scanDisabledAfterOneCheck = document.querySelector('#arrgScanBtn').disabled;
  const firstCbAgain = document.querySelector('.arrg-tracks').querySelectorAll('input')[0];
  firstCbAgain.checked = false;
  firstCbAgain.dispatch('change');
  const countAfterUncheckLast = HX.arranger.state.selectedTrackIds.size;
  const scanDisabledAfterUncheckLast = document.querySelector('#arrgScanBtn').disabled;

  // Clicking "Long takes" restores tracks and enables scan
  findQuick('Long takes').click();
  const countAfterLongTakes = HX.arranger.state.selectedTrackIds.size;
  const scanDisabledAfterLongTakes = document.querySelector('#arrgScanBtn').disabled;

  // BUG-04: #arrgScanBtn shows "Scanning…" while active, then resets to "Scan takes"
  let resolvePost = null;
  HX.mcp.connected = true;
  HX.api = {
    inApp: true,
    post() {
      return new Promise((resolve) => { resolvePost = resolve; });
    },
  };
  const pendingScan = HX.arranger.scan();
  const btnTextDuring = document.querySelector('#arrgScanBtn').textContent;
  const btnDisabledDuring = document.querySelector('#arrgScanBtn').disabled;
  resolvePost({
    ok: true,
    source: 'loopset',
    tempo: 120,
    bpb: 4,
    bars: [4],
    per_track: 1,
    rows: 8,
    parts: ['Chorus'],
    tracks: [{
      id: HX.S.session.tracks[0].id,
      name: HX.S.session.tracks[0].name,
      kind: 'audio',
      takes: 1,
      picks: [{
        id: HX.S.session.tracks[0].id + ':1',
        trackId: HX.S.session.tracks[0].id,
        track: HX.S.session.tracks[0].name,
        rank: 1,
        part: 'Chorus',
        bar: 5,
        abs_bar: 5,
        startBeat: 16,
        bars: 4,
        lenBeats: 16,
        take: 1,
        score: 0.91,
        seam: 0.92,
        tune_score: 0.9,
        timing_score: 0.91,
        clipId: 'c1',
        name: 'Chorus 1 · 4b',
        file: '/tmp/c1.wav',
        flags: [],
      }],
    }],
    scenes: [{ index: 0, name: 'Chorus 1 · 4b', part: 'Chorus', rank: 1, bars: 4, slots: {} }],
    warnings: [],
  });
  await pendingScan;
  const btnTextAfter = document.querySelector('#arrgScanBtn').textContent;
  const btnDisabledAfter = document.querySelector('#arrgScanBtn').disabled;
  const scanningFlagAfter = HX.arranger.state.scanning;

  // BUG-05: In live engine mode, 500/throw must surface explicit error + retry instead of mockScan
  HX.api.post = async () => {
    const err = new Error('HTTP 500: Arranger worker timed out');
    err.status = 500;
    throw err;
  };
  const errScanRes = await HX.arranger.scan();
  const errResultNull = HX.arranger.state.result === null;
  const errMsgState = HX.arranger.state.scanError;
  const errEl = document.querySelector('#arrgError');
  const errElText = errEl && errEl.textContent;
  const retryBtn = document.querySelector('#arrgRetryBtn');
  const progTextOnErr = document.querySelector('#arrgProgress').textContent;
  const progHiddenOnErr = document.querySelector('#arrgProgress').hidden;
  const sendDisabledOnErr = document.querySelector('#arrgSendBtn').disabled;
  const btnTextOnErr = document.querySelector('#arrgScanBtn').textContent;
  const btnDisabledOnErr = document.querySelector('#arrgScanBtn').disabled;
  const toastOnErr = toasts[toasts.length - 1];

  // BUG-05b: malformed/error response object in live mode also surfaces error
  HX.api.post = async () => ({ ok: false, error: 'Engine disconnected during scan' });
  const errObjRes = await HX.arranger.scan();
  const errObjState = HX.arranger.state.scanError;

  // Retry succeeds cleanly and clears error banner
  HX.api.post = async () => ({
    ok: true, source: 'loopset', tempo: 120, bpb: 4, bars: [4], per_track: 1, rows: 8, parts: ['Verse'],
    tracks: [{
      id: HX.S.session.tracks[0].id, name: HX.S.session.tracks[0].name, kind: 'audio', takes: 1,
      picks: [{ id: HX.S.session.tracks[0].id + ':1', trackId: HX.S.session.tracks[0].id, track: HX.S.session.tracks[0].name, rank: 1, part: 'Verse', bar: 1, abs_bar: 1, startBeat: 0, bars: 4, lenBeats: 16, take: 1, score: 0.89, seam: 0.9, tune_score: 0.88, timing_score: 0.9, clipId: 'c1', name: 'Verse 1 · 4b', file: '/tmp/v1.wav', flags: [] }],
    }],
    scenes: [{ index: 0, name: 'Verse 1 · 4b', part: 'Verse', rank: 1, bars: 4, slots: {} }],
    warnings: [],
  });
  const retryDone = new Promise((resolve) => {
    const off = HX.on('arranger-scan', () => { off(); resolve(); });
  });
  document.querySelector('#arrgRetryBtn').click();
  await retryDone;
  const errAfterRetry = document.querySelector('#arrgError');
  const scanErrorAfterRetry = HX.arranger.state.scanError;
  const retrySource = HX.arranger.state.result && HX.arranger.state.result.source;
  const btnTextAfterRetry = document.querySelector('#arrgScanBtn').textContent;

  // Demo mode offline fallback still works when HX.mcp.connected is false
  HX.mcp.connected = false;
  HX.api.post = async () => { throw new Error('offline'); };
  const demoFallbackRes = await HX.arranger.scan();

  console.log(JSON.stringify({
    initialCount,
    afterNoneCount,
    afterNoneTouched,
    afterNoneScanDisabled,
    afterNoneHeader,
    scanWhenNoneNull: scanWhenNone === null,
    countAfterScanAttempt,
    countAfterOneCheck,
    scanDisabledAfterOneCheck,
    countAfterUncheckLast,
    scanDisabledAfterUncheckLast,
    countAfterLongTakes,
    scanDisabledAfterLongTakes,
    btnTextDuring,
    btnDisabledDuring,
    btnTextAfter,
    btnDisabledAfter,
    scanningFlagAfter,
    errScanResNull: errScanRes === null,
    errResultNull,
    errMsgState,
    hasErrEl: !!errEl,
    errElText,
    hasRetryBtn: !!retryBtn,
    progTextOnErr,
    progHiddenOnErr,
    sendDisabledOnErr,
    btnTextOnErr,
    btnDisabledOnErr,
    toastOnErr,
    errObjResNull: errObjRes === null,
    errObjState,
    hasErrAfterRetry: !!errAfterRetry,
    scanErrorAfterRetry,
    retrySource,
    btnTextAfterRetry,
    demoFallbackSource: demoFallbackRes && demoFallbackRes.source,
    demoFallbackTracks: demoFallbackRes && demoFallbackRes.tracks && demoFallbackRes.tracks.length,
  }));
})();
"""
        out = _run_node(script)
        self.assertGreater(out["initialCount"], 0)
        self.assertEqual(out["afterNoneCount"], 0)
        self.assertTrue(out["afterNoneTouched"])
        self.assertTrue(out["afterNoneScanDisabled"])
        self.assertIn("Tracks (0/", out["afterNoneHeader"])
        self.assertTrue(out["scanWhenNoneNull"])
        self.assertEqual(out["countAfterScanAttempt"], 0)
        self.assertEqual(out["countAfterOneCheck"], 1)
        self.assertFalse(out["scanDisabledAfterOneCheck"])
        self.assertEqual(out["countAfterUncheckLast"], 0)
        self.assertTrue(out["scanDisabledAfterUncheckLast"])
        self.assertGreater(out["countAfterLongTakes"], 0)
        self.assertFalse(out["scanDisabledAfterLongTakes"])

        self.assertEqual(out["btnTextDuring"], "Scanning…")
        self.assertTrue(out["btnDisabledDuring"])
        self.assertEqual(out["btnTextAfter"], "Scan takes")
        self.assertFalse(out["btnDisabledAfter"])
        self.assertFalse(out["scanningFlagAfter"])

        self.assertTrue(out["errScanResNull"])
        self.assertTrue(out["errResultNull"])
        self.assertEqual(out["errMsgState"], "HTTP 500: Arranger worker timed out")
        self.assertTrue(out["hasErrEl"])
        self.assertIn("Studio take scan failed", out["errElText"])
        self.assertIn("HTTP 500: Arranger worker timed out", out["errElText"])
        self.assertTrue(out["hasRetryBtn"])
        self.assertIn("Scan failed: HTTP 500: Arranger worker timed out", out["progTextOnErr"])
        self.assertFalse(out["progHiddenOnErr"])
        self.assertTrue(out["sendDisabledOnErr"])
        self.assertEqual(out["btnTextOnErr"], "Scan takes")
        self.assertFalse(out["btnDisabledOnErr"])
        self.assertIn("Arranger scan failed: HTTP 500: Arranger worker timed out", out["toastOnErr"])

        self.assertTrue(out["errObjResNull"])
        self.assertEqual(out["errObjState"], "Engine disconnected during scan")
        self.assertFalse(out["hasErrAfterRetry"])
        self.assertIsNone(out["scanErrorAfterRetry"])
        self.assertEqual(out["retrySource"], "loopset")
        self.assertEqual(out["btnTextAfterRetry"], "Scan takes")
        self.assertEqual(out["demoFallbackSource"], "demo-mock")
        self.assertGreater(out["demoFallbackTracks"], 0)

    def test_engine_send_to_session_requires_loop_files_and_skips_unrendered_picks(self):
        script = _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
(async () => {
  const cueCalls = [];
  const renamed = [];
  HX.cues = {
    available: () => true,
    slot: () => ({ empty: true }),
    kick: () => {},
  };
  HX.cueSetClip = async (trackId, slot, spec) => { cueCalls.push({ trackId, slot, spec }); };
  HX.renameScene = (idx, name) => { renamed.push({ idx, name }); };
  HX.mcp.connected = true;

  const t0 = HX.S.session.tracks[0];
  const t1 = HX.S.session.tracks[1];

  // Case A: all picks lack `file` -> must NOT send cue_set_clip, must NOT commit history, must toast & show footer note
  HX.api = {
    inApp: true,
    async post() {
      return {
        ok: true, source: 'studio-stub', tempo: 120, bpb: 4, bars: [4], per_track: 1, rows: 8, parts: ['Chorus'],
        tracks: [
          { id: t0.id, name: t0.name, kind: 'audio', takes: 1, picks: [{ id: t0.id + ':1', trackId: t0.id, track: t0.name, rank: 1, part: 'Chorus', bar: 9, startBeat: 32, bars: 4, lenBeats: 16, clipId: 'whole_take_0', file: null }] },
          { id: t1.id, name: t1.name, kind: 'audio', takes: 1, picks: [{ id: t1.id + ':1', trackId: t1.id, track: t1.name, rank: 1, part: 'Chorus', bar: 9, startBeat: 32, bars: 4, lenBeats: 16, clipId: 'whole_take_1', file: null }] },
        ],
        scenes: [], warnings: [],
      };
    },
  };
  HX.arranger.open();
  await HX.arranger.scan();
  const footAllMissing = document.querySelector('.arrg-foot-sum').textContent;
  const sendDisabledAllMissing = document.querySelector('#arrgSendBtn').disabled;
  const histBeforeA = HX.S.history.length;
  const scenesBeforeA = JSON.stringify(HX.S.scenes);
  const resA = await HX.arranger.sendToSession({ switchView: true });
  const histAfterA = HX.S.history.length;
  const scenesUnchangedA = JSON.stringify(HX.S.scenes) === scenesBeforeA;
  const cueCallsAfterA = cueCalls.length;
  const toastA = toasts[toasts.length - 1];

  // Case B: mixed picks (1 with file, 2 without file) -> sends ONLY the pick with file, never regionId
  HX.api.post = async () => ({
    ok: true, source: 'loopset', tempo: 120, bpb: 4, bars: [4], per_track: 2, rows: 8, parts: ['Chorus', 'Verse'],
    tracks: [
      {
        id: t0.id, name: t0.name, kind: 'audio', takes: 1,
        picks: [
          { id: t0.id + ':1', trackId: t0.id, track: t0.name, rank: 1, part: 'Chorus', bar: 9, startBeat: 32, bars: 4, lenBeats: 16, clipId: 'whole_take_0', file: '/tmp/t0_chorus.wav' },
          { id: t0.id + ':2', trackId: t0.id, track: t0.name, rank: 2, part: 'Verse', bar: 1, startBeat: 0, bars: 4, lenBeats: 16, clipId: 'whole_take_0', file: null },
        ],
      },
      {
        id: t1.id, name: t1.name, kind: 'audio', takes: 1,
        picks: [
          { id: t1.id + ':1', trackId: t1.id, track: t1.name, rank: 1, part: 'Chorus', bar: 9, startBeat: 32, bars: 4, lenBeats: 16, clipId: 'whole_take_1', file: null },
        ],
      },
    ],
    scenes: [], warnings: [],
  });
  await HX.arranger.scan();
  const footMixed = document.querySelector('.arrg-foot-sum').textContent;
  const sendDisabledMixed = document.querySelector('#arrgSendBtn').disabled;
  const histBeforeB = HX.S.history.length;
  const resB = await HX.arranger.sendToSession({ switchView: true });
  const histAfterB = HX.S.history.length;
  const toastB = toasts[toasts.length - 1];

  console.log(JSON.stringify({
    footAllMissing,
    sendDisabledAllMissing,
    resAOk: resA.ok,
    resASkipped: resA.skippedCount,
    histDeltaA: histAfterA - histBeforeA,
    scenesUnchangedA,
    cueCallsAfterA,
    toastA,
    footMixed,
    sendDisabledMixed,
    resBOk: resB.ok,
    resBClipCount: resB.clipCount,
    resBSkipped: resB.skippedCount,
    histDeltaB: histAfterB - histBeforeB,
    toastB,
    cueCalls,
  }));
})();
"""
        out = _run_node(script)
        self.assertIn("2 loops need loop files from a real scan: not sent", out["footAllMissing"])
        self.assertTrue(out["sendDisabledAllMissing"])
        self.assertFalse(out["resAOk"])
        self.assertEqual(out["resASkipped"], 2)
        self.assertEqual(out["histDeltaA"], 0)
        self.assertTrue(out["scenesUnchangedA"])
        self.assertEqual(out["cueCallsAfterA"], 0)
        self.assertIn("2 loops need loop files from a real scan: not sent", out["toastA"])

        self.assertIn("2 loops need loop files from a real scan: not sent", out["footMixed"])
        self.assertFalse(out["sendDisabledMixed"])
        self.assertTrue(out["resBOk"])
        self.assertEqual(out["resBClipCount"], 1)
        self.assertEqual(out["resBSkipped"], 2)
        self.assertEqual(out["histDeltaB"], 1)
        self.assertIn("2 loops need loop files from a real scan: not sent", out["toastB"])
        self.assertEqual(len(out["cueCalls"]), 1)
        self.assertEqual(out["cueCalls"][0]["spec"], {"file": "/tmp/t0_chorus.wav"})

    def test_keydown_propagation_and_js_part_family_word_boundaries(self):
        script = _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
(() => {
  HX.arranger.open();
  const panel = document.querySelector('#arrangerPanel');
  const btn = document.querySelector('#arrgScanBtn');
  const input = document.querySelector('#arrgRows');

  const btnEv = panel.dispatch('keydown', { key: ' ', target: btn, metaKey: false, ctrlKey: false });
  const inputEv = panel.dispatch('keydown', { key: '9', target: input, metaKey: false, ctrlKey: false });
  const escEv = panel.dispatch('keydown', { key: 'Escape', target: btn, metaKey: false, ctrlKey: false });

  const labels = ['Weekend', 'Legend', 'Daybreak', 'Backdrop', 'Raindrop', 'Reverse', 'Universe', 'Outro', 'The End', 'Chorus 2', 'Pre-Chorus', 'Main Drop', 'Break 1', 'Guitar Solo', 'Verse 1', 'Intro'];
  const parts = {};
  for (const l of labels) parts[l] = HX.arranger.partFamily(l);

  console.log(JSON.stringify({
    btnStopped: btnEv.propagationStopped,
    inputStopped: inputEv.propagationStopped,
    escStopped: escEv.propagationStopped,
    panelClosedAfterEsc: !panel.classList.contains('open') && !mainEl.classList.contains('arrg-open'),
    parts,
  }));
})();
"""
        out = _run_node(script)
        self.assertFalse(out["btnStopped"])
        self.assertTrue(out["inputStopped"])
        self.assertTrue(out["escStopped"])
        self.assertTrue(out["panelClosedAfterEsc"])
        for bad in ("Weekend", "Legend", "Daybreak", "Backdrop", "Raindrop", "Reverse", "Universe"):
            self.assertEqual(out["parts"][bad], "Section", bad)
        self.assertEqual(out["parts"]["Outro"], "Outro")
        self.assertEqual(out["parts"]["The End"], "Outro")
        self.assertEqual(out["parts"]["Chorus 2"], "Chorus")
        self.assertEqual(out["parts"]["Pre-Chorus"], "Pre-Chorus")
        self.assertEqual(out["parts"]["Main Drop"], "Chorus")
        self.assertEqual(out["parts"]["Break 1"], "Bridge")
        self.assertEqual(out["parts"]["Guitar Solo"], "Bridge")
        self.assertEqual(out["parts"]["Verse 1"], "Verse")
        self.assertEqual(out["parts"]["Intro"], "Intro")

    def test_assistant_arrange_loops_tool_and_chat_intent(self):
        script = _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
(async () => {
  const hasTool = !!(HX.assistantTools && HX.assistantTools['arrange loops']);
  const palNames = HX._assistant.commands().map((c) => c.n);
  HX.arranger.addRow(); // 8 -> 9 rows: Assistant reply should reflect HX.arranger.state.rows
  const reply = HX._assistant.brain('find my best loops and put them in Session view');
  const histBefore = HX.S.history.length;
  const actionRes = await reply.card.action();
  const histAfter = HX.S.history.length;
  console.log(JSON.stringify({
    hasTool,
    hasPaletteCmd: palNames.includes('Arrange loops'),
    hasCard: !!reply.card,
    replySay: reply.say,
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
        self.assertIn("fill 9 Session rows", out["replySay"])
        self.assertIn("Arrange loops", out["cardTitle"])
        self.assertIn("Session scenes", out["actionRes"])
        self.assertEqual(out["histDelta"], 1)
        self.assertEqual(out["sceneCount"], 9)
        self.assertIn("·", out["firstSceneName"])
        self.assertEqual(out["view"], "session")


class ArrangerStaticWiringTests(unittest.TestCase):
    def test_index_html_loads_arranger_before_assistant(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn('src="js/arranger.js"', html)
        self.assertLess(html.index('src="js/arranger.js"'), html.index('src="js/assistant.js"'))

    def test_css_docks_panel_inside_main_and_respects_min_max(self):
        css = (ROOT / "css" / "app.css").read_text(encoding="utf-8")
        self.assertIn(".arr-tools .arr-arranger-btn { margin-left: auto; }", css)
        self.assertIn(".main.arrg-open { padding-right: var(--arrg-w, 340px); }", css)
        self.assertIn("min-width: 260px;", css)
        self.assertIn("max-width: min(520px, calc(100% - 360px));", css)
        self.assertNotIn("position: fixed; top: 82px;", css)
        self.assertNotIn(".arrg-panel[hidden]", css)
        self.assertIn("visibility: visible;", css)

    def test_backend_todo_and_stub_cross_references(self):
        daw_src = (ROOT.parent / "daw.py").read_text(encoding="utf-8")
        arr_src = (JS_DIR / "arranger.js").read_text(encoding="utf-8")
        self.assertNotIn("TODO(arranger-r5)", daw_src)
        self.assertIn("_scan_studio_session", daw_src)
        self.assertIn("mockScan", daw_src)
        self.assertIn("_arranger_stub", arr_src)


if __name__ == "__main__":
    unittest.main()
