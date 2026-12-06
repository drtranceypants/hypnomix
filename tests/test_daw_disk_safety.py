"""Regression tests for read-only session folders, ENOSPC atomicity, Windows paths, proxy timeouts, and Arranger speed."""
import errno
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw as DW
from hypnomix.app import daw_groove_drummer as DGD
from hypnomix.app import daw_scenes as DS
from hypnomix.project import collect_all as CA
from hypnomix.session import songparts as SP


XML_SESSION = '<?xml version="1.0" encoding="UTF-8"?>\n<Session version="7003" name="Song" sample-rate="44100">%s</Session>\n'
SCPS = 282240000


def _sc(sec: float) -> str:
    return f"a{int(round(sec * SCPS))}"


def _write_minimal_session(session_dir: Path, name: str = "Song", ext: str = ".ardour", *, wav_name: str | None = None) -> Path:
    session_dir.mkdir(parents=True, exist_ok=True)
    if wav_name:
        audio_dir = session_dir / "interchange" / name / "audiofiles"
        audio_dir.mkdir(parents=True, exist_ok=True)
        sr = 44100
        t = np.arange(sr * 16, dtype=np.float64) / sr
        tone = (0.3 * np.sin(2.0 * np.pi * 220.0 * t)).astype(np.float32)
        sf.write(str(audio_dir / wav_name), np.stack([tone, tone], axis=1), sr, subtype="PCM_24")
        xml = (
            f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<Session version="7003" name="{name}" sample-rate="{sr}">\n'
            f'  <TempoMap superclocks-per-second="{SCPS}">\n'
            f'    <Tempos><Tempo sclock="0" quarters="0:0" npm="120" enpm="120" note-type="4" type="Constant"/></Tempos>\n'
            f'    <Meters><Meter sclock="0" quarters="0:0" bbt="1|1|0" divisions-per-bar="4" note-value="4"/></Meters>\n'
            f'  </TempoMap>\n'
            f'  <Sources><Source name="{wav_name}" type="audio" id="s1" channel="0"/></Sources>\n'
            f'  <Routes><Route id="101" name="Synth" default-type="audio" active="1" audio-playlist="pl_101">'
            f'<PresentationInfo order="0" flags="AudioTrack" color="0"/></Route></Routes>\n'
            f'  <Playlists><Playlist id="pl_101" name="Synth" type="audio" orig-track-id="101">'
            f'<Region id="rg_1" name="Take 1" type="audio" start="{_sc(0.0)}" length="{_sc(16.0)}@{_sc(0.0)}" '
            f'muted="0" opaque="1" layering-index="0" scale-amplitude="1" fade-in-active="0" fade-out-active="0" '
            f'source-0="s1" master-source-0="s1"/></Playlist></Playlists>\n'
            f'</Session>\n'
        )
    else:
        xml = XML_SESSION % "<Sources/>"
    snap = session_dir / f"{name}{ext}"
    snap.write_text(xml, encoding="utf-8")
    return snap


def _can_test_chmod_ro() -> bool:
    return os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() != 0


class ReadOnlyFolderTests(unittest.TestCase):
    """DD-04..DD-08: read-only folders and ENOSPC return clean HTTP 403/507 or fallback cleanly (never 500)."""

    def test_dd04_export_prepare_detects_readonly_and_enospc(self):
        with tempfile.TemporaryDirectory() as td:
            ro_dir = Path(td) / "ReadOnlyExports"
            ro_dir.mkdir()
            if _can_test_chmod_ro():
                os.chmod(ro_dir, 0o555)
                try:
                    code, res = DW.handle_post("/api/daw/export-prepare", {"folder": str(ro_dir), "name": "Mix", "format": "wav"})
                finally:
                    os.chmod(ro_dir, 0o755)
                self.assertEqual(code, 403)
                self.assertFalse(res.get("ok"))
                self.assertIn("read-only", res["error"].lower())

            # Cross-platform deterministic checks for EROFS / PermissionError / ENOSPC
            with mock.patch.object(DW, "_probe_dir_writable", side_effect=PermissionError(errno.EACCES, "Permission denied")):
                code_p, res_p = DW.export_prepare_handle({"folder": str(ro_dir), "name": "Mix", "format": "wav"})
            self.assertEqual(code_p, 403)
            self.assertFalse(res_p["ok"])

            with mock.patch.object(DW, "_probe_dir_writable", side_effect=OSError(errno.EROFS, "Read-only file system")):
                code_r, res_r = DW.export_prepare_handle({"folder": str(ro_dir), "name": "Mix", "format": "wav"})
            self.assertEqual(code_r, 403)
            self.assertFalse(res_r["ok"])

            with mock.patch.object(DW, "_probe_dir_writable", side_effect=OSError(errno.ENOSPC, "No space left on device")):
                code_s, res_s = DW.export_prepare_handle({"folder": str(ro_dir), "name": "Mix", "format": "flac", "mode": "all"})
            self.assertEqual(code_s, 507)
            self.assertFalse(res_s["ok"])
            self.assertIn("no free space", res_s["error"].lower())

            # Writable folder succeeds and cleans up its write probe
            ok_dir = Path(td) / "WritableExports"
            code_ok, res_ok = DW.export_prepare_handle({"folder": str(ok_dir), "name": "Mix", "format": "wav"})
            self.assertEqual(code_ok, 200)
            self.assertTrue(res_ok["ok"])
            self.assertEqual(list(ok_dir.iterdir()), [])

    def test_dd05_autosave_handle_readonly_tick_recover_discard(self):
        with tempfile.TemporaryDirectory() as td:
            sdir = Path(td) / "Song"
            main = _write_minimal_session(sdir, "Song")
            auto = sdir / "Song.autosave.ardour"
            auto.write_text(XML_SESSION % "<edits/>", encoding="utf-8")

            fake_eng = mock.MagicMock()
            fake_eng.session = str(main)
            fake_eng.mode = "engine"
            fake_eng.url.return_value = "http://127.0.0.1:9/mcp"
            fake_eng.connected.return_value = True
            fake_eng.unsaved.return_value = True
            fake_eng._autosave_probe = None
            fake_eng._autosave_live = False
            fake_eng._last_autosave_at = 0.0
            fake_eng._pending_loaded = False
            fake_eng._pending_expected = False
            fake_eng._recovery_notice = ""
            fake_eng._recovery_session = None

            with mock.patch.object(DW, "ENGINE", fake_eng):
                # Tick on read-only folder reports reason="read_only" and does not poison _autosave_probe
                with mock.patch.object(DW, "_probe_dir_writable", side_effect=OSError(errno.EROFS, "Read-only file system")):
                    code_t, res_t = DW.autosave_handle({"action": "tick", "session": str(main)})
                self.assertEqual(code_t, 200)
                self.assertFalse(res_t["saved"])
                self.assertEqual(res_t["reason"], "read_only")
                self.assertIsNone(fake_eng._autosave_probe)

                # Recover / discard under PermissionError return 403 plain error (never 500)
                with mock.patch.object(DW.shutil, "copy2", side_effect=PermissionError(errno.EACCES, "Permission denied")):
                    code_rec, res_rec = DW.autosave_handle({"action": "recover", "session": str(main)})
                self.assertEqual(code_rec, 403)
                self.assertIn("read-only", res_rec["error"].lower())

                with mock.patch.object(Path, "unlink", side_effect=PermissionError(errno.EACCES, "Permission denied")):
                    code_dis, res_dis = DW.autosave_handle({"action": "discard", "session": str(main)})
                self.assertEqual(code_dis, 403)
                self.assertIn("read-only", res_dis["error"].lower())

                if _can_test_chmod_ro():
                    os.chmod(sdir, 0o555)
                    try:
                        c1, r1 = DW.autosave_handle({"action": "tick", "session": str(main)})
                        c2, r2 = DW.autosave_handle({"action": "recover", "session": str(main)})
                        c3, r3 = DW.autosave_handle({"action": "discard", "session": str(main)})
                    finally:
                        os.chmod(sdir, 0o755)
                    self.assertEqual((c1, r1["reason"]), (200, "read_only"))
                    self.assertEqual(c2, 403)
                    self.assertEqual(c3, 403)

    def test_dd06_collect_all_maps_save_errors_and_disk_errors(self):
        with tempfile.TemporaryDirectory() as td:
            sdir = Path(td) / "Sess"
            snap = _write_minimal_session(sdir, "Sess")

            fake_eng = mock.MagicMock()
            fake_eng.session = str(snap)
            fake_eng.new = None
            fake_eng.connected.return_value = True
            fake_eng.unsaved.return_value = True

            with mock.patch.object(DW, "ENGINE", fake_eng):
                fake_eng.save.side_effect = RuntimeError("save refused by engine")
                code_dirty, res_dirty = DW.handle_post("/api/daw/collect-all", {"session": str(snap)})
                self.assertEqual(code_dirty, 409)
                self.assertFalse(res_dirty.get("ok"))

                fake_eng.save.side_effect = PermissionError(errno.EACCES, "Permission denied")
                code_perm, res_perm = DW.handle_post("/api/daw/collect-all", {"session": str(snap)})
                self.assertEqual(code_perm, 403)

                fake_eng.save.side_effect = RuntimeError("No space left on device")
                code_spc, res_spc = DW.handle_post("/api/daw/collect-all", {"session": str(snap)})
                self.assertEqual(code_spc, 507)

            with mock.patch.object(CA, "collect_all_and_save", side_effect=OSError(errno.EROFS, "Read-only file system")):
                code_ro, res_ro = DW.handle_post("/api/daw/collect-all", {"session": str(snap), "save": False})
            self.assertEqual(code_ro, 403)
            self.assertFalse(res_ro["ok"])

            with mock.patch.object(CA, "collect_all_and_save", side_effect=OSError(errno.ENOSPC, "No space left on device")):
                code_full, res_full = DW.handle_post("/api/daw/collect-all", {"session": str(snap), "save": False})
            self.assertEqual(code_full, 507)
            self.assertFalse(res_full["ok"])

    def test_dd07_auto_scenes_slice_maps_permission_and_enospc(self):
        with tempfile.TemporaryDirectory() as td:
            sdir = Path(td) / "SceneSess"
            snap = _write_minimal_session(sdir, "SceneSess")

            with mock.patch.object(DS, "slice_session_scenes", side_effect=PermissionError(errno.EACCES, "Permission denied")):
                code_p, res_p = DW.handle_post("/api/daw/auto-scenes-slice", {"session": str(snap)})
            self.assertEqual(code_p, 403)
            self.assertFalse(res_p["ok"])

            with mock.patch.object(DS, "slice_session_scenes", side_effect=OSError(errno.ENOSPC, "No space left on device")):
                code_s, res_s = DW.handle_post("/api/daw/auto-scenes-slice", {"session": str(snap)})
            self.assertEqual(code_s, 507)
            self.assertFalse(res_s["ok"])

            if _can_test_chmod_ro():
                auto_d = sdir / "auto_scenes"
                auto_d.mkdir()
                os.chmod(auto_d, 0o555)
                try:
                    code_ro, res_ro = DW.handle_post(
                        "/api/daw/auto-scenes-slice",
                        {"session": str(snap), "scenes": [{"name": "Verse 1", "start": 0.0, "end": 16.0, "bars": 4}]},
                    )
                finally:
                    os.chmod(auto_d, 0o755)
                self.assertEqual(code_ro, 403)
                self.assertFalse(res_ro["ok"])

    def test_dd08_arranger_scans_readonly_session_via_cache_root_fallback(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(Path(td) / "hm")}):
            sdir = Path(td) / "ReadOnlyArranger"
            snap = _write_minimal_session(sdir, "ReadOnlyArranger", wav_name="synth.wav")

            def run_check():
                with mock.patch.object(DW.ENGINE, "session", str(snap)), \
                        mock.patch.object(DW.ENGINE, "new", None), \
                        mock.patch.object(DW.ENGINE, "dirty", False), \
                        mock.patch.object(DW.ENGINE, "edirty", False):
                    return DW.handle_post("/api/daw/arranger", {
                        "demo": False,
                        "bars": [2, 4],
                        "per_track": 2,
                        "rows": 4,
                        "tempo": 120.0,
                        "bpb": 4,
                    })

            if _can_test_chmod_ro():
                os.chmod(sdir, 0o555)
                try:
                    code, res = run_check()
                finally:
                    os.chmod(sdir, 0o755)
            else:
                orig_prep = DW._arranger_prepare_run_dir

                def ro_then_ok(root):
                    if "HypnoMix" in str(root):
                        raise PermissionError(errno.EACCES, "Permission denied")
                    return orig_prep(root)

                with mock.patch.object(DW, "_arranger_prepare_run_dir", side_effect=ro_then_ok):
                    code, res = run_check()

            self.assertEqual(code, 200)
            self.assertEqual(res["source"], "loopset", res.get("warnings"))
            self.assertFalse((sdir / "HypnoMix").exists())
            picks = res["tracks"][0]["picks"]
            self.assertGreaterEqual(len(picks), 1)
            for p in picks:
                self.assertTrue(Path(p["file"]).is_file())
                self.assertIn("arranger", str(Path(p["file"]).resolve()))


class EnospcAtomicityTests(unittest.TestCase):
    """DD-09 & DD-10: ENOSPC leaves no corrupt partial WAVs, .tmp files, or out-of-sync state.ttl."""

    def test_dd09_collect_all_atomic_copy_and_state_ttl_rollback_on_enospc(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            ext_wav = base / "outside.wav"
            ext_wav.write_bytes(b"RIFF-VALID-WAV-DATA")

            sdir = base / "Sess"
            sdir.mkdir()
            snap = sdir / "Sess.ardour"
            snap.write_text(
                f'<?xml version="1.0" encoding="UTF-8"?>\n'
                f'<Session version="7003" name="Sess"><Sources><Source name="{ext_wav}" id="1"/></Sources></Session>\n',
                encoding="utf-8",
            )

            # Simulate partial copy followed by ENOSPC inside shutil.copy2
            def failing_copy2(src, dst, *a, **kw):
                Path(dst).write_bytes(b"RIFF12345678")
                raise OSError(errno.ENOSPC, "No space left on device")

            with mock.patch.object(CA.shutil, "copy2", side_effect=failing_copy2):
                with self.assertRaises(OSError):
                    CA.collect_all_and_save(snap)

            ext_dir = sdir / "externals"
            leftover = list(ext_dir.iterdir()) if ext_dir.is_dir() else []
            self.assertEqual(leftover, [], f"partial/temp file leaked: {leftover}")

            # Coordinate state.ttl + .ardour writes: if .ardour atomic write fails, state.ttl is restored
            ext_sf2 = base / "kit.sf2"
            ext_sf2.write_bytes(b"SF2-DATA")
            state_dir = sdir / "plugins" / "42" / "state1"
            state_dir.mkdir(parents=True)
            state_ttl = state_dir / "state.ttl"
            orig_ttl = f'@prefix p: <http://example.org/> .\n<> p:sf2file <file://{ext_sf2.as_posix()}> .\n'
            state_ttl.write_text(orig_ttl, encoding="utf-8")
            snap.write_text(
                f'<?xml version="1.0" encoding="UTF-8"?>\n'
                f'<Session version="7003" name="Sess">\n'
                f'  <Sources><Source name="{ext_wav}" id="1"/></Sources>\n'
                f'  <Routes><Route id="r1"><Processor id="42"><lv2 state-dir="state1"/></Processor></Route></Routes>\n'
                f'</Session>\n',
                encoding="utf-8",
            )
            orig_xml = snap.read_text(encoding="utf-8")

            with mock.patch.object(CA, "_atomic_write_xml", side_effect=OSError(errno.ENOSPC, "No space left on device")):
                with self.assertRaises(OSError):
                    CA.collect_all_and_save(snap)

            self.assertEqual(state_ttl.read_text(encoding="utf-8"), orig_ttl)
            self.assertEqual(snap.read_text(encoding="utf-8"), orig_xml)

    def test_dd10_autosave_recover_click_write_and_scenes_cleanup_on_enospc(self):
        with tempfile.TemporaryDirectory() as td:
            sdir = Path(td) / "Song"
            main = _write_minimal_session(sdir, "Song")
            auto = sdir / "Song.autosave.ardour"
            auto.write_text(XML_SESSION % "<edits/>", encoding="utf-8")
            orig_main = main.read_text(encoding="utf-8")

            # ENOSPC during autosave recover write_bytes or replace leaves zero .tmp files and preserves main session
            orig_replace = os.replace
            calls = [0]

            def fail_second_replace(src, dst):
                calls[0] += 1
                if calls[0] >= 2:
                    raise OSError(errno.ENOSPC, "No space left on device")
                return orig_replace(src, dst)

            with mock.patch.object(DW.os, "replace", side_effect=fail_second_replace):
                code, res = DW.autosave_handle({"action": "recover", "session": str(main)})
            self.assertEqual(code, 507)
            self.assertEqual(main.read_text(encoding="utf-8"), orig_main)
            tmps = [p.name for p in sdir.iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(tmps, [], f"temp files leaked on ENOSPC: {tmps}")

            with mock.patch.object(Path, "write_bytes", side_effect=OSError(errno.ENOSPC, "No space left on device")):
                code_wb, _ = DW.autosave_handle({"action": "recover", "session": str(main)})
            self.assertEqual(code_wb, 507)
            self.assertEqual(main.read_text(encoding="utf-8"), orig_main)
            tmps_wb = [p.name for p in sdir.iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(tmps_wb, [], f"temp files leaked on write_bytes ENOSPC: {tmps_wb}")

            # click_write uses atomic.write_json and preserves prior valid file on ENOSPC
            DW.click_write(sdir, {"enabled": True, "gain_db": -6.0})
            self.assertTrue((sdir / DW.CLICK_FILE).is_file())
            from hypnomix.core import atomic
            with mock.patch.object(atomic, "replace", side_effect=OSError(errno.ENOSPC, "No space left on device")):
                out = DW.click_write(sdir, {"enabled": False})
            self.assertEqual(out, {})
            self.assertTrue(DW.click_read(sdir)["enabled"])
            self.assertEqual([p.name for p in sdir.iterdir() if p.name.endswith(".tmp")], [])

            # daw_scenes._write_json cleans up temp file on ENOSPC
            mf = sdir / "auto_scenes" / "manifest.json"
            with mock.patch.object(DS.os, "replace", side_effect=OSError(errno.ENOSPC, "No space left on device")):
                with self.assertRaises(OSError):
                    DS._write_json(mf, {"ok": True})
            sc_tmps = [p.name for p in (sdir / "auto_scenes").iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(sc_tmps, [])


class WindowsPathTests(unittest.TestCase):
    """BUG-WIN-03 & BUG-WIN-05: case-insensitive .ardour, normalized cache keys, and upload filename guards."""

    def test_win03_case_insensitive_ardour_and_normalized_keys(self):
        with tempfile.TemporaryDirectory() as td:
            sdir = Path(td) / "UpperCase"
            snap = _write_minimal_session(sdir, "UpperCase", ext=".ARDOUR")

            self.assertEqual(DW.snapshot(snap), snap.absolute())
            self.assertEqual(DW.snapshot(sdir), snap.absolute())
            self.assertEqual(DGD._session_folder(snap), sdir)

            eng = DW.Engine()
            eng.session = str(snap)
            self.assertEqual(eng._session_dir(), sdir)

            alt = sdir / ".." / "UpperCase" / "UpperCase.ARDOUR"
            self.assertEqual(DS._session_key(snap), DS._session_key(alt))
            self.assertEqual(DW._norm_session_key(snap), DW._norm_session_key(alt))

            det = DS.detect_unique_scenes(snap, tracks_payload=[{"id": "1", "name": "Drums", "clips": [{"start": 0, "len": 32}]}])
            self.assertTrue(det["ok"])

            # external_projects_handle remove matches across path spellings
            with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(Path(td) / "hm")}):
                ext_json = DW.external_projects_file()
                ext_json.parent.mkdir(parents=True, exist_ok=True)
                ext_json.write_text(json.dumps([{"id": "ep_1", "name": "UpperCase", "path": str(snap)}]), encoding="utf-8")
                code_rm, res_rm = DW.external_projects_handle({"action": "remove", "path": str(alt)})
                self.assertEqual(code_rm, 200)
                self.assertEqual(res_rm["removed"], 1)

    def test_win05_check_upload_rejects_drive_relative_and_reserved_device_names(self):
        for bad in (
            "C:foo.wav",
            "c:sub/bar.wav",
            "D:track.flac",
            "bad:name.wav",
            "CON.wav",
            "con.tar.wav",
            "PRN.mp3",
            "aux.aiff",
            "NUL.flac",
            "COM1.wav",
            "com9.ogg",
            "LPT1.wav",
            "lpt9.caf",
            "CON .wav",
        ):
            with self.assertRaises(ValueError, msg=bad):
                DW.check_upload(bad, 1024)

        for good, expect in (
            ("CONRAD.wav", "CONRAD.wav"),
            ("console.mp3", "console.mp3"),
            ("C:\\Audio\\take_01.wav", "take_01.wav"),
            ("../../evil.wav", "evil.wav"),
        ):
            self.assertEqual(DW.check_upload(good, 1024), expect)


class ProxyTimeoutAlignmentTests(unittest.TestCase):
    """SL-05: fast browser polls get 4.5s timeout while open/save/export/device/plugin calls keep >= 8.0s."""

    @staticmethod
    def _t(name):
        return DW.rpc_timeout({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": {}}})

    def test_sl05_fast_poll_controls_vs_normal_and_slow_calls(self):
        for tool in (
            "meters_get", "transport_get_state", "export_status", "link_get_state",
            "engine_get_latency", "transport_play", "transport_stop", "cue_launch", "scene_launch",
        ):
            t = self._t(tool)
            self.assertGreaterEqual(t, 4.0, tool)
            self.assertLessEqual(t, 4.5, tool)

        fast_batch = [{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "meters_get", "arguments": {}}},
                      {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "transport_get_state", "arguments": {}}}]
        self.assertEqual(DW.rpc_timeout(fast_batch), DW.FAST_RPC_TIMEOUT)

        for tool in (
            "session_open", "session_save", "audio_set_device", "plugin_scan", "plugin_load",
            "cue_list", "tracks_list",
        ):
            self.assertGreaterEqual(self._t(tool), DW.RPC_TIMEOUT, tool)
        self.assertGreater(self._t("session_export_mix"), DW.RPC_TIMEOUT)

        mixed_batch = [fast_batch[0], {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "session_save", "arguments": {}}}]
        self.assertEqual(DW.rpc_timeout(mixed_batch), DW.RPC_TIMEOUT)


class ArrangerSpeedParityTests(unittest.TestCase):
    """SPD-BUG-B: Arranger scans Studio sessions in-process without spawning cold subprocesses."""

    def test_arranger_studio_scan_runs_in_process_no_subprocess(self):
        with tempfile.TemporaryDirectory() as td:
            sdir = Path(td) / "SpeedSess"
            snap = _write_minimal_session(sdir, "SpeedSess", wav_name="synth.wav")
            t0 = time.perf_counter()
            with mock.patch.object(DW.ENGINE, "session", str(snap)), \
                    mock.patch.object(DW.ENGINE, "new", None), \
                    mock.patch.object(DW.ENGINE, "dirty", False), \
                    mock.patch.object(DW.ENGINE, "edirty", False), \
                    mock.patch.object(DW.subprocess, "run", side_effect=AssertionError("should not spawn subprocess")):
                code, res = DW.handle_post("/api/daw/arranger", {
                    "demo": False,
                    "bars": [2, 4],
                    "per_track": 2,
                    "rows": 4,
                    "tempo": 120.0,
                    "bpb": 4,
                })
            elapsed = time.perf_counter() - t0
            self.assertEqual(code, 200)
            self.assertEqual(res["source"], "loopset")
            self.assertLess(elapsed, 15.0)


if __name__ == "__main__":
    unittest.main()
