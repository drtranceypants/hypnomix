"""Tests for The Entrancer REAPER JSFX, HypnoMix Studio Lua DSP, installers, and wiki article."""
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from hypnomix import install as hx_install
from hypnomix.app import entrancerdevice as ED
from hypnomix.ardour import LUA_DSP_DIR, LUA_FILES, ardour_scripts_dir, install_lua_dsp
from hypnomix.reaper import probes

ROOT = Path(__file__).resolve().parents[1]
JSFX_FILE = probes.JSFX / "hypnomix_entrancer.jsfx"
LUA_FILE = LUA_DSP_DIR / "hypnomix_entrancer.lua"
WIKI_FILE = ROOT / "hypnomix" / "app" / "wiki" / "articles" / "31-z-entrancer.html"

_GEN_TOKEN_RE = re.compile(
    r'"[^"]*"|==|!=|<=|>=|[{}()=;,]|[A-Za-z_][A-Za-z0-9_]*'
)
_GEN_KEYWORDS = {"if", "else", "for", "while", "Param", "History", "Data"}


def _gen_block_scope_leaks(code: str) -> set[str]:
    """Return names first assigned inside a { ... } block and later read after that block closes."""
    stripped = "\n".join(line.split("//", 1)[0] for line in code.splitlines())
    tokens = _GEN_TOKEN_RE.findall(stripped)
    scopes: list[set[str]] = [set()]
    closed_block_locals: set[str] = set()
    leaks: set[str] = set()
    paren_depth = 0
    decl_kind = None
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        nxt = tokens[i + 1] if i + 1 < n else ""
        if tok == "{":
            scopes.append(set())
        elif tok == "}":
            if len(scopes) > 1:
                closed_block_locals.update(scopes.pop())
        elif tok == "(":
            paren_depth += 1
        elif tok == ")":
            paren_depth = max(0, paren_depth - 1)
        elif tok == ";":
            decl_kind = None
        elif tok in ("Param", "History", "Data") and paren_depth == 0:
            decl_kind = tok
        elif re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", tok) and tok not in _GEN_KEYWORDS:
            if decl_kind and paren_depth == 0:
                scopes[-1].add(tok)
            elif paren_depth == 0 and nxt == "=":
                if not any(tok in s for s in scopes):
                    scopes[-1].add(tok)
            elif not (nxt == "(" or (paren_depth > 0 and nxt == "=")):
                if not any(tok in s for s in scopes) and tok in closed_block_locals:
                    leaks.add(tok)
        i += 1
    return leaks


def _write_fake_amxd_template(path: Path) -> Path:
    patch = {
        "patcher": {
            "fileversion": 1,
            "appversion": {"major": 8, "minor": 6, "revision": 0, "architecture": "x64", "modernui": 1},
            "boxes": [
                {"box": {"id": "obj-1", "maxclass": "newobj", "text": "plugin~", "numinlets": 2, "numoutlets": 2}},
                {"box": {"id": "obj-2", "maxclass": "newobj", "text": "plugout~", "numinlets": 2, "numoutlets": 2}},
            ],
            "lines": [],
        }
    }
    body = json.dumps(patch).encode("utf-8")
    head = b"ampf" + struct.pack("<I", 4) + b"aaaa" + b"meta" + struct.pack("<I", 4) + b"\x00\x00\x00\x00" + b"ptch"
    path.write_bytes(head + struct.pack("<I", len(body)) + body)
    return path


class TestEntrancerJSFX(unittest.TestCase):
    def setUp(self):
        self.text = JSFX_FILE.read_text(encoding="utf-8")

    def test_header_and_pins(self):
        self.assertTrue(self.text.startswith("desc:HypnoMix Entrancer\n"))
        for pin in ("in_pin:left input", "in_pin:right input", "out_pin:left output", "out_pin:right output"):
            self.assertIn(pin, self.text)

    def test_sliders_present_and_well_formed(self):
        sliders = re.findall(r"^slider(\d+):(\w+)=([^<]+)<([^>]+)>(.+)$", self.text, re.M)
        self.assertEqual(len(sliders), 18)
        names = [name for _, name, _, _, _ in sliders]
        for expected in (
            "trance", "filter_pos", "filter_res", "filter_drift", "drift_bars",
            "reverb_mix", "reverb_size", "delay_mix", "delay_mode", "delay_div",
            "delay_fb", "phaser_mix", "width_mod", "pump_depth", "warmth",
            "washout", "keep_lows", "mix",
        ):
            self.assertIn(expected, names)
        self.assertIn("{Ping-Pong,Tape,Dub}", self.text)
        self.assertIn("{1/8,3/16,1/4}", self.text)

    def test_sections_smoothing_and_denormal_flush(self):
        for section in ("@init", "@slider", "@block", "@sample"):
            self.assertIn(section, self.text)
        self.assertIn("smooth_a", self.text)
        self.assertIn("flush_denorm", self.text)
        self.assertIn("DENORM = 0.000000000000000000000000000001;", self.text)
        self.assertIn("DLY_MAX = ceil(max(srate, 44100) * 1.6);", self.text)
        # Balanced parentheses outside comments
        code = "\n".join(line.split("//", 1)[0] for line in self.text.splitlines())
        self.assertEqual(code.count("("), code.count(")"))

    def test_no_scientific_notation_in_any_repo_jsfx(self):
        jsfx_files = sorted(probes.JSFX.glob("*.jsfx")) + sorted(probes.JSFX.glob("*.jsfx-inc"))
        self.assertTrue(jsfx_files)
        sci_re = re.compile(r"\d[eE][-+]?\d")
        for path in jsfx_files:
            for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                code = raw.split("//", 1)[0]
                m = sci_re.search(code)
                self.assertIsNone(
                    m,
                    f"{path.name}:{lineno} uses EEL2-unsupported scientific notation: {raw.strip()!r}",
                )


class TestEntrancerM4LRegressions(unittest.TestCase):
    def test_gen_declares_delay_outputs_before_branch_and_has_no_block_scope_leaks(self):
        idx_dl = ED.GEN.index("out_dl = 0;")
        idx_dr = ED.GEN.index("out_dr = 0;")
        idx_if = ED.GEN.index("if (dmode == 0)")
        self.assertLess(idx_dl, idx_if)
        self.assertLess(idx_dr, idx_if)

        # Verify the scope checker catches the original block-scoped leak pattern
        self.assertEqual(
            _gen_block_scope_leaks("if (dmode == 0) { out_dl = 1; } else { out_dl = 2; } y = out_dl;"),
            {"out_dl"},
        )
        self.assertEqual(_gen_block_scope_leaks(ED.GEN), set())

    def test_entrancerdevice_main_exits_cleanly_with_out_dir(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tpl = _write_fake_amxd_template(root / "Max Audio Effect.amxd")
            out = root / "out"
            buf = io.StringIO()
            with mock.patch("hypnomix.install.user_library", return_value=root / "User Library"), \
                 mock.patch.object(sys, "argv", ["hypnomix entrancerdevice", "--out", str(out), "--template", str(tpl)]), \
                 redirect_stdout(buf):
                ED.main()
            self.assertTrue((out / ED.DEVICE_FILE).is_file())
            self.assertIn(ED.DEVICE_FILE, buf.getvalue())


class TestEntrancerArdourLua(unittest.TestCase):
    def setUp(self):
        self.text = LUA_FILE.read_text(encoding="utf-8")

    def test_descriptor_and_callbacks(self):
        self.assertIn('["type"]    = "dsp"', self.text)
        self.assertIn('["name"]    = "HypnoMix Entrancer"', self.text)
        self.assertIn("function dsp_ioconfig ()", self.text)
        self.assertIn("audio_in = 2, audio_out = 2", self.text)
        self.assertIn("function dsp_params ()", self.text)
        self.assertIn("function dsp_init (rate)", self.text)
        self.assertIn("function dsp_run (ins, outs, n_samples)", self.text)

    def test_controls_smoothing_and_denormal_flush(self):
        for label in (
            "Trance Amount", "Filter Pos (-LP/+HP)", "Filter Resonance",
            "Reverb Wash", "Delay Mix", "Ping-Pong", "Tape", "Dub",
            "1/8", "3/16", "1/4", "Slow Phaser", "Width Breathe",
            "Trance Pump", "Warmth", "Washout", "Keep Lows (120 Hz)", "Wet/Dry Mix",
        ):
            self.assertIn(label, self.text)
        self.assertIn("smooth_a", self.text)
        self.assertIn("flush_denorm", self.text)
        self.assertIn("local DENORM = 1e-30", self.text)

    def test_luac_syntax_if_available(self):
        luac = shutil.which("luac")
        if not luac:
            self.skipTest("luac not installed")
        res = subprocess.run([luac, "-p", str(LUA_FILE)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stderr)


class TestEntrancerInstallers(unittest.TestCase):
    def test_reaper_install_copies_entrancer(self):
        from hypnomix.reaper import probes
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "Effects" / "hypnomix"
            out = probes.install(dest=dest)
            self.assertEqual(out, dest)
            self.assertTrue((dest / "hypnomix_entrancer.jsfx").is_file())
            self.assertTrue((dest / "hypnomix_main.jsfx").is_file())
            self.assertTrue((dest / "hypnomix_probe.jsfx").is_file())

    def test_ardour_install_copies_lua_dsp(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "scripts"
            out = install_lua_dsp(dest=dest)
            self.assertEqual(out, dest)
            for fname in LUA_FILES:
                self.assertTrue((dest / fname).is_file())

    def test_ardour_scripts_dir_env_override(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"HYPNOMIX_ARDOUR_SCRIPTS": td}):
                self.assertEqual(ardour_scripts_dir(), Path(td))
                out = install_lua_dsp()
                self.assertEqual(out, Path(td))
                self.assertTrue((Path(td) / "hypnomix_entrancer.lua").is_file())


class TestEntrancerWiki(unittest.TestCase):
    def test_wiki_article_documents_all_platforms(self):
        self.assertTrue(WIKI_FILE.is_file())
        text = WIKI_FILE.read_text(encoding="utf-8")
        for header in ("title: The Entrancer", "group: Tools", "teaser:"):
            self.assertIn(header, text)
        for platform_ref in (
            "HypnoMix Studio",
            "Ableton Live",
            "Max for Live",
            "hypnomix_entrancer.jsfx",
            "hypnomix_entrancer.lua",
            "hypnomix reaper probes install",
        ):
            self.assertIn(platform_ref, text)
        self.assertNotIn("install_lua_dsp()", text)
        self.assertNotIn("hypnomix ardour install", text)


if __name__ == "__main__":
    unittest.main()
