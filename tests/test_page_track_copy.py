"""daw/js/track_copy.js: a split clip, a printed clip and a duplicated track keep what the engine did to the original. Run in
node (tests/_pagejs.py) with a small engine that knows effects, sends, faders and clips; every call is checked against the
tools of the shipped engine."""
import json
import unittest

from tests import _pagejs

SETUP = """
P.load(['util.js', 'engine_job.js', 'track_copy.js', 'stem_batch.js']);
const known = JSON.parse(require('fs').readFileSync(%s, 'utf8'));
const calls = [];
const R = {                                            // the tracks of the song
  a: { id: 'a', type: 'audio_track', in: 2, fader: -5, pan: 0.3, plugins: [], sends: [], lines: {} },
  b: { id: 'b', type: 'bus', in: 2, fader: 0, pan: 0.5, plugins: [], sends: [], lines: {} },
  s1: { id: 's1', type: 'audio_track', in: 2, fader: 0, pan: 0.5, plugins: [], sends: [], lines: {} } };
const plug = (uid, params, more) => Object.assign({ uid, params, postFader: false, enabled: true }, more);
let chain = null, refuse = () => '';
const T = {
  track_get_info: (a) => { const t = R[a.id]; return { id: t.id, name: t.id, type: t.type, panMode: 'stereo_balance', panWidth: null, delayMs: 0, crossfadeAssign: 'none',
    fader: { db: t.fader }, pan: { position: t.pan }, sends: t.sends, plugins: t.plugins.map((p, i) => ({ index: i, name: p.uid, displayName: p.uid, postFader: p.postFader, enabled: p.enabled })) }; },
  track_get_io: (a) => ({ inputs: Array(R[a.track_id].in).fill([]), outputs: [['Master 1'], ['Master 2']] }),
  plugin_list_available: () => ({ plugins: [{ uniqueId: 'comp', type: 'lv2' }, { uniqueId: 'eq', type: 'lv2' }] }),
  plugin_get_description: (a) => { const p = R[a.id].plugins[a.pluginIndex]; return { plugin: { uniqueId: p.uid }, parameters: p.params.map((v, index) => ({ index, isInput: true, currentValue: v })) }; },
  plugin_add_by_unique_id: (a) => { const l = R[a.id].plugins, at = l.filter((p) => !p.postFader).length; l.splice(at, 0, plug(a.uniqueId, [0, 0])); return { pluginIndex: at }; },
  plugin_set_parameter_by_index_value: (a) => { R[a.id].plugins[a.pluginIndex].params[a.parameterIndex] = a.value; },
  plugin_set_enabled: (a) => { R[a.id].plugins[a.pluginIndex].enabled = a.enabled; },
  plugin_set_position: (a) => { const l = R[a.id].plugins, p = l.splice(a.pluginIndex, 1)[0]; p.postFader = a.postFader; l.push(p); },
  plugin_get_files: () => ({ files: [] }), plugin_get_sidechain: () => ({ sidechains: [] }), vca_list: () => ({ vcas: [] }), rack_list: () => ({ racks: [] }),
  track_add_send: (a) => { R[a.id].sends.push({ index: R[a.id].sends.length, targetRouteId: a.targetId, db: a.db, postFader: a.postFader, after: R[a.id].plugins.length }); },
  track_set_fader_db: (a) => { R[a.id].fader = a.db; }, track_set_pan: (a) => { R[a.id].pan = a.position; },
  automation_list: (a) => ({ controls: a.only_automated ? Object.keys(R[a.track_id].lines).map((control) => ({ control, points: 3 })) : [{ control: 'gain' }] }),
  automation_get: (a) => ({ pointList: R[a.track_id].lines[a.control] || [] }),
  automation_write: (a) => { const no = refuse(a); if (no) throw new Error(no); R[a.track_id].lines[a.control] = a.points; },
};
HX.mcp.tools = Object.keys(known);
HX.mcp.call = async (tool, args) => {
  const spec = known[tool];
  if (!spec) throw new Error('no such tool: ' + tool);
  Object.keys(args || {}).forEach((k) => { if (!spec.args.includes(k)) throw new Error(tool + ' has no ' + k); });
  spec.required.forEach((k) => { if (args[k] == null) throw new Error(tool + ' needs ' + k); });
  calls.push([tool, args]);
  if (!T[tool]) throw new Error('the test does not know ' + tool);
  return JSON.parse(JSON.stringify(T[tool](args) || {}));
};
HX.api = { inApp: true, post: async (url, body) => (url === '/api/daw/track-chain' ? chain : url === '/api/daw/clip-line' ? { ok: true, points: [[0, 1], [48000, 0.5]], fade_in: 'slow', fade_out: 'linear' } : null) };
const call = (t, a) => HX.mcp.call(t, a);
""" % json.dumps(_pagejs.FIXTURE.as_posix())


class TheStrip(unittest.TestCase):
    def test_effects_sends_fader_and_pan_come_over_in_the_order_of_the_original(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  R.a.plugins = [plug('comp', [3, 0]), plug('eq', [0, 7], { enabled: false }), plug('comp', [5, 5], { postFader: true })];
  R.a.sends = [{ index: 0, targetRouteId: 'ret', db: -6, postFader: false }, { index: 1, name: 'key', db: 0, postFader: false }, { index: 2, targetRouteId: 'ret2', db: -9, postFader: true }];
  chain = { sides: 2, chain: [['plugin', 0], ['send', 0], ['send', 1], ['plugin', 1], ['fader', 0], ['plugin', 2], ['send', 2]] };
  const left = await HX.trackCopy.strip(call, 'a', 'b');
  out({ left, b: R.b });
});
""")
        b = r["b"]
        self.assertEqual(r["left"], [])
        self.assertEqual([(p["uid"], p["params"], p["postFader"], p["enabled"]) for p in b["plugins"]],
                         [("comp", [3, 0], False, True), ("eq", [0, 7], False, False), ("comp", [5, 5], True, True)])
        # the first send stands between the two effects, and the feed of a sidechain is no send of the copy
        self.assertEqual([(s["targetRouteId"], s["db"], s["postFader"], s["after"]) for s in b["sends"]], [("ret", -6, False, 1), ("ret2", -9, True, 3)])
        self.assertEqual((b["fader"], b["pan"]), (-5, 0.3))

    def test_one_side_on_a_strip_with_two_is_as_loud_on_both_sides(self):
        """The engine plays a one-sided track through its pan law; the group of its stems has a balance."""
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const at = [0, 0.2, 0.5, 0.9, 1].map((p) => {
    const b = HX.trackCopy.asBalance(p), s = HX.trackCopy.monoSides(p), g = Math.pow(10, b.db / 20);
    return [s.l, s.r, g * Math.min(1, 2 * b.position), g * Math.min(1, 2 * (1 - b.position))];
  });
  chain = { sides: 1, chain: [['fader', 0]] };
  R.a.pan = 0.5; R.a.in = 1;
  R.a.sends = [];
  await HX.trackCopy.strip(call, 'a', 'b');
  R.s1.in = 1;
  out({ at, fader: R.b.fader, low: await HX.trackCopy.monoDb(call, 's1'), wide: await HX.trackCopy.monoDb(call, 'b') });
});
""")
        for left, right, l2, r2 in r["at"]:
            self.assertAlmostEqual(left, l2, places=6)
            self.assertAlmostEqual(right, r2, places=6)
        self.assertAlmostEqual(r["at"][1][0], 0.3331, places=3)       # as measured in the engine
        self.assertAlmostEqual(r["at"][1][1], 0.9331, places=3)
        self.assertAlmostEqual(r["fader"], -8.0, places=4)
        self.assertAlmostEqual(r["low"], 3.0, places=4)
        self.assertEqual(r["wide"], 0)

    def test_a_volume_line_goes_to_the_stems_and_one_that_is_refused_is_named(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const line = [{ time: 0, value: -5 }, { time: 1, value: -6 }, { time: 2, value: -7 }, { time: 3, value: -5 }];
  R.a.lines = { gain: line };
  chain = { sides: 2, chain: [['fader', 0]] };
  refuse = (a) => (a.track_id === 'b' ? 'the fader of a group is never automated' : '');
  const left = await HX.trackCopy.strip(call, 'a', 'b', [{ id: 's1', db: 0 }]);
  const wrote = calls.filter((c) => c[0] === 'automation_write').map((c) => c[1]);
  const faders = [R.b.fader, R.s1.fader];
  R.a.plugins = [plug('comp', [1, 1])]; R.b.plugins = []; chain = { sides: 2, chain: [['plugin', 0], ['fader', 0]] };
  out({ left, wrote, faders, words: HX.trackCopy.words(await HX.trackCopy.strip(call, 'a', 'b', [{ id: 's1', db: 0 }])), after: R.b.fader });
});
""")
        self.assertEqual(r["left"], [])
        self.assertEqual([(w["track_id"], w["curve"], [p["time"] for p in w["points"]]) for w in r["wrote"]], [("s1", "s_curve", [0, 2, 3])])
        self.assertEqual(r["faders"], [0, -5])
        self.assertEqual(r["words"], "the automation of the volume")   # an effect stands before the fader: not the same on each stem
        self.assertEqual(r["after"], -5)


class TheClip(unittest.TestCase):
    CLIPS = """
const G = { old: { startSample: 40000, endSample: 90000, sourceStartSamples: 1000, fadeInSamples: 500, fadeOutSamples: 700, envelopeActive: true, fx_count: 0, audio: { gainDb: -4, polarityInverted: true } },
  neu: { startSample: 40000, endSample: 90000, sourceStartSamples: 0, fadeInSamples: 64, fadeOutSamples: 64, audio: { gainDb: 0, polarityInverted: false } } };
let warp = { warped: false };
Object.assign(T, { region_get_info: (a) => G[a.regionId], region_get_warp: () => warp, region_set_gain_db: () => null, region_set_fades: () => null, region_set_envelope: () => null,
  region_set_warp: () => null, region_resize_samples: () => null, region_move_to_sample: () => null });
const did = () => calls.filter((c) => !/_get_/.test(c[0]));
"""

    def test_gain_fades_and_line_come_over(self):
        r = _pagejs.run(self, SETUP + self.CLIPS + "run(async () => { out({ left: await HX.trackCopy.clip(call, 'old', 'neu'), did: did() }); });")
        self.assertEqual(r["left"], [])
        self.assertEqual(r["did"], [
            ["region_set_gain_db", {"regionId": "neu", "db": -4, "invertPolarity": True}],
            ["region_set_fades", {"region_id": "neu", "fade_in_samples": 500, "fade_out_samples": 700, "shape_in": "slow", "shape_out": "linear"}],
            ["region_set_envelope", {"region_id": "neu", "points": [[0, 1], [48000, 0.5]]}]])

    def test_a_stretched_clip_is_stretched_the_same_way(self):
        r = _pagejs.run(self, SETUP + self.CLIPS + """
run(async () => {
  warp = { warped: true, engine: 'live', mode: 'smooth', semitones: 0, anchors: [{ source_sample: 0, timeline_sample: 38000, source_time: 0 }, { source_sample: 90000, timeline_sample: 140000 }] };
  G.neu.endSample = 130000;
  await HX.trackCopy.clip(call, 'old', 'neu');
  out(did().slice(0, 4));
});
""")
        self.assertEqual([c[0] for c in r], ["region_resize_samples", "region_move_to_sample", "region_set_warp", "region_resize_samples"])
        self.assertEqual(r[0][1], {"regionId": "neu", "startSample": 41000, "endSample": 130000})
        self.assertEqual(r[1][1], {"regionId": "neu", "sample": 40000})
        self.assertEqual(r[2][1]["anchors"], [{"source_sample": 0, "timeline_sample": 38000}, {"source_sample": 90000, "timeline_sample": 140000}])
        self.assertEqual(r[3][1], {"regionId": "neu", "startSample": 40000, "endSample": 90000})


class TheTrack(unittest.TestCase):
    def test_a_duplicated_track_has_the_clips_the_effects_and_the_mixer_settings(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  R.a.plugins = [plug('comp', [3, 0])]; R.a.in = 1;
  chain = { sides: 1, chain: [['plugin', 0], ['fader', 0]] };
  Object.assign(T, {
    tracks_add: (a) => { R.n = { id: 'n', type: 'audio_track', in: a.inputChannels, fader: 0, pan: 0.5, plugins: [], sends: [], lines: {} }; return { created: { routes: [{ id: 'n' }] } }; },
    track_get_regions: () => ({ regions: [{ regionId: 'c1', name: 'Verse', startSample: 0 }, { regionId: 'c2', name: 'Hook', startSample: 96000 }] }),
    region_copy_to_sample: (a) => ({ regionId: a.regionId + '-copy', name: 'x' }), 'region/rename': () => null, track_set_mute: () => null, track_set_color: () => null });
  const done = [];
  HX.engineJob = { begin: async () => ({ call, drop: async () => done.push('drop'), finish: async (label, o) => done.push(label, typeof o.redo) }) };
  const got = await HX.trackCopy.duplicate({ id: 'a', name: 'Lead' });
  const copies = calls.filter((c) => c[0] === 'region_copy_to_sample').map((c) => [c[1].regionId, c[1].sample, c[1].trackId]);
  T.region_copy_to_sample = () => { throw new Error('no'); };
  const failed = await HX.trackCopy.duplicate({ id: 'a', name: 'Lead' }).then(() => '', (e) => e.message);
  out({ got, copies, done, failed, uids: R.n.plugins.map((p) => p.uid), was: calls.filter((c) => c[0] === 'track_set_fader_db').map((c) => [c[1].id, c[1].db]), sides: calls.find((c) => c[0] === 'tracks_add')[1].inputChannels });
});
""")
        self.assertEqual(r["got"], {"id": "n", "left": []})
        self.assertEqual(r["copies"], [["c1", 0, "n"], ["c2", 96000, "n"]])
        self.assertEqual(r["was"], [["n", -5]])
        self.assertEqual(r["sides"], 1)
        self.assertEqual(r["failed"], "no")
        self.assertEqual(r["done"], ["Duplicate Lead", "function", "drop"])      # one step to undo; nothing is left of one that failed

    def test_a_duplicated_track_keeps_its_pads_its_group_and_the_colours_of_its_clips(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  R.a.plugins = [plug('urn:hypnomix:sampler', [1]), plug('big-synth', [2])];
  chain = { sides: 2, chain: [['plugin', 0], ['plugin', 1], ['fader', 0]] };
  Object.assign(T, {
    plugin_list_available: () => ({ plugins: [{ uniqueId: 'urn:hypnomix:sampler', type: 'lv2' }, { uniqueId: 'big-synth', type: 'vst3' }] }), plugin_set_property: () => null, group_add: () => null,
    tracks_add: (a) => { R.n = { id: 'n', type: 'midi_track', in: 1, fader: 0, pan: 0.5, plugins: [], sends: [], lines: {} }; return { created: { routes: [{ id: 'n' }] } }; },
    track_get_regions: () => ({ regions: [{ regionId: 'c1', name: 'Verse', startSample: 0 }, { regionId: 'c0', name: 'Take 1', startSample: 0, hidden: true }] }),
    region_copy_to_sample: (a) => ({ regionId: a.regionId + '-copy', name: 'Verse' }), track_set_mute: () => null, track_set_color: () => null });
  HX.engineJob = { begin: async () => ({ call, drop: async () => {}, finish: async () => {} }) };
  const track = { id: 'a', name: 'Pads', devices: [{ index: 0 }, { index: 1 }], clips: [{ id: 'c1', color: '#aa0000' }] }, col = [];
  HX.track = (id) => (id === 'a' ? track : null);
  HX.samplerUI = { readZones: async () => [{ note: 36 }, { note: 37 }], serializeZones: (z) => z.map((x) => x.note).join('|') };
  HX.groups = { ofMember: () => ({ groupId: 'g' }) };
  HX.liveEngine = { rememberColour: (...a) => col.push(a), keepClipColours: () => col.push('kept') };
  const got = await HX.trackCopy.duplicate(track);
  const one = (n) => calls.filter((c) => c[0] === n).map((c) => c[1]);
  HX.samplerUI.readZones = async () => { throw new Error('no'); };
  out({ left: got.left, zones: one('plugin_set_property'), group: one('group_add'), copies: one('region_copy_to_sample').length, col: col.slice(), unread: (await HX.trackCopy.duplicate(track)).left });
});
""")
        self.assertEqual(r["left"], ["what was loaded inside big-synth (presets, sounds)"])
        self.assertEqual(r["zones"], [{"id": "n", "pluginIndex": 0, "propertyUri": "urn:hypnomix:sampler:zones", "value": "36|37", "valueType": "string"}])
        self.assertEqual(r["group"], [{"group_id": "g", "track_ids": ["n"]}])
        self.assertEqual(r["copies"], 1)                                      # a hidden take below stays where it is
        self.assertEqual(r["col"], [["clip:c1-copy", "#aa0000"], "kept"])
        self.assertIn("the pads of urn:hypnomix:sampler", r["unread"])

    def test_the_page_duplicates_in_the_engine(self):
        arrange = (_pagejs.DAW_JS / "arrange.js").read_text(encoding="utf-8")
        a = arrange.index("  HX.duplicateTrack = function (trackId) {")
        r = _pagejs.run(self, "const S = HX.S = { session: { tracks: [] }, ui: {} }; let dupSeq = 0; const said = [];\n" + arrange[a:arrange.index("\n  };\n", a) + 6] + """
run(async () => {
  HX.toast = (m) => said.push(m); HX.mcp.connected = true;
  HX.track = () => ({ id: 'a', name: 'Lead', real: true });
  HX.engineJob = { able: () => true };
  HX.trackCopy = { duplicate: async () => ({ id: 'n', left: ['x'] }), words: (l) => l.join() };
  out([await HX.duplicateTrack('a'), said]);
});
""")
        self.assertEqual(r, [True, ["Duplicating Lead…", "Duplicated Lead. Not copied: x"]])


class Frozen(unittest.TestCase):
    ENGINE = """
R.m = { id: 'm', type: 'midi_track', in: 1, fader: -5, pan: 0.3, plugins: [plug('synth', [1]), plug('eq', [2], { enabled: false })], sends: [{ index: 0, targetRouteId: 'ret', db: -6, postFader: true }], lines: {} };
chain = { sides: 2, chain: [['plugin', 0], ['plugin', 1], ['fader', 0], ['send', 0]] };
let silent = false, n = 0;
const kept = [];
Object.assign(T, {
  track_get_regions: () => ({ regions: [{ regionId: 'c1', startSample: 24000, endSample: 96000 }] }),
  track_set_mute: (a) => { R[a.id].mute = a.value; },
  stems_export: (a) => ({ jobId: 'j', state: 'done', stems: [{ state: 'done', path: a.folder + '/' + a.name_pattern + '.wav', analysis: { peakDb: silent ? null : -6 } }] }),
  tracks_add: (a) => { const id = 'n' + (++n); R[id] = { id, name: a.name, type: 'audio_track', in: a.inputChannels, fader: 0, pan: 0.5, plugins: [], sends: [], lines: {} }; return { created: { routes: [{ id }] } }; },
  session_import_audio: () => ({ imported: [{ regionId: 'r1' }] }), region_get_info: () => ({ startSample: 0, endSample: 1056000 }),
  region_get_peaks: () => ({ samplesPerPixel: 1000, channels: [{ peaks: Array(1056).fill(0).map((v, i) => (i >= 24 && i < 120 ? [-0.5, 0.5] : [0, 0])) }] }),
  region_resize_samples: () => null, region_set_fades: () => null, 'region/rename': () => null, track_set_color: () => null,
  tracks_list: () => ({ tracks: Object.values(R).map((t) => ({ id: t.id, name: t.name })) }), track_remove: (a) => { delete R[a.track_id]; },
});
const info = T.track_get_info; T.track_get_info = (a) => Object.assign(info(a), { mute: !!R[a.id].mute });
const post = HX.api.post; HX.api.post = async (url, body) => (url === '/api/daw/frozen-tracks' ? (kept.push(body.frozen), {}) : post(url, body));
HX.resolveSessionExportPath = async (f) => '/s/Song/export/' + f;
HX.liveEngine = {}; HX.reloadKeepingHistory = async () => {};
HX.S = { history: [], future: [], session: { tracks: [] } };
HX.engineJob = { able: () => true, begin: async () => { const made = [], backs = []; const job = { takeBack: (f) => backs.push(f),
  call: async (t, a) => { const r = await call(t, a); if (t === 'tracks_add') made.push(r.created.routes[0].id); return r; },
  drop: async () => { for (const f of backs.reverse()) await f(); made.forEach((id) => { delete R[id]; }); },
  finish: async (label, o) => { HX.S.history.push({ label, undo: () => job.drop() }); } }; return job; } };
HX.undo = async () => { await HX.S.history.pop().undo(); };
const now = () => ({ ids: Object.keys(R), mute: !!R.m.mute, on: R.m.plugins.map((p) => p.enabled), fader: R.m.fader });
"""

    def test_a_frozen_midi_track_is_rendered_with_its_effects_beside_it_and_comes_back(self):
        r = _pagejs.run(self, SETUP + self.ENGINE + """
run(async () => {
  const was = now(), got = await HX.trackCopy.freeze({ id: 'm', name: 'Lead' });
  const f = R[got.id], frozen = { now: now(), strip: [f.name, f.fader, f.pan, f.sends.length, f.plugins.length], left: got.left, label: HX.S.history[0].label };
  const render = calls.find((c) => c[0] === 'stems_export')[1], cut = calls.find((c) => c[0] === 'region_resize_samples')[1];
  await HX.trackCopy.unfreeze({ id: 'm', name: 'Lead' });                             // nothing came after it: it is the Undo
  const back = now();
  await HX.trackCopy.freeze({ id: 'm', name: 'Lead' });
  HX.S.history.push({ label: 'Fader' }); R.n2.fader = -9;                                   // the level is set while it is frozen
  await HX.trackCopy.unfreeze({ id: 'm', name: 'Lead' });
  const later = now();
  silent = true; R.m.mute = true;
  const no = await HX.trackCopy.freeze({ id: 'm', name: 'Lead' }).then(() => '', (e) => e.message);
  out({ was, frozen, render, cut, back, later, no, end: now(), kept: kept[0] });
});
""")
        self.assertEqual(r["frozen"]["now"], {"ids": ["a", "b", "s1", "m", "n1"], "mute": True, "on": [False, False], "fader": -5})
        self.assertEqual(r["frozen"]["strip"], ["Lead (Frozen)", -5, 0.3, 1, 0])
        self.assertEqual((r["frozen"]["left"], r["frozen"]["label"]), ([], "Freeze Lead"))
        self.assertEqual((r["render"]["tap"], r["render"]["start_samples"], r["render"]["end_samples"], r["render"]["tail_seconds"]), ("pre_fader", 0, 96000, 20))
        self.assertEqual((r["cut"]["startSample"], r["cut"]["endSample"]), (24000, 121000))        # what rings on is in it, the silence is not
        self.assertEqual(r["back"], r["was"])
        self.assertEqual(r["later"], dict(r["was"], fader=-9))
        self.assertEqual(r["kept"]["m"]["bounceTrackId"], "n1")
        self.assertIn("silent", r["no"])
        self.assertEqual(r["end"], dict(r["was"], fader=-9, mute=True))

    def test_a_bounce_in_place_keeps_the_original_and_calls_nothing_frozen(self):
        r = _pagejs.run(self, SETUP + self.ENGINE + """
run(async () => {
  const got = await HX.trackCopy.bounce({ id: 'm', name: 'Lead' }), is = now(), name = R[got.id].name;
  await HX.undo();
  out({ is, name, back: now(), kept });
});
""")
        self.assertEqual((r["name"], r["is"]["mute"], r["is"]["on"]), ("Lead (Bounced)", True, [False, False]))
        self.assertEqual(r["back"], {"ids": ["a", "b", "s1", "m"], "mute": False, "on": [True, False], "fader": -5})
        self.assertEqual(r["kept"], [])


if __name__ == "__main__":
    unittest.main()
