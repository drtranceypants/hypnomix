"""Regression tests for HypnoMix 1.1.1 A4 — Setup Wizard first-load blocking fix in Studio (/daw/).

Verifies:
1. On first load of Studio (/daw/) with setup incomplete, the blocking #su modal does NOT cover Studio
   or mark #app / Studio overlays inert; instead a non-blocking #su-banner prompt appears at a z-index
   below Studio dialogs.
2. Opening any Studio dialog (#settingsOverlay, #exportOverlay, #helpOverlay, #appOverlay, .hx-confirm)
   hides the non-blocking banner and leaves the dialog interactive; dismissing the banner persists done=true
   and emits setup:closed.
3. Explicitly opening Setup via window.openSetup() (or Start setup) opens the full #su modal without
   marking Studio overlay containers inert; if a Studio dialog opens while #su is open, #su immediately
   yields without stealing focus from the Studio dialog.
4. Explicit #su supports × header close button, backdrop click-to-dismiss, Escape, Tab focus trap, and
   focus restoration to the opener.
5. Standalone (/) first load still auto-opens #su cleanly, with × and backdrop dismiss working.
6. Phone-width CSS safety (320-430 px) and z-index layering below all Studio modals.
7. Real HTTP server integration for /daw/, /setup.js, /api/setup/state, and /api/setup/finish.
"""
import http.server
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
SETUP_JS = ROOT / "hypnomix" / "app" / "setup.js"


def _run_wizard_scenario(scenario):
    node = shutil.which("node")
    if not node:
        raise AssertionError("node is required to test setup.js")

    harness = r"""
const fs = require('fs');
const vm = require('vm');
const setupCode = fs.readFileSync(process.argv[1], 'utf8');
const scenario = process.argv[2];
const isDaw = scenario !== 'standalone_first_load';

const observers = [];
function notifyObservers(record) {
  for (const obs of observers.slice()) {
    if (!obs.active) continue;
    for (const targetSpec of obs.targets) {
      if (record.type === 'childList' && targetSpec.opts.childList && targetSpec.node === record.target) {
        obs.cb([record], obs);
        break;
      }
      if (record.type === 'attributes' && targetSpec.opts.attributes &&
          (targetSpec.node === record.target || (targetSpec.opts.subtree && targetSpec.node.contains && targetSpec.node.contains(record.target)))) {
        const af = targetSpec.opts.attributeFilter;
        if (!af || af.includes(record.attributeName)) {
          obs.cb([record], obs);
          break;
        }
      }
    }
  }
}

class FakeMutationObserver {
  constructor(cb) {
    this.cb = cb;
    this.targets = [];
    this.active = false;
  }
  observe(node, opts) {
    this.targets.push({ node, opts: opts || {} });
    this.active = true;
    if (!observers.includes(this)) observers.push(this);
  }
  disconnect() {
    this.active = false;
    this.targets = [];
  }
}

const listeners = {};
const headStyles = [];
const bodyChildren = [];
let activeElement = null;

function makeClassList(el) {
  const set = new Set();
  return {
    add(...xs) { xs.forEach(x => set.add(x)); el._className = [...set].join(' '); notifyObservers({ type: 'attributes', target: el, attributeName: 'class' }); },
    remove(...xs) { xs.forEach(x => set.delete(x)); el._className = [...set].join(' '); notifyObservers({ type: 'attributes', target: el, attributeName: 'class' }); },
    contains(x) { return set.has(x); },
    _syncFromString(s) { set.clear(); String(s || '').split(/\s+/).filter(Boolean).forEach(x => set.add(x)); },
  };
}

function makeEl(tag, opts = {}) {
  const attrs = new Map();
  let _hidden = !!opts.hidden;
  let _innerHTML = '';
  const el = {
    tagName: String(tag || 'DIV').toUpperCase(),
    id: opts.id || '',
    _className: opts.className || '',
    textContent: '',
    tabIndex: 0,
    inert: false,
    open: !!opts.open,
    style: Object.assign({}, opts.style || {}),
    parentNode: null,
    children: [],
    attributes: [],
    offsetParent: {},
    focusCalls: 0,
    get className() { return this._className; },
    set className(v) { this._className = String(v || ''); this.classList._syncFromString(this._className); },
    get hidden() { return _hidden; },
    set hidden(v) {
      const next = !!v;
      if (_hidden !== next) {
        _hidden = next;
        notifyObservers({ type: 'attributes', target: el, attributeName: 'hidden' });
      }
    },
    get innerHTML() { return _innerHTML; },
    set innerHTML(v) { _innerHTML = String(v || ''); },
    setAttribute(k, v) {
      attrs.set(k, String(v));
      if (k === 'hidden') this.hidden = true;
      else notifyObservers({ type: 'attributes', target: el, attributeName: k });
    },
    getAttribute(k) {
      if (k === 'hidden') return _hidden ? '' : null;
      if (k === 'id') return this.id || null;
      if (k === 'class') return this._className || null;
      return attrs.has(k) ? attrs.get(k) : null;
    },
    removeAttribute(k) {
      attrs.delete(k);
      if (k === 'hidden') this.hidden = false;
      else notifyObservers({ type: 'attributes', target: el, attributeName: k });
    },
    focus() {
      this.focusCalls += 1;
      activeElement = this;
    },
    contains(x) {
      if (!x) return false;
      if (x === this) return true;
      return this.children.some(c => c.contains && c.contains(x));
    },
    closest(sel) {
      if (sel === '#su' && this.id === 'su') return this;
      if (sel === '#su-banner' && this.id === 'su-banner') return this;
      return null;
    },
    remove() {
      if (this.parentNode && this.parentNode.removeChild) {
        this.parentNode.removeChild(this);
      }
    },
    appendChild(child) {
      child.parentNode = this;
      this.children.push(child);
      return child;
    },
    removeChild(child) {
      const idx = this.children.indexOf(child);
      if (idx >= 0) {
        this.children.splice(idx, 1);
        child.parentNode = null;
      }
      return child;
    },
    querySelector(sel) {
      if (sel === 'h2') {
        const h = makeEl('H2');
        h.focus = () => { h.focusCalls += 1; activeElement = h; };
        return h;
      }
      return null;
    },
    querySelectorAll() { return []; },
  };
  el.classList = makeClassList(el);
  if (opts.className) el.classList._syncFromString(opts.className);
  if (opts.role) attrs.set('role', opts.role);
  return el;
}

const head = {
  appendChild(el) { headStyles.push(el.textContent || ''); return el; },
};

const body = {
  tagName: 'BODY',
  children: bodyChildren,
  appendChild(el) {
    el.parentNode = body;
    bodyChildren.push(el);
    notifyObservers({ type: 'childList', target: body, addedNodes: [el], removedNodes: [] });
    return el;
  },
  append(...els) { els.forEach(e => this.appendChild(e)); },
  removeChild(el) {
    const idx = bodyChildren.indexOf(el);
    if (idx >= 0) {
      bodyChildren.splice(idx, 1);
      el.parentNode = null;
      notifyObservers({ type: 'childList', target: body, addedNodes: [], removedNodes: [el] });
    }
    return el;
  },
  contains(el) {
    if (!el) return false;
    if (el === body) return true;
    return bodyChildren.some(c => c === el || (c.contains && c.contains(el)));
  },
};

function matchesSingle(el, sel) {
  let s = sel.trim();
  const notHidden = s.includes(':not([hidden])');
  s = s.replace(/:not\(\[hidden\]\)/g, '');
  const notSu = s.includes(':not(#su)');
  s = s.replace(/:not\(#su\)/g, '');
  if (notHidden && el.hidden) return false;
  if (notSu && el.id === 'su') return false;
  if (s === 'dialog[open]') return el.tagName === 'DIALOG' && !!el.open;
  if (s.startsWith('#')) {
    const parts = s.slice(1).split('.');
    if (el.id !== parts[0]) return false;
    return parts.slice(1).every(c => el.classList.contains(c));
  }
  if (s.startsWith('.')) {
    const parts = s.slice(1).split('.');
    return parts.every(c => el.classList.contains(c));
  }
  return false;
}

function queryMatches(selector) {
  const parts = String(selector || '').split(',').map(x => x.trim()).filter(Boolean);
  const out = [];
  for (const el of bodyChildren) {
    if (parts.some(p => matchesSingle(el, p))) out.push(el);
  }
  return out;
}

// Pre-populate realistic DAW or standalone body children
const appEl = makeEl('DIV', { id: isDaw ? 'app' : 'main', className: isDaw ? 'app' : '' });
const openerBtn = makeEl('BUTTON', { id: 'btnHelpSetup' });
appEl.appendChild(openerBtn);
body.appendChild(appEl);

let settingsOv = null, exportOv = null, helpOv = null, toastEl = null, noEng = null;
if (isDaw) {
  noEng = makeEl('SECTION', { id: 'noEngine', className: 'noeng', hidden: true });
  helpOv = makeEl('DIV', { id: 'helpOverlay', className: 'overlay', hidden: true });
  exportOv = makeEl('DIV', { id: 'exportOverlay', className: 'overlay', hidden: true });
  settingsOv = makeEl('DIV', { id: 'settingsOverlay', className: 'overlay', hidden: true });
  toastEl = makeEl('DIV', { id: 'toast', className: 'toast', hidden: true });
  body.appendChild(noEng);
  body.appendChild(helpOv);
  body.appendChild(exportOv);
  body.appendChild(settingsOv);
  body.appendChild(toastEl);
}

const document = {
  head,
  body,
  get activeElement() { return activeElement; },
  createElement(tag) { return makeEl(tag); },
  getElementById(id) {
    for (const c of bodyChildren) {
      if (c.id === id) return c;
      if (c.children) {
        const sub = c.children.find(x => x.id === id);
        if (sub) return sub;
      }
    }
    return null;
  },
  querySelector(sel) {
    if (sel === '#su .box') return bodyChildren.find(x => x.id === 'su') || null;
    const ms = queryMatches(sel);
    return ms[0] || null;
  },
  querySelectorAll(sel) { return queryMatches(sel); },
  contains(el) { return body.contains(el); },
  addEventListener(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
};

const fetchCalls = [];
let serverDone = false;
function baseState() {
  return {
    done: serverDone,
    mode: '',
    daw: '',
    teach_level: '',
    prices_checked: '2026-11',
    daws: [
      { id: 'hypnomix', title: 'HypnoMix Studio', note: 'built in' },
      { id: 'live', title: 'Ableton Live', note: 'live' },
    ],
    modes: [{ id: 'app', title: 'Just the app', tag: 'free', what: 'scan', cost: '$0', pros: ['a'], cons: ['b'] }],
    providers: { gemini: { label: 'Google Gemini', model: 'gemini', url: 'https://aistudio.google.com/apikey', steps: ['x'], listen: true } },
    local: { ollama: { label: 'Ollama', url: 'https://ollama.com', model: 'm', base_url: 'http://localhost:11434/v1', steps: ['x'] } },
    clis: [],
    cli: { agent_ready: false, agent_dir: '/tmp/agent', command: '', on_path: true, skills: [] },
    live: { installed: false, ableton: false, teach_ready: false },
    reaper: { found: false, running: false },
    platform: 'mac',
    settings: { provider: 'gemini', providers: [] },
    extras: { where: '/tmp', pip: true, bundled: false, extras: [] },
    engine: { available: true, supported: true, beta: false, min_os: 'macOS 13', versions: ['0.5.0'], current: true, message: 'Ready', what: 'Engine', licence: 'GPL', busy: false, job: { status: 'idle', got: 0, size: 0, error: '' } },
  };
}

async function fakeFetch(url, opts) {
  fetchCalls.push({ url, opts: opts || {} });
  if (url === '/api/setup/state') {
    return { ok: true, status: 200, statusText: 'OK', json: async () => baseState() };
  }
  if (url === '/api/setup/finish') {
    serverDone = true;
    return { ok: true, status: 200, statusText: 'OK', json: async () => baseState() };
  }
  return { ok: true, status: 200, statusText: 'OK', json: async () => ({}) };
}

const emitted = [];
const windowObj = { HX_TOKEN: 'test-tok' };
if (isDaw) {
  windowObj.HX = {
    api: { inApp: true },
    setupPending: false,
    emit(ev, payload) { emitted.push({ ev, payload }); },
    modalOpen() {
      return !!document.querySelector('#su, .hx-confirm, #helpOverlay:not([hidden]), #exportOverlay:not([hidden]), #settingsOverlay:not([hidden]), #appOverlay:not([hidden])');
    },
  };
}

const ctx = {
  window: windowObj,
  HX: windowObj.HX,
  location: { pathname: isDaw ? '/daw/' : '/' },
  document,
  fetch: fakeFetch,
  MutationObserver: FakeMutationObserver,
  setTimeout: (fn) => { return 1; },
  clearTimeout: () => {},
  console,
  CSS: { escape: s => s },
};
vm.createContext(ctx);
vm.runInContext(setupCode, ctx);

async function flush() {
  for (let i = 0; i < 12; i++) await Promise.resolve();
}

async function clickEl(target) {
  for (const fn of (listeners.click || [])) {
    await fn({ target });
  }
  await flush();
}

async function pressKey(key) {
  let prevented = false;
  for (const fn of (listeners.keydown || [])) {
    await fn({ key, preventDefault() { prevented = true; }, shiftKey: false });
  }
  await flush();
  return prevented;
}

(async () => {
  await flush();
  const out = { scenario, headCss: headStyles.join('\n') };

  if (scenario === 'daw_first_load') {
    const su = document.getElementById('su');
    const banner = document.getElementById('su-banner');
    out.hasBlockingSu = !!su;
    out.hasBanner = !!banner;
    out.bannerHidden = banner ? !!banner.hidden : null;
    out.bannerHtml = banner ? banner.innerHTML : '';
    out.appInert = appEl.inert;
    out.settingsInert = settingsOv.inert;
    out.exportInert = exportOv.inert;
    out.helpInert = helpOv.inert;
    out.modalOpen = windowObj.HX.modalOpen();
  }

  if (scenario === 'daw_banner_and_studio_dialogs') {
    const bannerBefore = document.getElementById('su-banner');
    out.bannerInitiallyVisible = !!(bannerBefore && !bannerBefore.hidden);

    // Open Studio Settings overlay
    settingsOv.hidden = false;
    await flush();
    const bannerDuring = document.getElementById('su-banner');
    out.bannerHiddenDuringSettings = !!(bannerDuring && bannerDuring.hidden);
    out.settingsInertDuring = settingsOv.inert;
    out.suMountedDuringSettings = !!document.getElementById('su');

    // Close Studio Settings overlay -> banner returns
    settingsOv.hidden = true;
    await flush();
    const bannerAfterClose = document.getElementById('su-banner');
    out.bannerRestoredAfterSettings = !!(bannerAfterClose && !bannerAfterClose.hidden);

    // Click dismiss on banner
    const dismissTarget = {
      dataset: { su: 'skip' },
      closest(sel) {
        if (sel === '#su-banner') return bannerAfterClose;
        if (sel.includes('[data-su]')) return this;
        return null;
      },
    };
    await clickEl(dismissTarget);
    out.bannerAfterDismiss = !!document.getElementById('su-banner');
    out.setupPendingAfterDismiss = windowObj.HX.setupPending;
    out.finishPosts = fetchCalls.filter(c => c.url === '/api/setup/finish').length;
    out.emittedClosed = emitted.filter(e => e.ev === 'setup:closed').length;
  }

  if (scenario === 'daw_explicit_yields_to_studio_dialog') {
    openerBtn.focus();
    await windowObj.openSetup();
    await flush();
    out.suOpenInitially = !!document.getElementById('su');
    out.appInertWhileSuOpen = appEl.inert;
    out.settingsInertWhileSuOpen = settingsOv.inert;
    out.exportInertWhileSuOpen = exportOv.inert;
    out.helpInertWhileSuOpen = helpOv.inert;

    // 1. Unhide #settingsOverlay while #su is open
    const settingsBtn = makeEl('BUTTON', { id: 'settingsClose' });
    settingsOv.appendChild(settingsBtn);
    settingsOv.hidden = false;
    settingsBtn.focus();
    await flush();
    out.suOpenAfterSettings = !!document.getElementById('su');
    out.appInertAfterSettings = appEl.inert;
    out.activeElAfterSettings = activeElement && activeElement.id;
    settingsOv.hidden = true;
    await flush();

    // 2. Re-open explicitly, then dynamically append .overlay.hx-confirm (HX.dialog / HX.confirm)
    openerBtn.focus();
    await windowObj.openSetup();
    await flush();
    out.suReopened = !!document.getElementById('su');
    const confirmOv = makeEl('DIV', { className: 'overlay hx-confirm', role: 'alertdialog' });
    const okBtn = makeEl('BUTTON', { id: 'confirmOk' });
    confirmOv.appendChild(okBtn);
    body.appendChild(confirmOv);
    okBtn.focus();
    await flush();
    out.suOpenAfterConfirm = !!document.getElementById('su');
    out.appInertAfterConfirm = appEl.inert;
    out.activeElAfterConfirm = activeElement && activeElement.id;
    confirmOv.remove();
    await flush();
  }

  if (scenario === 'daw_explicit_close_paths') {
    // Path 1: header × close button
    openerBtn.focus();
    await windowObj.openSetup();
    await flush();
    const su1 = document.getElementById('su');
    out.hasCloseBtn = !!(su1 && su1.innerHTML.includes('data-su="close"'));
    await clickEl({
      dataset: { su: 'close' },
      closest(sel) { return sel === '#su' ? su1 : this; },
    });
    out.closedByX = !document.getElementById('su');
    out.appInertAfterX = appEl.inert;
    out.focusRestoredAfterX = activeElement === openerBtn;

    // Path 2: backdrop click (target === su)
    openerBtn.focus();
    await windowObj.openSetup();
    await flush();
    const su2 = document.getElementById('su');
    await clickEl(su2);
    out.closedByBackdrop = !document.getElementById('su');
    out.focusRestoredAfterBackdrop = activeElement === openerBtn;

    // Path 3: Escape key
    openerBtn.focus();
    await windowObj.openSetup();
    await flush();
    const escPrevented = await pressKey('Escape');
    out.escPrevented = escPrevented;
    out.closedByEsc = !document.getElementById('su');
    out.focusRestoredAfterEsc = activeElement === openerBtn;
    out.finishPosts = fetchCalls.filter(c => c.url === '/api/setup/finish').length;
  }

  if (scenario === 'standalone_first_load') {
    const su = document.getElementById('su');
    out.hasBlockingSu = !!su;
    out.hasBanner = !!document.getElementById('su-banner');
    out.mainInert = appEl.inert;
    out.hasCloseBtn = !!(su && su.innerHTML.includes('data-su="close"'));
    // Backdrop click also dismisses cleanly in standalone
    await clickEl(su);
    out.closedByBackdrop = !document.getElementById('su');
    out.mainInertAfterClose = appEl.inert;
  }

  console.log(JSON.stringify(out));
})().catch(e => {
  console.error(e);
  process.exit(1);
});
"""
    r = subprocess.run([node, "-e", harness, str(SETUP_JS), scenario], capture_output=True, text=True, timeout=_timeouts.scaled(30), encoding="utf-8")
    if r.returncode != 0:
        raise AssertionError(f"node harness failed ({scenario}): {r.stderr}\n{r.stdout}")
    return json.loads(r.stdout)


class DawSetupWizardTests(unittest.TestCase):
    def test_daw_first_load_does_not_mount_blocking_su_or_inert_studio(self):
        out = _run_wizard_scenario("daw_first_load")
        self.assertFalse(out["hasBlockingSu"], "First load of /daw/ must not block Studio with full-screen #su modal")
        self.assertTrue(out["hasBanner"], "First load of /daw/ should show non-blocking #su-banner prompt")
        self.assertFalse(out["bannerHidden"])
        self.assertIn('data-su="open"', out["bannerHtml"])
        self.assertIn('data-su="skip"', out["bannerHtml"])
        self.assertFalse(out["appInert"], "#app must stay interactive on first load of /daw/")
        self.assertFalse(out["settingsInert"], "#settingsOverlay must never be inert")
        self.assertFalse(out["exportInert"], "#exportOverlay must never be inert")
        self.assertFalse(out["helpInert"], "#helpOverlay must never be inert")
        self.assertFalse(out["modalOpen"], "HX.modalOpen() must be false on first load of /daw/")

    def test_daw_first_load_banner_hides_when_studio_dialog_opens_and_restores_on_close(self):
        out = _run_wizard_scenario("daw_banner_and_studio_dialogs")
        self.assertTrue(out["bannerInitiallyVisible"])
        self.assertTrue(out["bannerHiddenDuringSettings"])
        self.assertFalse(out["settingsInertDuring"])
        self.assertFalse(out["suMountedDuringSettings"])
        self.assertTrue(out["bannerRestoredAfterSettings"])
        self.assertFalse(out["bannerAfterDismiss"])
        self.assertFalse(out["setupPendingAfterDismiss"])
        self.assertGreaterEqual(out["finishPosts"], 1)
        self.assertGreaterEqual(out["emittedClosed"], 1)

    def test_daw_explicit_open_setup_yields_when_studio_dialog_opens(self):
        out = _run_wizard_scenario("daw_explicit_yields_to_studio_dialog")
        self.assertTrue(out["suOpenInitially"])
        self.assertTrue(out["appInertWhileSuOpen"])
        # Studio overlay containers must NEVER be marked inert even while #su is open
        self.assertFalse(out["settingsInertWhileSuOpen"])
        self.assertFalse(out["exportInertWhileSuOpen"])
        self.assertFalse(out["helpInertWhileSuOpen"])
        # Opening #settingsOverlay while #su is open yields #su and keeps focus in Settings
        self.assertFalse(out["suOpenAfterSettings"])
        self.assertFalse(out["appInertAfterSettings"])
        self.assertEqual(out["activeElAfterSettings"], "settingsClose")
        # Dynamically appending .hx-confirm (HX.dialog / HX.confirm) while #su is open yields #su and keeps focus in confirm dialog
        self.assertTrue(out["suReopened"])
        self.assertFalse(out["suOpenAfterConfirm"])
        self.assertFalse(out["appInertAfterConfirm"])
        self.assertEqual(out["activeElAfterConfirm"], "confirmOk")

    def test_daw_explicit_open_setup_close_via_x_backdrop_and_escape_restores_focus(self):
        out = _run_wizard_scenario("daw_explicit_close_paths")
        self.assertTrue(out["hasCloseBtn"])
        self.assertTrue(out["closedByX"])
        self.assertFalse(out["appInertAfterX"])
        self.assertTrue(out["focusRestoredAfterX"])
        self.assertTrue(out["closedByBackdrop"])
        self.assertTrue(out["focusRestoredAfterBackdrop"])
        self.assertTrue(out["escPrevented"])
        self.assertTrue(out["closedByEsc"])
        self.assertTrue(out["focusRestoredAfterEsc"])
        self.assertGreaterEqual(out["finishPosts"], 1)

    def test_standalone_first_load_still_opens_full_setup_modal(self):
        out = _run_wizard_scenario("standalone_first_load")
        self.assertTrue(out["hasBlockingSu"])
        self.assertFalse(out["hasBanner"])
        self.assertTrue(out["mainInert"])
        self.assertTrue(out["hasCloseBtn"])
        self.assertTrue(out["closedByBackdrop"])
        self.assertFalse(out["mainInertAfterClose"])

    def test_setup_css_z_index_and_phone_width_safety(self):
        js = SETUP_JS.read_text(encoding="utf-8")
        m = re.search(r"#su-banner\{[^}]*z-index:\s*(\d+)", js)
        self.assertIsNotNone(m, "#su-banner must define an explicit z-index")
        banner_z = int(m.group(1))
        # Studio's lowest modal is .tour-ov (90), #settingsOverlay (120), .overlay (500), #appOverlay (520)
        self.assertLess(banner_z, 90, f"#su-banner z-index ({banner_z}) must sit below all Studio modals")
        self.assertIn("box-sizing:border-box", js)
        self.assertIn("@media (max-width: 540px)", js)


class DawSetupHttpRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from hypnomix.app import server as S, setup as SU
        cls.S = S
        cls.SU = SU
        cls.td = tempfile.TemporaryDirectory()
        cls._env = mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": cls.td.name})
        cls._env.start()
        cls._state = mock.patch.object(SU, "STATE", Path(cls.td.name) / "setup.json")
        cls._state.start()
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(0))
        port = cls.srv.server_address[1]
        cls.srv.RequestHandlerClass = S.make_handler(port)
        cls.base = f"http://127.0.0.1:{port}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls._state.stop()
        cls._env.stop()
        cls.td.cleanup()

    def _call(self, path, body=None):
        headers = {"X-Hypnomix": self.S.TOKEN} if body is not None else {}
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode("utf-8") if body is not None else None,
            headers=headers,
            method="POST" if body is not None else "GET",
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()

    def test_first_load_state_and_finish_persistence(self):
        code, raw = self._call("/api/setup/state")
        self.assertEqual(code, 200)
        st = json.loads(raw.decode("utf-8"))
        self.assertFalse(st["done"])

        code, raw_js = self._call("/setup.js")
        self.assertEqual(code, 200)
        self.assertIn("su-banner", raw_js.decode("utf-8"))

        code, fin_raw = self._call("/api/setup/finish", {"done": True, "daw": "hypnomix", "mode": "", "teach_level": ""})
        self.assertEqual(code, 200)
        fin = json.loads(fin_raw.decode("utf-8"))
        self.assertTrue(fin["done"])

        code, st2_raw = self._call("/api/setup/state")
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(st2_raw.decode("utf-8"))["done"])


if __name__ == "__main__":
    unittest.main()
