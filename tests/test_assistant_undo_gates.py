"""Assistant fixes: Undo this turn stops at the first change it cannot take back, an engine error is a failure, unknown or
session-discarding tools are asked about in "ask before deleting" mode, approval cards tell the truth about the outcome,
and the CLI children get no tools and cannot read a prompt as an option."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock


class _Engine:
    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail or {}

    def connected(self):
        return True

    def call(self, _m, params, timeout=20.0):
        name = params["name"]
        self.calls.append(name)
        if name in self.fail:
            return {"isError": True, "content": [{"type": "text", "text": self.fail[name]}]}
        return {"structuredContent": {"ok": True}}


def _fresh_turn(chat, tid):
    with chat.LOCK:
        chat.CHAT["turn_id"] = tid
        chat.CHAT["last_turn"] = {"turn_id": "", "changes": [], "user_edited_since": False, "undone": False}


class UndoTests(unittest.TestCase):
    def _run(self, record, engine):
        from hypnomix.app import chat, daw as DW
        with mock.patch.object(DW, "ENGINE", engine), mock.patch.object(chat, "_save", lambda: None):
            _fresh_turn(chat, "t-" + str(id(engine)))
            record(chat)
            res = chat.undo_last_turn()
            return res, chat.CHAT["last_turn"]["changes"]

    def test_import_is_an_engine_undo_step(self):
        from hypnomix.app import daw_assist as DA
        self.assertEqual(DA.undo_info("session_import_audio")[0], "step")

    def test_stops_at_a_change_that_cannot_be_undone(self):
        eng = _Engine()

        def rec(chat):
            chat.record_turn_change("region_move_to_sample", title="Move", undo_kind="step")
            chat.record_turn_change("track_reorder", title="Reorder", undo_kind="none")
        res, changes = self._run(rec, eng)
        self.assertFalse(res["ok"])
        self.assertEqual(eng.calls, [])                       # the older move was NOT undone behind the reorder's back
        self.assertEqual(res["undone_count"], 0)
        self.assertFalse(any(c.get("undone") for c in changes))
        self.assertIn("stopped at track_reorder", res["error"])
        self.assertIn("Edit > Undo", res["error"])

    def test_newer_changes_are_undone_before_the_stop(self):
        eng = _Engine()

        def rec(chat):
            chat.record_turn_change("track_reorder", title="Reorder", undo_kind="none")
            chat.record_turn_change("region_move_to_sample", title="Move", undo_kind="step")
            chat.record_turn_change("session_import_audio", title="Import", undo_kind="step")
        res, changes = self._run(rec, eng)
        self.assertEqual(eng.calls, ["session_undo", "session_undo"])
        self.assertEqual(res["undone_count"], 2)
        self.assertEqual([bool(c.get("undone")) for c in changes], [False, True, True])
        self.assertIn("stopped at track_reorder", res["error"])

    def test_playback_and_harmless_control_steps_are_passed_over(self):
        eng = _Engine()

        def rec(chat):
            chat.record_turn_change("region_move_to_sample", title="Move", undo_kind="step")
            chat.record_turn_change("transport_play", title="Play", undo_kind="play")
            chat.record_turn_change("studio_control:session_save", title="Save", undo_kind="none")
            chat.record_turn_change("studio_control:remix_copy_track", title="Copy track", undo_kind="none")
            chat.record_turn_change("stems_export", title="Export stems", undo_kind="none")
        res, changes = self._run(rec, eng)
        self.assertTrue(res["ok"], res)
        self.assertEqual(eng.calls, ["session_undo"])
        self.assertEqual(res["undone_count"], 1)

    def test_switching_remix_version_still_stops_the_undo(self):
        eng = _Engine()

        def rec(chat):
            chat.record_turn_change("region_move_to_sample", title="Move", undo_kind="step")
            chat.record_turn_change("studio_control:remix_version_switch", title="Switch version", undo_kind="none")
        res, _changes = self._run(rec, eng)
        self.assertFalse(res["ok"])
        self.assertEqual(eng.calls, [])
        self.assertIn("stopped at studio_control:remix_version_switch", res["error"])

    def test_undoing_an_import_says_the_new_tracks_stay(self):
        from hypnomix.app import chat
        eng = _Engine()
        notes = []

        def rec(c):
            c.record_turn_change("session_import_audio", title="Import", undo_kind="step")
        with mock.patch.object(chat, "say", lambda kind, text, **k: notes.append(text)):
            res, _changes = self._run(rec, eng)
        self.assertTrue(res["ok"], res)
        self.assertEqual(eng.calls, ["session_undo"])
        self.assertTrue(any("still there, now empty" in n for n in notes), notes)

    def test_engine_error_result_counts_as_failed(self):
        eng = _Engine(fail={"track_set_pan": "pan is locked"})

        def rec(chat):
            chat.record_turn_change("track_set_mute", title="Mute", undo_kind="back",
                                    undo_call=("track_set_mute", {"id": "1", "value": False}))
            chat.record_turn_change("track_set_pan", title="Pan", undo_kind="back",
                                    undo_call=("track_set_pan", {"id": "1", "position": 0.5}))
        res, changes = self._run(rec, eng)
        self.assertFalse(res["ok"])
        self.assertEqual(res["undone_count"], 0)
        self.assertFalse(changes[1].get("undone"))
        self.assertIn("1 failed: Pan: pan is locked", res["error"])
        self.assertIn("0 changes reverted", res["error"])
        self.assertEqual(eng.calls, ["track_set_pan"])        # stopped: the older mute was not touched

    def test_one_reverted_one_failed_message(self):
        eng = _Engine(fail={"track_set_mute": "mute is locked"})

        def rec(chat):
            chat.record_turn_change("track_set_mute", title="Mute", undo_kind="back",
                                    undo_call=("track_set_mute", {"id": "1", "value": False}))
            chat.record_turn_change("track_set_pan", title="Pan", undo_kind="back",
                                    undo_call=("track_set_pan", {"id": "1", "position": 0.5}))
        res, _ = self._run(rec, eng)
        self.assertEqual(res["undone_count"], 1)
        self.assertIn("1 change reverted, 1 failed: Mute: mute is locked", res["error"])


class GateTests(unittest.TestCase):
    def test_unknown_tool_undo_info_is_none(self):
        from hypnomix.app import daw_assist as DA
        self.assertEqual(DA.undo_info("totally_made_up_tool")[0], "none")

    def test_ask_destructive_mode_asks_for_unknown_and_discarding_tools(self):
        from hypnomix.app import chat
        for t in ("session_open", "session_new", "session_load_snapshot", "remix_paste_track", "audio_set_device",
                  "session_undo", "session_redo", "plugin_add", "plugin_load_preset", "totally_made_up_tool"):
            self.assertTrue(chat.should_ask_daw_approval(t, mode="ask_destructive"), t)
        # the setting says it "still asks before deleting, removing, saving, or exporting": the Studio's own actions too
        for t in ("studio_control:session_open", "studio_control:audio_set_device", "studio_control:lyrics_export",
                  "studio_control:lyrics_save", "studio_control:custom_device_wtscript"):
            self.assertTrue(chat.should_ask_daw_approval(t, mode="ask_destructive"), t)
        self.assertFalse(chat.should_ask_daw_approval("track_set_pan", mode="ask_destructive"))
        self.assertFalse(chat.should_ask_daw_approval("session_open", mode="never_ask"))


def _fake_ask(record):
    def ask(command, args, text=None, what="write", options=None, pid=None, timeout=None, **extra):
        record.append(dict(command=command, text=text, pid=pid, **extra))
        from hypnomix.app import chat
        with chat.LOCK:
            chat.CHAT["items"].append(dict(kind="ask", id=pid, what=what, text=text, **extra))
        return True
    return ask


class CardTests(unittest.TestCase):
    def _studio(self, params, execute_result, autonomy="ask_destructive", act="engine_call_tool"):
        from hypnomix.app import chat, daw_app_tools as DAT
        asked = []
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.object(chat, "CONF", Path(td) / "chat.json"), \
                mock.patch.object(chat, "_save", lambda: None), \
                mock.patch.object(chat, "ask_ok", _fake_ask(asked)), \
                mock.patch.object(DAT, "execute", side_effect=execute_result if isinstance(execute_result, Exception) else None,
                                  return_value=None if isinstance(execute_result, Exception) else execute_result):
            chat.update_settings({"autonomy": autonomy})
            with chat.LOCK:
                chat.CHAT["items"] = []
            _fresh_turn(chat, "t-card")
            out = chat._tool("studio_control", {"action": act, "params": params})
            with chat.LOCK:
                items = [dict(i) for i in chat.CHAT["items"]]
        return out, asked, items

    def test_session_open_asks_through_engine_call_tool_and_run_batch(self):
        ok = {"ok": True, "tool": "session_open", "result": {}, "undo_entries": []}
        _, asked, _ = self._studio({"tool": "session_open", "arguments": {"path": "/x"}}, ok)
        self.assertEqual(len(asked), 1)
        _, asked, _ = self._studio({"steps": [{"tool": "track_set_pan", "arguments": {}},
                                              {"tool": "session_open", "arguments": {}}]},
                                   {"ok": True, "completed": 2, "failed": 0, "results": [], "undo_entries": []},
                                   act="run_batch")
        self.assertEqual(len(asked), 1)

    def test_writing_lyrics_to_a_file_asks_first(self):
        _, asked, _ = self._studio({"folder": "~/Documents", "name": "notes.txt", "text": "gone"}, {"ok": True}, act="lyrics_export")
        self.assertEqual([a["tool"] for a in asked], ["studio_control:lyrics_export"])

    def test_unknown_tool_asks(self):
        _, asked, _ = self._studio({"tool": "totally_made_up_tool", "arguments": {}},
                                   {"ok": True, "undo_entries": []})
        self.assertEqual(len(asked), 1)

    def test_failed_tool_card_is_not_ran(self):
        _, asked, items = self._studio({"tool": "session_open", "arguments": {}}, RuntimeError("no such file"))
        card = next(i for i in items if i["id"] == asked[0]["pid"])
        self.assertEqual(card["answer"], "failed")
        self.assertIn("no such file", card["error"])

    def test_failed_result_dict_card_is_not_ran(self):
        _, asked, items = self._studio({"tool": "session_open", "arguments": {}}, {"ok": False, "error": "nope"})
        card = next(i for i in items if i["id"] == asked[0]["pid"])
        self.assertEqual(card["answer"], "failed")

    def test_ok_card_is_ran(self):
        _, asked, items = self._studio({"tool": "session_open", "arguments": {}},
                                       {"ok": True, "undo_entries": []})
        self.assertEqual(next(i for i in items if i["id"] == asked[0]["pid"])["answer"], "ran")

    def test_batch_card_lists_every_step_and_partial_status(self):
        steps = [{"tool": f"track_set_pan", "arguments": {"id": str(i), "position": 0.5, "note": "x" * 40}}
                 for i in range(23)] + [{"tool": "session_open", "arguments": {}}]
        res = {"ok": False, "completed": 5, "failed": 1, "undo_entries": [],
               "results": [{"index": 5, "tool": "track_set_pan", "ok": False, "error": "bad id"}]}
        _, asked, items = self._studio({"steps": steps}, res, act="run_batch")
        text = asked[0]["text"]
        self.assertTrue(all(f"{i}. track_set_pan" in text for i in range(1, 24)))
        self.assertIn("24. session_open", text)
        card = next(i for i in items if i["id"] == asked[0]["pid"])
        self.assertEqual(card["answer"], "partial")
        self.assertIn("bad id", card["error"])


class CliArgvTests(unittest.TestCase):
    def test_build_argv(self):
        from hypnomix.app import cli_provider as CP
        self.assertEqual(CP.build_argv("claude", "/b/claude", "-hi", "sys"),
                         ["/b/claude", "-p", "--tools", "", "--strict-mcp-config", "--system-prompt", "sys", "--", "-hi"])
        self.assertEqual(CP.build_argv("claude", "/b/claude", "hi", ""),
                         ["/b/claude", "-p", "--tools", "", "--strict-mcp-config", "--", "hi"])
        self.assertEqual(CP.build_argv("gemini", "/b/gemini", "-hi", "sys"), ["/b/gemini", "--prompt=sys\n\n-hi"])
        self.assertEqual(CP.build_argv("codex", "/b/codex", "-hi", "sys"),
                         ["/b/codex", "exec", "--skip-git-repo-check",
                          "-c", f"developer_instructions={CP._CODEX_TOOL_INSTRUCTIONS}", "--", "sys\n\n-hi"])
        self.assertEqual(CP.build_argv("codex", "/b/codex", "-hi", ""),
                         ["/b/codex", "exec", "--skip-git-repo-check", "--", "-hi"])

    def test_stdin_invocation(self):
        from hypnomix.app import cli_provider as CP
        argv, stdin, tmp = CP._stdin_invocation("claude", "/b/claude", "hi", "")
        self.assertEqual(argv, ["/b/claude", "-p", "--tools", "", "--strict-mcp-config"])
        self.assertEqual((stdin, tmp), ("hi", None))
        argv, stdin, tmp = CP._stdin_invocation("claude", "/b/claude", "hi", "sys")
        try:
            self.assertEqual(argv[:6], ["/b/claude", "-p", "--tools", "", "--strict-mcp-config", "--system-prompt-file"])
            self.assertEqual(len(argv), 7)
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)
        self.assertEqual(CP._stdin_invocation("codex", "/b/codex", "hi", "")[0],
                         ["/b/codex", "exec", "--skip-git-repo-check", "-"])
        self.assertEqual(CP._stdin_invocation("gemini", "/b/gemini", "hi", "")[0], ["/b/gemini"])


if __name__ == "__main__":
    unittest.main()
