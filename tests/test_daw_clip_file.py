"""The file a clip on the timeline plays (app/daw_clip_file.py, POST /api/daw/clip-file): the whole file when the clip
plays all of it, otherwise one new file with exactly the samples the clip plays; a left and a right mono file become one
stereo file; the same clip asked for twice gives the same file."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw_clip_file as CF

SR = 8000


def ramp(frames, scale=1.0):
    """A signal where every sample is different, so a cut can be checked sample for sample."""
    return (np.arange(frames, dtype="float64") / frames * 0.8 * scale - 0.4).astype("float32")


class Base(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(prefix="hypnomix-clipfile-")
        self.addCleanup(td.cleanup)
        self.root = Path(td.name).resolve()
        self.song = self.root / "song"
        self.song.mkdir()
        self.home = self.root / "home"
        env = mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)

    def wav(self, name, data, folder=None, subtype="PCM_16"):
        folder = folder or self.song
        folder.mkdir(parents=True, exist_ok=True)
        p = folder / name
        sf.write(str(p), data, SR, subtype=subtype)
        return p

    def engine(self):
        return mock.Mock(session=str(self.song), spec_set=["session"])

    def post(self, body, engine="song"):
        return CF.handle_post(CF.ROUTE, body, self.engine() if engine == "song" else engine)


class WholeFile(Base):
    def test_a_clip_that_plays_its_file_from_start_to_end_gets_the_file_itself(self):
        src = self.wav("beat.wav", ramp(SR * 2))
        out = CF.clip_file([src.resolve()], 0.0, None, self.song)
        self.assertEqual(Path(out["path"]), src.resolve())
        self.assertTrue(out["whole"])
        self.assertAlmostEqual(out["seconds"], 2.0, places=3)
        self.assertEqual(out["separated"], "")
        self.assertFalse((self.song / CF.FOLDER).exists())

    def test_a_length_that_is_the_whole_file_counts_as_whole(self):
        src = self.wav("beat.wav", ramp(SR * 2))
        out = CF.clip_file([src], 0.0, 2.0, self.song)
        self.assertTrue(out["whole"])

    def test_the_recording_is_never_changed(self):
        src = self.wav("beat.wav", ramp(SR * 2))
        before = src.read_bytes()
        CF.clip_file([src], 0.5, 1.0, self.song)
        self.assertEqual(src.read_bytes(), before)


class ACut(Base):
    def test_a_cut_has_exactly_the_samples_the_clip_plays(self):
        data = ramp(SR * 4)
        src = self.wav("beat.wav", data, subtype="FLOAT")
        out = CF.clip_file([src], 1.0, 1.5, self.song)
        self.assertFalse(out["whole"])
        got, rate = sf.read(out["path"], dtype="float32")
        self.assertEqual(rate, SR)
        self.assertEqual(len(got), int(1.5 * SR))
        np.testing.assert_array_equal(got, data[SR:SR + int(1.5 * SR)])
        self.assertAlmostEqual(out["seconds"], 1.5, places=3)

    def test_a_cut_goes_into_the_clip_files_folder_of_the_song(self):
        src = self.wav("beat.wav", ramp(SR * 4))
        out = CF.clip_file([src], 1.0, 1.0, self.song)
        self.assertEqual(Path(out["path"]).parent, self.song / CF.FOLDER)
        self.assertTrue(Path(out["path"]).name.startswith("beat "))

    def test_an_offset_without_a_length_runs_to_the_end(self):
        data = ramp(SR * 3)
        src = self.wav("beat.wav", data, subtype="FLOAT")
        out = CF.clip_file([src], 2.0, None, self.song)
        got, _ = sf.read(out["path"], dtype="float32")
        np.testing.assert_array_equal(got, data[2 * SR:])

    def test_a_length_past_the_end_is_cut_to_what_there_is(self):
        data = ramp(SR * 3)
        src = self.wav("beat.wav", data, subtype="FLOAT")
        out = CF.clip_file([src], 2.0, 10.0, self.song)
        got, _ = sf.read(out["path"], dtype="float32")
        self.assertEqual(len(got), SR)

    def test_a_cut_keeps_the_depth_and_the_channels(self):
        stereo = np.stack([ramp(SR * 2), ramp(SR * 2, 0.5)], axis=1)
        src = self.wav("pair.wav", stereo, subtype="PCM_24")
        out = CF.clip_file([src], 0.5, 1.0, self.song)
        info = sf.info(out["path"])
        self.assertEqual((info.channels, info.subtype, info.samplerate), (2, "PCM_24", SR))

    def test_a_clip_that_starts_after_the_end_of_the_file_is_an_error_not_a_file(self):
        src = self.wav("beat.wav", ramp(SR))
        with self.assertRaises(RuntimeError):
            CF.clip_file([src], 5.0, 1.0, self.song)

    def test_without_an_open_song_the_copy_goes_to_the_app_folder(self):
        src = self.wav("beat.wav", ramp(SR * 2))
        out = CF.clip_file([src], 0.5, 0.5, None)
        self.assertEqual(Path(out["path"]).parent, self.home / CF.FOLDER)


class LeftAndRight(Base):
    def test_a_left_and_a_right_file_become_one_stereo_file(self):
        left, right = ramp(SR * 2), ramp(SR * 2, 0.5)
        a = self.wav("Vocal%L.wav", left, subtype="FLOAT")
        b = self.wav("Vocal%R.wav", right, subtype="FLOAT")
        out = CF.clip_file([a, b], 0.0, None, self.song)
        self.assertFalse(out["whole"])
        got, rate = sf.read(out["path"], dtype="float32", always_2d=True)
        self.assertEqual((got.shape, rate), ((SR * 2, 2), SR))
        np.testing.assert_array_equal(got[:, 0], left)
        np.testing.assert_array_equal(got[:, 1], right)

    def test_the_stereo_file_is_named_after_the_recording_without_the_side(self):
        a = self.wav("Vocal%L.wav", ramp(SR))
        b = self.wav("Vocal%R.wav", ramp(SR))
        out = CF.clip_file([a, b], 0.0, None, self.song)
        self.assertTrue(Path(out["path"]).name.startswith("Vocal "))
        self.assertNotIn("%", Path(out["path"]).name)

    def test_a_cut_of_a_pair_is_cut_on_both_sides(self):
        left, right = ramp(SR * 3), ramp(SR * 3, 0.5)
        a = self.wav("Vocal%L.wav", left, subtype="FLOAT")
        b = self.wav("Vocal%R.wav", right, subtype="FLOAT")
        out = CF.clip_file([a, b], 1.0, 1.0, self.song)
        got, _ = sf.read(out["path"], dtype="float32", always_2d=True)
        np.testing.assert_array_equal(got[:, 0], left[SR:2 * SR])
        np.testing.assert_array_equal(got[:, 1], right[SR:2 * SR])

    def test_two_files_that_are_not_mono_halves_use_the_first_one_alone(self):
        stereo = np.stack([ramp(SR), ramp(SR, 0.5)], axis=1)
        a = self.wav("one.wav", stereo, subtype="FLOAT")
        b = self.wav("two.wav", stereo, subtype="FLOAT")
        out = CF.clip_file([a, b], 0.0, 0.5, self.song)
        self.assertEqual(sf.info(out["path"]).channels, 2)


class TheSameClipTwice(Base):
    def test_the_same_clip_gives_the_same_file_and_no_new_one(self):
        src = self.wav("beat.wav", ramp(SR * 4))
        first = CF.clip_file([src], 1.0, 1.0, self.song)
        made = sorted((self.song / CF.FOLDER).iterdir())
        stamp = Path(first["path"]).stat().st_mtime_ns
        second = CF.clip_file([src], 1.0, 1.0, self.song)
        self.assertEqual(first["path"], second["path"])
        self.assertEqual(sorted((self.song / CF.FOLDER).iterdir()), made)
        self.assertEqual(Path(second["path"]).stat().st_mtime_ns, stamp)

    def test_another_part_of_the_same_recording_is_another_file(self):
        src = self.wav("beat.wav", ramp(SR * 4))
        a = CF.clip_file([src], 1.0, 1.0, self.song)
        b = CF.clip_file([src], 2.0, 1.0, self.song)
        c = CF.clip_file([src], 1.0, 1.5, self.song)
        self.assertEqual(len({a["path"], b["path"], c["path"]}), 3)

    def test_a_recording_that_changed_gives_a_new_file(self):
        src = self.wav("beat.wav", ramp(SR * 4))
        a = CF.clip_file([src], 1.0, 1.0, self.song)
        self.wav("beat.wav", ramp(SR * 5, 0.5))
        b = CF.clip_file([src], 1.0, 1.0, self.song)
        self.assertNotEqual(a["path"], b["path"])

    def test_no_work_folder_is_left_behind(self):
        src = self.wav("beat.wav", ramp(SR * 4))
        CF.clip_file([src], 1.0, 1.0, self.song)
        names = {p.name for p in self.song.iterdir()}
        self.assertFalse([n for n in names if n.startswith("hypnomix-clip-")], names)


class SeparatedStems(Base):
    def test_a_file_in_a_separated_stems_folder_is_reported_as_such(self):
        src = self.wav("drums.wav", ramp(SR * 4), folder=self.root / "demucs" / "take")
        out = CF.clip_file([src], 1.0, 1.0, self.song)
        self.assertIn("separated-stems folder", out["separated"])
        self.assertEqual(Path(out["path"]).parent, self.song / CF.FOLDER / CF.SEPARATED_FOLDER)

    def test_a_whole_separated_stem_is_reported_too(self):
        src = self.wav("drums.wav", ramp(SR), folder=self.root / "htdemucs")
        out = CF.clip_file([src], 0.0, None, self.song)
        self.assertTrue(out["whole"])
        self.assertTrue(out["separated"])

    def test_a_plain_file_is_not_reported(self):
        src = self.wav("drums.wav", ramp(SR * 4), folder=self.root / "recordings")
        self.assertEqual(CF.clip_file([src], 1.0, 1.0, self.song)["separated"], "")


class TheRoute(Base):
    def test_another_route_is_not_answered(self):
        self.assertIsNone(CF.handle_post("/api/daw/other", {}, None))

    def test_a_cut_through_the_route(self):
        data = ramp(SR * 4)
        src = self.wav("beat.wav", data, subtype="FLOAT")
        code, body = self.post({"path": str(src), "offset_s": 1, "length_s": 1})
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertFalse(body["whole"])
        self.assertEqual(Path(body["folder"]), self.song / CF.FOLDER)
        got, _ = sf.read(body["path"], dtype="float32")
        np.testing.assert_array_equal(got, data[SR:2 * SR])

    def test_a_pair_through_the_route(self):
        a = self.wav("Vocal%L.wav", ramp(SR))
        b = self.wav("Vocal%R.wav", ramp(SR))
        code, body = self.post({"paths": [str(a), str(b)]})
        self.assertEqual(code, 200)
        self.assertEqual(sf.info(body["path"]).channels, 2)

    def test_a_name_inside_the_song_folder_is_found(self):
        self.wav("beat.wav", ramp(SR * 2))
        code, body = self.post({"path": "beat.wav"})
        self.assertEqual(code, 200)
        self.assertTrue(body["whole"])
        self.assertEqual(Path(body["path"]), (self.song / "beat.wav").resolve())

    def test_a_file_that_is_missing_is_a_404_with_its_name_only(self):
        code, body = self.post({"path": str(self.root / "nothing.wav")})
        self.assertEqual(code, 404)
        self.assertFalse(body["ok"])
        self.assertIn("nothing.wav", body["error"])
        self.assertNotIn(str(self.root), body["error"])

    def test_a_name_with_no_song_to_look_in_is_a_404(self):
        code, body = self.post({"path": "beat.wav"}, engine=None)
        self.assertEqual(code, 404)

    def test_a_path_with_dots_is_refused(self):
        self.wav("beat.wav", ramp(SR))
        for raw in ("../beat.wav", str(self.song / ".." / "song" / "beat.wav"), "a\\..\\beat.wav"):
            with self.subTest(path=raw):
                code, body = self.post({"path": raw})
                self.assertEqual(code, 400)
                self.assertIn("traversal", body["error"])

    def test_a_folder_in_the_request_cannot_send_the_copy_elsewhere(self):
        src = self.wav("beat.wav", ramp(SR * 4))
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        code, body = self.post({"path": str(src), "offset_s": 1, "length_s": 1, "session_dir": str(elsewhere)})
        self.assertEqual(code, 200)
        self.assertEqual(Path(body["path"]).parent, self.song / CF.FOLDER)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_a_session_folder_with_dots_is_refused(self):
        src = self.wav("beat.wav", ramp(SR))
        code, body = self.post({"path": str(src), "session_dir": str(self.root / ".." / "x")}, engine=None)
        self.assertEqual(code, 400)

    def test_a_file_that_is_not_audio_a_folder_or_empty_is_refused(self):
        txt = self.root / "notes.txt"
        txt.write_text("hello", encoding="utf-8")
        for raw in (str(txt), str(self.song), "", None, 5, "   "):
            with self.subTest(path=raw):
                code, body = self.post({"path": raw})
                self.assertEqual(code, 400)
                self.assertFalse(body["ok"])

    def test_the_wrong_number_of_paths_is_refused(self):
        src = self.wav("beat.wav", ramp(SR))
        for body in ({"paths": []}, {"paths": [str(src)] * 3}, {"paths": "beat.wav"}):
            with self.subTest(body=body):
                code, out = self.post(body)
                self.assertEqual(code, 400)
                self.assertIn("one or two", out["error"])

    def test_a_request_without_any_path_is_refused(self):
        code, out = self.post({})
        self.assertEqual(code, 400)
        self.assertIn("path", out["error"])

    def test_a_body_that_is_not_an_object_is_refused(self):
        for body in (None, [], "x", 5):
            with self.subTest(body=body):
                self.assertEqual(self.post(body)[0], 400)

    def test_odd_times_are_refused(self):
        src = self.wav("beat.wav", ramp(SR))
        for key, val in (("offset_s", -1), ("offset_s", "x"), ("offset_s", float("nan")), ("length_s", float("inf")),
                         ("length_s", True), ("length_s", -0.5)):
            with self.subTest(key=key, val=val):
                code, out = self.post({"path": str(src), key: val})
                self.assertEqual(code, 400)
                self.assertIn(key, out["error"])

    def test_a_clip_that_is_too_long_is_refused_in_plain_words(self):
        src = self.wav("beat.wav", ramp(SR))
        long_info = mock.Mock(frames=int(SR * 4000), samplerate=SR)
        with mock.patch.object(sf, "info", return_value=long_info):
            code, body = self.post({"path": str(src)})
        self.assertEqual(code, 400)
        self.assertEqual(body["error"], "this clip is longer than 60 minutes: select a shorter part of it first")

    def test_a_long_file_with_a_short_clip_is_fine(self):
        long_info = mock.Mock(frames=int(SR * 4000), samplerate=SR)
        src = self.wav("beat.wav", ramp(SR * 3))
        with mock.patch.object(sf, "info", return_value=long_info), \
                mock.patch.object(CF.DSTM, "_write_clip_excerpt", return_value=None):
            code, body = self.post({"path": str(src), "offset_s": 10, "length_s": 5})
        self.assertEqual(code, 200)
        self.assertTrue(body["whole"])

    def test_a_start_after_the_end_is_a_409_with_a_message(self):
        src = self.wav("beat.wav", ramp(SR))
        code, body = self.post({"path": str(src), "offset_s": 30, "length_s": 1})
        self.assertEqual(code, 409)
        self.assertIn("after the end", body["error"])


if __name__ == "__main__":
    unittest.main()
