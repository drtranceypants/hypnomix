"""The app's Store tab: search, install, update and uninstall free plug-ins, instruments, drum kits and sample packs.

The catalogue and the installer live in hypnomix/store/ (`hypnomix store` does the same from a terminal). This file
runs one install or uninstall at a time in the background, reports its progress to the page, and after a plug-in
is installed asks the HypnoDAW engine (if one is connected) to rescan its plug-ins; without one the page says when the
new plug-in shows up.

On Windows and Linux only the sound sets install: the plug-in downloads are the makers' Mac builds, so those cards
link to the maker (only_for_macs). On any other system the page says so (supported, platform_note) and installs
nothing. A download with no sha256 to check it against is not installed until the page sends "unverified": true,
which it does only after the person confirms, in plain words, that it is not verified. A running job can be cancelled.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from hypnomix.core import atomic, paths
from hypnomix.store import catalogue as C, install as I

JOBS = {}                       # item id -> dict(action, phase, got, total, error, result, started, ended)
_jl = threading.Lock()
_rl = threading.Lock()
_DEFAULT_HOME = Path("~/.hypnomix").expanduser()
RESCAN_TOOL = re.compile(r"(plugin.*(rescan|refresh|scan))|((rescan|refresh|scan).*plugin)", re.I)
MCP_URL = "http://127.0.0.1:4820/mcp"


# ---------------------------------------------------------------- the engine (MCP)
def _mcp_url():
    """The engine the app is using (DAW mode), else HYPNOMIX_ENGINE_URL, else a HypnoDAW window on 4820."""
    try:
        from hypnomix.app import daw as D                     # present once the DAW view is part of the app
        u = D.ENGINE.url() if D.ENGINE.connected() else None
        if u:
            return u
    except Exception:
        pass
    return os.environ.get("HYPNOMIX_ENGINE_URL") or MCP_URL


def _rpc(url, method, params=None, timeout=3.0):
    body = {"jsonrpc": "2.0", "id": int(time.time() * 1000) % 1000000, "method": method, "params": params or {}}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    from hypnomix.core import loopback                        # the engine is on this computer: never through a proxy
    with loopback.urlopen(req, timeout=timeout) as r:
        msg = json.loads(r.read() or b"{}")
    if msg.get("error"):
        raise RuntimeError(str(msg["error"].get("message") or msg["error"]))
    return msg.get("result") or {}


def rescan():
    """Ask a connected engine to rescan plug-ins -> dict(connected, tool, ok, message)."""
    url = _mcp_url()
    try:
        _rpc(url, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                 "clientInfo": {"name": "hypnomix-store", "version": "1"}}, timeout=1.5)
        tools = [t.get("name", "") for t in (_rpc(url, "tools/list").get("tools") or [])]
    except Exception:
        return dict(connected=False, tool=None, ok=False,
                    message="No HypnoDAW engine is connected, so nothing was rescanned: your DAW finds new plug-ins "
                            "when it next starts or rescans.")
    tools.sort(key=lambda t: "rescan" not in t.lower())       # plugin_scan_status only tells, plugin_rescan does it
    tool = next((t for t in tools if RESCAN_TOOL.search(t) and "status" not in t.lower()), None)
    if not tool:
        return dict(connected=True, tool=None, ok=False,
                    message="The HypnoDAW engine is connected but has no plug-in rescan tool over MCP yet: rescan "
                            "plug-ins in the DAW (its Plugin Manager), or restart it, to see the new ones.")
    try:
        _rpc(url, "tools/call", {"name": tool, "arguments": {}}, timeout=120)
        return dict(connected=True, tool=tool, ok=True, message="HypnoDAW is looking through your plug-ins now; the new one is in the Browser in a moment.")
    except Exception as e:
        return dict(connected=True, tool=tool, ok=False, message=f"The engine's {tool} failed: {e}")


# ---------------------------------------------------------------- jobs
def _job(item_id, action, fn):
    with _jl:
        j = JOBS.get(item_id)
        if j and not j.get("ended"):
            raise I.StoreError(f"{item_id} is already being {j['action']}ed")
        if any(not x.get("ended") for x in JOBS.values()):
            raise I.StoreError("one thing at a time: wait for the install that is running")
        JOBS[item_id] = j = dict(action=action, phase="starting", got=0, total=0, error=None, result=None,
                                 confirm=None, unverified=None, unverified_ok=False, cancel=False,
                                 started=time.time(), ended=None)

    def prog(phase, got=0, total=0):
        j.update(phase=phase, got=got, total=total or j["total"])

    def run():
        try:
            j["result"] = fn(prog, lambda: bool(j["cancel"]))
        except I.NeedsConfirm as e:
            j["confirm"] = e.paths
            j["error"] = str(e)
        except I.NotVerified as e:
            j["unverified"] = str(e)                         # the page asks, in these words, before trying again
            j["error"] = str(e)
        except Exception as e:                                # everything ends up on the page
            j["error"] = str(e)
        finally:
            j["ended"] = time.time()
    threading.Thread(target=run, daemon=True).start()
    return j


def start_install(item_id, replace=False, unverified=False):
    it = C.get(item_id)
    I.check_platform()

    def go(prog, cancel):
        e = I.install(it, confirm_overwrite=replace, progress=prog, confirm_unverified=unverified, cancel=cancel)
        out = dict(entry=e)
        if e["method"] == "bundles":
            prog("rescan")
            out["rescan"] = rescan()
        return out
    j = _job(item_id, "install", go)
    j["unverified_ok"] = bool(unverified)
    return j


def start_uninstall(item_id):
    return _job(item_id, "uninstall", lambda prog, cancel: dict(removed=I.uninstall(item_id)))


def cancel(item_id):
    """Ask a running job to stop (checked while downloading and unpacking). -> True when there was one."""
    with _jl:
        j = JOBS.get(item_id)
        if j and not j.get("ended"):
            j["cancel"] = True
            return True
    return False


# ---------------------------------------------------------------- ratings & state for the page
def ratings_path():
    """Where personal 5-star ratings live: inside the test root when set, else paths.HOME / store_ratings.json."""
    if I.root() is not None:
        return I.root() / ".hypnomix" / "store_ratings.json"
    if paths.HOME != _DEFAULT_HOME:
        return paths.HOME / "store_ratings.json"
    return I.state_dir().parent / "store_ratings.json"


def load_ratings():
    raw = atomic.load_json(ratings_path(), {}, warn=False)
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k, v in raw.items():
        if isinstance(k, str) and not isinstance(v, bool) and isinstance(v, (int, float)) and int(v) == v and 1 <= int(v) <= 5:
            out[k] = int(v)
    return out


def effective_rating(comm, user_stars):
    """Blended effective rating (1.0 .. 5.0): combines personal 1..5 rating with baseline community rating."""
    if not user_stars:
        return round(float(comm), 1)
    return round(min(5.0, max(1.0, 0.7 * float(user_stars) + 0.3 * float(comm))), 1)


def enrich_item(it, ratings=None):
    ratings = ratings if ratings is not None else load_ratings()
    comm = C.community_rating(it)
    pop = C.popularity_of(it)
    revs = C.reviews_of(it)
    user_r = ratings.get(it["id"])
    eff = effective_rating(comm, user_r)
    return dict(
        it,
        verification=C.verification(it),
        only_for_macs=I.only_for_macs(it),                   # the page links to the maker instead of offering Install
        plugin_type=C.plugin_type_of(it),
        community_rating=comm,
        popularity=pop,
        popularity_tier=C.popularity_tier(pop),
        reviews=revs,
        user_rating=user_r,
        rating=eff,
    )


def rate_item(item_id, stars):
    """Save or clear (stars=0) a personal 1..5 star rating for a catalogue item."""
    it = C.get(item_id)
    if isinstance(stars, bool) or stars is None:
        raise I.StoreError("stars must be an integer from 1 to 5 (or 0 to clear)")
    try:
        n = int(stars)
        if float(stars) != n:
            raise ValueError
    except (TypeError, ValueError):
        raise I.StoreError("stars must be an integer from 1 to 5 (or 0 to clear)")
    if not (0 <= n <= 5):
        raise I.StoreError("stars must be an integer from 1 to 5 (or 0 to clear)")
    with _rl:
        ratings = load_ratings()
        if n == 0:
            ratings.pop(it["id"], None)
        else:
            ratings[it["id"]] = n
        atomic.write_json(ratings_path(), ratings, indent=2)
    enriched = enrich_item(it, ratings)
    return dict(
        ok=True,
        id=it["id"],
        plugin_type=enriched["plugin_type"],
        community_rating=enriched["community_rating"],
        popularity=enriched["popularity"],
        popularity_tier=enriched["popularity_tier"],
        reviews=enriched["reviews"],
        user_rating=enriched["user_rating"],
        rating=enriched["rating"],
    )


def state():
    data = C.load()
    st = I.status(data["items"])
    ratings = load_ratings()
    items = [enrich_item(it, ratings) for it in data["items"]]
    return dict(version=data["version"], left_out=data.get("left_out", []), items=items, status=st,
                first_party=list(data.get("first_party", [])),
                supported=I.supported(), platform_note="" if I.supported() else I.PLATFORM_NOTE,
                kinds=list(C.KINDS), plugin_types=list(C.PLUGIN_TYPES), ratings=ratings,
                formats=sorted({f for it in data["items"] for f in it["formats"]}),
                licences=sorted({it["licence"] for it in data["items"] if it["licence"].lower() != "freeware"}), jobs=JOBS,
                targets=dict(plugins=str(I.plugins_dir()), library=str(I.library_dir()),
                             test_root=str(I.root()) if I.root() else ""))


def updates():
    """Installed items with a newer release (asks GitHub once per item, cached 10 minutes)."""
    out = {}
    for iid, s in I.status().items():
        if s.get("installed"):
            try:
                out[iid] = I.check_update(C.get(iid))
            except Exception as e:
                out[iid] = dict(error=str(e))
    return out


def _reveal(p):
    p = Path(p)
    if not I._inside_targets(p) or not p.exists():
        return False
    if sys.platform == "darwin":
        return subprocess.run(["open", "-R", str(p)]).returncode == 0
    elif sys.platform == "win32":
        subprocess.run(["explorer", f"/select,{os.path.normpath(str(p))}"], check=False)
        return True
    return False


def handle_get(path, q):
    if path == "/store.js":
        return 200, Path(__file__).with_name("store.js").read_bytes(), "text/javascript; charset=utf-8"
    if path == "/api/store/state":
        try:
            return 200, state()
        except C.CatalogueError as e:
            return 500, dict(error=str(e))
    if path == "/api/store/jobs":
        return 200, dict(jobs=JOBS, status=I.status())
    if path == "/api/store/updates":
        return 200, updates()
    if path == "/api/store/resolve":
        try:
            return 200, I.resolve(C.get(q.get("id", "")))
        except (KeyError, I.StoreError) as e:
            return 400, dict(error=str(e).strip('"'))
    return None


def handle_post(path, body):
    try:
        if path == "/api/store/install":
            return 200, start_install(str(body.get("id", "")), bool(body.get("replace")), bool(body.get("unverified")))
        if path == "/api/store/uninstall":
            return 200, start_uninstall(str(body.get("id", "")))
        if path == "/api/store/open-installer":
            e = I.manifest()["items"].get(str(body.get("id", "")))
            if not e or not e.get("installer"):
                return 404, dict(error="no installer kept for that item")
            inst = Path(e["installer"])
            if not I._inside_targets(inst) or not inst.exists():          # the same check as reveal and uninstall
                return 404, dict(error="the kept installer is gone (disk care clears old ones): install the item again to get it")
            return 200, dict(opened=I._open_pkg(inst))
        if path == "/api/store/reveal":
            return 200, dict(ok=_reveal(str(body.get("path", ""))))
        if path == "/api/store/rescan":
            return 200, rescan()
        if path == "/api/store/cancel":
            return 200, dict(cancelled=cancel(str(body.get("id", ""))))
        if path == "/api/store/forget":                       # drop a finished job's message
            JOBS.pop(str(body.get("id", "")), None)
            return 200, dict(ok=True)
        if path == "/api/store/rate":
            return 200, rate_item(str(body.get("id", "")), body.get("stars"))
    except (KeyError, I.StoreError, C.CatalogueError) as e:
        return 400, dict(error=str(e).strip('"'))
    return None
