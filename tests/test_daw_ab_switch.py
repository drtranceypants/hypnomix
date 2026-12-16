"""Arrange's A | B switch (js/ab_switch.js): mutes and shows one side over the engine, keeps the person's own mutes."""
import re
import unittest
from pathlib import Path

from tests.test_daw_arrange_batch3 import node_harness, run_node

JS = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw" / "js"

SETUP = r"""
HX.$ = (s) => document.body.querySelector(s);
const btn = document.createElement('button'); btn.attrs.id = 'abSwitchBtn'; btn.hidden = true; document.body.append(btn);
const sess = { path: '/x/Song (HypnoMix).ardour', tracks: [
  { id: 'b', name: 'Vox', mute: false, solo: false }, { id: 'a', name: 'Vox (A)', mute: true, solo: false },
  { id: 'g', name: 'Gtr', mute: true, solo: false } ] };
HX.S = { session: sess, ui: {} };
HX.api = { async get() { return { pairs: [{ b_name: 'Vox', a_name: 'Vox (A)' }] }; } };
HX.on = () => {}; HX.emit = () => {}; HX.toast = () => {};
const calls = [];
HX.mcp.connected = true; HX.mcp.tools = ['track_set_mute', 'track_set_solo'];
HX.mcp.call = async (tool, args) => { calls.push([tool, args.id, args.value]); return {}; };
"""


class AbSwitch(unittest.TestCase):
    def test_switch_mutes_and_hides_and_restores_own_mutes(self):
        out = run_node(self, node_harness(SETUP + r"""
await HX.abSwitch.load();
const r = { shown: !btn.hidden, bHidden0: HX.trackMatchesFilter(sess.tracks[0]), aHidden0: HX.trackMatchesFilter(sess.tracks[1]) };
sess.tracks[0].mute = true;                       // the person had muted Vox themself
await HX.abSwitch.set('A');
r.A = { b: sess.tracks[0].mute, a: sess.tracks[1].mute, showB: HX.trackMatchesFilter(sess.tracks[0]), showA: HX.trackMatchesFilter(sess.tracks[1]), gtr: HX.trackMatchesFilter(sess.tracks[2]), label: btn.textContent };
calls.length = 0;
await HX.abSwitch.toggle();
r.B = { b: sess.tracks[0].mute, a: sess.tracks[1].mute, showA: HX.trackMatchesFilter(sess.tracks[1]), calls: calls.slice(), gtrMute: sess.tracks[2].mute };
console.log(JSON.stringify(r));
""", "ab_switch.js"))
        self.assertTrue(out["shown"])
        self.assertTrue(out["bHidden0"])        # (the filter says True = shown) B shows at first
        self.assertFalse(out["aHidden0"])       # and the A twin does not
        self.assertEqual(out["A"], dict(b=True, a=False, showB=False, showA=True, gtr=True, label="A | B: A"))
        self.assertEqual(out["B"]["b"], True)                   # the person's own mute is back, not blindly unmuted
        self.assertTrue(out["B"]["a"])
        self.assertFalse(out["B"]["showA"])
        self.assertIn(["track_set_mute", "a", True], out["B"]["calls"])
        self.assertTrue(out["B"]["gtrMute"])                    # tracks without a twin are never touched

    def test_no_pairs_no_button(self):
        out = run_node(self, node_harness(SETUP + r"""
HX.api.get = async () => ({ pairs: [] });
await HX.abSwitch.load();
console.log(JSON.stringify({ shown: !btn.hidden }));
""", "ab_switch.js"))
        self.assertFalse(out["shown"])

    def test_wiring(self):
        arr = (JS / "arrange.js").read_text(encoding="utf-8")
        self.assertIn("#abSwitchBtn", arr)
        self.assertIn("Switch any time, even while it plays", arr)
        html = (JS.parent / "index.html").read_text(encoding="utf-8")
        self.assertRegex(html, r'js/app\.js"></script>\s*<script src="js/ab_switch\.js">')
        self.assertIn("Alt+Shift+Backquote", (JS / "shortcuts.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
