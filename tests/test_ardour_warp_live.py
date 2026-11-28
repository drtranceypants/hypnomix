"""Live warp against a real HypnoMix engine on its silent test backend (Dummy): a region set to follow the tempo is
read back from the saved session (project/ardour.py), `breathe` writes its map when every audio region follows the
tempo and the engine re-places them, and `tempomap --conform` writes live warp anchors (the region keeps its id).

Needs an engine build with live warp: set HYPNOMIX_LIVE_ENGINE to its program (a source build's
hypnomix/engine/engine-dev). Without it every test here SKIPS, saying so. A new neutral "Demo" session in a scratch
folder; nothing else is touched."""
import contextlib
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import soundfile as sf

from tests import test_ardour_automation_live as LIVE

ENGINE = LIVE.ENGINE
NO_ENGINE = ("SKIPPED: no HypnoMix engine to run, so these were NOT run against one: set HYPNOMIX_LIVE_ENGINE to an "
             "engine build with live warp (a source build's hypnomix/engine/engine-dev)")
SR = 48000
PERIOD = 0.505                       # the take's beat: a little slower than the session's 120 BPM
FIRST = 1.9


def clicks(path, n=40):
    y = np.zeros(int((FIRST + n * PERIOD + 2) * SR), dtype=np.float32)
    for k in range(n):
        i = int(round((FIRST + k * PERIOD) * SR))
        y[i:i + 240] = np.hanning(240) * (0.8 if k % 4 == 0 else 0.4)
    sf.write(path, y, SR, subtype="FLOAT")


@unittest.skipUnless(ENGINE and os.access(ENGINE, os.X_OK), NO_ENGINE)
class LiveWarp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from hypnomix.project import ardour_groups as AG
        from hypnomix.project import ardour_warp as AW
        cls.td = Path(tempfile.mkdtemp(prefix="hx-warp-live-"))
        cls.log = open(cls.td / "engine.log", "wb")
        cls.proc, cls.url = LIVE.start(["--new", str(cls.td / "Demo"), "Demo"], LIVE.free_port(), cls.log)
        cls.eng = AG.Engine(cls.url, timeout=120)
        if not AW.live(cls.eng):
            LIVE.stop(cls.proc)
            raise unittest.SkipTest("SKIPPED: this engine build has no live warp")
        clicks(cls.td / "take.wav")
        for name in ("Drums", "Pad"):
            cls.eng.call("tracks_add", {"type": "audio", "name": name})
        cls.ids = {t["name"]: t["id"] for t in cls.eng.call("tracks_list", {})["tracks"]}
        for name in ("Drums", "Pad"):
            cls.eng.call("session_import_audio", {"paths": [str(cls.td / "take.wav")], "mode": "to_track",
                                                  "track_id": cls.ids[name]})
        cls.eng.call("session_save", {})
        cls.file = cls.td / "Demo" / "Demo.ardour"

    @classmethod
    def tearDownClass(cls):
        LIVE.stop(cls.proc)
        cls.log.close()
        shutil.rmtree(cls.td, ignore_errors=True)

    def region(self, track):
        rs = self.eng.call("track_get_regions", {"id": self.ids[track]})["regions"]
        return [r for r in rs if not r.get("hidden")][0]

    def load(self):
        from hypnomix import project
        self.eng.call("session_save", {})
        return project.load(self.file)

    def test_1_conform_writes_live_anchors(self):
        from hypnomix.session import tempo_ardour as TA
        p = self.load()
        t = p.track("Drums")
        before = self.region("Drums")
        m = dict(beats=[FIRST + k * PERIOD for k in range(40)], down=0, snapped=1.0)
        a = SimpleNamespace(conform=True, follow=False, anyway=False, replace_tempo=False, bpb=4, per="bar",
                            engine=self.url, apply=None, warp_mode="crisp")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(TA.follow(a, p, t, t.clips[0], m), 0)
        after = self.region("Drums")
        self.assertEqual(after["regionId"], before["regionId"])                 # live: the region keeps its id
        self.assertEqual((after["startSample"], after["lengthSamples"]), (before["startSample"], before["lengthSamples"]))
        w = self.eng.call("region_get_warp", {"region_id": after["regionId"]})
        self.assertEqual((w["engine"], w["mode"], w["followTempo"]), ("live", "crisp", False))
        q = self.load()
        c = q.track("Drums").clips[0]
        self.assertEqual((c.warp["engine"], c.warp["mode"]), ("live", "crisp"))
        self.assertGreaterEqual(len(c.take.stretch), 2)
        self.assertAlmostEqual(c.take.stretch[0][1], FIRST, places=3)          # the first bar line of the take ...
        self.assertAlmostEqual(c.take.stretch[0][0], 2.0, places=3)            # ... plays on bar 2
        self.eng.call("session_undo", {"count": 1})
        self.assertFalse(self.eng.call("region_get_warp", {"region_id": after["regionId"]}).get("warped"))

    def test_2_breathe_stretches_the_regions_that_follow_the_tempo(self):
        from hypnomix.session import tempo_ardour as TA
        for name in ("Drums", "Pad"):
            self.eng.call("region_set_follow_tempo", {"region_id": self.region(name)["regionId"], "on": True})
        p = self.load()
        self.assertTrue(all(c.warp and c.warp["follow"] for t in p.tracks if t.kind == "audio" for c in t.clips))
        before = self.region("Pad")
        self.assertTrue(before.get("followTempo"))
        a = SimpleNamespace(sections="3-4:+4", mix=None, amount=1.0, glide=2.0, ritard=0.0, preview=None,
                            replace_tempo=False, engine=self.url, apply=None, grid_only=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(TA.breathe(a, self.file), 0)
        self.assertIn("region(s) that follow the tempo were re-placed and re-stretched", out.getvalue())
        after = self.region("Pad")
        self.assertLess(after["lengthSamples"], before["lengthSamples"])        # bars 3-4 faster: the region is shorter
        self.eng.call("session_undo", {"count": 1})
        back = self.region("Pad")
        self.assertEqual((back["startSample"], back["lengthSamples"]), (before["startSample"], before["lengthSamples"]))


if __name__ == "__main__":
    unittest.main()
