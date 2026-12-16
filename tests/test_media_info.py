"""tools.media_info(): reads duration, sample rate and picture size with ffprobe, or from `ffmpeg -i` when the
installed app's bin has ffmpeg only (no ffprobe), as on a Mac without Homebrew."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.core import tools

FF = shutil.which("ffmpeg")


@unittest.skipUnless(FF, "needs ffmpeg")
class MediaInfo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.wav, cls.png = d / "tone.wav", d / "cover.png"
        subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2.5:sample_rate=48000",
                        str(cls.wav)], check=True)
        subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=320x240", "-frames:v", "1",
                        str(cls.png)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _which_for(self, how):
        real_which = shutil.which
        if how == "ffprobe":
            return real_which
        if how == "ffmpeg only":
            return lambda name, *a, **kw: None if name == "ffprobe" else real_which(name, *a, **kw)
        return lambda name, *a, **kw: None

    def _both(self):
        yield "ffprobe"
        yield "ffmpeg only"

    def test_audio(self):
        for how in self._both():
            if how == "ffprobe" and not shutil.which("ffprobe"):
                continue
            with self.subTest(how), mock.patch.object(tools.shutil, "which", side_effect=self._which_for(how)):
                info = tools.media_info(self.wav)
                self.assertAlmostEqual(info["duration"], 2.5, delta=0.05)
                self.assertEqual(info["sample_rate"], 48000)
                self.assertIsNone(info["video"])

    def test_image(self):
        for how in self._both():
            if how == "ffprobe" and not shutil.which("ffprobe"):
                continue
            with self.subTest(how), mock.patch.object(tools.shutil, "which", side_effect=self._which_for(how)):
                codec, w, h = tools.media_info(self.png)["video"]
                self.assertEqual((codec, w, h), ("png", 320, 240))

    def test_unreadable(self):
        with mock.patch.object(tools.shutil, "which", side_effect=self._which_for("ffmpeg only")):
            bad = Path(self.tmp.name) / "not-media.wav"
            bad.write_text("hello", encoding="utf-8")
            self.assertEqual(tools.media_info(bad), dict(duration=None, sample_rate=None, video=None))

    def test_no_ffmpeg_at_all(self):
        with mock.patch.object(tools.shutil, "which", side_effect=self._which_for("none")):
            self.assertEqual(tools.media_info(self.wav), dict(duration=None, sample_rate=None, video=None))


if __name__ == "__main__":
    unittest.main()
