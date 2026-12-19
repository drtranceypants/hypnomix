"""Tests for Audial-Assist-inspired HypnoDAW & HypnoMix upgrades:
- OpenCode CLI provider support
- 3-tier autonomy modes (ask_all / ask_destructive / never_ask)
- Atomic per-turn undo ledger + hand-edit guard
- Automatic user-edit delta injection
- Batched DAW execution (run_batch)
- 100% local Mix Check & Align MIDI to Audio
"""
from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np
import pytest


def _write_stereo_wav(path: Path, samples: np.ndarray, sr: int = 44100) -> Path:
    clipped = np.clip(samples, -1.0, 1.0)
    pcm = (clipped * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(pcm.shape[1])
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


def test_opencode_cli_provider_argv_and_auth():
    from hypnomix.app import cli_provider as CP

    assert "opencode" in CP.CLIS
    argv = CP.build_argv("opencode", "/usr/local/bin/opencode", "hello", "sys")
    assert argv[:2] == ["/usr/local/bin/opencode", "run"]
    assert "sys" in argv[2] and "hello" in argv[2]

    s_argv, stdin_text, tmp = CP._stdin_invocation("opencode", "/usr/local/bin/opencode", "hello", "sys")
    assert s_argv == ["/usr/local/bin/opencode", "run", "-"]
    assert "hello" in (stdin_text or "")
    assert tmp is None

    assert CP.is_auth_error("Please run 'opencode auth login' first")
    assert "opencode auth login" in CP.auth_error_message("opencode")


def test_autonomy_modes_and_destructive_guard(tmp_path, monkeypatch):
    from hypnomix.app import chat

    monkeypatch.setattr(chat, "CONF", tmp_path / "chat.json")
    assert chat.autonomy_mode() == "ask_all"
    assert chat.should_ask_daw_approval("track_set_fader") is True
    assert chat.should_ask_daw_approval("track_remove") is True

    view = chat.update_settings({"autonomy": "ask_destructive"})
    assert view["autonomy"] == "ask_destructive"
    assert chat.should_ask_daw_approval("track_set_fader") is False
    assert chat.should_ask_daw_approval("track_remove") is True
    assert chat.should_ask_daw_approval("session_export_mix") is True

    view = chat.update_settings({"autonomy": "never_ask"})
    assert view["autonomy"] == "never_ask"
    assert chat.should_ask_daw_approval("track_set_fader") is False
    assert chat.should_ask_daw_approval("track_remove") is False

    with pytest.raises(ValueError):
        chat.update_settings({"autonomy": "invalid_mode"})


def test_atomic_turn_undo_and_hand_edit_guard(monkeypatch):
    from hypnomix.app import chat, daw as DW

    calls = []

    class FakeEngine:
        def call(self, method, params, timeout=20.0):
            calls.append((method, params))
            return {"content": [{"text": "{}"}]}

    monkeypatch.setattr(DW, "ENGINE", FakeEngine())
    monkeypatch.setattr(chat, "_save", lambda: None)

    with chat.LOCK:
        chat.CHAT["turn_id"] = "t-unit-1"
        chat.CHAT["last_turn"] = {"turn_id": "", "changes": [], "user_edited_since": False, "undone": False}
        chat.CHAT["user_deltas"] = []

    chat.record_turn_change(
        "track_set_fader", title="Set Lead Vocal fader",
        undo_kind="set", undo_call={"tool": "track_set_fader", "arguments": {"id": "1", "db": -3.0}},
    )
    chat.record_turn_change(
        "region_move", title="Move region", undo_kind="engine", undo_call=None,
    )

    lt = chat.last_turn_view()
    assert lt["count"] == 2
    assert lt["can_undo"] is True

    res = chat.undo_last_turn()
    assert res["ok"] is True
    assert res["undone_count"] == 2
    # Reversed order: region_move (session_undo) first, then track_set_fader inverse
    assert calls[0][1]["name"] == "session_undo"
    assert calls[1][1]["name"] == "track_set_fader"
    assert calls[1][1]["arguments"] == {"id": "1", "db": -3.0}

    # New turn + manual user edit -> hand-edit guard must REFUSE undo
    calls.clear()
    with chat.LOCK:
        chat.CHAT["turn_id"] = "t-unit-2"
    chat.record_turn_change(
        "track_set_pan", title="Pan Guitar",
        undo_kind="set", undo_call={"tool": "track_set_pan", "arguments": {"id": "2", "position": 0.5}},
    )
    d = chat.mark_user_edit("Moved Lead Vocal fader to -1.5 dB", category="mixer")
    assert d["user_edited_since"] is True
    assert d["user_deltas_count"] == 1

    refused = chat.undo_last_turn()
    assert refused["ok"] is False
    assert refused["refused"] is True
    assert calls == []


def test_local_mix_check_metrics_and_suggestions(tmp_path):
    from hypnomix.app.daw_local_tools import run_mix_check

    sr = 44100
    t = np.arange(sr, dtype=np.float32) / sr
    # Out-of-phase loud sine to trigger both clipping/peak and stereo correlation warnings
    sig = 0.99 * np.sin(2.0 * math.pi * 250.0 * t)
    stereo = np.stack([sig, -sig], axis=1)
    wav = _write_stereo_wav(tmp_path / "phase_loud.wav", stereo, sr=sr)

    res = run_mix_check(wav)
    assert res["ok"] is True
    assert res["peak_dbfs"] > -0.3
    assert res["stereo_correlation"] < -0.9
    assert "250 Hz" in res["octave_bands_dbfs"]
    assert any("Stereo correlation" in s for s in res["suggestions"])
    assert any("peak" in s.lower() for s in res["suggestions"])


def test_local_align_midi_to_audio(tmp_path):
    from hypnomix.app.daw_local_tools import align_midi_to_audio

    sr = 44100
    n = sr * 2
    audio = np.zeros((n, 2), dtype=np.float32)
    # Place crisp transient clicks at 0.500s and 1.000s
    for onset_sec in (0.500, 1.000):
        i = int(onset_sec * sr)
        burst = np.exp(-np.arange(800) / 120.0) * np.sin(2.0 * math.pi * 1200.0 * np.arange(800) / sr)
        audio[i:i + 800, 0] += burst.astype(np.float32)
        audio[i:i + 800, 1] += burst.astype(np.float32)
    wav = _write_stereo_wav(tmp_path / "clicks.wav", audio, sr=sr)

    # MIDI notes intentionally off by +30 ms and -25 ms (at 120 BPM, 1 beat = 0.5s)
    notes = [
        {"pitch": 60, "start_beats": 1.06, "duration_beats": 0.5, "velocity": 100},   # 0.530s -> should nudge ~-30ms
        {"pitch": 64, "start_beats": 1.95, "duration_beats": 0.5, "velocity": 90},    # 0.975s -> should nudge ~+25ms
    ]
    res = align_midi_to_audio(wav, notes, bpm=120.0, max_shift_ms=80.0, strength=1.0)
    assert res["ok"] is True
    assert res["matched_notes"] == 2
    assert abs(res["notes"][0]["start_beats"] - 1.0) < 0.03
    assert abs(res["notes"][1]["start_beats"] - 2.0) < 0.03
    # Duration and velocity preserved
    assert res["notes"][0]["duration_beats"] == 0.5
    assert res["notes"][0]["velocity"] == 100


def test_run_batch_studio_control():
    from hypnomix.app import daw_app_tools as DAT

    seen = []

    class FakeEngine:
        def connected(self):
            return True

        def call(self, method, params, timeout=20.0):
            name = params["name"]
            seen.append((name, params.get("arguments")))
            if name == "boom":
                return {"isError": True, "content": [{"text": "simulated failure"}]}
            return {"structuredContent": {"ran": name}}

    res = DAT.execute("run_batch", {
        "steps": [
            {"tool": "track_set_fader", "arguments": {"id": "1", "db": -2.0}},
            {"tool": "track_set_pan", "arguments": {"id": "1", "position": 0.5}},
        ]
    }, engine=FakeEngine())
    assert res["ok"] is True
    assert res["completed"] == 2
    assert res["failed"] == 0
    assert len(seen) == 2

    # Stop on error by default
    seen.clear()
    res_err = DAT.execute("run_batch", {
        "steps": [
            {"tool": "track_set_fader", "arguments": {"id": "1", "db": -2.0}},
            {"tool": "boom", "arguments": {}},
            {"tool": "track_set_pan", "arguments": {"id": "1", "position": 0.5}},
        ]
    }, engine=FakeEngine())
    assert res_err["ok"] is False
    assert res_err["completed"] == 1
    assert res_err["failed"] == 1
    assert len(seen) == 2
