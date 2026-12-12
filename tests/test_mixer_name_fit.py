"""Mixer strip names that do not fit are shortened in the middle, so the end that tells similar tracks apart stays
("1-Fly Situation Kit (Stem)" showed as "1-Fly Si…", the same as the kit itself).

The rule (HX.middleName) runs in Node.js or JavaScriptCore; the browser test (Playwright; skipped without it, except in
the CI browser job) checks the real mixer: narrow strips show the ends, a wider strip shows the whole name again.
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import tests.test_browser_chaos_and_perf_v170 as _chaos  # module import, so its test class is not collected here too
from tests import _jscheck

MIXER = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw" / "js" / "mixer.js"

CASES = [  # name, characters that fit, expected
    ("1-Fly Situation Kit (Stem)", 12, "1-Fly…(Stem)"),
    ("2-Equator2 (Stem)", 12, "2-Equ…(Stem)"),
    ("Harmony 4 CLEAN", 12, "Harm…4 CLEAN"),
    ("A-Reverb _ Reverb Echo _ Notch 2767", 12, "A-Rever…2767"),
    ("01_dubstep_drums", 8, "01_dubstep_drums"),          # one word: the ordinary end cut (CSS) stays
    ("Lead Vocal", 40, "Lead Vocal"),                      # fits: untouched
    ("Bass", 2, "Bass"),
    ("1-Fly Situation Kit (Stem)", 10, "1-F…(Stem)"),   # narrow: at least 3 letters of the start
    ("1-Fly Situation Kit (Stem)", 9, "1-Fl…Stem"),      # narrower: the brackets go before the start does
    ("2-Equator2 (simple)", 10, "2-E…simple"),
]


class MiddleNameRule(unittest.TestCase):
    def test_keeps_the_end_that_tells_tracks_apart(self):
        run = _jscheck.runner()
        if not run:
            self.skipTest(_jscheck.NO_RUNNER)
        src = MIXER.read_text(encoding="utf-8")
        m = re.search(r"  HX\.middleName = function \(full, fits\) \{.*?\n  \};\n", src, re.S)
        self.assertIsNotNone(m, "HX.middleName is in mixer.js")
        js = "var HX = {};\n" + m.group(0) + "\nvar out = [];\n"
        for name, n, _ in CASES:
            js += f"out.push(HX.middleName({json.dumps(name)}, function (t) {{ return t.length <= {n}; }}));\n"
        js += "print(JSON.stringify(out));\n"
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as f:
            f.write(js)
        got = json.loads(subprocess.run(run + [f.name], capture_output=True, text=True, encoding="utf-8", timeout=30).stdout.strip().splitlines()[-1])
        for (name, n, want), res in zip(CASES, got):
            self.assertEqual(res, want, name)
            if res != name:
                self.assertLessEqual(len(res), n, name)


@unittest.skipUnless(_chaos.HAVE_PW or _chaos.REQUIRED, "Playwright is not installed (pip install playwright)")
class MixerNameFitBrowser(unittest.TestCase):
    setUpClass = classmethod(_chaos.BrowserChaosAndPerf.setUpClass.__func__)
    tearDownClass = classmethod(_chaos.BrowserChaosAndPerf.tearDownClass.__func__)
    open_app = _chaos.BrowserChaosAndPerf.open_app

    def test_stem_and_original_read_differently(self):
        page, events = self.open_app(1440, 900)
        page.evaluate("""() => {
          const tr = HX.S.session.tracks.filter((t) => !t.isMaster);
          tr[0].name = '1-Fly Situation Kit'; tr[1].name = '1-Fly Situation Kit (Stem)';
          tr[2].name = 'Harmony 4'; tr[3].name = 'Harmony 4 CLEAN';
          HX.setView('mixer'); HX.mountMixer();
        }""")
        page.wait_for_timeout(600)
        shown = page.evaluate("""() => [...document.querySelectorAll('#viewMixer .strip .s-foot-name-txt')]
          .map((e) => [e.dataset.full, e.textContent, e.clientWidth, e.scrollWidth])""")
        by = {full: (txt, cw, sw) for full, txt, cw, sw in shown}
        self.assertIn("1-Fly Situation Kit (Stem)", by)
        stem, kit = by["1-Fly Situation Kit (Stem)"][0], by["1-Fly Situation Kit"][0]
        self.assertNotEqual(stem, kit, "the stem and the kit must not show the same text")
        self.assertTrue(stem.endswith("(Stem)"), stem)
        self.assertNotEqual(by["Harmony 4"][0], by["Harmony 4 CLEAN"][0])
        self.assertTrue(by["Harmony 4 CLEAN"][0].endswith("CLEAN"), by["Harmony 4 CLEAN"][0])
        for full, (txt, cw, sw) in by.items():
            if txt != full:
                self.assertLessEqual(sw, cw + 1, f"{full!r} shortened to {txt!r} but still overflows")
        # the full name stays in the tooltip, and a wide strip shows it whole again
        self.assertEqual(page.evaluate("document.querySelector('#viewMixer .strip .s-foot-name-txt[data-full=\"1-Fly Situation Kit (Stem)\"]').closest('.s-foot-name').title"),
                         "1-Fly Situation Kit (Stem)")
        page.evaluate("() => { document.querySelectorAll('#viewMixer .strip').forEach((s) => { s.style.width = '320px'; s.style.minWidth = '320px'; }); }")
        page.wait_for_timeout(400)
        self.assertEqual(page.evaluate("document.querySelector('#viewMixer .strip .s-foot-name-txt[data-full=\"1-Fly Situation Kit (Stem)\"]').textContent"),
                         "1-Fly Situation Kit (Stem)")
        self.assertEqual([e for e in events if e.startswith("page error")], [])   # no engine here: its HTTP 500s are expected


if __name__ == "__main__":
    unittest.main()
