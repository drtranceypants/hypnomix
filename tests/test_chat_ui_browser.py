"""Frontend & real-Chrome browser tests for the 2.3.0 one-chat component:
- Card registry (choices, ab, fixlist, job, file, slices, custom, unknown fallback)
- Per-view suggestion chips across every view (zero orphans, selection-aware, slice_to_sampler tool gate)
- Slash command registry (only available commands shown, extensible)
- Unified docking & floating (drag off edge, edge drop zones left/right/bottom, double-click, menu, keyboard, reload persistence, window shrink)
- Live SSE sync across two pages, 1,000-item virtualization & single-token O(1) DOM update metrics
- Real Chrome visual checks (light/dark, 280 px sidebar, 1440/2560 px, 200 % text, all 6 cards + unknown card).
No network, no sound, temporary HOME/HYPNOMIX_HOME/HYPNOMIX_APP_HOME."""
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from tests import _browserjob, _isolate, _jscheck, _timeouts

REPO = Path(__file__).resolve().parent.parent
DAW_JS = REPO / "hypnomix" / "app" / "daw" / "js"


def _run_node(case, script):
    cmd = _jscheck.runner()
    if not cmd:
        case.skipTest(_jscheck.NO_RUNNER)
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "check.js"
        f.write_text(script, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + "\n" + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


NODE_DOM_STUB = r"""
var print = (typeof print === 'function') ? print : function (s) { console.log(s); };
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
window.innerWidth = 1440;
window.innerHeight = 900;
var _storage = {};
window.localStorage = {
  getItem: function (k) { return Object.prototype.hasOwnProperty.call(_storage, k) ? _storage[k] : null; },
  setItem: function (k, v) { _storage[k] = String(v); },
  removeItem: function (k) { delete _storage[k]; },
  clear: function () { _storage = {}; },
};
function makeEl(tag) {
  var el = {
    tagName: String(tag || 'DIV').toUpperCase(),
    nodeType: 1,
    id: '',
    attrs: {},
    dataset: {},
    style: { setProperty: function (k, v) { this[k] = v; }, removeProperty: function (k) { delete this[k]; } },
    children: [],
    childNodes: [],
    parentNode: null,
    parentElement: null,
    isConnected: true,
    disabled: false,
    hidden: false,
    value: '',
    textContent: '',
    _listeners: {},
    classList: {
      _set: new Set(),
      add: function () { for (var i = 0; i < arguments.length; i++) this._set.add(arguments[i]); },
      remove: function () { for (var i = 0; i < arguments.length; i++) this._set.delete(arguments[i]); },
      contains: function (c) { return this._set.has(c); },
      toggle: function (c, force) { var on = (typeof force === 'boolean') ? force : !this._set.has(c); if (on) this._set.add(c); else this._set.delete(c); return on; },
    },
    setAttribute: function (k, v) {
      this.attrs[k] = String(v);
      if (k.indexOf('data-') === 0) {
        var camel = k.slice(5).replace(/-([a-z])/g, function (_, c) { return c.toUpperCase(); });
        this.dataset[camel] = String(v);
      }
    },
    getAttribute: function (k) { return this.attrs[k] != null ? this.attrs[k] : null; },
    addEventListener: function (ev, fn) { (this._listeners[ev] = this._listeners[ev] || []).push(fn); },
    removeEventListener: function () {},
    click: function () {
      if (this.disabled) return;
      (this._listeners.click || []).forEach(function (fn) { fn({ preventDefault: function () {}, stopPropagation: function () {}, currentTarget: el, target: el }); });
    },
    append: function () {
      for (var i = 0; i < arguments.length; i++) {
        var c = arguments[i];
        if (c == null || c === false) continue;
        if (typeof c === 'string') c = { nodeType: 3, textContent: c };
        c.parentNode = el; c.parentElement = el;
        el.childNodes.push(c);
        if (c.nodeType === 1) el.children.push(c);
      }
    },
    appendChild: function (c) { this.append(c); return c; },
    replaceChild: function (n, o) { var idx = this.childNodes.indexOf(o); if (idx >= 0) this.childNodes[idx] = n; return o; },
    remove: function () { this.isConnected = false; },
    getBoundingClientRect: function () { return { left: 0, top: 0, width: 320, height: 480, right: 320, bottom: 480 }; },
    getContext: function () { return { clearRect: function () {}, fillRect: function () {}, beginPath: function () {}, moveTo: function () {}, lineTo: function () {}, stroke: function () {} }; },
    querySelectorAll: function (sel) {
      var out = [];
      function walk(node) {
        if (!node || !node.childNodes) return;
        for (var i = 0; i < node.childNodes.length; i++) {
          var ch = node.childNodes[i];
          if (ch.nodeType === 1) {
            if (sel === 'button[data-card-action]' && ch.tagName === 'BUTTON' && ch.attrs['data-card-action']) out.push(ch);
            else if (sel.charAt(0) === '.' && ch.classList.contains(sel.slice(1))) out.push(ch);
            else if (sel.charAt(0) === '#' && ch.id === sel.slice(1)) out.push(ch);
            walk(ch);
          }
        }
      }
      walk(el);
      return out;
    },
    querySelector: function (sel) { return this.querySelectorAll(sel)[0] || null; },
    contains: function () { return false; },
  };
  return el;
}
function textOf(n) {
  if (!n) return '';
  if (typeof n === 'string') return n;
  var s = n.textContent || '';
  if (n.childNodes) for (var i = 0; i < n.childNodes.length; i++) s += ' ' + textOf(n.childNodes[i]);
  return s.replace(/\s+/g, ' ').trim();
}
var document = window.document = {
  body: makeEl('body'),
  documentElement: makeEl('html'),
  activeElement: null,
  createElement: makeEl,
  createTextNode: function (t) { return { nodeType: 3, textContent: String(t) }; },
  createDocumentFragment: function () { return makeEl('frag'); },
  getElementById: function () { return null; },
  addEventListener: function () {},
};
window.addEventListener = function () {};
window.removeEventListener = function () {};
var HX = window.HX = {
  S: {
    ui: { view: 'arrange', trackId: 't1', clipId: 'c1', timeSel: { start: 4, end: 12 } },
    session: {
      name: 'Demo Song',
      tempo: 118,
      tracks: [
        { id: 't1', name: 'Lead Vocal', clips: [{ id: 'c1', name: 'Chorus Vox', kind: 'audio' }] },
        { id: 't2', name: 'Drums', clips: [{ id: 'c2', name: 'Drum Kit', kind: 'audio' }] },
      ],
    },
  },
  track: function (id) { return HX.S.session.tracks.find(function (t) { return t.id === id; }) || null; },
  findClip: function (id) {
    for (var i = 0; i < HX.S.session.tracks.length; i++) {
      var t = HX.S.session.tracks[i];
      var c = t.clips.find(function (x) { return x.id === id; });
      if (c) return { track: t, clip: c };
    }
    return null;
  },
  studioTools: {
    ampStudio: function () { return 'amp'; },
    deepStems: function () { return 'stems'; },
    matchPart: function () { return 'match'; },
    saveMilestone: function () { return { ok: true }; },
    collab: function () { return 'collab'; },
    voiceConvert: function () { return 'vc'; },
  },
  setView: function (v) { HX.S.ui.view = v; },
  runScan: function () { return 'scan'; },
  openHypnoJam: function () { return 'jam'; },
  arranger: { open: function () { return 'arranger'; } },
  tour: { open: function () { return 'tour'; } },
  showHelp: function () { return 'help'; },
  assistantAsk: function (t) { return t; },
  undo: function () { return 'undo'; },
  api: { inApp: false },
  emit: function () {},
  on: function () {},
  toast: function () {},
};
"""


class ChatModulesNodeTests(unittest.TestCase):
    """Fast JS module tests using Node (no browser needed)."""

    def _bundle(self, *names):
        return NODE_DOM_STUB + "\n".join((DAW_JS / n).read_text(encoding="utf-8") for n in names) + "\n"

    def test_cards_registry_all_six_types_and_unknown_fallback(self):
        out = _run_node(self, self._bundle("chat_cards.js") + r"""
var acts = [], abCalls = [], sliceCalls = [];
var ctx = {
  act: function (a, v, c) { acts.push([c.id, a, v]); return Promise.resolve(); },
  playAB: function (side, c) { abCalls.push([c.id, side]); },
  stopAB: function (c) { abCalls.push([c.id, 'stop']); },
  playSlice: function (c, idx) { sliceCalls.push([c.id, idx]); },
};
var cards = [
  { id: 'c1', card: 'choices', rev: 2, title: 'Which take?', state: 'open',
    data: { question: 'Which take?', options: [{ id: 'o1', label: 'Take 1', why: 'Warm', recommended: true }, { id: 'o2', label: 'Take 2', why: 'Bright' }], other: true }, actions: [] },
  { id: 'c2', card: 'ab', rev: 3, title: 'Vocal EQ', state: 'open',
    data: { a: { label: 'Now' }, b: { label: 'With fix' }, matched: 'Level-matched', range: { from: 12, to: 28 } },
    actions: [{ id: 'approve', label: 'Approve', style: 'primary' }, { id: 'skip', label: 'Skip', style: 'quiet' }] },
  { id: 'c3', card: 'fixlist', rev: 4, title: 'Top fixes', state: 'open',
    data: { rows: [{ id: 'f1', what: 'Tame 3 kHz', where: 'Chorus', sure: 'High', state: 'open' }] }, actions: [] },
  { id: 'c4', card: 'job', rev: 5, title: 'Deep scan', state: 'open',
    data: { job: 'j1', pct: 45, left: 32, state: 'run', note: 'Checking loudness' },
    actions: [{ id: 'pause', label: 'Pause', style: 'quiet' }, { id: 'cancel', label: 'Cancel', style: 'danger' }] },
  { id: 'c5', card: 'file', rev: 6, title: 'Reference.wav', state: 'open',
    data: { name: 'Reference.wav', seconds: 195, peaks: [0.2, 0.7, 0.5], url: '/api/audio/ref.wav' },
    actions: [{ id: 'ref', label: 'Use as reference', style: 'primary' }] },
  { id: 'c6', card: 'slices', rev: 7, title: 'Drum loop slices', state: 'open',
    data: { name: 'Break.wav', seconds: 4.0, peaks: [0.4, 0.9, 0.3, 0.8], cuts: [0.0, 1.0, 2.0, 3.0], url: '/api/audio/b.wav' },
    actions: [{ id: 'build', label: 'Make sampler', style: 'primary' }] },
  { id: 'c7', card: 'future_widget', rev: 8, title: 'Future card', state: 'open',
    data: {}, result: 'Still readable', actions: [{ id: 'go', label: 'Run future', style: 'primary' }] },
];
var rendered = cards.map(function (c) {
  var el = HX.chatCards.render(c, ctx);
  return { id: c.id, type: el.dataset.cardType, text: textOf(el), btns: el.querySelectorAll('button[data-card-action]').length };
});
// Click choice option and unknown card action; verify AB playback callback and slice audition callback
var c1El = HX.chatCards.render(cards[0], ctx);
c1El.querySelectorAll('button[data-card-action]')[1].click();
var c2El = HX.chatCards.render(cards[1], ctx);
c2El.querySelectorAll('.hx-ab-side')[0].click();
c2El.querySelectorAll('.hx-ab-side')[1].click();
var c6El = HX.chatCards.render(cards[5], ctx);
c6El.querySelectorAll('.hx-slice-pill')[2].click();
var c7El = HX.chatCards.render(cards[6], ctx);
c7El.querySelectorAll('button[data-card-action]')[0].click();
Promise.resolve().then(function () {
  print(JSON.stringify({ types: HX.chatCards.types(), rendered: rendered, acts: acts, abCalls: abCalls, sliceCalls: sliceCalls }));
});
""")
        self.assertEqual(set(out["types"]), {"choices", "ab", "fixlist", "job", "file", "slices"})
        by = {r["id"]: r for r in out["rendered"]}
        self.assertIn("Recommended", by["c1"]["text"])
        self.assertIn("Level-matched", by["c2"]["text"])
        self.assertIn("0:12 – 0:28", by["c2"]["text"])
        self.assertIn("Tame 3 kHz", by["c3"]["text"])
        self.assertIn("45%", by["c4"]["text"])
        self.assertIn("Reference.wav", by["c5"]["text"])
        self.assertIn("4 slices", by["c6"]["text"])
        self.assertIn("Future card", by["c7"]["text"])
        self.assertIn("Still readable", by["c7"]["text"])
        self.assertEqual(by["c7"]["btns"], 1)
        self.assertEqual(out["acts"], [["c1", "choose", "o2"], ["c7", "go", None]])
        self.assertEqual(out["abCalls"], [["c2", "a"], ["c2", "b"]])
        self.assertEqual(out["sliceCalls"], [["c6", 2]])

    def test_suggestions_every_view_no_orphans_selection_and_slice_gate(self):
        out = _run_node(self, self._bundle("chat_suggest.js") + r"""
var allViews = ['arrange', 'session', 'mixer', 'review', 'record', 'dj', 'looper', 'remix', 'create', 'modular', 'controller', 'home', 'closeup', 'board', 'tools', 'teach', 'wiki'];
var report = {};
var orphans = [];
allViews.forEach(function (v) {
  var chips = HX.chatSuggest.get(v);
  report[v] = chips.map(function (c) { return { id: c.id, label: c.label, kind: typeof c.run }; });
  chips.forEach(function (c) {
    if (typeof c.run === 'function') {
      try { c.run(HX.chatSuggest.buildContext({ view: v })); } catch (e) { orphans.push(v + ':' + c.id + ':' + e.message); }
    } else if (typeof c.run !== 'string' || !c.run.trim()) {
      orphans.push(v + ':' + c.id + ':empty');
    }
  });
});
var arrangeBefore = HX.chatSuggest.get('arrange').map(function (c) { return c.id; });
HX.chatSuggest.registerTool('slice_to_sampler', function (arg) { return { sliced: true, arg: arg }; });
var arrangeAfter = HX.chatSuggest.get('arrange').map(function (c) { return { id: c.id, label: c.label }; });
print(JSON.stringify({ report: report, orphans: orphans, arrangeBefore: arrangeBefore, arrangeAfter: arrangeAfter }));
""")
        self.assertEqual(out["orphans"], [])
        for v, chips in out["report"].items():
            self.assertTrue(3 <= len(chips) <= 5, f"{v} had {len(chips)} chips: {chips}")
        # Selection appears in arrange & mixer labels
        self.assertTrue(any("Chorus Vox" in c["label"] for c in out["report"]["arrange"]), out["report"]["arrange"])
        self.assertTrue(any("Lead Vocal" in c["label"] for c in out["report"]["mixer"]), out["report"]["mixer"])
        # slice_to_sampler chip is hidden until registered, then shown with selected clip name
        self.assertNotIn("arr_slice_sampler", out["arrangeBefore"])
        slice_chip = next((c for c in out["arrangeAfter"] if c["id"] == "arr_slice_sampler"), None)
        self.assertIsNotNone(slice_chip)
        self.assertIn("Chorus Vox", slice_chip["label"])

    def test_slash_commands_and_tool_folding(self):
        out = _run_node(self, self._bundle("chat_suggest.js", "chat_core.js") + r"""
var idleNames = HX.chatSlash.list({ busy: false, queueCount: 0 }).map(function (c) { return c.name; });
var busyNames = HX.chatSlash.list({ busy: true, queueCount: 2 }).map(function (c) { return c.name; });
var ranCustom = '';
HX.chatSlash.register({ name: 'custom_test', desc: 'Custom test cmd', run: function (args) { ranCustom = args; } });
var execRes = HX.chatSlash.execute('/custom_test hello world', {});
var items = [
  { id: 't1', kind: 'tool', name: 'tracks_list', label: 'Reading the tracks', state: 'ok', ms: 40, rev: 1 },
  { id: 't2', kind: 'tool', name: 'track_get_info', label: 'Reading a track', state: 'ok', ms: 55, rev: 2 },
  { id: 't3', kind: 'tool', name: 'markers_list', label: 'Reading the markers', state: 'ok', ms: 30, rev: 3 },
  { id: 't4', kind: 'tool', name: 'track_set_mute', label: 'Muting Bass', state: 'ok', ms: 50, rev: 4 },
  { id: 't5', kind: 'tool', name: 'measure_mix', label: 'Measuring loudness', state: 'fail', ms: 20, rev: 5 },
];
var rows = HX.chat.buildDisplayRows(items);
print(JSON.stringify({ idleNames: idleNames, busyNames: busyNames, execRes: execRes, ranCustom: ranCustom, rowKinds: rows.map(function (r) { return r.kind; }), groupLen: rows[0].items.length }));
""")
        self.assertNotIn("stop", out["idleNames"])
        self.assertNotIn("clear-queue", out["idleNames"])
        self.assertIn("stop", out["busyNames"])
        self.assertIn("clear-queue", out["busyNames"])
        self.assertTrue(out["execRes"]["ok"])
        self.assertEqual(out["ranCustom"], "hello world")
        self.assertEqual(out["rowKinds"], ["tool-group", "tool", "tool"])
        self.assertEqual(out["groupLen"], 3)

    def test_dock_manager_edge_zones_and_persistence(self):
        out = _run_node(self, self._bundle("chat_dock.js") + r"""
var app = document.createElement('div');
app.dataset.view = 'arrange';
var col = document.createElement('div');
var root = document.createElement('section');
col.appendChild(root);
var floatState = false, botState = true;
HX.chatDock.attach({
  app: app, root: root, col: col, headEl: document.createElement('div'),
  setFloating: function (on) { floatState = !!on; app.classList.toggle('as-floating', floatState); },
  setBottomDock: function (on) { botState = !!on; app.classList.toggle('as-bottom-dock', botState); },
});
var zL = HX.chatDock.hitEdgeZone(20, 400);
var zR = HX.chatDock.hitEdgeZone(1420, 400);
var zB = HX.chatDock.hitEdgeZone(700, 860);
var zM = HX.chatDock.hitEdgeZone(700, 400);
HX.chatDock.setMode('right');
var modeRight = HX.chatDock.getMode();
var toggledFloat = HX.chatDock.toggleFloat();
var toggledBack = HX.chatDock.toggleFloat();
// Switch to review, dock left, switch back to arrange -> remembers right
app.dataset.view = 'review';
HX.S.ui.view = 'review';
HX.chatDock.setMode('left');
var modeReview = HX.chatDock.getMode();
HX.S.ui.view = 'arrange';
app.dataset.view = 'arrange';
HX.chatDock.restoreForView('arrange');
var restoredArrange = HX.chatDock.getMode();
print(JSON.stringify({ zones: [zL, zR, zB, zM], modeRight: modeRight, toggledFloat: toggledFloat, toggledBack: toggledBack, modeReview: modeReview, restoredArrange: restoredArrange, saved: JSON.parse(localStorage.getItem('hx.pref.asDockByKind')) }));
""")
        self.assertEqual(out["zones"], ["left", "right", "bottom", ""])
        self.assertEqual(out["modeRight"], "right")
        self.assertEqual(out["toggledFloat"], "float")
        self.assertEqual(out["toggledBack"], "right")
        self.assertEqual(out["modeReview"], "left")
        self.assertEqual(out["restoredArrange"], "right")
        self.assertEqual(out["saved"], {"daw": "right", "review": "left"})


@unittest.skipUnless(os.environ.get("HX_BROWSER_JOB") == "1", "Set HX_BROWSER_JOB=1 to run real Chrome Playwright checks")
class ChatCoreBrowserTests(unittest.TestCase):
    """End-to-end real Chrome tests: SSE sync across two pages, 1,000-item virtualization & speed,
    drag-to-float / snap-to-left/right/bottom / double-click / menu / keyboard / reload persistence,
    and visual screenshots for light/dark, 280px, 1440px, 2560px, 200% text, and all card types."""

    def setUp(self):
        from hypnomix.app import chat as CH, daw as DW, server as S
        from tests.test_daw_assistant import FakeEngine

        self.td = tempfile.TemporaryDirectory()
        self.e = FakeEngine()
        self.patches = [
            mock.patch.object(DW, "ENGINE", self.e),
            mock.patch.object(CH, "CONF", Path(self.td.name) / "ai.json"),
            mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": self.td.name, "HYPNOMIX_HOME": self.td.name + "/h"}),
        ]
        for p in self.patches:
            p.start()
        _isolate.fresh_chat()
        CH.update_settings({"provider": "ollama", "model": "demo-model"})

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), None)
        self.port = self.srv.server_address[1]
        self.srv.RequestHandlerClass = S.make_handler(self.port)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.port}"

        self.pw, self.browser = _browserjob.start_chrome()

    def tearDown(self):
        try:
            self.browser.close()
        finally:
            self.pw.stop()
        self.srv.shutdown()
        self.srv.server_close()
        _isolate.fresh_chat()
        for p in self.patches:
            p.stop()
        self.td.cleanup()

    def _open_daw(self, viewport=(1440, 900)):
        ctx = self.browser.new_context(viewport={"width": viewport[0], "height": viewport[1]})
        page = ctx.new_page()
        page.goto(self.base + "/daw/?demo=1", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_selector("#assistant", timeout=15000)
        page.wait_for_function("() => !!(window.HX && HX.chatDock && HX.chat && HX.chatCards && HX.chatSuggest && HX.enterDemo)", timeout=15000)
        page.evaluate("""() => {
          HX.enterDemo();
          const skip = Array.from(document.querySelectorAll('button')).find(b => /Skip setup|Not now/i.test(b.textContent || ''));
          if (skip) skip.click();
          document.querySelectorAll('#su-banner, .tour-nudge').forEach(el => { el.hidden = true; });
        }""")
        page.wait_for_timeout(200)
        return ctx, page

    def test_docking_drag_menu_keyboard_and_restart_in_real_chrome(self):
        ctx, page = self._open_daw((1440, 900))
        try:
            # Start in bottom dock -> switch via menu & keyboard & drag
            page.evaluate("() => { const app = document.getElementById('app'); app.classList.remove('dock-min', 'as-clip-hide', 'as-view-hide'); HX.chatDock.setMode('bottom'); }")
            self.assertEqual(page.evaluate("() => HX.chatDock.getMode()"), "bottom")

            # Drag header off bottom edge to middle -> floats without timeline error
            box = page.locator("#assistant .as-title-btn").bounding_box()
            self.assertIsNotNone(box)
            cx, cy = box["x"] + min(60, box["width"] * 0.5), box["y"] + box["height"] * 0.65
            hit = page.evaluate("([x,y]) => { const el = document.elementFromPoint(x, y); return el ? (el.tagName + '#' + el.id + '.' + el.className) : 'none'; }", [cx, cy])
            page.mouse.move(cx, cy)
            page.mouse.down()
            page.mouse.move(700, 360, steps=10)
            page.mouse.up()
            self.assertEqual(page.evaluate("() => HX.chatDock.getMode()"), "float", f"hit={hit} box={box}")
            self.assertTrue(page.evaluate("() => document.getElementById('app').classList.contains('as-floating')"))

            # Drag floating header to LEFT edge -> drop zone lights up, release snaps to left sidebar
            fbox = page.locator("#assistant .as-head").bounding_box()
            page.mouse.move(fbox["x"] + 80, fbox["y"] + 12)
            page.mouse.down()
            page.mouse.move(24, 420, steps=10)
            zone_cls = page.evaluate("() => (document.getElementById('hxDockDropZone') || {}).className || ''")
            self.assertIn("show", zone_cls)
            self.assertIn("zone-left", zone_cls)
            page.mouse.up()
            self.assertEqual(page.evaluate("() => HX.chatDock.getMode()"), "left")
            self.assertTrue(page.evaluate("() => document.getElementById('app').classList.contains('as-left-dock')"))

            # Check every view fits with left sidebar open
            for v in ("arrange", "session", "mixer", "review", "record", "dj", "looper", "remix"):
                page.evaluate("(v) => HX.setView(v)", v)
                dims = page.evaluate("() => { const m = document.getElementById('main').getBoundingClientRect(); const a = document.getElementById('assistant').getBoundingClientRect(); return { mw: m.width, mh: m.height, aw: a.width }; }")
                self.assertGreater(dims["mw"], 350, f"main too narrow in {v}: {dims}")
                self.assertGreater(dims["mh"], 180, f"main too short in {v}: {dims}")
            page.evaluate("() => HX.setView('arrange')")

            # Drag off left edge -> drag to RIGHT edge -> snaps to right sidebar
            lbox = page.locator("#assistant .as-head").bounding_box()
            page.mouse.move(lbox["x"] + 80, lbox["y"] + 14)
            page.mouse.down()
            page.mouse.move(1418, 420, steps=12)
            zone_r = page.evaluate("() => (document.getElementById('hxDockDropZone') || {}).className || ''")
            self.assertIn("zone-right", zone_r)
            page.mouse.up()
            self.assertEqual(page.evaluate("() => HX.chatDock.getMode()"), "right")

            # Double-click header toggles float <-> right dock
            rbox = page.locator("#assistant .as-title-btn").bounding_box()
            page.mouse.dblclick(rbox["x"] + min(40, rbox["width"] * 0.5), rbox["y"] + rbox["height"] * 0.6)
            self.assertEqual(page.evaluate("() => HX.chatDock.getMode()"), "float")
            fbox2 = page.locator("#assistant .as-title-btn").bounding_box()
            page.mouse.dblclick(fbox2["x"] + min(40, fbox2["width"] * 0.5), fbox2["y"] + fbox2["height"] * 0.6)
            self.assertEqual(page.evaluate("() => HX.chatDock.getMode()"), "right")

            # Keyboard Alt+Shift+F floats, window shrink clamps floating window inside viewport
            page.keyboard.press("Alt+Shift+F")
            self.assertEqual(page.evaluate("() => HX.chatDock.getMode()"), "float")
            page.set_viewport_size({"width": 900, "height": 620})
            page.wait_for_timeout(120)
            clamped = page.evaluate("() => { const r = document.getElementById('assistant').getBoundingClientRect(); return { x: r.left, y: r.top, right: r.right, bottom: r.bottom, vw: window.innerWidth, vh: window.innerHeight }; }")
            self.assertGreaterEqual(clamped["x"], 0)
            self.assertLessEqual(clamped["right"], clamped["vw"] + 2)
            self.assertLessEqual(clamped["bottom"], clamped["vh"] + 2)

            # Switch to right dock and verify persistence across full page reload
            page.set_viewport_size({"width": 1440, "height": 900})
            page.evaluate("() => HX.chatDock.setMode('right')")
            page.reload(wait_until="domcontentloaded", timeout=30000)
            page.wait_for_function("() => !!(window.HX && HX.chatDock && HX.enterDemo)", timeout=15000)
            page.evaluate("() => HX.enterDemo()")
            page.wait_for_timeout(200)
            self.assertEqual(page.evaluate("() => HX.chatDock.getMode()"), "right")
        finally:
            ctx.close()

    def test_the_end_of_an_answer_is_in_sight_and_the_chat_knows_at_once_that_it_ended(self):
        """2.3.0 walk: in the low chat at the bottom the suggestions pushed the answer out of sight; the stream said the
        answer was finished, but Stop stayed until the next poll; and a suggestion stood there twice."""
        from tests import _chatfake as F
        words = [("sleep", 0.6)] + [f"Sentence {i} of a long answer, long enough to fill a line or two of the chat at the bottom. " for i in range(40)]
        patches = F.Script([words]).patches()
        for p in patches:
            p.start()
        ctx, page = self._open_daw((1440, 900))
        try:
            page.wait_for_function("() => !!(window.HX && HX.assistantHasAi && HX.assistantHasAi())", timeout=15000)
            page.evaluate("() => { document.getElementById('app').classList.remove('dock-min', 'as-clip-hide', 'as-view-hide'); HX.chatDock.setMode('bottom'); HX.setView('arrange'); }")
            # the poll while an answer is written comes a minute late here: only the stream can say that it ended
            page.evaluate("() => { const t = window.setTimeout; window.setTimeout = (f, ms, ...a) => t(f, ms === 700 ? 60000 : ms, ...a); }")
            box = page.locator("#assistant input[placeholder^='Ask, or']").first
            box.fill("tell me all of it")
            box.press("Enter")
            done = "() => [...document.querySelectorAll('#asBody .msg.ai')].some(m => m.textContent.includes('Sentence 39'))"
            page.wait_for_function(done, timeout=20000)
            page.wait_for_function("() => !![...document.querySelectorAll('#asBody .as-quick-prompts button')].length", timeout=20000)
            page.wait_for_timeout(300)
            r = page.evaluate("""() => {
              const b = document.getElementById('asBody'), v = b.getBoundingClientRect();
              const ans = [...b.querySelectorAll('.msg.ai')].filter(m => m.textContent.includes('Sentence 39')).pop().getBoundingClientRect();
              const names = [...b.querySelectorAll('.as-quick-prompts button, .as-next button')].map(x => x.textContent);
              return { low: v.height, end: ans.bottom - v.top, twice: names.filter((n, i) => names.indexOf(n) !== i) };
            }""")
            self.assertGreater(r["end"], 0, f"the answer is above the visible part: {r}")
            self.assertLessEqual(r["end"], r["low"] + 60, f"the end of the answer is below the visible part: {r}")
            self.assertEqual(r["twice"], [])
            # hidden and back (Review has a chat of its own): it stands where it was left
            page.evaluate("() => { document.getElementById('asBody').scrollTop = 40; }")
            page.wait_for_timeout(200)
            page.evaluate("() => { document.getElementById('assistant').style.display = 'none'; }")
            page.wait_for_timeout(200)
            page.evaluate("() => { document.getElementById('assistant').style.display = ''; }")
            page.wait_for_timeout(300)
            self.assertAlmostEqual(page.evaluate("() => document.getElementById('asBody').scrollTop"), 40, delta=5)
        finally:
            ctx.close()
            for p in patches:
                p.stop()

    def test_typing_editing_and_taking_back_a_message_in_the_low_chat(self):
        """2.3.0 walk, in the chat at the bottom: the first commands of the list were cut off (Enter ran one nobody saw), and it
        stayed open over the chat once the field was empty again; a message being edited lost its text when anything new
        arrived; and a queued message taken back with the up arrow was sent all the same."""
        from hypnomix.app import chat as CH
        from tests import _chatfake as F
        go = threading.Event()
        patches = F.Script([[("wait", go), "First answer."], ["Second answer."]]).patches()
        for p in patches:
            p.start()
        ctx, page = self._open_daw((1440, 900))
        try:
            page.wait_for_function("() => !!(window.HX && HX.assistantHasAi && HX.assistantHasAi())", timeout=15000)
            page.evaluate("() => { document.getElementById('app').classList.remove('dock-min', 'as-clip-hide', 'as-view-hide'); HX.chatDock.setMode('bottom'); HX.setView('arrange'); }")
            box = page.locator("#assistant input[placeholder^='Ask, or']").first
            box.fill("t")
            seen = page.evaluate("""() => { const on = document.querySelector('#assistant .palette .pal-item.on'), r = on.getBoundingClientRect();
              return on.contains(document.elementFromPoint(r.left + 40, r.top + r.height / 2)); }""")
            self.assertTrue(seen, "the line that Enter runs is not in sight")
            box.fill("")
            self.assertFalse(page.locator("#assistant .palette").is_visible())

            def said(kind):
                return [x["text"] for x in CH.state()["items"] if x["kind"] == kind]

            def waits(want):
                end = time.time() + 10
                while time.time() < end and [q["text"] for q in CH.state()["queue"]["items"]] != want:
                    page.wait_for_timeout(50)
                self.assertEqual([q["text"] for q in CH.state()["queue"]["items"]], want)

            for text in ("first", "second", "third"):
                box.fill(text)
                box.press("Enter")
                page.wait_for_timeout(300)
            waits(["second", "third"])
            box.press("ArrowUp")
            self.assertEqual(box.input_value(), "third")
            waits(["second"])
            box.fill("")
            page.locator(".as-queued button", has_text="Edit").click()
            page.keyboard.type(" and more")
            page.evaluate("() => { HX.setView('mixer'); HX.setView('arrange'); }")
            page.locator("#assistant button[title^='Assistant menu']").focus()
            page.evaluate("() => HX.chat.sync(true)")
            page.wait_for_timeout(300)
            field = page.locator("#asBody input[aria-label='Edit queued message']")
            self.assertEqual(field.input_value(), "second and more")
            field.press("Enter")
            waits(["second and more"])
            go.set()
            page.wait_for_function("() => HX.chat.getState().items.some(i => i.text === 'Second answer.' && !i.live)", timeout=15000)
            self.assertEqual(said("user"), ["first", "second and more"])
        finally:
            go.set()
            ctx.close()
            for p in patches:
                p.stop()

    def test_what_a_yes_would_change_is_in_sight_in_every_dock(self):
        """2.3.0 walk: at the bottom only Approve was in sight and not what it approves; at the side the new value was cut off."""
        from tests import _chatfake as F
        patches = F.Script([[("call", "daw_track_set_fader_db", {"id": "149", "db": -6})], ["Left as it was."]]).patches()
        for p in patches:
            p.start()
        ctx, page = self._open_daw((1440, 900))
        look = """() => { const b = document.getElementById('asBody').getBoundingClientRect(), c = document.querySelector('#asBody .card'), q = c.getBoundingClientRect(),
          v = c.querySelector('td.after').getBoundingClientRect(), y = c.querySelector('[data-approve]').getBoundingClientRect();
          return { body: b.height, above: b.top - q.top, below: y.bottom - b.bottom, right: v.right - q.right }; }"""
        try:
            page.wait_for_function("() => !!(window.HX && HX.assistantHasAi && HX.assistantHasAi())", timeout=15000)
            page.evaluate("() => { document.getElementById('app').classList.remove('dock-min', 'as-clip-hide', 'as-view-hide'); document.getElementById('app').classList.add('bottom-min'); HX.chatDock.setMode('bottom'); HX.setView('arrange'); }")
            box = page.locator("#assistant input[placeholder^='Ask, or']").first
            box.fill("bass down")
            box.press("Enter")
            page.wait_for_selector("#asBody [data-approve]", timeout=15000)
            for dock in ("bottom", "right", "float"):
                page.evaluate("(m) => HX.chatDock.setMode(m)", dock)
                page.wait_for_timeout(500)
                r = page.evaluate(look)
                self.assertLessEqual(r["above"], 2, f"{dock}: the top of the card is out of sight: {r}")
                self.assertLessEqual(r["below"], 2, f"{dock}: Approve is out of sight: {r}")
                self.assertLessEqual(r["right"], 1, f"{dock}: the new value is cut off: {r}")
            page.evaluate("() => HX.chatDock.setMode('bottom')")
            page.wait_for_timeout(400)
            tall = page.evaluate(look)["body"]
            page.locator("#asBody .card button", has_text="Cancel").click()
            page.wait_for_function("() => !document.getElementById('app').classList.contains('as-asking')", timeout=15000)
            page.wait_for_timeout(500)
            self.assertLess(page.evaluate("() => document.getElementById('asBody').getBoundingClientRect().height"), tall)
        finally:
            ctx.close()
            for p in patches:
                p.stop()

    def test_hypnodaw_keeps_its_own_chat_and_its_first_page_beside_the_new_workspace(self):
        """The workspace belongs to the app without HypnoDAW: with it, / has no workspace, its Assistant tab still opens, and the
        dock shows a tool row as before, whatever the row now also carries."""
        from hypnomix.app import chat as CH, daw as DW
        with mock.patch.dict(DW.STATE, {"daw": True}):
            ctx, page = self._open_daw((1440, 900))
            try:
                CH.add_item(dict(kind="user", text="What songs are there?"))
                CH.add_item(dict(kind="tool", name="list_songs", text="Looks up your songs", label="Looked up your songs", state="ok", ms=12,
                                 detail="2 songs", progress="", input='{"q": "RAWINPUT"}', output="RAWOUTPUT"))
                CH.add_item(dict(kind="assistant", text="Two songs."))
                page.wait_for_function("() => /Two songs/.test(document.getElementById('assistant').textContent)", timeout=15000)
                text = page.evaluate("() => document.getElementById('assistant').textContent")
                self.assertNotIn("RAWINPUT", text)
                self.assertNotIn("RAWOUTPUT", text)
                self.assertFalse(page.evaluate("() => !!document.getElementById('ws') || document.documentElement.classList.contains('ws')"))

                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(self.base + "/#chat", wait_until="domcontentloaded", timeout=30000)
                page.wait_for_function("() => /Two songs/.test(document.body.innerText)", timeout=15000)
                self.assertIsNone(page.evaluate("() => (typeof WS === 'undefined' ? null : WS)"))
                self.assertFalse(page.evaluate("() => !!document.getElementById('ws') || document.documentElement.classList.contains('ws')"))
                self.assertEqual(errors, [])
            finally:
                ctx.close()

    def test_1000_items_virtualization_single_token_speed_and_visual_screenshots(self):
        shots_dir = os.environ.get("HX_CHAT_SHOTS_DIR", "")
        if shots_dir:
            Path(shots_dir).mkdir(parents=True, exist_ok=True)

        ctx, page = self._open_daw((1440, 900))
        try:
            # 1. Performance & virtualization on 1,000 items + single arriving token
            perf = page.evaluate("""() => {
              const host = document.createElement('div');
              host.id = 'hxPerfHost';
              host.style.cssText = 'position:fixed;inset:0;z-index:200;background:var(--bg0);';
              document.body.appendChild(host);
              const items = [];
              for (let i = 0; i < 999; i++) {
                items.push({ id: 'm' + i, rev: i + 1, kind: i % 2 === 0 ? 'user' : 'assistant', text: 'Message number ' + i + ' about track balance and clarity.' });
              }
              items.push({ id: 'live1', rev: 1000, kind: 'assistant', text: 'Streaming start', live: true });
              const t0 = performance.now();
              const handle = HX.chat.mount(host, { mode: 'full', header: 'Performance Check', localItems: items });
              const mountMs = performance.now() - t0;
              const m0 = handle.getMetrics();

              // Simulate a single arriving token on the live item
              items[items.length - 1] = { id: 'live1', rev: 1001, kind: 'assistant', text: 'Streaming start — next token', live: true };
              const t1 = performance.now();
              handle.refresh({ addedIds: [], changedIds: ['live1'], reset: false });
              const tokenMs = performance.now() - t1;
              const m1 = handle.getMetrics();

              // Scroll up and verify position is preserved when another token arrives
              const sc = host.querySelector('.hx-chat-scroll');
              sc.scrollTop = 1200;
              sc.dispatchEvent(new Event('scroll'));
              const t2 = performance.now();
              sc.scrollTop = 1800;
              sc.dispatchEvent(new Event('scroll'));
              const scrollMs = performance.now() - t2;
              const keptTop = sc.scrollTop;
              items[items.length - 1] = { id: 'live1', rev: 1002, kind: 'assistant', text: 'Streaming start — next token + more', live: true };
              handle.refresh({ addedIds: [], changedIds: ['live1'], reset: false });
              const afterTop = sc.scrollTop;
              const jumpVisible = !host.querySelector('.hx-jump-latest').hidden;

              handle.unmount();
              host.remove();
              return { mountMs, tokenMs, scrollMs, renderedNodes: m0.renderedNodes, totalRows: m0.totalRows, rendersBefore: m0.renders, rendersAfter: m1.renders, tokenUpdates: m1.tokenUpdates, keptTop, afterTop, jumpVisible };
            }""")
            self.assertEqual(perf["totalRows"], 1000)
            self.assertLess(perf["renderedNodes"], 90, f"expected virtualized window, got {perf['renderedNodes']}")
            self.assertEqual(perf["rendersBefore"], perf["rendersAfter"], "single arriving token redrew the whole list!")
            self.assertEqual(perf["tokenUpdates"], 1)
            self.assertLess(perf["tokenMs"], 25.0)
            self.assertAlmostEqual(perf["keptTop"], perf["afterTop"], delta=40)
            self.assertTrue(perf["jumpVisible"])
            print(f"\n[PERF 1000-item chat] mount={perf['mountMs']:.2f}ms rendered={perf['renderedNodes']}/1000 token={perf['tokenMs']:.2f}ms scroll={perf['scrollMs']:.2f}ms")

            # 2. Live SSE two-page sync test against real server + Fake Script
            from hypnomix.app import chat as CH
            from tests import _chatfake as F
            s = F.Script([[("think", "Checking the bass level."), "Here is ", "the live answer."]])
            patches = s.patches()
            for p in patches:
                p.start()
            try:
                ctx2, page2 = self._open_daw((1440, 900))
                try:
                    page.evaluate("() => HX.chat.sync(true)")
                    page2.evaluate("() => HX.chat.sync(true)")
                    page.evaluate("() => HX.chat.sendText('check bass', 'mixer')")
                    page.wait_for_function("() => HX.chat.getState().items.some(i => i.kind === 'assistant' && !i.live && i.text.includes('the live answer'))", timeout=15000)
                    page2.wait_for_function("() => HX.chat.getState().items.some(i => i.kind === 'assistant' && !i.live && i.text.includes('the live answer'))", timeout=15000)
                    t1 = page.evaluate("() => HX.chat.getState().items.map(i => i.kind + ':' + (i.text || ''))")
                    t2 = page2.evaluate("() => HX.chat.getState().items.map(i => i.kind + ':' + (i.text || ''))")
                    self.assertEqual(t1, t2)
                finally:
                    ctx2.close()
            finally:
                for p in patches:
                    p.stop()

            # 3. Capture visual verification screenshots if HX_CHAT_SHOTS_DIR is set
            if shots_dir:
                # Showcase all 6 cards + unknown card + thinking + tool rows + job chip + queued message
                showcase_js = """(modeName) => {
                  const old = document.getElementById('hxDemoFullHost');
                  if (old) old.remove();
                  const items = [
                    { id: 'u1', rev: 1, kind: 'user', text: 'Polish the chorus vocals and show me what to fix first.' },
                    { id: 'th1', rev: 2, kind: 'thinking', text: 'Measured the chorus at -11.4 LUFS. Lead vocal dips 2 dB behind the guitars at 2.8 kHz.', done: true, ms: 1800 },
                    { id: 'tl1', rev: 3, kind: 'tool', name: 'tracks_list', label: 'Reading the tracks', state: 'ok', ms: 42 },
                    { id: 'tl2', rev: 4, kind: 'tool', name: 'track_get_info', label: 'Reading Lead Vocal', state: 'ok', ms: 68 },
                    { id: 'tl3', rev: 5, kind: 'tool', name: 'daw_render_and_measure', label: 'Measuring loudness', state: 'ok', ms: 2150, detail: '-11.4 LUFS · -1.2 dBTP · 122 BPM' },
                    { id: 'a1', rev: 6, kind: 'assistant', text: 'I scanned the chorus. Here is the ranked fix list and an **A/B** for the vocal lift:' },
                    { id: 'k1', rev: 7, kind: 'card', card: 'choices', v: 1, title: 'How forward should the vocal sit?', state: 'open',
                      data: { question: 'How forward should the vocal sit?', options: [
                        { id: 'o1', label: 'Sitting in the band', why: 'Natural blend with guitars (+1.5 dB)', recommended: true },
                        { id: 'o2', label: 'Up front', why: 'Pop-forward lead (+3 dB, gentle dip at 2.8 kHz on guitars)' }
                      ], other: true }, actions: [] },
                    { id: 'k2', rev: 8, kind: 'card', card: 'ab', v: 1, title: 'Chorus vocal clarity', state: 'open',
                      data: { a: { label: 'Now', note: 'Original mix' }, b: { label: 'With fix', note: '+1.5 dB vocal, -1.8 dB guitar mask' }, matched: 'Level-matched', range: { from: 62, to: 94 } },
                      actions: [{ id: 'approve', label: 'Approve', style: 'primary' }, { id: 'skip', label: 'Skip', style: 'quiet' }, { id: 'change', label: 'Change it', style: 'quiet' }] },
                    { id: 'k3', rev: 9, kind: 'card', card: 'fixlist', v: 1, title: 'Ranked mix findings', state: 'open',
                      data: { rows: [
                        { id: 'r1', what: 'Guitar masks vocal at 2.8 kHz', where: 'Chorus · 1:02–1:34', sure: 'High', state: 'open' },
                        { id: 'r2', what: 'Sub bass rumble below 32 Hz', where: 'Bass · whole song', sure: 'Med', state: 'open' }
                      ] }, actions: [] },
                    { id: 'k4', rev: 10, kind: 'card', card: 'job', v: 1, title: 'Deep repair scan', state: 'open',
                      data: { job: 'j1', pct: 62, left: 44, state: 'run', note: 'Checking vocal comp edges' },
                      actions: [{ id: 'pause', label: 'Pause', style: 'quiet' }, { id: 'cancel', label: 'Cancel', style: 'danger' }] },
                    { id: 'k5', rev: 11, kind: 'card', card: 'file', v: 1, title: 'Reference_Master.wav', state: 'open',
                      data: { name: 'Reference_Master.wav', seconds: 214, peaks: [0.2,0.4,0.7,0.85,0.6,0.9,0.75,0.5,0.8,0.65,0.4,0.25], url: '/api/audio/demo.wav' },
                      actions: [{ id: 'ref', label: 'Use as reference', style: 'primary' }, { id: 'imp', label: 'Import as track', style: 'quiet' }] },
                    { id: 'k6', rev: 12, kind: 'card', card: 'slices', v: 1, title: 'Chorus drum loop slices', state: 'open',
                      data: { name: 'Drum_Break.wav', seconds: 4.0, peaks: [0.9,0.3,0.4,0.85,0.2,0.5,0.95,0.3,0.6,0.8,0.35,0.2], cuts: [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5], url: '/api/audio/break.wav' },
                      actions: [{ id: 'less', label: 'Fewer', style: 'quiet' }, { id: 'more', label: 'More', style: 'quiet' }, { id: 'go', label: 'Build sampler', style: 'primary' }] },
                    { id: 'k7', rev: 13, kind: 'card', card: 'unknown_future_card', v: 1, title: 'Fallback card preview', state: 'open',
                      data: {}, result: 'Plain button fallback works for any future card type.',
                      actions: [{ id: 'ok', label: 'Try action', style: 'primary' }] },
                  ];
                  if (modeName === 'full') {
                    const host = document.createElement('div');
                    host.id = 'hxDemoFullHost';
                    host.style.cssText = 'position:fixed;inset:0;z-index:220;background:var(--bg0);';
                    document.body.appendChild(host);
                    HX.chat.mount(host, {
                      mode: 'full', header: 'Guided Review · One Chat',
                      localItems: items, localBusy: false,
                      localJobs: [{ id: 'j1', label: 'Deep repair scan', pct: 62, state: 'run', pausable: true }],
                      localQueue: { items: [{ id: 'q1', text: 'Next, check the bridge harmony level' }], held: false },
                    });
                    return;
                  }
                  // Populate the Assistant panel itself for sidebar / bottom / floating shots
                  const bodyEl = document.getElementById('asBody');
                  if (bodyEl) {
                    HX.chat.mount(bodyEl, {
                      mode: 'panel', view: 'arrange', header: false, showInput: false,
                      localItems: items.slice(0, 9), localBusy: false,
                      localJobs: [{ id: 'j1', label: 'Deep repair scan', pct: 62, state: 'run', pausable: true }],
                      localQueue: { items: [{ id: 'q1', text: 'Next, check the bridge harmony level' }], held: false },
                    });
                  }
                }"""

                # Dark 1440: full chat with all 6 cards + unknown card
                page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                page.evaluate(showcase_js, "full")
                page.wait_for_timeout(150)
                page.screenshot(path=str(Path(shots_dir) / "chat-full-dark-1440.png"))

                # Light 1440: full chat with all cards
                page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")
                page.wait_for_timeout(120)
                page.screenshot(path=str(Path(shots_dir) / "chat-full-light-1440.png"))

                # Full 2560 wide + 200% text check
                page.set_viewport_size({"width": 2560, "height": 1440})
                page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; document.documentElement.style.fontSize = '200%'; }")
                page.wait_for_timeout(120)
                page.screenshot(path=str(Path(shots_dir) / "chat-full-dark-2560-200pct.png"))
                page.evaluate("() => { document.documentElement.style.fontSize = ''; }")

                # Back to 1440 for sidebar (left 280px), right sidebar, bottom dock, and floating
                page.set_viewport_size({"width": 1440, "height": 900})
                page.evaluate("() => { const o = document.getElementById('hxDemoFullHost'); if (o) o.remove(); }")
                page.evaluate(showcase_js, "panel")

                # Left narrow 280px sidebar
                page.evaluate("() => { HX.chatDock.setMode('left'); HX.chatDock.applySideW(280); }")
                page.wait_for_timeout(150)
                page.screenshot(path=str(Path(shots_dir) / "chat-sidebar-left-280.png"))

                # Right sidebar
                page.evaluate("() => { HX.chatDock.setMode('right'); HX.chatDock.applySideW(340); }")
                page.wait_for_timeout(150)
                page.screenshot(path=str(Path(shots_dir) / "chat-sidebar-right.png"))

                # Bottom dock (give comfortable height so messages + cards + tray are all clear)
                page.evaluate("() => { const app = document.getElementById('app'); app.style.setProperty('--as-solo-h', '360px'); HX.chatDock.setMode('bottom'); }")
                page.wait_for_timeout(150)
                page.screenshot(path=str(Path(shots_dir) / "chat-bottom.png"))

                # Floating window (show all cards inside the floating window too)
                page.evaluate("() => { HX.chatDock.setMode('float', { rect: { x: 880, y: 120, w: 460, h: 640 } }); }")
                page.wait_for_timeout(150)
                page.screenshot(path=str(Path(shots_dir) / "chat-floating.png"))
        finally:
            ctx.close()


if __name__ == "__main__":
    unittest.main()
