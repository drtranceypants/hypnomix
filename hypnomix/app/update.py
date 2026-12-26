"""Updates: tell people when a new HypnoMix is out, and install it with one click.

Check   at most once a day (and on demand), ask GitHub for the latest release; cached in ~/.hypnomix/update.json
Get     download this computer's installer from the release into ~/.hypnomix/updates/, after checking the publisher's
        Ed25519 signature (SHA256SUMS.txt.sig) over SHA256SUMS.txt and then the installer's SHA-256 against that list;
        an unsigned, bad-signature or mismatched update is refused and any download is deleted
Install Mac: a helper quits the app, swaps the new Hypnomix.app in place of this one and reopens it.
        Windows: a helper runs the new setup silently over this install (settings and songs are untouched) and
        starts HypnoMix again. The page reloads itself when the new version answers.

What the check protects against, and what it does not
  It protects against a damaged or half-finished download, against a file on GitHub's download servers (the CDN)
  being swapped for a different one, and against a hijacked GitHub release or token publishing an installer the
  publisher never signed: the release's SHA256SUMS.txt
  must carry a valid Ed25519 signature (SHA256SUMS.txt.sig) from the publisher's private key, checked against the
  public key shipped in this app. The installer's SHA-256 must match that signed SHA256SUMS.txt, it is checked
  again just before the installer runs, and the helper checks it a third time before the Mac image is opened. It also
  refuses release names, file names and download addresses that are not what the real project publishes (a plain
  version number as the release name; https, on github.com, in that same release's own download folder under
  /drtranceypants/hypnomix/releases/download/; redirects staying on GitHub's own hosts). On a Mac the helper also
  checks that the new app says it is the version the release claimed, so an older app can't be installed under a
  newer release name.
  It does NOT protect against someone who holds the publisher's offline signing key itself, or against a build
  compromised before SHA256SUMS.txt is signed. The signed list names no version, so someone who controls the GitHub
  release could re-upload an older release's installer, list and signature together under a newer release name: on
  a Mac the version check above refuses it; on Windows the app refuses an offered version that is not newer than the
  running one, and the helper compares the version the setup states (when it states one) with the release's. On a Mac the helper also runs "codesign --verify" on the new
  app, which only shows the bundle is whole and unmodified since it was signed (ad hoc or not): it does not show who
  made it. If you want to inspect changes before updating, update from source with git pull.

Two installers per platform (asset_name()): HypnoMix (with the HypnoDAW engine bundled inside) updates to
HypnoMix-<platform>, while HypnoMix Standalone (no bundled engine, for Live/REAPER/other DAWs) updates to
HypnoMix-Standalone-<platform>. A release that does not carry this computer's matching installer is reported plainly
(no_download) and nothing is offered. Install and restart is refused (HTTP 409) while the DAW session has unsaved
changes (daw.dirty()), and the Mac helper waits for the app, the server and the engine to be gone, well past the
engine's own stop time, before it swaps the app.

Only the installed app (the Mac .dmg or the Windows setup) updates itself. A source checkout is told about the new
version and how to update (git pull). Nothing is downloaded or installed without a click; the daily check can be
switched off.

  python -m hypnomix.app.update check            what the app would say
  python -m hypnomix.app.update install FILE     install a downloaded installer now (used by the Windows CI test)
"""
import hashlib, json, os, platform, re, shlex, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
from pathlib import Path
from urllib.parse import unquote, urlsplit

from hypnomix.app import _ed25519
from hypnomix.core import paths

REPO = "drtranceypants/hypnomix"
API = os.environ.get("HYPNOMIX_UPDATE_URL") or f"https://api.github.com/repos/{REPO}/releases/latest"
STATE = paths.HOME / "update.json"       # the same home as the rest of HypnoMix: HYPNOMIX_HOME moves these (default ~/.hypnomix)
DIR = paths.HOME / "updates"
TAG = re.compile(r"v?[0-9]{1,6}(?:\.[0-9]{1,6}){0,3}", re.ASCII)  # a release name must be a plain version: ASCII digits and dots only
ASSETS = {
    "Hypnomix-windows-setup.exe",
    "Hypnomix-mac-arm64.dmg",
    "Hypnomix-mac-intel.dmg",
    "Hypnomix-Standalone-windows-setup.exe",
    "Hypnomix-Standalone-mac-arm64.dmg",
    "Hypnomix-Standalone-mac-intel.dmg",
    "SHA256SUMS.txt",
    "SHA256SUMS.txt.sig",
}
# Placeholder Ed25519 publisher public key (32 bytes, hex). Replace with the real publisher public key
# before cutting a release; check_release_key() and `tools/sign_sums.py --check-release-key` fail while
# this placeholder is in place.
PUBLISHER_KEY_PLACEHOLDER = "00" * 32
PUBLISHER_PUBLIC_KEY = "e37d3e01a0eb966b91c631f5d7c5812b6060290cdcda13248eeddfc5ed823256"
RELEASES = f"/{REPO}/releases/"
DAY = 24 * 3600
LOCK = threading.Lock()
STATE_LOCK = threading.RLock()            # every read-change-write of update.json: the hourly check, a click, the plug-ins
JOB = {"status": "idle", "got": 0, "size": 0, "file": "", "error": ""}


# ---------------------------------------------------------------- what is installed
def current():
    # In a source checkout the pyproject.toml beside the package is the truth: an editable install's metadata keeps
    # the version it was installed at, and goes stale after every `git pull`. An installed app has no pyproject there.
    try:
        f = Path(__file__).resolve().parents[2] / "pyproject.toml"
        m = re.search(r'^version = "([^"]+)"', f.read_text(encoding="utf-8"), re.M) if f.exists() else None
        if m and re.search(r'^name = "hypnomix"', f.read_text(encoding="utf-8"), re.M):
            return m.group(1)
    except OSError:
        pass
    try:
        from importlib.metadata import version
        return version("hypnomix")
    except Exception:
        return "0"


def vkey(v):
    """A version as numbers to compare. Trailing zeros are dropped, so "2.1", "2.1.0" and "v2.1.0.0" are the same
    version: a release tagged v2.1.0 is never offered (and installed over and over) to an app that says 2.1."""
    k = list(int(x) for x in re.findall(r"[0-9]+", str(v).lstrip("v")))[:4]
    while k and k[-1] == 0:
        k.pop()
    return tuple(k)


def kind():
    """'mac' or 'windows' for the installed app, '' for a source checkout (no one-click)."""
    exe = Path(sys.executable).resolve()
    if sys.platform == "darwin" and "Hypnomix.app" in exe.parts:
        return "mac"
    if sys.platform == "win32" and exe.parent.name.lower() == "python" and (exe.parent.parent / "launcher.pyw").exists():
        return "windows"
    return ""


def bundled_engine():
    """True when this installed app carries the HypnoDAW engine inside its bundle or install folder."""
    k = kind()
    if not k:
        return False
    try:
        root = app_root()
    except StopIteration:
        return False
    if k == "mac":
        return (root / "Contents" / "Resources" / "engine" / "bin" / "hypnomix-engine").is_file()
    if k == "windows":
        return (root / "engine" / "bin" / "hypnomix-engine.exe").is_file()
    return False


def asset_name():
    k = kind()
    if not k:
        return ""
    prefix = "Hypnomix" if bundled_engine() else "Hypnomix-Standalone"
    if k == "windows":
        return f"{prefix}-windows-setup.exe"
    if k == "mac":
        return f"{prefix}-mac-arm64.dmg" if platform.machine() in ("arm64", "aarch64") else f"{prefix}-mac-intel.dmg"
    return ""


def app_root():
    exe = Path(sys.executable).resolve()
    if kind() == "mac":
        return next(p for p in exe.parents if p.suffix == ".app")
    return exe.parent.parent                                     # Windows: the install folder


# ---------------------------------------------------------------- the check
def load():
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _assets(s):
    """The cached asset table, only if it has the right shape (the file is just a cache and can be edited by hand)."""
    a = s.get("assets")
    return {k: v for k, v in a.items() if isinstance(k, str) and isinstance(v, dict)} if isinstance(a, dict) else {}


def save(d):
    """Whole or not at all (a temporary file swapped in), so a crash or a second writer never leaves a cut-off file
    that would read as "no settings": mode 0600, in the 0700 HypnoMix folder."""
    from hypnomix.core import atomic
    with STATE_LOCK:
        paths.private_dir(STATE.parent)
        atomic.keep_damaged(STATE)
        atomic.write_text(STATE, json.dumps(d, indent=1), backup=False)
        try:
            os.chmod(STATE, 0o600)
        except OSError:
            pass


def change(fn):
    """Read update.json, let fn change it, and write it back, as one step: a click on Later or a settings change is
    never lost to a check that was asking GitHub at the same moment. -> the state as written."""
    with STATE_LOCK:
        s = load()
        fn(s)
        save(s)
        return s


def _checked(s):
    """When the last check was, as a number: 0 for a value that is not one (an edited file), or one in the future
    (the clock was wrong that day), so the daily check can never switch itself off."""
    try:
        t = float(s.get("checked") or 0)
    except (TypeError, ValueError):
        return 0.0
    return t if 0 <= t <= time.time() else 0.0


# ---------------------------------------------------------------- which addresses are trusted
def _local(u):
    """A local feed for tests: only when HYPNOMIX_UPDATE_URL is set, and only this computer."""
    return bool(os.environ.get("HYPNOMIX_UPDATE_URL")) and u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost")


def _gh_host(h):
    return h in ("github.com", "api.github.com") or h.endswith(".githubusercontent.com")


def _https(u):
    return u.scheme == "https" and not u.username and not u.password and u.port in (None, 443)


def _release_path(path):
    """True if the path stays under /<repo>/releases/ however it is spelled: %-encoded dots and slashes are decoded
    (until nothing changes) before the folder test, and any '.' or '..' part, backslash or ';' refuses it."""
    for _ in range(5):
        d = unquote(path)
        if d == path:
            break
        path = d
    else:
        return False
    return (path.lower().startswith(RELEASES) and "\\" not in path and ";" not in path
            and not any(part in (".", "..") for part in path.split("/")))


def check_url(url, role):
    """Refuse an address that isn't the real project's. role: 'api' (the release list), 'asset' (a file in a release),
    'hop' (where a redirect ended up). Raises RuntimeError with a plain message."""
    u = urlsplit(str(url))
    if _local(u):
        return u
    if not _https(u):
        raise RuntimeError("the update address isn't a secure github.com address, so it was ignored")
    host = (u.hostname or "").lower()
    ok = _gh_host(host) if role in ("api", "hop") else host == "github.com" and _release_path(u.path)
    if not ok:
        raise RuntimeError("the update address isn't the HypnoMix project's release on github.com, so it was ignored")
    return u


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Every redirect is checked before it is followed: https only, and only GitHub's own hosts."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl, "hop")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener():
    """http and https only (no file:, ftp: or data:), with the redirect check above. The system's proxy settings are
    used as before, so a computer that must go through a proxy still works; the address checks run on every hop."""
    o = urllib.request.OpenerDirector()
    for h in (urllib.request.ProxyHandler(), urllib.request.HTTPHandler(), urllib.request.HTTPSHandler(), urllib.request.HTTPDefaultErrorHandler(),
              urllib.request.HTTPErrorProcessor(), _Redirects(), urllib.request.UnknownHandler()):
        o.add_handler(h)
    return o


def _open(url, role, headers, timeout):
    check_url(url, role)
    r = _opener().open(urllib.request.Request(url, headers=headers), timeout=timeout)
    check_url(r.geturl(), "hop")
    return r


GET_MAX = 8 << 20                       # bytes: a release's details or its checksum list is a few KB


def _get(url, timeout=20, role="api"):
    """A small answer (the release's details, the checksum list and its signature), at most GET_MAX bytes: an address
    that sends without end never fills the app's memory."""
    with _open(url, role, {"Accept": "application/vnd.github+json", "User-Agent": "hypnomix-app"}, timeout) as r:
        b = r.read(GET_MAX + 1)
    if len(b) > GET_MAX:
        raise RuntimeError("the answer from GitHub was far larger than expected, so it was ignored")
    return b


def good_tag(t):
    return bool(t) and isinstance(t, str) and TAG.fullmatch(t) is not None


def _num(tag):
    return tag[1:] if str(tag).startswith("v") else str(tag)


def _clean_assets(rel):
    """Only the installers and checksum file this app knows by name, at addresses that pass check_url and that sit in
    this release's own download folder: .../releases/download/<tag_name>/<name>. A release can't point at another
    version's files (an older installer under a newer name). The tag is rel['tag_name'], already a plain version."""
    out, tag = {}, rel.get("tag_name", "")
    for a in rel.get("assets") or []:
        try:
            name = a["name"]
            if name != os.path.basename(name) or name not in ASSETS:
                continue
            u = check_url(a["browser_download_url"], "asset")
            if not _local(u):
                parts = u.path.split("/")                       # ['', owner, repo, 'releases', 'download', tag, name]
                if "%" in u.path or len(parts) != 7 or parts[4] != "download" or parts[6] != name or \
                        not good_tag(tag) or _num(parts[5]) != _num(tag):
                    continue
            out[name] = dict(url=a["browser_download_url"], size=int(a.get("size", 0) or 0))
        except (KeyError, TypeError, ValueError, RuntimeError, AttributeError):
            continue
    return out


def check(force=False):
    s = load()
    if not force and (not s.get("auto", True) or time.time() - _checked(s) < DAY):
        return view()
    # GitHub is asked first, with nothing held; what it said is then put into the state as it is NOW, so a click
    # made while the request was on its way (Later, the daily check switched off) is kept.
    new = {}
    try:
        rel = json.loads(_get(API))
        tag = rel.get("tag_name", "")
        if not good_tag(tag) or rel.get("draft") or rel.get("prerelease"):
            new.update(error="the newest release has a name HypnoMix doesn't recognise, so it was ignored",
                       latest="", assets={})
        else:
            try:
                page = str(check_url(rel.get("html_url", ""), "asset").geturl()) if rel.get("html_url") else ""
            except RuntimeError:
                page = ""                                       # shown as a link: only ever a real release page
            new.update(error="", latest=tag.lstrip("v"), page=page,
                       notes=(rel.get("body") or "").split("\n## Security scan")[0].strip()[:4000],
                       published=rel.get("published_at", ""), assets=_clean_assets(rel))
    except Exception as e:
        new = dict(error=f"couldn't reach GitHub ({type(e).__name__})")

    def put(s):
        if force:
            s.pop("skip", None)                                 # asked by hand: show it again even after "Later"
        s.update(new, checked=time.time())
    change(put)
    return view()


def view():
    s = load()
    cur, latest = current(), s.get("latest", "")
    if not good_tag(latest):                                    # an old or edited state file: ignore it
        latest = ""
    newer = bool(latest) and vkey(latest) > vkey(cur)
    name = asset_name()
    a = _assets(s).get(name) if name else None
    try:                                                        # the link is shown on the page: only a real release page
        page = str(check_url(s["page"], "asset").geturl()) if s.get("page") else ""
    except (RuntimeError, ValueError, TypeError, KeyError):
        page = ""
    size = a.get("size", 0) if a else 0
    # an installed app on a release that carries no installer for this computer: said plainly, and nothing is offered
    no_download = bool(newer and name and not a)
    return dict(current=cur, latest=latest, newer=newer, skipped=s.get("skip") == latest, auto=bool(s.get("auto", True)),
                kind=kind(), no_download=no_download,
                one_click=bool(newer and a), size=size if isinstance(size, int) else 0, page=page,
                notes=str(s.get("notes", "")), published=str(s.get("published", "")), checked=_checked(s),
                plugins_after=bool(s.get("plugins_after")), plugins_result=s.get("plugins_result"),
                error=str(s.get("error", "")), job=dict(JOB))


def settings(body):
    def put(s):
        if "auto" in body:
            s["auto"] = bool(body["auto"])
        if body.get("skip"):
            s["skip"] = s.get("latest", "")
            s.pop("plugins_after", None)
        if body.get("plugins_after"):                           # "Update app and plug-ins": the new version does the rest
            s["plugins_after"] = s.get("latest", "")
        if body.get("seen_result"):
            s.pop("plugins_result", None)
    change(put)
    return view()


def prune():
    """Installers already installed (this version or older) are deleted: they are 150-250 MB each."""
    cur = vkey(current())
    for f in DIR.glob("*-Hypnomix-*"):
        if vkey(f.name.split("-Hypnomix-")[0]) <= cur:
            try:
                f.unlink(missing_ok=True)
            except OSError:                                     # one file that is held open never keeps the others
                pass


def apply_pending():
    """The first start of a new version after "Update app and plug-ins": update the installed plug-ins too."""
    want = load().get("plugins_after")
    if not good_tag(want) or vkey(current()) < vkey(want):      # not asked for, or the new version isn't installed yet
        return None
    from hypnomix.app import plugin_updates as PU
    res = PU.update_all()

    def put(s):
        s.pop("plugins_after", None)
        s["plugins_result"] = {k: res[k] for k in ("updated", "failed", "restart")}
    change(put)
    return res


RECHECK_S = 3600                          # an app left open looks again hourly; check() still asks GitHub once a day at most


def check_in_background():
    """At app start: remove installed installers, finish "Update app and plug-ins", then a quiet daily check, repeated
    while the app stays open, that never slows the page down."""
    def run():
        paths.tighten_home()
        try:
            prune()
        except OSError:
            pass
        try:
            apply_pending()
        except Exception as e:
            print(f"hypnomix: couldn't update the plug-ins: {e}")
        while True:
            try:
                check(False)
            except Exception as e:
                print(f"hypnomix: couldn't check for updates: {e}")
            time.sleep(RECHECK_S)
    threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------- download and verify
def check_release_key(pubkey_hex=None):
    """Refuse to ship a release while PUBLISHER_PUBLIC_KEY is still the placeholder or not a 32-byte hex key."""
    key = PUBLISHER_PUBLIC_KEY if pubkey_hex is None else pubkey_hex
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", key):
        raise RuntimeError("PUBLISHER_PUBLIC_KEY must be a 64-character hex Ed25519 public key")
    if key.lower() == PUBLISHER_KEY_PLACEHOLDER:
        raise RuntimeError("PUBLISHER_PUBLIC_KEY is still the placeholder; replace it with the real publisher key before releasing")
    return bytes.fromhex(key)


def _decode_signature(sig_bytes):
    """Accept a 64-byte raw Ed25519 signature or a 128-character hex text file (optional trailing whitespace)."""
    if len(sig_bytes) == 64:
        return sig_bytes
    try:
        text = sig_bytes.decode("ascii").strip()
    except UnicodeDecodeError:
        return b""
    return bytes.fromhex(text) if re.fullmatch(r"[0-9a-fA-F]{128}", text) else b""


def verify_sums_signature(sums_bytes, sig_bytes, pubkey_hex=None):
    """Return True iff sig_bytes is a valid Ed25519 signature over sums_bytes under the publisher public key."""
    key = PUBLISHER_PUBLIC_KEY if pubkey_hex is None else pubkey_hex
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", key):
        return False
    if key.lower() == PUBLISHER_KEY_PLACEHOLDER:
        return False
    sig = _decode_signature(sig_bytes)
    if len(sig) != 64:
        return False
    return _ed25519.verify(bytes.fromhex(key), sums_bytes, sig)


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


DOWNLOAD_MAX = 2 << 30                  # bytes: no installer is near 2 GB; a download past that is stopped


def _download():
    s, name = load(), asset_name()
    part = None
    try:
        latest = s.get("latest", "")
        if not good_tag(latest) or name not in ASSETS or name != os.path.basename(name):
            raise RuntimeError("the release isn't one HypnoMix recognises, so nothing was downloaded")
        if vkey(latest) <= vkey(current()):
            raise RuntimeError("that isn't a newer version than the one you have, so nothing was downloaded")
        have = _assets(s)                                       # checked again here: the state file is only a cache
        ok = _clean_assets({"tag_name": latest, "assets": [dict(name=n, browser_download_url=v.get("url"), size=v.get("size", 0))
                                                           for n, v in have.items() if n in (name, "SHA256SUMS.txt", "SHA256SUMS.txt.sig")]})
        dest, part = DIR / f"{latest}-{name}", DIR / f"{latest}-{name}.part"
        if name not in ok or "SHA256SUMS.txt" not in ok:
            raise RuntimeError("the release has no installer or checksum list at a trusted address")
        if "SHA256SUMS.txt.sig" not in ok:
            dest.unlink(missing_ok=True)
            part.unlink(missing_ok=True)
            raise RuntimeError("the release's checksum list is unsigned, so the update was refused and any download was deleted")
        a = ok[name]
        sums_bytes = _get(ok["SHA256SUMS.txt"]["url"], 60, "asset")
        sig_bytes = _get(ok["SHA256SUMS.txt.sig"]["url"], 60, "asset")
        if not verify_sums_signature(sums_bytes, sig_bytes):
            dest.unlink(missing_ok=True)
            part.unlink(missing_ok=True)
            raise RuntimeError("the release's checksum list failed the publisher signature check, so the update was refused and any download was deleted")
        sums = sums_bytes.decode("utf-8", "replace")
        want = next((ln.split()[0] for ln in sums.splitlines() if ln.split()[-1:] == [name]), "")
        if not re.fullmatch(r"[0-9a-f]{64}", want):
            raise RuntimeError("the release has no checksum for this file")
        paths.private_dir(DIR)
        if dest.exists() and _sha(dest) == want:
            JOB.update(status="ready", file=str(dest), sha=want, got=dest.stat().st_size, size=dest.stat().st_size)
            return
        with _open(a["url"], "asset", {"User-Agent": "hypnomix-app"}, 60) as r, open(part, "wb") as f:
            JOB["size"] = int(r.headers.get("Content-Length") or a.get("size") or 0)
            # the release says how big the installer is: far past that (or past DOWNLOAD_MAX) is not that installer
            limit = min(DOWNLOAD_MAX, int(a.get("size") or 0) + (64 << 20)) if a.get("size") else DOWNLOAD_MAX
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                f.write(b)
                JOB["got"] += len(b)
                if JOB["got"] > limit:
                    raise RuntimeError("the download was much larger than the release said, so it was stopped and deleted")
        JOB["status"] = "verifying"
        got = _sha(part)
        if got != want:
            part.unlink(missing_ok=True)
            raise RuntimeError("the download didn't match the release's checksum, so it was deleted. Try again later")
        if os.name == "nt":
            # Windows Defender's on-close scan can hold a freshly written 150-250 MB .exe for several seconds.
            for _attempt in range(15):
                try:
                    part.replace(dest)
                    break
                except PermissionError:
                    if _attempt == 14:
                        raise
                    time.sleep(min(1.5, 0.25 * (1.3 ** _attempt)))
        else:
            part.replace(dest)
        for old in DIR.glob("*"):                               # keep only this one
            if old != dest and old.name != "update.log" and not old.name.startswith("update-helper") and not old.is_dir():
                old.unlink(missing_ok=True)
        JOB.update(status="ready", file=str(dest), sha=want)
    except Exception as e:
        if part is not None:                                    # a cut-off download (offline, full disk) is not kept
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass
        JOB.update(status="error", error=str(e) if isinstance(e, RuntimeError) else f"download failed: {e}")


def download():
    with LOCK:
        v = view()
        if not v["one_click"]:
            raise ValueError("no update to download here")
        if JOB["status"] in ("downloading", "verifying"):
            return view()
        JOB.update(status="downloading", got=0, size=v["size"], file="", error="")
        threading.Thread(target=_download, daemon=True).start()
    return view()


# ---------------------------------------------------------------- install
MAC_HELPER = r'''#!/bin/bash
# hypnomix update helper: quit the app, put the new Hypnomix.app in place of the old one, open it again.
APP="$1"; DMG="$2"; APP_PID="$3"; SERVER_PID="$4"; ENGINE_PID="$5"; LOG="$6"; SHA="$7"; VER="$8"
exec >>"$LOG" 2>&1
echo "== $(date) update $APP from $DMG"
case "$APP" in */Hypnomix.app) ;; *) echo "not an app path: $APP"; exit 1 ;; esac
[ -d "$APP" ] && [ -f "$DMG" ] || { echo "missing app or dmg"; exit 1; }
GOT=$(/usr/bin/shasum -a 256 "$DMG" | cut -d' ' -f1)
[ -n "$SHA" ] && [ "$GOT" = "$SHA" ] || { echo "the image is not the file that was checked; nothing was installed"; exit 1; }
# The disk image is opened in a folder of its own (in $TMPDIR, as everything else of this app is). Whatever way the helper
# ends (a failed check, a failed copy, a kill), that folder is let go: the image is detached and the folder removed.
MNT=$(mktemp -d "${TMPDIR:-/tmp}/hypnomix-update.XXXXXX") || { echo "could not make a temporary folder"; exit 1; }
MOUNTED=0
unmount() {
  if [ "$MOUNTED" = 1 ]; then hdiutil detach -quiet "$MNT" 2>/dev/null || hdiutil detach -force -quiet "$MNT" 2>/dev/null; MOUNTED=0; fi
  rmdir "$MNT" 2>/dev/null
}
trap unmount EXIT
hdiutil attach -nobrowse -readonly -mountpoint "$MNT" "$DMG" && MOUNTED=1 || exit 1
[ -d "$MNT/Hypnomix.app" ] || { echo "no Hypnomix.app in the image"; exit 1; }
NEW="$APP.updating"
/bin/rm -rf "$NEW"
ditto "$MNT/Hypnomix.app" "$NEW" || exit 1
unmount
# Integrity check only, NOT publisher verification: this shows the copied bundle is whole and unchanged since it was
# signed (ad hoc or with a certificate). It does not show who signed it. If it fails, the old app stays untouched.
/usr/bin/codesign --verify --deep --strict "$NEW" || { echo "the new app failed the signature integrity check; the old app was left in place"; /bin/rm -rf "$NEW"; exit 1; }
# The new app must also say it is the version the release claimed (a plain number compare, "1.2.0" equals "1.2"), so
# an older app can't be installed under a newer release name. Again the old app is left in place if it differs.
# "-" means a file you named yourself on the command line: there is no release claim to compare with.
norm() { echo "$1" | /usr/bin/sed -E 's/^v//; s/(\.0+)+$//'; }
GOTVER=$(/usr/libexec/PlistBuddy -c "Print :CFBundleShortVersionString" "$NEW/Contents/Info.plist" 2>/dev/null)
[ "$VER" = "-" ] || { [ -n "$VER" ] && [ -n "$GOTVER" ] && [ "$(norm "$GOTVER")" = "$(norm "$VER")" ]; } || { echo "the new app says it is version '$GOTVER', not '$VER'; the old app was left in place"; /bin/rm -rf "$NEW"; exit 1; }
# stop-begin
# The app stops its audio engine itself when it quits (up to about 15 s: 8 s for it to end, then 5 s after a kill), so
# the helper waits for the app, the server AND the engine to be gone before it touches the bundle, and for much longer
# than that. Only after the wait does it kill what is left, the engine's whole process group included, so no engine
# is left running from a bundle that is about to be moved or holding the sound card.
GRACE="${HYPNOMIX_UPDATE_GRACE:-45}"
for p in "$APP_PID" "$SERVER_PID"; do [ -n "$p" ] && kill "$p" 2>/dev/null; done
alive() { for p in "$APP_PID" "$SERVER_PID" "$ENGINE_PID"; do [ -n "$p" ] && kill -0 "$p" 2>/dev/null && return 0; done; return 1; }
n=0; while alive && [ "$n" -lt $((GRACE * 4)) ]; do sleep 0.25; n=$((n + 1)); done
alive && echo "still running after ${GRACE}s: stopping it now"
for p in "$APP_PID" "$SERVER_PID"; do [ -n "$p" ] && kill -9 "$p" 2>/dev/null; done
if [ -n "$ENGINE_PID" ] && kill -0 "$ENGINE_PID" 2>/dev/null; then kill -9 -- "-$ENGINE_PID" 2>/dev/null; kill -9 "$ENGINE_PID" 2>/dev/null; fi
# stop-end
OLD="$APP.old"
/bin/rm -rf "$OLD"
mv "$APP" "$OLD" && mv "$NEW" "$APP" || { echo "swap failed"; [ -d "$OLD" ] && [ ! -d "$APP" ] && mv "$OLD" "$APP"; exit 1; }
/bin/rm -rf "$OLD"
echo "swapped; opening"
if [ -n "$HYPNOMIX_PORT" ]; then    # a test copy: reopen it the same way, beside the real one
  open -n --env HYPNOMIX_PORT="$HYPNOMIX_PORT" --env HOME="$HOME" --env HYPNOMIX_UPDATE_URL="$HYPNOMIX_UPDATE_URL" "$APP"
else open "$APP"; fi
'''

WIN_HELPER = r'''# HypnoMix update helper: run the new setup silently over this install, then start HypnoMix again.
# If the setup fails, HypnoMix is NOT started (the install may be half done); a message names the file to run again.
param([string]$Setup, [string]$App, [string]$Log, [string]$Sha, [string]$Ver = "-")
Start-Transcript -Path $Log -Append | Out-Null
function Show-Problem([string]$Text) {
  Write-Host $Text
  try {
    Add-Type -AssemblyName System.Windows.Forms
    [void][System.Windows.Forms.MessageBox]::Show($Text, "HypnoMix update")
  } catch { Write-Host "could not show the message: $_" }
}
if (-not $Sha -or (Get-FileHash -Algorithm SHA256 -LiteralPath $Setup).Hash.ToLower() -ne $Sha.ToLower()) {
  Show-Problem "HypnoMix was not updated: the downloaded installer is not the file that was checked. Download the update again."
  Stop-Transcript | Out-Null
  exit 1
}
# The setup must say it is the version the release claimed ("1.2.0" equals "1.2"), so an older setup can't be installed
# under a newer release name. "-" means a file named on the command line (no claim to compare with). A setup that does
# not state a version at all (empty or all zeros) can't be compared and is let through.
function Norm([string]$v) { return (($v -replace '^v', '') -replace '(\.0+)+$', '') }
if ($Ver -ne "-") {
  $pv = ""
  try { $pv = [string](Get-Item -LiteralPath $Setup).VersionInfo.ProductVersion } catch { }
  if ($pv -and ($pv -notmatch '^[0.]+$') -and ((Norm $pv) -ne (Norm $Ver))) {
    Show-Problem "HypnoMix was not updated: the installer says it is version $pv, not $Ver. Nothing was installed."
    Stop-Transcript | Out-Null
    exit 1
  }
}
Start-Sleep -Seconds 1
$SetupLog = Join-Path ([IO.Path]::GetDirectoryName($Log)) "setup.log"
$SetupArgs = @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=`"$App`"", "/LOG=`"$SetupLog`"")
$p = Start-Process -FilePath $Setup -ArgumentList $SetupArgs -Wait -PassThru
Write-Host "setup exit $($p.ExitCode)"
if ($p.ExitCode -eq 5) {
  # 5: the setup gave up, nearly always on a file HypnoMix still held while it was closing. Stop it, wait until nothing
  # runs from the install folder (up to 20 s), and run the setup once more.
  if (Test-Path "$App\launcher.pyw") {
    Start-Process -Wait -WorkingDirectory $App -FilePath "$App\python\pythonw.exe" -ArgumentList "`"$App\launcher.pyw`"", "--stop", "--force"
  }
  $Root = [IO.Path]::GetFullPath($App).TrimEnd('\') + '\'
  foreach ($i in 1..40) {
    $busy = @(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($Root, [StringComparison]::OrdinalIgnoreCase) })
    if ($busy.Count -eq 0) { break }
    Start-Sleep -Milliseconds 500
  }
  $p = Start-Process -FilePath $Setup -ArgumentList $SetupArgs -Wait -PassThru
  Write-Host "setup exit $($p.ExitCode) (second try)"
}
if ($p.ExitCode -ne 0) {
  if (Test-Path -LiteralPath $SetupLog) { Get-Content -LiteralPath $SetupLog -Tail 25 | ForEach-Object { Write-Host "  setup: $_" } }
  Show-Problem "HypnoMix could not finish updating (setup exit $($p.ExitCode)). Run the installer again to finish: $Setup"
  Stop-Transcript | Out-Null
  exit 1
}
if (Test-Path "$App\python\pythonw.exe") {
  Start-Process -FilePath "$App\python\pythonw.exe" -ArgumentList "`"$App\launcher.pyw`"", "--quiet" -WorkingDirectory $App
}
Stop-Transcript | Out-Null
'''


class Unsaved(Exception):
    """The DAW session has changes that were not saved: the install is refused (HTTP 409), nothing is closed."""


def unsaved():
    """True while the open DAW session has unsaved changes. The server keeps that flag (daw.dirty(): any changing engine
    call since the last save, from the page or the Assistant, or the engine's own unsaved flag for a change a command
    made straight in the engine). An app that has no such function, or no session, or no
    engine, has nothing to lose; a function that fails is read as 'nothing to lose' too, so a fault in the optional DAW
    side can never stop an update for good (the person can still quit the app and download the new one)."""
    try:
        from hypnomix.app import daw
        f = getattr(daw, "dirty", None)
        return bool(f()) if callable(f) else False
    except Exception:
        return False


def engine_pid():
    """The process id of the engine this server started (its own process group), as text, or '' when there is none
    (not DAW mode, a window it only attached to). The Mac helper waits for it to be gone before it swaps the app."""
    try:
        from hypnomix.app import daw
        e = getattr(daw, "ENGINE", None)
        p = getattr(e, "proc", None) if e is not None and getattr(e, "mode", None) == "engine" else None
        return str(int(p.pid)) if p is not None and p.poll() is None else ""
    except Exception:
        return ""


def install(path=None):
    """Start the helper and return; the helper stops this server, so the page waits for the new version.
    The staged file is hashed again here against the SHA-256 the download was checked with, and the helper checks it
    once more before it opens or runs it. With no path it is the downloaded update (and must be a newer version);
    with a path (the command line) the file is hashed now, because there is no earlier check to compare with."""
    k = kind()
    if not k:
        raise ValueError("only the installed app updates itself; in a source checkout run: git pull && uv pip install -e .")
    if unsaved():
        raise Unsaved("Your DAW session has changes that are not saved, and installing the update closes it. Save it first "
                      "(Save in the Studio tab, or ⌘S there), then install the update.")
    f = Path(path or JOB.get("file") or "")
    if not f.is_file():
        raise ValueError("download the update first")
    ver = "-"
    if path:
        want = _sha(f)
    else:
        want, v = JOB.get("sha", ""), view()
        if not v["newer"] or f.resolve() != (DIR / f"{v['latest']}-{asset_name()}").resolve():
            raise ValueError("that file isn't the update for a newer version: check for updates and download it again")
        if not re.fullmatch(r"[0-9a-f]{64}", want or ""):
            raise ValueError("download the update first")
        ver = v["latest"]
        if vkey(ver) <= vkey(current()):       # the signed list names no version: never go back to an older release, on any platform
            raise ValueError("that isn't a newer version than the one you have, so nothing was installed")
    if _sha(f) != want:
        f.unlink(missing_ok=True)
        JOB.update(status="error", error="the downloaded file changed after it was checked, so it was deleted. Download it again")
        raise RuntimeError(JOB["error"])
    paths.private_dir(DIR)
    log = DIR / "update.log"
    if k == "mac":
        helper = DIR / "update-helper.sh"
        paths.write_private(helper, MAC_HELPER, 0o700)
        app = app_root()
        if not os.access(app.parent, os.W_OK):
            raise ValueError(f"can't write to {app.parent}: download the new version from the website instead")
        try:
            parent = subprocess.run(["ps", "-p", str(os.getppid()), "-o", "comm="], capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):          # the parent can't be named: only this server is stopped
            parent = ""
        app_pid = str(os.getppid()) if parent.endswith("/Hypnomix") or parent == "Hypnomix" else ""   # only the app's window
        try:
            subprocess.Popen(["/bin/bash", str(helper), str(app), str(f), app_pid, str(os.getpid()), engine_pid(), str(log), want, ver],
                             start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            raise RuntimeError(f"couldn't start the updater ({e.strerror or e}): download the new version from the website instead")
    else:
        helper = DIR / "update-helper.ps1"
        paths.write_private(helper, WIN_HELPER, 0o600, encoding="utf-8")
        # A file named on the command line has no version claim: -Ver is left out and the helper's own default ("-")
        # applies. Windows PowerShell reads a lone "-" after -File as a parameter name, and the helper then stops before
        # it writes anything to the log.
        cmd = (f'powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{helper}" '
               f'-Setup "{f}" -App "{app_root()}" -Log "{log}" -Sha "{want}"' + ("" if ver == "-" else f' -Ver "{ver}"'))
        # started through WMI so it isn't a child of this server: the setup stops the server's whole process tree
        ps = ("$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine=" +
              "'" + cmd.replace("'", "''") + "'}; exit $r.ReturnValue")
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=120, stdin=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            raise RuntimeError("couldn't start the updater: Windows did not answer in two minutes. Try again, or run the "
                               f"downloaded installer yourself: {f}")
        except OSError as e:
            raise RuntimeError(f"couldn't start the updater ({e.strerror or e}). Run the downloaded installer yourself: {f}")
        if r.returncode:
            raise RuntimeError(f"couldn't start the updater ({r.returncode}): {r.stderr.strip()[:300]}")
    JOB["status"] = "installing"
    return view()


# ---------------------------------------------------------------- the server's routes
def handle_get(path, q):
    if path == "/api/update/state":
        return 200, view()
    if path == "/api/update/plugins":
        from hypnomix.app import plugin_updates as PU
        return 200, PU.state()
    if path == "/update.js":
        return 200, Path(__file__).with_name("update.js").read_bytes(), "text/javascript; charset=utf-8"
    return None


def handle_post(path, body):
    try:
        if path == "/api/update/check":
            return 200, check(True)
        if path == "/api/update/settings":
            return 200, settings(body)
        if path == "/api/update/plugins":
            from hypnomix.app import plugin_updates as PU
            return 200, PU.skip() if body.get("skip") else PU.update_all()
        if path == "/api/update/download":
            return 200, download()
        if path == "/api/update/install":
            return 200, install()
    except Unsaved as e:
        return 409, {"error": str(e), "dirty": True}
    except ValueError as e:
        return 400, {"error": str(e)}
    except RuntimeError as e:
        return 500, {"error": str(e)}
    return None


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["check"]:
        print(json.dumps(check(True), indent=1))
    elif a[:1] == ["install"] and len(a) == 2:
        print(json.dumps(install(a[1]), indent=1))
    else:
        print(__doc__)
