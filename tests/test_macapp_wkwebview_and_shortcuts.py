"""Layer 4 Pre-Deployment QA Gate: macOS Hypnomix.swift, WKWebView, Safari 15.6.1 & Round-Trip Suite.

Always runs in CI on both macOS and Windows with ZERO skips (pure Python stdlib unittest.TestCase):
  1. macOS native wrapper (`macapp/Hypnomix.swift`):
       - `performMiniaturize` MUST NOT claim plain Cmd+M (reserves Cmd+M for Studio MIDI Map Mode).
       - Second Window (`Shift+Cmd+W` -> `openSecondWindow` with `popout=1`) exists.
       - Edit menu shortcuts route through `dispatchEdit` -> `HX.menuEdit`.
       - Runs `swiftc -parse macapp/Hypnomix.swift` on macOS (`sys.platform == "darwin"`).
  2. Safari 15.6.1 / macOS 12.7.6 WKWebView JS & CSS compatibility:
       - `node --check` syntax validity on EVERY `hypnomix/app/daw/js/*.js` file.
       - Zero JS RegExp lookbehinds (`(?<=` or `(?<!`) or Safari 16+ API hazards across all Studio JS.
       - Every `backdrop-filter:` rule across `hypnomix/app/daw/css/*.css` has a paired `-webkit-backdrop-filter:`.
       - Balanced CSS braces and fallback declarations before every `color-mix(`.
  3. Project Round-Trip & Media Collection:
       - `.als` export -> re-import round-trip verifying tempo, tracks, audio clip, and MIDI notes.
       - `collect_all_and_save` collects `hx-simpler`, `hx-sampler` (sample + multi-zone JSON),
         `hx-conv` IR, and `.sfz` (+ nested relative samples) into `externals/` and rewrites paths.
"""
from __future__ import annotations

import gzip
import importlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)


def _repo_root() -> Path:
    override = os.environ.get("HYPNOMIX_ROOT") or os.environ.get("HYPNOMIX_QA_ROOT")
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parents[1]


_JS_TOK_RE = re.compile(
    r'"(?:\\.|[^"\\\n])*"'
    r"|'(?:\\.|[^'\\\n])*'"
    r"|`(?:\\.|[^`\\])*`"
    r"|//[^\n]*"
    r"|/\*[\s\S]*?\*/"
)


def _strip_js_comments(text: str) -> str:
    def _repl(m: re.Match[str]) -> str:
        s = m.group(0)
        if s.startswith("//"):
            return ""
        if s.startswith("/*"):
            return "\n" * s.count("\n")
        return s
    return _JS_TOK_RE.sub(_repl, text)


def _strip_css_comments(text: str) -> str:
    return re.sub(r"/\*[\s\S]*?\*/", lambda m: "\n" * m.group(0).count("\n"), text)


def _write_pcm_wav(path: Path, freq: float = 440.0, secs: float = 1.0, sr: int = 48000, amp: float = 0.25) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(sr * secs)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            v = int(max(-32767, min(32767, round(32767.0 * amp * math.sin(2.0 * math.pi * freq * i / sr)))))
            frames += struct.pack("<hh", v, v)
        wf.writeframes(bytes(frames))
    return path


class TestMacAppSwiftAndShortcuts(unittest.TestCase):
    """Verify macapp/Hypnomix.swift menu bindings, Second Window support, and Swift syntax."""

    def setUp(self) -> None:
        self.root = _repo_root()
        self.swift_path = self.root / "macapp" / "Hypnomix.swift"
        self.swift_src = self.swift_path.read_text(encoding="utf-8")

    def test_perform_miniaturize_does_not_claim_plain_cmd_m(self) -> None:
        """Plain Cmd+M must pass into WKWebView JS for Studio MIDI Map Mode (Minimize must use Opt+Cmd+M or non-plain)."""
        m = re.search(
            r"(?m)^[^\n]*performMiniaturize[^\n]*(?:\n[^\n]*){0,3}",
            self.swift_src,
        )
        self.assertIsNotNone(m, "performMiniaturize menu item not found in macapp/Hypnomix.swift")
        block = m.group(0)
        # If keyEquivalent is "m", it MUST explicitly add a non-plain modifier such as .option / .shift / .control
        if re.search(r'keyEquivalent\s*:\s*"m"', block):
            self.assertRegex(
                block,
                r"keyEquivalentModifierMask\s*=\s*\[[^\]]*(?:\.option|\.shift|\.control)",
                "Minimize (performMiniaturize) claims plain Cmd+M; it must add .option (Opt+Cmd+M) "
                "so plain Cmd+M reaches WKWebView for MIDI Map Mode",
            )

    def test_second_window_shortcut_and_popout_url_exist(self) -> None:
        """Shift+Cmd+W must open a secondary WKWebView window with popout=1."""
        self.assertIn("func openSecondWindow", self.swift_src, "macapp/Hypnomix.swift missing openSecondWindow()")
        self.assertIn("popout=1", self.swift_src, "macapp/Hypnomix.swift second window must pass popout=1")
        m = re.search(
            r"(?m)^[^\n]*openSecondWindow[^\n]*(?:\n[^\n]*){0,3}",
            self.swift_src,
        )
        # Find the menu item binding (not the func declaration)
        menu_m = re.search(
            r'addItem\s*\([^\n]*#selector\s*\(\s*openSecondWindow\s*\)[^\n]*(?:\n[^\n]*){0,3}',
            self.swift_src,
        )
        self.assertIsNotNone(menu_m, "Second Window menu item (#selector(openSecondWindow)) missing from buildMenu()")
        menu_block = menu_m.group(0)
        self.assertRegex(menu_block, r'keyEquivalent\s*:\s*"[Ww]"', "Second Window menu item must bind W")
        self.assertRegex(
            menu_block,
            r"keyEquivalentModifierMask\s*=\s*\[[^\]]*\.command[^\]]*\.shift|\[[^\]]*\.shift[^\]]*\.command",
            "Second Window menu item must use Shift+Cmd+W ([.command, .shift])",
        )

    def test_edit_shortcuts_route_to_studio_menu_edit(self) -> None:
        """Canvas copy/cut/paste/select-all/undo/redo must route through HX.menuEdit when not typing."""
        self.assertIn("HX.menuEdit", self.swift_src)
        for op in ("undo", "redo", "cut", "copy", "paste", "selectAll"):
            self.assertIn(f'dispatchEdit("{op}"', self.swift_src, f"missing Edit routing for {op}")

    def test_swift_syntax_valid(self) -> None:
        """Run `swiftc -parse` on macOS; verify structural balance cross-platform without skipping."""
        if sys.platform == "darwin":
            swiftc = shutil.which("swiftc")
            self.assertIsNotNone(swiftc, "swiftc must be available on macOS to parse macapp/Hypnomix.swift")
            proc = subprocess.run(
                [swiftc, "-parse", str(self.swift_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=60,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"swiftc -parse failed on macapp/Hypnomix.swift:\n{proc.stderr}",
            )
        else:
            # Cross-platform structural verification (zero skips on Windows CI)
            self.assertIn("class AppDelegate", self.swift_src)
            self.assertIn("func buildMenu()", self.swift_src)
            self.assertIn("NSApplication.shared", self.swift_src)
            no_str = _strip_js_comments(self.swift_src)
            self.assertEqual(no_str.count("{"), no_str.count("}"), "unbalanced braces in Hypnomix.swift")


class TestSafari156AndWkWebViewCompat(unittest.TestCase):
    """Verify every Studio JS/CSS file parses cleanly and stays compatible with Safari 15.6.1 / WKWebView."""

    FORBIDDEN_JS = (
        ("RegExp lookbehind (?<= / (?<!", re.compile(r"\(\?<[=!]")),
        ("Array.toSorted/toReversed/toSpliced", re.compile(r"\.(?:toSorted|toReversed|toSpliced)\s*\(")),
        ("Object/Map.groupBy", re.compile(r"\b(?:Object|Map)\.groupBy\s*\(")),
        ("Promise.withResolvers", re.compile(r"\bPromise\.withResolvers\s*\(")),
        ("AbortSignal.timeout/any", re.compile(r"\bAbortSignal\.(?:timeout|any)\s*\(")),
        ("URL.canParse", re.compile(r"\bURL\.canParse\s*\(")),
    )

    def setUp(self) -> None:
        self.root = _repo_root()
        self.daw_dir = self.root / "hypnomix" / "app" / "daw"
        self.js_dir = self.daw_dir / "js"
        self.css_dir = self.daw_dir / "css"

    def test_all_daw_js_pass_node_syntax_check(self) -> None:
        node = shutil.which("node")
        self.assertIsNotNone(node, "node must be on PATH to syntax-check Studio JS files")
        js_files = sorted(self.js_dir.glob("*.js"))
        self.assertGreaterEqual(len(js_files), 40, "expected >= 40 JS files in hypnomix/app/daw/js/")
        # Parse all scripts in one Node process via vm.Script (identical V8 syntax check, ~200x faster than N forks)
        check_js = (
            "const fs = require('fs'), vm = require('vm');\n"
            "const bad = [];\n"
            "for (const p of process.argv.slice(1)) {\n"
            "  try { new vm.Script(fs.readFileSync(p, 'utf8'), { filename: p }); }\n"
            "  catch (e) { bad.push([p, String((e && e.message) || e)]); }\n"
            "}\n"
            "process.stdout.write(JSON.stringify(bad));\n"
        )
        proc = subprocess.run(
            [node, "-e", check_js] + [str(p) for p in js_files],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=_timeouts.scaled(60),
        )
        self.assertEqual(proc.returncode, 0, f"node syntax runner failed: {proc.stderr}")
        bad = json.loads(proc.stdout or "[]")
        failures: list[str] = []
        for path_str, msg in bad:
            # Confirm with `node --check` on any failing file for full diagnostic output
            chk = subprocess.run([node, "--check", path_str], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(20))
            failures.append(f"{Path(path_str).name}: {(chk.stderr or msg).strip()}")
        self.assertEqual(failures, [], "JS syntax errors found:\n" + "\n".join(failures))

    def test_zero_regex_lookbehinds_and_safari156_hazards_in_all_daw_js(self) -> None:
        hits: list[str] = []
        for path in sorted(self.js_dir.glob("*.js")):
            raw = path.read_text(encoding="utf-8")
            # Strip comments only (keep regex literals & strings like new RegExp("(?<=...)"))
            lines = _strip_js_comments(raw).splitlines()
            for idx, line in enumerate(lines, 1):
                for label, rx in self.FORBIDDEN_JS:
                    if rx.search(line):
                        hits.append(f"{path.name}:{idx} [{label}]: {line.strip()[:100]}")
        self.assertEqual(
            hits,
            [],
            "Safari 15.6.1 / macOS 12.7.6 WKWebView incompatible JS found:\n" + "\n".join(hits),
        )

    def test_all_daw_css_backdrop_filter_have_webkit_prefix_and_valid_braces(self) -> None:
        css_files = sorted(self.css_dir.glob("*.css"))
        self.assertGreaterEqual(len(css_files), 3, "expected CSS files in hypnomix/app/daw/css/")
        unbalanced: list[str] = []
        missing_webkit: list[str] = []
        unguarded_cm: list[str] = []

        for css in css_files:
            clean = _strip_css_comments(css.read_text(encoding="utf-8"))
            if clean.count("{") != clean.count("}"):
                unbalanced.append(f"{css.name}: open={clean.count('{')} close={clean.count('}')}")
            for m in re.finditer(r"\{([^{}]*)\}", clean):
                block = m.group(1)
                if re.search(r"(?<!-webkit-)backdrop-filter\s*:", block) and "-webkit-backdrop-filter" not in block:
                    missing_webkit.append(f"{css.name}: {block.strip()[:100]}")
                decls = [d.strip() for d in block.split(";") if d.strip()]
                prev_prop = None
                prev_cm = False
                for d in decls:
                    mp = re.match(r"^([a-zA-Z_-][a-zA-Z0-9_-]*)\s*:\s*([\s\S]+)$", d)
                    if not mp:
                        prev_prop, prev_cm = None, False
                        continue
                    prop, val = mp.group(1), mp.group(2)
                    has_cm = "color-mix(" in val
                    if has_cm and (prop.startswith("--") or prev_prop != prop or prev_cm):
                        unguarded_cm.append(f"{css.name}: {prop}: {val[:90]}")
                    prev_prop, prev_cm = prop, has_cm

        self.assertEqual(unbalanced, [], "Unbalanced CSS braces:\n" + "\n".join(unbalanced))
        self.assertEqual(
            missing_webkit,
            [],
            "CSS backdrop-filter missing paired -webkit-backdrop-filter:\n" + "\n".join(missing_webkit),
        )
        self.assertEqual(
            unguarded_cm,
            [],
            "CSS color-mix() missing Safari 15.6.1 fallback:\n" + "\n".join(unguarded_cm),
        )


class TestAlsRoundTripAndCollectAll(unittest.TestCase):
    """Verify .als export -> import round-trip and Collect All for hx-simpler / hx-sampler / .sfz."""

    def _import_project_mod(self, name: str):
        root = _repo_root()
        root_str = str(root)
        # If HYPNOMIX_ROOT points at a different checkout, prioritize it for fresh import
        if root_str != str(Path(__file__).resolve().parents[1]):
            if root_str not in sys.path:
                sys.path.insert(0, root_str)
            for k in list(sys.modules.keys()):
                if k == "hypnomix" or k.startswith("hypnomix."):
                    sys.modules.pop(k, None)
        return importlib.import_module(f"hypnomix.project.{name}")

    def test_als_export_and_reimport_round_trip(self) -> None:
        """Export a real session (audio + MIDI + return + 128 BPM) to .als and re-import it."""
        export_project = self._import_project_mod("export_project")
        import_project = self._import_project_mod("import_project")
        als2ardour = self._import_project_mod("als2ardour")
        ardour_mod = self._import_project_mod("ardour")

        self.assertTrue(
            hasattr(export_project, "export_als"),
            "hypnomix.project.export_project must expose export_als() in v1.4.0",
        )

        with tempfile.TemporaryDirectory(prefix="hx-als-rt-") as td:
            base = Path(td)
            src_dir = base / "src"
            src_dir.mkdir()
            wav_path = _write_pcm_wav(src_dir / "lead_tone.wav", freq=440.0, secs=2.0, sr=48000, amp=0.3)

            dp_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Project version="1.0"><Application name="HypnoMix" version="1.4"/>'
                '<Transport><Tempo unit="bpm" value="128"/><TimeSignature numerator="4" denominator="4"/></Transport>'
                '<Structure>'
                '<Track contentType="audio" name="Lead Audio" id="t1"><Channel role="regular" id="c1" destination="c_m">'
                '<Volume unit="linear" value="0.85"/><Pan unit="normalized" value="0.5"/><Mute value="false"/>'
                '<Sends><Send destination="c_fx" type="post"><Volume unit="linear" value="0.35"/></Send></Sends>'
                '</Channel></Track>'
                '<Track contentType="notes" name="Synth Midi" id="t2"><Channel role="regular" id="c2" destination="c_m"/></Track>'
                '<Track contentType="audio" name="Plate Verb" id="t3"><Channel role="effect" id="c_fx" destination="c_m"/></Track>'
                '<Channel role="master" id="c_m"><Volume unit="linear" value="1.0"/></Channel>'
                '</Structure>'
                '<Arrangement id="a1"><Markers><Marker time="0" name="Intro"/><Marker time="4" name="Drop"/></Markers>'
                '<Lanes timeUnit="beats">'
                '<Lanes track="t1"><Clips><Clip time="0" duration="4" playStart="0">'
                '<Audio channels="2" sampleRate="48000" duration="2"><File path="audio/lead_tone.wav"/></Audio>'
                '</Clip></Clips></Lanes>'
                '<Lanes track="t2"><Clips><Clip time="0" duration="4" playStart="0"><Notes>'
                '<Note time="0" duration="1" channel="0" key="60" vel="0.8"/>'
                '<Note time="1" duration="1" channel="0" key="64" vel="0.75"/>'
                '<Note time="2" duration="1" channel="0" key="67" vel="0.7"/>'
                '</Notes></Clip></Clips></Lanes>'
                '</Lanes></Arrangement></Project>'
            )
            dp_path = src_dir / "roundtrip.dawproject"
            with zipfile.ZipFile(dp_path, "w") as zf:
                zf.writestr("project.xml", dp_xml)
                zf.write(wav_path, "audio/lead_tone.wav")

            sess_path, _, _ = import_project.convert(dp_path, base / "orig_session", log=lambda *a: None)

            out_dir = base / "als_export"
            out_dir.mkdir()
            als_path = out_dir / "roundtrip.als"
            written, report, summary = export_project.export_als(sess_path, als_path)
            self.assertTrue(Path(written).is_file(), "export_als did not write .als file")
            self.assertTrue(Path(report).is_file(), "export_als did not write EXPORT-REPORT.md")
            self.assertIn("als:", summary)

            # Inspect gzipped XML directly
            with gzip.open(written, "rb") as gz:
                root_el = ET.fromstring(gz.read())
            self.assertEqual(root_el.tag, "Ableton")
            self.assertIsNotNone(root_el.find(".//AudioTrack"), ".als missing AudioTrack")
            self.assertIsNotNone(root_el.find(".//MidiTrack"), ".als missing MidiTrack")
            self.assertIsNotNone(root_el.find(".//AudioClip"), ".als missing AudioClip")
            self.assertIsNotNone(root_el.find(".//MidiClip"), ".als missing MidiClip")
            midi_notes = root_el.findall(".//MidiNoteEvent")
            self.assertGreaterEqual(len(midi_notes), 3, ".als missing exported MIDI notes")

            # Re-import exported .als back into a HypnoMix Studio session and verify fidelity!
            reimp_dir = base / "reimported_session"
            reimp_sess = als2ardour.convert(written, reimp_dir)
            if isinstance(reimp_sess, tuple):
                reimp_sess = reimp_sess[0]
            reimp_path = Path(reimp_sess)
            self.assertTrue(reimp_path.exists(), f"re-imported session missing: {reimp_path}")
            proj = ardour_mod.read(reimp_path)
            self.assertAlmostEqual(float(proj.tempo), 128.0, delta=0.5)
            t_names = {t.name for t in proj.tracks}
            self.assertIn("Lead Audio", t_names, f"audio track lost in .als round-trip: {t_names}")
            self.assertIn("Synth Midi", t_names, f"MIDI track lost in .als round-trip: {t_names}")

    def test_collect_all_gathers_hx_simpler_hx_sampler_and_sfz_assets(self) -> None:
        """collect_all_and_save must gather hx-simpler, hx-sampler (sample + zones), hx-conv IR, and .sfz assets."""
        collect_all = self._import_project_mod("collect_all")

        with tempfile.TemporaryDirectory(prefix="hx-collect-") as td:
            base = Path(td)
            ext = base / "external_samples"
            ext.mkdir()
            simpler_wav = _write_pcm_wav(ext / "kick_one_shot.wav", freq=110.0, secs=0.25)
            sampler_wav = _write_pcm_wav(ext / "pad_root.wav", freq=220.0, secs=0.25)
            zone_lo_wav = _write_pcm_wav(ext / "zone_c2.wav", freq=130.8, secs=0.25)
            zone_hi_wav = _write_pcm_wav(ext / "zone_c4.wav", freq=261.6, secs=0.25)
            ir_wav = _write_pcm_wav(ext / "cathedral_ir.wav", freq=330.0, secs=0.25)

            sfz_samples = ext / "sfz_waves"
            sfz_c4 = _write_pcm_wav(sfz_samples / "keys_c4.wav", freq=261.6, secs=0.2)
            sfz_file = ext / "grand_keys.sfz"
            sfz_file.write_text(
                "<control>\ndefault_path=sfz_waves/\n<region>\nlokey=48 hikey=72 pitch_keycenter=60 sample=keys_c4.wav\n",
                encoding="utf-8",
            )

            sess = base / "CollectSession"
            sess.mkdir()
            zones_json = json.dumps([
                {"path": str(zone_lo_wav), "loKey": 0, "hiKey": 59, "rootKey": 48},
                {"path": str(zone_hi_wav), "loKey": 60, "hiKey": 127, "rootKey": 60},
            ]).replace("&", "&amp;").replace('"', "&quot;")

            session_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<Session version="7003" name="CollectSession" sample-rate="48000">\n'
                '  <Sources/>\n'
                '  <Routes>\n'
                '    <Route id="10" name="SamplerTrack">\n'
                '      <Processor id="11" type="lv2" unique-id="urn:hypnomix:simpler">\n'
                '        <lv2><State>'
                f'<Value property="urn:hypnomix:simpler:sample" type="http://lv2plug.in/ns/ext/atom#Path" value="{simpler_wav}"/>'
                f'<Value property="urn:hypnomix:sampler:sample" type="http://lv2plug.in/ns/ext/atom#Path" value="{sampler_wav}"/>'
                f'<Value property="urn:hypnomix:sampler:zones" type="http://lv2plug.in/ns/ext/atom#String" value="{zones_json}"/>'
                f'<Value property="urn:hypnomix:conv:ir" type="http://lv2plug.in/ns/ext/atom#Path" value="{ir_wav}"/>'
                f'<Value property="urn:sfizz:sfzfile" type="http://lv2plug.in/ns/ext/atom#Path" value="{sfz_file}"/>'
                '</State></lv2>\n'
                '      </Processor>\n'
                '    </Route>\n'
                '  </Routes>\n'
                '</Session>\n'
            )
            (sess / "CollectSession.ardour").write_text(session_xml, encoding="utf-8")

            summary = collect_all.collect_all_and_save(sess)
            self.assertEqual(summary.get("missing"), [], f"unexpected missing files: {summary}")
            externals = sess / "externals"
            for expected_name in (
                "kick_one_shot.wav",
                "pad_root.wav",
                "zone_c2.wav",
                "zone_c4.wav",
                "cathedral_ir.wav",
                "grand_keys.sfz",
            ):
                self.assertTrue(
                    (externals / expected_name).is_file(),
                    f"collect_all_and_save did not copy {expected_name} into externals/",
                )
            self.assertTrue(
                (externals / "sfz_waves" / sfz_c4.name).is_file(),
                "collect_all_and_save did not copy relative .sfz sample into externals/sfz_waves/",
            )
            updated_xml = (sess / "CollectSession.ardour").read_text(encoding="utf-8")
            self.assertIn("externals/kick_one_shot.wav", updated_xml)
            self.assertIn("externals/pad_root.wav", updated_xml)
            self.assertIn("externals/zone_c2.wav", updated_xml)
            self.assertIn("externals/grand_keys.sfz", updated_xml)


if __name__ == "__main__":
    unittest.main()
