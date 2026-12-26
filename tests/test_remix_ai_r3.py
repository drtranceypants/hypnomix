"""Remix Mode, release-critic fixes (2.1.3).

* Drum sections trusted a drum read that covered only part of the song (the first drum regions, the first clips a
  page sends): the bars past it read as breakdown and outro.
* MIDI chords from the first clips of a track left every later bar a rest, so the remix went almost silent.
* A steady drum loop with a flat blended energy replaced the harmony's sections with the default layout.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hypnomix.app import daw_remix as DR  # noqa: E402


def _groove(n_bars, source="drum_tracks", partial=False):
    return {"has_user_drums": True, "source": source, "partial": partial,
            "bars": [{"bar": i, "kicks": [0, 1, 2, 3], "snares": [1, 3], "hats": [x / 2 for x in range(8)]}
                     for i in range(n_bars)]}


class TestDrumSectionsNeedTheWholeSong(unittest.TestCase):
    def test_partial_drum_midi_read_does_not_set_sections(self):
        drums = [{"pitch": p, "start": b * 4 + k, "dur": 0.25}
                 for b in range(8) for p, ks in ((36, (0, 1, 2, 3)), (38, (1, 3))) for k in ks]
        with_drums = DR.analyze_song({"bars": 32, "bpm": 120, "drum_midi_notes": drums})["blueprint"]["sections"]
        without = DR.analyze_song({"bars": 32, "bpm": 120})["blueprint"]["sections"]
        self.assertEqual([(s["role"], s["start_bar"]) for s in with_drums],
                         [(s["role"], s["start_bar"]) for s in without])

    def test_drums_that_stop_long_before_the_end_are_not_read(self):
        groove = _groove(48)
        self.assertIsNone(DR._sections_from_drum_groove(groove, None, 64))

    def test_a_read_of_more_regions_than_the_reader_loads_is_not_read(self):
        self.assertIsNone(DR._sections_from_drum_groove(_groove(64, partial=True), None, 64))

    def test_steady_drums_leave_harmony_sections_alone(self):
        chords = [{"bar": i, "quality": "maj", "energy": e}
                  for i, e in enumerate([0.66] * 8 + [1.0] * 8 + [0.66] * 8 + [1.0] * 8)]
        self.assertIsNone(DR._sections_from_drum_groove(_groove(32), chords, 32))

    def test_drums_to_the_end_still_set_sections(self):
        # guard: a whole-song read with a real lift still gives sections from the drums
        groove = _groove(32)
        for row in groove["bars"][:8] + groove["bars"][16:24]:
            row["hats"] = []
            row["kicks"] = [0, 2]
        secs = DR._sections_from_drum_groove(groove, None, 32)
        self.assertIsNotNone(secs)
        self.assertTrue(any(s["role"] == "drop" for s in secs))

    def test_the_drum_reader_reads_every_clip(self):
        import tempfile

        import numpy as np
        import soundfile as sf

        sr = 22050
        y = np.zeros(sr * 4, dtype=np.float32)  # 2 bars at 120 BPM, a kick on every beat
        t = np.arange(int(0.08 * sr)) / sr
        kick = (np.sin(2 * np.pi * 60 * t) * np.exp(-t * 40)).astype(np.float32)
        for b in range(8):
            s = int(b * 0.5 * sr)
            y[s:s + kick.size] += kick
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for i in range(8):
                p = Path(d) / f"kick{i}.wav"
                sf.write(p, y, sr)
                paths.append({"path": str(p), "start_sec": i * 4.0})
            few = DR._extract_drum_groove(drum_sources=paths[:6], fallback_sources=[], bpm=120.0, bars=16, sr=sr)
            many = DR._extract_drum_groove(drum_sources=paths, fallback_sources=[], bpm=120.0, bars=16, sr=sr)
        self.assertTrue(few.get("has_user_drums"))
        self.assertFalse(few.get("partial"))
        self.assertFalse(many.get("partial"))                                   # it used to stop after six clips
        self.assertEqual([bool(b["kicks"]) for b in few["bars"]], [True] * 12 + [False] * 4)
        self.assertEqual([bool(b["kicks"]) for b in many["bars"]], [True] * 16)


class TestMidiChordsFillTheSong(unittest.TestCase):
    PROG = [(57, 60, 64), (53, 57, 60), (48, 52, 55), (55, 59, 62)]  # Am F C G

    def _bp(self, clip_bars, song_bars):
        notes = [{"pitch": p, "start": b * 4.0, "dur": 4.0, "vel": 96}
                 for b in range(clip_bars) for p in self.PROG[b % 4]]
        return DR.analyze_song({"bars": song_bars, "bpm": 120, "harmonic_midi_notes": notes})["blueprint"]

    def test_midi_chords_shorter_than_the_song_leave_no_rest_bars(self):
        bp = self._bp(8, 32)
        self.assertEqual([c["bar"] for c in bp["bar_chords"] if c["quality"] == "rest"], [])
        self.assertEqual([c["label"] for c in bp["bar_chords"]], ["Am", "F", "C", "G"] * 8)
        self.assertEqual([c["bar"] for c in bp["bar_chords"]], list(range(32)))

    def test_half_bars_follow_the_repeat(self):
        bp = self._bp(8, 32)
        hb = bp.get("half_bar_chords") or []
        if hb:  # only present when a bar changes chord mid-bar
            self.assertEqual([h["half_bar"] for h in hb], list(range(64)))

    def test_a_short_silent_ending_stays_silent(self):
        notes = [{"pitch": p, "start": b * 4.0, "dur": 4.0, "vel": 96}
                 for b in range(30) for p in self.PROG[b % 4]]
        bp = DR.analyze_song({"bars": 32, "bpm": 120, "harmonic_midi_notes": notes})["blueprint"]
        self.assertEqual([c["bar"] for c in bp["bar_chords"] if c["quality"] == "rest"], [30, 31])


class TestSampleFlipStemsLandWithTheOtherStems(unittest.TestCase):
    """The one-step Remix sends no out_dir: the sample-flip stems were written as bare names into the server's own
    folder (the full-song recheck of 2026-12-21 found 6 of them there and 5 empty tracks in HypnoDAW)."""

    def _flip_out_dir(self, render_result):
        import tempfile
        import types
        from unittest import mock
        from hypnomix.app import daw_sample_flip as DSF
        seen = {}

        def fake_flips(**kw):
            seen["out_dir"] = kw.get("out_dir")
            return []

        fake_render = types.SimpleNamespace(render_remix_stems=lambda **kw: render_result(kw))
        body = {"remix": {"tracks": [{"role": "pad", "name": "Pad"}], "automation": [], "genre": "house"},
                "techniques": ["reverse_pad_swells"], "render_engine": "python",
                "host_audio_paths": ["/song/guitar.wav"]}          # flips are cut from the song: with no audio none are asked for
        with mock.patch.object(DR, "DREN", fake_render), mock.patch.object(DSF, "render_sample_flip_stems", fake_flips):
            try:
                DR.render_blended_stems(body)
            except Exception:
                pass                            # only the folder the flips were given matters here
        self.assertIn("out_dir", seen, "the sample flips were never asked for")
        return seen["out_dir"]

    def test_flips_go_in_the_folder_the_renderer_reports(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            got = self._flip_out_dir(lambda kw: {"stems": [{"role": "pad", "path": str(Path(td) / "04_pad.wav")}],
                                                 "stem_dir": td})
            self.assertEqual(Path(str(got)).resolve(), Path(td).resolve())

    def test_flips_go_beside_the_first_stem_when_no_folder_is_named(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            got = self._flip_out_dir(lambda kw: {"stems": [{"role": "pad", "path": str(Path(td) / "04_pad.wav")}]})
            self.assertEqual(Path(str(got)).resolve(), Path(td).resolve())
            self.assertNotEqual(str(got), ".", "never the server's own folder")


if __name__ == "__main__":
    unittest.main()
