"""Rainbow track colours (js/mock.js, js/store.js, js/app.js): one canonical rule, a group bus follows its first track."""
import re
import unittest

from tests.test_daw_keys import JS, run_js


class RainbowColours(unittest.TestCase):
    FILES = ["store.js"]

    def test_tracks_step_through_the_wheel_and_a_group_takes_its_first_tracks_colour(self):
        r = run_js(self, r"""
function trk(id, extra) { return Object.assign({ id: id, kind: 'audio', color: '#000' }, extra || {}); }
var pal = HX.RAINBOW_PALETTE;
var plain = { tracks: [trk('a'), trk('b'), trk('c')] };
HX.applyRainbowTrackColors(plain);
var grouped = { tracks: [trk('g', { kind: 'bus', isGroup: true }), trk('a'), trk('b'), trk('r', { kind: 'bus' }), trk('c')] };
HX.applyRainbowTrackColors(grouped);
var many = { tracks: [] }; for (var i = 0; i < 14; i++) many.tracks.push(trk('t' + i));
HX.applyRainbowTrackColors(many);
print(JSON.stringify({
  plain: plain.tracks.map(function (t) { return pal.indexOf(t.color); }),
  grouped: grouped.tracks.map(function (t) { return t.color === '#000' ? -1 : pal.indexOf(t.color); }),
  wrap: [pal.indexOf(many.tracks[12].color), pal.indexOf(many.tracks[13].color)],
  empty: HX.applyRainbowTrackColors({ tracks: [] }).tracks.length,
  none: HX.applyRainbowTrackColors(null),
  menus: HX.STUDIO_COLORS === HX.RAINBOW_PALETTE,
}));
""", self.FILES)
        self.assertEqual(r["plain"], [0, 1, 2])
        # the group bus is not counted (grouping never shifts the other tracks) and wears its first track's colour;
        # a plain bus keeps its own
        self.assertEqual(r["grouped"], [0, 0, 1, -1, 2])
        self.assertEqual(r["wrap"], [0, 1])
        self.assertEqual(r["empty"], 0)
        self.assertIsNone(r["none"])
        self.assertTrue(r["menus"])

    def test_the_three_copies_are_the_same_and_no_muted_palette_overrides_the_menus(self):
        bodies = []
        for f in ("mock.js", "store.js", "app.js"):
            src = (JS / f).read_text(encoding="utf-8")
            m = re.search(r"HX\.applyRainbowTrackColors = (?:HX\.applyRainbowTrackColors \|\| )?function \(sess\) \{(.*?)\n  \};", src, re.S)
            self.assertIsNotNone(m, f)
            bodies.append(m.group(1))
        self.assertEqual(bodies[0], bodies[1])
        self.assertEqual(bodies[0], bodies[2])
        self.assertNotIn("'#d9967a'", (JS / "app.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
