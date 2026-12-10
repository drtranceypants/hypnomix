"""Unit tests for HypnoMix Studio Mixer power features:
- A/B Crossfader (equal-power gain law, A/B strip assign, master slider)
- Return tracks shortcut (Option+Cmd+T -> buses_add / mock bus) and Pre/Post send toggle
- Track Freeze / Unfreeze (track_freeze / track_unfreeze on live engine, mock frozen state in Demo mode)
"""
import math
import unittest
from pathlib import Path

from tests.test_daw_keys import TRACKS, run_js

APP = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw"


def read(rel):
    return (APP / rel).read_text(encoding="utf-8")


SETUP = r"""
global.window = window;
global.location = { protocol: 'http:', port: '8765' };
require('vm').runInThisContext(require('fs').readFileSync(__MCP_JS__, 'utf8'));
HX.toast = function () {};
HX.log = function (src, text) { (HX._logs = HX._logs || []).push([src, text]); };
HX.mcp.connected = false;
HX.mcp.tools = [];
HX.mcp.has = function () { return true; };
HX.mcp.call = function (tool, args) { (HX._calls = HX._calls || []).push([tool, args]); return Promise.resolve({}); };
HX.liveEngine = { touch: function () {}, send: function () {}, ref: function () { return null; }, afterChange: function () {} };
HX.S.session.master = { id: 'master', name: 'Master', color: '#888', isMaster: true, faderDb: 0, pan: 0, devices: [], sends: [], meter: { pk: -100 } };
HX.S.session.tracks[0].sends = [{ index: 0, name: 'Reverb', db: -12, postFader: true }];
""".replace("__MCP_JS__", repr(str(APP / "js" / "mcp.js")))


class CrossfaderTests(unittest.TestCase):
    FILES = ["store.js", "mixer.js"]

    def test_equal_power_gain_law_and_track_assignment(self):
        r = run_js(self, TRACKS + SETUP + r"""
var gLeft = HX.crossfaderGains(-1);
var gMid = HX.crossfaderGains(0);
var gRight = HX.crossfaderGains(1);
var gClamp = HX.crossfaderGains(5);
var tA = HX.track('a'), tB = HX.track('b'), tNone = HX.track('c');
tA.crossfadeAssign = 'A';
tB.crossfadeAssign = 'B';
tNone.crossfadeAssign = null;
var out = {
  gLeft: gLeft,
  gMid: gMid,
  gRight: gRight,
  gClamp: gClamp,
  trackMid: [HX.crossfaderTrackGain(tA, 0), HX.crossfaderTrackGain(tB, 0), HX.crossfaderTrackGain(tNone, 0)],
  trackLeft: [HX.crossfaderTrackGain(tA, -1), HX.crossfaderTrackGain(tB, -1), HX.crossfaderTrackGain(tNone, -1)],
};
print(JSON.stringify(out));
""", self.FILES)
        self.assertAlmostEqual(r["gLeft"]["a"], 1.0, places=5)
        self.assertAlmostEqual(r["gLeft"]["b"], 0.0, places=5)
        self.assertAlmostEqual(r["gMid"]["a"], math.sqrt(0.5), places=5)
        self.assertAlmostEqual(r["gMid"]["b"], math.sqrt(0.5), places=5)
        self.assertAlmostEqual(r["gMid"]["a"] ** 2 + r["gMid"]["b"] ** 2, 1.0, places=5)
        self.assertAlmostEqual(r["gRight"]["a"], 0.0, places=5)
        self.assertAlmostEqual(r["gRight"]["b"], 1.0, places=5)
        self.assertAlmostEqual(r["gClamp"]["b"], 1.0, places=5)
        self.assertAlmostEqual(r["trackMid"][0], math.sqrt(0.5), places=5)
        self.assertAlmostEqual(r["trackMid"][1], math.sqrt(0.5), places=5)
        self.assertEqual(r["trackMid"][2], 1.0)
        self.assertAlmostEqual(r["trackLeft"][0], 1.0, places=5)
        self.assertAlmostEqual(r["trackLeft"][1], 0.0, places=5)
        self.assertEqual(r["trackLeft"][2], 1.0)

    def test_crossfade_assign_and_master_slider_undo_redo(self):
        r = run_js(self, TRACKS + SETUP + r"""
var out = {};
HX.S.session.crossfader = 0;
HX.track('a').crossfadeAssign = null;
HX.edit({ trackId: 'a', param: 'crossfadeAssign' }, 'A', 'Assign A').then(function () {
  out.assigned = HX.track('a').crossfadeAssign;
  return HX.edit({ trackId: 'master', param: 'crossfader' }, -0.5, 'Crossfader A 50%');
}).then(function () {
  out.xf = HX.S.session.crossfader;
  return HX.undo();
}).then(function () {
  out.xfUndone = HX.S.session.crossfader;
  return HX.undo();
}).then(function () {
  out.assignUndone = HX.track('a').crossfadeAssign;
  print(JSON.stringify(out));
});
""", self.FILES)
        self.assertEqual(r["assigned"], "A")
        self.assertEqual(r["xf"], -0.5)
        self.assertEqual(r["xfUndone"], 0)
        self.assertIsNone(r["assignUndone"])

    def test_crossfader_ui_and_styles_present(self):
        mx = read("js/mixer.js")
        css = read("css/app.css")
        self.assertIn("button.tog.xf-a", mx)
        self.assertIn("button.tog.xf-b", mx)
        self.assertIn("input.xf-slider", mx)
        self.assertIn("Master A/B crossfader", mx)
        self.assertIn(".xf-slider", css)
        self.assertIn(".tog.xf-a.on", css)
        self.assertIn(".tog.xf-b.on", css)


class ReturnTrackAndPrePostSendTests(unittest.TestCase):
    FILES = ["store.js", "mixer.js"]

    def test_send_pos_toggle_and_describe_op(self):
        r = run_js(self, TRACKS + SETUP + r"""
var out = {};
out.before = HX.track('a').sends[0].postFader;
out.desc = HX.describeOp({ trackId: 'a', param: 'sendPos', key: 0, after: false });
HX.edit({ trackId: 'a', param: 'sendPos', key: 0 }, false, 'Pre-fader').then(function () {
  out.after = HX.track('a').sends[0].postFader;
  return HX.undo();
}).then(function () {
  out.undone = HX.track('a').sends[0].postFader;
  print(JSON.stringify(out));
});
""", self.FILES)
        self.assertTrue(r["before"])
        self.assertEqual(r["desc"], {"tool": "track_set_send_position", "args": {"id": "a", "sendIndex": 0, "postFader": False}})
        self.assertFalse(r["after"])
        self.assertTrue(r["undone"])

    def test_return_track_shortcut_bound_and_documented(self):
        app = read("js/app.js")
        sc = read("js/shortcuts.js")
        mx = read("js/mixer.js")
        self.assertIn("e.code === 'KeyT'", app)
        self.assertIn("HX.addTrack('bus')", app)
        self.assertIn("Mod+Alt+T", sc)
        self.assertIn("sendPosButton", mx)


class TrackFreezeTests(unittest.TestCase):
    FILES = ["store.js", "mixer.js"]

    def test_freeze_unfreeze_demo_and_live_engine(self):
        r = run_js(self, TRACKS + SETUP + r"""
var out = {};
var t = HX.track('a');
HX.toggleFreeze(t).then(function () {
  out.demoFrozen = !!t.frozen;
  out.demoLogs = (HX._logs || []).slice();
  return HX.toggleFreeze(t);
}).then(function () {
  out.demoUnfrozen = !!t.frozen;
  /* live engine mode */
  HX.mcp.connected = true;
  t.real = true;
  HX._calls = [];
  return HX.toggleFreeze(t);
}).then(function () {
  out.liveFreezeCall = HX._calls[0];
  return HX.toggleFreeze(t);
}).then(function () {
  out.liveUnfreezeCall = HX._calls[1];
  /* master and return tracks cannot be frozen */
  out.masterIgnored = HX.toggleFreeze(HX.S.session.master) === undefined;
  /* MIDI tracks now freeze in one click via track_bounce + mute/bypass and unfreeze cleanly */
  HX._calls = [];
  var toasts = [];
  HX.toast = function (m) { toasts.push(m); };
  HX.S.session.dir = '/tmp/hypnomix-test-session';
  t.kind = 'midi';
  return HX.toggleFreeze(t).then(function () {
    out.midiFreezeCalls = HX._calls.map(function (c) { return c[0]; });
    out.midiToast = toasts[0] || '';
    out.midiFrozen = !!t.frozen;
    return HX.toggleFreeze(t);
  }).then(function () {
    out.midiUnfrozen = !!t.frozen;
    print(JSON.stringify(out));
  });
});
""", self.FILES)
        self.assertTrue(r["demoFrozen"])
        self.assertTrue(any("track_freeze" in text for _, text in r["demoLogs"]))
        self.assertFalse(r["demoUnfrozen"])
        # the engine's track_freeze / track_unfreeze take track_id only (additionalProperties: false)
        self.assertEqual(r["liveFreezeCall"], ["track_freeze", {"track_id": "a"}])
        self.assertEqual(r["liveUnfreezeCall"], ["track_unfreeze", {"track_id": "a"}])
        self.assertTrue(r["masterIgnored"])
        self.assertIn("track_bounce", r["midiFreezeCalls"])
        self.assertTrue(r["midiFrozen"])
        self.assertFalse(r["midiUnfrozen"])
        self.assertIn("Frozen MIDI track", r["midiToast"])

    def test_freeze_ui_and_badge_present(self):
        mx = read("js/mixer.js")
        css = read("css/app.css")
        self.assertIn("button.tog.frz", mx)
        self.assertIn("span.freeze-badge", mx)
        self.assertIn(".strip.frozen", css)
        self.assertIn(".tog.frz.on", css)


if __name__ == "__main__":
    unittest.main()
