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
        cls.ffonly = d / "bin"                    # a PATH with ffmpeg and no ffprobe
        cls.ffonly.mkdir()
        ff_dest = cls.ffonly / ("ffmpeg" + Path(FF).suffix)
        try:
            os.symlink(FF, ff_dest)
        except OSError:
            shutil.copy2(FF, ff_dest)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _both(self):
        yield "ffprobe", os.environ.get("PATH", "")
        yield "ffmpeg only", str(self.ffonly)

    def test_audio(self):
        for how, path in self._both():
            if how == "ffprobe" and not shutil.which("ffprobe"):
                continue
            with self.subTest(how), mock.patch.dict(os.environ, {"PATH": path}):
                info = tools.media_info(self.wav)
                self.assertAlmostEqual(info["duration"], 2.5, delta=0.05)
                self.assertEqual(info["sample_rate"], 48000)
                self.assertIsNone(info["video"])

    def test_image(self):
        for how, path in self._both():
            if how == "ffprobe" and not shutil.which("ffprobe"):
                continue
            with self.subTest(how), mock.patch.dict(os.environ, {"PATH": path}):
                codec, w, h = tools.media_info(self.png)["video"]
                self.assertEqual((codec, w, h), ("png", 320, 240))

    def test_unreadable(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.ffonly)}):
            bad = Path(self.tmp.name) / "not-media.wav"
            bad.write_text("hello", encoding="utf-8")
            self.assertEqual(tools.media_info(bad), dict(duration=None, sample_rate=None, video=None))

    def test_no_ffmpeg_at_all(self):
        with mock.patch.dict(os.environ, {"PATH": str(Path(self.tmp.name) / "nothing")}):
            self.assertEqual(tools.media_info(self.wav), dict(duration=None, sample_rate=None, video=None))


if __name__ == "__main__":
    unittest.main()
