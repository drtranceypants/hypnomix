"""Packaging for the DAW: the engine kit checks (licence, source notice, builder's path) in the shell script and in the
add-on's Python twin, the quit and first-launch wiring of the Mac app, the plain wording about HypnoDAW as an add-on
(one app, one installer, the DAW added from Setup), and the pages' claims."""
import getpass, os, re, shutil, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

from tests import _isolate
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
BASH = shutil.which("bash")
GPL = "GNU GENERAL PUBLIC LICENSE\nVersion 2, June 1991\n"
NOTICE = ("The engine is a separate program under the GNU General Public License, version 2 or later.\n"
          "Its source is available: the source will be published with the first release that includes the engine.\n"
          "Built from version 1.2.3 of the engine.\n")


def make_kit(root, licence=True, notice=True, extra=None, link=False):
    kit = Path(root) / "HypnomixEngine"
    for rel in ("bin/hypnomix-engine", "lib/hypnomix-engine"):
        f = kit / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"\xcf\xfa\xed\xfe fake program")
        f.chmod(0o755)
    if licence:
        (kit / "COPYING").write_text(GPL, encoding="utf-8")
    if notice:
        (kit / "SOURCE.txt").write_text(NOTICE, encoding="utf-8")
    for rel, data in (extra or {}).items():
        f = kit / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    if link:
        os.symlink("/etc/hosts", kit / "share-link")
    return kit


@_isolate.POSIX_ONLY                                      # the packaging scripts are Mac scripts (lipo, hdiutil)
@unittest.skipUnless(BASH, "SKIPPED: no bash here, so this test was NOT run")
class KitChecks(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)

    def check(self, kit, via="script"):
        """The shell check on its own, or through the archive script (which makes nothing when it refuses)."""
        if via == "script":
            cmd = [BASH, str(ROOT / "packaging/mac/check_kit.sh"), str(kit)]
        else:
            cmd = [BASH, str(ROOT / "packaging/mac/build_engine_archive.sh"), str(kit), "mac-arm64", str(Path(self.td.name) / "out")]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120, env=dict(os.environ, HYPNOMIX_PYTHON=sys.executable), encoding="utf-8")
        return r.returncode, r.stdout + r.stderr

    def test_a_complete_kit_passes(self):
        self.assertEqual(self.check(make_kit(self.td.name))[0], 0)
        self.assertEqual(self.check(Path(self.td.name) / "HypnomixEngine", "archive")[0], 0)

    def test_the_python_check_agrees_with_the_shell_check(self):
        """hypnomix/app/engine_addon.py kit_problems is the same check, run on what was downloaded."""
        from hypnomix.app import engine_addon as EA
        cases = [dict(), dict(licence=False), dict(notice=False), dict(link=True),
                 dict(extra={"lib/libx.dylib": b"\x00cflags -I/Users/somebody/build/src -O2\x00"}),
                 dict(extra={"lib/libx.dylib": b"/Users/Shared/Library/x\x00"})]
        for kw in cases:
            with tempfile.TemporaryDirectory() as td:
                kit = make_kit(td, **kw)
                code, _ = self.check(kit)
                self.assertEqual(code == 0, EA.kit_problems(kit) == [], kw)

    def test_no_licence_text_is_refused(self):
        code, out = self.check(make_kit(self.td.name, licence=False))
        self.assertEqual(code, 1)
        self.assertIn("no licence text", out)

    def test_a_licence_file_that_is_not_the_gpl_is_refused(self):
        kit = make_kit(self.td.name)
        (kit / "COPYING").write_text("all rights reserved\n", encoding="utf-8")
        self.assertEqual(self.check(kit)[0], 1)

    def test_no_source_notice_is_refused(self):
        code, out = self.check(make_kit(self.td.name, notice=False))
        self.assertEqual(code, 1)
        self.assertIn("no source notice", out)

    def test_a_notice_that_names_no_licence_is_refused(self):
        kit = make_kit(self.td.name)
        (kit / "SOURCE.txt").write_text("thanks for using this\n", encoding="utf-8")
        self.assertEqual(self.check(kit)[0], 1)

    def test_a_one_line_notice_is_refused(self):
        for line in ("general public license source\n",
                     "GNU General Public License, version 2 or later. The source is available.\n",            # no where/when, no version built
                     "GNU General Public License version 2 or later; source at https://example.org/src\n",   # no version built from
                     "GNU General Public License version 2 or later; source: version 1.2.3 of the engine\n"):  # no where/when
            kit = make_kit(self.td.name)
            (kit / "SOURCE.txt").write_text(line, encoding="utf-8")
            code, out = self.check(kit)
            self.assertEqual((code, "no source notice" in out), (1, True), line)

    def test_a_notice_with_an_address_and_a_commit_is_fine(self):
        kit = make_kit(self.td.name)
        (kit / "SOURCE.txt").write_text("GNU General Public License, version 2 or later. Source: https://example.org/src, commit 3fa9c21b.\n", encoding="utf-8")
        self.assertEqual(self.check(kit)[0], 0)

    def test_a_home_path_inside_a_program_is_refused_without_printing_it(self):
        kit = make_kit(self.td.name, extra={"lib/libx.dylib": b"\x00cflags -I/Users/somebody/build/src -O2\x00"})
        code, out = self.check(kit)
        self.assertEqual(code, 1)
        self.assertIn("lib/libx.dylib", out)
        self.assertIn("home path", out)
        self.assertNotIn("somebody", out)                             # the check does not repeat the name it found

    def test_the_machines_own_home_path_is_refused_wherever_it_sits(self):
        if getpass.getuser() in ("runner", "runneradmin"):
            self.skipTest("CI runner home is intentionally exempted by check_kit.sh")
        kit = make_kit(self.td.name, extra={"share/conf.txt": ("path=" + str(Path.home()) + "/x\n").encode()})
        if str(Path.home()) in ("/", ""):
            self.skipTest("no home")
        self.assertEqual(self.check(kit)[0], 1)

    def test_the_login_name_is_refused(self):
        user = getpass.getuser()
        if len(user) < 5 or user in ("runner", "runneradmin"):
            self.skipTest("a short or CI runner login name is not searched for")
        kit = make_kit(self.td.name, extra={"share/about.txt": f"built by {user} on a laptop\n".encode()})
        self.assertEqual(self.check(kit)[0], 1)

    def test_the_shared_users_folder_is_not_a_person(self):
        kit = make_kit(self.td.name, extra={"lib/libx.dylib": b"/Users/Shared/Library/x\x00"})
        self.assertEqual(self.check(kit)[0], 0)

    def test_symbolic_links_are_refused(self):
        self.assertEqual(self.check(make_kit(self.td.name, link=True))[0], 1)

    def test_a_folder_that_is_not_a_kit_is_refused(self):
        (Path(self.td.name) / "x").mkdir()
        code, out = self.check(Path(self.td.name) / "x")
        self.assertEqual(code, 1)
        self.assertIn("not a HypnoDAW engine kit", out)

    def test_the_archive_script_refuses_before_writing_anything(self):
        """A kit with no licence stops it before an archive is made or a folder created."""
        kit = make_kit(self.td.name, licence=False)
        code, out = self.check(kit, "archive")
        self.assertEqual(code, 1)
        self.assertIn("nothing was written", out)
        self.assertFalse((Path(self.td.name) / "out").exists())

    def test_the_scripts_parse_and_check_before_they_pack(self):
        for f in ("packaging/mac/build_dmg.sh", "packaging/mac/check_kit.sh", "packaging/mac/build_engine_archive.sh", "macapp/build.sh"):
            self.assertEqual(subprocess.run([BASH, "-n", str(ROOT / f)]).returncode, 0, f)
        sh = (ROOT / "packaging/mac/build_engine_archive.sh").read_text(encoding="utf-8")
        self.assertLess(sh.index('check_kit "$kit"'), sh.index("pack_engine.py"))             # checked before anything is made
        self.assertNotRegex(sh, r"\b(gh|curl|scp|rsync|git push)\b\s")                       # it never uploads
        self.assertIn("check_kit.sh", (ROOT / "macapp/build.sh").read_text(encoding="utf-8"))


class MacAppQuit(unittest.TestCase):
    """The window asks the server before it quits and waits for it to exit (compiled for a syntax check separately)."""
    def swift(self):
        return (ROOT / "macapp" / "Hypnomix.swift").read_text(encoding="utf-8")

    def test_quit_asks_save_dont_save_cancel_and_waits_for_the_server(self):
        s = self.swift()
        for word in ("applicationShouldTerminate(_ sender: NSApplication)", ".terminateLater", "api/daw/state", '"dirty"',
                     "api/daw/save", '"Save"', '"Don\'t Save"', '"Cancel"', "X-Hypnomix", "HX_TOKEN",
                     "self.replyTerminate(true)", "self.replyTerminate(false)", "NSApp.reply(toApplicationShouldTerminate: ok)",
                     "p.isRunning && Date() < end"):
            self.assertIn(word, s)
        self.assertIn("if error == nil { stop(); return }", s)        # quits after a save only when the save was confirmed
        self.assertRegex(s, r"quitOnTerm\.setEventHandler \{ delegate\.forceTerminate\(\) \}")

    def body(self, s, name):
        start = s.index(f"func {name}(")
        nxt = s.find("\n    func ", start + 1)
        return s[start:nxt if nxt > 0 else len(s)]

    def test_sigterm_takes_down_an_open_quit_question_and_always_ends(self):
        """2.0.6 on a macOS 12.7.6 MacBook Air: SIGTERM while "Save the session before quitting?" was up stopped the
        server but left the app open behind the question. Now SIGTERM aborts the modal and any sheet, stops the server,
        answers the pending quit and, if AppKit still refuses, exits."""
        s = self.swift()
        dismiss = self.body(s, "dismissModalUI")
        self.assertIn("NSApp.abortModal()", dismiss)
        self.assertIn("endSheet(sheet, returnCode: .abort)", dismiss)
        self.assertIn("NSApp.postEvent(", dismiss)                     # wakes the modal loop so it sees the abort
        force = self.body(s, "forceTerminate")
        self.assertIn("forceQuit = true", force)
        self.assertLess(force.index("dismissModalUI()"), force.index("stopServer {"))
        self.assertIn("exit(0)", force)                                  # a hard deadline: never hangs the updater's swap
        finish = self.body(s, "finishForcedQuit")
        for word in ("NSApp.modalWindow != nil", "replyTerminate(true)", "NSApp.terminate(nil)", "exit(0)"):
            self.assertIn(word, finish)
        quit = self.body(s, "applicationShouldTerminate")
        # an answer from a question that SIGTERM took down is never acted on (abortModal makes runModal return "Cancel")
        self.assertRegex(quit, r"let answer = self\.askToSave\(\)\s+if self\.forceQuit \{ return \}\s+switch answer")
        self.assertGreaterEqual(quit.count("if self.forceQuit { return }"), 5)
        reply = self.body(s, "replyTerminate")
        self.assertLess(reply.index("guard terminateReplyPending"), reply.index("NSApp.reply(toApplicationShouldTerminate: ok)"))
        # stopServer answers later even when there is no server, so .terminateLater is returned before the reply
        stop = self.body(s, "stopServer")
        self.assertIn("guard let p = server, p.isRunning else { DispatchQueue.main.async { done() }; return }", stop)

    def test_the_server_is_stopped_before_the_app_goes(self):
        s = self.swift()
        start = s.index("func stopServer")
        self.assertLess(s.index("p.terminate()", start), s.index("done()", s.index("p.isRunning && Date() < end", start)))

    def test_swift_compiles_when_the_compiler_is_there(self):
        swiftc = shutil.which("swiftc")
        if not swiftc or os.uname().sysname != "Darwin":
            self.skipTest("no Swift compiler")
        with tempfile.TemporaryDirectory() as td:
            r = subprocess.run([swiftc, "-typecheck", "-target", "arm64-apple-macos12", "-module-cache-path", td,
                                str(ROOT / "macapp" / "Hypnomix.swift"), "-framework", "Cocoa", "-framework", "WebKit"],
                               capture_output=True, text=True, timeout=300, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr[-1500:])


def _appledouble_guard():
    """The guard block of packaging/mac/build_dmg.sh on its own (between its >>> and <<< marker lines)."""
    sh = (ROOT / "packaging/mac/build_dmg.sh").read_text(encoding="utf-8")
    start, end = sh.index("# >>> appledouble-guard"), sh.index("# <<< appledouble-guard")
    return sh, sh[start:end]


@_isolate.POSIX_ONLY
@unittest.skipUnless(BASH, "SKIPPED: no bash here, so this test was NOT run")
class AppleDoubleNeverSealed(unittest.TestCase):
    """2.0.6 Hypnomix-mac-arm64.dmg: the engine archive carried AppleDouble "._*" files (._valueknob.js,
    ._libmp3lame.0.dylib), codesign sealed them, and a copy of the app from the HFS+ disk image to an APFS disk (which
    drops them) failed `codesign --verify --deep --strict` with "a sealed resource is missing or invalid"."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.sh, self.guard = _appledouble_guard()

    def run_guard(self, script):
        full = "set -euo pipefail\n" + self.guard + "\n" + script
        return subprocess.run([BASH, "-c", full], capture_output=True, text=True, timeout=120, encoding="utf-8")

    def make_app(self, name="Fake.app"):
        app = Path(self.td.name) / name
        for rel, data in (("Contents/Resources/engine/share/valueknob.js", b"knob"),
                          ("Contents/Resources/engine/share/._valueknob.js", b"\x00\x05\x16\x07 appledouble"),
                          ("Contents/Resources/engine/lib/._libmp3lame.0.dylib", b"\x00\x05\x16\x07 appledouble"),
                          ("Contents/Resources/.DS_Store", b"finder"),
                          ("Contents/Resources/engine/__MACOSX/._x", b"zip leftovers")):
            f = app / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
        (app / "Contents/Info.plist").write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
            '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0"><dict>'
            '<key>CFBundleIdentifier</key><string>org.example.fake</string>'
            '<key>CFBundleExecutable</key><string>fake</string><key>CFBundlePackageType</key><string>APPL</string>'
            '</dict></plist>\n', encoding="utf-8")
        return app

    def test_the_script_strips_and_checks_before_signing_and_before_the_disk_image(self):
        sh = self.sh
        self.assertEqual(subprocess.run([BASH, "-n", str(ROOT / "packaging/mac/build_dmg.sh")]).returncode, 0)
        cfd = sh.index("export COPYFILE_DISABLE=1")
        self.assertLess(cfd, sh.index("codesign --force"))
        self.assertLess(cfd, sh.index("hdiutil create"))
        sign = sh.index('echo "-- signing"')
        self.assertLess(sh.index('strip_appledouble "$app"'), sign)
        self.assertLess(sh.index('assert_no_appledouble "$app" || exit 1'), sign)
        self.assertLess(sh.index('strip_appledouble "$app"'), sh.index('assert_no_appledouble "$app" || exit 1'))
        verify = sh.index('codesign --verify --deep --strict "$app"')
        self.assertLess(verify, sh.index('assert_seal_has_no_appledouble "$app" || exit 1'))
        hd = sh.index("hdiutil create")
        self.assertLess(sh.index('strip_appledouble "$stage"'), hd)
        self.assertLess(sh.index('assert_no_appledouble "$stage" || exit 1'), hd)
        self.assertLess(sh.index('stage_native_plugins "$native_plugins_dir" "$stage"'), sh.index('strip_appledouble "$stage"'))
        self.assertIn("! -name '._*' -prune -print0", sh)                 # ._X.clap is not staged as a plug-in

    def test_strip_removes_every_sidecar_and_keeps_real_files(self):
        app = self.make_app()
        r = self.run_guard(f'assert_no_appledouble "{app}"')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("would be sealed", r.stdout)
        r = self.run_guard(f'strip_appledouble "{app}"; assert_no_appledouble "{app}"; echo CLEAN')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("CLEAN", r.stdout)
        left = sorted(str(p.relative_to(app)) for p in app.rglob("*") if p.is_file())
        self.assertEqual(left, ["Contents/Info.plist", "Contents/Resources/engine/share/valueknob.js"])
        self.assertEqual(self.run_guard('strip_appledouble "/no/such/folder"; echo OK').stdout.strip(), "OK")

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("codesign") and Path("/usr/bin/true").exists(),
                         "SKIPPED: needs macOS codesign, so this test was NOT run")
    def test_a_signed_app_survives_the_copy_that_drops_sidecars(self):
        """The real failure, end to end with an ad hoc signature: sealed sidecars + their loss = a broken seal; stripped
        before signing = the seal holds and the post-sign check passes."""
        def build(name):
            app = self.make_app(name)
            exe = app / "Contents/MacOS/fake"
            exe.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile("/usr/bin/true", exe)
            exe.chmod(0o755)
            return app

        def sign(app):
            r = subprocess.run(["codesign", "--force", "--sign", "-", str(app)], capture_output=True, text=True, timeout=120, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)

        def verify(app):
            return subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app)], capture_output=True, text=True,
                                  timeout=120, encoding="utf-8")

        bad = build("Bad.app")                                         # 2.0.6: signed with the sidecars inside
        sign(bad)
        r = self.run_guard(f'assert_seal_has_no_appledouble "{bad}"')
        self.assertNotEqual(r.returncode, 0, "the post-sign check must catch sealed sidecars")
        (bad / "Contents/Resources/engine/share/._valueknob.js").unlink()   # what the APFS copy does
        self.assertNotEqual(verify(bad).returncode, 0)

        good = build("Good.app")                                       # 2.0.7: stripped first
        r = self.run_guard(f'strip_appledouble "{good}"; assert_no_appledouble "{good}"')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        sign(good)
        self.assertEqual(verify(good).returncode, 0)
        r = self.run_guard(f'assert_seal_has_no_appledouble "{good}"; echo SEALED_CLEAN')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SEALED_CLEAN", r.stdout)

    def test_windows_installer_drops_mac_leftovers_before_inno_setup(self):
        ps1 = (ROOT / "packaging/windows/build.ps1").read_text(encoding="utf-8")
        self.assertIn('-not $_.Name.StartsWith("._")', ps1)             # native plug-ins: ._X.dll is not a plug-in
        strip = ps1.index("-- removing Mac leftovers")
        self.assertLess(ps1.index('if ($Edition -eq "daw")'), strip)   # after the engine kit is in place
        self.assertLess(strip, ps1.index('Write-Host "-- installer (Inno Setup)"'))
        self.assertIn('throw "Mac leftovers still in the install folder', ps1)

    def test_windows_installer_cleans_stale_uv_minor_python_link_from_cache(self):
        """actions/cache on Windows can restore uv's minor-version junction as a broken link/file (os error 267)."""
        ps1 = (ROOT / "packaging/windows/build.ps1").read_text(encoding="utf-8")
        self.assertIn("Remove-StalePythonLink", ps1)
        self.assertIn("[IO.FileAttributes]::ReparsePoint", ps1)
        self.assertIn("[System.IO.Directory]::Delete($Path, $false)", ps1)
        self.assertIn("[System.IO.File]::Delete($Path)", ps1)
        self.assertLess(ps1.index("Remove-StalePythonLink $MinorLink"), ps1.index('uv python install --no-bin'))
        self.assertIn('cpython-$Ver.*-windows-x86_64-none', ps1)


class DownloadWording(unittest.TestCase):
    """Two separate installers per platform: HypnoMix (DAW, bundled verified GPLv2 engine) and HypnoMix Standalone (pure MIT, optional Studio add-on in Setup)."""
    PLAIN = [ROOT / f for f in ("hypnomix/app/setup.py", "hypnomix/app/setup.js", "packaging/README.md", "THIRD_PARTY.md",
                                "hypnomix/app/wiki/articles/18-setup.html", "hypnomix/app/wiki/articles/20-install.html")]

    def test_no_page_still_uses_retired_full_app_wording(self):
        gone = re.compile(r"(?i)full download|the full (hypnomix|app)|hypnomix assistant|which hypnomix do you want|"
                          r"full-mac|replaces (this|the) app|coming soon")
        for f in self.PLAIN + [ROOT / "hypnomix/app/wiki/articles/18-daw.html", ROOT / "hypnomix/app/wiki/articles/26-features.html",
                               ROOT / "hypnomix/app/wiki/articles/27-next.html", ROOT / "README.md", ROOT / "docs/APP.md", ROOT / "AGENTS.md"]:
            for m in gone.finditer(f.read_text(encoding="utf-8")):
                self.fail(f"{f.name}: still describes retired download wording: {m.group(0)!r}")

    def test_dual_installer_scripts_enforce_kit_validation_and_mic_wording(self):
        sh = (ROOT / "packaging/mac/build_dmg.sh").read_text(encoding="utf-8")
        self.assertIn("NSMicrophoneUsageDescription</key><string>$mictext", sh)
        self.assertRegex(sh, r'mictext="[^"]*HypnoDAW[^"]*records')
        self.assertNotIn("HypnomixEdition", sh)
        self.assertIn("fetch_engine_kit.py", sh)
        self.assertIn("check_kit.sh", sh)
        self.assertIn("Hypnomix-Standalone-$version-mac-$arch.dmg", sh)
        self.assertIn("Hypnomix-$version-mac-$arch.dmg", sh)
        ps1 = (ROOT / "packaging/windows/build.ps1").read_text(encoding="utf-8")
        self.assertIn("fetch_engine_kit.py", ps1)
        self.assertIn("Hypnomix-Standalone-$Version-windows-x64-setup", ps1)
        self.assertIn("Hypnomix-$Version-windows-x64-setup", ps1)
        iss = (ROOT / "packaging/windows/hypnomix.iss").read_text(encoding="utf-8")
        self.assertIn(r'Name: "{app}\engine"', iss)

    def test_setup_has_no_download_step_and_asks_which_daw(self):
        from hypnomix.app import setup as SU
        self.assertFalse(hasattr(SU, "DOWNLOADS") or hasattr(SU, "downloads"))
        self.assertEqual([d["id"] for d in SU.DAWS], ["hypnomix", "live", "reaper", "other"])
        js = (ROOT / "hypnomix/app/setup.js").read_text(encoding="utf-8")
        for gone in ("pickDownload", "Which Hypnomix do you want", "data-edition"):
            self.assertNotIn(gone, js)
        self.assertIn("Add HypnoDAW", js)
        self.assertIn("data-engine", js)

    def test_the_licence_is_stated_where_the_engine_is_described(self):
        for f in ("THIRD_PARTY.md", "packaging/README.md", "hypnomix/app/wiki/articles/20-install.html", "hypnomix/app/wiki/articles/18-setup.html"):
            t = " ".join(re.sub(r"<[^>]+>", " ", (ROOT / f).read_text(encoding="utf-8")).split())
            self.assertRegex(t, r"GNU General Public License", f)
            self.assertRegex(t, r"HypnoDAW" if "/wiki/" in f else r"Ardour", f)      # Ardour is named only where the disclosure belongs
            self.assertIn("github.com/drtranceypants/hypnomix-daw", t, f)                     # the engine's public source
            self.assertNotRegex(t, r"https?://[^\s\"')]*(engine|daw)[^\s\"')]*source", f)        # no invented source address

    def test_what_is_true_today_is_said_plainly(self):
        for f in ("README.md", "docs/APP.md", "packaging/README.md", "hypnomix/app/wiki/articles/18-setup.html",
                  "hypnomix/app/wiki/articles/20-install.html", "hypnomix/app/wiki/articles/18-daw.html"):
            t = " ".join(re.sub(r"<[^>]+>", " ", (ROOT / f).read_text(encoding="utf-8")).split())
            self.assertRegex(t, r"(?i)Apple[- ]silicon", f)
            self.assertRegex(t, r"(?i)(not available (for [^.]{1,40} |there )?yet|coming later|no engine for Linux)", f)
            self.assertRegex(t, r"(?i)two (separate )?installers", f)
            self.assertRegex(t, r"(?i)(Plugin Suite and DAW companion|HypnoMix Standalone|HypnoMix)", f)

    def test_what_was_not_verified_is_said_plainly(self):
        t = " ".join((ROOT / "packaging/README.md").read_text(encoding="utf-8").split())
        for word in ("real sound card", "recording", "native File menu", "disk image", "signing", "Intel"):
            self.assertIn(word, t)

    def test_the_engine_finder_looks_in_the_bundle_in_one_place_only(self):
        from hypnomix.app import daw
        with tempfile.TemporaryDirectory() as td:
            c = Path(td).resolve() / "Hypnomix.app" / "Contents"
            (c / "MacOS").mkdir(parents=True)
            eng = c / "MacOS" / "hypnomix-engine"
            eng.write_text("x", encoding="utf-8"); eng.chmod(0o755)
            py = c / "Resources" / "python" / "bin" / "python3"
            with mock.patch.object(daw.sys, "executable", str(py)), mock.patch.dict(os.environ, {"HYPNOMIX_ENGINE": ""}), \
                    mock.patch.object(daw, "_conf", lambda: {}):
                inside = [p for p in daw.candidates() if c in p.parents]
                self.assertEqual(inside, [c / "Resources" / "engine" / "bin" / daw.NAME])
                self.assertNotIn(eng, daw.candidates())                   # a program in another place is not found

    def test_an_app_in_daw_mode_opens_on_the_setup_the_first_time(self):
        from hypnomix.app import setup as SU
        with tempfile.TemporaryDirectory() as td, mock.patch.object(SU, "STATE", Path(td) / "setup.json"):
            self.assertFalse(SU.is_done())
            SU.STATE.write_text('{"done": true, "version": %d}' % SU.VERSION, encoding="utf-8")
            self.assertTrue(SU.is_done())
            SU.STATE.write_text('{"done": true, "version": 0}', encoding="utf-8")
            self.assertFalse(SU.is_done())                            # an older setup that gained a step is shown again
        server = (ROOT / "hypnomix/app/server.py").read_text(encoding="utf-8")
        self.assertIn('"true" if DW.STATE["daw"] else "false"', server)
        setup_js = (ROOT / "hypnomix/app/setup.js").read_text(encoding="utf-8")
        self.assertIn("IN_DAW", setup_js)
        self.assertIn("setup:closed", setup_js)
        self.assertIn("open(false)", setup_js)

    def test_the_update_banner_says_plainly_a_release_has_no_installer_for_this_computer(self):
        js = (ROOT / "hypnomix/app/update.js").read_text(encoding="utf-8")
        self.assertIn("U.no_download", js)
        self.assertIn("has no installer for this computer yet", js)
        self.assertNotIn("no_full_download", js)


# ---------------------------------------------------------------- Wave 1 lane 7: shells, installers, updater, Live Help

def _load_windows_launcher():
    import importlib.machinery, importlib.util
    p = ROOT / "packaging" / "windows" / "launcher.pyw"
    loader = importlib.machinery.SourceFileLoader("win_launcher_lane7", str(p))
    spec = importlib.util.spec_from_loader("win_launcher_lane7", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class MacAppOpensDocuments(unittest.TestCase):
    """`open -a Hypnomix.app song.ardour` (and a Finder double-click) failed with "The document could not be opened":
    the app had no application(_:open:) and its Info.plist named no document types."""

    def swift(self):
        return (ROOT / "macapp" / "Hypnomix.swift").read_text(encoding="utf-8")

    def test_the_app_delegate_takes_documents_and_waits_for_the_page(self):
        s = self.swift()
        self.assertIn("func application(_ sender: NSApplication, open urls: [URL])", s)
        start = s.index("func application(_ sender: NSApplication, open urls: [URL])")
        body = s[start:s.index("func applicationWillTerminate", start)]
        self.assertIn("DropWebView.supportedPaths", body)             # the same types as a drop on the window
        self.assertIn("pendingOpenPaths.append", body)               # a cold start hands them over before the page is up
        self.assertIn("guard appPageLoaded, web != nil", body)
        did = s[s.index("func webView(_ w: WKWebView, didFinish nav: WKNavigation!)"):]
        did = did[:did.index("\n    }\n")]
        self.assertIn("appPageLoaded = true", did)
        self.assertIn("flushOpenPaths()", did)

    def test_both_info_plists_declare_the_document_types(self):
        import plistlib
        frag = (ROOT / "packaging/mac/document-types.xml").read_text(encoding="utf-8")
        doc = plistlib.loads(('<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict>' + frag + "</dict></plist>").encode())
        types = doc["CFBundleDocumentTypes"]
        exts = {e: t for t in types for e in t.get("CFBundleTypeExtensions", [])}
        for e in ("ardour", "als", "dawproject", "rpp", "mid", "logicx", "band"):
            self.assertIn(e, exts, e)
        self.assertTrue(exts["logicx"].get("LSTypeIsPackage"))         # a Logic project is a folder package
        self.assertEqual(exts["als"]["LSHandlerRank"], "Alternate")     # never takes .als away from Ableton Live
        for f, ref in (("packaging/mac/build_dmg.sh", '"$here/document-types.xml"'),
                       ("macapp/build.sh", '"$repo/packaging/mac/document-types.xml"')):
            sh = (ROOT / f).read_text(encoding="utf-8")
            self.assertIn(ref, sh, f)
            heredoc = sh[sh.index("<<PLIST"):sh.index("\nPLIST\n")]
            self.assertIn("$doctypes", heredoc, f)
            self.assertLess(sh.index("doctypes="), sh.index("<<PLIST"), f)

    def test_audio_drops_reach_the_page_outside_the_daw_view(self):
        s = self.swift()
        self.assertIn("var interceptAudio = true", s)
        self.assertIn('(w as? DropWebView)?.interceptAudio = w.url?.host != "127.0.0.1" || w.url?.path.hasPrefix("/daw") == true', s)

    def test_monterey_permission_hints_and_edition_download_site(self):
        s = self.swift()
        self.assertIn("System Preferences → Security & Privacy → Privacy", s)   # macOS 12 has no "System Settings"
        self.assertIn("majorVersion: 13", s)
        self.assertNotIn("Allow HypnoMix in System Settings", s)
        self.assertIn('self.appBrand == "HypnoDAW" ? "hypnodaw" : "hypnomix"', s)

    def test_swift_typechecks_for_intel_monterey_too(self):
        swiftc = shutil.which("swiftc")
        if not swiftc or os.uname().sysname != "Darwin":
            self.skipTest("no Swift compiler")
        with tempfile.TemporaryDirectory() as td:
            r = subprocess.run([swiftc, "-typecheck", "-target", "x86_64-apple-macos12", "-module-cache-path", td,
                                str(ROOT / "macapp" / "Hypnomix.swift"), "-framework", "Cocoa", "-framework", "WebKit"],
                               capture_output=True, text=True, timeout=600, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr[-1500:])


@unittest.skipUnless(shutil.which("node"), "SKIPPED: no node here, so this test was NOT run")
class StudioUpdateCard(unittest.TestCase):
    """hypnomix/app/daw/js/updates.js: a plug-in result without its lists does not break the card, and after
    "Install and restart" the view waits for the new version (and reloads) instead of saying "Installing…" forever."""

    def run_node(self, script):
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        return r.stdout.strip().splitlines()[-1]

    HARNESS = r"""
      const fs = require('fs'), vm = require('vm');
      const nodes = [];
      const mk = (tag) => { const n = { tag, children: [], hidden: false, textContent: '', listeners: {}, setAttribute() {},
        appendChild(c) { this.children.push(c); }, replaceChildren(...c) { this.children = c; },
        addEventListener(ev, fn) { this.listeners[ev] = fn; } }; nodes.push(n); return n; };
      global.document = { createElement: mk, head: mk('head'), body: mk('body') };
      global.location = { reloaded: 0, reload() { this.reloaded++; } };
      const timers = [];
      global.setTimeout = (fn, ms) => { timers.push(fn); return timers.length; };
      global.setInterval = () => 0;
      global.window = { HX: { api: { inApp: true, get: async (u) => GET(u), post: async (u, b) => POST(u, b) } } };
      const src = fs.readFileSync(__FILE__, 'utf8');
      const text = () => JSON.stringify(nodes.filter((n) => n.tag === 'span' || n.tag === 'b').map((n) => n.textContent));
    """.replace("__FILE__", repr(str(ROOT / "hypnomix/app/daw/js/updates.js")))

    def test_a_plugin_result_without_lists_still_draws(self):
        out = self.run_node(self.HARNESS + r"""
          let GET = async (u) => u === '/api/update/state' ? { current: '1', plugins_result: { updated: ['X'] } } : { items: null };
          let POST = async () => ({});
          vm.runInThisContext(src);
          setImmediate(() => setImmediate(() => console.log(text())));
        """)
        self.assertIn("Updated: X.", out)

    def test_install_waits_for_the_new_version_then_reloads(self):
        out = self.run_node(self.HARNESS + r"""
          let state = { current: '1.0.0', latest: '2.0.0', newer: true, one_click: true, kind: 'mac', job: { status: 'ready' } };
          let GET = async (u) => u === '/api/update/state' ? state : { items: [] };
          let POST = async (u) => (u === '/api/update/download' ? state : u === '/api/update/install' ? { ...state, job: { status: 'installing' } } : state);
          vm.runInThisContext(src);
          (async () => {
            await new Promise((r) => setImmediate(r)); await new Promise((r) => setImmediate(r));
            const btn = (label) => nodes.find((n) => n.tag === 'button' && n.textContent === label);
            await btn('App only').listeners.click(); await new Promise((r) => setImmediate(r));
            await btn('Install and restart').listeners.click(); await new Promise((r) => setImmediate(r));
            const before = location.reloaded;
            state = { ...state, current: '2.0.0' };                    // the new server answers
            while (timers.length) { const fn = timers.shift(); await fn(); }
            console.log(JSON.stringify({ before, after: location.reloaded }));
          })();
        """)
        self.assertEqual(out, '{"before":0,"after":1}')


class LiveHelpSession(unittest.TestCase):
    """hypnomix/app/remote_support.py: a 24-hour session stays light, stops when the relay ends it, keeps its token
    file owner-only, and never holds its lock across a network call."""

    def setUp(self):
        from hypnomix.app import remote_support as RS
        self.RS = RS
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        p = mock.patch.object(RS.SupportSession, "_session_file", staticmethod(lambda: Path(self.td.name) / "support_session.json"))
        p.start(); self.addCleanup(p.stop)

    def test_light_diagnostics_skip_the_slow_system_scans(self):
        with mock.patch.object(self.RS, "_safe_run", side_effect=AssertionError("ran a system command")) as run:
            diag = self.RS.collect_diagnostics(engine=None, full=False)
        self.assertFalse(diag["full"])
        run.assert_not_called()

    def test_the_stream_stops_when_the_relay_ends_the_session(self):
        S = self.RS.SupportSession(relay_url="https://relay.invalid")
        S.active, S.code, S.host_token, S.expires_at, S.mode = True, "C1", "T", time.time() + 3600, "24h"
        calls = []
        def refresh(engine=None, full=True):
            calls.append(full)
            raise RuntimeError("Support relay error (404): no such session")
        with mock.patch.object(self.RS.time, "sleep"), mock.patch.object(S, "flush_events", return_value=0), \
                mock.patch.object(S, "refresh_diagnostics", side_effect=refresh), \
                mock.patch.object(self.RS, "STREAM_DIAG_EVERY", -1.0):
            S._stream_loop("C1")                                   # returns instead of looping all day
        self.assertEqual(calls, [False])                           # the periodic refresh is the light one
        self.assertFalse(S.active)

    def test_the_saved_session_is_owner_only(self):
        if os.name == "nt":
            self.skipTest("POSIX modes")
        S = self.RS.SupportSession(relay_url="https://relay.invalid")
        S.active, S.code, S.host_token, S.expires_at, S.mode = True, "C1", "secret", time.time() + 3600, "24h"
        S._save_persisted()
        p = Path(self.td.name) / "support_session.json"
        self.assertEqual(p.stat().st_mode & 0o777, 0o600)
        self.assertFalse(p.with_name(p.name + ".tmp").exists())

    def test_open_calls_the_relay_without_holding_the_lock_and_closes_the_old_code(self):
        S = self.RS.SupportSession(relay_url="https://relay.invalid")
        S.active, S.code, S.host_token, S.expires_at = True, "OLD", "T0", time.time() + 600
        seen = []
        def http(method, path, body=None, headers=None):
            seen.append((path.split("?")[0], S._lock._is_owned()))
            return {"code": "NEW", "host_token": "T1", "expires_in": 86400, "mode": "24h"} if path == "/api/support/open" else {}
        with mock.patch.object(S, "_http", side_effect=http), mock.patch.object(S, "refresh_diagnostics"), \
                mock.patch.object(S, "_ensure_streamer"):
            st = S.open(mode="24h")
        self.assertEqual([p for p, _ in seen], ["/api/support/close", "/api/support/open"])
        self.assertEqual([owned for _, owned in seen], [False, False])
        self.assertEqual((st["code"], st["mode"]), ("NEW", "24h"))


class DoctorOnWindows(unittest.TestCase):
    """hypnomix/install.py: on Windows, loop/diagnose records the WASAPI loopback, so doctor and install never tell
    a Windows user to `brew install` BlackHole or ffmpeg."""

    def test_windows_loopback_and_hints(self):
        from hypnomix import install as I
        fake_sd = mock.MagicMock()
        fake_sd.query_devices.return_value = [{"name": "Speakers (Realtek) [Loopback]", "max_input_channels": 2},
                                              {"name": "Microphone", "max_input_channels": 1}]
        with mock.patch.object(I.platform, "system", return_value="Windows"), mock.patch.dict(sys.modules, {"sounddevice": fake_sd}):
            self.assertEqual(I._blackhole(), ["Speakers (Realtek) [Loopback]"])
            self.assertNotIn("brew", I.loopback_step())
            self.assertIn("WASAPI loopback", I.loopback_step())
            self.assertNotIn("brew", I.ffmpeg_how())
        with mock.patch.object(I.platform, "system", return_value="Darwin"):
            self.assertIn("brew install blackhole-2ch", I.loopback_step())
            self.assertEqual(I.ffmpeg_how(), "brew install ffmpeg")


class WindowsLauncher(unittest.TestCase):
    """packaging/windows/launcher.pyw: the edition's own name on its dialogs, and no answer from the server about
    unsaved changes is asked about, not taken as "nothing unsaved"."""

    def test_brand_follows_the_bundled_engine(self):
        mod = _load_windows_launcher()
        self.assertEqual(mod.BRAND, "HypnoDAW" if (mod.HERE / "engine" / "bin" / "hypnomix-engine.exe").is_file() else "HypnoMix")
        src = (ROOT / "packaging/windows/launcher.pyw").read_text(encoding="utf-8")
        self.assertNotIn('MessageBoxW(None, text, "HypnoMix"', src)

    def test_quit_asks_when_the_session_does_not_answer(self):
        mod = _load_windows_launcher()
        asked = []
        with mock.patch.object(mod, "up", return_value=True), mock.patch.object(mod, "_daw_dirty", return_value=None), \
                mock.patch.object(mod, "_ask_yes_no", side_effect=lambda t: asked.append(t) or False), \
                mock.patch.object(mod.urllib.request, "urlopen", side_effect=AssertionError("shut the server down")):
            mod.stop(interactive=True)                             # "No": nothing is stopped
        self.assertEqual(len(asked), 1)
        self.assertIn("Could not check for unsaved changes", asked[0])
        with mock.patch.object(mod.urllib.request, "urlopen", side_effect=OSError("refused")):
            self.assertIsNone(mod._daw_dirty())
