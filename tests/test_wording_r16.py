"""Wording sweep (r16 fix-wording): singular device, group subtitle, tooltips on T and A, HX.info titles, tool notes, Deep scan, qc fields,
readable preference names, no engine version in the honesty line, no (beta) after HypnoMix Studio. The pages cannot run here: held to the source."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "hypnomix" / "app"
JS = APP / "daw" / "js"


def read(p):
    return Path(p).read_text(encoding="utf-8")


class StudioPage(unittest.TestCase):
    def test_one_device_is_not_devices(self):
        a = read(JS / "arrange.js")
        self.assertEqual(a.count("t.devices.length === 1 ? ' device' : ' devices'"), 2)
        self.assertNotIn("+ ' devices';", a)

    def test_group_subtitle_and_device_header(self):
        g = read(JS / "groups.js")
        self.assertIn("small.textContent = 'Group · ' + n + ' track' + (n === 1 ? '' : 's');", g)
        self.assertNotIn("· the group fader'", g)
        d = read(JS / "devices.js")
        self.assertIn("' · Devices (left → right)'", d)
        self.assertNotIn("the engine\\'s plug-ins' : ''", d)

    def test_t_and_a_buttons_are_named(self):
        self.assertIn("title: 'Takes', 'aria-label': 'Takes'", read(JS / "takes.js"))
        self.assertIn("title: 'Automation lanes', 'aria-label': 'Automation lanes'", read(JS / "automation.js"))

    def test_hover_text_is_also_a_tooltip(self):
        app = read(JS / "app.js")          # the hover tooltip shows data-info text (and title text) for every control
        self.assertIn("closest('[data-info],[title],[data-hx-tip]')", app)
        self.assertIn("showTip(el, txt)", app)

    def test_review_scan_names_the_deep_scan(self):
        self.assertIn("a deep scan, as in Songs", read(JS / "review.js"))


class MainApp(unittest.TestCase):
    UI = read(APP / "ui.py")

    def test_read_only_tools_do_not_claim_to_write_a_set(self):
        self.assertIn("READONLY_TOOLS.has(c.name) ? '' : '<p class=\"note\">Tools that write a set always write a NEW one.", self.UI)
        m = re.search(r"READONLY_TOOLS = new Set\(\[([^\]]*)\]", self.UI)
        names = set(re.findall(r"'([^']+)'", m.group(1)))
        for n in ("measure", "qc", "translate", "report", "project"):
            self.assertIn(n, names)
        for n in ("smooth", "fix", "timing"):
            self.assertNotIn(n, names)

    def test_one_term_for_rendering_every_track(self):
        self.assertIn("Also render every track to check frequency clashes and mic phase (slower)", self.UI)

    def test_qc_has_labelled_fields_and_advanced_options(self):
        self.assertIn('id="qc-target"', self.UI)
        self.assertIn('id="qc-for"', self.UI)
        self.assertIn("'Advanced options'", self.UI)
        self.assertIn("' --target ' + tg.trim()", self.UI)

    def test_preferences_show_names_not_ids(self):
        self.assertIn("ardour: 'HypnoDAW'", self.UI)
        self.assertIn("reaper: 'REAPER'", self.UI)
        self.assertIn("live: 'Ableton Live'", self.UI)
        self.assertIn("esc(plainText(q.ask))", self.UI)
        self.assertIn("with review.teach", self.UI)          # the id only appears in the text that is replaced
        self.assertNotIn("(they see it in `hypnomix prefs`)'", self.UI.replace("replace(' (they see it in `hypnomix prefs`)'", ""))

    def test_setup_does_not_say_the_visible_tab_will_appear(self):
        self.assertNotIn("The Studio tab appears once it is added", read(APP / "setup.js"))


class Terms(unittest.TestCase):
    def test_no_engine_version_in_the_honesty_line_and_no_beta(self):
        self.assertNotIn("first engine (0.1.0)", read(APP / "teacher.py"))
        for p in list((APP / "wiki" / "articles").glob("*.html")) + [ROOT / "README.md"] + list((APP / "lessons").glob("*.py")):
            t = read(p)
            self.assertNotIn("first engine (0.1.0)", t, p.name)
            self.assertNotIn("HypnoMix Studio (beta)", t, p.name)
            self.assertNotIn("HypnoMix Studio</b> (beta)", t, p.name)
            self.assertNotIn("HypnoDAW (beta)", t, p.name)
            self.assertNotIn("HypnoDAW</b> (beta)", t, p.name)
        for p in (APP / "wiki" / "articles").glob("*.html"):
            title = re.search(r"^title:.*$", read(p), re.M)
            self.assertFalse(title and "(beta)" in title.group(0), p.name)

    def test_not_the_hypnomix_studio_before_a_stop(self):
        for p in (APP / "teacher.js", APP / "ui.py", JS / "tours.js", APP / "wiki" / "articles" / "18-daw-tour.html"):
            self.assertNotRegex(read(p), r"the HypnoMix Studio(?=[<'\"`,.:;)\n])", p.name)
            self.assertNotRegex(read(p), r"the HypnoDAW(?=[<'\"`,.:;)\n])", p.name)

    def test_setup_says_hypnodaw_except_where_other_tests_hold_the_old_name(self):
        """Setup's own sentences say HypnoDAW. The old name is left only in the labels other test files hold word for word
        (the step's heading, the Add / Update button and the sentence that points at it, the pointer to the wiki article of
        that title): this count may only go down."""
        js = read(APP / "setup.js")
        for said in ("hypnomix: 'HypnoDAW'}", "Remove HypnoDAW</button>", "HypnoDAW is included and ready to open.",
                     "HypnoDAW is built into this app", "<b>HypnoDAW</b>${U.engine.beta", "HypnoDAW is its own download",
                     "Lost connection while checking HypnoDAW status.", "Courses exist for Live, REAPER and HypnoDAW."):
            self.assertIn(said, js)
        self.assertLessEqual(js.count("HypnoMix Studio"), 7)
        self.assertNotIn("Remove HypnoMix Studio", js)
        py = read(APP / "setup.py")
        from hypnomix.app import agent_files
        said = " ".join(agent_files.wanted()["CLAUDE.md"].decode("utf-8").replace("*", "").split())
        self.assertIn("REAPER and HypnoDAW. Read AGENTS.md first", said)        # the agent folder's CLAUDE.md
        self.assertLessEqual(py.count("HypnoMix Studio"), 2)                     # the DAW card's title, and the button's name in the docstring


if __name__ == "__main__":
    unittest.main()
