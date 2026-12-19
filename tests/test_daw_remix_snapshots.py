"""Tests for Remix Version Snapshots & Cross-Version Clip/Track Clipboard."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from hypnomix.app import daw_remix_snapshots as DRS


class _FakeEngine:
    def __init__(self, session_path: Path):
        self.state = "running"
        self.session = str(session_path)
        self.calls: list[tuple[str, dict]] = []
        self._tracks = [
            {"id": "10", "name": "01 Lead Vocal", "type": "audio"},
            {"id": "20", "name": "61 V5 Brass Pad", "type": "midi"},
            {"id": "30", "name": "24B Push 3 64-Pad Sampler (MIDI)", "type": "midi"},
        ]

    def connected(self) -> bool:
        return True

    def open(self, path: str) -> dict:
        self.session = str(path)
        self.calls.append(("open", {"path": str(path)}))
        return {"state": "running", "session": str(path)}

    def call(self, method: str, params: dict, timeout: float = 25.0) -> dict:
        name = params.get("name", "")
        args = params.get("arguments") or {}
        self.calls.append((name, args))
        if name == "tracks_list":
            return {"content": [{"text": json.dumps({"tracks": self._tracks})}]}
        if name == "tracks_add":
            new_id = str(100 + len(self._tracks))
            self._tracks.append({"id": new_id, "name": args["name"], "type": args["type"]})
            return {"content": [{"text": json.dumps({"ok": True, "id": new_id})}]}
        if name == "track_get_info":
            return {"content": [{"text": json.dumps({
                "id": args["id"],
                "name": "24B Push 3 64-Pad Sampler (MIDI)",
                "type": "midi",
                "faderDb": -3.0,
                "plugins": [{"name": "HypnoMix Sampler", "uniqueId": "urn:hypnomix:sampler", "type": "lv2", "enabled": True}],
            })}]}
        if name == "plugin_get_property":
            zones = [{"note": 36, "name": "V8 Hit 1", "file": "/tmp/pad1.wav"}]
            return {"content": [{"text": json.dumps({"value": json.dumps(zones)})}]}
        if name == "track_get_regions":
            return {"content": [{"text": json.dumps({"regions": [{
                "regionId": "501",
                "name": "V14_64Pad_Intro",
                "type": "midi",
                "startBbt": {"bars": 1, "beats": 1},
                "endBbt": {"bars": 33, "beats": 1},
            }]})}]}
        if name == "midi_note_get_json":
            return {"content": [{"text": json.dumps({"midi": {
                "channel_base": "one",
                "channel": 1,
                "midi_events": [{"bar": 1, "b": 1, "t": 0, "n": 36, "v": 90, "l": 0.5}],
            }})}]}
        if name == "session_save" and args.get("snapshotName"):
            p = Path(self.session).parent / f"{args['snapshotName']}.ardour"
            p.write_text("<Session><Routes><Route id='1'/></Routes></Session>", encoding="utf-8")
            if args.get("switchToSnapshot"):
                self.session = str(p)
        return {"content": [{"text": json.dumps({"ok": True})}]}


class TestRemixSnapshotsAndClipboard(unittest.TestCase):
    def test_list_create_prune_and_switch_snapshots(self):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td) / "SongDemo"
            folder.mkdir()
            main_ardour = folder / "SongDemo.ardour"
            main_ardour.write_text("<Session><Routes><Route id='1'/><Route id='2'/></Routes></Session>", encoding="utf-8")
            (folder / "SongDemo.autosave.ardour").write_text("<Session/>", encoding="utf-8")

            eng = _FakeEngine(main_ardour)
            listed = DRS.list_remix_versions(main_ardour, engine=eng)
            self.assertTrue(listed["ok"])
            self.assertEqual(len(listed["versions"]), 1)
            self.assertEqual(listed["versions"][0]["name"], "SongDemo")
            self.assertEqual(listed["versions"][0]["track_count"], 2)

            created = DRS.create_remix_version(
                eng,
                "SongDemo_V14_Lean",
                session_path=main_ardour,
                switch_to=True,
                prune_other_remix_tracks=True,
            )
            self.assertTrue(created["ok"])
            self.assertEqual(created["pruned_tracks"], 1)  # pruned "61 V5 Brass Pad", kept Lead & 64-Pad Sampler!
            self.assertTrue((folder / "SongDemo_V14_Lean.ardour").is_file())

            switched = DRS.switch_remix_version(eng, "SongDemo", session_path=eng.session)
            self.assertTrue(switched["ok"])
            self.assertEqual(switched["active"], "SongDemo")

    def test_cross_version_clipboard_copy_and_paste_64pad_sampler(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            main_ardour = td_path / "SongDemo.ardour"
            main_ardour.write_text("<Session/>", encoding="utf-8")
            eng = _FakeEngine(main_ardour)

            copied = DRS.copy_from_session(
                eng,
                kind="track",
                track_id="30",
                source_version="SongDemo_V14",
                base_dir=td_path,
            )
            self.assertTrue(copied["ok"])
            self.assertFalse(copied["empty"])
            self.assertEqual(len(copied["items"]), 1)
            self.assertIn("sampler_zones", copied["items"][0]["plugins"][0])
            self.assertEqual(len(copied["items"][0]["regions"]), 1)

            pasted = DRS.paste_into_session(eng, target_bar=1, base_dir=td_path)
            self.assertTrue(pasted["ok"])
            self.assertTrue(pasted["created_track"])
            self.assertEqual(pasted["pasted_regions"], 1)
            tool_names = [c[0] for c in eng.calls]
            self.assertIn("plugin_add_by_unique_id", tool_names)
            self.assertIn("plugin_set_property", tool_names)
            self.assertIn("midi_note_import_json_to_new_region_bbt", tool_names)


if __name__ == "__main__":
    unittest.main()
