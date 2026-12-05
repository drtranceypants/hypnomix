"""Regression tests for the HypnoMix Studio GUI Layout & Polish Pass (R35).

Verifies that buttons, pills, labels, toolbars, top bar, Arrangement tool row,
Session view grid/scenes, Mixer strips, Device Chain cards, Assistant panel,
Review bar, Status bar, and Tour card have explicit anti-squish (`flex-shrink: 0`,
`white-space: nowrap`, adequate `min-width`) and overflow/ellipsis (`min-width: 0`,
`overflow: hidden`, `text-overflow: ellipsis`, `flex-wrap: wrap`) rules.
"""
import re
import unittest
from pathlib import Path

from hypnomix.app import daw as DW

ROOT = Path(DW.ROOT)


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def rule_body(css: str, selector: str) -> str:
    """Return the concatenated declaration bodies for exact selector matches."""
    pat = re.compile(r"(?:^|\n)\s*" + re.escape(selector) + r"\s*\{([^}]*)\}", re.S)
    matches = pat.findall(css)
    if not matches:
        raise AssertionError(f"CSS rule not found: {selector}")
    return "\n".join(matches)


class TapTempoButtonPolish(unittest.TestCase):
    def test_tap_button_never_squishes_or_wraps(self):
        live = read("css/live.css")
        body = rule_body(live, ".tbtn.tap")
        self.assertIn("flex-shrink: 0", body)
        self.assertIn("white-space: nowrap", body)
        m = re.search(r"min-width:\s*(\d+)px", body)
        self.assertIsNotNone(m, ".tbtn.tap must declare a min-width")
        self.assertGreaterEqual(int(m.group(1)), 36)
        self.assertRegex(body, r"padding:\s*0\s+var\(--s4\)")

    def test_tbtn_base_prevents_shrinking_and_wrapping(self):
        app = read("css/app.css")
        body = rule_body(app, ".tbtn")
        self.assertIn("flex-shrink: 0", body)
        self.assertIn("white-space: nowrap", body)


class TopBarAndSharedControlsPolish(unittest.TestCase):
    def setUp(self):
        self.app = read("css/app.css")
        self.html = read("index.html")

    def test_shared_controls_do_not_squish(self):
        for sel in (".seg", ".seg button", ".btn", ".field", ".connect", ".pill", ".cpu", ".sep"):
            body = rule_body(self.app, sel)
            self.assertIn("flex-shrink: 0", body, f"{sel} missing flex-shrink: 0")
        for sel in (".seg button", ".btn", ".field", ".connect", ".pill", ".cpu"):
            body = rule_body(self.app, sel)
            self.assertIn("white-space: nowrap", body, f"{sel} missing white-space: nowrap")
        self.assertIn("flex-shrink: 0", rule_body(self.app, ".tog"))

    def test_brand_name_ellipsizes_cleanly(self):
        body = rule_body(self.app, ".brand-name")
        self.assertIn("text-overflow: ellipsis", body)
        self.assertIn("overflow: hidden", body)
        self.assertIn("white-space: nowrap", body)

    def test_appbar_items_do_not_squish(self):
        self.assertIn("flex-shrink: 0", rule_body(self.app, ".appbar-brand"))
        self.assertIn("flex-shrink: 0", rule_body(self.app, ".appbar a"))

    def test_theme_button_attribute_spacing(self):
        self.assertIn('id="btnTheme" data-info=', self.html)
        self.assertNotIn('id="btnTheme"data-info=', self.html)


class ViewsAndPanelsLayoutPolish(unittest.TestCase):
    def setUp(self):
        self.app = read("css/app.css")
        self.live = read("css/live.css")
        self.tour = read("css/tour.css")

    def test_arrangement_controls_and_footer(self):
        self.assertIn("flex-shrink: 0", rule_body(self.app, ".arr-tools .arr-zoom"))
        self.assertIn("white-space: nowrap", rule_body(self.app, ".arr-tools .arr-zoom"))
        self.assertIn("flex-shrink: 0", rule_body(self.app, ".th .th-ctl"))
        foot = rule_body(self.app, ".arr-foot .hint")
        self.assertIn("text-overflow: ellipsis", foot)
        self.assertIn("overflow: hidden", foot)
        self.assertIn("white-space: nowrap", foot)

    def test_session_grid_and_scenes_column(self):
        col_h = rule_body(self.app, ".sg .col-h")
        self.assertIn("overflow: hidden", col_h)
        self.assertIn("text-overflow: ellipsis", col_h)
        slot = rule_body(self.app, ".slot")
        self.assertIn("min-width: 0", slot)
        self.assertIn("overflow: hidden", slot)
        scene = rule_body(self.app, ".scene")
        self.assertIn("min-width: 0", scene)
        self.assertIn("overflow: hidden", scene)
        self.assertIn("white-space: nowrap", scene)
        self.assertIn("flex-shrink: 0", rule_body(self.app, ".scene small"))

    def test_mixer_strip_labels_and_readouts(self):
        self.assertIn("min-width: 0", rule_body(self.app, ".strip .sendrow"))
        self.assertIn("flex-shrink: 0", rule_body(self.app, ".strip .send-pos"))
        self.assertIn("white-space: nowrap", rule_body(self.app, ".strip .send-pos"))
        self.assertIn("text-overflow: ellipsis", rule_body(self.app, ".strip .s-foot .val"))
        self.assertIn("text-overflow: ellipsis", rule_body(self.app, ".strip .peak"))
        self.assertIn("flex-shrink: 0", rule_body(self.live, ".strip .s-del"))
        self.assertIn("flex-shrink: 0", rule_body(self.live, ".strip .sv"))

    def test_device_chain_header_and_cards(self):
        dh = rule_body(self.app, ".dev-head")
        self.assertIn("min-width: 0", dh)
        self.assertIn("overflow-x: auto", dh)
        self.assertIn("text-overflow: ellipsis", rule_body(self.app, ".dev-t b"))
        self.assertIn("flex-shrink: 0", rule_body(self.app, ".dev-t small"))
        self.assertIn("text-overflow: ellipsis", rule_body(self.app, ".param .pv"))
        self.assertIn("flex-shrink: 0", rule_body(self.app, ".dev-ed"))
        self.assertIn("flex-shrink: 0", rule_body(self.live, ".dev-x"))

    def test_assistant_panel_cards_and_chips(self):
        self.assertIn("white-space: nowrap", rule_body(self.app, ".as-head .t"))
        chip = rule_body(self.app, ".chip-btn")
        self.assertIn("white-space: nowrap", chip)
        self.assertIn("text-overflow: ellipsis", chip)
        self.assertIn("text-overflow: ellipsis", rule_body(self.app, ".card-h b"))
        self.assertIn("flex-shrink: 0", rule_body(self.app, ".card-h small"))
        self.assertIn("flex-wrap: wrap", rule_body(self.app, ".card-f"))
        self.assertIn("flex-shrink: 0", rule_body(self.app, ".as-input .box .mode"))

    def test_review_bar_status_bar_and_tour_header(self):
        rv = rule_body(self.app, ".rv-bar")
        self.assertIn("overflow: visible", rv)
        self.assertIn("white-space: nowrap", rv)
        self.assertIn("overflow: hidden", rule_body(self.app, ".status"))
        self.assertIn("flex-shrink: 0", rule_body(self.app, ".status .status-engine"))
        self.assertIn("min-width: 0", rule_body(self.tour, ".tour-top"))
        self.assertIn("flex-shrink: 0", rule_body(self.tour, ".tour-x"))



class PhoneWidthNoSideScroll(unittest.TestCase):
    """QA v1.0.3: at 390 px every Studio view scrolled sideways (scrollWidth 682 / 637 / 474)."""

    def setUp(self):
        self.app = read("css/app.css")

    def phone_block(self) -> str:
        i = self.app.index("@media (max-width: 600px) {\n  :root { --browser-w: 0px;")
        return self.app[i:self.app.index("\n}\n", i)]

    def test_status_bar_clips_its_screen_reader_labels(self):
        # .sr-only labels (position: absolute) took their containing block from the page, not the clipped bar
        body = rule_body(self.app, "footer.status, .status")
        self.assertIn("overflow: hidden", body)
        self.assertIn("position: relative", body)

    def test_phone_main_view_drops_its_desktop_floor(self):
        block = self.phone_block()
        self.assertIn(".main { min-width: 0; }", block)
        self.assertIn(".status { gap: var(--s3); overflow: hidden; }", block)

    def test_review_assistant_bar_input_can_shrink_on_a_phone(self):
        self.assertIn("@media (max-width: 600px) {\n  html .app[data-view=\"review\"].as-bottom-dock.as-solo-compact "
                      ".assistant.as-compact-bar .as-input { min-width: 0; }", self.app)


if __name__ == "__main__":
    unittest.main()
