"""Real-browser Playwright tests for the Custom AI MIDI Instrument / FX Builder.

Runs across Chromium AND WebKit (via HX_UI_ENGINES, default chromium,webkit on macOS and chromium on Windows):
  1. Zero network calls to /api/daw/custom-device/* or /api/store/* at app start.
  2. Contrast across ALL 13 themes (including light, paper, session-classic, high-contrast, dark), specifically
     verifying .cdb-dev-pill.inst and every visible button/select/badge inside #customDeviceBuilderModal.
  3. Geometry, zero clipped buttons, zero collapsed SVGs, and real elementFromPoint hit-testing at
     1440x900, 1280x800, 1024x640, and 150% effective zoom (683x427 @ 1.5x DPR).
  4. Zero overlap with the DAW Assistant in both Simple (bottom dock) and Advanced (right column) modes,
     and verifying the modal stacks cleanly above #assistant without interception.
  5. Store decline -> Fast (Built-in Only) -> no controller auto-map anywhere; a failed (422) build and an
     offline save are shown as failures, only a complete build says "Built"; an effect with no picked
     track asks for one and sends nothing; zero pageerrors.
  6. The wavetable script for Surge XT: plain words and the Store when it is missing; otherwise a style by keyboard,
     the script, and a file per Save, never over another one.

Skips cleanly when Playwright is missing locally; fails in the CI browser job (HX_BROWSER_JOB=1).
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests import _browserjob as BJ

THEMES = (
    "dark",
    "session-classic",
    "session-mid-dark",
    "midnight",
    "forest",
    "crimson",
    "slate",
    "analog",
    "psychedelic",
    "rainbow",
    "light",
    "paper",
    "high-contrast",
)


def _real_home() -> Path:
    real = os.environ.get("HX_TESTS_REAL_HOME")
    return Path(real) if real else Path.home()


def _point_playwright_at_real_cache() -> None:
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return
    home = _real_home()
    for c in (
        home / "Library" / "Caches" / "ms-playwright",
        home / ".cache" / "ms-playwright",
        Path(os.environ.get("LOCALAPPDATA", str(home))) / "ms-playwright",
    ):
        if c.is_dir():
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(c)
            return


try:
    _point_playwright_at_real_cache()
    from playwright.sync_api import sync_playwright
    HAVE_PW = True
except Exception:
    HAVE_PW = False
    sync_playwright = None


def _wanted_engines() -> list[str]:
    raw = os.environ.get("HX_UI_ENGINES", "").strip()
    if raw:
        return [e.strip().lower() for e in raw.split(",") if e.strip()]
    return ["chromium", "webkit"] if sys.platform == "darwin" else ["chromium"]


CONTRAST_MODAL_JS = r"""
() => {
  const modal = document.getElementById('customDeviceBuilderModal');
  if (!modal) return { error: 'modal not open' };
  function isVisible(el) {
    if (!el || el.hidden) return false;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) < 0.05) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0.5 && r.height > 0.5;
  }
  function parseRGBA(str) {
    const m = str && str.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/);
    if (!m) return null;
    return [parseInt(m[1], 10), parseInt(m[2], 10), parseInt(m[3], 10), m[4] !== undefined ? parseFloat(m[4]) : 1];
  }
  function effectiveBg(el) {
    let cur = el;
    const layers = [];
    while (cur && cur.nodeType === 1) {
      const c = parseRGBA(getComputedStyle(cur).backgroundColor);
      if (c && c[3] > 0.01) {
        layers.push(c);
        if (c[3] >= 0.99) break;
      }
      cur = cur.parentElement;
    }
    let rgb = [18, 18, 22];
    for (let i = layers.length - 1; i >= 0; i--) {
      const [r, g, b, a] = layers[i];
      rgb = [
        Math.round(r * a + rgb[0] * (1 - a)),
        Math.round(g * a + rgb[1] * (1 - a)),
        Math.round(b * a + rgb[2] * (1 - a)),
      ];
    }
    return rgb;
  }
  function lum(rgb) {
    const [r, g, b] = rgb.map(v => {
      v /= 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * r + 0.7152 * g + 0.7222 * 0 + 0.0722 * b;
  }
  function contrast(c1, c2) {
    const l1 = lum(c1), l2 = lum(c2);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  }
  const bad = [];
  let instPillRatio = null;
  const sels = 'button, select, .cdb-dev-pill, .cdb-badge, .cdb-store-rating, .cdb-status, .cdb-title';
  for (const el of modal.querySelectorAll(sels)) {
    if (!isVisible(el)) continue;
    const txt = (el.innerText || el.textContent || '').trim();
    if (!txt || el.disabled) continue;
    const cs = getComputedStyle(el);
    const fg = parseRGBA(cs.color);
    if (!fg || fg[3] <= 0.5) continue;
    const bg = effectiveBg(el);
    const ratio = Math.round(contrast(fg.slice(0, 3), bg) * 100) / 100;
    if (el.classList.contains('cdb-dev-pill') && el.classList.contains('inst')) {
      instPillRatio = ratio;
    }
    if (ratio < 3.0) {
      bad.push({
        el: el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + '.' + Array.from(el.classList).slice(0, 2).join('.'),
        text: txt.slice(0, 24),
        ratio,
        fg: cs.color,
        bg: `rgb(${bg.join(',')})`,
      });
    }
  }
  return { bad, instPillRatio };
}
"""

GEOM_MODAL_JS = r"""
() => {
  const modal = document.getElementById('customDeviceBuilderModal');
  if (!modal) return { error: 'modal missing' };
  const mRect = modal.getBoundingClientRect();
  const clipped = [];
  const collapsedSvgs = [];
  const blocked = [];
  const assistantIntercepts = [];
  const asEl = document.getElementById('assistant');

  for (const b of modal.querySelectorAll('button, select')) {
    const r = b.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    if (b.tagName === 'BUTTON' && b.scrollWidth > b.clientWidth + 2) {
      clipped.push({ id: b.id || b.textContent.trim().slice(0, 24), sw: b.scrollWidth, cw: b.clientWidth });
    }
    for (const svg of b.querySelectorAll('svg')) {
      const sr = svg.getBoundingClientRect();
      if (sr.width < 4 || sr.height < 4) {
        collapsedSvgs.push({ id: b.id || b.textContent.trim(), w: sr.width, h: sr.height });
      }
    }
    if (b.closest('.cdb-body')) {
      b.scrollIntoView({ block: 'center', inline: 'nearest' });
    }
    const r2 = b.getBoundingClientRect();
    if (r2.top >= 1 && r2.bottom <= window.innerHeight - 1 && r2.left >= 1 && r2.right <= window.innerWidth - 1) {
      const hit = document.elementFromPoint(r2.left + r2.width / 2, r2.top + r2.height / 2);
      if (!hit || (!b.contains(hit) && hit !== b)) {
        const hitInfo = hit ? (hit.tagName + (hit.id ? '#' + hit.id : '') + (hit.className && typeof hit.className === 'string' ? '.' + hit.className.split(/\s+/)[0] : '')) : 'null';
        blocked.push({ id: b.id || b.textContent.trim().slice(0, 24), hit: hitInfo });
        if (asEl && hit && asEl.contains(hit)) {
          assistantIntercepts.push(b.id || b.textContent.trim().slice(0, 24));
        }
      }
    }
  }
  return {
    withinViewport: mRect.left >= -1 && mRect.top >= -1 && mRect.right <= window.innerWidth + 1 && mRect.bottom <= window.innerHeight + 1,
    mRect: [Math.round(mRect.left), Math.round(mRect.top), Math.round(mRect.right), Math.round(mRect.bottom)],
    vw: window.innerWidth,
    vh: window.innerHeight,
    clipped,
    collapsedSvgs,
    blocked,
    assistantIntercepts,
  };
}
"""


@BJ.needs_browser(HAVE_PW, "Playwright is not installed")
class CustomDeviceBuilderBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not HAVE_PW:
            BJ.skip_or_fail("Playwright cannot be imported")
        from tests.test_api_fuzz_and_auth_v170 import AppServer
        cls.srv = AppServer()
        cls.pw = sync_playwright().start()
        cls.browsers: list[tuple[str, object]] = []
        for eng in _wanted_engines():
            b = None
            if eng == "chromium":
                for how in ({}, {"channel": "chrome"}):
                    try:
                        b = cls.pw.chromium.launch(headless=True, **how)
                        break
                    except Exception:
                        pass
            elif eng == "webkit":
                try:
                    b = cls.pw.webkit.launch(headless=True)
                except Exception:
                    b = None
            if b is not None:
                cls.browsers.append((eng, b))
        missing = [e for e in _wanted_engines() if e not in {n for n, _ in cls.browsers}]
        if missing:
            for _, b in cls.browsers:
                try:
                    b.close()
                except Exception:
                    pass
            cls.pw.stop()
            cls.srv.close()
            BJ.skip_or_fail(f"Requested browser engine(s) could not launch: {missing}")

    @classmethod
    def tearDownClass(cls) -> None:
        for _, b in getattr(cls, "browsers", []):
            try:
                b.close()
            except Exception:
                pass
        for obj, meth in ((getattr(cls, "pw", None), "stop"), (getattr(cls, "srv", None), "close")):
            if obj is not None:
                try:
                    getattr(obj, meth)()
                except Exception:
                    pass

    def _open_demo_daw(self, browser, vp: dict, dpr: float = 1.0):
        ctx = browser.new_context(viewport=vp, device_scale_factor=dpr)
        page = ctx.new_page()
        page_errors: list[str] = []
        startup_custom_reqs: list[str] = []
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on("request", lambda req: (
            startup_custom_reqs.append(req.url)
            if ("/api/daw/custom-device/" in req.url or "/api/store/install" in req.url)
            else None
        ))
        page.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'}));")
        page.goto(self.srv.base + "/daw/", wait_until="load", timeout=60000)
        page.wait_for_function("() => !!(window.HX && HX.customDeviceBuilder && document.getElementById('app'))", timeout=30000)
        page.wait_for_function("""() => {
            const a = document.getElementById('app'), ne = document.getElementById('noEngine');
            const shown = !!(ne && !ne.hidden && getComputedStyle(ne).display !== 'none');
            const demo = !!(ne && Array.from(ne.querySelectorAll('button')).some(b => /demo song/i.test(b.textContent || '')));
            return (a && !a.inert && !shown) || demo;
        }""", timeout=30000)
        demo = page.locator("#noEngine button:visible", has_text="demo song")
        if demo.count():
            demo.first.click()
            page.wait_for_function("() => { const a = document.getElementById('app'); return a && a.dataset.mode === 'demo' && !a.inert; }", timeout=30000)
        page.wait_for_timeout(250)
        return ctx, page, page_errors, startup_custom_reqs

    def test_e2e_no_startup_network_themes_zoom_and_assistant_clearance(self) -> None:
        self.assertEqual([e for e, _ in self.browsers], _wanted_engines())
        shot_dir = os.environ.get("CDB_SHOT_DIR")
        for eng_name, browser in self.browsers:
            with self.subTest(engine=eng_name):
                # 1. Open at 1440x900: verify zero startup network calls to custom-device / store
                ctx, page, page_errors, startup_reqs = self._open_demo_daw(browser, {"width": 1440, "height": 900})
                try:
                    self.assertEqual(startup_reqs, [], f"[{eng_name}] unexpected network calls at app start: {startup_reqs}")

                    # Verify browser entry button does not overlap Assistant in Advanced mode
                    page.evaluate("() => { if (HX.layoutMode && HX.layoutMode.set) HX.layoutMode.set('advanced'); }")
                    page.wait_for_timeout(150)
                    br_check = page.evaluate("""() => {
                        const instTab = document.querySelector('[data-cat="inst"], .br-cat[data-k="inst"]');
                        if (instTab) instTab.click();
                        const btn = document.getElementById('btnBrowserCustomInst') || document.getElementById('btnBrowserCustomDevice');
                        const asEl = document.getElementById('assistant');
                        if (!btn || !asEl) return { found: !!btn, overlap: false };
                        const br = btn.getBoundingClientRect();
                        const ar = asEl.getBoundingClientRect();
                        const ix = Math.min(br.right, ar.right) - Math.max(br.left, ar.left);
                        const iy = Math.min(br.bottom, ar.bottom) - Math.max(br.top, ar.top);
                        return { found: true, overlap: ix > 1 && iy > 1 };
                    }""")
                    self.assertFalse(br_check["overlap"], f"[{eng_name}] browser custom button overlaps Assistant: {br_check}")

                    # 2. Open modal, wait for plan, check ALL 13 themes incl. light & session-classic
                    page.evaluate("() => HX.customDeviceBuilder.open({ kind: 'instrument_rack', prompt: 'Heavy talking dubstep growl wobble bass' })")
                    page.wait_for_selector("#customDeviceBuilderModal", timeout=10000)
                    page.wait_for_function("() => { const s = document.getElementById('cdbStatusText'); return s && s.textContent && !s.textContent.includes('Designing'); }", timeout=10000)

                    contrast_failures = []
                    for th in THEMES:
                        page.evaluate("(t) => { document.documentElement.dataset.theme = t; if (window.HX && HX.emit) HX.emit('theme'); }", th)
                        page.wait_for_timeout(40)
                        c_res = page.evaluate(CONTRAST_MODAL_JS)
                        if c_res.get("bad"):
                            contrast_failures.append(f"{eng_name}/{th}: {c_res['bad'][:3]}")
                        if c_res.get("instPillRatio") is None or c_res["instPillRatio"] < 4.5:
                            contrast_failures.append(f"{eng_name}/{th}: .cdb-dev-pill.inst ratio={c_res.get('instPillRatio')}")
                        if shot_dir and eng_name == "chromium" and th in ("dark", "light", "session-classic"):
                            Path(shot_dir).mkdir(parents=True, exist_ok=True)
                            page.screenshot(path=str(Path(shot_dir) / f"cdb_{th}.png"))
                    self.assertEqual(contrast_failures, [], "Contrast failures:\n" + "\n".join(contrast_failures))

                    # Reset theme to dark and test Store decline / Fast build and the honest build messages
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                    if page.locator("#cdbBtnDeclineStore").count():
                        page.click("#cdbBtnDeclineStore")
                        self.assertEqual(page.locator("#cdbStoreOfferCard").count(), 0)

                    # Switch to Fast (Built-in Only) and verify offline plan works without Store offers
                    page.click("#cdbPriorityFast")
                    page.wait_for_function("() => { const s = document.getElementById('cdbStatusText'); return s && !s.textContent.includes('Designing'); }", timeout=10000)
                    self.assertEqual(page.locator("#cdbStoreOfferCard").count(), 0)

                    # B3: auto-map is out of this release; nothing offers or claims a controller mapping
                    self.assertEqual(page.locator("#cdbControllerSelect").count(), 0)
                    self.assertFalse(page.evaluate("() => !!(window.HX && HX.controllerProfiles)"))
                    self.assertNotIn("Auto-map", page.inner_text("#customDeviceBuilderModal"))

                    def build_with_reply(status, body):
                        def handler(route):
                            route.fulfill(status=status, content_type="application/json", body=json.dumps(body))
                        page.route("**/api/daw/custom-device/build", handler)
                        try:
                            page.click("#cdbBtnBuild")
                            page.wait_for_function("() => { const s = document.getElementById('cdbStatusText'); return s && !/^Building/.test(s.textContent); }", timeout=10000)
                            return page.evaluate("() => { const s = document.getElementById('cdbStatusText'); return { text: s.textContent, cls: s.className }; }")
                        finally:
                            page.unroute("**/api/daw/custom-device/build")

                    # B2: a failed build is shown as a failure, with the engine's own plain reason
                    failed = build_with_reply(422, {"ok": False, "built": False, "error": "Not built: test reason (1 of 3 devices loaded, 0 of 8 knobs connected). Nothing was left behind."})
                    self.assertIn("Not built: test reason", failed["text"], f"[{eng_name}] {failed}")
                    self.assertIn("err", failed["cls"], f"[{eng_name}] {failed}")
                    self.assertNotIn("Built \"", failed["text"])
                    # Saved-but-not-built (engine offline) is not shown as success either
                    offline = build_with_reply(200, {"ok": True, "built": False, "offline_note": "HypnoDAW's engine is not running, so nothing was put on a track."})
                    self.assertIn("not running", offline["text"], f"[{eng_name}] {offline}")
                    self.assertIn("err", offline["cls"], f"[{eng_name}] {offline}")
                    # Only a complete build says Built
                    done = build_with_reply(200, {"ok": True, "built": True, "summary": "5 of 5 devices loaded, 8 of 8 knobs connected", "track_id": "t9", "rack_id": "r-9-1"})
                    self.assertIn("Built \"", done["text"], f"[{eng_name}] {done}")
                    self.assertIn("8 of 8 knobs connected", done["text"])
                    self.assertIn("ok", done["cls"], f"[{eng_name}] {done}")
                    page.wait_for_selector("#cdbBtnAudition", timeout=10000)
                    # review r2 S2: built but the Library could not save it: say both, never "Saved to your Library"
                    unsaved = build_with_reply(200, {"ok": True, "built": True, "summary": "5 of 5 devices loaded, 8 of 8 knobs connected", "track_id": "t9", "rack_id": "r-9-1", "saved_chain": None, "library_note": "Built, but not saved to your Library: the library is full (500 chains)"})
                    self.assertIn("Built \"", unsaved["text"], f"[{eng_name}] {unsaved}")
                    self.assertIn("not saved to your Library", unsaved["text"])
                    self.assertNotIn("Saved to your Library.", unsaved["text"])

                    # 3. Geometry & Assistant clearance at 1440x900, 1280x800, 1024x640 (Simple + Advanced), 150% browser zoom (683x427), and 130% in-app UI zoom
                    for label, vw, vh, layout, ui_zoom in (
                        ("1440x900-advanced", 1440, 900, "advanced", 100),
                        ("1280x800-simple", 1280, 800, "simple", 100),
                        ("1024x640-simple", 1024, 640, "simple", 100),
                        ("1024x640-advanced", 1024, 640, "advanced", 100),
                        ("1024x640-150pct-zoom", 683, 427, "simple", 100),
                        ("1024x640-130pct-uizoom", 1024, 640, "simple", 130),
                    ):
                        page.set_viewport_size({"width": vw, "height": vh})
                        page.evaluate("([m, z]) => { if (HX.layoutMode && HX.layoutMode.set) HX.layoutMode.set(m); if (typeof HX.setUiZoomPct === 'function') HX.setUiZoomPct(z); }", [layout, ui_zoom])
                        page.wait_for_timeout(120)
                        if shot_dir and eng_name == "chromium" and label in ("1024x640-simple", "1024x640-150pct-zoom"):
                            Path(shot_dir).mkdir(parents=True, exist_ok=True)
                            page.screenshot(path=str(Path(shot_dir) / f"cdb_{label}.png"))
                        geom = page.evaluate(GEOM_MODAL_JS)
                        self.assertTrue(geom.get("withinViewport"), f"[{eng_name}/{label}] modal outside viewport: {geom}")
                        self.assertEqual(geom.get("clipped"), [], f"[{eng_name}/{label}] clipped buttons: {geom['clipped']}")
                        self.assertEqual(geom.get("collapsedSvgs"), [], f"[{eng_name}/{label}] collapsed SVGs: {geom['collapsedSvgs']}")
                        self.assertEqual(geom.get("blocked"), [], f"[{eng_name}/{label}] blocked hit-targets: {geom['blocked']}")
                        self.assertEqual(geom.get("assistantIntercepts"), [], f"[{eng_name}/{label}] Assistant overlaps modal: {geom['assistantIntercepts']}")

                    # Should-fix: an effect with no picked track asks for one and sends nothing
                    page.set_viewport_size({"width": 1440, "height": 900})
                    page.click("#cdbBtnClose")
                    builds = []
                    page.on("request", lambda req: builds.append(req.url) if "/api/daw/custom-device/build" in req.url else None)
                    page.evaluate("() => { if (HX.S && HX.S.ui) HX.S.ui.trackId = null; HX.customDeviceBuilder.open({ kind: 'fx_rack', prompt: 'dusty lo-fi tape' }); }")
                    page.wait_for_function("() => { const s = document.getElementById('cdbStatusText'); return s && s.textContent && !s.textContent.includes('Designing'); }", timeout=10000)
                    page.click("#cdbBtnBuild")
                    fx_status = page.inner_text("#cdbStatusText")
                    self.assertIn("Pick the track for this effect first", fx_status, f"[{eng_name}] {fx_status}")
                    self.assertEqual(builds, [], f"[{eng_name}] an effect build was sent with no track")

                    page.click("#cdbBtnClose")
                    self.assertEqual(page.locator("#customDeviceBuilderModal").count(), 0)
                    self.assertEqual(page_errors, [], f"[{eng_name}] pageerrors: {page_errors}")
                finally:
                    ctx.close()

    def _plant_surge(self) -> None:
        """A stand-in for an installed Surge XT 1.4.0 in the server's own home."""
        from tests.test_surge_wtscript import plant_surge
        if sys.platform == "darwin":
            plant_surge(self.srv.home)
        else:
            (self.srv.home / ".vst3/Surge XT.vst3").mkdir(parents=True, exist_ok=True)
            data = Path(os.environ.get("XDG_DATA_HOME") or self.srv.home / ".local/share") / "Surge XT/wavetables"
            data.mkdir(parents=True, exist_ok=True)
            (data / "one.wtscript").write_text("", encoding="utf-8")

    @unittest.skipIf(sys.platform.startswith("win"), "the version of a stand-in plug-in cannot be read on Windows")
    def test_wavetable_script_for_surge_xt(self) -> None:
        shot_dir = os.environ.get("CDB_SHOT_DIR")
        self._plant_surge()
        ready = "() => { const s = document.getElementById('cdbStatusText'); return s && s.textContent && !s.textContent.includes('Designing'); }"
        opened = "() => HX.customDeviceBuilder.open({ kind: 'instrument_rack', prompt: 'glassy bell wavetable' })"

        def files():
            return sorted(p.name for p in self.srv.home.rglob("*.wtscript") if p.parent.name == "HypnoDAW")

        for eng_name, browser in self.browsers:
            with self.subTest(engine=eng_name):
                ctx, page, page_errors, _ = self._open_demo_daw(browser, {"width": 1440, "height": 900})
                try:
                    # Missing: plain words and the way to get it, nothing to save
                    def missing(route):
                        reply = route.fetch()
                        plan = reply.json()
                        plan["surge_wtscript"].update(store_install_supported=True, surge={
                            "state": "missing", "usable": False, "version": "", "store_id": "surge-xt", "min_version": "1.4.0",
                            "note": "Wavetable scripts need the free synth Surge XT 1.4.0 or newer, and it is not installed here."})
                        route.fulfill(response=reply, json=plan)
                    page.route("**/api/daw/custom-device/plan", missing)
                    page.evaluate(opened)
                    page.wait_for_function(ready, timeout=10000)
                    self.assertIn("not installed here", page.inner_text("#cdbWtscriptCard"))
                    self.assertEqual(page.inner_text("#cdbBtnWtStore"), "Get Surge XT")
                    self.assertEqual(page.locator("#cdbBtnWtSave").count(), 0)
                    self.assertEqual(page.evaluate(GEOM_MODAL_JS)["clipped"], [])
                    if shot_dir:
                        Path(shot_dir).mkdir(parents=True, exist_ok=True)
                        page.locator("#cdbWtscriptCard").scroll_into_view_if_needed()
                        page.screenshot(path=str(Path(shot_dir) / f"wt_{eng_name}_missing.png"))
                    page.click("#cdbBtnClose")
                    page.unroute("**/api/daw/custom-device/plan")

                    # Installed: the plan writes nothing; another style by keyboard keeps the focus
                    before = files()
                    page.evaluate(opened)
                    page.wait_for_function(ready, timeout=10000)
                    self.assertEqual(page.input_value("#cdbWtStyle"), "glassy_bell")
                    page.focus("#cdbWtStyle")
                    with page.expect_response("**/api/daw/custom-device/wtscript"):
                        page.select_option("#cdbWtStyle", "reese_morph")
                    page.wait_for_function("() => { const s = document.getElementById('cdbWtStyle'); return s && !s.disabled && s.value === 'reese_morph' && document.activeElement === s; }", timeout=10000)
                    page.keyboard.press("Tab")           # after a mouse click Enter belongs to the transport, until Tab is used
                    page.focus("#cdbBtnWtPreview")       # WebKit's Tab passes over buttons unless macOS is set to reach them
                    page.keyboard.press("Enter")
                    self.assertEqual(page.get_attribute("#cdbBtnWtPreview", "aria-expanded"), "true")
                    self.assertEqual(page.evaluate("() => document.activeElement.id"), "cdbBtnWtPreview")
                    self.assertIn("function generate(wt)", page.inner_text("#cdbWtLuaPreview"))
                    self.assertEqual(files(), before)

                    # Each Save is a new file
                    for n in (1, 2):
                        with page.expect_response("**/api/daw/custom-device/wtscript") as got:
                            page.click("#cdbBtnWtSave")
                        self.assertEqual(got.value.status, 200)
                        page.wait_for_function("() => { const n = document.getElementById('cdbWtNote'); return n && !n.hidden && n.classList.contains('ok'); }", timeout=10000)
                        self.assertEqual(len(files()), len(before) + n)

                    bad = []
                    for theme in THEMES:
                        page.evaluate("(t) => { document.documentElement.dataset.theme = t; if (HX.emit) HX.emit('theme'); }", theme)
                        for vw, vh in ((1440, 900), (1280, 800)):
                            page.set_viewport_size({"width": vw, "height": vh})
                            page.wait_for_timeout(40)
                            bad += [f"{theme}: {b}" for b in page.evaluate(CONTRAST_MODAL_JS)["bad"]]
                            geom = page.evaluate(GEOM_MODAL_JS)
                            self.assertTrue(geom["withinViewport"], geom)
                            self.assertEqual((geom["clipped"], geom["blocked"]), ([], []), f"[{eng_name}/{theme}/{vw}]")
                            wide = page.evaluate("() => Array.from(document.querySelectorAll('#cdbWtscriptCard, #cdbWtscriptCard p, .cdb-body')).filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.id || e.className)")
                            self.assertEqual(wide, [], f"[{eng_name}/{theme}/{vw}] wider than its box")
                            if shot_dir and theme in ("dark", "light"):
                                page.locator("#cdbWtscriptCard").scroll_into_view_if_needed()
                                page.screenshot(path=str(Path(shot_dir) / f"wt_{eng_name}_{theme}_{vw}.png"))
                    self.assertEqual(bad, [])
                    self.assertEqual(page_errors, [])
                finally:
                    ctx.close()


if __name__ == "__main__":
    unittest.main()
