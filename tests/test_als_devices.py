"""als2ardour / import: EQ Eight, Glue Compressor and Saturator carried as ACE EQ (with its High Pass / Low Pass
bands), ACE Compressor (stereo) (with Range, Auto Release, Mix) and Hypnomix Saturator; what they cannot take listed,
never guessed. Small XML fixtures; one set converted and read back with the session reader."""
import itertools
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from tests import _isolate  # noqa: F401  (the test home)
from hypnomix.project import als_devices as AD
from tests.test_als2ardour import make_set


IDS = itertools.count(5000)


def m(tag, v):
    return f"<{tag}><Manual Value=\"{v}\"/><AutomationTarget Id=\"{next(IDS)}\"/></{tag}>"


def band(i, mode, freq, gain=0.0, q=0.71, on=True):
    return (f'<Bands.{i}><ParameterA>{m("IsOn", "true" if on else "false")}{m("Mode", mode)}{m("Freq", freq)}'
            f'{m("Gain", gain)}{m("Q", q)}</ParameterA></Bands.{i}>')


def eq8(bands, mode=0, scale=1, gain=0, adaptive="false", on="true"):
    return (f'<Eq8 Id="0">{m("On", on)}<Mode Value="{mode}"/>{m("GlobalGain", gain)}{m("Scale", scale)}'
            f'{"".join(bands)}<AdaptiveQ Value="{adaptive}"/>{m("AdaptiveQ", adaptive)}</Eq8>')


def glue_xml(thr=-20, ratio=1, attack=5, release=6, rng=3, makeup=2, dry_wet=0.6, clip="false", sc="false",
             sceq="false"):
    return (f'<GlueCompressor Id="1">{m("On", "true")}{m("Threshold", thr)}{m("Range", rng)}{m("Makeup", makeup)}'
            f'{m("Attack", attack)}{m("Ratio", ratio)}{m("Release", release)}{m("DryWet", dry_wet)}{m("PeakClipIn", clip)}'
            f'<SideChain>{m("OnOff", sc)}</SideChain><SideChainEq>{m("On", sceq)}</SideChainEq></GlueCompressor>')


def sat_xml(typ=0, drive=6, out=-3, dry_wet=0.5, color="true", base=0, depth=0, post_clip=0):
    return (f'<Saturator Id="2">{m("On", "true")}{m("PreDrive", drive)}{m("Type", typ)}{m("ColorOn", color)}'
            f'{m("BaseDrive", base)}{m("ColorFrequency", 1000)}{m("ColorDepth", depth)}{m("PostClip", post_clip)}'
            f'{m("PostDrive", out)}{m("DryWet", dry_wet)}</Saturator>')


def el(xml):
    return ET.fromstring(xml)


class EqEight(unittest.TestCase):
    def test_cuts_go_on_the_high_and_low_pass_bands_with_their_slope(self):
        ps, summary, notes = AD.eq8(el(eq8([band(0, 1, 90), band(7, 7, 15000)])))
        self.assertEqual(len(ps), 1)
        v = ps[0].values
        self.assertEqual((v["High Pass"], v["High Pass Frequency"], v["High Pass Slope"]), (1, 90.0, 12))
        self.assertEqual((v["Low Pass"], v["Low Pass Frequency"], v["Low Pass Slope"]), (1, 15000.0, 48))
        self.assertEqual(ps[0].uses_new, ["High Pass", "High Pass Frequency", "High Pass Slope", "Low Pass",
                                          "Low Pass Frequency", "Low Pass Slope"])
        self.assertIn("low cut 90 Hz 12 dB/oct", summary)
        self.assertFalse(notes, notes)
        ps, _, _ = AD.eq8(el(eq8([band(0, 0, 40)])))
        self.assertEqual(ps[0].values["High Pass Slope"], 48)                  # Live's mode 0 is the 48 dB/oct cut

    def test_shelves_bells_scale_and_gain(self):
        ps, _, notes = AD.eq8(el(eq8([band(0, 2, 100, 4), band(1, 3, 400, -3, q=2.0), band(2, 5, 8000, 2)],
                                     scale=0.5, gain=-1.5)))
        v = ps[0].values
        self.assertEqual((v["Filter L"], v["Frequency L"], v["Gain L"]), (1, 100.0, 2.0))      # Scale halves the gains
        self.assertEqual((v["Filter 1"], v["Frequency 1"], v["Gain 1"]), (1, 400.0, -1.5))
        self.assertAlmostEqual(v["Bandwidth 1"], AD.q_to_octaves(2.0), places=3)
        self.assertEqual((v["Filter H"], v["Gain H"], v["Master Gain"]), (1, 1.0, -1.5))
        self.assertEqual([v[f"Filter {n}"] for n in (2, 3, 4)], [0, 0, 0])
        self.assertNotIn("High Pass", v)                                         # no cut: no new control asked for
        self.assertFalse(notes, notes)

    def test_what_ace_eq_cannot_do_is_listed(self):
        ps, _, notes = AD.eq8(el(eq8([band(0, 1, 30, q=2.5), band(1, 4, 1000), band(2, 1, 60), band(3, 3, 500, 3),
                                      band(4, 3, 900, 1, on=False)], adaptive="true")))
        text = "\n".join(notes)
        self.assertIn("notch at 1000 Hz, is not carried", text)
        self.assertIn("a second low cut at 60 Hz", text)
        self.assertIn("Q 2.50 is not carried", text)
        self.assertIn("Adaptive Q is not carried", text)
        self.assertIn("1 switched-off band(s) left out", text)
        self.assertEqual(ps[0].values["High Pass Frequency"], 30.0)

    def test_more_than_four_bells_take_a_second_eq(self):
        ps, _, notes = AD.eq8(el(eq8([band(i, 3, 200 * (i + 1), 2) for i in range(6)])))
        self.assertEqual([p.name for p in ps], ["ACE EQ", "ACE EQ"])
        self.assertEqual([ps[1].values[f"Filter {n}"] for n in (1, 2, 3, 4)], [1, 1, 0, 0])
        self.assertEqual(ps[1].values["Frequency 2"], 1200.0)
        self.assertTrue(any("second ACE EQ" in x for x in notes))

    def test_out_of_range_values_are_set_to_the_nearest_and_listed(self):
        ps, _, notes = AD.eq8(el(eq8([band(0, 3, 22000, 15, q=18)], scale=2)))
        v = ps[0].values
        self.assertEqual((v["Frequency 1"], v["Gain 1"], v["Bandwidth 1"]), (20000.0, 20.0, 0.1))
        self.assertEqual(len([x for x in notes if "outside the plug-in's range" in x]), 3, notes)

    def test_lr_and_ms_modes_are_not_carried(self):
        for mode in (1, 2):
            ps, _, why = AD.eq8(el(eq8([band(0, 1, 90)], mode=mode)))
            self.assertIsNone(ps)
            self.assertIn("mode", why[0])


class Glue(unittest.TestCase):
    def test_range_auto_release_and_dry_wet(self):
        ps, summary, notes = AD.glue(el(glue_xml(ratio=1, attack=5, release=6, rng=3, dry_wet=0.6)))
        v = ps[0].values
        self.assertEqual((v["Ratio"], v["Attack"], v["Auto Release"], v["Range"], v["Mix"]), (4.0, 10.0, 1, 3.0, 60.0))
        self.assertEqual((v["Threshold"], v["Makeup"], v["Sidechain"]), (-20.0, 2.0, 0))
        self.assertAlmostEqual(v["Knee"], 4 / 6, places=3)
        self.assertIn("release Auto", summary)
        self.assertFalse(notes, notes)

    def test_a_plain_glue_asks_for_no_new_control(self):
        ps, _, _ = AD.glue(el(glue_xml(release=2, rng=70, dry_wet=1)))
        self.assertEqual(ps[0].values["Release"], 400.0)
        self.assertEqual(ps[0].uses_new, [])                                    # loads on an older plug-in as it is

    def test_what_it_cannot_take_is_listed_and_a_keyed_glue_is_not_carried(self):
        ps, _, notes = AD.glue(el(glue_xml(attack=0, clip="true", sceq="true")))
        text = "\n".join(notes)
        self.assertIn("Soft clip is not carried", text)
        self.assertIn("sidechain EQ is not carried", text)
        self.assertIn("Attack 0.01 ms is outside", text)
        self.assertEqual(ps[0].values["Attack"], 0.1)
        ps, _, why = AD.glue(el(glue_xml(sc="true")))
        self.assertIsNone(ps)
        self.assertIn("external sidechain", why[0])


class Saturator(unittest.TestCase):
    def test_curves_by_live_version(self):
        for typ, live, curve in ((0, 12, 1), (1, 12, 0), (6, 12, 2), (0, 11, 1), (1, 11, 0)):
            ps, _, _ = AD.saturator(el(sat_xml(typ=typ)), live)
            self.assertEqual(ps[0].values["Curve"], curve, (typ, live))
        for typ, live in ((2, 12), (3, 12), (5, 12), (7, 12), (5, 11), (6, 11)):
            ps, _, why = AD.saturator(el(sat_xml(typ=typ)), live)
            self.assertIsNone(ps, (typ, live))
            self.assertIn("is not one Hypnomix Saturator has", why[0])

    def test_drive_output_mix_and_what_is_left_out(self):
        ps, summary, notes = AD.saturator(el(sat_xml(drive=-20, out=-3, dry_wet=0.5, base=2, post_clip=1)), 12)
        v = ps[0].values
        self.assertEqual((v["Drive"], v["Output"], v["Mix"]), (-12.0, -3.0, 50.0))
        text = "\n".join(notes)
        self.assertIn("Drive -20.0 dB is outside", text)
        self.assertIn("Color filter", text)
        self.assertIn("Soft Clip is not carried", text)
        self.assertIn("not the same sound", text)
        self.assertIn("Analog Clip", summary)


class Written(unittest.TestCase):
    def test_the_processor_xml(self):
        ps, _, _ = AD.glue(el(glue_xml()))
        rt = ET.Element("Route")
        n = iter(range(1000, 2000))
        p = AD.write(rt, ps[0], lambda: str(next(n)))
        self.assertEqual((p.get("type"), p.get("unique-id"), p.get("count"), p.get("active")),
                         ("lv2", "urn:ardour:a-comp#stereo", "1", "1"))
        ports = {x.get("symbol"): x.get("value") for x in p.find("lv2")}
        self.assertEqual((ports["range"], ports["autorel"], ports["mix"], ports["rat"]), ("3", "1", "60", "4"))
        ctl = {c.get("name"): (c.get("parameter"), c.get("value")) for c in p.findall("Controllable")}
        self.assertEqual(ctl["Range"], ("16", "3"))
        self.assertEqual(ctl["Mix"], ("18", "60"))
        eq, _, _ = AD.eq8(el(eq8([band(0, 2, 100, 1)])))
        q = AD.write(rt, eq[0], lambda: str(next(n)))
        self.assertEqual(q.get("count"), "2")                                  # ACE EQ is mono: one per channel
        self.assertNotIn("hpon", {x.get("symbol") for x in q.find("lv2")})


GLUE_ON_LEAD = glue_xml(release=6, rng=3, dry_wet=0.6)


class Converted(unittest.TestCase):
    """A Live 12 set with the three devices, converted and read back with the session reader."""

    def test_the_session_has_the_plugins_and_the_report_says_what_came_across(self):
        from hypnomix import project
        from hypnomix.project import als2ardour as A
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            devs = (eq8([band(0, 1, 90), band(1, 4, 1000)]) + '<Corpus Id="5">' + m("On", "true") + '</Corpus>'
                    + GLUE_ON_LEAD + sat_xml(typ=1, drive=4))
            extra = A_TRACK.format(devs=devs, path=d / "vox.wav")
            als = make_set(d, extra=extra)
            out = d / "Demo (HypnoMix)"
            A.convert(als, out, log=lambda *x: None)
            sess = next(out.glob("*.ardour"))
            p = project.load(sess)
            t = p.track("Extra")
            self.assertEqual([x.name for x in t.devices], ["ACE EQ", "ACE Compressor (stereo)", "Hypnomix Saturator"])
            eqd, comp, sat = t.devices
            self.assertEqual((eqd.uid, eqd.params["High Pass"], eqd.params["High Pass Frequency"]), ("urn:ardour:a-eq", 1, 90))
            self.assertEqual((comp.params["Range"], comp.params["Auto Release"], comp.params["Mix"]), (3, 1, 60))
            self.assertEqual((sat.params["Curve"], sat.params["Drive"], sat.params["Mix"]), (0, 4, 50))
            from hypnomix.workflow import sidechain_project as SCP
            c = SCP.ace_settings(comp)
            self.assertEqual((c["range_db"], c["release_model"], c["dry_wet"]), (3.0, "ace-auto", 0.6))
            # the plug-ins sit after the trim and before the fader, as Live's devices sit before its mixer
            rt = next(r for r in ET.parse(sess).getroot().iter("Route") if r.get("name") == "Extra")
            kinds = [pr.get("type") for pr in rt.findall("Processor")]
            self.assertLess(kinds.index("trim"), kinds.index("lv2"))
            self.assertLess(len(kinds) - kinds[::-1].index("lv2"), kinds.index("amp") + 1)
            rep = (out / "IMPORT-REPORT.md").read_text(encoding="utf-8")
            self.assertIn("## Devices carried", rep)
            self.assertIn("EQ Eight -> ACE EQ (low cut 90 Hz 12 dB/oct)", rep)
            self.assertIn("notch at 1000 Hz, is not carried", rep)
            self.assertIn("Glue Compressor -> ACE Compressor (stereo)", rep)
            self.assertIn("Saturator -> Hypnomix Saturator (Soft Sine", rep)
            self.assertIn("Corpus", rep)                                         # still listed, not carried
            self.assertIn("EQ Eight -> ACE EQ, Corpus, Glue Compressor", rep)


def comp_xml(thr=0.1, ratio=4.0, attack=2.0, release=50.0, auto_rel="false", knee=6.0, gain=0.0,
             gain_comp="false", dry_wet=1.0, model=0, exp_ratio=1.5, lookahead=0, sc="false", sceq="false", on="true"):
    return (f'<Compressor2 Id="30">{m("On", on)}{m("Threshold", thr)}{m("Ratio", ratio)}'
            f'{m("ExpansionRatio", exp_ratio)}{m("Attack", attack)}{m("Release", release)}'
            f'{m("AutoReleaseControlOnOff", auto_rel)}{m("Knee", knee)}{m("Gain", gain)}'
            f'{m("GainCompensation", gain_comp)}{m("DryWet", dry_wet)}{m("Model", model)}'
            f'{m("LookAhead", lookahead)}{m("SideChainEq_On", sceq)}'
            f'<SideChain>{m("OnOff", sc)}<RoutedInput><UpperDisplayString Value="Kick"/></RoutedInput></SideChain>'
            f'</Compressor2>')


def delay_xml(sync_l="true", sync_r="true", link="true", s16_l=2, s16_r=2, time_l=0.25, time_r=0.25,
              fb=0.4, dw=0.35, filt_on="false", fc=1000.0, bw=4.0, pp="false", on="true"):
    return (f'<Delay Id="31">{m("On", on)}{m("DelayLine_Link", link)}{m("DelayLine_PingPong", pp)}'
            f'{m("DelayLine_SyncL", sync_l)}{m("DelayLine_SyncR", sync_r)}'
            f'{m("DelayLine_SyncedSixteenthL", s16_l)}{m("DelayLine_SyncedSixteenthR", s16_r)}'
            f'{m("DelayLine_TimeL", time_l)}{m("DelayLine_TimeR", time_r)}{m("DelayLine_OffsetL", 0)}'
            f'{m("Feedback", fb)}{m("Freeze", "false")}{m("Filter_On", filt_on)}'
            f'{m("Filter_Frequency", fc)}{m("Filter_Bandwidth", bw)}'
            f'{m("Modulation_AmountTime", 0)}{m("Modulation_AmountFilter", 0)}{m("DryWet", dw)}</Delay>')


def echo_xml(sync_l="true", mode_l=0, div_l=-3, s16_l=3, time_l=0.125, link="true", fb=0.5, fb_inv="false",
             out_gain=1.0, dw=0.5, filt_on="true", hpf=20.0, lpf=4000.0, ch_mode=0, rev=0.0, on="true"):
    return (f'<Echo Id="32">{m("On", on)}{m("Delay_SyncL", sync_l)}{m("Delay_SyncR", sync_l)}'
            f'{m("Delay_SyncModeL", mode_l)}{m("Delay_SyncModeR", mode_l)}'
            f'{m("Delay_SyncedDivisionL", div_l)}{m("Delay_SyncedDivisionR", div_l)}'
            f'{m("Delay_SyncedSixteenthL", s16_l)}{m("Delay_TimeL", time_l)}{m("Delay_TimeR", time_l)}'
            f'{m("Delay_TimeLink", link)}{m("Feedback", fb)}{m("FeedbackInvert", fb_inv)}'
            f'{m("ChannelMode", ch_mode)}{m("InputGain", 0)}{m("OutputGain", out_gain)}'
            f'{m("Filter_On", filt_on)}{m("Filter_HighPassFrequency", hpf)}{m("Filter_LowPassFrequency", lpf)}'
            f'{m("Reverb_Level", rev)}{m("Noise_On", "false")}{m("Wobble_On", "false")}'
            f'{m("Ducking_On", "false")}{m("Gate_On", "false")}'
            f'{m("Modulation_AmountDelay", 0)}{m("Modulation_AmountFilter", 0)}{m("DryWet", dw)}</Echo>')


def reverb_xml(predelay=20.0, decay_ms=2500.0, room=100.0, band_lo="true", band_hi="true", fc=1000.0, bw=4.0,
               hi_on="true", hi_f=4500.0, hi_g=0.6, mix=0.4, width=100.0, freeze="false", on="true"):
    return (f'<Reverb Id="33">{m("On", on)}{m("PreDelay", predelay)}{m("DecayTime", decay_ms)}'
            f'{m("RoomSize", room)}{m("BandLowOn", band_lo)}{m("BandHighOn", band_hi)}'
            f'{m("BandFreq", fc)}{m("BandWidth", bw)}{m("ShelfHighOn", hi_on)}{m("ShelfHiFreq", hi_f)}'
            f'{m("ShelfHiGain", hi_g)}{m("ShelfLowOn", "false")}{m("AllPassGain", 0.7)}{m("MixReflect", 0.8)}'
            f'{m("StereoSeparation", width)}{m("FreezeOn", freeze)}{m("MixDirect", mix)}</Reverb>')


def channel_eq_xml(hp="true", low=2.0, mid=0.5, mid_hz=1200.0, high=1.4125, gain=1.0, on="true"):
    return (f'<ChannelEq Id="34">{m("On", on)}{m("HighpassOn", hp)}{m("LowShelfGain", low)}'
            f'{m("MidGain", mid)}{m("MidFrequency", mid_hz)}{m("HighShelfGain", high)}{m("Gain", gain)}</ChannelEq>')


def gate_xml(thr=0.01, att=1.5, rel=120.0, hold=20.0, floor=-40.0, ret=4.0, flip=0, sc="false", on="true"):
    return (f'<Gate Id="35">{m("On", on)}{m("Threshold", thr)}{m("Attack", att)}{m("Release", rel)}'
            f'{m("Hold", hold)}{m("Gain", floor)}{m("Return", ret)}{m("FlipMode", flip)}'
            f'<SideChain>{m("OnOff", sc)}</SideChain></Gate>')


def multiband_xml(xlo=100.0, xhi=2500.0, amt=1.0, tscale=1.0, out=1.5, peak="false",
                  abv_r=-0.75, bel_r=0.75, sc="false", on="true"):
    bands = "".join(
        f'{m(f"AboveThreshold{b}", -14.0)}{m(f"AboveRatio{b}", abv_r)}'
        f'{m(f"BelowThreshold{b}", -40.0)}{m(f"BelowRatio{b}", bel_r)}'
        f'{m(f"Attack{b}", 15.0)}{m(f"Release{b}", 150.0)}{m(f"Gain{b}", 2.0)}'
        f'{m(f"InputGain{b}", 0.0)}{m(f"Active{b}", "true")}<Solo{b} Value="false"/>'
        for b in ("Low", "Mid", "High")
    )
    return (f'<MultibandDynamics Id="36">{m("On", on)}{m("SplitLowMid", xlo)}{m("SplitMidHigh", xhi)}'
            f'<SplitLowMidOn Value="true"/><SplitMidHighOn Value="true"/>'
            f'{m("GlobalAmount", amt)}{m("GlobalTime", tscale)}{m("OutputGain", out)}'
            f'{m("EnvelopeIsPeak", peak)}{bands}<SideChain>{m("OnOff", sc)}</SideChain></MultibandDynamics>')


def autofilter2_xml(ftype=0, slope=1, freq=1200.0, res=0.5, drive=0.25, mix=0.8, on="true"):
    return (f'<AutoFilter2 Id="37">{m("On", on)}{m("Filter_Type", ftype)}{m("Filter_Slope", slope)}'
            f'{m("Filter_Frequency", freq)}{m("Filter_Resonance", res)}{m("Filter_Drive", drive)}'
            f'{m("Lfo_Amount", 0.25)}{m("Lfo_Frequency", 2.0)}{m("Lfo_Waveform", 1)}{m("Lfo_PhaseOffset", 90)}'
            f'{m("Lfo_TimeMode", 0)}{m("Envelope_Amount", 0.5)}{m("Envelope_Attack", 0.01)}'
            f'{m("Envelope_Release", 0.2)}{m("DryWet", mix)}</AutoFilter2>')


def chorus2_xml(mode=1, rate=1.2, amt=0.6, fb=0.25, inv="false", width=1.2, warmth=0.3, dw=0.5, on="true"):
    return (f'<Chorus2 Id="38">{m("On", on)}{m("Mode", mode)}{m("Rate", rate)}{m("Amount", amt)}'
            f'{m("Feedback", fb)}{m("InvertFeedback", inv)}{m("Width", width)}{m("Warmth", warmth)}'
            f'{m("HighpassEnabled", "false")}{m("OutputGain", 1.0)}{m("DryWet", dw)}</Chorus2>')


class LiveCompressor(unittest.TestCase):
    def test_peak_mode_maps_all_controls(self):
        ps, summary, notes = AD.compressor(el(comp_xml(thr=0.1, ratio=4.0, attack=5.0, release=80.0,
                                                       auto_rel="true", knee=6.0, gain=3.0, dry_wet=0.5, model=0)))
        self.assertEqual(ps[0].name, "ACE Compressor (stereo)")
        v = ps[0].values
        self.assertAlmostEqual(v["Threshold"], -20.0, places=2)
        self.assertEqual((v["Ratio"], v["Attack"], v["Auto Release"], v["Makeup"], v["Mix"]), (4.0, 5.0, 1, 3.0, 50.0))
        self.assertAlmostEqual(v["Knee"], 1.0, places=3)
        self.assertIn("release Auto", summary)
        self.assertFalse(notes, notes)

    def test_rms_mode_adds_crest_offset_and_notes_extras(self):
        ps, _, notes = AD.compressor(el(comp_xml(thr=0.0388835, ratio=4.2, attack=0.91, release=30.0,
                                                 model=1, gain_comp="true", lookahead=1, sceq="true")))
        self.assertAlmostEqual(ps[0].values["Threshold"], -28.2047 + AD.RMS_TO_PEAK_DB, places=2)
        text = "\n".join(notes)
        self.assertIn("RMS detection is approximated", text)
        self.assertIn("Gain Compensation", text)
        self.assertIn("Lookahead (1 ms)", text)
        self.assertIn("sidechain EQ", text)

    def test_expand_mode_maps_to_expander_and_external_sc_is_not_carried(self):
        ps, summary, _ = AD.compressor(el(comp_xml(model=2, exp_ratio=2.5, thr=0.1)))
        self.assertEqual(ps[0].name, "ACE Expander (stereo)")
        self.assertEqual(ps[0].values["Ratio"], 2.5)
        self.assertIn("expand", summary)
        ps_sc, _, why = AD.compressor(el(comp_xml(sc="true")))
        self.assertIsNone(ps_sc)
        self.assertIn("Kick", why[0])

    def test_negative_makeup_carried_via_utility_in_compress_and_expand(self):
        ps, summary, notes = AD.compressor(el(comp_xml(model=0, gain=-6.5)))
        self.assertEqual([p.name for p in ps], ["ACE Compressor (stereo)", "Hypnomix Utility"])
        self.assertEqual(ps[0].values["Makeup"], 0.0)
        self.assertAlmostEqual(ps[1].values["Gain"], -6.5, places=2)
        self.assertIn("makeup -6.5 dB", summary)
        self.assertFalse(notes, notes)
        ps_e, summary_e, notes_e = AD.compressor(el(comp_xml(model=2, gain=-4.0, on="false")))
        self.assertEqual([p.name for p in ps_e], ["ACE Expander (stereo)", "Hypnomix Utility"])
        self.assertEqual(ps_e[0].values["Makeup"], 0.0)
        self.assertAlmostEqual(ps_e[1].values["Gain"], -4.0, places=2)
        self.assertFalse(ps_e[0].active)
        self.assertFalse(ps_e[1].active)
        self.assertIn("makeup -4.0 dB", summary_e)
        self.assertFalse(notes_e, notes_e)


class DelayAndEcho(unittest.TestCase):
    def test_delay_synced_and_free_modes(self):
        ps, summary, notes = AD.delay(el(delay_xml(sync_l="true", s16_l=2, fb=0.45, dw=0.3, filt_on="true", fc=1000, bw=4, pp="true")))
        self.assertEqual(ps[0].name, "HypnoMix Delay")
        v = ps[0].values
        # Division L index 4 = 1/8D in _HX_DELAY_DIV_BY_LABEL
        self.assertEqual((v["Tempo Sync"], v["Division L"], v["Ping-Pong"], v["Feedback"], v["Dry/Wet"]), (1, 4, 1, 45.0, 30.0))
        self.assertAlmostEqual(v["Feedback LPF"], 4000.0, places=1)
        self.assertIn("synced 1/8D", summary)
        ps_free, _, _ = AD.delay(el(delay_xml(sync_l="false", time_l=0.32)))
        self.assertEqual((ps_free[0].values["Tempo Sync"], ps_free[0].values["Time L"]), (0, 320.0))
        ps_short, _, _ = AD.delay(el(delay_xml(sync_l="false", time_l=0.005)))
        self.assertEqual(ps_short[0].values["Time L"], 5.0)
        ps_long, _, notes_long = AD.delay(el(delay_xml(sync_l="false", time_l=12.0)))
        self.assertEqual(ps_long[0].values["Time L"], 4000.0)
        self.assertTrue(any("12000.0 ms" in x for x in notes_long))

    def test_echo_sync_modes_invert_lpf_and_output_gain(self):
        # Dotted 1/8 (mode 2, div -3 -> Division L 4), -1 dB output gain (0.89125 -> Hypnomix Utility)
        ps, summary, notes = AD.echo(el(echo_xml(mode_l=2, div_l=-3, fb=0.7, fb_inv="true", out_gain=0.89125,
                                                 lpf=2700.0, hpf=80.0, dw=0.5, ch_mode=1, rev=0.2)))
        self.assertEqual(ps[0].name, "HypnoMix Delay")
        v = ps[0].values
        self.assertEqual((v["Tempo Sync"], v["Division L"], v["Ping-Pong"]), (1, 4, 1))
        self.assertEqual((v["Feedback"], v["Dry/Wet"], v["Feedback LPF"], v["Feedback HPF"]), (70.0, 50.0, 2700.0, 80.0))
        self.assertIn("1/8D", summary)
        # Triplet 1/8T (mode 1, div -3) -> Division L 2
        ps_t, _, _ = AD.echo(el(echo_xml(mode_l=1, div_l=-3)))
        self.assertEqual(ps_t[0].values["Division L"], 2)


class CommonLiveDevices(unittest.TestCase):
    def test_reverb(self):
        ps, summary, notes = AD.reverb(el(reverb_xml(predelay=25.0, decay_ms=3000.0, room=100.0, fc=1000.0, bw=4.0, mix=0.4)))
        self.assertEqual(ps[0].name, "HypnoMix Reverb")
        v = ps[0].values
        self.assertEqual((v["Pre-delay"], v["Decay Time"], v["Size"], v["Dry/Wet"]), (25.0, 3.0, 1.0, 40.0))
        self.assertAlmostEqual(v["Low Cut"], 250.0, places=1)
        self.assertAlmostEqual(v["High Cut"], 4000.0, places=1)
        self.assertIn("decay 3.00 s", summary)
        self.assertTrue(any("check by ear" in x for x in notes))

    def test_channel_eq(self):
        ps, summary, _ = AD.channel_eq(el(channel_eq_xml(hp="true", low=2.0, mid=0.5, mid_hz=1200.0, high=1.4125)))
        v = ps[0].values
        self.assertEqual((v["High Pass"], v["High Pass Frequency"], v["High Pass Slope"]), (1, 80.0, 12))
        self.assertAlmostEqual(v["Gain L"], 6.02, places=1)
        self.assertAlmostEqual(v["Gain 1"], -6.02, places=1)
        self.assertEqual(v["Frequency 1"], 1200.0)
        self.assertAlmostEqual(v["Gain H"], 3.0, places=1)
        self.assertIn("high pass 80 Hz", summary)

    def test_gate_and_flip_mode(self):
        ps, _, notes = AD.gate(el(gate_xml(thr=0.01, att=2.0, rel=150.0, hold=25.0, floor=-30.0)))
        self.assertEqual(ps[0].name, "ACE Expander (stereo)")
        self.assertAlmostEqual(ps[0].values["Threshold"], -40.0, places=1)
        self.assertEqual(ps[0].values["Ratio"], 20.0)
        self.assertIn("Floor -30.0 dB", "\n".join(notes))
        ps_flip, _, why = AD.gate(el(gate_xml(flip=1)))
        self.assertIsNone(ps_flip)
        self.assertIn("Flip mode", why[0])

    def test_multiband_dynamics(self):
        ps, summary, _ = AD.multiband(el(multiband_xml(xlo=88.0, xhi=2500.0, abv_r=-0.75, bel_r=0.75)))
        self.assertEqual(ps[0].name, "HypnoMix Multiband")
        v = ps[0].values
        self.assertEqual((v["Low/Mid Crossover"], v["Mid/High Crossover"], v["RMS Detection"]), (88.0, 2500.0, 1))
        self.assertAlmostEqual(v["Low Above Ratio"], 4.0, places=2)
        self.assertAlmostEqual(v["Low Below Ratio"], 0.25, places=2)
        self.assertIn("88/2500 Hz", summary)

    def test_auto_filter2_and_legacy(self):
        ps, summary, _ = AD.auto_filter2(el(autofilter2_xml(ftype=1, slope=1, freq=600.0, res=0.5, drive=0.25, mix=0.75)))
        self.assertEqual(ps[0].name, "HypnoMix Filter")
        self.assertEqual((ps[0].values["Mode"], ps[0].values["Slope"], ps[0].values["Frequency"], ps[0].values["Mix"]),
                         (1, 1, 600.0, 75.0))
        self.assertEqual(ps[0].values["Drive"], 6.0)
        self.assertIn("High Pass 24 dB/oct", summary)
        ps_comb, _, why = AD.auto_filter2(el(autofilter2_xml(ftype=6)))
        self.assertIsNone(ps_comb)
        self.assertIn("Comb", why[0])
        leg = f'<AutoFilter Id="39">{m("On", "true")}{m("FilterType", 0)}{m("Slope", "true")}{m("Cutoff", 84)}{m("Resonance", 0.2)}{m("Drive", 4)}{m("LfoAmount", 0)}{m("Attack", 10)}{m("Release", 100)}</AutoFilter>'
        ps_l, _, _ = AD.auto_filter(el(leg))
        self.assertEqual(ps_l[0].name, "HypnoMix Filter")
        self.assertAlmostEqual(ps_l[0].values["Frequency"], 1046.5, places=0)

    def test_chorus2_and_legacy(self):
        ps, summary, _ = AD.chorus2(el(chorus2_xml(mode=1, rate=1.5, amt=0.6, fb=0.2, inv="true", width=1.5, warmth=0.4, dw=0.5)))
        self.assertEqual(ps[0].name, "HypnoMix Chorus")
        v = ps[0].values
        self.assertEqual((v["Mode"], v["Rate"], v["Amount"], v["Feedback"], v["Width"], v["Warmth"], v["Dry/Wet"]),
                         (1, 1.5, 60.0, -20.0, 150.0, 40.0, 50.0))
        self.assertIn("Ensemble", summary)
        leg = f'<Chorus Id="40">{m("On", "true")}{m("DelayTime1", 5.0)}{m("ModFreq", 1.0)}{m("ModAmount", 4.0)}{m("Feedback", 0.1)}{m("FeedbackSign", 1)}{m("DryWet", 0.4)}</Chorus>'
        ps_l, _, _ = AD.chorus(el(leg))
        self.assertEqual((ps_l[0].values["Delay"], ps_l[0].values["Dry/Wet"]), (5.0, 40.0))


class EffectRack(unittest.TestCase):
    def test_dub_echo_dry_wet_rack_resolves_macro_chain_selector(self):
        rack_xml = (
            '<AudioEffectGroupDevice Id="50"><UserName Value="Dub Echo"/>'
            f'{m("On", "true")}{m("MacroControls.6", 39)}<MacroDefaults.6 Value="62"/>'
            '<ChainSelector><KeyMidi><Channel Value="16"/><NoteOrController Value="6"/></KeyMidi>'
            '<Manual Value="0"/><MidiControllerRange><Min Value="0"/><Max Value="127"/></MidiControllerRange></ChainSelector>'
            '<Branches>'
            '<AudioEffectBranch><BranchSelectorRange><Min Value="0"/><Max Value="127"/>'
            '<CrossfadeMin Value="127"/><CrossfadeMax Value="127"/></BranchSelectorRange>'
            f'<MixerDevice>{m("Speaker", "true")}{m("Volume", 1.0)}</MixerDevice>'
            f'<DeviceChain><AudioToAudioDeviceChain><Devices>{chorus2_xml()}'
            f'{echo_xml(mode_l=0, div_l=-3, fb=0.5, out_gain=1.4938, dw=0.7, lpf=3085.0)}'
            '</Devices></AudioToAudioDeviceChain></DeviceChain></AudioEffectBranch>'
            '<AudioEffectBranch><BranchSelectorRange><Min Value="0"/><Max Value="127"/>'
            '<CrossfadeMin Value="0"/><CrossfadeMax Value="0"/></BranchSelectorRange>'
            f'<MixerDevice>{m("Speaker", "true")}{m("Volume", 1.0)}</MixerDevice>'
            '<DeviceChain><AudioToAudioDeviceChain><Devices/></AudioToAudioDeviceChain></DeviceChain></AudioEffectBranch>'
            '</Branches></AudioEffectGroupDevice>'
        )
        ps, summary, notes = AD.effect_rack(el(rack_xml), 12)
        self.assertEqual([p.name for p in ps], ["HypnoMix Chorus", "HypnoMix Delay", "Hypnomix Utility"])
        self.assertAlmostEqual(ps[1].values["Dry/Wet"], 34.9, places=0)
        self.assertIn("dry/wet rack via Echo", summary)
        self.assertIn("Chorus-Ensemble -> HypnoMix Chorus", summary)
        self.assertTrue(any("parallel dry/wet rack" in x for x in notes))

    def test_dub_echo_carries_full_wet_chain_and_notes_uncarried(self):
        rack_xml = (
            '<AudioEffectGroupDevice Id="55"><UserName Value="Dub Echo"/>'
            f'{m("On", "true")}<ChainSelector><Manual Value="64"/></ChainSelector><Branches>'
            '<AudioEffectBranch><BranchSelectorRange><Min Value="0"/><Max Value="127"/>'
            '<CrossfadeMin Value="0"/><CrossfadeMax Value="127"/></BranchSelectorRange>'
            f'<MixerDevice>{m("Speaker", "true")}{m("Volume", 1.0)}</MixerDevice>'
            f'<DeviceChain><AudioToAudioDeviceChain><Devices>'
            f'{chorus2_xml()}{sat_xml(typ=1, drive=6)}{echo_xml()}<AutoPan Id="9"><On><Manual Value="true"/></On></AutoPan>'
            f'<Limiter Id="10">{m("On", "true")}{m("Gain", 0)}{m("Ceiling", -1)}{m("Release", 100)}{m("AutoRelease", "false")}'
            f'{m("LinkAmount", 1)}{m("Lookahead", 0)}{m("Routing", 0)}{m("Mode", 2)}{m("Maximize", "false")}</Limiter>'
            '</Devices></AudioToAudioDeviceChain></DeviceChain></AudioEffectBranch>'
            '<AudioEffectBranch><BranchSelectorRange><Min Value="0"/><Max Value="127"/>'
            '<CrossfadeMin Value="0"/><CrossfadeMax Value="127"/></BranchSelectorRange>'
            f'<MixerDevice>{m("Speaker", "true")}{m("Volume", 1.0)}</MixerDevice>'
            '<DeviceChain><AudioToAudioDeviceChain><Devices/></AudioToAudioDeviceChain></DeviceChain></AudioEffectBranch>'
            '</Branches></AudioEffectGroupDevice>'
        )
        ps, summary, notes = AD.effect_rack(el(rack_xml), 12)
        # Wet-only Limiter (no Mix port) is skipped when flattening parallel racks serially
        self.assertEqual([p.name for p in ps], ["HypnoMix Chorus", "Hypnomix Saturator", "HypnoMix Delay", "Hypnomix Utility"])
        self.assertTrue(any("AutoPan" in x for x in notes))
        self.assertTrue(any("Limiter" in x for x in notes))
        self.assertIn("wet chain:", summary)

    def test_single_chain_rack_unpacks_and_multi_parallel_is_refused(self):
        serial = (
            f'<AudioEffectGroupDevice Id="51">{m("On", "true")}<ChainSelector><Manual Value="0"/></ChainSelector>'
            '<Branches><AudioEffectBranch>'
            f'<MixerDevice>{m("Speaker", "true")}{m("Volume", 1.0)}</MixerDevice>'
            f'<DeviceChain><AudioToAudioDeviceChain><Devices>{comp_xml(model=0)}{delay_xml()}</Devices>'
            '</AudioToAudioDeviceChain></DeviceChain></AudioEffectBranch></Branches></AudioEffectGroupDevice>'
        )
        ps, _, _ = AD.effect_rack(el(serial), 12)
        self.assertEqual([p.name for p in ps], ["ACE Compressor (stereo)", "HypnoMix Delay"])
        parallel = (
            f'<AudioEffectGroupDevice Id="52">{m("On", "true")}<ChainSelector><Manual Value="0"/></ChainSelector><Branches>'
            f'<AudioEffectBranch><MixerDevice>{m("Speaker", "true")}{m("Volume", 1.0)}</MixerDevice>'
            f'<DeviceChain><AudioToAudioDeviceChain><Devices>{delay_xml()}</Devices></AudioToAudioDeviceChain></DeviceChain></AudioEffectBranch>'
            f'<AudioEffectBranch><MixerDevice>{m("Speaker", "true")}{m("Volume", 1.0)}</MixerDevice>'
            f'<DeviceChain><AudioToAudioDeviceChain><Devices>{reverb_xml()}</Devices></AudioToAudioDeviceChain></DeviceChain></AudioEffectBranch>'
            '</Branches></AudioEffectGroupDevice>'
        )
        ps_p, _, why = AD.effect_rack(el(parallel), 12)
        self.assertIsNone(ps_p)
        self.assertIn("parallel Audio Effect Rack", why[0])

    def test_dub_echo_macro_override_pinned_to_live_12_and_enum_rounding(self):
        # Pinned to Live 12 verification: macro-mapped params play the macro value even when <Manual> holds another value
        def mapped(tag, manual, cc, lo, hi):
            return (f'<{tag}><KeyMidi><Channel Value="16"/><NoteOrController Value="{cc}"/></KeyMidi>'
                    f'<Manual Value="{manual}"/><MidiControllerRange><Min Value="{lo}"/><Max Value="{hi}"/></MidiControllerRange></{tag}>')

        def make_rack(macro0):
            echo_mapped = (
                f'<Echo Id="60">{m("On", "true")}{m("Delay_SyncL", "true")}{m("Delay_SyncR", "true")}'
                f'{m("Delay_SyncModeL", 0)}{m("Delay_SyncModeR", 0)}{m("Delay_TimeLink", "true")}'
                f'{mapped("Delay_SyncedDivisionL", -3, 0, 0, -6)}{m("Delay_SyncedDivisionR", -3)}'
                f'{m("Delay_SyncedSixteenthL", 3)}{m("Delay_TimeL", 0.125)}{m("Delay_TimeR", 0.125)}'
                f'{mapped("Feedback", 0.5, 1, 0, 1.5)}{m("FeedbackInvert", "false")}'
                f'{m("ChannelMode", 0)}{m("InputGain", 0)}{m("OutputGain", 1.4938)}'
                f'{m("Filter_On", "true")}{m("Filter_HighPassFrequency", 156.7)}{m("Filter_LowPassFrequency", 3085.0)}'
                f'{mapped("Reverb_Level", 0, 5, 0, 1)}{m("Noise_On", "false")}{m("Wobble_On", "false")}'
                f'{m("Ducking_On", "false")}{m("Gate_On", "false")}'
                f'{m("Modulation_AmountDelay", 0)}{m("Modulation_AmountFilter", 0)}{m("DryWet", 0.7)}</Echo>'
            )
            return (
                '<AudioEffectGroupDevice Id="61"><UserName Value="Dub Echo"/>'
                f'{m("On", "true")}{m("MacroControls.0", macro0)}{m("MacroControls.1", 35)}'
                f'{m("MacroControls.5", 48)}{m("MacroControls.6", 39)}{m("MacroControls.7", 116.709969)}'
                f'{mapped("ChainSelector", 0, 6, 0, 127)}'
                '<Branches>'
                '<AudioEffectBranch><BranchSelectorRange><Min Value="0"/><Max Value="127"/>'
                '<CrossfadeMin Value="127"/><CrossfadeMax Value="127"/></BranchSelectorRange>'
                f'<MixerDevice>{m("Speaker", "true")}{mapped("Volume", 1.0, 7, 0.0003162277571, 1.41253757)}</MixerDevice>'
                f'<DeviceChain><AudioToAudioDeviceChain><Devices>{echo_mapped}</Devices></AudioToAudioDeviceChain></DeviceChain></AudioEffectBranch>'
                '<AudioEffectBranch><BranchSelectorRange><Min Value="0"/><Max Value="127"/>'
                '<CrossfadeMin Value="0"/><CrossfadeMax Value="0"/></BranchSelectorRange>'
                f'<MixerDevice>{m("Speaker", "true")}{mapped("Volume", 1.0, 7, 0.0003162277571, 1.41253757)}</MixerDevice>'
                '<DeviceChain><AudioToAudioDeviceChain><Devices/></AudioToAudioDeviceChain></DeviceChain></AudioEffectBranch>'
                '</Branches></AudioEffectGroupDevice>'
            )

        ps0, _, notes0 = AD.effect_rack(el(make_rack(0)), 12)
        self.assertEqual(ps0[0].values["Division L"], 10)                    # Macro 0 = 0 -> div 0 (1/1 -> index 10), not Manual -3 (1/8)
        self.assertAlmostEqual(ps0[0].values["Feedback"], 41.34, places=1)  # Macro 1 = 35/127 * 1.5
        # Enum transition points verified in Live 12 sweep: 10->0 (1/1=10), 11->-1 (1/2=8), 63->-3 (1/8=3)
        self.assertEqual(AD.effect_rack(el(make_rack(10)), 12)[0][0].values["Division L"], 10)
        self.assertEqual(AD.effect_rack(el(make_rack(11)), 12)[0][0].values["Division L"], 8)
        self.assertEqual(AD.effect_rack(el(make_rack(63)), 12)[0][0].values["Division L"], 3)

    def test_single_chain_rack_resolves_macros_in_knob_space_and_carries_chain_gain(self):
        def mapped(tag, manual, cc, lo, hi):
            return (f'<{tag}><KeyMidi><Channel Value="16"/><NoteOrController Value="{cc}"/></KeyMidi>'
                    f'<Manual Value="{manual}"/><MidiControllerRange><Min Value="{lo}"/><Max Value="{hi}"/></MidiControllerRange></{tag}>')

        af = (f'<AutoFilter2 Id="70">{m("On", "true")}{m("Filter_Type", 0)}{m("Filter_Slope", 0)}'
              f'{mapped("Filter_Frequency", 1000.0, 0, 20.0, 20000.0)}{m("Filter_Resonance", 0.0)}{m("Filter_Drive", 0.0)}'
              f'{m("Lfo_Amount", 0.0)}{m("Lfo_Frequency", 1.0)}{m("Lfo_Waveform", 0)}{m("Lfo_PhaseOffset", 0)}'
              f'{m("Lfo_TimeMode", 0)}{m("Envelope_Amount", 0.0)}{m("Envelope_Attack", 0.01)}'
              f'{m("Envelope_Release", 0.1)}{m("DryWet", 1.0)}</AutoFilter2>')
        comp = (f'<Compressor2 Id="71">{m("On", "true")}{m("Threshold", 0.1)}'
                f'{mapped("Ratio", 2.0, 1, 2.0, 3.4e38)}{m("ExpansionRatio", 1.5)}'
                f'{m("Attack", 2.0)}{m("Release", 50.0)}{m("AutoReleaseControlOnOff", "false")}'
                f'{m("Knee", 6.0)}{m("Gain", 0.0)}{m("GainCompensation", "false")}{m("DryWet", 1.0)}'
                f'{m("Model", 0)}{m("LookAhead", 0)}{m("SideChainEq_On", "false")}'
                f'<SideChain>{m("OnOff", "false")}</SideChain></Compressor2>')
        rack = (f'<AudioEffectGroupDevice Id="72">{m("On", "true")}'
                f'{m("MacroControls.0", 63.5)}{m("MacroControls.1", 63.5)}<ChainSelector><Manual Value="0"/></ChainSelector>'
                '<Branches><AudioEffectBranch>'
                f'<MixerDevice>{m("Speaker", "true")}{m("Volume", 0.5)}</MixerDevice>'
                f'<DeviceChain><AudioToAudioDeviceChain><Devices>{af}{comp}</Devices></AudioToAudioDeviceChain></DeviceChain>'
                '</AudioEffectBranch></Branches></AudioEffectGroupDevice>')
        ps, summary, notes = AD.effect_rack(el(rack), 12)
        self.assertEqual([p.name for p in ps], ["HypnoMix Filter", "ACE Compressor (stereo)", "Hypnomix Utility"])
        # Log-scaled frequency midpoint of [20, 20000] = sqrt(20*20000) = 632.46 Hz (not linear 10010 Hz)
        self.assertAlmostEqual(ps[0].values["Frequency"], 632.46, places=0)
        # Hyperbolic Ratio midpoint of [2, inf] = 4.0:1 (not 1.7e38)
        self.assertAlmostEqual(ps[1].values["Ratio"], 4.0, places=2)
        # Chain gain 0.5 (-6.02 dB) carried via trailing Hypnomix Utility
        self.assertAlmostEqual(ps[2].values["Gain"], -6.0206, places=2)
        self.assertIn("chain gain -6.0 dB", summary)
        self.assertFalse(any("not carried" in x for x in notes), notes)

    def test_dry_wet_reverb_rack_carries_sum_gain_via_utility(self):
        rack = (f'<AudioEffectGroupDevice Id="73">{m("On", "true")}<ChainSelector><Manual Value="64"/></ChainSelector>'
                '<Branches>'
                '<AudioEffectBranch><BranchSelectorRange><Min Value="0"/><Max Value="127"/>'
                '<CrossfadeMin Value="0"/><CrossfadeMax Value="127"/></BranchSelectorRange>'
                f'<MixerDevice>{m("Speaker", "true")}{m("Volume", 1.0)}</MixerDevice>'
                f'<DeviceChain><AudioToAudioDeviceChain><Devices>{reverb_xml(mix=1.0)}</Devices></AudioToAudioDeviceChain></DeviceChain></AudioEffectBranch>'
                '<AudioEffectBranch><BranchSelectorRange><Min Value="0"/><Max Value="127"/>'
                '<CrossfadeMin Value="0"/><CrossfadeMax Value="127"/></BranchSelectorRange>'
                f'<MixerDevice>{m("Speaker", "true")}{m("Volume", 1.0)}</MixerDevice>'
                '<DeviceChain><AudioToAudioDeviceChain><Devices/></AudioToAudioDeviceChain></DeviceChain></AudioEffectBranch>'
                '</Branches></AudioEffectGroupDevice>')
        ps, summary, _ = AD.effect_rack(el(rack), 12)
        self.assertEqual([p.name for p in ps], ["HypnoMix Reverb", "Hypnomix Utility"])
        self.assertAlmostEqual(ps[0].values["Dry/Wet"], 50.0, places=1)
        self.assertAlmostEqual(ps[1].values["Gain"], 6.0206, places=2)
        self.assertIn("out +6.0 dB", summary)


class ConvertedNewDevices(unittest.TestCase):
    def test_roundtrip_all_new_devices_through_als2ardour_and_reader(self):
        from hypnomix import project
        from hypnomix.project import als2ardour as A
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            devs = (comp_xml(model=0) + delay_xml() + echo_xml() + reverb_xml()
                    + channel_eq_xml() + gate_xml() + multiband_xml() + autofilter2_xml() + chorus2_xml())
            als = make_set(d, extra=A_TRACK.format(devs=devs, path=d / "vox.wav"))
            out = d / "DemoNew (HypnoMix)"
            A.convert(als, out, log=lambda *x: None)
            p = project.load(next(out.glob("*.ardour")))
            t = p.track("Extra")
            self.assertEqual(
                [x.name for x in t.devices],
                ["ACE Compressor (stereo)", "HypnoMix Delay", "HypnoMix Delay", "HypnoMix Reverb",
                 "ACE EQ", "ACE Expander (stereo)", "HypnoMix Multiband", "HypnoMix Filter", "HypnoMix Chorus"],
            )
            self.assertEqual(
                [x.uid for x in t.devices],
                ["urn:ardour:a-comp#stereo", "urn:hypnomix:delay", "urn:hypnomix:delay", "urn:hypnomix:reverb",
                 "urn:ardour:a-eq", "urn:ardour:a-exp#stereo", "urn:hypnomix:multiband", "urn:hypnomix:filter", "urn:hypnomix:chorus"],
            )
            rep = (out / "IMPORT-REPORT.md").read_text(encoding="utf-8")
            self.assertIn("Compressor -> ACE Compressor (stereo)", rep)
            self.assertIn("Delay -> HypnoMix Delay", rep)
            self.assertIn("Echo -> HypnoMix Delay", rep)
            self.assertIn("Reverb -> HypnoMix Reverb", rep)
            self.assertIn("Channel EQ -> ACE EQ", rep)
            self.assertIn("Gate -> ACE Expander (stereo)", rep)
            self.assertIn("Multiband Dynamics -> HypnoMix Multiband", rep)
            self.assertIn("Auto Filter -> HypnoMix Filter", rep)
            self.assertIn("Chorus-Ensemble -> HypnoMix Chorus", rep)


class ExpandedStockCarriers(unittest.TestCase):
    def test_convolution_reverb_pro_and_hybrid_reverb(self):
        mx = (
            '<MxDeviceAudioEffect Id="80"><On><Manual Value="true"/></On>'
            '<PatchSlot><Value><PatchRef><RelativePath Value="Convolution Reverb Pro.amxd"/></PatchRef></Value></PatchSlot>'
            '<ParameterList><ParameterList>'
            '<MxDFloatParameter><Name Value="Dry/Wet"/><Timeable><Manual Value="85"/></Timeable></MxDFloatParameter>'
            '<MxDFloatParameter><Name Value="Predelay"/><Timeable><Manual Value="18"/></Timeable></MxDFloatParameter>'
            '<MxDFloatParameter><Name Value="EQ Hi Gain"/><Timeable><Manual Value="-4.5"/></Timeable></MxDFloatParameter>'
            '<MxDFloatParameter><Name Value="EQ Hi Freq"/><Timeable><Manual Value="6000"/></Timeable></MxDFloatParameter>'
            '<MxDFloatParameter><Name Value="Gain"/><Timeable><Manual Value="-3.0"/></Timeable></MxDFloatParameter>'
            '<MxDEnumParameter><Name Value="EQ On"/><Timeable><Manual Value="1"/></Timeable></MxDEnumParameter>'
            '</ParameterList></ParameterList></MxDeviceAudioEffect>'
        )
        ps, summary, _ = AD.convolution_reverb(el(mx))
        self.assertEqual([p.name for p in ps], ["HypnoMix Reverb", "ACE EQ", "Hypnomix Utility"])
        self.assertEqual((ps[0].values["Dry/Wet"], ps[0].values["Pre-delay"]), (85.0, 18.0))
        self.assertEqual((ps[1].values["Filter H"], ps[1].values["Gain H"]), (1, -4.5))
        self.assertAlmostEqual(ps[2].values["Gain"], -3.0, places=2)
        self.assertIn("dry/wet 85%", summary)

        hyb = (f'<Hybrid Id="81">{m("On", "true")}{m("PreDelay_Time", 0.025)}{m("Algorithm_Decay", 3.5)}'
               f'{m("Convolution_IrDecayTime", 1.5)}{m("ConvoAlgoBlend", 0.5)}{m("Algorithm_Size", 0.6)}'
               f'{m("Algorithm_Damping", 0.4)}{m("Algorithm_Diffusion", 0.8)}{m("Algorithm_Freeze", "false")}'
               f'{m("StereoWidth", 1.0)}{m("DryWet", 0.4)}{m("Eq_On", "false")}</Hybrid>')
        ps_h, _, _ = AD.hybrid_reverb(el(hyb))
        self.assertEqual(ps_h[0].name, "HypnoMix Reverb")
        self.assertAlmostEqual(ps_h[0].values["Pre-delay"], 25.0, places=1)
        self.assertAlmostEqual(ps_h[0].values["Decay Time"], 2.5, places=1)
        self.assertEqual(ps_h[0].values["Dry/Wet"], 40.0)

    def test_eq3_saturator_variants_drum_buss_delays_and_phaser(self):
        eq3 = (f'<FilterEQ3 Id="82">{m("On", "true")}{m("FreqLo", 250)}{m("FreqHi", 2500)}'
               f'{m("GainLo", 1.4125)}{m("GainMid", 1.0)}{m("GainHi", 0.5)}'
               f'{m("LowOn", "true")}{m("MidOn", "false")}{m("HighOn", "true")}</FilterEQ3>')
        ps_eq, _, notes_eq = AD.filter_eq3(el(eq3))
        self.assertEqual(ps_eq[0].name, "ACE EQ")
        self.assertEqual(ps_eq[0].values["Gain 1"], -20.0)
        self.assertAlmostEqual(ps_eq[0].values["Gain L"], 3.0, places=1)
        self.assertTrue(any("band kill" in x for x in notes_eq))

        for xml_s, fn, exp_curve in (
            (f'<Tube Id="83">{m("On", "true")}{m("Type", 1)}{m("PreDrive", 6)}{m("PostDrive", -2)}{m("DryWet", 0.8)}</Tube>', AD.tube, 1),
            (f'<Overdrive Id="84">{m("On", "true")}{m("Drive", 50)}{m("DryWet", 35)}</Overdrive>', AD.overdrive, 1),
            (f'<Pedal Id="85">{m("On", "true")}{m("Type", 2)}{m("Gain", 0.5)}{m("Output", -3)}{m("DryWet", 0.6)}</Pedal>', AD.pedal, 2),
            (f'<Vinyl Id="86">{m("On", "true")}{m("Drive", 0.5)}{m("SoftHard", 1)}</Vinyl>', AD.vinyl, 2),
            (f'<Redux2 Id="87">{m("On", "true")}{m("BitDepth", 8)}{m("QuantizerShape", 0.5)}{m("DryWet", 0.7)}</Redux2>', AD.redux, 2),
        ):
            ps_s, _, _ = fn(el(xml_s))
            self.assertEqual(ps_s[0].name, "Hypnomix Saturator")
            self.assertEqual(ps_s[0].values["Curve"], exp_curve)

        db = (f'<DrumBuss Id="88">{m("On", "true")}{m("EnableCompression", "true")}{m("DriveAmount", 0.5)}'
              f'{m("DriveType", 2)}{m("InputTrim", 1.0)}{m("OutputGain", 1.0)}{m("DryWet", 0.75)}</DrumBuss>')
        ps_db, _, _ = AD.drum_buss(el(db))
        self.assertEqual([p.name for p in ps_db], ["Hypnomix Saturator", "ACE Compressor (stereo)"])
        self.assertTrue(all(p.active for p in ps_db))

        fd = (f'<FilterDelay Id="89">{m("On", "true")}{m("On1", "false")}{m("On2", "true")}{m("On3", "false")}'
              f'{m("DelayTimeSwitch2", "false")}{m("DelayTime2", 45.0)}{m("Feedback2", 0.35)}{m("Volume2", 1.0)}'
              f'{m("DryVolume", 1.0)}{m("FilterOn2", "true")}{m("MidFreq2", 1200)}{m("BandWidth2", 2.0)}</FilterDelay>')
        ps_fd, _, _ = AD.filter_delay(el(fd))
        self.assertEqual((ps_fd[0].name, ps_fd[0].values["Time"], ps_fd[0].values["Feedback"]), ("ACE Delay", 45.0, 35.0))

        gd = f'<GrainDelay Id="90">{m("On", "true")}{m("SyncMode", "false")}{m("MsDelay", 80)}{m("Feedback", 0.4)}{m("NewDryWet", 0.5)}</GrainDelay>'
        ps_gd, _, _ = AD.grain_delay(el(gd))
        self.assertEqual((ps_gd[0].name, ps_gd[0].values["Time"], ps_gd[0].values["Dry/Wet"]), ("ACE Delay", 80.0, 50.0))

        ph = f'<PhaserNew Id="91">{m("On", "true")}{m("Mode", 1)}{m("FlangerDelayTime", 0.006)}{m("Modulation_Frequency", 0.4)}{m("Modulation_Amount", 0.5)}{m("Feedback", 0.3)}{m("DryWet", 0.5)}</PhaserNew>'
        ps_ph, _, _ = AD.phaser_new(el(ph))
        self.assertEqual((ps_ph[0].name, ps_ph[0].values["Delay"], ps_ph[0].values["Feedback"]), ("HypnoMix Chorus", 6.0, 30.0))

    def test_mx_vocal_doubler_not_misidentified_as_reverb_and_mx_pct_no_over_scale(self):
        # Regression test: TVC33 Vocal Doubler (MxDeviceAudioEffect) has Predelay, Dry/Wet=24.0, Width=100
        # and must NOT be converted into a 100%-wet HypnoMix Reverb.
        mx = el(
            '<MxDeviceAudioEffect Id="92">'
            '<On><Manual Value="true"/></On>'
            '<UserName Value="TVC33 Vocal Doubler"/>'
            '<ParameterList>'
            '<MxPatchRef><Name Value="Dry/Wet"/><Timeable><Manual Value="24.0157"/><MidiControllerRange><Min Value="0"/><Max Value="1"/></MidiControllerRange></Timeable></MxPatchRef>'
            '<MxPatchRef><Name Value="Predelay"/><Timeable><Manual Value="0"/></Timeable></MxPatchRef>'
            '<MxPatchRef><Name Value="Width"/><Timeable><Manual Value="100"/></Timeable></MxPatchRef>'
            '</ParameterList>'
            '</MxDeviceAudioEffect>'
        )
        self.assertFalse(AD._is_mx_reverb(mx, "Vocals"))
        self.assertAlmostEqual(AD._mx_pct({"Dry/Wet": 24.0157}, {"Dry/Wet": (0.0, 1.0)}, "Dry/Wet", 50.0), 24.0157, places=3)

    def test_keyed_compressor_gets_no_automatic_makeup(self):
        # als2ardour clones a sidechain-keyed compressor with the key off and calls compressor(keyed=True).
        ps, _, notes = AD.compressor(el(comp_xml(thr=0.1, ratio=4.0, gain=0.0, gain_comp="true")), keyed=True)
        self.assertAlmostEqual(ps[0].values["Makeup"], 0.0, places=2)
        self.assertTrue(any("automatic Makeup is not carried on a sidechain-keyed compressor" in n for n in notes))
        self.assertFalse(any("approximated as" in n for n in notes))

    def test_capped_automatic_makeup_says_it_was_limited(self):
        ps, _, notes = AD.compressor(el(comp_xml(thr=0.001, ratio=4.0, gain_comp="true")))
        self.assertAlmostEqual(ps[0].values["Makeup"], 18.0, places=2)
        self.assertTrue(any("approximated as +18.0 dB (limited; Live's would be +38.2 dB)" in n for n in notes), notes)

    @staticmethod
    def _mx_named(user, path, params=""):
        return el('<MxDeviceAudioEffect Id="93"><On><Manual Value="true"/></On>'
                  f'<UserName Value="{user}"/>'
                  f'<PatchSlot><Value><PatchRef><Path Value="{path}"/></PatchRef></Value></PatchSlot>'
                  f'<ParameterList>{params}</ParameterList></MxDeviceAudioEffect>')

    _REVERBISH = "".join(f'<P{i}><Name Value="{n}"/><Manual Value="{v}"/></P{i}>'
                         for i, (n, v) in enumerate((("Predelay", 5), ("Damping", 2), ("Dry/Wet", 50))))

    def test_mx_reverb_name_check_ignores_folder_names(self):
        for path in ("/Volumes/Seagate Backup/Big Hall Reverb.amxd", "/Users/x/Compositions/Big Hall Reverb.amxd"):
            self.assertTrue(AD._is_mx_reverb(self._mx_named("", path), "Vox"), path)
        # a compressor-named device is still rejected, even in a reverb-ish folder
        self.assertFalse(AD._is_mx_reverb(self._mx_named("", "/Reverbs/Vocal Comp 2.amxd"), "Vox"))
        for nm in ("Gated Delay", "PitchLoop89", "pitch_drop", "MultiComp", "Compression", "Limiting Amp",
                   "PitchShifter", "Room Tone Gate", "Spring Compressor", "Plate Saturator", "Hall Limiter"):
            self.assertFalse(AD._is_mx_reverb(self._mx_named(nm, f"/x/{nm}.amxd", self._REVERBISH), "Vox Reverb"), nm)
        for nm in ("Big Verb", "VerbSuite", "Spring Reverb Comp", "Big Hall Reverb", "Compact Hall Reverb", "Complex Room Verb"):
            self.assertTrue(AD._is_mx_reverb(self._mx_named(nm, f"/x/{nm}.amxd", self._REVERBISH), "Vox"), nm)
        for nm in ("Compact Hall", "Complex Room"):                              # "comp" only as a word or compress...
            self.assertTrue(AD._is_mx_reverb(self._mx_named(nm, f"/x/{nm}.amxd", self._REVERBISH), "Vox"), nm)
        for nm in ("Reverb Comp", "Reverb Gate", "Reverb Duck", "SSLComp", "OTTComp"):     # a compressor named for a reverb
            self.assertFalse(AD._is_mx_reverb(self._mx_named(nm, f"/x/{nm}.amxd"), "Vox"), nm)
        self.assertFalse(AD._is_mx_reverb(self._mx_named("", "/Reverbs/Thing.amxd"), "Vox"))   # a folder name is not enough
        for nm in ("(Big Hall) Reverb Comp", "Gate Reverb Comp"):                # the last non-reverb word names it
            self.assertFalse(AD._is_mx_reverb(self._mx_named(nm, f"/x/{nm}.amxd"), "Vox"), nm)
        renamed = self._mx_named("Reverb Bus", "/x/Compressor.amxd")              # a compressor renamed by the person
        self.assertFalse(AD._is_mx_reverb(renamed, "Vox"))
        self.assertTrue(AD._is_mx_reverb(self._mx_named("Reverb Bus", "/x/Compressor.amxd", self._REVERBISH), "Vox"))
        for nm in ("Gated Reverb", "Ducking Reverb", "Chorus Reverb", "Pitch Shimmer Reverb", "Saturated Plate Reverb"):
            self.assertTrue(AD._is_mx_reverb(self._mx_named(nm, f"/x/{nm}.amxd"), "Vox"), nm)   # the reverb word names it
        # a pitch-word name that is also plainly a plate reverb stays a reverb
        self.assertTrue(AD._is_mx_reverb(self._mx_named("Plate Reverb (pitch dark)", "/x/Plate.amxd"), "Vox"))

    def test_convolution_reverb_in_a_gate_folder_is_still_a_reverb(self):
        self.assertTrue(AD._is_mx_reverb(self._mx_named("", "/Backup/Gate/Convolution Reverb Pro.amxd"), "Vox"))

    def test_compressor2_auto_makeup_gain_compensation(self):
        # Threshold 0.1 (-20 dB), Ratio 4.0, Gain -4.0 dB, GainCompensation=true
        # auto_db = 20.0 * (1 - 0.25) * 0.85 = +12.75 dB -> net Makeup = +8.75 dB
        ps, _, notes = AD.compressor(el(comp_xml(thr=0.1, ratio=4.0, gain=-4.0, gain_comp="true")))
        self.assertEqual(len(ps), 1)
        self.assertEqual(ps[0].name, "ACE Compressor (stereo)")
        self.assertAlmostEqual(ps[0].values["Makeup"], 8.75, places=2)
        self.assertTrue(any("automatic Makeup (Gain Compensation) approximated as +12.8 dB" in n for n in notes))


A_TRACK = ('<AudioTrack Id="15"><Name><EffectiveName Value="Extra"/></Name><Color Value="2"/>'
           '<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes>'
           '<DeviceChain><AudioOutputRouting><Target Value="AudioOut/Main"/></AudioOutputRouting>'
           '<Mixer><Volume><Manual Value="1"/><AutomationTarget Id="400"/></Volume><Pan><Manual Value="0"/>'
           '<AutomationTarget Id="401"/></Pan><Speaker><Manual Value="true"/><AutomationTarget Id="402"/></Speaker>'
           '<SoloSink Value="false"/><Sends/></Mixer><MainSequencer><Sample><ArrangerAutomation><Events>'
           '<AudioClip Id="20" Time="0"><Name Value="c20"/><CurrentStart Value="0"/><CurrentEnd Value="4"/>'
           '<Loop><LoopStart Value="0"/><LoopEnd Value="2"/><StartRelative Value="0"/><LoopOn Value="false"/></Loop>'
           '<Envelopes><Envelopes/></Envelopes><IsWarped Value="false"/><WarpMarkers/><SampleVolume Value="1"/>'
           '<Disabled Value="false"/><Fades><FadeInLength Value="0"/><FadeOutLength Value="0"/>'
           '<IsDefaultFadeIn Value="false"/><IsDefaultFadeOut Value="false"/></Fades><SampleRef><FileRef>'
           '<Path Value="{path}"/><RelativePath Value="vox.wav"/></FileRef></SampleRef></AudioClip>'
           '</Events></ArrangerAutomation></Sample></MainSequencer><DeviceChain><Devices>{devs}</Devices>'
           '</DeviceChain></DeviceChain></AudioTrack>')


if __name__ == "__main__":
    unittest.main()
