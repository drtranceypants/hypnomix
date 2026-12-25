"""The macOS signing and notarisation scripts, run against stand-ins for Apple's tools. No certificate, Keychain or network."""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

MAC = Path(__file__).resolve().parents[1] / "packaging" / "mac"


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
    LOG = """echo '{"issues": [{"message": "The signature does not include a secure timestamp."}]}'"""

    def notary(self, status, submitted='{"id": "abc", "message": "Successfully uploaded file"}', staple="true"):
        info = """echo '{"id": "abc", "status": "%s"}'""" % status if status else "exit 69"
        self.tool("xcrun", f"""case "$1 $2" in
  "notarytool submit") echo '{submitted}'; [ -n '{submitted}' ] || exit 69 ;;
  "notarytool wait") [ '{status}' = Accepted ] ;;
  "notarytool info") {info} ;;
  "notarytool log") {self.LOG} ;;
  "stapler staple") {staple} ;;
esac""")
        self.tool("spctl", "exit 0")

    def notarize(self, name, *args, **env):
        (self.dir / name).touch()
        return subprocess.run([str(MAC / "notarize.sh"), str(self.dir / name), *(args or ("--keychain-profile", "p"))], env={**self.env, **env}, capture_output=True, text=True, encoding="utf-8")

    def test_accepted_disk_image_is_stapled_and_checked(self):
        self.notary("Accepted")
        r = self.notarize("a b.dmg")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("stapler validate", self.calls)
        self.assertIn("spctl --assess", self.calls)

    def test_rejected_fails_with_apples_log(self):
        for status in ("Invalid", "Rejected"):
            with self.subTest(status):
                self.notary(status)
                r = self.notarize("a.dmg")
                self.assertEqual(r.returncode, 1)
                self.assertIn(status, r.stderr)
                self.assertIn("secure timestamp", r.stderr)
                self.assertNotIn("stapler", self.calls)

    def test_no_submission_fails(self):
        self.notary("Accepted", submitted="")
        r = self.notarize("a.dmg")
        self.assertEqual(r.returncode, 1)
        self.assertIn("did not start", r.stderr)
        self.assertNotIn("notarytool wait", self.calls)

    def test_running_out_of_time_says_how_to_go_on(self):
        for status in ("In Progress", ""):
            with self.subTest(status):
                self.notary(status)
                r = self.notarize("a.dmg")
                self.assertEqual(r.returncode, 1)
                self.assertIn("submission abc", r.stdout)
                self.assertIn("notarytool info abc", r.stderr)
                self.assertIn("do not build again", r.stderr)
                self.assertNotIn("stapler", self.calls)

    def test_an_error_message_is_not_taken_for_an_answer(self):
        # As plutil does it on macOS 15.
        self.tool("plutil", """for last; do :; done
[ -s "$last" ] || { echo "$last: Property List error: Cannot parse a NULL or zero-length data"; exit 1; }
exec /usr/bin/plutil "$@" """)
        self.notary("Accepted", submitted="")
        r = self.notarize("a.dmg")
        self.assertEqual(r.returncode, 1)
        self.assertIn("did not start", r.stderr)
        self.notary("")
        r = self.notarize("a.dmg")
        self.assertEqual(r.returncode, 1)
        self.assertIn("do not build again", r.stderr)

    def test_an_earlier_submission_is_taken_up(self):
        self.notary("Accepted")
        r = self.notarize("a.dmg", HYPNOMIX_NOTARY_SUBMISSION="old-one")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("notarytool submit", self.calls)
        self.assertIn("notarytool info old-one --keychain-profile p", self.calls)
        self.assertIn("stapler staple", self.calls)

    def test_zip_is_not_stapled_and_every_question_gets_the_credentials(self):
        self.notary("Accepted")
        r = self.notarize("kit.zip", "--keychain-profile", "p", "--keychain", "/k")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("stapler", self.calls)
        asked = [c for c in self.calls.splitlines() if "notarytool" in c]
        self.assertEqual(len(asked), 3)
        for call in asked:
            self.assertIn("--keychain-profile p --keychain /k", call)

    def test_stapling_is_tried_again(self):
        self.notary("Accepted", staple=f'[ -f "{self.dir}/second" ] || {{ touch "{self.dir}/second"; exit 65; }}')
        self.assertEqual(self.notarize("a.dmg").returncode, 0)
        self.assertEqual(self.calls.count("stapler staple"), 2)


class SignTests(WithFakeTools):
    def sign(self, file="file"):
        env = {**self.env, "HYPNOMIX_SIGN_ID": "Developer ID Application: Example (ABCDE12345)"}
        return subprocess.run([str(MAC / "codesign_retry.sh"), "--options", "runtime", file], env=env, capture_output=True, text=True, encoding="utf-8")

    def test_it_asks_the_timestamp_server_again(self):
        for said in ("The timestamp service is not available.", "a.so: A timestamp was expected but was not found."):
            with self.subTest(said):
                (self.dir / "second").unlink(missing_ok=True)
                before = self.calls.count("codesign")
                self.tool("codesign", f'[ -f "{self.dir}/second" ] && exit 0; touch "{self.dir}/second"; echo "{said}" >&2; exit 1')
                self.assertEqual(self.sign().returncode, 0)
                self.assertEqual(self.calls.count("codesign") - before, 2)

    def test_it_gives_up_after_five(self):
        self.tool("codesign", 'echo "The timestamp service is not available." >&2; exit 1')
        r = self.sign()
        self.assertEqual(r.returncode, 1)
        self.assertIn("could not sign", r.stderr)
        self.assertEqual(self.calls.count("codesign"), 5)

    def test_other_errors_stop_at_once_whatever_the_file_is_called(self):
        self.tool("codesign", 'for file; do :; done; echo "$file: errSecInternalComponent" >&2; exit 1')
        r = self.sign("/kit/timestamp/libtimestamp.dylib")
        self.assertEqual(r.returncode, 1)
        self.assertIn("errSecInternalComponent", r.stderr)
        self.assertEqual(self.calls.count("codesign"), 1)


class ImportTests(WithFakeTools):
    """import_certificate.sh and save_notary_credentials.sh, with a `security` that only writes down what it was asked."""

    NAME = "Developer ID Application: Example, LLC (ABCDE12345)"
    PASSWORD = 'p w"\\$x'

    def security(self, valid=True, known=True, opens=True):
        line = f'echo "  1) 0123456789 \\"{self.NAME}\\""'
        # a real one lists more after the match: enough to fill the pipe, so a reader that stops early would break it
        self.tool("security", f"""case "$*" in
  -i) cat >> "{self.dir}/typed.txt"; {"true" if opens else "exit 1"} ;;
  "find-identity -v "*) {line if valid else "true"}; yes "     filler" | head -n 20000 ;;
  "find-identity "*) {line if known else "true"} ;;
esac""")
        env = {**self.env, "MACOS_CERT_P12": "MIIKaBcD", "MACOS_CERT_PASSWORD": self.PASSWORD, "MACOS_SIGN_ID": self.NAME}
        return subprocess.run([str(MAC / "import_certificate.sh"), str(self.dir / "my keychain")], env=env, capture_output=True, text=True, encoding="utf-8")

    def test_a_good_certificate_and_its_password_stays_out_of_sight(self):
        r = self.security()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("p w", self.calls + r.stdout + r.stderr)      # calls: what `ps` would show
        self.assertIn(r'-P "p w\"\\$x" ', (self.dir / "typed.txt").read_text(encoding="utf-8"))
        self.assertEqual(self.calls.count("delete-keychain"), 1)      # only an old one, before the start

    def test_each_problem_gets_its_own_words_and_leaves_no_keychain(self):
        for kind, text in (({"valid": False}, "intermediate certificate"), ({"valid": False, "known": False}, "private key is missing"), ({"opens": False}, "MACOS_CERT_PASSWORD")):
            with self.subTest(text):
                (self.dir / "calls.txt").unlink(missing_ok=True)
                r = self.security(**kind)
                self.assertEqual(r.returncode, 1)
                self.assertIn(text, r.stdout)
                self.assertIn("delete-keychain", self.calls.splitlines()[-1])

    def test_security_reads_the_password_as_it_was_written(self):
        """The real `security -i`, asked for a command that does not exist: it names what it understood."""
        quoted = re.search(r"^quoted\(\).*$", (MAC / "import_certificate.sh").read_text(encoding="utf-8"), re.M).group(0)
        r = subprocess.run(["bash", "-c", f"{quoted}\nprintf 'help %s\\n' \"$(quoted \"$P\")\" | /usr/bin/security -i"], env={**self.env, "P": self.PASSWORD}, capture_output=True, text=True, encoding="utf-8")
        self.assertIn(f"no such command: {self.PASSWORD}\n", r.stdout + r.stderr)

    def test_the_notary_password_goes_in_through_standard_input(self):
        self.tool("xcrun", f'cat > "{self.dir}/typed.txt"; if (: < /dev/tty) 2>/dev/null; then echo "it has a terminal" >&2; exit 1; fi')
        env = {**self.env, "APPLE_ID": "person@example.com", "APPLE_TEAM_ID": "ABCDE12345", "APPLE_APP_PASSWORD": "abcd-efgh-ijkl-mnop"}
        r = subprocess.run([str(MAC / "save_notary_credentials.sh"), "p", "/k"], env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("store-credentials p --apple-id person@example.com --team-id ABCDE12345 --keychain /k", self.calls)
        self.assertNotIn("abcd-efgh", self.calls + r.stdout + r.stderr)
        self.assertEqual((self.dir / "typed.txt").read_text(encoding="utf-8"), "abcd-efgh-ijkl-mnop\n")


class WorkflowTests(unittest.TestCase):
    """Both workflows sign on GitHub with the same six secrets, so both need the same care."""

    ROOT = MAC.parents[1]

    def mac_jobs(self):
        for file, names in (("installers.yml", ["mac"]), ("engine-release.yml", ["build-darwin-arm64", "build-darwin-x86_64"])):
            text = (self.ROOT / ".github/workflows" / file).read_text(encoding="utf-8")
            for name in names:
                yield f"{file} {name}", re.search(rf"^  {name}:\n(.*?)(?=^  \S|\Z)", text, re.M | re.S).group(1)

    def test_checked_first_and_cleaned_up_last(self):
        for name, job in self.mac_jobs():
            with self.subTest(name):
                self.assertLess(job.index("check_signing_secrets.sh"), job.index("import_certificate.sh"))
                self.assertIn("timeout-minutes: 180", job)
                last = job.rstrip().split("      - ")[-1]
                self.assertIn("always()", last)
                self.assertIn("security delete-keychain", last)
                self.assertIn("failure()", job)      # what was sent to Apple is kept

    def test_no_password_on_a_command_line(self):
        files = [*MAC.glob("*.sh"), *(self.ROOT / ".github/workflows" / f for f in ("installers.yml", "engine-release.yml"))]
        for file in files:
            with self.subTest(file.name):
                text = file.read_text(encoding="utf-8")
                self.assertNotRegex(text, r'--password "?\$')
                self.assertNotRegex(text, r'-P "?\$')

    def test_every_entitlement_that_asks_people_has_its_sentence(self):
        """Under the hardened runtime macOS ends or refuses an app that asks without saying why."""
        entitlements = (MAC / "entitlements.plist").read_text(encoding="utf-8")
        for key, sentence in (("com.apple.security.automation.apple-events", "NSAppleEventsUsageDescription"), ("com.apple.security.device.audio-input", "NSMicrophoneUsageDescription")):
            self.assertIn(f"<key>{key}</key><true/>", entitlements)
            for script in ("packaging/mac/build_dmg.sh", "macapp/build.sh"):
                with self.subTest(f"{script} {sentence}"):
                    self.assertRegex((self.ROOT / script).read_text(encoding="utf-8"), rf"<key>{sentence}</key><string>[^<]+</string>")


class BuildScriptTests(WithFakeTools):
    def run_function(self, name, call):
        text = (MAC / "build_dmg.sh").read_text(encoding="utf-8")
        function = re.search(rf"^{name}\(\) \{{\n.*?^\}}", text, re.M | re.S).group(0)
        script = f'set -euo pipefail\nres="/nowhere"\n{function}\n{call}\necho went on'
        return subprocess.run(["bash", "-c", script], env=self.env, capture_output=True, text=True, encoding="utf-8")

    def test_a_build_without_plugins_goes_on(self):
        r = self.run_function("plugin_bundles", "plugin_bundles | while IFS= read -r -d '' f; do echo \"$f\"; done")
        self.assertEqual((r.returncode, r.stdout), (0, "went on\n"))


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
