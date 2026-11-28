"""Comp writer from ranked takes (`hypnomix takes --comp-into SET.als`)."""
import gzip
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfiltfilt

from tests import _isolate
from tests.test_als2ardour import _audio_track, _clip

SR = 44100
BPM = 120.0
SPB = 60.0 / BPM


def _make_take_set(d, consonant_at_bar5=False, take_start=0):
    """Two-take Live 12 set (8 bars = 16 s at 120 BPM):
      - Take 1 is clean in bars 1-4 (0-8 s) and clipped in bars 5-8 (8-16 s).
      - Take 2 is clipped in bars 1-4 (0-8 s) and clean in bars 5-8 (8-16 s).
    Optionally places a 60 ms 5-8 kHz consonant burst right at bar 5 (8.0 s) on Take 2."""
    d = Path(d)
    dur = 16.0
    n = int(SR * dur)
    t = np.arange(n) / SR
    clean = (0.25 * np.sin(2 * np.pi * 440.0 * t)).astype(np.float32)

    # Silence around bar 5 (7.5-8.5 s) so a clean bar-line switch isn't confused with a phrase
    env = np.ones(n, dtype=np.float32)
    env[int(7.6 * SR): int(8.2 * SR)] = 0.01

    take1 = clean * env
    take1[int(10.0 * SR): int(10.5 * SR)] = 1.0                 # clipped in section 2 -> loses section 2

    take2 = clean * env
    take2[int(2.0 * SR): int(2.5 * SR)] = 1.0                   # clipped in section 1 -> loses section 1

    if consonant_at_bar5:
        rng = np.random.default_rng(42)
        burst_n = int(0.060 * SR)
        noise = rng.standard_normal(burst_n).astype(np.float32)
        sos = butter(4, [4500, 8500], "bp", fs=SR, output="sos")
        burst = sosfiltfilt(sos, noise).astype(np.float32)
        burst = burst / (np.max(np.abs(burst)) + 1e-9) * 0.4
        i0 = int(7.99 * SR)                                     # consonant starts 10 ms before bar 5 (8.0 s)
        take2[i0: i0 + burst_n] = burst

    f1 = d / "take1.wav"
    f2 = d / "take2.wav"
    sf.write(f1, np.stack([take1, take1], axis=1), SR, subtype="PCM_24")
    sf.write(f2, np.stack([take2, take2], axis=1), SR, subtype="PCM_24")

    ls = take_start * SPB                                       # a later start plays from that point in the file
    t1 = _audio_track(10, "Take 1", _clip(1, take_start, 32, f1, ls=ls, le=16.0), 100, out="AudioOut/Main")
    t2 = _audio_track(11, "Take 2", _clip(2, take_start, 32, f2, ls=ls, le=16.0), 120, out="AudioOut/Main")
    xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<Ableton MajorVersion="5" MinorVersion="12.0_12402" Creator="Ableton Live 12.4">'
        f'<LiveSet><NextPointeeId Value="500"/><Tracks>{t1}{t2}</Tracks>'
        f'<MainTrack><Name><EffectiveName Value="Main"/></Name>'
        f'<AutomationEnvelopes><Envelopes/></AutomationEnvelopes>'
        f'<DeviceChain><Mixer>'
        f'<Volume><Manual Value="1"/><AutomationTarget Id="290"/></Volume>'
        f'<Pan><Manual Value="0"/><AutomationTarget Id="291"/></Pan>'
        f'<Speaker><Manual Value="true"/><AutomationTarget Id="292"/></Speaker><Sends/>'
        f'<Tempo><Manual Value="{BPM}"/><AutomationTarget Id="300"/></Tempo>'
        f'<TimeSignature><Manual Value="201"/></TimeSignature></Mixer>'
        f'<DeviceChain><Devices/></DeviceChain></DeviceChain></MainTrack>'
        f'<SendsPre><SendPreBool Id="0" Value="false"/></SendsPre></LiveSet></Ableton>'
    )
    als = d / "Demo.als"
    with gzip.open(als, "wb") as fh:
        fh.write(xml.encode("utf-8"))
    return als, f1, f2


class CompWriterTest(unittest.TestCase):
    def test_plan_picks_best_take_per_section_and_dry_run_writes_nothing(self):
        from hypnomix.studio import comp
        with tempfile.TemporaryDirectory() as td:
            als, _, _ = _make_take_set(td)
            plan = comp.build_plan(als, track_names=("Take 1", "Take 2"), section_bars=4, beats_per_bar=4, do_pitch=False)
            self.assertEqual(len(plan["sections"]), 2)
            self.assertEqual(plan["takes"][plan["sections"][0]["take"]]["name"], "Take 1")
            self.assertEqual(plan["takes"][plan["sections"][1]["take"]]["name"], "Take 2")
            # CLI dry run writes nothing
            r = subprocess.run(
                [sys.executable, "-m", "hypnomix.cli", "takes", "Take 1", "Take 2", "--comp-into", str(als), "--no-pitch"],
                capture_output=True, text=True, timeout=60, encoding="utf-8",
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("dry run", r.stdout.lower())
            self.assertEqual(sorted(p.name for p in Path(td).glob("*.als")), ["Demo.als"])

    def test_pick_overrides_section_take(self):
        from hypnomix.studio import comp
        with tempfile.TemporaryDirectory() as td:
            als, _, _ = _make_take_set(td)
            plan = comp.build_plan(als, track_names=("Take 1", "Take 2"), section_bars=4, beats_per_bar=4,
                                   do_pitch=False, picks=["1=Take 2"])
            self.assertEqual(plan["takes"][plan["sections"][0]["take"]]["name"], "Take 2")
            self.assertTrue(plan["sections"][0]["picked"])
            # Both sections are now Take 2 -> merged into one clip
            self.assertEqual(len(plan["segments"]), 1)

    def test_apply_writes_new_set_with_original_files_offsets_fades_and_keeps_original_identical(self):
        from hypnomix.studio import comp
        with tempfile.TemporaryDirectory() as td:
            als, f1, f2 = _make_take_set(td)
            orig_bytes = als.read_bytes()
            out = Path(td) / "Demo (comp).als"

            plan = comp.build_plan(als, track_names=("Take 1", "Take 2"), section_bars=4, beats_per_bar=4, do_pitch=False)
            written = comp.apply_plan(plan, out_path=out)
            self.assertEqual(written, out)
            self.assertTrue(out.exists())
            self.assertEqual(als.read_bytes(), orig_bytes)      # original byte-identical

            with gzip.open(out, "rb") as fh:
                root = ET.fromstring(fh.read())
            tracks = {t.find("./Name/EffectiveName").get("Value"): t for t in root.find(".//Tracks") if t.tag == "AudioTrack"}
            self.assertIn("Comp", tracks)
            clips = list(tracks["Comp"].findall("./DeviceChain/MainSequencer/Sample/ArrangerAutomation/Events/AudioClip"))
            self.assertEqual(len(clips), 2)

            # Clips point at the original take files (never rendered copies)
            p0 = Path(clips[0].find("./SampleRef/FileRef/Path").get("Value"))
            p1 = Path(clips[1].find("./SampleRef/FileRef/Path").get("Value"))
            self.assertEqual(p0.resolve(), f1.resolve())
            self.assertEqual(p1.resolve(), f2.resolve())

            # Offsets and positions match bars 1-4 (0-16 beats, 0-8 s) and bars 5-8 (16-32 beats, 8-16 s)
            self.assertAlmostEqual(float(clips[0].find("./CurrentStart").get("Value")), 0.0, places=3)
            self.assertAlmostEqual(float(clips[0].find("./CurrentEnd").get("Value")), 16.0, places=2)
            self.assertAlmostEqual(float(clips[1].find("./CurrentStart").get("Value")), 16.0, places=2)
            self.assertAlmostEqual(float(clips[1].find("./CurrentEnd").get("Value")), 32.0, places=3)
            self.assertAlmostEqual(float(clips[1].find("./Loop/LoopStart").get("Value")), 8.0, places=2)

            # 10 ms crossfade at the switch (0.010 s / 0.5 spb = 0.02 beats)
            xfade_beats = 0.010 / SPB
            self.assertAlmostEqual(float(clips[0].find("./Fades/FadeOutLength").get("Value")), xfade_beats, places=4)
            self.assertAlmostEqual(float(clips[1].find("./Fades/FadeInLength").get("Value")), xfade_beats, places=4)

    def test_crossfade_avoids_generated_consonant_burst(self):
        from hypnomix.studio import comp
        with tempfile.TemporaryDirectory() as td:
            als, _, _ = _make_take_set(td, consonant_at_bar5=True)
            plan = comp.build_plan(als, track_names=("Take 1", "Take 2"), section_bars=4, beats_per_bar=4, do_pitch=False)
            self.assertEqual(len(plan["segments"]), 2)
            seg1 = plan["segments"][1]
            self.assertEqual(seg1["switch_reason"], "consonant")
            # Consonant starts at 7.99 s; switch must move earlier than 7.99 s so the 10 ms fade finishes before it
            self.assertLess(seg1["t0"], 7.99)
            self.assertLess(seg1["switch_shift_ms"], -10.0)

    def test_mid_bar_takes_keep_switches_on_bar_lines_and_clips_inside_the_takes(self):
        from hypnomix.studio import comp
        with tempfile.TemporaryDirectory() as td:
            als, _, _ = _make_take_set(td, take_start=6)       # both takes start on beat 3 of bar 2
            plan = comp.build_plan(als, track_names=("Take 1", "Take 2"), section_bars=4, beats_per_bar=4, do_pitch=False)
            self.assertEqual([round(s["b0"], 3) for s in plan["sections"]], [6.0, 16.0])   # bar 5 is beat 16
            self.assertEqual(plan["sections"][0]["bar_start"], 2)
            plan = comp.build_plan(als, track_names=("Take 1", "Take 2"), section_bars=4, beats_per_bar=4,
                                   do_pitch=False, picks=["1=Take 2"])
            out = comp.apply_plan(plan)
            with gzip.open(out, "rb") as fh:
                root = ET.fromstring(fh.read())
            comp_t = [t for t in root.find(".//Tracks") if t.find("./Name/EffectiveName").get("Value") == "Comp"][0]
            clips = comp_t.findall("./DeviceChain/MainSequencer/Sample/ArrangerAutomation/Events/AudioClip")
            self.assertEqual(len(clips), 1)
            self.assertAlmostEqual(float(clips[0].find("./CurrentStart").get("Value")), 6.0, places=4)
            self.assertAlmostEqual(float(clips[0].find("./Loop/LoopStart").get("Value")), 3.0, places=4)

    def test_take_tracks_must_be_named_and_are_switched_off_in_the_new_set(self):
        from hypnomix.studio import comp
        with tempfile.TemporaryDirectory() as td:
            als, _, _ = _make_take_set(td)
            for names in ((), ("Take 1", "Vox 9")):
                with self.assertRaises(SystemExit) as cm:
                    comp.build_plan(als, track_names=names, do_pitch=False)
                self.assertEqual(cm.exception.code, 2)
            out = comp.apply_plan(comp.build_plan(als, track_names=("Take 1", "Take 2"), do_pitch=False))
            with gzip.open(out, "rb") as fh:
                root = ET.fromstring(fh.read())
            on = {t.find("./Name/EffectiveName").get("Value"): t.find("./DeviceChain/Mixer/Speaker/Manual").get("Value")
                  for t in root.find(".//Tracks")}
            self.assertEqual(on, {"Take 1": "false", "Comp": "true", "Take 2": "false"})

    def test_default_output_is_numbered_never_replaced(self):
        from hypnomix.studio import comp
        with tempfile.TemporaryDirectory() as td:
            als, _, _ = _make_take_set(td)
            first = comp.apply_plan(comp.build_plan(als, track_names=("Take 1", "Take 2"), do_pitch=False))
            second = comp.apply_plan(comp.build_plan(als, track_names=("Take 1", "Take 2"), do_pitch=False))
            self.assertEqual((first.name, second.name), ("Demo (comp).als", "Demo (comp 2).als"))

    def test_bar_lines_follow_the_sets_time_signature(self):
        from hypnomix.studio import comp
        with tempfile.TemporaryDirectory() as td:
            als, _, _ = _make_take_set(td)
            with gzip.open(als, "rb") as fh:
                xml = fh.read().replace(b'<TimeSignature><Manual Value="201"/>', b'<TimeSignature><Manual Value="200"/>')
            with gzip.open(als, "wb") as fh:                   # 3/4: three beats a bar
                fh.write(xml)
            plan = comp.build_plan(als, track_names=("Take 1", "Take 2"), section_bars=2, do_pitch=False)
            self.assertEqual(plan["beats_per_bar"], 3.0)
            self.assertEqual([round(s["b0"], 3) for s in plan["sections"]], [0.0, 6.0, 12.0, 18.0, 24.0, 30.0])
            self.assertEqual([s["bar_start"] for s in plan["sections"]], [1, 3, 5, 7, 9, 11])

    def test_out_elsewhere_or_looped_take_clip_is_refused_with_exit_2(self):
        from hypnomix.studio import comp
        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as other:
            als, _, _ = _make_take_set(td)
            orig = als.read_bytes()
            plan = comp.build_plan(als, track_names=("Take 1", "Take 2"), do_pitch=False)
            for out in (Path(other) / "Demo (comp).als", Path(td) / "Demo comp.txt"):
                with self.assertRaises(SystemExit) as cm:
                    comp.apply_plan(plan, out_path=out)
                self.assertEqual(cm.exception.code, 2)
                self.assertFalse(out.exists())
            with gzip.open(als, "rb") as fh:                   # loop Take 1's clip over its first 4 s only
                root = ET.fromstring(fh.read())
            c = root.find(".//AudioTrack/DeviceChain/MainSequencer/Sample/ArrangerAutomation/Events/AudioClip")
            c.find("./Loop/LoopOn").set("Value", "true")
            c.find("./Loop/LoopEnd").set("Value", "4.0")
            looped = Path(td) / "Looped.als"
            with gzip.open(looped, "wb") as fh:
                fh.write(ET.tostring(root, encoding="utf-8"))
            with self.assertRaises(SystemExit) as cm:
                comp.build_plan(looped, track_names=("Take 1", "Take 2"), do_pitch=False)
            self.assertEqual(cm.exception.code, 2)
            self.assertEqual(als.read_bytes(), orig)



if __name__ == "__main__":
    unittest.main()
