"""Sound & structure parity tests for Ableton Live importer (drum pads/FX, return buses, delays, reverbs, groups)."""
import gzip
import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw_sounds as DS
from hypnomix.project import als2ardour as A
from hypnomix.project import als_devices as AD
from hypnomix.project import ardour, drum_kit


def _man(tag, val):
    return f"<{tag}><Manual Value=\"{val}\"/></{tag}>"


def _write_als(path, body, bpm=120.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Ableton MajorVersion="5" MinorVersion="12.0_12000" Creator="Ableton Live 12.0">'
        "<LiveSet>"
        "<MainTrack><Name><EffectiveName Value=\"Main\"/></Name>"
        f"<DeviceChain><Mixer><Tempo><Manual Value=\"{bpm}\"/></Tempo>"
        '<TimeSignature><Manual Value="201"/></TimeSignature></Mixer>'
        "<DeviceChain><Devices/></DeviceChain></DeviceChain></MainTrack>"
        f"<Tracks>{body}</Tracks>"
        "<Locators><Locators/></Locators>"
        "</LiveSet></Ableton>"
    )
    path.write_bytes(gzip.compress(xml.encode("utf-8")))
    return path


def _mixer_xml(vol=1.0, pan=0.0, speaker="true", sends=()):
    send_xml = "".join(
        f'<TrackSendHolder Id="{i}"><Send><Manual Value="{v}"/></Send></TrackSendHolder>'
        for i, v in enumerate(sends)
    )
    return (
        "<Mixer>"
        f"{_man('Volume', vol)}{_man('Pan', pan)}{_man('Speaker', speaker)}"
        f"<SoloSink Value=\"false\"/><Sends>{send_xml}</Sends>"
        "</Mixer>"
    )


class ReturnBusReverbAndDelayParity(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_bypassed_reverb_stays_off_and_active_mx_reverb_echo_is_100pct_wet_on_return(self):
        ret_a = (
            '<ReturnTrack Id="60"><Name><EffectiveName Value="A-Reverb"/></Name><Color Value="1"/>'
            "<DeviceChain>"
            f"{_mixer_xml(vol=1.0, sends=(0.0003162277, 0.0003162277))}"
            "<DeviceChain><Devices>"
            # Bypassed Reverb with huge 9.055s decay must NOT become active
            f'<Reverb Id="61">{_man("On", "false")}{_man("DecayTime", 9055.0)}{_man("PreDelay", 15.0)}'
            f'{_man("DryWet", 1.0)}</Reverb>'
            # Active Max reverb-echo device
            '<MxDeviceAudioEffect Id="62"><On><Manual Value="true"/></On>'
            '<UserName Value="Reverb Echo"/>'
            '<PatchSlot><Value><PatchRef><RelativePath Value="Reverb Echo.amxd"/></PatchRef></Value></PatchSlot>'
            '<ParameterList><ParameterList>'
            '<MxDFloatParameter><Name Value="Predelay"/><Timeable><Manual Value="22"/></Timeable></MxDFloatParameter>'
            '<MxDFloatParameter><Name Value="Decay"/><Timeable><Manual Value="1.8"/></Timeable></MxDFloatParameter>'
            '<MxDFloatParameter><Name Value="Dry/Wet"/><Timeable><Manual Value="40"/></Timeable></MxDFloatParameter>'
            '<MxDFloatParameter><Name Value="Width"/><Timeable><Manual Value="90"/></Timeable></MxDFloatParameter>'
            '<MxDFloatParameter><Name Value="Shape"/><Timeable><Manual Value="0.6"/></Timeable></MxDFloatParameter>'
            '<MxDFloatParameter><Name Value="EQ Hi"/><Timeable><Manual Value="5000"/></Timeable></MxDFloatParameter>'
            '<MxDFloatParameter><Name Value="EQ Lo"/><Timeable><Manual Value="180"/></Timeable></MxDFloatParameter>'
            "</ParameterList></ParameterList></MxDeviceAudioEffect>"
            f'<Eq8 Id="63">{_man("On", "true")}<Mode Value="0"/>{_man("GlobalGain", 0)}{_man("Scale", 1)}'
            '<Bands.0><ParameterA>'
            f'{_man("IsOn", "true")}{_man("Mode", 1)}{_man("Freq", 150)}{_man("Gain", 0)}{_man("Q", 0.71)}'
            "</ParameterA></Bands.0></Eq8>"
            "</Devices></DeviceChain></DeviceChain></ReturnTrack>"
        )
        als = _write_als(self.tmp / "proj_ret" / "ret.als", ret_a, bpm=110.0)
        out = self.tmp / "out_ret"
        f, _, _ = A.convert(als, out, log=lambda *_: None)

        root = ET.parse(f).getroot()
        rt = next(r for r in root.iter("Route") if r.get("name") == "A-Reverb")
        reverbs = [p for p in rt.findall("Processor") if p.get("unique-id") == "urn:hypnomix:reverb"]
        self.assertEqual(len(reverbs), 2)

        # First reverb (bypassed in Live) must be inactive with enable=0
        off_rev = reverbs[0]
        self.assertEqual(off_rev.get("active"), "0")
        off_ports = {pt.get("symbol"): pt.get("value") for pt in off_rev.find("lv2").findall("Port")}
        self.assertEqual(off_ports["enable"], "0")

        # Second reverb (active MxDeviceAudioEffect "Reverb Echo") must be active and 100% wet on Return
        on_rev = reverbs[1]
        self.assertEqual(on_rev.get("active"), "1")
        on_ports = {pt.get("symbol"): pt.get("value") for pt in on_rev.find("lv2").findall("Port")}
        self.assertEqual(on_ports["enable"], "1")
        self.assertEqual(float(on_ports["mix"]), 100.0)
        self.assertAlmostEqual(float(on_ports["predelay"]), 22.0, places=1)
        self.assertAlmostEqual(float(on_ports["decay"]), 1.8, places=2)
        self.assertAlmostEqual(float(on_ports["low_cut"]), 180.0, places=1)
        self.assertAlmostEqual(float(on_ports["high_damp_freq"]), 5000.0, places=1)
        self.assertAlmostEqual(float(on_ports["width"]), 90.0, places=1)

        proj = ardour.read(f)
        ret_tr = proj.track("A-Reverb")
        dev_states = [(d.name, d.on) for d in ret_tr.devices]
        self.assertEqual(dev_states, [("HypnoMix Reverb", False), ("HypnoMix Reverb", True), ("ACE EQ", True)])

    def test_dual_delay_series_wandering_filter_and_send_levels(self):
        # 110 BPM: 5/16 note = 1.25 * (60000 / 110) = 681.818 ms
        ret_a = (
            '<ReturnTrack Id="60"><Name><EffectiveName Value="A-Verb"/></Name><Color Value="1"/>'
            f'<DeviceChain>{_mixer_xml()}<DeviceChain><Devices>'
            f'<Reverb Id="61">{_man("On", "true")}{_man("DecayTime", 1500.0)}{_man("DryWet", 0.3)}</Reverb>'
            "</Devices></DeviceChain></DeviceChain></ReturnTrack>"
        )
        ret_b = (
            '<ReturnTrack Id="70"><Name><EffectiveName Value="B-Delay"/></Name><Color Value="2"/>'
            f'<DeviceChain>{_mixer_xml()}<DeviceChain><Devices>'
            # First active delay in series on Return B: forced 100% wet so dry signal never leaks
            f'<Delay Id="71">{_man("On", "true")}{_man("DelayLine_SyncL", "true")}'
            f'{_man("DelayLine_SyncedSixteenthL", 2)}{_man("Feedback", 0.35)}{_man("DryWet", 0.5)}</Delay>'
            # Second delay in series: 5/16 synced + Wandering Filter (Filter_On + LFO modulation)
            f'<Delay Id="72">{_man("On", "true")}{_man("DelayLine_SyncL", "true")}'
            f'{_man("DelayLine_SyncedSixteenthL", 4)}{_man("Feedback", 0.45)}{_man("DryWet", 0.7)}'
            f'{_man("Filter_On", "true")}{_man("Filter_Frequency", 820.0)}{_man("Filter_Bandwidth", 1.62)}'
            f'{_man("Modulation_AmountFilter", 0.82)}{_man("Modulation_Frequency", 0.27)}</Delay>'
            "</Devices></DeviceChain></DeviceChain></ReturnTrack>"
        )
        aud = (
            '<AudioTrack Id="10"><Name><EffectiveName Value="Lead"/></Name><Color Value="3"/>'
            '<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes>'
            '<DeviceChain><AudioOutputRouting><Target Value="AudioOut/Main"/></AudioOutputRouting>'
            f'{_mixer_xml(sends=(0.3548, 0.0003162277))}'
            '<MainSequencer><Sample><ArrangerAutomation><Events/></ArrangerAutomation></Sample></MainSequencer>'
            "<DeviceChain><Devices/></DeviceChain></DeviceChain></AudioTrack>"
        )
        als = _write_als(self.tmp / "proj_dly" / "dly.als", aud + ret_a + ret_b, bpm=110.0)
        out = self.tmp / "out_dly"
        f, _, _ = A.convert(als, out, log=lambda *_: None)

        root = ET.parse(f).getroot()
        # Return A Reverb forced 100% wet despite DryWet=0.3 in XML
        rt_a = next(r for r in root.iter("Route") if r.get("name") == "A-Verb")
        rev_a = next(p for p in rt_a.findall("Processor") if p.get("unique-id") == "urn:hypnomix:reverb")
        rev_ports = {pt.get("symbol"): pt.get("value") for pt in rev_a.find("lv2").findall("Port")}
        self.assertEqual(float(rev_ports["mix"]), 100.0)

        # Return B: Delay 1 (100% wet, stereo HypnoMix Delay), Delay 2 (70% wet, exact 5/16 ms at 110 BPM), HypnoMix Filter (Band Pass LFO)
        rt_b = next(r for r in root.iter("Route") if r.get("name") == "B-Delay")
        lv2s = [p for p in rt_b.findall("Processor") if p.get("type") == "lv2"]
        self.assertEqual([p.get("unique-id") for p in lv2s], ["urn:hypnomix:delay", "urn:hypnomix:delay", "urn:hypnomix:filter"])

        d1_ports = {pt.get("symbol"): pt.get("value") for pt in lv2s[0].find("lv2").findall("Port")}
        self.assertEqual(float(d1_ports["mix"]), 100.0)
        self.assertEqual((d1_ports["sync"], d1_ports["div_l"], d1_ports["div_r"]), ("1", "4", "4"))

        d2_ports = {pt.get("symbol"): pt.get("value") for pt in lv2s[1].find("lv2").findall("Port")}
        self.assertEqual(float(d2_ports["mix"]), 70.0)
        self.assertEqual(d2_ports["sync"], "0")
        self.assertAlmostEqual(float(d2_ports["time_l"]), 681.82, places=1)

        flt_ports = {pt.get("symbol"): pt.get("value") for pt in lv2s[2].find("lv2").findall("Port")}
        self.assertEqual(flt_ports["mode"], "2")  # Band Pass
        self.assertAlmostEqual(float(flt_ports["freq"]), 820.0, places=1)
        self.assertAlmostEqual(float(flt_ports["lfo_rate"]), 0.27, places=2)
        self.assertGreater(float(flt_ports["lfo_amount"]), 1.5)

        # Send levels: active send A = 0.3548; inactive send B (-70 dB) omitted
        lead_rt = next(r for r in root.iter("Route") if r.get("name") == "Lead")
        sends = [p for p in lead_rt.findall("Processor") if p.get("type") == "intsend"]
        self.assertEqual(len(sends), 1)
        self.assertEqual(sends[0].get("name"), "A-Verb")
        gc = next(c for c in sends[0].findall("Controllable") if c.get("name") == "gaincontrol")
        self.assertAlmostEqual(float(gc.get("value")), 0.3548, places=4)


class DrumPadResolutionSynthesisAndFxParity(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_resolve_pad_path_prefers_project_local_collected_over_encrypted_pack(self):
        als_dir = self.tmp / "Project"
        local_samp = als_dir / "Samples" / "Imported" / "SoulKick.aif"
        local_samp.parent.mkdir(parents=True)
        sf.write(local_samp, np.full((1024, 2), 0.3, dtype=np.float32), 44100, format="AIFF")

        pack_dir = self.tmp / "Factory Packs" / "PackA" / "Samples"
        pack_dir.mkdir(parents=True)
        enc_pack = pack_dir / "SoulKick.aif"
        enc_pack.write_bytes(b"FORM\x00\x00\x00\x40AIFCCOMM\x00\x00\x00\x16" + b"\x00" * 18 + b"able")

        resolved = drum_kit._resolve_pad_path(str(enc_pack), "Samples/One Shots/SoulKick.aif", als_dir=als_dir)
        self.assertEqual(resolved, local_samp)
        self.assertFalse(drum_kit._is_encrypted_aifc(resolved))

    def test_encrypted_pad_synthesis_chords_stabs_slice_length_and_per_pad_fx(self):
        # Create encrypted AIFC stub files and one real WAV file
        enc_dir = self.tmp / "Pack"
        enc_dir.mkdir()
        enc_names = [
            "Jazz Guitar Chord CMaj9.aif",
            "E-Piano FMin7.aif",
            "Flute Stab.aif",
            "Kick Tight.aif",
            "Stick Wood.aif",
            "Snap Finger.aif",
        ]
        enc_paths = {}
        for nm in enc_names:
            p = enc_dir / nm
            p.write_bytes(b"FORM\x00\x00\x00\x40AIFCCOMM\x00\x00\x00\x16" + b"\x00" * 18 + b"able")
            enc_paths[nm] = p

        real_snare = self.tmp / "snare.wav"
        t = np.arange(4410) / 44100.0
        bright = (0.35 * np.sin(2 * np.pi * 200 * t) + 0.25 * np.sin(2 * np.pi * 6000 * t)).astype(np.float32)
        sf.write(real_snare, np.stack([bright, bright], axis=1), 44100)

        xml = (
            '<MidiTrack Id="1"><Name><EffectiveName Value="Neo Soul Kit"/></Name>'
            '<DeviceChain><DeviceChain><Devices>'
            '<DrumGroupDevice Id="2"><On><Manual Value="true"/></On><Branches>'
            # Pad 36: Encrypted Kick with 8444-sample slice (~0.19 s) + Simpler LP filter at 350 Hz + Tube
            '<DrumBranch><Name><EffectiveName Value="Kick"/></Name>'
            '<BranchInfo><ReceivingNote Value="92"/><ChokeGroup Value="0"/></BranchInfo>'
            '<DeviceChain><MidiToAudioDeviceChain><Devices>'
            '<OriginalSimpler><On><Manual Value="true"/></On>'
            '<SimplerFilter><IsOn><Manual Value="true"/></IsOn><Type><Manual Value="0"/></Type>'
            '<Freq><Manual Value="350"/></Freq><Res><Manual Value="0.3"/></Res></SimplerFilter>'
            '<Player><MultiSampleMap><SampleParts><MultiSamplePart>'
            '<Name Value="Kick Tight"/><SampleStart Value="0"/><SampleEnd Value="8444"/>'
            f'<SampleRef><FileRef><Path Value="{enc_paths["Kick Tight.aif"]}"/><RelativePath Value="Kick Tight.aif"/></FileRef></SampleRef>'
            '</MultiSamplePart></SampleParts></MultiSampleMap></Player>'
            '</OriginalSimpler>'
            f'<Tube Id="3">{_man("On", "true")}{_man("PreDrive", 6.0)}{_man("DryWet", 0.8)}</Tube>'
            '</Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            # Pad 38: Real Snare 12 Bit with FilterEQ3 + Reverb tail
            '<DrumBranch><Name><EffectiveName Value="Snare 12 Bit"/></Name>'
            '<BranchInfo><ReceivingNote Value="90"/><ChokeGroup Value="0"/></BranchInfo>'
            '<DeviceChain><MidiToAudioDeviceChain><Devices>'
            '<OriginalSimpler><On><Manual Value="true"/></On>'
            '<Player><MultiSampleMap><SampleParts><MultiSamplePart>'
            '<Name Value="Snare 12 Bit"/>'
            f'<SampleRef><FileRef><Path Value="{real_snare}"/><RelativePath Value="snare.wav"/></FileRef></SampleRef>'
            '</MultiSamplePart></SampleParts></MultiSampleMap></Player>'
            '</OriginalSimpler>'
            f'<FilterEQ3 Id="4">{_man("On", "true")}{_man("FreqLo", 250)}{_man("FreqHi", 2500)}'
            f'{_man("GainLo", 1.2)}{_man("GainMid", 1.0)}{_man("GainHi", 1.5)}'
            f'{_man("LowOn", "true")}{_man("MidOn", "true")}{_man("HighOn", "true")}</FilterEQ3>'
            f'<Reverb Id="5">{_man("On", "true")}{_man("DecayTime", 1200)}{_man("DryWet", 0.5)}</Reverb>'
            '</Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            # Pad 40: Encrypted Stick with Flanger
            '<DrumBranch><Name><EffectiveName Value="Stick"/></Name>'
            '<BranchInfo><ReceivingNote Value="88"/><ChokeGroup Value="0"/></BranchInfo>'
            '<DeviceChain><MidiToAudioDeviceChain><Devices>'
            '<OriginalSimpler><On><Manual Value="true"/></On>'
            '<Player><MultiSampleMap><SampleParts><MultiSamplePart>'
            '<Name Value="Stick Wood"/>'
            f'<SampleRef><FileRef><Path Value="{enc_paths["Stick Wood.aif"]}"/><RelativePath Value="Stick Wood.aif"/></FileRef></SampleRef>'
            '</MultiSamplePart></SampleParts></MultiSampleMap></Player>'
            '</OriginalSimpler>'
            f'<Flanger Id="6">{_man("On", "true")}{_man("LfoFrequency", 0.9)}{_man("DryWet", 0.6)}</Flanger>'
            '</Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            # Pad 41: Encrypted Jazz Guitar Chord CMaj9
            '<DrumBranch><Name><EffectiveName Value="Jazz Guitar Chord CMaj9"/></Name>'
            '<BranchInfo><ReceivingNote Value="87"/><ChokeGroup Value="0"/></BranchInfo>'
            '<DeviceChain><MidiToAudioDeviceChain><Devices>'
            '<OriginalSimpler><On><Manual Value="true"/></On>'
            '<Player><MultiSampleMap><SampleParts><MultiSamplePart>'
            '<Name Value="Jazz Guitar Chord CMaj9"/>'
            f'<SampleRef><FileRef><Path Value="{enc_paths["Jazz Guitar Chord CMaj9.aif"]}"/><RelativePath Value="Jazz Guitar Chord CMaj9.aif"/></FileRef></SampleRef>'
            '</MultiSamplePart></SampleParts></MultiSampleMap></Player>'
            '</OriginalSimpler>'
            '</Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            # Pad 43: Encrypted E-Piano FMin7
            '<DrumBranch><Name><EffectiveName Value="E-Piano FMin7"/></Name>'
            '<BranchInfo><ReceivingNote Value="85"/><ChokeGroup Value="0"/></BranchInfo>'
            '<DeviceChain><MidiToAudioDeviceChain><Devices>'
            '<OriginalSimpler><On><Manual Value="true"/></On>'
            '<Player><MultiSampleMap><SampleParts><MultiSamplePart>'
            '<Name Value="E-Piano FMin7"/>'
            f'<SampleRef><FileRef><Path Value="{enc_paths["E-Piano FMin7.aif"]}"/><RelativePath Value="E-Piano FMin7.aif"/></FileRef></SampleRef>'
            '</MultiSamplePart></SampleParts></MultiSampleMap></Player>'
            '</OriginalSimpler>'
            '</Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            # Pad 45: Encrypted Flute Stab + Snap
            '<DrumBranch><Name><EffectiveName Value="Flute Stab"/></Name>'
            '<BranchInfo><ReceivingNote Value="83"/><ChokeGroup Value="0"/></BranchInfo>'
            '<DeviceChain><MidiToAudioDeviceChain><Devices>'
            '<OriginalSimpler><On><Manual Value="true"/></On>'
            '<Player><MultiSampleMap><SampleParts><MultiSamplePart>'
            '<Name Value="Flute Stab"/>'
            f'<SampleRef><FileRef><Path Value="{enc_paths["Flute Stab.aif"]}"/><RelativePath Value="Flute Stab.aif"/></FileRef></SampleRef>'
            '</MultiSamplePart></SampleParts></MultiSampleMap></Player>'
            '</OriginalSimpler>'
            '</Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            '<DrumBranch><Name><EffectiveName Value="Snap"/></Name>'
            '<BranchInfo><ReceivingNote Value="82"/><ChokeGroup Value="0"/></BranchInfo>'
            '<DeviceChain><MidiToAudioDeviceChain><Devices>'
            '<OriginalSimpler><On><Manual Value="true"/></On>'
            '<Player><MultiSampleMap><SampleParts><MultiSamplePart>'
            '<Name Value="Snap Finger"/>'
            f'<SampleRef><FileRef><Path Value="{enc_paths["Snap Finger.aif"]}"/><RelativePath Value="Snap Finger.aif"/></FileRef></SampleRef>'
            '</MultiSamplePart></SampleParts></MultiSampleMap></Player>'
            '</OriginalSimpler>'
            '</Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            '</Branches>'
            '<ReturnBranches><ReturnBranch>'
            '<MixerDevice><Speaker><Manual Value="true"/></Speaker><Volume><Manual Value="0.8"/></Volume></MixerDevice>'
            '<DeviceChain><AudioToAudioDeviceChain><Devices>'
            f'<DrumBuss Id="7">{_man("On", "true")}{_man("DriveAmount", 0.4)}{_man("DryWet", 0.5)}</DrumBuss>'
            "</Devices></AudioToAudioDeviceChain></DeviceChain>"
            "</ReturnBranch></ReturnBranches>"
            "</DrumGroupDevice></Devices></DeviceChain></DeviceChain></MidiTrack>"
        )

        tr_el = ET.fromstring(xml)
        pads = drum_kit.extract_ableton_drum_pads(tr_el)
        self.assertEqual(len(pads), 7)
        by_note = {p[0]: p for p in pads}
        self.assertTrue(by_note[36][4]["filter_on"])
        self.assertEqual(by_note[36][4]["target_frames"], 8444)
        self.assertEqual([fx["kind"] for fx in by_note[38][4]["pad_fx"]], ["eq3", "reverb"])
        self.assertTrue(by_note[38][4]["bit_12"])

        out = self.tmp / "sfz_kit"
        res = drum_kit.build_ableton_sfz_drum_kit(out, "Neo Soul Kit", pads, als_dir=self.tmp, mpe=True)
        self.assertIsNotNone(res)
        kit_rel, n_ok, n_tot, n_syn = res
        self.assertEqual((n_ok, n_tot, n_syn), (7, 7, 6))

        wav_dir = out / "externals" / "neo-soul-kit-kit"
        kick_wav = next(wav_dir.glob("036-*.wav"))
        k_data, k_sr = sf.read(str(kick_wav), always_2d=True)
        self.assertEqual(k_sr, DS.SR)
        # Tight 8444-frame kick (~0.19s)
        self.assertLess(len(k_data), int(0.25 * DS.SR))

        # Snare with per-pad Reverb extends well beyond original 0.1 s (4410 frames) and is stereo
        snare_wav = next(wav_dir.glob("038-*.wav"))
        s_data, _ = sf.read(str(snare_wav), always_2d=True)
        self.assertGreater(len(s_data), 25000)
        self.assertGreater(float(np.max(np.abs(s_data[:, 0] - s_data[:, 1]))), 1e-4)

        # Jazz Guitar Chord CMaj9 produces wide stereo chord with strong mid/low-mid energy
        gtr_wav = next(wav_dir.glob("041-*.wav"))
        g_data, _ = sf.read(str(gtr_wav), always_2d=True)
        self.assertGreater(len(g_data), int(0.4 * DS.SR))
        self.assertGreater(float(np.max(np.abs(g_data[:, 0] - g_data[:, 1]))), 1e-3)

        # DrumGroupDevice ReturnBranch FX is carried by AD.chain
        plans, _ = AD.chain(tr_el)
        self.assertIn("Hypnomix Saturator", [p.name for p in plans])


class GroupFoldStatePreservation(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_track_unfolded_preserved_in_route_group_and_daw_meta(self):
        grp_open = (
            '<GroupTrack Id="100"><Name><EffectiveName Value="Group Open"/></Name><Color Value="4"/>'
            '<TrackGroupId Value="-1"/><TrackUnfolded Value="true"/>'
            '<AutomationEnvelopes><Envelopes/></AutomationEnvelopes>'
            f'<DeviceChain><AudioOutputRouting><Target Value="AudioOut/Main"/></AudioOutputRouting>'
            f'{_mixer_xml(vol=0.9)}<DeviceChain><Devices/></DeviceChain></DeviceChain></GroupTrack>'
        )
        grp_closed = (
            '<GroupTrack Id="200"><Name><EffectiveName Value="Group Closed"/></Name><Color Value="5"/>'
            '<TrackGroupId Value="-1"/><TrackUnfolded Value="false"/>'
            '<AutomationEnvelopes><Envelopes/></AutomationEnvelopes>'
            f'<DeviceChain><AudioOutputRouting><Target Value="AudioOut/Main"/></AudioOutputRouting>'
            f'{_mixer_xml(vol=0.8)}<DeviceChain><Devices/></DeviceChain></DeviceChain></GroupTrack>'
        )
        t1 = (
            '<AudioTrack Id="101"><Name><EffectiveName Value="Kick"/></Name><Color Value="4"/>'
            '<TrackGroupId Value="100"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes>'
            f'<DeviceChain><AudioOutputRouting><Target Value="AudioOut/GroupTrack"/></AudioOutputRouting>'
            f'{_mixer_xml()}<MainSequencer><Sample><ArrangerAutomation><Events/></ArrangerAutomation></Sample></MainSequencer>'
            '<DeviceChain><Devices/></DeviceChain></DeviceChain></AudioTrack>'
        )
        t2 = (
            '<AudioTrack Id="201"><Name><EffectiveName Value="Pad"/></Name><Color Value="5"/>'
            '<TrackGroupId Value="200"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes>'
            f'<DeviceChain><AudioOutputRouting><Target Value="AudioOut/GroupTrack"/></AudioOutputRouting>'
            f'{_mixer_xml()}<MainSequencer><Sample><ArrangerAutomation><Events/></ArrangerAutomation></Sample></MainSequencer>'
            '<DeviceChain><Devices/></DeviceChain></DeviceChain></AudioTrack>'
        )
        als = _write_als(self.tmp / "proj_grp" / "groups.als", grp_open + t1 + grp_closed + t2, bpm=120.0)
        out = self.tmp / "out_grp"
        f, _, _ = A.convert(als, out, log=lambda *_: None)

        proj = ardour.read(f)
        by_name = {g.name: g for g in proj.groups}
        self.assertFalse(by_name["Group Open"].folded)
        self.assertTrue(by_name["Group Closed"].folded)

        meta_path = out / "daw-meta.json"
        self.assertTrue(meta_path.is_file())
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        self.assertFalse(meta["groupFolded"]["Group Open"])
        self.assertTrue(meta["groupFolded"]["Group Closed"])


if __name__ == "__main__":
    unittest.main()
