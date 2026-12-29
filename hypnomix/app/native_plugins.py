"""HypnoMix's own plug-ins (HypnoBass, HypnoMaster, ...), shipped inside the app and offered on first launch.

The installer carries them in <app>/plugins/{CLAP,VST3,Components}/ with a manifest.json (built by
tools/build_native_plugins.* and tools/native_manifest.py). Installing copies the ones a person picks into their own
plug-in folders, after copying any same-name plug-in already there into ~/.hypnomix/plugin-backups/<time>/. Nothing is
ever deleted without a backup, no quarantine marks are touched, and an older app never puts old versions back over newer
ones. What was installed (and which version) is remembered in ~/.hypnomix/native-plugins.json, so a newer app can offer
the update through plugin_updates.

Big add-ons (HypnoJam's engine and model, about 1.9 GB) are never inside the app: they are listed as an optional download,
fetched only on a click, with progress, Cancel, resume and a SHA-256 check (see the "optional" half of this file). An entry
with "via_extra" is fetched by Setup > Extras (hypnomix/extras.py) instead, and its row says where to get it.
"""
import hashlib, json, os, platform, re, shutil, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request, uuid
from pathlib import Path

from hypnomix.core import paths

LOCK = threading.Lock()
FORMATS = ("CLAP", "VST3", "Components")            # folder names inside the app's plugins folder; Components = Audio Unit (Mac)
BUSY = ("downloading", "verifying")


def _stamp_file():
    return paths.HOME / "native-plugins.json"


def _load():
    try:
        d = json.loads(_stamp_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    d.setdefault("installed", {})
    return d


def _save(d):
    from hypnomix.core import atomic
    paths.private_dir(_stamp_file().parent)
    atomic.write_text(_stamp_file(), json.dumps(d, indent=1), backup=False)


# ---------------------------------------------------------------- where things are
def bundled_dir():
    """The folder the installer put the plug-ins in (None when this copy has none, e.g. a source checkout that never
    built them). HYPNOMIX_BUNDLED_PLUGINS overrides it (tests, or a local build)."""
    env = os.environ.get("HYPNOMIX_BUNDLED_PLUGINS", "").strip()
    cands = [Path(env).expanduser()] if env else []
    exe = Path(sys.executable).resolve()
    for i, part in enumerate(exe.parts):
        if part == "Hypnomix.app":                                          # the Mac app
            cands.append(Path(*exe.parts[:i + 1]) / "Contents" / "Resources" / "plugins")
    if (exe.parent.parent / "launcher.pyw").exists():                       # the Windows install: <app>\python\python.exe
        cands.append(exe.parent.parent / "plugins")
    cands.append(Path(__file__).resolve().parents[2] / "build" / "native-plugins")      # a source checkout that built them
    for c in cands:
        if (c / "manifest.json").is_file():
            return c
    return None


def target_dirs(platform=None):
    """Where each format goes for this person (their own account, so no admin password is needed)."""
    plat = platform or sys.platform
    if plat == "darwin":
        base = Path.home() / "Library" / "Audio" / "Plug-Ins"
        return {"CLAP": base / "CLAP", "VST3": base / "VST3", "Components": base / "Components"}
    if plat.startswith("win"):
        local = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        common = local / "Programs" / "Common"                              # the folders the CLAP and VST3 standards name for one user
        return {"CLAP": common / "CLAP", "VST3": common / "VST3"}
    return {"CLAP": Path.home() / ".clap", "VST3": Path.home() / ".vst3"}


# ---------------------------------------------------------------- which computer this is
UNSUPPORTED_REASONS = {"mac-arm64": "Needs an Apple-silicon Mac"}
_PLATFORM = []                                                              # the real answer, asked once per process


def _detect_platform():
    if sys.platform == "darwin":
        arm = platform.machine() == "arm64"
        try:                                                                # Rosetta-safe: under Rosetta platform.machine() says x86_64, but this still says 1
            sysctl_bin = "/usr/sbin/sysctl" if os.path.isfile("/usr/sbin/sysctl") else "sysctl"
            r = subprocess.run([sysctl_bin, "-n", "hw.optional.arm64"], capture_output=True, text=True, encoding="utf-8", timeout=2)
            if r.returncode == 0 and r.stdout.strip() in ("0", "1"):
                arm = r.stdout.strip() == "1"
        except Exception:
            pass
        return "mac-arm64" if arm else "mac-x64"
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
    return ("win-" if sys.platform.startswith("win") else "linux-") + arch


def this_platform():
    """mac-arm64 | mac-x64 | win-x64 | win-arm64 | linux-x64 | linux-arm64. HYPNOMIX_FAKE_PLATFORM overrides it (tests)."""
    fake = os.environ.get("HYPNOMIX_FAKE_PLATFORM", "").strip()
    if fake:
        return fake
    if not _PLATFORM:
        _PLATFORM.append(_detect_platform())
    return _PLATFORM[0]


def platform_supported(req):
    """True when an entry with this "platform" requirement (e.g. "mac-arm64") may be installed or offered here.
    No requirement means everywhere."""
    return not req or req == this_platform()


def unsupported_reason(req):
    return "" if platform_supported(req) else UNSUPPORTED_REASONS.get(req, "Not available on this computer")


def manifest():
    """{"plugins": [{id, name, description, version, files: {format: file name}, needs_optional?}], "optional": [...]}"""
    b = bundled_dir()
    if not b:
        return {"plugins": [], "optional": []}
    try:
        d = json.loads((b / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"plugins": [], "optional": []}
    plugins = []
    for p in d.get("plugins", []) if isinstance(d, dict) else []:
        if isinstance(p, dict) and isinstance(p.get("id"), str) and isinstance(p.get("files"), dict):
            plugins.append(p)
    opt = d.get("optional", []) if isinstance(d, dict) else []
    return {"plugins": plugins, "optional": [o for o in opt if isinstance(o, dict) and isinstance(o.get("id"), str)]}


def _vkey(v):
    from hypnomix.app import update as UP
    return UP.vkey(v)


def status_of(bundled_version, installed_version):
    """new (never installed from here) | current | outdated (the app has a newer one) | newer (installed is newer)."""
    if not installed_version:
        return "new"
    a, b = _vkey(bundled_version), _vkey(installed_version)
    return "current" if a == b else ("outdated" if a > b else "newer")


# ---------------------------------------------------------------- copying in, with backups
def _copy(src, dst):
    if src.is_dir():
        shutil.copytree(src, dst, symlinks=True)                            # keeps the bundle's own links and signature intact
    else:
        shutil.copy2(src, dst)


def _remove(p):
    if p.is_dir() and not p.is_symlink():
        shutil.rmtree(p)
    else:
        p.unlink()


def _unique_dir(base):
    """base itself when free, else base-2, base-3, ... (created now, so two installs never share a backup folder)."""
    n = 1
    while True:
        d = base if n == 1 else base.with_name(f"{base.name}-{n}")
        try:
            d.mkdir(parents=True)
            return d
        except FileExistsError:
            n += 1


def _install_format(src, dest_dir, name, backup_dir, fmt):
    """Put one bundle in place. Returns (path, backed_up, leftover, moved): `moved` counts copies an earlier, stopped
    install had left beside it, now in the backup folder. On any error the old copy is left as it was."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dst = dest_dir / name
    new = dest_dir / (name + ".hypnomix-new")
    aside = dest_dir / f"{name}.hypnomix-old-{uuid.uuid4().hex[:8]}"
    backed_up = leftover = False
    moved = 0
    stale = _stale_asides(dest_dir, name)
    if stale and not (dst.exists() or dst.is_symlink()):
        newest = max(stale, key=_set_aside_at)
        try:
            os.replace(newest, dst)         # an install stopped between its two renames: the old copy goes back first
            stale.remove(newest)            # (and is backed up below like any old copy)
        except OSError:
            pass
    try:
        if new.exists() or new.is_symlink():
            _remove(new)
        _copy(src, new)                                                     # the new one is whole before the old one moves
        if dst.exists() or dst.is_symlink():
            keep = backup_dir / fmt / name
            if keep.exists() or keep.is_symlink():                          # never write over an earlier backup
                keep = backup_dir / fmt / f"{uuid.uuid4().hex[:8]}-{name}"
            keep.parent.mkdir(parents=True, exist_ok=True)
            _copy(dst, keep)
            backed_up = True
            os.replace(dst, aside)                                          # a locked bundle fails here, with the old one intact
            _mark_aside(aside)
            try:
                os.replace(new, dst)
            except OSError:
                os.replace(aside, dst)                                      # put the old one back
                raise
            try:
                _remove(aside)
            except OSError:
                leftover = str(aside)
        else:
            os.replace(new, dst)
    except OSError:
        try:
            if new.exists() or new.is_symlink():
                _remove(new)
        except OSError:
            pass
        raise
    for old in stale:                       # copies left aside by earlier installs that stopped: never deleted, they go
        keep = backup_dir / fmt / old.name  # into this run's backup folder (out of the plug-in folder)
        try:
            keep.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(old), str(keep))   # (not `backed_up`: that means the plug-in that was in place was saved)
            moved += 1
        except OSError:
            leftover = leftover or str(old)
    return str(dst), backed_up, leftover, moved


def _stale_asides(dest_dir, name):
    """Copies this installer renamed aside (`<name>.hypnomix-old-<8 hex>`) and never got to remove."""
    mine = re.compile(re.escape(name) + r"\.hypnomix-old-[0-9a-f]{8}")
    try:
        return [p for p in dest_dir.iterdir() if mine.fullmatch(p.name)]
    except OSError:
        return []


def _mark_aside(p):
    """Windows only: a rename changes no timestamp there (ctime is the creation date), so stamp the access time
    with the moment the copy was set aside. The modification time (the bundle's build date) is left alone."""
    if os.name != "nt":
        return
    try:
        os.utime(p, ns=(time.time_ns(), p.lstat().st_mtime_ns))
    except OSError:
        pass


def _set_aside_at(p):
    """When the copy was renamed aside: ctime on macOS/Linux (a rename updates it; mtime is the bundle's build date),
    the access time `_mark_aside` stamped on Windows."""
    try:
        st = p.lstat()
        return st.st_atime if os.name == "nt" else st.st_ctime
    except OSError:
        return 0.0


def _install_one(plugin, bundle, backup_dir):
    """Copy one plug-in's bundles in, format by format. Returns dict(written=[paths], errors={format: reason},
    backed_up=[names], leftovers=[paths], moved=n). The old copy, when there is one, is saved first."""
    out = dict(written=[], errors={}, backed_up=[], leftovers=[], moved=0)
    for fmt, name in plugin["files"].items():
        dest_dir = target_dirs().get(fmt)
        if not dest_dir:
            continue
        src = bundle / fmt / name
        try:
            if not src.exists():
                raise OSError(f"{name} is missing from the app's plug-in folder")
            path, backed, left, moved = _install_format(src, dest_dir, name, backup_dir, fmt)
            out["moved"] += moved
        except OSError as e:
            out["errors"][fmt] = f"{e.strerror or e}"
            continue
        out["written"].append(path)
        if backed:
            out["backed_up"].append(name)
        if left:
            out["leftovers"].append(left)
    return out


def _installed_version(state, pid):
    rec = state["installed"].get(pid) or {}
    return rec.get("version", "") if any(Path(f).exists() for f in rec.get("files", [])) else ""


def install(ids=None, force=False):
    """Install the chosen plug-ins (all when ids is None) -> {installed: [names], failed: [{name, error}],
    partial: [{name, installed_formats, failed_formats: {format: reason}}], skipped: [{name, reason}], backup, note}.
    Without ids, a plug-in whose installed version is newer than the bundled one is skipped (ids or force overrides)."""
    from hypnomix.app import update as UP
    b = bundled_dir()
    if not b:
        raise ValueError("This copy of HypnoMix has no plug-ins inside it.")
    plugins = manifest()["plugins"]
    want = None if ids is None else set(ids)
    if want is not None and not want <= {p["id"] for p in plugins}:
        raise ValueError("Unknown plug-in: " + ", ".join(sorted(want - {p["id"] for p in plugins})))
    done, failed, partial, skipped, notes = [], [], [], [], []
    with LOCK:
        backup_dir = _unique_dir(paths.HOME / "plugin-backups" / time.strftime("%Y%m%d-%H%M%S"))
        state = _load()
        for p in plugins:
            if want is not None and p["id"] not in want:
                continue
            name = p.get("name", p["id"])
            if not platform_supported(p.get("platform")):                   # even when asked for by id or with force
                skipped.append(dict(name=name, reason=unsupported_reason(p.get("platform")) + ", so it was not installed."))
                continue
            old_v = _installed_version(state, p["id"])
            if want is None and not force and old_v and status_of(p.get("version", ""), old_v) == "newer":
                skipped.append(dict(name=name, reason=f"A newer version ({old_v}) is already installed, so it was left alone."))
                continue
            ours = set((state["installed"].get(p["id"]) or {}).get("files", []))
            r = _install_one(p, b, backup_dir)
            if any(Path(w).name in r["backed_up"] and w not in ours for w in r["written"]):
                notes.append(f"{name} was already in your plug-in folder (not put there by HypnoMix), so a copy was saved first.")
            if r["moved"]:
                notes.append(f"An earlier install of {name} had stopped partway; the old copy it left behind was moved "
                             "to the backup folder.")
            for left in r["leftovers"]:
                notes.append(f"The old copy could not be fully deleted and was left at {left}; you can delete it yourself.")
            if r["errors"] and not r["written"]:
                failed.append(dict(name=name, error="; ".join(f"{k}: {v}" for k, v in r["errors"].items())))
                continue
            if r["errors"]:                                                 # some formats worked, some did not
                prev = state["installed"].get(p["id"]) or {}
                files = r["written"] + [f for f in prev.get("files", []) if f not in r["written"] and Path(f).exists()]
                state["installed"][p["id"]] = dict(version=old_v, at=time.strftime("%Y-%m-%d %I:%M %p"), app=UP.current(), files=files)
                partial.append(dict(name=name, installed_formats=[f for f in p["files"] if f not in r["errors"]],
                                    failed_formats=dict(r["errors"])))
                continue
            state["installed"][p["id"]] = dict(version=p.get("version", ""), at=time.strftime("%Y-%m-%d %I:%M %p"),
                                               app=UP.current(), files=r["written"])
            done.append(name)
        state["prompted"] = True
        _save(state)
    try:
        backup_dir.rmdir()                                                  # only succeeds when nothing was backed up
    except OSError:
        pass
    if backup_dir.exists():
        try:
            os.chmod(backup_dir, 0o700)
        except OSError:
            pass
    if done or partial:
        notes.insert(0, "Restart your music program, or use its plug-in rescan, so it finds the new plug-ins.")
    return dict(installed=done, failed=failed, partial=partial, skipped=skipped,
                backup=str(backup_dir) if backup_dir.exists() else "", note=" ".join(notes))


def dismiss():
    """\"Not now\": the first-run question is not asked again. Setup -> Extras still lists everything."""
    with LOCK:
        d = _load()
        d["prompted"] = True
        _save(d)
    return state()


# ---------------------------------------------------------------- what to show
def state():
    m, inst = manifest(), _load()
    rows = []
    for p in m["plugins"]:
        rec = inst["installed"].get(p["id"]) or {}
        # a plug-in the person later deleted by hand counts as not installed
        have = [f for f in rec.get("files", []) if Path(f).exists()]
        iv = rec.get("version", "") if have else ""
        rows.append(dict(id=p["id"], name=p.get("name", p["id"]), description=p.get("description", ""),
                         version=p.get("version", ""), installed_version=iv, formats=sorted(p["files"]),
                         status=status_of(p.get("version", ""), iv), needs_optional=p.get("needs_optional", ""),
                         supported=platform_supported(p.get("platform")),
                         **({} if platform_supported(p.get("platform")) else dict(unsupported_reason=unsupported_reason(p.get("platform"))))))
    return dict(available=bool(rows), plugins=rows, optional=[_optional_view(o) for o in m["optional"]],
                prompt_due=bool(rows) and not inst.get("prompted") and any(r["status"] == "new" and r["supported"] for r in rows),
                where={k: str(v) for k, v in target_dirs().items()}, job=dict(JOB))


# ---------------------------------------------------------------- the offer made through plugin_updates
def update_items():
    """The installed ones with a newer bundled version: [(id, name)] for plugin_updates."""
    return [(r["id"], r["name"]) for r in state()["plugins"] if r["status"] == "outdated" and r["supported"]]


# ================================================================ optional downloads (big files)
JOB = {"id": "", "status": "idle", "got": 0, "size": 0, "error": ""}        # idle | downloading | verifying | done | error
_CANCEL = threading.Event()
_THREAD = [None]
_SHA = set("0123456789abcdef")
RELATIVE_OK = lambda p: bool(p) and not p.startswith(("/", "\\")) and ".." not in Path(p).parts and ":" not in p


def _https(url):
    try:
        u = urllib.parse.urlsplit(url)
        return u.scheme == "https" and bool(u.hostname) and not u.username and not u.password
    except ValueError:
        return False


def _files(entry):
    """The entry's files that are whole: [{path, url, sha256, size}]. Empty when it is not published yet."""
    out = []
    for f in entry.get("files") or []:
        if not isinstance(f, dict):
            return []
        sha, size = str(f.get("sha256", "")).lower(), f.get("size")
        if not (_https(str(f.get("url", ""))) and len(sha) == 64 and set(sha) <= _SHA and isinstance(size, int)
                and not isinstance(size, bool) and size > 0 and RELATIVE_OK(str(f.get("path", "")))):
            return []
        out.append(dict(path=str(f["path"]), url=f["url"], sha256=sha, size=size))
    return out


def _root():
    return paths.HOME


def _entry(id_):
    for o in manifest()["optional"]:
        if o["id"] == id_:
            return o
    return None


def _present(entry):
    fs = _files(entry)
    return bool(fs) and all((_root() / f["path"]).is_file() and (_root() / f["path"]).stat().st_size == f["size"] for f in fs)


def _via_extra_message(o):
    """Where an entry fetched by Setup > Extras is downloaded ("" when it names no extra this version has)."""
    name = o.get("via_extra")
    if not isinstance(name, str) or not name:
        return ""
    try:
        from hypnomix import extras
        title = extras.EXTRAS[name]["title"]
    except Exception:
        return ""
    return f"Download it in Setup > Extras > {title}."


def _optional_view(o):
    fs = _files(o)
    ok = platform_supported(o.get("platform"))
    unpublished = _via_extra_message(o) or "Not published yet: it will appear here once the project posts it."
    return dict(supported=ok, unsupported_reason=unsupported_reason(o.get("platform")),
                id=o["id"], name=o.get("name", o["id"]), description=o.get("description", ""), size_text=o.get("size_text", ""),
                size=sum(f["size"] for f in fs), published=bool(fs), installed=_present(o),
                checked=False,                                          # never ticked for the person
                message=unsupported_reason(o.get("platform")) if not ok else "" if fs else unpublished)


def _fmt_gb(n):
    return f"{n / 1e9:.1f} GB"


def _fetch(f, cancel, tick):
    """Download one file to <root>/<path>.part, resuming from what is already there, then check its SHA-256."""
    dest = _root() / f["path"]
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    have = part.stat().st_size if part.exists() else 0
    JOB["status"] = "downloading"                                           # back from "verifying" of the file before
    if have > f["size"]:
        part.unlink()
        tick(-min(have, f["size"]))                                         # start_download counted at most the file's size
        have = 0
    if have < f["size"]:
        req = urllib.request.Request(f["url"], headers={"User-Agent": "HypnoMix", **({"Range": f"bytes={have}-"} if have else {})})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                if urllib.parse.urlsplit(r.geturl()).scheme != "https":
                    raise OSError("the download ended on a non-HTTPS address")
                if have and r.status != 206:                           # the server ignored the range: start again
                    tick(-have)
                    have = 0
                if not have:
                    open(part, "wb").close()
                with open(part, "ab") as out:
                    got = have
                    while True:
                        if cancel():
                            raise InterruptedError("cancelled")
                        chunk = (getattr(r, "read1", None) or r.read)(1 << 20)
                        if not chunk:
                            break
                        got += len(chunk)
                        if got > f["size"]:
                            raise OSError("the download is bigger than the project says it is")
                        out.write(chunk)
                        tick(len(chunk))
        except urllib.error.URLError as e:
            raise OSError(f"download failed: {getattr(e, 'reason', e)}")
    if part.stat().st_size != f["size"]:
        raise OSError("the download stopped early; press Download again to carry on")
    JOB["status"] = "verifying"
    h = hashlib.sha256()
    with open(part, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            if cancel():
                raise InterruptedError("cancelled")
            h.update(chunk)
    if h.hexdigest() != f["sha256"]:
        part.unlink()
        raise OSError("The download is not the file the project published (its SHA-256 fingerprint does not match), "
                      "so it was deleted. Try again later.")
    if os.name != "nt" and f["path"].startswith("bin/"):
        os.chmod(part, 0o755)
    os.replace(part, dest)


def start_download(id_):
    """Start the optional download in the background -> state(). A click only, never automatic."""
    e = _entry(id_)
    if not e:
        raise ValueError("Unknown download.")
    if not platform_supported(e.get("platform")):
        raise ValueError(unsupported_reason(e.get("platform")) + ", so this download is not offered here.")
    fs = _files(e)
    if not fs:
        raise ValueError("This download is not published yet.")
    with LOCK:
        if JOB["status"] in BUSY:
            return state()
        need = sum(f["size"] for f in fs)
        parts = 0                                                           # already on disk in .part files (a resume)
        for f in fs:
            dest, pt = _root() / f["path"], (_root() / f["path"]).with_name(Path(f["path"]).name + ".part")
            if not dest.is_file() and pt.is_file():
                parts += min(pt.stat().st_size, f["size"])
        free = shutil.disk_usage(_root() if _root().exists() else Path.home()).free
        if free < need - parts + (1 << 30):
            raise ValueError(f"This needs about {_fmt_gb(need)} free on your disk and only {_fmt_gb(free)} is free.")
        _CANCEL.clear()
        JOB.update(id=id_, status="downloading", got=sum(f["size"] for f in fs if (_root() / f["path"]).is_file()) + parts,
                   size=need, error="")

    def run():
        try:
            for f in fs:
                dest = _root() / f["path"]
                if dest.is_file() and dest.stat().st_size == f["size"]:
                    continue
                def tick(n):
                    JOB["got"] += n
                _fetch(f, _CANCEL.is_set, tick)
            JOB.update(status="done")
        except InterruptedError:
            JOB.update(status="idle", error="")                         # the partly downloaded file stays, so Download resumes
        except Exception as ex:
            JOB.update(status="error", error=str(ex))
    t = threading.Thread(target=run, daemon=True)
    _THREAD[0] = t
    t.start()
    return state()


def cancel_download(wait=5.0):
    if JOB["status"] in BUSY:
        _CANCEL.set()
        t = _THREAD[0]
        if t and wait:
            t.join(timeout=wait)
    return state()


# ---------------------------------------------------------------- the server's routes
def handle_get(path, q):
    if path == "/api/setup/plugins":
        return 200, state()
    return None


def handle_post(path, body):
    try:
        if path == "/api/setup/plugins/install":
            ids = body.get("ids")
            if ids is not None and not (isinstance(ids, list) and all(isinstance(i, str) for i in ids)):
                return 400, dict(error="ids must be a list of plug-in ids")
            res = install(ids)
            return 200, dict(res, state=state())
        if path == "/api/setup/plugins/dismiss":
            return 200, dismiss()
        if path == "/api/setup/plugins/download":
            return 200, start_download(str(body.get("id", "")))
        if path == "/api/setup/plugins/cancel":
            return 200, cancel_download()
    except ValueError as e:
        return 400, dict(error=str(e))
    return None
