"""Unit tests for the REAPER JSFX Turnaround effect and its installer hook."""
import collections
import re
import tempfile
import unittest
from pathlib import Path

from hypnomix.reaper import probes as P


JSFX_PATH = P.JSFX / "hypnomix_turnaround.jsfx"

REQUIRED_SLIDERS = [
    "phrase",
    "where",
    "grow",
    "chance",
    "level",
    "seed",
    "evolve",
    "offset",
    "keeplows",
    "wet",
    "fillnow",
    "w_repeat",
    "w_roll",
    "w_reverse",
    "w_tapestop",
    "w_halftime",
    "w_drop",
    "w_filter",
    "w_gate",
    "w_crush",
    "w_echo",
    "w_rearrange",
    "preset",
]


class TurnaroundJSFXTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = JSFX_PATH.read_text(encoding="utf-8")
        cls.lines = cls.src.splitlines()

    def test_headers_and_pins(self):
        self.assertTrue(self.src.startswith("desc:HypnoMix Turnaround"))
        self.assertIn("in_pin:left input", self.lines)
        self.assertIn("in_pin:right input", self.lines)
        self.assertIn("out_pin:left output", self.lines)
        self.assertIn("out_pin:right output", self.lines)

    def test_sliders_present_and_sequential(self):
        pat = re.compile(r"^slider(\d+):(\w+)=[^<]+<[^>]+>.+$")
        found = []
        for line in self.lines:
            if line.startswith("slider"):
                m = pat.match(line)
                self.assertIsNotNone(m, f"malformed slider line: {line}")
                found.append((int(m.group(1)), m.group(2)))
        nums = [n for n, _ in found]
        names = [name for _, name in found]
        self.assertEqual(nums, list(range(1, len(found) + 1)))
        for req in REQUIRED_SLIDERS:
            self.assertIn(req, names, f"missing slider: {req}")

    def test_required_sections_in_order(self):
        sections = ["@init", "@slider", "@block", "@sample", "@gfx"]
        positions = []
        for sec in sections:
            m = re.search(rf"^{re.escape(sec)}\b", self.src, re.MULTILINE)
            self.assertIsNotNone(m, f"missing section: {sec}")
            positions.append(m.start())
        self.assertEqual(positions, sorted(positions), "JSFX sections out of order")

    def test_transport_and_dsp_primitives(self):
        for token in ("beat_position", "tempo", "play_state", "16807", "2147483647", "150 / srate"):
            self.assertIn(token, self.src, f"missing expected token: {token}")
        for fx_id in range(1, 12):
            self.assertRegex(self.src, rf"\bfx\s*==\s*{fx_id}\b", f"missing effect branch fx == {fx_id}")

    def test_no_case_insensitive_name_collisions(self):
        code = re.sub(r"//[^\n]*", "", self.src)
        code = re.sub(r'"[^"\n]*"', '""', code)
        code = "\n".join(
            l for l in code.splitlines() if not l.startswith(("slider", "desc:", "in_pin", "out_pin"))
        )
        names = collections.defaultdict(set)
        for w in re.findall(r"(?<![.\w$])([A-Za-z_]\w*)", code):
            names[w.lower()].add(w)
        clash = {k: v for k, v in names.items() if len(v) > 1}
        self.assertEqual(clash, {})

    def test_balanced_parentheses(self):
        code = re.sub(r"//[^\n]*", "", self.src)
        code = re.sub(r'"[^"\n]*"', '""', code)
        depth = 0
        for ch in code:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                self.assertGreaterEqual(depth, 0, "unexpected ')'")
        self.assertEqual(depth, 0, "unclosed '('")

    def test_installer_copies_turnaround_jsfx(self):
        self.assertIn("hypnomix_turnaround.jsfx", P.FILES)
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "Effects" / "hypnomix"
            out = P.install(dest=dest)
            self.assertEqual(out, dest)
            installed = dest / "hypnomix_turnaround.jsfx"
            self.assertTrue(installed.is_file())
            self.assertEqual(installed.read_text(encoding="utf-8"), self.src)

    def test_wiki_documents_where_it_runs(self):
        wiki = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "wiki" / "articles" / "31-turnaround.html"
        self.assertTrue(wiki.is_file())
        text = wiki.read_text(encoding="utf-8")
        for expected in (
            "Where it runs",
            "Max for Live",
            "hypnomix_turnaround.jsfx",
            "hypnomix reaper probes install",
            "HypnoMix Studio",
            "hypnomix turnaround",
            "Built-in presets",
            "--preset",
            "--list-presets",
            "subtle_groove",
            "club_build",
            "dub_throw",
            "glitch_hop",
            "trance_lift",
            "vinyl_dj",
            "wild_break",
        ):
            self.assertIn(expected, text)

    def test_preset_slider_and_apply_preset(self):
        self.assertIn(
            "slider23:preset=0<0,7,1{Custom,Subtle Groove,Club Build,Dub Throw,Glitch Hop,Trance Lift,Vinyl DJ,Wild Break}>Preset",
            self.lines,
        )
        self.assertIn("function apply_preset(p)", self.src)
        for idx in range(1, 8):
            self.assertRegex(self.src, rf"\bp\s*==\s*{idx}\b", f"missing preset branch p == {idx}")
        self.assertIn("preset != last_preset", self.src)


if __name__ == "__main__":
    unittest.main()
