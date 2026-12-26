"""daw/js/strip_copy.js and groups.js: Duplicate Track and the Undo of Ungroup give a channel what it had (volume, pan, sends,
effects with their settings and files), run in node against the strict fake engine (tests/_pagejs.py)."""
import unittest

from tests import _pagejs

# the fake engine checks every call; what a channel holds is kept here, on top of it
SETUP = """
P.load(['util.js', 'store.js', 'engine_job.js', 'groups.js', 'strip_copy.js']);
const said = [];
HX.toast = (t) => said.push(t);
HX.confirm = async () => true;
HX.emit = () => {};
HX.liveEngine = { quiet: (tool, args) => HX.mcp.call(tool, args || {}) };
HX.S.session = { tracks: [], returns: [], master: { id: 'master' }, locators: [] };
HX.track = (id) => HX.S.session.tracks.concat(HX.S.session.returns).find((t) => t.id === String(id)) || null;
HX.select = () => {};
let groups = [], refuse = '';
const T = (id) => E.tracks.find((t) => t.id === String(id));
const more = {
  track_get_info: (a) => { const t = T(a.id); return { id: t.id, name: t.name, fader: { db: t.faderDb }, pan: { position: t.pan == null ? 0.5 : t.pan }, panMode: 'stereo_balance', panWidth: null, delayMs: 0,
    crossfadeAssign: 'none', mute: !!t.mute, automation: { gain: { has_events: !!t.line } }, sends: (t.sends || []).map((s) => ({ targetRouteId: s.targetId, db: s.db, postFader: s.postFader, active: s.enabled })),
    plugins: t.plugins.map((p, i) => ({ index: i, name: p.uniqueId || p.name, enabled: p.enabled !== false })) }; },
  plugin_add_by_unique_id: (a) => { const t = T(a.id), at = t.plugins.length - 1; t.plugins[at].enabled = a.enabled; return { pluginIndex: at }; },
  track_get_io: () => ({ inputs: [1, 2] }),
  track_set_pan: (a) => { T(a.id).pan = a.position; },
  track_set_mute: (a) => { T(a.id).mute = a.value; },
  track_add_send: (a) => { const t = T(a.id); (t.sends = t.sends || []).push(a); },
  plugin_get_description: (a) => { const t = T(a.id), p = t.plugins[a.pluginIndex]; return { plugin: { uniqueId: p.uniqueId },
    parameters: [0, 1].map((i) => ({ index: i, isInput: true, isControl: true, currentValue: ((t.params || {})[a.pluginIndex + ':' + i]) || 0 })) }; },
  plugin_get_files: (a) => ({ files: Object.entries(T(a.id).plugins[a.pluginIndex].files || {}).map(([uri, value]) => ({ uri, value, writable: true })) }),
  plugin_set_file: (a) => { const p = T(a.id).plugins[a.pluginIndex]; (p.files = p.files || {})[a.property] = a.path; },
  track_get_regions: (a) => ({ regions: E.regionsOf(a.id) }),
  region_copy_to_sample: (a) => { const r = E.regions[a.regionId], id = String(++E.next); E.regions[id] = Object.assign({}, r, { regionId: id, trackId: a.trackId, startSample: a.sample, name: r.name + '.1' });
    const c = E.regions[id]; E.undo.push({ name: 'copy region', undo: () => { delete E.regions[id]; }, redo: () => { E.regions[id] = c; } }); return { regionId: id }; },
  'region/rename': (a) => { E.regions[a.region_id].name = a.name; },
  group_list: () => ({ groups }),
  group_create: (a) => { const bus = { id: String(++E.next), name: a.name, plugins: [], faderDb: 0 }; E.tracks.push(bus);
    const g = { groupId: String(++E.next), busId: bus.id, name: a.name, gain: false, mute: false, solo: false, relative: true, members: a.track_ids.map((id) => ({ trackId: id, name: T(id).name })) }; groups.push(g); return { group: g }; },
  group_delete: (a) => { const g = groups.find((x) => x.groupId === a.group_id); if (!g) throw new Error('no such group'); groups = groups.filter((x) => x !== g); E.tracks = E.tracks.filter((t) => t.id !== g.busId); },
  group_add: (a) => { const g = groups.find((x) => x.groupId === a.group_id); for (const id of a.track_ids) g.members.push({ trackId: id, name: T(id).name }); },
};
HX.mcp.call = async (tool, args) => {
  const r = await E.call(tool, args);                      // refuses what the shipped engine does not know
  if (tool === refuse) throw new Error('refused');
  return more[tool] ? JSON.parse(JSON.stringify(more[tool](args || {}) || {})) : r;
};
HX.reloadKeepingHistory = async () => {
  HX.S.session.tracks = E.tracks.map((t) => ({ id: t.id, name: t.name, kind: t.type || 'bus', real: true, sends: [], devices: t.plugins, clips: E.regionsOf(t.id).map((r) => ({ id: r.regionId })) }));
  await HX.groups.read();
};
const song = async () => {
  const id = (await E.call('tracks_add', { type: 'audio', count: 1, name: 'Keys' })).created.routes[0].id;
  const verb = (await E.call('tracks_add', { type: 'audio', count: 1, name: 'Verb' })).created.routes[0].id;
  E.regions['9'] = { regionId: '9', trackId: id, name: 'Chorus', startSample: 4800, notes: [] };
  Object.assign(T(id), { faderDb: -4, pan: 0.8, sends: [{ targetId: verb, db: -7, postFader: false, enabled: true }],
    plugins: [{ uniqueId: 'urn:x:eq', enabled: false, files: { 'urn:x:ir': '/tmp/a.wav' } }], params: { '0:1': 9 } });
  await HX.reloadKeepingHistory();
  return { id, verb };
};
const look = (t) => t && { db: t.faderDb, pan: t.pan, sends: (t.sends || []).map((s) => [s.targetId, s.db, s.postFader]), fx: t.plugins.map((p) => [p.uniqueId, p.enabled, p.files]), set: (t.params || {})['0:1'] };
"""


class StripCopyTests(unittest.TestCase):
    def test_duplicate_track_is_a_true_copy_and_one_undo(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const { id } = await song();
  const ok = await HX.stripCopy.duplicateTrack(HX.track(id));
  const copy = E.tracksNamed('Keys (Copy)')[0];
  const made = { ok, same: JSON.stringify(look(copy)) === JSON.stringify(look(T(id))), look: look(copy), clips: E.regionsOf(copy.id).map((c) => [c.name, c.startSample]), steps: HX.S.history.map((h) => h.label), said: said.slice() };
  await HX.undo();
  const undone = { copies: E.tracksNamed('Keys (Copy)').length, clips: Object.keys(E.regions).length };
  await HX.redo();
  const again = E.tracksNamed('Keys (Copy)')[0];
  out({ made, undone, redone: JSON.stringify(look(again)) === JSON.stringify(look(T(id))) && E.regionsOf(again.id).length === 1 });
});
""")
        self.assertTrue(r["made"]["ok"], r)
        self.assertTrue(r["made"]["same"], r)
        self.assertEqual(r["made"]["look"]["db"], -4)
        self.assertEqual(r["made"]["look"]["set"], 9)
        self.assertEqual(r["made"]["clips"], [["Chorus", 4800]])
        self.assertEqual(r["made"]["steps"], ["Duplicate Keys"])
        self.assertEqual(r["made"]["said"], ["Duplicated Keys"])
        self.assertEqual(r["undone"], {"copies": 0, "clips": 1})
        self.assertTrue(r["redone"])

    def test_what_did_not_come_along_is_said(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const { id } = await song();
  T(id).line = true;
  refuse = 'plugin_add_by_unique_id';
  await HX.stripCopy.duplicateTrack(HX.track(id));
  out(said[0]);
});
""")
        self.assertIn("Could not add: urn:x:eq.", r)
        self.assertIn("automation lines did not come along", r)

    def test_a_copy_that_fails_half_way_leaves_nothing(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const { id } = await song();
  refuse = 'region_copy_to_sample';
  const ok = await HX.stripCopy.duplicateTrack(HX.track(id));
  out({ ok, copies: E.tracksNamed('Keys (Copy)').length, steps: HX.S.history.length, said });
});
""")
        self.assertEqual([r["ok"], r["copies"], r["steps"]], [False, 0, 0])
        self.assertIn("Could not duplicate Keys", r["said"][0])

    def test_undo_of_ungroup_brings_the_channel_back(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const { id, verb } = await song();
  const g = more.group_create({ name: 'Band', track_ids: [id] }).group;
  Object.assign(T(g.busId), { faderDb: -3, pan: 0.6, plugins: [{ uniqueId: 'urn:x:comp', enabled: true, files: {} }], params: { '0:1': 5 }, sends: [{ targetId: verb, db: -5, postFader: true, enabled: true }] });
  await HX.reloadKeepingHistory();
  const was = look(T(g.busId));
  await HX.groups.ungroup(HX.groups.list[0]);
  const gone = groups.length, seen = [];
  for (let i = 0; i < 2; i++) {
    await HX.undo();
    const now = look(T(groups[0].busId));
    delete now.fx[0][2]; delete was.fx[0][2];
    seen.push([groups.length, groups[0].members.map((m) => m.name).join(), JSON.stringify(now) === JSON.stringify(was)]);
    await HX.redo();
    seen.push(groups.length);
  }
  out({ gone, seen });
});
""")
        self.assertEqual(r, {"gone": 0, "seen": [[1, "Keys", True], 0, [1, "Keys", True], 0]})


if __name__ == "__main__":
    unittest.main()
