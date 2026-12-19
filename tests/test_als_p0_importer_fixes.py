"""Tests for P0 Ableton (.als) importer fixes:
1. JUCEPrivateData trailer in _vst3_state_from_au_raw() (AU->VST3 fallback)
2. FilePresetRef .aupreset fallback when <AuPreset><Buffer /> is empty
3. Dry MIDI stem tracks: skip fake placeholder synth on live VST3/AU instrument tracks, clone post-instrument FX & auto on dry stems
4. Parallel rack serial flattening: skip wet-only processors without Mix/Dry/Wet port and cap ACE Delay Output Gain at 0 dB.
"""
import plistlib
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from hypnomix.project import als_plugins as AP
from hypnomix.project import als_devices as AD


class TestAlsP0ImporterFixes(unittest.TestCase):
    def test_vst3_state_from_au_raw_appends_juce_private_data_trailer(self):
        payload = b" \x00G\xffcabfcd9e93df4e2a9789c5fe3596db76\x00Eq2CoreState\x00test"
        au_raw = plistlib.dumps({"jucePluginState": payload}, fmt=plistlib.FMT_XML)
        cid = "ABCDEF019182FAEB526F6C6945717432"
        raw_vst3, n_bytes = AP._vst3_state_from_au_raw(cid, au_raw)
        self.assertIsNotNone(raw_vst3)
        self.assertEqual(n_bytes, len(payload) + len(AP._JUCE_PRIVATE_DATA_TRAILER))
        # Comp payload starts at byte 48 and spans n_bytes
        comp = raw_vst3[48:48 + n_bytes]
        self.assertTrue(comp.startswith(payload))
        self.assertTrue(comp.endswith(AP._JUCE_PRIVATE_DATA_TRAILER))

        # Idempotent if trailer is already present
        au_raw2 = plistlib.dumps({"jucePluginState": payload + AP._JUCE_PRIVATE_DATA_TRAILER}, fmt=plistlib.FMT_XML)
        _, n_bytes2 = AP._vst3_state_from_au_raw(cid, au_raw2)
        self.assertEqual(n_bytes2, n_bytes)

    def test_au_plan_reads_file_preset_ref_when_buffer_is_empty(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-auref-") as td:
            preset_file = Path(td) / "Default.aupreset"
            preset_bytes = plistlib.dumps({"name": "Mastering Suite Test", "type": 1635083896, "data": b"abc123"}, fmt=plistlib.FMT_XML)
            preset_file.write_bytes(preset_bytes)

            xml = f"""
<AuPluginDevice>
  <On><Manual Value="true"/></On>
  <PluginDesc>
    <AuPluginInfo>
      <Name Value="Mastering Suite"/>
      <ComponentType Value="1635083896"/>
      <ComponentSubType Value="1514295130"/>
      <ComponentManufacturer Value="1767535728"/>
      <Preset>
        <AuPreset>
          <Buffer/>
          <PresetRef>
            <FilePresetRef>
              <FileRef>
                <Path Value="{preset_file}"/>
              </FileRef>
            </FilePresetRef>
          </PresetRef>
        </AuPreset>
      </Preset>
    </AuPluginInfo>
  </PluginDesc>
</AuPluginDevice>
"""
            d = ET.fromstring(xml)
            with mock.patch.object(AP, "au_installed", return_value="/Library/Audio/Plug-Ins/Components/MasteringSuite.component"), \
                 mock.patch.object(AP, "_au_scanned", return_value={"aufx-ZBOZ-iZtp"}):
                pl, summary, notes = AP.plan(d)
            self.assertIsNotNone(pl)
            self.assertEqual(pl.fmt, "AU")
            self.assertGreater(pl.state_bytes, 0)
            self.assertIsNotNone(pl.state)
            self.assertTrue(any("referenced preset file" in n for n in notes))

    def test_parallel_rack_skips_wet_only_limiter_and_caps_ace_delay_gain(self):
        # 2-branch parallel AudioEffectGroupDevice: Dry (vol=1.0) + Wet (vol=0.66) with Delay + Limiter
        xml = """
<AudioEffectGroupDevice>
  <On><Manual Value="true"/></On>
  <Branches>
    <AudioEffectBranch>
      <MixerDevice>
        <On><Manual Value="true"/></On>
        <Speaker><Manual Value="true"/></Speaker>
        <Volume><Manual Value="1.0"/></Volume>
      </MixerDevice>
      <DeviceChain><AudioToAudioDeviceChain><Devices/></AudioToAudioDeviceChain></DeviceChain>
    </AudioEffectBranch>
    <AudioEffectBranch>
      <MixerDevice>
        <On><Manual Value="true"/></On>
        <Speaker><Manual Value="true"/></Speaker>
        <Volume><Manual Value="0.66"/></Volume>
      </MixerDevice>
      <DeviceChain><AudioToAudioDeviceChain>
        <Devices>
          <Delay>
            <On><Manual Value="true"/></On>
            <DryWet><Manual Value="1.0"/></DryWet>
            <Feedback><Manual Value="0.4"/></Feedback>
          </Delay>
          <Limiter>
            <On><Manual Value="true"/></On>
            <Ceiling><Manual Value="-0.3"/></Ceiling>
          </Limiter>
        </Devices>
      </AudioToAudioDeviceChain></DeviceChain>
    </AudioEffectBranch>
  </Branches>
</AudioEffectGroupDevice>
"""
        d = ET.fromstring(xml)
        plans, summary, notes = AD.effect_rack(d, live_major=12, tempo=120.0)
        self.assertIsNotNone(plans)
        names = [p.name for p in plans]
        self.assertIn("HypnoMix Delay", names)
        self.assertNotIn("Hypnomix Limiter", names)
        hx_delay = next(p for p in plans if p.name == "HypnoMix Delay")
        self.assertEqual(hx_delay.values.get("Link L/R"), 1)
        self.assertAlmostEqual(hx_delay.values.get("Dry/Wet", 0.0), 39.76, delta=0.5)

    def test_sfizz_available_checks_active_engine_and_ignores_hidden_backup_dirs(self):
        import os
        from hypnomix.project import drum_kit as DK
        with tempfile.TemporaryDirectory(prefix="hypnomix-sfizz-") as td:
            root = Path(td)
            # Stale hidden backup folder with sfizz.lv2 must NOT cause a false positive
            (root / "engine" / ".0.5.0-prev-old" / "lib" / "LV2" / "sfizz.lv2").mkdir(parents=True)
            # Active engine WITHOUT sfizz.lv2
            active_no = root / "active-no-sfizz" / "bin" / "hypnomix-engine"
            active_no.parent.mkdir(parents=True)
            active_no.write_text("#!/bin/sh\n", encoding="utf-8")
            # Active engine WITH sfizz.lv2
            active_yes = root / "active-yes-sfizz" / "bin" / "hypnomix-engine"
            active_yes.parent.mkdir(parents=True)
            active_yes.write_text("#!/bin/sh\n", encoding="utf-8")
            (root / "active-yes-sfizz" / "lib" / "LV2" / "sfizz.lv2").mkdir(parents=True)

            base_env = {k: v for k, v in os.environ.items()
                        if k not in ("HYPNOMIX_SFIZZ_AVAILABLE", "HYPNOMIX_ENGINE", "HYPNOMIX_LIVE_ENGINE", "LV2_PATH")}
            base_env["HYPNOMIX_HOME"] = str(root)
            with mock.patch.dict(os.environ, {**base_env, "HYPNOMIX_ENGINE": str(active_no)}, clear=True):
                # Mask system LV2 dirs to test active-engine isolation
                orig_is_dir = Path.is_dir
                def _fake_is_dir(self_p):
                    if str(self_p).startswith(str(root)):
                        return orig_is_dir(self_p)
                    return False
                with mock.patch.object(Path, "is_dir", _fake_is_dir):
                    self.assertFalse(DK.sfizz_available())
            with mock.patch.dict(os.environ, {**base_env, "HYPNOMIX_ENGINE": str(active_yes)}, clear=True):
                with mock.patch.object(Path, "is_dir", _fake_is_dir):
                    self.assertTrue(DK.sfizz_available())
            # Also when no active engine is found, hidden backup dir .0.5.0-prev-old is ignored
            with mock.patch.dict(os.environ, base_env, clear=True), \
                 mock.patch("hypnomix.app.daw.find_engine", return_value=None):
                with mock.patch.object(Path, "is_dir", _fake_is_dir):
                    self.assertFalse(DK.sfizz_available())

    def test_dsp_read_and_cli_report_permission_denied_instead_of_bad_audio(self):
        import os, sys, numpy as np, soundfile as sf
        from hypnomix.core import dsp
        from hypnomix import cli
        with tempfile.TemporaryDirectory(prefix="hypnomix-perm-") as td:
            wav = Path(td) / "mix.wav"
            sf.write(str(wav), np.zeros((4410, 2), dtype=np.float32), 44100)
            if sys.platform != "win32" and os.geteuid() != 0:
                os.chmod(wav, 0o000)
                try:
                    with self.assertRaises(dsp.AudioReadError) as ctx:
                        dsp.read(wav)
                    self.assertIn("permission denied", str(ctx.exception).lower())
                    self.assertNotIn("not an audio file", str(ctx.exception).lower())
                    try:
                        sf.read(str(wav))
                    except Exception as e:
                        msg = cli._audio_read_message(e)
                        self.assertIn("permission denied", (msg or "").lower())
                        self.assertNotIn("not an audio file", (msg or "").lower())
                finally:
                    os.chmod(wav, 0o644)

    def test_fix_ardour_loads_song_chroma_once_and_survives_unreadable_ref(self):
        from hypnomix.workflow import fix_ardour as FA
        log = []
        with tempfile.TemporaryDirectory(prefix="hypnomix-ref-") as td:
            fake_ref = Path(td) / "ref.wav"
            fake_ref.write_bytes(b"RIFF")
            with mock.patch("hypnomix.studio.chords.chroma", side_effect=RuntimeError("permission denied")) as m_ch:
                ch = FA._load_song_chroma({"ref": str(fake_ref)}, log)
                self.assertIsNone(ch)
                self.assertEqual(m_ch.call_count, 1)
                self.assertTrue(any("without chord check" in line for line in log))

    def test_mac_info_plist_declares_desktop_and_documents_usage(self):
        repo = Path(__file__).resolve().parents[1]
        for rel in ("macapp/build.sh", "packaging/mac/build_dmg.sh"):
            txt = (repo / rel).read_text(encoding="utf-8")
            self.assertIn("NSDesktopFolderUsageDescription", txt, rel)
            self.assertIn("NSDocumentsFolderUsageDescription", txt, rel)
        swift_txt = (repo / "macapp" / "Hypnomix.swift").read_text(encoding="utf-8")
        self.assertIn("NSTemporaryDirectory()", swift_txt)

    def test_mpe_stem_autodiscovery_and_numbered_export_matching(self):
        import numpy as np
        import soundfile as sf
        from hypnomix.project import als2ardour as A2A

        with tempfile.TemporaryDirectory(prefix="hypnomix-mpe-stem-") as td:
            root = Path(td)
            als_path = root / "Demo Song.als"
            als_path.write_bytes(b"")
            ref_dir = root / "import-reference"
            ref_dir.mkdir()
            stem_wav = ref_dir / "Demo Song ref 2-Equator2.wav"
            sf.write(str(stem_wav), np.zeros((4800, 2), dtype=np.float32), 48000)

            song = {"path": als_path, "tracks": [], "bpm": 106.0, "tempo": [], "meter": (4, 4)}
            w = A2A.Writer(song, root / "out", 48000, lambda *a: None, dry_midi_stems=False)

            # Matches both "2-Equator2" and unnumbered "Equator2" against "Demo Song ref 2-Equator2.wav"
            hit_num, why_num = w._match_stem_in_dir(ref_dir, "2-Equator2")
            hit_plain, why_plain = w._match_stem_in_dir(ref_dir, "Equator2")
            self.assertEqual(hit_num, stem_wav)
            self.assertIsNone(why_num)
            self.assertEqual(hit_plain, stem_wav)
            self.assertIsNone(why_plain)

            # add_mpe_extras auto-discovers stem even when dry_midi_stems=False and --stems is None
            tr = dict(
                A2A.mixer(None, "Equator2"),
                kind="midi", live_id="tr-2", group=None, colour=0, devices=[], el=None,
                delay=None, output=None, clips=[], take_lanes=0, session_clips=0,
                return_index=None, sends=[], regions=0, notes=4,
            )
            tracks = [tr]
            with mock.patch.object(w, "has_mpe", return_value=True):
                w.add_mpe_extras(tracks)
            self.assertEqual(len(tracks), 2)
            self.assertEqual(tracks[1]["kind"], "audio")
            self.assertEqual(tracks[1]["_stem_path"], stem_wav)
            self.assertTrue(tr["muted"])

    def test_all_midi_tracks_always_get_unmuted_stem_and_muted_midi_by_default(self):
        import numpy as np
        import soundfile as sf
        from hypnomix.project import als2ardour as A2A

        with tempfile.TemporaryDirectory(prefix="hypnomix-all-midi-stems-") as td:
            root = Path(td)
            als_path = root / "Demo Song.als"
            als_path.write_bytes(b"")
            song = {"path": als_path, "tracks": [], "bpm": 106.0, "tempo": [], "meter": (4, 4)}
            w = A2A.Writer(song, root / "out", 48000, lambda *a: None, dry_midi_stems=True)
            tmp_stems = root / "tmp_stems"
            tmp_stems.mkdir()

            # 1) Live VST3/AU instrument track with NO external stem -> still renders a stem, stem ON, MIDI muted
            tr_inst = dict(
                A2A.mixer(None, "2-Equator2"),
                kind="midi", ardour_name="2-Equator2", live_id="tr-2", group=None, colour=0,
                devices=[], plans=[], device_entries=[], el=None, delay=None, output=None,
                clips=[], take_lanes=0, session_clips=0, return_index=None, sends=[],
                regions=0, notes=4, _inst=True,
            )
            # 2) Drum track with external stem -> stem ON, MIDI muted
            drum_wav = root / "drum_stem.wav"
            sf.write(str(drum_wav), np.zeros((4800, 2), dtype=np.float32), 48000)
            tr_drum = dict(
                A2A.mixer(None, "1-Fly Situation Kit"),
                kind="midi", ardour_name="1-Fly Situation Kit", live_id="tr-1", group=None, colour=0,
                devices=[], plans=[], device_entries=[], el=None, delay=None, output=None,
                clips=[], take_lanes=0, session_clips=0, return_index=None, sends=[],
                regions=0, notes=4,
            )
            tracks = [tr_drum, tr_inst]
            used = {"1-Fly Situation Kit", "2-Equator2"}

            def fake_find(tr):
                if tr["name"] == "1-Fly Situation Kit":
                    return (drum_wav, True, None)
                return (None, False, "no export")

            def fake_render(tr, d):
                p = Path(d) / (tr["name"] + "_rendered.wav")
                sf.write(str(p), np.zeros((4800, 2), dtype=np.float32), 48000)
                return p

            with mock.patch.object(w, "find_track_stem", side_effect=fake_find), \
                 mock.patch.object(w, "_render_dry_midi_track_wav", side_effect=fake_render):
                w._insert_dry_midi_stem_tracks(tracks, used, tmp_stems)

            by_name = {t["name"]: t for t in tracks}
            self.assertIn("1-Fly Situation Kit (Stem)", by_name)
            self.assertIn("2-Equator2 (Stem)", by_name)
            # Stems ON (unmuted), MIDI tracks OFF (muted)
            self.assertFalse(by_name["1-Fly Situation Kit (Stem)"]["muted"])
            self.assertTrue(by_name["1-Fly Situation Kit"]["muted"])
            self.assertFalse(by_name["2-Equator2 (Stem)"]["muted"])
            self.assertTrue(by_name["2-Equator2"]["muted"])


if __name__ == "__main__":
    unittest.main()
