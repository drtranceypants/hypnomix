"""Tune & Align previews: the same request again (A/B, replaying a note) answers from the last render; a changed edit,
span, option or file renders again; a swept preview file renders again; HYPNOMIX_NO_CACHE=1 renders every time."""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw_tune_align as TA

SR = 44100


class PreviewCache(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hx-ta-cache-"))
        self.wav = self.tmp / "lead.wav"
        sf.write(str(self.wav), np.zeros((SR, 1), np.float32), SR)
        self.calls = []

        def fake_apply(src, out, edits, **kw):
            self.calls.append((len(edits), kw.get("span")))
            sf.write(str(out), np.zeros((SR // 2, 1), np.float32), SR, subtype="FLOAT")
            return {"out": str(out), "engine": "gain", "edits": len(edits)}

        self.p = mock.patch.object(TA, "apply_note_edits", fake_apply)
        self.p.start()
        self.env = mock.patch.dict(os.environ)
        self.env.start()
        os.environ.pop("HYPNOMIX_NO_CACHE", None)
        TA._preview_cache.clear()

    def tearDown(self):
        self.env.stop()
        self.p.stop()
        TA._preview_cache.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    E = [{"t0": 0.1, "t1": 0.3, "cents": 20}]

    def test_the_same_request_is_rendered_once(self):
        a = TA.preview(str(self.wav), self.E, 0.1, 0.4)
        b = TA.preview(str(self.wav), [dict(self.E[0])], 0.1, 0.4)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(a["out"], b["out"])
        self.assertTrue(b.get("cached"))
        self.assertFalse(a.get("cached"))
        b["out"] = "changed by the caller"                    # a caller changing its answer never changes the cache
        self.assertEqual(TA.preview(str(self.wav), self.E, 0.1, 0.4)["out"], a["out"])

    def test_anything_different_renders_again(self):
        TA.preview(str(self.wav), self.E, 0.1, 0.4)
        TA.preview(str(self.wav), [dict(self.E[0], cents=21)], 0.1, 0.4)       # another edit
        TA.preview(str(self.wav), self.E, 0.1, 0.5)                             # another span
        TA.preview(str(self.wav), self.E, 0.1, 0.4, keep_formants=False)        # another option
        TA.preview(str(self.wav), self.E)                                       # the whole clip
        sf.write(str(self.wav), np.ones((SR, 1), np.float32) * 0.1, SR)         # the file itself changed
        os.utime(self.wav, ns=(1, 1))
        TA.preview(str(self.wav), self.E, 0.1, 0.4)
        self.assertEqual(len(self.calls), 6)

    def test_a_swept_preview_renders_again_and_no_cache_renders_every_time(self):
        a = TA.preview(str(self.wav), self.E, 0.1, 0.4)
        shutil.rmtree(Path(a["out"]).parent)
        b = TA.preview(str(self.wav), self.E, 0.1, 0.4)
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(Path(b["out"]).is_file())
        os.environ["HYPNOMIX_NO_CACHE"] = "1"
        TA.preview(str(self.wav), self.E, 0.1, 0.4)
        self.assertEqual(len(self.calls), 3)

    def test_the_cache_is_bounded(self):
        with mock.patch.object(TA, "PREVIEW_CACHE_N", 3):
            for c in range(5):
                TA.preview(str(self.wav), [dict(self.E[0], cents=c)], 0.1, 0.4)
            self.assertEqual(len(TA._preview_cache), 3)
            TA.preview(str(self.wav), [dict(self.E[0], cents=0)], 0.1, 0.4)    # the oldest was dropped
        self.assertEqual(len(self.calls), 6)


if __name__ == "__main__":
    unittest.main()
