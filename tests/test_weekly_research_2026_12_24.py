"""Tests for 2026-12-24 Weekly AI Audio Research quick-win features:
1. Clip Actions in Universal Command Palette (Split Stems 6-Stem, Audio to MIDI, Replace Part, Jam From Here).
2. Score-First ABC-notation -> MIDI Sketch for ACE Music V1 Flash.
"""
from __future__ import annotations

from pathlib import Path

from hypnomix.app import daw_generate
from hypnomix.create import abc_midi


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_command_palette_has_clip_actions() -> None:
    js = (REPO_ROOT / "hypnomix/app/daw/js/command_palette.js").read_text(encoding="utf-8")
    for action_id in (
        "act:clipSplitStems6",
        "act:clipAudioToMidi",
        "act:clipReplacePart",
        "act:clipJamFromHere",
    ):
        assert action_id in js, f"Missing Clip Action {action_id} in command_palette.js"


def test_abc_midi_parses_headers_melody_and_chords() -> None:
    sample = """
    X:1
    T:Midnight Sketch
    M:4/4
    L:1/8
    Q:1/4=124
    K:Am
    "Am"A2 c2 e2 a2 | "F"F2 A2 c2 f2 | "C"C2 E2 G2 c2 | "G7"G2 B2 d2 g2 |
    """
    res = abc_midi.score_to_midi_clips(sample)
    assert res["ok"] is True
    assert res["title"] == "Midnight Sketch"
    assert res["bpm"] == 124.0
    assert res["key"] == "Am"
    assert len(res["clips"]) == 2
    roles = {c["role"]: c for c in res["clips"]}
    assert "melody" in roles and "chords" in roles
    assert len(roles["melody"]["notes"]) == 16
    # First note A4 = MIDI 69, duration = 2 * 0.5 = 1.0 beat
    first = roles["melody"]["notes"][0]
    assert first["pitch"] == 69
    assert first["start_beat"] == 0.0
    assert first["duration_beats"] == 1.0
    # Four chords: Am (3 notes) + F (3) + C (3) + G7 (4) = 13 chord notes
    assert len(roles["chords"]["notes"]) == 13
    assert "local-only" in res["license_note"]


def test_daw_generate_exposes_abc_midi_and_status_flag() -> None:
    status = daw_generate.get_status()
    ace = [e for e in status["engines"] if e["id"] == "ace-music-v1-flash"]
    assert len(ace) == 1
    assert ace[0].get("supports_abc_midi") is True
    res = daw_generate.abc_to_midi_sketch("T:Quick\nL:1/4\n\"C\"C E G c")
    assert res["ok"] is True
    assert len(res["clips"]) == 2
