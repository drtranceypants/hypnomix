"""The macOS signing and notarisation scripts, run against stand-ins for Apple's tools. No certificate, Keychain or network."""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

MAC = Path(__file__).resolve().parents[1] / "packaging" / "mac"
ACCEPTED = '{"id": "abc", "status": "Accepted"}'


@unittest.skipUnless(sys.platform == "darwin", "macOS tools")
class WithFakeTools(unittest.TestCase):
    """A folder of fake programs comes first on PATH; each call is written to calls.txt."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        (self.dir / "bin").mkdir()
        self.env = {**os.environ, "PATH": f"{self.dir}/bin:{os.environ['PATH']}", "HYPNOMIX_RETRY_WAIT": "0"}

    def tool(self, name, body):
        program = self.dir / "bin" / name
        program.write_text(f'#!/bin/bash\necho "{name} $*" >> "{self.dir}/calls.txt"\n{body}\n', encoding="utf-8")
        program.chmod(0o755)

    @property
    def calls(self):
        log = self.dir / "calls.txt"
        return log.read_text(encoding="utf-8") if log.exists() else ""


class NotarizeTests(WithFakeTools):
    def notary(self, answer, code=0, staple="true"):
        self.tool("xcrun", f"""case "$1 $2" in
  "notarytool submit") echo '{answer}'; exit {code} ;;
  "notarytool log") echo '{{"issues": [{{"message": "The signature does not include a secure timestamp."}}]}}' ;;
  "stapler staple") {staple} ;;
esac""")
        self.tool("spctl", "exit 0")

    def notarize(self, name, *args):
        (self.dir / name).touch()
        return subprocess.run([str(MAC / "notarize.sh"), str(self.dir / name), *(args or ("--keychain-profile", "p"))], env=self.env, capture_output=True, text=True, encoding="utf-8")

    def test_accepted_disk_image_is_stapled_and_checked(self):
        self.notary(ACCEPTED)
        r = self.notarize("a b.dmg")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("stapler validate", self.calls)
        self.assertIn("spctl --assess", self.calls)

    def test_invalid_fails_with_apples_log_whatever_notarytool_returns(self):
        for code in (0, 1):
            with self.subTest(code):
                self.notary('{"id": "abc", "status": "Invalid"}', code)
                r = self.notarize("a.dmg")
                self.assertEqual(r.returncode, 1)
                self.assertIn("Invalid", r.stderr)
                self.assertIn("secure timestamp", r.stderr)
                self.assertNotIn("stapler", self.calls)

    def test_no_answer_fails(self):
        self.notary("", 69)
        r = self.notarize("a.dmg")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no answer", r.stderr)

    def test_zip_is_not_stapled_and_keeps_its_credentials(self):
        self.notary(ACCEPTED)
        r = self.notarize("kit.zip", "--apple-id", "a", "--team-id", "t", "--password", "secret")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("stapler", self.calls)
        self.assertIn("--apple-id a --team-id t --password secret", self.calls)
        self.assertNotIn("secret", r.stdout + r.stderr)

    def test_stapling_is_tried_again(self):
        self.notary(ACCEPTED, staple=f'[ -f "{self.dir}/second" ] || {{ touch "{self.dir}/second"; exit 65; }}')
        self.assertEqual(self.notarize("a.dmg").returncode, 0)
        self.assertEqual(self.calls.count("stapler staple"), 2)


class BuildScriptTests(WithFakeTools):
    def run_function(self, name, call):
        text = (MAC / "build_dmg.sh").read_text(encoding="utf-8")
        function = re.search(rf"^{name}\(\) \{{\n.*?^\}}", text, re.M | re.S).group(0)
        script = f'set -euo pipefail\nHYPNOMIX_SIGN_ID=-\nres="/nowhere"\n{function}\n{call}\necho went on'
        return subprocess.run(["bash", "-c", script], env=self.env, capture_output=True, text=True, encoding="utf-8")

    def test_a_build_without_plugins_goes_on(self):
        r = self.run_function("plugin_bundles", "plugin_bundles | while IFS= read -r -d '' f; do echo \"$f\"; done")
        self.assertEqual((r.returncode, r.stdout), (0, "went on\n"))

    def test_signing_tries_again_only_for_the_timestamp_server(self):
        self.tool("codesign", f'[ -f "{self.dir}/second" ] && exit 0; touch "{self.dir}/second"; echo "The timestamp service is not available." >&2; exit 1')
        self.assertIn("went on", self.run_function("sign", "sign file").stdout)
        self.assertEqual(self.calls.count("codesign"), 2)

    def test_other_signing_errors_stop_at_once(self):
        self.tool("codesign", 'echo "errSecInternalComponent" >&2; exit 1')
        r = self.run_function("sign", "sign file")
        self.assertEqual(r.returncode, 1)
        self.assertIn("errSecInternalComponent", r.stderr)
        self.assertEqual(self.calls.count("codesign"), 1)


@unittest.skipUnless(sys.platform == "darwin", "macOS tools")
class SecretsTests(unittest.TestCase):
    GOOD = {
        "MACOS_CERT_P12": "MIIKaBcD", "MACOS_CERT_PASSWORD": "pw-not-to-print", "MACOS_SIGN_ID": "Developer ID Application: Example, LLC (ABCDE12345)",
        "APPLE_ID": "person@example.com", "APPLE_TEAM_ID": "ABCDE12345", "APPLE_APP_PASSWORD": "abcd-efgh-ijkl-mnop",
    }

    def check(self, **changes):
        env = {k: v for k, v in os.environ.items() if k not in self.GOOD}
        env.update({k: v for k, v in {**self.GOOD, **changes}.items() if v is not None})
        r = subprocess.run([str(MAC / "check_signing_secrets.sh")], env=env, capture_output=True, text=True, encoding="utf-8")
        for value in self.GOOD.values():
            self.assertNotIn(value, r.stdout + r.stderr, "a secret was printed")
        return r

    def test_all_or_none(self):
        self.assertEqual(self.check().returncode, 0)
        none = self.check(**dict.fromkeys(self.GOOD))
        self.assertEqual(none.returncode, 0)
        self.assertIn("ad hoc", none.stdout)
        for name in self.GOOD:
            with self.subTest(name):
                r = self.check(**{name: None})
                self.assertEqual(r.returncode, 1)
                self.assertIn(name, r.stdout)

    def test_wrong_secrets_stop_the_build(self):
        for changes, text in (
            ({"APPLE_TEAM_ID": "ZZZZZ99999"}, "different teams"),
            ({"MACOS_SIGN_ID": "Apple Development: Someone (ABCDE12345)"}, "must look like"),
            ({"APPLE_APP_PASSWORD": "my real password"}, "app-specific"),
            ({"MACOS_CERT_P12": "/Users/me/cert.p12"}, "base64"),
            ({"APPLE_ID": "someone"}, "email"),
        ):
            with self.subTest(text):
                r = self.check(**changes)
                self.assertEqual(r.returncode, 1)
                self.assertIn(text, r.stdout)


if __name__ == "__main__":
    unittest.main()
