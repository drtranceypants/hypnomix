"""Tests for Ableton Live 12 parity: Arrangement Duplicate (⌘D), Consolidate (⌘J), and Assistant toggle rebind (⌥⌘A)."""
import json
import unittest
from pathlib import Path

from tests.test_daw_shortcuts import JS_DIR, ROOT, _DOM_HARNESS, _run_node


def _run_arrange(body: str) -> dict:
    script = (
        _DOM_HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR)))
        + r"""
load('util.js');
const HX = window.HX;
load('mock.js');
load('mcp.js');
load('store.js');
load('regions.js');
load('transport.js');
load('shortcuts.js');
const arrHost = document.createElement('div');
arrHost.id = 'view-arrange';
document.body.append(arrHost);
HX.modalOpen = () => false;
HX.noEngineScreen = () => false;
HX.arrange = { dirty: false };
HX.peaks = { hold() {}, drop() {}, clear() {}, want() {}, stats() { return {}; } };
const _docKeyListeners = [];
const _origDocAdd = document.addEventListener.bind(document);
document.addEventListener = (ev, fn, opts) => {
  if (ev === 'keydown') _docKeyListeners.push(fn);
  return _origDocAdd(ev, fn, opts);
};
function fireDocKey(e) {
  const ev = Object.assign({
    type: 'keydown', key: '', code: '', metaKey: false, ctrlKey: false, altKey: false, shiftKey: false,
    defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() {},
  }, e || {});
  for (const fn of _docKeyListeners.slice()) fn(ev);
  return ev;
}
HX.S.ui.view = 'arrange';
HX.loadMock();
load('trackview.js');
load('arrange.js');
"""
        + body
    )
    return _run_node(script)


class TestArrangementDuplicate(unittest.TestCase):
    def test_cmd_d_duplicates_clip_immediately_after_and_undoes_in_one_step(self):
        res = _run_arrange(r"""
(async () => {
  const t = HX.S.session.tracks[0];
  const orig = t.clips[0];
  const origCount = t.clips.length;
  const origStart = orig.start, origLen = orig.len, origId = orig.id;
  HX.S.ui.trackId = t.id;
  HX.S.ui.clipId = orig.id;
  const histBefore = HX.S.history.length;

  fireDocKey({ key: 'd', code: 'KeyD', metaKey: true });
  await Promise.resolve();

  const afterDup = t.clips.length;
  const dupClip = t.clips.find((c) => c.id === HX.S.ui.clipId);
  const histAfterDup = HX.S.history.length;
  const dupStart = dupClip ? dupClip.start : null;
  const dupLen = dupClip ? dupClip.len : null;
  const dupIsNew = dupClip && dupClip.id !== origId;

  // Undo removes duplicate in one step and restores selection
  await HX.undo();
  const afterUndo = t.clips.length;
  const selAfterUndo = HX.S.ui.clipId;

  // Redo puts duplicate back
  await HX.redo();
  const afterRedo = t.clips.length;

  console.log(JSON.stringify({
    origCount, afterDup, origStart, origLen, dupStart, dupLen, dupIsNew,
    histDelta: histAfterDup - histBefore, afterUndo, selAfterUndo, origId, afterRedo,
  }));
})();
""")
        self.assertEqual(res["afterDup"], res["origCount"] + 1)
        self.assertTrue(res["dupIsNew"])
        self.assertAlmostEqual(res["dupStart"], res["origStart"] + res["origLen"])
        self.assertAlmostEqual(res["dupLen"], res["origLen"])
        self.assertEqual(res["histDelta"], 1)
        self.assertEqual(res["afterUndo"], res["origCount"])
        self.assertEqual(res["selAfterUndo"], res["origId"])
        self.assertEqual(res["afterRedo"], res["origCount"] + 1)

    def test_cmd_d_respects_default_prevented_for_piano_roll(self):
        res = _run_arrange(r"""
const t = HX.S.session.tracks[0];
HX.S.ui.trackId = t.id;
HX.S.ui.clipId = t.clips[0].id;
const before = t.clips.length;
fireDocKey({ key: 'd', code: 'KeyD', metaKey: true, defaultPrevented: true });
console.log(JSON.stringify({ before, after: t.clips.length }));
""")
        self.assertEqual(res["before"], res["after"])

    def test_region_duplicate_mcp_call_payload(self):
        res = _run_arrange(r"""
const t = HX.S.session.tracks[0];
const c = t.clips[0];
const op = { trackId: t.id, param: 'regionDuplicate', key: c.id, before: null, after: { id: c.id + '.dup1', start: c.start + c.len, len: c.len } };
const call = HX.opHandlers.regionDuplicate.call(op, op.after);
console.log(JSON.stringify({ call, expectedSample: HX.beatsToSamples(c.start + c.len), regionId: c.id, trackId: t.id }));
""")
        self.assertEqual(res["call"]["tool"], "region_copy_to_sample")
        self.assertEqual(res["call"]["args"]["regionId"], res["regionId"])
        self.assertEqual(res["call"]["args"]["trackId"], res["trackId"])
        self.assertEqual(res["call"]["args"]["sample"], res["expectedSample"])


class TestArrangementConsolidate(unittest.TestCase):
    def test_cmd_j_consolidates_selected_clip_and_undoes_in_one_step(self):
        res = _run_arrange(r"""
(async () => {
  const t = HX.S.session.tracks[0];
  const orig = t.clips[0];
  const origId = orig.id, origStart = orig.start, origLen = orig.len;
  HX.S.ui.trackId = t.id;
  HX.S.ui.clipId = orig.id;
  const histBefore = HX.S.history.length;

  fireDocKey({ key: 'j', code: 'KeyJ', metaKey: true });
  await Promise.resolve();

  const histAfter = HX.S.history.length;
  const consClip = t.clips.find((c) => c.id === HX.S.ui.clipId);
  const consOk = !!(consClip && consClip.consolidated && consClip.id !== origId);
  const consStart = consClip ? consClip.start : null;
  const consLen = consClip ? consClip.len : null;

  await HX.undo();
  const restored = t.clips.some((c) => c.id === origId);
  const consGone = !t.clips.some((c) => c.consolidated);
  const selAfterUndo = HX.S.ui.clipId;

  console.log(JSON.stringify({
    histDelta: histAfter - histBefore,
    consOk, consStart, consLen, origStart, origLen,
    restored, consGone, selAfterUndo, origId,
  }));
})();
""")
        self.assertEqual(res["histDelta"], 1)
        self.assertTrue(res["consOk"])
        self.assertAlmostEqual(res["consStart"], res["origStart"])
        self.assertAlmostEqual(res["consLen"], res["origLen"])
        self.assertTrue(res["restored"])
        self.assertTrue(res["consGone"])
        self.assertEqual(res["selAfterUndo"], res["origId"])

    def test_region_consolidate_mcp_call_payload(self):
        res = _run_arrange(r"""
const t = HX.S.session.tracks[0];
const c = t.clips[0];
const op = {
  trackId: t.id,
  param: 'regionConsolidate',
  key: c.id,
  before: { clips: [c], clipId: c.id },
  after: { id: c.id + '.cons1', start: c.start, end: c.start + c.len, name: c.name + ' (consolidated)', kind: 'audio', mode: 'render' },
};
const call = HX.opHandlers.regionConsolidate.call(op, op.after);
console.log(JSON.stringify({
  call,
  trackId: t.id,
  startS: HX.beatsToSamples(c.start),
  endS: HX.beatsToSamples(c.start + c.len),
}));
""")
        self.assertEqual(res["call"]["tool"], "region_consolidate")
        self.assertEqual(res["call"]["args"]["track_id"], res["trackId"])
        self.assertEqual(res["call"]["args"]["start"], res["startS"])
        self.assertEqual(res["call"]["args"]["end"], res["endS"])
        self.assertEqual(res["call"]["args"]["mode"], "render")


class TestAssistantRebindAndDocs(unittest.TestCase):
    def test_shortcuts_table_and_ui_rebound_to_opt_cmd_a(self):
        script = _DOM_HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
load('util.js');
load('shortcuts.js');
console.log(JSON.stringify(window.HX.SHORTCUTS));
"""
        table = _run_node(script)
        by_label = {e["label"]: e for e in table}
        self.assertEqual(by_label["Duplicate clip"]["keys"], "⌘D")
        self.assertIn("Mod+D", by_label["Duplicate clip"]["binds"])
        self.assertEqual(by_label["Consolidate clip / range"]["keys"], "⌘J")
        self.assertIn("Mod+J", by_label["Consolidate clip / range"]["binds"])
        self.assertEqual(by_label["Hide / show the Assistant"]["keys"], "⌥⌘A")
        self.assertIn("Mod+Alt+A", by_label["Hide / show the Assistant"]["binds"])

        index_html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn("Show the Assistant · ⌥⌘A", index_html)
        self.assertNotIn("Show the Assistant · ⌘J", index_html)

        assistant_js = (JS_DIR / "assistant.js").read_text(encoding="utf-8")
        self.assertIn("Toggle Assistant', kb: '⌥⌘A'", assistant_js)
        self.assertIn("const ALT_MOD = IS_MAC ? '⌥⌘'", assistant_js)
        self.assertIn("ALT_MOD + 'A brings it back'", assistant_js)

        wiki_html = (ROOT.parent / "wiki" / "articles" / "18-daw.html").read_text(encoding="utf-8")
        self.assertIn("(or ⌥⌘A)", wiki_html)
        self.assertNotIn("(or ⌘J)", wiki_html)

        app_md = (ROOT.parent.parent.parent / "docs" / "APP.md").read_text(encoding="utf-8")
        self.assertIn("regionDuplicate", app_md)
        self.assertIn("regionConsolidate", app_md)
        self.assertIn("⌥⌘A", app_md)


if __name__ == "__main__":
    unittest.main()
