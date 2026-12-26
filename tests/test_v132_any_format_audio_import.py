"""Multi-format audio (M4A / AAC / MP3 / FLAC / OGG / OPUS / WMA / CAF / WAV / AIFF / MP4) support
for HypnoMix v1.3.2: shared transcode helper, single-file & folder First Pass scans, First Pass UI drop card,
and DAW Arrangement empty-project drag-and-drop.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

import tests._isolate  # noqa: F401
from hypnomix.core import audio_convert as AC
from hypnomix.workflow import scan as SC
from tests import _jscheck
from tests.test_daw_click_everything import HARNESS
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
ARRANGE_JS = ROOT / "hypnomix" / "app" / "daw" / "js" / "arrange.js"
JS_DIR = ROOT / "hypnomix" / "app" / "daw" / "js"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_m4a(dest: Path, *, sr: int = 48000, dur_s: float = 2.0, freq: float = 440.0, channels: int = 2) -> Path:
    """Create a real AAC-encoded .m4a file using ffmpeg."""
    ff = AC.find_ffmpeg()
    if not ff:
        raise unittest.SkipTest("ffmpeg is not installed")
    t = np.linspace(0.0, dur_s, int(sr * dur_s), endpoint=False, dtype=np.float32)
    env = np.minimum(1.0, np.minimum(t * 20.0, (dur_s - t) * 20.0))
    sig = (0.25 * env * np.sin(2.0 * np.pi * freq * t)).astype(np.float32)
    data = np.column_stack([sig, sig * 0.9]) if channels == 2 else sig[:, None]
    with tempfile.TemporaryDirectory(prefix="hx-m4a-src-") as td:
        wav = Path(td) / "src.wav"
        sf.write(str(wav), data, sr, subtype="PCM_24")
        proc = subprocess.run(
            [ff, "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
             "-i", str(wav), "-c:a", "aac", "-b:a", "192k", str(dest)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        )
        if proc.returncode != 0 or not dest.is_file():
            raise RuntimeError(f"failed to synthesize test m4a: {proc.stderr}")
    return dest


def _isolated_env(base: Path) -> dict:
    env = dict(os.environ)
    for key, sub in (
        ("HOME", "fakehome"),
        ("USERPROFILE", "fakehome"),
        ("HYPNOMIX_HOME", "home"),
        ("HYPNOMIX_APP_HOME", "work"),
        ("HYPNOMIX_USER_HOME", "fakehome"),
    ):
        (base / sub).mkdir(parents=True, exist_ok=True)
        env[key] = str(base / sub)
    env["HYPNOMIX_DISKCARE"] = "off"
    env["OPENBLAS_NUM_THREADS"] = "1"
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env.pop("HYPNOMIX_OUT", None)
    return env


class TestAudioConvert(unittest.TestCase):
    def test_extension_constants_are_canonical_and_disjoint(self):
        self.assertEqual(AC.NATIVE_ENGINE_AUDIO_EXT & AC.TRANSCODE_AUDIO_EXT, frozenset())
        self.assertEqual(AC.ALL_AUDIO_EXT, AC.NATIVE_ENGINE_AUDIO_EXT | AC.TRANSCODE_AUDIO_EXT)
        self.assertEqual(AC.PICKER_AUDIO_EXTS, tuple(sorted(e.lstrip(".") for e in AC.ALL_AUDIO_EXT)))
        for ext in (".wav", ".aiff", ".flac", ".mp3", ".ogg", ".caf"):
            self.assertIn(ext, AC.NATIVE_ENGINE_AUDIO_EXT)
        for ext in (".m4a", ".aac", ".opus", ".wma", ".mp4", ".mov", ".webm"):
            self.assertIn(ext, AC.TRANSCODE_AUDIO_EXT)
        for p in ("Song.m4a", "TAKE.M4A", Path("/tmp/Demo.Opus"), "mix.WAV", "track.FLAC"):
            self.assertTrue(AC.is_audio_file(p), p)
        for p in ("Song.als", "Song.rpp", "Song.ardour", "notes.txt", "", None):
            self.assertFalse(AC.is_audio_file(p), repr(p))

    def test_transcode_real_m4a_preserves_stem_sr_channels_and_original(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            m4a = _make_m4a(root / "My Song.m4a", sr=48000, dur_s=2.0, channels=2)
            orig_hash = _sha256(m4a)
            orig_mtime = m4a.stat().st_mtime_ns
            out_dir = root / "out"

            wav = AC.transcode_to_wav(m4a, out_dir)
            self.assertEqual(wav.parent, out_dir.resolve())
            self.assertEqual(wav.name, "My Song.wav")
            self.assertTrue(wav.is_file())

            info = sf.info(str(wav))
            self.assertEqual(info.samplerate, 48000)
            self.assertEqual(info.channels, 2)
            self.assertEqual(info.subtype, "PCM_24")
            self.assertAlmostEqual(info.duration, 2.0, delta=0.15)

            # Original file is completely untouched
            self.assertEqual(_sha256(m4a), orig_hash)
            self.assertEqual(m4a.stat().st_mtime_ns, orig_mtime)

            # 16-bit and 32-bit float options work cleanly
            wav16 = AC.transcode_to_wav(m4a, root / "out16", bit_depth=16)
            self.assertEqual(sf.info(str(wav16)).subtype, "PCM_16")
            wav32 = AC.transcode_to_wav(m4a, root / "out32", bit_depth=32)
            self.assertEqual(sf.info(str(wav32)).subtype, "FLOAT")
            with self.assertRaises(ValueError):
                AC.transcode_to_wav(m4a, root / "baddepth", bit_depth=8)

    def test_ensure_engine_readable_zero_overhead_on_native_and_transcodes_m4a(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            wav = root / "Native.wav"
            sf.write(str(wav), np.zeros((4410, 2), dtype=np.float32), 44100, subtype="PCM_24")
            scratch = root / "scratch"

            with mock.patch.object(AC, "transcode_to_wav", side_effect=AssertionError("must not transcode native wav")):
                got = AC.ensure_engine_readable(wav, scratch)
            self.assertEqual(got, wav)
            self.assertFalse(scratch.exists())

            m4a = _make_m4a(root / "Voice Memo.m4a", sr=44100, dur_s=1.0, channels=1)
            converted = AC.ensure_engine_readable(m4a, scratch)
            self.assertEqual(converted.name, "Voice Memo.wav")
            self.assertEqual(converted.parent, scratch.resolve())
            info = sf.info(str(converted))
            self.assertEqual((info.samplerate, info.channels, info.subtype), (44100, 1, "PCM_24"))

            with self.assertRaises(ValueError):
                AC.ensure_engine_readable(root / "notes.txt", scratch)

    def test_transcode_errors_clean_up_partial_files_and_explain_plainly(self):
        ff = AC.find_ffmpeg()
        if not ff:
            self.skipTest("ffmpeg is not installed")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out_dir = root / "out"

            # Corrupt file
            bad = root / "Broken.m4a"
            bad.write_bytes(b"not valid audio bytes at all")
            with self.assertRaises(RuntimeError) as cm:
                AC.transcode_to_wav(bad, out_dir)
            self.assertIn("Broken.m4a", str(cm.exception))
            self.assertEqual(list(out_dir.iterdir()), [], "no partial files left after failed transcode")

            # Video-only mp4 with no audio stream
            vid = root / "SilentVideo.mp4"
            subprocess.run(
                [ff, "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
                 "-f", "lavfi", "-i", "color=c=black:s=64x64:d=0.2",
                 "-c:v", "mpeg4", "-an", str(vid)],
                check=True, capture_output=True, timeout=30,
            )
            with self.assertRaises(RuntimeError) as cm2:
                AC.transcode_to_wav(vid, out_dir)
            self.assertIn("no audio stream", str(cm2.exception).lower())
            self.assertEqual(list(out_dir.iterdir()), [])

            # Missing ffmpeg gives clear plain-English error
            with mock.patch.object(AC, "find_ffmpeg", return_value=None):
                with self.assertRaises(RuntimeError) as cm3:
                    AC.transcode_to_wav(bad, out_dir)
                self.assertIn("ffmpeg", str(cm3.exception).lower())

    def test_transcode_never_overwrites_source_wav_even_in_same_folder(self):
        if not AC.find_ffmpeg():
            self.skipTest("ffmpeg is not installed")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "Keep.wav"
            sf.write(str(src), np.full((4410, 2), 0.1, dtype=np.float32), 44100, subtype="PCM_24")
            orig_hash = _sha256(src)
            out = AC.transcode_to_wav(src, root)
            self.assertNotEqual(out.resolve(), src.resolve())
            self.assertEqual(_sha256(src), orig_hash)


class TestSingleAudioFileScan(unittest.TestCase):
    def _run_scan(self, base: Path, *args):
        return subprocess.run(
            [sys.executable, "-m", "hypnomix.cli", "scan", *[str(a) for a in args]],
            cwd=str(base),
            env=_isolated_env(base),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )

    def test_scan_single_m4a_end_to_end_produces_review_and_findings(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            m4a = _make_m4a(base / "Midnight Demo.m4a", sr=48000, dur_s=3.5, freq=220.0, channels=2)
            orig_hash = _sha256(m4a)
            od = base / "scan-out"

            r = self._run_scan(base, m4a, "--out", od)
            self.assertEqual(r.returncode, 0, r.stdout + "\n" + r.stderr)

            # Original .m4a untouched; decoded copy lives inside scan folder
            self.assertEqual(_sha256(m4a), orig_hash)
            decoded = od / "raw" / "source" / "Midnight Demo.wav"
            self.assertTrue(decoded.is_file(), "decoded WAV copy must live in raw/source/")

            review = (od / "REVIEW.md").read_text(encoding="utf-8")
            self.assertIn("# First-pass review: Midnight Demo", review)
            self.assertIn("Audio file:", review)
            self.assertNotIn("## Checks that did NOT run", review)

            findings_doc = json.loads((od / "findings.json").read_text(encoding="utf-8"))
            self.assertEqual(findings_doc["set"], str(m4a.resolve()))
            tools_seen = {f["tool"] for f in findings_doc["findings"]}
            self.assertTrue({"measure", "qc", "translate"}.issubset(tools_seen), tools_seen)

            scan_meta = json.loads((od / "scan.json").read_text(encoding="utf-8"))
            self.assertEqual(scan_meta["mode"], "file")
            self.assertIsNone(scan_meta["mix"])
            self.assertTrue((od / "mix.json").is_file())
            self.assertTrue((od / "recordings.json").is_file())
            self.assertTrue((od / "raw" / "clicks.txt").is_file())

    def test_scan_single_wav_and_folder_of_m4a_files(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            # Single native .wav should not create raw/source/
            wav = base / "Acoustic.wav"
            t = np.linspace(0.0, 2.0, 44100 * 2, endpoint=False, dtype=np.float32)
            y = np.column_stack([0.2 * np.sin(2 * np.pi * 330 * t), 0.2 * np.sin(2 * np.pi * 330 * t)])
            sf.write(str(wav), y, 44100, subtype="PCM_24")
            od_wav = base / "scan-wav"
            r1 = self._run_scan(base, wav, "--out", od_wav)
            self.assertEqual(r1.returncode, 0, r1.stdout + "\n" + r1.stderr)
            self.assertFalse((od_wav / "raw" / "source").exists())
            self.assertTrue((od_wav / "REVIEW.md").is_file())

            # Folder containing .m4a stems is discovered and scanned cleanly
            stems = base / "stems"
            stems.mkdir()
            _make_m4a(stems / "Bass.m4a", sr=44100, dur_s=2.0, freq=110.0, channels=2)
            _make_m4a(stems / "Keys.m4a", sr=44100, dur_s=2.0, freq=440.0, channels=2)
            self.assertEqual([p.name for p in SC.audio_files(stems)], ["Bass.m4a", "Keys.m4a"])
            od_dir = base / "scan-folder"
            r2 = self._run_scan(base, stems, "--out", od_dir)
            self.assertEqual(r2.returncode, 0, r2.stdout + "\n" + r2.stderr)
            self.assertTrue((od_dir / "REVIEW.md").is_file())
            self.assertTrue((od_dir / "recordings.json").is_file())
            self.assertTrue((od_dir / "stems.json").is_file())

    def test_scan_still_refuses_non_audio_files_and_since_on_single_file(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            txt = base / "notes.txt"
            txt.write_text("hello\n", encoding="utf-8")
            r = self._run_scan(base, txt)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("not something scan can read", r.stdout + r.stderr)
            self.assertFalse((base / "hypnomix-out").exists())

            wav = base / "One.wav"
            sf.write(str(wav), np.zeros((4410, 2), dtype=np.float32), 44100, subtype="PCM_24")
            r2 = self._run_scan(base, wav, "--since", base / "prev", "--out", base / "out2")
            self.assertNotEqual(r2.returncode, 0)
            self.assertIn("--since is for a Live set", r2.stdout + r2.stderr)
            self.assertFalse((base / "out2").exists())


class TestFirstPassUI(unittest.TestCase):
    def test_first_pass_ui_offers_audio_picker_universal_copy_and_drop_support(self):
        from hypnomix.app import ui
        page = ui.PAGE
        self.assertIn('data-pick="source:audio"', page)
        self.assertIn("Choose audio file…", page)
        self.assertIn('data-pick="source:song"', page)
        self.assertIn('data-pick="source:folder"', page)
        self.assertIn('id="firstpass"', page)
        for ext in (".wav", ".m4a", ".mp3", ".flac", ".aiff", ".aac", ".ogg", ".opus"):
            self.assertIn(ext, page)
        self.assertIn("AUDIO_FILE_RE", page)
        self.assertIn("drop-over", page)
        self.assertIn("window.HX.onNativeFileDrop", page)
        # No inline event handlers allowed (CSP policy)
        self.assertEqual(re.findall(r"""<[a-z][^>]*\son[a-z]+\s*=\s*["'{\\]""", page), [])
        # Inline script parses cleanly with node
        cmd = _jscheck.need_runner(self)
        m = re.search(r"<script>([\s\S]*?)</script>", page)
        self.assertIsNotNone(m)
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "ui_inline.js"
            f.write_text(m.group(1), encoding="utf-8")
            chk = subprocess.run([cmd[0], "--check", str(f)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
            self.assertEqual(chk.returncode, 0, chk.stderr)


class TestArrangeDropAndImport(unittest.TestCase):
    def test_arrange_js_parses_with_node(self):
        cmd = _jscheck.need_runner(self)
        r = subprocess.run([cmd[0], "--check", str(ARRANGE_JS)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_empty_project_drag_and_drop_m4a_and_import_dialog_accept(self):
        cmd = _jscheck.need_runner(self)
        scripts = ("timemap.js", "store.js", "tempogrid.js", "trackview.js", "arrange.js")
        src = HARNESS + "\n" + "".join((JS_DIR / s).read_text(encoding="utf-8") + "\n" for s in scripts) + r"""
var viewArrange = new El('div'); viewArrange.id = 'viewArrange'; document.body.append(viewArrange);
var els = { '#viewArrange': viewArrange };
var orig$ = HX.$;
HX.$ = function (s) {
  if (els[s]) return els[s];
  if (s && s[0] === '#') {
    var id = s.slice(1);
    return document.body.all(function (k) { return k.id === id; })[0] || null;
  }
  return orig$ ? orig$(s) : null;
};
HX.S.session = {
  name: 'Brand New', tempo: 120, sampleRate: 48000, lengthBeats: 64,
  loop: { on: false, start: 0, end: 16 }, tracks: [], returns: [],
  master: { id: 'm', name: 'Master', isMaster: true, height: 64, color: '#888', clips: [], devices: [], sends: [], faderDb: 0, pan: 0 }
};
HX.S.ui.view = 'arrange';
HX.S.ui.zoom = 24;
HX.S.ui.scrollX = 0;
var uploaded = [], imported = [], infoMsgs = [], toasts = [];
HX.mcp = { connected: true, has: function () { return true; } };
HX.isMidiFile = function (n) { return /\.(mid|midi|smf)$/i.test(String(n || '')); };
HX.midiRefusal = function (n) { return 'MIDI not supported: ' + n; };
HX.cleanEngineError = function (m) { return String(m || ''); };
HX.info = function (m) { infoMsgs.push(m); };
HX.toast = function (m) { toasts.push(m); };
HX.uploadForImport = function (f) {
  uploaded.push(f.name);
  return Promise.resolve({ path: '/tmp/uploads/' + f.name.replace(/\.m4a$/i, '.wav'), name: f.name });
};
HX.importAudio = function (paths, opts) {
  imported.push({ paths: paths, opts: opts });
  return Promise.resolve({ imported: paths, failed: [] });
};
HX.mountArrange();

var arrBody = viewArrange.querySelector('.arr-body');
var arrLanes = viewArrange.querySelector('.arr-lanes');
var hint = viewArrange.querySelector('.arr-empty');
var overEv = arrBody.fire('dragover', {
  clientX: 240, clientY: 120,
  dataTransfer: { types: ['Files'], files: [], dropEffect: '' }
});
var duringOver = {
  prevented: !!overEv.defaultPrevented,
  dropEffect: overEv.dataTransfer.dropEffect,
  bodyActive: arrBody.classList.contains('hx-drop-active'),
  lanesActive: arrLanes.classList.contains('hx-drop-active'),
  hintText: hint ? hint.textContent : '',
  lastInfo: infoMsgs[infoMsgs.length - 1] || ''
};

var dropEv = arrBody.fire('drop', {
  clientX: 240, clientY: 120,
  dataTransfer: { types: ['Files'], files: [{ name: 'Voice Memo.m4a', size: 12345 }] }
});

// Also check Import Audio dialog file picker accept attribute
var impBtn = HX.$('#importBtn');
impBtn.click();
var fileInputs = document.body.all(function (k) { return k.tag === 'input' && k.attrs.type === 'file'; });
var acceptAttr = fileInputs.length ? (fileInputs[0].attrs.accept || '') : '';

Promise.resolve().then(function () { return Promise.resolve(); }).then(function () {
  print(JSON.stringify({
    hintPointerEvents: hint && hint.style ? hint.style.pointerEvents : '',
    duringOver: duringOver,
    dropPrevented: !!dropEv.defaultPrevented,
    bodyActiveAfter: arrBody.classList.contains('hx-drop-active'),
    hintRestored: hint ? hint.textContent : '',
    uploaded: uploaded,
    imported: imported,
    acceptAttr: acceptAttr
  }));
});
"""
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "arrange_drop.js"
            f.write_text(src, encoding="utf-8")
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + "\n" + r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])

        self.assertTrue(out["duringOver"]["prevented"])
        self.assertEqual(out["duringOver"]["dropEffect"], "copy")
        self.assertTrue(out["duringOver"]["bodyActive"])
        self.assertTrue(out["duringOver"]["lanesActive"])
        self.assertIn("create tracks at bar 1", out["duringOver"]["hintText"])
        self.assertIn("create tracks at bar 1", out["duringOver"]["lastInfo"])
        self.assertTrue(out["dropPrevented"])
        self.assertFalse(out["bodyActiveAfter"])
        self.assertEqual(out["hintRestored"], "No tracks yet: Add track, or drop audio files here")
        self.assertEqual(out["uploaded"], ["Voice Memo.m4a"])
        self.assertEqual(len(out["imported"]), 1)
        self.assertEqual(out["imported"][0]["paths"], ["/tmp/uploads/Voice Memo.wav"])
        self.assertIsNone(out["imported"][0]["opts"]["trackId"])
        self.assertEqual(out["imported"][0]["opts"]["beat"], 0)
        for ext in ("audio/*", ".wav", ".wave", ".aif", ".aiff", ".flac", ".mp3", ".m4a", ".m4b", ".aac", ".ogg", ".opus", ".wma", ".caf", ".mp4", ".webm"):
            self.assertIn(ext, out["acceptAttr"])


class TestServerAndDawMultiFormatAudioWiring(unittest.TestCase):
    def test_server_pick_specs_include_m4a_and_multi_format_audio_extensions(self):
        from hypnomix.app import server as S
        song_exts = set()
        for _label, exts in S._PICK_SPECS["song"][1]:
            song_exts.update(exts)
        audio_exts = set()
        for _label, exts in S._PICK_SPECS["audio"][1]:
            audio_exts.update(exts)
        for ext in ("wav", "mp3", "flac", "aiff", "m4a", "aac", "ogg", "opus", "wma", "caf", "mp4", "webm"):
            self.assertIn(ext, song_exts)
            self.assertIn(ext, audio_exts)
        for proj in ("als", "rpp", "ardour"):
            self.assertIn(proj, song_exts)

    def test_server_start_scan_accepts_single_m4a_file(self):
        from unittest import mock
        from hypnomix.app import server as S
        with tempfile.TemporaryDirectory() as td:
            m4a = Path(td) / "Friend Song.m4a"
            m4a.write_bytes(b"fake-m4a")
            called = {}
            def fake_run_job(kind, title, steps, d):
                called["kind"] = kind
                called["title"] = title
                called["steps"] = steps
                return "job-test-1"
            with mock.patch.dict(S.JOB, {"status": "idle"}, clear=False), \
                 mock.patch.object(S, "scan_slot", return_value=(Path(td) / "scan_out", False)), \
                 mock.patch.object(S, "run_job", side_effect=fake_run_job):
                res = S.start_scan({"source": str(m4a)})
            self.assertEqual(res["job"], "job-test-1")
            self.assertEqual(called["kind"], "scan")
            self.assertIn("Friend Song.m4a", called["title"])

    def test_daw_upload_types_and_save_upload_transcode_m4a_to_wav(self):
        import io
        from unittest import mock
        from hypnomix.app import daw as DW
        for ext in (".m4a", ".aac", ".opus", ".wma", ".mp4", ".webm", ".wav", ".mp3", ".flac"):
            self.assertIn(ext, DW.UPLOAD_TYPES)
        self.assertEqual(DW.check_upload("Voice Memo.m4a", 1024), "Voice Memo.m4a")
        if not AC.find_ffmpeg():
            self.skipTest("ffmpeg not available")
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            src_m4a = _make_m4a(td_p / "Guitar Idea.m4a", sr=44100, dur_s=0.35, channels=2)
            raw_m4a = src_m4a.read_bytes()
            up_root = td_p / "uploads"
            with mock.patch.dict(os.environ, {"HYPNOMIX_DAW_UPLOADS": str(up_root)}):
                res = DW.save_upload(io.BytesIO(raw_m4a), len(raw_m4a), "Guitar Idea.m4a")
            out_p = Path(res["path"])
            self.assertEqual(out_p.name, "Guitar Idea.wav")
            self.assertEqual(res["name"], "Guitar Idea.wav")
            self.assertTrue(out_p.is_file())
            self.assertFalse((out_p.parent / "Guitar Idea.m4a").exists())
            info = sf.info(str(out_p))
            self.assertEqual(info.subtype, "PCM_24")
            self.assertGreater(info.frames, 10000)

    def test_expand_import_paths_transcodes_m4a_without_touching_original(self):
        from unittest import mock
        from hypnomix.app import daw as DW
        if not AC.find_ffmpeg():
            self.skipTest("ffmpeg not available")
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            src_m4a = _make_m4a(td_p / "Demo Take.m4a", sr=44100, dur_s=0.35, channels=1)
            orig_bytes = src_m4a.read_bytes()
            up_root = td_p / "uploads"
            payload = json.dumps({
                "jsonrpc": "2.0", "id": 7, "method": "tools/call",
                "params": {"name": "session_import_audio", "arguments": {"paths": [str(src_m4a)]}},
            }).encode("utf-8")
            with mock.patch.dict(os.environ, {"HYPNOMIX_DAW_UPLOADS": str(up_root)}):
                out_raw = DW._expand_import_paths(payload)
            out_msg = json.loads(out_raw.decode("utf-8"))
            out_path = Path(out_msg["params"]["arguments"]["paths"][0])
            self.assertEqual(out_path.name, "Demo Take.wav")
            self.assertTrue(out_path.is_file())
            self.assertEqual(out_path.parent.parent, up_root)
            self.assertEqual(src_m4a.read_bytes(), orig_bytes)
            DW.tidy_uploads(up_root)                                  # still needed: the engine is copying it
            self.assertTrue(out_path.is_file())
            os.utime(out_path.parent, (0, 0))
            DW.tidy_uploads(up_root)                                  # a day later: 24-bit WAVs must not pile up unseen
            self.assertFalse(out_path.parent.exists())

    def test_app_js_parses_and_handles_document_audio_drop(self):
        cmd = _jscheck.need_runner(self)
        app_js = ROOT / "hypnomix" / "app" / "daw" / "js" / "app.js"
        r = subprocess.run([cmd[0], "--check", str(app_js)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
        self.assertEqual(r.returncode, 0, r.stderr)
        txt = app_js.read_text(encoding="utf-8")
        self.assertIn("AUDIO_DROP_RE", txt)
        self.assertIn("view === 'arrange' || view === 'session' || view === 'dj'", txt)
        self.assertIn("HX.importAudioFiles", txt)


if __name__ == "__main__":
    unittest.main()
