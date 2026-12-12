"""midi_region_add_samples / midi_region_add_bbt answer {created: {regionId}} on the real engine (checked live).
The page must read that id, or chords sent to a new MIDI track (and Slice to MIDI) make an empty clip."""
import unittest
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw" / "js"


class MidiRegionIdShapeTests(unittest.TestCase):
    def test_pages_read_created_region_id(self):
        for name, var in (("arrange.js", "res"), ("slice_midi.js", "regRes")):
            src = (JS / name).read_text(encoding="utf-8")
            self.assertIn(f"({var}.created && {var}.created.regionId)", src, name)

    def test_note_import_uses_midi_events(self):
        """The engine refuses midi.notes ('Missing midi.midi_events'); the page's error was swallowed, leaving the clip empty."""
        src = (JS / "arrange.js").read_text(encoding="utf-8")
        i = src.index("midi_note_import_json_into_region")
        block = src[i:i + 1800]
        self.assertIn("midi_events", block)
        self.assertNotIn("startBeats:", block)


if __name__ == "__main__":
    unittest.main()
