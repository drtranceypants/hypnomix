"""The SuperDuper DSP plug-ins in the Store (hypnomix/store/catalogue.json) and the Browser (js/foss_catalog.js).

SuperDuper DSP (github.com/fortunto2/superduper-dsp, MIT) publishes one zip per plug-in and platform. Its v0.23.0 release
was read from the GitHub releases API when these entries were added; REAL_ASSETS below is that release's file list for
the plug-ins the Store carries (name -> size in bytes). Each per-plug-in macOS zip holds only the .clap bundle, built for
Apple silicon: the VST3 and AU zips are wrappers that load that .clap at run time, there is no Intel Mac build, and the
Windows zip is a .clap for Windows (the Store installs plug-ins on the Mac only). So every entry installs the CLAP zip,
says CLAP only, and tells Intel Mac users before they install.

A plug-in of the collection whose name repeats a paid product's name is left out (the repository's own rules).
The last class re-reads the release from GitHub when HYPNOMIX_LIVE_STORE=1.
"""
import json
import os
import re
import shutil
import subprocess
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from hypnomix.store import catalogue as C
from hypnomix.store import install as I
from tests import _timeouts

REPO = Path(__file__).resolve().parent.parent
CATALOGUE = REPO / "hypnomix" / "store" / "catalogue.json"
DAW = REPO / "hypnomix" / "app" / "daw"
GH_REPO = "fortunto2/superduper-dsp"
TAG = "v0.23.0"

# id -> the bundle name the maker uses in its file names
EXPECTED = {
    "superduper-limiter": "SuperDuperLimiter",
    "superduper-lineq": "SuperDuperLineq",
    "superduper-multiband": "SuperDuperMultiband",
    "superduper-spectrum": "SuperDuperSpectrum",
    "superduper-saturator": "SuperDuperSaturator",
    "superduper-vocal": "SuperDuperVocal",
    "superduper-tune": "SuperDuperTune",
    "superduper-supermass": "SuperDuperSupermass",
    "superduper-double": "SuperDuperDouble",
    "superduper-vocoder": "SuperDuperVocoder",
    "superduper-midside": "SuperDuperMidSide",
    "superduper-morph": "SuperDuperMorph",
}

# The v0.23.0 release's files for these plug-ins (four each), plus the collection-wide files: name -> bytes.
# Columns: macos-arm64-au.zip, macos-arm64-vst3.zip, macos-arm64.zip (the CLAP), windows-x64.zip.
REAL_ASSETS = {}
_TABLE = """
SuperDuperDouble 95270 216477 2130333 2426656
SuperDuperLimiter 95336 216503 1964281 2227320
SuperDuperLineq 95257 216459 1958963 2222609
SuperDuperMidSide 95341 216499 1953927 2217793
SuperDuperMorph 95258 216463 2123344 2421893
SuperDuperMultiband 95380 216538 2005632 2282890
SuperDuperSaturator 95374 216532 1955319 2218458
SuperDuperSpectrum 95356 216522 1878981 2130352
SuperDuperSupermass 95374 216531 1997928 2264888
SuperDuperTune 95251 216442 2463639 2757155
SuperDuperVocal 95262 216456 1978474 2245366
SuperDuperVocoder 95340 216499 2093134 2388527
"""
for _line in _TABLE.strip().splitlines():
    _stem, _au, _vst3, _clap, _win = _line.split()
    REAL_ASSETS[f"{_stem}-0.23.0-macos-arm64-au.zip"] = int(_au)
    REAL_ASSETS[f"{_stem}-0.23.0-macos-arm64-vst3.zip"] = int(_vst3)
    REAL_ASSETS[f"{_stem}-0.23.0-macos-arm64.zip"] = int(_clap)
    REAL_ASSETS[f"{_stem}-0.23.0-windows-x64.zip"] = int(_win)
COLLECTION_FILES = (
    "superduper-dsp-0.23.0-macos-arm64.zip", "superduper-dsp-0.23.0-macos-arm64-au.zip",
    "superduper-dsp-0.23.0-macos-arm64-vst3.zip", "superduper-dsp-0.23.0-windows-x64.zip",
    "superduper-dsp-0.23.0-windows-x64-vst3.zip", "SuperDuperDSP-macos-arm64.pkg", "SuperDuperDSP-windows-x64-Setup.exe",
    "SuperDuperDSP-linux-x64.tar.gz", "SHA256SUMS-macos.txt", "SHA256SUMS-windows.txt", "SHA256SUMS-linux.txt",
)
ALL_NAMES = tuple(REAL_ASSETS) + COLLECTION_FILES


def _superduper(items):
    return [it for it in items if it["id"].startswith("superduper-")]


class SuperDuperCatalogue(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = CATALOGUE.read_text(encoding="utf-8")
        cls.data = json.loads(cls.raw)
        cls.items = _superduper(cls.data["items"])
        cls.by_id = {it["id"]: it for it in cls.items}

    def test_the_whole_catalogue_is_valid_and_ids_are_unique(self):
        self.assertEqual(C.validate(self.data), [])
        ids = [it["id"] for it in self.data["items"]]
        self.assertEqual(len(ids), len(set(ids)), "duplicate ids in the catalogue")
        self.assertEqual(len(self.data["items"]), 120)
        self.assertEqual(C.load()["version"], self.data["version"])          # the loader accepts it as shipped

    def test_exactly_the_twelve_chosen_plugins(self):
        self.assertEqual(sorted(self.by_id), sorted(EXPECTED))
        names = [it["name"] for it in self.items]
        self.assertEqual(len(names), len(set(names)))
        for it in self.items:
            self.assertRegex(it["name"], r"^SuperDuper [A-Z][A-Za-z]+$")

    def test_licence_and_fields(self):
        orders = []
        for it in self.items:
            with self.subTest(it["id"]):
                for k in C.REQUIRED + ("size", "category", "tags", "daws", "plugin_type", "order", "note"):
                    self.assertIn(k, it)
                    self.assertNotIn(it[k], ("", None, [], {}), k)
                self.assertEqual(it["licence"], "MIT")
                self.assertIs(it["open_source"], True)
                self.assertEqual(it["vendor"], "SuperDuper DSP")
                self.assertEqual(it["kind"], "effect")
                self.assertEqual(it["method"], "bundles")
                self.assertIn(it["category"], C.CATEGORIES)
                self.assertIn(it["plugin_type"], C.PLUGIN_TYPES)
                self.assertEqual(C.plugin_type_of(it), it["plugin_type"])
                self.assertIsInstance(it["order"], int)
                self.assertNotIsInstance(it["order"], bool)
                self.assertTrue(1 <= it["order"] <= 100)
                self.assertNotIn("pick", it)
                self.assertTrue(it["homepage"].startswith(f"https://github.com/{GH_REPO}/"), it["homepage"])
                self.assertTrue(it["about"].endswith("."))
                self.assertLessEqual(len(it["note"]), C.TEXT_MAX["note"])
                self.assertEqual(it["tags"], [t.lower() for t in it["tags"]])
                self.assertEqual(len(it["tags"]), len(set(it["tags"])))
                self.assertTrue({"mcp", "clap"} <= set(it["tags"]))
                orders.append(it["order"])
        self.assertEqual(len(orders), len(set(orders)), "two SuperDuper entries share an order")

    def test_platform_honesty(self):
        """CLAP only (the macOS zip holds just the .clap), Apple silicon only (no Intel build), CLAP hosts only."""
        for it in self.items:
            with self.subTest(it["id"]):
                self.assertEqual(it["formats"], ["CLAP"])
                self.assertIs(it["macos_arm64"], True)
                self.assertIn("Apple silicon only", it["note"])
                self.assertIn("no Intel Mac build", it["note"])
                self.assertIn("not notarised", it["note"])
                self.assertNotIn("Ableton Live", it["daws"])                 # Live does not load CLAP plug-ins
                self.assertEqual(it["daws"], ["REAPER", "HypnoDAW"])

    def test_store_installs_them_on_the_mac_only(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HYPNOMIX_STORE_ROOT", None)
            for it in self.items:
                self.assertTrue(I.item_supported(it, platform="darwin"), it["id"])
                self.assertFalse(I.item_supported(it, platform="win32"), it["id"])
                self.assertFalse(I.item_supported(it, platform="linux"), it["id"])

    def test_sources_resolve_to_the_newest_release_and_github_checks_the_download(self):
        for it in self.items:
            with self.subTest(it["id"]):
                s = it["source"]
                self.assertEqual(s["type"], "github")
                self.assertEqual(s["repo"], GH_REPO)
                self.assertNotIn("tag", s)                 # the newest release, checked against GitHub's digest
                self.assertNotIn("sha256", s)
                self.assertEqual(C.verification(it), "github")

    def test_every_asset_pattern_matches_exactly_the_real_macos_clap_zip(self):
        for iid, stem in EXPECTED.items():
            with self.subTest(iid):
                pat = re.compile(self.by_id[iid]["source"]["asset"])
                hits = [n for n in ALL_NAMES if pat.search(n)]
                self.assertEqual(hits, [f"{stem}-0.23.0-macos-arm64.zip"])
                # a later release of the same file still matches; the wrapper, Windows and other plug-ins' files never do
                self.assertTrue(pat.search(f"{stem}-0.24.1-macos-arm64.zip"))
                for wrong in (f"{stem}-0.24.1-macos-arm64-au.zip", f"{stem}-0.24.1-macos-arm64-vst3.zip",
                              f"{stem}-0.24.1-windows-x64.zip", f"{stem}-0.24.1-macos-x86_64.zip",
                              f"{stem}X-0.24.1-macos-arm64.zip", f"x{stem}-0.24.1-macos-arm64.zip"):
                    self.assertIsNone(pat.search(wrong), wrong)

    def test_sizes_match_the_real_files(self):
        for iid, stem in EXPECTED.items():
            real = REAL_ASSETS[f"{stem}-0.23.0-macos-arm64.zip"]
            listed = C.size_bytes(self.by_id[iid])
            self.assertLessEqual(abs(listed - real), 600_000, (iid, listed, real))

    def test_search_finds_them_by_the_mcp_tag(self):
        self.assertEqual(sorted(it["id"] for it in C.search(C.items(), tag="mcp")), sorted(EXPECTED))
        self.assertEqual(sorted(it["id"] for it in C.search(C.items(), q="superduper")), sorted(EXPECTED))


def _run_node(script):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    res = subprocess.run([node, "-"], input=script, capture_output=True, text=True, encoding="utf-8",
                         timeout=_timeouts.scaled(20))
    if res.returncode != 0:
        raise AssertionError(f"node failed ({res.returncode}):\n{res.stdout}\n{res.stderr}")
    return json.loads(res.stdout.strip())


class SuperDuperBrowser(unittest.TestCase):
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

    def test_every_entry_is_in_the_browser_with_clean_metadata(self):
        rows = {cat: [it for it in self.browser["items"][cat] if str(it.get("storeId", "")).startswith("superduper-")]
                for cat in ("afx", "plug")}
        store = {it["id"]: it for it in _superduper(json.loads(CATALOGUE.read_text(encoding="utf-8"))["items"])}
        for cat, found in rows.items():
            with self.subTest(cat):
                self.assertEqual(sorted(r["storeId"] for r in found), sorted(EXPECTED))
                for r in found:
                    it = store[r["storeId"]]
                    self.assertEqual(r["name"], it["name"])
                    self.assertEqual(r["license"], "MIT")
                    self.assertEqual(r["vendor"], "SuperDuper DSP")
                    self.assertIs(r["foss"], True)
                    self.assertEqual(r["type"], "Free / Open Source")
                    self.assertIn("MCP", r["sub"])
        self.assertEqual({r["cat"] for r in rows["plug"]}, {"SuperDuper DSP"})
        afx_cats = {r["cat"] for r in self.browser["items"]["afx"] if not str(r.get("storeId", "")).startswith("superduper-")}
        for r in rows["afx"]:
            self.assertIn(r["cat"], afx_cats, f"{r['name']} opens a new Audio Effects group: {r['cat']}")


class SuperDuperRepoRules(unittest.TestCase):
    def test_no_banned_names_home_paths_or_old_spellings(self):
        from tests.test_repo_rules import home_paths_in, names_in, old_names_left, reader_text

        for rel in ("hypnomix/store/catalogue.json", "hypnomix/app/daw/js/foss_catalog.js", "tests/test_superduper_store.py"):
            text = (REPO / rel).read_text(encoding="utf-8")
            self.assertEqual(names_in(text), set(), f"banned name in {rel}")
            self.assertEqual(home_paths_in(text), [], f"home path in {rel}")
            self.assertEqual(old_names_left(reader_text(rel, text)), 0, f"old spelling in {rel}")


@unittest.skipUnless(os.environ.get("HYPNOMIX_LIVE_STORE") == "1",
                     "SKIPPED: the release was NOT re-read from GitHub: set HYPNOMIX_LIVE_STORE=1")
class SuperDuperLiveRelease(unittest.TestCase):
    def test_the_release_still_has_these_files(self):
        req = urllib.request.Request(f"https://api.github.com/repos/{GH_REPO}/releases/tags/{TAG}",
                                     headers={"Accept": "application/vnd.github+json", "User-Agent": "hypnomix-tests"})
        with urllib.request.urlopen(req, timeout=30) as r:
            rel = json.load(r)
        sizes = {a["name"]: a["size"] for a in rel["assets"]}
        for name, size in REAL_ASSETS.items():
            self.assertEqual(sizes.get(name), size, name)
        for it in _superduper(C.items()):
            pat = re.compile(it["source"]["asset"])
            self.assertEqual(len([n for n in sizes if pat.search(n)]), 1, it["id"])


if __name__ == "__main__":
    unittest.main()
