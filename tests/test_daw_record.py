"""Tests for HypnoMix Studio Record mode (hypnomix/app/daw/js/record.js + mock.js + wiki)."""
import json
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW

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
    proc = subprocess.run(["node", "-e", harness], capture_output=True, text=True, check=True)
    return json.loads(proc.stdout.strip())


class TestRecordMode(unittest.TestCase):
    def test_setup_from_inputs_and_arm_monitor(self):
        out = run_node_record(r"""
            const inputs = await HX.record.openInputs();
            const before = HX.S.session.tracks.length;
            const res = await HX.record.createFromInputs([inputs[0], inputs[1]]);
            const after = HX.S.session.tracks.length;
            const t = HX.track(res.created[0].id);
            await HX.record.setMonitoring(t.id, 'in');
            HX.edit({ trackId: t.id, param: 'arm' }, false);
            console.log(JSON.stringify({
                inputCount: inputs.length,
                createdCount: res.created.length,
                before, after,
                monitor: t.monitor,
                arm: t.arm,
            }));
        """)
        self.assertGreaterEqual(out["inputCount"], 2)
        self.assertEqual(out["createdCount"], 2)
        self.assertEqual(out["after"], out["before"] + 2)
        self.assertEqual(out["monitor"], "in")
        self.assertFalse(out["arm"])

    def test_clock_modes_and_disk_time(self):
        out = run_node_record(r"""
            const R = HX.record;
            const freeSec = R.freeDiskSeconds(48000 * 3 * 2 * 3600, 2, 48000);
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

    def test_virtual_soundcheck_saves_and_restores_modes(self):
        out = run_node_record(r"""
            const t1 = HX.S.session.tracks[0];
            const t2 = HX.S.session.tracks[1];
            t1.arm = true; t1.monitor = 'in';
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
        self.assertEqual(out["after"]["m1"], "in")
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

    def test_virtual_soundcheck_refuses_while_record_is_on(self):
        out = run_node_record(r"""
            const t1 = HX.S.session.tracks[0];
            t1.arm = true; t1.monitor = 'in';
            HX.T.rec = true;
            const r = await HX.record.toggleVirtualSoundcheck();
            console.log(JSON.stringify({ r, on: HX.record.vscOn, m1: t1.monitor, playing: HX.T.playing }));
        """)
        self.assertFalse(out["r"])
        self.assertFalse(out["on"])
        self.assertEqual(out["m1"], "in")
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
