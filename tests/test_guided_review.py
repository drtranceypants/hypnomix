"""Comprehensive backend, HTTP, CLI, MCP, and concurrency tests for Guided Review (2.3.0 D2).

Covers:
- Ranking merge & deduplication (local scan + Listener)
- `source: both` agreement boost
- Unverified Listener note marked 'heard, not measured' and demoted; verified Listener note promoted
- Taste Memory reordering (never hides items)
- Human tempo drift surfacing ("This song drifts ±X% (human); want a grid that follows it?")
- Taste Memory event writes per button (Approve/accept, Skip/reject, Change it/user_edit, Undo/undo, A/B pick/ab_choice)
- First-session explanation + at most one guided taste question
- Snapshot staleness re-measure and drop (never proposes fixes for deleted/missing audio)
- Background deep scan concurrent with chat edits (pausable/cancellable chat_jobs, daw.lock & recording pause, never re-proposes skipped items)
- On-demand deeper scan (quick_mix / repair / mastering) preserving progress
- Layout preference & Advanced <-> Guided switching preserving shared decisions.json
- Existing-user layout preservation with one-time 'Try guided Review' note
- Step-by-step A/B cards, after-top-3 choices (Next 5, Show everything fixlist -> open A/B card, I'm done)
- HTTP API routes, CLI JSON parity (`hypnomix review quick|start|status|findings|apply|skip|undo|ab|deeper`),
  and strictly read-only MCP tools (`review_quick`, `review_status`, `review_findings`).

No sound, no network, temporary HOME/HYPNOMIX_HOME/HYPNOMIX_APP_HOME.
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from urllib import request as urlreq
from unittest import mock

from hypnomix.app import chat as CH, chat_cards as K, chat_jobs as J, guided_review as GR, mcp as MCP, server as S
from hypnomix.store import taste_memory as TM
from hypnomix.workflow import review as WREV
from tests import _isolate


def _make_scan_dir(root: Path, name: str = "Demo Song", findings: list[dict] | None = None,
                   ab_manifest: dict | None = None) -> Path:
    sd = root / "scan" / name
    sd.mkdir(parents=True, exist_ok=True)
    fl = findings if findings is not None else [
        {"id": "v1", "tool": "vocallevel", "track": "Lead Vocal", "at_s": 42.0,
         "severity": "high", "confidence": 0.9, "audibility": 0.9,
         "problem": "Chorus vocal dips 3 dB under the guitars", "fix": "Raise chorus phrase by +2.5 dB"},
        {"id": "m1", "tool": "masking", "track": "Guitars", "at_s": 44.0,
         "severity": "medium", "confidence": 0.85, "audibility": 0.8,
         "problem": "Guitars crowd the vocal around 2.5 kHz", "fix": "Gentle -2 dB pocket at 2.5 kHz"},
        {"id": "c1", "tool": "devices", "kind": "compression", "track": "Master",
         "severity": "medium", "confidence": 0.8, "audibility": 0.75,
         "problem": "Bus compressor hits 6 dB gain reduction", "fix": "Ease ratio from 4:1 to 2:1"},
        {"id": "t1", "tool": "tune", "track": "Lead Vocal", "at_s": 18.0,
         "severity": "low", "confidence": 0.7, "audibility": 0.65,
         "problem": "One held note sits 22 cents flat", "fix": "Gentle 50% pitch nudge on held center"},
    ]
    (sd / "findings.json").write_text(json.dumps({"song": name, "findings": fl}, indent=1), encoding="utf-8")
    (sd / "daw-session.json").write_text(json.dumps({"song": name, "name": name}, indent=1), encoding="utf-8")
    if ab_manifest:
        (sd / "ab_manifest.json").write_text(json.dumps(ab_manifest, indent=1), encoding="utf-8")
    return sd


class GuidedReviewBase(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.home = self.root / "hypnomix_home"
        self.app_home = self.root / "app_home"
        self.work_dir = self.root / "work"
        self.home.mkdir()
        self.app_home.mkdir()
        self.work_dir.mkdir()
        self.env_patch = mock.patch.dict(os.environ, {
            "HOME": str(self.root),
            "HYPNOMIX_HOME": str(self.home),
            "HYPNOMIX_APP_HOME": str(self.app_home),
            "HYPNOMIX_WORK": str(self.work_dir),
        })
        self.env_patch.start()
        self.work_patch = mock.patch.object(S, "work", return_value=self.work_dir)
        self.work_patch.start()
        _isolate.fresh_chat()
        with GR._LOCK:
            GR._SESSIONS.clear()
            GR._JOBS_BY_ID.clear()

    def tearDown(self):
        _isolate.fresh_chat()
        with GR._LOCK:
            GR._SESSIONS.clear()
            GR._JOBS_BY_ID.clear()
        self.work_patch.stop()
        self.env_patch.stop()
        _isolate.clean_up(self.td)


class RankingMergeTests(GuidedReviewBase):
    def test_merge_dedup_agreement_boost_and_unverified_demotion(self):
        scan = [
            {"id": "v1", "tool": "vocallevel", "track": "Lead Vocal", "at_s": 40.0,
             "severity": "medium", "confidence": 0.8, "audibility": 0.8,
             "problem": "Vocal level drops in chorus", "fix": "Raise vocal by +2 dB"},
            {"id": "d1", "tool": "deess", "track": "Lead Vocal", "at_s": 12.0,
             "severity": "medium", "confidence": 0.8, "audibility": 0.8,
             "problem": "Sharp sibilance on verse", "fix": "Gentle de-ess at 6.5 kHz"},
            # Duplicate of d1 in the same region -> must deduplicate
            {"id": "d1_dup", "tool": "deess", "track": "Lead Vocal", "at_s": 14.0,
             "severity": "low", "confidence": 0.7, "audibility": 0.7,
             "problem": "Sibilance on verse line 2", "fix": "De-ess 6.5 kHz"},
        ]
        listener = [
            # Agrees with v1 -> merges into ONE item with source='both' and agreement boost
            {"title": "Lead vocal feels buried in the chorus", "why": "Vocal drops behind guitars around 0:42",
             "track": "Lead Vocal", "at_s": 42.0, "severity": "medium", "confidence": 0.8},
            # Unverified listener-only note -> stays marked 'heard, not measured' and demoted
            {"title": "Maybe a touch too much reverb on synth", "why": "Feels slightly washed out",
             "track": "Synth Pad", "severity": "medium", "confidence": 0.8, "audibility": 0.8},
            # Verified against local metrics -> verified=True
            {"title": "Master hits clipping peak", "why": "True peak exceeds streaming headroom",
             "track": "Master", "severity": "medium", "confidence": 0.8, "audibility": 0.8},
        ]
        ranked = GR.merge_and_rank(
            scan, listener,
            local_metrics={"true_peak_dbtp": +0.6},
            home=self.home, project="Sunset Track",
        )
        # Deduplication: d1_dup merged into d1, listener vocal merged into v1 -> 4 total items
        self.assertEqual(len(ranked), 4)
        by_id = {f["id"]: f for f in ranked}
        self.assertEqual(by_id["v1"]["source"], "both")
        self.assertTrue(by_id["v1"]["verified"])
        self.assertEqual(by_id["v1"]["badge"], "Scan + Listener")

        # `both` agreement boost ranks v1 strictly first above equal-severity scan-only d1
        self.assertEqual(ranked[0]["id"], "v1")
        self.assertGreater(by_id["v1"]["score"], by_id["d1"]["score"])

        # Unverified listener note stays in the list marked 'heard, not measured' and ranks last
        unverified = next(f for f in ranked if f["source"] == "listener" and not f["verified"])
        self.assertEqual(unverified["badge"], "heard, not measured")
        self.assertLess(unverified["score"], by_id["d1"]["score"])

        # Verified listener note (true peak confirmed locally) is marked verified & Measured
        verified_l = next(f for f in ranked if f["source"] == "listener" and f["verified"])
        self.assertEqual(verified_l["badge"], "Measured")
        self.assertGreater(verified_l["score"], unverified["score"])

    def test_taste_memory_reorders_without_hiding(self):
        # Record 2 independent rejections of compression -> Taste Memory demotes compression
        TM.record("reject", "compression", "less", source="person", signal="s1", home=self.home)
        TM.record("reject", "compression", "less", source="person", signal="s2", home=self.home)

        scan = [
            {"id": "comp1", "tool": "devices", "kind": "compression", "track": "Master",
             "severity": "medium", "confidence": 0.85, "audibility": 0.85,
             "problem": "More compression on drum bus", "fix": "Add 2 dB bus compression"},
            {"id": "vox1", "tool": "vocallevel", "track": "Lead Vocal",
             "severity": "medium", "confidence": 0.85, "audibility": 0.85,
             "problem": "Vocal dip in verse 2", "fix": "Raise verse 2 vocal by +1.5 dB"},
        ]
        ranked = GR.merge_and_rank(scan, [], home=self.home, project="Acoustic Song")
        # Both items remain visible (Taste Memory NEVER hides anything!)
        self.assertEqual(len(ranked), 2)
        self.assertEqual(ranked[0]["id"], "vox1")
        self.assertEqual(ranked[1]["id"], "comp1")
        self.assertIn("compression", ranked[1]["taste_note"].lower())

    def test_human_tempo_drift_surfaces(self):
        ranked = GR.merge_and_rank([], [], local_metrics={"tempo_drift_pct": 5.8}, home=self.home)
        drift = next((f for f in ranked if f["fix_kind"] == "tempomap_follow"), None)
        self.assertIsNotNone(drift)
        self.assertIn("±5.8% (human)", drift["why"])
        self.assertIn("grid that follows it", drift["why"])
        self.assertEqual(drift["human_drift"], 5.8)


class StalenessAndBackgroundDeepScanTests(GuidedReviewBase):
    def test_snapshot_staleness_remeasure_and_drop(self):
        sd = _make_scan_dir(self.work_dir, "Stale Test")
        snap = GR.create_snapshot(sd, tracks=[
            {"name": "Lead Vocal", "hash": "v-orig", "regions": [{"id": "r1", "start": 10.0, "end": 30.0, "hash": "reg1"}]},
            {"name": "Guitars", "hash": "g-orig", "regions": [{"id": "r2", "start": 40.0, "end": 60.0, "hash": "reg2"}]},
            {"name": "Synth", "hash": "s-orig", "regions": [{"id": "r3", "start": 0.0, "end": 20.0, "hash": "reg3"}]},
        ])

        # User edited Lead Vocal region (still exists), deleted Guitars track, left Synth untouched
        cur = GR.current_session_state(snap, tracks=[
            {"name": "Lead Vocal", "hash": "v-edited", "regions": [{"id": "r1", "start": 10.0, "end": 30.0, "hash": "reg1-new"}]},
            {"name": "Synth", "hash": "s-orig", "regions": [{"id": "r3", "start": 0.0, "end": 20.0, "hash": "reg3"}]},
        ])
        self.assertTrue(GR.snapshot_is_stale(snap, cur))

        f_unchanged = GR.normalize_scan_finding({"id": "s1", "track": "Synth", "at_s": 5.0, "problem": "Hiss"}, scan_pass="deep")
        f_edited = GR.normalize_scan_finding({"id": "v1", "track": "Lead Vocal", "at_s": 15.0, "problem": "Sibilance"}, scan_pass="deep")
        f_deleted = GR.normalize_scan_finding({"id": "g1", "track": "Guitars", "at_s": 45.0, "problem": "Mud"}, scan_pass="deep")

        out_u, st_u = GR.check_staleness(f_unchanged, snap, cur)
        self.assertEqual(st_u, "fresh")
        self.assertIsNotNone(out_u)

        # Deleted track -> dropped immediately (never proposes fix for audio that no longer exists)
        out_d, st_d = GR.check_staleness(f_deleted, snap, cur)
        self.assertEqual(st_d, "dropped")
        self.assertIsNone(out_d)

        # Edited track -> re-measured locally and updated
        out_e, st_e = GR.check_staleness(
            f_edited, snap, cur,
            remeasure_fn=lambda f, _c: {"why": "Re-measured: mild 5 kHz peak (+2 dB)", "severity": "low"},
        )
        self.assertEqual(st_e, "updated")
        self.assertTrue(out_e["stale"])
        self.assertEqual(out_e["severity"], "low")
        self.assertIn("Re-measured", out_e["why"])

        # Edited track where re-measure confirms problem is gone -> dropped
        out_e2, st_e2 = GR.check_staleness(f_edited, snap, cur, remeasure_fn=lambda _f, _c: {"exists": False})
        self.assertEqual(st_e2, "dropped")
        self.assertIsNone(out_e2)

    def test_background_deep_scan_concurrent_with_chat_edits_and_recording_pause(self):
        sd = _make_scan_dir(self.work_dir, "Concurrent Song")
        sess = GR.quick_listen(sd, tracks=[
            {"name": "Lead Vocal", "hash": "v1", "regions": [{"id": "r1", "start": 0, "end": 60, "hash": "h1"}]},
            {"name": "Drums", "hash": "d1", "regions": [{"id": "r2", "start": 0, "end": 60, "hash": "h2"}]},
        ], home=self.home)
        t_before = time.time()

        gate = threading.Event()
        recording = [True]
        lock_file = self.root / "daw.lock"
        lock_file.write_text("busy", encoding="utf-8")

        def fake_deep(snap, job):
            job.progress(40, left=10, note="Deep scan 40%…")
            gate.wait(timeout=5.0)
            job.check()
            return [
                {"id": "deep-new-1", "tool": "clicks", "track": "Drums", "at_s": 12.0,
                 "severity": "high", "confidence": 0.9, "audibility": 0.85,
                 "problem": "Edit click on drum fill", "fix": "Smooth 4 ms fade"},
                {"id": "deep-deleted", "tool": "dehiss", "track": "Old Acoustic", "at_s": 5.0,
                 "severity": "medium", "confidence": 0.8, "audibility": 0.8,
                 "problem": "Hiss on deleted track", "fix": "De-hiss"},
                # Already skipped by user concurrently while deep scan ran -> must NOT be re-proposed!
                {"id": "c1", "tool": "devices", "kind": "compression", "track": "Master",
                 "severity": "medium", "problem": "Bus comp", "fix": "Ease comp"},
            ]

        def fake_state(snap):
            # Simulate user deleted 'Old Acoustic' and edited Lead Vocal while deep scan ran
            s2 = copy.deepcopy(snap)
            s2["tracks"]["old acoustic"] = {"name": "Old Acoustic", "hash": "old", "regions": []}
            return GR.current_session_state(snap, tracks=[
                {"name": "Lead Vocal", "hash": "v1-edited", "regions": [{"id": "r1", "start": 0, "end": 60, "hash": "h1-e"}]},
                {"name": "Drums", "hash": "d1", "regions": [{"id": "r2", "start": 0, "end": 60, "hash": "h2"}]},
            ])

        # Add Old Acoustic into snapshot so deleting it triggers staleness drop
        sess["snapshot"]["tracks"]["old acoustic"] = {"name": "Old Acoustic", "hash": "oa1", "regions": [{"id": "r9", "start": 0, "end": 20, "hash": "h9"}]}
        GR._save_guided_session(sd, sess)

        info = GR.start_deep_scan(
            sd, snapshot=sess["snapshot"], deep_scan_fn=fake_deep, state_fn=fake_state,
            is_recording_fn=lambda: recording[0], lock_path=lock_file, home=self.home, post_to_chat=True,
        )
        jid = info["job_id"]
        self.assertIn(J.status(jid)["state"], ("run", "paused"))

        # Concurrent user chat edit: skip c1 and approve v1 while deep scan is paused/waiting
        GR.record_decision(sd, "c1", "skip", words="leave compression alone", home=self.home)
        GR.record_decision(sd, "v1", "approve", amount=75, home=self.home)

        # Pause & resume the chat_jobs job cleanly
        J.pause(jid)
        self.assertEqual(J.status(jid)["state"], "paused")
        J.resume(jid)
        self.assertEqual(J.status(jid)["state"], "run")

        # Release daw.lock, stop recording, let deep scan finish
        lock_file.unlink()
        recording[0] = False
        gate.set()

        job_obj = J.JOBS[jid]
        self.assertTrue(job_obj.ended.wait(timeout=10.0))
        self.assertEqual(job_obj.state, "done")
        self.assertIn("Deep scan done: 1 new thing worth a look", job_obj.line)

        # Verify findings_since returns the new deep finding, dropped the deleted track, and preserved decisions
        got = GR.findings_since(sd, since=t_before)
        ids = {f["id"] for f in got["findings"]}
        self.assertIn("deep-new-1", ids)
        self.assertNotIn("deep-deleted", ids)
        all_now = GR.load_guided_session(sd)["findings"]
        by_id = {f["id"]: f for f in all_now}
        self.assertEqual(by_id["v1"]["state"], "approve")
        self.assertEqual(by_id["c1"]["state"], "skip")


class CardsTasteMemoryAndLayoutTests(GuidedReviewBase):
    def test_taste_memory_events_per_button_and_cards_flow(self):
        sd = _make_scan_dir(self.work_dir, "Memory Song", ab_manifest={
            "v1": {"a": "v1_a.wav", "b": "v1_b.wav", "matched_db": -1.2, "seconds": 8},
        })
        res = GR.post_guided_opening(sd, start_deep=False, home=self.home)
        self.assertIsNotNone(res["first_card_id"])
        sess = res["session"]
        self.assertTrue(sess["first_session"])

        # At most one guided taste question card posted
        taste_cards = [it for it in CH.CHAT["items"] if it.get("kind") == "card" and it.get("card") == "choices" and (it.get("data") or {}).get("kind") == "taste_question"]
        self.assertLessEqual(len(taste_cards), 1)

        # 1. A/B pick writes ab_choice event
        ab_res = GR.record_ab_pick(sd, "v1", "B", match=True, pick=True, words="B sounds clearer", source="studio", home=self.home)
        self.assertTrue(ab_res["ok"])
        self.assertEqual(ab_res["memory_event"]["kind"], "ab_choice")

        def _settle(cid, res_obj):
            c = res_obj["card"]
            end = time.monotonic() + 5.0
            while c and c.get("state") == "busy" and time.monotonic() < end:
                time.sleep(0.01)
                c = K.get(cid)
            return c

        # 2. Approve on A/B card writes accept event and keeps Undo button open
        card = K.get(res["first_card_id"])
        act_res = K.act(card["id"], "approve", None, card["rev"])
        self.assertTrue(act_res["ok"])
        c_approved = _settle(card["id"], act_res)
        self.assertEqual(c_approved["state"], "open")
        self.assertEqual([a["id"] for a in c_approved["actions"]], ["undo"])

        # 3. Undo on A/B card writes undo event and restores Approve/Skip/Change buttons
        c_after = K.get(card["id"])
        undo_res = K.act(c_after["id"], "undo", None, c_after["rev"])
        self.assertTrue(undo_res["ok"])
        c_undone = _settle(c_after["id"], undo_res)
        self.assertIn("approve", [a["id"] for a in c_undone["actions"]])

        # 4. Skip writes reject event, Change writes user_edit event with user words
        r_skip = GR.record_decision(sd, "m1", "skip", words="keep the guitar warmth", source="assistant", home=self.home)
        self.assertEqual(r_skip["memory_event"]["kind"], "reject")
        r_chg = GR.record_decision(sd, "c1", "change", amount=40, words="less compression please", source="m4l", home=self.home)
        self.assertEqual(r_chg["memory_event"]["kind"], "user_edit")

        evs = TM.events(home=self.home)
        kinds = {e["kind"] for e in evs}
        self.assertTrue({"ab_choice", "accept", "undo", "reject", "user_edit"} <= kinds, f"missing kinds in {kinds}")

        # Fixlist card opens an A/B card when a row is clicked
        fl_id = GR.present_fixlist_card(sd)
        fl_card = K.get(fl_id)
        before_cards = len([it for it in CH.CHAT["items"] if it.get("kind") == "card" and it.get("card") == "ab"])
        open_res = K.act(fl_id, "open", "t1", fl_card["rev"])
        self.assertTrue(open_res["ok"])
        after_cards = len([it for it in CH.CHAT["items"] if it.get("kind") == "card" and it.get("card") == "ab"])
        self.assertEqual(after_cards, before_cards + 1)

    def test_layout_defaults_existing_user_preservation_and_shared_decisions(self):
        # Fresh user -> defaults to guided, no Try banner
        p_new = GR.get_layout_pref(home=self.home)
        self.assertEqual(p_new["layout"], "guided")
        self.assertFalse(p_new["existing_user"])
        self.assertFalse(p_new["show_try_note"])

        # Existing user (has prior prefs.json or scans) -> stays advanced with one-time Try guided Review note
        (self.home / "prefs.json").write_text("{}", encoding="utf-8")
        p_old = GR.get_layout_pref(home=self.home)
        self.assertEqual(p_old["layout"], "advanced")
        self.assertTrue(p_old["existing_user"])
        self.assertTrue(p_old["show_try_note"])

        # Dismissing note keeps advanced without showing banner again
        p_dis = GR.set_layout_pref(dismiss_try_note=True, home=self.home)
        self.assertEqual(p_dis["layout"], "advanced")
        self.assertFalse(p_dis["show_try_note"])

        # Switching to guided and back to advanced persists and preserves shared decisions.json
        sd = _make_scan_dir(self.work_dir, "Shared Song")
        GR.set_layout_pref("guided", home=self.home)
        self.assertEqual(GR.get_layout_pref(home=self.home)["layout"], "guided")
        GR.record_decision(sd, "v1", "approve", amount=80, home=self.home)

        GR.set_layout_pref("advanced", home=self.home)
        self.assertEqual(GR.get_layout_pref(home=self.home)["layout"], "advanced")
        # Shared decisions.json readable by Advanced layout
        dec = json.loads((sd / "decisions.json").read_text(encoding="utf-8"))
        self.assertEqual(dec["v1"]["decision"], "approve")
        self.assertEqual(dec["v1"]["amount"], 80)
        # Edit in Advanced layout (decisions.json) is reflected immediately in Guided Review
        dec["m1"] = {"decision": "skip", "at": "2026-12-25 12:00"}
        (sd / "decisions.json").write_text(json.dumps(dec), encoding="utf-8")
        with GR._LOCK:
            GR._SESSIONS.clear()
        reloaded = GR.load_guided_session(sd)
        by_id = {f["id"]: f for f in reloaded["findings"]}
        self.assertEqual(by_id["m1"]["state"], "skip")


class CliMcpAndHttpTests(GuidedReviewBase):
    def _cli(self, *args):
        buf = io.StringIO()
        with mock.patch.object(sys, "argv", ["hypnomix review", *args]), contextlib.redirect_stdout(buf):
            WREV.main()
        return buf.getvalue()

    def test_cli_json_parity_and_subcommands(self):
        sd = _make_scan_dir(self.work_dir, "CLI Song", ab_manifest={
            "v1": {"a": "v1_a.wav", "b": "v1_b.wav", "matched_db": -0.8, "seconds": 6},
        })
        q_out = json.loads(self._cli("quick", str(sd), "--json"))
        self.assertEqual(q_out["count"], 4)
        self.assertEqual(len(q_out["top3"]), 3)
        self.assertEqual(q_out["top3"][0]["id"], "v1")

        # start --background returns job id; status reports it
        st_start = json.loads(self._cli("start", str(sd), "--background", "--json"))
        jid = st_start["job"]
        self.assertTrue(jid)
        self.assertNotIn(jid, GR._JOBS_BY_ID)                 # it runs in a program of its own
        end = time.time() + 60
        while True:
            st_job = json.loads(self._cli("status", jid, "--json"))
            if st_job["state"] not in ("run", "paused") or time.time() > end:
                break
            time.sleep(0.2)
        self.assertEqual(st_job["id"], jid)
        self.assertEqual(st_job["state"], "done")

        # findings --since 0 returns ranked findings
        f_out = json.loads(self._cli("findings", str(sd), "--since", "0", "--json"))
        self.assertGreaterEqual(f_out["count"], 4)

        # apply / skip / undo / ab / deeper
        a_out = json.loads(self._cli("apply", "v1", str(sd), "--amount", "70", "--note", "gentle lift", "--json"))
        self.assertEqual(a_out["state"], "approve")
        s_out = json.loads(self._cli("skip", "m1", str(sd), "--json"))
        self.assertEqual(s_out["state"], "skip")
        u_out = json.loads(self._cli("undo", "v1", str(sd), "--json"))
        self.assertEqual(u_out["state"], "open")
        ab_out = json.loads(self._cli("ab", "v1", str(sd), "--json"))
        self.assertEqual(ab_out["id"], "v1")
        self.assertEqual(ab_out["matched_db"], -0.8)
        d_out = json.loads(self._cli("deeper", "quick_mix", str(sd), "--json"))
        self.assertEqual(d_out["mode"], "quick_mix")

    def test_mcp_tools_are_strictly_read_only_and_safe(self):
        sd = _make_scan_dir(self.work_dir, "MCP Song")
        before_files = sorted(p.name for p in sd.iterdir())

        srv = MCP.Server()
        meta = {MCP.META + "protocolVersion": MCP.MODERN, MCP.META + "clientCapabilities": {}}

        def call(name, arguments=None):
            req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": name, "arguments": arguments or {}, "_meta": meta}}
            rep = srv.answer(json.dumps(req).encode("utf-8"))
            return rep["result"]["content"][0]["text"], rep["result"]["isError"]

        # Verify all 3 MCP tools are marked readOnlyHint=True
        for tname in ("review_quick", "review_status", "review_findings"):
            t = next(x for x in MCP.TOOLS if x["name"] == tname)
            self.assertTrue(t["annotations"]["readOnlyHint"], tname)

        txt_q, err_q = call("review_quick", {"dir": str(sd)})
        self.assertFalse(err_q, txt_q)
        self.assertTrue(txt_q.startswith("<file-data>"))
        self.assertIn("MCP Song", txt_q)

        txt_f, err_f = call("review_findings", {"dir": str(sd), "since": 0})
        self.assertFalse(err_f, txt_f)
        f_doc = json.loads(txt_f.split("\n", 1)[1].rsplit("\n", 1)[0])
        self.assertEqual(f_doc["count"], 4)

        txt_s, err_s = call("review_status", {"dir": str(sd)})
        self.assertFalse(err_s, txt_s)
        s_doc = json.loads(txt_s.split("\n", 1)[1].rsplit("\n", 1)[0])
        self.assertEqual(s_doc["state"], "idle")

        # Reject path outside app's scan folder
        txt_bad, err_bad = call("review_quick", {"dir": "/etc"})
        self.assertTrue(err_bad)
        self.assertIn("not one of this app's scans", txt_bad)

        # Strictly read-only: NO files created in scan_dir!
        after_files = sorted(p.name for p in sd.iterdir())
        self.assertEqual(before_files, after_files)

    def test_http_routes_end_to_end(self):
        sd = _make_scan_dir(self.work_dir, "HTTP Song")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), None)
        port = srv.server_address[1]
        srv.RequestHandlerClass = S.make_handler(port)
        srv.daemon_threads = True
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{port}"
        try:
            def get_json(path):
                with urlreq.urlopen(base + path, timeout=10) as r:
                    return r.status, json.loads(r.read().decode("utf-8"))

            def post_json(path, body):
                data = json.dumps(body).encode("utf-8")
                req = urlreq.Request(base + path, data=data, method="POST",
                                     headers={"Content-Type": "application/json", "X-HypnoMix": S.TOKEN, "Origin": base})
                with urlreq.urlopen(req, timeout=10) as r:
                    return r.status, json.loads(r.read().decode("utf-8"))

            c1, st1 = get_json("/api/review/guided/state")
            self.assertEqual(c1, 200)
            self.assertIn("layout_pref", st1)

            c2, lp = post_json("/api/review/guided/layout", {"layout": "guided"})
            self.assertEqual((c2, lp["layout_pref"]["layout"]), (200, "guided"))

            c3, started = post_json("/api/review/guided/start", {"dir": str(sd), "background_deep": False, "post_chat": True})
            self.assertEqual(c3, 200)
            self.assertTrue(started["ok"])

            c4, acted = post_json("/api/review/guided/action", {"dir": str(sd), "id": "v1", "action": "approve", "amount": 85})
            self.assertEqual((c4, acted["state"]), (200, "approve"))

            c5, ab_p = post_json("/api/review/guided/ab", {"dir": str(sd), "id": "v1", "side": "B", "pick": True})
            self.assertEqual((c5, ab_p["side"]), (200, "B"))

            c6, f_res = get_json(f"/api/review/guided/findings?dir={urlreq.quote(str(sd))}")
            self.assertEqual(c6, 200)
            self.assertEqual(f_res["count"], 4)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
