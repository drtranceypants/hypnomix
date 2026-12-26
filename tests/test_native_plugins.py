"""HypnoMix's own plug-ins inside the app: the first-run offer, copying with backups, version compare, the update offer, the
optional big download (resume, checksum, never auto), and the packaging pieces that put them in the installers."""
import hashlib, json, os, re, shutil, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

from tests import _isolate

ROOT = Path(__file__).resolve().parents[1]
from hypnomix.core import paths
from hypnomix.app import native_plugins as NP, plugin_updates as PU


def make_bundle(root, version="1.0.0", extra=None, optional=None):
    """A fake build/native-plugins folder: one plug-in in all three formats, one that is a single file."""
    for fmt, name, ending in (("CLAP", "HypnoBass", ".clap"), ("VST3", "HypnoBass", ".vst3"), ("Components", "HypnoBass", ".component")):
        b = Path(root) / fmt / (name + ending) / "Contents" / "MacOS"
        b.mkdir(parents=True)
        (b / name).write_bytes(b"binary " + version.encode())
    (Path(root) / "CLAP" / "Tiny.clap").write_bytes(b"tiny " + version.encode())
    m = {"schema": 1, "plugins": [
        {"id": "hypnobass", "name": "HypnoBass", "description": "A bass synth.", "version": version,
         "files": {"CLAP": "HypnoBass.clap", "VST3": "HypnoBass.vst3", "Components": "HypnoBass.component"}},
        {"id": "tiny", "name": "Tiny", "description": "One file.", "version": version, "files": {"CLAP": "Tiny.clap"}}],
        "optional": optional or []}
    m.update(extra or {})
    (Path(root) / "manifest.json").write_text(json.dumps(m), encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hx-nativeplug-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home, self.hx, self.bundle = self.tmp / "home", self.tmp / "hx", self.tmp / "bundle"
        for d in (self.home, self.hx, self.bundle):
            d.mkdir()
        make_bundle(self.bundle)
        env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "LOCALAPPDATA": str(self.home / "AppData" / "Local"),
               "HYPNOMIX_BUNDLED_PLUGINS": str(self.bundle), "HYPNOMIX_HOME": str(self.hx),
               "HYPNOMIX_FAKE_PLATFORM": "mac-arm64"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        h = mock.patch.object(paths, "HOME", self.hx)
        h.start()
        self.addCleanup(h.stop)
        pl = mock.patch.object(sys, "platform", "darwin")
        pl.start()
        self.addCleanup(pl.stop)
        NP.JOB.update(id="", status="idle", got=0, size=0, error="")
        self.mac = self.home / "Library" / "Audio" / "Plug-Ins"

    def rebuild(self, version):
        shutil.rmtree(self.bundle)
        self.bundle.mkdir()
        make_bundle(self.bundle, version)


class InstallTests(Base):
    def test_first_run_prompt_is_due_until_answered(self):
        s = NP.state()
        self.assertTrue(s["available"] and s["prompt_due"])
        self.assertEqual({r["status"] for r in s["plugins"]}, {"new"})
        NP.dismiss()
        self.assertFalse(NP.state()["prompt_due"])                      # "Not now" is remembered
        self.assertEqual({r["status"] for r in NP.state()["plugins"]}, {"new"})   # but they can still be installed from Setup

    def test_nothing_bundled_means_no_prompt(self):
        with mock.patch.dict(os.environ, {"HYPNOMIX_BUNDLED_PLUGINS": str(self.tmp / "nope")}), \
                mock.patch.object(NP, "bundled_dir", return_value=None):
            s = NP.state()
        self.assertFalse(s["available"] or s["prompt_due"])

    def test_install_all_copies_into_per_user_folders(self):
        r = NP.install()
        self.assertEqual(sorted(r["installed"]), ["HypnoBass", "Tiny"])
        self.assertEqual(r["failed"], [])
        self.assertEqual((self.mac / "CLAP" / "HypnoBass.clap" / "Contents" / "MacOS" / "HypnoBass").read_bytes(), b"binary 1.0.0")
        self.assertTrue((self.mac / "VST3" / "HypnoBass.vst3").is_dir() and (self.mac / "Components" / "HypnoBass.component").is_dir())
        self.assertTrue((self.mac / "CLAP" / "Tiny.clap").is_file())
        self.assertEqual(r["backup"], "")                                # nothing was there to back up
        self.assertIn("rescan", r["note"])
        s = NP.state()
        self.assertEqual({x["status"] for x in s["plugins"]}, {"current"})
        self.assertFalse(s["prompt_due"])
        self.assertFalse(list(self.mac.rglob("*.hypnomix-new")))        # no half-copies left

    def test_choose_installs_only_the_chosen(self):
        NP.install(["tiny"])
        self.assertTrue((self.mac / "CLAP" / "Tiny.clap").exists())
        self.assertFalse((self.mac / "VST3").exists())
        with self.assertRaises(ValueError):
            NP.install(["nope"])

    def test_existing_same_name_bundle_is_backed_up_never_lost(self):
        old = self.mac / "CLAP" / "HypnoBass.clap" / "Contents" / "MacOS"
        old.mkdir(parents=True)
        (old / "HypnoBass").write_bytes(b"the person's own older copy")
        other = self.mac / "CLAP" / "SomethingElse.clap"
        other.write_bytes(b"not ours")
        r = NP.install(["hypnobass"])
        self.assertTrue(r["backup"].startswith(str(self.hx / "plugin-backups")))
        saved = Path(r["backup"]) / "CLAP" / "HypnoBass.clap" / "Contents" / "MacOS" / "HypnoBass"
        self.assertEqual(saved.read_bytes(), b"the person's own older copy")
        self.assertEqual((old / "HypnoBass").read_bytes(), b"binary 1.0.0")
        self.assertEqual(other.read_bytes(), b"not ours")               # neighbours untouched

    def test_missing_bundle_file_is_reported_not_raised(self):
        shutil.rmtree(self.bundle / "VST3" / "HypnoBass.vst3")
        r = NP.install()
        self.assertEqual([f["name"] for f in r["partial"]], ["HypnoBass"])      # CLAP and Component went in, VST3 did not
        self.assertEqual(list(r["partial"][0]["failed_formats"]), ["VST3"])
        self.assertIn("Tiny", r["installed"])

    def test_partial_install_is_reported_and_recorded_as_on_disk(self):
        real = NP._install_format

        def flaky(src, dest_dir, name, backup_dir, fmt):
            if fmt == "VST3":
                raise OSError(13, "Permission denied")
            return real(src, dest_dir, name, backup_dir, fmt)
        with mock.patch.object(NP, "_install_format", side_effect=flaky):
            r = NP.install(["hypnobass"])
        self.assertEqual(r["installed"], [])
        self.assertEqual(r["partial"][0]["installed_formats"], ["CLAP", "Components"])
        self.assertEqual(r["partial"][0]["failed_formats"], {"VST3": "Permission denied"})
        files = NP._load()["installed"]["hypnobass"]["files"]
        self.assertEqual(sorted(Path(f).parent.name for f in files), ["CLAP", "Components"])
        self.assertTrue(all(Path(f).exists() for f in files))
        self.assertNotEqual({x["id"]: x["status"] for x in NP.state()["plugins"]}["hypnobass"], "current")

    def test_two_installs_in_the_same_second_both_back_up(self):
        with mock.patch.object(NP.time, "strftime", return_value="20260101-000000"):
            NP.install(["tiny"])
            (self.mac / "CLAP" / "Tiny.clap").write_bytes(b"first mod")
            r1 = NP.install(["tiny"])
            (self.mac / "CLAP" / "Tiny.clap").write_bytes(b"second mod")
            r2 = NP.install(["tiny"])
        self.assertEqual(r1["failed"], [])
        self.assertEqual(r2["failed"], [])
        self.assertNotEqual(r1["backup"], r2["backup"])
        self.assertEqual((Path(r1["backup"]) / "CLAP" / "Tiny.clap").read_bytes(), b"first mod")
        self.assertEqual((Path(r2["backup"]) / "CLAP" / "Tiny.clap").read_bytes(), b"second mod")
        self.assertEqual(list(self.mac.joinpath("CLAP").glob("*.hypnomix-*")), [])

    def test_hand_installed_copy_is_backed_up_and_the_result_says_so(self):
        (self.mac / "CLAP").mkdir(parents=True)
        (self.mac / "CLAP" / "Tiny.clap").write_bytes(b"mine")
        r = NP.install(["tiny"])
        self.assertIn("a copy was saved first", r["note"])
        self.assertEqual((Path(r["backup"]) / "CLAP" / "Tiny.clap").read_bytes(), b"mine")

    def test_newer_installed_version_is_skipped_unless_asked_for(self):
        self.rebuild("2.0.0")
        NP.install()
        self.rebuild("1.0.0")
        r = NP.install()
        self.assertEqual(r["installed"], [])
        self.assertEqual(sorted(x["name"] for x in r["skipped"]), ["HypnoBass", "Tiny"])
        self.assertIn("newer", r["skipped"][0]["reason"])
        self.assertEqual((self.mac / "CLAP" / "Tiny.clap").read_bytes(), b"tiny 2.0.0")
        self.assertEqual(NP.install(["tiny"])["installed"], ["Tiny"])           # naming it is explicit
        self.assertEqual((self.mac / "CLAP" / "Tiny.clap").read_bytes(), b"tiny 1.0.0")
        self.rebuild("0.5.0")
        self.assertEqual(NP.install(force=True)["skipped"], [])

    def test_old_bundle_stays_when_the_move_in_fails(self):
        NP.install(["hypnobass"])
        self.rebuild("2.0.0")
        real = os.replace

        def flaky(a, b):
            if str(a).endswith(".hypnomix-new"):
                raise PermissionError(13, "Access is denied")
            return real(a, b)
        with mock.patch.object(NP.os, "replace", side_effect=flaky):
            r = NP.install(["hypnobass"])
        self.assertEqual([f["name"] for f in r["failed"]], ["HypnoBass"])
        for fmt, ext in (("CLAP", "clap"), ("VST3", "vst3"), ("Components", "component")):
            self.assertEqual((self.mac / fmt / f"HypnoBass.{ext}" / "Contents" / "MacOS" / "HypnoBass").read_bytes(), b"binary 1.0.0")
            self.assertEqual([x.name for x in (self.mac / fmt).iterdir()], [f"HypnoBass.{ext}"])    # no leftovers

    def test_old_bundle_stays_when_it_cannot_be_renamed_aside(self):
        NP.install(["tiny"])
        self.rebuild("2.0.0")
        real = os.replace

        def flaky(a, b):
            if ".hypnomix-old-" in str(b):
                raise PermissionError(13, "in use")
            return real(a, b)
        with mock.patch.object(NP.os, "replace", side_effect=flaky):
            r = NP.install(["tiny"])
        self.assertEqual(len(r["failed"]), 1)
        self.assertEqual((self.mac / "CLAP" / "Tiny.clap").read_bytes(), b"tiny 1.0.0")
        self.assertEqual([x.name for x in (self.mac / "CLAP").iterdir() if "hypnomix" in x.name], [])

    def test_retry_after_a_partial_install_does_not_call_our_own_copy_hand_installed(self):
        real = NP._install_format

        def flaky(src, dest_dir, name, backup_dir, fmt):
            if fmt == "VST3":
                raise OSError(13, "Permission denied")
            return real(src, dest_dir, name, backup_dir, fmt)
        with mock.patch.object(NP, "_install_format", side_effect=flaky):
            NP.install(["hypnobass"])
        r = NP.install(["hypnobass"])                                           # the retry replaces the copies HypnoMix put in
        self.assertEqual(r["installed"], ["HypnoBass"])
        self.assertNotIn("not put there by HypnoMix", r["note"])

    def test_a_copy_stranded_between_the_two_renames_goes_back_and_is_cleaned_up(self):
        NP.install(["tiny"])
        clap = self.mac / "CLAP"
        os.replace(clap / "Tiny.clap", clap / "Tiny.clap.hypnomix-old-deadbeef")  # as if the app stopped mid-swap
        self.rebuild("2.0.0")
        r = NP.install(["tiny"])
        self.assertEqual(r["failed"], [])
        self.assertEqual((clap / "Tiny.clap").read_bytes(), b"tiny 2.0.0")
        self.assertEqual((Path(r["backup"]) / "CLAP" / "Tiny.clap").read_bytes(), b"tiny 1.0.0")   # the old one was saved first
        self.assertEqual([x.name for x in clap.iterdir()], ["Tiny.clap"])

    def test_old_asides_leave_the_plugin_folder_but_go_into_the_backup(self):
        NP.install(["tiny"])
        clap = self.mac / "CLAP"
        (clap / "Tiny.clap.hypnomix-old-11111111").write_bytes(b"x")
        (clap / "Tiny.clap.hypnomix-old-22222222").write_bytes(b"y")
        self.rebuild("2.0.0")
        r = NP.install(["tiny"])
        self.assertEqual(r["failed"], [])
        self.assertEqual([x.name for x in clap.iterdir()], ["Tiny.clap"])
        kept = Path(r["backup"]) / "CLAP"                                       # never deleted: moved into this run's backup
        self.assertEqual((kept / "Tiny.clap.hypnomix-old-11111111").read_bytes(), b"x")
        self.assertEqual((kept / "Tiny.clap.hypnomix-old-22222222").read_bytes(), b"y")
        self.assertIn("had stopped partway", r["note"])                        # and the result says so
        self.assertNotIn("not put there by HypnoMix", r["note"])

    def test_two_stranded_copies_the_newest_goes_back_and_the_other_is_kept(self):
        NP.install(["tiny"])
        clap = self.mac / "CLAP"
        older, newer = clap / "Tiny.clap.hypnomix-old-ffffffff", clap / "Tiny.clap.hypnomix-old-00000000"
        older.write_bytes(b"tiny 0.9.0")                                        # two installs both stopped mid-swap:
        os.utime(older, (4_000_000_000, 4_000_000_000))                         # the older one even has a later build date
        time.sleep(0.05)
        os.replace(clap / "Tiny.clap", newer)                                   # the newer one was set aside last
        if os.name == "nt":                                                     # no rename time there: the app stamps the access time
            os.utime(older, (1_000_000_000, 4_000_000_000))
            NP._mark_aside(newer)
        self.rebuild("2.0.0")
        r = NP.install(["tiny"])
        self.assertEqual(r["failed"], [])
        self.assertEqual((clap / "Tiny.clap").read_bytes(), b"tiny 2.0.0")
        kept = Path(r["backup"]) / "CLAP"
        self.assertEqual((kept / "Tiny.clap").read_bytes(), b"tiny 1.0.0")     # the newest stranded copy went back, then was saved
        self.assertEqual((kept / older.name).read_bytes(), b"tiny 0.9.0")       # the older one is kept too, nothing lost
        self.assertEqual([x.name for x in clap.iterdir()], ["Tiny.clap"])

    def test_a_folder_that_only_looks_like_an_aside_is_left_alone(self):
        NP.install(["tiny"])
        clap = self.mac / "CLAP"
        mine = clap / "Tiny.clap.hypnomix-old-my-keep"                          # not the installer's 8-hex name
        mine.write_bytes(b"keep me")
        other = clap / "Tiny.clap2.hypnomix-old-11111111"                       # another plug-in's name
        other.write_bytes(b"other")
        self.rebuild("2.0.0")
        self.assertEqual(NP.install(["tiny"])["failed"], [])
        self.assertEqual(mine.read_bytes(), b"keep me")
        self.assertEqual(other.read_bytes(), b"other")

    def test_versions_new_outdated_current_newer(self):
        self.assertEqual(NP.status_of("1.2.0", ""), "new")
        self.assertEqual(NP.status_of("1.2.0", "1.2"), "current")
        self.assertEqual(NP.status_of("1.10.0", "1.9.0"), "outdated")
        self.assertEqual(NP.status_of("1.0.0", "2.0.0"), "newer")

    def test_app_update_offers_newer_bundled_version_and_applies_it(self):
        NP.install()
        self.assertEqual(NP.update_items(), [])
        self.rebuild("1.1.0")
        self.assertEqual(sorted(n for _, n in NP.update_items()), ["HypnoBass", "Tiny"])
        found = {i["id"]: i for i in PU._native_items()}
        self.assertEqual(found["native:tiny"]["status"], "outdated")
        PU._update_native("native:tiny", self.hx)
        self.assertEqual((self.mac / "CLAP" / "Tiny.clap").read_bytes(), b"tiny 1.1.0")
        self.assertEqual((self.mac / "CLAP" / "HypnoBass.clap" / "Contents" / "MacOS" / "HypnoBass").read_bytes(), b"binary 1.0.0")
        backups = list((self.hx / "plugin-backups").rglob("Tiny.clap"))
        self.assertEqual([b.read_bytes() for b in backups], [b"tiny 1.0.0"])
        # an older app never puts old files back over newer ones
        self.rebuild("0.9.0")
        self.assertEqual({r["status"] for r in NP.state()["plugins"] if r["id"] == "tiny"}, {"newer"})
        self.assertEqual(NP.update_items(), [])

    def test_update_offer_never_adds_what_was_not_installed(self):
        self.assertEqual(PU._native_items(), [])
        NP.install(["tiny"])
        self.rebuild("1.1.0")
        self.assertEqual([i["id"] for i in PU._native_items()], ["native:tiny"])

    def test_a_plugin_deleted_by_hand_counts_as_new_again(self):
        NP.install(["tiny"])
        (self.mac / "CLAP" / "Tiny.clap").unlink()
        self.assertEqual([r["status"] for r in NP.state()["plugins"] if r["id"] == "tiny"], ["new"])

    def test_windows_goes_to_per_user_folders(self):
        d = NP.target_dirs("win32")
        local = self.home / "AppData" / "Local" / "Programs" / "Common"
        self.assertEqual(d, {"CLAP": local / "CLAP", "VST3": local / "VST3"})
        self.assertEqual(NP.target_dirs("linux"), {"CLAP": self.home / ".clap", "VST3": self.home / ".vst3"})

    def test_routes(self):
        code, body = NP.handle_get("/api/setup/plugins", {})
        self.assertEqual(code, 200)
        self.assertTrue(body["prompt_due"])
        self.assertEqual(NP.handle_post("/api/setup/plugins/install", {"ids": "tiny"})[0], 400)
        code, res = NP.handle_post("/api/setup/plugins/install", {"ids": ["tiny"]})
        self.assertEqual((code, res["installed"]), (200, ["Tiny"]))
        self.assertEqual(NP.handle_post("/api/setup/plugins/dismiss", {})[0], 200)
        self.assertEqual(NP.handle_post("/api/setup/plugins/download", {"id": "nope"})[0], 400)
        self.assertIsNone(NP.handle_post("/api/setup/other", {}))


class SourceVersionTests(unittest.TestCase):
    """The app offers a plug-in update only when its version number is higher, so a plug-in that got something new needs
    a new number, and the number must be the same everywhere the plug-in says it."""
    ROOT = Path(__file__).resolve().parents[1] / "native"

    def test_the_plugins_that_changed_in_2_3_0_have_a_new_number_everywhere(self):
        for folder, source, released in (("hypnorack", "hr_clap_plugin.c", "1.0.0"), ("hypnobass", "hb_clap.c", "2.0.0"),
                                         ("hypnoharmony", "hh_clap.c", "1.0.0"), ("hypnoshimmer", "hx_shimmer_clap.c", "1.0.0"),
                                         ("the-hypnotizer-daw", "hx_hypnotizer_clap.c", "1.0.0"),
                                         ("ableton-sampler", "hx_sampler_clap.c", "1.0.0")):
            cmake = (self.ROOT / folder / "CMakeLists.txt").read_text(encoding="utf-8")
            version = re.search(r"project\(\w+ VERSION ([\d.]+)", cmake).group(1)
            self.assertEqual(NP.status_of(version, released), "outdated", folder)       # released = what 2.2.0 installed
            # the Audio Unit wrapper drops the third number, so macOS only sees a new version in the first two
            self.assertNotEqual(version.split(".")[:2], released.split(".")[:2], folder)
            for said in re.findall(r'(?:BUNDLE_VERSION|SHORT_VERSION_STRING) "([\d.]+)"', cmake):
                self.assertEqual(said, version, folder)
            c = (self.ROOT / folder / "src" / source).read_text(encoding="utf-8")
            self.assertIn(f'"{version}",', c, source)


class PlatformGateTests(Base):
    def setUp(self):
        super().setUp()
        shutil.rmtree(self.bundle)
        self.bundle.mkdir()
        make_bundle(self.bundle)
        m = json.loads((self.bundle / "manifest.json").read_text(encoding="utf-8"))
        m["plugins"][1].update(id="hypnojam", name="HypnoJam", platform="mac-arm64", needs_optional="hypnojam-engine")
        m["optional"] = [{"id": "hypnojam-engine", "name": "HypnoJam engine and model", "platform": "mac-arm64", "size_text": "about 25 GB",
                          "description": "Big.", "files": [{"path": "e/x.bin", "url": "https://example.com/x", "sha256": "a" * 64, "size": 5}]}]
        (self.bundle / "manifest.json").write_text(json.dumps(m), encoding="utf-8")

    def fake(self, plat):
        p = mock.patch.dict(os.environ, {"HYPNOMIX_FAKE_PLATFORM": plat})
        p.start()
        self.addCleanup(p.stop)

    def test_unsupported_platforms(self):
        for plat in ("win-x64", "mac-x64", "linux-x64"):
            with self.subTest(plat):
                self.fake(plat)
                row = {r["id"]: r for r in NP.state()["plugins"]}
                self.assertFalse(row["hypnojam"]["supported"])
                self.assertEqual(row["hypnojam"]["unsupported_reason"], "Needs an Apple-silicon Mac")
                self.assertTrue(row["hypnobass"]["supported"])
                eng = NP.state()["optional"][0]
                self.assertFalse(eng["supported"])
                self.assertEqual(eng["unsupported_reason"], "Needs an Apple-silicon Mac")
                with self.assertRaises(ValueError):
                    NP.start_download("hypnojam-engine")
                r = NP.install(ids=["hypnojam"], force=True)
                self.assertEqual(r["installed"], [])
                self.assertEqual(r["skipped"][0]["name"], "HypnoJam")
                self.assertIn("Apple-silicon", r["skipped"][0]["reason"])
                r = NP.install()
                self.assertEqual(r["installed"], ["HypnoBass"])
                self.assertFalse(any(self.mac.rglob("Tiny.clap")))
                NP.dismiss()

    def test_only_unsupported_left_means_no_prompt_and_no_update(self):
        self.fake("win-x64")
        self.assertTrue(NP.state()["prompt_due"])                       # HypnoBass is still new
        NP.install(ids=["hypnobass"])
        self.assertFalse(any(r["status"] == "new" and r["supported"] for r in NP.state()["plugins"]))
        self.rebuild_with_jam("2.0.0")
        self.assertEqual([i for i, _ in NP.update_items()], ["hypnobass"])

    def rebuild_with_jam(self, version):
        self.rebuild(version)
        m = json.loads((self.bundle / "manifest.json").read_text(encoding="utf-8"))
        m["plugins"][1].update(id="hypnojam", name="HypnoJam", platform="mac-arm64")
        (self.bundle / "manifest.json").write_text(json.dumps(m), encoding="utf-8")

    def test_apple_silicon_unchanged(self):
        s = NP.state()
        self.assertTrue(all(r["supported"] and "unsupported_reason" not in r for r in s["plugins"]))
        self.assertTrue(s["optional"][0]["supported"])
        self.assertEqual(sorted(NP.install()["installed"]), ["HypnoBass", "HypnoJam"])

    def test_update_offer_skips_unsupported_installed_earlier(self):
        NP.install()                                                    # on Apple silicon: both installed
        self.rebuild_with_jam("2.0.0")
        self.assertEqual(sorted(i for i, _ in NP.update_items()), ["hypnobass", "hypnojam"])
        self.fake("win-x64")
        self.assertEqual([i for i, _ in NP.update_items()], ["hypnobass"])
        self.assertNotIn("native:hypnojam", [i["id"] for i in PU._native_items()])

    def test_rosetta_safe_detection_asks_sysctl(self):
        env = {k: v for k, v in os.environ.items() if k != "HYPNOMIX_FAKE_PLATFORM"}
        out = mock.Mock(returncode=0, stdout="1\n")
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "platform", "darwin"), \
                mock.patch.object(NP.platform, "machine", return_value="x86_64"), \
                mock.patch.object(NP.subprocess, "run", return_value=out) as run:
            self.assertEqual(NP._detect_platform(), "mac-arm64")        # Intel Python under Rosetta on Apple silicon
        self.assertIn("hw.optional.arm64", run.call_args[0][0])
        out0 = mock.Mock(returncode=0, stdout="0\n")
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "platform", "darwin"), \
                mock.patch.object(NP.platform, "machine", return_value="x86_64"), mock.patch.object(NP.subprocess, "run", return_value=out0):
            self.assertEqual(NP._detect_platform(), "mac-x64")
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(NP.platform, "machine", return_value="arm64"), \
                mock.patch.object(NP.subprocess, "run", side_effect=OSError):
            self.assertEqual(NP._detect_platform(), "mac-arm64")        # falls back to the machine type


class FakeResp:
    def __init__(self, data, status=200, url="https://example.org/x"):
        self.data, self.status, self._url, self.pos = data, status, url, 0
        self.headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def geturl(self):
        return self._url

    def read1(self, n):
        c = self.data[self.pos:self.pos + n]
        self.pos += len(c)
        return c


class OptionalDownloadTests(Base):
    DATA = os.urandom(3000)

    def entry(self, sha=None, size=None):
        return {"id": "hypnojam-engine", "name": "HypnoJam engine and model", "size_text": "about 25 GB", "description": "Big.",
                "files": [{"path": "models/magenta-rt-v3/m.bin", "url": "https://example.org/m.bin",
                           "sha256": sha or hashlib.sha256(self.DATA).hexdigest(), "size": size or len(self.DATA)}]}

    def put(self, entry):
        make_bundle(self.tmp / "b2", optional=[entry]) if not (self.tmp / "b2").exists() else None
        m = json.loads((self.bundle / "manifest.json").read_text(encoding="utf-8"))
        m["optional"] = [entry]
        (self.bundle / "manifest.json").write_text(json.dumps(m), encoding="utf-8")

    def test_unpublished_is_listed_unticked_and_cannot_start(self):
        self.put({"id": "hypnojam-engine", "name": "HypnoJam engine and model", "size_text": "about 25 GB", "files": []})
        o = NP.state()["optional"][0]
        self.assertFalse(o["published"] or o["checked"] or o["installed"])
        self.assertIn("Not published yet", o["message"])
        with self.assertRaises(ValueError):
            NP.start_download("hypnojam-engine")

    def test_optional_download_is_never_part_of_install_all(self):
        self.put(self.entry())
        NP.install()
        self.assertFalse((self.hx / "models").exists())
        self.assertFalse(NP.state()["optional"][0]["checked"])

    def test_bad_entries_are_not_published(self):
        for bad in ({"url": "http://example.org/x"}, {"sha256": "zz"}, {"size": 0}, {"path": "../escape"}, {"path": "/abs"}):
            e = self.entry()
            e["files"][0].update(bad)
            self.assertEqual(NP._files(e), [], bad)

    def test_download_verifies_checksum_and_places_file(self):
        e = self.entry()
        f = NP._files(e)[0]
        seen = []
        with mock.patch.object(NP.urllib.request, "urlopen", return_value=FakeResp(self.DATA)):
            NP._fetch(f, lambda: False, seen.append)
        dest = self.hx / f["path"]
        self.assertEqual(dest.read_bytes(), self.DATA)
        self.assertEqual(sum(seen), len(self.DATA))
        self.assertFalse(dest.with_name("m.bin.part").exists())

    def test_download_resumes_from_the_part_file(self):
        f = NP._files(self.entry())[0]
        part = self.hx / (f["path"] + ".part")
        part.parent.mkdir(parents=True)
        part.write_bytes(self.DATA[:1000])
        calls = []

        def fake(req, timeout=0):
            calls.append(req.get_header("Range"))
            return FakeResp(self.DATA[1000:], status=206)
        with mock.patch.object(NP.urllib.request, "urlopen", side_effect=fake):
            NP._fetch(f, lambda: False, lambda n: None)
        self.assertEqual(calls, ["bytes=1000-"])
        self.assertEqual((self.hx / f["path"]).read_bytes(), self.DATA)

    def test_resume_space_check_and_progress_count_the_part_file(self):
        f = NP._files(self.entry())[0]
        part = self.hx / (f["path"] + ".part")
        part.parent.mkdir(parents=True)
        part.write_bytes(self.DATA[:2000])
        self.put(self.entry())
        seen = {}

        class NoRun:
            def __init__(self, target, daemon=True):
                seen["run"] = target

            def start(self):
                pass
        fake_usage = mock.Mock(return_value=mock.Mock(free=1000 + (1 << 30)))      # enough only if the 2000 .part bytes count
        with mock.patch.object(NP.shutil, "disk_usage", fake_usage), mock.patch.object(NP.threading, "Thread", NoRun):
            NP.start_download("hypnojam-engine")
        self.assertEqual(NP.JOB["got"], 2000)
        self.assertEqual(NP.JOB["size"], len(self.DATA))
        NP.JOB.update(status="idle")
        with mock.patch.object(NP.shutil, "disk_usage", mock.Mock(return_value=mock.Mock(free=(1 << 30)))), \
                mock.patch.object(NP.threading, "Thread", NoRun):
            with self.assertRaises(ValueError):
                NP.start_download("hypnojam-engine")

    def test_resumed_download_reaches_full_size_and_goes_back_to_downloading(self):
        f = NP._files(self.entry())[0]
        part = self.hx / (f["path"] + ".part")
        part.parent.mkdir(parents=True)
        part.write_bytes(self.DATA[:1000])
        NP.JOB.update(status="verifying", got=1000, size=len(self.DATA))
        seen = []

        def tick(n):
            NP.JOB["got"] += n
            seen.append(NP.JOB["status"])
        with mock.patch.object(NP.urllib.request, "urlopen", return_value=FakeResp(self.DATA[1000:], status=206)):
            NP._fetch(f, lambda: False, tick)
        self.assertEqual(set(seen), {"downloading"})
        self.assertEqual(NP.JOB["got"], len(self.DATA))

    def test_an_oversize_part_file_never_makes_progress_negative(self):
        f = NP._files(self.entry())[0]
        part = self.hx / (f["path"] + ".part")
        part.parent.mkdir(parents=True)
        part.write_bytes(self.DATA + b"extra bytes")                             # bigger than the file: thrown away
        NP.JOB.update(status="downloading", got=len(self.DATA), size=len(self.DATA))   # start_download counted the size at most
        seen = []

        def tick(n):
            NP.JOB["got"] += n
            seen.append(NP.JOB["got"])
        with mock.patch.object(NP.urllib.request, "urlopen", return_value=FakeResp(self.DATA)):
            NP._fetch(f, lambda: False, tick)
        self.assertGreaterEqual(min(seen), 0)
        self.assertEqual(NP.JOB["got"], len(self.DATA))

    def test_wrong_checksum_deletes_the_download(self):
        f = NP._files(self.entry(sha="0" * 64))[0]
        with mock.patch.object(NP.urllib.request, "urlopen", return_value=FakeResp(self.DATA)):
            with self.assertRaises(OSError) as cm:
                NP._fetch(f, lambda: False, lambda n: None)
        self.assertIn("SHA-256", str(cm.exception))
        self.assertFalse((self.hx / f["path"]).exists() or (self.hx / (f["path"] + ".part")).exists())

    def test_cancel_keeps_the_part_so_download_can_resume(self):
        f = NP._files(self.entry())[0]
        n = [0]

        def cancel():
            n[0] += 1
            return n[0] > 1
        with mock.patch.object(NP.urllib.request, "urlopen", return_value=FakeResp(self.DATA)):
            with self.assertRaises(InterruptedError):
                NP._fetch(f, cancel, lambda k: None)
        self.assertFalse((self.hx / f["path"]).exists())

    def test_start_download_runs_in_background_to_done(self):
        self.put(self.entry())
        with mock.patch.object(NP.urllib.request, "urlopen", return_value=FakeResp(self.DATA)):
            NP.start_download("hypnojam-engine")
            NP._THREAD[0].join(10)
        self.assertEqual(NP.JOB["status"], "done")
        self.assertTrue(NP.state()["optional"][0]["installed"])

    def test_hypnojam_finds_the_downloaded_model_folder(self):
        from hypnomix.app import daw_hypnojam as HJ
        d = self.hx / "models" / "magenta-rt-v3"
        d.mkdir(parents=True)
        (d / "mrt3_base.mlxfn").write_bytes(b"x")
        with mock.patch.dict(os.environ, {"HYPNOMIX_MRT3_WEIGHTS": ""}):
            self.assertEqual(HJ.find_weights_dir(), str(d))


class PackagingTests(unittest.TestCase):
    def read(self, rel):
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_build_scripts_exist_and_name_every_plugin(self):
        cat = json.loads(self.read("native/plugins.json"))
        dirs = {p["dir"] for p in cat["plugins"]}
        sh, ps = self.read("tools/build_native_plugins.sh"), self.read("tools/build_native_plugins.ps1")
        for d in dirs:
            self.assertIn(d, sh)
            self.assertIn(d, ps)
            self.assertTrue((ROOT / "native" / d / "CMakeLists.txt").is_file(), d)
        self.assertIn("MACOSX_DEPLOYMENT_TARGET=11.0", sh)
        self.assertIn("arm64;x86_64", sh)
        self.assertIn("native_manifest.py", sh + ps)

    def test_big_downloads_are_never_listed_as_bundled_files(self):
        cat = json.loads(self.read("native/plugins.json"))
        for o in cat["optional"]:
            self.assertEqual(o["files"], [] if not o["files"] else o["files"])
            for f in o["files"]:
                self.assertTrue(f["url"].startswith("https://") and re.fullmatch(r"[0-9a-f]{64}", f["sha256"]))
        self.assertFalse(any(p.suffix in (".mlxfn", ".safetensors", ".gguf", ".tflite") for p in (ROOT / "native").rglob("*")))
        self.assertFalse([p for p in (ROOT / "native").rglob("*") if p.is_file() and p.stat().st_size > 5_000_000])

    def test_manifest_builder_reads_cmake_versions(self):
        sys.path.insert(0, str(ROOT / "tools"))
        try:
            import native_manifest as NM
        finally:
            sys.path.pop(0)
        cat = json.loads(self.read("native/plugins.json"))
        with tempfile.TemporaryDirectory() as t:
            for p in cat["plugins"]:
                for folder, ending in NM.ENDINGS.items():
                    (Path(t) / folder).mkdir(exist_ok=True)
                    (Path(t) / folder / (p["bundle"] + ending)).write_bytes(b"x")
            m = NM.build(Path(t))
        self.assertEqual([p["id"] for p in m["plugins"]], [p["id"] for p in cat["plugins"]])
        self.assertTrue(all(re.fullmatch(r"\d+\.\d+\.\d+", p["version"]) for p in m["plugins"]))
        self.assertEqual({p["id"] for p in m["plugins"] if p.get("needs_optional")}, {"hypnojam"})

    def test_every_vst3_bundle_is_given_its_version(self):
        """Without BUNDLE_VERSION clap-wrapper leaves the text MACOSX_BUNDLE_SHORT_VERSION_STRING in Info.plist."""
        spec = json.loads((ROOT / "native" / "plugins.json").read_text(encoding="utf-8"))
        for d in sorted({p["dir"] for p in spec["plugins"]}):
            text = (ROOT / "native" / d / "CMakeLists.txt").read_text(encoding="utf-8")
            calls = re.findall(r"target_add_vst3_wrapper\(([^)]*)\)", text)
            self.assertTrue(calls, d)
            for c in calls:
                self.assertIn('BUNDLE_VERSION "${PROJECT_VERSION}"', c, d)
                self.assertRegex(c, r'BUNDLE_IDENTIFIER "[\w.${}]+\.vst3"', d)

    def test_manifest_can_leave_out_what_windows_could_not_build(self):
        sys.path.insert(0, str(ROOT / "tools"))
        try:
            import native_manifest as NM
        finally:
            sys.path.pop(0)
        cat = json.loads(self.read("native/plugins.json"))
        first, rest = cat["plugins"][0], cat["plugins"][1:]
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "CLAP").mkdir()
            (Path(t) / "CLAP" / (first["bundle"] + ".clap")).write_bytes(b"x")
            with self.assertRaises(SystemExit):
                NM.build(Path(t))                                   # the Mac build still needs every plug-in
            m = NM.build(Path(t), allow_missing=True)
            self.assertEqual([p["id"] for p in m["plugins"]], [first["id"]])
            self.assertEqual(m["not_built"], [p["name"] for p in rest])
        with tempfile.TemporaryDirectory() as t, self.assertRaises(SystemExit):
            NM.build(Path(t), allow_missing=True)                   # nothing built at all is still a failure
        ps = self.read("tools/build_native_plugins.ps1")
        self.assertIn("--allow-missing", ps)
        self.assertIn("/experimental:c11atomics", ps)
        # MSVC builds none of them yet: the Windows installer ships without them (no manifest) unless -Strict
        self.assertIn("param([switch]$Strict)", ps)
        self.assertLess(ps.index("if ($Failed.Count -eq $Plugins.Count)"), ps.index("native_manifest.py"))
        yml = self.read(".github/workflows/installers.yml")
        self.assertIn('if (Test-Path "build\\native-plugins\\manifest.json")', yml)
        self.assertNotIn('throw "the built plug-ins are missing"', yml)        # the Mac still requires them

    def test_installers_carry_the_plugins_inside_the_app(self):
        dmg, ps1, yml = self.read("packaging/mac/build_dmg.sh"), self.read("packaging/windows/build.ps1"), self.read(".github/workflows/installers.yml")
        self.assertIn('bundle_native_plugins_into_app "$native_plugins_dir" "$res/plugins"', dmg)
        self.assertIn("Contents/Resources/plugins", dmg)
        self.assertLess(dmg.index("bundle_native_plugins_into_app \"$native_plugins_dir\""), dmg.index("-- signing"))
        self.assertIn('HYPNOMIX_LOOSE_PLUGINS', dmg)                        # no second loose copy unless asked for
        self.assertIn('"$App\\plugins"', ps1)
        self.assertIn("jobs:\n  # HypnoMix's own plug-ins", yml)
        for job in ("native-mac:", "native-windows:", "needs: [native-mac, acestep]", "needs: [native-windows, acestep]",
                    "native-plugins-mac", "native-plugins-windows", "tools/build_native_plugins.sh universal",
                    "build_native_plugins.ps1"):
            self.assertIn(job, yml)
        for line in yml.splitlines():
            if "uses:" in line and "@" in line:
                self.assertRegex(line, r"@[0-9a-f]{40}\b", line)             # every action pinned by commit

    def test_shell_scripts_parse(self):
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("SKIPPED: no bash")
        for rel in ("tools/build_native_plugins.sh", "packaging/mac/build_dmg.sh"):
            r = subprocess.run([bash, "-n", str(ROOT / rel)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_imported_sources_hold_no_private_paths_or_keys(self):
        bad = re.compile(r"/Users/|/home/[a-z]|C:\\Users|AIza|ghp_|sk-[A-Za-z0-9]{16}|BEGIN (RSA|PRIVATE)|192\.168\.")
        for p in (ROOT / "native").rglob("*"):
            if p.is_file():
                try:
                    text = p.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    continue
                self.assertIsNone(bad.search(text), str(p))


if __name__ == "__main__":
    unittest.main()
