"""Studio Link: the HypnoMix phone and tablet apps as a remote for the session open on this computer. Off by default.

The app's own server listens on 127.0.0.1 only, and that does not change. When the owner turns Studio Link on (at
http://127.0.0.1:8791/studio-link, or `--studio-link` for one run), a SECOND, separate server starts. It serves these
routes and nothing else, so no other part of the app can be reached from another device:

    GET  /api/link/v1/hello       who this is (no token)
    POST /api/link/v1/pair        a pairing code for a token (no token)
    GET  /api/link/v1/state       session, transport, meters and tracks
    POST /api/link/v1/transport   play, stop or return to the start
    POST /api/link/v1/track       one track's gain, pan, mute or solo
    POST /api/link/v1/unpair      forget the device that asks
    ...  /api/link/v1/remix/...   songs, notes and orders for remixes: only while the owner has switched them on, which is a
                                  switch of its own. What is there, and what an order may start, is in remix_desk.py

How others are kept out:

  bind      only this computer's own private addresses, each by name: the local network's and Tailscale's. Never
            0.0.0.0, never a public address, and a caller from a public address is dropped before it is read
  code      a device pairs once with a 6-digit code made on this computer. It works once, for 5 minutes. After 5 wrong
            codes in a minute from one address, no code is taken from that address, not even the right one. After 50
            from anywhere the code ends. A new code starts afresh, so nobody can keep the owner out by guessing
  token     pairing gives the device 32 random bytes. Only their SHA-256 is kept, in an owner-only file, and it is compared
            in constant time. Every route but hello and pair needs it, and forgetting a device ends it at once
  browsers  a request with Origin or Sec-Fetch-Site is refused (the apps send neither), and so is a Host that is not a
            local name, so a web page cannot use a visitor's browser to get in. A body must say it is application/json,
            which a page cannot do without asking first
  limits    4 KB a request, 32 connections, 10 s for a whole request to arrive. Below remix/: 64 KB, and for a recording 5 MB in
            2 minutes, both only with a token
  answers   no route returns a path, and the engine's own messages stay here. Outside remix/ none reads or writes a file or
            runs a command

What stays open: the connection is plain HTTP. Tailscale encrypts it. On ordinary Wi-Fi someone on the same network could
read a token and use the same routes, which the page says next to the switch.

A number that is not known is null, never 0 and never an old value.
"""
import hashlib
import hmac
import ipaddress
import json
import math
import os
import platform
import re
import secrets
import socket
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qsl

from hypnomix.app import access as AC
from hypnomix.app import remix_desk as RD
from hypnomix.app.remix_desk import Refused
from hypnomix.core.serve import LocalServer

BASE = "/api/link/v1/"
LINK_VERSION = 1
MAX_BODY = 4096
MAX_CONNECTIONS = 32
MAX_PER_ADDRESS = 8               # open connections from one other device: one device on the Wi-Fi can not take every slot
MAX_DEVICES = 32
IDLE_SECONDS = 20
READ_SECONDS = 10
RECORDING_SECONDS = 120            # for a recording to arrive, from a phone on a slow connection
CODE_SECONDS = 300.0
WRONG_WINDOW = 60.0
WRONG_MAX = 5                    # from one address in WRONG_WINDOW
WRONG_TOTAL = 50                  # from everywhere, for one code: a guesser's chance stays under 1 in 20,000
ENGINE_SECONDS = 2.5              # for one whole answer: the apps give up after 4
SETTLE_SECONDS = 0.5              # the engine applies mute, solo and the transport a moment after it says yes
WATCH_SECONDS = 5.0               # how soon a new address (Wi-Fi changed, Tailscale started) is listened on
SILENT_DB = -120.0
ENGINE_SILENT_DB = -193.0         # the bottom of the engine's fader
NETWORKS = [ipaddress.ip_network(n) for n in
            ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10")]


class Busy(Exception):
    """The engine is there but did not answer in time (an export, an import, a long edit)."""


def shareable(address):
    """True for an IPv4 address of a private network or Tailscale: the only kind this listens on."""
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError:
        return False
    return any(ip in n for n in NETWORKS)


def own_addresses():
    """This computer's address on the local network and on Tailscale, as far as it has them. Connecting a UDP socket
    sends nothing: it only asks the system which of its addresses it would use."""
    found = []
    for target in ("192.0.2.1", "100.100.100.100"):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.connect((target, 9))
                address = s.getsockname()[0]
            except OSError:
                continue
        if shareable(address) and address not in found:
            found.append(address)
    return found


def _number(value):
    """A finite number as a float, or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    return value if math.isfinite(value) else None


def _dict(value):
    return value if isinstance(value, dict) else {}


def _text(value):
    """A name as text that every device can read: half a character pair (a lone surrogate) is not, in the apps' JSON."""
    return str(value or "").encode("utf-8", "replace").decode("utf-8")


def _list(value):
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


# ---------------------------------------------------------------- pairing
class Pairing:
    """The one pairing code, the paired devices and the saved switch. Everything here is under one lock."""

    def __init__(self, path, now=time.monotonic):
        self.path, self._now = path, now
        self._lock = threading.RLock()
        self._code, self._born = None, 0.0
        self._wrong, self._wrong_total = {}, 0                     # {address: when its wrong codes came}, for this code
        self._on, self._devices = self._load()

    def _load(self):
        """What was saved. A file that cannot be read or makes no sense means off, with nobody paired."""
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            devices = [{"id": str(x["id"]), "name": str(x["name"])[:64], "paired": float(x["paired"]), "sha256": x["sha256"]}
                       for x in d["devices"]]
            if not all(isinstance(x["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", x["sha256"]) for x in devices):
                raise ValueError("not a hash")
            return d["on"] is True, devices
        except (OSError, ValueError, KeyError, TypeError):
            return False, []

    def _save(self, on, devices):
        """Write first, change what is in use after: a write that fails (OSError) changes nothing."""
        tmp = self.path.with_name(self.path.name + ".new")
        AC._write_owner_only(tmp, json.dumps({"on": on, "devices": devices}, indent=1) + "\n")
        os.replace(tmp, self.path)
        self._on, self._devices = on, devices

    @property
    def on(self):
        with self._lock:
            return self._on

    def set_on(self, on):
        with self._lock:
            if on != self._on:
                self._save(on, self._devices)

    def new_code(self):
        with self._lock:
            self._code, self._born = f"{secrets.randbelow(10 ** 6):06d}", self._now()
            self._wrong, self._wrong_total = {}, 0
            return self._code

    def drop_code(self):
        with self._lock:
            self._code = None

    def code(self):
        """(the code, seconds it has left), or None when there is none to use."""
        with self._lock:
            left = CODE_SECONDS - (self._now() - self._born)
            return (self._code, left) if self._code is not None and left > 0 else None

    def pair(self, code, device, address=""):
        """The right code -> a new token. Refused otherwise. `address` is the caller's."""
        with self._lock:
            now, live = self._now(), self.code()
            wrong = [t for t in self._wrong.get(address, []) if now - t < WRONG_WINDOW]
            if live and len(wrong) >= WRONG_MAX:
                raise Refused(429, "Too many wrong codes. Try again in a minute, or make a new code on the desktop.")
            right = hmac.compare_digest(code.encode(), (live[0] if live else "none").encode())
            if not (live and right):
                if live:                                           # without a code there is nothing to guess
                    self._wrong[address] = wrong + [now]
                    self._wrong_total += 1
                    if self._wrong_total >= WRONG_TOTAL:
                        self._code = None
                raise Refused(403, "That code is wrong, already used or expired.")
            token = secrets.token_urlsafe(32)
            name = "".join(c if c.isprintable() else " " for c in device).strip() or "A device"
            new = {"id": secrets.token_hex(8), "name": name, "paired": time.time(),
                   "sha256": hashlib.sha256(token.encode()).hexdigest()}
            self._code = None                                      # used, even if it cannot be saved
            try:
                self._save(self._on, (self._devices + [new])[-MAX_DEVICES:])
            except OSError:
                raise Refused(503, "The desktop could not save the pairing.") from None
            return token

    def device_of(self, token):
        """The paired device a token belongs to, or None. Looks at every one, so the time says nothing."""
        probe = hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()
        with self._lock:
            found = None
            for d in self._devices:
                if hmac.compare_digest(probe, d["sha256"]):
                    found = d["id"]
            return found

    def forget(self, device_id):
        with self._lock:
            left = [d for d in self._devices if d["id"] != device_id]
            if len(left) == len(self._devices):
                return False
            self._save(self._on, left)
            return True

    def devices(self):
        with self._lock:
            return [{k: d[k] for k in ("id", "name", "paired")} for d in self._devices]


# ---------------------------------------------------------------- the open session
class Loudness:
    """The newest frame of the engine's meter stream, read only while a device keeps asking. LUFS, true peak and a true
    RMS come from nowhere else (meters_get's master RMS is on the K-14 scale, 3 dB higher)."""
    KEEP_SECONDS = 10.0
    STALE_SECONDS = 1.5

    def __init__(self):
        self._lock = threading.Lock()
        self._thread, self._asked, self._stopped = None, 0.0, False
        self._frame, self._at, self._url = None, 0.0, None

    def latest(self, engine):
        with self._lock:
            now = time.monotonic()
            self._asked = now
            if not self._stopped and (self._thread is None or not self._thread.is_alive()):
                self._thread = threading.Thread(target=self._run, args=(engine,), name="studio-link-meters", daemon=True)
                self._thread.start()
            fresh = self._frame is not None and now - self._at < self.STALE_SECONDS and self._url == engine.url()
            return self._frame if fresh else None

    def stop(self):
        with self._lock:
            self._stopped, self._frame = True, None

    def _wanted(self):
        with self._lock:
            return not self._stopped and time.monotonic() - self._asked < self.KEEP_SECONDS

    def _run(self, engine):
        from hypnomix.app import daw_meters as DM
        while self._wanted():
            client, url = None, engine.url()
            try:
                info = DM.stream_info(engine)
                if info:
                    client = DM.Client("127.0.0.1", info["port"], f"/meters?token={info['token']}", timeout=3.0)
                    if client.status == 101:
                        client.send({"rate": 5})
                        while self._wanted() and engine.url() == url:
                            frame = client.recv()
                            if frame is None:
                                break
                            if isinstance(frame, dict) and frame.get("type") == "meters":
                                with self._lock:
                                    self._frame, self._at, self._url = frame, time.monotonic(), url
            except (OSError, EOFError, ValueError, KeyError, IndexError):      # it went away: asked again below
                pass
            finally:
                if client is not None:
                    client.close()
            time.sleep(0.5)


def bar_and_beat(tempo_map, sample, rate):
    """The bar and beat (from 1) at a sample, from the engine's tempo_get_map; (None, None) where the map does not say it
    plainly: a tempo that ramps, or a bar marker that renumbers what follows."""
    tempos, meters = _list(tempo_map.get("tempos")), _list(tempo_map.get("meters"))
    if sample is None or not rate or not tempos or not meters or tempo_map.get("bbtMarkers"):
        return None, None
    now = sample / rate + 1e-6
    try:
        tempo = [t for t in tempos if t["time"] <= now][-1]
        meter = [m for m in meters if m["time"] <= now][-1]
        if tempo.get("ramped"):
            return None, None
        start = max(tempo, meter, key=lambda x: x["time"])           # the later of the two: the tempo holds from there on
        per_bar = int(meter["divisionsPerBar"])
        beats = (start["bbt"]["beat"] - 1 + start["bbt"].get("ticks", 0) / 1920
                 + (now - start["time"]) * tempo["quarterBpm"] / 60 * meter["noteValue"] / 4)
        return int(start["bbt"]["bar"] + beats // per_bar), int(beats % per_bar) + 1
    except (IndexError, KeyError, TypeError, ValueError, ZeroDivisionError):
        return None, None


class Desktop:
    """The session open in the app's engine, in the words of the link. `engine` is a daw.Engine (default: the app's)."""

    def __init__(self, engine=None):
        self._given, self.loudness = engine, Loudness()
        self._lock = threading.RLock()
        self._state, self._until = None, 0.0
        self._rev, self._name = 0, (None, "Session")

    @property
    def engine(self):
        if self._given is not None:
            return self._given
        from hypnomix.app import daw as DW
        return DW.ENGINE

    def hello(self):
        import hypnomix
        from hypnomix.app import daw as DW
        name = "".join(c for c in platform.node().split(".")[0] if c.isprintable())[:64]
        return {"product": "HypnoDAW" if DW.STATE["daw"] else "HypnoMix", "version": hypnomix.__version__,
                "link_version": LINK_VERSION, "name": name or "This computer"}

    # ------------------------------------------------ asking the engine
    def _ask(self, calls, deadline):
        """[(tool, arguments)] -> their replies in order: a dict, or None for one the engine refused. Busy when it did
        not answer them all. It goes through Engine.rpc, so a change marks the session unsaved like one made on the page."""
        batch = [{"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
                 for i, (tool, arguments) in enumerate(calls)]
        left = deadline - time.monotonic()
        if left <= 0:
            raise Busy()
        code, raw = self.engine.rpc(batch, left)
        try:
            replies = {r.get("id"): r for r in _list(json.loads(raw or b"null"))}
        except ValueError:
            raise Busy() from None
        if code != 200 or len(replies) < len(calls):
            raise Busy()
        out = []
        for i in range(len(calls)):
            result = _dict(replies.get(i, {}).get("result"))
            data = result.get("structuredContent")
            out.append(data if isinstance(data, dict) and not result.get("isError") else None)
        return out

    def _until_true(self, call, done, deadline):
        """Read `call` again until done(reply), for half a second at most."""
        end = min(deadline, time.monotonic() + SETTLE_SECONDS)
        while time.monotonic() < end:
            if done(_dict(self._ask([call], deadline)[0])):
                return
            time.sleep(0.02)

    def _levels(self, deadline):
        """(the master's id, its loudness or None, {route id: peak in dB}): from the stream, else from meters_get."""
        frame = self.loudness.latest(self.engine)
        if frame is None:
            polled = _dict(self._ask([("meters_get", {})], deadline)[0])
            peaks = {str(r.get("id")): self._level(r, "peakDb") for r in _list(polled.get("routes"))}
            return _dict(polled.get("master")).get("id"), None, peaks
        peaks = {str(r.get("id")): self._level({"p": self._loudest(r)}, "p") for r in _list(frame.get("routes"))}
        master = _dict(frame.get("master"))
        return master.get("id"), master, peaks

    @staticmethod
    def _level(route, key):
        """A meter that is there and says null is silent (the engine cannot write minus infinity)."""
        if key not in route:
            return None
        level = _number(route[key])
        return SILENT_DB if level is None else max(SILENT_DB, level)

    @staticmethod
    def _loudest(route):
        return max((p for p in map(_number, route.get("peakDb") or []) if p is not None), default=None)

    def _tracks(self, listed, master):
        """The tracks and buses a device is shown: not the master."""
        rows = _list(_dict(listed).get("tracks"))
        if master is None:                                          # an engine without meters: the bus the session came with
            master = next((t.get("id") for t in rows if t.get("type") == "bus" and t.get("name") == "Master"), None)
        return [t for t in rows if isinstance(t.get("id"), str) and t["id"] != master and not t.get("hidden")]

    # ------------------------------------------------ the state
    def state(self):
        """What is true now. Two devices, or one that asks very often, share an answer for as long as it is worth:
        0.1 s, more when the session is so large that reading it takes a while."""
        with self._lock:
            began = time.monotonic()
            if self._state is None or began >= self._until:
                self._state = self._read(began + ENGINE_SECONDS)
                done = time.monotonic()
                self._until = done + max(0.1, min(1.0, 4 * (done - began)))
            return dict(self._state, rev=self._rev)

    def _read(self, deadline):
        engine = self.engine
        if not engine.connected():
            return {"rev": 0, "session": None, "transport": None, "meters": None, "tracks": []}
        url = engine.url()
        try:
            info, listed, tempo = self._ask([("session_get_info", {}), ("tracks_list", {"includeHidden": False}),
                                             ("tempo_get_map", {})], deadline)
            if info is None:
                raise Busy()
            master, loud, peaks = self._levels(deadline)
            rows = self._tracks(listed, master)
            details = self._ask([("track_get_info", {"id": t["id"]}) for t in rows], deadline) if rows else []
        except Busy:                                                # a session is open and nothing more is known
            name = self._name[1] if self._name[0] == url else "Session"
            return {"rev": 0, "session": {"name": name, "sample_rate": None, "dirty": None},
                    "transport": {"rolling": None, "bpm": None, "bar": None, "beat": None}, "meters": None, "tracks": []}
        self._name = (url, _text(info.get("sessionName")) or "Session")
        at = _dict(info.get("transport"))
        rate = _number(info.get("sampleRate"))
        bar, beat = bar_and_beat(_dict(tempo), _number(at.get("sample")), rate)
        rolling = at.get("rolling")
        return {
            "rev": 0,
            "session": {"name": self._name[1], "sample_rate": rate,
                        "dirty": bool(engine.unsaved()) if engine.mode == "engine" else None},
            "transport": {"rolling": rolling if isinstance(rolling, bool) else None, "bpm": _number(at.get("bpm")),
                          "bar": bar, "beat": beat},
            "meters": self._meters(loud),
            "tracks": [self._track(t, _dict(d), peaks) for t, d in zip(rows, details)],
        }

    @staticmethod
    def _meters(master):
        if master is None:
            return None
        crest = [p - r for p, r in zip(map(_number, master.get("peakDb") or []), map(_number, master.get("rmsDb") or []))
                 if p is not None and r is not None]
        return {"integrated_lufs": _number(master.get("integratedLufs")), "short_term_lufs": _number(master.get("shortTermLufs")),
                "true_peak_dbtp": _number(master.get("truePeakDb")), "crest_db": round(max(crest), 2) if crest else None}

    @staticmethod
    def _track(listed, detail, peaks):
        gain, pan = _number(_dict(detail.get("fader")).get("db")), _number(_dict(detail.get("pan")).get("position"))
        flag = lambda key: detail[key] if isinstance(detail.get(key), bool) else None
        return {"id": listed["id"], "name": _text(listed.get("name")),
                "gain_db": None if gain is None else max(SILENT_DB, gain),
                "pan": None if pan is None else round(1 - 2 * pan, 4) + 0.0,          # the engine: 0 right, 1 left
                "mute": flag("mute"), "solo": flag("solo"), "peak_db": peaks.get(listed["id"])}

    # ------------------------------------------------ the two changes
    def _change(self, work):
        """Run one change alone and answer with the state it left."""
        deadline = time.monotonic() + ENGINE_SECONDS                 # waiting for the lock counts
        with self._lock:
            if not self.engine.connected():
                raise Refused(409, "No session is open.")
            try:
                changed = work(deadline)
            except Busy:
                self._state = None                                  # it may or may not have happened
                raise Refused(409, "The desktop is busy. Try again in a moment.") from None
            if changed:
                self._rev += 1
            self._state = None
            return self.state()

    def transport(self, body):
        if set(body) - {"action"}:
            raise Refused(400, "Unknown field in the request.")
        action = body.get("action")
        if not isinstance(action, str) or action not in ("play", "stop", "return"):
            raise Refused(400, "The action must be play, stop or return.")

        def work(deadline):
            read = ("transport_get_state", {})
            before = _dict(self._ask([read], deadline)[0])
            if action != "return" and before.get("rolling") is (action == "play"):
                return False
            tool = {"play": "transport_play", "stop": "transport_stop", "return": "transport_goto_start"}[action]
            if self._ask([(tool, {})], deadline)[0] is None:
                raise Refused(409, "The desktop cannot do that right now. It may be exporting.")
            was = _number(before.get("sample")) or 0

            def done(now):
                if action != "return":
                    return now.get("rolling") is (action == "play")
                at = _number(now.get("sample"))                     # it stops for a moment on the way there
                there = now.get("rolling") is before.get("rolling") and now.get("state") != "locating"
                return there and at is not None and (at < was or at == 0)
            self._until_true(read, done, deadline)
            return True
        return self._change(work)

    def track(self, body):
        wanted = {k: v for k, v in body.items() if k != "id"}
        if not isinstance(body.get("id"), str):
            raise Refused(400, "The track id must be a string.")
        if set(wanted) - {"gain_db", "pan", "mute", "solo"}:
            raise Refused(400, "Unknown field in the request.")
        if not wanted:
            raise Refused(400, "Nothing to change.")
        for key, low, high in (("gain_db", SILENT_DB, 6.0), ("pan", -1.0, 1.0)):
            if key in wanted:
                value = _number(wanted[key])
                if value is None:
                    raise Refused(400, f"{key} must be a number.")
                if not low <= value <= high:
                    raise Refused(400, f"{key} must be between {low:g} and {high:g}.")
                wanted[key] = value
        for key in ("mute", "solo"):
            if key in wanted and not isinstance(wanted[key], bool):
                raise Refused(400, f"{key} must be true or false.")

        def work(deadline):
            master, _, _ = self._levels(deadline)
            row = next((t for t in self._tracks(self._ask([("tracks_list", {"includeHidden": False})], deadline)[0], master)
                        if t["id"] == body["id"]), None)
            if row is None:
                raise Refused(404, "No track with that id.")
            read = ("track_get_info", {"id": row["id"]})
            now = self._track(row, _dict(self._ask([read], deadline)[0]), {})
            if "pan" in wanted and now["pan"] is None:
                raise Refused(400, "This track has no pan.")
            new = {k: v for k, v in wanted.items() if now[k] != v}
            calls = {
                "gain_db": lambda v: ("track_set_fader_db", {"db": ENGINE_SILENT_DB if v <= SILENT_DB else v}),
                "pan": lambda v: ("track_set_pan", {"position": (1 - v) / 2}),
                "mute": lambda v: ("track_set_mute", {"value": v}),
                "solo": lambda v: ("track_set_solo", {"value": v}),
            }
            if not new:
                return False
            made = [calls[k](v) for k, v in new.items()]
            replies = self._ask([(tool, dict(a, id=row["id"])) for tool, a in made], deadline)
            if None in replies:
                self._state = None
                raise Refused(409, "The desktop did not accept that change.")
            level = lambda k, v: ENGINE_SILENT_DB if k == "gain_db" and v <= SILENT_DB else v
            for k, v in new.items():
                if now[k] is not None:
                    EDITS.add(row["id"], k, level(k, now[k]), level(k, v))
            flags = {k: v for k, v in new.items() if k in ("mute", "solo")}
            if flags:
                self._until_true(read, lambda d: all(d.get(k) is v for k, v in flags.items()), deadline)
            return True
        return self._change(work)


# ---------------------------------------------------------------- what the desktop's Undo takes back
class Edits:
    """The changes the phones made, for the undo list of the DAW's page (js/store.js phoneEdits; they come with
    GET /api/daw/state). A gain or pan that goes on changing within DRAG_SECONDS is one finger's drag: one change."""
    DRAG_SECONDS, KEEP = 2.0, 64

    def __init__(self, now=time.monotonic):
        self._now, self._lock, self._list, self._n = now, threading.Lock(), [], 0

    def add(self, track, key, before, after):
        with self._lock:
            last, at = self._list[-1] if self._list else None, self._now()
            if last and key in ("gain_db", "pan") and (last["id"], last["key"]) == (track, key) and at - last["_at"] <= self.DRAG_SECONDS:
                last.update(after=after, _at=at)
                return
            self._n += 1
            self._list = [*self._list[1 - self.KEEP:],
                          {"n": self._n, "id": track, "key": key, "before": before, "after": after, "t": round(time.time() * 1000), "_at": at}]

    def list(self):
        with self._lock:
            return [{k: v for k, v in e.items() if k != "_at"} for e in self._list]


EDITS = Edits()


def phone_edits():
    """The phones' changes, or None while no phone can make one and none did."""
    with _LINKS_LOCK:
        links = list(_LINKS.values())
    return EDITS.list() or ([] if any(x.running for x in links) else None)


# ---------------------------------------------------------------- the second server
def _no_constant(name):
    raise ValueError(name)


def _no_repeats(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("a repeated key")
    return out


class LinkServer(LocalServer):
    """Listens on one address and answers the link's routes only. close() ends open connections too."""
    daemon_threads = True

    def __init__(self, address, pairing, desktop, desk, watchdog):
        self.pairing, self.desktop, self.desk, self.watchdog = pairing, desktop, desk, watchdog
        self._room = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self._live, self._live_lock, self._closed = set(), threading.Lock(), False
        self._per_address = {}                                          # address -> open connections (not counted: this computer)
        super().__init__(address, Handler)
        threading.Thread(target=self.serve_forever, args=(0.1,), name="studio-link", daemon=True).start()

    def verify_request(self, request, client_address):
        return shareable(client_address[0]) or client_address[0].startswith("127.")

    def _release_request(self, request, client_address):
        host = client_address[0]
        with self._live_lock:
            self._live.discard(request)
            if not host.startswith("127."):
                left = self._per_address.get(host, 0) - 1
                if left > 0:
                    self._per_address[host] = left
                else:
                    self._per_address.pop(host, None)        # never grows with addresses that have gone
        self._room.release()

    def process_request(self, request, client_address):
        host = client_address[0]
        counted = not host.startswith("127.")
        with self._live_lock:
            if counted and self._per_address.get(host, 0) >= MAX_PER_ADDRESS:
                full = True
            else:
                full = not self._room.acquire(blocking=False)
            if not full:
                self._live.add(request)
                if counted:
                    self._per_address[host] = self._per_address.get(host, 0) + 1
        if full:
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._release_request(request, client_address)
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._release_request(request, client_address)

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], OSError):               # someone hanging up is not news
            traceback.print_exc()

    @property
    def closed(self):
        return self._closed

    def close(self):
        self._closed = True
        self.shutdown()
        self.server_close()
        with self._live_lock:
            live = list(self._live)
        for connection in live:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def send_sound(h, sound):
    """Answer a request with a sound, or the part of it that was asked for. `h` is the handler of this server or of the app's own."""
    with open(sound.path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        status, first, last = 200, 0, size - 1
        asked = re.fullmatch(r"bytes=([0-9]{0,18})-([0-9]{0,18})", (h.headers.get("Range") or "").strip())
        if asked and any(asked.groups()):                       # anything else is answered with the whole file, as the standard says
            start, end = asked.groups()
            if start:
                first, last = int(start), min(int(end or last), last)
            else:
                first = max(0, size - int(end))
            status = 206
            if start and end and int(end) < first:
                status, first, last = 200, 0, size - 1
            elif first >= size:
                raise Refused(416, "The file is shorter than that.", {"Content-Range": f"bytes */{size}"})
        left = last - first + 1
        h.send_response(status)
        for k, v in {"Content-Type": sound.kind, "Content-Length": str(left), "Accept-Ranges": "bytes", "Cache-Control": "no-store"}.items():
            h.send_header(k, v)
        if isinstance(h, Handler):                              # the app's own server puts it on every answer
            h.send_header("X-Content-Type-Options", "nosniff")
        if status == 206:
            h.send_header("Content-Range", f"bytes {first}-{last}/{size}")
        if not getattr(h, "_read_all", True):
            h.close_connection = True
            h.send_header("Connection", "close")
        h.end_headers()
        f.seek(first)
        while h.command != "HEAD" and left:
            try:
                block = f.read(min(left, 1 << 18))
            except OSError:                                     # the disk went away
                block = b""
            if not block:                                       # it became shorter meanwhile: the length promised cannot be kept
                h.close_connection = True
                break
            h.wfile.write(block)
            left -= len(block)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "HypnoMix", ""
    timeout = IDLE_SECONDS
    disable_nagle_algorithm = True

    def log_message(self, *a):
        pass

    def handle_one_request(self):
        self._clock, self._read_all = None, False
        try:
            if not self.rfile.peek(1):
                self.close_connection = True
                return
            self._clock = self.server.watchdog.arm(READ_SECONDS, self._give_up)
            super().handle_one_request()
        except (OSError, ValueError):
            self.close_connection = True
        finally:
            self.server.watchdog.disarm(self._clock)

    def _give_up(self):
        if not self._read_all:                                      # the clock is for the request, not for the answer
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def send_error(self, code, message=None, explain=None):
        """The library's own refusals (a bad request line, a method it has never heard of), as the link words them."""
        self.close_connection = True
        if code == 501:
            code, message = 405, "Method not allowed"
        self._send(code, {"error": (message or "Bad request").rstrip(".") + "."})

    def _send(self, status, payload, headers=None):
        data = json.dumps(payload, allow_nan=False).encode()
        self.send_response(status)
        for k, v in {"Content-Type": "application/json; charset=utf-8", "Content-Length": str(len(data)),
                     "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", **(headers or {})}.items():
            self.send_header(k, v)
        if not self._read_all:                                      # what was not read would be taken for the next request
            self.close_connection = True
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _send_file(self, sound):
        send_sound(self, sound)

    def _from_an_app(self):
        """Not a browser, and asking for this computer by an address or a local name."""
        if self.headers.get("Origin") is not None or self.headers.get("Sec-Fetch-Site") is not None:
            return False
        host = (self.headers.get("Host") or "").lower().rsplit(":", 1)[0]
        return host == self.server.server_address[0] or bool(
            re.fullmatch(r"[a-z0-9-]*[a-z-][a-z0-9-]*|(?:[a-z0-9-]+\.)+(?:local|ts\.net)", host))

    def _body(self, optional=False, limit=MAX_BODY, sound=False):
        lengths = self.headers.get_all("Content-Length") or []
        if self.headers.get("Transfer-Encoding") is not None or len(lengths) > 1 or not (lengths or optional):
            raise Refused(400, "Send the body with one Content-Length.")
        size = lengths[0].strip() if lengths else "0"
        if not re.fullmatch(r"[0-9]{1,18}", size):
            raise Refused(400, "Content-Length is not valid.")
        if int(size) > limit:
            raise Refused(413, "The request is too large.")
        kinds = self.headers.get_all("Content-Type") or []
        if int(size) and not sound and (len(kinds) != 1 or self.headers.get_content_type() != "application/json"):
            raise Refused(415, "Send the body as application/json.")
        data = self.rfile.read(int(size))
        if len(data) < int(size):
            raise Refused(400, "The request ended early.")
        self._read_all = True
        return data

    def _json(self, limit=MAX_BODY):
        data = self._body(limit=limit)
        try:
            value = json.loads(data.decode("utf-8"), parse_constant=_no_constant, object_pairs_hook=_no_repeats)
        except (ValueError, RecursionError):
            raise Refused(400, "The body is not valid JSON.") from None
        if not isinstance(value, dict):
            raise Refused(400, "The body must be a JSON object.")
        return value

    def _device(self):
        kind, _, token = (self.headers.get("Authorization") or "").partition(" ")
        device = self.server.pairing.device_of(token) if kind == "Bearer" and token else None
        if device is None:
            raise Refused(401, "A valid token is required.", {"WWW-Authenticate": "Bearer"})
        return device

    def _pair(self):
        body = self._json()
        code, device = body.get("code"), body.get("device")
        if set(body) - {"code", "device"}:
            raise Refused(400, "Unknown field in the request.")
        if not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code):
            raise Refused(400, "The code must be 6 digits.")
        if not isinstance(device, str) or not 1 <= len(device) <= 64:
            raise Refused(400, "The device name must be 1 to 64 characters.")
        return {"token": self.server.pairing.pair(code, device, self.client_address[0])}

    def _unpair(self, device):
        self._body(optional=True)
        try:
            self.server.pairing.forget(device)
        except OSError:
            raise Refused(503, "The desktop could not save that.") from None
        return {"unpaired": True}

    def _remix(self, route):
        """Everything below remix/: (status, answer) or a file. Which song, note or order is remix_desk.py's business."""
        device, desk = self._device(), self.server.desk
        if not desk.on:
            raise Refused(503, "Remixes are switched off on the computer.", {"Retry-After": "60"})          # the phone keeps a note and sends it later
        if route == "api/app/v1/auth/logout" and self.command == "POST":
            return 200, self._unpair(device)
        body, kind = {}, ""
        if self.command in ("GET", "HEAD"):
            self._read_all = not (self.headers.get("Content-Length") or self.headers.get("Transfer-Encoding"))
        elif self.command == "DELETE":
            self._body(optional=True)
        elif self.command != "POST":
            raise Refused(405, "Method not allowed.", {"Allow": "GET, HEAD, POST, DELETE"})
        elif route.startswith("api/owner/voice/"):
            kind = self.headers.get_content_type()
            if kind not in RD.RECORDINGS:
                raise Refused(415, "Send the recording as mp4, webm, mpeg, ogg or wav.")
            self.server.watchdog.disarm(self._clock)
            self._clock = self.server.watchdog.arm(RECORDING_SECONDS, self._give_up)
            body = self._body(limit=RD.MAX_RECORDING, sound=True)
        else:
            body = self._json(limit=RD.MAX_JSON)
        key = self.headers.get("Idempotency-Key") or ""
        if len(key) > 200:
            raise Refused(400, "The Idempotency-Key is too long.")
        query = dict(parse_qsl(self.path.partition("?")[2]))
        return desk.answer(self.command, route, query, body, kind, key, self.server.desktop.hello()["name"], device=device)

    def _hello(self):
        hello = self.server.desktop.hello()
        return dict(hello, features=["remixes"]) if self.server.desk.on else hello

    def _answer(self):
        if self.server.closed or not self._from_an_app():
            raise Refused(403, "This is not allowed from here.")
        path = self.path.split("?", 1)[0]
        route = path[len(BASE):] if path.startswith(BASE) else ""
        if route.startswith("remix/"):
            return self._remix(route[len("remix/"):])
        methods = {"hello": "GET", "pair": "POST", "state": "GET", "transport": "POST", "track": "POST", "unpair": "POST"}
        if route not in methods:
            raise Refused(404, "No such route.")
        device = None if route in ("hello", "pair") else self._device()   # before a byte of the body is read
        if self.command != methods[route]:
            raise Refused(405, "Method not allowed.", {"Allow": methods[route]})
        if methods[route] == "GET":
            self._read_all = not (self.headers.get("Content-Length") or self.headers.get("Transfer-Encoding"))
        desktop = self.server.desktop
        return {"hello": self._hello, "pair": self._pair, "state": desktop.state, "unpair": lambda: self._unpair(device),
                "transport": lambda: desktop.transport(self._json()), "track": lambda: desktop.track(self._json())}[route]()

    def _dispatch(self):
        try:
            result = self._answer()
            if isinstance(result, RD.Sound):
                return self._send_file(result)
            answer = (*result, None) if isinstance(result, tuple) else (200, result, None)
        except Refused as r:
            answer = r.status, {"error": r.message}, r.headers
        except OSError:
            raise
        except Exception:
            traceback.print_exc()
            answer = 500, {"error": "Something went wrong on the desktop."}, None
        self._send(*answer)
        if not self._read_all:
            self._linger()

    def _linger(self):
        """Closing on unread bytes can reset the connection before the refusal is read: take a little of what is left."""
        try:
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(0.2)
            for _ in range(16):
                if not self.connection.recv(65536):
                    break
        except OSError:
            pass

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _dispatch


# ---------------------------------------------------------------- the switch
class StudioLink:
    """Turns the second server on and off, and follows this computer's addresses while it is on."""

    def __init__(self, port, watchdog, path=None, engine=None, addresses=own_addresses):
        name = "studio-link.json" if int(port) == AC.DEFAULT_PORT else f"studio-link-{int(port)}.json"
        self.port, self.addresses, self._watchdog = port, addresses, watchdog
        self.pairing = Pairing(path or AC._home_dir() / name)
        self.desktop, self.desk = Desktop(engine), RD.Desk()
        self.desk.paired = self._paired
        self._lock = threading.RLock()
        self._servers, self._problem = {}, ""
        self._stop = None                                           # the watcher's Event while it is on

    def _paired(self):
        """The ids of every paired phone. The desk is shared: a second copy of the app has a port, and a list of phones, of its own."""
        others = [Pairing(f) for f in AC._home_dir().glob("studio-link*.json") if f != self.pairing.path]
        return {d["id"] for p in [self.pairing, *others] for d in p.devices()}

    @property
    def running(self):
        with self._lock:
            return self._stop is not None

    def start(self):
        with self._lock:
            if self._stop is None:
                self._stop = threading.Event()
                self._listen()
                self.desk.start()
                threading.Thread(target=self._watch, args=(self._stop,), name="studio-link-watch", daemon=True).start()

    def stop(self):
        with self._lock:
            if self._stop is not None:
                self._stop.set()
                self._stop = None
            servers, self._servers, self._problem = list(self._servers.values()), {}, ""
            self.pairing.drop_code()
            self.desktop.loudness.stop()
            self.desktop = Desktop(self.desktop._given)
        self.desk.stop()
        for s in servers:
            s.close()

    def _watch(self, stop):
        while not stop.wait(WATCH_SECONDS):
            with self._lock:
                if stop is not self._stop:
                    return
                self._listen()

    def _listen(self):
        """Listen on every address this computer has now, and on none it no longer has."""
        now = list(self.addresses())
        for gone in set(self._servers) - set(now):
            self._servers.pop(gone).close()
        self._problem = "" if now else "This computer is not on a local network or Tailscale right now."
        for address in now:
            if address not in self._servers:
                try:
                    self._servers[address] = LinkServer((address, self.port), self.pairing, self.desktop, self.desk, self._watchdog)
                except OSError as e:
                    self._problem = f"Could not listen on {address}:{self.port} ({e.strerror or e})."

    def set_on(self, on):
        """The saved switch. OSError when it cannot be saved: then nothing changes."""
        self.pairing.set_on(on)
        self.start() if on else self.stop()

    def status(self):
        with self._lock:
            code = self.pairing.code()
            return {"on": self.running, "addresses": [f"{a}:{s.server_port}" for a, s in self._servers.items()],
                    "problem": self._problem, "code": code[0] if code else None,
                    "code_seconds": math.ceil(code[1]) if code else 0, "devices": self.pairing.devices(), "remixes": self.desk.status()}


_LINKS, _LINKS_LOCK = {}, threading.Lock()


def link(port, watchdog):
    """The app's one StudioLink for the port it runs on."""
    with _LINKS_LOCK:
        if port not in _LINKS:
            _LINKS[port] = StudioLink(port, watchdog)
        return _LINKS[port]


def handle_post(studio, path, body):
    """The page's buttons, on the app's own this-computer-only server -> (status, answer), or None when not one of them."""
    try:
        if path == "/api/studio-link":
            if set(body) != {"on"} or not isinstance(body["on"], bool):
                return 400, {"error": "say whether Studio Link should be on: true or false"}
            studio.set_on(body["on"])
        elif path == "/api/studio-link/code":
            if not studio.running:
                return 409, {"error": "turn Studio Link on first"}
            studio.pairing.new_code()
        elif path == "/api/studio-link/forget":
            if not isinstance(body.get("id"), str):
                return 400, {"error": "say which device to forget"}
            if not studio.pairing.forget(body["id"]):
                return 404, {"error": "that device is not paired"}
        elif path == "/api/studio-link/remixes":
            if set(body) != {"on"} or not isinstance(body["on"], bool):
                return 400, {"error": "say whether remixes should be on: true or false"}
            studio.desk.set(on=body["on"])
        elif path in ("/api/studio-link/folder", "/api/studio-link/choose"):
            folder = body.get("folder")
            if path.endswith("/choose"):                            # opens a window and waits for the person
                from hypnomix.app import picker
                try:
                    folder = picker.open_folder("Choose the project folder the agent works in", studio.desk.switches()["folder"] or None)
                except picker.PickUnavailable as e:
                    return 500, {"error": str(e)}
                if not folder:                                      # cancelled
                    return 200, studio.status()
            if not isinstance(folder, str) or not os.path.isabs(folder) or not os.path.isdir(folder):
                return 400, {"error": "that folder is not there"}
            studio.desk.set(folder=os.path.realpath(folder))
        elif path == "/api/studio-link/agent":
            on, program = body.get("on"), body.get("program", "t3")
            if set(body) - {"on", "program"} or not isinstance(on, bool) or program not in RD.PROGRAMS:
                return 400, {"error": "say whether an agent may be started, and with which program"}
            if on and not RD.find_program(program):
                return 409, {"error": f"{RD.PROGRAMS[program]} was not found on this computer"}
            if on and not os.path.isdir(studio.desk.switches()["folder"]):
                return 409, {"error": "choose the project folder first"}
            studio.desk.set(agent=on, program=program)
        else:
            return None
    except OSError as e:
        return 500, {"error": f"could not save that ({e.strerror or e}); nothing was changed"}
    return 200, studio.status()


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>HypnoMix: Studio Link</title>
<style>
:root{color-scheme:light dark;--bg:#0f1217;--card:#161a22;--ink:#f2f5fa;--soft:#9ca7b8;--line:#374357;--go:#f5a623;--on-go:#140d02;--bad:#ff9a8a}
@media (prefers-color-scheme:light){:root{--bg:#f7f4ee;--card:#fff;--ink:#1a1816;--soft:#4a433c;--line:#c6bcad;--go:#2563eb;--on-go:#fff;--bad:#b53524}}
body{font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif;max-width:560px;margin:8vh auto;padding:0 20px;
color:var(--ink);background:var(--bg)}
main{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:24px}
h1{font-size:1.35rem;margin:0 0 6px}h2{font-size:1rem;margin:24px 0 6px}p{margin:0 0 12px;color:var(--soft)}a{color:var(--go)}
button{padding:10px 16px;border:1px solid var(--line);border-radius:7px;background:none;color:var(--ink);font:inherit;cursor:pointer;flex:none}
button:disabled{opacity:.5;cursor:default}button.go{background:var(--go);border-color:var(--go);color:var(--on-go);font-weight:650}
button:focus-visible,a:focus-visible{outline:2px solid var(--go);outline-offset:2px}
#code{font:600 2.2rem/1.2 ui-monospace,Menlo,Consolas,monospace;letter-spacing:.18em;color:var(--ink);margin:0}
ul{list-style:none;margin:0;padding:0}li{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:8px 0;
border-top:1px solid var(--line);overflow-wrap:anywhere}#error{color:var(--bad)}[hidden]{display:none!important}
input,select{font:inherit;color:var(--ink);background:var(--bg);border:1px solid var(--line);border-radius:7px;padding:9px 10px;min-width:0}
input{flex:1}.row{display:flex;align-items:center;gap:8px;margin:4px 0 12px}label{display:inline-block;margin:0 6px 4px 0}
input:focus-visible,select:focus-visible{outline:2px solid var(--go);outline-offset:2px}
</style></head><body><main>
<h1>Studio Link</h1>
<p>Use the HypnoMix app on your phone or tablet to play, stop and mix the session that is open here.</p>
<p>On ordinary Wi-Fi this connection is not encrypted, so someone on the same network could read it and use it too.
Use it on a network you trust, or with Tailscale, which encrypts it.</p>
<p id="state" role="status"></p><p id="error" role="alert"></p>
<button id="switch" class="go" type="button" hidden></button>
<section id="more" hidden>
<h2>Address</h2><p id="addresses"></p>
<h2>Pair a device</h2><p id="code" role="status" hidden></p><p id="left"></p>
<button id="newcode" type="button">Show a pairing code</button></section>
<section id="paired" hidden><h2>Paired devices</h2><ul id="devices"></ul></section>
<section id="desk" hidden>
<h2>Remixes on paired devices</h2>
<p>Paired devices can hear the songs in your renders folder, one folder per song, and send notes, stars and orders for new versions.
They cannot change or delete a sound file.</p>
<p id="remixstate" role="status"></p><button id="remixes" type="button"></button>
<p style="margin-top:12px">Away from home: install Tailscale on this computer and on the phone, sign in to the same account on both, and use the
address above that starts with 100.</p>
<div id="agentpart" hidden>
<h2>Start an AI agent for orders</h2>
<p>An order from a paired device starts an agent here without asking again. It works in the project folder you choose, with the rights
you gave the program. It can usually read and change files and run programs on this computer as you, and it may use up paid credit. It
reads what was written on the phone. So pair only your own devices, and forget one that is lost.</p>
<p>One order runs at a time, with at most 3 open and 20 started in 24 hours. Off, orders wait here.</p>
<div class="row"><label for="program">Program</label><select id="program"></select></div>
<p id="noprogram">T3 Code was not found on this computer. Install it, open it once, and come back.</p>
<label for="folder">Project folder (a project in that program)</label>
<div class="row"><input id="folder" type="text" spellcheck="false" autocomplete="off"><button id="choose" type="button">Choose</button></div>
<p id="agentstate" role="status"></p><button id="agent" type="button"></button></div></section>
<p style="margin-top:24px"><a href="/">Back to HypnoMix</a></p>
</main><script>
const TOKEN = '__TOKEN__', $ = (id) => document.getElementById(id);
let on = false, shown = '', desk = {}, offered = '', lost = false;
function text(id, s) { if ($(id).textContent !== s) $(id).textContent = s; }
function show(s) {
  on = s.on;
  text('state', on ? 'Studio Link is on.' : 'Studio Link is off. Only this computer can reach HypnoMix.');
  text('switch', on ? 'Turn off' : 'Turn on');
  $('switch').hidden = false; $('switch').classList.toggle('go', !on);
  $('more').hidden = !on;
  text('addresses', [s.addresses.join('  or  '), s.problem].filter(Boolean).join(' '));
  $('code').hidden = !s.code; text('code', s.code || '');
  text('left', s.code ? 'Type this in the app. It works once, for ' + Math.ceil(s.code_seconds / 60) + ' more min.' : 'A code pairs one device and is only needed once.');
  text('newcode', s.code ? 'Show a new code' : 'Show a pairing code');
  $('paired').hidden = !s.devices.length;
  showDesk(s.remixes);
  const key = JSON.stringify(s.devices);
  if (key === shown) return;
  shown = key;
  $('devices').replaceChildren(...s.devices.map((d) => {
    const li = document.createElement('li'), name = document.createElement('span'), b = document.createElement('button');
    name.textContent = d.name + ', paired ' + new Date(d.paired * 1000).toLocaleDateString();
    b.type = 'button'; b.textContent = 'Forget'; b.setAttribute('aria-label', 'Forget ' + d.name);
    b.addEventListener('click', () => call('/api/studio-link/forget', { id: d.id }));
    li.append(name, b); return li;
  }));
}
function showDesk(d) {
  desk = d;
  $('desk').hidden = !on; $('agentpart').hidden = !d.on;
  text('remixstate', d.on ? 'Remixes are on.' : 'Remixes are off.');
  text('remixes', d.on ? 'Turn remixes off' : 'Turn remixes on');
  const list = JSON.stringify(d.programs);
  if (list !== offered) {
    offered = list;
    $('program').replaceChildren(...d.programs.map((p) => new Option(p.name, p.id)));
  }
  $('program').hidden = !d.programs.length; $('noprogram').hidden = !!d.programs.length;
  if (document.activeElement !== $('folder')) $('folder').value = d.folder;
  const open = d.open + (d.open === 1 ? ' order is' : ' orders are') + ' open.';
  text('agentstate', (d.agent ? 'Orders start an agent. ' : 'Orders wait until you turn this on. ') + open + (d.trouble ? ' The last start failed: ' + d.trouble : ''));
  text('agent', d.agent ? 'Stop starting agents' : 'Start agents for orders');
  $('agent').disabled = !d.agent && !(d.programs.length && d.folder);
}
async function call(url, body) {
  try {
    const r = await fetch(url, body ? { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Hypnomix': TOKEN }, body: JSON.stringify(body) }
      : { cache: 'no-store', headers: { 'X-Hypnomix': TOKEN } });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error);
    if (body || lost) text('error', '');
    lost = false;
    show(j);
  } catch (e) {
    lost = e instanceof TypeError;
    text('error', lost ? 'HypnoMix is not answering. Is it still open?' : 'That did not work: ' + e.message);
    if (body) $('error').scrollIntoView({ block: 'center' });      // the button may be far below it
  }
}
$('switch').addEventListener('click', () => call('/api/studio-link', { on: !on }));
$('newcode').addEventListener('click', () => call('/api/studio-link/code', {}));
$('remixes').addEventListener('click', () => call('/api/studio-link/remixes', { on: !desk.on }));
$('agent').addEventListener('click', () => call('/api/studio-link/agent', { on: !desk.agent, program: $('program').value || 't3' }));
$('choose').addEventListener('click', () => call('/api/studio-link/choose', {}));
$('folder').addEventListener('change', () => call('/api/studio-link/folder', { folder: $('folder').value }));
call('/api/studio-link');
setInterval(() => { if (!document.hidden) call('/api/studio-link'); }, 2000);
</script></body></html>"""
