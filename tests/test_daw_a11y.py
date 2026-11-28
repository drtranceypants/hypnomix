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
document.querySelector = function (s) { return document.body.querySelector(s); };
document.addEventListener = function (type, f) { (docL[type] = docL[type] || []).push(f); };
function docKey(k, opts) { var e = Object.assign({ key: k, shiftKey: false, target: document.activeElement, defaultPrevented: false }, opts || {}), imm = false;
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
/* Verify Tab wraps forward from last swatch (#888, index 2) to first (#111111, index 0), and Shift+Tab wraps back to last */
docKey('Tab');
out.afterTabFromLast = document.activeElement.attrs['aria-label'];
docKey('Tab', { shiftKey: true });
out.afterShiftTabFromFirst = document.activeElement.attrs['aria-label'];
/* a dialog over the popover keeps its own keys: Tab and Escape are left alone */
var modal0 = HX.modalOpen; HX.modalOpen = function () { return true; };
var held = document.activeElement, tabUnder = docKey('Tab'), escUnder = docKey('Escape');
out.underDialog = { prevented: !!(tabUnder.defaultPrevented || escUnder.defaultPrevented), focusKept: document.activeElement === held, open: swatches().length };
HX.modalOpen = modal0; cardEscapes = 0;
/* Verify every dynamically built button in the mixer strip + colour popover has an accessible name */
function btnName(b) { return (b.attrs && (b.attrs['aria-label'] || b.attrs.title)) || (b.textContent || '').trim(); }
out.unnamedMixerBtns = viewMixer.querySelectorAll('button').concat(swatches()).filter(function (b) { return !btnName(b); }).length;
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
        # Tab wraps inside the popover instead of escaping behind it
        self.assertEqual(out["afterTabFromLast"], "Colour #111111")
        self.assertEqual(out["afterShiftTabFromFirst"], "Colour #888")
        # with a dialog open over it, the popover takes neither Tab nor Escape (the dialog's own trap does)
        self.assertEqual(out["underDialog"], {"prevented": False, "focusKept": True, "open": 3})
        # Every dynamically created button in the rendered mixer strip and popover has an accessible name
        self.assertEqual(out["unnamedMixerBtns"], 0)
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


DIALOG_PRELUDE = r"""
matches = function (n, sel) { return sel.split(',').some(function (s) { var m = s.trim().match(/^([a-z]*)((?:\.[\w-]+)*)$/i); if (!m) return false;
  return (!m[1] || n.tag === m[1]) && m[2].split('.').slice(1).every(function (c) { return n.cls.indexOf(c) >= 0; }); }); };
var setAttr0 = El.prototype.setAttribute;
El.prototype.setAttribute = function (k, v) { if (k === 'class') String(v).split(/\s+/).forEach(function (c) { if (c) this.classList.add(c); }, this); else setAttr0.call(this, k, v); };
El.prototype.remove = function () { if (this.parent) { var k = this.parent.kids, i = k.indexOf(this); if (i >= 0) k.splice(i, 1); this.parent = null; } };
El.prototype.closest = function (sel) { for (var n = this; n; n = n.parent) if (matches(n, sel)) return n; return null; };
Object.defineProperty(El.prototype, 'tabIndex', { get: function () { return 0; } });
document.querySelector = function (s) { return document.body.querySelector(s); };
document.addEventListener = function (type, f) { (docL[type] = docL[type] || []).push(f); };
document.removeEventListener = function (type, f) { var a = docL[type] || [], i = a.indexOf(f); if (i >= 0) a.splice(i, 1); };
function docKey(k, opts) { var e = Object.assign({ key: k, shiftKey: false, metaKey: false, ctrlKey: false, target: document.activeElement, defaultPrevented: false }, opts || {});
  e.preventDefault = function () { e.defaultPrevented = true; }; e.stopPropagation = function () {};
  (docL.keydown || []).slice().forEach(function (f) { f(e); }); return e; }
"""

DIALOG_BODY = r"""
function txt(n) { return (n && (n.textContent || n.text || n.nodeValue)) || ((n && n.kids) || []).map(function (k) { return typeof k === 'string' ? k : txt(k); }).join(''); }
var trigger = new El('button'); document.body.append(trigger); trigger.focus();
var resolved = null;
HX.dialog({
  title: 'Delete track?',
  body: 'This cannot be undone.',
  buttons: [{ label: 'Cancel', value: 'cancel', focus: true }, { label: 'Delete', value: 'delete' }],
  cancel: 'cancel',
}).then(function (v) { resolved = v; });
var out = {
  initialFocus: txt(document.activeElement),
  modalOpen: HX.modalOpen(),
};
docKey('Tab');
out.afterTab1 = txt(document.activeElement);
docKey('Tab');
out.afterTab2Wrap = txt(document.activeElement);
docKey('Tab', { shiftKey: true });
out.afterShiftTabWrap = txt(document.activeElement);
docKey('Escape');
out.afterEscModalOpen = HX.modalOpen();
out.returnedFocus = document.activeElement === trigger;
Promise.resolve().then(function () { out.resolved = resolved; print(JSON.stringify(out)); });
"""


class DialogFocusTrapByKeyboard(unittest.TestCase):
    def test_hx_dialog_traps_tab_and_restores_focus_on_escape(self):
        cmd = _jscheck.need_runner(self)
        src = FAKE_DOM + DIALOG_PRELUDE + (DAW / "js" / "util.js").read_text(encoding="utf-8") + DIALOG_BODY
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "d.js"
            f.write_text(src, encoding="utf-8")
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=60, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out["initialFocus"], "Cancel")
        self.assertTrue(out["modalOpen"])
        self.assertEqual(out["afterTab1"], "Delete")
        self.assertEqual(out["afterTab2Wrap"], "Cancel")
        self.assertEqual(out["afterShiftTabWrap"], "Delete")
        self.assertFalse(out["afterEscModalOpen"])
        self.assertTrue(out["returnedFocus"])
        self.assertEqual(out["resolved"], "cancel")


if __name__ == "__main__":
    unittest.main()
