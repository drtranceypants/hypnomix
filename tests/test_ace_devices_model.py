"""Unit tests for ACE / HypnoMix LV2 device recognition and modeling across audit, devices, sidechain, and duck."""
import unittest
from types import SimpleNamespace

import numpy as np

from hypnomix.engineer import devices as DV
from hypnomix.engineer import duck as DK
from hypnomix.engineer import sidechain as SC
from hypnomix.session import audit as AU


def _dev(uid="", name="", params=None, on=True):
    return SimpleNamespace(uid=uid, name=name, params=params or {}, on=on)


class TestAceDeviceRecognition(unittest.TestCase):
    def test_recognizes_all_six_devices_by_uid(self):
        cases = [
            (_dev(uid="urn:ardour:a-eq", name="ACE EQ"), "a-eq"),
            (_dev(uid="urn:ardour:a-comp#stereo", name="ACE Compressor (stereo)"), "a-comp"),
            (_dev(uid="urn:hypnomix:saturator", name="HypnoMix Saturator"), "hx-saturator"),
            (_dev(uid="urn:hypnomix:multiband", name="HypnoMix Multiband"), "hx-multiband"),
            (_dev(uid="urn:hypnomix:reverb", name="HypnoMix Reverb"), "hx-reverb"),
            (_dev(uid="urn:hypnomix:deess", name="HypnoMix De-Esser"), "hx-deess"),
        ]
        for dev, expected in cases:
            self.assertEqual(DV.ace_device_kind(dev), expected)

    def test_recognizes_by_name_fallback_and_ignores_unknown(self):
        self.assertEqual(DV.ace_device_kind(_dev(name="ACE EQ")), "a-eq")
        self.assertEqual(DV.ace_device_kind(_dev(name="ACE Compressor")), "a-comp")
        self.assertEqual(DV.ace_device_kind(_dev(name="HypnoMix Saturator")), "hx-saturator")
        self.assertEqual(DV.ace_device_kind(_dev(name="HypnoMix Multiband")), "hx-multiband")
        self.assertEqual(DV.ace_device_kind(_dev(name="HypnoMix Reverb")), "hx-reverb")
        self.assertEqual(DV.ace_device_kind(_dev(name="HypnoMix De-Esser")), "hx-deess")
        self.assertIsNone(DV.ace_device_kind(_dev(uid="urn:other:foo", name="Third Party EQ")))


class TestAceEqModel(unittest.TestCase):
    def test_read_ace_eq_hp_lp_slopes_and_bands(self):
        d = _dev(
            uid="urn:ardour:a-eq",
            name="ACE EQ",
            params={
                "Enable": 1.0,
                "Master Gain": -1.5,
                "High Pass": 1.0,
                "High Pass Frequency": 80.0,
                "High Pass Slope": 48.0,
                "Low Pass": 1.0,
                "Low Pass Frequency": 14000.0,
                "Low Pass Slope": 12.0,
                "Filter 1": 1.0,
                "Frequency 1": 300.0,
                "Gain 1": -3.0,
                "Bandwidth 1": 1.0,
            },
        )
        m = DV.read_ace_eq(d)
        self.assertTrue(m["on"])
        self.assertAlmostEqual(m["master_gain_db"], -1.5)
        self.assertTrue(m["hp"]["present"])
        self.assertTrue(m["hp"]["on"])
        self.assertEqual(m["hp"]["freq"], 80.0)
        self.assertEqual(m["hp"]["slope"], 48)
        self.assertTrue(m["lp"]["on"])
        self.assertEqual(m["lp"]["freq"], 14000.0)
        self.assertEqual(m["lp"]["slope"], 12)
        b1 = next(b for b in m["bands"] if b["label"] == "1")
        self.assertEqual(b1["mode"], "Bell")
        self.assertAlmostEqual(b1["freq"], 300.0)
        self.assertAlmostEqual(b1["gain"], -3.0)
        self.assertAlmostEqual(b1["q"], 1.4142, places=3)


class TestAceCompModelAndSimulation(unittest.TestCase):
    def test_read_ace_comp_range_auto_release_mix_sidechain(self):
        d = _dev(
            uid="urn:ardour:a-comp#stereo",
            name="ACE Compressor (stereo)",
            params={
                "Enable": 1.0,
                "Threshold": -18.0,
                "Ratio": 4.0,
                "Attack": 5.0,
                "Release": 80.0,
                "Knee": 1.0,
                "Makeup": 2.5,
                "Range": 6.0,
                "Auto Release": 1.0,
                "Mix": 50.0,
                "Sidechain": 1.0,
            },
        )
        c, makeup = DV.ace_comp_settings(d)
        self.assertEqual(c["kind"], "ace_comp")
        self.assertTrue(c["on"])
        self.assertTrue(c["sc_on"])
        self.assertTrue(c["auto_release"])
        self.assertEqual(c["release"], SC.ACE_AUTO_MS)
        self.assertEqual(c["range_db"], 6.0)
        self.assertEqual(c["knee"], 6.0)
        self.assertAlmostEqual(c["dry_wet"], 0.5)
        self.assertAlmostEqual(makeup, 2.5)

    def test_ace_comp_range_off_and_simulation(self):
        d_full = _dev(
            uid="urn:ardour:a-comp#stereo",
            name="ACE Compressor (stereo)",
            params={"Threshold": -24.0, "Ratio": 8.0, "Attack": 1.0, "Release": 50.0, "Range": 60.0, "Mix": 100.0},
        )
        d_capped = _dev(
            uid="urn:ardour:a-comp#stereo",
            name="ACE Compressor (stereo)",
            params={"Threshold": -24.0, "Ratio": 8.0, "Attack": 1.0, "Release": 50.0, "Range": 4.0, "Mix": 100.0},
        )
        c_full = SC.read_ace_comp(d_full)
        c_capped = SC.read_ace_comp(d_capped)
        self.assertIsNone(c_full["range_db"])
        self.assertEqual(c_capped["range_db"], 4.0)

        t = np.linspace(0, 0.5, int(0.5 * SC.SR), endpoint=False)
        x = 0.5 * np.sin(2 * np.pi * 220 * t)
        gr_full = SC.heard(SC.gain_reduction(SC.detector(x, c_full), c_full), c_full)
        gr_capped = SC.heard(SC.gain_reduction(SC.detector(x, c_capped), c_capped), c_capped)
        self.assertLess(float(np.min(gr_full)), -6.0)
        self.assertGreaterEqual(float(np.min(gr_capped)), -4.05)


class TestHxDevicesModels(unittest.TestCase):
    def test_hx_saturator_curves_and_bypass(self):
        x = np.array([0.0, 0.25, 0.8, -0.8], dtype=float)
        d_hard = _dev(uid="urn:hypnomix:saturator", name="HypnoMix Saturator",
                      params={"Curve": 2.0, "Drive": 12.0, "Output": 0.0, "Mix": 100.0})
        y_hard, s_hard = DV.simulate_hx_saturator(x, d_hard)
        self.assertTrue(s_hard["hard"])
        self.assertEqual(s_hard["curve"], "Hard Clip")
        self.assertLessEqual(float(np.max(np.abs(y_hard))), 1.0 + 1e-9)

        d_off = _dev(uid="urn:hypnomix:saturator", name="HypnoMix Saturator",
                     params={"Enable": 0.0, "Curve": 2.0, "Drive": 12.0})
        y_off, s_off = DV.simulate_hx_saturator(x, d_off)
        self.assertFalse(s_off["on"])
        np.testing.assert_allclose(y_off, x)

    def test_hx_multiband_reverb_deess_readers(self):
        mb = DV.read_hx_multiband(_dev(
            uid="urn:hypnomix:multiband",
            name="HypnoMix Multiband",
            params={"Low Crossover": 180.0, "High Crossover": 3200.0, "Low Threshold": -22.0, "Mix": 80.0},
        ))
        self.assertEqual(mb["low_crossover_hz"], 180.0)
        self.assertEqual(mb["high_crossover_hz"], 3200.0)
        self.assertAlmostEqual(mb["mix"], 0.8)
        self.assertEqual(mb["bands"]["low"]["threshold_db"], -22.0)

        rev = _dev(uid="urn:hypnomix:reverb", name="HypnoMix Reverb",
                   params={"Low Cut": 220.0, "Decay": 2.1, "Pre-Delay": 25.0, "Mix": 100.0})
        rm = DV.read_hx_reverb(rev)
        self.assertEqual(rm["low_cut_hz"], 220.0)
        self.assertEqual(DV.hx_reverb_low_cut(rev), 220.0)
        self.assertAlmostEqual(rm["decay_s"], 2.1)
        self.assertAlmostEqual(rm["predelay_ms"], 25.0)

        de = DV.read_hx_deess(_dev(
            uid="urn:hypnomix:deess",
            name="HypnoMix De-Esser",
            params={"Frequency": 7200.0, "Threshold": -20.0, "Range": 5.0, "Ratio": 4.0},
        ))
        self.assertEqual(de["freq_hz"], 7200.0)
        self.assertEqual(de["threshold_db"], -20.0)
        self.assertEqual(de["range_db"], 5.0)


class TestAuditAndDuckAceModels(unittest.TestCase):
    def test_audit_device_text_for_ace_and_hx_devices(self):
        comp = _dev(uid="urn:ardour:a-comp#stereo", name="ACE Compressor (stereo)",
                    params={"Range": 8.0, "Auto Release": 1.0, "Mix": 75.0, "Sidechain": 1.0})
        txt = AU.ardour_device_text(comp)
        self.assertIn("range 8 dB", txt)
        self.assertIn("auto release", txt)
        self.assertIn("mix 75%", txt)
        self.assertIn("sidechain", txt)

        mb = _dev(uid="urn:hypnomix:multiband", name="HypnoMix Multiband",
                  params={"Low Crossover": 200.0, "High Crossover": 2500.0, "Mix": 85.0})
        self.assertIn("200 Hz / 2500 Hz", AU.ardour_device_text(mb))
        self.assertIn("mix 85%", AU.ardour_device_text(mb))

        rev = _dev(uid="urn:hypnomix:reverb", name="HypnoMix Reverb",
                   params={"Low Cut": 200.0, "Decay": 1.8, "Mix": 100.0})
        rtxt = AU.ardour_device_text(rev)
        self.assertIn("low cut 200 Hz", rtxt)
        self.assertIn("decay 1.8 s", rtxt)

        de = _dev(uid="urn:hypnomix:deess", name="HypnoMix De-Esser",
                  params={"Frequency": 6500.0, "Threshold": -18.0, "Range": 6.0})
        dtxt = AU.ardour_device_text(de)
        self.assertIn("6500 Hz", dtxt)
        self.assertIn("range 6 dB", dtxt)

    def test_duck_ace_round_trip(self):
        d = _dev(uid="urn:ardour:a-comp#stereo", name="ACE Compressor (stereo)",
                 params={"Sidechain": 1.0, "Threshold": -24.0, "Ratio": 4.0, "Attack": 1.0,
                         "Release": 200.0, "Knee": 1.0, "Range": 6.0, "Mix": 100.0})
        self.assertTrue(DK.is_ace_duck_comp(d))
        c = SC.read_ace_comp(d)
        ports = DK.ace_duck_params(c)
        self.assertEqual(ports["Sidechain"], 1.0)
        self.assertEqual(ports["Threshold"], -24.0)
        self.assertEqual(ports["Knee"], 1.0)
        self.assertEqual(ports["Range"], 6.0)
        self.assertEqual(ports["Mix"], 100.0)


if __name__ == "__main__":
    unittest.main()
