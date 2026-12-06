"""Tests ensuring Simple mode is retired and HypnoMix Studio always runs in Full layout."""
import json, re, shutil, subprocess, unittest
from pathlib import Path

from hypnomix.app import daw as DW

ROOT = Path(__file__).resolve().parent.parent
DAW = ROOT / "hypnomix" / "app" / "daw"
NODE = shutil.which("node")


class FullLayoutOnlyTests(unittest.TestCase):
    def test_simple_layout_controls_and_css_are_removed(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        for retired in ("layoutSwitch", "btnLayoutSimple", "btnLayoutFull", "simpleNotice", "HX_TEACHER"):
            self.assertNotIn(retired, html)

        css = (DAW / "css" / "app.css").read_text(encoding="utf-8")
        tour_css = (DAW / "css" / "tour.css").read_text(encoding="utf-8")
        for retired in ('data-layout="simple"', ".layout-seg", ".simple-notice"):
            self.assertNotIn(retired, css)
            self.assertNotIn(retired, tour_css)

        body = DW.page("tok123", "nonce456").decode("utf-8")
        self.assertNotIn("__TEACHER__", body)
        self.assertNotIn("HX_TEACHER", body)

    def test_js_modules_have_no_simple_mode_gates(self):
        for p in sorted((DAW / "js").glob("*.js")):
            src = p.read_text(encoding="utf-8")
            for retired in ("isSimple", "setLayout", "readLayout", "saveLayout", "simpleHiddenFeatures", "syncSimpleNotice", "layoutSwitch"):
                self.assertIsNone(re.search(rf"\b{retired}\b", src), f"{retired} still present in {p.name}")

    @unittest.skipUnless(NODE, "node is needed to run the JS state check")
    def test_store_and_session_view_always_open_full_capabilities(self):
        store_js = json.dumps(str(DAW / "js" / "store.js"))
        takes_js = json.dumps(str(DAW / "js" / "takes.js"))
        script = f"""
const fs = require('fs'), vm = require('vm');
const HX = {{
  on: () => {{}}, emit: () => {{}},
  mcp: {{ connected: false, tools: [] }},
  prefs: {{ get: () => null, set: () => {{}} }},
  renderArrangeHeaders: () => {{}},
  arrange: {{}},
}};
const ctx = vm.createContext({{
  window: {{ HX }},
  HX,
  localStorage: {{ getItem: () => 'simple', setItem: () => {{}} }},
  Map, Set, Promise, Object, Array, Number, String, Boolean, Math, JSON, Date,
  setTimeout, clearTimeout,
}});
vm.runInContext(fs.readFileSync({store_js}, 'utf8'), ctx);
vm.runInContext(fs.readFileSync({takes_js}, 'utf8'), ctx);
HX.S.session = {{
  sampleRate: 48000, tempo: 120,
  tracks: [{{ id: 't1', name: 'Vox', showTakes: true, clips: [], devices: [], sends: [] }}],
  returns: [{{ id: 'r1', name: 'Rev', isReturn: true, clips: [], devices: [], sends: [] }}],
  master: {{ id: 'master', name: 'Master', isMaster: true, clips: [], devices: [], sends: [] }},
}};
HX.takes.data['t1'] = {{ takes: [{{ id: 'k1', name: 'Take 1' }}] }};
console.log(JSON.stringify({{
  hasIsSimple: 'isSimple' in HX,
  hasLayoutState: 'layout' in HX.S.ui,
  allTrackIds: HX.allTracks().map((t) => t.id),
  takeRows: HX.takes.rows(HX.S.session.tracks[0], 0).length,
}}));
"""
        p = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=10, encoding="utf-8")
        self.assertEqual(p.returncode, 0, p.stderr)
        res = json.loads(p.stdout)
        self.assertFalse(res["hasIsSimple"])
        self.assertFalse(res["hasLayoutState"])
        self.assertEqual(res["allTrackIds"], ["t1", "r1", "master"])
        self.assertEqual(res["takeRows"], 1)


class ResponsiveAndEngineNoticeLayoutTests(unittest.TestCase):
    """Regression checks for responsive phone/tablet layouts, #engineNotice flow, .connect-pop clamping, and DJ Mode buttons."""

    def test_phone_and_notice_css_rules_present(self):
        app = (DAW / "css" / "app.css").read_text(encoding="utf-8")
        # In-flow #engineNotice above active view so it never covers Arrange toolbar
        self.assertRegex(app, r"#main\.main\s*\{\s*display:\s*flex;\s*flex-direction:\s*column;")
        self.assertRegex(app, r"#main\s*>\s*\.view\s*\{[^}]*position:\s*relative;\s*inset:\s*auto;")
        # .connect-pop viewport clamping with scrollable .eng-log
        self.assertIn("max-height: min(520px, calc(100vh - 96px))", app)
        self.assertRegex(app, r"\.connect-pop\s+\.eng-log\s*\{[^}]*overflow:\s*auto;")
        # Phone @media (max-width: 600px) single-column overrides beat .app.as-bottom-dock.bottom-min:not(.dock-min)
        phone_blocks = []
        for m in re.finditer(r"@media\s*\(max-width:\s*600px\)\s*\{", app):
            i, depth = m.end(), 1
            while depth and i < len(app):
                depth += {"{": 1, "}": -1}.get(app[i], 0)
                i += 1
            phone_blocks.append(app[m.start():i])
        phone = "\n".join(phone_blocks)
        self.assertIn("#app.app.as-bottom-dock.bottom-min:not(.dock-min)", phone)
        self.assertRegex(phone, r"\.help\s+\.cols\s*\{\s*grid-template-columns:\s*1fr;")
        self.assertIn("#app .bottom-row { flex-direction: column;", phone)
        self.assertNotIn("overflow-x: auto", phone)
        # Mobile @media (max-width: 720px) wraps #rvGoogleListener cleanly without clipping .rv-listener-ctls
        narrow_blocks = []
        for m in re.finditer(r"@media\s*\(max-width:\s*720px\)\s*\{", app):
            i, depth = m.end(), 1
            while depth and i < len(app):
                depth += {"{": 1, "}": -1}.get(app[i], 0)
                i += 1
            narrow_blocks.append(app[m.start():i])
        narrow = "\n".join(narrow_blocks)
        self.assertIn("#app #rvGoogleListener.rv-listener-bar.rv-listener-dense", narrow)
        self.assertIn("flex-wrap: wrap !important;", narrow)
        self.assertIn("#app #rvListenerModels.rv-model-groups.rv-model-inline", narrow)
        self.assertIn("flex: 1 1 100%;", narrow)
        self.assertIn("#app #rvGoogleListener .rv-listener-ctls", narrow)
        self.assertIn("margin-left: 0;", narrow)

    def test_phone_tablet_desktop_layout_in_real_browser(self):
        import tempfile
        chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        if not Path(chrome).is_file():
            self.skipTest("Google Chrome is not installed")
        src = (DAW / "index.html").resolve().as_uri()
        harness = """<!doctype html><meta charset="utf-8"><body style="margin:0"><script>
var SRC = %s, out = {}, pending = 0;
function rect(el) { if (!el) return null; var r = el.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height, r: r.right, b: r.bottom }; }
function ov(a, b) { return a && b && a.w > 0 && a.h > 0 && b.w > 0 && b.h > 0 && a.x < b.r - 0.5 && b.x < a.r - 0.5 && a.y < b.b - 0.5 && b.y < a.b - 0.5; }
function wait(ms) { return new Promise(r => setTimeout(r, ms)); }
function runCase(name, w, h, fn) {
  pending++;
  var f = document.createElement('iframe');
  f.style.cssText = 'display:block;border:0;width:' + w + 'px;height:' + h + 'px';
  f.onload = function () {
    setTimeout(async function () {
      try { out[name] = await fn(f.contentDocument, w, h); }
      catch (e) { out[name] = { err: String(e) }; }
      if (--pending === 0) {
        var p = document.createElement('pre'); p.id = 'OUT'; p.textContent = JSON.stringify(out);
        document.body.appendChild(p);
      }
    }, 900);
  };
  f.src = SRC; document.body.appendChild(f);
}

runCase('phone_390', 390, 844, async (d, w, h) => {
  var res = { docSw: d.documentElement.scrollWidth };
  var nav = d.getElementById('appNav');
  res.navSw = nav.scrollWidth; res.navCw = nav.clientWidth;
  res.topbarOv = ov(rect(d.getElementById('topbarLeft')), rect(d.getElementById('viewTabs'))) ||
                 ov(rect(d.getElementById('viewTabs')), rect(d.getElementById('topbarRight')));
  var asEl = d.querySelector('.bottom-row > .assistant'), devEl = d.querySelector('.bottom-row > .devices');
  res.asRect = rect(asEl); res.devRect = rect(devEl);
  res.mainBotOv = ov(rect(d.getElementById('main')), res.asRect);
  res.views = {};
  for (var v of ['arrange', 'session', 'mixer', 'review', 'record', 'dj']) {
    d.querySelector('#viewTabs [data-view="' + v + '"]').click();
    await wait(120);
    var sec = d.querySelector('.view-' + v);
    res.views[v] = { mainW: rect(d.getElementById('main')).w, viewW: rect(sec).w, viewH: rect(sec).h, docSw: d.documentElement.scrollWidth };
    if (v === 'review') {
      var rvBar = d.getElementById('rvGoogleListener');
      var rvWiki = d.getElementById('btnListenerWiki');
      var rvCtls = rvBar ? rvBar.querySelector('.rv-listener-ctls') : null;
      var rvBarRect = rect(rvBar), rvWikiRect = rect(rvWiki), rvCtlsRect = rect(rvCtls);
      res.review = {
        hasBar: !!rvBar,
        sw: rvBar ? rvBar.scrollWidth : 0,
        cw: rvBar ? rvBar.clientWidth : 0,
        flexWrap: rvBar ? getComputedStyle(rvBar).flexWrap : '',
        ctlsMarginLeft: rvCtls ? getComputedStyle(rvCtls).marginLeft : '',
        wikiClipped: !!(rvBarRect && rvWikiRect && (rvWikiRect.r > rvBarRect.r + 0.5 || rvWikiRect.x < rvBarRect.x - 0.5)),
        ctlsClipped: !!(rvBarRect && rvCtlsRect && rvCtlsRect.r > rvBarRect.r + 0.5),
      };
    }
    if (v === 'dj') {
      var df = d.querySelector('#viewDj .dj-faders-row'), db = d.querySelector('#viewDj .dj-bar');
      res.dj = { viewSw: sec.scrollWidth, viewCw: sec.clientWidth, dfSw: df.scrollWidth, dfCw: df.clientWidth, dbSw: db.scrollWidth, dbCw: db.clientWidth };
    }
  }
  d.getElementById('btnHelp').click();
  await wait(80);
  var hBox = d.querySelector('#helpOverlay .help'), hCols = d.querySelector('#helpOverlay .cols');
  res.help = { sw: hBox.scrollWidth, cw: hBox.clientWidth, cols: getComputedStyle(hCols).gridTemplateColumns.trim().split(/\\s+/).length };
  return res;
});

runCase('tablet_1024', 1024, 700, async (d, w, h) => {
  var rv1024 = null;
  d.querySelector('#viewTabs [data-view="review"]').click();
  await wait(120);
  var rvBar1024 = d.getElementById('rvGoogleListener');
  if (rvBar1024) {
    rv1024 = { sw: rvBar1024.scrollWidth, cw: rvBar1024.clientWidth, flexWrap: getComputedStyle(rvBar1024).flexWrap };
  }
  d.querySelector('#viewTabs [data-view="dj"]').click();
  await wait(150);
  var df = d.querySelector('#viewDj .dj-faders-row');
  var djClipped = [...d.querySelectorAll('#viewDj button, #viewDj .btn')]
    .filter(el => el.offsetParent && el.scrollWidth > el.clientWidth + 1)
    .map(el => el.textContent.trim());
  d.getElementById('btnConnect').click();
  await wait(100);
  var pop = d.querySelector('.connect-pop'), popB = null;
  if (pop) {
    var lb = [...pop.querySelectorAll('button')].find(b => /log/i.test(b.textContent));
    if (lb) lb.click();
    await wait(80);
    var le = pop.querySelector('.eng-log, .eng');
    if (le) le.textContent = Array(30).fill('engine output sample line').join('\\n');
    await wait(40);
    popB = rect(pop).b;
  }
  return { dfSw: df.scrollWidth, dfCw: df.clientWidth, djClipped, popB, vh: h, rv: rv1024 };
});

runCase('desktop_1440', 1440, 900, async (d, w, h) => {
  var en = d.getElementById('engineNotice');
  en.textContent = 'Engine is stopped — press Start to launch audio.';
  en.hidden = false;
  await wait(80);
  var at = d.querySelector('.arr-top .arr-tools');
  var noticeOv = ov(rect(en), rect(at));
  d.getElementById('btnConnect').click();
  await wait(100);
  var pop = d.querySelector('.connect-pop'), popB = null;
  if (pop) {
    var lb = [...pop.querySelectorAll('button')].find(b => /log/i.test(b.textContent));
    if (lb) lb.click();
    await wait(80);
    var le = pop.querySelector('.eng-log, .eng');
    if (le) le.textContent = Array(30).fill('engine output sample line').join('\\n');
    await wait(40);
    popB = rect(pop).b;
  }
  d.querySelector('#viewTabs [data-view="review"]').click();
  await wait(120);
  var rvBar1440 = d.getElementById('rvGoogleListener');
  var rv1440 = rvBar1440 ? { sw: rvBar1440.scrollWidth, cw: rvBar1440.clientWidth, flexWrap: getComputedStyle(rvBar1440).flexWrap } : null;
  return { noticeOv, popB, vh: h, rv: rv1440 };
});
</script></body>""" % json.dumps(src)
        with tempfile.TemporaryDirectory() as t:
            page = Path(t) / "harness.html"
            page.write_text(harness, encoding="utf-8")
            p = subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                                "--use-mock-keychain", "--password-store=basic",
                                "--user-data-dir=" + str(Path(t) / "prof"), "--window-size=1600,1000",
                                "--virtual-time-budget=6000", "--allow-file-access-from-files", "--dump-dom", page.as_uri()],
                               capture_output=True, text=True, encoding="utf-8", timeout=90)
        m = re.search(r'<pre id="OUT">([^<]*)</pre>', p.stdout)
        if not m:
            self.skipTest("headless Chrome gave no measurement")
        out = json.loads(m.group(1))
        ph = out["phone_390"]
        self.assertLessEqual(ph["docSw"], 390)
        self.assertLessEqual(ph["navSw"], ph["navCw"] + 1)
        self.assertFalse(ph["topbarOv"], "390px topbar sections overlapped")
        self.assertFalse(ph["mainBotOv"], "390px #main overlapped bottom bar")
        self.assertLessEqual(ph["devRect"]["r"], 390.5, "390px Devices pushed off-screen right")
        self.assertGreaterEqual(ph["devRect"]["y"], ph["asRect"]["b"] - 1, "390px Assistant and Devices did not stack")
        for v, metrics in ph["views"].items():
            self.assertGreaterEqual(metrics["mainW"], 380, f"390px #main collapsed in {v}")
            self.assertGreaterEqual(metrics["viewW"], 380, f"390px view-{v} collapsed")
            self.assertGreater(metrics["viewH"], 100, f"390px view-{v} zero height")
            self.assertLessEqual(metrics["docSw"], 390, f"390px page horizontal overflow in {v}")
        self.assertTrue(ph["review"]["hasBar"], "390px #rvGoogleListener missing in Review view")
        self.assertEqual(ph["review"]["flexWrap"], "wrap", "390px #rvGoogleListener did not wrap")
        self.assertLessEqual(ph["review"]["sw"], ph["review"]["cw"] + 1, "390px #rvGoogleListener horizontal overflow")
        self.assertFalse(ph["review"]["wikiClipped"], "390px #btnListenerWiki clipped outside #rvGoogleListener")
        self.assertFalse(ph["review"]["ctlsClipped"], "390px .rv-listener-ctls clipped outside #rvGoogleListener")
        self.assertLessEqual(ph["dj"]["viewSw"], ph["dj"]["viewCw"] + 1, "390px #viewDj horizontal overflow")
        self.assertLessEqual(ph["dj"]["dbSw"], ph["dj"]["dbCw"] + 1, "390px .dj-bar horizontal overflow")
        self.assertLessEqual(ph["dj"]["dfSw"], ph["dj"]["dfCw"] + 1, "390px .dj-faders-row horizontal overflow")
        self.assertEqual(ph["help"]["cols"], 1, "390px Help modal did not stack to 1 column")
        self.assertLessEqual(ph["help"]["sw"], ph["help"]["cw"] + 1, "390px Help modal overflowed")
        tb = out["tablet_1024"]
        self.assertIsNotNone(tb["rv"], "1024px #rvGoogleListener missing")
        self.assertEqual(tb["rv"]["flexWrap"], "nowrap", "1024px #rvGoogleListener should stay single-row")
        self.assertLessEqual(tb["rv"]["sw"], tb["rv"]["cw"] + 1, "1024px #rvGoogleListener overflowed")
        self.assertLessEqual(tb["dfSw"], tb["dfCw"] + 1, "1024px .dj-faders-row overflowed")
        self.assertEqual(tb["djClipped"], [], "1024px DJ buttons clipped")
        self.assertLessEqual(tb["popB"], tb["vh"] - 8, "1024px .connect-pop crowded viewport bottom")
        dt = out["desktop_1440"]
        self.assertFalse(dt["noticeOv"], "1440px #engineNotice overlapped Arrange toolbar")
        self.assertLessEqual(dt["popB"], dt["vh"] - 8, "1440px .connect-pop crowded viewport bottom")
        self.assertIsNotNone(dt["rv"], "1440px #rvGoogleListener missing")
        self.assertEqual(dt["rv"]["flexWrap"], "nowrap", "1440px #rvGoogleListener should stay single-row")
        self.assertLessEqual(dt["rv"]["sw"], dt["rv"]["cw"] + 1, "1440px #rvGoogleListener overflowed")


if __name__ == "__main__":
    unittest.main()
