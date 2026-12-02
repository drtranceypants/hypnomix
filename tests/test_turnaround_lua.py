"""Unit tests for the HypnoMix Studio Turnaround Lua DSP plug-in."""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw_plugins

ROOT = Path(__file__).resolve().parents[1]
LUA_FILE = ROOT / "hypnomix" / "ardour" / "lua" / "hypnomix_turnaround.lua"

EXPECTED_PARAMS = [
    "Phrase",
    "Where",
    "Grow (2x / 4x)",
    "Chance",
    "Level",
    "Seed",
    "Evolve",
    "Offset",
    "Keep Lows (<150 Hz)",
    "Wet Mix",
    "Fill Now",
    "Weight: Repeat",
    "Weight: Roll",
    "Weight: Reverse",
    "Weight: Tape Stop",
    "Weight: Half-Time",
    "Weight: Drop",
    "Weight: Filter Sweep",
    "Weight: Gate",
    "Weight: Crush",
    "Weight: Echo",
    "Weight: Rearrange",
    "Preset",
    "Tempo (BPM)",
    "Weight: Tape Echo",
    "Weight: Ping-Pong",
    "Weight: Dub",
    "Weight: Spiral",
    "Weight: Backspin",
    "Weight: Scratch",
    "Weight: Jet",
    "Mode",
]

EXPECTED_UNITS = {
    "Phrase": "bars",
    "Where": "steps",
    "Evolve": "phrases",
    "Offset": "bars",
    "Tempo (BPM)": "BPM",
}

EXPECTED_PRESETS = [
    "Subtle Groove",
    "Club Build",
    "Dub Throw",
    "Glitch Hop",
    "Trance Lift",
    "Vinyl DJ",
    "Wild Break",
    "Classic Snare Roll",
    "Reverse Suck-Back",
    "Tape Stop & Drop",
    "Echo Throw Randomizer",
    "Ping-Pong Scatter",
    "Tape Echo Throws",
    "Spiral Echo Riser",
    "Gate & Jet Turn",
    "Four-Bar Pocket Fill",
]


def _extract_lua_function(text, name):
    """Extract the body of a top-level `function <name> (...) ... end` block."""
    m = re.search(rf"^function\s+{re.escape(name)}\s*\([^\n]*\)\n(.*?)^end\b", text, re.M | re.S)
    if not m:
        return None
    return m.group(1)


def _strip_lua_comments(code):
    code = re.sub(r"--\[\[.*?\]\]", "", code, flags=re.S)
    return re.sub(r"--[^\n]*", "", code)


class TestTurnaroundStudioLua(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = LUA_FILE.read_text(encoding="utf-8")

    def test_descriptor_and_callbacks(self):
        self.assertIn('["type"]    = "dsp"', self.text)
        self.assertIn('["name"]    = "HypnoMix Turnaround"', self.text)
        self.assertIn("function dsp_ioconfig ()", self.text)
        self.assertIn("audio_in = 2, audio_out = 2", self.text)
        self.assertIn("function dsp_options ()", self.text)
        self.assertIn("time_info = true", self.text)
        self.assertIn("function dsp_params ()", self.text)
        self.assertIn("function dsp_init (rate)", self.text)
        self.assertIn("function dsp_run (ins, outs, n_samples)", self.text)

    def test_parses_with_daw_plugins_lua_script(self):
        meta = daw_plugins.lua_script(LUA_FILE)
        self.assertIsNotNone(meta, "daw_plugins.lua_script failed to parse hypnomix_turnaround.lua")
        self.assertEqual(meta["by"], "index")
        self.assertEqual(meta["names"], EXPECTED_PARAMS)

        by_name = {p["name"]: p for p in meta["params"].values()}
        for param_name, unit in EXPECTED_UNITS.items():
            self.assertIn(param_name, by_name, f"missing parsed param: {param_name}")
            self.assertEqual(by_name[param_name].get("unit"), unit)

        self.assertEqual(by_name["Phrase"]["def"], 4)
        self.assertEqual(by_name["Where"]["def"], 8)
        self.assertEqual(by_name["Chance"]["def"], 0.75)
        self.assertEqual(by_name["Level"]["def"], 2)
        self.assertEqual(by_name["Wet Mix"]["def"], 1.0)
        self.assertEqual(by_name["Tempo (BPM)"]["def"], 120.0)

        preset_names = [p["name"] for p in meta["presets"]]
        self.assertEqual(preset_names, EXPECTED_PRESETS)

    def test_preallocation_in_dsp_init_and_40bpm_sizing(self):
        init_body = _extract_lua_function(self.text, "dsp_init")
        self.assertIsNotNone(init_body, "dsp_init not found")
        self.assertIn("ARDOUR.DSP.DspShm(", init_body)
        self.assertIn("cmem:clear()", init_body)

        m_buf = re.search(r"\blocal\s+BUF_SECONDS\s*=\s*([0-9.]+)", self.text)
        m_ebuf = re.search(r"\blocal\s+EBUF_SECONDS\s*=\s*([0-9.]+)", self.text)
        self.assertIsNotNone(m_buf)
        self.assertIsNotNone(m_ebuf)
        # At 40 BPM, 1 bar = 6.0 s; reverse/rearrange need up to 1.5 bars = 9.0 s; 3/16 echo needs 1.125 s.
        self.assertGreaterEqual(float(m_buf.group(1)), 9.0)
        self.assertGreaterEqual(float(m_ebuf.group(1)), 1.125)

    def test_dsp_run_has_no_rt_allocations(self):
        run_body = _extract_lua_function(self.text, "dsp_run")
        self.assertIsNotNone(run_body, "dsp_run not found")
        code = _strip_lua_comments(run_body)
        self.assertNotIn("{", code, "table constructor allocation found in dsp_run")
        self.assertNotIn("}", code, "table constructor allocation found in dsp_run")
        self.assertNotIn("DspShm", code, "DspShm allocation found in dsp_run")
        self.assertNotIn("table.", code, "table.* call found in dsp_run")

    def test_all_11_effects_and_primitives_present(self):
        run_body = _extract_lua_function(self.text, "dsp_run")
        self.assertIsNotNone(run_body)
        for fx_id in range(1, 19):
            self.assertRegex(run_body, rf"\bfx\s*==\s*{fx_id}\b", f"missing effect branch fx == {fx_id}")
        for token in ("16807.0", "2147483647.0", "150.0 / srate", "flush_denorm", "time.beat", "time.beat_end"):
            self.assertIn(token, self.text, f"missing expected DSP primitive: {token}")

    def test_luac_syntax_if_available(self):
        luac = shutil.which("luac")
        if not luac:
            self.skipTest("luac not installed")
        res = subprocess.run([luac, "-p", str(LUA_FILE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stderr)


if __name__ == "__main__":
    unittest.main()
