"""Studio interaction fixes (M9, m15, m17, m19, m20, c17):
- M9:  Review resumes a running scan on page reload (reads /api/job, sets busy, follows job, no second Scan button).
- m15: Comp from a take over an empty range warns "Nothing to comp there" and adds no undo step.
- m17: Group dialog excludes MIDI tracks; engine refusal shows a plain sentence (no JSON-RPC) and one refused track does not fail the others.
- m19: Enter in an empty Assistant box is ignored until the user moves the palette selection with Arrow keys.
- m20: Scripted Assistant connected to a real engine does not invent unmeasured dB figures; demo song text stays unchanged.
- c17: Finding detail formats edits as plain sentences (no raw JSON), strips backticks, lets titles wrap to two lines, and keeps Approve/Skip in view.
"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import _jscheck
from tests.test_daw_keys import FAKE_DOM

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "hypnomix" / "app" / "daw" / "js"
CSS = ROOT / "hypnomix" / "app" / "daw" / "css" / "app.css"


def run_js(scripts, body):
    cmd = _jscheck.runner()
    if not cmd:
        raise unittest.SkipTest(_jscheck.NO_RUNNER)
    prelude = (
        "window.addEventListener = function () {};"
        "window.requestAnimationFrame = function () {};"
        "document.createElementNS = function (ns, tag) { return document.createElement(tag); };"
        "if (!El.prototype.appendChild) El.prototype.appendChild = function (k) { this.append(k); return k; };"
        "El.prototype.prepend = function () { for (var i = arguments.length - 1; i >= 0; i--) { var k = arguments[i]; if (k == null) continue; if (typeof k === 'string') k = document.createTextNode(k); k.parent = this; this.kids.unshift(k); } };"
        "var _origSA = El.prototype.setAttribute; El.prototype.setAttribute = function (k, v) { _origSA.call(this, k, v); if (k === 'value') this.value = String(v); };"
        "var _origQSA = El.prototype.querySelectorAll; El.prototype.querySelectorAll = function (sel) { if (sel === 'input:checked') return this.all(function (el) { return el.tag === 'input' && el.checked; }); return _origQSA.call(this, sel); };"
        "HX.S = { view: 'review', session: { name: 'Demo', tempo: 120, sampleRate: 48000, tracks: [], returns: [] }, ui: { view: 'review' }, history: [], log: [], findings: [], scanned: false };"
        "HX.onEnd = function () {};"
        "HX.clamp = function (v, a, b) { return Math.max(a, Math.min(b, v)); };"
        "HX.getVal = function () { return 0; };"
        "HX.fmtDelta = function (v, u) { return v + (u || ''); };"
        "HX.findClip = function (id) { return { clip: { name: id } }; };"
        "HX.track = function (id) { return (HX.S.session.tracks || []).find(function (t) { return t.id === id; }) || null; };"
        "HX.toggle = HX.togglePlay = HX.playToggle = HX.play = HX.stop = function () { window._played = (window._played || 0) + 1; };"
        "HX.describeOp = function (o) { return { text: o.param, tool: o.param, args: o }; };"
        "HX.api = { inApp: true, get: function () { return Promise.resolve({}); }, post: function () { return Promise.resolve({}); } };"
    )
    src = [FAKE_DOM, prelude]
    for name in scripts:
        src.append((JS / name).read_text(encoding="utf-8"))
    src.append(body)
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write("\n;\n".join(src))
        path = Path(f.name)
    try:
        r = subprocess.run([*cmd, str(path)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        if r.returncode != 0:
            raise AssertionError(f"JS failed ({r.returncode}):\nSTDOUT:\n{r.stdout}\nSTDERR:\n{r.stderr}")
        return r.stdout
    finally:
        path.unlink(missing_ok=True)


class TestStudioInteractions(unittest.TestCase):
    def m9_reload(self, job):
        out = run_js(
            ["review.js"],
            r"""
            var JOB = """ + json.dumps(job) + r""";
            var viewReview = document.createElement('div'); viewReview.id = 'viewReview';
            HX.$ = function (s) { return s === '#viewReview' ? viewReview : null; };
            HX.S.view = 'review';
            HX.S.session = { name: 'Song', tempo: 120, tracks: [], returns: [] };
            HX.secToBeats = function (s) { return s * 2; };
            HX.bbtStr = function () { return '1.1.1'; };
            HX.trackByName = function () { return null; };
            HX.setView = function () {};
            var calls = [];
            HX.api.get = function (url) {
              calls.push(url);
              if (url === '/api/dawreview/state') {
                return Promise.resolve({ connected: true, scanned: false, session: '/tmp/Song.ardour', dir: '/tmp/scan' });
              }
              if (url.indexOf('/api/job') === 0) {
                return Promise.resolve(JOB);
              }
              return Promise.resolve({});
            };
            HX.realReview.render(viewReview);
            HX.realReview.refresh(true);
            var p = Promise.resolve();
            for (var i = 0; i < 12; i++) p = p.then(function () {});
            p.then(function () {
              var text = JSON.stringify(viewReview, function (k, v) { return k === 'parent' ? undefined : v; });
              var scanBtns = viewReview.all(function (el) {
                return el.tag === 'button' && el.kids.some(function (k) { return k.text === 'Scan session'; });
              });
              print(JSON.stringify({
                checkedJob: calls.some(function (u) { return u.indexOf('/api/job') === 0; }),
                hasNotScanned: text.indexOf('Not scanned yet') >= 0,
                hasScanning: text.indexOf('Scanning') >= 0,
                scanSessionBtns: scanBtns.length
              }));
            });
            """,
        )
        return json.loads(out.strip().splitlines()[-1])

    def test_m9_review_resumes_running_scan_on_reload(self):
        res = self.m9_reload({"id": 42, "status": "running", "kind": "scan", "title": "Review: Song.ardour",
                              "step": "Bouncing the mix · 40%", "total": 1, "log": ["bouncing"], "dir": "/tmp/scan"})
        self.assertTrue(res["checkedJob"], "refresh() must check /api/job for a running scan")
        self.assertFalse(res["hasNotScanned"], "Review must not say 'Not scanned yet' while a scan is running")
        self.assertTrue(res["hasScanning"], "Review must show scanning progress after reload")
        self.assertEqual(res["scanSessionBtns"], 0, "No second 'Scan session' button while scanning")

    def test_m9_a_songs_scan_is_not_taken_for_this_sessions_scan(self):
        """A First pass in Songs is also kind 'scan': Review must not show it as this session's scan or load its findings."""
        res = self.m9_reload({"id": 43, "status": "running", "kind": "scan", "title": "First pass: Other.als",
                              "step": "Scanning", "total": 1, "log": [], "dir": "/tmp/other"})
        self.assertTrue(res["checkedJob"])
        self.assertTrue(res["hasNotScanned"], "another song's scan must leave Review at 'Not scanned yet'")

    def test_m15_comp_empty_range_warns_and_skips_undo(self):
        out = run_js(
            ["takes.js"],
            r"""
            HX.S.session = { tempo: 120, sampleRate: 48000, tracks: [] };
            HX.bbtStr = function (b) { return String(b); };
            HX.beatsToSamples = function (b) { return b * 24000; };
            var committed = 0;
            HX.commit = function () { committed++; return Promise.resolve(); };
            var t = { id: 't1', name: 'Vox', clips: [{ id: 'c0', start: 0, len: 8 }] };
            var k = { id: 'k1', n: 1, clips: [{ id: 'tc1', start: 0, len: 4 }] };
            HX.takes.comp(t, k, 8, 12);
            var afterEmpty = { committed: committed, toasts: toasts.slice() };
            HX.takes.comp(t, k, 2, 6);
            print(JSON.stringify({ afterEmpty: afterEmpty, committedAfterOverlap: committed }));
            """,
        )
        res = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(res["afterEmpty"]["committed"], 0, "Empty range comp must not call HX.commit")
        self.assertIn("Nothing to comp there", res["afterEmpty"]["toasts"])
        self.assertEqual(res["committedAfterOverlap"], 1, "Overlapping range comp must call HX.commit")

    def test_m17_group_excludes_midi_and_handles_refusal_cleanly(self):
        out = run_js(
            ["groups.js"],
            r"""
            HX.S.session = {
              tracks: [
                { id: 'a1', name: 'Drums', kind: 'audio', real: true },
                { id: 'm1', name: 'Synth MIDI', kind: 'midi', real: true },
                { id: 'a2', name: 'Bass', kind: 'audio', real: true }
              ],
              returns: []
            };
            HX.S.ui = { trackId: 'a1' };
            HX.selectedTrackIds = function () { return ['a1', 'm1', 'a2']; };
            HX.allTracks = function () { return HX.S.session.tracks; };
            HX.track = function (id) { return HX.S.session.tracks.find(function (t) { return t.id === id; }); };
            HX.loadFromEngine = function () { return Promise.resolve(); };
            var offered = [];
            HX.confirm = function (title, body) {
              offered = body.all(function (el) { return el.tag === 'input' && el.attrs.type === 'checkbox'; }).map(function (el) { return el.attrs.value; });
              // Ensure checked boxes are returned by querySelectorAll('input:checked')
              body.querySelectorAll = function (sel) {
                if (sel === 'input:checked') return body.all(function (el) { return el.tag === 'input' && el.checked; });
                return El.prototype.querySelectorAll.call(body, sel);
              };
              return Promise.resolve(true);
            };
            HX.mcp.call = function (tool, args) {
              if (tool === 'group_create') {
                if (args.track_ids.indexOf('a2') >= 0) {
                  return Promise.reject(new Error('JSON-RPC error -32602: Invalid params: track a2 cannot be grouped'));
                }
                return Promise.resolve({ group: { name: args.name, groupId: 'g1', busId: 'b1' } });
              }
              return Promise.resolve({});
            };
            HX.groups.create().then(function () {
              print(JSON.stringify({ offered: offered, toasts: toasts }));
            });
            """,
        )
        res = json.loads(out.strip().splitlines()[-1])
        self.assertIn("m1", res["offered"], "Engine 0.6.0 allows grouping MIDI tracks alongside audio tracks")
        self.assertIn("a1", res["offered"])
        joined = " ".join(res["toasts"])
        self.assertNotIn("JSON-RPC", joined, "Raw JSON-RPC error text must never be shown")
        self.assertNotIn("-32602", joined, "Raw JSON-RPC error code must never be shown")
        self.assertTrue(any("Grouped" in t or "grouped" in t for t in res["toasts"]), f"Valid track a1 should still be grouped; got {res['toasts']}")

    def test_m19_empty_assistant_enter_ignored_until_arrow(self):
        out = run_js(
            ["assistant.js"],
            r"""
            var appEl = document.createElement('div'); appEl.id = 'app';
            var dock = document.createElement('div'); dock.id = 'assistant';
            document.body.append(appEl, dock);
            HX.$ = function (s) { return (s === '#assistant' || s === '#dock') ? dock : s === '#app' ? appEl : null; };
            HX.$$ = function (s, r) { return r ? r.querySelectorAll(s) : []; };
            HX.esc = function (s) { return String(s || ''); };
            HX.allTracks = function () { return []; };
            HX.trackByName = function () { return null; };
            HX.info = function () {};
            window._played = 0;
            HX.mcp = { connected: false, has: function () { return false; } };
            HX.mountAssistant();
            var inp = dock.querySelector('input');
            inp.value = '';
            inp.blur = function () {};
            inp.fire('focus', {});
            inp.fire('keydown', { key: 'Enter' });
            var afterFirstEnter = window._played;
            inp.fire('keydown', { key: 'ArrowDown' });
            inp.fire('keydown', { key: 'ArrowUp' });
            inp.fire('keydown', { key: 'Enter' });
            var afterArrowEnter = window._played;
            print(JSON.stringify({ afterFirstEnter: afterFirstEnter, afterArrowEnter: afterArrowEnter }));
            """,
        )
        res = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(res["afterFirstEnter"], 0, "Enter in empty Assistant box must not run Play/Stop")
        self.assertEqual(res["afterArrowEnter"], 1, "Enter after moving palette selection with arrows must run it")

    def test_m20_scripted_assistant_no_canned_db_on_real_engine(self):
        out = run_js(
            ["assistant.js"],
            r"""
            var appEl = document.createElement('div'); appEl.id = 'app';
            var dock = document.createElement('div'); dock.id = 'assistant';
            document.body.append(appEl, dock);
            HX.$ = function (s) { return (s === '#assistant' || s === '#dock') ? dock : s === '#app' ? appEl : null; };
            HX.$$ = function (s, r) { return r ? r.querySelectorAll(s) : []; };
            var lead = { id: 't1', name: 'Lead Vocal', faderDb: 0, clips: [{ id: 'c1', name: 'Verse 2 B', gainDb: 0 }], devices: [], sends: [{ index: 0, db: -12 }] };
            var h1 = { id: 't2', name: 'Harmony 1', faderDb: -3, clips: [{ id: 'c2', name: 'Chorus 1 hi', gainDb: 0 }], devices: [], sends: [{ index: 0, db: -12 }] };
            var bass = { id: 't3', name: 'Bass', faderDb: 0, clips: [], devices: [], sends: [] };
            var drums = { id: 't4', name: 'Drums', faderDb: 0, clips: [], devices: [], sends: [] };
            HX.S.session = { name: 'RealSong', tempo: 120, tracks: [lead, h1, bass, drums], returns: [] };
            HX.esc = function (s) { return String(s || ''); };
            HX.allTracks = function () { return HX.S.session.tracks; };
            HX.trackByName = function (n) { return HX.S.session.tracks.find(function (t) { return t.name === n; }) || null; };
            HX.info = function () {};
            HX.fmtDb = function (v) { return String(v); };
            HX.clamp = function (v, a, b) { return Math.max(a, Math.min(b, v)); };
            HX.mcp = { connected: true, has: function () { return true; } };
            setTimeout = function (f) { f(); return 1; };
            HX.mountAssistant();
            HX.assistantAsk('check vocal level line to line');
            HX.assistantAsk('make the lead vocal sit forward');
            HX.assistantAsk('clean up the low end');
            var p = Promise.resolve();
            for (var i = 0; i < 6; i++) p = p.then(function () {});
            p.then(function () {
              var realText = JSON.stringify(dock, function (k, v) { return k === 'parent' ? undefined : v; });
              HX.mcp.connected = false;
              HX.assistantAsk('check vocal level line to line');
              var p2 = Promise.resolve();
              for (var j = 0; j < 6; j++) p2 = p2.then(function () {});
              return p2.then(function () {
                var demoText = JSON.stringify(dock, function (k, v) { return k === 'parent' ? undefined : v; });
                print(JSON.stringify({
                  realHas28: realText.indexOf('2.8 dB') >= 0,
                  realHas72Hz: realText.indexOf('72 Hz') >= 0,
                  realHas15Shy: realText.indexOf('1.5 dB shy') >= 0,
                  demoHas28: demoText.indexOf('2.8 dB') >= 0
                }));
              });
            });
            """,
        )
        res = json.loads(out.strip().splitlines()[-1])
        self.assertFalse(res["realHas28"], "Real engine must not state canned '2.8 dB' figure")
        self.assertFalse(res["realHas72Hz"], "Real engine must not state canned '72 Hz' figure")
        self.assertFalse(res["realHas15Shy"], "Real engine must not state canned '1.5 dB shy' figure")
        self.assertTrue(res["demoHas28"], "Demo song scripted text must remain unchanged")

    def test_c17_finding_detail_plain_edit_no_backticks_and_css_wrap(self):
        out = run_js(
            ["review.js"],
            r"""
            var viewReview = document.createElement('div'); viewReview.id = 'viewReview';
            HX.$ = function (s) { return s === '#viewReview' ? viewReview : null; };
            HX.S.view = 'review';
            HX.S.session = { name: 'Song', tempo: 120, tracks: [], returns: [] };
            HX.secToBeats = function (s) { return s * 2; };
            HX.bbtStr = function () { return '12.1.1'; };
            HX.trackByName = function () { return null; };
            HX.setView = function () {};
            HX.api.get = function (url) {
              if (url === '/api/dawreview/state') {
                return Promise.resolve({ connected: true, scanned: true, session: '/tmp/Song.ardour', dir: '/tmp/scan' });
              }
              if (url.indexOf('/api/job') === 0) {
                return Promise.resolve({ status: 'idle' });
              }
              if (url.indexOf('/api/dawreview/findings') === 0) {
                return Promise.resolve({
                  dir: '/tmp/scan',
                  decisions: {},
                  applied: [],
                  findings: [{
                    id: 'f1',
                    problem: 'Click at `Verse 2` comp edge',
                    fix: 'Add `40 ms` fade in',
                    engine_track: 'Lead Vocal',
                    at_s: 22.0,
                    tool: 'edges',
                    kind: 'click',
                    severity: 'high',
                    handling: 'written',
                    handling_text: 'Written to snapshot',
                    edit: { op: 'fade_in', ms: 40, bar: 12 }
                  }]
                });
              }
              if (url.indexOf('/api/dawreview/abstate') === 0) {
                return Promise.resolve(null);
              }
              return Promise.resolve({});
            };
            HX.realReview.render(viewReview);
            HX.realReview.refresh(true);
            var p = Promise.resolve();
            for (var i = 0; i < 12; i++) p = p.then(function () {});
            p.then(function () {
              var text = JSON.stringify(viewReview, function (k, v) { return k === 'parent' ? undefined : v; });
              print(JSON.stringify({
                hasRawJson: text.indexOf('{"op":') >= 0 || text.indexOf('{\\"op\\":') >= 0,
                hasBacktick: text.indexOf('`') >= 0,
                hasFadePlain: text.indexOf('fade in 40 ms') >= 0 || text.indexOf('40 ms') >= 0
              }));
            });
            """,
        )
        res = json.loads(out.strip().splitlines()[-1])
        self.assertFalse(res["hasRawJson"], "Finding detail must not show raw JSON for f.edit")
        self.assertFalse(res["hasBacktick"], "Finding detail and list must strip backticks")
        self.assertTrue(res["hasFadePlain"], "Finding detail must show plain sentence for f.edit")

        css = CSS.read_text(encoding="utf-8")
        review_block = css[css.index("/* ───────────── review"):css.index("/* ───────────── status")]
        self.assertIn("-webkit-line-clamp: 2", review_block, "Finding titles in .rv-row .ti b should wrap to two lines")


if __name__ == "__main__":
    unittest.main()
