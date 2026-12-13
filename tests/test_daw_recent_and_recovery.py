"""Regression tests for Wave 56: Recent Sessions MRU + mtime sorting, session_save_as
sync to daw.json, Autosaved & Crash-Recovery discovery/safe restore, and track_add_send
MIDI-to-Audio engine crash guard."""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw


class TestDawRecentAndRecovery(unittest.TestCase):
    def test_recent_sessions_surfaces_newly_saved_set_at_top(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home = root / "hm_home"
            sess_dir = root / "sessions"
            home.mkdir()
            sess_dir.mkdir()

            old_dir = sess_dir / "SongA_Base"
            old_dir.mkdir()
            old_file = old_dir / "SongA_Base.ardour"
            old_file.write_text("<Session name='SongA_Base'/>", encoding="utf-8")
            old_ts = time.time() - 3600
            os.utime(old_file, (old_ts, old_ts))

            new_dir = sess_dir / "SongA_Flip"
            new_dir.mkdir()
            new_file = new_dir / "SongA_Flip.ardour"
            new_file.write_text("<Session name='SongA_Flip'/>", encoding="utf-8")
            new_ts = time.time() - 10
            os.utime(new_file, (new_ts, new_ts))

            # daw.json only knows about the older session (simulating MCP session_save_as before sync)
            (home / "daw.json").write_text(json.dumps({
                "last": str(old_file),
                "recent": [{"path": str(old_file), "name": "SongA_Base", "opened_at": old_ts}],
            }), encoding="utf-8")

            with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(home)}), \
                 mock.patch.object(daw, "default_sessions_dir", return_value=sess_dir), \
                 mock.patch.object(daw.ENGINE, "session", None):
                rec = daw.recent_sessions(limit=10)

            names = [r["name"] for r in rec]
            self.assertEqual(names[0], "SongA_Flip", f"Expected newest .ardour first, got: {names}")
            self.assertIn("SongA_Base", names)
            self.assertTrue(any(m in rec[0]["time_label"] for m in ("AM", "PM")), rec[0]["time_label"])

    def test_autosave_recovery_discovery_and_non_destructive_restore(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home = root / "hm_home"
            sess_dir = root / "sessions"
            home.mkdir()
            sess_dir.mkdir()

            proj = sess_dir / "SongA_Flip"
            proj.mkdir()
            main_ard = proj / "SongA_Flip.ardour"
            main_ard.write_text("<Session main='1'/>", encoding="utf-8")
            bak_ard = proj / "SongA_Flip.ardour.bak"
            bak_ard.write_text("<Session bak='1'/>", encoding="utf-8")
            pend = proj / "SongA_Flip.ardour.pending"
            pend.write_text("<Session pending='1'/>", encoding="utf-8")
            snap = proj / "SongA_Flip_V2.ardour"
            snap.write_text("<Session snap='1'/>", encoding="utf-8")

            with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(home)}), \
                 mock.patch.object(daw, "default_sessions_dir", return_value=sess_dir), \
                 mock.patch.object(daw.ENGINE, "session", None):
                found = daw.autosave_and_recovery_sessions(limit=10)
                # Restoring a .bak MUST create a new sibling .ardour and NEVER overwrite main_ard
                restored = Path(daw.prepare_recovery_open_path(str(bak_ard), kind="autosave"))
                restored2 = Path(daw.prepare_recovery_open_path(str(bak_ard), kind="autosave"))
                # Restoring a .pending opens the sibling .ardour (so engine loads its .pending state)
                rec_open = Path(daw.prepare_recovery_open_path(str(pend), kind="recovery"))
                # Symlink & outside-root paths MUST be rejected
                secret = root / "outside.txt"
                secret.write_text("SECRET", encoding="utf-8")
                sym = proj / "leak.ardour.bak"
                try:
                    sym.symlink_to(secret)
                except OSError:
                    sym = None
                if sym is not None:
                    with self.assertRaises(ValueError):
                        daw.validate_recovery_path(str(sym))
                with self.assertRaises(ValueError):
                    daw.validate_recovery_path(str(secret))

            kinds = [f["kind"] for f in found]
            self.assertEqual(kinds[0], "recovery", f"Crash recovery (.pending) must sort first: {found}")
            self.assertIn("autosave", kinds)
            self.assertIn("snapshot", kinds)
            for item in found:
                self.assertTrue(any(m in item["time_label"] for m in ("AM", "PM")), item)

            self.assertTrue(restored.is_file())
            self.assertNotEqual(restored.resolve(), main_ard.resolve())
            self.assertNotEqual(restored.resolve(), restored2.resolve())
            self.assertIn("<Session bak='1'/>", restored.read_text(encoding="utf-8"))
            self.assertIn("<Session main='1'/>", main_ard.read_text(encoding="utf-8"))
            self.assertEqual(rec_open.resolve(), main_ard.resolve())

    def test_session_sync_tools_include_save_as_and_snapshots(self):
        eng = daw.Engine()
        for tool in ("session_save_as", "session_rename", "session_save", "session_open", "session_save_snapshot", "session_load_snapshot"):
            payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": {}}}).encode()
            self.assertTrue(eng._calls_session_sync_tool(payload), f"Missing session sync for {tool}")

    def test_track_add_send_guard_blocks_midi_to_audio_mismatch(self):
        eng = daw.Engine()
        fake_tracks = {
            "tracks": [
                {"id": "10", "name": "Synth Pad", "type": "midi", "isMidi": True},
                {"id": "20", "name": "Lead Vocal", "type": "audio", "isAudio": True},
                {"id": "30", "name": "A-Reverb", "type": "bus", "isReturn": True, "isBus": True},
            ]
        }
        with mock.patch.object(eng, "_read_tool", return_value=fake_tracks):
            # MIDI -> Audio track MUST be blocked before hitting engine
            bad_payload = json.dumps({
                "jsonrpc": "2.0", "id": 7, "method": "tools/call",
                "params": {"name": "track_add_send", "arguments": {"id": "10", "targetId": "20", "db": -12.0}},
            }).encode()
            res = eng._guard_track_add_send("http://127.0.0.1:9999/mcp", bad_payload)
            self.assertIsNotNone(res)
            code, raw = res
            self.assertEqual(code, 200)
            body = json.loads(raw.decode())
            self.assertTrue(body["result"]["isError"])
            self.assertIn("media types mismatch", body["result"]["content"][0]["text"].lower())

            # Self-send MUST be blocked
            self_payload = json.dumps({
                "jsonrpc": "2.0", "id": 8, "method": "tools/call",
                "params": {"name": "track_add_send", "arguments": {"id": "20", "targetId": "20"}},
            }).encode()
            self.assertIsNotNone(eng._guard_track_add_send("http://127.0.0.1:9999/mcp", self_payload))

            # MIDI -> Return Bus MUST be allowed
            ok_payload = json.dumps({
                "jsonrpc": "2.0", "id": 9, "method": "tools/call",
                "params": {"name": "track_add_send", "arguments": {"id": "10", "targetId": "30"}},
            }).encode()
            self.assertIsNone(eng._guard_track_add_send("http://127.0.0.1:9999/mcp", ok_payload))


if __name__ == "__main__":
    unittest.main()
