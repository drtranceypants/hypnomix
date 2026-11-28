"""Tests for the MIDI track MPE control on the HypnoMix Studio page and its server route.

Covers:
- Server route GET /api/daw/mpe (presets from mpe_presets.py) and POST /api/daw/mpe (validation,
  track_set_mpe -> track_get_mpe readback, channel-filter refusal).
- Page script mpe.js run in JavaScriptCore:
  - control appears only on MIDI tracks (never audio tracks, returns/buses, or master);
  - engine without track_get_mpe / track_set_mpe hides the control with no error;
  - each of the four presets sends its exact zone, members, member_bend_range, global_bend_range;
  - the readback from track_get_mpe is what is shown (never what was asked for);
  - the channel-filter refusal shows the engine's sentence and only sends clear_channel_filter: true after clicking
    "Clear the channel filter and switch MPE on".
"""
import unittest

from hypnomix.app import daw as DW
from hypnomix.project import mpe_presets as MP
from tests.test_daw_keys import run_js


class FakeEngine:
    """Minimal stand-in for DW.ENGINE to test mpe_get / mpe_set without starting a real engine."""

    def __init__(self, handler=None, connected=True):
        self._connected = connected
        self._handler = handler
        self.calls = []

    def connected(self):
        return self._connected

    def url(self):
        return "http://127.0.0.1:4820/mcp" if self._connected else None

    def _read_tool(self, url, name, args):
        self.calls.append((name, dict(args)))
        if self._handler:
            return self._handler(name, args)
        return None

    def call(self, method, params, timeout=15):
        name = params["name"]
        args = dict(params.get("arguments") or {})
        self.calls.append((name, args))
        if self._handler:
            return self._handler(name, args)
        return {"structuredContent": {}}


class ServerMpeRouteTests(unittest.TestCase):
    def setUp(self):
        self._orig = DW.ENGINE

    def tearDown(self):
        DW.ENGINE = self._orig

    def test_get_presets_returns_all_four_from_mpe_presets(self):
        DW.ENGINE = FakeEngine(connected=False)
        code, body = DW.handle_get("/api/daw/mpe", {}, "tok")
        self.assertEqual(code, 200)
        names = [p["name"] for p in body["presets"]]
        self.assertEqual(names, list(MP.PRESETS.keys()))
        for p in body["presets"]:
            src = MP.PRESETS[p["name"]]
            self.assertEqual(p["zone"], src["zone"])
            self.assertEqual(p["members"], src["members"])
            self.assertEqual(p["member_bend_range"], src["member_bend"])
            self.assertEqual(p["global_bend_range"], src["global_bend"])
            self.assertEqual(p["about"], src["about"])

    def test_post_rejects_bad_inputs(self):
        DW.ENGINE = FakeEngine()
        bad_cases = [
            {"track_id": "", "zone": "lower"},
            {"track_id": "10", "zone": "sideways"},
            {"track_id": "10", "zone": 1},
            {"track_id": "10", "zone": "lower", "members": 0},
            {"track_id": "10", "zone": "lower", "members": 16},
            {"track_id": "10", "zone": "lower", "members": True},
            {"track_id": "10", "zone": "lower", "members": 1.5},
            {"track_id": "10", "zone": "lower", "member_bend_range": -1},
            {"track_id": "10", "zone": "lower", "member_bend_range": 97},
            {"track_id": "10", "zone": "lower", "global_bend_range": -1},
            {"track_id": "10", "zone": "lower", "global_bend_range": 97},
            {"track_id": "10", "zone": "lower", "clear_channel_filter": "yes"},
            {"track_id": "10", "zone": "lower", "resend": 1},
        ]
        for payload in bad_cases:
            code, body = DW.handle_post("/api/daw/mpe", payload)
            self.assertEqual(code, 400, f"expected 400 for {payload}, got {code}: {body}")
            self.assertIn("error", body)
        self.assertEqual(DW.ENGINE.calls, [])

    def test_post_sets_and_returns_readback_not_request(self):
        def handler(name, args):
            if name == "track_set_mpe":
                return {"structuredContent": {"ok": True}}
            if name == "track_get_mpe":
                return {"structuredContent": {
                    "trackId": "42", "on": True, "zone": "upper",
                    "members": 7, "member_bend_range": 24, "global_bend_range": 2,
                }}
            raise AssertionError(name)

        DW.ENGINE = FakeEngine(handler=handler)
        code, body = DW.handle_post("/api/daw/mpe", {
            "track_id": "42", "zone": "lower", "members": 15,
            "member_bend_range": 48, "global_bend_range": 2,
        })
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["mpe"]["zone"], "upper")
        self.assertEqual(body["mpe"]["members"], 7)
        self.assertEqual([c[0] for c in DW.ENGINE.calls], ["track_set_mpe", "track_get_mpe"])

    def test_post_channel_filter_refusal_returns_409(self):
        sentence = "Track forces MIDI channel 1; pass clear_channel_filter=true to clear the channel filter."

        def handler(name, args):
            if name == "track_set_mpe":
                return {"isError": True, "content": [{"type": "text", "text": sentence}]}
            raise AssertionError(name)

        DW.ENGINE = FakeEngine(handler=handler)
        code, body = DW.handle_post("/api/daw/mpe", {"track_id": "42", "zone": "lower", "members": 15})
        self.assertEqual(code, 409)
        self.assertEqual(body["error"], sentence)
        self.assertTrue(body["channel_filter"])
        self.assertEqual(len(DW.ENGINE.calls), 1)

    def test_post_channel_filter_refusal_as_jsonrpc_error_returns_409(self):
        # the real engine refuses with a JSON-RPC error, which ENGINE.call raises as RuntimeError
        sentence = ("MPE not changed: the track uses a channel filter or force mode, which MPE cannot work with: "
                    "set clear_channel_filter to put both back to all channels")

        def handler(name, args):
            if name == "track_set_mpe" and not args.get("clear_channel_filter"):
                raise RuntimeError(sentence)
            raise AssertionError(name)

        DW.ENGINE = FakeEngine(handler=handler)
        code, body = DW.handle_post("/api/daw/mpe", {"track_id": "42", "zone": "lower"})
        self.assertEqual(code, 409)
        self.assertEqual(body["error"], sentence)
        self.assertTrue(body["channel_filter"])
        self.assertEqual([c[0] for c in DW.ENGINE.calls], ["track_set_mpe"])
        self.assertNotIn("clear_channel_filter", DW.ENGINE.calls[0][1])


MPE_SETUP = r"""
HX.S.session = {
  name: 'Test', tempo: 120, sampleRate: 48000,
  tracks: [
    { id: 'm1', name: 'Synth', kind: 'midi', clips: [], devices: [], sends: [] },
    { id: 'a1', name: 'Vocal', kind: 'audio', clips: [], devices: [], sends: [] },
  ],
  returns: [
    { id: 'b1', name: 'Verb', kind: 'bus', isReturn: true, clips: [], devices: [], sends: [] },
  ],
  master: { id: 'M', name: 'Master', isMaster: true, clips: [], devices: [], sends: [] },
};
HX.renderArrangeHeaders = function () {};
HX.api = { inApp: false };
function txt(el) { return el ? el.kids.map(function (k) { return k.text || ''; }).join('') : null; }
"""


class PageMpeControlTests(unittest.TestCase):
    def test_control_only_on_midi_tracks_and_hidden_on_older_engine(self):
        r = run_js(self, MPE_SETUP + r"""
HX.mcp.connected = true;
HX.mcp.tools = ['tracks_list', 'track_get_info'];
var oldMidi = HX.mpe.toggle(HX.S.session.tracks[0]);

HX.mcp.tools = ['tracks_list', 'track_get_mpe', 'track_set_mpe'];
var midiBtn = HX.mpe.toggle(HX.S.session.tracks[0]);
var audioBtn = HX.mpe.toggle(HX.S.session.tracks[1]);
var busBtn = HX.mpe.toggle(HX.S.session.returns[0]);
var masterBtn = HX.mpe.toggle(HX.S.session.master);
print(JSON.stringify({
  oldMidi: oldMidi === null,
  midiText: txt(midiBtn),
  audio: audioBtn === null,
  bus: busBtn === null,
  master: masterBtn === null,
}));
""", ["store.js", "mpe.js"])
        self.assertTrue(r["oldMidi"])
        self.assertEqual(r["midiText"], "MPE off")
        self.assertTrue(r["audio"])
        self.assertTrue(r["bus"])
        self.assertTrue(r["master"])

    def test_each_preset_sends_exact_values_and_shows_readback(self):
        r = run_js(self, MPE_SETUP + r"""
HX.mcp.connected = true;
HX.mcp.tools = ['track_get_mpe', 'track_set_mpe'];
var sent = [];
var readbackZone = 'upper';
HX.mcp.call = function (name, args) {
  sent.push({ name: name, args: args });
  if (name === 'track_set_mpe') return Promise.resolve({ ok: true });
  if (name === 'track_get_mpe') return Promise.resolve({
    trackId: args.track_id, zone: readbackZone, members: 9, member_bend_range: 12, global_bend_range: 2
  });
  return Promise.resolve({});
};
var results = [];
var p = Promise.resolve();
HX.mpe.presets.forEach(function (pr) {
  p = p.then(function () {
    sent = [];
    readbackZone = pr.zone === 'lower' ? 'upper' : 'lower';   /* engine answers different from asked */
    return HX.mpe.apply('m1', pr).then(function (res) {
      var btn = HX.mpe.toggle(HX.S.session.tracks[0]);
      results.push({
        preset: pr.name,
        setArgs: sent[0].args,
        gotReadbackCall: sent[1].name === 'track_get_mpe',
        shownText: txt(btn),
        expectedShown: 'MPE ' + readbackZone,
      });
    });
  });
});
p.then(function () { print(JSON.stringify(results)); });
""", ["store.js", "mpe.js"])
        self.assertEqual(len(r), 4)
        for item in r:
            src = MP.PRESETS[item["preset"]]
            self.assertEqual(item["setArgs"]["zone"], src["zone"])
            self.assertEqual(item["setArgs"]["members"], src["members"])
            self.assertEqual(item["setArgs"]["member_bend_range"], src["member_bend"])
            self.assertEqual(item["setArgs"]["global_bend_range"], src["global_bend"])
            self.assertNotIn("clear_channel_filter", item["setArgs"])
            self.assertTrue(item["gotReadbackCall"])
            self.assertEqual(item["shownText"], item["expectedShown"])

    def test_channel_filter_refusal_only_clears_after_click(self):
        r = run_js(self, MPE_SETUP + r"""
HX.mcp.connected = true;
HX.mcp.tools = ['track_get_mpe', 'track_set_mpe'];
var sentence = 'Track has a MIDI channel filter; clear it first.';
var calls = [];
HX.mcp.call = function (name, args) {
  calls.push({ name: name, args: args });
  if (name === 'track_set_mpe' && !args.clear_channel_filter) {
    return Promise.reject(new Error(sentence));
  }
  if (name === 'track_set_mpe' && args.clear_channel_filter) {
    return Promise.resolve({ ok: true });
  }
  if (name === 'track_get_mpe') {
    return Promise.resolve({ trackId: 'm1', zone: 'lower', members: 15, member_bend_range: 48, global_bend_range: 2 });
  }
  return Promise.resolve({});
};
HX.mpe.apply('m1', { zone: 'lower', members: 15, member_bend_range: 48, global_bend_range: 2 }).then(function (r1) {
  var afterRefusalCalls = calls.length;
  var hadClear = !!calls[0].args.clear_channel_filter;
  return HX.mpe.apply('m1', { zone: 'lower', members: 15, member_bend_range: 48, global_bend_range: 2, clear_channel_filter: true }).then(function (r2) {
    var btn = HX.mpe.toggle(HX.S.session.tracks[0]);
    print(JSON.stringify({
      r1Ok: r1.ok,
      r1Filter: r1.channelFilter,
      r1Error: r1.error,
      afterRefusalCalls: afterRefusalCalls,
      hadClearOnFirst: hadClear,
      r2Ok: r2.ok,
      hadClearOnSecond: calls[1].args.clear_channel_filter === true,
      finalText: txt(btn),
    }));
  });
});
""", ["store.js", "mpe.js"])
        self.assertFalse(r["r1Ok"])
        self.assertTrue(r["r1Filter"])
        self.assertEqual(r["r1Error"], "Track has a MIDI channel filter; clear it first.")
        self.assertEqual(r["afterRefusalCalls"], 1)
        self.assertFalse(r["hadClearOnFirst"])
        self.assertTrue(r["r2Ok"])
        self.assertTrue(r["hadClearOnSecond"])
        self.assertEqual(r["finalText"], "MPE lower")

    def test_dialog_apply_shows_sentence_and_clear_button_sends_the_flag(self):
        r = run_js(self, MPE_SETUP + r"""
El.prototype.remove = function () { if (this.parent) { var i = this.parent.kids.indexOf(this); if (i >= 0) this.parent.kids.splice(i, 1); this.parent = null; } };
document.removeEventListener = function () {};
HX.mcp.connected = true;
HX.mcp.tools = ['track_get_mpe', 'track_set_mpe'];
var sentence = 'MPE not changed: the track uses a channel filter or force mode, which MPE cannot work with: set clear_channel_filter to put both back to all channels';
var calls = [];
HX.mcp.call = function (name, args) {
  calls.push({ name: name, args: JSON.parse(JSON.stringify(args)) });
  if (name === 'track_set_mpe' && !args.clear_channel_filter) return Promise.reject(new Error(sentence));
  if (name === 'track_get_mpe') return Promise.resolve({ trackId: 'm1', zone: 'lower', members: 15, memberBendRange: 48, globalBendRange: 2 });
  return Promise.resolve({});
};
function deep(el) { return el.nodeType === 3 ? el.text : el.kids.map(deep).join(''); }
function byText(root, t) { return root.all(function (k) { return k.tag === 'button' && deep(k).indexOf(t) === 0; })[0]; }
var ov = HX.mpe.open(HX.S.session.tracks[0]);
byText(ov, 'lower-15').click();
byText(ov, 'Apply').click();
setTimeoutReal(function () {
  var clear = byText(ov, 'Clear the channel filter');
  var box = ov.querySelector('.mpe-refusal');
  var out = { callsAfterApply: calls.length, firstClear: 'clear_channel_filter' in calls[0].args,
              shown: String(box.kids[0].textContent), clearHidden: clear.hidden, open: !!ov.parent };
  clear.onclick();
  setTimeoutReal(function () {
    out.second = calls[1] && calls[1].args;
    out.readback = calls[2] && calls[2].name;
    out.closed = !ov.parent;
    out.text = txt(HX.mpe.toggle(HX.S.session.tracks[0]));
    print(JSON.stringify(out));
  });
});
function setTimeoutReal(f) { Promise.resolve().then(function () {}).then(function () {}).then(function () {}).then(function () {}).then(f); }
""", ["store.js", "mpe.js"])
        self.assertEqual(r["callsAfterApply"], 1)
        self.assertFalse(r["firstClear"])
        self.assertTrue(r["shown"].startswith("MPE not changed: the track uses a channel filter"))
        self.assertFalse(r["clearHidden"])
        self.assertTrue(r["open"])
        self.assertEqual(r["second"], {"track_id": "m1", "zone": "lower", "members": 15, "member_bend_range": 48,
                                       "global_bend_range": 2, "clear_channel_filter": True})
        self.assertEqual(r["readback"], "track_get_mpe")
        self.assertTrue(r["closed"])
        self.assertEqual(r["text"], "MPE lower")


if __name__ == "__main__":
    unittest.main()
