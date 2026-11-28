"""Tests for Arrangement follow-playhead page scrolling and the Alt+Tab Session/Arrangement toggle."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW

ROOT = Path(DW.ROOT)


def _run_js(script: str) -> dict:
    node = shutil.which("node")
    if node:
        proc = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", check=False)
        if proc.returncode != 0:
            raise AssertionError(f"node failed ({proc.returncode}): {proc.stderr}\n{proc.stdout}")
        return json.loads(proc.stdout.strip())
    osa = shutil.which("osascript")
    if osa:
        proc = subprocess.run([osa, "-l", "JavaScript", "-e", script], capture_output=True, text=True, encoding="utf-8", check=False)
        if proc.returncode != 0:
            raise AssertionError(f"osascript failed ({proc.returncode}): {proc.stderr}\n{proc.stdout}")
        return json.loads(proc.stdout.strip())
    raise unittest.SkipTest("neither node nor osascript is available to execute JS checks")


def _harness_preamble() -> str:
    arrange_js = (ROOT / "js" / "arrange.js").read_text(encoding="utf-8")
    store_js = (ROOT / "js" / "store.js").read_text(encoding="utf-8")
    # Minimal browser/HX stub that loads store.js and arrange.js so we exercise the real page functions.
    return f"""
const listeners = {{}};
const elements = {{}};
function mkEl(id) {{
  const classes = new Set();
  const attrs = {{}};
  const evs = {{}};
  return {{
    id,
    dataset: {{}},
    style: {{}},
    clientWidth: 800,
    clientHeight: 300,
    classList: {{
      add(c) {{ classes.add(c); }},
      remove(c) {{ classes.delete(c); }},
      toggle(c, v) {{ if (v === undefined) {{ if (classes.has(c)) classes.delete(c); else classes.add(c); }} else if (v) classes.add(c); else classes.delete(c); }},
      contains(c) {{ return classes.has(c); }},
    }},
    setAttribute(k, v) {{ attrs[k] = String(v); }},
    getAttribute(k) {{ return attrs[k]; }},
    addEventListener(t, fn) {{ (evs[t] = evs[t] || []).push(fn); }},
    dispatch(t, e) {{ (evs[t] || []).forEach(fn => fn(e)); }},
    append() {{}},
    getBoundingClientRect() {{ return {{ left: 0, top: 0, width: 800, height: 300 }}; }},
    setPointerCapture() {{}},
    getContext() {{ return {{ clearRect(){{}}, fillRect(){{}}, beginPath(){{}}, rect(){{}}, clip(){{}}, save(){{}}, restore(){{}}, fillText(){{}}, moveTo(){{}}, lineTo(){{}}, fill(){{}}, stroke(){{}}, setLineDash(){{}}, measureText(){{ return {{ width: 10 }}; }} }}; }},
  }};
}}
elements['#btnFollow'] = mkEl('btnFollow');
elements['#followBtn'] = mkEl('followBtn');
const frameFns = [];
globalThis.window = globalThis;
globalThis.document = {{
  documentElement: {{ dataset: {{ theme: 'dark' }} }},
  activeElement: {{ tagName: 'BODY', isContentEditable: false }},
  addEventListener() {{}},
  getElementById(id) {{ return elements['#' + id] || null; }},
}};
globalThis.ResizeObserver = class {{ observe() {{}} }};
globalThis.HX = {{
  $: (s) => elements[s] || null,
  $$: () => [],
  h: () => mkEl('el'),
  css: () => '#000',
  clamp: (v, lo, hi) => Math.max(lo, Math.min(hi, v)),
  on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
  emit: (ev, arg) => {{ (listeners[ev] || []).forEach(fn => fn(arg)); }},
  onFrame: (fn) => frameFns.push(fn),
  T: {{ playing: false }},
  pos: () => globalThis.__beat || 0,
  peaks: {{ hold() {{}} }},
  mcp: {{ connected: false }},
}};
{store_js}
{arrange_js}
HX.S.session = {{ name: 'Demo', tempo: 120, lengthBeats: 512, tracks: [], returns: [], master: {{ id: 'm', height: 40 }}, sections: [], loop: {{ on: false, start: 0, end: 16 }} }};
"""


class FollowPlayheadTests(unittest.TestCase):
    def test_page_scroll_maths_across_zoom_levels(self):
        code = _harness_preamble() + """
const A = HX.arrange;
const out = {};
for (const zoom of [4, 8, 16, 32]) {
  const width = 800;
  const page = width / zoom;
  const len = 1000;
  // Inside current page: no scroll
  const stay0 = A.pageScroll(0, 0, zoom, width, len);
  const stayMid = A.pageScroll(page * 0.5, 0, zoom, width, len);
  const stayEdge = A.pageScroll(page, 0, zoom, width, len);
  // Just past right edge: advances by one full page
  const adv1 = A.pageScroll(page + 0.1, 0, zoom, width, len);
  // Inside second page: stays on second page
  const stayPage2 = A.pageScroll(page * 1.5, adv1, zoom, width, len);
  // Past second page: advances to third page
  const adv2 = A.pageScroll(page * 2 + 0.25, adv1, zoom, width, len);
  // Behind left edge (e.g. loop wrap): snaps to playhead's page
  const wrap = A.pageScroll(page * 0.25, adv2, zoom, width, len);
  out[zoom] = { page, stay0, stayMid, stayEdge, adv1, stayPage2, adv2, wrap };
}
console.log(JSON.stringify(out));
"""
        res = _run_js(code)
        for zoom in ("4", "8", "16", "32"):
            r = res[zoom]
            p = r["page"]
            self.assertEqual(r["stay0"], 0)
            self.assertEqual(r["stayMid"], 0)
            self.assertEqual(r["stayEdge"], 0)
            self.assertAlmostEqual(r["adv1"], p, places=6)
            self.assertAlmostEqual(r["stayPage2"], p, places=6)
            self.assertAlmostEqual(r["adv2"], 2 * p, places=6)
            self.assertEqual(r["wrap"], 0)

    def test_manual_scroll_pauses_follow_and_restart_or_button_resumes(self):
        code = _harness_preamble() + """
const A = HX.arrange;
const S = HX.S;
const btn = HX.$('#btnFollow');

// Starts enabled in per-session view state
const initial = { follow: S.ui.follow, paused: S.ui.followPaused, active: A.isFollowing() };

// Start playback
HX.T.playing = true;
HX.emit('transport');

// Manual scroll pauses following
A.pauseFollow();
const afterScroll = {
  follow: S.ui.follow,
  paused: S.ui.followPaused,
  active: A.isFollowing(),
  btnOn: btn.classList.contains('on'),
  btnPressed: btn.getAttribute('aria-pressed'),
};

// Pressing Follow while paused resumes following
A.toggleFollow();
const afterPressFollow = {
  follow: S.ui.follow,
  paused: S.ui.followPaused,
  active: A.isFollowing(),
  btnOn: btn.classList.contains('on'),
  btnPressed: btn.getAttribute('aria-pressed'),
};

// Manual scroll again, then stop & restart transport -> resumes following
A.pauseFollow();
HX.T.playing = false;
HX.emit('transport');
const whileStopped = { paused: S.ui.followPaused, active: A.isFollowing() };
HX.T.playing = true;
HX.emit('transport');
const afterRestart = {
  follow: S.ui.follow,
  paused: S.ui.followPaused,
  active: A.isFollowing(),
  btnOn: btn.classList.contains('on'),
};

// Explicitly turning Follow off stays off across transport restart
A.toggleFollow();
const afterTurnOff = { follow: S.ui.follow, active: A.isFollowing() };
HX.T.playing = false;
HX.emit('transport');
HX.T.playing = true;
HX.emit('transport');
const afterRestartWhileOff = { follow: S.ui.follow, active: A.isFollowing() };

console.log(JSON.stringify({
  initial, afterScroll, afterPressFollow, whileStopped, afterRestart, afterTurnOff, afterRestartWhileOff
}));
"""
        res = _run_js(code)
        self.assertEqual(res["initial"], {"follow": True, "paused": False, "active": True})
        self.assertEqual(
            res["afterScroll"],
            {"follow": True, "paused": True, "active": False, "btnOn": False, "btnPressed": "false"},
        )
        self.assertEqual(
            res["afterPressFollow"],
            {"follow": True, "paused": False, "active": True, "btnOn": True, "btnPressed": "true"},
        )
        self.assertEqual(res["whileStopped"], {"paused": True, "active": False})
        self.assertEqual(res["afterRestart"], {"follow": True, "paused": False, "active": True, "btnOn": True})
        self.assertEqual(res["afterTurnOff"], {"follow": False, "active": False})
        self.assertEqual(res["afterRestartWhileOff"], {"follow": False, "active": False})


class ViewToggleAndKeyBindingsTests(unittest.TestCase):
    def test_transport_follow_button_and_view_key_labels_in_markup(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="btnFollow"', html)
        self.assertIn('aria-label="Follow playhead"', html)
        self.assertIn('aria-pressed="true"', html)
        self.assertIn('data-view="arrange" data-info="Arrangement view · ⌘1 · ⌥Tab"', html)
        self.assertIn('data-view="session" data-info="Session clip grid · ⌘2 · ⌥Tab"', html)

    def test_alt_tab_toggle_and_plain_tab_stays_untouched(self):
        app_js = (ROOT / "js" / "app.js").read_text(encoding="utf-8")
        # Alt+Tab is listed in the shortcuts table (js/shortcuts.js) under Views
        sc_js = (ROOT / "js" / "shortcuts.js").read_text(encoding="utf-8")
        self.assertIn("label: 'Switch Arrange / Session', keys: '⌥Tab'", sc_js)
        # Alt+Tab handler exists and toggles Session/Arrangement
        self.assertIn("e.altKey && !mod && !e.shiftKey && e.key === 'Tab'", app_js)
        self.assertIn("HX.toggleSessionArrange", app_js)
        # Plain Tab (without altKey) is still never prevented in app.js
        self.assertIn("if (e.key === 'Tab' && !e.altKey) byMouse = false;", app_js)

    def test_no_existing_key_binding_changed(self):
        app_js = (ROOT / "js" / "app.js").read_text(encoding="utf-8")
        expected_cases = [
            "case k === ' ':",
            "case k === 'Home' || k === 'Enter':",
            "case k === 'End':",
            "case k === 'ArrowLeft':",
            "case k === 'ArrowRight':",
            "case k === 'ArrowUp' || k === 'ArrowDown':",
            "case k === 'l' || k === 'L':",
            "case k === 'k' || k === 'K':",
            "case k === 'F9':",
            "case k === 'T' && e.shiftKey:",
            "case k === 'z' || k === 'Z':",
            "case k === 'f' || k === 'F':",
            "case k === '+' || k === '=':",
            "case k === '-' || k === '_':",
            "case (k === 'm' || k === 'M') && sel && !sel.isMaster:",
            "case (k === 's' || k === 'S') && sel && !sel.isMaster:",
            "case /^[1-8]$/.test(k) && S.ui.view === 'session':",
            "case k === '?':",
            "if (mod && /^[1-5]$/.test(e.key))",
            "if (mod && e.key.toLowerCase() === 'z')",
            "if (mod && !e.altKey && e.key.toLowerCase() === 's')",
            "if (mod && e.key.toLowerCase() === 'k')",
            "if (mod && e.key.toLowerCase() === 'j')",
            "if (mod && !e.altKey && e.key.toLowerCase() === 'f')",
            "if (mod && e.altKey && e.code === 'KeyB')",
        ]
        for snippet in expected_cases:
            self.assertIn(snippet, app_js, f"expected existing key binding missing: {snippet}")


if __name__ == "__main__":
    unittest.main()
