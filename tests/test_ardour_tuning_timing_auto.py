"""End-to-end tests for HypnoDAW (.ardour) tuning & timing writes and live timing apply/undo."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix import project as PJ
from hypnomix.app import dawreview as DR
from hypnomix.project import ardour_edit as AE
from hypnomix.workflow import fix as FIX
from hypnomix.workflow import fix_ardour as FA


def _make_ardour_session(root_dir: Path):
    """Create a minimal valid HypnoDAW (.ardour) session with one audio track ('Vocals') and one WAV source."""
    audio_dir = root_dir / "interchange" / "Song" / "audiofiles"
    audio_dir.mkdir(parents=True, exist_ok=True)
    sr = 48000
    t = np.linspace(0.0, 2.0, sr * 2, endpoint=False, dtype=np.float32)
    wav = audio_dir / "Vocals.wav"
    sf.write(str(wav), 0.25 * np.sin(2.0 * np.pi * 440.0 * t), sr, subtype="FLOAT")

    sess = root_dir / "Song.ardour"
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<Session version="7003" name="Song" sample-rate="48000" id-counter="500">
  <TempoMap>
    <Tempos>
      <Tempo sclock="0" beats="0" note-type="4" clamped="0" end-beats-per-minute="120" beats-per-minute="120"/>
    </Tempos>
    <Meters>
      <Meter sclock="0" beats="0" divisions-per-bar="4" note-value="4"/>
    </Meters>
  </TempoMap>
  <Sources>
    <Source name="Vocals.wav" type="audio" flags="" id="100" channel="0" origin="Vocals.wav"/>
  </Sources>
  <Routes>
    <Route version="7003" id="200" name="Vocals" default-type="audio" audio-playlist="300">
      <PresentationInfo order="0" flags="AudioTrack,OrderSet" color="123456"/>
      <Processor id="201" name="Amp" active="1" type="amp">
        <Controllable name="gaincontrol" id="202" value="1.0"/>
      </Processor>
    </Route>
  </Routes>
  <Playlists>
    <Playlist id="300" name="Vocals" type="audio">
      <Region id="400" name="Vocals.1" muted="0" opaque="1" locked="0" layering-index="0"
              start="a0" length="a96000@a48000" type="audio"
              source-0="100" master-source-0="100" scale-amplitude="1.0"
              fade-in-active="1" fade-out-active="1"/>
    </Playlist>
  </Playlists>
</Session>
"""
    sess.write_text(xml, encoding="utf-8")
    return sess, wav


class TestArdourTuningAndTiming(unittest.TestCase):
    def test_fix_ardour_writes_tuned_source_and_timing_nudge_with_backup_playlist(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            sess, wav = _make_ardour_session(td_p / "sess")
            sd = td_p / "scan"
            (sd / "raw").mkdir(parents=True)
            out = sess.with_name("Song (HypnoMix).ardour")

            set_items = [
                {
                    "id": "timing-1",
                    "tool": "timing",
                    "kind": "beat",
                    "track": "Vocals",
                    "applies": "set",
                    "edit": {"op": "timing", "item": {"track": "Vocals", "guid": "400", "start": 1.0}, "move": 0.025},
                }
            ]
            tune_items = [
                {
                    "id": "tune-Vocals",
                    "tool": "tune",
                    "kind": "pitch",
                    "track": "Vocals",
                    "key": "A minor",
                    "applies": "audio",
                }
            ]
            dec = {
                "timing-1": {"decision": "approve", "amount": 100},
                "tune-Vocals": {"decision": "approve", "amount": 65},
            }
            calls = []

            def fake_hx(*args):
                calls.append(args)
                # args: ("tune", take_path, dest, ...)
                shutil.copy2(args[1], args[2])
                return 0, "tuned 14 notes\n"

            with mock.patch.object(FIX, "hx", side_effect=fake_hx):
                wrote, log, failed, skipped = FA.run(
                    sd, {}, sess, out, set_items, dec, verify=False,
                    tune_items=tune_items, key="A minor", answers=[],
                )

            self.assertEqual(failed, [])
            self.assertEqual(skipped, [])
            self.assertEqual(wrote, out)
            self.assertTrue(out.is_file())
            self.assertEqual(len(calls), 1)
            self.assertIn("--key", calls[0])
            self.assertIn("A minor", calls[0])

            # Verify tuned WAV exists in session audiofiles and backup playlist kept original source
            tuned_wav = wav.parent / "Vocals (tuned).wav"
            self.assertTrue(tuned_wav.is_file())

            orig_start = PJ.load(sess).track("Vocals").clips[0].start
            loaded = PJ.load(out)
            vocals = loaded.track("Vocals")
            self.assertIsNotNone(vocals)
            self.assertEqual(len(vocals.clips), 1)
            self.assertEqual(Path(vocals.clips[0].path).name, "Vocals (tuned).wav")
            self.assertAlmostEqual(vocals.clips[0].start - orig_start, 0.025, places=3)

            # Backup playlist exists and still points to original untuned source id "100"
            pls = loaded.native.findall("./Playlists/Playlist")
            bak = next((pl for pl in pls if (pl.get("name") or "").endswith(" (Before Fix)")), None)
            self.assertIsNotNone(bak)
            bak_rg = bak.find("Region")
            self.assertEqual(bak_rg.get("source-0"), "100")

            # Structure check & diff pass cleanly
            self.assertEqual(AE.check(sess, out, timing=True, backups=True, tuned=True), [])
            changes = AE.diff(sess, out, timing=True, tuned=True)
            self.assertTrue(any("timing nudge" in c for c in changes), changes)
            self.assertTrue(any("tuned source" in c for c in changes), changes)

    def test_apply_live_and_undo_live_for_timing_nudge(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "scan"
            d.mkdir()
            fs = [
                {
                    "id": "timing-1",
                    "tool": "timing",
                    "kind": "beat",
                    "track": "Drums",
                    "at_s": 2.0,
                    "applies": "set",
                    "edit": {"op": "timing", "item": {"guid": "99", "start": 2.0}, "move": -0.020},
                }
            ]
            (d / "findings.json").write_text(json.dumps({"set": "", "notes": [], "findings": fs}), encoding="utf-8")
            (d / "decisions.json").write_text(json.dumps({"timing-1": {"decision": "approve", "amount": 50}}), encoding="utf-8")

            tool_calls = []

            class FakeEngine:
                def connected(self):
                    return True

                def call(self, method, params, timeout=8.0):
                    name = params["name"]
                    args = params.get("arguments") or {}
                    tool_calls.append((name, args))
                    if name == "session_get_info":
                        return {"structuredContent": {"sampleRate": 48000}}
                    if name == "tracks_list":
                        return {"structuredContent": {"tracks": [{"id": "t1", "name": "Drums"}]}}
                    if name == "track_get_regions":
                        return {"structuredContent": {"regions": [{"regionId": "99", "type": "audio", "startSample": 96000, "lengthSamples": 48000}]}}
                    if name == "region_move_to_sample":
                        return {"structuredContent": {"ok": True}}
                    return {"structuredContent": {}}

            class FakeSrv:
                import threading
                DEC_LOCK = threading.Lock()
                def scan_dir(self, p): return Path(p)
                def need(self, b, *ks): return b[ks[0]] if len(ks) == 1 else tuple(b[k] for k in ks)

            fake_eng = FakeEngine()
            with mock.patch.object(DR, "_engine", return_value=fake_eng), \
                 mock.patch.object(DR, "_avail_tool_names", return_value={"region_move_to_sample"}):
                res = DR.apply_live(FakeSrv(), {"dir": str(d), "ids": ["timing-1"]})
                self.assertEqual(len(res["applied"]), 1)
                self.assertEqual(res["applied"][0]["id"], "timing-1")
                move_calls = [a for n, a in tool_calls if n == "region_move_to_sample"]
                # -20ms * 50% = -10ms = -480 samples -> 96000 - 480 = 95520
                self.assertEqual(move_calls[-1], {"regionId": "99", "sample": 95520})

                undo_res = DR.undo_live(FakeSrv(), {"dir": str(d), "ids": ["timing-1"]})
                self.assertEqual(undo_res["undone"], ["timing-1"])
                move_calls = [a for n, a in tool_calls if n == "region_move_to_sample"]
                self.assertEqual(move_calls[-1], {"regionId": "99", "sample": 96000})

    def test_a_late_hit_inside_a_longer_take_never_moves_the_whole_take(self):
        """The scan's fix was for one hit at 9.5 s; moving the clip would take every other hit of the take with it."""
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "scan"
            d.mkdir()
            f = {"id": "timing-7", "tool": "timing", "kind": "beat", "track": "Drums", "at_s": 9.5, "applies": "set",
                 "edit": {"op": "timing", "item": {"guid": "99", "start": 0.0}, "t": 9.5, "move": -0.021}}
            (d / "findings.json").write_text(json.dumps({"set": "", "notes": [], "findings": [f]}), encoding="utf-8")
            (d / "decisions.json").write_text(json.dumps({"timing-7": {"decision": "approve", "amount": 100}}), encoding="utf-8")
            moved = []

            class FakeEngine:
                def connected(self):
                    return True

                def call(self, method, params, timeout=8.0):
                    name = params["name"]
                    if name == "region_move_to_sample":
                        moved.append(params["arguments"])
                    return {"structuredContent": {
                        "session_get_info": {"sampleRate": 48000},
                        "tracks_list": {"tracks": [{"id": "t1", "name": "Drums"}]},
                        "track_get_regions": {"regions": [{"regionId": "99", "type": "audio", "startSample": 0, "lengthSamples": 48000 * 40}]},
                    }.get(name, {})}

            class FakeSrv:
                import threading
                DEC_LOCK = threading.Lock()
                def scan_dir(self, p): return Path(p)
                def need(self, b, *ks): return b[ks[0]] if len(ks) == 1 else tuple(b[k] for k in ks)

            with mock.patch.object(DR, "_engine", return_value=FakeEngine()), \
                 mock.patch.object(DR, "_avail_tool_names", return_value={"region_move_to_sample"}):
                res = DR.apply_live(FakeSrv(), {"dir": str(d), "ids": ["timing-7"]})
            self.assertEqual(moved, [])
            self.assertEqual(res["applied"], [])
            self.assertIn("Tune & Align", json.dumps(res["skipped"] + res["errors"]))


class TimingFindingsForHypnoDAW(unittest.TestCase):
    """What the scan offers for a late hit: moving the clip is only a fix when the clip is that hit."""

    def _finding(self, clip_start, hit_t, hits):
        from types import SimpleNamespace as NS
        from hypnomix.workflow import timing_project as TP
        clip = NS(start=clip_start, guid="99", take=NS(rate=1.0))
        hs = [{"clip": clip, "src": t - clip_start, "t": t} for t in hits]
        h = next(x for x in hs if x["t"] == hit_t)
        issue = {"id": "timing-1", "hit": h, "kind": "beat", "off": 0.03, "move": -0.02, "track": "Drums", "beat": 0.0, "ref": "grid"}
        p = NS(tempo=120.0, daw="ardour")
        with mock.patch.object(TP, "fixable", return_value=None), mock.patch.object(AE, "locator", return_value={"guid": "99"}):
            return TP.findings(p, [("Drums", object(), hs)], [issue], {"looseness": 1.0})[0]

    def test_a_clip_that_is_one_hit_gets_the_nudge(self):
        f = self._finding(4.0, 4.02, [4.02])
        self.assertEqual((f["applies"], f["edit"]["op"]), ("set", "timing"))

    def test_a_hit_in_a_longer_take_is_left_to_the_person(self):
        f = self._finding(0.0, 9.5, [1.0, 9.5, 20.0])
        self.assertEqual(f["applies"], "manual")
        self.assertNotIn("edit", f)
        self.assertIn("Tune & Align", f["fix"])


if __name__ == "__main__":
    unittest.main()
