"""macOS 12.7.6 (Monterey / Intel x86_64) compatibility guards.

HypnoMix.app targets macOS 12.0 (LSMinimumSystemVersion = 12.0), whose system WKWebView
uses WebKit from macOS 12.7.6 (~Safari 15.6.1). These tests ensure:
1. No JS syntax/API that breaks Safari 15.6.1 (e.g. RegExp lookbehind, Array.toSorted, etc.).
2. Every CSS color-mix() declaration has a Safari 15.6.1 fallback immediately before it, and
   no custom property (--var) carries color-mix().
3. Every backdrop-filter rule also includes -webkit-backdrop-filter.
4. packaging/mac/build_dmg.sh enforces minos <= 12.7 via packaging/mac/check_minos.py.
"""
import importlib.util
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "hypnomix" / "app"
CSS_DIR = APP_DIR / "daw" / "css"
CHECK_MINOS_PATH = ROOT / "packaging" / "mac" / "check_minos.py"
BUILD_DMG_PATH = ROOT / "packaging" / "mac" / "build_dmg.sh"


def _load_check_minos():
    spec = importlib.util.spec_from_file_location("check_minos", CHECK_MINOS_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _unguarded_color_mix_in_css(css_text):
    """Return list of 'prop: val' strings where color-mix() lacks a preceding same-property fallback."""
    clean = re.sub(r"/\*[\s\S]*?\*/", "", css_text)
    bad = []
    for m in re.finditer(r"\{([^{}]*)\}", clean):
        decls = [d.strip() for d in m.group(1).split(";") if d.strip()]
        prev_prop = None
        prev_has_cm = False
        for d in decls:
            mp = re.match(r"^([a-zA-Z_-][a-zA-Z0-9_-]*)\s*:\s*([\s\S]+)$", d)
            if not mp:
                prev_prop, prev_has_cm = None, False
                continue
            prop, val = mp.group(1), mp.group(2)
            has_cm = "color-mix(" in val
            if has_cm and (prop.startswith("--") or prev_prop != prop or prev_has_cm):
                bad.append(f"{prop}: {val[:90]}")
            prev_prop, prev_has_cm = prop, has_cm
    return bad


class Safari15JsCompatTest(unittest.TestCase):
    FORBIDDEN_JS = (
        ("RegExp lookbehind literal", re.compile(r"/[^/\n]*\(\?<[=!][^/\n]*/")),
        ("new RegExp lookbehind", re.compile(r"new\s+RegExp\([^)]*\(\?<[=!]")),
        ("Array.toSorted/toReversed/toSpliced", re.compile(r"\.(?:toSorted|toReversed|toSpliced)\s*\(")),
        ("Object/Map.groupBy", re.compile(r"\b(?:Object|Map)\.groupBy\b")),
        ("Promise.withResolvers", re.compile(r"\bPromise\.withResolvers\b")),
        ("AbortSignal.timeout/any", re.compile(r"\bAbortSignal\.(?:timeout|any)\b")),
        ("URL.canParse", re.compile(r"\bURL\.canParse\b")),
        ("OffscreenCanvas", re.compile(r"\bOffscreenCanvas\b")),
        ("Popover API", re.compile(r"\.(?:showPopover|hidePopover)\s*\(")),
    )

    def test_no_safari16_plus_js_hazards(self):
        hits = []
        for js in sorted(APP_DIR.rglob("*.js")):
            txt = js.read_text(encoding="utf-8")
            for label, pat in self.FORBIDDEN_JS:
                for m in pat.finditer(txt):
                    line = txt.count("\n", 0, m.start()) + 1
                    hits.append(f"{js.relative_to(ROOT)}:{line} [{label}]")
        self.assertEqual(hits, [], "Safari 15.6.1 incompatible JS found:\n" + "\n".join(hits))

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_sentence_split_replacements_match_original_behavior(self):
        script = r"""
const samples = [
  'Hello world. Next sentence! "Quoted?" Yes.',
  'A. B. C.',
  'No punctuation here',
  'Version 1.2 failed. Try again!',
  '',
  'Only one sentence.',
];
const appOld = s => s.split(/(?<=[.!?])\s+(?=[A-Z0-9"'])/);
const appNew = s => s.replace(/([.!?])\s+(?=[A-Z0-9"'])/g, '$1\u0000').split('\u0000');

const recOld = raw => raw.split(/(?<=[.!?])\s+/)[0].slice(0, 140);
const recNew = raw => {
  const m = raw.match(/^.*?[.!?](?=\s+|$)/);
  return (m ? m[0] : raw).slice(0, 140);
};

const mismatches = [];
for (const s of samples) {
  if (JSON.stringify(appOld(s)) !== JSON.stringify(appNew(s))) {
    mismatches.push({fn: 'app', s, old: appOld(s), cur: appNew(s)});
  }
  if (recOld(s) !== recNew(s)) {
    mismatches.push({fn: 'rec', s, old: recOld(s), cur: recNew(s)});
  }
}
console.log(JSON.stringify(mismatches));
"""
        out = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(15)).stdout
        self.assertEqual(json.loads(out), [])


class Safari15CssCompatTest(unittest.TestCase):
    def test_all_css_color_mix_have_fallbacks(self):
        bad = []
        for css in sorted(CSS_DIR.glob("*.css")):
            for item in _unguarded_color_mix_in_css(css.read_text(encoding="utf-8")):
                bad.append(f"{css.relative_to(ROOT)}: {item}")
        self.assertEqual(bad, [], "Unguarded color-mix() in CSS:\n" + "\n".join(bad))

    def test_embedded_css_color_mix_have_fallbacks(self):
        embedded_files = [
            APP_DIR / "ui.py",
            APP_DIR / "setup.js",
            APP_DIR / "store.js",
            APP_DIR / "daw" / "js" / "app.js",
            APP_DIR / "daw" / "js" / "cue_monitor.js",
            APP_DIR / "daw" / "js" / "groove_drummer.js",
            APP_DIR / "daw" / "js" / "review.js",
        ]
        bad = []
        for path in embedded_files:
            txt = path.read_text(encoding="utf-8")
            for item in _unguarded_color_mix_in_css(txt):
                bad.append(f"{path.relative_to(ROOT)}: {item}")
        self.assertEqual(bad, [], "Unguarded color-mix() in embedded CSS:\n" + "\n".join(bad))

    def test_backdrop_filter_has_webkit_prefix(self):
        missing = []
        for css in list(sorted(CSS_DIR.glob("*.css"))) + [APP_DIR / "ui.py"]:
            clean = re.sub(r"/\*[\s\S]*?\*/", "", css.read_text(encoding="utf-8"))
            for m in re.finditer(r"\{([^{}]*)\}", clean):
                block = m.group(1)
                if re.search(r"(?<!-webkit-)backdrop-filter\s*:", block) and "-webkit-backdrop-filter" not in block:
                    missing.append(f"{css.relative_to(ROOT)}: {block.strip()[:100]}")
        self.assertEqual(missing, [], "backdrop-filter missing -webkit- prefix:\n" + "\n".join(missing))

    def test_container_query_fallback_present(self):
        app_css = (CSS_DIR / "app.css").read_text(encoding="utf-8")
        self.assertIn("@supports not (container-type: inline-size)", app_css)


class MacBuildMinosGateTest(unittest.TestCase):
    def test_build_dmg_targets_macos12_and_runs_check_minos(self):
        txt = BUILD_DMG_PATH.read_text(encoding="utf-8")
        self.assertIn("target=x86_64-apple-macos12", txt)
        self.assertIn('min_os="12.0"', txt)
        self.assertNotIn('min_os="13.0"', txt)
        self.assertIn("<key>LSMinimumSystemVersion</key><string>$min_os</string>", txt)
        self.assertIn('check_minos.py" --max-minos 12.7 --arch "$arch"', txt)
        self.assertIn("--exclude Contents/Resources/engine", txt)

    def test_macos12_apple_silicon_skips_bundled_arm64_engine_for_rosetta_fallback(self):
        from hypnomix.app import daw, engine_addon as EA
        with tempfile.TemporaryDirectory() as td:
            app = Path(td).resolve() / "Hypnomix.app"
            py = app / "Contents" / "Resources" / "python" / "bin" / "python3"
            kit = app / "Contents" / "Resources" / "engine" / "bin" / "hypnomix-engine"
            kit.parent.mkdir(parents=True)
            kit.write_text("#!/bin/sh\n", encoding="utf-8")
            kit.chmod(0o755)
            with mock.patch.object(EA.sys, "executable", str(py)), \
                 mock.patch.object(daw.sys, "executable", str(py)), \
                 mock.patch.object(EA.platform, "system", lambda: "Darwin"), \
                 mock.patch.object(EA.platform, "machine", lambda: "arm64"), \
                 mock.patch.object(EA.platform, "mac_ver", lambda: ("12.7.6", ("", "", ""), "arm64")), \
                 mock.patch.dict("os.environ", {"HYPNOMIX_ENGINE": "", "HYPNOMIX_HOME": td}):
                self.assertEqual(EA.platform_key(), "darwin-x86_64")
                self.assertIsNone(EA.bundled_binary(check_os=True))
                self.assertEqual(EA.bundled_binary(check_os=False), kit)
                self.assertNotIn(kit, daw.candidates())
                # On macOS 13+, bundled arm64 engine IS used
                with mock.patch.object(EA.platform, "mac_ver", lambda: ("13.6", ("", "", ""), "arm64")):
                    self.assertEqual(EA.platform_key(), "darwin-arm64")
                    self.assertEqual(EA.bundled_binary(check_os=True), kit)
                    self.assertIn(kit, daw.candidates())

    def test_parse_minos_build_version_and_legacy(self):
        mod = _load_check_minos()
        sample_modern = """
Load command 9
      cmd LC_BUILD_VERSION
  cmdsize 32
 platform 1
    minos 12.0
      sdk 15.2
"""
        sample_legacy = """
Load command 8
      cmd LC_VERSION_MIN_MACOSX
  cmdsize 16
  version 10.13
      sdk 14.0
"""
        self.assertEqual(mod.parse_minos(sample_modern), (12, 0))
        self.assertEqual(mod.parse_minos(sample_legacy), (10, 13))
        self.assertIsNone(mod.parse_minos("no version command"))

    def test_check_paths_allows_universal2_and_rejects_high_minos(self):
        mod = _load_check_minos()
        with tempfile.TemporaryDirectory() as td:
            f_ok = Path(td) / "ok_x64.dylib"
            f_uni = Path(td) / "uni.so"
            f_new = Path(td) / "too_new.dylib"
            f_arm = Path(td) / "arm_only.dylib"
            for f in (f_ok, f_uni, f_new, f_arm):
                f.write_bytes(b"\xcf\xfa\xed\xfe" + b"\x00" * 16)

            archs_map = {
                str(f_ok): ["x86_64"],
                str(f_uni): ["x86_64", "arm64"],
                str(f_new): ["x86_64"],
                str(f_arm): ["arm64"],
            }
            minos_map = {
                str(f_ok): (12, 3),
                str(f_uni): (10, 15),
                str(f_new): (13, 0),
                str(f_arm): (12, 0),
            }
            with mock.patch.object(mod, "read_archs", side_effect=lambda p: archs_map[str(p)]), \
                 mock.patch.object(mod, "read_minos", side_effect=lambda p, arch=None: minos_map[str(p)]):
                counts, bad = mod.check_paths([td], "12.7", arch="x86_64")
            self.assertEqual(counts["12.3"], 1)
            self.assertEqual(counts["10.15"], 1)
            self.assertEqual(counts["13.0"], 1)
            self.assertEqual(len(bad), 2)
            self.assertTrue(any("too_new.dylib" in b and "13.0 > 12.7" in b for b in bad))
            self.assertTrue(any("arm_only.dylib" in b and "missing x86_64" in b for b in bad))


if __name__ == "__main__":
    unittest.main()
