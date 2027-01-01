"""Ye Chopper (Vibe Audio, MIT) in the Store (hypnomix/store/catalogue.json), Browser (js/foss_catalog.js), and
plug-in descriptions (hypnomix/app/daw_plugins.py).

Ye Chopper v1.0.0 (github.com/Phillmeeh/ye-chopper, MIT) ships a single macOS zip containing arm64-only VST3 and AU
bundles (`Ye-Chopper-v1.0.0-macOS/Ye Chopper.vst3` and `Ye-Chopper-v1.0.0-macOS/Ye Chopper.component`). There is no
Intel Mac, Windows, or Linux binary release. The catalogue pins the exact v1.0.0 URL and SHA-256 digest.

The last class re-reads the release from GitHub when HYPNOMIX_LIVE_STORE=1.
"""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

from hypnomix.app import daw_plugins as P
from hypnomix.store import catalogue as C
from hypnomix.store import install as I
from tests import _timeouts

REPO = Path(__file__).resolve().parent.parent
CATALOGUE = REPO / "hypnomix" / "store" / "catalogue.json"
DAW = REPO / "hypnomix" / "app" / "daw"
GH_REPO = "Phillmeeh/ye-chopper"
TAG = "v1.0.0"
ASSET_NAME = "Ye-Chopper-v1.0.0-macOS-VST3-AU.zip"
EXPECTED_URL = f"https://github.com/{GH_REPO}/releases/download/{TAG}/{ASSET_NAME}"
EXPECTED_BYTES = 11054561
EXPECTED_SHA256 = "658b2ea0798ab98459ab157a34426bd2101427b54e380cef15e6b9b982c9ff81"


def _run_node(script):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    res = subprocess.run([node, "-"], input=script, capture_output=True, text=True, encoding="utf-8",
                         timeout=_timeouts.scaled(20))
    if res.returncode != 0:
        raise AssertionError(f"node failed ({res.returncode}):\n{res.stdout}\n{res.stderr}")
    return json.loads(res.stdout.strip())


class YeChopperCatalogue(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = CATALOGUE.read_text(encoding="utf-8")
        cls.data = json.loads(cls.raw)
        cls.items = cls.data["items"]
        cls.item = next((it for it in cls.items if it["id"] == "ye-chopper"), None)

    def test_catalogue_is_valid_and_has_121_unique_items(self):
        self.assertEqual(C.validate(self.data), [])
        ids = [it["id"] for it in self.items]
        self.assertEqual(len(ids), len(set(ids)), "duplicate ids in the catalogue")
        self.assertEqual(len(self.items), 121)
        self.assertEqual(C.load()["version"], self.data["version"])

    def test_ye_chopper_metadata_and_pinned_source(self):
        it = self.item
        self.assertIsNotNone(it, "ye-chopper missing from catalogue.json")
        for k in C.REQUIRED + ("size", "category", "tags", "daws", "plugin_type", "order", "note"):
            self.assertIn(k, it)
            self.assertNotIn(it[k], ("", None, [], {}), k)

        self.assertEqual(it["name"], "Ye Chopper")
        self.assertEqual(it["vendor"], "Vibe Audio")
        self.assertEqual(it["kind"], "instrument")
        self.assertEqual(it["category"], "instrument")
        self.assertEqual(it["plugin_type"], "Instrument & Sampler")
        self.assertEqual(C.plugin_type_of(it), "Instrument & Sampler")
        self.assertEqual(it["licence"], "MIT")
        self.assertIs(it["open_source"], True)
        self.assertEqual(it["formats"], ["VST3", "AU"])
        self.assertEqual(it["method"], "bundles")
        self.assertIs(it["macos_arm64"], True)
        self.assertEqual(it["homepage"], f"https://github.com/{GH_REPO}")
        self.assertEqual(it["daws"], ["Ableton Live", "REAPER", "HypnoDAW"])
        self.assertIsInstance(it["order"], int)
        self.assertNotIsInstance(it["order"], bool)
        self.assertTrue(1 <= it["order"] <= 100)
        self.assertTrue(it["about"].endswith("."))
        self.assertLessEqual(len(it["note"]), C.TEXT_MAX["note"])
        self.assertEqual(it["tags"], [t.lower() for t in it["tags"]])
        self.assertEqual(len(it["tags"]), len(set(it["tags"])))
        self.assertTrue({"instrument", "sampler", "slicer", "chopper"} <= set(it["tags"]))

        # Pinned URL and SHA-256 verification
        src = it["source"]
        self.assertEqual(src["type"], "url")
        self.assertEqual(src["url"], EXPECTED_URL)
        self.assertEqual(src["version"], "1.0.0")
        self.assertEqual(src["sha256"], EXPECTED_SHA256)
        self.assertEqual(C.verification(it), "pinned")

        resolved = I.resolve(it)
        self.assertEqual(resolved["url"], EXPECTED_URL)
        self.assertEqual(resolved["version"], "1.0.0")
        self.assertEqual(resolved["filename"], ASSET_NAME)
        self.assertEqual(resolved["sha256"], EXPECTED_SHA256)

    def test_size_matches_upstream_bytes(self):
        listed = C.size_bytes(self.item)
        self.assertEqual(EXPECTED_BYTES, 11054561)
        self.assertLessEqual(abs(listed - EXPECTED_BYTES), 600_000, (listed, EXPECTED_BYTES))

    def test_platform_honesty_and_macos_only_availability(self):
        it = self.item
        self.assertIn("Apple silicon only", it["note"])
        self.assertIn("arm64-only", it["note"])
        self.assertIn("no Intel Mac, Windows or Linux build", it["note"])
        self.assertIn("Not notarised", it["note"])

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HYPNOMIX_STORE_ROOT", None)
            self.assertTrue(I.item_supported(it, platform="darwin"))
            self.assertFalse(I.item_supported(it, platform="win32"))
            self.assertFalse(I.item_supported(it, platform="linux"))

    def test_search_finds_ye_chopper(self):
        self.assertEqual([it["id"] for it in C.search(C.items(), q="ye chopper")], ["ye-chopper"])
        self.assertIn("ye-chopper", [it["id"] for it in C.search(C.items(), tag="chopper")])
        self.assertIn("ye-chopper", [it["id"] for it in C.search(C.items(), q="vibe audio")])


class YeChopperInstallLayout(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hypnomix-ye-chopper-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = self.tmp / "store-root"
        self.root.mkdir()
        p = mock.patch.dict(os.environ, {"HYPNOMIX_STORE_ROOT": str(self.root)})
        p.start()
        self.addCleanup(p.stop)

    def test_archive_layout_installs_vst3_and_au_and_uninstalls_cleanly(self):
        """A synthetic zip with the exact upstream folder structure installs VST3 + AU bundles and ignores __MACOSX."""
        stage = self.tmp / "stage"
        top = stage / "Ye-Chopper-v1.0.0-macOS"
        for bname in ("Ye Chopper.vst3", "Ye Chopper.component"):
            b = top / bname
            (b / "Contents" / "MacOS").mkdir(parents=True)
            (b / "Contents" / "MacOS" / "Ye Chopper").write_text("stub", encoding="utf-8")
            (b / "Contents" / "Info.plist").write_text("<plist/>", encoding="utf-8")
        (top / "INSTALL_MACOS.txt").write_text("install guide", encoding="utf-8")
        (top / "Ye_Chopper_Manual_Zine.pdf").write_bytes(b"%PDF-1.4\n")
        junk = stage / "__MACOSX" / "Ye-Chopper-v1.0.0-macOS" / "Ye Chopper.vst3" / "Contents"
        junk.mkdir(parents=True)
        (junk / "Info.plist").write_text("<plist/>", encoding="utf-8")

        zpath = self.tmp / ASSET_NAME
        with zipfile.ZipFile(zpath, "w") as z:
            for p in sorted(stage.rglob("*")):
                z.write(p, p.relative_to(stage))
        zsha = hashlib.sha256(zpath.read_bytes()).hexdigest()

        item = C.get("ye-chopper")
        info = dict(I.resolve(item), sha256=zsha)
        entry = I.install(item, archive=zpath, info=info)
        self.assertTrue(entry["sha256_checked"])
        self.assertEqual(entry["method"], "bundles")
        self.assertEqual(entry["formats"], ["AU", "VST3"])
        names = sorted(Path(p).name for p in entry["paths"])
        self.assertEqual(names, ["Ye Chopper.component", "Ye Chopper.vst3"])
        for p in entry["paths"]:
            self.assertTrue(Path(p).is_dir(), p)

        gone = I.uninstall("ye-chopper")
        self.assertEqual(sorted(Path(p).name for p in gone), ["Ye Chopper.component", "Ye Chopper.vst3"])
        for p in gone:
            self.assertFalse(Path(p).exists(), p)


class YeChopperBrowserAndPlugins(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        script = f"""
const fs = require('fs');
global.window = global;
global.HX = {{}};
eval(fs.readFileSync({json.dumps(str(DAW / 'js/mock.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(DAW / 'js/foss_catalog.js'))}, 'utf8'));
console.log(JSON.stringify(HX.BROWSER));
"""
        cls.browser = _run_node(script)

    def test_ye_chopper_in_browser_with_clean_metadata(self):
        found = [it for it in self.browser["items"]["inst"] if it.get("storeId") == "ye-chopper"]
        self.assertEqual(len(found), 1)
        row = found[0]
        self.assertEqual(row["name"], "Ye Chopper")
        self.assertEqual(row["cat"], "Samplers & SFZ Players")
        self.assertEqual(row["vendor"], "Vibe Audio")
        self.assertEqual(row["license"], "MIT")
        self.assertIs(row["foss"], True)
        self.assertEqual(row["type"], "Free / Open Source")
        self.assertIn("MIT", row["sub"])

    def test_ye_chopper_in_daw_plugins_known(self):
        self.assertIn("ye-chopper", P.KNOWN)
        for name in ("Ye Chopper", "YeChopper"):
            what, src = P.describe({"name": name, "typeLabel": "VST3", "category": ""})
            self.assertEqual(src, "store", name)
            self.assertTrue(1 <= len(what.split()) <= 3, (name, what))


class YeChopperRepoRules(unittest.TestCase):
    def test_no_banned_names_home_paths_or_old_spellings(self):
        from tests.test_repo_rules import home_paths_in, names_in, old_names_left, reader_text

        for rel in (
            "hypnomix/store/catalogue.json",
            "hypnomix/app/daw/js/foss_catalog.js",
            "hypnomix/app/daw_plugins.py",
            "tests/test_ye_chopper_store.py",
        ):
            text = (REPO / rel).read_text(encoding="utf-8")
            self.assertEqual(names_in(text), set(), f"banned name in {rel}")
            self.assertEqual(home_paths_in(text), [], f"home path in {rel}")
            self.assertEqual(old_names_left(reader_text(rel, text)), 0, f"old spelling in {rel}")


@unittest.skipUnless(os.environ.get("HYPNOMIX_LIVE_STORE") == "1",
                     "SKIPPED: the release was NOT re-read from GitHub: set HYPNOMIX_LIVE_STORE=1")
class YeChopperLiveRelease(unittest.TestCase):
    def test_the_release_still_has_exact_asset_size_and_digest(self):
        req = urllib.request.Request(f"https://api.github.com/repos/{GH_REPO}/releases/tags/{TAG}",
                                     headers={"Accept": "application/vnd.github+json", "User-Agent": "hypnomix-tests"})
        with urllib.request.urlopen(req, timeout=30) as r:
            rel = json.load(r)
        asset = next((a for a in rel["assets"] if a["name"] == ASSET_NAME), None)
        self.assertIsNotNone(asset, ASSET_NAME)
        self.assertEqual(asset["size"], EXPECTED_BYTES)
        self.assertEqual(asset["browser_download_url"], EXPECTED_URL)
        self.assertEqual(asset.get("digest"), f"sha256:{EXPECTED_SHA256}")


if __name__ == "__main__":
    unittest.main()
