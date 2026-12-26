"""Tests for the v132 omniscient & action-capable Studio AI Assistant:
- hypnomix/app/studio_guide.py (feature registry, search_guide, strict UI_ACTIONS validation, system_prompt_guide)
- hypnomix/app/chat.py (studio_help & studio_ui_action tools, system prompt injection, ui_actions queue, preserved approval safety)
- hypnomix/app/daw/js/assistant.js (HX.executeAssistantUiAction + dedup, realPoll draining, offline help & action router,
  Simple Mode voice-first Talk to AI CTA + starter chips, Inline 2-step Free Google Gemini Setup Card + CLI quick-activate)
"""
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import tests._isolate as _isolate
from hypnomix.app import chat as CH, daw as DW, studio_guide as SG
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
ASSISTANT_JS = ROOT / "hypnomix" / "app" / "daw" / "js" / "assistant.js"
NODE = shutil.which("node")
HAVE_OPENAI = importlib.util.find_spec("openai") is not None


def _wait(cond, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class TestStudioGuide(unittest.TestCase):
    def test_feature_registry_covers_core_studio_capabilities(self):
        all_text = json.dumps(SG.STUDIO_FEATURES, ensure_ascii=False).lower()
        for expected in (
            "simple mode", "advanced mode", "gb-style", "logic-style", "pt-style", "ableton live",
            "voice mode", "read replies aloud", "new project", "open existing session",
            "scan local projects", ".m4a", ".mp3", ".wav", ".flac", ".band", ".logicx", ".als",
            ".rpp", ".dawproject", "hypnojam", "mrt3", "stem separation", "basic pitch",
            "audio-to-midi", "modular rack", "⌘8", "loop station", "⌘9", "dj mode", "⌘6",
            "control surface companion", "push 3", "⌥⇧p", "arranger", "auto scenes",
            "groove drummer", "midi track freeze", "clip editor", "mixer", "review",
            "⇧⌘r", "⌘,", "templates", "shortcuts", "tour", "setup", "wiki", "teacher",
            "store", "workshop",
        ):
            self.assertIn(expected, all_text, f"Missing Studio guide entry for {expected!r}")

    def test_search_guide_returns_exact_paths_and_shortcuts(self):
        exp = SG.search_guide("where is export?")
        self.assertIn("Export Audio", exp)
        self.assertIn("⇧⌘R", exp)
        self.assertIn("File -> Export", exp)

        stems = SG.search_guide("how do I split vocals and drums stems?")
        self.assertIn("AI Stem Separation", stems)

        emu = SG.search_guide("switch to GB-style layout")
        self.assertIn("DAW Emulator", emu)
        self.assertIn("⇧⌘E", emu)

        mod = SG.search_guide("modular rack")
        self.assertIn("Tools -> Modular Rack Plug-in", mod)
        self.assertNotIn("⌘8", mod.split("Remix Mode")[0])   # ⌘8 opens Remix Mode, not the Modular Rack

        remix = SG.search_guide("how do I make a remix of my song?")
        self.assertIn("Remix Mode", remix)
        self.assertIn("⌘8", remix)

        fallback = SG.search_guide("zzzz_nonexistent_widget_xyz")
        self.assertIn("Arrange (⌘1)", fallback)
        self.assertIn("Export Audio/Stems (⇧⌘R)", fallback)

    def test_validate_ui_action_accepts_every_allowlisted_action_and_aliases(self):
        cases = [
            ("set_view", {"view": "dj"}, "set_view", {"view": "dj"}),
            ("set_view", '{"view":"modular_rack"}', "set_view", {"view": "modular"}),
            ("set_view", {"view": "push3"}, "set_view", {"view": "controller"}),
            ("set_layout_mode", {"mode": "simple"}, "set_layout_mode", {"mode": "simple"}),
            ("set_layout_mode", {"mode": "pro"}, "set_layout_mode", {"mode": "advanced"}),
            ("set_emulator", {"emulator": "gb-style"}, "set_emulator", {"emulator": "gb"}),
            ("set_emulator", {"emulator": "live 12"}, "set_emulator", {"emulator": "ableton"}),
            ("set_emulator", {"emulator": "pt-style"}, "set_emulator", {"emulator": "pt"}),
            ("set_emulator", {"emulator": "logic-style"}, "set_emulator", {"emulator": "logic"}),
            ("set_emulator", {"emulator": "native"}, "set_emulator", {"emulator": "default"}),
            ("toggle_panel", {"panel": "library", "visible": True}, "toggle_panel", {"panel": "browser", "visible": True}),
            ("toggle_panel", {"panel": "devices"}, "toggle_panel", {"panel": "devices"}),
            ("open_dialog", {"dialog": "open_session"}, "open_dialog", {"dialog": "open_session"}),
            ("open_dialog", {"dialog": "new_set_dialog"}, "open_dialog", {"dialog": "new_set_dialog"}),
            ("open_dialog", {"dialog": "settings", "tab": "audio"}, "open_dialog", {"dialog": "settings", "tab": "audio"}),
            ("open_dialog", {"dialog": "hypnojam"}, "open_dialog", {"dialog": "hypnojam"}),
            ("open_dialog", {"dialog": "arranger"}, "open_dialog", {"dialog": "arranger"}),
            ("open_dialog", {"dialog": "groove_drummer"}, "open_dialog", {"dialog": "groove_drummer"}),
            ("voice", {"command": "speak_on"}, "voice", {"command": "speak_on"}),
            ("zoom", {"command": "fit"}, "zoom", {"command": "fit"}),
            ("set_theme", {"theme": "midnight", "scheme": "cyan"}, "set_theme", {"theme": "midnight", "scheme": "cyan"}),
            ("open_app_tab", {"tab": "workshop"}, "open_app_tab", {"tab": "workshop"}),
        ]
        for action, params, want_act, want_params in cases:
            res = SG.validate_ui_action(action, params)
            self.assertEqual(res["action"], want_act, (action, params))
            self.assertEqual(res["params"], want_params, (action, params))
            self.assertTrue(res["summary"])

    def test_validate_ui_action_rejects_mutating_session_and_transport_actions(self):
        mutating_cases = [
            ("history", {"command": "undo"}),
            ("history", {"command": "redo"}),
            ("transport", {"command": "record"}),
            ("transport", {"command": "play"}),
            ("transport", {"command": "stop"}),
            ("transport", {"command": "toggle_play"}),
            ("transport", {"command": "metronome"}),
            ("transport", {"command": "loop"}),
            ("transport", {"command": "follow"}),
            ("open_dialog", {"dialog": "new_project"}),
            ("open_dialog", {"dialog": "new"}),
            ("open_dialog", {"dialog": "stem_separate"}),
            ("open_dialog", {"dialog": "stem_separate", "mode": "6stem"}),
            ("open_dialog", {"dialog": "stems"}),
            ("open_dialog", {"dialog": "slice_midi"}),
            ("open_dialog", {"dialog": "slice_midi", "mode": "harmony"}),
            ("open_dialog", {"dialog": "basic_pitch"}),
            ("open_dialog", {"dialog": "auto_scenes"}),
            ("open_dialog", {"dialog": "autoscenes"}),
        ]
        for action, params in mutating_cases:
            with self.assertRaises(ValueError, msg=f"Must reject mutating action {(action, params)}"):
                SG.validate_ui_action(action, params)

    def test_validate_ui_action_rejects_arbitrary_js_and_invalid_inputs(self):
        bad_cases = [
            ("", {}),
            ("eval_js", {"code": "alert(1)"}),
            ("delete_all_tracks", {}),
            ("set_view", {"view": "javascript:alert(1)"}),
            ("set_view", {"view": "dj", "extra": "nope"}),
            ("set_layout_mode", {"mode": "hacker"}),
            ("set_emulator", {"emulator": "unknown_daw"}),
            ("toggle_panel", {"panel": "browser", "visible": "yes"}),
            ("open_dialog", {"dialog": "rm_rf"}),
            ("open_dialog", {"dialog": "settings", "tab": "<script>"}),
            ("transport", {"command": "format_disk"}),
            ("voice", {"command": "exec"}),
            ("history", {"command": "clear_all"}),
            ("zoom", {"command": "9999%"}),
            ("set_theme", {"theme": "url(evil)"}),
            ("open_app_tab", {"tab": "admin"}),
            ("set_view", "not json"),
            ("set_view", ["dj"]),
        ]
        for action, params in bad_cases:
            with self.assertRaises(ValueError, msg=f"Should reject {(action, params)}"):
                SG.validate_ui_action(action, params)

    def test_system_prompt_guide_is_compact_and_safe(self):
        g = SG.system_prompt_guide()
        self.assertGreater(len(g), 400)
        self.assertLess(len(g), 2600)
        self.assertIn("studio_help", g)
        self.assertIn("studio_ui_action", g)
        self.assertIn("Approve / Cancel", g)
        for forbidden in ("MPE", "mpe", "Ard" + "our", "Hypno" + "mix", "automation_", "tempo_", "follow_tempo"):
            self.assertNotIn(forbidden, g)


class TestChatStudioIntegration(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.patches = [
            mock.patch.object(CH, "CONF", Path(self.td.name) / "ai.json"),
            mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": self.td.name}),
        ]
        for p in self.patches:
            p.start()
        _isolate.fresh_chat()
        CH.CHAT["ui_actions"] = []

    def tearDown(self):
        CH.stop()
        _wait(lambda: not CH.state()["busy"], 5.0)
        _isolate.fresh_chat()
        CH.CHAT["ui_actions"] = []
        for p in self.patches:
            p.stop()
        self.td.cleanup()

    def test_system_prompt_and_tools_include_studio_guide_and_ui_actions(self):
        sp = CH.system_prompt()
        self.assertIn("HypnoDAW UI Guide & Direct Actions", sp)
        self.assertIn("studio_help", sp)
        self.assertIn("studio_ui_action", sp)
        # Outside Studio (Standalone main-app tab), studio_help is offered but studio_ui_action is hidden
        standalone_tools = CH.anthropic_tools()
        standalone_names = {t["name"] for t in standalone_tools}
        self.assertIn("studio_help", standalone_names)
        self.assertNotIn("studio_ui_action", standalone_names)
        # Inside Studio, both studio_help and studio_ui_action are offered with strict schemas
        studio_tools = CH.anthropic_tools(studio=True)
        names = {t["name"] for t in studio_tools}
        self.assertIn("studio_help", names)
        self.assertIn("studio_ui_action", names)
        for name in ("studio_help", "studio_ui_action"):
            t = next(x for x in studio_tools if x["name"] == name)
            self.assertTrue(t["strict"])
            self.assertFalse(t["input_schema"]["additionalProperties"])

    def test_studio_help_and_studio_ui_action_tools_execute_safely_and_queue_state(self):
        out_help = CH.tool("studio_help", {"query": "where is HypnoJam?"})
        self.assertIn("HypnoJam", out_help)
        self.assertIn("Create -> AI Jam Track", out_help)
        self.assertIsNone(CH.state()["pending"])

        out_act = CH.tool("studio_ui_action", {"action": "set_emulator", "params": '{"emulator":"gb"}'})
        data = json.loads(out_act)
        self.assertTrue(data["ok"])
        self.assertEqual(data["action"], "set_emulator")
        self.assertEqual(data["params"], {"emulator": "gb"})
        self.assertIsNone(CH.state()["pending"])

        queued = CH.state()["ui_actions"]
        self.assertEqual(len(queued), 1)
        self.assertEqual(queued[0]["id"], data["id"])
        self.assertEqual(queued[0]["action"], "set_emulator")
        self.assertEqual(queued[0]["params"], {"emulator": "gb"})

        # Mutating session/transport/job actions are rejected cleanly and never queued
        for act, prm in (
            ("history", '{"command":"undo"}'),
            ("history", '{"command":"redo"}'),
            ("transport", '{"command":"record"}'),
            ("transport", '{"command":"play"}'),
            ("open_dialog", '{"dialog":"new_project"}'),
            ("open_dialog", '{"dialog":"stem_separate"}'),
            ("open_dialog", '{"dialog":"slice_midi"}'),
            ("open_dialog", '{"dialog":"auto_scenes"}'),
            ("run_js", '{"js":"alert(1)"}'),
        ):
            bad = CH.tool("studio_ui_action", {"action": act, "params": prm})
            self.assertTrue(bad.startswith("error:"), f"Expected error for {(act, prm)}, got {bad!r}")
        self.assertEqual(len(CH.state()["ui_actions"]), 1)

        # Server-side acknowledgement clears executed actions so second tabs never replay them
        code, ack_res = CH.handle_post("/api/chat/ui-actions/ack", {"ids": [data["id"]]})
        self.assertEqual(code, 200)
        self.assertEqual(ack_res["removed"], 1)
        self.assertEqual(CH.state()["ui_actions"], [])

        # Existing Gemini key is preserved on restore_prev_key rollback
        CH.update_settings({"provider": "gemini", "key": "AIzaOldWorkingKey1111"})
        CH.update_settings({"provider": "gemini", "key": "AIzaBadReplacement2222"})
        CH.update_settings({"provider": "gemini", "restore_prev_key": True})
        self.assertEqual(CH.active("gemini")[4], "AIzaOldWorkingKey1111")

        CH.reset()
        self.assertEqual(CH.state()["ui_actions"], [])

    @unittest.skipUnless(HAVE_OPENAI, "requires openai extra")
    def test_live_llm_turn_can_call_studio_help_and_ui_action_without_breaking_engine_approval(self):
        from tests.test_daw_assistant import FakeEngine

        eng = FakeEngine()
        steps = iter([
            [("studio_help", {"query": "export"}), ("studio_ui_action", {"action": "open_dialog", "params": '{"dialog":"export"}'})],
            "I opened Export Audio / Stems (⇧⌘R) for you.",
        ])
        seen_tools = []

        class FakeOpenAI:
            def __init__(self, **kw):
                self.chat = types.SimpleNamespace(completions=self)

            def create(self, model, tools, messages):
                seen_tools.append([t["function"]["name"] for t in tools])
                step = next(steps, "done")
                if isinstance(step, str):
                    m = types.SimpleNamespace(content=step, tool_calls=None)
                else:
                    m = types.SimpleNamespace(
                        content="",
                        tool_calls=[
                            types.SimpleNamespace(
                                id=f"c{i}",
                                function=types.SimpleNamespace(name=n, arguments=json.dumps(a)),
                            )
                            for i, (n, a) in enumerate(step)
                        ],
                    )
                return types.SimpleNamespace(choices=[types.SimpleNamespace(message=m)])

        CH.update_settings({"provider": "ollama", "model": "m"})
        with mock.patch.object(DW, "ENGINE", eng), mock.patch("openai.OpenAI", FakeOpenAI):
            CH.send("open export please", view="arrange")
            self.assertTrue(_wait(lambda: not CH.state()["busy"], 8.0))

        self.assertIn("studio_help", seen_tools[0])
        self.assertIn("studio_ui_action", seen_tools[0])
        self.assertEqual(eng.writes(), [])
        queued = CH.state()["ui_actions"]
        self.assertEqual(len(queued), 1)
        self.assertEqual(queued[0]["action"], "open_dialog")
        self.assertEqual(queued[0]["params"], {"dialog": "export"})


@unittest.skipUnless(NODE, "node is required for assistant.js runtime tests")
class TestAssistantFrontendOmniscientAndQuickAi(unittest.TestCase):
    def _run_assistant_node(self, script_body):
        harness = r"""
const fs = require('fs');
const vm = require('vm');
const assistantCode = fs.readFileSync(process.argv[1], 'utf8');

function makeClassList(initial) {
  const set = new Set(initial || []);
  return {
    add: (...cs) => cs.forEach((c) => set.add(c)),
    remove: (...cs) => cs.forEach((c) => set.delete(c)),
    contains: (c) => set.has(c),
    toggle: (c, force) => {
      if (typeof force === 'boolean') { if (force) set.add(c); else set.delete(c); return force; }
      if (set.has(c)) { set.delete(c); return false; }
      set.add(c); return true;
    },
    list: () => Array.from(set),
  };
}

function makeEl(sel, attrs) {
  const parts = String(sel || 'div').split(/(?=[.#])/);
  let tag = 'div', id = '', cls = [];
  parts.forEach((p) => {
    if (!p) return;
    if (p[0] === '#') id = p.slice(1);
    else if (p[0] === '.') cls.push(p.slice(1));
    else tag = p;
  });
  const el = {
    tag, id, attrs: Object.assign({}, attrs || {}),
    classList: makeClassList(cls),
    style: Object.assign({}, (attrs && attrs.style) || {}),
    dataset: {},
    kids: [],
    listeners: {},
    value: (attrs && attrs.value) || '',
    checked: !!(attrs && attrs.checked),
    disabled: !!(attrs && attrs.disabled),
    hidden: !!(attrs && attrs.hidden),
    textContent: '',
    _innerHTML: '',
    get innerHTML() { return this._innerHTML; },
    set innerHTML(v) { this._innerHTML = String(v == null ? '' : v); if (!this._innerHTML) this.kids = []; },
    setAttribute(k, v) { this.attrs[k] = String(v); if (k === 'id') this.id = String(v); },
    getAttribute(k) { return this.attrs[k]; },
    addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); },
    removeEventListener() {},
    append(...items) {
      items.flat(Infinity).forEach((it) => { if (it != null && it !== false) this.kids.push(it); });
    },
    prepend(...items) {
      items.flat(Infinity).reverse().forEach((it) => { if (it != null && it !== false) this.kids.unshift(it); });
    },
    getBoundingClientRect() { return { left: 10, top: 10, width: 380, height: 320, bottom: 330 }; },
    querySelector(q) { return findAll(this, q)[0] || null; },
    querySelectorAll(q) { return findAll(this, q); },
    click() {
      if (this.attrs && typeof this.attrs.onclick === 'function') this.attrs.onclick({ stopPropagation() {}, preventDefault() {}, detail: 1 });
      (this.listeners.click || []).forEach((fn) => fn({ stopPropagation() {}, preventDefault() {}, detail: 1 }));
    },
    focus() {},
    select() {},
    blur() {},
    remove() {},
  };
  return el;
}

function matchSimple(node, q) {
  if (!node || typeof node !== 'object') return false;
  if (q[0] === '#') return node.id === q.slice(1);
  if (q[0] === '.') return node.classList && node.classList.contains(q.slice(1));
  return node.tag === q;
}

function findAll(root, q, out) {
  out = out || [];
  if (!root || typeof root !== 'object') return out;
  if (matchSimple(root, q)) out.push(root);
  (root.kids || []).forEach((k) => findAll(k, q, out));
  return out;
}

function textOf(node) {
  if (node == null || node === false) return '';
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  let t = '';
  if (node.attrs && node.attrs.html) t += String(node.attrs.html);
  if (node.textContent) t += String(node.textContent);
  if (node.kids && node.kids.length) t += node.kids.map(textOf).join(' ');
  return t;
}

const appEl = makeEl('div#app');
const dockEl = makeEl('div#assistant');
const sideCol = makeEl('div#sidecol');
sideCol.append(dockEl);
appEl.append(sideCol);

const calls = [];
const posts = [];
const store = new Map();
let chatStateMock = null;
let postHandler = null;

const HX = {
  S: {
    ui: { view: 'arrange', bottom: 'devices', clipId: 'c1' },
    session: {
      name: 'Demo Song',
      tempo: 120,
      tracks: [
        { id: 't1', name: 'Lead Vocal', faderDb: -2, sends: [{ index: 0, db: -12 }], devices: [], clips: [{ id: 'c1', name: 'Verse 1', kind: 'audio', gainDb: 0 }] },
      ],
      returns: [],
      snapshots: [],
    },
    history: [{ label: 'Volume edit' }],
    future: [{ label: 'Pan edit' }],
    log: [],
  },
  h(sel, attrs, ...children) {
    const el = makeEl(sel, attrs);
    el.append(...children);
    return el;
  },
  $: (s) => (s === '#app' ? appEl : s === '#assistant' ? dockEl : s === '#sidecol' ? sideCol : null),
  $$: (s, r) => findAll(r || appEl, s),
  esc: (s) => String(s == null ? '' : s),
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  on: () => {},
  emit: (ev, payload) => calls.push(['emit', ev, payload]),
  onEnd: () => {},
  toast: (m) => calls.push(['toast', m]),
  log: () => {},
  info: (m) => calls.push(['info', m]),
  prefs: { get: (k, d) => d, set: () => {} },
  mcp: { connected: false, call: () => Promise.resolve({}) },
  api: {
    inApp: true,
    get: (u) => Promise.resolve(typeof chatStateMock === 'function' ? chatStateMock(u) : (chatStateMock || { items: [], total: 0, busy: false, pending: null, ui_actions: [] })),
    post: (u, b) => {
      posts.push([u, b]);
      if (typeof postHandler === 'function') return postHandler(u, b);
      return Promise.resolve({ ok: true });
    },
  },
  arrange: { dirty: false, toggleFollow: () => { calls.push(['toggleFollow']); return true; } },
  allTracks: () => HX.S.session.tracks,
  track: (id) => HX.S.session.tracks.find((t) => t.id === id) || null,
  trackByName: (n) => HX.S.session.tracks.find((t) => t.name === n) || null,
  findClip: (id) => ({ track: HX.S.session.tracks[0], clip: HX.S.session.tracks[0].clips[0] }),
  fmtDb: (v) => String(v),
  bbtStr: () => '1.1.1',
  pos: () => 0,
  setView: (v) => { HX.S.ui.view = v; calls.push(['setView', v]); },
  openLooperView: () => { HX.S.ui.view = 'looper'; calls.push(['openLooperView']); },
  layoutMode: { _m: 'simple', get() { return this._m; }, set(m) { this._m = m; calls.push(['layoutMode.set', m]); } },
  emulator: { set: (e) => calls.push(['emulator.set', e]) },
  toggleBrowser: () => { appEl.classList.toggle('browser-min'); calls.push(['toggleBrowser']); },
  push3: { _open: false, isOpen() { return this._open; }, toggle() { this._open = !this._open; calls.push(['push3.toggle', this._open]); } },
  openExistingSessionDialog: () => calls.push(['openExistingSessionDialog']),
  startQuickNewProject: () => calls.push(['startQuickNewProject']),
  openNewSetDialog: () => calls.push(['openNewSetDialog']),
  importProject: (p) => calls.push(['importProject', p]),
  exportDialog: { open: () => calls.push(['exportDialog.open']) },
  settings: { open: (tab) => calls.push(['settings.open', tab || null]) },
  showHelp: () => calls.push(['showHelp']),
  templates: { openModal: () => calls.push(['templates.openModal']) },
  tour: { open: () => calls.push(['tour.open']) },
  openAppOverlay: (h) => calls.push(['openAppOverlay', h]),
  hypnoJam: { open: () => calls.push(['hypnoJam.open']) },
  stemSeparate: { separateClip: (t, c, m) => calls.push(['stemSeparate', m]) },
  sliceMidi: { sliceClip: (t, c, m) => calls.push(['sliceMidi.slice', m]), convertClip: (t, c, m) => calls.push(['sliceMidi.convert', m]) },
  arranger: { open: () => calls.push(['arranger.open']), defaultTrackIds: () => [], state: { rows: 8 } },
  openGrooveDrummer: () => calls.push(['openGrooveDrummer']),
  autoScenesRun: () => calls.push(['autoScenesRun']),
  themes: { openPopover: () => calls.push(['themes.openPopover']) },
  setTheme: (th) => calls.push(['setTheme', th]),
  setScheme: (sc) => calls.push(['setScheme', sc]),
  toggleTheme: () => calls.push(['toggleTheme']),
  play: () => calls.push(['play']),
  stop: () => calls.push(['stop']),
  toggle: () => calls.push(['toggle']),
  toggleRec: () => calls.push(['toggleRec']),
  toggleMetro: () => calls.push(['toggleMetro']),
  toggleLoop: () => calls.push(['toggleLoop']),
  undo: () => calls.push(['undo']),
  redo: () => calls.push(['redo']),
  zoomBy: (f) => calls.push(['zoomBy', f]),
  setScale: (s) => calls.push(['setScale', s]),
  zoomFit: () => calls.push(['zoomFit']),
};

let voiceListening = false;
let voiceSpeak = false;
const HXVoice = {
  isListening: () => voiceListening,
  start: (cb) => { voiceListening = true; calls.push(['voice.start']); cb && cb.onStart && cb.onStart(); return true; },
  stop: () => { voiceListening = false; calls.push(['voice.stop']); },
  isSpeakEnabled: () => voiceSpeak,
  setSpeakEnabled: (on) => { voiceSpeak = !!on; calls.push(['voice.speakEnabled', voiceSpeak]); return voiceSpeak; },
  speak: (t) => calls.push(['voice.speak', t]),
};

const windowObj = {
  HX,
  HXVoice,
  navigator: { platform: 'MacIntel', userAgent: 'Macintosh' },
  localStorage: { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)) },
  addEventListener: () => {},
  removeEventListener: () => {},
  innerWidth: 1280,
  innerHeight: 800,
  openSetup: () => calls.push(['window.openSetup']),
};
const documentObj = {
  documentElement: { dataset: {} },
  createElementNS: (ns, t) => makeEl(t),
  createElement: (t) => makeEl(t),
  addEventListener: () => {},
  body: makeEl('body'),
};

const ctx = {
  window: windowObj,
  globalThis: windowObj,
  document: documentObj,
  navigator: windowObj.navigator,
  localStorage: windowObj.localStorage,
  HX,
  HXVoice,
  console,
  performance: { now: () => Date.now() },
  setTimeout: () => 1,
  clearTimeout: () => {},
  setInterval: () => 1,
  clearInterval: () => {},
  requestAnimationFrame: (fn) => fn(),
  Promise,
  JSON,
  Math,
  Date,
  RegExp,
  Array,
  Object,
  String,
  Number,
  Boolean,
  Set,
  Map,
  Error,
};
vm.runInNewContext(assistantCode, ctx);
HX.mountAssistant();
""" + "\n" + script_body

        r = subprocess.run(
            [NODE, "-e", harness, str(ASSISTANT_JS)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=_timeouts.scaled(25),
        )
        self.assertEqual(r.returncode, 0, f"Node failed:\nSTDOUT:\n{r.stdout}\nSTDERR:\n{r.stderr}")
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_execute_assistant_ui_action_covers_all_actions_and_deduplicates_by_id(self):
        out = self._run_assistant_node(r"""
const A = HX._assistant;
const actions = [
  { id: 'a1', action: 'set_view', params: { view: 'dj' }, summary: 'DJ' },
  { id: 'a1', action: 'set_view', params: { view: 'mixer' }, summary: 'DUP' },
  { id: 'a2', action: 'set_view', params: { view: 'looper' } },
  { id: 'a3', action: 'set_layout_mode', params: { mode: 'advanced' } },
  { id: 'a4', action: 'set_emulator', params: { emulator: 'gb' } },
  { id: 'a5', action: 'toggle_panel', params: { panel: 'browser', visible: false } },
  { id: 'a6', action: 'toggle_panel', params: { panel: 'push3', visible: true } },
  { id: 'a7', action: 'open_dialog', params: { dialog: 'open_session' } },
  { id: 'a8', action: 'open_dialog', params: { dialog: 'new_set_dialog' } },
  { id: 'a9', action: 'open_dialog', params: { dialog: 'export' } },
  { id: 'a10', action: 'open_dialog', params: { dialog: 'settings', tab: 'audio' } },
  { id: 'a11', action: 'open_dialog', params: { dialog: 'shortcuts' } },
  { id: 'a12', action: 'open_dialog', params: { dialog: 'templates' } },
  { id: 'a13', action: 'open_dialog', params: { dialog: 'tour' } },
  { id: 'a14', action: 'open_dialog', params: { dialog: 'setup' } },
  { id: 'a15', action: 'open_dialog', params: { dialog: 'hypnojam' } },
  { id: 'a18', action: 'open_dialog', params: { dialog: 'arranger' } },
  { id: 'a19', action: 'open_dialog', params: { dialog: 'groove_drummer' } },
  { id: 'a21', action: 'open_dialog', params: { dialog: 'theme' } },
  { id: 'a25', action: 'voice', params: { command: 'speak_on' } },
  { id: 'a26', action: 'voice', params: { command: 'start' } },
  { id: 'a29', action: 'zoom', params: { command: 'in' } },
  { id: 'a30', action: 'zoom', params: { command: 'fit' } },
  { id: 'a31', action: 'set_theme', params: { theme: 'midnight', scheme: 'cyan' } },
  { id: 'a32', action: 'open_app_tab', params: { tab: 'store' } },
];
const results = actions.map((x) => HX.executeAssistantUiAction(x));
const blocked = [
  HX.executeAssistantUiAction({ id: 'b1', action: 'history', params: { command: 'undo' } }),
  HX.executeAssistantUiAction({ id: 'b2', action: 'transport', params: { command: 'record' } }),
  HX.executeAssistantUiAction({ id: 'b3', action: 'open_dialog', params: { dialog: 'new_project' } }),
  HX.executeAssistantUiAction({ id: 'b4', action: 'open_dialog', params: { dialog: 'stem_separate' } }),
  HX.executeAssistantUiAction({ id: 'b5', action: 'open_dialog', params: { dialog: 'slice_midi' } }),
  HX.executeAssistantUiAction({ id: 'b6', action: 'open_dialog', params: { dialog: 'auto_scenes' } }),
];
console.log(JSON.stringify({
  secondSkipped: !!results[1].skipped,
  calls: calls.filter((c) => c[0] !== 'emit' && c[0] !== 'toast'),
  allOk: results.every((r) => r.ok),
  allBlockedRejected: blocked.every((r) => r.ok === false),
}));
""")
        self.assertTrue(out["allOk"])
        self.assertTrue(out["secondSkipped"])
        self.assertTrue(out["allBlockedRejected"])
        c = out["calls"]
        self.assertIn(["setView", "dj"], c)
        self.assertNotIn(["setView", "mixer"], c)  # deduped duplicate a1!
        self.assertIn(["openLooperView"], c)
        self.assertIn(["layoutMode.set", "advanced"], c)
        self.assertIn(["emulator.set", "gb"], c)
        self.assertIn(["toggleBrowser"], c)
        self.assertIn(["push3.toggle", True], c)
        self.assertIn(["openExistingSessionDialog"], c)
        self.assertIn(["openNewSetDialog"], c)
        self.assertNotIn(["startQuickNewProject"], c)
        self.assertIn(["exportDialog.open"], c)
        self.assertIn(["settings.open", "audio"], c)
        self.assertIn(["showHelp"], c)
        self.assertIn(["templates.openModal"], c)
        self.assertIn(["tour.open"], c)
        self.assertIn(["window.openSetup"], c)
        self.assertIn(["hypnoJam.open"], c)
        self.assertIn(["arranger.open"], c)
        self.assertIn(["openGrooveDrummer"], c)
        self.assertIn(["themes.openPopover"], c)
        self.assertIn(["voice.speakEnabled", True], c)
        self.assertIn(["voice.start"], c)
        self.assertIn(["zoomBy", 1.25], c)
        self.assertIn(["zoomFit"], c)
        self.assertIn(["setTheme", "midnight"], c)
        self.assertIn(["setScheme", "cyan"], c)
        self.assertIn(["openAppOverlay", "store"], c)
        for forbidden_call in (["undo"], ["toggleRec"], ["play"], ["stemSeparate", "4stem"], ["autoScenesRun"]):
            self.assertNotIn(forbidden_call, c)

    def test_a_real_song_with_no_ai_gets_no_demo_answers(self):
        """A new person's own song, no AI connected yet: the page answered "This is the scripted demo" and "written for the
        mock session's tracks", and "the drums are too loud" was "nothing to change"."""
        out = self._run_assistant_node(r"""
const A = HX._assistant;
const trk = (id, name) => ({ id, name, faderDb: 0, pan: 0, mute: false, solo: false, sends: [], devices: [], clips: [] });
const T4 = [trk('1', 'Drums'), trk('2', 'Bass'), trk('3', 'Lead Vocal'), trk('4', 'Rear Room')];
HX.S.session = { name: 'Mine', tracks: T4, returns: [], master: trk('m', 'Master') };
HX.allTracks = () => T4; HX.track = (id) => T4.find((t) => t.id === id); HX.fmtDb = String; HX.clamp = (v, a, b) => Math.min(b, Math.max(a, v));
HX.S.findings = []; HX.mcp.connected = true;
const ask = (q) => { const r = A.brain(q), op = r.card && r.card.ops[0]; return { say: r.say, chips: r.chips || [], op: op ? [op.trackId, op.param, op.after] : null }; };
const out = {};
['less reverb', 'add width', 'make a beat', 'the bass is too boomy', 'the drums are too loud', 'more bass', 'less bass please', 'make the vocal quieter',
 'the vocal is too quiet', 'less reverb on the vocal', 'set the bass to -6', 'connect an ai'].forEach((q) => { out[q] = ask(q); });
console.log(JSON.stringify(out));
""")
        for q, r in out.items():
            self.assertNotRegex(r["say"], "(?i)scripted|mock|demo", q)
        for q in ("less reverb", "add width", "make a beat", "the bass is too boomy", "less reverb on the vocal"):
            self.assertIn("No AI is connected yet", out[q]["say"], q)
            self.assertIn("Connect an AI", out[q]["chips"], q)
            self.assertIsNone(out[q]["op"], q)
        self.assertEqual(out["the drums are too loud"]["op"], ["1", "fader", -1.5])
        self.assertEqual(out["more bass"]["op"], ["2", "fader", 1.5])
        self.assertEqual(out["less bass please"]["op"], ["2", "fader", -1.5])
        self.assertEqual(out["make the vocal quieter"]["op"], ["3", "fader", -1.5])
        self.assertEqual(out["the vocal is too quiet"]["op"], ["3", "fader", 1.5])
        self.assertEqual(out["set the bass to -6"]["op"], ["2", "fader", -6])

    def test_without_an_ai_a_wish_is_answered_with_the_tool_that_needs_none(self):
        """"Can you add drums?" and "make a gentle remix" got the same line about connecting an AI, although the app has
        tools for both that need no AI. Every button is a phrase the page itself carries out."""
        out = self._run_assistant_node(r"""
const A = HX._assistant;
const trk = (id, name) => ({ id, name, faderDb: 0, pan: 0, mute: false, solo: false, sends: [], devices: [], clips: [] });
const T4 = [trk('1', 'Bass'), trk('2', 'Claps'), trk('3', 'Guitar'), trk('4', 'Vocal')];
HX.S.session = { name: 'Mine', tracks: T4, returns: [], master: trk('m', 'Master') };
HX.allTracks = () => T4; HX.track = (id) => T4.find((t) => t.id === id); HX.fmtDb = String; HX.clamp = (v, a, b) => Math.min(b, Math.max(a, v));
HX.S.findings = []; HX.mcp.connected = true;
const opened = [];
windowObj.openWhatItCanDo = () => opened.push('overview');
HX.studioTools = new Proxy({}, { get: (o, k) => (...a) => { opened.push(String(k)); return true; } });
const ask = (q) => { const r = A.brain(q); return { say: r.say, chips: r.chips || [], card: !!r.card }; };
const out = {};
['can you add drums?', 'please write a gentle drum part for my song', 'make a gentle remix', 'can you master my song?', 'make it sound better', 'put some reverb on the vocal',
 'how do I add drums?', 'mute the bass', 'turn the bass down'].forEach((q) => { out[q] = ask(q); });
out.overview = ask('what can you do?'); out.opened = opened.slice();
opened.length = 0; ask('Open Auto-Mix'); out.automix = opened.slice();
console.log(JSON.stringify(out));
""")
        for q, chip in (("can you add drums?", "Add drums to my groove"), ("please write a gentle drum part for my song", "Add drums to my groove"),
                        ("make a gentle remix", "Open Remix Mode"), ("can you master my song?", "Open Auto-Mix"), ("make it sound better", "Open Review"),
                        ("put some reverb on the vocal", "Show devices")):
            self.assertIn(chip, out[q]["chips"], q)
            self.assertIn("Connect an AI", out[q]["chips"], q)
            self.assertIn("without one", out[q]["say"], q)
            self.assertFalse(out[q]["card"], q)
        self.assertNotIn("without one", out["how do I add drums?"]["say"])       # a question gets the page's help
        self.assertTrue(out["mute the bass"]["card"])
        self.assertTrue(out["turn the bass down"]["card"])
        self.assertEqual(out["opened"], ["overview"])
        self.assertEqual(out["automix"], ["automixGenres"])

    def test_a_real_song_is_never_told_what_an_ai_heard_in_the_demo_song(self):
        """With the engine on, "what did the AI listener find" got three models' made-up notes about a "Verse 2 B" the song does not
        have, "summarize open findings" got a list of "undefined", and "approve" said it had approved what stayed open."""
        out = self._run_assistant_node(r"""
const A = HX._assistant;
const T1 = [{ id: '1', name: 'Vocal', faderDb: 0, pan: 0, mute: false, solo: false, sends: [], devices: [], clips: [] }];
HX.S.session = { name: 'Mine', tracks: T1, returns: [], master: { id: 'm', name: 'Master', devices: [] } };
HX.allTracks = () => T1; HX.track = (id) => T1.find((t) => t.id === id); HX.fmtDb = String;
HX.S.findings = [{ id: 'timing-1', at: 5, track: '1', status: 'open', sev: 'high' }];
HX.LISTENER_MODELS = [{ id: 'gemini-4-carbon', chip: 'Gemini 4 Carbon', report: () => ({ headline: 'x', notes: ['MADE UP'], priority: '' }) }];
const touched = [];
HX.reviewApi = new Proxy({}, { get: (o, k) => () => { touched.push(String(k)); return 1; } });
HX.mcp.connected = true;
const out = {};
['what did the AI listener find', 'run hybrid listener', 'summarize open findings', 'approve all high-priority findings', 'apply approved findings', 'focus finding #1'].forEach((q) => { const r = A.brain(q); out[q] = [r.say, r.chips]; });
HX.mcp.connected = false;
const demo = A.brain('what did the AI listener find').say;
console.log(JSON.stringify({ out, touched, demo }));
""")
        for q, (say, chips) in out["out"].items():
            self.assertIn("<b>Review</b>", say, q)
            self.assertIn("Open Review", chips, q)
            self.assertNotRegex(say, "MADE UP|undefined|Approved <b>|Gemini", q)
        self.assertEqual(out["touched"], [])
        self.assertIn("No Listener is set up", out["demo"])                      # nor is it in the demo: nothing heard that song either
        self.assertNotIn("MADE UP", out["demo"])

    def test_opening_a_song_does_not_speak_of_a_demo_song_nobody_opened(self):
        code = (Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw" / "js" / "assistant.js").read_text(encoding="utf-8")
        self.assertNotIn("cards of the demo song", code)
        self.assertIn("'Your song is open now.' + (closed ?", code)

    def test_offline_help_and_action_router_and_simple_mode_voice_ux(self):
        out = self._run_assistant_node(r"""
const A = HX._assistant;
const helpExport = A.brain('Where is Export?');
const helpStems = A.brain('How do I separate stems?');
const cmdSimple = A.brain('Switch to Advanced mode');
const cmdGb = A.brain('Switch to GB-style');
const cmdDj = A.brain('Open DJ Mode');
const cmdOpen = A.brain('Open existing session');
const cmdNew = A.brain('New project');
const cmdReadAloud = A.brain('Turn on read aloud');
const talkCta = findAll(dockEl, '#asTalkCta')[0];
const chips = findAll(dockEl, '.chip-btn').map((b) => textOf(b).trim());
talkCta.click();
console.log(JSON.stringify({
  helpExport: helpExport.say,
  helpStems: helpStems.say,
  cmdSimple: cmdSimple.say,
  cmdGb: cmdGb.say,
  cmdDj: cmdDj.say,
  cmdOpen: cmdOpen.say,
  cmdNew: cmdNew.say,
  cmdReadAloud: cmdReadAloud.say,
  hasTalkCta: !!talkCta,
  talkCtaText: textOf(talkCta),
  chips,
  calls: calls.filter((c) => c[0] !== 'emit' && c[0] !== 'toast'),
}));
""")
        self.assertIn("Export Audio", out["helpExport"])
        self.assertIn("⇧⌘R", out["helpExport"])
        self.assertIn("AI Stem Separation", out["helpStems"])
        self.assertIn("Advanced Mode", out["cmdSimple"])
        self.assertIn("GB-style", out["cmdGb"])
        self.assertIn("DJ Mode", out["cmdDj"])
        self.assertIn("Open Existing Session", out["cmdOpen"])
        self.assertIn("New Project", out["cmdNew"])
        self.assertIn("Read Replies Aloud on", out["cmdReadAloud"])
        self.assertTrue(out["hasTalkCta"])
        self.assertIn("Talk to AI", out["talkCtaText"])
        self.assertIn("New project", out["chips"])
        self.assertIn("Open existing session", out["chips"])
        self.assertIn("Switch to GB-style", out["chips"])
        self.assertIn("Where is Export?", out["chips"])
        self.assertIn("Open DJ Mode", out["chips"])
        self.assertIn(["voice.start"], out["calls"])

    def test_everyday_questions_are_answered_first(self):
        """"Where is the metronome?" had no answer at all."""
        out = self._run_assistant_node(r"""
const A = HX._assistant, out = {};
['Where is the metronome?', 'How do I turn on the click?', 'How do I change the tempo?', 'How do I add a track?', 'Where is undo?', 'How do I save my song?', 'Where is Export?',
 'How do I separate stems?'].forEach((q) => { out[q] = (A.brain(q) || {}).say; });
console.log(JSON.stringify(out));
""")
        for q, name in (("Where is the metronome?", "Metronome"), ("How do I turn on the click?", "Metronome"), ("How do I change the tempo?", "Tempo"),
                        ("How do I add a track?", "Add a Track"), ("Where is undo?", "Undo"), ("How do I save my song?", "Undo"),
                        ("Where is Export?", "Export Audio"), ("How do I separate stems?", "AI Stem Separation")):
            self.assertRegex(out[q] or "", "^<b>" + name, q)

    def test_inline_gemini_setup_card_save_error_scrub_and_cli_quick_activate(self):
        out = self._run_assistant_node(r"""
const A = HX._assistant;
const unconfState = {
  id: 'c1',
  busy: false,
  items: [],
  total: 0,
  pending: null,
  ui_actions: [{ id: 'old-action', action: 'set_view', params: { view: 'mixer' } }],
  settings: {
    provider: 'anthropic',
    providers: [
      { id: 'anthropic', label: 'Claude', model: 'claude-sonnet-5-5', key_hint: '', no_key: false },
      { id: 'gemini', label: 'Google Gemini', model: 'gemini-2.5-pro', key_hint: '', no_key: false },
      { id: 'cli', label: 'Installed AI CLI', model: 'claude', key_hint: '', no_key: true },
    ],
  },
  clis: [{ id: 'claude', name: 'Claude Code', executable: 'claude', available: true }],
};
const liveGeminiState = {
  id: 'c1',
  busy: false,
  items: [],
  total: 0,
  pending: null,
  ui_actions: [
    { id: 'old-action', action: 'set_view', params: { view: 'mixer' } },
    { id: 'new-action', action: 'set_view', params: { view: 'modular' } },
  ],
  settings: {
    provider: 'gemini',
    providers: [
      { id: 'anthropic', label: 'Claude', model: 'claude-sonnet-5-5', key_hint: '', no_key: false },
      { id: 'gemini', label: 'Google Gemini', model: 'gemini-flash-latest', key_hint: '…9999', no_key: false },
      { id: 'cli', label: 'Installed AI CLI', model: 'claude', key_hint: '', no_key: true },
    ],
  },
  clis: [{ id: 'claude', name: 'Claude Code', executable: 'claude', available: true }],
};
const liveCliState = Object.assign({}, unconfState, {
  settings: {
    provider: 'cli',
    providers: [
      { id: 'anthropic', label: 'Claude', model: 'claude-sonnet-5-5', key_hint: '', no_key: false },
      { id: 'gemini', label: 'Google Gemini', model: 'gemini-2.5-pro', key_hint: '', no_key: false },
      { id: 'cli', label: 'Installed AI CLI', model: 'claude', key_hint: '', no_key: true },
    ],
  },
});

(async () => {
  // 1. First poll detects unconfigured state and renders #asQuickAiCard + CLI quick button
  chatStateMock = () => unconfState;
  await A.realPoll(true);
  const card1 = findAll(dockEl, '#asQuickAiCard')[0];
  const cardText1 = textOf(card1);
  const link1 = findAll(card1, '#asQuickGeminiLink')[0];
  const cliBtn1 = findAll(card1, '#asQuickCliBtn')[0];
  const oldActionRanOnBoot = calls.some((c) => c[0] === 'setView' && c[1] === 'mixer');

  // 2. Bad key shows scrubbed error (never leaks raw secret) and rolls back with forget:true
  const badSecret = 'AIzaSyFakeBadSecretKey1234567890';
  postHandler = (u, b) => {
    if (u === '/api/chat/models') return Promise.reject(new Error('Google Gemini refused key ' + badSecret + '. Try again.'));
    return Promise.resolve({ ok: true });
  };
  const badOk = await A.submitQuickGeminiKey(badSecret, true);
  const errEl = findAll(dockEl, '#asQuickGeminiErr')[0];
  const errText = textOf(errEl);
  const leakedInDom = textOf(dockEl).indexOf(badSecret) >= 0;
  const leakedInStorage = Array.from(store.values()).join(' ').indexOf(badSecret) >= 0;
  const hadForgetRollback = posts.some((p) => p[0] === '/api/chat/settings' && p[1] && p[1].provider === 'gemini' && p[1].forget === true);

  // 3. Valid Gemini key saves ONLY to /api/chat/settings, tests via /api/chat/models, switches R.on=true, dismisses card, shows green confirmation, and drains new ui_actions!
  posts.length = 0;
  const goodSecret = 'AIzaSyGoodSecretKeyValue9999';
  postHandler = (u, b) => {
    if (u === '/api/chat/settings') { chatStateMock = () => liveGeminiState; return Promise.resolve(liveGeminiState.settings); }
    if (u === '/api/chat/models') return Promise.resolve({ models: ['gemini-flash-latest'] });
    return Promise.resolve({ ok: true });
  };
  const goodOk = await A.submitQuickGeminiKey(goodSecret, true);
  const cardAfterSave = findAll(dockEl, '#asQuickAiCard')[0] || null;
  const successBanner = findAll(dockEl, '#asQuickAiSuccess')[0] || null;
  const settingsPost = posts.find((p) => p[0] === '/api/chat/settings');
  const modelsPost = posts.find((p) => p[0] === '/api/chat/models');
  const keyOnlyInSettings = posts.every((p) => p[0] === '/api/chat/settings' || JSON.stringify(p[1]).indexOf(goodSecret) < 0);
  const newActionRan = calls.some((c) => c[0] === 'setView' && c[1] === 'modular');

  // 4. Reopen card when Gemini key is already saved: bad replacement uses restore_prev_key (never forget:true!)
  posts.length = 0;
  A.openQuickAiCard();
  const cardReopened = !!findAll(dockEl, '#asQuickAiCard')[0];
  postHandler = (u, b) => {
    if (u === '/api/chat/models') return Promise.reject(new Error('Refused replacement key'));
    return Promise.resolve({ ok: true });
  };
  const replaceBadOk = await A.submitQuickGeminiKey('AIzaSyBadReplacementKey9999', false);
  const hadRestorePrevKey = posts.some((p) => p[0] === '/api/chat/settings' && p[1] && p[1].provider === 'gemini' && p[1].restore_prev_key === true);
  const hadForgetOnReplace = posts.some((p) => p[0] === '/api/chat/settings' && p[1] && p[1].forget === true);

  // 5. Test 1-click CLI activation
  posts.length = 0;
  postHandler = (u, b) => {
    if (u === '/api/chat/settings') { chatStateMock = () => liveCliState; return Promise.resolve(liveCliState.settings); }
    if (u === '/api/chat/models') return Promise.resolve({ models: ['claude'] });
    return Promise.resolve({ ok: true });
  };
  const cliOk = await A.activateQuickCli({ id: 'claude', name: 'Claude Code' });
  const cliSettingsPost = posts.find((p) => p[0] === '/api/chat/settings');

  // 6. Skip for now dismisses cleanly
  A.openQuickAiCard();
  const skipBtn = findAll(dockEl, '#asQuickAiSkip')[0];
  skipBtn.click();
  const cardAfterSkip = findAll(dockEl, '#asQuickAiCard')[0] || null;

  console.log(JSON.stringify({
    hasCard1: !!card1,
    cardText1,
    linkHref: link1 && link1.attrs && link1.attrs.href,
    cliBtnText: textOf(cliBtn1),
    oldActionRanOnBoot,
    badOk,
    errText,
    leakedInDom,
    leakedInStorage,
    hadForgetRollback,
    goodOk,
    liveOn: HX.realAssistant.on,
    cardAfterSave: !!cardAfterSave,
    successText: textOf(successBanner),
    settingsProvider: settingsPost && settingsPost[1].provider,
    settingsModel: settingsPost && settingsPost[1].model,
    settingsListen: settingsPost && settingsPost[1].listen_provider,
    modelsTested: !!(modelsPost && modelsPost[1].provider === 'gemini'),
    keyOnlyInSettings,
    newActionRan,
    cardReopened,
    replaceBadOk,
    hadRestorePrevKey,
    hadForgetOnReplace,
    cliOk,
    cliSettingsPost: cliSettingsPost && cliSettingsPost[1],
    cardAfterSkip: !!cardAfterSkip,
  }));
})().catch((e) => { console.error(e); process.exit(1); });
""")
        self.assertTrue(out["hasCard1"])
        self.assertIn("Turn on Free AI (Google Gemini)", out["cardText1"])
        self.assertIn("Free · No card", out["cardText1"])
        self.assertEqual(out["linkHref"], "https://aistudio.google.com/apikey")
        self.assertIn("Or use installed Claude Code (no key needed)", out["cliBtnText"])
        self.assertFalse(out["oldActionRanOnBoot"])

        self.assertFalse(out["badOk"])
        self.assertIn("Google Gemini refused key", out["errText"])
        self.assertNotIn("AIzaSyFakeBadSecretKey", out["errText"])
        self.assertFalse(out["leakedInDom"])
        self.assertFalse(out["leakedInStorage"])
        self.assertTrue(out["hadForgetRollback"])

        self.assertTrue(out["goodOk"])
        self.assertTrue(out["liveOn"])
        self.assertFalse(out["cardAfterSave"])
        self.assertIn("Free Google Gemini AI is live!", out["successText"])
        self.assertEqual(out["settingsProvider"], "gemini")
        self.assertEqual(out["settingsModel"], "gemini-flash-latest")
        self.assertEqual(out["settingsListen"], "gemini")
        self.assertTrue(out["modelsTested"])
        self.assertTrue(out["keyOnlyInSettings"])
        self.assertTrue(out["newActionRan"])

        self.assertTrue(out["cardReopened"])
        self.assertFalse(out["replaceBadOk"])
        self.assertTrue(out["hadRestorePrevKey"])
        self.assertFalse(out["hadForgetOnReplace"])
        self.assertTrue(out["cliOk"])
        self.assertEqual(out["cliSettingsPost"], {"provider": "cli", "model": "claude"})
        self.assertFalse(out["cardAfterSkip"])

    def test_realpoll_non_array_items_guard_and_master_end_chain_ordering(self):
        out = self._run_assistant_node(r"""
const A = HX._assistant;
// Verify realPoll never throws when st.items is missing, null, or a non-array object
const malformedStates = [
  { id: 'c1', busy: false, total: 0, pending: null, settings: { provider: 'cli', providers: [{ id: 'cli', label: 'CLI', model: 'claude', no_key: true }] } },
  { id: 'c1', busy: false, items: null, total: 0, pending: null, settings: { provider: 'cli', providers: [{ id: 'cli', label: 'CLI', model: 'claude', no_key: true }] } },
  { id: 'c1', busy: false, items: { bad: true }, total: 0, pending: null, settings: { provider: 'cli', providers: [{ id: 'cli', label: 'CLI', model: 'claude', no_key: true }] } },
];
(async () => {
  for (const st of malformedStates) {
    chatStateMock = () => st;
    await A.realPoll(true);
    await A.realPoll(false);
  }
  console.log(JSON.stringify({ ok: true, itemsIsArray: Array.isArray(HX.realAssistant.items), len: HX.realAssistant.items.length }));
})().catch((e) => { console.error(e); process.exit(1); });
""")
        self.assertTrue(out["ok"])
        self.assertTrue(out["itemsIsArray"])
        self.assertEqual(out["len"], 0)

        live_js = (ROOT / "hypnomix" / "app" / "daw" / "js" / "live.js").read_text(encoding="utf-8")
        self.assertIn("L.isLimiterLike = function", live_js)
        self.assertIn("L.isMeterLike = function", live_js)
        self.assertIn("L.masterInsertTarget = function", live_js)
        # The old single "isEndMasterPlug" test (first match anywhere) was split; the behaviour
        # is covered in tests/test_w10_master_chain_order.py.


if __name__ == "__main__":
    unittest.main()
