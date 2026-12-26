"""Human-First tools, end to end: a real app server answers over HTTP for Human Feel, Selection Generation, Voice Convert,
Time Travel, Amp & Tone Studio and Collab; then the page that opens them (load order, menus, ⌘K, assistant, themes)."""
import base64
import contextlib
import functools
import html
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import threading
import unittest
import urllib.error
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path

import numpy as np
import soundfile as sf
from tests import test_daw_state_refresh as state_refresh  # its stand-in page runs the whole of live.js
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)
from tests._fixtures import FixtureCase, Patches, cases, new_folder

REPO = Path(__file__).resolve().parents[1]
DAW = REPO / "hypnomix" / "app" / "daw"
EDITED_JS = ["amp_modeler.js", "app.js", "assistant.js", "automix_genres.js", "collab_panel.js", "command_palette.js", "human_feel.js",
             "mix_snapshots.js", "regions.js", "review_intake.js", "slice_midi.js", "snapshots.js"]
CODE = "band-room-42"


def text(rel):
    return (DAW / rel).read_text(encoding="utf-8")


def code_only(src):
    """JavaScript or CSS without its comments, so a comment can never satisfy a check."""
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", src)


def js_function(rel, name):
    """The source of one two-space-indented function of a page script."""
    return re.search(r"(?ms)^  function %s\(.*?^  \}$" % name, text(rel)).group(0) + "\n"


def run_node(body, stub):
    """Runs page code against a small stand-in for HX and returns the JSON it prints."""
    node = shutil.which("node")
    if node is None:
        raise unittest.SkipTest("node is not installed")
    head = ("const STUB = %s, HX = { S: { session: STUB.session || null } };\n"
            "if (STUB.songKey) HX.getSongKey = () => STUB.songKey;\n"
            "if (STUB.humanFeel) HX.humanFeel = { getContextIds: () => STUB.humanFeel };\n") % json.dumps(stub)
    r = subprocess.run([node, "-"], input=head + body, capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60))
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def wav_bytes(seconds=0.25, sr=48000, hz=220.0, subtype="PCM_16"):
    t = np.arange(int(seconds * sr), dtype=np.float32) / sr
    buf = io.BytesIO()
    sf.write(buf, 0.4 * np.sin(2 * np.pi * hz * t), sr, format="WAV", subtype=subtype)
    return buf.getvalue()


class Client:
    def __init__(self, port, token, tmp):
        self.port, self.token, self.tmp = port, token, tmp

    def raw(self, method, path, body=None, headers=None, token=True):
        h = dict(headers or {})
        if token:
            h["X-Hypnomix"] = self.token
        con = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            con.request(method, path, body=body, headers=h)
            r = con.getresponse()
            return r.status, r.read(), {k.lower(): v for k, v in r.getheaders()}
        finally:
            con.close()

    def get(self, path, q=None, **kw):
        code, data, _ = self.raw("GET", path + ("?" + urllib.parse.urlencode(q) if q else ""), **kw)
        return code, json.loads(data)

    def post(self, path, body, **kw):
        kw["headers"] = {"Content-Type": "application/json", **kw.get("headers", {})}
        code, data, _ = self.raw("POST", path, json.dumps(body).encode("utf-8"), **kw)
        return code, json.loads(data)


@contextlib.contextmanager
def running_app():
    """The real app server with a home folder of its own. Every test of this file shares it."""
    tmp = new_folder()
    mp = Patches()
    for name in ("HOME", "USERPROFILE"):
        mp.setenv(name, str(tmp / "home"))
    mp.setenv("HYPNOMIX_HOME", str(tmp / "home" / ".hypnomix"))
    mp.setenv("HYPNOMIX_APP_HOME", str(tmp / "app"))
    (tmp / "home" / ".hypnomix").mkdir(parents=True)
    from hypnomix.app import access as AC, daw_collab_bridge as CB, daw_remix as DR, server as S
    mp.setattr(AC, "ask_code_enabled", lambda *a, **k: False)
    mp.setattr(DR, "is_generative_allowed", lambda name=None: (name != "reaper", name or "hypnodaw"))   # not whatever DAW is open here
    mp.setattr(CB, "_BRIDGE", None)                       # one made by an earlier test would write to its own home
    srv = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(0))
    port = srv.server_address[1]
    srv.RequestHandlerClass = S.make_handler(port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield Client(port, S.TOKEN, tmp)
    finally:
        srv.shutdown()
        srv.server_close()
        CB.shutdown()
        mp.undo()
        shutil.rmtree(tmp, ignore_errors=True)


_running = None         # the open running_app()
_app = None             # the Client it gave


def setUpModule():
    global _running, _app
    _running = running_app()
    _app = _running.__enter__()


def tearDownModule():
    _running.__exit__(None, None, None)
    _milestone.cache_clear()


class AppCase(FixtureCase):
    @property
    def app(self):
        return _app

    @property
    def milestone(self):
        return _milestone(_app)

    @functools.cached_property
    def shared(self):
        """A session shared with a band for this test: {id, stem, res}."""
        return _shared(_app)


# ---------------------------------------------------------------- 1. Human Feel


class HumanFeel(AppCase):
    def test_human_feel_saves_and_reads_back(self):
        app = self.app
        who = {"artist_id": "mayá", "project_id": "río"}
        code, res = app.post("/api/daw/human-feel/profile", dict(who, human_feel_preserve=0.95, ai_support_level="whisper"))
        assert code == 200 and res["ok"] is True
        code, res = app.get("/api/daw/human-feel/profile", who)
        assert code == 200
        self.assertAlmostEqual(res["profile"]["human_feel_preserve"], 0.95)
        assert res["profile"]["ai_support_level"] == "whisper"
        code, res = app.post("/api/daw/human-feel/feedback", dict(who, tool="selection_generate", action_id="a1", rating=-1,
                                                                 tags=["too_robotic"], context={"role": "drums"}))
        assert code == 200 and res["guidance"]["feedback_count"] == 1
        assert app.get("/api/daw/human-feel/profile", {"artist_id": "someone-else"})[1]["profile"]["ai_support_level"] != "whisper"


# ---------------------------------------------------------------- 2. Selection Generation


class SelectionGeneration(AppCase):
    def test_selection_generation_brings_new_lanes_with_midi(self):
        app = self.app
        code, res = app.get("/api/daw/generate/selection/roles")
        assert code == 200 and "bass" in json.dumps(res).lower()
        body = {"start_bar": 5, "end_bar": 8, "role": "Bass", "genre_preset": "indie", "num_takes": 2, "bpm": 102, "root": "D",
                "scale": "Minor", "follow_human_groove": True, "include_midi": True}
        code, res = app.post("/api/daw/generate/selection", body)
        assert code == 200 and res["ok"] is True, res
        assert res["non_destructive"] is True and res["overwrite_human_tracks"] is False
        assert len(res["take_lanes"]) == 2
        for lane in res["take_lanes"]:
            midi = lane["companion_midi"]
            assert midi["included"] is True and midi["notes"]
            assert all(16.0 <= n["start"] < 32.0 for n in midi["notes"])
        code, res = app.post("/api/daw/generate/selection", dict(body, daw="reaper"))
        assert code == 403 and res["disabled_for_daw"] == "reaper", "the REAPER rule holds on this address too"


# ---------------------------------------------------------------- 3. Voice Convert


class VoiceConvert(AppCase):
    def test_voice_convert_says_honestly_what_is_installed(self):
        app = self.app
        code, caps = app.get("/api/daw/voice-convert/capabilities")
        assert code == 200 and set(caps["backends"]) >= {"seed_vc", "rvc_v2"}
        for b in caps["backends"].values():                    # this home is empty, so neither has its model files
            assert b["available"] is False
        code, res = app.post("/api/daw/voice-convert/run", {"backend": "seed_vc", "source_audio_path": str(app.tmp / "gone.wav")})
        assert not (code == 200 and res.get("ok")), "a run that cannot happen must not report success"
        assert res.get("error")
        code, res = app.post("/api/daw/voice-convert/plan", {})
        assert code == 400 and res["error"]

    def test_voice_convert_starts_from_the_songs_saved_switches(self):
        app = self.app
        who = {"artist_id": "Zoë", "project_id": "/Songs/Night & Day #2"}
        assert app.get("/api/daw/voice-convert/capabilities", who)[1]["human_preservation_defaults"] == {
            "keep_human_vibrato": 0.9, "keep_human_breath": 0.85}
        assert app.post("/api/daw/human-feel/profile", dict(who, keep_vibrato=False))[0] == 200
        url = run_node(js_function("js/app.js", "voiceCapsUrl") + "console.log(JSON.stringify(voiceCapsUrl()))",
                       {"humanFeel": who})
        path, _, query = url.partition("?")
        code, caps = app.get(path, dict(urllib.parse.parse_qsl(query)))
        assert code == 200 and caps["human_preservation_defaults"] == {"keep_human_vibrato": 0.5, "keep_human_breath": 0.85}
        other = app.get(path, dict(who, project_id="another song"))[1]["human_preservation_defaults"]
        assert other["keep_human_vibrato"] == 0.9, "one song's switches must not reach another"

    def test_voice_convert_still_asks_without_the_human_feel_panel(self):
        url = run_node(js_function("js/app.js", "voiceCapsUrl") + "console.log(JSON.stringify(voiceCapsUrl()))", {})
        assert url == "/api/daw/voice-convert/capabilities"
        src = code_only(text("js/app.js"))
        assert "HX.api.get(voiceCapsUrl())" in src and "&& !s.touched" in src, "a slider moved by hand is not put back"


# ---------------------------------------------------------------- 4. Time Travel
@functools.lru_cache(maxsize=None)
def _milestone(app):
    """A song with one milestone, made once: {dir, id, wav, ardour}."""
    sess = app.tmp / "Midnight Café"
    sess.mkdir()
    ardour = sess / "Midnight Café.ardour"
    ardour.write_text("<Session name='Midnight Café' version='1'/>\n", encoding="utf-8")
    preview = app.tmp / "audition.wav"
    preview.write_bytes(wav_bytes())
    code, res = app.post("/api/daw/timetravel/snapshot", {"session_dir": str(sess), "trigger": "manual", "summary": "First keeper",
                                                         "human_edits_count": 3, "preview_wav_path": str(preview)})
    assert code == 200, res
    return {"dir": str(sess), "id": res["snapshot"]["id"], "wav": preview.read_bytes(), "ardour": ardour}


class TimeTravel(AppCase):
    def test_time_travel_preview_is_sound_never_json(self):
        app, milestone = self.app, self.milestone
        q = urllib.parse.urlencode({"session_dir": milestone["dir"], "snapshot_id": milestone["id"]})
        code, data, h = app.raw("GET", "/api/daw/timetravel/preview?" + q)
        assert code == 200 and h["content-type"].startswith("audio/wav")
        assert data == milestone["wav"] and data[:4] == b"RIFF"
        assert sf.info(io.BytesIO(data)).samplerate == 48000
        code, part, h = app.raw("GET", "/api/daw/timetravel/preview?" + q, headers={"Range": "bytes=0-1"})   # how Safari asks
        assert code == 206 and part == b"RI" and h["content-range"] == f"bytes 0-1/{len(data)}"
        q = urllib.parse.urlencode({"session_dir": milestone["dir"], "snapshot_id": "nope"})
        code, data, h = app.raw("GET", "/api/daw/timetravel/preview?" + q)
        assert code == 404 and h["content-type"].startswith("application/json") and json.loads(data)["ok"] is False

    def test_time_travel_lists_branches_and_restores(self):
        app, milestone = self.app, self.milestone
        code, res = app.get("/api/daw/timetravel/list", {"session_dir": milestone["dir"]})
        assert code == 200 and res["count"] >= 1
        code, res = app.post("/api/daw/timetravel/branch", {"session_dir": milestone["dir"], "snapshot_id": milestone["id"], "new_name": "Radio Edit"})
        assert code == 200 and res["branch_name"] == "Radio Edit"
        milestone["ardour"].write_text("<Session name='Midnight Café' version='2'/>\n", encoding="utf-8")
        code, res = app.post("/api/daw/timetravel/restore", {"session_dir": milestone["dir"], "snapshot_id": milestone["id"]})
        assert code == 200, res
        assert "version='1'" in milestone["ardour"].read_text(encoding="utf-8")


# ---------------------------------------------------------------- 5. Amp & Tone Studio


AMP_CAP = 25 * 1024 * 1024
AMP_FILE_ROUTES = ("import-nam", "import-ir", "tone-match")


class AmpStudio(AppCase):
    def test_amp_studio_library_tone_match_and_preview(self):
        app = self.app
        code, res = app.get("/api/daw/amp-modeler/library")
        assert code == 200 and res["ok"] is True and "clean-twin" in json.dumps(res)
        ref = base64.b64encode(wav_bytes(0.5, hz=95.0)).decode("ascii")
        code, res = app.post("/api/daw/amp-modeler/tone-match", {"wav_base64": ref})
        assert code == 200 and res["recommended_rig"]["id"] == "warm-bass-di"
        code, res = app.post("/api/daw/amp-modeler/preview", {"rig_id": "clean-twin", "duration_sec": 0.6})
        assert code == 200 and base64.b64decode(res["wav_base64"])[:4] == b"RIFF"

    def test_amp_studio_takes_real_files_over_1_mb(self):
        app = self.app
        home = app.tmp / "home"
        wav = wav_bytes(5.0, hz=95.0, subtype="PCM_24", sr=96000)
        assert len(wav) > 1_000_000
        b64 = base64.b64encode(wav).decode("ascii")
        code, res = app.post("/api/daw/amp-modeler/tone-match", {"wav_base64": b64})
        assert code == 200 and res["recommended_rig"]["id"] == "warm-bass-di", res
        code, res = app.post("/api/daw/amp-modeler/import-ir", {"filename": "Long Café Room.wav", "wav_base64": b64})
        assert code == 200 and res["ok"] is True, res
        assert [p for p in home.rglob("*.wav") if p.stat().st_size == len(wav) and p.read_bytes() == wav], "every byte of the IR is kept"
        nam = json.dumps({"version": "0.5.4", "architecture": "WaveNet", "config": {}, "weights": [0.1, -0.2, 0.3] * 100,
                          "metadata": {"name": "Big Plexi", "notes": "x" * 1_500_000}})
        code, res = app.post("/api/daw/amp-modeler/import-nam", {"filename": "Big Plexi.nam", "content": nam})
        assert code == 200 and res["model"]["name"] == "Big Plexi", res
        assert [p for p in home.rglob("*.nam") if p.read_text(encoding="utf-8") == nam], "every byte of the capture is kept"

    def test_amp_file_limit_is_25_mb_for_the_apps_own_page_and_1_mb_everywhere_else(self):
        app = self.app
        js, mine = {"Content-Type": "application/json"}, {"Content-Type": "application/json", "X-Hypnomix": app.token}
        for name in AMP_FILE_ROUTES:
            path = "/api/daw/amp-modeler/" + name
            assert _declare(app, path, AMP_CAP + 1, mine) == 413, path
            assert _declare(app, path, "9" * 30, mine) == 413, path
            assert _declare(app, path, AMP_CAP, js) == 403, "a stranger is refused before the upload is read"
            code, res = app.post(path, {"pad": "x" * 1_100_000})
            assert code == 400 and "too large" not in res["error"], "read, then refused for what it holds"
        # none of these has a file in it, nor does an address that only looks like one of the three
        for path in ("/api/daw/amp-modeler/preview", "/api/daw/amp-modeler/scan", "/api/daw/amp-modeler/import-nam/", "/api/daw/amp-modeler/import-nam/x",
                     "/api/daw/human-feel/profile", "/api/daw/generate/selection", "/api/chat/settings"):
            assert _declare(app, path, 1_000_001, mine) == 413, path


# ---------------------------------------------------------------- 6. Collab & Mobile
def _shared(app):
    stem = app.tmp / "Drums.wav"
    stem.write_bytes(wav_bytes(hz=60.0))
    code, res = app.post("/api/daw/collab/share", {"title": "River Song", "bpm": 110, "passcode": CODE,
                                                  "stems": [{"name": "Drums", "path": str(stem)}]})
    assert code == 201, res
    s = res.get("session") or res
    return {"id": s["id"], "stem": stem.read_bytes(), "res": res}


def phone(**extra):
    return {"Content-Type": "audio/wav", "X-Session-Passcode": CODE, "X-Performer-Name": "Maya", "X-Track-Name": "Harmony", **extra}


def _declare(app, path, length, headers):
    """Send only the head of a request that claims `length` bytes, and read the answer."""
    con = http.client.HTTPConnection("127.0.0.1", app.port, timeout=20)
    try:
        con.putrequest("POST", path)
        for k, v in dict(headers, **{"Content-Length": str(length)}).items():
            con.putheader(k, v)
        con.endheaders()
        return con.getresponse().status
    finally:
        con.close()


class _Parents39:
    """Path.parents as Python 3.9 has it: a number picks one, a slice is a TypeError."""
    def __init__(self, items):
        self.items = list(items)

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        if isinstance(i, slice):
            raise TypeError("'<' not supported between instances of 'slice' and 'int'")
        return self.items[i]


class _Root39:
    def __init__(self, path):
        self.path = path

    def __truediv__(self, name):
        return self.path / name

    def resolve(self):
        return self

    @property
    def parents(self):
        return _Parents39(self.path.parents)


class CollabAndMobile(AppCase):
    def test_collab_take_over_1_mb_lands_and_plain_json_still_stops_at_1_mb(self):
        app, shared = self.app, self.shared
        take = wav_bytes(6.0, subtype="PCM_24", sr=96000)
        assert len(take) > 1_000_000
        path = f"/api/daw/collab/sessions/{shared['id']}/takes"
        code, data, _ = app.raw("POST", path, take, phone(), token=False)     # a phone has the passcode, not the page's token
        assert code == 201, data
        saved = [p for p in (app.tmp / "home").rglob("*.wav") if p.stat().st_size == len(take)]
        assert saved and saved[0].read_bytes() == take, "every byte of the performance is kept"
        assert _declare(app, path, len(take), phone(**{"X-Session-Passcode": "wrong-code"})) == 403, "refused before the upload"
        for p in ("/api/daw/human-feel/profile", "/api/daw/amp-modeler/preview", "/api/daw/collab/share", path):
            # only the head is sent: the answer comes before the body is read
            assert _declare(app, p, 1_000_001, {"Content-Type": "application/json", "X-Hypnomix": app.token}) == 413, p
        code, res = app.post("/api/daw/human-feel/profile", {"artist_id": "pad", "pad": "x" * 900_000})
        assert code == 200, "just under the limit still works"

    def test_wav_is_only_taken_on_the_collab_take_address_and_up_to_20_mb(self):
        app, shared = self.app, self.shared
        tok = {"X-Hypnomix": app.token}
        path = f"/api/daw/collab/sessions/{shared['id']}/takes"
        assert _declare(app, path, 20 * 1024 * 1024 + 1, phone()) == 413
        for p in ("/api/daw/human-feel/profile", "/api/daw/collab/share", f"/api/daw/collab/sessions/{shared['id']}/comments"):
            assert _declare(app, p, 2_000_000, dict(phone(), **tok)) in (413, 415), p

    def test_only_this_computers_page_is_the_host(self):
        app, shared = self.app, self.shared
        code, data, _ = app.raw("POST", "/api/daw/collab/share", b"{}", {"Content-Type": "application/json"}, token=False)
        assert code == 403
        path = f"/api/daw/collab/sessions/{shared['id']}"
        assert app.raw("GET", path, token=False)[0] == 403
        assert app.raw("GET", path, headers={"X-Session-Passcode": CODE}, token=False)[0] == 200
        code, data, _ = app.raw("GET", path)
        assert code == 200 and str(app.tmp) not in data.decode("utf-8"), "no folder on this computer is named"

    def test_shared_stem_plays_as_sound(self):
        app, shared = self.app, self.shared
        code, data, _ = app.raw("GET", f"/api/daw/collab/sessions/{shared['id']}")
        url = re.search(r"/api/daw/collab/sessions/[\w-]+/stems/[\w.-]+", data.decode("utf-8")).group(0)
        code, data, h = app.raw("GET", url, headers={"X-Session-Passcode": CODE}, token=False)
        assert code == 200 and h["content-type"].startswith("audio/") and data == shared["stem"]
        assert app.raw("GET", url, token=False)[0] == 403

    def test_phone_page_and_its_files_and_nothing_else(self):
        app = self.app
        code, _, h = app.raw("GET", "/daw/mobile.html?session=abc", token=False)
        assert code == 302 and h["location"] == "/daw/mobile/mobile.html?session=abc"
        code, page, h = app.raw("GET", h["location"], token=False)
        assert code == 200 and h["content-type"].startswith("text/html") and b"<html" in page.lower()
        assert app.token.encode() not in page, "the page a phone opens never carries this computer's token"
        for bad in ("../index.html", "..%2f..%2fdaw.py", "%2e%2e/%2e%2e/server.py", "/etc/passwd", "js/../../index.html", ".env", "mobile.html%00.js"):
            code, data, _ = app.raw("GET", "/daw/mobile/" + bad, token=False)
            assert code in (400, 403, 404), (bad, code)

    @cases("deep", [True, False])
    def test_phone_page_is_found_on_python_3_9(self, deep):
        """Slicing Path.parents needs Python 3.10, and the app runs on 3.9."""
        monkeypatch, tmp_path = self.monkeypatch, self.tmp_path
        from hypnomix.app import daw as DW
        monkeypatch.delenv("HYPNOMIX_COLLAB_SITE", raising=False)
        root = tmp_path / "work" / "hypnomix" / "hypnomix" / "app" / "daw"
        root.mkdir(parents=True)
        if not deep:                                           # a copy close to the top of the disk has fewer folders above it
            monkeypatch.setattr(DW, "ROOT", _Root39(Path(root.anchor) / "daw"))
            assert DW._mobile_root() is None
            return
        monkeypatch.setattr(DW, "ROOT", _Root39(root))
        assert DW._mobile_root() is None
        site = tmp_path / "work" / "ai-producer" / "sites" / "hypnomix-collab" / "public"
        site.mkdir(parents=True)
        (site / "mobile.html").write_text("<html></html>", encoding="utf-8")
        assert DW._mobile_root() == site.resolve()
        (root / "mobile").mkdir()
        (root / "mobile" / "mobile.html").write_text("<html></html>", encoding="utf-8")
        assert DW._mobile_root() == (root / "mobile").resolve(), "the copy inside the app comes first"

    def test_closing_the_app_closes_collab(self):
        monkeypatch = self.monkeypatch
        from hypnomix.app import daw as DW, daw_collab_bridge as CB
        called = []
        monkeypatch.setattr(CB, "shutdown", lambda: called.append(1))
        DW.Engine().shutdown()
        assert called


# ---------------------------------------------------------------- 7. the song's key, from the studio to a bandmate's phone


class SongKey(AppCase):
    @cases("given, shown", [
        ("C minor", "C minor"), ("  F\u266f \t Dorian ", "F# Dorian"), ("B\u266d major", "Bb major"), ("A/C# (verse)", "A/C# (verse)"),
        ("<b>G</b> major", "G major"), ("C\x00\nminor", "C minor"), ("D minor\u202e\U0001f3b8", "D minor"), ("A" * 60, "A" * 24),
        ("", ""), (None, ""), (7, ""), ({"root": "C"}, ""), (["C"], ""),
    ])
    def test_song_key_is_made_safe_and_never_guessed(self, given, shown):
        app = self.app
        code, res = app.post("/api/daw/collab/share", {"title": "Key", "key": given})
        assert code == 201 and res["session"]["key"] == shown

    def test_song_key_round_trips_to_the_phone_the_summary_and_a_restart(self):
        app = self.app
        from hypnomix.app import daw_collab_bridge as CB
        sid = app.post("/api/daw/collab/share", {"title": "River Song", "key": "C minor", "passcode": CODE})[1]["id"]
        path = f"/api/daw/collab/sessions/{sid}"
        phone_sees = lambda: app.get(path, token=False, headers={"X-Session-Passcode": CODE})[1]["session"]["key"]
        assert phone_sees() == "C minor"
        code, res = app.post(path + "/song", {"key": "E\u266d major"})
        assert code == 200 and res["key"] == "Eb major" and res["remoteUpdated"] is False
        assert phone_sees() == "Eb major"
        assert [s["key"] for s in app.get("/api/daw/collab/sessions")[1]["sessions"] if s["id"] == sid] == ["Eb major"]
        kept = json.loads(CB.get_bridge().state_file.read_text(encoding="utf-8"))["sessions"][sid]
        assert kept["key"] == "Eb major", "still there after the app restarts"
        assert app.post(path + "/song", {"key": ""})[1]["key"] == "" and phone_sees() == ""

    def test_only_the_host_changes_the_key(self):
        app, shared = self.app, self.shared
        path = f"/api/daw/collab/sessions/{shared['id']}/song"
        code, _, _ = app.raw("POST", path, b'{"key":"A major"}', {"Content-Type": "application/json", "X-Session-Passcode": CODE}, token=False)
        assert code == 403
        assert app.get(f"/api/daw/collab/sessions/{shared['id']}")[1]["session"]["key"] == ""
        assert app.post("/api/daw/collab/sessions/nope/song", {"key": "A major"})[0] == 404

    def test_song_key_reaches_the_collab_site_and_a_failure_is_said(self):
        app, monkeypatch = self.app, self.monkeypatch
        from hypnomix.app import daw_collab_bridge as CB
        seen, down = [], []

        def site(req, timeout):
            if down:
                raise urllib.error.URLError("offline")
            seen.append((req.get_method(), req.full_url, json.loads(req.data), req.get_header("X-host-token")))
            return io.BytesIO(json.dumps({"id": "ab" * 12, "hostToken": "h" * 32, "session": {}}).encode("utf-8"))
        monkeypatch.setattr(CB, "_open_remote", site)
        code, res = app.post("/api/daw/collab/share", {"title": "Far", "mode": "remote", "publishRemote": True, "key": "G major",
                                                      "remoteUrl": "https://collab.example.org"})
        assert code == 201 and seen[0][:2] == ("POST", "https://collab.example.org/api/sessions") and seen[0][2]["key"] == "G major"
        path = f"/api/daw/collab/sessions/{res['id']}/song"
        code, res = app.post(path, {"key": "D minor"})
        assert code == 200 and res["remoteUpdated"] is True
        assert seen[1] == ("PATCH", "https://collab.example.org/api/sessions/" + "ab" * 12, {"key": "D minor"}, "h" * 32)
        down.append(1)
        code, res = app.post(path, {"key": "E minor"})
        assert code == 502 and res["ok"] is False, "the page must hear that bandmates still see the old key"

    def test_the_page_sends_the_key_and_never_the_stand_in(self):
        src = code_only(text("js/app.js"))
        fn = src[src.index("function shareSongKey()"):src.index("HX.on('song-key', shareSongKey)")]
        assert "S.session._keyDefault" in fn and "songId() !== sharedSong.song" in fn
        assert "'/song'" in fn and "HX.on('collab:shared'" in fn

    @cases("session, song_key, sent", [
        ({"key": "C"}, {"scaleId": "minor", "label": "C Minor"}, "C Minor"),
        ({"key": "F# Dorian"}, None, "F# Dorian"),
        ({"key": "  <b>G\tmajor "}, None, "b G major"),
        ({"key": "A" * 60}, None, "A" * 24),
        ({"key": "C", "_keyDefault": True}, {"scaleId": "minor", "label": "C Minor"}, None),
        ({"key": "C"}, {"scaleId": "none", "label": "C Off"}, None),
        (None, {"scaleId": "minor", "label": "C Minor"}, None),
        ({"key": "Key not set"}, None, None), ({"key": "UNKNOWN"}, None, None), ({"key": ""}, None, None), ({"key": 7}, None, None),
    ])
    def test_the_first_share_carries_the_real_key_only(self, session, song_key, sent):
        src = text("js/collab_panel.js")
        fn = src[src.index("  const NO_KEY = "):src.index("  function fmtTime(")]
        info = run_node(fn + "console.log(JSON.stringify(currentSessionInfo()))", {"session": session, "songKey": song_key})
        assert info.get("key") == sent and ("key" in info) is (sent is not None)
        assert info["bpm"] == 120
        share = code_only(src[src.index("async function shareNow("):])
        assert re.search(r"Object\.assign\(\{\}, info, \{.*?api\('/share', payload\)", share, re.S), "the first request holds it"


# ---------------------------------------------------------------- 8. Auto-Mix & Master Genres


class AutoMixGenres(AppCase):
    def test_twenty_genres_and_the_slider_over_http(self):
        app = self.app
        code, res = app.get("/api/master/chain/genres")
        assert code == 200 and len(res["genres"]) == len({g["id"] for g in res["genres"]}) == 20
        assert res["human_dynamics"] == 0.8 and all(g["label"] and g["family"] and g["description"] for g in res["genres"])
        for g in res["genres"]:
            s = [app.post("/api/master/chain/genre", {"genre_id": g["id"], "human_dynamics": d})[1]["settings"] for d in (0, 0.8, 1)]
            for k in ("compression_ratio", "max_squeeze_db", "limiter_ceiling_db", "target_lufs"):
                assert s[0][k] >= s[1][k] >= s[2][k], (g["id"], k)
            assert s[0]["max_squeeze_db"] > s[2]["max_squeeze_db"], "the slider has to do something"
        assert app.post("/api/master/chain/genre", {"genre_id": "polka-core"})[0] == 404

    def test_feedback_on_a_preset_comes_back_as_something_learned(self):
        app = self.app
        who = {"artist_id": "amx", "project_id": "amx"}
        ask = lambda: app.post("/api/master/chain/genre", dict(who, genre_id="modern-rock", human_dynamics=0.8, use_profile=1))[1]
        before = ask()
        code, res = app.post("/api/daw/human-feel/feedback", dict(who, tool="automix", action_id="modern-rock", rating=-1, tags=["too_robotic"]))
        assert code == 200, res
        after = ask()
        assert after["learned"] and after["settings"]["compression_ratio"] < before["settings"]["compression_ratio"]

    def test_automix_panel_uses_the_real_addresses_and_stays_lazy(self):
        js, css = code_only(text("js/automix_genres.js")), code_only(text("css/automix_genres.css"))
        assert "'/api/master/chain/genres'" in js and "'/api/master/chain/genre'" in js
        assert "renderFeedbackBar('automix', g.id" in js
        assert re.search(r"HX\.automixGenres = \{\s*open, close, toggle", js)
        assert "document.body.append(drawer)" in js[js.index("function build()"):js.index("function render()")], "built on first open, not on load"
        assert "window.prompt" not in js and "prompt(" not in js
        assert "color-mix" not in css and css.count("{") == css.count("}")
        pal = code_only(text("js/command_palette.js"))
        assert "add('act:automixGenres', 'AI', 'Auto-Mix & Master Genres'" in pal and "HX.studioTools.automixGenres()" in pal
        assert "automixGenres: () => (HX.automixGenres ? HX.automixGenres.open()" in code_only(text("js/app.js"))


# ---------------------------------------------------------------- 9. a calmer first screen


class CalmerFirstScreen(AppCase):
    def test_listening_passes_are_asked_in_advanced_only(self):
        src = code_only(text("js/review_intake.js"))
        panel = src[src.index("function panel(opts)"):]
        simple = panel[panel.index("if (simple) {"):panel.index("return { el: root, simple };\n    }\n    root.append(")]
        assert "criticRoundsRow" not in simple and "criticRoundsRow(redraw)" in panel[len(simple):]

    def test_welcome_card_never_sits_on_the_start_screen_of_a_phone(self):
        css, js = code_only(text("css/live.css")), code_only(text("js/app.js"))
        narrow = css[css.index("@media (max-width: 1400px)"):]         # every window the card can reach the text in, phones too
        assert "border-bottom: var(--noeng-clear, 0px) solid var(--bg0)" in narrow[:narrow.index("\n}")]
        assert "setProperty('--noeng-clear'" in js and "size.observe(b)" in js

    def test_the_tools_menu_may_use_the_height_of_the_window(self):
        css = code_only(text("css/app.css"))
        rule = css[css.index(".appbar-menu-pop.tools-menu-pop {"):]
        assert "max-height: calc(100vh - 56px)" in rule[:rule.index("}")], "560px cut off the last commands without a sign of it"

    def test_wiki_covers_the_genres_and_the_phone(self):
        from hypnomix.app import masterchain
        art = REPO / "hypnomix" / "app" / "wiki" / "articles"
        genres = html.unescape((art / "45-automix-genres.html").read_text(encoding="utf-8"))
        for g in masterchain.list_automix_genres():
            assert g["label"] in genres and g["family"] in genres, g["id"]
        assert "Preserve Human Dynamics" in genres and "80%" in genres
        phone_page = (art / "44-mobile-companion.html").read_text(encoding="utf-8")
        mobile = text("mobile/mobile.html")
        for label in ("Timing Nudge", "Key not set"):
            assert label in phone_page and label in mobile, label
        assert "Latency Nudge" not in phone_page
        for word in ("Auto", "Light", "Dark", "ring around the button", "time signature"):
            assert word in phone_page, word


# ---------------------------------------------------------------- the page


class ThePage(AppCase):
    def test_index_loads_the_new_files_in_order(self):
        html = text("index.html")
        js = re.findall(r'<script src="js/([\w.-]+)"></script>', html)
        css = re.findall(r'<link rel="stylesheet" href="css/([\w.-]+)">', html)
        for name in ("human_feel.js", "amp_modeler.js", "collab_panel.js", "automix_genres.js"):
            assert js.count(name) == 1, name
        for later in ("hypnojam.js", "ask_ai_selection.js", "gen_sidebar.js", "app.js"):
            assert js.index("human_feel.js") < js.index(later), later
        assert max(js.index("amp_modeler.js"), js.index("collab_panel.js"), js.index("automix_genres.js")) < js.index("app.js")
        for name in ("human_feel.css", "amp_modeler.css", "collab_panel.css", "automix_genres.css"):
            assert css.count(name) == 1 and css.index(name) < css.index("hit_targets.css"), name

    def test_tools_menu_holds_the_new_tools_and_the_topbar_does_not(self):
        html = text("index.html")
        menu = html[html.index('id="toolsPop"'):]
        top = html[html.index('class="topbar'):html.index('id="toolsPop"')]
        app_js = code_only(text("js/app.js"))
        for bid in ("btnOptTimeTravel", "btnToolAutomixGenres", "btnToolAmpStudio", "btnToolVoiceConvert", "btnToolCollab", "btnToolHumanFeel"):
            assert html.count(f'id="{bid}"') == 1 and f'id="{bid}"' in menu and f'id="{bid}"' not in top, bid
            if bid != "btnOptTimeTravel":                      # mix_snapshots.js opens that one itself
                assert bid in app_js, bid
        assert "btnOptTimeTravel" in code_only(text("js/mix_snapshots.js"))
        assert "hxHumanFeelMount" not in top and "hxHumanFeelMount" in code_only(text("js/assistant.js"))

    def test_command_palette_opens_all_six(self):
        pal = code_only(text("js/command_palette.js"))
        block = pal[pal.index("['timeTravel'"):]
        block = block[:block.index("});\n    add(")]
        assert re.findall(r"\['(\w+)', '", block) == ["timeTravel", "ampStudio", "collab", "voiceConvert", "deepStems", "humanFeel"]
        tools = code_only(text("js/app.js"))
        tools = tools[tools.index("HX.studioTools = "):]
        for name in ("timeTravel", "ampStudio", "collab", "voiceConvert", "deepStems", "humanFeel"):
            assert re.search(r"\b%s\b\s*[(:,]" % name, tools), name

    @cases("name", ["regions.js", "slice_midi.js"])
    def test_right_click_menus_offer_deep_stems(self, name):
        src = code_only(text("js/" + name))
        assert "HX.stemSeparate.menuItems(t, c, { includeDeep: true })" in src
        assert "HX.stemSeparate.openModeSelector(t, c)" in src

    def test_assistant_and_start_screen_put_the_player_first(self):
        a, app_js = text("js/assistant.js"), text("js/app.js")
        for label in ("Match bass to my groove", "Explode drum stems", "Tone-match guitar amp", "Save Time Travel milestone",
                      "Polish mix (keep human dynamics)", "Share link for bandmate overdub"):
            assert label in a, label
        assert "HX.assistantNextSteps" in a
        assert "'Human-First AI Music Studio'" in app_js
        for src in (a, app_js):
            assert "AI molds around your human feel — your takes are never overwritten" in src

    def test_time_travel_article_names_the_shortcut_the_page_listens_for(self):
        src = code_only(text("js/mix_snapshots.js"))
        assert re.search(r"altKey && e\.shiftKey && [^\n]*e\.code === 'Comma'", src) and "'⌥⇧,'" in src
        article = (REPO / "hypnomix" / "app" / "wiki" / "articles" / "40-time-travel.html").read_text(encoding="utf-8")
        assert article.count("⌥⇧,") == 2 and "Alt+Shift+," in article
        assert "⌥⇧T" not in article and "Alt+Shift+T" not in article

    def test_theme_topbar_colours_beat_the_default_skin(self):
        """The default skin's `:root[data-emulator="default"] .topbar` used to win over Rainbow and Psychedelic."""
        css = code_only(text("css/app.css"))

        def weight(sel):
            return len(re.findall(r"[.\[:](?!:)", sel))
        rules = [(m.start(), s.strip(), m[2]) for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css)
                 for s in m[1].split(",") if re.search(r"\.topbar$", s.strip()) and "background" in m[2]]
        base = max((weight(s), at) for at, s, _ in rules if s == ':root[data-emulator="default"] .topbar')
        for theme in ("rainbow", "psychedelic"):
            mine = [(weight(s), at) for at, s, body in rules if f'data-theme="{theme}"' in s and "gradient" in body]
            assert mine and max(mine) > base, theme

    @unittest.skipIf(shutil.which("node") is None, "node is not installed")
    @cases("name", EDITED_JS)
    def test_edited_javascript_parses(self, name):
        r = subprocess.run(["node", "--check", str(DAW / "js" / name)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60))
        assert r.returncode == 0, r.stderr


# ---------------------------------------------------------------- what a real browser showed (each was also checked in Chrome)
DRAWERS = {"human_feel.js": "humanFeel", "mix_snapshots.js": "timeTravel", "amp_modeler.js": "ampModeler",
           "automix_genres.js": "automixGenres", "collab_panel.js": "collab", "ai_arranger.js": "aiArranger"}


def contrast(ink, ground):
    def light(c):
        v = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        v = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
        return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
    hi, lo = sorted((light(ink), light(ground)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class WhatARealBrowserShowed(AppCase):
    def test_an_open_top_menu_lies_above_every_studio_drawer(self):
        css = code_only(text("css/app.css"))
        menu = int(re.search(r"(?m)^\.top-pop \{[^}]*?z-index: (\d+)", css)[1])
        bar = int(re.search(r"#app \.topbar\.hx-menu-open \{ z-index: (\d+)", css)[1])
        assert "'hx-menu-open', !!bar.querySelector('.top-pop:not([hidden])')" in code_only(text("js/app.js"))
        for name in ("human_feel", "mix_snapshots", "amp_modeler", "automix_genres", "collab_panel"):
            layers = [int(z) for z in re.findall(r"z-index: (\d+)", code_only(text(f"css/{name}.css")))]
            assert min(menu, bar) > max(layers or [0]), name

    def test_opening_one_studio_drawer_closes_the_others(self):
        src = text("js/app.js")
        body = re.search(r"(?ms)^  HX\.closeOtherStudioDrawers = .*?^  \};$", src)[0]
        out = run_node("""
const open = { humanFeel: true, timeTravel: true, ampModeler: true, automixGenres: true, collab: true, aiArranger: true }, inline = { on: false };
const drawer = (n) => ({ getState: () => ({ open: open[n], inline: n === 'ampModeler' && inline.on }), state: { get open() { return open[n]; } },
  close: () => { open[n] = false; } });
for (const n of ['humanFeel', 'ampModeler', 'automixGenres', 'collab', 'aiArranger']) HX[n] = drawer(n);
HX.timeTravelDrawer = drawer('timeTravel');
%s
HX.closeOtherStudioDrawers('ampModeler');
const first = Object.keys(open).filter((n) => open[n]);
inline.on = true; open.timeTravel = true;
HX.closeOtherStudioDrawers('timeTravel');
console.log(JSON.stringify([first, Object.keys(open).filter((n) => open[n])]));
""" % body, {})
        assert out == [["ampModeler"], ["timeTravel", "ampModeler"]], "an amp built into the page is not a drawer and stays"
        for name, key in DRAWERS.items():
            assert f"if (HX.closeOtherStudioDrawers) HX.closeOtherStudioDrawers('{key}');" in code_only(text("js/" + name)), name

    def test_time_travel_on_the_practice_song_never_asks_the_app(self):
        src = text("js/snapshots.js")
        own = re.search(r"(?ms)^  function ttSessionDir\(.*?^  \}$", src)[0] + "\n" + js_function("js/snapshots.js", "usesApp")
        out = run_node("""
const S = HX.S, isLive = () => true, seen = {};
%s
HX.userMock = true; HX.engineSessionPath = '/songs/last-one'; S.session = { name: 'Practice Song' };
seen.practice = [usesApp(), ttSessionDir()];
HX.userMock = false;
seen.project = [usesApp(), ttSessionDir()];
HX.engineSessionPath = ''; S.session = null;
seen.nothing = [usesApp(), ttSessionDir()];
console.log(JSON.stringify(seen));
""" % own, {})
        assert out["practice"] == [False, ""], "the folder of the song before it must not be asked about"
        assert out["project"] == [True, "/songs/last-one"] and out["nothing"] == [False, ""]
        for asker in ("ttList", "ttCreateSnapshot", "ttRestore", "ttBranch"):
            found = re.search(r"(?ms)^  async function %s\(.*?^  \}$" % asker, src)
            assert found and found[0].index("if (usesApp())") < found[0].index("/api/daw/timetravel/"), asker
        ms = code_only(text("js/mix_snapshots.js"))
        assert "Save or open a project to track live Time Travel milestones" in ms and "Practice Preview" in ms

    def test_a_milestone_is_named_where_it_is_saved(self):
        ms = code_only(text("js/mix_snapshots.js"))
        assert "Name this milestone (optional)" in ms and "'Manual Save #'" in ms
        assert "prompt(" not in ms

    def test_drawers_take_the_keyboard_focus_and_give_it_back(self):
        for name in DRAWERS:
            src = code_only(text("js/" + name))
            assert ".focus(" in src and "opener" in src, name

    def test_shortcut_hints_in_the_tools_menu_are_not_faded(self):
        css = code_only(text("css/app.css"))
        for m in re.finditer(r"([^{}]*\.top-pop-item[^{}]*kbd[^{}]*)\{([^{}]*)\}", css):
            assert "opacity" not in m[2], m[1].strip()

    def test_amp_studio_says_the_file_limits_before_a_file_is_chosen(self):
        src = text("js/amp_modeler.js")
        limits = re.search(r"(?s)  const (?:MAX_\w+).*?const LIMITS = \{.*?\};", src)[0]
        out = run_node(limits + "\nconsole.log(JSON.stringify(LIMITS));", {})
        assert out["all"] == "Max 18 MB (.nam / ref WAV) \u00b7 10 MB cab IR"
        assert "18 MB" in out["nam"] and "18 MB" in out["ref"] and "10 MB" in out["ir"]
        assert src.count("title: LIMITS.") == 3

    def test_lit_transport_toggles_are_readable_on_warm_paper(self):
        css = code_only(text("css/app.css"))
        for sel in ("#app .topbar .top-lib-btn.on", "#btnFollow.on"):
            body = re.search(r':root\[data-theme="paper"\] %s[^{}]*\{([^{}]*)\}' % re.escape(sel), css)[1]
            ink, ground = re.search(r"(?<![-\w])color: (#\w{6})", body)[1], re.search(r"background: (#\w{6})", body)[1]
            assert contrast(ink, ground) >= 4.5, sel

    def test_outer_page_knows_every_theme_and_its_grey_one_is_readable(self):
        src = (REPO / "hypnomix" / "app" / "ui.py").read_text(encoding="utf-8")
        names = set(re.findall(r"\{ id: '([\w-]+)',\s+label: '[^']*',\s+light:", text("js/themes.js")))
        early = re.search(r"const _th = \{([^}]*)\}", src)[1]
        assert len(names) == 13 and set(re.findall(r"([\w-]+)'?:1", early)) == names
        assert set(re.findall(r"\{id:'([\w-]+)', ?label:'[^']*', ?bg:", src)) >= names

        def tokens(theme):
            line = next(ln for ln in src.splitlines() if ln.startswith(f":root[data-theme={theme}]") and "--bg0:" in ln)
            return dict(re.findall(r"--([\w-]+):(#\w{6})", line))
        grey, high = tokens("session-mid-dark"), tokens("high-contrast")
        assert grey["bg4"] == "#757575" and grey["tx0"] == "#ffffff"
        for t in (grey, high):
            assert min(contrast(t[ink], t[bg]) for ink in ("tx0", "tx1", "mute", "ink2") for bg in ("bg0", "card")) >= 4.5
        assert contrast(high["mute"], high["bg0"]) >= 7

    def test_phone_page_says_a_local_note_stays_on_the_phone(self):
        src = text("mobile/mobile.js")
        assert "Saved locally on this device (join a session to sync)" in src and "Local Feel Notes (Device Only)" in src


# ---------------------------------------------------------------- reading a hovered button


class HoveredButtons(AppCase):
    def test_hovered_buttons_are_readable_in_all_thirteen_themes(self):
        css = re.sub(r"/\*.*?\*/", "", text("css/app.css") + text("css/live_parity.css"), flags=re.S)
        names = set(re.findall(r"\{ id: '([\w-]+)',\s+label: '[^']*',\s+light:", text("js/themes.js")))
        assert len(names) == 13
        assert re.search(r"(?m)^\.btn:hover \{ background: var\(--bg4\); color: var\(--tx0\); \}", css)

        def light(c):
            v = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            v = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
            return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
        for name in sorted(names):
            tokens = {}
            for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
                if any(re.fullmatch(r'(?:html)?(?::root)?\[data-theme="%s"\]' % name, s.strip()) for s in m[1].split(",")):
                    tokens.update(re.findall(r"(--bg4|--tx0)\s*:\s*(#[0-9a-fA-F]{6})\b", m[2]))
            assert set(tokens) == {"--bg4", "--tx0"}, name
            a, b = sorted((light(tokens["--tx0"]), light(tokens["--bg4"])), reverse=True)
            assert (a + 0.05) / (b + 0.05) >= 4.5, f"{name}: {(a + 0.05) / (b + 0.05):.2f}"


# ---------------------------------------------------------------- the guides


class Guides(AppCase):
    def test_guides_name_the_switches_and_the_real_upload_limits(self):
        def article(name):
            return (REPO / "hypnomix" / "app" / "wiki" / "articles" / name).read_text(encoding="utf-8")
        for name in ("41-human-feel.html", "43-voice-conversion.html"):
            for label in ("Keep Vibrato", "Keep Breath", "Human Timing Anchor"):
                assert f"<b>{label}</b>" in article(name), (name, label)
                assert f"label: '{label}'" in text("js/human_feel.js")
        amp, js = article("42-amp-tone.html"), text("js/amp_modeler.js")
        big, ir = (re.search(r"const %s = (\d+) \* 1024 \* 1024;" % k, js)[1] for k in ("MAX_UPLOAD_BYTES", "MAX_IR_BYTES"))
        for what, size in (("Amp capture", big), ("Tone Match reference", big), ("Cabinet (impulse response)", ir)):
            assert re.search(r"<td>%s</td><td>\.\w+</td><td>%s MB</td>" % (re.escape(what), size), amp), what

    def test_copying_survives_file_names_that_are_not_utf8(self):
        """`cp` repeats a file name in its error, and a name may hold any bytes: that must not stop the plain copy."""
        tmp_path, monkeypatch = self.tmp_path, self.monkeypatch
        from hypnomix.core import cow
        seen = []

        def fake_run(cmd, **kw):
            seen.append(kw)
            text = b"cp: caf\xe9.wav: not supported".decode(kw["encoding"], kw.get("errors") or "strict")
            return cow.subprocess.CompletedProcess(cmd, 1, "", text)

        monkeypatch.setattr(cow.subprocess, "run", fake_run)
        monkeypatch.setattr(cow, "_get_clonefile", lambda: None)   # a Mac asks `cp` only when this is missing
        for system in ("darwin", "linux"):
            monkeypatch.setattr(cow.sys, "platform", system)
            src, dst = tmp_path / "a.wav", tmp_path / f"{system}.wav"
            src.write_bytes(b"sound" * 100)
            cow.clone_or_copy(src, dst)
            assert dst.read_bytes() == src.read_bytes()
        assert len(seen) == 2 and all(kw["encoding"] == "utf-8" and kw["errors"] == "replace" for kw in seen)


class NewcomerPolishRegressions(unittest.TestCase):
    def test_command_palette_honest_timetravel_subtitle_and_genre_search(self):
        pal_src = text("js/command_palette.js")
        self.assertIn("Save, restore, or branch song milestones", pal_src)
        self.assertNotIn("hear it first", pal_src)
        res = run_node(
            "globalThis.window = globalThis; globalThis.HX = HX;\n"
            "const fx = { name: 'HypnoMix Genre FX', pluginId: 'genre-fx', type: 'LV2' };\n"
            + pal_src + "\n"
            "const top = (q) => { const x = HX.commandPalette.search(q)[0]; return [x.id, x.title]; };\n"
            "const ask = () => ['genre', 'genres', 'auto mix', 'auto-mix', 'hypnomix genre fx', 'add genre', 'add hypnomix genre fx'].map(top);\n"
            "HX.browserDeviceItems = () => [{ k: 'hx', label: 'HypnoMix', item: fx }];\n"
            "HX.liveEngine = { plugins: [fx] };\n"
            "const both = ask();\n"
            "HX.browserDeviceItems = () => [];\n"          # the engine's own list alone: category Plug-in, not Device
            "console.log(JSON.stringify({ both, engineOnly: ask() }));\n",
            {},
        )
        for which, got in res.items():
            for query, (found, _title) in zip(("genre", "genres", "auto mix", "auto-mix"), got[:4]):
                self.assertEqual(found, "act:automixGenres", (which, query))
            for query, (_found, title) in zip(("hypnomix genre fx", "add genre", "add hypnomix genre fx"), got[4:]):
                self.assertEqual(title, "Add HypnoMix Genre FX", (which, query))

    def test_reopening_the_engine_on_purpose_pauses_polls_and_the_meter_stream(self):
        """Time Travel's Restore and Open Branch restart the engine: no request, no socket and no "stopped answering"."""
        res = state_refresh._run_node(
            state_refresh.LivePollingReconnectAndStartingTests("_live_harness")._live_harness()
            + r"""
            (async () => {
              const L = HX.liveEngine, count = () => [rpcCalls.length, wsInstances.length];
              HX.engineState = { state: 'running' };
              L.start(); await flush();
              const first = wsInstances[0];
              /* a poll is out when the restart begins, and fails with it */
              runTimers((t) => t.ms <= 1000); await flush();
              HX.reopening = true; L.holdStream();
              rpcImpl = async () => { throw new Error('HTTP 503'); };
              first.onclose && first.onclose();
              const before = count();
              for (let i = 0; i < 12; i++) { nowMs += 1000; runTimers(); await flush(); }
              const during = count();
              /* connected again while the flag is still up: waits, then starts at once when it is cleared */
              rpcImpl = async () => ({ rolling: false, sample: 0 });
              L.start(); await flush();
              const reconnected = count();
              HX.reopening = false; L.resume(); await flush();
              const after = count();
              /* a caller that never clears the flag cannot stop the meters for good */
              HX.reopening = true; L.holdStream(); runTimers(); await flush();
              const stuck = count();
              nowMs += 200000; runTimers(); await flush();
              console.log(JSON.stringify({ closed: first.closed, before, during, reconnected, after, stuck, late: count(),
                lost: emitted.filter((e) => e[0] === 'engine' && e[1] === 'lost').length, toasts }));
            })();
            """
        )
        self.assertTrue(res["closed"])
        self.assertEqual(res["during"], res["before"])
        self.assertEqual(res["reconnected"], res["before"])
        self.assertGreater(res["after"][0], res["before"][0])
        self.assertEqual(res["after"][1], res["before"][1] + 1)
        self.assertGreater(res["late"][0], res["stuck"][0])
        self.assertEqual((res["lost"], res["toasts"]), (0, []))

    def test_escape_and_the_time_travel_shortcut_work_on_the_start_screen(self):
        src = text("js/mix_snapshots.js")
        listener = re.search(r"(?ms)^    document\.addEventListener\('keydown', \(e\) => \{.*?^    \}\);$", src).group(0)
        res = run_node(
            "let onKey = null, splash = true, dialog = false, menu = false; const calls = [], state = { open: true };\n"
            "const document = { activeElement: null, addEventListener: (n, fn) => { onKey = fn; } };\n"
            "HX.noEngineScreen = () => splash; HX.modalOpen = () => dialog; HX.topMenuOpen = () => menu;\n"
            "const close = () => { calls.push('close'); state.open = false; }, toggle = () => calls.push('mix');\n"
            "const toggleTimeTravel = () => calls.push('timetravel');\n"
            + js_function("js/mix_snapshots.js", "isTextEditable") + listener + "\n"
            "const press = (key, code, alt) => { calls.length = 0; let stopped = false;\n"
            "  onKey({ key, code, altKey: !!alt, shiftKey: !!alt, preventDefault() { stopped = true; } }); return [calls.slice(), stopped]; };\n"
            "const out = { esc: press('Escape', 'Escape'), again: press('Escape', 'Escape'), comma: press('<', 'Comma', true), mix: press('X', 'KeyX', true) };\n"
            "state.open = true; menu = true; out.menu = press('Escape', 'Escape'); menu = false;\n"
            "dialog = true; out.dialog = press('Escape', 'Escape'); dialog = false;\n"
            "document.activeElement = { tagName: 'INPUT', type: 'text' }; out.typing = press('Escape', 'Escape'); document.activeElement = null;\n"
            "splash = false; out.song = press('X', 'KeyX', true); out.songEsc = press('Escape', 'Escape');\n"
            "console.log(JSON.stringify(out));\n",
            {},
        )
        self.assertEqual(res["esc"], [["close"], True])
        self.assertEqual(res["comma"], [["timetravel"], True])
        for quiet in ("again", "mix", "menu", "dialog", "typing"):
            self.assertEqual(res[quiet], [[], False], quiet)
        self.assertEqual(res["song"], [["mix"], True])
        self.assertEqual(res["songEsc"], [["close"], True])

    def test_one_note_is_not_one_notes(self):
        ask, gen = code_only(text("js/ask_ai_selection.js")), code_only(text("js/gen_sidebar.js"))
        lane = re.search(r"\(lane\.note_count \|\| 0\) \+ \(.*?' notes'\)", ask).group(0)
        track = re.search(r"\(\(tr\.notes && tr\.notes\.length\) \|\| 0\) \+ \(.*?' notes'\)", gen).group(0)
        res = run_node(
            f"const a = (lane) => {lane}, b = (tr) => {track};\n"
            "console.log(JSON.stringify([0, 1, 2].map((n) => [a({ note_count: n }), b({ notes: Array(n).fill(0) })]).concat([[a({}), b({})]])));\n",
            {},
        )
        self.assertEqual(res, [["0 notes"] * 2, ["1 note"] * 2, ["2 notes"] * 2, ["0 notes"] * 2])

    def test_voice_convert_modal_uses_plain_english_and_collapsible_setup_details(self):
        app_src = code_only(text("js/app.js"))
        vc = app_src[app_src.index("HX.openVoiceConvert = function"):]
        self.assertIn("optional free local voice engine", vc)
        self.assertIn("details.vc-setup", vc)
        self.assertIn("Setup instructions", vc)
        # the clip's new voice: a track with a readable name, at the clip's place, taken away by one Undo
        self.assertRegex(vc, r"addCompanionTrack\(now\.track, now\.clip,\s*\{ path: r\.output_path, name: .*' · New Voice'")
        css = code_only(text("css/live.css"))
        self.assertIn(".vc-setup", css)
        self.assertIn(".vc-setup summary", css)

    def test_timetravel_unsaved_or_no_song_never_fires_400(self):
        snap_src = text("js/snapshots.js")
        res = run_node(
            "const calls = [], toasts = [], store = {};\n"
            "globalThis.window = globalThis;\n"
            "globalThis.localStorage = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } };\n"
            "globalThis.HX = HX;\n"
            "HX.api = {\n"
            "  inApp: true,\n"
            "  get: () => { calls.push('get'); return Promise.resolve({ ok: false, error: 'should not be called' }); },\n"
            "  post: () => { calls.push('post'); return Promise.resolve({ ok: false, error: 'should not be called' }); },\n"
            "};\n"
            "HX.userMock = false;\n"
            "HX.engineSessionPath = '';\n"
            "HX.emit = () => {};\n"
            "HX.toast = (msg) => { toasts.push(msg); };\n"
            + snap_src + "\n"
            "(async () => {\n"
            "  const listRes = await HX.timeTravel.list();\n"
            "  const createRes = await HX.timeTravel.createSnapshot('manual', 'Test');\n"
            "  const restoreRes = await HX.timeTravel.restore('tt_live_1');\n"
            "  const branchRes = await HX.timeTravel.branch('tt_live_1', 'Alt');\n"
            "  console.log(JSON.stringify({ calls, toasts, listRes, createRes, restoreRes, branchRes }));\n"
            "})();\n",
            {"session": {"name": "Untitled"}},
        )
        self.assertEqual(res["calls"], [])
        self.assertIs(res["listRes"]["unsaved"], True)
        self.assertIn("Save your song first", res["listRes"]["notice"])
        for key in ("createRes", "restoreRes", "branchRes"):
            self.assertIs(res[key]["ok"], False, key)
            self.assertEqual(res[key]["code"], "session_unsaved", key)

    def test_deep_stems_guards_no_engine_screen(self):
        app_src = code_only(text("js/app.js"))
        m = re.search(r"deepStems:\s*\(role\)\s*=>\s*\{.*?\n    \},", app_src, flags=re.S)
        self.assertIsNotNone(m)
        fn_src = m.group(0).rstrip(",")
        res = run_node(
            "const opened = [], toasts = [];\n"
            "const missing = (w) => ({ missing: w });\n"
            "const findAudioClip = () => ({ track: { name: 'Verse 1 A' }, clip: { id: 'c1' } });\n"
            "HX.noEngineScreen = () => true;\n"
            "HX.toast = (msg) => { toasts.push(msg); };\n"
            "HX.stemSeparate = { openModeSelector: (t, c) => { opened.push([t, c]); return 'opened'; } };\n"
            "const tools = { " + fn_src + " };\n"
            "const ret = tools.deepStems('vocals');\n"
            "console.log(JSON.stringify({ ret, opened, toasts }));\n",
            {},
        )
        self.assertIsNone(res["ret"])
        self.assertEqual(res["opened"], [])
        self.assertTrue(any("Open a song" in t for t in res["toasts"]), res["toasts"])

    def test_explode_drum_stems_opens_on_explode_drums_and_escape_closes_it(self):
        app_src = code_only(text("js/app.js"))
        fn_src = re.search(r"deepStems:\s*\(role\)\s*=>\s*\{.*?\n    \},", app_src, flags=re.S).group(0).rstrip(",")
        res = run_node(
            "const heard = {};\nglobalThis.window = { HX };\n"
            "const node = (tag) => ({ tag, children: [], attrs: {}, listeners: {}, className: '', isConnected: true,\n"
            "  setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; },\n"
            "  addEventListener(k, f) { this.listeners[k] = f; }, focus() { document.activeElement = this; },\n"
            "  appendChild(c) { c.parentNode = this; this.children.push(c); return c; },\n"
            "  removeChild(c) { this.children = this.children.filter((x) => x !== c); c.isConnected = false; },\n"
            "  all() { return [this].concat(...this.children.map((c) => c.all())); },\n"
            "  contains(x) { return this.all().includes(x); },\n"
            "  querySelector() { return this.all().find((x) => x.className === 'hx-stem-sel-item active') || null; } });\n"
            "const from = node('button');\n"
            "globalThis.document = { body: node('body'), createElement: node, activeElement: from,\n"
            "  addEventListener: (k, f) => { heard[k] = f; }, removeEventListener: (k) => { delete heard[k]; } };\n"
            + text("js/stem_separate.js") + "\n"
            "const missing = (w) => ({ missing: w });\n"
            "const findAudioClip = () => ({ track: { name: 'Drums' }, clip: { id: 'c1', name: 'Drums', kind: 'audio' } });\n"
            "const tools = { " + fn_src + " };\n"
            "const pressed = (el) => el.all().filter((x) => x.attrs['aria-pressed'] === 'true').map((x) => x.attrs['data-mode']);\n"
            "const drums = pressed(tools.deepStems('drums')), focus = document.activeElement.attrs['data-mode'];\n"
            "heard.keydown({ key: 'Escape', preventDefault() {}, stopPropagation() {} });\n"
            "const left = document.body.children.length, back = document.activeElement === from, still = Object.keys(heard);\n"
            "const plain = pressed(tools.deepStems());\n"
            "console.log(JSON.stringify({ drums, focus, left, back, still, plain }));\n",
            {},
        )
        self.assertEqual(res, {"drums": ["drum_explode"], "focus": "drum_explode", "left": 0, "back": True, "still": [], "plain": ["4stem"]})

    def test_stem_picker_overflow_guard_and_amp_rigs_tablet_grid(self):
        snap_css = code_only(text("css/mix_snapshots.css"))
        m_pop = re.search(r"\.hx-stem-picker-popover\s*\{([^}]*)\}", snap_css, flags=re.S)
        self.assertIsNotNone(m_pop)
        pop_body = m_pop.group(1)
        self.assertIn("max-height: calc(100vh - 88px)", pop_body)
        self.assertIn("overflow-y: auto", pop_body)

        amp_css = code_only(text("css/amp_modeler.css"))
        m_tab = re.search(
            r"@media\s*\(max-width:\s*820px\)\s*\{\s*\.hx-amp-rigs\s*\{([^}]*)\}\s*\}",
            amp_css,
            flags=re.S,
        )
        self.assertIsNotNone(m_tab)
        self.assertIn("grid-template-columns: repeat(3, minmax(0, 1fr))", m_tab.group(1))

    def test_human_feel_raf_coalescing_and_sync_top_menu_layer(self):
        hf_js = code_only(text("js/human_feel.js"))
        self.assertIn("scheduleKeepMarks(pct)", hf_js)
        self.assertIn("window.requestAnimationFrame", hf_js)

        app_js = code_only(text("js/app.js"))
        self.assertIn("HX.syncTopMenuLayer = syncTopMenuLayer", app_js)
        self.assertIn("syncTopMenuLayer()", app_js)
