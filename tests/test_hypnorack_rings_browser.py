"""The Rings row in the windows of HypnoChannel and HypnoVocal, in a real browser with the plug-in's side played by the
test: what each button sends, what the row shows for what the plug-in answers, undo, presets, Init, and that it fits.
The sound itself is tested in C (native/hypnorack/tests/test_hypnorack_rings.c)."""
import os
import re
import sys
import unittest
from pathlib import Path

from tests import _browserjob as BJ

try:
    from playwright.sync_api import sync_playwright
except Exception:
    sync_playwright = None

ROOT = Path(__file__).resolve().parents[1]
RACK = ROOT / "native" / "hypnorack"
BASE = {"hypnochannel": 31, "hypnovocal": 32}          # the first ring parameter of each plug-in
N = 27
LISTENING, FOUND, NONE, HELD, QUIET = 1, 2, 3, 4, 5    # HR_RING_* in hr_rings.h
FULL = [(187.3, 3.5), (412, 5.5), (1387, 8), (2457, 9.9), (3150, 6), (4353, 12), (5800, 11.4), (11480, 12)]

BRIDGE = """
window.__HYPNORACK_NATIVE__ = true; window.__sent = [];
Object.defineProperty(window, 'webkit', {configurable: true, value:
  {messageHandlers: {hypnorack: {postMessage: (m) => window.__sent.push(JSON.parse(JSON.stringify(m)))}}}});
"""


def _engines():
    raw = os.environ.get("HX_UI_ENGINES", "").strip()
    if raw:
        return [e.strip().lower() for e in raw.split(",") if e.strip()]
    return ["chromium", "webkit"] if sys.platform == "darwin" else ["chromium"]


class RingParametersAgree(unittest.TestCase):
    """No browser needed: the page and the plug-in count the parameters the same way."""

    def test_the_page_starts_the_rings_where_the_plugin_does(self):
        for name, base in BASE.items():
            html = (RACK / "ui" / name / "index.html").read_text(encoding="utf-8")
            self.assertRegex(html, r"ringBase:\s*%d\b" % base, name)
        for name in ("hypnomaster", "hypnobalance"):
            self.assertNotIn("ringBase", (RACK / "ui" / name / "index.html").read_text(encoding="utf-8"), name)

    def test_the_answers_have_the_same_numbers(self):
        c = (RACK / "src" / "hr_rings.h").read_text(encoding="utf-8")
        js = (RACK / "ui" / "shared" / "rack-hardware.js").read_text(encoding="utf-8")
        order = re.findall(r"^\s*HR_RING_([A-Z]+)\s*(?:=\s*0\s*)?,?\s*(?:/\*.*)?$", c, re.M)
        self.assertEqual(order[:6], ["IDLE", "LISTENING", "FOUND", "NONE", "HELD", "QUIET"])
        for n, word in enumerate(order[1:6], 1):
            self.assertRegex(js, r"RING_%s = %d\b" % (word, n))


@BJ.needs_browser(sync_playwright is not None, "Playwright is not installed")
class RingsRow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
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

    def each(self, native=True):
        """(plug-in, first ring parameter, page) for both plug-ins in every engine; a page error fails the test."""
        for engine, browser in self.browsers.items():
            for name, base in BASE.items():
                with self.subTest(engine=engine, plugin=name):
                    page = browser.new_page(viewport={"width": 1180, "height": 700})
                    errors = []
                    page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
                    if native:
                        page.add_init_script(BRIDGE)
                    page.goto((RACK / "ui" / name / "index.html").as_uri())
                    page.wait_for_selector("#ring-find")
                    yield name, base, page
                    self.assertEqual(errors, [])
                    page.close()

    # the plug-in's side
    @staticmethod
    def push(page, base, rings=(), find=0, amount=70, solo=0, off=(), first=0):
        state = [0] * base + [find, amount, solo]
        state[4] = first
        for b in range(8):
            f, c = rings[b] if b < len(rings) else (1000, 0)
            state += [f, c, 0 if b in off else 1]
        assert len(state) == base + N
        page.evaluate("s => window.__hrApplyState(s)", state)

    @staticmethod
    def tick(page, ring, progress=0.0):
        page.evaluate("t => window.__hrTick(t)", {
            "pkL": 0, "pkR": 0, "lufsM": -70, "lufsS": -70, "corr": 1, "width": 0, "grC": 0, "grM": 0, "grS1": 0, "grS2": 0,
            "tube": 0, "ai": 0, "aiP": 0, "aiSec": 0, "crest": 0, "sib": 0, "ring": ring, "ringP": progress,
            "t4": [0, 0, 0, 0], "spec": [0] * 32})

    @staticmethod
    def sent(page):
        return page.evaluate("() => window.__sent.splice(0)")

    def params(self, page):
        return [(m["id"], m["value"]) for m in self.sent(page) if m["type"] == "param"]

    @staticmethod
    def chips(page):
        return page.locator(".ring-chip:visible")

    def says(self, page, words):
        page.wait_for_function("w => { const n = document.getElementById('ring-note');"
                               " return n.style.display !== 'none' && n.textContent.includes(w); }", arg=words, timeout=5000)

    def search(self, page, base, answer, rings=()):
        page.click("#ring-find")
        self.push(page, base, find=1)
        self.tick(page, LISTENING, .5)
        page.wait_for_function("() => document.querySelector('.ring-find-txt').textContent === 'Stop'")
        self.says(page, "Listening")
        self.push(page, base, rings)
        self.tick(page, answer, 1)

    def test_a_search_shows_what_it_found_and_undo_takes_it_back(self):
        for _, base, page in self.each():
            self.push(page, base)
            self.says(page, "Finds tones that stand still")
            self.sent(page)
            self.assertTrue(page.locator("#ring-clear").is_disabled())
            self.search(page, base, FOUND, FULL[:3])
            self.assertEqual(self.params(page)[0], (base, 1))
            page.wait_for_function("() => document.querySelectorAll('.ring-chip').length === 8"
                                   " && document.querySelector('.ring-chip').offsetWidth > 0")
            self.assertEqual([re.sub(r"\s+", " ", t).strip() for t in self.chips(page).all_inner_texts()],
                             ["187 −2", "412 −4", "1.39k −6"])       # 70 % of 3.5, 5.5 and 8 dB
            self.assertEqual(page.locator(".ring-find-txt").inner_text(), "Find rings")
            page.click("#undo-btn")
            load = [m for m in self.sent(page) if m["type"] == "loadPreset"][-1]["values"]
            self.assertEqual(len(load), base + N)
            self.assertEqual([load[base + 4 + 3 * b] for b in range(8)], [0] * 8)
            self.assertIsNone(load[base], "undo must not start a search")
            self.assertIsNone(load[base + 2], "undo must not solo a ring")
            page.wait_for_function("() => document.querySelector('.ring-chip').offsetWidth === 0")

    def test_stop_ends_the_search(self):
        for _, base, page in self.each():
            page.click("#ring-find")
            page.wait_for_function("() => document.querySelector('.ring-find-txt').textContent === 'Stop'")
            self.sent(page)
            page.click("#ring-find")
            self.assertEqual(self.params(page), [(base, 0)])

    def test_it_says_why_nothing_was_found(self):
        for _, base, page in self.each():
            for answer, words in ((HELD, "Only one held note or chord"), (QUIET, "No sound arrived"), (NONE, "Nothing rings here")):
                self.push(page, base)
                self.search(page, base, answer)
                self.says(page, words)

    def test_chips_listen_amount_and_clear(self):
        for _, base, page in self.each():
            self.push(page, base, FULL[:3])
            page.wait_for_function("() => document.querySelector('.ring-chip').offsetWidth > 0")
            self.sent(page)
            chip = self.chips(page).nth(1)
            chip.locator(".ring-on").click()
            self.assertEqual(self.params(page), [(base + 3 + 3 + 2, 0)])
            page.wait_for_function("() => document.querySelectorAll('.ring-chip')[1].classList.contains('off')")
            self.assertEqual(chip.locator(".ring-on").get_attribute("aria-pressed"), "false")
            chip.locator(".ring-on").click()
            self.assertEqual(self.params(page), [(base + 3 + 3 + 2, 1)])

            chip.locator(".ring-solo").click()
            self.assertEqual(self.params(page), [(base + 2, 2)])
            page.wait_for_function("() => document.querySelectorAll('.ring-chip')[1].classList.contains('solo')")
            chip.locator(".ring-solo").click()
            self.assertEqual(self.params(page), [(base + 2, 0)])

            page.locator("#ring-amount").focus()
            page.keyboard.press("End")
            msgs = [m for m in self.sent(page) if m.get("id") == base + 1]
            self.assertEqual([m["type"] for m in msgs], ["paramBegin", "param", "paramEnd"])
            self.assertEqual(msgs[1]["value"], 100)
            page.wait_for_function("() => document.getElementById('ring-amount-val').textContent === '100%'")

            page.click("#ring-clear")
            cleared = dict(self.params(page))
            self.assertEqual([cleared[base + 4 + 3 * b] for b in range(3)], [0, 0, 0])
            self.assertEqual(cleared[base + 2], 0)
            page.wait_for_function("() => document.querySelector('.ring-chip').offsetWidth === 0")
            page.click("#undo-btn")
            page.wait_for_function("() => document.querySelector('.ring-chip').offsetWidth > 0")

    def test_a_preset_keeps_the_rings_and_init_removes_them(self):
        for _, base, page in self.each():
            self.push(page, base, FULL[:2])
            page.wait_for_function("() => document.querySelector('.ring-chip').offsetWidth > 0")
            self.sent(page)
            page.click("#preset-next")
            load = [m for m in self.sent(page) if m["type"] == "loadPreset"][-1]["values"]
            self.assertEqual([load[base + 4], load[base + 7], load[base + 1]], [3.5, 5.5, 70])
            self.assertEqual([load[base], load[base + 2]], [None, None])
            self.assertEqual(self.chips(page).count(), 2)
            page.click("#reset-btn")
            self.assertIn("reset", [m["type"] for m in self.sent(page)])
            page.wait_for_function("() => document.querySelector('.ring-chip').offsetWidth === 0")

    def test_eight_rings_fit_in_the_window(self):
        for _, base, page in self.each():
            self.push(page, base, FULL, amount=100, off=(4,))
            page.wait_for_function("() => document.querySelectorAll('.ring-chip')[7].offsetWidth > 0")
            page.wait_for_timeout(500)
            self.assertEqual(self.chips(page).count(), 8)
            bad = page.evaluate(r"""() => {
              const bad = [], bar = document.querySelector('.ring-bar').getBoundingClientRect();
              for (const el of document.querySelectorAll('.ring-bar button, .ring-bar label, .ring-bar .mod-title')) {
                const r = el.getBoundingClientRect(), s = getComputedStyle(el);
                if (!r.width) continue;
                if (r.left < bar.left - .5 || r.right > bar.right + .5 || r.top < bar.top - .5 || r.bottom > bar.bottom + .5)
                  bad.push(['outside the row', el.id || el.className, r.left, r.right]);
                if (el.scrollWidth > el.clientWidth + 1 && s.display !== 'inline') bad.push(['text cut off', el.id || el.className]);
                const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
                if (el.tagName === 'BUTTON' && !el.disabled && !(hit && el.contains(hit))) bad.push(['covered', el.id || el.className]);
              }
              const all = [...document.querySelectorAll('.ring-bar > *')].map((e) => e.getBoundingClientRect()).filter((r) => r.width);
              for (let i = 1; i < all.length; i++) if (all[i].left < all[i - 1].right - .5) bad.push(['overlap', i]);
              for (const p of document.querySelectorAll('.mod-panel')) if (p.scrollHeight > p.clientHeight + 1) bad.push(['module cut off', p.innerText.slice(0, 20)]);
              if (document.documentElement.scrollWidth > innerWidth || document.documentElement.scrollHeight > innerHeight) bad.push(['the page scrolls']);
              return bad;
            }""")
            self.assertEqual(bad, [])

    def test_outside_a_daw_the_page_shows_an_example(self):
        for _, base, page in self.each(native=False):
            page.click("#ring-find")
            page.wait_for_function("() => document.querySelector('.ring-chip').offsetWidth > 0", timeout=8000)
            self.assertEqual(self.chips(page).count(), 3)


if __name__ == "__main__":
    unittest.main()
