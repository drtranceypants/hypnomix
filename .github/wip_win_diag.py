"""Scratch diagnostics for the Windows browser job (deleted with .github/workflows/wip-win-browser.yml).

A: what Python's mimetypes says on this computer (Windows reads the registry).
B: the DAW page served by a one-at-a-time socketserver.TCPServer (what three tests used) and by a threaded HTTP/1.1
   server: failed requests, console errors, which HX globals appeared.
C: the real app (tests/test_daw_a11y.py's set-up): the Assistant panel and the scene Follow Action button, measured.
"""
from __future__ import annotations

import functools
import http.server
import json
import mimetypes
import os
import socketserver
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DAW = ROOT / "hypnomix" / "app" / "daw"


def part_a():
    print("== A: mimetypes", sys.platform, sys.version.split()[0])
    for ext in (".js", ".mjs", ".css", ".json", ".wasm", ".svg", ".html"):
        print(f"  guess_type(x{ext}) = {mimetypes.guess_type('x' + ext)}")
    if os.name == "nt":
        import winreg
        for ext in (".js", ".mjs", ".css", ".json", ".wasm", ".svg", ".html"):
            try:
                with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, ext) as k:
                    print(f"  registry HKCR\\{ext} Content Type = {winreg.QueryValueEx(k, 'Content Type')[0]!r}")
            except OSError as e:
                print(f"  registry HKCR\\{ext}: no Content Type ({e.__class__.__name__})")


PRESENT_JS = """() => ({layoutMode: !!(window.HX && HX.layoutMode), setView: !!(window.HX && HX.setView),
  emulator: !!(window.HX && HX.emulator), commandPalette: !!(window.HX && HX.commandPalette),
  reviewRecs: !!(window.HX && HX.reviewRecs), scripts: document.scripts.length})"""


def part_b():
    from playwright.sync_api import sync_playwright
    print("== B: the DAW folder from a one-at-a-time server and from a threaded one")
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome", headless=True)
            which = "chrome"
        except Exception:
            browser = p.chromium.launch(headless=True)
            which = "bundled chromium"
        print("  browser:", which, browser.version)
        for kind in ("TCPServer", "ThreadingHTTPServer+HTTP/1.1"):
            for attempt in range(3):
                class Q(http.server.SimpleHTTPRequestHandler):
                    def log_message(self, *a):
                        pass
                if kind != "TCPServer":
                    Q.protocol_version = "HTTP/1.1"
                h = functools.partial(Q, directory=str(DAW))
                srv = socketserver.TCPServer(("127.0.0.1", 0), h) if kind == "TCPServer" \
                    else http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
                threading.Thread(target=srv.serve_forever, daemon=True).start()
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                failed, errors, types = [], [], {}
                page.on("requestfailed", lambda r: failed.append(f"{r.url.rsplit('/', 1)[-1]} [{r.failure}]"))
                page.on("console", lambda m: m.type == "error" and errors.append(m.text[:160]))
                page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)[:160]))
                page.on("response", lambda r: types.setdefault(r.url.rsplit(".", 1)[-1][:5], r.headers.get("content-type")))
                try:
                    page.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html", wait_until="load", timeout=60000)
                    page.wait_for_timeout(2500)
                    got = page.evaluate(PRESENT_JS)
                except Exception as e:
                    got = f"load failed: {str(e).splitlines()[0][:200]}"
                local = [f for f in failed if "127.0.0.1" not in f or True]
                js_failed = [f for f in local if ".js " in f or f.split(" ")[0].endswith(".js")]
                print(f"  {kind} #{attempt + 1}: {got}")
                print(f"     failed requests: {len(failed)} (scripts {len(js_failed)}): {failed[:12]}")
                print(f"     console errors: {len(errors)}: {errors[:6]}")
                print(f"     content types: { {k: v for k, v in types.items() if k in ('js', 'css', 'html', 'svg', 'json')} }")
                page.close()
                srv.shutdown()
                srv.server_close()
        browser.close()


GEOM_JS = r"""() => {
  const R = (el) => { if (!el) return null; const r = el.getBoundingClientRect();
    return [r.left, r.top, r.width, r.height].map((v) => Math.round(v * 10) / 10); };
  const q = (s) => document.querySelector(s);
  const card = q('#asQuickAiCard');
  const scrollers = [];
  for (let n = card; n && n !== document.body; n = n.parentElement) {
    const cs = getComputedStyle(n);
    if (n.scrollHeight > n.clientHeight + 1 || /auto|scroll/.test(cs.overflowY))
      scrollers.push({ el: (n.id ? '#' + n.id : n.tagName.toLowerCase()) + '.' + String(n.className).split(' ').slice(0, 3).join('.'),
                       top: n.scrollTop, sh: n.scrollHeight, ch: n.clientHeight, oy: cs.overflowY, rect: R(n) });
  }
  const gl = (() => { try { const c = document.createElement('canvas').getContext('webgl');
    const x = c && c.getExtension('WEBGL_debug_renderer_info'); return x ? c.getParameter(x.UNMASKED_RENDERER_WEBGL) : String(!!c); } catch (e) { return 'err ' + e; } })();
  const as = q('#assistant');
  return {
    ua: navigator.userAgent, dpr: devicePixelRatio, gl, inner: [innerWidth, innerHeight],
    bodyFont: getComputedStyle(document.body).fontFamily, bodyFontSize: getComputedStyle(document.body).fontSize,
    assistant: R(as), assistantClass: as && as.className, appClass: q('#app') && q('#app').className,
    title: R(q('#assistant .as-title-btn')), titleText: (q('#assistant .as-title-btn') || {}).textContent,
    speak: R(q('#asSpeakBtn')), float: R(q('#asFloatBtn')), min: R(q('#asMinBtn')),
    card: R(card), key: R(q('#asQuickGeminiKey')), save: R(q('#asQuickGeminiSave')), link: R(q('#asQuickGeminiLink')),
    cardChildren: card ? Array.from(card.children).map((c) => [c.tagName, (c.textContent || '').slice(0, 30), R(c)]) : null,
    scrollers,
    bodyChildren: (() => { const b = card && card.parentElement; return b ? Array.from(b.children).slice(0, 12).map((c) => [c.tagName + '#' + c.id + '.' + String(c.className).slice(0, 30), R(c)]) : null; })(),
  };
}"""

FA_JS = r"""() => {
  const b = document.querySelector('#viewSession .scene-fa-btn');
  if (!b) return null;
  const r = b.getBoundingClientRect(), cs = getComputedStyle(b);
  const range = document.createRange(); range.selectNodeContents(b); const t = range.getBoundingClientRect();
  return { rect: [r.width, r.height], glyph: [Math.round(t.width * 100) / 100, Math.round(t.height * 100) / 100], font: cs.fontFamily,
           size: cs.fontSize, pad: cs.padding, border: cs.borderLeftWidth, boxSizing: cs.boxSizing, minWidth: cs.minWidth, text: b.textContent,
           parentDisplay: getComputedStyle(b.parentElement).display };
}"""


def part_c():
    print("== C: the real app, measured (tests/test_daw_a11y.py set-up)")
    from tests import test_daw_a11y as A

    class Diag(A.RealBrowserKeyboardAndWcag):
        def runTest(self):
            for vw, vh in ((1280, 800), (1440, 900)):
                page, _events = self.open_a11y("chromium", vw, vh)
                self.state(page, "advanced", "dark", "arrange", "diag")
                page.wait_for_timeout(300)
                print(f"  {vw}x{vh} arrange:", json.dumps(page.evaluate(GEOM_JS), indent=None))
                print(f"  {vw}x{vh} targets():", json.dumps(page.evaluate("() => window.__hxA11y.targets()")))
                self.state(page, "advanced", "dark", "session", "diag")
                page.wait_for_timeout(300)
                print(f"  {vw}x{vh} session follow-action button:", json.dumps(page.evaluate(FA_JS)))
                page.context.close()

    suite = unittest.TestSuite([Diag()])
    unittest.TextTestRunner(verbosity=1, stream=sys.stdout).run(suite)


if __name__ == "__main__":
    which = sys.argv[1:] or ["a", "b", "c"]
    if "a" in which:
        part_a()
    if "b" in which:
        part_b()
    if "c" in which:
        part_c()
