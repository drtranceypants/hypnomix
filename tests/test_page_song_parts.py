"""daw/js/song_parts.js (HX.songParts) with the bar grid of daw/js/tempogrid.js and daw/js/timemap.js, run in node against the
page's own store.js and the fake engine of tests/_fakeengine.js: the notes the engine's note import takes, the song's bars,
where a position is in the music (a hair before a bar line is on the bar line), and a clip's notes across a tempo change."""
import unittest

from tests import _pagejs

SETUP = """
P.load(['util.js', 'store.js', 'timemap.js', 'tempogrid.js', 'song_parts.js']);
HX.S.session = { tempo: 120, sampleRate: 48000, tracks: [], returns: [], master: { id: 'master' }, meter: [4, 4] };
const SP = HX.songParts;
/* 120 bpm; from bar 3 on 90 bpm; from bar 6 on 3/4 */
const MAP = { tempos: [{ bbt: { bar: 1, beat: 1 }, bpm: 120, ramped: false }, { bbt: { bar: 3, beat: 1 }, bpm: 90, ramped: false }],
  meters: [{ bbt: { bar: 1 }, divisionsPerBar: 4, noteValue: 4 }, { bbt: { bar: 6 }, divisionsPerBar: 3, noteValue: 4 }] };
const round = (v, k) => Math.round(v * (k || 1e6)) / (k || 1e6);
"""


class NoteImportTests(unittest.TestCase):
    def test_bar_and_beat_are_split_from_the_clips_own_start_and_the_engine_takes_them(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const notes = [{ t: 5.5, len: 0.5, note: 60, vel: 90 }, { t: 0, len: 1, note: 64 }, { t: 3.9999999999, len: 1, note: 200, vel: 0 }, { t: 8, len: 0, note: -4, vel: 300 }];
  const mid = SP.noteImport(notes, {});
  // the engine takes exactly this, on a new region
  const t = (await E.call('track_add_midi', { name: 'x', instrument: 'y' })).trackId;
  await E.call('midi_note_import_json_to_new_region_samples', { trackId: t, startSample: 0, endSample: 480000, midi: mid });
  out({ mid, imported: Object.values(E.regions)[0].notes.map((n) => [n.beat, n.n]) });
});
""")
        m = r["mid"]
        self.assertEqual((m["time_signature"], m["ticks_per_quarter"], m["channel_base"], m["is_drum_mode"], m["channel"]), ("4/4", 960, "one", False, 1))
        ev = [(e["bar"], e["b"], e["n"], e["v"], e["l"], e["channel"]) for e in m["midi_events"]]
        self.assertEqual(ev, [
            (1, 1, 64, 100, 1, 1),         # t 0: bar 1 beat 1, no velocity given -> 100
            (2, 1, 127, 1, 1, 1),                                     # a hair under bar 2 is bar 2; note and velocity clamped
            (2, 2.5, 60, 90, 0.5, 1),                                 # 5.5 -> bar 2 beat 2.5
            (3, 1, 0, 127, 1 / 64, 1),                                # 8 -> bar 3; length at least 1/64, note and velocity clamped
        ])
        self.assertEqual([x[1] for x in r["imported"]], [64, 127, 60, 0])
        self.assertEqual([x[0] for x in r["imported"]], [0, 4, 5.5, 8])

    def test_drums_go_to_channel_10_and_the_songs_other_time_signatures_change_nothing(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const notes = [{ t: 0, len: 0.25, note: 36, vel: 110 }, { t: 6.25, len: 0.25, note: 38, vel: 100, channel: 3 }, { t: 9, len: 0.25, note: 42 }];
  const four = SP.noteImport(notes, { drums: true, channel: 10 });
  HX.S.session.meter = [3, 4]; HX.S.session.sig = [3, 4];
  const three = SP.noteImport(notes, { drums: true, channel: 10 });
  HX.S.session.meter = [7, 8]; HX.S.session.sig = [7, 8];
  const seven = SP.noteImport(notes, { drums: true, channel: 10 });
  const t = (await E.call('track_add_midi', { name: 'x', instrument: 'y' })).trackId;
  await E.call('midi_note_import_json_to_new_region_bbt', { trackId: t, startBar: 1, startBeat: 1, endBar: 4, endBeat: 1, midi: seven });
  out({ four, same: JSON.stringify(four) === JSON.stringify(three) && JSON.stringify(four) === JSON.stringify(seven),
        none: SP.noteImport([], {}).midi_events, wide: SP.noteImport([{ t: 0, len: 1, note: 60, channel: 99 }], {}).midi_events[0].channel });
});
""")
        f = r["four"]
        self.assertTrue(r["same"], "the song's own time signature must not change the notes")
        self.assertTrue(f["is_drum_mode"])
        self.assertEqual(f["channel"], 10)
        self.assertEqual([(e["bar"], e["b"], e["channel"]) for e in f["midi_events"]], [(1, 1, 10), (2, 3.25, 3), (3, 2, 10)])
        self.assertEqual(r["none"], [])
        self.assertEqual(r["wide"], 16)


class GridTests(unittest.TestCase):
    def test_grid_with_a_steady_tempo_and_with_a_pickup(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const g = SP.grid(32);
  const tail = [SP.grid(16.2).bars, SP.grid(16.3).bars, SP.grid(4).bars, SP.grid(4, { minBars: 1 }).bars];
  const steady = { bar: g.bar, origin: g.origin, bpm: g.bpm, bars: g.bars, beats: g.beats, place: [g.place(0), g.place(5), g.place(7.999), g.place(7.9996)], view: g.view(8), music: g.music(0, 8) };
  // a first bar of one beat only (the pickup): the new music begins at bar 2, one beat = 0.5 s in
  HX.grid.set({ tempos: [{ bbt: { bar: 1, beat: 1 }, bpm: 120, ramped: false }],
    meters: [{ bbt: { bar: 1 }, divisionsPerBar: 1, noteValue: 4 }, { bbt: { bar: 2 }, divisionsPerBar: 4, noteValue: 4 }] });
  const p = SP.grid(16 + 1);
  out({ steady, tail, pickup: { bar: p.bar, origin: p.origin, bpm: p.bpm, bars: p.bars, beats: p.beats, view0: p.view(0) } });
});
""")
        s = r["steady"]
        self.assertEqual((s["bar"], s["origin"], s["bpm"], s["bars"], s["beats"]), (1, 0, 120, 8, None))
        self.assertEqual(s["place"], [{"bar": 1, "beat": 1}, {"bar": 2, "beat": 2}, {"bar": 2, "beat": 4.999}, {"bar": 3, "beat": 1}])
        self.assertEqual(s["view"], 8)
        self.assertEqual(s["music"], 8)
        self.assertEqual(r["tail"], [4, 5, 4, 1])      # a moment past the last bar line adds no bar (0.25 beat); at least minBars
        p = r["pickup"]
        self.assertEqual((p["bar"], p["origin"], p["bpm"], p["bars"], p["beats"]), (2, 0.5, 120, 4, None))
        self.assertEqual(p["view0"], 1)                # beat 0 of the new music sounds at view beat 1 (after the pickup beat)

    def test_grid_follows_a_tempo_map_and_gives_the_beats_in_seconds(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  HX.grid.set(MAP);
  const g = SP.grid(24);
  out({ bar: g.bar, bpm: g.bpm, bars: g.bars, steady: g.beats === null, at: g.beats && g.beats.slice(0, 12).map((x) => round(x, 1e4)) });
});
""")
        self.assertEqual(r["bar"], 1)
        self.assertFalse(r["steady"], "a tempo change is not a steady tempo: the beats are given")
        # 8 beats at 120 bpm (0.5 s), then 90 bpm (0.6667 s a beat)
        self.assertEqual(r["at"], [0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 4.6667, 5.3333, 6])
        self.assertTrue(80 < r["bpm"] < 120)

    def test_bbt_puts_a_hair_before_a_bar_line_on_the_bar_line(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  out({ on: SP.bbt(4), hair: SP.bbt(3.9996), under: SP.bbt(3.999), neg: SP.bbt(-3) });
});
""")
        self.assertEqual(r["on"], {"bar": 2, "beat": 1})
        self.assertEqual(r["hair"], {"bar": 2, "beat": 1})
        self.assertEqual(r["under"], {"bar": 1, "beat": 4.999})
        self.assertEqual(r["neg"], {"bar": 1, "beat": 1})

    def test_kind_of_reads_what_the_engine_says_first(self):
        r = _pagejs.run(self, SETUP + """
run(async () => { out({ a: SP.kindOf({ type: 'MIDI' }), b: SP.kindOf({ kind: 'audio' }), c: SP.kindOf({ type: 'Bus', kind: 'audio' }), d: SP.kindOf(null), e: SP.kindOf({}) }); });
""")
        self.assertEqual(r, {"a": "midi", "b": "audio", "c": "bus", "d": "", "e": ""})


class HearTests(unittest.TestCase):
    """What a new part for some selected bars is written to: the chords and the drum hits of exactly those bars."""

    def test_only_the_selected_bars_are_heard_once_and_without_earlier_takes(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const asked = [];
  HX.api = { post: async (path, body) => { asked.push([path, body]);
    return { blueprint: { bar_chords: [{ label: 'Am', tones: [9, 0, 4] }], drum_groove: { has_user_drums: true, bars: [] } } }; } };
  const midi = (id, name, notes) => ({ id, name, kind: 'midi', clips: [{ id: id + 'c', kind: 'midi', start: 0, len: 32, notes }] });
  HX.S.session.tracks = [
    midi('k', 'Keys', [{ t: 0, len: 4, note: 60 }, { t: 16, len: 4, note: 57 }, { t: 20, len: 4, note: 53 }]),
    midi('d', 'Drums', [{ t: 0, len: 0.25, note: 36 }, { t: 17.05, len: 0.25, note: 38 }]),
    midi('a', 'AI Keys · Bars 5–8 · Take A', [{ t: 16, len: 4, note: 71 }])];
  const got = await SP.hear(5, 8, { root: 'A', scale: 'Minor' });
  await SP.hear(5, 8, { root: 'A', scale: 'Minor' });
  const same = asked.length;
  HX.S.session.tracks[0].clips[0].notes.push({ t: 24, len: 4, note: 60 });
  await SP.hear(5, 8, { root: 'A', scale: 'Minor' });
  const b = asked[0][1];
  HX.S.session.tracks = [];
  const nothing = await SP.hear(5, 8, {});
  HX.api.post = async () => { throw new Error('no'); };
  HX.S.session.tracks = [midi('k', 'Keys', [{ t: 0, len: 4, note: 62 }])];
  out({ got, path: asked[0][0], same, after: asked.length, bars: b.bars, bpm: b.bpm, nothing, failed: await SP.hear(1, 4, {}),
    keys: b.harmonic_midi_notes.map((n) => [n.start, n.pitch]), drums: b.drum_midi_notes.map((n) => [round(n.start, 100), n.pitch]) });
});
""")
        self.assertEqual((r["path"], r["bars"], r["bpm"]), ("/api/daw/remix/analyze", 4, 120))
        self.assertEqual([k for k in r["keys"] if k[0] >= 0], [[0, 57], [4, 53]], "counted from the first selected bar, no earlier take")
        self.assertEqual([d for d in r["drums"] if d[0] >= 0], [[1.05, 38]])
        self.assertEqual(r["got"]["bar_chords"][0]["label"], "Am")
        self.assertTrue(r["got"]["drum_groove"]["has_user_drums"])
        self.assertEqual((r["same"], r["after"]), (1, 2), "an unchanged song is heard once, a changed one again")
        self.assertEqual((r["nothing"], r["failed"]), ({}, {}), "nothing to hear, or an error: the part is made without it")


class LongWorkTests(unittest.TestCase):
    """A remix renders for minutes: what is put in afterwards belongs to the song it was made from."""

    def test_an_undo_or_another_song_meanwhile_is_noticed_and_new_tracks_are_fine(self):
        r = _pagejs.run(self, SETUP + """
const song = () => ({ path: '/a', tempo: 96, tracks: [{ id: 1, name: 'Keys', clips: [{ id: 'c' }] }, { id: 2, name: 'R1 · Drums', clips: [{ id: 'd' }] }, { id: 3, name: 'Empty', clips: [] }] });
const after = (change) => { HX.S.session = song(); const ok = SP.stillThere(); change(HX.S.session); return ok(); };
run(async () => out({
  same: after(() => {}),
  added: after((s) => s.tracks.push({ id: 9, name: 'New', clips: [{ id: 'n' }] })),
  olderRemixGone: after((s) => { s.tracks.splice(1, 1); }),
  importUndone: after((s) => { s.tracks = s.tracks.slice(2); }),
  clipGone: after((s) => { s.tracks[0].clips = []; }),
  otherSong: after((s) => { s.path = '/b'; }),
  otherTempo: after((s) => { s.tempo = 120; }),
}));
""")
        self.assertEqual(r, {"same": True, "added": True, "olderRemixGone": True, "importUndone": False, "clipGone": False,
                             "otherSong": False, "otherTempo": False})

    def test_both_ways_to_add_a_remix_look_again_before_they_add_anything(self):
        for page, begin in (("remix_mode.js", "HX.engineJob.begin()"), ("gen_sidebar.js", "await asOneStep(label, async (E) => {\n            const routes")):
            js = (_pagejs.DAW_JS / page).read_text(encoding="utf-8")
            check, start = js.index("if (!stillThere()) throw new Error(HX.songParts.CHANGED);"), js.index(begin)
            self.assertTrue(0 < start - check < 300, page)
            self.assertLess(js.index("const stillThere = HX.songParts.stillThere();"), check, page)

    def test_an_imported_clip_gets_the_name_of_its_part(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const did = [];
  HX.mcp.has = (t) => t === 'region/rename';
  HX.mcp.call = async (tool, args) => { did.push([tool, args.id]); return { regions: [{ regionId: 7, name: '07_reverse_keys_swells' }, { regionId: 8, name: 'Reverse Keys Swells' }] }; };
  const job = { call: async (tool, args) => { did.push([tool, args.region_id, args.name]); } };
  await SP.nameClips(job, '5', 'Reverse Keys Swells');
  await SP.nameClips(job, '5', '');
  HX.mcp.has = () => false;
  await SP.nameClips(job, '5', 'X');
  out(did);
});
""")
        self.assertEqual(r, [["track_get_regions", "5"], ["region/rename", "7", "Reverse Keys Swells"]])


class RulerBehindTests(unittest.TestCase):
    def test_a_steady_part_behind_the_song_sets_one_tempo_on_its_first_bar(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  HX.grid.set({ tempos: [{ bbt: { bar: 1, beat: 1 }, bpm: 120, ramped: false }], meters: [{ bbt: { bar: 1 }, divisionsPerBar: 4, noteValue: 4 }] });
  const g = SP.grid(16);
  const beats = Array.from({ length: 9 }, (_, i) => i * 0.5);       // two bars at 120 bpm
  const did = await SP.rulerBehind(E, g, 5, beats);
  out({ did, calls: E.calls.filter((c) => /^tempo_/.test(c.tool)) });
});
""")
        self.assertTrue(r["did"])
        self.assertEqual([c["tool"] for c in r["calls"]], ["tempo_set_points", "tempo_get_map"])
        self.assertEqual(r["calls"][0]["args"], {"mode": "replace-range", "start_bar": 5, "points": [{"bar": 5, "beat": 1, "bpm": 120}]})

    def test_a_part_played_by_people_gets_a_tempo_where_it_changes_and_the_songs_meters(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  HX.grid.set(MAP);                                                  // 3/4 from bar 6
  const g = SP.grid(24);
  const beats = [0, 0.5, 1, 1.5, 2, 2.6, 3.2, 3.8, 4.4, 5, 5.6, 6.2, 6.8];    // the second bar is slower: 100 bpm
  const did = await SP.rulerBehind(E, g, 9, beats);
  const none = await SP.rulerBehind(E, g, 9, [0, 1, 2]);             // too few beats: nothing is set
  out({ did, none, calls: E.calls.filter((c) => /^tempo_/.test(c.tool)).map((c) => [c.tool, c.args]) });
});
""")
        self.assertTrue(r["did"])
        self.assertFalse(r["none"])
        tools = [c[0] for c in r["calls"]]
        self.assertEqual(tools[-2:], ["tempo_set_points", "tempo_get_map"])
        pts = r["calls"][-2][1]["points"]
        self.assertEqual(pts[0]["bar"], 9)
        self.assertEqual(pts[0]["bpm"], 120)
        self.assertGreaterEqual(len(pts), 2)
        self.assertTrue(any(abs(p["bpm"] - 100) < 0.5 for p in pts), "the slower bar is written as its own tempo")


class ViewAndNoteTests(unittest.TestCase):
    def test_grid_where_gives_the_bar_line_a_hair_before_it_with_a_constant_tempo_and_a_tempo_map(self):
        r = _pagejs.run(self, SETUP + """
const probe = () => [1, 2, 3, 4, 5, 6, 7].map((bar) => {
  const line = HX.barStart(bar);
  const at = (d) => { const w = HX.grid.where(line + d); return [w.bar, w.beat]; };
  return { bar, hair: at(-1e-5), on: at(0), after: at(1e-5), clear: at(-1e-3) };
});
run(async () => {
  const constant = probe();
  HX.grid.set(MAP);
  out({ constant, map: probe(), line5: HX.barStart(5) });
});
""")
        for key in ("constant", "map"):
            for p in r[key]:
                bar = p["bar"]
                if bar == 1:
                    continue
                self.assertEqual(p["hair"], [bar, 1], f"{key}: 1e-5 beats before bar {bar} must be bar {bar}")
                self.assertEqual(p["on"], [bar, 1], f"{key}: on bar {bar}")
                self.assertEqual(p["after"], [bar, 1], f"{key}: after bar {bar}")
                self.assertEqual(p["clear"][0], bar - 1, f"{key}: 1e-3 beats before bar {bar} is still the bar before")
        self.assertGreater(r["line5"], 0)

    def test_note_to_view_and_view_to_note_are_inverse_across_a_tempo_change(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const flat = [HX.noteToView(6, 4), HX.viewToNote(6, 4)];
  HX.grid.set(MAP);                                                  // 90 bpm from music beat 8 = view beat 8
  const at = 6, ts = [0, 0.5, 1.9, 2, 3.25, 4, 7, 12.125];
  const view = ts.map((t) => HX.noteToView(at, t));
  const back = view.map((v) => HX.viewToNote(at, v));
  out({ flat, view: view.map((v) => round(v)), back: back.map((v) => round(v)), ts, shrink: HX.noteToView(at, 4) - 4 });
});
""")
        self.assertEqual(r["flat"], [4, 4])                  # no tempo map: the same beats
        self.assertEqual(r["back"], r["ts"])
        self.assertAlmostEqual(r["view"][0], 0)
        self.assertEqual(r["view"][2], 1.9)                  # before the change (music beat 7.9): unchanged
        # from view beat 6: 2 music beats at 120 bpm, then 2 at 90 bpm (each 4/3 view beats)
        self.assertAlmostEqual(r["view"][5], 2 + 2 * (120 / 90), places=5)
        self.assertGreater(r["shrink"], 0)                   # slower music takes more view beats


class EmptyMidiClipTests(unittest.TestCase):
    def test_a_new_midi_clip_fills_its_bar_after_a_change_of_tempo_or_time_signature(self):
        src = (_pagejs.DAW_JS / "arrange.js").read_text(encoding="utf-8")
        i = src.index("  HX.insertEmptyMidiClip = function")
        body = src[i:src.index("\n  };\n", i) + 6]
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const S = HX.S, snap = (v) => v; let dupSeq = 0, made = null; const A = {}, warnMasterFade = () => {};
  S.ui = { trackId: 't' }; S.session.tracks = [{ id: 't', name: 'Keys', kind: 'midi', clips: [] }];
  HX.track = () => S.session.tracks[0]; HX.toast = () => {}; HX.pos = () => 0; HX.select = () => {};
  HX.commit = (_, ops) => { made = ops[0].after; };
""" + body + """
  const bars = (o) => { HX.insertEmptyMidiClip(o); return [round(HX.barOf(made.start), 1e3), round(HX.barOf(made.start + made.len), 1e3)]; };
  const flat = [bars({ start: 8 }), bars({ start: 8, beats: 8 })];
  HX.grid.set(MAP);
  out({ flat, slow: bars({ start: HX.barStart(4) }), three: bars({ start: HX.barStart(7) }), chords: bars({ start: HX.barStart(1), beats: 16 }),
        drawn: bars({ start: HX.barStart(1), len: HX.barStart(5) }) });
});
""")
        self.assertEqual(r, {"flat": [[3, 4], [3, 5]], "slow": [4, 5], "three": [7, 8], "chords": [1, 5], "drawn": [1, 5]})


class DuplicateTrackTests(unittest.TestCase):
    def test_a_copy_has_the_clips_the_level_and_the_plug_ins(self):
        """It made an empty track called "Audio 1", and Undo refused."""
        src = (_pagejs.DAW_JS / "arrange.js").read_text(encoding="utf-8")
        i, j = src.index("  async function duplicateInEngine"), src.index("  HX.duplicateTrack = function")
        r = _pagejs.run(self, SETUP + src[i:j] + """
run(async () => {
  const told = [], ANSWER = {
    track_get_info: { fader: { db: -6 }, pan: { position: 0.7 }, plugins: [{ index: 0, name: 'HypnoMix AutoPan', enabled: false }], sends: [{ targetId: '9', db: -12 }] },
    tracks_add: { created: { routes: [{ id: '77' }] } },
    plugin_list_available: { plugins: [{ name: 'HypnoMix AutoPan', pluginId: 'lv2:pan', uniqueId: 'pan' }] },
    plugin_get_description: { plugin: { uniqueId: 'pan' }, parameters: [{ index: 0, isInput: true, currentValue: 80, default: 50 }, { index: 1, isInput: true, currentValue: 2, default: 2 }] },
    plugin_add_by_plugin_id: { pluginIndex: 0 }, plugin_get_files: { files: [] },
    track_get_regions: { regions: [{ regionId: 'r1', startSample: 0 }, { regionId: 'r2', startSample: 96000 }] } };
  HX.mcp.call = async (tool, args) => { await E.call(tool, args).catch((e) => { if (/tool of the shipped|argument|required/i.test(e.message)) throw e; }); if (!/get_|list_/.test(tool)) told.push([tool, args]); return ANSWER[tool] || {}; };
  const got = await duplicateInEngine({ id: '5', kind: 'audio', color: '#112233' }, 'Keys (Copy)');
  out({ got, told });
});
""")
        self.assertEqual(r["got"], {"id": "77", "own": []})
        told = [(t, a) for t, a in r["told"]]
        self.assertEqual(told[0], ("tracks_add", {"type": "audio", "count": 1, "name": "Keys (Copy)", "insert": "after", "relativeToId": "5"}))
        self.assertIn(("track_set_fader_db", {"id": "77", "db": -6}), told)
        self.assertEqual([a for t, a in told if t == "plugin_set_parameter_by_index_value"], [{"parameterIndex": 0, "value": 80, "id": "77", "pluginIndex": 0}])
        self.assertIn(("plugin_set_enabled", {"enabled": False, "id": "77", "pluginIndex": 0}), told)
        self.assertIn(("track_add_send", {"id": "77", "targetId": "9", "db": -12}), told)
        self.assertEqual([(a["regionId"], a["sample"], a["trackId"]) for t, a in told if t == "region_copy_to_sample"], [("r1", 0, "77"), ("r2", 96000, "77")])


if __name__ == "__main__":
    unittest.main()
