"""Tempo, the empty-project drop and Undo (2.3.0 audit, group B), on the page's own scripts:
  H1  a tempo or time signature somebody chose is never replaced by the first file dropped
  H2  the tempo an import sets is part of the import's Undo entry; "Apply tempo map" is an entry of its own
  M1  what changes while the first file is being analysed wins
  M2  a leftover chat-card drag never takes over a drop from the Finder (the Arrange side)
  M7  a refused press on the chat card applies nothing, and the messages say what happened
  M8  files that failed to import are named even when the tempo message is up

The engine here is a stand-in that keeps the real one's rules, read from the bundled 2.3.0 engine on its silent Dummy
backend: the undo step names "insert file" / "set tempo map" / "set meter", a step even for a value that did not change,
a new edit emptying redo, tracks that undo does not remove, and no point with both a bar and a time.

The same checks run in Node and, with HX_BROWSER_JOB=1 or Playwright installed, on the whole page in real Chrome.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from tests import _browserjob, _jscheck
from tests.test_browser_chaos_and_perf_v170 import HAVE_PW, INIT, REQUIRED
from tests.test_daw_arrange_batch3 import node_harness, run_node

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "hypnomix" / "app" / "daw" / "js"
SCRIPTS = ("util.js", "timemap.js", "store.js", "mock.js", "tempogrid.js", "regions.js", "transport.js",
           "automation.js", "chat_cards.js", "tempo_map_lane.js")

ENGINE = r"""
HX.arrange = HX.arrange || {};            // arrange.js itself is only in the whole page
window.FakeEngine = function () {
  const E = { name: 'Song', sr: 48000, tempos: [{ bar: 1, beat: 1, bpm: 120 }], meters: [{ bar: 1, d: 4, n: 4 }], tracks: [], undo: [], redo: [], calls: [], seq: 0, failNext: null };
  const copy = (x) => JSON.parse(JSON.stringify(x));
  const state = () => copy({ tempos: E.tempos, meters: E.meters, regions: E.tracks.map((t) => [t.id, t.regions]) });
  const put = (s) => { E.tempos = s.tempos; E.meters = s.meters; const by = new Map(s.regions); E.tracks.forEach((t) => { t.regions = by.get(t.id) || []; }); };
  const step = (n) => { E.undo.push({ n, s: state() }); E.redo = []; };
  const last = (l) => (l.length ? l[l.length - 1].n : '');
  const map = () => ({
    tempos: E.tempos.map((p) => ({ time: (p.bar - 1) * 2, bbt: { bar: p.bar, beat: p.beat || 1, ticks: 0 }, bpm: p.bpm, bpmEnd: p.bpm_end || p.bpm, ramped: !!p.bpm_end })),
    meters: E.meters.map((m) => ({ time: 0, bbt: { bar: m.bar, beat: 1, ticks: 0 }, divisionsPerBar: m.d, noteValue: m.n })),
  });
  E.tools = ['session_import_audio', 'track_remove', 'tempo_set_points', 'tempo_set_meter', 'tempo_get_map', 'session_undo', 'session_redo'];
  E.call = async (name, a) => {
    a = a || {};
    E.calls.push({ name, args: copy(a) });
    if (E.failNext === name) { E.failNext = null; throw new Error(name + ' refused'); }
    if (name === 'session_import_audio') {
      const good = a.paths.filter((p) => !/bad/.test(p)), bad = a.paths.filter((p) => /bad/.test(p));
      if (good.length) step('insert file');
      const imported = good.map((p) => {
        const id = 't' + (++E.seq), nm = p.split('/').pop();
        const g = { regionId: 'r' + E.seq, name: nm, type: 'audio', sourceName: nm, startSample: a.position_samples || 0, lengthSamples: 4 * E.sr };
        let t = a.mode === 'to_track' ? E.tracks.find((x) => x.id === a.track_id) : null;
        if (!t) { t = { id, name: nm, type: 'audio_track', regions: [] }; E.tracks.push(t); }
        t.regions.push(g);
        return { path: p, trackId: t.id, regionId: g.regionId, lengthSamples: g.lengthSamples };
      });
      return { imported, failed: bad.map((p) => ({ path: p, error: 'not an audio file (-32000)' })) };
    }
    if (name === 'tempo_set_points') {
      if (a.points.some((p) => p.bar != null && p.time != null)) throw new Error('each point needs bar (and beat) or time (seconds), not both');
      step('set tempo map');
      const old = E.tempos[0].bpm;
      E.tempos = copy(a.points);
      const moved = [];
      E.tracks.forEach((t) => t.regions.forEach((g) => {
        if (!(g.follow || g.type === 'midi')) return;
        const k = old / E.tempos[0].bpm;
        g.startSample = Math.round(g.startSample * k); g.lengthSamples = Math.round(g.lengthSamples * k);
        if (g.follow) moved.push({ regionId: g.regionId });
      }));
      return Object.assign(map(), { followRegions: moved, undoable: true });
    }
    if (name === 'tempo_set_meter') {
      step('set meter');
      E.meters = E.meters.filter((m) => m.bar !== a.bar).concat({ bar: a.bar, d: a.divisions_per_bar, n: a.note_value }).sort((x, y) => x.bar - y.bar);
      return Object.assign(map(), { undoable: true });
    }
    if (name === 'tempo_get_map') return map();
    if (name === 'session_undo' || name === 'session_redo') {
      const from = name === 'session_undo' ? E.undo : E.redo, to = name === 'session_undo' ? E.redo : E.undo;
      const u0 = E.undo.length, r0 = E.redo.length;
      for (let i = 0; i < (a.count || 1) && from.length; i++) { const x = from.pop(); to.push({ n: x.n, s: state() }); put(x.s); }
      return { undoDepthBefore: u0, undoDepthAfter: E.undo.length, redoDepthBefore: r0, redoDepthAfter: E.redo.length, nextUndo: last(E.undo), nextRedo: last(E.redo) };
    }
    if (name === 'track_remove') { E.tracks = E.tracks.filter((t) => t.id !== a.track_id); return { removed: true }; }
    if (name === 'markers_list') return { markers: [] };
    return {};
  };
  E.plug = () => {
    const M = HX.mcp;
    // the page looks for the real engine every few seconds and says "not connected" when it finds none: never here
    Object.defineProperty(M, 'connected', { get: () => true, set: () => {}, configurable: true });
    M.tools = E.tools; M.has = (n) => E.tools.includes(n); M.call = E.call;
    M.sessionInfo = async () => ({ sessionName: E.name, sampleRate: E.sr, tempoBpm: E.tempos[0].bpm });
    M.tracksList = async () => ({ tracks: [{ id: 'm', name: 'Master', type: 'bus' }].concat(E.tracks.map((t) => ({ id: t.id, name: t.name, type: t.type }))) });
    M.trackInfo = async () => ({ plugins: [], sends: [] });
    M.trackRegions = async (id) => ({ regions: copy((E.tracks.find((t) => t.id === id) || { regions: [] }).regions) });
    HX.editBlocked = () => null;
    // keep watchEngine()'s background /api/daw/state poll from overwriting HX.engineState mid-scenario
    if (HX.api) {
      const origGet = window._appGet = window._appGet || HX.api.get;
      HX.api.get = async (url, ...more) => {
        if (/\/api\/daw\/state(?:\?|$)/.test(String(url || ''))) {
          return Object.assign({ connected: true, created: true }, HX.engineState || {});
        }
        return origGet ? origGet.call(HX.api, url, ...more) : {};
      };
    }
  };
  E.count = (n) => E.calls.filter((c) => c.name === n).length;
  return E;
};
/* the app's own answers: the first file's tempo waits for release() when hold is set */
window.fakeApi = function (first, probe) {
  const A = { hold: false, asked: 0, release() {} };
  HX.api = HX.api || {};
  const rest = window._appPost = window._appPost || HX.api.post || (async () => ({}));   // everything else asks the app
  HX.api.post = async (url, ...more) => {
    if (/first-file$/.test(url)) {
      A.asked++;
      if (A.hold) await new Promise((r) => { A.release = r; });
      return JSON.parse(JSON.stringify(first));
    }
    if (/\/probe$/.test(url)) return probe || { bpm: first.bpm, sample_rate: 48000 };
    return rest.call(HX.api, url, ...more);
  };
  return A;
};
window.FIRST = {
  bpm: 95, steady: false, chosen_name: 'loop95.wav', sample_rate: 48000,
  engine_points: [{ bar: 1, beat: 1, bpm: 95, time: 0 }, { bar: 2, beat: 1, bpm: 97, time: 1.9 }],
  engine_meters: [{ bar: 1, divisions_per_bar: 3, note_value: 4 }],
  map: { bpm: 95, steady: false, bars: [], beats: [] },
};
/* the same without the times, which the engine refuses next to a bar: what is tested then is the rule, not that refusal */
window.PLAIN = Object.assign({}, FIRST, { engine_points: FIRST.engine_points.map(({ time, ...p }) => p) });
window.settle = (ms) => new Promise((r) => setTimeout(r, ms || 20));
window.untilTrue = async (f) => { for (let i = 0; i < 1000 && !f(); i++) await settle(10); if (!f()) throw new Error('never happened: ' + f); };
window.fresh = async function () {
  const E = FakeEngine(); E.name = 'Song' + (++fresh.n); E.plug();
  HX.engineState = { created: true }; HX._dragChatCard = null;
  HX.S.session = null; HX.S.history = []; HX.S.future = [];
  HX.preserveHistoryWindow && await HX.loadFromEngine(); await settle();
  HX.S.history = []; HX.S.future = [];
  window.toasts = [];
  HX.toast = (msg, ms, o) => { toasts.push({ msg: String(msg), actions: (o && o.actions) || [] }); };
  return E;
};
fresh.n = 0;
window.now = (E) => ({ page: HX.S.session.tempo, meter: HX.S.session.meter.join('/'), engine: E.tempos.map((p) => p.bpm), engMeter: E.meters.map((m) => m.d + '/' + m.n).join(' '), tracks: E.tracks.length, clips: E.tracks.reduce((n, t) => n + t.regions.length, 0), undo: E.undo.map((x) => x.n), hist: HX.S.history.map((h) => h.label) });
"""

# every scenario returns plain data; the assertions are shared by Node and Chrome
SCENARIOS = {
    "h1_chosen_tempo": r"""
      const out = {};
      const drop = async (setup) => {
        const E = await fresh(); const A = fakeApi(FIRST);
        await setup(E); const before = now(E);
        await HX.importAudio(['/x/loop95.wav'], { beat: 0 });
        return { before: [before.page, before.meter, before.engine], after: [now(E).page, now(E).meter, now(E).engine], asked: A.asked, toast: toasts.length && toasts[toasts.length - 1].msg };
      };
      out.plain = await drop(async () => {});
      out.typed140 = await drop(async () => { await HX.tempo.setBpm(140); await HX.loadFromEngine(); });
      out.typed120 = await drop(async () => { await HX.tempo.setBpm(120); await HX.loadFromEngine(); });
      out.typedMeter = await drop(async () => { await HX.tempo.setMeter('4/4'); await HX.loadFromEngine(); });
      out.lane = await drop(async () => { await HX.auto.loadTempo(); await HX.auto.commitTempoPoints([{ bar: 1, beat: 1, bpm: 120 }], 'x'); await HX.auto.commitTempoPoints([{ bar: 1, beat: 1, bpm: 121 }], 'y'); await HX.auto.commitTempoPoints([{ bar: 1, beat: 1, bpm: 120 }], 'z'); await HX.loadFromEngine(); });
      out.engineTempo = await drop(async (E) => { E.tempos = [{ bar: 1, beat: 1, bpm: 140 }]; await HX.loadFromEngine(); });
      out.engineMeter = await drop(async (E) => { E.meters = [{ bar: 1, d: 6, n: 8 }]; await HX.loadFromEngine(); await settle(); });
      out.reopened = await drop(async () => { HX.engineState = { created: false }; });
      /* another session starts clean: the choice stays with the session it was made in */
      const E = await fresh(); await HX.tempo.setBpm(140); E.name = 'Other'; E.tempos = [{ bar: 1, beat: 1, bpm: 120 }];
      await HX.loadFromEngine(); await settle();
      out.otherSession = HX.isProjectEmptyForTempoDrop();
      return out;
    """,
    "meter_undo": r"""
      const out = {}; const E = await fresh(); E.tempos = [{ bar: 1, beat: 1, bpm: 96 }, { bar: 3, beat: 1, bpm: 120 }];
      await HX.loadFromEngine(); await settle(); HX.S.history = [];
      const at = () => [E.tempos.map((p) => [p.bar, p.beat, p.bpm]), HX.S.session.meter.join('/'), HX.S.history.map((h) => h.label)];
      out.before = at();
      await HX.tempo.setMeter('3/4'); await settle(); out.done = at(); out.toast = toasts[toasts.length - 1].msg;
      await HX.undo(); await settle(); out.undone = at();
      await HX.redo(); await settle(); out.redone = at();
      return out;
    """,
    "typed_undo": r"""
      const out = {}; const E = await fresh();
      const at = () => [E.tempos.map((p) => p.bpm), HX.S.session.tempo, !!HX.S.session._userSetTempo, HX.S.history.map((h) => h.label), E.undo.length];
      out.before = at();
      await HX.tempo.setBpm(100); await settle(); out.typed = at();
      await HX.tempo.setBpm(101); await HX.tempo.setBpm(102); await settle(); out.turned = at();   // a knob: many in a row
      await HX.undo(); await settle(); out.undone = at();
      await HX.redo(); await settle(); out.redone = at();
      HX.S.history[0].t -= 5000; await HX.tempo.setBpm(140); await settle(); out.later = HX.S.history.map((h) => h.label);
      out.refused = toasts.map((t) => t.msg).filter((m) => /Not undone|Not redone/.test(m));
      return out;
    """,
    "h2_import_undo": r"""
      const E = await fresh(); fakeApi(FIRST); const out = {};
      await HX.importAudio(['/x/loop95.wav'], { beat: 0 });
      out.done = now(E); out.steps = HX.S.history[0].ops[0].engineSteps;
      await HX.undo(); await settle();
      out.undone = now(E); out.sent = E.count('tempo_set_points') + E.count('tempo_set_meter'); out.redoLeft = E.redo.length;
      out.flags = [!!HX.S.session._userSetTempo, HX.isProjectEmptyForTempoDrop()];
      await HX.redo(); await settle();
      out.redone = now(E); out.sentAfterRedo = E.count('tempo_set_points') + E.count('tempo_set_meter');
      out.toasts = toasts.map((t) => t.msg);
      return out;
    """,
    "h2_toast_buttons": r"""
      const E = await fresh(); fakeApi(FIRST); const out = {};
      await HX.importAudio(['/x/loop95.wav'], { beat: 0 });
      const t = toasts.find((x) => /Tempo set from/.test(x.msg)); out.buttons = t.actions.map((a) => a.label);
      await t.actions[1].onClick(); out.fixed = now(E);
      await HX.undo(); await settle(); out.fixedUndone = now(E);
      await t.actions[0].onClick(); out.back = now(E);
      await HX.undo(); await settle(); out.backUndone = now(E);
      await HX.undo(); await settle(); out.all = now(E);
      const n = E.calls.length; await t.actions[0].onClick(); out.lateSent = E.calls.length - n; out.late = toasts[toasts.length - 1].msg;
      return out;
    """,
    "h2_refused_half_way": r"""
      const E = await fresh(); fakeApi(PLAIN); const out = {};
      E.failNext = 'tempo_set_meter';
      await HX.importAudio(['/x/loop95.wav'], { beat: 0 });
      out.after = now(E); out.steps = HX.S.history[0].ops[0].engineSteps || null;
      await HX.undo(); await settle(); out.undone = now(E);
      return out;
    """,
    "h2_apply_map": r"""
      const out = {}; const E = await fresh(); fakeApi(FIRST);
      E.tracks = [
        { id: 'a', name: 'Loop', type: 'audio_track', regions: [{ regionId: 'ra', name: 'Loop', type: 'audio', sourceName: 'l.wav', startSample: 96000, lengthSamples: 96000, follow: true }] },
        { id: 'v', name: 'Vox', type: 'audio_track', regions: [{ regionId: 'rv', name: 'Vox', type: 'audio', sourceName: 'v.wav', startSample: 96000, lengthSamples: 96000 }] },
        { id: 'k', name: 'Keys', type: 'midi_track', regions: [{ regionId: 'rk', name: 'Keys', type: 'midi', startSample: 96000, lengthSamples: 96000 }] }];
      await HX.loadFromEngine(); await settle(); HX.S.history = [];
      HX.tempoMapLane.loadFromResult(Object.assign({}, FIRST.map, { engine_points: FIRST.engine_points, engine_meters: FIRST.engine_meters }), { silent: true });
      out.ok = await HX.tempoMapLane.applyToSession(); out.lane = now(E); out.laneToast = toasts[toasts.length - 1].msg;
      await HX.undo(); await settle(); out.laneUndone = now(E);
      await HX.redo(); await settle(); out.laneRedone = now(E);
      await HX.undo(); await settle();
      /* only the voice left: nothing follows the tempo */
      E.tracks = E.tracks.filter((t) => t.id === 'v'); await HX.loadFromEngine(); await settle(); HX.S.history = [];
      await HX.tempoMapLane.applyToSession(); out.quietToast = toasts[toasts.length - 1].msg;
      await HX.undo(); await settle();
      E.failNext = 'tempo_set_points'; toasts.length = 0;
      out.refused = await HX.tempoMapLane.applyToSession(); out.refusedToast = toasts.map((t) => t.msg); out.refusedNow = now(E);
      return out;
    """,
    "h2_lane_edit_undo": r"""
      const E = await fresh(); const out = {};
      await HX.auto.loadTempo(); await HX.auto.commitTempoPoints([{ bar: 1, beat: 1, bpm: 133 }], 'Edit tempo');
      out.done = now(E); await HX.undo(); await settle(); out.undone = now(E); out.toast = toasts[toasts.length - 1].msg;
      return out;
    """,
    "m1_race": r"""
      const out = {};
      const race = async (meanwhile) => {
        const E = await fresh(); const A = fakeApi(PLAIN); A.hold = true;
        const p = HX.importAudio(['/x/loop95.wav'], { beat: 0 });
        await untilTrue(() => A.asked === 1);
        const q = await meanwhile(E, A); A.release(); await p; if (q) await q; await settle();
        return now(E);
      };
      out.typed = await race(async () => { await HX.tempo.setBpm(140); });
      out.typedNotYetSent = await race(async (E) => {
        const call = E.call; let go; const gate = new Promise((r) => { go = r; });
        HX.mcp.call = async (n, a) => { if (n === 'tempo_get_map' && !gate.done) await gate; return call(n, a); };
        const p = HX.tempo.setBpm(140); setTimeout(() => { gate.done = true; go(); }, 60); return { then: (r) => p.then(r) };
      });
      out.meter = await race(async () => { await HX.tempo.setMeter('6/8'); });
      out.second = await race(async (E, A) => { A.hold = false; await HX.importAudio(['/x/two.wav'], { beat: 0 }); });
      out.undone = await race(async () => { await HX.undo(); });
      out.other = await race(async (E) => { E.name = 'Elsewhere'; E.tracks = []; E.undo = []; HX.S.history = []; await HX.loadFromEngine(); });
      return out;
    """,
    "m7_card": r"""
      const out = {}; const E = await fresh(); fakeApi(FIRST);
      const card = { id: 'c', card: 'ab', data: Object.assign({}, FIRST) };
      const press = async (res, id) => { HX.emit('chat-card-action', { card, actionId: id || 'apply', value: null, res }); await settle(60); return now(E); };
      out.refused = await press({ ok: false, error: 'already answered' });
      out.noAnswer = await press(undefined);
      out.other = await press({ ok: true }, 'keep_editing');
      await press({ ok: true }); await untilTrue(() => now(E).hist.length && toasts.length); out.ok = now(E); out.toast = toasts.map((t) => t.msg);
      await HX.undo(); await settle(); out.undone = now(E);
      return out;
    """,
    "m8_failed": r"""
      const E = await fresh(); fakeApi(FIRST);
      const r = await HX.importAudio(['/x/loop95.wav', '/x/bad.txt'], { beat: 0 });
      return { shown: !!r._tempoToastShown, failures: !!r._failuresShown, last: toasts[toasts.length - 1].msg };
    """,
}


class Checks:
    """What each scenario has to show. `self.run_js(name)` is Node or Chrome."""

    def test_h1_a_chosen_tempo_is_never_replaced(self):
        r = self.run_js("h1_chosen_tempo")
        self.assertEqual(r["plain"]["after"], [95, "3/4", [95, 97]])          # the feature itself still works
        for k in ("typed140", "typed120", "typedMeter", "lane", "engineTempo", "engineMeter", "reopened"):
            with self.subTest(k):
                self.assertEqual(r[k]["after"], r[k]["before"])
                self.assertEqual(r[k]["asked"], 0)
        self.assertEqual(r["typed140"]["after"], [140, "4/4", [140]])
        self.assertIn("the song is 140", r["typed140"]["toast"])
        self.assertTrue(r["otherSession"])

    def test_a_new_time_signature_is_one_undo_and_keeps_tempo_changes_on_the_music(self):
        r = self.run_js("meter_undo")
        was = [[1, 1, 96], [3, 1, 120]]
        self.assertEqual(r["before"], [was, "4/4", []])
        # eight beats in, as before: bar 3, beat 3 of bars of three (the engine alone would leave it at bar 3, two beats early)
        self.assertEqual(r["done"], [[[1, 1, 96], [3, 3, 120]], "3/4", ["Time signature 3/4"]])
        self.assertIn("The beats stay on the music", r["toast"])
        self.assertEqual(r["undone"], [was, "4/4", []])
        self.assertEqual(r["redone"], r["done"])

    def test_a_typed_tempo_can_be_undone(self):
        """it was missing from the Undo list: the engine had the step, so Undo then refused every edit before it"""
        r = self.run_js("typed_undo")
        self.assertEqual(r["before"], [[120], 120, False, [], 0])
        self.assertEqual(r["typed"], [[100], 100, True, ["Tempo: 100 BPM"], 1])
        self.assertEqual(r["turned"], [[102], 102, True, ["Tempo: 102 BPM"], 3])
        self.assertEqual(r["undone"], r["before"])
        self.assertEqual(r["redone"], r["turned"])
        self.assertEqual(r["later"], ["Tempo: 102 BPM", "Tempo: 140 BPM"])
        self.assertEqual(r["refused"], [])

    def test_h2_one_undo_takes_back_the_import_and_its_tempo(self):
        r = self.run_js("h2_import_undo")
        self.assertEqual(r["steps"], ["insert file", "set meter", "set tempo map"])      # the bars first: the points name bars
        self.assertEqual((r["done"]["page"], r["done"]["meter"], r["done"]["clips"]), (95, "3/4", 1))
        self.assertEqual(r["undone"], {"page": 120, "meter": "4/4", "engine": [120], "engMeter": "4/4", "tracks": 0, "clips": 0, "undo": [], "hist": []})
        self.assertEqual(r["sent"], 2)                       # nothing new was sent to take the tempo back
        self.assertEqual(r["redoLeft"], 3)
        self.assertEqual(r["flags"], [False, True])          # as empty as before the drop
        self.assertEqual((r["redone"]["page"], r["redone"]["meter"], r["redone"]["engine"]), (95, "3/4", [95, 97]))
        self.assertEqual(r["sentAfterRedo"], 4)              # the engine cannot bring removed tracks back: the import runs again, with its tempo
        self.assertFalse([t for t in r["toasts"] if "Not undone" in t or "Not redone" in t])

    def test_h2_the_buttons_of_the_tempo_message_are_undo_steps_too(self):
        r = self.run_js("h2_toast_buttons")
        self.assertEqual(r["buttons"], ["Undo", "Keep a fixed tempo"])
        self.assertEqual((r["fixed"]["engine"], r["fixed"]["clips"]), ([95], 1))
        self.assertEqual(r["fixedUndone"]["engine"], [95, 97])
        self.assertEqual((r["back"]["engine"], r["back"]["meter"], r["back"]["clips"]), ([120], "4/4", 1))
        self.assertEqual(r["backUndone"]["engine"], [95, 97])
        self.assertEqual((r["all"]["engine"], r["all"]["clips"], r["all"]["undo"]), ([120], 0, []))
        self.assertEqual(r["lateSent"], 0)
        self.assertIn("left as it is", r["late"])

    def test_h2_a_tempo_refused_half_way_leaves_only_the_import(self):
        r = self.run_js("h2_refused_half_way")
        self.assertEqual((r["after"]["page"], r["after"]["engine"], r["after"]["undo"]), (120, [120], ["insert file"]))
        self.assertIsNone(r["steps"])
        self.assertEqual((r["undone"]["clips"], r["undone"]["undo"]), (0, []))

    def test_h2_m7_apply_tempo_map_is_one_undo_step_and_says_what_moved(self):
        r = self.run_js("h2_apply_map")
        self.assertTrue(r["ok"])
        self.assertEqual((r["lane"]["engine"], r["lane"]["meter"], r["lane"]["hist"]), ([95, 97], "3/4", ["Apply tempo map"]))
        self.assertIn("1 follow-tempo audio clip was re-fitted, 1 MIDI clip moved with the bars", r["laneToast"])
        self.assertEqual((r["laneUndone"]["engine"], r["laneUndone"]["page"], r["laneUndone"]["meter"], r["laneUndone"]["undo"]), ([120], 120, "4/4", []))
        self.assertEqual((r["laneRedone"]["engine"], r["laneRedone"]["page"]), ([95, 97], 95))
        self.assertIn("no clip was moved or stretched", r["quietToast"])
        self.assertIs(r["refused"], False)
        self.assertEqual(len(r["refusedToast"]), 1)
        self.assertIn("was not applied: tempo_set_points refused", r["refusedToast"][0])
        self.assertEqual((r["refusedNow"]["engine"], r["refusedNow"]["hist"]), ([120], []))

    def test_h2_a_tempo_lane_edit_is_undone(self):
        r = self.run_js("h2_lane_edit_undo")
        self.assertEqual((r["done"]["engine"], r["done"]["page"]), ([133], 133))
        self.assertEqual((r["undone"]["engine"], r["undone"]["page"], r["undone"]["undo"]), ([120], 120, []))
        self.assertIn("Undo: ", r["toast"])

    def test_m1_what_happens_during_the_analysis_wins(self):
        r = self.run_js("m1_race")
        self.assertEqual((r["typed"]["engine"], r["typed"]["page"]), ([140], 140))
        self.assertEqual((r["typedNotYetSent"]["engine"], r["typedNotYetSent"]["page"]), ([140], 140))
        self.assertEqual((r["meter"]["engine"], r["meter"]["engMeter"]), ([120], "6/8"))
        self.assertEqual((r["second"]["engine"], r["second"]["clips"]), ([120], 2))
        self.assertEqual((r["undone"]["engine"], r["undone"]["clips"], r["undone"]["undo"]), ([120], 0, []))
        self.assertEqual((r["other"]["engine"], r["other"]["undo"]), ([120], []))

    def test_m7_a_refused_press_applies_nothing(self):
        r = self.run_js("m7_card")
        for k in ("refused", "noAnswer", "other"):
            self.assertEqual((r[k]["engine"], r[k]["hist"], r[k]["undo"]), ([120], [], []), k)
        self.assertEqual((r["ok"]["engine"], r["ok"]["hist"]), ([95, 97], ["Apply tempo map"]))
        self.assertEqual(len(r["toast"]), 1)
        self.assertNotIn("audio untouched", r["toast"][0])
        self.assertEqual((r["undone"]["engine"], r["undone"]["undo"]), ([120], []))

    def test_m8_the_tempo_message_names_the_files_that_failed(self):
        r = self.run_js("m8_failed")
        self.assertTrue(r["shown"] and r["failures"])
        self.assertIn("Tempo set from", r["last"])
        self.assertIn("1 file failed: not an audio file", r["last"])


class InNode(Checks, unittest.TestCase):
    def run_js(self, name):
        _jscheck.need_runner(self)
        body = ENGINE + "\n(async () => { const r = await (async () => {" + SCENARIOS[name] + "})(); console.log(JSON.stringify(r)); process.exit(0); })().catch((e) => { console.error(e.stack || e); process.exit(1); });"
        return run_node(self, node_harness(body, *SCRIPTS))


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed")
class InChrome(Checks, unittest.TestCase):
    """The whole page in real Google Chrome, muted. The engine is the stand-in above: nothing here can make a sound."""

    @classmethod
    def setUpClass(cls):
        from tests.test_api_fuzz_and_auth_v170 import AppServer
        cls.pw, cls.browser = _browserjob.start_chrome(args=["--mute-audio"])
        cls.srv = AppServer()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.srv.close()

    def page(self):
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(getattr(e, "stack", "") or e)[:900]))
        page.add_init_script(INIT)
        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => !!(window.HX && HX.setView && HX.tempoMapLane && HX.arrange && HX.importAudio)", timeout=30000)
        page.wait_for_timeout(600)
        demo = page.locator("#noEngine button", has_text="demo song").first
        if demo.is_visible():
            demo.click()
            page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)
        page.evaluate("() => HX.setView('arrange')")
        page.wait_for_timeout(300)
        page.evaluate("() => {" + ENGINE + "}")
        return page

    def run_js(self, name):
        r = self.page().evaluate("async () => {" + SCENARIOS[name] + "}")
        self.assertEqual(self.errors, [])
        return r

    DROP = r"""
      const drop = async (types, data, files) => {
        const lanes = document.querySelector('.arr-lanes').getBoundingClientRect();
        const ev = new Event('drop', { bubbles: true, cancelable: true });
        const put = (k, v) => Object.defineProperty(ev, k, { value: v });
        put('clientX', lanes.left + 40); put('clientY', lanes.top + 60);
        put('dataTransfer', { types, files: files || [], items: [], getData: (t) => (data || {})[t] || '' });
        document.querySelector('.arr-body').dispatchEvent(ev); await settle(80);
      };
      const CARD = 'application/x-hypnomix-chat-card';
      const got = []; const E = await fresh(); fakeApi(FIRST);
      const real = HX.importAudio;
      HX.uploadForImport = async (f) => ({ path: '/up/' + f.name, name: f.name });
      HX.importAudio = async (paths) => { got.push(paths); return { imported: paths, failed: [] }; };
    """

    def test_m2_a_leftover_card_drag_does_not_take_a_finder_drop(self):
        r = self.page().evaluate("async () => {" + self.DROP + r"""
          const stale = () => { HX._dragChatCard = { name: 'Old.wav', path: '/chat/Old.wav', seconds: 2 }; };
          const out = {};
          stale(); out.hint = HX.arrange._computeDropTarget({ clientX: 500, clientY: 300, dataTransfer: { types: ['Files'], files: [{ name: 'a.wav' }] } }).hint;
          await drop(['Files'], {}, [new File(['x'], 'mine.wav')]); out.finder = got.splice(0); out.cleared = HX._dragChatCard;
          stale(); await drop(['text/plain'], {}); out.text = got.splice(0); out.textCleared = HX._dragChatCard;
          stale(); HX.insertPlugin = async () => {}; await drop(['application/x-hypnomix-plugin'], {}); out.plug = got.splice(0); out.plugCleared = HX._dragChatCard;
          stale(); await drop([CARD], { [CARD]: JSON.stringify({ name: 'New.wav', path: '/chat/New.wav' }) }); out.card = got.splice(0); out.cardCleared = HX._dragChatCard;
          return out;
        }""")
        self.assertEqual(self.errors, [])
        self.assertEqual(r["finder"], [["/up/mine.wav"]])
        self.assertEqual(r["text"], [])
        self.assertEqual(r["plug"], [])
        self.assertEqual(r["card"], [["/chat/New.wav"]])
        self.assertNotIn("Old", r["hint"] or "")
        for k in ("cleared", "textCleared", "plugCleared", "cardCleared"):
            self.assertIsNone(r[k], k)

    def test_m8_a_drop_reports_failed_files_under_a_tempo_message(self):
        r = self.page().evaluate("async () => {" + self.DROP + r"""
          const two = [new File(['x'], 'loop95.wav'), new File(['x'], 'bad.wav')], out = {};
          HX.importAudio = real; await drop(['Files'], {}, two);
          await untilTrue(() => toasts.length && !/^Importing/.test(toasts[toasts.length - 1].msg)); out.whole = toasts.map((t) => t.msg);
          /* an import that put up a message without naming them (another caller's) is still reported */
          toasts.length = 0; HX.importAudio = async () => ({ imported: ['/up/a'], failed: [{ error: 'no' }], _tempoToastShown: true });
          await drop(['Files'], {}, two); out.bare = toasts.map((t) => t.msg);
          toasts.length = 0; HX.importAudio = async () => ({ imported: ['/up/a'], failed: [], _tempoToastShown: true });
          await drop(['Files'], {}, two); out.clean = toasts.map((t) => t.msg);
          return out;
        }""")
        self.assertEqual(self.errors, [])
        self.assertIn("1 file failed", r["whole"][-1])
        self.assertIn("Tempo set from", r["whole"][-1])
        self.assertIn("1 failed", r["bare"][-1])
        self.assertFalse([t for t in r["clean"] if t.startswith("Imported")])


class ChosenTempoOutsideTheTransport(unittest.TestCase):
    """The other places that write a tempo say so (their own scripts need too much of the page to run here)."""

    def test_capture_midi_knob_and_groove_drummer_mark_the_tempo_as_chosen(self):
        for name in ("capture_midi.js", "midi_map.js", "groove_drummer.js"):
            self.assertIn("_userSetTempo = true", (JS / name).read_text(encoding="utf-8"), name)

    def test_the_groove_drummer_answers_whether_it_set_the_tempo(self):
        from unittest import mock

        from hypnomix.app import daw as DW
        from hypnomix.app import daw_groove_drummer as GD
        song = {"style": sorted(GD.GD.STYLES)[0], "bpm": 95, "clips": [], "locators": []}
        for ok, sync, want in ((True, True, True), (False, True, False), (True, False, False)):
            eng = mock.Mock()
            eng.connected.return_value = True
            eng.tools.return_value = [{"name": "tempo_set_points"}, {"name": "track_add_midi"}]
            answer = lambda e, tool, args: ((ok, {}) if tool == "tempo_set_points" else (True, {"track_id": "7"}))
            with mock.patch.object(DW, "ENGINE", eng), mock.patch.object(GD, "_engine_call", side_effect=answer):
                self.assertIs(GD.apply_song_to_engine(song, None, sync_tempo=sync)["tempo_set"], want)

    def test_the_groove_drummer_makes_one_track_with_the_ids_the_engine_gives(self):
        from unittest import mock

        from hypnomix.app import daw as DW
        from hypnomix.app import daw_groove_drummer as GD
        song = {"style": sorted(GD.GD.STYLES)[0], "bpm": 95, "clips": [], "locators": []}
        eng = mock.Mock()
        eng.connected.return_value = True
        eng.tools.return_value = [{"name": n} for n in ("track_add_midi", "tracks_add", "plugin_add_by_unique_id", "plugin_set_property")]
        calls = []

        def answer(e, tool, args):
            calls.append((tool, args))
            return True, ({"trackId": "7", "instrument": {"processorId": "9", "pluginIndex": 0}} if tool == "track_add_midi" else {})
        kit = {"label": "Studio", "sfz_path": "/k.sfz"}
        with mock.patch.object(DW, "ENGINE", eng), mock.patch.object(GD, "_engine_call", side_effect=answer):
            got = GD.apply_song_to_engine(song, kit)
        self.assertEqual((got["track_id"], got["kit_loaded"]), ("7", True))
        self.assertEqual([t for t, _ in calls], ["track_add_midi", "plugin_set_property"])      # no second, empty track

    def test_the_app_says_whether_it_made_the_session(self):
        from hypnomix.app import daw as DW
        e = DW.Engine(attach_url="http://127.0.0.1:9/mcp")
        self.assertIs(e.status()["created"], False)
        e.new = ("/x", "Song")
        self.assertIs(e.status()["created"], True)
        e.new, e.session, e.made = None, "/x/Song/Song.ardour", "/x/Song/Song.ardour"
        self.assertIs(e.status()["created"], True)
        e.session = "/x/Old/Old.ardour"                       # another one was opened
        self.assertIs(e.status()["created"], False)


if __name__ == "__main__":
    unittest.main()
