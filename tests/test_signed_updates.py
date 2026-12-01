"""Signed updates: Ed25519 verification of SHA256SUMS.txt, signing tool round-trip, and placeholder guard."""
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import _ed25519, update as UP
from tests import test_update as TU

ROOT = Path(__file__).resolve().parents[1]
SIGN_SCRIPT = ROOT / "tools" / "sign_sums.py"


class Ed25519Vectors(unittest.TestCase):
    """Official RFC 8032 Section 7.1 test vectors for Ed25519."""

    def test_rfc8032_test1_empty_message(self):
        seed = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
        want_pub = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
        want_sig = bytes.fromhex(
            "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
            "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"
        )
        self.assertEqual(_ed25519.public_key(seed), want_pub)
        sig = _ed25519.sign(seed, b"")
        self.assertEqual(sig, want_sig)
        self.assertTrue(_ed25519.verify(want_pub, b"", sig))
        self.assertFalse(_ed25519.verify(want_pub, b"x", sig))

    def test_rfc8032_test2_one_byte_message(self):
        seed = bytes.fromhex("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb")
        want_pub = bytes.fromhex("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c")
        msg = bytes.fromhex("72")
        want_sig = bytes.fromhex(
            "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
            "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"
        )
        self.assertEqual(_ed25519.public_key(seed), want_pub)
        sig = _ed25519.sign(seed, msg)
        self.assertEqual(sig, want_sig)
        self.assertTrue(_ed25519.verify(want_pub, msg, sig))


class SignedUpdateFlow(TU.Base):
    """Good signature installs; tampered sums, missing signature, or wrong key are refused and any download deleted."""

    def test_good_signature_downloads_and_installs(self):
        self.download()
        self.assertEqual(UP.JOB["status"], "ready")
        self.assertTrue(Path(UP.JOB["file"]).is_file())
        self.assertEqual(UP.JOB["sha"], hashlib.sha256(TU.BLOB).hexdigest())
        app = self.r / "Hypnomix.app"
        app.mkdir()
        fake_run = mock.Mock(return_value=mock.Mock(stdout=""))
        with mock.patch.object(UP, "app_root", lambda: app), \
                mock.patch.object(UP.subprocess, "run", fake_run), \
                mock.patch.object(UP.subprocess, "Popen") as popen:
            UP.install()
        self.assertEqual(UP.JOB["status"], "installing")
        popen.assert_called_once()

    def test_missing_signature_is_refused_and_deletes_download(self):
        UP.DIR.mkdir(parents=True, exist_ok=True)
        staged = UP.DIR / f"9.9.9-{TU.NAME}"
        staged.write_bytes(b"old download")
        TU.Feed.release["assets"] = [a for a in TU.Feed.release["assets"] if a["name"] != "SHA256SUMS.txt.sig"]
        self.download()
        self.assertEqual(UP.JOB["status"], "error")
        self.assertIn("unsigned", UP.JOB["error"].lower())
        self.assertFalse(staged.exists())

    def test_tampered_sums_is_refused_and_deletes_download(self):
        UP.DIR.mkdir(parents=True, exist_ok=True)
        staged = UP.DIR / f"9.9.9-{TU.NAME}"
        staged.write_bytes(b"old download")
        good_sig = (_ed25519.sign(TU.TEST_SEED, TU.SUMS_OK.encode()).hex() + "\n").encode()
        TU.Feed.sig = good_sig
        TU.Feed.sums = TU.SUMS_OK + "0" * 64 + "  Other.dmg\n"
        self.download()
        self.assertEqual(UP.JOB["status"], "error")
        self.assertIn("signature", UP.JOB["error"].lower())
        self.assertFalse(staged.exists())

    def test_wrong_key_is_refused_and_deletes_download(self):
        UP.DIR.mkdir(parents=True, exist_ok=True)
        staged = UP.DIR / f"9.9.9-{TU.NAME}"
        staged.write_bytes(b"old download")
        other_seed = os.urandom(32)
        TU.Feed.sig = (_ed25519.sign(other_seed, TU.SUMS_OK.encode()).hex() + "\n").encode()
        self.download()
        self.assertEqual(UP.JOB["status"], "error")
        self.assertIn("signature", UP.JOB["error"].lower())
        self.assertFalse(staged.exists())

    def test_raw_64_byte_signature_is_also_accepted(self):
        TU.Feed.sig = _ed25519.sign(TU.TEST_SEED, TU.SUMS_OK.encode())
        self.download()
        self.assertEqual(UP.JOB["status"], "ready")


class SigningScriptAndPlaceholderGuard(unittest.TestCase):
    """tools/sign_sums.py round-trips with a test key, and the release check fails while the placeholder key is in place."""

    def test_signing_script_round_trip(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            key_path = d / "publisher.key"
            sums_path = d / "SHA256SUMS.txt"
            sums_path.write_text(TU.SUMS_OK, encoding="utf-8")

            r_gen = subprocess.run([sys.executable, str(SIGN_SCRIPT), "--keygen", str(key_path)],
                                   capture_output=True, text=True, encoding="utf-8", check=True)
            pub_hex = r_gen.stdout.strip()
            self.assertEqual(len(pub_hex), 64)

            r_sign = subprocess.run([sys.executable, str(SIGN_SCRIPT), str(sums_path), "--key", str(key_path)],
                                    capture_output=True, text=True, encoding="utf-8", check=True)
            sig_path = Path(r_sign.stdout.strip())
            self.assertTrue(sig_path.is_file())

            r_ver = subprocess.run([sys.executable, str(SIGN_SCRIPT), "--verify", str(sums_path),
                                    "--sig", str(sig_path), "--pubkey", pub_hex],
                                   capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r_ver.returncode, 0, r_ver.stderr)

            # Tampering with SHA256SUMS.txt must fail verification
            sums_path.write_text(TU.SUMS_OK + "tampered\n", encoding="utf-8")
            r_bad = subprocess.run([sys.executable, str(SIGN_SCRIPT), "--verify", str(sums_path),
                                    "--sig", str(sig_path), "--pubkey", pub_hex],
                                   capture_output=True, text=True, encoding="utf-8")
            self.assertNotEqual(r_bad.returncode, 0)

    def test_placeholder_guard_fails_release_check_while_placeholder_is_in_place(self):
        with self.assertRaises(RuntimeError):
            UP.check_release_key(UP.PUBLISHER_KEY_PLACEHOLDER)
        self.assertFalse(UP.verify_sums_signature(b"x", b"\0" * 64, UP.PUBLISHER_KEY_PLACEHOLDER))
        placeholder = UP.PUBLISHER_PUBLIC_KEY.lower() == UP.PUBLISHER_KEY_PLACEHOLDER
        r = subprocess.run([sys.executable, str(SIGN_SCRIPT), "--check-release-key"],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode != 0, placeholder, r.stderr)        # the tool's verdict follows the shipped key
        if placeholder:
            self.assertIn("placeholder", r.stderr.lower())

        # With a real 32-byte key, check_release_key() passes
        real_pub = _ed25519.public_key(os.urandom(32)).hex()
        self.assertEqual(UP.check_release_key(real_pub), bytes.fromhex(real_pub))

    def test_publish_release_publishes_only_a_release_whose_key_is_real_and_whose_sums_verify(self):
        self.assertFalse((ROOT / ".github" / "workflows" / "scan-release.yml").exists())
        yml = (ROOT / ".github" / "workflows" / "publish-release.yml").read_text(encoding="utf-8")
        publish = yml.index("--draft=false")
        self.assertLess(yml.index("sign_sums.py --check-release-key"), publish)    # checked before the draft is published
        self.assertLess(yml.index("--verify signed/SHA256SUMS.txt --sig signed/SHA256SUMS.txt.sig"), publish)
        self.assertIn("ref: refs/tags/${{ inputs.tag }}", yml)                       # the key comes from the tagged source
        for removed in ("clamav", "defender", "virustotal", "security-scan.md"):
            self.assertNotIn(removed, yml.lower())
        inst = (ROOT / ".github" / "workflows" / "installers.yml").read_text(encoding="utf-8")
        for removed in ("scan-release", "clamav", "defender", "virustotal", "security-scan.md"):
            self.assertNotIn(removed, inst.lower())

    @unittest.skipUnless(os.environ.get("HYPNOMIX_RELEASE_CHECK"), "release builds set HYPNOMIX_RELEASE_CHECK=1")
    def test_release_ships_a_real_publisher_key(self):
        UP.check_release_key()                                             # fails a release build while the placeholder is in place


if __name__ == "__main__":
    unittest.main()
