"""Checks and lists that name bars or need one tempo, in a song people played without a click (tests/played_song.py: a 0.8 s
lead-in, then a tempo point on every bar, 90 to 98 BPM): they use the bars and the tempo of the music, not the first tempo of
the map. A song with one tempo gives the numbers it always gave."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np

from tests import played_song as PS


class OnePlayedSong(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from hypnomix import project as PJ
        cls._td = tempfile.TemporaryDirectory(prefix="hypnomix-map-")
        cls.songs = []
        for short in (True, False):
            path, starts = PS.write(Path(cls._td.name) / str(short), short=short)
            cls.songs.append((path, starts, PJ.load(path)))
        cls.steady = NS(tempo=120.0, beats_per_bar=4.0, follows_a_map=False)

    @classmethod
    def tearDownClass(cls):
        cls._td.cleanup()

    def test_the_tempo_and_the_bars_of_the_music(self):
        for _path, starts, p in self.songs:
            self.assertTrue(91 < p.music_tempo < 97, p.music_tempo)
            bars = p.bar_times()
            for n in (2, 3, 20, 40):
                self.assertAlmostEqual(bars[n - 1], starts[n - 2], delta=0.002)        # bar 1 is the lead-in
        from hypnomix.project.model import Project
        s = Project(path=Path("x.ardour"), daw="ardour", tempo=97.13)
        self.assertEqual((s.music_tempo, s.bar_times()), (97.13, None))

    def test_the_hand_off_list_places_bars_where_the_song_has_them(self):
        from hypnomix.workflow import handoff as H
        self.assertEqual(H.positions("bar 21", 120.0, 4), [40.0])
        self.assertEqual(H.barbeat(41.0, 120.0, 4), "21.3")
        for path, starts, _p in self.songs:
            song = H.song_with_a_map(path, "ardour")
            self.assertAlmostEqual(H.positions("bar 21", song.tempo, 4, song)[0], starts[19], delta=0.002)
            self.assertAlmostEqual(H.positions("21.1.00", song.tempo, 4, song)[0], starts[19], delta=0.002)
            self.assertEqual(H.barbeat(starts[19] + 0.01, song.tempo, 4, song), "21.1")
            self.assertIsNone(H.song_with_a_map(path, "ardour", bpm=120))

    def test_automation_finds_the_bar_a_person_names(self):
        from hypnomix.session import automation_project as AP
        self.assertEqual((AP._bar_to_s(self.steady, 21), AP._s_to_bar(self.steady, 40.0), AP._beats_to_s(self.steady, 1)), (40.0, 21.0, 0.5))
        for _path, starts, p in self.songs:
            self.assertAlmostEqual(AP._bar_to_s(p, 21), starts[19], delta=0.002)
            self.assertAlmostEqual(AP._s_to_bar(p, starts[19]), 21, delta=0.01)

    def test_key_and_section_maps_can_be_given_the_bars(self):
        from hypnomix.ears import key as K, sections as SE
        import soundfile as sf
        _path, starts, p = self.songs[0]
        sr, bars = 22050, p.bar_times()
        t = np.arange(int(40 * sr)) / sr
        chord = lambda *hz: sum(np.sin(2 * np.pi * f * t) for f in hz) * 0.1
        y = np.where(t < bars[8], chord(261.63, 329.63, 392.0), chord(369.99, 466.16, 554.37)).astype(np.float32)
        wav = Path(self._td.name) / "mix.wav"
        sf.write(str(wav), y, sr)
        secs, _ = K.section_map(audio=str(wav), bars=4, hop_bars=4, bpm=p.music_tempo, bar_times=bars)
        begins = {s["bars"].split("-")[0]: s["t0"] for s in secs}
        self.assertIn("9", begins, begins)
        self.assertAlmostEqual(begins["9"], starts[7], delta=0.002)
        r = SE.analyse(str(wav), bpm=p.music_tempo, bar_times=bars)
        for s in r["sections"][1:]:
            self.assertLess(min(abs(s["start"] - b) for b in starts), 0.011)

    def test_the_arranger_says_it_cannot_cut_on_these_bars(self):
        from hypnomix.app import daw as D
        for path, _starts, _p in self.songs:
            raw, warnings = D._scan_studio_session([], bars=[4], per_track=4, rows=4, tempo=120.0, bpb=4, seed=1, tempo_given=False,
                                                   bpb_given=False, session_path=path)
            self.assertIsNone(raw)
            self.assertIn("tempo map", json.dumps(warnings))


if __name__ == "__main__":
    unittest.main()
