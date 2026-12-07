"""Engine 0.5.0 wiring in the app: Settings -> Record reaches the engine (session_set_record_format) on start and when it
changes, and FLAC/MP3 stems are encoded from the WAV stems the engine wrote into a hidden folder of their own."""
import os
import shutil
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from hypnomix.app import daw as DW
from hypnomix.app import daw_audio


class _Isolated(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._env = {k: os.environ.get(k) for k in ("HOME", "HYPNOMIX_HOME", "HYPNOMIX_APP_HOME")}
        os.environ["HOME"] = self._td.name
        os.environ["HYPNOMIX_HOME"] = str(Path(self._td.name) / ".hypnomix")
        os.environ["HYPNOMIX_APP_HOME"] = str(Path(self._td.name) / ".hypnomix-app")

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._td.cleanup()


class _FakeEngine:
    def __init__(self, tools):
        self._tools = [{"name": n} for n in tools]
        self.calls = []
        self.state = "running"

    def connected(self):
        return True

    def tools(self, ttl=30.0):
        return self._tools

    def call(self, method, params=None, timeout=None):
        self.calls.append((method, params))
        a = (params or {}).get("arguments") or {}
        return {"structuredContent": {"fileType": a.get("file_type", "wav"), "bitDepth": a.get("bit_depth", 32),
                                      "createFades": a.get("create_fades", True), "changed": True}}


class RecordFormatTests(_Isolated):
    def test_saved_settings_become_the_tool_arguments(self):
        eng = DW.Engine.__new__(DW.Engine)
        args = eng.record_format_args({"record_warp_launch": {"file_type": "aiff", "bit_depth": 24, "create_fades": False}})
        self.assertEqual(args, {"file_type": "aiff", "bit_depth": 24, "create_fades": False})
        flac = eng.record_format_args({"record_warp_launch": {"file_type": "flac", "bit_depth": 24, "create_fades": False}})
        self.assertEqual(flac, {"file_type": "flac", "bit_depth": 24, "create_fades": False})
        flac32 = eng.record_format_args({"record_warp_launch": {"file_type": "flac", "bit_depth": 32, "create_fades": True}})
        self.assertEqual(flac32, {"file_type": "flac", "bit_depth": 32, "create_fades": True})
        self.assertIsNone(eng.record_format_args({"record_warp_launch": {"file_type": "ogg"}}))

    def test_restore_sends_the_format_only_to_an_engine_that_has_the_tool(self):
        fake = _FakeEngine(["session_set_record_format"])
        settings = {"record_warp_launch": {"file_type": "flac", "bit_depth": 24, "create_fades": True}}
        r = DW.Engine.restore_record_format(fake_self(fake), settings)
        self.assertEqual(r["fileType"], "flac")
        self.assertEqual(fake.calls[0][1]["name"], "session_set_record_format")
        self.assertEqual(fake.calls[0][1]["arguments"], {"file_type": "flac", "bit_depth": 24, "create_fades": True})
        old = _FakeEngine(["session_save"])
        self.assertIsNone(DW.Engine.restore_record_format(fake_self(old), settings))
        self.assertEqual(old.calls, [])

    def test_changing_record_format_to_flac_applies_and_handles_engine_rejection(self):
        seen = []
        note = "FLAC has no 32-bit float; recording 24-bit FLAC"
        with mock.patch.object(DW, "ENGINE") as E:
            E.state = "running"
            E.restore_record_format.side_effect = (
                lambda s=None: seen.append(s) or {"fileType": "flac", "bitDepth": 24, "createFades": True, "note": note}
            )
            with mock.patch.object(daw_audio, "get_audio_state", return_value={}):
                code, res = DW.handle_post("/api/daw/audio", {"record_warp_launch": {"file_type": "flac", "bit_depth": 32}})
        self.assertEqual(code, 200)
        self.assertEqual(res.get("record_format"), {"fileType": "flac", "bitDepth": 24, "createFades": True, "note": note})
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["record_warp_launch"]["file_type"], "flac")
        self.assertEqual(seen[0]["record_warp_launch"]["bit_depth"], 32)
        self.assertEqual(daw_audio.load_studio_settings()["record_warp_launch"]["file_type"], "flac")

        # If an engine rejects session_set_record_format with isError, restore_record_format returns None cleanly
        rejecting = _FakeEngine(["session_set_record_format"])
        rejecting.call = lambda m, p=None, timeout=None: {"isError": True, "content": [{"type": "text", "text": "unsupported format"}]}
        self.assertIsNone(
            DW.Engine.restore_record_format(
                fake_self(rejecting),
                {"record_warp_launch": {"file_type": "flac", "bit_depth": 24, "create_fades": True}},
            )
        )

    def test_changing_the_record_settings_applies_them_at_once(self):
        fake = _FakeEngine(["session_set_record_format"])
        seen = []
        with mock.patch.object(DW, "ENGINE") as E:
            E.state = "running"
            E.restore_record_format.side_effect = lambda s=None: seen.append(s) or {"fileType": "aiff", "bitDepth": 16}
            with mock.patch.object(daw_audio, "get_audio_state", return_value={}):
                code, res = DW.handle_post("/api/daw/audio", {"record_warp_launch": {"file_type": "aiff", "bit_depth": 16}})
        self.assertEqual(code, 200)
        self.assertEqual(res.get("record_format"), {"fileType": "aiff", "bitDepth": 16})
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["record_warp_launch"]["file_type"], "aiff")
        del fake


class UnsavedTests(unittest.TestCase):
    def test_reading_lanes_and_restoring_the_record_format_never_count_as_changes(self):
        for name in ("midi_cc_list", "session_get_record_format", "session_set_record_format", "transport_set_click"):
            body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": {}}}
            self.assertEqual(DW._events(body), [], name)
        write = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "midi_cc_write", "arguments": {}}}
        self.assertEqual(DW._events(write), [(2, "change")])


def fake_self(fake):
    """An Engine with only what restore_record_format uses, backed by the fake."""
    eng = DW.Engine.__new__(DW.Engine)
    eng.connected = fake.connected
    eng.tools = fake.tools
    eng.call = fake.call
    return eng


def _wav(p, frames=4800):
    with wave.open(str(p), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(3)
        wf.setframerate(48000)
        wf.writeframes(b"\x00\x00\x00" * 2 * frames)


class StemsEncodeTests(_Isolated):
    def test_prepare_gives_stems_a_hidden_folder_only_when_they_need_encoding(self):
        _, flac = DW.export_prepare_handle({"folder": "~/Exports", "name": "Song", "format": "flac", "mode": "all"})
        self.assertTrue(Path(flac["stems_folder"]).is_dir())
        self.assertTrue(Path(flac["stems_folder"]).name.startswith(".stems-"))
        self.assertEqual(Path(flac["stems_folder"]).parent, Path(flac["folder"]))
        _, wav = DW.export_prepare_handle({"folder": "~/Exports", "name": "Song", "format": "wav", "mode": "all"})
        self.assertEqual(wav["stems_folder"], "")
        _, mix = DW.export_prepare_handle({"folder": "~/Exports", "name": "Song", "format": "flac", "mode": "master"})
        self.assertEqual(mix["stems_folder"], "")

    def test_finalize_refuses_files_outside_a_stems_folder(self):
        p = Path(self._td.name) / "keep.wav"
        _wav(p)
        with self.assertRaises(ValueError):
            DW.export_finalize_handle({"wav_paths": [str(p)], "format": "flac"})
        self.assertTrue(p.exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg not installed")
    def test_finalize_encodes_each_stem_and_removes_the_wavs(self):
        import subprocess
        for fmt in ("flac", "mp3"):
            _, prep = DW.export_prepare_handle({"folder": "~/Exports", "name": "Song", "format": fmt, "mode": "all"})
            d = Path(prep["stems_folder"])
            wavs = [d / "Song - Bass.wav", d / "Song - Keys.wav"]
            for w in wavs:
                _wav(w)
            code, res = DW.export_finalize_handle({"wav_paths": [str(w) for w in wavs], "format": fmt, "bit_depth": 24})
            self.assertEqual(code, 200)
            self.assertTrue(res["ok"], res)
            self.assertEqual(sorted(Path(x).name for x in res["paths"]), [f"Song - Bass.{fmt}", f"Song - Keys.{fmt}"])
            for x in res["paths"]:
                self.assertEqual(Path(x).parent, Path(prep["folder"]))
                probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,bits_per_raw_sample",
                                        "-of", "compact", x], capture_output=True, text=True, encoding="utf-8").stdout
                self.assertIn("codec_name=" + fmt, probe)
                if fmt == "flac":
                    self.assertIn("bits_per_raw_sample=24", probe)
            self.assertFalse(d.exists())


if __name__ == "__main__":
    unittest.main()
