"""Tests for multi-round listening-agent Review (dawreview_rounds) and full-control AI Agent (daw_app_tools)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hypnomix.app import daw_app_tools as DAT
from hypnomix.app import dawreview_rounds as DRR


def _spec(low=-16.0, low_mid=-14.0, mid=-14.0, presence=-17.0, air=-22.0):
    return [
        {"center_hz": 40.0, "db": low - 2.0},
        {"center_hz": 100.0, "db": low},
        {"center_hz": 300.0, "db": low_mid},
        {"center_hz": 1000.0, "db": mid},
        {"center_hz": 3500.0, "db": presence},
        {"center_hz": 10000.0, "db": air},
    ]


def test_evaluate_round_metrics_release_ready():
    before = {
        "integrated_lufs": -14.2, "true_peak_dbtp": -0.4, "crest_factor_db": 10.2,
        "stereo_correlation": 0.72, "spectrum": _spec(),
    }
    after = {
        "integrated_lufs": -13.8, "true_peak_dbtp": -1.2, "crest_factor_db": 9.4,
        "stereo_correlation": 0.74, "spectrum": _spec(low=-15.8, low_mid=-14.3, mid=-14.0),
    }
    ev = DRR.evaluate_round_metrics(before, after, genre="indie")
    assert ev["release_ready"] is True
    assert ev["verdict"] == "release_ready"
    assert ev["dial_back_categories"] == []
    assert ev["score"] >= 85.0


def test_evaluate_round_metrics_flags_overcompression_and_thinning():
    before = {
        "integrated_lufs": -14.0, "true_peak_dbtp": -1.2, "crest_factor_db": 11.0,
        "stereo_correlation": 0.75, "spectrum": _spec(low=-14.0, low_mid=-13.0, mid=-14.0),
    }
    after = {
        "integrated_lufs": -11.5, "true_peak_dbtp": -0.3, "crest_factor_db": 6.2,
        "stereo_correlation": 0.72, "spectrum": _spec(low=-18.5, low_mid=-17.5, mid=-14.0),
    }
    ev = DRR.evaluate_round_metrics(
        before, after, genre="folk",
        listener_notes="Sounds too thin and squashed — lost the artist's warm vibe.",
    )
    assert ev["release_ready"] is False
    assert ev["verdict"] == "regression"
    assert "eq" in ev["dial_back_categories"]
    assert "dynamics" in ev["dial_back_categories"]
    codes = {r["code"] for r in ev["regressions"]}
    assert {"true_peak_hot", "over_compressed", "over_thinned"} <= codes


def test_apply_all_iterative_dials_back_regression_and_converges(tmp_path):
    scan_dir = tmp_path / "scan"
    scan_dir.mkdir()
    findings = [
        {"id": "eq-1", "track": "Guitar", "fix": {"action": "cut", "hz": 280, "db": -4.0}, "handling": "written"},
        {"id": "vox-1", "track": "Lead Vox", "fix": {"action": "vocallevel", "db": 1.2}, "handling": "written"},
        {"id": "tune-1", "track": "Lead Vox", "tool": "tune", "fix": {"action": "tune"}, "handling": "file"},
    ]
    before_m = {
        "integrated_lufs": -14.0, "true_peak_dbtp": -1.2, "crest_factor_db": 10.0,
        "stereo_correlation": 0.75, "spectrum": _spec(low=-14.0, low_mid=-13.0, mid=-14.0),
    }
    # Call 1 = before, Call 2 = after R1 (over-thinned!), Call 3 = after R2 (warmth restored), Call 4 = R3 gate
    meas_seq = [
        before_m,
        {**before_m, "spectrum": _spec(low=-18.0, low_mid=-17.5, mid=-14.0)},
        {**before_m, "true_peak_dbtp": -1.1, "spectrum": _spec(low=-14.4, low_mid=-13.5, mid=-14.0)},
        {**before_m, "true_peak_dbtp": -1.1, "spectrum": _spec(low=-14.4, low_mid=-13.5, mid=-14.0)},
    ]
    call_idx = {"i": 0}

    def fake_measure(_eng, _s, _e):
        m = meas_seq[min(call_idx["i"], len(meas_seq) - 1)]
        call_idx["i"] += 1
        return m

    applied_calls = []

    def fake_apply_live(_srv, body):
        applied_calls.append(dict(body))
        return {
            "ok": True,
            "applied": [{"id": fid, "strength": body.get("strength", 80), "track": "Guitar"} for fid in body.get("ids", [])],
            "skipped": [], "errors": [],
        }

    fake_engine = mock.MagicMock()
    fake_engine.connected.return_value = True

    with (
        mock.patch("hypnomix.app.dawreview._resolve_scan_dir", return_value=scan_dir),
        mock.patch("hypnomix.app.dawreview._engine", return_value=fake_engine),
        mock.patch("hypnomix.app.dawreview._tool", return_value={}),
        mock.patch("hypnomix.app.dawreview.load_live_applied", return_value={}),
        mock.patch("hypnomix.app.dawreview.live_applied_summary", return_value={}),
        mock.patch("hypnomix.app.dawreview.apply_live", side_effect=fake_apply_live),
        mock.patch("hypnomix.app.dawreview.undo_live", return_value={"ok": True}),
        mock.patch("hypnomix.workflow.review.load", return_value=({"findings": findings}, {}, None)),
    ):
        res = DRR.apply_all_iterative(None, {"dir": str(scan_dir), "max_rounds": 3}, measure_fn=fake_measure)

    assert res["ok"] is True
    assert res["release_ready"] is True
    assert "eq-1" in res["dialed_back_ids"]  # R1 over-thinning triggered automatic 50% dial-back
    assert "tune-1" not in res["applied_ids"]  # tuning never batch-applied
    assert len(res["rounds"]) == 3
    # Verify eq-1 was re-applied at reduced strength (40%)
    eq_strengths = [c["strength"] for c in applied_calls if "eq-1" in c.get("ids", [])]
    assert eq_strengths == [80, 40]


class _FakeEngine:
    def __init__(self):
        self.calls = []

    def connected(self):
        return True

    def tools(self):
        return [
            {"name": "track_set_fader_db", "description": "Set track fader"},
            {"name": "meters_stream_info", "description": "Internal meter token"},
        ]

    def call(self, _method, params, timeout=20.0):
        name = params["name"]
        args = params.get("arguments") or {}
        self.calls.append((name, args))
        if name == "audio_get_device":
            return {"structuredContent": {
                "outputDevice": "MacBook Pro Speakers", "sampleRate": 48000,
                "sessionSampleRate": 48000, "bufferSize": 128, "canChangeBufferSizeLive": True,
            }}
        if name == "audio_set_device":
            return {"structuredContent": {"ok": True, **args}}
        if name == "tracks_list":
            return {"structuredContent": {"tracks": [
                {"id": "1", "name": "Master", "type": "bus"},
                {"id": "2", "name": "Kick Drum", "type": "audio_track"},
                {"id": "3", "name": "Snare Top", "type": "audio_track"},
                {"id": "4", "name": "Lead Vocal", "type": "audio_track"},
            ]}}
        if name == "plugin_list":
            return {"structuredContent": {"plugins": [
                {"name": "HypnoChannel", "uniqueId": "urn:hypnomix:channel", "type": "LV2"},
                {"name": "HypnoMaster", "uniqueId": "urn:hypnomix:master", "type": "LV2"},
            ]}}
        if name == "plugin_add":
            return {"structuredContent": {"ok": True, "pluginIndex": 0}}
        if name == "plugin_load_preset":
            return {"structuredContent": {"ok": True}}
        if name == "session_undo":
            return {"structuredContent": {"ok": True}}
        return {"structuredContent": {"ok": True, "echo": name, "args": args}}


def test_studio_control_full_agent_actions():
    eng = _FakeEngine()

    # 1. list_actions
    la = DAT.execute("list_actions", {}, engine=eng)
    assert la["ok"] is True
    assert "review_apply_iterative" in la["mutating"]
    assert "plugin_add_hypno_chain" in la["mutating"]

    # 2. audio_auto_optimize (mixing mode raises buffer from 128 -> 1024/2048 live)
    opt = DAT.execute("audio_auto_optimize", {"mode": "mixing"}, engine=eng)
    assert opt["ok"] is True
    assert opt["applied_live"] is True
    assert any(n == "audio_set_device" and a.get("bufferSize", 0) >= 512 for n, a in eng.calls)

    # 3. plugin_add_hypno_chain on role='drums' -> only Kick & Snare (not Vocal or Master)
    add_res = DAT.execute(
        "plugin_add_hypno_chain",
        {"plugin": "HypnoChannel", "target": "drums", "preset": "Punchy Drums"},
        engine=eng,
    )
    assert add_res["ok"] is True
    added_names = [x["track_name"] for x in add_res["added"]]
    assert added_names == ["Kick Drum", "Snare Top"]

    # 4. engine_list_all_tools filters internal NEVER_OFFERED tools
    et = DAT.execute("engine_list_all_tools", {}, engine=eng)
    names = [t["name"] for t in et["tools"]]
    assert "track_set_fader_db" in names
    assert "meters_stream_info" not in names

    # 5. engine_call_tool blocks NEVER_OFFERED and allows normal tools
    with pytest.raises(ValueError):
        DAT.execute("engine_call_tool", {"tool": "meters_stream_info"}, engine=eng)
    ok_call = DAT.execute("engine_call_tool", {"tool": "track_set_fader_db", "arguments": {"id": "4", "db": -1.5}}, engine=eng)
    assert ok_call["ok"] is True
    assert ok_call["tool"] == "track_set_fader_db"


def test_auto_genre_detection_and_smart_excerpt():
    # Acoustic/folk detection via track names + open crest
    g_folk, reason_folk = DRR.detect_genre_from_metrics(
        {"crest_factor_db": 10.5, "spectrum": _spec(low=-17.0, mid=-14.0)},
        track_names=["Lead Vocal", "Acoustic Guitar", "Violin 1", "Felt Piano"],
    )
    assert g_folk == "folk"
    assert "acoustic" in reason_folk or "chamber" in reason_folk

    # Hip-hop detection via sub energy + 808 track
    g_hh, _ = DRR.detect_genre_from_metrics(
        {"crest_factor_db": 7.5, "spectrum": [
            {"center_hz": 40.0, "db": -13.0},
            {"center_hz": 1000.0, "db": -15.0},
        ]},
        track_names=["808 Sub", "Trap HiHat", "Vocal"],
    )
    assert g_hh == "hiphop"

    # Smart excerpt picks offset playhead (e.g., Take Me Back at Bar 1113 -> ~3867s)
    with mock.patch("hypnomix.app.dawreview._tool", return_value={
        "sampleRate": 48000,
        "transport": {"sample": 48000 * 3868},
    }):
        s0, s1 = DRR.pick_smart_excerpt_window(mock.MagicMock(), default_len=15.0)
    assert s0 == 3868.0
    assert s1 == 3883.0


def test_dawintake_critic_rounds_validation():
    from hypnomix.app import dawintake as DI
    assert DI.DEFAULTS["critic_rounds"] == 3
    assert "critic_rounds" in DI.REMEMBERED
    assert DI.clean({"critic_rounds": 4})["critic_rounds"] == 4
    assert DI.clean({"critic_rounds": 1})["critic_rounds"] == 1
    with pytest.raises(ValueError):
        DI.clean({"critic_rounds": 0})
    with pytest.raises(ValueError):
        DI.clean({"critic_rounds": 5})

