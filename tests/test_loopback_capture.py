"""Tests for cross-platform loopback capture device selection (Mac BlackHole, Windows WASAPI)."""
import contextlib
import inspect
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from hypnomix.live import loop


class _FakeWasapiSettings:
    def __init__(self, exclusive=False, auto_convert=False, explicit_sample_format=False):
        self.exclusive = exclusive
        self.auto_convert = auto_convert
        self.explicit_sample_format = explicit_sample_format


class _FakeSD:
    WasapiSettings = _FakeWasapiSettings

    def __init__(self, devices, hostapis=None):
        self._devices = list(devices)
        self._hostapis = list(hostapis or [])
        self.stream_kwargs = None

    def query_devices(self, idx=None):
        return self._devices if idx is None else self._devices[idx]

    def query_hostapis(self):
        return self._hostapis

    def InputStream(self, **kwargs):
        self.stream_kwargs = kwargs
        cb = kwargs["callback"]

        class _Stream:
            def start(self):
                class _Status:
                    input_overflow = False
                cb(np.zeros((kwargs["samplerate"] // 10, kwargs["channels"]), dtype=np.float32),
                   kwargs["samplerate"] // 10, None, _Status())

            def stop(self):
                pass

            def close(self):
                pass

        return _Stream()


class LoopbackDeviceSelection(unittest.TestCase):
    def test_mac_finds_blackhole(self):
        sd = _FakeSD([
            {"name": "Built-in Output", "max_input_channels": 0, "max_output_channels": 2, "default_samplerate": 48000.0},
            {"name": "BlackHole 2ch", "max_input_channels": 2, "max_output_channels": 2, "default_samplerate": 44100.0},
        ])
        dev, sr, extra = loop.pick_loopback_device(sd, platform="darwin")
        self.assertEqual(dev, 1)
        self.assertEqual(sr, 44100)
        self.assertIsNone(extra)

    def test_mac_missing_blackhole_refuses_in_one_sentence_exit_2(self):
        sd = _FakeSD([
            {"name": "Built-in Microphone", "max_input_channels": 1, "max_output_channels": 0, "default_samplerate": 48000.0},
        ])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as c:
                loop.pick_loopback_device(sd, platform="darwin")
        self.assertEqual(c.exception.code, 2)
        msg = err.getvalue().strip()
        self.assertIn("BlackHole 2ch", msg)
        self.assertEqual(len(msg.splitlines()), 1)
        self.assertEqual(msg.count("."), 1)

    @staticmethod
    def _win_devices(default_out=2):
        return _FakeSD(
            devices=[
                {"name": "Speakers (MME)", "hostapi": 0, "max_input_channels": 0, "max_output_channels": 2, "default_samplerate": 44100.0},
                {"name": "Speakers (Demo Audio)", "hostapi": 1, "max_input_channels": 0, "max_output_channels": 2, "default_samplerate": 48000.0},
                {"name": "Headphones (Demo Audio)", "hostapi": 1, "max_input_channels": 0, "max_output_channels": 2, "default_samplerate": 44100.0},
                {"name": "Speakers (Demo Audio) [Loopback]", "hostapi": 1, "max_input_channels": 2, "max_output_channels": 0, "default_samplerate": 48000.0},
                {"name": "Headphones (Demo Audio) [Loopback]", "hostapi": 1, "max_input_channels": 2, "max_output_channels": 0, "default_samplerate": 44100.0},
            ],
            hostapis=[
                {"name": "MME", "default_output_device": 0},
                {"name": "Windows WASAPI", "default_output_device": default_out},
            ],
        )

    def test_windows_picks_loopback_of_default_wasapi_output(self):
        sd = self._win_devices(default_out=2)
        dev, sr, extra = loop.pick_loopback_device(sd, platform="win32")
        self.assertEqual(dev, 4)           # the loopback input, never the output device itself
        self.assertEqual(sr, 44100)
        self.assertIsInstance(extra, _FakeWasapiSettings)
        self.assertTrue(extra.auto_convert)

    def test_windows_default_output_name_that_prefixes_another_picks_its_own_loopback(self):
        sd = _FakeSD(
            devices=[
                {"name": "Speakers", "hostapi": 0, "max_input_channels": 0, "max_output_channels": 2, "default_samplerate": 48000.0},
                {"name": "Speakers (USB Demo)", "hostapi": 0, "max_input_channels": 0, "max_output_channels": 2, "default_samplerate": 44100.0},
                {"name": "Speakers (USB Demo) [Loopback]", "hostapi": 0, "max_input_channels": 2, "max_output_channels": 0, "default_samplerate": 44100.0},
                {"name": "Speakers [Loopback]", "hostapi": 0, "max_input_channels": 2, "max_output_channels": 0, "default_samplerate": 48000.0},
            ],
            hostapis=[{"name": "Windows WASAPI", "default_output_device": 0}],
        )
        dev, sr, _ = loop.pick_loopback_device(sd, platform="win32")
        self.assertEqual(dev, 3)
        self.assertEqual(sr, 48000)

    def test_windows_falls_back_to_first_loopback_when_no_default(self):
        sd = self._win_devices(default_out=-1)
        dev, sr, extra = loop.pick_loopback_device(sd, platform="win32")
        self.assertEqual(dev, 3)
        self.assertEqual(sr, 48000)
        self.assertIsInstance(extra, _FakeWasapiSettings)

    def test_windows_output_without_loopback_input_refuses_in_one_sentence_exit_2(self):
        sd = _FakeSD(
            devices=[
                {"name": "Speakers (MME)", "hostapi": 0, "max_input_channels": 0, "max_output_channels": 2, "default_samplerate": 44100.0},
                {"name": "Speakers (Demo Audio)", "hostapi": 1, "max_input_channels": 0, "max_output_channels": 2, "default_samplerate": 48000.0},
            ],
            hostapis=[
                {"name": "MME", "default_output_device": 0},
                {"name": "Windows WASAPI", "default_output_device": 1},
            ],
        )
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as c:
                loop.pick_loopback_device(sd, platform="win32")
        self.assertEqual(c.exception.code, 2)
        msg = err.getvalue().strip()
        self.assertIn("WASAPI", msg)
        self.assertEqual(len(msg.splitlines()), 1)
        self.assertEqual(msg.count("."), 1)

    def test_windows_explicit_device_name_matches_loopback_input(self):
        sd = self._win_devices()
        dev, sr, extra = loop.pick_loopback_device(sd, device="Headphones", platform="win32")
        self.assertEqual(dev, 4)
        self.assertEqual(sr, 44100)
        self.assertIsInstance(extra, _FakeWasapiSettings)

    def test_other_platform_without_device_refuses_in_one_sentence_exit_2(self):
        sd = _FakeSD([])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as c:
                loop.pick_loopback_device(sd, platform="linux")
        self.assertEqual(c.exception.code, 2)
        msg = err.getvalue().strip()
        self.assertEqual(len(msg.splitlines()), 1)
        self.assertEqual(msg.count("."), 1)

    def test_recorder_passes_wasapi_extra_settings_on_windows_and_callers_unchanged(self):
        sd = _FakeSD(
            devices=[
                {"name": "Speakers (Demo Audio)", "hostapi": 0, "max_input_channels": 0, "max_output_channels": 2, "default_samplerate": 48000.0},
                {"name": "Speakers (Demo Audio) [Loopback]", "hostapi": 0, "max_input_channels": 2, "max_output_channels": 0, "default_samplerate": 48000.0},
            ],
            hostapis=[{"name": "Windows WASAPI", "default_output_device": 0}],
        )
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict("sys.modules", {"sounddevice": sd}), \
                mock.patch.object(loop, "_platform", return_value="win32"):
            wav = Path(td) / "cap.wav"
            rec = loop.record(0.05, wav)
            rec.wait()
            self.assertTrue(wav.exists())
            self.assertEqual(sd.stream_kwargs["device"], 1)
            self.assertIsInstance(sd.stream_kwargs["extra_settings"], _FakeWasapiSettings)

        # Verify chain.verify still calls loop.record with only (secs, wav) — no caller changes needed.
        from hypnomix.engineer import chain
        src = inspect.getsource(chain.verify)
        self.assertIn("from hypnomix.live.loop import record as rec_start", src)
        self.assertIn("rec_start(secs + 3, wav)", src)


if __name__ == "__main__":
    unittest.main()
