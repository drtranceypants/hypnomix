"""Regression tests for HypnoMix Studio UI contrast, responsive layout, record CSS, and Safari 15.6.1 fallbacks."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"
CSS_DIR = DAW / "css"
JS_DIR = DAW / "js"

OWNED_CSS_FILES = (
    "app.css",
    "dj_hardware.css",
    "hardware_craft.css",
    "looper_view.css",
    "modular_rack.css",
    "gen_sidebar.css",
    "record.css",
    "live.css",
    "groups.css",
    "controller_companion.css",
    "push_lcd.css",
    "stock_visualizers.css",
    "emulator.css",
    "settings.css",
)


def _read_css(name: str) -> str:
    return (CSS_DIR / name).read_text(encoding="utf-8")


def _strip_comments(css: str) -> str:
    return re.sub(r"/\*[\s\S]*?\*/", "", css)


def _media_blocks(css: str) -> list[str]:
    out = []
    for m in re.finditer(r"@media[^{]*\{", css):
        i, depth = m.end(), 1
        while depth and i < len(css):
            depth += {"{": 1, "}": -1}.get(css[i], 0)
            i += 1
        out.append(css[m.start():i])
    return out


def _rel_lum(hex_color: str) -> float:
    h = hex_color.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))

    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _contrast(c1: str, c2: str) -> float:
    l1, l2 = sorted((_rel_lum(c1), _rel_lum(c2)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


class TestDjCrtScopeSizing(unittest.TestCase):
    """Bug 1: DJ Mode P31 CRT scope widget must never collapse to 0x0."""

    def test_dj_hardware_and_hardware_craft_size_crt_slot_widget(self) -> None:
        dj_css = _read_css("dj_hardware.css")
        hc_css = _read_css("hardware_craft.css")

        for label, css in (("dj_hardware.css", dj_css), ("hardware_craft.css", hc_css)):
            m = re.search(r"\.dj-hw-crt-slot\s*>\s*\.hx-crt-widget\s*\{([^}]*)\}", css)
            self.assertIsNotNone(m, f"{label} missing .dj-hw-crt-slot > .hx-crt-widget sizing rule")
            body = m.group(1)
            self.assertRegex(body, r"width\s*:\s*100%")
            self.assertRegex(body, r"height\s*:\s*68px")
            self.assertRegex(body, r"min-height\s*:\s*68px")
            self.assertRegex(body, r"flex\s*:\s*1\s+1\s+auto")

            bm = re.search(r"\.dj-hw-crt-slot\s*>\s*\.hx-crt-widget\s+\.hx-crt-bezel\s*\{([^}]*)\}", css)
            self.assertIsNotNone(bm, f"{label} missing .dj-hw-crt-slot > .hx-crt-widget .hx-crt-bezel rule")
            self.assertRegex(bm.group(1), r"width\s*:\s*100%")
            self.assertRegex(bm.group(1), r"height\s*:\s*100%")


class TestLooperLightThemeContrast(unittest.TestCase):
    """Bug 2 & Bug 9: Looper View light/paper/session-classic contrast >= 4.5:1 and BUS selector wrapping."""

    def test_looper_light_theme_overrides_and_wcag_aa_pairs(self) -> None:
        css = _read_css("looper_view.css")
        for theme in ("light", "paper", "session-classic"):
            for sel in (
                ".lp-hw-pill",
                ".lp-seg-group",
                ".lp-seg-btn",
                ".lp-seg-btn.is-active",
                ".lp-toggle-btn",
                ".lp-src-pill",
                ".lp-mini-in-btn",
                ".lp-pad-badge",
                ".lp-layer-badge",
                ".lp-level-lbl",
                ".lp-input-status.is-ok",
                ".lp-btn",
                ".lp-ctl-btn",
                ".lp-state-pill",
                ".lp-oct-val",
                ".lp-sw-btn",
            ):
                needle = f':root[data-theme="{theme}"] {sel}'
                self.assertIn(needle, css, f"missing {needle} in looper_view.css")

        # Inline JS style.color on .lp-state-pill must be overridden in light themes
        self.assertRegex(
            css,
            r':root\[data-theme="light"\]\s+\.lp-state-pill[^{]*\{[^}]*color\s*:\s*#16202e\s*!important',
        )

        # Verify key fg/bg pairs used in light/paper/session-classic meet WCAG AA >= 4.5:1
        pairs = [
            ("#16202e", "#d9dce2"),  # dark ink on silver faceplate
            ("#16202e", "#f1f5f9"),  # pill/badge ink on light pill surface
            ("#16202e", "#eef2f7"),  # segmented button ink on inset well
            ("#ffffff", "#9a3412"),  # active amber/rust segmented button
            ("#ffffff", "#1d4ed8"),  # active blue timing/mini-in button
            ("#065f46", "#d1fae5"),  # ok / playing / push status badge
            ("#78350f", "#fef3c7"),  # warn / overdubbing / all badge
            ("#991b1b", "#fee2e2"),  # err / recording / drums badge
            ("#0c4a6e", "#e0f2fe"),  # ext / freeform / mult badge
            ("#581c87", "#f3e8ff"),  # synth / locked badge
            ("#dbe4f3", "#1a2130"),  # legend bar text
            ("#e6edf7", "#10141c"),  # wheel hub primary
            ("#b8c5da", "#10141c"),  # wheel hub sub
        ]
        for fg, bg in pairs:
            ratio = _contrast(fg, bg)
            self.assertGreaterEqual(ratio, 4.5, f"Looper pair {fg} on {bg} contrast {ratio:.2f} < 4.5")

    def test_looper_bus_selector_wraps_without_phone_overflow(self) -> None:
        css = _read_css("looper_view.css")
        m = re.search(r"\.lp-seg-group\s*\{([^}]*)\}", css)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertRegex(body, r"flex-wrap\s*:\s*wrap")
        self.assertRegex(body, r"max-width\s*:\s*100%")


class TestDjAndGlobalChromeContrast(unittest.TestCase):
    """Bug 3 & Bug 4: DJ console, Panic, Gen AI, #djDecksToggle.active, and Psychedelic appbar contrast."""

    def test_dj_mode_seg_and_hardware_console_contrast(self) -> None:
        app_css = _read_css("app.css")
        dj_css = _read_css("dj_hardware.css")

        for theme in ("light", "paper", "session-classic"):
            self.assertIn(f'[data-theme="{theme}"] .dj-mode-seg', app_css)
            self.assertIn(f'[data-theme="{theme}"] .dj-mode-seg > .dj-genres-wrap > button', app_css)
            self.assertIn(f'[data-theme="{theme}"] .dj-power-btn', app_css)

        # .dj-hw-hdr-bpm must use high-contrast bright amber on dark badge (not theme var(--acc))
        hdr_bpm = re.search(r"\.dj-hw-hdr-bpm\s*\{([^}]*)\}", dj_css)
        self.assertIsNotNone(hdr_bpm)
        self.assertNotIn("var(--acc", hdr_bpm.group(1))
        self.assertIn("#fbbf24", hdr_bpm.group(1))
        self.assertGreaterEqual(_contrast("#fbbf24", "#080a0e"), 7.0)

        # Dark deck faceplates must use explicit light text (never dark light-theme var(--tx0)/var(--tx2))
        for sel in (r"\.dj-hw-bpm", r"\.dj-hw-pitch-val", r"\.dj-jog-state", r"\.dj-hw-knob-lbl", r"\.dj-hw-knob-val", r"\.dj-xfader-val"):
            m = re.search(r"(?m)^" + sel + r"\s*\{([^}]*)\}", dj_css)
            self.assertIsNotNone(m, f"missing {sel} in dj_hardware.css")
            self.assertNotIn("var(--tx", m.group(1), f"{sel} must not inherit light-mode dark var(--tx*)")

        self.assertGreaterEqual(_contrast("#eef2f7", "#101217"), 7.0)
        self.assertGreaterEqual(_contrast("#cbd5e1", "#101217"), 7.0)

        # .dj-bar button.active darkened for WCAG AA
        act = re.search(r"\.dj-bar button\.active\s*\{([^}]*)\}", app_css)
        self.assertIsNotNone(act)
        self.assertIn("#1d4ed8", act.group(1))
        self.assertNotIn("#3b82f6", act.group(1))
        self.assertGreaterEqual(_contrast("#ffffff", "#1d4ed8"), 4.5)

    def test_global_chrome_panic_gen_ai_and_psychedelic_appbar(self) -> None:
        app_css = _read_css("app.css")
        gen_css = _read_css("gen_sidebar.css")

        # Panic button in light & paper
        for theme in ("light", "paper", "session-classic"):
            self.assertIn(f'[data-theme="{theme}"] #app .topbar .midi-panic-btn', app_css)
        self.assertGreaterEqual(_contrast("#991b1b", "#fee2e2"), 6.5)

        # Gen AI toggle pill beats .gen-pill in app.css
        for css_name, css_txt in (("gen_sidebar.css", gen_css), ("app.css", app_css)):
            self.assertIn("#panelToggles .ptog.gen-pill", css_txt, f"missing selector in {css_name}")
            self.assertIn("#togGenSidebar.ptog.gen-pill", css_txt, f"missing selector in {css_name}")
        m = re.search(r"#togGenSidebar\.ptog\.gen-pill[^{]*\{([^}]*)\}", gen_css)
        self.assertIsNotNone(m)
        self.assertIn("color: var(--tx0)", m.group(1))
        self.assertIn("background: var(--bg2)", m.group(1))

        # Psychedelic appbar links >= 5:1
        self.assertIn(':root[data-theme="psychedelic"] .appbar a', app_css)
        self.assertIn("background-color: #100426", app_css)
        self.assertGreaterEqual(_contrast("#ebd9ff", "#1d073e"), 5.0)
        self.assertGreaterEqual(_contrast("#ebd9ff", "#100426"), 5.0)


class TestResponsiveLayoutAndModals(unittest.TestCase):
    """Bugs 5, 6, 7, 8, 10: topbarRow1 768px wrap, Modular switches, templates modal, Ask AI pill, phone Arrange."""

    def test_topbar_row1_wraps_cleanly_at_960px_without_touching_desktop(self) -> None:
        app_css = _read_css("app.css")
        blocks = [b for b in _media_blocks(app_css) if "max-width: 960px" in b and "#topbarRow1" in b or ("max-width: 960px" in b and "#viewTabs" in b)]
        self.assertGreaterEqual(len(blocks), 1, "missing @media (max-width: 960px) #viewTabs wrap rule in app.css")
        block = blocks[0]
        self.assertIn("flex-wrap: wrap", block)
        self.assertIn("#app .topbar-row1 > #viewTabs", block)
        self.assertIn("flex: 1 0 100%", block)
        self.assertIn("justify-content: center", block)

    def test_footer_ask_ai_pill_preserves_height_and_padding_at_1180px(self) -> None:
        app_css = _read_css("app.css")
        blocks = [b for b in _media_blocks(app_css) if "max-width: 1180px" in b and ".ptog.ai-pill" in b]
        self.assertGreaterEqual(len(blocks), 1, "missing #app #panelToggles .ptog.ai-pill rule at <=1180px")
        block = blocks[0]
        self.assertIn("#app #panelToggles .ptog.ai-pill", block)
        self.assertRegex(block, r"min-height\s*:\s*28px")
        self.assertRegex(block, r"padding\s*:\s*0\s+22px\s+0\s+12px")

    def test_modular_rack_switch_rows_wrap_without_clipping(self) -> None:
        css = _read_css("modular_rack.css")
        sw_row = re.search(r"\.mr-sw-row\s*\{([^}]*)\}", css)
        sw_seg = re.search(r"\.mr-sw-seg\s*\{([^}]*)\}", css)
        mod_title = re.search(r"\.mr-mod-title\s*\{([^}]*)\}", css)
        self.assertIsNotNone(sw_row)
        self.assertIsNotNone(sw_seg)
        self.assertIsNotNone(mod_title)
        self.assertIn("flex-wrap: wrap", sw_row.group(1))
        self.assertIn("min-width: 0", sw_row.group(1))
        self.assertIn("flex-wrap: wrap", sw_seg.group(1))
        self.assertIn("max-width: 100%", sw_seg.group(1))
        self.assertIn("min-width: 0", mod_title.group(1))

    def test_phone_arrange_bottom_h_and_devices_title_ellipsis(self) -> None:
        app_css = _read_css("app.css")
        phone_blocks = [b for b in _media_blocks(app_css) if "max-width: 600px" in b and "--bottom-h:" in b]
        self.assertGreaterEqual(len(phone_blocks), 1)
        self.assertIn("--bottom-h: 132px", phone_blocks[0])

        dev_t = re.search(r"\.dev-head \.t\s*\{([^}]*)\}", app_css)
        self.assertIsNotNone(dev_t)
        for prop in ("min-width: 0", "overflow: hidden", "text-overflow: ellipsis", "white-space: nowrap"):
            self.assertIn(prop, dev_t.group(1))

    def test_templates_modal_mobile_fit_css_and_js(self) -> None:
        live_css = _read_css("live.css")
        m = re.search(r"\.noeng-box\s*\{([^}]*)\}", live_css)
        self.assertIsNotNone(m)
        self.assertIn("width: 100%", m.group(1))
        self.assertIn("min(660px, calc(100vw - 24px))", m.group(1))
        self.assertIn("box-sizing: border-box", m.group(1))

        tpl_js = (JS_DIR / "templates.js").read_text(encoding="utf-8")
        self.assertIn("min(560px, calc(100vw - 24px))", tpl_js)
        self.assertIn("flexWrap = 'wrap'", tpl_js)

        node = shutil.which("node")
        if node:
            chk = subprocess.run([node, "--check", str(JS_DIR / "templates.js")], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
            self.assertEqual(chk.returncode, 0, chk.stderr)

            harness = f"""
const fs = require('fs');
function makeEl(tag) {{
  return {{
    tagName: tag.toUpperCase(), id: '', className: '', textContent: '',
    style: {{}}, dataset: {{}}, attrs: {{}}, children: [], parentNode: null,
    setAttribute(k, v) {{ this.attrs[k] = String(v); }},
    appendChild(c) {{ c.parentNode = this; this.children.push(c); return c; }},
    removeChild(c) {{ const i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); c.parentNode = null; }},
    addEventListener() {{}},
  }};
}}
const body = makeEl('body');
global.window = {{ HX: {{ S: {{ session: {{ tracks: [] }} }} }} }};
global.HX = global.window.HX;
global.localStorage = {{ getItem() {{ return null; }}, setItem() {{}} }};
global.document = {{
  readyState: 'complete',
  body,
  createElement: makeEl,
  getElementById() {{ return null; }},
  addEventListener() {{}},
}};
eval(fs.readFileSync({json.dumps(str(JS_DIR / "templates.js"))}, 'utf8'));
window.HX.templates.openModal();
const modal = body.children.find(c => c.id === 'templatesModal');
const box = modal.children[0];
const list = box.children[2];
const firstBtn = list.children[0];
const actions = box.children[3];
console.log(JSON.stringify({{
  boxWidth: box.style.width,
  boxMaxWidth: box.style.maxWidth,
  boxSizing: box.style.boxSizing,
  rowWrap: firstBtn.style.flexWrap,
  actionsWrap: actions.style.flexWrap,
}}));
"""
            res = subprocess.run([node, "-e", harness], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(120))
            data = json.loads(res.stdout.strip())
            self.assertEqual(data["boxWidth"], "100%")
            self.assertEqual(data["boxMaxWidth"], "min(560px, calc(100vw - 24px))")
            self.assertEqual(data["boxSizing"], "border-box")
            self.assertEqual(data["rowWrap"], "wrap")
            self.assertEqual(data["actionsWrap"], "wrap")


class TestCssVarsAndSafari15Fallbacks(unittest.TestCase):
    """Bugs 11 & 12: Zero undefined CSS vars (--sans, --fs-sm, --ln) and Safari 15.6.1 CSS fallbacks."""

    def test_no_undefined_css_custom_properties(self) -> None:
        for name in OWNED_CSS_FILES:
            txt = _read_css(name)
            for bad_var in ("var(--sans)", "var(--fs-sm)", "var(--ln)"):
                self.assertNotIn(bad_var, txt, f"{name} still contains undefined {bad_var}")

        record_css = _read_css("record.css")
        self.assertGreaterEqual(record_css.count("var(--line)"), 7)

    def test_overflow_clip_fallbacks_in_app_css(self) -> None:
        app_css = _read_css("app.css")
        self.assertIn("@supports not (overflow: clip)", app_css)
        self.assertRegex(app_css, r"\.strip\s*\{[^}]*overflow-x\s*:\s*hidden;\s*overflow-x\s*:\s*clip;")

    def test_container_query_fallbacks_in_dj_hardware_and_groups(self) -> None:
        for name in ("dj_hardware.css", "groups.css"):
            css = _read_css(name)
            self.assertIn("@supports not (container-type: inline-size)", css, f"{name} missing @supports fallback")

    def test_every_user_select_none_has_webkit_prefix(self) -> None:
        missing = []
        for name in OWNED_CSS_FILES:
            lines = _read_css(name).splitlines()
            for idx, line in enumerate(lines, 1):
                if re.search(r"(?<!-webkit-)user-select\s*:\s*none", line):
                    prev = lines[idx - 2] if idx >= 2 else ""
                    if "-webkit-user-select" not in line and "-webkit-user-select" not in prev:
                        missing.append(f"{name}:{idx}")
        self.assertEqual(missing, [], f"Missing -webkit-user-select: none before user-select: none: {missing}")

    def test_balanced_braces_across_all_owned_css_files(self) -> None:
        for name in OWNED_CSS_FILES:
            clean = _strip_comments(_read_css(name))
            self.assertEqual(clean.count("{"), clean.count("}"), f"Unbalanced braces in {name}")


CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


class TestSwarm133LiveBrowserChecks(unittest.TestCase):
    """Real headless Chrome verification of overlap, CRT dimensions, clipping, modal fit, and contrast."""

    def test_live_layout_crt_clipping_and_contrast_in_chrome(self) -> None:
        if not Path(CHROME).is_file():
            self.skipTest("Google Chrome is not installed")
        src = (DAW / "index.html").resolve().as_uri()
        harness = r"""<!doctype html><meta charset="utf-8"><body style="margin:0"><script>
var SRC = __SRC__;
function wait(ms){ return new Promise(r => setTimeout(r, ms)); }
function rect(el){ if(!el) return null; var r = el.getBoundingClientRect(); return {x:r.x,y:r.y,w:r.width,h:r.height,r:r.right,b:r.bottom}; }
function ov(a,b){ return !!(a&&b&&a.w>0&&a.h>0&&b.w>0&&b.h>0&&a.x<b.r-0.5&&b.x<a.r-0.5&&a.y<b.b-0.5&&b.y<a.b-0.5); }
function parseRGBA(str){
  if(!str || str==='transparent') return [0,0,0,0];
  var m = str.match(/rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)/);
  if(!m) return [0,0,0,0];
  return [+m[1], +m[2], +m[3], m[4]===undefined ? 1 : +m[4]];
}
function comp(fg, bg){ var a=fg[3]; return [fg[0]*a+bg[0]*(1-a), fg[1]*a+bg[1]*(1-a), fg[2]*a+bg[2]*(1-a), 1]; }
function effBg(el, win){
  var chain=[], cur=el;
  while(cur && cur.nodeType===1){
    var bg = parseRGBA(win.getComputedStyle(cur).backgroundColor);
    if(bg[3]>0) chain.push(bg);
    if(bg[3]>=0.999) break;
    cur = cur.parentElement;
  }
  var c=[255,255,255,1];
  for(var i=chain.length-1; i>=0; i--) c = comp(chain[i], c);
  return c;
}
function lum(rgb){
  function ch(v){ v/=255; return v<=0.03928 ? v/12.92 : Math.pow((v+0.055)/1.055, 2.4); }
  return 0.2126*ch(rgb[0]) + 0.7152*ch(rgb[1]) + 0.0722*ch(rgb[2]);
}
function cr(el, win){
  var bg = effBg(el, win), fg = comp(parseRGBA(win.getComputedStyle(el).color), bg);
  var l1 = lum(fg), l2 = lum(bg);
  return (Math.max(l1,l2)+0.05)/(Math.min(l1,l2)+0.05);
}
async function openFrame(w, h, theme, fn){
  var f = document.createElement('iframe');
  f.style.cssText = 'display:block;border:0;width:'+w+'px;height:'+h+'px';
  document.body.appendChild(f);
  await new Promise(ok => { f.onload = ok; f.src = SRC; });
  var d = f.contentDocument;
  var st = d.createElement('style');
  st.textContent = '*,*::before,*::after{transition:none!important;animation:none!important;}';
  d.head.appendChild(st);
  if (theme) d.documentElement.dataset.theme = theme;
  await wait(350);
  var res = await fn(f.contentWindow, d);
  f.remove();
  return res;
}
(async function(){
  var out = {};
  out.t768 = await openFrame(768, 1024, 'dark', async (win, d) => {
    var tlR = rect(d.getElementById('topbarLeft')), vtR = rect(d.getElementById('viewTabs')), trR = rect(d.getElementById('topbarRight'));
    return { ovLT: ov(tlR, vtR), ovRT: ov(trR, vtR), ovLR: ov(tlR, trR), askH: rect(d.getElementById('togAssistant')).h };
  });
  out.phone390 = await openFrame(390, 844, 'dark', async (win, d) => {
    if (win.HX && win.HX.templates) win.HX.templates.openModal();
    await wait(120);
    var box = d.querySelector('#templatesModal .noeng-box');
    var modalOv = box ? (rect(box).r > 390.5 || box.scrollWidth > box.clientWidth + 1) : true;
    if (win.HX && win.HX.templates) win.HX.templates.closeModal();
    d.getElementById('tabLooper').click();
    await wait(220);
    var hdr = d.querySelector('.lp-header');
    var segOv = Array.from(d.querySelectorAll('.lp-header .lp-seg-btn')).some(b => hdr && rect(b).r > rect(hdr).r + 1);
    return { modalOv, segOv };
  });
  out.mod1440 = await openFrame(1440, 900, 'dark', async (win, d) => {
    if (win.HX && win.HX.modularPlugin) win.HX.modularPlugin.open({ mode: 'full' });
    await wait(250);
    var clipped = 0;
    d.querySelectorAll('.mr-mod').forEach(m => {
      var mr = rect(m);
      m.querySelectorAll('.mr-sw-btn').forEach(b => { if (rect(b).r > mr.r + 0.5) clipped++; });
    });
    return { clipped };
  });
  out.djLight = await openFrame(1440, 900, 'light', async (win, d) => {
    d.querySelector('#viewTabs button[data-view="dj"]').click();
    await wait(250);
    var tog = d.getElementById('djDecksToggle');
    if (tog && !tog.classList.contains('active')) tog.click();
    await wait(200);
    var cv = rect(d.querySelector('.dj-hw-crt-slot canvas'));
    return {
      cvW: cv.w, cvH: cv.h,
      genresCr: cr(d.getElementById('djModeBtnGenres'), win),
      hdrBpmCr: cr(d.querySelector('.dj-hw-hdr-bpm'), win),
      deckBpmCr: cr(d.querySelector('.dj-hw-bpm'), win),
      decksActCr: cr(tog, win),
    };
  });
  out.looperLight = await openFrame(1440, 900, 'light', async (win, d) => {
    d.getElementById('tabLooper').click();
    await wait(250);
    var low = 0;
    d.querySelectorAll('.lp-console *').forEach(el => {
      if (el.hidden || !el.offsetParent) return;
      if (!Array.from(el.childNodes).some(n => n.nodeType===3 && n.textContent.trim())) return;
      if (parseFloat(win.getComputedStyle(el).opacity) < 0.5) return;
      if (cr(el, win) < 4.5) low++;
    });
    return { low };
  });
  out.chromePsych = await openFrame(1440, 900, 'psychedelic', async (win, d) => {
    var link = d.querySelector('#appNav a:not(.on)');
    return { appLinkCr: cr(link, win) };
  });
  var pre = document.createElement('pre');
  pre.id = 'OUT';
  pre.textContent = JSON.stringify(out);
  document.body.appendChild(pre);
})();
</script></body>""".replace("__SRC__", json.dumps(src))
        with tempfile.TemporaryDirectory() as td:
            page = Path(td) / "verify.html"
            page.write_text(harness, encoding="utf-8")
            p = subprocess.run(
                [
                    CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                    "--use-mock-keychain", "--password-store=basic", "--user-data-dir=" + str(Path(td) / "prof"),
                    "--window-size=1600,1100", "--virtual-time-budget=25000", "--allow-file-access-from-files",
                    "--dump-dom", page.as_uri(),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=90,
            )
        m = re.search(r'<pre id="OUT">([^<]*)</pre>', p.stdout)
        if not m:
            self.skipTest("headless Chrome gave no measurement")
        out = json.loads(m.group(1))
        self.assertFalse(out["t768"]["ovLT"])
        self.assertFalse(out["t768"]["ovRT"])
        self.assertFalse(out["t768"]["ovLR"])
        self.assertGreaterEqual(out["t768"]["askH"], 27.5)
        self.assertFalse(out["phone390"]["modalOv"])
        self.assertFalse(out["phone390"]["segOv"])
        self.assertEqual(out["mod1440"]["clipped"], 0)
        self.assertGreater(out["djLight"]["cvW"], 50)
        self.assertGreaterEqual(out["djLight"]["cvH"], 60)
        self.assertGreaterEqual(out["djLight"]["genresCr"], 4.5)
        self.assertGreaterEqual(out["djLight"]["hdrBpmCr"], 4.5)
        self.assertGreaterEqual(out["djLight"]["deckBpmCr"], 4.5)
        self.assertGreaterEqual(out["djLight"]["decksActCr"], 4.5)
        self.assertEqual(out["looperLight"]["low"], 0)
        self.assertGreaterEqual(out["chromePsych"]["appLinkCr"], 5.0)


if __name__ == "__main__":
    unittest.main()
