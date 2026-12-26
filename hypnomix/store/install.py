"""Download, unpack and install store items, and remove exactly what was installed.

Sounds (instruments, drum kits, sample packs) install on macOS, Windows and Linux. The plug-in downloads in the catalogue
are the publishers' Mac files, so on another system a plug-in is not installed: the message names the publisher's page
(see check_item).

Safety rules, all enforced here:
  - downloads are HTTPS only, redirects included, and a redirect to another host never carries a token; a sha256 is
    checked when one is known (the catalogue's, or the digest GitHub publishes for the release asset), and a mismatch
    deletes the download. A download with nothing to check it against is NOT installed until the person confirms,
    in plain words, that it is not verified (NotVerified; --unverified on the command line)
  - limits: a maximum download size (the catalogue's size plus a margin, else DEFAULT_MAX_DOWNLOAD), an overall
    deadline, a free-space check before a big download and before copying, and while unpacking a cap on the entry
    count, on the total unpacked size and on the unpack ratio (a small archive that explodes is refused)
  - an unpack or a copy may take as long as its size needs: 15 minutes plus one second for every 2 MB (of the download, or of
    what it says it unpacks to, if that is more), never more than 2 hours (see unpack_limit); the person can cancel it
    at any time, and when the limit is reached the message says how long it was allowed and that nothing was installed
  - nothing from a download is ever run. Archives are unpacked with path checks (no absolute paths, no "..", no
    links that point outside; on a Python without tarfile's data filter a tar with any link is refused, and every
    member is checked before anything is extracted); a .dmg is attached read-only, without opening a window and
    without accepting a licence agreement for you, copied from and detached
  - plug-in bundles (.vst3 .component .clap .lv2 .vst) are copied into ~/Library/Audio/Plug-Ins/<Format>/; samples
    and SFZ content into ~/Music/Hypnomix Library/<Kind>/<Name>/
  - an installer package (.pkg) is never run for you: it is kept (marked as downloaded from the internet, so macOS
    checks it) and opened in Apple's Installer for you to read and run; it installs outside your home folder. That holds
    for a package found inside a disk image or an archive, and for a download that IS the package
  - every file and folder installed is written to a manifest, so uninstall removes exactly that (compared by real
    path: a link in a parent folder, or a plug-in folder itself, is refused) and an update replaces it; anything
    already there that the store did not install is left alone unless you confirm
  - HYPNOMIX_STORE_ROOT=/some/folder puts every target (plug-ins, library, manifest, downloads) under that folder,
    for tests and trying things out
"""
import hashlib
import http.client
import json
import os
import posixpath
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from pathlib import Path

from hypnomix.core import atomic, tools
from hypnomix.store import catalogue as C

try:                                    # a Python built without liblzma still imports the store
    from lzma import LZMAError as _LZMAError
except ImportError:                     # pragma: no cover
    class _LZMAError(Exception):
        pass

PLUGIN_DIRS = {".vst3": "VST3", ".component": "Components", ".clap": "CLAP", ".lv2": "LV2", ".vst": "VST", ".dll": "VST"}
FORMAT_OF = {".vst3": "VST3", ".component": "AU", ".clap": "CLAP", ".lv2": "LV2", ".vst": "VST", ".dll": "VST"}
KIND_DIRS = {"drum kit": "Drum Kits", "sample pack": "Sample Packs", "sfz instrument": "SFZ Instruments"}
ARCHIVE_EXT = (".zip", ".tar", ".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tbz2", ".7z", ".dmg")
JUNK = {"__MACOSX", ".DS_Store", ".fseventsd", ".Trashes", ".background"}
UA = "hypnomix-store"
_lock = threading.RLock()

# limits (module level so a test can lower them)
DEFAULT_MAX_DOWNLOAD = 2 * 10 ** 9      # bytes, when the catalogue and the publisher state no size
DOWNLOAD_MARGIN = 1.5                   # a catalogue size is rough: allow this much over it (+ DOWNLOAD_SLACK)
DOWNLOAD_SLACK = 64 * 10 ** 6
INSTALL_DEADLINE_S = 4 * 3600           # the whole install: download, unpack, copy
MAX_ENTRIES = 100000                    # files and folders in one archive
MAX_UNPACKED = 20 * 10 ** 9             # bytes unpacked from one download, nested archives included
MAX_RATIO = 100                         # unpacked / downloaded; a "zip bomb" is far above this
MIN_UNPACK_ALLOWED = 32 * 10 ** 6       # a tiny archive may still unpack to this much
SPACE_FACTOR = 3                        # download + unpacked copy + installed copy
SPACE_MARGIN = 512 * 10 ** 6
UNPACK_BASE_S = 900                     # an unpack or copy may always take this long ...
UNPACK_SLOW_BYTES_S = 2 * 10 ** 6       # ... plus one more second for every this many bytes (a slow, busy disk)
UNPACK_MAX_S = 2 * 3600                 # ... but never more than this
MAX_LINK_BYTES = 4096                   # a link entry's target is a short path, never megabytes of "data"
MAX_API_BYTES = 8 * 10 ** 6             # a GitHub release answer is a few hundred KB at most
MAX_LISTING_BYTES = 64 * 10 ** 6        # the text an archive listing may print (MAX_ENTRIES names fit many times over)
_clock = time.monotonic                 # the unpack watchdog's clock and sleep (a test swaps them for a fake clock)
_sleep = time.sleep


class StoreError(Exception):
    pass


# what a broken, cut-off, encrypted or unsupported archive raises while it is read or unpacked: all of it becomes one
# plain StoreError. A damaged .tar.xz raises lzma's own error (not an OSError), an encrypted zip a RuntimeError, and a
# zip packed with a method this Python lacks a NotImplementedError.
_UNPACK_ERRORS = (tarfile.TarError, zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, zlib.error, _LZMAError,
                  RuntimeError, NotImplementedError, UnicodeError, OSError)


class NotVerified(StoreError):
    """The download has no sha256 to be checked against: it is installed only after a second, explicit confirmation."""
    def __init__(self, name, url="", pkg=False):
        self.name, self.url, self.pkg = name, url, pkg
        host = urllib.parse.urlparse(url).hostname or "its publisher"
        super().__init__(
            f"{name} is NOT VERIFIED: its publisher gives no sha256 fingerprint for this download, so HypnoMix cannot "
            f"check that the file is the one the publisher released. It would be fetched over HTTPS from {host}."
            + (" It is an installer package: once you click through Apple's Installer it runs with administrator rights."
               if pkg else "")
            + " Install it only if you trust that address.")


class NeedsConfirm(StoreError):
    """Something the store did not install is already where an item would go."""
    def __init__(self, paths):
        self.paths = [str(p) for p in paths]
        super().__init__("already there, and not installed by the store: " + ", ".join(self.paths)
                         + ". Confirm to replace (the old copy is moved to the store's trash folder, not deleted).")


# ---------------------------------------------------------------- where things go
PLATFORM_NOTE = ("The Store supports macOS, Windows, and Linux. On this unsupported operating system nothing was "
                 "installed. Free plug-ins can still be downloaded from their publishers' own pages (see the "
                 "catalogue's homepage links).")


def _platform(platform=None):
    return str(sys.platform if platform is None else platform)


def supported(platform=None):
    """The store installs on macOS, Windows, and Linux (or anywhere when HYPNOMIX_STORE_ROOT is set)."""
    plat = _platform(platform)
    return plat == "darwin" or plat == "win32" or plat.startswith("linux") or root() is not None


def check_platform():
    if not supported():
        raise StoreError(PLATFORM_NOTE)


# What the page says at the top on Windows and Linux, where only the sounds can be installed from here.
SOUNDS_ONLY_NOTE = ("On this computer the Store installs sounds: instruments, drum kits and sample packs. The plug-in "
                    "downloads it knows are for the Mac, so each plug-in has a button that opens its publisher's page, "
                    "where many of them also offer a version for Windows or Linux.")


def item_supported(item, platform=None):
    """Whether this item's download is made for this computer. Every plug-in in the catalogue names the publisher's Mac
    file (method "bundles" or "pkg"): copied into a Windows or Linux plug-in folder it could never load."""
    if not supported(platform):
        return False
    return item.get("method") not in ("bundles", "pkg") or _platform(platform) == "darwin" or root() is not None


def check_item(item):
    check_platform()
    if not item_supported(item):
        raise StoreError(f"{item['name']}: the download the Store knows is for the Mac, so nothing was installed. See "
                         f"whether its publisher has a version for this computer: {item['homepage']}")


def root():
    r = os.environ.get("HYPNOMIX_STORE_ROOT")
    return Path(r).expanduser() if r else None


def home():
    return root() or Path.home()


def plugins_dir(platform=None):
    """Base plug-in directory for the given platform (macOS: ~/Library/Audio/Plug-Ins; Windows: %CommonProgramFiles%; Linux: ~)."""
    plat = _platform(platform)
    if plat == "win32":
        if root() is not None:
            return root() / "CommonProgramFiles"
        return Path(os.environ.get("CommonProgramFiles") or r"C:\Program Files\Common Files")
    if plat.startswith("linux"):
        return home()
    return home() / "Library" / "Audio" / "Plug-Ins"


def plugin_dir_for_ext(ext, platform=None):
    """Target directory for a plug-in extension ('.vst3', '.lv2', '.clap', '.component', '.vst', '.dll') on the platform."""
    e = str(ext or "").lower()
    if e not in PLUGIN_DIRS:
        raise StoreError(f"unsupported plug-in format: {ext!r}")
    plat = _platform(platform)
    if plat == "win32":
        if root() is not None:
            if e == ".lv2":
                return root() / "AppData" / "Roaming" / "LV2"
            if e in (".vst", ".dll"):
                return root() / "ProgramFiles" / "VSTPlugins"
            return root() / "CommonProgramFiles" / PLUGIN_DIRS[e]
        if e == ".lv2":
            appdata = os.environ.get("APPDATA")
            base = Path(appdata) if appdata else (Path.home() / "AppData" / "Roaming")
            return base / "LV2"
        if e in (".vst", ".dll"):
            pf = os.environ.get("ProgramFiles") or r"C:\Program Files"
            return Path(pf) / "VSTPlugins"
        cpf = os.environ.get("CommonProgramFiles") or r"C:\Program Files\Common Files"
        return Path(cpf) / PLUGIN_DIRS[e]
    if plat.startswith("linux"):
        linux_map = {
            ".vst3": ".vst3",
            ".lv2": ".lv2",
            ".clap": ".clap",
            ".vst": ".vst",
            ".dll": ".vst",
            ".component": ".component",
        }
        return home() / linux_map[e]
    return plugins_dir(plat) / PLUGIN_DIRS[e]


def library_dir():
    return home() / "Music" / "Hypnomix Library"


def state_dir():
    if root():
        return root() / ".hypnomix" / "store"
    return Path(os.environ.get("HYPNOMIX_HOME") or "~/.hypnomix").expanduser() / "store"   # follows HYPNOMIX_HOME


def manifest_path():
    return state_dir() / "manifest.json"


def target_for_bundle(bundle, platform=None):
    bundle = Path(bundle)
    return plugin_dir_for_ext(bundle.suffix.lower(), platform=platform) / bundle.name


def target_for_content(item):
    name = item["name"]
    if not C.safe_part(name):                              # never a path of its own ("..", "a/b"): the catalogue is checked
        raise StoreError(f"{name!r} is not usable as a folder name")  # when loaded, and this guards the use itself
    return library_dir() / KIND_DIRS[item["kind"]] / name


def _real(p):
    return os.path.normcase(os.path.realpath(str(p)))      # normcase: Windows names differ in case and are one folder


def _inside_targets(p):
    """True only for a path the store itself would have installed: one item exactly inside a plug-in format folder
    (VST3, Components, ...), a content kind folder (Drum Kits, ...), or a kept installer's own folder. Compared by REAL
    path, so a link in a parent folder cannot lead elsewhere, and the format or kind folder itself (or anything above
    it) is never accepted: removing it would take every other plug-in with it."""
    p = Path(os.path.abspath(str(p)))                      # no ".." left, so the name below is the real last part
    if p.name in ("", ".", ".."):
        return False
    parent = _real(p.parent)
    ok = {_real(plugin_dir_for_ext(ext)) for ext in PLUGIN_DIRS} | {_real(library_dir() / d) for d in KIND_DIRS.values()}
    if parent in ok:
        return True
    inst = _real(state_dir() / "installers")               # installers/<id>/<package>
    return os.path.dirname(parent) == inst and os.path.basename(parent) not in ("", ".", "..")


# ---------------------------------------------------------------- manifest
def manifest():
    from hypnomix.core import atomic
    m = atomic.load_json(manifest_path(), None, warn=False)          # a cut-off manifest falls back to its backup
    if not (isinstance(m, dict) and isinstance(m.get("items"), dict)):
        return {"items": {}}
    for iid in list(m["items"]):                                     # a hand-edited or half-merged entry never crashes
        e = m["items"][iid]                                          # status, uninstall or the next install
        if not isinstance(e, dict):
            del m["items"][iid]
            continue
        if not isinstance(e.get("paths", []), list):
            e["paths"] = []
        else:
            e["paths"] = [x for x in e.get("paths", []) if isinstance(x, str) and x]
        if e.get("installer") is not None and not isinstance(e.get("installer"), str):
            e.pop("installer", None)
    return m


def _save_manifest(m):
    from hypnomix.core import atomic
    atomic.write_json(manifest_path(), m, indent=2)                  # whole or not at all, the last good one kept


def owner_of(path, m=None):
    path = str(path)
    for iid, e in (m or manifest())["items"].items():
        if path in e.get("paths", []):
            return iid
    return None


# ---------------------------------------------------------------- network
def _origin(url):
    u = urllib.parse.urlparse(url)
    return (u.scheme, (u.hostname or "").lower(), u.port or 443)


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlparse(newurl).scheme != "https":
            raise StoreError(f"refused a redirect to a non-HTTPS address: {newurl}")
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and _origin(newurl) != _origin(req.full_url):
            for h in ("Authorization", "Cookie", "Proxy-Authorization"):      # a token belongs to the origin it was sent to
                new.headers.pop(h, None)
                new.headers.pop(h.capitalize(), None)
                new.unredirected_hdrs.pop(h, None)
                new.unredirected_hdrs.pop(h.capitalize(), None)
        return new


_opener = urllib.request.build_opener(_HttpsOnly())


def _open(url, headers=None, timeout=30):
    if urllib.parse.urlparse(url).scheme != "https":
        raise StoreError(f"only HTTPS downloads are allowed: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    return _opener.open(req, timeout=timeout)


def _offline(e):
    """A sentence for a connection that never came about, with the system's own words kept in brackets."""
    why = getattr(e, "reason", None) or e
    why = getattr(why, "strerror", None) or why
    return f"Check your internet connection and try again ({why})"


def _github(path):
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    tok = os.environ.get("HYPNOMIX_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if tok:
        h["Authorization"] = "Bearer " + tok
    try:
        with _open("https://api.github.com" + path, h) as r:
            raw = r.read(MAX_API_BYTES + 1)
    except urllib.error.HTTPError as e:
        if e.code in (403, 429) and (e.headers or {}).get("X-RateLimit-Remaining") == "0":
            raise StoreError("GitHub's limit of 60 look-ups an hour is used up; try again later "
                             "(or set GITHUB_TOKEN for a higher limit)")
        raise StoreError(f"GitHub said {e.code} for {path}")
    except urllib.error.URLError as e:
        raise StoreError(f"could not reach GitHub. {_offline(e)}")
    except (OSError, http.client.HTTPException) as e:      # a timeout or a dropped connection while the answer is read
        raise StoreError(f"could not reach GitHub. {_offline(e)}")
    if len(raw) > MAX_API_BYTES:
        raise StoreError(f"GitHub's answer for {path} is far larger than a release listing; refused")
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:                                     # cut off, or a proxy's HTML page instead of JSON
        raise StoreError(f"GitHub's answer for {path} could not be read (it is not JSON); try again later")
    if not isinstance(data, dict):
        raise StoreError(f"GitHub's answer for {path} is not a release; try again later")
    return data


_resolved = {}


def resolve(item, fresh=False):
    """Where the newest download is -> dict(version, url, filename, size, sha256, published) or dict(page=url)."""
    s = item["source"]
    if s["type"] == "page":
        return {"page": item["homepage"], "version": "", "note": s.get("note", "")}
    hint = C.size_bytes(item)
    if s["type"] == "url":
        fn = C.url_filename(s["url"])
        if not C.safe_part(fn):
            raise StoreError(f"{item['name']}: the download's file name {fn!r} is not a plain file name; refused")
        return {"version": s["version"], "url": s["url"], "filename": fn, "size": None, "size_hint": hint,
                "sha256": s.get("sha256"), "published": ""}
    key = (item["id"], s["repo"], s.get("tag"), s["asset"])
    hit = _resolved.get(key)
    if hit and not fresh and time.time() - hit[0] < 600:
        return hit[1]
    rel = _github(f"/repos/{s['repo']}/releases/" + (f"tags/{urllib.parse.quote(s['tag'])}" if s.get("tag") else "latest"))
    pat = re.compile(s["asset"])
    listed = rel.get("assets")
    assets = [a for a in (listed if isinstance(listed, list) else [])      # an odd answer never crashes the look-up
              if isinstance(a, dict) and isinstance(a.get("name"), str) and isinstance(a.get("browser_download_url"), str)
              and pat.search(a["name"])]
    if not assets:
        raise StoreError(f"{item['name']}: no download in {s['repo']} release {rel.get('tag_name')} matches "
                         f"{s['asset']} (the publisher may have renamed it; the catalogue needs updating)")
    a = assets[0]
    if not C.safe_part(a["name"]):
        raise StoreError(f"{item['name']}: the release file's name {a['name']!r} is not a plain file name; refused")
    dig = a.get("digest") if isinstance(a.get("digest"), str) else ""
    published = dig.split(":", 1)[1].lower() if dig.startswith("sha256:") else None
    pinned = s.get("sha256")
    if pinned and published and published != pinned.lower():
        raise StoreError(f"{item['name']}: GitHub's fingerprint for {a['name']} is not the one pinned in the catalogue "
                         "(the release was changed); nothing was downloaded")
    out = {"version": a["name"] if s.get("tag") else rel.get("tag_name", ""), "url": a["browser_download_url"],
           "filename": a["name"], "size_hint": hint,
           "size": a["size"] if isinstance(a.get("size"), int) and not isinstance(a.get("size"), bool) and a["size"] > 0 else None,
           "published": a.get("updated_at") or rel.get("published_at", ""),
           "sha256": pinned or published, "release": rel.get("html_url")}
    _resolved[key] = (time.time(), out)
    return out


def _gb(n):
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB"


def _duration(seconds):
    s = int(round(seconds))
    if s >= 7200 and s % 3600 == 0:
        return f"{s // 3600} hours"
    return f"{-(-s // 60)} minutes" if s >= 120 else f"{s} seconds"      # whole minutes, rounded up (950 s is 16, not 15)


def unpack_limit(nbytes):
    """How many seconds an unpack or a copy of this many bytes may take: UNPACK_BASE_S (15 minutes) plus one second for
    every UNPACK_SLOW_BYTES_S (2 MB), never more than UNPACK_MAX_S (2 hours). A 100 MB download gets 16 minutes, 3 GB
    gets 40, and anything from about 13 GB up (12.6 GB exactly) gets the 2-hour ceiling."""
    return int(min(UNPACK_MAX_S, UNPACK_BASE_S + max(int(nbytes or 0), 0) / UNPACK_SLOW_BYTES_S))


def _too_slow(what, limit, nbytes):
    return StoreError(f"{what} took longer than the {_duration(limit)} the store allows for a download of {_gb(nbytes)}, "
                      "so it was stopped and nothing was installed. The disk may be slow or busy: try again when the "
                      "computer is quiet (the downloaded file was deleted).")


def download_cap(size=None, hint=0):
    """The most bytes a download may be: the publisher's exact size plus 10%, else the catalogue's rough size with a
    margin, else DEFAULT_MAX_DOWNLOAD."""
    if size:
        return int(size * 1.1) + 16 * 10 ** 6
    if hint:
        return int(hint * DOWNLOAD_MARGIN) + DOWNLOAD_SLACK
    return DEFAULT_MAX_DOWNLOAD


def free_bytes(path):
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(str(p)).free
    except OSError as e:                                   # a drive that is not there (an unplugged disk, a bad drive letter)
        raise StoreError(f"could not read how much space is free on the disk that holds {path}: {e}")


def check_space(need, *where):
    """Refuse, before downloading or copying, when the disk that holds any of these folders has less than need free."""
    for w in where:
        free = free_bytes(w)
        if free < need:
            raise StoreError(f"this needs about {_gb(need)} free on the disk that holds {w}, and only {_gb(free)} is "
                             "free. Free some space (or remove something you do not need) and try again.")


def _stop_check(deadline, cancel):
    if cancel and cancel():
        raise StoreError("cancelled: nothing was installed")
    if deadline and time.monotonic() > deadline:
        raise StoreError("this took longer than the store allows (the whole install must finish within "
                         f"{INSTALL_DEADLINE_S // 3600} hours): stopped, nothing was installed")


def download(url, dest, sha256=None, size=None, progress=None, max_bytes=None, deadline=None, cancel=None):
    """Stream url into dest over HTTPS. Checks the sha256 when given -> the sha256 of what was downloaded.
    max_bytes: refuse a download bigger than this (default DEFAULT_MAX_DOWNLOAD); deadline: a time.monotonic() value
    after which it stops; cancel: a function that returns True to stop."""
    dest = Path(dest)
    part = dest.with_name(dest.name + ".part")
    cap = max_bytes or DEFAULT_MAX_DOWNLOAD
    deadline = deadline or time.monotonic() + INSTALL_DEADLINE_S
    h = hashlib.sha256()
    got = 0
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with _open(url, timeout=60) as r, open(part, "wb") as f:
            if urllib.parse.urlparse(r.geturl()).scheme != "https":
                raise StoreError("the download ended on a non-HTTPS address")
            try:
                clen = int(r.headers.get("Content-Length") or 0)
            except ValueError:
                clen = 0
            if clen > cap:
                raise StoreError(f"the download says it is {_gb(clen)}, more than the {_gb(cap)} this item is allowed: refused")
            total = clen or size or 0
            while True:
                _stop_check(deadline, cancel)
                chunk = (getattr(r, "read1", None) or r.read)(1 << 18)     # read1: returns what has arrived, so a slow drip
                if not chunk:                                              # cannot hold the deadline and Cancel back
                    break
                f.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if got > cap:
                    raise StoreError(f"the download went past the {_gb(cap)} this item is allowed: stopped and deleted it")
                if progress:
                    progress("download", got, total)
        if total and got != total:
            raise StoreError(f"the download stopped early ({got} of {total} bytes)")
        digest = h.hexdigest()
        if sha256 and digest != sha256.lower():
            raise StoreError(f"the download's sha256 is {digest}, but the publisher says {sha256}: deleted it, "
                             "nothing was installed")
        os.replace(part, dest)
        return digest
    except urllib.error.HTTPError as e:
        raise StoreError(f"download failed: the maker's server answered {e.code} ({e.reason}). Try again later, or get it from the maker's own page")
    except urllib.error.URLError as e:                     # no connection at all
        raise StoreError(f"download failed: the maker's server could not be reached. {_offline(e)}")
    except (http.client.HTTPException, OSError) as e:      # it broke off on the way, or the disk refused
        raise StoreError(f"download failed: {e}")
    finally:
        try:                                               # the unfinished file never outlives a failed download, and a
            part.unlink()                                  # file that cannot be removed (held open by a scanner on
        except OSError:                                    # Windows) never hides the real reason
            pass


# ---------------------------------------------------------------- unpacking (nothing is ever run)
def _safe_name(name):
    p = Path(name)
    return not (name.startswith("/") or name.startswith("\\") or ".." in p.parts or re.match(r"^[A-Za-z]:", name))


def _is_windows():
    return os.name == "nt"


def _safe_link(name, target):
    if not target or "\\" in target or target.startswith("/") or re.match(r"^[A-Za-z]:", target):
        return False
    norm_name = name.replace("\\", "/") if _is_windows() else name
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(norm_name), target))
    return not (joined == ".." or joined.startswith("../") or posixpath.isabs(joined) or os.path.isabs(joined))


def archive_kind(name):
    n = name.lower()
    for ext in sorted(ARCHIVE_EXT, key=len, reverse=True):
        if n.endswith(ext):
            return ext
    return None


class Budget:
    """What one download may unpack to, counted over the archive and any archives found inside it: the number of
    entries, the total bytes, and the ratio of bytes to the size of what was downloaded. Also carries the deadline
    and the cancel check, so a long unpack can be stopped."""
    def __init__(self, archive_bytes, deadline=None, cancel=None, max_bytes=None, max_entries=None):
        self.archive_bytes = int(archive_bytes or 0)
        self.max_bytes = max_bytes or min(MAX_UNPACKED, max(MIN_UNPACK_ALLOWED, MAX_RATIO * int(archive_bytes or 0)))
        self.max_entries = max_entries or MAX_ENTRIES
        self.bytes = self.entries = 0
        self.deadline, self.cancel = deadline, cancel

    def add(self, nbytes=0, entries=0):
        self.bytes += nbytes
        self.entries += entries
        if self.entries > self.max_entries:
            raise StoreError(f"refused: the download holds more than {self.max_entries} files and folders")
        if self.bytes > self.max_bytes:
            raise StoreError(f"refused: the download would unpack to more than {_gb(self.max_bytes)} "
                             "(far larger than what was downloaded, or past the store's limit)")

    def left(self):
        return max(self.max_bytes - self.bytes, 0)

    def limit_s(self):
        """The seconds one unpack or copy may take: scaled by the larger of the download and what it says it holds."""
        return unpack_limit(max(self.archive_bytes, self.bytes))

    def check(self):
        _stop_check(self.deadline, self.cancel)

    def watch(self):
        """-> a function to call between the files of an unpack done in Python (a tar, or a zip on a system without
        ditto). It stops the unpack when the person cancels, when the install's overall deadline passes, and when this
        unpack has taken longer than limit_s() (so a big archive gets the time its size needs, and no more than the cap)."""
        start = _clock()

        def tick():
            self.check()
            if _clock() - start > self.limit_s():
                raise _too_slow("Unpacking", self.limit_s(), max(self.archive_bytes, self.bytes))
        return tick


def _tree_size(p, tick=None):
    """Bytes and entry count under p (links counted, never followed). `tick`, when given, is called for every folder
    so that a long walk can be cancelled."""
    n = c = 0
    for dirpath, dirs, files in os.walk(p):
        if tick:
            tick()
        c += len(dirs) + len(files)
        for f in files:
            try:
                n += os.lstat(os.path.join(dirpath, f)).st_size
            except OSError:
                pass
    return n, c


def _has_data_filter():
    """tarfile's safe extraction filter (Python 3.12, and the security releases of 3.8 to 3.11)."""
    return hasattr(tarfile, "data_filter")


def unpack(src, dest, budget=None):
    """Unpack an archive or disk image into dest, refusing anything that would land outside it or that unpacks to
    far more than was downloaded (see Budget)."""
    src, dest = Path(src), Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    budget = budget or Budget(src.stat().st_size)
    try:
        _unpack(src, dest, budget)
    except _UNPACK_ERRORS as e:
        raise StoreError(f"could not unpack {src.name}: {e}")
    _check_links(dest)
    return dest


def _zip_link_target(z, info):
    """The target a zip's link entry holds. It is a short path: an entry marked as a link that claims megabytes is
    refused before any of it is read (reading it would unpack all of it into memory)."""
    if info.file_size > MAX_LINK_BYTES:
        raise StoreError(f"refused: the archive has a link that is not a link ({info.filename})")
    return z.read(info).decode("utf-8", "replace")


def _extract_zip(z, infos, dest, budget):
    """Unpack a zip in Python, one entry at a time (so Cancel and the time limit can stop it), keeping the permission
    bits. The owner can always read and write what was unpacked: a read-only entry would otherwise be a file that
    Windows refuses to move, replace or delete (the work folder, and later the uninstall, would be stuck with it)."""
    tick = budget.watch()
    for i in infos:
        tick()
        out = z.extract(i, dest)
        mode = (i.external_attr >> 16) & 0o777
        if mode and not i.is_dir() and not os.path.islink(out):
            os.chmod(out, mode | 0o600)


def _unpack(src, dest, budget):
    kind = archive_kind(src.name)
    if kind == ".zip":
        with zipfile.ZipFile(src) as z:
            infos = z.infolist()
            budget.add(sum(i.file_size for i in infos), len(infos))
            for i in infos:
                if not _safe_name(i.filename):
                    raise StoreError(f"refused: the archive has an unsafe path {i.filename!r}")
                if stat.S_ISLNK(i.external_attr >> 16) and not _safe_link(i.filename, _zip_link_target(z, i)):
                    raise StoreError(f"refused: the archive has a link pointing outside it ({i.filename})")
            if sys.platform == "darwin" and shutil.which("ditto"):
                _run_limited(["ditto", "-x", "-k", str(src), str(dest)], "unzipping", dest, budget)   # keeps links and permissions
            else:
                _extract_zip(z, infos, dest, budget)
    elif kind in (".tar", ".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tbz2"):
        with tarfile.open(src) as t:
            members = t.getmembers()
            budget.add(sum(m.size for m in members if m.isfile()), len(members))
            for m in members:                              # every member is checked before anything is extracted
                if not _safe_name(m.name) or m.isdev() or m.isfifo():
                    raise StoreError(f"refused: the archive has an unsafe entry {m.name!r}")
                if m.issym() and not _safe_link(m.name, m.linkname) or m.islnk() and not _safe_name(m.linkname):
                    raise StoreError(f"refused: the archive has a link pointing outside it ({m.name})")
            if _has_data_filter():
                tick = budget.watch()
                for m in members:                          # one at a time, so Cancel and the time limit can stop it
                    tick()
                    t.extract(m, dest, filter="data")
            else:
                # no safe-extraction filter in this Python: a chain of links (a/l -> .., m -> a/l/..) passes the
                # per-entry checks and would write outside dest while extracting, so refuse any link, and extract
                # member by member with every target resolved first and the setuid/setgid bits dropped
                if any(m.issym() or m.islnk() for m in members):
                    raise StoreError("this archive contains links, and this Python cannot unpack those safely: "
                                     "update Python (3.12 or a recent 3.11) or use the app's built-in Python")
                real = os.path.realpath(dest)
                for m in members:
                    tgt = os.path.realpath(os.path.join(dest, m.name))
                    if tgt != real and not tgt.startswith(real + os.sep):
                        raise StoreError(f"refused: the archive has an unsafe entry {m.name!r}")
                tick = budget.watch()
                for m in members:
                    tick()
                    m.mode &= 0o777
                    t.extract(m, dest)
    elif kind == ".7z":
        tar = _sevenzip_tar()
        if not tar:
            raise StoreError("unpacking .7z needs bsdtar (built into macOS) or tar.exe (built into Windows 10 and 11)")
        rc, listing = _run_watched([tar, "-tf", str(src)], "listing the archive", None, budget)      # watched: Cancel works here too
        if rc:
            raise StoreError(f"listing the archive failed: {listing.strip()[-400:]}")
        names = [n for n in listing.splitlines() if n]
        budget.add(0, len(names))
        bad = [n for n in names if not _safe_name(n)]
        if bad:
            raise StoreError(f"refused: the archive has unsafe paths {bad[:3]}")
        _run_limited([tar, "-xf", str(src), "-C", str(dest)], "unpacking", dest, budget)
        for p in dest.rglob("*"):
            if p.is_symlink() and not _safe_link(str(p.relative_to(dest)), os.readlink(p)):
                raise StoreError(f"refused: the archive has a link pointing outside it ({p.name})")
    elif kind == ".dmg":
        _dmg_copy(src, dest, budget)
    else:
        raise StoreError(f"don't know how to unpack {src.name}")


def _sevenzip_tar():
    """A tar that can read .7z (libarchive's bsdtar) -> its path, or None. macOS ships it as /usr/bin/tar, Windows 10 and
    11 as System32\\tar.exe; a GNU tar (Linux, Git for Windows) cannot read .7z, so on Windows the System32 copy comes
    before whatever `tar` is first on PATH."""
    found = shutil.which("bsdtar")
    if found:
        return found
    if sys.platform == "darwin":
        return "/usr/bin/tar"
    if os.name == "nt":
        sysroot = os.environ.get("SystemRoot") or os.environ.get("windir") or r"C:\Windows"
        builtin = os.path.join(sysroot, "System32", "tar.exe")
        if os.path.isfile(builtin):
            return builtin
        return shutil.which("tar")
    return None


def _check_links(dest):
    """Every link that was unpacked must resolve inside dest. The per-entry checks above are lexical, so a chain of
    links (a/l1 -> .., l2 -> a/l1/..) can still climb out, and a disk image's contents are not checked at all:
    resolve each link for real and refuse the whole download if one points outside."""
    real = os.path.realpath(dest)
    for dirpath, dirs, files in os.walk(dest):                  # links are listed, never followed
        for n in dirs + files:
            p = os.path.join(dirpath, n)
            if os.path.islink(p):
                rp = os.path.realpath(p)
                if rp != real and not rp.startswith(real + os.sep):
                    raise StoreError(f"refused: the download has a link pointing outside it "
                                     f"({os.path.relpath(p, dest)} -> {os.readlink(p)})")


def _run(cmd, what, timeout=900, stdin=subprocess.DEVNULL, nbytes=0):
    """A short command (a listing, a copy without a budget). Its limit is `timeout`; pass one that fits the size."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, stdin=stdin,
                           **tools.no_window_kwargs())
    except subprocess.TimeoutExpired:
        raise _too_slow(what.capitalize(), timeout, nbytes)
    if r.returncode:
        raise StoreError(f"{what} failed: {(r.stderr or r.stdout).strip()[-400:]}")
    return r.stdout


def _run_watched(cmd, what, watch, budget, timeout=None):
    """Run an unpacking or copying command and watch it -> (return code, its output). It is killed when what it writes
    under `watch` (if given) passes the budget, when the deadline passes, when the person cancels, or when it has taken
    longer than `timeout` (default: budget.limit_s(), which grows with the size of the download: see unpack_limit). A
    hostile archive can claim small sizes and still expand without end, so the writing is looked at about once a second;
    a fast unpack can land before the first look, and the check after it is the backstop (with the free-space check
    before the download, which bounds the damage)."""
    limit = timeout if timeout is not None else budget.limit_s()
    start = last_look = _clock()
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as out:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                             **tools.no_window_kwargs())     # tar.exe on Windows: no console window flashes up
        try:
            while p.poll() is None:
                _sleep(0.2)
                budget.check()
                if _clock() - start > limit:
                    raise _too_slow(what.capitalize(), limit, max(budget.archive_bytes, budget.bytes))
                if watch is None and os.fstat(out.fileno()).st_size > MAX_LISTING_BYTES:
                    raise StoreError(f"refused: {what} printed far more than an archive of {MAX_ENTRIES} files can")
                if watch is not None and _clock() - last_look >= 1.0:       # look at what has been written about once a second
                    last_look = _clock()
                    n, c = _tree_size(watch)
                    if n > budget.max_bytes or c > budget.max_entries:
                        raise StoreError("refused: the archive is unpacking to far more than the store allows "
                                         f"(over {_gb(budget.max_bytes)} or {budget.max_entries} files); stopped")
        except BaseException:
            p.kill()
            p.wait()
            raise
        out.seek(0)
        text = out.read(MAX_LISTING_BYTES + 1)                # a fast command can pass the cap before the first look
        if watch is None and len(text) > MAX_LISTING_BYTES:
            raise StoreError(f"refused: {what} printed far more than an archive of {MAX_ENTRIES} files can")
    if watch is not None:
        n, c = _tree_size(watch)                              # a fast unpack ends before the first look
        if n > budget.max_bytes or c > budget.max_entries:
            raise StoreError("refused: the archive unpacked to far more than the store allows "
                             f"(over {_gb(budget.max_bytes)} or {budget.max_entries} files)")
    return p.returncode, text


def _run_limited(cmd, what, watch, budget, timeout=None):
    rc, text = _run_watched(cmd, what, watch, budget, timeout)
    if rc:
        raise StoreError(f"{what} failed: {text.strip()[-400:]}")


def _dmg_copy(src, dest, budget=None):
    if sys.platform != "darwin":
        raise StoreError("disk images (.dmg) can only be opened on a Mac")
    budget = budget or Budget(src.stat().st_size)
    mnt = Path(tempfile.mkdtemp(prefix="hypnomix-store-mnt-"))
    try:
        # read-only, no Finder window, nothing opened; stdin closed so a licence agreement is never accepted for you.
        # Watched like an unpack: the person can cancel, and a big image gets the time its size needs.
        try:
            rc, msg = _run_watched(["hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen", "-mountpoint", str(mnt), str(src)],
                                   "opening the disk image", None, budget, timeout=max(300, budget.limit_s()))
        except BaseException:
            _detach(mnt, force=True)                           # a stopped attach
            raise
        if rc:
            msg = msg.strip()
            if "agreement" in msg.lower() or "license" in msg.lower():
                raise StoreError("this disk image shows a licence agreement first: open it yourself to read and accept it")
            raise StoreError(f"could not open the disk image: {msg[-300:]}")
        try:
            n, c = _tree_size(mnt, budget.watch())             # the image's contents are counted before any copy
            budget.add(n, c)
            for p in mnt.iterdir():
                budget.check()
                if p.name in JUNK or p.is_symlink():          # the "Applications" shortcut and Finder's files
                    continue
                if p.is_dir():
                    _copy_tree(p, dest / p.name, budget)
                elif p.is_file():                             # never a pipe or a device: opening one waits for ever
                    _copy_file(p, dest / p.name, budget)
        finally:
            if not _detach(mnt):
                _detach(mnt, force=True)
    finally:
        try:
            mnt.rmdir()
        except OSError:
            pass


def _detach(mnt, force=False):
    """Detach a mounted disk image -> True when hdiutil said it did. Never raises: this runs while another error is
    already on its way out, and a detach that hangs or cannot start must not replace that error."""
    cmd = ["hdiutil", "detach"] + (["-force"] if force else []) + [str(mnt)]
    try:
        return subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=120).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _copy_file(a, b, budget):
    """Copy one file in pieces, keeping its permissions and dates, so that Cancel, the install's deadline and the time
    limit for its size are looked at while it is copied (a disk image can hold one multi-gigabyte installer)."""
    tick = budget.watch()
    with open(a, "rb") as fin, open(b, "wb") as fout:
        while True:
            tick()
            chunk = fin.read(8 * 1024 * 1024)
            if not chunk:
                break
            fout.write(chunk)
    shutil.copystat(a, b)


def _copy_tree(a, b, budget=None):
    """Copy a bundle or folder, keeping its links as links (never following them). With a budget the copy is watched
    (cancel, deadline, time limit that fits the size); without one it gets the time limit for the size of what it copies."""
    if sys.platform == "darwin" and shutil.which("ditto"):
        if budget is not None:
            _run_limited(["ditto", str(a), str(b)], "copying", b, budget)
        else:
            n = _tree_size(a)[0]
            _run(["ditto", str(a), str(b)], "copying", timeout=unpack_limit(n), nbytes=n)
    else:
        shutil.copytree(a, b, symlinks=True)


def find(top):
    """-> dict(bundles, pkgs, archives, apps) found under top. Links are never followed; bundles not entered."""
    found = {"bundles": [], "pkgs": [], "archives": [], "apps": []}
    for dirpath, dirs, files in os.walk(top):
        keep = []
        for d in sorted(dirs):
            p = Path(dirpath) / d
            ext = p.suffix.lower()
            if d in JUNK or p.is_symlink():
                continue
            if ext in PLUGIN_DIRS:
                found["bundles"].append(p)
            elif ext in (".pkg", ".mpkg"):
                found["pkgs"].append(p)
            elif ext == ".app":
                found["apps"].append(p)
            else:
                keep.append(d)
        dirs[:] = keep
        for f in sorted(files):
            p = Path(dirpath) / f
            if f in JUNK or p.is_symlink():
                continue
            ext = p.suffix.lower()
            if ext in (".pkg", ".mpkg", ".exe", ".msi"):
                found["pkgs"].append(p)
            elif ext in (".vst3", ".clap") or (sys.platform == "win32" and ext == ".dll"):
                found["bundles"].append(p)
            elif archive_kind(f):
                found["archives"].append(p)
    return found


def archs(bundle):
    """The CPU architectures of a bundle's binary (read with lipo, never run) -> e.g. ['x86_64', 'arm64'] or []."""
    if sys.platform != "darwin" or not shutil.which("lipo"):
        return []
    cands = sorted((bundle / "Contents" / "MacOS").glob("*")) if (bundle / "Contents" / "MacOS").is_dir() else []
    cands += sorted(bundle.glob("*.dylib")) + sorted(bundle.glob("*.so"))
    for c in cands:
        if c.is_file() and not c.is_symlink():
            try:
                r = subprocess.run(["lipo", "-archs", str(c)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                                   stdin=subprocess.DEVNULL, timeout=30)
            except (OSError, subprocess.SubprocessError):
                continue
            if r.returncode == 0:
                return r.stdout.split()
    return []


# ---------------------------------------------------------------- install / uninstall
def _work(item_id):
    if not re.match(r"^[a-z0-9][a-z0-9-]*$", str(item_id)):            # an id is a path part here
        raise StoreError(f"{item_id!r} is not a valid item id")
    w = state_dir() / "work" / f"{item_id}-{int(time.time() * 1000)}"
    w.mkdir(parents=True, exist_ok=True)
    return w


def _say(progress, phase, a=0, b=0):
    if progress:
        progress(phase, a, b)


def _sha256_file(path, deadline=None, cancel=None):
    """The sha256 of a file, read a piece at a time: a multi-gigabyte sample pack is never held in memory whole."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while True:
                _stop_check(deadline, cancel)
                chunk = f.read(1 << 20)
                if not chunk:
                    break
                h.update(chunk)
    except OSError as e:
        raise StoreError(f"could not read {Path(path).name}: {e}")
    return h.hexdigest()


def install(item, confirm_overwrite=False, progress=None, archive=None, info=None, open_pkg=None,
            confirm_unverified=False, cancel=None):
    """Install (or update) one catalogue item -> the manifest entry.

    archive/info: an already-downloaded file and its resolve() info (tests; the download is skipped).
    Raises NeedsConfirm when something the store did not install is in the way, and NotVerified when there is no
    sha256 to check the download against (until confirm_unverified is True: the person said so, knowing).
    cancel: a function that returns True to stop (checked while downloading and unpacking)."""
    if item["method"] == "page" or item["source"]["type"] == "page":
        raise StoreError(f"{item['name']} can't be downloaded by the store: open {item['homepage']} and get it there")
    check_item(item)
    if not re.match(r"^[a-z0-9][a-z0-9-]*$", str(item["id"])):
        raise StoreError(f"{item['id']!r} is not a valid item id")
    with _lock:
        info = info or resolve(item, fresh=True)
        if not info.get("sha256") and not confirm_unverified:
            raise NotVerified(item["name"], info.get("url", ""), item["method"] == "pkg")
        deadline = time.monotonic() + INSTALL_DEADLINE_S
        est = info.get("size") or info.get("size_hint") or C.size_bytes(item)
        if archive is None:
            check_space(SPACE_FACTOR * est + SPACE_MARGIN, state_dir())
        work = _work(item["id"])
        try:
            if archive is None:
                fname = info["filename"]
                if not C.safe_part(fname):
                    raise StoreError(f"the download's file name {fname!r} is not a plain file name; refused")
                _say(progress, "download", 0, info.get("size") or 0)
                archive = work / fname
                if os.path.realpath(archive.parent) != os.path.realpath(work):
                    raise StoreError("refused: the download would be written outside the store's work folder")
                sha = download(info["url"], archive, info.get("sha256"), info.get("size"), progress,
                               max_bytes=download_cap(info.get("size"), info.get("size_hint") or C.size_bytes(item)),
                               deadline=deadline, cancel=cancel)
            else:
                archive = Path(archive)
                sha = _sha256_file(archive, deadline, cancel)
                if info.get("sha256") and sha != info["sha256"].lower():
                    raise StoreError("sha256 does not match: nothing was installed")
            _stop_check(deadline, cancel)
            _say(progress, "unpack")
            budget = Budget(archive.stat().st_size, deadline, cancel)
            if item["method"] == "content":
                entry = _install_content(item, archive, work, confirm_overwrite, budget)
            else:
                entry = _install_plugins(item, archive, work, confirm_overwrite, open_pkg, progress, budget)
            entry.update(id=item["id"], name=item["name"], kind=item["kind"], version=info.get("version", ""),
                         url=info.get("url", ""), sha256=sha, sha256_checked=bool(info.get("sha256")),
                         licence=item["licence"], installed=time.strftime("%Y-%m-%d %H:%M"))
            m = manifest()
            taken = set(entry.get("paths", []))
            for oid, oe in m["items"].items():          # a confirmed replace took these from another item: it no
                if oid != item["id"] and taken & set(oe.get("paths", [])):   # longer owns them (else its uninstall
                    oe["paths"] = [p for p in oe["paths"] if p not in taken]  # would delete this item's copy)
            m["items"][item["id"]] = entry
            _save_manifest(m)
            _say(progress, "done")
            return entry
        finally:
            shutil.rmtree(work, ignore_errors=True)


def _unpack_all(archive, work, want, budget=None):
    """Unpack, then unpack archives found inside (two levels deep) until want(found) is satisfied. One budget
    covers the whole download, nested archives included."""
    budget = budget or Budget(Path(archive).stat().st_size)
    top = unpack(archive, work / "unpacked", budget)
    dirs, done = [top], set()

    def scan():
        f = {"bundles": [], "pkgs": [], "archives": [], "apps": []}
        for d in dirs:
            for k, v in find(d).items():
                f[k] += v
        f["archives"] = [a for a in f["archives"] if a not in done]
        return f

    found = scan()
    for _ in range(2):
        if want(found) or not found["archives"]:
            break
        for a in found["archives"]:
            d = work / f"nested{len(dirs)}"
            unpack(a, d, budget)
            dirs.append(d)
            done.add(a)
        found = scan()
    return top, found


def _conflicts(item_id, targets, m):
    return [t for t in targets if (t.exists() or t.is_symlink()) and owner_of(t, m) != item_id]


def _place(pairs, item_id, confirm_overwrite):
    """Copy each (source, target) into place. The item's own old copies are replaced; anything else in the way
    needs confirm_overwrite and is moved to the store's trash folder. All or nothing."""
    m = manifest()
    clash = _conflicts(item_id, [t for _, t in pairs], m)
    if clash and not confirm_overwrite:
        raise NeedsConfirm(clash)
    need = sum(_tree_size(src)[0] if src.is_dir() else src.stat().st_size for src, _ in pairs)
    check_space(need + SPACE_MARGIN // 2, *{t.parent for _, t in pairs})
    stamp = time.strftime("%Y%m%d-%H%M%S")
    trash, n = state_dir() / "trash" / stamp, 1
    while trash.exists():                                        # two replaces within one second never share a folder
        n += 1                                                   # (a move onto an existing folder lands INSIDE it)
        trash = state_dir() / "trash" / f"{stamp}-{n}"
    done, moved, tmp = [], [], None
    for folder in {t.parent for _, t in pairs}:
        _sweep(folder)
    try:
        for src, tgt in pairs:
            tgt.parent.mkdir(parents=True, exist_ok=True)
            tmp = tgt.with_name(".hypnomix-new-" + tgt.name)
            _discard(tmp)
            _copy_tree(src, tmp) if src.is_dir() else shutil.copy2(src, tmp)
            if tgt.exists() or tgt.is_symlink():
                trash.mkdir(parents=True, exist_ok=True)
                old = trash / f"{len(moved)}-{tgt.name}"
                shutil.move(str(tgt), str(old))
                moved.append((old, tgt))
            os.replace(tmp, tgt)
            tmp = None
            done.append(tgt)
    except BaseException as first:                               # Ctrl-C included: all or nothing
        if tmp is not None:                                      # a half-made copy is never left in a plug-in folder,
            _discard(tmp)                                        # where a host would list it as a (broken) plug-in
        for t in done:
            _discard(t)
        stuck = []
        for old, tgt in moved:
            try:
                if not (tgt.exists() or tgt.is_symlink()):
                    shutil.move(str(old), str(tgt))
            except OSError:
                stuck.append(str(old))
        if stuck and isinstance(first, Exception):               # say where the old copies are, and why it failed
            raise StoreError(f"the install failed ({first}), and the copies it had moved aside could not be put back: "
                             "they are safe in " + ", ".join(stuck)) from first
        if isinstance(first, OSError):                           # a full disk, a file in use, a folder that is not yours
            raise StoreError(f"could not copy into {pairs[len(done)][1].parent if len(done) < len(pairs) else 'place'}: "
                             f"{first}. Nothing was installed.") from first
        raise
    # the item's own old copies are not kept; anything else that was in the way stays in the trash folder
    for old, tgt in moved:
        if owner_of(tgt, m) == item_id:
            _discard(old)
    kept = [str(old) for old, tgt in moved if old.exists()]
    old_paths = set(m["items"].get(item_id, {}).get("paths", []))
    for p in old_paths - {str(t) for t in done}:                 # an update dropped a bundle: remove the old one
        _remove(Path(p))
    return [str(t) for t in done], kept


def _sweep(folder):
    """A copy a killed install left half made in a plug-in folder: only the store's own name for it, and only when it has
    lain there for more than a day (another install may be running now)."""
    try:
        old = [p for p in Path(folder).glob(".hypnomix-new-*") if atomic.settled(p)]
    except OSError:
        return
    for p in old:
        _discard(p)


def _writable_then(func, path, _exc):
    """shutil.rmtree's error hook: Windows refuses to delete a read-only file, so clear that and try once more."""
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        func(path)
    except OSError:
        pass


def _rmtree(p):
    """Remove a folder, read-only files included -> True when it is gone."""
    if sys.version_info >= (3, 12):                        # onexc is 3.12+, and onerror warns from there on
        shutil.rmtree(p, onexc=_writable_then)
    else:
        shutil.rmtree(p, onerror=_writable_then)
    return not os.path.lexists(p)


def _discard(p):
    """Remove a file, link or folder the store itself just made, if it is there. Never raises: it tidies up after
    something else, and must not replace that something's error."""
    p = Path(p)
    try:
        if p.is_symlink() or p.is_file():
            try:
                p.unlink()
            except PermissionError:                        # read-only on Windows
                os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
                p.unlink()
        elif p.is_dir():
            _rmtree(p)
    except OSError:
        pass


PKG_EXT = (".pkg", ".mpkg", ".exe", ".msi")
PKG_NOTE = ("The publisher ships this as an installer package, so HypnoMix does not install it: "
            "{opened} An installer package puts files outside your home folder and asks for your password: read it first. "
            "Remove it later with the publisher's instructions.")


def _is_bare_pkg(path):
    return Path(path).name.lower().endswith(PKG_EXT)


def _starts_like_pkg(path):
    p = Path(path)
    ext = p.suffix.lower()
    with open(p, "rb") as f:
        hdr = f.read(8)
    if ext == ".exe":
        return hdr[:2] == b"MZ"
    if ext == ".msi":
        return hdr[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    return hdr[:4] == b"xar!"


def _is_sfx_zip_exe(path):
    """True if a Windows .exe download is a self-extracting ZIP archive that can be safely extracted without running it."""
    p = Path(path)
    return p.suffix.lower() == ".exe" and p.is_file() and zipfile.is_zipfile(p)


def _keep_installer(item, pkg, open_pkg, work=None):
    """Keep an installer package in the store's installers folder, marked as downloaded from the internet (so that macOS
    checks it), and offer it to the person in Apple's Installer (or Explorer on Windows). It is NEVER run here."""
    pkg = Path(pkg)
    if pkg.is_file() and not _starts_like_pkg(pkg):
        raise StoreError(f"{pkg.name} is named like an installer package but is not one (it does not start the way an "
                         "installer package does), so it was refused and nothing was kept")
    keep = state_dir() / "installers" / item["id"] / pkg.name
    _discard(keep)
    keep.parent.mkdir(parents=True, exist_ok=True)
    if pkg.is_dir():
        _copy_tree(pkg, keep)
    elif work is not None and os.path.realpath(pkg).startswith(os.path.realpath(work) + os.sep):
        shutil.move(str(pkg), str(keep))
    else:
        shutil.copy2(pkg, keep)
    quarantined = _quarantine(keep)
    if sys.platform == "darwin":
        if not quarantined:                                  # never hand macOS a file it has not been told came from the internet
            opened = False
            how = ("it could not be marked as downloaded from the internet (so macOS would not check it), and it was NOT "
                   "opened: use Show installer to try again, or open it yourself once you have read about it.")
        else:
            opened = _open_pkg(keep) if open_pkg is None else open_pkg(keep)
            how = ("it is open in Apple's Installer for you to read and run." if opened else
                   "open the installer yourself (Show installer) to read and run it.")
    else:
        opened = open_pkg(keep) if open_pkg is not None else False
        how = (f"saved at {keep} — open and run the installer yourself after reviewing it.")
    return {"method": "pkg", "paths": [], "installer": str(keep), "opened": bool(opened), "quarantined": quarantined,
            "note": PKG_NOTE.format(opened=how)}


def _install_plugins(item, archive, work, confirm_overwrite, open_pkg, progress, budget=None):
    if _is_sfx_zip_exe(archive):
        # Safe ZIP extraction of self-extracting .exe without executing the binary
        budget = budget or Budget(Path(archive).stat().st_size)
        sfx_dest = work / "unpacked"
        sfx_dest.mkdir(parents=True, exist_ok=True)
        try:
            with zipfile.ZipFile(archive) as z:
                infos = z.infolist()
                budget.add(sum(i.file_size for i in infos), len(infos))
                for i in infos:
                    if not _safe_name(i.filename):
                        raise StoreError(f"refused: the archive has an unsafe path {i.filename!r}")
                _extract_zip(z, infos, sfx_dest, budget)
        except _UNPACK_ERRORS as e:                        # cut off, encrypted, or packed in a way this Python cannot read
            raise StoreError(f"could not unpack {Path(archive).name}: {e}")
        _check_links(sfx_dest)
        found = find(sfx_dest)
        if found["bundles"]:
            pairs, seen = [], set()
            for b in found["bundles"]:
                t = target_for_bundle(b)
                if t not in seen:
                    seen.add(t)
                    pairs.append((b, t))
            _say(progress, "install", 0, len(pairs))
            paths, kept = _place(pairs, item["id"], confirm_overwrite)
            return {"method": "bundles", "paths": paths, "replaced_kept_in": kept,
                    "formats": sorted({FORMAT_OF[Path(p).suffix.lower()] for p in paths}),
                    "archs": {Path(p).name: archs(Path(p)) for p in paths}}
        return _keep_installer(item, archive, open_pkg, work)
    if _is_bare_pkg(archive):                          # the download IS the installer package (nothing to unpack)
        _say(progress, "install", 0, 1)
        return _keep_installer(item, archive, open_pkg, work)
    top, found = _unpack_all(archive, work, lambda f: bool(f["bundles"]), budget)
    if found["bundles"]:
        pairs, seen = [], set()
        for b in found["bundles"]:
            t = target_for_bundle(b)
            if t not in seen:
                seen.add(t)
                pairs.append((b, t))
        _say(progress, "install", 0, len(pairs))
        paths, kept = _place(pairs, item["id"], confirm_overwrite)
        return {"method": "bundles", "paths": paths, "replaced_kept_in": kept,
                "formats": sorted({FORMAT_OF[Path(p).suffix.lower()] for p in paths}),
                "archs": {Path(p).name: archs(Path(p)) for p in paths}}
    if found["pkgs"]:
        return _keep_installer(item, found["pkgs"][0], open_pkg)
    raise StoreError("found no plug-in (.vst3, .component, .clap, .lv2) or installer in the download"
                     + (f"; it has an app ({found['apps'][0].name}) instead" if found["apps"] else ""))


def _quarantine(p):
    """Mark a kept installer as downloaded from the internet (the flag Safari and Chrome set), so that macOS checks it
    (Gatekeeper) when it is opened. Only ever adds the flag. -> True when it was set."""
    if sys.platform != "darwin" or not shutil.which("xattr"):
        return False
    flag = "0081;%x;hypnomix;" % int(time.time())
    try:
        return subprocess.run(["xattr", "-r", "-w", "com.apple.quarantine", flag, str(p)], capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=120).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _is_quarantined(p):
    """True when the file carries the "downloaded from the internet" flag."""
    if sys.platform != "darwin" or not shutil.which("xattr"):
        return False
    try:
        return subprocess.run(["xattr", "-p", "com.apple.quarantine", str(p)], capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _open_pkg(pkg):
    """Show the installer package to the person in Apple's Installer (they read and run it). Never `installer`."""
    if os.environ.get("HYPNOMIX_STORE_NO_OPEN") or sys.platform != "darwin":
        return False
    if not _is_quarantined(pkg) and not _quarantine(pkg):      # an unmarked package is not handed to the Installer
        return False
    try:
        return subprocess.run(["open", "-b", "com.apple.installer", str(pkg)], capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=60).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _install_content(item, archive, work, confirm_overwrite, budget=None):
    top, found = _unpack_all(archive, work, lambda f: True, budget)
    kids = [p for p in top.iterdir() if p.name not in JUNK]
    src = kids[0] if len(kids) == 1 and kids[0].is_dir() else top
    tgt = target_for_content(item)
    paths, kept = _place([(src, tgt)], item["id"], confirm_overwrite)
    sfz = sorted(str(p.relative_to(tgt)) for p in tgt.rglob("*.sfz"))
    return {"method": "content", "paths": paths, "replaced_kept_in": kept, "sfz": sfz[:200], "sfz_count": len(sfz)}


def _remove(p):
    p = Path(os.path.abspath(str(p)))
    if not _inside_targets(p):
        raise StoreError(f"refused to remove {p}: it is not something the store installs, or it is outside the store's folders")
    try:
        if p.is_symlink() or p.is_file():
            try:
                p.unlink()
            except PermissionError:                        # a read-only file on Windows: clear that and try once more
                os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
                p.unlink()
        elif p.is_dir() and not _rmtree(p):
            raise OSError("some files could not be deleted")
    except OSError as e:                                   # in use by a DAW that has it loaded, or not yours to delete
        raise StoreError(f"could not remove {p}: {e}. Close any music program that is using it and try again.")


def uninstall(item_id):
    """Remove exactly what the manifest says this item installed -> the paths removed."""
    with _lock:
        m = manifest()
        e = m["items"].get(item_id)
        if not e:
            raise StoreError(f"{item_id} was not installed by the store")
        todo = [Path(p) for p in e.get("paths", [])] + ([Path(e["installer"])] if e.get("installer") else [])
        for p in todo:                                       # every path is checked before the first one is removed
            if (p.exists() or p.is_symlink()) and not _inside_targets(p):
                raise StoreError(f"refused to remove {p}: it is not something the store installs, or it is outside the "
                                 "store's folders. Nothing was removed.")
        gone = []
        try:
            for p in todo:
                if p.exists() or p.is_symlink():
                    _remove(p)
                    if str(p) in e.get("paths", []):
                        gone.append(str(p))
        except StoreError:                                   # one could not be removed (a DAW has it loaded): the manifest
            if gone:                                         # keeps the item and forgets only what is really gone, so
                e["paths"] = [x for x in e.get("paths", []) if x not in gone]   # status stays true and a second try works
                _save_manifest(m)
            raise
        del m["items"][item_id]
        _save_manifest(m)
        return gone


def status(items=None):
    """Installed state for every catalogue item (no network)."""
    m = manifest()
    out = {}
    for it in items or C.items():
        e = m["items"].get(it["id"])
        if not e:
            out[it["id"]] = {"installed": False}
            continue
        missing = [p for p in e.get("paths", []) if not Path(p).exists()]
        out[it["id"]] = {"installed": True, "version": e.get("version"), "method": e.get("method"), "paths": e.get("paths", []),
                         "missing": missing, "installer": e.get("installer"),
                         "installer_missing": bool(e.get("installer")) and not Path(e["installer"]).exists(),
                         "verified": bool(e.get("sha256_checked")), "archs": e.get("archs", {}),
                         "when": e.get("installed"), "note": e.get("note", ""), "sfz_count": e.get("sfz_count")}
    return out


def check_update(item):
    """-> dict(installed, latest, update) for an installed item (asks GitHub; url items compare the catalogue)."""
    e = manifest()["items"].get(item["id"])
    info = resolve(item)
    latest = info.get("version", "")
    return {"installed": e and e.get("version"), "latest": latest, "update": bool(e and latest and latest != e.get("version"))}
