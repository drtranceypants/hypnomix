"""`hypnomix project --render`: each stem is the project's length (no padding) and says mono."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.project import model as PM
from hypnomix.project import show

SR = 44100


class RenderLength(unittest.TestCase):
    def test_a_stem_is_the_projects_length_and_the_output_says_mono(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as tmp:
            src = Path(tmp) / "src.wav"
            sf.write(str(src), np.full((8 * SR, 2), 0.25), SR, subtype="FLOAT")      # 8.0 s of stereo
            clip = PM.Clip("Demo", 0.0, 8.0, takes=[PM.Take("Demo", path=src)])
            track = PM.Track("Drums", 0, clips=[clip])
            proj = PM.Project(Path(tmp) / "Demo.ardour", "ardour", tracks=[track])
            out = Path(tmp) / "stems"
            buf = io.StringIO()
            with mock.patch.object(show.PJ, "load", return_value=proj), \
                    mock.patch.object(sys, "argv", ["project", "Demo.ardour", "--render", str(out), "--sr", str(SR)]), \
                    contextlib.redirect_stdout(buf):
                show.main()
            wav = next(out.rglob("*.wav"))
            y, sr = sf.read(str(wav))
            self.assertLessEqual(abs(len(y) - 8 * SR), 1)                    # 8.0 s, not 10.0 s
            self.assertEqual(y.ndim, 1)                                       # one channel, and the text says so
            self.assertIn("mono", buf.getvalue())
            self.assertIn("mono", show.__doc__)

    def test_render_itself_still_pads_for_the_mixdown(self):
        clip = PM.Clip("x", 0.0, 1.0)
        proj = PM.Project(Path("x.ardour"), "ardour", tracks=[PM.Track("T", 0, clips=[clip])])
        self.assertEqual(len(proj.render(proj.tracks[0], SR, 1.0)), 3 * SR)


if __name__ == "__main__":
    unittest.main()
