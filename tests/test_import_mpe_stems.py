"""An MPE MIDI track from a Live set gets a muted plain "(simple)" copy when no stem is present, or an audio "(stem)"
track when --stems has its export (with the MPE track muted and no third "(simple)" track); drum tracks get no copy.
Made-up sets, no song."""
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mpe_testset as T                                   # noqa: E402
import test_als2ardour as TA                              # noqa: E402
import test_live_mpe as TM                                # noqa: E402


def make(d, stems=None):
    als = TA.make_set(d, extra=TM.track(30, "Pads") + TM.track(31, "Drum Kit"))
    out = d / "out"
    from hypnomix.project import als2ardour as X
    X.convert(als, out, None, log=lambda *a: None, stems=stems)
    root = ET.parse(next(out.glob("*.ardour"))).getroot()
    return out, root


def route(root, name):
    return next((r for r in root.iter("Route") if r.get("name") == name), None)


def muted(rt):
    return rt.find("MuteMaster").get("muted") == "1"


class Simple(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory()
        cls.d = Path(cls._td.name)
        cls.out, cls.root = make(cls.d)

    @classmethod
    def tearDownClass(cls):
        cls._td.cleanup()

    def test_simple_copy_is_muted_plain_and_right_after(self):
        names = [r.get("name") for r in self.root.iter("Route")]
        self.assertEqual(names[names.index("Pads") + 1], "Pads (simple)")
        s = route(self.root, "Pads (simple)")
        self.assertTrue(muted(s))
        self.assertIsNone(s.find("MPE"))
        self.assertIsNotNone(route(self.root, "Pads").find("MPE"))
        self.assertFalse(muted(route(self.root, "Pads")))

    def test_simple_notes_are_on_one_channel_without_expression(self):
        f = next((self.out / "interchange").glob("*/midifiles/Pads (simple)*.mid"))
        ev = T.events_of(f)
        chans = {m[0] & 15 for _, m in ev if m[0] & 0xF0 == 0x90}
        self.assertEqual(chans, {0})
        self.assertFalse(any(m[0] & 0xF0 in (0xE0, 0xD0) for _, m in ev))
        self.assertEqual(sum(1 for _, m in ev if m[0] & 0xF0 == 0x90), 4)

    def test_same_regions_and_drum_track_gets_none(self):
        pl = {p.get("name"): p for p in self.root.iter("Playlist")}
        self.assertEqual(len(pl["Pads (simple).1"].findall("Region")), len(pl["Pads.1"].findall("Region")))
        self.assertIsNone(route(self.root, "Drum Kit (simple)"))

    def test_report_suggests_a_stem(self):
        rep = (self.out / "IMPORT-REPORT.md").read_text(encoding="utf-8")
        self.assertIn("## MPE tracks", rep)
        self.assertIn("**Pads**: simple copy made (muted); no stem", rep)
        self.assertIn("--stems", rep)
        self.assertNotIn("Drum Kit (simple)", rep)


class WithStem(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory()
        cls.d = Path(cls._td.name)
        st = cls.d / "stems"
        st.mkdir()
        sf.write(st / "PADS.WAV", np.zeros((48000, 2), dtype=np.float32) + 0.1, 48000)
        cls.out, cls.root = make(cls.d, st)

    @classmethod
    def tearDownClass(cls):
        cls._td.cleanup()

    def test_stem_track_is_unmuted_at_bar_one_and_original_is_muted(self):
        names = [r.get("name") for r in self.root.iter("Route")]
        self.assertEqual(names[names.index("Pads"):names.index("Pads") + 2], ["Pads", "Pads (stem)"])
        self.assertIsNone(route(self.root, "Pads (simple)"))
        st = route(self.root, "Pads (stem)")
        self.assertFalse(muted(st))
        self.assertTrue(muted(route(self.root, "Pads")))
        gain = next(p for p in st.findall("Processor") if p.get("type") == "amp").find("Controllable")
        self.assertEqual(float(gain.get("value")), 1.0)
        pl = next(p for p in self.root.iter("Playlist") if p.get("name") == "Pads (stem).1")
        rg = pl.findall("Region")
        self.assertEqual(len(rg), 1)
        self.assertTrue(rg[0].get("length").endswith("@a0"))
        self.assertEqual(rg[0].get("muted"), "0")
        self.assertEqual(len(list((self.out / "interchange").glob("*/audiofiles/PADS*.wav"))), 2)

    def test_report_says_the_stem_was_used(self):
        rep = (self.out / "IMPORT-REPORT.md").read_text(encoding="utf-8")
        self.assertIn("stem `PADS.WAV` used", rep)


if __name__ == "__main__":
    unittest.main()
