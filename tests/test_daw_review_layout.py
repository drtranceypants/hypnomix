"""The Studio Review view: its buttons are in view (the bottom panel gives its row back and the actions sit under the
title), the Devices / Clip panel can be folded away, Play here and B say why they do nothing, J and K are the
findings' keys even with no findings, and the keys of the two Review pages (Studio: Y N C, app: A S C) both work.
Held to the source and the CSS: the layout itself was not measured in a browser."""
import re
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "hypnomix" / "app"
DAW = APP / "daw"


def read(p):
    return (APP / p).read_text(encoding="utf-8")


class ReviewLayout(unittest.TestCase):
    def test_review_gives_the_bottom_row_back(self):
        css = read("daw/css/app.css")
        self.assertIn('.app[data-view="review"] { --bottom-h: 0px; }', css)
        self.assertIn('.app[data-view="review"] .devices { display: none; }', css)

    def test_the_actions_come_before_the_evidence_and_the_fix_box(self):
        js = read("daw/js/review.js")
        body = js[js.index("const t = trackOf(f);"):js.index("function abBox")]
        self.assertLess(body.index("h('div.rv-actions.rv-main'"), body.index("const cv = h('canvas')"))
        self.assertLess(body.index("h('div.rv-actions.rv-main'"), body.index("det.append(abBox(f))"))

    def test_the_bottom_panel_folds_with_a_button_and_a_key(self):
        css = read("daw/css/app.css")
        self.assertIn(".app.bottom-min { --bottom-h: 0px; }", css)
        self.assertIn(".app.bottom-min .devices { display: none; }", css)
        self.assertIn('id="btnShowBottom"', read("daw/index.html"))
        self.assertIn("HX.toggleBottom = ", read("daw/js/assistant.js"))
        app = read("daw/js/app.js")
        self.assertIn("e.code === 'KeyP') { e.preventDefault(); return HX.toggleBottom(); }", app)
        self.assertIn("label: 'Hide / show the Devices / Clip panel', keys: '⌘⌥P'", read("daw/js/shortcuts.js"))
        self.assertIn("HX.prefs.get('bottomMin', false) === true", app)


class ReviewKeysAndWords(unittest.TestCase):
    def test_play_here_and_b_say_why_they_do_nothing(self):
        js = read("daw/js/review.js")
        self.assertIn("'Whole-song finding: no single spot to play'", js)
        self.assertIn("HX.toast('Whole-song finding: nothing to play here')", js)
        self.assertIn("HX.toast('No A/B for this finding' + (f.handling === 'written' ? ': build and open the A/B session first' : ''))", js)

    def test_the_hint_bar_lists_only_what_applies(self):
        js = read("daw/js/review.js")
        self.assertIn("(hasAB(f) ? ' · B A/B' : '') + (f.at_s != null ? ' · P play here' : '')", js)

    def test_j_and_k_are_swallowed_with_no_findings_in_both_listeners(self):
        js = read("daw/js/review.js")
        self.assertIn("if (!list().length) { if (k === 'j' || k === 'k') { e.preventDefault(); e.stopImmediatePropagation(); } return; }", js)
        self.assertIn("if (!S.findings.length) { if (k === 'j' || k === 'k') { e.preventDefault(); e.stopImmediatePropagation(); } return; }", js)

    def test_both_review_pages_accept_both_key_sets(self):
        js = read("daw/js/review.js")
        self.assertEqual(len(re.findall(r"a: \(\) => decide\('approve(d)?'\), s: \(\) => decide\('skip(ped)?'\)", js)), 2)   # Studio: Y N and A S
        self.assertIn("(or A S C)", read("daw/js/shortcuts.js"))
        page = read("review.js")
        self.assertIn("else if (k === 'a' || k === 'y')", page)
        self.assertIn("else if (k === 's' || k === 'n')", page)
        self.assertIn("k('a', 'approve (or y)') + k('s', 'skip (or n)')", page)

    def test_show_files_says_what_it_did(self):
        ui = read("ui.py")
        self.assertIn("showMsg(r.shown ? 'Showing it in your file manager: ' + ds.reveal", ui)


if __name__ == "__main__":
    unittest.main()
