"""Tests for hypnomix.project.als_inventory (read-only .als device inventory)."""
import gzip
import hashlib
import io
import json
import struct
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from hypnomix.project import als_inventory as INV


def _fourcc_int(code):
    return struct.unpack(">I", code.encode("mac_roman"))[0]


def _make_sample_als(path):
    """Build a synthetic gzipped .als covering stock, rack, VST3, AU, VST2, M4L, and Main."""
    vst3_proc_bytes = b"\xde\xad\xbe\xef\x01\x02\x03\x04"
    au_buf_bytes = b"opaque-au-state-bytes-123456"
    vst2_chunk_bytes = b"opaque-vst2-chunk-999"

    au_type = _fourcc_int("aufx")
    au_sub = _fourcc_int("dcmp")
    au_mfr = _fourcc_int("Demo")

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Ableton MajorVersion="5" MinorVersion="12.0_12049" Creator="Ableton Live 12.0">
  <LiveSet>
    <Tracks>
      <AudioTrack Id="1">
        <Name><EffectiveName Value="Lead"/></Name>
        <AutomationEnvelopes>
          <Envelopes>
            <AutomationEnvelope Id="0">
              <EnvelopeTarget><PointeeId Value="101"/></EnvelopeTarget>
              <Automation>
                <Events>
                  <FloatEvent Id="0" Time="0" Value="250.0"/>
                  <FloatEvent Id="1" Time="4" Value="800.0"/>
                </Events>
              </Automation>
            </AutomationEnvelope>
            <AutomationEnvelope Id="1">
              <EnvelopeTarget><PointeeId Value="301"/></EnvelopeTarget>
              <Automation>
                <Events>
                  <FloatEvent Id="0" Time="0" Value="0.25"/>
                  <FloatEvent Id="1" Time="8" Value="0.75"/>
                </Events>
              </Automation>
            </AutomationEnvelope>
          </Envelopes>
        </AutomationEnvelopes>
        <DeviceChain>
          <DeviceChain>
            <Devices>
              <Eq8 Id="10">
                <On><Manual Value="true"/></On>
                <GlobalGain><Manual Value="-1.5"/><AutomationTarget Id="100"/></GlobalGain>
                <Bands.0>
                  <ParameterA>
                    <IsOn><Manual Value="true"/></IsOn>
                    <Freq><Manual Value="250.0"/><AutomationTarget Id="101"/></Freq>
                    <Gain><Manual Value="3.0"/><AutomationTarget Id="102"/></Gain>
                  </ParameterA>
                </Bands.0>
              </Eq8>
              <GlueCompressor Id="11">
                <On><Manual Value="false"/></On>
                <Threshold><Manual Value="-14.0"/><AutomationTarget Id="110"/></Threshold>
                <Makeup><Manual Value="2.0"/><AutomationTarget Id="111"/></Makeup>
              </GlueCompressor>
              <AudioEffectGroupDevice Id="12">
                <On><Manual Value="true"/></On>
                <UserName Value="Tone Rack"/>
                <MacroDisplayNames.0 Value="Drive"/>
                <MacroDisplayNames.1 Value="Space"/>
                <MacroControls.0><Manual Value="64.0"/><AutomationTarget Id="200"/></MacroControls.0>
                <MacroControls.1><Manual Value="32.0"/><AutomationTarget Id="201"/></MacroControls.1>
                <Branches>
                  <AudioEffectBranch Id="0">
                    <Name Value="Dry"/>
                    <DeviceChain>
                      <AudioToAudioDeviceChain>
                        <Devices>
                          <StereoGain Id="20">
                            <On><Manual Value="true"/></On>
                            <Gain>
                              <Manual Value="0.0"/>
                              <AutomationTarget Id="210"/>
                              <MappedToMacro Value="0"/>
                              <MidiControllerRange><Min Value="-6.0"/><Max Value="6.0"/></MidiControllerRange>
                            </Gain>
                          </StereoGain>
                        </Devices>
                      </AudioToAudioDeviceChain>
                    </DeviceChain>
                  </AudioEffectBranch>
                  <AudioEffectBranch Id="1">
                    <Name Value="Wet"/>
                    <DeviceChain>
                      <AudioToAudioDeviceChain>
                        <Devices>
                          <Reverb Id="21">
                            <On><Manual Value="true"/></On>
                            <DryWet>
                              <Manual Value="0.5"/>
                              <AutomationTarget Id="211"/>
                              <MacroMapping><MacroIndex Value="1"/><Min Value="0.0"/><Max Value="1.0"/></MacroMapping>
                            </DryWet>
                          </Reverb>
                        </Devices>
                      </AudioToAudioDeviceChain>
                    </DeviceChain>
                  </AudioEffectBranch>
                </Branches>
              </AudioEffectGroupDevice>
            </Devices>
          </DeviceChain>
        </DeviceChain>
      </AudioTrack>
      <MidiTrack Id="2">
        <Name><EffectiveName Value="Synth"/></Name>
        <DeviceChain>
          <DeviceChain>
            <Devices>
              <PluginDevice Id="30">
                <On><Manual Value="true"/></On>
                <PluginDesc>
                  <Vst3PluginInfo>
                    <Name Value="Demo Comp"/>
                    <Vendor Value="Demo"/>
                    <Uid>
                      <Fields.0 Value="305419896"/>
                      <Fields.1 Value="2596069104"/>
                      <Fields.2 Value="4275878552"/>
                      <Fields.3 Value="19088743"/>
                    </Uid>
                    <Preset>
                      <Vst3Preset>
                        <ProcessorState>{vst3_proc_bytes.hex()}</ProcessorState>
                      </Vst3Preset>
                    </Preset>
                  </Vst3PluginInfo>
                </PluginDesc>
                <ParameterList>
                  <PluginFloatParameter Id="0">
                    <ParameterName Value="Threshold"/>
                    <ParameterValue><Manual Value="0.4"/><AutomationTarget Id="301"/></ParameterValue>
                  </PluginFloatParameter>
                  <PluginFloatParameter Id="1">
                    <ParameterName Value="Ratio"/>
                    <ParameterValue><Manual Value="0.7"/><AutomationTarget Id="302"/></ParameterValue>
                  </PluginFloatParameter>
                  <PluginFloatParameter Id="2">
                    <ParameterName Value="UnsetParam"/>
                    <ParameterValue><Manual Value="-1e+30"/></ParameterValue>
                  </PluginFloatParameter>
                </ParameterList>
              </PluginDevice>
              <AuPluginDevice Id="31">
                <On><Manual Value="true"/></On>
                <PluginDesc>
                  <AuPluginInfo>
                    <Name Value="Demo AU"/>
                    <Manufacturer Value="Demo"/>
                    <ComponentType Value="{au_type}"/>
                    <ComponentSubType Value="{au_sub}"/>
                    <ComponentManufacturer Value="{au_mfr}"/>
                    <Preset>
                      <AuPreset>
                        <Buffer>{au_buf_bytes.hex()}</Buffer>
                      </AuPreset>
                    </Preset>
                  </AuPluginInfo>
                </PluginDesc>
              </AuPluginDevice>
              <PluginDevice Id="32">
                <On><Manual Value="true"/></On>
                <PluginDesc>
                  <VstPluginInfo>
                    <PlugName Value="Demo VST2"/>
                    <Vendor Value="Demo"/>
                    <Preset>
                      <VstPreset>
                        <Buffer>{vst2_chunk_bytes.hex()}</Buffer>
                      </VstPreset>
                    </Preset>
                  </VstPluginInfo>
                </PluginDesc>
              </PluginDevice>
              <MxDeviceAudioEffect Id="33">
                <On><Manual Value="true"/></On>
                <PatchSlot>
                  <Value>
                    <PatchRef>
                      <Path Value="Devices/DemoUtility.amxd"/>
                    </PatchRef>
                  </Value>
                </PatchSlot>
                <Mix><Manual Value="0.8"/><AutomationTarget Id="330"/></Mix>
              </MxDeviceAudioEffect>
            </Devices>
          </DeviceChain>
        </DeviceChain>
      </MidiTrack>
    </Tracks>
    <MainTrack>
      <DeviceChain>
        <DeviceChain>
          <Devices>
            <Limiter Id="40">
              <On><Manual Value="true"/></On>
              <Ceiling><Manual Value="-1.0"/><AutomationTarget Id="400"/></Ceiling>
            </Limiter>
          </Devices>
        </DeviceChain>
      </DeviceChain>
    </MainTrack>
  </LiveSet>
</Ableton>
"""
    with gzip.open(path, "wb") as fh:
        fh.write(xml.encode("utf-8"))
    return {
        "vst3_proc": vst3_proc_bytes,
        "au_buf": au_buf_bytes,
        "vst2_chunk": vst2_chunk_bytes,
    }


class TestAlsInventory(unittest.TestCase):
    def test_full_inventory_schema_and_values(self):
        with tempfile.TemporaryDirectory() as td:
            als = Path(td) / "demo.als"
            blobs = _make_sample_als(als)
            inv = INV.inventory_set(als)

            # Tracks: Lead (audio), Synth (midi), Main (main)
            self.assertEqual([t["name"] for t in inv["tracks"]], ["Lead", "Synth", "Main"])
            self.assertEqual([t["kind"] for t in inv["tracks"]], ["audio", "midi", "main"])

            # Lead track devices: EQ Eight, Glue Compressor, Tone Rack
            lead_devs = inv["tracks"][0]["devices"]
            self.assertEqual([d["class"] for d in lead_devs], ["Eq8", "GlueCompressor", "AudioEffectGroupDevice"])

            eq = lead_devs[0]
            self.assertEqual(eq["kind"], "stock")
            self.assertEqual(eq["name"], "EQ Eight")
            self.assertTrue(eq["on"])
            eq_params = {p["name"]: p for p in eq["params"]}
            self.assertEqual(eq_params["GlobalGain"]["value"], -1.5)
            self.assertFalse(eq_params["GlobalGain"]["automated"])
            self.assertEqual(eq_params["Bands.0.ParameterA.Freq"]["value"], 250.0)
            self.assertTrue(eq_params["Bands.0.ParameterA.Freq"]["automated"])
            self.assertEqual(eq_params["Bands.0.ParameterA.Freq"]["target_id"], "101")

            glue = lead_devs[1]
            self.assertFalse(glue["on"])
            self.assertEqual(glue["name"], "Glue Compressor")

            # Rack recursion and macros
            rack = lead_devs[2]
            self.assertEqual(rack["kind"], "rack")
            self.assertEqual(rack["name"], "Tone Rack")
            self.assertEqual(len(rack["chains"]), 2)
            self.assertEqual([c["name"] for c in rack["chains"]], ["Dry", "Wet"])
            self.assertEqual(rack["chains"][0]["devices"][0]["name"], "Utility")
            self.assertEqual(rack["chains"][1]["devices"][0]["name"], "Reverb")
            self.assertEqual(len(rack["macros"]), 16)
            self.assertEqual(rack["macros"][0]["name"], "Drive")
            self.assertEqual(rack["macros"][0]["value"], 64.0)
            self.assertEqual(rack["macros"][0]["mappings"][0]["device"], "Utility")
            self.assertEqual(rack["macros"][0]["mappings"][0]["param"], "Gain")
            self.assertEqual(rack["macros"][1]["name"], "Space")
            self.assertEqual(rack["macros"][1]["value"], 32.0)
            self.assertEqual(rack["macros"][1]["mappings"][0]["device"], "Reverb")
            self.assertEqual(rack["macros"][1]["mappings"][0]["param"], "DryWet")

            # Synth track: VST3, AU, VST2, M4L
            synth_devs = inv["tracks"][1]["devices"]
            vst3, au, vst2, m4l = synth_devs

            self.assertEqual(vst3["kind"], "plugin")
            self.assertEqual(vst3["plugin"]["format"], "VST3")
            self.assertEqual(vst3["plugin"]["name"], "Demo Comp")
            self.assertEqual(vst3["plugin"]["vendor"], "Demo")
            self.assertEqual(vst3["plugin"]["vst3_class_id"], "123456789ABCDEF0FEDCBA9801234567")
            self.assertEqual(len(vst3["plugin"]["params"]), 2)
            self.assertEqual(vst3["plugin"]["params"][0]["name"], "Threshold")
            self.assertAlmostEqual(vst3["plugin"]["params"][0]["value"], 0.4)
            self.assertEqual(vst3["plugin"]["state"], {
                "readable": False,
                "bytes": len(blobs["vst3_proc"]),
                "sha256": hashlib.sha256(blobs["vst3_proc"]).hexdigest(),
            })

            self.assertEqual(au["kind"], "plugin")
            self.assertEqual(au["plugin"]["format"], "AU")
            self.assertEqual(au["plugin"]["au"], {"type": "aufx", "subtype": "dcmp", "manufacturer": "Demo"})
            self.assertEqual(au["plugin"]["params"], [])
            self.assertEqual(au["plugin"]["state"], {
                "readable": False,
                "bytes": len(blobs["au_buf"]),
                "sha256": hashlib.sha256(blobs["au_buf"]).hexdigest(),
            })

            self.assertEqual(vst2["kind"], "plugin")
            self.assertEqual(vst2["plugin"]["format"], "VST2")
            self.assertEqual(vst2["plugin"]["name"], "Demo VST2")
            self.assertEqual(vst2["plugin"]["state"], {
                "readable": False,
                "bytes": len(blobs["vst2_chunk"]),
                "sha256": hashlib.sha256(blobs["vst2_chunk"]).hexdigest(),
            })

            self.assertEqual(m4l["kind"], "m4l")
            self.assertEqual(m4l["name"], "DemoUtility")
            self.assertEqual(m4l["patch_file"], "Devices/DemoUtility.amxd")
            self.assertEqual(m4l["params"][0]["name"], "Mix")
            self.assertAlmostEqual(m4l["params"][0]["value"], 0.8)

            # JSON round-trip
            roundtrip = json.loads(json.dumps(inv))
            self.assertEqual(roundtrip, inv)

            # Markdown counts
            md = INV.format_markdown(inv, title="demo.als")
            self.assertIn("Stock carried today: 2", md)        # Eq8, GlueCompressor
            self.assertIn("Stock not carried: 3", md)          # Utility, Reverb (in rack), Limiter (Main)
            self.assertIn("Plug-ins with readable params: 1", md)
            self.assertIn("Opaque plug-ins: 2", md)

    def test_cli_json_and_md_outputs(self):
        with tempfile.TemporaryDirectory() as td:
            als = Path(td) / "demo.als"
            _make_sample_als(als)
            j_out = Path(td) / "inv.json"
            m_out = Path(td) / "inv.md"
            INV.main([str(als), "--json", str(j_out), "--md", str(m_out)])
            data = json.loads(j_out.read_text(encoding="utf-8"))
            self.assertEqual(len(data["tracks"]), 3)
            md = m_out.read_text(encoding="utf-8")
            self.assertIn("## Lead (audio)", md)
            self.assertIn("## Summary counts", md)

    def test_cli_broken_input_exits_2(self):
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "missing.als"
            err = io.StringIO()
            with redirect_stderr(err), self.assertRaises(SystemExit) as cm:
                INV.main([str(missing)])
            self.assertEqual(cm.exception.code, 2)
            self.assertTrue(err.getvalue().strip())

            bad = Path(td) / "bad.als"
            bad.write_text("not xml at all", encoding="utf-8")
            err2 = io.StringIO()
            with redirect_stderr(err2), self.assertRaises(SystemExit) as cm2:
                INV.main([str(bad)])
            self.assertEqual(cm2.exception.code, 2)
            self.assertTrue(err2.getvalue().strip())

    def test_damaged_values_and_bad_outputs_are_refused_not_crashed(self):
        with tempfile.TemporaryDirectory() as td:
            als = Path(td) / "odd.als"
            als.write_text('<?xml version="1.0"?><Ableton><LiveSet><Tracks><AudioTrack><DeviceChain><DeviceChain>'
                           '<Devices><PluginDevice><PluginDesc><Vst3PluginInfo><Name Value="Demo Comp"/>'
                           '<Uid><Fields.0 Value="abc"/></Uid></Vst3PluginInfo></PluginDesc></PluginDevice>'
                           '</Devices></DeviceChain></DeviceChain></AudioTrack></Tracks></LiveSet></Ableton>',
                           encoding="utf-8")
            inv = INV.inventory_set(als)
            plug = inv["tracks"][0]["devices"][0]["plugin"]
            self.assertIsNone(plug["vst3_class_id"])         # a damaged Uid: no class id, never a guessed one
            for out in (str(als), td):                        # the set itself, or a folder: one sentence, exit 2
                err = io.StringIO()
                with redirect_stderr(err), self.assertRaises(SystemExit) as cm:
                    INV.main([str(als), "--json", out])
                self.assertEqual(cm.exception.code, 2)
                self.assertTrue(err.getvalue().strip())
            self.assertIn("Demo Comp", als.read_text(encoding="utf-8"))   # the set was not written over


if __name__ == "__main__":
    unittest.main()
