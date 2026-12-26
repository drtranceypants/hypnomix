"""Tests for HypnoDAW Lyric Scanner, Editor, AI lookup, HTTP routes & .txt export."""
from __future__ import annotations

import json
import math
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace

import numpy as np
import soundfile as sf

from hypnomix.app import daw_app_tools as DAT
from hypnomix.app import daw_lyrics as DLY
from hypnomix.app import server as SRV


def _make_vocal_wav(path: Path, sr: int = 16000) -> Path:
    """Create a 6-second WAV with two distinct vocal-band phrases (0.5–2.0s and 3.2–5.0s)."""
    n = sr * 6
    t = np.arange(n, dtype=np.float32) / float(sr)
    sig = np.zeros(n, dtype=np.float32)
    for s0, s1, f0 in ((0.5, 2.0, 260.0), (3.2, 5.0, 330.0)):
        i0, i1 = int(s0 * sr), int(s1 * sr)
        seg_t = t[i0:i1]
        sig[i0:i1] = 0.25 * (
            np.sin(2.0 * math.pi * f0 * seg_t)
            + 0.6 * np.sin(2.0 * math.pi * (f0 * 2.5) * seg_t)
            + 0.3 * np.sin(2.0 * math.pi * (f0 * 4.0) * seg_t)
        )
    sf.write(str(path), sig, sr)
    return path


def _parse_format_and_find_lyrics():
    raw = (
        "[Verse 1]\n"
        "[0:02.0 | Bar 2] Midnight static on the bedroom floor\n"
        "[0:06.0 | Bar 4] Never let go of the signal tonight\n"
    )
    lines = DLY.parse_lyrics_text(raw, bpm=120.0, beats_per_bar=4)
    assert len(lines) == 2
    assert lines[0]["section"] == "Verse 1"
    assert lines[0]["bar"] == 2
    assert lines[1]["bar"] == 4

    # Add word timestamps to test exact word-level lookup
    lines[1]["words"] = [
        {"word": "Never", "start_sec": 6.0, "end_sec": 6.4, "start_beat": 12.0, "end_beat": 12.8},
        {"word": "let", "start_sec": 6.4, "end_sec": 6.7, "start_beat": 12.8, "end_beat": 13.4},
        {"word": "go", "start_sec": 6.7, "end_sec": 7.1, "start_beat": 13.4, "end_beat": 14.2},
    ]
    hits = DLY.find_lyrics(lines, "never let go")
    assert len(hits) == 1
    assert hits[0]["bar"] == 4
    assert abs(hits[0]["start_sec"] - 6.0) < 0.01
    assert abs(hits[0]["end_sec"] - 7.1) < 0.01
    assert "Never let go" in hits[0]["summary"]

    plain = DLY.format_lyrics_txt(lines, include_timestamps=False, title="Signal")
    assert "Signal" in plain
    assert "[Verse 1]" in plain
    assert "Never let go of the signal tonight" in plain
    assert "| Bar" not in plain

    ts = DLY.format_lyrics_txt(lines, include_timestamps=True)
    assert "[0:06.0 | Bar 4] Never let go of the signal tonight" in ts


def _detect_phrases_align_and_scan_fallback(tmp_path: Path):
    wav = _make_vocal_wav(tmp_path / "Lead_Vocal.wav")
    phrases, dur = DLY.detect_vocal_phrases(wav, bpm=120.0, beats_per_bar=4)
    assert abs(dur - 6.0) < 0.05
    assert len(phrases) == 2
    assert 0.3 <= phrases[0]["start_sec"] <= 0.7
    assert 3.0 <= phrases[1]["start_sec"] <= 3.5

    aligned = DLY.align_lyrics_text(
        wav,
        "[Chorus]\nFirst sung line here\nSecond sung line here\n",
        bpm=120.0,
        beats_per_bar=4,
    )
    assert aligned["source"] == "aligned"
    assert len(aligned["lines"]) == 2
    assert aligned["lines"][0]["section"] == "Chorus"
    assert aligned["lines"][1]["start_sec"] > aligned["lines"][0]["start_sec"]

    scanned = DLY.scan_lyrics_from_audio(wav, bpm=120.0, allow_asr=False)
    assert scanned["source"] == "vocal-phrases"
    assert len(scanned["lines"]) == 2


def _save_load_export_txt_and_http_routes(tmp_path: Path):
    sess = tmp_path / "MySong"
    audio_dir = sess / "interchange" / "MySong" / "audiofiles"
    audio_dir.mkdir(parents=True)
    wav = _make_vocal_wav(audio_dir / "Lead_Vox.wav")

    # Scan via HTTP route using session auto-discovery
    status, payload = SRV._v170_route("POST", "/api/daw/lyrics/scan", {
        "session": str(sess),
        "bpm": 120.0,
        "allow_asr": False,
        "save": True,
    })
    assert status == 200
    assert payload["saved"] is True
    assert len(payload["lines"]) == 2
    assert DLY.state_path(sess).is_file()

    # Edit & save via HTTP route
    status, saved = SRV._v170_route("POST", "/api/daw/lyrics/save", {
        "session": str(sess),
        "bpm": 120.0,
        "lines": [
            {"start_sec": 0.5, "end_sec": 2.0, "section": "Verse 1", "text": "Hold the line in the dark"},
            {"start_sec": 3.2, "end_sec": 5.0, "section": "Chorus", "text": "Lift the chorus up high"},
        ],
    })
    assert status == 200
    assert len(saved["lines"]) == 2

    # Find via HTTP route
    status, found = SRV._v170_route("POST", "/api/daw/lyrics/find", {
        "session": str(sess),
        "query": "chorus up high",
    })
    assert status == 200
    assert found["count"] == 1
    assert found["matches"][0]["section"] == "Chorus"

    # Export edited lyrics to .txt via HTTP route
    out_dir = tmp_path / "exports"
    status, exp = SRV._v170_route("POST", "/api/daw/lyrics/export", {
        "session": str(sess),
        "folder": str(out_dir),
        "name": "MySong_lyrics",
        "text": "[Verse 1]\nEdited lyric line one\n\n[Chorus]\nEdited chorus line\n",
        "save": True,
    })
    assert status == 200
    assert exp["ok"] is True
    exported_file = Path(exp["path"])
    assert exported_file.is_file()
    assert exported_file.name == "MySong_lyrics.txt"
    content = exported_file.read_text(encoding="utf-8")
    assert "Edited lyric line one" in content
    assert "Edited chorus line" in content

    # Verify save=True updated session lyrics.json too
    reloaded = DLY.load(sess)
    assert any("Edited chorus line" in ln["text"] for ln in reloaded["lines"])


def _studio_control_lyric_actions(tmp_path: Path):
    sess = tmp_path / "SongSess"
    sess.mkdir()
    engine = SimpleNamespace(session=str(sess))

    assert DAT.is_read_only("lyrics_get") is True
    assert DAT.is_read_only("lyrics_find") is True
    assert DAT.is_read_only("lyrics_scan") is True
    assert DAT.is_read_only("lyrics_save") is False
    assert DAT.is_read_only("lyrics_export") is False

    res_save = DAT.execute("lyrics_save", {
        "bpm": 120,
        "lines": [{"start_sec": 4.0, "end_sec": 7.5, "text": "Falling through the neon rain"}],
    }, engine=engine)
    assert res_save["ok"] is True
    assert res_save["count"] == 1

    res_find = DAT.execute("lyrics_find", {"query": "neon rain"}, engine=engine)
    assert res_find["ok"] is True
    assert res_find["count"] == 1
    assert res_find["matches"][0]["bar"] == 3

    out_dir = tmp_path / "txt_out"
    res_exp = DAT.execute("lyrics_export", {
        "folder": str(out_dir),
        "name": "NeonRain_lyrics.txt",
        "include_timestamps": True,
    }, engine=engine)
    assert res_exp["ok"] is True
    txt = Path(res_exp["path"]).read_text(encoding="utf-8")
    assert "[0:04.0 | Bar 3] Falling through the neon rain" in txt


def _a_scan_never_replaces_lyrics_that_are_there(tmp_path: Path):
    """A scan runs without the person's yes, so it may fill an empty song, never overwrite the words of one that has them."""
    sess = tmp_path / "SongSess"
    sess.mkdir()
    wav = _make_vocal_wav(tmp_path / "vocal.wav")
    engine = SimpleNamespace(session=str(sess))
    scan = {"audio_path": str(wav), "lyrics_text": "first words", "allow_asr": False}
    res = DAT.execute("lyrics_scan", scan, engine=engine)
    assert res["ok"] is True
    assert "first words" in json.dumps(DLY.load(sess)["lines"])                       # an empty song is filled
    before = (sess / "hypnomix" / "lyrics.json").read_bytes()
    res = DAT.execute("lyrics_scan", dict(scan, lyrics_text="planted words"), engine=engine)
    assert res["ok"] is True and res["saved"] is False
    assert (sess / "hypnomix" / "lyrics.json").read_bytes() == before


class DawLyrics(unittest.TestCase):
    """The checks above as unittest cases (the repo runs unittest; tmp_path is a fresh temporary folder)."""

    def _tmp(self) -> Path:
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        return Path(d.name)

    def test_parse_format_and_find_lyrics(self):
        _parse_format_and_find_lyrics()

    def test_detect_phrases_align_and_scan_fallback(self):
        _detect_phrases_align_and_scan_fallback(self._tmp())

    def test_save_load_export_txt_and_http_routes(self):
        _save_load_export_txt_and_http_routes(self._tmp())

    def test_studio_control_lyric_actions(self):
        _studio_control_lyric_actions(self._tmp())

    def test_a_scan_never_replaces_lyrics_that_are_there(self):
        _a_scan_never_replaces_lyrics_that_are_there(self._tmp())


if __name__ == "__main__":
    unittest.main()
