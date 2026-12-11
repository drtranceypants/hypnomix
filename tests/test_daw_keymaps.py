"""Tests for HypnoMix Studio DAW keymap presets (HX.keymaps, HX.getKeymap/setKeymap, #keymapSel, localStorage persistence)."""
import json
import unittest
from pathlib import Path

from tests.test_daw_shortcuts import JS_DIR, _DOM_HARNESS, _run_node


_STORAGE_HARNESS = _DOM_HARNESS.replace(
    "localStorage: { getItem: () => null, setItem() {} },",
    "localStorage: { _m: {}, getItem(k) { return k in this._m ? this._m[k] : null; }, setItem(k, v) { this._m[k] = String(v); } },",
)


class DawKeymaps(unittest.TestCase):
    def test_default_is_ableton_and_all_seven_presets_define_canonical_actions(self):
        script = _STORAGE_HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
load('util.js');
load('shortcuts.js');
const HX = window.HX;
const ids = Object.keys(HX.keymaps);
const requiredActions = [
  'play', 'record', 'loop', 'metronome', 'split', 'mute', 'solo',
  'undo', 'redo', 'save', 'switchView', 'addAudioTrack', 'addMidiTrack',
  'rename', 'group', 'deleteClip', 'browser', 'help',
];
const missing = {};
const gbOptional = new Set(['switchView', 'group']);
for (const id of ids) {
  const miss = requiredActions.filter((a) => {
    if (id === 'gb' && gbOptional.has(a)) return false;
    return !HX.keymaps[id].actions[a] || !HX.keymaps[id].actions[a].binds.length;
  });
  if (miss.length) missing[id] = miss;
}
const invalidRes = HX.setKeymap('unknown-daw');
console.log(JSON.stringify({
  defaultId: HX.getKeymap(),
  ids,
  missing,
  invalidRes,
  afterInvalid: HX.getKeymap(),
}));
"""
        res = _run_node(script)
        self.assertEqual(res["defaultId"], "ableton")
        self.assertEqual(res["ids"], ["ableton", "logic", "gb", "pt", "flstudio", "reaper", "steinberg", "studioone"])
        self.assertEqual(res["missing"], {})
        self.assertFalse(res["invalidRes"])
        self.assertEqual(res["afterInvalid"], "ableton")

    def test_switching_presets_updates_dispatch_and_help_overlay(self):
        script = _STORAGE_HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
load('util.js');
load('shortcuts.js');
const HX = window.HX;

HX.showHelp();
const overlay = document.querySelector('#helpOverlay');
const sel = overlay.querySelector('#keymapSel');
const readRow = (label) => {
  const rows = overlay.querySelectorAll('.k');
  for (const r of rows) {
    const sp = r.querySelector('span');
    const kb = r.querySelector('kbd');
    if (sp && sp.children[0] && sp.children[0].textContent === label) {
      return kb && kb.children[0] ? kb.children[0].textContent : '';
    }
  }
  return '';
};

const checks = {};
const cases = [
  { id: 'ableton',   recEv: { key: 'F9' },                    loopEv: { key: 'l' },                             splitEv: { key: 'e', metaKey: true },             viewEv: { key: 'Tab' } },
  { id: 'logic',     recEv: { key: 'r' },                     loopEv: { key: 'c' },                             splitEv: { key: 't', metaKey: true },             viewEv: { key: 'x' } },
  { id: 'pt',        recEv: { key: 'F12' },                   loopEv: { key: 'l', metaKey: true, shiftKey: true }, splitEv: { key: 'e', metaKey: true },          viewEv: { key: '=', metaKey: true } },
  { id: 'flstudio',  recEv: { key: 'r' },                     loopEv: { key: 'l' },                             splitEv: { key: 'c' },                            viewEv: { key: 'F9' } },
  { id: 'reaper',    recEv: { key: 'r', metaKey: true },      loopEv: { key: 'r' },                             splitEv: { key: 's' },                            viewEv: { key: 'm', metaKey: true } },
  { id: 'steinberg', recEv: { key: '*', shiftKey: true },     loopEv: { key: '/' },                             splitEv: { key: 'x', altKey: true, code: 'KeyX' }, viewEv: { key: 'F3' } },
  { id: 'studioone', recEv: { key: '*', shiftKey: true },     loopEv: { key: '/' },                             splitEv: { key: 'x', altKey: true, code: 'KeyX' }, viewEv: { key: 'F3' } },
];

for (const c of cases) {
  sel.value = c.id;
  sel.dispatch('change', { target: sel });
  checks[c.id] = {
    active: HX.getKeymap(),
    stored: window.localStorage.getItem('hx_keymap'),
    recMatch: HX.matchAction(c.recEv, 'record'),
    loopMatch: HX.matchAction(c.loopEv, 'loop'),
    splitMatch: HX.matchAction(c.splitEv, 'split'),
    viewMatch: HX.matchAction(c.viewEv, 'switchView'),
    recLabel: readRow('Record arm'),
    loopLabel: readRow('Loop on/off'),
    splitLabel: readRow('Split clip at playhead'),
    viewLabel: readRow('Switch Arrange / Session'),
  };
}

console.log(JSON.stringify({ hasSelect: !!sel, optionCount: sel ? sel.children.length : 0, checks }));
"""
        res = _run_node(script)
        self.assertTrue(res["hasSelect"])
        self.assertEqual(res["optionCount"], 8)

        expected_labels = {
            "ableton":   ("F9",  "L",   "⌘E", "Tab  (⌥Tab)"),
            "logic":     ("R",   "C",   "⌘T", "X"),
            "pt":        ("F12", "⇧⌘L", "⌘E", "⌘="),
            "flstudio":  ("R",   "L",   "C",  "F9"),
            "reaper":    ("⌘R",  "R",   "S",  "⌘M"),
            "steinberg": ("*",   "/",   "⌥X", "F3"),
            "studioone": ("*",   "/",   "⌥X", "F3"),
        }
        for preset_id, (rec_k, loop_k, split_k, view_k) in expected_labels.items():
            c = res["checks"][preset_id]
            self.assertEqual(c["active"], preset_id)
            self.assertEqual(c["stored"], preset_id)
            self.assertTrue(c["recMatch"], f"{preset_id} record dispatch")
            self.assertTrue(c["loopMatch"], f"{preset_id} loop dispatch")
            self.assertTrue(c["splitMatch"], f"{preset_id} split dispatch")
            self.assertTrue(c["viewMatch"], f"{preset_id} switchView dispatch")
            self.assertEqual(c["recLabel"], rec_k)
            self.assertEqual(c["loopLabel"], loop_k)
            self.assertEqual(c["splitLabel"], split_k)
            self.assertEqual(c["viewLabel"], view_k)

    def test_persistence_restores_from_localstorage_and_falls_back_on_invalid(self):
        script = _STORAGE_HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
window.localStorage.setItem('hx_keymap', 'reaper');
load('util.js');
load('shortcuts.js');
const restored = window.HX.getKeymap();
const reaperSplit = window.HX.matchAction({ key: 's' }, 'split');
const abletonSplit = window.HX.matchAction({ key: 'e', metaKey: true }, 'split');
console.log(JSON.stringify({ restored, reaperSplit, abletonSplit }));
"""
        res = _run_node(script)
        self.assertEqual(res["restored"], "reaper")
        self.assertTrue(res["reaperSplit"])
        self.assertFalse(res["abletonSplit"])

        script_bad = _STORAGE_HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
window.localStorage.setItem('hx_keymap', 'bogus');
load('util.js');
load('shortcuts.js');
console.log(JSON.stringify({ restored: window.HX.getKeymap() }));
"""
        res_bad = _run_node(script_bad)
        self.assertEqual(res_bad["restored"], "ableton")


if __name__ == "__main__":
    unittest.main()
