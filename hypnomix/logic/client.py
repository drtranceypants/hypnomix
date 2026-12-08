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

Units. The server speaks a fader POSITION from 0 to 1 (the control-surface scale), not dB. `position_to_db` and
`db_to_position` convert with FADER_LAW, a table of (position, dB) points; FADER_LAW_SOURCE says whether it was
measured or assumed. Every dB this module reports carries that source, and a write is judged on the position the
server reads back (exact), never on the dB.
"""
import math
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from hypnomix.logic.mcp import McpError, Stdio

SERVER_NAME = "LogicProMCP"
APP_BUNDLE = "com.apple.logic10"     # the DAW's bundle id (its process is found by this, not by name)
TOOL_TIMEOUT = 45.0             # one tool call (a write walks the accessibility tree and reads it back)
READ_TIMEOUT = 30.0

# Fader position (the server's 0..1) -> dB. Assumption until measured: the position is linear on the DAW's own 0..127
# volume scale (the scale its project files store; 90 = 0 dB, 127 = +6 dB, dB = 40 log10(v / 90)). Points between are
# interpolated in dB on that curve; below the first point the fader is treated as off (-inf).
FADER_LAW_SOURCE = "assumed"
_V_UNITY = 90.0
_V_MAX = 127.0
POS_FLOOR = 1e-4


def position_to_db(pos):
    """The server's fader position (0..1) -> dB (-inf for 0)."""
    try:
        pos = float(pos)
    except (TypeError, ValueError):
        return None
    if pos <= POS_FLOOR:
        return float("-inf")
    v = min(pos, 1.0) * _V_MAX
    return 40.0 * math.log10(v / _V_UNITY)


def db_to_position(db):
    """dB -> the server's fader position (0..1), clamped to the fader's range."""
    if db is None or db == float("-inf"):
        return 0.0
    v = _V_UNITY * 10 ** (float(db) / 40.0)
    return max(0.0, min(1.0, v / _V_MAX))


MAX_DB = position_to_db(1.0)    # the top of the fader (+6 dB on the assumed law)


class LogicError(RuntimeError):
    pass


def server_path(explicit=None):
    """The server binary, or None. HYPNOMIX_LOGIC_MCP, then <HypnoMix home>/logic-mcp/LogicProMCP, then the PATH."""
    from hypnomix.core import paths
    cands = [explicit, os.environ.get("HYPNOMIX_LOGIC_MCP"),
             str(Path(paths.HOME) / "logic-mcp" / SERVER_NAME), shutil.which(SERVER_NAME)]
    for c in cands:
        if c and Path(c).expanduser().is_file() and os.access(str(Path(c).expanduser()), os.X_OK):
            return str(Path(c).expanduser())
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
                           timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return '"pid"=' in r.stdout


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
    pan: float = None               # -1 (left) .. +1 (right)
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


def track_of(row):
    pos = _num(row.get("volume"))
    t = Track(index=int(row.get("id", row.get("index", 0))), name=str(row.get("name", "")),
              kind=str(row.get("type", "unknown")), position=pos, db=position_to_db(pos) if pos is not None else None,
              pan=_num(row.get("pan")), mute=_bool(row.get("isMuted")), solo=_bool(row.get("isSoloed")),
              ref=row.get("track_ref") or row.get("target_ref"))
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

    # ------------------------------------------------------------ lifecycle
    def open(self):
        if self.mcp is None:
            path = server_path(self.server)
            if not path:
                raise LogicError(MISSING)
            self.mcp = Stdio([path], env=server_env(), timeout=self.timeout)
        try:
            self.mcp.open()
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

    def _need_app(self):
        r = app_running()
        if r is not True:
            raise LogicError(NOT_RUNNING if r is False else "cannot tell whether the DAW is running (lsappinfo did not "
                             "answer), so nothing was asked of it")

    def call(self, tool, command, params=None, timeout=None):
        if (tool, command) not in self.SAFE_CALLS:
            self._need_app()
        try:
            return self.mcp.call(tool, {"command": command, "params": params or {}}, timeout=timeout or self.timeout)
        except McpError as e:
            raise LogicError(str(e)) from None

    def read(self, uri, timeout=READ_TIMEOUT):
        if uri not in self.SAFE_READS:
            self._need_app()
        try:
            return self.mcp.read(uri, timeout=timeout)
        except McpError as e:
            raise LogicError(str(e)) from None

    # ------------------------------------------------------------ reads
    def status(self):
        """What is running and what is missing. Never raises for a server-side refusal: each part says what it saw."""
        out = {"app_running": app_running(), "server": (self.mcp.info.get("serverInfo") if self.mcp else None) or {}}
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
            out["project"] = {"name": d.get("name"), "path": d.get("filePath"), "tempo": d.get("tempo"),
                              "sample_rate": d.get("sampleRate"), "tracks": d.get("trackCount"),
                              "source": info.get("source") if isinstance(info, dict) else None}
        except LogicError as e:
            out["project"] = {"error": str(e)}
        return out

    def tracks(self):
        doc = self.read("logic://tracks")
        rows = [track_of(r) for r in _rows(doc) if isinstance(r, dict)]
        src = doc.get("source") if isinstance(doc, dict) else None
        return rows, {"source": src, "readable": doc.get("readable") if isinstance(doc, dict) else None,
                      "reason": doc.get("reason") if isinstance(doc, dict) else None}

    def plugins(self, track):
        """The insert chain of one track: [{slot, name, bypassed, ref}] (ref: the insert reference for params)."""
        out = self.call("logic_plugins", "get_inventory", {"track": int(track)})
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
        doc = self.read("logic://transport/state")
        d = doc.get("data", doc) if isinstance(doc, dict) else {}
        return {"bpm": _num(d.get("tempo")), "playing": d.get("isPlaying"), "source": doc.get("source")}

    # ------------------------------------------------------------ writes (one control, read back twice)
    def _target(self, t):
        return {"target_ref": t.ref} if t.ref else {"track": t.index}

    def _after(self, t):
        rows, _ = self.tracks()
        same = [r for r in rows if (t.ref and r.ref == t.ref)] or [r for r in rows if r.index == t.index and r.name == t.name]
        return same[0] if len(same) == 1 else None

    def write_volume(self, t, db):
        pos = round(db_to_position(db), 4)
        out = self.call("logic_mixer", "set_volume", {**self._target(t), "value": pos})
        w = Write("volume", t.name, t.db, db, envelope_state(out), reason=str(out.get("reason") or out.get("error") or ""), raw=out)
        if w.state != "C":
            a = self._after(t)
            w.after = a.db if a else None
            w.agrees = bool(a and a.position is not None and abs(a.position - pos) <= 0.01)
        return w

    def write_pan(self, t, pan):
        out = self.call("logic_mixer", "set_pan", {**self._target(t), "value": round(float(pan), 3)})
        w = Write("pan", t.name, t.pan, pan, envelope_state(out), reason=str(out.get("reason") or out.get("error") or ""), raw=out)
        if w.state != "C":
            a = self._after(t)
            w.after = a.pan if a else None
            w.agrees = bool(a and a.pan is not None and abs(a.pan - pan) <= 0.02)
        return w

    def write_mute(self, t, on):
        out = self.call("logic_tracks", "mute", {**self._target(t), "enabled": bool(on)})
        w = Write("mute", t.name, t.mute, bool(on), envelope_state(out), reason=str(out.get("reason") or out.get("error") or ""), raw=out)
        if w.state != "C":
            a = self._after(t)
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
    app = next((k for k in perms if k.startswith("automation_") and k != "automation_system_events"), None)
    if app:                                     # the DAW's own automation key (named after the app)
        keys.insert(1, (app, "Automation: the DAW"))
    return [(label, str(perms.get(k))) for k, label in keys if k in perms and perms.get(k) != "granted"]
