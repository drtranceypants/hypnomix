import base64
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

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


if __name__ == "__main__":
    unittest.main()
