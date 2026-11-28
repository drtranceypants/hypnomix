"""Importing a standard MIDI file keeps every channel message, so an MPE clip comes across whole."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from hypnomix import project as PJ
from hypnomix.project import import_midi, import_project, mpe
from tests import mpe_testset as T


def vlq(n):
    return import_midi._vlq(n)


def mtrk(items):
    """[(delta, bytes)] -> an MTrk chunk."""
    body = b"".join(vlq(d) + m for d, m in items) + b"\x00\xff\x2f\x00"
    return b"MTrk" + len(body).to_bytes(4, "big") + body


def mthd(fmt, ntrk, ppq=480):
    return b"MThd" + (6).to_bytes(4, "big") + fmt.to_bytes(2, "big") + ntrk.to_bytes(2, "big") + ppq.to_bytes(2, "big")


def meta(kind, data):
    return b"\xff" + bytes((kind,)) + vlq(len(data)) + data


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.tmp = Path(self._t.name)

    def run_import(self, data, name="song.mid"):
        src = self.tmp / name
        src.write_bytes(data)
        out = self.tmp / "out"
        with contextlib.redirect_stdout(io.StringIO()):
            f, rep, _ = import_project.convert(src, out)
        return f, rep

    def mid_of(self, session):
        found = sorted(Path(session).parent.rglob("*.mid"))
        self.assertEqual(len(found), 1, found)
        return found[0]


class Mpe(Base):
    def setUp(self):
        super().setUp()
        self.data = T.smf(T.clean())
        self.f, self.rep = self.run_import(self.data)

    def test_messages_kept_event_for_event(self):
        got = T.events_of(self.mid_of(self.f))
        want = T.events_of(self.data)
        self.assertEqual(got, want)
        for tick in T.PROBES:
            want_at = sorted(({k: v for k, v in d.items() if k != "semitones"} for d in T.expected(tick)),
                             key=lambda d: (d["ch"], d["key"]))
            self.assertEqual(T.state_at(got, tick), want_at, tick)

    def test_values_hold_between_points(self):
        p = PJ.load(self.f)
        findings, _ = mpe.checks(p)
        self.assertFalse([x for x in findings if x["kind"] == "glide"], findings)
        styles = [s for s in p.native.iter("InterpolationStyle") if s.get("style") == "Discrete"]
        params = {s.get("parameter") for s in styles}
        for prm in ("midi-pitch-bender-1", "midi-channel-pressure-2", "midicc-3-74"):
            self.assertIn(prm, params)

    def test_report_says_mpe(self):
        text = self.rep.read_text(encoding="utf-8")
        self.assertIn("This track looks like MPE (per-note bend, pressure and slide).", text)
        self.assertIn("CC 74", text)


class Control(Base):
    def test_plain_controllers_kept(self):
        data = T.smf(T.control())
        f, rep = self.run_import(data)
        self.assertEqual(T.events_of(self.mid_of(f)), T.events_of(data))
        self.assertNotIn("looks like MPE", rep.read_text(encoding="utf-8"))
        kept = {(m[0] & 0xF0, m[1]) for _, m in T.events_of(self.mid_of(f))}
        self.assertIn((0xB0, 1), kept)
        self.assertIn((0xB0, 64), kept)
        self.assertIn((0xE0, T.CENTRE & 0x7F), kept)


class Format1(Base):
    def test_two_named_tracks_and_tempo(self):
        tempo = mtrk([(0, meta(0x51, (60000000 // 150).to_bytes(3, "big"))), (0, meta(0x58, bytes((3, 2, 24, 8))))])
        lead = mtrk([(0, meta(0x03, b"Lead")), (0, b"\x90\x3c\x64"), (480, b"\x80\x3c\x40")])
        bass = mtrk([(0, meta(0x03, b"Bass")), (0, b"\x91\x30\x50"), (960, b"\x81\x30\x40")])
        data = mthd(1, 3) + tempo + lead + bass
        model = import_midi.read(self._write(data))
        self.assertEqual([t["name"] for t in model["tracks"]], ["Lead", "Bass"])
        self.assertAlmostEqual(model["bpm"], 150.0, places=3)
        self.assertEqual((model["num"], model["den"]), (3, 4))
        f, _ = self.run_import(data)
        names = [t.name for t in PJ.load(f).tracks if t.name != "Master"]
        self.assertEqual(names, ["Lead", "Bass"])

    def test_unnamed_track_gets_a_number(self):
        model = import_midi.read(self._write(mthd(0, 1) + mtrk([(0, b"\x90\x3c\x64"), (240, b"\x80\x3c\x40")])))
        self.assertEqual(model["tracks"][0]["name"], "MIDI 1")
        self.assertEqual(model["tracks"][0]["midi"][0]["length"], 1.0)

    def _write(self, data):
        p = self.tmp / "x.mid"
        p.write_bytes(data)
        return p


class Refused(Base):
    def refuse(self, data):
        src = self.tmp / "bad.mid"
        src.write_bytes(data)
        out = self.tmp / "out"
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stdout(io.StringIO()):
            import_project.convert(src, out)
        self.assertFalse(out.exists() and any(out.iterdir()))
        return str(cm.exception)

    def test_format_2(self):
        msg = self.refuse(mthd(2, 1) + mtrk([(0, b"\x90\x3c\x64")]))
        self.assertIn("format 2", msg)
        self.assertIn("nothing was written", msg)

    def test_truncated(self):
        data = T.smf(T.clean())
        self.assertIn("cut off", self.refuse(data[:len(data) - 40]))

    def test_smpte(self):
        self.assertIn("SMPTE", self.refuse(mthd(0, 1, 0xE728) + mtrk([(0, b"\x90\x3c\x64")])))


class Limits(Base):
    def test_too_many_events_are_refused_before_anything_is_built(self):
        from unittest import mock
        data = mthd(0, 1) + mtrk([(0, b"\x90\x3c\x64")] + [(1, b"\xe0\x00\x40")] * 50 + [(1, b"\x80\x3c\x00")])
        with mock.patch.object(mpe, "MAX_EVENTS", 20), mock.patch.object(import_midi, "track_smf") as built:
            with self.assertRaises(ValueError) as cm:
                import_midi.parse(data)
        self.assertIn("more than 20 events", str(cm.exception))
        built.assert_not_called()

    def test_a_long_gap_left_by_meta_events_is_still_a_file_that_reads(self):
        far = 0x0FFFFFFF
        data = mthd(0, 1) + mtrk([(far, meta(0x01, b"a")), (far, meta(0x01, b"b")), (0, b"\x90\x3c\x64"),
                                  (10, b"\x80\x3c\x00")])
        ppq, tracks, _ = import_midi.parse(data)
        smf = import_midi.track_smf(tracks[0]["msgs"], ppq, tracks[0]["last"])
        ev = mpe.read_smf(smf).events
        self.assertEqual([(e[0], e[1]) for e in ev if e[1] in ("on", "off")], [(2 * far, "on"), (2 * far + 10, "off")])
        self.assertFalse(mpe.looks_like_mpe(smf))

    def test_a_big_file_is_written_quickly(self):
        import time
        msgs = [(k, bytes((0xE1, k & 0x7F, 64))) for k in range(300000)]
        t0 = time.time()
        smf = import_midi.track_smf(msgs, 480, 300000)
        self.assertLess(time.time() - t0, 20)
        self.assertEqual(len(mpe.read_smf(smf).events), 300000)


class Cli(Base):
    def test_main_writes_session_and_report(self):
        src = self.tmp / "clip.mid"
        src.write_bytes(T.smf(T.clean()))
        out = self.tmp / "new"
        with contextlib.redirect_stdout(io.StringIO()):
            import_project.main([str(src), str(out)])
        self.assertTrue(list(out.glob("*.ardour")))
        report = (out / "IMPORT-REPORT.md").read_text(encoding="utf-8")
        self.assertIn("looks like MPE", report)


if __name__ == "__main__":
    unittest.main()
