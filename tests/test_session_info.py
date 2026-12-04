"""Tests for hypnomix.project.session_info: reading a commercial DAW's plain-text session-info export."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix import project as PJ
from hypnomix.project import session_info as SI


def _wav(path, secs=2.0, sr=48000, freq=220.0, amp=0.25):
    t = np.arange(int(round(secs * sr))) / sr
    y = (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    sf.write(str(path), y, sr)


def _minsec_export():
    return (
        "SESSION NAME:\tDemo Song\n"
        "SAMPLE RATE:\t48000.000000\n"
        "BIT DEPTH:\t24-bit\n"
        "SESSION START TIMECODE:\t00:00:00:00\n"
        "TIMECODE FORMAT:\t30 Frame\n"
        "TEMPO:\t120.000000\n"
        "METER:\t4/4\n"
        "\n"
        "F I L E S  I N  S E S S I O N\n"
        "Filename\tLocation\n"
        "Lead_01.wav\tAudio Files\n"
        "Drums_01.wav\tAudio Files\n"
        "\n"
        "O N L I N E  C L I P S  I N  S E S S I O N\n"
        "Clip Name\tSource File\n"
        "Lead_01-01\tLead_01.wav\n"
        "Drums_01\tDrums_01.wav\n"
        "\n"
        "P L U G - I N S  L I S T I N G\n"
        "MANUFACTURER\tPLUG-IN NAME\tVERSION\tFORMAT\tSTEMS\tNUMBER OF INSTANCES\n"
        "Stock\tEQ\t1.0\tNative\tMono\t1\n"
        "\n"
        "T R A C K  L I S T I N G\n"
        "TRACK NAME:\tLead\n"
        "COMMENTS:\tMain vocal\n"
        "USER DELAY:\t0 Samples\n"
        "STATE: Active\n"
        "CHANNEL \tEVENT   \tCLIP NAME                     \tSTART TIME    \tEND TIME      \tDURATION      \tSTATE\n"
        "1       \t1       \tLead_01-01                    \t00:01.500     \t00:03.500     \t00:02.000     \tUnmuted\n"
        "\n"
        "TRACK NAME:\tDrums\n"
        "STATE: Active Muted\n"
        "CHANNEL\tEVENT\tCLIP NAME\tSTART TIME\tEND TIME\tDURATION\tSTATE\n"
        "1\t1\tDrums_01\t00:00.000\t00:02.000\t00:02.000\tUnmuted\n"
        "\n"
        "M A R K E R S  L I S T I N G\n"
        "#   \tLOCATION     \tTIME REFERENCE    \tUNITS    \tNAME                             \tCOMMENTS\n"
        "1   \t00:00.000    \t0                 \tSamples  \tIntro                            \tStart\n"
        "2   \t00:04.000    \t192000            \tSamples  \tChorus                           \tLoud\n"
    )


def _timecode_export():
    return (
        "SESSION NAME:\tDemo TC\n"
        "SAMPLE RATE:\t48000.000000\n"
        "BIT DEPTH:\t24-bit\n"
        "SESSION START TIMECODE:\t01:00:00:00\n"
        "TIMECODE FORMAT:\t24 Frame\n"
        "\n"
        "TRACK LISTING\n"
        "TRACK NAME:\tLead\n"
        "STATE: Active\n"
        "CHANNEL\tEVENT\tREGION NAME\tSTART TIME\tEND TIME\tDURATION\tSTATE\n"
        "1\t1\tLead_01.wav\t01:00:02:12\t01:00:05:00\t00:00:02:12\tUnmuted\n"
        "\n"
        "MARKERS LISTING\n"
        "#\tLOCATION\tTIME REFERENCE\tUNITS\tNAME\tCOMMENTS\n"
        "1\t01:00:10:00\t480000\tSamples\tVerse\t\n"
    )


def _samples_export():
    return (
        "SESSION NAME:\tDemo Samples\n"
        "SAMPLE RATE:\t48000.000000\n"
        "BIT DEPTH:\t24-bit\n"
        "\n"
        "T R A C K  L I S T I N G\n"
        "TRACK NAME:\tBass\n"
        "STATE: Active\n"
        "CHANNEL\tEVENT\tCLIP NAME\tSTART TIME\tEND TIME\tDURATION\tSTATE\n"
        "1\t1\tBass_01.wav\t48000\t144000\t96000\tUnmuted\n"
        "\n"
        "M A R K E R S  L I S T I N G\n"
        "#\tLOCATION\tTIME REFERENCE\tUNITS\tNAME\tCOMMENTS\n"
        "1\t96000\t96000\tSamples\tDrop\t\n"
    )


def _bars_export():
    return (
        "SESSION NAME:\tDemo Bars\n"
        "SAMPLE RATE:\t44100.000000\n"
        "BIT DEPTH:\t24-bit\n"
        "TEMPO:\t120.000000\n"
        "TIME SIGNATURE:\t4/4\n"
        "\n"
        "T R A C K  L I S T I N G\n"
        "TRACK NAME:\tKeys\n"
        "STATE: Active\n"
        "CHANNEL\tEVENT\tCLIP NAME\tSTART TIME\tEND TIME\tDURATION\tSTATE\n"
        "1\t1\tKeys_01.wav\t2|1|000\t3|3|480\t1|2|480\tUnmuted\n"
        "\n"
        "M A R K E R S  L I S T I N G\n"
        "#\tLOCATION\tTIME REFERENCE\tUNITS\tNAME\tCOMMENTS\n"
        "1\t3|1|000\t176400\tSamples\tBridge\t\n"
    )


class TestSessionInfoReader(unittest.TestCase):
    def test_minsec_and_unknown_sections(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            _wav(d / "Lead_01.wav", secs=2.0)
            _wav(d / "Drums_01.wav", secs=2.0)
            txt = d / "Demo Song.txt"
            txt.write_text(_minsec_export(), encoding="utf-8")

            self.assertEqual(PJ.daw_of(txt), "session_info")
            self.assertEqual(PJ.daw_of(d), "session_info")

            p = PJ.load(txt)
            self.assertEqual(p.daw, "session_info")
            self.assertEqual(p.sample_rate, 48000)
            self.assertAlmostEqual(p.tempo, 120.0)
            self.assertEqual(len(p.tracks), 2)

            lead, drums = p.tracks
            self.assertEqual(lead.name, "Lead")
            self.assertFalse(lead.muted)
            self.assertEqual(len(lead.clips), 1)
            self.assertAlmostEqual(lead.clips[0].start, 1.5, places=3)
            self.assertAlmostEqual(lead.clips[0].length, 2.0, places=3)
            self.assertEqual(lead.clips[0].path.name, "Lead_01.wav")
            self.assertTrue(lead.clips[0].path.exists())

            self.assertEqual(drums.name, "Drums")
            self.assertTrue(drums.muted)
            self.assertAlmostEqual(drums.clips[0].start, 0.0, places=3)
            self.assertAlmostEqual(drums.clips[0].length, 2.0, places=3)

            self.assertEqual(len(p.markers), 2)
            self.assertEqual(p.markers[0].name, "Intro")
            self.assertAlmostEqual(p.markers[0].time, 0.0, places=3)
            self.assertEqual(p.markers[1].name, "Chorus")
            self.assertAlmostEqual(p.markers[1].time, 4.0, places=3)

            self.assertTrue(any("PLUG-INS LISTING" in w for w in p.warnings))

    def test_track_state_words_are_whole_words(self):
        """A track's STATE line is read word by word: "Unmuted" is not "muted", and a solo-safe track is not soloed.
        The real spelling a session-info export writes here has not been seen, so both spellings are read."""
        head = ("SESSION NAME:\tX\nSAMPLE RATE:\t48000\nBIT DEPTH:\t24-bit\n"
                "SESSION START TIMECODE:\t00:00:00:00\n\nTRACK LISTING\n")
        row = ("CHANNEL\tEVENT\tCLIP NAME\tSTART TIME\tEND TIME\tDURATION\tSTATE\n"
               "1\t1\tA\t00:00.000\t00:01.000\t00:01.000\tUnmuted\n\n")
        states = ["Unmuted", "Active Unmuted", "unmuted\tunsoloed", "Muted", "active muted", "MUTED",
                  "Active\tMuted", "Solo", "Solo Safe", "Inactive"]
        body = "".join(f"TRACK NAME:\tT{i}\nSTATE: {st}\n" + row for i, st in enumerate(states))
        with tempfile.TemporaryDirectory() as td:
            t = Path(td) / "s.txt"
            t.write_text(head + body, encoding="utf-8")
            tracks = SI.read(t).tracks
            self.assertEqual([x.muted for x in tracks],
                             [False, False, False, True, True, True, True, False, False, False])
            self.assertEqual([x.solo for x in tracks],
                             [False, False, False, False, False, False, False, True, False, False])
            self.assertEqual([x.active for x in tracks],
                             [True] * 9 + [False])

    def test_clip_state_column_words_are_whole_words(self):
        """The clip rows' own STATE column is read the same way."""
        head = ("SESSION NAME:\tX\nSAMPLE RATE:\t48000\nBIT DEPTH:\t24-bit\n"
                "SESSION START TIMECODE:\t00:00:00:00\n\nTRACK LISTING\nTRACK NAME:\tT\nSTATE: Active\n"
                "CHANNEL\tEVENT\tCLIP NAME\tSTART TIME\tEND TIME\tDURATION\tSTATE\n")
        rows = ("1\t1\tA\t00:00.000\t00:01.000\t00:01.000\tUnmuted\n"
                "1\t2\tB\t00:02.000\t00:03.000\t00:01.000\tMuted\n")
        with tempfile.TemporaryDirectory() as td:
            t = Path(td) / "s.txt"
            t.write_text(head + rows, encoding="utf-8")
            clips = SI.read(t).tracks[0].clips
            self.assertEqual([c.name for c in clips], ["A", "B"])
            self.assertEqual([c.muted for c in clips], [False, True])

    def test_timecode_format(self):
        with tempfile.TemporaryDirectory() as td:
            txt = Path(td) / "tc.txt"
            txt.write_text(_timecode_export(), encoding="utf-8")
            p = SI.read(txt)
            c = p.tracks[0].clips[0]
            # 01:00:02:12 - 01:00:00:00 at 24 fps = 2.5 s; end = 5.0 s -> length = 2.5 s
            self.assertAlmostEqual(c.start, 2.5, places=3)
            self.assertAlmostEqual(c.length, 2.5, places=3)
            self.assertEqual(len(p.markers), 1)
            self.assertAlmostEqual(p.markers[0].time, 10.0, places=3)

    def test_samples_format(self):
        with tempfile.TemporaryDirectory() as td:
            txt = Path(td) / "samples.txt"
            txt.write_text(_samples_export(), encoding="utf-8")
            p = SI.read(txt)
            c = p.tracks[0].clips[0]
            self.assertAlmostEqual(c.start, 1.0, places=4)
            self.assertAlmostEqual(c.length, 2.0, places=4)
            self.assertAlmostEqual(p.markers[0].time, 2.0, places=4)

    def test_bars_beats_format(self):
        with tempfile.TemporaryDirectory() as td:
            txt = Path(td) / "bars.txt"
            txt.write_text(_bars_export(), encoding="utf-8")
            p = SI.read(txt)
            c = p.tracks[0].clips[0]
            # At 120 BPM 4/4: 1 beat = 0.5 s, 1 bar = 2.0 s.
            # 2|1|000 = bar 2 beat 1 = 2.0 s.
            # 3|3|480 = bar 3 beat 3.5 = (2*4 + 2.5) * 0.5 = 5.25 s -> length = 3.25 s.
            self.assertAlmostEqual(c.start, 2.0, places=4)
            self.assertAlmostEqual(c.length, 3.25, places=4)
            self.assertAlmostEqual(p.markers[0].time, 4.0, places=4)

    def test_drop_frame_and_stereo_rows(self):
        txt = (
            "SESSION NAME:\tDemo DF\n"
            "SAMPLE RATE:\t48000.000000\n"
            "BIT DEPTH:\t24-bit\n"
            "SESSION START TIMECODE:\t00:00:58;00\n"
            "TIMECODE FORMAT:\t29.97 Drop Frame\n"
            "\n"
            "T R A C K  L I S T I N G\n"
            "TRACK NAME:\tPad\n"
            "STATE: Active\n"
            "CHANNEL\tEVENT\tCLIP NAME\tSTART TIME\tEND TIME\tDURATION\tSTATE\n"
            "1\t1\tPad_01\t00:01:00;02\t00:11:00;02\t00:10:00;00\tUnmuted\n"
            "2\t1\tPad_01\t00:01:00;02\t00:11:00;02\t00:10:00;00\tUnmuted\n"
        )
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "df.txt"
            f.write_text(txt, encoding="utf-8")
            p = SI.read(f)
            clips = p.tracks[0].clips
            self.assertEqual(len(clips), 1)
            # 60 frames of labels from 00:00:58;00 (labels 00:01:00;00 and ;01 do not exist), then 10 min of drop-frame labels
            self.assertAlmostEqual(clips[0].start, 2.002, places=2)
            self.assertAlmostEqual(clips[0].length, 600.0, places=2)

    def test_broken_file_refused_in_one_sentence(self):
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "broken.txt"
            bad.write_text("not a session info file at all\n", encoding="utf-8")
            with self.assertRaises(PJ.ProjectReadError) as ctx:
                PJ.load(bad)
            msg = str(ctx.exception)
            self.assertTrue(msg.startswith("not a readable session-info text export"))
            self.assertEqual(len(msg.splitlines()), 1)

            # Empty file too
            empty = Path(td) / "empty.txt"
            empty.write_text("", encoding="utf-8")
            with self.assertRaises(PJ.ProjectReadError):
                PJ.load(empty)

            # CLI exits with code 2 and one sentence, no traceback
            env = dict(os.environ, HOME=td, HYPNOMIX_HOME=f"{td}/hm",
                       HYPNOMIX_APP_HOME=f"{td}/app", HYPNOMIX_DISKCARE="off")
            r = subprocess.run([sys.executable, "-m", "hypnomix.cli", "project", str(bad)],
                               capture_output=True, text=True, encoding="utf-8", env=env)
            self.assertEqual(r.returncode, 2)
            self.assertNotIn("Traceback", r.stderr)
            self.assertIn("not a readable session-info text export", r.stderr)
            self.assertIn("open it in your DAW", r.stderr)

    def test_zero_or_empty_header_values_and_padded_bars(self):
        # A sample rate or tempo of 0 (or empty) falls back with a note instead of dividing by zero.
        rows = ("TRACK LISTING\nTRACK NAME:\tLead\nCHANNEL\tEVENT\tCLIP NAME\tSTART TIME\tEND TIME\tDURATION\tSTATE\n"
                "1\t1\tA\t{s}\t{e}\t{d}\tUnmuted\n")
        with tempfile.TemporaryDirectory() as td:
            z = Path(td) / "z.txt"
            z.write_text("SESSION NAME:\tX\nSAMPLE RATE:\t0\nBIT DEPTH:\t24-bit\nTEMPO:\t\n\n"
                         + rows.format(s="44100", e="88200", d="44100"), encoding="utf-8")
            p = SI.read(z)
            self.assertEqual(p.sample_rate, 44100)
            self.assertAlmostEqual(p.tracks[0].clips[0].start, 1.0, places=4)
            self.assertTrue(any("sample rate" in w for w in p.warnings))
            t = Path(td) / "t.txt"
            t.write_text("SESSION NAME:\tX\nSAMPLE RATE:\t48000\nBIT DEPTH:\t24-bit\n\nTEMPO MAP\nTEMPO:\t0\n\n"
                         + rows.format(s="2| 1| 000", e="3|1|000", d="1|0|000"), encoding="utf-8")
            pt = SI.read(t)
            self.assertFalse(any("tempo table" in w for w in pt.warnings), pt.warnings)
            c = pt.tracks[0].clips[0]
            self.assertAlmostEqual(c.start, 2.0, places=4)      # 120 BPM kept, padded bars|beats read
            self.assertAlmostEqual(c.length, 2.0, places=4)

    def test_tempo_table_bar_number_is_not_read_as_a_tempo(self):
        # "140 BPM at bar 97": a bar or location number falls in the same range as a tempo, so reading the first
        # number in range off the row read the session at 97 BPM. The column the header names decides.
        head = ("SESSION NAME:\tX\nSAMPLE RATE:\t48000.000000\nBIT DEPTH:\t24-bit\n"
                "SESSION START TIMECODE:\t00:00:00:00\n\nT E M P O\n\n")
        rows = ("\nTRACK LISTING\nTRACK NAME:\tLead\n"
                "CHANNEL\tEVENT\tCLIP NAME\tSTART TIME\tEND TIME\tDURATION\tSTATE\n"
                "1\t1\tA\t2|1|000\t3|1|000\t1|0|000\tUnmuted\n")
        with tempfile.TemporaryDirectory() as td:
            a = Path(td) / "a.txt"
            a.write_text(head + "BAR\tLOCATION\tTEMPO\n97\t97|1|000\t140.000000\n" + rows, encoding="utf-8")
            p = SI.read(a)
            self.assertAlmostEqual(p.tempo, 140.0, places=4)
            self.assertTrue(SI.extras(a)["tempo_given"])
            # and that tempo is what a bars|beats time is counted at: bar 2 is one 4/4 bar in at 140 BPM
            self.assertAlmostEqual(p.tracks[0].clips[0].start, 4 * 60.0 / 140.0, places=4)

            b = Path(td) / "b.txt"
            b.write_text(head + "BAR\tLOCATION\tTEMPO\n97\t97|1|000\t140.000000\n"
                         "129\t129|1|000\t95.000000\n" + rows, encoding="utf-8")
            pb = SI.read(b)
            self.assertAlmostEqual(pb.tempo, 140.0, places=4)      # the first row's tempo is the session's
            self.assertEqual(pb.tempo_changes, 2)

            d = Path(td) / "d.txt"                                  # the named column holds no readable tempo
            d.write_text(head + "BAR\tLOCATION\tTEMPO\n97\t97|1|000\t-\n" + rows, encoding="utf-8")
            pd = SI.read(d)
            self.assertAlmostEqual(pd.tempo, 120.0, places=4)       # not the bar number from the other column
            self.assertFalse(SI.extras(d)["tempo_given"])

            c = Path(td) / "c.txt"                                  # no column named Tempo to tell the two apart
            c.write_text(head + "97\t97|1|000\t140.000000\n" + rows, encoding="utf-8")
            pc = SI.read(c)
            self.assertAlmostEqual(pc.tempo, 120.0, places=4)       # nothing read, the fallback kept, and said so
            self.assertFalse(SI.extras(c)["tempo_given"])
            self.assertTrue(any("tempo table" in w for w in pc.warnings), pc.warnings)
            for other in (p, pb, pd):                               # and only there: not on a row it read, and
                # not when a named column simply held nothing readable
                self.assertFalse(any("tempo table" in w for w in other.warnings), other.warnings)

    def test_scan_folder_uses_session_info_reader(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "song"
            d.mkdir()
            _wav(d / "Lead_01.wav", secs=2.0, sr=48000, freq=261.63)
            _wav(d / "Drums_01.wav", secs=2.0, sr=48000, freq=110.0)
            (d / "Demo Song.txt").write_text(_minsec_export(), encoding="utf-8")
            out = Path(td) / "scan_out"
            env = dict(os.environ, HOME=td, HYPNOMIX_HOME=f"{td}/hm",
                       HYPNOMIX_APP_HOME=f"{td}/app", HYPNOMIX_USER_HOME=f"{td}/u",
                       HYPNOMIX_DISKCARE="off")
            r = subprocess.run(
                [sys.executable, "-m", "hypnomix.cli", "scan", str(d), "--out", str(out),
                 "--only", "files", "--only", "clips"],
                capture_output=True, text=True, encoding="utf-8", env=env,
            )
            self.assertEqual(r.returncode, 0, msg=r.stderr + "\n" + r.stdout)
            self.assertTrue((out / "REVIEW.md").exists())
            self.assertTrue((out / "findings.json").exists())
            scan_json = (out / "scan.json").read_text(encoding="utf-8")
            self.assertIn('"mode": "session_info"', scan_json)

    def test_full_length_track_exports_next_to_the_export(self):
        """The wiki's way: full-length track exports (named like the tracks) with the .txt beside them. The clip
        sources are not there, so each clip plays its own span of the track's export instead of being missing."""
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "song"
            d.mkdir()
            _wav(d / "Lead.wav", secs=6.0, sr=48000, freq=261.63)
            _wav(d / "Drums.wav", secs=6.0, sr=48000, freq=110.0)
            (d / "Demo Song.txt").write_text(_minsec_export(), encoding="utf-8")
            p = PJ.load(d)
            self.assertEqual(p.missing(), [])
            lead = p.track("Lead").clips[0]
            self.assertEqual(Path(lead.takes[0].path).name, "Lead.wav")
            self.assertAlmostEqual(lead.takes[0].offset, lead.start, places=6)   # its span of the export
            self.assertTrue(any("full-length track exports" in w for w in p.warnings))
            out = Path(td) / "scan_out"
            env = dict(os.environ, HOME=td, HYPNOMIX_HOME=f"{td}/hm", HYPNOMIX_APP_HOME=f"{td}/app",
                       HYPNOMIX_USER_HOME=f"{td}/u", HYPNOMIX_DISKCARE="off")
            r = subprocess.run([sys.executable, "-m", "hypnomix.cli", "scan", str(d), "--out", str(out),
                                "--only", "files"], capture_output=True, text=True, encoding="utf-8", env=env)
            self.assertEqual(r.returncode, 0, msg=r.stderr + "\n" + r.stdout)
            self.assertNotIn("missing-audio", (out / "findings.json").read_text(encoding="utf-8"))

    def test_edited_clip_without_offset_is_noted(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            _wav(d / "Lead_01.wav")
            _wav(d / "Drums_01.wav")
            (d / "Demo Song.txt").write_text(_minsec_export(), encoding="utf-8")
            p = SI.read(d / "Demo Song.txt")
            self.assertEqual(Path(p.track("Lead").clips[0].takes[0].path).name, "Lead_01.wav")
            self.assertTrue(any("no offset" in w for w in p.warnings))


if __name__ == "__main__":
    unittest.main()
