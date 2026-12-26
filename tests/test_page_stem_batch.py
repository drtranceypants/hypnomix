"""daw/js/stem_batch.js: the stems of many clips come into the song as ONE step of the undo list, each clip in its own folded
group at its place, run in node (tests/_pagejs.py) against a fake engine that refuses what the shipped one would not know."""
import unittest
from pathlib import Path

from tests import _pagejs

DAW = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw"

SETUP = """
P.load(['util.js', 'store.js', 'engine_job.js']);
const toasts = [];
HX.toast = (m) => toasts.push(String(m));
/* the tools this page uses that the fake engine does not act out: files on tracks, muted clips and groups */
const W = { files: [], muted: { c1: false, c2: false, c3: false }, groups: {}, refuse: '', next: 0 };
HX.mcp.call = async (tool, args) => {
  if (HX.mcp._importing && tool !== 'session_import_audio') throw new Error('busy importing; try again');   // as mcp.js does
  const r = await E.call(tool, args);
  const step = (undo) => { E.undo.push({ name: tool, undo, redo() {} }); E.redo = []; };
  if (tool === 'session_import_audio') {
    if (W.refuse && args.paths[0].includes(W.refuse)) return { imported: [], failed: [{ path: args.paths[0], error: 'this file is damaged' }] };
    const f = { path: args.paths[0], track: args.track_id, at: args.position_samples };
    W.files.push(f);
    step(() => { W.files = W.files.filter((x) => x !== f); });
  } else if (tool === 'region_mute') {
    const was = W.muted[args.region_id];
    W.muted[args.region_id] = args.muted;
    step(() => { W.muted[args.region_id] = was; });
  } else if (tool === 'group_create') {
    if (Object.values(W.groups).some((g) => g.name === args.name)) throw new Error('a group with this name exists already');
    const id = 'g' + (++W.next);
    W.groups[id] = { name: args.name, tracks: args.track_ids, folded: false };
    return { group: { groupId: id } };
  } else if (tool === 'group_set') W.groups[args.group_id].folded = args.folded;
  else if (tool === 'group_delete') delete W.groups[args.group_id];
  return r;
};
const clip = (id, name, start) => ({ id, name, start, len: 4, kind: 'audio' });
HX.S.session = { dir: '/songs/One', sampleRate: 48000, tempo: 120, returns: [], master: { id: 'master' }, locators: [], tracks: [
  { id: 't1', name: 'Loops', clips: [clip('c1', 'Loop', 0), clip('c2', 'Loop', 16)] },
  { id: 't2', name: 'Voice', clips: [clip('c3', 'Take', 8)] }] };
const read = async () => {                               // the song as the engine has it now
  HX.S.session.tracks.forEach((t) => (t.clips || []).forEach((c) => { if (c.id in W.muted) c.muted = W.muted[c.id]; }));
  HX.S.session.tracks = HX.S.session.tracks.filter((t) => /^t/.test(t.id))
    .concat(E.tracks.map((t) => ({ id: t.id, name: t.name, clips: W.files.filter((f) => f.track === t.id).map((f) => ({ id: 'r' + f.path + f.at, kind: 'audio' })) })));
};
HX.reloadKeepingHistory = read;
HX.track = (id) => HX.S.session.tracks.find((t) => t.id === String(id));
HX.findClip = (id) => { for (const t of HX.S.session.tracks) { const c = (t.clips || []).find((x) => x.id === String(id)); if (c) return { track: t, clip: c }; } return null; };
HX.beatsToSamples = (b) => Math.round(b * 24000);
P.load(['stem_batch.js']);
const stems = (name) => ['Drums', 'Bass'].map((l) => ({ path: '/stems/' + name + '/' + l + '.wav', label: l, role: l.toLowerCase(), color: '#aabbcc' }));
const item = (id, name, clip_id, track_id, start_beat, from) => ({ id, name, clip_id, track_id, start_beat, state: 'done', seconds: 2, stems: stems(from || name), placed: false });
const now = () => ({ names: E.tracks.map((t) => t.name), files: W.files.map((f) => [f.path, f.at]), groups: Object.values(W.groups).map((g) => [g.name, g.tracks.length, g.folded]),
  muted: Object.keys(W.muted).filter((k) => W.muted[k]), history: HX.S.history.length, future: HX.S.future.length });
"""


class Placing(unittest.TestCase):
    maxDiff = None

    def test_each_clip_gets_a_folded_group_at_its_place_and_one_undo_takes_all_back(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const depth = E.undo.length;
  const list = [item('a', 'Loop (bar 1)', 'c1', 't1', 0, 'Loop'), item('b', 'Take', 'c3', 't2', 8)];
  const res = await HX.stemBatch.putIn(HX.stemBatch.plan(list));
  const made = now();
  const roles = HX.S.session.tracks.filter((t) => t.isSeparatedStem).map((t) => t.stemRole);
  const adds = E.callsOf('tracks_add').map((c) => [c.args.insert, c.args.relativeToId]);
  const ids = E.tracks.map((t) => t.id);
  await HX.undo();
  const undone = Object.assign(now(), { steps: E.undo.length - depth });
  await HX.redo();
  const redone = now();
  await HX.undo();
  out({ res, made, roles, adds, ids, undone, redone, last: now(), label: HX.S.future[0].label });
});
""")
        made = {"names": ["Loop (bar 1) · Drums", "Loop (bar 1) · Bass", "Take · Drums", "Take · Bass"],
                "files": [["/stems/Loop/Drums.wav", 0], ["/stems/Loop/Bass.wav", 0], ["/stems/Take/Drums.wav", 192000], ["/stems/Take/Bass.wav", 192000]],
                "groups": [["Loop (bar 1) · stems", 2, True], ["Take · stems", 2, True]], "muted": ["c1", "c3"], "history": 1, "future": 0}
        self.assertEqual(r["res"], {"items": ["a", "b"], "failed": [], "left": [], "ids": r["ids"]})
        self.assertEqual(r["made"], made)
        self.assertEqual(r["roles"], ["drums", "bass", "drums", "bass"])
        self.assertEqual(r["adds"], [["after", "t1"], ["after", r["ids"][0]], ["after", "t2"], ["after", r["ids"][2]]])
        nothing = {"names": [], "files": [], "groups": [], "muted": [], "history": 0, "future": 1}
        self.assertEqual(r["undone"], {**nothing, "steps": 0})
        self.assertEqual(r["redone"], made)
        self.assertEqual(r["last"], nothing)
        self.assertEqual(r["label"], "Split stems of 2 clips")

    def test_a_clip_whose_stems_cannot_be_added_is_left_as_it_was_and_the_rest_comes(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  W.refuse = 'Take/Bass';
  const list = [item('b', 'Take', 'c3', 't2', 8), item('a', 'Loop', 'c1', 't1', 0)];
  const res = await HX.stemBatch.putIn(HX.stemBatch.plan(list));
  const some = now();
  await HX.undo();
  const undone = now();
  W.refuse = '/stems/';
  const none = await HX.stemBatch.putIn(HX.stemBatch.plan(list));
  out({ res, some, undone, none, last: now() });
});
""")
        self.assertEqual((r["res"]["items"], r["res"]["failed"]), (["a"], ["Take: this file is damaged"]))
        self.assertEqual((r["some"]["names"], r["some"]["muted"], r["some"]["history"]), (["Loop · Drums", "Loop · Bass"], ["c1"], 1))
        self.assertEqual((r["undone"]["names"], r["undone"]["files"], r["undone"]["muted"]), ([], [], []))
        self.assertEqual((r["none"]["items"], len(r["none"]["failed"])), ([], 2))
        self.assertEqual((r["last"]["names"], r["last"]["files"], r["last"]["groups"], r["last"]["history"]), ([], [], [], 0))

    def test_a_loop_used_many_times_is_one_group_and_files_follow_each_other(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const loop = HX.stemBatch.plan([item('a', 'Loop (bar 1)', 'c1', 't1', 0, 'Loop'), item('b', 'Loop (bar 5)', 'c2', 't1', 16, 'Loop')]);
  const failed = Object.assign(item('y', 'Two', '', '', 4), { state: 'failed', stems: [], seconds: 3 });
  const files = HX.stemBatch.plan([item('x', 'One', '', '', 4), failed, item('z', 'Three', '', '', 4)]);
  const again = HX.stemBatch.plan([Object.assign(item('x', 'One', '', '', 4), { placed: true }), item('z', 'Three', '', '', 4)]);
  const f = (id) => HX.findClip(id);
  const short = (gs) => gs.map((g) => [g.name, g.after, g.at, g.items]);
  out({ loop: short(loop), files: short(files), again: short(again), names: HX.stemBatch.clipNames([f('c1'), f('c3'), f('c2')]) });
});
""")
        self.assertEqual(r["loop"], [["Loop", "t1", [0, 384000], ["a", "b"]]])
        self.assertEqual(r["files"], [["One", "", [96000], ["x"]], ["Three", "", [96000 + 5 * 48000], ["z"]]])   # the damaged file keeps its room
        self.assertEqual(r["again"], [["Three", "", [96000 + 2 * 48000], ["z"]]])
        self.assertEqual(r["names"], ["Loop (bar 1)", "Take", "Loop (bar 5)"])


class SoundsLikeTheOriginal(unittest.TestCase):
    CARRY = SETUP + """
const told = [];
HX.trackCopy = { clip: async (call, from, to) => { told.push(['clip', from, to]); return []; },
  strip: async (call, from, to, stems) => { told.push(['strip', from, to, stems.map((s) => s.db)]); return ['the send to Reverb']; },
  monoDb: async () => 3, words: (l) => l.join(', ') };
const engine = HX.mcp.call;
HX.mcp.call = async (tool, args) => {
  const r = await engine(tool, args);
  if (tool === 'session_import_audio' && !(r && r.failed)) return { imported: [{ regionId: 'r' + W.files.length }] };
  if (tool === 'group_create') r.group.busId = 'bus-' + args.name;
  return r;
};
"""

    def test_each_stem_gets_the_clips_settings_and_the_group_those_of_the_track(self):
        r = _pagejs.run(self, self.CARRY + """
run(async () => {
  const list = [item('a', 'Loop (bar 1)', 'c1', 't1', 0, 'Loop'), item('b', 'Loop (bar 5)', 'c2', 't1', 16, 'Loop')];
  const res = await HX.stemBatch.putIn(HX.stemBatch.plan(list));
  const one = told.slice();
  told.length = 0;
  await HX.stemBatch.putIn(HX.stemBatch.plan([item('x', 'File', '', '', 4)]));
  out({ one, left: res.left, said: HX.stemBatch.notSame(res.left), faders: E.tracks.map((t) => t.faderDb), file: told });
});
""")
        self.assertEqual(r["one"], [["clip", "c1", "r1"], ["clip", "c2", "r2"], ["clip", "c1", "r3"], ["clip", "c2", "r4"],
                                    ["strip", "t1", "bus-Loop · stems", [3, 3]]])
        self.assertEqual(r["said"], ". Not carried over from the original: the send to Reverb")
        self.assertEqual(r["faders"], [3, 3, 0, 0])
        self.assertEqual(r["file"], [])                              # a file has no original: its stems come as they are

    def test_one_clip_comes_in_the_same_way_and_only_it_goes_quiet(self):
        r = _pagejs.run(self, self.CARRY + """
P.load(['stem_separate.js']);
HX.toast = (m) => toasts.push(String(m));
HX.api = { inApp: true, get: async () => ({}), post: async (u, b) => ({ job_id: 'j', status: 'done', stems: stems('Take').map((s) => ({ path: s.path, label: s.label, role: s.role })) }) };
run(async () => {
  const f = HX.findClip('c3');
  Object.assign(f.clip, { path: '/songs/One/take.wav' });
  const made = await HX.stemSeparate.separateClip(f.track, f.clip, 'vocals');
  const then = now();
  await HX.undo();
  out({ names: made.map((t) => t.name), then, told, undone: now(), toast: toasts.filter((t) => /into 2/.test(t)), trackMuted: E.callsOf('track_set_mute').length });
});
""")
        self.assertEqual(r["names"], ["Take · Drums", "Take · Bass"])
        self.assertEqual((r["then"]["muted"], r["then"]["groups"], r["then"]["history"]), (["c3"], [["Take · stems", 2, True]], 1))
        self.assertEqual(r["trackMuted"], 0)
        self.assertEqual([t[:2] for t in r["told"]], [["clip", "c3"], ["clip", "c3"], ["strip", "t2"]])
        self.assertEqual(r["toast"], ["Separated Take into 2 stem tracks, in a folded group. Not carried over from the original: the send to Reverb"])
        self.assertEqual((r["undone"]["names"], r["undone"]["muted"], r["undone"]["groups"]), ([], [], []))


class Asking(unittest.TestCase):
    def test_two_audio_clips_offer_one_action_and_send_what_each_clip_plays(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const f = (id) => HX.findClip(id);
  const node = () => ({ append() {}, replaceChildren() {}, addEventListener() {}, closest() { return null; }, style: {}, value: '4stem' });
  HX.h = node;
  const asked = [], sent = [];
  HX.dialog = async (o) => { asked.push(o.title); return true; };
  HX.api = { inApp: true, get: async () => ({ batches: [] }), post: async (url, body) => { sent.push([url, body]);
    return body.check ? { ok: true, enough: true, need_text: '1 MB', free_text: '9 GB' } : { ok: true, added: body.items.length }; } };
  HX.stemSeparate = { STEM_MODES: { '4stem': { shortLabel: '4', description: '' } }, inferClipRole: () => '',
    clipSource: async (c) => ({ path: '/a/' + c.name + '.wav', paths: ['/a/' + c.name + '.wav'], offsetS: 1, lengthS: 2, warped: c.id === 'c3' }) };
  const one = HX.stemBatch.menuItems([f('c1'), { track: {}, clip: { id: 'm', kind: 'midi' } }]).length;
  const items = HX.stemBatch.menuItems([f('c2'), f('c1'), f('c3')]);
  await items[1].run();
  await new Promise((ok) => setTimeout(ok, 5));
  const start = sent.filter(([, b]) => !b.check);
  HX.userMock = true;
  await items[1].run();
  out({ one, label: items[1].label, asked, start, toasts });
  setTimeout(() => process.exit(0), 20);
});
""")
        self.assertEqual((r["one"], r["label"], r["asked"]), (0, "Split Stems for 3 Clips…", ["Split stems for 3 clips"]))
        (url, body), = r["start"]
        self.assertEqual((url, body["mode"], body["session_dir"]), ("/api/daw/separate-stems/batch", "4stem", "/songs/One"))
        self.assertEqual(body["items"], [
            {"path": "/a/Loop.wav", "name": "Loop (bar 1)", "clip_id": "c1", "track_id": "t1", "start_beat": 0, "source_offset_s": 1, "length_s": 2},
            {"path": "/a/Take.wav", "name": "Take", "clip_id": "c3", "track_id": "t2", "start_beat": 8},      # stretched: its whole file
            {"path": "/a/Loop.wav", "name": "Loop (bar 5)", "clip_id": "c2", "track_id": "t1", "start_beat": 16, "source_offset_s": 1, "length_s": 2}])
        self.assertEqual(len(r["asked"]), 1)                       # the sample song has no files to split
        self.assertIn("Open a song first", r["toasts"][-1])

    def test_the_page_offers_it_in_the_menu_the_tools_and_the_palette(self):
        js = {n: (DAW / "js" / n).read_text(encoding="utf-8") for n in ("arrange.js", "app.js", "layout_mode.js", "command_palette.js")}
        self.assertIn("HX.stemBatch.menuItems(found)", js["arrange.js"])
        self.assertIn("stemBatch: () =>", js["app.js"])
        self.assertRegex(js["app.js"], r"if \(!role && HX\.stemBatch && HX\.stemBatch\.count\(\) > 1\) return HX\.stemBatch\.open\(\)")
        self.assertRegex(js["layout_mode.js"], r"HX\.stemBatch\.count\(\) > 1\) return HX\.stemBatch\.open\(\)")
        self.assertIn("HX.studioTools.stemBatch()", js["command_palette.js"])
        html = (DAW / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index("js/stem_separate.js"), html.index("js/stem_batch.js"))

    def test_buttons_inside_a_dialog_work_with_the_keyboard(self):
        """Enter and Space were swallowed on every button but the ones at the bottom ("Choose files…" here)."""
        util = (DAW / "js" / "util.js").read_text(encoding="utf-8")
        dialog = util[util.index("HX.dialog = function"):]
        ours = dialog.index("if (t && ov.contains(t) && t.matches && t.matches('button')) return;")
        self.assertLess(ours, dialog.index("isTextBox(t)) {"))


if __name__ == "__main__":
    unittest.main()
