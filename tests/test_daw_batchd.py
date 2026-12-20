"""Batch D DAW view controls (js/batchd.js and daw.py):
- Click and count-in (transport_set_click, transport_set_count_in, transport_get_state) + per-session click restore
- Piano roll note add (midi_note_edit with add list) and preview (midi_note_preview, at most once per click)
- Audio region reverse (region_reverse) and slip (region_slip) in the region menu
- Session templates: Save as template (session_save_template) and New from template (session_list_templates + --template)
- All controls hidden on an older engine (0.2.0) that does not list the tools."""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

DAW = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"

STANDINS = r"""
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
function El(tag) {
  this.tagName = tag; this.kids = []; this.attrs = {}; this.dataset = {}; this.ev = {}; this.textContent = '';
  this.value = ''; this.disabled = false; this.hidden = false; this.checked = false; this.style = {};
  var cls = {};
  this.classList = { add: function (n) { cls[n] = 1; }, toggle: function (n, on) { if (on) cls[n] = 1; else delete cls[n]; },
    contains: function (n) { return !!cls[n]; } };
}
El.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v); };
El.prototype.getAttribute = function (k) { return this.attrs[k]; };
El.prototype.append = function () {
  for (var i = 0; i < arguments.length; i++) {
    var k = arguments[i];
    if (Array.isArray(k)) { for (var j = 0; j < k.length; j++) this.append(k[j]); continue; }
    if (k == null) continue;
    this.kids.push(k);
    if (this.tagName === 'select' && this.kids.length === 1 && k.attrs) this.value = k.attrs.value;
  }
};
El.prototype.addEventListener = function (n, f) { this.ev[n] = f; };
El.prototype.remove = function () { this.removed = true; };
El.prototype.contains = function () { return false; };
var BODY = new El('body');
var BY_ID = {};
var document = {
  body: BODY,
  createElement: function (t) { return new El(t); },
  createTextNode: function (s) { return { nodeType: 3, text: s }; },
  addEventListener: function () {},
};
var CALLS = [];
var HX = window.HX = {
  S: { session: { name: 'Song', tempo: 120, sampleRate: 48000 } },
  T: { metro: false },
  mcp: {
    connected: false,
    tools: [],
    call: function (name, args) { CALLS.push([name, args]); return Promise.resolve({}); },
  },
  api: { inApp: true },
  commits: [],
  guarded: [],
  $: function (sel) { return BY_ID[sel] || null; },
  emit: function () {},
  log: function () {},
  toast: function () {},
  guardedPost: function (url, body) { HX.guarded.push([url, body]); return Promise.resolve({ connected: true }); },
  splitNewPath: function (s) { var i = s.lastIndexOf('/'); return i < 0 ? { folder: '.', name: s } : { folder: s.slice(0, i), name: s.slice(i + 1) }; },
};
HX.h = function (sel, attrs) {
  var m = sel.match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i), el = document.createElement((m && m[1]) || 'div');
  el.nodeType = 1;
  if (m && m[2]) m[2].replace(/([.#])([\w-]+)/g, function (_, t, n) { if (t === '.') el.classList.add(n); else el.id = n; });
  for (var k in (attrs || {})) {
    var v = attrs[k]; if (v == null || v === false) continue;
    if (k === 'text') el.textContent = v;
    else if (k === 'onclick') el.ev.click = v;
    else if (k === 'style') el.style = v;
    else el.setAttribute(k, v);
  }
  var kids = Array.prototype.slice.call(arguments, 2);
  for (var i = 0; i < kids.length; i++) el.append(kids[i]);
  return el;
};
var CLIPS = {};
HX.findClip = function (id) { return CLIPS[id] ? { clip: CLIPS[id], track: { id: 't1', clips: [CLIPS[id]] } } : null; };
HX.commit = function (label, ops) {
  HX.commits.push({ label: label, ops: ops.map(function (o) { return { param: o.param, key: o.key, before: o.before, after: o.after }; }) });
  ops.forEach(function (o) { HX.opHandlers[o.param].apply(o, o.after); });
};
"""

ALL_TOOLS = [
    "transport_set_click", "transport_set_count_in",
    "midi_note_edit", "midi_note_preview",
    "region_reverse", "region_slip",
    "session_save_template", "session_list_templates",
]


def run_js(case, body):
    from tests import _jscheck
    cmd = _jscheck.need_runner(case)
    src = STANDINS + (DAW / "js" / "batchd.js").read_text(encoding="utf-8") + "\n" + body
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class BatchDControls(unittest.TestCase):
    def test_old_engine_hides_all_controls(self):
        r = run_js(self, r"""
BY_ID['#btnMetro'] = new El('button');
BY_ID['#btnClickOpts'] = new El('button');
BY_ID['#countInSel'] = new El('select');
HX.mcp.connected = true;
HX.mcp.tools = ['transport_play', 'transport_get_state', 'midi_note_edit'];
HX.batchd.mountTransport();
var midiRoll = HX.batchd.midiRoll({ id: 't1', name: 'Keys' }, { id: 'm1', kind: 'midi', notes: [] });
var menu = HX.batchd.regionMenu({}, { id: 't1', clips: [] }, { id: 'r1', name: 'Vox', kind: 'audio' });
var menuLabels = menu.kids.map(function (b) { return b.kids[0]; });
var tplBtns = HX.batchd.templateButtons(null, null, null);
print(JSON.stringify({
  metroHidden: BY_ID['#btnMetro'].hidden,
  clickOptsHidden: BY_ID['#btnClickOpts'].hidden,
  countInHidden: BY_ID['#countInSel'].hidden,
  midiRoll: midiRoll,
  menuLabels: menuLabels,
  tplCount: tplBtns.length,
}));
""")
        self.assertFalse(r["metroHidden"])                      # the metronome button stays: the app's own click
        self.assertTrue(r["clickOptsHidden"])
        self.assertTrue(r["countInHidden"])
        self.assertIsNone(r["midiRoll"])
        self.assertNotIn("Reverse region", r["menuLabels"])
        self.assertNotIn("Slip audio…", r["menuLabels"])
        self.assertEqual(r["tplCount"], 0)

    def test_new_engine_click_and_count_in_payloads(self):
        r = run_js(self, f"""
BY_ID['#btnMetro'] = new El('button');
BY_ID['#btnClickOpts'] = new El('button');
BY_ID['#countInSel'] = new El('select');
HX.mcp.connected = true;
HX.mcp.tools = {json.dumps(ALL_TOOLS)};
HX.batchd.mountTransport();
HX.batchd.applyTransportState({{ clickEnabled: true, clickGainDb: -6, clickRecordOnly: true, clickEmphasis: false, countInBars: 2 }});
HX.batchd.setClick({{ enabled: false, gain_db: -12, record_only: false, emphasis: true }}).then(function () {{
  return HX.batchd.setCountIn(4);
}}).then(function () {{
  print(JSON.stringify({{
    metroHidden: BY_ID['#btnMetro'].hidden,
    clickOptsHidden: BY_ID['#btnClickOpts'].hidden,
    countInHidden: BY_ID['#countInSel'].hidden,
    countInValue: BY_ID['#countInSel'].value,
    calls: CALLS,
  }}));
}});
""")
        self.assertFalse(r["metroHidden"])
        self.assertFalse(r["clickOptsHidden"])
        self.assertFalse(r["countInHidden"])
        self.assertEqual(r["countInValue"], "4")
        self.assertEqual(r["calls"], [
            ["transport_set_click", {"enabled": False, "gain_db": -12, "record_only": False, "emphasis": True}],
            ["transport_set_count_in", {"bars": 4}],
        ])

    def test_midi_add_and_preview_once_per_click(self):
        r = run_js(self, f"""
HX.mcp.connected = true;
HX.mcp.tools = {json.dumps(ALL_TOOLS)};
var t = {{ id: 't1', name: 'Keys' }};
var c = {{ id: 'm1', name: 'Chords', kind: 'midi', real: true, notes: [] }};
var roll = HX.batchd.midiRoll(t, c);
var firstKey = roll.kids[0].kids[0];
firstKey.ev.click();
CLIPS.m1 = c;
HX.batchd.addNote(t, c, {{ note: 60, startBeats: 1, lengthBeats: 0.5, velocity: 96, channel: 1 }}).then(function () {{
  var op = HX.commits[0].ops[0], hd = HX.opHandlers.midiNoteAdd;
  var sent = hd.call(op, op.after), back = hd.call(op, op.before);
  var after = c.notes.length;
  hd.apply(op, op.before);              /* the demo's undo: the note goes again */
  var undone = c.notes.length;
  hd.done(op, op.after); hd.done(op, op.after);   /* the engine's redo, read back twice: still one note */
  print(JSON.stringify({{ calls: CALLS, commits: HX.commits.length, param: op.param, undo: hd.undo, sent: sent, back: back,
    after: after, undone: undone, redone: c.notes.length }}));
}});
""")
        self.assertEqual(r["commits"], 1)                       # one history entry per add (the app's undo reaches it)
        self.assertEqual(r["param"], "midiNoteAdd")
        self.assertEqual(r["undo"], "edit midi notes")         # the engine's undo name for midi_note_edit
        self.assertEqual(r["sent"], {"tool": "midi_note_edit", "args":
            {"regionId": "m1", "add": [{"note": 60, "velocity": 96, "channel": 1, "startBeats": 1, "lengthBeats": 0.5}]}})
        self.assertIsNone(r["back"])
        self.assertEqual((r["after"], r["undone"], r["redone"]), (1, 0, 1))
        self.assertEqual(r["calls"][0][0], "midi_note_preview")
        self.assertEqual(r["calls"][0][1]["track_id"], "t1")
        self.assertEqual(r["calls"][0][1]["note"], 72)
        self.assertEqual(r["calls"][1][0], "midi_note_preview")
        self.assertEqual(r["calls"][1][1]["note"], 60)
        self.assertEqual(len(r["calls"]), 2)                    # the edit itself goes through the history (HX.commit)

    def test_region_reverse_and_slip_payloads(self):
        r = run_js(self, f"""
HX.mcp.connected = true;
HX.mcp.tools = {json.dumps(ALL_TOOLS)};
var t = {{ id: 't1', clips: [] }};
var c = CLIPS.r1 = {{ id: 'r1', name: 'Vox', kind: 'audio', real: true }};
t.clips.push(c);
var menu = HX.batchd.regionMenu({{}}, t, c);
var labels = menu.kids.map(function (b) {{ return b.kids[0]; }});
HX.batchd.reverseRegion(t, c);
HX.batchd.slipRegion(t, c, 12000);
var revCall = HX.opHandlers.regionReverse.call({{ key: 'r1' }}, true);
var slipCall = HX.opHandlers.regionSlip.call({{ key: 'r1' }}, 12000);
var sop = HX.commits[1].ops[0];
var slipUndo = HX.opHandlers.regionSlip.call(sop, sop.before), slipRedo = HX.opHandlers.regionSlip.call(sop, sop.after);
HX.batchd.slipRegion(t, c, -2000);
print(JSON.stringify({{ labels: labels, revCall: revCall, slipCall: slipCall, commits: HX.commits.length,
  slipUndo: slipUndo.args.delta_samples, slipRedo: slipRedo.args.delta_samples, second: HX.commits[2].ops[0], slip: c.slipSamples }}));
""")
        self.assertEqual((r["slipUndo"], r["slipRedo"]), (-12000, 12000))   # re-sending a value moves back or forth
        self.assertEqual((r["second"]["before"], r["second"]["after"], r["slip"]), (12000, 10000, 10000))
        self.assertIn("Reverse region", r["labels"])
        self.assertIn("Slip audio…", r["labels"])
        self.assertEqual(r["revCall"], {"tool": "region_reverse", "args": {"region_id": "r1"}})
        self.assertEqual(r["slipCall"], {"tool": "region_slip", "args": {"region_id": "r1", "delta_samples": 12000}})
        self.assertEqual(r["commits"], 3)

    def test_slip_typed_later_sends_a_negative_delta(self):
        # region_slip adds delta_samples to the region's start in its source: a positive delta plays the audio
        # EARLIER. The rows and the menu take beats with positive = later, so 0.25 beats later (48 kHz, 120 BPM) is -6000.
        r = run_js(self, f"""
HX.mcp.connected = true;
HX.mcp.tools = {json.dumps(ALL_TOOLS)};
var prompt = function () {{ return '-0.5'; }};
var t = {{ id: 't1', clips: [] }};
var c = CLIPS.r1 = {{ id: 'r1', name: 'Vox', kind: 'audio', real: true }};
t.clips.push(c);
var rows = HX.batchd.regionRows(t, c);
var slipCell = rows[3], beats = slipCell.kids[0], go = slipCell.kids[1];
beats.value = '0.25';
go.ev.click();
var first = HX.commits[0].ops[0];
var menu = HX.batchd.regionMenu({{}}, t, c);
var item = menu.kids.filter(function (b) {{ return b.kids[0] === 'Slip audio\u2026'; }})[0];
Promise.resolve(item.ev.click()).then(function () {{
  var second = HX.commits[1].ops[0];
  print(JSON.stringify({{ first: [first.before, first.after], second: [second.before, second.after],
    call: HX.opHandlers.regionSlip.call(first, first.after).args.delta_samples }}));
}});
""")
        self.assertEqual(r["first"], [0, -6000])
        self.assertEqual(r["call"], -6000)
        self.assertEqual(r["second"], [-6000, 6000])           # 0.5 beats earlier from there: +12000

    def test_templates_calls(self):
        r = run_js(self, f"""
HX.mcp.connected = true;
HX.mcp.tools = {json.dumps(ALL_TOOLS)};
var btns = HX.batchd.templateButtons(null, null, null);
Promise.all([
  HX.batchd.saveTemplate('Band', '4-piece'),
  HX.batchd.listTemplates(),
  HX.batchd.newFromTemplate('/tmp/songs', 'NewSong', 'Band'),
]).then(function () {{
  print(JSON.stringify({{ btnLabels: btns.map(function (b) {{ return b.kids[0]; }}), calls: CALLS, guarded: HX.guarded }}));
}});
""")
        self.assertEqual(r["btnLabels"], ["Save as template", "New from template"])
        self.assertEqual(r["calls"], [
            ["session_save_template", {"name": "Band", "description": "4-piece"}],
            ["session_list_templates", {}],
        ])
        self.assertEqual(r["guarded"], [["/api/daw/new", {"folder": "/tmp/songs", "name": "NewSong", "template": "Band"}]])


class ClickPersistenceAndTemplateBackend(unittest.TestCase):
    def test_click_persisted_and_resent_on_open_not_count_in(self):
        with tempfile.TemporaryDirectory() as td:
            sess_dir = Path(td) / "Song"
            sess_dir.mkdir()
            sess_file = sess_dir / "Song.ardour"
            sess_file.write_text("<Session/>", encoding="utf-8")

            eng = daw.Engine()
            eng.session = str(sess_file)
            payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": "transport_set_click", "arguments": {"enabled": True, "gain_db": -6.0, "record_only": True, "emphasis": False}}}
            eng._remember_click(payload, b'{"jsonrpc":"2.0","id":1,"result":{"structuredContent":{"clickEnabled":true}}}')
            saved = daw.click_read(sess_dir)
            self.assertEqual(saved, {"enabled": True, "gain_db": -6.0, "record_only": True, "emphasis": False})
            self.assertNotIn("count_in", saved)
            self.assertNotIn("countInBars", saved)

            sent = []
            with mock.patch.object(eng, "connected", return_value=True), \
                 mock.patch.object(eng, "tools", return_value=[{"name": "transport_set_click"}]), \
                 mock.patch.object(eng, "call", side_effect=lambda m, p=None: sent.append((m, p))):
                self.assertTrue(eng.restore_click())
            self.assertEqual(sent, [("tools/call", {"name": "transport_set_click", "arguments": saved})])

            # Old engine (no transport_set_click): nothing sent
            sent.clear()
            with mock.patch.object(eng, "connected", return_value=True), \
                 mock.patch.object(eng, "tools", return_value=[{"name": "transport_play"}]), \
                 mock.patch.object(eng, "call", side_effect=lambda m, p=None: sent.append((m, p))):
                self.assertFalse(eng.restore_click())
            self.assertEqual(sent, [])

    def test_read_only_tools_include_batchd_reads(self):
        self.assertIn("transport_set_click", daw.READ_ONLY_TOOLS)
        self.assertIn("midi_note_preview", daw.READ_ONLY_TOOLS)
        self.assertIn("session_list_templates", daw.READ_ONLY_TOOLS)
        self.assertIn("session_save_template", daw.READ_ONLY_TOOLS)   # a template is written elsewhere: the session stays saved
        self.assertNotIn("transport_set_count_in", daw.READ_ONLY_TOOLS)


class Wiring(unittest.TestCase):
    def test_transport_keeps_the_count_in_batchd_set_on_hx_t(self):
        """batchd.js loads before transport.js: transport.js must extend HX.T, not replace it, or Settings → Count-In
        reads a different object than the one the toolbar and the engine's state write (it showed Off at 1 bar)."""
        html = (DAW / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index("js/batchd.js"), html.index("js/transport.js"))
        tr = (DAW / "js" / "transport.js").read_text(encoding="utf-8")
        self.assertIn("HX.T = Object.assign(HX.T || {},", tr)
        res = subprocess.run(["node", "-e", """
            global.window = global; global.performance = { now: () => 0 };
            global.HX = { T: { countInBars: 1, clickGainDb: -3 } };
            const kept = HX.T;
            try { eval(require('fs').readFileSync(process.argv[1], 'utf8')); } catch (e) {}
            console.log(JSON.stringify({ same: HX.T === kept, ci: HX.T.countInBars, playing: HX.T.playing }));
        """, str(DAW / "js" / "transport.js")], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out, {"same": True, "ci": 1, "playing": False})

    def test_hooks_and_hygiene(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        scripts = re.findall(r'<script src="(js/[^"]+)"', html)
        self.assertIn("js/batchd.js", scripts)
        self.assertLess(scripts.index("js/batchd.js"), scripts.index("js/app.js"))
        self.assertIn('id="btnClickOpts"', html)
        self.assertIn('id="topCountIn"', html)
        js = (DAW / "js" / "batchd.js").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", js)
        self.assertNotIn("Ardo" + "ur", js)
        self.assertIsNone(re.search(r"""['"<]\s*\w*\s+on[a-z]+=["']""", js))


if __name__ == "__main__":
    unittest.main()
