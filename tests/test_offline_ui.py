"""Offline and network-failure resilience tests for Store and Assistant UIs (BUG-NET-01, BUG-NET-02, BUG-NET-04, BUG-NET-05)."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "hypnomix" / "app"


def _run_node_ui(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    proc = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_timeouts.scaled(20),
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"node exited {proc.returncode}:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return json.loads(proc.stdout.strip().splitlines()[-1])


class TestOfflineStoreUi(unittest.TestCase):
    def _store_harness(self) -> str:
        return r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const APP_DIR = __APP_DIR__;

const unhandled = [];
process.on('unhandledRejection', (err) => { unhandled.push(String(err)); });

let nextTid = 1;
const timers = [];
global.setTimeout = (fn, ms) => { const id = nextTid++; timers.push({ id, fn, ms, cleared: false }); return id; };
global.clearTimeout = (id) => { for (const t of timers) if (t.id === id) t.cleared = true; };

const listeners = {};
const elMsg = { innerHTML: '', textContent: '' };
const elList = { innerHTML: '' };
const elPills = { innerHTML: '' };
const elPtype = { value: '', options: [{ value: '', textContent: '' }] };
const btnUpd = { id: 'stupd', disabled: false, textContent: 'Check for updates', dataset: {}, closest(sel) { return sel.includes('#stupd') ? this : null; } };

global.showMsg = (text, kind) => {
  elMsg.textContent = text || '';
  elMsg.innerHTML = text ? `<div class="banner${kind !== 'ok' && kind !== 'hint' ? ' bad' : ''}">${text}</div>` : '';
};
global.alert = (t) => showMsg(t);
global.esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
global.S = { view: 'store' };
global.go = () => {};
global.location = { hash: '' };
global.window = { addEventListener() {}, alert: global.alert };
global.document = {
  activeElement: null,
  head: { appendChild() {} },
  createElement() { return { dataset: {}, after() {}, textContent: '' }; },
  getElementById(id) {
    if (id === 'stlist') return elList;
    if (id === 'stpills') return elPills;
    if (id === 'stptype') return elPtype;
    if (id === 'msg') return elMsg;
    if (id === 'stupd') return btnUpd;
    return null;
  },
  querySelector(sel) {
    if (sel === '.store') return {};
    if (sel === 'button.tab[data-view="tools"]') return null;
    return null;
  },
  addEventListener(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
};

let getImpl = async () => ({});
let postImpl = async () => ({});
global.get = (u) => getImpl(u);
global.post = (u, b) => postImpl(u, b);

vm.runInThisContext(fs.readFileSync(path.join(APP_DIR, 'store.js'), 'utf8'), { filename: 'store.js' });
const flush = () => new Promise((r) => setImmediate(r));
""".replace("__APP_DIR__", json.dumps(str(APP)))

    def test_bug_net_01_store_poll_surfaces_banner_and_clears_spinners_after_consecutive_errors(self):
        res = _run_node_ui(
            self._store_harness()
            + r"""
            (async () => {
              ST.data = {
                items: [
                  { id: 'item-a', name: 'Item A', vendor: 'Vendor', about: 'Desc', kind: 'effect', formats: ['VST3'], licence: 'MIT', open_source: true, verification: 'github', source: { type: 'github', repo: 'x/y' }, homepage: 'https://example.org', macos_arm64: true },
                  { id: 'item-b', name: 'Item B', vendor: 'Vendor', about: 'Desc', kind: 'effect', formats: ['VST3'], licence: 'MIT', open_source: true, verification: 'github', source: { type: 'github', repo: 'x/z' }, homepage: 'https://example.org', macos_arm64: true },
                ],
                status: { 'item-a': { installed: false }, 'item-b': { installed: false } },
                jobs: { 'item-a': { action: 'install', phase: 'download', got: 50, total: 100, ended: null } },
                plugin_types: [],
              };
              storeDraw();
              const initialHasSpin = elList.innerHTML.includes('class="spin"');
              const initialOtherCardDisabled = /data-stinst="item-b"[^>]*disabled/.test(elList.innerHTML);

              getImpl = async (u) => { if (u === '/api/store/jobs') throw new Error('Connection refused'); return {}; };

              // Poll 1 and Poll 2: transient errors keep polling without terminating job yet
              await storePoll();
              const afterOne = { running: stRunning(), hasTimer: ST.timer !== null, fails: ST.pollFails, hasPollErr: elList.innerHTML.includes('stpollerr') };
              await storePoll();
              const afterTwo = { running: stRunning(), hasTimer: ST.timer !== null, fails: ST.pollFails, hasPollErr: elList.innerHTML.includes('stpollerr') };

              // Poll 3: clears spinner, ends stuck job with error, re-enables cards, shows banner, stops timer
              await storePoll();
              const afterThree = {
                running: stRunning(),
                hasTimer: ST.timer !== null,
                fails: ST.pollFails,
                hasPollErr: elList.innerHTML.includes('stpollerr'),
                hasSpin: elList.innerHTML.includes('class="spin"'),
                otherCardDisabled: /data-stinst="item-b"[^>]*disabled/.test(elList.innerHTML),
                msgText: elMsg.textContent,
                jobEnded: !!ST.data.jobs['item-a'].ended,
                jobError: ST.data.jobs['item-a'].error || '',
              };

              console.log(JSON.stringify({ initialHasSpin, initialOtherCardDisabled, afterOne, afterTwo, afterThree, unhandled }));
            })();
            """
        )
        self.assertTrue(res["initialHasSpin"])
        self.assertTrue(res["initialOtherCardDisabled"])
        self.assertTrue(res["afterOne"]["running"])
        self.assertTrue(res["afterOne"]["hasTimer"])
        self.assertFalse(res["afterOne"]["hasPollErr"])
        self.assertTrue(res["afterTwo"]["running"])
        self.assertTrue(res["afterTwo"]["hasTimer"])
        self.assertFalse(res["afterTwo"]["hasPollErr"])

        self.assertFalse(res["afterThree"]["running"])
        self.assertFalse(res["afterThree"]["hasTimer"])
        self.assertTrue(res["afterThree"]["hasPollErr"])
        self.assertFalse(res["afterThree"]["hasSpin"])
        self.assertFalse(res["afterThree"]["otherCardDisabled"])
        self.assertIn("Connection lost", res["afterThree"]["msgText"])
        self.assertTrue(res["afterThree"]["jobEnded"])
        self.assertIn("Lost connection", res["afterThree"]["jobError"])
        self.assertEqual(res["unhandled"], [])

    def test_bug_net_02_store_updates_shows_warning_instead_of_up_to_date_on_item_errors(self):
        res = _run_node_ui(
            self._store_harness()
            + r"""
            (async () => {
              ST.data = {
                items: [{ id: 'item-a', name: 'Item A', vendor: 'Vendor', about: 'Desc', kind: 'effect', formats: ['VST3'], licence: 'MIT', open_source: true, verification: 'github', source: { type: 'github', repo: 'x/y' }, homepage: 'https://example.org', macos_arm64: true }],
                status: { 'item-a': { installed: true, version: '1.0' } },
                jobs: {},
                plugin_types: [],
              };

              const clickUpd = async () => {
                for (const fn of listeners.click || []) {
                  await fn({ target: btnUpd, preventDefault() {} });
                }
                await flush();
              };

              // 1. All items return error (offline/GitHub unreachable): must NOT say "Up to date"
              getImpl = async () => ({ 'item-a': { error: 'could not reach GitHub: timed out' } });
              await clickUpd();
              const offlineCase = {
                btnText: btnUpd.textContent,
                btnDisabled: btnUpd.disabled,
                checking: ST.checking,
                listHasErr: elList.innerHTML.includes('stupderr'),
                listHtml: elList.innerHTML,
                msgText: elMsg.textContent,
              };

              // 2. Mixed: 1 update + 1 error
              elMsg.textContent = '';
              getImpl = async () => ({
                'item-a': { update: true, latest: '2.0' },
                'item-b': { error: 'could not reach GitHub' },
              });
              await clickUpd();
              const partialCase = {
                btnText: btnUpd.textContent,
                btnDisabled: btnUpd.disabled,
                listHasErr: elList.innerHTML.includes('stupderr'),
                msgText: elMsg.textContent,
              };

              // 3. Clean up-to-date response (no errors)
              elMsg.textContent = '';
              getImpl = async () => ({ 'item-a': { installed: '1.0', latest: '1.0', update: false } });
              await clickUpd();
              const cleanCase = {
                btnText: btnUpd.textContent,
                btnDisabled: btnUpd.disabled,
                listHasErr: elList.innerHTML.includes('stupderr'),
              };

              // 4. Network abort on /api/store/updates itself
              elMsg.textContent = '';
              getImpl = async () => { throw new Error('Network offline'); };
              await clickUpd();
              const rejectCase = {
                btnText: btnUpd.textContent,
                btnDisabled: btnUpd.disabled,
                listHasErr: elList.innerHTML.includes('stupderr'),
                msgText: elMsg.textContent,
              };

              console.log(JSON.stringify({ offlineCase, partialCase, cleanCase, rejectCase, unhandled }));
            })();
            """
        )
        self.assertNotEqual(res["offlineCase"]["btnText"], "Up to date")
        self.assertEqual(res["offlineCase"]["btnText"], "Update check failed")
        self.assertFalse(res["offlineCase"]["btnDisabled"])
        self.assertFalse(res["offlineCase"]["checking"])
        self.assertTrue(res["offlineCase"]["listHasErr"])
        self.assertIn("timed out", res["offlineCase"]["msgText"])

        self.assertIn("1 update", res["partialCase"]["btnText"])
        self.assertIn("failed", res["partialCase"]["btnText"])
        self.assertTrue(res["partialCase"]["listHasErr"])

        self.assertEqual(res["cleanCase"]["btnText"], "Up to date")
        self.assertFalse(res["cleanCase"]["listHasErr"])

        self.assertEqual(res["rejectCase"]["btnText"], "Update check failed")
        self.assertFalse(res["rejectCase"]["btnDisabled"])
        self.assertTrue(res["rejectCase"]["listHasErr"])
        self.assertIn("Network offline", res["rejectCase"]["msgText"])
        self.assertEqual(res["unhandled"], [])


class TestOfflineChatUi(unittest.TestCase):
    def _chat_harness(self) -> str:
        return r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const APP_DIR = __APP_DIR__;

const unhandled = [];
process.on('unhandledRejection', (err) => { unhandled.push(String(err)); });

global.setInterval = () => 1;
global.setTimeout = () => 1;

const listeners = {};
const elMsg = { innerHTML: '', textContent: '' };
const elMain = { innerHTML: '' };
const elClisten = { id: 'clisten', value: 'gemini' };
const elCstop = { id: 'cstop', disabled: false, textContent: 'Stop', dataset: {}, closest(sel) { return sel.includes('button') ? this : null; } };
const elChatOk = { id: '', disabled: false, textContent: 'Send it', dataset: { chatok: 'ask-1' }, closest(sel) { return sel.includes('button') ? this : null; } };

global.showMsg = (text, kind) => {
  elMsg.textContent = text || '';
  elMsg.innerHTML = text ? `<div class="banner${kind !== 'ok' && kind !== 'hint' ? ' bad' : ''}">${text}</div>` : '';
};
global.alert = (t) => showMsg(t);
global.esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
global.S = { view: 'chat', state: { chooser: true } };
global.$ = (sel) => {
  if (sel === '#main') return elMain;
  if (sel === '#clisten') return elClisten;
  if (sel === '#cstop') return elCstop;
  if (sel === '#msg') return elMsg;
  return null;
};
global.document = {
  activeElement: null,
  head: { appendChild() {} },
  createElement() { return {}; },
  addEventListener(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
};

let getImpl = async () => ({ items: [], total: 0, busy: false, pending: null, settings: null, usage: null });
let postImpl = async () => ({});
global.get = (u) => getImpl(u);
global.post = (u, b) => postImpl(u, b);

const src = fs.readFileSync(path.join(APP_DIR, 'chat.js'), 'utf8').replace('chatPoll(true).catch(() => {});', '');
vm.runInThisContext(src, { filename: 'chat.js' });
const flush = () => new Promise((r) => setImmediate(r));
""".replace("__APP_DIR__", json.dumps(str(APP)))

    def test_bug_net_04_clisten_change_catches_error_and_displays_in_msg(self):
        res = _run_node_ui(
            self._chat_harness()
            + r"""
            (async () => {
              C.settings = {
                provider: 'openai',
                providers: [{ id: 'openai', label: 'OpenAI', model: 'gpt-4o', key_hint: 'sk-…12', default_model: 'gpt-4o' }],
                budget_tokens: 400000,
                listen: { provider: '', options: [{ id: 'gemini', label: 'Gemini', model: 'gemini-2.5-flash', picks: [] }] },
              };
              C.lopen = true;
              postImpl = async () => { throw new Error('App disconnected'); };

              for (const fn of listeners.change || []) {
                fn({ target: elClisten });
              }
              await flush();
              await flush();

              console.log(JSON.stringify({
                msgText: elMsg.textContent,
                mainHasListenSelect: elMain.innerHTML.includes('id="clisten"'),
                unhandled,
              }));
            })();
            """
        )
        self.assertIn("App disconnected", res["msgText"])
        self.assertTrue(res["mainHasListenSelect"])
        self.assertEqual(res["unhandled"], [])

    def test_bug_net_05_cstop_and_chatok_restore_buttons_when_offline(self):
        res = _run_node_ui(
            self._chat_harness()
            + r"""
            (async () => {
              C.settings = {
                provider: 'openai',
                providers: [{ id: 'openai', label: 'OpenAI', model: 'gpt-4o', key_hint: 'sk-…12', default_model: 'gpt-4o' }],
                budget_tokens: 400000,
                listen: { provider: '', options: [] },
              };
              C.busy = true;
              C.stopping = false;
              C.pending = { id: 'ask-1' };
              C.items = [{ kind: 'ask', id: 'ask-1', what: 'listen', text: 'mix.wav', options: [] }];

              // 1. #cstop rejects offline
              let rejectStop;
              postImpl = async (u) => {
                if (u === '/api/chat/stop') {
                  await new Promise((_, rej) => { rejectStop = rej; });
                }
                throw new Error('Offline');
              };
              const stopDispatch = Promise.all((listeners.click || []).map((fn) => fn({ target: elCstop })));
              await flush();
              const duringStop = {
                stopping: C.stopping,
                htmlDisabled: /id="cstop"[^>]*disabled/.test(elMain.innerHTML),
                htmlStoppingText: elMain.innerHTML.includes('Stopping…'),
              };
              rejectStop(new Error('Cannot reach app'));
              await stopDispatch;
              await flush();
              const afterStopError = {
                stopping: C.stopping,
                btnDisabled: elCstop.disabled,
                btnText: elCstop.textContent,
                htmlStopEnabled: /<button id="cstop"\s*>Stop<\/button>/.test(elMain.innerHTML),
                msgText: elMsg.textContent,
              };

              // 2. [data-chatok] ("Send it") rejects offline
              elMsg.textContent = '';
              let rejectAnswer;
              postImpl = async (u) => {
                if (u === '/api/chat/answer') {
                  await new Promise((_, rej) => { rejectAnswer = rej; });
                }
                throw new Error('Offline');
              };
              const okDispatch = Promise.all((listeners.click || []).map((fn) => fn({ target: elChatOk })));
              await flush();
              const duringOk = { btnDisabled: elChatOk.disabled };
              rejectAnswer(new Error('Network offline'));
              await okDispatch;
              await flush();
              const afterOkError = {
                btnDisabled: elChatOk.disabled,
                btnText: elChatOk.textContent,
                htmlHasEnabledSendIt: /data-chatok="ask-1"[^>]*>Send it<\/button>/.test(elMain.innerHTML),
                msgText: elMsg.textContent,
              };

              console.log(JSON.stringify({ duringStop, afterStopError, duringOk, afterOkError, unhandled }));
            })();
            """
        )
        self.assertTrue(res["duringStop"]["stopping"])
        self.assertTrue(res["duringStop"]["htmlDisabled"])
        self.assertTrue(res["duringStop"]["htmlStoppingText"])

        self.assertFalse(res["afterStopError"]["stopping"])
        self.assertFalse(res["afterStopError"]["btnDisabled"])
        self.assertEqual(res["afterStopError"]["btnText"], "Stop")
        self.assertTrue(res["afterStopError"]["htmlStopEnabled"])
        self.assertIn("Cannot reach app", res["afterStopError"]["msgText"])

        self.assertTrue(res["duringOk"]["btnDisabled"])
        self.assertFalse(res["afterOkError"]["btnDisabled"])
        self.assertEqual(res["afterOkError"]["btnText"], "Send it")
        self.assertTrue(res["afterOkError"]["htmlHasEnabledSendIt"])
        self.assertIn("Network offline", res["afterOkError"]["msgText"])
        self.assertEqual(res["unhandled"], [])


if __name__ == "__main__":
    unittest.main()
