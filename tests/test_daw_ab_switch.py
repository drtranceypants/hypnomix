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

    def test_load_on_a_detects_the_side_and_returning_restores_own_mutes(self):
        out = run_node(self, node_harness(SETUP + r"""
sess.tracks[0].mute = true; sess.tracks[1].mute = false;       // saved/reloaded while on A
localStorage.setItem('hx.abSaved:' + sess.path, JSON.stringify({ b: { mute: true, solo: false } }));
await HX.abSwitch.load();
const r = { side: HX.abSwitch.state.side, label: btn.textContent };
calls.length = 0;
await HX.abSwitch.set('B');
r.B = { b: sess.tracks[0].mute, a: sess.tracks[1].mute, stored: localStorage.getItem('hx.abSaved:' + sess.path) };
console.log(JSON.stringify(r));
""", "ab_switch.js"))
        self.assertEqual(out["side"], "A")
        self.assertEqual(out["label"], "A | B: A")
        self.assertEqual(out["B"]["b"], True)          # the person's own mute came back from the saved memory
        self.assertTrue(out["B"]["a"])
        self.assertIsNone(out["B"]["stored"])

    def test_pairs_resolve_by_id_and_a_lost_twin_never_leaves_b_muted(self):
        out = run_node(self, node_harness(SETUP + r"""
HX.api.get = async () => ({ pairs: [{ b_id: 'b', b_name: 'Vox', a_id: 'a', a_name: 'Vox (A)' }] });
await HX.abSwitch.load();
await HX.abSwitch.set('A');
sess.tracks[1].name = 'renamed';                              // still found by id
await HX.abSwitch.set('B');
const r = { renamed: { b: sess.tracks[0].mute, a: sess.tracks[1].mute } };
await HX.abSwitch.set('A');
sess.tracks.splice(1, 1);                                     // the twin is deleted while on A
await HX.abSwitch.set('B');
r.deleted = { b: sess.tracks[0].mute, side: HX.abSwitch.state.side };
console.log(JSON.stringify(r));
""", "ab_switch.js"))
        self.assertEqual(out["renamed"], dict(b=False, a=True))
        self.assertEqual(out["deleted"], dict(b=False, side="B"))

    def test_reload_on_a_after_the_twin_was_deleted_unmutes_b(self):
        out = run_node(self, node_harness(SETUP + r"""
HX.api.get = async () => ({ pairs: [{ b_id: 'b', b_name: 'Vox', a_id: 'a', a_name: 'Vox (A)' }] });
sess.tracks[0].mute = true;                                   // left on A: B muted by the switch...
sess.tracks.splice(1, 1);                                     // ...and then the twin was deleted
localStorage.setItem('hx.abSaved:' + sess.path, JSON.stringify({ b: { mute: false, solo: false } }));
await HX.abSwitch.load();
console.log(JSON.stringify({ side: HX.abSwitch.state.side, b: sess.tracks[0].mute,
  stored: localStorage.getItem('hx.abSaved:' + sess.path), sent: calls.filter((c) => c[1] === 'b') }));
""", "ab_switch.js"))
        self.assertEqual(out["side"], "B")
        self.assertFalse(out["b"])                                  # the person's own state (not muted) is back
        self.assertEqual(out["sent"], [["track_set_mute", "b", False]])
        self.assertIsNone(out["stored"])

    def test_reload_with_no_memory_leaves_a_muted_b_alone(self):
        out = run_node(self, node_harness(SETUP + r"""
HX.api.get = async () => ({ pairs: [{ b_id: 'b', b_name: 'Vox', a_id: 'a', a_name: 'Vox (A)' }] });
sess.tracks[0].mute = true; sess.tracks.splice(1, 1);         // B muted, twin gone, nothing remembered: it may be theirs
await HX.abSwitch.load();
console.log(JSON.stringify({ b: sess.tracks[0].mute, sent: calls.filter((c) => c[1] === 'b') }));
""", "ab_switch.js"))
        self.assertTrue(out["b"])
        self.assertEqual(out["sent"], [])

    def test_two_twins_of_the_same_b_never_leave_b_muted(self):
        out = run_node(self, node_harness(SETUP + r"""
sess.tracks.push({ id: 'a2', name: 'Lead Vox (A)', mute: true, solo: false });
HX.api.get = async () => ({ pairs: [{ b_id: 'b', b_name: 'Vox', a_id: 'a', a_name: 'Vox (A)' },
                                    { b_id: 'b', b_name: 'Vox', a_id: 'a2', a_name: 'Lead Vox (A)' }] });
await HX.abSwitch.load();
await HX.abSwitch.set('A');
const r = { A: { b: sess.tracks[0].mute, a: sess.tracks[1].mute } };
await HX.abSwitch.set('B');
r.B = { b: sess.tracks[0].mute, a: sess.tracks[1].mute };
console.log(JSON.stringify(r));
""", "ab_switch.js"))
        self.assertEqual(out["A"], dict(b=True, a=False))
        self.assertEqual(out["B"], dict(b=False, a=True))

    def test_a_dead_twin_listed_first_never_hides_the_live_pair(self):
        out = run_node(self, node_harness(SETUP + r"""
HX.api.get = async () => ({ pairs: [{ b_id: 'b', b_name: 'Vox', a_id: 'gone', a_name: 'Vox (A) old' },
                                    { b_id: 'b', b_name: 'Vox', a_id: 'a', a_name: 'Vox (A)' }] });
await HX.abSwitch.load();
const shown = !btn.hidden;
await HX.abSwitch.set('A');
console.log(JSON.stringify({ shown, b: sess.tracks[0].mute, a: sess.tracks[1].mute }));
""", "ab_switch.js"))
        self.assertTrue(out["shown"])
        self.assertEqual((out["b"], out["a"]), (True, False))

    def test_switches_run_one_after_another_and_say_so_when_not_connected(self):
        out = run_node(self, node_harness(SETUP + r"""
await HX.abSwitch.load();
const toasts = []; HX.toast = (m) => toasts.push(m);
let live = 0, maxLive = 0;
HX.mcp.call = async (tool, args) => { live++; maxLive = Math.max(maxLive, live); await new Promise((r) => setTimeout(r, 5)); live--; return {}; };
const p1 = HX.abSwitch.toggle(), p2 = HX.abSwitch.toggle();
await Promise.all([p1, p2]);
const r = { side: HX.abSwitch.state.side, maxPerSwitch: maxLive };
HX.mcp.connected = false; toasts.length = 0;
await HX.abSwitch.set('A');
r.off = { side: HX.abSwitch.state.side, toasts: toasts.slice() };
console.log(JSON.stringify(r));
""", "ab_switch.js"))
        self.assertEqual(out["side"], "B")              # A then straight back to B, in order
        self.assertEqual(out["off"]["side"], "B")
        self.assertEqual(len(out["off"]["toasts"]), 1)
        self.assertIn("not connected", out["off"]["toasts"][0])

    def test_repeat_guard_and_main_caveat_are_in_the_source(self):
        js = (JS / "ab_switch.js").read_text(encoding="utf-8")
        self.assertIn("e.repeat", js)
        self.assertIn("Master (such as a limiter) stay on for both sides", js)

    def test_wiring(self):
        arr = (JS / "arrange.js").read_text(encoding="utf-8")
        self.assertIn("#abSwitchBtn", arr)
        self.assertIn("Switch any time, even while it plays", arr)
        html = (JS.parent / "index.html").read_text(encoding="utf-8")
        self.assertRegex(html, r'js/app\.js"></script>\s*<script src="js/ab_switch\.js">')
        self.assertIn("Alt+Shift+Backquote", (JS / "shortcuts.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
