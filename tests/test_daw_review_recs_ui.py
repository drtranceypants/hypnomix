"""The Quick Mix & Master plug-in checklist in the Studio Review view (js/review_recs.js): the logic under Node with a
tiny element stand-in (ticks, the count on the button, what is sent to the server, Apply / Undo), and the real-browser
geometry of the card at both desktop widths in both modes (runs where Playwright and Chrome are installed)."""
import functools
import http.server
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from tests._browserjob import needs_browser, skip_or_fail
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

DAW = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"
JS = DAW / "js" / "review_recs.js"

REC = {
    "tracks": [
        {"track": "Lead Vox", "engine_track": "Lead Vox", "role": "lead vocal", "plugins": [
            {"id": "studio-compressor", "job": "compressor", "name": "Studio Compressor", "why": "A light compressor evens out the level.",
             "settings": "ratio 2:1, slow and light", "checked": True},
            {"id": "hypnomix-deesser", "job": "deess", "name": "HypnoMix De-esser", "why": "A de-esser softens harsh S sounds.",
             "settings": "6.5 kHz, up to 6 dB", "checked": True}]},
        {"track": "Bass", "engine_track": "Bass", "role": "bass", "plugins": [
            {"id": "studio-compressor", "job": "compressor", "name": "Studio Compressor", "why": "Bass usually needs a compressor to keep its level steady.",
             "settings": "ratio 2:1, slow and light", "checked": True}]}],
    "master": {"track": "Main", "engine_track": "Master", "role": "master", "plugins": [
        {"id": "hypnomix-limiter", "job": "limiter", "name": "HypnoMix Limiter", "why": "A limiter keeps the loudest peaks under the ceiling.",
         "settings": "ceiling -1 dB, true peak on", "checked": True}]},
    "count": 4, "applied": False,
}

NODE = r"""
const fs = require('fs');
function El(tag, cls, id) { this.tag = tag; this.cls = cls; this.id = id; this.props = {}; this.kids = []; }
function h(sel, props, ...kids) {
  const m = /^([a-z0-9]*)((?:\.[A-Za-z0-9_-]+)*)(#[A-Za-z0-9_-]+)?((?:\.[A-Za-z0-9_-]+)*)$/.exec(sel);
  const el = new El(m[1] || 'div', (m[2] + m[4]).split('.').filter(Boolean), m[3] ? m[3].slice(1) : '');
  el.props = props || {};
  const add = (k) => { if (Array.isArray(k)) k.forEach(add); else if (k != null && k !== false) el.kids.push(k); };
  kids.forEach(add);
  return el;
}
const text = (e) => (typeof e === 'string' ? e : e.kids.map(text).join(' '));
const find = (e, f, out = []) => { if (typeof e === 'string') return out; if (f(e)) out.push(e); e.kids.forEach((k) => find(k, f, out)); return out; };
const posts = [];
const toasts = [];
let reply = {};
global.window = { HX: { h, toast: (t) => toasts.push(t), api: { post: async (u, b) => { posts.push([u, JSON.parse(JSON.stringify(b))]); return reply[u] || {}; } } } };
eval(fs.readFileSync(process.argv[2], 'utf8'));
const R = window.HX.reviewRecs;
const data = { dir: '/scan/x', scan_mode: 'quick_mix', recommendations: JSON.parse(process.argv[3]) };
let draws = 0;
const ctx = { draw: () => { draws++; } };
const out = {};
let c = R.card(data, ctx);
out.cardIds = find(c, (e) => e.cls.includes('rv-recs-card')).map((e) => text(e.kids[0]));
out.masterLast = find(c, (e) => e.cls.includes('rv-recs-card')).pop().cls.includes('master');
out.boxes = find(c, (e) => e.tag === 'input').length;
out.allChecked = find(c, (e) => e.tag === 'input').every((e) => e.props.checked === true);
out.applyLabel = text(find(c, (e) => e.cls.includes('rv-recs-apply'))[0]);
out.cardInEveryMode = R.card({ dir: 'd', scan_mode: 'mastering', recommendations: data.recommendations }, ctx) !== null;
out.noCardWhenEmpty = R.card({ dir: 'd', scan_mode: 'quick_mix', recommendations: { tracks: [], master: null, count: 0 } }, ctx) === null;
(async () => {
  const boxes = find(c, (e) => e.tag === 'input');
  boxes[1].props.onchange({ target: { checked: false } });            // clear the de-esser
  await Promise.resolve();
  out.afterUntick = R.checkedCount(data.recommendations);
  out.saved = posts.filter((p) => p[0].endsWith('recs_save')).pop()[1];
  c = R.card(data, ctx);
  out.applyLabel2 = text(find(c, (e) => e.cls.includes('rv-recs-apply'))[0]);
  reply['/api/dawreview/recs_apply'] = { added: [{}, {}, {}], skipped: [], snapshot: true };
  await find(c, (e) => e.cls.includes('rv-recs-apply'))[0].props.onclick();
  out.applyBody = posts.filter((p) => p[0].endsWith('recs_apply')).pop()[1];
  out.applied = data.recommendations.applied;
  out.toast = toasts[toasts.length - 1];
  c = R.card(data, ctx);
  out.undoShown = find(c, (e) => e.cls.includes('rv-recs-undo')).length === 1;
  out.boxesLocked = find(c, (e) => e.tag === 'input').every((e) => e.props.disabled === true);
  reply['/api/dawreview/recs_undo'] = { undone: 3, errors: [], notes: ['HypnoVocal was already gone, so there was nothing to take away'] };
  await find(c, (e) => e.cls.includes('rv-recs-undo'))[0].props.onclick();
  out.afterUndo = data.recommendations.applied;
  out.undoToast = toasts[toasts.length - 1];
  console.log(JSON.stringify(out));
})();
"""


@unittest.skipUnless(shutil.which("node"), "needs Node")
class Logic(unittest.TestCase):
    def test_ticks_apply_and_undo(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.js"
            f.write_text(NODE, encoding="utf-8")
            r = subprocess.run(["node", str(f), str(JS), json.dumps(REC)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
        self.assertEqual(r.returncode, 0, r.stderr)
        o = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(o["cardIds"], ["Lead Vox lead vocal", "Bass bass", "Main (the master)"])   # one card per track, Main last
        self.assertTrue(o["masterLast"])
        self.assertEqual(o["boxes"], 4)
        self.assertTrue(o["allChecked"])                                  # everything ticked by default
        self.assertIn("Apply 4 plug-ins", o["applyLabel"])
        self.assertTrue(o["cardInEveryMode"] and o["noCardWhenEmpty"])
        self.assertEqual(o["afterUntick"], 3)
        self.assertEqual(o["saved"], {"dir": "/scan/x", "unchecked": [{"track": "Lead Vox", "id": "hypnomix-deesser"}], "ticked": []})
        self.assertIn("Apply 3 plug-ins", o["applyLabel2"])
        self.assertEqual(o["applyBody"]["unchecked"], [{"track": "Lead Vox", "id": "hypnomix-deesser"}])
        self.assertTrue(o["applied"])
        self.assertIn("Added 3 plug-ins", o["toast"])
        self.assertTrue(o["undoShown"] and o["boxesLocked"])
        self.assertFalse(o["afterUndo"])
        self.assertIn("Took away 3 plug-ins", o["undoToast"])
        self.assertIn("already gone", o["undoToast"])                     # Undo's notes are shown, not dropped

    def test_review_calls_it_in_both_places_and_loads_the_file(self):
        review = (DAW / "js" / "review.js").read_text(encoding="utf-8")
        self.assertEqual(review.count("HX.reviewRecs.card("), 2)
        self.assertIn("HX.reviewRecs.applyQuiet(R.data)", review)          # Apply All adds the ticked plug-ins
        self.assertIn("HX.reviewRecs.pending(R.data)", review)
        self.assertLess((DAW / "index.html").read_text(encoding="utf-8").index("js/review_recs.js"),
                        (DAW / "index.html").read_text(encoding="utf-8").index("js/review.js"))

    def test_a_plug_in_that_starts_cleared_is_sent_as_ticked_and_apply_all_uses_pending(self):
        node = NODE.split("const data =")[0] + r"""
const data = { dir: '/scan/x', scan_mode: 'mastering', recommendations: { count: 2, applied: false, tracks: [], master: { track: 'Main', engine_track: 'Master', role: 'master', plugins: [
  { id: 'hypnomix-limiter', job: 'limiter', name: 'L', why: 'w', settings: '', checked: true },
  { id: 'hypnomaster', job: 'master', name: 'HypnoMaster', why: 'w', settings: '', checked: false, default: false }] } } };
const out = {};
(async () => {
  out.before = R.pending(data);
  out.ticked0 = R.tickedOf(data.recommendations);
  data.recommendations.master.plugins[1].checked = true;
  out.ticked1 = R.tickedOf(data.recommendations);
  reply['/api/dawreview/recs_apply'] = { added: [{}, {}], skipped: [] };
  const r = await R.applyQuiet(data);
  out.body = posts[posts.length - 1][1];
  out.added = r.added.length;
  out.after = R.pending(data);
  out.again = (await R.applyQuiet(data)).added.length;
  console.log(JSON.stringify(out));
})();
"""
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t2.js"
            f.write_text(node, encoding="utf-8")
            r = subprocess.run(["node", str(f), str(JS), "{}"], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
        self.assertEqual(r.returncode, 0, r.stderr)
        o = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual((o["before"], o["ticked0"]), (1, []))
        self.assertEqual(o["ticked1"], [{"track": "Main", "id": "hypnomaster"}])
        self.assertEqual(o["body"]["ticked"], o["ticked1"])
        self.assertEqual((o["added"], o["after"], o["again"]), (2, 0, 0))      # once added, Apply All adds nothing more


APPLY_WHY_NODE = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');
const taStart = src.indexOf('  const isTuneAlignItem =');
const taEnd = src.indexOf('));', taStart) + 3;
const start = src.indexOf('  function applyAllWhy(L) {');
const end = src.indexOf('\n  }\n', start) + 4;
const R = { applied: { w4: true }, excludedGroups: { 'eq|cut': true } };
const live = { w5: true }, prot = { w3: true }, dec = { w6: 'skip' };
const isLiveApplied = (f) => !!live[f.id];
const isGroupIncluded = (gk) => !R.excludedGroups[gk];
const groupKeyOf = (f) => f.group_key;
const _rpIsProtected = (f) => !!prot[f.id];
const decOf = (f) => dec[f.id] || '';
eval(src.slice(taStart, taEnd) + '\n' + src.slice(start, end));
const F = (id, handling, gk, extra) => Object.assign({ id, handling, group_key: gk || 'clips|cut' }, extra || {});
const out = {
  none: applyAllWhy([]),
  manualOnly: applyAllWhy([F('m1', 'manual'), F('m2', 'info'), F('m3', 'question')]),
  tuneOnly: applyAllWhy([F('t1', 'file', 'tune|pitch', { tool: 'tune' }), F('t2', 'written', 'timing|beat', { tool: 'timing' })]),
  mixed: applyAllWhy([F('m1', 'manual'), F('t1', 'file', 'tune|pitch', { tool: 'tune' }), F('w2', 'written', 'eq|cut'), F('w3', 'written'), F('w4', 'file'), F('w5', 'written'), F('w6', 'written')]),
};
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "needs Node")
class ApplyAllWhy(unittest.TestCase):
    """A greyed-out Apply All always says why: hand fixes / info, tune & align, unticked categories, protected edits, rejected, done."""

    def test_reasons_are_counted_and_named(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "w.js"
            f.write_text(APPLY_WHY_NODE, encoding="utf-8")
            r = subprocess.run(["node", str(f), str(DAW / "js" / "review.js")], capture_output=True, text=True,
                               encoding="utf-8", timeout=_timeouts.scaled(30))
        self.assertEqual(r.returncode, 0, r.stderr)
        o = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(o["none"], "")
        self.assertIn("3 findings are a hand fix or info only", o["manualOnly"])
        self.assertTrue(o["manualOnly"].startswith("Nothing for Apply All to do automatically"))
        self.assertIn("2 pitch/timing items are handled per track in Tune & Align", o["tuneOnly"])
        for part in ("1 pitch/timing item is handled per track in Tune & Align",
                     "1 finding is a hand fix or info only", "1 fix is in categories you unticked",
                     "1 fix would undo your own manual edits", "1 fix was rejected", "2 fixes are already applied"):
            self.assertIn(part, o["mixed"])

    def test_the_reason_is_shown_and_ab_errors_are_not_swallowed(self):
        review = (DAW / "js" / "review.js").read_text(encoding="utf-8")
        self.assertIn("div.rv-apply-why#rvApplyWhy", review)            # a visible line, not only a tooltip
        self.assertIn("'data-info': applyWhy ||", review)
        self.assertNotIn("pr.catch(() => {})", review)                 # A/B play() failures reach the person
        self.assertIn("function abFailed(", review)
        self.assertIn("addEventListener('error', onErr)", review)


def _playwright_available():
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except Exception:
        return False


@needs_browser(_playwright_available(), "Playwright and Chrome are needed")
class Geometry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class _Quiet(http.server.SimpleHTTPRequestHandler):
            protocol_version = "HTTP/1.1"   # keep connections open: the page loads dozens of files

            def log_message(self, *args):
                pass
        # threaded: Chromium opens spare connections, and with a one-at-a-time server some of the page's scripts
        # did not load on GitHub's Windows runner (HX.layoutMode, HX.setView or HX.emulator never appeared)
        cls.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(DAW)))
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def test_card_fits_and_every_checkbox_and_button_can_be_hit(self):
        from playwright.sync_api import sync_playwright
        many = json.loads(json.dumps(REC))
        for i in range(9):                                               # a long list: it must scroll, not push the page
            many["tracks"].append({"track": f"Guitar {i + 1}", "engine_track": f"Guitar {i + 1}", "role": "guitar",
                                   "plugins": [dict(REC["tracks"][1]["plugins"][0])]})
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(channel="chrome", headless=True)
            except Exception:
                browser = p.chromium.launch(headless=True)
            try:
                for vw, vh in ((1440, 900), (1280, 800)):
                    page = browser.new_context(viewport={"width": vw, "height": vh}).new_page()
                    page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                    page.wait_for_function("() => window.HX && window.HX.reviewRecs", timeout=15000)
                    page.evaluate("() => localStorage.setItem('hx.tourPrompted', '1')")
                    for mode in ("simple", "advanced"):
                        for label, rec in (("short", REC), ("long", many)):
                            res = page.evaluate("""async ([mode, rec]) => {
                                if (HX.layoutMode) HX.layoutMode.set(mode);
                                HX.guidedReview.setLayout('advanced', { localOnly: true });      // the plug-in card is part of the Advanced layout
                                HX.mcp.connected = true; HX.api.inApp = true;      // the real Review render, fed a scan by hand
                                const finding = (i) => ({ id: 'mix-' + i, tool: 'measure', kind: 'loudness', severity: 'low', track: 'mix', where: '',
                                    problem: 'the mix is quieter than the target ' + i, fix: 'master it', applies: 'manual', handling: 'manual',
                                    handling_text: 'by hand', group_key: 'measure|loudness', group_title: 'Loudness & Headroom', at_s: null, engine_track: null });
                                HX.api.get = async (u) => {
                                    if (u.startsWith('/api/dawreview/state')) return { connected: true, session: '/x/Demo.ardour', dirty: false, dir: '/x', scanned: true, live_applied: {} };
                                    if (u.startsWith('/api/dawreview/findings')) return { dir: '/x', source: '/x/Demo.ardour', findings: [1, 2, 3, 4, 5, 6].map(finding), decisions: {},
                                        scan_mode: 'quick_mix', recommendations: JSON.parse(JSON.stringify(rec)), applied: [], live_applied: {}, prefs: {} };
                                    if (u.startsWith('/api/job')) return { status: 'idle' };
                                    return {};
                                };
                                HX.api.post = async () => ({});
                                HX.setView('review');
                                const want = rec.tracks.concat(rec.master ? [rec.master] : []).reduce((n, c) => n + c.plugins.length, 0);
                                for (let i = 0; i < 25 && document.querySelectorAll('#rvRecs input[type=checkbox]').length !== want; i++) {      // a first refresh may still be in flight
                                    await HX.realReview.refresh(true);
                                    await new Promise(r => setTimeout(r, 120));
                                }
                                document.querySelectorAll('.tour-nudge, .toast').forEach(e => e.remove());
                                const card = document.getElementById('rvRecs');
                                if (!card) return { missing: true };
                                const vis = el => { const r = el.getBoundingClientRect(); const cs = getComputedStyle(el); return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none'; };
                                const out = { clipped: [], blocked: [], overlaps: [], offscreen: [] };
                                const vw = window.innerWidth;
                                for (const b of card.querySelectorAll('button')) {
                                    if (b.scrollWidth > b.clientWidth + 2) out.clipped.push(b.textContent);
                                    const r = b.getBoundingClientRect();
                                    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
                                    if (!hit || (hit !== b && !b.contains(hit))) out.blocked.push(b.textContent);
                                    if (r.right > vw + 1 || r.left < -1) out.offscreen.push(b.textContent);
                                }
                                const body = card.querySelector('.rv-recs-body');
                                const br = card.getBoundingClientRect();       // the card scrolls, not the body
                                for (const cb of body.querySelectorAll('input[type=checkbox]')) {
                                    const r = cb.getBoundingClientRect();
                                    const cy = r.top + r.height / 2;
                                    if (cy < br.top || cy > br.bottom) continue;                  // scrolled out of the list: not on show
                                    if (r.width < 12 || r.height < 12) out.clipped.push('checkbox ' + cb.id);
                                    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
                                    if (hit !== cb) out.blocked.push('checkbox ' + cb.id + ' -> ' + (hit && (hit.id || hit.className)));
                                }
                                const cards = Array.from(body.querySelectorAll('.rv-recs-card'));
                                for (let i = 0; i < cards.length; i++) {
                                    if (cards[i].scrollWidth > cards[i].clientWidth + 2) out.clipped.push('card ' + i);
                                    const a = cards[i].getBoundingClientRect();
                                    for (let j = i + 1; j < cards.length; j++) {
                                        const b = cards[j].getBoundingClientRect();
                                        const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left), oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
                                        if (ox > 1 && oy > 1) out.overlaps.push([i, j]);
                                    }
                                    if (a.right > br.right + 1) out.offscreen.push('card ' + i);
                                }
                                out.bodyH = Math.round(br.height); out.cardH = Math.round(card.getBoundingClientRect().height);
                                out.cardBottom = Math.round(card.getBoundingClientRect().bottom);
                                out.scrolls = card.scrollHeight > card.clientHeight + 1;
                                out.masterLast = cards[cards.length - 1].classList.contains('master');
                                const rb = document.querySelector('.rv-list'); out.listVisible = rb ? rb.getBoundingClientRect().height : -1; out.dbg = Array.from(card.parentElement.children).map(c => (c.id || c.className).toString().slice(0,18) + ':' + Math.round(c.getBoundingClientRect().height)).join(' ');
                                return out;
                            }""", [mode, rec])
                            where = f"{vw}x{vh} {mode} {label} {res.get('dbg')}"
                            self.assertNotIn("missing", res, where)
                            self.assertEqual(res["clipped"], [], where)
                            self.assertEqual(res["blocked"], [], where)
                            self.assertEqual(res["overlaps"], [], where)
                            self.assertEqual(res["offscreen"], [], where)
                            self.assertTrue(res["masterLast"], where)
                            self.assertGreaterEqual(res["listVisible"], 80, where)         # the findings list below still shows
                            if label == "long":
                                self.assertTrue(res["scrolls"], where)
                                self.assertGreaterEqual(res["cardH"], int(vh * 0.35), where)   # the checklist is the main content
                    page.close()
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
