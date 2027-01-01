"""Unit tests for PhaseIt v1.0 beat-grid decoder & Producer Style-DNA analyzer."""
from __future__ import annotations

import gzip
import json
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np

from hypnomix.session.phaseit_grid import decode_phase_oscillators, phaseit_available
from hypnomix.session.style_dna import render_markdown, scan_projects


class TestPhaseItGrid(unittest.TestCase):
    def test_4_4_120_bpm_synthetic_oscillators(self):
        fps = 50.0
        t = np.arange(0.0, 10.0, 1.0 / fps)
        # 120 BPM = 2 beats/sec; 4/4 = 0.5 bars/sec
        z1 = np.exp(1j * 2.0 * math.pi * 2.0 * t)
        z_bar = np.exp(1j * 2.0 * math.pi * 0.5 * t)
        logits = np.zeros((t.size, 7), dtype=np.float32)
        logits[:, 2] = 6.0  # index 2 -> meter 4
        grid = decode_phase_oscillators(z1, z_bar, logits, fps=fps)
        self.assertEqual(grid.meter, 4)
        self.assertAlmostEqual(grid.bpm_median, 120.0, delta=0.5)
        self.assertGreaterEqual(len(grid.beats), 18)
        self.assertGreaterEqual(len(grid.downbeats), 4)

    def test_5_4_odd_meter_110_bpm(self):
        fps = 50.0
        t = np.arange(0.0, 12.0, 1.0 / fps)
        beat_hz = 110.0 / 60.0
        bar_hz = beat_hz / 5.0
        z1 = np.exp(1j * 2.0 * math.pi * beat_hz * t)
        z_bar = np.exp(1j * 2.0 * math.pi * bar_hz * t)
        logits = np.zeros((t.size, 7), dtype=np.float32)
        logits[:, 3] = 6.0  # index 3 -> meter 5
        grid = decode_phase_oscillators(z1, z_bar, logits, fps=fps)
        self.assertEqual(grid.meter, 5)
        self.assertAlmostEqual(grid.bpm_median, 110.0, delta=0.6)
        self.assertTrue(all(abs(b - 110.0) < 2.0 for b in grid.bar_bpms))

    def test_available_check_is_offline_safe(self):
        st = phaseit_available()
        self.assertEqual(st["license"], "Apache-2.0")
        self.assertIn("model_path", st)


class TestStyleDNA(unittest.TestCase):
    def test_scan_mixed_daw_projects(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # 1. REAPER .rpp
            (root / "track1.rpp").write_text(
                'TEMPO 138.0 4 4\n'
                'MARKER 1 0.0 "Intro" 0\n'
                'MARKER 2 32.0 "Drop" 0\n'
                '<TRACK\n  <VST "VST3: Pro-Q 3" proq3.vst3>\n>\n'
                '<TRACK\n  <VST "VST3: Serum" serum.vst3>\n>\n',
                encoding="utf-8",
            )
            # 2. Ableton .als (gzipped XML)
            als_xml = (
                b'<Ableton><LiveSet><MasterTrack><DeviceChain><Mixer><Tempo>'
                b'<Manual Value="140"/></Tempo></Mixer></DeviceChain></MasterTrack>'
                b'<Tracks><AudioTrack/><MidiTrack/><MidiTrack/></Tracks>'
                b'<VstPluginInfo><PlugName Value="Serum"/></VstPluginInfo>'
                b'<Locators><Locator><Name Value="Breakdown"/></Locator></Locators>'
                b'</LiveSet></Ableton>'
            )
            with gzip.open(root / "track2.als", "wb") as gz:
                gz.write(als_xml)
            # 3. HypnoMix .hypnomix JSON
            (root / "track3.hypnomix").write_text(
                json.dumps({
                    "bpm": 136,
                    "meter": "4/4",
                    "key": "F# minor",
                    "tracks": [
                        {"name": "Kick", "plugins": ["Pro-Q 3"]},
                        {"name": "Lead", "plugins": ["Serum", "ValhallaVintageVerb"]},
                    ],
                    "sections": ["Intro", "Drop"],
                }),
                encoding="utf-8",
            )

            rep = scan_projects(root)
            self.assertEqual(rep.projects_scanned, 3)
            self.assertEqual(rep.bpm_median, 138.0)
            self.assertEqual(rep.top_plugins[0], ("Serum", 3))
            self.assertEqual(rep.top_keys[0], ("F# minor", 1))
            md = render_markdown(rep)
            self.assertIn("Producer Style-DNA Report", md)
            self.assertIn("Serum (3)", md)


if __name__ == "__main__":
    unittest.main()
