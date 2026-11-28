"""als2ardour / import: Utility (StereoGain) and Limiter carried as Hypnomix Utility and Hypnomix Limiter;
what they cannot take listed, never guessed."""
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from tests import _isolate  # noqa: F401  (the test home)
from hypnomix.project import als_devices as AD
from hypnomix.project import als_devices_util as ADU
from tests.test_als2ardour import make_set
from tests.test_als_devices import A_TRACK, el, m


def util_xml(gain=1.0, width=1.0, mono="false", bass_mono="false", bass_freq=120.0,
             phase_l="false", phase_r="false", dc="false", mute="false", balance=0.0,
             channel_mode=1, ms_mode="false", ms_bal=1.0, audition="false", on="true"):
    # element names as in Live 12's own Utility presets
    return (f'<StereoGain Id="10">{m("On", on)}{m("Gain", gain)}{m("StereoWidth", width)}'
            f'{m("Mono", mono)}{m("BassMono", bass_mono)}{m("BassMonoFrequency", bass_freq)}'
            f'{m("PhaseInvertL", phase_l)}{m("PhaseInvertR", phase_r)}{m("DcFilter", dc)}'
            f'{m("Mute", mute)}{m("Balance", balance)}{m("ChannelMode", channel_mode)}'
            f'{m("MidSideBalance", ms_bal)}<MidSideBalanceOn Value="{ms_mode}" />'
            f'<BassMonoAudition Value="{audition}" /></StereoGain>')


def lim_xml(gain=0.0, ceiling=-1.0, release=100.0, auto_rel="false", lookahead=0,
            mode=2, routing=0, link=1.0, maximize="false", on="true"):
    # element names as in Live 12's own Limiter presets (Mode 2 = True Peak, Routing 1 = M/S)
    return (f'<Limiter Id="11">{m("On", on)}{m("Gain", gain)}{m("Ceiling", ceiling)}'
            f'{m("Release", release)}{m("AutoRelease", auto_rel)}{m("LinkAmount", link)}'
            f'{m("LinkAmountMidSide", 0)}{m("Lookahead", lookahead)}{m("Routing", routing)}'
            f'{m("Mode", mode)}{m("Maximize", maximize)}</Limiter>')


class UtilityTests(unittest.TestCase):
    def test_every_control_maps_to_right_port_and_value(self):
        ps, summary, notes = ADU.utility(el(util_xml(
            gain=2.0, width=1.5, mono="true", bass_mono="true", bass_freq=140.0,
            phase_l="true", phase_r="true", dc="true", mute="true", balance=-0.25,
        )))
        self.assertEqual(len(ps), 1)
        self.assertEqual(ps[0].name, "Hypnomix Utility")
        self.assertTrue(ps[0].active)
        v = ps[0].values
        self.assertAlmostEqual(v["Gain"], 6.0206, places=3)
        self.assertEqual(v["Width"], 150.0)
        self.assertEqual(v["Mono"], 1)
        self.assertEqual(v["Bass Mono"], 1)
        self.assertEqual(v["Bass Mono Frequency"], 140.0)
        self.assertEqual(v["Phase Invert L"], 1)
        self.assertEqual(v["Phase Invert R"], 1)
        self.assertEqual(v["DC Filter"], 1)
        self.assertEqual(v["Mute"], 1)
        self.assertEqual(v["Balance"], -25.0)
        self.assertEqual(v["Enable"], 1)
        self.assertFalse(notes, notes)
        # Verify Processor XML port indices and symbols
        rt = ET.Element("Route")
        n = iter(range(1000, 2000))
        p = AD.write(rt, ps[0], lambda: str(next(n)))
        self.assertEqual(p.get("unique-id"), "urn:hypnomix:utility")
        ctl = {c.get("symbol"): (c.get("parameter"), c.get("value")) for c in p.findall("Controllable")}
        self.assertEqual(ctl["width"], ("1", "150"))
        self.assertEqual(ctl["mono"], ("2", "1"))
        self.assertEqual(ctl["bassmono"], ("3", "1"))
        self.assertEqual(ctl["bassfreq"], ("4", "140"))
        self.assertEqual(ctl["phase_l"], ("5", "1"))
        self.assertEqual(ctl["phase_r"], ("6", "1"))
        self.assertEqual(ctl["dc"], ("7", "1"))
        self.assertEqual(ctl["mute"], ("8", "1"))
        self.assertEqual(ctl["balance"], ("9", "-25"))
        self.assertEqual(ctl["enable"], ("10", "1"))

    def test_width_0_and_200_and_clamping(self):
        ps0, _, notes0 = ADU.utility(el(util_xml(width=0.0)))
        self.assertEqual(ps0[0].values["Width"], 0.0)
        self.assertFalse(notes0)
        ps200, _, notes200 = ADU.utility(el(util_xml(width=2.0)))
        self.assertEqual(ps200[0].values["Width"], 200.0)
        self.assertFalse(notes200)
        ps_over, _, notes_over = ADU.utility(el(util_xml(width=3.5)))
        self.assertEqual(ps_over[0].values["Width"], 200.0)
        self.assertTrue(any("Width" in x and "outside" in x for x in notes_over))

    def test_bass_mono_freq_clamp_and_channel_modes_and_off(self):
        ps, _, notes = ADU.utility(el(util_xml(bass_mono="true", bass_freq=800.0, channel_mode=3, on="false")))
        self.assertFalse(ps[0].active)
        self.assertEqual(ps[0].values["Bass Mono Frequency"], 500.0)
        text = "\n".join(notes)
        self.assertIn("Bass Mono Frequency 800 Hz is outside", text)
        self.assertIn("Channel mode (Swap) is not carried", text)
        for mode, label in ((0, "Left"), (2, "Right")):
            _, _, n2 = ADU.utility(el(util_xml(channel_mode=mode)))
            self.assertIn(f"Channel mode ({label}) is not carried", "\n".join(n2))


class LimiterTests(unittest.TestCase):
    def test_ceiling_release_lookahead_and_true_peak(self):
        for idx, ms in ((0, 1.5), (1, 3.0), (2, 6.0)):
            ps, summary, notes = ADU.limiter(el(lim_xml(gain=4.5, ceiling=-1.5, release=250.0,
                                                        lookahead=idx, mode=2)))
            v = ps[0].values
            self.assertEqual((v["Gain"], v["Ceiling"], v["Release"], v["Lookahead"], v["True Peak"]),
                             (4.5, -1.5, 250.0, ms, 1))
            self.assertFalse(notes, notes)
            self.assertIn(f"lookahead {ms:g} ms", summary)
        rt = ET.Element("Route")
        n = iter(range(2000, 3000))
        p = AD.write(rt, ps[0], lambda: str(next(n)))
        self.assertEqual(p.get("unique-id"), "urn:hypnomix:limiter")
        ctl = {c.get("symbol"): (c.get("parameter"), c.get("value")) for c in p.findall("Controllable")}
        self.assertEqual(ctl["gain"], ("0", "4.5"))
        self.assertEqual(ctl["ceiling"], ("1", "-1.5"))
        self.assertEqual(ctl["release"], ("2", "250"))
        self.assertEqual(ctl["lookahead"], ("3", "6"))
        self.assertEqual(ctl["truepeak"], ("4", "1"))
        self.assertEqual(ctl["enable"], ("5", "1"))

    def test_auto_release_noted_and_ms_link_not_carried_and_clamps(self):
        ps, _, notes = ADU.limiter(el(lim_xml(gain=30.0, ceiling=-18.0, release=2000.0,
                                              auto_rel="true", routing=1, on="false")))
        self.assertFalse(ps[0].active)
        v = ps[0].values
        self.assertEqual((v["Gain"], v["Ceiling"], v["Release"]), (24.0, -12.0, 1000.0))
        text = "\n".join(notes)
        self.assertIn("Auto Release is not carried", text)
        self.assertIn("M/S routing is not carried", text)
        self.assertIn("Gain +30.0 dB is outside", text)
        self.assertIn("Ceiling -18.00 dB is outside", text)
        self.assertIn("Release 2000 ms is outside", text)


class ConvertedUtilLimiter(unittest.TestCase):
    def test_convert_carries_utility_and_limiter_and_lists_in_report(self):
        from hypnomix.project import als2ardour as A
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            devs = (util_xml(gain=0.5, width=0.8, bass_mono="true", bass_freq=110.0)
                    + lim_xml(gain=3.0, ceiling=-1.0, release=120.0, lookahead=1, mode=2))
            extra = A_TRACK.format(devs=devs, path=d / "vox.wav")
            als = make_set(d, extra=extra)
            out = d / "Demo (HypnoMix)"
            A.convert(als, out, log=lambda *x: None)
            sess = next(out.glob("*.ardour"))
            rt = next(r for r in ET.parse(sess).getroot().iter("Route") if r.get("name") == "Extra")
            procs = [p for p in rt.findall("Processor") if p.get("type") == "lv2"]
            self.assertEqual([p.get("unique-id") for p in procs], ["urn:hypnomix:utility", "urn:hypnomix:limiter"])
            u_ports = {x.get("symbol"): x.get("value") for x in procs[0].find("lv2")}
            self.assertEqual((u_ports["width"], u_ports["bassmono"], u_ports["bassfreq"]), ("80", "1", "110"))
            l_ports = {x.get("symbol"): x.get("value") for x in procs[1].find("lv2")}
            self.assertEqual((l_ports["gain"], l_ports["ceiling"], l_ports["lookahead"], l_ports["truepeak"]),
                             ("3", "-1", "3", "1"))
            rep = (out / "IMPORT-REPORT.md").read_text(encoding="utf-8")
            self.assertIn("Utility -> Hypnomix Utility", rep)
            self.assertIn("Limiter -> Hypnomix Limiter", rep)
            self.assertIn("Utility and Limiter", rep)


class RealElementNames(unittest.TestCase):
    def test_mid_side_balance(self):
        for bal, width in ((0.0, 0.0), (0.5, 50.0), (1.0, 100.0), (1.5, 200.0), (2.0, 200.0)):
            ps, _, notes = ADU.utility(el(util_xml(ms_mode="true", ms_bal=bal, width=1.0)))
            self.assertAlmostEqual(ps[0].values["Width"], width, places=3)
            self.assertEqual(any("Mid/Side balance" in x for x in notes), bal != 1.0, notes)
        ps, _, notes = ADU.utility(el(util_xml(ms_mode="false", ms_bal=0.0, width=1.0)))
        self.assertEqual(ps[0].values["Width"], 100.0)            # balance is ignored when M/S is off
        self.assertFalse(notes, notes)

    def test_bass_mono_audition_listed(self):
        _, _, notes = ADU.utility(el(util_xml(bass_mono="true", audition="true")))
        self.assertIn("Bass Mono audition", "\n".join(notes))

    def test_limiter_modes_link_and_maximize(self):
        ps, _, notes = ADU.limiter(el(lim_xml(mode=0)))
        self.assertEqual(ps[0].values["True Peak"], 0)
        self.assertFalse(notes, notes)
        ps, _, notes = ADU.limiter(el(lim_xml(mode=1)))
        self.assertEqual(ps[0].values["True Peak"], 0)
        self.assertIn("Soft Clip mode is not carried", "\n".join(notes))
        _, _, notes = ADU.limiter(el(lim_xml(link=0.0)))
        self.assertIn("Link (0 %) is not carried", "\n".join(notes))
        _, _, notes = ADU.limiter(el(lim_xml(maximize="true")))
        self.assertIn("Maximize", "\n".join(notes))

    def test_limiter_from_before_live_12(self):
        old = ('<Limiter Id="1">' + m("On", "true") + m("Gain", 0) + m("Ceiling", -0.3) + m("Release", 300)
               + m("AutoRelease", "false") + m("Lookahead", 1) + m("LinkChannels", "{}") + '</Limiter>')
        ps, _, notes = ADU.limiter(el(old.format("true")))
        self.assertEqual((ps[0].values["Lookahead"], ps[0].values["True Peak"]), (3.0, 0))
        self.assertFalse(notes, notes)
        _, _, notes = ADU.limiter(el(old.format("false")))
        self.assertIn("L/R (unlinked) mode is not carried", "\n".join(notes))

    def test_util_module_imports_on_its_own(self):
        import subprocess
        import sys
        r = subprocess.run([sys.executable, "-c", "import hypnomix.project.als_devices_util as u; "
                            "from hypnomix.project import als_devices as a; assert 'Limiter' in a.CARRIERS"],
                           cwd=str(Path(__file__).resolve().parents[1]), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
