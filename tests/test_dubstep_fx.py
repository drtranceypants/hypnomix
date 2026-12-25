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
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]


class DubstepTest(unittest.TestCase):
    def test_dubstep_lua_bundled_and_registered(self):
        assert "hypnomix_dubstep.lua" in ardour_install.LUA_FILES
        lua_path = ROOT / "hypnomix" / "ardour" / "lua" / "hypnomix_dubstep.lua"
        assert lua_path.is_file()
        txt = lua_path.read_text(encoding="utf-8")
        assert 'name = "HypnoMix Dubstep"' in txt
        assert "function dsp_params()" in txt
        assert "function dsp_init(rate)" in txt
        assert "function dsp_runmap(bufs, in_map, out_map, n_samples, offset)" in txt
        # the rhythm lives in the plug-in as named patterns; the key note is tracked only to tune the comb
        assert txt.count("add_pattern(") >= 20
        assert "local function track_pitch()" in txt
        # v6: effects only - no oscillator and no note controls; call and response is built in
        for gone in ('"Synth Blend"', '"Note Follow"', '"Root Note"', '"Pitch Dive"', '"Voice B Pitch"'):
            assert gone not in txt
        assert 'name = "Harmonics"' in txt
        assert 'name = "Answer Every"' in txt
        assert 'name = "Voice B Filter"' in txt
        assert 'name = "Vocal Room"' in txt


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


    def test_sliders_keep_dragging(self):
        # a full render while dragging replaced the slider under the pointer and ended the drag
        js = (ROOT / "hypnomix" / "app" / "daw" / "js" / "dubstep.js").read_text(encoding="utf-8")
        split = js[js.index("input.dub-sub-rng"):js.index("input.dub-sub-rng") + 600]
        self.assertNotIn("render()", split.split("})),")[0])
        self.assertIn("if (_sliderDrag) { _renderPending = true; return; }", js)

    def test_js_syntax_and_html_wiring(self):
        dj_js = ROOT / "hypnomix" / "app" / "daw" / "js" / "dj.js"
        dub_js = ROOT / "hypnomix" / "app" / "daw" / "js" / "dubstep.js"
        idx_html = ROOT / "hypnomix" / "app" / "daw" / "index.html"
        assert dub_js.is_file()
        assert 'src="js/dubstep.js"' in idx_html.read_text(encoding="utf-8")
        if shutil.which("node"):
            for p in (dj_js, dub_js):
                r = subprocess.run(["node", "--check", str(p)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
                assert r.returncode == 0, f"JS syntax error in {p.name}: {r.stderr}"
        dub_src = dub_js.read_text(encoding="utf-8")
        dj_src = dj_js.read_text(encoding="utf-8")
        assert "apply_to: 'bass_only'" in dub_src
        assert "enabled: false" in dub_src
        assert "id: 'dubPowerToggle'" in dub_src
        assert "dubSlowMoToggle" not in dub_src
        assert "djEnabled: false" in dj_src
        assert "button#djPowerToggle" in dj_src
        assert PRESETS["instant_dubstep"]["apply_to"] == "bass_drums"

    def test_dubstep_synth_styles_registry_and_automation(self):
        from hypnomix.session.dubstep_synth_styles import (
            DUBSTEP_STYLES,
            apply_predrop_vacuum,
            build_rhythmic_automation_curve,
            build_stacked_riser_and_impact,
            list_dubstep_styles,
        )
        # All 10 styles registered (5 bass_only + 5 full_drop) and wired to valid dubstep_fx presets
        assert len(DUBSTEP_STYLES) == 10
        assert len(list_dubstep_styles("bass_only")) == 5
        assert len(list_dubstep_styles("full_drop")) == 5
        for spec in DUBSTEP_STYLES.values():
            assert spec.fx_preset in PRESETS, f"missing fx_preset {spec.fx_preset} for {spec.key}"

        # Rhythmic automation curve stays bounded [0, 1] and monotonic in time
        pts = build_rhythmic_automation_curve(bpm=106.0, n_bars=8, drop_bar=4)
        assert len(pts) > 100
        times = [t for t, _ in pts]
        vals = [v for _, v in pts]
        assert times == sorted(times)
        assert min(vals) >= 0.0 and max(vals) <= 1.0

        # Click-free stacked riser + pre-drop vacuum stays finite and mutes vacuum window
        sr = 48000
        n_smp = int(12.0 * sr)
        riser = build_stacked_riser_and_impact(n_smp, sr, bpm=106.0, riser_start_sec=0.0, drop_sec=9.0566)
        assert riser.shape == (n_smp, 2)
        assert np.all(np.isfinite(riser))
        assert float(np.max(np.abs(riser))) > 0.05

        bed = np.ones((n_smp, 2), dtype=np.float64) * 0.5
        vac = apply_predrop_vacuum(bed, sr=sr, bpm=106.0, drop_sec=9.0566, vac_beats=1.5)
        # Center of 1.5-beat vacuum (~8.63s) must be silenced
        assert float(np.max(np.abs(vac[int(8.5 * sr) : int(8.8 * sr)]))) < 1e-6


if __name__ == "__main__":
    unittest.main()
