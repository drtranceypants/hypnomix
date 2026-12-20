"""Per-clip launch settings panel in Session view (cue_set_props): schema contract + mock-engine DOM tests."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)
REPO = Path(__file__).resolve().parent.parent
SHAPE = REPO / "tests" / "data" / "engine_tools_shape.json"


def _cue_set_props_schema():
    data = json.loads(SHAPE.read_text(encoding="utf-8"))
    tools = data.get("tools", data)
    for t in (tools.values() if isinstance(tools, dict) else tools):
        if t.get("name") == "cue_set_props":
            return t
    raise AssertionError("cue_set_props not found in engine_tools_shape.json")


PANEL_SCRIPT = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

class El {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.parentNode = null;
    this.dataset = {};
    this.style = { setProperty(k, v) { this[k] = v; } };
    this.attrs = {};
    this.listeners = {};
    this.hidden = false;
    this.value = '';
    this.checked = false;
    this.selected = false;
    this.tabIndex = 0;
    this._text = '';
    const classes = new Set();
    this._classes = classes;
    this.classList = {
      add: (...cs) => cs.forEach((c) => classes.add(c)),
      remove: (...cs) => cs.forEach((c) => classes.delete(c)),
      toggle: (c, on) => (on === undefined ? (classes.has(c) ? classes.delete(c) : classes.add(c)) : (on ? classes.add(c) : classes.delete(c))),
      contains: (c) => classes.has(c),
    };
  }
  get textContent() { return this._text; }
  set textContent(v) { this._text = String(v); }
  get innerHTML() { return ''; }
  set innerHTML(v) { this.children = []; this._text = ''; }
  get lastChild() { return this.children[this.children.length - 1] || null; }
  append(...nodes) {
    for (const n of nodes) {
      if (n == null || n === false) continue;
      if (typeof n === 'string' || typeof n === 'number') { this._text += String(n); continue; }
      n.parentNode = this;
      this.children.push(n);
      if (this.tagName === 'SELECT' && n.tagName === 'OPTION' && n.selected) this.value = n.value;
    }
  }
  setAttribute(k, v) {
    this.attrs[k] = String(v);
    if (k.startsWith('data-')) {
      const dk = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
      this.dataset[dk] = String(v);
    }
    if (k === 'value') this.value = String(v);
  }
  getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; }
  addEventListener(ev, fn) { (this.listeners[ev] || (this.listeners[ev] = [])).push(fn); }
  dispatch(ev, extra) {
    const e = Object.assign({ target: this, preventDefault() {}, stopPropagation() {} }, extra || {});
    for (const fn of (this.listeners[ev] || [])) fn(e);
  }
  click() { this.dispatch('click'); }
  focus() { document.activeElement = this; }
  scrollIntoView() {}
  contains(node) {
    let cur = node;
    while (cur) { if (cur === this) return true; cur = cur.parentNode; }
    return false;
  }
  closest(sel) {
    let cur = this;
    while (cur) {
      if (sel.startsWith('.') && cur.classList.contains(sel.slice(1))) return cur;
      cur = cur.parentNode;
    }
    return null;
  }
  querySelectorAll(sel) {
    const out = [];
    const match = (el) => {
      const propM = sel.match(/^\[data-prop="([^"]+)"\]$/);
      if (propM) return el.getAttribute('data-prop') === propM[1];
      if (sel.startsWith('.')) return el.classList.contains(sel.slice(1));
      return false;
    };
    const walk = (el) => {
      for (const c of el.children) { if (match(c)) out.push(c); walk(c); }
    };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}

const viewSession = new El('section');
const document = {
  activeElement: null,
  createElement: (tag) => new El(tag),
  querySelector: (sel) => sel === '#viewSession' ? viewSession : null,
};

const listeners = {};
const calls = [];
const mockSlot = {
  slot: 0, empty: false, name: 'Demo Loop', regionId: 'r1', state: 'stopped',
  launchStyle: 'oneshot', quantize: 'bar', followAction: 'again',
  jumpTargets: [], followAction2: 'none', jumpTargets2: [],
  followProbability: 100, followCount: 1, followLengthBars: 0,
  gainDb: -1.5, stretchable: false, tempo: 120, beats: 4, cueIsolated: false,
};

const HX = {
  S: {
    ui: { view: 'session', trackId: 't1', clipId: null },
    session: {
      tempo: 120, sampleRate: 48000,
      tracks: [{ id: 't1', name: 'Drums', kind: 'audio', color: '#c8b37c', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} }],
      master: { id: 'm', name: 'Master', faderDb: 0, meter: {} },
    },
    scenes: [], launched: {},
  },
  $: (sel, root) => (root ? root.querySelector(sel) : document.querySelector(sel)),
  $$: (sel, root) => (root ? root.querySelectorAll(sel) : []),
  h(spec, attrs, ...children) {
    const parts = spec.split('.');
    const el = new El(parts[0]);
    for (let i = 1; i < parts.length; i++) el.classList.add(parts[i]);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
        else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v);
      }
    }
    el.append(...children);
    return el;
  },
  on(ev, fn) { (listeners[ev] || (listeners[ev] = [])).push(fn); },
  emit(ev, data) { for (const fn of (listeners[ev] || [])) fn(data); },
  onFrame() {},
  track: (id) => id === 'm' ? HX.S.session.master : HX.S.session.tracks.find((t) => t.id === id),
  isTrackSelected: (id) => HX.S.ui.trackId === id,
  select(tid, cid) { HX.S.ui.trackId = tid; HX.S.ui.clipId = cid || null; HX.emit('select'); },
  bindDrag() {},
  markHeld() {},
  fmtDb: (v) => String(v),
  fmtPan: (v) => String(v),
  toast() {},
  log() {},
  mcp: {
    connected: true,
    has: (name) => ['cue_list', 'cue_set_props', 'cue_launch', 'cue_stop', 'scene_launch', 'cue_set_clip'].includes(name),
    async call(name, args) {
      calls.push({ name, args });
      if (name === 'cue_list') {
        return { scenes: 8, sample: 0, rolling: false, sampleRate: 48000, tracks: [{ trackId: 't1', name: 'Drums', dataType: 'audio', playingSlot: -1, slots: [Object.assign({}, mockSlot)] }] };
      }
      if (name === 'cue_set_props') {
        const map = {
          name: 'name', launch_style: 'launchStyle', quantize: 'quantize',
          follow_action: 'followAction', jump_targets: 'jumpTargets',
          follow_action2: 'followAction2', jump_targets2: 'jumpTargets2',
          follow_probability: 'followProbability', follow_count: 'followCount',
          follow_length_bars: 'followLengthBars', gain_db: 'gainDb',
          stretchable: 'stretchable', tempo: 'tempo', beats: 'beats',
          cue_isolated: 'cueIsolated',
        };
        for (const [k, v] of Object.entries(args)) {
          if (map[k]) mockSlot[map[k]] = v;
        }
        return { ok: true };
      }
      return {};
    },
  },
};

const ctx = {
  window: { HX },
  HX,
  document,
  performance: { now: () => Date.now() },
  setTimeout: () => 1,
  clearTimeout: () => {},
  WeakMap, Set, Map, Array, Object, Number, String, Boolean, Math, Date,
};
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), ctx);

(async () => {
  HX.mountSession();
  /* feed initial cue_list state */
  HX.cues.tracks = { t1: { playingSlot: -1, slots: { 0: Object.assign({}, mockSlot) }, name: 'Drums', dataType: 'audio' } };
  HX.emit('cues-structure');

  const panel = viewSession.querySelector('.cue-props');
  assert.strictEqual(panel.hidden, true, 'panel hidden when no cue slot selected');

  /* select slot 0 on t1 */
  HX.select('t1', 'cue:t1:0');
  assert.strictEqual(panel.hidden, false, 'panel visible when filled cue slot selected');

  /* check current values shown */
  assert.strictEqual(panel.querySelector('[data-prop="name"]').value, 'Demo Loop');
  assert.strictEqual(panel.querySelector('[data-prop="launch_style"]').value, 'oneshot');
  assert.strictEqual(panel.querySelector('[data-prop="quantize"]').value, 'bar');
  assert.strictEqual(panel.querySelector('[data-prop="follow_action"]').value, 'again');
  assert.strictEqual(panel.querySelector('[data-prop="gain_db"]').value, '-1.5');
  assert.strictEqual(panel.querySelector('[data-prop="stretchable"]').checked, false);
  assert.strictEqual(panel.querySelector('[data-prop="cue_isolated"]').checked, false);

  /* invalid combinations NOT offered */
  assert.strictEqual(panel.querySelector('[data-prop="jump_targets"]'), null, 'jump_targets hidden when follow_action != jump');
  assert.strictEqual(panel.querySelector('[data-prop="follow_probability"]'), null, 'follow_probability hidden when follow_action2 == none');
  assert.strictEqual(panel.querySelector('[data-prop="tempo"]'), null, 'tempo hidden when stretchable == false');
  assert.strictEqual(panel.querySelector('[data-prop="beats"]'), null, 'beats hidden when stretchable == false');

  async function setField(prop, val, ev = 'change') {
    calls.length = 0;
    const el = panel.querySelector(`[data-prop="${prop}"]`);
    assert(el, `control for ${prop} should exist`);
    if (el.attrs.type === 'checkbox') el.checked = val;
    else el.value = String(val);
    el.dispatch(ev);
    await new Promise((r) => setImmediate(r));
    return JSON.parse(JSON.stringify(calls.filter((c) => c.name === 'cue_set_props')));
  }

  /* each field sends ONE cue_set_props call */
  let sent = await setField('name', 'Kick Loop');
  assert.deepStrictEqual(sent, [{ name: 'cue_set_props', args: { track_id: 't1', slot: 0, name: 'Kick Loop' } }]);

  sent = await setField('launch_style', 'toggle');
  assert.deepStrictEqual(sent, [{ name: 'cue_set_props', args: { track_id: 't1', slot: 0, launch_style: 'toggle' } }]);

  sent = await setField('quantize', 'beat');
  assert.deepStrictEqual(sent, [{ name: 'cue_set_props', args: { track_id: 't1', slot: 0, quantize: 'beat' } }]);

  /* tooltip updated with new values */
  const slotEl = viewSession.querySelector('.slot');
  assert(slotEl.dataset.info.includes('Kick Loop'), 'tooltip has new name');
  assert(slotEl.dataset.info.includes('on the next beat'), 'tooltip has new quantize');
  assert(slotEl.dataset.info.includes('toggle'), 'tooltip has new launch style');

  /* follow_action = jump reveals jump_targets */
  sent = await setField('follow_action', 'jump');
  assert.deepStrictEqual(sent, [{ name: 'cue_set_props', args: { track_id: 't1', slot: 0, follow_action: 'jump', jump_targets: [1] } }]);
  const jumps = panel.querySelector('[data-prop="jump_targets"]');
  assert(jumps, 'jump_targets shown when follow_action === jump');
  calls.length = 0;
  jumps.children[2].click(); /* slot 3 -> index 2 */
  await new Promise((r) => setImmediate(r));
  assert.deepStrictEqual(JSON.parse(JSON.stringify(calls.filter((c) => c.name === 'cue_set_props'))), [{ name: 'cue_set_props', args: { track_id: 't1', slot: 0, follow_action: 'jump', jump_targets: [1, 2] } }]);

  /* follow_action2 = jump reveals jump_targets2 and follow_probability */
  sent = await setField('follow_action2', 'jump');
  assert.deepStrictEqual(sent, [{ name: 'cue_set_props', args: { track_id: 't1', slot: 0, follow_action2: 'jump', jump_targets2: [1] } }]);
  const jumps2 = panel.querySelector('[data-prop="jump_targets2"]');
  assert(jumps2, 'jump_targets2 shown when follow_action2 === jump');
  calls.length = 0;
  jumps2.children[4].click(); /* slot 5 -> index 4 */
  await new Promise((r) => setImmediate(r));
  assert.deepStrictEqual(JSON.parse(JSON.stringify(calls.filter((c) => c.name === 'cue_set_props'))), [{ name: 'cue_set_props', args: { track_id: 't1', slot: 0, follow_action2: 'jump', jump_targets2: [1, 4] } }]);

  /* the last jump target cannot be taken away (the engine refuses a jump with none) */
  panel.querySelector('[data-prop="jump_targets2"]').children[1].click();
  await new Promise((r) => setImmediate(r));
  const j2 = panel.querySelector('[data-prop="jump_targets2"]');
  assert.strictEqual(j2.children[4].getAttribute('aria-pressed'), 'true');
  calls.length = 0;
  j2.children[4].click();
  await new Promise((r) => setImmediate(r));
  assert.strictEqual(calls.filter((c) => c.name === 'cue_set_props').length, 0, 'no call empties the jump targets');

  sent = await setField('follow_probability', 60);
  assert.deepStrictEqual(sent, [{ name: 'cue_set_props', args: { track_id: 't1', slot: 0, follow_probability: 60 } }]);

  sent = await setField('follow_count', 4);
  assert.deepStrictEqual(sent, [{ name: 'cue_set_props', args: { track_id: 't1', slot: 0, follow_count: 4 } }]);

  sent = await setField('follow_length_bars', 2);
  assert.deepStrictEqual(sent, [{ name: 'cue_set_props', args: { track_id: 't1', slot: 0, follow_length_bars: 2 } }]);

  /* follow_action = none hides all follow sub-controls */
  sent = await setField('follow_action', 'none');
  assert.deepStrictEqual(sent, [{ name: 'cue_set_props', args: { track_id: 't1', slot: 0, follow_action: 'none' } }]);
  assert.strictEqual(panel.querySelector('[data-prop="follow_action2"]'), null);
  assert.strictEqual(panel.querySelector('[data-prop="follow_count"]'), null);
  assert.strictEqual(panel.querySelector('[data-prop="follow_length_bars"]'), null);

  /* gain_db, stretchable, tempo, beats, cue_isolated */
  sent = await setField('gain_db', -3);
  assert.deepStrictEqual(sent, [{ name: 'cue_set_props', args: { track_id: 't1', slot: 0, gain_db: -3 } }]);

  sent = await setField('stretchable', true);
  assert.deepStrictEqual(sent, [{ name: 'cue_set_props', args: { track_id: 't1', slot: 0, stretchable: true } }]);

  sent = await setField('tempo', 128);
  assert.deepStrictEqual(sent, [{ name: 'cue_set_props', args: { track_id: 't1', slot: 0, tempo: 128 } }]);

  sent = await setField('beats', 8);
  assert.deepStrictEqual(sent, [{ name: 'cue_set_props', args: { track_id: 't1', slot: 0, beats: 8 } }]);

  /* out-of-range beats (0 is forbidden by exclusiveMinimum: 0) does NOT send */
  sent = await setField('beats', 0);
  assert.deepStrictEqual(sent, [], 'beats=0 must be rejected');

  sent = await setField('cue_isolated', true);
  assert.deepStrictEqual(sent, [{ name: 'cue_set_props', args: { track_id: 't1', slot: 0, cue_isolated: true } }]);

  /* follow length as the engine reports it (useFollowLength + followLength.bars) */
  HX.cues.tracks.t1.slots[0] = { slot: 0, empty: false, name: 'Demo Loop', regionId: 'r1', state: 'stopped', launchStyle: 'oneshot', quantize: 'bar', followAction: 'again', followAction2: 'none', followProbability: 0, followCount: 1, useFollowLength: true, followLength: { bars: 8, beats: 0, ticks: 0 }, jumpTargets: [], gainDb: 0, stretchable: false, cueIsolated: false, tempo: 120 };
  HX.emit('cues-structure');
  assert.strictEqual(panel.querySelector('[data-prop="follow_length_bars"]').value, '8');

  /* a blocked edit (an export running) sends nothing, is said, and the panel goes back to the slot's setting */
  const toasts = [];
  HX.toast = (m) => toasts.push(m);
  HX.editBlocked = () => 'An export is running';
  sent = await setField('launch_style', 'gate');
  assert.deepStrictEqual(sent, [], 'a blocked edit sends nothing');
  assert.deepStrictEqual(toasts, ['An export is running']);
  assert.strictEqual(panel.querySelector('[data-prop="launch_style"]').value, 'oneshot', 'the select goes back');
  HX.editBlocked = () => '';

  console.log('OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""


class CuePropsSchema(unittest.TestCase):
    def test_clips_js_covers_every_cue_set_props_field_and_enum(self):
        schema = _cue_set_props_schema()
        props = schema["properties"]
        clips_src = (ROOT / "js" / "clips.js").read_text(encoding="utf-8")
        cues_src = (ROOT / "js" / "cues.js").read_text(encoding="utf-8")
        self.assertIn("cue_set_props", cues_src)
        for field in props:
            if field in ("track_id", "slot"):
                self.assertIn(field, cues_src)
                continue
            self.assertIn(f"'{field}'", clips_src, f"missing field {field} in clips.js")
            if "enum" in props[field]:
                for val in props[field]["enum"]:
                    self.assertIn(f"'{val}'", clips_src, f"missing enum value {val} for {field}")


class CuePropsPanel(unittest.TestCase):
    def test_panel_renders_sends_and_guards_invalid_combinations(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not on PATH")
        cues_js = str(ROOT / "js" / "cues.js")
        clips_js = str(ROOT / "js" / "clips.js")
        script = PANEL_SCRIPT
        proc = subprocess.run([node, "-e", script, cues_js, clips_js], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(15))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("OK", proc.stdout)


GROUP_SLOT_SCRIPT = PANEL_SCRIPT.split("(async () => {")[0] + r"""
(async () => {
  const S = HX.S;
  S.session.tracks.push(
    { id: 'g', name: 'Drums Bus', kind: 'bus', isGroup: true, color: '#aa5', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    { id: 't2', name: 'Snare', kind: 'audio', color: '#5aa', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} });
  let folded = false;
  const grp = { busId: 'g', members: [{ trackId: 't1' }, { trackId: 't2' }] };
  HX.groups = { ofBus: (t) => (t && t.id === 'g' ? grp : null), hidden: (t) => folded && !!t && (t.id === 't1' || t.id === 't2') };
  HX.mcp.has = (name) => ['cue_list', 'cue_launch', 'cue_stop', 'scene_launch', 'cue_set_clip'].includes(name);
  HX.mountSession();
  const slot = (n, name) => ({ slot: n, empty: false, name, regionId: 'r' + name, state: 'stopped' });
  HX.cues.rows = 2;
  HX.cues.tracks = {
    t1: { playingSlot: -1, slots: { 0: slot(0, 'Kick') }, name: 'Drums', dataType: 'audio' },
    t2: { playingSlot: -1, slots: { 0: slot(0, 'Snr') }, name: 'Snare', dataType: 'audio' },
    g: { playingSlot: -1, slots: {}, name: 'Drums Bus', dataType: 'audio' },
  };
  HX.emit('cues-structure');
  const grid = viewSession.querySelectorAll('.sg')[0];
  assert.ok(/^repeat\(3, \d+px\) 176px$/.test(grid.style.gridTemplateColumns), 'columns are one fixed width, never stretched: ' + grid.style.gridTemplateColumns);
  const gs = viewSession.querySelectorAll('.group-slot');
  assert.strictEqual(gs.length, 1, 'only the row with member clips gets a group slot');
  calls.length = 0;
  gs[0].click();
  await new Promise((r) => setImmediate(r));
  assert.strictEqual(JSON.stringify(calls.filter((c) => c.name === 'cue_launch').map((c) => c.args)),
    JSON.stringify([{ track_id: 't1', slot: 0 }, { track_id: 't2', slot: 0 }]), 'the group slot launches every member clip in its row');
  const sceneCount = () => (/\((\d+) clips\)/.exec(viewSession.querySelectorAll('.scene')[0].getAttribute('data-info')) || [])[1];
  assert.strictEqual(String(sceneCount()), '2', 'unfolded: members count their own clips once');
  /* the empty group slot in row 2 stops the members, not the bus */
  const empties = viewSession.querySelectorAll('.empty').filter((el) => /members/.test(el.getAttribute('data-info') || ''));
  assert.strictEqual(empties.length, 1);
  calls.length = 0;
  empties[0].click();
  await new Promise((r) => setImmediate(r));
  assert.strictEqual(calls.filter((c) => c.name === 'cue_stop').map((c) => c.args.track_id).join(','), 't1,t2');
  folded = true;
  HX.cues.sig = 'x';
  HX.emit('cues-structure');
  assert.strictEqual(String(sceneCount()), '2', 'folded: the group slot counts the hidden members once');
  console.log('OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""


class GroupSlot(unittest.TestCase):
    def test_a_group_slot_launches_and_stops_its_members(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not on PATH")
        proc = subprocess.run([node, "-e", GROUP_SLOT_SCRIPT, str(ROOT / "js" / "cues.js"), str(ROOT / "js" / "clips.js")],
                              capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(15))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("OK", proc.stdout)


DJ_TAB_SCRIPT = PANEL_SCRIPT.split("(async () => {")[0] + r"""
(async () => {
  const detach = (n) => { if (n.parentNode) { const k = n.parentNode.children.indexOf(n); if (k >= 0) n.parentNode.children.splice(k, 1); } };
  El.prototype.appendChild = function (n) { detach(n); this.append(n); return n; };
  El.prototype.insertBefore = function (n, ref) { detach(n); n.parentNode = this; const k = this.children.indexOf(ref); this.children.splice(k < 0 ? this.children.length : k, 0, n); return n; };
  Object.defineProperty(El.prototype, 'nextSibling', { get() { const p = this.parentNode; return p ? p.children[p.children.indexOf(this) + 1] || null : null; } });
  const main = new El('div');
  const viewDj = new El('section'); viewDj.classList.add('view-dj');
  const after = new El('section');
  main.append(viewSession, viewDj, after);
  document.getElementById = (id) => (id === 'viewDj' ? viewDj : id === 'viewSession' ? viewSession : null);
  ctx.requestAnimationFrame = () => 0;
  const seen = [];
  HX.djActivate = () => seen.push('on:' + HX.S.ui.sesBottomTab);
  HX.djDeactivate = () => seen.push('off:' + HX.S.ui.sesBottomTab);
  HX.mountSession();
  const dock = viewSession.querySelectorAll('.sg-dj-dock')[0];
  const mix = viewSession.querySelectorAll('.sg-mix')[0];
  const tabs = viewSession.querySelectorAll('.sg-btab');
  assert.strictEqual(tabs.length, 2);
  assert.strictEqual(dock.hidden, true, 'the Mini-Mixer is the default');
  tabs[1].click();
  assert.strictEqual(viewDj.parentNode, dock, 'DJ Mode moves into the Session view');
  assert.ok(viewDj.classList.contains('dj-docked-in-session'));
  assert.strictEqual(dock.hidden, false);
  assert.strictEqual(mix.hidden, true);
  assert.strictEqual(tabs[1].getAttribute('aria-pressed'), 'true');
  assert.strictEqual(seen.join(','), 'on:dj', 'DJ Mode is linked when its tab opens');
  /* another view: DJ Mode goes home (before the next view), the tab choice is kept */
  HX.S.ui.view = 'dj'; HX.emit('view', 'dj');
  assert.strictEqual(viewDj.parentNode, main);
  assert.strictEqual(main.children.indexOf(viewDj), 1, 'back in its own place');
  assert.strictEqual(dock.hidden, true);
  assert.strictEqual(mix.hidden, false, 'the Session peek in the DJ view shows its mini-mixer');
  assert.strictEqual(viewSession.querySelectorAll('.sg-bottom-tabs')[0].hidden, true, 'no tabs outside the Session view');
  HX.S.ui.view = 'session'; HX.emit('view', 'session');
  assert.strictEqual(viewDj.parentNode, dock, 'back to Session: DJ Mode is docked again');
  tabs[0].click();
  assert.strictEqual(viewDj.parentNode, main);
  assert.strictEqual(mix.hidden, false);
  assert.strictEqual(HX.S.ui.sesBottomTab, 'mixer');
  assert.strictEqual(seen.slice(-1)[0], 'off:mixer', 'pads are let go when the tab closes');
  console.log('OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""


class SessionDjTab(unittest.TestCase):
    def test_dj_mode_docks_under_the_session_view_and_goes_home(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not on PATH")
        proc = subprocess.run([node, "-e", DJ_TAB_SCRIPT, str(ROOT / "js" / "cues.js"), str(ROOT / "js" / "clips.js")],
                              capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(15))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("OK", proc.stdout)

    def test_pad_keys_and_the_cue_strip_belong_to_the_dj_view_only(self):
        src = (ROOT / "js" / "dj.js").read_text(encoding="utf-8")
        self.assertIn("const hideCue = inDjView();", src)
        self.assertIn("if (!inDjView() || state.midiLearn || e.repeat", src)
        self.assertIn("HX.S.ui.view === 'session' && HX.S.ui.sesBottomTab === 'dj'", src)


AUTO_SWITCH_SCRIPT = PANEL_SCRIPT.split("const listeners = {};")[0] + r"""
const listeners = {};
const calls = [];
const apiCalls = [];
const mockLaunches = [];
let beat = 0;
const filled = {};   /* what cue_list reports: trackId -> { slot -> state } */
const T = { playing: false };

const HX = {
  S: {
    ui: { view: 'session', trackId: '10', clipId: null },
    session: {
      tempo: 106, sampleRate: 48000, meter: [4, 4], loop: { on: false },
      tracks: [
        { id: '10', name: 'Drums', kind: 'audio', color: '#c8b37c', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
        { id: '11', name: 'Bass', kind: 'audio', color: '#7cc8b3', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      ],
      master: { id: 'm', name: 'Master', faderDb: 0, meter: {} },
    },
    scenes: [], launched: {},
  },
  T,
  pos: () => beat,
  play() { T.playing = true; HX.emit('transport'); },
  $: (sel, root) => (root ? root.querySelector(sel) : document.querySelector(sel)),
  $$: (sel, root) => (root ? root.querySelectorAll(sel) : []),
  h(spec, attrs, ...children) {
    const parts = spec.split('.');
    const el = new El(parts[0]);
    for (let i = 1; i < parts.length; i++) el.classList.add(parts[i]);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
        else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v);
      }
    }
    el.append(...children);
    return el;
  },
  on(ev, fn) { (listeners[ev] || (listeners[ev] = [])).push(fn); },
  emit(ev, data) { for (const fn of (listeners[ev] || [])) fn(data); },
  onFrame() {},
  track: (id) => HX.S.session.tracks.find((t) => t.id === id),
  isTrackSelected: (id) => HX.S.ui.trackId === id,
  select(tid, cid) { HX.S.ui.trackId = tid; HX.S.ui.clipId = cid || null; HX.emit('select'); },
  bindDrag() {}, markHeld() {}, fmtDb: (v) => String(v), fmtPan: (v) => String(v),
  toast(m) { toasts.push(m); }, log() {},
  launchScene(i) { mockLaunches.push(i); },
  stopTrackClip() {},
  async confirm(title, body, ok) { confirms.push({ title, body, ok }); return confirmAnswer; },
  api: {
    inApp: true,
    async post(url, body) {
      apiCalls.push({ url, body });
      if (sliceFail && url === '/api/daw/auto-scenes-slice') { const e = new Error('HTTP 404'); e.body = { error: sliceFail }; throw e; }
      return {
        ok: true,
        scenes: [
          { index: 0, name: 'Intro', label: 'Intro (8b)', bars: 8, len: 32 },
          { index: 1, name: 'Verse 1', label: 'Verse 1 (4b)', bars: 4, len: 16 },
          { index: 2, name: 'Chorus', label: 'Chorus (4b)', bars: 4, len: 16 },
        ],
        arrangement_order: [
          { step: 0, scene_index: 0, bars: 8 }, { step: 1, scene_index: 1, bars: 4 },
          { step: 2, scene_index: 2, bars: 4 }, { step: 3, scene_index: 1, bars: 4 },
        ],
        clips: [
          { track_id: '10', track_name: 'Drums', scene_index: 0, slot: 0, file: '/tmp/s/intro_drums.wav', beats: 32, name: 'Intro · Drums' },
          { track_id: '11', track_name: 'Bass', scene_index: 0, slot: 0, file: '/tmp/s/intro_bass.wav', beats: 32, name: 'Intro · Bass' },
          { track_id: '10', track_name: 'Drums', scene_index: 1, slot: 1, file: '/tmp/s/verse_drums.wav', beats: 16, name: 'Verse 1 · Drums' },
          { track_id: 'zzz', track_name: 'bass', scene_index: 2, slot: 2, file: '/tmp/s/chorus_bass.wav', beats: 16, name: 'Chorus · Bass' },
        ],
      };
    },
  },
  mcp: {
    connected: true,
    has: (name) => ['cue_list', 'cue_set_props', 'cue_launch', 'cue_stop', 'scene_launch', 'cue_set_clip', 'scene/rename', 'transport_stop'].includes(name),
    async call(name, args) {
      calls.push({ name, args });
      if (name === 'cue_list') {
        return { scenes: 8, sample: 0, rolling: false, sampleRate: 48000, tracks: Object.keys(filled).map((tid) => ({ trackId: tid, name: tid, dataType: 'audio', playingSlot: -1, slots: Object.values(filled[tid]) })) };
      }
      return {};
    },
  },
};
const toasts = [];
const confirms = [];
let confirmAnswer = true;
let sliceFail = null;
const ctx = {
  window: { HX }, HX, document, performance: { now: () => Date.now() },
  setTimeout: () => 1, clearTimeout: () => {},
  WeakMap, Set, Map, Array, Object, Number, String, Boolean, Math, Date, JSON,
};
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), ctx);

const plain = (x) => JSON.parse(JSON.stringify(x));
const restart = () => { AS.stop(); T.playing = false; beat = 0; AS.start(); };
const flush = () => new Promise((r) => setImmediate(r));
const sceneLaunches = () => calls.filter((c) => c.name === 'scene_launch').map((c) => c.args.scene);
function find(root, cls) { return root.querySelector('.' + cls); }

let AS;
(async () => {
  HX.mountSession();
  AS = HX.autoSwitch;
  assert(AS, 'HX.autoSwitch is exposed');
  for (const fn of ['toggle', 'start', 'stop', 'setOrder']) assert.strictEqual(typeof AS[fn], 'function', fn + '() exposed');
  assert.strictEqual(AS.active, false);
  const swBtn = find(viewSession, 'sg-autoswitch-btn');
  assert(swBtn, 'Auto-Switch button is in the Session toolbar');
  assert.strictEqual(swBtn.textContent, '\u21E2 Auto-Switch');
  assert.strictEqual(swBtn.getAttribute('title'), 'Auto-switch scenes in Arrangement View order');
  const autoBtn = find(viewSession, 'sg-auto-scenes-btn');
  assert(autoBtn && autoBtn.textContent === '\u2726 Auto Scenes');
  /* it sits right beside Auto Scenes */
  const kids = autoBtn.parentNode.children;
  assert.strictEqual(kids[kids.indexOf(autoBtn) + 1], swBtn, 'Auto-Switch is next to Auto Scenes');

  /* ---------- Auto Scenes loads the sliced clips ---------- */
  filled['10'] = { 5: { slot: 5, empty: false, name: 'stale', regionId: 'old' } };
  HX.cues.tracks = { '10': { playingSlot: -1, slots: { 5: { slot: 5, empty: false, name: 'stale' } }, name: 'Drums', dataType: 'audio' } };
  calls.length = 0;
  /* filled slots: it asks first, and a No changes nothing */
  confirmAnswer = false;
  autoBtn.click();
  for (let i = 0; i < 5; i++) await flush();
  assert.strictEqual(confirms.length, 1, 'asks before replacing filled slots');
  assert(/1 filled clip slot\b/.test(confirms[0].body), confirms[0].body);
  assert.strictEqual(apiCalls.length, 0, 'No: nothing is sliced');
  assert.strictEqual(calls.filter((c) => c.name === 'cue_set_clip').length, 0, 'No: no slot is touched');
  confirmAnswer = true;
  autoBtn.click();
  for (let i = 0; i < 100 && calls.filter((c) => c.name === 'scene/rename').length < 3; i++) await flush();
  assert.strictEqual(confirms.length, 2);
  assert.strictEqual(apiCalls[0].url, '/api/daw/auto-scenes-slice', 'slice endpoint is asked first');
  assert.strictEqual(apiCalls.length, 1, 'one request: a detection-only call is not made when slicing worked');
  const sets = calls.filter((c) => c.name === 'cue_set_clip').map((c) => c.args);
  assert.deepStrictEqual(plain(sets[0]), { track_id: '10', slot: 5, clear: true }, 'old slots are cleared before anything is loaded');
  const loads = sets.filter((a) => a.file);
  assert.strictEqual(loads.length, 4, 'every sliced clip is loaded');
  assert.strictEqual(sets.indexOf(loads[0]), 1, 'loads come after the clear');
  const want = (tid, slot, file, beats, name) => ({ track_id: tid, slot, file, beats, name, launch_style: 'oneshot', follow_action: 'again', quantize: 'bar' });
  const has = (a) => assert(loads.some((l) => JSON.stringify(Object.entries(l).sort()) === JSON.stringify(Object.entries(a).sort())), 'missing load ' + JSON.stringify(a));
  has(want('10', 0, '/tmp/s/intro_drums.wav', 32, 'Intro \u00b7 Drums'));
  has(want('11', 0, '/tmp/s/intro_bass.wav', 32, 'Intro \u00b7 Bass'));
  has(want('10', 1, '/tmp/s/verse_drums.wav', 16, 'Verse 1 \u00b7 Drums'));
  has(want('11', 2, '/tmp/s/chorus_bass.wav', 16, 'Chorus \u00b7 Bass'));   /* unknown track id: matched by track_name */
  assert.deepStrictEqual(plain(calls.filter((c) => c.name === 'scene/rename').map((c) => c.args)),
    [{ index: 0, name: 'Intro (8b)' }, { index: 1, name: 'Verse 1 (4b)' }, { index: 2, name: 'Chorus (4b)' }]);
  assert.strictEqual(calls.filter((c) => c.name === 'cue_set_props').length, 0, 'launch settings go in the cue_set_clip call itself');
  assert.deepStrictEqual(plain(HX.S.arrangementOrder), [0, 1, 2, 1], 'arrangement order is stored');
  assert.strictEqual(autoBtn.textContent, '\u2726 Auto Scenes', 'button label is restored');

  /* slicing refused (no saved session): falls back to the arrangement and says why, plainly */
  sliceFail = 'no saved session to slice (save the session first)';
  const savedCueTracks = HX.cues.tracks; HX.cues.tracks = {}; apiCalls.length = 0; toasts.length = 0;
  autoBtn.click();
  for (let i = 0; i < 100 && !toasts.length; i++) await flush();
  assert.deepStrictEqual(apiCalls.map((c) => c.url), ['/api/daw/auto-scenes-slice', '/api/daw/auto-scenes'], JSON.stringify(toasts));
  assert(Array.isArray(apiCalls[1].body.tracks), 'the fallback sends the page arrangement');
  assert(toasts.some((t) => /audio slices not made: no saved session to slice \(save the session first\)/.test(t)), JSON.stringify(toasts));
  assert.strictEqual(autoBtn.disabled, false);
  sliceFail = null; HX.cues.tracks = savedCueTracks;
  { /* run the sliced load again so the scene names below are the sliced ones */
    const renames = () => calls.filter((c) => c.name === 'scene/rename').length;
    const before = renames();
    autoBtn.click();
    for (let i = 0; i < 100 && renames() < before + 3; i++) await flush();
    for (let i = 0; i < 5; i++) await flush();
  }

  /* ---------- Auto-Switch walks the arrangement order ---------- */
  assert.deepStrictEqual(plain(AS.setOrder(HX.S.arrangementOrder)), [0, 1, 2, 1]);
  calls.length = 0; beat = 0;
  swBtn.click();   /* toggle on, nothing playing: scene of step 0 launches */
  await flush(); await flush();
  assert.strictEqual(AS.active, true);
  assert.strictEqual(swBtn.getAttribute('aria-pressed'), 'true');
  assert.deepStrictEqual(sceneLaunches(), [0]);
  assert.strictEqual(swBtn.textContent, '\u21E2 Auto 1/4 \u00b7 Intro (8b)');
  AS.tick(10); AS.tick(30.9);
  assert.deepStrictEqual(sceneLaunches(), [0], 'nothing is queued before the last beat');
  AS.tick(31);
  assert.deepStrictEqual(sceneLaunches(), [0, 1], 'next scene is launched 1 beat before the end (lands on the bar)');
  assert.strictEqual(swBtn.textContent, '\u21E2 Auto 1/4 \u00b7 Intro (8b)', 'still the current scene until the bar');
  assert.strictEqual(AS.queued.scene, 1);
  AS.tick(31.5);
  assert.deepStrictEqual(sceneLaunches(), [0, 1], 'queued once');
  AS.tick(32.02);
  assert.strictEqual(swBtn.textContent, '\u21E2 Auto 2/4 \u00b7 Verse 1 (4b)');
  AS.tick(47); AS.tick(48.01);
  assert.deepStrictEqual(sceneLaunches(), [0, 1, 2]);
  assert.strictEqual(swBtn.textContent, '\u21E2 Auto 3/4 \u00b7 Chorus (4b)');
  AS.tick(63); AS.tick(64.01);
  assert.deepStrictEqual(sceneLaunches(), [0, 1, 2, 1], 'a repeated scene is launched again in order');
  assert.strictEqual(swBtn.textContent, '\u21E2 Auto 4/4 \u00b7 Verse 1 (4b)');
  AS.tick(79.5);
  assert.strictEqual(AS.active, true, 'the last section plays to its end');
  assert.strictEqual(sceneLaunches().length, 4);
  calls.length = 0;
  AS.tick(80);
  assert.strictEqual(AS.active, false, 'stops when the final section finishes');
  assert(calls.some((c) => c.name === 'cue_stop' && c.args.now === false), 'clips are stopped quantized at the end');
  assert(!calls.some((c) => c.name === 'transport_stop'), 'Stop All Clips keeps the transport rolling');
  assert.strictEqual(swBtn.textContent, '\u21E2 Auto-Switch');
  assert.strictEqual(swBtn.getAttribute('aria-pressed'), 'false');

  /* transport loop on: wraps to step 0 instead of stopping */
  HX.S.session.loop.on = true; calls.length = 0; restart();
  AS.tick(31); AS.tick(32.01); AS.tick(47); AS.tick(48.01); AS.tick(63); AS.tick(64.01);
  calls.length = 0; AS.tick(79);
  assert.deepStrictEqual(sceneLaunches(), [0], 'loop: step 0 is queued after the last step');
  AS.tick(80.01);
  assert.strictEqual(AS.cur.step, 0); assert.strictEqual(AS.active, true);
  HX.S.session.loop.on = false;

  /* a hand launch while Auto-Switch is on re-syncs the step; the sequencer's own launches do not */
  restart();
  await HX.launchScene(2);
  assert.strictEqual(AS.cur.step, 2, 'a manual launch moves Auto-Switch to that scene');
  AS.tick(AS.cur.end - 1);
  assert.strictEqual(AS.cur.step, 2, 'its own launch does not move the current step');
  assert.strictEqual(AS.queued.step, 3);

  /* Stop All cancels at once, from the button and from HX.stopAllClips */
  restart(); assert.strictEqual(AS.active, true);
  await HX.stopAllClips();
  assert.strictEqual(AS.active, false, 'HX.stopAllClips cancels Auto-Switch');
  restart(); AS.toggle();
  assert.strictEqual(AS.active, false, 'toggling off cancels');

  /* no stored order: falls back to every filled scene, top to bottom */
  AS.setOrder([]);
  assert.strictEqual(HX.S.arrangementOrder, null);
  HX.cues.tracks = { '10': { playingSlot: -1, slots: { 0: { slot: 0, empty: false, beats: 16 }, 1: { slot: 1, empty: false, beats: 16 }, 3: { slot: 3, empty: false, beats: 16 } } } };
  HX.S.sceneBeats = {};
  calls.length = 0; restart();
  assert.deepStrictEqual(plain(AS.effectiveOrder()), [0, 1, 3]);
  AS.tick(15); AS.tick(16.01); AS.tick(31); AS.tick(32.01);
  assert.deepStrictEqual(sceneLaunches(), [0, 1, 3]);
  AS.stop();

  /* offline / mock session: same progression through the mock launcher */
  HX.mcp.connected = false;
  HX.S.scenes = [
    { name: 'A', len: 8, slots: [{ clipId: 'c1' }, null] },
    { name: 'B', len: 16, slots: [{ clipId: 'c2' }, null] },
  ];
  HX.emit('cues');   /* the grid goes back to the mock session */
  AS.setOrder([1, 0]);
  mockLaunches.length = 0; restart();
  assert.deepStrictEqual(mockLaunches, [1]);
  AS.tick(14); AS.tick(15);
  assert.deepStrictEqual(mockLaunches, [1, 0], 'mock: next scene queued 1 beat before 16');
  AS.tick(16.01); AS.tick(22.9);
  assert.strictEqual(AS.cur.step, 1);
  AS.tick(23.1); assert.strictEqual(AS.active, true);
  AS.tick(24);
  assert.strictEqual(AS.active, false, 'mock: stops after the last section (8 beats)');

  console.log('OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""


class AutoScenesAndAutoSwitch(unittest.TestCase):
    def test_sliced_auto_scenes_and_arrangement_order_switching(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not on PATH")
        proc = subprocess.run(
            [node, "-e", AUTO_SWITCH_SCRIPT, str(ROOT / "js" / "cues.js"), str(ROOT / "js" / "clips.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(20),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
