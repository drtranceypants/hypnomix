"""Tests for P0 Ableton (.als) importer fixes:
1. JUCEPrivateData trailer in _vst3_state_from_au_raw() (e.g. Equator2 AU->VST3 fallback)
2. FilePresetRef .aupreset fallback when <AuPreset><Buffer /> is empty (e.g. Ozone 12, Nectar 5)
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
        with tempfile.TemporaryDirectory() as td:
            preset_file = Path(td) / "Default.aupreset"
            preset_bytes = plistlib.dumps({"name": "Ozone 12 Test", "type": 1635083896, "data": b"abc123"}, fmt=plistlib.FMT_XML)
            preset_file.write_bytes(preset_bytes)

            xml = f"""
<AuPluginDevice>
  <On><Manual Value="true"/></On>
  <PluginDesc>
    <AuPluginInfo>
      <Name Value="Ozone 12"/>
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
            with mock.patch.object(AP, "au_installed", return_value="/Library/Audio/Plug-Ins/Components/Ozone12.component"), \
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
        self.assertIn("ACE Delay", names)
        self.assertNotIn("Hypnomix Limiter", names)
        ace_delay = next(p for p in plans if p.name == "ACE Delay")
        self.assertLessEqual(ace_delay.values.get("Output Gain", 0.0), 0.0)


if __name__ == "__main__":
    unittest.main()
