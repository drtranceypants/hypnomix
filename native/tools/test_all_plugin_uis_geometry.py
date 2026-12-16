#!/usr/bin/env python3
"""Unified Real-Browser UI Geometry & Interactive Smoke Gate for All Hypno Suite Native Plugin UIs.
Tests HypnoMaster, HypnoChannel, HypnoVocal, HypnoBalance, HypnoBass, The Hypnotizer, and HypnoJam
in real Playwright Chromium at their native plugin window dimensions.
"""
from __future__ import annotations

import functools
import http.server
import os
import sys
import threading
from pathlib import Path

PLUGINS = Path(__file__).resolve().parents[1]

for c in (Path.home() / "Library/Caches/ms-playwright", Path.home() / ".cache/ms-playwright"):
    if c.is_dir():
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(c))
        break

from playwright.sync_api import sync_playwright

SUITES = [
    ("HypnoMaster",    PLUGINS / "hypnorack/ui/hypnomaster/index.html",    1180, 700),
    ("HypnoChannel",   PLUGINS / "hypnorack/ui/hypnochannel/index.html",   1180, 700),
    ("HypnoVocal",     PLUGINS / "hypnorack/ui/hypnovocal/index.html",     1180, 700),
    ("HypnoBalance",   PLUGINS / "hypnorack/ui/hypnobalance/index.html",   1180, 640),
    ("HypnoBass",      PLUGINS / "hypnobass/ui/index.html",                1220, 740),
    ("HypnoBoard",     PLUGINS / "hypnoboard/ui/index.html",               1240, 460),
    ("HypnoHarmony",   PLUGINS / "hypnoharmony/ui/index.html",              960, 660),
    ("The Hypnotizer", PLUGINS / "the-hypnotizer-daw/ui/index.html",        920, 440),
    ("HypnoJam",       PLUGINS / "hypnojam/ui/index.html",                  780, 500),
]


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        super().do_GET()

    def log_message(self, format, *args):
        pass


def run() -> int:
    failures: list[str] = []
    handler = functools.partial(_QuietHandler, directory=str(PLUGINS))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
      with sync_playwright() as pw:
        browser = None
        for how in ({}, {"channel": "chrome"}):
            try:
                browser = pw.chromium.launch(headless=True, **how)
                break
            except Exception:
                pass
        if browser is None:
            raise RuntimeError("No Chromium/Chrome browser available")
        for name, path, w, h in SUITES:
            if not path.is_file():
                failures.append(f"{name}: missing {path}")
                continue
            ctx = browser.new_context(viewport={"width": w, "height": h})
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e, errs=errors: errs.append(str(e)))
            page.on("console", lambda m, errs=errors: m.type == "error" and errs.append(m.text))

            rel = path.relative_to(PLUGINS).as_posix()
            page.goto(f"http://127.0.0.1:{port}/{rel}", wait_until="load")
            page.wait_for_timeout(350)

            geom = page.evaluate("""() => {
              const clipped = [];
              document.querySelectorAll('button').forEach(b => {
                const r = b.getBoundingClientRect();
                if (r.width > 0 && r.height > 0 && b.scrollWidth > b.clientWidth + 3) {
                  clipped.push((b.id || b.textContent.trim()).slice(0, 32));
                }
              });
              const zeroSvg = [];
              document.querySelectorAll('button svg').forEach(s => {
                const br = s.closest('button').getBoundingClientRect();
                const sr = s.getBoundingClientRect();
                if (br.width > 0 && br.height > 0 && (sr.width === 0 || sr.height === 0)) {
                  zeroSvg.push(s.closest('button').id || 'svg');
                }
              });
              const topbarOob = [];
              document.querySelectorAll('header button, .topbar button, header select, .topbar select').forEach(el => {
                const r = el.getBoundingClientRect();
                if (r.width > 0 && r.height > 0 && r.right > window.innerWidth + 1.5) {
                  topbarOob.push((el.id || el.textContent.trim()).slice(0, 24) + '@' + Math.round(r.right));
                }
              });
              return {
                scrollW: document.documentElement.scrollWidth,
                clientW: document.documentElement.clientWidth,
                clipped,
                zeroSvg,
                topbarOob,
              };
            }""")

            if geom["topbarOob"]:
                failures.append(f"{name}: topbar elements clipped past right edge: {geom['topbarOob']}")

            # Knob horizontal alignment check for The Hypnotizer (all 6 knobs must share exact Y)
            if name == "The Hypnotizer":
                ys = page.evaluate("() => Array.from(document.querySelectorAll('.knob-wrap')).map(e => Math.round(e.getBoundingClientRect().top))")
                if len(ys) == 6 and (max(ys) - min(ys)) > 2:
                    failures.append(f"{name}: 6 knobs misaligned vertically: {ys}")

            # Feature-specific interactive checks
            extra_ok = True
            if name.startswith("Hypno") and "hypnorack" in str(path):
                has_int = page.locator("#hud-lufs-int").count() > 0
                if not has_int:
                    failures.append(f"{name}: missing #hud-lufs-int Integrated LUFS readout")
                    extra_ok = False
            elif name == "The Hypnotizer":
                page.select_option("#presetSel", "1")
                page.click("#undoBtn")
                page.click("#redoBtn")
                page.click("#abBtn")
                if page.locator("#abBtn").inner_text().strip() != "B":
                    failures.append(f"{name}: A/B button did not toggle to B")
                    extra_ok = False
            elif name == "HypnoJam":
                roles = page.locator(".role-btn").count()
                if roles < 8:
                    failures.append(f"{name}: expected >=8 role buttons, got {roles}")
                    extra_ok = False

            if errors:
                failures.append(f"{name}: console/page errors: {errors}")
            if geom["clipped"]:
                failures.append(f"{name}: clipped buttons: {geom['clipped']}")
            if geom["zeroSvg"]:
                failures.append(f"{name}: 0x0 SVGs: {geom['zeroSvg']}")
            if geom["scrollW"] > geom["clientW"] + 6:
                failures.append(f"{name}: horizontal overflow {geom['scrollW']} > {geom['clientW']}")

            status = "PASS" if (not errors and not geom["clipped"] and not geom["zeroSvg"] and geom["scrollW"] <= geom["clientW"] + 6 and extra_ok) else "FAIL"
            print(f"[{status}] {name:16s} ({w}x{h}) scrollW={geom['scrollW']}/{geom['clientW']} clipped={len(geom['clipped'])} errors={len(errors)}")
            ctx.close()
        browser.close()
    finally:
        httpd.shutdown()

    if failures:
        print("\nFAILURES:")
        for f in failures:
            print("  -", f)
        return 1
    print(f"\nALL {len(SUITES)}/{len(SUITES)} PLUGIN UIs PASSED GEOMETRY & INTERACTION GATE!")
    return 0


if __name__ == "__main__":
    sys.exit(run())
