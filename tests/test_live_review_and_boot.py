"""Tests for live no-restart Review apply/undo, Studio Dark UI, default DAW boot, and EDM demo builder."""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw as DW
from hypnomix.app import daw_demo_edm as EDM
from hypnomix.app import dawreview as DR
from hypnomix.app import server as SV
from hypnomix.app import ui as UI
from hypnomix.project import ardour as AR
from tests import _isolate
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]


def _make_tone_session(root: Path, sr: int = 48000, dur_s: float = 4.0) -> Path:
    sess = root / "LiveTestSong"
    audio = sess / "interchange" / "LiveTestSong" / "audiofiles"
    audio.mkdir(parents=True, exist_ok=True)
    n = int(sr * dur_s)
    t = np.arange(n, dtype=np.float32) / sr
    wav_l = (0.3 * np.sin(2.0 * math.pi * 220.0 * t)).astype(np.float32)
    wav_r = (0.3 * np.sin(2.0 * math.pi * 221.0 * t)).astype(np.float32)
    sf.write(str(audio / "Vocal%L.wav"), wav_l, sr, subtype="PCM_24")
    sf.write(str(audio / "Vocal%R.wav"), wav_r, sr, subtype="PCM_24")
    sc = 282240000
    len_sc = int(round(n * sc / float(sr)))
    ardour_path = sess / "LiveTestSong.ardour"
    ardour_path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<Session version="7004" sample-rate="{sr}" name="LiveTestSong" id-counter="100" '
        'name-counter="1" event-counter="0" vca-counter="1">\n'
        '  <ProgramVersion created-with="hypnomix test" modified-with="hypnomix test"/>\n'
        '  <Config><Option name="use-region-fades" value="1"/></Config>\n'
        '  <Sources>\n'
        '    <Source name="Vocal%L.wav" take-id="" type="audio" flags="" id="10" natural-position="a0" channel="0" origin="" gain="1"/>\n'
        '    <Source name="Vocal%R.wav" take-id="" type="audio" flags="" id="11" natural-position="a0" channel="0" origin="" gain="1"/>\n'
        '  </Sources>\n'
        '  <Regions>\n'
        f'    <Region name="LeadTake" muted="0" opaque="1" whole-file="1" start="a0" length="a{len_sc}@a0" '
        'sync-position="a0" id="12" type="audio" source-0="10" master-source-0="10" source-1="11" master-source-1="11" channels="2"/>\n'
        '  </Regions>\n'
        f'  <Locations><Location id="13" name="session" start="a0" end="a{len_sc}" flags="IsSessionRange" locked="0" timestamp="0" cue="0"/></Locations>\n'
        '  <TempoMap superclocks-per-second="282240000"><Tempos><Tempo npm="120" enpm="120" note-type="4" type="Constant" '
        'locked-to-meter="0" continuing="0" active="1" sclock="0" quarters="0:0" bbt="1|1|0" omega="0"/></Tempos>'
        '<Meters><Meter note-value="4" divisions-per-bar="4" sclock="0" quarters="0:0" bbt="1|1|0"/></Meters></TempoMap>\n'
        '  <Routes>\n'
        '    <Route version="7004" id="20" name="Master" default-type="audio" active="1" strict-io="1" volume-applies-to-output="1">\n'
        '      <PresentationInfo order="0" flags="MasterOut,OrderSet" color="0"/>\n'
        '      <Controllable name="gaincontrol" id="21" flags="GainLike" value="1"/>\n'
        '    </Route>\n'
        '    <Route version="7004" id="30" name="Lead Vocal" default-type="audio" active="1" audio-playlist="40">\n'
        '      <PresentationInfo order="1" flags="AudioTrack,OrderSet" color="255"/>\n'
        '      <Controllable name="gaincontrol" id="31" flags="GainLike" value="1"/>\n'
        '    </Route>\n'
        '  </Routes>\n'
        '  <Playlists>\n'
        '    <Playlist id="40" name="Lead Vocal.1" type="audio" orig-track-id="30">\n'
        f'      <Region name="LeadTake" muted="0" opaque="1" whole-file="0" start="a0" length="a{len_sc}@a0" '
        'sync-position="a0" envelope-active="0" fade-in-active="1" fade-out-active="1" id="41" type="audio" '
        'source-0="10" master-source-0="10" source-1="11" master-source-1="11" channels="2">\n'
        '        <Envelope default="yes"/>\n'
        '        <FadeIn default="yes"/>\n'
        '        <FadeOut default="yes"/>\n'
        '      </Region>\n'
        '    </Playlist>\n'
        '  </Playlists>\n'
        '</Session>\n',
        encoding="utf-8",
    )
    return ardour_path


class _FakeLiveEngine:
    """In-memory mock of hypnomix-engine MCP calls to verify live review apply & undo."""

    _EQ_PARAMS = [
        (0, "Frequency L", 60.0), (1, "Gain L", 0.0),
        (2, "Frequency 1", 120.0), (3, "Gain 1", 0.0), (4, "Bandwidth 1", 1.0),
        (5, "Frequency 2", 1000.0), (6, "Gain 2", 0.0), (7, "Bandwidth 2", 1.0),
        (8, "Frequency 3", 2500.0), (9, "Gain 3", 0.0), (10, "Bandwidth 3", 1.0),
        (11, "Frequency 4", 6000.0), (12, "Gain 4", 0.0), (13, "Bandwidth 4", 1.0),
        (17, "Filter L", 1.0), (18, "Filter 1", 0.0), (19, "Filter 2", 0.0),
        (20, "Filter 3", 0.0), (21, "Filter 4", 0.0), (23, "Enable", 1.0),
    ]

    def __init__(self, session_path: Path, sample_rate: int = 48000):
        self.session_path = str(session_path)
        self.session = Path(session_path)
        self.sr = sample_rate
        self.calls: list[tuple[str, dict]] = []
        self.regions = {
            "41": {
                "regionId": "41",
                "name": "LeadTake",
                "type": "audio",
                "startSample": 0,
                "endSample": 4 * sample_rate,
                "lengthSamples": 4 * sample_rate,
                "fadeInSamples": 64,
                "fadeOutSamples": 64,
                "fadeInActive": True,
                "fadeOutActive": True,
                "envelopeActive": False,
                "envelopePoints": [],
            }
        }
        self.plugins: list[dict] = []
        self.restarts = 0

    def connected(self):
        return True

    def status(self):
        return {
            "state": "running",
            "session": self.session_path,
            "session_file": self.session_path,
            "snapshot": Path(self.session_path).name,
            "dirty": False,
        }

    def open(self, *_a, **_kw):
        self.restarts += 1
        raise AssertionError("live review apply/undo must never reopen or restart the engine")

    def restart(self, *_a, **_kw):
        self.restarts += 1
        raise AssertionError("live review apply/undo must never restart the engine")

    def call(self, method: str, params: dict | None = None, timeout: float = 8.0):
        self.calls.append((method, dict(params or {})))
        if method == "tools/list":
            return {
                "tools": [
                    {"name": n} for n in (
                        "session_get_info", "tracks_list", "track_get_regions", "region_get_info",
                        "region_set_fades", "region_set_envelope", "track_get_info",
                        "plugin_add_by_plugin_id", "plugin_get_description",
                        "plugin_set_parameter_by_index_value", "plugin_set_enabled", "plugin_remove",
                    )
                ]
            }
        if method != "tools/call":
            return {}
        name = (params or {}).get("name")
        args = (params or {}).get("arguments") or {}
        if name == "session_get_info":
            res = {"sessionName": "LiveTestSong", "sampleRate": self.sr, "tempoBpm": 120.0}
        elif name == "session_list_snapshots":
            res = {"snapshots": [{"file": self.session_path, "current": True}], "dirty": False}
        elif name == "tracks_list":
            res = {
                "tracks": [
                    {"id": "20", "name": "Master", "type": "bus"},
                    {"id": "30", "name": "Lead Vocal", "type": "audio_track"},
                ]
            }
        elif name == "track_get_regions":
            tid = str(args.get("trackId") or args.get("track_id") or args.get("id"))
            res = {"regions": list(self.regions.values()) if tid == "30" else []}
        elif name == "region_get_info":
            rid = str(args.get("regionId") or args.get("region_id"))
            res = dict(self.regions[rid])
        elif name == "region_set_fades":
            rid = str(args.get("region_id") or args.get("regionId"))
            rg = self.regions[rid]
            if args.get("fade_in_samples") is not None:
                rg["fadeInSamples"] = int(args["fade_in_samples"])
                rg["fadeInActive"] = rg["fadeInSamples"] > 0
            if args.get("fade_out_samples") is not None:
                rg["fadeOutSamples"] = int(args["fade_out_samples"])
                rg["fadeOutActive"] = rg["fadeOutSamples"] > 0
            res = {"ok": True}
        elif name == "region_set_envelope":
            rid = str(args.get("region_id") or args.get("regionId"))
            rg = self.regions[rid]
            pts = list(args.get("points") or [])
            rg["envelopePoints"] = pts
            rg["envelopeActive"] = bool(pts)
            res = {"ok": True}
        elif name == "track_get_info":
            res = {"id": "30", "name": "Lead Vocal", "plugins": list(self.plugins)}
        elif name == "plugin_add_by_plugin_id":
            idx = len(self.plugins)
            pl = {
                "index": idx,
                "name": "ACE EQ",
                "uniqueId": args.get("pluginId", "urn:ardour:a-eq"),
                "enabled": True,
                "parameters": {idx_p: val for idx_p, _, val in self._EQ_PARAMS},
                "labels": {idx_p: lbl for idx_p, lbl, _ in self._EQ_PARAMS},
            }
            self.plugins.append(pl)
            res = {"index": idx, "ok": True}
        elif name == "plugin_get_description":
            idx = int(args.get("pluginIndex", 0))
            pl = self.plugins[idx]
            res = {
                "index": idx,
                "name": pl["name"],
                "parameters": [
                    {"index": k, "label": pl["labels"][k], "name": pl["labels"][k], "currentValue": v}
                    for k, v in pl["parameters"].items()
                ],
            }
        elif name == "plugin_set_parameter_by_index_value":
            idx = int(args.get("pluginIndex", 0))
            pidx = int(args.get("parameterIndex"))
            val = float(args.get("value"))
            self.plugins[idx]["parameters"][pidx] = val
            res = {"ok": True}
        elif name == "plugin_set_enabled":
            idx = int(args.get("pluginIndex", 0))
            self.plugins[idx]["enabled"] = bool(args.get("enabled"))
            res = {"ok": True}
        elif name == "plugin_remove":
            idx = int(args.get("pluginIndex", 0))
            if 0 <= idx < len(self.plugins):
                self.plugins.pop(idx)
            res = {"ok": True}
        else:
            res = {"ok": True}
        return {"structuredContent": res}


class TestLiveReviewApplyUndo(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.sess = _make_tone_session(self.root)
        self.work = self.sess.parent / "scan-work"
        self.work.mkdir(parents=True, exist_ok=True)
        self.eng = _FakeLiveEngine(self.sess)

        findings = [
            {
                "id": "f-fade",
                "tool": "clicks",
                "kind": "fade",
                "track": "Lead Vocal",
                "engine_track": "Lead Vocal",
                "severity": "high",
                "at_s": 0.0,
                "problem": "Sharp start click",
                "fix": {"action": "fade", "t0": 0.0, "t1": 0.02, "which": "in", "fade_ms": 20.0, "label": "Add 20 ms fade-in"},
                "edit": {"op": "fade", "t0": 0.0, "t1": 0.02, "fade_ms": 20.0},
                "handling": "written",
            },
            {
                "id": "f-dip",
                "tool": "level",
                "kind": "dip",
                "track": "Lead Vocal",
                "engine_track": "Lead Vocal",
                "severity": "medium",
                "at_s": 1.0,
                "problem": "Phrase jumps +3 dB",
                "fix": {"action": "dip", "t0": 1.0, "t1": 1.8, "db": -3.0, "label": "Dip 3.0 dB at 1.0–1.8s"},
                "handling": "written",
            },
            {
                "id": "f-cut",
                "tool": "eq",
                "kind": "mask",
                "track": "Lead Vocal",
                "engine_track": "Lead Vocal",
                "severity": "medium",
                "at_s": 2.0,
                "problem": "Mud build-up around 280 Hz",
                "fix": {"action": "cut", "hz": 280.0, "db": -4.0, "q": 1.5, "label": "Cut 280 Hz by -4.0 dB"},
                "handling": "written",
            },
            {
                "id": "f-info",
                "tool": "stereo",
                "kind": "image",
                "track": "Lead Vocal",
                "engine_track": "Lead Vocal",
                "severity": "low",
                "at_s": 0.5,
                "problem": "Advice only",
                "fix": "Consider panning slightly",
                "handling": "note",
            },
        ]
        (self.work / "findings.json").write_text(json.dumps({"findings": findings}), encoding="utf-8")

    def tearDown(self):
        self.td.cleanup()

    def test_apply_live_reapply_and_undo_fade_dip_cut(self):
        with mock.patch.object(DR, "scan_folder", return_value=self.work), \
                mock.patch.object(DR, "ab_original", return_value=None), \
                mock.patch.object(DW, "ENGINE", self.eng):
            # 1. Apply fade, dip, cut, plus unsupported info finding
            res = DR.apply_live(SV, {"ids": ["f-fade", "f-dip", "f-cut", "f-info"], "strength": 100})
            self.assertTrue(res["ok"])
            self.assertEqual(self.eng.restarts, 0)
            self.assertEqual({x["id"] for x in res["applied"]}, {"f-fade", "f-dip", "f-cut"})
            self.assertEqual([x["id"] for x in res["skipped"]], ["f-info"])

            # Verify fade applied (~20 ms = 960 samples)
            self.assertEqual(self.eng.regions["41"]["fadeInSamples"], 960)
            # Verify dip envelope applied with < 1.0 gain inside 1.0..1.8s (capped at VOCAL_SPIKE_MAX_DIP = 2.5 dB)
            env_pts = self.eng.regions["41"]["envelopePoints"]
            self.assertGreaterEqual(len(env_pts), 4)
            min_gain = min(g for _, g in env_pts)
            self.assertAlmostEqual(min_gain, 10.0 ** (-2.5 / 20.0), places=3)
            # Verify ACE EQ added & band 1 gain set to -4.0 dB
            self.assertEqual(len(self.eng.plugins), 1)
            self.assertAlmostEqual(self.eng.plugins[0]["parameters"][3], -4.0, places=2)
            self.assertAlmostEqual(self.eng.plugins[0]["parameters"][2], 280.0, places=1)

            # 2. Live-applied state persisted & exposed via findings()
            st = DR.findings(SV, self.work)
            self.assertEqual(set(st["live_applied"].keys()), {"f-fade", "f-dip", "f-cut"})

            # 3. Re-apply f-cut at 50% strength (-2.0 dB) without duplicating plugin
            res2 = DR.apply_live(SV, {"ids": ["f-cut"], "strength": 50})
            self.assertEqual([x["id"] for x in res2["applied"]], ["f-cut"])
            self.assertEqual(len(self.eng.plugins), 1)
            self.assertAlmostEqual(self.eng.plugins[0]["parameters"][3], -2.0, places=2)
            st2 = DR.findings(SV, self.work)
            self.assertEqual(st2["live_applied"]["f-cut"]["strength"], 50.0)

            # 4. Individual undo of f-fade restores fadeInSamples=64 while leaving f-dip & f-cut applied
            u1 = DR.undo_live(SV, {"ids": ["f-fade"]})
            self.assertEqual(u1["undone"], ["f-fade"])
            self.assertEqual(self.eng.regions["41"]["fadeInSamples"], 64)
            self.assertEqual(set(DR.load_live_applied(self.work).keys()), {"f-dip", "f-cut"})

            # 5. Undo all remaining live fixes restores flat unity envelope & removes newly added EQ
            u2 = DR.undo_live(SV, {"all": True})
            self.assertEqual(set(u2["undone"]), {"f-dip", "f-cut"})
            env_after = self.eng.regions["41"]["envelopePoints"]
            self.assertTrue(len(env_after) == 0 or all(abs(g - 1.0) < 1e-6 for _, g in env_after))
            self.assertEqual(len(self.eng.plugins), 0)
            self.assertEqual(DR.load_live_applied(self.work), {})
            self.assertEqual(self.eng.restarts, 0)

    def test_server_routes_apply_live_and_undo_live(self):
        with mock.patch.object(DR, "scan_folder", return_value=self.work), \
                mock.patch.object(DR, "ab_original", return_value=None), \
                mock.patch.object(DW, "ENGINE", self.eng):
            code, body = DR.handle_post(SV, "/api/dawreview/apply_live", {"ids": ["f-fade"], "strength": 50})
            self.assertEqual(code, 200)
            self.assertEqual([x["id"] for x in body["applied"]], ["f-fade"])
            self.assertEqual(self.eng.regions["41"]["fadeInSamples"], 480)
            st_code, st_body = DR.handle_get(SV, "/api/dawreview/state", {})
            self.assertEqual(st_code, 200)
            self.assertIn("f-fade", st_body["live_applied"])
            u_code, u_body = DR.handle_post(SV, "/api/dawreview/undo_live", {"ids": ["f-fade"]})
            self.assertEqual(u_code, 200)
            self.assertEqual(u_body["undone"], ["f-fade"])
            self.assertEqual(self.eng.regions["41"]["fadeInSamples"], 64)


class TestDefaultBootAndUI(unittest.TestCase):
    def test_server_main_auto_enables_daw_when_engine_present(self):
        captured = {}

        class FakeSrv:
            def __init__(self, *a, **k): pass
            def serve_forever(self): raise KeyboardInterrupt

        from hypnomix.app import diskcare as DC, reporting as RP, update as UP

        def run_with(argv, env_extra, fake_engine):
            with mock.patch.dict(os.environ, env_extra, clear=False), \
                    mock.patch.object(SV, "LocalServer", FakeSrv), \
                    mock.patch.object(SV, "start_probe_hub"), \
                    mock.patch.object(SV, "warm_help_cache"), \
                    mock.patch.object(UP, "check_in_background"), \
                    mock.patch.object(DC, "start_in_background"), \
                    mock.patch.object(RP, "install_hooks"), \
                    mock.patch.object(DW, "find_engine", return_value=fake_engine), \
                    mock.patch.object(DW, "start_for_app", side_effect=lambda s=None: captured.setdefault("started", []).append(s)), \
                    mock.patch.object(sys, "argv", ["hypnomix-app"] + argv), \
                    mock.patch("builtins.print"):
                SV.main()

        saved_env = os.environ.get("HYPNOMIX_DAW")
        try:
            os.environ.pop("HYPNOMIX_DAW", None)
            captured.clear()
            run_with(["--no-open", "--port", "8971"], {}, Path("/tmp/fake-engine"))
            self.assertEqual(captured.get("started"), [None], "should auto-boot DAW when engine exists")

            captured.clear()
            run_with(["--no-open", "--port", "8972"], {"HYPNOMIX_DAW": "0"}, Path("/tmp/fake-engine"))
            self.assertNotIn("started", captured, "HYPNOMIX_DAW=0 must override auto-DAW")

            captured.clear()
            run_with(["--no-open", "--no-daw", "--port", "8973"], {}, Path("/tmp/fake-engine"))
            self.assertNotIn("started", captured, "--no-daw must disable auto-DAW")
        finally:
            if saved_env is None:
                os.environ.pop("HYPNOMIX_DAW", None)
            else:
                os.environ["HYPNOMIX_DAW"] = saved_env

    def test_windows_launcher_auto_daw(self):
        import importlib.machinery
        import importlib.util
        launcher_path = str(ROOT / "packaging" / "windows" / "launcher.pyw")
        loader = importlib.machinery.SourceFileLoader("win_launcher", launcher_path)
        spec = importlib.util.spec_from_loader("win_launcher", loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        opened = []
        with mock.patch.object(mod, "_engine_installed", return_value=True), \
                mock.patch.object(mod, "up", return_value=True), \
                mock.patch.object(mod, "open_app_window", side_effect=opened.append):
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("HYPNOMIX_DAW", None)
                mod.start(show=True)
            with mock.patch.dict(os.environ, {"HYPNOMIX_DAW": "0"}):
                mod.start(show=True)
        self.assertEqual(opened, ["http://127.0.0.1:8791/daw/", "http://127.0.0.1:8791/"])

    def test_swift_daw_mode_picker_and_drop_compile(self):
        swift_path = ROOT / "macapp" / "Hypnomix.swift"
        txt = swift_path.read_text(encoding="utf-8")
        for needle in (
            'HYPNOMIX_DAW',
            'var startURL: URL',
            'DropWebView: WKWebView',
            '"hxPickPath"',
            'openNativePicker',
            'HX._onNativePickResult',
            'HX.onNativeFileDrop',
            'treatsFilePackagesAsDirectories = false',
        ):
            self.assertIn(needle, txt)
        if sys.platform == "darwin" and shutil.which("swiftc"):
            res = subprocess.run(
                ["swiftc", "-typecheck", str(swift_path)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)

    def test_ui_studio_dark_tokens_and_sync(self):
        page = UI.PAGE
        for tok in ("--bg:#0f1217", "--bg1:#161a22", "--bg2:#1d222c", "--bg3:#242b38",
                    "--ink:#f2f5fa", "--ink2:#d2dae6", "--mute:#9ca7b8", "--acc:#f5a623",
                    "--ok:#60a5fa", "hx.theme", "hx_theme", "hx.uiZoom"):
            self.assertIn(tok, page)

    def test_review_js_live_controls_and_syntax(self):
        rev_js = ROOT / "hypnomix" / "app" / "daw" / "js" / "review.js"
        txt = rev_js.read_text(encoding="utf-8")
        for needle in ("/api/dawreview/apply_live", "/api/dawreview/undo_live",
                       "Apply Approved Live (", "Undo All Live", "Save Snapshot…",
                       "Apply Live", "Update Live", "Undo Group ("):
            self.assertIn(needle, txt)
        if shutil.which("node"):
            r = subprocess.run(
                ["node", "--check", str(rev_js)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_timeouts.scaled(120),
            )
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)


class TestEdmDemoBuilder(unittest.TestCase):
    def test_builds_caches_and_loads_valid_edm_session(self):
        with tempfile.TemporaryDirectory() as td:
            out_root = Path(td)
            ard_path = EDM.ensure_edm_demo_session(out_root)
            self.assertTrue(ard_path.is_file())
            self.assertEqual(ard_path.name, "Midnight_Pulse_EDM.ardour")
            self.assertEqual((ard_path.parent / ".edm-demo-version").read_text(encoding="utf-8").strip(), EDM.DEMO_VERSION)
            wavs = list((ard_path.parent / "interchange" / "Midnight_Pulse_EDM" / "audiofiles").glob("*.wav"))
            self.assertEqual(len(wavs), 14)

            # Cached return is instant and preserves mtime
            mtime_before = ard_path.stat().st_mtime
            ard_path2 = EDM.ensure_edm_demo_session(out_root)
            self.assertEqual(ard_path2, ard_path)
            self.assertEqual(ard_path.stat().st_mtime, mtime_before)

            sess = AR.read(ard_path)
            self.assertAlmostEqual(sess.tempo, 128.0, places=1)
            self.assertEqual(len(sess.tracks), 8)  # Master + 7 stems

            # If real hypnomix-engine binary is present on this machine, load and export audio
            eng = _isolate.real_engine_binary()          # only when HYPNOMIX_TEST_ENGINE names one (tests/_isolate.py)
            if eng is not None:
                import urllib.request
                with socket.socket() as s:
                    s.bind(("127.0.0.1", 0))
                    port = s.getsockname()[1]
                proc = subprocess.Popen(
                    [str(eng), "--port", str(port), "-b", "None (Dummy)", "--", str(ard_path.parent), "Midnight_Pulse_EDM"],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                )
                try:
                    while True:
                        ln = proc.stdout.readline()
                        if not ln or "HYPNOMIX-ENGINE READY" in ln:
                            break
                    out_wav = Path(td) / "drop_mix.wav"
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/mcp",
                        data=json.dumps({
                            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                            "params": {
                                "name": "session_export_mix",
                                "arguments": {"path": str(out_wav), "start_samples": 48000 * 15, "end_samples": 48000 * 24, "wait_ms": 20000},
                            },
                        }).encode(),
                        headers={"Content-Type": "application/json"},
                    )
                    with urllib.request.urlopen(req, timeout=30) as uresp:
                        resp = json.loads(uresp.read())
                    payload = json.loads(resp["result"]["content"][0]["text"])
                    self.assertEqual(payload.get("state"), "done")
                    data, sr = sf.read(str(out_wav), always_2d=True)
                    self.assertEqual(sr, 48000)
                    peak_db = 20.0 * math.log10(max(1e-9, float(np.max(np.abs(data)))))
                    rms_db = 20.0 * math.log10(max(1e-9, float(np.sqrt(np.mean(data ** 2)))))
                    self.assertGreater(peak_db, -3.0)
                    self.assertGreater(rms_db, -14.0)
                    self.assertGreater(float(np.max(np.abs(data[:, 0] - data[:, 1]))), 0.05)
                finally:
                    proc.terminate()
                    proc.wait(timeout=10)
                    if proc.stdout:
                        proc.stdout.close()


if __name__ == "__main__":
    unittest.main()
