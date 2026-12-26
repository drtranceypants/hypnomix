import base64
import datetime as dt
import inspect
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests import _isolate  # noqa: F401  (keeps the run away from the person's own folders)
from hypnomix.app import _ed25519, remote_support as RS


class TestRemoteSupport(unittest.TestCase):
    def test_sanitize_value_redacts_secrets_and_api_keys(self):
        raw = {
            "audio": {"output_device": "Built-in Output", "sample_rate": 44100},
            "api_key": "super-secret-value",
            "nested": {"auth_token": "tok_123", "note": "AIzaSyDummyKeyValue123456789012345"},
        }
        clean = RS.sanitize_value(raw)
        self.assertEqual(clean["audio"]["output_device"], "Built-in Output")
        self.assertEqual(clean["api_key"], "[redacted]")
        self.assertEqual(clean["nested"]["auth_token"], "[redacted]")
        self.assertEqual(clean["nested"]["note"], "[redacted]")

    def test_the_live_log_hides_what_the_problem_reports_hide(self):
        """A helper sees the log as it runs: no sign-in, e-mail address or account name may be in it."""
        home = str(Path.home())
        log = ["Authorization: Bearer " + "x" * 40, "mail someone@example.org", "GET /x?code=123456",
               "could not read " + str(Path.home() / "Music" / "take 1.wav")]
        clean = RS.sanitize_value({"log": log})["log"]
        for hidden, line in zip(("xxxx", "someone@", "123456", home), clean):
            self.assertNotIn(hidden, line)
        self.assertIn("take 1.wav", clean[-1])                     # the helper still sees which file it was

    def test_a_signed_repair_runs_out_and_can_need_a_newer_app(self):
        """The signature alone would let anybody send an old repair again, long after a release has fixed more."""
        seed = bytes(range(32))
        pub_hex = _ed25519.public_key(seed).hex()

        def verdict(min_version="", **changed):
            bundle = RS.build_signed_hotfix_bundle({"hypnomix/app/x.py": b"A = 1\n"}, summary="s", private_seed_hex=seed.hex(),
                                                   min_version=min_version)
            if changed:
                text = json.dumps({**json.loads(bundle["manifest_json"]), **changed})
                bundle = dict(bundle, manifest_json=text, signature_hex=_ed25519.sign(seed, text.encode("utf-8")).hex())
            ok, err, _ = RS.verify_hotfix_bundle(bundle, public_key_hex=pub_hex)
            return "" if ok else err

        now = dt.datetime.now(dt.timezone.utc)
        self.assertEqual(verdict(), "")
        self.assertEqual(verdict(min_version=RS._update.current()), "")
        self.assertEqual(verdict(created_at=(now - dt.timedelta(days=6)).isoformat()), "")
        self.assertEqual(verdict(created_at=(now + dt.timedelta(hours=2)).isoformat()), "", "a clock that is a bit behind")
        self.assertIn("needs version 99.0", verdict(min_version="99.0"))
        self.assertIn("days old", verdict(created_at=(now - dt.timedelta(days=8)).isoformat()))
        self.assertIn("in the future", verdict(created_at=(now + dt.timedelta(days=30)).isoformat()))
        for odd in ("", "yesterday", None, 5):
            self.assertIn("when it was made", verdict(created_at=odd), odd)

    def test_signed_hotfix_verify_apply_and_revert_roundtrip(self):
        seed = bytes(range(32))
        pub_hex = _ed25519.public_key(seed).hex()

        with tempfile.TemporaryDirectory() as td:
            pkg_root = Path(td) / "hypnomix"
            backup_root = Path(td) / "backups"
            target = pkg_root / "app" / "sample_mod.py"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("VALUE = 1\n", encoding="utf-8")

            bundle = RS.build_signed_hotfix_bundle(
                {"hypnomix/app/sample_mod.py": b"VALUE = 2\n"},
                summary="Fix sample_mod value",
                private_seed_hex=seed.hex(),
            )

            ok, err, parsed = RS.verify_hotfix_bundle(bundle, public_key_hex=pub_hex)
            self.assertTrue(ok, err)
            self.assertEqual(parsed["summary"], "Fix sample_mod value")

            # Tampered payload must be rejected
            tampered = dict(bundle, files={"app/sample_mod.py": base64.b64encode(b"VALUE = 999\n").decode("ascii")})
            ok_t, err_t, _ = RS.verify_hotfix_bundle(tampered, public_key_hex=pub_hex)
            self.assertFalse(ok_t)
            self.assertIn("SHA-256", err_t)

            # Wrong key must be rejected
            wrong_pub = _ed25519.public_key(bytes([9] * 32)).hex()
            ok_w, err_w, _ = RS.verify_hotfix_bundle(bundle, public_key_hex=wrong_pub)
            self.assertFalse(ok_w)
            self.assertIn("signature", err_w.lower())

            # Apply and verify new content + backup
            res = RS.apply_hotfix_bundle(bundle, target_root=pkg_root, backup_root=backup_root, public_key_hex=pub_hex)
            self.assertTrue(res["ok"])
            self.assertEqual(target.read_text(encoding="utf-8"), "VALUE = 2\n")
            self.assertEqual(len(RS.list_hotfix_backups(backup_root)), 1)

            # Revert and verify original content restored
            rev = RS.revert_last_hotfix(target_root=pkg_root, backup_root=backup_root)
            self.assertTrue(rev["ok"])
            self.assertEqual(target.read_text(encoding="utf-8"), "VALUE = 1\n")
            self.assertEqual(len(RS.list_hotfix_backups(backup_root)), 0)

    def test_disallowed_hotfix_paths_rejected(self):
        for bad in ("../outside.py", "/etc/passwd", "app/evil.sh", "app/.hidden.py", "unknown/foo.py"):
            with self.assertRaises(ValueError):
                RS.validate_hotfix_relpath(bad)

    def test_collect_diagnostics_captures_engine_state(self):
        fake_eng = SimpleNamespace(
            dummy=True,
            backend="None (Dummy)",
            _active_output_device="",
            status=lambda: {"state": "running", "mode": "engine", "connected": True, "backend": "None (Dummy)", "log": ["line1", "line2"]},
        )
        diag = RS.collect_diagnostics(engine=fake_eng)
        self.assertEqual(diag["engine"]["backend"], "None (Dummy)")
        self.assertTrue(diag["engine"]["dummy"])
        self.assertEqual(diag["engine"]["log_tail"], ["line1", "line2"])


class TestLiveHelpResumesAtStartup(unittest.TestCase):
    """A 24-hour Live Help session that is still in date streams again as soon as the app starts, not only once the
    Live Help panel is opened."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.home = Path(self._td.name)
        p = mock.patch.object(RS.paths, "HOME", self.home)
        p.start()
        self.addCleanup(p.stop)
        self.session = RS.SupportSession(relay_url="http://127.0.0.1:9")
        q = mock.patch.object(RS, "SESSION", self.session)
        q.start()
        self.addCleanup(q.stop)
        self.started = []
        r = mock.patch.object(RS.SupportSession, "_ensure_streamer", lambda me: self.started.append(me.code))
        r.start()
        self.addCleanup(r.stop)
        from hypnomix.app import daw as DW
        self.DW = DW

    def save(self, **kw):
        d = dict(code="ABC123", display_code="ABC-123", host_token="tok", expires_at=time.time() + 3600, mode="24h")
        d.update(kw)
        (self.home / "support_session.json").write_text(json.dumps(d), encoding="utf-8")

    def resume(self):
        t = self.DW.resume_live_help_in_background()
        self.assertTrue(t.daemon)                      # never keeps the app from quitting
        t.join(5)
        self.assertFalse(t.is_alive())

    def test_a_valid_session_resumes_and_streams_at_once(self):
        self.save()
        self.resume()
        self.assertTrue(self.session.active)
        self.assertEqual(self.session.code, "ABC123")
        self.assertEqual(self.session.mode, "24h")
        self.assertIs(self.session._engine, self.DW.ENGINE)
        self.assertEqual(self.started, ["ABC123"])

    def test_an_expired_session_is_dropped(self):
        self.save(expires_at=time.time() - 10)
        self.resume()
        self.assertFalse(self.session.active)
        self.assertFalse((self.home / "support_session.json").exists())
        self.assertEqual(self.started, [])

    def test_a_cut_off_session_file_never_stops_the_start(self):
        (self.home / "support_session.json").write_text('{"code": "AB', encoding="utf-8")
        self.resume()
        self.assertFalse(self.session.active)
        self.assertEqual(self.started, [])

    def test_no_session_file_is_a_quiet_no(self):
        self.resume()
        self.assertFalse(self.session.active)

    def test_the_resume_is_started_from_the_app_start(self):
        from hypnomix.app import server as S
        self.assertIn("resume_live_help_in_background()", inspect.getsource(S.main))


class TestJobsNeverStayRunning(unittest.TestCase):
    """A step that calls sys.exit ends its job as failed: a job stuck "running" would block every later scan, export
    and apply until the app is restarted."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        p = mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(Path(self._td.name) / "home"),
                                         "HYPNOMIX_APP_HOME": str(Path(self._td.name) / "work")})
        p.start()
        self.addCleanup(p.stop)
        from hypnomix.app import server as S
        self.S = S

    def wait(self):
        for _ in range(200):
            if self.S.JOB["status"] != "running":
                return
            time.sleep(0.02)
        self.fail("the job is still running")

    def test_a_sys_exit_in_a_step_fails_the_job_and_frees_the_slot(self):
        def bye():
            raise SystemExit("cannot go on")
        self.S.run_job("tool", "exits", [("leaving", bye, True), ("never", lambda: self.fail("ran after a failed step"), True)])
        self.wait()
        self.assertEqual(self.S.JOB["status"], "failed")
        self.assertTrue(any("leaving: could not be done" in x for x in self.S.JOB["log"]))
        self.assertTrue(self.S.JOB["reason"])
        self.S.run_job("tool", "next one", [("fine", lambda: None, True)])          # the next job is not refused
        self.wait()
        self.assertEqual(self.S.JOB["status"], "done")

    def test_a_sys_exit_in_an_optional_step_lets_the_job_go_on(self):
        ran = []
        self.S.run_job("tool", "optional exit", [("maybe", lambda: (_ for _ in ()).throw(SystemExit(3)), False),
                                                ("after", lambda: ran.append(1), True)])
        self.wait()
        self.assertEqual(self.S.JOB["status"], "done")
        self.assertEqual(ran, [1])
        self.assertTrue(any("maybe: could not be done (exit code 3)" in x for x in self.S.JOB["log"]))

    def test_a_sys_exit_outside_the_steps_still_ends_the_job(self):
        calls = {"n": 0}
        real = self.S.listing

        def exits_second_time(dirs):
            calls["n"] += 1
            if calls["n"] > 1:
                raise SystemExit(2)
            return real(dirs)
        with mock.patch.object(self.S, "listing", exits_second_time):
            self.S.run_job("tool", "listing exits", [("ok", lambda: None, True)])
            self.wait()
        self.assertEqual(self.S.JOB["status"], "failed")
        self.assertNotIn("proc", self.S.JOB)


class TestAppSavesSurviveBrokenFiles(unittest.TestCase):
    """cards.json, blind.json and ab_live.json that were cut off never break the review page or later saves."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.work = Path(self._td.name) / "work"
        self.work.mkdir()
        p = mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": str(self.work)})
        p.start()
        self.addCleanup(p.stop)
        from hypnomix.app import server as S
        self.S = S
        q = mock.patch.object(S, "cards_file", lambda: self.work / "cards.json")
        q.start()
        self.addCleanup(q.stop)

    def test_a_cut_off_cards_file_is_read_as_empty_and_saved_over(self):
        (self.work / "cards.json").write_text('{"sig": {"chords": [', encoding="utf-8")
        self.assertEqual(self.S.card_load("sig"), {})
        c = self.S.card_save("sig", chords=["C", "G"])
        self.assertEqual(c["chords"], ["C", "G"])
        self.assertEqual(self.S.card_load("sig")["chords"], ["C", "G"])

    def test_a_card_that_is_not_an_object_is_replaced(self):
        (self.work / "cards.json").write_text(json.dumps({"sig": "junk"}), encoding="utf-8")
        self.assertEqual(self.S.card_load("sig"), {})
        self.assertEqual(self.S.card_save("sig", params={"a": 1})["params"], {"a": 1})

    def test_concurrent_card_saves_lose_nothing(self):
        import threading
        ts = [threading.Thread(target=self.S.card_save, args=(f"s{i}",), kwargs=dict(chords=[i])) for i in range(16)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(10)
        saved = json.loads((self.work / "cards.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(saved), sorted(f"s{i}" for i in range(16)))

    def test_a_cut_off_blind_file_starts_a_fresh_list(self):
        d = self.work / "song"
        d.mkdir()
        (d / "blind.json").write_text("[{", encoding="utf-8")
        out = self.S.blind_record(d, {"id": "f1", "chose": "B"})
        self.assertEqual(out, {"n": 1, "b": 1})

    def test_a_cut_off_ab_live_file_means_no_ab(self):
        d = self.work / "song2"
        d.mkdir()
        (d / "ab_live.json").write_text('{"items": ', encoding="utf-8")
        self.assertIsNone(self.S.ab_spec(d))
        self.assertIsNone(self.S.ab_spec(d, "f1"))
        (d / "ab_live.json").write_text(json.dumps({"set": "x.als", "items": {"f1": "junk"}}), encoding="utf-8")
        self.assertIsNone(self.S.ab_spec(d, "f1"))

    def test_command_help_that_hangs_is_given_up_and_not_cached(self):
        import subprocess
        with mock.patch.object(self.S.subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 1)):
            self.assertEqual(self.S.command_help("zz-not-a-command"), "")
        self.assertNotIn("zz-not-a-command", self.S._HELP)


if __name__ == "__main__":
    unittest.main()
