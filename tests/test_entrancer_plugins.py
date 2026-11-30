"""Tests for The Entrancer REAPER JSFX, HypnoMix Studio Lua DSP, installers, and wiki article."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix import install as hx_install
from hypnomix.ardour import LUA_DSP_DIR, LUA_FILES, ardour_scripts_dir, install_lua_dsp
from hypnomix.reaper import probes

ROOT = Path(__file__).resolve().parents[1]
JSFX_FILE = probes.JSFX / "hypnomix_entrancer.jsfx"
LUA_FILE = LUA_DSP_DIR / "hypnomix_entrancer.lua"
WIKI_FILE = ROOT / "hypnomix" / "app" / "wiki" / "articles" / "31-z-entrancer.html"


class TestEntrancerJSFX(unittest.TestCase):
    def setUp(self):
        self.text = JSFX_FILE.read_text(encoding="utf-8")

    def test_header_and_pins(self):
        self.assertTrue(self.text.startswith("desc:HypnoMix Entrancer\n"))
        for pin in ("in_pin:left input", "in_pin:right input", "out_pin:left output", "out_pin:right output"):
            self.assertIn(pin, self.text)

    def test_sliders_present_and_well_formed(self):
        sliders = re.findall(r"^slider(\d+):(\w+)=([^<]+)<([^>]+)>(.+)$", self.text, re.M)
        self.assertEqual(len(sliders), 18)
        names = [name for _, name, _, _, _ in sliders]
        for expected in (
            "trance", "filter_pos", "filter_res", "filter_drift", "drift_bars",
            "reverb_mix", "reverb_size", "delay_mix", "delay_mode", "delay_div",
            "delay_fb", "phaser_mix", "width_mod", "pump_depth", "warmth",
            "washout", "keep_lows", "mix",
        ):
            self.assertIn(expected, names)
        self.assertIn("{Ping-Pong,Tape,Dub}", self.text)
        self.assertIn("{1/8,3/16,1/4}", self.text)

    def test_sections_smoothing_and_denormal_flush(self):
        for section in ("@init", "@slider", "@block", "@sample"):
            self.assertIn(section, self.text)
        self.assertIn("smooth_a", self.text)
        self.assertIn("flush_denorm", self.text)
        self.assertIn("DENORM = 1e-30", self.text)
        self.assertIn("DLY_MAX = ceil(max(srate, 44100) * 1.6);", self.text)
        # Balanced parentheses outside comments
        code = "\n".join(line.split("//", 1)[0] for line in self.text.splitlines())
        self.assertEqual(code.count("("), code.count(")"))


class TestEntrancerArdourLua(unittest.TestCase):
    def setUp(self):
        self.text = LUA_FILE.read_text(encoding="utf-8")

    def test_descriptor_and_callbacks(self):
        self.assertIn('["type"]    = "dsp"', self.text)
        self.assertIn('["name"]    = "HypnoMix Entrancer"', self.text)
        self.assertIn("function dsp_ioconfig ()", self.text)
        self.assertIn("audio_in = 2, audio_out = 2", self.text)
        self.assertIn("function dsp_params ()", self.text)
        self.assertIn("function dsp_init (rate)", self.text)
        self.assertIn("function dsp_run (ins, outs, n_samples)", self.text)

    def test_controls_smoothing_and_denormal_flush(self):
        for label in (
            "Trance Amount", "Filter Pos (-LP/+HP)", "Filter Resonance",
            "Reverb Wash", "Delay Mix", "Ping-Pong", "Tape", "Dub",
            "1/8", "3/16", "1/4", "Slow Phaser", "Width Breathe",
            "Trance Pump", "Warmth", "Washout", "Keep Lows (120 Hz)", "Wet/Dry Mix",
        ):
            self.assertIn(label, self.text)
        self.assertIn("smooth_a", self.text)
        self.assertIn("flush_denorm", self.text)
        self.assertIn("local DENORM = 1e-30", self.text)

    def test_luac_syntax_if_available(self):
        luac = shutil.which("luac")
        if not luac:
            self.skipTest("luac not installed")
        res = subprocess.run([luac, "-p", str(LUA_FILE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stderr)


class TestEntrancerInstallers(unittest.TestCase):
    def test_reaper_install_copies_entrancer(self):
        from hypnomix.reaper import probes
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "Effects" / "hypnomix"
            out = probes.install(dest=dest)
            self.assertEqual(out, dest)
            self.assertTrue((dest / "hypnomix_entrancer.jsfx").is_file())
            self.assertTrue((dest / "hypnomix_main.jsfx").is_file())
            self.assertTrue((dest / "hypnomix_probe.jsfx").is_file())

    def test_ardour_install_copies_lua_dsp(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "scripts"
            out = install_lua_dsp(dest=dest)
            self.assertEqual(out, dest)
            for fname in LUA_FILES:
                self.assertTrue((dest / fname).is_file())

    def test_ardour_scripts_dir_env_override(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"HYPNOMIX_ARDOUR_SCRIPTS": td}):
                self.assertEqual(ardour_scripts_dir(), Path(td))
                out = install_lua_dsp()
                self.assertEqual(out, Path(td))
                self.assertTrue((Path(td) / "hypnomix_entrancer.lua").is_file())


class TestEntrancerWiki(unittest.TestCase):
    def test_wiki_article_documents_all_platforms(self):
        self.assertTrue(WIKI_FILE.is_file())
        text = WIKI_FILE.read_text(encoding="utf-8")
        for header in ("title: The Entrancer", "group: Tools", "teaser:"):
            self.assertIn(header, text)
        for platform_ref in (
            "HypnoMix Studio",
            "Ableton Live",
            "Max for Live",
            "hypnomix_entrancer.jsfx",
            "hypnomix_entrancer.lua",
            "hypnomix reaper probes install",
        ):
            self.assertIn(platform_ref, text)
        self.assertNotIn("install_lua_dsp()", text)
        self.assertNotIn("hypnomix ardour install", text)


if __name__ == "__main__":
    unittest.main()
