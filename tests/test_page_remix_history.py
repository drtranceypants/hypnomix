"""The list of remixes in a song (daw/js/remix_mode.js): a song that is opened again still says which remixes it holds, read
from the "R2 · …" tracks and markers they left. Before, the list said "0 added". Run in node."""
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.app import daw_remix, daw_render
from tests import _pagejs


class RemixesInThisSong(unittest.TestCase):
    def test_a_song_opened_again_still_lists_its_remixes(self):
        r = _pagejs.run(self, """
P.load(['util.js', 'store.js', 'timemap.js', 'tempogrid.js', 'song_parts.js', 'remix_mode.js']);
run(async () => {
  const clip = (start) => ({ start, len: 8 });
  HX.S.session = { tempo: 120, sampleRate: 48000, meter: [4, 4], returns: [], master: { id: 'm' }, markers: [{ name: 'R2 · Intro', beat: 128 }],
    tracks: [{ id: '1', name: 'Voice', clips: [clip(0)] }, { id: '2', name: 'R1 · Drums', clips: [clip(64)] }, { id: '3', name: 'R1 · Bass', clips: [clip(68)] },
      { id: '4', name: 'R2 · Drums', clips: [clip(132)] }, { id: '5', name: 'R3 · Pad', clips: [] }] };
  const R = HX.remixMode;
  const all = R.earlierRemixes();
  R.state.history = [{ version: 2 }];                     // made since the page was opened: it has its own row
  out({ all, rest: R.earlierRemixes().map((x) => x.version) });
});
""")
        self.assertEqual(r["all"], [{"version": 3, "tracks": 1, "startBar": 0}, {"version": 2, "tracks": 1, "startBar": 33},
                                    {"version": 1, "tracks": 2, "startBar": 17}])
        self.assertEqual(r["rest"], [3, 1])

    def test_replaced_drums_do_not_play_in_the_remix(self):
        """"A new beat instead" copied the old drums into the remix as well, so both played."""
        r = _pagejs.run(self, """
P.load(['util.js', 'store.js', 'timemap.js', 'tempogrid.js', 'song_parts.js', 'remix_mode.js']);
run(async () => {
  const clip = (id) => ({ id, start: 0, len: 64 });
  HX.S.session = { tempo: 120, sampleRate: 48000, meter: [4, 4], returns: [], master: { id: 'm' }, markers: [],
    tracks: [{ id: '1', name: 'Voice', clips: [clip('v')] }, { id: '2', name: 'Drums', clips: [clip('d')] }] };
  HX.mcp.tools = ['region_copy_to_bbt', 'region_mute'];
  const R = HX.remixMode, got = {};
  for (const mode of ['append_after', 'overlay_existing']) {
    const calls = [];
    const job = { tracks: [], takeBack() {}, call: async (tool, a) => { calls.push([tool, a.regionId || a.region_id]); return {}; } };
    const r = await R.applyLiveEngineStemsAndScenes({ bars: 16, target_bpm: 120 }, { stems: [], left_out_tracks: ['2'] },
      mode === 'append_after' ? 17 : 1, 1, job, Object.assign(R.defaultPrefs(), { placement_mode: mode, add_to_session_scenes: false }));
    got[mode] = { calls: calls.filter((c) => /^region/.test(c[0])), muted: r.mutedClips };
  }
  out(got);
});
""")
        self.assertEqual(r["append_after"], {"calls": [["region_copy_to_bbt", "v"]], "muted": []})
        self.assertEqual(r["overlay_existing"], {"calls": [["region_mute", "d"]], "muted": [{"trackId": "2", "id": "d"}]})

    def test_the_server_says_which_tracks_a_remix_plays_without(self):
        mix = [{"track": "1", "name": "Voice", "path": "/a/v.wav", "vocal": True}, {"track": "2", "name": "Audio 2", "path": "/a/Drums.wav"},
               {"track": "3", "name": "Old kit", "path": "/a/k.wav", "keep": True}, {"track": "4", "name": "Bass", "path": "/a/b.wav"}]
        body = {"host_mix": mix, "note_tracks": [{"id": "5", "name": "Kick notes"}, {"id": "6", "name": "Keys"}]}
        acts = {"drums": "replace", "bass": "layer_overdub"}
        self.assertEqual(daw_remix._left_out(body, {"instrument_actions": acts}), ["2", "5"])      # a locked track (3) stays
        self.assertEqual([bool(x.get("replaced")) for x in mix], [False, True, False, False])
        self.assertEqual(daw_remix._left_out(body, {"instrument_actions": {"drums": "keep"}}), [])

    def test_a_new_beat_starts_level_with_the_drums_it_replaces(self):
        t = np.arange(48000 * 8) / 48000
        tone = np.stack([0.2 * np.sin(2 * np.pi * 220 * t)] * 2, 1)
        with tempfile.TemporaryDirectory(prefix="hypnomix-remix-level-") as td:
            for name, y in (("own", tone), ("new", tone * 0.7)):
                sf.write(str(Path(td) / f"{name}.wav"), y, 48000, subtype="FLOAT")
            got = {}
            for how in ("layer_overdub", "replace"):
                body = {"host_mix": [{"track": "2", "name": "Drums", "path": str(Path(td) / "own.wav"), "start_s": 0.0, "length_s": 8.0}]}
                remix = {"target_bpm": 120, "bars": 4, "instrument_actions": {"drums": how}}
                daw_remix._left_out(body, remix)
                got[how] = daw_remix._level_beside([{"role": "drums", "path": str(Path(td) / "new.wav")}], body, remix,
                                                   body["host_mix"], None, daw_render, 48000)["drums"]["under_lu"]
        self.assertAlmostEqual(got["layer_overdub"], 2.0, delta=0.2)
        self.assertAlmostEqual(got["replace"], 0.0, delta=0.2)

    def test_stop_asking_me_says_where_the_questions_come_back(self):
        """The question went away without a word, so nobody knew where to switch it on again."""
        r = _pagejs.run(self, """
P.load(['util.js', 'store.js', 'timemap.js', 'tempogrid.js', 'song_parts.js', 'remix_mode.js']);
run(async () => {
  HX.S.session = { tempo: 120, sampleRate: 48000, meter: [4, 4], returns: [], master: { id: 'm' }, markers: [], tracks: [] };
  const sent = [];
  HX.api = HX.api || {};
  HX.api.post = async (url, body) => { sent.push(body.choice); return { result: { say: "I won't ask any more." } }; };
  const R = HX.remixMode;
  R.state.guideQuestion = { id: 'remix_drums', choices: [] };
  await R.answerGuideQuestion('stop');
  out({ sent, say: R.state.guideSay, question: R.state.guideQuestion });
});
""")
        self.assertEqual(r, {"sent": ["stop"], "say": "I won't ask any more.", "question": None})

    def test_no_zero_is_shown(self):
        js = (_pagejs.DAW_JS / "remix_mode.js").read_text(encoding="utf-8")
        self.assertNotIn("+ ' added'", js)


if __name__ == "__main__":
    unittest.main()
