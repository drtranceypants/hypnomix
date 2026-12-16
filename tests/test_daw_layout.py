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
        # Legacy teacher-gated Simple mode (setLayout/readLayout/simpleHiddenFeatures/HX_TEACHER) stays retired;
        # core DSP/store/mixer/arrange/devices modules never hide capabilities. Only the non-destructive v1.3.2
        # panel/toolbar layout switcher (layout_mode.js) and its UI listeners (assistant.js, emulator.js) may
        # read HX.layoutMode.isSimple() (and review_intake.js, which only picks the short or the full
        # question screen before a scan).
        non_destructive_ui = {"layout_mode.js", "assistant.js", "emulator.js", "review_intake.js"}
        for p in sorted((DAW / "js").glob("*.js")):
            src = p.read_text(encoding="utf-8")
            retired_list = ("setLayout", "readLayout", "saveLayout", "simpleHiddenFeatures", "syncSimpleNotice", "layoutSwitch")
            if p.name not in non_destructive_ui:
                retired_list = ("isSimple",) + retired_list
            for retired in retired_list:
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

        # Batch 3 layout/responsive rules (BUG-UI-01/02, SM-05/11/12, MIX-07/SL-04, MIX-11/13, AS-08)
        live_css = (DAW / "css" / "live.css").read_text(encoding="utf-8")
        self.assertIn(".gen-sidebar[hidden] { display: none !important; }", app)
        self.assertIn("#app#app.app.gen-open.as-bottom-dock", phone)
        self.assertIn("#app#app.app.gen-open:not(.as-bottom-dock)", phone)
        self.assertIn(".mx-bar, .mx-bar.hx-single-row { flex-wrap: wrap !important;", phone)
        self.assertRegex(app, r"#app\s+#rvGoogleListener\.rv-listener-bar\.rv-listener-dense\s*\{[^}]*flex:\s*none;")
        self.assertRegex(app, r"\.br-item\s+\.br-name\s*\{[^}]*flex:\s*1 1 auto;\s*min-width:\s*0;")
        self.assertRegex(app, r"\.pr-tool-panel\s+input\[type=\"number\"\]\s*,\s*\.pr-tool-panel\s+select\s*\{[^}]*min-width:\s*72px;")
        self.assertRegex(app, r"\.strip\s*\{[^}]*overflow-x:\s*clip;")
        self.assertNotRegex(app, r"\.strip\s*\{[^}]*overflow-x:\s*hidden;\s*overflow-y:\s*visible;")
        self.assertIn("body:has(#midiMapBanner:not([hidden]), #keyMapBanner:not([hidden])) .toast", app)
        self.assertIn(".strip:focus-within .s-del", live_css)
        self.assertIn(".strip .s-del:focus-visible", live_css)
        self.assertRegex(app, r"\.dev\s*\{[^}]*max-width:\s*min\(820px,\s*100%\);")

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
  /* Switch to Advanced mode to verify full Devices + Assistant stacking alongside Simple default */
  var smBtn = d.getElementById('btnSimpleMode');
  if (smBtn && d.documentElement.dataset.layoutMode === 'simple') { smBtn.click(); await wait(120); }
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
  var smBtn = d.getElementById('btnSimpleMode');
  if (smBtn && d.documentElement.dataset.layoutMode === 'simple') { smBtn.click(); await wait(120); }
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

    def test_batch3_layout_regressions_in_real_browser(self):
        import tempfile
        chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        if not Path(chrome).is_file():
            self.skipTest("Google Chrome is not installed")
        src = (DAW / "index.html").resolve().as_uri()
        harness = r"""<!doctype html><meta charset="utf-8"><body style="margin:0"><script>
var SRC = __SRC__;
function rect(el) { if (!el) return null; var r = el.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height, r: r.right, b: r.bottom }; }
function ov(a, b) { return !!(a && b && a.w > 0 && a.h > 0 && b.w > 0 && b.h > 0 && a.x < b.r - 0.5 && b.x < a.r - 0.5 && a.y < b.b - 0.5 && b.y < a.b - 0.5); }
function wait(ms) { return new Promise(r => setTimeout(r, ms)); }
async function waitReady(win) {
  for (var i = 0; i < 30; i++) {
    if (win.HX && win.HX.S && win.HX.S.session && win.HX.S.session.tracks && win.HX.S.session.tracks.length) break;
    await wait(100);
  }
  await wait(120);
}
async function checkReview(d) {
  d.querySelector('#viewTabs [data-view="review"]').click();
  await wait(100);
  var res = {};
  for (var theme of ['dark', 'light']) {
    d.documentElement.dataset.theme = theme;
    await wait(40);
    var bar = d.getElementById('rvGoogleListener');
    var models = d.getElementById('rvListenerModels');
    var emptyH = d.querySelector('#viewReview .rv-empty h3') || d.querySelector('#viewReview .rv-empty');
    var barR = rect(bar), modR = rect(models), emptyR = rect(emptyH);
    var clippedChips = models ? [...models.querySelectorAll('.rv-mchip')]
      .filter(ch => {
        var r = rect(ch);
        return r && modR && (r.r > modR.r + 0.5 || r.x < modR.x - 0.5 || ch.scrollWidth > ch.clientWidth + 1);
      })
      .map(ch => ch.textContent.trim()) : ['missing_models'];
    res[theme] = {
      hasBar: !!bar,
      h: barR ? barR.h : 0,
      sw: bar ? bar.scrollWidth : 0,
      cw: bar ? bar.clientWidth : 0,
      modSw: models ? models.scrollWidth : 0,
      modCw: models ? models.clientWidth : 0,
      clippedChips: clippedChips,
      ovEmpty: ov(barR, emptyR),
    };
  }
  d.documentElement.dataset.theme = 'dark';
  await wait(20);
  return res;
}
function checkCue(d) {
  var master = d.querySelector('.strip.master');
  var vol = d.querySelector('.strip.master .cue-vol-val');
  var clk = d.querySelector('.strip.master .cue-click-btn');
  return {
    masterW: master ? rect(master).w : 0,
    volSw: vol ? vol.scrollWidth : 0,
    volCw: vol ? vol.clientWidth : 0,
    clkSw: clk ? clk.scrollWidth : 0,
    clkCw: clk ? clk.clientWidth : 0,
  };
}
async function withFrame(w, h, fn) {
  var f = document.createElement('iframe');
  f.style.cssText = 'position:fixed;left:0;top:0;border:0;width:' + w + 'px;height:' + h + 'px';
  await new Promise((resolve) => { f.onload = resolve; f.src = SRC; document.body.appendChild(f); });
  var res;
  try {
    await waitReady(f.contentWindow);
    res = await fn(f.contentWindow, f.contentDocument, w, h);
  } catch (e) {
    res = { err: String(e && e.stack ? e.stack : e) };
  }
  f.remove();
  return res;
}
(async function runAll() {
  var out = {};
  out.phone_390 = await withFrame(390, 844, async (win, d, w, h) => {
    var rv = await checkReview(d);
    d.querySelector('#viewTabs [data-view="arrange"]').click();
    await wait(60);
    var app = d.getElementById('app');
    var genEl = d.getElementById('genSidebar');
    genEl.innerHTML = '<div style="padding:8px;min-height:300px">Generative AI Studio Panel Content</div>';
    var genCases = {};
    for (var bot of [true, false]) {
      if (win.HX && win.HX.toggleAssistantBottomDock) win.HX.toggleAssistantBottomDock(bot, true);
      app.classList.add('gen-open');
      genEl.hidden = false;
      await wait(60);
      var appbarR = rect(d.getElementById('appNav'));
      var topR = rect(d.querySelector('.topbar'));
      var gR = rect(genEl);
      var mainR = rect(d.getElementById('main'));
      var cols = getComputedStyle(app).gridTemplateColumns.trim().split(/\s+/);
      genCases[bot ? 'with_bot' : 'no_bot'] = {
        cols: cols.length,
        docSw: d.documentElement.scrollWidth,
        appbarW: appbarR ? appbarR.w : 0,
        topW: topR ? topR.w : 0,
        mainH: mainR ? mainR.h : 0,
        ovAppbar: ov(appbarR, gR),
        ovTop: ov(topR, gR),
        genW: gR ? gR.w : 0,
        genH: gR ? gR.h : 0,
        genR: gR ? gR.r : 999,
        genSw: genEl.scrollWidth,
        genCw: genEl.clientWidth,
      };
    }
    app.classList.remove('gen-open');
    genEl.hidden = true;
    if (win.HX && win.HX.toggleAssistantBottomDock) win.HX.toggleAssistantBottomDock(true, true);
    d.querySelector('#viewTabs [data-view="mixer"]').click();
    await wait(120);
    var mxBar = d.querySelector('.mx-bar');
    var moreBtn = mxBar ? mxBar.querySelector('.hx-more-btn') : null;
    var mx = d.querySelector('.mx');
    var mxR = rect(mx);
    var firstFoot = d.querySelector('.strip .s-foot');
    var footR = rect(firstFoot);
    var cue = checkCue(d);
    return {
      rv: rv,
      gen: genCases,
      mxBarSw: mxBar ? mxBar.scrollWidth : 0,
      mxBarCw: mxBar ? mxBar.clientWidth : 0,
      moreR: moreBtn ? rect(moreBtn).r : 0,
      mxSh: mx ? mx.scrollHeight : 0,
      mxCh: mx ? mx.clientHeight : 0,
      footB: footR ? footR.b : 999,
      mxB: mxR ? mxR.b : 0,
      cue: cue,
    };
  });

  out.tablet_1024 = await withFrame(1024, 700, async (win, d, w, h) => {
    var rv = await checkReview(d);
    var smBtn = d.getElementById('btnSimpleMode');
    if (smBtn && d.documentElement.dataset.layoutMode === 'simple') { smBtn.click(); await wait(120); }
    d.querySelector('#viewTabs [data-view="arrange"]').click();
    await wait(80);
    async function measureArrTools() {
      var tools = d.querySelector('.arr-top .arr-tools');
      var arrBtn = d.getElementById('arrangerBtn');
      var more = tools ? tools.querySelector('.hx-more-btn') : null;
      var tR = rect(tools), bR = rect(arrBtn), mR = rect(more);
      return {
        sw: tools ? tools.scrollWidth : 0,
        cw: tools ? tools.clientWidth : 0,
        toolsR: tR ? tR.r : 0,
        arrBtnW: bR ? bR.w : 0,
        arrBtnR: bR ? bR.r : 9999,
        moreR: mR ? mR.r : 0,
      };
    }
    var arrClosed = await measureArrTools();
    var arrBtn = d.getElementById('arrangerBtn');
    if (arrBtn) arrBtn.click();
    await wait(80);
    var arrOpen = await measureArrTools();
    if (arrBtn) arrBtn.click();
    await wait(40);
    d.querySelector('#viewTabs [data-view="mixer"]').click();
    await wait(120);
    var strip = d.querySelector('.strip');
    var stripCs = strip ? getComputedStyle(strip) : null;
    var mx = d.querySelector('.mx');
    var mxRow = mx ? mx.querySelector('.mx-row') : null;
    var sName = strip ? strip.querySelector('.s-name') : null;
    var naturalPad = mxRow ? mxRow.style.paddingBottom : '';
    if (mx && mxRow && mx.scrollHeight <= mx.clientHeight + 80) mxRow.style.paddingBottom = '260px';
    await wait(20);
    var y0 = rect(sName).y;
    if (mx) mx.scrollTop = 140;
    await wait(20);
    var y1 = rect(sName).y;
    var scrollPos = mx ? mx.scrollTop : 0;
    if (mx) mx.scrollTop = 0;
    if (mxRow) mxRow.style.paddingBottom = naturalPad;
    var cue = checkCue(d);
    return {
      rv: rv,
      arrClosed: arrClosed,
      arrOpen: arrOpen,
      overflowX: stripCs ? stripCs.overflowX : '',
      overflowY: stripCs ? stripCs.overflowY : '',
      scrollPos: scrollPos,
      stickyDiff: Math.abs(y1 - y0),
      cue: cue,
    };
  });

  out.desktop_1440 = await withFrame(1440, 900, async (win, d, w, h) => {
    var rv = await checkReview(d);
    var smBtn = d.getElementById('btnSimpleMode');
    if (smBtn && d.documentElement.dataset.layoutMode === 'simple') { smBtn.click(); await wait(120); }
    d.querySelector('#viewTabs [data-view="arrange"]').click();
    await wait(80);
    var zeroNames = [];
    var checkedBr = 0;
    for (var i = 0; ; i++) {
      var cats = [...d.querySelectorAll('.br-cat:not(.br-scan-daws):not(button)')]
        .filter(el => (el.textContent || '').trim().indexOf('Store') !== 0);
      if (i >= cats.length) break;
      cats[i].click();
      await wait(50);
      d.querySelectorAll('.br-popout .br-item .br-name').forEach(el => {
        checkedBr++;
        var r = rect(el);
        if (!r || r.w < 20) zeroNames.push({ text: el.textContent.trim(), w: r ? r.w : 0 });
      });
    }
    var activeCat = d.querySelector('.br-cat.open');
    if (activeCat) activeCat.click();
    await wait(30);

    d.getElementById('btnMidiMap').click();
    await wait(80);
    win.HX.toast('Mapping overlay verification toast', 4000);
    await wait(40);
    var toastEl = d.getElementById('toast');
    var bannerEl = d.getElementById('midiMapBanner');
    var panelEl = d.getElementById('hxMappingPanel');
    var toastR = rect(toastEl), bannerR = rect(bannerEl), panelR = rect(panelEl);
    var btnOverlaps = panelEl ? [...panelEl.querySelectorAll('.hx-map-btn')].filter(b => ov(toastR, rect(b))).length : 0;
    var midiToast = {
      visible: !!(toastEl && !toastEl.hidden),
      hasPanel: !!panelEl,
      hasBanner: !!bannerEl,
      ovBanner: ov(toastR, bannerR),
      ovPanel: ov(toastR, panelR),
      ovBannerPanel: ov(bannerR, panelR),
      ovPanelBtns: btnOverlaps,
    };
    d.getElementById('btnMidiMap').click();
    await wait(40);
    var fakeKeyBanner = d.createElement('div');
    fakeKeyBanner.id = 'keyMapBanner';
    fakeKeyBanner.className = 'key-map-banner';
    fakeKeyBanner.style.cssText = 'position:fixed;left:50%;bottom:54px;transform:translateX(-50%);padding:6px 14px;z-index:950';
    fakeKeyBanner.textContent = 'Key Map Active';
    d.body.appendChild(fakeKeyBanner);
    win.HX.toast('Key banner toast check', 4000);
    await wait(40);
    var keyToastOv = ov(rect(toastEl), rect(fakeKeyBanner));
    fakeKeyBanner.remove();

    d.querySelector('#viewTabs [data-view="arrange"]').click();
    await wait(60);
    var tracks = win.HX.S.session.tracks || [];
    var midiTrack = tracks.find(t => (t.clips || []).some(c => Array.isArray(c.notes)));
    var midiClip = midiTrack ? midiTrack.clips.find(c => Array.isArray(c.notes)) : null;
    if (midiTrack && midiClip) {
      win.HX.S.ui.trackId = midiTrack.id;
      win.HX.S.ui.clipId = midiClip.id;
      win.HX.S.ui.bottom = 'clip';
      win.HX.emit('sel');
      win.HX.emit('bottom');
      await wait(120);
      var tSel = d.querySelector('.pr-tools-sel');
      if (tSel) {
        tSel.value = 'ornament';
        tSel.dispatchEvent(new Event('change', { bubbles: true }));
        await wait(60);
      }
    }
    var prInputs = [...d.querySelectorAll('.pr-tool-panel input[type="number"]')].map(inp => ({
      w: rect(inp).w, sw: inp.scrollWidth, cw: inp.clientWidth,
    }));
    var scaleSel = d.querySelector('.pr-scale-sel');
    var scaleSelW = scaleSel ? rect(scaleSel).w : 0;

    win.HX.S.ui.bottom = 'dev';
    var devTrack = tracks.find(t => !t.isMaster && Array.isArray(t.devices) && t.devices.length) || tracks[0];
    if (devTrack) {
      win.HX.S.ui.trackId = devTrack.id;
      win.HX.emit('sel');
    }
    win.HX.emit('bottom');
    await wait(100);
    var devs = [...d.querySelectorAll('.dev-chain .dev:not(.drum-rack-dev)')]
      .filter(el => !el.querySelector('.drum-rack'))
      .map(el => {
        var b = el.querySelector('.dev-b');
        return {
          title: (el.querySelector('.dev-t b') || {}).textContent || '',
          w: rect(el).w,
          bSw: b ? b.scrollWidth : 0,
          bCw: b ? b.clientWidth : 0,
        };
      });

    d.querySelector('#viewTabs [data-view="mixer"]').click();
    await wait(120);
    var mx = d.querySelector('.mx');
    var foot = d.querySelector('.strip .s-foot');
    var delBtn = d.querySelector('.strip .s-del');
    if (delBtn) delBtn.focus();
    await wait(30);
    var delCs = delBtn ? getComputedStyle(delBtn) : null;
    return {
      rv: rv,
      checkedBr: checkedBr,
      zeroNames: zeroNames,
      midiToast: midiToast,
      keyToastOv: keyToastOv,
      prInputs: prInputs,
      scaleSelW: scaleSelW,
      devs: devs,
      mxSh: mx ? mx.scrollHeight : 0,
      mxCh: mx ? mx.clientHeight : 0,
      footB: foot ? rect(foot).b : 999,
      mxB: mx ? rect(mx).b : 0,
      delOpacity: delCs ? delCs.opacity : '',
      delPointer: delCs ? delCs.pointerEvents : '',
    };
  });

  var p = document.createElement('pre');
  p.id = 'OUT';
  p.textContent = JSON.stringify(out);
  document.body.appendChild(p);
})();
</script></body>""".replace("__SRC__", json.dumps(src))
        with tempfile.TemporaryDirectory() as t:
            page = Path(t) / "harness_batch3.html"
            page.write_text(harness, encoding="utf-8")
            p = subprocess.run(
                [
                    chrome,
                    "--headless=new",
                    "--disable-gpu",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--use-mock-keychain",
                    "--password-store=basic",
                    "--user-data-dir=" + str(Path(t) / "prof"),
                    "--window-size=1600,1000",
                    "--virtual-time-budget=15000",
                    "--allow-file-access-from-files",
                    "--dump-dom",
                    page.as_uri(),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=180,
            )
        m = re.search(r'<pre id="OUT">([^<]*)</pre>', p.stdout)
        self.assertIsNotNone(m, f"headless Chrome gave no measurement (rc={p.returncode}, err={p.stderr[-400:]})")
        out = json.loads(m.group(1))

        # BUG-UI-01 across 390x844, 1024x700, 1440x900 in dark & light themes
        for vp_key in ("phone_390", "tablet_1024", "desktop_1440"):
            vp = out[vp_key]
            self.assertNotIn("err", vp, f"{vp_key} threw JS error: {vp.get('err')}")
            for theme in ("dark", "light"):
                rv = vp["rv"][theme]
                self.assertTrue(rv["hasBar"], f"{vp_key} {theme} #rvGoogleListener missing")
                self.assertGreater(rv["h"], 20, f"{vp_key} {theme} #rvGoogleListener collapsed ({rv['h']}px)")
                self.assertLessEqual(rv["sw"], rv["cw"] + 1, f"{vp_key} {theme} #rvGoogleListener overflowed")
                self.assertLessEqual(rv["modSw"], rv["modCw"] + 1, f"{vp_key} {theme} #rvListenerModels overflowed")
                self.assertEqual(rv["clippedChips"], [], f"{vp_key} {theme} listener chips clipped")
                self.assertFalse(rv["ovEmpty"], f"{vp_key} {theme} #rvGoogleListener overlapped .rv-empty")

        # BUG-UI-02 at 390x844 with & without .as-bottom-dock
        ph = out["phone_390"]
        for mode_key, g in ph["gen"].items():
            self.assertEqual(g["cols"], 1, f"390px gen-open ({mode_key}) created implicit columns")
            self.assertLessEqual(g["docSw"], 390, f"390px gen-open ({mode_key}) overflowed document")
            self.assertGreaterEqual(g["appbarW"], 380, f"390px gen-open ({mode_key}) crushed appbar")
            self.assertGreaterEqual(g["topW"], 380, f"390px gen-open ({mode_key}) crushed topbar")
            self.assertFalse(g["ovAppbar"], f"390px gen-open ({mode_key}) #genSidebar overlapped appbar")
            self.assertFalse(g["ovTop"], f"390px gen-open ({mode_key}) #genSidebar overlapped topbar")
            self.assertGreaterEqual(g["genW"], 380, f"390px gen-open ({mode_key}) #genSidebar clipped horizontally")
            self.assertGreaterEqual(g["genH"], 120, f"390px gen-open ({mode_key}) #genSidebar collapsed vertically")
            self.assertLessEqual(g["genH"], 241, f"390px gen-open ({mode_key}) #genSidebar exceeded mobile max-height cap")
            self.assertGreaterEqual(g["mainH"], 120, f"390px gen-open ({mode_key}) #main collapsed vertically")
            self.assertLessEqual(g["genR"], 390.5, f"390px gen-open ({mode_key}) #genSidebar extended off right")
            self.assertLessEqual(g["genSw"], g["genCw"] + 1, f"390px gen-open ({mode_key}) #genSidebar overflowed")

        # MIX-07 & MIX-11 at 390x844
        self.assertLessEqual(ph["mxBarSw"], ph["mxBarCw"] + 1, "390px .mx-bar overflowed")
        if ph["moreR"]:
            self.assertLessEqual(ph["moreR"], 390.5, "390px .mx-bar More button clipped right edge")
        self.assertLessEqual(ph["mxSh"], ph["mxCh"] + 1, "390px .mx scrolled unexpectedly")
        self.assertLessEqual(ph["footB"], ph["mxB"] + 1, "390px .s-foot clipped off bottom")
        self.assertGreaterEqual(ph["cue"]["masterW"], 85, "390px .strip.master too narrow")
        self.assertLessEqual(ph["cue"]["volSw"], ph["cue"]["volCw"] + 1, "390px .cue-vol-val clipped")
        self.assertLessEqual(ph["cue"]["clkSw"], ph["cue"]["clkCw"] + 1, "390px .cue-click-btn clipped")

        # AS-08, MIX-07/SL-04 sticky, MIX-11 at 1024x700
        tb = out["tablet_1024"]
        for label, arr in (("closed", tb["arrClosed"]), ("arranger_open", tb["arrOpen"])):
            self.assertLessEqual(arr["sw"], arr["cw"] + 1, f"1024px .arr-tools ({label}) overflowed")
            self.assertGreater(arr["arrBtnW"], 40, f"1024px #arrangerBtn ({label}) missing")
            self.assertLessEqual(arr["arrBtnR"], arr["toolsR"] + 0.5, f"1024px #arrangerBtn ({label}) clipped outside .arr-tools")
            if arr["moreR"]:
                self.assertLessEqual(arr["moreR"], arr["toolsR"] + 0.5, f"1024px .hx-more-btn ({label}) clipped outside .arr-tools")
        self.assertEqual(tb["overflowX"], "clip", "1024px .strip overflow-x should be clip for sticky header")
        self.assertEqual(tb["overflowY"], "visible", "1024px .strip overflow-y should be visible")
        self.assertGreaterEqual(tb["scrollPos"], 100, "1024px .mx did not scroll during sticky check")
        self.assertLessEqual(tb["stickyDiff"], 1.0, "1024px .s-name did not stay sticky when .mx scrolled")
        self.assertGreaterEqual(tb["cue"]["masterW"], 85, "1024px .strip.master too narrow")
        self.assertLessEqual(tb["cue"]["volSw"], tb["cue"]["volCw"] + 1, "1024px .cue-vol-val clipped")
        self.assertLessEqual(tb["cue"]["clkSw"], tb["cue"]["clkCw"] + 1, "1024px .cue-click-btn clipped")

        # SM-05, SM-11, SM-12, MIX-07, MIX-13 at 1440x900
        dt = out["desktop_1440"]
        self.assertGreater(dt["checkedBr"], 0, "1440px browser categories yielded no items")
        self.assertEqual(dt["zeroNames"], [], f"1440px browser .br-name crushed: {dt['zeroNames']}")
        mt = dt["midiToast"]
        self.assertTrue(mt["visible"], "1440px #toast missing in MIDI Map mode")
        self.assertTrue(mt["hasPanel"], "1440px #hxMappingPanel missing")
        self.assertTrue(mt["hasBanner"], "1440px #midiMapBanner missing")
        self.assertFalse(mt["ovBanner"], "1440px #toast overlapped #midiMapBanner")
        self.assertFalse(mt["ovPanel"], "1440px #toast overlapped #hxMappingPanel")
        self.assertFalse(mt["ovBannerPanel"], "1440px #midiMapBanner overlapped #hxMappingPanel")
        self.assertEqual(mt["ovPanelBtns"], 0, "1440px #toast overlapped mapping panel buttons")
        self.assertFalse(dt["keyToastOv"], "1440px #toast overlapped #keyMapBanner")
        self.assertGreater(len(dt["prInputs"]), 0, "1440px Piano Roll ornament inputs missing")
        for inp in dt["prInputs"]:
            self.assertGreaterEqual(inp["w"], 68, f"1440px Piano Roll numeric input too narrow: {inp}")
            self.assertLessEqual(inp["sw"], inp["cw"] + 1, f"1440px Piano Roll numeric input clipped: {inp}")
        self.assertGreaterEqual(dt["scaleSelW"], 120, "1440px .pr-scale-sel too narrow")
        self.assertGreater(len(dt["devs"]), 0, "1440px device cards missing")
        for dev in dt["devs"]:
            self.assertLessEqual(dev["w"], 820.5, f"1440px device card exceeded 820px cap: {dev}")
            self.assertLessEqual(dev["bSw"], dev["bCw"] + 1, f"1440px device body overflowed: {dev}")
        self.assertLessEqual(dt["mxSh"], dt["mxCh"] + 1, "1440px .mx scrolled unexpectedly")
        self.assertLessEqual(dt["footB"], dt["mxB"] + 1, "1440px .s-foot clipped off bottom")
        self.assertEqual(dt["delOpacity"], "1", "focused .strip .s-del did not become visible")
        self.assertEqual(dt["delPointer"], "auto", "focused .strip .s-del not pointer-interactive")


class EditingAndMixerSyncTests(unittest.TestCase):
    """Loop, clip-edge and group Solo behaviour of the Arrange, Mixer and transport scripts."""

    JS = DAW / "js"

    def test_a_loop_with_no_length_leaves_the_playhead_running(self):
        from tests.test_daw_keys import TRACKS
        from tests.test_daw_transport_loop import ENGINE, run_js
        r = run_js(self, TRACKS + ENGINE + r"""
HX.S.session.loop = { on: true, start: 8, end: 8 };
HX.T.playing = true; HX.T.rec = false; HX.T.anchorBeat = 7; HX.T.anchorT = 0;
now = 1000; var a = HX.pos();                                    /* 2 beats a second: beat 9 */
now = 2000; var b = HX.pos();                                    /* beat 11 */
print(JSON.stringify({ a: a, b: b, anchor: HX.T.anchorBeat, playing: HX.T.playing }));
""", ["store.js", "transport.js"])
        self.assertEqual(r["a"], 9)                              # NaN prints as null
        self.assertEqual(r["b"], 11)
        self.assertEqual(r["anchor"], 7)                         # no wrap happened
        self.assertTrue(r["playing"])

    def test_a_real_loop_still_wraps(self):
        from tests.test_daw_keys import TRACKS
        from tests.test_daw_transport_loop import ENGINE, run_js
        r = run_js(self, TRACKS + ENGINE + r"""
HX.mcp.connected = false;
HX.S.session.loop = { on: true, start: 8, end: 16 };
HX.T.playing = true; HX.T.rec = false; HX.T.anchorBeat = 14; HX.T.anchorT = 0;
now = 1500; var a = HX.pos();                                    /* beat 17 wraps to 9 */
print(JSON.stringify({ a: a, anchor: HX.T.anchorBeat }));
""", ["store.js", "transport.js"])
        self.assertEqual(r["a"], 9)
        self.assertEqual(r["anchor"], 9)

    def test_trimming_or_splitting_a_clip_without_fades_keeps_its_fades_at_zero(self):
        from tests.test_daw_regions_perf import COMMON_HELPERS, run_js
        r = run_js(self, COMMON_HELPERS + r"""
setupSession([{ id: 't0', name: 'Take', kind: 'audio', clips: [
  { id: 'c1', name: 'take', start: 4, len: 8, offs: 0 },
  { id: 'c2', name: 'verse', start: 20, len: 8, offs: 0 },
  { id: 'c3', name: 'faded', start: 40, len: 8, offs: 0, fadeIn: 6, fadeOut: 6 },
] }]);
var H = HX.opHandlers;
H.regionTrim.apply({ trackId: 't0', key: 'c1' }, { start: 5, len: 6 });
H.regionTrim.apply({ trackId: 't0', key: 'c3' }, { start: 40, len: 4 });
var c1 = HX.findClip('c1').clip, c3 = HX.findClip('c3').clip;
H.regionSplit.apply({ trackId: 't0', key: 'c2' }, 23);
var parts = HX.S.session.tracks[0].clips.filter(function (c) { return String(c.id).indexOf('c2.') === 0; });
print(JSON.stringify({
  trim: [c1.fadeIn, c1.fadeOut, c1.start, c1.len],
  capped: [c3.fadeIn, c3.fadeOut],
  split: parts.map(function (c) { return [c.id, c.start, c.len, c.fadeIn === undefined ? 0 : c.fadeIn, c.fadeOut === undefined ? 0 : c.fadeOut]; }),
}));
""")
        self.assertEqual(r["trim"], [0, 0, 5, 6])                # NaN prints as null
        self.assertEqual(r["capped"], [2, 2])                    # a fade is still capped at half the new length
        self.assertEqual(r["split"], [["c2.1", 20, 3, 0, 0], ["c2.2", 23, 5, 0, 0]])

    MIXER_GROUP = r"""
function makeTrack(id, name) {
  return { id, name, color: '#56a6cf', kind: 'audio', real: true, faderDb: 0, pan: 0, mute: false, solo: false, arm: false,
    sends: [], devices: [], clips: [], meter: { l: -60, r: -60, pk: -60 } };
}
const t0 = makeTrack('t0', 'Kick'), t1 = makeTrack('t1', 'Snare'), t2 = makeTrack('t2', 'Bass');
const bus = makeTrack('bus', 'Drum Bus'); bus.kind = 'bus';
const master = makeTrack('m1', 'Master'); master.isMaster = true;
const grp = { groupId: 1, name: 'Drums', busId: 'bus', members: [{ trackId: 't0' }, { trackId: 't1' }] };
HX.groups = {
  list: [grp],
  ofBus: (t) => (t && t.id === 'bus' ? grp : null),
  ofMember: (t) => (t && (t.id === 't0' || t.id === 't1') ? grp : null),
  ancestors: (t) => (t && (t.id === 't0' || t.id === 't1') ? [grp] : []),
  hidden: () => false,
  decorateStrip: () => {},
  withMembers: () => [],
};
HX.S.session = { name: 'Groups', tempo: 120, sampleRate: 48000, lengthBeats: 64, loop: { on: false, start: 0, end: 16 },
  tracks: [bus, t0, t1, t2], returns: [], master };
HX.S.ui.view = 'mixer';
loadJs('js/mixer.js');
HX.mountMixer();
const soloBtn = (name) => viewMixer.querySelectorAll('.tog').filter((b) => b.getAttribute('aria-label') === 'Solo ' + name)[0];
const state = (name) => { const b = soloBtn(name); return { on: b.classList.contains('on'), inside: b.classList.contains('solo-inside'), pressed: b.getAttribute('aria-pressed') }; };
const setSolo = (t, v) => { t.solo = v; HX.emit('param', { trackId: t.id, param: 'solo', after: v }); };
"""

    def test_a_group_bus_shows_a_solo_inside_the_group(self):
        from tests.test_daw_mixer_perf import HARNESS, _run_node
        r = _run_node((HARNESS % json.dumps(str(DAW))) + self.MIXER_GROUP + r"""
const out = { start: state('Drum Bus') };
out.memberShown = !!soloBtn('Kick');                             /* the Mixer opens with its groups folded */
setSolo(t0, true);  out.memberSoloed = state('Drum Bus'); out.other = state('Bass');
setSolo(bus, true); out.busSoloed = state('Drum Bus');
setSolo(bus, false); setSolo(t0, false); out.cleared = state('Drum Bus');
setSolo(t2, true);  out.outsideSoloed = state('Drum Bus');
console.log(JSON.stringify(out));
""")
        self.assertEqual(r["start"], {"on": False, "inside": False, "pressed": "false"})
        self.assertEqual(r["memberSoloed"], {"on": False, "inside": True, "pressed": "mixed"})
        self.assertFalse(r["memberShown"])                       # so the bus is the only place the solo can show
        self.assertEqual(r["other"], {"on": False, "inside": False, "pressed": "false"})
        self.assertEqual(r["busSoloed"], {"on": True, "inside": False, "pressed": "true"})
        self.assertEqual(r["cleared"], {"on": False, "inside": False, "pressed": "false"})
        self.assertEqual(r["outsideSoloed"], {"on": False, "inside": False, "pressed": "false"})

    def test_clip_edits_do_not_resync_mixer_strips(self):
        from tests.test_daw_mixer_perf import HARNESS, _run_node
        r = _run_node((HARNESS % json.dumps(str(DAW))) + self.MIXER_GROUP + r"""
const strip = viewMixer.querySelectorAll('.strip').filter((s) => s.querySelectorAll('.tog').indexOf(soloBtn('Bass')) >= 0)[0];
let syncs = 0;
const toggle = strip.classList.toggle.bind(strip.classList);
strip.classList.toggle = (c, f) => { if (c === 'sel') syncs++; return toggle(c, f); };
const emit = (param) => { const n = syncs; HX.emit('param', { trackId: 't2', param, key: 'c1', after: {} }); return syncs - n; };
const out = {};
['regionMove', 'regionTrim', 'regionSplit', 'clipGain', 'clipFadeIn', 'midiNotes', 'warp', 'devParam'].forEach((p) => { out[p] = emit(p); });
t2.mute = true; out.mute = emit('mute');
console.log(JSON.stringify(out));
""")
        for clip_param in ("regionMove", "regionTrim", "regionSplit", "clipGain", "clipFadeIn", "midiNotes", "warp", "devParam"):
            self.assertEqual(r[clip_param], 0, clip_param)
        self.assertGreaterEqual(r["mute"], 1)                    # a mixer change still reaches the strip

    def test_drag_handlers_skip_pointer_moves_that_change_nothing(self):
        arrange = (self.JS / "arrange.js").read_text(encoding="utf-8")
        self.assertIn("lastPickSig", arrange)                    # box selection: one 'select' per changed set
        self.assertIn("emitLoopSoon()", arrange)                 # loop drag: one transport refresh a frame
        self.assertIn("ls + 4", arrange)                         # a dragged loop is never zero-length
        self.assertIn("if (t && op.param === 'solo') syncSoloAncestors(t);", arrange)
        self.assertIn("A.groupSoloInside = groupSoloInside", arrange.replace("A.groupSoloInside=groupSoloInside", "A.groupSoloInside = groupSoloInside"))
        roll = (self.JS / "pianoroll.js").read_text(encoding="utf-8")
        self.assertIn("function hoverNote(", roll)               # hovering no longer hit-tests every note per move
        self.assertIn("stepKey === lastStepKey", roll)
        clips = (self.JS / "clips.js").read_text(encoding="utf-8")
        self.assertIn("cv._mGen !== mixMeterGen", clips)         # Session meters re-measure after the mix bar resizes
        self.assertNotIn("meterJobs = []", clips)                # no per-frame job list
        auto = (self.JS / "automation.js").read_text(encoding="utf-8")
        self.assertRegex(auto, r"addEventListener\('pointercancel', cancel\)")


if __name__ == "__main__":
    unittest.main()
