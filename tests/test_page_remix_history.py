"""The list of remixes in a song (daw/js/remix_mode.js): a song that is opened again still says which remixes it holds, read
from the "R2 · …" tracks and markers they left. Before, the list said "0 added". Run in node."""
import unittest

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

    def test_no_zero_is_shown(self):
        js = (_pagejs.DAW_JS / "remix_mode.js").read_text(encoding="utf-8")
        self.assertNotIn("+ ' added'", js)


if __name__ == "__main__":
    unittest.main()
