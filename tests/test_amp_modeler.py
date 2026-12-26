"""Unit tests for HypnoDAW Amp & Tone Studio backend (daw_amp_modeler.py) and UI assets."""

from __future__ import annotations

import atexit
import base64
import ctypes
import functools
import json
import os
import random
import re
import shutil
import struct
import subprocess
import unittest
from pathlib import Path

import numpy as np

from hypnomix.app import daw_amp_modeler as amp
from tests import _cc, _timeouts  # how long a Node.js script may run here (longer on CI)
from tests._fixtures import FixtureCase, cases, new_folder

DAW_DIR = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"


def _make_nam_json(
    name: str = "Tweed 5E3 Capture",
    arch: str = "WaveNet",
    tone_type: str = "crunch",
    gear_type: str = "amp",
    gain: float = 0.5,
    weights: list[float] | None = None,
) -> str:
    doc = {
        "version": "0.5.4",
        "architecture": arch,
        "sample_rate": 48000,
        "config": {"layers": [{"channels": 16, "kernel_size": 3, "dilations": [1, 2]}]},
        "metadata": {
            "name": name,
            "modeled_by": "Tone3000 Test",
            "gear_make": "Fender",
            "gear_model": "5E3",
            "gear_type": gear_type,
            "tone_type": tone_type,
            "input_level_dbu": 12.0,
            "output_level_dbu": 12.0,
            "loudness": -17.5,
            "gain": gain,
        },
        "weights": weights if weights is not None else [0.12, -0.25, 0.34, -0.09, 0.18, -0.14],
    }
    return json.dumps(doc)


def _make_float32_wav(samples: np.ndarray, sr: int = 48000) -> bytes:
    arr = np.asarray(samples, dtype="<f4")
    channels = 1 if arr.ndim == 1 else arr.shape[1]
    data_bytes = arr.tobytes()
    hdr = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(data_bytes),
        b"WAVE",
        b"fmt ",
        16,
        3,  # IEEE float
        channels,
        sr,
        sr * channels * 4,
        channels * 4,
        32,
        b"data",
        len(data_bytes),
    )
    return hdr + data_bytes


class RigsAndPreview(FixtureCase):
    def test_builtin_rigs_and_cabs_complete(self):
        assert len(amp.BUILTIN_RIGS) == 6
        expected_ids = {
            "clean-twin",
            "edge-tweed",
            "british-crunch",
            "modern-high-gain",
            "warm-bass-di",
            "acoustic-mic",
        }
        assert {r["id"] for r in amp.BUILTIN_RIGS} == expected_ids
        cab_ids = {c["id"] for c in amp.BUILTIN_CABS}
        for rig in amp.BUILTIN_RIGS:
            assert rig["cab_id"] in cab_ids
            for knob in ("gain", "bass", "mid", "treble", "presence", "master", "sag", "cab_mix"):
                assert 0.0 <= rig["params"][knob] <= 1.0

    def test_scan_library_and_importers_utf8(self):
        tmp_path, monkeypatch = self.tmp_path, self.monkeypatch
        amps_dir = tmp_path / "amps"
        t3k_dir = amps_dir / "tone3000"
        irs_dir = amps_dir / "irs"
        t3k_dir.mkdir(parents=True)
        irs_dir.mkdir(parents=True)

        monkeypatch.setenv("HYPNOMIX_AMPS_DIR", str(amps_dir))
        monkeypatch.setenv("HYPNOMIX_TONE3000_DIR", str(t3k_dir))

        # Write a valid UTF-8 .nam with non-ASCII metadata and a corrupt .nam
        (t3k_dir / "boutique_amp.nam").write_text(
            _make_nam_json(name="Café Deluxe — Vintage"), encoding="utf-8"
        )
        (t3k_dir / "broken.nam").write_text("{not valid json", encoding="utf-8")

        # Write a valid 32-bit float WAV IR and a 16-bit PCM WAV IR
        ir = np.zeros(128, dtype=np.float32)
        ir[0] = 0.8
        ir[12] = -0.25
        (irs_dir / "custom_1x12.wav").write_bytes(_make_float32_wav(ir, 48000))
        (irs_dir / "pcm16_cab.wav").write_bytes(amp.encode_wav_pcm16(ir, 48000))

        lib = amp.scan_library()
        assert lib["ok"] is True
        assert len(lib["nam_models"]) == 1
        assert lib["nam_models"][0]["name"] == "Café Deluxe — Vintage"
        assert lib["nam_models"][0]["architecture"] == "WaveNet"
        assert lib["nam_models"][0]["weight_count"] == 6
        assert len(lib["user_irs"]) == 2
        assert len(lib["errors"]) == 1
        assert lib["errors"][0]["file"] == "broken.nam"

        # Import via safe path traversal sanitization
        imported = amp.import_nam("../../evil/My Plexi.nam", _make_nam_json(name="My Plexi", arch="LSTM"))
        assert imported["filename"] == "My Plexi.nam"
        assert Path(imported["path"]).parent == t3k_dir.resolve()

        imported_ir = amp.import_ir("../cab/Studio V30.wav", amp.encode_wav_pcm16(ir, 48000))
        assert imported_ir["filename"] == "Studio V30.wav"
        assert Path(imported_ir["path"]).parent == irs_dir.resolve()

    def test_nam_validation_rejects_bad_inputs(self):
        for bad in [
            "",
            "[]",
            json.dumps({"version": "0.5.4", "architecture": "WaveNet", "weights": []}),
            json.dumps({"version": "0.5.4", "architecture": "UnknownNet", "weights": [0.1]}),
            json.dumps({"version": "0.5.4", "architecture": "WaveNet"}),
        ]:
            with self.assertRaises(ValueError):
                amp.parse_nam_json_text(bad)

    def test_tone_match_bass_acoustic_and_high_gain(self):
        tmp_path, monkeypatch = self.tmp_path, self.monkeypatch
        monkeypatch.setenv("HYPNOMIX_AMPS_DIR", str(tmp_path / "empty_amps"))
        sr = 48000
        t = np.arange(sr, dtype=np.float64) / sr

        # 1. Deep bass reference (85 Hz fundamental + mild 2nd harmonic)
        bass_sig = (0.75 * np.sin(2 * np.pi * 85.0 * t) + 0.20 * np.sin(2 * np.pi * 170.0 * t)).astype(np.float32)
        res_bass = amp.tone_match_reference(samples=bass_sig, sample_rate=sr)
        assert res_bass["ok"] is True
        assert res_bass["recommended_rig"]["id"] == "warm-bass-di"
        assert len(res_bass["post_eq"]) == 5
        for b in res_bass["post_eq"]:
            assert -4.5 <= b["gain_db"] <= 4.5

        # 2. High-crest sparkling acoustic reference (plucky impulses with strong air/presence)
        rng = np.random.default_rng(42)
        env = np.zeros_like(t)
        for onset in (0.05, 0.30, 0.55, 0.80):
            idx = int(onset * sr)
            tt = np.maximum(0.0, t - onset)
            env += (t >= onset) * np.exp(-tt / 0.045)
        ac_sig = env * (
            0.35 * np.sin(2 * np.pi * 880.0 * t)
            + 0.35 * np.sin(2 * np.pi * 3200.0 * t)
            + 0.35 * np.sin(2 * np.pi * 7800.0 * t)
            + 0.02 * rng.standard_normal(t.size)
        )
        res_ac = amp.tone_match_reference(samples=ac_sig.astype(np.float32), sample_rate=sr)
        assert res_ac["recommended_rig"]["id"] in ("acoustic-mic", "clean-twin")
        assert res_ac["analysis"]["crest_db"] >= 11.0
        assert res_ac["suggested_params"]["gain"] <= 0.52  # Dynamics preserved!

        # 3. Dense saturated high-gain reference (hard-clipped mids/presence -> low crest)
        hg_raw = (
            0.5 * np.sin(2 * np.pi * 900.0 * t)
            + 0.5 * np.sin(2 * np.pi * 2800.0 * t)
            + 0.3 * np.sin(2 * np.pi * 110.0 * t)
        )
        hg_sig = np.tanh(hg_raw * 6.0).astype(np.float32)
        res_hg = amp.tone_match_reference(samples=hg_sig, sample_rate=sr)
        assert res_hg["recommended_rig"]["id"] in ("modern-high-gain", "british-crunch")
        assert res_hg["analysis"]["crest_db"] < 7.0

    def test_offline_preview_renderer_and_non_destructive_guard(self):
        tmp_path = self.tmp_path
        # Render default synthetic dynamic phrase through Edge-of-Breakup Tweed
        wet_res = amp.render_preview(rig_id="edge-tweed", duration_sec=1.2)
        assert wet_res["ok"] is True
        assert wet_res["sag_db"] < 0.0  # Measurable power-amp sag
        assert wet_res["touch_clean"] < 1.0  # Soft notes cleaned up
        decoded, sr = amp.decode_wav_bytes(base64.b64decode(wet_res["wav_base64"]))
        assert sr == 48000
        assert decoded.shape[0] == int(1.2 * 48000)
        assert np.all(np.isfinite(decoded))

        # Bypass returns exact dry signal
        sr_in = 48000
        t = np.arange(sr_in // 4, dtype=np.float32) / sr_in
        dry = (0.3 * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32)
        dry_path = tmp_path / "human_take.wav"
        dry_path.write_bytes(amp.encode_wav_pcm16(dry, sr_in))

        byp_res = amp.render_preview(rig_id="modern-high-gain", bypass=True, input_path=str(dry_path))
        byp_audio, _ = amp.decode_wav_bytes(base64.b64decode(byp_res["wav_base64"]))
        assert np.max(np.abs(byp_audio[:, 0] - dry)) < 1e-3

        # Non-destructive guard: refusing to overwrite source audio
        with self.assertRaisesRegex(ValueError, "non-destructive"):
            amp.render_preview(rig_id="clean-twin", input_path=str(dry_path), output_path=str(dry_path))

        # Safe separate output path works cleanly
        out_path = tmp_path / "amp_preview.wav"
        saved = amp.render_preview(rig_id="british-crunch", input_path=str(dry_path), output_path=str(out_path))
        assert out_path.is_file()
        assert Path(saved["wav_path"]) == out_path.resolve()

    def test_rest_handler_routes(self):
        tmp_path, monkeypatch = self.tmp_path, self.monkeypatch
        monkeypatch.setenv("HYPNOMIX_AMPS_DIR", str(tmp_path / "amps"))
        monkeypatch.setenv("HYPNOMIX_TONE3000_DIR", str(tmp_path / "amps" / "tone3000"))

        # Unmatched route -> None
        assert amp.handle("GET", "/api/daw/other", {}) is None

        # GET library
        status, data = amp.handle("GET", "/api/daw/amp-modeler/library", {})
        assert status == 200 and data["ok"] is True
        assert len(data["presets"]) == 6

        # POST import-nam
        status, data = amp.handle(
            "POST",
            "/api/daw/amp-modeler/import-nam",
            {"filename": "test_rig.nam", "content": _make_nam_json(name="Test Rig")},
        )
        assert status == 200 and data["model"]["name"] == "Test Rig"

        # POST import-ir
        ir = np.zeros(64, dtype=np.float32)
        ir[0] = 0.9
        ir_b64 = base64.b64encode(amp.encode_wav_pcm16(ir, 48000)).decode("ascii")
        status, data = amp.handle(
            "POST",
            "/api/daw/amp-modeler/import-ir",
            {"filename": "my_cab.wav", "wav_base64": ir_b64},
        )
        assert status == 200 and data["ir"]["name"] == "my_cab"

        # POST scan sees both imported assets
        status, data = amp.handle("POST", "/api/daw/amp-modeler/scan", {})
        assert status == 200
        assert len(data["nam_models"]) == 1
        assert len(data["user_irs"]) == 1

        # POST tone-match via wav_base64
        sr = 48000
        t = np.arange(sr // 2, dtype=np.float32) / sr
        ref_wav = amp.encode_wav_pcm16(0.5 * np.sin(2 * np.pi * 95.0 * t), sr)
        status, data = amp.handle(
            "POST",
            "/api/daw/amp-modeler/tone-match",
            {"wav_base64": base64.b64encode(ref_wav).decode("ascii")},
        )
        assert status == 200 and data["recommended_rig"]["id"] == "warm-bass-di"

        # POST preview
        status, data = amp.handle(
            "POST",
            "/api/daw/amp-modeler/preview",
            {"rig_id": "clean-twin", "duration_sec": 0.6},
        )
        assert status == 200 and data["ok"] is True and len(data["wav_base64"]) > 100

        # Bad import returns 400
        status, data = amp.handle(
            "POST",
            "/api/daw/amp-modeler/import-nam",
            {"filename": "bad.nam", "content": "{"},
        )
        assert status == 400 and data["ok"] is False

    def test_ui_assets_exist_and_have_accessibility_and_theme_hooks(self):
        js_path = DAW_DIR / "js" / "amp_modeler.js"
        css_path = DAW_DIR / "css" / "amp_modeler.css"
        assert js_path.is_file()
        assert css_path.is_file()

        js_text = js_path.read_text(encoding="utf-8")
        css_text = css_path.read_text(encoding="utf-8")

        # Mount hooks, ARIA & explicit SVG dimensions (WebKit safety)
        assert "HX.ampModeler" in js_text
        assert "role: 'slider'" in js_text
        assert "aria-label" in js_text
        assert "svg.setAttribute('width', '58')" in js_text
        assert "svg.setAttribute('height', '58')" in js_text
        assert "tone3000.com" in js_text

        # Light & Dark theme support + responsive layout
        assert '[data-theme="light"]' in css_text
        assert '[data-theme="paper"]' in css_text
        assert '[data-theme="session-classic"]' in css_text
        assert "var(--bg1)" in css_text
        assert "@media" in css_text


# ---------------------------------------------------------------- Shared set-up for the tests below
def _find_amp_source() -> Path:
    env = os.environ.get("HYPNOAMP_SOURCE")
    if env:
        return Path(env)
    vendored = Path(__file__).resolve().parents[1] / "native" / "hypnoamp"
    if (vendored / "src" / "hx_hypnoamp_core.c").is_file():
        return vendored
    return Path(__file__).resolve().parents[2] / "ai-producer" / "plugins" / "hypnoamp"


AMP_SOURCE = _find_amp_source()


@functools.lru_cache(maxsize=None)
def _build_native_engine():
    """The real C engine, built once from the plug-in's source."""
    if os.name == "nt":
        raise unittest.SkipTest("native C build test runs via CMake/MSVC on Windows")
    cc = _cc.compiler()
    source = AMP_SOURCE / "src" / "hx_hypnoamp_core.c"
    if not cc or not source.is_file():
        raise unittest.SkipTest("needs a C compiler and the HypnoAmp source (set HYPNOAMP_SOURCE)")
    folder = new_folder()
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    out = folder / "libhypnoamp.so"
    subprocess.run([cc, "-O2", "-std=c11", "-fPIC", "-shared", str(source), "-o", str(out), "-lm"],
                   check=True, capture_output=True, timeout=120)
    lib = amp._bind_native(str(out))
    assert lib is not None
    return lib


class AmpCase(FixtureCase):
    @functools.cached_property
    def library(self) -> Path:
        """An empty amp library inside a pretend home folder."""
        home = self.tmp_path / "home"
        root = home / ".hypnomix" / "amps"
        root.mkdir(parents=True)
        self.monkeypatch.setenv("HOME", str(home))
        self.monkeypatch.setenv("USERPROFILE", str(home))
        self.monkeypatch.setenv("HYPNOMIX_AMPS_DIR", str(root))
        self.monkeypatch.setenv("HYPNOMIX_TONE3000_DIR", str(root / "tone3000"))
        return root

    @property
    def native_engine(self):
        return _build_native_engine()


def _post(route: str, body, method: str = "POST"):
    reply = amp.handle(method, "/api/daw/amp-modeler" + route, body)
    json.dumps(reply[1], allow_nan=False)  # the server must be able to send every reply
    return reply


def _pluck(sr: int = 48000, sec: float = 0.5, freq: float = 196.0) -> np.ndarray:
    t = np.arange(int(sr * sec)) / sr
    return (0.4 * np.sin(2 * np.pi * freq * t) * np.exp(-4 * t)).astype(np.float32)


def _capture(arch: str, *, bad_count: bool = False, **over) -> str:
    """A small, complete capture whose network HypnoAmp can really run."""
    rng = np.random.default_rng(3)
    if arch == "Linear":
        config, n = {"receptive_field": 24, "bias": True}, 25
    elif arch == "LSTM":
        h = 4
        config, n = {"input_size": 1, "hidden_size": h, "num_layers": 1}, 4 * h * (1 + h) + 6 * h + h + 1
    else:
        ch, k, dil = 4, 3, [1, 2, 4]
        config = {
            "layers": [{
                "input_size": 1, "condition_size": 1, "head_size": 1, "channels": ch, "kernel_size": k,
                "dilations": dil, "activation": "Tanh", "gated": False, "head_bias": True,
            }],
            "head": None, "head_scale": 0.02,
        }
        n = ch + len(dil) * (ch * ch * k + ch + ch + ch * ch + ch) + ch + 1 + 1
    weights = (rng.uniform(-0.4, 0.4, n - 1 if bad_count else n)).round(5).tolist()
    doc = {"version": "0.5.4", "architecture": arch, "config": config, "weights": weights,
           "sample_rate": 48000, "metadata": {"name": f"{arch} capture", "loudness": -18.0}}
    doc.update(over)
    return json.dumps(doc)


# ---------------------------------------------------------------- #8 Previews never replace a file


class PreviewsNeverReplaceAFile(AmpCase):
    def test_preview_refuses_every_spelling_of_its_source_files(self):
        self.library
        tmp_path = self.tmp_path
        take = tmp_path / "Human Take.wav"
        take.write_bytes(amp.encode_wav_pcm16(_pluck(), 48000))
        ir = tmp_path / "Cab.wav"
        ir.write_bytes(_make_float32_wav(np.r_[1.0, np.zeros(63)]))
        nam = tmp_path / "Rig.nam"
        nam.write_text(_capture("Linear"), encoding="utf-8")
        link = tmp_path / "link.wav"
        os.link(take, link)
        before = {p: p.read_bytes() for p in (take, ir, nam)}

        sources = {"input_path": str(take), "ir_path": str(ir), "nam_path": str(nam)}
        for target in (
            take,
            tmp_path / "HUMAN TAKE.WAV",  # the same file on a case-insensitive disk (APFS, NTFS)
            tmp_path / "human take.wav",
            ir,
            tmp_path / "CAB.wav",
            nam,
            tmp_path / "x" / ".." / "Human Take.wav",
            link,
        ):
            with self.assertRaisesRegex(ValueError, "non-destructive"):
                amp.render_preview(output_path=str(target), duration_sec=0.5, **sources)
        assert {p: p.read_bytes() for p in before} == before
        assert sorted(p.name for p in tmp_path.iterdir()) == ["Cab.wav", "Human Take.wav", "Rig.nam", "home", "link.wav"]

    def test_preview_refuses_any_existing_file_and_picks_free_names(self):
        self.library
        tmp_path = self.tmp_path
        other = tmp_path / "someone elses mix.wav"
        other.write_bytes(b"precious")
        with self.assertRaisesRegex(ValueError, "non-destructive"):
            amp.render_preview(output_path=str(other), duration_sec=0.5)
        assert other.read_bytes() == b"precious"

        saved = [amp.render_preview(rig_id="clean-twin", save=True, duration_sec=0.5)["wav_path"] for _ in range(3)]
        assert len(set(saved)) == 3 and all(Path(p).is_file() for p in saved)


# ---------------------------------------------------------------- #9 Imports


class Imports(AmpCase):
    def test_importing_the_same_name_twice_keeps_both_files(self):
        library = self.library
        names = [amp.import_nam("Plexi.nam", _capture("Linear", metadata={"name": n}))["filename"] for n in "abc"]
        assert names == ["Plexi.nam", "Plexi_2.nam", "Plexi_3.nam"]
        texts = [(library / "tone3000" / n).read_text(encoding="utf-8") for n in names]
        assert [json.loads(t)["metadata"]["name"] for t in texts] == ["a", "b", "c"]

        wavs = [amp.encode_wav_pcm16(np.r_[level, np.zeros(63)], 48000) for level in (0.9, 0.5)]
        irs = [amp.import_ir("Cab.wav", w)["filename"] for w in wavs]
        assert irs == ["Cab.wav", "Cab_2.wav"]
        assert [(library / "irs" / n).read_bytes() for n in irs] == wavs
        # A differently-cased name is the same file on Mac and Windows disks: it must not replace it either
        amp.import_ir("CAB.WAV", wavs[1])
        assert (library / "irs" / "Cab.wav").read_bytes() == wavs[0]

    def test_import_names_survive_unicode_and_windows_device_names(self):
        self.library
        text = _capture("Linear")
        names = [amp.import_nam(n, text)["filename"] for n in ("naïve 日本.nam", "日本.nam", "東京.nam", "???.nam", "!!!.nam")]
        assert len({n.casefold() for n in names}) == 5
        assert "imported.nam" not in names
        assert len(amp.scan_library()["nam_models"]) == 5

        for reserved in ("CON", "prn", "AUX", "nul", "COM1", "com9", "LPT1", "lpt9", "CON.old"):
            stem = amp.import_nam(reserved + ".nam", text)["filename"].split(".")[0].upper()
            assert stem not in {"CON", "PRN", "AUX", "NUL"} and not re.fullmatch(r"(COM|LPT)\d", stem)

        long_name = amp.import_nam("é" * 400 + ".nam", text)["filename"]
        assert len(long_name.encode("utf-8")) <= 255 and long_name.endswith(".nam")


# ---------------------------------------------------------------- #10 Malformed requests
DEEP = "[" * 100_000 + "]" * 100_000
INF = float("inf")


class MalformedRequests(AmpCase):
    @cases(
        "route, body",
        [
            ("/preview", {"post_eq": [{"gain_db": None}]}),
            ("/preview", {"post_eq": [{"gain_db": INF}]}),
            ("/preview", {"post_eq": [None]}),
            ("/preview", {"post_eq": {"gain_db": 1}}),
            ("/preview", {"post_eq": [{"gain_db": 1}] * 10_000}),
            ("/preview", {"sample_rate": [1]}),
            ("/preview", {"sample_rate": 4_000_000}),
            ("/preview", {"sample_rate": 7999}),
            ("/preview", {"sample_rate": 192_001}),
            ("/preview", {"sample_rate": 10**400}),
            ("/preview", {"sample_rate": True}),
            ("/preview", {"sample_rate": "48000; rm"}),
            ("/preview", {"samples": {}}),
            ("/preview", {"samples": []}),
            ("/preview", {"samples": [[1, 2], [3]]}),
            ("/preview", {"samples": ["a", None]}),
            ("/preview", {"params": [1]}),
            ("/preview", {"params": {"gain": {}}}),
            ("/preview", {"params": {"gain": 10**400}}),
            ("/preview", {"bypass": "maybe"}),
            ("/preview", {"duration_sec": []}),
            ("/preview", {"rig_id": ["x"]}),
            ("/preview", {"rig_id": "no-such-rig"}),
            ("/preview", {"cab_id": 7}),
            ("/preview", {"nam_id": {"a": 1}}),
            ("/preview", {"wav_base64": "!!!"}),
            ("/preview", {"wav_base64": 5}),
            ("/preview", {"input_path": "a\0b.wav"}),
            ("/tone-match", {"samples": {}}),
            ("/tone-match", {"samples": [0.1] * 4000, "sample_rate": 4_000_000}),
            ("/tone-match", {}),
            ("/import-nam", {"filename": "x.nam", "content": DEEP}),
            ("/import-nam", {"filename": "x.nam", "content": '{"config":' + DEEP + "}"}),
            ("/import-nam", {"filename": "x.nam", "content": None}),
            ("/import-nam", {"filename": "x.nam", "content": "\ud800"}),
            ("/import-nam", {"filename": "x.nam", "content": _capture("LSTM").replace('"num_layers": 1', '"num_layers": Infinity')}),
            ("/import-nam", {"filename": "x.nam", "content": _capture("Linear", weights=[[1.0]])}),
            ("/import-ir", {"filename": "x.wav", "wav_base64": None}),
            ("/import-ir", {"filename": "x.wav", "wav_base64": base64.b64encode(b"RIFF").decode()}),
            ("/preview", [1, 2]),
            ("/import-nam", None),
        ],
    )
    def test_malformed_requests_get_a_clean_reply(self, route: str, body):
        library = self.library
        status, data = _post(route, body)
        if route == "/preview" and not isinstance(body, dict):
            assert status == 200  # a body that is not an object counts as an empty one
            return
        assert status == 400 and data["ok"] is False
        assert data["error"] and "Traceback" not in data["error"] and "/" not in data["error"].replace("w/", "")
        assert not list(library.rglob("*.nam")) and not list(library.rglob("*.wav"))

    def test_broken_sample_values_never_reach_the_output(self):
        self.library
        status, data = _post("/preview", {"samples": [0.1, INF, float("nan"), -INF, 1e300] * 2000})
        assert status == 200
        audio, _ = amp.decode_wav_bytes(base64.b64decode(data["wav_base64"]))
        assert np.all(np.isfinite(audio)) and np.max(np.abs(audio)) <= 1.0


# ---------------------------------------------------------------- #11 Confinement and size caps


class ConfinementAndSizeCaps(AmpCase):
    def test_requests_cannot_probe_or_open_files_outside_the_library(self):
        self.library
        tmp_path = self.tmp_path
        secret = tmp_path / "secret.txt"
        secret.write_text("key", encoding="utf-8")
        not_audio = tmp_path / "fake.wav"
        not_audio.write_text("key", encoding="utf-8")
        paths = [secret, not_audio, tmp_path / "missing.wav", tmp_path, "/etc/passwd", "/dev/zero", "/dev/zero.wav"]
        for route, key in (("/preview", "input_path"), ("/tone-match", "audio_path")):
            replies = {json.dumps(_post(route, {key: str(p)})) for p in paths}
            assert len(replies) == 1 and '"ok": false' in replies.pop()

        real = tmp_path / "real.wav"
        real.write_bytes(_make_float32_wav(np.r_[1.0, np.zeros(63)]))
        capture = tmp_path / "real.nam"
        capture.write_text(_capture("Linear"), encoding="utf-8")
        for key, found, ext in (("ir_path", real, ".wav"), ("nam_path", capture, ".nam")):
            replies = {json.dumps(_post("/preview", {key: str(p)})) for p in (found, tmp_path / f"gone{ext}", "/etc/passwd")}
            assert len(replies) == 1 and '"ok": false' in replies.pop()

    def test_file_size_caps(self):
        self.library
        tmp_path = self.tmp_path
        def sparse(name: str, size: int) -> str:
            with open(tmp_path / name, "wb") as f:
                f.truncate(size + 1)
            return str(tmp_path / name)

        for key, name, cap, mb in (
            ("input_path", "big.wav", amp.MAX_AUDIO_BYTES, 50),
            ("ir_path", "ir.wav", amp.MAX_IR_BYTES, 10),
            ("nam_path", "big.nam", amp.MAX_NAM_BYTES, 25),
        ):
            assert cap == mb * 1024 * 1024
            with self.assertRaisesRegex(ValueError, f"larger than {mb} MB"):
                amp.render_preview(duration_sec=0.5, **{key: sparse(name, cap)})

    @cases("rate", [8000, 192000])
    def test_sample_rate_limits_are_inclusive(self, rate: int):
        self.library
        status, data = _post("/preview", {"sample_rate": rate, "duration_sec": 0.5})
        assert status == 200 and data["sample_rate"] == rate


# ---------------------------------------------------------------- #17 BOM, #18 same rules as the engine


def _verdict(raw: bytes):
    """What the Python reader decides about a capture: (mode, reason), or None when it refuses it."""
    try:
        info = amp._parse_nam(raw.decode("utf-8-sig"), "x.nam").info
    except ValueError:
        return None
    return info["inference_mode"], info["mode_reason"]


class SameRulesAsTheEngine(AmpCase):
    def test_utf8_bom_capture(self):
        library = self.library
        folder = library / "tone3000"
        folder.mkdir()
        (folder / "bom.nam").write_bytes(b"\xef\xbb\xbf" + _capture("Linear").encode("utf-8"))
        lib = amp.scan_library()
        assert [m["name"] for m in lib["nam_models"]] == ["Linear capture"] and lib["errors"] == []
        status, data = _post("/preview", {"nam_id": lib["nam_models"][0]["id"], "duration_sec": 0.5})
        assert status == 200 and data["nam_mode"] == "neural"
        assert amp.import_nam("again.nam", "﻿" + _capture("Linear"))["name"] == "Linear capture"

    def test_python_and_c_accept_exactly_the_same_captures(self):
        native_engine = self.native_engine
        def c_verdict(raw: bytes):
            note = ctypes.create_string_buffer(128)
            mode = native_engine.hx_nam_describe(raw, len(raw), note, 128)
            return ({1: "neural", 2: "tone_profile"}[mode], note.value.decode("utf-8")) if mode > 0 else None

        good = [_capture(a) for a in ("Linear", "LSTM", "WaveNet")]
        corpus = good + [_capture("LSTM", bad_count=True), _make_nam_json(), "", "[]", "{", "﻿" + good[0], good[0] + " x"]
        for version in (5, None, "", "0.5.4", [], "9"):
            corpus.append(_capture("Linear", version=version))
        for weights in ([], [[1.0]], {"a": 1}, [True], ["1"], [None], "x"):
            corpus.append(_capture("Linear", weights=weights))
        for depth in (28, 29, 30, 31, 32, 33, 34, 500):
            corpus.append(good[0][:-1] + ', "extra": ' + "[" * depth + "]" * depth + "}")
        for number in ("1e300", "-1e300", "1e999", "NaN", "Infinity", "01", "1.", ".5", "+1", "0x10", "-0", "1E2", "1e-400"):
            corpus.append(good[0].replace('"weights": [', f'"weights": [{number}, ', 1))
            corpus.append(good[0].replace("48000", number, 1))
            corpus.append(good[1].replace('"num_layers": 1', f'"num_layers": {number}'))
            corpus.append(good[0].replace('"loudness": -18.0', f'"input_level_dbu": {number}'))

        # ...and a few thousand damaged copies
        rng = random.Random(11)
        bits = ['"', "{", "}", "[", "]", ",", ":", "\\", "\t", "\x01", "1", "-", ".", "e", "null", "true", "\\ud800", "é"]
        for _ in range(3000):
            text = rng.choice(good)
            for _ in range(rng.randint(1, 3)):
                i = rng.randrange(len(text))
                text = text[:i] + rng.choice(bits) + text[i + rng.randint(0, 2):]
            corpus.append(text)

        raws = [t.encode("utf-8") for t in corpus] + [good[0].encode().replace(b"Linear c", b"\xff\xfe c")]
        verdicts = [(raw, _verdict(raw), c_verdict(raw)) for raw in raws]
        assert [v for v in verdicts if v[1] != v[2]] == []
        kinds = {v[1] and v[1][0] for v in verdicts}
        assert kinds == {"neural", "tone_profile", None}  # the corpus really covers all three


# ---------------------------------------------------------------- #7, #19 Honest modes, one sound


class HonestModes(AmpCase):
    def test_only_a_network_that_really_runs_is_called_neural(self):
        self.library
        for arch in ("Linear", "LSTM", "WaveNet"):
            model = amp.import_nam(f"{arch}.nam", _capture(arch))
            assert model["inference_mode"] == "neural" and not model["mode_reason"]
            _, played = _post("/preview", {"nam_id": model["id"], "duration_sec": 0.5})
            assert played["nam_mode"] == "neural"
        for name, text in {"short": _capture("LSTM", bad_count=True), "layout": _make_nam_json()}.items():
            model = amp.import_nam(f"{name}.nam", text)
            assert model["inference_mode"] == "tone_profile" and model["mode_reason"]
            _, played = _post("/preview", {"nam_id": model["id"], "duration_sec": 0.5})
            assert played["nam_mode"] == "tone_profile" and played["nam_mode_reason"] == model["mode_reason"]
        _, builtin = _post("/preview", {"duration_sec": 0.5})
        assert builtin["nam_mode"] is None

    def test_linear_capture_preview_is_its_exact_filter(self):
        nam = amp._parse_nam(_capture("Linear"), "x.nam")
        x = np.random.default_rng(1).uniform(-0.5, 0.5, 2000)
        h, bias = nam.weights[:-1], nam.weights[-1]
        want = np.convolve(x, h)[: len(x)] + bias
        assert np.max(np.abs(amp._run_linear(nam, x) - want)) < 1e-9

    @cases("rate", [44100, 48000, 96000])
    def test_fallback_preview_sounds_like_the_c_engine(self, rate: int):
        library, native_engine, monkeypatch = self.library, self.native_engine, self.monkeypatch
        ir = library / "irs" / "room.wav"
        ir.parent.mkdir()
        t = np.arange(900) / 44100
        ir.write_bytes(_make_float32_wav(np.exp(-t * 300) * np.cos(2 * np.pi * 900 * t), 44100))
        captures = {}
        for arch in ("Linear", "LSTM", "WaveNet"):
            captures[arch] = library / f"{arch}.nam"
            captures[arch].write_text(_capture(arch), encoding="utf-8")
        jobs = [{"rig_id": r["id"]} for r in amp.BUILTIN_RIGS]
        jobs.append({"rig_id": "edge-tweed", "ir_path": str(ir)})
        jobs += [{"nam_path": str(p)} for p in captures.values()]

        for job in jobs:
            out = {}
            for name, lib in (("hypnoamp-native", native_engine), ("hypnoamp-numpy", None)):
                monkeypatch.setattr(amp, "_native_library", lambda lib=lib: lib)
                res = amp.render_preview(sample_rate=rate, duration_sec=0.8, **job)
                assert res["engine"] == name
                out[name] = amp.decode_wav_bytes(base64.b64decode(res["wav_base64"]))[0], res
            (a, ra), (b, rb) = out.values()
            error_db = 10 * np.log10(np.mean((a - b) ** 2) / np.mean(a**2) + 1e-20)
            assert error_db < -45.0, (job, error_db)
            assert ra["nam_mode"] == rb["nam_mode"] and abs(ra["sag_db"] - rb["sag_db"]) < 0.05


# ---------------------------------------------------------------- #20 Privacy


class SelectedClip(AmpCase):
    """Audition and Print on the clip selected in the open song."""

    def setUp(self):
        super().setUp()
        self.library
        # A real folder, as the app sees it (macOS temp folders are links)
        self.song = Path(os.path.realpath(self.tmp_path)) / "My Song"
        self.audio = self.song / "interchange" / "My Song" / "audiofiles"
        self.audio.mkdir(parents=True)
        self.monkeypatch.setattr(amp, "_open_session_dir", lambda: self.song)

    def take(self, sec: float = 1.0, name: str = "di.wav", freq: float = 196.0) -> Path:
        path = self.audio / name
        path.write_bytes(_make_float32_wav(_pluck(sec=sec, freq=freq)))
        return path

    def print_(self, **over):
        body = {"audio_path": str(self.audio / "di.wav"), "length_sec": 1.0, "track_name": "Guitar", "tone_name": "Edge Tweed"}
        return _post("/apply", {**body, **over})

    def audition(self, **body) -> np.ndarray:
        code, reply = _post("/preview", body)
        self.assertEqual(code, 200, reply)
        return amp.decode_wav_bytes(base64.b64decode(reply["wav_base64"]))[0]

    def test_the_audition_plays_the_clips_own_part_of_its_file(self):
        self.take(20.0)
        path = str(self.audio / "di.wav")
        for want, body in ((2.0, {"offset_sec": 1.0, "length_sec": 2.0}), (15.0, {"length_sec": 20.0}), (1.0, {"offset_sec": 19.0})):
            with self.subTest(body):
                self.assertAlmostEqual(len(self.audition(audio_path=path, **body)) / 48000, want, delta=0.01)
        # Dry bypass is the clip itself: the right place in the file, at the clip's own gain
        source = _pluck(sec=20.0)[24000:48000]
        dry = self.audition(audio_path=path, offset_sec=0.5, length_sec=0.5, gain_db=-6.0, bypass=True)
        dry = dry.reshape(len(dry), -1)[:, 0]
        self.assertGreater(np.corrcoef(dry, source)[0, 1], 0.999)
        # A bare name is looked for in the song's own folder; two mono files make one stereo sound
        self.assertEqual(len(self.audition(audio_path="di.wav", length_sec=0.5)), 24000)
        self.take(0.5, "s%L.wav")
        self.take(0.5, "s%R.wav", freq=440.0)
        both = self.audition(audio_paths=[str(self.audio / "s%L.wav"), str(self.audio / "s%R.wav")], bypass=True)
        self.assertEqual(both.shape[1], 2)
        self.assertLess(abs(np.corrcoef(both.T)[0, 1]), 0.5)

    def test_only_audio_inside_the_open_song_is_read(self):
        outside = self.tmp_path / "private.wav"
        outside.write_bytes(_make_float32_wav(_pluck()))
        inside = self.take()
        refs = [str(outside), str(self.tmp_path / "missing.wav"), "/etc/passwd", "/dev/zero", str(self.audio),
                str(self.audio / ".." / ".." / ".." / ".." / "private.wav"), "../private.wav", 7, "a\x00b.wav"]
        try:
            (self.audio / "link.wav").symlink_to(outside)
            refs.append(str(self.audio / "link.wav"))
        except OSError:
            pass                                            # Windows without the right to make links
        for route in ("/preview", "/apply"):
            with self.subTest(route):
                replies = [_post(route, {"audio_path": ref, "length_sec": 1.0, "session_dir": str(self.tmp_path)}) for ref in refs]
                self.assertTrue(all(code == 400 and reply["ok"] is False for code, reply in replies), replies)
                self.assertEqual(len({json.dumps(r) for ref, r in zip(refs, replies) if isinstance(ref, str)}), 1, replies)
                pair = _post(route, {"audio_paths": [str(inside), str(outside)], "length_sec": 1.0})
                self.assertEqual(pair, replies[0])
        self.assertFalse((self.song / amp.PRINTS_FOLDER).exists())
        self.monkeypatch.setattr(amp, "_open_session_dir", lambda: None)
        for route in ("/preview", "/apply"):
            code, reply = _post(route, {"audio_path": str(inside)})
            self.assertEqual((code, reply["error"]), (400, "Open a song and select an audio clip first."))

    def test_the_open_song_comes_from_the_engine(self):
        from hypnomix.app import daw

        self.monkeypatch.undo()
        self.library
        for folder, want in ((str(self.song), self.song), (None, None), (str(self.song / "gone"), None)):
            self.monkeypatch.setattr(daw.ENGINE, "_session_dir", lambda folder=folder: folder)
            self.assertEqual(amp._open_session_dir(), want)

    def test_a_print_is_a_new_24_bit_file_and_the_dry_take_is_untouched(self):
        import soundfile as sf

        take = self.take(1.0)
        before = take.read_bytes()
        code, first = self.print_()
        self.assertEqual(code, 200, first)
        kept = Path(first["import_path"]).read_bytes()
        second = self.print_(rig_id="modern-high-gain")[1]
        self.assertEqual([first["filename"], second["filename"]], ["Guitar - Edge Tweed.wav", "Guitar - Edge Tweed_2.wav"])
        self.assertEqual(Path(first["import_path"]).read_bytes(), kept)
        self.assertEqual(take.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in (self.song / amp.PRINTS_FOLDER).iterdir()), [first["filename"], second["filename"]])
        for reply in (first, second):
            path = Path(reply["import_path"])
            self.assertEqual(path.parent, self.song / "amp-prints")
            info = sf.info(str(path))
            self.assertEqual((info.subtype, info.samplerate, info.frames), ("PCM_24", 48000, 48000))
            audio, _ = sf.read(str(path))
            self.assertTrue(0.01 < np.abs(audio).max() < 1.0)
            self.assertNotIn(str(self.song), json.dumps({k: v for k, v in reply.items() if k != "import_path"}))

    def test_a_print_uses_the_capture_and_the_cab_on_the_panel(self):
        self.take()
        nam = _post("/import-nam", {"filename": "a.nam", "content": _capture("Linear")})[1]["model"]["id"]
        wav = base64.b64encode(amp.encode_wav_pcm16(np.r_[0.9, np.zeros(63)], 48000)).decode("ascii")
        ir = _post("/import-ir", {"filename": "b.wav", "wav_base64": wav})[1]["ir"]["id"]
        prints = [self.print_(**over) for over in ({}, {"nam_id": nam}, {"nam_id": nam, "ir_id": ir})]
        self.assertEqual([code for code, _ in prints], [200] * 3)
        self.assertEqual(len({Path(reply["import_path"]).read_bytes() for _, reply in prints}), 3)
        self.assertEqual([reply["nam_mode"] for _, reply in prints][1], "neural")

    def test_a_print_is_as_loud_as_the_dry_take(self):
        import soundfile as sf
        from hypnomix.app.daw_render import measure_lufs

        quiet = self.take(4.0).read_bytes()
        dry = amp.decode_wav_bytes(quiet)[0]
        for over in ({"rig_id": "modern-high-gain"}, {"rig_id": "warm-bass-di", "params": {"master": 1.0}}, {"rig_id": "clean-twin", "params": {"master": 0.2}}):
            with self.subTest(over):
                code, reply = self.print_(length_sec=4.0, **over)
                self.assertEqual(code, 200, reply)
                wet, sr = sf.read(reply["import_path"], always_2d=True)
                off = measure_lufs(wet, sr) - measure_lufs(dry, 48000)
                self.assertLess(np.abs(wet).max(), 1.0)
                self.assertLess(off, 1.0)
                if np.abs(wet).max() < 0.99:                # room was left, so it is not quieter either
                    self.assertGreater(off, -1.0)

    def test_names_never_leave_the_prints_folder(self):
        self.take()
        for name in ("../../up", "/etc/x", "a/b\\c", "", "CON", "Ünï · 吉他"):
            with self.subTest(name):
                code, reply = self.print_(track_name=name, tone_name=name)
                self.assertEqual(code, 200, reply)
                path = Path(reply["import_path"])
                self.assertTrue(path.is_file())
                self.assertEqual(path.parent, self.song / amp.PRINTS_FOLDER)

    def test_what_cannot_be_printed_leaves_no_file(self):
        self.take()
        for words, over in (("Bypass", {"bypass": True}), ("Bypass", {"params": {"bypass": True}}),
                            ("longer than 10 minutes", {"length_sec": 601}), ("no audio", {"offset_sec": 50}),
                            ("no audio", {"length_sec": 0})):
            with self.subTest(over):
                code, reply = self.print_(**over)
                self.assertEqual(code, 400)
                self.assertIn(words, reply["error"])
        self.assertFalse((self.song / amp.PRINTS_FOLDER).exists())

    def test_a_long_print_sounds_like_one_pass(self):
        rng = np.random.default_rng(5)
        sr = 8000
        x = (_pluck(sr, 1.0)[np.arange(sr * 45) % sr] * 0.5 + rng.normal(0, 1e-3, sr * 45)).astype(np.float32)[:, None]
        rig = next(r for r in amp.BUILTIN_RIGS if r["id"] == "edge-tweed")
        render = functools.partial(amp._render_numpy, sr=sr, rig=rig, p=dict(rig["params"]), cab_index=0, ir=None, nam_text=None)
        whole, parts = render(x).audio, amp._in_blocks(x, sr, render).audio
        self.assertEqual(parts.shape, whole.shape)
        error = np.sqrt(np.mean((parts - whole) ** 2) / np.mean(whole ** 2))
        self.assertLess(20 * np.log10(error + 1e-12), -40)


class FriendlyCaptureErrors(AmpCase):
    def test_a_file_that_is_not_a_capture_is_named_plainly(self):
        self.library
        want = "This file isn't a valid Neural Amp (.nam) file."
        for content in ("hello, this is a text file", "{not valid json", "[1, 2]", "RIFF\x00\x00"):
            with self.subTest(content):
                code, reply = _post("/import-nam", {"filename": "x.nam", "content": content})
                self.assertEqual((code, reply["error"]), (400, want))


class Privacy(AmpCase):
    def test_no_reply_contains_the_home_folder(self):
        self.library
        nam = _post("/import-nam", {"filename": "a.nam", "content": _capture("Linear")})[1]
        wav = base64.b64encode(amp.encode_wav_pcm16(np.r_[0.9, np.zeros(63)], 48000)).decode("ascii")
        ir = _post("/import-ir", {"filename": "b.wav", "wav_base64": wav})[1]
        lib = _post("/library", {}, "GET")[1]
        play = _post("/preview", {"nam_id": nam["model"]["id"], "ir_id": ir["ir"]["id"], "duration_sec": 0.5, "save": True})
        assert play[0] == 200 and play[1]["cab_id"] == "custom-ir"
        # The label a reply shows can be sent back
        again = _post("/preview", {"nam_path": nam["model"]["path"], "ir_path": ir["ir"]["path"], "duration_sec": 0.5})
        assert again[0] == 200

        assert lib["directories"] == {"amps_dir": "~/.hypnomix/amps", "tone3000_dir": "~/.hypnomix/amps/tone3000"}
        home = os.environ["HOME"]
        for reply in (nam, ir, lib, play[1], again[1]):
            text = json.dumps({k: v for k, v in reply.items() if k != "wav_base64"})
            for private in (home, os.path.realpath(home), "/Users/"):
                assert private not in text


# ---------------------------------------------------------------- #12 The panel, run in Node
DOM_HARNESS = r"""
'use strict';
const assert = require('assert');
const fs = require('fs');

/* Just enough of a browser. Like a real one, it drops keyboard focus and pointer capture
   the moment the element that holds them leaves the page. */
const byTag = new Map();
let created = 0;
class El {
  constructor(tag) {
    created++;
    this.tagName = tag.toUpperCase(); this.childNodes = []; this.parentNode = null;
    this.attrs = {}; this.listeners = {}; this.style = {}; this.hidden = false; this.text = null; this._value = '';
    const names = new Set();
    this.names = names;
    this.classList = {
      add: (c) => names.add(c), remove: (c) => names.delete(c), contains: (c) => names.has(c),
      toggle: (c, on = !names.has(c)) => (on ? names.add(c) : names.delete(c), on),
    };
  }
  get children() { return this.childNodes.filter((c) => c.text === null); }
  get isConnected() { return this === document.body || !!(this.parentNode && this.parentNode.isConnected); }
  get textContent() { return this.text !== null ? this.text : this.childNodes.map((c) => c.textContent).join(''); }
  set textContent(t) { this.replaceChildren(document.createTextNode(String(t))); }
  set innerHTML(t) { assert.strictEqual(t, ''); this.replaceChildren(); }
  get value() {
    if (this.tagName !== 'SELECT') return this._value;
    return this.children.some((o) => o.attrs.value === this._value) ? this._value : '';
  }
  set value(v) { this._value = String(v); }
  setAttribute(k, v) {
    if (k === 'class') String(v).split(' ').forEach((c) => this.names.add(c));
    if (k === 'hidden') this.hidden = true;
    if (k === 'value') this._value = String(v);
    this.attrs[k] = String(v);
  }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  append(...kids) { kids.forEach((k) => { k.remove(); k.parentNode = this; this.childNodes.push(k); }); }
  appendChild(k) { this.append(k); return k; }
  replaceChildren(...kids) { [...this.childNodes].forEach((c) => c.remove()); this.append(...kids); }
  remove() {
    if (!this.parentNode) return;
    const lost = this.all();
    if (lost.includes(document.activeElement)) document.activeElement = document.body;
    if (lost.includes(captured.el)) captured.el = null;
    this.parentNode.childNodes = this.parentNode.childNodes.filter((c) => c !== this);
    this.parentNode = null;
  }
  all() { return [this, ...this.childNodes.flatMap((c) => c.all())]; }
  find(test) { return this.all().find(test); }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  removeEventListener(t, f) { this.listeners[t] = (this.listeners[t] || []).filter((g) => g !== f); }
  focus() { if (this.isConnected) document.activeElement = this; }
  setPointerCapture() { assert(this.isConnected); captured.el = this; }
  click() { this.fire('click'); }
  fire(type, props = {}) {
    const e = Object.assign({
      type, target: this, defaultPrevented: false, propagationStopped: false,
      preventDefault() { this.defaultPrevented = true; },
      stopPropagation() { this.propagationStopped = true; },
    }, props);
    for (let n = this; n; n = n.parentNode) {
      (n.listeners[type] || []).slice().forEach((f) => f(e));
      if (e.propagationStopped) return e;
    }
    if (this !== document && !e.propagationStopped) (document.listeners[type] || []).slice().forEach((f) => f(e));
    return e;
  }
}
const captured = { el: null };
const document = { listeners: {}, activeElement: null,
  createElement: (t) => new El(t), createElementNS: (_, t) => new El(t),
  createTextNode: (t) => { const n = new El('#text'); n.text = t; return n; },
  addEventListener: El.prototype.addEventListener };
document.body = new El('body');
document.activeElement = document.body;

const changes = [];
const requests = [];
let replies = {};
const flush = async () => { for (let i = 0; i < 40; i++) await null; };
globalThis.document = document;
globalThis.CustomEvent = class { constructor(type, o) { this.type = type; this.detail = o.detail; } };
const heard = {};
const emit = (ev) => (heard[ev] || []).forEach((f) => f());
globalThis.window = { HX: { toast() {}, on: (ev, f) => (heard[ev] = heard[ev] || []).push(f) }, dispatchEvent: (e) => changes.push(e.detail) };
globalThis.fetch = async (url, o) => {
  const route = url.replace('/api/daw/amp-modeler', '');
  requests.push({ route, body: o.body ? JSON.parse(o.body) : null });
  const reply = replies[route];
  return { ok: !!reply, status: reply ? 200 : 503, json: async () => reply || { ok: false, error: 'offline' } };
};
(0, eval)(fs.readFileSync(process.argv[2], 'utf8'));
const panel = window.HX.ampModeler;
const dialOf = (label) => document.body.find((n) => n.attrs.role === 'slider' && (n.attrs['aria-label'] || '').startsWith(label));
const cls = (name) => document.body.find((n) => n.names.has(name));
const buttonNamed = (text) => document.body.find((n) => n.tagName === 'BUTTON' && n.textContent === text && !n.hidden);
const shownText = () => document.body.all().filter((n) => {
  for (let p = n; p; p = p.parentNode) if (p.hidden) return false;
  return n.text !== null;
}).map((n) => n.text).join('\n');
/** A song in the app: a guitar take on its own track, and what the engine and the track maker are asked. */
function openSong() {
  const HX = window.HX;
  const clip = { id: 'r7', name: 'DI Take', kind: 'audio' };
  const other = { id: 'r8', name: 'Verse', kind: 'audio' };
  const song = { clip, other, toasts: [], made: [], picked: [],
    track: { id: 't1', name: 'Guitar', color: '#abc', clips: [clip, other] },
    midi: { id: 'm1', name: 'Keys', kind: 'midi' },
    source: { path: '/songs/S/take.wav', paths: ['/songs/S/take.wav'], offsetS: 1.5, lengthS: 40, gainDb: -3, warped: false } };
  Object.assign(HX, {
    toast: (m) => song.toasts.push(m),
    S: { session: { name: 'S', path: '/songs/S' }, ui: { clipId: null } },
    api: { inApp: true }, mcp: { connected: true },
    findClip: (id) => { const c = song.track.clips.concat(song.midi).find((x) => x.id === id); return c ? { track: song.track, clip: c } : null; },
    select: (t, c) => { song.picked.push([t, c]); HX.S.ui.clipId = c; emit('select'); },
    stemSeparate: {
      clipSource: async () => song.source,
      addCompanionTrack: async (t, c, file, label) => { song.made.push([t.id, c.id, file, label]); return song.refuse ? null : { id: 'new' }; },
    },
  });
  song.select = (id) => { HX.S.ui.clipId = id; emit('select'); };
  return song;
}
const sentTo = (route) => requests.filter((r) => r.route === route).map((r) => r.body);
const pressed = (text) => buttonNamed(text).getAttribute('aria-pressed');
const off = (text) => buttonNamed(text).getAttribute('aria-disabled');
/* Pointer events go to whoever holds the capture, as in a browser */
const move = (y, more) => { if (captured.el) captured.el.fire('pointermove', Object.assign({ pointerId: 1, clientY: y }, more)); };

const TESTS = {
  async drag() {
    panel.open();
    const dial = dialOf('Gain');
    const cell = dial.parentNode;
    const nodes = document.body.all();
    const before = panel.getState().params.gain;
    const made = created;
    dial.fire('pointerdown', { pointerId: 1, clientY: 200, button: 0 });
    const seen = [];
    for (let y = 199; y >= 150; y--) {
      move(y);
      assert.strictEqual(captured.el, dial, 'the dial lost the pointer mid-drag');
      assert.strictEqual(dialOf('Gain'), dial, 'the dial was replaced mid-drag');
      seen.push(Number(dial.getAttribute('aria-valuenow')));
    }
    assert(Math.abs(panel.getState().params.gain - (before + 50 / 170)) < 0.002, 'the drag did not add up');
    assert(seen.every((v, i) => !i || v >= seen[i - 1]) && seen[49] > seen[0]);
    assert.strictEqual(document.activeElement, dial);
    const now = document.body.all().filter((n) => n.text === null);
    assert.deepStrictEqual(now, nodes.filter((n) => n.text === null), 'other elements were rebuilt');
    assert(created - made <= 50 * 2, 'a drag step may write only its value label (got ' + (created - made) + ' new nodes)');
    // The picture and the label follow the value
    const value = panel.getState().params.gain;
    const pointer = dial.find((n) => n.names.has('hx-amp-knob-ptr'));
    assert.strictEqual(pointer.getAttribute('transform'), `rotate(${(135 + 270 * value).toFixed(2)} 29 29)`);
    assert.strictEqual(cell.find((n) => n.names.has('hx-amp-knob-val')).textContent, (value * 10).toFixed(1));
    // Another finger does nothing; after release nothing moves
    dial.fire('pointermove', { pointerId: 2, clientY: 0 });
    dial.fire('pointerup', { pointerId: 1 });
    dial.fire('pointermove', { pointerId: 1, clientY: 0 });
    assert.strictEqual(panel.getState().params.gain, value);
  },
  async keyboard() {
    panel.open();
    const dial = dialOf('Human Touch');
    const feel = cls('hx-amp-feel-meter');
    const docKeys = [];
    document.addEventListener('keydown', (e) => docKeys.push(e.key));
    dial.focus();
    const start = panel.getState().params.sag;
    for (let i = 1; i <= 5; i++) {
      const ev = document.activeElement.fire('keydown', { key: 'ArrowUp' });
      assert(ev.defaultPrevented);
      assert(ev.propagationStopped, 'ArrowUp on a focused dial must stopPropagation');
      assert.strictEqual(document.activeElement, dial, 'focus left the dial after ArrowUp ' + i);
      assert(Math.abs(panel.getState().params.sag - (start + 0.04 * i)) < 1e-6);
    }
    for (let i = 0; i < 12; i++) {
      const ev = document.activeElement.fire('keydown', { key: 'ArrowDown' });
      assert(ev.propagationStopped, 'ArrowDown on a focused dial must stopPropagation');
    }
    assert.strictEqual(document.activeElement, dial);
    assert.strictEqual(dialOf('Human Touch'), dial);
    assert.strictEqual(dial.getAttribute('aria-valuenow'), '34');
    assert.strictEqual(dial.getAttribute('aria-valuetext'), '34%');
    assert(feel.textContent.includes('Tight Headroom (34% sag)'));
    document.activeElement.fire('keydown', { key: 'Home' });
    assert.strictEqual(panel.getState().params.sag, 0);
    document.activeElement.fire('keydown', { key: 'End' });
    assert.strictEqual(panel.getState().params.sag, 1);
    assert.strictEqual(document.activeElement, dial);
    assert.deepStrictEqual(docKeys, [], 'knob arrow, page, Home, and End keys must never bubble to document');
  },
  async cab_mix() {
    panel.open();
    const slider = document.body.find((n) => n.id === 'hx-amp-cab-mix');
    slider.focus();
    for (const v of ['80', '61', '40']) {
      slider.value = v;
      slider.fire('input');
      assert.strictEqual(document.body.find((n) => n.id === 'hx-amp-cab-mix'), slider);
      assert.strictEqual(document.activeElement, slider);
    }
    assert.strictEqual(panel.getState().params.cab_mix, 0.4);
    assert(slider.parentNode.textContent.includes('40%'));
  },
  async wheel_and_reset() {
    panel.open();
    const dial = dialOf('Bass');
    const start = panel.getState().params.bass;
    for (let i = 0; i < 100; i++) dial.fire('wheel', { deltaY: -1, deltaX: 0, deltaMode: 0 });
    assert(Math.abs(panel.getState().params.bass - (start + 0.04)) < 0.002, 'small trackpad moves must add up to one notch');
    dial.fire('dblclick');
    assert.strictEqual(panel.getState().params.bass, start);
    assert.strictEqual(dialOf('Bass'), dial);
  },
  async refresh_mid_drag() {
    // The library answer arriving, a script and the bypass button all leave a held knob alone
    replies['/library'] = { ok: true, nam_models: [{ id: 'n1', name: 'Plexi', architecture: 'LSTM', inference_mode: 'neural', mode_reason: '' }],
      user_irs: [], presets: [], cabs: [] };
    panel.open();
    const dial = dialOf('Mid');
    dial.fire('pointerdown', { pointerId: 1, clientY: 100, button: 0 });
    move(90);
    await flush();
    assert(shownText().includes('Plexi (LSTM)'));
    panel.setParams({ treble: 0.9, gain: 'loud', nonsense: 1 });
    panel.loadRig('clean-twin');
    buttonNamed('A/B Bypass').click();
    assert.strictEqual(captured.el, dial);
    assert.strictEqual(dialOf('Mid'), dial);
    const from = panel.getState().params.mid;
    move(73);
    assert(Math.abs(panel.getState().params.mid - (from + 0.1)) < 0.002);
    assert.deepStrictEqual(Object.keys(panel.getState().params).includes('nonsense'), false);
    assert.strictEqual(changes[changes.length - 1].bypass, true);
  },
  async honest_badge_and_ids() {
    const model = (id, mode, reason) => ({ id, name: 'Cap ' + id, architecture: 'WaveNet', weight_count: 9, inference_mode: mode,
      mode_reason: reason, path: '~/.hypnomix/amps/tone3000/' + id + '.nam' });
    replies = {
      '/library': { ok: true, nam_models: [model('real', 'neural', ''), model('near', 'tone_profile', 'The layout is unusual')],
        user_irs: [{ id: 'ir9', name: 'Room', duration_ms: 20, path: '~/.hypnomix/amps/irs/Room.wav' }],
        directories: { amps_dir: '/Users/someone/.hypnomix/amps', tone3000_dir: '/Users/someone/.hypnomix/amps/tone3000' } },
      '/preview': { ok: true, crest_db: 12, sag_db: -1, nam_mode: 'tone_profile', nam_mode_reason: 'The sample rate is too far off' },
    };
    panel.open();
    await flush();
    assert(!shownText().includes('Neural Capture') && !shownText().includes('Hybrid Tone Model'), 'built-in rigs carry no capture badge');
    assert(!document.body.textContent.includes('/Users/') && !document.body.textContent.includes('someone'));
    assert(shownText().includes('Drop folder: ~/.hypnomix/amps/tone3000'));

    const select = document.body.find((n) => n.attrs['aria-label'] === 'Installed .nam Models');
    const badge = cls('hx-amp-badge');
    const choose = (el, v) => { el.value = v; el.fire('change'); };
    choose(select, 'near');
    assert.strictEqual(badge.textContent, 'Hybrid Tone Model');
    assert(shownText().includes('The layout is unusual') && !shownText().includes('Neural Capture'));
    choose(select, 'real');
    assert.strictEqual(badge.textContent, 'Neural Capture');
    assert(badge.names.has('is-neural') && !shownText().includes('Hybrid'));

    choose(document.body.find((n) => (n.attrs['aria-label'] || '').startsWith('Cabinet Impulse')), 'user:ir9');
    const play = buttonNamed('Audition Tone');
    play.focus();
    play.click();
    assert.strictEqual(play.getAttribute('aria-disabled'), 'true');
    await flush();
    assert.strictEqual(document.activeElement, play, 'the button kept focus while busy');
    const { body } = requests.find((r) => r.route === '/preview');
    assert.strictEqual(body.nam_id, 'real');
    assert.strictEqual(body.ir_id, 'ir9');
    assert(!('nam_path' in body) && !('ir_path' in body) && !('cab_id' in body));
    // The engine says it could not run the network after all: the badge must follow
    assert.strictEqual(badge.textContent, 'Hybrid Tone Model');

    // The file disappears from the library
    replies['/scan'] = { ok: true, nam_models: [], user_irs: [], errors: [] };
    buttonNamed('Rescan Folder').click();
    await flush();
    assert.strictEqual(panel.getState().namModel, null);
    assert.strictEqual(panel.getState().userIrId, null);
    assert(shownText().includes('No longer in your library: Cap real, Room'));
  },
  async upload_limits() {
    const MB = 1024 * 1024;
    const toasts = [];
    let reads = 0;
    window.HX.toast = (msg) => toasts.push(msg);
    globalThis.FileReader = class {
      readAsDataURL() { reads++; this.result = 'data:audio/wav;base64,UklGRg=='; Promise.resolve().then(() => this.onload()); }
    };
    panel.open();
    await flush();
    const pick = async (input, name, size) => {
      toasts.length = 0; requests.length = 0; reads = 0;
      input.files = [{ name, size, text: async () => { reads++; return '{}'; } }];
      input.fire('change');
      await flush();
      return { toast: toasts.join(' | '), reads, routes: requests.map((r) => r.route) };
    };
    const inputs = document.body.all().filter((e) => e.attrs.type === 'file');
    const byRoute = {};
    for (const input of inputs) {
      for (const name of ['a.wav', 'a.nam']) {
        const small = await pick(input, name, 1000);
        if (small.routes.length) byRoute[small.routes[0]] = { input, name };
      }
    }
    assert.deepStrictEqual(Object.keys(byRoute).sort(), ['/import-ir', '/import-nam', '/tone-match']);

    for (const [route, cap, words] of [
      ['/tone-match', 18 * MB, 'Clip is larger than 18 MB \u2014 trim a short 10\u201330 second reference section for fast Tone Match'],
      ['/import-nam', 18 * MB, 'larger than 18 MB'],
      ['/import-ir', 10 * MB, 'larger than 10 MB'],
    ]) {
      const { input, name } = byRoute[route];
      const dial = dialOf('Gain');
      const over = await pick(input, name, cap + 1);
      assert(over.toast.includes(words), route + ': ' + over.toast);
      assert.deepStrictEqual([over.reads, over.routes], [0, []], route + ' read or sent a file that is too large');
      const fits = await pick(input, name, cap);
      assert.deepStrictEqual([fits.reads, fits.routes[0]], [1, route], route + ' refused a file at the limit');
      assert.strictEqual(dialOf('Gain'), dial, 'an upload must not rebuild the knobs');
    }
  },
  async source_choice() {
    replies['/preview'] = { ok: true, crest_db: 12, sag_db: -1 };
    panel.open();
    await flush();
    const dial = dialOf('Gain');
    // No app, then no selected clip: the riff plays, and both unusable buttons say what they wait for
    assert.deepStrictEqual([pressed('Selected Clip'), pressed('Built-in Test Riff'), off('Selected Clip'), off('Print to New Track')],
      ['false', 'true', 'true', 'true']);
    assert(buttonNamed('Print to New Track').getAttribute('title').includes('Open a song'));
    const song = openSong();
    emit('session');
    assert(buttonNamed('Print to New Track').getAttribute('title').includes('Select an audio clip'));
    song.select('m1');
    assert.strictEqual(off('Selected Clip'), 'true', 'a MIDI clip has no audio to audition');
    buttonNamed('Selected Clip').click();
    buttonNamed('Print to New Track').click();
    assert.strictEqual(song.toasts.length, 2);
    assert.strictEqual(pressed('Built-in Test Riff'), 'true');
    buttonNamed('Audition Tone').click();
    await flush();
    assert.deepStrictEqual([sentTo('/preview')[0].duration_sec, 'audio_path' in sentTo('/preview')[0]], [2.4, false]);

    // An audio clip is taken by itself, at most 15 seconds of it, from where the clip starts
    song.select('r7');
    assert.deepStrictEqual([pressed('Selected Clip'), off('Selected Clip'), off('Print to New Track')], ['true', 'false', 'false']);
    assert(shownText().includes('\u201cDI Take\u201d on Guitar'));
    buttonNamed('Audition Tone').click();
    await flush();
    const sent = sentTo('/preview')[1];
    assert.deepStrictEqual([sent.audio_path, sent.offset_sec, sent.length_sec, sent.gain_db, 'audio_paths' in sent, 'duration_sec' in sent],
      ['/songs/S/take.wav', 1.5, 15, -3, false, false]);
    assert(shownText().includes('DI Take \u00b7'));

    // The riff can be chosen instead, until another clip is selected
    buttonNamed('Built-in Test Riff').click();
    song.select('r7');
    assert.strictEqual(pressed('Built-in Test Riff'), 'true');
    song.select('r8');
    assert.strictEqual(pressed('Selected Clip'), 'true');
    // Both files of a stereo import are sent; a clip without a file is said plainly and nothing is rendered
    song.source = Object.assign({}, song.source, { paths: ['/songs/S/t%L.wav', '/songs/S/t%R.wav'] });
    buttonNamed('Audition Tone').click();
    await flush();
    assert.strictEqual(sentTo('/preview')[2].audio_paths.length, 2);
    song.source = { path: '', paths: [] };
    buttonNamed('Audition Tone').click();
    await flush();
    assert.strictEqual(sentTo('/preview').length, 3);
    assert(shownText().includes('could not be found'));
    window.HX.userMock = true;
    emit('mode');
    assert.deepStrictEqual([off('Selected Clip'), off('Print to New Track')], ['true', 'true']);
    assert(buttonNamed('Print to New Track').getAttribute('title').includes('demo song'));
    assert.strictEqual(dialOf('Gain'), dial, 'choosing a source must not rebuild the knobs');
  },
  async print() {
    replies['/apply'] = { ok: true, import_path: '/songs/S/amp-prints/Guitar - Edge Tweed.wav', filename: 'Guitar - Edge Tweed.wav',
      folder: 'amp-prints', level_db: -2.5 };
    const song = openSong();
    panel.open();
    await flush();
    song.select('r7');
    const rig = panel.getState().rigId;
    const print = buttonNamed('Print to New Track');
    print.focus();
    print.click();
    print.click(); // a second click while it is rendering does nothing
    assert.strictEqual(off('Print to New Track'), 'true');
    await flush();
    assert.strictEqual(document.activeElement, print);
    const [body, ...more] = sentTo('/apply');
    assert.strictEqual(more.length, 0);
    assert.deepStrictEqual([body.audio_path, body.offset_sec, body.length_sec, body.track_name, body.rig_id], ['/songs/S/take.wav', 1.5, 40, 'Guitar', rig]);
    const [[trackId, clipId, file, label]] = song.made;
    assert.deepStrictEqual([trackId, clipId, file.path], ['t1', 'r7', '/songs/S/amp-prints/Guitar - Edge Tweed.wav']);
    assert.strictEqual(file.name, 'Guitar \u00b7 ' + body.tone_name);
    assert(label.includes(file.name));
    assert.deepStrictEqual(song.picked, [['t1', 'r7']], 'the dry clip is selected again');
    assert(/as loud as the dry one.*clip is kept, muted.*Undo brings it back/.test(song.toasts.pop()));

    // Whatever goes wrong, no track is made and nobody is told it worked
    const fails = async (words, prepare, during) => {
      song.made.length = song.toasts.length = requests.length = 0;
      const undo = prepare();
      buttonNamed('Print to New Track').click();
      if (during) during();
      await flush();
      assert(!song.toasts.some((t) => t.startsWith('Printed')));
      assert(song.toasts.join('|').concat(shownText()).includes(words), words + ': ' + song.toasts.join('|'));
      const seen = [sentTo('/apply').length, song.made.length];
      if (undo) undo();
      return seen;
    };
    const source = song.source;
    const withSource = (more) => () => { song.source = Object.assign({}, source, more); return () => { song.source = source; }; };
    assert.deepStrictEqual(await fails('warped', withSource({ warped: true })), [0, 0]);
    assert.deepStrictEqual(await fails('longer than 10 minutes', withSource({ lengthS: 601 })), [0, 0]);
    assert.deepStrictEqual(await fails('did not say which part', withSource({ offsetS: null, lengthS: null })), [0, 0]);
    assert.deepStrictEqual(await fails('Bypass is on', () => { const b = buttonNamed('A/B Bypass'); b.click(); return () => b.click(); }), [0, 0]);
    assert.deepStrictEqual(await fails('did not add the track', () => { song.refuse = true; return () => { song.refuse = false; }; }), [1, 1]);
    const ok = replies['/apply'];
    assert.deepStrictEqual(await fails('disk is full', () => { replies['/apply'] = { ok: false, error: 'disk is full' }; return () => { replies['/apply'] = ok; }; }), [1, 0]);
    const session = window.HX.S.session;
    assert.deepStrictEqual(await fails('another song is open', () => () => { window.HX.S.session = session; },
      () => { window.HX.S.session = { name: 'T', path: '/songs/T' }; }), [1, 0]);
    assert.deepStrictEqual(await fails('no longer in the song', () => null, () => { song.track.clips.shift(); }), [1, 0]);
  },
  async mounting() {
    const box = document.createElement('div');
    document.body.append(box);
    panel.mount(box);
    const root = box.children[0];
    panel.mount(box);
    assert.strictEqual(box.children[0], root);
    document.body.fire('keydown', { key: 'Escape' });
    assert.strictEqual(root.hidden, false, 'Escape must not close a panel that is part of the page');
    panel.unmount();
    assert.strictEqual(box.children.length, 0);
    for (let i = 0; i < 3; i++) { panel.open(); panel.unmount(); }
    assert.strictEqual(document.listeners.keydown.length, 1, 'opening again and again must not pile up listeners');
    panel.open();
    const dial = dialOf('Gain');
    document.body.fire('keydown', { key: 'Escape' });
    assert.strictEqual(panel.getState().open, false);
    panel.toggle();
    assert.strictEqual(dialOf('Gain'), dial);
  },
};
TESTS[process.argv[3]]().then(() => console.log('ok'), (e) => { console.error(e); process.exit(1); });
"""

NODE = shutil.which("node")


class Panel(FixtureCase):
    def test_browser_upload_limit_fits_the_request_the_app_accepts(self):
        """A file the panel lets through must never come back as a 413, base64 and JSON included."""
        from hypnomix.app import server

        text = (DAW_DIR / "js" / "amp_modeler.js").read_text(encoding="utf-8")
        limits = {name: int(mb) * 1024 * 1024 for name, mb in re.findall(r"const (MAX_\w+_BYTES) = (\d+) \* 1024 \* 1024;", text)}
        assert limits == {"MAX_UPLOAD_BYTES": 18 * 1024 * 1024, "MAX_IR_BYTES": amp.MAX_IR_BYTES}
        base64_size = 4 * ((limits["MAX_UPLOAD_BYTES"] + 2) // 3)
        assert base64_size + 4096 < server.AMP_MAX_BODY
        assert limits["MAX_UPLOAD_BYTES"] <= min(amp.MAX_NAM_BYTES, amp.MAX_AUDIO_BYTES)

    @unittest.skipIf(NODE is None, "needs Node")
    def test_js_syntax(self):
        subprocess.run([NODE, "--check", str(DAW_DIR / "js" / "amp_modeler.js")], check=True, timeout=_timeouts.scaled(60))

    def test_knob_keydown_calls_stop_propagation(self):
        js_text = (DAW_DIR / "js" / "amp_modeler.js").read_text(encoding="utf-8")
        m = re.search(r"dial\.addEventListener\('keydown',\s*\(e\)\s*=>\s*\{(.*?)\}\);", js_text, flags=re.S)
        assert m is not None
        body = m.group(1)
        assert "e.preventDefault();" in body
        assert "e.stopPropagation();" in body
        assert body.index("e.preventDefault();") < body.index("e.stopPropagation();")

    @unittest.skipIf(NODE is None, "needs Node")
    @cases(
        "scenario",
        ["drag", "keyboard", "cab_mix", "wheel_and_reset", "refresh_mid_drag", "honest_badge_and_ids", "upload_limits",
         "source_choice", "print", "mounting"],
    )
    def test_panel_behaviour(self, scenario: str):
        tmp_path = self.tmp_path
        harness = tmp_path / "harness.js"
        harness.write_text(DOM_HARNESS, encoding="utf-8")
        script = os.environ.get("HYPNOMIX_AMP_PANEL_JS") or str(DAW_DIR / "js" / "amp_modeler.js")
        done = subprocess.run([NODE, str(harness), script, scenario], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60))
        assert done.returncode == 0, done.stderr
        assert done.stdout.strip() == "ok"

    def test_library_and_engine_follow_hypnomix_home(self) -> None:
        tmp_path, monkeypatch = self.tmp_path, self.monkeypatch
        from hypnomix.app import daw_amp_modeler as AM

        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
        monkeypatch.delenv("HYPNOMIX_AMPS_DIR", raising=False)
        monkeypatch.setenv("HYPNOMIX_HOME", str(tmp_path / "other"))
        assert AM.amps_root() == tmp_path / "other" / "amps"
        assert str(tmp_path / "other" / "lib") in {str(Path(p).parent) for p in AM._native_candidates()}
        assert not any(str(p).startswith(str(tmp_path / "home")) for p in AM._native_candidates())
        monkeypatch.setenv("HYPNOMIX_AMPS_DIR", str(tmp_path / "mine"))
        assert AM.amps_root() == tmp_path / "mine", "the library's own setting still wins"
        monkeypatch.delenv("HYPNOMIX_AMPS_DIR")
        monkeypatch.delenv("HYPNOMIX_HOME")
        assert AM.amps_root() == tmp_path / "home" / ".hypnomix" / "amps"
