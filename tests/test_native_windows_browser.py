"""The windows of the plug-ins in a real browser: every knob moves, goes back with a double click and takes a typed value,
and the names in the bars are not cut off."""
import functools
import http.server
import os
import re
import sys
import threading
import unittest
from pathlib import Path

from tests import _browserjob as BJ

try:
    from playwright.sync_api import sync_playwright
except Exception:
    sync_playwright = None

NATIVE = Path(__file__).resolve().parents[1] / "native"
WINDOWS = {
    "hypnobass": ("hypnobass/ui/index.html", 1220, 740),
    "hypnotizer": ("the-hypnotizer-daw/ui/index.html", 780, 380),
    "hypnomaster": ("hypnorack/ui/hypnomaster/index.html", 1180, 700),
    "hypnochannel": ("hypnorack/ui/hypnochannel/index.html", 1180, 700),
    "hypnovocal": ("hypnorack/ui/hypnovocal/index.html", 1180, 700),
    "hypnobalance": ("hypnorack/ui/hypnobalance/index.html", 1180, 640),
}


def _engines():
    raw = os.environ.get("HX_UI_ENGINES", "").strip()
    if raw:
        return [e.strip().lower() for e in raw.split(",") if e.strip()]
    return ["chromium", "webkit"] if sys.platform == "darwin" else ["chromium"]


def _typing_code(text):
    """The part of a window's script that reads typed values, without its indent."""
    body = re.search(r"^( *)/\* Click a knob's number.*?^\1function typeableValue.*?^\1}$", text, re.M | re.S)
    return re.sub(r"^" + body.group(1), "", body.group(0), flags=re.M)


class SameCode(unittest.TestCase):
    def test_the_windows_read_typed_values_the_same_way(self):
        files = ("hypnobass/ui/app.js", "the-hypnotizer-daw/ui/index.html", "hypnorack/ui/shared/rack-hardware.js")
        a, b, c = (_typing_code((NATIVE / f).read_text(encoding="utf-8")) for f in files)
        self.assertEqual(a, b)
        self.assertEqual(a, c)


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@BJ.needs_browser(sync_playwright is not None, "Playwright is not installed")
class Windows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(NATIVE)))
        cls.addClassCleanup(cls.srv.server_close)
        cls.addClassCleanup(cls.srv.shutdown)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.browsers = {}
        for engine in _engines():
            try:
                b = getattr(cls.pw, engine).launch()
            except Exception as e:
                if engine == "chromium" or BJ.REQUIRED:
                    BJ.skip_or_fail(f"{engine} did not start: {str(e)[:200]}")
                continue
            cls.browsers[engine] = b
            cls.addClassCleanup(b.close)

    def each(self, names=tuple(WINDOWS)):
        for engine, browser in self.browsers.items():
            for name in names:
                path, w, h = WINDOWS[name]
                with self.subTest(engine=engine, window=name):
                    page = browser.new_page(viewport={"width": w, "height": h})
                    errors = []
                    page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
                    page.goto(f"http://127.0.0.1:{self.srv.server_port}/{path}")
                    page.wait_for_function("() => document.querySelectorAll('.knob-val').length > 0")
                    yield name, page
                    self.assertEqual(errors, [])
                    page.close()

    def test_every_knob_moves_goes_back_and_takes_a_typed_value(self):
        for name, page in self.each():
            vals = page.locator(".knob-val:visible")
            wrong, n = [], vals.count()
            for i in range(n):
                val = vals.nth(i)
                val.scroll_into_view_if_needed()
                knob = val.locator("xpath=preceding::*[name()='svg'][1]")
                box = knob.bounding_box()
                x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

                def drag(dy):
                    page.mouse.move(x, y)
                    page.mouse.down()
                    page.mouse.move(x, y + dy, steps=4)
                    page.mouse.up()

                page.mouse.dblclick(x, y)
                rest = val.inner_text()
                drag(-34)
                moved = val.inner_text()
                if moved == rest:
                    drag(60)
                    moved = val.inner_text()
                page.mouse.dblclick(x, y)
                back = val.inner_text()

                def type_in(text, key):
                    val.click()
                    page.keyboard.type(text)
                    page.keyboard.press(key)
                    return val.inner_text()

                left = type_in(moved, "Escape")
                typed = type_in(moved, "Enter")
                junk = type_in("?", "Enter")
                if moved == rest or back != rest or left != rest or typed != moved or junk != moved:
                    wrong.append((i, rest, moved, back, left, typed, junk))
            self.assertGreaterEqual(n, 1 if name == "hypnobalance" else 6)
            self.assertEqual(wrong, [], f"{len(wrong)} of {n} knobs (rest, moved, double click, Escape, Enter, junk)")

    def test_a_number_alone_is_enough(self):
        for name, page in self.each(("hypnomaster",)):
            val = page.locator(".knob-wrap", has_text="Low 65Hz").locator(".knob-val")
            for typed, want in (("-3.5", -3.5), ("2,5 dB", 2.5), ("99", 8.0), ("-99", -8.0)):
                val.click()
                page.keyboard.type(typed)
                page.keyboard.press("Enter")
                self.assertAlmostEqual(float(re.search(r"-?[\d.]+", val.inner_text().replace("−", "-")).group(0)), want, 1, typed)

    def test_the_name_of_the_sound_is_readable(self):
        for name, page in self.each(tuple(n for n in WINDOWS if n != "hypnotizer")):
            cut = page.evaluate("""() => {
              const s = document.querySelector('.preset-select'), c = getComputedStyle(s);
              const x = document.createElement('canvas').getContext('2d');
              x.font = c.fontWeight + ' ' + c.fontSize + ' ' + c.fontFamily;
              const room = s.clientWidth - parseFloat(c.paddingLeft) - parseFloat(c.paddingRight) - 16;
              return [s.options[s.selectedIndex].text, x.measureText(s.options[s.selectedIndex].text).width, room];
            }""")
            self.assertLessEqual(cut[1], cut[2], cut[0])

    def test_the_dubstep_row_stays_in_its_bar(self):
        for name, page in self.each(("hypnotizer",)):
            over = page.evaluate("""() => { const b = document.querySelector('.dub-bar'), r = b.getBoundingClientRect();
              return [...b.children].filter((e) => e.getBoundingClientRect().right > r.right + 0.5).length; }""")
            self.assertEqual(over, 0)


if __name__ == "__main__":
    unittest.main()
