"""Audio -> Drums / Melody / Harmony, Slice to MIDI, Slice to Drum Rack and the finished `slices` card
(daw/js/slice_midi.js, slice_sampler.js, synth_sounds.js, sampler_ui.js), run in node with the page's own store.js against
the fake engine of tests/_fakeengine.js: what the page sends is checked by the engine (names, arguments, note shape), and
what is left in the engine and in the page's history is read back."""
import unittest

from tests import _pagejs

SETUP = """
P.load(['util.js', 'store.js']);
HX.opHandlers = HX.opHandlers || {};
P.load(['synth_sounds.js', 'sampler_ui.js', 'slice_midi.js', 'slice_sampler.js']);
HX.toast = () => {};
HX.select = () => {};
const SRC = { id: 'src', name: 'Take', kind: 'audio', faderDb: -3, mute: false, solo: false,
  clips: [{ id: 'srcclip', name: 'Loop', kind: 'audio', start: 8, len: 4, path: '/audio/loop.wav', real: true }] };
HX.S.session = { tempo: 120, sampleRate: 48000, tracks: [SRC], returns: [], master: { id: 'master' }, sig: [4, 4] };
HX.songParts = { loudness: async () => null };
let EVENTS = [{ note: 38, startBeats: 0, lengthBeats: 0.25, velocity: 100 }, { note: 42, startBeats: 1.5, lengthBeats: 0.25, velocity: 80 },
              { note: 36, startBeats: 2, lengthBeats: 0.25, velocity: 110 }];
const posts = [];
HX.api = { inApp: true, post: async (url, payload) => {
  posts.push([url, payload]);
  if (url === '/api/daw/audio-to-midi') return { notes: EVENTS, engine: 'builtin' };
  if (url === '/api/daw/sounds/kit') return { path: '/kits/studio.sf2', name: 'Studio Kit', instrument: 'lv2:urn:test:sf2' };
  throw new Error('unexpected ' + url);
} };
const base = () => E.undo.length;
const regionOf = () => Object.values(E.regions)[0];
"""


class ConvertTests(unittest.TestCase):
    def test_audio_to_drums_makes_a_track_with_a_drum_kit_and_every_note_on_channel_10(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const spec = await HX.sliceMidi.convertClip(SRC, SRC.clips[0], 'drums');
  const add = E.callsOf('track_add_midi'), sf2 = E.callsOf('sf2_load'), imp = E.callsOf('midi_note_import_json_to_new_region_samples');
  const reg = regionOf(), t = E.tracks[0];
  out({ tracks: E.tracks.length, addInstrument: add.map((c) => c.args.instrument), sf2: sf2.map((c) => c.args),
    processor: t.plugins[0].processorId, channels: reg.notes.map((n) => n.channel), drum: reg.drum, pitches: reg.notes.map((n) => n.n),
    importIsDrum: imp[0].args.midi.is_drum_mode, history: HX.S.history.length, ops: HX.S.history[0].ops.length,
    label: HX.S.history[0].label, role: spec.role, local: HX.S.session.tracks.length, startSample: imp[0].args.startSample });
  await HX.undo();
  const after = { tracks: E.tracks.length, regions: Object.keys(E.regions).length, local: HX.S.session.tracks.length, future: HX.S.future.length };
  out(Object.assign(__out, { after }));
});
""")
        self.assertEqual(r["tracks"], 1)
        self.assertEqual(r["addInstrument"], ["lv2:urn:test:sf2"])
        self.assertEqual(r["sf2"], [{"track_id": r["sf2"][0]["track_id"], "processor_id": r["processor"], "path": "/kits/studio.sf2"}])
        self.assertEqual(r["channels"], [10, 10, 10])
        self.assertEqual(r["pitches"], [38, 42, 36])
        self.assertTrue(r["drum"])
        self.assertEqual((r["history"], r["ops"], r["role"]), (1, 1, "drums"))
        self.assertEqual(r["label"], "Audio → Drums: Loop")
        self.assertEqual(r["startSample"], 8 * 24000)          # the clip lies where its source clip does (beat 8 at 120 bpm)
        self.assertEqual(r["after"], {"tracks": 0, "regions": 0, "local": 1, "future": 1})

    def test_melody_and_harmony_make_a_track_with_the_synth_and_harmony_has_the_comp_sound(self):
        r = _pagejs.run(self, SETUP + """
EVENTS = [{ note: 64, startBeats: 0, lengthBeats: 1, velocity: 90 }, { note: 67, startBeats: 1, lengthBeats: 1, velocity: 90 }];
const cut = HX.synthSound.CONTROLS.indexOf('flt_cutoff'), ampD = HX.synthSound.CONTROLS.indexOf('amp_d');
const value = (t, i) => t.params['0:' + i];
run(async () => {
  await HX.sliceMidi.convertClip(SRC, SRC.clips[0], 'melody');
  const mel = E.tracks[0];
  const first = { instrument: mel.instrument, cutoff: value(mel, cut), ampD: value(mel, ampD), channels: Object.values(E.regions)[0].notes.map((n) => n.channel), sf2: E.callsOf('sf2_load').length };
  // a second clip, so the single-flight key of the first is not in the way
  const clip2 = { id: 'c2', name: 'Chords', kind: 'audio', start: 0, len: 4, path: '/audio/chords.wav', real: true };
  SRC.clips.push(clip2);
  await HX.sliceMidi.convertClip(SRC, clip2, 'harmony');
  const har = E.tracks[1];
  out({ first, harmony: { instrument: har.instrument, cutoff: value(har, cut), ampD: value(har, ampD) },
    tracks: E.tracks.length, history: HX.S.history.length, comp: HX.synthSound.SOUNDS.comp, lead: HX.synthSound.SOUNDS.lead });
});
""")
        self.assertEqual(r["tracks"], 2)
        self.assertEqual(r["history"], 2)
        self.assertEqual(r["first"]["instrument"], "lv2:urn:hypnomix:synth")
        self.assertEqual(r["first"]["channels"], [1, 1])
        self.assertEqual(r["first"]["sf2"], 0)
        self.assertEqual((r["first"]["cutoff"], r["first"]["ampD"]), (r["lead"]["flt_cutoff"], r["lead"]["amp_d"]))
        self.assertEqual(r["harmony"]["instrument"], "lv2:urn:hypnomix:synth")
        self.assertEqual((r["harmony"]["cutoff"], r["harmony"]["ampD"]), (r["comp"]["flt_cutoff"], r["comp"]["amp_d"]))
        self.assertNotEqual(r["comp"]["flt_cutoff"], r["lead"]["flt_cutoff"])

    def test_fader_sits_one_db_under_the_source_clip_when_loudness_is_measured(self):
        r = _pagejs.run(self, SETUP + """
HX.songParts.loudness = async (E2, tracks) => ({ loudness: { src: -12, [tracks[1].id]: -20 }, at: [] });
run(async () => {
  await HX.sliceMidi.convertClip(SRC, SRC.clips[0], 'drums');
  const measured = E.callsOf('track_set_fader_db').map((c) => c.args.db);
  HX.songParts.loudness = async () => null;                      // not measurable: the instrument's usual distance
  const clip2 = { id: 'c2', name: 'Other', kind: 'audio', start: 0, len: 4, path: '/audio/other.wav', real: true };
  SRC.clips.push(clip2);
  await HX.sliceMidi.convertClip(SRC, clip2, 'drums');
  out({ measured, all: E.callsOf('track_set_fader_db').map((c) => c.args.db), fader: E.tracks.map((t) => t.faderDb) });
});
""")
        # own fader -3, source -12 LU, new part -20 LU: -3 + (-12 - -20) - 1 = 4 dB
        self.assertEqual(r["measured"], [4])
        # not measured: the source's fader plus the kit's usual 5 dB
        self.assertEqual(r["all"], [4, 2])
        self.assertEqual(r["fader"], [4, 2])


class SliceTests(unittest.TestCase):
    def test_slice_fractions_are_capped_at_64_sorted_and_kept_to_six_decimals(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const many = Array.from({ length: 90 }, (_, i) => ({ startBeats: i * 0.04 }));
  const f = HX.sliceMidi.computeSliceFractions(many, 4);
  const odd = HX.sliceMidi.computeSliceFractions([{ startBeats: 4 / 3 }, { startBeats: 4 / 3 }, { startBeats: 0.5 }, { startBeats: 99 }], 4);
  const none = HX.sliceMidi.computeSliceFractions([], 4);
  out({ n: f.length, sorted: f.every((v, i) => i === 0 || v >= f[i - 1]), six: f.every((v) => Math.abs(v * 1e6 - Math.round(v * 1e6)) < 1e-6),
    first: f[0], last: f[f.length - 1], odd, none });
});
""")
        self.assertEqual(r["n"], 64)
        self.assertTrue(r["sorted"])
        self.assertTrue(r["six"])
        self.assertEqual(r["first"], 0)
        self.assertEqual(r["odd"], [0.125, 0.333333, 0.999])    # duplicates once, six decimals, never the very end of the clip
        self.assertEqual(r["none"], [0])

    def test_slice_to_midi_track_sends_the_simpler_with_its_slice_borders_and_notes_at_full_velocity(self):
        r = _pagejs.run(self, SETUP + """
EVENTS = [{ note: 36, startBeats: 0, lengthBeats: 1, velocity: 90 }, { note: 37, startBeats: 4 / 3, lengthBeats: 1, velocity: 70 },
          { note: 38, startBeats: 2.5, lengthBeats: 1, velocity: 100 }];
run(async () => {
  const spec = await HX.sliceMidi.sliceClip(SRC, SRC.clips[0], 'transients');
  const prop = E.callsOf('plugin_set_property').map((c) => c.args), ctl = E.callsOf('plugin_set_parameter_by_control_value').map((c) => [c.args.controlId, c.args.value]);
  out({ vel: Object.values(E.regions)[0].notes.map((n) => n.v), pitch: Object.values(E.regions)[0].notes.map((n) => n.n),
    uid: E.callsOf('plugin_add_by_unique_id').map((c) => c.args.uniqueId), file: E.callsOf('plugin_set_file').map((c) => c.args.path),
    prop: prop.map((p) => [p.propertyUri, p.value]), ctl, plan: spec.slicePlan.sliceCount, history: HX.S.history.length, tracks: E.tracks.length });
  await HX.undo();
  out(Object.assign(__out, { afterUndo: E.tracks.length, local: HX.S.session.tracks.length }));
});
""")
        self.assertEqual(r["vel"], [127, 127, 127])
        self.assertEqual(r["pitch"], [36, 37, 38])
        self.assertEqual(r["uid"], ["urn:hypnomix:simpler"])
        self.assertEqual(r["file"], ["/audio/loop.wav"])
        self.assertEqual(r["prop"], [["urn:hypnomix:simpler:slices", "0.000000,0.333333,0.625000"]])
        self.assertEqual(r["ctl"], [[4, 2], [18, 3], [19, 36]])
        self.assertEqual((r["plan"], r["history"], r["tracks"], r["afterUndo"], r["local"]), (3, 1, 1, 0, 1))

    def test_a_long_clip_says_where_its_64_slices_end(self):
        r = _pagejs.run(self, SETUP + """
const said = [];
HX.toast = (m) => { said.push(String(m)); };
EVENTS = Array.from({ length: 64 }, (_, i) => ({ note: 36 + i, startBeats: i * 0.5, lengthBeats: 0.5, velocity: 100 }));
run(async () => {
  await HX.sliceMidi.sliceClip(SRC, Object.assign({}, SRC.clips[0], { start: 0, len: 80 }), 'transients');
  await HX.sliceMidi.sliceClip(SRC, Object.assign({}, SRC.clips[0], { start: 0, len: 32 }), 'transients');
  await HX.sliceMidi.convertClip(SRC, Object.assign({}, SRC.clips[0], { start: 0, len: 80 }), 'drums');
  out({ said });
});
""")
        self.assertEqual(len(r["said"]), 3)
        self.assertIn("the first 64 hits, up to bar 9.", r["said"][0])
        self.assertNotIn("first 64", r["said"][1])     # every hit has its slice: nothing to say
        self.assertNotIn("first 64", r["said"][2])     # notes are not slices

    def test_slice_to_drum_rack_has_at_most_64_zones_one_per_pad_and_one_undo_step(self):
        r = _pagejs.run(self, SETUP + """
EVENTS = Array.from({ length: 80 }, (_, i) => ({ note: 36 + (i % 16), startBeats: i * 0.05, lengthBeats: 0.05, velocity: 100 }));
run(async () => {
  const spec = await HX.sliceMidi.sliceToDrumRack(SRC, SRC.clips[0], 'transients');
  const zonesCall = E.callsOf('plugin_set_property').map((c) => c.args)[0];
  const zones = HX.samplerUI.parseZones(zonesCall.value);
  out({ zones: zones.length, keys: zones.map((z) => z.rootKey), uri: zonesCall.propertyUri, plan: spec.slicePlan.sliceCount, pads: spec.drumRack.pads.length,
    notes: Object.values(E.regions)[0].notes.length, vel: Object.values(E.regions)[0].notes.every((n) => n.v === 127),
    ends: zones.every((z) => z.end > z.start && z.end <= 1), history: HX.S.history.length, ops: HX.S.history[0].ops.length,
    uid: E.callsOf('plugin_add_by_unique_id').map((c) => c.args.uniqueId) });
  await HX.undo();
  out(Object.assign(__out, { afterUndo: E.tracks.length }));
});
""")
        self.assertEqual(r["zones"], 64)
        self.assertEqual(r["keys"], list(range(36, 100)))
        self.assertEqual((r["plan"], r["pads"]), (64, 16))
        self.assertEqual(r["uri"], "urn:hypnomix:sampler:zones")
        self.assertEqual(r["uid"], ["urn:hypnomix:sampler"])
        self.assertTrue(r["ends"])
        self.assertTrue(r["vel"])
        self.assertEqual((r["history"], r["ops"], r["afterUndo"]), (1, 1, 0))


class SlicesCardTests(unittest.TestCase):
    MANIFEST = """
const ZONES = [0, 1, 2].map((i) => ({ path: '/audio/loop.wav', loKey: 36 + i, hiKey: 36 + i, rootKey: 36 + i, loVel: 0, hiVel: 127, rrGroup: 0, rrIdx: 0,
  gainDb: 0, pan: 0, tuneCents: 0, start: i / 3, end: (i + 1) / 3, loop: 0 }));
const manifest = (extra) => Object.assign({ name: 'Loop', zones: ZONES, baseNote: 36,
  pads: [36, 40, 44].map((n, i) => ({ note: n, name: 'Slice ' + (i + 1), path: '/audio/loop.wav' })),
  slices: [{ start: 0, end: 0.5, note: 36 }, { start: 0.5, end: 1, note: 37 }, { start: 1, end: 2, note: 38 }] }, extra);
"""

    def test_with_at_sec_the_clip_lies_there_with_one_note_per_slice_on_the_pad_notes(self):
        r = _pagejs.run(self, SETUP + self.MANIFEST + """
run(async () => {
  const spec = HX.sliceSampler.commitBuiltSamplerTrack(manifest({ at_sec: 2 }), SRC, SRC.clips[0]);
  await Promise.all(HX.S.history.map(() => HX.historyIdle()));
  await HX.historyIdle();
  const clip = spec.clips[0], reg = Object.values(E.regions)[0];
  out({ start: clip.start, len: clip.len, notes: clip.notes.map((n) => [n.t, n.len, n.pitch, n.vel]), history: HX.S.history.length,
    imported: reg.notes.map((n) => [n.beat, n.n, n.v]), startSample: E.callsOf('midi_note_import_json_to_new_region_samples')[0].args.startSample,
    tracks: E.tracks.length });
  await HX.undo();
  out(Object.assign(__out, { afterUndo: E.tracks.length }));
});
""")
        self.assertEqual(r["start"], 4)                                   # 2 s at 120 bpm
        self.assertEqual(r["len"], 4)                                     # to the end of the last slice: 2 s
        self.assertEqual(r["notes"], [[0, 1, 36, 127], [1, 1, 40, 127], [2, 2, 44, 127]])    # the pads' notes, as the card lists them
        self.assertEqual([x[1] for x in r["imported"]], [36, 40, 44])
        self.assertEqual([x[0] for x in r["imported"]], [0, 1, 2])
        self.assertEqual(r["startSample"], 4 * 24000)
        self.assertEqual((r["history"], r["tracks"], r["afterUndo"]), (1, 1, 0))

    def test_without_at_sec_the_clip_is_empty(self):
        r = _pagejs.run(self, SETUP + self.MANIFEST + """
run(async () => {
  const spec = HX.sliceSampler.commitBuiltSamplerTrack(manifest(), SRC, SRC.clips[0]);
  await HX.historyIdle();
  const reg = Object.values(E.regions)[0];
  out({ notes: spec.clips[0].notes.length, start: spec.clips[0].start, imported: reg ? reg.notes.length : -1, history: HX.S.history.length,
    zones: HX.samplerUI.parseZones(E.callsOf('plugin_set_property')[0].args.value).length });
});
""")
        self.assertEqual(r["notes"], 0)
        self.assertEqual(r["start"], 8)                                    # at its source clip
        self.assertEqual(r["imported"], 0)
        self.assertEqual((r["history"], r["zones"]), (1, 3))


if __name__ == "__main__":
    unittest.main()
