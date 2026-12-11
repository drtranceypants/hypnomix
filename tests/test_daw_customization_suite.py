"""End-to-end runtime tests for the HypnoMix Studio Customization Suite & FL/REAPER Emulators."""

from __future__ import annotations

import json
import unittest

from tests.test_daw_shortcuts import JS_DIR, _DOM_HARNESS, _run_node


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


if __name__ == "__main__":
    unittest.main()
