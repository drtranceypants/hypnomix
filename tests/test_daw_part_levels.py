"""New tracks start level with the song's own parts, or a little under them: measured, not guessed."""
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.app import daw_part_levels as PL

SR = 48000
BAR = 2.0                                                   # seconds: 120 BPM


def _tone(seconds, level, hz=220.0):
    t = np.arange(int(seconds * SR)) / SR
    beat = 0.35 + 0.65 * np.exp(-((t * 2.0) % 1.0) * 3.0)
    y = level * beat * (np.sin(2 * np.pi * hz * t) + 0.4 * np.sin(2 * np.pi * 3 * hz * t) + 0.2 * np.sin(2 * np.pi * 7 * hz * t))
    return np.stack([y, y], axis=1)


class FakeEngine:
    """Plays what each track sounds like into files, as `stems_export` does."""

    def __init__(self, sounds, refuse=None):
        self.sounds, self.refuse, self.calls, self.folders = sounds, refuse, [], []

    def tool(self, name, args):
        self.calls.append((name, args))
        if name == "session_get_info":
            return {"sampleRate": SR}
        assert name == "stems_export", name
        if self.refuse:
            raise RuntimeError(self.refuse)
        folder = Path(args["folder"])
        assert folder.is_dir() and args["tap"] == "pre_fader"
        self.folders.append(folder)
        stems = []
        for i, tid in enumerate(args["tracks"]):
            y = self.sounds[tid][args["start_samples"]:args["end_samples"]]
            sf.write(str(folder / f"{i}.wav"), y, SR, subtype="FLOAT")
            stems.append({"trackId": tid, "path": str(folder / f"{i}.wav"), "state": "done"})
        return {"jobId": "1", "state": "done", "stems": stems}


class Windows(unittest.TestCase):
    def test_one_stretch_when_all_play_together(self):
        self.assertEqual(PL.windows({"a": set(range(16)), "b": set(range(8, 16))}, 16), [(8, 12, ["a", "b"])])

    def test_parts_that_never_meet_get_their_own(self):
        got = PL.windows({"a": {0, 1}, "b": {12, 13}, "c": set()}, 16)
        self.assertEqual([ids for _a, _b, ids in got], [["a"], ["b"]])
        for first, end, ids in got:
            self.assertTrue({"a": {0, 1}, "b": {12, 13}}[ids[0]] <= set(range(first, end)))

    def test_a_song_shorter_than_a_stretch(self):
        self.assertEqual(PL.windows({"a": {0}}, 2), [(0, 2, ["a"])])


class Played(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.own = self.dir / "Keys.wav"
        sf.write(str(self.own), _tone(16, 0.10), SR, subtype="FLOAT")
        self._tool = None
        from unittest import mock
        p = mock.patch("hypnomix.app.daw_measure_render._engine_tool", lambda e, tool, args, timeout=0: e.tool(tool, args))
        p.start()
        self.addCleanup(p.stop)

    def body(self, parts, **more):
        return {"parts": parts, "bar_sec": [i * BAR for i in range(9)], "origin_s": 0.0,
                "host_mix": [{"path": str(self.own), "start_s": 0.0, "length_s": 16.0, "track": "Keys"}], **more}

    def ask(self, engine, body):
        status, answer = PL.handle_post(PL.ROUTE, body, engine)
        self.assertEqual(status, 200, answer)
        return answer["levels"]


class Levels(Played):
    def test_loud_or_quiet_a_new_part_ends_at_the_same_place_and_never_above_the_songs(self):
        every = list(range(8))
        loud, quiet = FakeEngine({"7": _tone(16, 0.40)}), FakeEngine({"7": _tone(16, 0.04)})
        part = [{"id": "7", "role": "pad", "muted": False, "bars": every}]
        a, b = self.ask(loud, self.body(part))["7"], self.ask(quiet, self.body(part))["7"]
        self.assertAlmostEqual(a["fader_db"] + 20.0, b["fader_db"], delta=0.6)      # 0.40 is 20 dB over 0.04
        self.assertLess(a["fader_db"], -11.5)                # 12 dB louder than the song's keys: at least that far down
        self.assertTrue(a["words"])

    def test_nothing_is_left_on_the_disk_whether_it_works_or_not(self):
        part = [{"id": "7", "role": "pad", "bars": [0, 1, 2, 3]}]
        e = FakeEngine({"7": _tone(16, 0.2)})
        self.ask(e, self.body(part))
        self.assertTrue(e.folders and not any(f.exists() for f in e.folders))
        before = set(Path(tempfile.gettempdir()).glob("hypnodaw-levels-*"))
        status, answer = PL.handle_post(PL.ROUTE, self.body(part), FakeEngine({}, refuse="the transport is rolling"))
        self.assertEqual(status, 502)
        self.assertIn("the transport is rolling", answer["error"])
        self.assertEqual(set(Path(tempfile.gettempdir()).glob("hypnodaw-levels-*")), before)

    def test_only_a_few_bars_are_played(self):
        e = FakeEngine({"7": _tone(16, 0.2)})
        self.ask(e, self.body([{"id": "7", "role": "pad", "bars": list(range(8))}]))
        jobs = [a for n, a in e.calls if n == "stems_export"]
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["end_samples"] - jobs[0]["start_samples"], int(PL.WINDOW_BARS * BAR * SR))

    def test_a_silent_track_and_a_part_where_the_song_rests_are_left_out(self):
        e = FakeEngine({"7": np.zeros((16 * SR, 2)), "8": _tone(16, 0.2)})
        got = self.ask(e, self.body([{"id": "7", "role": "pad", "bars": [0, 1]}, {"id": "8", "role": "keys", "bars": [0, 1]}]))
        self.assertEqual(list(got), ["8"])
        late = self.body([{"id": "8", "role": "keys", "bars": [6, 7]}])
        late["host_mix"][0]["length_s"] = 4.0                # the song's keys stop after two bars
        self.assertEqual(self.ask(e, late), {})

    def test_a_choice_that_is_switched_off_does_not_push_the_others_down(self):
        two = {"1": _tone(16, 0.2, 200.0), "2": _tone(16, 0.2, 260.0)}
        rows = lambda muted: [{"id": "1", "role": "pad", "bars": [0, 1, 2, 3]}, {"id": "2", "role": "keys", "muted": muted, "bars": [0, 1, 2, 3]}]
        alone = self.ask(FakeEngine(two), self.body(rows(False)[:1]))["1"]["fader_db"]
        beside = self.ask(FakeEngine(two), self.body(rows(True)))
        self.assertAlmostEqual(beside["1"]["fader_db"], alone, delta=0.1)
        self.assertIn("2", beside)                           # and it is ready for when it is switched on

    def test_the_notes_of_a_stem_are_as_loud_as_the_stem(self):
        stem = self.dir / "pad.wav"
        sf.write(str(stem), _tone(16, 0.10, 330.0), SR, subtype="FLOAT")
        e = FakeEngine({"9": _tone(16, 0.20, 330.0)})
        got = self.ask(e, self.body([{"id": "9", "role": "pad", "muted": True, "bars": [2, 3, 4], "like": {"path": str(stem), "start_s": 0.0, "fader_db": -5.0}}]))
        self.assertAlmostEqual(got["9"]["fader_db"], -11.0, delta=0.2)      # twice as loud: 6 dB less than the stem's -5

    def test_what_it_refuses(self):
        good = {"id": "7", "role": "pad", "bars": [0]}
        for wrong in ({}, self.body([]), self.body([{"role": "pad"}]), self.body([good] * (PL.MAX_PARTS + 1)),
                      dict(self.body([good]), bar_sec=[0.0]), dict(self.body([good]), bar_sec=[0.0, 2.0, 1.0]),
                      dict(self.body([good]), bar_sec=[0.0, float("nan")]), dict(self.body([good]), origin_s="x")):
            self.assertEqual(PL.handle_post(PL.ROUTE, wrong, FakeEngine({}))[0], 400)
        self.assertEqual(PL.handle_post(PL.ROUTE, self.body([good]), None)[0], 503)
        self.assertIsNone(PL.handle_post("/api/daw/other", {}, None))


class Loudness(Played):
    """What new effects did to a track's level: the same few seconds before and after."""

    def rows(self, *ids, to=16.0):
        return [{"id": t, "spans": [[0.0, to]]} for t in ids]

    def loud(self, engine, body):
        status, answer = PL.handle_post(PL.LOUDNESS_ROUTE, body, engine)
        self.assertEqual(status, 200, answer)
        return answer

    def test_the_difference_is_what_the_effects_did(self):
        plain, louder = _tone(16, 0.1), _tone(16, 0.2)
        before = self.loud(FakeEngine({"5": plain}), {"tracks": self.rows("5"), "host_mix": []})
        e = FakeEngine({"5": louder})
        after = self.loud(e, {"tracks": [{"id": "5"}], "at": before["at"]})
        self.assertAlmostEqual(after["loudness"]["5"] - before["loudness"]["5"], 6.02, delta=0.05)
        self.assertEqual(after["at"], before["at"])

    def test_it_listens_where_the_recording_plays_not_where_its_file_is_silent(self):
        y = np.zeros((16 * SR, 2), dtype=np.float32)
        y[12 * SR:] = _tone(4, 0.2)[: 4 * SR]
        stem = self.dir / "Vocal.wav"
        sf.write(str(stem), y, SR, subtype="FLOAT")
        got = self.loud(FakeEngine({"5": y}), {"tracks": self.rows("5"), "host_mix": [{"path": str(stem), "start_s": 0.0, "length_s": 16.0, "track": "5"}]})
        self.assertIn("5", got["loudness"])
        self.assertGreaterEqual(got["at"][0][1], 14.0)

    def test_a_silent_track_is_left_out_and_nothing_stays_on_the_disk(self):
        e = FakeEngine({"5": np.zeros((16 * SR, 2)), "6": _tone(16, 0.1)})
        got = self.loud(e, {"tracks": self.rows("5", "6"), "host_mix": []})
        self.assertEqual(list(got["loudness"]), ["6"])
        self.assertTrue(e.folders and not any(f.exists() for f in e.folders))
        self.assertEqual(self.loud(FakeEngine({}), {"tracks": [{"id": "5"}]}), {"ok": True, "loudness": {}, "at": []})

    def test_what_it_refuses(self):
        for wrong in ({}, {"tracks": []}, {"tracks": [{}]}, {"tracks": [{"id": "5", "spans": [[0]]}]}, {"tracks": [{"id": "5", "spans": [[0, "x"]]}]},
                      {"tracks": [{"id": "5"}], "at": [[0, 4]]}, {"tracks": [{"id": "5"}], "at": [[4, 0, ["5"]]]}, {"tracks": [{"id": "5"}], "at": [[0, 900, ["5"]]]}):
            self.assertEqual(PL.handle_post(PL.LOUDNESS_ROUTE, wrong, FakeEngine({}))[0], 400, wrong)
        self.assertEqual(PL.handle_post(PL.LOUDNESS_ROUTE, {"tracks": self.rows("5")}, None)[0], 503)


if __name__ == "__main__":
    unittest.main()
