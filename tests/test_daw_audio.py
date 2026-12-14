"""Unit tests for hypnomix.app.daw_audio."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from hypnomix.app import daw_audio


SAMPLE_PROFILER_OUTPUT = json.dumps(
    {
        "SPAudioDataType": [
            {
                "_name": "coreaudio_device",
                "_items": [
                    {
                        "_name": "BlackHole 2ch",
                        "coreaudio_device_input": 2,
                        "coreaudio_device_output": 2,
                        "coreaudio_device_srate": 48000,
                        "coreaudio_device_transport": "coreaudio_device_type_virtual",
                    },
                    {
                        "_name": "MacBook Pro Microphone",
                        "coreaudio_default_audio_input_device": "spaudio_yes",
                        "coreaudio_device_input": 1,
                        "coreaudio_device_srate": 48000,
                        "coreaudio_device_transport": "coreaudio_device_type_builtin",
                    },
                    {
                        "_name": "MacBook Pro Speakers",
                        "coreaudio_default_audio_output_device": "spaudio_yes",
                        "coreaudio_device_output": 2,
                        "coreaudio_device_srate": 48000,
                        "coreaudio_device_transport": "coreaudio_device_type_builtin",
                    },
                    {
                        "_name": "USB Audio Interface 2x2",
                        "coreaudio_device_input": 2,
                        "coreaudio_device_output": 2,
                        "coreaudio_device_srate": 96000,
                        "coreaudio_device_transport": "coreaudio_device_type_usb",
                    },
                    {
                        "_name": "External Headphones",
                        "coreaudio_device_output": 2,
                        "coreaudio_device_srate": 48000,
                        "coreaudio_device_transport": "coreaudio_device_type_builtin",
                    },
                    {
                        "_name": "Mono Headphone Mic",
                        "coreaudio_device_input": 1,
                        "coreaudio_device_output": 1,
                        "coreaudio_device_srate": 44100,
                        "coreaudio_device_transport": "coreaudio_device_type_bluetooth",
                    },
                    {
                        "_name": "Multi-Output Device",
                        "coreaudio_device_output": 2,
                        "coreaudio_device_transport": "coreaudio_device_type_unknown",
                    },
                ],
            }
        ]
    }
)


def _completed(stdout: str = "", returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["/usr/sbin/system_profiler", "SPAudioDataType", "-json"],
        returncode=returncode,
        stdout=stdout,
        stderr="",
    )


class TestSystemAudioDevices(unittest.TestCase):
    def setUp(self) -> None:
        daw_audio.clear_device_cache()

    def tearDown(self) -> None:
        daw_audio.clear_device_cache()

    def test_parse_macos_devices_and_headphone_candidates(self) -> None:
        with (
            mock.patch.object(daw_audio.sys, "platform", "darwin"),
            mock.patch.object(daw_audio.subprocess, "run", return_value=_completed(SAMPLE_PROFILER_OUTPUT)) as run_mock,
        ):
            devices = daw_audio.list_system_audio_devices()

        self.assertEqual(run_mock.call_count, 1)
        self.assertEqual(len(devices), 7)

        by_name = {d["name"]: d for d in devices}

        bh = by_name["BlackHole 2ch"]
        self.assertEqual(bh["inputs"], 2)
        self.assertEqual(bh["outputs"], 2)
        self.assertEqual(bh["sample_rate"], 48000)
        self.assertFalse(bh["default_input"])
        self.assertFalse(bh["default_output"])
        self.assertEqual(bh["transport"], "Virtual")
        self.assertFalse(bh["is_headphone_candidate"])

        mic = by_name["MacBook Pro Microphone"]
        self.assertEqual(mic["inputs"], 1)
        self.assertEqual(mic["outputs"], 0)
        self.assertTrue(mic["default_input"])
        self.assertFalse(mic["default_output"])
        self.assertEqual(mic["transport"], "Built-in")
        self.assertFalse(mic["is_headphone_candidate"])

        spk = by_name["MacBook Pro Speakers"]
        self.assertEqual(spk["inputs"], 0)
        self.assertEqual(spk["outputs"], 2)
        self.assertFalse(spk["default_input"])
        self.assertTrue(spk["default_output"])
        self.assertEqual(spk["transport"], "Built-in")
        self.assertFalse(spk["is_headphone_candidate"])

        usb_iface = by_name["USB Audio Interface 2x2"]
        self.assertEqual(usb_iface["sample_rate"], 96000)
        self.assertEqual(usb_iface["transport"], "USB")
        self.assertTrue(usb_iface["is_headphone_candidate"])

        ext_hp = by_name["External Headphones"]
        self.assertTrue(ext_hp["is_headphone_candidate"])

        mono_hp = by_name["Mono Headphone Mic"]
        self.assertEqual(mono_hp["transport"], "Bluetooth")
        self.assertFalse(mono_hp["is_headphone_candidate"])  # outputs < 2

        multi = by_name["Multi-Output Device"]
        self.assertIsNone(multi["sample_rate"])  # missing srate is unknown (None), never a made-up 48000 (v1.7.0)
        self.assertEqual(multi["transport"], "Unknown")
        self.assertTrue(multi["is_headphone_candidate"])

    def test_headphone_candidate_keywords(self) -> None:
        positive_names = [
            "AirPods Pro",
            "Studio Phones",
            "USB Audio Interface",
            "Topping DAC",
            "USB Audio 4x4",
            "Thunderbolt Apollo Interface",
            "MOTU M4",
            "RME Babyface Pro",
            "Multi-Output Device",
            "Built-in Output",
            "External Headphones",
        ]
        for name in positive_names:
            self.assertTrue(daw_audio._is_headphone_candidate(name, 2), f"expected True for {name}")
            self.assertFalse(daw_audio._is_headphone_candidate(name, 1), f"expected False for mono {name}")
            self.assertFalse(daw_audio._is_headphone_candidate(name, 0), f"expected False for 0-out {name}")

    def test_device_cache_ttl_refresh_and_mutation_isolation(self) -> None:
        t = [100.0]
        with (
            mock.patch.object(daw_audio.sys, "platform", "darwin"),
            mock.patch.object(daw_audio.time, "monotonic", side_effect=lambda: t[0]),
            mock.patch.object(daw_audio.subprocess, "run", return_value=_completed(SAMPLE_PROFILER_OUTPUT)) as run_mock,
        ):
            first = daw_audio.list_system_audio_devices()
            first[0]["name"] = "MUTATED"
            first.clear()

            t[0] = 102.0
            second = daw_audio.list_system_audio_devices()
            self.assertEqual(run_mock.call_count, 1)
            self.assertEqual(len(second), 7)
            self.assertEqual(second[0]["name"], "BlackHole 2ch")

            # Refresh bypasses cache even within TTL
            daw_audio.list_system_audio_devices(refresh=True)
            self.assertEqual(run_mock.call_count, 2)

            # After TTL expires, fetches again
            t[0] = 108.0
            daw_audio.list_system_audio_devices()
            self.assertEqual(run_mock.call_count, 3)

    def test_non_macos_returns_empty_without_running_profiler(self) -> None:
        for plat in ("linux", "win32"):
            with (
                mock.patch.object(daw_audio.sys, "platform", plat),
                mock.patch.object(daw_audio.subprocess, "run") as run_mock,
            ):
                self.assertEqual(daw_audio.list_system_audio_devices(), [])
                run_mock.assert_not_called()

    def test_profiler_failures_return_empty_cleanly(self) -> None:
        failure_cases = [
            {"side_effect": OSError("missing binary")},
            {"side_effect": subprocess.TimeoutExpired(cmd="system_profiler", timeout=15)},
            {"return_value": _completed(stdout="not json", returncode=0)},
            {"return_value": _completed(stdout=SAMPLE_PROFILER_OUTPUT, returncode=1)},
            {"return_value": _completed(stdout='{"SPAudioDataType": "unexpected"}', returncode=0)},
        ]
        for kwargs in failure_cases:
            daw_audio.clear_device_cache()
            with (
                mock.patch.object(daw_audio.sys, "platform", "darwin"),
                mock.patch.object(daw_audio.subprocess, "run", **kwargs),
            ):
                self.assertEqual(daw_audio.list_system_audio_devices(), [])


class TestSettingsPersistenceAndValidation(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.daw_json = Path(self._tmp.name) / "daw.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_default_settings_structure_and_platform_backends(self) -> None:
        self.assertEqual(
            set(daw_audio.DEFAULT_SETTINGS.keys()),
            {"audio", "monitoring", "midi", "plugins", "record_warp_launch", "library", "performance"},
        )
        self.assertEqual(daw_audio.default_backend("darwin"), "CoreAudio")
        self.assertEqual(daw_audio.default_backend("linux"), "JACK")
        self.assertEqual(daw_audio.default_backend("win32"), "PortAudio")

        with mock.patch.object(daw_audio.sys, "platform", "linux"):
            loaded = daw_audio.load_studio_settings(path=self.daw_json)
            self.assertEqual(loaded["audio"]["backend"], "JACK")

        with mock.patch.object(daw_audio.sys, "platform", "win32"):
            loaded = daw_audio.load_studio_settings(path=self.daw_json)
            self.assertEqual(loaded["audio"]["backend"], "PortAudio")

    def test_a_saved_flac_recording_format_is_preserved(self) -> None:
        self.assertIn("flac", daw_audio.SUPPORTED_FILE_TYPES)
        self.daw_json.write_text(json.dumps({"studio_settings": {"record_warp_launch": {"file_type": "flac", "bit_depth": 24}}}), encoding="utf-8")
        loaded = daw_audio.load_studio_settings(path=self.daw_json)
        self.assertEqual(loaded["record_warp_launch"]["file_type"], "flac")
        self.assertEqual(loaded["record_warp_launch"]["bit_depth"], 24)
        saved = daw_audio.save_studio_settings({"record_warp_launch": {"file_type": "FLAC", "bit_depth": 32}}, path=self.daw_json)
        self.assertEqual(saved["record_warp_launch"]["file_type"], "flac")
        self.assertEqual(saved["record_warp_launch"]["bit_depth"], 32)

    def test_load_missing_file_returns_defaults_and_respects_hypnomix_home(self) -> None:
        with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": self._tmp.name}):
            self.assertEqual(daw_audio.conf_path(), self.daw_json)
            s = daw_audio.load_studio_settings()
        self.assertEqual(s["audio"]["sample_rate"], 48000)
        self.assertEqual(s["audio"]["buffer_size"], 256)
        self.assertEqual(s["audio"]["input_device"], "None")
        self.assertEqual(s["audio"]["output_device"], "Default")
        self.assertEqual(s["monitoring"]["solo_mode"], "sip")
        self.assertEqual(s["record_warp_launch"]["bit_depth"], 24)
        self.assertEqual(s["record_warp_launch"]["count_in"], "0")
        self.assertEqual(s["library"]["autosave_minutes"], 5)
        self.assertEqual(s["performance"]["dsp_threads"], "auto")

    def test_save_preserves_unrelated_daw_json_keys_and_deep_merges(self) -> None:
        self.daw_json.write_text(
            json.dumps(
                {
                    "args": '-b "None (Dummy)"',
                    "last": "/tmp/MySong/MySong.ardour",
                    "sessions": ["/tmp/MySong"],
                }
            ),
            encoding="utf-8",
        )

        saved1 = daw_audio.save_studio_settings(
            {"audio": {"sample_rate": 96000, "output_device": "USB Audio Interface 2x2"}},
            path=self.daw_json,
        )
        self.assertEqual(saved1["audio"]["sample_rate"], 96000)
        self.assertEqual(saved1["audio"]["output_device"], "USB Audio Interface 2x2")
        self.assertEqual(saved1["audio"]["buffer_size"], 256)

        saved2 = daw_audio.save_studio_settings(
            {"audio": {"buffer_size": 128}, "monitoring": {"solo_mode": "cue", "low_latency_mode": True}},
            path=self.daw_json,
        )
        # Previous audio fields preserved alongside new patch
        self.assertEqual(saved2["audio"]["sample_rate"], 96000)
        self.assertEqual(saved2["audio"]["output_device"], "USB Audio Interface 2x2")
        self.assertEqual(saved2["audio"]["buffer_size"], 128)
        self.assertEqual(saved2["monitoring"]["solo_mode"], "cue")
        self.assertTrue(saved2["monitoring"]["low_latency_mode"])
        self.assertEqual(saved2["monitoring"]["cue_volume"], 0.85)

        raw = json.loads(self.daw_json.read_text(encoding="utf-8"))
        self.assertEqual(raw["args"], '-b "None (Dummy)"')
        self.assertEqual(raw["last"], "/tmp/MySong/MySong.ardour")
        self.assertEqual(raw["sessions"], ["/tmp/MySong"])
        self.assertIn("studio_settings", raw)

    def test_strict_validation_and_sanitization(self) -> None:
        # Clamping out-of-range values
        saved = daw_audio.save_studio_settings(
            {
                "audio": {
                    "sample_rate": 22050,
                    "buffer_size": 16,
                    "output_device": "StudioBox\x00\x07\n2x2\r\x1b",
                    "input_device": "   \x00\n  ",
                    "headphone_device": "AirPods\x7f Pro",
                    "driver_error_comp_ms": 9999.0,
                },
                "monitoring": {
                    "low_latency_threshold_ms": 0.2,
                    "solo_mode": "INVALID",
                    "metronome_output": "BOTH",
                    "cue_volume": 2.5,
                },
                "midi": {
                    "takeover_mode": "PICKUP",
                    "ports": {"KeyStep\x00 37": {"track": True, "sync": False}},
                    "control_surfaces": ["Push\n2"],
                },
                "record_warp_launch": {
                    "file_type": "MP3",
                    "bit_depth": 64,
                },
                "unknown_section": {"foo": "bar"},
            },
            path=self.daw_json,
        )

        self.assertEqual(saved["audio"]["sample_rate"], 44100)
        self.assertEqual(saved["audio"]["buffer_size"], 32)
        self.assertEqual(saved["audio"]["output_device"], "StudioBox2x2")
        self.assertEqual(saved["audio"]["input_device"], "None")  # empty after stripping -> fallback
        self.assertEqual(saved["audio"]["headphone_device"], "AirPods Pro")
        self.assertEqual(saved["audio"]["driver_error_comp_ms"], 500.0)

        self.assertEqual(saved["monitoring"]["low_latency_threshold_ms"], 1.0)
        self.assertEqual(saved["monitoring"]["solo_mode"], "sip")  # invalid -> preserved default
        self.assertEqual(saved["monitoring"]["metronome_output"], "both")
        self.assertEqual(saved["monitoring"]["cue_volume"], 1.0)

        self.assertEqual(saved["midi"]["takeover_mode"], "pickup")
        self.assertEqual(saved["midi"]["ports"], {"KeyStep 37": {"track": True, "sync": False}})
        self.assertEqual(saved["midi"]["control_surfaces"], ["Push2"])

        self.assertEqual(saved["record_warp_launch"]["file_type"], "wav")  # invalid -> default
        self.assertEqual(saved["record_warp_launch"]["bit_depth"], 32)
        self.assertNotIn("unknown_section", saved)

        # High bounds clamping and valid enums
        saved_hi = daw_audio.save_studio_settings(
            {
                "audio": {"sample_rate": 384000, "buffer_size": 8192},
                "monitoring": {"low_latency_threshold_ms": 500.0, "solo_mode": "cue"},
                "midi": {"takeover_mode": "scale"},
                "record_warp_launch": {"file_type": "flac", "bit_depth": 8},
            },
            path=self.daw_json,
        )
        self.assertEqual(saved_hi["audio"]["sample_rate"], 192000)
        self.assertEqual(saved_hi["audio"]["buffer_size"], 2048)
        self.assertEqual(saved_hi["monitoring"]["low_latency_threshold_ms"], 100.0)
        self.assertEqual(saved_hi["monitoring"]["solo_mode"], "cue")
        self.assertEqual(saved_hi["midi"]["takeover_mode"], "scale")
        self.assertEqual(saved_hi["record_warp_launch"]["file_type"], "flac")
        self.assertEqual(saved_hi["record_warp_launch"]["bit_depth"], 16)

        # Bad types (bool, NaN, non-numeric) keep previous valid values
        saved_bad = daw_audio.save_studio_settings(
            {
                "audio": {"sample_rate": True, "buffer_size": "fast"},
                "monitoring": {"low_latency_threshold_ms": float("nan")},
                "record_warp_launch": {"bit_depth": False},
            },
            path=self.daw_json,
        )
        self.assertEqual(saved_bad["audio"]["sample_rate"], 192000)
        self.assertEqual(saved_bad["audio"]["buffer_size"], 2048)
        self.assertEqual(saved_bad["monitoring"]["low_latency_threshold_ms"], 100.0)
        self.assertEqual(saved_bad["record_warp_launch"]["bit_depth"], 16)

    def test_save_rejects_non_dict_patch(self) -> None:
        with self.assertRaises(ValueError):
            daw_audio.save_studio_settings(["not", "a", "dict"], path=self.daw_json)  # type: ignore[arg-type]

    def test_corrupt_daw_json_recovers_to_defaults(self) -> None:
        self.daw_json.write_text("{not valid json", encoding="utf-8")
        loaded = daw_audio.load_studio_settings(path=self.daw_json)
        self.assertEqual(loaded["audio"]["sample_rate"], 48000)
        saved = daw_audio.save_studio_settings({"audio": {"sample_rate": 44100}}, path=self.daw_json)
        self.assertEqual(saved["audio"]["sample_rate"], 44100)


class TestComputeIoLatency(unittest.TestCase):
    def test_standard_48k_256(self) -> None:
        lat = daw_audio.compute_io_latency(48000, 256)
        self.assertEqual(
            lat,
            {
                "sample_rate": 48000,
                "buffer_size": 256,
                "input_ms": 5.33,
                "output_ms": 5.33,
                "roundtrip_ms": 10.67,
                "pdc_ms": 0.0,
                "total_ms": 10.67,
            },
        )

    def test_with_driver_comp_and_pdc(self) -> None:
        lat = daw_audio.compute_io_latency(48000, 128, driver_error_comp_ms=1.5, extra_pdc_samples=480)
        self.assertEqual(lat["input_ms"], 2.67)
        self.assertEqual(lat["output_ms"], 2.67)
        self.assertEqual(lat["roundtrip_ms"], 6.83)
        self.assertEqual(lat["pdc_ms"], 10.0)
        self.assertEqual(lat["total_ms"], 16.83)

    def test_negative_driver_comp_and_high_sample_rate(self) -> None:
        lat = daw_audio.compute_io_latency(96000, 64, driver_error_comp_ms=-0.5, extra_pdc_samples=96)
        self.assertEqual(lat["input_ms"], 0.67)
        self.assertEqual(lat["output_ms"], 0.67)
        self.assertEqual(lat["roundtrip_ms"], 0.83)
        self.assertEqual(lat["pdc_ms"], 1.0)
        self.assertEqual(lat["total_ms"], 1.83)

    def test_invalid_inputs_guard_against_zero_division(self) -> None:
        lat = daw_audio.compute_io_latency(0, -10, extra_pdc_samples=-5)
        self.assertEqual(lat["sample_rate"], 48000)
        self.assertEqual(lat["buffer_size"], 256)
        self.assertEqual(lat["pdc_ms"], 0.0)


class TestEngineAudioArgs(unittest.TestCase):
    def test_default_settings_emits_exact_engine_flags(self) -> None:
        settings = {
            "audio": {
                "backend": "CoreAudio",
                "output_device": "Default",
                "input_device": "None",
                "sample_rate": 48000,
                "buffer_size": 256,
            }
        }
        args = daw_audio.engine_audio_args(settings)
        self.assertEqual(args, ["-b", "CoreAudio", "--input-device", "None", "-r", "48000", "-B", "256"])

    def test_explicit_devices_and_default_input_omitted(self) -> None:
        settings = {
            "audio": {
                "backend": "CoreAudio",
                "output_device": "USB Audio 2x2",
                "input_device": "Default",
                "sample_rate": 96000,
                "buffer_size": 128,
            }
        }
        args = daw_audio.engine_audio_args(settings)
        self.assertEqual(
            args,
            ["-b", "CoreAudio", "--output-device", "USB Audio 2x2", "-r", "96000", "-B", "128"],
        )

    def test_dummy_backend_omits_device_flags(self) -> None:
        settings = {
            "audio": {
                "backend": "None (Dummy)",
                "output_device": "USB Audio 2x2",
                "input_device": "MacBook Pro Microphone",
                "sample_rate": 44100,
                "buffer_size": 512,
            }
        }
        args = daw_audio.engine_audio_args(settings)
        self.assertEqual(args, ["-b", "None (Dummy)", "-r", "44100", "-B", "512"])

    def test_never_duplicates_existing_args_in_any_form(self) -> None:
        settings = {
            "audio": {
                "backend": "CoreAudio",
                "output_device": "USB Audio 2x2",
                "input_device": "USB Audio 2x2",
                "sample_rate": 96000,
                "buffer_size": 128,
            }
        }
        # Separate flags
        existing1 = ["-b", "JACK", "--output-device", "Speakers", "--input-device", "Mic", "-r", "44100", "-B", "512"]
        self.assertEqual(daw_audio.engine_audio_args(settings, existing1), [])

        # Equals / attached short flags
        existing2 = ["--backend=CoreAudio", "--output-device=Speakers", "--rate=48000", "-B256"]
        self.assertEqual(
            daw_audio.engine_audio_args(settings, existing2),
            ["--input-device", "USB Audio 2x2"],
        )

        # Unified -d / --device skips both input and output device flags
        existing3 = ["-d", "Apollo Twin"]
        self.assertEqual(
            daw_audio.engine_audio_args(settings, existing3),
            ["-b", "CoreAudio", "-r", "96000", "-B", "128"],
        )

        # Existing Dummy backend skips device flags
        existing4 = ["-b", "None (Dummy)"]
        self.assertEqual(daw_audio.engine_audio_args(settings, existing4), ["-r", "96000", "-B", "128"])

    def test_loads_settings_from_disk_when_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            daw_audio.save_studio_settings(
                {"audio": {"backend": "CoreAudio", "output_device": "External Headphones", "sample_rate": 44100}},
                path=Path(tmp) / "daw.json",
            )
            with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": tmp}):
                args = daw_audio.engine_audio_args()
        self.assertIn("--output-device", args)
        self.assertIn("External Headphones", args)
        self.assertIn("-r", args)
        self.assertIn("44100", args)

    def test_sanitizes_control_chars_from_unvalidated_settings(self) -> None:
        settings = {"audio": {"backend": "CoreAudio", "output_device": "Apollo\x00\nTwin", "input_device": "None"}}
        args = daw_audio.engine_audio_args(settings)
        idx = args.index("--output-device")
        self.assertEqual(args[idx + 1], "ApolloTwin")


class TestGetAudioState(unittest.TestCase):
    def setUp(self) -> None:
        daw_audio.clear_device_cache()
        self._tmp = tempfile.TemporaryDirectory()
        self.daw_json = Path(self._tmp.name) / "daw.json"

    def tearDown(self) -> None:
        daw_audio.clear_device_cache()
        self._tmp.cleanup()

    def test_get_audio_state_shape_and_restart_required(self) -> None:
        with (
            mock.patch.object(daw_audio.sys, "platform", "darwin"),
            mock.patch.object(daw_audio.subprocess, "run", return_value=_completed(SAMPLE_PROFILER_OUTPUT)) as run_mock,
        ):
            state = daw_audio.get_audio_state(engine=None, refresh_devices=True, path=self.daw_json)

        self.assertEqual(run_mock.call_count, 1)
        self.assertEqual(
            set(state.keys()),
            {
                "devices",
                "settings",
                "latency",
                "platform",
                "supported_backends",
                "supported_sample_rates",
                "supported_buffer_sizes",
                "restart_required",
            },
        )
        self.assertEqual(len(state["devices"]), 7)
        self.assertEqual(state["platform"], "darwin")
        self.assertIn("CoreAudio", state["supported_backends"])
        self.assertEqual(state["supported_sample_rates"], list(daw_audio.SUPPORTED_SAMPLE_RATES))
        self.assertEqual(state["supported_buffer_sizes"], list(daw_audio.SUPPORTED_BUFFER_SIZES))
        self.assertEqual(state["latency"]["roundtrip_ms"], 10.67)
        self.assertFalse(state["restart_required"])

        # Running engine with matching backend -> restart_required is False
        matching_engine = SimpleNamespace(state="running", backend="CoreAudio")
        with mock.patch.object(daw_audio.sys, "platform", "darwin"):
            s_match = daw_audio.get_audio_state(engine=matching_engine, path=self.daw_json)
        self.assertFalse(s_match["restart_required"])

        # Running engine on Dummy when no explicit studio_settings backend is saved -> reports Dummy, restart_required is False
        dummy_engine = SimpleNamespace(state="running", backend="None (Dummy)")
        with mock.patch.object(daw_audio.sys, "platform", "darwin"):
            s_dummy = daw_audio.get_audio_state(engine=dummy_engine, path=self.daw_json)
        self.assertEqual(s_dummy["settings"]["audio"]["backend"], "None (Dummy)")
        self.assertFalse(s_dummy["restart_required"])

        # Running engine with different backend when user explicitly saved CoreAudio -> restart_required is True
        daw_audio.save_studio_settings({"audio": {"backend": "CoreAudio"}}, path=self.daw_json)
        with mock.patch.object(daw_audio.sys, "platform", "darwin"):
            s_diff = daw_audio.get_audio_state(engine=dummy_engine, path=self.daw_json)
        self.assertEqual(s_diff["settings"]["audio"]["backend"], "CoreAudio")
        self.assertTrue(s_diff["restart_required"])

        # Stopped engine -> restart_required is False
        stopped_engine = SimpleNamespace(state="stopped", backend="None (Dummy)")
        with mock.patch.object(daw_audio.sys, "platform", "darwin"):
            s_stopped = daw_audio.get_audio_state(engine=stopped_engine, path=self.daw_json)
        self.assertFalse(s_stopped["restart_required"])

    def test_dummy_backend_without_explicit_studio_backend_does_not_claim_coreaudio_mismatch(self) -> None:
        dummy_engine = SimpleNamespace(state="running", backend="None (Dummy)")

        # 1. Fresh daw.json with legacy -b "None (Dummy)" args only
        self.daw_json.write_text(json.dumps({"args": '-b "None (Dummy)"'}), encoding="utf-8")
        with mock.patch.object(daw_audio.sys, "platform", "darwin"):
            st1 = daw_audio.get_audio_state(engine=dummy_engine, path=self.daw_json)
        self.assertEqual(st1["settings"]["audio"]["backend"], "None (Dummy)")
        self.assertFalse(st1["restart_required"])

        # 2. Saving unrelated monitoring or buffer settings on Dummy must not fabricate an explicit CoreAudio backend
        daw_audio.save_studio_settings({"monitoring": {"solo_mode": "cue"}}, path=self.daw_json)
        daw_audio.save_studio_settings({"audio": {"buffer_size": 512}}, path=self.daw_json)
        with mock.patch.object(daw_audio.sys, "platform", "darwin"):
            st2 = daw_audio.get_audio_state(engine=dummy_engine, path=self.daw_json)
        self.assertEqual(st2["settings"]["audio"]["backend"], "None (Dummy)")
        self.assertEqual(st2["settings"]["audio"]["buffer_size"], 512)
        self.assertFalse(st2["restart_required"])

        # 3. Explicitly choosing CoreAudio in studio_settings marks restart_required=True against Dummy
        daw_audio.save_studio_settings({"audio": {"backend": "CoreAudio"}}, path=self.daw_json)
        with mock.patch.object(daw_audio.sys, "platform", "darwin"):
            st3 = daw_audio.get_audio_state(engine=dummy_engine, path=self.daw_json)
        self.assertEqual(st3["settings"]["audio"]["backend"], "CoreAudio")
        self.assertTrue(st3["restart_required"])


class TestDawPyAudioWiring(unittest.TestCase):
    def setUp(self) -> None:
        daw_audio.clear_device_cache()
        self._tmp = tempfile.TemporaryDirectory()
        self.daw_json = Path(self._tmp.name) / "daw.json"

    def tearDown(self) -> None:
        daw_audio.clear_device_cache()
        self._tmp.cleanup()

    def test_extra_args_merges_studio_settings_without_breaking_legacy_daw_json(self) -> None:
        from hypnomix.app import daw as DW

        with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": self._tmp.name}, clear=False):
            os.environ.pop("HYPNOMIX_ENGINE_ARGS", None)
            # Without studio_settings -> only daw.json["args"]
            self.daw_json.write_text(json.dumps({"args": "-b X"}), encoding="utf-8")
            self.assertEqual(DW.extra_args(), ["-b", "X"])

            # With studio_settings saved -> merges -r and -B cleanly without duplicating -b
            daw_audio.save_studio_settings(
                {"audio": {"backend": "CoreAudio", "sample_rate": 48000, "buffer_size": 128}},
                path=self.daw_json,
            )
            args = DW.extra_args()
            self.assertEqual(args[:2], ["-b", "X"])
            self.assertIn("-r", args)
            self.assertIn("48000", args)
            self.assertIn("-B", args)
            self.assertIn("128", args)
            self.assertEqual(args.count("-b"), 1)

            # HYPNOMIX_ENGINE_ARGS overrides conflicting flags
            with mock.patch.dict(os.environ, {"HYPNOMIX_ENGINE_ARGS": '-b "None (Dummy)" -B 512'}):
                env_args = DW.extra_args()
            self.assertEqual(env_args, ["-b", "None (Dummy)", "-B", "512", "-r", "48000"])

    def test_get_and_post_api_daw_audio_with_unsaved_guard_and_restart(self) -> None:
        from hypnomix.app import daw as DW

        fake_engine = mock.MagicMock()
        fake_engine.state = "stopped"
        fake_engine.backend = ""
        fake_engine.unsaved.return_value = False

        with (
            mock.patch.dict(os.environ, {"HYPNOMIX_HOME": self._tmp.name}, clear=False),
            mock.patch.object(DW, "ENGINE", fake_engine),
            mock.patch.object(daw_audio.sys, "platform", "darwin"),
            mock.patch.object(daw_audio.subprocess, "run", return_value=_completed(SAMPLE_PROFILER_OUTPUT)) as run_mock,
        ):
            code, payload = DW.handle_get("/api/daw/audio", {}, "tok")
            self.assertEqual(code, 200)
            self.assertEqual(payload["settings"]["record_warp_launch"]["count_in"], "0")
            self.assertEqual(run_mock.call_count, 1)

            # ?refresh=1 forces device cache bypass
            code_ref, _ = DW.handle_get("/api/daw/audio", {"refresh": "1"}, "tok")
            self.assertEqual(code_ref, 200)
            self.assertEqual(run_mock.call_count, 2)

            # POST saves settings without restarting stopped engine
            code_post, res = DW.handle_post(
                "/api/daw/audio",
                {"settings": {"audio": {"buffer_size": 128}}, "restart": True},
            )
            self.assertEqual(code_post, 200)
            self.assertTrue(res["ok"])
            self.assertFalse(res["restarted"])
            self.assertEqual(res["state"]["settings"]["audio"]["buffer_size"], 128)
            self.assertEqual(res["settings"]["audio"]["buffer_size"], 128)
            fake_engine.restart.assert_not_called()

            # Running + unsaved + restart=True -> HTTP 409 unsaved guard
            fake_engine.state = "running"
            fake_engine.backend = "CoreAudio"
            fake_engine.unsaved.return_value = True
            code_409, res_409 = DW.handle_post(
                "/api/daw/audio",
                {"audio": {"buffer_size": 256}, "restart": True},
            )
            self.assertEqual(code_409, 409)
            self.assertEqual(res_409["error"], "unsaved")
            fake_engine.restart.assert_not_called()

            # Running + discard=True + restart=True -> restarts cleanly
            code_ok, res_ok = DW.handle_post(
                "/api/daw/audio",
                {"audio": {"buffer_size": 256}, "restart": True, "discard": True},
            )
            self.assertEqual(code_ok, 200)
            self.assertTrue(res_ok["ok"])
            self.assertTrue(res_ok["restarted"])
            fake_engine.restart.assert_called_once()

    def test_post_live_swap_uses_audio_set_device_or_says_why_not(self) -> None:
        from hypnomix.app import daw as DW

        class Eng:
            mode, state, backend, notice = "engine", "running", "CoreAudio", 'Output device "X" is not available, so HypnoMix automatically switched to "Y".'
            _device_fallback_tried, _override_output_device, _override_input_device = True, "Y", None
            lock = __import__("threading").RLock()
            def __init__(self, tools, dev=None): self._tools, self.calls, self.restarts, self.dev = tools, [], 0, dev
            def connected(self): return True
            def tools(self): return [{"name": n} for n in self._tools]
            def call(self, method, params, timeout=8.0):
                if params["name"] == "audio_get_device":
                    return {"content": [{"type": "text", "text": json.dumps(self.dev) if self.dev else "?"}]}
                self.calls.append(params)
                return {"content": [{"type": "text", "text": "ok"}]}
            def unsaved(self): return True
            def restart(self): self.restarts += 1; return {"state": "running"}

        with (
            mock.patch.dict(os.environ, {"HYPNOMIX_HOME": self._tmp.name}, clear=False),
            mock.patch.object(daw_audio.sys, "platform", "linux"),
            mock.patch.object(daw_audio.subprocess, "run", return_value=_completed(SAMPLE_PROFILER_OUTPUT)),
            mock.patch.object(DW, "default_output", return_value="Built-in Output"),
        ):
            eng = Eng(["audio_set_device"])
            with mock.patch.object(DW, "ENGINE", eng):
                code, res = DW.handle_post("/api/daw/audio", {"audio": {"output_device": "Default", "input_device": "Default",
                                                                        "sample_rate": 48000, "buffer_size": 256}, "live_swap": True})
            self.assertEqual(code, 200)
            self.assertTrue(res["swapped_live"] and res["ok"] and not res["restarted"])
            self.assertEqual(eng.calls[0]["name"], "audio_set_device")
            self.assertEqual(eng.calls[0]["arguments"], {"output_device": "Built-in Output", "input_device": "None",
                                                         "sample_rate": 48000, "buffer_size": 256})
            self.assertIsNone(eng._override_output_device)      # the chosen device is in use: no fallback sticks
            self.assertEqual(eng.notice, "")
            self.assertEqual(eng.restarts, 0)                   # unsaved work: never restarted for a device change

            # the dummy backend refuses input 'None' (it lists only its own inputs): with no input open it is left out
            dummy = Eng(["audio_set_device", "audio_get_device"], {"inputDevice": "", "inputDevices": ["Silence", "Sine Wave"]})
            with mock.patch.object(DW, "ENGINE", dummy):
                code, res = DW.handle_post("/api/daw/audio", {"audio": {"output_device": "Silence", "input_device": "None"}, "live_swap": True})
            self.assertTrue(res["swapped_live"])
            self.assertNotIn("input_device", dummy.calls[0]["arguments"])
            self.assertEqual(dummy.calls[0]["arguments"]["output_device"], "Silence")
            listed = Eng(["audio_set_device", "audio_get_device"], {"inputDevice": "Mic", "inputDevices": ["Mic", "None"]})
            with mock.patch.object(DW, "ENGINE", listed):
                DW.handle_post("/api/daw/audio", {"audio": {"output_device": "Silence", "input_device": "None"}, "live_swap": True})
            self.assertEqual(listed.calls[0]["arguments"]["input_device"], "None")
            stuck = Eng(["audio_set_device", "audio_get_device"], {"inputDevice": "Mic", "inputDevices": ["Mic"]})
            with mock.patch.object(DW, "ENGINE", stuck):        # an open input that cannot be closed live: restart instead
                code, res = DW.handle_post("/api/daw/audio", {"audio": {"output_device": "Silence", "input_device": "None"}, "live_swap": True})
            self.assertFalse(res["swapped_live"])
            self.assertEqual(res["engine_error"], "the open input cannot be closed while the engine runs: use Apply & Restart Engine")
            self.assertEqual(stuck.calls, [])

            old = Eng([])                                       # an engine without audio_set_device
            with mock.patch.object(DW, "ENGINE", old):
                code, res = DW.handle_post("/api/daw/audio", {"audio": {"buffer_size": 512}, "live_swap": True})
            self.assertEqual(code, 200)
            self.assertFalse(res["swapped_live"] or res["restarted"])
            self.assertIn("Apply & Restart", res["engine_error"])
            self.assertEqual(old.calls, [])

    def test_restart_forgets_an_earlier_device_fallback(self) -> None:
        from hypnomix.app import daw as DW
        src = Path(DW.__file__).read_text(encoding="utf-8")
        body = src[src.index("    def restart(self):"):src.index("    def open(self, path):")]
        self.assertIn("self._override_output_device = None", body)
        self.assertIn("self._device_fallback_tried = False", body)

    def test_bluetooth_output_compatibility(self) -> None:
        devices = [
            {"name": "Wireless Speaker", "inputs": 1, "outputs": 0, "sample_rate": 16000, "transport": "Bluetooth"},
            {"name": "Wireless Speaker", "inputs": 0, "outputs": 2, "sample_rate": 44100, "transport": "Bluetooth"},
        ]
        adj, notes = daw_audio.resolve_device_compatibility(
            {"output_device": "Wireless Speaker", "input_device": "Default", "sample_rate": 48000, "buffer_size": 256},
            devices=devices,
        )
        self.assertEqual(adj["sample_rate"], 44100)
        self.assertEqual(adj["buffer_size"], 512)
        self.assertEqual(adj["input_device"], "None")
        self.assertEqual(len(notes), 3)

    def test_device_native_sample_rate_and_live_swap_fallback_for_35mm_output(self) -> None:
        import threading
        from hypnomix.app import daw as DW

        intel_devs = [
            {"name": "External Headphones", "inputs": 0, "outputs": 2, "sample_rate": 44100, "transport": "Built-in", "default_output": True},
        ]
        self.assertEqual(daw_audio.device_native_sample_rate("External Headphones", devices=intel_devs), 44100)
        self.assertIsNone(daw_audio.device_native_sample_rate("Default", devices=intel_devs))

        calls = []

        class FlakySrEngine:
            mode = "engine"
            state = "running"
            notice = ""
            lock = threading.Lock()
            _device_fallback_tried = False
            _override_output_device = None
            _override_input_device = None
            _override_sample_rate = None
            _sample_rate_fallback_tried = False
            _active_output_device = ""

            def connected(self):
                return True

            def tools(self):
                return [{"name": "audio_set_device"}, {"name": "audio_get_device"}]

            def call(self, method, params, timeout=10):
                name = params["name"]
                args = params["arguments"]
                if name == "audio_get_device":
                    return {"isError": False, "content": [{"type": "text", "text": json.dumps({"inputDevice": "None", "inputDevices": ["None"]})}]}
                calls.append(dict(args))
                if len(calls) == 1:
                    return {"isError": True, "content": [{"type": "text", "text": "Failed to set SampleRate, Playback Device"}]}
                return {"isError": False, "content": [{"type": "text", "text": json.dumps({"ok": True})}]}

        eng = FlakySrEngine()
        with (
            mock.patch.object(DW, "ENGINE", eng),
            mock.patch.object(DW.sys, "platform", "darwin"),
            mock.patch.object(daw_audio, "ensure_coreaudio_output_bridge", return_value=None),
            mock.patch.object(daw_audio, "device_native_sample_rate", return_value=44100),
        ):
            swapped, err, missing = DW.audio_live_swap({
                "output_device": "External Headphones",
                "input_device": "None",
                "sample_rate": 48000,
                "buffer_size": 256,
            })
        self.assertTrue(swapped)
        self.assertEqual(err, "")
        self.assertFalse(missing)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["sample_rate"], 48000)
        self.assertEqual(calls[1]["sample_rate"], 44100)
        self.assertEqual(calls[1]["buffer_size"], 512)
        self.assertEqual(eng._active_output_device, "External Headphones")

    def test_dummy_fallback_engine_refuses_live_swap_for_real_coreaudio_device(self) -> None:
        from hypnomix.app import daw as DW

        class DummyRunningEngine:
            mode = "engine"
            state = "running"
            dummy = True
            backend = daw_audio.DUMMY_BACKEND

            def connected(self):
                return True

            def tools(self):
                return [{"name": "audio_set_device"}]

        with mock.patch.object(DW, "ENGINE", DummyRunningEngine()):
            swapped, err, missing = DW.audio_live_swap({
                "backend": "CoreAudio",
                "output_device": "Built-in Output",
                "input_device": "None",
                "sample_rate": 44100,
                "buffer_size": 512,
            })
        self.assertFalse(swapped)
        self.assertTrue(missing)
        self.assertIn("Dummy", err)


if __name__ == "__main__":
    unittest.main()
