"""Python side of the live link to the open .logicx project: a typed API over the logic-pro-mcp server.

    from hypnomix.logic.client import Logic
    with Logic() as lg:                       # starts the server (our child process), stops it on exit
        lg.status()                           # is the DAW running, which project, permissions, channels
        lg.tracks()                           # name, kind, fader (position and dB), pan, mute, solo
        lg.plugins(track)                     # the insert chain of one track
        lg.params(track, insert_ref, names)   # the readable parameters of one insert (opens its editor)
        lg.markers(); lg.tempo()
        lg.write_volume(track, db)            # one fader move, read back: Write(state="A"|"B"|"C", ...)

The server is logic-pro-mcp (MIT, github.com/MongLong0214/logic-pro-mcp), built outside HypnoMix and found by
`server_path()`: HYPNOMIX_LOGIC_MCP, then <HypnoMix home>/logic-mcp/LogicProMCP, then `LogicProMCP` on the PATH. It
controls the DAW through the macOS accessibility interface and reads every write back; HypnoMix keeps its own rules on
top (approval, small moves, an independent read after each write: see hypnomix/logic/cli.py). The server is never
asked to look for updates (no network), to save, or to touch anything but the three phase-1 controls.

Units. The server speaks a fader POSITION from 0 to 1 (its own contract), not dB. Underneath it is the DAW's raw fader
step (0..233); the server maps position <-> step with a fixed table (SERVER_TAPER, copied from its source) and the DAW
maps step -> dB by a law MEASURED on a live project (FADER_LAW: every step 0..233 set through the accessibility
interface and the dB the DAW itself displayed read back). A write is judged on the step the server reads back (exact).

Pan: the track header's pan slider runs 0..127 and the server reports (raw - 63.5) / 63.5, so the DAW's centre (64)
arrives as 1/127. HypnoMix converts back to the DAW's own pan value (-64..+63, 0 = centre, shown "C").

Keystrokes. Some server operations can fall back to posting keyboard events, which macOS delivers to the FRONTMOST app:
if the DAW is not in front they would type into whatever the person is using. HypnoMix asks only for the operations in
OPS; those marked "keys" are refused unless the DAW is frontmost at that moment, and HypnoMix never brings it forward.
"""
import math
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from hypnomix.logic.mcp import McpError, Stdio

SERVER_NAME = "LogicProMCP"
APP_BUNDLE = "com.apple.logic10"     # the DAW's bundle id (its process is found by this, not by name)
TOOL_TIMEOUT = 45.0             # one tool call (a write walks the accessibility tree and reads it back)
READ_TIMEOUT = 30.0

# The server's position <-> raw-step taper (its AXValueExtractors.logicMixerFaderContractToPosition), on a 0..1 slider
# fraction of RAW_MAX steps.
RAW_MAX = 233
SERVER_TAPER = ((0.0, 0.0), (0.2, 0.1072961373390558), (0.4, 70.0 / 233.0), (0.5, 0.4206008583690987),
                (0.6, 0.48497854077253216), (0.8, 0.8111587982832618), (1.0, 1.0))

# The DAW's fader law, measured (2026-12, live, accessibility only): raw step -> the dB the DAW displays. Linear in dB
# between these points (5 dB a step at the bottom, 0.1 dB a step above -6 dB); step 0 is -inf, 173 is 0.0 dB, 233 is
# +6.0 dB. Every one of the 234 steps matched this table to the displayed 0.1 dB.
FADER_LAW_SOURCE = "measured"
FADER_LAW = ((1, -95.0), (8, -60.0), (17, -42.0), (29, -30.0), (53, -18.0), (113, -6.0), (233, 6.0))
PAN_RAW_CENTRE = 63.5           # the header pan slider's midpoint (0..127), the server's zero
PAN_HALF = 63.5


def _interp(x, pts):
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return y0 + (x - x0) / (x1 - x0) * (y1 - y0) if x1 != x0 else y1
    return pts[-1][1]


def position_to_raw(pos):
    """The server's position (0..1) -> the DAW's raw fader step (0..233, may be fractional)."""
    return _interp(min(max(float(pos), 0.0), 1.0), SERVER_TAPER) * RAW_MAX


def raw_to_position(raw):
    """A raw fader step -> the server's position (0..1)."""
    frac = min(max(float(raw) / RAW_MAX, 0.0), 1.0)
    return _interp(frac, tuple((b, a) for a, b in SERVER_TAPER))


def raw_to_db(raw):
    raw = round(float(raw))
    if raw < 1:
        return float("-inf")
    return round(_interp(min(raw, RAW_MAX), FADER_LAW), 1)


def db_to_raw(db):
    """dB -> the nearest raw step the fader can land on (clamped to 0..233). ValueError for a level that is not a
    number: it must never be read as the top of the fader."""
    if db is None:
        return 0
    db = float(db)
    if math.isnan(db):
        raise ValueError("the level is not a number")
    if db == float("-inf") or db < FADER_LAW[0][1] - 2.5:
        return 0
    if db >= FADER_LAW[-1][1]:
        return RAW_MAX
    raw = _interp(float(db), tuple((b, a) for a, b in FADER_LAW))
    return int(max(1, min(RAW_MAX, round(raw))))


def position_to_db(pos):
    """The server's fader position (0..1) -> dB (-inf at the bottom), by the measured law."""
    try:
        pos = float(pos)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(pos):
        return None
    return raw_to_db(position_to_raw(pos))


def db_to_position(db):
    """dB -> the server's fader position (0..1) of the nearest step the fader can land on."""
    return raw_to_position(db_to_raw(db))


MAX_DB = FADER_LAW[-1][1]       # the top of the fader (+6 dB)


def pan_value(contract):
    """The server's pan (-1..1 around the header's 63.5) -> the DAW's own pan value (-64..+63, 0 = centre)."""
    if contract is None:
        return None
    return int(round(PAN_RAW_CENTRE + float(contract) * PAN_HALF)) - 64


def pan_unit(value):
    """The DAW's pan value -> HypnoMix's -1 (left) .. +1 (right): value/64 to the left, value/63 to the right."""
    if value is None:
        return None
    return value / 64.0 if value < 0 else value / 63.0


def unit_to_pan_value(p):
    p = float(p)
    if math.isnan(p):
        raise ValueError("the pan is not a number")       # never read as hard right
    p = max(-1.0, min(1.0, p))
    return int(round(p * 64)) if p < 0 else int(round(p * 63))


def pan_value_to_contract(value):
    """The DAW's pan value -> what the server's set_pan takes (it aims the header slider at 63.5 + contract * 63.5)."""
    return (value + 64 - PAN_RAW_CENTRE) / PAN_HALF


def pan_label(value):
    if value is None:
        return "?"
    return "C" if value == 0 else f"{abs(value)} {'L' if value < 0 else 'R'}"


# Every server operation HypnoMix asks for, and how the server may carry it out: "ax" = the accessibility interface
# only (safe whatever app is in front); "keys" = may fall back to posting keystrokes (refused unless the DAW is
# frontmost). Anything not listed is refused outright. (From the server's channel routing table.)
OPS = {
    ("logic_system", "permissions"): "ax", ("logic_system", "health"): "ax",
    ("logic_mixer", "set_volume"): "ax", ("logic_mixer", "set_pan"): "ax",
    ("logic_tracks", "mute"): "keys",                  # accessibility, then control surface, then keystrokes
    ("logic_plugins", "get_inventory"): "ax",          # with reveal_mixer false (no menu click, no key)
    ("logic_plugins", "get_param_verified"): "ax",
}
KEYS_REFUSED = ("refused: this operation can fall back to typing keystrokes, which go to the app in front, and the DAW "
                "is not in front. Bring the DAW to the front yourself and run it again (HypnoMix never does that).")


class LogicError(RuntimeError):
    pass


def server_path(explicit=None):
    """The server binary, or None. HYPNOMIX_LOGIC_MCP, then <HypnoMix home>/logic-mcp/LogicProMCP, then the PATH."""
    from hypnomix.core import paths
    cands = [explicit, os.environ.get("HYPNOMIX_LOGIC_MCP"),
             str(Path(paths.HOME) / "logic-mcp" / SERVER_NAME), shutil.which(SERVER_NAME)]
    for c in cands:
        if not c:
            continue
        try:
            p = Path(c).expanduser()
            if p.is_file() and os.access(str(p), os.X_OK):
                return str(p)
        except (OSError, RuntimeError, ValueError):       # no home folder to expand to, or a path the system refuses
            continue
    return None


MISSING = ("the logic-pro-mcp server was not found. Build it once (macOS 14+, Swift 6):\n"
           "  git clone https://github.com/MongLong0214/logic-pro-mcp && cd logic-pro-mcp && swift build -c release\n"
           "then point HypnoMix at it: export HYPNOMIX_LOGIC_MCP=/path/to/logic-pro-mcp/.build/release/LogicProMCP\n"
           "(or copy the binary to <HypnoMix home>/logic-mcp/LogicProMCP). It needs Accessibility, Automation (the DAW\n"
           "and System Events) and keyboard-event posting, granted in System Settings → Privacy & Security.")


NOT_RUNNING = "the DAW is not running: open the project in it first (HypnoMix never starts, opens or quits it)"


def app_running():
    """True when the DAW is running, False when not, None when this computer cannot tell (macOS only: lsappinfo)."""
    try:
        r = subprocess.run(["lsappinfo", "info", "-only", "pid", "-app", APP_BUNDLE], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return '"pid"=' in r.stdout


def frontmost_bundle():
    """The bundle id of the app in front, or None when this computer cannot tell (lsappinfo)."""
    try:
        r = subprocess.run(["lsappinfo", "front"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=5)
        asn = r.stdout.strip()
        if r.returncode != 0 or not asn:
            return None
        r = subprocess.run(["lsappinfo", "info", "-only", "bundleid", asn], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    out = r.stdout.strip()
    if r.returncode != 0 or "=" not in out:
        return None
    return out.split("=", 1)[1].strip().strip('"') or None


def server_env():
    """The server's environment: ours (HypnoMix never passes the server's opt-in update check, its one network use)."""
    return os.environ.copy()


@dataclass
class Track:
    index: int                      # the server's 0-based row
    name: str
    kind: str
    position: float = None          # fader, 0..1 (None: not read)
    db: float = None                # from position by FADER_LAW (None: not read)
    pan: float = None               # -1 (left) .. +1 (right): pan_unit(pan_value)
    pan_value: int = None           # the DAW's own pan value, -64..+63 (0 = centre)
    mute: bool = None
    solo: bool = None
    ref: str = None                 # the server's track reference for this session (trk_...)
    notes: list = field(default_factory=list)

    def as_dict(self):
        d = dict(self.__dict__)
        if d["db"] is not None and math.isinf(d["db"]):
            d["db"] = None
            d["notes"] = d["notes"] + ["fader at the bottom (-inf)"]
        d["db_law"] = FADER_LAW_SOURCE
        return d


@dataclass
class Write:
    control: str                    # volume, pan or mute
    track: str
    before: object
    asked: object
    state: str                      # A: written and read back by the server; B: not verified; C: failed, not written
    after: object = None            # what HypnoMix read afterwards, independently
    agrees: bool = None             # the independent read matches what was asked
    reason: str = ""
    raw: dict = field(default_factory=dict)

    @property
    def ok(self):
        return self.state == "A" and self.agrees is True

    def as_dict(self):
        d = {k: v for k, v in self.__dict__.items() if k != "raw"}
        d["ok"] = self.ok
        d["server"] = {k: self.raw.get(k) for k in ("state", "success", "verified", "reason", "error", "safe_to_retry",
                                                     "retry_safe", "write_attempted") if k in self.raw}
        return d


def envelope_state(out):
    """The Honest Contract state of a write's answer: 'A', 'B' or 'C' (C when the answer is not one)."""
    st = str(out.get("state") or "").upper()
    if st in ("A", "B", "C"):
        return st
    if out.get("success") is True:
        return "A" if out.get("verified") is True else "B"
    return "C"


def _rows(doc):
    data = doc.get("data", doc) if isinstance(doc, dict) else doc
    if isinstance(data, dict):
        for k in ("tracks", "strips", "markers", "rows", "events", "items"):
            if isinstance(data.get(k), list):
                return data[k]
        return []
    return data if isinstance(data, list) else []


def _bool(v):
    return v if isinstance(v, bool) else None


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _index(row):
    """The row's 0-based number, from `id` then `index`; -1 (which names no track) when neither is a whole number."""
    for k in ("id", "index"):
        v = row.get(k)
        if isinstance(v, bool) or v is None:
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(f) and f == int(f) and f >= 0:
            return int(f)
    return -1 if ("id" in row or "index" in row) else 0


def track_of(row):
    pos = _num(row.get("volume"))
    name, kind = row.get("name"), row.get("type")
    t = Track(index=_index(row), name="" if name is None else str(name),
              kind="unknown" if kind is None else str(kind), position=pos,
              db=position_to_db(pos) if pos is not None else None,
              mute=_bool(row.get("isMuted")), solo=_bool(row.get("isSoloed")),
              ref=row.get("track_ref") or row.get("target_ref"))
    pc = _num(row.get("pan"))
    if pc is not None:
        t.pan_value = pan_value(pc)
        t.pan = pan_unit(t.pan_value)
    if row.get("placeholder"):
        t.notes.append("a placeholder row (the name was made up from the project's track count, not read)")
    if pos == 0.0:
        t.notes.append("fader read as 0: the bottom, or a read that failed (the server answers 0 for both)")
    return t


class Logic:
    def __init__(self, server=None, timeout=TOOL_TIMEOUT, transport=None):
        self.server = server
        self.timeout = timeout
        self.mcp = transport            # a ready Stdio (the tests pass one); None: start the server on open()
        self._dupes = set()             # track names seen more than once in the last read

    # ------------------------------------------------------------ lifecycle
    def open(self):
        if self.mcp is None:
            path = server_path(self.server)
            if not path:
                raise LogicError(MISSING)
            self.mcp = Stdio([path], env=server_env(), timeout=self.timeout)
        try:
            mcp = self.mcp
            mcp.open()
        except McpError as e:
            raise LogicError(f"the logic-pro-mcp server did not start: {e}") from None
        return self

    def close(self):
        if self.mcp:
            self.mcp.close()

    def __enter__(self):
        return self.open()

    def __exit__(self, *exc):
        self.close()

    # Measured: reading the project (logic://project/info) when the DAW is not running makes the server START it. So
    # nothing but the server's own checks (permissions, health) is asked unless the DAW is already running: HypnoMix
    # never opens, starts or quits the DAW.
    SAFE_CALLS = {("logic_system", "permissions"), ("logic_system", "health")}
    SAFE_READS = {"logic://system/health"}
    READS = {"logic://system/health", "logic://project/info", "logic://tracks", "logic://transport/state",
             "logic://markers"}          # accessibility reads only (the mixer and tempo-list reads need windows open)

    def _need_app(self):
        r = app_running()
        if r is not True:
            raise LogicError(NOT_RUNNING if r is False else "cannot tell whether the DAW is running (lsappinfo did not "
                             "answer), so nothing was asked of it")

    def call(self, tool, command, params=None, timeout=None):
        how = OPS.get((tool, command))
        if how is None:
            raise LogicError(f"{tool} {command}: not an operation HypnoMix asks for")
        if (tool, command) not in self.SAFE_CALLS:
            self._need_app()
        if how == "keys" and frontmost_bundle() != APP_BUNDLE:
            raise LogicError(f"{command}: {KEYS_REFUSED}")
        try:
            return self.mcp.call(tool, {"command": command, "params": params or {}}, timeout=timeout or self.timeout)
        except McpError as e:
            raise LogicError(str(e)) from None

    def read(self, uri, timeout=READ_TIMEOUT):
        if uri not in self.READS:
            raise LogicError(f"{uri}: not a read HypnoMix asks for")
        if uri not in self.SAFE_READS:
            self._need_app()
        try:
            return self.mcp.read(uri, timeout=timeout)
        except McpError as e:
            raise LogicError(str(e)) from None

    # ------------------------------------------------------------ reads
    def status(self):
        """What is running and what is missing. Never raises for a server-side refusal: each part says what it saw."""
        info = getattr(self.mcp, "info", None) if self.mcp else None
        srv = info.get("serverInfo") if isinstance(info, dict) else None
        out = {"app_running": app_running(), "server": srv if isinstance(srv, dict) else {}}
        try:
            perms = self.call("logic_system", "permissions")
        except LogicError as e:
            perms = {"error": str(e)}
        out["permissions"] = perms
        out["missing_permissions"] = missing_permissions(perms)
        out["principal"] = perms.get("tcc_principal")       # the app or binary macOS asks the permissions of
        try:
            out["health"] = self.read("logic://system/health")
        except LogicError as e:
            out["health"] = {"error": str(e)}
        if out["app_running"] is not True:
            out["project"] = {"error": "the DAW is not running (open the project in it first; HypnoMix does not start it)"}
            return out
        try:
            info = self.read("logic://project/info")
            d = info.get("data", info) if isinstance(info, dict) else {}
            d = d if isinstance(d, dict) else {}
            out["project"] = {"name": d.get("name"), "path": d.get("filePath"), "tempo": d.get("tempo"),
                              "sample_rate": d.get("sampleRate"), "tracks": d.get("trackCount"),
                              "source": info.get("source") if isinstance(info, dict) else None}
        except LogicError as e:
            out["project"] = {"error": str(e)}
        return out

    def tracks(self):
        doc = self.read("logic://tracks")
        rows = [track_of(r) for r in _rows(doc) if isinstance(r, dict)]
        seen = {}
        for r in rows:
            seen[r.name] = seen.get(r.name, 0) + 1
        self._dupes = {n for n, k in seen.items() if k > 1}
        src = doc.get("source") if isinstance(doc, dict) else None
        return rows, {"source": src, "readable": doc.get("readable") if isinstance(doc, dict) else None,
                      "reason": doc.get("reason") if isinstance(doc, dict) else None}

    def plugins(self, track):
        """The insert chain of one track: [{slot, name, bypassed, ref}] (ref: the insert reference for params)."""
        out = self.call("logic_plugins", "get_inventory", {"track": int(track), "reveal_mixer": False})
        slots = out.get("plugins")
        if not isinstance(slots, list):
            d = out.get("data") if isinstance(out.get("data"), dict) else {}
            slots = d.get("plugins") if isinstance(d.get("plugins"), list) else []
        chain = []
        for s in slots:
            if not isinstance(s, dict) or s.get("occupied") is False:
                continue
            chain.append({"slot": s.get("insert"), "name": s.get("name"), "bypassed": s.get("bypassed"),
                          "stock_id": s.get("plugin_id"), "read": s.get("read_status"),
                          "ref": s.get("plugin_insert_ref")})
        return chain, out

    def params(self, insert_ref, names):
        """Readable parameters of one insert (the server reads a fixed set of stock ones; it may open the plug-in's
        window and closes what it opened). {name: {raw, display, status}}."""
        res = {}
        for n in names:
            try:
                o = self.call("logic_plugins", "get_param_verified", {"target_ref": insert_ref, "param": n})
            except LogicError as e:
                res[n] = {"status": f"failed: {e}"}
                continue
            res[n] = {"raw": o.get("observed_raw"), "unit": o.get("raw_unit"), "display": o.get("observed_display"),
                      "status": o.get("parameter_read_status") or envelope_state(o)}
        return res

    def markers(self):
        doc = self.read("logic://markers")
        return [{"name": m.get("name"), "position": m.get("position")} for m in _rows(doc) if isinstance(m, dict)], doc

    def tempo(self):
        """The tempo the control bar shows (the transport read nests it under data.state; observed_tempo beside it)."""
        doc = self.read("logic://transport/state")
        doc = doc if isinstance(doc, dict) else {}
        d = doc.get("data") if isinstance(doc.get("data"), dict) else doc
        st = d.get("state") if isinstance(d.get("state"), dict) else d
        bpm = _num(st.get("tempo"))
        if bpm is None:
            bpm = _num(doc.get("observed_tempo"))
        return {"bpm": bpm, "playing": st.get("isPlaying"), "source": doc.get("source")}

    # ------------------------------------------------------------ writes (one control, read back twice)
    def _target(self, t):
        """The server's reference when the name is unique; else the row number (measured: the server refuses a
        reference whose track shares its name with another, ambiguous_target_name, but takes the row number). The
        caller re-reads the tracks right before the write, so the row is current."""
        return {"target_ref": t.ref} if t.ref and t.name not in self._dupes else {"track": t.index}

    AFTER_WAIT = 30.0               # seconds to wait for a track read taken after the write (measured: 15-20 s)

    def _after(self, t, since):
        """The track as read AFTER the write. Measured: the server keeps its track read and refreshes it only once it
        is over 5 s old (the first read past that still answers the old one while it refreshes), so a read right after
        a write is the one from before it. A read whose cache_age_sec reaches back past the write is thrown away and
        asked again (up to AFTER_WAIT seconds; 15-20 s in practice), and None comes back if no fresh read arrives."""
        end = time.monotonic() + self.AFTER_WAIT
        while True:
            try:
                doc = self.read("logic://tracks")
            except LogicError:
                return None                 # the write was already sent: say "not confirmed", never lose its report
            age = _num(doc.get("cache_age_sec")) if isinstance(doc, dict) else None
            if age is not None and age <= time.monotonic() - since:
                break
            if time.monotonic() >= end:
                return None
            time.sleep(1.0)
        rows = [track_of(r) for r in _rows(doc) if isinstance(r, dict)]
        same = [r for r in rows if (t.ref and r.ref == t.ref)] or [r for r in rows if r.index == t.index and r.name == t.name]
        return same[0] if len(same) == 1 else None

    def write_volume(self, t, db):
        try:
            step = db_to_raw(db)
        except (TypeError, ValueError):
            raise LogicError(f"{t.name}: {db!r} is not a level in dB; nothing written") from None
        pos = round(raw_to_position(step), 6)
        since = time.monotonic()
        out = self.call("logic_mixer", "set_volume", {**self._target(t), "value": pos})
        w = Write("volume", t.name, t.db, raw_to_db(step), envelope_state(out),
                  reason=str(out.get("reason") or out.get("error") or ""), raw=out)
        if w.state != "C":
            a = self._after(t, since)
            w.after = a.db if a else None
            w.agrees = bool(a and a.position is not None and abs(position_to_raw(a.position) - step) < 0.5)
        return w

    def write_pan(self, t, pan):
        try:
            v = unit_to_pan_value(pan)
        except (TypeError, ValueError):
            raise LogicError(f"{t.name}: {pan!r} is not a pan from -1 to +1; nothing written") from None
        since = time.monotonic()
        out = self.call("logic_mixer", "set_pan", {**self._target(t), "value": round(pan_value_to_contract(v), 6)})
        w = Write("pan", t.name, t.pan, pan_unit(v), envelope_state(out),
                  reason=str(out.get("reason") or out.get("error") or ""), raw=out)
        if w.state != "C":
            a = self._after(t, since)
            w.after = a.pan if a else None
            w.agrees = bool(a and a.pan_value == v)
        return w

    def write_mute(self, t, on):
        since = time.monotonic()
        out = self.call("logic_tracks", "mute", {**self._target(t), "enabled": bool(on)})
        w = Write("mute", t.name, t.mute, bool(on), envelope_state(out), reason=str(out.get("reason") or out.get("error") or ""), raw=out)
        if w.state != "C":
            a = self._after(t, since)
            w.after = a.mute if a else None
            w.agrees = bool(a and a.mute is bool(on))
        return w


PERMISSIONS = (                   # the server's permissions answer: key -> what to grant, in System Settings
    ("accessibility", "Accessibility"),
    ("automation_system_events", "Automation: System Events"),
    ("post_event", "keyboard-event posting (listed under Accessibility)"),
)


def missing_permissions(perms):
    """[(what, state), ...] for every permission the server did not measure as granted ('not_granted' or
    'not_verifiable'), from its `logic_system permissions` answer."""
    if not isinstance(perms, dict) or perms.get("error"):
        return []
    keys = list(PERMISSIONS)
    app = next((k for k in perms if isinstance(k, str) and k.startswith("automation_")
                and k != "automation_system_events"), None)
    if app:                                     # the DAW's own automation key (named after the app)
        keys.insert(1, (app, "Automation: the DAW"))
    return [(label, str(perms.get(k))) for k, label in keys if k in perms and perms.get(k) != "granted"]
