"""HypnoMix Studio: every clickable control has a hit box of at least 16 x 16 CSS pixels.

Drives the real app in headless Chromium at 1440x900 (demo song), visits every main view (Arrange, Session, Mixer,
Review, Modular, DJ, Looper) in Simple and in Advanced mode, collects each visible, enabled button, [role=button],
input, select, a[href] and [tabindex] element, and fails on any whose box is under 16 px wide or tall.

A control may be small to look at if its hit area is bigger (padding, min-size, or a ::before/::after overlay that
extends the box); an element counts as big enough when the control itself, or its overlay, reaches 16 px.

Run it with:  python -m unittest tests.test_daw_hit_targets_browser
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests import test_browser_chaos_and_perf_v170 as _base  # noqa: E402

HAVE_PW, REQUIRED, VIEWS = _base.HAVE_PW, _base.REQUIRED, _base.VIEWS

MIN_PX = 16

# Genuinely dense controls where the enclosing cell, not the tiny element, is what a person aims at.
# Each entry is a CSS selector; keep this list short and justify every line.
ALLOW = (
    ".hx-visually-hidden, .sr-only",          # screen-reader-only inputs (not pointer targets)
    "input[type=file]",                        # hidden file pickers, opened by a visible button
    ".piano-key, .pk, .kb-key",                # piano keyboard keys: the key row is the target
    ".grid-cell, .gc",                         # step/grid cells: the cell row/grid is the target
    ".th-size",                                # the thin full-width edge between two track rows (drag to resize the row)
)

COLLECT_JS = """
(allow) => {
  const sel = 'button, [role=button], input, select, a[href], [tabindex]';
  const out = [];
  const seen = new Set();
  for (const el of document.querySelectorAll(sel)) {
    if (seen.has(el)) continue; seen.add(el);
    if (el.disabled || el.hidden || el.closest('[inert],[hidden]')) continue;
    if (el.getAttribute('tabindex') === '-1' && !/^(BUTTON|INPUT|SELECT|A)$/.test(el.tagName) && el.getAttribute('role') !== 'button') continue;
    if (el.tagName === 'INPUT' && el.type === 'hidden') continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || cs.pointerEvents === 'none') continue;
    let r = el.getBoundingClientRect();
    // a checkbox/radio inside a <label> is clicked through the label: the label's box is the target
    if (el.tagName === 'INPUT' && /^(checkbox|radio)$/.test(el.type) && el.closest('label')) r = el.closest('label').getBoundingClientRect();
    if (r.width === 0 && r.height === 0) continue;
    if (r.right < 0 || r.bottom < 0 || r.left > innerWidth || r.top > innerHeight) continue;
    if (allow && el.matches(allow)) continue;
    // an ancestor that clips it to nothing (overflow hidden, off-screen scroller) is not a target either
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    const top = document.elementFromPoint(Math.min(Math.max(cx, 0), innerWidth - 1), Math.min(Math.max(cy, 0), innerHeight - 1));
    if (!top || !(top === el || el.contains(top) || top.contains(el))) continue;   // covered by something else
    // hit area incl. a ::before/::after overlay that is absolutely positioned and reaches beyond the box
    let w = r.width, h = r.height;
    for (const p of ['::before', '::after']) {
      const ps = getComputedStyle(el, p);
      if (ps.content !== 'none' && ps.position === 'absolute') {
        const pw = parseFloat(ps.width), ph = parseFloat(ps.height);
        if (pw > w && ps.pointerEvents !== 'none') w = pw;
        if (ph > h && ps.pointerEvents !== 'none') h = ph;
      }
    }
    if (w < %d || h < %d) {
      out.push({ tag: el.tagName.toLowerCase(), id: el.id, cls: (typeof el.className === 'string' ? el.className : '').slice(0, 80),
                 label: (el.getAttribute('aria-label') || el.title || el.textContent || '').trim().slice(0, 30),
                 w: Math.round(w * 10) / 10, h: Math.round(h * 10) / 10 });
    }
  }
  return out;
}
""" % (MIN_PX, MIN_PX)


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed (pip install playwright)")
class HitTargets(_base.BrowserChaosAndPerf):
    # inherit the server/browser set-up and open_app(); run only our own tests (the base class's run in its own
    # file: every one of them is turned off below the class, including tests added there later)

    def test_no_control_smaller_than_16px(self):
        self._check_size(1440, 900)

    def test_no_control_smaller_than_16px_on_a_1280x800_laptop(self):
        """1280x800 is a common laptop window. The mixer fits its strips to the narrower window and the device panel
        is shorter there: mute/solo, the strip colour chip, device bypass and remove, and the meter-mode buttons
        used to drop to 7-15 px."""
        self._check_size(1280, 800)

    def _check_size(self, width, height):
        page, events = self.open_app(width, height)
        small = {}
        allow = ", ".join(ALLOW)
        for mode in ("simple", "advanced"):
            for v in VIEWS:
                page.evaluate("(m) => { if (HX.layoutMode) HX.layoutMode.set(m); }", mode)
                page.evaluate("(v) => HX.setView(v)", v)
                page.wait_for_timeout(500)
                page.evaluate("() => document.querySelectorAll('.tour-nudge, .toast').forEach(e => e.remove())")
                for s in page.evaluate(COLLECT_JS, allow):
                    key = (s["tag"], s["id"], s["cls"], s["label"])
                    small.setdefault(key, (s["w"], s["h"], []))[2].append(f"{mode}/{v}")
        lines = [f"{k[0]}#{k[1]}.{k[2]} '{k[3]}' {w}x{h} in {', '.join(sorted(set(where))[:4])}"
                 for k, (w, h, where) in sorted(small.items())]
        print(f"\nsmall hit targets: {len(lines)}")
        self.assertEqual(lines, [], "\n".join(lines))



# The chaos file's tests run in that file. Listing three of them here by name let every test added there later run here
# again too (four more by 2.1.1, each in both engines on a Mac).
for _name in [n for n in dir(_base.BrowserChaosAndPerf) if n.startswith("test") and n not in HitTargets.__dict__]:
    setattr(HitTargets, _name, None)

if __name__ == "__main__":
    unittest.main()
