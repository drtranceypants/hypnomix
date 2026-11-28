"""The shortcuts list (the ? button, Shift+?): the focus moves into it, Tab stays inside it, Esc and ? close it from
whatever has the focus, and the focus goes back to what opened it. The list's own code (showHelp and hideHelp in
shortcuts.js) is RUN on the stand-in page of test_daw_keys; the rest is held to the source."""
import re
import unittest
from pathlib import Path

from tests.test_daw_keys import FAKE_DOM, run_js

JS = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw" / "js"


def snippet():
    return (JS / "shortcuts.js").read_text(encoding="utf-8")


SETUP = r"""
var overlay = new El('div'); overlay.id = 'helpOverlay'; overlay.hidden = true; document.body.append(overlay);
overlay.replaceChildren = function () { this.innerHTML = ''; for (var i = 0; i < arguments.length; i++) this.append(arguments[i]); };
var opener = new El('button'); opener.id = 'btnHelp'; opener.tabIndex = 0; document.body.append(opener);
var outside = new El('button'); outside.tabIndex = 0; document.body.append(outside);
HX.$ = function (s) { return s === '#helpOverlay' ? overlay : null; };
var h = HX.h, KEYS = [['Transport'], ['Play', 'Space']];
HX.on('help', function (o) { var d = o.querySelector('.help'); var b1 = h('button'), b2 = h('button'); b1.tabIndex = 0; b2.tabIndex = 0; d.append(b1, b2); window.tour = b2; window.first = b1; });
function typing() { return false; }
function key(k, extra) { var e = Object.assign({ key: k, preventDefault: function () {}, stopPropagation: function () {} }, extra || {}); overlay.onkeydown(e); return e; }
"""


class ShortcutsOverlay(unittest.TestCase):
    def run_it(self, body):
        return run_js(self, SETUP + snippet() + body, [])

    def test_focus_moves_in_and_tab_stays_in(self):
        r = self.run_it(r"""
opener.focus(); HX.showHelp();
var dlg = overlay.querySelector('.help'), out = {};
out.inside = overlay.contains(document.activeElement);
out.modal = dlg.getAttribute('aria-modal');
var seen = [];
for (var i = 0; i < 30; i++) { key('Tab'); seen.push(overlay.contains(document.activeElement)); }
out.always = seen.every(Boolean);
key('Tab', { shiftKey: true }); out.back = overlay.contains(document.activeElement);
print(JSON.stringify(out));
""")
        self.assertTrue(r["inside"])
        self.assertEqual(r["modal"], "true")
        self.assertTrue(r["always"])
        self.assertTrue(r["back"])

    def test_escape_and_question_mark_close_it_and_give_the_focus_back(self):
        r = self.run_it(r"""
var out = {};
opener.focus(); HX.showHelp(); key('Escape');
out.esc = [overlay.hidden, document.activeElement === opener];
outside.focus(); HX.showHelp(); window.tour.focus(); key('?');
out.q = [overlay.hidden, document.activeElement === outside];
HX.showHelp(); HX.hideHelp(); out.backdrop = [overlay.hidden, document.activeElement === outside];
print(JSON.stringify(out));
""")
        self.assertEqual(r["esc"], [True, True])
        self.assertEqual(r["q"], [True, True])
        self.assertEqual(r["backdrop"], [True, True])

    def test_every_close_path_uses_hide_help_and_the_tour_button_is_in_the_list(self):
        app = (JS / "app.js").read_text(encoding="utf-8")
        self.assertNotRegex(app, r"helpOverlay'\)\.hidden = true")
        self.assertNotIn("if (!o.hidden) o.hidden = true;", app)
        self.assertIn("o.onclick = (e) => { if (e.target === o) HX.hideHelp(); };", (JS / "shortcuts.js").read_text(encoding="utf-8"))
        self.assertIn("document.addEventListener('mousedown', () => { byMouse = true; }, true);", app)
        self.assertIn("HX.hideHelp(); openList();", (JS / "tour.js").read_text(encoding="utf-8"))
        css = (JS.parent / "css" / "app.css").read_text(encoding="utf-8")
        help_rule = [l for l in css.splitlines() if l.startswith(".help {")][0]
        self.assertIn("max-height: 86vh", help_rule)                  # a tall list scrolls inside the dialog, and Tab brings the tour button into view
        self.assertIn("overflow", help_rule)


if __name__ == "__main__":
    unittest.main()
