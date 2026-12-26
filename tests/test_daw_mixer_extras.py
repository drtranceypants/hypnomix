"""Tests for Mixer extras: pre/post fader send toggle, exclusive solo + clear all solos,
group add/remove with confirm, and group shared flags (gain, relative, mute, solo)."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)


def _run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    res = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True, encoding="utf-8",
        check=False, timeout=_timeouts.scaled(120),
    )
    if res.returncode != 0:
        raise AssertionError(f"node failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    return json.loads(res.stdout)


HARNESS = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = %s;

class ClassList {
  constructor(el) { this.el = el; this._set = new Set(); }
  add(...cs) { cs.filter(Boolean).forEach((c) => this._set.add(c)); }
  remove(...cs) { cs.forEach((c) => this._set.delete(c)); }
  toggle(c, force) {
    const on = force === undefined ? !this._set.has(c) : !!force;
    if (on) this._set.add(c); else this._set.delete(c);
    return on;
  }
  contains(c) { return this._set.has(c); }
}

class El {
  constructor(tag) {
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.parentNode = null;
    this.attributes = {};
    this.dataset = {};
    this.style = { setProperty: () => {} };
    this.classList = new ClassList(this);
    this.listeners = {};
    this._text = '';
    this.textWrites = 0;
    this.disabled = false;
    this.checked = false;
    this.value = '';
    this.scrollLeft = 0;
    this.clientWidth = 80;
    this.clientHeight = 120;
  }
  set id(v) { this._id = v; this.attributes.id = v; }
  get id() { return this._id || ''; }
  set className(v) {
    this.classList = new ClassList(this);
    String(v || '').split(/\s+/).filter(Boolean).forEach((c) => this.classList.add(c));
  }
  get className() { return [...this.classList._set].join(' '); }
  set textContent(v) { this.textWrites++; this._text = String(v == null ? '' : v); this.children = []; }
  get textContent() { return this._text + this.children.map((c) => (typeof c === 'string' ? c : c.textContent)).join(''); }
  set innerHTML(v) { this._text = String(v || ''); this.children = []; }
  append(...nodes) {
    for (const n of nodes) {
      if (n == null || n === false) continue;
      if (typeof n === 'string') this._text += n;
      else { n.parentNode = this; this.children.push(n); }
    }
  }
  appendChild(n) { this.append(n); return n; }
  prepend(...nodes) {
    for (const n of [...nodes].reverse()) {
      if (n == null || n === false) continue;
      if (typeof n === 'string') this._text = n + this._text;
      else { n.parentNode = this; this.children.unshift(n); }
    }
  }
  insertBefore(n, ref) {
    if (!n) return;
    n.parentNode = this;
    const i = ref ? this.children.indexOf(ref) : -1;
    if (i >= 0) this.children.splice(i, 0, n); else this.children.push(n);
  }
  remove() {
    if (this.parentNode) {
      const i = this.parentNode.children.indexOf(this);
      if (i >= 0) this.parentNode.children.splice(i, 1);
      this.parentNode = null;
    }
  }
  setAttribute(k, v) {
    this.attributes[k] = String(v);
    if (k === 'id') this._id = String(v);
    if (k === 'class') this.className = String(v);
    if (k.startsWith('data-')) {
      const dk = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
      this.dataset[dk] = String(v);
    }
  }
  getAttribute(k) { return this.attributes[k]; }
  addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
  removeEventListener(ev, fn) { this.listeners[ev] = (this.listeners[ev] || []).filter((f) => f !== fn); }
  contains(node) {
    if (node === this) return true;
    return this.children.some((c) => c && typeof c === 'object' && c.contains(node));
  }
  closest(sel) {
    const parts = String(sel || '').split(',').map((s) => s.trim()).filter(Boolean);
    for (let cur = this; cur; cur = cur.parentNode) {
      if (parts.some((p) => cur._matches(p))) return cur;
    }
    return null;
  }
  getBoundingClientRect() { return { left: 20, top: 20, right: 100, bottom: 40, width: 80, height: 20 }; }
  _matches(sel) {
    if (sel.startsWith('#')) return this.id === sel.slice(1);
    const parts = sel.split(/(?=[.#\[])/);
    for (const p of parts) {
      if (p.startsWith('.')) { if (!this.classList.contains(p.slice(1))) return false; }
      else if (p.startsWith('#')) { if (this.id !== p.slice(1)) return false; }
      else if (p.startsWith('[')) {
        const m = p.match(/^\[([^=\]]+)(?:="([^"]*)")?\]$/);
        if (!m) return false;
        const val = this.attributes[m[1]];
        if (m[2] !== undefined ? val !== m[2] : val === undefined) return false;
      } else if (p) {
        if (this.tagName !== p.toUpperCase()) return false;
      }
    }
    return true;
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = (node) => {
      for (const c of node.children) {
        if (c && typeof c === 'object') {
          if (c._matches(sel)) out.push(c);
          walk(c);
        }
      }
    };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  click(extra) {
    const ev = Object.assign({ altKey: false, shiftKey: false, metaKey: false, ctrlKey: false, stopPropagation() {}, preventDefault() {}, target: this }, extra || {});
    if (typeof this.onclick === 'function') this.onclick(ev);
    (this.listeners.click || []).forEach((fn) => fn(ev));
  }
  /* WebKit / WKWebView pointer click: fires pointerdown bubbling up to .strip (HX.selectPress -> sync).
     If any handler rewrites this.textContent during pointerdown, the hit-tested child Text node is detached
     before mouseup and WebKit suppresses the click event. */
  webkitPointerClick(extra) {
    const writesBefore = this.textWrites;
    let stopped = false;
    const downEv = Object.assign({
      button: 0, altKey: false, shiftKey: false, metaKey: false, ctrlKey: false,
      target: this,
      stopPropagation() { stopped = true; },
      preventDefault() {},
    }, extra || {});
    for (let cur = this; cur && !stopped; cur = cur.parentNode) {
      if (typeof cur.onpointerdown === 'function') cur.onpointerdown(downEv);
      (cur.listeners.pointerdown || []).forEach((fn) => fn(downEv));
    }
    if (this.textWrites > writesBefore) return false;
    this.click(extra);
    return true;
  }
  triggerChange() {
    const ev = { target: this, stopPropagation() {}, preventDefault() {} };
    if (typeof this.onchange === 'function') this.onchange(ev);
    (this.listeners.change || []).forEach((fn) => fn(ev));
  }
}

const body = new El('body');
const viewMixer = new El('section'); viewMixer.id = 'viewMixer';
const btnClearSolo = new El('button'); btnClearSolo.id = 'btnClearSolo'; btnClearSolo.disabled = true;
body.append(viewMixer, btnClearSolo);

const docListeners = {};
const document = {
  body,
  createElement: (tag) => new El(tag),
  createTextNode: (t) => String(t),
  querySelector: (sel) => body.querySelector(sel),
  querySelectorAll: (sel) => body.querySelectorAll(sel),
  addEventListener: (ev, fn) => { (docListeners[ev] = docListeners[ev] || []).push(fn); },
  removeEventListener: () => {},
};

const ctx = {
  window: null,
  document,
  location: { protocol: 'http:', port: '8000' },
  performance: { now: () => 0 },
  innerWidth: 1200,
  setTimeout: (fn) => { return 1; },
  clearTimeout: () => {},
  addEventListener: () => {},
  removeEventListener: () => {},
  Float32Array,
  Math, JSON, Object, Array, Set, Map, WeakMap, Promise, Error, RegExp, String, Number, Boolean, isFinite,
  console,
};
ctx.window = ctx;
vm.createContext(ctx);

for (const name of ['util.js', 'mcp.js', 'mock.js', 'store.js']) {
  const src = fs.readFileSync(path.join(ROOT, 'js', name), 'utf8');
  vm.runInContext(src, ctx, { filename: name });
}

const HX = ctx.HX;
HX.watchVisible = () => {};
HX.unwatchVisible = () => {};
HX.isVisible = () => true;
HX.onFrame = () => {};
HX.toast = () => {};
HX.modalOpen = () => false;
HX.liveEngine = { PALETTE: ['#d9967a'], ref: () => null, send: () => undefined, touch: () => {}, afterChange: () => {}, quiet: async () => ({ groups: [] }) };

for (const name of ['mixer.js', 'groups.js']) {
  const src = fs.readFileSync(path.join(ROOT, 'js', name), 'utf8');
  vm.runInContext(src, ctx, { filename: name });
}

const calls = [];
let shares = { gain: false, relative: false, mute: false, solo: false };
HX.mcp.connected = true;
HX.mcp.tools = ['track_set_send_position', 'track_set_solo', 'group_list', 'group_create', 'group_add', 'group_remove', 'group_set', 'group_delete'];
HX.mcp.call = async (tool, args) => {
  calls.push({ tool, args });
  if (tool === 'group_set') {
    /* engine shape: the shared flags come back under "shares" */
    shares = Object.assign({}, shares, args); delete shares.group_id;
    return { group: { groupId: args.group_id, shares: Object.assign({}, shares) } };
  }
  return { ok: true };
};

HX.loadMock();
HX.allTracks().forEach((t) => { t.real = true; });
HX.mountMixer();

async function run() {
  const results = {};

  // 0. Real WebKit pointerdown -> click sequence on Mixer Solo & Pre/Post Send buttons
  const soloBtnsInit = viewMixer.querySelectorAll('.tog.s');
  const firstPosInit = viewMixer.querySelectorAll('.send-pos')[0];
  calls.length = 0;
  results.webkitSoloUnselectedClicked = soloBtnsInit[1].webkitPointerClick();
  await new Promise((r) => setImmediate(r));
  results.webkitSoloUnselectedState = HX.track('t2').solo;
  results.webkitSoloSelectedClicked = soloBtnsInit[1].webkitPointerClick();
  await new Promise((r) => setImmediate(r));
  results.webkitSoloSelectedState = HX.track('t2').solo;
  results.webkitSendPosClicked = firstPosInit.webkitPointerClick();
  await new Promise((r) => setImmediate(r));
  // Restore send pos back to Post so section 1 starts clean
  if (firstPosInit.textContent === 'Pre') {
    firstPosInit.click();
    await new Promise((r) => setImmediate(r));
  }
  calls.length = 0;

  // 1. Pre/post fader send toggle
  const firstPos = () => viewMixer.querySelectorAll('.send-pos')[0];
  results.initialSendPosText = firstPos().textContent;
  firstPos().click();
  await new Promise((r) => setImmediate(r));
  results.afterPreText = firstPos().textContent;
  results.afterPreCall = calls[calls.length - 1];
  firstPos().click();
  await new Promise((r) => setImmediate(r));
  results.afterPostText = firstPos().textContent;
  results.afterPostCall = calls[calls.length - 1];

  // 2. Exclusive solo (Alt-click) + Clear all solos
  calls.length = 0;
  const soloBtns = viewMixer.querySelectorAll('.tog.s');
  // Solo t1 and t2 normally
  soloBtns[0].click({ altKey: false });
  soloBtns[1].click({ altKey: false });
  await new Promise((r) => setImmediate(r));
  results.clearSoloLitAfterTwo = btnClearSolo.classList.contains('on') && !btnClearSolo.disabled;

  // Alt-click t3 -> exclusive solo: unsolos t1 & t2, solos t3 in one history entry
  const histBefore = HX.S.history.length;
  calls.length = 0;
  soloBtns[2].click({ altKey: true });
  await new Promise((r) => setImmediate(r));
  results.exclusiveSoloHistoryDelta = HX.S.history.length - histBefore;
  results.exclusiveSoloTracks = HX.allTracks().filter((t) => t.solo).map((t) => t.id);
  results.exclusiveSoloCalls = calls.slice();

  // Clear all solos
  calls.length = 0;
  btnClearSolo.click();
  await new Promise((r) => setImmediate(r));
  results.afterClearSoloTracks = HX.allTracks().filter((t) => t.solo).map((t) => t.id);
  results.afterClearSoloLit = btnClearSolo.classList.contains('on');
  results.afterClearSoloDisabled = btnClearSolo.disabled;
  results.clearSoloCalls = calls.slice();

  // 3a. Settings: Exclusive Solo and Exclusive Arm (Cmd/Ctrl-click adds one)
  HX.settings = { get: (sec, key) => key === 'exclusive_solo' || key === 'exclusive_arm' };
  const armed = () => HX.allTracks().filter((t) => t.arm).map((t) => t.id), soloed = () => HX.allTracks().filter((t) => t.solo).map((t) => t.id);
  await HX.soloTrack(HX.track('t1'), false, {});
  await HX.soloTrack(HX.track('t2'), false, {});
  results.setSoloOne = soloed();
  await HX.soloTrack(HX.track('t1'), false, { metaKey: true });
  results.setSoloAdd = soloed();
  await HX.clearAllSolos();
  await HX.armTrack(HX.track('t1'), {});
  await HX.armTrack(HX.track('t2'), {});
  results.setArmOne = armed();
  await HX.armTrack(HX.track('t1'), { ctrlKey: true });
  results.setArmAdd = armed();
  await HX.armTrack(HX.track('t1'), {});
  await HX.armTrack(HX.track('t2'), {});
  results.setArmNone = armed();
  delete HX.settings;

  // 3b. Exclusive (Alt-click) solo on a group bus solos bus + its members and unsolos others
  const gSolo = { groupId: 'gs', name: 'DrumBus', busId: 'r1', folded: false, members: [{ trackId: 't1' }, { trackId: 't2' }] };
  HX.groups.list = [gSolo];
  HX.groups.byBus = new Map([['r1', gSolo]]);
  HX.groups.byMember = new Map([['t1', gSolo], ['t2', gSolo]]);
  HX.track('t3').solo = true;
  HX.track('r1').solo = false;
  HX.track('t1').solo = false;
  HX.track('t2').solo = false;
  calls.length = 0;
  await HX.soloTrack(HX.track('r1'), true);
  results.groupBusExclusiveSoloIds = HX.allTracks().filter((t) => t.solo).map((t) => t.id).sort();
  await HX.clearAllSolos();

  // 3 & 4. Groups: shared flags (group_set), add member (group_add), remove member with confirm (group_remove)
  const g = { groupId: 'g1', name: 'Vocals', busId: 'r1', folded: false, gain: false, relative: false, mute: false, solo: false, members: [{ trackId: 't1' }] };
  HX.groups.list = [g];
  HX.groups.byBus = new Map([['r1', g]]);
  HX.groups.byMember = new Map([['t1', g]]);
  HX.loadFromEngine = null; // stay on mock session

  const pop = HX.groups.openMenu(g, btnClearSolo);
  const flagBoxes = pop.querySelectorAll('input[type="checkbox"]');
  results.flagOrder = flagBoxes.map((b) => b.attributes['data-flag']);

  calls.length = 0;
  for (const cb of flagBoxes) {
    cb.checked = true;
    cb.triggerChange();
    await new Promise((r) => setImmediate(r));
  }
  results.flagCalls = calls.slice();
  results.flagsAfter = [g.gain, g.relative, g.mute, g.solo];
  results.normFromShares = HX.groups.norm({ groupId: 'g2', shares: { gain: true, relative: false, mute: true, solo: false } });

  // Add member t2
  calls.length = 0;
  const sel = pop.querySelector('.grp-pop-sel');
  sel.value = 't2';
  pop.querySelector('.grp-pop-add').click();
  await new Promise((r) => setImmediate(r));
  results.addMemberCalls = calls.slice();
  results.membersAfterAdd = g.members.map((m) => m.trackId);

  // Remove member t1: first cancel confirm -> no call; then accept confirm -> confirm: true
  calls.length = 0;
  let confirmCount = 0;
  HX.confirm = async () => { confirmCount++; return false; };
  await HX.groups.removeMember(g, 't1');
  results.removeCancelledCalls = calls.slice();
  results.removeCancelledConfirmCount = confirmCount;

  HX.confirm = async () => { confirmCount++; return true; };
  await HX.groups.removeMember(g, 't1');
  results.removeConfirmedCalls = calls.slice();
  results.membersAfterRemove = g.members.map((m) => m.trackId);

  /* the last member: the engine dissolves the group and its bus, and the question says so */
  const bodies = [];
  HX.confirm = async (q, body) => { bodies.push(body); return true; };
  await HX.groups.removeMember(g, 't2');
  results.lastMemberBody = bodies[0] || '';

  console.log(JSON.stringify(results));
}
run().catch((e) => { console.error(e); process.exit(1); });
"""


class MixerExtrasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = _run_node(HARNESS % json.dumps(str(ROOT)))

    def test_mixer_solo_and_send_pos_survive_webkit_pointerdown_sync(self):
        self.assertTrue(self.res["webkitSoloUnselectedClicked"])
        self.assertTrue(self.res["webkitSoloUnselectedState"])
        self.assertTrue(self.res["webkitSoloSelectedClicked"])
        self.assertFalse(self.res["webkitSoloSelectedState"])
        self.assertTrue(self.res["webkitSendPosClicked"])
        self.assertEqual(self.res["groupBusExclusiveSoloIds"], ["r1", "t1", "t2"])

    def test_send_pre_post_fader_toggle(self):
        self.assertEqual(self.res["initialSendPosText"], "Post")
        self.assertEqual(self.res["afterPreText"], "Pre")
        self.assertEqual(
            self.res["afterPreCall"],
            {"tool": "track_set_send_position", "args": {"id": "t1", "sendIndex": 0, "postFader": False}},
        )
        self.assertEqual(self.res["afterPostText"], "Post")
        self.assertEqual(
            self.res["afterPostCall"],
            {"tool": "track_set_send_position", "args": {"id": "t1", "sendIndex": 0, "postFader": True}},
        )

    def test_exclusive_solo_and_clear_all_solos(self):
        self.assertTrue(self.res["clearSoloLitAfterTwo"])
        self.assertEqual(self.res["exclusiveSoloHistoryDelta"], 1)
        self.assertEqual(self.res["exclusiveSoloTracks"], ["t3"])
        self.assertEqual(
            self.res["exclusiveSoloCalls"],
            [
                {"tool": "track_set_solo", "args": {"id": "t1", "value": False}},
                {"tool": "track_set_solo", "args": {"id": "t2", "value": False}},
                {"tool": "track_set_solo", "args": {"id": "t3", "value": True}},
            ],
        )
        self.assertEqual(self.res["afterClearSoloTracks"], [])
        self.assertFalse(self.res["afterClearSoloLit"])
        self.assertTrue(self.res["afterClearSoloDisabled"])
        self.assertEqual(
            self.res["clearSoloCalls"],
            [{"tool": "track_set_solo", "args": {"id": "t3", "value": False}}],
        )

    def test_the_exclusive_switches_of_the_settings(self):
        self.assertEqual(self.res["setSoloOne"], ["t2"])
        self.assertEqual(self.res["setSoloAdd"], ["t1", "t2"])
        self.assertEqual(self.res["setArmOne"], ["t2"])
        self.assertEqual(self.res["setArmAdd"], ["t1", "t2"])
        self.assertEqual(self.res["setArmNone"], [])

    def test_group_shared_flags_and_members(self):
        self.assertEqual(self.res["flagOrder"], ["gain", "relative", "mute", "solo"])
        self.assertEqual(
            self.res["flagCalls"],
            [
                {"tool": "group_set", "args": {"group_id": "g1", "gain": True}},
                {"tool": "group_set", "args": {"group_id": "g1", "relative": True}},
                {"tool": "group_set", "args": {"group_id": "g1", "mute": True}},
                {"tool": "group_set", "args": {"group_id": "g1", "solo": True}},
            ],
        )
        self.assertEqual(self.res["flagsAfter"], [True, True, True, True])
        n = self.res["normFromShares"]
        self.assertEqual([n["gain"], n["relative"], n["mute"], n["solo"]], [True, False, True, False])
        self.assertEqual(
            self.res["addMemberCalls"],
            [{"tool": "group_add", "args": {"group_id": "g1", "track_ids": ["t2"]}}],
        )
        self.assertEqual(self.res["membersAfterAdd"], ["t1", "t2"])
        self.assertEqual(self.res["removeCancelledCalls"], [])
        self.assertEqual(self.res["removeCancelledConfirmCount"], 1)
        self.assertEqual(
            self.res["removeConfirmedCalls"],
            [{"tool": "group_remove", "args": {"group_id": "g1", "track_ids": ["t1"], "confirm": True}}],
        )
        self.assertEqual(self.res["membersAfterRemove"], ["t2"])
        self.assertIn("the group and its bus", self.res["lastMemberBody"])


if __name__ == "__main__":
    unittest.main()
