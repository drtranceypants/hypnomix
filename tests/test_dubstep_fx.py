"""Tests for HypnoMix Dubstep plugin (Lua DSP + Python offline DSP + Dubstep Mode UI)."""
from pathlib import Path
import shutil
import subprocess
import unittest

import numpy as np

from hypnomix.ardour import install as ardour_install
from hypnomix.session.dubstep_fx import (
    PRESETS,
    WOBBLE_DIVISIONS,
    auto_wobble_div_index,
    process_dubstep,
)

ROOT = Path(__file__).resolve().parents[1]



class DubstepTest(unittest.TestCase):
    def test_dubstep_lua_bundled_and_registered(self):
        assert "hypnomix_dubstep.lua" in ardour_install.LUA_FILES
        lua_path = ROOT / "hypnomix" / "ardour" / "lua" / "hypnomix_dubstep.lua"
        assert lua_path.is_file()
        txt = lua_path.read_text(encoding="utf-8")
        self.assertRegex(txt, r'(\["name"\]|\bname)\s*=\s*"HypnoMix Dubstep"')
        self.assertRegex(txt, r"function dsp_params\s*\(\)")
        self.assertRegex(txt, r"function dsp_init\s*\(rate\)")
        self.assertRegex(txt, r"function dsp_run(map)?\s*\(")


    def test_rhythmic_auto_wobble_downbeat_and_last_upbeat(self):
        # Downbeats lock cleanly onto 1/1 (index 0)
        for b in (0.0, 0.1, 2.0, 4.0, 8.0):
            assert auto_wobble_div_index(b, base_idx=4, last_upbeat_push=0.94, rest_prob=0.18, return_mode="1&3") == 0
        # Last upbeat of the bar (beat 3.75) surges to highest divisions (1/8T / 1/16 / 1/16T)
        last_idx = auto_wobble_div_index(3.75, base_idx=4, last_upbeat_push=0.94, rest_prob=0.18, return_mode="1&3")
        assert last_idx >= 6, f"expected >= 1/16 on last upbeat, got {WOBBLE_DIVISIONS[last_idx]}"


    def test_clean_flat_bypass_and_all_presets_safe(self):
        sr = 48000
        t = np.linspace(0, 1.5, int(sr * 1.5), endpoint=False)
        sig = 0.25 * np.sin(2 * np.pi * 65.0 * t) + 0.18 * np.sin(2 * np.pi * 440.0 * t)
        stereo = np.stack([sig, sig * 0.95], axis=-1).astype(np.float32)

        flat = process_dubstep(stereo, sr=sr, preset="clean_flat")
        assert np.allclose(flat, stereo, atol=1e-5)

        for name in PRESETS:
            out = process_dubstep(stereo, sr=sr, params={"bpm": 140.0}, preset=name)
            assert out.shape == stereo.shape
            assert np.all(np.isfinite(out)), f"non-finite output in preset {name}"
            assert float(np.max(np.abs(out))) <= 0.98, f"clipped in preset {name}"


    def test_js_syntax_and_html_wiring(self):
        dj_js = ROOT / "hypnomix" / "app" / "daw" / "js" / "dj.js"
        dub_js = ROOT / "hypnomix" / "app" / "daw" / "js" / "dubstep.js"
        idx_html = ROOT / "hypnomix" / "app" / "daw" / "index.html"
        assert dub_js.is_file()
        assert 'src="js/dubstep.js"' in idx_html.read_text(encoding="utf-8")
        dub_src = dub_js.read_text(encoding="utf-8")
        dj_src = dj_js.read_text(encoding="utf-8")
        assert "apply_to: 'bass_drums'" in dub_src
        assert "enabled: false" in dub_src
        assert "id: 'dubPowerToggle'" in dub_src
        assert "dubSlowMoToggle" not in dub_src
        assert "djEnabled: false" in dj_src
        assert "button#djPowerToggle" in dj_src
        assert PRESETS["instant_dubstep"]["apply_to"] == "bass_drums"
        if not shutil.which("node"):
            self.skipTest("node is not installed")
        for p in (dj_js, dub_js):
            r = subprocess.run(["node", "--check", str(p)], capture_output=True, text=True, encoding="utf-8")
            assert r.returncode == 0, f"JS syntax error in {p.name}: {r.stderr}"


if __name__ == "__main__":
    unittest.main()
