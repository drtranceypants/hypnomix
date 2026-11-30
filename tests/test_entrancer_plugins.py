"""Tests for The Entrancer REAPER JSFX, HypnoMix Studio Lua DSP, installers, and wiki article."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.ardour import (
    LUA_DSP_DIR,
    LUA_FILES,
    ardour_scripts_dir,
    install_lua_dsp,
    studio_scripts_dir,
    sync_studio_scripts,
)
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

    def test_sync_studio_scripts_bundles_into_engine_kit_and_binary(self):
        with tempfile.TemporaryDirectory() as td:
            kit = Path(td) / "engine" / "0.3.0"
            (kit / "bin").mkdir(parents=True)
            (kit / "share").mkdir(parents=True)
            eng = kit / "bin" / "hypnomix-engine"
            eng.write_text("#!/bin/sh\n", encoding="utf-8")
            (kit / "COPYING").write_text("GNU GENERAL PUBLIC LICENSE\n", encoding="utf-8")
            (kit / "SOURCE.txt").write_text("GPL v2 source\n", encoding="utf-8")

            # From kit root (CI / unpacked kit)
            out_kit = sync_studio_scripts(kit)
            self.assertEqual(out_kit, kit / "share" / "scripts")
            self.assertTrue((kit / "share" / "scripts" / "hypnomix_entrancer.lua").is_file())
            self.assertTrue((kit / "share" / "scripts" / "hypnomix_turnaround.lua").is_file())

            # From engine binary path (updates stale script)
            (kit / "share" / "scripts" / "hypnomix_entrancer.lua").write_text("-- stale\n", encoding="utf-8")
            out_bin = sync_studio_scripts(eng)
            self.assertEqual(out_bin, kit / "share" / "scripts")
            self.assertEqual(
                (kit / "share" / "scripts" / "hypnomix_entrancer.lua").read_bytes(),
                LUA_FILE.read_bytes(),
            )

            # Installed add-on kit marked by ADDON.json also qualifies
            addon_kit = Path(td) / "addon" / "0.4.0"
            (addon_kit / "bin").mkdir(parents=True)
            addon_eng = addon_kit / "bin" / "hypnomix-engine"
            addon_eng.write_text("#!/bin/sh\n", encoding="utf-8")
            (addon_kit / "ADDON.json").write_text('{"engine": "0.4.0"}\n', encoding="utf-8")
            self.assertEqual(sync_studio_scripts(addon_eng), addon_kit / "share" / "scripts")

            # Dev build tree (bin/hypnomix-engine + share/, no kit markers) is NOT written into
            dev_tree = Path(td) / "dev-build"
            (dev_tree / "bin").mkdir(parents=True)
            (dev_tree / "share").mkdir(parents=True)
            dev_eng = dev_tree / "bin" / "hypnomix-engine"
            dev_eng.write_text("#!/bin/sh\n", encoding="utf-8")
            self.assertIsNone(studio_scripts_dir(dev_tree))
            self.assertIsNone(studio_scripts_dir(dev_eng))
            self.assertIsNone(sync_studio_scripts(dev_eng))
            self.assertFalse((dev_tree / "share" / "scripts").exists())

            # Non-engine binary inside a kit dir is ignored
            other_bin = kit / "bin" / "other-tool"
            other_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            self.assertIsNone(studio_scripts_dir(other_bin))

            # Non-kit path returns None without creating anything
            other = Path(td) / "not-a-kit"
            other.mkdir()
            self.assertIsNone(studio_scripts_dir(other))
            self.assertIsNone(sync_studio_scripts(other))

    def test_daw_spawn_syncs_scripts_only_when_launching(self):
        from hypnomix.app import daw

        with tempfile.TemporaryDirectory() as td:
            kit = Path(td) / "kit"
            (kit / "bin").mkdir(parents=True)
            eng = kit / "bin" / "hypnomix-engine"
            eng.write_text("#!/bin/sh\n", encoding="utf-8")
            (kit / "COPYING").write_text("GNU GENERAL PUBLIC LICENSE\n", encoding="utf-8")
            (kit / "SOURCE.txt").write_text("GPL v2 source\n", encoding="utf-8")

            e = daw.Engine()
            with mock.patch.object(e, "binary", return_value=eng), mock.patch(
                "hypnomix.ardour.sync_studio_scripts"
            ) as m_sync:
                # No session/new -> early return, no disk sync
                self.assertIsNone(e._spawn())
                m_sync.assert_not_called()

                # With a new session -> sync runs right before Popen
                with mock.patch("hypnomix.app.daw.subprocess.Popen", side_effect=OSError("boom")):
                    self.assertIsNone(e._spawn(new=(td, "demo")))
                m_sync.assert_called_once_with(eng, ignore_errors=True)

    def test_engine_release_workflow_uses_sync_studio_scripts(self):
        wf = (ROOT / ".github" / "workflows" / "engine-release.yml").read_text(encoding="utf-8")
        self.assertEqual(wf.count("sync_studio_scripts"), 4)
        self.assertNotIn("hypnomix/ardour/lua/*.lua", wf)
        self.assertNotIn(r"hypnomix\ardour\lua\*.lua", wf)

    def test_daw_plugins_parses_entrancer_lua_and_marks_stock(self):
        from hypnomix.app import daw_plugins
        meta = daw_plugins.lua_script(LUA_FILE)
        self.assertIsNotNone(meta)
        self.assertEqual(len(meta["params"]), 19)
        self.assertEqual(meta["params"]["18"].get("unit"), "BPM")
        what, src = daw_plugins.describe({"name": "HypnoMix Entrancer", "type": "lua"})
        self.assertEqual(src, "stock")
        self.assertEqual(what, "hypnotic bus FX")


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
