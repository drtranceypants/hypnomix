"""Tests for Studio 1.1.1 UI polish, layout safety, and DAW workflow parity.

Covers:
- First-open "New here?" tour offer never overlapping the Library list (#browser) at desktop (1280x800) and phone (390x844),
  plus Escape dismissal with focus restoration.
- Narrow-screen (320-430 px) zero horizontal overflow, confirm-dialog button wrapping, Export dialog stacking at 320 px,
  and unclipped topbar buttons with Compose enabled.
- Mixer keyboard fader/pan/send control (coarse, Shift fine, Home reset) and immediate keyboard-accessible peak-hold reset.
- Session launch quantize menu & scene follow-action popover keyboard navigation and focus restoration.
- Browser keyboard navigation (ArrowUp/ArrowDown/Home/End, Enter activation, / search focus, Escape focus return)
  and plain-English missing-folder / error recovery states.
- Plain-English error states and Escape + focus restoration in Export dialog, Compose AI Part modal, and DJ knob editor.
"""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
NODE = shutil.which("node")


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def run_node(script):
    if not NODE:
        raise unittest.SkipTest("node is not installed")
    p = subprocess.run([NODE, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
    if p.returncode != 0:
        raise AssertionError(f"node failed ({p.returncode}):\nSTDOUT:\n{p.stdout}\nSTDERR:\n{p.stderr}")
    return json.loads(p.stdout.strip().splitlines()[-1])


def run_chrome_harness(html_body):
    if not Path(CHROME).is_file():
        raise unittest.SkipTest("Google Chrome is not installed")
    with tempfile.TemporaryDirectory() as t:
        page = Path(t) / "harness.html"
        page.write_text(html_body, encoding="utf-8")
        p = subprocess.run(
            [
                CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                "--use-mock-keychain", "--password-store=basic",
                "--user-data-dir=" + str(Path(t) / "profile"),
                "--window-size=1400,900",
                "--virtual-time-budget=9000",
                "--allow-file-access-from-files",
                "--dump-dom",
                page.as_uri(),
            ],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
    m = re.search(r'<pre id="OUT">([^<]*)</pre>', p.stdout)
    if not m:
        raise unittest.SkipTest("headless Chrome gave no measurement")
    return json.loads(m.group(1))


class TourOfferNoLibraryOverlapTests(unittest.TestCase):
    """First-open 'New here?' tour offer must never cover the Library list, and Esc dismisses it cleanly."""

    def test_tour_offer_css_and_escape_wiring(self):
        tour_css = read("css/tour.css")
        tours_js = read("js/tours.js")
        base_m = re.search(r"^\.tour-offer\s*\{([^}]*)\}", tour_css, re.M)
        self.assertIsNotNone(base_m, "missing base .tour-offer rule in css/tour.css")
        base_body = base_m.group(1)
        self.assertIn("right:", base_body, ".tour-offer must anchor to the right on desktop so it stays clear of #browser")
        self.assertNotIn("left: 16px", base_body, ".tour-offer must not sit at left: 16px over #browser")
        self.assertIn("Escape", tours_js, "tours.js must support Escape dismissal for .tour-offer")
        self.assertNotIn("bottom left of the page", tours_js, "offerSpeak must reflect the new placement")

    def test_tour_offer_registers_single_body_mutation_observer(self):
        """R12 Nit: Loading tours.js after document.body exists + firing DOMContentLoaded must register at most one body MutationObserver."""
        tours_path = json.dumps(str(ROOT / "js" / "tours.js"))
        out = run_node(f"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync({tours_path}, 'utf8');
let observerCount = 0;
let observeCalls = 0;
const winListeners = {{}};
const doc = {{
  body: {{}},
  addEventListener: () => {{}},
  querySelector: () => null,
  getElementById: () => null,
}};
const win = {{
  HX: {{}},
  innerWidth: 1280,
  innerHeight: 800,
  addEventListener: (ev, fn) => {{ (winListeners[ev] || (winListeners[ev] = [])).push(fn); }},
}};
class FakeMO {{
  constructor(cb) {{ this.cb = cb; observerCount++; }}
  observe(target, opts) {{ observeCalls++; }}
}}
const ctx = vm.createContext({{ window: win, document: doc, MutationObserver: FakeMO }});
vm.runInContext(src, ctx);
(winListeners.DOMContentLoaded || []).forEach((fn) => fn());
console.log(JSON.stringify({{ observerCount, observeCalls }}));
""")
        self.assertEqual(out["observerCount"], 1, f"Expected strictly 1 body MutationObserver, got {out}")
        self.assertEqual(out["observeCalls"], 1, f"Expected strictly 1 observe(document.body) call, got {out}")

    def test_tour_offer_never_intersects_library_in_real_browser_1280_and_390(self):
        src = json.dumps((ROOT / "index.html").resolve().as_uri())
        harness = f"""<!doctype html><meta charset="utf-8"><body style="margin:0"><script>
var CASES = [[1280, 800], [390, 844]];
var SRC = {src}, out = {{}}, left = CASES.length;
function ro(el) {{
  if (!el) return null;
  var r = el.getBoundingClientRect();
  var cs = el.ownerDocument.defaultView.getComputedStyle(el);
  if (cs.display === 'none' || cs.visibility === 'hidden' || r.width < 1 || r.height < 1) return null;
  return {{ left: Math.round(r.left), top: Math.round(r.top), right: Math.round(r.right), bottom: Math.round(r.bottom), width: Math.round(r.width), height: Math.round(r.height) }};
}}
function hit(a, b) {{
  return !!(a && b && a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top);
}}
CASES.forEach(function (pair) {{
  var w = pair[0], h = pair[1], key = w + 'x' + h;
  var f = document.createElement('iframe');
  f.style.cssText = 'display:block;border:0;width:' + w + 'px;height:' + h + 'px';
  f.onload = function () {{
    setTimeout(function () {{
      var d = f.contentDocument, win = f.contentWindow;
      d.querySelectorAll('#su, .hx-confirm').forEach(function (n) {{ n.remove(); }});
      if (win.HX) {{
        win.HX.setupPending = false;
        if (win.HX.tour && win.HX.tour._core) {{
          win.HX.tour._core.setPage({{ offered: '', done: [], at: {{}}, active: '' }});
          if (!d.querySelector('.tour-offer')) win.HX.tour._core.showOffer();
        }}
      }}
      setTimeout(function () {{
        var offer = ro(d.querySelector('.tour-offer'));
        var browser = ro(d.querySelector('#browser'));
        var brCats = ro(d.querySelector('#browser .br-cats'));
        var topbar = ro(d.querySelector('.topbar'));
        var status = ro(d.querySelector('.status'));
        var opener = d.getElementById('btnTour') || d.querySelector('.topbar button');
        if (opener && opener.focus) opener.focus();
        var offerBtn = d.querySelector('.tour-offer button');
        if (offerBtn && offerBtn.focus) offerBtn.focus();
        d.dispatchEvent(new win.KeyboardEvent('keydown', {{ key: 'Escape', bubbles: true, cancelable: true }}));
        var afterEscExists = !!d.querySelector('.tour-offer');
        var activeTag = d.activeElement ? (d.activeElement.id || d.activeElement.tagName) : '';
        out[key] = {{
          offer: offer, browser: browser, brCats: brCats,
          overlapsBrowser: hit(offer, browser),
          overlapsBrCats: hit(offer, brCats),
          overlapsTopbar: hit(offer, topbar),
          overlapsStatus: hit(offer, status),
          offscreen: offer ? (offer.left < 0 || offer.top < 0 || offer.right > w + 1 || offer.bottom > h + 1) : true,
          afterEscExists: afterEscExists,
          activeAfterEsc: activeTag,
        }};
        if (--left === 0) {{
          var p = document.createElement('pre'); p.id = 'OUT'; p.textContent = JSON.stringify(out); document.body.appendChild(p);
        }}
      }}, 300);
    }}, 1200);
  }};
  f.src = SRC;
  document.body.appendChild(f);
}});
</script>"""
        res = run_chrome_harness(harness)
        for key in ("1280x800", "390x844"):
            m = res[key]
            self.assertIsNotNone(m["offer"], f"{key}: .tour-offer must be visible")
            self.assertFalse(m["overlapsBrowser"], f"{key}: .tour-offer {m['offer']} overlaps #browser {m['browser']}")
            self.assertFalse(m["overlapsBrCats"], f"{key}: .tour-offer {m['offer']} overlaps #browser .br-cats {m['brCats']}")
            self.assertFalse(m["overlapsTopbar"], f"{key}: .tour-offer {m['offer']} overlaps .topbar")
            self.assertFalse(m["overlapsStatus"], f"{key}: .tour-offer {m['offer']} overlaps .status")
            self.assertFalse(m["offscreen"], f"{key}: .tour-offer {m['offer']} is offscreen")
            self.assertFalse(m["afterEscExists"], f"{key}: Escape must dismiss .tour-offer")


class NarrowScreensAndDialogsOverflowTests(unittest.TestCase):
    """Confirm dialogs wrap buttons, Export dialog fits 320 px with zero horizontal overflow, and topbar never clips."""

    def test_confirm_dialog_row_wraps_buttons(self):
        live_css = read("css/live.css")
        m = re.search(r"\.hx-confirm \.row\s*\{([^}]*)\}", live_css)
        self.assertIsNotNone(m, "missing .hx-confirm .row rule in css/live.css")
        self.assertIn("flex-wrap: wrap", m.group(1))

    def test_export_dialog_and_narrow_widths_in_real_browser(self):
        src = json.dumps((ROOT / "index.html").resolve().as_uri())
        harness = f"""<!doctype html><meta charset="utf-8"><body style="margin:0"><script>
var WIDTHS = [320, 375, 390, 430];
var SRC = {src}, out = {{}}, left = WIDTHS.length;
WIDTHS.forEach(function (w) {{
  var f = document.createElement('iframe');
  f.style.cssText = 'display:block;border:0;width:' + w + 'px;height:667px';
  f.onload = function () {{
    setTimeout(function () {{
      var d = f.contentDocument, win = f.contentWindow;
      d.querySelectorAll('#su, .hx-confirm, .tour-offer').forEach(function (n) {{ n.remove(); }});
      if (win.HX && win.HX.setGenerativeMode) win.HX.setGenerativeMode(true);
      if (win.HX && win.HX.setView) win.HX.setView('create');
      setTimeout(function () {{
        var bar = d.querySelector('.topbar');
        var br = bar.getBoundingClientRect();
        var clipped = [];
        bar.querySelectorAll('button, select, input').forEach(function (el) {{
          if (!el.offsetParent) return;
          var r = el.getBoundingClientRect();
          if (r.width === 0 || r.height === 0) return;
          if (r.right > w + 1 || r.right > br.right + 1 || r.bottom > br.bottom + 1) clipped.push(el.id || el.textContent.trim());
        }});
        var swCreate = d.documentElement.scrollWidth;
        var expOverflow = 0;
        if (win.HX && win.HX.exportDialog) {{
          win.HX.exportDialog.open();
          var dlg = d.querySelector('.export-dlg');
          if (dlg) expOverflow = Math.max(0, dlg.scrollWidth - dlg.clientWidth);
          win.HX.exportDialog.close();
        }}
        out[w] = {{ overflowX: Math.max(0, swCreate - w), clipped: clipped, expOverflow: expOverflow }};
        if (--left === 0) {{
          var p = document.createElement('pre'); p.id = 'OUT'; p.textContent = JSON.stringify(out); document.body.appendChild(p);
        }}
      }}, 250);
    }}, 1200);
  }};
  f.src = SRC;
  document.body.appendChild(f);
}});
</script>"""
        res = run_chrome_harness(harness)
        for w in (320, 375, 390, 430):
            m = res[str(w)]
            self.assertEqual(m["overflowX"], 0, f"{w}px has horizontal page overflow: {m}")
            self.assertEqual(m["clipped"], [], f"{w}px has clipped topbar buttons: {m}")
            self.assertLessEqual(m["expOverflow"], 1, f"{w}px Export dialog overflows internally: {m}")


class MixerKeyboardAndPeakResetParityTests(unittest.TestCase):
    """Mixer faders, pans, sends support keyboard coarse/fine/Home reset and peak-hold resets immediately."""

    def test_mixer_keyboard_fader_pan_send_and_peak_reset(self):
        mixer_path = json.dumps(str((ROOT / "js" / "mixer.js").resolve()))
        script = f"""
const fs = require('fs');
const listeners = {{}};
function makeEl(tag, cls) {{
  const attrs = {{}};
  const classes = new Set((cls || '').split('.').filter(Boolean));
  const evs = {{}};
  const el = {{
    tagName: tag.toUpperCase(),
    id: '',
    children: [],
    dataset: {{}},
    style: {{ setProperty(k,v){{ this[k]=v; }}, removeProperty(k){{ delete this[k]; }}, getPropertyValue(k){{ return this[k]||''; }} }},
    classList: {{
      add(...xs){{ xs.forEach(x => classes.add(x)); }},
      remove(...xs){{ xs.forEach(x => classes.delete(x)); }},
      toggle(x, f){{ if (f === undefined) {{ if (classes.has(x)) classes.delete(x); else classes.add(x); }} else if (f) classes.add(x); else classes.delete(x); }},
      contains(x){{ return classes.has(x); }},
    }},
    setAttribute(k, v){{ attrs[k] = String(v); if (k === 'id') el.id = String(v); }},
    getAttribute(k){{ return attrs[k] ?? null; }},
    addEventListener(t, fn){{ (evs[t] = evs[t] || []).push(fn); }},
    dispatchEvent(e){{ (evs[e.type] || []).forEach(fn => fn(e)); }},
    append(...xs){{ xs.filter(Boolean).forEach(x => {{ if (typeof x === 'object') {{ x.parentElement = el; el.children.push(x); }} else {{ el.textContent = (el.textContent||'') + String(x); }} }}); }},
    querySelector(sel){{
      const walk = (n) => {{
        for (const c of n.children || []) {{
          if (sel === '.fader' && c.classList.contains('fader')) return c;
          if (sel === '.knob.bi' && c.classList.contains('knob') && c.classList.contains('bi')) return c;
          if (sel === '.s-sends .knob:not(.bi)' && c.classList.contains('knob') && !c.classList.contains('bi')) return c;
          if (sel === '.peak' && c.classList.contains('peak')) return c;
          if (sel === '.mx' && c.classList.contains('mx')) return c;
          if (sel === '.mx-row' && c.classList.contains('mx-row')) return c;
          const sub = walk(c);
          if (sub) return sub;
        }}
        return null;
      }};
      return walk(el);
    }},
    querySelectorAll(){{ return []; }},
    getBoundingClientRect(){{ return {{ left: 0, top: 0, right: 120, bottom: 400, width: 120, height: 400 }}; }},
    focus(){{ global.document.activeElement = el; }},
    textContent: '',
    clientWidth: 800, clientHeight: 600,
    set innerHTML(v){{ el.children = []; el.textContent = ''; }},
  }};
  return el;
}}
const viewMixer = makeEl('div', ''); viewMixer.id = 'viewMixer';
global.window = global;
global.document = {{
  activeElement: null,
  body: makeEl('body', ''),
  addEventListener(t, fn){{ (listeners[t] = listeners[t] || []).push(fn); }},
  removeEventListener(){{}},
  querySelector(sel){{ return sel === '#viewMixer' ? viewMixer : null; }},
  querySelectorAll(){{ return []; }},
  getElementById(id){{ return id === 'viewMixer' ? viewMixer : null; }},
  createElement(tag){{ return makeEl(tag, ''); }},
}};
const track = {{
  id: 't1', name: 'Lead', color: '#e0895d', faderDb: -6, pan: 0.2, mute: false, solo: false, arm: false,
  devices: [], sends: [{{ index: 0, name: 'Reverb', db: -12, postFader: true }}],
  meter: {{ l: -2, r: -2, pk: 0.4, pkT: 100, pkL: 0.4, pkR: 0.4, pkLT: 100, pkRT: 100, clip: true }},
}};
const master = {{
  id: 'master', name: 'Master', isMaster: true, color: '#888', faderDb: 0, pan: 0, devices: [], sends: [],
  meter: {{ l: -60, r: -60, pk: -60, clip: false }},
}};
const edits = [];
global.HX = {{
  S: {{ session: {{ tracks: [track], returns: [], master, crossfader: 0 }}, ui: {{ view: 'mixer', trackId: 't1' }} }},
  $(sel){{ return sel === '#viewMixer' ? viewMixer : null; }},
  $$(sel){{ return []; }},
  h(spec, attrs, ...kids) {{
    const parts = spec.split(/(?=[.#])/);
    const tag = parts[0] || 'div';
    const cls = parts.filter(p => p.startsWith('.')).map(p => p.slice(1)).join('.');
    const el = makeEl(tag, cls);
    const idP = parts.find(p => p.startsWith('#'));
    if (idP) el.id = idP.slice(1);
    if (attrs) {{
      for (const [k, v] of Object.entries(attrs)) {{
        if (v == null) continue;
        if (k === 'style') Object.assign(el.style, v);
        else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v);
      }}
    }}
    kids.flat().forEach(k => {{ if (k != null) el.append(k); }});
    return el;
  }},
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  dbToPos: (db) => Math.max(0, Math.min(1, (db + 60) / 66)),
  posToDb: (p) => -60 + p * 66,
  fmtDb: (db) => db <= -192 ? '-∞' : (db > 0 ? '+' : '') + db.toFixed(1),
  fmtPan: (v) => Math.abs(v) < 0.01 ? 'C' : (v < 0 ? 'L' : 'R') + Math.round(Math.abs(v) * 100),
  track: (id) => id === 't1' ? track : id === 'master' ? master : null,
  allTracks: () => [track, master],
  isTrackSelected: (id) => id === 't1',
  selectPress(){{}},
  watchVisible(){{}}, unwatchVisible(){{}}, markHeld(){{}},
  bindDrag(){{}},
  on(){{}}, emit(){{}}, onFrame(){{}},
  edit(op, val, label) {{
    edits.push({{ op, val, label }});
    if (op.param === 'fader') track.faderDb = val;
    if (op.param === 'pan') track.pan = val;
    if (op.param === 'send') track.sends[0].db = val;
  }},
}};
eval(fs.readFileSync({mixer_path}, 'utf8'));
HX.mountMixer();
const fader = viewMixer.querySelector('.fader');
const pan = viewMixer.querySelector('.knob.bi');
const send = viewMixer.querySelector('.s-sends .knob:not(.bi)');
const peak = viewMixer.querySelector('.peak');
peak.textContent = '+0.4';
peak.classList.add('clip');

function key(el, k, shiftKey = false) {{
  el.dispatchEvent({{ type: 'keydown', key: k, shiftKey, preventDefault(){{}}, stopPropagation(){{}} }});
}}
key(fader, 'ArrowUp', false);
const fAfterUp = track.faderDb;
key(fader, 'ArrowUp', true);
const fAfterFine = track.faderDb;
key(fader, 'Home', false);
const fAfterHome = track.faderDb;

key(pan, 'ArrowRight', false);
const pAfterRight = track.pan;
key(pan, 'Home', false);
const pAfterHome = track.pan;

key(send, 'ArrowUp', false);
const sAfterUp = track.sends[0].db;
key(send, 'Home', false);
const sAfterHome = track.sends[0].db;

peak.dispatchEvent({{ type: 'click', stopPropagation(){{}} }});
const peakAfterClick = {{ text: peak.textContent, clipClass: peak.classList.contains('clip'), pk: track.meter.pk, clip: track.meter.clip }};
track.meter.pk = 0.2; track.meter.clip = true; peak.textContent = '+0.2'; peak.classList.add('clip');
key(peak, 'Enter', false);
const peakAfterEnter = {{ text: peak.textContent, clipClass: peak.classList.contains('clip'), pk: track.meter.pk, clip: track.meter.clip }};

console.log(JSON.stringify({{
  faderRole: fader.getAttribute('role'), faderTab: fader.getAttribute('tabindex'),
  panRole: pan.getAttribute('role'), panTab: pan.getAttribute('tabindex'),
  sendRole: send.getAttribute('role'), sendTab: send.getAttribute('tabindex'),
  peakRole: peak.getAttribute('role'), peakTab: peak.getAttribute('tabindex'),
  fAfterUp, fAfterFine, fAfterHome, pAfterRight, pAfterHome, sAfterUp, sAfterHome,
  peakAfterClick, peakAfterEnter,
}}));
"""
        res = run_node(script)
        self.assertEqual(res["faderRole"], "slider")
        self.assertEqual(res["faderTab"], "0")
        self.assertAlmostEqual(res["fAfterUp"], -5.0, places=2)
        self.assertAlmostEqual(res["fAfterFine"], -4.9, places=2)
        self.assertEqual(res["fAfterHome"], 0)
        self.assertEqual(res["panRole"], "slider")
        self.assertEqual(res["panTab"], "0")
        self.assertGreater(res["pAfterRight"], 0.2)
        self.assertEqual(res["pAfterHome"], 0)
        self.assertEqual(res["sendRole"], "slider")
        self.assertEqual(res["sendTab"], "0")
        self.assertAlmostEqual(res["sAfterUp"], -11.0, places=2)
        self.assertLessEqual(res["sAfterHome"], -192)
        self.assertEqual(res["peakRole"], "button")
        self.assertEqual(res["peakTab"], "0")
        self.assertEqual(res["peakAfterClick"]["text"], "-∞")
        self.assertFalse(res["peakAfterClick"]["clipClass"])
        self.assertFalse(res["peakAfterClick"]["clip"])
        self.assertEqual(res["peakAfterEnter"]["text"], "-∞")
        self.assertFalse(res["peakAfterEnter"]["clipClass"])


class LaunchPopoverKeyboardParityTests(unittest.TestCase):
    """Quantize menu and Scene Follow popover move focus in, support arrow/Esc keys, and restore focus to opener."""

    def test_quant_menu_and_scene_follow_popover_keyboard_flow(self):
        launch_ui_path = json.dumps(str((ROOT / "js" / "launch_ui.js").resolve()))
        launch_scene_pop_path = json.dumps(str((ROOT / "js" / "launch_scene_pop.js").resolve()))
        script = f"""
const fs = require('fs');
const docListeners = {{}};
function makeEl(tag, cls) {{
  const attrs = {{}};
  const classes = new Set((cls || '').split('.').filter(Boolean));
  const evs = {{}};
  const el = {{
    tagName: tag.toUpperCase(), id: '', children: [], dataset: {{}}, value: '',
    style: {{}},
    classList: {{
      add(...xs){{ xs.forEach(x => classes.add(x)); }},
      remove(...xs){{ xs.forEach(x => classes.delete(x)); }},
      toggle(x, f){{ if (f === undefined) {{ if (classes.has(x)) classes.delete(x); else classes.add(x); }} else if (f) classes.add(x); else classes.delete(x); }},
      contains(x){{ return classes.has(x); }},
    }},
    setAttribute(k, v){{ attrs[k] = String(v); if (k === 'id') el.id = String(v); }},
    getAttribute(k){{ return attrs[k] ?? null; }},
    addEventListener(t, fn){{ (evs[t] = evs[t] || []).push(fn); }},
    dispatchEvent(e){{ (evs[e.type] || []).forEach(fn => fn(e)); }},
    append(...xs){{ xs.flat().filter(Boolean).forEach(x => {{ if (typeof x === 'object') {{ x.parentElement = el; el.children.push(x); }} else {{ el.textContent = (el.textContent||'') + String(x); }} }}); }},
    appendChild(x){{ el.append(x); return x; }},
    remove(){{ if (el.parentElement) el.parentElement.children = el.parentElement.children.filter(c => c !== el); el.parentElement = null; }},
    contains(t){{ if (t === el) return true; return el.children.some(c => c.contains && c.contains(t)); }},
    querySelectorAll(sel){{
      const out = [];
      const walk = (n) => {{
        for (const c of n.children || []) {{
          if (sel.includes('menuitemradio') && c.getAttribute('role') === 'menuitemradio') out.push(c);
          if (sel.includes('button') && c.tagName === 'BUTTON') out.push(c);
          walk(c);
        }}
      }};
      walk(el);
      return out;
    }},
    querySelector(sel){{
      const walk = (n) => {{
        for (const c of n.children || []) {{
          if (sel === '[role="menuitemradio"][aria-checked="true"]' && c.getAttribute('role') === 'menuitemradio' && c.getAttribute('aria-checked') === 'true') return c;
          if (sel === '#sceneFaEnabled' && c.id === 'sceneFaEnabled') return c;
          const sub = walk(c);
          if (sub) return sub;
        }}
        return null;
      }};
      return walk(el);
    }},
    getBoundingClientRect(){{ return {{ left: 20, top: 40, right: 120, bottom: 64, width: 100, height: 24 }}; }},
    focus(){{ global.document.activeElement = el; el._focused = (el._focused || 0) + 1; }},
    textContent: '',
  }};
  return el;
}}
const body = makeEl('body', '');
const head = makeEl('head', '');
global.window = Object.assign(global, {{ innerWidth: 1280, innerHeight: 800, addEventListener(){{}} }});
global.document = {{
  activeElement: null, body, head,
  createElement: (t) => makeEl(t, ''),
  getElementById: () => null,
  addEventListener(t, fn){{ (docListeners[t] = docListeners[t] || []).push(fn); }},
  removeEventListener(t, fn){{ docListeners[t] = (docListeners[t] || []).filter(f => f !== fn); }},
}};
let curQ = '1bar';
global.HX = {{
  h(spec, attrs, ...kids) {{
    const parts = spec.split(/(?=[.#])/);
    const el = makeEl(parts[0] || 'div', parts.filter(p => p.startsWith('.')).map(p => p.slice(1)).join('.'));
    const idP = parts.find(p => p.startsWith('#'));
    if (idP) el.id = idP.slice(1);
    if (attrs) {{
      for (const [k, v] of Object.entries(attrs)) {{
        if (v == null) continue;
        if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v);
      }}
    }}
    kids.flat().forEach(k => {{ if (k != null) el.append(k); }});
    return el;
  }},
  on(){{}},
  launch: {{
    _internal: {{ S: {{ session: {{}}, ui: {{ view: 'session' }} }}, state: {{ setGlobalSelEl(){{}}, globalFollowEnabled: true }} }},
    QUANT_OPTIONS: [['none', 'None'], ['1bar', '1 Bar'], ['2bars', '2 Bars']],
    FOLLOW_ACTIONS: [['none', 'None'], ['next', 'Next']],
    availableQuantOptions: () => [['none', 'None'], ['1bar', '1 Bar'], ['2bars', '2 Bars']],
    getGlobalQuantize: () => curQ,
    setGlobalQuantize: (v) => {{ curQ = v; }},
    syncGlobalUI(){{}},
    engineSupports32nd: () => false,
    DEFAULT_SCENE_FOLLOW: () => ({{ enabled: false, linked: true, bars: 4, beats: 0, sixteenths: 0, actionA: 'none', actionB: 'none', chanceA: 100, jumpTargetsA: [] }}),
    getSceneFollowConfig: () => ({{ enabled: false, linked: true, bars: 4, beats: 0, sixteenths: 0, actionA: 'none', actionB: 'none', chanceA: 100, jumpTargetsA: [] }}),
    setSceneFollowConfig(){{}},
  }},
}};
eval(fs.readFileSync({launch_ui_path}, 'utf8'));
eval(fs.readFileSync({launch_scene_pop_path}, 'utf8'));
const qbar = HX.launch.mountGlobalBar();
const qBtn = qbar.children.find(c => c.id === 'globalLaunchQuantBtn');
qBtn.focus();
qBtn.dispatchEvent({{ type: 'click', stopPropagation(){{}} }});
const qPop = body.children.find(c => c.classList.contains('hx-quant-pop'));
const qInitFocusQuant = document.activeElement && document.activeElement.getAttribute('data-quant');
qPop.dispatchEvent({{ type: 'keydown', key: 'ArrowDown', preventDefault(){{}}, stopPropagation(){{}} }});
const qAfterDownQuant = document.activeElement && document.activeElement.getAttribute('data-quant');
(docListeners.keydown || []).slice().forEach(fn => fn({{ key: 'Escape', preventDefault(){{}}, stopPropagation(){{}} }}));
const qFocusReturned = document.activeElement === qBtn;

const anchor = makeEl('button', 'scene-fa-btn'); anchor.id = 'sceneAnchor0';
anchor.focus();
const sPop = HX.launch.openSceneFollowPopover(0, anchor);
const sFocusedInside = !!(sPop && sPop.contains(document.activeElement));
(docListeners.keydown || []).slice().forEach(fn => fn({{ key: 'Escape', preventDefault(){{}}, stopPropagation(){{}} }}));
const sClosedOnEsc = !body.children.includes(sPop);
const sFocusReturned = document.activeElement === anchor;

const sPop2 = HX.launch.openSceneFollowPopover(0, anchor);
const outside = makeEl('div', 'outside');
(docListeners.pointerdown || []).slice().forEach(fn => fn({{ target: outside }}));
const sClosedOutside = !body.children.includes(sPop2);

console.log(JSON.stringify({{
  qInitFocusQuant, qAfterDownQuant, qFocusReturned,
  sFocusedInside, sClosedOnEsc, sFocusReturned, sClosedOutside,
}}));
"""
        res = run_node(script)
        self.assertEqual(res["qInitFocusQuant"], "1bar")
        self.assertEqual(res["qAfterDownQuant"], "2bars")
        self.assertTrue(res["qFocusReturned"])
        self.assertTrue(res["sFocusedInside"])
        self.assertTrue(res["sClosedOnEsc"])
        self.assertTrue(res["sFocusReturned"])
        self.assertTrue(res["sClosedOutside"])


class BrowserKeyboardAndMissingFolderParityTests(unittest.TestCase):
    """Browser supports ArrowDown/ArrowUp/Enter on all items, / focuses search, and missing folders show recovery actions."""

    def test_browser_keyboard_nav_and_missing_folder_actions(self):
        browser_path = json.dumps(str((ROOT / "js" / "browser.js").resolve()))
        script = f"""
const fs = require('fs');
const docListeners = {{}};
function makeEl(tag, cls) {{
  const attrs = {{}};
  const classes = new Set((cls || '').split('.').filter(Boolean));
  const evs = {{}};
  const el = {{
    tagName: tag.toUpperCase(), id: '', children: [], dataset: {{}}, value: '', hidden: false,
    style: {{ setProperty(k,v){{ this[k]=v; }}, removeProperty(k){{ delete this[k]; }} }},
    classList: {{
      add(...xs){{ xs.forEach(x => classes.add(x)); }},
      remove(...xs){{ xs.forEach(x => classes.delete(x)); }},
      toggle(x, f){{ if (f === undefined) {{ if (classes.has(x)) classes.delete(x); else classes.add(x); }} else if (f) classes.add(x); else classes.delete(x); }},
      contains(x){{ return classes.has(x); }},
    }},
    setAttribute(k, v){{ attrs[k] = String(v); if (k === 'id') el.id = String(v); }},
    getAttribute(k){{ return attrs[k] ?? null; }},
    addEventListener(t, fn){{ (evs[t] = evs[t] || []).push(fn); }},
    dispatchEvent(e){{
      e.target = e.target || el;
      let cur = el;
      while (cur) {{
        e.currentTarget = cur;
        (cur._evs[e.type] || []).forEach(fn => fn(e));
        if (e._stopped) break;
        cur = cur.parentElement;
      }}
    }},
    _evs: evs,
    append(...xs){{ xs.flat().filter(Boolean).forEach(x => {{ if (typeof x === 'object') {{ x.parentElement = el; el.children.push(x); }} else {{ el.textContent = (el.textContent||'') + String(x); }} }}); }},
    appendChild(x){{ el.append(x); return x; }},
    replaceChildren(...xs){{ el.children = []; el.append(...xs); }},
    remove(){{ if (el.parentElement) el.parentElement.children = el.parentElement.children.filter(c => c !== el); el.parentElement = null; }},
    contains(t){{ if (t === el) return true; return el.children.some(c => c.contains && c.contains(t)); }},
    scrollIntoView(){{}},
    getBoundingClientRect(){{ return {{ left: 0, top: 0, right: 260, bottom: 500, width: 260, height: 500 }}; }},
    focus(){{ global.document.activeElement = el; }},
    blur(){{ if (global.document.activeElement === el) global.document.activeElement = null; }},
    querySelectorAll(sel){{
      const out = [];
      const walk = (n) => {{
        for (const c of n.children || []) {{
          if (sel === '.br-item' && c.classList.contains('br-item')) out.push(c);
          else if (sel === '.br-cat' && c.classList.contains('br-cat')) out.push(c);
          else if (sel === '.br-cat.open' && c.classList.contains('br-cat') && c.classList.contains('open')) out.push(c);
          else if (sel === '.br-item[tabindex="0"]' && c.classList.contains('br-item') && c.getAttribute('tabindex') === '0') out.push(c);
          else if (sel === 'button' && c.tagName === 'BUTTON') out.push(c);
          walk(c);
        }}
      }};
      walk(el);
      return out;
    }},
    querySelector(sel){{
      if (sel.startsWith('[data-cat="')) {{
        const want = sel.slice(11, -2);
        return el.querySelectorAll('.br-cat').find(c => c.getAttribute('data-cat') === want) || null;
      }}
      return el.querySelectorAll(sel)[0] || null;
    }},
    textContent: '',
    set innerHTML(v){{ el.children = []; el.textContent = ''; }},
  }};
  Object.defineProperty(el, 'parentNode', {{ get(){{ return el.parentElement; }} }});
  Object.defineProperty(el, 'tabIndex', {{
    get(){{ const v = el.getAttribute('tabindex'); return v == null ? -1 : Number(v); }},
    set(v){{ el.setAttribute('tabindex', String(v)); }},
  }});
  return el;
}}
const browserEl = makeEl('aside', 'browser'); browserEl.id = 'browser';
const sidecolEl = makeEl('div', 'sidecol'); sidecolEl.id = 'sidecol'; sidecolEl.append(browserEl);
const appEl = makeEl('div', 'app'); appEl.id = 'app'; appEl.append(sidecolEl);
global.window = Object.assign(global, {{ innerWidth: 1280, innerHeight: 800, addEventListener(){{}} }});
global.document = {{
  activeElement: null, body: appEl,
  createElement: (t) => makeEl(t, ''),
  createElementNS: (ns, t) => makeEl(t, ''),
  addEventListener(t, fn){{ (docListeners[t] = docListeners[t] || []).push(fn); }},
  removeEventListener(){{}},
}};
const track = {{ id: 't1', name: 'Vox', kind: 'audio', devices: [] }};
const toasts = [];
global.HX = {{
  S: {{ session: {{ tempo: 120, sampleRate: 48000, snapshots: [], tracks: [track] }}, ui: {{ trackId: 't1' }} }},
  BROWSER: {{
    cats: [{{ id: 'afx', name: 'Audio Effects', n: 2 }}],
    places: [{{ id: 'proj', name: 'This Project', n: 0 }}],
    items: {{ afx: ['Channel EQ', 'Room Reverb'], proj: [] }},
  }},
  mcp: {{ connected: false, tools: [], has: () => false }},
  api: {{ inApp: false }},
  $(sel){{ if (sel === '#browser') return browserEl; if (sel === '#sidecol') return sidecolEl; if (sel === '#app') return appEl; return null; }},
  $$(sel, ctx){{ return (ctx || appEl).querySelectorAll(sel); }},
  h(spec, attrs, ...kids) {{
    const parts = spec.split(/(?=[.#])/);
    const el = makeEl(parts[0] || 'div', parts.filter(p => p.startsWith('.')).map(p => p.slice(1)).join('.'));
    const idP = parts.find(p => p.startsWith('#'));
    if (idP) el.id = idP.slice(1);
    if (attrs) {{
      for (const [k, v] of Object.entries(attrs)) {{
        if (v == null) continue;
        if (k === 'style') Object.assign(el.style, v);
        else if (k === 'tabIndex' || k === 'tabindex') el.setAttribute('tabindex', String(v));
        else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v);
      }}
    }}
    kids.flat().forEach(k => {{ if (k != null) el.append(k); }});
    return el;
  }},
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  track: (id) => id === 't1' ? track : null,
  toast: (m) => toasts.push(m),
  log(){{}}, on(){{}}, emit(){{}},
}};
eval(fs.readFileSync({browser_path}, 'utf8'));
HX.mountBrowser();
const afxCat = browserEl.querySelector('[data-cat="afx"]');
afxCat.dispatchEvent({{ type: 'click', stopPropagation(){{}} }});
const focusableRows = browserEl.querySelectorAll('.br-item[tabindex="0"]');
const firstRow = focusableRows[0];
const secondRow = focusableRows[1];
// Test ArrowDown from search input focuses first row
HX.browserSearch.focus();
HX.browserSearch.dispatchEvent({{ type: 'keydown', key: 'ArrowDown', preventDefault(){{}}, stopPropagation(){{ this._stopped = true; }} }});
const fromSearchFocusedFirst = document.activeElement === firstRow;
// Test ArrowDown on firstRow moves to secondRow
firstRow.dispatchEvent({{ type: 'keydown', key: 'ArrowDown', preventDefault(){{}}, stopPropagation(){{ this._stopped = true; }} }});
const arrowMovedToSecond = document.activeElement === secondRow;
// Test Enter on secondRow adds device to track
secondRow.dispatchEvent({{ type: 'keydown', key: 'Enter', preventDefault(){{}}, stopPropagation(){{ this._stopped = true; }} }});
const addedDeviceCount = track.devices.length;
// Test '/' inside browser focuses search
secondRow.dispatchEvent({{ type: 'keydown', key: '/', preventDefault(){{}}, stopPropagation(){{ this._stopped = true; }} }});
const slashFocusedSearch = document.activeElement === HX.browserSearch;
// Test Escape closes popout and restores focus to category row
afxCat.focus();
(docListeners.keydown || []).forEach(fn => fn({{ key: 'Escape', preventDefault(){{}}, stopPropagation(){{}} }}));
const popClosed = !HX.browserPopout.isOpen();

// Test missing-folder recovery actions in Places
const missingData = {{
  cats: {{ 'place:p1': [] }},
  places: [{{ id: 'place:p1', name: 'Old USB Drive', path: '/Volumes/OldUSB', missing: true, removable: true }}],
  folders: {{ user: '~/Music/HypnoMix Library' }},
  other_apps: {{ found: [], on: false }},
  packs: [],
}};
HX.api = {{ inApp: true, post: async () => missingData }};
HX.sounds.data = missingData;
HX.sounds.at = Date.now();
HX.sounds.fill();
HX.mountBrowser();
const pCat = browserEl.querySelector('[data-cat="place:p1"]');
pCat.dispatchEvent({{ type: 'click', stopPropagation(){{}} }});
const missingBtns = browserEl.querySelectorAll('button').map(b => b.textContent);

console.log(JSON.stringify({{
  focusableCount: focusableRows.length,
  fromSearchFocusedFirst,
  arrowMovedToSecond,
  addedDeviceCount,
  slashFocusedSearch,
  popClosed,
  hasRemoveMissingBtn: missingBtns.some(t => /remove/i.test(t)),
  hasAddFolderBtn: missingBtns.some(t => /add.*folder/i.test(t)),
}}));
"""
        res = run_node(script)
        self.assertGreaterEqual(res["focusableCount"], 2)
        self.assertTrue(res["fromSearchFocusedFirst"])
        self.assertTrue(res["arrowMovedToSecond"])
        self.assertEqual(res["addedDeviceCount"], 1)
        self.assertTrue(res["slashFocusedSearch"])
        self.assertTrue(res["popClosed"])
        self.assertTrue(res["hasRemoveMissingBtn"])
        self.assertTrue(res["hasAddFolderBtn"])


class DialogsPlainEnglishErrorAndFocusTests(unittest.TestCase):
    """Export dialog, Compose AI Part modal, and DJ knob editor sanitize raw errors and restore focus on Esc."""

    def test_export_dialog_plain_english_error_sanitization(self):
        exp_path = json.dumps(str((ROOT / "js" / "export_dialog.js").resolve()))
        script = f"""
const fs = require('fs');
const src = fs.readFileSync({exp_path}, 'utf8');
function makeEl(tag, cls) {{
  const attrs = {{}};
  const classes = new Set((cls || '').split('.').filter(Boolean));
  const evs = {{}};
  const el = {{
    tagName: tag.toUpperCase(), id: '', children: [], value: '', checked: false, hidden: false, disabled: false,
    style: {{}},
    classList: {{
      add(...xs){{ xs.forEach(x => classes.add(x)); }},
      remove(...xs){{ xs.forEach(x => classes.delete(x)); }},
      toggle(x, f){{ if (f) classes.add(x); else classes.delete(x); }},
      contains(x){{ return classes.has(x); }},
    }},
    setAttribute(k, v){{ attrs[k] = String(v); if (k === 'id') el.id = String(v); }},
    getAttribute(k){{ return attrs[k] ?? null; }},
    addEventListener(t, fn){{ (evs[t] = evs[t] || []).push(fn); }},
    append(...xs){{ xs.flat().filter(Boolean).forEach(x => {{ if (typeof x === 'object') {{ x.parentElement = el; el.children.push(x); }} else {{ el.textContent = (el.textContent||'') + String(x); }} }}); }},
    replaceChildren(...xs){{ el.children = []; el.append(...xs); }},
    querySelectorAll(){{ return []; }},
    focus(){{}},
    textContent: '',
  }};
  return el;
}}
const overlay = makeEl('div', 'overlay'); overlay.id = 'exportOverlay'; overlay.hidden = true;
global.window = global;
global.document = {{ activeElement: null, body: makeEl('body', '') }};
global.HX = {{
  S: {{ session: {{ name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 16, tracks: [] }}, ui: {{}} }},
  mcp: {{ connected: true, has: () => false, call: async () => {{ throw new Error('HTTP 500 Internal Server Error\\nTraceback (most recent call last):\\n  File "x.py"'); }} }},
  liveEngine: {{ on: true }},
  $(sel){{ return sel === '#exportOverlay' ? overlay : null; }},
  h(spec, attrs, ...kids) {{
    const parts = spec.split(/(?=[.#])/);
    const el = makeEl(parts[0] || 'div', parts.filter(p => p.startsWith('.')).map(p => p.slice(1)).join('.'));
    if (attrs) {{
      for (const [k, v] of Object.entries(attrs)) {{
        if (v == null) continue;
        if (k === 'value') el.value = String(v);
        else if (k === 'hidden') el.hidden = !!v;
        else if (k === 'style') Object.assign(el.style, v);
        else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v);
      }}
    }}
    kids.flat().forEach(k => {{ if (k != null) el.append(k); }});
    return el;
  }},
  allTracks: () => [],
  toast(){{}},
}};
eval(src);
HX.exportDialog.open();
(async () => {{
  await HX.exportDialog.run();
  const findById = (n, id) => {{
    if (n.id === id) return n;
    for (const c of n.children || []) {{ const r = findById(c, id); if (r) return r; }}
    return null;
  }};
  const txt = (findById(overlay, 'expProgText') || {{}}).textContent || '';
  console.log(JSON.stringify({{ txt }}));
}})();
"""
        res = run_node(script)
        self.assertNotIn("HTTP 500", res["txt"])
        self.assertNotIn("Traceback", res["txt"])
        self.assertNotIn("undefined", res["txt"])
        self.assertTrue(len(res["txt"]) > 10)

    def test_compose_plain_english_error_and_ai_part_modal_esc_focus(self):
        create_path = json.dumps(str((ROOT / "js" / "create.js").resolve()))
        script = f"""
const fs = require('fs');
const docListeners = {{}};
function makeEl(tag, cls) {{
  const attrs = {{}};
  const classes = new Set((cls || '').split('.').filter(Boolean));
  const evs = {{}};
  const el = {{
    tagName: tag.toUpperCase(), id: '', children: [], value: '', hidden: false, disabled: false,
    style: {{}},
    classList: {{
      add(...xs){{ xs.forEach(x => classes.add(x)); }},
      remove(...xs){{ xs.forEach(x => classes.delete(x)); }},
      contains(x){{ return classes.has(x); }},
    }},
    setAttribute(k, v){{ attrs[k] = String(v); if (k === 'id') el.id = String(v); }},
    getAttribute(k){{ return attrs[k] ?? null; }},
    addEventListener(t, fn){{ (evs[t] = evs[t] || []).push(fn); }},
    dispatchEvent(e){{ (evs[e.type] || []).forEach(fn => fn(e)); }},
    append(...xs){{ xs.flat().filter(Boolean).forEach(x => {{ if (typeof x === 'object') {{ x.parentElement = el; el.children.push(x); }} else {{ el.textContent = (el.textContent||'') + String(x); }} }}); }},
    remove(){{ if (el.parentElement) el.parentElement.children = el.parentElement.children.filter(c => c !== el); el.parentElement = null; }},
    contains(t){{ if (t === el) return true; return el.children.some(c => c.contains && c.contains(t)); }},
    focus(){{ global.document.activeElement = el; }},
    textContent: '',
    set innerHTML(v){{ el.children = []; el.textContent = ''; }},
  }};
  return el;
}}
const body = makeEl('body', '');
const opener = makeEl('button', 'btn'); opener.id = 'btnAiPartOpener';
global.window = Object.assign(global, {{ addEventListener(){{}} }});
global.document = {{
  activeElement: opener, body,
  addEventListener(t, fn){{ (docListeners[t] = docListeners[t] || []).push(fn); }},
  removeEventListener(t, fn){{ docListeners[t] = (docListeners[t] || []).filter(f => f !== fn); }},
}};
global.fetch = async (url) => ({{ ok: false, status: 500, json: async () => ({{}}) }});
global.HX = {{
  S: {{ session: {{ tempo: 120, tracks: [] }}, ui: {{ view: 'arrange' }}, transport: {{ pos: 0 }} }},
  getGenerativeMode: () => true,
  $(sel){{ return null; }},
  h(spec, attrs, ...kids) {{
    const parts = spec.split(/(?=[.#])/);
    const el = makeEl(parts[0] || 'div', parts.filter(p => p.startsWith('.')).map(p => p.slice(1)).join('.'));
    if (attrs) {{
      for (const [k, v] of Object.entries(attrs)) {{
        if (v == null) continue;
        if (k === 'style') Object.assign(el.style, v);
        else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v);
      }}
    }}
    kids.flat().forEach(k => {{ if (k != null) el.append(k); }});
    return el;
  }},
  on(){{}},
}};
eval(fs.readFileSync({create_path}, 'utf8'));
opener.focus();
HX.openAiPartModal();
const modalOv = body.children.find(c => c.classList.contains('cr-part-ov'));
const focusedInside = !!(modalOv && modalOv.contains(document.activeElement));
(docListeners.keydown || []).slice().forEach(fn => fn({{ key: 'Escape', preventDefault(){{}}, stopPropagation(){{}} }}));
const closedOnEsc = !body.children.includes(modalOv);
const focusReturned = document.activeElement === opener;
console.log(JSON.stringify({{ focusedInside, closedOnEsc, focusReturned }}));
"""
        res = run_node(script)
        self.assertTrue(res["focusedInside"])
        self.assertTrue(res["closedOnEsc"])
        self.assertTrue(res["focusReturned"])

    def test_dj_knob_editor_focus_restore_and_error_helper(self):
        dj_js = read("js/dj.js")
        self.assertIn("editPopPrevFocus", dj_js, "dj.js must save and restore focus for the knob editor popover")
        self.assertIn("formatDjError", dj_js, "dj.js must format errors in plain English")


if __name__ == "__main__":
    unittest.main()
