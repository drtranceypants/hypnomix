"""Tests for the HypnoDAW share bridge, the phone page's wire format, and the collab site's static files."""

from __future__ import annotations

import base64
import contextlib
import functools
import http.client
import importlib.util
import io
import json
import math
import os
import re
import shutil
import socket
import stat
import struct
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from hypnomix.app import daw_collab_bridge as bridge_mod
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)
from tests._fixtures import FixtureCase, Patches, cases

HYPNOMIX_ROOT = Path(__file__).resolve().parents[1]
DAW_JS = HYPNOMIX_ROOT / "hypnomix/app/daw/js"
DAW_CSS = HYPNOMIX_ROOT / "hypnomix/app/daw/css"
API = "/api/daw/collab"
CODE = "studio-99"


def _find_collab_site() -> Path | None:
    """The collab site lives in another repository: HYPNOMIX_COLLAB_SITE, or a checkout beside this one."""
    env = os.environ.get("HYPNOMIX_COLLAB_SITE")
    places = [Path(env).expanduser()] if env else [
        parent / "ai-producer/sites/hypnomix-collab" for parent in list(HYPNOMIX_ROOT.parents)[:3]
    ]
    return next((p for p in places if (p / "public/mobile.html").is_file()), None)


COLLAB_SITE = _find_collab_site()
needs_site = unittest.skipIf(
    COLLAB_SITE is None,
    "hypnomix-collab site not found: set HYPNOMIX_COLLAB_SITE or check it out beside this repository",
)
needs_node = unittest.skipIf(shutil.which("node") is None, "node is not installed")


def _wav(frames: int = 64, sample_rate: int = 48000, channels: int = 1) -> bytes:
    size = frames * channels * 3
    return struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + size, b"WAVE", b"fmt ", 16, 1, channels, sample_rate,
                       sample_rate * channels * 3, channels * 3, 24, b"data", size) + b"\x00" * size


class _Engine:
    """Answers like the real engine: errors come back inside a normal reply."""

    def __init__(self, *, fail: bool = False, empty: bool = False) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail, self.empty = fail, empty

    def call(self, method: str, params: dict[str, Any], timeout: float = 15.0) -> dict[str, Any]:
        self.calls.append((params["name"], params["arguments"]))
        if self.fail:
            return {"isError": True, "content": [{"type": "text", "text": "no session"}]}
        if params["name"] == "session_get_info":
            return {"structuredContent": {"sampleRate": 48000}}
        return {"structuredContent": {"imported": [] if self.empty else [{"trackId": "42"}]}}


class CollabCase(FixtureCase):
    @functools.cached_property
    def mgr(self) -> Any:
        self.monkeypatch.setattr(bridge_mod, "LAN_GUEST_BIND", "127.0.0.1")   # nothing leaves this computer, except in the live test
        m = bridge_mod.CollabBridgeManager(state_dir=self.tmp_path / "state", exports_root=self.tmp_path / "exports",
                                           remote_base_url="https://collab.example.org")
        self.addCleanup(m.stop_lan_guest_server)
        return m

    @functools.cached_property
    def wifi(self) -> tuple[str, str]:
        """(address, session id) of a Studio Wi-Fi session with a passcode."""
        res = _share(self.mgr, mode="lan", passcode=CODE)
        return f"http://127.0.0.1:{self.mgr.lan_guest_port()}", res["id"]


def _share(mgr: Any, **body: Any) -> dict[str, Any]:
    code, res = bridge_mod.handle_post(f"{API}/share", {"title": "Jam", "lanHost": "192.168.1.50", **body},
                                       bridge=mgr, host_context=True)
    assert code == 201, res
    return res


def _get(mgr: Any, path: str, query: Any = None, **kw: Any) -> tuple[int, dict[str, Any]]:
    return bridge_mod.handle_get(f"{API}{path}", query or {}, bridge=mgr, **kw)


def _post(mgr: Any, path: str, body: Any = None, **kw: Any) -> tuple[int, dict[str, Any]]:
    return bridge_mod.handle_post(f"{API}{path}", body, bridge=mgr, **kw)


def _phone_headers(**extra: str) -> dict[str, str]:
    """What mobile.js sends with a take."""
    return {"Content-Type": "audio/wav", "X-Session-Passcode": CODE, "X-Performer-Name": "Zo%C3%AB",
            "X-Track-Name": "Harmony%20Vox", "X-Start-Sec": "12.5", "X-Duration-Sec": "4.2", "X-Offset-Ms": "18",
            "X-Sample-Rate": "48000", "X-Channels": "1", "X-Aligned-Bar1": "true", **extra}


class RemoteLinks(FixtureCase):
    @cases("env,want", [
        ({}, "https://hypnomix-collab.pages.dev"),
        ({"HYPNOMIX_COLLAB_SITE": "https://band.example.org/"}, "https://band.example.org"),
        ({"HYPNOMIX_COLLAB_SITE": "/srv/sites/hypnomix-collab"}, "https://hypnomix-collab.pages.dev"),
        ({"HYPNOMIX_COLLAB_SITE": "https://band.example.org", "HYPNODAW_COLLAB_URL": "https://first.example.org"}, "https://first.example.org"),
    ])
    def test_remote_links_go_to_the_live_site_unless_told_otherwise(self, env: dict[str, str], want: str) -> None:
        monkeypatch = self.monkeypatch
        for name in ("HYPNOMIX_COLLAB_SITE", "HYPNODAW_COLLAB_URL"):
            monkeypatch.delenv(name, raising=False)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        assert bridge_mod._default_remote_url() == want


# ---- QR ----


class QrCode(FixtureCase):
    def test_qr_matrix_and_svg_generation(self) -> None:
        url = "http://192.168.1.42:8765/daw/mobile.html?session=abcdef123456&mode=lan"
        grid = bridge_mod.encode_qr_matrix(url)
        n = len(grid)
        assert n >= 21 and (n - 17) % 4 == 0 and all(len(row) == n for row in grid)
        for i in range(7):
            assert grid[0][i] and grid[6][i] and grid[i][0] and grid[i][6]
        assert grid[3][3]
        with self.assertRaises(ValueError):
            bridge_mod.generate_qr_svg("x" * 250)

    def test_qr_svg_is_valid_xml_even_with_markup_in_the_address(self) -> None:
        for text in ("https://a.example/mobile.html?session=1&mode=lan", "https://a.example/?q=\"><script>'&lt;"):
            root = ET.fromstring(bridge_mod.generate_qr_svg(text, size=240))
            assert root.tag == "{http://www.w3.org/2000/svg}svg"
            assert root.attrib["width"] == "240"
            assert root.attrib["aria-label"] == f"QR Code for {text}"

    @cases("length", [10, 40, 70, 100, 130, 150, 190])
    def test_qr_format_information_matches_the_standard_in_both_copies(self, length: int) -> None:
        grid = bridge_mod.encode_qr_matrix("x" * length)
        n = len(grid)
        # ISO/IEC 18004 figure 25, most significant bit first
        copy1 = [(8, c) for c in (0, 1, 2, 3, 4, 5, 7, 8)] + [(r, 8) for r in (7, 5, 4, 3, 2, 1, 0)]
        copy2 = [(n - 1 - i, 8) for i in range(7)] + [(8, n - 8 + i) for i in range(8)]
        words = [int("".join("1" if grid[r][c] else "0" for r, c in cells), 2) for cells in (copy1, copy2)]
        level_l = {0x77C4, 0x72F3, 0x7DAA, 0x789D, 0x662F, 0x6318, 0x6C41, 0x6976}   # the standard's table for level L
        assert words[0] == words[1] and words[0] in level_l
        assert grid[n - 8][8], "the always-dark module"


# ---- sharing, passcodes and who may ask ----


class SharingAndPasscodes(CollabCase):
    def test_share_links_say_honestly_what_each_connection_can_do(self) -> None:
        mgr = self.mgr
        code, err = _post(mgr, "/share", {"passcode": "123"}, host_context=True)
        assert code == 400 and "6 characters" in err["error"]

        lan = _share(mgr, title="Willow Acoustic", bpm=118, mode="lan", passcode=CODE)
        port = mgr.lan_guest_port()
        assert port and lan["mobileUrl"].startswith(f"http://192.168.1.50:{port}/daw/mobile.html?session=")
        assert lan["session"]["lanPort"] == port and lan["remoteUrl"] == ""
        assert lan["mobileUrl"].endswith("&mode=lan")
        assert CODE not in json.dumps(lan)
        assert lan["connection"]["canRecord"] is False
        assert "microphone" in lan["connection"]["note"] and "Remote Bandmates" in lan["connection"]["note"]

        remote = _share(mgr, title="Neon Nights", mode="remote")
        assert remote["mobileUrl"].startswith("https://collab.example.org/mobile.html?session=")
        assert remote["connection"]["canRecord"] is True
        assert remote["remotePublished"] is False and "won't open" in remote["warning"]
        assert remote["lanUrl"] == "", "no Wi-Fi address that nothing answers"

    def test_recording_works_unless_wi_fi_is_asked_for(self) -> None:
        """A request without a mode is remote (HTTPS), and only a Wi-Fi link opens anything on the network. The panel starts with Wi-Fi."""
        mgr = self.mgr
        for body in ({}, {"mode": ""}, {"mode": "remote"}, {"mode": "something else"}):
            assert _share(mgr, **body)["mode"] == "remote"
        assert mgr.lan_guest_port() == 0
        js = (DAW_JS / "collab_panel.js").read_text(encoding="utf-8")
        assert re.search(r"^    mode: 'lan',", js, re.M)
        shell = js[js.index("const SHELL"):]
        assert shell.index('data-collab-mode="lan"') < shell.index('data-collab-mode="remote"')

    def test_passcode_bypass_is_closed(self) -> None:
        mgr = self.mgr
        sid = _share(mgr, title="Secret Song", passcode=CODE)["id"]
        assert _post(mgr, f"/sessions/{sid}/comments", {"text": "private lyric idea", "passcode": CODE})[0] == 201
        assert _post(mgr, f"/sessions/{sid}/takes", _wav(), headers=_phone_headers())[0] == 201

        code, listing = _get(mgr, "/sessions")
        text = json.dumps(listing)
        assert code == 200 and listing["sessions"][0]["requiresPasscode"] is True
        for secret in ("private lyric idea", "comments", "takes", "Harmony", sid):
            assert secret not in text
        assert sid not in json.dumps(_get(mgr, "/status")[1])
        assert _get(mgr, "/sessions", host_context=True)[1]["sessions"][0]["id"] == sid

        for path in (f"/sessions/{sid}", f"/sessions/{sid}/comments", f"/sessions/{sid}/presence"):
            assert _get(mgr, path)[0] == 403
            assert _get(mgr, path, {"passcode": CODE})[0] == 403, "a passcode in the address is not read"
            assert _get(mgr, path, headers={"X-Session-Passcode": "wrong-one"})[0] == 403
            assert _get(mgr, path, headers={"x-session-passcode": CODE})[0] == 200

    def test_share_poll_and_watch_are_for_the_studio_computer_only(self) -> None:
        mgr = self.mgr
        sid = _share(mgr, passcode=CODE)["id"]
        engine = _Engine()
        for path, body in (("/share", {"title": "x"}), ("/poll", {"sessionId": sid}), ("/watch", {"sessionId": sid}),
                           ("/watch", {"sessionId": sid, "action": "stop"}), ("/poll", {"sessionId": sid, "passcode": CODE})):
            code, res = _post(mgr, path, body, engine=engine)
            assert code == 403 and "session" not in res, path
            assert _post(mgr, path, body, engine=engine, headers={"X-Host-Token": "guess"})[0] == 403
        assert engine.calls == []
        token = mgr._host_tokens[sid]
        assert _post(mgr, "/poll", {"sessionId": sid}, headers={"X-Host-Token": token})[0] == 200

    def test_passcode_is_tidied_the_same_way_when_set_and_when_checked(self) -> None:
        mgr = self.mgr
        sid = _share(mgr, passcode=f"  {CODE} ")["id"]
        for typed in (CODE, f" {CODE}  "):
            assert _get(mgr, f"/sessions/{sid}", headers={"X-Session-Passcode": typed})[0] == 200
        code, res = _post(mgr, "/share", {"passcode": "пароль-123"}, host_context=True)
        assert code == 400 and "English letters" in res["error"]

    def test_wrong_passcodes_are_slowed_down_per_device_and_overall(self) -> None:
        mgr, monkeypatch = self.mgr, self.monkeypatch
        clock = [1000.0]
        monkeypatch.setattr(bridge_mod.time, "monotonic", lambda: clock[0])
        monkeypatch.setattr(bridge_mod, "PBKDF2_ROUNDS", 10)
        sid = _share(mgr, passcode=CODE)["id"]

        def attempt(code: str, addr: str) -> tuple[int, dict[str, Any]]:
            return _get(mgr, f"/sessions/{sid}", headers={"X-Session-Passcode": code}, client_addr=addr)

        for _ in range(bridge_mod.FREE_FAILS):
            assert attempt("nope-nope", "10.0.0.7")[0] == 403
        code, res = attempt(CODE, "10.0.0.7")
        assert code == 429 and res["retryAfterSec"] >= 1, "even the right passcode has to wait"
        assert attempt(CODE, "10.0.0.8")[0] == 200, "another phone is unaffected"
        clock[0] += res["retryAfterSec"] + 1
        assert attempt(CODE, "10.0.0.7")[0] == 200

        for i in range(bridge_mod.SESSION_FREE_FAILS):
            attempt("nope-nope", f"10.0.1.{i}")
        assert attempt("nope-nope", "10.0.2.1")[0] == 429, "changing address does not give endless tries"

    def test_others_wrong_guesses_never_lock_out_somebody_with_the_passcode(self) -> None:
        mgr, monkeypatch = self.mgr, self.monkeypatch
        clock = [1000.0]
        monkeypatch.setattr(bridge_mod.time, "monotonic", lambda: clock[0])
        monkeypatch.setattr(bridge_mod, "PBKDF2_ROUNDS", 10)
        sid = _share(mgr, passcode=CODE)["id"]

        def attempt(code: str, addr: str) -> int:
            return _get(mgr, f"/sessions/{sid}", headers={"X-Session-Passcode": code}, client_addr=addr)[0]

        # 40 wrong guesses, from 8 addresses so that they all count
        for i in range(40):
            assert attempt(f"wrong-{i}", f"10.0.9.{i // 5}") == 403
        # (a) guessing goes on being slowed down, from a used address and from new ones
        assert attempt("wrong-again", "10.0.9.0") == 429
        assert attempt(CODE, "10.0.9.0") == 429, "not even told whether it was right"
        for n in (1, 2, 3):
            assert attempt("wrong-again", f"10.0.8.{n}") == 429
            assert attempt("wrong-again", f"10.0.8.{n}") == 429
        # (b) a bandmate with the passcode comes in at the first try, first visit or not, and stays in
        for _ in range(3):
            assert attempt(CODE, "10.0.0.50") == 200
        mgr._pass_ok.clear()                                     # as after a restart: the full check, not the quick one
        assert attempt(CODE, "10.0.0.51") == 200
        # (c) wrong tries are forgotten after the window
        clock[0] += bridge_mod.FAIL_TTL_SEC + 1
        for _ in range(bridge_mod.FREE_FAILS):
            assert attempt("wrong-again", "10.0.9.0") == 403, "a fresh start, not a wait"
        recent = [t for times, _ in mgr._fails.values() for t in times]
        assert mgr._fails[(sid, "*")][0] == (clock[0],) * bridge_mod.FREE_FAILS and min(recent) < clock[0]

    def test_a_typo_during_somebody_elses_attack_costs_its_own_short_wait(self) -> None:
        mgr, monkeypatch = self.mgr, self.monkeypatch
        clock = [1000.0]
        monkeypatch.setattr(bridge_mod.time, "monotonic", lambda: clock[0])
        monkeypatch.setattr(bridge_mod, "PBKDF2_ROUNDS", 10)
        sid = _share(mgr, passcode=CODE)["id"]

        def attempt(code: str, addr: str) -> tuple[int, dict[str, Any]]:
            return _get(mgr, f"/sessions/{sid}", headers={"X-Session-Passcode": code}, client_addr=addr)

        for i in range(bridge_mod.SESSION_FREE_FAILS + 15):
            attempt("nope-nope", f"10.0.1.{i}")
        assert mgr._fails[(sid, "*")][1] - clock[0] == bridge_mod.MAX_BACKOFF_SEC
        code, res = attempt("studio-98", "10.0.0.7")
        assert (code, res["retryAfterSec"]) == (429, 2), "the bandmate's own wait, not the attacker's five minutes"
        assert attempt(CODE, "10.0.0.7")[1]["retryAfterSec"] == 2
        clock[0] += res["retryAfterSec"]
        assert attempt(CODE, "10.0.0.7")[0] == 200, "and what it said is true"

    def test_wrong_tries_age_out_one_by_one_and_memory_stays_bounded(self) -> None:
        mgr, monkeypatch = self.mgr, self.monkeypatch
        clock = [1000.0]
        monkeypatch.setattr(bridge_mod.time, "monotonic", lambda: clock[0])
        monkeypatch.setattr(bridge_mod, "PBKDF2_ROUNDS", 1)
        sid = _share(mgr, passcode=CODE)["id"]

        def wrong(addr: str) -> int:
            return _get(mgr, f"/sessions/{sid}", headers={"X-Session-Passcode": "nope-nope"}, client_addr=addr)[0]

        # A typo every ten minutes never adds up to a wait
        for _ in range(30):
            assert wrong("10.0.0.7") == 403
            clock[0] += 600
        for i in range(5002):
            wrong(f"address-{i}")
        assert len(mgr._fails[(sid, "*")][0]) <= bridge_mod.SESSION_FREE_FAILS + 16
        clock[0] += bridge_mod.FAIL_TTL_SEC + 1
        wrong("10.0.0.8")
        assert len(mgr._fails) <= 3, "old entries are thrown away"

    @cases("salt", ["zz", "abc", 7, ["aa"]])
    def test_a_damaged_salt_refuses_instead_of_breaking(self, salt: Any) -> None:
        mgr = self.mgr
        sid = _share(mgr, passcode=CODE)["id"]
        token = mgr._host_tokens[sid]
        mgr._sessions[sid].update(hostTokenSalt=salt, passcodeSalt=salt)
        assert mgr.is_host_token(sid, token) is False
        assert _get(mgr, f"/sessions/{sid}", headers={"X-Session-Passcode": CODE, "X-Host-Token": token})[0] == 403

    def test_passcode_hash_is_salted_pbkdf2(self) -> None:
        mgr = self.mgr
        a, b = _share(mgr, passcode=CODE)["id"], _share(mgr, passcode=CODE)["id"]
        sa, sb = mgr._sessions[a], mgr._sessions[b]
        assert sa["passcodeHash"] != sb["passcodeHash"]
        assert sa["passcodeHash"] == bridge_mod.hashlib.pbkdf2_hmac(
            "sha256", CODE.encode(), bytes.fromhex(sa["passcodeSalt"]), bridge_mod.PBKDF2_ROUNDS).hex()
        assert bridge_mod.PBKDF2_ROUNDS >= 100_000


# ---- refusing bad values ----


class BadValues(CollabCase):
    @cases("url", [
        "file:///etc/passwd", "javascript:alert(1)", "data:text/html,x", "ftp://a.example", "//a.example", "https://",
        "https://user:pw@a.example", "https://a.example/?x=1", "https://a.example/ x", "https://a.example:99999",
        "http://collab.example.org", "http://192.168.1.50:8788", "http://localhost.example.org", "http://127.0.0.1.example.org",
    ])
    def test_remote_url_must_be_https(self, url: str) -> None:
        mgr = self.mgr
        code, res = _post(mgr, "/share", {"mode": "remote", "remoteUrl": url}, host_context=True)
        assert code == 400 and ("https://" in res["error"] or "network address" in res["error"])

    def test_plain_http_is_fine_on_this_computer_only(self) -> None:
        mgr, monkeypatch = self.mgr, self.monkeypatch
        for url in ("http://127.0.0.1:8788", "http://localhost:8788", "http://[::1]:8788", "http://localhost"):
            assert bridge_mod.validate_remote_url(url + "/") == url

        # A session kept from an older version with an http:// site: its host token is not sent there
        sid = _share(mgr)["id"]
        mgr._sessions[sid].update(remoteBaseUrl="http://collab.example.org", remotePublished=True)
        sent = []
        monkeypatch.setattr(bridge_mod, "_open_remote", lambda *a, **k: sent.append(a) or io.BytesIO(b"{}"))
        code, res = _post(mgr, "/poll", {"sessionId": sid}, host_context=True)
        assert sent == [], "sent over plain http"
        assert code == 200 and "https://" in res["remoteError"]

    @cases("host", ["evil.example/path", "a b", "http://1.2.3.4", "1.2.3.4:80", "999.1.1.1", "<script>"])
    def test_lan_host_must_be_an_address_or_a_name(self, host: str) -> None:
        mgr = self.mgr
        assert _post(mgr, "/share", {"mode": "lan", "lanHost": host}, host_context=True)[0] == 400
        assert mgr.lan_guest_port() == 0

    def test_lan_host_accepts_names_and_says_no_to_ipv6(self) -> None:
        mgr = self.mgr
        url = _share(mgr, mode="lan", lanHost="studio-mac.local")["lanUrl"]
        assert url.startswith(f"http://studio-mac.local:{mgr.lan_guest_port()}/")
        code, res = _post(mgr, "/share", {"mode": "lan", "lanHost": "fe80::1"}, host_context=True)
        assert code == 400 and "IPv4" in res["error"], "the Wi-Fi server answers on IPv4: no link that can't open"

    @cases("bad", [math.inf, -math.inf, math.nan, "inf", "nan", "1e999", "soon", [], True])
    def test_numbers_that_are_not_finite_are_refused(self, bad: Any) -> None:
        mgr = self.mgr
        sid = _share(mgr)["id"]
        s = f"/sessions/{sid}"
        b64 = base64.b64encode(_wav()).decode("ascii")
        for path, body in ((f"{s}/comments", {"text": "x", "timeSec": bad}), (f"{s}/comments", {"text": "x", "bar": bad}),
                           (f"{s}/presence", {"playheadSec": bad}), (f"{s}/takes", {"wavBase64": b64, "startSec": bad})):
            code, res = _post(mgr, path, body)
            assert code == 400, (path, body)
            assert "Infinity" not in json.dumps(res) and "NaN" not in json.dumps(res)
        assert _post(mgr, f"{s}/takes", _wav(), headers=_phone_headers(**{"X-Start-Sec": str(bad)}))[0] == 400
        json.dumps(_get(mgr, s)[1], allow_nan=False)
        assert "Infinity" not in mgr.state_file.read_text(encoding="utf-8")

    def test_remote_failures_never_show_internal_details(self) -> None:
        mgr, monkeypatch = self.mgr, self.monkeypatch
        def boom(req: Any, timeout: float) -> Any:
            assert not mgr._lock._is_owned(), "no lock may be held during network calls"
            raise urllib.error.URLError("/Users/someone/secret/path refused")

        monkeypatch.setattr(bridge_mod, "_open_remote", boom)
        code, res = _post(mgr, "/share", {"mode": "remote", "publishRemote": True}, host_context=True)
        assert code == 502 and "secret" not in json.dumps(res) and "internet connection" in res["error"]
        assert mgr._sessions == {}, "a session that could not be published leaves nothing behind"


# ---- comments, presence and markers ----


class CommentsPresenceAndMarkers(CollabCase):
    def test_presence_comments_markers_and_feedback(self) -> None:
        mgr = self.mgr
        sid = _share(mgr, title="Live Band Take", bpm=122)["id"]
        before = mgr.state_file.read_bytes()
        code, res = _post(mgr, f"/sessions/{sid}/presence",
                          {"clientId": "ios_maya", "name": "Maya", "device": "ios", "state": "recording", "playheadSec": 18.5})
        assert code == 200 and res["activeCount"] == 1 and res["peers"][0]["state"] == "recording"
        assert mgr.state_file.read_bytes() == before, "a heartbeat must not rewrite the state file"

        code, res = _post(mgr, f"/sessions/{sid}/comments", {"kind": "marker", "label": "Chorus Drop", "timeSec": 30.0, "bar": 16})
        assert code == 201 and res["markers"][0]["label"] == "Chorus Drop"
        assert _post(mgr, f"/sessions/{sid}/comments", {"kind": "ai-feedback", "rating": "nope"})[0] == 400
        for pill in ("keep-my-feel", "too-robotic", "love-it"):
            code, res = _post(mgr, f"/sessions/{sid}/comments", {"kind": "ai-feedback", "rating": pill, "timeSec": 24.0})
            assert code == 201 and res["comment"]["rating"] == pill
        code, res = _get(mgr, f"/sessions/{sid}/comments", {"kind": "ai-feedback"})
        assert code == 200 and len(res["comments"]) == 3

    def test_only_whoever_wrote_a_note_or_the_host_can_change_it(self) -> None:
        mgr = self.mgr
        sid = _share(mgr)["id"]
        path = f"{API}/sessions/{sid}/comments"
        zoe, max_ = {"X-Client-Token": "a" * 32}, {"X-Client-Token": "b" * 32}
        note = _post(mgr, f"/sessions/{sid}/comments", {"text": "louder?", "clientId": "zoe"}, headers=zoe)[1]["comment"]
        mark = _post(mgr, f"/sessions/{sid}/comments", {"kind": "marker", "label": "Bridge", "timeSec": 9}, headers=zoe)[1]["marker"]
        anon = _post(mgr, f"/sessions/{sid}/comments", {"text": "no name"})[1]["comment"]
        assert "ownerHash" not in json.dumps([note, mark, _get(mgr, f"/sessions/{sid}")[1], _get(mgr, f"/sessions/{sid}/comments")[1]])
        kept = mgr.state_file.read_text(encoding="utf-8")
        assert "ownerHash" in kept and "a" * 32 not in kept

        def change(item: dict[str, Any], headers: Any, *, delete: bool = False, **body: Any) -> tuple[int, dict[str, Any]]:
            return bridge_mod.handle_note_change(path, {"id": item["id"], **body}, delete=delete, bridge=mgr, headers=headers)

        for headers in (max_, {}, {"X-Client-Token": "short"}):
            assert change(note, headers, text="hacked", clientId="zoe")[0] == 403
            assert change(note, headers, delete=True)[0] == 403
            assert change(anon, headers, delete=True)[0] == 403, "a note nobody can prove is theirs belongs to the host"
        code, res = change(note, zoe, text="softer <b>", resolved=True)
        assert code == 200 and res["comment"]["resolved"] is True and res["comment"]["text"].startswith("softer")
        assert change(mark, zoe, kind="marker", label="Outro", timeSec=20)[1]["marker"]["timeSec"] == 20
        assert change(mark, zoe, kind="marker", timeSec="nan")[0] == 400
        assert change(note, zoe, delete=True)[1]["comments"][0]["id"] == anon["id"]
        assert change(note, zoe, delete=True)[0] == 404
        assert change(anon, {"X-Host-Token": mgr._host_tokens[sid]}, delete=True)[1]["comments"] == []

    def test_state_file_is_private_and_holds_no_plain_secrets(self) -> None:
        mgr, tmp_path = self.mgr, self.tmp_path
        sid = _share(mgr, passcode=CODE)["id"]
        token = mgr._host_tokens[sid]
        _post(mgr, f"/sessions/{sid}/presence", {"clientId": "ios_maya", "name": "Maya", "passcode": CODE})
        _post(mgr, f"/sessions/{sid}/comments", {"text": "hi", "passcode": CODE})
        text = mgr.state_file.read_text(encoding="utf-8")
        for secret in (CODE, token, "ios_maya"):
            assert secret not in text
        if os.name == "posix":
            assert stat.S_IMODE(mgr.state_file.stat().st_mode) == 0o600
        assert not list(mgr.state_dir.glob("*.tmp"))
        again = bridge_mod.CollabBridgeManager(state_dir=tmp_path / "state", exports_root=tmp_path / "exports")
        assert again.is_host_token(sid, token) and not again.is_host_token(sid, token + "x")
        assert _get(again, f"/sessions/{sid}", headers={"X-Session-Passcode": CODE})[0] == 200

    def test_the_state_file_follows_hypnomix_home(self) -> None:
        tmp_path, monkeypatch = self.tmp_path, self.monkeypatch
        monkeypatch.setenv("HOME", str(tmp_path / "me"))
        monkeypatch.setenv("USERPROFILE", str(tmp_path / "me"))  # Windows
        monkeypatch.setenv("HYPNOMIX_HOME", str(tmp_path / "other"))
        assert bridge_mod.CollabBridgeManager(exports_root=tmp_path).state_file == tmp_path / "other/collab_sessions.json"
        for unset in ("", "  "):
            monkeypatch.setenv("HYPNOMIX_HOME", unset)
            assert bridge_mod.CollabBridgeManager(exports_root=tmp_path).state_dir == tmp_path / "me/.hypnomix"

    def test_unreadable_state_file_is_kept_not_overwritten(self) -> None:
        tmp_path = self.tmp_path
        (tmp_path / "collab_sessions.json").write_text("{broken", encoding="utf-8")
        m = bridge_mod.CollabBridgeManager(state_dir=tmp_path, exports_root=tmp_path / "exports")
        _share(m)
        assert [p.read_text(encoding="utf-8") for p in tmp_path.glob("collab_sessions.unreadable-*.json")] == ["{broken"]


# ---- takes: phone -> bridge -> new track ----


class Takes(CollabCase):
    def test_phone_take_as_raw_wav_with_passcode_header_round_trip(self) -> None:
        mgr, tmp_path = self.mgr, self.tmp_path
        sid = _share(mgr, title="River Song", bpm=110, passcode=CODE)["id"]
        wav = _wav(frames=128)
        assert _post(mgr, f"/sessions/{sid}/takes", wav, headers=_phone_headers(**{"X-Session-Passcode": ""}))[0] == 403
        code, res = _post(mgr, f"/sessions/{sid}/takes", wav, headers=_phone_headers())
        assert code == 201, res
        take = res["take"]
        assert take["performerName"] == "Zoë" and take["trackName"] == "Harmony Vox"
        assert take["startSec"] == 0.0 and take["punchInSec"] == 12.5 and take["alignedToBar1"] is True
        assert "localPath" not in json.dumps(res) and str(tmp_path) not in json.dumps(res)
        saved = tmp_path / "exports" / "River_Song" / "overdubs" / take["fileName"]
        assert saved.read_bytes() == wav

        engine = _Engine()
        code, polled = _post(mgr, "/poll", {"sessionId": sid}, engine=engine, host_context=True)
        assert code == 200 and polled["newCount"] == 1 and polled["pendingCount"] == 0
        assert [name for name, _ in engine.calls] == ["session_import_audio"]
        args = engine.calls[0][1]
        assert args["paths"] == [str(saved)] and args["mode"] == "new_tracks"
        assert args["position_samples"] == 0, "the file already starts at bar 1: adding the punch-in again would shift it"
        assert polled["dropped"][0]["startSec"] == 0.0
        assert "localPath" not in json.dumps(polled) and str(tmp_path) not in json.dumps(polled)
        assert _post(mgr, "/poll", {"sessionId": sid}, engine=engine, host_context=True)[1]["newCount"] == 0

    def test_take_as_json_and_a_take_that_is_not_aligned_lands_at_its_start(self) -> None:
        mgr = self.mgr
        sid = _share(mgr)["id"]
        b64 = base64.b64encode(_wav()).decode("ascii")
        assert _post(mgr, f"/sessions/{sid}/takes", {"wavBase64": base64.b64encode(b"<script>").decode()})[0] == 415
        assert _post(mgr, f"/sessions/{sid}/takes", {"wavBase64": "***"})[0] == 400
        assert _post(mgr, f"/sessions/{sid}/takes", {})[0] == 400
        code, res = _post(mgr, f"/sessions/{sid}/takes", {"wavBase64": b64, "startSec": 9.0, "barAligned": True})
        assert code == 201 and res["take"]["startSec"] == 0.0
        code, res = _post(mgr, f"/sessions/{sid}/takes", {"wavBase64": b64, "startSec": 2.5})
        assert code == 201 and res["take"]["startSec"] == 2.5
        engine = _Engine()
        _post(mgr, "/poll", {"sessionId": sid}, engine=engine, host_context=True)
        assert [a["position_samples"] for n, a in engine.calls if n == "session_import_audio"] == [0, 120000]

    def test_a_take_goes_into_no_other_song(self) -> None:
        mgr, songs = self.mgr, self.tmp_path / "songs"
        for name in ("River", "Hills"):
            (songs / name).mkdir(parents=True)
            (songs / name / f"{name}.ardour").write_text("<Session/>", encoding="utf-8")
        engine = _Engine()
        engine.session = str(songs / "River" / "River.ardour")
        code, made = _post(mgr, "/share", {"title": "River", "lanHost": "192.168.1.50"}, engine=engine, host_context=True)
        sid = made["id"]
        assert code == 201 and str(songs) not in json.dumps(made), "where the song is saved is nobody else's business"
        _post(mgr, f"/sessions/{sid}/takes", _wav(), headers=_phone_headers())

        engine.session = str(songs / "Hills" / "Hills.ardour")
        res = _post(mgr, "/poll", {"sessionId": sid}, engine=engine, host_context=True)[1]
        assert res["newCount"] == 0 and engine.calls == [], "nothing is added while another song is open"
        assert "“River”" in res["pending"][0]["reason"]
        listed = bridge_mod.handle_get(f"{API}/sessions", {}, bridge=mgr, engine=engine, host_context=True)[1]["sessions"]
        assert [s["otherSong"] for s in listed] == [True]

        engine.session = str(songs / "River")                # the folder, as a song that was just made says it
        assert _post(mgr, "/poll", {"sessionId": sid}, engine=engine, host_context=True)[1]["newCount"] == 1

    def test_a_song_that_was_moved_still_gets_its_takes(self) -> None:
        mgr, songs = self.mgr, self.tmp_path / "songs"
        (songs / "River").mkdir(parents=True)
        engine = _Engine()
        engine.session = str(songs / "River")
        sid = _post(mgr, "/share", {"title": "River", "lanHost": "192.168.1.50"}, engine=engine, host_context=True)[1]["id"]
        _post(mgr, f"/sessions/{sid}/takes", _wav(), headers=_phone_headers())
        (songs / "River").rename(songs / "River final")
        engine.session = str(songs / "River final")
        assert _post(mgr, "/poll", {"sessionId": sid}, engine=engine, host_context=True)[1]["newCount"] == 1

    @cases("engine", [None, _Engine(fail=True), _Engine(empty=True)], ids=["no engine", "refuses", "places nothing"])
    def test_a_take_is_never_lost_when_it_cannot_be_placed(self, engine: Any) -> None:
        mgr = self.mgr
        sid = _share(mgr)["id"]
        _post(mgr, f"/sessions/{sid}/takes", _wav(), headers=_phone_headers())
        code, res = _post(mgr, "/poll", {"sessionId": sid}, engine=engine, host_context=True)
        assert code == 200 and res["newCount"] == 0 and res["dropped"] == []
        assert res["pendingCount"] == 1 and res["pending"][0]["reason"]
        assert res["session"]["takes"][0]["imported"] is False
        assert _post(mgr, "/poll", {"sessionId": sid}, engine=_Engine(), host_context=True)[1]["newCount"] == 1

    def test_resending_a_take_with_the_same_key_does_not_double_it(self) -> None:
        mgr = self.mgr
        sid = _share(mgr)["id"]
        hdrs = _phone_headers(**{"X-Idempotency-Key": "take-abc"})
        first, second = (_post(mgr, f"/sessions/{sid}/takes", _wav(), headers=hdrs) for _ in range(2))
        assert first[0] == 201 and second[0] == 200 and second[1]["duplicate"] is True
        assert second[1]["take"]["id"] == first[1]["take"]["id"] and len(second[1]["session"]["takes"]) == 1

    def test_size_and_count_limits(self) -> None:
        mgr, monkeypatch = self.mgr, self.monkeypatch
        assert (bridge_mod.MAX_TAKE_BYTES, bridge_mod.MAX_TAKES_PER_SESSION, bridge_mod.MAX_SESSIONS) == (20 * 1024 * 1024, 100, 50)
        monkeypatch.setattr(bridge_mod, "MAX_TAKE_BYTES", 400)
        monkeypatch.setattr(bridge_mod, "MAX_TAKES_PER_SESSION", 2)
        monkeypatch.setattr(bridge_mod, "MAX_SESSIONS", 2)
        sid = _share(mgr, title="Has a take")["id"]
        path = f"/sessions/{sid}/takes"
        assert _post(mgr, path, _wav(frames=500), headers=_phone_headers())[0] == 413
        assert _post(mgr, path, {"wavBase64": "A" * 4000})[0] == 413
        codes = [_post(mgr, path, _wav(), headers=_phone_headers())[0] for _ in range(3)]
        assert codes == [201, 201, 429]
        second = _share(mgr, title="Finished")["id"]
        _share(mgr, title="Newest")
        assert sid in mgr._sessions and second not in mgr._sessions, "a session with takes still waiting is never forgotten"

    def test_remote_takes_come_in_through_the_bounded_reader(self) -> None:
        mgr, monkeypatch = self.mgr, self.monkeypatch
        wav, seen = _wav(frames=32), []
        sid = "0123456789abcdef01234567"
        bodies = {
            "/api/sessions": {"id": sid, "hostToken": "a" * 32},
            f"/api/sessions/{sid}": {"session": {"takes": [
                {"id": "t1", "audioUrl": f"/api/sessions/{sid}/audio/takes/t1_vox.wav", "fileName": "../../vox.wav",
                 "startSec": 0, "punchInSec": 8, "alignedToBar1": True, "takeNumber": 1},
                {"id": "t2", "audioUrl": "https://elsewhere.example/x.wav", "fileName": "x.wav"},
            ]}},
        }

        def fake(req: Any, timeout: float) -> Any:
            assert not mgr._lock._is_owned(), "no lock may be held during network calls"
            seen.append(req)
            path = req.full_url.removeprefix("https://collab.example.org")
            return io.BytesIO(wav if "/audio/" in path else json.dumps(bodies[path]).encode("utf-8"))

        monkeypatch.setattr(bridge_mod, "_open_remote", fake)
        share = _share(mgr, title="Far", mode="remote", publishRemote=True, passcode=CODE, adminKey="host-key")
        assert share["remotePublished"] is True and "warning" not in share and "a" * 32 not in json.dumps(share)
        assert seen[0].get_header("X-host-admin-key") == "host-key"
        code, res = _post(mgr, "/poll", {"sessionId": sid}, engine=_Engine(), host_context=True)
        assert code == 200 and res["newCount"] == 1 and res["totalTakes"] == 1, "addresses outside the session are ignored"
        files = list((mgr.exports_root / "Far" / "overdubs").iterdir())
        assert len(files) == 1 and files[0].read_bytes() == wav
        monkeypatch.setattr(bridge_mod, "MAX_REMOTE_JSON_BYTES", 10)
        assert "more than this app accepts" in _post(mgr, "/poll", {"sessionId": sid}, host_context=True)[1]["remoteError"]

    def test_the_beats_of_a_song_without_one_tempo_go_along(self) -> None:
        beats = [[0, 0, 75, 1, 4], [0.8, 1, 90.5, 4, 4], [3.451934, 5, 98, 4, 4]]
        res = _share(self.mgr, mode="lan", bpm=94, tempoMap=beats)
        assert _get(self.mgr, f"/sessions/{res['id']}")[1]["session"]["tempoMap"] == beats, "a phone gets them"
        assert "tempoMap" not in _share(self.mgr, mode="lan", bpm=120), "a steady song has none"
        for bad in ("x", {}, [], [[0, 0, 120, 4]], [[1, 0, 120, 4, 4]], [[0, 0, 120, 4, 3]], [[0, 0, math.nan, 4, 4]],
                    [[0, 0, "120", 4, 4]], [[0, 0, True, 4, 4]], [[0, 0, 120, 4, 4], [0, 4, 120, 4, 4]],
                    [[0, 0, 120, 4, 4], [1.5, 3, 120, 3, 4]], [[i, i * 2, 120, 4, 4] for i in range(2001)]):
            assert "tempoMap" not in _share(self.mgr, mode="lan", tempoMap=bad), str(bad)[:60]

    @cases("site", ["new", "old", "strict"])
    def test_a_collab_site_that_does_not_know_the_beats_still_makes_the_link(self, site: str) -> None:
        beats, seen = [[0, 0, 75, 1, 4], [0.8, 1, 90, 4, 4], [60.8, 91, 98, 4, 4]], []

        def fake(req: Any, timeout: float) -> Any:
            body = json.loads(req.data)
            seen.append(body)
            if site == "strict" and "tempoMap" in body:
                raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(b"{}"))
            session = {"bpm": body["bpm"], **({"tempoMap": body["tempoMap"]} if site == "new" else {})}
            return io.BytesIO(json.dumps({"id": "0123456789abcdef01234567", "hostToken": "a" * 32, "session": session}).encode())

        self.monkeypatch.setattr(bridge_mod, "_open_remote", fake)
        share = _share(self.mgr, title="Far", mode="remote", publishRemote=True, bpm=94, tempoMap=beats)
        assert share["remotePublished"] is True and seen[0]["tempoMap"] == beats and seen[-1]["bpm"] == 94
        assert len(seen) == (2 if site == "strict" else 1)
        assert ("older than this app" in share.get("warning", "")) is (site != "new")

    def test_two_polls_at_once_never_place_a_take_twice(self) -> None:
        mgr = self.mgr
        sid = _share(mgr)["id"]
        _post(mgr, f"/sessions/{sid}/takes", _wav(), headers=_phone_headers())
        inside, release = threading.Event(), threading.Event()

        class Slow(_Engine):
            def call(self, method: str, params: dict[str, Any], timeout: float = 15.0) -> dict[str, Any]:
                inside.set()
                assert release.wait(5)
                return super().call(method, params, timeout)

        engine = Slow()
        worker = threading.Thread(target=lambda: _post(mgr, "/poll", {"sessionId": sid}, engine=engine, host_context=True))
        worker.start()
        try:
            assert inside.wait(5)
            code, res = _post(mgr, "/poll", {"sessionId": sid}, engine=engine, host_context=True)
            assert code == 200 and res["busy"] is True and res["newCount"] == 0
        finally:
            release.set()
            worker.join(5)
        assert len(engine.calls) == 1


# ---- stems and file names ----


class StemsAndFileNames(CollabCase):
    def test_stem_audio_is_served_by_name_only_and_needs_the_passcode(self) -> None:
        mgr, tmp_path = self.mgr, self.tmp_path
        src = tmp_path / "Bass (final).wav"
        src.write_bytes(_wav())
        share = _share(mgr, passcode=CODE, stems=[{"name": "Bass", "path": str(src)}])
        stem = share["session"]["stems"][0]
        assert str(tmp_path) not in json.dumps(share)
        m = bridge_mod.STEM_PATH_RE.fullmatch(stem["audioUrl"])
        assert m
        assert bridge_mod.resolve_stem_audio(*m.groups(), "", bridge=mgr)[0] == 403
        code, res = bridge_mod.resolve_stem_audio(*m.groups(), CODE, bridge=mgr)
        assert code == 200 and res["path"].read_bytes() == src.read_bytes() and res["contentType"] == "audio/wav"
        for name in ("../../collab_sessions.json", str(src), "other.wav"):
            assert bridge_mod.resolve_stem_audio(share["id"], name, CODE, bridge=mgr)[0] == 404
        assert _post(mgr, "/share", {"stems": [{"name": "x", "path": "/etc/passwd"}]}, host_context=True)[0] == 400


# ---- Studio Wi-Fi: the guests' own server, over real HTTP ----

def _http(base: str, method: str, path: str, body: Any = None, headers: dict[str, str] | None = None) -> tuple[int, bytes, Any]:
    where = urllib.parse.urlsplit(base)
    conn = http.client.HTTPConnection(where.hostname, where.port, timeout=10)
    try:
        if isinstance(body, dict):
            body, headers = json.dumps(body).encode("utf-8"), {"Content-Type": "application/json", **(headers or {})}
        conn.request(method, path, body=body, headers=headers or {})
        res = conn.getresponse()
        return res.status, res.read(), res.headers
    finally:
        conn.close()


def _own_address_answers(host: str) -> bool:
    """Can a program on this computer reach the plainest server on this network address? A firewall can refuse it:
    macOS lets the connection in and then hangs up on every program nobody has allowed yet."""
    with socket.create_server((host, 0)) as door:
        def answer() -> None:
            try:
                door.settimeout(10)
                with door.accept()[0] as s:
                    s.sendall(b"yes")
            except OSError:
                pass
        threading.Thread(target=answer, daemon=True).start()
        try:
            with socket.create_connection(door.getsockname()[:2], timeout=10) as s:
                return s.recv(3) != b""
        except OSError:
            return False


HOST_ONLY = [
    ("GET", f"{API}/status"), ("GET", f"{API}/sessions"), ("GET", f"{API}/share"), ("POST", f"{API}/share"), ("POST", f"{API}/poll"),
    ("POST", f"{API}/watch"), ("POST", f"{API}/sessions/{{sid}}/song"), ("PATCH", f"{API}/sessions/{{sid}}/song"),
    ("GET", f"{API}/sessions/{{sid}}/song"), ("GET", f"{API}/sessions/{{sid}}/takes"), ("DELETE", f"{API}/sessions/{{sid}}"),
    ("GET", "/api/daw/status"), ("POST", "/api/daw/status"), ("GET", "/api/status"), ("POST", "/api/daw/call"), ("GET", "/"),
    ("GET", "/daw"), ("GET", "/daw/"), ("GET", "/daw/index.html"), ("GET", "/daw/js/app.js"), ("GET", "/daw/js/collab_panel.js"),
    ("GET", "/daw/mobile/../js/app.js"), ("GET", "/daw/mobile/%2e%2e/js/app.js"), ("GET", "/daw/mobile/..%2f..%2fdaw.py"),
    ("GET", "/daw/mobile/js/../../../daw.py"), ("GET", "/daw/mobile//etc/passwd"), ("GET", "/daw/mobile/..\\..\\daw.py"),
    ("GET", f"{API}/sessions/{{sid}}/stems/..%2f..%2fcollab_sessions.json"), ("PUT", f"{API}/sessions/{{sid}}/comments"),
    ("POST", "/daw/mobile.html"), ("OPTIONS", f"{API}/sessions/{{sid}}"), ("GET", f"{API}/sessions/{{sid}}/"),
]


def _raw(base: str, head: str, body: bytes = b"") -> bytes:
    """Send exactly this, and read the answer without ever sending more."""
    where = urllib.parse.urlsplit(base)
    with socket.create_connection((where.hostname, where.port), timeout=10) as s:
        s.sendall(head.replace("\n", "\r\n").encode("latin-1") + body)
        got = b""
        while b"\r\n\r\n" not in got:
            part = s.recv(65536)
            if not part:
                break
            got += part
        return got


class StudioWifi(CollabCase):
    def test_the_wi_fi_link_we_hand_out_really_opens_and_opens_nothing_else(self) -> None:
        mgr, tmp_path, monkeypatch = self.mgr, self.tmp_path, self.monkeypatch
        monkeypatch.setattr(bridge_mod, "LAN_GUEST_BIND", "")          # as in the app: the address in the link
        stem = tmp_path / "Vocal.wav"
        stem.write_bytes(_wav(1000))
        code, res = _post(mgr, "/share", {"title": "River Song", "mode": "lan", "passcode": CODE, "stems": [{"name": "Vocal", "path": str(stem)}]},
                          host_context=True)
        assert code == 201, res
        link, sid = res["mobileUrl"], res["id"]
        parts = urllib.parse.urlsplit(link)
        base, know = f"{parts.scheme}://{parts.netloc}", {"X-Session-Passcode": CODE}
        assert parts.port == mgr.lan_guest_port() != 0 and parts.path == "/daw/mobile.html" and "mode=lan" in parts.query
        assert res["qrSvg"] == bridge_mod.generate_qr_svg(link)
        assert mgr._guest.server_address[0] == parts.hostname, "it listens there and nowhere else"

        if not _own_address_answers(parts.hostname):
            self.skipTest(f"SKIPPED: this computer's firewall refuses every new program on {parts.hostname}, so the Wi-Fi link was NOT opened")

        # The page, from the very address in the QR code, and the files it loads
        code, page, headers = _http(base, "GET", f"{parts.path}?{parts.query}")
        if code == 302:
            code, page, headers = _http(base, "GET", headers["Location"])
        assert code == 200 and headers.get_content_type() == "text/html" and b"<html" in page
        assert headers["X-Content-Type-Options"] == "nosniff" and headers["X-Frame-Options"] == "DENY" and "Python" not in headers["Server"]
        for name in ("mobile.css", "mobile.js"):
            assert name.encode("ascii") in page and _http(base, "GET", f"/daw/mobile/{name}")[0] == 200

        # The session, behind its passcode
        session = f"{API}/sessions/{sid}"
        assert _http(base, "GET", session)[0] == 403
        code, data, _ = _http(base, "GET", session, headers=know)
        song = json.loads(data)["session"]
        assert code == 200 and song["title"] == "River Song"
        audio = song["stems"][0]["audioUrl"]
        assert audio.startswith(f"{session}/stems/") and _http(base, "GET", audio)[0] == 403
        code, data, headers = _http(base, "GET", audio, headers=know)
        assert (code, data, headers["Accept-Ranges"]) == (200, stem.read_bytes(), "bytes")
        for asked, want in (("bytes=0-99", (0, 99)), ("bytes=-10", (len(data) - 10, len(data) - 1)), ("bytes=100-", (100, len(data) - 1))):
            code, part, headers = _http(base, "GET", audio, headers={**know, "Range": asked})
            assert code == 206 and part == data[want[0]:want[1] + 1]
            assert headers["Content-Range"] == f"bytes {want[0]}-{want[1]}/{len(data)}"
        assert _http(base, "GET", audio, headers={**know, "Range": "bytes=999999-"})[0] == 416

        # Being there, notes and takes
        mine = {**know, "X-Client-Token": "c" * 32}
        assert _http(base, "POST", f"{session}/presence", {"clientId": "p1", "name": "Maya"}, mine)[0] == 200
        assert json.loads(_http(base, "GET", f"{session}/presence", headers=know)[1])["activeCount"] == 1
        code, data, _ = _http(base, "POST", f"{session}/comments", {"text": "Louder", "timeSec": 3}, mine)
        note = json.loads(data)["comment"]["id"]
        assert code == 201
        assert _http(base, "PATCH", f"{session}/comments", {"id": note, "text": "No"}, {**know, "X-Client-Token": "d" * 32})[0] == 403
        assert _http(base, "PATCH", f"{session}/comments", {"id": note, "text": "Softer"}, mine)[0] == 200
        assert json.loads(_http(base, "GET", f"{session}/comments", headers=know)[1])["comments"][0]["text"] == "Softer"
        assert _http(base, "DELETE", f"{session}/comments?id={note}", headers=mine)[0] == 200
        assert _http(base, "POST", f"{session}/takes", _wav(), _phone_headers())[0] == 201

        # Nothing else, with or without the passcode, and not even with the real host token
        secret = {**know, "X-Host-Token": mgr._host_tokens[sid], "X-Hypnomix": "x"}
        for method, path in HOST_ONLY:
            for headers in ({}, secret):
                body = {"title": "x", "sessionId": sid, "key": "C major"} if method in ("POST", "PATCH", "PUT") else None
                code, data, _ = _http(base, method, path.format(sid=sid), body, headers)
                assert code in (403, 404), (method, path, code, data[:200])
        assert "key" not in mgr._sessions[sid] or mgr._sessions[sid]["key"] != "C major"

        # Closing the app closes the door
        monkeypatch.setattr(bridge_mod, "_BRIDGE", mgr)
        bridge_mod.shutdown()
        assert mgr.lan_guest_port() == 0
        with self.assertRaises(OSError):
            _http(base, "GET", "/daw/mobile.html")

    def test_guests_are_never_the_host(self) -> None:
        mgr, wifi = self.mgr, self.wifi
        base, sid = wifi
        token = {"X-Host-Token": mgr._host_tokens[sid]}
        assert _http(base, "GET", f"{API}/sessions/{sid}", headers=token)[0] == 403, "the passcode is asked for, whatever token comes with it"
        note = _post(mgr, f"/sessions/{sid}/comments", {"text": "from the studio"}, host_context=True)[1]["comment"]
        assert _http(base, "DELETE", f"{API}/sessions/{sid}/comments?id={note['id']}", headers={**token, "X-Session-Passcode": CODE})[0] == 403

    def test_remote_and_older_sessions_are_not_on_the_wi_fi(self) -> None:
        mgr, wifi, tmp_path = self.mgr, self.wifi, self.tmp_path
        base, sid = wifi
        remote = _share(mgr, mode="remote")["id"]
        assert _http(base, "GET", f"{API}/sessions/{remote}")[0] == 404
        assert mgr.start_lan_guest_server() == mgr.lan_guest_port(), "one server, however many links"
        again = bridge_mod.CollabBridgeManager(state_dir=tmp_path / "state", exports_root=tmp_path / "exports")
        try:
            port = again.start_lan_guest_server()
            assert _http(f"http://127.0.0.1:{port}", "GET", f"{API}/sessions/{sid}", headers={"X-Session-Passcode": CODE})[0] == 404
        finally:
            again.stop_lan_guest_server()

    def test_other_websites_cannot_use_a_guests_browser(self) -> None:
        wifi = self.wifi
        base, sid = wifi
        path, know = f"{API}/sessions/{sid}", {"X-Session-Passcode": CODE}
        netloc = base.split("//")[1]
        for headers in ({"Host": f"evil.example:{netloc.split(':')[1]}"}, {"Host": ""}, {"Origin": "https://evil.example"}, {"Origin": "null"}):
            assert _http(base, "GET", path, headers={**know, **headers})[0] == 403, headers
            assert _http(base, "GET", "/daw/mobile.html", headers=headers)[0] == 403, headers
        assert _http(base, "GET", path, headers={**know, "Origin": base})[0] == 200
        form = {**know, "Content-Type": "text/plain"}
        assert _http(base, "POST", f"{path}/comments", b'{"text": "x"}', form)[0] == 415, "a form on another site can send this without asking"

    def test_the_wi_fi_server_answers_only_to_its_own_address(self) -> None:
        mgr, wifi = self.mgr, self.wifi
        base, _ = wifi
        page = "/daw/mobile/mobile.css"
        for host in ("127.0.0.1", "localhost", "192.168.1.50"):      # where it listens, and what the link says
            assert _http(base, "GET", page, headers={"Host": host})[0] == 200, host
        for host in ("100.64.0.9", "10.8.0.2", "0.0.0.0", "[::1]", "8.8.8.8", "studio-mac.local"):
            assert _http(base, "GET", page, headers={"Host": host})[0] == 403, host
        mgr._guest.server_address = ("192.168.1.50", mgr.lan_guest_port())
        assert mgr._guest.host_names() == {"192.168.1.50"}, "on the Wi-Fi, not even localhost"
        mgr._guest.server_address = ("0.0.0.0", mgr.lan_guest_port())
        assert mgr._guest.host_names() == {"192.168.1.50"}, "on every network, still only what the link says"

    @cases("host,lan,want", [
        ("192.168.1.50", "192.168.1.50", ["192.168.1.50", "0.0.0.0"]),
        ("", "192.168.1.50", ["192.168.1.50", "0.0.0.0"]),
        ("studio-mac.local", "192.168.1.50", ["192.168.1.50", "0.0.0.0"]),
        ("192.168.1.99", "192.168.1.50", ["192.168.1.99", "192.168.1.50", "0.0.0.0"]),
        ("0.0.0.0", "192.168.1.50", ["192.168.1.50", "0.0.0.0"]),
        ("", "127.0.0.1", ["127.0.0.1"]),
        ("studio-mac.local", "127.0.0.1", ["127.0.0.1"]),
        ("0.0.0.0", "127.0.0.1", ["127.0.0.1"]),
        ("localhost", "192.168.1.50", ["127.0.0.1"]),
    ])
    def test_the_wi_fi_server_prefers_the_address_in_the_link(self, host: str, lan: str, want: list[str]) -> None:
        monkeypatch = self.monkeypatch
        monkeypatch.setattr(bridge_mod, "detect_lan_ip", lambda: lan)
        assert bridge_mod._lan_bind_addresses(host) == want

    def test_the_wi_fi_server_falls_back_and_moves_with_the_network(self) -> None:
        mgr, monkeypatch = self.mgr, self.monkeypatch
        real, tried, gone = bridge_mod.LanGuestServer, [], {"192.0.2.1"}

        def listen(address: tuple[str, int], bridge: Any) -> Any:
            tried.append(address[0])
            if address[0] in gone:
                raise OSError("Can't assign requested address")
            server = real(("127.0.0.1", 0), bridge)              # nothing leaves this computer
            server.server_address = (address[0], server.server_address[1])
            return server

        monkeypatch.setattr(bridge_mod, "LanGuestServer", listen)
        monkeypatch.setattr(bridge_mod, "LAN_GUEST_BIND", "")
        monkeypatch.setattr(bridge_mod, "detect_lan_ip", lambda: "192.0.2.1")
        _share(mgr, mode="lan", lanHost="")
        assert tried == ["192.0.2.1", "0.0.0.0"], "every network only when the address itself can't be opened"
        mgr.stop_lan_guest_server()

        gone.clear()
        first = _share(mgr, mode="lan", lanHost="")["id"]
        port, server = mgr.lan_guest_port(), mgr._guest
        second = _share(mgr, mode="lan", lanHost="studio-mac.local")["id"]
        assert mgr._guest is server and mgr.is_lan_session(first) and mgr.is_lan_session(second), "same network: one server"
        monkeypatch.setattr(bridge_mod, "detect_lan_ip", lambda: "192.0.2.2")
        third = _share(mgr, mode="lan", lanHost="")["id"]
        assert mgr._guest.server_address[0] == "192.0.2.2" and mgr.is_lan_session(third)
        assert not mgr.is_lan_session(first) and not mgr.is_lan_session(second)
        with self.assertRaises(OSError):
            _http(f"http://127.0.0.1:{port}", "GET", "/daw/mobile/mobile.css")

    def test_a_take_is_refused_before_any_of_it_is_read(self) -> None:
        mgr, wifi = self.mgr, self.wifi
        base, sid = wifi
        def head(size: str, code: str = CODE, ctype: str = "audio/wav") -> str:
            return (f"POST {API}/sessions/{sid}/takes HTTP/1.1\nHost: 127.0.0.1\nX-Session-Passcode: {code}\n"
                    f"Content-Type: {ctype}\n{size}\n\n")
        limit = bridge_mod.MAX_TAKE_BYTES
        # Not one byte of the recording is sent, so an answer means that nothing was waited for
        assert b" 413 " in _raw(base, head(f"Content-Length: {limit + 1}"))
        assert b" 403 " in _raw(base, head(f"Content-Length: {limit}", code="wrong-one"))
        assert b" 415 " in _raw(base, head(f"Content-Length: {limit}", ctype="text/html"))
        for size in ("Transfer-Encoding: chunked", "Content-Length: -5", "Content-Length: 1e3", "Content-Length: 5\nContent-Length: 6", "X-None: 1"):
            assert b" 400 " in _raw(base, head(size)), size
        assert b" 413 " in _raw(base, f"POST {API}/sessions/{sid}/comments HTTP/1.1\nHost: 127.0.0.1\nContent-Type: application/json\n"
                                      f"Content-Length: {bridge_mod.MAX_GUEST_JSON_BYTES + 1}\n\n")
        assert mgr._sessions[sid]["takes"] == []

    def test_slow_and_greedy_visitors_are_hung_up_on(self) -> None:
        mgr, monkeypatch = self.mgr, self.monkeypatch
        monkeypatch.setattr(bridge_mod, "LAN_GUEST_IDLE_SEC", 1.0)
        monkeypatch.setattr(bridge_mod, "LAN_GUEST_MAX_PER_ADDRESS", 4)
        _share(mgr, mode="lan")
        where = ("127.0.0.1", mgr.lan_guest_port())
        socks = [socket.create_connection(where, timeout=10) for _ in range(4)]
        try:
            with socket.create_connection(where, timeout=10) as extra:
                try:
                    assert extra.recv(1) == b"", "the fifth at once is turned away"
                except ConnectionError:
                    pass
            # One keeps dripping header bytes: silence is not the only thing that has an end
            start, dead = time.monotonic(), False
            while not dead and time.monotonic() - start < 8:
                try:
                    socks[0].sendall(b"G")
                    socks[0].settimeout(0.2)
                    dead = socks[0].recv(4096) == b""
                except socket.timeout:
                    pass
                except OSError:
                    dead = True
            assert dead
        finally:
            for s in socks:
                s.close()
        deadline = time.monotonic() + 8
        while mgr._guest._open and time.monotonic() < deadline:
            time.sleep(0.05)
        assert _http(f"http://127.0.0.1:{where[1]}", "GET", "/daw/mobile/mobile.css")[0] == 200, "and there is room again"

    def test_no_wi_fi_link_without_a_server(self) -> None:
        mgr, monkeypatch = self.mgr, self.monkeypatch
        def refuse(*args: Any, **kwargs: Any) -> Any:
            raise OSError("no")

        monkeypatch.setattr(bridge_mod, "LanGuestServer", refuse)
        code, res = _post(mgr, "/share", {"mode": "lan", "lanHost": "192.168.1.50"}, host_context=True)
        assert code == 503 and "Remote Bandmates" in res["error"] and mgr._sessions == {}
        monkeypatch.undo()
        monkeypatch.setattr(bridge_mod, "LAN_GUEST_BIND", "127.0.0.1")
        monkeypatch.setattr(bridge_mod, "detect_lan_ip", lambda: "127.0.0.1")
        code, res = _post(mgr, "/share", {"mode": "lan"}, host_context=True)
        assert code == 201 and "not on a Wi-Fi network" in res["warning"]

    @cases("host,link", [("studio.local", "studio.local"), ("0.0.0.0", "127.0.0.1")])
    def test_without_a_network_a_wi_fi_link_stays_here_and_says_so(self, host: str, link: str) -> None:
        mgr, monkeypatch = self.mgr, self.monkeypatch
        monkeypatch.setattr(bridge_mod, "LAN_GUEST_BIND", "")        # the real choice of address, not the tests' own
        monkeypatch.setattr(bridge_mod, "detect_lan_ip", lambda: "127.0.0.1")
        res = _share(mgr, mode="lan", lanHost=host)
        assert mgr._guest.server_address[0] == "127.0.0.1", "never every network of this computer"
        assert "not on a Wi-Fi network" in res["warning"]
        assert res["lanUrl"].startswith(f"http://{link}:{mgr.lan_guest_port()}/")

    def test_every_network_is_never_the_address_in_a_link(self) -> None:
        mgr, monkeypatch = self.mgr, self.monkeypatch
        monkeypatch.setattr(bridge_mod, "detect_lan_ip", lambda: "192.168.1.50")
        res = _share(mgr, mode="lan", lanHost="0.0.0.0")
        assert res["lanUrl"].startswith("http://192.168.1.50:") and "0.0.0.0" not in json.dumps(res)

    def test_a_wi_fi_link_on_a_network_has_no_warning(self) -> None:
        mgr, monkeypatch = self.mgr, self.monkeypatch
        real = bridge_mod.LanGuestServer

        def listen(address: tuple[str, int], bridge: Any) -> Any:
            server = real(("127.0.0.1", 0), bridge)              # nothing leaves this computer
            server.server_address = (address[0], server.server_address[1])
            return server

        monkeypatch.setattr(bridge_mod, "LanGuestServer", listen)
        monkeypatch.setattr(bridge_mod, "LAN_GUEST_BIND", "")
        monkeypatch.setattr(bridge_mod, "detect_lan_ip", lambda: "192.168.1.50")
        assert "warning" not in _share(mgr, mode="lan", lanHost="studio.local")
        assert mgr._guest.server_address[0] == "192.168.1.50"

    def test_file_names_stay_unique_and_work_on_windows(self) -> None:
        f = bridge_mod.sanitize_filename
        names = [f(t, "song") for t in ("日本語の曲", "別の歌", "Été", "Ete", "Eté")]
        assert len(set(names)) == len(names) and names[0] == f("日本語の曲", "song")
        assert f("Été") == f("Été"), "macOS and Windows spell accents differently"
        for name in ("CON", "con", "PRN", "AUX", "NUL", "COM1", "LPT9", "nul.wav", "com3.txt"):
            assert f(name).split(".")[0].upper() not in bridge_mod._WINDOWS_RESERVED
        for name in ("../../etc", "a/b\\c", "x:y*?", "   ", "...", "a" * 300 + "."):
            assert re.fullmatch(r"[A-Za-z0-9._ -]{1,90}", f(name)) and not f(name).endswith((".", " "))


# ---- the desktop panel and themes ----


def _luminance(hex_color: str) -> float:
    ch = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in ch]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class DesktopPanel(FixtureCase):
    def test_panel_passcode_is_hidden_and_app_token_header_is_right(self) -> None:
        js = (DAW_JS / "collab_panel.js").read_text(encoding="utf-8")
        field = re.search(r"<input[^>]*hx-collab-passcode[^>]*>", js)
        assert field and 'type="password"' in field.group(0)
        assert "X-Hypnomix" in js and "X-HX-Token" not in js
        assert "publishRemote" in js

    def test_panel_text_colours_pass_wcag_aa_in_light_and_dark(self) -> None:
        css = (DAW_CSS / "collab_panel.css").read_text(encoding="utf-8")
        dark = dict(re.findall(r"(--hxc-[a-z]+):\s*(#[0-9a-f]{6})", css.split("/* light schemes */")[0]))
        light = dict(re.findall(r"(--hxc-[a-z]+):\s*(#[0-9a-f]{6})", css.split("/* light schemes */")[1]))
        assert set(dark) == set(light) and len(dark) >= 3
        for name in dark:
            assert _contrast(dark[name], "#2b2f38") >= 4.5, name
            for surface in ("#dcdcdc", "#ffffff"):
                assert _contrast(light[name], surface) >= 4.5, name
        assert not re.findall(r"(?<!-)color:\s*#(?:5ef2d6|f5a623|ff6b86)", css)

    def test_craft_styles_leave_theme_surfaces_alone(self) -> None:
        simple = (DAW_CSS / "simple_mode.css").read_text(encoding="utf-8")
        craft = (DAW_CSS / "hardware_craft.css").read_text(encoding="utf-8")
        themes = (DAW_JS / "themes.js").read_text(encoding="utf-8")
        for dead in (".arr-lane .clip", ".clip-wave", "--hx-wave-contrast"):
            assert dead not in simple + craft + themes
        for token in ("--hx-glass-surface", "--hx-glass-border"):
            assert f"setProperty('{token}'" not in themes and f'setProperty("{token}"' not in themes
        for css in (simple, craft):
            for selector in re.findall(r"^([^{}@/]*\.(?:topbar|theme-pop)[^{}]*)\{[^}]*background", css, re.M):
                assert ":where(" in selector, selector.strip()


# ---- the phone page (other repository) ----


def _node_check(files: list[Path]) -> None:
    for path in files:
        proc = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True, encoding="utf-8", check=False,
                              timeout=_timeouts.scaled(60))
        assert proc.returncode == 0, f"node --check failed for {path}:\n{proc.stderr}"


class PhonePage(FixtureCase):
    @needs_site
    def test_mobile_pwa_static_files(self) -> None:
        pub = COLLAB_SITE / "public"
        manifest = json.loads((pub / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["display"] == "standalone" and manifest["start_url"] == "./mobile.html"
        png = {}
        for icon in manifest["icons"]:
            data = (pub / icon["src"]).read_bytes()
            if icon["type"] == "image/png":
                assert data[:8] == b"\x89PNG\r\n\x1a\n"
                size = struct.unpack(">II", data[16:24])
                assert icon["sizes"] == f"{size[0]}x{size[1]}"
                png[size[0]] = icon["src"]
        assert set(png) == {192, 512}

        page = (pub / "mobile.html").read_text(encoding="utf-8")
        touch = re.search(r'<link[^>]*rel="apple-touch-icon"[^>]*>', page)
        assert touch and ".png" in touch.group(0)
        assert "viewport-fit=cover" in page
        for text in ("panel-record", "panel-mixer", "panel-timetravel", "panel-feedback", "Keep My Feel", "Too Robotic", "Love It"):
            assert text in page

        sw = (pub / "sw.js").read_text(encoding="utf-8")
        assert "ignoreSearch: true" in sw and "/api/" in sw and "icon-192.png" in sw
        assert "addEventListener('sync'" not in sw

        css = (pub / "mobile.css").read_text(encoding="utf-8")
        for side in ("top", "bottom", "left", "right"):
            assert f"safe-area-inset-{side}" in css
        assert "min-height: 44px" in css and "overscroll-behavior" in css
        for vh in re.finditer(r"height:\s*100vh;", css):
            assert re.match(r"\s*(?:min-)?height:\s*100dvh;", css[vh.end():]), "100dvh must come after 100vh to win"

    @needs_node
    def test_desktop_js_files_pass_node_syntax_check(self) -> None:
        _node_check([DAW_JS / "collab_panel.js", DAW_JS / "themes.js"])

    @needs_site
    @needs_node
    def test_site_js_files_pass_node_syntax_check(self) -> None:
        files = [p for d in ("functions", "public", "tests") for p in (COLLAB_SITE / d).rglob("*") if p.suffix in (".js", ".mjs")]
        assert len(files) >= 15
        _node_check(files)


# ---- the command line tool (other repository) ----

class CliCase(FixtureCase):
    @functools.cached_property
    def cli(self) -> Any:
        spec = importlib.util.spec_from_file_location("hypnomix_collab_cli", COLLAB_SITE / "cli" / "hypnomix_collab.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.monkeypatch.setattr(mod, "HYPNOMIX_ROOT", self.tmp_path)
        self.monkeypatch.delenv("HYPNOMIX_COLLAB_PASSCODE", raising=False)
        self.monkeypatch.setattr(mod, "http_bytes", lambda *a, **k: b"RIFF")
        mod.sent = []
        self.monkeypatch.setattr(mod, "http_json", lambda url, method="GET", payload=None, headers=None:
                                 mod.sent.append(payload) or {"id": "abc", "hostToken": "tok"})
        return mod


def _publish(cli: Any, monkeypatch: Patches, tmp_path: Path, *extra: str) -> str:
    """Run `publish` and return what it printed."""
    stem = tmp_path / "stem.wav"
    stem.write_bytes(b"RIFF")
    monkeypatch.setattr(sys, "argv", ["cli", "publish", "--url", "https://collab.example", "--song", "S", *extra, str(stem)])
    with contextlib.redirect_stdout(io.StringIO()) as out:
        cli.main()
    return out.getvalue()


class CommandLineTool(CliCase):
    @needs_site
    def test_cli_passcode_comes_from_the_environment_and_is_hidden(self) -> None:
        cli, tmp_path, monkeypatch = self.cli, self.tmp_path, self.monkeypatch
        monkeypatch.setenv("HYPNOMIX_COLLAB_PASSCODE", " velvet9 ")
        out = _publish(cli, monkeypatch, tmp_path, "--timesig", "6/8")
        assert cli.sent[0]["passcode"] == "velvet9" and (cli.sent[0]["timeSigNum"], cli.sent[0]["timeSigDen"]) == (6, 8)
        assert "Passcode" in out and "velvet9" not in out
        if os.name == "posix":
            assert stat.S_IMODE((tmp_path / "S" / "_working" / "collab-session.json").stat().st_mode) == 0o600
        assert "velvet9" in _publish(cli, monkeypatch, tmp_path, "--show-passcode")

    @needs_site
    def test_cli_can_ask_for_the_passcode_without_showing_it(self) -> None:
        cli, tmp_path, monkeypatch = self.cli, self.tmp_path, self.monkeypatch
        monkeypatch.setattr(sys, "stdin", type("Tty", (), {"isatty": lambda self: True})())
        answers = iter(["typed-one", "typed-one", "typed-one", "different"])
        monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(answers))
        _publish(cli, monkeypatch, tmp_path, "--ask-passcode")
        assert cli.sent[0]["passcode"] == "typed-one"
        with self.assertRaisesRegex(SystemExit, "don't match"):
            _publish(cli, monkeypatch, tmp_path, "--ask-passcode")

    @needs_site
    @cases("bad", ["abc", "4", "4/", "0/4", "4/3", "99/4", "4/4/4", "\u0664/4x"])
    def test_cli_bad_time_signature_is_one_clear_line(self, bad: str) -> None:
        cli, tmp_path, monkeypatch = self.cli, self.tmp_path, self.monkeypatch
        with contextlib.redirect_stderr(io.StringIO()) as printed, self.assertRaises(SystemExit):
            _publish(cli, monkeypatch, tmp_path, "--timesig", bad)
        err = printed.getvalue()
        assert "--timesig" in err and "Traceback" not in err and not cli.sent

    @needs_site
    @cases("bad", ["abc", "\u00c9t\u00e91234", "x" * 65])
    def test_cli_refuses_a_passcode_the_site_would_refuse(self, bad: str) -> None:
        cli, tmp_path, monkeypatch = self.cli, self.tmp_path, self.monkeypatch
        with self.assertRaisesRegex(SystemExit, "passcode"):
            _publish(cli, monkeypatch, tmp_path, "--passcode", bad)
        assert not cli.sent

    @needs_site
    def test_cli_places_aligned_takes_at_bar_one(self) -> None:
        cli, tmp_path, monkeypatch = self.cli, self.tmp_path, self.monkeypatch
        _publish(cli, monkeypatch, tmp_path)
        takes = [{"id": "a", "fileName": "a.wav", "trackName": "A", "performerName": "P", "audioUrl": "/api/sessions/abc/audio/takes/a.wav",
                  "startSec": 30, "alignedToBar1": True},
                 {"id": "b", "fileName": "b.wav", "trackName": "B", "performerName": "P", "audioUrl": "/api/sessions/abc/audio/takes/b.wav",
                  "startSec": 30, "alignedToBar1": False}]
        monkeypatch.setattr(cli, "http_json", lambda *a, **k: {"session": {"takes": takes}})
        placed: list[dict[str, Any]] = []
        monkeypatch.setattr(cli, "build_dawproject", lambda **k: placed.extend(k["tracks"]))
        assert cli.pull_once(cli.state_path_for("S")) == 2
        assert [t["start_sec"] for t in placed if t["name"] != "stem"] == [0.0, 30.0]
