"""Tests for the Right-Side Generative AI Studio Sidebar (HTML, CSS, JS, and REAPER gate)."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest
from hypnomix.app import daw_track_fx as TF
from hypnomix.app.daw_remix import build_track_fx_transform_plan
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"
INDEX_HTML = DAW / "index.html"
APP_CSS = DAW / "css" / "app.css"
GEN_CSS = DAW / "css" / "gen_sidebar.css"
GEN_JS = DAW / "js" / "gen_sidebar.js"
NODE = shutil.which("node")


def _run_node_harness(scenario_js: str) -> dict:
    """Execute gen_sidebar.js inside a lightweight Node DOM harness and return JSON result."""
    js_path = json.dumps(str(GEN_JS))
    parts_path = json.dumps(str(GEN_JS.with_name("song_parts.js")))
    script = f"""
const fs = require('fs');
const vm = require('vm');

class ClassList {{
  constructor() {{ this._set = new Set(); }}
  add(...cs) {{ cs.forEach(c => c && this._set.add(c)); }}
  remove(...cs) {{ cs.forEach(c => this._set.delete(c)); }}
  toggle(c, force) {{
    if (force === undefined) {{
      if (this._set.has(c)) {{ this._set.delete(c); return false; }}
      this._set.add(c); return true;
    }}
    if (force) this._set.add(c); else this._set.delete(c);
    return !!force;
  }}
  contains(c) {{ return this._set.has(c); }}
  toString() {{ return Array.from(this._set).join(' '); }}
}}

class FakeNode {{
  constructor(tag) {{
    this.nodeType = 1;
    this.tagName = String(tag || 'div').toUpperCase();
    this.id = '';
    this.hidden = false;
    this.disabled = false;
    this.checked = false;
    this.value = '';
    this.attrs = {{}};
    this.classList = new ClassList();
    this.children = [];
    this.listeners = {{}};
    this._text = '';
  }}
  set className(v) {{
    this.classList = new ClassList();
    String(v || '').split(/\\s+/).filter(Boolean).forEach(c => this.classList.add(c));
  }}
  get className() {{ return this.classList.toString(); }}
  set innerHTML(v) {{ this.children = []; this._text = String(v || ''); }}
  get innerHTML() {{ return this._text; }}
  set textContent(v) {{ this._text = String(v || ''); this.children = []; }}
  get textContent() {{
    if (!this.children.length) return this._text;
    return this.children.map(c => c.textContent).join('');
  }}
  setAttribute(k, v) {{
    this.attrs[k] = String(v);
    if (k === 'id') this.id = String(v);
    if (k === 'disabled') this.disabled = true;
    if (k === 'checked') this.checked = true;
    if (k === 'value') this.value = String(v);
    if (k === 'hidden') this.hidden = true;
  }}
  getAttribute(k) {{ return this.attrs[k] ?? null; }}
  addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }}
  dispatchEvent(ev) {{
    (this.listeners[ev.type] || []).forEach(fn => fn(ev));
  }}
  append(...nodes) {{
    nodes.forEach(n => {{
      if (typeof n === 'string') this.children.push({{ nodeType: 3, textContent: n, children: [] }});
      else if (n) this.children.push(n);
    }});
  }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (node) => {{
      for (const ch of (node.children || [])) {{
        if (ch.nodeType === 1) {{
          if (matches(ch, sel)) out.push(ch);
          walk(ch);
        }}
      }}
    }};
    walk(this);
    return out;
  }}
  querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }}
}}

function matches(el, sel) {{
  if (sel.startsWith('#')) return el.id === sel.slice(1);
  if (sel.startsWith('.')) return el.classList.contains(sel.slice(1));
  if (sel.startsWith('[')) {{
    const m = sel.match(/^\\[([^=\\]]+)(?:="([^"]*)")?\\]$/);
    if (!m) return false;
    return m[2] !== undefined ? el.attrs[m[1]] === m[2] : (m[1] in el.attrs);
  }}
  return el.tagName.toLowerCase() === sel.toLowerCase();
}}

const root = new FakeNode('body');
const appEl = new FakeNode('div'); appEl.id = 'app';
const sidebarEl = new FakeNode('aside'); sidebarEl.id = 'genSidebar'; sidebarEl.hidden = true;
const togEl = new FakeNode('button'); togEl.id = 'togGenSidebar'; togEl.hidden = true;
const viewItemEl = new FakeNode('button'); viewItemEl.id = 'btnViewToggleGenSidebar'; viewItemEl.hidden = true;
const viewPopEl = new FakeNode('div'); viewPopEl.id = 'viewPop'; viewPopEl.hidden = false;
const tabCreateEl = new FakeNode('button'); tabCreateEl.id = 'tabCreate'; tabCreateEl.hidden = true;
const tempoEl = new FakeNode('span'); tempoEl.id = 'tempo'; tempoEl.textContent = '120.00';
root.append(appEl, sidebarEl, togEl, viewItemEl, viewPopEl, tabCreateEl, tempoEl);

const docListeners = {{}};
const document = {{
  readyState: 'complete',
  createElement: (tag) => new FakeNode(tag),
  createTextNode: (t) => ({{ nodeType: 3, textContent: String(t), children: [] }}),
  querySelector: (sel) => root.querySelector(sel),
  querySelectorAll: (sel) => root.querySelectorAll(sel),
  addEventListener: (ev, fn) => {{ (docListeners[ev] = docListeners[ev] || []).push(fn); }},
  dispatchEvent: (ev) => {{ (docListeners[ev.type] || []).forEach(fn => fn(ev)); }},
}};

const prefsStore = {{}};
const window = {{
  HX_TOKEN: 'test-token-123',
  HX: {{
    modalOpen: () => false,
    noEngineScreen: () => false,
    S: {{
      session: {{ name: 'Demo Song', tempo: 120, lengthBeats: 64, tracks: [], returns: [] }},
      history: [],
      future: [],
      engine: {{ connected: false }},
    }},
    prefs: {{
      get: (k, d) => (k in prefsStore ? prefsStore[k] : d),
      set: (k, v) => {{ prefsStore[k] = v; }},
    }},
    getSongKey: () => ({{ root: 9, scaleId: 'minor' }}),
    toast: () => {{}},
    emit: () => {{}},
    setView: (v) => {{ window._lastView = v; }},
    openCompose: () => {{ window._lastView = 'create'; }},
    openAiPartModal: () => {{ window._aiPartOpened = true; }},
  }},
}};

const fetchLog = [];
{scenario_js}

const ctx = vm.createContext({{ window, document, fetch, console, setTimeout, clearTimeout }});
vm.runInContext(fs.readFileSync({parts_path}, 'utf8'), ctx);
vm.runInContext(fs.readFileSync({js_path}, 'utf8'), ctx);

(async () => {{
  await runScenario();
}})().catch(err => {{
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
}});
"""
    proc = subprocess.run(
        [NODE, "-e", script],
        capture_output=True,
        text=True,
        timeout=_timeouts.scaled(15),
        encoding="utf-8",
    )
    if proc.returncode != 0:
        raise AssertionError(f"Node harness failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    return json.loads(proc.stdout.strip())


class TestGenSidebarMarkupAndCss(unittest.TestCase):
    def test_index_html_links_sidebar_assets_and_elements(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn('<link rel="stylesheet" href="css/gen_sidebar.css">', html)
        self.assertIn('<aside class="gen-sidebar" id="genSidebar" aria-label="Generative AI Studio" hidden></aside>', html)
        self.assertIn('id="togGenSidebar"', html)
        self.assertIn('id="btnViewToggleGenSidebar"', html)
        self.assertIn("⌥⌘G", html)

        gen_js_pos = html.find('<script src="js/gen_sidebar.js"></script>')
        app_js_pos = html.find('<script src="js/app.js"></script>')
        self.assertGreater(gen_js_pos, 0, "index.html must load js/gen_sidebar.js")
        self.assertGreater(app_js_pos, gen_js_pos, "js/gen_sidebar.js must load before js/app.js")

    def test_app_css_has_gen_sidebar_grid_column_support(self):
        css = APP_CSS.read_text(encoding="utf-8")
        self.assertIn("--gen-sidebar-w: 0px;", css)
        self.assertIn(".app.gen-open {", css)
        self.assertIn("--gen-sidebar-w: 320px;", css)
        self.assertIn(".gen-sidebar { grid-area: gen;", css)

    def test_gen_sidebar_css_respects_10_5px_floor_and_theme_vars(self):
        css = GEN_CSS.read_text(encoding="utf-8")
        tiny = re.compile(r"font(?:-size)?:[^;{}]*?(?<![\d.])(?:[0-9](?:\.\d+)?|10(?:\.[0-4]\d*)?)px")
        match = tiny.search(css)
        self.assertIsNone(match, f"gen_sidebar.css violates 10.5px floor: {match and match.group(0)!r}")
        for var in ("--bg0", "--bg1", "--bg2", "--bg3", "--line", "--tx0", "--tx1", "--tx2", "--acc"):
            self.assertIn(f"var({var})", css, f"gen_sidebar.css should use theme variable {var}")

    @unittest.skipUnless(NODE, "node is required to syntax-check gen_sidebar.js")
    def test_gen_sidebar_js_node_syntax_check(self):
        proc = subprocess.run([NODE, "--check", str(GEN_JS)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(10))
        self.assertEqual(proc.returncode, 0, proc.stderr)


@unittest.skipUnless(NODE, "node is required for DOM runtime tests")
class TestGenSidebarRuntime(unittest.TestCase):
    def test_reaper_gate_keeps_sidebar_and_toggles_completely_hidden(self):
        scenario = """
async function fetch(url, opts) {
  fetchLog.push({ url, headers: (opts && opts.headers) || {} });
  return {
    ok: true,
    status: 200,
    json: async () => ({
      ok: true,
      allowed: false,
      active_daw: 'reaper',
      disabled_for_daw: 'reaper',
    }),
  };
}
async function runScenario() {
  await window.HX.genSidebar.init();
  const openRes = window.HX.genSidebar.open();
  const toggleRes = window.HX.genSidebar.toggle();
  document.dispatchEvent({ type: 'keydown', altKey: true, metaKey: true, code: 'KeyG', key: 'g', preventDefault: () => {} });
  console.log(JSON.stringify({
    fetchLog,
    openRes,
    toggleRes,
    sidebarHidden: sidebarEl.hidden,
    togHidden: togEl.hidden,
    viewItemHidden: viewItemEl.hidden,
    appHasGenOpen: appEl.classList.contains('gen-open'),
    allowed: window.HX.genSidebar.getState().allowed,
  }));
}
"""
        res = _run_node_harness(scenario)
        self.assertFalse(res["allowed"])
        self.assertFalse(res["openRes"])
        self.assertFalse(res["toggleRes"])
        self.assertTrue(res["sidebarHidden"])
        self.assertTrue(res["togHidden"])
        self.assertTrue(res["viewItemHidden"])
        self.assertFalse(res["appHasGenOpen"])
        self.assertEqual(res["fetchLog"][0]["url"], "/api/daw/remix/status")
        self.assertEqual(res["fetchLog"][0]["headers"].get("X-Hypnomix"), "test-token-123")

    def test_studio_allowed_renders_controls_and_runs_full_remix_workflow(self):
        scenario = """
async function fetch(url, opts) {
  const method = (opts && opts.method) || 'GET';
  const body = opts && opts.body ? JSON.parse(opts.body) : null;
  fetchLog.push({ url, method, body });
  if (url === '/api/daw/remix/status') {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        allowed: true,
        active_daw: 'ardour',
        disabled_for_daw: null,
        default_genre: 'dubstep',
        default_substyle: 'melodic_chill',
        genres: {
          dubstep: { label: 'Dubstep / EDM', enabled: true, coming_soon: false },
          house: { label: 'House', enabled: false, coming_soon: true },
          dnb: { label: 'Drum & Bass', enabled: false, coming_soon: true },
        },
        palette: {
          synths: { 'Surge XT': true, 'Equator2': true, 'ValhallaSupermassive': true, 'Vital': false },
          models: { 'ACE-Step 1.5': false, 'TangoFlux': false },
        },
      }),
    };
  }
  if (url === '/api/daw/remix/analyze') {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        blueprint: {
          bpm: 120,
          target_bpm: 140,
          root: 'A',
          scale: 'Minor',
          bars: 16,
          sections: [
            { name: 'Intro', start_bar: 1, end_bar: 4 },
            { name: 'Buildup', start_bar: 5, end_bar: 8 },
            { name: 'Drop', start_bar: 9, end_bar: 16 },
          ],
          chords: ['Am', 'F', 'C', 'G'],
        },
      }),
    };
  }
  if (url === '/api/daw/remix/build') {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        target_bpm: 140,
        bars: 16,
        tracks: [
          { name: 'Dubstep Drums', role: 'drums', notes: [{ pitch: 36, start: 0, dur: 0.5, vel: 118 }, { pitch: 38, start: 2, dur: 0.5, vel: 120 }], devices: ['Drum Rack'] },
          { name: 'Mono Sub-Bass', role: 'sub', notes: [{ pitch: 33, start: 0, dur: 4, vel: 110 }], devices: ['Surge XT'] },
          { name: 'Melodic Wobble Bass', role: 'wobble', notes: [{ pitch: 45, start: 0, dur: 2, vel: 105 }], devices: ['Equator2', 'FILT-R'] },
        ],
        automation: {
          filter_cutoff_hz: [{ beat: 0, value: 320 }, { beat: 32, value: 8000 }],
          sidechain_duck_db: [{ beat: 0, value: -10 }],
        },
      }),
    };
  }
  if (url === '/api/daw/remix/export_als') {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        path: '/tmp/Demo_Dubstep_Remix.als',
        tracks_written: 3,
        automation_points: 2,
        daw_target: 'live',
      }),
    };
  }
  return { ok: false, status: 404, json: async () => ({ error: 'not found' }) };
}

async function runScenario() {
  await window.HX.genSidebar.init();
  const togVisibleAfterInit = !togEl.hidden;
  const viewItemVisibleAfterInit = !viewItemEl.hidden;

  // Toggle open via Alt+Meta+G shortcut
  document.dispatchEvent({ type: 'keydown', altKey: true, metaKey: true, code: 'KeyG', key: 'g', preventDefault: () => {} });
  const openAfterShortcut = !sidebarEl.hidden && appEl.classList.contains('gen-open');

  // Inspect Transform tab controls
  const genreOptions = sidebarEl.querySelectorAll('option').map(o => ({ value: o.value, disabled: o.disabled, text: o.textContent }));
  const stemBtns = sidebarEl.querySelectorAll('.gs-stem-btn').map(b => b.getAttribute('data-stem'));
  const st = window.HX.genSidebar.getState();

  // Analyze -> Build -> Apply to Studio -> Export .als
  await window.HX.genSidebar.analyzeSong();
  await window.HX.genSidebar.buildRemix();
  const appliedCount = window.HX.genSidebar.applyToStudio();
  await window.HX.genSidebar.exportAls();
  const exportBanner = sidebarEl.querySelector('#gsExportBanner');

  // Switch to Compose tab and test bridges
  window.HX.genSidebar.setTab('compose');
  const openCreateBtn = sidebarEl.querySelector('#gsBtnOpenCreate');
  const addPartBtn = sidebarEl.querySelector('#gsBtnAddAiPart');
  openCreateBtn.dispatchEvent({ type: 'click' });
  addPartBtn.dispatchEvent({ type: 'click' });

  // Switch to Engines tab and inspect palette
  window.HX.genSidebar.setTab('engines');
  const engineRows = sidebarEl.querySelectorAll('.gs-engine-row').map(r => r.textContent);

  console.log(JSON.stringify({
    togVisibleAfterInit,
    viewItemVisibleAfterInit,
    openAfterShortcut,
    defaultGenre: st.prefs.genre,
    defaultSubstyle: st.prefs.substyle,
    defaultPreserve: st.prefs.preserve_amount,
    defaultBpm: st.prefs.target_bpm,
    defaultConformTempo: st.prefs.conform_tempo,
    defaultDrumGrooveMode: st.prefs.drum_groove_mode,
    defaultWobble: st.prefs.wobble_rate,
    genreOptions,
    stemBtns,
    appliedCount,
    sessionTracksCount: window.HX.S.session.tracks.length,
    sessionTempo: window.HX.S.session.tempo,
    historyCount: window.HX.S.history.length,
    exportBannerText: exportBanner ? exportBanner.textContent : '',
    lastView: window._lastView,
    aiPartOpened: !!window._aiPartOpened,
    engineRows,
    endpointsCalled: fetchLog.map(f => f.method + ' ' + f.url),
  }));
}
"""
        res = _run_node_harness(scenario)
        self.assertTrue(res["togVisibleAfterInit"])
        self.assertTrue(res["viewItemVisibleAfterInit"])
        self.assertTrue(res["openAfterShortcut"])
        self.assertEqual(res["defaultGenre"], "dubstep")
        self.assertEqual(res["defaultSubstyle"], "melodic_chill")
        self.assertEqual(res["defaultPreserve"], 80)
        self.assertEqual(res["defaultBpm"], 140)
        self.assertFalse(res["defaultConformTempo"])
        self.assertEqual(res["defaultDrumGrooveMode"], "match_user_drums")      # the app's starting taste (store/human_first)
        self.assertEqual(res["defaultWobble"], "Dynamic")
        self.assertEqual(res["stemBtns"], ["vocals", "other", "bass", "drums"])

        # Verify genre dropdown reflects enabled/disabled flags from /api/daw/remix/status
        dub = next(o for o in res["genreOptions"] if o["value"] == "dubstep")
        house = next(o for o in res["genreOptions"] if o["value"] == "house")
        self.assertFalse(dub["disabled"])
        self.assertTrue(house["disabled"])
        self.assertIn("Coming soon", house["text"])

        # Verify Apply to Studio + Export .als (conform_tempo defaults to false -> keeps song's real 120 BPM)
        self.assertEqual(res["appliedCount"], 3)
        self.assertEqual(res["sessionTracksCount"], 3)
        self.assertEqual(res["sessionTempo"], 120)
        self.assertEqual(res["historyCount"], 1)
        self.assertIn("/tmp/Demo_Dubstep_Remix.als", res["exportBannerText"])

        # Verify Compose bridges and Engines tab
        self.assertEqual(res["lastView"], "create")
        self.assertTrue(res["aiPartOpened"])
        self.assertTrue(any("Surge XT" in r and "Installed" in r for r in res["engineRows"]))
        self.assertFalse(any("ACE-Step" in r for r in res["engineRows"]))      # no music model plays in this panel
        self.assertEqual(
            res["endpointsCalled"],
            [
                "GET /api/daw/remix/status",
                "POST /api/daw/remix/analyze",
                "POST /api/daw/remix/build",
                "POST /api/daw/remix/export_als",
            ],
        )

    def test_live_engine_apply_to_studio_and_smart_plugin_advisor_ui(self):
        scenario = """
const mcpCalls = [];
const warnLogs = [];
const chains = {}, setTo = [];
const FX = __FX__;
let loadFromEngineCalled = 0;

window.HX.log = (level, msg) => {
  if (level === 'warn') warnLogs.push(msg);
};
window.HX.loadFromEngine = async () => { loadFromEngineCalled += 1; };
window.HX.mcp = {
  connected: true,
  tools: [
    'plugin_list_available',
    'track_add_midi',
    'tracks_list',
    'sf2_load',
    'midi_note_import_json_to_new_region_bbt',
    'plugin_add_by_plugin_id',
    'plugin_add_by_unique_id',
    'automation_list',
    'automation_write',
  ],
  call: async (tool, args) => {
    mcpCalls.push({ tool, args });
    if (tool === 'plugin_list_available') {
      return {
        plugins: [
          { name: 'Equator2', pluginId: 'vst3:equator2' },
          { name: 'Surge XT', pluginId: 'vst3:surgext' },
          { name: 'BassRift', pluginId: 'vst3:bassrift' },
          { name: 'FILT-R', pluginId: 'vst3:filtr' },
          { name: 'ValhallaSupermassive', uniqueId: 'au:supermassive', type: 'au' },
          { name: 'GATE-12', pluginId: 'vst3:gate12' },
          { name: 'Wolf Shaper', pluginId: 'lv2:wolf-shaper' },
        ].concat(FX.devices.map((d) => ({ name: d.name, pluginId: d.pluginId, isInstrument: false }))),
      };
    }
    /* the app's effects as the engine describes them; the chorus of this one takes no settings */
    if (tool === 'plugin_add_by_plugin_id') {
      const on = (chains[args.id] = chains[args.id] || []);
      on.push(args.pluginId);
      return { id: args.id, pluginIndex: on.length };
    }
    if (tool === 'plugin_get_description') {
      const uri = chains[args.id][args.pluginIndex - 1];
      return { parameters: Object.keys(FX.controls[uri]).map((name, index) => ({ index, name })) };
    }
    if (tool === 'plugin_set_parameter_by_index_value') {
      const uri = chains[args.id][args.pluginIndex - 1];
      if (/chorus/.test(uri)) throw new Error('refused');
      setTo.push([args.id, uri.split(':').pop(), Object.keys(FX.controls[uri])[args.parameterIndex], args.value]);
    }
    if (tool === 'plugin_remove') chains[args.id] = chains[args.id].filter((_, k) => k !== args.pluginIndex - 1);
    if (tool === 'track_add_midi') {
      if (args.name === 'Dubstep Drums') {
        return { created: { route: { id: 'tr-drums-1' }, instrument: { processor_id: 'proc-sf2-1' } } };
      }
      if (args.name === 'Mono Sub-Bass') {
        // Test tracks_list fallback when track_add_midi omits track id
        return {};
      }
      if (args.name === 'Melodic Wobble Bass') {
        return { route_id: 'tr-wobble-3' };
      }
      return { track_id: 'tr-pad-4' };
    }
    if (tool === 'tracks_list') {
      return {
        tracks: [
          { id: 'tr-drums-1', name: 'Dubstep Drums' },
          { id: 'tr-sub-2', name: 'Mono Sub-Bass' },
        ],
      };
    }
    if (tool === 'automation_list') {
      return {
        controls: [
          { id: 'ctrl-filter-mix', name: 'Hypnomix Filter: Mix' },
          { id: 'ctrl-cutoff', name: 'Hypnomix Filter: Frequency' },
          { id: 'ctrl-boom', name: 'HypnoMix Drum Buss: Boom Freq' },
          { id: 'ctrl-mix', name: 'Hypnomix Reverb: Dry/Wet' },
        ],
      };
    }
    if (tool === 'automation_write') {
      if (args.track_id === 'tr-pad-4' && args.control === 'ctrl-mix') {
        throw new Error('simulated mix automation failure');
      }
      return { ok: true };
    }
    return { ok: true };
  },
};

const paletteReport = {
  recommendation: {
    genre: 'dubstep',
    daw_target: 'ardour',
    summary: 'Equator2 + BassRift lead your Dubstep chain; 2 free/OSS tools can round it out.',
    selected_chain: {
      chords_pad: { plugin: 'Equator2', tier: 'licensed', installed: true, beats_free: true, why: 'MPE lush pads outperform free wavetables' },
      mid_bass: { plugin: 'Surge XT', tier: 'free', installed: true, beats_free: false, why: 'Dual-filter modulated wobble & Reese synth' },
      color_fx: { plugin: 'BassRift', tier: 'licensed', installed: true, beats_free: true, why: 'Clean 110 Hz mono-sub / wide-mid crossover' },
      filter_fx: { plugin: 'FILT-R', tier: 'free', installed: true, beats_free: false, why: 'Tempo-synced filter modulation' },
      space_fx: { plugin: 'ValhallaSupermassive', tier: 'free', installed: true, beats_free: false, why: 'Massive washout delays & reverbs' },
      sidechain_fx: { plugin: 'GATE-12', tier: 'free', installed: true, beats_free: false, why: 'Tight rhythmic sidechain pump' },
      drums: { plugin: 'Built-in SoundFont Kit', tier: 'stock', installed: true, beats_free: false, why: 'Ready-to-play half-time drum kit' },
    },
    licensed_upgrades: [
      { role: 'chords_pad', plugin: 'Equator2', replaces: 'Surge XT', why: 'MPE lush pads outperform free wavetables' },
      { role: 'color_fx', plugin: 'BassRift', replaces: 'Stock EQ', why: 'Clean 110 Hz mono-sub / wide-mid crossover' },
    ],
    missing_free_recommendations: [
      { id: 'vital', name: 'Vital', role: 'mid_bass', license: 'Free / GPLv3', url: 'https://vital.audio', why: 'Spectral wavetable synth ideal for modern dubstep growls' },
      { id: 'ott', name: 'OTT', role: 'color_fx', license: 'Freeware', url: 'https://xferrecords.com/freeware', why: 'Classic multiband upwards/downwards EDM compression' },
    ],
  },
};

async function fetch(url, opts) {
  const method = (opts && opts.method) || 'GET';
  const body = opts && opts.body ? JSON.parse(opts.body) : null;
  fetchLog.push({ url, method, body });
  if (url === '/api/daw/remix/status') {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        allowed: true,
        active_daw: 'ardour',
        disabled_for_daw: null,
        palette_report: paletteReport,
        palette: { synths: { 'Equator2': true, 'Surge XT': true }, models: { 'ACE-Step 1.5': false } },
      }),
    };
  }
  if (url === '/api/daw/remix/transform_existing_fx') {
    const plan = Object.assign({}, FX.plan, { tracks_transformed: FX.plan.tracks_transformed.filter((x) => body.tracks.some((y) => y.id === x.track_id)) });
    return { ok: true, status: 200, json: async () => plan, text: async () => JSON.stringify(plan) };
  }
  if (url === '/api/daw/sounds/kit') {
    if (!body || !/^gen:(kit:[a-z]+|drums:[a-z-]+)$/.test(body.id || '')) {
      return { ok: false, status: 400, json: async () => ({ error: 'unknown kit' }) };
    }
    return {
      ok: true,
      status: 200,
      json: async () => ({
        path: '/tmp/dub-1.sf2',
        name: 'Dub Kit',
        kit: 'dub',
        instrument: { uri: 'urn:hypnomix:sf2', name: 'SoundFont' },
      }),
    };
  }
  if (url === '/api/daw/remix/build') {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        target_bpm: 140,
        blueprint: { bars: 8 },
        palette_report: paletteReport,
        tracks: [
          { name: 'Dubstep Drums', role: 'drums', drum_kit: 'dub', notes: [{ pitch: 38, start: 6, dur: 0.5, vel: 120 }, { pitch: 36, start: 0, dur: 0.5, vel: 118 }] },
          { name: 'Mono Sub-Bass', role: 'sub', notes: [{ pitch: 33, start: 0, dur: 4, vel: 110 }] },
          { name: 'Melodic Wobble Bass', role: 'wobble', notes: [{ pitch: 45, start: 32, dur: 2, vel: 105 }, { pitch: 45, start: 4, dur: 1, vel: 100 }] },
          { name: 'Atmospheric Pad', role: 'pad', notes: [{ pitch: 57, start: 0, dur: 4, vel: 90 }] },
        ],
        automation: {
          filter_cutoff_hz: [{ beat: 0, value: 300 }, { beat: 16, value: 4200 }],
          reverb_wash_send: [{ beat: 0, value: 0.1 }, { beat: 16, value: 0.72 }],
          sidechain_duck_db: [{ beat: 0, value: -10 }, { beat: 2, value: 0 }],
        },
      }),
    };
  }
  return { ok: false, status: 404, json: async () => ({ error: 'not found' }) };
}

async function runScenario() {
  await window.HX.genSidebar.init();
  window.HX.genSidebar.open();
  await window.HX.genSidebar.buildRemix();

  // Check compact advisor tip in Transform tab
  const tipEl = sidebarEl.querySelector('#gsAdvisorTip');
  const tipText = tipEl ? tipEl.textContent : '';

  // Run live-engine applyToStudio (async promise when HX.mcp.connected)
  const createdCount = await window.HX.genSidebar.applyToStudio();
  const noticeText = window.HX.genSidebar.getState().notice;

  // Click Engines tip button to switch to Engines tab and inspect Advisor UI
  const tipBtn = sidebarEl.querySelector('#gsBtnViewEnginesTip');
  if (tipBtn) tipBtn.dispatchEvent({ type: 'click' });
  const bestToolsCard = sidebarEl.querySelector('#gsBestToolsCard');
  const freeCard = sidebarEl.querySelector('#gsFreeDownloadsCard');
  const badges = sidebarEl.querySelectorAll('.gs-badge').map(b => b.textContent);
  const dlLinks = sidebarEl.querySelectorAll('.gs-dl-link').map(a => ({
    href: a.getAttribute('href'),
    target: a.getAttribute('target'),
    rel: a.getAttribute('rel'),
    text: a.textContent,
  }));

  console.log(JSON.stringify({
    createdCount,
    loadFromEngineCalled,
    noticeText,
    warnLogs, chains, setTo,
    kitRequests: fetchLog.filter(f => f.url === '/api/daw/sounds/kit').map(f => f.body),
    mcpCalls,
    tipText,
    bestToolsText: bestToolsCard ? bestToolsCard.textContent : '',
    freeCardText: freeCard ? freeCard.textContent : '',
    badges,
    dlLinks,
  }));
}
"""
        devices = [{"name": name, "pluginId": pid} for name, pid in TF.DEVICES.values()]
        fx = {"devices": devices, "controls": json.loads((ROOT / "tests" / "fixtures" / "device_controls_0.6.2.json").read_text(encoding="utf-8")),
              "plan": build_track_fx_transform_plan({"genre": "dubstep", "available_plugins": devices, "tracks": [
                  {"id": "wobble", "name": "Bass"}, {"id": "pad", "name": "Pad"}, {"id": "riser", "name": "Pad"}, {"id": "drums", "name": "Drums"}]})}
        res = _run_node_harness(scenario.replace("__FX__", json.dumps(fx)))
        self.assertEqual(res["createdCount"], 4)
        self.assertEqual(res["loadFromEngineCalled"], 1)

        # 1. The kit the plan chose is asked for (never 'clean') and sf2_load called
        self.assertEqual(res["kitRequests"], [{"id": "gen:drums:dub"}])
        sf2_calls = [c for c in res["mcpCalls"] if c["tool"] == "sf2_load"]
        self.assertEqual(len(sf2_calls), 1)
        self.assertEqual(sf2_calls[0]["args"]["track_id"], "tr-drums-1")
        self.assertEqual(sf2_calls[0]["args"]["processor_id"], "proc-sf2-1")
        self.assertEqual(sf2_calls[0]["args"]["path"], "/tmp/dub-1.sf2")

        # 2. Smart palette instruments used + tracks_list fallback resolved Mono Sub-Bass
        add_calls = [c for c in res["mcpCalls"] if c["tool"] == "track_add_midi"]
        self.assertEqual(len(add_calls), 4)
        pad_add = next(c for c in add_calls if c["args"]["name"] == "Atmospheric Pad")
        self.assertEqual(pad_add["args"]["instrument"], "vst3:equator2")
        sub_add = next(c for c in add_calls if c["args"]["name"] == "Mono Sub-Bass")
        self.assertEqual(sub_add["args"]["instrument"], "vst3:surgext")
        self.assertTrue(any(c["tool"] == "tracks_list" for c in res["mcpCalls"]))

        # 3. Exact midi_note_import_json_to_new_region_bbt payload
        import_calls = [c for c in res["mcpCalls"] if c["tool"] == "midi_note_import_json_to_new_region_bbt"]
        self.assertEqual(len(import_calls), 4)
        drum_imp = next(c for c in import_calls if c["args"]["trackId"] == "tr-drums-1")
        self.assertEqual(drum_imp["args"]["midi"]["ticks_per_quarter"], 960)
        self.assertEqual(drum_imp["args"]["midi"]["time_signature"], "4/4")
        self.assertEqual(drum_imp["args"]["midi"]["channel_base"], "one")
        self.assertEqual(drum_imp["args"]["midi"]["channel"], 10)
        self.assertTrue(drum_imp["args"]["midi"]["is_drum_mode"])
        # Sorted by (bar, b) and every event has channel
        drum_evs = drum_imp["args"]["midi"]["midi_events"]
        self.assertEqual([e["bar"] for e in drum_evs], [1, 2])
        self.assertTrue(all(e["channel"] == 10 for e in drum_evs))

        # Wobble note at start=32 is bar 9 -> endBar must be >= 10 (maxEventBar + 1)
        wob_imp = next(c for c in import_calls if c["args"]["trackId"] == "tr-wobble-3")
        self.assertEqual(wob_imp["args"]["endBar"], 10)
        wob_evs = wob_imp["args"]["midi"]["midi_events"]
        self.assertEqual([e["bar"] for e in wob_evs], [2, 9])
        self.assertTrue(all(e["channel"] == 1 for e in wob_evs))

        # 4. Each part gets the app's own effects, each with settings; one that takes none is taken out again. Nothing goes in at its
        #    start settings: a shaper that does nothing, a filter that stays half closed.
        self.assertEqual(res["chains"]["tr-wobble-3"], ["lv2:urn:hypnomix:filter", "lv2:urn:hypnomix:saturator", "lv2:urn:hypnomix:utility"])
        self.assertEqual(res["chains"]["tr-pad-4"], ["lv2:urn:hypnomix:filter", "lv2:urn:hypnomix:reverb", "lv2:urn:hypnomix:utility"])
        self.assertIn(["tr-wobble-3", "saturator", "Drive", 9], res["setTo"])
        self.assertIn(["tr-pad-4", "reverb", "Decay Time", 3.8], res["setTo"])
        for track, chain in res["chains"].items():
            for uri in chain:
                self.assertTrue(any(s[0] == track and s[1] == uri.rsplit(":", 1)[1] for s in res["setTo"]), f"{uri} on {track} is at its start settings")
        self.assertIn("Hypnomix Chorus could not be put on Atmospheric Pad", res["noticeText"])

        # 5. Automation written AND error surfaced as warning in state.notice + HX.log
        auto_calls = [c for c in res["mcpCalls"] if c["tool"] == "automation_write"]
        self.assertEqual({c["args"]["control"] for c in auto_calls}, {"ctrl-cutoff", "ctrl-mix"})
        self.assertIn("simulated mix automation failure", res["noticeText"])
        self.assertTrue(any("simulated mix automation failure" in w for w in res["warnLogs"]))

        # 6. Smart Plugin Advisor UI: Transform tip, Best Installed Tools, Licensed/Free/Stock badges, Free/OSS downloads
        self.assertIn("Equator2", res["tipText"])
        self.assertIn("Best Installed Tools for Dubstep / EDM", res["bestToolsText"])
        self.assertIn("Equator2", res["bestToolsText"])
        self.assertIn("MPE lush pads outperform free wavetables", res["bestToolsText"])
        self.assertIn("Licensed VST", res["badges"])
        self.assertIn("Free / OSS", res["badges"])
        self.assertIn("Stock", res["badges"])
        self.assertIn("Recommended Free / Open-Source Downloads", res["freeCardText"])
        self.assertIn("Vital", res["freeCardText"])
        self.assertIn("OTT", res["freeCardText"])
        self.assertEqual(len(res["dlLinks"]), 2)
        self.assertEqual(res["dlLinks"][0]["href"], "https://vital.audio")
        self.assertEqual(res["dlLinks"][0]["target"], "_blank")
        self.assertEqual(res["dlLinks"][0]["rel"], "noopener")

    def test_webaudio_audition_layers_3_detuned_sawtooth_oscillators_for_pad(self):
        scenario = """
const createdOscs = [];
const createdFilters = [];

class FakeParam {
  constructor() { this.value = 0; this.calls = []; }
  setValueAtTime(v, t) { this.value = v; this.calls.push(['set', v, t]); }
  linearRampToValueAtTime(v, t) { this.calls.push(['lin', v, t]); }
  exponentialRampToValueAtTime(v, t) { this.calls.push(['exp', v, t]); }
}
class FakeAudioCtx {
  constructor() {
    this.currentTime = 0;
    this.sampleRate = 44100;
    this.state = 'running';
    this.destination = {};
  }
  createGain() { return { gain: new FakeParam(), connect() {}, disconnect() {} }; }
  createBiquadFilter() {
    const f = { type: 'lowpass', frequency: new FakeParam(), Q: new FakeParam(), connect() {}, disconnect() {} };
    createdFilters.push(f);
    return f;
  }
  createOscillator() {
    const o = { type: 'sine', frequency: new FakeParam(), detune: new FakeParam(), connect() {}, start() {}, stop() {}, disconnect() {} };
    createdOscs.push(o);
    return o;
  }
  createBuffer(ch, len) { return { getChannelData: () => new Float32Array(len) }; }
  createBufferSource() { return { buffer: null, connect() {}, start() {}, stop() {}, disconnect() {} }; }
}
window.AudioContext = FakeAudioCtx;

async function fetch(url) {
  if (url === '/api/daw/remix/status') {
    return { ok: true, status: 200, json: async () => ({ ok: true, allowed: true, active_daw: 'ardour' }) };
  }
  if (url === '/api/daw/remix/build') {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        target_bpm: 140,
        sections: [{ role: 'drop', start_bar: 4, end_bar: 8 }],
        tracks: [
          { name: 'Atmospheric Pad', role: 'pad', notes: [{ pitch: 60, start: 16, dur: 4, vel: 96 }] },
        ],
      }),
    };
  }
  return { ok: false, status: 404, json: async () => ({ error: 'not found' }) };
}

async function runScenario() {
  await window.HX.genSidebar.init();
  await window.HX.genSidebar.buildRemix();
  window.HX.genSidebar.audition();
  window.HX.genSidebar.stopAudition(false);
  console.log(JSON.stringify({
    oscs: createdOscs.map(o => ({ type: o.type, detune: o.detune.calls })),
    padFilterSweeps: createdFilters.filter(f => f.type === 'lowpass').map(f => f.frequency.calls),
  }));
}
"""
        res = _run_node_harness(scenario)
        self.assertEqual(len(res["oscs"]), 3)
        self.assertTrue(all(o["type"] == "sawtooth" for o in res["oscs"]))
        detune_vals = sorted(o["detune"][0][1] for o in res["oscs"])
        self.assertEqual(detune_vals, [-8, 0, 8])
        self.assertEqual(len(res["padFilterSweeps"]), 1)
        self.assertGreaterEqual(len(res["padFilterSweeps"][0]), 3)

    def test_session_audio_discovery_forwards_paths_real_bpm_and_renders_scanned_blueprint(self):
        scenario = """
const mcpCalls = [];
window.HX.S.session = {
  name: 'Demo',
  tempo: 106,
  lengthBeats: 64,
  tracks: [
    { id: 'tr-gtr', name: 'Guitar R', type: 'audio', clips: [{ id: 'reg-gtr-1', name: 'Gtr', start: 4, source: '/audio/guitar_r.wav' }] },
    { id: 'tr-pno', name: 'Piano', type: 'audio', clips: [{ id: 'reg-piano-1', name: 'Pno', start: 0 }] },
    { id: 'tr-drm', name: 'Kick & Snare', type: 'audio', clips: [{ id: 'reg-drm-1', name: 'Kit', start: 0, filePath: '/audio/drums.wav' }] },
    { id: 'tr-vox', name: 'Lead Vocal', type: 'audio', clips: [{ id: 'reg-vox-1', name: 'Vox', start: 8, sourcePath: '/audio/vox.wav' }] },
    { id: 'tr-gen', name: 'Dubstep Drums', type: 'audio', clips: [{ id: 'reg-gen-1', name: 'Gen', start: 0, source: '/audio/gen.wav' }] },
    { id: 'tr-mid', name: 'MIDI Synth', type: 'midi', clips: [{ id: 'reg-mid-1', name: 'Mid', start: 0, source: '/audio/mid.wav' }] },
  ],
  returns: [],
};
window.HX.mcp = {
  connected: true,
  tools: ['region_get_info'],
  call: async (tool, args) => {
    mcpCalls.push({ tool, args });
    if (tool === 'region_get_info' && args.regionId === 'reg-piano-1') {
      return { sourcePath: '/audio/piano.wav' };
    }
    return {};
  },
};

async function fetch(url, opts) {
  const method = (opts && opts.method) || 'GET';
  const body = opts && opts.body ? JSON.parse(opts.body) : null;
  fetchLog.push({ url, method, body });
  if (url === '/api/daw/remix/status') {
    return { ok: true, status: 200, json: async () => ({ ok: true, allowed: true, active_daw: 'ardour' }) };
  }
  if (url === '/api/daw/remix/analyze') {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        blueprint: {
          bpm: 106,
          target_bpm: 106,
          root: 'F#',
          scale: 'Minor',
          bars: 16,
          detected_from_audio: true,
          bar_chords: [
            { bar: 0, root_pc: 6, quality: 'min', label: 'F#m', tones: [6, 9, 1] },
            { bar: 1, root_pc: 6, quality: 'min', label: 'F#m', tones: [6, 9, 1] },
            { bar: 2, root_pc: 2, quality: 'maj', label: 'D', tones: [2, 6, 9] },
            { bar: 3, root_pc: 9, quality: 'maj', label: 'A', tones: [9, 1, 4] },
            { bar: 4, root_pc: 4, quality: 'maj', label: 'E', tones: [4, 8, 11] },
          ],
          drum_groove: {
            has_user_drums: true,
            total_kicks: 64,
            total_snares: 32,
            avg_offbeat_shift: 0.02,
          },
          sections: [
            { name: 'Intro', start_bar: 1, end_bar: 4 },
            { name: 'Drop', start_bar: 5, end_bar: 16 },
          ],
        },
      }),
    };
  }
  if (url === '/api/daw/remix/build') {
    return {
      ok: true,
      status: 200,
      json: async () => ({ ok: true, target_bpm: 106, bars: 16, tracks: [] }),
    };
  }
  return { ok: false, status: 404, json: async () => ({ error: 'not found' }) };
}

async function runScenario() {
  await window.HX.genSidebar.init();
  window.HX.genSidebar.open();
  await window.HX.genSidebar.analyzeSong();
  await window.HX.genSidebar.buildRemix();

  const scannedBadge = sidebarEl.querySelector('#gsAudioScannedBadge');
  const keyBpm = sidebarEl.querySelector('#gsBlueprintKeyBpm');
  const chordPreview = sidebarEl.querySelector('#gsChordPreview');
  const drumSummary = sidebarEl.querySelector('#gsDrumGrooveSummary');
  const analyzeReq = fetchLog.find(f => f.url === '/api/daw/remix/analyze');
  const buildReq = fetchLog.find(f => f.url === '/api/daw/remix/build');

  console.log(JSON.stringify({
    mcpCalls,
    analyzeBody: analyzeReq ? analyzeReq.body : null,
    buildBody: buildReq ? buildReq.body : null,
    scannedBadgeText: scannedBadge ? scannedBadge.textContent : '',
    keyBpmText: keyBpm ? keyBpm.textContent : '',
    chordPreviewText: chordPreview ? chordPreview.textContent : '',
    drumSummaryText: drumSummary ? drumSummary.textContent : '',
  }));
}
"""
        res = _run_node_harness(scenario)

        # 1. region_get_info queried for clip missing path
        # every clip that is heard is asked about once: the engine knows its files and its trim
        self.assertEqual([c["tool"] for c in res["mcpCalls"]], ["region_get_info"] * 4)
        self.assertEqual(sorted(c["args"]["regionId"] for c in res["mcpCalls"]), ["reg-drm-1", "reg-gtr-1", "reg-piano-1", "reg-vox-1"])
        self.assertEqual([c["path"] for c in res["analyzeBody"]["host_mix"]],
                         ["/audio/guitar_r.wav", "/audio/piano.wav", "/audio/drums.wav", "/audio/vox.wav"])

        # 2. analyze receives real session BPM (106), conform_tempo: false, classified paths, excluding generated & midi tracks
        ab = res["analyzeBody"]
        self.assertEqual(ab["bpm"], 106)
        self.assertFalse(ab["conform_tempo"])
        self.assertEqual([p["path"] for p in ab["harmonic_paths"]], ["/audio/guitar_r.wav", "/audio/piano.wav"])
        self.assertAlmostEqual(ab["harmonic_paths"][0]["start_sec"], round(4 * 60 / 106, 3), places=2)
        self.assertEqual([p["path"] for p in ab["drum_paths"]], ["/audio/drums.wav"])
        self.assertEqual([p["path"] for p in ab["vocal_paths"]], ["/audio/vox.wav"])

        # 3. Blueprint UI renders Audio-Scanned badge, Key+BPM, compact bar-by-bar chord preview, and drum groove summary
        self.assertEqual(res["scannedBadgeText"], "Audio-Scanned")
        self.assertIn("F# Minor · 106 BPM", res["keyBpmText"])
        self.assertEqual(res["chordPreviewText"], "F#m → D → A → E")
        self.assertEqual(res["drumSummaryText"], "User drums: 64 kicks, 32 snares detected")

        # 4. build receives forwarded bar_chords, drum_groove, drum_groove_mode, bpm, root, scale, bars
        bb = res["buildBody"]
        self.assertEqual(bb["bpm"], 106)
        self.assertEqual(bb["root"], "F#")
        self.assertEqual(bb["scale"], "Minor")
        self.assertEqual(bb["bars"], 16)
        self.assertFalse(bb["conform_tempo"])
        self.assertEqual(bb["drum_groove_mode"], "match_user_drums")
        self.assertEqual(bb["keep_stems"], {"vocals": True, "other": True, "bass": True, "drums": True})
        self.assertEqual(len(bb["bar_chords"]), 5)
        self.assertTrue(bb["drum_groove"]["has_user_drums"])

    def test_it_opens_with_the_starting_taste_and_honours_a_line_that_is_off(self):
        """hypnomix/store/human_first.py is the one table: the first preset says the same, and a line switched off under
        Memory & Tastes (its settings come with /api/daw/remix/status) is off here as well."""
        from hypnomix.store import human_first as HF

        def opens_with(settings):
            return _run_node_harness("""
async function fetch(url) {
  if (url === '/api/daw/remix/status') return { ok: true, status: 200, json: async () => ({ ok: true, allowed: true, active_daw: 'ardour', start: { settings: %s } }) };
  return { ok: false, status: 404, json: async () => ({ error: 'not found' }) };
}
async function runScenario() {
  await window.HX.genSidebar.init();
  const st = window.HX.genSidebar.getState();
  console.log(JSON.stringify({ preset: st.activePresetId, groove: st.prefs.drum_groove_mode, keep: st.prefs.keep_stems }));
}
""" % json.dumps(settings))
        start = HF.settings(all_on=True)
        self.assertEqual(opens_with(start), {"preset": "around_you", "groove": start["drum_groove_mode"], "keep": start["keep_stems"]})
        off = {k: v for line in HF.LINES for k, v in line["off"].items()}
        self.assertEqual(opens_with(off), {"preset": "", "groove": "ai_sets_groove", "keep": off["keep_stems"]})

    def test_drum_groove_mode_selector_and_ai_groove_align_drop_carving(self):
        scenario = """
const mcpCalls = [];
window.HX.S.session = {
  name: 'Demo',
  tempo: 106,
  lengthBeats: 64,
  tracks: [
    { id: 'tr-user-drums', name: 'Drum Kit', type: 'audio', clips: [], devices: [] },
    { id: 'tr-user-gtr', name: 'Acoustic Guitar', type: 'audio', clips: [], devices: [] },
  ],
  returns: [],
};
window.HX.loadFromEngine = async () => {};
window.HX.mcp = {
  connected: true,
  tools: ['plugin_list_available', 'track_add_midi', 'midi_note_import_json_to_new_region_bbt', 'plugin_add_by_plugin_id', 'automation_list', 'automation_get', 'automation_write'],
  call: async (tool, args) => {
    mcpCalls.push({ tool, args });
    if (tool === 'plugin_list_available') {
      return {
        plugins: [
          { name: 'Surge XT', pluginId: 'vst3:surgext', isInstrument: true },
          { name: 'HypnoMix Filter', pluginId: 'lv2:hx_filter', isInstrument: false },
        ],
      };
    }
    if (tool === 'track_add_midi') {
      return { track_id: 'tr-new-1' };
    }
    if (tool === 'automation_list') {
      return { controls: [] };
    }
    return { ok: true };
  },
};

async function fetch(url, opts) {
  const method = (opts && opts.method) || 'GET';
  const body = opts && opts.body ? JSON.parse(opts.body) : null;
  fetchLog.push({ url, method, body });
  if (url === '/api/daw/remix/status') {
    return { ok: true, status: 200, json: async () => ({ ok: true, allowed: true, active_daw: 'ardour' }) };
  }
  if (url === '/api/daw/sounds/kit') {
    return { ok: true, status: 200, json: async () => ({ path: '/tmp/dub.sf2', instrument: 'urn:hypnomix:sf2' }) };
  }
  if (url === '/api/daw/remix/build') {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        target_bpm: 106,
        bars: 16,
        sections: [
          { name: 'Intro', start_bar: 1, end_bar: 4 },
          { name: 'Drop', start_bar: 5, end_bar: 9 },
        ],
        user_drum_align_plan: {
          mode: 'ai_sets_groove',
          target_bpm: 106,
          action: 'duck_user_drums',
          duck_db_during_drop: -6.0,
        },
        tracks: [
          { name: 'Mono Sub-Bass', role: 'sub', notes: [{ pitch: 30, start: 0, dur: 4, vel: 110 }] },
        ],
      }),
    };
  }
  return { ok: false, status: 404, json: async () => ({ error: 'not found' }) };
}

async function runScenario() {
  await window.HX.genSidebar.init();
  window.HX.genSidebar.open();

  const initialHint = sidebarEl.querySelector('#gsDrumGrooveHint').textContent;
  const aiBtn = sidebarEl.querySelector('[data-drum-groove-mode="ai_sets_groove"]');
  aiBtn.dispatchEvent({ type: 'click' });
  const updatedHint = sidebarEl.querySelector('#gsDrumGrooveHint').textContent;

  await window.HX.genSidebar.buildRemix();
  await window.HX.genSidebar.applyToStudio();

  const buildReq = fetchLog.find(f => f.url === '/api/daw/remix/build');
  console.log(JSON.stringify({
    initialHint,
    updatedHint,
    modeAfterClick: window.HX.genSidebar.getState().prefs.drum_groove_mode,
    buildMode: buildReq ? buildReq.body.drum_groove_mode : null,
    noticeText: window.HX.genSidebar.getState().notice,
    mcpCalls,
  }));
}
"""
        res = _run_node_harness(scenario)
        self.assertIn("Nothing you played is moved", res["initialHint"])
        self.assertIn("Your drum tracks stay as you played them", res["updatedHint"])
        self.assertEqual(res["modeAfterClick"], "ai_sets_groove")
        self.assertEqual(res["buildMode"], "ai_sets_groove")
        self.assertIn("1 drum track of yours steps back in the drops", res["noticeText"])

        # the drums that are in the song step back in the drop, by the rules every level line is held to (the plan's -6 dB
        # in straight steps was refused by the app each time), and get no plug-in
        user_auto = [c for c in res["mcpCalls"] if c["tool"] == "automation_write" and c["args"]["track_id"] == "tr-user-drums"]
        self.assertEqual(len(user_auto), 1)
        args = user_auto[0]["args"]
        self.assertEqual((args["control"], args["curve"], args["mode"], args["state"]), ("gain", "s_curve", "replace-all", "play"))
        self.assertEqual(set(args) & {"force", "guard"}, set())
        pts = [(p["time"], p["value"]) for p in args["points"]]
        beat = 60 / 106
        wanted = [(16 * beat - 1.2, 0), (16 * beat, -3), (36 * beat, -3), (36 * beat + 1.2, 0)]
        self.assertEqual(len(pts), len(wanted))
        for got, want in zip(pts, wanted):
            self.assertAlmostEqual(got[0], want[0], places=2)
            self.assertAlmostEqual(got[1], want[1], places=2)
        from hypnomix.engineer import automation_rules as AR
        facts = {"id": "tr-user-drums", "type": "audio_track", "fader": {"db": 0.0}}
        self.assertEqual(AR.check(args, facts, line=AR.flat(0.0), original=AR.flat(0.0)), [])
        self.assertEqual([c for c in res["mcpCalls"] if c["tool"].startswith("plugin_add") and c["args"]["id"] == "tr-user-drums"], [])

        # Non-drum user track should not be touched
        gtr_calls = [c for c in res["mcpCalls"] if c["args"].get("track_id") == "tr-user-gtr" or c["args"].get("id") == "tr-user-gtr"]
        self.assertEqual(gtr_calls, [])

    def test_v4_blended_stems_delivery_mode_and_subbar_forwarding(self):
        scenario = """
const mcpCalls = [];
let loadFromEngineCalled = 0;

window.HX.S.session = {
  name: 'Demo',
  dir: '/sessions/Demo',
  tempo: 106,
  lengthBeats: 64,
  tracks: [
    { id: 'tr-gtr', name: 'Acoustic Guitar', type: 'audio', clips: [{ id: 'c1', start: 0, source: '/sessions/Demo/gtr.wav' }] },
    { id: 'tr-drm', name: 'Drum Kit', type: 'audio', clips: [{ id: 'c2', start: 0, source: '/sessions/Demo/drums.wav' }] },
  ],
  returns: [],
};
window.HX.loadFromEngine = async () => { loadFromEngineCalled += 1; };
window.HX.mcp = {
  connected: true,
  tools: ['session_import_audio', 'track_add_midi', 'track_set_mute'],
  call: async (tool, args) => {
    mcpCalls.push({ tool, args });
    return { ok: true };
  },
};

async function fetch(url, opts) {
  const method = (opts && opts.method) || 'GET';
  const body = opts && opts.body ? JSON.parse(opts.body) : null;
  fetchLog.push({ url, method, body });
  if (url === '/api/daw/remix/status') {
    return { ok: true, status: 200, json: async () => ({ ok: true, allowed: true, active_daw: 'ardour' }) };
  }
  if (url === '/api/daw/remix/analyze') {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        blueprint: {
          bpm: 106,
          root: 'F#',
          scale: 'Minor',
          bars: 16,
          detected_from_audio: true,
          bar_chords: [{ bar: 0, label: 'F#m' }],
          half_bar_chords: [
            { half_bar: 0, beat: 0.0, root_pc: 6, quality: 'min', label: 'F#m' },
            { half_bar: 1, beat: 2.0, root_pc: 2, quality: 'maj', label: 'D' },
          ],
          downbeat_offset_sec: 0.125,
          bass_midi_notes: [
            { pitch: 42, start: 0.0, dur: 2.0, vel: 100 },
            { pitch: 38, start: 2.0, dur: 2.0, vel: 98 },
          ],
        },
      }),
    };
  }
  if (url === '/api/daw/remix/build') {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        target_bpm: 106,
        bars: 16,
        tracks: [
          { name: 'Dubstep Drums', role: 'drums', notes: [{ pitch: 36, start: 0, dur: 0.5, vel: 118 }] },
          { name: 'Mono Sub-Bass', role: 'sub', notes: [{ pitch: 30, start: 0, dur: 4, vel: 110 }] },
        ],
      }),
    };
  }
  if (url === '/api/daw/remix/render_stems') {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        stem_dir: '/tmp/stems',
        host_lufs: -18.0,
        stems: [
          { id: 'drums', name: 'Dubstep Drums', role: 'drums', path: '/tmp/stems/01_drums.wav', lufs: -24.5, target_lufs: -24.5, peak_dbfs: -2.1 },
          { id: 'sub_bass', name: 'Mono Sub-Bass', role: 'sub_bass', path: '/tmp/stems/02_sub.wav', lufs: -26.5, target_lufs: -26.5, peak_dbfs: -4.0 },
          { id: 'wobble_bass', name: 'Melodic Wobble Bass', role: 'wobble_bass', path: '/tmp/stems/03_wobble.wav', lufs: -29.5, target_lufs: -29.5, peak_dbfs: -5.5 },
          { id: 'pad', name: 'Atmospheric Pad', role: 'pad', path: '/tmp/stems/04_pad.wav', lufs: -32.5, target_lufs: -32.5, peak_dbfs: -7.2 },
          { id: 'fx', name: 'Risers & FX', role: 'fx', path: '/tmp/stems/05_fx.wav', lufs: -32.0, target_lufs: -32.0, peak_dbfs: -6.8 },
        ],
      }),
    };
  }
  return { ok: false, status: 404, json: async () => ({ error: 'not found' }) };
}

async function runScenario() {
  await window.HX.genSidebar.init();
  window.HX.genSidebar.open();

  const defaultDeliveryMode = window.HX.genSidebar.getState().prefs.delivery_mode;
  const deliveryBtns = sidebarEl.querySelectorAll('[data-delivery-mode]').map(b => ({
    mode: b.getAttribute('data-delivery-mode'),
    text: b.textContent,
  }));
  const hintText = sidebarEl.querySelector('#gsDeliveryModeHint').textContent;

  await window.HX.genSidebar.analyzeSong();
  await window.HX.genSidebar.buildRemix();
  const importedCount = await window.HX.genSidebar.applyToStudio();

  const buildReq = fetchLog.find(f => f.url === '/api/daw/remix/build');
  const renderReq = fetchLog.find(f => f.url === '/api/daw/remix/render_stems');
  console.log(JSON.stringify({
    defaultDeliveryMode,
    deliveryBtns,
    hintText,
    importedCount,
    loadFromEngineCalled,
    noticeText: window.HX.genSidebar.getState().notice,
    buildBody: buildReq ? buildReq.body : null,
    renderBody: renderReq ? renderReq.body : null,
    mcpCalls,
  }));
}
"""
        res = _run_node_harness(scenario)
        self.assertEqual(res["defaultDeliveryMode"], "vst_stems")
        self.assertEqual([b["mode"] for b in res["deliveryBtns"]], ["vst_stems", "blended_stems", "live_midi", "transform_existing_fx"])
        self.assertIn("Audio Tracks, Your Synths", res["deliveryBtns"][0]["text"])
        self.assertIn("synth plug-in you have installed", res["hintText"])

        # Sub-bar harmonic fields forwarded from blueprint into /api/daw/remix/build
        bb = res["buildBody"]
        self.assertEqual(len(bb["half_bar_chords"]), 2)
        self.assertAlmostEqual(bb["downbeat_offset_sec"], 0.125, places=3)
        self.assertEqual(len(bb["bass_midi_notes"]), 2)

        # /api/daw/remix/render_stems called with remix, host_audio_paths, session_dir, bpm, daw
        rb = res["renderBody"]
        self.assertIsNotNone(rb)
        self.assertEqual(rb["bpm"], 106)
        self.assertEqual(rb["daw"], "ardour")
        self.assertEqual(rb["session_dir"], "/sessions/Demo")
        self.assertEqual(rb["host_audio_paths"], ["/sessions/Demo/gtr.wav", "/sessions/Demo/drums.wav"])
        self.assertIn("tracks", rb["remix"])

        # session_import_audio called with all 5 WAVs in new_tracks mode
        self.assertEqual(res["importedCount"], 5)
        self.assertEqual(res["loadFromEngineCalled"], 1)
        imports = [c for c in res["mcpCalls"] if c["tool"] not in ("region_get_info", "tracks_list")]
        self.assertEqual([c["tool"] for c in imports], ["session_import_audio"])
        self.assertEqual(imports[0]["args"]["mode"], "new_tracks")
        self.assertEqual(len(imports[0]["args"]["paths"]), 5)
        self.assertIn("Added 5 new audio tracks, level with your song: ", res["noticeText"])
        self.assertNotIn("LUFS", res["noticeText"])

    def test_v4_live_midi_mode_mutes_alternative_synths_with_value_true(self):
        scenario = """
const mcpCalls = [];
let trackSeq = 0;

window.HX.S.session = {
  name: 'Demo',
  tempo: 140,
  lengthBeats: 32,
  tracks: [],
  returns: [],
};
window.HX.loadFromEngine = async () => {};
window.HX.mcp = {
  connected: true,
  tools: [
    'session_import_audio',
    'plugin_list_available',
    'track_add_midi',
    'midi_note_import_json_to_new_region_bbt',
    'track_set_mute',
    'group_create',
    'automation_list',
    'automation_write',
  ],
  call: async (tool, args) => {
    mcpCalls.push({ tool, args });
    if (tool === 'plugin_list_available') {
      return {
        plugins: [
          { name: 'Equator2', pluginId: 'vst3:equator2', isInstrument: true },
          { name: 'Surge XT', pluginId: 'vst3:surgext', isInstrument: true },
          { name: 'Vital', pluginId: 'vst3:vital', isInstrument: true },
        ],
      };
    }
    if (tool === 'track_add_midi') {
      trackSeq += 1;
      return { track_id: 'tr-opt-' + trackSeq };
    }
    if (tool === 'automation_list') {
      return { controls: [] };
    }
    return { ok: true };
  },
};

async function fetch(url, opts) {
  const method = (opts && opts.method) || 'GET';
  const body = opts && opts.body ? JSON.parse(opts.body) : null;
  fetchLog.push({ url, method, body });
  if (url === '/api/daw/remix/status') {
    return { ok: true, status: 200, json: async () => ({ ok: true, allowed: true, active_daw: 'ardour' }) };
  }
  if (url === '/api/daw/sounds/kit') {
    return { ok: true, status: 200, json: async () => ({ path: '/tmp/dub.sf2', instrument: 'urn:hypnomix:sf2' }) };
  }
  if (url === '/api/daw/remix/build') {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        target_bpm: 140,
        bars: 8,
        tracks: [
          {
            name: 'Atmospheric Pad',
            role: 'pad',
            notes: [{ pitch: 60, start: 0, dur: 4, vel: 90 }],
            options: [
              { label: 'Equator2', instrument: 'Equator2' },
              { label: 'Surge XT', instrument: 'Surge XT' },
              { label: 'Vital', instrument: 'Vital' },
            ],
          },
        ],
      }),
    };
  }
  return { ok: false, status: 404, json: async () => ({ error: 'not found' }) };
}

async function runScenario() {
  await window.HX.genSidebar.init();
  window.HX.genSidebar.open();

  // Switch delivery mode to live_midi via segmented button
  const liveBtn = sidebarEl.querySelector('[data-delivery-mode="live_midi"]');
  liveBtn.dispatchEvent({ type: 'click' });
  const modeAfterClick = window.HX.genSidebar.getState().prefs.delivery_mode;
  const hintAfterClick = sidebarEl.querySelector('#gsDeliveryModeHint').textContent;

  await window.HX.genSidebar.buildRemix();
  const createdCount = await window.HX.genSidebar.applyToStudio();

  console.log(JSON.stringify({
    modeAfterClick,
    hintAfterClick,
    createdCount,
    renderStemsCalled: fetchLog.some(f => f.url === '/api/daw/remix/render_stems'),
    mcpCalls,
  }));
}
"""
        res = _run_node_harness(scenario)
        self.assertEqual(res["modeAfterClick"], "live_midi")
        self.assertIn("New MIDI tracks", res["hintAfterClick"])
        self.assertFalse(res["renderStemsCalled"])
        self.assertEqual(res["createdCount"], 3)

        # No session_import_audio in live_midi mode
        self.assertFalse(any(c["tool"] == "session_import_audio" for c in res["mcpCalls"]))

        # CRITICAL MUTE BUG FIX: track_set_mute uses { id, value: true }, NOT { mute: true }
        mute_calls = [c for c in res["mcpCalls"] if c["tool"] == "track_set_mute"]
        self.assertEqual(len(mute_calls), 2)
        for mc in mute_calls:
            self.assertIn("value", mc["args"])
            self.assertTrue(mc["args"]["value"])
            self.assertNotIn("mute", mc["args"])
        self.assertEqual([mc["args"]["id"] for mc in mute_calls], ["tr-opt-2", "tr-opt-3"])

        # All 3 options grouped into a foldable folder
        grp_calls = [c for c in res["mcpCalls"] if c["tool"] == "group_create"]
        self.assertEqual(len(grp_calls), 1)
        self.assertEqual(grp_calls[0]["args"]["track_ids"], ["tr-opt-1", "tr-opt-2", "tr-opt-3"])

    def test_quick_presets_custom_save_and_one_click_auto_remix(self):
        scenario = """
async function fetch(url, opts) {
  fetchLog.push({ url, body: opts && opts.body ? JSON.parse(opts.body) : null });
  if (url.startsWith('/api/daw/remix/status')) {
    return {
      ok: true, status: 200,
      json: async () => ({ ok: true, allowed: true, active_daw: 'ardour', genres: [] }),
    };
  }
  if (url === '/api/daw/remix/analyze') {
    return {
      ok: true, status: 200,
      json: async () => ({ ok: true, blueprint: { bpm: 128, root: 'A', scale: 'Minor', bars: 16, sections: [] } }),
    };
  }
  if (url === '/api/daw/remix/build') {
    return {
      ok: true, status: 200,
      json: async () => ({
        ok: true,
        target_bpm: 128,
        tracks: [{ name: 'House Drums', role: 'drums', notes: [{ pitch: 36, start: 0, dur: 0.5, vel: 100 }] }],
        automation: {},
      }),
    };
  }
  return { ok: true, status: 200, json: async () => ({ ok: true }) };
}
async function runScenario() {
  await window.HX.genSidebar.init();
  window.HX.genSidebar.open();
  const hasQuickCard = !!sidebarEl.querySelector('#gsQuickCard');
  const hasOneClick = !!sidebarEl.querySelector('#gsBtnOneClick');
  const hasAdvDetails = !!sidebarEl.querySelector('#gsAdvancedDetails');
  const presetCountBefore = window.HX.genSidebar.getPresets().length;

  // Apply built-in preset & switch quick toggles
  const applied = window.HX.genSidebar.applyPreset('human_band_jam');
  const grooveAfterPreset = window.HX.genSidebar.getState().prefs.drum_groove_mode;
  const sourceAfterPreset = window.HX.genSidebar.getState().prefs.delivery_mode;

  // Save a custom preset and verify persistence in preset list
  const saved = window.HX.genSidebar.saveCustomPreset('My Live Band Setup');
  const presetCountAfterSave = window.HX.genSidebar.getPresets().length;

  // Switch back to fast_sketch (blended/offline) and run One-Click Auto-Remix
  window.HX.genSidebar.applyPreset('fast_sketch');
  const addedCount = await window.HX.genSidebar.oneClickAutoRemix();

  // Delete the custom preset
  const deleted = window.HX.genSidebar.deleteCustomPreset(saved.id);
  const presetCountAfterDelete = window.HX.genSidebar.getPresets().length;

  console.log(JSON.stringify({
    hasQuickCard,
    hasOneClick,
    hasAdvDetails,
    presetCountBefore,
    applied,
    grooveAfterPreset,
    sourceAfterPreset,
    savedName: saved && saved.name,
    presetCountAfterSave,
    addedCount,
    deleted,
    presetCountAfterDelete,
    calledUrls: fetchLog.map(f => f.url),
  }));
}
"""
        res = _run_node_harness(scenario)
        self.assertTrue(res["hasQuickCard"])
        self.assertTrue(res["hasOneClick"])
        self.assertTrue(res["hasAdvDetails"])
        self.assertGreaterEqual(res["presetCountBefore"], 5)
        self.assertTrue(res["applied"])
        self.assertEqual(res["grooveAfterPreset"], "match_user_drums")
        self.assertEqual(res["sourceAfterPreset"], "live_midi")
        self.assertEqual(res["savedName"], "My Live Band Setup")
        self.assertEqual(res["presetCountAfterSave"], res["presetCountBefore"] + 1)
        self.assertEqual(res["addedCount"], 1)
        self.assertTrue(res["deleted"])
        self.assertEqual(res["presetCountAfterDelete"], res["presetCountBefore"])
        self.assertIn("/api/daw/remix/analyze", res["calledUrls"])
        self.assertIn("/api/daw/remix/build", res["calledUrls"])


if __name__ == "__main__":
    unittest.main()
