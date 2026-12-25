"""The compiled amp engine (native/hypnoamp) in the installers: its source is here and clean, both native jobs build and test
it, both packaging scripts put it beside the app's code, and an installer without a working one fails.

The last part is the point. Without the library the app falls back to a slower NumPy version and says nothing, so the gate
(native/hypnoamp/check_installed.py, run on every installer by .github/workflows/installers.yml) is tested here against
pretend apps: with the library it passes; without it, with a broken one, or with one that only the person's own folder
has, it ends with exit status 1. On a Mac with a C compiler the same is done with the real library and the real amp module.
"""
import contextlib
import importlib.util
import io
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import _cc, _isolate, _timeouts
from tests.test_cross_platform_ci_guardrails import parse_workflows
from tests.test_repo_rules import home_paths_in, names_in

ROOT = Path(__file__).resolve().parents[1]
AMP = ROOT / "native" / "hypnoamp"
GATE = AMP / "check_installed.py"
BASH = shutil.which("bash")
PWSH = shutil.which("pwsh") or shutil.which("powershell")
SOURCES = ("CMakeLists.txt", "README.md", "check_installed.py", "src/hx_hypnoamp_core.c", "src/hx_hypnoamp_core.h",
           "tests/test_hypnoamp_dsp.c", "tests/test_hypnoamp_exports.c")
MAC_PACKAGE = "Contents/Resources/python/lib/python3.12/site-packages/hypnomix/app"
WIN_PACKAGE = "python/Lib/site-packages/hypnomix/app"

# Stands in for hypnomix/app/daw_amp_modeler.py: looks in the same places in the same order, but "loads" any file that
# does not start with "broken", so the gate can be tested on every system without a compiler
STAND_IN = '''
import os
class Lib:
    def __init__(self, path):
        self._name = path
def _native_library():
    env = os.environ.get("HYPNOMIX_HYPNOAMP_LIB")
    here = os.path.join(os.path.dirname(__file__), "native", "%s")
    for p in [env] if env else [here, os.path.join(os.environ["HYPNOMIX_HOME"], "lib", "%s")]:
        if os.path.isfile(p):
            with open(p, "rb") as f:
                if b"broken" not in f.read():
                    return Lib(p)
def handle(method, path, body):
    assert (method, path, len(body["samples"])) == ("POST", "/api/daw/amp-modeler/preview", 2048)
    return 200, {"engine": "hypnoamp-native" if _native_library() and not %r else "hypnoamp-numpy"}
'''


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def load_gate():
    spec = importlib.util.spec_from_file_location("hypnoamp_check_installed", GATE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def block(rel):
    """The part of a packaging script that stages HypnoAmp, between its >>> and <<< marker lines."""
    text = read(rel)
    return text[text.index("# >>> hypnoamp-stage"):text.index("# <<< hypnoamp-stage")]


def fake_dll(machine=0x8664, tail=b""):
    """The first bytes of a Windows library: enough to say which processor it is for."""
    return b"MZ" + b"\0" * 58 + struct.pack("<I", 64) + b"PE\0\0" + struct.pack("<H", machine) + b"\0" * 32 + tail


class TempCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hx-amp-pack-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)


class VendoredSource(unittest.TestCase):
    def test_every_source_file_is_here_and_nothing_built(self):
        here = {p.relative_to(AMP).as_posix() for p in AMP.rglob("*") if p.is_file()
                and not {"__pycache__", ".DS_Store"} & set(p.relative_to(AMP).parts)
                and not any(part.startswith("build") for part in p.relative_to(AMP).parts[:-1])}      # .gitignore has build*/
        self.assertEqual(here, set(SOURCES), "source only: the workflows build the library")

    def test_no_private_paths_and_no_names_of_products(self):
        for rel in SOURCES:
            with self.subTest(rel):
                text = (AMP / rel).read_text(encoding="utf-8")
                self.assertEqual(home_paths_in(text), [])
                self.assertEqual(names_in(text), set())

    def test_every_file_of_code_says_its_licence(self):
        for rel in SOURCES:
            if not rel.endswith(".md"):
                with self.subTest(rel):
                    self.assertIn("SPDX-License-Identifier: MIT", "\n".join((AMP / rel).read_text(encoding="utf-8").splitlines()[:3]))
        self.assertTrue(read("LICENSE").startswith("MIT License"))

    def test_it_needs_nothing_but_the_c_library(self):
        for rel in ("src/hx_hypnoamp_core.c", "src/hx_hypnoamp_core.h"):
            found = set(re.findall(r'^\s*#\s*include\s*[<"]([^>"]+)', (AMP / rel).read_text(encoding="utf-8"), re.M))
            self.assertLessEqual(found, {"math.h", "stdlib.h", "string.h", "stddef.h", "stdint.h", "intrin.h", "float.h",
                                         "xmmintrin.h", "pmmintrin.h", "arm_neon.h", "immintrin.h", "hx_hypnoamp_core.h"}, rel)

    def test_the_library_and_the_app_speak_the_same_version(self):
        """A library of another version is refused at run time, and the app falls back without a word."""
        header, app = (AMP / "src/hx_hypnoamp_core.h").read_text(encoding="utf-8"), read("hypnomix/app/daw_amp_modeler.py")
        self.assertEqual(re.search(r"#define HX_AMP_ABI_VERSION\s+(\d+)", header).group(1),
                         re.search(r"^NATIVE_ABI\s*=\s*(\d+)", app, re.M).group(1))
        public = set(re.findall(r"^HX_AMP_API .*?\b(hx_\w+)\(", header, re.M))
        used = set(re.findall(r'"(hx_\w+)"', app)) | set(re.findall(r"\blib\.(hx_\w+)", app))
        self.assertGreater(len(used), 10)
        self.assertEqual(used - public, set(), "the app calls functions the library does not export")


class InstallerWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jobs = parse_workflows(cls("run_nothing"))["installers.yml"]["jobs"]

    def run_nothing(self):
        """parse_workflows wants a test case to report to."""

    def steps(self, job, text):
        found = [(i, s) for i, s in enumerate(self.jobs[job]["steps"]) if text in s.get("run", "")]
        self.assertTrue(found, f"{job}: no step runs {text}")
        for _, s in found:
            self.assertNotIn("continue-on-error", s, "a failure here must stop the installer")
            self.assertNotIn("if", s, "this step may not be left out")
        return found

    def index(self, job, action, name):
        return next(i for i, s in enumerate(self.jobs[job]["steps"])
                    if action in s.get("uses", "") and s["with"]["name"].startswith(name))

    def test_the_mac_library_is_built_for_both_processors_tested_and_put_in_the_artifact(self):
        i, step = self.steps("native-mac", "cmake -S native/hypnoamp")[0]
        run = step["run"]
        for want in ("-DCMAKE_BUILD_TYPE=Release", '-DCMAKE_OSX_ARCHITECTURES="arm64;x86_64"', "-DCMAKE_OSX_DEPLOYMENT_TARGET=12.0",
                     "ctest --test-dir build/hypnoamp-mac", "--output-on-failure", "--no-tests=error",
                     "build/native-plugins/lib/libhypnoamp.dylib"):
            self.assertIn(want, run)
        self.assertLess(run.index("ctest"), run.index("cp build/"), "only a tested library goes into the artifact")
        j, check = self.steps("native-mac", "lipo -archs \"$lib\"")[0]
        self.assertIn("check_minos.py --max-minos 12.0", check["run"])
        self.assertIn("for a in arm64 x86_64", check["run"])
        plugins, _ = self.steps("native-mac", "tools/build_native_plugins.sh")[0]          # it empties build/native-plugins
        self.assertLess(plugins, i)
        self.assertLess(i, j)
        self.assertLess(j, self.index("native-mac", "upload-artifact", "native-plugins-mac"))

    def test_the_windows_library_is_built_tested_and_put_in_the_artifact(self):
        i, step = self.steps("native-windows", "cmake -S native/hypnoamp")[0]
        run = step["run"]
        for want in ("cmake --build build/hypnoamp-win --config Release", "ctest --test-dir build/hypnoamp-win -C Release",
                     "--output-on-failure", "--no-tests=error",
                     "Copy-Item build/hypnoamp-win/Release/hypnoamp.dll build/native-plugins/lib/hypnoamp.dll"):
            self.assertIn(want, run)
        # PowerShell goes on after a program fails: each of the three has its own check
        self.assertEqual(len(re.findall(r"^c(?:make|test) .*\n\s*if \(\$LASTEXITCODE\) \{ throw", run, re.M)), 3)
        plugins, _ = self.steps("native-windows", "build_native_plugins.ps1")[0]
        self.assertLess(plugins, i)
        self.assertLess(i, self.index("native-windows", "upload-artifact", "native-plugins-windows"))

    def test_the_checks_of_the_twelve_plugins_are_still_there(self):
        run = "\n".join(s.get("run", "") for s in self.jobs["native-windows"]["steps"])
        self.assertIn("$clap.Count -ne 12 -or $vst3.Count -ne 12", run)
        self.assertIn("clap_load_test.exe @files", run)

    def test_every_mac_installer_goes_through_the_gate(self):
        i, step = self.steps("mac", "check_installed.py")[0]
        run = step["run"]
        gates = [l.strip() for l in run.splitlines() if "check_installed.py" in l]
        self.assertEqual(gates, ['python3 native/hypnoamp/check_installed.py --arch "$ARCH" --static-only "$app"',
                                 'python3 native/hypnoamp/check_installed.py --arch "$ARCH" "$app"'])
        skip = run.index("Crash smoke SKIPPED")
        self.assertLess(run.index(gates[0]), skip, "the files are checked even where the app cannot run")
        self.assertLess(skip, run.index(gates[1]))
        self.assertIn('app="$PWD/packaging/build/mac-$ARCH-$EDITION/dmg/Hypnomix.app"', run)
        self.assertIn("hypnoamp-native", run)
        self.assertNotIn("shell", step, "GitHub's own bash stops at the first failing command")
        self.assertNotIn("set +e", run)
        self.assertLess(self.steps("mac", "packaging/mac/build_dmg.sh")[0][0], i)
        self.assertLess(i, self.index("mac", "upload-artifact", "mac-"))
        matrix = self.jobs["mac"]["strategy"]["matrix"]
        self.assertEqual((sorted(matrix["arch"]), sorted(matrix["edition"])), (["arm64", "x86_64"], ["daw", "standalone"]))

    def test_every_windows_installer_goes_through_the_gate(self):
        i, step = self.steps("windows", "check_installed.py")[0]
        run = step["run"]
        self.assertRegex(run, r'python "\$env:GITHUB_WORKSPACE\\native\\hypnoamp\\check_installed\.py" "\$env:RUNNER_TEMP\\hx"\n'
                              r'\s*if \(\$LASTEXITCODE\) \{ throw ')
        self.assertIn("hypnoamp-native", run)
        self.assertLess(run.index("/VERYSILENT"), run.index("check_installed.py"), "it checks the INSTALLED app")
        self.assertLess(i, self.index("windows", "upload-artifact", "windows-x64-"))
        self.assertEqual(sorted(self.jobs["windows"]["strategy"]["matrix"]["edition"]), ["daw", "standalone"])

    def test_the_gate_asks_for_the_compiled_engine(self):
        gate = GATE.read_text(encoding="utf-8")
        for want in ("m._native_library()", '"/api/daw/amp-modeler/preview"', '"rig_id": "clean-twin"', '!= "hypnoamp-native"'):
            self.assertIn(want, gate)

    def test_the_portability_workflow_builds_it_on_all_three_systems(self):
        job = parse_workflows(self)["cross-platform.yml"]["jobs"]["hypnoamp"]
        systems = " ".join(job["strategy"]["matrix"]["os"])
        for name in ("macos", "windows", "ubuntu"):
            self.assertIn(name, systems)
        run = "\n".join(s.get("run", "") for s in job["steps"])
        self.assertIn("cmake -S native/hypnoamp", run)
        self.assertIn("ctest --test-dir build/hypnoamp -C Release --output-on-failure --no-tests=error", run)


class PackagingScripts(TempCase):
    def test_the_mac_app_gets_it_before_the_slice_check_and_the_signing(self):
        sh = read("packaging/mac/build_dmg.sh")
        self.assertIn('hypnoamp_lib="$native_plugins_dir/lib/libhypnoamp.dylib"', sh)
        self.assertIn('--hypnoamp-lib) hypnoamp_lib=', sh)
        stage = sh.index('stage_hypnoamp_into_app "$hypnoamp_lib" "$res/python/lib" || exit 1')
        self.assertLess(sh.index('"$repo[$EXTRAS]"'), stage, "after hypnomix is installed into the app's Python")
        self.assertLess(stage, sh.index('check_minos.py" --max-minos'))
        self.assertLess(stage, sh.index('echo "-- signing"'))
        # the signing takes every .dylib under Resources except the plug-ins, which are signed as whole bundles
        machos = sh[sh.index("machos() {"):sh.index("plugin_bundles() {")]
        self.assertIn('find "$res" -path "$res/plugins" -prune -o', machos)
        self.assertIn("-name '*.dylib'", machos)

    @_isolate.POSIX_ONLY
    @unittest.skipUnless(BASH, "SKIPPED: no bash here, so this test was NOT run")
    def test_the_mac_script_puts_it_where_the_app_looks(self):
        lib = self.tmp / "libhypnoamp.dylib"
        lib.write_bytes(b"library")
        py_lib = self.tmp / "app with a space" / "lib"

        def stage(source):
            return subprocess.run([BASH, "-c", "set -euo pipefail\n" + block("packaging/mac/build_dmg.sh")
                                   + '\nstage_hypnoamp_into_app "$1" "$2" || exit 1', "bash", str(source), str(py_lib)],
                                  capture_output=True, text=True, encoding="utf-8", timeout=60)
        py_lib.mkdir(parents=True)
        self.assertNotEqual(stage(lib).returncode, 0, "no hypnomix in there")
        pkg = py_lib / "python3.12" / "site-packages" / "hypnomix" / "app"
        pkg.mkdir(parents=True)
        r = stage(lib)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((pkg / "native" / "libhypnoamp.dylib").read_bytes(), b"library")
        r = stage(self.tmp / "none.dylib")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no HypnoAmp library at", r.stdout)

    def test_the_windows_app_gets_it_before_the_installer_is_made(self):
        ps1 = read("packaging/windows/build.ps1")
        stage = block("packaging/windows/build.ps1")
        self.assertIn('"$NativePluginsDir\\lib\\hypnoamp.dll"', stage)
        self.assertIn('"$App\\python\\Lib\\site-packages\\hypnomix\\app"', stage)
        self.assertIn('"$AmpPkg\\native\\hypnoamp.dll"', stage)
        at = ps1.index(stage)
        self.assertLess(ps1.index('"$Repo[$Extras]"'), at)
        self.assertLess(at, ps1.index("-- installer (Inno Setup)"))

    @unittest.skipUnless(PWSH, "SKIPPED: no PowerShell here, so this test was NOT run")
    def test_the_windows_script_puts_it_where_the_app_looks(self):
        app, native = self.tmp / "Hypnomix", self.tmp / "native-plugins"
        (native / "lib").mkdir(parents=True)
        (native / "lib" / "hypnoamp.dll").write_bytes(b"library")
        script = self.tmp / "stage.ps1"
        script.write_text('param([string]$App, [string]$NativePluginsDir)\n$ErrorActionPreference = "Stop"\n'
                          + block("packaging/windows/build.ps1"), encoding="utf-8")

        def stage(folder):
            return subprocess.run([PWSH, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-App", str(app),
                                   "-NativePluginsDir", str(folder)], capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=_timeouts.scaled(60))
        app.mkdir()
        self.assertNotEqual(stage(native).returncode, 0, "no hypnomix in there")
        (app / WIN_PACKAGE).mkdir(parents=True)
        r = stage(self.tmp)                                # a folder without the library: it says so and goes on
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("no HypnoAmp library given", r.stdout)
        self.assertFalse((app / WIN_PACKAGE / "native").exists())
        r = stage(native)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((app / WIN_PACKAGE / "native" / "hypnoamp.dll").read_bytes(), b"library")


class GateCase(TempCase):
    """A pretend app, and a Python that imports hypnomix from it as the app's own Python does."""

    @classmethod
    def setUpClass(cls):
        cls.gate = load_gate()
        cls.venv = Path(tempfile.mkdtemp(prefix="hx-amp-py-")).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.venv, True)
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(cls.venv)], check=True, capture_output=True,
                       timeout=_timeouts.scaled(120))
        cls.python = cls.venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        r = subprocess.run([str(cls.python), "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
                           check=True, capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60))
        cls.pth = Path(r.stdout.strip()) / "app.pth"

    def make_app(self, package, module, *folders):
        app = self.tmp / "Hypnomix"
        pkg = app / package
        pkg.mkdir(parents=True)
        (pkg.parent / "__init__.py").write_text("", encoding="utf-8")
        (pkg / "__init__.py").write_text("", encoding="utf-8")
        (pkg / "daw_amp_modeler.py").write_text(module, encoding="utf-8")
        self.pth.write_text("\n".join([str(pkg.parent.parent), *map(str, folders)]) + "\n", encoding="utf-8")
        return app, pkg / "native"

    def run_gate(self, app, *more, **env):
        """-> (exit status, everything it printed)."""
        out = io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            status = self.gate.main([str(app), "--python", str(self.python), *more])
        return status, out.getvalue()


class GateWithAPretendLibrary(GateCase):
    """Every system: a Windows-style app with a stand-in for the amp module."""

    def app_with(self, data, numpy_only=False):
        name = "hypnoamp.dll"
        app, native = self.make_app(WIN_PACKAGE, STAND_IN % (name, name, numpy_only))
        if data is not None:
            native.mkdir()
            (native / name).write_bytes(data)
        return app

    def test_an_app_with_the_library_passes(self):
        status, out = self.run_gate(self.app_with(fake_dll()))
        self.assertEqual(status, 0, out)
        self.assertIn("engine hypnoamp-native", out)

    def test_an_app_without_the_library_fails(self):
        app = self.app_with(None)
        for more in ((), ("--static-only",)):
            status, out = self.run_gate(app, *more)
            self.assertEqual(status, 1, out)
            self.assertIn("HYPNOAMP GATE FAILED: hypnoamp.dll is missing from the app", out)

    def test_the_command_itself_ends_with_a_nonzero_status(self):
        """As the workflow runs it: another process, and only its exit status and its output count."""
        app = self.app_with(None)
        env = dict(os.environ, GITHUB_ACTIONS="true")
        cmd = [sys.executable, str(GATE), str(app), "--python", str(self.python)]
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env, timeout=_timeouts.scaled(60))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("is missing from the app", r.stderr)
        self.assertIn("::error title=HypnoAmp gate::", r.stdout)
        native = app / WIN_PACKAGE / "native"
        native.mkdir()
        (native / "hypnoamp.dll").write_bytes(fake_dll())
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env, timeout=_timeouts.scaled(60))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_library_that_does_not_load_fails(self):
        status, out = self.run_gate(self.app_with(fake_dll(tail=b"broken")))
        self.assertEqual(status, 1, out)
        self.assertIn("found no usable library", out)

    def test_a_library_of_the_persons_own_does_not_count(self):
        own = self.tmp / "own"
        (own / "lib").mkdir(parents=True)
        (own / "lib" / "hypnoamp.dll").write_bytes(fake_dll())
        status, out = self.run_gate(self.app_with(fake_dll(tail=b"broken")), HYPNOMIX_HOME=str(own),
                                    HYPNOMIX_HYPNOAMP_LIB=str(own / "lib" / "hypnoamp.dll"))
        self.assertEqual(status, 1, out)
        self.assertIn("found no usable library", out)

    def test_a_preview_from_the_fallback_fails(self):
        status, out = self.run_gate(self.app_with(fake_dll(), numpy_only=True))
        self.assertEqual(status, 1, out)
        self.assertIn("hypnoamp-numpy", out)

    def test_a_library_for_another_processor_fails(self):
        for data, why in ((fake_dll(machine=0x14C), "another processor"), (fake_dll(machine=0xAA64), "another processor"),
                          (b"not a library", "not a Windows library"), (b"", "not a Windows library"),
                          (fake_dll()[:66], "not a Windows library")):
            with self.subTest(why):
                app = self.app_with(data)
                status, out = self.run_gate(app, "--static-only")
                self.assertEqual(status, 1, out)
                self.assertIn(why, out)
                shutil.rmtree(app)

    def test_a_mac_app_without_the_library_fails_on_every_system(self):
        app, _ = self.make_app(MAC_PACKAGE, "")
        status, out = self.run_gate(app, "--static-only", "--arch", "x86_64")
        self.assertEqual(status, 1, out)
        self.assertIn("libhypnoamp.dylib is missing from the app", out)

    def test_a_folder_that_is_no_app_fails(self):
        status, out = self.run_gate(self.tmp, "--static-only")
        self.assertEqual(status, 1, out)
        self.assertIn("expected one hypnomix/app folder", out)

    def test_it_finds_the_apps_own_python(self):
        mac, win = self.tmp / "Hypnomix.app", self.tmp / "hx"
        (mac / "Contents").mkdir(parents=True)
        win.mkdir()
        self.assertEqual(self.gate.app_python(mac), mac / "Contents/Resources/python/bin/python3")
        self.assertEqual(self.gate.app_python(win), win / "python/python.exe")


@unittest.skipUnless(sys.platform == "darwin" and _cc.compiler(), "SKIPPED: not a Mac with a C compiler, so this test was NOT run")
class GateWithTheRealLibrary(GateCase):
    """The real library, the real amp module, the Mac tools."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.built = {}
        for name, archs in (("universal", ("arm64", "x86_64")), ("thin", ("arm64",))):
            out = cls.venv / f"{name}.dylib"
            subprocess.run([_cc.compiler(), "-O2", "-std=c11", "-shared", "-mmacosx-version-min=12.0", *[a for x in archs for a in ("-arch", x)],
                            str(AMP / "src" / "hx_hypnoamp_core.c"), "-o", str(out), "-lm"], check=True, capture_output=True,
                           timeout=_timeouts.scaled(120))
            cls.built[name] = out

    def app_with(self, name, sign=True):
        import numpy
        app, native = self.make_app(MAC_PACKAGE, read("hypnomix/app/daw_amp_modeler.py"), Path(numpy.__file__).resolve().parents[1])
        native.mkdir()
        lib = native / "libhypnoamp.dylib"
        shutil.copyfile(self.built[name], lib)
        if sign:                                                    # as build_dmg.sh does without a Developer ID
            subprocess.run(["codesign", "--force", "--sign", "-", str(lib)], check=True, capture_output=True, timeout=60)
        return app, lib

    def test_the_real_app_code_plays_through_it_and_fails_without_it(self):
        app, lib = self.app_with("universal")
        status, out = self.run_gate(app)
        self.assertEqual(status, 0, out)
        self.assertIn("engine hypnoamp-native", out)
        lib.unlink()
        status, out = self.run_gate(app)
        self.assertEqual(status, 1, out)
        self.assertIn("libhypnoamp.dylib is missing from the app", out)

    def test_a_good_library_elsewhere_does_not_hide_a_bad_one(self):
        app, lib = self.app_with("universal")
        lib.write_bytes(b"not a library")
        with mock.patch.dict(os.environ, {"HYPNOMIX_HYPNOAMP_LIB": str(self.built["universal"])}):
            with self.assertRaisesRegex(self.gate.GateError, "found no usable library"):
                self.gate.check_sound(self.python, lib)

    def test_one_slice_is_not_enough(self):
        app, _ = self.app_with("thin")
        status, out = self.run_gate(app, "--static-only")
        self.assertEqual(status, 1, out)
        self.assertIn("expected both arm64 and x86_64", out)

    def test_an_unsigned_intel_slice_fails(self):
        """The linker signs the arm64 slice by itself, so a forgotten signature shows on Intel Macs only."""
        app, lib = self.app_with("universal", sign=False)
        subprocess.run(["codesign", "--remove-signature", str(lib)], check=True, capture_output=True, timeout=60)
        status, out = self.run_gate(app, "--static-only")
        self.assertEqual(status, 1, out)
        self.assertIn("not signed", out)


if __name__ == "__main__":
    unittest.main()
