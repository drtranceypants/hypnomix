"""Tests for Remix Version Snapshots & Cross-Version Clip/Track Clipboard."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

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
            main_ardour.write_text('<Session><Routes><Route id="1" name="Master" default-type="audio"/>'
                                   '<Route id="2" name="Bass" audio-playlist="20"/><Route id="3" name="Keys" midi-playlist="30"/></Routes></Session>', encoding="utf-8")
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

    def test_switch_remix_version_rejects_path_traversal_and_outside_paths(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            folder = root / "SongDemo"
            folder.mkdir()
            main_ardour = folder / "SongDemo.ardour"
            main_ardour.write_text("<Session/>", encoding="utf-8")
            outside = root / "Outside.ardour"
            outside.write_text("<Session/>", encoding="utf-8")

            eng = _FakeEngine(main_ardour)
            with self.assertRaises(ValueError):
                DRS.switch_remix_version(eng, "../Outside.ardour", session_path=main_ardour)
            with self.assertRaises(ValueError):
                DRS.switch_remix_version(eng, str(outside), session_path=main_ardour)
            with self.assertRaises(ValueError):
                DRS.switch_remix_version(eng, "../../etc/passwd", session_path=main_ardour)

    def test_paste_reads_fader_dict_pan_bar_shift_stereo_and_prune_audio_track_types(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as td:
            td_path = Path(td)
            ch_l = td_path / "stem_L.wav"
            ch_r = td_path / "stem_R.wav"
            ramp = np.arange(4 * 48000, dtype="float32") / (4 * 48000)
            sf.write(str(ch_l), ramp, 48000, subtype="FLOAT")
            sf.write(str(ch_r), -ramp, 48000, subtype="FLOAT")
            main_ardour = td_path / "SongDemo.ardour"
            main_ardour.write_text("<Session/>", encoding="utf-8")

            class _AudioFakeEngine(_FakeEngine):
                def __init__(self, sp):
                    super().__init__(sp)
                    self._tracks = [
                        {"id": "10", "name": "01 Lead Vocal", "type": "audio_track"},
                        {"id": "20", "name": "61 V5 Synth Stem", "type": "audio_track"},
                    ]

                def call(self, method, params, timeout=25.0):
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
                            "name": "01 Lead Vocal",
                            "type": "audio",
                            "fader": {"db": -4.5},
                            "pan": {"position": 0.25},
                            "plugins": [],
                        })}]}
                    if name == "track_get_regions":
                        return {"content": [{"text": json.dumps({"regions": [{
                            "regionId": "701",
                            "name": "Hook Vocal",
                            "type": "audio",
                            "startBbt": {"bars": 1, "beats": 1},
                            "endBbt": {"bars": 5, "beats": 1},
                            "startSample": getattr(self, "regions_at", 0),
                            "lengthSamples": 96000,
                            "sourceStartSamples": 4800,
                            "sourceFiles": [str(ch_l), str(ch_r)],
                        }]})}]}
                    if name == "region_get_info":              # what the engine tells of a clip only when asked for that clip
                        return {"content": [{"text": json.dumps({
                            "regionId": "701", "muted": True, "audio": {"gainDb": -1.5}, "sourceStartSamples": 4800,
                            "fadeInSamples": 64, "fadeOutSamples": 960, "fadeInActive": True, "fadeOutActive": True, "envelopeActive": False,
                        })}]}
                    if name == "tempo_get_map" and getattr(self, "tempo_map", None):
                        return {"content": [{"text": json.dumps(self.tempo_map)}]}
                    if name == "session_get_info":
                        return {"content": [{"text": json.dumps({
                            "sampleRate": 48000,
                            "tempoBpm": 120.0,
                            "timeSignature": {"numerator": 4, "denominator": 4},
                        })}]}
                    if name == "session_import_audio":
                        return {"content": [{"text": json.dumps({"imported": [
                            {"regionId": "901", "regionName": "stem", "positionSample": args["position_samples"], "lengthSamples": 96000}]})}]}
                    if name == "session_save" and args.get("snapshotName"):
                        p = Path(self.session).parent / f"{args['snapshotName']}.ardour"
                        p.write_text("<Session/>", encoding="utf-8")
                        if args.get("switchToSnapshot"):
                            self.session = str(p)
                    return {"content": [{"text": json.dumps({"ok": True})}]}

            eng = _AudioFakeEngine(main_ardour)
            created = DRS.create_remix_version(
                eng, "SongDemo_V6", session_path=main_ardour, switch_to=True, prune_other_remix_tracks=True,
            )
            self.assertEqual(created["pruned_tracks"], 1)

            copied = DRS.copy_from_session(eng, kind="track", track_id="10", base_dir=td_path)
            self.assertTrue(copied["ok"])
            self.assertEqual(copied["items"][0]["fader_db"], -4.5)
            self.assertEqual(copied["items"][0]["pan"], 0.25)

            eng.calls.clear()
            pasted = DRS.paste_into_session(eng, target_bar=5, base_dir=td_path)
            self.assertTrue(pasted["ok"])
            self.assertEqual(pasted["pasted_regions"], 1)

            fader_call = next(a for n, a in eng.calls if n == "track_set_fader_db")
            self.assertEqual(fader_call["db"], -4.5)
            pan_call = next(a for n, a in eng.calls if n == "track_set_pan")
            self.assertEqual(pan_call["position"], 0.25)
            imp_call = next(a for n, a in eng.calls if n == "session_import_audio")
            # one stereo file with exactly the part the clip plays: its two halves given to the engine would be two clips
            self.assertEqual(len(imp_call["paths"]), 1)
            heard, rate = sf.read(imp_call["paths"][0], always_2d=True)
            self.assertEqual((heard.shape, rate), ((96000, 2), 48000))
            self.assertAlmostEqual(heard[0, 0], ramp[4800], places=6)
            self.assertAlmostEqual(heard[0, 1], -ramp[4800], places=6)
            got = {n: a for n, a in eng.calls}
            self.assertEqual(got["region_set_gain_db"], {"regionId": "901", "db": -1.5})
            self.assertEqual((got["region_set_fades"]["fade_in_samples"], got["region_set_fades"]["fade_out_samples"]), (64, 960))
            self.assertEqual(got["region_mute"], {"region_id": "901", "muted": True})
            self.assertEqual(next(a for n, a in eng.calls if n == "tracks_add")["type"], "audio")   # not "audio_track"
            # At 120 BPM 4/4 48kHz, 1 bar = 2.0s = 96000 samples; bar_shift = +4 bars -> 384000 samples
            self.assertEqual(imp_call["position_samples"], 384000)

            # a song that goes from 120 to 60 BPM at bar 3: bar 5 starts at 4 + 8 = 12 s, wherever the playhead is
            eng.tempo_map = {"tempos": [{"quarters": 0, "time": 0, "bpm": 120.0}, {"quarters": 8, "time": 4.0, "bpm": 60.0}],
                             "meters": [{"bbt": {"bar": 1}, "divisionsPerBar": 4, "noteValue": 4}]}
            eng.calls.clear()
            self.assertTrue(DRS.paste_into_session(eng, target_bar=5, base_dir=td_path)["ok"])
            imp_call = next(a for n, a in eng.calls if n == "session_import_audio")
            self.assertEqual(imp_call["position_samples"], 12 * 48000)

            # copied at 100 BPM from the second beat of bar 3, pasted at 120: on that beat, at its own tempo or stretched to the song's
            eng.tempo_map = {"tempos": [{"quarters": 0, "time": 0, "bpm": 100.0}], "meters": [{"bbt": {"bar": 1}, "divisionsPerBar": 4, "noteValue": 4}]}
            eng.regions_at = 9 * 28800
            self.assertEqual(DRS.copy_from_session(eng, kind="track", track_id="10", base_dir=td_path)["items"][0]["tempo"], 100)
            eng.tempo_map["tempos"][0]["bpm"] = 120.0
            for match in (False, True):
                eng.calls.clear()
                r = DRS.paste_into_session(eng, match_tempo=match, base_dir=td_path)
                self.assertEqual(r["tempo"], {"clips": 100, "song": 120, "matched": match})
                got = {n: a for n, a in eng.calls}
                self.assertEqual(got["session_import_audio"]["position_samples"], 9 * 24000)
                self.assertEqual("region_set_warp" in got, match)
            self.assertEqual(got["region_set_warp"]["anchors"], [{"source_time": 0.0, "timeline_time": 4.5},
                                                                {"source_time": 2.0, "timeline_time": round(4.5 + 2 / 1.2, 6)}])
            self.assertEqual(got["region_resize_samples"], {"regionId": "901", "startSample": 216000, "endSample": 216000 + 80000})


if __name__ == "__main__":
    unittest.main()
