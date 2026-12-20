"""Tests for HypnoMix Studio Record mode (hypnomix/app/daw/js/record.js + mock.js + wiki)."""
import json
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)
REPO = ROOT.parents[2]


def run_node_record(script_body: str) -> dict:
    """Execute mock.js and record.js inside a minimal Node DOM/HX harness and return JSON result."""
    harness = r"""
const fs = require('fs');
const path = require('path');

function makeEl(tag, cls) {
  const el = {
    tagName: tag.toUpperCase(),
    className: cls || '',
    children: [],
    style: { setProperty() {} },
    dataset: {},
    attrs: {},
    textContent: '',
    value: '',
    checked: false,
    clientWidth: 0,
    clientHeight: 0,
    classList: {
      _s: new Set((cls || '').split(/\s+/).filter(Boolean)),
      add(c) { this._s.add(c); },
      remove(c) { this._s.delete(c); },
      toggle(c, f) { if (f === undefined) { this._s.has(c) ? this._s.delete(c) : this._s.add(c); } else if (f) this._s.add(c); else this._s.delete(c); },
      contains(c) { return this._s.has(c); },
    },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k]; },
    append(...kids) {
      for (const k of kids) {
        if (k == null || k === false) continue;
        if (Array.isArray(k)) this.append(...k);
        else if (typeof k === 'string') this.children.push({ textContent: k });
        else this.children.push(k);
      }
    },
    set innerHTML(v) { this.children = []; },
    get innerHTML() { return ''; },
  };
  return el;
}

const listeners = {};
const frameFns = [];
const logs = [];
const posts = [];
const located = [];
const played = [];
let stopped = 0;

global.performance = { now: () => 1000 };
global.window = global;
global.HX = {
  S: { session: null, ui: { view: 'record' } },
  T: { playing: false, rec: false },
  mcp: { connected: false, has: () => false },
  api: {
    inApp: true,
    async get(u) { if (u === '/api/diskcare/state') return { free: 10 * 1e9 }; return {}; },
    async post(u, b) { posts.push({ u, b }); return { job: 'j1' }; },
  },
  h(sel, attrs, ...kids) {
    const parts = sel.split('.');
    const el = makeEl(parts[0] || 'div', parts.slice(1).join(' '));
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
        else if (k.startsWith('on') && typeof v === 'function') el[k] = v;
        else if (k === 'checked') el.checked = !!v;
        else if (k === 'value') el.value = v;
        else el.setAttribute(k, v);
      }
    }
    el.append(...kids);
    return el;
  },
  $: () => makeEl('section'),
  on(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
  emit(ev, a) { (listeners[ev] || []).forEach((fn) => fn(a)); },
  onFrame(fn) { frameFns.push(fn); },
  hash(s) { let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0; return Math.abs(h); },
  rng(seed) { let s = seed || 1; return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; }; },
  pos: () => 4,
  beatsToSec: (b) => b * 0.5,
  bbtStr: (b) => (Math.floor(b / 4) + 1) + '. ' + ((b % 4) + 1) + '. 1',
  timeStr: (s) => '0:' + String(Math.floor(s)).padStart(2, '0') + '.000',
  log(src, txt) { logs.push({ src, txt }); },
  toast() {},
  setView(v) { HX.S.ui.view = v; },
  locate(b) { located.push(b); },
  play(b) { HX.T.playing = true; played.push(b); HX.emit('transport'); },
  stop() { HX.T.playing = false; stopped++; HX.emit('transport'); },
  allTracks: () => (HX.S.session ? [...HX.S.session.tracks, ...HX.S.session.returns, HX.S.session.master].filter(Boolean) : []),
  track: (id) => HX.allTracks().find((t) => t.id === id),
  edit(op, val) {
    const t = HX.track(op.trackId);
    if (t && op.param === 'arm') { t.arm = val; HX.emit('param', op); }
  },
};

const dawJs = """ + json.dumps(str(ROOT / "js")) + r""";
eval(fs.readFileSync(path.join(dawJs, 'mock.js'), 'utf8'));
eval(fs.readFileSync(path.join(dawJs, 'record.js'), 'utf8'));

HX.S.session = HX.makeMockSession();
HX.mountRecord();

(async () => {
""" + script_body + r"""
})().catch((e) => { console.error(e); process.exit(1); });
"""
    proc = subprocess.run(["node", "-e", harness], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(120))
    return json.loads(proc.stdout.strip())


class TestRecordMode(unittest.TestCase):
    def test_setup_from_inputs_and_arm_monitor(self):
        out = run_node_record(r"""
            const inputs = await HX.record.openInputs();
            const before = HX.S.session.tracks.length;
            const res = await HX.record.createFromInputs([inputs[0], inputs[1]]);
            const after = HX.S.session.tracks.length;
            const t = HX.track(res.trackIds[0]);
            await HX.record.setMonitoring(t.id, 'input');
            HX.edit({ trackId: t.id, param: 'arm' }, false);
            console.log(JSON.stringify({
                inputCount: inputs.length,
                createdCount: res.trackIds.length,
                firstInput: inputs[0],
                before, after,
                monitor: t.monitor,
                arm: t.arm,
            }));
        """)
        self.assertGreaterEqual(out["inputCount"], 2)
        self.assertEqual(out["createdCount"], 2)
        self.assertEqual(out["after"], out["before"] + 2)
        self.assertEqual(out["monitor"], "input")
        self.assertEqual(out["firstInput"], {"id": "system:capture_1", "name": "Input 1"})
        self.assertFalse(out["arm"])

    def test_clock_modes_and_disk_time(self):
        out = run_node_record(r"""
            const R = HX.record;
            const freeSec = R.freeDiskSeconds(48000 * 4 * 2 * 3600, 2, 48000);
            const fmt1 = R.fmtDuration(freeSec);
            const fmt2 = R.fmtDuration(125);
            R.clockMode = 'time';
            const mode = R.clockMode;
            console.log(JSON.stringify({ freeSec, fmt1, fmt2, mode }));
        """)
        self.assertEqual(out["freeSec"], 3600)
        self.assertEqual(out["fmt1"], "1h 00m")
        self.assertEqual(out["fmt2"], "02:05")
        self.assertEqual(out["mode"], "time")

    def test_meter_bridge_clip_latch(self):
        out = run_node_record(r"""
            const t = HX.S.session.tracks[0];
            t.arm = true;
            HX.record.render();
            t.meter.pk = 0.2;
            t.meter.clip = true;
            frameFns.forEach((fn) => fn(4, 0.016, 1000));
            const latched = !!HX.record.clipLatch[t.id];
            // Signal drops back down, clip stays latched until clicked
            t.meter.pk = -18;
            t.meter.clip = false;
            frameFns.forEach((fn) => fn(4, 0.016, 1016));
            const stillLatched = !!HX.record.clipLatch[t.id];
            HX.record.clearClip(t.id);
            const afterClear = !!HX.record.clipLatch[t.id];
            console.log(JSON.stringify({ latched, stillLatched, afterClear }));
        """)
        self.assertTrue(out["latched"])
        self.assertTrue(out["stillLatched"])
        self.assertFalse(out["afterClear"])

    def test_soundcheck_advice(self):
        out = run_node_record(r"""
            const R = HX.record;
            console.log(JSON.stringify({
                clip: R.soundcheckAdvice({ peak: -0.2, clips: 3, floor: -80 }),
                hot: R.soundcheckAdvice({ peak: -2.5, clips: 0, floor: -80 }),
                good: R.soundcheckAdvice({ peak: -10.0, clips: 0, floor: -80 }),
                low: R.soundcheckAdvice({ peak: -20.0, clips: 0, floor: -80 }),
                quiet: R.soundcheckAdvice({ peak: -30.0, clips: 0, floor: -80 }),
                noisy: R.soundcheckAdvice({ peak: -12.0, clips: 0, floor: -42 }),
                silent: R.soundcheckAdvice({ peak: -120.0, clips: 0, floor: -120 }),
                none: R.soundcheckAdvice({ peak: -Infinity, clips: 0 }),
            }));
        """)
        self.assertIn("TOO HOT", out["clip"])
        self.assertIn("down about", out["clip"])
        self.assertIn("Hot", out["hot"])
        self.assertIn("Good level", out["good"])
        self.assertIn("A bit low", out["low"])
        self.assertIn("up about 10 dB", out["low"])
        self.assertIn("Too quiet", out["quiet"])
        self.assertIn("up about 20 dB", out["quiet"])
        self.assertIn("Noisy", out["noisy"])
        for k in ("silent", "none"):                                   # no signal is not "turn the gain up 110 dB"
            self.assertIn("No signal", out[k] or "")
            self.assertNotIn("gain up about", out[k] or "")

    def test_arm_buttons_are_named_and_the_note_states_the_real_format(self):
        out = run_node_record(r"""
            let root = null;
            HX.$ = () => (root = makeEl('section'));
            HX.mountRecord();
            const all = [];
            const walk = (n) => { if (!n) return; all.push(n); (n.children || []).forEach(walk); };
            walk(root);
            const arms = all.filter((n) => n.attrs && n.attrs['aria-pressed'] !== undefined && n.classList && n.classList.contains('r'));
            const note = all.find((n) => n.classList && n.classList.contains('rec-defaults'));
            const text = (n) => (n.textContent || '') + (n.children || []).map(text).join('');
            console.log(JSON.stringify({
              names: arms.map((b) => b.attrs['aria-label'] || ''),
              n: HX.S.session.tracks.length,
              note: note ? text(note) : '',
            }));
        """)
        self.assertEqual(len(out["names"]), out["n"])
        for name in out["names"]:
            self.assertTrue(name.startswith("Arm "), name)
        self.assertNotIn("24-bit", out["note"])                      # an engine without the tool: Settings are not applied
        self.assertIn("need HypnoMix Studio engine 0.5.0", out["note"])

    def test_the_note_states_the_format_the_engine_records(self):
        out = run_node_record(r"""
            HX.mcp.connected = true;
            HX.mcp.tools = (HX.mcp.tools || []).concat(['session_set_record_format']);
            HX.mcp.has = (n) => HX.mcp.tools.includes(n);
            const cases = [
              { file_type: 'flac', bit_depth: 24, create_fades: true },
              { file_type: 'flac', bit_depth: 32, create_fades: true },
              { file_type: 'aiff', bit_depth: 16, create_fades: false },
              { file_type: 'wav', bit_depth: 32 },
            ];
            const texts = cases.map((c) => {
              HX.settings = { get: (sec, k) => (sec === 'record_warp_launch' ? c[k] : undefined) };
              return HX.record.recordFormatText();
            });
            console.log(JSON.stringify(texts));
        """)
        self.assertIn("24-bit FLAC", out[0])
        self.assertIn("with short fades", out[0])
        self.assertIn("24-bit FLAC (FLAC has no 32-bit float)", out[1])
        self.assertIn("with short fades", out[1])
        self.assertIn("16-bit AIFF, with no fades", out[2])
        self.assertIn("32-bit float WAV", out[3])

    def test_settings_record_tab_offers_wav_aiff_flac_and_notes_32bit_flac(self):
        from tests.test_daw_settings import _HARNESS, JS_DIR, _run_node
        res = _run_node(
            _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR)))
            + r"""
            (async () => {
              HX.mcp.connected = true;
              HX.mcp.tools = ['session_set_record_format'];
              const origPost = HX.api.post;
              const posted = [];
              const curRwl = { file_type: 'wav', bit_depth: 24, create_fades: true };
              HX.api.post = async (url, body) => {
                if (url === '/api/daw/audio') {
                  posted.push(body);
                  Object.assign(curRwl, body.record_warp_launch || {});
                  const rf = curRwl.file_type === 'flac' && Number(curRwl.bit_depth) === 32
                    ? { fileType: 'flac', bitDepth: 24, createFades: true, note: 'FLAC has no 32-bit float; recording 24-bit FLAC' }
                    : { fileType: curRwl.file_type, bitDepth: Number(curRwl.bit_depth), createFades: true };
                  return { ok: true, settings: { record_warp_launch: Object.assign({}, curRwl) }, record_format: rf };
                }
                return origPost(url, body);
              };
              const seenToasts = [];
              HX.toast = (msg) => seenToasts.push(String(msg));
              HX.settings.open();
              await new Promise((r) => setTimeout(r, 10));
              HX.settings.setTab('record');
              await new Promise((r) => setTimeout(r, 5));
              const seg = HX.$('#settingsOverlay').querySelector('[aria-label="Recording File Type"]');
              const buttons = seg ? seg.querySelectorAll('button') : [];
              const labels = buttons.map((b) => b.textContent);
              const flacBtn = buttons.find((b) => b.textContent === 'FLAC');
              if (flacBtn) flacBtn.click();
              await new Promise((r) => setTimeout(r, 10));
              const bdSeg = HX.$('#settingsOverlay').querySelector('[aria-label="Bit Depth"]');
              const bd32 = bdSeg ? bdSeg.querySelectorAll('button').find((b) => b.textContent === '32-bit float') : null;
              if (bd32) bd32.click();
              await new Promise((r) => setTimeout(r, 10));
              const bodyText = HX.$('#settingsOverlay').querySelector('.st-body').textContent;
              const srch = HX.$('#stSearch');
              srch.value = 'flac'; srch.dispatch('input');
              const flacSearchText = HX.$('#settingsOverlay').querySelector('.st-body').textContent;
              HX.settings.close();
              console.log(JSON.stringify({ labels, posted, bodyText, flacSearchText, seenToasts }));
            })();
            """
        )
        self.assertEqual(res["labels"], ["WAV", "AIFF", "FLAC"])
        self.assertTrue(any((p.get("record_warp_launch") or {}).get("file_type") == "flac" for p in res["posted"]))
        self.assertIn("FLAC has no 32-bit float", res["bodyText"])
        self.assertIn("24-bit FLAC", res["bodyText"])
        self.assertIn("File Type", res["flacSearchText"])
        self.assertTrue(any("24-bit FLAC" in t for t in res["seenToasts"]))

    def test_virtual_soundcheck_saves_and_restores_modes(self):
        out = run_node_record(r"""
            const t1 = HX.S.session.tracks[0];
            const t2 = HX.S.session.tracks[1];
            t1.arm = true; t1.monitor = 'input';
            t2.arm = true; t2.monitor = 'auto';
            await HX.record.toggleVirtualSoundcheck();
            const during = { on: HX.record.vscOn, m1: t1.monitor, m2: t2.monitor, playing: HX.T.playing, located };
            await HX.record.toggleVirtualSoundcheck();
            const after = { on: HX.record.vscOn, m1: t1.monitor, m2: t2.monitor, playing: HX.T.playing };
            console.log(JSON.stringify({ during, after }));
        """)
        self.assertTrue(out["during"]["on"])
        self.assertEqual(out["during"]["m1"], "disk")
        self.assertEqual(out["during"]["m2"], "disk")
        self.assertTrue(out["during"]["playing"])
        self.assertEqual(out["during"]["located"], [0])
        self.assertFalse(out["after"]["on"])
        self.assertEqual(out["after"]["m1"], "input")
        self.assertEqual(out["after"]["m2"], "auto")
        self.assertFalse(out["after"]["playing"])

    def test_scan_offer_on_stop_after_recording(self):
        out = run_node_record(r"""
            const asked = [];
            HX.runScan = (skipAsk) => { asked.push(skipAsk === undefined ? 'ask' : skipAsk); HX.setView('review'); };
            HX.T.rec = true;
            HX.play(0);
            const duringOffer = HX.record.scanOffer;
            HX.stop();
            const afterStopOffer = HX.record.scanOffer;
            await HX.record.startScan();
            console.log(JSON.stringify({
                duringOffer,
                afterStopOffer,
                afterScanOffer: HX.record.scanOffer,
                posts,
                asked,
                view: HX.S.ui.view,
            }));
        """)
        self.assertFalse(out["duringOffer"])
        self.assertTrue(out["afterStopOffer"])
        self.assertFalse(out["afterScanOffer"])
        # the Review view's own scan, which asks "Save and scan?" first: nothing is posted (or saved) from here
        self.assertEqual(out["asked"], ["ask"])
        self.assertEqual(out["posts"], [])
        self.assertEqual(out["view"], "review")

    def test_a_real_session_never_gets_the_demo_inputs_or_tracks(self):
        out = run_node_record(r"""
            const n = HX.S.session.tracks.length;
            HX.mcp = { connected: true, has: () => false, call: async () => { throw new Error('not reached'); } };
            let err = '';
            try { await HX.record.openInputs(); } catch (e) { err = e.message; }
            let err2 = '';
            try { await HX.record.createFromInputs([{ id: 'in:1', name: 'Input 1' }]); } catch (e) { err2 = e.message; }
            console.log(JSON.stringify({ err, err2, inputs: HX.record.inputs.length, added: HX.S.session.tracks.length - n }));
        """)
        self.assertIn("io_list_hardware", out["err"])
        self.assertIn("tracks_from_inputs", out["err2"])
        self.assertEqual(out["inputs"], 0)
        self.assertEqual(out["added"], 0)

    def test_io_controls_gated_on_the_engine_tools_list(self):
        out = run_node_record(r"""
            const demo = HX.record.ioReady('io_list_hardware', 'tracks_from_inputs', 'track_set_monitoring');
            HX.mcp = { connected: true, tools: ['track_list'], has: (n) => ['track_list'].includes(n), call: async () => ({}) };
            const old = HX.record.ioReady('io_list_hardware', 'tracks_from_inputs');
            HX.mcp.has = () => true;
            const fresh = HX.record.ioReady('io_list_hardware', 'tracks_from_inputs', 'track_set_monitoring');
            console.log(JSON.stringify({ demo, old, fresh }));
        """)
        self.assertEqual(out, {"demo": True, "old": False, "fresh": True})
        src = (ROOT / "js" / "record.js").read_text(encoding="utf-8")
        self.assertIn("disabled: !R.ioReady('io_list_hardware', 'tracks_from_inputs')", src)
        self.assertIn("disabled: !R.ioReady('track_set_monitoring')", src)

    def test_engine_calls_use_the_engine_argument_shapes(self):
        """With an engine connected: the args are exactly the engine's (libs/surfaces/mcp_http io routing tools)."""
        out = run_node_record(r"""
            const calls = [];
            HX.mcp = { connected: true, has: () => true, call: async (name, args) => {
                calls.push({ name, args });
                if (name === 'io_list_hardware') return { backend: 'Dummy', direction: 'input', ports: [
                    { port: 'Dummy:in 1', pretty_name: 'Mic 1', channel: 0 }, { port: 'Dummy:in 2', pretty_name: '', channel: 1 }] };
                if (name === 'tracks_from_inputs') return { trackIds: ['101', '102'], tracks: [] };
                if (name === 'track_set_monitoring') return { trackId: args.track_id, monitoring: args.mode };
                throw new Error('unexpected ' + name);
            } };
            let reloaded = 0;
            const commits = [];
            HX.loadFromEngine = async () => {
                reloaded++;
                const base = HX.S.session.tracks[0];
                HX.S.session.tracks.push(Object.assign({}, base, { id: '101', name: 'Mic 1', arm: false, monitor: 'input', meter: Object.assign({}, base.meter) }));
                HX.S.session.tracks.push(Object.assign({}, base, { id: '102', name: 'Input 2', arm: false, monitor: 'auto', meter: Object.assign({}, base.meter) }));
            };
            HX.commit = async (label, ops) => { commits.push({ label, n: ops.length }); ops.forEach((o) => { HX.track(o.trackId).arm = o.after; }); };
            const inputs = await HX.record.openInputs();
            await HX.record.createFromInputs(inputs);
            await HX.record.toggleVirtualSoundcheck();
            await HX.record.toggleVirtualSoundcheck();
            console.log(JSON.stringify({ inputs, calls, reloaded, commits, m101: HX.track('101').monitor }));
        """)
        self.assertEqual(out["inputs"], [{"id": "Dummy:in 1", "name": "Mic 1"}, {"id": "Dummy:in 2", "name": "Dummy:in 2"}])
        self.assertEqual(out["calls"][0], {"name": "io_list_hardware", "args": {"direction": "input"}})
        self.assertEqual(out["calls"][1], {"name": "tracks_from_inputs", "args": {"ports": ["Dummy:in 1", "Dummy:in 2"]}})
        self.assertEqual(out["reloaded"], 1)
        self.assertEqual(out["commits"], [{"label": "Arm 2 new track(s)", "n": 2}])   # one undo step for the arming
        mon = [c["args"] for c in out["calls"][2:]]
        self.assertEqual(mon, [{"track_id": "101", "mode": "disk"}, {"track_id": "102", "mode": "disk"},
                               {"track_id": "101", "mode": "input"}, {"track_id": "102", "mode": "auto"}])
        self.assertEqual(out["m101"], "input")

    def test_virtual_soundcheck_refuses_while_record_is_on(self):
        out = run_node_record(r"""
            const t1 = HX.S.session.tracks[0];
            t1.arm = true; t1.monitor = 'input';
            HX.T.rec = true;
            const r = await HX.record.toggleVirtualSoundcheck();
            console.log(JSON.stringify({ r, on: HX.record.vscOn, m1: t1.monitor, playing: HX.T.playing }));
        """)
        self.assertFalse(out["r"])
        self.assertFalse(out["on"])
        self.assertEqual(out["m1"], "input")
        self.assertFalse(out["playing"])

    def test_html_css_and_wiki_wired(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        css = (ROOT / "css/app.css").read_text(encoding="utf-8")
        self.assertIn('data-view="record"', html)
        self.assertIn('id="viewRecord"', html)
        self.assertIn('js/record.js', html)
        self.assertIn('.app[data-view="record"] .view-record', css)
        wiki_art = REPO / "hypnomix/app/wiki/articles/31-record.html"
        self.assertTrue(wiki_art.exists())
        self.assertIn("title: Record mode", wiki_art.read_text(encoding="utf-8"))
        features = (REPO / "hypnomix/app/wiki/articles/26-features.html").read_text(encoding="utf-8")
        self.assertIn("Record mode", features)


if __name__ == "__main__":
    unittest.main()
