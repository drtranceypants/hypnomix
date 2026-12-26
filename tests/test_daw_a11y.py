"""Keyboard accessibility checks for HypnoDAW:
- Every <button> in index.html has an accessible name (aria-label, title, or text) via HTMLParser.
- Top bar focus order follows visual order (viewTabs -> transport -> top-right) with no positive tabindex.
- .connect-pop input has a visible :focus / :focus-visible style.
- Every dialog / popover (Mixer colour popover, HX.dialog, #helpOverlay, .connect-pop) traps Tab/Shift+Tab,
  closes on Escape, restores focus to its trigger, and blocks page shortcuts via HX.modalOpen().

RealBrowserKeyboardAndWcag drives the real app (the demo song on the app server of
tests/test_browser_chaos_and_perf_v170.py) in every engine asked for (HX_UI_ENGINES, e.g. "chromium,webkit") with a real
keyboard, against WCAG 2.2 AA:

- 4.1.2 Name, Role, Value: every control a person can see has an accessible name, in all 7 views x Simple and Advanced
  x Dark, Light, Paper and Session-Classic x 1024x768, 1280x800, 1440x900 and 1920x1080 (224 states an engine).
- 2.1.1 Keyboard, 2.1.2 No Keyboard Trap, 2.4.3 Focus Order: Tab goes once round every region of the page and comes
  back to where it started, no press is swallowed, and Shift+Tab goes back.
- 2.4.7 Focus Visible, 2.4.11 Focus Not Obscured, 1.4.11 Non-text Contrast: every stop shows that it has the focus, is
  not invisible or under something else, and (sampled in each of the four themes) its focus ring stands out.
- Enter opens every top-bar menu, dialog and popover from the keyboard, Escape closes it and the focus goes back to
  the button that opened it, in Simple and Advanced.
- 1.4.3 Contrast (Minimum): the text of the four themes, measured from the computed colors.
- 2.5.8 Target Size (Minimum): small controls that sit closer than 24 px to another control.

What these checks found in hypnomix/ and this file may not fix (this lane edits tests only) is listed in KNOWN_WAVE6
with the measured values: a pinned check passes while its defect is open and prints it; anything not pinned fails.
"""
from html.parser import HTMLParser
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import _jscheck
from tests import test_browser_chaos_and_perf_v170 as _chaos   # the module, so its test classes are not collected twice
from tests.test_daw_keys import FAKE_DOM
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
DAW = ROOT / "hypnomix" / "app" / "daw"


class _IndexDomParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.buttons = []
        self.topbar_focusables = []  # list of (region, tag, id, label)
        self.positive_tabindex = []
        self._cur_btn = None

    def _region(self):
        for tag, attrs in reversed(self.stack):
            if attrs.get("id") == "topbarLeft":
                return "topbar-left"
            if attrs.get("id") == "viewTabs":
                return "viewTabs"
            if attrs.get("id") == "topbarRight":
                return "topbar-right"
            if attrs.get("id") == "transport":
                return "transport"
            if attrs.get("id") == "topbarRow1":
                return "topbar-right"
        return None

    def handle_starttag(self, tag, attrs_list):
        attrs = dict(attrs_list)
        self.stack.append((tag, attrs))
        ti = attrs.get("tabindex")
        if ti is not None and re.match(r"^[1-9]\d*$", ti.strip()):
            self.positive_tabindex.append((tag, attrs.get("id"), ti))
        if tag == "button":
            self._cur_btn = {"attrs": attrs, "text": []}
        if tag in ("button", "a", "input", "select", "textarea") or (ti is not None and ti.strip() == "0"):
            reg = self._region()
            if reg:
                self.topbar_focusables.append((reg, tag, attrs.get("id", "")))

    def handle_data(self, data):
        if self._cur_btn is not None:
            self._cur_btn["text"].append(data)

    def handle_endtag(self, tag):
        if tag == "button" and self._cur_btn is not None:
            attrs = self._cur_btn["attrs"]
            text = "".join(self._cur_btn["text"]).strip()
            self.buttons.append((attrs, text))
            self._cur_btn = None
        if self.stack and self.stack[-1][0] == tag:
            self.stack.pop()


class TestDawA11y(unittest.TestCase):
    def setUp(self):
        self.html = (DAW / "index.html").read_text(encoding="utf-8")
        self.dom = _IndexDomParser()
        self.dom.feed(self.html)

    def test_every_index_button_has_accessible_name(self):
        self.assertGreater(len(self.dom.buttons), 0)
        unnamed = []
        for attrs, text in self.dom.buttons:
            if not attrs.get("aria-label") and not attrs.get("title") and not text:
                unnamed.append(attrs)
        self.assertEqual(unnamed, [], f"buttons without accessible name: {unnamed}")

    def test_topbar_focus_order_and_no_positive_tabindex(self):
        self.assertEqual(self.dom.positive_tabindex, [], "positive tabindex breaks natural Tab order")
        regions = [r for r, _, _ in self.dom.topbar_focusables]
        self.assertIn("viewTabs", regions)
        self.assertIn("topbar-right", regions)
        self.assertIn("transport", regions)
        # 2-row top bar visual order: row 1 left tools -> centered viewTabs -> row 1 right utilities -> row 2 transport
        order = {"topbar-left": 0, "viewTabs": 1, "topbar-right": 2, "transport": 3}
        indices = [order[r] for r in regions]
        self.assertEqual(indices, sorted(indices), f"top-bar Tab order out of visual order: {self.dom.topbar_focusables}")

    def test_connect_pop_input_has_focus_style(self):
        css = (DAW / "css" / "app.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.connect-pop\s+input:focus")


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
document.querySelector = function (s) {
  if (typeof byId !== 'undefined' && byId[s]) return byId[s];
  var found = document.body.querySelector(s);
  if (found) return found;
  if (typeof mkId === 'function' && /^#[\w-]+$/.test(s)) return mkId(/^#btn|Btn$/.test(s) ? 'button' : 'div', s.slice(1), appEl);
  return null;
};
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
HX.modalOpen = function () { return !!document.querySelector('.hx-confirm, .connect-pop, .hx-swatches, #helpOverlay:not([hidden])'); };
var edits = [];
HX.edit = function (op, v) { edits.push(op.param + '=' + v); };
['unwatchVisible', 'selectPress', 'select', 'deleteTrack', 'posToDb', 'markHeld'].forEach(function (k) { HX[k] = function () { return 0; }; });
HX.isTrackSelected = function () { return false; }; HX.track = function () { return null; }; HX.allTracks = function () { return []; };
"""

MIXER_BODY = r"""
var cardEscapes = 0;                      /* app.js's listener, registered after mixer.js's */
document.addEventListener('keydown', function (e) { if (e.key === 'Escape') cardEscapes++; });
HX.mountMixer();
function swatches() { var p = document.body.querySelector('.hx-swatches'); return p ? p.querySelectorAll('button') : []; }
var chip = viewMixer.querySelector('.chip');
chip.focus(); chip.click();
function btnName(b) {
  if (b && b.attrs && (b.attrs['aria-label'] || b.attrs.title)) return b.attrs['aria-label'] || b.attrs.title;
  return ((b && (b.textContent || b.text || b.nodeValue)) || ((b && b.kids) || []).map(function (k) { return typeof k === 'string' ? k : (k && (k.textContent || k.text || k.nodeValue)) || ''; }).join('')).trim();
}
var out = { n: swatches().length, focusLabel: document.activeElement.attrs['aria-label'], focusOn: document.activeElement.cls.indexOf('on') >= 0 };
/* Verify Tab moves from #888 (index 2) to Assign Track Color to Clips (index 3), wraps forward to #111111 (index 0), and Shift+Tab wraps back to index 3 */
docKey('Tab');
out.afterTabToAction = btnName(document.activeElement);
docKey('Tab');
out.afterTabFromLast = btnName(document.activeElement);
docKey('Tab', { shiftKey: true });
out.afterShiftTabFromFirst = btnName(document.activeElement);
/* a dialog over the popover keeps its own keys: Tab and Escape are left alone */
var dlg = new El('div'); dlg.classList.add('hx-confirm'); document.body.append(dlg);
var held = document.activeElement, tabUnder = docKey('Tab'), escUnder = docKey('Escape');
out.underDialog = { prevented: !!(tabUnder.defaultPrevented || escUnder.defaultPrevented), focusKept: document.activeElement === held, open: swatches().length };
dlg.remove(); cardEscapes = 0;
/* Verify every dynamically built button in the mixer strip + colour popover has an accessible name */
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
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_enter_focuses_the_current_swatch_and_escape_closes_only_the_popover(self):
        out = self.run_mixer()
        self.assertEqual(out["n"], 4)
        self.assertEqual(out["focusLabel"], "Colour #888")        # the track's own colour takes the focus
        self.assertTrue(out["focusOn"])
        # Tab moves to the action button, then wraps inside the popover instead of escaping behind it
        self.assertEqual(out["afterTabToAction"], "Assign Track Color to Clips")
        self.assertEqual(out["afterTabFromLast"], "Colour #111111")
        self.assertEqual(out["afterShiftTabFromFirst"], "Assign Track Color to Clips")
        # with a dialog open over it, the popover takes neither Tab nor Escape (the dialog's own trap does)
        self.assertEqual(out["underDialog"], {"prevented": False, "focusKept": True, "open": 4})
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
document.querySelector = function (s) {
  if (typeof byId !== 'undefined' && byId[s]) return byId[s];
  var found = document.body.querySelector(s);
  if (found) return found;
  if (typeof mkId === 'function' && /^#[\w-]+$/.test(s)) return mkId(/^#btn|Btn$/.test(s) ? 'button' : 'div', s.slice(1), appEl);
  return null;
};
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
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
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


DIALOG_ENTER_BODY = r"""
function run(buttons, type, composing) {
  var trigger = new El('button'); document.body.append(trigger); trigger.focus();
  var got = 'pending';
  var inp = new El('input'); if (type) inp.type = type;
  HX.dialog({ title: 'Name', body: [inp], buttons: buttons, cancel: 'cancel' }).then(function (v) { got = v; });
  inp.focus();
  var e = docKey('Enter', { isComposing: !!composing });
  return { prevented: e.defaultPrevented, open: HX.modalOpen(), get: function () { return got; } };
}
var a = run([{ label: 'Cancel', value: false, focus: true }, { label: 'Group', value: true, kind: 'danger' }], 'text');
var b = run([{ label: 'Cancel', value: 'cancel', focus: true }, { label: 'Rename', value: 'go', kind: 'primary' }], '');
var c = run([{ label: 'Cancel', value: 'cancel', focus: true }, { label: 'Delete', value: 'del', kind: 'danger' }], 'text');
var d = run([{ label: 'Cancel', value: false, focus: true }, { label: 'OK', value: true }], 'text', true);
var e = run([{ label: 'Cancel', value: false, focus: true }, { label: 'OK', value: true }], 'checkbox');
Promise.resolve().then(function () { print(JSON.stringify({
  a: [a.get(), a.prevented, a.open], b: b.get(), c: [c.get(), c.open], d: d.get(), e: e.get() })); });
"""


class DialogEnterSubmitsTextBox(unittest.TestCase):
    def test_enter_in_a_text_box_presses_ok_never_a_guess(self):
        cmd = _jscheck.need_runner(self)
        src = FAKE_DOM + DIALOG_PRELUDE + (DAW / "js" / "util.js").read_text(encoding="utf-8") + DIALOG_ENTER_BODY
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "d.js"
            f.write_text(src, encoding="utf-8")
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out["a"], [True, True, False])     # value true wins (HX.confirm's OK) and the dialog closes
        self.assertEqual(out["b"], "go")                    # no value true: the primary button
        self.assertEqual(out["c"], ["pending", True])       # only Cancel and a dangerous button: Enter does nothing
        self.assertEqual(out["d"], "pending")               # an input method composing keeps its Enter
        self.assertEqual(out["e"], "pending")               # a check box: not a text box


APP_PRELUDE = r"""
var innerWidth = 1400, innerHeight = 900;
var MutationObserver = function () { this.observe = this.disconnect = function () {}; };
window.addEventListener = function () {};
function setInterval() { return 1; }
function requestAnimationFrame() { return 1; }
var localStorage = { getItem: function () { return null; }, setItem: function () {} };
matches = function (n, sel) {
  return sel.split(',').some(function (s) {
    s = s.trim();
    if (s === '#helpOverlay:not([hidden])') return n.id === 'helpOverlay' && !n.hidden;
    if (s === '#exportOverlay:not([hidden])') return n.id === 'exportOverlay' && !n.hidden;
    if (s === '[tabindex]:not([tabindex="-1"])') return n.attrs && n.attrs.tabindex !== undefined && n.attrs.tabindex !== '-1';
    if (s === 'a[href]') return n.tag === 'a' && n.attrs && 'href' in n.attrs;
    var m = s.match(/^([a-z]*)((?:[.#][\w-]+)*)$/i); if (!m) return false;
    if (m[1] && n.tag !== m[1]) return false;
    var rest = m[2] || '', ok = true;
    rest.replace(/([.#])([\w-]+)/g, function (_, t, name) {
      if (t === '.') { if (n.cls.indexOf(name) < 0) ok = false; }
      else { if (n.id !== name) ok = false; }
    });
    return ok;
  });
};
var setAttr0 = El.prototype.setAttribute;
El.prototype.setAttribute = function (k, v) { if (k === 'class') String(v).split(/\s+/).forEach(function (c) { if (c) this.classList.add(c); }, this); else setAttr0.call(this, k, v); };
El.prototype.remove = function () { if (this.parent) { var k = this.parent.kids, i = k.indexOf(this); if (i >= 0) k.splice(i, 1); this.parent = null; } };
El.prototype.toggleAttribute = function (k, on) { if (on) this.attrs[k] = ''; else delete this.attrs[k]; };
El.prototype.replaceChildren = function () { this.kids = []; for (var i = 0; i < arguments.length; i++) this.append(arguments[i]); };
Object.defineProperty(El.prototype, 'isConnected', { get: function () { for (var n = this; n; n = n.parent) if (n === document.body) return true; return false; } });
Object.defineProperty(El.prototype, 'tagName', { get: function () { return (this.tag || '').toUpperCase(); } });
El.prototype.getBoundingClientRect = function () { return { left: 10, top: 10, right: 30, bottom: 30, width: 20, height: 20 }; };
document.querySelector = function (s) {
  if (typeof byId !== 'undefined' && byId[s]) return byId[s];
  var found = document.body.querySelector(s);
  if (found) return found;
  if (typeof mkId === 'function' && /^#[\w-]+$/.test(s)) return mkId(/^#btn|Btn$/.test(s) ? 'button' : 'div', s.slice(1), appEl);
  return null;
};
document.querySelectorAll = function (s) { return document.body.querySelectorAll(s); };
document.documentElement = new El('html');
document.addEventListener = function (type, f) { (docL[type] = docL[type] || []).push(f); };
document.removeEventListener = function (type, f) { var a = docL[type] || [], i = a.indexOf(f); if (i >= 0) a.splice(i, 1); };
function docKey(k, opts) {
  var e = Object.assign({ key: k, code: k, shiftKey: false, metaKey: false, ctrlKey: false, altKey: false, repeat: false, target: document.activeElement, defaultPrevented: false }, opts || {});
  e.preventDefault = function () { e.defaultPrevented = true; }; e.stopPropagation = function () {}; e.stopImmediatePropagation = function () {};
  (docL.keydown || []).slice().forEach(function (f) { f(e); });
  return e;
}
var byId = {};
function mkId(tag, id, parent) { var e = new El(tag); e.id = id; byId['#' + id] = e; (parent || document.body).append(e); return e; }
var appEl = mkId('div', 'app');
['viewTabs', 'transport', 'browser', 'main', 'devices', 'assistant', 'demoBadge', 'noEngine', 'noEngineTitle', 'noEngineBody', 'noEngineErr', 'noEngineBtns',
 'sessionName', 'engineStatus', 'connectLabel', 'tempo', 'timecode', 'bbt', 'saveDot', 'saveBtn', 'playBtn', 'stopBtn', 'recBtn', 'loopBtn', 'metroBtn',
 'btnHelp', 'btnConnect', 'btnTheme', 'btnUndo', 'btnRedo', 'btnSave', 'helpOverlay', 'exportOverlay', 'infoBar', 'dockToggle', 'followBtn', 'timeSig'].forEach(function (id) {
  var tag = /^btn|Btn$/.test(id) ? 'button' : 'div';
  var el = mkId(tag, id, appEl);
  if (id === 'helpOverlay' || id === 'exportOverlay') el.hidden = true;
  if (id === 'tempo' || id === 'timeSig') { var p = new El('div'); appEl.append(p); p.append(el); el.parentElement = p; }
});
HX.$ = function (s) {
  if (byId[s]) return byId[s];
  var found = document.body.querySelector(s);
  if (found) return found;
  if (s && s[0] === '#') return mkId(/^#btn|Btn$/.test(s) ? 'button' : 'div', s.slice(1), appEl);
  return null;
};
HX.$$ = function () { return []; };
HX.T = { playing: false, recording: false, loop: false, metro: false };
HX.S = { ui: { view: 'arrange', trackId: 'a', playing: false, recording: false, loop: false, metro: false, theme: 'dark' },
         session: { name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 64, loop: { on: false },
                    transport: { playing: false, recording: false, loop: false, metro: false, punchIn: false, punchOut: false },
                    tracks: [{ id: 'a', name: 'Drums', mute: false, solo: false }], returns: [], master: { id: 'm', isMaster: true } } };
HX.api = { inApp: false, get: function () { return Promise.resolve({}); }, post: function () { return Promise.resolve({}); } };
HX.mcp = { connected: false, tools: [], disconnect: function () {} };
HX.liveEngine = { stream: null, metersLive: false };
HX.arrange = { dirty: false, follow: false };
var pageActions = [];
HX.loadMock = function () {};
['mountArrange', 'mountSession', 'mountMixer', 'mountDevices', 'mountBrowser', 'mountReview', 'mountAssistant', 'zoomFit', 'renderArrangeHeaders', 'startPoll', 'freezeTransport', 'scrollToBeat'].forEach(function (k) { HX[k] = function () {}; });
HX.setView = function (v) { HX.S.ui.view = v; };
HX.pos = function () { return 0; };
HX.track = function (id) { return id === 'a' ? HX.S.session.tracks[0] : null; };
HX.allTracks = function () { return HX.S.session.tracks; };
HX.locate = function (b) { pageActions.push('locate:' + b); };
HX.toggle = function () { pageActions.push('toggle'); };
HX.edit = function (op) { pageActions.push('edit:' + op.param); };
HX.select = function (id) { pageActions.push('select:' + id); };
HX.cardKey = function () { return false; };
HX.prefs = HX.prefs || { get: function () { return null; }, set: function () {} };
"""

APP_BODY = r"""
function txt(n) { return (n && (n.textContent || n.text || n.nodeValue)) || ((n && n.kids) || []).map(function (k) { return typeof k === 'string' ? k : txt(k); }).join(''); }
/* 1. Help overlay: Tab/Shift+Tab trap, Escape closes and returns focus to #btnHelp */
HX.on('help', function (o) {
  var b1 = HX.h('button.btn', { type: 'button' }, 'Tour 1');
  var b2 = HX.h('button.btn', { type: 'button' }, 'Tour 2');
  o.querySelector('.help').append(b1, b2);
});
var btnHelp = HX.$('#btnHelp');
btnHelp.focus();
btnHelp.click();
var out = {
  helpOpen: !HX.$('#helpOverlay').hidden,
  helpModal: HX.modalOpen(),
  helpFirstFocus: txt(document.activeElement),
};
docKey('Tab');
out.helpAfterTab1 = (document.activeElement && document.activeElement.attrs && document.activeElement.attrs['aria-label']) || txt(document.activeElement);
docKey('Tab');
out.helpAfterTab2 = txt(document.activeElement);
docKey('Tab');
out.helpAfterTab3 = txt(document.activeElement);
docKey('Tab');
out.helpAfterTabWrap = txt(document.activeElement);
docKey('Tab', { shiftKey: true });
out.helpAfterShiftTabWrap = txt(document.activeElement);
docKey('Escape');
out.helpClosedAfterEsc = HX.$('#helpOverlay').hidden;
out.helpReturnedFocus = document.activeElement === btnHelp;

/* 2. Engine connect popover: Tab/Shift+Tab trap, Escape closes and returns focus to #btnConnect */
var btnC = HX.$('#btnConnect');
btnC.focus();
btnC.click();
out.popOpen = !!document.querySelector('.connect-pop');
out.popModal = HX.modalOpen();
out.popFirstFocus = txt(document.activeElement);
docKey('Tab');
out.popAfterTab1 = txt(document.activeElement);
docKey('Tab');
out.popAfterTabWrap = txt(document.activeElement);
docKey('Tab', { shiftKey: true });
out.popAfterShiftTabWrap = txt(document.activeElement);
docKey('Escape');
out.popClosedAfterEsc = !document.querySelector('.connect-pop');
out.popReturnedFocus = document.activeElement === btnC;

/* 3. Colour popover (.hx-swatches) in HX.modalOpen() blocks page shortcuts (Enter, Space, m, s, ArrowDown) */
var sw = HX.h('div.hx-swatches', null, HX.h('button', { 'aria-label': 'Colour #111111' }));
document.body.append(sw);
sw.querySelector('button').focus();
out.swatchesModal = HX.modalOpen();
var eEnter = docKey('Enter'), eSpace = docKey(' ');
docKey('m'); docKey('s'); docKey('ArrowDown');
out.swatchesBlockedPage = { actions: pageActions.slice(), enterPrevented: !!eEnter.defaultPrevented, spacePrevented: !!eSpace.defaultPrevented };
sw.remove();
out.afterSwatchesClosedModal = HX.modalOpen();
print(JSON.stringify(out));
"""


class HelpAndConnectPopoverByKeyboard(unittest.TestCase):
    def test_help_overlay_connect_pop_and_swatches_modal(self):
        cmd = _jscheck.need_runner(self)
        src = (
            FAKE_DOM
            + APP_PRELUDE
            + (DAW / "js" / "util.js").read_text(encoding="utf-8")
            + "\n"
            + (DAW / "js" / "shortcuts.js").read_text(encoding="utf-8")
            + "\n"
            + (DAW / "js" / "app.js").read_text(encoding="utf-8")
            + "\n"
            + APP_BODY
        )
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "app_a11y.js"
            f.write_text(src, encoding="utf-8")
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        # Help overlay
        self.assertTrue(out["helpOpen"])
        self.assertTrue(out["helpModal"])
        self.assertEqual(out["helpFirstFocus"], "Close")             # the list's own Close button (js/shortcuts.js) takes the focus
        self.assertEqual(out["helpAfterTab1"], "DAW keymap preset")
        self.assertEqual(out["helpAfterTab2"], "Tour 1")
        self.assertEqual(out["helpAfterTab3"], "Tour 2")
        self.assertEqual(out["helpAfterTabWrap"], "Close")
        self.assertEqual(out["helpAfterShiftTabWrap"], "Tour 2")
        self.assertTrue(out["helpClosedAfterEsc"])
        self.assertTrue(out["helpReturnedFocus"])
        # Connect popover
        self.assertTrue(out["popOpen"])
        self.assertTrue(out["popModal"])
        self.assertEqual(out["popFirstFocus"], "Close")
        self.assertEqual(out["popAfterTab1"], "Connect")
        self.assertEqual(out["popAfterTabWrap"], "Close")
        self.assertEqual(out["popAfterShiftTabWrap"], "Connect")
        self.assertTrue(out["popClosedAfterEsc"])
        self.assertTrue(out["popReturnedFocus"])
        # Colour popover blocks page shortcuts and leaves Enter/Space un-prevented for the focused swatch
        self.assertTrue(out["swatchesModal"])
        self.assertEqual(out["swatchesBlockedPage"], {"actions": [], "enterPrevented": False, "spacePrevented": False})
        self.assertFalse(out["afterSwatchesClosedModal"])


APP_INAPP_BODY = r"""
function txt(n) { return (n && (n.textContent || n.text || n.nodeValue)) || ((n && n.kids) || []).map(function (k) { return typeof k === 'string' ? k : txt(k); }).join(''); }
/* in the app, on an open session, the engine panel opens on its path box; Tab there bubbles to the page's trap and must
   move one control, not two */
HX.mode = 'live';
var btnC = HX.$('#btnConnect');
btnC.focus();
btnC.click();
var pop = document.querySelector('.connect-pop');
var inp = pop.querySelectorAll('input')[0];
var out = { firstIsPath: document.activeElement === inp };
inp.fire('keydown', { key: 'Tab', shiftKey: false });
out.afterTab = txt(document.activeElement);
inp.focus();
inp.fire('keydown', { key: 'Tab', shiftKey: true });
out.afterShiftTab = txt(document.activeElement);
inp.focus();
inp.fire('keydown', { key: 'Escape' });
out.closed = !document.querySelector('.connect-pop');
out.returned = document.activeElement === btnC;
print(JSON.stringify(out));
"""


class ConnectPopoverPathBoxTab(unittest.TestCase):
    def test_tab_from_the_path_box_moves_one_control(self):
        cmd = _jscheck.need_runner(self)
        src = (
            FAKE_DOM
            + APP_PRELUDE
            + "\nHX.api.inApp = true;\n"
            + (DAW / "js" / "util.js").read_text(encoding="utf-8")
            + "\n"
            + (DAW / "js" / "shortcuts.js").read_text(encoding="utf-8")
            + "\n"
            + (DAW / "js" / "app.js").read_text(encoding="utf-8")
            + "\n"
            + APP_INAPP_BODY
        )
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "app_inapp_a11y.js"
            f.write_text(src, encoding="utf-8")
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertTrue(out["firstIsPath"])
        self.assertEqual(out["afterTab"], "Start")
        self.assertEqual(out["afterShiftTab"], "Connect")
        self.assertTrue(out["closed"])
        self.assertTrue(out["returned"])


# ── Real browsers, a real keyboard: WCAG 2.2 AA on the running app ──────────────────────────────────────────────────
A11Y_VIEWS = ("arrange", "session", "mixer", "review", "dj", "looper", "remix")
A11Y_MODES = ("simple", "advanced")
A11Y_THEMES = ("dark", "light", "paper", "session-classic")
A11Y_VIEWPORTS = ((1024, 768), (1280, 800), (1440, 900), (1920, 1080))
# The regions a full round of Tab must pass through (Advanced, Arrange)
TAB_REGIONS = ("#appNav", "#viewTabs", "#transport", "#topbarRight", "#browser", "#main", "#devices", "#assistant", "footer.status")
TAB_MUST_VISIT = ("#appNav", "#viewTabs", "#main")
TAB_PRESS_LIMIT = 700          # measured 2026-12-16: one round is 285 stops in Advanced at 1280x800
# The buttons that open something (a menu, a dialog, a popover); each one shown is opened and closed from the keyboard
POPOVER_TRIGGERS = (
    "btnSettings", "btnFileMenu", "btnEditMenu", "btnCreateMenu", "btnViewMenu", "btnEmulatorMenu", "btnToolsMenu",
    "btnOptionsMenu", "btnHelpMenu", "btnAssistantMenu", "btnSongKey", "btnTopToolsMenu", "btnTheme", "btnZoom",
    "btnTransportMore", "btnSyncOpts", "btnControllers", "btnQuickExport", "btnConnect",
)
MIN_TEXT_CONTRAST = 4.5        # WCAG 1.4.3 for text under 24 px (18.66 px bold); 3.0 above that
SEVERE_TEXT_CONTRAST = 3.0     # under this, text of any size fails, and small text is hard to read at all
MIN_RING_CONTRAST = 3.0        # WCAG 1.4.11 for the focus ring against what is behind it

# HX_A11Y_DISCOVER=1 (with pytest -s): print every finding of every pinned check and ceiling instead of failing on the
# first, to measure a build before setting the pins below
DISCOVER = os.environ.get("HX_A11Y_DISCOVER") == "1"

# Real defects in hypnomix/ that these checks found on 2026-12-16 (release/2.0.7, Chromium and WebKit) and that this
# lane may not fix. A pinned check passes while its defect is open and prints it; remove the pin with the fix.
# key: (what is wrong and where, a pattern the pinned findings match; a finding that does not match it is new and fails).
KNOWN_WAVE6 = {
    # The first-run "Welcome" card (#su-banner, fixed in the bottom right corner, 340x152 at [924, 606]) covers the
    # controls under it until it is closed: a focused "Sidechain key source" box at [959, 725, 186, 19] in the
    # device panel, and in Simple the Assistant's "Activate Free AI" [1098, 649, 163, 34], "Skip for now"
    # [1180, 648, 81, 34] and voice button [1210, 724, 22, 22], are wholly behind it.
    "focus-obscured:chromium": ("the Welcome card covers focused controls in the bottom right corner", r" under \S*#su-banner"),
    "focus-obscured:webkit": ("the Welcome card covers focused controls in the bottom right corner", r" under \S*#su-banner"),
    # WebKit (Safari, and the desktop app's window): once the demo song is chosen nothing has the focus, and Tab does
    # nothing (6 presses, no focus move; Chromium goes to the first control). Tab works after a click on a control.
    "webkit-tab-from-nothing": ("in WebKit, Tab does not enter the page until something has been clicked", None),
}

# Text below 3.0:1 (all Wave 6 offenders fixed in release/2.0.7 — zero pinned).
KNOWN_LOW_CONTRAST = {
    "dark": set(),
    "light": set(),
    "paper": set(),
    "session-classic": set(),
}
# Distinct signatures below WCAG AA (4.5:1, or 3:1 for large text) allowed in a theme: a ceiling, to be lowered.
# Measured 2026-12-16 after Wave 7 Lane 1: 0 in all four themes (2 allowed for cross-OS font rendering differences).
AA_CONTRAST_CEILING = {"dark": 2, "light": 2, "paper": 2, "session-classic": 2}
# Small controls nearer than 24 px to another control allowed in a view (WCAG 2.5.8): a ceiling, to be lowered.
# Measured 2026-12-16 at 1280x800, Advanced after Wave 7 Lane 1: Arrange 0, Session 31, Mixer 66, Review 0, DJ 0, Looper 0, Remix 0.
TARGET_SIZE_CEILING = {"arrange": 2, "session": 40, "mixer": 75, "review": 2, "dj": 4, "looper": 2, "remix": 2}

# Loaded once into a page: what a person can see, what a screen reader would call it, how well text stands out.
A11Y_LIB_JS = r"""
(() => {
  if (window.__hxA11y) return true;
  const root = document.documentElement;
  const STATE = /^(on|off|active|sel|selected|open|show|focus|hover|armed|muted|solo|playing|cur|current|is-.*|has-.*)$/;
  const hiddenWhy = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width < 0.5 || r.height < 0.5) return 'no size';
    if (getComputedStyle(el).visibility !== 'visible') return 'visibility';
    for (let n = el; n && n !== root; n = n.parentElement) {
      if (n.inert) return 'inert';
      if (n.getAttribute('aria-hidden') === 'true') return 'aria-hidden';
      if (parseFloat(getComputedStyle(n).opacity) < 0.05) return 'opacity 0';
    }
    return '';
  };
  const cls = (el) => (typeof el.className === 'string' ? el.className : (el.getAttribute('class') || '')).trim().split(/\s+/)
    .filter((c) => c && !STATE.test(c)).slice(0, 2);
  const desc = (el) => {
    if (!el || !el.tagName) return 'nothing';
    const own = el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + cls(el).map((c) => '.' + c).join('');
    if (el.id) return own;
    for (let p = el.parentElement, i = 0; p && i < 10; i++, p = p.parentElement) if (p.id) return '#' + p.id + ' ' + own;
    return own;
  };
  const accName = (el) => {
    const by = el.getAttribute('aria-labelledby');
    if (by) { const t = by.split(/\s+/).map((id) => (document.getElementById(id) || {}).textContent || '').join(' ').trim(); if (t) return t; }
    const al = (el.getAttribute('aria-label') || '').trim(); if (al) return al;
    if (el.labels && el.labels.length) { const t = Array.from(el.labels).map((l) => l.textContent).join(' ').trim(); if (t) return t; }
    const field = /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName);
    if (!field) { const t = (el.textContent || '').trim(); if (t) return t; }
    const pic = el.querySelector && el.querySelector('img[alt], svg[aria-label], svg title');
    if (pic) { const t = (pic.getAttribute('alt') || pic.getAttribute('aria-label') || pic.textContent || '').trim(); if (t) return t; }
    const ti = (el.getAttribute('title') || '').trim(); if (ti) return ti;
    const ph = (el.getAttribute('placeholder') || '').trim(); if (ph) return ph;
    if (el.tagName === 'INPUT' && /^(button|submit|reset)$/i.test(el.type) && el.value) return el.value;
    return '';
  };
  const CONTROLS = 'button, [role="button"], [role="tab"], [role="menuitem"], [role="switch"], [role="checkbox"], [role="slider"],'
    + ' a[href], input:not([type="hidden"]), select, textarea';
  /* every control a person can see: how many, how many are a picture with no words, and the ones with no name */
  const names = () => {
    const out = { total: 0, iconOnly: 0, unnamed: [] };
    for (const el of document.querySelectorAll(CONTROLS)) {
      const why = hiddenWhy(el);
      if (why && why !== 'opacity 0') continue;        /* shown on hover: still there for a screen reader */
      out.total++;
      if (!/^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName) && !(el.textContent || '').trim()) out.iconOnly++;
      if (!accName(el)) out.unnamed.push(desc(el) + (el.type ? '[type=' + el.type + ']' : ''));
    }
    return out;
  };

  const parse = (s) => {
    const m = /^rgba?\(([^)]+)\)$/.exec(String(s || '').trim());
    if (!m) return null;
    const p = m[1].split(/[\s,\/]+/).filter(Boolean).map(parseFloat);
    if (p.length < 3 || p.some(isNaN)) return null;
    return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1];
  };
  const over = (fg, bg) => { const a = fg[3]; return [fg[0] * a + bg[0] * (1 - a), fg[1] * a + bg[1] * (1 - a), fg[2] * a + bg[2] * (1 - a), 1]; };
  const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  /* the color behind an element: its own and its ancestors' background colors laid over each other; picture: a
     gradient or image is in the way, so the color is not known */
  const behind = (el) => {
    const stack = []; let picture = false, opaque = false;
    for (let n = el; n; n = n.parentElement) {
      const cs = getComputedStyle(n);
      if (cs.backgroundImage && cs.backgroundImage !== 'none') { picture = true; break; }
      const c = parse(cs.backgroundColor);
      if (cs.backgroundColor && !c && cs.backgroundColor !== 'transparent') { picture = true; break; }   /* a color this cannot read */
      if (c && c[3] > 0) { stack.push(c); if (c[3] >= 1) { opaque = true; break; } }
    }
    let base = [255, 255, 255, 1];
    for (let i = stack.length - 1; i >= 0; i--) base = over(stack[i], base);
    return { c: base, picture, opaque };
  };
  /* WCAG 1.4.3 on the text a person can see right now (on screen, not under something else, not disabled) */
  const contrast = () => {
    const vw = innerWidth, vh = innerHeight, seen = new Set(), bad = [];
    let n = 0, unknown = 0;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let t = walker.nextNode(); t; t = walker.nextNode()) {
      const s = t.nodeValue.trim();
      if (s.length < 2 || !/[A-Za-z0-9]/.test(s)) continue;
      const el = t.parentElement;
      if (!el || seen.has(el)) continue;
      seen.add(el);
      const r = el.getBoundingClientRect();
      if (r.width < 1 || r.height < 1 || r.bottom <= 0 || r.top >= vh || r.right <= 0 || r.left >= vw) continue;
      if (el.closest('svg, canvas, script, style, option, .hx-tooltip, [role="tooltip"], .toast, [disabled], [aria-disabled="true"], .disabled, [inert], [aria-hidden="true"]')) continue;
      if (hiddenWhy(el)) continue;
      const rg = document.createRange(); rg.selectNodeContents(t);
      const tr = rg.getClientRects()[0];
      if (!tr || tr.width < 1) continue;
      const x = tr.left + tr.width / 2, y = tr.top + tr.height / 2;
      if (x < 0 || y < 0 || x >= vw || y >= vh) continue;
      const hit = document.elementFromPoint(x, y);
      if (!hit || !(hit === el || el.contains(hit) || hit.contains(el))) continue;      /* under something else */
      const cs = getComputedStyle(el);
      if (cs.webkitBackgroundClip === 'text' || cs.backgroundClip === 'text') { unknown++; continue; }
      const ink = parse(cs.webkitTextFillColor) || parse(cs.color);
      const bg = behind(el);
      if (!ink || bg.picture) { unknown++; continue; }
      let op = 1;
      for (let p = el; p && p !== root; p = p.parentElement) op *= parseFloat(getComputedStyle(p).opacity);
      const ra = ratio(over([ink[0], ink[1], ink[2], ink[3] * op], bg.c), bg.c);
      n++;
      const px = parseFloat(cs.fontSize), bold = parseInt(cs.fontWeight, 10) >= 700;
      const need = (px >= 24 || (bold && px >= 18.66)) ? 3 : 4.5;
      if (ra < need) bad.push({ d: desc(el), t: s.slice(0, 24), r: Math.round(ra * 100) / 100, need, px: Math.round(px * 10) / 10 });
    }
    return { n, unknown, bad };
  };

  /* The part of each element that is on screen: its box less what a scroll area or another clipping box around it
     hides (the browser's own sum, through IntersectionObserver). */
  const onScreen = (els) => new Promise((done) => {
    const out = new Map();
    if (!els.length || typeof IntersectionObserver !== 'function') { done(out); return; }
    const io = new IntersectionObserver((entries) => {
      for (const e of entries) out.set(e.target, e.intersectionRect);
      if (out.size >= els.length) { io.disconnect(); done(out); }
    });
    els.forEach((el) => io.observe(el));
    setTimeout(() => { io.disconnect(); done(out); }, 2000);
  });

  /* WCAG 2.5.8: a control under 24 by 24 px whose 24 px circle reaches another control (its spacing exception).
     The other control counts as far as it is on screen: the part of a text box a scroll area hides under its edge
     cannot be clicked, so it crowds nothing. (The Assistant's Gemini key box, half scrolled out under the panel's
     edge in Chrome on Windows, was measured 10 px nearer the title buttons than any part of it a person can reach.) */
  const targets = async () => {
    const vw = innerWidth, vh = innerHeight;
    const hitIn = (el, x, y) => { if (x < 0 || y < 0 || x >= vw || y >= vh) return false; const h = document.elementFromPoint(x, y); return !!h && (h === el || el.contains(h)); };
    const all = [];
    for (const el of document.querySelectorAll('button, [role="button"], [role="tab"], [role="switch"], [role="checkbox"], a[href], input:not([type="hidden"]), select')) {
      if (el.disabled || hiddenWhy(el)) continue;
      if (el.tagName === 'A' && getComputedStyle(el).display === 'inline') continue;      /* a link in a sentence is exempt */
      const r = el.getBoundingClientRect(), cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      if (!hitIn(el, cx, cy)) continue;                 /* off screen or under something else */
      let small = r.width < 23.5 || r.height < 23.5;
      /* a small picture with a larger area that takes the click (css/hit_targets.css) is not a small target */
      if (small && hitIn(el, cx - 11.5, cy) && hitIn(el, cx + 11.5, cy) && hitIn(el, cx, cy - 11.5) && hitIn(el, cx, cy + 11.5)) small = false;
      all.push({ el, r, cx, cy, small });
    }
    const seen = await onScreen(all.filter((x) => !x.small).map((x) => x.el));
    for (const x of all) { const v = seen.get(x.el); x.vis = v && v.width > 0 && v.height > 0 ? v : x.r; }
    const bad = [];
    for (const a of all) {
      if (!a.small) continue;
      for (const b of all) {
        if (a === b || a.el.contains(b.el) || b.el.contains(a.el)) continue;
        let gap;
        if (b.small) gap = Math.hypot(a.cx - b.cx, a.cy - b.cy) - 24;
        else gap = Math.hypot(Math.max(b.vis.left - a.cx, 0, a.cx - b.vis.right), Math.max(b.vis.top - a.cy, 0, a.cy - b.vis.bottom)) - 12;
        if (gap < -0.5) { bad.push(desc(a.el) + ' ' + Math.round(a.r.width) + 'x' + Math.round(a.r.height) + ' next to ' + desc(b.el)); break; }
      }
    }
    const kinds = {};
    for (const b of bad) kinds[b] = (kinds[b] || 0) + 1;
    return { total: all.length, small: all.filter((x) => x.small).length, bad: bad.length,
             sample: Object.entries(kinds).sort((x, y) => y[1] - x[1]).slice(0, 8).map((e) => e[1] + 'x ' + e[0]) };
  };

  /* how much is on screen (a menu or dialog opening adds to it); hints and toasts come and go on their own */
  const shownCount = () => {
    const tips = Array.from(document.querySelectorAll('.hx-tooltip, [role="tooltip"], .toast'));
    let n = 0;
    for (const el of document.body.getElementsByTagName('*')) {
      if (!(el.offsetWidth > 0 && el.offsetHeight > 0)) continue;
      if (tips.length && tips.some((t) => t.contains(el))) continue;
      n++;
    }
    return n;
  };
  window.__hxA11y = { hiddenWhy, desc, accName, names, contrast, targets, shownCount, parse, behind, ratio, over };
  return true;
})()
"""

# Put the page in one state (layout mode, theme, view) and say what it is in once the view has switched and painted.
SET_STATE_JS = r"""
async ([mode, theme, view]) => {
  if (HX.layoutMode.get() !== mode) HX.layoutMode.set(mode);
  if ((document.documentElement.dataset.theme || 'dark') !== theme) HX.setTheme(theme);
  const app = document.getElementById('app');
  if (app.dataset.view !== view) HX.setView(view);
  for (let i = 0; i < 200 && app.dataset.view !== view; i++) await new Promise((r) => setTimeout(r, 5));
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  return { mode: document.documentElement.dataset.layoutMode, theme: document.documentElement.dataset.theme || 'dark',
           view: app.dataset.view, bg: getComputedStyle(document.body).backgroundColor };
}
"""

# Records every element the focus lands on. Each one is judged when the next Tab goes down: it still has the focus
# then and has had it for a moment, so a fading-in ring is already on (the look before the walk is in W.pre).
WALK_JS = r"""
(regions) => {
  const A = window.__hxA11y;
  const W = window.__hxWalk = { seq: [], els: new Map(), ids: new WeakMap(), n: 0, pre: new WeakMap() };
  const look = (el) => { const c = getComputedStyle(el);
    return [c.outlineStyle, c.outlineWidth, c.outlineColor, c.outlineOffset, c.boxShadow, c.borderTopColor, c.borderBottomColor, c.borderLeftColor,
            c.backgroundColor, c.backgroundImage, c.color, c.opacity, c.textDecorationLine, c.filter].join('|'); };
  W.retake = () => { for (const el of document.querySelectorAll('a[href], button, input, select, textarea, summary, [tabindex], [contenteditable]')) W.pre.set(el, look(el)); };
  W.retake();
  const idOf = (el) => { if (!W.ids.has(el)) { W.ids.set(el, ++W.n); W.els.set(W.n, el); } return W.ids.get(el); };
  W.judge = (el, rec) => {
    const c = getComputedStyle(el), r = el.getBoundingClientRect();
    rec.outline = c.outlineStyle !== 'none' && parseFloat(c.outlineWidth) >= 1;
    const pre = W.pre.get(el);
    rec.changed = pre === undefined ? null : look(el) !== pre;
    rec.hidden = A.hiddenWhy(el);
    rec.named = !!A.accName(el);
    rec.inView = r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth;
    /* 2.4.11: some part of it must be on top (its middle or a corner) */
    rec.onTop = [[0.5, 0.5], [0.15, 0.5], [0.85, 0.5], [0.5, 0.2], [0.5, 0.8]].some(([fx, fy]) => {
      const x = r.left + r.width * fx, y = r.top + r.height * fy;
      if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) return false;
      const h = document.elementFromPoint(x, y);
      return !!h && (h === el || el.contains(h) || h.contains(el));
    });
    if (!rec.onTop) {
      const h = document.elementFromPoint(Math.min(innerWidth - 1, Math.max(0, r.left + r.width / 2)), Math.min(innerHeight - 1, Math.max(0, r.top + r.height / 2)));
      rec.by = h ? A.desc(h) : 'nothing';
    }
    rec.box = [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)];
    rec.label = (A.accName(el) || '').slice(0, 28);
    /* 1.4.11: the ring against the color it is drawn over (outside the control: what is behind the control; a ring
       drawn inside it, with a negative offset: the control's own color) */
    rec.ring = null;
    if (rec.outline) {
      const oc = A.parse(c.outlineColor), bg = A.behind(parseFloat(c.outlineOffset) < 0 ? el : (el.parentElement || el));
      if (oc && !bg.picture) {
        rec.ring = Math.round(A.ratio(A.over(oc, bg.c), bg.c) * 100) / 100;
        rec.ringOn = c.outlineColor + ' on rgb(' + bg.c.slice(0, 3).map(Math.round).join(', ') + ')';
      }
    }
    rec.done = true;
    return rec;
  };
  let cur = null;
  W.finish = () => { if (!cur) return; const c = cur; cur = null; if (c.el.isConnected && document.activeElement === c.el) W.judge(c.el, c.rec); };
  document.addEventListener('focusin', (e) => {
    const el = e.target;
    if (!el || !el.tagName) return;
    const rec = { i: idOf(el), d: A.desc(el), region: (regions.find((s) => el.closest(s)) || '') };
    W.seq.push(rec); cur = { el, rec };
  }, true);
  document.addEventListener('keydown', (e) => { if (e.key === 'Tab') W.finish(); }, true);
  /* one stop again, now that everything has settled: is it the one with the focus, and how does it look */
  W.probe = (i) => { const el = W.els.get(i); const rec = { i, d: A.desc(el), landed: document.activeElement === el };
    return rec.landed ? W.judge(el, rec) : rec; };
  W.focus = (i) => { const el = W.els.get(i); if (el && el.isConnected) el.focus(); return document.activeElement === el; };
  return true;
}
"""


def where_short(what):
    """'webkit advanced' from 'webkit advanced: Tab does not ...'."""
    return str(what).split(":", 1)[0]


@unittest.skipUnless(_chaos.HAVE_PW or _chaos.REQUIRED, "Playwright is not installed (pip install playwright)")
class RealBrowserKeyboardAndWcag(unittest.TestCase):
    """The running app, a real keyboard, every engine asked for: WCAG 2.2 AA names, focus, Escape, contrast, target size."""

    setUpClass = classmethod(_chaos.BrowserChaosAndPerf.setUpClass.__func__)
    tearDownClass = classmethod(_chaos.BrowserChaosAndPerf.tearDownClass.__func__)
    engine = classmethod(_chaos.BrowserChaosAndPerf.engine.__func__)
    engines = _chaos.BrowserChaosAndPerf.engines
    open_app = _chaos.BrowserChaosAndPerf.open_app

    def open_a11y(self, engine, width=1280, height=800, layout="advanced"):
        """The demo song in one engine, in Dark at 100 %, with the measuring functions loaded."""
        page, events = self.open_app(width, height, engine=engine, cfg={"layout": layout, "theme": "dark", "zoom": 100})
        self.assertTrue(page.evaluate(A11Y_LIB_JS))
        return page, events

    def state(self, page, mode, theme, view, where):
        got = page.evaluate(SET_STATE_JS, [mode, theme, view])
        self.assertEqual((got["mode"], got["theme"], got["view"]), (mode, theme, view), f"{where}: the page is in {got}")
        return got

    def pinned(self, key, problems, what):
        """A defect: fails unless it is pinned in KNOWN_WAVE6 (then it is printed, and so is a pin whose defect is gone).
        A pin with a pattern covers only the findings that match it: any other finding under the same key fails."""
        problems = list(problems)
        pin = KNOWN_WAVE6.get(key)
        if not problems:
            if pin:
                print(f"\n[wave6] '{key}' did not show here ({where_short(what)}): if it is fixed, remove its pin from KNOWN_WAVE6")
            return
        new = [p for p in problems if not (pin and (pin[1] is None or re.search(pin[1], str(p))))]
        if DISCOVER or (pin and not new):
            print(f"\n[wave6] {'still open' if pin and not new else 'NOT PINNED'}, {key}: {what}: {len(problems)}, e.g. {problems[:12 if DISCOVER else 4]}")
            return
        self.fail(f"{what} ({len(new)} not pinned under '{key}' in KNOWN_WAVE6):\n" + "\n".join(str(p) for p in new[:40]))

    # ── 4.1.2: a name for every control, in 224 states an engine ──
    def test_every_visible_control_has_an_accessible_name_in_every_view_mode_theme_and_viewport(self):
        ran = []
        for name, _browser in self.engines():
            ran.append(name)
            page, events = self.open_a11y(name)
            unnamed, states, controls, icon_only, fewest = {}, 0, 0, 0, None
            backgrounds = {}
            for width, height in A11Y_VIEWPORTS:
                page.set_viewport_size({"width": width, "height": height})
                for mode in A11Y_MODES:
                    for theme in A11Y_THEMES:
                        for view in A11Y_VIEWS:
                            where = f"{name} {width}x{height} {mode} {theme} {view}"
                            got = self.state(page, mode, theme, view, where)
                            backgrounds[theme] = got["bg"]
                            res = page.evaluate("() => window.__hxA11y.names()")
                            states += 1
                            controls += res["total"]
                            icon_only += res["iconOnly"]
                            fewest = res["total"] if fewest is None else min(fewest, res["total"])
                            for u in res["unnamed"]:
                                unnamed.setdefault(u, where)
            self.assertEqual(states, len(A11Y_VIEWPORTS) * len(A11Y_MODES) * len(A11Y_THEMES) * len(A11Y_VIEWS))
            self.assertEqual(len(set(backgrounds.values())), len(A11Y_THEMES), f"{name}: the four themes did not each paint the page: {backgrounds}")
            self.assertGreater(fewest, 30, f"{name}: a state showed almost no controls, so nothing was checked there")
            self.assertGreater(icon_only, states * 10, f"{name}: almost no picture-only buttons were checked ({icon_only} in {states} states)")
            print(f"\n{name}: {states} states, {controls} visible controls checked ({icon_only} with a picture and no words),"
                  f" fewest in one state {fewest}; without a name: {len(unnamed)}")
            self.assertEqual(unnamed, {}, f"{name}: visible controls with no accessible name (WCAG 4.1.2), with the first state each was seen in")
            self.assertEqual(events, [], f"{name}: errors while the states were shown:\n" + "\n".join(events[:30]))
            page.context.close()
        self.assertIn("chromium", ran, "Chromium did not run")

    # ── 1.4.3: text contrast in the four themes ──
    def test_text_contrast_in_the_four_themes(self):
        for name, _browser in self.engines():
            page, events = self.open_a11y(name, 1440, 900)
            for theme in A11Y_THEMES:
                worst, checked, unknown = {}, 0, 0
                for view in A11Y_VIEWS:
                    self.state(page, "advanced", theme, view, f"{name} {theme} {view}")
                    page.wait_for_timeout(120)                 # a theme's colors fade in
                    res = page.evaluate("() => window.__hxA11y.contrast()")
                    checked += res["n"]
                    unknown += res["unknown"]
                    for b in res["bad"]:
                        if b["d"] not in worst or b["r"] < worst[b["d"]]["r"]:
                            worst[b["d"]] = dict(b, view=view)
                self.assertGreater(checked, 400, f"{name} {theme}: almost no text was measured ({checked})")
                severe = {d: b for d, b in worst.items() if b["r"] < SEVERE_TEXT_CONTRAST}
                new = {d: b for d, b in severe.items() if d not in KNOWN_LOW_CONTRAST[theme]}
                gone = sorted(KNOWN_LOW_CONTRAST[theme] - set(severe))
                print(f"\n{name} {theme}: {checked} texts measured ({unknown} over a picture, not measured); below WCAG AA: {len(worst)} kinds"
                      f" (ceiling {AA_CONTRAST_CEILING[theme]}); below {SEVERE_TEXT_CONTRAST}:1: {len(severe)}"
                      + (f" {sorted((b['r'], d) for d, b in severe.items())}" if severe else "")
                      + (f"; pinned but no longer seen: {gone}" if gone else ""))
                if DISCOVER:
                    print(f"[discover] {name} {theme} below {SEVERE_TEXT_CONTRAST}:1 = {sorted(severe)}; all below AA = "
                          + "; ".join(f"{b['r']} {d} '{b['t']}' {b['view']}" for d, b in sorted(worst.items(), key=lambda kv: kv[1]["r"])))
                    continue
                self.assertEqual(new, {}, f"{name} {theme}: text under {SEVERE_TEXT_CONTRAST}:1 that is not pinned in KNOWN_LOW_CONTRAST:\n"
                                 + "\n".join(f"{b['r']}:1 {d} \"{b['t']}\" ({b['px']} px, {b['view']})" for d, b in sorted(new.items(), key=lambda kv: kv[1]["r"])))
                self.assertLessEqual(len(worst), AA_CONTRAST_CEILING[theme], f"{name} {theme}: more kinds of text under WCAG AA than the ceiling:\n"
                                     + "\n".join(f"{b['r']}:1 (needs {b['need']}) {d} \"{b['t']}\" ({b['view']})" for d, b in sorted(worst.items(), key=lambda kv: kv[1]["r"])[:60]))
            self.assertEqual(events, [], f"{name}:\n" + "\n".join(events[:30]))
            page.context.close()

    # ── 2.5.8: target size ──
    def test_small_controls_keep_their_distance_in_every_view(self):
        for name, _browser in self.engines():
            page, events = self.open_a11y(name)
            over = []
            for view in A11Y_VIEWS:
                self.state(page, "advanced", "dark", view, f"{name} {view}")
                res = page.evaluate("() => window.__hxA11y.targets()")
                self.assertGreater(res["total"], 20, f"{name} {view}: almost no controls were measured: {res}")
                print(f"\n{name} {view}: {res['total']} controls on screen, {res['small']} under 24 px, {res['bad']} of them within 24 px of"
                      f" another control (ceiling {TARGET_SIZE_CEILING[view]}): {res['sample'][:4]}")
                if res["bad"] > TARGET_SIZE_CEILING[view] and not DISCOVER:
                    over.append(f"{view}: {res['bad']} small controls crowd another control, ceiling {TARGET_SIZE_CEILING[view]}: {res['sample']}")
            self.assertEqual(over, [], f"{name}: WCAG 2.5.8 Target Size got worse:\n" + "\n".join(over))
            self.assertEqual(events, [], f"{name}:\n" + "\n".join(events[:30]))
            page.context.close()

    # ── 2.1.1, 2.1.2, 2.4.3, 2.4.7, 2.4.11: once round the page with Tab ──
    def walk(self, page, key, limit, start_id=None):
        """Press `key` until the focus is back on one of its first stops (or `limit` presses, or it stops moving).
        Returns (stops of one round, presses, stops recorded, came back to the start)."""
        page.evaluate("() => { if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur(); }")
        # a control the walk is started on is not one of its stops (WebKit's Tab does not stop on buttons)
        start = 1 if start_id and page.evaluate("(id) => { const b = document.getElementById(id); b.focus(); return document.activeElement === b; }", start_id) else 0
        presses, back, seen = 0, False, 0
        while presses < limit and not back:
            for _ in range(15):
                page.keyboard.press(key)
            presses += 15
            ids = page.evaluate("() => window.__hxWalk.seq.map((r) => r.i)")
            for j in range(start + 3, len(ids)):
                if ids[j] in ids[start:start + 3]:
                    back = True
                    break
            if len(ids) == seen and presses >= 45:
                break                                # a whole batch of presses moved nothing
            seen = len(ids)
        page.evaluate("() => window.__hxWalk.finish()")
        seq = page.evaluate("() => window.__hxWalk.seq")
        end = len(seq)
        for j in range(start + 3, len(seq)):
            if seq[j]["i"] in [r["i"] for r in seq[start:start + 3]]:
                end = j
                break
        return seq[start:end], presses, len(seq), back

    def judge_stops(self, page, key, cycle, where):
        """The stops of a round that showed no focus, were invisible, covered or nameless, each looked at again alone."""
        flagged = [r for r in cycle if r.get("done") and (not (r["outline"] or r["changed"]) or r["hidden"] or not r["onTop"] or not r["named"])]
        order = [r["i"] for r in cycle]
        no_ring, invisible, covered, nameless = [], [], [], []
        kinds, some = {}, []
        for r in flagged:                            # at most three stops of a kind: one kind must not use up the looks
            kinds[r["d"]] = kinds.get(r["d"], 0) + 1
            if kinds[r["d"]] <= 3:
                some.append(r)
        for r in some[:30]:
            prev = order[order.index(r["i"]) - 1]
            again = None
            if prev != r["i"] and page.evaluate("(i) => window.__hxWalk.focus(i)", prev):
                page.keyboard.press(key)
                page.wait_for_timeout(350)          # a ring that fades in is fully on by now
                again = page.evaluate("(i) => window.__hxWalk.probe(i)", r["i"])
            if not again or not again.get("landed"):
                again = r                           # could not be reached again alone: keep what the walk saw
            if not (again["outline"] or again["changed"]):
                no_ring.append(f"{r['d']} \"{again.get('label', '')}\"")
            if again["hidden"]:
                invisible.append(f"{r['d']} ({again['hidden']})")
            elif not again["onTop"]:
                covered.append(f"{r['d']} \"{again.get('label', '')}\" at {again.get('box')} under {again.get('by')}")
            if not again["named"]:
                nameless.append(r["d"])
        return sorted(set(no_ring)), sorted(set(invisible)), sorted(set(covered)), sorted(set(nameless))

    def test_tab_goes_round_every_region_shows_the_focus_and_never_traps(self):
        for name, _browser in self.engines():
            webkit = name == "webkit"
            for mode in A11Y_MODES:
                where = f"{name} {mode}"
                page, events = self.open_a11y(name, layout=mode)
                self.state(page, mode, "dark", "arrange", where)
                page.wait_for_timeout(300)
                if webkit and mode == "advanced":
                    # as a person who has just chosen the demo song: nothing has the focus yet
                    for _ in range(6):
                        page.keyboard.press("Tab")
                    entered = page.evaluate("() => { const e = document.activeElement; return e && e !== document.body ? window.__hxA11y.desc(e) : ''; }")
                    self.pinned("webkit-tab-from-nothing", [] if entered else ["6 presses of Tab on the page as it opens: the focus is still on nothing"],
                                f"{where}: Tab does not enter the page until something has been clicked")
                self.assertTrue(page.evaluate(WALK_JS, list(TAB_REGIONS)))
                if webkit:
                    # WebKit (as Safari and the desktop app's window) moves the focus with Tab to fields and tab stops
                    # only; buttons are reached with Option+Tab. Start on a control, as a click would.
                    cycle, presses, recorded, back = self.walk(page, "Tab", 150, start_id="btnSettings")
                else:
                    cycle, presses, recorded, back = self.walk(page, "Tab", TAB_PRESS_LIMIT)
                ids = [r["i"] for r in cycle]
                regions = sorted({r["region"] for r in cycle if r["region"]})
                rings = [r["ring"] for r in cycle if r.get("ring") is not None]
                print(f"\n{where}: one round of Tab is {len(cycle)} stops ({presses} presses, {recorded} focus moves, back at the start:"
                      f" {back}); regions {regions}; focus ring contrast min {min(rings) if rings else 'n/a'} over {len(rings)} rings")
                # no trap: every stop of the round is a different control, and the presses moved the focus
                again = sorted({r["d"] for r in cycle if ids.count(r["i"]) > 1})
                self.assertEqual(again, [], f"{where}: Tab came back to these before finishing the round (a focus trap?)")
                if webkit:
                    self.assertGreaterEqual(len(cycle), 8, f"{where}: Tab reached only {[r['d'] for r in cycle]}")
                    self.pinned("webkit-tab-does-not-wrap", [] if back else [f"{len(cycle)} stops, then {presses - recorded} presses moved nothing; last stop {cycle[-1]['d'] if cycle else 'none'}"],
                                f"{where}: after its last stop Tab leaves the page and never comes back to the first one")
                else:
                    self.assertTrue(back, f"{where}: {presses} presses of Tab never came back to the first stop: a focus trap, last stops {[r['d'] for r in cycle[-6:]]}")
                    self.assertGreaterEqual(len(cycle), 60, f"{where}: one round of Tab reached only {len(cycle)} controls")
                    self.assertLessEqual(presses - recorded, 20, f"{where}: {presses - recorded} presses of Tab did not move the focus")
                    for region in TAB_MUST_VISIT:
                        self.assertIn(region, regions, f"{where}: Tab never entered {region}")
                    self.assertGreaterEqual(len(regions), 5 if mode == "advanced" else 3, f"{where}: Tab entered only {regions}")
                # every stop: shows the focus, can be seen, is not under something else, has a name
                undone = [r["d"] for r in cycle[:-1] if not r.get("done")]
                self.assertLessEqual(len(undone), 3, f"{where}: these lost the focus before the next Tab (something takes it away): {undone[:10]}")
                no_ring, invisible, covered, nameless = self.judge_stops(page, "Tab", cycle, where)
                self.pinned(f"no-focus-indicator:{name}", no_ring, f"{where}: stops that look the same with and without the focus (WCAG 2.4.7)")
                self.pinned(f"focus-on-invisible:{name}", invisible, f"{where}: the focus lands on something that cannot be seen (WCAG 2.4.7)")
                self.pinned(f"focus-obscured:{name}", covered, f"{where}: the stop with the focus is under something else (WCAG 2.4.11)")
                self.pinned(f"focus-stop-unnamed:{name}", nameless, f"{where}: stops with no accessible name (WCAG 4.1.2)")
                low = sorted({f"{r['ring']}:1 {r['d']} ({r.get('ringOn')})" for r in cycle if r.get("ring") is not None and r["ring"] < MIN_RING_CONTRAST})
                self.pinned("focus-ring-contrast:dark", low, f"{where}: focus rings under {MIN_RING_CONTRAST}:1 against what is behind them (WCAG 1.4.11)")
                # Shift+Tab goes back, one control at a time
                n0 = page.evaluate("() => window.__hxWalk.seq.length")
                for _ in range(8):
                    page.keyboard.press("Shift+Tab")
                page.evaluate("() => window.__hxWalk.finish()")
                went_back = page.evaluate("(n) => window.__hxWalk.seq.slice(n).map((r) => r.i)", n0)
                self.assertGreaterEqual(len(set(went_back)), 6, f"{where}: 8 presses of Shift+Tab reached only {len(set(went_back))} controls")
                if mode == "advanced":
                    # the focus must show in every theme: a sample of the round, reached with Tab in each
                    sample = [k for k in range(1, len(cycle), max(1, len(cycle) // 12))][:12]
                    for theme in A11Y_THEMES[1:]:
                        page.evaluate("() => { if (document.activeElement) document.activeElement.blur(); }")
                        self.state(page, mode, theme, "arrange", f"{where} {theme}")
                        page.wait_for_timeout(350)
                        page.evaluate("() => window.__hxWalk.retake()")
                        seen_ring, missing, low = 0, [], []
                        for k in sample:
                            if not page.evaluate("(i) => window.__hxWalk.focus(i)", cycle[k - 1]["i"]):
                                continue
                            page.keyboard.press("Tab")
                            page.wait_for_timeout(200)
                            got = page.evaluate("(i) => window.__hxWalk.probe(i)", cycle[k]["i"])
                            if not got.get("landed"):
                                continue
                            seen_ring += 1
                            if not (got["outline"] or got["changed"]):
                                missing.append(got["d"])
                            if got.get("ring") is not None and got["ring"] < MIN_RING_CONTRAST:
                                low.append(f"{got['ring']}:1 {got['d']} ({got.get('ringOn')})")
                        print(f"\n{where} {theme}: {seen_ring} of {len(sample)} sampled stops reached with Tab; no focus shown: {missing}; ring under {MIN_RING_CONTRAST}:1: {low}")
                        self.assertGreaterEqual(seen_ring, len(sample) // 2, f"{where} {theme}: Tab reached too few of the sampled stops")
                        self.pinned(f"no-focus-indicator:{name}", missing, f"{where} {theme}: stops that look the same with and without the focus (WCAG 2.4.7)")
                        self.pinned(f"focus-ring-contrast:{theme}", low, f"{where} {theme}: focus rings under {MIN_RING_CONTRAST}:1 (WCAG 1.4.11)")
                    self.state(page, mode, "dark", "arrange", where)
                if webkit and mode == "advanced":
                    self.webkit_keys_that_should_move_the_focus(page, where)
                self.assertEqual(events, [], f"{where}:\n" + "\n".join(events[:30]))
                page.context.close()

    def webkit_keys_that_should_move_the_focus(self, page, where):
        """WebKit only: Option+Tab, its key for reaching buttons and links."""
        page.evaluate("() => { HX.setView('arrange'); document.getElementById('btnSettings').focus(); }")
        views = []
        for _ in range(2):
            page.keyboard.press("Alt+Tab")
            page.wait_for_timeout(120)
            views.append(page.evaluate("document.getElementById('app').dataset.view"))
        still = page.evaluate("document.activeElement === document.getElementById('btnSettings')")
        self.pinned("webkit-option-tab-taken", [f"focus still on #btnSettings after 2 presses; the view went {views}"] if still else [],
                    f"{where}: Option+Tab (WebKit's key for reaching buttons and links) does not move the focus")
        page.evaluate("() => HX.setView('arrange')")

    # ── a bar that is laid out again keeps the focus ──
    def test_a_toolbar_that_is_laid_out_again_keeps_the_focus(self):
        """The bars with a More folder are measured again after a window closes, on a slow computer a moment after the
        focus went back to the button. Every control was taken out of the page for that and lost the focus."""
        for name, _browser in self.engines():
            page, events = self.open_a11y(name)
            got = page.evaluate("""() => {
                const lost = []; let n = 0, folder = 0;
                document.querySelectorAll('.hx-single-row').forEach((bar) => {
                    if (!bar._hxOverflow || bar.clientWidth < 40) return;
                    const more = bar._hxOverflow.btn;
                    [...bar.querySelectorAll('button, input, select')].filter((b) => b.offsetWidth && !b.disabled && b !== more).forEach((b) => {
                        b.focus();
                        if (document.activeElement !== b) return;
                        n++;
                        HX.reflowToolbars();
                        if (document.activeElement !== b) lost.push((b.id || b.textContent.trim()) + ' in ' + (bar.id || bar.className));
                    });
                    /* the bar gets too narrow for the control that has the focus: the focus goes to the folder that holds it now */
                    const last = [...bar.querySelectorAll('button')].filter((b) => b.offsetWidth && !b.disabled && !bar._hxOverflow.wrap.contains(b)).pop();
                    if (!last) return;
                    last.focus();
                    const was = bar.style.cssText;
                    bar.style.cssText += ';width:160px !important;max-width:160px !important;flex:none !important';
                    HX.reflowToolbars();
                    if (bar._hxOverflow.pop.contains(last) && more.offsetWidth) {
                        folder++;
                        if (document.activeElement !== more) lost.push('More folder of ' + (bar.id || bar.className));
                    }
                    bar.style.cssText = was;
                    HX.reflowToolbars();
                });
                document.activeElement.blur();
                return { lost, n, folder };
            }""")
            self.assertGreaterEqual(got["n"], 15, f"{name}: {got}")
            self.assertGreaterEqual(got["folder"], 1, f"{name}: {got}")
            self.assertEqual(got["lost"], [], f"{name}: these lost the focus when their bar was laid out again")
            self.assertEqual(events, [], f"{name}:\n" + "\n".join(events[:30]))
            page.context.close()

    # ── Enter opens, Escape closes, the focus goes back ──
    def test_a_bar_that_fits_itself_again_keeps_the_focus(self):
        """The bar moves its buttons when it measures them again (a font arrives, the window or the text size changes)."""
        for name, _browser in self.engines():
            page, events = self.open_a11y(name, layout="simple")
            self.state(page, "simple", "dark", "arrange", name)
            for tid in ("btnSettings", "btnFileMenu"):
                got = page.evaluate("""(id) => { const b = document.getElementById(id); b.focus(); const had = document.activeElement === b;
                    let bar = b.parentElement; while (bar && !bar._hxOverflow) bar = bar.parentElement;
                    if (bar) bar._hxOverflow.reflow();
                    return [had, !!bar, document.activeElement === b]; }""", tid)
                self.assertEqual(got, [True, True, True], f"{name}: #{tid} lost the focus")

    def test_enter_opens_and_escape_closes_every_menu_dialog_and_popover(self):
        opened_js = """([id, base]) => { const b = document.getElementById(id);
            return b.getAttribute('aria-expanded') === 'true' || HX.modalOpen() || window.__hxA11y.shownCount() > base + 3; }"""
        closed_js = """([id, base]) => { const b = document.getElementById(id);
            return b.getAttribute('aria-expanded') !== 'true' && !HX.modalOpen() && window.__hxA11y.shownCount() <= base + 2; }"""
        for name, _browser in self.engines():
            for mode in A11Y_MODES:
                where = f"{name} {mode}"
                page, events = self.open_a11y(name, layout=mode)
                self.state(page, mode, "dark", "arrange", where)
                page.wait_for_timeout(300)
                problems, done = [], []
                for tid in POPOVER_TRIGGERS:
                    usable = page.evaluate("""(id) => { const b = document.getElementById(id);
                        return !!b && !b.disabled && !window.__hxA11y.hiddenWhy(b) && !b.closest('.top-pop, .hx-more-pop, [role="menu"]'); }""", tid)
                    if not usable:
                        continue
                    for key in (("Enter", "Space") if len(done) % 2 == 0 else ("Enter",)):
                        # as a keyboard user: the page gives Enter and Space to a control only when Tab was the last
                        # thing that moved the focus (after a click, Space plays), so Tab away and come back
                        page.evaluate("(id) => document.getElementById(id).focus()", tid)
                        page.keyboard.press("Tab")
                        page.wait_for_timeout(40)
                        base = page.evaluate("() => window.__hxA11y.shownCount()")
                        page.evaluate("(id) => document.getElementById(id).focus()", tid)
                        page.keyboard.press(key)
                        try:
                            page.wait_for_function(opened_js, arg=[tid, base], timeout=3000)
                        except Exception:
                            problems.append(f"#{tid}: {key} on the focused button opened nothing")
                            continue
                        page.wait_for_timeout(120)
                        page.keyboard.press("Escape")
                        try:
                            page.wait_for_function(closed_js, arg=[tid, base], timeout=3000)
                        except Exception:
                            left = page.evaluate("""([id, base]) => ({ expanded: document.getElementById(id).getAttribute('aria-expanded'), modal: HX.modalOpen(),
                                more: window.__hxA11y.shownCount() - base })""", [tid, base])
                            problems.append(f"#{tid}: Escape did not close what {key} opened: {left}")
                            page.keyboard.press("Escape")
                            page.mouse.click(4, page.viewport_size["height"] - 4)
                            page.wait_for_timeout(300)
                            continue
                        page.wait_for_timeout(60)
                        at = page.evaluate("() => { const e = document.activeElement; return e && e !== document.body ? window.__hxA11y.desc(e) : 'nothing'; }")
                        if not page.evaluate("(id) => document.activeElement === document.getElementById(id)", tid):
                            problems.append(f"#{tid}: after Escape the focus is on {at}, not back on the button ({key})")
                    done.append(tid)
                print(f"\n{where}: {len(done)} buttons opened with Enter (every other one with Space too), closed with Escape: {', '.join(done)}")
                self.assertGreaterEqual(len(done), 12 if mode == "advanced" else 4, f"{where}: only {done} were on screen to try")
                self.assertEqual(problems, [], f"{where}:\n" + "\n".join(problems))
                self.assertFalse(page.evaluate("HX.modalOpen()"), f"{where}: something is still open")
                self.assertEqual(events, [], f"{where}:\n" + "\n".join(events[:30]))
                page.context.close()


if __name__ == "__main__":
    unittest.main()
