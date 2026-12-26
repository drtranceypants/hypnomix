"""DJ Mode → the real HypnoMix Entrancer Lua plug-in, and the Browser's HypnoMix Turnaround presets / Fill Now
(hypnomix/app/daw/js/dj.js, browser.js, daw.py entrancer_get/entrancer_post).

The JS runs in node against a fake engine (plugin_list_available, track_get_info, plugin_add_by_plugin_id,
plugin_get_description, plugin_set_parameter_by_index_value); the parameter indices are the ones the Lua script
declares (hypnomix/ardour/lua/hypnomix_entrancer.lua: 0-17, 19-20 driven, 18 = fallback tempo)."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "hypnomix" / "app" / "daw" / "js"
LUA = ROOT / "hypnomix" / "ardour" / "lua"

HARNESS = r"""
globalThis.window = globalThis;
globalThis.localStorage = { getItem: () => null, setItem: () => {} };
globalThis.navigator = {};
globalThis.document = { addEventListener() {}, getElementById() { return null; } };
var toasts = [], posts = [], calls = [], timers = [];
var realSetTimeout = setTimeout, realClearTimeout = clearTimeout;
globalThis.setTimeout = (fn, ms) => { timers.push({ fn, ms }); return timers.length; };
globalThis.clearTimeout = () => {};
var ENGINE = {
  plugins: [
    { name: 'HypnoMix Entrancer', type: 'lv2', pluginId: 'lv2:fake', uniqueId: 'fake' },          // same name, other type: never picked
    { name: 'HypnoMix Entrancer', type: 'lua', typeLabel: 'Lua', pluginId: 'lua:abc123', uniqueId: 'abc123' },
    { name: 'HypnoMix Turnaround', type: 'lua', pluginId: 'lua:t1', uniqueId: 't1' },
  ],
  chains: { m: [{ index: 0, name: 'ACE Compressor' }], g1: [] },
  values: {},
  portDefs: {},
};
function reindexChain(tid) {
  const ch = ENGINE.chains[tid] || [];
  ch.forEach((p, idx) => { p.index = idx; });
}
var HX = globalThis.HX = {
  _ev: {},
  on(k, fn) { (this._ev[k] = this._ev[k] || []).push(fn); },
  emit(k, d) { (this._ev[k] || []).forEach((fn) => fn(d)); },
  toast(m) { toasts.push(m); },
  log() {},
  api: { post(url, body) { posts.push({ url, body: JSON.parse(JSON.stringify(body)) }); return Promise.resolve({ connected: false }); } },
  /* the app's real globals: HX.S (store.js) and HX.T (transport.js), as in Studio */
  S: { ui: { view: 'arrange' }, session: { tempo: 120, sig: [4, 4],
    master: { id: 'm', name: 'Master', real: true, isMaster: true },
    tracks: [{ id: 'g1', name: 'Drums', real: true, isGroup: true }], returns: [] } },
  T: { playing: true },
  pos: () => 5.5,
  mcp: {
    connected: true,
    has: () => true,
    call(name, a) {
      calls.push([name, JSON.parse(JSON.stringify(a || {}))]);
      if (name === 'plugin_list_available') return Promise.resolve({ plugins: ENGINE.plugins });
      if (name === 'track_get_info') return Promise.resolve({ plugins: ENGINE.chains[a.id] || [] });
      if (name === 'plugin_add_by_plugin_id' || name === 'plugin_add_by_unique_id') {
        const p = ENGINE.plugins.find((x) => (a.pluginId && x.pluginId === a.pluginId) || (a.uniqueId && x.uniqueId === a.uniqueId));
        const ch = (ENGINE.chains[a.id] = ENGINE.chains[a.id] || []);
        ch.push({ index: ch.length, name: p.name, uniqueId: p.uniqueId, pluginId: p.pluginId });
        return Promise.resolve({ pluginIndex: ch.length - 1 });
      }
      if (name === 'plugin_remove') {
        const ch = ENGINE.chains[a.id] || [];
        const oldVals = {};
        ch.forEach((_, idx) => { oldVals[idx] = ENGINE.values[a.id + ':' + idx]; delete ENGINE.values[a.id + ':' + idx]; });
        ch.splice(a.pluginIndex, 1);
        reindexChain(a.id);
        let srcIdx = 0;
        for (let dst = 0; dst < ch.length; dst++) {
          if (srcIdx === a.pluginIndex) srcIdx++;
          if (oldVals[srcIdx]) ENGINE.values[a.id + ':' + dst] = oldVals[srcIdx];
          srcIdx++;
        }
        return Promise.resolve({ ok: true });
      }
      if (name === 'plugin_reorder') {
        const ch = ENGINE.chains[a.id] || [];
        const oldVals = ch.map((_, idx) => ENGINE.values[a.id + ':' + idx]);
        ch.forEach((_, idx) => { delete ENGINE.values[a.id + ':' + idx]; });
        const [moved] = ch.splice(a.fromIndex, 1);
        const [movedVal] = oldVals.splice(a.fromIndex, 1);
        ch.splice(a.toIndex, 0, moved);
        oldVals.splice(a.toIndex, 0, movedVal);
        reindexChain(a.id);
        oldVals.forEach((v, idx) => { if (v) ENGINE.values[a.id + ':' + idx] = v; });
        return Promise.resolve({ ok: true });
      }
      if (name === 'plugin_get_description') {
        const ch = ENGINE.chains[a.id] || [];
        const plug = ch[a.pluginIndex] || {};
        const v = ENGINE.values[a.id + ':' + a.pluginIndex] || {};
        const defs = (plug.uniqueId && ENGINE.portDefs[plug.uniqueId]) || null;
        const parameters = defs
          ? defs.map((d) => ({ index: d.index, label: d.label, lower: d.lower, upper: d.upper, currentValue: v[d.index] != null ? v[d.index] : d.def, isControl: true, isInput: true }))
          : Object.keys(v).map((k) => ({ index: +k, currentValue: v[k], isControl: true, isInput: true }));
        return Promise.resolve({ plugin: plug.uniqueId ? { name: plug.name, uniqueId: plug.uniqueId } : undefined, parameters });
      }
      if (name === 'plugin_set_parameter_by_index_value') {
        const key = a.id + ':' + a.pluginIndex; (ENGINE.values[key] = ENGINE.values[key] || {})[a.parameterIndex] = a.value;
        return Promise.resolve({ ok: true });
      }
      return Promise.reject(new Error('no tool ' + name));
    },
  },
};
HX.allTracks = () => [...HX.S.session.tracks, HX.S.session.master];
HX.track = (id) => HX.allTracks().find((t) => t.id === id);
const flush = () => new Promise((r) => setImmediate(r));
async function settle() { for (let i = 0; i < 30; i++) await flush(); }
const sets = () => calls.filter((c) => c[0] === 'plugin_set_parameter_by_index_value');
"""


def _node():
    return shutil.which("node")


@unittest.skipUnless(_node(), "node not installed")
class TestDjEntrancerEngine(unittest.TestCase):
    def run_js(self, body, files=("dj.js",), dj_on=True):
        # DJ Mode puts the plug-in on the bus only once it is used (DJ: ON); these tests start with it on
        # unless dj_on=False (a session load or the DJ view alone never adds it)
        on = "if (HX.djState) HX.djState.djEnabled = true;\n" if dj_on else ""
        src = HARNESS + "\n".join((JS / f).read_text(encoding="utf-8") for f in files) + "\n(async () => {\n" + on + body + "\n})().catch((e) => { console.log('ERR ' + e.stack + ' ' + (e.cause && e.cause.stack)); process.exit(1); });\n"
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "t.js"
            p.write_text(src, encoding="utf-8")
            r = subprocess.run([_node(), str(p)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(20))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_page_load_and_dj_view_add_nothing_until_dj_mode_is_turned_on(self):
        out = self.run_js("""
          HX.T.playing = false;
          HX.S.ui.view = 'arrange'; HX.emit('session'); await settle();
          const afterLoad = calls.filter((c) => c[0].startsWith('plugin_add')).length;
          HX.S.ui.view = 'dj'; HX.emit('session'); HX.emit('view', 'dj'); await settle();
          const afterView = calls.filter((c) => c[0].startsWith('plugin_add')).length;
          const reason = HX.djEngine.reason, connected = HX.djState.connected;
          await HX.setDjEnabled(true); await settle();
          const afterOn = calls.filter((c) => c[0].startsWith('plugin_add')).length;
          console.log(JSON.stringify({ afterLoad, afterView, reason, connected, afterOn, on: HX.djState.connected,
            chain: ENGINE.chains.m.map((p) => p.name) }));
        """, dj_on=False)
        self.assertEqual(out["afterLoad"], 0)
        self.assertEqual(out["afterView"], 0)
        self.assertFalse(out["connected"])
        self.assertIn("DJ: ON", out["reason"])
        self.assertEqual(out["afterOn"], 1)
        self.assertTrue(out["on"])
        self.assertIn("HypnoMix Entrancer", out["chain"])

    def test_enable_inserts_lua_plugin_on_master_and_sends_0_to_17(self):
        out = self.run_js("""
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          const add = calls.filter((c) => c[0].startsWith('plugin_add'));
          const s = sets();
          const st = HX.djState;
          console.log(JSON.stringify({ add, idx: s.map((c) => c[1].parameterIndex), all: s.every((c) => c[1].id === 'm' && c[1].pluginIndex === 1),
            vals: ENGINE.values['m:1'], connected: st.connected, post: posts[posts.length - 1].body,
            defaults: { fmix: st.filter_mix, pmix: st.pump_mix, pdd: st.pump_drums_dry, pab: st.pump_auto_beat } }));
        """)
        self.assertEqual(len(out["add"]), 1)
        self.assertEqual(out["add"][0], ["plugin_add_by_plugin_id", {"id": "m", "pluginId": "lua:abc123"}])   # the Lua one, by its listed id
        self.assertEqual(sorted(out["idx"]), list(range(18)) + list(range(19, 38)))      # 18 (fallback tempo) is never driven
        self.assertTrue(out["all"])
        v = out["vals"]
        self.assertEqual(v["0"], 0.0)      # trance OFF in clean_flat
        self.assertEqual(v["1"], 0.0)      # DJ filter Flat
        self.assertEqual(v["2"], 0.0)      # resonance OFF
        self.assertEqual(v["3"], 0.0)      # drift OFF
        self.assertEqual(v["4"], 16)       # drift bars
        self.assertEqual(v["5"], 0.0)      # reverb_mix OFF
        self.assertEqual(v["7"], 0.0)      # delay_mix OFF
        self.assertEqual(v["8"], 0)        # pingpong (Full Mix)
        self.assertEqual(v["9"], 1)        # 3/16
        self.assertEqual(v["11"], 0.0)     # phaser OFF
        self.assertAlmostEqual(v["12"], 0.15, places=3)   # width UI 0% -> engine 0.15 unity stereo
        self.assertEqual(v["13"], 0.0)     # pump OFF
        self.assertEqual(v["14"], 0.0)     # warmth OFF
        self.assertEqual(v["15"], 0.0)     # washout OFF
        self.assertEqual(v["16"], 1)       # keep lows on
        self.assertEqual(v["17"], 1.0)     # mix 100%
        self.assertEqual(v["19"], 0.0)     # saturation OFF
        self.assertEqual(v["20"], 0.0)     # distortion OFF
        self.assertAlmostEqual(v["28"], 0.85, places=3)    # filter wet/dry default 85%
        self.assertEqual(v["29"], 4)       # phaser stages
        self.assertEqual(v["30"], 0)       # pump rate 1/4
        self.assertEqual(v["31"], 0)       # sat mode tape
        self.assertEqual(v["32"], 0)       # dist mode soft/tube
        self.assertEqual(v["34"], 0)       # pump_drums_dry default off (full-bus club pump)
        self.assertEqual(v["35"], 0)       # pump_auto_beat default off (grid-locked, glitch-free)
        self.assertEqual(v["36"], 0.0)     # trance gate OFF
        self.assertEqual(v["37"], 7)       # trance gate default: Trance 1/16
        self.assertEqual(out["defaults"], {"fmix": 0.85, "pmix": 1.0, "pdd": False, "pab": False})
        self.assertTrue(out["connected"])
        self.assertEqual(out["post"]["preset"], "clean_flat")
        self.assertEqual(out["post"]["owner"], "engine")
        self.assertEqual(out["post"]["engine_track"], "m")
        self.assertEqual(out["post"]["engine_plugin_index"], 1)

    def test_present_plugin_is_not_added_again_and_its_values_win(self):
        out = self.run_js("""
          ENGINE.chains.m.push({ index: 1, name: 'HypnoMix Entrancer' });
          ENGINE.values['m:1'] = { 0: 0.9, 8: 2, 9: 2, 15: 0.3, 16: 0, 18: 128 };
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          const st = HX.djState;
          console.log(JSON.stringify({ adds: calls.filter((c) => c[0].startsWith('plugin_add')).length,
            trance: st.trance, mode: st.delay_mode, div: st.delay_div, wash: st.washout, kl: st.keep_lows,
            resent: sets().filter((c) => [0, 8, 9, 15, 16].includes(c[1].parameterIndex)).length }));
        """)
        self.assertEqual(out["adds"], 0)
        self.assertEqual((out["trance"], out["mode"], out["div"], out["wash"], out["kl"]), (0.9, "dub", "1/4", 0.3, False))
        self.assertEqual(out["resent"], 0)    # what the engine already holds is not written back

    def test_a_song_saved_with_dj_mode_on_opens_with_it_on(self):
        out = self.run_js("""
          ENGINE.chains.m.push({ index: 1, name: 'HypnoMix Entrancer', active: true, enabled: true });
          ENGINE.values['m:1'] = { 0: 0.9 };
          HX.S.session.name = 'One';
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); HX.emit('session'); await settle();
          const first = HX.djState.djEnabled, off = calls.filter((c) => c[0] === 'plugin_set_enabled').length;
          ENGINE.chains.m.pop(); calls.length = 0;
          HX.S.session.name = 'Two'; HX.emit('session'); await settle();
          console.log(JSON.stringify({ first, off, second: HX.djState.djEnabled, adds: calls.filter((c) => c[0].startsWith('plugin_add')).length }));
        """, dj_on=False)
        self.assertEqual(out, {"first": True, "off": 0, "second": False, "adds": 0})   # nor does DJ: ON of one song reach the next

    def test_only_changed_values_are_sent_after_the_link(self):
        out = self.run_js("""
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          const n = sets().length;
          HX.djState.filter_pos = -0.4; HX.djState.delay_div = '1/8';
          await HX.djSyncEngine(); await settle();
          console.log(JSON.stringify(sets().slice(n).map((c) => [c[1].parameterIndex, c[1].value])));
        """)
        self.assertEqual(sorted(out), [[1, -0.4], [9, 0]])

    def test_group_bus_by_name_and_missing_bus_stays_preview(self):
        out = self.run_js("""
          HX.S.ui.view = 'dj';
          HX.djState.bus = 'drums'; await HX.djSyncEngine(true); await settle();
          const drums = { connected: HX.djState.connected, track: HX.djEngine.trackId };
          HX.djState.bus = 'vocals'; await HX.djSyncEngine(true); await settle();
          console.log(JSON.stringify({ drums, vocals: HX.djState.connected, reason: HX.djEngine.reason }));
        """)
        self.assertEqual(out["drums"], {"connected": True, "track": "g1"})
        self.assertFalse(out["vocals"])
        self.assertIn("Vocals Group", out["reason"])

    def test_no_lua_plugin_means_preview_with_a_reason(self):
        out = self.run_js("""
          ENGINE.plugins = ENGINE.plugins.filter((p) => p.type !== 'lua');
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          console.log(JSON.stringify({ c: HX.djState.connected, adds: calls.filter((c) => c[0].startsWith('plugin_add')).length, reason: HX.djEngine.reason, sets: sets().length }));
        """)
        self.assertFalse(out["c"])
        self.assertEqual(out["adds"], 0)
        self.assertEqual(out["sets"], 0)
        self.assertIn("restart Studio", out["reason"])

    def test_drop_washes_out_then_resets_on_the_next_downbeat(self):
        out = self.run_js("""
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          timers = [];
          HX.djArmDrop(); await settle();
          const during = ENGINE.values['m:1'][15];
          const t = timers.find((x) => x.ms > 100);
          t.fn(); await settle();
          console.log(JSON.stringify({ during, ms: t.ms, after: ENGINE.values['m:1'][15], armed: HX.djState.dropArmed }));
        """)
        self.assertEqual(out["during"], 1)
        self.assertEqual(out["ms"], 1250)      # pos 5.5 beats in 4/4 at 120 bpm: 2.5 beats to bar 3
        self.assertEqual(out["after"], 0)
        self.assertFalse(out["armed"])

    def test_dj_reads_the_apps_real_globals_only(self):
        src = (JS / "dj.js").read_text(encoding="utf-8")
        self.assertNotIn("HX.state", src)      # Studio has HX.S / HX.T, no HX.state

    def test_stopped_transport_drop_resets_at_once(self):
        out = self.run_js("""
          HX.T.playing = false;
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          HX.djArmDrop(); await settle();
          console.log(JSON.stringify({ wash: ENGINE.values['m:1'][15], armed: HX.djState.dropArmed }));
        """)
        self.assertEqual((out["wash"], out["armed"]), (0, False))

    def test_drop_bar_length_follows_the_time_signature(self):
        out = self.run_js("""
          HX.S.session.sig = [6, 8];
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          timers = [];
          HX.djArmDrop(); await settle();
          console.log(JSON.stringify({ ms: timers.find((x) => x.ms > 100).ms }));
        """)
        self.assertEqual(out["ms"], 250)       # 6/8 = 3 quarter notes a bar: pos 5.5 → 0.5 beat to beat 6 at 120 bpm

    def test_no_real_master_is_never_linked(self):
        out = self.run_js("""
          HX.S.session.master.real = false;
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          console.log(JSON.stringify({ c: HX.djState.connected, adds: calls.filter((c) => c[0].startsWith('plugin_add')).length }));
        """)
        self.assertEqual((out["c"], out["adds"]), (False, 0))

    def test_plain_bus_by_name_is_used_when_no_group_says_so(self):
        out = self.run_js("""
          HX.S.session.tracks = [{ id: 'g1', name: 'Drums', real: true, kind: 'bus' }];
          HX.S.ui.view = 'dj'; HX.djState.bus = 'drums'; await HX.djSyncEngine(true); await settle();
          console.log(JSON.stringify({ c: HX.djState.connected, t: HX.djEngine.trackId }));
        """)
        self.assertEqual(out, {"c": True, "t": "g1"})

    def test_engine_gone_unlinks_and_tells_the_server(self):
        out = self.run_js("""
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          const before = HX.djState.connected;
          HX.mcp.connected = false; HX.emit('live'); await settle();
          console.log(JSON.stringify({ before, after: HX.djState.connected, owner: posts[posts.length - 1].body.owner }));
        """)
        self.assertEqual(out, {"before": True, "after": False, "owner": "app"})

    def test_session_light_links_a_group_marked_late(self):
        out = self.run_js("""
          HX.S.session.tracks = [{ id: 'g1', name: 'Drums', real: true }];
          HX.S.ui.view = 'dj'; HX.djState.bus = 'drums'; await HX.djSyncEngine(true); await settle();
          const before = HX.djState.connected;
          HX.S.session.tracks[0].isGroup = true; HX.emit('session-light'); await settle();
          console.log(JSON.stringify({ before, after: HX.djState.connected }));
        """)
        self.assertEqual(out, {"before": False, "after": True})

    def test_failed_read_back_does_not_overwrite_the_plugin(self):
        out = self.run_js("""
          ENGINE.chains.m.push({ index: 1, name: 'HypnoMix Entrancer' });
          const call = HX.mcp.call;
          HX.mcp.call = (n, a) => n === 'plugin_get_description' ? Promise.reject(new Error('boom')) : call.call(HX.mcp, n, a);
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          console.log(JSON.stringify({ c: HX.djState.connected, sets: sets().length }));
        """)
        self.assertEqual((out["c"], out["sets"]), (False, 0))

    def test_inserts_entrancer_and_companions_strictly_before_master_limiter(self):
        out = self.run_js("""
          const checks = [
            HX.djIsMasterEndLimiter({ name: 'Hypnomix Limiter' }),
            HX.djIsMasterEndLimiter({ name: 'master_me' }),
            HX.djIsMasterEndLimiter({ name: 'Oz 12' }),
            HX.djIsMasterEndLimiter({ name: 'Brickwall Maximizer' }),
            HX.djIsMasterEndLimiter({ name: 'ACE EQ' }),
          ];
          ENGINE.plugins.push(
            { name: 'Dragonfly Hall Reverb', type: 'lv2', pluginId: 'lv2:https://github.com/michaelwillis/dragonfly-reverb', uniqueId: 'https://github.com/michaelwillis/dragonfly-reverb' },
            { name: 'HypnoMix Drive', type: 'lv2', pluginId: 'lv2:urn:hypnomix:drive', uniqueId: 'urn:hypnomix:drive' },
          );
          ENGINE.chains.m = [
            { index: 0, name: 'ACE EQ' },
            { index: 1, name: 'Oz 12' },
            { index: 2, name: 'Hypnomix Limiter' },
          ];
          HX.T.playing = false;
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          const initialNames = ENGINE.chains.m.map((p) => p.name);
          HX.applyDjKnobPreset('reverb_mix', 'os_dragonfly_hall');
          HX.applyDjKnobPreset('distortion', 'os_hx_drive');
          await settle();
          const names = ENGINE.chains.m.map((p) => p.name);
          console.log(JSON.stringify({ checks, initialNames, names, entIx: HX.djEngine.pluginIndex }));
        """)
        self.assertEqual(out["checks"], [True, True, True, True, False])
        # Entering DJ Mode never auto-mounts external LV2 companions onto Master
        self.assertNotIn("Dragonfly Hall Reverb", out["initialNames"])
        self.assertNotIn("HypnoMix Drive", out["initialNames"])
        names = out["names"]
        lim_ix = names.index("Oz 12")
        self.assertLess(names.index("HypnoMix Entrancer"), lim_ix)
        self.assertLess(names.index("Dragonfly Hall Reverb"), lim_ix)
        self.assertLess(names.index("HypnoMix Drive"), lim_ix)
        self.assertEqual(out["entIx"], names.index("HypnoMix Entrancer"))

    def test_hot_upgrades_stale_entrancer_preserving_user_parameters(self):
        out = self.run_js("""
          ENGINE.chains.m = [
            { index: 0, name: 'HypnoMix Entrancer', uniqueId: 'stale_old_sha1' },
            { index: 1, name: 'Hypnomix Limiter' },
          ];
          ENGINE.values['m:0'] = { 0: 0.82, 1: -0.35, 15: 0.40 };
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          const removed = calls.filter((c) => c[0] === 'plugin_remove').length;
          const names = ENGINE.chains.m.map((p) => p.name);
          const uid = ENGINE.chains.m[HX.djEngine.pluginIndex].uniqueId;
          const v = ENGINE.values['m:' + HX.djEngine.pluginIndex];
          console.log(JSON.stringify({ removed, names, uid, ix: HX.djEngine.pluginIndex,
            trance: HX.djState.trance, fpos: HX.djState.filter_pos, wash: HX.djState.washout, fmix: v[28] }));
        """)
        self.assertEqual(out["removed"], 1)
        self.assertEqual(out["uid"], "abc123")
        self.assertEqual(out["names"], ["HypnoMix Entrancer", "Hypnomix Limiter"])
        self.assertEqual(out["ix"], 0)
        self.assertAlmostEqual(out["trance"], 0.82, places=3)
        self.assertAlmostEqual(out["fpos"], -0.35, places=3)
        self.assertAlmostEqual(out["wash"], 0.40, places=3)
        self.assertAlmostEqual(out["fmix"], 0.85, places=3)

    def test_per_knob_presets_and_companion_lv2_routing(self):
        out = self.run_js("""
          const dfUri = 'https://github.com/michaelwillis/dragonfly-reverb';
          const drUri = 'urn:hypnomix:drive';
          ENGINE.plugins.push(
            { name: 'Dragonfly Hall Reverb', type: 'lv2', pluginId: 'lv2:' + dfUri, uniqueId: dfUri },
            { name: 'HypnoMix Drive', type: 'lv2', pluginId: 'lv2:' + drUri, uniqueId: drUri },
          );
          ENGINE.portDefs[dfUri] = [
            { index: 0, label: 'Dry Level', lower: 0, upper: 100, def: 80 },
            { index: 1, label: 'Early Level', lower: 0, upper: 100, def: 10 },
            { index: 2, label: 'Late Level', lower: 0, upper: 100, def: 20 },
            { index: 3, label: 'Size', lower: 10, upper: 60, def: 24 },
            { index: 4, label: 'Decay', lower: 0.1, upper: 10, def: 1.3 },
          ];
          ENGINE.portDefs[drUri] = [
            { index: 0, label: 'Drive', lower: 0, upper: 48, def: 0 },
            { index: 1, label: 'Tone', lower: -12, upper: 12, def: 0 },
            { index: 2, label: 'Band Low', lower: 20, upper: 2000, def: 20 },
            { index: 3, label: 'Band High', lower: 500, upper: 20000, def: 20000 },
            { index: 4, label: 'Type', lower: 0, upper: 2, def: 0 },
            { index: 5, label: 'Dynamics', lower: 0, upper: 100, def: 0 },
            { index: 7, label: 'Dry/Wet', lower: 0, upper: 100, def: 100 },
          ];
          HX.T.playing = false;
          HX.djState.reverb_mix = 0.40;
          HX.djState.distortion = 0.50;
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          const revWet = HX.djGetKnobWet('reverb_mix');
          const distWet = HX.djGetKnobWet('distortion');
          HX.applyDjKnobPreset('reverb_mix', 'os_dragonfly_hall');
          HX.applyDjKnobPreset('distortion', 'os_hx_drive');
          await settle();

          const entIx = HX.djEngine.pluginIndex;
          const dfIx = HX.djEngine.companions.dragonfly_hall.pluginIndex;
          const drIx = HX.djEngine.companions.hx_drive.pluginIndex;
          const withComp = {
            knobRev: HX.djState.reverb_mix,
            knobDist: HX.djState.distortion,
            entRev: ENGINE.values['m:' + entIx][5],
            entDist: ENGINE.values['m:' + entIx][20],
            dfLate: ENGINE.values['m:' + dfIx][2],
            drDrive: ENGINE.values['m:' + drIx][0],
            drWet: ENGINE.values['m:' + drIx][7],
            drBandLow: ENGINE.values['m:' + drIx][2],
          };

          HX.applyDjKnobPreset('reverb_mix', 'shimmer_halo');
          HX.applyDjKnobPreset('distortion', 'tape_crunch');
          await settle();
          const withInternalScaled = {
            knobRev: HX.djState.reverb_mix,
            knobDist: HX.djState.distortion,
            entRev: ENGINE.values['m:' + entIx][5],
            entRevMode: ENGINE.values['m:' + entIx][21],
            entDist: ENGINE.values['m:' + entIx][20],
            entDistMode: ENGINE.values['m:' + entIx][32],
            dfLate: ENGINE.values['m:' + dfIx][2],
            drWet: ENGINE.values['m:' + drIx][7],
          };

          HX.djSetKnobWet('reverb_mix', 1.0);
          HX.djSetKnobWet('distortion', 1.0);
          await HX.djSyncEngine(); await settle();
          const withInternalRaw100 = {
            entRev: ENGINE.values['m:' + entIx][5],
            entDist: ENGINE.values['m:' + entIx][20],
          };
          console.log(JSON.stringify({ recWet: HX.DJ_RECOMMENDED_WET, revWet, distWet, withComp, withInternalScaled, withInternalRaw100 }));
        """)
        rec = out["recWet"]
        self.assertAlmostEqual(rec["filter_pos"], 0.85, places=2)
        self.assertAlmostEqual(rec["pump_depth"], 1.00, places=2)
        self.assertAlmostEqual(rec["reverb_mix"], 0.70, places=2)
        self.assertAlmostEqual(rec["saturation"], 0.65, places=2)
        self.assertIn(round(rec["delay_mix"], 2), (0.65, 0.70))
        self.assertIn(round(rec["distortion"], 2), (0.50, 0.55))
        rev_w = out["revWet"]
        dist_w = out["distWet"]
        self.assertAlmostEqual(out["withComp"]["knobRev"], 0.40, places=2)
        self.assertAlmostEqual(out["withComp"]["knobDist"], 0.50, places=2)
        self.assertEqual(out["withComp"]["entRev"], 0)
        self.assertEqual(out["withComp"]["entDist"], 0)
        self.assertAlmostEqual(out["withComp"]["dfLate"], round(0.40 * rev_w * 85, 2), places=2)
        self.assertAlmostEqual(out["withComp"]["drDrive"], round(0.50 * dist_w * 16, 2), places=2)
        self.assertAlmostEqual(out["withComp"]["drWet"], round(0.50 * dist_w * 78, 1), places=1)
        self.assertEqual(out["withComp"]["drBandLow"], 135)
        self.assertAlmostEqual(out["withInternalScaled"]["knobRev"], 0.40, places=2)
        self.assertAlmostEqual(out["withInternalScaled"]["knobDist"], 0.50, places=2)
        self.assertAlmostEqual(out["withInternalScaled"]["entRev"], 0.40 * rev_w, places=3)
        self.assertEqual(out["withInternalScaled"]["entRevMode"], 2)   # Shimmer
        self.assertAlmostEqual(out["withInternalScaled"]["entDist"], 0.50 * dist_w, places=3)
        self.assertEqual(out["withInternalScaled"]["entDistMode"], 2)  # Tape Crunch
        self.assertEqual(out["withInternalScaled"]["dfLate"], 0)
        self.assertEqual(out["withInternalScaled"]["drWet"], 0)
        self.assertAlmostEqual(out["withInternalRaw100"]["entRev"], 0.40, places=2)
        self.assertAlmostEqual(out["withInternalRaw100"]["entDist"], 0.50, places=2)

    def test_clean_flat_preset_and_full_dj_reset_forces_engine_resync(self):
        out = self.run_js("""
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          HX.djState.filter_pos = -0.95;
          HX.djState.filter_mix = 0.25;
          HX.djState.washout = 0.85;
          HX.djState.reverb_mix = 0.70;
          HX.djState.distortion = 0.60;
          HX.djState.kill_low = true;
          HX.djState.macro_3 = 0.90;
          await HX.djSyncEngine(); await settle();
          /* Simulate out-of-sync link.sent cache where sent[1] claims 0.0 while engine holds -0.95 */
          HX.djEngine.sent[1] = 0.0;
          const nBefore = sets().length;
          HX.djReset();
          await settle();
          const resentFilter = sets().slice(nBefore).some((c) => c[1].parameterIndex === 1 && c[1].value === 0);
          console.log(JSON.stringify({
            preset: HX.djState.preset,
            fpos: HX.djState.filter_pos,
            fmix: HX.djState.filter_mix,
            pmix: HX.djState.pump_mix,
            pdd: HX.djState.pump_drums_dry,
            pab: HX.djState.pump_auto_beat,
            rev: HX.djState.reverb_mix,
            dist: HX.djState.distortion,
            kl: HX.djState.kill_low,
            m3: HX.djState.macro_3,
            engFpos: ENGINE.values['m:1'][1],
            engFmix: ENGINE.values['m:1'][28],
            resentFilter,
          }));
        """)
        self.assertEqual(out["preset"], "clean_flat")
        self.assertEqual(out["fpos"], 0.0)
        self.assertAlmostEqual(out["fmix"], 0.85, places=3)
        self.assertAlmostEqual(out["pmix"], 0.50, places=3)
        self.assertIs(out["pdd"], True)
        self.assertIs(out["pab"], True)
        self.assertEqual(out["rev"], 0.0)
        self.assertEqual(out["dist"], 0.0)
        self.assertFalse(out["kl"])
        self.assertEqual(out["m3"], 0.0)
        self.assertEqual(out["engFpos"], 0.0)
        self.assertAlmostEqual(out["engFmix"], 0.85, places=3)
        self.assertTrue(out["resentFilter"])

    def test_release_fx_pads_are_momentary_and_immune_to_param_echo(self):
        out = self.run_js("""
          HX.S.session.master.devices = [{ name: 'HypnoMix Entrancer', real: true, index: 1, params: [{ realIndex: 1, v: 0, min: -1, max: 1 }] }];
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          HX.djState.filter_pos = 0.0;
          await HX.djSyncEngine(); await settle();

          HX.djEngagePad('brake');
          await settle();
          const heldEngFilter = ENGINE.values['m:1'][1];
          /* Simulate live.js polling echo mid-hold */
          HX.S.session.master.devices[0].params[0].v = -0.98;
          HX.emit('param', { trackId: 'm', param: 'devParam', key: [0, 0] });
          const knobDuringHold = HX.djState.filter_pos;

          HX.djReleaseAllPads();
          await settle();
          const releasedEngFilter = ENGINE.values['m:1'][1];
          const knobAfterRelease = HX.djState.filter_pos;
          console.log(JSON.stringify({ heldEngFilter, knobDuringHold, releasedEngFilter, knobAfterRelease, active: HX.djState.activePads }));
        """)
        self.assertLess(out["heldEngFilter"], -0.15)
        self.assertEqual(out["knobDuringHold"], 0.0)
        self.assertEqual(out["releasedEngFilter"], 0.0)
        self.assertEqual(out["knobAfterRelease"], 0.0)
        self.assertEqual(out["active"], {})

    def test_turnaround_fill_master_and_drums_auto_insert_before_limiter(self):
        out = self.run_js("""
          ENGINE.chains.m = [{ index: 0, name: 'ACE Compressor' }, { index: 1, name: 'Hypnomix Limiter' }];
          HX.S.session.tracks = [
            { id: 'd_bak', name: '808 Kit (Dry Stem)', real: true, mute: true },
            { id: 'd1', name: '909 Drum Kit', real: true, mute: false },
            { id: 's1', name: 'Lead Synth', real: true, mute: false },
          ];
          ENGINE.chains.d_bak = [];
          ENGINE.chains.d1 = [{ index: 0, name: 'Hypnomix Limiter' }];
          ENGINE.chains.s1 = [];

          const okMaster = await HX.djTriggerTurnaround('master');
          const okDrums = await HX.djTriggerTurnaround('drums');
          const mNames = ENGINE.chains.m.map((p) => p.name);
          const d1Names = ENGINE.chains.d1.map((p) => p.name);
          const mTaIx = mNames.indexOf('HypnoMix Turnaround');
          const d1TaIx = d1Names.indexOf('HypnoMix Turnaround');
          console.log(JSON.stringify({
            okMaster, okDrums, mNames, d1Names,
            bakLen: ENGINE.chains.d_bak.length, s1Len: ENGINE.chains.s1.length,
            mPreset: ENGINE.values['m:' + mTaIx][22], mFill: ENGINE.values['m:' + mTaIx][10],
            d1Preset: ENGINE.values['d1:' + d1TaIx][22], d1Fill: ENGINE.values['d1:' + d1TaIx][10],
          }));
        """)
        self.assertTrue(out["okMaster"])
        self.assertTrue(out["okDrums"])
        self.assertLess(out["mNames"].index("HypnoMix Turnaround"), out["mNames"].index("Hypnomix Limiter"))
        self.assertLess(out["d1Names"].index("HypnoMix Turnaround"), out["d1Names"].index("Hypnomix Limiter"))
        self.assertEqual(out["bakLen"], 0)
        self.assertEqual(out["s1Len"], 0)
        self.assertEqual((out["mPreset"], out["mFill"]), (2, 1))
        self.assertEqual((out["d1Preset"], out["d1Fill"]), (2, 1))

    def test_grid_autofill_all_columns_and_per_knob_presets_defined(self):
        out = self.run_js("""
          const kp = HX.DJ_KNOB_PRESETS;
          const requiredKnobs = ['filter_pos', 'filter_res', 'filter_drift', 'washout', 'reverb_mix', 'reverb_size',
            'delay_mix', 'delay_fb', 'phaser_mix', 'width_mod', 'pump_depth', 'saturation', 'distortion', 'gate_depth', 'custom'];
          const allHavePresets = requiredKnobs.every((k) => Array.isArray(kp[k]) && kp[k].length >= 3);
          const macroCount = Object.keys(HX.djState).filter((k) => /^macro_\\d+$/.test(k)).length;

          /* Verify syncMacroGridFill leaves 0 empty cells for every column count 3..10 */
          const makeCard = (id, wide, extra) => ({
            hidden: !!extra,
            dataset: { learn: id, extraFill: extra ? '1' : undefined },
            classList: { contains: (c) => (c === 'wide' ? !!wide : c === 'dj-knob') },
          });
          const cards = [
            ...Array.from({ length: 12 }, (_, i) => makeCard('k' + i, false, false)),
            makeCard('delay_mix', true, false),
            ...Array.from({ length: 4 }, (_, i) => makeCard('macro_' + (i + 1), false, false)),
            ...Array.from({ length: 12 }, (_, i) => makeCard('macro_' + (i + 5), false, true)),
          ];
          let curCols = 5;
          const cntEl = { textContent: '' };
          const gridEl = {
            isConnected: true,
            clientWidth: 900,
            querySelectorAll: (sel) => sel === '.dj-knob' ? cards : [],
          };
          globalThis.document.getElementById = (id) => (id === 'djKnobsGrid' ? gridEl : id === 'djMacrosCount' ? cntEl : null);
          globalThis.getComputedStyle = () => ({ gridTemplateColumns: Array.from({ length: curCols }, () => '120px').join(' ') });
          const remainders = [];
          for (const cols of [3, 4, 5, 6, 7, 8, 9, 10]) {
            curCols = cols;
            HX.djSyncMacroGridFill();
            const totalCells = cards.reduce((s, c) => s + (c.hidden ? 0 : (c.classList.contains('wide') ? 2 : 1)), 0);
            remainders.push(totalCells % cols);
          }
          console.log(JSON.stringify({ allHavePresets, macroCount, remainders }));
        """)
        self.assertTrue(out["allHavePresets"])
        self.assertEqual(out["macroCount"], 16)
        self.assertEqual(out["remainders"], [0, 0, 0, 0, 0, 0, 0, 0])

    def test_dom_wet_slider_knob_preset_selects_fill_buttons_and_double_click(self):
        out = self.run_js("""
          const mkNode = (tag) => {
            const el = {
              tagName: String(tag || 'DIV').toUpperCase(),
              id: '',
              className: '',
              dataset: {},
              attrs: {},
              style: { setProperty() {}, removeProperty() {} },
              children: [],
              textContent: '',
              hidden: false,
              value: '',
              classList: {
                _s: new Set(),
                add(...cs) { cs.forEach((c) => c && this._s.add(c)); },
                remove(...cs) { cs.forEach((c) => this._s.delete(c)); },
                toggle(c, f) { if (f === undefined) f = !this._s.has(c); if (f) this._s.add(c); else this._s.delete(c); },
                contains(c) { return this._s.has(c); },
              },
              setAttribute(k, v) {
                this.attrs[k] = String(v);
                if (k === 'id') this.id = String(v);
                if (k === 'class') String(v).split(/\\s+/).forEach((c) => c && this.classList.add(c));
                if (k.startsWith('data-')) {
                  const dk = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
                  this.dataset[dk] = String(v);
                }
              },
              appendChild(ch) { if (ch != null) this.children.push(typeof ch === 'string' ? { textContent: ch, children: [] } : ch); return ch; },
              append(...chs) { chs.forEach((c) => this.appendChild(c)); },
              replaceChildren(...chs) { this.children = []; chs.forEach((c) => this.appendChild(c)); },
              addEventListener() {},
              focus() {},
              setPointerCapture() {},
              closest() { return null; },
              querySelectorAll(sel) {
                const res = [];
                const walk = (n) => {
                  if (!n || typeof n !== 'object') return;
                  let ok = false;
                  if (sel.startsWith('#')) ok = n.id === sel.slice(1);
                  else if (sel.startsWith('.')) ok = n.classList && n.classList.contains(sel.slice(1));
                  else if (sel.startsWith('[data-') && sel.endsWith(']')) {
                    const attr = sel.slice(1, -1);
                    const [ak, av] = attr.split('=');
                    ok = av ? n.attrs && n.attrs[ak] === av.replace(/['"]/g, '') : !!(n.attrs && ak in n.attrs);
                  }
                  if (ok) res.push(n);
                  (n.children || []).forEach(walk);
                };
                (this.children || []).forEach(walk);
                return res;
              },
              querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
            };
            return el;
          };
          globalThis.document.createElement = mkNode;
          globalThis.document.createElementNS = (_, tag) => mkNode(tag);
          HX.h = (spec, props, ...kids) => {
            let tag = 'div', id = '', classes = [];
            const parts = String(spec).split(/(?=[#.])/);
            parts.forEach((p) => {
              if (p.startsWith('#')) id = p.slice(1);
              else if (p.startsWith('.')) classes.push(p.slice(1));
              else if (p) tag = p;
            });
            const el = mkNode(tag);
            if (id) el.id = id;
            classes.forEach((c) => el.classList.add(c));
            if (props && typeof props === 'object') {
              Object.entries(props).forEach(([k, v]) => {
                if (v == null || v === false) return;
                if (k === 'class') String(v).split(/\\s+/).forEach((c) => c && el.classList.add(c));
                else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
                else if (k.startsWith('on') && typeof v === 'function') el[k] = v;
                else if (k === 'hidden') el.hidden = !!v;
                else if (k === 'value') el.value = String(v);
                else el.setAttribute(k, v);
              });
            }
            const addKid = (c) => {
              if (c == null || c === false) return;
              if (Array.isArray(c)) c.forEach(addKid);
              else if (typeof c === 'string' || typeof c === 'number') { el.textContent += String(c); el.appendChild(String(c)); }
              else el.appendChild(c);
            };
            kids.forEach(addKid);
            return el;
          };
          const root = mkNode('div');
          root.id = 'viewDj';
          const appEl = mkNode('div');
          appEl.id = 'app';
          appEl.classList.add('bottom-min');
          let bottomToggled = 0, selectedTrack = null;
          HX.toggleBottom = () => { bottomToggled++; appEl.classList.toggle('bottom-min'); };
          HX.select = (tid) => { selectedTrack = tid; };
          globalThis.document.getElementById = (id) => (id === 'viewDj' ? root : id === 'app' ? appEl : root.querySelector('#' + id));

          HX.renderDj();

          const wetSlider = root.querySelector('#djFilterWet');
          const wetVal = root.querySelector('#val_filter_mix');
          const initialWet = wetVal && wetVal.textContent;
          wetSlider.oninput({ target: { value: '42' }, stopPropagation() {} });
          const afterSlide = { mix: HX.djState.filter_mix, txt: wetVal.textContent };
          wetSlider.ondblclick({ currentTarget: wetSlider, preventDefault() {}, stopPropagation() {} });
          const afterReset = { mix: HX.djState.filter_mix, txt: wetVal.textContent };

          const pumpSlider = root.querySelector('#djPumpWet');
          const pumpVal = root.querySelector('#val_pump_mix');
          const initialPumpWet = pumpVal && pumpVal.textContent;
          pumpSlider.oninput({ target: { value: '55' }, stopPropagation() {} });
          const afterPumpSlide = { mix: HX.djState.pump_mix, txt: pumpVal.textContent };
          pumpSlider.ondblclick({ currentTarget: pumpSlider, preventDefault() {}, stopPropagation() {} });
          const afterPumpReset = { mix: HX.djState.pump_mix, txt: pumpVal.textContent };

          const hasDelayFull = !!root.querySelector('#djDelayFull');
          const hasDelayDrums = !!root.querySelector('#djDelayDrums');
          const hasWideMidi = !!root.querySelector('#djMidi');
          const hasWideReset = !!root.querySelector('#djReset');
          const hasPumpShift = !!root.querySelector('#djPumpShift');
          const hasPumpDrumsDry = !!root.querySelector('#djPumpDrumsDry');
          const hasKnobsRowTop = !!(root.children[1] && root.children[1].classList.contains('dj-knobs-panel'));
          const hasFadersRowBottom = !!(root.children[root.children.length - 1] && root.children[root.children.length - 1].classList.contains('dj-faders-panel'));
          const faderColsInBottomRow = root.querySelector('.dj-faders-row').querySelectorAll('.dj-fader-col').length;

          const knobCards = root.querySelectorAll('.dj-knob');
          const presetSelects = root.querySelectorAll('.dj-knob-preset');
          const hasFillMaster = !!root.querySelector('#djFillMaster');
          const hasFillDrums = !!root.querySelector('#djFillDrums');
          const hasLatch = !!root.querySelector('#djLatch');

          /* Test reliable double-pointerdown on first rotary dial */
          const firstDial = root.querySelector('.dj-rotary');
          firstDial.onpointerdown({ button: 0, clientX: 50, clientY: 50, pointerId: 1, preventDefault() {}, stopPropagation() {} });
          firstDial.onpointerdown({ button: 0, clientX: 51, clientY: 51, pointerId: 1, preventDefault() {}, stopPropagation() {} });

          console.log(JSON.stringify({
            initialWet, afterSlide, afterReset,
            initialPumpWet, afterPumpSlide, afterPumpReset,
            hasDelayFull, hasDelayDrums, hasWideMidi, hasWideReset,
            hasPumpShift, hasPumpDrumsDry, hasKnobsRowTop, hasFadersRowBottom, faderColsInBottomRow,
            knobCount: knobCards.length, selectCount: presetSelects.length,
            hasFillMaster, hasFillDrums, hasLatch,
            bottomToggled, selectedTrack,
          }));
        """)
        self.assertEqual(out["initialWet"], "85%")
        self.assertEqual(out["afterSlide"], {"mix": 0.42, "txt": "42%"})
        self.assertIn(out["afterReset"], ({"mix": 0.85, "txt": "85%"}, {"mix": 1.0, "txt": "100%"}))
        self.assertEqual(out["initialPumpWet"], "100%")
        self.assertEqual(out["afterPumpSlide"], {"mix": 0.55, "txt": "55%"})
        self.assertIn(out["afterPumpReset"], ({"mix": 0.5, "txt": "50%"}, {"mix": 1.0, "txt": "100%"}))
        self.assertTrue(out["hasDelayFull"])
        self.assertTrue(out["hasDelayDrums"])
        self.assertTrue(out["hasWideMidi"])
        self.assertTrue(out["hasWideReset"])
        self.assertTrue(out["hasPumpShift"])
        self.assertTrue(out["hasPumpDrumsDry"])
        self.assertTrue(out["hasKnobsRowTop"])
        self.assertTrue(out["hasFadersRowBottom"])
        self.assertEqual(out["faderColsInBottomRow"], 7)
        self.assertEqual(out["knobCount"], 30)     # 14 main + 16 custom macros
        self.assertEqual(out["selectCount"], 30)   # 1 per-knob preset <select> on every knob card
        self.assertTrue(out["hasFillMaster"])
        self.assertTrue(out["hasFillDrums"])
        self.assertFalse(out["hasLatch"])
        self.assertEqual(out["bottomToggled"], 1)
        self.assertEqual(out["selectedTrack"], "m")

    def test_performance_knobs_responsive_grid_and_condensed_delay_card(self):
        css = (JS.parent / "css" / "app.css").read_text(encoding="utf-8")
        js = (JS / "dj.js").read_text(encoding="utf-8")
        self.assertIn(".dj-knobs-panel { container-type: inline-size; container-name: dj-knobs-panel; }", css)
        self.assertIn("grid-template-columns: repeat(7, minmax(0, 1fr));", css)
        self.assertIn("@container dj-knobs-panel (min-width: 2040px)", css)
        self.assertIn("grid-template-columns: repeat(14, minmax(0, 1fr));", css)
        self.assertIn(".dj-knob-dial-row", css)
        self.assertIn(".dj-delay-side-src", css)
        self.assertIn("delay-modes { grid-template-columns: repeat(3, minmax(0, 1fr));", css)
        self.assertIn(".dj-knob-sub.dj-pump-rate", css)
        self.assertIn(".dj-knob-sub.dj-dist-modes", css)
        self.assertIn("div.dj-knob-dial-row.has-side", js)
        self.assertIn("div.dj-delay-side-src", js)

    def test_no_companion_mount_while_playing_and_no_premount_on_session_load(self):
        out = self.run_js("""
          const drUri = 'urn:hypnomix:drive';
          ENGINE.plugins.push({ name: 'HypnoMix Drive', type: 'lv2', pluginId: 'lv2:' + drUri, uniqueId: drUri });
          /* 1. A session load never puts HypnoMix Entrancer on the bus (it goes on when DJ Mode is used) */
          HX.T.playing = false;
          HX.S.ui.view = 'arrange';
          HX.emit('session'); await settle();
          const premounted = HX.djState.connected || ENGINE.chains.m.some((p) => p.name === 'HypnoMix Entrancer');

          /* 2. While playing in DJ view, selecting an external LV2 companion defers plugin_add until stop */
          HX.T.playing = true;
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          const addsBefore = calls.filter((c) => c[0].startsWith('plugin_add')).length;
          HX.djState.distortion = 0.60;
          HX.applyDjKnobPreset('distortion', 'os_hx_drive');
          await settle();
          const addsWhilePlaying = calls.filter((c) => c[0].startsWith('plugin_add')).length - addsBefore;
          const pendingWhilePlaying = !!HX.djEngine._pendingMountOnStop;

          /* 3. Stopping transport mounts the deferred companion cleanly */
          HX.T.playing = false;
          HX.emit('transport'); await settle();
          const mountedAfterStop = ENGINE.chains.m.some((p) => p.name === 'HypnoMix Drive');
          console.log(JSON.stringify({ premounted, addsWhilePlaying, pendingWhilePlaying, mountedAfterStop }));
        """)
        self.assertFalse(out["premounted"])
        self.assertEqual(out["addsWhilePlaying"], 0)
        self.assertTrue(out["pendingWhilePlaying"])
        self.assertTrue(out["mountedAfterStop"])

    def test_distortion_knob_immune_to_poll_echo_and_companion_zero_port(self):
        out = self.run_js("""
          HX.S.session.master.devices = [{
            name: 'HypnoMix Entrancer', real: true, index: 1,
            params: [{ realIndex: 20, v: 0, min: 0, max: 1 }],
          }];
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          HX.djState.distortion = 0.68;
          HX.applyDjKnobPreset('distortion', 'os_hx_drive');
          await settle();
          /* Even after 850ms grace window expires, companion-routed port 20 = 0 must NEVER reset state.distortion */
          const origNow = Date.now;
          Date.now = () => origNow() + 5000;
          HX.S.session.master.devices[0].params[0].v = 0.0;
          HX.emit('param', { trackId: 'm', param: 'devParam', key: [0, 0] });
          const afterCompanionPoll = HX.djState.distortion;

          /* Switch to internal tube_drive and verify within 850ms of user input a stale 0 echo is also ignored */
          Date.now = origNow;
          HX.applyDjKnobPreset('distortion', 'tube_drive');
          await settle();
          HX.emit('param', { trackId: 'm', param: 'devParam', key: [0, 0] });
          const afterGracePoll = HX.djState.distortion;
          console.log(JSON.stringify({ afterCompanionPoll, afterGracePoll }));
        """)
        self.assertAlmostEqual(out["afterCompanionPoll"], 0.68, places=2)
        self.assertAlmostEqual(out["afterGracePoll"], 0.68, places=2)

    def test_delay_drums_only_2bar_pump_wet_dry_and_presets_keep_knobs(self):
        out = self.run_js("""
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          HX.djState.delay_mix = 0.55;
          HX.djState.delay_mode = 'dub';
          HX.djState.delayDrumsOnly = true;
          HX.djState.delay_div = '2 bar';
          HX.djState.pump_depth = 0.80;
          HX.djState.pump_mix = 0.50;
          HX.djState.distortion = 0.62;
          HX.djState._userTouchedKnobs = { distortion: true, delay_mix: true };
          await HX.djSyncEngine(); await settle();
          const v = ENGINE.values['m:1'];
          const sentModes = { delayModePort: v[8], delayDivPort: v[9], pumpPort: v[13], pumpKnob: HX.djState.pump_depth };

          /* Changing top preset or per-knob preset NEVER turns down user-raised knobs */
          HX.applyDjPreset('deep_house_warm');
          await settle();
          const afterPreset = { dist: HX.djState.distortion, dly: HX.djState.delay_mix, pump: HX.djState.pump_depth };
          HX.applyDjKnobPreset('filter_drift', 'wob_1_8t');
          HX.applyDjKnobPreset('filter_pos', 'wah_bp');
          await settle();
          const wahDriftPort = ENGINE.values['m:1'][4];
          HX.applyDjKnobPreset('filter_pos', 'vowel_talk');
          await settle();
          const vowelDriftPort = ENGINE.values['m:1'][4];
          console.log(JSON.stringify({ sentModes, afterPreset, wahDriftPort, vowelDriftPort }));
        """)
        self.assertEqual(out["sentModes"]["delayModePort"], 8)     # 'dub' (2) + 6 = 8 (Drums Only)
        self.assertEqual(out["sentModes"]["delayDivPort"], 6)      # '2 bar' = index 6
        self.assertAlmostEqual(out["sentModes"]["pumpPort"], 0.40, places=3)  # 0.80 * 0.50
        self.assertAlmostEqual(out["sentModes"]["pumpKnob"], 0.80, places=3)
        self.assertAlmostEqual(out["afterPreset"]["dist"], 0.62, places=2)
        self.assertAlmostEqual(out["afterPreset"]["dly"], 0.55, places=2)
        self.assertGreaterEqual(out["afterPreset"]["pump"], 0.80)
        self.assertAlmostEqual(out["wahDriftPort"], 100.0833, places=3)
        self.assertAlmostEqual(out["vowelDriftPort"], 200.0833, places=3)

    def test_uniform_quick_opts_and_wet_sliders_on_all_29_knob_cards(self):
        out = self.run_js("""
          const mkNode = (tag) => {
            const el = {
              tagName: String(tag || 'DIV').toUpperCase(),
              id: '', dataset: {}, attrs: {}, children: [], textContent: '', hidden: false, value: '',
              style: { setProperty() {}, removeProperty() {} },
              classList: {
                _s: new Set(),
                add(...cs) { cs.forEach((c) => c && this._s.add(c)); },
                remove(...cs) { cs.forEach((c) => this._s.delete(c)); },
                toggle(c, f) { if (f === undefined) f = !this._s.has(c); if (f) this._s.add(c); else this._s.delete(c); },
                contains(c) { return this._s.has(c); },
              },
              setAttribute(k, v) {
                this.attrs[k] = String(v);
                if (k === 'id') this.id = String(v);
                if (k === 'class') String(v).split(/\\s+/).forEach((c) => c && this.classList.add(c));
                if (k.startsWith('data-')) {
                  const dk = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
                  this.dataset[dk] = String(v);
                }
              },
              appendChild(ch) { if (ch != null) this.children.push(typeof ch === 'string' ? { textContent: ch, children: [] } : ch); return ch; },
              append(...chs) { chs.forEach((c) => this.appendChild(c)); },
              replaceChildren(...chs) { this.children = []; chs.forEach((c) => this.appendChild(c)); },
              addEventListener() {},
              querySelectorAll(sel) {
                const res = [];
                const walk = (n) => {
                  if (!n || typeof n !== 'object') return;
                  let ok = false;
                  if (sel.startsWith('#')) ok = n.id === sel.slice(1);
                  else if (sel.startsWith('.')) ok = n.classList && n.classList.contains(sel.slice(1));
                  else if (sel.startsWith('[') && sel.endsWith(']')) {
                    const attr = sel.slice(1, -1);
                    const [ak, av] = attr.split('=');
                    ok = av ? n.attrs && n.attrs[ak] === av.replace(/['"]/g, '') : !!(n.attrs && ak in n.attrs);
                  }
                  if (ok) res.push(n);
                  (n.children || []).forEach(walk);
                };
                (this.children || []).forEach(walk);
                return res;
              },
              querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
            };
            return el;
          };
          globalThis.document.createElement = mkNode;
          globalThis.document.createElementNS = (_, tag) => mkNode(tag);
          HX.h = (spec, props, ...kids) => {
            let tag = 'div', id = '', classes = [];
            String(spec).split(/(?=[#.])/).forEach((p) => {
              if (p.startsWith('#')) id = p.slice(1);
              else if (p.startsWith('.')) classes.push(p.slice(1));
              else if (p) tag = p;
            });
            const el = mkNode(tag);
            if (id) el.id = id;
            classes.forEach((c) => el.classList.add(c));
            if (props && typeof props === 'object') {
              Object.entries(props).forEach(([k, v]) => {
                if (v == null || v === false) return;
                if (k === 'class') String(v).split(/\\s+/).forEach((c) => c && el.classList.add(c));
                else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
                else if (k.startsWith('on') && typeof v === 'function') el[k] = v;
                else if (k === 'hidden') el.hidden = !!v;
                else if (k === 'value') el.value = String(v);
                else el.setAttribute(k, v);
              });
            }
            const addKid = (c) => {
              if (c == null || c === false) return;
              if (Array.isArray(c)) c.forEach(addKid);
              else if (typeof c === 'string' || typeof c === 'number') { el.textContent += String(c); el.appendChild(String(c)); }
              else el.appendChild(c);
            };
            kids.forEach(addKid);
            return el;
          };
          const root = mkNode('div'); root.id = 'viewDj';
          const appEl = mkNode('div'); appEl.id = 'app';
          globalThis.document.getElementById = (id) => (id === 'viewDj' ? root : id === 'app' ? appEl : root.querySelector('#' + id));

          HX.renderDj();
          const cards = root.querySelectorAll('.dj-knob');
          const optsCount = cards.filter((c) => !!c.querySelector('.dj-knob-opts')).length;
          const wetCount = cards.filter((c) => !!c.querySelector('.dj-wet-slider')).length;
          const filterWetEl = root.querySelector('#djFilterWet');
          const pumpWetEl = root.querySelector('#djPumpWet');
          console.log(JSON.stringify({
            cardCount: cards.length,
            optsCount,
            wetCount,
            filterWetVal: filterWetEl ? String(filterWetEl.value) : null,
            pumpWetVal: pumpWetEl ? String(pumpWetEl.value) : null,
          }));
        """)
        self.assertEqual(out["cardCount"], 30)
        self.assertEqual(out["optsCount"], 30)
        self.assertEqual(out["wetCount"], 30)
        self.assertEqual(out["filterWetVal"], "85")
        self.assertEqual(out["pumpWetVal"], "100")

    def test_slowmo_speed_slider_and_curated_preset_groups(self):
        out = self.run_js("""
          const mkNode = (tag) => {
            const el = {
              tagName: String(tag || 'DIV').toUpperCase(),
              id: '', dataset: {}, attrs: {}, children: [], textContent: '', hidden: false, value: '',
              style: { setProperty() {}, removeProperty() {} },
              classList: {
                _s: new Set(),
                add(...cs) { cs.forEach((c) => c && this._s.add(c)); },
                remove(...cs) { cs.forEach((c) => this._s.delete(c)); },
                toggle(c, f) { if (f === undefined) f = !this._s.has(c); if (f) this._s.add(c); else this._s.delete(c); },
                contains(c) { return this._s.has(c); },
              },
              setAttribute(k, v) {
                this.attrs[k] = String(v);
                if (k === 'id') this.id = String(v);
                if (k === 'class') String(v).split(/\\s+/).forEach((c) => c && this.classList.add(c));
                if (k.startsWith('data-')) {
                  const dk = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
                  this.dataset[dk] = String(v);
                }
              },
              appendChild(ch) { if (ch != null) this.children.push(typeof ch === 'string' ? { textContent: ch, children: [] } : ch); return ch; },
              append(...chs) { chs.forEach((c) => this.appendChild(c)); },
              replaceChildren(...chs) { this.children = []; chs.forEach((c) => this.appendChild(c)); },
              addEventListener() {},
              querySelectorAll(sel) {
                const res = [];
                const walk = (n) => {
                  if (!n || typeof n !== 'object') return;
                  let ok = false;
                  if (sel.startsWith('#')) ok = n.id === sel.slice(1);
                  else if (sel.startsWith('.')) ok = n.classList && n.classList.contains(sel.slice(1));
                  if (ok) res.push(n);
                  (n.children || []).forEach(walk);
                };
                (this.children || []).forEach(walk);
                return res;
              },
              querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
            };
            return el;
          };
          globalThis.document.createElement = mkNode;
          globalThis.document.createElementNS = (_, tag) => mkNode(tag);
          HX.h = (spec, props, ...kids) => {
            let tag = 'div', id = '', classes = [];
            String(spec).split(/(?=[#.])/).forEach((p) => {
              if (p.startsWith('#')) id = p.slice(1);
              else if (p.startsWith('.')) classes.push(p.slice(1));
              else if (p) tag = p;
            });
            const el = mkNode(tag);
            if (id) el.id = id;
            classes.forEach((c) => el.classList.add(c));
            if (props && typeof props === 'object') {
              Object.entries(props).forEach(([k, v]) => {
                if (v == null || v === false) return;
                if (k === 'class') String(v).split(/\\s+/).forEach((c) => c && el.classList.add(c));
                else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
                else if (k.startsWith('on') && typeof v === 'function') el[k] = v;
                else if (k === 'hidden') el.hidden = !!v;
                else if (k === 'value') el.value = String(v);
                else el.setAttribute(k, v);
              });
            }
            const addKid = (c) => {
              if (c == null || c === false) return;
              if (Array.isArray(c)) c.forEach(addKid);
              else if (typeof c === 'string' || typeof c === 'number') { el.textContent += String(c); el.appendChild(String(c)); }
              else el.appendChild(c);
            };
            kids.forEach(addKid);
            return el;
          };
          const root = mkNode('div'); root.id = 'viewDj';
          const appEl = mkNode('div'); appEl.id = 'app';
          globalThis.document.getElementById = (id) => (id === 'viewDj' ? root : id === 'app' ? appEl : root.querySelector('#' + id));

          HX.djSetSlowMo(true);
          HX.renderDj();

          const speedSlider = root.querySelector('#djSlowMoSpeed');
          const hasSpeedSlider = !!speedSlider;
          if (speedSlider && speedSlider.oninput) {
            speedSlider.oninput({ target: { value: '5' }, stopPropagation() {} });
          } else {
            HX.djSetSlowMoSpeed(5);
          }
          const slowBars = HX.djState.slowMoBars;

          const spFast = root.querySelector('#djSlowMoSpeed');
          if (spFast && spFast.oninput) {
            spFast.oninput({ target: { value: '75' }, stopPropagation() {} });
          } else {
            HX.djSetSlowMoSpeed(75);
          }
          const fastBars = HX.djState.slowMoBars;

          const presetCounts = {};
          const activeAutoCounts = {};
          for (const [pid, p] of Object.entries(HX.DJ_SLOW_MO_PRESETS)) {
            presetCounts[pid] = Object.keys(p.knobs || {}).length;
            HX.djApplySlowMoPreset(pid);
            activeAutoCounts[pid] = Object.values(HX.djState.slowMoKnobs || {}).filter(Boolean).length;
          }
          const dreamPumpMul = HX.DJ_SLOW_MO_PRESETS.dream_drift.knobs.pump_depth.mul;
          HX.djSetSlowMo(false);

          console.log(JSON.stringify({ hasSpeedSlider, slowBars, fastBars, presetCounts, activeAutoCounts, dreamPumpMul }));
        """)
        self.assertTrue(out["hasSpeedSlider"])
        self.assertGreaterEqual(out["slowBars"], 32.0)
        self.assertLessEqual(out["slowBars"], 48.0)
        self.assertGreaterEqual(out["fastBars"], 2.0)
        self.assertLessEqual(out["fastBars"], 4.0)
        self.assertGreaterEqual(len(out["presetCounts"]), 5)
        for pid, cnt in out["presetCounts"].items():
            self.assertGreaterEqual(cnt, 4, f"{pid} should enable >= 4 knobs")
            self.assertLessEqual(cnt, 6, f"{pid} should enable <= 6 knobs (never all 13)")
            self.assertEqual(out["activeAutoCounts"][pid], cnt)
        self.assertGreaterEqual(out["dreamPumpMul"], 3.0)

    def test_cpu_load_slider_and_effect_priority_shedding(self):
        out = self.run_js("""
          const mkNode = (tag) => {
            const el = {
              tagName: String(tag || 'DIV').toUpperCase(),
              id: '', dataset: {}, attrs: {}, children: [], textContent: '', hidden: false, value: '',
              style: { setProperty() {}, removeProperty() {} },
              classList: {
                _s: new Set(),
                add(...cs) { cs.forEach((c) => c && this._s.add(c)); },
                remove(...cs) { cs.forEach((c) => this._s.delete(c)); },
                toggle(c, f) { if (f === undefined) f = !this._s.has(c); if (f) this._s.add(c); else this._s.delete(c); },
                contains(c) { return this._s.has(c); },
              },
              setAttribute(k, v) {
                this.attrs[k] = String(v);
                if (k === 'id') this.id = String(v);
                if (k === 'class') String(v).split(/\\s+/).forEach((c) => c && this.classList.add(c));
                if (k.startsWith('data-')) {
                  const dk = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
                  this.dataset[dk] = String(v);
                }
              },
              appendChild(ch) { if (ch != null) this.children.push(typeof ch === 'string' ? { textContent: ch, children: [] } : ch); return ch; },
              append(...chs) { chs.forEach((c) => this.appendChild(c)); },
              replaceChildren(...chs) { this.children = []; chs.forEach((c) => this.appendChild(c)); },
              addEventListener() {},
              querySelectorAll(sel) {
                const res = [];
                const walk = (n) => {
                  if (!n || typeof n !== 'object') return;
                  let ok = false;
                  if (sel.startsWith('#')) ok = n.id === sel.slice(1);
                  else if (sel.startsWith('.')) ok = n.classList && n.classList.contains(sel.slice(1));
                  else if (sel.startsWith('[') && sel.endsWith(']')) {
                    const attr = sel.slice(1, -1);
                    const [ak, av] = attr.split('=');
                    ok = av ? n.attrs && n.attrs[ak] === av.replace(/['"]/g, '') : !!(n.attrs && ak in n.attrs);
                  }
                  if (ok) res.push(n);
                  (n.children || []).forEach(walk);
                };
                (this.children || []).forEach(walk);
                return res;
              },
              querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
            };
            return el;
          };
          globalThis.document.createElement = mkNode;
          globalThis.document.createElementNS = (_, tag) => mkNode(tag);
          HX.h = (spec, props, ...kids) => {
            let tag = 'div', id = '', classes = [];
            String(spec).split(/(?=[#.])/).forEach((p) => {
              if (p.startsWith('#')) id = p.slice(1);
              else if (p.startsWith('.')) classes.push(p.slice(1));
              else if (p) tag = p;
            });
            const el = mkNode(tag);
            if (id) el.id = id;
            classes.forEach((c) => el.classList.add(c));
            if (props && typeof props === 'object') {
              Object.entries(props).forEach(([k, v]) => {
                if (v == null || c_false(v)) return;
                function c_false(x) { return x === false; }
                if (k === 'class') String(v).split(/\\s+/).forEach((c) => c && el.classList.add(c));
                else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
                else if (k.startsWith('on') && typeof v === 'function') el[k] = v;
                else if (k === 'hidden') el.hidden = !!v;
                else if (k === 'value') el.value = String(v);
                else el.setAttribute(k, v);
              });
            }
            const addKid = (c) => {
              if (c == null || c === false) return;
              if (Array.isArray(c)) c.forEach(addKid);
              else if (typeof c === 'string' || typeof c === 'number') { el.textContent += String(c); el.appendChild(String(c)); }
              else el.appendChild(c);
            };
            kids.forEach(addKid);
            return el;
          };
          const root = mkNode('div'); root.id = 'viewDj';
          const appEl = mkNode('div'); appEl.id = 'app';
          globalThis.document.getElementById = (id) => (id === 'viewDj' ? root : id === 'app' ? appEl : root.querySelector('#' + id));

          HX.S.ui.view = 'dj';
          HX.emit('view', 'dj');
          await settle();

          Object.assign(HX.djState, {
            filter_pos: -0.50, reverb_mix: 0.60, delay_mix: 0.55, pump_depth: 0.70,
            washout: 0.40, saturation: 0.45, filter_res: 0.50, reverb_size: 0.88,
            delay_fb: 0.65, width_mod: 0.45, filter_drift: 0.50, phaser_mix: 0.55, distortion: 0.60,
          });
          HX.renderDj();
          const loadSlider = root.querySelector('#djEffectLoad');
          const hasLoadSlider = !!loadSlider;
          if (loadSlider && loadSlider.oninput) {
            loadSlider.oninput({ target: { value: '0' }, stopPropagation() {} });
          } else {
            HX.djSetEffectLoad(0);
          }
          await HX.djSyncEngine();
          await settle();

          const cardFor = (kid) => root.querySelectorAll('.dj-knob').find((c) => c.dataset.learn === kid);
          const hasShedClass = (kid) => { const c = cardFor(kid); return !!(c && c.classList.contains('knob-shed')); };
          const eng = ENGINE.values['m:1'];
          console.log(JSON.stringify({
            hasLoadSlider,
            prio: HX.DJ_EFFECT_PRIORITY,
            mainstayShed: ['filter_pos', 'reverb_mix', 'delay_mix', 'pump_depth'].map(hasShedClass),
            lowPrioShed: ['distortion', 'filter_drift', 'phaser_mix'].map(hasShedClass),
            engFilter: eng[1],
            engReverb: eng[5],
            engDelay: eng[7],
            engPump: eng[13],
            engDist: eng[20],
            engDrift: eng[3],
            engPhaser: eng[11],
          }));
        """)
        prio = out["prio"]
        self.assertEqual(prio["filter_pos"], 1)
        self.assertEqual(prio["reverb_mix"], 2)
        self.assertEqual(prio["delay_mix"], 3)
        self.assertEqual(prio["pump_depth"], 4)
        self.assertEqual(prio["distortion"], 13)
        self.assertEqual(prio["gate_depth"], 14)
        self.assertGreaterEqual(prio["filter_drift"], 11)
        self.assertGreaterEqual(prio["phaser_mix"], 11)
        self.assertTrue(out["hasLoadSlider"])
        self.assertEqual(out["mainstayShed"], [False, False, False, False])
        self.assertEqual(out["lowPrioShed"], [True, True, True])
        self.assertAlmostEqual(out["engFilter"], -0.50, places=2)
        self.assertGreater(out["engReverb"], 0.30)
        self.assertGreater(out["engDelay"], 0.30)
        self.assertGreater(out["engPump"], 0.25)
        self.assertEqual(out["engDist"], 0.0)
        self.assertEqual(out["engDrift"], 0.0)
        self.assertEqual(out["engPhaser"], 0.0)


@unittest.skipUnless(_node(), "node not installed")
class TestBrowserTurnaround(unittest.TestCase):
    def test_fill_now_increments_and_wraps_and_preset_is_index_22(self):
        src = (JS / "browser.js").read_text(encoding="utf-8")
        start = src.index("  const TA = (HX.turnaround = {")
        end = src.index("  /* a preset row of the Browser")
        body = HARNESS + "const S = { ui: { trackId: 'm' } };\n" + src[start:end] + r"""
(async () => {
  const t = HX.track('m');
  ENGINE.chains.m.push({ index: 1, name: 'HypnoMix Turnaround' });
  ENGINE.values['m:1'] = { 10: 999 };
  await TA.fillNow(t); const a = ENGINE.values['m:1'][10];
  await TA.fillNow(t); const b = ENGINE.values['m:1'][10];
  await TA.fillNow(t); const c = ENGINE.values['m:1'][10];
  await TA.setPreset(t, 1, 2);
  const none = await TA.fillNow(HX.track('g1'));
  console.log(JSON.stringify({ a, b, c, preset: ENGINE.values['m:1'][22], none, n: TA.PRESETS.length }));
})();
"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "t.js"
            p.write_text(body, encoding="utf-8")
            r = subprocess.run([_node(), str(p)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(20))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual((out["a"], out["b"], out["c"]), (1000, 0, 1))
        self.assertEqual(out["preset"], 2)
        self.assertFalse(out["none"])
        self.assertEqual(out["n"], 17)


class TestIndicesMatchTheLuaScripts(unittest.TestCase):
    """The JS indices are the order of dsp_params () in the shipped scripts: a reordered script breaks this test."""

    @staticmethod
    def names(script):
        text = (LUA / script).read_text(encoding="utf-8")
        block = text[text.index("function dsp_params"):text.index("\nend", text.index("function dsp_params"))]
        return re.findall(r'name\s*=\s*"([^"]+)"', block)

    def test_entrancer(self):
        n = self.names("hypnomix_entrancer.lua")
        self.assertEqual(n[0], "Trance Amount")
        self.assertEqual(n[4], "Drift Bars")
        self.assertEqual(n[8], "Delay Mode")
        self.assertEqual(n[9], "Delay Division")
        self.assertEqual(n[15], "Washout")
        self.assertTrue(n[16].startswith("Keep Lows"))
        self.assertEqual(n[17], "Wet/Dry Mix")
        self.assertEqual(n[18], "Tempo (BPM)")
        self.assertEqual(n[19], "Saturation")
        self.assertEqual(n[20], "Distortion")
        self.assertEqual(n[28], "Filter Wet/Dry")
        self.assertEqual(n[29], "Phaser Stages")
        self.assertEqual(n[30], "Pump Rate")
        self.assertEqual(n[31], "Saturation Mode")
        self.assertEqual(n[32], "Distortion Mode")
        self.assertEqual(n[33], "Pump Shift +1 Beat")
        self.assertEqual(n[34], "Pump Drums Dry")
        self.assertEqual(n[35], "Pump Auto Beat")
        self.assertEqual(n[36], "Trance Gate")
        self.assertEqual(n[37], "Gate Mode")
        self.assertEqual(len(n), 38)
        js = (JS / "dj.js").read_text(encoding="utf-8")
        self.assertIn("['washout', 15]", js)
        self.assertNotRegex(js, r"9fdf9cef|uniqueId:\s*'[0-9a-f]{40}'")    # never a hard-coded script hash

    def test_turnaround(self):
        n = self.names("hypnomix_turnaround.lua")
        self.assertEqual(n[10], "Fill Now")
        self.assertEqual(n[22], "Preset")
        js = (JS / "browser.js").read_text(encoding="utf-8")
        self.assertIn("PRESET_INDEX: 22, FILL_INDEX: 10, FILL_MAX: 1000", js)


class TestEntrancerOwner(unittest.TestCase):
    def setUp(self):
        self._state = dict(DW._ENTRANCER_STATE)
        self._link = dict(DW._ENTRANCER_LINK)

    def tearDown(self):
        DW._ENTRANCER_STATE.clear(); DW._ENTRANCER_STATE.update(self._state)
        DW._ENTRANCER_LINK.clear(); DW._ENTRANCER_LINK.update(self._link)

    def test_engine_owner_is_reported_and_app_owner_clears_it(self):
        code, r = DW.entrancer_post({"owner": "engine", "engine_track": "m", "engine_plugin_index": 2, "washout": 0.4})
        self.assertEqual(code, 200)
        self.assertTrue(r["connected"])
        self.assertEqual(r["owner"], "engine")
        self.assertEqual(r["engine"], {"track": "m", "plugin_index": 2})
        self.assertTrue(DW.entrancer_get()["connected"])
        code, r = DW.entrancer_post({"owner": "app"})
        self.assertFalse(r["connected"])
        self.assertIsNone(r["engine"])

    def test_no_owner_field_leaves_the_link_alone(self):
        DW.entrancer_post({"owner": "engine", "engine_track": "m", "engine_plugin_index": 0})
        _, r = DW.entrancer_post({"trance": 0.7})
        self.assertTrue(r["connected"])

    def test_bad_owner_is_a_400(self):
        for bad in ({"owner": "both"}, {"owner": "engine"}, {"owner": "engine", "engine_track": "m", "engine_plugin_index": -1},
                    {"owner": "engine", "engine_track": "m", "engine_plugin_index": True}):
            with self.assertRaises(ValueError):
                DW.entrancer_post(bad)

    def test_a_400_changes_nothing(self):
        before = dict(DW._ENTRANCER_STATE)
        with self.assertRaises(ValueError):
            DW.entrancer_post({"washout": 0.9, "trance": 0.1, "owner": "both"})
        with self.assertRaises(ValueError):
            DW.entrancer_post({"washout": 0.9, "mix": "loud"})
        self.assertEqual(DW._ENTRANCER_STATE, before)

    def test_offline_render_still_works_and_keep_lows_reaches_it(self):
        import numpy as np
        sr = 22050
        t = np.arange(sr) / sr
        x = (0.4 * np.sin(2 * np.pi * 60 * t) + 0.2 * np.sin(2 * np.pi * 1000 * t)).tolist()
        DW.entrancer_post({"owner": "engine", "engine_track": "m", "engine_plugin_index": 0})
        _, on = DW.entrancer_post({"samples": x, "sr": sr, "washout": 0.0, "filter_pos": 0.9, "keep_lows": True})
        _, off = DW.entrancer_post({"samples": x, "sr": sr, "washout": 0.0, "filter_pos": 0.9, "keep_lows": False})
        self.assertIn("samples", on)

        def low(r):                                   # 60 Hz energy of the output
            y = np.asarray(r["samples"])[:, 0]
            f = np.fft.rfftfreq(len(y), 1 / sr)
            return float(np.sum(np.abs(np.fft.rfft(y))[(f > 40) & (f < 90)] ** 2))
        self.assertGreater(low(on), low(off) * 4)      # the kept 60 Hz bypasses the DJ high-pass


class TestEntrancerOfflineAutoBeat(unittest.TestCase):
    def test_offline_pump_auto_beat_detects_offgrid_kick_and_renders_clean_audio(self):
        import numpy as np
        from hypnomix.session import entrancer_fx

        sr = 48000
        bpm = 120.0
        beat_s = 60.0 / bpm
        shift_beats = 0.30
        expected_offset_s = shift_beats * beat_s  # 0.15 s at 120 BPM
        n = int(round(4 * 4 * beat_s * sr))       # 4 bars = 16 beats = 8.0 s
        t = np.arange(n, dtype=np.float64) / sr

        # Continuous stereo synth pad + four-on-the-floor sub kicks shifted off-grid by +0.30 beats
        pad_l = 0.14 * np.sin(2.0 * np.pi * 220.0 * t) + 0.10 * np.sin(2.0 * np.pi * 330.0 * t)
        pad_r = 0.14 * np.sin(2.0 * np.pi * 220.5 * t) + 0.10 * np.sin(2.0 * np.pi * 440.0 * t)
        kicks = np.zeros(n, dtype=np.float64)
        kick_len = int(0.18 * sr)
        kt = np.arange(kick_len, dtype=np.float64) / sr
        f_inst = 52.0 + (125.0 - 52.0) * np.exp(-kt / 0.022)
        kick_hit = 0.72 * np.sin(2.0 * np.pi * np.cumsum(f_inst) / sr) * np.exp(-kt / 0.075)
        for beat in range(16):
            i0 = int(round((beat + shift_beats) * beat_s * sr))
            i1 = min(n, i0 + kick_len)
            if i1 > i0:
                kicks[i0:i1] += kick_hit[:i1 - i0]

        stereo = np.stack([pad_l + kicks, pad_r + kicks], axis=1)
        detected_s = entrancer_fx._detect_kick_downbeat_s(stereo, sr, bpm)
        beat_err = abs(((detected_s - expected_offset_s + 0.5 * beat_s) % beat_s) - 0.5 * beat_s)
        self.assertLessEqual(
            beat_err,
            0.04,
            f"Expected kick offset near {expected_offset_s:.3f}s (mod {beat_s:.3f}s), got {detected_s:.4f}s (err {beat_err:.4f}s)",
        )

        rendered = entrancer_fx.render(
            stereo,
            sr,
            bpm,
            downbeat_s=0.0,
            trance=0.85,
            pump_depth=0.75,
            pump_mix=0.50,
            pump_drums_dry=True,
            pump_auto_beat=True,
        )
        self.assertEqual(rendered.shape, stereo.shape)
        self.assertTrue(bool(np.all(np.isfinite(rendered))))
        self.assertGreater(float(np.sqrt(np.mean(rendered ** 2))), 0.05)
        self.assertLessEqual(float(np.max(np.abs(rendered))), 1.0)

        unaligned = entrancer_fx.render(
            stereo,
            sr,
            bpm,
            downbeat_s=0.0,
            trance=0.85,
            pump_depth=0.75,
            pump_mix=0.50,
            pump_drums_dry=True,
            pump_auto_beat=False,
        )
        self.assertGreater(float(np.max(np.abs(rendered - unaligned))), 1e-3)


if __name__ == "__main__":
    unittest.main()


LIVE_MCP = r"""
globalThis.setTimeout = realSetTimeout; globalThis.clearTimeout = realClearTimeout;   // fetch needs real timers
var MCP_URL = process.env.HX_MCP_URL, _rid = 0;
HX.mcp.call = async function (name, a) {
  calls.push([name, JSON.parse(JSON.stringify(a || {}))]);
  const r = await fetch(MCP_URL, { method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream' },
    body: JSON.stringify({ jsonrpc: '2.0', id: ++_rid, method: 'tools/call', params: { name, arguments: a || {} } }) });
  let raw = await r.text();
  if (raw.includes('data:')) raw = raw.split('\n').filter((l) => l.startsWith('data:')).pop().slice(5);
  const msg = JSON.parse(raw);
  if (msg.error || (msg.result && msg.result.isError)) throw new Error(name + ': ' + JSON.stringify(msg.error || msg.result));
  const txt = ((msg.result && msg.result.content) || []).filter((c) => c.type === 'text').map((c) => c.text).join('\n');
  try { return JSON.parse(txt); } catch (e) { return txt; }
};
"""


@unittest.skipUnless(_node(), "node not installed")
class TestDjEntrancerLiveEngine(unittest.TestCase):
    """dj.js and the Browser's Turnaround helpers against a real, isolated Studio engine: the knobs change a bounce."""

    @classmethod
    def setUpClass(cls):
        from tests import test_studio_lua_dsp as L
        cls.L = L
        cls.inner = L.TestStudioLuaDspEngine
        cls.inner.setUpClass()          # skips when no engine kit is installed; isolated HOME / HYPNOMIX_* / scratch kit

    @classmethod
    def tearDownClass(cls):
        cls.inner.tearDownClass()

    def node(self, body, env_extra, files=("dj.js",), extra=""):
        import os
        src = HARNESS + LIVE_MCP + extra + "\n".join((JS / f).read_text(encoding="utf-8") for f in files) \
            + "\n(async () => {\n" + body + "\n})().catch((e) => { console.log('ERR ' + e.stack + ' ' + (e.cause && e.cause.stack)); process.exit(1); });\n"
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "t.js"
            p.write_text(src, encoding="utf-8")
            env = dict(os.environ, HX_MCP_URL=self.inner.cli.url, **env_extra)
            r = subprocess.run([_node(), str(p)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120), env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_dj_mode_knobs_change_the_bounce(self):
        import numpy as np
        import soundfile as sf
        cli, td = self.inner.cli, self.inner.td
        sr, n = 48000, 4 * 4 * 24000                   # 4 bars at 120 bpm
        t = np.arange(n) / sr
        sig = sum(a * np.sin(2 * np.pi * f * t) for a, f in ((0.35, 80), (0.2, 220), (0.14, 440), (0.08, 1760)))
        wav = td / "dj_tone.wav"
        sf.write(str(wav), np.stack([sig, sig], 1) * 0.5, sr, subtype="PCM_24")
        tid = cli.tool("tracks_add", {"type": "audio", "count": 1, "name": "Drums", "inputChannels": 2, "outputChannels": 2})["created"]["routes"][0]["id"]
        cli.tool("session_import_audio", {"paths": [str(wav)], "mode": "to_track", "track_id": tid, "position_samples": 0})

        def bounce(name):
            out = td / name
            cli.tool("track_bounce", {"track_id": tid, "path": str(out), "start_samples": 0, "end_samples": n, "bit_depth": 24, "wait_ms": 60000})
            return self.L._analyze_tone(out)                     # (rms dBFS, <250 Hz share, centroid)

        dry = bounce("dj_dry.wav")
        # DJ Mode opens on the Drums bus (the harness's session says this track is the Drums group): the plug-in goes on
        out = self.node("""
          HX.S.session.tracks = [{ id: process.env.TID, name: 'Drums', real: true, isGroup: true }];
          HX.S.session.master = { id: '__none__', name: 'Master', real: true };
          HX.djState.bus = 'drums';
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await HX.djSyncEngine(); await settle();
          const viewAdds = calls.filter((c) => c[0].startsWith('plugin_add')).length;   // the view alone adds nothing
          const defaultEnabled = HX.djState.djEnabled;
          await HX.setDjEnabled(true); await settle();                                  // DJ: ON puts it on the bus
          console.log(JSON.stringify({ viewAdds, defaultEnabled, c: HX.djState.connected, ix: HX.djEngine.pluginIndex, reason: HX.djEngine.reason,
            adds: calls.filter((c) => c[0].startsWith('plugin_add')).map((c) => c[1].pluginId) }));
        """, {"TID": str(tid)})
        self.assertEqual(out["viewAdds"], 0, out)
        self.assertFalse(out["defaultEnabled"])                  # DJ Mode defaults to OFF on new songs
        self.assertTrue(out["c"], out)
        self.assertGreaterEqual(len(out["adds"]), 1)
        self.assertTrue(any(a.startswith("lua:") for a in out["adds"]))
        base = bounce("dj_default.wav")

        # turn knobs: enable DJ Mode first, then set DJ filter to ~1 kHz high-pass
        out = self.node("""
          HX.S.session.tracks = [{ id: process.env.TID, name: 'Drums', real: true, isGroup: true }];
          HX.S.session.master = { id: '__none__', name: 'Master', real: true };
          HX.djState.bus = 'drums';
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await HX.djSyncEngine(); await settle();
          const defaultEnabled = HX.djState.djEnabled;
          await HX.setDjEnabled(true);
          await settle();
          const adds = calls.filter((c) => c[0].startsWith('plugin_add')).length;
          HX.djState.filter_pos = 0.65; HX.djState.filter_mix = 1.0; HX.djState.keep_lows = false; HX.djState.trance = 1;
          await HX.djSyncEngine(); await settle();
          console.log(JSON.stringify({ adds, c: HX.djState.connected, defaultEnabled }));
        """, {"TID": str(tid)})
        self.assertTrue(out["defaultEnabled"])                   # a page opened on this song finds DJ Mode as the song has it: ON
        self.assertEqual(out["adds"], 0)                         # already on the bus: not added twice
        turned = bounce("dj_hp.wav")
        self.assertLess(turned[1], base[1] - 0.3, f"high-pass knob should strip the lows: {base} -> {turned}")
        self.assertGreater(turned[2], base[2] + 300)

        out = self.node("""
          HX.S.session.tracks = [{ id: process.env.TID, name: 'Drums', real: true, isGroup: true }];
          HX.S.session.master = { id: '__none__', name: 'Master', real: true };
          HX.djState.bus = 'drums';
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await HX.djSyncEngine(); await settle();
          console.log(JSON.stringify({ f: HX.djState.filter_pos, fm: HX.djState.filter_mix, kl: HX.djState.keep_lows, tr: HX.djState.trance }));
        """, {"TID": str(tid)})
        self.assertAlmostEqual(out["f"], 0.65, places=3)
        self.assertAlmostEqual(out["fm"], 1.0, places=3)
        self.assertFalse(out["kl"])
        self.assertAlmostEqual(out["tr"], 1.0, places=3)
        import os, sys
        if os.environ.get('HX_DJ_VERBOSE'):
            print('\nDJ bounce (rms dBFS, <250 Hz share, centroid Hz): dry', dry, 'default', base, 'HP 0.9/keep lows off', turned, file=sys.stderr)

    def test_turnaround_preset_and_fill_now_reach_the_engine(self):
        cli = self.inner.cli
        tid = cli.tool("tracks_add", {"type": "audio", "count": 1, "name": "TA", "inputChannels": 2, "outputChannels": 2})["created"]["routes"][0]["id"]
        avail = cli.tool("plugin_list_available", {"search": "HypnoMix Turnaround"})
        p = [x for x in avail["plugins"] if x["name"] == "HypnoMix Turnaround" and x["type"] == "lua"][0]
        pidx = cli.tool("plugin_add_by_plugin_id", {"id": tid, "pluginId": p["pluginId"]})["pluginIndex"]
        cli.tool("plugin_set_parameter_by_index_value", {"id": tid, "pluginIndex": pidx, "parameterIndex": 10, "value": 999})
        src = (JS / "browser.js").read_text(encoding="utf-8")
        ta = src[src.index("  const TA = (HX.turnaround = {"):src.index("  /* a preset row of the Browser")]
        out = self.node("""
          const t = { id: process.env.TID, name: 'TA', real: true };
          await TA.fillNow(t); await TA.fillNow(t); await TA.setPreset(t, +process.env.PIDX, 5);
          console.log('{}');
        """, {"TID": str(tid), "PIDX": str(pidx)}, files=(), extra="const S = { ui: {} };\n" + ta)
        desc = cli.tool("plugin_get_description", {"id": tid, "pluginIndex": pidx})
        v = {q["index"]: q["currentValue"] for q in desc["parameters"]}
        self.assertEqual(round(v[10]), 0)            # 999 → 1000 → wraps to 0
        self.assertEqual(round(v[22]), 5)            # Trance Lift
        self.assertEqual(out, {})
