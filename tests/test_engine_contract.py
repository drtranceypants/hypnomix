"""Contract tests: the app's own engine-calling code against a REAL headless HypnoDAW engine.

Why: on 2026-12-20 the render stub check passed every test against a FAKE engine and missed every real stub. A real
engine leaves a blocklisted plug-in out of a reopened session's "plugins" altogether (only engines after 0.6.1 list it
under "missingPlugins"), and a lane's parameterIndex is the plug-in's own parameter number (the sampler's Filter Cutoff
is 17), not some other plug-in's parameter 17. These tests build a small session on a real engine, reopen it with a
plug-in kept out by hand, attach the app's own `daw.Engine` to it and run the code a render runs:
`daw_measure_render.render_stub_warnings` / `render_and_measure`, `dawreview.render_stub_report` and
`daw_remix.remix_stub_check`.

Opt in: HYPNOMIX_CONTRACT_ENGINE names the engine program (a kit's bin/hypnomix-engine, or a build tree's engine-dev).
Unset, every test here is skipped and says so. The engine runs on the Dummy backend with its own HOME on
HYPNOMIX_CONTRACT_PORT (default: a free port), and is stopped when the tests end.

HYPNOMIX_CONTRACT_EXPECT_MISSING=1 (or 0) also asserts whether the engine lists missingPlugins (the pinned 0.6.1 kit
does not; the next engine does), so a CI job cannot pass by quietly running the wrong engine.
"""
import json
import math
import os
import shutil
import signal
import socket
import struct
import subprocess
import threading
import time
import unittest
import urllib.request
import wave
from pathlib import Path

from tests import _isolate  # noqa: F401 - isolates HOME and the hypnomix folders before hypnomix is imported
from hypnomix.core import tmp as TMP

ENGINE_ENV = "HYPNOMIX_CONTRACT_ENGINE"
PORT = int(os.environ.get("HYPNOMIX_CONTRACT_PORT") or 0)      # 0: a free port, picked at each start
EXPECT_MISSING = os.environ.get("HYPNOMIX_CONTRACT_EXPECT_MISSING", "").strip()
READY_LIMIT = float(os.environ.get("HYPNOMIX_CONTRACT_READY_SEC", "300"))   # a loaded CI Mac can be slow to start it


NAMED = os.environ.get(ENGINE_ENV, "").strip()        # an absolute path: HOME has already moved (tests/_isolate.py)


def _engine_program():
    cand = Path(NAMED) if NAMED else None
    return cand if cand is not None and cand.is_file() and os.access(cand, os.X_OK) else None


ENGINE = _engine_program()
SKIP_WHY = (f"SKIPPED: no engine named (set {ENGINE_ENV} to a hypnomix-engine program, e.g. the kit fetched by "
            "packaging/fetch_engine_kit.py), so the real-engine contract tests were NOT run")

BLOCKED_ID = "urn:ardour:a-eq"          # ACE EQ: kept out by hand (a manual blocklist entry stays on every build)
BLOCKED_NAME = "ACE EQ"
HEARD = ["ACE EQ on Master", "ACE EQ on Vox"]      # sorted; ACE EQ on the muted track did nothing anyway, so not named
TONE_SEC = 8.0
SR = 48000


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _write_tone(path, seconds=TONE_SEC, sr=SR, hz=440.0, dbfs=-12.0):
    amp = 10 ** (dbfs / 20.0) * 32767
    n = int(seconds * sr)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            v = int(amp * math.sin(2 * math.pi * hz * i / sr))
            frames += struct.pack("<hh", v, v)
        w.writeframes(bytes(frames))


class Headless:
    """One engine process on the Dummy backend, its own HOME, our port. Stopped by close() (SIGTERM, then SIGKILL)."""

    def __init__(self, root, new):
        self.root = Path(root)
        self.port = PORT or _free_port()
        home = self.root / "home"
        env = dict(os.environ)
        env.update({"HOME": str(home), "HYPNOMIX_HOME": str(self.root / "hm"), "HYPNOMIX_APP_HOME": str(self.root / "app"),
                    "HYPNOMIX_DISKCARE": "off", "HYPNOMIX_VST3_PATH": str(self.root / "novst3"),
                    "HYPNOMIX_VST2_PATH": str(self.root / "novst2")})
        cmd = [str(ENGINE)] + (["--new"] if new else []) + [
            "--backend", "None (Dummy)", "--port", str(self.port), "--no-websockets", "--parent-pid", str(os.getpid()),
            str(self.root / "Contract"), "Contract"]
        self.log = open(self.root / "engine.log", "a", encoding="utf-8")
        try:
            self.p = subprocess.Popen(cmd, env=env, cwd=str(self.root), stdout=subprocess.PIPE, stderr=self.log,
                                      stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                                      start_new_session=True)
        except BaseException:
            self.log.close()                    # a program that cannot start must not leave its log file open
            raise
        self.ready_line = ""
        got = threading.Event()

        def read():
            for line in self.p.stdout:
                if line.startswith("HYPNOMIX-ENGINE READY") or line.startswith("HYPNOMIX-ENGINE ERROR"):
                    self.ready_line = line.strip()
                    got.set()
            got.set()
        self._reader = threading.Thread(target=read, daemon=True)
        self._reader.start()
        t0 = time.monotonic()
        got.wait(READY_LIMIT)
        self.ready_sec = time.monotonic() - t0
        if not self.ready_line.startswith("HYPNOMIX-ENGINE READY"):
            self.close()
            raise RuntimeError(f"engine did not start ({self.ready_line or 'no READY line'} after {self.ready_sec:.0f} s); "
                               f"log: {self.root / 'engine.log'}")
        self.url = f"http://127.0.0.1:{self.port}/mcp"

    def tool(self, name, args=None, timeout=120):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": name, "arguments": args or {}}}).encode()
        rq = urllib.request.Request(self.url, body, {"Content-Type": "application/json"})
        msg = json.loads(urllib.request.urlopen(rq, timeout=timeout).read())
        if msg.get("error"):
            raise RuntimeError(f"{name}: {msg['error'].get('message')}")
        res = msg.get("result") or {}
        if res.get("isError"):
            raise RuntimeError(f"{name}: {json.dumps(res)[:400]}")
        return res.get("structuredContent", res)

    def close(self):
        if self.p.poll() is None:
            try:
                os.killpg(self.p.pid, signal.SIGTERM)
                self.p.wait(30)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    os.killpg(self.p.pid, signal.SIGKILL)
                    self.p.wait(10)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        reader = getattr(self, "_reader", None)
        if reader is not None:
            reader.join(10)                     # its output ended with the engine; close the pipe only after it stopped
        if self.p.stdout and (reader is None or not reader.is_alive()):
            self.p.stdout.close()
        self.log.close()


def _own_home(root, name):
    """A HOME folder of its own for a second engine (its own config), holding only the blocklist the live engine's has,
    so two engines never write the same config folder at once. -> the HOME path."""
    src = Path(root) / "home" / "Library" / "Preferences" / ("Hypnomix" + "9") / "plugin_blocklist.txt"
    home = Path(root) / name
    dst = home / "Library" / "Preferences" / ("Hypnomix" + "9")
    dst.mkdir(parents=True, exist_ok=True)
    if src.is_file():
        shutil.copyfile(src, dst / "plugin_blocklist.txt")
    return home


def _track_ids(eng):
    return {t.get("name"): t.get("id") for t in (eng.tool("tracks_list", {"includeHidden": True}).get("tracks") or [])}


def _add_sampler(eng, track_id):
    lst = eng.tool("plugin_list_available", {"search": "HypnoMix Sampler"}).get("plugins") or []
    pid = next(p.get("pluginId") for p in lst if p.get("uniqueId") == "urn:hypnomix:sampler")
    eng.tool("plugin_add_by_plugin_id", {"id": track_id, "pluginId": pid})


def _lane(eng, track_id, plugin_index, parameter_index):
    """The engine's own automation control name for a plug-in parameter, from automation_list."""
    for c in eng.tool("automation_list", {"track_id": track_id}).get("controls") or []:
        if c.get("pluginIndex") == plugin_index and c.get("parameterIndex") == parameter_index:
            return c
    raise AssertionError(f"no lane for plug-in {plugin_index} parameter {parameter_index} on track {track_id}")


def _automate(eng, track_id, control, lo, hi):
    eng.tool("automation_write", {"track_id": track_id, "control": control, "points": [[0.0, lo], [4.0, hi]],
                                  "force": True})
    eng.tool("automation_set_state", {"track_id": track_id, "control": control, "state": "play"})


def build_session(root):
    """A new session: "Vox" (an imported 440 Hz tone, ACE EQ then ACE Reverb), "Muted" (a muted track with ACE EQ), ACE
    EQ on the Master bus, "Keys" (the sampler, filter Off, its
    Filter Cutoff automated) and "Pads" (the sampler, filter Off, cutoff NOT automated, then a plug-in whose own
    parameter 17 is automated). Saved, the engine stopped, and ACE EQ then kept out by hand in the blocklist."""
    tone = Path(root) / "tone.wav"
    _write_tone(tone)
    eng = Headless(root, new=True)
    facts = {"first_start_sec": round(eng.ready_sec, 1)}
    try:
        eng.tool("session_import_audio", {"paths": [str(tone)], "names": ["Vox"]}, timeout=600)
        ids = _track_ids(eng)
        vox = ids["Vox"]
        eng.tool("plugin_add", {"id": vox, "uniqueId": BLOCKED_ID})
        eng.tool("plugin_add", {"id": vox, "uniqueId": "urn:ardour:a-reverb"})
        eng.tool("tracks_add", {"type": "audio", "name": "Muted", "count": 1, "inputChannels": 2, "outputChannels": 2})
        ids = _track_ids(eng)
        eng.tool("plugin_add", {"id": ids["Muted"], "uniqueId": BLOCKED_ID})
        eng.tool("track_set_mute", {"id": ids["Muted"], "value": True})
        # track_set_mute is queued asynchronously by the engine (daw_assist.SETTLES); confirm it settled before saving
        mute_deadline = time.monotonic() + 10.0
        muted_ok = False
        while time.monotonic() < mute_deadline:
            mi = eng.tool("track_get_info", {"id": ids["Muted"]}) or {}
            if bool(mi.get("mute") or mi.get("muted")):
                muted_ok = True
                break
            eng.tool("track_set_mute", {"id": ids["Muted"], "value": True})
            time.sleep(0.1)
        if not muted_ok:
            raise RuntimeError(f"Muted track did not settle mute=True before session_save: {mi}")
        eng.tool("plugin_add", {"id": ids["Master"], "uniqueId": BLOCKED_ID})
        for name in ("Keys", "Pads"):
            eng.tool("tracks_add", {"type": "midi", "name": name, "count": 1})
        ids = _track_ids(eng)
        for name in ("Keys", "Pads"):
            _add_sampler(eng, ids[name])
        cut = _lane(eng, ids["Keys"], 0, 17)
        assert cut.get("parameterName") == "Filter Cutoff", cut
        _automate(eng, ids["Keys"], cut["control"], 500.0, 4000.0)
        # Pads: the sampler's own cutoff is NOT automated; HypnoMix EQ8 after it has ITS parameter 17 (Band 2 Q) automated
        eng.tool("plugin_add", {"id": ids["Pads"], "uniqueId": "urn:hypnomix:eq8"})
        other = _lane(eng, ids["Pads"], 1, 17)
        lo, hi = float(other["min"]), float(other["max"])
        _automate(eng, ids["Pads"], other["control"], lo + (hi - lo) * 0.25, lo + (hi - lo) * 0.75)
        facts["pads_other_lane"] = other["control"]
        eng.tool("session_save")
        facts["ids"] = ids
        facts["keys_cutoff_control"] = cut["control"]
    finally:
        eng.close()
    cfg = Path(root) / "home" / "Library" / "Preferences" / ("Hypnomix" + "9")      # the engine's own config folder
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "plugin_blocklist.txt").write_text(f"{BLOCKED_ID}\tKept out by hand\n", encoding="utf-8")
    return facts


@unittest.skipUnless(NAMED, SKIP_WHY)
class EngineContract(unittest.TestCase):
    """The session from build_session, reopened with ACE EQ kept out, the app's own daw.Engine attached to it."""

    @classmethod
    def setUpClass(cls):
        from hypnomix.app import daw as DW
        if ENGINE is None:          # named but not there: a CI job that fetched nothing must fail, not skip
            raise AssertionError(f"{ENGINE_ENV}={NAMED!r} is not a program that can run")
        cls.root = TMP.make("work")
        cls.headless = None
        try:
            cls.facts = build_session(cls.root)
            cls.headless = Headless(cls.root, new=False)
            cls.facts["reopen_sec"] = round(cls.headless.ready_sec, 1)
            cls.engine = DW.Engine(binary=str(cls.root / "no-engine-here"), attach_url=cls.headless.url)
            cls.engine.attach()
            if not cls.engine.connected():
                raise RuntimeError(f"the app could not attach to {cls.headless.url}: {cls.engine.error}")
            vox = cls.facts["ids"]["Vox"]
            cls.vox_info = cls.headless.tool("track_get_info", {"id": vox})
            cls.lists_missing = isinstance(cls.vox_info.get("missingPlugins"), list)
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "headless", None) is not None:
            cls.headless.close()
            cls.headless = None
        if os.environ.get("HYPNOMIX_CONTRACT_KEEP"):
            print(f"\n(contract scratch kept: {cls.root})")
        else:
            shutil.rmtree(cls.root, ignore_errors=True)

    def call(self, name, args):
        from hypnomix.app import daw_measure_render as MR
        return MR._engine_tool(self.engine, name, args, timeout=30.0)

    # --- what the engine itself does: the facts the app's check is built on ------------------------------------------

    def test_engine_keeps_the_blocklist_entry_and_leaves_the_plugin_out(self):
        bl = self.headless.tool("plugin_blocklist", {"action": "list"})
        self.assertIn(BLOCKED_ID, [e.get("id") for e in bl.get("entries") or []], json.dumps(bl))
        names = [p.get("displayName") or p.get("name") for p in self.vox_info.get("plugins") or []]
        self.assertIn("ACE Reverb", names, "the reopened session lost a plug-in that is not blocklisted")
        self.assertNotIn(BLOCKED_NAME, names, "this engine now loads a blocklisted plug-in: recheck render_stubs")

    def test_missing_plugins_capability_is_the_expected_one(self):
        if EXPECT_MISSING in ("0", "1"):
            self.assertEqual(self.lists_missing, EXPECT_MISSING == "1",
                             f"HYPNOMIX_CONTRACT_EXPECT_MISSING={EXPECT_MISSING} but the engine "
                             f"{'lists' if self.lists_missing else 'does not list'} missingPlugins")
        if self.lists_missing:
            for name in ("Vox", "Muted", "Master"):      # the engine lists it on every track; the app drops the muted one
                mp = self.headless.tool("track_get_info", {"id": self.facts["ids"][name]}).get("missingPlugins")
                self.assertTrue(any(m.get("uniqueId") == BLOCKED_ID and m.get("blocklisted") for m in mp or []),
                                f"{name}: {json.dumps(mp)}")

    # --- the app's own code, as a render runs it ------------------------------------------------------------------

    def test_stub_check_names_the_kept_out_plugin_or_says_it_cannot_list(self):
        from hypnomix.app import render_stubs as RS
        res = RS.check_render_stubs(self.call)
        self.assertTrue(res["checked"], res)
        self.assertIsNone(res["error"], res)             # every engine call it made worked, not only the first
        if self.lists_missing:
            self.assertEqual(sorted(f"{s['name']} on {s['track']}" for s in res["stubs"]), HEARD, res)
            self.assertIn("ACE EQ on Vox", res["message"])
            self.assertNotIn("Muted", res["message"])
        else:
            self.assertEqual(res["stubs"], [], res)
            self.assertIn("cannot list plug-ins it left out", res["message"])
            self.assertEqual(res.get("unverified"), [BLOCKED_ID], res)

    def test_render_warnings_are_never_silent_about_the_kept_out_plugin(self):
        from hypnomix.app import daw_measure_render as MR
        lines = MR.render_stub_warnings(self.engine)
        want = "ACE EQ on Vox" if self.lists_missing else "cannot list plug-ins it left out"
        self.assertTrue(any(want in line for line in lines), lines)
        self.assertFalse(any(line.startswith("Could not check") for line in lines), lines)

    def test_dawreview_report_lists_the_stub(self):
        from hypnomix.app import dawreview as DR
        rep = DR.render_stub_report(self.engine)
        self.assertEqual(sorted(rep["stubs"]), HEARD if self.lists_missing else [], rep)
        want = "ACE EQ on Vox" if self.lists_missing else "cannot list plug-ins it left out"
        self.assertTrue(any(want in line for line in rep["lines"]), rep)
        self.assertFalse(any(line.startswith("Could not check") for line in rep["lines"]), rep)

    def test_remix_stub_check_gives_the_release_gate_the_names(self):
        from hypnomix.app import daw_remix as RM
        res = RM.remix_stub_check(self.engine)
        self.assertTrue(res["checked"], res)
        self.assertEqual(sorted(res["names"]), HEARD if self.lists_missing else [], res)
        want = "ACE EQ on Vox" if self.lists_missing else "cannot list plug-ins it left out"
        self.assertIn(want, res["message"], res)
        self.assertFalse(res["message"].startswith("Could not check"), res)

    def test_sampler_filter_off_warns_only_for_its_own_cutoff_lane(self):
        from hypnomix.app import render_stubs as RS
        res = RS.sampler_filter_warnings(self.call)
        self.assertTrue(res["checked"], res)
        self.assertEqual(len([w for w in res["warnings"] if "The sampler on Keys" in w]), 1, res)
        # Pads: EQ8's parameter 17 is automated, the sampler's own Filter Cutoff (also its parameter 17) is not
        self.assertFalse(any("Pads" in w for w in res["warnings"]), res)

    def test_plain_render_is_the_right_length_and_not_silent(self):
        from hypnomix.app import daw_measure_render as MR
        code, out = MR.render_and_measure({"start_sec": 1.0, "duration_sec": 4.0}, engine=self.engine)
        self.assertEqual(code, 200, out)
        m = out["metrics"]
        self.assertAlmostEqual(m["duration_sec"], 4.0, delta=0.02, msg=m)
        self.assertGreater(m["sample_peak_dbfs"], -40.0, m)       # the -12 dBFS tone through ACE Reverb
        self.assertGreater(m["rms_dbfs"], -50.0, m)
        want = "ACE EQ on Vox" if self.lists_missing else "cannot list plug-ins it left out"
        self.assertTrue(any(want in w for w in out.get("render_warnings") or []), out.get("render_warnings"))

    def test_measure_render_asks_the_engine_for_only_the_excerpt_in_32_bit(self):
        """From the engine's own tool schema: the excerpt's range (not the whole song, then sliced) and a 32-bit float
        file (measured unclipped)."""
        from hypnomix.app import daw_measure_render as MR
        args, passed_range = MR._export_args_for_engine(self.engine, self.root / "x.wav", 48000, 240000)
        self.assertTrue(passed_range, args)
        self.assertEqual((args.get("start_samples"), args.get("end_samples")), (48000, 240000), args)
        self.assertEqual(args.get("bit_depth"), 32, args)

    def test_wet_stem_import_exports_with_the_engine_and_warns(self):
        """stem_import starts its own engine (its own MCP client) on a copy of the session: the stems come from the
        engine, not the offline renderer, the Vox stem is the tone, and the report carries the stub line."""
        from unittest import mock
        import soundfile as sf
        from hypnomix.app import daw as DW
        from hypnomix.project import stem_import as SI
        copy = self.root / "StemCopy"
        shutil.copytree(self.root / "Contract", copy, ignore=shutil.ignore_patterns("*.pending", "*.bak", "*.autosave*"))
        ardour_file = copy / "Contract.ardour"
        info = SI._parse_session_info(ardour_file)
        tracks = [t for t in info["stem_tracks"] if t.get("name") == "Vox"]
        self.assertEqual(len(tracks), 1, info["stem_tracks"])
        stems = self.root / "stems"
        stems.mkdir()
        env = dict(DW.engine_env(), HOME=str(_own_home(self.root, "home-stems")), HYPNOMIX_HOME=str(self.root / "hm-stems"),
                   HYPNOMIX_APP_HOME=str(self.root / "app-stems"), HYPNOMIX_DISKCARE="off",
                   HYPNOMIX_VST3_PATH=str(self.root / "novst3"), HYPNOMIX_VST2_PATH=str(self.root / "novst2"))
        notes, logs = [], []
        with mock.patch.object(DW, "engine_env", return_value=env):
            out = SI._render_via_engine(ENGINE, ardour_file, stems, tracks, "stems-wet", int(4.0 * SR), logs.append,
                                        notes)
        self.assertIsNotNone(out, logs)
        data, sr = sf.read(str(out[0]), always_2d=True)
        self.assertAlmostEqual(len(data) / sr, 4.0, delta=1.1, msg=logs)      # 4 s and up to 1 s of tail
        self.assertGreater(float(abs(data).max()), 0.05, logs)
        want = "ACE EQ on Vox" if self.lists_missing else "cannot list plug-ins it left out"
        self.assertTrue(any(want in n for n in notes), notes)

    def test_importcheck_engine_opens_the_session_and_renders_an_excerpt(self):
        """importcheck starts its own engine (its own READY wait and MCP client) on a copy of the session: it reads
        the rate, lists the tracks and renders a 4 s excerpt of the mix, and close() stops it."""
        import soundfile as sf
        from hypnomix.project import importcheck as IC
        copy = self.root / "ImportCheckCopy"
        shutil.copytree(self.root / "Contract", copy, ignore=shutil.ignore_patterns("*.pending", "*.bak", "*.autosave*"))
        keep = {k: os.environ.get(k) for k in ("HYPNOMIX_ENGINE", "HYPNOMIX_VST3_PATH", "HYPNOMIX_VST2_PATH",
                                             "HYPNOMIX_DISKCARE")}
        os.environ.update(HYPNOMIX_VST3_PATH=str(self.root / "novst3"), HYPNOMIX_VST2_PATH=str(self.root / "novst2"),
                          HYPNOMIX_DISKCARE="off", HYPNOMIX_ENGINE=str(ENGINE))     # HYPNOMIX_ENGINE: what importcheck runs
        eng = None
        try:
            eng = IC.Engine(copy, _own_home(self.root, "home-importcheck"), port=_free_port(), snapshot="Contract")
            self.assertEqual(eng.rate, SR)
            self.assertIn("Vox", [t.get("name") for t in eng.tracks()])
            out = self.root / "importcheck-mix.wav"
            eng.mix(out, end_samples=5 * SR, start_samples=SR)
            data, sr = sf.read(str(out), always_2d=True)
            self.assertAlmostEqual(len(data) / sr, 4.0, delta=0.02)
            self.assertGreater(float(abs(data).max()), 0.05)
        finally:
            if eng is not None:
                eng.close()
            for k, v in keep.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertIsNotNone(eng.p.poll(), "importcheck's engine still runs after close()")



@unittest.skipUnless(NAMED, SKIP_WHY)
class CustomDeviceContract(unittest.TestCase):
    """The Custom AI Instrument/FX builder (daw_custom_device) on a real engine with only its built-in plug-ins, through
    the same route the window posts to. Why: on 2026-12-21 the builder passed every test against a fake that took any
    argument names, while the real engine refused its very first call. Here each build is read back with the engine's
    own track_get_info, rack_list and macro_list, and a failed build must leave the session exactly as it was."""

    @classmethod
    def setUpClass(cls):
        from hypnomix.app import daw as DW
        if ENGINE is None:
            raise AssertionError(f"{ENGINE_ENV}={NAMED!r} is not a program that can run")
        cls.root = TMP.make("work")
        cls.headless = None
        try:
            cls.headless = Headless(cls.root, new=True)
            cls.engine = DW.Engine(binary=str(cls.root / "no-engine-here"), attach_url=cls.headless.url)
            t0 = time.monotonic()
            cls.engine.attach()
            while not cls.engine.connected() and time.monotonic() - t0 < 60:     # a loaded Mac can miss the first try
                time.sleep(2)
                cls.engine.attach()
            if not cls.engine.connected():
                raise RuntimeError(f"the app could not attach to {cls.headless.url}: {cls.engine.error}")
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "headless", None) is not None:
            cls.headless.close()
            cls.headless = None
        if os.environ.get("HYPNOMIX_CONTRACT_KEEP"):
            print(f"\n(contract scratch kept: {cls.root})")
        else:
            shutil.rmtree(cls.root, ignore_errors=True)

    def build(self, body):
        from hypnomix.app import daw_custom_device as DCD
        return DCD.handle("POST", "/api/daw/custom-device/build", dict(body, quality_priority="fast"), engine=self.engine)

    def tracks(self):
        return {t["id"]: t["name"] for t in self.headless.tool("tracks_list", {"includeHidden": True}).get("tracks") or []}

    def read_back(self, track_id):
        info = self.headless.tool("track_get_info", {"id": track_id})
        racks = self.headless.tool("rack_list", {"track_id": track_id}).get("racks") or []
        macros = self.headless.tool("macro_list", {"track_id": track_id}).get("macros") or []
        return [p.get("name") for p in info.get("plugins") or []], racks, macros

    def check_built(self, res, plan_devices, track_id):
        names, racks, macros = self.read_back(track_id)
        print(f"\n  built {res['plan']['name']!r} on track {track_id}: {res['summary']}; plug-ins {names}; "
              f"racks {[(r.get('name'), r.get('memberPluginIndices')) for r in racks]}; "
              f"macros {[(m.get('name'), len(m.get('targets') or [])) for m in macros]}")
        for d in plan_devices:
            self.assertIn(d["name"], names)
        self.assertEqual(len(racks), 1)
        self.assertEqual(sorted(racks[0].get("memberPluginIndices") or []),
                         sorted(d["pluginIndex"] for d in res["added_devices"]))
        n = len(res["plan"]["macros"])
        self.assertEqual(n, 8)
        self.assertEqual([m.get("name") for m in macros[:n]], [m["name"] for m in res["plan"]["macros"]])
        self.assertEqual([m for m in macros[n:] if m.get("targets")], [])     # the engine has more slots: left empty
        for m, want in zip(macros, res["plan"]["macros"]):
            tg = m.get("targets") or []
            self.assertEqual(len(tg), 1, m)
            self.assertEqual(tg[0].get("pluginName"), want["target_device"])
            self.assertEqual(str(tg[0].get("parameterName")).lower(), want["target_param"].lower())
        self.assertEqual(res["skipped_params"], [])

    def test_an_instrument_builds_end_to_end_on_a_new_midi_track(self):
        before = self.tracks()
        st, res = self.build({"prompt": "heavy dubstep growl bass"})
        self.assertEqual(st, 200, res.get("error"))
        self.assertTrue(res["built"])
        self.assertTrue(res["created_track"])
        self.assertNotIn(res["track_id"], before)
        self.check_built(res, res["plan"]["devices"], res["track_id"])
        names, _, _ = self.read_back(res["track_id"])
        self.assertEqual(names[0], "HypnoMix Synth")              # the instrument comes first, the effects after it

    def test_an_effect_builds_on_the_users_own_track_after_its_plugins(self):
        self.headless.tool("tracks_add", {"type": "audio", "name": "FX Vocal", "count": 1})
        tid = next(k for k, v in self.tracks().items() if v == "FX Vocal")
        self.headless.tool("plugin_add_by_unique_id", {"id": tid, "uniqueId": "urn:ardour:a-comp", "type": "lv2"})
        st, res = self.build({"prompt": "lush vocal reverb fx rack", "track_id": tid})
        self.assertEqual(st, 200, res.get("error"))
        self.assertTrue(res["built"])
        self.assertFalse(res["created_track"])
        self.check_built(res, res["plan"]["devices"], tid)
        names, _, _ = self.read_back(tid)
        self.assertEqual(names[0], "ACE Compressor")              # the user's own plug-in stays where it was

    def test_a_build_that_fails_halfway_leaves_the_session_as_it_was(self):
        from hypnomix.app import daw_custom_device as DCD
        before = self.tracks()
        plan = DCD.plan_custom_device("acid 303 bass", quality_priority="fast")
        plan["macros"][5] = dict(plan["macros"][5], target_param="No Such Knob")
        st, res = self.build({"plan": plan})
        print(f"\n  forced failure: {st} {res.get('error')}")
        self.assertEqual(st, 422)
        self.assertIn("Nothing was left behind", res["error"])
        self.assertEqual(self.tracks(), before)
        # and on the user's own track: the build's plug-ins, rack and knob mappings all go, the user's plug-in stays
        self.headless.tool("tracks_add", {"type": "audio", "name": "FX Keep", "count": 1})
        tid = next(k for k, v in self.tracks().items() if v == "FX Keep")
        self.headless.tool("plugin_add_by_unique_id", {"id": tid, "uniqueId": "urn:ardour:a-comp", "type": "lv2"})
        plan = DCD.plan_custom_device("vintage lofi tape fx rack", archetype_id="lofi_tape_fx_rack", quality_priority="fast")
        plan["macros"][7] = dict(plan["macros"][7], target_param="No Such Knob")
        st, res = self.build({"plan": plan, "track_id": tid})
        self.assertEqual(st, 422)
        names, racks, macros = self.read_back(tid)
        self.assertEqual(names, ["ACE Compressor"])
        self.assertEqual(racks, [])
        self.assertEqual([m for m in macros if m.get("targets")], [])


if __name__ == "__main__":
    unittest.main()
