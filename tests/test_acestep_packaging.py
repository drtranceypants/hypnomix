"""packaging/acestep/fetch_or_build.py: what a finished program goes through on its way into the app (no build, no network),
and the installers: both packaging scripts put it where the app looks, and an installer without a working one fails."""
import hashlib
import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from tests import _timeouts
from tests.test_cross_platform_ci_guardrails import parse_workflows

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "packaging" / "acestep"
SCRIPT = HERE / "fetch_or_build.py"
BASH = shutil.which("bash")
PWSH = shutil.which("pwsh") or shutil.which("powershell")


def block(rel):
    """The part of a packaging script that puts the program into the app, between its >>> and <<< marker lines."""
    text = (ROOT / rel).read_text(encoding="utf-8")
    return text[text.index("# >>> acestep-stage"):text.index("# <<< acestep-stage")]


def load():
    spec = importlib.util.spec_from_file_location("acestep_fetch_or_build", str(SCRIPT))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class FetchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.m = load()

    def zip(self, names):
        z = self.dir / "in.zip"
        with zipfile.ZipFile(str(z), "w") as f:
            for n in names:
                f.writestr(n, b"program " + n.encode())
        return z, hashlib.sha256(z.read_bytes()).hexdigest()

    def run_it(self, *args):
        return subprocess.run([sys.executable, "-B", str(SCRIPT)] + [str(a) for a in args], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=120)

    def test_a_checked_zip_lands_where_the_app_looks(self):
        z, sha = self.zip(["acestep/" + self.m.EXE, "acestep/ggml-base.dll", "acestep/notes.txt", "../../evil.dll"])
        p = self.run_it("--zip", z, "--sha256", sha, "--dest", self.dir / "app")
        self.assertEqual(p.returncode, 0, p.stdout)
        got = sorted(f.name for f in (self.dir / "app" / "acestep").iterdir())
        self.assertEqual(got, sorted([self.m.EXE, "LICENCES.txt", "evil.dll", "ggml-base.dll"]))    # flat, inside the folder
        self.assertFalse((self.dir / "evil.dll").exists())

    def test_a_zip_with_another_hash_or_without_the_program_is_refused(self):
        z, sha = self.zip(["acestep/" + self.m.EXE])
        for args in (["--sha256", "0" * 64], []):
            self.assertNotEqual(self.run_it("--zip", z, "--dest", self.dir / "app", *args).returncode, 0)
        z, sha = self.zip(["readme.txt"])
        self.assertNotEqual(self.run_it("--zip", z, "--sha256", sha, "--dest", self.dir / "app").returncode, 0)
        self.assertFalse((self.dir / "app").exists())

    def test_the_source_is_pinned(self):
        for pin in (self.m.PIN, self.m.GGML_PIN):
            self.assertRegex(pin, r"^[0-9a-f]{40}$")
        self.assertTrue(list(HERE.glob("*.patch")))
        wf = (HERE.parents[1] / ".github" / "workflows" / "acestep-native.yml").read_text(encoding="utf-8")
        self.assertIn("contents: read", wf)
        self.assertNotIn("secrets.", wf)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.built = self.dir / "built"
        self.built.mkdir()

    def run_of(self, job, text):
        steps = [s for s in parse_workflows(self)["installers.yml"]["jobs"][job]["steps"] if text in s.get("run", "")]
        self.assertTrue(steps, "%s: no step runs %s" % (job, text))
        for s in steps:
            self.assertNotIn("continue-on-error", s)
            self.assertNotIn("if", s, "this step may not be left out")
        return steps[0]["run"]

    @unittest.skipUnless(BASH and sys.platform != "win32", "SKIPPED: no bash here, so this test was NOT run")
    def test_the_mac_app_gets_the_program_and_its_licences(self):
        res = self.dir / "Resources" / "bin"
        res.mkdir(parents=True)

        def stage():
            return subprocess.run([BASH, "-c", "set -euo pipefail\n" + block("packaging/mac/build_dmg.sh")
                                   + '\nstage_ace_server_into_app "$1" "$2" || exit 1', "bash", str(self.built), str(res)],
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=_timeouts.scaled(60))
        self.assertIn(b"no ace-server in", stage().stdout)
        (self.built / "ace-server").write_bytes(b"program")
        r = stage()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(b"no LICENCES.txt in", r.stdout)
        (self.built / "LICENCES.txt").write_bytes(b"MIT")
        r = stage()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual((res / "acestep" / "ace-server").read_bytes(), b"program")
        self.assertTrue((res / "acestep" / "ace-server").stat().st_mode & 0o100)
        self.assertEqual((res / "acestep" / "LICENCES.txt").read_bytes(), b"MIT")
        sh = (ROOT / "packaging" / "mac" / "build_dmg.sh").read_text(encoding="utf-8")
        put = sh.index('stage_ace_server_into_app "$ace_dir" "$res/bin"')
        self.assertLess(put, sh.index('echo "-- signing"'))
        self.assertLess(put, sh.index('echo "-- verifying macOS minimum OS'))

    @unittest.skipUnless(PWSH, "SKIPPED: no PowerShell here, so this test was NOT run")
    def test_the_windows_app_gets_the_program_its_dlls_and_licences(self):
        app = self.dir / "Hypnomix"
        (app / "bin").mkdir(parents=True)
        script = self.dir / "stage.ps1"
        script.write_text('param([string]$App, [string]$AceServerDir)\n$ErrorActionPreference = "Stop"\n'
                          + block("packaging/windows/build.ps1"), encoding="utf-8")

        def stage(folder):
            return subprocess.run([PWSH, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-App", str(app),
                                   "-AceServerDir", folder], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  timeout=_timeouts.scaled(60))
        self.assertNotEqual(stage(str(self.built)).returncode, 0)
        for n in ("ace-server.exe", "ggml-base.dll", "LICENCES.txt"):
            (self.built / n).write_bytes(n.encode())
        r = stage(str(self.built))
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(sorted(f.name for f in (app / "bin" / "acestep").iterdir()),
                         ["LICENCES.txt", "ace-server.exe", "ggml-base.dll"])

    def test_every_installer_gets_a_checked_program_and_shows_that_it_works(self):
        jobs = parse_workflows(self)["installers.yml"]["jobs"]
        self.assertEqual(jobs["acestep"]["uses"], "./.github/workflows/acestep-native.yml")
        for job, artifact in (("mac", "ace-server-mac-"), ("windows", "ace-server-windows-x64")):
            self.assertIn("acestep", jobs[job]["needs"])
            self.assertTrue([s for s in jobs[job]["steps"] if "download-artifact" in s.get("uses", "") and s["with"]["name"].startswith(artifact)])
        build = self.run_of("mac", "build_dmg.sh")
        self.assertLess(build.index("--sha256"), build.index("packaging/mac/build_dmg.sh"))
        self.assertIn('--ace-server "build/ace/acestep"', build)
        build = self.run_of("windows", "build.ps1")
        self.assertLess(build.index("--sha256"), build.index("build.ps1 @buildArgs"))
        self.assertIn("AceServerDir", build)
        for job in ("mac", "windows"):
            gate = self.run_of(job, "smoke.py")
            self.assertIn("LICENCES.txt", gate)
            self.assertIn("N.find_program()", gate)

    def test_the_build_workflow_can_be_called_and_never_stops_the_installers(self):
        text = (ROOT / ".github" / "workflows" / "acestep-native.yml").read_text(encoding="utf-8")
        self.assertIn("  workflow_call:\n", text)
        self.assertIn("group: acestep-native-${{ github.workflow }}-${{ github.ref }}", text)


if __name__ == "__main__":
    unittest.main()
