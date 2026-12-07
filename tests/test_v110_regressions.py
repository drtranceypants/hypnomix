"""v1.1.0 regression tests for Owner issues #1, #2, and #4.

Covers:
  - Owner #4: Auto Scenes (`hypnomix.app.daw_scenes`) and session/snapshot helpers
    (`als2ardour`, `ardour_edit`, `hypnomix.app.daw` helpers) never write inside
    `<session>/interchange/`; Auto Scenes writes slices only under `<session>/auto_scenes/`.
  - Owner #1: Live Studio engine does not crash (SIGSEGV) when recording Session
    cues into the Arrangement while audio tracks have internal sends to a return bus.
  - Owner #2: A HypnoMix Studio session snapshot with filled cue slots still plays
    its Arrangement audio (track and master meters are not stuck at -inf), both on
    initial load and after `session_save` + engine restart.

Live engine tests opt in via `HYPNOMIX_TEST_ENGINE` or `HYPNOMIX_ENGINE` and skip
cleanly when neither points to an executable `hypnomix-engine` binary.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import math
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix import project
from hypnomix.app import daw as DW
from hypnomix.app import daw_scenes as DS
from hypnomix.project import als2ardour as A2A
from hypnomix.project import ardour_edit as AE

REPO_ROOT = Path(__file__).resolve().parent.parent
SCPS = 282240000


def _engine_binary() -> Path | None:
    raw = os.environ.get("HYPNOMIX_TEST_ENGINE") or os.environ.get("HYPNOMIX_ENGINE")
    if not raw:
        return None
    cand = Path(raw).expanduser()
    return cand if cand.is_file() and os.access(cand, os.X_OK) else None


ENGINE_BIN = _engine_binary()
NO_ENGINE_MSG = "needs HYPNOMIX_TEST_ENGINE or HYPNOMIX_ENGINE"


def _sc(sec: float) -> str:
    return f"a{int(round(sec * SCPS))}"


def _tree_fingerprint(root: Path) -> dict[str, tuple[str, int, str]]:
    """Snapshot every directory, symlink, and regular file (with SHA-256) under `root`."""
    snap: dict[str, tuple[str, int, str]] = {}
    root = Path(root)
    if not root.exists():
        return snap
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dp = Path(dirpath)
        for d in sorted(dirnames):
            p = dp / d
            rel = p.relative_to(root).as_posix()
            if p.is_symlink():
                snap[rel] = ("link", 0, os.readlink(p))
                dirnames.remove(d)
            else:
                snap[rel] = ("dir", 0, "")
        for fn in sorted(filenames):
            p = dp / fn
            rel = p.relative_to(root).as_posix()
            if p.is_symlink():
                snap[rel] = ("link", 0, os.readlink(p))
            else:
                st = p.lstat()
                digest = hashlib.sha256(p.read_bytes()).hexdigest()
                snap[rel] = ("file", int(st.st_size), digest)
    return snap


def _build_scene_session(sess_dir: Path, sr: int = 8000, tempo: float = 120.0) -> Path:
    """Create a real `.ardour` session with 2 audio tracks and an `interchange/` subtree."""
    sess_dir.mkdir(parents=True, exist_ok=True)
    name = sess_dir.name
    audio_dir = sess_dir / "interchange" / name / "audiofiles"
    midi_dir = sess_dir / "interchange" / name / "midifiles"
    peaks_dir = sess_dir / "interchange" / name / "peaks"
    audio_dir.mkdir(parents=True, exist_ok=True)
    midi_dir.mkdir(parents=True, exist_ok=True)
    peaks_dir.mkdir(parents=True, exist_ok=True)

    # 16 bars at 120 BPM (4/4): 1 bar = 2.0 s, total = 32.0 s
    bar_s = 4.0 * 60.0 / tempo
    n_bars = 16
    total_s = n_bars * bar_s
    n_samples = int(round(total_s * sr))
    t = np.arange(n_samples, dtype=np.float32) / sr

    drums = (0.35 * np.sin(2.0 * np.pi * 110.0 * t)).astype(np.float32)
    vox = np.zeros(n_samples, dtype=np.float32)
    # Lead vocal active only in bars 4..12 so Auto Scenes detects distinct Intro/Verse/Outro
    v0, v1 = int(round(4 * bar_s * sr)), int(round(12 * bar_s * sr))
    vox[v0:v1] = (0.35 * np.sin(2.0 * np.pi * 440.0 * t[v0:v1])).astype(np.float32)

    sf.write(str(audio_dir / "drums.wav"), drums, sr, subtype="FLOAT")
    sf.write(str(audio_dir / "vox.wav"), vox, sr, subtype="FLOAT")
    (midi_dir / "sentinel.mid").write_bytes(b"MThd\x00\x00\x00\x06\x00\x00\x00\x01\x01\xe0")
    (peaks_dir / "sentinel.peak").write_bytes(b"HYPNOMIX_SENTINEL_PEAK")

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Session version="7003" name="{name}" sample-rate="{sr}" id-counter="900">
  <Sources>
    <Source name="drums.wav" type="audio" flags="" id="10" captured-for="Drums" channel="0" origin=""/>
    <Source name="vox.wav" type="audio" flags="" id="11" captured-for="Lead Vocal" channel="0" origin=""/>
  </Sources>
  <VCAManager/>
  <Routes>
    <Route version="7003" id="100" name="Master" default-type="audio">
      <PresentationInfo order="0" flags="MasterOut,OrderSet"/>
      <Processor id="101" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
    <Route version="7003" id="200" name="Drums" default-type="audio" audio-playlist="500">
      <PresentationInfo order="1" flags="AudioTrack,OrderSet"/>
      <MuteMaster muted="0"/>
      <Controllable name="mute" value="0"/>
      <Pannable><Controllable name="pan-azimuth" value="0.5"/></Pannable>
      <Processor id="201" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
    <Route version="7003" id="300" name="Lead Vocal" default-type="audio" audio-playlist="501">
      <PresentationInfo order="2" flags="AudioTrack,OrderSet"/>
      <MuteMaster muted="0"/>
      <Controllable name="mute" value="0"/>
      <Pannable><Controllable name="pan-azimuth" value="0.5"/></Pannable>
      <Processor id="301" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
  </Routes>
  <Playlists>
    <Playlist id="500" name="Drums" type="audio" orig-track-id="200">
      <Region name="drums.1" muted="0" opaque="1" start="a0" length="{_sc(total_s)}@a0" layering-index="0"
              scale-amplitude="1" envelope-active="0" fade-in-active="0" fade-out-active="0" type="audio" source-0="10">
        <Envelope default="yes"/><FadeIn default="yes"/><FadeOut default="yes"/>
      </Region>
    </Playlist>
    <Playlist id="501" name="Lead Vocal" type="audio" orig-track-id="300">
      <Region name="vox.1" muted="0" opaque="1" start="a0" length="{_sc(total_s)}@a0" layering-index="0"
              scale-amplitude="1" envelope-active="0" fade-in-active="0" fade-out-active="0" type="audio" source-0="11">
        <Envelope default="yes"/><FadeIn default="yes"/><FadeOut default="yes"/>
      </Region>
    </Playlist>
  </Playlists>
  <TempoMap superclocks-per-second="{SCPS}">
    <Tempos><Tempo npm="{tempo:g}" enpm="{tempo:g}" note-type="4" type="Constant" sclock="0" quarters="0:0" bbt="1|1|0"/></Tempos>
    <Meters><Meter note-value="4" divisions-per-bar="4" sclock="0" quarters="0:0" bbt="1|1|0"/></Meters>
  </TempoMap>
</Session>
"""
    session_path = sess_dir / f"{name}.ardour"
    session_path.write_text(xml, encoding="utf-8")
    return session_path


def _make_minimal_als(root: Path, sr: int = 48000) -> Path:
    """Create a tiny valid Live `.als` set inside `root` for `als2ardour` testing."""
    root.mkdir(parents=True, exist_ok=True)
    t = np.arange(sr * 16, dtype=np.float32) / sr
    drum_wav = root / "kick.wav"
    vox_wav = root / "vox.wav"
    sf.write(str(drum_wav), (0.3 * np.sin(2.0 * np.pi * 100.0 * t)).astype(np.float32), sr, subtype="PCM_24")
    vox_sig = np.zeros_like(t)
    vox_sig[sr * 4:sr * 12] = 0.3 * np.sin(2.0 * np.pi * 440.0 * t[sr * 4:sr * 12])
    sf.write(str(vox_wav), vox_sig, sr, subtype="PCM_24")

    def clip_xml(cid: int, start_b: float, end_b: float, wav_path: Path) -> str:
        le = (end_b - start_b) * 0.5
        return (
            f'<AudioClip Id="{cid}" Time="{start_b}"><Name Value="c{cid}"/><CurrentStart Value="{start_b}"/>'
            f'<CurrentEnd Value="{end_b}"/><Loop><LoopStart Value="0"/><LoopEnd Value="{le}"/>'
            f'<StartRelative Value="0"/><LoopOn Value="false"/></Loop>'
            f'<Envelopes><Envelopes/></Envelopes><IsWarped Value="false"/><WarpMarkers/>'
            f'<SampleVolume Value="1"/><Disabled Value="false"/>'
            f'<Fades><FadeInLength Value="0"/><FadeOutLength Value="0"/>'
            f'<IsDefaultFadeIn Value="false"/><IsDefaultFadeOut Value="false"/></Fades>'
            f'<SampleRef><FileRef><Path Value="{wav_path}"/><RelativePath Value="{wav_path.name}"/></FileRef></SampleRef>'
            f'</AudioClip>'
        )

    def track_xml(tid: int, name: str, clips: str, base: int) -> str:
        return (
            f'<AudioTrack Id="{tid}"><Name><EffectiveName Value="{name}"/></Name><Color Value="14"/>'
            f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain>'
            f'<AudioOutputRouting><Target Value="AudioOut/Main"/></AudioOutputRouting>'
            f'<Mixer><Volume><Manual Value="1"/><AutomationTarget Id="{base}"/></Volume>'
            f'<Pan><Manual Value="0"/><AutomationTarget Id="{base + 1}"/></Pan>'
            f'<Speaker><Manual Value="true"/><AutomationTarget Id="{base + 2}"/></Speaker>'
            f'<SoloSink Value="false"/><Sends/></Mixer>'
            f'<MainSequencer><Sample><ArrangerAutomation><Events>{clips}</Events></ArrangerAutomation></Sample></MainSequencer>'
            f'<DeviceChain><Devices/></DeviceChain></DeviceChain></AudioTrack>'
        )

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?><Ableton MajorVersion="5" MinorVersion="12.0_12402" '
        'Creator="Ableton Live 12.4"><LiveSet><Tracks>'
        + track_xml(10, "Drums", clip_xml(1, 0, 32, drum_wav), 100)
        + track_xml(11, "Lead Vocal", clip_xml(2, 8, 24, vox_wav), 120)
        + '</Tracks><MainTrack><Name><EffectiveName Value="Main"/></Name>'
        '<AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain><Mixer>'
        '<Volume><Manual Value="1"/><AutomationTarget Id="200"/></Volume>'
        '<Pan><Manual Value="0"/><AutomationTarget Id="201"/></Pan>'
        '<Speaker><Manual Value="true"/><AutomationTarget Id="202"/></Speaker><Sends/>'
        '<Tempo><Manual Value="120"/><AutomationTarget Id="203"/></Tempo>'
        '<TimeSignature><Manual Value="201"/></TimeSignature></Mixer>'
        '<DeviceChain><Devices/></DeviceChain></DeviceChain></MainTrack>'
        '<SendsPre/></LiveSet></Ableton>'
    )
    proj_dir = root / "SourceLiveProject"
    proj_dir.mkdir(parents=True, exist_ok=True)
    als_path = proj_dir / "Song.als"
    als_path.write_bytes(gzip.compress(xml.encode("utf-8")))
    return als_path


class TestInterchangeCleanliness(unittest.TestCase):
    """Owner #4: nothing besides session audio/MIDI import writes into `<session>/interchange/`."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="hx-v110-interchange-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.sess_dir = self.root / "Song"
        self.session = _build_scene_session(self.sess_dir)
        self.interchange_dir = self.sess_dir / "interchange"
        self.initial_tree = _tree_fingerprint(self.interchange_dir)

    def _assert_interchange_untouched(self, context: str) -> None:
        self.assertFalse((self.interchange_dir / "auto_scenes").exists(), f"stray interchange/auto_scenes after {context}")
        self.assertEqual(
            _tree_fingerprint(self.interchange_dir),
            self.initial_tree,
            f"interchange/ was modified during {context}",
        )

    def test_auto_scenes_detect_slice_cache_and_routes_never_touch_interchange(self):
        out_dir = DS.auto_dir(self.session)
        self.assertEqual(out_dir, self.sess_dir / "auto_scenes")
        self.assertNotIn(self.interchange_dir.resolve(), out_dir.resolve().parents)

        det = DS.detect_unique_scenes(self.session, max_scenes=12, use_cache=False)
        self.assertTrue(det["ok"], det)
        self.assertTrue(det["scenes"], det)
        self._assert_interchange_untouched("detect_unique_scenes")

        res = DS.slice_session_scenes(self.session, max_scenes=12)
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["clips"], res)
        self.assertEqual(Path(res["out_dir"]).resolve(), out_dir.resolve())
        self.assertTrue((out_dir / "manifest.json").is_file())
        for clip in res["clips"]:
            cp = Path(clip["file"]).resolve()
            self.assertTrue(cp.is_file(), clip)
            self.assertIn(out_dir.resolve(), cp.parents)
            self.assertNotIn(self.interchange_dir.resolve(), cp.parents)
        self._assert_interchange_untouched("slice_session_scenes")

        cached_det = DS.detect_unique_scenes(self.session, max_scenes=12, use_cache=True)
        self.assertEqual(cached_det.get("source"), "cache")
        cached_slice = DS.slice_session_scenes(self.session, max_scenes=12, refresh=False)
        self.assertEqual(cached_slice.get("source"), "cache")
        refreshed = DS.slice_session_scenes(self.session, max_scenes=12, refresh=True)
        self.assertEqual(refreshed.get("source"), "slice")
        self._assert_interchange_untouched("cache read and refresh slice")

        # Exercise /api/daw/auto-scenes and /api/daw/auto-scenes-slice handlers too
        fake_home = self.root / "hm_home"
        fake_app = self.root / "hm_app"
        fake_home.mkdir()
        fake_app.mkdir()
        with mock.patch.dict(os.environ, {
            "HYPNOMIX_HOME": str(fake_home),
            "HYPNOMIX_APP_HOME": str(fake_app),
            "HYPNOMIX_DISKCARE": "off",
        }), mock.patch.object(DW.ENGINE, "session", str(self.session)), \
                mock.patch.object(DW.ENGINE, "unsaved", lambda: False):
            code_det, body_det = DW.handle_post("/api/daw/auto-scenes", {"session": str(self.session), "max_scenes": 12})
            self.assertEqual(code_det, 200, body_det)
            self.assertTrue(body_det.get("ok"), body_det)

            code_sl, body_sl = DW.handle_post("/api/daw/auto-scenes-slice", {
                "session": str(self.session), "max_scenes": 12, "refresh": True,
            })
            self.assertEqual(code_sl, 200, body_sl)
            self.assertTrue(body_sl.get("ok"), body_sl)
            for clip in body_sl.get("clips") or []:
                self.assertIn(out_dir.resolve(), Path(clip["file"]).resolve().parents)
        self._assert_interchange_untouched("daw handle_post auto-scenes(-slice)")

    def test_snapshot_autosave_ardour_edit_and_als2ardour_keep_interchange_untouched(self):
        # 1. daw.py snapshot + autosave/recovery sidecars sit beside .ardour, never in interchange/
        self.assertEqual(DW.snapshot(self.sess_dir).resolve(), self.session.resolve())
        self.assertEqual(DW.snapshot(self.session).resolve(), self.session.resolve())

        auto_p = DW.autosave_path_for(self.session)
        pend_p = DW.pending_path_for(self.session)
        self.assertEqual(auto_p.parent.resolve(), self.sess_dir.resolve())
        self.assertEqual(pend_p.parent.resolve(), self.sess_dir.resolve())
        self.assertNotIn(self.interchange_dir.resolve(), auto_p.resolve().parents)
        self.assertNotIn(self.interchange_dir.resolve(), pend_p.resolve().parents)

        auto_p.write_text(self.session.read_text(encoding="utf-8"), encoding="utf-8")
        pend_p.write_text(self.session.read_text(encoding="utf-8"), encoding="utf-8")
        stale_ts = self.session.stat().st_mtime - 10.0
        os.utime(pend_p, (stale_ts, stale_ts))
        self.assertTrue(DW.autosave_file_ok(auto_p))
        _ = DW.autosave_info(self.session)
        _ = DW.recovery_choice(self.session)
        DW.set_aside_stale_pending(self.session)
        DW.autosave_clear(self.session)
        self._assert_interchange_untouched("daw snapshot/autosave helpers")

        # 2. ardour_edit writes a new snapshot beside the original without touching interchange/
        proj = project.load(self.session)
        drums = proj.track("Drums")
        AE.fader(drums, -3.0)
        AE.fade(proj, drums.clips[0], "in", 0.02)
        AE.backup_track_playlist(proj, drums)
        edited = self.sess_dir / "Song (edited).ardour"
        AE.save(proj, edited)
        self.assertEqual(AE.check(self.session, edited, backups=True), [])
        self._assert_interchange_untouched("ardour_edit save/check")

        # 3. als2ardour builds a clean interchange/<name> tree, and Auto Scenes on it keeps interchange/ untouched
        als_path = _make_minimal_als(self.root / "als_src")
        imp_dir = self.root / "ImportedSession"
        imp_ardour, _, _ = A2A.convert(als_path, imp_dir, log=lambda *_: None)
        imp_inter = imp_dir / "interchange"
        self.assertEqual([p.name for p in imp_inter.iterdir()], ["ImportedSession"])
        self.assertEqual(sorted(p.name for p in (imp_inter / "ImportedSession").iterdir()), ["audiofiles", "midifiles"])
        self.assertFalse((imp_inter / "auto_scenes").exists())

        imp_snap = _tree_fingerprint(imp_inter)
        det = DS.detect_unique_scenes(imp_ardour, max_scenes=12, use_cache=False)
        self.assertTrue(det["ok"], det)
        sl = DS.slice_session_scenes(imp_ardour, max_scenes=12)
        self.assertTrue(sl["ok"], sl)
        self.assertEqual(Path(sl["out_dir"]).resolve(), (imp_dir / "auto_scenes").resolve())
        self.assertFalse((imp_inter / "auto_scenes").exists())
        self.assertEqual(_tree_fingerprint(imp_inter), imp_snap)
        self._assert_interchange_untouched("als2ardour + Auto Scenes on imported session")


class _IsolatedEngine:
    """Isolated headless `hypnomix-engine` subprocess on Dummy backend with MCP HTTP helper."""

    def __init__(self, binary: Path, home_dir: Path, work_dir: Path, log_path: Path):
        self.binary = binary
        self.home_dir = home_dir
        self.work_dir = work_dir
        self.log_path = log_path
        self.proc: subprocess.Popen | None = None
        self.log_fh = None
        self.port: int | None = None
        self.url: str | None = None
        self._rpc_id = 0

    @staticmethod
    def _free_port() -> int:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])

    def _isolated_env(self) -> dict[str, str]:
        self.home_dir.mkdir(parents=True, exist_ok=True)
        hm_home = self.home_dir / ".hypnomix"
        app_home = self.home_dir / "Documents" / "HypnoMix"
        hm_home.mkdir(parents=True, exist_ok=True)
        app_home.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ)
        for k in ("HYPNOMIX_ENGINE_URL", "HYPNOMIX_PORT", "HYPNOMIX_PROBE_PORT"):
            env.pop(k, None)
        env["HOME"] = str(self.home_dir)
        env["USERPROFILE"] = str(self.home_dir)
        env["HYPNOMIX_HOME"] = str(hm_home)
        env["HYPNOMIX_APP_HOME"] = str(app_home)
        env["HYPNOMIX_USER_HOME"] = str(self.home_dir)
        env["HYPNOMIX_DISKCARE"] = "off"
        return env

    def log_tail(self, lines: int = 40) -> str:
        try:
            text = self.log_path.read_text(encoding="utf-8", errors="replace")
            return "\n".join(text.splitlines()[-lines:])
        except OSError:
            return ""

    def start(self, session_args: list[str], ready_timeout: float = 120.0) -> None:
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.port = self._free_port()
        self.url = f"http://127.0.0.1:{self.port}/mcp"
        self.log_fh = open(self.log_path, "wb")
        argv = [
            str(self.binary),
            "-b", "None (Dummy)",
            "--no-websockets",
            "--port", str(self.port),
            *session_args,
        ]
        kw: dict[str, object] = {
            "stdout": self.log_fh,
            "stderr": subprocess.STDOUT,
            "stdin": subprocess.DEVNULL,
            "cwd": str(self.work_dir),
            "env": self._isolated_env(),
        }
        if sys.platform == "win32":
            kw["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            kw["start_new_session"] = True
        self.proc = subprocess.Popen(argv, **kw)

        deadline = time.time() + ready_timeout
        while time.time() < deadline:
            rc = self.proc.poll()
            if rc is not None:
                raise RuntimeError(f"engine exited during startup with code {rc}\n{self.log_tail()}")
            try:
                res = self._rpc("tools/list", {}, timeout=2.0)
                if res.get("tools"):
                    self._rpc("initialize", {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "test_v110_regressions", "version": "1"},
                    }, timeout=5.0)
                    return
            except (OSError, urllib.error.URLError, ValueError):
                time.sleep(0.3)
        raise RuntimeError(f"engine did not become ready within {ready_timeout:.0f}s\n{self.log_tail()}")

    def _rpc(self, method: str, params: dict | None = None, timeout: float = 30.0) -> dict:
        self._rpc_id += 1
        payload = json.dumps({
            "jsonrpc": "2.0",
            "id": self._rpc_id,
            "method": method,
            "params": params or {},
        }).encode("utf-8")
        req = urllib.request.Request(
            self.url,
            data=payload,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            msg = json.loads(resp.read().decode("utf-8"))
        if "error" in msg:
            raise RuntimeError(f"MCP error in {method}: {msg['error']}")
        return msg.get("result") or {}

    def call(self, tool: str, args: dict | None = None, timeout: float = 45.0) -> dict:
        if self.proc is not None and self.proc.poll() is not None:
            raise RuntimeError(f"engine already exited ({self.proc.returncode}) before {tool}\n{self.log_tail()}")
        try:
            res = self._rpc("tools/call", {"name": tool, "arguments": args or {}}, timeout=timeout)
        except (OSError, urllib.error.URLError) as exc:
            rc = self.proc.poll() if self.proc is not None else None
            raise RuntimeError(
                f"engine stopped answering during {tool} (poll={rc}): {exc}\n{self.log_tail()}"
            ) from exc
        if res.get("isError"):
            txt = ((res.get("content") or [{}])[0]).get("text", "tool error")
            raise RuntimeError(f"{tool} returned error: {txt}")
        if "structuredContent" in res and isinstance(res["structuredContent"], dict):
            return res["structuredContent"]
        txt = ((res.get("content") or [{}])[0]).get("text", "")
        return json.loads(txt) if txt else {}

    def stop(self, timeout: float = 15.0) -> int | None:
        rc = None
        if self.proc is not None:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=5)
            rc = self.proc.returncode
        if self.log_fh is not None:
            try:
                self.log_fh.close()
            except OSError:
                pass
            self.log_fh = None
        return rc


def _write_mono_sine(path: Path, freq_hz: float, duration_s: float, sr: int = 48000, amp: float = 0.45) -> None:
    n = int(round(duration_s * sr))
    t = np.arange(n, dtype=np.float32) / sr
    sig = (amp * np.sin(2.0 * np.pi * freq_hz * t)).astype(np.float32)
    sf.write(str(path), sig, sr, subtype="FLOAT")


def _write_stereo_sine(path: Path, freq_hz: float, duration_s: float, sr: int = 48000, amp: float = 0.45) -> None:
    n = int(round(duration_s * sr))
    t = np.arange(n, dtype=np.float32) / sr
    sig = (amp * np.sin(2.0 * np.pi * freq_hz * t)).astype(np.float32)
    sf.write(str(path), np.stack([sig, sig], axis=1), sr, subtype="FLOAT")


def _route_peak_db(route_obj: dict | None) -> float:
    if not isinstance(route_obj, dict):
        return -math.inf
    vals = []
    pk = route_obj.get("peakDb")
    if isinstance(pk, (int, float)) and math.isfinite(float(pk)):
        vals.append(float(pk))
    for ch in route_obj.get("channels") or []:
        if isinstance(ch, dict):
            cpk = ch.get("peakDb")
            if isinstance(cpk, (int, float)) and math.isfinite(float(cpk)):
                vals.append(float(cpk))
    return max(vals) if vals else -math.inf


def _assert_clean_exit(test_case: unittest.TestCase, rc: int | None, log_tail: str) -> None:
    test_case.assertIsNotNone(rc, f"engine process did not return exit status\n{log_tail}")
    if sys.platform != "win32" and rc is not None and rc < 0:
        sig = -rc
        # SIGTERM (-15) may surface if the binary does not catch SIGTERM cleanly; SIGSEGV/SIGABRT/SIGBUS must fail.
        fatal_sigs = {
            s for name in ("SIGSEGV", "SIGABRT", "SIGBUS", "SIGILL", "SIGFPE")
            if (s := getattr(signal, name, None)) is not None
        }
        test_case.assertNotIn(sig, fatal_sigs, f"engine died with fatal signal {sig}\n{log_tail}")


@unittest.skipUnless(ENGINE_BIN is not None, NO_ENGINE_MSG)
class TestCueRecordWithInternalSendNoCrash(unittest.TestCase):
    """Owner #1: cue-to-arrangement recording with InternalSend + panner must not SIGSEGV."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="hx-v110-owner1-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.home = self.root / "home"
        self.sess_dir = self.root / "CueRecSess"
        self.eng = _IsolatedEngine(ENGINE_BIN, self.home, self.root, self.root / "engine_owner1.log")
        self.addCleanup(self.eng.stop)

    def test_cue_record_with_internal_send_and_panner_stays_alive(self):
        self.eng.start(["--new", "--", str(self.sess_dir), "CueRecSess"])
        proc = self.eng.proc
        self.assertIsNotNone(proc)

        kick_wav = self.root / "kick_loop.wav"
        synth_wav = self.root / "synth_loop.wav"
        mono_wav = self.root / "mono_lead.wav"
        _write_stereo_sine(kick_wav, 110.0, 2.0, amp=0.45)
        _write_stereo_sine(synth_wav, 330.0, 2.0, amp=0.40)
        _write_mono_sine(mono_wav, 440.0, 2.0, amp=0.40)

        t1 = self.eng.call("tracks_add", {
            "type": "audio", "count": 1, "name": "Drums", "inputChannels": 2, "outputChannels": 2,
        })["created"]["routes"][0]["id"]
        t2 = self.eng.call("tracks_add", {
            "type": "audio", "count": 1, "name": "MonoLead", "inputChannels": 1, "outputChannels": 2,
        })["created"]["routes"][0]["id"]
        t3 = self.eng.call("tracks_add", {
            "type": "audio", "count": 1, "name": "Synth", "inputChannels": 2, "outputChannels": 2,
        })["created"]["routes"][0]["id"]
        reverb_id = self.eng.call("buses_add", {
            "type": "audio", "count": 1, "name": "Reverb", "inputChannels": 2, "outputChannels": 2,
        })["created"]["routes"][0]["id"]
        delay_id = self.eng.call("buses_add", {
            "type": "audio", "count": 1, "name": "Delay", "inputChannels": 2, "outputChannels": 2,
        })["created"]["routes"][0]["id"]

        # Add internal sends (pre + post) + non-centered track panners so InternalSend::run exercises PannerShell
        specs = (
            (t1, 0.20, kick_wav, synth_wav),
            (t2, 0.80, mono_wav, mono_wav),
            (t3, 0.35, synth_wav, kick_wav),
        )
        for tid, pan_pos, wav0, wav1 in specs:
            self.eng.call("track_set_pan", {"id": tid, "position": pan_pos})
            self.eng.call("track_add_send", {"id": tid, "targetId": reverb_id, "db": -4.0, "postFader": True})
            self.eng.call("track_add_send", {"id": tid, "targetId": delay_id, "db": -6.0, "postFader": False})
            for slot, wav in ((0, wav0), (1, wav1)):
                self.eng.call("cue_set_clip", {
                    "track_id": tid,
                    "slot": slot,
                    "file": str(wav),
                    "beats": 4.0,
                    "launch_style": "oneshot",
                    "follow_action": "again",
                    "quantize": "beat",
                })
            self.eng.call("track_set_rec_enable", {"id": tid, "value": True})

        # Enable Session -> Arrangement cue recording and transport record-enable
        self.eng.call("session_set_cue_record", {"enabled": True})
        self.eng.call("transport_set_record_enable", {"enabled": True})
        self.eng.call("transport_locate_sample", {"sample": 0})
        self.eng.call("transport_play", {})

        # Launch scenes & individual cues while rolling through the audio graph
        self.eng.call("scene_launch", {"scene": 0})
        time.sleep(0.70)
        self.assertIsNone(proc.poll(), f"engine crashed after scene_launch 0: rc={proc.poll()}\n{self.eng.log_tail()}")

        self.eng.call("cue_launch", {"track_id": t2, "slot": 1})
        time.sleep(0.70)
        self.assertIsNone(proc.poll(), f"engine crashed after cue_launch: rc={proc.poll()}\n{self.eng.log_tail()}")

        self.eng.call("scene_launch", {"scene": 1})
        time.sleep(0.70)
        self.assertIsNone(proc.poll(), f"engine crashed after scene_launch 1: rc={proc.poll()}\n{self.eng.log_tail()}")

        self.eng.call("cue_stop", {"now": True})
        self.eng.call("transport_stop", {})
        self.eng.call("session_set_cue_record", {"enabled": False})
        self.eng.call("transport_set_record_enable", {"enabled": False})

        self.assertIsNone(proc.poll(), f"engine crashed on transport_stop: rc={proc.poll()}\n{self.eng.log_tail()}")
        info = self.eng.call("session_get_info", {})
        self.assertEqual(info.get("sessionName"), "CueRecSess")

        rc = self.eng.stop()
        _assert_clean_exit(self, rc, self.eng.log_tail())


@unittest.skipUnless(ENGINE_BIN is not None, NO_ENGINE_MSG)
class TestFilledCuesArrangementPlayback(unittest.TestCase):
    """Owner #2: snapshots with filled cue slots still play their Arrangement audio."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="hx-v110-owner2-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.home = self.root / "home"
        self.sess_dir = self.root / "CuePlaySess"
        self.engines: list[_IsolatedEngine] = []
        self.addCleanup(self._stop_all)

    def _stop_all(self) -> None:
        for eng in self.engines:
            eng.stop()

    def _new_engine(self, tag: str) -> _IsolatedEngine:
        eng = _IsolatedEngine(ENGINE_BIN, self.home, self.root, self.root / f"engine_owner2_{tag}.log")
        self.engines.append(eng)
        return eng

    def _sample_arrangement_meters(self, eng: _IsolatedEngine, track_id: str) -> tuple[float, float]:
        eng.call("transport_locate_sample", {"sample": 0})
        eng.call("transport_play", {})
        max_track = -math.inf
        max_master = -math.inf
        rolled_sample = 0
        try:
            for _ in range(15):
                time.sleep(0.1)
                m = eng.call("meters_get", {})
                rolled_sample = max(rolled_sample, int(m.get("sample") or 0))
                for rt in m.get("routes") or []:
                    if rt.get("id") == track_id:
                        max_track = max(max_track, _route_peak_db(rt))
                max_master = max(max_master, _route_peak_db(m.get("master")))
        finally:
            eng.call("transport_stop", {})
        self.assertGreater(rolled_sample, 0, "transport never rolled past sample 0")
        return max_track, max_master

    def test_filled_cue_snapshot_plays_arrangement_before_and_after_restart(self):
        arr_wav = self.root / "arr_tone.wav"
        cue_wav = self.root / "cue_tone.wav"
        _write_stereo_sine(arr_wav, 440.0, 8.0, amp=0.50)
        _write_stereo_sine(cue_wav, 330.0, 2.0, amp=0.40)

        # 1. Create session with Arrangement tone at bar 1 and save sibling snapshot without cue clips
        e1 = self._new_engine("build")
        e1.start(["--new", "--", str(self.sess_dir), "CuePlaySess"])
        tid = e1.call("tracks_add", {
            "type": "audio", "count": 1, "name": "Lead", "inputChannels": 2, "outputChannels": 2,
        })["created"]["routes"][0]["id"]
        e1.call("session_import_audio", {
            "paths": [str(arr_wav)],
            "mode": "to_track",
            "track_id": tid,
            "position_samples": 0,
        })
        e1.call("session_save", {"snapshotName": "NoCues", "switchToSnapshot": False})
        self.assertTrue((self.sess_dir / "NoCues.ardour").is_file())

        # Sibling without cue clips plays audibly
        base_trk, base_mst = self._sample_arrangement_meters(e1, tid)
        self.assertGreater(base_trk, -60.0, f"NoCues baseline track peak too low: {base_trk}")
        self.assertGreater(base_mst, -60.0, f"NoCues baseline master peak too low: {base_mst}")

        # Populate cue slot 0 (stopped, never launched) and save filled-cue snapshot
        e1.call("cue_set_clip", {
            "track_id": tid,
            "slot": 0,
            "file": str(cue_wav),
            "beats": 4.0,
        })
        e1.call("session_save", {"snapshotName": "WithCues", "switchToSnapshot": True})
        self.assertTrue((self.sess_dir / "WithCues.ardour").is_file())
        _assert_clean_exit(self, e1.stop(), e1.log_tail())

        # 2. Start fresh engine on the filled-cue snapshot and roll Arrangement from bar 1
        e2 = self._new_engine("with_cues")
        e2.start(["--", str(self.sess_dir), "WithCues"])
        cues = e2.call("cue_list", {"track_id": tid})
        slot0 = next(s for s in cues["tracks"][0]["slots"] if s["slot"] == 0)
        self.assertFalse(slot0.get("empty", True))
        self.assertEqual(slot0.get("state"), "stopped")

        trk_db, mst_db = self._sample_arrangement_meters(e2, tid)
        self.assertGreater(
            trk_db, -60.0,
            f"Arrangement silent on WithCues track (peak={trk_db} dB; baseline NoCues={base_trk} dB)",
        )
        self.assertGreater(
            mst_db, -60.0,
            f"Arrangement silent on WithCues master (peak={mst_db} dB; baseline NoCues={base_mst} dB)",
        )

        # 3. Save snapshot, stop, restart engine on that saved snapshot, and confirm Arrangement still plays
        self.assertTrue(e2.call("session_save", {}).get("saved"))
        _assert_clean_exit(self, e2.stop(), e2.log_tail())

        e3 = self._new_engine("after_save_restart")
        e3.start(["--", str(self.sess_dir), "WithCues"])
        trk_db2, mst_db2 = self._sample_arrangement_meters(e3, tid)
        self.assertGreater(trk_db2, -60.0, f"Arrangement silent after save+restart on track (peak={trk_db2} dB)")
        self.assertGreater(mst_db2, -60.0, f"Arrangement silent after save+restart on master (peak={mst_db2} dB)")
        _assert_clean_exit(self, e3.stop(), e3.log_tail())


if __name__ == "__main__":
    unittest.main()
