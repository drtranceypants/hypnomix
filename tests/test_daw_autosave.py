"""HypnoDAW's crash autosave: it writes the engine's CURRENT state (never a copy of the stale saved file), says
saved only for a file it checked, remembers which engine tool works, and recovery prefers a newer autosave. A fake
engine stands in for the real one."""
import json, os, shutil, tempfile, time, unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw as DW

XML = '<?xml version="1.0" encoding="UTF-8"?>\n<Session version="7003" name="Song">%s</Session>\n'


class FakeEngine:
    """The bits of daw.Engine that autosave_handle / autosave_write use."""
    def __init__(self, folder, tools):
        self.folder = Path(folder)
        self.session = str(self.folder / "Song.ardour")
        self.tools = tools                     # name -> "ok" | "missing" | "error" | "empty"
        self.calls = []
        self.mode, self.state, self.port = "engine", "running", 1234
        self._autosave_live = False
        self._last_autosave_at = 0.0
        self._autosave_probe = None
        self.dirty_now = True

    def url(self): return "http://127.0.0.1:1234/mcp"
    def connected(self): return True
    def unsaved(self): return self.dirty_now
    def status(self): return {"connected": True}
    def open(self, p): pass

    def call(self, method, params=None, timeout=8.0):
        name = params["name"]
        self.calls.append(name)
        how = self.tools.get(name, "missing")
        if how == "missing":
            return {"isError": True, "content": [{"type": "text", "text": "Unknown tool: " + name}]}
        if how == "error":
            return {"isError": True, "content": [{"type": "text", "text": "disk is on fire"}]}
        if name == "session_autosave":
            if how == "ok":
                Path(params["arguments"]["path"]).write_text(XML % "<edits/>", encoding="utf-8")
            return {"content": [{"type": "text", "text": "ok"}]}
        snap = time.strftime("%Y-%m-%dT%H.%M.%S")
        if how == "ok":
            (self.folder / f"{snap}.ardour").write_text(XML % "<edits/>", encoding="utf-8")
            (self.folder / f"{snap}.ardour.bak").write_text("x", encoding="utf-8")
        elif how == "empty":
            (self.folder / f"{snap}.ardour").write_text("", encoding="utf-8")
        return {"content": [{"type": "text", "text": "Quick snapshot requested"}], "structuredContent": {"snapshotName": snap}}


class AutosaveTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.dir = Path(self.td.name)
        self.main = self.dir / "Song.ardour"
        self.main.write_text(XML % "<saved/>", encoding="utf-8")
        os.utime(self.main, (time.time() - 100, time.time() - 100))
        self.auto = self.dir / "Song.autosave.ardour"

    def eng(self, **tools):
        e = FakeEngine(self.dir, tools)
        p = mock.patch.object(DW, "ENGINE", e)
        p.start()
        self.addCleanup(p.stop)
        return e

    def tick(self):
        code, res = DW.autosave_handle({"action": "tick", "session": str(self.main)})
        self.assertEqual(code, 200)
        return res

    def test_no_tool_never_claims_saved_and_never_copies_the_old_file(self):
        e = self.eng()
        r = self.tick()
        self.assertFalse(r["saved"])
        self.assertEqual(r["reason"], "engine_cannot_autosave")
        self.assertFalse(self.auto.exists())
        self.assertTrue(r["unavailable"])
        n = len(e.calls)
        r = self.tick()                       # remembered for this connection: not probed again
        self.assertEqual(r["reason"], "engine_cannot_autosave")
        self.assertEqual(len(e.calls), n)

    def test_snapshot_tool_used_when_autosave_tool_is_missing(self):
        e = self.eng(session_quick_snapshot="ok")
        r = self.tick()
        self.assertTrue(r["saved"])
        self.assertEqual(e.calls, ["session_autosave", "session_quick_snapshot"])
        self.assertIn("<edits/>", self.auto.read_text(encoding="utf-8"))          # the engine's current state, not the saved file
        self.assertEqual(self.main.read_text(encoding="utf-8"), XML % "<saved/>")  # the user's saved file is untouched
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["Song.ardour", "Song.autosave.ardour"])   # no snapshot or .bak left
        e.calls.clear()
        self.assertTrue(self.tick()["saved"])
        self.assertEqual(e.calls, ["session_quick_snapshot"])      # remembered

    def test_autosave_tool_preferred_when_it_exists(self):
        e = self.eng(session_autosave="ok", session_quick_snapshot="ok")
        self.assertTrue(self.tick()["saved"])
        self.assertEqual(e.calls, ["session_autosave"])

    def test_saved_only_when_a_file_was_verified_written(self):
        self.eng(session_quick_snapshot="empty")
        r = self.tick()
        self.assertFalse(r["saved"])
        self.assertEqual(r["reason"], "autosave_failed")
        self.assertFalse(self.auto.exists())
        # a tool that answers yes but writes nothing is not a save either
        self.eng(session_autosave="noop")
        r = self.tick()
        self.assertFalse(r["saved"])

    def test_real_errors_are_failures_not_missing_tools(self):
        self.eng(session_autosave="error", session_quick_snapshot="error")
        r = self.tick()
        self.assertEqual(r["reason"], "autosave_failed")
        self.assertFalse(r["unavailable"])

    def test_stale_old_snapshot_file_is_not_taken_for_a_new_one(self):
        e = self.eng(session_quick_snapshot="ok")
        old = time.strftime("%Y-%m-%dT%H.%M.%S")
        stale = self.dir / f"{old}.ardour"
        stale.write_text(XML % "<old/>", encoding="utf-8")
        os.utime(stale, (time.time() - 500, time.time() - 500))
        with mock.patch.object(e, "call", return_value={"content": [], "structuredContent": {"snapshotName": old}}):
            self.assertFalse(self.tick()["saved"])

    def test_recovery_offered_only_for_a_newer_valid_autosave(self):
        self.eng()
        self.auto.write_text(XML % "<edits/>", encoding="utf-8")
        info = DW.autosave_info(str(self.main))
        self.assertTrue(info["recovery_available"])
        self.auto.write_text("", encoding="utf-8")                                   # empty / broken: not offered
        self.assertFalse(DW.autosave_info(str(self.main))["recovery_available"])
        self.auto.write_text("garbage", encoding="utf-8")
        self.assertFalse(DW.autosave_info(str(self.main))["recovery_available"])
        old = time.time() - 1000                                   # older than the saved file: not offered
        self.auto.write_text(XML % "<edits/>", encoding="utf-8")
        os.utime(self.auto, (old, old))
        self.assertFalse(DW.autosave_info(str(self.main))["recovery_available"])

    def test_recover_opens_the_autosave_and_keeps_a_backup(self):
        self.eng()
        self.auto.write_text(XML % "<edits/>", encoding="utf-8")
        code, res = DW.autosave_handle({"action": "recover", "session": str(self.main)})
        self.assertTrue(res["recovered"])
        self.assertIn("<edits/>", self.main.read_text(encoding="utf-8"))
        self.assertIn("<saved/>", (self.dir / "Song.pre-recover.ardour").read_text(encoding="utf-8"))

    def test_autosave_clear_and_discard_remove_both_sidecars(self):
        self.eng()
        pend = self.dir / "Song.pending"
        self.auto.write_text(XML % "<edits/>", encoding="utf-8")
        pend.write_text(XML % "<edits/>", encoding="utf-8")
        DW.autosave_clear(str(self.main))
        self.assertFalse(self.auto.exists())
        self.assertFalse(pend.exists())

        self.auto.write_text(XML % "<edits/>", encoding="utf-8")
        pend.write_text(XML % "<edits/>", encoding="utf-8")
        code, res = DW.autosave_handle({"action": "discard", "session": str(self.main)})
        self.assertEqual(code, 200)
        self.assertFalse(self.auto.exists())
        self.assertFalse(pend.exists())

    def test_session_autosave_is_read_only_and_stale_pending_is_ignored(self):
        self.assertIn("session_autosave", DW.READ_ONLY_TOOLS)
        pend = self.dir / "Song.pending"
        pend.write_text(XML % "<old/>", encoding="utf-8")
        now = time.time()
        os.utime(self.main, (now, now))
        os.utime(pend, (now - 1.0, now - 1.0))          # saved after .pending: never trigger recovery
        self.assertIsNone(DW.recovery_choice(str(self.main)))
        os.utime(pend, (now + 1.0, now + 1.0))          # within 2 s of the save: still from the save, not newer work
        self.assertIsNone(DW.recovery_choice(str(self.main)))
        os.utime(pend, (now + 10.0, now + 10.0))        # clearly newer: the engine's own copy wins
        self.assertEqual(DW.recovery_choice(str(self.main)), "pending")

    def test_stale_pending_is_set_aside_not_deleted_and_a_newer_one_is_left(self):
        pend = self.dir / "Song.pending"
        pend.write_text(XML % "<old/>", encoding="utf-8")
        now = time.time()
        os.utime(self.main, (now, now))
        os.utime(pend, (now - 50, now - 50))
        dst = DW.set_aside_stale_pending(str(self.main))
        self.assertEqual(dst, self.dir / "Song.pending.stale")
        self.assertFalse(pend.exists())
        self.assertIn("<old/>", dst.read_text(encoding="utf-8"))
        pend.write_text(XML % "<new/>", encoding="utf-8")
        os.utime(pend, (now + 50, now + 50))
        self.assertIsNone(DW.set_aside_stale_pending(str(self.main)))
        self.assertTrue(pend.exists())

    def test_work_autosaved_right_after_a_save_is_offered_and_never_loaded_by_itself(self):
        self.eng()
        saved = self.main.read_text(encoding="utf-8")
        pend = self.dir / "Song.pending"
        now = time.time() - 60
        os.utime(self.main, (now, now))
        pend.write_text(XML % "<after-the-save/>", encoding="utf-8")
        os.utime(pend, (now + 1.0, now + 1.0))
        self.assertEqual(DW.set_aside_stale_pending(str(self.main)), self.auto)
        self.assertEqual(DW.recovery_choice(str(self.main)), "autosave")
        self.assertTrue(DW.autosave_info(str(self.main))["recovery_available"])
        self.assertEqual(self.main.read_text(encoding="utf-8"), saved)       # only the person's click replaces it
        code, _ = DW.autosave_handle({"action": "recover", "session": str(self.main)})
        self.assertEqual(code, 200)
        self.assertIn("<after-the-save/>", self.main.read_text(encoding="utf-8"))
        self.assertEqual((self.dir / "Song.pre-recover.ardour").read_text(encoding="utf-8"), saved)

    def test_a_copy_equal_to_the_saved_song_is_not_offered(self):
        self.eng()
        pend = self.dir / "Song.pending"
        now = time.time() - 60
        shutil.copyfile(self.main, pend)
        os.utime(self.main, (now, now))
        os.utime(pend, (now + 1.0, now + 1.0))
        self.assertEqual(DW.set_aside_stale_pending(str(self.main)), self.dir / "Song.pending.stale")
        self.assertIsNone(DW.recovery_choice(str(self.main)))
        self.assertFalse(DW.autosave_info(str(self.main))["recovery_available"])

    def test_discard_keeps_a_pending_the_engine_already_loaded(self):
        e = self.eng()
        e._pending_loaded = True
        pend = self.dir / "Song.pending"
        pend.write_text(XML % "<edits/>", encoding="utf-8")
        self.auto.write_text(XML % "<edits/>", encoding="utf-8")
        code, _ = DW.autosave_handle({"action": "discard", "session": str(self.main)})
        self.assertEqual(code, 200)
        self.assertFalse(self.auto.exists())
        self.assertTrue(pend.exists())                  # it is the open work's copy now

    def test_unsaved_discard_clears_recovery_copies_only_when_there_was_work(self):
        e = self.eng()
        pend = self.dir / "Song.pending"
        for dirty in (False, True):
            e.dirty_now = dirty
            self.auto.write_text(XML % "<edits/>", encoding="utf-8")
            pend.write_text(XML % "<edits/>", encoding="utf-8")
            e.session = str(self.main)
            self.assertIsNone(DW._unsaved({"discard": True}))
            self.assertEqual(self.auto.exists(), not dirty)
            self.assertEqual(pend.exists(), not dirty)


class TimeoutTable(unittest.TestCase):
    def t(self, name):
        return DW.rpc_timeout(json.dumps({"jsonrpc": "2.0", "method": "tools/call", "params": {"name": name, "arguments": {}}}).encode())

    def test_tools_the_engine_waits_30s_on_get_longer_and_reads_stay_short(self):
        for n in ("track_remove", "plugin_remove", "comp_range", "group_create", "group_add", "group_remove", "group_delete"):
            self.assertEqual(self.t(n), 35.0, n)
        for n in ("session_export_mix", "stems_export", "track_bounce", "track_freeze"):
            self.assertGreater(self.t(n), 35.0, n)
        for n in ("tracks_list", "track_get_info", "session_list_snapshots", "track_remove_send", "track_freeze_state"):
            self.assertEqual(self.t(n), DW.RPC_TIMEOUT, n)

    def test_the_page_waits_longer_than_the_proxy_on_every_slow_tool(self):
        # a 9 s track_bounce used to fail at the page's 4 s default while the engine still wrote the file
        import re
        js = (Path(DW.ROOT) / "js" / "mcp.js").read_text(encoding="utf-8")
        table = js[js.index("const SLOW_MS = {"):]
        table = table[:table.index("};")]
        page = {k: int(v) / 1000 for k, v in re.findall(r"(\w+): (\d+)", table)}
        for name, proxy in DW.SLOW_TOOLS.items():
            self.assertIn(name, page, name)
            self.assertGreater(page[name], proxy, name)
        self.assertIn("(opts && opts.timeoutMs) || SLOW_MS[name]", js)

    def test_a_batch_takes_its_slowest_member(self):
        raw = json.dumps([{"params": {"name": "tracks_list"}}, {"params": {"name": "track_remove"}}]).encode()
        self.assertEqual(DW.rpc_timeout(raw), 35.0)


class RestartKeepsRecovery(unittest.TestCase):
    def test_lost_notice_not_set_when_a_newer_autosave_is_offered(self):
        src = Path(DW.__file__).read_text(encoding="utf-8")
        self.assertIn("choice = recovery_choice(self.session)", src)      # the newest valid copy decides; no notice when an autosave is offered
        self.assertIn("self._autosave_probe = None", src)


if __name__ == "__main__":
    unittest.main()


class NoticeBanner(unittest.TestCase):
    """app.js: a notice that only reports goes by itself; one that warns of lost work or offers a choice stays."""

    def test_which_notices_go_by_themselves(self):
        import re, subprocess
        from tests import _jscheck
        cmd = _jscheck.runner()
        if not cmd:
            raise unittest.SkipTest(_jscheck.NO_RUNNER)
        src = (Path(DW.__file__).parent / "daw" / "js" / "app.js").read_text(encoding="utf-8")
        m = re.search(r"HX\.noticeAutoDismissMs = function \(text, extraBtns\) \{.*?\n  \};", src, re.S)
        self.assertIsNotNone(m)
        dev = 'Output device "MOTU" is not available, so HypnoMix automatically switched to "MacBook Speakers".'
        kept = DW.restart_notice(DW.exit_cause(75), "pending", True)
        partial = DW.restart_notice(DW.exit_cause(-11), "pending", True)
        cases = [dev, kept, partial, DW.LOST_NOTICE, "Crash autosave found newer unsaved changes."]
        js = "var HX = {};\n" + m.group(0) + "\nconsole.log(JSON.stringify(" + json.dumps(cases) + ".map(function (t, i) { return HX.noticeAutoDismissMs(t, i === 4 ? [{}] : []); })));"
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
            f.write(js)
        try:
            r = subprocess.run([*cmd, f.name], capture_output=True, text=True, encoding="utf-8", timeout=20)
        finally:
            os.unlink(f.name)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1]), [4500, 6000, 0, 0, 0])
        # a notice shown on connect is remembered, so the engine watcher does not show it again after it went
        self.assertEqual(src.count("watchEngine.said = st.notice; showEngineNotice(st.notice); }"), 2)
        self.assertIn("if (now.notice) { watchEngine.said = now.notice; showEngineNotice(now.notice); }", src)
