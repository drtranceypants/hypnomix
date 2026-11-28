"""Keyboard accessibility checks for HypnoMix Studio:
- Every <button> in index.html has an accessible name (aria-label, title, or text).
- Top bar focus order follows visual order (viewTabs -> transport -> top-right) with no positive tabindex.
- Every dialog / popover (including the Mixer colour popover) closes on Escape and labels its swatches.
"""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import _jscheck
from tests.test_daw_keys import FAKE_DOM

ROOT = Path(__file__).resolve().parent.parent
DAW = ROOT / "hypnomix" / "app" / "daw"


class TestDawA11y(unittest.TestCase):
    def setUp(self):
        self.html = (DAW / "index.html").read_text(encoding="utf-8")

    def test_every_index_button_has_accessible_name(self):
        btns = re.findall(r"<button\b([^>]*)>(.*?)</button>", self.html, re.S)
        self.assertGreater(len(btns), 0)
        unnamed = []
        for attrs, inner in btns:
            text = re.sub(r"<[^>]+>", "", inner).strip()
            if "aria-label=" not in attrs and "title=" not in attrs and not text:
                unnamed.append(attrs.strip())
        self.assertEqual(unnamed, [], f"buttons without accessible name: {unnamed}")

    def test_topbar_focus_order_and_no_positive_tabindex(self):
        self.assertIsNone(re.search(r'tabindex="[1-9]', self.html), "positive tabindex breaks natural Tab order")
        i_views = self.html.index('id="viewTabs"')
        i_trans = self.html.index('id="transport"')
        i_right = self.html.index('class="top-right"')
        self.assertLess(i_views, i_trans)
        self.assertLess(i_trans, i_right)

    def test_escape_handlers_present_for_help_and_mixer_popover(self):
        app_js = (DAW / "js" / "app.js").read_text(encoding="utf-8")
        mixer_js = (DAW / "js" / "mixer.js").read_text(encoding="utf-8")
        self.assertIn("e.key === 'Escape'", app_js)
        self.assertIn("e.key === 'Escape'", mixer_js)
        self.assertIn("'aria-label': 'Colour ' + c", mixer_js)
        self.assertIn('first.focus()', mixer_js)
        self.assertIn('a.focus()', mixer_js)


# The Mixer's colour popover RUN in the fake DOM of test_daw_keys: mixer.js is loaded, then a document keydown listener
# that stands in for app.js's (app.js is loaded after mixer.js and its Escape cancels the newest pending Assistant card).
MIXER_PRELUDE = r"""
var innerWidth = 1400;
matches = function (n, sel) { return sel.split(',').some(function (s) { var m = s.trim().match(/^([a-z]*)((?:\.[\w-]+)*)$/i); if (!m) return false;
  return (!m[1] || n.tag === m[1]) && m[2].split('.').slice(1).every(function (c) { return n.cls.indexOf(c) >= 0; }); }); };
var setAttr0 = El.prototype.setAttribute;
El.prototype.setAttribute = function (k, v) { if (k === 'class') String(v).split(/\s+/).forEach(function (c) { if (c) this.classList.add(c); }, this); else setAttr0.call(this, k, v); };
El.prototype.remove = function () { if (this.parent) { var k = this.parent.kids, i = k.indexOf(this); if (i >= 0) k.splice(i, 1); this.parent = null; } };
Object.defineProperty(El.prototype, 'isConnected', { get: function () { for (var n = this; n; n = n.parent) if (n === document.body) return true; return false; } });
El.prototype.getBoundingClientRect = function () { return { left: 10, top: 10, right: 30, bottom: 30, width: 20, height: 20 }; };
document.addEventListener = function (type, f) { (docL[type] = docL[type] || []).push(f); };
function docKey(k) { var e = { key: k, target: document.activeElement, defaultPrevented: false }, imm = false;
  e.preventDefault = function () { e.defaultPrevented = true; }; e.stopPropagation = function () {}; e.stopImmediatePropagation = function () { imm = true; };
  (docL.keydown || []).slice().some(function (f) { f(e); return imm; }); return e; }
var viewMixer = new El('div'); document.body.append(viewMixer);
function trk(id, name) { return { id: id, name: name, color: '#888', kind: 'audio', clips: [], devices: [], sends: [], faderDb: 0, pan: 0, meter: { pk: -100 } }; }
HX.S = { ui: { view: 'mixer' }, session: { tracks: [trk('a', 'Drums')], returns: [], master: trk('m', 'Master') } };
HX.S.session.master.isMaster = true;
HX.$ = function (s) { return s === '#viewMixer' ? viewMixer : null; };
HX.groups = null; HX.preview = null; HX.liveEngine = { PALETTE: ['#111111', '#222222', '#888'] };
var edits = [];
HX.edit = function (op, v) { edits.push(op.param + '=' + v); };
['unwatchVisible', 'selectPress', 'select', 'deleteTrack', 'posToDb'].forEach(function (k) { HX[k] = function () { return 0; }; });
HX.isTrackSelected = function () { return false; }; HX.track = function () { return null; }; HX.allTracks = function () { return []; };
"""

MIXER_BODY = r"""
var cardEscapes = 0;                      /* app.js's listener, registered after mixer.js's */
document.addEventListener('keydown', function (e) { if (e.key === 'Escape') cardEscapes++; });
HX.mountMixer();
function swatches() { var p = document.body.querySelector('.hx-swatches'); return p ? p.querySelectorAll('button') : []; }
var chip = viewMixer.querySelector('.chip');
chip.focus(); chip.click();
var out = { n: swatches().length, focusLabel: document.activeElement.attrs['aria-label'], focusOn: document.activeElement.cls.indexOf('on') >= 0 };
var esc = docKey('Escape');
out.afterEsc = { open: swatches().length, backOnChip: document.activeElement === chip, cardEscapes: cardEscapes, prevented: !!esc.defaultPrevented };
docKey('Escape');
out.closedEscReachesApp = cardEscapes;
chip.click(); HX.emit('view', 'arrange'); out.closedByView = swatches().length === 0;
chip.click(); swatches()[0].click(); out.edits = edits; out.closedByPick = swatches().length === 0;
print(JSON.stringify(out));
"""


class MixerColourPopoverByKeyboard(unittest.TestCase):
    def run_mixer(self):
        cmd = _jscheck.need_runner(self)
        src = FAKE_DOM + MIXER_PRELUDE + (DAW / "js" / "mixer.js").read_text(encoding="utf-8") + MIXER_BODY
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.js"
            f.write_text(src, encoding="utf-8")
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=60, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_enter_focuses_the_current_swatch_and_escape_closes_only_the_popover(self):
        out = self.run_mixer()
        self.assertEqual(out["n"], 3)
        self.assertEqual(out["focusLabel"], "Colour #888")        # the track's own colour takes the focus
        self.assertTrue(out["focusOn"])
        # Escape closes the popover, puts the focus back on the chip, and is not also an Escape for the rest of the
        # page (app.js would cancel the newest pending Assistant card with it)
        self.assertEqual(out["afterEsc"], {"open": 0, "backOnChip": True, "cardEscapes": 0, "prevented": True})
        self.assertEqual(out["closedEscReachesApp"], 1)            # with the popover closed, Escape is the page's again
        self.assertTrue(out["closedByView"])
        self.assertEqual(out["edits"], ["color=#111111"])
        self.assertTrue(out["closedByPick"])

    def test_the_stand_in_matches_the_page(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index('src="js/mixer.js"'), html.index('src="js/app.js"'))
        app_js = (DAW / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn("e.key === 'Escape' && !e.repeat && HX.cardKey(e.key)", app_js)


if __name__ == "__main__":
    unittest.main()
