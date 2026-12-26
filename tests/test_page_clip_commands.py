"""daw/js/command_palette.js: the commands for the selected audio clip call the functions its right-click menu calls, and the
functions are the ones the real scripts give (run in node, tests/_pagejs.py)."""
import unittest

from tests import _pagejs

SETUP = """
P.load(['util.js', 'store.js', 'engine_job.js', 'song_parts.js', 'synth_sounds.js']);
HX.opHandlers = HX.opHandlers || {};
P.load(['slice_midi.js', 'stem_separate.js', 'layout_mode.js', 'ai_arranger.js', 'command_palette.js']);
const toasts = [], calls = [];
HX.toast = (t) => toasts.push(t);
const REAL = { convert: typeof HX.sliceMidi.convertClip, slice: typeof HX.sliceMidi.sliceClip, stems: typeof HX.stemSeparate.separateClip,
  arranger: typeof HX.openAiArranger, jam: typeof HX.openHypnoJam, find: typeof HX.findClip };
HX.sliceMidi.convertClip = async (t, c, mode) => { calls.push(['convert', t.id, c.id, mode]); };
HX.sliceMidi.sliceClip = async (t, c, mode) => { calls.push(['slice', t.id, c.id, mode]); };
HX.stemSeparate.separateClip = async (t, c, mode) => { if (c.id === 'bad') throw new Error('The file is gone.'); calls.push(['stems', t.id, c.id, mode]); };
HX.openAiArranger = (mode) => { calls.push(['arranger', mode]); return true; };
HX.openHypnoJam = () => { calls.push(['jam']); };
HX.S.session = { tempo: 120, sampleRate: 48000, returns: [], master: { id: 'master' }, sig: [4, 4], locators: [], tracks: [
  { id: 'gtr', name: 'Guitar', kind: 'audio', clips: [{ id: 'a', name: 'Take', kind: 'audio', start: 0, len: 8 }, { id: 'bad', name: 'Lost', kind: 'audio', start: 8, len: 8 }] },
  { id: 'syn', name: 'Synth', kind: 'midi', clips: [{ id: 'm', name: 'Notes', kind: 'midi', start: 0, len: 8, notes: [] }] }] };
const IDS = ['act:clipStems4', 'act:clipStems6', 'act:clipToMelody', 'act:clipToHarmony', 'act:clipToDrums', 'act:clipSlice', 'act:clipRemix'];
const press = async (id, clip) => { HX.S.ui.clipId = clip; const n = calls.length, m = toasts.length; HX.commandPalette.run(id); await new Promise((r) => setTimeout(r, 0));
  return { calls: calls.slice(n), toasts: toasts.slice(m) }; };
"""


class ClipCommands(unittest.TestCase):
    def test_each_command_reaches_its_tool_with_the_selected_clip(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const got = {};
  for (const id of IDS) got[id] = await press(id, 'a');
  got.jam = await press('act:hypnoJam', null);
  out({ REAL, got });
});""")
        self.assertEqual(set(r["REAL"].values()), {"function"}, r["REAL"])
        want = {"act:clipStems4": ["stems", "gtr", "a", "4stem"], "act:clipStems6": ["stems", "gtr", "a", "6stem"],
                "act:clipToMelody": ["convert", "gtr", "a", "melody"], "act:clipToHarmony": ["convert", "gtr", "a", "harmony"],
                "act:clipToDrums": ["convert", "gtr", "a", "drums"], "act:clipSlice": ["slice", "gtr", "a", "transients"],
                "act:clipRemix": ["arranger", "remix"], "jam": ["jam"]}
        self.assertEqual(r["got"], {k: {"calls": [v], "toasts": []} for k, v in want.items()})

    def test_without_an_audio_clip_a_command_says_so_and_does_nothing(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const got = [];
  for (const id of IDS) for (const clip of [null, 'm', 'gone']) got.push(await press(id, clip));
  out(got);
});""")
        self.assertEqual(len(r), 21)
        for one in r:
            self.assertEqual(one["calls"], [])
            self.assertEqual(len(one["toasts"]), 1)
            self.assertIn("Select an audio clip first", one["toasts"][0])

    def test_a_tool_that_fails_says_why(self):
        r = _pagejs.run(self, SETUP + "run(async () => { out(await press('act:clipStems4', 'bad')); });")
        self.assertEqual(r, {"calls": [], "toasts": ["The file is gone."]})


if __name__ == "__main__":
    unittest.main()
