"""Tools that count in beats, in a song whose tempo changes: a clip's notes count beats of the music, the clip itself lies
on the view's axis, which is measured in the song's first tempo. The song is the one of test_page_bars.py: 120 BPM in 4/4 for
two bars, 60 BPM in 3/4 from bar 3 on (view beat 8), so there a beat of the music is two view beats long."""
import json
import unittest

from tests import _pagejs
from tests.test_page_bars import SETUP, function

ONE = r"""
const ONE = { tempos: [{ bbt: { bar: 1, beat: 1 }, bpm: 97.123456, ramped: false }], meters: [{ bbt: { bar: 1, beat: 1 }, divisionsPerBar: 4, noteValue: 4 }] };
/* a recording with a lead-in: bar 1 is 0.8 s long, at 300 BPM, then people play at 94 and 96 */
const LEAD = { tempos: [{ bbt: { bar: 1, beat: 1 }, bpm: 300, ramped: false }, { bbt: { bar: 2, beat: 1 }, bpm: 94, ramped: false },
  { bbt: { bar: 40, beat: 1 }, bpm: 96, ramped: false }], meters: [{ bbt: { bar: 1, beat: 1 }, divisionsPerBar: 4, noteValue: 4 }] };
"""


class Tools(unittest.TestCase):
    def test_lengths_and_the_tempo_of_the_music(self):
        r = _pagejs.run(self, SETUP + ONE + r"""
run(async () => {
  let pos = 0; HX.pos = () => pos;
  const all = () => [HX.noteLen(8, 7.3), HX.viewLen(8, 7.3), HX.tempoOf(8, 12), HX.tempoOf(8), HX.grid.playedTempo()];
  const none = all();
  HX.S.session.tempo = 97.12; HX.grid.set(ONE); const one = all();
  HX.S.session.tempo = 120; HX.grid.set(MAP); pos = 8; const map = all(), across = HX.tempoOf(4, 8);
  HX.S.session.tempo = 300; HX.grid.set(LEAD); pos = 0;
  out({ none, one, map, across, lead: HX.grid.playedTempo(), inside: HX.tempoOf(0, 4) });
});
""")
        self.assertEqual(r["none"], [7.3, 7.3, 120, 120, 120])
        self.assertEqual(r["one"], [7.3, 7.3, 97.12, 97.12, 97.12])      # one tempo: the same numbers, not nearly the same
        self.assertEqual(r["map"], [3.65, 14.6, 60, 60, 60])
        self.assertEqual(r["across"], 90)                                 # four beats at 120, two at 60, in four seconds
        self.assertEqual(r["lead"], 94)                                   # at 0:00 the tempo to play to is not the lead-in's
        self.assertEqual(r["inside"], 300)

    def test_a_groove_on_a_recording_moves_the_beats_of_the_music(self):
        r = _pagejs.run(self, SETUP + r"""
HX.S.session.sampleRate = 48000; HX.S.ui = {};
P.load(['groove_pool.js']);
run(async () => {
  const g = { base: '1/16', timing: 100, steps: [{ step: 0, timing_beats: 0 }, { step: 1, timing_beats: 0.05 }] };
  const m = () => HX.groovePool.computeAudioWarpMarkers({ start: 8, len: 2 }, g, { globalAmount: 100 }).map((x) => [x.source_beat, x.target_beat, x.source_sample, x.target_sample]);
  const steady = m(); HX.grid.set(MAP); const map = m();
  const asked = []; HX.api = { post: async (u, b) => { asked.push(b.bpm); return { groove: { id: 'g1', base: '1/16', steps: [{ step: 0, timing_beats: 0 }] } }; } };
  HX.findClip = () => ({ track: { id: '1' }, clip: { id: 'c', kind: 'audio', name: 'a', start: 8, len: 12, sourcePath: '/x.wav' } });
  await HX.groovePool.extractGrooveFromClip('c');
  out({ steady, map, asked });
});
""")
        self.assertEqual(len(r["steady"]), 9)
        self.assertEqual(r["steady"][1], [0.25, 0.3, 6000, 7200])
        self.assertEqual(len(r["map"]), 5)                                # two view beats are one beat of the music there
        self.assertEqual(r["map"][1], [0.5, 0.6, 12000, 14400])
        self.assertEqual(r["map"][-1][0], 2)
        self.assertEqual(r["asked"], [60])

    def test_the_piano_roll_measures_the_clip_in_beats_of_its_notes(self):
        r = _pagejs.run(self, SETUP + function("pianoroll.js", "generatorRange") + r"""
var S = HX.S, state = { selected: null }, MIN_LEN = 0.03125, sent = null;
const H = { regionTrim: true }, cloneNotes = (n) => n.map((x) => Object.assign({}, x)), canWriteLanes = () => false, copyLanes = () => {}, laneOps = () => [];
HX.commit = (l, ops) => { sent = ops; };
""" + "\n".join(line for line in (_pagejs.DAW_JS / "pianoroll.js").read_text(encoding="utf-8").splitlines()
                if line.startswith(("  const noteSpan = ", "  const viewSpan = ")))
            + function("pianoroll.js", "duplicateWholeClip") + r"""
run(async () => {
  const c = { id: 'c', start: 8, len: 12, notes: [{ noteId: 'n', t: 1, len: 1, pitch: 60, vel: 90 }] };
  const go = () => { S.session.loop.on = false; const whole = generatorRange(c, []);
    Object.assign(S.session.loop, { on: true, start: 10, end: 14 }); const loop = generatorRange(c, []);
    duplicateWholeClip({ clip: c, track: { id: 't' } });
    return { whole, loop, len: sent[0].after.len, t: sent[1].after.added[0].t }; };
  const steady = go(); HX.grid.set(MAP); out({ steady, map: go() });
});
""")
        self.assertEqual(r["steady"], {"whole": {"start": 0, "lengthBeats": 12}, "loop": {"start": 2, "lengthBeats": 4}, "len": 24, "t": 13})
        self.assertEqual(r["map"], {"whole": {"start": 0, "lengthBeats": 6}, "loop": {"start": 1, "lengthBeats": 2}, "len": 24, "t": 7})

    def test_milliseconds_and_slips_use_the_tempo_where_the_clip_lies(self):
        batch = (_pagejs.DAW_JS / "batchd.js").read_text(encoding="utf-8")
        a = batch.index("  B.slipDelta = ")
        r = _pagejs.run(self, SETUP + "var S = HX.S, B = {}; S.session.sampleRate = 48000; S.ui = { clipId: 'c' };\n"
                        + batch[a:batch.index("\n  };\n", a) + 6] + function("midi_humanize.js", "clipBpm") + r"""
run(async () => {
  const c = { id: 'c', start: 8, len: 12 }; HX.findClip = () => ({ clip: c });
  const go = () => [clipBpm(), B.slipDelta(1, c)];
  const steady = go(); HX.grid.set(MAP); out({ steady, map: go() });
});
""")
        self.assertEqual(r["steady"], [120, -24000])
        self.assertEqual(r["map"], [60, -48000])

    def test_what_plays_in_time_follows_the_music_and_not_the_lead_in(self):
        src = "".join("const f%d = (() => {%s\nreturn %s; })();\n" % (i, function(f, n), n) for i, (f, n) in enumerate((
            ("groove_drummer.js", "effectiveBpm"), ("tempo_calc.js", "sessionBpm"), ("custom_device_builder.js", "sessionTempo"),
            ("modular_audio.js", "getEffectiveBpm"))))
        r = _pagejs.run(self, SETUP + ONE + r"""
var state = { syncBpm: true, modules: { seq: { sync: true } } }; const clamp = (v, a, b) => Math.max(a, Math.min(b, v)), synced = () => true;
""" + src + r"""
run(async () => {
  HX.pos = () => 0; const all = () => [f0(), f1(), f2(), f3()];
  const steady = all(); HX.S.session.tempo = 300; HX.grid.set(LEAD); out({ steady, map: all() });
});
""")
        self.assertEqual(r["steady"], [120, 120, 120, 120])
        self.assertEqual(r["map"], [94, 94, 94, 94])

    def test_the_speed_trainer_leaves_a_song_with_many_tempos_alone(self):
        r = _pagejs.run(self, SETUP + r"""
P.load(['speed_trainer.js']);
run(async () => {
  const set = [], said = []; HX.tempo = { setBpm: async (b) => { set.push(b); return true; } }; HX.toast = (t) => said.push(t);
  HX.speedTrainer.setPracticePct(50); const steady = set.splice(0);
  HX.grid.set(MAP); said.length = 0;
  HX.speedTrainer.setPracticePct(50); HX.speedTrainer.startRamp(); HX.speedTrainer.restoreSongBpm();
  out({ steady, set, said });
});
""")
        self.assertEqual(r["steady"], [60])
        self.assertEqual(r["set"], [])
        self.assertEqual(len(r["said"]), 3)
        self.assertIn("more than one tempo", json.dumps(r["said"]))

    def test_chords_sent_to_midi_end_on_a_bar_line_and_are_played_at_the_tempo_of_the_song(self):
        r = _pagejs.run(self, """
P.load(['util.js', 'store.js', 'engine_job.js', 'song_parts.js']);
HX.toast = () => {};
""" + SETUP + """
Object.assign(HX.S.session, { sampleRate: 48000, tracks: [], returns: [], master: { id: 'master' }, locators: [], dir: '/song' });
HX.allTracks = () => HX.S.session.tracks;
HX.reloadKeepingHistory = async () => {};
const bpms = [], chord = (id, a, d) => ({ id, start_beat: a, duration_beats: d, root: 'C', quality: 'maj' });
HX.api = { inApp: true, post: async (u, b) => { if (/get$/.test(u)) return { chords: [chord('a', 8, 6), chord('b', 14, 2)] };
  if (/midi$/.test(u)) bpms.push(b.bpm); return { notes: [{ start_beat: 8, duration_beats: 1, pitch: 60, velocity: 90 }] }; } };
globalThis.addEventListener = () => {};
P.load(['chord_track.js']);
run(async () => {
  await HX.chordTrack.reload();
  const ends = () => Object.values(E.regions).map((x) => x.endSample / 24000);
  await HX.chordTrack.sendToMidi({}); const steady = ends();
  HX.grid.set(MAP);
  await HX.chordTrack.sendToMidi({});
  out({ steady, both: ends(), bpms });
});
""")
        self.assertEqual(r["steady"], [16])
        self.assertEqual(r["both"], [16, 20])                             # bar 4 of that song runs from view beat 14 to 20
        self.assertEqual(r["bpms"], [120, 60])

    def test_a_pattern_printed_behind_a_clip_starts_on_a_beat_of_the_music(self):
        r = _pagejs.run(self, """
P.load(['util.js', 'store.js', 'engine_job.js']);
HX.opHandlers = HX.opHandlers || {};
""" + SETUP + """
P.load(['slice_midi.js', 'step_sequencer.js']);
HX.toast = () => {}; HX.classifyTrackRole = () => 'drums';
Object.assign(HX.S.session, { sampleRate: 48000, tracks: [], returns: [], master: { id: 'master' }, locators: [] });
HX.S.ui = HX.S.ui || {}; HX.allTracks = () => HX.S.session.tracks;
const beat = (x) => x / 24000, has = HX.mcp.has;
HX.mcp.has = (n) => n !== 'track_add_midi' && has(n);
HX.reloadKeepingHistory = async () => { HX.S.session.tracks = E.tracks.map((t) => ({ id: t.id, name: t.name, kind: 'midi',
  clips: E.regionsOf(t.id).map((x) => ({ id: x.regionId, start: beat(x.startSample), len: beat(x.endSample - x.startSample) })) })); };
HX.pos = () => 8;
run(async () => {
  const go = async () => {
    const drums = (await E.call('track_add_midi', { name: 'Drums', instrument: 'x' })).trackId;
    await E.call('midi_region_add_samples', { trackId: drums, name: 'mine', startSample: 0, endSample: 10.5 * 24000 });
    await HX.reloadKeepingHistory(); HX.S.ui.trackId = drums;
    await HX.stepSequencer.printToMidiClip();
    return E.regionsOf(drums).map((x) => beat(x.startSample));
  };
  const steady = await go(); HX.grid.set(MAP); out({ steady, map: await go() });
});
""")
        self.assertEqual(r["steady"], [0, 11])
        self.assertEqual(r["map"], [0, 12])                               # beats lie at 8, 10, 12 there: 11 is between two

    def test_captured_notes_get_a_clip_of_whole_bars(self):
        from tests import test_daw_capture_midi as CM
        grid = "".join((_pagejs.DAW_JS / f).read_text(encoding="utf-8") + "\n" for f in ("timemap.js", "tempogrid.js"))
        r = CM._run_node(CM.BASE_JS + "HX.on = HX.on || (() => {}); HX.beatsToSec = (b) => b / 2; HX.secToBeats = (x) => x * 2;\n" + SETUP[SETUP.index("const MAP"):] + grid + r"""
(async () => {
  const K = HX.midiKbd; K._setNowFn(() => 50000); K.setEnabled(true);
  const go = async () => { K.noteOn('a', { now: 50000 }); K.noteOff('a', { now: 50500 }); K.noteOn('d', { now: 51500 }); K.noteOff('d', { now: 54500 });
    const c = await HX.captureMidi.capture({ now: 54600, playhead: 8 }); return [c.start, c.len]; };
  const steady = await go(); HX.grid.set(MAP); console.log(JSON.stringify({ steady, map: await go() }));
})();
""")
        self.assertEqual(r["steady"], [8, 12])                            # 4.5 seconds: nine beats at 120, four and a half at 60
        self.assertEqual(r["map"], [8, 16])

    def test_the_arrow_keys_go_from_bar_to_bar(self):
        app = (_pagejs.DAW_JS / "app.js").read_text(encoding="utf-8")
        lines = [next(x for x in app.splitlines() if f"case k === '{k}':" in x) for k in ("ArrowLeft", "ArrowRight")]
        r = _pagejs.run(self, SETUP + r"""
let at = 0; HX.pos = () => at; HX.locate = (b) => { at = b; }; HX.scrollToBeat = () => {};
const key = (k, shiftKey) => { const beat = HX.pos(), e = { shiftKey, preventDefault() {} }; switch (true) {
""" + "\n".join(lines) + r"""
} return at; };
const walk = () => { at = 0; const o = []; for (let i = 0; i < 4; i++) o.push(key('ArrowRight')); o.push(key('ArrowLeft'), key('ArrowRight', true), key('ArrowLeft', true)); at = 1; o.push(key('ArrowLeft')); return o; };
run(async () => { const steady = walk(); HX.grid.set(MAP); out({ steady, map: walk() }); });
""")
        self.assertEqual(r["steady"], [4, 8, 12, 16, 12, 28, 12, 0])
        self.assertEqual(r["map"], [4, 8, 14, 20, 14, 38, 14, 0])         # from bar 3 on a bar is three beats at 60: six view beats

    def test_a_shape_with_nothing_selected_covers_four_bars(self):
        r = _pagejs.run(self, SETUP + "const round4 = (x) => Math.round(x * 1e4) / 1e4;\n" + function("auto_shapes_lfo.js", "activeRange") + r"""
HX.S.session.loop = null; HX.pos = () => 9;
run(async () => { const steady = activeRange(); HX.grid.set(MAP); out({ steady, map: activeRange() }); });
""")
        self.assertEqual(r["steady"], {"startBeat": 8, "endBeat": 24})
        self.assertEqual(r["map"], {"startBeat": 8, "endBeat": 32})

    def test_the_groove_drummer_leaves_the_songs_tempos_alone(self):
        js = (_pagejs.DAW_JS / "groove_drummer.js").read_text(encoding="utf-8")
        self.assertEqual(js.count("sync_tempo: !synced(),"), 1)           # the server then never writes a tempo of its own
        a = js.index("  function keepsTheSongsTempos("); a = js.rindex("  const manyTempos", 0, a)
        r = _pagejs.run(self, SETUP + r"""
const state = { syncBpm: false, bpm: 98 }, clamp = (v, a, b) => Math.max(a, Math.min(b, v)), said = [];
const renderModal = () => {}; HX.toast = (t) => said.push(t); HX.pos = () => 8;
""" + js[a:js.index("  function totalBarsOfSections", a)] + r"""
const all = () => [synced(), effectiveBpm(), clipBeats({ start: 8, len: 12 }), keepsTheSongsTempos()];
run(async () => { const steady = all(); HX.grid.set(MAP); out({ steady, map: all(), said: said.length }); });
""")
        self.assertEqual(r["steady"], [False, 98, 12, False])
        self.assertEqual(r["map"], [True, 60, 6, True])
        self.assertEqual(r["said"], 1)


if __name__ == "__main__":
    unittest.main()
