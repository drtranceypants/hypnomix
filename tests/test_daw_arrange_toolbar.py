"""The Arrangement's tool row fits its header column (Group... and Import audio... reachable), the page never slides
sideways when a control is focused, and the track height survives a change of view. Held to the CSS and the source:
the widths themselves were not measured in a browser."""
import re
import unittest
from pathlib import Path

DAW = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw"


def css():
    return (DAW / "css" / "app.css").read_text(encoding="utf-8")


class ToolRowFits(unittest.TestCase):
    def test_the_header_column_is_wide_enough_for_the_second_row(self):
        w = int(re.search(r"--hdr-w:\s*(\d+)px", css()).group(1))
        arr = (DAW / "js" / "arrange.js").read_text(encoding="utf-8")
        grp = (DAW / "js" / "groups.js").read_text(encoding="utf-8")
        labels = ["Follow", "Tempo", "Group…", re.search(r"tool\('#importBtn', '([^']+)'", arr).group(1)]
        self.assertIn("'Group…'", grp)
        # about 6 px a letter at the toolbar's size, 6 px padding and a 4 px gap a button, 20 px for the column's own padding and border
        need = sum(len(x) * 6 + 6 + 4 for x in labels) + 20
        self.assertGreaterEqual(w, need, "the second row of tools would wrap to a third row and be clipped")
        self.assertGreaterEqual(w, 240)                               # room for a name beside the five header buttons too

    def test_the_tools_wrap_and_shrink_inside_their_cell(self):
        rule = [l for l in css().splitlines() if l.startswith(".arr-top .arr-tools")][0]
        for part in ("flex-wrap: nowrap", "min-width: 0"):
            self.assertIn(part, rule)
        arr = (DAW / "js" / "arrange.js").read_text(encoding="utf-8")
        self.assertIn("HX.bindToolbarOverflow", arr)

    def test_main_is_not_a_scroll_container(self):
        self.assertRegex(css(), r"\.main \{ position: relative; overflow: clip;")
        self.assertNotRegex(css(), r"\.main \{[^}]*overflow: hidden")

    def test_a_track_height_is_kept_across_views(self):
        tv = (DAW / "js" / "trackview.js").read_text(encoding="utf-8")
        self.assertIn("HX.on('session', TV.restore)", tv)             # the heights come back with the session, not from the track objects


if __name__ == "__main__":
    unittest.main()
