"""Confinement and safety fixes: remix-version tools stay inside the open session, a failed save never switches
versions, run_batch reads undo info once per step, and the Lyria client never leaks its key via redirects."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from hypnomix.app import ai_lyria as L
from hypnomix.app import daw_app_tools as DAT
from hypnomix.app import daw_remix_snapshots as DRS


class _Engine:
    def __init__(self, session: Path, save_result=None, save_raises=None):
        self.state = "running"
        self.session = str(session)
        self.calls: list[tuple[str, dict]] = []
        self.opened: list[str] = []
        self.save_result = save_result
        self.save_raises = save_raises

    def connected(self):
        return True

    def open(self, path):
        self.opened.append(str(path))
        self.session = str(path)
        return {"state": "running", "session": str(path)}

    def call(self, _method, params, timeout=25.0):
        name = params.get("name", "")
        self.calls.append((name, params.get("arguments") or {}))
        if name == "session_save":
            if self.save_raises:
                raise self.save_raises
            if self.save_result is not None:
                return self.save_result
        return {"content": [{"text": json.dumps({"ok": True})}]}


def _session(root: Path, name: str, versions=()):
    folder = root / name
    folder.mkdir()
    main = folder / f"{name}.ardour"
    main.write_text("<Session/>", encoding="utf-8")
    for v in versions:
        (folder / f"{v}.ardour").write_text("<Session/>", encoding="utf-8")
    return folder, main


class TestRemixConfinement(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.folder, self.main = _session(self.root, "Song", ["V2"])
        self.other, self.other_main = _session(self.root, "Other", ["Other2"])
        self.eng = _Engine(self.main)

    def tearDown(self):
        self.td.cleanup()

    def test_params_session_path_elsewhere_is_refused_for_every_action(self):
        for act, extra in (
            ("remix_versions_list", {}),
            ("remix_version_create", {"name": "X"}),
            ("remix_version_switch", {"version_id": "Other2"}),
            ("remix_layout_mode", {"mode": "one_at_a_time"}),
        ):
            for key in ("session_path", "session_dir"):
                res = DAT.execute(act, dict(extra, **{key: str(self.other)}), engine=self.eng)
                self.assertFalse(res["ok"], (act, key))
        self.assertEqual(self.eng.opened, [])
        self.assertEqual(self.eng.calls, [])
        self.assertFalse((self.other / ".hypnomix_remix_layout.json").exists())

    def test_matching_params_session_path_still_works(self):
        res = DAT.execute("remix_version_switch", {"session_path": str(self.main), "version_id": "V2"}, engine=self.eng)
        self.assertTrue(res["ok"], res)
        res = DAT.execute("remix_layout_mode", {"session_path": str(self.folder), "mode": "all_in_arrange"}, engine=self.eng)
        self.assertTrue((self.folder / ".hypnomix_remix_layout.json").is_file())

    def test_layout_always_written_in_open_session(self):
        DAT.execute("remix_layout_mode", {"mode": "one_at_a_time"}, engine=self.eng)
        self.assertTrue((self.folder / ".hypnomix_remix_layout.json").is_file())
        self.assertFalse((self.other / ".hypnomix_remix_layout.json").exists())

    def test_bad_version_ids_refused(self):
        outside = self.other_main
        link = self.folder / "Link.ardour"
        os.symlink(outside, link)
        bad = ["../Other/Other", "../Other/Other.ardour", str(outside), "a/b", "..", "~/x", "Link"]
        for vid in bad:
            with self.assertRaises(ValueError, msg=vid):
                DRS.switch_remix_version(self.eng, vid, session_path=self.main)
        self.assertEqual(self.eng.opened, [])

    def test_symlinked_snapshot_pointing_outside_is_refused(self):
        os.symlink(self.other_main, self.folder / "Sneaky.ardour")
        with self.assertRaises(ValueError):
            DRS.switch_remix_version(self.eng, "Sneaky", session_path=self.main)
        self.assertEqual(self.eng.opened, [])

    def test_case_insensitive_inside_check(self):
        self.assertTrue(DRS._is_inside(self.folder / "V2.ardour", Path(str(self.folder).upper()))
                        or not Path(str(self.folder).upper()).exists())

    def test_failed_save_aborts_switch(self):
        cases = (
            _Engine(self.main, save_raises=TimeoutError("timed out")),
            _Engine(self.main, save_result={"isError": True, "content": [{"text": "disk full"}]}),
            _Engine(self.main, save_result={"content": [{"text": json.dumps({"ok": False, "error": "nope"})}]}),
        )
        for eng in cases:
            res = DRS.switch_remix_version(eng, "V2", session_path=self.main)
            self.assertFalse(res["ok"])
            self.assertIn("Couldn't save your current version first, so I didn't switch", res["error"])
            self.assertEqual(eng.opened, [])

    def test_good_save_switches(self):
        res = DRS.switch_remix_version(self.eng, "V2", session_path=self.main)
        self.assertTrue(res["ok"])
        self.assertEqual(len(self.eng.opened), 1)

    def test_full_path_from_the_version_menu_switches(self):
        # The Remix panel's version menu sends each version's full path (list_remix_versions "path").
        listed = DRS.list_remix_versions(self.main)
        full = str((self.folder / "V2.ardour").resolve())
        if isinstance(listed, dict):
            paths = [v.get("path") for v in listed.get("versions", []) if isinstance(v, dict)]
            if paths:
                self.assertIn(full, [str(Path(p).resolve()) for p in paths if p])
        res = DRS.switch_remix_version(self.eng, full, session_path=self.main)
        self.assertTrue(res["ok"], res)
        self.assertEqual(len(self.eng.opened), 1)

    def test_a_name_with_two_dots_inside_switches(self):
        (self.folder / "Take 2..final.ardour").write_text("<Session/>", encoding="utf-8")
        res = DRS.switch_remix_version(self.eng, "Take 2..final", session_path=self.main)
        self.assertTrue(res["ok"], res)
        self.assertEqual(len(self.eng.opened), 1)

    def test_full_path_through_a_symlink_outside_is_refused(self):
        os.symlink(self.other_main, self.folder / "Sneaky2.ardour")
        with self.assertRaises(ValueError):
            DRS.switch_remix_version(self.eng, str(self.folder / "Sneaky2.ardour"), session_path=self.main)
        self.assertEqual(self.eng.opened, [])


class TestRunBatchUndoReads(unittest.TestCase):
    def test_undo_for_called_once_per_step(self):
        eng = _Engine(Path("/nonexistent/Song.ardour"))
        steps = [{"tool": "track_set_fader_db", "arguments": {"id": str(i), "db": -1.0}} for i in range(5)]
        with mock.patch("hypnomix.app.measure_mix.undo_for", return_value=("track_set_fader_db", {"id": "1", "db": 0.0})) as m:
            res = DAT.execute("run_batch", {"steps": steps}, engine=eng)
        self.assertTrue(res["ok"], res)
        self.assertEqual(m.call_count, 5)
        self.assertEqual(len(res["undo_entries"]), 5)

    def test_validation_pass_rejects_before_any_read_or_run(self):
        eng = _Engine(Path("/nonexistent/Song.ardour"))
        steps = [{"tool": "track_set_fader_db", "arguments": {"id": "1", "db": -1.0}},
                 {"tool": "", "arguments": {}}]
        with mock.patch("hypnomix.app.measure_mix.undo_for") as m:
            with self.assertRaises(ValueError):
                DAT.execute("run_batch", {"steps": steps}, engine=eng)
        self.assertEqual(m.call_count, 0)
        self.assertEqual(eng.calls, [])


class _Rec(BaseHTTPRequestHandler):
    log: list = []
    redirect_to = ""
    body = b"{}"

    def _do(self):
        type(self).log.append((self.server.server_port, self.headers.get("x-goog-api-key")))
        if self.redirect_to:
            self.send_response(302)
            self.send_header("Location", self.redirect_to)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    do_GET = do_POST = _do

    def log_message(self, *a):
        pass


def _serve(handler):
    srv = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class TestLyriaClientSafety(unittest.TestCase):
    def setUp(self):
        self._env = os.environ.get("HYPNOMIX_LYRIA_BASE")

    def tearDown(self):
        if self._env is None:
            os.environ.pop("HYPNOMIX_LYRIA_BASE", None)
        else:
            os.environ["HYPNOMIX_LYRIA_BASE"] = self._env

    def test_redirect_refused_and_key_not_forwarded(self):
        class Target(_Rec):
            log = []
        class Origin(_Rec):
            log = []
        target = _serve(Target)
        Origin.redirect_to = f"http://127.0.0.1:{target.server_port}/steal"
        origin = _serve(Origin)
        try:
            os.environ["HYPNOMIX_LYRIA_BASE"] = f"http://127.0.0.1:{origin.server_port}"
            with self.assertRaises(L.LyriaError) as cm:
                L._Session("K" * 30)._req("GET", f"http://127.0.0.1:{origin.server_port}/v1beta/x")
            self.assertIn("redirect", str(cm.exception))
            self.assertEqual(Target.log, [])
            self.assertEqual(len(Origin.log), 1)
        finally:
            origin.shutdown()
            target.shutdown()

    def test_oversize_answer_refused_and_small_one_read(self):
        class Big(_Rec):
            log = []
            body = b"x" * 5000
        srv = _serve(Big)
        try:
            base = f"http://127.0.0.1:{srv.server_port}"
            os.environ["HYPNOMIX_LYRIA_BASE"] = base
            s = L._Session("K" * 30)
            with self.assertRaises(L.LyriaError):
                s._req("GET", base + "/v1beta/x", limit=1000)
            raw, _ = s._req("GET", base + "/v1beta/x", limit=10000)
            self.assertEqual(len(raw), 5000)
        finally:
            srv.shutdown()

    def test_http_and_foreign_hosts_refused(self):
        os.environ.pop("HYPNOMIX_LYRIA_BASE", None)
        for url in ("http://generativelanguage.googleapis.com/v1beta/x",
                    "https://evil.googleapis.com/v1beta/x",
                    "https://generativelanguage.googleapis.com.evil.com/x",
                    "https://generativelanguage.googleapis.com@evil.com/x"):
            with self.assertRaises(L.LyriaError, msg=url):
                L._validate_google_url(url)
        self.assertEqual(L._validate_google_url("https://generativelanguage.googleapis.com/v1beta/x"),
                         "https://generativelanguage.googleapis.com/v1beta/x")
        os.environ["HYPNOMIX_LYRIA_BASE"] = "http://example.com"
        with self.assertRaises(L.LyriaError):
            L._base()


if __name__ == "__main__":
    unittest.main()
