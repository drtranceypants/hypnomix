"""The song as it plays, not as its files lie on the disk: what the Remix Desk listens to and cuts from."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.app import daw_remix as DR
from hypnomix.app import daw_song_parts as SP
from tests import _timeouts

SR = 22050
PARTS_JS = (Path(DR.__file__).resolve().parent / "daw" / "js" / "song_parts.js").read_text(encoding="utf-8")


def tone(hz, seconds, level=0.3):
    t = np.arange(int(seconds * SR)) / SR
    return level * np.sin(2 * np.pi * hz * t)


def chord(notes, seconds):
    return sum(tone(440.0 * 2 ** ((n - 69) / 12), seconds, 0.12) + tone(880.0 * 2 ** ((n - 69) / 12), seconds, 0.03) for n in notes)


class Song(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)

    def wav(self, name, y):
        p = self.d / name
        p.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(p), np.asarray(y, dtype="float32"), SR, subtype="FLOAT")
        return str(p)

    def clip(self, path, name, start=0.0, offset=0.0, length=2.0, **kw):
        return {"path": path, "name": name, "track": name, "start_s": start, "offset_s": offset, "length_s": length, **kw}


class Sources(Song):
    def test_what_a_track_plays_is_told_by_its_name_then_by_its_file(self):
        f = self.wav("Kick In.wav", tone(60, 1))
        for name, vocal, want in (("Drums", False, "drums"), ("Lead Vocal", True, "vocals"), ("Bass", False, "harmonic"),
                                  ("Audio 1", False, "drums"), ("Rhodes", False, "harmonic")):
            self.assertEqual(SP.kind(self.clip(f, name, vocal=vocal)), want, name)

    def test_a_stereo_recording_kept_as_two_files_is_read_once_at_the_level_of_its_fader(self):
        left, right = self.wav("Keys%L.wav", tone(220, 3)), self.wav("Keys%R.wav", tone(220, 3))
        song = SP.clips([self.clip(left, "Keys", start=1.0, offset=0.5, paths=[left, right], gain_db=-6.0206)])
        mix, seconds = DR._load_and_sum_audio(SP.sources(song, SP.HARMONIC), sr=SR)
        self.assertAlmostEqual(seconds, 3.0, places=3)
        self.assertLess(float(np.max(np.abs(mix[: SR - 10]))), 1e-6)
        self.assertAlmostEqual(float(np.max(np.abs(mix))), 0.15, places=2)

    def test_files_that_are_gone_and_damaged_requests_are_left_out(self):
        good = self.wav("Pad.wav", tone(220, 1))
        song = SP.clips([self.clip(good, "Pad"), self.clip(str(self.d / "gone.wav"), "Keys"), "text", None, {"path": "\x00"},
                         self.clip(good, "Pad", muted=True), self.clip(good, "Pad", paths=[good, "/none.wav"])])
        self.assertEqual(len(song), 1)
        for bad in (None, "x", {}, 3):
            self.assertEqual(SP.clips(bad), [])
        self.assertEqual(SP.sources([self.clip(good, "Pad", start=-3.0, length=2.0)], SP.HARMONIC), [])
        cut = SP.sources([self.clip(good, "Pad", start=-0.5, length=1.0)], SP.HARMONIC)[0]
        self.assertEqual((cut["start_sec"], cut["src_offset_sec"], cut["length_sec"]), (0.0, 0.5, 0.5))


class Parts(Song):
    def test_each_part_is_written_at_the_clips_places(self):
        y = np.concatenate([tone(220, 1), tone(440, 1)])
        f, vox = self.wav("take.wav", y), self.wav("vox.wav", tone(330, 4))
        song = SP.clips([self.clip(f, "Guitar", start=2.0, offset=1.0, length=1.0), self.clip(f, "Guitar", start=0.0, length=1.0),
                         self.clip(f, "Guitar 2"), self.clip(f, "Piano", keep=True),
                         self.clip(vox, "Lead", vocal=True), self.clip(vox, "Harm", vocal=True, start=1.0)])
        files, voices, refused = SP.write_parts(song, self.d / "out", SR, 4.0)
        self.assertEqual([Path(p).name for p in files], ["Guitar.wav", "vocals Lead.wav", "Harm.wav"],
                         "one guitar is enough to cut from, every voice counts, a track not to be touched is not used")
        self.assertEqual([Path(p).name for p in voices], ["vocals Lead.wav", "Harm.wav"])
        self.assertEqual(refused, 0)
        got = sf.read(files[0])[0][:, 0]
        self.assertEqual(len(got), 4 * SR)

        def hz(a):
            return np.argmax(np.abs(np.fft.rfft(a[:SR]))) * 1.0
        self.assertEqual((hz(got), hz(got[2 * SR:])), (220.0, 440.0))
        self.assertLess(float(np.max(np.abs(got[SR + 5: 2 * SR - 5]))), 1e-6)

    def test_a_separated_stem_is_not_cut_from_unless_it_may_be(self):
        f = self.wav("stems/song_ab12_0123abcdef/Guitar.wav", tone(220, 2))
        song = SP.clips([self.clip(f, "Guitar")])
        self.assertEqual(SP.write_parts(song, self.d / "a", SR, 2.0, DR._is_separated), ([], [], 1))
        self.assertEqual(len(SP.write_parts(song, self.d / "b", SR, 2.0)[0]), 1)


class TheRemixHearsTheSong(Song):
    def song(self):
        """8 bars of E major at 120 in clips cut from the middle of a longer take, and a voice that comes in at bar 3."""
        bars = [chord(n, 2.0) for n in ((52, 64, 68, 71), (57, 64, 69, 73), (59, 63, 66, 71), (52, 64, 68, 71))]
        take = np.concatenate([chord((53, 65, 68, 72), 4.0), *bars, *bars, chord((53, 65, 68, 72), 4.0)])
        left, right = self.wav("interchange/s/audiofiles/Take%L.wav", take), self.wav("interchange/s/audiofiles/Take%R.wav", take)
        vox = self.wav("interchange/s/audiofiles/Vox.wav", tone(330, 8, 0.4))
        return [self.clip(left, "Piano", start=0.0, offset=4.0, length=8.0, paths=[left, right]),
                self.clip(left, "Piano", start=8.0, offset=12.0, length=8.0, paths=[left, right]),
                self.clip(vox, "Lead Vocal", start=4.0, length=8.0, vocal=True)]

    def test_the_scan_reads_the_clips_not_the_files(self):
        got = DR.analyze_song({"bpm": 120.0, "bars": 8, "host_mix": self.song(), "session_dir": str(self.d)})["blueprint"]
        self.assertTrue(got["detected_from_audio"])
        self.assertEqual((got["root"], got["scale"].lower()), ("E", "major"), got["chords"])
        self.assertEqual([c["root_pc"] for c in got["bar_chords"]][:4], [4, 9, 11, 4])

    def test_a_song_with_nothing_to_listen_to_says_so(self):
        got = DR.analyze_song({"bpm": 120.0, "bars": 8, "host_mix": self.song()[2:]})
        self.assertFalse(got["blueprint"]["detected_from_audio"])
        self.assertEqual(got["source"], "metadata")

    def test_the_render_cuts_from_the_clips_and_leaves_no_working_files_named(self):
        song = self.song()
        out = DR.render_blended_stems({
            "genre": "sample_flip", "bpm": 120.0, "bars": 8, "sr": SR, "render_engine": "dsp", "out_dir": str(self.d / "stems"),
            "host_mix": song, "techniques": ["vocal_chops", "guitar_chops", "reverse_pad_swells"], "generation_policy": "sample_only",
            "staged_intro_outro": False, "sparse_micro_samples": False, "add_to_session_scenes": False, "judge_mix": False,
            "generate_sample_pads": False, "speed_mode": "fast"})
        self.assertNotIn("sample_flip_warning", out)
        self.assertEqual(out.get("separated_left_out"), 0)
        flips = {s["role"]: s for s in out["sample_flip_stems"]}
        self.assertIn("vocal_chops", flips)
        self.assertGreater(flips["vocal_chops"]["peak_dbfs"], -40.0)
        self.assertNotIn("hypnomix-work-", json.dumps(out, default=str))


class ThePage(unittest.TestCase):
    def test_notes_are_counted_from_the_start_of_the_song(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node required")
        script = r"""
const window = {}, HX = window.HX = { S: { session: { path: '/m/Song/Song.ardour' } },
  loadClipNotes: async (c) => { c.notes = [{ pitch: 40, t: 1, len: 0.5, vel: 90 }]; } };
""" + PARTS_JS + r"""
const tracks = [
  { id: 1, name: 'Keys', kind: 'midi', clips: [ { id: 'a', kind: 'midi', start: 8, len: 4, notes: [{ pitch: 60, t: 2, len: 1, vel: 100 }] },
                                                { id: 'b', kind: 'midi', real: true, start: 16, len: 4 } ] },
  { id: 2, name: 'Drums', kind: 'midi', mute: true, clips: [ { id: 'c', kind: 'midi', start: 0, len: 4, notes: [{ pitch: 36, t: 0, len: 1 }] } ] },
  { id: 3, name: 'Piano', kind: 'audio', clips: [] },
];
(async () => console.log(JSON.stringify([await HX.songParts.notes(tracks, { bucket: (t) => t.name }), HX.songParts.folder()])))();
"""
        out = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60))
        self.assertEqual(out.returncode, 0, out.stderr)
        notes, folder = json.loads(out.stdout)
        self.assertEqual(notes, {"Keys": [{"pitch": 60, "start": 10, "dur": 1, "vel": 100}, {"pitch": 40, "start": 17, "dur": 0.5, "vel": 90}]})
        self.assertEqual(folder, "/m/Song")


if __name__ == "__main__":
    unittest.main()
