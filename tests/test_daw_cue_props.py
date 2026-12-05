"""Per-clip launch settings panel in Session view (cue_set_props): schema contract + mock-engine DOM tests."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW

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
        proc = subprocess.run([node, "-e", script, cues_js, clips_js], capture_output=True, text=True, encoding="utf-8", timeout=15)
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
                              capture_output=True, text=True, encoding="utf-8", timeout=15)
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
                              capture_output=True, text=True, encoding="utf-8", timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("OK", proc.stdout)

    def test_pad_keys_and_the_cue_strip_belong_to_the_dj_view_only(self):
        src = (ROOT / "js" / "dj.js").read_text(encoding="utf-8")
        self.assertIn("const hideCue = inDjView();", src)
        self.assertIn("if (!inDjView() || state.midiLearn || e.repeat", src)
        self.assertIn("HX.S.ui.view === 'session' && HX.S.ui.sesBottomTab === 'dj'", src)


if __name__ == "__main__":
    unittest.main()
