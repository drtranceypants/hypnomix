"""Two things a person saw in HypnoMix Studio and read as broken:

1. Some faders "bounce back". While a control's automation plays, the engine keeps the control on its automation line
   and answers a hand move with no error and the old value; the page showed the move and the next read put it back.
   Now the page knows each track's automation states (t.auto), refuses the move before it is sent, draws the control
   held with the reason, and offers to switch that automation off. A write the engine answers with another value is
   put back at once and said, whatever the cause.
2. Imported MIDI clips were empty boxes ("the drum MIDI did not import"): the page never read a region's notes. Now it
   does (midi_note_list), and a MIDI track with no instrument says it is silent.
3. An effect's round on/off button "turns it off, never on". The engine's plugin_set_enabled does not touch the
   plug-in's own Enable switch; with that switch at 0 it answers "enabled: false" to a request for on. Now the page
   reads the answer, sets the plug-in's own switch as well, and says so if the effect still did not change.

The store's part RUNS on the stand-in page of test_daw_keys; the rest is held to the source here and was checked in a
running copy with the real engine when it was made."""
import unittest
from pathlib import Path

from tests.test_daw_keys import TRACKS, run_js

JS = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw" / "js"


def read(name):
    return (JS / name).read_text(encoding="utf-8")


ENGINE = r"""
var sent = [], toasts = [], toastOpts = [], asked = [];
HX.toast = function (m, ms, opts) { toasts.push(m); toastOpts.push(opts || null); };
HX.mcp.connected = true; HX.mcp.tools = ['automation_list', 'automation_set_state'];
HX.mcp.call = function (tool, args) { sent.push([tool, args]); return Promise.resolve(tool === 'track_set_fader_db' ? { db: args.db } : { ok: true }); };
HX.dialog = function (o) { asked.push(o.title); return Promise.resolve(answer); };
var answer = false;
HX.describeOp = function (op) { return { tool: 'track_set_fader_db', args: { id: op.trackId, db: op.after } }; };   /* js/mcp.js */
"""


class AFaderThatFollowsItsAutomation(unittest.TestCase):
    def test_editing_an_automated_fader_disables_only_that_tracks_automation_with_subtle_toast(self):
        r = run_js(self, TRACKS + ENGINE + r"""
HX.setAuto('m', { gain: 'play', pan_azimuth: 'manual' });
HX.setAuto('a', { gain: 'play' });
var stateChanges = [];
HX.auto = { stateChanged: function (tid, ctl, st) { stateChanges.push([tid, ctl, st]); } };
var out = { held: HX.autoHeld({ trackId: 'm', param: 'fader' }), panHeld: HX.autoHeld({ trackId: 'm', param: 'pan' }),
  why: HX.heldReason({ trackId: 'm', param: 'fader' }) };
HX.edit({ trackId: 'm', param: 'fader' }, -12, 'Master volume').then(function () {
  out.local = HX.track('m').faderDb;
  out.autoAfter = HX.track('m').auto.gain;
  out.otherTrackAuto = HX.track('a').auto.gain;
  out.sent = sent.slice();
  out.history = HX.S.history.length;
  out.asked = asked.slice();
  out.toasts = toasts.slice();
  out.subtle = !!(toastOpts[0] && toastOpts[0].subtle);
  out.actionLabel = toastOpts[0] && toastOpts[0].action && toastOpts[0].action.label;
  out.stateChanges = stateChanges.slice();
  // Clicking the discreet toast's Re-enable button restores automation on that track
  return toastOpts[0] && toastOpts[0].action && toastOpts[0].action.onClick();
}).then(function () {
  out.reenabledState = HX.track('m').auto.gain;
  out.lastSent = sent[sent.length - 1];
  print(JSON.stringify(out));
});
""", ["store.js"])
        self.assertEqual(r["held"], "play")
        self.assertEqual(r["panHeld"], "")
        self.assertIn("Master volume follows its automation", r["why"])
        self.assertEqual(r["asked"], [])                                          # NEVER takes over the screen with a modal
        self.assertEqual(r["local"], -12)                                         # volume change applies immediately
        self.assertEqual(r["autoAfter"], "manual")                                # automation disabled for that track's volume
        self.assertEqual(r["otherTrackAuto"], "play")                             # other tracks stay untouched
        self.assertEqual(r["history"], 1)
        self.assertEqual(r["sent"], [
            ["automation_set_state", {"track_id": "m", "control": "gain", "state": "manual"}],
            ["track_set_fader_db", {"id": "m", "db": -12}],
        ])
        self.assertEqual(r["stateChanges"], [["m", "gain", "manual"]])
        self.assertTrue(r["subtle"])
        self.assertEqual(r["actionLabel"], "Re-enable")
        self.assertTrue(any("Master" in t and "automation" in t.lower() for t in r["toasts"]))
        self.assertEqual(r["reenabledState"], "play")
        self.assertEqual(r["lastSent"], ["automation_set_state", {"track_id": "m", "control": "gain", "state": "play"}])

    def test_undo_and_redo_of_a_control_now_automated_disable_automation_without_modal(self):
        r = run_js(self, TRACKS + ENGINE + r"""
var out = {};
HX.edit({ trackId: 'a', param: 'fader' }, -6, 'Drums volume').then(function () {
  HX.setAuto('a', { gain: 'play' }); sent.length = 0; asked.length = 0; toasts.length = 0;
  return HX.undo();
}).then(function () {
  out.hist = HX.S.history.length; out.fut = HX.S.future.length; out.local = HX.track('a').faderDb;
  out.asked = asked.length; out.tools1 = sent.map(function (s) { return s[0]; });
  HX.setAuto('a', { gain: 'play' }); sent.length = 0; asked.length = 0;
  return HX.redo();
}).then(function () {
  out.hist2 = HX.S.history.length; out.fut2 = HX.S.future.length; out.local2 = HX.track('a').faderDb;
  out.asked2 = asked.length; out.tools2 = sent.map(function (s) { return s[0]; });
  print(JSON.stringify(out));
});
""", ["store.js"])
        self.assertEqual((r["hist"], r["fut"], r["local"], r["asked"]), (0, 1, 0, 0))
        self.assertEqual(r["tools1"], ["automation_set_state", "track_set_fader_db"])
        self.assertEqual((r["hist2"], r["fut2"], r["local2"], r["asked2"]), (1, 0, -6, 0))
        self.assertEqual(r["tools2"], ["automation_set_state", "track_set_fader_db"])

    def test_a_fader_the_engine_clamped_is_kept_not_reverted(self):
        live = read("live.js")
        fn = live[live.index("  L.notTaken = async function"):live.index("  /* one track, right after a change made here")]
        r = run_js(self, TRACKS + r"""
var L = {}, reads = 0;
function deviceNotTaken() { return ''; }
L.readAuto = function () { reads++; return Promise.resolve(); };
""" + fn + r"""
var out = {}, op = { trackId: 'a', param: 'fader', before: 5, after: 6.5 };
L.notTaken(op, { db: 6 }).then(function (m) {
  out.clamped = m; out.after = op.after; out.local = HX.track('a').faderDb; out.reads = reads;
  return L.notTaken({ trackId: 'a', param: 'fader', before: 5, after: 3 }, { db: 5 });
}).then(function (m) { out.same = m; print(JSON.stringify(out)); });
""", ["store.js"])
        self.assertEqual((r["clamped"], r["after"], r["local"], r["reads"]), ("", 6, 6, 0))
        self.assertIn("did not take the change", r["same"])                      # the old value back: still refused

    def test_notes_changed_in_the_engine_are_read_again_at_a_modest_rate(self):
        s = read("regions.js")
        self.assertIn("else rereadNotes(o);", s)                                  # refreshRegions: same length, notes may differ
        self.assertIn("c.notesAt = o.notesAt; rereadNotes(c);", s)                # the full session re-read
        fn = s[s.index("  const NOTES_AGAIN_MS"):s.index("  HX.rereadNotes = rereadNotes;")]
        r = run_js(self, "var HX = { mcp: { connected: true, tools: ['midi_note_list'] } }, noteQ = [], pumped = 0;\nfunction pumpNotes() { pumped++; }\n" + fn + r"""
var c = { real: true, kind: 'midi', notesAt: Date.now() }, out = {};
rereadNotes(c); out.fresh = noteQ.length;                  /* read a moment ago: not asked */
c.notesAt = Date.now() - 5000; rereadNotes(c); rereadNotes(c); out.stale = noteQ.length;   /* old: asked once, not twice */
noteQ.length = 0; c.notesAt = 0; c.loading = true; rereadNotes(c); out.loading = noteQ.length;
c.loading = false; c.kind = 'audio'; rereadNotes(c); out.audio = noteQ.length;
print(JSON.stringify(out));
""", [])
        self.assertEqual((r["fresh"], r["stale"], r["loading"], r["audio"]), (0, 1, 0, 0))

    def test_switching_the_automation_off_frees_the_fader_without_dialog(self):
        r = run_js(self, TRACKS + ENGINE + r"""
HX.setAuto('r', { gain: 'play' });
var out = {};
HX.askHeld({ trackId: 'r', param: 'fader' }).then(function () {
  out.asked = asked.length;
  out.call = sent[0]; out.state = HX.track('r').auto.gain; out.held = HX.autoHeld({ trackId: 'r', param: 'fader' });
  return HX.edit({ trackId: 'r', param: 'fader' }, -9, 'Verb volume');
}).then(function () {
  out.local = HX.track('r').faderDb; out.tools = sent.map(function (s) { return s[0]; });
  print(JSON.stringify(out));
});
""", ["store.js"])
        self.assertEqual(r["asked"], 0)
        self.assertEqual(r["call"], ["automation_set_state", {"track_id": "r", "control": "gain", "state": "manual"}])
        self.assertEqual((r["state"], r["held"]), ("manual", ""))
        self.assertEqual(r["local"], -9)
        self.assertEqual(r["tools"], ["automation_set_state", "track_set_fader_db"])

    def test_a_value_the_engine_did_not_take_is_put_back_and_said(self):
        r = run_js(self, TRACKS + ENGINE + r"""
HX.liveEngine = { ref: function () {}, send: function () {}, touch: function () {}, afterChange: function () {},
  notTaken: function (op, res) { return Promise.resolve(op.trackId === 'b' ? 'Bass volume stayed at 0.0 dB' : ''); } };
var out = {};
HX.edit({ trackId: 'b', param: 'fader' }, -20, 'Bass volume').then(function () {
  out.local = HX.track('b').faderDb; out.history = HX.S.history.length; out.toast = toasts[toasts.length - 1];
  print(JSON.stringify(out));
});
""", ["store.js"])
        self.assertEqual((r["local"], r["history"]), (0, 0))
        self.assertEqual(r["toast"], "Bass volume stayed at 0.0 dB")

    def test_a_drag_on_an_automated_control_disables_automation_and_moves_immediately(self):
        r = run_js(self, TRACKS + ENGINE + r"""
var dragCbs = {};
HX.dragY = function (el, onStart, onDelta, onEnd) { dragCbs = { onStart: onStart, onDelta: onDelta, onEnd: onEnd }; };
HX.clamp = function (v, a, b) { return v < a ? a : v > b ? b : v; };
document.body = { style: {} };
HX.setAuto('a', { gain: 'play' });
var el = document.createElement('div');
HX.bindDrag(el, function () { return { trackId: 'a', param: 'fader' }; }, { min: -60, max: 6, sens: 1, reset: 0 });
dragCbs.onStart();
var autoOnPressOnly = HX.track('a').auto.gain;
dragCbs.onDelta(-6, false);
var duringLocal = HX.track('a').faderDb;
var duringAuto = HX.track('a').auto.gain;
dragCbs.onEnd();
HX.serial(function () {}).then(function () {
  var afterDragSent = sent.slice();
  // Double-click reset on an automated track also disables automation and resets to 0
  HX.setAuto('a', { gain: 'play' });
  sent.length = 0; asked.length = 0;
  el.fire('dblclick', {});
  return HX.serial(function () {}).then(function () {
    print(JSON.stringify({
      asked: asked.length,
      autoOnPressOnly: autoOnPressOnly,
      duringLocal: duringLocal,
      duringAuto: duringAuto,
      afterDragTools: afterDragSent.map(function (s) { return s[0]; }),
      afterDblLocal: HX.track('a').faderDb,
      afterDblAuto: HX.track('a').auto.gain,
      afterDblTools: sent.map(function (s) { return s[0]; }),
    }));
  });
});
""", ["store.js"])
        self.assertEqual(r["asked"], 0)
        self.assertEqual(r["autoOnPressOnly"], "play")
        self.assertEqual(r["duringLocal"], -6)
        self.assertEqual(r["duringAuto"], "manual")
        self.assertEqual(r["afterDragTools"][0], "automation_set_state")
        self.assertIn("track_set_fader_db", r["afterDragTools"])
        self.assertEqual(r["afterDblLocal"], 0)
        self.assertEqual(r["afterDblAuto"], "manual")
        self.assertEqual(r["afterDblTools"], ["automation_set_state", "track_set_fader_db"])

    def test_subtle_bottom_toast_supports_inline_action_without_modal(self):
        r = run_js(self, r"""
var toastEl = document.createElement('div');
toastEl.id = 'toast'; toastEl.hidden = true;
document.querySelector = function (s) { return s === '#toast' ? toastEl : null; };
var clicked = 0;
HX.toast('3-Group volume automation disabled (points kept)', 4000, {
  subtle: true,
  action: { label: 'Re-enable', onClick: function () { clicked++; } },
});
var hasSubtle = toastEl.classList.contains('subtle');
var hasAction = toastEl.classList.contains('has-action');
var hiddenBefore = toastEl.hidden;
var btn = toastEl.kids.find(function (k) { return k.tag === 'button'; });
var btnLabel = btn ? btn.kids.map(function (c) { return c.text || ''; }).join('') : '';
if (btn) btn.click();
print(JSON.stringify({
  hasSubtle: hasSubtle,
  hasAction: hasAction,
  hiddenBefore: hiddenBefore,
  btnLabel: btnLabel,
  clicked: clicked,
  hiddenAfter: toastEl.hidden,
}));
""", ["util.js"])
        self.assertTrue(r["hasSubtle"])
        self.assertTrue(r["hasAction"])
        self.assertFalse(r["hiddenBefore"])
        self.assertEqual(r["btnLabel"], "Re-enable")
        self.assertEqual(r["clicked"], 1)
        self.assertTrue(r["hiddenAfter"])

    def test_the_states_are_read_from_the_engine_and_every_view_draws_them(self):
        live = read("live.js")
        self.assertIn("quiet('automation_list', { track_id: t.id })", live)
        self.assertIn("setTimeout(readAllAuto, 0);", live)                        # every track once the engine is connected
        self.assertIn("autoSlice(routes, S.ui.trackId)", live)                   # and again in the light refresh
        nt = live[live.index("L.notTaken = async function"):live.index("/* one track, right after a change made here")]
        self.assertIn("Math.abs(Math.max(-193, r.db) - Math.max(-193, op.after)) <= 0.06", nt)
        self.assertIn("await L.readAuto(t)", nt)
        for f, n in (("mixer.js", 4), ("arrange.js", 3), ("clips.js", 2)):
            self.assertEqual(read(f).count("HX.markHeld("), n, f)
        auto = read("automation.js")
        self.assertGreaterEqual(auto.count("HX.setAuto("), 3)                     # the lane's own Play / Off button keeps it true
        css = (JS.parent / "css" / "app.css").read_text(encoding="utf-8")
        self.assertNotIn(".held { cursor: not-allowed !important;", css)
        self.assertIn(".toast.subtle", css)


ON_OFF = r"""
var L = {}, calls = [], pluginOn = false, hasSwitch = true, reread = 0;
function quiet(tool, args) { return HX.mcp.call(tool, args); }
function readDevice() { reread++; }
HX.log = function () {};
HX.mcp.call = function (tool, a) {
  calls.push(tool);
  if (tool === 'plugin_get_description') return Promise.resolve({ parameters: [
    { index: 0, label: 'Threshold', isControl: true, isInput: true, lower: -60, upper: 0 },
    { index: 7, label: 'Enable', isControl: true, isInput: true, isOutput: false, lower: 0, upper: 1 }].slice(0, hasSwitch ? 2 : 1) });
  if (tool === 'plugin_set_parameter_by_index_value') { out.set = a; pluginOn = a.value === 1; return Promise.resolve({}); }
  if (tool === 'track_get_info') return Promise.resolve({ plugins: [{ index: 3, enabled: pluginOn }] });
  return Promise.resolve({});
};
var out = {};
HX.track('a').devices = [{ name: 'Comp', real: true, index: 3, on: false }];
var op = { trackId: 'a', param: 'devOn', key: 0, after: true };
"""


class AnEffectsOnButtonTurnsItOn(unittest.TestCase):
    def body(self):
        live = read("live.js")
        return live[live.index("  const isEnableSwitch ="):live.index("  L.notTaken = async function")]

    def test_the_plug_ins_own_switch_is_set_when_the_engine_answers_still_off(self):
        r = run_js(self, TRACKS + ON_OFF + self.body() + r"""
deviceNotTaken(op, { enabled: true }).then(function (m) {
  out.taken = m; out.takenCalls = calls.length;                                 // the usual case: nothing more is asked
  return deviceNotTaken(op, { requestedEnabled: true, enabled: false });
}).then(function (m) {
  out.fixed = m; out.calls = calls.slice(); out.reread = reread;
  hasSwitch = false; pluginOn = false; calls = [];
  return deviceNotTaken(op, { enabled: false });
}).then(function (m) { out.stuck = m; out.stuckCalls = calls.slice(); print(JSON.stringify(out)); });
""", ["store.js"])
        self.assertEqual((r["taken"], r["takenCalls"]), ("", 0))
        self.assertEqual(r["fixed"], "")
        self.assertEqual(r["calls"], ["plugin_get_description", "plugin_set_parameter_by_index_value", "track_get_info"])
        self.assertEqual(r["set"], {"id": "a", "pluginIndex": 3, "parameterIndex": 7, "value": 1})
        self.assertEqual(r["reread"], 1)                                          # its panel shows the switch on too
        self.assertEqual(r["stuck"], "Comp stayed off: the engine did not take the change")
        self.assertEqual(r["stuckCalls"], ["plugin_get_description"])

    def test_a_button_the_engine_did_not_take_goes_back_and_undo_asks_too(self):
        r = run_js(self, TRACKS + ENGINE + r"""
HX.track('a').devices = [{ name: 'Comp', real: true, index: 0, on: false }];
HX.describeOp = function (op) { return { tool: 'plugin_set_enabled', args: { id: op.trackId, pluginIndex: op.key, enabled: op.after } }; };
HX.liveEngine = { ref: function () {}, send: function () {}, touch: function () {}, afterChange: function () {},
  notTaken: function () { return Promise.resolve('Comp stayed off: the engine did not take the change'); } };
HX.edit({ trackId: 'a', param: 'devOn', key: 0 }, true, 'Comp on').then(function () {
  print(JSON.stringify({ on: HX.track('a').devices[0].on, history: HX.S.history.length, toast: toasts[toasts.length - 1] }));
});
""", ["store.js"])
        self.assertEqual((r["on"], r["history"]), (False, 0))
        self.assertEqual(r["toast"], "Comp stayed off: the engine did not take the change")
        s = read("store.js")
        step = s[s.index("async function step("):]
        self.assertIn("notTaken(Object.assign({}, o, { before: o[back], after: o[key] }), r)", step[:step.index("HX.undo")] if "HX.undo" in step else step)
        self.assertIn("if (op.param === 'devOn') return deviceNotTaken(op, r);", read("live.js"))


class ImportedMidiClipsShowTheirNotes(unittest.TestCase):
    def test_notes_are_read_for_a_midi_region(self):
        s = read("regions.js")
        self.assertIn("else loadNotes(c); }", s)                                  # every clip that is not audio
        self.assertIn("HX.mcp.call('midi_note_list', { regionId: c.id }, { quiet: true })", s)
        self.assertIn("c.notes = HX.notesFromEngine(r, c.len);", s)

    def test_engine_notes_become_the_page_notes(self):
        s = read("regions.js")
        fn = s[s.index("HX.notesFromEngine = function"):s.index("const noteQ = [];")]
        r = run_js(self, "var HX = window.HX = window.HX || {};\n" + fn + r"""
var notes = HX.notesFromEngine({ notes: [
  { note: 38, velocity: 90, startRegionBeats: 1, lengthBeats: 0.25 },
  { note: 36, velocity: 108, startRegionBeats: 0, lengthBeats: 0.5 },
  { note: 42, velocity: 60, startRegionBeats: 3.9, lengthBeats: 1 },      /* runs past the end: cut there */
  { note: 46, velocity: 60, startRegionBeats: 4, lengthBeats: 1 },        /* starts at the end: not heard */
  { note: 49, velocity: 60, startRegionBeats: -2, lengthBeats: 1 },       /* before a trimmed start */
  { note: 51, velocity: 60, startRegionBeats: -0.5, lengthBeats: 1 } ] }, 4);
print(JSON.stringify({ pitches: notes.map(function (n) { return n.pitch; }), first: notes[0], cut: notes[notes.length - 1], empty: HX.notesFromEngine(null, 4).length }));
""", [])
        self.assertEqual(r["pitches"], [36, 51, 38, 42])
        self.assertEqual(r["first"], {"t": 0, "len": 0.5, "pitch": 36, "vel": 108})
        self.assertAlmostEqual(r["cut"]["len"], 0.1, places=6)
        self.assertEqual(r["empty"], 0)

    def test_a_midi_track_with_no_instrument_says_it_is_silent(self):
        a = read("arrange.js")
        self.assertIn("t.kind === 'midi' && t.real && !t.devices.length ? 'MIDI · no instrument: silent'", a)
        self.assertIn("'  · reading notes…'", a)


if __name__ == "__main__":
    unittest.main()
