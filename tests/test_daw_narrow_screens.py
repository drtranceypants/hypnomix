"""Tests for Studio narrow-screen layout, top-bar wrapping from 1520 px down (checked in a real browser too),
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
        self.assertIn("flex-wrap: wrap", phone)
        self.assertNotIn("overflow-x: auto", phone)

    def test_phone_topbar_height_is_auto_so_wrapped_rows_are_not_clipped(self):
        # measured in a real browser at 390 px: a fixed 104 px bar cut off Save to ? (wraps to four rows)
        tour = "\n".join(b for b in media_blocks(read("css/tour.css")) if "max-width: 600px" in b)
        self.assertRegex(tour, r"--top-h:\s*auto")


class TopBar1101To1520m24(unittest.TestCase):
    """m24 / QA follow-up (breakpoint raised to 2280 px for the Comfortable default in 0.4.6): from 1101 to 1520 px (covering 1200, 1280, 1366 and 1440 px) the top bar wraps onto two rows,
    and from 1100 px down onto three, so Tour, Theme and ? stay on screen."""

    def test_topbar_wraps_up_to_1520px(self):
        tour_css = read("css/tour.css")
        blocks = [b for b in media_blocks(tour_css) if "max-width: 2280px" in b]
        self.assertEqual(len(blocks), 1, "missing @media (max-width: 2280px) rule in tour.css")
        self.assertIn(".topbar .ver { display: none; }", blocks[0])
        narrow = [b for b in media_blocks(tour_css) if "max-width: 960px" in b and "flex-wrap: wrap" in b]
        self.assertEqual(len(narrow), 1, "missing narrow wrap @media (max-width: 960px) rule in tour.css")
        self.assertRegex(narrow[0], r"--top-h:\s*104px")


CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
WIDTHS = [390, 1001, 1050, 1100, 1200, 1280, 1300, 1366, 1401, 1440, 1480, 1600, 1920]
HARNESS = """<!doctype html><meta charset="utf-8"><body style="margin:0"><script>
var W = %s, SRC = %s, out = {}, left = W.length;
function measure(f, w) {
  var d = f.contentDocument, bar = d.querySelector('.topbar');
  var loud = d.getElementById('loudField'); if (loud) { loud.hidden = false; d.getElementById('loudS').textContent = '-23.4'; }
  var demo = d.getElementById('demoBadge'); if (demo) demo.hidden = true;
  var ver = d.getElementById('verLabel'); if (ver) { ver.textContent = 'v0.4.3 \u00b7 engine 0.2.0'; ver.hidden = false; }
  setTimeout(function () {
    var br = bar.getBoundingClientRect(), bad = [];
    bar.querySelectorAll('.views button, .transport button, #topbarRight button').forEach(function (el) {
      if (!el.offsetParent) return;
      var r = el.getBoundingClientRect();
      if (r.right > w + 0.5 || r.right > br.right + 0.5 || r.bottom > br.bottom + 0.5) bad.push(el.id || el.textContent.trim());
    });
    out[w] = bad;
    if (--left === 0) { var p = document.createElement('pre'); p.id = 'OUT'; p.textContent = JSON.stringify(out); document.body.appendChild(p); }
  }, 200);
}
W.forEach(function (w) {
  var f = document.createElement('iframe'); f.style.cssText = 'display:block;border:0;width:' + w + 'px;height:700px';
  f.onload = function () { setTimeout(function () { measure(f, w); }, 1200); };
  f.src = SRC; document.body.appendChild(f);
});
</script>"""


class TopBarInARealBrowser(unittest.TestCase):
    """QA follow-up: measured in headless Chrome, as an engine-connected session looks (loudness and both versions shown),
    no top-bar button (Tour and Help included) sits past the right edge or below the bar at 390 to 1920 px. Skipped where Chrome is not installed."""

    def test_every_topbar_button_is_inside_the_bar_and_the_window(self):
        import json
        import subprocess
        import tempfile
        if not Path(CHROME).is_file():
            self.skipTest("Google Chrome is not installed")
        with tempfile.TemporaryDirectory() as t:
            page = Path(t) / "harness.html"
            page.write_text(HARNESS % (json.dumps(WIDTHS), json.dumps((ROOT / "index.html").resolve().as_uri())),
                            encoding="utf-8")
            p = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                                "--use-mock-keychain", "--password-store=basic",
                                "--user-data-dir=" + str(Path(t) / "profile"), "--window-size=1600,900",
                                "--virtual-time-budget=8000", "--allow-file-access-from-files", "--dump-dom", page.as_uri()],
                               capture_output=True, text=True, encoding="utf-8", timeout=120)
        m = re.search(r'<pre id="OUT">([^<]*)</pre>', p.stdout)
        if not m:
            self.skipTest("headless Chrome gave no measurement")
        out = json.loads(m.group(1))
        self.assertEqual(sorted(out, key=int), [str(w) for w in WIDTHS])
        self.assertEqual({w: bad for w, bad in out.items() if bad}, {}, "top-bar buttons cut off, by window width")


class AssistantHeadNeverWidensThePage(unittest.TestCase):
    """The Assistant's header (tag, tabs, two buttons) is wider than the dock at 700-1000 px; it used to push the page
    sideways by about 33 px. The tag now shrinks and the header clips instead."""

    def test_css_lets_the_head_shrink(self):
        css = read("css/app.css")
        self.assertRegex(css, r"\.as-head\s*\{\s*min-width:\s*0;\s*overflow:\s*hidden;")
        self.assertRegex(css, r"\.as-head \.demo-tag\s*\{[^}]*text-overflow:\s*ellipsis")

    def test_the_page_does_not_scroll_sideways_in_a_real_browser(self):
        import json
        import subprocess
        import tempfile
        if not Path(CHROME).is_file():
            self.skipTest("Google Chrome is not installed")
        harness = """<!doctype html><meta charset="utf-8"><body style="margin:0"><script>
var W = [700, 800, 900, 1000], SRC = %s, out = {}, left = W.length;
W.forEach(function (w) {
  var f = document.createElement('iframe'); f.style.cssText = 'display:block;border:0;width:' + w + 'px;height:700px';
  f.onload = function () { setTimeout(function () {
    out[w] = f.contentDocument.documentElement.scrollWidth - w;
    if (--left === 0) { var p = document.createElement('pre'); p.id = 'OUT'; p.textContent = JSON.stringify(out); document.body.appendChild(p); }
  }, 1500); };
  f.src = SRC; document.body.appendChild(f);
});
</script>""" % json.dumps((ROOT / "index.html").resolve().as_uri())
        with tempfile.TemporaryDirectory() as t:
            page = Path(t) / "harness.html"
            page.write_text(harness, encoding="utf-8")
            p = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                                "--use-mock-keychain", "--password-store=basic",
                                "--user-data-dir=" + str(Path(t) / "profile"), "--window-size=1600,900",
                                "--virtual-time-budget=8000", "--allow-file-access-from-files", "--dump-dom", page.as_uri()],
                               capture_output=True, text=True, encoding="utf-8", timeout=120)
        m = re.search(r'<pre id="OUT">([^<]*)</pre>', p.stdout)
        if not m:
            self.skipTest("headless Chrome gave no measurement")
        self.assertEqual({w: x for w, x in json.loads(m.group(1)).items() if x > 0}, {}, "page wider than the window, by width")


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


class ArrangeToolsNeverClipped(unittest.TestCase):
    """0.4.6 check: the Arrange tools column (track-header width) must grow to fit its rows; a max-height with
    overflow hidden clipped Add track, Group and Import at every width and size."""

    def test_arr_tools_has_no_height_cap(self):
        css = read("css/app.css")
        rule = re.search(r"^\.arr-top \.arr-tools \{([^}]*)\}", css, re.M)
        self.assertIsNotNone(rule)
        self.assertNotIn("max-height", rule.group(1))
        self.assertNotIn("overflow: hidden", rule.group(1))
