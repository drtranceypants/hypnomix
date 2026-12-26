"""The beats of the open song that the remix is counted by (app/daw_remix.py: song_beats_of), and the lyric lines of a scan
moved to where their clip plays in the song (app/daw_lyrics.py: lines_in_song)."""
import math
import unittest

from hypnomix.app import daw_lyrics as DL
from hypnomix.app import daw_remix as DR


def beats(n=9, step=0.5, first=0.0):
    return [first + i * step for i in range(n)]


class SongBeats(unittest.TestCase):
    def of(self, raw, bpm=120.0):
        return DR.song_beats_of({"song_beats": raw}, bpm)

    def test_beats_every_half_second_are_counted_in_beats_of_the_tempo(self):
        self.assertEqual(self.of(beats(9)), [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0])

    def test_the_first_beat_may_come_after_the_start(self):
        self.assertEqual(self.of(beats(6, first=1.5))[:2], [3.0, 4.0])

    def test_a_tempo_that_changes_makes_beats_that_are_not_whole_steps(self):
        slowing = [0.0, 0.5, 1.02, 1.56, 2.12, 2.7]
        out = self.of(slowing)
        self.assertEqual(len(out), 6)
        self.assertEqual(out, [round(x * 2.0, 4) for x in slowing])
        self.assertEqual(out, sorted(out))

    def test_the_numbers_are_scaled_by_the_tempo_asked(self):
        self.assertEqual(self.of(beats(6, step=1.0), 60.0), [0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
        self.assertEqual(self.of(beats(6, step=1.0), 90.0), [0.0, 1.5, 3.0, 4.5, 6.0, 7.5])

    def test_whole_numbers_and_numbers_as_float_both_count(self):
        self.assertEqual(self.of([0, 1, 2, 3, 4]), self.of([0.0, 1.0, 2.0, 3.0, 4.0], 120.0))

    def test_the_tempo_may_come_as_text(self):
        self.assertEqual(self.of(beats(6, step=1.0), "60"), [0.0, 1.0, 2.0, 3.0, 4.0, 5.0])

    def test_four_beats_are_too_few_and_five_are_enough(self):
        self.assertIsNone(self.of(beats(4)))
        self.assertIsNotNone(self.of(beats(5)))
        self.assertIsNone(self.of([]))

    def test_too_many_beats_are_refused(self):
        self.assertIsNotNone(self.of(beats(DR.MAX_SONG_BEATS, step=0.5)))
        self.assertIsNone(self.of(beats(DR.MAX_SONG_BEATS + 1, step=0.5)))

    def test_beats_that_do_not_increase_are_refused(self):
        self.assertIsNone(self.of([0.0, 0.5, 1.0, 0.9, 1.5, 2.0]))             # one goes back
        self.assertIsNone(self.of([0.0, 0.5, 1.0, 1.0, 1.5, 2.0]))             # one is twice
        self.assertIsNone(self.of(list(reversed(beats(8)))))

    def test_a_beat_that_comes_too_soon_or_too_late_is_refused(self):
        self.assertIsNone(self.of([0.0, 0.5, 1.0, 1.05, 1.5, 2.0]))            # under a tenth of a second
        self.assertIsNone(self.of([0.0, 0.5, 1.0, 5.5, 6.0, 6.5]))             # a gap of five seconds
        self.assertIsNotNone(self.of([0.0, 0.5, 1.0, 5.0, 5.5, 6.0]))          # four seconds is still a beat
        self.assertIsNotNone(self.of([0.0, 0.125, 0.25, 0.375, 0.5, 0.625]))   # a beat every eighth of a second is quick but a beat

    def test_a_first_beat_before_zero_or_far_into_the_song_is_refused(self):
        self.assertIsNone(self.of(beats(8, first=-0.5)))
        self.assertIsNone(self.of(beats(8, first=31.0)))
        self.assertIsNotNone(self.of(beats(8, first=30.0)))

    def test_numbers_that_are_not_finite_are_refused(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            for place in (0, 3, 8):
                with self.subTest(bad=bad, place=place):
                    raw = beats(9)
                    raw[place] = bad
                    self.assertIsNone(self.of(raw))

    def test_text_booleans_and_other_things_in_the_list_are_refused(self):
        for bad in ("0.5", None, True, False, [1], {"t": 1}, 1 + 2j):
            with self.subTest(bad=bad):
                raw = beats(9)
                raw[4] = bad
                self.assertIsNone(self.of(raw))

    def test_a_request_without_a_list_is_refused(self):
        for raw in (None, "0,0.5,1,1.5,2", 5, {"a": 1}, (0.0, 0.5, 1.0, 1.5, 2.0, 2.5)):
            with self.subTest(song_beats=raw):
                self.assertIsNone(self.of(raw))
        self.assertIsNone(DR.song_beats_of({}, 120.0))

    def test_a_tempo_that_cannot_be_used_is_refused(self):
        for bpm in (0, -120, None, "x", "", float("nan"), float("inf") * 0):
            with self.subTest(bpm=bpm):
                self.assertIsNone(self.of(beats(9), bpm))

    def test_the_request_itself_is_not_changed(self):
        raw = beats(9)
        body = {"song_beats": raw}
        DR.song_beats_of(body, 120.0)
        self.assertEqual(body, {"song_beats": beats(9)})

    def test_beats_far_from_the_tempo_given_are_still_a_list_of_the_songs_own_beats(self):
        # the tempo only scales the numbers: a song at 40 beats a minute counted at 160 has its beats four to a beat
        out = self.of(beats(6, step=1.5), 160.0)
        self.assertEqual(out, [round(i * 1.5 * 160.0 / 60.0, 4) for i in range(6)])


def scan_line(**more):
    return {"id": "a1", "start_sec": 1.0, "end_sec": 3.0, "start_beat": 2.0, "end_beat": 6.0, "bar": 1, "text": "la la la",
            "section": "verse", "confidence": 0.9,
            "words": [{"word": "la", "start_sec": 1.0, "end_sec": 1.5}, {"word": "la", "start_sec": 1.5, "end_sec": 2.0}], **more}


class LinesInSong(unittest.TestCase):
    def test_a_clip_that_starts_at_fifty_seconds_moves_the_lines_there(self):
        (line,) = DL.lines_in_song({"lines": [scan_line()]}, 50.0, 120.0, 4)
        self.assertEqual((line["start_sec"], line["end_sec"]), (51.0, 53.0))
        self.assertEqual((line["start_beat"], line["end_beat"], line["bar"]), (102.0, 106.0, 26))
        self.assertEqual((line["text"], line["section"], line["confidence"], line["id"]), ("la la la", "verse", 0.9, "a1"))

    def test_the_words_move_with_their_line(self):
        (line,) = DL.lines_in_song({"lines": [scan_line()]}, 50.0, 120.0, 4)
        self.assertEqual([(w["word"], w["start_sec"], w["end_sec"]) for w in line["words"]],
                         [("la", 51.0, 51.5), ("la", 51.5, 52.0)])
        self.assertEqual([w["start_beat"] for w in line["words"]], [102.0, 103.0])

    def test_the_beats_come_from_the_tempo_and_the_bars_from_the_meter(self):
        (line,) = DL.lines_in_song({"lines": [scan_line()]}, 50.0, 90.0, 3)
        self.assertEqual(line["start_beat"], 76.5)
        self.assertEqual(line["bar"], 26)

    def test_a_clip_at_the_start_leaves_the_lines_as_they_are(self):
        lines = [scan_line()]
        for at in (0, 0.0, None, "", -5, -0.0):
            with self.subTest(at_s=at):
                self.assertIs(DL.lines_in_song({"lines": lines}, at, 120.0), lines)

    def test_times_the_person_typed_are_already_times_of_the_song(self):
        lines = [scan_line()]
        self.assertIs(DL.lines_in_song({"lines": lines, "song_times": True}, 50.0), lines)

    def test_the_scan_is_not_changed(self):
        res = {"lines": [scan_line()]}
        before = repr(res)
        DL.lines_in_song(res, 50.0)
        self.assertEqual(repr(res), before)

    def test_times_as_text_count(self):
        self.assertEqual(DL.lines_in_song({"lines": [scan_line()]}, "50")[0]["start_sec"], 51.0)

    def test_a_time_that_is_not_a_number_is_a_plain_error(self):
        for bad in ("soon", float("nan"), float("inf"), True, [5]):
            with self.subTest(at_s=bad):
                with self.assertRaises(ValueError) as ctx:
                    DL.lines_in_song({"lines": [scan_line()]}, bad)
                self.assertIn("at_s must be a", str(ctx.exception))

    def test_a_scan_without_lines_gives_an_empty_list(self):
        for res in ({}, {"lines": None}, {"lines": []}):
            with self.subTest(res=res):
                self.assertEqual(DL.lines_in_song(res, 5.0), [])

    def test_a_line_without_text_is_dropped_and_the_others_are_moved_in_order(self):
        res = {"lines": [scan_line(id="b", start_sec=10.0, end_sec=12.0, text="two", words=[]),
                         scan_line(id="c", start_sec=14.0, end_sec=15.0, text="  "),
                         scan_line(id="a", start_sec=1.0, end_sec=3.0, text="one", words=[])]}
        out = DL.lines_in_song(res, 20.0, 120.0, 4)
        self.assertEqual([(l["text"], l["start_sec"]) for l in out], [("one", 21.0), ("two", 30.0)])

    def test_a_tempo_that_makes_no_sense_does_not_raise(self):
        for bpm in (0, -1, None, "fast"):
            with self.subTest(bpm=bpm):
                try:
                    out = DL.lines_in_song({"lines": [scan_line()]}, 50.0, bpm)
                except ValueError:
                    continue                                      # a plain refusal is fine, a crash is not
                self.assertEqual(out[0]["start_sec"], 51.0)
                self.assertTrue(math.isfinite(out[0]["start_beat"]))


if __name__ == "__main__":
    unittest.main()
