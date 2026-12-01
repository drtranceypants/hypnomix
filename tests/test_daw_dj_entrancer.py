"""DJ Mode → the real HypnoMix Entrancer Lua plug-in, and the Browser's HypnoMix Turnaround presets / Fill Now
(hypnomix/app/daw/js/dj.js, browser.js, daw.py entrancer_get/entrancer_post).

The JS runs in node against a fake engine (plugin_list_available, track_get_info, plugin_add_by_plugin_id,
plugin_get_description, plugin_set_parameter_by_index_value); the parameter indices are the ones the Lua script
declares (hypnomix/ardour/lua/hypnomix_entrancer.lua: 0-17 driven, 18 = fallback tempo)."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from hypnomix.app import daw as DW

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
};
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
      if (name === 'plugin_add_by_plugin_id') {
        const p = ENGINE.plugins.find((x) => x.pluginId === a.pluginId);
        const ch = ENGINE.chains[a.id]; ch.push({ index: ch.length, name: p.name });
        return Promise.resolve({ pluginIndex: ch.length - 1 });
      }
      if (name === 'plugin_get_description') {
        const v = ENGINE.values[a.id + ':' + a.pluginIndex] || {};
        return Promise.resolve({ parameters: Object.keys(v).map((k) => ({ index: +k, currentValue: v[k], isControl: true, isInput: true })) });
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
    def run_js(self, body, files=("dj.js",)):
        src = HARNESS + "\n".join((JS / f).read_text(encoding="utf-8") for f in files) + "\n(async () => {\n" + body + "\n})().catch((e) => { console.log('ERR ' + e.stack + ' ' + (e.cause && e.cause.stack)); process.exit(1); });\n"
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "t.js"
            p.write_text(src, encoding="utf-8")
            r = subprocess.run([_node(), str(p)], capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_enable_inserts_lua_plugin_on_master_and_sends_0_to_17(self):
        out = self.run_js("""
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await settle();
          const add = calls.filter((c) => c[0].startsWith('plugin_add'));
          const s = sets();
          console.log(JSON.stringify({ add, idx: s.map((c) => c[1].parameterIndex), all: s.every((c) => c[1].id === 'm' && c[1].pluginIndex === 1),
            vals: ENGINE.values['m:1'], connected: HX.djState.connected, post: posts[posts.length - 1].body }));
        """)
        self.assertEqual(len(out["add"]), 1)
        self.assertEqual(out["add"][0], ["plugin_add_by_plugin_id", {"id": "m", "pluginId": "lua:abc123"}])   # the Lua one, by its listed id
        self.assertEqual(sorted(out["idx"]), list(range(18)))      # 18 (fallback tempo) is never driven
        self.assertTrue(out["all"])
        v = out["vals"]
        self.assertEqual(v["0"], 0.5)      # trance
        self.assertEqual(v["4"], 16)       # drift bars
        self.assertEqual(v["8"], 0)        # pingpong
        self.assertEqual(v["9"], 1)        # 3/16
        self.assertEqual(v["16"], 1)       # keep lows on
        self.assertEqual(v["17"], 1.0)     # mix
        self.assertTrue(out["connected"])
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
            r = subprocess.run([_node(), str(p)], capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual((out["a"], out["b"], out["c"]), (1000, 0, 1))
        self.assertEqual(out["preset"], 2)
        self.assertFalse(out["none"])
        self.assertEqual(out["n"], 8)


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
        self.assertEqual(len(n), 19)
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
            r = subprocess.run([_node(), str(p)], capture_output=True, text=True, encoding="utf-8", timeout=120, env=env)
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
          console.log(JSON.stringify({ c: HX.djState.connected, ix: HX.djEngine.pluginIndex, reason: HX.djEngine.reason,
            adds: calls.filter((c) => c[0].startsWith('plugin_add')).map((c) => c[1].pluginId) }));
        """, {"TID": str(tid)})
        self.assertTrue(out["c"], out)
        self.assertEqual(len(out["adds"]), 1)
        self.assertTrue(out["adds"][0].startswith("lua:"))
        base = bounce("dj_default.wav")

        # turn knobs: DJ filter to high-pass, keep lows off, then a re-open reads the engine's values back
        out = self.node("""
          HX.S.session.tracks = [{ id: process.env.TID, name: 'Drums', real: true, isGroup: true }];
          HX.S.session.master = { id: '__none__', name: 'Master', real: true };
          HX.djState.bus = 'drums';
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await HX.djSyncEngine(); await settle();
          const adds = calls.filter((c) => c[0].startsWith('plugin_add')).length;
          HX.djState.filter_pos = 0.9; HX.djState.keep_lows = false; HX.djState.trance = 1;
          await HX.djSyncEngine(); await settle();
          console.log(JSON.stringify({ adds, c: HX.djState.connected }));
        """, {"TID": str(tid)})
        self.assertEqual(out["adds"], 0)                         # already on the bus: not added twice
        turned = bounce("dj_hp.wav")
        self.assertLess(turned[1], base[1] - 0.3, f"high-pass knob should strip the lows: {base} -> {turned}")
        self.assertGreater(turned[2], base[2] + 300)

        out = self.node("""
          HX.S.session.tracks = [{ id: process.env.TID, name: 'Drums', real: true, isGroup: true }];
          HX.S.session.master = { id: '__none__', name: 'Master', real: true };
          HX.djState.bus = 'drums';
          HX.S.ui.view = 'dj'; HX.emit('view', 'dj'); await HX.djSyncEngine(); await settle();
          console.log(JSON.stringify({ f: HX.djState.filter_pos, kl: HX.djState.keep_lows, tr: HX.djState.trance }));
        """, {"TID": str(tid)})
        self.assertAlmostEqual(out["f"], 0.9, places=3)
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
