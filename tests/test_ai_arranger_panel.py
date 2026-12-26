"""AI Arranger panel (js/ai_arranger.js) in node with a stubbed HX, HX.mcp, a fake fetch/HX.api and a tiny fake DOM:
landing (tracks + imports at the right position, ONE HX.commit), once per job across a reload, Keep, Discard all,
the Install card, and REAPER hiding the entry. Pattern: tests/test_feat_stem_separation.py."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "hypnomix" / "app" / "daw" / "js" / "ai_arranger.js"
HTML = ROOT / "hypnomix" / "app" / "daw" / "index.html"

PRELUDE = r"""
const window = globalThis;
window.__HX_AIA_NOAUTO = true;
class Node_ {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.listeners = {}; this._text = ''; this.hidden = false;
    this.classList = { add: (c) => { this.cls = (this.cls || '') + ' ' + c; } }; this.style = { setProperty() {} }; this.value = ''; }
  setAttribute(k, v) { this.attrs[k] = v; if (k === 'hidden') this.hidden = true; if (k === 'checked') this.checked = true; if (k === 'disabled') this.disabled = true; }
  addEventListener(t, f) { this.listeners[t] = f; }
  append(...kids) { kids.forEach((k) => this.children.push(typeof k === 'string' ? { text: k, children: [] } : k)); }
  set innerHTML(v) { this.children = []; }
  set textContent(v) { this._text = String(v); this.children = []; }
  get textContent() { return this._text + this.children.map((c) => (c.text != null ? c.text : c.textContent)).join(''); }
  set id(v) { this._id = v; } get id() { return this._id; }
}
const all = (n, out = []) => { out.push(n); (n.children || []).forEach((c) => c.children && all(c, out)); return out; };
const byAct = (n, act) => all(n).filter((e) => e.attrs && e.attrs['data-act'] === act);
const click = async (e) => { await e.listeners.click({ target: e }); };
const document = { body: new Node_('body'), createElement: (t) => new Node_(t), createTextNode: (t) => ({ text: String(t), children: [] }),
  getElementById: (id) => document._ids[id] || null, _ids: {}, readyState: 'complete' };
window.document = document;
const store = {};
window.localStorage = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } };
const HX = window.HX = {
  h: (sel, attrs, ...kids) => {
    const m = sel.match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i);
    const el = document.createElement((m && m[1]) || 'div');
    if (m && m[2]) m[2].replace(/([.#])([\w-]+)/g, (_, t, n) => { if (t === '.') el.classList.add(n); else el.id = n; });
    if (attrs) for (const k in attrs) { const v = attrs[k]; if (v == null || v === false) continue;
      if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
      else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else if (k === 'text') el.textContent = v;
      else el.setAttribute(k, v === true ? '' : v); }
    for (const k of kids.flat()) if (k != null && k !== false) el.append(k.children ? k : String(k));
    return el; },
  S: { session: { name: 'Song', dir: '/songs/Song', tempo: 120, sampleRate: 48000, loop: { on: true, start: 8, end: 16 }, tracks: [
      { id: 'T1', name: 'Drums', kind: 'audio', clips: [{ id: 'c1', name: 'd', kind: 'audio', start: 0, len: 64, path: '/songs/Song/d.wav', gainDb: 0 }] },
      { id: 'T2', name: 'Piano', kind: 'audio', clips: [{ id: 'c2', name: 'p', kind: 'audio', start: 0, len: 64, path: '/songs/Song/p.wav', gainDb: 0 }] } ] },
    ui: {}, history: [] },
  opHandlers: {}, toast: () => {}, emit: () => {}, log: () => {},
  track: (id) => HX.S.session.tracks.find((t) => String(t.id) === String(id)),
};
const calls = [], commits = [], posts = [];
let apiState = {};
let nextId = 100;
HX.mcp = { connected: true, tools: ['tracks_add', 'track_rename', 'track_set_color', 'session_import_audio', 'track_remove', 'region_mute', 'track_reorder',
    'region_split', 'region_get_info', 'track_get_regions'],
  regions: {},   // track id -> what track_get_regions answers
  call: async (tool, args) => { calls.push({ tool, args });
    if (tool === 'tracks_add') { const id = String(nextId++); return { ids: [id] }; }
    if (tool === 'track_get_regions') return { regions: HX.mcp.regions[args.id] || [] };
    if (tool === 'region_get_info') return { regionId: args.regionId, startSample: 0, endSample: 32 * 48000 };
    if (tool === 'region_split') { const n = String(nextId++), m = String(nextId++);
      return { createdRegions: [{ regionId: n, startSample: 0, endSample: args.sample }, { regionId: m, startSample: args.sample, endSample: 32 * 48000 }] }; }
    return {}; } };
HX.commit = async (label, ops) => {
  commits.push({ label, n: ops.length, params: ops.map((o) => o.param) });
  for (const o of ops) { const hd = HX.opHandlers[o.param]; if (hd) { hd.apply(o, o.after); if (hd.send) await hd.send(o, o.after); } else if (o.param === 'regionMute') { /* state only */ } }
};
HX.api = { inApp: true,
  get: async (u) => { if (u.indexOf('/lyria/key') >= 0) return apiState.lyriaKey || { set: false, hint: null };
    if (apiState.forbidden) { const e = new Error('no'); e.status = 403; throw e; } return u.indexOf('/jobs') >= 0 ? { jobs: apiState.jobs || [] } : apiState.models; },
  post: async (u, b) => { posts.push({ u, b });
    if (u === '/api/daw/ai/lyria/key') { if (apiState.keyError) { const e = new Error('bad'); e.status = 400; e.body = { error: apiState.keyError }; throw e; }
      apiState.lyriaKey = { set: true, hint: '\u2026wxyz' }; }
    if (u === '/api/daw/ai/lyria/key/delete') apiState.lyriaKey = { set: false, hint: null };
    return {}; } };
const modelsReady = { models: [{ id: 'ace-step-1.5', name: 'ACE-Step 1.5', state: 'stopped', installed: true, rss_mb: 0 }], free_disk_gb: 80, free_ram_mb: 9000 };
const doneJob = (id, kind) => ({ id, kind: kind || 'add_part', state: 'done', created_at: 1,
  params: kind === 'redo_section' ? { track_name: 'Piano', start_s: 4, end_s: 8, caption: 'x', count: 2, session_dir: '/songs/Song' } : { part: 'bass', start_s: 4, end_s: 8, count: 2, caption: 'x', session_dir: '/songs/Song' },
  result: { variants: [{ path: '/songs/Song/AI Parts/b1.wav', name: 'Bass (AI 1)', color: '#56a6cf', position_s: 4 }, { path: '/songs/Song/AI Parts/b2.wav', name: 'Bass (AI 2)', color: '#56a6cf', position_s: 4 }],
    dropped: [{ reason: 'noise', score: 0.4 }] } });
"""


@unittest.skipUnless(shutil.which("node"), "node is required for JS runtime checks")
class AiArrangerPanelTests(unittest.TestCase):
    def run_node(self, body: str) -> dict:
        src = JS.read_text(encoding="utf-8")
        full = PRELUDE + src + "\n(async () => {\n" + body + "\nprocess.exit(0);\n})().catch((e) => { console.error(e); process.exit(1); });\n"
        # A script file, not `node -e`: the page JS pushes the command line past Windows' 32,767-char limit.
        fd, tmp = tempfile.mkstemp(suffix=".js")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(full)
            proc = subprocess.run(["node", tmp], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(20))
        finally:
            os.unlink(tmp)
        self.assertEqual(proc.returncode, 0, f"node failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        return json.loads([ln for ln in proc.stdout.strip().splitlines() if ln.strip()][-1])

    def test_landing_creates_tracks_imports_at_position_in_one_commit(self):
        out = self.run_node(r"""
apiState = { models: modelsReady, jobs: [doneJob('j1')] };
const ok = await HX.aiArranger.landJob(doneJob('j1'));
const imports = calls.filter((c) => c.tool === 'session_import_audio').map((c) => c.args);
console.log(JSON.stringify({ ok, commits, adds: calls.filter((c) => c.tool === 'tracks_add').map((c) => c.args.name),
  colours: calls.filter((c) => c.tool === 'track_set_color').map((c) => c.args.color), imports,
  ids: HX.S.session.tracks.map((t) => t.id) }));
""")
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["commits"]), 1)
        self.assertEqual(out["commits"][0]["params"], ["aiArrangerTracks"])
        self.assertEqual(out["adds"], ["Bass (AI 1)", "Bass (AI 2)"])
        self.assertEqual(out["colours"], ["#56a6cf", "#56a6cf"])
        # 4.0 s at 48 kHz = 192000 samples, each variant to its own new track
        self.assertEqual([i["position_samples"] for i in out["imports"]], [192000, 192000])
        self.assertEqual([i["mode"] for i in out["imports"]], ["to_track", "to_track"])
        self.assertEqual([i["track_id"] for i in out["imports"]], ["100", "101"])
        self.assertEqual(out["ids"][-2:], ["100", "101"])

    def test_landing_happens_once_per_job_even_across_a_reload(self):
        out = self.run_node(r"""
apiState = { models: modelsReady, jobs: [doneJob('j1')] };
const first = await HX.aiArranger.landJob(doneJob('j1'));
const twice = await HX.aiArranger.landJob(doneJob('j1'));
// "reload": the panel's own memory is gone, only localStorage stays
const again = await HX.aiArranger.landJob(JSON.parse(JSON.stringify(doneJob('j1'))));
const parallel = await Promise.all([HX.aiArranger.landJob(doneJob('j2')), HX.aiArranger.landJob(doneJob('j2'))]);
console.log(JSON.stringify({ first, twice, again, parallel, commits: commits.length, stored: Object.keys(JSON.parse(store['hx.aiArranger.landed./songs/Song'])) }));
""")
        self.assertEqual([out["first"], out["twice"], out["again"]], [True, False, False])
        self.assertEqual(sorted(out["parallel"]), [False, True])
        self.assertEqual(out["commits"], 2)
        self.assertEqual(out["stored"], ["j1", "j2"])

    def test_keep_removes_the_others_and_redo_mutes_the_source(self):
        out = self.run_node(r"""
apiState = { models: modelsReady, jobs: [] };
const job = doneJob('j3', 'redo_section');
await HX.aiArranger.landJob(job);
const before = HX.S.session.tracks.map((t) => t.id + ':' + t.name);
const keep = HX.S.session.tracks.find((t) => t.name === 'Bass (AI 2)');
commits.length = 0; calls.length = 0;
await HX.aiArranger.keepVariant(job, keep.id);
console.log(JSON.stringify({ before, after: HX.S.session.tracks.map((t) => t.name), commits, removed: calls.filter((c) => c.tool === 'track_remove').map((c) => c.args.track_id), keepId: keep.id,
  moved: calls.filter((c) => c.tool === 'track_reorder').length, splits: calls.filter((c) => c.tool === 'region_split').map((c) => c.args.sample),
  muted: calls.filter((c) => c.tool === 'region_mute').map((c) => c.args), rec: JSON.parse(store['hx.aiArranger.landed./songs/Song']).j3 }));
""")
        self.assertEqual(out["after"], ["Drums", "Piano", "Bass (AI 2)"])
        self.assertEqual(len(out["commits"]), 1)
        self.assertEqual(out["commits"][0]["params"], ["aiArrangerTracks", "aiMuteRange"])
        # only the redone range (4-8 s) of the original is muted: split at both edges, the middle piece muted
        self.assertEqual(out["splits"], [192000, 384000])
        self.assertEqual(len(out["muted"]), 1)
        self.assertTrue(out["muted"][0]["muted"])
        self.assertEqual(out["rec"]["muted"], [out["muted"][0]["region_id"]])
        self.assertEqual(out["rec"]["kept"], [out["keepId"]])
        self.assertEqual(len(out["removed"]), 1)
        self.assertNotIn(out["keepId"], out["removed"])
        # the variants went right under the source (Piano) on landing
        self.assertEqual(out["before"][2].split(":")[1], "Bass (AI 1)")

    def test_keep_on_add_a_part_does_not_touch_the_source_and_delete_removes_one(self):
        out = self.run_node(r"""
apiState = { models: modelsReady, jobs: [] };
const job = doneJob('j4');
await HX.aiArranger.landJob(job);
commits.length = 0;
const first = HX.S.session.tracks.find((t) => t.name === 'Bass (AI 1)');
await HX.aiArranger.deleteVariant(job, first.id);
const afterDelete = HX.S.session.tracks.map((t) => t.name);
const second = HX.S.session.tracks.find((t) => t.name === 'Bass (AI 2)');
await HX.aiArranger.keepVariant(job, second.id);
console.log(JSON.stringify({ afterDelete, commits, final: HX.S.session.tracks.map((t) => t.name) }));
""")
        self.assertEqual(out["afterDelete"], ["Drums", "Piano", "Bass (AI 2)"])
        self.assertEqual([c["n"] for c in out["commits"]], [1])  # keep with nothing else to remove makes no second step
        self.assertEqual(out["final"], ["Drums", "Piano", "Bass (AI 2)"])

    def test_discard_all_removes_every_variant_and_unmutes_what_keep_muted(self):
        out = self.run_node(r"""
apiState = { models: modelsReady, jobs: [] };
const job = doneJob('j5', 'redo_section');
await HX.aiArranger.landJob(job);
const piano = HX.S.session.tracks.find((t) => t.name === 'Piano');
piano.clips[0].muted = true;     // as if Keep had muted it
const rec = JSON.parse(store['hx.aiArranger.landed./songs/Song']); rec.j5.muted = ['c2']; store['hx.aiArranger.landed./songs/Song'] = JSON.stringify(rec);
commits.length = 0;
await HX.aiArranger.discardAll(job);
console.log(JSON.stringify({ names: HX.S.session.tracks.map((t) => t.name), commits }));
""")
        self.assertEqual(out["names"], ["Drums", "Piano"])
        self.assertEqual(len(out["commits"]), 1)
        self.assertEqual(out["commits"][0]["params"], ["aiArrangerTracks", "regionMute"])

    def test_install_card_when_not_installed_and_no_form(self):
        out = self.run_node(r"""
apiState = { models: { models: [{ id: 'ace-step-1.5', name: 'ACE-Step 1.5', state: 'not_installed', installed: false }], free_disk_gb: 80 }, jobs: [] };
HX.aiArranger.open();
await HX.aiArranger.refresh();
const panel = document.body.children[0];
const text = panel.textContent;
const install = byAct(panel, 'install');
await click(install[0]);
console.log(JSON.stringify({ text, hasInstall: install.length, generate: byAct(panel, 'generate').length, posted: posts }));
""")
        self.assertIn("ACE-Step 1.5, a free open-source music model that runs on this computer", out["text"])
        self.assertIn("20 GB", out["text"])
        self.assertIn("80 GB free", out["text"])
        self.assertEqual(out["hasInstall"], 1)
        self.assertEqual(out["generate"], 0)
        self.assertEqual(out["posted"][0], {"u": "/api/daw/ai/models/install", "b": {"model": "ace-step-1.5"}})

    def test_generate_sends_the_loop_range_and_ticked_tracks(self):
        out = self.run_node(r"""
apiState = { models: modelsReady, jobs: [] };
HX.aiArranger.open();
await HX.aiArranger.refresh();
const panel = document.body.children[0];
await click(byAct(panel, 'count-3')[0]);
const hear = all(panel).filter((e) => e.attrs && e.attrs['data-role'] === 'hear');
hear[0].listeners.change({ target: { checked: false } });     // untick Drums
await click(byAct(panel, 'generate')[0]);
const sent = posts.find((p) => p.u === '/api/daw/ai/jobs');
console.log(JSON.stringify({ sent, text: panel.textContent, chips: all(panel).filter((e) => (e.attrs || {})['data-act'] || '').map((e) => e.attrs['data-act']).filter((a) => a.indexOf('part-') === 0).length }));
""")
        sent = out["sent"]["b"]
        self.assertEqual(sent["kind"], "add_part")
        p = sent["params"]
        self.assertEqual((p["part"], p["count"], p["start_s"], p["end_s"]), ("bass", 3, 4.0, 8.0))
        self.assertEqual([s["path"] for s in p["sources"]], ["/songs/Song/p.wav"])
        self.assertIn("Loop range 0:04-0:08", out["text"])
        self.assertEqual(out["chips"], 12)

    def test_redo_needs_a_loop_range_and_says_so(self):
        out = self.run_node(r"""
apiState = { models: modelsReady, jobs: [] };
HX.S.session.loop.on = false;
HX.aiArranger.open();
await HX.aiArranger.refresh();
const panel = document.body.children[0];
await click(byAct(panel, 'tab-redo')[0]);
await click(byAct(panel, 'generate')[0]);
console.log(JSON.stringify({ text: panel.textContent, posted: posts.filter((p) => p.u === '/api/daw/ai/jobs').length }));
""")
        self.assertIn("There is no loop range", out["text"])
        self.assertEqual(out["posted"], 0)

    def test_jobs_list_shows_progress_cancel_and_dropped_note(self):
        out = self.run_node(r"""
const running = { id: 'jr', kind: 'add_part', state: 'running', progress: 0.4, message: 'Listening to your mix', created_at: 5, params: { part: 'bass', session_dir: '/songs/Song' } };
apiState = { models: modelsReady, jobs: [running, doneJob('j6')] };
HX.aiArranger.open();
await HX.aiArranger.refresh();
const panel = document.body.children[0];
await new Promise((r) => setTimeout(r, 50));
await click(byAct(panel, 'cancel')[0]);
console.log(JSON.stringify({ text: panel.textContent, posted: posts.map((p) => p.u), solo: byAct(panel, 'solo').length, keep: byAct(panel, 'keep').length }));
""")
        self.assertIn("40%", out["text"])
        self.assertIn("Listening to your mix", out["text"])
        self.assertIn("1 variant was dropped: it was mostly noise.", out["text"])
        self.assertIn("/api/daw/ai/jobs/jr/cancel", out["posted"])
        self.assertEqual((out["solo"], out["keep"]), (2, 2))

    def test_chip_shows_running_model_and_memory_and_hides_without_a_model(self):
        out = self.run_node(r"""
const mk = (id) => { const e = new Node_('span'); document._ids[id] = e; return e; };
mk('aiChip').hidden = true; mk('aiChipLabel'); mk('aiChipUnload');
apiState = { models: { models: [{ id: 'ace-step-1.5', name: 'ACE-Step 1.5', state: 'running', installed: true, rss_mb: 10035 }], free_ram_mb: 4000 }, jobs: [] };
await HX.aiArranger.init();
const shown = { hidden: document._ids.aiChip.hidden, label: document._ids.aiChipLabel.textContent, unload: document._ids.aiChipUnload.hidden };
apiState = { models: { models: [{ id: 'ace-step-1.5', name: 'ACE-Step 1.5', state: 'not_installed', installed: false }] }, jobs: [] };
await HX.aiArranger.refresh();
console.log(JSON.stringify({ shown, hiddenAfter: document._ids.aiChip.hidden }));
process.exit(0);
""")
        self.assertFalse(out["shown"]["hidden"])
        self.assertEqual(out["shown"]["label"], "ACE-Step · running · 9.8 GB")
        self.assertFalse(out["shown"]["unload"])
        self.assertTrue(out["hiddenAfter"])

    def test_chip_leaves_the_bar_when_the_model_is_not_in_memory(self):
        out = self.run_node(r"""
const mk = (id) => { const e = new Node_('span'); document._ids[id] = e; return e; };
mk('aiChip').hidden = true; mk('aiChipLabel'); mk('aiChipUnload');
let fits = 0; HX.reflowToolbars = () => { fits++; };
const wait = () => new Promise((r) => setTimeout(r, 5));
const model = (state) => ({ models: { models: [{ id: 'ace-step-1.5', name: 'ACE-Step 1.5', state, installed: true, rss_mb: 2048 }] }, jobs: [] });
apiState = model('stopped'); await HX.aiArranger.init(); await wait();
const idle = [document._ids.aiChip.hidden, fits];
apiState = model('running'); await HX.aiArranger.refresh(); await wait();
const running = [document._ids.aiChip.hidden, fits, document._ids.aiChip.attrs['data-info']];
await HX.aiArranger.refresh(); await wait();
const same = fits;
apiState = model('stopped'); await HX.aiArranger.refresh(); await wait();
console.log(JSON.stringify({ idle, running, same, after: [document._ids.aiChip.hidden, fits] }));
process.exit(0);
""")
        self.assertEqual(out["idle"], [True, 0])
        self.assertEqual(out["running"][:2], [False, 1], "the bar is measured again when the chip comes")
        self.assertTrue(out["running"][2].startswith("ACE-Step · running · 2.0 GB. "), "a shortened chip has its whole text in the info line")
        self.assertEqual(out["same"], 1)
        self.assertEqual(out["after"], [True, 2])

    def test_a_try_that_was_made_again_is_not_called_a_missing_variant(self):
        out = self.run_node(r"""
const j = doneJob('j7'); j.result.wanted = 2;
apiState = { models: modelsReady, jobs: [j] };
HX.aiArranger.open(); await HX.aiArranger.refresh();
await new Promise((r) => setTimeout(r, 50));
const full = document.body.children[0].textContent;
j.result.wanted = 3; await HX.aiArranger.refresh();
await new Promise((r) => setTimeout(r, 50));
console.log(JSON.stringify({ full, less: document.body.children[0].textContent }));
""")
        self.assertIn("1 try was mostly noise and was made again.", out["full"])
        self.assertNotIn("dropped", out["full"])
        self.assertIn("Only 2 of 3 passed the check. 1 variant was dropped: it was mostly noise.", out["less"])

    def test_the_kept_variant_says_so_and_escape_closes_the_panel(self):
        out = self.run_node(r"""
document.addEventListener = (t, f) => { document.on = f; }; document.removeEventListener = () => { document.on = null; };
const closed = []; HX.closeOtherStudioDrawers = (k) => closed.push(k);
apiState = { models: modelsReady, jobs: [doneJob('j8', 'remix')] };
HX.aiArranger.open(); await HX.aiArranger.refresh();
await new Promise((r) => setTimeout(r, 50));
const panel = document.body.children[0];
const before = [byAct(panel, 'keep').length, byAct(panel, 'discard').length];
await click(byAct(panel, 'keep')[0]);
await new Promise((r) => setTimeout(r, 50));
const kept = all(panel).filter((e) => e.attrs && e.attrs['data-role'] === 'kept').map((e) => e.textContent);
const after = [byAct(panel, 'keep').length, byAct(panel, 'discard').length, byAct(panel, 'delete').length];
let stopped = 0;
document.on({ key: 'a' }); const still = HX.aiArranger.state.open;
document.on({ key: 'Escape', preventDefault() { stopped++; } });
console.log(JSON.stringify({ before, kept, after, still, open: HX.aiArranger.state.open, stopped, closed, listens: !!document.on }));
""")
        self.assertEqual(out["before"], [2, 1])
        self.assertEqual((out["kept"], out["after"]), (["Kept ✓"], [0, 0, 1]))
        self.assertEqual((out["still"], out["open"], out["stopped"], out["listens"]), (True, False, 1, False))
        self.assertEqual(out["closed"], ["aiArranger"])

    def test_reaper_403_hides_the_entry_and_the_chip(self):
        out = self.run_node(r"""
const mk = (id) => { const e = new Node_('span'); document._ids[id] = e; return e; };
mk('btnToolAiArranger'); mk('aiChip'); mk('aiChipLabel'); mk('aiChipUnload');
apiState = { forbidden: true };
await HX.aiArranger.init();
const opened = HX.aiArranger.open();
console.log(JSON.stringify({ entryHidden: document._ids.btnToolAiArranger.hidden, opened, chipHidden: document._ids.aiChip.hidden }));
""")
        self.assertTrue(out["entryHidden"])
        self.assertFalse(out["opened"])

    def test_engine_chips_switch_and_persist(self):
        out = self.run_node(r"""
apiState = { models: modelsReady, jobs: [] };
HX.aiArranger.open();
await HX.aiArranger.refresh();
const panel = document.body.children[0];
const before = HX.aiArranger.state.engine;
await click(byAct(panel, 'engine-lyria')[0]);
const stored = store['hx.aiArranger.engine'];
const labels = all(panel).filter((e) => e.attrs && /^engine-/.test(e.attrs['data-act'] || '')).map((e) => e.textContent);
await click(byAct(panel, 'engine-ace')[0]);
console.log(JSON.stringify({ before, stored, labels, after: HX.aiArranger.state.engine, stored2: store['hx.aiArranger.engine'], gen: byAct(panel, 'generate')[0].textContent }));
""")
        self.assertEqual((out["before"], out["stored"], out["after"], out["stored2"]), ("ace-step", "lyria-4", "ace-step", "ace-step"))
        self.assertEqual(out["labels"], ["On this computer (free)", "Google Lyria 4 (your key)"])
        self.assertEqual(out["gen"], "Generate")

    def test_lyria_without_local_model_shows_form_and_hides_install(self):
        out = self.run_node(r"""
apiState = { models: { models: [{ id: 'ace-step-1.5', name: 'ACE-Step 1.5', state: 'not_installed', installed: false }], free_disk_gb: 80 }, jobs: [] };
HX.aiArranger.open();
await HX.aiArranger.refresh();
const panel = document.body.children[0];
const aceForm = byAct(panel, 'generate').length;
const aceRow = byAct(panel, 'engine-lyria').length;
await click(byAct(panel, 'engine-lyria')[0]);
const form = all(panel).find((e) => e.cls && e.cls.indexOf('aia-form') >= 0);
const inst = all(panel).find((e) => e.cls && e.cls.indexOf('aia-install') >= 0);
console.log(JSON.stringify({ aceForm, aceRow, formHidden: form.hidden, installHidden: inst.hidden, engineRow: byAct(panel, 'engine-ace').length, gen: byAct(panel, 'generate').length, text: panel.textContent }));
""")
        self.assertEqual((out["aceForm"], out["aceRow"]), (0, 1))
        self.assertFalse(out["formHidden"])
        self.assertTrue(out["installHidden"])
        self.assertEqual((out["engineRow"], out["gen"]), (1, 1))
        self.assertNotIn("Install the AI model", out["text"])

    def test_lyria_key_card_save_remove_and_generate_gate(self):
        out = self.run_node(r"""
apiState = { models: modelsReady, jobs: [] };
HX.aiArranger.open();
await HX.aiArranger.refresh();
const panel = document.body.children[0];
await click(byAct(panel, 'engine-lyria')[0]);
const role = (r) => all(panel).filter((e) => e.attrs && e.attrs['data-role'] === r);
const card = role('lyria-key-card').length;
const text0 = panel.textContent;
const link = all(panel).find((e) => e.tag === 'a');
const disabled0 = !!byAct(panel, 'generate')[0].disabled;
// a bad key
apiState.keyError = "That doesn't look like a Gemini API key.";
role('lyria-key')[0].value = 'nope';
await click(byAct(panel, 'lyria-save')[0]);
const errText = role('key-error').map((e) => e.textContent);
const inputAfterBad = role('lyria-key')[0].value;
// a good key
apiState.keyError = '';
role('lyria-key')[0].value = 'AIzaSECRETKEY';
await click(byAct(panel, 'lyria-save')[0]);
const savedText = panel.textContent;
const disabled1 = !!byAct(panel, 'generate')[0].disabled;
await click(byAct(panel, 'lyria-remove')[0]);
const stateJson = JSON.stringify(HX.aiArranger.state) + JSON.stringify(store);
console.log(JSON.stringify({ card, text0, link: link && link.attrs, disabled0, errText, inputAfterBad, posts: posts.map((p) => [p.u, p.b]), savedText, disabled1,
  cardBack: role('lyria-key-card').length, leaked: stateJson.indexOf('SECRETKEY') >= 0 }));
""")
        self.assertEqual(out["card"], 1)
        self.assertIn("billed to your Google account: about $0.10 per request. There is no free tier.", out["text0"])
        self.assertIn("aistudio.google.com/apikey", out["text0"])
        self.assertEqual((out["link"]["target"], out["link"]["rel"]), ("_blank", "noopener"))
        self.assertIn("only accepts instrumental audio", out["text0"])
        self.assertIn("SynthID", out["text0"])
        self.assertTrue(out["disabled0"])
        self.assertEqual(out["errText"], ["That doesn't look like a Gemini API key."])
        self.assertEqual(out["inputAfterBad"], "")
        self.assertEqual(out["posts"], [["/api/daw/ai/lyria/key", {"key": "nope"}], ["/api/daw/ai/lyria/key", {"key": "AIzaSECRETKEY"}],
                                        ["/api/daw/ai/lyria/key/delete", {}]])
        self.assertIn("Gemini key saved (…wxyz)", out["savedText"])
        self.assertFalse(out["disabled1"])
        self.assertEqual(out["cardBack"], 1)
        self.assertFalse(out["leaked"])

    def test_lyria_generate_label_cost_and_request_params(self):
        out = self.run_node(r"""
apiState = { models: modelsReady, jobs: [], lyriaKey: { set: true, hint: '…wxyz' } };
store['hx.aiArranger.engine'] = 'lyria-4';
HX.aiArranger.state.engine = 'lyria-4';
HX.aiArranger.open();
await HX.aiArranger.refresh();
const panel = document.body.children[0];
await click(byAct(panel, 'count-3')[0]);
const addLabel = byAct(panel, 'generate')[0].textContent;
await click(byAct(panel, 'generate')[0]);
const sent = posts.find((p) => p.u === '/api/daw/ai/jobs');
await click(byAct(panel, 'tab-redo')[0]);
await click(byAct(panel, 'count-2')[0]);
const redoLabel = byAct(panel, 'generate')[0].textContent;
const redoReq = HX.aiArranger.buildRequest();
HX.S.session.loop.end = 8 + 160;            // 160 beats at 120 bpm = 80 s: fine
const ok = HX.aiArranger.buildRequest().kind;
HX.S.session.loop.end = 8 + 700 * 2;        // 700 s
const longWhy = HX.aiArranger.buildRequest().why;
HX.S.session.loop.end = 8 + 4;              // 2 s
const shortWhy = HX.aiArranger.buildRequest().why;
console.log(JSON.stringify({ addLabel, sent, redoLabel, redoEngine: redoReq.params.engine, ok, longWhy, shortWhy, hasKey: /api_?key|AIza|"key":"/i.test(JSON.stringify(sent.b.params).replace('"key":null', '')) }));
""")
        self.assertEqual(out["addLabel"], "Generate (about $0.60)")
        self.assertEqual(out["redoLabel"], "Generate (about $0.20)")
        self.assertEqual(out["sent"]["b"]["params"]["engine"], "lyria-4")
        self.assertFalse(out["hasKey"])
        self.assertEqual(out["redoEngine"], "lyria-4")
        self.assertEqual(out["ok"], "redo_section")
        self.assertEqual(out["longWhy"], "Lyria 4 can work on up to 5 minutes at a time. Set a loop range of 5 minutes or less.")
        self.assertEqual(out["shortWhy"], "Lyria 4 needs at least 3 seconds of audio.")

    def test_ace_step_request_carries_engine_default(self):
        out = self.run_node(r"""
apiState = { models: modelsReady, jobs: [] };
const req = HX.aiArranger.buildRequest();
console.log(JSON.stringify({ engine: req.params.engine }));
""")
        self.assertEqual(out["engine"], "ace-step")

    def test_lyria_job_card_shows_tag_and_cost(self):
        out = self.run_node(r"""
const j = doneJob('jl');
j.params.engine = 'lyria-4';
j.result.engine = 'lyria-4'; j.result.requests = 4; j.result.cost_usd = 0.4;
apiState = { models: modelsReady, jobs: [j, doneJob('jace')] };
HX.aiArranger.open();
await HX.aiArranger.refresh();
const panel = document.body.children[0];
const cards = all(panel).filter((e) => e.attrs && e.attrs['data-job']);
const info = cards.map((c) => ({ id: c.attrs['data-job'], tag: all(c).filter((e) => e.attrs && e.attrs['data-role'] === 'engine-tag').map((e) => e.textContent),
  cost: all(c).filter((e) => e.attrs && e.attrs['data-role'] === 'cost').map((e) => e.textContent) }));
console.log(JSON.stringify({ info }));
""")
        by = {c["id"]: c for c in out["info"]}
        self.assertEqual(by["jl"]["tag"], ["Lyria 4"])
        self.assertEqual(by["jl"]["cost"], ["Cost: about $0.40 (4 requests)"])
        self.assertEqual((by["jace"]["tag"], by["jace"]["cost"]), ([], []))

    def test_html_wires_the_entry_next_to_stem_separation_and_loads_the_script(self):
        html = HTML.read_text(encoding="utf-8")
        self.assertIn('<script src="js/ai_arranger.js"></script>', html)
        self.assertIn('id="btnToolAiArranger" data-tool-action="ai-arranger"', html)
        self.assertLess(html.index("btnToolStemSeparate"), html.index("btnToolAiArranger"))
        self.assertLess(html.index("js/store.js"), html.index("js/ai_arranger.js"))
        self.assertLess(html.index("js/ai_arranger.js"), html.index("js/app.js"))
        self.assertIn('id="aiChip"', html)

    def test_jobs_from_another_song_are_not_landed_or_listed(self):
        out = self.run_node(r"""
const other = doneJob('jo'); other.params.session_dir = '/songs/Other';
const busy = { id: 'jb', kind: 'add_part', state: 'running', progress: 0.1, created_at: 9, params: { part: 'drums', session_dir: '/songs/Other' } };
apiState = { models: modelsReady, jobs: [other, busy] };
HX.aiArranger.open();
await HX.aiArranger.refresh();
const panel = document.body.children[0];
console.log(JSON.stringify({ tracks: HX.S.session.tracks.map((t) => t.name), cards: all(panel).filter((e) => e.attrs && e.attrs['data-job']).length,
  text: panel.textContent, adds: calls.filter((c) => c.tool === 'tracks_add').length }));
""")
        self.assertEqual(out["tracks"], ["Drums", "Piano"])
        self.assertEqual(out["adds"], 0)
        self.assertEqual(out["cards"], 0)
        self.assertIn("A part for another song is being made first.", out["text"])

    def test_variants_waiting_for_a_decision_are_not_heard_but_a_kept_one_is(self):
        out = self.run_node(r"""
apiState = { models: modelsReady, jobs: [] };
const job = doneJob('j7');
await HX.aiArranger.landJob(job);
const paths = () => (HX.aiArranger.buildRequest().params.sources || []).map((s) => s.path);
const before = paths();
HX.S.session.tracks.forEach((t) => { if (t.aiJob) delete t.aiJob; });   // what a reload from the engine looks like
const afterReload = paths();
const keep = HX.S.session.tracks.find((t) => t.name === 'Bass (AI 1)');
await HX.aiArranger.keepVariant(job, keep.id);
console.log(JSON.stringify({ before, afterReload, afterKeep: paths() }));
""")
        self.assertEqual(out["before"], ["/songs/Song/d.wav", "/songs/Song/p.wav"])
        self.assertEqual(out["afterReload"], ["/songs/Song/d.wav", "/songs/Song/p.wav"])
        self.assertIn("/songs/Song/AI Parts/b1.wav", out["afterKeep"])

    def test_clip_files_come_from_the_engine_one_call_a_track(self):
        out = self.run_node(r"""
apiState = { models: modelsReady, jobs: [] };
HX.S.session.loop.on = false;   // the whole song
HX.S.session.tracks = [{ id: 'T9', name: 'Song', kind: 'audio', clips: [
  { id: 'r1', name: 'a', kind: 'audio', real: true, start: 0, len: 16, pos: 0, lenS: 384000, offS: 0, gainDb: 0 },
  { id: 'r2', name: 'b', kind: 'audio', real: true, start: 16, len: 16, pos: 384000, lenS: 384000, offS: 0, gainDb: 0 } ] }];
HX.mcp.regions.T9 = [
  { regionId: 'r1', sourceFiles: ['/s/a%L.wav', '/s/a%R.wav'], sourceStartSamples: 48000 },
  { regionId: 'r2', sourceFiles: ['/s/b.wav'], sourceStartSamples: 0 } ];
const first = HX.aiArranger.buildRequest();
HX.aiArranger.open();
await new Promise((r) => setTimeout(r, 30));
const req = HX.aiArranger.buildRequest();
console.log(JSON.stringify({ firstWhy: first.why || null, sources: req.params.sources, lookups: calls.filter((c) => c.tool === 'track_get_regions' || c.tool === 'region_get_info').length }));
""")
        self.assertIsNotNone(out["firstWhy"])
        self.assertEqual(out["lookups"], 1)
        a, b = out["sources"]
        self.assertEqual(a["path"], "/s/a%L.wav")
        self.assertEqual(a["paths"], ["/s/a%L.wav", "/s/a%R.wav"])
        self.assertAlmostEqual(a["source_offset_s"], 1.0)
        self.assertEqual(b["path"], "/s/b.wav")
        self.assertNotIn("paths", b)
        self.assertEqual(b["position_s"], 8.0)

    def test_undoing_keep_puts_the_variant_files_back_and_follows_the_new_ids(self):
        out = self.run_node(r"""
apiState = { models: modelsReady, jobs: [] };
const job = doneJob('j8');
await HX.aiArranger.landJob(job);
apiState.jobs = [job];
await HX.aiArranger.refresh();
// after a reload the tracks are the engine's: no file path on them any more
HX.S.session.tracks.forEach((t) => { if (t.aiJob) { delete t.aiJob; delete t.aiPath; t.real = true; } });
const keep = HX.S.session.tracks.find((t) => t.name === 'Bass (AI 2)');
let rmOp = null;
const realCommit = HX.commit;
HX.commit = async (label, ops) => { rmOp = ops[0]; return realCommit(label, ops); };
await HX.aiArranger.keepVariant(job, keep.id);
calls.length = 0;
// undo: the handler gets the "before" value back
const hd = HX.opHandlers.aiArrangerTracks;
hd.apply(rmOp, rmOp.before); await hd.send(rmOp, rmOp.before);
const rec = JSON.parse(store['hx.aiArranger.landed./songs/Song']).j8;
console.log(JSON.stringify({ imports: calls.filter((c) => c.tool === 'session_import_audio').map((c) => c.args.paths[0] + '@' + c.args.position_samples),
  recIds: rec.tracks.map((e) => e.id), live: HX.S.session.tracks.map((t) => String(t.id)) }));
""")
        self.assertEqual(out["imports"], ["/songs/Song/AI Parts/b1.wav@192000"])
        for i in out["recIds"]:
            self.assertIn(i, out["live"])


if __name__ == "__main__":
    unittest.main()
