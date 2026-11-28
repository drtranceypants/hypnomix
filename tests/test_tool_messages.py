"""Tests for CLI help and empty-state messages (doctor, tonal)."""
import contextlib
import gzip
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.ears import tonal
from hypnomix.session import doctor


MINIMAL_ALS = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b'<Ableton><LiveSet><MasterTrack><DeviceChain><Mixer>'
    b'<Tempo><Manual Value="120"/></Tempo>'
    b'</Mixer></DeviceChain></MasterTrack></LiveSet></Ableton>'
)


class DoctorMessages(unittest.TestCase):
    def test_doctor_help_includes_description_and_argument_help(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["hypnomix doctor", "--help"]), \
                contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as cm:
                doctor.main()
        self.assertEqual(cm.exception.code, 0)
        text = out.getvalue()
        self.assertIn("Automatic first-pass diagnosis", text)
        self.assertIn("hypnomix diagnose", text)        # `hypnomix doctor` is the install check, not this
        self.assertNotIn("hypnomix doctor", text)
        self.assertIn("--bars", text)
        self.assertIn("loudest", text.lower())

    def test_doctor_missing_live_explains_what_was_tried_and_what_to_do(self):
        with tempfile.TemporaryDirectory() as d:
            als = Path(d) / "song.als"
            als.write_bytes(gzip.compress(MINIMAL_ALS))
            wav = Path(d) / "bounce.wav"
            wav.write_bytes(b"")
            fake_live = mock.MagicMock()
            fake_live.ping.return_value = False
            with mock.patch.object(sys, "argv", ["hypnomix doctor", str(als), str(wav)]), \
                    mock.patch.object(doctor, "Live", return_value=fake_live):
                with self.assertRaises(SystemExit) as cm:
                    doctor.main()
        msg = str(cm.exception).lower()
        self.assertIn("osc", msg)
        self.assertIn("open", msg)
        self.assertIn("remote script", msg)


class TonalListEmptyState(unittest.TestCase):
    def test_tonal_list_prints_how_to_build_when_empty(self):
        with tempfile.TemporaryDirectory() as d:
            out = io.StringIO()
            with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": d}), \
                    contextlib.redirect_stdout(out):
                tonal.main(["list"])
        text = out.getvalue().strip()
        self.assertTrue(text, "expected an empty-state message when no tonal targets exist")
        self.assertIn("hypnomix tonal build", text)


if __name__ == "__main__":
    unittest.main()
