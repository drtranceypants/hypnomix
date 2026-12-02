"""Tests for default drum kit assignment on imported MIDI drum tracks (and fallback when unavailable)."""
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from hypnomix.app import daw_sounds as DS
from hypnomix.project import ardour, drum_kit, import_project, importer


def _vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def _mthd(fmt, ntrks, tpq=480):
    return b"MThd" + struct.pack(">IHHH", 6, fmt, ntrks, tpq)


def _mtrk(events):
    body = b"".join(_vlq(dt) + ev for dt, ev in events) + b"\x00\xff\x2f\x00"
    return b"MTrk" + struct.pack(">I", len(body)) + body


def _sf2_keys(path):
    raw = Path(path).read_bytes()
    chunks, at = {}, 12
    while at < len(raw):
        n = struct.unpack("<I", raw[at + 4:at + 8])[0]
        body, sub = raw[at + 12:at + 8 + n], 0
        while sub < len(body):
            m = struct.unpack("<I", body[sub + 4:sub + 8])[0]
            chunks[body[sub:sub + 4].decode()] = body[sub + 8:sub + 8 + m]
            sub += 8 + m + (m & 1)
        at += 8 + n + (n & 1)
    gens = [struct.unpack("<HH", chunks["igen"][i:i + 4]) for i in range(0, len(chunks["igen"]) - 4, 4)]
    return {v & 0xFF for g, v in gens if g == 43}


class DefaultDrumKitImport(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def _project_with_drums_and_piano(self):
        src = self.tmp / "song.logicx"
        src.mkdir()
        return {
            "name": "Beat Song",
            "daw": "Test DAW",
            "source": str(src),
            "bpm": 120.0,
            "num": 4,
            "den": 4,
            "tracks": [
                {
                    "name": "Drums",
                    "kind": "midi",
                    "plugins": ["Missing Drum Kit"],
                    "midi": [{
                        "name": "Beat",
                        "start": 0.0,
                        "length": 4.0,
                        "notes": [
                            {"start": 0.0, "duration": 0.25, "pitch": 36, "velocity": 100},
                            {"start": 1.0, "duration": 0.25, "pitch": 38, "velocity": 100},
                            {"start": 1.5, "duration": 0.25, "pitch": 42, "velocity": 90},
                            {"start": 2.0, "duration": 0.25, "pitch": 44, "velocity": 90},
                            {"start": 2.5, "duration": 0.25, "pitch": 46, "velocity": 90},
                            {"start": 3.0, "duration": 0.25, "pitch": 49, "velocity": 95},
                            {"start": 3.5, "duration": 0.25, "pitch": 51, "velocity": 95},
                        ],
                    }],
                },
                {
                    "name": "Piano",
                    "kind": "midi",
                    "plugins": ["Missing Piano"],
                    "midi": [{
                        "name": "Chords",
                        "start": 0.0,
                        "length": 4.0,
                        "notes": [{"start": 0.0, "duration": 1.0, "pitch": 60, "velocity": 90}],
                    }],
                },
            ],
        }

    def test_imported_drum_track_gets_default_kit_and_gm_mapping(self):
        out = self.tmp / "out-ok"
        f, rep, _ = importer.convert(self._project_with_drums_and_piano(), out, log=lambda *_: None)
        root = ET.parse(f).getroot()
        routes = {rt.get("name"): rt for rt in root.findall("./Routes/Route")}
        self.assertIn("Drums", routes)
        self.assertIn("Piano", routes)

        drums = routes["Drums"]
        procs = [p for p in drums.findall("Processor") if p.get("unique-id") == drum_kit.KIT_PLAYER_URI]
        self.assertEqual(len(procs), 1)
        self.assertEqual(procs[0].get("name"), drum_kit.DEFAULT_KIT_LABEL)
        val = procs[0].find("./lv2/State/Value")
        self.assertIsNotNone(val)
        self.assertEqual(val.get("value"), drum_kit.DEFAULT_KIT_REL)
        self.assertEqual((drums.find("Comment").text or ""), drum_kit.DEFAULT_KIT_LABEL)

        # Audio output is wired to Master so the default kit plays
        out_io = next(io for io in drums.findall("IO") if io.get("direction") == "Output")
        conns = [c.get("other") for c in out_io.findall("./Port/Connection")]
        self.assertEqual(conns, ["Master/audio_in 1", "Master/audio_in 2"])

        # Bundled SoundFont exists in session externals/ and maps GM drum notes (kick, snare, hats, toms, crash, ride)
        sf2 = out / drum_kit.DEFAULT_KIT_REL
        self.assertTrue(sf2.is_file())
        keys = _sf2_keys(sf2)
        self.assertTrue({36, 38, 42, 44, 46, 41, 43, 45, 47, 48, 50, 49, 51, 53, 57, 59} <= keys)

        # Non-drum MIDI track stays silent without the default drum kit
        piano = routes["Piano"]
        self.assertEqual([p for p in piano.findall("Processor") if p.get("unique-id") == drum_kit.KIT_PLAYER_URI], [])

        # IMPORT-REPORT.md documents the default kit
        report_text = rep.read_text(encoding="utf-8")
        self.assertIn("## Default drum kit", report_text)
        self.assertIn("Drums", report_text)
        self.assertIn(drum_kit.DEFAULT_KIT_LABEL, report_text)

        # Session reads back cleanly
        rb = ardour.read(f)
        self.assertIn("Drums", [t.name for t in rb.tracks])

    def test_fallback_when_default_kit_unavailable(self):
        out = self.tmp / "out-fallback"
        with mock.patch.object(DS, "kit_file", side_effect=RuntimeError("sampler not available")):
            f, rep, _ = importer.convert(self._project_with_drums_and_piano(), out, log=lambda *_: None)
        root = ET.parse(f).getroot()
        routes = {rt.get("name"): rt for rt in root.findall("./Routes/Route")}
        drums = routes["Drums"]

        # No a-fluidsynth processor attached
        self.assertEqual([p for p in drums.findall("Processor") if p.get("unique-id") == drum_kit.KIT_PLAYER_URI], [])
        # Silent label explains why
        comment = drums.find("Comment").text or ""
        self.assertIn("Silent", comment)
        self.assertIn("sampler not available", comment)
        # IMPORT-REPORT.md records the fallback and reason
        report_text = rep.read_text(encoding="utf-8")
        self.assertIn("## Default drum kit", report_text)
        self.assertIn("left silent", report_text)
        self.assertIn("sampler not available", report_text)

    def test_midi_file_import_with_drum_track_name_gets_default_kit(self):
        src = self.tmp / "drums.mid"
        trk = _mtrk([
            (0, b"\xff\x03\x05Drums"),
            (0, b"\x99\x24\x64"),
            (240, b"\x89\x24\x00"),
            (0, b"\x99\x26\x64"),
            (240, b"\x89\x26\x00"),
        ])
        src.write_bytes(_mthd(0, 1) + trk)
        out = self.tmp / "out-mid"
        f, rep, _ = import_project.convert(src, out, log=lambda *_: None)
        root = ET.parse(f).getroot()
        routes = {rt.get("name"): rt for rt in root.findall("./Routes/Route") if rt.get("name") != "Master"}
        self.assertEqual(len(routes), 1)
        rt = next(iter(routes.values()))
        self.assertEqual(len([p for p in rt.findall("Processor") if p.get("unique-id") == drum_kit.KIT_PLAYER_URI]), 1)
        self.assertIn("## Default drum kit", rep.read_text(encoding="utf-8"))


class LiveDrumPadFidelityAndSamplers(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    @staticmethod
    def _sf2_samples(path):
        import numpy as np
        raw = Path(path).read_bytes()
        chunks, at = {}, 12
        while at < len(raw):
            n = struct.unpack("<I", raw[at + 4:at + 8])[0]
            body, sub = raw[at + 12:at + 8 + n], 0
            while sub < len(body):
                m = struct.unpack("<I", body[sub + 4:sub + 8])[0]
                chunks[body[sub:sub + 4].decode()] = body[sub + 8:sub + 8 + m]
                sub += 8 + m + (m & 1)
            at += 8 + n + (n & 1)
        smpl = np.frombuffer(chunks["smpl"], dtype="<i2").astype(np.float32) / 32767.0
        shdr_raw = chunks["shdr"]
        samples = []
        for off in range(0, len(shdr_raw) - 46, 46):
            rec = shdr_raw[off:off + 46]
            nm = rec[:20].split(b"\0", 1)[0].decode("ascii", "replace")
            if nm == "EOS":
                continue
            s0, s1 = struct.unpack("<II", rec[20:28])
            samples.append((nm, smpl[s0:s1]))
        gens = [struct.unpack("<HH", chunks["igen"][i:i + 4]) for i in range(0, len(chunks["igen"]) - 4, 4)]
        return samples, gens

    def test_muted_pads_skipped_and_trim_pitch_gain_pan_applied(self):
        import numpy as np
        import soundfile as sf
        sr = 48000
        t = np.arange(sr) / sr
        tone = (0.5 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
        kick_p = self.tmp / "kick.wav"
        snare_p = self.tmp / "snare.wav"
        muted_p = self.tmp / "muted.wav"
        sf.write(kick_p, tone, sr)
        sf.write(snare_p, tone, sr)
        sf.write(muted_p, tone, sr)

        xml = (
            '<MidiTrack Id="1"><Name><EffectiveName Value="Kit"/></Name><DeviceChain><DeviceChain><Devices>'
            '<DrumGroupDevice Id="2"><Branches>'
            # Kick: note 36 (128 - 92), active, trimmed 4800..24000, +12 st, -12 dB (unity)
            '<DrumBranch><BranchInfo><ReceivingNote Value="92"/></BranchInfo>'
            '<MixerDevice><Speaker><Manual Value="true"/></Speaker><Volume><Manual Value="1"/></Volume><Panorama><Manual Value="-0.5"/></Panorama></MixerDevice>'
            '<DeviceChain><MidiToAudioDeviceChain><Devices><OriginalSimpler><On><Manual Value="true"/></On>'
            '<Pitch><TransposeKey><Manual Value="12"/></TransposeKey><TransposeFine><Manual Value="0"/></TransposeFine></Pitch>'
            '<VolumeAndPan><Volume><Manual Value="-12"/><MidiControllerRange><Min Value="-36"/><Max Value="36"/></MidiControllerRange></Volume><Panorama><Manual Value="0"/></Panorama></VolumeAndPan>'
            '<Player><MultiSampleMap><SampleParts><MultiSamplePart>'
            f'<Name Value="Kick"/><SampleStart Value="4800"/><SampleEnd Value="24000"/><Volume Value="1"/>'
            f'<SampleRef><FileRef><Path Value="{kick_p}"/><RelativePath Value="kick.wav"/></FileRef></SampleRef>'
            '</MultiSamplePart></SampleParts></MultiSampleMap></Player>'
            '</OriginalSimpler></Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            # Snare: note 38 (128 - 90), active, -32 dB (-20 dB relative to -12 dB)
            '<DrumBranch><BranchInfo><ReceivingNote Value="90"/></BranchInfo>'
            '<MixerDevice><Speaker><Manual Value="true"/></Speaker><Volume><Manual Value="1"/></Volume><Panorama><Manual Value="0.25"/></Panorama></MixerDevice>'
            '<DeviceChain><MidiToAudioDeviceChain><Devices><OriginalSimpler><On><Manual Value="true"/></On>'
            '<VolumeAndPan><Volume><Manual Value="-32"/><MidiControllerRange><Min Value="-36"/><Max Value="36"/></MidiControllerRange></Volume></VolumeAndPan>'
            '<Player><MultiSampleMap><SampleParts><MultiSamplePart>'
            f'<Name Value="Snare"/><SampleStart Value="0"/><SampleEnd Value="24000"/><Volume Value="1"/>'
            f'<SampleRef><FileRef><Path Value="{snare_p}"/><RelativePath Value="snare.wav"/></FileRef></SampleRef>'
            '</MultiSamplePart></SampleParts></MultiSampleMap></Player>'
            '</OriginalSimpler></Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            # Muted pad: note 40 (128 - 88)
            '<DrumBranch><BranchInfo><ReceivingNote Value="88"/></BranchInfo>'
            '<MixerDevice><Speaker><Manual Value="false"/></Speaker><Volume><Manual Value="1"/></Volume></MixerDevice>'
            '<DeviceChain><MidiToAudioDeviceChain><Devices><OriginalSimpler><On><Manual Value="true"/></On>'
            '<Player><MultiSampleMap><SampleParts><MultiSamplePart>'
            f'<Name Value="Muted"/><SampleRef><FileRef><Path Value="{muted_p}"/><RelativePath Value="muted.wav"/></FileRef></SampleRef>'
            '</MultiSamplePart></SampleParts></MultiSampleMap></Player>'
            '</OriginalSimpler></Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            '</Branches></DrumGroupDevice></Devices></DeviceChain></DeviceChain></MidiTrack>'
        )
        pads = drum_kit.extract_ableton_drum_pads(ET.fromstring(xml))
        self.assertEqual([p[0] for p in pads], [36, 38])
        out = self.tmp / "out"
        kit_rel, ok, tot = drum_kit.build_ableton_drum_kit(out, "Kit", pads, als_dir=self.tmp)
        self.assertEqual((ok, tot), (2, 2))
        samples, gens = self._sf2_samples(out / kit_rel)
        by_nm = dict(samples)
        # Kick trimmed to 0.4 s (19200/48000), +12 st -> 0.2 s at 44100 Hz (~8820 samples), smooth fade at end
        self.assertAlmostEqual(len(by_nm["Kick"]), int(round(0.2 * DS.SR)), delta=40)
        self.assertLess(abs(float(by_nm["Kick"][-1])), 0.01)
        # Snare is -20 dB quieter than Kick (peak ~0.05 vs ~0.5)
        pk_kick = float(np.max(np.abs(by_nm["Kick"])))
        pk_snare = float(np.max(np.abs(by_nm["Snare"])))
        self.assertAlmostEqual(pk_kick / max(pk_snare, 1e-6), 10.0, delta=0.5)
        # Pan generators set for -0.5 (-250) and +0.25 (+125)
        pans = [v if v < 32768 else v - 65536 for g, v in gens if g == 17]
        self.assertEqual(pans, [-250, 125])

    def test_four_tuple_backwards_compatibility_and_pack_resolution(self):
        import numpy as np
        import soundfile as sf
        fake_home = self.tmp / "home"
        pack_sample = fake_home / "Music" / "Ableton" / "Factory Packs" / "My Pack" / "Samples" / "One Shots" / "Kick.wav"
        pack_sample.parent.mkdir(parents=True)
        sf.write(pack_sample, np.full(4410, 0.4, np.float32), 44100)
        with mock.patch.object(Path, "home", return_value=fake_home):
            drum_kit._library_roots.cache_clear()
            resolved = drum_kit._resolve_pad_path("/nonexistent/Samples/One Shots/Kick.wav", "Samples/One Shots/Kick.wav")
            self.assertEqual(resolved, pack_sample)
            # 4-tuple legacy caller format works
            res = drum_kit.build_ableton_drum_kit(
                self.tmp / "out4", "Legacy4",
                [(36, "", "Samples/One Shots/Kick.wav", "Kick")],
            )
            self.assertIsNotNone(res)
            self.assertEqual(res[1:], (1, 1))

    def test_melodic_simpler_and_stock_synth_chromatic_sf2(self):
        import numpy as np
        import soundfile as sf
        samp = self.tmp / "piano_c4.wav"
        t = np.arange(22050) / 44100
        sf.write(samp, (0.4 * np.sin(2 * np.pi * 261.63 * t)).astype(np.float32), 44100)
        xml = (
            '<MidiTrack Id="10"><Name><EffectiveName Value="Keys"/></Name><DeviceChain><DeviceChain><Devices>'
            '<OriginalSimpler><On><Manual Value="true"/></On>'
            '<Player><MultiSampleMap><SampleParts><MultiSamplePart>'
            f'<Name Value="Piano C4"/><RootKey Value="60"/><KeyRange><Min Value="0"/><Max Value="127"/></KeyRange>'
            f'<SampleRef><FileRef><Path Value="{samp}"/><RelativePath Value="piano_c4.wav"/></FileRef></SampleRef>'
            '</MultiSamplePart></SampleParts></MultiSampleMap></Player>'
            '</OriginalSimpler></Devices></DeviceChain></DeviceChain></MidiTrack>'
        )
        parts = drum_kit.extract_ableton_sampler_parts(ET.fromstring(xml))
        self.assertEqual(len(parts), 1)
        out = self.tmp / "out_s"
        kit_rel, ok, tot = drum_kit.build_ableton_sampler_kit(out, "Keys", parts, als_dir=self.tmp)
        self.assertEqual((ok, tot), (1, 1))
        _, gens = self._sf2_samples(out / kit_rel)
        kr = [v for g, v in gens if g == 43]
        rk = [v for g, v in gens if g == 58]
        self.assertEqual(kr, [0 | (127 << 8)])
        self.assertEqual(rk, [60])

        syn_rel, voice = drum_kit.build_stock_synth_kit(out, "Warm Pad", "Drift")
        self.assertEqual(voice, "pad")
        self.assertTrue((out / syn_rel).is_file())

    def test_extract_live12_names_choke_multivel_and_ignores_reverb_ir(self):
        import numpy as np
        import soundfile as sf
        sr = 44100
        tone = np.zeros((2048, 2), dtype=np.float32)
        tone[:, 0] = 0.4
        tone[:, 1] = 0.2
        soft_p = self.tmp / "hat_soft.wav"
        hard_p = self.tmp / "hat_hard.wav"
        ir_p = self.tmp / "reverb_ir.wav"
        sf.write(soft_p, tone, sr)
        sf.write(hard_p, tone * 1.5, sr)
        sf.write(ir_p, tone, sr)

        xml = (
            '<MidiTrack Id="11"><Name><EffectiveName Value="Beat Set"/></Name><DeviceChain><DeviceChain><Devices>'
            '<DrumGroupDevice Id="12"><Branches>'
            # Branch 1: EffectiveName + ChokeGroup=2 + multi-velocity MultiSamplePart
            '<DrumBranch>'
            '<Name><UserName Value=""/><EffectiveName Value="Hat 1"/></Name>'
            '<BranchInfo><ReceivingNote Value="86"/><ChokeGroup Value="2"/></BranchInfo>'
            '<DeviceChain><MidiToAudioDeviceChain><Devices><OriginalSimpler><On><Manual Value="true"/></On>'
            '<Player><MultiSampleMap><SampleParts>'
            '<MultiSamplePart><Name Value="Hat Soft"/><VelocityRange><Min Value="1"/><Max Value="79"/></VelocityRange>'
            f'<SampleRef><FileRef><Path Value="{soft_p}"/><RelativePath Value="hat_soft.wav"/></FileRef></SampleRef></MultiSamplePart>'
            '<MultiSamplePart><Name Value="Hat Hard"/><VelocityRange><Min Value="80"/><Max Value="127"/></VelocityRange>'
            f'<SampleRef><FileRef><Path Value="{hard_p}"/><RelativePath Value="hat_hard.wav"/></FileRef></SampleRef></MultiSamplePart>'
            '</SampleParts></MultiSampleMap></Player></OriginalSimpler></Devices></MidiToAudioDeviceChain></DeviceChain>'
            '</DrumBranch>'
            # Branch 2: Synth pad (Operator) + Hybrid reverb with IR SampleRef (must NOT grab IR as pad sample!)
            '<DrumBranch>'
            '<Name><UserName Value="My Kick"/><EffectiveName Value="Kick 1"/></Name>'
            '<BranchInfo><ReceivingNote Value="92"/><ChokeGroup Value="0"/></BranchInfo>'
            '<DeviceChain><MidiToAudioDeviceChain><Devices>'
            '<Operator><On><Manual Value="true"/></On></Operator>'
            f'<Hybrid><On><Manual Value="true"/></On><ImpulseResponse><SampleRef><FileRef><Path Value="{ir_p}"/><RelativePath Value="reverb_ir.wav"/></FileRef></SampleRef></ImpulseResponse></Hybrid>'
            '</Devices></MidiToAudioDeviceChain></DeviceChain>'
            '</DrumBranch>'
            # Branch 3: Muted synth pad (Operator On=false)
            '<DrumBranch>'
            '<Name><EffectiveName Value="Muted Synth"/></Name>'
            '<BranchInfo><ReceivingNote Value="90"/></BranchInfo>'
            '<DeviceChain><MidiToAudioDeviceChain><Devices>'
            '<Operator><On><Manual Value="false"/></On></Operator>'
            '</Devices></MidiToAudioDeviceChain></DeviceChain>'
            '</DrumBranch>'
            '</Branches></DrumGroupDevice></Devices></DeviceChain></DeviceChain></MidiTrack>'
        )
        tr_el = ET.fromstring(xml)
        # Without synth pads: only Hat 1 is returned; Hybrid IR is ignored
        pads_no_syn = drum_kit.extract_ableton_drum_pads(tr_el, include_synth_pads=False)
        self.assertEqual([(p[0], p[3]) for p in pads_no_syn], [(42, "Hat 1")])
        self.assertEqual(pads_no_syn[0][4]["choke_group"], 2)
        self.assertEqual(len(pads_no_syn[0][4]["parts"]), 2)
        self.assertEqual((pads_no_syn[0][4]["parts"][0]["vel_lo"], pads_no_syn[0][4]["parts"][0]["vel_hi"]), (1, 79))
        self.assertEqual((pads_no_syn[0][4]["parts"][1]["vel_lo"], pads_no_syn[0][4]["parts"][1]["vel_hi"]), (80, 127))

        # With synth pads: Kick (UserName priority) and Hat 1 are returned; muted synth is skipped
        pads_with_syn = drum_kit.extract_ableton_drum_pads(tr_el, include_synth_pads=True)
        self.assertEqual([(p[0], p[3]) for p in pads_with_syn], [(42, "Hat 1"), (36, "My Kick")])
        self.assertTrue(pads_with_syn[1][4]["synth_pad"])
        self.assertEqual(pads_with_syn[1][4]["synth_tag"], "Operator")

    def test_build_sfz_mpe_kit_and_sfizz_lv2_state(self):
        import soundfile as sf
        import numpy as np
        sr = 44100
        t = np.arange(4410) / sr
        st = np.stack([0.4 * np.sin(2 * np.pi * 120 * t), 0.2 * np.sin(2 * np.pi * 120 * t)], axis=1).astype(np.float32)
        hat_soft = self.tmp / "hat_s.wav"
        hat_hard = self.tmp / "hat_h.wav"
        sf.write(hat_soft, st, sr)
        sf.write(hat_hard, st * 1.2, sr)

        pads = [
            (36, "", "", "Kick 1", {"synth_pad": True, "synth_tag": "Operator", "choke_group": 0, "gain": 2.0, "pan": 0.0}),
            (42, str(hat_soft), "hat_s.wav", "Hat 1", {
                "choke_group": 2,
                "parts": [
                    {"abs_p": str(hat_soft), "rel_p": "hat_s.wav", "name": "Soft", "vel_lo": 1, "vel_hi": 70, "gain": 0.5, "pan": -0.3},
                    {"abs_p": str(hat_hard), "rel_p": "hat_h.wav", "name": "Hard", "vel_lo": 71, "vel_hi": 127, "gain": 1.0, "pan": 0.3},
                ],
            }),
        ]
        out = self.tmp / "sfz_out"
        res = drum_kit.build_ableton_sfz_drum_kit(out, "Sampled MPE Kit", pads, als_dir=self.tmp, mpe=True)
        self.assertIsNotNone(res)
        kit_rel, n_ok, n_tot, n_syn = res
        self.assertEqual((n_ok, n_tot, n_syn), (2, 2, 1))
        self.assertEqual(kit_rel, "externals/sampled-mpe-kit-kit.sfz")

        sfz_text = (out / kit_rel).read_text(encoding="utf-8")
        self.assertIn("bend_up=4800", sfz_text)
        self.assertIn("bend_down=-4800", sfz_text)
        self.assertIn("cutoff_cc74=9600", sfz_text)
        self.assertIn("cutoff_chanaft=2400", sfz_text)
        self.assertIn("amplitude_oncc11=100", sfz_text)
        self.assertIn("lovel=1 hivel=70", sfz_text)
        self.assertIn("lovel=71 hivel=127", sfz_text)
        self.assertIn("group=2 off_by=2 off_mode=fast", sfz_text)
        self.assertIn("volume=6.02", sfz_text)

        wavs = sorted((out / "externals" / "sampled-mpe-kit-kit").glob("*.wav"))
        self.assertEqual(len(wavs), 3)
        for w in wavs:
            data, r_sr = sf.read(str(w), always_2d=True)
            self.assertEqual(r_sr, sr)
            self.assertEqual(data.shape[1], 2)

        # Non-MPE SFZ omits MPE bend/filter modulations
        out_plain = self.tmp / "sfz_plain"
        res_plain = drum_kit.build_ableton_sfz_drum_kit(out_plain, "Plain Kit", pads[:1], als_dir=self.tmp, mpe=False)
        self.assertIsNotNone(res_plain)
        plain_sfz = (out_plain / res_plain[0]).read_text(encoding="utf-8")
        self.assertIn("bend_up=200", plain_sfz)
        self.assertIn("bend_down=-200", plain_sfz)
        self.assertNotIn("cutoff_cc74", plain_sfz)

        # sfizz LV2 state & processor attachment
        rt = ET.Element("Route")
        ET.SubElement(rt, "Processor", {"id": "1", "type": "amp"})
        counter = iter(range(50, 60))
        proc = drum_kit.attach_default_kit(rt, lambda: next(counter), kit_rel, label="Sampled MPE Kit", session_dir=out)
        self.assertEqual(proc.get("unique-id"), drum_kit.SFIZZ_URI)
        val = proc.find("./lv2/State/Value")
        self.assertEqual(val.get("property"), drum_kit.SFIZZ_PROP_URI)
        self.assertEqual(val.get("value"), kit_rel)
        ttl = (out / "plugins" / proc.get("id") / drum_kit.DEFAULT_STATE_DIR / "state.ttl").read_text(encoding="utf-8")
        self.assertIn(f"lv2:appliesTo <{drum_kit.SFIZZ_URI}>", ttl)
        self.assertIn(f"<{drum_kit.SFIZZ_PROP_URI}> <../../../{kit_rel}>", ttl)

    def test_sfizz_available_env_and_home_detection(self):
        import os
        with mock.patch.dict(os.environ, {"HYPNOMIX_SFIZZ_AVAILABLE": "1"}, clear=False):
            self.assertTrue(drum_kit.sfizz_available())
        with mock.patch.dict(os.environ, {"HYPNOMIX_SFIZZ_AVAILABLE": "0"}, clear=False):
            self.assertFalse(drum_kit.sfizz_available())
        fake_home = self.tmp / "hm_home"
        (fake_home / "engine" / "0.3.0" / "lib" / "LV2" / "sfizz.lv2").mkdir(parents=True)
        env_clean = {k: v for k, v in os.environ.items() if k != "HYPNOMIX_SFIZZ_AVAILABLE"}
        env_clean["HYPNOMIX_HOME"] = str(fake_home)
        with mock.patch.dict(os.environ, env_clean, clear=True):
            self.assertTrue(drum_kit.sfizz_available())


if __name__ == "__main__":
    unittest.main()
