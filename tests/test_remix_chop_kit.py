"""The remix's sample kit (app/daw_sample_flip.py: chop_kit, add_kit_to_scenes, _top_pad_windows, _played_beat) and the notes
that play it (app/daw_remix.py: `microsample_midi_notes` of render_blended_stems), with small synthetic stems.

At most 64 pads, from MIDI note 36 up with no gap and no repeat; every pad is a WAV that is not silent and does not clip;
every note plays a pad of the kit and lies inside the clip; the same input always gives the same kit."""
import math
import tempfile
import unittest
import warnings
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.app import daw_sample_flip as DSF
from hypnomix.project import import_midi as IM

SR = 16000
BPM = 120.0
BEAT = 60.0 / BPM


def burst(freq, seconds, amp=0.5):
    n = int(seconds * SR)
    t = np.arange(n) / SR
    return (amp * np.sin(2 * np.pi * freq * t) * np.minimum(1.0, np.minimum(t, seconds - t) * 80.0)).astype("float32")


def chop_stem(path, beats, sounding=None, loop=None, freq=200.0, amp=0.5, channels=2):
    """`beats` beats of 120 BPM; a short tone on every beat in `sounding` (all by default). `loop`: the tone of beat k is the tone
    of beat k % loop (a repeating phrase), otherwise every beat has its own pitch."""
    y = np.zeros(int(beats * BEAT * SR))
    for k in range(beats):
        if sounding is not None and k not in sounding:
            continue
        s = int(k * BEAT * SR)
        tone = burst(freq + 30.0 * (k % loop if loop else k), BEAT * 0.8, amp)
        y[s:s + len(tone)] += tone
    data = np.stack([y, y * 0.9], axis=1) if channels == 2 else y
    sf.write(str(path), data.astype("float32"), SR, subtype="PCM_24")
    return str(path)


def stem(path, role="guitar_chops", **more):
    return {"role": role, "path": str(path), "name": role.replace("_", " ").title(), "id": f"{role}-{Path(path).stem}", **more}


class Base(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(prefix="hypnomix-chopkit-")
        self.addCleanup(td.cleanup)
        self.dir = Path(td.name).resolve()

    def out(self, name="out"):
        d = self.dir / name
        d.mkdir(exist_ok=True)
        return d

    def audio(self, name, beats=32, **more):
        return chop_stem(self.dir / name, beats, **more)

    def read(self, path):
        data, rate = sf.read(str(path), dtype="float32", always_2d=True)
        return data, rate


class PlayedBeat(unittest.TestCase):
    def test_without_a_list_a_counted_beat_sounds_where_it_is_counted(self):
        for k in (0, 1, 7, 100):
            self.assertEqual(DSF._played_beat(None, k), float(k))
            self.assertEqual(DSF._played_beat([], k), float(k))

    def test_a_beat_in_the_list_sounds_where_the_list_says(self):
        played = [0.0, 1.25, 2.5, 3.5]
        self.assertEqual([DSF._played_beat(played, k) for k in range(4)], played)

    def test_past_the_last_known_beat_it_is_counted_on_from_it(self):
        self.assertEqual(DSF._played_beat([0.0, 1.25, 2.5], 5), 2.5 + 3)
        self.assertEqual(DSF._played_beat([4.0], 3), 7.0)

    def test_a_beat_that_is_a_float_counts_as_its_whole_part(self):
        self.assertEqual(DSF._played_beat([0.0, 1.5, 3.0], 1.9), 1.5)


class TopPadWindows(unittest.TestCase):
    def signal(self, seed, n=SR * 20, bursts=30):
        rng = np.random.default_rng(seed)
        y = np.zeros((n, 2))
        for _ in range(bursts):
            s = int(rng.integers(0, n - 4000))
            y[s:s + 4000] += rng.uniform(0.01, 0.9) * rng.standard_normal((4000, 2))
        return y

    def test_it_gives_the_same_list_as_the_slow_exact_one(self):
        win, hop = SR // 2, SR // 4
        for seed in range(6):
            with self.subTest(seed=seed):
                y = self.signal(seed)
                self.assertEqual(DSF._top_pad_windows(y, win, hop, y.astype(np.float32)),
                                 DSF._top_pad_windows_exact(y, win, hop))

    def test_without_a_float32_copy_it_gives_the_same_list_too(self):
        y = self.signal(11)
        self.assertEqual(DSF._top_pad_windows(y, SR // 2, SR // 4), DSF._top_pad_windows_exact(y, SR // 2, SR // 4))

    def test_eight_at_most_loudest_first(self):
        y = self.signal(3)
        top = DSF._top_pad_windows(y, SR // 2, SR // 4)
        self.assertEqual(len(top), 8)
        self.assertEqual([r for r, _ in top], sorted((r for r, _ in top), reverse=True))
        self.assertEqual(len({s for _, s in top}), 8)
        self.assertTrue(all(0 <= s <= len(y) - SR // 2 for _, s in top))

    def test_windows_that_are_equally_loud_keep_their_order(self):
        y = np.zeros((SR * 10, 2))
        for k in range(10):
            y[k * SR:k * SR + SR // 2] = 0.3                      # ten windows of exactly the same loudness
        win, hop = SR // 2, SR
        self.assertEqual(DSF._top_pad_windows(y, win, hop, y.astype(np.float32)), DSF._top_pad_windows_exact(y, win, hop))

    def test_a_window_under_the_bar_is_left_out(self):
        y = np.zeros((SR * 4, 2))
        y[:SR // 2] = 1e-4                                        # under 2e-4
        y[SR:SR + SR // 2] = 0.5
        top = DSF._top_pad_windows(y, SR // 2, SR // 2)
        self.assertEqual([s for _, s in top], [SR])

    def test_silence_gives_nothing(self):
        self.assertEqual(DSF._top_pad_windows(np.zeros((SR * 10, 2)), SR // 2, SR // 4), [])
        with warnings.catch_warnings():                               # (the mean of no samples at all is a warning of numpy's)
            warnings.simplefilter("ignore")
            self.assertEqual(DSF._top_pad_windows(np.zeros((0, 2)), SR // 2, SR // 4), [])

    def test_a_signal_shorter_than_a_window_still_gives_its_one_window(self):
        y = np.full((100, 2), 0.2)
        top = DSF._top_pad_windows(y, SR // 2, SR // 4)
        self.assertEqual([s for _, s in top], [0])

    def test_a_signal_that_is_not_finite_does_not_raise(self):
        y = self.signal(5)
        y[1000, 0] = np.nan
        out = DSF._top_pad_windows(y, SR // 2, SR // 4, y.astype(np.float32))
        self.assertLessEqual(len(out), 8)


class TheKit(Base):
    def chops(self, **more):
        a = self.audio("a.wav", beats=32, **more)
        b = self.audio("b.wav", beats=32, freq=500.0, **more)
        return [stem(a), stem(b, role="vocal_chops")]

    def kit(self, stems=None, name="out", **more):
        return DSF.chop_kit(stems if stems is not None else self.chops(), BPM, self.out(name), **more)

    def test_every_pad_is_a_wav_that_is_not_silent_and_does_not_clip(self):
        pads, _ = self.kit()
        self.assertGreater(len(pads), 0)
        for p in pads:
            with self.subTest(pad=p["label"]):
                self.assertTrue(Path(p["path"]).is_file())
                self.assertEqual(Path(p["path"]).suffix, ".wav")
                data, rate = self.read(p["path"])
                peak = float(np.max(np.abs(data)))
                self.assertGreater(peak, 0.05)
                self.assertLess(peak, 0.99)
                self.assertTrue(np.isfinite(data).all())
                self.assertAlmostEqual(len(data) / rate, p["duration_sec"], delta=0.001)

    def test_the_pads_are_numbered_from_36_without_gaps_or_repeats(self):
        pads, _ = self.kit()
        self.assertEqual([p["midi_note"] for p in pads], list(range(36, 36 + len(pads))))
        self.assertEqual([p["pad_index"] for p in pads], list(range(len(pads))))
        self.assertEqual(len({p["path"] for p in pads}), len(pads))
        self.assertEqual(len({p["label"] for p in pads}), len(pads))

    def test_a_pad_says_what_it_is(self):
        pads, _ = self.kit(version_prefix="R7")
        for p in pads:
            self.assertTrue(p["label"].startswith("R7 "))
            self.assertEqual(p["flavor"], "chop")
            self.assertIn(p["role"], DSF.CHOP_ROLES)
            self.assertTrue(p["stem_id"])
        self.assertEqual({p["role"] for p in pads}, {"guitar_chops", "vocal_chops"})
        self.assertEqual(pads[0]["note_name"], DSF._midi_note_label(36))

    def test_the_notes_play_the_pads_and_lie_inside_the_clip(self):
        pads, notes = self.kit()
        pitches = {p["midi_note"] for p in pads}
        self.assertGreater(len(notes), 0)
        for n in notes:
            self.assertIn(n["pitch"], pitches)
            self.assertGreaterEqual(n["start_beat"], 0.0)
            self.assertGreater(n["length_beats"], 0.0)
            self.assertLessEqual(n["start_beat"] + n["length_beats"], 32 + 1e-3)
            self.assertEqual((n["velocity"], n["channel"]), (127, 0))
        self.assertEqual({n["pitch"] for n in notes}, pitches)           # every pad is played
        self.assertEqual(notes, sorted(notes, key=lambda n: (n["start_beat"], n["pitch"])))

    def test_a_note_is_as_long_as_its_pad(self):
        pads, notes = self.kit(self.chops()[:1])
        length = {p["midi_note"]: p["duration_sec"] / BEAT for p in pads}
        for n in notes:
            self.assertAlmostEqual(n["length_beats"], length[n["pitch"]], delta=0.03)

    def test_the_same_input_gives_the_same_kit(self):
        stems = self.chops()
        a_pads, a_notes = self.kit(stems, name="one")
        b_pads, b_notes = self.kit(stems, name="two")
        strip = lambda pads: [{k: v for k, v in p.items() if k != "path"} for p in pads]
        self.assertEqual(strip(a_pads), strip(b_pads))
        self.assertEqual(a_notes, b_notes)
        for a, b in zip(a_pads, b_pads):
            np.testing.assert_array_equal(self.read(a["path"])[0], self.read(b["path"])[0])

    def test_a_phrase_that_repeats_is_one_pad_played_again(self):
        loop = self.audio("loop.wav", beats=32, loop=2)               # the same two beats sixteen times
        pads, notes = self.kit([stem(loop)])
        # the first piece starts the stem and keeps its attack; the others follow a sound and fade in: two pads, sixteen notes
        self.assertEqual(len(pads), 2)
        self.assertEqual(len(notes), 16)
        self.assertEqual([n["pitch"] for n in notes], [36] + [37] * 15)
        self.assertEqual([n["start_beat"] for n in notes], [2.0 * k for k in range(16)])

    def test_no_more_than_five_pads_in_eight_go_to_the_chops(self):
        many = [stem(self.audio(f"s{i}.wav", beats=32, freq=150.0 + 40 * i)) for i in range(12)]
        for cap, room in ((64, 40), (16, 10), (8, 5)):
            with self.subTest(max_pads=cap):
                pads, notes = self.kit(many, name=f"cap{cap}", max_pads=cap)
                self.assertLessEqual(len(pads), room)
                self.assertEqual([p["midi_note"] for p in pads], list(range(36, 36 + len(pads))))
                self.assertTrue(all(n["pitch"] < 36 + len(pads) for n in notes))

    def test_a_section_start_is_never_played_across(self):
        a = self.audio("a.wav", beats=16)
        _, over = self.kit([stem(a)], name="free")
        self.assertTrue(any(n["start_beat"] < 3 < n["start_beat"] + n["length_beats"] - 1e-6 for n in over))
        _, notes = self.kit([stem(a)], name="broken", breaks=[3, 9])
        for n in notes:
            for b in (3, 9):
                self.assertFalse(n["start_beat"] + 1e-6 < b < n["start_beat"] + n["length_beats"] - 1e-6, (n, b))

    def test_where_the_players_put_the_beats_moves_the_notes(self):
        a = self.audio("a.wav", beats=8)
        played = [k + 0.5 for k in range(12)]
        _, plain = self.kit([stem(a)], name="plain")
        _, moved = self.kit([stem(a)], name="moved", played=played)
        self.assertEqual(len(plain), len(moved))
        self.assertAlmostEqual(moved[0]["start_beat"] - plain[0]["start_beat"], 0.5, delta=0.01)

    def test_gaps_in_the_playing_are_not_pads(self):
        a = self.audio("a.wav", beats=16, sounding=set(range(0, 4)) | set(range(12, 16)))
        pads, notes = self.kit([stem(a)])
        self.assertEqual(len(pads), 4)
        self.assertFalse(any(4 < n["start_beat"] < 11 for n in notes))

    def test_only_chop_stems_that_are_wanted_count(self):
        a = self.audio("a.wav", beats=8)
        for other in (stem(a, role="drums"), stem(a, muted_by_default=True), stem(a, role="bass"), stem(a, role="")):
            with self.subTest(stem=other):
                self.assertEqual(self.kit([other]), ([], []))

    def test_a_mono_stem_works_too(self):
        a = self.audio("mono.wav", beats=8, channels=1)
        pads, notes = self.kit([stem(a)])
        self.assertGreater(len(pads), 0)
        self.assertGreater(len(notes), 0)


class ShortAndSilentInput(Base):
    def kit(self, stems, **more):
        return DSF.chop_kit(stems, BPM, self.out(), **more)

    def test_no_stems_give_no_kit(self):
        self.assertEqual(self.kit([]), ([], []))

    def test_a_silent_stem_gives_no_kit(self):
        sf.write(str(self.dir / "quiet.wav"), np.zeros((SR * 4, 2), dtype="float32"), SR)
        self.assertEqual(self.kit([stem(self.dir / "quiet.wav")]), ([], []))

    def test_a_stem_of_almost_silence_gives_no_kit(self):
        sf.write(str(self.dir / "faint.wav"), np.full((SR * 4, 2), 5e-4, dtype="float32"), SR, subtype="FLOAT")
        self.assertEqual(self.kit([stem(self.dir / "faint.wav")]), ([], []))

    def test_a_stem_shorter_than_a_beat_does_not_raise(self):
        sf.write(str(self.dir / "tiny.wav"), (0.4 * np.ones((100, 2))).astype("float32"), SR)
        pads, notes = self.kit([stem(self.dir / "tiny.wav")])
        self.assertEqual(len(pads), len(set(n["pitch"] for n in notes)))

    def test_an_empty_file_and_a_missing_file_are_skipped(self):
        sf.write(str(self.dir / "empty.wav"), np.zeros((0, 2), dtype="float32"), SR)
        good = chop_stem(self.dir / "good.wav", 8)
        pads, _ = self.kit([stem(self.dir / "empty.wav"), stem(self.dir / "missing.wav"), stem(good)])
        self.assertGreater(len(pads), 0)
        self.assertEqual({p["stem_id"] for p in pads}, {f"guitar_chops-good"})

    def test_a_file_that_is_not_audio_is_skipped(self):
        (self.dir / "bad.wav").write_bytes(b"not audio")
        self.assertEqual(self.kit([stem(self.dir / "bad.wav"), {"role": "vocal_chops", "path": None}]), ([], []))

    def test_a_stem_with_a_sample_that_is_not_a_number_is_skipped(self):
        y = np.full((SR * 4, 2), 0.3, dtype="float32")
        y[10, 0] = np.nan
        sf.write(str(self.dir / "nan.wav"), y, SR, subtype="FLOAT")
        self.assertEqual(self.kit([stem(self.dir / "nan.wav")]), ([], []))

    def test_odd_tempos_and_pad_counts_do_not_raise(self):
        a = chop_stem(self.dir / "a.wav", 8)
        for bpm in (0, -5, float("nan"), float("inf"), None, "x", 5000):
            with self.subTest(bpm=bpm):
                DSF.chop_kit([stem(a)], bpm, self.out(), 64)
        for cap in (0, None, -3, 1, 1000):
            with self.subTest(max_pads=cap):
                pads, _ = DSF.chop_kit([stem(a)], BPM, self.out(), cap)
                self.assertLessEqual(len(pads), 40)

    def test_breaks_and_played_that_make_no_sense_do_not_raise(self):
        a = chop_stem(self.dir / "a.wav", 8)
        for played, breaks in (([0.0], [-1, 0, 99, 3]), ([5.0, 1.0, 0.0], None), ([], [2]), ([float(k) for k in range(100)], [])):
            with self.subTest(played=played, breaks=breaks):
                DSF.chop_kit([stem(a)], BPM, self.out(), played=played, breaks=breaks)


class SixtyFourPads(Base):
    def stems(self):
        return [stem(self.audio("g.wav", beats=32, freq=220.0)),
                stem(self.audio("v.wav", beats=32, freq=420.0), role="vocal_chops"),
                stem(self.audio("d.wav", beats=32, freq=90.0, amp=0.7), role="drums")]

    def full_kit(self, name="out", **more):
        stems = self.stems()
        out = self.out(name)
        chop_pads, notes = DSF.chop_kit(stems, BPM, out, 64)
        rest = DSF.extract_sample_pad_slices(stems, BPM, SR, out, 64, "R1", first_pad=len(chop_pads))
        return chop_pads, notes, rest

    def test_the_chops_and_the_slices_make_exactly_64_pads_from_note_36_to_99(self):
        chops, _, rest = self.full_kit()
        pads = chops + rest
        self.assertGreater(len(chops), 0)
        self.assertEqual(len(pads), 64)
        self.assertEqual([p["midi_note"] for p in pads], list(range(36, 100)))
        self.assertEqual([p["pad_index"] for p in pads], list(range(64)))

    def test_every_pad_of_the_full_kit_is_a_wav_that_is_not_silent_and_does_not_clip(self):
        chops, _, rest = self.full_kit()
        for p in chops + rest:
            with self.subTest(pad=p["midi_note"]):
                data, _ = self.read(p["path"])
                self.assertGreater(len(data), 0)
                self.assertTrue(np.isfinite(data).all())
                self.assertGreater(float(np.max(np.abs(data))), 0.01)
                self.assertLess(float(np.max(np.abs(data))), 1.0)

    def test_a_smaller_kit_asked_for_is_not_larger(self):
        out = self.out()
        stems = self.stems()
        pads = DSF.extract_sample_pad_slices(stems, BPM, SR, out, 16)
        self.assertEqual([p["midi_note"] for p in pads], list(range(36, 52)))

    def test_the_kit_is_never_larger_than_64(self):
        pads = DSF.extract_sample_pad_slices(self.stems(), BPM, SR, self.out(), 500)
        self.assertEqual(len(pads), 64)

    def test_nothing_to_cut_from_gives_no_pads(self):
        out = self.out()
        self.assertEqual(DSF.extract_sample_pad_slices([], BPM, SR, out), [])
        sf.write(str(self.dir / "quiet.wav"), np.zeros((SR * 4, 2), dtype="float32"), SR)
        self.assertEqual(DSF.extract_sample_pad_slices([stem(self.dir / "quiet.wav")], BPM, SR, out), [])
        self.assertEqual(DSF.extract_sample_pad_slices([stem(self.dir / "gone.wav")], BPM, SR, out), [])

    def test_a_very_short_stem_still_fills_the_kit(self):
        sf.write(str(self.dir / "tiny.wav"), (0.4 * np.ones((SR // 4, 2))).astype("float32"), SR)
        pads = DSF.extract_sample_pad_slices([stem(self.dir / "tiny.wav", role="drums")], BPM, SR, self.out(), 64)
        self.assertEqual(len(pads), 64)

    def test_the_same_input_gives_the_same_full_kit(self):
        a_chops, a_notes, a_rest = self.full_kit("one")
        b_chops, b_notes, b_rest = self.full_kit("two")
        strip = lambda pads: [{k: v for k, v in p.items() if k != "path"} for p in pads]
        self.assertEqual(strip(a_chops + a_rest), strip(b_chops + b_rest))
        self.assertEqual(a_notes, b_notes)
        for a, b in zip(a_rest, b_rest):
            np.testing.assert_array_equal(self.read(a["path"])[0], self.read(b["path"])[0])


class Scenes(Base):
    def scene(self, index, start_bar, end_bar):
        return {"index": index, "start_bar": start_bar, "end_bar": end_bar, "bars": end_bar - start_bar + 1, "clips": []}

    def notes_of(self, path):
        ppq, tracks, _ = IM.parse(Path(path).read_bytes())
        return ppq, IM._notes(tracks[0]["msgs"], ppq)

    NOTES = [
        {"pitch": 36, "start_beat": 0.0, "length_beats": 2.0, "velocity": 127, "channel": 0},
        {"pitch": 37, "start_beat": 5.0, "length_beats": 1.0, "velocity": 127, "channel": 0},
        {"pitch": 36, "start_beat": 8.0, "length_beats": 3.0, "velocity": 100, "channel": 0},
        {"pitch": 38, "start_beat": 15.0, "length_beats": 4.0, "velocity": 127, "channel": 0},       # runs over the end of bar 4
    ]

    def test_each_scene_gets_the_notes_of_its_section_as_a_clip(self):
        scenes = [self.scene(0, 1, 2), self.scene(1, 3, 4)]
        made = DSF.add_kit_to_scenes(scenes, self.NOTES, BPM, self.dir)
        self.assertEqual(made, 2)
        for sc in scenes:
            (clip,) = sc["clips"]
            self.assertEqual((clip["stem_id"], clip["role"], clip["bars"]), ("sample_kit", "sample_kit", sc["bars"]))
            self.assertTrue(Path(clip["path"]).is_file())
        self.assertEqual(Path(scenes[0]["clips"][0]["path"]).parent.name, "scene_01")
        self.assertEqual(Path(scenes[1]["clips"][0]["path"]).parent.name, "scene_02")

    def test_a_scene_starts_its_notes_at_its_own_beginning(self):
        scenes = [self.scene(0, 1, 2), self.scene(1, 3, 4)]
        DSF.add_kit_to_scenes(scenes, self.NOTES, BPM, self.dir)
        ppq, first = self.notes_of(scenes[0]["clips"][0]["path"])
        self.assertEqual([(b, k, v) for b, _l, k, v in first], [(0.0, 36, 127), (5.0, 37, 127)])
        _, second = self.notes_of(scenes[1]["clips"][0]["path"])
        self.assertEqual([(b, k, v) for b, _l, k, v in second], [(0.0, 36, 100), (7.0, 38, 127)])

    def test_a_note_that_runs_past_the_end_of_its_scene_is_cut_there(self):
        scenes = [self.scene(1, 3, 4)]
        DSF.add_kit_to_scenes(scenes, self.NOTES, BPM, self.dir)
        _, notes = self.notes_of(scenes[0]["clips"][0]["path"])
        last = notes[-1]
        self.assertEqual(last[2], 38)
        self.assertAlmostEqual(last[0] + last[1], 8.0, delta=0.01)          # the section is eight beats long

    def test_a_scene_without_notes_gets_no_clip(self):
        scenes = [self.scene(0, 1, 2), self.scene(1, 3, 4), self.scene(2, 5, 6)]
        made = DSF.add_kit_to_scenes(scenes, self.NOTES, BPM, self.dir)
        self.assertEqual(made, 2)
        self.assertEqual(scenes[2]["clips"], [])
        self.assertFalse((self.dir / "scenes" / "scene_03").exists())

    def test_no_notes_make_no_clips(self):
        scenes = [self.scene(0, 1, 2)]
        self.assertEqual(DSF.add_kit_to_scenes(scenes, [], BPM, self.dir), 0)
        self.assertEqual(DSF.add_kit_to_scenes([], self.NOTES, BPM, self.dir), 0)
        self.assertEqual(scenes[0]["clips"], [])

    def test_the_tempo_of_the_song_is_in_the_file(self):
        scenes = [self.scene(0, 1, 2)]
        DSF.add_kit_to_scenes(scenes, self.NOTES, 90.0, self.dir)
        ppq, tracks, state = IM.parse(Path(scenes[0]["clips"][0]["path"]).read_bytes())
        self.assertEqual(ppq, 960)
        self.assertAlmostEqual(IM._tempo(state, ppq)[0], 90.0, delta=0.01)

    def test_where_the_players_put_the_beats_sets_the_sections(self):
        # the second bar line was played half a beat late: a note at beat 4.25 belongs to bar 2, not to bar 1
        played = [0.0, 1.0, 2.0, 3.0, 4.5, 5.5, 6.5, 7.5, 8.5]
        early = {"pitch": 36, "start_beat": 4.25, "length_beats": 0.25, "velocity": 127, "channel": 0}
        scenes = [self.scene(0, 1, 1), self.scene(1, 2, 2)]
        DSF.add_kit_to_scenes(scenes, [early], BPM, self.dir, played=played)
        self.assertEqual(len(scenes[0]["clips"]), 1)
        self.assertEqual(scenes[1]["clips"], [])

    def test_a_tempo_that_makes_no_sense_does_not_raise(self):
        for bpm in (0, float("nan"), None):
            with self.subTest(bpm=bpm):
                scenes = [self.scene(0, 1, 2)]
                self.assertEqual(DSF.add_kit_to_scenes(scenes, self.NOTES, bpm, self.dir), 1)


class TheNotesOfTheRender(Base):
    def test_the_render_hands_over_the_notes_that_play_its_chop_pads(self):
        from hypnomix.app import daw_remix as DR
        sr = 22050
        t = np.arange(sr * 8) / sr
        gtr = self.dir / "Electric Guitar.wav"
        sig = 0.3 * np.sin(2 * math.pi * 330 * t) * (np.sin(2 * math.pi * 2.0 * t) > 0)
        sf.write(str(gtr), np.stack([sig, sig * 0.9], axis=1).astype("float32"), sr)
        res = DR.render_blended_stems({
            "genre": "sample_flip", "bpm": 120.0, "bars": 8, "sr": sr, "render_engine": "dsp",
            "out_dir": str(self.dir / "stems"), "host_audio_paths": [str(gtr)],
            "techniques": ["guitar_chops", "vocal_chops"], "vocal_paths": [str(gtr)],
            "add_to_session_scenes": True, "remix_version": 1,
        })
        self.assertTrue(res.get("ok"))
        notes, pads = res.get("microsample_midi_notes") or [], res["sample_pads"]
        self.assertGreater(len(notes), 0)
        self.assertEqual(len(pads), 64)
        self.assertEqual([p["midi_note"] for p in pads], list(range(36, 100)))
        chop_notes = {p["midi_note"] for p in pads if p["flavor"] == "chop"}
        self.assertTrue(chop_notes)
        for n in notes:
            self.assertIn(n["pitch"], chop_notes)
            self.assertGreaterEqual(n["start_beat"], 0.0)
        self.assertTrue(all(Path(p["path"]).is_file() for p in pads))
        for sc in res["scenes"]:
            self.assertTrue(all(Path(c["path"]).is_file() for c in sc["clips"]))


if __name__ == "__main__":
    unittest.main()
