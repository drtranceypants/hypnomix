"""Offline/poll-failure resilience (BUG-NET-06) and cooperative cancel (ENG-09) tests for Setup UI & backend."""
import http.server
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from hypnomix.app import engine_addon as EA, setup as SU
from tests.test_engine_addon import Base as EngineBase
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
SETUP_JS = ROOT / "hypnomix" / "app" / "setup.js"


def _run_setup_js_scenario(scenario):
    """Execute hypnomix/app/setup.js in Node.js with a minimal fake DOM, controlled timers, and scripted fetch."""
    node = shutil.which("node")
    if not node:
        raise AssertionError("node is required to test setup.js")
    harness = r"""
const fs = require('fs');
const vm = require('vm');
const setupCode = fs.readFileSync(process.argv[1], 'utf8');
const scenario = process.argv[2];

function makeEl(tag, id) {
  return {
    tagName: String(tag || 'DIV').toUpperCase(),
    id: id || '',
    className: '',
    innerHTML: '',
    textContent: '',
    tabIndex: 0,
    inert: false,
    attributes: [],
    classList: { remove() {}, add() {} },
    focus() {},
    contains() { return false; },
    querySelector(sel) {
      if (sel === 'h2') return { tabIndex: 0, focus() {} };
      return null;
    },
    querySelectorAll() { return []; },
  };
}

const listeners = {};
const head = { appendChild() {} };
const bodyChildren = [];
const body = {
  tagName: 'BODY',
  children: bodyChildren,
  appendChild(el) {
    el.contains = (x) => x === el;
    bodyChildren.push(el);
  },
  contains(el) { return bodyChildren.includes(el); },
};

const document = {
  head,
  body,
  activeElement: null,
  createElement(tag) { return makeEl(tag); },
  getElementById(id) {
    return bodyChildren.find(x => x.id === id) || null;
  },
  querySelector(sel) {
    if (sel === '#su .box') return bodyChildren.find(x => x.id === 'su') || null;
    return null;
  },
  contains(el) { return bodyChildren.includes(el); },
  addEventListener(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
};

let nextTimerId = 1;
const timers = new Map();
const scheduledDelays = [];
function fakeSetTimeout(fn, ms) {
  const id = nextTimerId++;
  timers.set(id, { fn, ms });
  if (ms >= 500) scheduledDelays.push(ms);
  return id;
}
function fakeClearTimeout(id) {
  timers.delete(id);
}

const fetchCalls = [];
let pollCount = 0;
let engineBusy = false;

function baseState() {
  return {
    done: false,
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
    engine: {
      available: true,
      supported: true,
      beta: false,
      min_os: 'macOS 13',
      platform: 'darwin-arm64',
      version: '0.5.0',
      installed: '',
      versions: [],
      current: false,
      needs_update: false,
      size: 10000000,
      size_text: '10 MB',
      where: '/tmp/engine/0.5.0',
      program: '',
      running: false,
      message: 'HypnoMix Studio is not added yet.',
      what: 'Download',
      licence: 'GNU GPL',
      busy: false,
      job: { status: 'idle', got: 0, size: 0, error: '' },
    },
  };
}

function makeResponse(ok, status, data) {
  return Promise.resolve({
    ok,
    status,
    statusText: ok ? 'OK' : 'Bad Gateway',
    json: () => Promise.resolve(data),
  });
}

async function fakeFetch(url, opts) {
  fetchCalls.push({ url, opts: opts || {} });
  if (url === '/api/setup/state') return makeResponse(true, 200, baseState());
  if (url === '/api/setup/daw') return makeResponse(true, 200, { daw: 'hypnomix', teach_level: '' });
  if (url === '/api/setup/engine/install') {
    engineBusy = true;
    pollCount = 0;
    const e = baseState().engine;
    e.busy = true;
    e.job = { status: 'downloading', got: 1000000, size: 10000000, error: '' };
    return makeResponse(true, 200, e);
  }
  if (url === '/api/setup/engine/cancel') {
    engineBusy = false;
    return makeResponse(true, 200, baseState().engine);
  }
  if (url === '/api/setup/engine') {
    pollCount += 1;
    if (scenario === 'transient') {
      if (pollCount <= 2) return Promise.reject(new Error('network blip'));
      const e = baseState().engine;
      e.busy = false;
      e.current = true;
      e.installed = '0.5.0';
      e.versions = ['0.5.0'];
      e.message = 'HypnoMix Studio 0.5.0 is added.';
      e.job = { status: 'done', got: 10000000, size: 10000000, error: '' };
      return makeResponse(true, 200, e);
    }
    if (scenario === 'persistent') {
      if (pollCount === 1) return Promise.reject(new Error('network down'));
      return makeResponse(false, 502, { error: 'backend unreachable' });
    }
    if (scenario === 'cancel') {
      const e = baseState().engine;
      e.busy = engineBusy;
      e.job = engineBusy
        ? { status: 'downloading', got: 2000000, size: 10000000, error: '' }
        : { status: 'idle', got: 0, size: 0, error: '' };
      return makeResponse(true, 200, e);
    }
  }
  throw new Error('unexpected url: ' + url);
}

const windowObj = { HX_TOKEN: 'test-tok' };
const ctx = {
  window: windowObj,
  document,
  fetch: fakeFetch,
  setTimeout: fakeSetTimeout,
  clearTimeout: fakeClearTimeout,
  console,
  CSS: { escape: s => s },
};
vm.createContext(ctx);
vm.runInContext(setupCode, ctx);

async function flushMicrotasks() {
  for (let i = 0; i < 8; i++) await Promise.resolve();
}

async function clickTarget(dataset) {
  const su = document.getElementById('su');
  const target = {
    dataset,
    closest(sel) {
      if (sel === '#su') return su;
      return this;
    },
  };
  for (const fn of (listeners.click || [])) {
    await fn({ target });
  }
  await flushMicrotasks();
}

async function flushNextPollTimer() {
  const entry = [...timers.entries()].find(([, v]) => v.ms >= 500);
  if (!entry) return false;
  const [id, { fn }] = entry;
  timers.delete(id);
  await fn();
  await flushMicrotasks();
  return true;
}

(async () => {
  await flushMicrotasks();
  await clickTarget({ su: 'next' });
  await clickTarget({ mode: 'app' });       // auto-advances to DAW step
  await clickTarget({ daw: 'hypnomix' });   // auto-advances to Guided course step
  await clickTarget({ teach: '' });         // auto-advances past Connect (mode=app) to HypnoMix Studio step

  await clickTarget({ engine: 'install' });
  const duringHtml = document.getElementById('su').innerHTML;

  if (scenario === 'transient') {
    while (await flushNextPollTimer()) {}
  } else if (scenario === 'persistent') {
    while (await flushNextPollTimer()) {}
  } else if (scenario === 'cancel') {
    await clickTarget({ engine: 'cancel' });
  }

  const finalHtml = document.getElementById('su').innerHTML;
  const remainingPollTimers = [...timers.values()].filter(v => v.ms >= 500).length;
  console.log(JSON.stringify({
    duringHtml,
    finalHtml,
    scheduledDelays,
    remainingPollTimers,
    pollCount,
    fetchCalls,
  }));
})().catch(e => {
  console.error(e);
  process.exit(1);
});
"""
    r = subprocess.run([node, "-e", harness, str(SETUP_JS), scenario], capture_output=True, text=True, timeout=_timeouts.scaled(30), encoding="utf-8")
    if r.returncode != 0:
        raise AssertionError(f"node harness failed ({scenario}): {r.stderr}\n{r.stdout}")
    return json.loads(r.stdout)


class SetupJsOfflineAndCancel(unittest.TestCase):
    def test_transient_poll_errors_retry_with_backoff_and_recover(self):
        out = _run_setup_js_scenario("transient")
        self.assertIn("Downloading 1 MB of 10 MB", out["duringHtml"])
        self.assertIn('data-engine="cancel"', out["duringHtml"])
        self.assertEqual(out["scheduledDelays"], [1000, 2000])
        self.assertEqual(out["pollCount"], 3)
        self.assertEqual(out["remainingPollTimers"], 0)
        self.assertIn("HypnoMix Studio 0.5.0 is added.", out["finalHtml"])
        self.assertNotIn("Lost connection", out["finalHtml"])

    def test_persistent_poll_errors_stop_and_surface_error_with_reenabled_button(self):
        out = _run_setup_js_scenario("persistent")
        self.assertEqual(out["scheduledDelays"], [1000, 2000, 4000])
        self.assertEqual(out["pollCount"], 4)
        self.assertEqual(out["remainingPollTimers"], 0)
        self.assertNotIn("Downloading", out["finalHtml"])
        self.assertIn("Lost connection", out["finalHtml"])
        self.assertIn('class="msg bad"', out["finalHtml"])
        self.assertIn('<button class="act" data-engine="install">Add HypnoMix Studio</button>', out["finalHtml"])

    def test_cancel_button_posts_empty_body_with_token_and_restores_add_button(self):
        out = _run_setup_js_scenario("cancel")
        self.assertIn('data-engine="cancel"', out["duringHtml"])
        cancel_req = [c for c in out["fetchCalls"] if c["url"] == "/api/setup/engine/cancel"]
        self.assertEqual(len(cancel_req), 1)
        self.assertEqual(cancel_req[0]["opts"].get("method"), "POST")
        self.assertEqual(cancel_req[0]["opts"].get("body"), "{}")
        self.assertEqual((cancel_req[0]["opts"].get("headers") or {}).get("X-Hypnomix"), "test-tok")
        self.assertNotIn('data-engine="cancel"', out["finalHtml"])
        self.assertNotIn("Downloading", out["finalHtml"])
        self.assertIn('<button class="act" data-engine="install">Add HypnoMix Studio</button>', out["finalHtml"])

    def test_one_choice_at_a_time_auto_advances_and_skips_unused_steps(self):
        node = shutil.which("node")
        self.assertIsNotNone(node)
        src = (
            "const fs = require('fs'), vm = require('vm');\n"
            "const code = fs.readFileSync(process.argv[1], 'utf8');\n"
            "const listeners = {};\n"
            "let suEl = null;\n"
            "const makeNode = (tag) => ({ tagName: String(tag).toUpperCase(), id: '', className: '', innerHTML: '', textContent: '', hidden: false, inert: false, style: {}, classList: { add(){}, remove(){}, contains(){return false;} }, attributes: [], focus(){}, querySelector(){return null;}, querySelectorAll(){return [];}, remove(){ if (this === suEl) suEl = null; }, contains(){return false;}, setAttribute(){} });\n"
            "const document = { head: { appendChild(){} }, body: { children: [], appendChild(el){ if (el.id === 'su') suEl = el; } }, createElement: makeNode, getElementById(id){ return id === 'su' && suEl ? suEl : null; }, querySelector(){return null;}, activeElement: null, addEventListener(t, fn){ (listeners[t] = listeners[t] || []).push(fn); } };\n"
            "const state = { done: false, mode: '', daw: '', teach_level: '', prices_checked: '2026-12', platform: 'mac', bundled: true, modes: [{ id: 'app', title: 'Just the app', tag: 'free', what: 'w', cost: '$0', pros: ['p'], cons: ['c'] }, { id: 'key', title: 'API key', tag: 'key', what: 'w', cost: '$0', pros: ['p'], cons: ['c'] }], daws: [{ id: 'hypnomix', title: 'HypnoMix Studio', note: 'n' }, { id: 'other', title: 'Something else', note: 'n' }], providers: { gemini: { label: 'Gemini', model: 'g', url: 'https://x', steps: ['s'], listen: true } }, local: { ollama: { label: 'Ollama', model: 'm', url: 'https://x', steps: ['s'] }, lmstudio: { label: 'LM', model: '', url: 'https://x', base_url: 'http://localhost:1234/v1', steps: ['s'] } }, settings: { provider: 'gemini', providers: [] }, clis: [], live: { installed: false }, reaper: { found: false, running: false }, cli: { agent_dir: '/tmp', agent_ready: false }, extras: { extras: [], bundled: true, pip: true, where: '/tmp' }, engine: { available: true, supported: true, current: false, busy: false, versions: [], size_text: '48 MB', min_os: 'macOS 11', what: 'w', licence: 'GPL', message: 'm', job: { status: 'idle', got: 0, size: 0, error: '' } } };\n"
            "const ctx = { window: {}, document, location: { pathname: '/' }, setTimeout: () => 1, clearTimeout(){}, fetch: async () => ({ ok: true, json: async () => ({}) }), get: async () => JSON.parse(JSON.stringify(state)), post: async () => ({}), esc: (s) => String(s == null ? '' : s), TOKEN: 'tok', console };\n"
            "ctx.window = ctx;\n"
            "vm.runInNewContext(code, ctx);\n"
            "const flush = async () => { for (let i = 0; i < 6; i++) await Promise.resolve(); };\n"
            "const click = async (dataset) => { const t = { dataset, closest(s){ return s === '#su' ? suEl : this; } }; for (const fn of (listeners.click || [])) await fn({ target: t }); await flush(); };\n"
            "const h2 = () => { const m = (suEl ? suEl.innerHTML : '').match(/<h2>([^<]+)/); return m ? m[1] : ''; };\n"
            "(async () => {\n"
            "  await flush();\n"
            "  const log = [h2()];\n"
            "  await click({ su: 'next' }); log.push(h2());\n"
            "  await click({ mode: 'app' }); log.push(h2());\n"
            "  await click({ daw: 'hypnomix' }); log.push(h2());\n"
            "  await click({ teach: '' }); log.push(h2());\n"
            "  await click({ su: 'back' }); log.push(h2());\n"
            "  await click({ su: 'back' }); log.push(h2());\n"
            "  await click({ daw: 'other' }); log.push(h2());\n"
            "  console.log(JSON.stringify(log));\n"
            "})();\n"
        )
        r = subprocess.run([node, "-e", src, str(SETUP_JS)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(20))
        self.assertEqual(r.returncode, 0, r.stderr)
        headings = json.loads(r.stdout.strip())
        self.assertEqual(headings, [
            "Welcome to HypnoMix",
            "How do you want to work?",
            "Which DAW do you use?",
            "Want a guided course?",
            "HypnoMix Studio",
            "Want a guided course?",
            "Which DAW do you use?",
            "Your DAW",
        ])


class SetupCancelRoute(EngineBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from hypnomix.app import server as S
        cls.S = S
        cls.wd = tempfile.TemporaryDirectory()
        cls._env = mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": cls.wd.name})
        cls._env.start()
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(0))
        port = cls.srv.server_address[1]
        cls.srv.RequestHandlerClass = S.make_handler(port)
        cls.base = f"http://127.0.0.1:{port}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls._env.stop()
        cls.wd.cleanup()
        super().tearDownClass()

    def call(self, path, body=None, token=True, headers=None):
        h = dict(headers or {})
        if token:
            h["X-Hypnomix"] = self.S.TOKEN
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers=h,
            method="POST" if body is not None else "GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_cancel_route_enforces_token_origin_and_empty_body(self):
        code, _ = self.call("/api/setup/engine/cancel", {}, token=False)
        self.assertEqual(code, 403)
        code, _ = self.call("/api/setup/engine/cancel", {}, headers={"Origin": "http://evil.example"})
        self.assertEqual(code, 403)
        code, body = self.call("/api/setup/engine/cancel", {"url": "https://evil.example/x"})
        self.assertEqual(code, 400)
        self.assertIn("takes nothing", body["error"])
        # Idle cancel is safe and idempotent
        code, idle = self.call("/api/setup/engine/cancel", {})
        self.assertEqual(code, 200)
        self.assertFalse(idle["busy"])
        self.assertEqual(idle["job"]["status"], "idle")

    def test_cancel_route_aborts_live_download_and_cleans_staging(self):
        self.publish(data=b"x" * 200, kind="slow")
        code, st = self.call("/api/setup/engine/install", {})
        self.assertEqual(code, 200)
        self.assertTrue(st["busy"])
        saw_stage = False
        for _ in range(50):
            if self.root.is_dir() and any(p.name.startswith(".incoming-") for p in self.root.iterdir()):
                saw_stage = True
                break
            time.sleep(0.05)
        self.assertTrue(saw_stage)

        code, cancelled = self.call("/api/setup/engine/cancel", {})
        self.assertEqual(code, 200)
        self.assertFalse(cancelled["busy"])
        self.assertEqual(cancelled["job"]["status"], "idle")
        self.assertEqual(self.residue(), [])
        self.assertEqual(EA.installed_versions(), [])


if __name__ == "__main__":
    unittest.main()
