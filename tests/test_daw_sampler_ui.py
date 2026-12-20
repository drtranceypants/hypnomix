"""HypnoMix Simpler / Sampler device panel (js/sampler_ui.js), the Browser and mock entries, the descriptions and the
peaks route (daw_sounds.peaks). The JS runs under node with a fake page."""
import json
import math
import re
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

from hypnomix.app import daw as DW
from hypnomix.app import daw_plugins, daw_sounds
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

DAW = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"

STANDINS = r"""
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
var requestAnimationFrame;                      // not defined: the panel draws at once
function El(tag) {
  this.tagName = tag; this.kids = []; this.attrs = {}; this.ev = {}; this.textContent = '';
  this.style = {}; var cls = {};
  this.classList = { add: function (n) { cls[n] = 1; }, remove: function (n) { delete cls[n]; },
    toggle: function (n, on) { if (on) cls[n] = 1; else delete cls[n]; }, contains: function (n) { return !!cls[n]; } };
}
El.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v); };
El.prototype.getBoundingClientRect = function () { return { left: 0, top: 0, width: 360, height: 84 }; };
El.prototype.append = function () {
  for (var i = 0; i < arguments.length; i++) { var k = arguments[i]; if (k == null) continue; this.kids.push(k); }
};
El.prototype.prepend = function (k) { this.kids.unshift(k); };
El.prototype.addEventListener = function (n, f) { this.ev[n] = f; };
El.prototype.getContext = function () {
  return new Proxy({}, { get: function (_, k) { return function () {}; }, set: function () { return true; } });
};
var CALLS = [], LIVE = [], COMMITS = [], EDITS = [], POSTS = [], TOASTS = [];
var HX = window.HX = {
  mcp: { connected: true, call: function (name, args) {
    CALLS.push([name, args]);
    if (name === 'plugin_get_files') return Promise.resolve({ files: HX._files || [] });
    return Promise.resolve({ ok: true });
  } },
  api: { inApp: true, post: function (url, body) {
    POSTS.push([url, body]);
    if (url === '/api/daw/sounds/peaks') return Promise.resolve({ peaks: [[-0.5, 0.5], [-1, 1]], seconds: 2 });
    if (url === '/api/daw/sounds/place') return Promise.resolve({ path: '/made/by/place.wav' });
    return Promise.resolve({});
  } },
  live: function (op, v) { LIVE.push([op, v]); op._p.v = v; },
  commit: function (label, ops) { COMMITS.push([label, ops]); },
  edit: function (op, v, label) { EDITS.push([op, v, label]); },
  log: function () {}, toast: function (m) { TOASTS.push(m); },
  track: function () { return null; }, dragging: false, S: { session: { tempo: 120, sampleRate: 48000 } },
};
HX.h = function (sel, attrs) {
  var m = sel.match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i), el = new El((m && m[1]) || 'div');
  for (var k in (attrs || {})) { var v = attrs[k]; if (v == null || v === false) continue; el.setAttribute(k, v); if (k === 'style') el.style = v; }
  for (var i = 2; i < arguments.length; i++) {
    var c = arguments[i]; if (c == null) continue;
    if (typeof c === 'string') el.textContent += c; else el.kids.push(c);
  }
  return el;
};
function findAll(root, pred, out) {
  out = out || []; if (!root || typeof root !== 'object') return out;
  if (pred(root)) out.push(root);
  (root.kids || []).forEach(function (k) { findAll(k, pred, out); });
  return out;
}
var PNAMES = [['Mode', 0, 0, 2], ['Start', 0.1, 0, 1], ['End', 0.9, 0, 1], ['Loop', 0, 0, 1], ['Slice Count', 4, 2, 64], ['Slice Base Note', 36, 0, 127]];
function mkDev(name, real, over) {
  var d = { name: name, real: real, index: 2, params: PNAMES.map(function (q, i) { return { n: q[0], v: q[1], min: q[2], max: q[3], realIndex: i }; }) };
  Object.keys(over || {}).forEach(function (k) { d.params.forEach(function (p) { if (p.n === k) p.v = over[k]; }); });
  var t = { id: 'trk1', name: 'Keys', real: real, kind: 'midi', devices: [d] };
  HX.track = function () { return t; };
  d.params.forEach(function (p) { Object.defineProperty(p, '_x', { value: 1, enumerable: false }); });
  return { t: t, d: d };
}
var sleep = function () { return new Promise(function (r) { setTimeout(r, 5); }); };
"""


def run_js(case, body):
    from tests import _jscheck
    cmd = _jscheck.need_runner(case)
    src = STANDINS + (DAW / "js" / "sampler_ui.js").read_text(encoding="utf-8") + "\n(async function(){\n" + body + "\n})().catch(function(e){ console.log('ERR ' + e.stack); process.exit(1); });"
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class SamplerPanelTests(unittest.TestCase):
    def test_wiring(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index('src="js/sampler_ui.js"'), html.index('src="js/devices.js"'))
        dev = (DAW / "js" / "devices.js").read_text(encoding="utf-8")
        self.assertIn("HX.samplerUI.decorate(t, d, body)", dev)

    def test_only_simpler_and_sampler_are_decorated(self):
        r = run_js(self, r"""
var out = {};
['ACE EQ', 'HypnoMix Filter', 'Sampler Pro'].forEach(function (n) {
  var m = mkDev(n, true), body = new El('div');
  out[n] = [HX.samplerUI.decorate(m.t, m.d, body), body.kids.length];
});
var a = mkDev('HypnoMix Simpler', true), ba = new El('div'), b = mkDev('HypnoMix Sampler', true), bb = new El('div');
HX.samplerUI.decorate(a.t, a.d, ba); HX.samplerUI.decorate(b.t, b.d, bb);
console.log(JSON.stringify({ out: out, simpler: ba.kids.length, sampler: bb.kids.length,
  simplerModes: findAll(ba, function (e) { return e.tagName === 'button'; }).length,
  samplerButtons: findAll(bb, function (e) { return e.tagName === 'button'; }).length }));
""")
        for n in ("ACE EQ", "HypnoMix Filter", "Sampler Pro"):
            self.assertEqual(r["out"][n], [None, 0])
        self.assertEqual((r["simpler"], r["sampler"]), (1, 1))
        self.assertEqual(r["simplerModes"], 4)            # Load sample + Classic, One-Shot, Slice
        self.assertEqual(r["samplerButtons"], 1)          # Load sample only: the Sampler has no mode

    def test_slice_lines_follow_slice_count_between_start_and_end(self):
        r = run_js(self, r"""
var res = {};
[[3, 2], [8, 2], [16, 2], [8, 0], [8, 1]].forEach(function (c) {
  var m = mkDev('HypnoMix Simpler', true, { 'Slice Count': c[0], Mode: c[1], Start: 0.2, End: 0.6 });
  var L = HX.samplerUI.layout(m.d);
  res[c.join('/')] = [L.slices.length, L.slices[0], L.slices[L.slices.length - 1], L.mode];
});
console.log(JSON.stringify(res));
""")
        self.assertEqual(r["3/2"][0], 3)
        self.assertEqual(r["8/2"][0], 8)
        self.assertEqual(r["16/2"][0], 16)
        self.assertAlmostEqual(r["8/2"][1], 0.2)
        self.assertAlmostEqual(r["8/2"][2], 0.2 + 0.4 * 7 / 8)
        self.assertEqual(r["8/0"][0], 0)                  # Classic: no slice lines
        self.assertEqual(r["8/1"][0], 0)                  # One-Shot: none either

    def test_loop_shows_only_in_classic(self):
        r = run_js(self, r"""
var f = function (o) { return HX.samplerUI.layout(mkDev('HypnoMix Simpler', true, o).d).loop; };
var s = HX.samplerUI.layout(mkDev('HypnoMix Sampler', true, { Loop: 1 }).d).loop;
console.log(JSON.stringify([f({ Loop: 1, Mode: 0 }), f({ Loop: 1, Mode: 1 }), f({ Loop: 0, Mode: 0 }), s]));
""")
        self.assertEqual(r, [True, False, False, True])

    def test_load_sample_calls_plugin_set_file(self):
        r = run_js(self, r"""
var res = {};
for (const name of ['HypnoMix Simpler', 'HypnoMix Sampler']) {
  CALLS.length = 0; POSTS.length = 0;
  var m = mkDev(name, true), body = new El('div');
  HX.pickPath = function () { return Promise.resolve('/Users/x/kick.wav'); };
  var wrap = HX.samplerUI.decorate(m.t, m.d, body);
  await sleep();
  CALLS.length = 0; POSTS.length = 0;
  var btn = findAll(wrap, function (e) { return e.tagName === 'button' && e.textContent === 'Load sample'; })[0];
  await btn.ev.click();
  await sleep();
  res[name] = { calls: CALLS.slice(), posts: POSTS.slice(), path: m.d.samplePath };
}
console.log(JSON.stringify(res));
""")
        for name, uri in (("HypnoMix Simpler", "urn:hypnomix:simpler:sample"), ("HypnoMix Sampler", "urn:hypnomix:sampler:sample")):
            self.assertEqual(r[name]["calls"], [["plugin_set_file", {"id": "trk1", "pluginIndex": 2, "property": uri, "path": "/Users/x/kick.wav"}]])
            self.assertEqual(r[name]["posts"], [["/api/daw/sounds/peaks", {"path": "/Users/x/kick.wav", "width": 360}]])
            self.assertEqual(r[name]["path"], "/Users/x/kick.wav")

    def test_opening_reads_the_sample_and_changes_nothing(self):
        r = run_js(self, r"""
HX._files = [{ uri: 'urn:hypnomix:simpler:sample', label: 'Sample', writable: true, value: '/s/loop.wav' }];
var m = mkDev('HypnoMix Simpler', true), body = new El('div');
var wrap = HX.samplerUI.decorate(m.t, m.d, body);
await sleep();
var name = findAll(wrap, function (e) { return e.tagName === 'span'; })[0].textContent;
console.log(JSON.stringify({ calls: CALLS, posts: POSTS, name: name, path: m.d.samplePath, commits: COMMITS.length }));
""")
        self.assertEqual(r["calls"], [["plugin_get_files", {"id": "trk1", "pluginIndex": 2}]])
        self.assertEqual(r["posts"][0][0], "/api/daw/sounds/peaks")
        self.assertEqual((r["name"], r["path"], r["commits"]), ("loop.wav", "/s/loop.wav", 0))

    def test_reads_do_not_mark_unsaved_but_loading_does(self):
        js = (DAW / "js" / "mcp.js").read_text(encoding="utf-8")
        reads = re.compile(re.search(r"const READS = /(.*)/;", js).group(1))
        self.assertTrue(reads.search("plugin_get_files"))
        self.assertFalse(reads.search("plugin_set_file"))

    def test_drag_start_marker_is_one_commit(self):
        r = run_js(self, r"""
var m = mkDev('HypnoMix Simpler', true), body = new El('div');
var wrap = HX.samplerUI.decorate(m.t, m.d, body);
await sleep();
var cv = findAll(wrap, function (e) { return e.tagName === 'canvas'; })[0];
var start = m.d.params[1];
HX.live = function (op, v) { LIVE.push([op, v]); start.v = v; };
cv.ev.pointerdown({ clientX: 36, pointerId: 1, preventDefault: function () {} });   // 0.1 of 360
cv.ev.pointermove({ clientX: 72 });
cv.ev.pointermove({ clientX: 108 });
cv.ev.pointerup({});
console.log(JSON.stringify({ live: LIVE.length, commits: COMMITS, dragging: HX.dragging }));
""")
        self.assertEqual(r["live"], 2)
        self.assertEqual(len(r["commits"]), 1)
        ops = r["commits"][0][1]
        self.assertEqual(len(ops), 1)
        self.assertEqual((ops[0]["param"], ops[0]["key"], ops[0]["pluginIndex"]), ("devParam", [0, 1], 2))
        self.assertAlmostEqual(ops[0]["before"], 0.1)
        self.assertAlmostEqual(ops[0]["after"], 0.3)
        self.assertFalse(r["dragging"])

    def test_drag_far_from_a_marker_does_nothing_and_markers_cannot_cross(self):
        r = run_js(self, r"""
var m = mkDev('HypnoMix Simpler', true), body = new El('div');
var wrap = HX.samplerUI.decorate(m.t, m.d, body);
var cv = findAll(wrap, function (e) { return e.tagName === 'canvas'; })[0];
cv.ev.pointerdown({ clientX: 180, pointerId: 1 });                 // the middle: no marker there
cv.ev.pointerup({});
var none = COMMITS.length;
var end = m.d.params[2];
HX.live = function (op, v) { LIVE.push([op, v]); end.v = v; };
cv.ev.pointerdown({ clientX: 324, pointerId: 1, preventDefault: function () {} });  // the End marker (0.9)
cv.ev.pointermove({ clientX: 0 });                                  // dragged past Start
cv.ev.pointerup({});
console.log(JSON.stringify({ none: none, after: COMMITS[0][1][0].after }));
""")
        self.assertEqual(r["none"], 0)
        self.assertGreater(r["after"], 0.1)

    def test_mode_selector_edits_the_mode_param(self):
        r = run_js(self, r"""
var m = mkDev('HypnoMix Simpler', true), body = new El('div');
var wrap = HX.samplerUI.decorate(m.t, m.d, body);
var b = findAll(wrap, function (e) { return e.tagName === 'button' && e.textContent === 'Slice'; })[0];
b.ev.click();
console.log(JSON.stringify({ edits: EDITS.map(function (e) { return [e[0].key, e[0].pluginIndex, e[1]]; }) }));
""")
        self.assertEqual(r["edits"], [[[0, 0], 2, 2]])

    def test_demo_mode_stores_the_path_on_the_device(self):
        r = run_js(self, r"""
HX.mcp.connected = false; HX.api.inApp = false;
var m = mkDev('HypnoMix Simpler', false), body = new El('div');
HX.pickPath = function () { return Promise.resolve('/demo/pad.wav'); };
var wrap = HX.samplerUI.decorate(m.t, m.d, body);
await sleep();
await findAll(wrap, function (e) { return e.textContent === 'Load sample'; })[0].ev.click();
await sleep();
console.log(JSON.stringify({ calls: CALLS, posts: POSTS, path: m.d.samplePath, toasts: TOASTS }));
""")
        self.assertEqual((r["calls"], r["posts"], r["path"], r["toasts"]), ([], [], "/demo/pad.wav", []))

    def test_drop_from_the_browser_goes_through_place(self):
        r = run_js(self, r"""
HX.browserDropFile = function (dt) { return dt.item || null; };
var m = mkDev('HypnoMix Simpler', true), body = new El('div');
var wrap = HX.samplerUI.decorate(m.t, m.d, body);
await sleep(); CALLS.length = 0; POSTS.length = 0;
await wrap.ev.drop({ preventDefault: function () {}, dataTransfer: { item: { id: 'gen:hit:clean:snare', name: 'Snare' }, files: [] } });
await sleep();
console.log(JSON.stringify({ calls: CALLS, posts: POSTS.map(function (p) { return p[0]; }), place: POSTS[0][1] }));
""")
        self.assertEqual(r["posts"][0], "/api/daw/sounds/place")
        self.assertEqual(r["place"]["id"], "gen:hit:clean:snare")
        self.assertEqual(r["calls"][0], ["plugin_set_file", {"id": "trk1", "pluginIndex": 2, "property": "urn:hypnomix:simpler:sample", "path": "/made/by/place.wav"}])

    def test_drop_of_a_desktop_file(self):
        r = run_js(self, r"""
var m = mkDev('HypnoMix Sampler', true), body = new El('div');
var wrap = HX.samplerUI.decorate(m.t, m.d, body);
await sleep(); CALLS.length = 0;
await wrap.ev.drop({ preventDefault: function () {}, dataTransfer: { files: [{ path: '/Users/x/pad.flac' }] } });
await sleep();
console.log(JSON.stringify(CALLS[0]));
""")
        self.assertEqual(r[1]["path"], "/Users/x/pad.flac")
        self.assertEqual(r[1]["property"], "urn:hypnomix:sampler:sample")

    def test_drop_decodes_windows_posix_and_unc_file_uris(self):
        r = run_js(self, r"""
var m = mkDev('HypnoMix Simpler', true), body = new El('div');
var wrap = HX.samplerUI.decorate(m.t, m.d, body);
await sleep();
var cases = [
  ['winUpper', 'text/uri-list', 'file:///C:/foo/bar.wav'],
  ['winLowerSpaces', 'text/uri-list', 'file:///c:/my%20sounds/kick%2001.wav'],
  ['winLocalhost', 'text/uri-list', 'file://localhost/C:/Samples/Pad%20One.wav'],
  ['winEncodedColon', 'text/uri-list', 'file:///C%3A/foo/bar%202.wav'],
  ['posix', 'text/uri-list', 'file:///Users/x/foo%20bar.wav'],
  ['posixLocalhost', 'text/uri-list', 'file://localhost/Users/x/foo.wav'],
  ['uncUri', 'text/uri-list', 'file://nas/shared%20audio/loop%201.wav'],
  ['badPercent', 'text/uri-list', 'file:///C:/100%real%20mix.wav'],
  ['plainUnc', 'text/plain', '\\\\nas\\shared\\snare.wav'],
  ['plainWin', 'text/plain', 'C:\\foo\\bar.wav'],
];
var out = {};
for (const [k, mime, val] of cases) {
  CALLS.length = 0;
  await wrap.ev.drop({
    preventDefault: function () {},
    dataTransfer: { files: [], getData: function (t) { return t === mime ? val : ''; } },
  });
  await sleep();
  out[k] = CALLS[0] && CALLS[0][1] && CALLS[0][1].path;
}
console.log(JSON.stringify(out));
""")
        self.assertEqual(r["winUpper"], "C:/foo/bar.wav")
        self.assertEqual(r["winLowerSpaces"], "c:/my sounds/kick 01.wav")
        self.assertEqual(r["winLocalhost"], "C:/Samples/Pad One.wav")
        self.assertEqual(r["winEncodedColon"], "C:/foo/bar 2.wav")
        self.assertEqual(r["posix"], "/Users/x/foo bar.wav")
        self.assertEqual(r["posixLocalhost"], "/Users/x/foo.wav")
        self.assertEqual(r["uncUri"], "//nas/shared audio/loop 1.wav")
        self.assertEqual(r["badPercent"], "C:/100%real mix.wav")
        self.assertEqual(r["plainUnc"], "\\\\nas\\shared\\snare.wav")
        self.assertEqual(r["plainWin"], "C:\\foo\\bar.wav")

    def test_sm06_active_mode_button_has_distinct_styling(self):
        """SM-06: Active Simpler mode button (.on / aria-pressed=true) gets distinct accent styling."""
        r = run_js(self, r"""
var m = mkDev('HypnoMix Simpler', true), body = new El('div');
var wrap = HX.samplerUI.decorate(m.t, m.d, body);
var btns = findAll(wrap, function (e) { return e.tagName === 'button' && e.textContent !== 'Load sample'; });
var initial = btns.map(function (b) {
  return { text: b.textContent, on: b.classList.contains('on'), pressed: b.attrs['aria-pressed'], bg: b.style.background, color: b.style.color };
});
/* Switch mode to Slice (2) */
HX.edit = function (op, v) { m.d.params[0].v = v; };
btns[2].ev.click();
var afterSlice = btns.map(function (b) {
  return { text: b.textContent, on: b.classList.contains('on'), pressed: b.attrs['aria-pressed'], bg: b.style.background, color: b.style.color };
});
console.log(JSON.stringify({ initial: initial, afterSlice: afterSlice }));
""")
        self.assertTrue(r["initial"][0]["on"])
        self.assertEqual(r["initial"][0]["pressed"], "true")
        self.assertFalse(r["initial"][1]["on"])
        self.assertNotEqual(r["initial"][0]["bg"], r["initial"][1]["bg"])
        self.assertNotEqual(r["initial"][0]["color"], r["initial"][1]["color"])
        self.assertFalse(r["afterSlice"][0]["on"])
        self.assertTrue(r["afterSlice"][2]["on"])
        self.assertEqual(r["afterSlice"][2]["pressed"], "true")
        self.assertNotEqual(r["afterSlice"][2]["bg"], r["afterSlice"][0]["bg"])

    def test_sm07_responsive_layout_and_marker_drag_when_narrow(self):
        """SM-07: wrap minWidth=0, cv width=100%/maxWidth=360px, loadBtn flexShrink=0, and responsive marker drag."""
        r = run_js(self, r"""
var m = mkDev('HypnoMix Simpler', true), body = new El('div');
var wrap = HX.samplerUI.decorate(m.t, m.d, body);
var cv = findAll(wrap, function (e) { return e.tagName === 'canvas'; })[0];
var loadBtn = findAll(wrap, function (e) { return e.tagName === 'button' && e.textContent === 'Load sample'; })[0];
/* Simulate narrow container (width=200 instead of 360) and drag End marker from 0.9 (180px) to right edge (200px) */
cv.getBoundingClientRect = function () { return { left: 0, top: 0, width: 200, height: 84 }; };
var endP = m.d.params[2];
HX.live = function (op, v) { LIVE.push([op, v]); endP.v = v; };
cv.ev.pointerdown({ clientX: 180, pointerId: 1, preventDefault: function () {} });
cv.ev.pointermove({ clientX: 200 });
cv.ev.pointerup({});
console.log(JSON.stringify({
  wrapMinWidth: wrap.style.minWidth,
  cvWidth: cv.style.width,
  cvMaxWidth: cv.style.maxWidth,
  loadBtnShrink: loadBtn.style.flexShrink,
  endAfter: COMMITS[0][1][0].after,
}));
""")
        self.assertEqual(r["wrapMinWidth"], "0")
        self.assertEqual(r["cvWidth"], "100%")
        self.assertEqual(r["cvMaxWidth"], "360px")
        self.assertEqual(r["loadBtnShrink"], "0")
        self.assertAlmostEqual(r["endAfter"], 1.0, places=4)


class CatalogTests(unittest.TestCase):
    def test_browser_and_mock_list_both_instruments(self):
        foss = (DAW / "js" / "foss_catalog.js").read_text(encoding="utf-8")
        mock = (DAW / "js" / "mock.js").read_text(encoding="utf-8")
        live = (DAW / "js" / "live.js").read_text(encoding="utf-8")
        for name, uri in (("HypnoMix Simpler", "urn:hypnomix:simpler"), ("HypnoMix Sampler", "urn:hypnomix:sampler")):
            m = re.search(r"\{ name: '%s'[^\n]*" % name, foss)
            self.assertTrue(m, name)
            self.assertIn("type: 'Built-in'", m.group(0))
            self.assertIn("pluginId: 'lv2:%s'" % uri, m.group(0))
            self.assertIn("pluginName: '%s'" % name, m.group(0))
            self.assertRegex(mock, r"pluginId: 'lv2:%s'[^\n]*name: '%s'[^\n]*isInstrument: true" % (uri, name))
        self.assertIn("isHx(p) && !p.isInstrument", live)       # listed under Instruments, not HypnoMix Tools
        # the foss catalogue's instruments sit in the inst list
        inst = foss[foss.index("    inst: ["):foss.index("    afx: [")]
        self.assertIn("HypnoMix Simpler", inst)
        self.assertIn("HypnoMix Sampler", inst)

    def test_descriptions(self):
        self.assertEqual(daw_plugins.STOCK["HypnoMix Simpler"], "one-sample instrument")
        self.assertEqual(daw_plugins.STOCK["HypnoMix Sampler"], "MPE multi-sampler")
        self.assertIn("pitch bend only", daw_plugins.MPE_NOTES["HypnoMix Simpler"])
        self.assertNotIn("pressure ->", daw_plugins.MPE_NOTES["HypnoMix Simpler"])
        self.assertIn("pressure", daw_plugins.MPE_NOTES["HypnoMix Sampler"])


class PeaksRouteTests(unittest.TestCase):
    def _wav(self, d, name="t.wav", n=4800, rate=48000):
        f = Path(d) / name
        with wave.open(str(f), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
            w.writeframes(b"".join(int(16000 * math.sin(i / 20)).to_bytes(2, "little", signed=True) for i in range(n)))
        return f

    def test_outline_of_a_file(self):
        with tempfile.TemporaryDirectory() as d:
            f = self._wav(d)
            r = DW.handle_post("/api/daw/sounds/peaks", {"path": str(f), "width": 100})
            self.assertEqual(r[0], 200)
            out = r[1]
            self.assertEqual(len(out["peaks"]), 100)
            self.assertEqual((out["name"], out["rate"], out["channels"]), ("t.wav", 48000, 1))
            self.assertAlmostEqual(out["seconds"], 0.1, places=3)
            lo, hi = out["peaks"][0]
            self.assertLessEqual(lo, hi)
            self.assertTrue(all(-1 <= a <= b <= 1 for a, b in out["peaks"]))
            self.assertGreater(max(b for _, b in out["peaks"]), 0.4)

    def test_width_is_limited(self):
        with tempfile.TemporaryDirectory() as d:
            f = self._wav(d)
            self.assertEqual(len(daw_sounds.peaks(str(f), 5)["peaks"]), daw_sounds.PEAKS_WIDTH[0])
            self.assertEqual(len(daw_sounds.peaks(str(f), 10 ** 6)["peaks"]), daw_sounds.PEAKS_WIDTH[1])

    def test_bad_paths_are_refused(self):
        with tempfile.TemporaryDirectory() as d:
            txt = Path(d) / "notes.txt"
            txt.write_text("hi", encoding="utf-8")
            for p in ("", None, "relative/a.wav", str(Path(d) / "missing.wav"), str(txt), d, "/etc/passwd", "a\x00.wav"):
                code, body = DW.handle_post("/api/daw/sounds/peaks", {"path": p})
                self.assertEqual(code, 400, p)
                self.assertIn("error", body)
            # a file with an audio name that is not audio
            fake = Path(d) / "fake.wav"
            fake.write_bytes(b"not audio at all")
            code, body = DW.handle_post("/api/daw/sounds/peaks", {"path": str(fake)})
            self.assertEqual(code, 400)


if __name__ == "__main__":
    unittest.main()
