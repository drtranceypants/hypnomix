"""HypnoMix Studio's Mixer state (r16 fix-mixer-state): a group bus's solo and mute set and clear its members together,
a poll that was asked before a change made here never puts the old state back, Group... right after Ungroup lists the
freed tracks, and the strips say less than they hide (two-line names, no arm on a bus).

store.js and groups.js RUN on the stand-in page of test_daw_keys; live.js, mixer.js and the CSS are held to the source."""
import unittest
from pathlib import Path

from tests.test_daw_keys import FAKE_DOM, TRACKS, run_js

APP = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw"


def read(rel):
    return (APP / rel).read_text(encoding="utf-8")


BUS = r"""
var sent = [];
HX.toast = function () {};
HX.mcp.tools = [];
HX.mcp.has = function () { return true; };
HX.mcp.call = function (tool, args) { sent.push([tool, args]); return Promise.resolve({}); };
HX.describeOp = function (op) { return { tool: 'track_set_' + op.param, args: { id: op.trackId, value: op.after } }; };
var bus = { id: 'g', name: 'Vocals', color: '#888', kind: 'bus', real: true, clips: [], devices: [], sends: [], faderDb: 0, pan: 0, isReturn: true };
HX.S.session.returns.push(bus);
var touched = [];
var groupsNow = [{ groupId: 1, name: 'Vocals', busId: 'g', folded: false, members: [{ trackId: 'a' }, { trackId: 'b' }] }];
HX.liveEngine = { touch: function (id) { touched.push(id); }, send: function () {}, ref: function () { return null; }, afterChange: function () {},
  quiet: function (tool) { return Promise.resolve(tool === 'group_list' ? { groups: groupsNow } : {}); } };
"""


class GroupBusSoloMute(unittest.TestCase):
    FILES = ["store.js", "groups.js"]

    def test_bus_solo_twice_sets_then_clears_the_members_in_one_step_each(self):
        r = run_js(self, TRACKS + BUS + r"""
var out = {}, T = HX.track;
HX.S.session.tracks.forEach(function (t) { t.solo = false; t.mute = false; }); bus.solo = false; bus.mute = false;
HX.groups.read().then(function () {
  out.isBus = !!HX.groups.ofBus(bus);
  return HX.edit({ trackId: 'g', param: 'solo' }, !bus.solo, 'Solo Vocals');
}).then(function () {
  out.on = [bus.solo, T('a').solo, T('b').solo, T('c').solo]; out.steps = HX.S.history.length; out.ops = HX.S.history[0].ops.length;
  return HX.edit({ trackId: 'g', param: 'solo' }, !bus.solo, 'Unsolo Vocals');
}).then(function () {
  out.off = [bus.solo, T('a').solo, T('b').solo, T('c').solo]; out.steps2 = HX.S.history.length;
  return HX.edit({ trackId: 'g', param: 'mute' }, true, 'Mute Vocals');
}).then(function () {
  out.muted = [bus.mute, T('a').mute, T('b').mute, T('c').mute];
  return HX.undo();
}).then(function () {
  out.undone = [bus.mute, T('a').mute, T('b').mute];
  /* a plain track is its own business */
  return HX.edit({ trackId: 'c', param: 'solo' }, true, 'Solo Keys');
}).then(function () { out.plain = [bus.solo, T('a').solo, T('c').solo]; print(JSON.stringify(out)); });
""", self.FILES)
        self.assertTrue(r["isBus"])
        self.assertEqual(r["on"], [True, True, True, False])
        self.assertEqual((r["steps"], r["ops"]), (1, 3))                      # one undo step for the bus and its members
        self.assertEqual(r["off"], [False, False, False, False])
        self.assertEqual(r["steps2"], 2)
        self.assertEqual(r["muted"], [True, True, True, False])
        self.assertEqual(r["undone"], [False, False, False])
        self.assertEqual(r["plain"], [False, False, True])


class ChangesMadeHereAreNotUndoneByAnOlderReply(unittest.TestCase):
    FILES = ["store.js", "groups.js"]

    def test_a_commit_and_an_undo_mark_their_track_as_just_changed(self):
        r = run_js(self, TRACKS + BUS + r"""
HX.edit({ trackId: 'a', param: 'solo' }, true, 'Solo Drums').then(function () {
  var n = touched.filter(function (x) { return x === 'a'; }).length; touched.length = 0;
  return HX.undo().then(function () { print(JSON.stringify({ n: n, afterUndo: touched.indexOf('a') >= 0 })); });
});
""", self.FILES)
        self.assertGreaterEqual(r["n"], 1)
        self.assertTrue(r["afterUndo"])

    def test_the_poll_ignores_a_reply_asked_before_the_last_change(self):
        live = read("js/live.js")
        self.assertIn("function applyInfo(t, ti, force, asked)", live)
        self.assertIn("(touched.get(t.id) || 0) > asked", live)
        self.assertIn("if (!stale && (force || !fresh(t.id)))", live)
        self.assertIn("applyInfo(t, await quiet('track_get_info', { id: r.id }), false, asked)", live)
        self.assertIn("applyInfo(t, await quiet('track_get_info', { id: trackId }), true, asked)", live)


class GroupDialogAfterUngroup(unittest.TestCase):
    FILES = ["store.js", "groups.js"]

    def test_ungrouped_tracks_are_listed_at_once(self):
        r = run_js(self, TRACKS + BUS + r"""
var out = {};
HX.loadFromEngine = function () { return new Promise(function () {}); };      /* the session is not read again yet */
HX.confirm = function () { return Promise.resolve(true); };
HX.groups.read().then(function () {
  out.before = !!HX.groups.ofMember(HX.track('a'));
  HX.groups.ungroup(HX.groups.list[0]);
  return new Promise(function (ok) { var n = 0; (function w() { if (sent.some(function (s) { return s[0] === 'group_delete'; }) && !HX.groups.ofMember(HX.track('a')) || ++n > 50) ok(); else Promise.resolve().then(w); })(); });
}).then(function () {
  out.member = !!HX.groups.ofMember(HX.track('a'));
  HX.confirm = function (t, body) { out.body = body; return Promise.resolve(false); };
  HX.groups.create();
  var names = out.body.all(function (k) { return k.tag === 'input' && k.attrs.type === 'checkbox'; }).length;
  out.listed = names; delete out.body; print(JSON.stringify(out));
});
""", self.FILES)
        self.assertTrue(r["before"])
        self.assertFalse(r["member"])
        self.assertEqual(r["listed"], 4)                                      # Drums, Bass, Keys, Pad


class StripWords(unittest.TestCase):
    def test_names_run_to_two_lines_and_the_send_slot_is_short(self):
        mx, css = read("js/mixer.js"), read("css/live.css")
        self.assertIn("h('span', { title: dispName });\n    setStripName(r.nameSpan, dispName);", mx)   # shortened in the middle when it does not fit (test_mixer_name_fit)
        self.assertIn("t.isMaster ? 'Out 1/2' : '—'", mx)
        self.assertIn("title: none", mx)
        self.assertIn("-webkit-line-clamp: 2", css)

    def test_a_group_bus_has_no_arm_button_on_its_strip_or_header(self):
        g = read("js/groups.js")
        self.assertEqual(g.count("querySelector('.tog.r')"), 2)

    def test_playback_freeze_guards_mixer_default_groups_and_device_knobs(self):
        app_js = read("js/app.js")
        live_js = read("js/live.js")
        mcp_js = read("js/mcp.js")
        mix_js = read("js/mixer.js")
        dev_js = read("js/devices.js")
        app_css = read("css/app.css")
        live_css = read("css/live.css")

        # 1. Playback freeze guards (no mid-playback autosave, AU XPC storm, or WebKit NetworkCache disk writes)
        # engine without session_autosave: still no autosave mid-playback; with it (0.4.0) the save is safe and runs
        self.assertIn("if (HX.autosaveWaitsForTransport(HX.T, HX.mcp.tools)) return;", app_js)
        self.assertIn("(T.playing || T.recording)) && !(Array.isArray(toolList) && toolList.includes('session_autosave'))", read("js/util.js"))
        self.assertIn("!(T.playing && !T.rec && streamFresh())", live_js)
        self.assertIn("if (!T.playing)", live_js)
        self.assertGreaterEqual(mcp_js.count("cache: 'no-store'"), 3)
        self.assertIn("const _visR = [], _visT = [], _visCv = [], _visW = [], _visH = [];", mix_js)

        # 2. Mixer defaults to showing grouped tracks (collapsed to group buses even when unfolded in Arrange)
        self.assertIn("let mxGroupsOnly = true;", mix_js)
        self.assertIn("function isHiddenInMixer(t)", mix_js)
        self.assertIn("if (isHiddenInMixer(t)) return;", mix_js)
        self.assertIn("button.mx-grp-fold", mix_js)

        # 3. Device bar knobs never squish or slice parameter labels / values vertically
        self.assertIn("const scRowH =", dev_js)
        self.assertIn("cardHasSc ? scRowH : 0", dev_js)
        self.assertIn("HX.clamp(Math.floor(availForKnobs / effRows), 18, knobMax)", dev_js)
        self.assertIn(".param .label { flex-shrink: 0;", app_css)
        self.assertIn(".param .pv { flex-shrink: 0;", app_css)
        self.assertIn("minmax(min-content, 1fr)", live_css)


if __name__ == "__main__":
    unittest.main()
