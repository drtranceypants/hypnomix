"""End-to-end runtime tests for the HypnoMix Studio Customization Suite & FL/REAPER Emulators."""

from __future__ import annotations

import json
import unittest

from tests.test_daw_shortcuts import JS_DIR, _DOM_HARNESS, _run_node
from tests._browserjob import needs_browser, skip_or_fail


def _harness() -> str:
    return (
        _DOM_HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR)))
        + r"""
(function () {
  const store = Object.create(null);
  window.localStorage = {
    getItem(k) { return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null; },
    setItem(k, v) { store[k] = String(v); },
    removeItem(k) { delete store[k]; },
  };
  ctx.localStorage = window.localStorage;
  document.documentElement.style = {
    _props: Object.create(null),
    setProperty(k, v) { this._props[k] = String(v); },
    removeProperty(k) { delete this._props[k]; },
    getPropertyValue(k) { return this._props[k] || ''; },
  };
  const app = document.createElement('div');
  app.id = 'app';
  const emuPop = document.createElement('div');
  emuPop.id = 'emulatorPop';
  emuPop.hidden = true;
  body.append(app, emuPop);
  document.querySelector = (s) => (s === '#app' ? app : s === '#emulatorPop' ? emuPop : null);
  document.querySelectorAll = () => [];
  document.readyState = 'complete';
})();
"""
    )


class TestCustomizationSuite(unittest.TestCase):
    def test_custom_theme_density_and_json_roundtrip(self) -> None:
        script = _harness() + r"""
load('util.js');
load('themes.js');
const T = window.HX.themes;
T.setTheme('midnight');
T.setDensity('compact');
T.applyCustomColors({ '--bg0': '#101218', '--acc': '#ff55aa', '--tx0': '#ffffff' }, true);
const exported = T.exportThemeJson();
T.setTheme('dark');
T.setDensity('default');
T.resetCustomColors();
const afterReset = {
  theme: T.getTheme(),
  density: T.getDensity(),
  bg0: document.documentElement.style.getPropertyValue('--bg0'),
};
const ok = T.importThemeJson(exported);
const afterImport = {
  ok,
  theme: T.getTheme(),
  density: T.getDensity(),
  bg0: document.documentElement.style.getPropertyValue('--bg0'),
  acc: document.documentElement.style.getPropertyValue('--acc'),
};
console.log(JSON.stringify({ afterReset, afterImport }));
"""
        res = _run_node(script)
        self.assertEqual(res["afterReset"]["theme"], "dark")
        self.assertEqual(res["afterReset"]["density"], "default")
        self.assertEqual(res["afterReset"]["bg0"], "")
        self.assertTrue(res["afterImport"]["ok"])
        self.assertEqual(res["afterImport"]["theme"], "midnight")
        self.assertEqual(res["afterImport"]["density"], "compact")
        self.assertEqual(res["afterImport"]["bg0"], "#101218")
        self.assertEqual(res["afterImport"]["acc"], "#ff55aa")

    def test_shortcut_rebind_conflict_detection_and_roundtrip(self) -> None:
        script = _harness() + r"""
load('util.js');
load('shortcuts.js');
const HX = window.HX;
const r1 = HX.rebindAction('loop', 'Mod+Shift+L', '⇧⌘L');
const matchedNew = HX.matchAction({ key: 'L', metaKey: true, shiftKey: true, altKey: false, ctrlKey: false }, 'loop');
const matchedOld = HX.matchAction({ key: 'L', metaKey: false, shiftKey: false, altKey: false, ctrlKey: false }, 'loop');
const conflictRes = HX.rebindAction('metronome', 'Space', 'Space');
const exported = HX.exportKeymapJson();
HX.resetAllCustomBinds();
const afterReset = HX.matchAction({ key: 'L', metaKey: true, shiftKey: true, altKey: false, ctrlKey: false }, 'loop');
const impOk = HX.importKeymapJson(exported);
const afterImport = HX.matchAction({ key: 'L', metaKey: true, shiftKey: true, altKey: false, ctrlKey: false }, 'loop');
console.log(JSON.stringify({ r1, matchedNew, matchedOld, conflictRes, afterReset, impOk, afterImport }));
"""
        res = _run_node(script)
        self.assertTrue(res["r1"]["ok"])
        self.assertTrue(res["matchedNew"])
        self.assertFalse(res["matchedOld"])
        self.assertEqual(res["conflictRes"]["conflict"], "play")
        self.assertFalse(res["afterReset"])
        self.assertTrue(res["impOk"])
        self.assertTrue(res["afterImport"])

    def test_custom_workspaces_and_track_header_fields(self) -> None:
        script = _harness() + r"""
load('util.js');
load('layout_mode.js');
const LM = window.HX.layoutMode;
let lastView = 'arrange';
window.HX.setView = (v) => { lastView = v; };
LM.setHeaderField('pan', false);
LM.setHeaderField('meter', false);
const saved = LM.saveWorkspace('Vocal Tracking');
LM.setHeaderField('pan', true);
LM.setHeaderField('meter', true);
const loaded = LM.loadWorkspace('Vocal Tracking');
const fieldsAfter = LM.getHeaderFields();
const listedBefore = LM.listWorkspaces().map((w) => w.name);
LM.deleteWorkspace('Vocal Tracking');
const listedAfter = LM.listWorkspaces().map((w) => w.name);
console.log(JSON.stringify({ saved: !!saved, loaded, fieldsAfter, listedBefore, listedAfter }));
"""
        res = _run_node(script)
        self.assertTrue(res["saved"])
        self.assertTrue(res["loaded"])
        self.assertFalse(res["fieldsAfter"]["pan"])
        self.assertFalse(res["fieldsAfter"]["meter"])
        self.assertTrue(res["fieldsAfter"]["number"])
        self.assertEqual(res["listedBefore"], ["Vocal Tracking"])
        self.assertEqual(res["listedAfter"], [])

    def test_live12_tuning_systems_and_scala_scl_parser(self) -> None:
        script = _harness() + r"""
load('util.js');
load('tuning_systems.js');
const T = window.HX.tuning;
const a4Std = Math.round(T.midiToHz(69) * 100) / 100;
T.setSystem('12-tet-432');
const a4_432 = Math.round(T.midiToHz(69) * 100) / 100;
T.setSystem('just-5');
const justFifthRatio = Math.round((T.midiToHz(67) / T.midiToHz(60)) * 10000) / 10000;
const scl = [
  '! test_pentatonic.scl',
  'Test 5-note Just Pentatonic',
  ' 5',
  '!',
  ' 9/8',
  ' 5/4',
  ' 3/2',
  ' 5/3',
  ' 2/1',
].join('\n');
const loaded = T.loadScl(scl, 'Just Penta');
const octRatio = Math.round((T.midiToHz(65) / T.midiToHz(60)) * 10000) / 10000;
console.log(JSON.stringify({
  presetCount: T.PRESETS.length,
  a4Std,
  a4_432,
  justFifthRatio,
  loadedCount: loaded ? loaded.cents.length : 0,
  octRatio,
  activeSys: T.getSystem(),
}));
"""
        res = _run_node(script)
        self.assertGreaterEqual(res["presetCount"], 13)
        self.assertAlmostEqual(res["a4Std"], 440.0, places=1)
        self.assertAlmostEqual(res["a4_432"], 432.0, places=1)
        self.assertAlmostEqual(res["justFifthRatio"], 1.5, places=3)
        self.assertEqual(res["loadedCount"], 5)
        self.assertAlmostEqual(res["octRatio"], 2.0, places=3)
        self.assertEqual(res["activeSys"], "custom")

    def test_clip_envelope_paste_preserves_zero_values(self) -> None:
        script = _harness() + r"""
load('util.js');
window.HX.S = {
  tracks: [{
    id: 't1',
    name: 'Lead',
    type: 'audio',
    devices: [{ name: 'Filter', params: [{ name: 'Mix', v: 0.5, min: 0, max: 1 }] }],
    clips: [
      { id: 'c1', name: 'Clip 1', start: 0, len: 4, envelopes: {
        'dev:0:0': { linked: true, lengthBeats: 4, shape: 's_curve', points: [{ beat: 0, value: 0 }, { beat: 2, value: 0.8 }, { beat: 4, value: 0 }] },
      } },
      { id: 'c2', name: 'Clip 2', start: 4, len: 4, envelopes: {} },
    ],
  }],
  ui: { trackId: 't1', clipId: 'c1', view: 'arrange' },
};
window.HX.track = (id) => window.HX.S.tracks.find((t) => t.id === id);
window.HX.findClip = (id) => {
  for (const t of window.HX.S.tracks) {
    const c = t.clips.find((x) => x.id === id);
    if (c) return { track: t, clip: c };
  }
  return null;
};
window.HX.emit = () => {};
window.HX.toast = () => {};
window.HX.commit = (_lbl, ops) => { (ops || []).forEach((op) => { if (window.HX.opHandlers && window.HX.opHandlers[op.param]) window.HX.opHandlers[op.param].apply(op, op.after); }); };
document.createElementNS = (_ns, tag) => {
  const el = document.createElement(tag);
  el.appendChild = (c) => { el.append(c); return c; };
  el.createSVGPoint = () => ({ x: 0, y: 0, matrixTransform: () => ({ x: 0, y: 0 }) });
  el.getScreenCTM = () => ({ inverse: () => ({}) });
  return el;
};
load('clip_envelopes.js');
const CE = window.HX.clipEnv;
const tr = window.HX.S.tracks[0];
const findNode = (root, pred) => {
  if (pred(root)) return root;
  for (const ch of (root.children || [])) {
    const f = findNode(ch, pred);
    if (f) return f;
  }
  return null;
};
const fire = (el, type) => ((el._listeners && el._listeners[type]) || []).forEach((fn) => fn({ type, target: el, stopPropagation() {}, preventDefault() {} }));
const box1 = document.createElement('div');
const sec1 = CE.mount(box1, tr, tr.clips[0]);
const sel1 = findNode(sec1, (el) => el.tagName === 'SELECT');
sel1.value = 'dev:0:0';
fire(sel1, 'change');
const copyBtn = findNode(sec1, (el) => el.classList && el.classList.contains('clip-env-copy'));
fire(copyBtn, 'click');
const box2 = document.createElement('div');
const sec2 = CE.mount(box2, tr, tr.clips[1]);
const sel2 = findNode(sec2, (el) => el.tagName === 'SELECT');
sel2.value = 'dev:0:0';
fire(sel2, 'change');
const pasteBtn = findNode(sec2, (el) => el.classList && el.classList.contains('clip-env-paste'));
fire(pasteBtn, 'click');
const pasted = CE.get(tr.clips[1], 'dev:0:0');
console.log(JSON.stringify({
  values: pasted.points.map((p) => p.value),
  shape: pasted.shape,
  linked: pasted.linked,
}));
"""
        res = _run_node(script)
        self.assertEqual(res["values"], [0, 0.8, 0])
        self.assertEqual(res["shape"], "s_curve")
        self.assertTrue(res["linked"])

    def test_reaper_lock_hotkey_toggles_item_lock(self) -> None:
        script = _harness() + r"""
load('util.js');
const events = {};
const toolState = { reaperLock: false };
window.HX.on = (ev, fn) => { (events[ev] = events[ev] || []).push(fn); return () => {}; };
window.HX.emit = (ev, a) => (events[ev] || []).forEach((fn) => fn(a));
window.HX.S = { tracks: [], ui: { view: 'arrange' } };
window.HX.modalOpen = () => false;
window.HX.noEngineScreen = () => false;
window.HX.toast = () => {};
window.HX.emulator = {
  get: () => 'reaper',
  set: () => {},
  getToolState: () => toolState,
  setToolState: (p) => Object.assign(toolState, p),
};
load('emulator_behaviors.js');
const EB = window.HX.emulatorBehaviors;
const beforeLock = !!toolState.reaperLock;
const handledLock = EB.handleKey({ key: 'l', code: 'KeyL', metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, target: { tagName: 'BODY' }, preventDefault() {}, stopPropagation() {} });
const afterLock = !!toolState.reaperLock;
const splitWhileLocked = EB.handleKey({ key: 's', code: 'KeyS', metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, target: { tagName: 'BODY' }, preventDefault() {}, stopPropagation() {} });
const lastAction = EB.getLastAction();
console.log(JSON.stringify({ beforeLock, handledLock, afterLock, splitWhileLocked, lastAction }));
"""
        res = _run_node(script)
        self.assertFalse(res["beforeLock"])
        self.assertTrue(res["handledLock"])
        self.assertTrue(res["afterLock"])
        self.assertTrue(res["splitWhileLocked"])
        self.assertEqual(res["lastAction"], "reaper:locked")

    def test_master_strip_mono_dim_and_custom_dim_db(self) -> None:
        script = _harness() + r"""
load('util.js');
const events = {};
window.HX.on = (ev, fn) => { (events[ev] = events[ev] || []).push(fn); return () => {}; };
window.HX.emit = (ev, a) => (events[ev] || []).forEach((fn) => fn(a));
window.HX.S = {
  session: { master: { id: 'master', name: 'Master', isMaster: true, faderDb: -2.0 } },
  tracks: [],
  ui: { view: 'mixer', monDim: false, monMono: false },
};
let lastFader = -2.0;
window.HX.live = (op, v) => { if (op && op.param === 'fader') { lastFader = v; window.HX.S.session.master.faderDb = v; } };
window.HX.info = () => {};
load('cue_monitor.js');
window.HX.cueMon.setDimDb(-18);
const sec = window.HX.cueMon.renderMasterSection(window.HX.S.session.master);
const hasMono = !!(sec._refs && sec._refs.monoBtn && sec._refs.monoBtn.id === 'btnMasterMono');
const hasDim = !!(sec._refs && sec._refs.dimBtn && sec._refs.dimBtn.id === 'btnMasterDim');
await window.HX.cueMon.setMono(true);
const monoActive = sec._refs.monoBtn.classList.contains('on');
const dimTitle = sec._refs.dimBtn.getAttribute('title');
console.log(JSON.stringify({ hasMono, hasDim, monoActive, dimTitle, dimDb: window.HX.cueMon.getState().dimDb }));
"""
        # Wrap in async IIFE because setMono is async
        script = script.replace("load('util.js');", "(async () => {\nload('util.js');") + "\n})();\n"
        res = _run_node(script)
        self.assertTrue(res["hasMono"])
        self.assertTrue(res["hasDim"])
        self.assertTrue(res["monoActive"])
        self.assertEqual(res["dimDb"], -18)
        self.assertIn("-18 dB", res["dimTitle"])

    def test_universal_command_palette_fuzzy_search_and_execution(self) -> None:
        script = _harness() + r"""
load('util.js');
let switchedEmu = null;
let selectedTrack = null;
window.HX.S = {
  session: {
    tracks: [
      { id: 't1', name: 'Lead Vocal', kind: 'audio' },
      { id: 't2', name: 'Acid Bass', kind: 'midi' },
    ],
    locators: [{ id: 'loc1', name: 'Chorus 1', beat: 32 }],
  },
  ui: { view: 'arrange', trackId: 't1' },
};
window.HX.emulator = { set: (id) => { switchedEmu = id; } };
window.HX.select = (id) => { selectedTrack = id; };
load('command_palette.js');
const CP = window.HX.commandPalette;
const flMatches = CP.search('fl-style');
const flTopId = flMatches.length ? flMatches[0].id : null;
const ranFl = CP.run('emu:fl');
const trackMatches = CP.search('acid bass');
const trackTopId = trackMatches.length ? trackMatches[0].id : null;
const ranTrack = CP.run('track:t2');
const recents = CP.search('').slice(0, 2).map((x) => x.id);
console.log(JSON.stringify({ flTopId, ranFl, switchedEmu, trackTopId, ranTrack, selectedTrack, recents }));
"""
        res = _run_node(script)
        self.assertEqual(res["flTopId"], "emu:fl")
        self.assertTrue(res["ranFl"])
        self.assertEqual(res["switchedEmu"], "fl")
        self.assertEqual(res["trackTopId"], "track:t2")
        self.assertTrue(res["ranTrack"])
        self.assertEqual(res["selectedTrack"], "t2")
        self.assertEqual(res["recents"][0], "track:t2")
        self.assertEqual(res["recents"][1], "emu:fl")

    def test_command_palette_tuning_popover_hittest_in_real_browser(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            skip_or_fail("Playwright is not installed")
        import functools
        import http.server
        import threading

        class _Quiet(http.server.SimpleHTTPRequestHandler):
            protocol_version = "HTTP/1.1"   # keep connections open: the page loads dozens of files

            def log_message(self, *args) -> None:
                pass

        # threaded: Chromium opens spare connections, and with a one-at-a-time server some of the page's scripts
        # did not load on GitHub's Windows runner (HX.layoutMode, HX.setView or HX.emulator never appeared)
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(JS_DIR.parent)))
        port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as p:
                try:
                    browser = p.chromium.launch(channel="chrome", headless=True)
                except Exception:
                    browser = p.chromium.launch(headless=True)
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.goto(f"http://127.0.0.1:{port}/index.html", wait_until="domcontentloaded", timeout=30000)
                page.wait_for_function(
                    # HX.layoutMode too: layout_mode.js is one of the page's last scripts, after the ones that load the session
                    "() => window.HX && HX.commandPalette && HX.openSongKeyPopover && HX.layoutMode && HX.S && HX.S.session && HX.S.session.tracks.length > 0",
                    timeout=20000,
                )
                page.wait_for_timeout(250)
                for mode in ("advanced", "simple"):
                    page.evaluate(f"() => HX.layoutMode.set('{mode}')")
                    page.wait_for_timeout(120)
                    info = page.evaluate("""() => {
                        HX.commandPalette.run('act:tuning');
                        const pop = document.getElementById('songKeyPop');
                        const r = pop ? pop.getBoundingClientRect() : null;
                        const cx = r ? Math.round(r.left + r.width / 2) : -1;
                        const cy = r ? Math.round(r.top + Math.min(40, r.height / 2)) : -1;
                        const hiddenAfterOpen = pop ? pop.hidden : null;
                        const hit = (cx >= 0 && cy >= 0) ? document.elementFromPoint(cx, cy) : null;
                        const hitInside = !!(hit && pop && (hit === pop || pop.contains(hit)));
                        const parentTag = pop && pop.parentElement ? pop.parentElement.tagName : null;

                        // Click root key 'D', scale 'Major', and update A4 tuning inside portaled popover
                        const rootBtn = Array.from(pop.querySelectorAll('.sk-root-btn')).find(b => b.textContent.trim() === 'D');
                        if (rootBtn) rootBtn.click();
                        const hiddenAfterRootClick = pop ? pop.hidden : null;
                        const scaleBtn = Array.from(pop.querySelectorAll('.sk-scale-btn')).find(b => /^Major$/i.test(b.textContent.trim()));
                        if (scaleBtn) scaleBtn.click();
                        const hiddenAfterScaleClick = pop ? pop.hidden : null;
                        const a4Inp = pop.querySelector('#songTuningA4');
                        if (a4Inp) {
                            a4Inp.value = '432';
                            a4Inp.dispatchEvent(new Event('change', { bubbles: true }));
                        }
                        const hiddenAfterA4 = pop ? pop.hidden : null;
                        const songKeyLabel = HX.getSongKey ? HX.getSongKey().label : null;
                        const a4Hz = HX.tuning ? HX.tuning.getReferenceA4() : null;

                        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
                        const restoredWrap = !!(pop && pop.parentElement && pop.parentElement.id === 'songKeyWrap');
                        return {
                            hiddenAfterOpen,
                            hiddenAfterRootClick,
                            hiddenAfterScaleClick,
                            hiddenAfterA4,
                            songKeyLabel,
                            a4Hz,
                            parentTag,
                            rect: r ? { left: Math.round(r.left), top: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height), bottom: Math.round(r.bottom) } : null,
                            hitTag: hit ? hit.tagName : null,
                            hitInside,
                            restoredWrap,
                            hiddenAfterEsc: pop ? pop.hidden : null,
                        };
                    }""")
                    self.assertFalse(info["hiddenAfterOpen"], f"{mode}: {info}")
                    self.assertFalse(info["hiddenAfterRootClick"], f"{mode}: clicking root closed #songKeyPop: {info}")
                    self.assertFalse(info["hiddenAfterScaleClick"], f"{mode}: clicking scale closed #songKeyPop: {info}")
                    self.assertFalse(info["hiddenAfterA4"], f"{mode}: changing A4 closed #songKeyPop: {info}")
                    self.assertEqual(info["songKeyLabel"], "D Major", f"{mode}: {info}")
                    self.assertEqual(info["a4Hz"], 432, f"{mode}: {info}")
                    self.assertEqual(info["parentTag"], "BODY", f"{mode}: {info}")
                    self.assertTrue(info["hitInside"], f"{mode}: elementFromPoint missed #songKeyPop: {info}")
                    self.assertGreater(info["rect"]["w"], 140, f"{mode}: {info}")
                    self.assertGreater(info["rect"]["h"], 100, f"{mode}: {info}")
                    self.assertGreaterEqual(info["rect"]["top"], 0, f"{mode}: {info}")
                    self.assertLessEqual(info["rect"]["bottom"], 900, f"{mode}: {info}")
                    self.assertTrue(info["hiddenAfterEsc"], f"{mode}: {info}")
                    self.assertTrue(info["restoredWrap"], f"{mode}: {info}")
                browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
