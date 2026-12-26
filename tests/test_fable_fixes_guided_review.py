"""Guided Review does what it says (the second audit of 2.3.0, part D2): one test or more for every finding of that audit.

The first two classes need nothing but Python. RealScanTests runs a real `hypnomix scan` on two seconds of made-up audio and is
skipped where numpy, soundfile or ffmpeg are not there. What the page does is in tests/test_guided_review_browser.py.
No sound, no network, every home folder is a scratch one.
"""
from __future__ import annotations

import contextlib
import importlib.util
import inspect
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock
from urllib import error as urlerr, parse as urlparse, request as urlreq

from hypnomix.app import chat as CH, chat_attachments as ATT, chat_jobs as J, daw as DW, guided_hooks as GH, guided_review as GR
from hypnomix.app import mcp as MCP, server as S, taste_signals as SIG
from hypnomix.core import atomic
from hypnomix.store import taste_memory as TM
from hypnomix.workflow import review as WREV
from tests.test_guided_review import GuidedReviewBase, _make_scan_dir

REPO = Path(__file__).resolve().parents[1]
JS = REPO / "hypnomix" / "app" / "daw" / "js"
CAN_SCAN = all(importlib.util.find_spec(m) for m in ("numpy", "scipy", "soundfile")) and shutil.which("ffmpeg")

NINE = [
    {"id": "f1", "tool": "clicks", "track": "Lead Vox", "at_s": 5.0, "severity": "medium", "problem": "Click at 0:05", "fix": "Repair it"},
    {"id": "f2", "tool": "clicks", "track": "Lead Vox", "at_s": 12.0, "severity": "medium", "problem": "Click at 0:12", "fix": "Repair it"},
    {"id": "f3", "tool": "deess", "track": "Lead Vox", "bar": 9, "severity": "high", "problem": "Harsh S sounds", "fix": "Gentle de-ess"},
    {"id": "f4", "tool": "breaths", "track": "Lead Vox", "bar": 17, "severity": "low", "problem": "Loud breath", "fix": "Turn it down 4 dB"},
    {"id": "f5", "tool": "vocallevel", "track": "Lead Vox", "bars": [40, 42], "severity": "medium", "problem": "Vocal dips", "fix": "Raise it 2 dB"},
    {"id": "f6", "tool": "timing", "track": "Drums", "bar": 3, "severity": "medium", "problem": "Late snare", "fix": "Nudge it 18 ms"},
    {"id": "f7", "tool": "timing", "track": "Drums", "bar": 30, "severity": "medium", "problem": "Late snare", "fix": "Nudge it 22 ms"},
    {"id": "f8", "tool": "qc", "severity": "high", "problem": "True peak over 0 dBTP", "fix": "Lower the ceiling"},
    {"id": "f9", "tool": "sidechain", "severity": "low", "problem": "Kick and bass pump", "fix": "Shorter release"},
]


def until(what, seconds=10.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = what()
        if got:
            return got
        time.sleep(0.02)
    raise AssertionError("it did not happen in time")


def files_of(folder):
    return {str(p.relative_to(folder)): (p.stat().st_mtime_ns, p.stat().st_size) for p in Path(folder).rglob("*") if p.is_file()}


class Base(GuidedReviewBase):
    def cli(self, *args):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["review", *args]), contextlib.redirect_stdout(out):
            WREV.main()
        return out.getvalue()

    def http(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), None)
        srv.RequestHandlerClass = S.make_handler(srv.server_address[1])
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        def ask(path, body=None, headers=None):
            h = {"X-Hypnomix": S.TOKEN, "Content-Type": "application/json", **(headers or {})}
            req = urlreq.Request(base + path, data=None if body is None else json.dumps(body).encode(), headers=h)
            try:
                with urlreq.urlopen(req, timeout=20) as r:
                    raw, code = r.read(), r.status
            except urlerr.HTTPError as e:
                raw, code = e.read(), e.code
            try:
                return code, json.loads(raw)
            except ValueError:
                return code, raw
        return ask

    def job(self, info):
        return GR._JOBS_BY_ID[info["job_id"]]["job"]

    def deep(self, sd, found=(), **kw):
        """A background scan with a made-up scan function, run to its end."""
        kw.setdefault("is_recording_fn", lambda: False)
        info = GR.start_deep_scan(sd, deep_scan_fn=found if callable(found) else lambda snap, job: list(found), post_to_chat=False, **kw)
        GR.wait_for_job(info["job_id"])
        return self.job(info)


class MergeTests(Base):
    """D2-2: two findings are one only when they are the same problem at the same place."""

    def test_all_nine_findings_of_the_audit_survive(self):
        got = GR.merge_and_rank([GR.normalize_scan_finding(f, i) for i, f in enumerate(NINE)], [])
        self.assertEqual({f["id"] for f in got}, {f["id"] for f in NINE})
        sd = _make_scan_dir(self.work_dir, findings=NINE)
        self.assertEqual(len(GR.quick_listen(sd)["findings"]), 9)

    def test_the_same_title_at_two_places_is_two_findings(self):
        def late(i, where):
            return GR.normalize_scan_finding({"id": i, "tool": "timing", "track": "Drums", "where": where, "problem": "Late hit", "severity": "low"})
        self.assertEqual(len(GR.merge_and_rank([late("a", "7.4.10"), late("b", "8.1.95")], [])), 2)

    def test_a_true_double_is_one_and_says_which_it_took_in(self):
        rows = [dict(NINE[0]), dict(NINE[0], id="again", at_s=5.02)]
        got = GR.merge_and_rank([GR.normalize_scan_finding(f, i) for i, f in enumerate(rows)], [])
        self.assertEqual(len(got), 1)
        self.assertEqual([x["id"] for x in got[0]["also"]], ["again"])

    def test_a_deep_scan_adds_a_second_click_and_never_loses_one(self):
        sd = _make_scan_dir(self.work_dir, findings=NINE[:1])
        GR.quick_listen(sd)
        j = self.deep(sd, [NINE[0], NINE[1]])
        self.assertEqual(j.line, "Deep scan done: 1 new thing worth a look")
        self.assertEqual({f["id"] for f in GR.load_guided_session(sd)["findings"]}, {"f1", "f2"})

    def test_a_new_finding_with_a_used_id_keeps_both(self):
        sd = _make_scan_dir(self.work_dir, findings=NINE[:1])
        GR.quick_listen(sd)
        self.deep(sd, [dict(NINE[6], id="f1")])
        self.assertEqual({f["title"] for f in GR.load_guided_session(sd)["findings"]}, {"Click at 0:05", "Drums: Late snare"})


MASK = {"id": "mask-2", "tool": "masking", "track": "Harmony", "applies": "set", "severity": "low", "where": "446 Hz",
        "problem": "fights with 'Lead Vocal' in 315-630 Hz (boxiness)", "fix": "cut 'Harmony' 3 dB at 446 Hz (bell, Q 1.4) on the DAW's own EQ so "
        "'Lead Vocal' owns 315-630 Hz (boxiness): written as one band into a NEW file when you approve it", "edit": {"op": "masking"}}
LATE = {"id": "timing-1", "tool": "timing", "track": "Drums", "applies": "manual", "severity": "high", "problem": "LOW END: beat hit 36 ms late against the grid",
        "fix": "the clip holds other hits too: open it in Tune & Align, or slice it first and move only this hit"}


class WhoMakesTheFixTests(Base):
    """A card never offers what nobody makes: the fixes HypnoDAW can make come first, the others say who does them."""

    def test_fixes_the_app_can_make_come_before_the_ones_done_by_hand(self):
        hand = dict(LATE, id="q1", tool="qc", problem="qc of the mix FAILED release checks", fix="mix.wav: FAIL")
        hiss = dict(LATE, id="rec-2", tool="dehiss", applies="audio", severity="low", problem="steady noise floor", fix="gentle de-hiss")
        sd = _make_scan_dir(self.work_dir, findings=[LATE, hand, MASK, hiss])
        GR.quick_listen(sd)
        by = {f["id"]: f for f in GR.load_guided_session(sd)["findings"]}
        self.assertEqual({k: GR._made_by(f) for k, f in by.items()}, {"timing-1": "tune", "q1": "hand", "mask-2": "song", "rec-2": "file"})
        self.assertEqual({f["id"] for f in GR._card_order(list(by.values()))[:2]}, {"mask-2", "rec-2"})
        _title, data, actions = GR._ab_card_payload(sd, by["timing-1"])
        self.assertEqual((data["made_by"], [a["label"] for a in actions]), ("tune", ["Keep on my list", "Skip", "Run a deeper scan"]))
        self.assertEqual(GR.record_decision(sd, "timing-1", "approve")["result"], "On your list: fix it in Tune & Align")
        self.assertEqual(GR.record_decision(sd, "mask-2", "approve")["result"], "Approved")
        self.assertEqual(GR._waiting(sd, GR.load_guided_session(sd)), 1)

    def test_a_card_speaks_to_a_person(self):
        """The scan's words are also for an assistant: no commands, no file talk, and whose problem it is."""
        harmony = {"id": "h", "tool": "voices", "applies": "audio", "problem": "2 vocal parts sing together",
                   "fix": "suggested (approve with no note): your confirmed spacing (`hypnomix voices --confirm`). Record it: `fix DIR --decide harmony-1=approve`"}
        loud = {"id": "m", "tool": "measure", "applies": "manual", "problem": "the mix is loud", "fix": "`hypnomix master MIX.wav --target -16` when the mix is approved"}
        got = [GR.normalize_scan_finding(x) for x in (MASK, LATE, harmony, loud)]
        self.assertEqual([f["title"] for f in got], ["Harmony fights with 'Lead Vocal' in 315-630 Hz (boxiness)", "Drums: low end, beat hit 36 ms late against the grid",
                                                     "2 vocal parts sing together", "The mix is loud"])
        self.assertEqual(got[0]["why"], "Cut 'Harmony' 3 dB at 446 Hz so 'Lead Vocal' owns 315-630 Hz (boxiness)")
        for f in got:
            self.assertTrue(f["why"])
            self.assertNotRegex(f["why"], "`|--|hypnomix|NEW file")

    def test_what_the_background_scan_found_can_be_put_in_the_song(self):
        """It used to live in the guided list only: approving it wrote a decision about something the scan did not know."""
        sd = _make_scan_dir(self.work_dir, findings=NINE[:1])
        GR.quick_listen(sd)
        old = (sd / "findings.json").stat().st_mtime
        self.deep(sd, [NINE[0], MASK])
        doc = json.loads((sd / "findings.json").read_text(encoding="utf-8"))
        self.assertEqual([f["id"] for f in doc["findings"]], ["f1", "mask-2"])
        self.assertEqual(doc["findings"][1]["edit"], MASK["edit"])
        self.assertAlmostEqual((sd / "findings.json").stat().st_mtime, old, delta=0.05)
        self.assertEqual(GR.record_decision(sd, "mask-2", "approve")["result"], "Approved")
        GR.quick_listen(sd)                                    # and a second look does not list it twice
        self.assertEqual(sorted(f["id"] for f in GR.load_guided_session(sd)["findings"]), ["f1", "mask-2"])


class FolderTests(Base):
    """Only this app's scans, only on request, and every reader sees the same decisions."""

    def outside(self):
        d = self.root / "private"
        d.mkdir()
        (d / "findings.json").write_text(json.dumps({"findings": NINE}), encoding="utf-8")
        return d

    def test_http_cli_and_mcp_refuse_a_folder_that_is_not_a_scan_of_ours(self):
        d, ask = self.outside(), self.http()
        was = files_of(d)
        q = "?dir=" + urlparse.quote(str(d))
        for path in ("state", "findings", "status"):
            code, got = ask(f"/api/review/guided/{path}{q}")
            self.assertEqual((code, got["error"]), (400, "not one of this app's scans"), path)
        self.assertEqual(ask(f"/api/review/guided/ab{q}&id=f1")[0], 400)
        for path, body in (("start", {}), ("deeper", {"mode": "repair"}), ("goals", {"goals": "x"}),
                           ("action", {"id": "f1", "action": "approve"}), ("ab", {"id": "f1", "side": "A"})):
            self.assertEqual(ask(f"/api/review/guided/{path}", {"dir": str(d), **body})[0], 400, path)
        for args in (("quick", str(d)), ("apply", "f1", str(d)), ("start", str(d), "--background"), ("findings", "--dir", str(d))):
            with self.assertRaises(SystemExit) as e:
                self.cli(*args)
            self.assertIn("not one of this app's scans", str(e.exception))
        with self.assertRaises(ValueError):
            GR._resolve_scan_dir(str(self.work_dir / "scan" / ".." / ".." / "private"))
        for tool in ("review_quick", "review_findings"):
            got = self.mcp(tool, {"dir": str(d)})
            self.assertTrue(got["isError"])
            self.assertIn("not one of this app's scans", got["content"][0]["text"])
        self.assertEqual(files_of(d), was)

    def mcp(self, tool, args):
        meta = {MCP.META + "protocolVersion": MCP.MODERN, MCP.META + "clientCapabilities": {}}
        req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args, "_meta": meta}}
        return MCP.Server().answer(json.dumps(req).encode("utf-8"))["result"]

    def test_get_routes_and_mcp_write_nothing(self):
        sd, ask = _make_scan_dir(self.work_dir, findings=NINE), self.http()
        was = files_of(self.work_dir)
        q = "?dir=" + urlparse.quote(str(sd))
        code, got = ask("/api/review/guided/findings" + q)
        self.assertEqual((code, got["count"]), (200, 9))
        self.assertEqual(ask(f"/api/review/guided/ab{q}&id=f1")[0], 200)
        self.assertEqual(ask("/api/review/guided/state" + q)[0], 200)
        self.assertEqual(ask("/api/review/guided/status" + q)[0], 200)
        for tool in ("review_quick", "review_findings"):
            self.assertFalse(self.mcp(tool, {"dir": str(sd)})["isError"])
        self.assertEqual(files_of(self.work_dir), was)
        self.assertEqual(ask("/api/review/guided/start", {"dir": str(sd), "background_deep": False, "post_chat": False})[0], 200)
        self.assertTrue((sd / "guided_review.json").is_file())

    def test_a_folder_that_has_a_commands_name_can_be_reviewed(self):
        was = os.getcwd()
        os.chdir(self.root)
        try:                        # not addCleanup: that comes after tearDown, and Windows deletes no folder somebody is in
            for name in ("quick", "start", "ab"):
                Path(name).mkdir()
                self.assertFalse(WREV._names_a_folder([name]), "an ordinary folder is no scan")
                Path(name, "findings.json").write_text("{}", encoding="utf-8")
                self.assertTrue(WREV._names_a_folder([name]))
                self.assertTrue(WREV._names_a_folder([name, "--serve"]))
                self.assertFalse(WREV._names_a_folder([name, "--json"]))
                self.assertFalse(WREV._names_a_folder([name, str(self.root)]))
        finally:
            os.chdir(was)

    def test_decisions_made_in_advanced_show_at_once(self):
        sd = _make_scan_dir(self.work_dir, findings=NINE)
        GR.quick_listen(sd)
        self.assertEqual(GR._find(GR.load_guided_session(sd), "f3")["state"], "open")
        code, got = self.http()("/api/decide", {"dir": str(sd), "id": "f3", "decision": "skip"})
        self.assertEqual(code, 200, got)
        self.assertEqual(GR._find(GR.load_guided_session(sd), "f3")["state"], "skip")
        self.assertEqual(next(f for f in GR.findings_since(sd)["findings"] if f["id"] == "f3")["state"], "skip")
        atomic.write_json(sd / "decisions.json", {})
        self.assertEqual(GR._find(GR.load_guided_session(sd), "f3")["state"], "open")


class DeepScanStateTests(Base):
    """D2-1 and the background scan: real hooks, real states, one at a time."""

    def song(self, **kw):
        sd = _make_scan_dir(self.work_dir, findings=NINE[:3], **kw)
        GR.quick_listen(sd)
        return sd

    def test_the_real_hooks_are_used_when_a_caller_names_none(self):
        sd = self.song()
        with mock.patch.object(GH, "deep_scan", return_value=GH.Found([NINE[6]])) as scan, \
                mock.patch.object(GH, "is_recording", return_value=False) as rec, \
                mock.patch.object(GH, "tracks_of", return_value=[]) as _tracks:
            code, got = self.http()("/api/review/guided/deeper", {"dir": str(sd), "mode": "repair", "post_chat": False})
            GR.wait_for_job(got["job_id"])
        self.assertEqual(code, 200)
        self.assertEqual(scan.call_args.kwargs["mode"], "repair")
        self.assertTrue(rec.called)
        self.assertIn("f7", {f["id"] for f in GR.load_guided_session(sd)["findings"]})

    def test_nothing_scanned_is_said_and_not_called_done(self):
        sd = self.song()                                       # its findings.json names no song
        info = GR.start_deep_scan(sd, post_to_chat=False, is_recording_fn=lambda: False)
        st = GR.wait_for_job(info["job_id"])
        self.assertEqual(st["line"], "Deep scan: nothing was scanned (this scan does not say which song it was made from)")
        self.assertEqual(GR.load_guided_session(sd)["deep_ran"], [])

    def test_state_after_done_failed_and_cancelled(self):
        sd = self.song()
        self.deep(sd)
        self.assertEqual(GR.load_guided_session(sd)["deep_state"], "done")

        def broken(snap, job):
            raise RuntimeError("no disk")
        self.assertEqual(self.deep(sd, broken).state, "failed")
        s = GR.load_guided_session(sd)
        self.assertEqual(s["deep_state"], "failed")
        self.assertIn("no disk", s["deep_note"])

        def long(snap, job):
            while True:
                job.check()
                time.sleep(0.01)
        info = GR.start_deep_scan(sd, deep_scan_fn=long, is_recording_fn=lambda: False, post_to_chat=False)
        self.assertEqual(GR.load_guided_session(sd)["deep_state"], "run")
        self.job(info)._stop = True
        GR.wait_for_job(info["job_id"])
        self.assertEqual(GR.load_guided_session(sd)["deep_state"], "cancelled")

    def test_a_scan_whose_program_died_is_not_running(self):
        sd = self.song()
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        GH.write_job({"id": "gone1234", "pid": dead.pid, "dir": str(sd), "mode": "deep", "label": "Deep scan", "state": "run", "pct": 40})
        with GR._editing(sd):
            s = GR.load_guided_session(sd)
            s.update(deep_job_id="gone1234", deep_state="run")
            GR._save_guided_session(sd, s)
        self.assertNotEqual(GR.job_status("gone1234")["state"], "run")
        self.assertNotIn(GR.load_guided_session(sd)["deep_state"], ("run", "paused"))
        self.assertFalse(self.deep(sd).state == "run")

    def test_pause_resume_and_cancel_over_http(self):
        sd, ask = self.song(), self.http()

        def long(snap, job):
            for i in range(10_000):
                job.check()
                job.progress(10 + i % 80, note=f"step {i}")
                time.sleep(0.01)
        info = GR.start_deep_scan(sd, deep_scan_fn=long, is_recording_fn=lambda: False)

        def st():
            return ask("/api/review/guided/status?job=" + info["job_id"])[1]
        first = until(lambda: st() if st()["note"].startswith("step") else None)
        self.assertTrue(first["controllable"] and first["pausable"])
        until(lambda: st()["note"] != first["note"])
        for action, state in (("pause", "paused"), ("resume", "run"), ("pause", "paused"), ("resume", "run"), ("cancel", "cancelled")):
            self.assertEqual(ask("/api/chat/job", {"id": info["job_id"], "action": action})[0], 200)
            until(lambda: st()["state"] == state)
        self.assertFalse(st()["controllable"])
        self.assertEqual(GR.load_guided_session(sd)["deep_state"], "cancelled")

    def test_two_clicks_at_once_start_one_scan(self):
        sd, go = self.song(), threading.Event()
        got, runs = [], []

        def scan(snap, job):
            runs.append(1)
            go.wait(10)
            return []

        def click():
            got.append(GR.start_deep_scan(sd, deep_scan_fn=scan, is_recording_fn=lambda: False, post_to_chat=False))
        ts = [threading.Thread(target=click) for _ in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        go.set()
        GR.wait_for_job(got[0]["job_id"])
        self.assertEqual(len({g["job_id"] for g in got}), 1)
        self.assertEqual(sorted(g["already"] for g in got), [False] + [True] * 5)
        self.assertEqual(len(runs), 1)

    def test_two_writers_at_once_lose_nothing(self):
        sd = _make_scan_dir(self.work_dir, findings=NINE)
        GR.quick_listen(sd)
        ts = [threading.Thread(target=GR.record_decision, args=(sd, f["id"], "skip")) for f in NINE]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual({f["id"] for f in GR.load_guided_session(sd)["findings"] if f["state"] == "skip"}, {f["id"] for f in NINE})
        self.assertEqual(set(GR._load_decisions(sd)), {f["id"] for f in NINE})

    def test_it_waits_as_long_as_it_takes(self):
        sd, busy, ran = self.song(), [True], []
        info = GR.start_deep_scan(sd, deep_scan_fn=lambda s, j: ran.append(1) or [], is_recording_fn=lambda: busy[0], post_to_chat=False)
        until(lambda: GR.job_status(info["job_id"])["note"] == "Waiting: you are recording")
        time.sleep(0.4)
        self.assertEqual(ran, [])
        busy[0] = False
        self.assertEqual(GR.wait_for_job(info["job_id"])["state"], "done")
        self.assertEqual(ran, [1])
        src = inspect.getsource(GR._deep_run)
        self.assertNotIn("monotonic", src[:src.index("wait_clear()\n    job.progress(5")], "no deadline after which it scans anyway")

    def test_daw_lock_holds_it_until_let_go_or_forgotten(self):
        lock = self.home / "daw.lock"
        self.assertEqual(GH.lock_path(), lock)
        with mock.patch.dict(os.environ, {"HYPNOMIX_DAW_LOCK": str(self.root / "other.lock")}):
            self.assertEqual(GH.lock_path(), self.root / "other.lock")
        lock.touch()
        self.assertIn("daw.lock", GH.busy_reason(lambda: False, lock))
        old = time.time() - GH.LOCK_FRESH_S - 5
        os.utime(lock, (old, old))
        self.assertEqual(GH.busy_reason(lambda: False, lock), "")

    def test_the_app_itself_keeps_its_priority(self):
        if not hasattr(os, "nice"):
            self.skipTest("POSIX only")
        was, sd = os.nice(0), self.song()
        for _ in range(3):
            self.deep(sd)
        self.assertEqual(os.nice(0), was)
        self.assertNotIn("os.nice", (REPO / "hypnomix/app/guided_review.py").read_text(encoding="utf-8"))

    def test_only_the_program_it_starts_gets_a_low_priority(self):
        if not hasattr(os, "getpriority"):
            self.skipTest("POSIX only")
        was = os.getpriority(os.PRIO_PROCESS, 0)
        p = S.popen_job(["--version"], low=True)
        try:
            pr = os.getpriority(os.PRIO_PROCESS, p.pid)
        except ProcessLookupError:
            pr = 10
        p.communicate(timeout=60)
        self.assertEqual(pr, 10)
        self.assertEqual(os.getpriority(os.PRIO_PROCESS, 0), was)


class SnapshotTests(Base):
    def test_the_bounce_is_copied_in_pieces(self):
        src, sizes = self.root / "mix.wav", []
        src.write_bytes(os.urandom(3 * GH.COPY_CHUNK + 17))
        real = shutil.copyfileobj

        def seen(a, b, length=0):
            sizes.append(length)
            return real(a, b, length)
        with mock.patch.object(GH.shutil, "copyfileobj", seen):
            snap = GR.create_snapshot(_make_scan_dir(self.work_dir), bounce_path=src)
        self.assertEqual(sizes, [GH.COPY_CHUNK])
        self.assertEqual(Path(snap["bounce_path"]).read_bytes(), src.read_bytes())
        self.assertNotIn("read_bytes", inspect.getsource(GR.create_snapshot) + inspect.getsource(GH.copy_in_pieces))

    def test_a_failed_copy_is_said_and_the_live_bounce_is_not_used(self):
        src, sd = self.root / "mix.wav", _make_scan_dir(self.work_dir)
        src.write_bytes(b"RIFF")
        with mock.patch.object(GH, "copy_in_pieces", side_effect=OSError(28, "No space left on device")):
            snap = GR.create_snapshot(sd, bounce_path=src)
        self.assertEqual(snap["bounce_path"], "")
        self.assertEqual(snap["bounce_error"], "the bounce could not be copied (No space left on device)")
        job = mock.Mock(cancelled=False)
        with mock.patch.object(GH, "source_of", return_value={"kind": "file", "path": src, "mix": src, "named": str(src), "groups_done": [],
                                                              "changed": False, "ref": None, "backing": None, "key": ""}), \
                mock.patch.object(GH, "run_scan") as run:
            self.assertEqual(GH.deep_scan(sd, snap, job).why, snap["bounce_error"])
        run.assert_not_called()

    def test_an_edited_track_says_measured_again_only_when_it_was(self):
        before, after = ({"name": "Lead Vox", "hash": h, "regions": [{"start": 0, "end": 60, "hash": h}]} for h in ("a", "b"))
        snap = GR.create_snapshot(_make_scan_dir(self.work_dir), tracks=[before])
        now = GR.current_session_state(snap, tracks=[after])
        f = GR.normalize_scan_finding(NINE[0])
        for fn in (None, lambda _f, _s: None):
            got, status = GR.check_staleness(f, snap, now, remeasure_fn=fn)
            self.assertEqual((status, got["stale_note"]), ("updated", GR.STALE_NOT_CHECKED))
            self.assertNotEqual(got["badge"], "Re-measured")
        got, _ = GR.check_staleness(f, snap, now, remeasure_fn=lambda _f, _s: {"title": "Click at 0:06"})
        self.assertEqual((got["title"], got["badge"], got["stale_note"]), ("Click at 0:06", "Re-measured", "Re-measured after your edit."))
        self.assertEqual(GR.check_staleness(f, snap, now, remeasure_fn=lambda _f, _s: {"exists": False}), (None, "dropped"))
        self.assertNotIn("re-checked locally", (REPO / "hypnomix/app/guided_review.py").read_text(encoding="utf-8"))


class WhoDecidedTests(Base):
    def test_the_command_line_is_an_agent_unless_told(self):
        sd = _make_scan_dir(self.work_dir, findings=NINE)
        self.cli("skip", "f3", str(sd), "--note", "less bass please", "--json")
        self.assertEqual({e["source"] for e in TM.events()}, {"agent"})
        self.cli("skip", "f4", str(sd), "--json")
        self.cli("undo", "f4", str(sd), "--json")
        self.assertEqual(TM.lessons(), [])
        self.cli("skip", "f5", str(sd), "--source", "person", "--json")
        self.assertEqual(TM.events()[-1]["source"], "person")

    def test_a_click_on_the_page_is_the_person(self):
        sd, ask = _make_scan_dir(self.work_dir, findings=NINE), self.http()
        self.assertEqual(ask("/api/review/guided/action", {"dir": str(sd), "id": "f3", "action": "skip"})[0], 200)
        self.assertEqual(TM.events()[-1]["source"], "person")
        self.assertEqual(ask("/api/review/guided/action", {"dir": str(sd), "id": "f4", "action": "skip", "actor": "agent"})[0], 200)
        self.assertEqual(TM.events()[-1]["source"], "agent")

    def test_an_agent_never_teaches_words(self):
        with mock.patch.object(SIG.AM, "learn_words") as words:
            SIG.guided_event("reject", "f1", "eq", words="less bass", actor="agent")
            words.assert_not_called()
            SIG.guided_event("reject", "f1", "eq", words="less bass")
            words.assert_called_once()

    def test_playing_a_side_is_no_choice_and_picking_one_is(self):
        sd, ask = _make_scan_dir(self.work_dir, findings=NINE), self.http()
        ask("/api/review/guided/ab", {"dir": str(sd), "id": "f3", "side": "B"})
        self.assertEqual(TM.events(), [])
        code, got = ask("/api/review/guided/ab", {"dir": str(sd), "id": "f3", "side": "B", "pick": True})
        self.assertEqual(code, 200)
        self.assertEqual([(e["kind"], e["source"]) for e in TM.events()], [("ab_choice", "person")])


class NewOrReturningTests(Base):
    def test_setup_alone_is_a_new_person_and_a_scan_or_prefs_is_not(self):
        (self.home / "setup.json").write_text("{}", encoding="utf-8")
        self.assertEqual(GR.get_layout_pref()["layout"], "guided")
        (self.home / "prefs.toml").write_text("", encoding="utf-8")
        self.assertEqual(GR.get_layout_pref()["layout"], "advanced")
        (self.home / "prefs.toml").unlink()
        _make_scan_dir(self.work_dir)
        self.assertTrue(GR._has_existing_user_footprint())
        self.assertEqual(GR.get_layout_pref()["layout"], "advanced")

    def test_the_first_scan_does_not_make_a_new_person_a_returning_one(self):
        GR.settle_layout()
        _make_scan_dir(self.work_dir)
        self.assertEqual(GR.get_layout_pref()["layout"], "guided")

    def test_the_page_comes_with_its_layout(self):
        _make_scan_dir(self.work_dir)
        code, html = self.http()("/daw/")
        text = html.decode() if isinstance(html, bytes) else str(html)
        self.assertEqual(code, 200)
        self.assertIn('<meta name="hx-review-layout" content="{&quot;layout&quot;: &quot;advanced&quot;', text)
        self.assertLess(text.index("hx-review-layout"), text.index("<body"))


class CardTests(Base):
    def test_ab_addresses_survive_any_folder_name(self):
        sd = _make_scan_dir(self.work_dir, "Salt & Sand #2 100%", findings=NINE, ab_manifest={"f3": {"a": "a & b.wav", "b": "b#.wav", "matched_db": 1.2}})
        (sd / "ab").mkdir()
        for n in ("a & b.wav", "b#.wav"):
            (sd / "ab" / n).write_bytes(b"RIFF" + n.encode())
        ab = GR._find(GR.quick_listen(sd), "f3")["ab"]
        ask = self.http()
        for side, name in (("a_url", "a & b.wav"), ("b_url", "b#.wav")):
            self.assertEqual(urlparse.parse_qs(urlparse.urlsplit(ab[side]).query), {"dir": [str(sd)], "f": [name]})
            self.assertEqual(ask(ab[side]), (200, b"RIFF" + name.encode()))

    def test_level_matched_is_said_only_when_it_was_measured(self):
        sd = _make_scan_dir(self.work_dir, findings=NINE, ab_manifest={"f3": {"a": "a.wav", "b": "b.wav", "matched_db": 1.2}})
        sess = GR.quick_listen(sd)
        with_clips = GR._ab_card_payload(sd, GR._find(sess, "f3"))[1]
        without = GR._ab_card_payload(sd, GR._find(sess, "f1"))[1]
        self.assertTrue(with_clips["clips"] and with_clips["matched"])
        self.assertEqual((without["clips"], without["matched"]), (False, ""))
        with mock.patch.object(S, "ab_gain", return_value=(None, None)):
            self.assertIsNone(GR.ab_info(sd, "f1")["matched_db"])

    def test_the_listener_hears_nothing_without_a_yes(self):
        import wave
        mix, sd = self.root / "mix.wav", _make_scan_dir(self.work_dir, findings=NINE)
        with wave.open(str(mix), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\0" * 8000)
        on = {"configured": True, "label": "Listener", "note": ""}
        with mock.patch.object(GR, "listener_status", return_value=on), mock.patch.object(CH, "listen_tool") as ask:
            GR.quick_listen(sd, bounce_path=mix)
            GR.post_guided_opening(sd, start_deep=False)
            ask.assert_not_called()
            ask.return_value = "The person chose not to send the audio."
            with mock.patch.object(GR, "_cut_excerpt"):
                self.assertEqual(GR.ask_listener(sd), "Not sent: you declined, and the audio stayed on this computer.")
        self.assertEqual({f["source"] for f in GR.load_guided_session(sd)["findings"]}, {"scan"})


class PageSourceTests(unittest.TestCase):
    """The page makes nothing up (what it does instead is tested in a real browser)."""
    def test_no_invented_progress_badges_or_answers(self):
        src = (JS / "guided_review.js").read_text(encoding="utf-8")
        for bad in ("startLocalDeepProgress", "localDeepTimer", "local-deep", "setInterval", "snapshot verified", "Scan + Listener",
                    "Level-matched", "Got it — I will", "pct: 10", "pct: 40", "Quick Listen finished on"):
            self.assertNotIn(bad, src)
        self.assertIn("/api/review/guided/status?job=", src)

    def test_the_docs_claim_only_what_runs(self):
        for name in ("CHANGELOG.md", "README.md", "hypnomix/app/wiki/articles/29-quick-listen.html"):
            text = (REPO / name).read_text(encoding="utf-8")
            for bad in ("immutable snapshot", "immutable <b>snapshot", "bounce/stems copy", "runs the fast local scan", "runs the fast local\n  scan"):
                self.assertNotIn(bad, text, name)


class SeamTests(unittest.TestCase):
    def test_a_backwards_range_is_the_whole_file(self):
        self.assertIsNone(ATT.byte_range("bytes=5-2", 100))
        self.assertEqual(ATT.byte_range("bytes=2-5", 100), (2, 5))

    def test_a_stale_drag_is_not_a_card(self):
        cards, cues = ((JS / n).read_text(encoding="utf-8") for n in ("chat_cards.js", "cues.js"))
        body = cards[cards.index("function readDragPayload(dt)"):][:260]
        self.assertIn("if (!dt || !Array.from(dt.types || []).includes(DRAG_TYPE)) return null;", body)
        drop = cues[cues.index("HX.cueDrop = async function"):][:900]
        self.assertIn("includes('application/x-hypnomix-chat-card')", drop)
        self.assertIn("HX._dragChatCard = null;", drop)


@unittest.skipUnless(CAN_SCAN, "needs numpy, scipy, soundfile and ffmpeg")
class RealScanTests(Base):
    """D2-1 end to end: the scan, the snapshot, the detached program and its state are all real."""

    def scanned(self, src, *flags):
        d = S.scan_slot(src)[0]
        r = subprocess.run([sys.executable, "-m", "hypnomix.cli", "scan", str(src), "--out", str(d), *flags], env=S.cli_env(),
                           cwd=REPO, capture_output=True, text=True, encoding="utf-8", timeout=240)
        self.assertEqual(r.returncode, 0, r.stdout[-800:] + r.stderr[-800:])
        return Path(d)

    def tone(self, path, level=0.4):
        import numpy as np
        import soundfile as sf
        t = np.arange(44100 * 4) / 44100
        x = level * np.sin(2 * np.pi * 110 * t) * (np.sin(2 * np.pi * t) > -0.5)
        sf.write(path, np.clip(np.column_stack([x, x]), -1, 1).astype("float32"), 44100)
        return path

    def test_quick_listen_measures_and_the_detached_scan_is_followed_from_another_program(self):
        mix = self.tone(self.work_dir / "Salt & Sand #2.wav", 1.3)
        sd = self.scanned(mix, "--only", "recordings")
        first = json.loads(self.cli("start", str(sd), "--background", "--json"))
        self.assertNotIn(first["job"], GR._JOBS_BY_ID, "it is a program of its own")
        self.assertNotEqual(GH.read_job(first["job"])["pid"], os.getpid())
        again = json.loads(self.cli("start", str(sd), "--background", "--json"))
        self.assertEqual((again["job"], again["already"]), (first["job"], True))
        env = dict(S.cli_env(), HYPNOMIX_APP_HOME=str(self.work_dir))

        def status():
            r = subprocess.run([sys.executable, "-m", "hypnomix.cli", "review", "status", first["job"], "--json"], env=env, cwd=REPO,
                               capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr[-500:])
            st = json.loads(r.stdout)
            return st if st["state"] not in ("run", "paused") else None
        st = until(status, 240)
        self.assertEqual(st["state"], "done", st)
        sess = GR.load_guided_session(sd)
        self.assertEqual(sess["deep_state"], "done")
        self.assertTrue(sess["deep_ran"])
        self.assertNotIn("recordings", sess["deep_ran"])
        self.assertGreater(sess["metrics"]["true_peak_dbtp"], -0.5)
        self.assertEqual(Path(sess["snapshot"]["bounce_path"]).read_bytes(), mix.read_bytes())
        self.assertNotEqual(Path(sess["snapshot"]["bounce_path"]), mix)
        self.assertFalse((sd / "guided_deep").exists())

    def test_cancel_ends_the_real_scan_and_what_it_started(self):
        song = self.work_dir / "Song"
        song.mkdir()
        for n in ("Bass", "Lead Vox", "Gtr"):
            self.tone(song / f"{n}.wav")
        sd = self.scanned(song, "--only", "recordings")
        GR.quick_listen(sd)
        info = GR.start_deep_scan(sd, mode="repair", post_to_chat=False, is_recording_fn=lambda: False)
        p = until(lambda: next(iter(GH._RUNNING), None), 30)
        self.job(info)._stop = True
        self.assertEqual(GR.wait_for_job(info["job_id"])["state"], "cancelled")
        self.assertIsNotNone(p.wait(20))
        self.assertEqual(GR.load_guided_session(sd)["deep_state"], "cancelled")
        self.assertFalse(list((sd / "guided_deep").glob("*")) if (sd / "guided_deep").exists() else [])


class WorkerAndInputValidationTests(GuidedReviewBase):
    """L1 & L2 from Fable 5.2 verification of D2 fixes: finite numeric HTTP inputs and strict worker CLI checks."""

    def test_non_finite_or_non_scalar_amount_and_since_return_400(self):
        sd = _make_scan_dir(self.work_dir, name="SongL1")
        sess = GR.quick_listen(sd)
        fid = sess["findings"][0]["id"]
        for bad_since in ([1], {"a": 1}, True, "nan", "Infinity", float("inf"), float("-inf")):
            code, body = GR.handle_get("/api/review/guided/findings", {"dir": str(sd), "since": bad_since})
            self.assertEqual(code, 400, (bad_since, code, body))
        for bad_amount in ([1], {"a": 1}, True, "nan", "Infinity", float("inf"), float("-inf")):
            code, body = GR.handle_post("/api/review/guided/action", {"dir": str(sd), "id": fid, "action": "change", "amount": bad_amount})
            self.assertEqual(code, 400, (bad_amount, code, body))

    def test_guided_hooks_cli_refuses_outside_dir_and_bad_args(self):
        outside = self.work_dir / "outside_not_a_scan"
        outside.mkdir()
        sd = _make_scan_dir(self.work_dir, name="SongL2")
        env = dict(os.environ, HOME=str(self.root), HYPNOMIX_HOME=str(self.home),
                   HYPNOMIX_APP_HOME=str(self.work_dir), HYPNOMIX_WORK=str(self.work_dir))
        cases = (
            (["--job", "gr12345678", "--dir", str(outside), "--mode", "deep"], "outside dir"),
            (["--job", "../escape", "--dir", str(sd), "--mode", "deep"], "bad job id"),
            (["--job", "gr12345678", "--dir", str(sd), "--mode", "bogus"], "bad mode"),
        )
        for args, label in cases:
            r = subprocess.run([sys.executable, "-m", "hypnomix.app.guided_hooks", *args],
                               capture_output=True, text=True, encoding="utf-8", env=env, timeout=30)
            self.assertNotEqual(r.returncode, 0, f"{label}: expected failure, got {r.stdout} {r.stderr}")
        self.assertEqual(list(outside.iterdir()), [], "worker must not write inside a non-scan directory")

    def test_rmtree_retry_handles_transient_windows_file_locks(self):
        scratch = self.work_dir / "guided_deep_retry"
        scratch.mkdir()
        (scratch / "locked.tmp").write_text("busy", encoding="utf-8")
        real_rmtree = shutil.rmtree
        calls = {"n": 0}

        def flaky(path, *a, **kw):
            calls["n"] += 1
            if calls["n"] < 3:
                raise PermissionError(13, "file still held by exiting child")
            return real_rmtree(path, *a, **kw)

        with mock.patch.object(GH.shutil, "rmtree", side_effect=flaky):
            GH._rmtree_retry(scratch, attempts=5, delay=0.005)
        self.assertEqual(calls["n"], 3)
        self.assertFalse(scratch.exists())

    def test_run_scan_cancel_waits_for_killed_child_before_cleanup(self):
        events = []

        class FakeProc:
            pid = 999999
            stdout = io.StringIO("")

            def wait(self, timeout=None):
                events.append(("wait", timeout))
                return -15

        class CancelledJob:
            cancelled = True
            _go = None

            def progress(self, *a, **kw):
                pass

            def check(self):
                raise J.Cancelled("stopped")

        with mock.patch.object(S, "popen_job", return_value=FakeProc()), \
                mock.patch.object(S, "kill_tree", side_effect=lambda p: events.append(("kill_tree", p.pid))):
            with self.assertRaises(J.Cancelled):
                GH.run_scan(self.work_dir, ["recordings"], self.work_dir / "tmp_out", CancelledJob())
        self.assertEqual([e[0] for e in events], ["kill_tree", "wait"])


if __name__ == "__main__":
    unittest.main()
