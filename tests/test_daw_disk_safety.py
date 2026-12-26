"""Regression tests for read-only session folders, ENOSPC atomicity, Windows paths, proxy timeouts, and Arranger speed."""
from __future__ import annotations

import errno
import http.server
import json
import os
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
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
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)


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
            orig_ttl = f'@prefix p: <http://example.org/> .\n<> p:sf2file <{ext_sf2.resolve().as_uri()}> .\n'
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

    def test_dd09_state_ttl_fsync_and_partial_write_enospc(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            ext_sf2 = base / "kit.sf2"
            ext_sf2.write_bytes(b"SF2-DATA")
            target = base / "probe.ttl"

            # Normal atomic write must call os.fsync before replacing target
            with mock.patch.object(CA.os, "fsync", wraps=os.fsync) as fsync_spy:
                CA._atomic_write_bytes(b"hello-fsync", target)
            self.assertGreaterEqual(fsync_spy.call_count, 1)
            self.assertEqual(target.read_bytes(), b"hello-fsync")

            # Partial write + ENOSPC during state.ttl update preserves original bytes and leaves zero .tmp files
            sdir = base / "SessFsync"
            state_dir = sdir / "plugins" / "42" / "state1"
            state_dir.mkdir(parents=True)
            state_ttl = state_dir / "state.ttl"
            orig_ttl = f'<http://example.org/p:sf2file> <{ext_sf2.resolve().as_uri()}> .\n'
            state_ttl.write_bytes(orig_ttl.encode("utf-8"))     # bytes: write_text would make \r\n on Windows
            snap = sdir / "SessFsync.ardour"
            snap.write_text(
                f'<?xml version="1.0" encoding="UTF-8"?>\n'
                f'<Session version="7003" name="SessFsync">\n'
                f'  <Sources/>\n'
                f'  <Routes><Route id="r1"><Processor id="42"><lv2 state-dir="state1"/></Processor></Route></Routes>\n'
                f'</Session>\n',
                encoding="utf-8",
            )

            real_fdopen = os.fdopen

            def partial_enospc_fdopen(fd, mode="r", *a, **kw):
                fh = real_fdopen(fd, mode, *a, **kw)
                if mode == "wb":
                    class _PartialWriter:
                        def __init__(self, inner):
                            self._inner = inner

                        def write(self, data):
                            self._inner.write(data[:4])
                            raise OSError(errno.ENOSPC, "No space left on device")

                        def flush(self):
                            self._inner.flush()

                        def fileno(self):
                            return self._inner.fileno()

                        def __enter__(self):
                            return self

                        def __exit__(self, exc_type, exc, tb):
                            self._inner.close()

                    return _PartialWriter(fh)
                return fh

            with mock.patch.object(CA.os, "fdopen", side_effect=partial_enospc_fdopen):
                with self.assertRaises(OSError):
                    CA.collect_all_and_save(snap)

            self.assertEqual(state_ttl.read_bytes(), orig_ttl.encode("utf-8"))
            self.assertEqual([p.name for p in state_dir.iterdir() if p.name.endswith(".tmp")], [])

    def test_dd09_rollback_never_truncates_state_ttl_in_place_on_enospc(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            ext_sf2 = base / "GrandPiano.sf2"
            ext_sf2.write_bytes(b"RIFF" + b"\x00" * 100)
            wav = base / "kick.wav"
            wav.write_bytes(b"RIFF" + b"\x00" * 100)

            sdir = base / "MySong"
            state_dir = sdir / "plugins" / "42" / "state1"
            state_dir.mkdir(parents=True)
            state_ttl = state_dir / "state.ttl"
            orig_bytes = f'<http://example.org/p:sf2file> <{ext_sf2.resolve().as_uri()}> .\n'.encode("utf-8")
            state_ttl.write_bytes(orig_bytes)
            snap = sdir / "MySong.ardour"
            snap.write_text(
                f'<?xml version="1.0" encoding="UTF-8"?><Session>'
                f'<Sources><Source name="{wav}" origin="{wav}"/></Sources>'
                f'<Processor id="42"><lv2 state-dir="state1"/></Processor></Session>',
                encoding="utf-8",
            )

            real_atomic = CA._atomic_write_bytes
            wb_calls = []

            def enospc_wb(self, data):
                wb_calls.append(Path(self))
                with open(self, "wb"):
                    pass
                raise OSError(errno.ENOSPC, "No space left on device")

            with mock.patch.object(CA, "_atomic_write_xml", side_effect=OSError(errno.ENOSPC, "No space left on device")), \
                    mock.patch.object(
                        CA,
                        "_atomic_write_bytes",
                        side_effect=lambda d, p: (_ for _ in ()).throw(OSError(errno.ENOSPC, "No space left on device"))
                        if d == orig_bytes
                        else real_atomic(d, p),
                    ), \
                    mock.patch.object(Path, "write_bytes", enospc_wb):
                with self.assertRaises(OSError):
                    CA.collect_all_and_save(snap)

            self.assertEqual(wb_calls, [])
            self.assertEqual(state_ttl.read_bytes(), orig_bytes)
            self.assertEqual([p.name for p in state_dir.iterdir() if p.name.endswith(".tmp")], [])

    def test_dd09_multi_state_ttl_enospc_rollback_never_truncates(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            sf1 = base / "Piano.sf2"
            sf2 = base / "Strings.sf2"
            sf1.write_bytes(b"SF2-ONE")
            sf2.write_bytes(b"SF2-TWO")

            sdir = base / "MultiTtl"
            sd1 = sdir / "plugins" / "42" / "state1"
            sd2 = sdir / "plugins" / "43" / "state1"
            sd1.mkdir(parents=True)
            sd2.mkdir(parents=True)
            ttl1 = sd1 / "state.ttl"
            ttl2 = sd2 / "state.ttl"
            orig1 = f'<http://example.org/p:sf2file> <{sf1.resolve().as_uri()}> .\n'.encode("utf-8")
            orig2 = f'<http://example.org/p:sf2file> <{sf2.resolve().as_uri()}> .\n'.encode("utf-8")
            ttl1.write_bytes(orig1)
            ttl2.write_bytes(orig2)
            snap = sdir / "MultiTtl.ardour"
            snap.write_text(
                '<?xml version="1.0" encoding="UTF-8"?><Session><Sources/>'
                '<Processor id="42"><lv2 state-dir="state1"/></Processor>'
                '<Processor id="43"><lv2 state-dir="state1"/></Processor></Session>',
                encoding="utf-8",
            )

            real_atomic = CA._atomic_write_bytes
            wb_calls = []

            def enospc_wb(self, data):
                wb_calls.append(Path(self))
                with open(self, "wb"):
                    pass
                raise OSError(errno.ENOSPC, "No space left on device")

            def fail_ttl2_and_rollback(data, target):
                if Path(target) == ttl2:
                    raise OSError(errno.ENOSPC, "No space left on device")
                if Path(target) == ttl1 and data == orig1:
                    raise OSError(errno.ENOSPC, "No space left on device")
                return real_atomic(data, target)

            with mock.patch.object(CA, "_atomic_write_bytes", side_effect=fail_ttl2_and_rollback), \
                    mock.patch.object(Path, "write_bytes", enospc_wb):
                with self.assertRaises(OSError):
                    CA.collect_all_and_save(snap)

            self.assertEqual(wb_calls, [])
            self.assertGreater(ttl1.stat().st_size, 0)
            self.assertEqual(ttl2.read_bytes(), orig2)
            self.assertEqual([p.name for p in sd1.iterdir() if p.name.endswith(".tmp")], [])
            self.assertEqual([p.name for p in sd2.iterdir() if p.name.endswith(".tmp")], [])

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


def _make_delayed_mcp_server(delay_sec=0.0, release_event=None):
    """Spin up a lightweight loopback MCP HTTP/1.1 test server that records POST bodies cleanly."""

    class _Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True
        allow_reuse_address = True

        def server_bind(self):
            http.server.HTTPServer.server_bind(self)
            self.server_name, self.server_port = self.server_address[:2]

        def handle_error(self, request, client_address):
            if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
                return
            super().handle_error(request, client_address)

    lock = threading.Lock()
    received = []

    class _Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n)
            msg = json.loads(body or b"{}")
            with lock:
                received.append(msg)
            if release_event is not None:
                release_event.wait(timeout=10.0)
            elif delay_sec > 0:
                time.sleep(delay_sec)
            req_id = msg.get("id", 1) if isinstance(msg, dict) else 1
            reply = json.dumps({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"structuredContent": {"launched": True, "trackId": "10", "slot": 0}},
            }).encode("utf-8")
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(reply)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(reply)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            self.close_connection = True

    srv = _Server(("127.0.0.1", 0), _Handler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv, received


class ProxyTimeoutAlignmentTests(unittest.TestCase):
    """SL-05 & engine stop-wait parity: pure read polls get 4.5s, stop-waiting play/launch/arm get >= 6.5s (8.0s)."""

    @staticmethod
    def _t(name):
        return DW.rpc_timeout({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": {}}})

    def test_sl05_fast_poll_controls_vs_normal_and_slow_calls(self):
        for tool in (
            "meters_get", "transport_get_state", "export_status", "link_get_state",
            "engine_get_latency", "midi_monitor_get", "midi_capture_status", "plugin_scan_status",
        ):
            t = self._t(tool)
            self.assertGreaterEqual(t, 4.0, tool)
            self.assertLessEqual(t, 4.5, tool)

        fast_batch = [{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "meters_get", "arguments": {}}},
                      {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "transport_get_state", "arguments": {}}}]
        self.assertEqual(DW.rpc_timeout(fast_batch), DW.FAST_RPC_TIMEOUT)

        # Tools that can wait up to 5s on a pending engine stop must receive >= 6.5s (RPC_TIMEOUT = 8.0s).
        for tool in (
            "transport_play", "transport_stop", "transport_loop_toggle",
            "cue_launch", "cue_stop", "scene_launch",
            "track_set_rec_enable", "transport_set_record_enable",
            "cue_record_arm", "cue_record_stop",
            "cue/launch", "scene/launch", "transport/play",
            "session_open", "session_save", "audio_set_device", "plugin_scan", "plugin_load",
            "cue_list", "tracks_list",
        ):
            self.assertGreaterEqual(self._t(tool), 6.5, tool)
            self.assertGreaterEqual(self._t(tool), DW.RPC_TIMEOUT, tool)
        self.assertGreater(self._t("session_export_mix"), DW.RPC_TIMEOUT)

        for mixed in (
            [fast_batch[0], {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "session_save", "arguments": {}}}],
            [fast_batch[0], {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "cue_launch", "arguments": {"track_id": "10", "slot": 0}}}],
        ):
            self.assertEqual(DW.rpc_timeout(mixed), DW.RPC_TIMEOUT)

    def test_cue_launch_after_5_2s_succeeds_with_no_retry(self):
        srv, received = _make_delayed_mcp_server(delay_sec=5.2)

        def cleanup():
            srv.shutdown()
            srv.server_close()
            conns = getattr(DW._mcp_conn_pool, "conns", None)
            if conns:
                for k, c in list(conns.items()):
                    if k[1] == srv.server_port:
                        conns.pop(k, None)
                        try:
                            c.close()
                        except Exception:
                            pass

        self.addCleanup(cleanup)

        eng = DW.Engine()
        msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": "cue_launch", "arguments": {"track_id": "10", "slot": 0}}}
        with mock.patch.object(eng, "url", return_value=f"http://127.0.0.1:{srv.server_port}/mcp"):
            t0 = time.monotonic()
            code, raw = eng.rpc(msg, DW.rpc_timeout(msg))
            dt = time.monotonic() - t0

        self.assertEqual(code, 200, f"expected 200 after 5.2s cue_launch, got {code}: {raw!r}")
        self.assertGreaterEqual(dt, 5.1)
        reply = json.loads(raw)
        self.assertTrue(reply["result"]["structuredContent"]["launched"])
        self.assertEqual(len(received), 1, f"expected single cue_launch attempt, got {len(received)}")

    def test_timed_out_launch_or_play_never_retries_in_engine_or_mcp_js(self):
        release = threading.Event()
        srv, received = _make_delayed_mcp_server(release_event=release)

        def cleanup():
            release.set()
            srv.shutdown()
            srv.server_close()
            conns = getattr(DW._mcp_conn_pool, "conns", None)
            if conns:
                for k, c in list(conns.items()):
                    if k[1] == srv.server_port:
                        conns.pop(k, None)
                        try:
                            c.close()
                        except Exception:
                            pass

        self.addCleanup(cleanup)

        eng = DW.Engine()
        cue_msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "cue_launch", "arguments": {"track_id": "10", "slot": 0}}}
        play_msg = {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {"name": "transport_play", "arguments": {}}}
        with mock.patch.object(eng, "url", return_value=f"http://127.0.0.1:{srv.server_port}/mcp"):
            code1, _ = eng.rpc(cue_msg, timeout=0.15)
            self.assertEqual(code1, 502)
            self.assertEqual(len(received), 1)

            code2, _ = eng.rpc(play_msg, timeout=0.15)
            self.assertEqual(code2, 502)
            self.assertEqual(len(received), 2)

        mcp_js = (Path(DW.ROOT) / "js" / "mcp.js").read_text(encoding="utf-8")
        probe = f"""
const fs = require('fs');
global.window = {{ HX: {{ log() {{}}, emit() {{}}, markDirty() {{}} }}, HX_TOKEN: 'tok', HX_VERSION: '1.1.0' }};
global.location = {{ protocol: 'http:', port: '8791' }};
const origSetTimeout = global.setTimeout;
const delays = [];
global.setTimeout = (fn, ms, ...rest) => {{ delays.push(ms); return origSetTimeout(fn, ms, ...rest); }};
let fetchCalls = 0;
let mode = 'ok';
global.fetch = async (url, init) => {{
  fetchCalls++;
  if (mode === 'abort') {{
    const e = new Error('The operation was aborted');
    e.name = 'AbortError';
    throw e;
  }}
  const parsed = JSON.parse(init.body);
  const mkRes = (id) => ({{ jsonrpc: '2.0', id, result: {{ structuredContent: {{ ok: true }} }} }});
  const body = Array.isArray(parsed) ? JSON.stringify(parsed.map((m) => mkRes(m.id))) : JSON.stringify(mkRes(parsed.id));
  return {{ ok: true, status: 200, text: async () => body }};
}};
eval(fs.readFileSync({json.dumps(str(Path(DW.ROOT) / 'js' / 'mcp.js'))}, 'utf-8'));
(async () => {{
  const HX = window.HX;
  const tools = [
    'cue_launch', 'scene_launch', 'transport_play', 'transport_stop',
    'track_set_rec_enable', 'transport_set_record_enable', 'cue_record_arm',
    'cue/launch', 'meters_get', 'transport_get_state'
  ];
  const toolDelays = {{}};
  for (const name of tools) {{
    delays.length = 0;
    await HX.mcp.call(name, {{}}, {{ quiet: true }});
    toolDelays[name] = delays[0];
  }}
  delays.length = 0;
  await HX.mcp.callBatch([{{ name: 'transport_get_state', args: {{}} }}, {{ name: 'cue_launch', args: {{}} }}], {{ quiet: true }});
  toolDelays.batch_cue_launch = delays[0];

  mode = 'abort';
  fetchCalls = 0;
  const errors = [];
  for (const name of ['cue_launch', 'transport_play']) {{
    try {{
      await HX.mcp.call(name, {{}}, {{ quiet: true }});
    }} catch (e) {{
      errors.push(e.message);
    }}
  }}
  console.log(JSON.stringify({{ toolDelays, fetchCallsAfterTwoAborts: fetchCalls, errors }}));
}})().catch((e) => {{ console.error(e); process.exit(1); }});
"""
        proc = subprocess.run(["node", "-e", probe], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        for tool in ("cue_launch", "scene_launch", "transport_play", "transport_stop",
                     "track_set_rec_enable", "transport_set_record_enable", "cue_record_arm",
                     "cue/launch", "batch_cue_launch"):
            self.assertGreaterEqual(out["toolDelays"][tool], 9000, tool)
        for poll_tool in ("meters_get", "transport_get_state"):
            self.assertEqual(out["toolDelays"][poll_tool], 4000, poll_tool)
        self.assertEqual(out["fetchCallsAfterTwoAborts"], 2)
        self.assertEqual(len(out["errors"]), 2)
        self.assertIn("timed out after 9000 ms", out["errors"][0])
        self.assertIn("timed out after 9000 ms", out["errors"][1])
        # Keep static check anchor reference alive in case mcp.js changes.
        self.assertIn("SLOW_MS", mcp_js)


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


class TestTheReasonIsSaid(unittest.TestCase):
    """The engine only says "Failed to save session state", and "unreadable or unsupported audio" for good files."""
    SAVE = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "session_save", "arguments": {}}})
    REFUSED = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"isError": True, "content": [
        {"type": "text", "text": "Failed to save session state"}]}}).encode()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="hypnomix-")
        self.addCleanup(tmp.cleanup)
        self.song = Path(tmp.name) / 'My "song"' / "s.ardour" if os.name != "nt" else Path(tmp.name) / "My song" / "s.ardour"
        self.song.parent.mkdir()

    def said(self, payload, raw):
        return json.loads(DW._say_write_error(payload, raw, str(self.song)))

    def test_full_disk(self):
        with mock.patch.object(DW.shutil, "disk_usage", return_value=mock.Mock(free=3_000_000)):
            text = self.said(self.SAVE, self.REFUSED)["result"]["content"][0]["text"]
            self.assertIn("is full", text)
            wav = self.song.parent / "take.wav"
            wav.write_bytes(b"x")
            imp = self.SAVE.replace("session_save", "session_import_audio").replace('"arguments": {}', '"arguments": ' + json.dumps({"paths": [str(wav)]}))
            err = json.dumps({"id": 1, "error": {"code": -32000, "message": "Import failed for every file (unreadable or unsupported audio)"}}).encode()
            msg = self.said(imp, err)["error"]["message"]
            self.assertIn("is full", msg)
            self.assertNotIn("unreadable", msg)

    def test_folder_that_is_gone_or_read_only(self):
        with mock.patch.object(DW, "_probe_dir_writable", side_effect=PermissionError(errno.EACCES, "no")):
            self.assertIn("read-only", self.said(self.SAVE, self.REFUSED)["result"]["content"][0]["text"])
        self.song.parent.rmdir()
        self.assertIn("not there any more", self.said(self.SAVE, self.REFUSED)["result"]["content"][0]["text"])

    def test_nothing_wrong_with_the_disk_keeps_the_engines_words(self):
        self.assertEqual(DW._say_write_error(self.SAVE, self.REFUSED, str(self.song)), self.REFUSED)


class TestTwoWindowsOnOneSong(unittest.TestCase):
    """Two copies of the app (or two computers that share a folder) have one song open: the last save must not erase the other."""

    def test_the_other_version_is_kept_beside_the_song(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as d:
            song = Path(d) / "Song.ardour"
            song.write_text(XML_SESSION % "as opened", encoding="utf-8")
            eng = DW.Engine()
            eng.session = str(song)
            eng._note_disk()
            eng._keep_other_version()
            os.utime(song)                                            # a new date on the same song is nobody's work
            eng._keep_other_version()
            self.assertEqual([p.name for p in Path(d).iterdir()], ["Song.ardour"])
            song.write_text(XML_SESSION % "from the other window", encoding="utf-8")
            save = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "session_save", "arguments": {}}}

            def engine_saves(url, payload, timeout):
                if "session_save" in str(payload):
                    song.write_text(XML_SESSION % "ours", encoding="utf-8")
                return 200, b'{"jsonrpc": "2.0", "id": 1, "result": {"content": []}}'
            with mock.patch.object(DW, "post_json", engine_saves):
                eng._rpc_send("http://127.0.0.1:9/mcp", save, 5, 0)
                other = [p for p in Path(d).glob("*other copy*.ardour")]
                self.assertEqual(len(other), 1)
                self.assertIn("from the other window", other[0].read_text(encoding="utf-8"))
                self.assertIn("ours", song.read_text(encoding="utf-8"))
                self.assertIn(other[0].stem, eng.notice)
                eng._rpc_send("http://127.0.0.1:9/mcp", save, 5, 0)      # our own save is not somebody else's
                self.assertEqual(len(list(Path(d).glob("*other copy*"))), 1)


if __name__ == "__main__":
    unittest.main()
