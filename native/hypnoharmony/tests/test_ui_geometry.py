#!/usr/bin/env python3
"""Real-browser UI geometry, hit-test and behavior gate for the HypnoHarmony WebView UI.

Runs from any folder:  python3 tests/test_ui_geometry.py [--out DIR]
Screenshots go to DIR/r11_*.png (default /tmp/hh-ui-shots, or $HH_UI_SHOTS), so parallel
sessions never overwrite each other's shots when each passes its own --out.
"""
import argparse
import os
import pathlib
import sys

PLUGIN_DIR = pathlib.Path(__file__).resolve().parent.parent
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sys.exit("Playwright is not installed (pip install playwright)")
UI_FILE = PLUGIN_DIR / "ui" / "index.html"
_ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
_ap.add_argument("--out", default=os.environ.get("HH_UI_SHOTS", "/tmp/hh-ui-shots"),
                 help="screenshot folder (default /tmp/hh-ui-shots or $HH_UI_SHOTS)")
OUT_DIR = pathlib.Path(_ap.parse_args().out).expanduser().resolve()
OUT_DIR.mkdir(parents=True, exist_ok=True)

VIEWPORTS = [
    ("860x600", 860, 600),
    ("1080x720", 1080, 720),
    ("1280x800", 1280, 800),
]

MOCK_TELEMETRY = """(opts) => {
  for (let i = 0; i < 60; i++) {
    const lead = 58 + Math.sin(i * 0.2) * 3;
    window.__hhTelemetry({
      leadMidi: lead, voicing: 0.92, leadRms: 0.25, scRms: opts.sc,
      outL: 0.34, outR: 0.31, chordRoot: 10, chordQual: 1, chordConf: 0.88,
      detKey: 10, detScale: 1,
      vRms: [0.22, 0.20, 0.16, 0.0],
      vMidi: [lead + 3, lead - 4, lead + 7, 0],
      vAct: [1, 1, 1, 0],
      midiHeld: opts.held
    });
  }
}"""

GEOMETRY_JS = """() => {
  const errs = [];
  const W = window.innerWidth, H = window.innerHeight;
  const shell = document.querySelector('.hh-shell');
  if (shell.scrollWidth > W + 1) errs.push(`Horizontal overflow: ${shell.scrollWidth} > ${W}`);
  if (shell.scrollHeight > H + 1) errs.push(`Vertical overflow: ${shell.scrollHeight} > ${H}`);
  if (document.documentElement.scrollWidth > W + 1) errs.push('Document scrolls horizontally');

  const visible = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) return false;
    if (el.closest('[hidden]')) return false;
    const p = el.closest('.hh-deck-panel');
    if (p && !p.classList.contains('active')) return false;
    return getComputedStyle(el).visibility !== 'hidden';
  };
  const label = (el) => (el.id ? '#' + el.id : '') + ' "' + (el.getAttribute('aria-label') || el.textContent.trim().replace(/\\s+/g, ' ').slice(0, 24)) + '"';

  // 1. Clipped text in buttons
  document.querySelectorAll('button').forEach(b => {
    if (!visible(b)) return;
    if (b.scrollWidth > b.clientWidth + 2) errs.push(`Clipped button ${label(b)}: ${b.scrollWidth} > ${b.clientWidth}`);
  });
  // 2. Knob labels/values not clipped; knob rows do not need scrolling
  document.querySelectorAll('.hh-knob-label, .hh-knob-val').forEach(t => {
    if (!visible(t)) return;
    const k = t.closest('.hh-knob').getBoundingClientRect(), r = t.getBoundingClientRect();
    if (r.width > k.width + 14) errs.push(`Knob text wider than knob: "${t.textContent}"`);
  });
  document.querySelectorAll('.hh-knob-row').forEach(row => {
    if (!visible(row)) return;
    if (row.scrollWidth > row.clientWidth + 1) errs.push(`Knob row #${row.id} needs scrolling: ${row.scrollWidth} > ${row.clientWidth}`);
  });
  // 3. No collapsed SVGs
  document.querySelectorAll('svg').forEach((s, idx) => {
    if (!visible(s)) {
      const r = s.getBoundingClientRect();
      const p = s.closest('.hh-deck-panel');
      if (s.closest('[hidden]') || (p && !p.classList.contains('active'))) return;
      if (r.width < 4 || r.height < 4) errs.push(`Collapsed SVG #${idx}`);
    }
  });
  // 4. Interactive controls: inside the window, not clipped by a parent, not overlapping each other
  const ctrls = Array.from(document.querySelectorAll(
    'button, select, input, .hh-knob, .hh-piano, .hh-live-pill, #statusHint, .hh-viz-tag, .hh-meter-group'
  )).filter(visible).filter(el => !el.closest('.hh-knob') || el.classList.contains('hh-knob'))
    .filter(el => !el.closest('#presetBrowser, #helpOverlay'));
  const rects = ctrls.map(el => el.getBoundingClientRect());
  ctrls.forEach((el, i) => {
    const r = rects[i];
    if (r.left < -0.5 || r.top < -0.5 || r.right > W + 0.5 || r.bottom > H + 0.5) errs.push(`Off-screen ${label(el)}`);
    for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (cs.overflow !== 'visible' || cs.overflowX !== 'visible' || cs.overflowY !== 'visible') {
        const ar = a.getBoundingClientRect();
        if (r.left < ar.left - 0.5 || r.right > ar.right + 0.5 || r.top < ar.top - 0.5 || r.bottom > ar.bottom + 0.5) {
          errs.push(`Clipped by parent: ${label(el)} in .${a.className.split(' ')[0]}`);
        }
        break;
      }
    }
  });
  for (let i = 0; i < ctrls.length; i++) {
    for (let j = i + 1; j < ctrls.length; j++) {
      const a = ctrls[i], b = ctrls[j];
      if (a.contains(b) || b.contains(a)) continue;
      // Overlay tags and the status hint sit on the pitch canvas by design; they must not hit each other
      const ra = rects[i], rb = rects[j];
      const ox = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left);
      const oy = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
      if (ox > 0.5 && oy > 0.5) errs.push(`Overlap: ${label(a)} x ${label(b)}`);
    }
  }
  // 5. Hit-test buttons
  document.querySelectorAll('.hh-mode-btn, .hh-tab, .hh-pill-btn, .hh-icon-btn, .hh-hold-btn, .hh-preset-name').forEach(b => {
    if (!visible(b) || b.closest('#presetBrowser, #helpOverlay')) return;
    const r = b.getBoundingClientRect();
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (!hit || (!b.contains(hit) && hit !== b)) errs.push(`Hit-test blocked for ${label(b)}`);
  });
  // 6. Every control has hover help
  document.querySelectorAll('.hh-knob, .hh-mode-btn, .hh-tab, .hh-pill-btn, .hh-icon-btn, .hh-hold-btn, .hh-power-btn, .hh-sm-btn, .hh-voice-int, #keySelect, #scaleSelect, .hh-preset-name').forEach(el => {
    if (el.closest('#helpOverlay, #presetBrowser')) return;
    if (!el.dataset.tip) errs.push(`No hover help: ${label(el)}`);
  });
  return errs;
}"""


def real_preset_list():
    """Names/categories from src/hh_presets.h so the browser is tested with the real list size."""
    import re
    src = (PLUGIN_DIR / "src" / "hh_presets.h").read_text()
    out = []
    for name, cat, desc in re.findall(r'"([^"]+)",\s*"([^"]+)",\s*\n\s*"([^"]*)"', src):
        out.append({"name": name, "category": cat, "desc": desc, "values": None})
    return out


def popover_errs(page, sel):
    return page.evaluate("""(sel) => {
      const errs = [];
      const el = document.querySelector(sel);
      if (!el || el.hidden) return ['popover ' + sel + ' not open'];
      const r = el.getBoundingClientRect();
      if (r.left < 0 || r.top < 0 || r.right > innerWidth || r.bottom > innerHeight) errs.push(`${sel} off-screen`);
      el.querySelectorAll('button, input').forEach(b => {
        const br = b.getBoundingClientRect();
        if (br.width === 0) return;
        if (br.right > r.right + 0.5 || br.left < r.left - 0.5) errs.push(`${sel}: control outside panel`);
        if (b.tagName === 'BUTTON' && b.scrollWidth > b.clientWidth + 2) errs.push(`${sel}: clipped "${b.textContent.trim()}"`);
      });
      return errs;
    }""", sel)


def behavior_checks(page):
    """Functional checks of the new r11 features (browser-preview mode, no native bridge)."""
    errs = []
    ev = page.evaluate

    def expect(cond, msg):
        if not cond:
            errs.append(msg)

    # Voice Leading knob + Hold button exist (param 60/61)
    expect(ev("document.querySelectorAll('.hh-knob[data-pid=\"60\"]').length >= 1"), "Voice Leading knob missing")
    expect(ev("!!document.getElementById('btnHold')"), "Hold button missing")

    # H toggles hold, then undo/redo restores it
    page.click("body", position={"x": 5, "y": 5})
    page.keyboard.press("h")
    expect(ev("document.getElementById('btnHold').getAttribute('aria-pressed')") == "true", "H did not turn Hold on")
    expect(ev("!document.getElementById('holdBadge').hidden"), "Hold badge not shown")
    page.keyboard.press("Meta+z")
    expect(ev("document.getElementById('btnHold').getAttribute('aria-pressed')") == "false", "Cmd+Z did not undo Hold")
    page.keyboard.press("Meta+Shift+z")
    expect(ev("document.getElementById('btnHold').getAttribute('aria-pressed')") == "true", "Shift+Cmd+Z did not redo Hold")
    page.keyboard.press("h")

    # Mode-aware dimming
    page.click('.hh-mode-btn[data-mode="1"]')
    expect(ev("document.querySelector('.hh-knob[data-pid=\"60\"]').classList.contains('hh-na')"), "Voice Leading not dimmed in Scale Smart")
    expect(ev("document.querySelector('.hh-knob[data-pid=\"7\"]').classList.contains('hh-na')"), "SC Sens not dimmed in Scale Smart")
    expect(ev("document.querySelector('.hh-knob[data-pid=\"19\"]').classList.contains('hh-na')"), "MIDI Rel not dimmed in Scale Smart")
    page.click('.hh-mode-btn[data-mode="3"]')
    expect(not ev("document.querySelector('.hh-knob[data-pid=\"19\"]').classList.contains('hh-na')"), "MIDI Rel dimmed in Vocoder MIDI")
    expect(ev("document.getElementById('vInt0').disabled"), "Interval select not disabled in Vocoder MIDI")
    # MIDI hint shows before any notes are held
    page.evaluate(MOCK_TELEMETRY, {"sc": 0.18, "held": []})
    expect("No MIDI notes yet" in ev("document.getElementById('statusHint').textContent") and ev("!document.getElementById('statusHint').hidden"), "MIDI hint missing")
    page.evaluate(MOCK_TELEMETRY, {"sc": 0.18, "held": [60]})
    expect(ev("document.getElementById('statusHint').hidden"), "MIDI hint did not clear after a note")
    # Sidechain hint after ~1.5 s of silence
    page.click('.hh-mode-btn[data-mode="0"]')
    page.evaluate(MOCK_TELEMETRY, {"sc": 0.0, "held": []})
    page.wait_for_timeout(1600)
    page.evaluate(MOCK_TELEMETRY, {"sc": 0.0, "held": []})
    expect("No sidechain signal" in ev("document.getElementById('statusHint').textContent"), "Sidechain hint missing")
    page.evaluate(MOCK_TELEMETRY, {"sc": 0.18, "held": []})
    expect(ev("document.getElementById('statusHint').hidden"), "Sidechain hint did not clear")

    # Undo of a mode change
    page.click('.hh-mode-btn[data-mode="2"]')
    page.keyboard.press("Meta+z")
    expect(ev("document.querySelector('.hh-mode-btn.active').dataset.mode") == "0", "Undo of mode change failed")

    # Preset browser: save, search, favorite, rename, delete (localStorage in preview)
    ev("localStorage.clear()")
    page.click("#btnSavePreset")
    page.fill("#saveName", "My Test Pad")
    page.click("#btnSaveConfirm")
    expect(ev("document.getElementById('presetNameText').textContent") == "My Test Pad", "Saved preset not current")
    expect(ev("JSON.parse(localStorage.getItem('hh.userPresets')).length") == 1, "Preset not stored")
    expect(ev("JSON.parse(localStorage.getItem('hh.userPresets'))[0].values.length") == 64, "Preset does not store 64 values")
    page.fill("#presetSearch", "test pad")
    expect(ev("document.querySelectorAll('#presetList .hh-preset-row').length") == 1, "Search did not filter")
    page.fill("#saveName", "My Test Pad")
    expect(ev("document.getElementById('btnSaveConfirm').textContent") == "Overwrite", "Overwrite not offered for existing name")
    page.click('#presetList .hh-preset-row .hh-pr-star')
    expect(ev("JSON.parse(localStorage.getItem('hh.favorites')).includes('u:My Test Pad')"), "Favorite not stored")
    page.fill("#presetSearch", "")
    page.click('.hh-chip[data-cat="Favorites"]')
    expect(ev("document.querySelectorAll('#presetList .hh-preset-row').length") == 1, "Favorites filter wrong")
    page.click('.hh-chip[data-cat="All"]')
    page.click('#presetList .hh-preset-row[data-key="u:My Test Pad"] [data-act="rename"]')
    page.fill('#presetList .hh-preset-row input', "Renamed Pad")
    page.keyboard.press("Enter")
    expect(ev("JSON.parse(localStorage.getItem('hh.userPresets'))[0].name") == "Renamed Pad", "Rename failed")
    expect(ev("JSON.parse(localStorage.getItem('hh.favorites')).includes('u:Renamed Pad')"), "Favorite lost on rename")
    # Load another preset, then step with arrows
    page.click('#presetList .hh-preset-row[data-key^="b:"]')
    first = ev("document.getElementById('presetNameText').textContent")
    page.keyboard.press("Escape")
    page.click("#btnNextPreset")
    expect(ev("document.getElementById('presetNameText').textContent") != first, "Next preset did not move")
    page.click("#btnPrevPreset")
    expect(ev("document.getElementById('presetNameText').textContent") == first, "Prev preset did not move back")
    page.click("#presetName")
    page.click('#presetList .hh-preset-row[data-key="u:Renamed Pad"] [data-act="delete"]')
    page.click('#presetList .hh-preset-row [data-act="ok"]')
    expect(ev("JSON.parse(localStorage.getItem('hh.userPresets')).length") == 0, "Delete failed")
    page.keyboard.press("Escape")
    expect(ev("document.getElementById('presetBrowser').hidden"), "Esc did not close the browser")

    # Typing H in a text field must not toggle Hold
    page.click("#presetName")
    before = ev("document.getElementById('btnHold').getAttribute('aria-pressed')")
    page.type("#presetSearch", "h")
    expect(ev("document.getElementById('btnHold').getAttribute('aria-pressed')") == before, "H typed in search toggled Hold")
    page.fill("#presetSearch", "")
    page.keyboard.press("Escape")

    # Help overlay + tooltip
    page.click("#btnHelp")
    expect(ev("document.querySelectorAll('#helpSteps li').length") == 4, "Help does not have 4 steps")
    page.keyboard.press("Escape")
    expect(ev("document.getElementById('helpOverlay').hidden"), "Esc did not close help")
    page.hover('.hh-knob[data-pid="60"]')
    page.wait_for_timeout(700)
    expect(ev("!document.getElementById('tooltip').hidden"), "Tooltip did not appear")
    page.mouse.move(2, 2)
    ev("localStorage.clear()")
    return errs


def check_viewport(page, name, w, h):
    page.set_viewport_size({"width": w, "height": h})
    page.goto(f"file://{UI_FILE}", wait_until="networkidle")
    page.wait_for_timeout(150)
    page.evaluate(MOCK_TELEMETRY, {"sc": 0.18, "held": [58, 61, 65]})
    page.wait_for_timeout(100)

    issues = []
    for tab in ["fx", "brain", "human"]:
        page.click(f'.hh-tab[data-tab="{tab}"]')
        page.wait_for_timeout(40)
        if not page.evaluate(f"document.getElementById('panel-{tab}').classList.contains('active')"):
            issues.append(f"Tab {tab} did not activate")
        issues += [f"[tab {tab}] {e}" for e in page.evaluate(GEOMETRY_JS)]
        if tab == "brain":
            # Vocoder MIDI: hint + dimmed controls must still fit
            page.click('.hh-mode-btn[data-mode="3"]')
            page.evaluate(MOCK_TELEMETRY, {"sc": 0.18, "held": []})
            issues += [f"[tab {tab}, vocoder] {e}" for e in page.evaluate(GEOMETRY_JS)]
            page.click('.hh-mode-btn[data-mode="0"]')
            page.evaluate(MOCK_TELEMETRY, {"sc": 0.18, "held": [58, 61, 65]})

    # Hold on + MIDI hint visible together (the busiest ribbon state)
    page.click('.hh-mode-btn[data-mode="2"]')
    page.click("#btnHold")
    page.evaluate(MOCK_TELEMETRY, {"sc": 0.18, "held": []})
    page.wait_for_timeout(80)
    issues += [f"[hold+hint] {e}" for e in page.evaluate(GEOMETRY_JS)]
    page.screenshot(path=str(OUT_DIR / f"r11_{name}.png"))
    page.click("#btnHold")
    page.click('.hh-mode-btn[data-mode="0"]')

    presets = real_preset_list()
    if len(presets) < 10:
        issues.append(f"Only {len(presets)} presets parsed from hh_presets.h")
    page.evaluate("(l) => window.__hhSetPresets(l)", presets)
    page.click("#presetName")
    page.wait_for_timeout(60)
    issues += popover_errs(page, "#presetBrowser")
    if page.evaluate("document.querySelectorAll('#presetList .hh-preset-row').length") != len(presets):
        issues.append("Preset browser does not list every preset")
    page.screenshot(path=str(OUT_DIR / f"r11_browser_{name}.png"))
    page.keyboard.press("Escape")

    page.click("#btnHelp")
    page.wait_for_timeout(60)
    issues += popover_errs(page, "#helpOverlay .hh-help-card")
    if name == "1080x720":
        page.screenshot(path=str(OUT_DIR / f"r11_help_{name}.png"))
    page.keyboard.press("Escape")

    issues += behavior_checks(page)
    return issues


def main():
    all_errs = []
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome")  # installed Google Chrome
        except Exception:
            browser = p.chromium.launch()
        page = browser.new_page()
        js_errors = []
        page.on("pageerror", lambda e: js_errors.append(str(e)))
        for name, w, h in VIEWPORTS:
            errs = check_viewport(page, name, w, h)
            errs += [f"JS error: {e}" for e in js_errors]
            js_errors.clear()
            print(f"[{name}] issues={len(errs)}")
            for e in errs:
                print(f"  - {e}")
                all_errs.append(f"[{name}] {e}")
        browser.close()
    if all_errs:
        sys.exit(1)
    print(f"Screenshots: {OUT_DIR}/r11_*.png")
    print("UI GEOMETRY, HIT-TEST & BEHAVIOR GATE PASSED.")


if __name__ == "__main__":
    main()
