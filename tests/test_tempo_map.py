"""Tests for the 2.3.0 tempo map engine (tempo_evidence, tempo_solve, tempo_reaper, tempo_follow, tempomap CLI).

Runs a fast representative accuracy + contract suite (< 30 s) on every run.
Set HX_TEMPO_LONG=1 to also lock the full held-set accuracy & speed gates across all 74 unseen songs.
"""
import gzip
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix import project as PJ
from hypnomix.project import ardour_edit, rpp, rpp_edit
from hypnomix.session import beats as B, tempo_evidence as TE, tempo_follow as TF, tempo_reaper as TR, tempo_solve as TS
from tests import tempo_songs as TSG, tempo_truth as TT


def _hx(*args):
    """Run `tempomap` in-process (avoids 2.5 s Python/scipy spawn per call; keeps suite under 25 s)."""
    import contextlib
    import io
    from hypnomix.session import tempomap
    assert args and args[0] == "tempomap", f"unexpected command {args!r}"
    buf = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            rc = tempomap.main([str(x) for x in args[1:]])
            if isinstance(rc, int):
                code = rc
        except SystemExit as e:
            if isinstance(e.code, int):
                code = e.code
            elif e.code:
                buf.write(str(e.code))
                code = 1
    return code, buf.getvalue()


def _write_wav(path, song):
    sf.write(str(path), song.audio, song.sr, subtype="PCM_16")
    return path


def _make_rpp(path, wav_name, dur, bpm=120.0):
    txt = (
        '<REAPER_PROJECT 0.1 "7.27/macOS-arm64" 1764000000\n'
        '  RIPPLE 0\n'
        f'  TEMPO {bpm:g} 4 4\n'
        '  PLAYRATE 1 0 0.25 4\n'
        '  SAMPLERATE 32000 0 0\n'
        '  RECORD_PATH "" ""\n'
        '  <TRACK {11111111-1111-1111-1111-111111111111}\n'
        '    NAME "Drums"\n'
        '    VOLPAN 1 0 -1 -1 1\n'
        '    MUTESOLO 0 0 0\n'
        '    <ITEM\n'
        '      POSITION 0\n'
        f'      LENGTH {dur:.6f}\n'
        '      LOOP 0\n'
        '      MUTE 0 0\n'
        '      IGUID {22222222-2222-2222-2222-222222222222}\n'
        f'      NAME "{wav_name}"\n'
        '      VOLPAN 1 0 1 -1\n'
        '      SOFFS 0\n'
        '      PLAYRATE 1 1 0 -1 0 0.0025\n'
        '      CHANMODE 0\n'
        '      GUID {33333333-3333-3333-3333-333333333333}\n'
        '      <SOURCE WAVE\n'
        f'        FILE "{wav_name}"\n'
        '      >\n'
        '    >\n'
        '  >\n'
        '>\n'
    )
    path.write_text(txt, encoding="utf-8")
    return path


def _make_ardour(folder, wav_name, dur, sr=32000, bpm=120.0):
    folder = Path(folder)
    af = folder / "interchange" / folder.name / "audiofiles"
    af.mkdir(parents=True, exist_ok=True)
    scps = 282240000
    dur_sc = int(round(dur * scps))
    xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<Session version="7003" name="{folder.name}" sample-rate="{sr}" id-counter="200">
  <Sources>
    <Source name="{wav_name}" type="audio" flags="" id="10" channel="0" origin=""/>
  </Sources>
  <Routes>
    <Route version="7003" id="100" name="Master" default-type="audio">
      <PresentationInfo order="0" flags="MasterOut,OrderSet"/>
      <Processor id="101" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" id="102" value="1"/></Processor>
    </Route>
    <Route version="7003" id="200" name="Drums" default-type="audio" audio-playlist="500">
      <PresentationInfo order="1" flags="AudioTrack,OrderSet"/>
      <Controllable name="mute" value="0"/>
      <Processor id="201" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" id="202" value="1"/></Processor>
    </Route>
  </Routes>
  <Playlists>
    <Playlist id="500" name="Drums" type="audio">
      <Region name="take" muted="0" opaque="1" start="a0" length="a{dur_sc}@a0" layering-index="0"
              scale-amplitude="1" fade-in-active="0" fade-out-active="0" type="audio" source-0="10"/>
    </Playlist>
  </Playlists>
  <TempoMap superclocks-per-second="{scps}">
    <Tempos>
      <Tempo npm="{bpm}" enpm="{bpm}" note-type="4" type="Constant" locked-to-meter="0" continuing="0"
             active="1" sclock="0" quarters="0:0" bbt="1|1|0" omega="0"/>
    </Tempos>
    <Meters>
      <Meter note-value="4" divisions-per-bar="4" sclock="0" quarters="0:0" bbt="1|1|0"/>
    </Meters>
    <MusicTimes/>
  </TempoMap>
</Session>
'''
    p = folder / f"{folder.name}.ardour"
    p.write_text(xml, encoding="utf-8")
    return p, af / wav_name


class TestTempoMapAccuracyShort(unittest.TestCase):
    """Representative accuracy & calibration gate that runs in < 30 s on every test run."""

    def test_short_accuracy_gates_and_steady_control(self):
        # Representative unseen-seed cases across all four categories (uses cached WAVs for < 20 s runtime)
        picked = [
            ("verse_chorus", 901), ("accel_rit", 901), ("fermata", 901),
            ("odd_bar", 901), ("waltz", 901), ("six_eight", 901), ("stop_middle", 901),
            ("fixed_grid", 901), ("fixed_break", 901),
            ("mix_song", 901), ("mix_meters", 901), ("mix_free", 901),
            ("guitar_strum", 901), ("no_drums", 901),
        ]
        by_kind = {}
        for name, seed in picked:
            wav, song = TT.song_file(name, seed)
            res = TS.analyse(str(wav))
            row = TT.measure(TT.flat(res), song)
            by_kind.setdefault(song.kind, []).append((name, row, res, song))
            # Fixed-grid control must give ONE tempo exact to 0.01 BPM
            if song.kind == "control":
                true_bpm = 60.0 / float(np.median(np.diff(song.beats)))
                self.assertTrue(TS.is_steady(res), f"{name} should be detected as steady")
                self.assertEqual(len(res["daw_points"]), 1, f"{name} should emit 1 DAW point")
                self.assertLessEqual(abs(res["bpm"] - true_bpm), 0.015, f"{name}: {res['bpm']} vs {true_bpm}")
            else:
                self.assertFalse(TS.is_steady(res), f"{name} is human-played and should not be steady")
            # Schema check
            self.assertEqual(res["version"], TS.SCHEMA_VERSION)
            json.dumps(res)

        for kind, f_gate, b_gate in (("drums", 0.95, 0.90), ("control", 0.95, 0.90),
                                     ("mix", 0.90, 0.85), ("solo", 0.85, 0.75)):
            rows = [r for _, r, _, _ in by_kind[kind]]
            f_mean = float(np.mean([r["F"] for r in rows]))
            b_mean = float(np.mean([r["barF"] for r in rows]))
            self.assertGreaterEqual(f_mean, f_gate, f"{kind} beat F={f_mean:.3f} < {f_gate}")
            self.assertGreaterEqual(b_mean, b_gate, f"{kind} bar F={b_mean:.3f} < {b_gate}")

        # Free-time passages detected cleanly on fermata / stop_middle / mix_free
        for name in ("fermata", "stop_middle", "mix_free"):
            for n, row, _, _ in by_kind["drums"] + by_kind["mix"]:
                if n == name:
                    self.assertGreaterEqual(row["free"], 0.65, f"{name} free={row['free']}")
                    self.assertLessEqual(row["stray"], 2, f"{name} stray={row['stray']}")

        # Calibration: sure beats (>= 0.85) are right far more often than lower-confidence beats (< 0.70)
        calib = [x for group in by_kind.values() for _, r, _, _ in group for x in r.get("calib", [])]
        hi = [ok for c, ok in calib if c >= 0.85]
        lo = [ok for c, ok in calib if c < 0.70]
        self.assertGreater(len(hi), 100)
        self.assertGreaterEqual(float(np.mean(hi)), 0.95)
        if lo:
            self.assertGreater(float(np.mean(hi)), float(np.mean(lo)))


@unittest.skipUnless(os.environ.get("HX_TEMPO_LONG"), "set HX_TEMPO_LONG=1 to run the full 74-song held gate")
class TestTempoMapHeldGateLong(unittest.TestCase):
    """Full held-set gate across all 74 unseen songs (including held-only five_four, one_drop, mix_meters)."""

    def test_full_held_gates_and_speed(self):
        rows = TT.run("held", "new", jobs=1)
        by_kind = {}
        for r in rows:
            by_kind.setdefault(r["kind"], []).append(r)
        for kind, f_gate, b_gate in (("drums", 0.95, 0.90), ("control", 0.95, 0.90),
                                     ("mix", 0.90, 0.85), ("solo", 0.85, 0.75)):
            rs = by_kind[kind]
            self.assertGreaterEqual(TT.mean(rs, "F"), f_gate, f"held {kind} beat F")
            self.assertGreaterEqual(TT.mean(rs, "barF"), b_gate, f"held {kind} bar F")
        sec_per_min = sum(r["secs"] for r in rows) / sum(r["dur"] for r in rows) * 60.0
        self.assertLess(sec_per_min * 4.0, 15.0, f"4-minute song projected {sec_per_min * 4:.2f} s >= 15 s")


class TestTempoSolveFixesAndFirstFile(unittest.TestCase):
    """Corrections as data (solve(ev, fixes) < 1 s, pins never move), multitrack weighting, and first_file."""

    def test_fixes_fast_resolve_and_pins_never_move(self):
        wav, _ = TT.song_file("verse_chorus", 101)
        ev = TE.evidence(wav)
        base = TS.solve(ev)
        self.assertGreater(len(base["beats"]), 20)

        # 1. Pin "one" at a specific beat — must stay exact and solve in < 1 s
        target_t = float(base["beats"][6]["t"])
        t0 = time.perf_counter()
        r1 = TS.solve(ev, fixes=[{"kind": "one", "t": target_t}])
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 1.0, f"re-solve took {elapsed:.3f} s")
        pinned_beats = [b for b in r1["beats"] if b["pinned"]]
        self.assertTrue(any(abs(b["t"] - target_t) < 1e-3 for b in pinned_beats))
        real_bars = [b for b in r1["bars"] if b["kind"] == "bar"]
        self.assertTrue(any(abs(b["start"] - target_t) < 1e-3 for b in real_bars))

        # 2. Taps over a range — every tap kept exact
        taps = [10.0, 10.62, 11.25, 11.87]
        r2 = TS.solve(ev, fixes=[{"kind": "taps", "times": taps, "first_is_one": True}])
        for tp in taps:
            self.assertTrue(any(abs(b["t"] - tp) < 1e-3 and b["pinned"] for b in r2["beats"]), f"tap {tp} moved")

        # 3. Free range — no beats placed strictly inside [15.0, 21.0]
        r3 = TS.solve(ev, fixes=[{"kind": "free", "start": 15.0, "end": 21.0}])
        self.assertFalse(any(15.1 < b["t"] < 20.9 for b in r3["beats"]))
        self.assertTrue(any(f["start"] <= 15.1 and f["end"] >= 20.9 for f in r3["free"]))

        # 4. Meter override (3/4) and half/double scale
        r4 = TS.solve(ev, fixes=[{"kind": "meter", "num": 3, "den": 4}])
        bars3 = [b for b in r4["bars"] if b["kind"] == "bar"]
        self.assertTrue(all((b["num"], b["den"]) == (3, 4) for b in bars3))

        r5 = TS.solve(ev, fixes=[{"kind": "scale", "factor": 0.5}])
        self.assertLess(r5["bpm"], base["bpm"] * 0.65)

    def test_multitrack_weighting_and_guide(self):
        wav, song = TT.song_file("verse_chorus", 101)
        y_drums, _ = TE.read_mono(wav)
        t = np.arange(len(y_drums), dtype=np.float32) / TE.SR
        y_pad = (0.3 * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32)
        ev_auto = TE.from_tracks([("Pad", y_pad, 0.0), ("Drums", y_drums, 0.0)])
        weights = dict(ev_auto.names)
        self.assertGreater(weights["Drums"], weights["Pad"])
        res = TS.solve(ev_auto)
        row = TT.measure(TT.flat(res), song)
        self.assertGreaterEqual(row["F"], 0.95)

        ev_guide = TE.from_tracks([("Pad", y_pad, 0.0), ("Drums", y_drums, 0.0)], guide="Drums")
        self.assertEqual(dict(ev_guide.names)["Drums"], 1.0)

    def test_a_guide_track_that_is_not_there_is_said(self):
        from hypnomix.session import tempomap as TM
        tracks = [("Drums", None, 0.0), ("Bass", None, 0.0)]
        self.assertEqual(TM._guide_name("drums", tracks, "Song"), "Drums")
        self.assertIsNone(TM._guide_name(None, tracks, "Song"))
        with self.assertRaises(SystemExit) as stop:
            TM._guide_name("Nobody", tracks, "Song")
        self.assertEqual(str(stop.exception), "no track named 'Nobody' with audio in Song. The tracks: Drums, Bass")

    def test_first_file_quick_and_full_callback(self):
        wav, song = TT.song_file("fixed_grid", 101)
        seen = []
        full = TS.first_file(str(wav), callback=seen.append)
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0]["quick"])
        self.assertFalse(full["quick"])
        self.assertTrue(full["steady"])
        self.assertEqual(full["mode"], "steady")
        self.assertEqual(full["meter"], [4, 4])
        true_bpm = 60.0 / float(np.median(np.diff(song.beats)))
        self.assertLessEqual(abs(full["bpm"] - true_bpm), 0.015)


class TestDAWWritersAndClick(unittest.TestCase):
    """Live .als (meter changes + steady), Studio .ardour (meter changes + steady), REAPER .rpp, and click checks."""

    def test_reaper_follow_human_with_meters_and_steady_and_conform(self):
        import shutil
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            # 1. Human song with meter changes (4/4 -> 3/4 -> 4/4)
            wav_src, song_m = TT.song_file("mix_meters", 901)
            shutil.copy2(wav_src, td / "meters.wav")
            rpp_m = _make_rpp(td / "Meters.rpp", "meters.wav", len(song_m.audio) / song_m.sr)
            out_m = td / "Meters (map).rpp"
            rc, out = _hx("tempomap", rpp_m, "--track", "Drums", "--follow", "--apply", out_m)
            self.assertEqual(rc, 0, out)
            self.assertTrue(out_m.exists())
            root = rpp.load(out_m)
            env = root.chunk("TEMPOENVEX")
            self.assertIsNotNone(env)
            pts = env.lines("PT")
            self.assertGreater(len(pts), 10)
            # Must contain packed time signature markers (both 4/4 and 3/4)
            sigs = {TR.unpack_timesig(int(float(p.tokens[4]))) for p in pts if len(p.tokens) > 4 and int(float(p.tokens[4])) > 0}
            self.assertIn((4, 4), sigs)
            self.assertIn((3, 4), sigs)
            self.assertEqual(rpp_edit.check(rpp_m, out_m), [])

            # 2. Fixed-grid song -> ONE TEMPO line exact to 0.01 BPM, no TEMPOENVEX clutter
            wav_fg_src, song_fg = TT.song_file("fixed_grid", 101)
            shutil.copy2(wav_fg_src, td / "fg.wav")
            rpp_fg = _make_rpp(td / "Grid.rpp", "fg.wav", len(song_fg.audio) / song_fg.sr)
            out_fg = td / "Grid (map).rpp"
            rc, out = _hx("tempomap", rpp_fg, "--follow", "--apply", out_fg)
            self.assertEqual(rc, 0, out)
            root_fg = rpp.load(out_fg)
            self.assertIsNone(root_fg.chunk("TEMPOENVEX"))
            bpm_written = float(root_fg.line("TEMPO").tokens[1])
            true_bpm = 60.0 / float(np.median(np.diff(song_fg.beats)))
            self.assertLessEqual(abs(bpm_written - true_bpm), 0.015)

            # 3. REAPER --conform writes stretch markers cleanly
            out_conf = td / "Meters (conform).rpp"
            rc, out = _hx("tempomap", rpp_m, "--track", "Drums", "--conform", "--apply", out_conf)
            self.assertEqual(rc, 0, out)
            p_conf = PJ.load(out_conf)
            self.assertGreater(p_conf.tracks[0].clips[0].stretch_markers, 10)

    def test_studio_ardour_meter_changes_and_steady(self):
        import shutil
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            wav_src, song_m = TT.song_file("mix_meters", 901)
            dur = len(song_m.audio) / song_m.sr
            sess_dir = td / "SongMeters"
            ard, af_wav = _make_ardour(sess_dir, "meters.wav", dur, sr=song_m.sr)
            shutil.copy2(wav_src, af_wav)
            out_ard = sess_dir / "SongMeters (map).ardour"
            rc, out = _hx("tempomap", ard, "--track", "Drums", "--follow", "--apply", out_ard.name)
            self.assertEqual(rc, 0, out)
            self.assertTrue(out_ard.exists())
            root = ET.parse(out_ard).getroot()
            meters = [(int(m.get("divisions-per-bar")), int(m.get("note-value"))) for m in root.findall(".//TempoMap/Meters/Meter")]
            self.assertIn((4, 4), meters)
            self.assertIn((3, 4), meters)
            self.assertEqual(ardour_edit.check(ard, out_ard, tempo=True), [])

    def test_live_als_meter_changes_and_steady(self):
        import shutil
        from tests.test_tempo import clip_xml, make_set, root_of
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            wav_src, song_m = TT.song_file("mix_meters", 901)
            shutil.copy2(wav_src, td / "meters.wav")
            dur = len(song_m.audio) / song_m.sr
            als = make_set(td / "Meters.als", [clip_xml(0, 0, dur * 100 / 60, 0, dur, "meters.wav", False)])
            out_als = td / "Meters (follow).als"
            rc, out = _hx("tempomap", als, "--track", "Drums", "--follow", "--apply", out_als)
            self.assertEqual(rc, 0, out)
            self.assertIn("structure OK", out)
            r = root_of(out_als)
            enums = [int(e.get("Value")) for e in r.findall(".//MainTrack//EnumEvent")]
            self.assertIn(B.live_meter_code(4, 4), enums)
            self.assertIn(B.live_meter_code(3, 4), enums)

            # Fixed grid writes ONE tempo point
            wav_fg_src, song_fg = TT.song_file("fixed_grid", 101)
            shutil.copy2(wav_fg_src, td / "fg.wav")
            dur_fg = len(song_fg.audio) / song_fg.sr
            als_fg = make_set(td / "Grid.als", [clip_xml(0, 0, dur_fg * 100 / 60, 0, dur_fg, "fg.wav", False)])
            out_fg = td / "Grid (follow).als"
            rc, out = _hx("tempomap", als_fg, "--track", "Drums", "--follow", "--apply", out_fg)
            self.assertEqual(rc, 0, out)
            r_fg = root_of(out_fg)
            manual_bpm = float(r_fg.find(".//MainTrack/DeviceChain/Mixer/Tempo/Manual").get("Value"))
            true_bpm = 60.0 / float(np.median(np.diff(song_fg.beats)))
            self.assertLessEqual(abs(manual_bpm - true_bpm), 0.015)

    def test_click_silent_in_free_time_and_unsure_click(self):
        wav, song = TT.song_file("stop_middle", 101)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            click_out = td / "click.wav"
            unsure_out = td / "unsure.wav"
            rc, out = _hx("tempomap", wav, "--click", click_out, "--unsure-click", unsure_out)
            self.assertEqual(rc, 0, out)
            self.assertTrue(click_out.exists() and unsure_out.exists())
            # Verify click track alone is silent inside the detected free-time stop
            res = TS.analyse(str(wav))
            self.assertTrue(res["free"])
            ct = B.click_track_from_map(len(song.audio), song.sr, res)
            a, z = res["free"][0]["start"], res["free"][0]["end"]
            mid_seg = ct[int((a + 0.15) * song.sr): int((z - 0.15) * song.sr)]
            self.assertEqual(float(np.max(np.abs(mid_seg))), 0.0)


class TestCausalLiveFollower(unittest.TestCase):
    """Causal live follower: tight vs relaxed, freeze, stop recovery, and CLI --live."""

    def test_tight_relaxed_recovery_and_freeze(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            w_vc, s_vc = TT.song_file("verse_chorus", 101)
            r_tight = TF.follow_file(w_vc, feel="tight")
            r_relax = TF.follow_file(w_vc, feel="relaxed")
            m_tight = TF.measure_live(r_tight, s_vc)
            m_relax = TF.measure_live(r_relax, s_vc)
            self.assertGreaterEqual(m_tight["F"], 0.80)
            self.assertLessEqual(m_relax["steadiness_bpm"], m_tight["steadiness_bpm"] + 0.01)

            # Stop recovery
            w_stop, s_stop = TT.song_file("stop_middle", 101)
            r_stop = TF.follow_file(w_stop, feel="tight")
            m_stop = TF.measure_live(r_stop, s_stop)
            self.assertIsNotNone(m_stop["recovery_s"])
            self.assertLessEqual(m_stop["recovery_s"], 1.5)

            # Freeze holds BPM constant even as incoming audio speeds up
            w_acc, _ = TT.song_file("accel_rit", 101)
            audio_acc, sr_acc = sf.read(str(w_acc), always_2d=True, dtype="float32")
            mono = audio_acc.mean(1)
            f = TF.CausalFollower(sr=sr_acc, feel="tight")
            bpms_frozen = []
            frozen_bpm = None
            did_freeze = False
            for i in range(0, len(mono), 512):
                st = f.process(mono[i:i + 512])
                if st["time_s"] >= 8.0 and not did_freeze:
                    f.freeze(True)
                    frozen_bpm = st["bpm"]
                    did_freeze = True
                elif f.frozen and st["time_s"] <= 20.0:
                    bpms_frozen.append(st["bpm"])
                elif f.frozen and st["time_s"] > 20.0:
                    f.freeze(False)
            self.assertIsNotNone(frozen_bpm)
            self.assertGreater(len(bpms_frozen), 10)
            self.assertTrue(all(abs(b - frozen_bpm) < 1e-3 for b in bpms_frozen))

            # CLI --live
            jout = td / "live.json"
            rc, out = _hx("tempomap", w_vc, "--live", "--feel", "tight", "--json", jout)
            self.assertEqual(rc, 0, out)
            self.assertTrue(jout.exists())
            data = json.loads(jout.read_text(encoding="utf-8"))
            self.assertGreater(len(data["beats"]), 20)


if __name__ == "__main__":
    unittest.main()
