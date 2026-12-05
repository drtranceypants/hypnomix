"""Keyboard accessibility checks for HypnoMix Studio:
- Every <button> in index.html has an accessible name (aria-label, title, or text) via HTMLParser.
- Top bar focus order follows visual order (viewTabs -> transport -> top-right) with no positive tabindex.
- .connect-pop input has a visible :focus / :focus-visible style.
- Every dialog / popover (Mixer colour popover, HX.dialog, #helpOverlay, .connect-pop) traps Tab/Shift+Tab,
  closes on Escape, restores focus to its trigger, and blocks page shortcuts via HX.modalOpen().
"""
from html.parser import HTMLParser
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
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=60, encoding="utf-8")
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
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=60, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out["a"], [True, True, False])     # value true wins (HX.confirm's OK) and the dialog closes
        self.assertEqual(out["b"], "go")                    # no value true: the primary button
        self.assertEqual(out["c"], ["pending", True])       # only Cancel and a dangerous button: Enter does nothing
        self.assertEqual(out["d"], "pending")               # an input method composing keeps its Enter
        self.assertEqual(out["e"], "pending")               # a check box: not a text box


APP_PRELUDE = r"""
var innerWidth = 1400, innerHeight = 900;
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
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=60, encoding="utf-8")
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
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=60, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertTrue(out["firstIsPath"])
        self.assertEqual(out["afterTab"], "Start")
        self.assertEqual(out["afterShiftTab"], "Connect")
        self.assertTrue(out["closed"])
        self.assertTrue(out["returned"])


if __name__ == "__main__":
    unittest.main()
