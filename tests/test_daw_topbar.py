"""The DAW view's top bar and status bar (hypnomix/app/daw/): two rules from review, pinned.

1. The top bar's loudness field shows the loudness number (short-term LUFS) only, at every width. Momentary loudness,
   true peak and correlation are in the status bar, and no width rule (@media) hides or reshapes the loudness field:
   with the engine's meter stream on, the top bar used to overflow (the whole page scrolled sideways) between about
   1320 and 1590 px. The width checks themselves (1280, 1440, 1441, 1520, 1521, 1600 and 1920 px, stream on and the demo
   song) were made in a real page; these are the static rules that keep them true.
2. The status bar names the engine "HypnoMix engine" and its version, never the name the engine's MCP surface gives
   itself (serverInfo.name): renaming that surface must change nothing on the page."""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW

ROOT = Path(DW.ROOT)


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def element(html, el_id):
    """The outer HTML of the element with this id (its tag's matching close: the markup here nests plainly)."""
    m = re.search(r'<(\w+)\b[^>]*\bid="%s"[^>]*>' % re.escape(el_id), html)
    if not m:
        return None
    tag, i, depth = m.group(1), m.end(), 1
    pat = re.compile(r"<(/?)%s\b[^>]*>" % tag)
    while depth:
        t = pat.search(html, i)
        if not t:
            return html[m.start():]
        depth += -1 if t.group(1) else 1
        i = t.end()
    return html[m.start():i]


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


class TopBarLoudness(unittest.TestCase):
    def setUp(self):
        self.html = read("index.html")
        self.field = element(self.html, "loudField")
        self.assertIsNotNone(self.field, "the top bar's loudness field is gone")

    def test_the_top_bar_field_holds_only_the_lufs_number(self):
        self.assertIn('class="field loud"', self.field)
        self.assertEqual(re.findall(r'class="num"[^>]*id="(\w+)"', self.field), ["loudS"])
        units = re.findall(r'<span class="unit">([^<]*)</span>', self.field)
        self.assertEqual(units, ["LUFS"])
        for gone in ("loudM", "loudTP", "loudC", ">TP<", "dBTP", ">C<"):
            self.assertNotIn(gone, self.field)

    def test_momentary_true_peak_and_correlation_are_in_the_status_bar(self):
        footer = element(self.html, "loudStatus")
        self.assertIsNotNone(footer, "the status bar's loudness readout is gone")
        status = self.html[self.html.index('<footer class="status">'):self.html.index("</footer>")]
        self.assertIn('id="loudStatus"', status)
        for want in ('id="loudM"', 'id="loudTP"', 'id="loudC"', ">dBTP<"):
            self.assertIn(want, footer)
        self.assertEqual(self.html.count('id="loudTP"'), 1)
        self.assertEqual(self.html.count('id="loudC"'), 1)
        self.assertIn(" hidden ", footer.split(">", 1)[0] + " ")           # shown only while the stream runs

    def test_the_stream_fills_both_and_hides_both_without_it(self):
        js = read("js/live.js")
        body = js[js.index("function showLoudness"):]
        body = body[:body.index("\n  }\n")]
        for want in ("#loudField", "#loudStatus", "#loudS", "#loudM", "#loudTP", "#loudC"):
            self.assertIn(want, body)
        self.assertRegex(body, r"st\.hidden\s*=\s*!x")

    def test_no_width_rule_touches_the_loudness_readouts(self):
        for css_file in sorted((ROOT / "css").glob("*.css")):
            for block in media_blocks(css_file.read_text(encoding="utf-8")):
                # the phone layout may let the loudness group wrap (1.0.4's status bar); no width rule may
                # size the readouts themselves, or the numbers jump about at a breakpoint
                for sel, body in re.findall(r"([^{}]*loud[^{}]*)\{([^}]*)\}", block):
                    self.assertNotRegex(body, r"(?:^|[;\s])(?:min-|max-)?width\s*:|font-size\s*:",
                                        f"{css_file.name}: a width rule for the loudness readout ({sel.strip()})")
                    self.assertNotRegex(sel, r"#loud|\.num", f"{css_file.name}: a width rule for a loudness number ({sel.strip()})")

    def test_loudness_slots_and_status_order_stay_pinned(self):
        app = read("css/app.css")
        self.assertRegex(app, r"\.status \.status-loud \.num \{[^}]*width: 6ch; min-width: 6ch;")
        self.assertRegex(app, r"\.status \.status-loud #loudC \{[^}]*width: 5ch; min-width: 5ch;")
        self.assertRegex(app, r"\.field\.loud \.num \{[^}]*width: 6ch; min-width: 6ch;")
        self.assertRegex(app, r"#app footer\.status \.status-sel \{[^}]*order: 1; flex: 1 1 0;")
        self.assertRegex(app, r"\.status \.mon-ctls \{[^}]*order: 2; margin-left: auto;")

    def test_the_page_never_scrolls_sideways_the_bar_does(self):
        # Top bar never scrolls horizontally (no overflow-x: auto); secondary controls live in File ▾ and Studio ▾ popovers.
        app = read("css/app.css")
        base = re.search(r"^\.topbar \{([^}]*display: flex[^}]*)\}", app, re.M)
        self.assertIsNotNone(base, "the top bar's base rule is gone")
        self.assertNotIn("overflow-x: auto", base.group(1))
        self.assertIn("overflow: hidden", app.split(".brand {", 1)[1].split("}", 1)[0])
        self.assertIn('id="btnFileMenu"', self.html)
        self.assertIn('id="btnTransportMore"', self.html)
        # below the full width the less used readouts give way first, and the name block may shrink to the mark
        narrow = [b for b in media_blocks(read("css/tour.css")) if ".topbar .cpu" in b and "max-width: 2280px" in b]
        self.assertEqual(len(narrow), 1)
        self.assertIn(".topbar .brand { min-width: 24px;", narrow[0])
        self.assertIn(".topbar .cpu", narrow[0])


class TopBarNarrowAndVersion(unittest.TestCase):
    """At narrow widths (<= 960 px) the bar wraps cleanly without horizontal scrolling; at desktop widths (1024-1440 px) it stays single-row."""

    def test_the_bar_wraps_and_its_grid_row_grows_at_narrow_widths(self):
        blocks = [b for b in media_blocks(read("css/tour.css")) if "max-width: 960px" in b]
        self.assertEqual(len(blocks), 1)
        self.assertIn(".topbar { flex-wrap: wrap;", blocks[0])
        self.assertRegex(blocks[0], r"--top-h: \d+px")
        self.assertGreaterEqual(int(re.search(r"--top-h: (\d+)px", blocks[0]).group(1)), 104)

    def test_the_tour_offer_stays_clear_of_the_assistant_at_640(self):
        css = read("css/tour.css")
        self.assertIn(".tour-offer { right: calc(368px + 8px); }", css)
        self.assertIn(".app.dock-min ~ .tour-offer { right: 8px; }", css)

    def test_the_versions_are_in_the_top_bar(self):
        html = read("index.html")
        bar = html[html.index('<div class="topbar-row1"'):html.index("</header>")]
        self.assertIn('id="verLabel"', bar)
        js = read("js/app.js")
        body = js[js.index("function syncVersion"):js.index("function setConn")]
        self.assertIn("'v' + window.HX_VERSION", body)
        self.assertIn("'engine ' + eng", body)
        self.assertIn("syncVersion();", js[js.index("function setConn"):][:200])

    def test_the_session_name_keeps_its_room_and_the_brand_words_give_way(self):
        app = read("css/app.css")
        name = [l for l in app.splitlines() if l.startswith(".session-name {")][0]
        self.assertIn("flex: 0 0 auto", name)
        self.assertIn("min-width: 6ch", name)
        self.assertRegex(app, r"\.brand-name \{[^}]*flex: 0 1 auto; min-width: 0")


class EngineName(unittest.TestCase):
    def test_no_page_file_reads_the_engines_own_name(self):
        files = list((ROOT / "js").glob("*.js")) + [ROOT / "index.html"]
        for f in files:
            text = f.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"serverInfo\s*(\.\s*name|\[\s*['\"]name)", text), f.name)
            self.assertNotIn("ardour-mcp", text, f.name)

    def test_the_status_bar_says_hypnomix_engine_and_the_version(self):
        js = read("js/app.js")
        self.assertIn("'MCP · ' + HX.engineLabel(HX.mcp.serverInfo)", js)
        m = re.search(r"HX\.engineLabel = (\(info\) => \{.*?\n  \});", js, re.S)
        self.assertIsNotNone(m)
        self.assertIn("'HypnoMix engine'", m.group(1))
        # run it: node when it is on the PATH, else the JavaScript engine macOS ships (osascript -l JavaScript)
        calls = ("JSON.stringify([f({name: 'ardour-mcp-http', version: '0.1.0'}), f({name: 'hypnomix-engine', version: '0.1.0'}),"
                 " f({version: '0.2.0'}), f(null), f({name: 'x'}), f({name: 'x', version: 7})])")
        node, osa = shutil.which("node"), shutil.which("osascript")
        if node:
            argv = [node, "-e", "const f = " + m.group(1) + ";\nconsole.log(" + calls + ");"]
        elif osa:
            argv = [osa, "-l", "JavaScript", "-e", "const f = " + m.group(1) + ";\n" + calls]
        else:
            self.skipTest("no JavaScript engine here (node or osascript): the label was checked statically only")
        out = subprocess.run(argv, capture_output=True, text=True, timeout=30, encoding="utf-8")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), '["HypnoMix engine 0.1.0","HypnoMix engine 0.1.0","HypnoMix engine 0.2.0",'
                                             '"HypnoMix engine","HypnoMix engine","HypnoMix engine"]')


if __name__ == "__main__":
    unittest.main()
