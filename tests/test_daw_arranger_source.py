"""Isolated tests for Studio Arranger real take scanning (POST /api/daw/arranger via ENGINE.session)."""
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw as DW

SCPS = 282240000


def _sc(seconds: float) -> str:
    return f"a{int(round(seconds * SCPS))}"


def _make_drums_wav(path: Path, sr: int, bars: int, bpm: float = 120.0, bpb: int = 4, lead_silence_s: float = 0.0):
    """Synthesize a clean multi-bar drum pattern (kick/snare/hat with section variation)."""
    spb = 60.0 / bpm
    dur_s = bars * bpb * spb
    n = int(round(dur_s * sr))
    y = np.zeros((n, 2), dtype=np.float32)
    t_all = np.arange(n, dtype=np.float64) / sr
    total_beats = bars * bpb
    for b in range(total_beats):
        bar_idx = b // bpb
        beat_in_bar = b % bpb
        t0 = b * spb
        i0 = int(round(t0 * sr))
        # Kick on beats 0 and 2
        if beat_in_bar in (0, 2):
            ln = min(int(0.14 * sr), n - i0)
            if ln > 0:
                tt = np.arange(ln) / sr
                freq = 120.0 * np.exp(-tt * 28.0) + 48.0
                env = np.exp(-tt * 22.0)
                amp = 0.70 if (bar_idx // 4) % 2 == 1 else 0.50
                sig = (amp * env * np.sin(2.0 * np.pi * np.cumsum(freq) / sr)).astype(np.float32)
                y[i0:i0 + ln, 0] += sig
                y[i0:i0 + ln, 1] += sig
        # Snare on beats 1 and 3
        if beat_in_bar in (1, 3):
            ln = min(int(0.11 * sr), n - i0)
            if ln > 0:
                tt = np.arange(ln) / sr
                rng = np.random.default_rng(1000 + b)
                env = np.exp(-tt * 30.0)
                amp = 0.45 if (bar_idx // 4) % 2 == 1 else 0.30
                tone = np.sin(2.0 * np.pi * 190.0 * tt)
                noise = rng.standard_normal(ln)
                sig = (amp * env * (0.5 * tone + 0.5 * noise)).astype(np.float32)
                y[i0:i0 + ln, 0] += sig
                y[i0:i0 + ln, 1] += sig
        # Eighth-note hat
        for sub in (0.0, 0.5):
            hi = int(round((t0 + sub * spb) * sr))
            ln = min(int(0.03 * sr), n - hi)
            if ln > 0:
                tt = np.arange(ln) / sr
                rng = np.random.default_rng(5000 + b * 2 + int(sub * 2))
                sig = (0.12 * np.exp(-tt * 90.0) * rng.standard_normal(ln)).astype(np.float32)
                y[hi:hi + ln, 0] += sig
                y[hi:hi + ln, 1] += sig * 0.9
    if lead_silence_s > 0.0:
        pad = np.zeros((int(round(lead_silence_s * sr)), 2), dtype=np.float32)
        y = np.vstack((pad, y))
    sf.write(str(path), np.clip(y, -0.95, 0.95), sr, subtype="PCM_24")


def _make_bass_wav(path: Path, sr: int, bars: int, bpm: float = 120.0, bpb: int = 4, lead_silence_s: float = 0.0):
    """Synthesize a clean pitched bassline across bars (distinct energy/notes across 4-bar phrases)."""
    spb = 60.0 / bpm
    dur_s = bars * bpb * spb
    n = int(round(dur_s * sr))
    y = np.zeros((n, 2), dtype=np.float32)
    notes_a = [55.0, 55.0, 65.41, 73.42]     # A1, A1, C2, D2
    notes_b = [82.41, 82.41, 73.42, 65.41]   # E2, E2, D2, C2
    for b in range(bars * bpb):
        bar_idx = b // bpb
        beat_in_bar = b % bpb
        phrase = (bar_idx // 4) % 2
        freq = (notes_b if phrase == 1 else notes_a)[beat_in_bar % 4]
        i0 = int(round(b * spb * sr))
        ln = min(int(round(0.88 * spb * sr)), n - i0)
        if ln > 0:
            tt = np.arange(ln) / sr
            att = np.minimum(1.0, tt / 0.01)
            rel = np.exp(-tt * 2.5)
            amp = 0.42 if phrase == 1 else 0.28
            sig = (amp * att * rel * (0.75 * np.sin(2.0 * np.pi * freq * tt) + 0.25 * np.sin(4.0 * np.pi * freq * tt))).astype(np.float32)
            y[i0:i0 + ln, 0] += sig
            y[i0:i0 + ln, 1] += sig
    if lead_silence_s > 0.0:
        pad = np.zeros((int(round(lead_silence_s * sr)), 2), dtype=np.float32)
        y = np.vstack((pad, y))
    sf.write(str(path), np.clip(y, -0.95, 0.95), sr, subtype="PCM_24")


def _write_studio_session(session_dir: Path, name: str, *, sr: int = 44100, bpm: float = 120.0, bpb: int = 4,
                          sources: list, tracks: list) -> Path:
    """Write a minimal valid version-7003 Studio .ardour session XML (never modified by Arranger)."""
    session_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = session_dir / "interchange" / name / "audiofiles"
    audio_dir.mkdir(parents=True, exist_ok=True)

    src_lines = []
    for s in sources:
        src_lines.append(
            f'    <Source name="{s["name"]}" type="{s.get("type", "audio")}" id="{s["id"]}" channel="0"/>'
        )

    route_lines = []
    playlist_lines = []
    for order, tr in enumerate(tracks):
        rid = tr["id"]
        tname = tr["name"]
        kind = tr.get("kind", "audio")
        pl_id = f"pl_{rid}"
        if kind == "midi":
            flags = "MidiTrack"
            pl_attr = f'midi-playlist="{pl_id}"'
            pl_type = "midi"
        else:
            flags = "AudioTrack"
            pl_attr = f'audio-playlist="{pl_id}"'
            pl_type = "audio"
        route_lines.append(
            f'    <Route id="{rid}" name="{tname}" default-type="{pl_type}" active="1" {pl_attr}>'
            f'<PresentationInfo order="{order}" flags="{flags}" color="0"/>'
            f'</Route>'
        )
        reg_lines = []
        for r_idx, rg in enumerate(tr.get("regions") or []):
            r_id = rg.get("id", f"rg_{rid}_{r_idx}")
            pos_s = float(rg.get("start", 0.0))
            len_s = float(rg.get("length", 0.0))
            off_s = float(rg.get("offset", 0.0))
            muted = "1" if rg.get("muted") else "0"
            src_attrs = ""
            for ch_i, sid in enumerate(rg.get("sources") or []):
                src_attrs += f' source-{ch_i}="{sid}" master-source-{ch_i}="{sid}"'
            reg_lines.append(
                f'      <Region id="{r_id}" name="{rg.get("name", tname)}" type="{pl_type}" '
                f'start="{_sc(off_s)}" length="{_sc(len_s)}@{_sc(pos_s)}" '
                f'muted="{muted}" opaque="1" layering-index="{r_idx}" '
                f'scale-amplitude="1" fade-in-active="0" fade-out-active="0"{src_attrs}/>'
            )
        playlist_lines.append(
            f'    <Playlist id="{pl_id}" name="{tname}" type="{pl_type}" orig-track-id="{rid}">\n'
            + "\n".join(reg_lines)
            + "\n    </Playlist>"
        )

    xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<Session version="7003" name="{name}" sample-rate="{sr}">\n'
        f'  <TempoMap superclocks-per-second="{SCPS}">\n'
        f'    <Tempos>\n'
        f'      <Tempo sclock="0" quarters="0:0" npm="{bpm}" enpm="{bpm}" note-type="4" type="Constant"/>\n'
        f'    </Tempos>\n'
        f'    <Meters>\n'
        f'      <Meter sclock="0" quarters="0:0" bbt="1|1|0" divisions-per-bar="{bpb}" note-value="4"/>\n'
        f'    </Meters>\n'
        f'  </TempoMap>\n'
        f'  <Sources>\n' + "\n".join(src_lines) + "\n  </Sources>\n"
        f'  <Routes>\n' + "\n".join(route_lines) + "\n  </Routes>\n"
        f'  <Playlists>\n' + "\n".join(playlist_lines) + "\n  </Playlists>\n"
        f'</Session>\n'
    )
    snap = session_dir / f"{name}.ardour"
    snap.write_text(xml, encoding="utf-8")
    return snap


class ArrangerStudioSourceTests(unittest.TestCase):
    def setUp(self):
        self._orig_session = DW.ENGINE.session
        self._orig_new = DW.ENGINE.new
        self._orig_dirty = DW.ENGINE.dirty
        self._orig_edirty = DW.ENGINE.edirty
        DW.ENGINE.dirty = False
        DW.ENGINE.edirty = False

    def tearDown(self):
        DW.ENGINE.session = self._orig_session
        DW.ENGINE.new = self._orig_new
        DW.ENGINE.dirty = self._orig_dirty
        DW.ENGINE.edirty = self._orig_edirty

    def test_studio_session_two_audio_tracks_returns_real_loopset_and_files(self):
        sr = 44100
        bpm = 120.0
        bpb = 4
        bar_s = (60.0 / bpm) * bpb  # 2.0 s per bar
        take_bars = 16
        take_len_s = take_bars * bar_s  # 32.0 s
        start_bar_0 = 4                 # session bar 5 (starts at 8.0 s)
        region_pos_s = start_bar_0 * bar_s

        with tempfile.TemporaryDirectory(prefix="hx-arranger-src-") as td:
            sdir = Path(td) / "JamSession"
            audio_dir = sdir / "interchange" / "JamSession" / "audiofiles"
            audio_dir.mkdir(parents=True, exist_ok=True)
            _make_drums_wav(audio_dir / "drums.wav", sr, take_bars, bpm=bpm, bpb=bpb)
            # Bass WAV has 4.0 s of leading silence, compensated by region offset=4.0 s
            _make_bass_wav(audio_dir / "bass.wav", sr, take_bars, bpm=bpm, bpb=bpb, lead_silence_s=4.0)

            snap = _write_studio_session(
                sdir,
                "JamSession",
                sr=sr,
                bpm=bpm,
                bpb=bpb,
                sources=[
                    {"id": "s_drums", "name": "drums.wav", "type": "audio"},
                    {"id": "s_bass", "name": "bass.wav", "type": "audio"},
                ],
                tracks=[
                    {
                        "id": "101",
                        "name": "Drums",
                        "kind": "audio",
                        "regions": [{
                            "name": "Drums Take 1",
                            "start": region_pos_s,
                            "length": take_len_s,
                            "offset": 0.0,
                            "sources": ["s_drums"],
                        }],
                    },
                    {
                        "id": "102",
                        "name": "Bass",
                        "kind": "audio",
                        "regions": [{
                            "name": "Bass Take 1",
                            "start": region_pos_s,
                            "length": take_len_s,
                            "offset": 4.0,
                            "sources": ["s_bass"],
                        }],
                    },
                ],
            )
            before_bytes = snap.read_bytes()
            DW.ENGINE.session = str(snap)
            DW.ENGINE.new = None

            code, res = DW.handle_post("/api/daw/arranger", {
                "demo": False,
                "tracks": [
                    {"id": "101", "name": "Drums", "kind": "audio"},
                    {"id": "102", "name": "Bass", "kind": "audio"},
                ],
                "bars": [2, 4],
                "per_track": 3,
                "rows": 8,
                "tempo": bpm,
                "bpb": bpb,
            })

            self.assertEqual(code, 200)
            self.assertTrue(res["ok"])
            self.assertEqual(res["source"], "loopset", res.get("warnings"))
            self.assertEqual(res["tempo"], bpm)
            self.assertEqual(res["bpb"], bpb)
            self.assertEqual([t["id"] for t in res["tracks"]], ["101", "102"])
            self.assertEqual([t["name"] for t in res["tracks"]], ["Drums", "Bass"])

            arranger_dir = (sdir / "HypnoMix" / "arranger").resolve()
            self.assertTrue(arranger_dir.is_dir())
            run_dirs = [p for p in arranger_dir.iterdir() if p.is_dir()]
            self.assertEqual(len(run_dirs), 1)
            # Intermediate full-span stems/ must be removed after render; loops/ stays
            self.assertFalse((run_dirs[0] / "stems").exists(), "stems/ should be deleted after successful render")
            self.assertTrue((run_dirs[0] / "loops").is_dir())
            self.assertFalse(
                any("last saved version" in w for w in res.get("warnings") or []),
                res.get("warnings"),
            )

            for tr in res["tracks"]:
                self.assertGreaterEqual(len(tr["picks"]), 1)
                for p in tr["picks"]:
                    self.assertIsNotNone(p["file"], f"pick missing file: {p}")
                    fp = Path(p["file"])
                    self.assertTrue(fp.is_absolute())
                    self.assertTrue(fp.is_file(), f"rendered loop missing on disk: {fp}")
                    self.assertTrue(str(fp.resolve()).startswith(str(arranger_dir)))
                    info = sf.info(str(fp))
                    self.assertGreater(info.frames, 0)
                    # Session bars: clips start at session bar 5 (bars 5..20)
                    self.assertGreaterEqual(p["bar"], 5)
                    self.assertLessEqual(p["bar"] + p["bars"] - 1, 20)
                    self.assertEqual(p["abs_bar"], p["bar"])
                    self.assertEqual(p["startBeat"], float((p["bar"] - 1) * bpb))
                    self.assertEqual(p["lenBeats"], float(p["bars"] * bpb))

            # Scenes reference our exact track IDs
            self.assertGreaterEqual(len(res["scenes"]), 1)
            for sc in res["scenes"]:
                self.assertTrue(set(sc["slots"].keys()).issubset({"101", "102"}))
                self.assertNotIn("bpm", sc["name"].lower())

            # Session XML was opened read-only and never modified
            self.assertEqual(snap.read_bytes(), before_bytes)

    def test_midi_track_skipped_with_warning(self):
        sr = 44100
        bpm = 120.0
        bpb = 4
        bar_s = (60.0 / bpm) * bpb
        take_bars = 12

        with tempfile.TemporaryDirectory(prefix="hx-arranger-midi-") as td:
            sdir = Path(td) / "MidiMix"
            audio_dir = sdir / "interchange" / "MidiMix" / "audiofiles"
            audio_dir.mkdir(parents=True, exist_ok=True)
            _make_drums_wav(audio_dir / "drums.wav", sr, take_bars, bpm=bpm, bpb=bpb)

            snap = _write_studio_session(
                sdir,
                "MidiMix",
                sr=sr,
                bpm=bpm,
                bpb=bpb,
                sources=[
                    {"id": "s_drums", "name": "drums.wav", "type": "audio"},
                    {"id": "s_keys", "name": "keys.mid", "type": "midi"},
                ],
                tracks=[
                    {
                        "id": "201",
                        "name": "Drums",
                        "kind": "audio",
                        "regions": [{
                            "name": "Drums Take",
                            "start": 0.0,
                            "length": take_bars * bar_s,
                            "offset": 0.0,
                            "sources": ["s_drums"],
                        }],
                    },
                    {
                        "id": "202",
                        "name": "Keys",
                        "kind": "midi",
                        "regions": [{
                            "name": "Keys MIDI",
                            "start": 0.0,
                            "length": take_bars * bar_s,
                            "offset": 0.0,
                            "sources": ["s_keys"],
                        }],
                    },
                ],
            )
            DW.ENGINE.session = str(snap)
            DW.ENGINE.new = None

            # Audio + MIDI -> scans audio, skips MIDI with warning
            code, res = DW.handle_post("/api/daw/arranger", {
                "demo": False,
                "tracks": [
                    {"id": "201", "name": "Drums", "kind": "audio"},
                    {"id": "202", "name": "Keys", "kind": "midi"},
                ],
                "bars": [2, 4],
                "per_track": 2,
                "tempo": bpm,
                "bpb": bpb,
            })
            self.assertEqual(code, 200)
            self.assertEqual(res["source"], "loopset")
            self.assertEqual([t["id"] for t in res["tracks"]], ["201"])
            self.assertTrue(all(Path(p["file"]).is_file() for p in res["tracks"][0]["picks"]))
            self.assertTrue(
                any("MIDI tracks aren't scanned yet" in w for w in res["warnings"]),
                res["warnings"],
            )

            # MIDI-only selection -> studio-stub fallback with warning (never 500)
            code2, res2 = DW.handle_post("/api/daw/arranger", {
                "demo": False,
                "tracks": [{"id": "202", "name": "Keys", "kind": "midi"}],
                "bars": [2, 4],
                "per_track": 2,
                "tempo": bpm,
                "bpb": bpb,
            })
            self.assertEqual(code2, 200)
            self.assertEqual(res2["source"], "studio-stub")
            self.assertTrue(
                any("MIDI tracks aren't scanned yet" in w for w in res2["warnings"]),
                res2["warnings"],
            )

    def test_missing_source_file_falls_back_to_stub_with_warning(self):
        with tempfile.TemporaryDirectory(prefix="hx-arranger-missing-") as td:
            sdir = Path(td) / "MissingAudio"
            snap = _write_studio_session(
                sdir,
                "MissingAudio",
                sr=44100,
                bpm=120.0,
                bpb=4,
                sources=[{"id": "s_gone", "name": "deleted_take.wav", "type": "audio"}],
                tracks=[{
                    "id": "301",
                    "name": "Guitar",
                    "kind": "audio",
                    "regions": [{
                        "name": "Guitar Take",
                        "start": 0.0,
                        "length": 16.0,
                        "offset": 0.0,
                        "sources": ["s_gone"],
                    }],
                }],
            )
            DW.ENGINE.session = str(snap)
            DW.ENGINE.new = None

            code, res = DW.handle_post("/api/daw/arranger", {
                "demo": False,
                "tracks": [{"id": "301", "name": "Guitar", "kind": "audio"}],
                "bars": [2, 4],
                "per_track": 2,
            })
            self.assertEqual(code, 200)
            self.assertEqual(res["source"], "studio-stub")
            self.assertTrue(
                any("deleted_take.wav" in w for w in res["warnings"]),
                res["warnings"],
            )

    def test_no_session_and_loopset_error_fall_back_to_stub_never_500(self):
        # Case A: no session open
        DW.ENGINE.session = None
        DW.ENGINE.new = None
        code, res = DW.handle_post("/api/daw/arranger", {"demo": False, "bars": [2, 4], "per_track": 2})
        self.assertEqual(code, 200)
        self.assertEqual(res["source"], "studio-stub")
        self.assertTrue(any("no Studio session" in w for w in res["warnings"]), res["warnings"])

        # Case B: loopset fails mid-scan -> still 200 studio-stub + warning, failed run folder cleaned up
        with tempfile.TemporaryDirectory(prefix="hx-arranger-err-") as td:
            sdir = Path(td) / "ErrSession"
            audio_dir = sdir / "interchange" / "ErrSession" / "audiofiles"
            audio_dir.mkdir(parents=True, exist_ok=True)
            _make_drums_wav(audio_dir / "drums.wav", 44100, 8, bpm=120.0, bpb=4)
            snap = _write_studio_session(
                sdir,
                "ErrSession",
                sr=44100,
                bpm=120.0,
                bpb=4,
                sources=[{"id": "s1", "name": "drums.wav", "type": "audio"}],
                tracks=[{
                    "id": "401",
                    "name": "Drums",
                    "kind": "audio",
                    "regions": [{"name": "D", "start": 0.0, "length": 16.0, "offset": 0.0, "sources": ["s1"]}],
                }],
            )
            DW.ENGINE.session = str(snap)
            with mock.patch.object(DW, "_run_loopset_json", side_effect=RuntimeError("simulated loopset failure")):
                code2, res2 = DW.handle_post("/api/daw/arranger", {
                    "demo": False,
                    "tracks": [{"id": "401", "name": "Drums", "kind": "audio"}],
                    "bars": [2, 4],
                    "per_track": 2,
                })
            self.assertEqual(code2, 200)
            self.assertEqual(res2["source"], "studio-stub")
            self.assertTrue(any("simulated loopset failure" in w for w in res2["warnings"]), res2["warnings"])
            arranger_root = sdir / "HypnoMix" / "arranger"
            remaining = [p for p in arranger_root.iterdir() if p.is_dir()] if arranger_root.is_dir() else []
            self.assertEqual(remaining, [])

    def test_cleanup_keeps_only_newest_three_arranger_folders(self):
        sr = 44100
        bpm = 120.0
        bpb = 4
        with tempfile.TemporaryDirectory(prefix="hx-arranger-prune-") as td:
            sdir = Path(td) / "PruneSession"
            audio_dir = sdir / "interchange" / "PruneSession" / "audiofiles"
            audio_dir.mkdir(parents=True, exist_ok=True)
            _make_drums_wav(audio_dir / "drums.wav", sr, 12, bpm=bpm, bpb=bpb)
            snap = _write_studio_session(
                sdir,
                "PruneSession",
                sr=sr,
                bpm=bpm,
                bpb=bpb,
                sources=[{"id": "s1", "name": "drums.wav", "type": "audio"}],
                tracks=[{
                    "id": "501",
                    "name": "Drums",
                    "kind": "audio",
                    "regions": [{"name": "D", "start": 0.0, "length": 24.0, "offset": 0.0, "sources": ["s1"]}],
                }],
            )
            arranger_root = sdir / "HypnoMix" / "arranger"
            old_names = ["20260101-000001", "20260101-000002", "20260101-000003", "20260101-000004"]
            base_t = time.time() - 3600
            for idx, nm in enumerate(old_names):
                d = arranger_root / nm
                d.mkdir(parents=True, exist_ok=True)
                (d / "marker.txt").write_text(nm, encoding="utf-8")
                os.utime(d, (base_t + idx * 10, base_t + idx * 10))

            DW.ENGINE.session = str(snap)
            DW.ENGINE.new = None
            code, res = DW.handle_post("/api/daw/arranger", {
                "demo": False,
                "tracks": [{"id": "501", "name": "Drums", "kind": "audio"}],
                "bars": [2, 4],
                "per_track": 2,
                "tempo": bpm,
                "bpb": bpb,
            })
            self.assertEqual(code, 200)
            self.assertEqual(res["source"], "loopset")

            kept = sorted(p.name for p in arranger_root.iterdir() if p.is_dir())
            self.assertEqual(len(kept), 3)
            self.assertNotIn("20260101-000001", kept)
            self.assertNotIn("20260101-000002", kept)
            self.assertIn("20260101-000003", kept)
            self.assertIn("20260101-000004", kept)

    def test_region_source_offset_and_breakdown_part_family(self):
        # Optional: Breakdown maps to Bridge in Python matcher
        self.assertEqual(DW._arranger_part_family("Breakdown"), "Bridge")
        self.assertEqual(DW._arranger_part_family("Breakdown 2"), "Bridge")
        self.assertEqual(DW._arranger_part_family("Daybreak"), "Section")

        # Verify _arranger_read_region_audio applies non-zero source offset accurately
        from hypnomix.project.model import Clip, Take

        sr = 44100
        with tempfile.TemporaryDirectory(prefix="hx-arranger-off-") as td:
            wav = Path(td) / "offset_src.wav"
            t = np.arange(sr * 2, dtype=np.float64) / sr
            tone = (0.5 * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.float32)
            # First 2 s silent, next 2 s 440 Hz tone
            audio = np.concatenate((np.zeros(sr * 2, dtype=np.float32), tone))
            sf.write(str(wav), audio, sr, subtype="FLOAT")

            clip = Clip(
                name="OffsetClip",
                start=0.0,
                length=1.0,
                takes=[Take(name="T", path=wav, offset=2.0, gain=1.0, kind="audio")],
                gain=1.0,
                fade_in=0.0,
                fade_out=0.0,
                opaque=True,
            )
            warn = []
            seg, _ = DW._arranger_read_region_audio(clip, sr, warn, "Synth")
            self.assertEqual(warn, [])
            self.assertIsNotNone(seg)
            self.assertEqual(seg.shape, (sr, 1))
            rms = float(np.sqrt(np.mean(seg.astype(np.float64) ** 2)))
            self.assertGreater(rms, 0.30)

    def test_unsaved_engine_dirty_flag_adds_warning(self):
        sr = 44100
        bpm = 120.0
        bpb = 4
        with tempfile.TemporaryDirectory(prefix="hx-arranger-dirty-") as td:
            sdir = Path(td) / "DirtySession"
            audio_dir = sdir / "interchange" / "DirtySession" / "audiofiles"
            audio_dir.mkdir(parents=True, exist_ok=True)
            _make_drums_wav(audio_dir / "drums.wav", sr, 12, bpm=bpm, bpb=bpb)
            snap = _write_studio_session(
                sdir,
                "DirtySession",
                sr=sr,
                bpm=bpm,
                bpb=bpb,
                sources=[{"id": "s1", "name": "drums.wav", "type": "audio"}],
                tracks=[{
                    "id": "601",
                    "name": "Drums",
                    "kind": "audio",
                    "regions": [{"name": "D", "start": 0.0, "length": 24.0, "offset": 0.0, "sources": ["s1"]}],
                }],
            )
            DW.ENGINE.session = str(snap)
            DW.ENGINE.new = None
            expected = "Scanned the last saved version; save to include recent edits."

            # App-tracked dirty flag
            with mock.patch.object(DW.ENGINE, "dirty", True), mock.patch.object(DW.ENGINE, "edirty", False):
                code, res = DW.handle_post("/api/daw/arranger", {
                    "demo": False,
                    "tracks": [{"id": "601", "name": "Drums", "kind": "audio"}],
                    "bars": [2, 4],
                    "per_track": 2,
                    "tempo": bpm,
                    "bpb": bpb,
                })
            self.assertEqual(code, 200)
            self.assertEqual(res["source"], "loopset")
            self.assertIn(expected, res["warnings"])

            # Engine-owned edirty flag
            with mock.patch.object(DW.ENGINE, "dirty", False), mock.patch.object(DW.ENGINE, "edirty", True):
                code2, res2 = DW.handle_post("/api/daw/arranger", {
                    "demo": False,
                    "tracks": [{"id": "601", "name": "Drums", "kind": "audio"}],
                    "bars": [2, 4],
                    "per_track": 2,
                    "tempo": bpm,
                    "bpb": bpb,
                })
            self.assertEqual(code2, 200)
            self.assertEqual(res2["source"], "loopset")
            self.assertIn(expected, res2["warnings"])

    def test_explicit_session_arg_and_track_cap_and_timeout_cleanup(self):
        sr = 44100
        bpm = 120.0
        bpb = 4
        with tempfile.TemporaryDirectory(prefix="hx-arranger-ch09-") as td:
            sdir = Path(td) / "BigSession"
            audio_dir = sdir / "interchange" / "BigSession" / "audiofiles"
            audio_dir.mkdir(parents=True, exist_ok=True)
            _make_drums_wav(audio_dir / "take.wav", sr, 8, bpm=bpm, bpb=bpb)

            names = [
                "Drums", "Bass", "Lead Vocal", "Keys", "Synth Pad", "Guitar",
                "Percussion", "FX Riser", "Ambience", "Empty Audio",
            ]
            sources = [{"id": "s1", "name": "take.wav", "type": "audio"}]
            tracks = []
            for idx, nm in enumerate(names):
                regs = [] if nm == "Empty Audio" else [{
                    "name": f"{nm} Take",
                    "start": 0.0,
                    "length": 16.0 - idx * 0.25,
                    "offset": 0.0,
                    "sources": ["s1"],
                }]
                tracks.append({"id": str(700 + idx), "name": nm, "kind": "audio", "regions": regs})

            snap = _write_studio_session(
                sdir,
                "BigSession",
                sr=sr,
                bpm=bpm,
                bpb=bpb,
                sources=sources,
                tracks=tracks,
            )
            DW.ENGINE.session = "/some/other/session.ardour"
            DW.ENGINE.new = None

            seen_stems = []

            def fake_loopset_json(**kwargs):
                stems = sorted(p.name for p in Path(kwargs["stems_dir"]).glob("*.wav"))
                seen_stems.extend(stems)
                return {
                    "tempo": bpm,
                    "bpb": bpb,
                    "stems": [Path(n).stem for n in stems],
                    "picks": [{
                        "stem": Path(stems[0]).stem,
                        "rank": 1,
                        "part": "Chorus",
                        "bar": 1,
                        "bars": 4,
                        "score": 0.9,
                        "seam": 0.9,
                        "tune_score": 0.9,
                        "timing_score": 0.9,
                        "files": {Path(stems[0]).stem: str(Path(kwargs["stems_dir"]).parent / "loops" / "x.wav")},
                    }],
                }

            with mock.patch.object(DW, "_run_loopset_json", side_effect=fake_loopset_json), \
                    mock.patch.object(DW.ENGINE, "dirty", True):
                code, res = DW.handle_post("/api/daw/arranger", {
                    "session": str(snap),
                    "bars": [2, 4],
                    "per_track": 2,
                })
            self.assertEqual(code, 200)
            self.assertEqual(res["source"], "loopset")
            self.assertEqual(len(seen_stems), DW.ARRANGER_DEFAULT_MAX_TRACKS)
            self.assertTrue(any("Scanned top 6 of 9 audio tracks" in w for w in res["warnings"]), res["warnings"])
            self.assertFalse(
                any("Scanned the last saved version" in w for w in res["warnings"]),
                "dirty warning belongs to active ENGINE.session only",
            )

            # TimeoutExpired inside _run_loopset_json cleans up run_dir and returns 200 stub cleanly
            def boom_timeout(**kwargs):
                raise subprocess.TimeoutExpired(cmd="loopset", timeout=45)

            arranger_root = sdir / "HypnoMix" / "arranger"
            for child in list(arranger_root.iterdir()):
                if child.is_dir():
                    import shutil
                    shutil.rmtree(child, ignore_errors=True)
            with mock.patch.object(DW, "_run_loopset_json", side_effect=boom_timeout):
                code_t, res_t = DW.handle_post("/api/daw/arranger", {
                    "session": str(snap),
                    "bars": [2, 4],
                    "per_track": 2,
                })
            self.assertEqual(code_t, 200)
            self.assertEqual(res_t["source"], "studio-stub")
            self.assertTrue(any("timed out" in w for w in res_t["warnings"]), res_t["warnings"])
            remaining = [p for p in arranger_root.iterdir() if p.is_dir()] if arranger_root.is_dir() else []
            self.assertEqual(remaining, [])


if __name__ == "__main__":
    unittest.main()
