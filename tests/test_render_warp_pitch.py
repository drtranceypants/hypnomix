"""Renders of clips with several warp markers never change pitch silently: looped clips, no Rubber Band, and a failing
Rubber Band read all keep 440 Hz; the last-resort varying-speed read says so; the whole-file stretch cache is bounded."""
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.session import render as R

SR, SPB, F0 = 22050, 0.5, 440.0
# (source seconds, clip beats): stretch ratios 2.0, 1.33, 2.0, 0.8 between the markers
MARKERS = [(0.0, 0.0), (1.0, 4.0), (2.5, 8.0), (3.5, 12.0), (6.0, 16.0)]


def _clip(markers, loop=None):
    c = ET.Element("AudioClip")
    for tag, val in (("IsWarped", "true"), ("SampleVolume", "1")):
        ET.SubElement(c, tag).set("Value", val)
    wm = ET.SubElement(c, "WarpMarkers")
    for sec, beat in markers:
        w = ET.SubElement(wm, "WarpMarker")
        w.set("SecTime", str(sec))
        w.set("BeatTime", str(beat))
    return c


def _cents(x, lo, hi):
    seg = x[int(lo * SR):int(hi * SR)] * np.hanning(int(hi * SR) - int(lo * SR))
    n = 1 << 18
    mag = np.abs(np.fft.rfft(seg, n))
    i = int(np.argmax(mag))
    a, b, c = np.log(mag[i - 1] + 1e-12), np.log(mag[i] + 1e-12), np.log(mag[i + 1] + 1e-12)
    f = (i + 0.5 * (a - c) / (a - 2 * b + c)) * SR / n
    return 1200 * np.log2(f / F0)


class WarpPitch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.mkdtemp()
        cls.src = str(Path(cls.td) / "sine.wav")
        t = np.arange(int(6 * SR)) / SR
        sf.write(cls.src, (0.5 * np.sin(2 * np.pi * F0 * t)).astype(np.float32), SR, subtype="FLOAT")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.td, ignore_errors=True)

    def render(self, loop=False, warn=None):
        e = 20.0 if loop else 16.0
        out = R.clip_audio(_clip(MARKERS), self.src, SPB, SR, 0, warn, 0.0, e, 0.0, 12.0 if loop else 16.0, 0.0, loop)
        self.assertEqual(len(out), int(e * SPB * SR))
        return out

    def check(self, out):
        for lo in (0.5, 2.5, 4.5, 6.5, 8.5)[:int(len(out) / SR / 2)]:        # the middle of each 2 s stretch
            self.assertLess(abs(_cents(out, lo, lo + 1.0)), 15, f"segment at {lo} s")

    @unittest.skipUnless(shutil.which("rubberband"), "rubberband not installed")
    def test_a_rubber_band_no_loop(self):
        self.check(self.render())

    @unittest.skipUnless(shutil.which("rubberband"), "rubberband not installed")
    def test_b_looped(self):
        self.check(self.render(loop=True))

    def test_b2_looped_without_rubber_band(self):
        with mock.patch.object(R, "_HAVE_RB", [False]):
            self.check(self.render(loop=True))

    def test_c_no_rubber_band(self):
        with mock.patch.object(R, "_HAVE_RB", [False]):
            self.check(self.render())

    @unittest.skipUnless(shutil.which("rubberband"), "rubberband not installed")
    def test_d_timemap_read_raises(self):
        warn = []
        with mock.patch.object(R.subprocess, "run", side_effect=OSError("boom")):
            out = self.render(warn=warn)
        self.check(out)
        self.assertTrue(any("sine.wav" in w and "pitch" in w for w in warn), warn)

    def test_last_resort_warns(self):
        warn = []
        with mock.patch.object(R, "_HAVE_RB", [False]), \
                mock.patch.object(R, "_vocoder_read", side_effect=ValueError("no")):
            self.render(warn=warn)
        self.assertTrue(any("sine.wav" in w and "pitch" in w for w in warn), warn)


class StretchCache(unittest.TestCase):
    def test_bounded_and_least_recently_used(self):
        with mock.patch.object(R, "_STRETCH_MAX_BYTES", 8000), mock.patch.object(R, "_STRETCH", R.collections.OrderedDict()), \
                mock.patch.object(R, "_STRETCH_BYTES", [0]):
            for i in range(10):
                R._stretch_put(("f", i), np.zeros(250))           # 2000 bytes each
                if i == 3:
                    R._STRETCH.move_to_end(("f", 0))
                self.assertLessEqual(R._STRETCH_BYTES[0], 8000)
            self.assertEqual(R._STRETCH_BYTES[0], sum(a.nbytes for a in R._STRETCH.values()))
            self.assertNotIn(("f", 1), R._STRETCH)
            self.assertIn(("f", 9), R._STRETCH)


if __name__ == "__main__":
    unittest.main()
