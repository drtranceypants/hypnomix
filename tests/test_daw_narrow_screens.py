"""Tests for Studio narrow-screen layout, top-bar wrapping at 1024-1100 px,
track toggle touch targets, --tx3 contrast, and the tour offer at <=600 px.

Covers QA bugs M13, m24, m25, c18, and c19.
"""
import re
import unittest
from pathlib import Path

from hypnomix.app import daw as DW

ROOT = Path(DW.ROOT)


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def media_blocks(css):
    """Every @media block's text (its braces matched)."""
    out = []
    for m in re.finditer(r"@media[^{]*\{", css):
        i, depth = m.end(), 1
        while depth and i < len(css):
            depth += {"{": 1, "}": -1}.get(css[i], 0)
            i += 1
        out.append(css[m.start():i])
    return out


def relative_luminance(hex_color):
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))

    def lin(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast_ratio(c1, c2):
    l1, l2 = sorted((relative_luminance(c1), relative_luminance(c2)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


class NarrowScreenLayoutM13(unittest.TestCase):
    """M13: <=600 px single-column layout so Studio does not scroll sideways at 390 px."""

    def test_phone_breakpoint_uses_single_column_and_collapses_assistant(self):
        app_css = read("css/app.css")
        blocks = [b for b in media_blocks(app_css) if "max-width: 600px" in b]
        self.assertGreaterEqual(len(blocks), 1, "missing @media (max-width: 600px) phone breakpoint in app.css")
        phone = "\n".join(blocks)
        self.assertIn("grid-template-columns: minmax(0, 1fr)", phone)
        self.assertIn('"dev"', phone)
        self.assertIn('"dock"', phone)
        self.assertRegex(phone, r"\.assistant\s*\{[^}]*max-height:\s*\d+px")
        self.assertIn("overflow-x: auto", phone)

    def test_phone_topbar_height_is_auto_so_wrapped_rows_are_not_clipped(self):
        # measured in a real browser at 390 px: a fixed 104 px bar cut off Save to ? (wraps to four rows)
        tour = "\n".join(b for b in media_blocks(read("css/tour.css")) if "max-width: 600px" in b)
        self.assertRegex(tour, r"--top-h:\s*auto")


class TopBar1024To1400m24(unittest.TestCase):
    """m24 / QA follow-up: from 1001 to 1400 px (covering 1100, 1200, 1280 and 1366 px) the top bar wraps so Tour, Theme and ? stay on screen."""

    def test_topbar_wraps_up_to_1400px(self):
        tour_css = read("css/tour.css")
        blocks = [b for b in media_blocks(tour_css) if "max-width: 1400px" in b]
        self.assertGreaterEqual(len(blocks), 1, "missing @media (max-width: 1400px) rule in tour.css")
        block = "\n".join(blocks)
        self.assertIn("flex-wrap: wrap", block)
        self.assertIn(".topbar .ver { display: none; }", block)
        self.assertRegex(block, r"--top-h:\s*\d+px")


class TrackToggleHitAream25(unittest.TestCase):
    """m25: .tog keeps its 18x16 drawn size while enlarging its hit area to >=24x24 and larger on coarse pointers."""

    def test_tog_has_enlarged_pseudo_hit_area_and_coarse_pointer_rule(self):
        app_css = read("css/app.css")
        # Drawn size unchanged
        self.assertRegex(app_css, r"\.tog\s*\{[^}]*width:\s*18px;\s*height:\s*16px;")
        self.assertRegex(app_css, r"\.tog\s*\{[^}]*position:\s*relative;")
        # Pseudo-element hit area at least 24x24
        m = re.search(r"\.tog::after\s*\{([^}]*)\}", app_css)
        self.assertIsNotNone(m, "missing .tog::after hit-area rule")
        body = m.group(1)
        w = re.search(r"width:\s*(\d+)px", body)
        h = re.search(r"height:\s*(\d+)px", body)
        self.assertIsNotNone(w)
        self.assertIsNotNone(h)
        self.assertGreaterEqual(int(w.group(1)), 24)
        self.assertGreaterEqual(int(h.group(1)), 24)
        # Coarse pointer rule
        coarse = [b for b in media_blocks(app_css) if "pointer: coarse" in b and ".tog::after" in b]
        self.assertGreaterEqual(len(coarse), 1, "missing @media (pointer: coarse) rule for .tog::after")

    def test_hit_areas_never_cover_a_neighbouring_toggle(self):
        # measured at 390 px with a coarse pointer: without this, the right 5 px of M toggled S and of S armed recording
        app_css = read("css/app.css")
        self.assertRegex(app_css, r"\.tog::after\s*\{[^}]*z-index:\s*-1")
        rule = re.search(r"([^{}]*)\{\s*isolation:\s*isolate;\s*\}", app_css)
        self.assertIsNotNone(rule, "the rows that hold toggles must be isolated")
        for row in (".th-ctl", ".s-foot .row", ".rec-track-row"):
            self.assertIn(row, rule.group(1))


class LabelContrastC18(unittest.TestCase):
    """c18: --tx3 in both dark and light themes meets >= 4.5:1 contrast on bg0, bg1, bg2."""

    def _theme_vars(self, header_pat):
        css = read("css/app.css")
        m = re.search(header_pat + r"\s*\{([^}]*)\}", css, re.S)
        self.assertIsNotNone(m, f"theme block not found: {header_pat}")
        return dict(re.findall(r"(--[a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\s*;", m.group(1)))

    def test_dark_tx3_contrast_at_least_4_5(self):
        v = self._theme_vars(r":root,\s*\[data-theme=\"dark\"\]")
        for bg in ("--bg0", "--bg1", "--bg2"):
            cr = contrast_ratio(v["--tx3"], v[bg])
            self.assertGreaterEqual(cr, 4.5, f"dark --tx3 ({v['--tx3']}) on {bg} ({v[bg]}) is {cr:.2f}:1 < 4.5:1")
        # Not louder than main text (--tx0)
        self.assertLess(contrast_ratio(v["--tx3"], v["--bg1"]), contrast_ratio(v["--tx0"], v["--bg1"]))
        # Still the quietest grey: never louder than the secondary text (--tx2)
        self.assertLessEqual(contrast_ratio(v["--tx3"], v["--bg1"]), contrast_ratio(v["--tx2"], v["--bg1"]))

    def test_light_tx3_contrast_at_least_4_5(self):
        v = self._theme_vars(r"\[data-theme=\"light\"\]")
        for bg in ("--bg0", "--bg1", "--bg2"):
            cr = contrast_ratio(v["--tx3"], v[bg])
            self.assertGreaterEqual(cr, 4.5, f"light --tx3 ({v['--tx3']}) on {bg} ({v[bg]}) is {cr:.2f}:1 < 4.5:1")
        # Not louder than main text (--tx0)
        self.assertLess(contrast_ratio(v["--tx3"], v["--bg1"]), contrast_ratio(v["--tx0"], v["--bg1"]))
        # Still the quietest grey: never louder than the secondary text (--tx2)
        self.assertLessEqual(contrast_ratio(v["--tx3"], v["--bg1"]), contrast_ratio(v["--tx2"], v["--bg1"]))


class TourOfferNarrowC19(unittest.TestCase):
    """c19: at <=600 px the tour offer sits full width above the status bar, never over the Assistant input."""

    def test_tour_offer_full_width_above_status_at_600px(self):
        tour_css = read("css/tour.css")
        blocks = [b for b in media_blocks(tour_css) if "max-width: 600px" in b and ".tour-offer" in b]
        self.assertGreaterEqual(len(blocks), 1, "missing @media (max-width: 600px) rule for .tour-offer in tour.css")
        block = blocks[-1]
        self.assertIn("left: 8px", block)
        self.assertIn("right: 8px", block)
        self.assertIn("width: auto", block)
        self.assertIn("bottom:", block)
        self.assertNotIn("368px", block)


if __name__ == "__main__":
    unittest.main()
