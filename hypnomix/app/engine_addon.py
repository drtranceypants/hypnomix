#!/usr/bin/env python3
"""HypnoMix Studio as an add-on: the engine is fetched once, on a click, and only then.

HypnoMix Studio is HypnoMix's own DAW. Its engine is a separate program under the
GNU General Public License (version 2 or later); HypnoMix itself is MIT and holds none of its code. There is one
HypnoMix app and one installer for everyone: the engine is not inside them. It is published as an archive of its own
for each platform and added from Setup (or with this command), only when you ask.

  hypnomix engine                     what is added, what could be, and where it would go (the same as `status`)
  hypnomix engine status              the same, in words
  hypnomix engine where               the folder the engine lives in (nothing is created)
  hypnomix engine install             report first: what would be fetched, from where, checked against what; changes nothing
  hypnomix engine install --yes       fetch it (https, a size limit and a deadline), check its SHA-256 BEFORE anything is
                                      unpacked, unpack it safely, check the kit (the engine program, the licence text and
                                      the source notice), and move it into place in one step
  hypnomix engine remove              report first: what would be removed
  hypnomix engine remove --yes        remove it (refused while the engine is running)

Where: <HypnoMix home>/engine/<version>/ (the home is ~/.hypnomix, or the folder HYPNOMIX_HOME names). The address and the
SHA-256 come only from hypnomix/app/engine_addon.json, which ships inside this app; nothing in a request, a file on
disk or an environment variable can name another address. The engine is published for Apple-silicon Macs
(mac-arm64, macOS 13 or later), and as a beta for Intel Macs (macOS 11 or later) and Windows 10/11 64-bit: a platform
marked "beta" in the manifest has not been tested on real hardware yet, and the app says so. Where the manifest names no archive for this computer, the command says "HypnoMix Studio is not available
for <place> yet" and fetches nothing. A failed or interrupted add leaves nothing
half-added and can simply be run again. A newer app may name a newer engine: it says so, and adding it keeps the old one
until the new one has run once, then removes the old one.

Nothing here runs by itself: the app does not add or remove the engine unless you click, and this command does nothing but
report unless you add --yes.
"""
import argparse
import base64
import contextlib
import errno
import gzip
import hashlib
import json
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unicodedata
import zipfile
import zlib
from pathlib import Path

NAME = "hypnomix-engine"                       # the program, bin/hypnomix-engine inside a kit (also daw.NAME)
MANIFEST = Path(__file__).with_name("engine_addon.json")
NOT_YET = "HypnoMix Studio is not available yet."
WHAT = ("HypnoMix Studio is HypnoMix's own DAW, built on Ardour, a free open-source DAW. It is fetched once from "
        "the project's release page and checked against a fingerprint before it is used, and it runs only while the DAW "
        "view is open. You can remove it any time.")
LICENCE = ("HypnoMix Studio's engine is a separate program under the GNU General Public License (version 2 or later), "
           "downloaded on its own; HypnoMix itself is MIT.")

# limits (module level so a test can lower them)
DEADLINE_S = 30 * 60                           # the whole fetch
SLACK = 1 << 20                                # the archive may be this much over the size the manifest names, no more
MAX_UNPACKED = 1 << 30                         # the unpacked kit: about 100 MB is normal
MAX_ENTRIES = 20000
RUNFILE = ".running"                           # engine/.running: written while an engine from here runs, so every process can see it
STALE_S = 3600                                 # a half-made folder older than this is from an add that was cut off
MAX_PID = 1 << 31                              # no process id is as large (os.killpg takes a C int)
FIXED_TIME = 1735689600                        # the time every entry of an archive made here carries (2025-01-01 UTC)

# A version, and so the name of a folder this add-on made: digits and dots, then at most a release tag ("0.1.0", "0.2.0-rc1").
# Nothing else in engine/ matches, so remove() and the tidying never touch a file or folder that is not the add-on's.
VERSION = re.compile(r"(?=.{1,40}$)[0-9]+(?:\.[0-9]+)*(?:-(?:rc|alpha|beta|dev|pre)[0-9.]{0,10})?")
SHA = re.compile(r"[0-9a-f]{64}")
PLATFORMS = ("darwin-arm64", "darwin-x86_64", "windows-x64", "linux-x86_64")
_PLATFORM_ALIASES = {"mac-arm64": "darwin-arm64", "mac-intel": "darwin-x86_64", "linux-x64": "linux-x86_64"}
_PLACE = {"darwin": "the Mac", "mac": "the Mac", "windows": "Windows", "linux": "Linux"}
PUBLIC_KEY_PEM = ""                            # PEM public key for verifying detached archive signatures
LOCK = threading.Lock()
_START_LOCK = threading.Lock()
_CANCEL = threading.Event()
_INSTALL_DONE = threading.Event()
_INSTALL_DONE.set()
JOB = {"status": "idle", "got": 0, "size": 0, "error": ""}      # idle | downloading | verifying | unpacking | checking | installing | done | error


class _LockBusy(Exception):
    pass


def _lock_handle(fh):
    """Non-blocking exclusive advisory lock on an open file handle; raises _LockBusy if held by another process."""
    try:
        import fcntl
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            if isinstance(e, BlockingIOError) or e.errno in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                raise _LockBusy() from e
            raise
    except ImportError:                                        # Windows
        import msvcrt
        fh.seek(0)
        try:
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as e:
            if isinstance(e, PermissionError) or e.errno in (errno.EACCES, errno.EDEADLK):
                raise _LockBusy() from e
            raise


def _unlock_and_cleanup(fh, lock_path):
    """Release advisory lock and remove lock_path without disturbing a different inode."""
    if os.name == "nt":
        try:
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        try:
            fh.close()
        except OSError:
            pass
        try:
            if lock_path.exists() and not lock_path.is_symlink():
                lock_path.unlink()
        except OSError:
            pass
    else:
        try:
            st_fd = os.fstat(fh.fileno())
            st_p = os.lstat(lock_path)
            if not lock_path.is_symlink() and st_fd.st_ino == st_p.st_ino and st_fd.st_dev == st_p.st_dev:
                lock_path.unlink()
        except OSError:
            pass
        try:
            fh.close()
        except OSError:
            pass


@contextlib.contextmanager
def _addon_lock(create=True):
    """Cross-process non-blocking lock on root() / '.addon.lock'."""
    r = root()
    lock_path = r / ".addon.lock"
    fh = None
    for _ in range(3):
        try:
            if create:
                from hypnomix.core import paths
                paths.private_dir(r)
            if lock_path.is_symlink():
                raise AddonError("refused: unsafe add-on lock link")
            fh = open(lock_path, "a+b")
            _lock_handle(fh)
            if os.name != "nt":
                st_fd = os.fstat(fh.fileno())
                st_p = os.lstat(lock_path)
                if st_fd.st_ino != st_p.st_ino or st_fd.st_dev != st_p.st_dev:
                    fh.close()
                    fh = None
                    continue
            break
        except _LockBusy:
            if fh is not None:
                try:
                    fh.close()
                except OSError:
                    pass
            raise AddonError("HypnoMix Studio is being added or removed right now: wait for it to finish.")
        except FileNotFoundError:
            if fh is not None:
                try:
                    fh.close()
                except OSError:
                    pass
                fh = None
            continue
        except AddonError:
            if fh is not None:
                try:
                    fh.close()
                except OSError:
                    pass
            raise
        except OSError as e:
            if fh is not None:
                try:
                    fh.close()
                except OSError:
                    pass
            raise AddonError(f"could not lock the HypnoMix Studio folder ({e.strerror or e})")
    if fh is None:
        raise AddonError("HypnoMix Studio is being added or removed right now: wait for it to finish.")
    try:
        yield
    finally:
        _unlock_and_cleanup(fh, lock_path)


def _other_process_locked():
    """Non-blocking probe: True when another process currently holds root() / '.addon.lock'."""
    lock_path = root() / ".addon.lock"
    if not lock_path.exists() or lock_path.is_symlink():
        return False
    fh = None
    try:
        fh = open(lock_path, "r+b")
        _lock_handle(fh)
        _unlock_and_cleanup(fh, lock_path)
        fh = None
        return False
    except _LockBusy:
        return True
    except OSError:
        return False
    finally:
        if fh is not None:
            try:
                fh.close()
            except OSError:
                pass


class AddonError(Exception):
    """Said to the person in one plain sentence; nothing was changed (or what was started was undone)."""


# ---------------------------------------------------------------- the manifest (shipped inside the app)
def manifest():
    """The shipped manifest: {"engine": version, "platforms": {key: {"url", "sha256", "size", "signature", "beta",
    "min_os"}}}, each platform only when its entry is whole (an https address, a SHA-256, a size). "beta" (True when the
    engine for that platform is untested on real hardware) and "min_os" (the oldest system, e.g. "macOS 13") are
    optional. A damaged file gives an engine of "" and no platforms."""
    try:
        d = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"engine": "", "platforms": {}, "public_key": ""}
    if not isinstance(d, dict):
        return {"engine": "", "platforms": {}, "public_key": ""}
    ver = d.get("engine")
    ver = ver if isinstance(ver, str) and VERSION.fullmatch(ver) else ""
    pub = d.get("public_key")
    pub = pub if isinstance(pub, str) else ""
    out = {}
    plats = d.get("platforms") if isinstance(d.get("platforms"), dict) else {}
    for raw_key, e in plats.items():
        if not (ver and isinstance(raw_key, str) and isinstance(e, dict)):
            continue
        key = _PLATFORM_ALIASES.get(raw_key, raw_key)
        url, sha, size = e.get("url"), e.get("sha256"), e.get("size")
        sig = e.get("signature", "")
        if not isinstance(sig, str):
            continue
        if not (isinstance(url, str) and _https(url) and isinstance(sha, str) and SHA.fullmatch(sha.lower())
                and isinstance(size, int) and not isinstance(size, bool) and size > 0):
            continue
        mos = e.get("min_os", "")
        pver = e.get("engine")
        pver = pver if isinstance(pver, str) and VERSION.fullmatch(pver) else ver
        out[key] = {"url": url, "sha256": sha.lower(), "size": size, "signature": sig.strip(),
                    "engine": pver, "beta": e.get("beta") is True,
                    "min_os": mos.strip()[:60] if isinstance(mos, str) else ""}
    return {"engine": ver, "platforms": out, "public_key": pub}


def target_version(m=None, key=None):
    """The engine version this app expects for `key` (per-platform override if set, else manifest['engine'])."""
    m = manifest() if m is None else m
    k = _canonical_key(key)
    e = m["platforms"].get(k)
    if e and e.get("engine"):
        return e["engine"]
    return m["engine"]


def _https(url):
    from urllib.parse import urlsplit
    try:
        u = urlsplit(url)
        return u.scheme == "https" and bool(u.hostname) and not u.username and not u.password and not u.fragment
    except ValueError:
        return False


def _is_rosetta():
    """True on macOS when running x86_64 Python under Rosetta on an Apple-silicon Mac."""
    sysctl_bin = "/usr/sbin/sysctl" if os.path.isfile("/usr/sbin/sysctl") else "sysctl"
    for key in ("sysctl.proc_translated", "hw.optional.arm64"):
        try:
            r = subprocess.run([sysctl_bin, "-in", key], capture_output=True, text=True, encoding="utf-8", timeout=2)
            if r.returncode == 0 and r.stdout.strip() == "1":
                return True
        except Exception:
            pass
    return False


_ROSETTA_LOCK = threading.Lock()
_ROSETTA_SEEN = []                  # [the probe, subprocess.run, its answer]: empty until the first question


def _is_rosetta_cached():
    """_is_rosetta(), asked once per process: the answer cannot change while the app runs, and each question starts
    two sysctl processes (platform_key() is asked several times for every /api/daw/state the DAW view polls). The
    answer is kept for the probe and subprocess.run it came from, so a test replacing either is asked again."""
    probe = _is_rosetta
    run_fn = subprocess.run
    with _ROSETTA_LOCK:
        if len(_ROSETTA_SEEN) == 3 and _ROSETTA_SEEN[0] is probe and _ROSETTA_SEEN[1] is run_fn:
            return _ROSETTA_SEEN[2]
    got = bool(probe())
    with _ROSETTA_LOCK:
        _ROSETTA_SEEN[:] = [probe, run_fn, got]
    return got


def _macos_major():
    """Major macOS version (e.g. 12 on Monterey, 13 on Ventura), or None when unavailable."""
    try:
        ver = platform.mac_ver()[0]
        if ver:
            return int(str(ver).split(".", 1)[0])
    except Exception:
        pass
    return None


def platform_key():
    """darwin-arm64, darwin-x86_64, windows-x64 or linux-x86_64 for this computer, or "" for any other."""
    s = platform.system().lower()
    m = platform.machine().lower()
    if s == "darwin":
        mac_maj = _macos_major()
        if m in ("arm64", "aarch64"):
            # Apple-silicon engine kit targets macOS 13+; on macOS 12 Monterey fall back to the macOS 11+ Intel kit (Rosetta 2).
            return "darwin-x86_64" if (mac_maj is not None and mac_maj < 13) else "darwin-arm64"
        if m in ("x86_64", "amd64"):
            if _is_rosetta_cached():
                return "darwin-x86_64" if (mac_maj is not None and mac_maj < 13) else "darwin-arm64"
            return "darwin-x86_64"
        return ""
    if s == "windows":
        return "windows-x64" if m in ("amd64", "x86_64", "arm64", "aarch64") else ""
    if s == "linux":
        return "linux-x86_64" if m in ("x86_64", "amd64") else ""
    return ""


def _canonical_key(key=None):
    k = platform_key() if key is None else key
    return _PLATFORM_ALIASES.get(k, k)


def studio_supported():
    """True when the shipped manifest has a valid engine archive for this computer's platform."""
    return bool(manifest()["platforms"].get(_canonical_key()))


def _place(key=None):
    key = _canonical_key(key)
    return _PLACE.get(key.split("-")[0], "this computer") if key else "this computer"


def entry():
    """The archive for this computer in the shipped manifest, or None (no address published for it)."""
    return manifest()["platforms"].get(_canonical_key())


def unavailable_message():
    """Why nothing can be added here, in one plain sentence."""
    key = platform_key()
    if key in ("darwin-x86_64", "mac-intel"):
        return "HypnoDAW is coming later for Intel Macs; HypnoMix (Plugin Suite and DAW companion) works with Live, REAPER or another DAW."
    if key.startswith("windows") or (not key and platform.system().lower() == "windows"):
        return "HypnoDAW is coming later for Windows; HypnoMix (Plugin Suite and DAW companion) works with Live, REAPER or another DAW."
    if key.startswith("linux") or (not key and platform.system().lower() == "linux"):
        return "HypnoDAW is coming later for Linux; HypnoMix (Plugin Suite and DAW companion) works with Live, REAPER or another DAW."
    if key in ("darwin-arm64", "mac-arm64"):
        return "HypnoDAW is coming later for Apple-silicon Macs; HypnoMix (Plugin Suite and DAW companion) works with Live, REAPER or another DAW."
    return "HypnoDAW is coming later for this computer; HypnoMix (Plugin Suite and DAW companion) works with Live, REAPER or another DAW."


_ED25519_SPKI_PREFIX = bytes.fromhex("302a300506032b6570032100")


def _ed25519_pubkey_from_pem(pem):
    """Extract the 32-byte raw Ed25519 public key from a standard SPKI PEM block, or None."""
    lines = [ln.strip() for ln in pem.splitlines() if ln.strip() and not ln.strip().startswith("-----")]
    if not lines:
        return None
    try:
        der = base64.b64decode("".join(lines), validate=True)
    except Exception:
        return None
    if len(der) == len(_ED25519_SPKI_PREFIX) + 32 and der.startswith(_ED25519_SPKI_PREFIX):
        return der[len(_ED25519_SPKI_PREFIX):]
    return None


def verify_signature(arc, digest, signature, public_key=None):
    """Verify a detached signature over the downloaded archive.
    Accepts 'ed25519:<b64>' (verified natively in pure Python so Windows and macOS LibreSSL work without openssl),
    'rsa-sha256:<b64>', or raw '<b64>' (defaulting to rsa-sha256 via openssl).
    Returns True only when the signature is valid for the archive and public key."""
    if not signature or not isinstance(signature, str):
        return False
    pem = (public_key or PUBLIC_KEY_PEM or "").strip()
    if not pem:
        return False
    alg = "rsa-sha256"
    raw_b64 = signature.strip()
    if ":" in raw_b64:
        prefix, rest = raw_b64.split(":", 1)
        if prefix.lower() in ("ed25519", "rsa-sha256"):
            alg, raw_b64 = prefix.lower(), rest.strip()
        else:
            return False
    try:
        sig_bytes = base64.b64decode(raw_b64, validate=True)
        if not sig_bytes:
            return False
    except Exception:
        return False
    if alg == "ed25519":
        raw_pub = _ed25519_pubkey_from_pem(pem)
        if raw_pub is not None:
            try:
                from hypnomix.app import _ed25519
                return _ed25519.verify(raw_pub, Path(arc).read_bytes(), sig_bytes)
            except Exception:
                return False
    try:
        with tempfile.TemporaryDirectory(prefix="hypnomix-verify-") as td:
            key_path = Path(td) / "pub.pem"
            sig_path = Path(td) / "archive.sig"
            key_path.write_text(pem + "\n", encoding="utf-8")
            sig_path.write_bytes(sig_bytes)
            if alg == "ed25519":
                cmd = ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(key_path),
                       "-rawin", "-in", str(arc), "-sigfile", str(sig_path)]
            else:
                cmd = ["openssl", "dgst", "-sha256", "-verify", str(key_path),
                       "-signature", str(sig_path), str(arc)]
            from hypnomix.core import tools
            r = subprocess.run(cmd, capture_output=True, timeout=15, **tools.no_window_kwargs())
            return r.returncode == 0
    except Exception:
        return False


# ---------------------------------------------------------------- where it lives
def home():
    return Path(os.environ.get("HYPNOMIX_HOME") or "~/.hypnomix").expanduser()      # read now, so HYPNOMIX_HOME moves it


def root():
    return home() / "engine"


def program(ver):
    key = platform_key()
    is_win = key.startswith("windows") if key else (os.name == "nt")
    exe = NAME + ".exe" if is_win else NAME
    return root() / ver / "bin" / exe


_PRE_RANK = {"dev": 0, "alpha": 1, "beta": 2, "pre": 3, "rc": 4}


def _vkey(v):
    """Sort key for an engine version: 0.5.0-dev1 < 0.5.0-alpha1 < 0.5.0-beta2 < 0.5.0-rc1 < 0.5.0 < 0.5.1."""
    base, _, pre = str(v).partition("-")
    nums = tuple(int(x) for x in re.findall(r"[0-9]+", base))
    if not pre:
        return (nums, 1, 99, ())
    m = re.match(r"([a-z]+)", pre.lower())
    stage = _PRE_RANK.get(m.group(1), -1) if m else -1
    return (nums, 0, stage, tuple(int(x) for x in re.findall(r"[0-9]+", pre)))


def installed_versions():
    """The versions on this computer (each a folder with its program), newest first."""
    out = []
    try:
        for p in root().iterdir():
            if VERSION.fullmatch(p.name) and p.is_dir() and not p.is_symlink() and _runnable(program(p.name)):
                out.append(p.name)
    except OSError:
        pass
    return sorted(out, key=lambda v: (_vkey(v), v), reverse=True)


def _runnable(p):
    return p.is_file() and os.access(p, os.X_OK)


def _bundled_arm64_incompatible_with_os():
    """True on Apple-silicon macOS < 13 where the bundled arm64 engine (min_os macOS 13) cannot execute."""
    if platform.system().lower() != "darwin":
        return False
    if platform.machine().lower() not in ("arm64", "aarch64"):
        return False
    maj = _macos_major()
    return maj is not None and maj < 13


def bundled_binary(check_os=True):
    """Return the path to a HypnoMix Studio engine bundled inside the installed DAW app, or None.

    When `check_os=True` (default), skips an arm64 macOS bundled engine on macOS < 13 so Apple-silicon
    Monterey Macs cleanly fall back to the macOS 11+ Intel (Rosetta) add-on instead of failing to launch.
    """
    exe = Path(sys.executable).resolve()
    for p in exe.parents:
        if p.name == "Contents" and p.parent.suffix == ".app":
            cand = p / "Resources" / "engine" / "bin" / "hypnomix-engine"
            if not (cand.is_file() and (os.name == "nt" or os.access(cand, os.X_OK))):
                return None
            if check_os and _bundled_arm64_incompatible_with_os():
                return None
            return cand
    if exe.parent.name.lower() == "python" and (exe.parent.parent / "launcher.pyw").is_file():
        cand = exe.parent.parent / "engine" / "bin" / (NAME + ".exe" if os.name == "nt" else NAME)
        return cand if cand.is_file() else None
    return None


def find():
    """The engine program this app uses from the add-on: the version the manifest names, else the newest other one on
    disk (kept until the new one has run once), or None."""
    cur = target_version()
    have = installed_versions()
    order = ([cur] if cur in have else []) + [v for v in have if v != cur]
    return program(order[0]) if order else None


def _under_root(prog):
    if not prog:
        return False
    try:
        r = os.path.normcase(os.path.realpath(root()))
        q = os.path.normcase(os.path.realpath(str(prog)))
        return q.startswith(r.rstrip(os.sep) + os.sep)
    except OSError:
        return False


def _parse_pid(val):
    return val if isinstance(val, int) and not isinstance(val, bool) and 1 < val < MAX_PID else 0


def _is_runfile_name(name):
    return name == RUNFILE or (name.startswith(RUNFILE + "-") and len(name) > len(RUNFILE) + 1)


def _read_runfile(path):
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    pid = _parse_pid(d.get("pid"))
    if not pid:
        return None
    prog = d.get("program")
    return {"pid": pid, "program": prog if isinstance(prog, str) else ""}


def _atomic_write_text(path, text):
    tmp = path.with_name(f"{RUNFILE}.tmp-{secrets.token_hex(4)}")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists() or tmp.is_symlink():
                tmp.unlink()
        except OSError:
            pass


def _live_root_runfiles(prune=False):
    """Yield (path, info) for every live running marker directly under root(). Optionally prune dead '.running-*' markers."""
    try:
        entries = list(root().iterdir())
    except OSError:
        return
    for p in entries:
        if not _is_runfile_name(p.name) or p.is_symlink() or not p.is_file():
            continue
        info = _read_runfile(p)
        if info is not None and _alive(info["pid"]):
            yield p, info
        elif prune and p.name.startswith(RUNFILE + "-"):
            try:
                if info is not None or (time.time() - p.stat().st_mtime > STALE_S):
                    p.unlink()
            except OSError:
                pass


def mark_running(prog, pid):
    """The app started the engine at prog (process pid): write engine/.running-<pid> (and legacy engine/.running),
    so the command line and other app copies can see it runs. Only for an engine inside the add-on folder. Never raises."""
    try:
        if isinstance(pid, bool):
            return
        pid_i = _parse_pid(int(pid))
        if not pid_i or not _under_root(prog):
            return
        root().mkdir(parents=True, exist_ok=True)
        with _START_LOCK:
            list(_live_root_runfiles(prune=True))
            payload = json.dumps(dict(pid=pid_i, program=str(prog), app=os.getpid(), started=time.time()))
            _atomic_write_text(root() / f"{RUNFILE}-{pid_i}", payload)
            _atomic_write_text(root() / RUNFILE, payload)
    except Exception:
        pass


def clear_running(pid):
    """The engine process pid has ended: remove engine/.running-<pid> (and engine/.running when it names this pid). Never raises."""
    try:
        if isinstance(pid, bool):
            return
        pid_i = _parse_pid(int(pid))
        if not pid_i:
            return
        r = root()
        pf = r / f"{RUNFILE}-{pid_i}"
        try:
            if pf.is_file() and not pf.is_symlink():
                pf.unlink()
        except OSError:
            pass
        lf = r / RUNFILE
        if lf.is_file() and not lf.is_symlink():
            info = _read_runfile(lf)
            if info and info["pid"] == pid_i:
                try:
                    lf.unlink()
                except OSError:
                    pass
        list(_live_root_runfiles(prune=True))
    except Exception:
        pass


def _marked_pid():
    info = _read_runfile(root() / RUNFILE)
    return info["pid"] if info else 0


def _pid_alive(pid):
    """True when process pid exists (for app/installer markers where pid may not be its own process group)."""
    if not _parse_pid(pid):
        return False
    if os.name == "nt":
        return _alive(pid)
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except (OSError, OverflowError, ValueError):
        return False


def _alive(pid):
    """Is anything of the process group pid (the engine starts its own) still there? A pid that is gone, or was never a
    group of its own, is not."""
    if not pid:
        return False
    if os.name == "nt":
        try:
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)           # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return False
            code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
            ctypes.windll.kernel32.CloseHandle(h)
            return bool(ok) and code.value == 259                                # STILL_ACTIVE
        except Exception:
            return False
    try:
        os.killpg(pid, 0)                                                        # signal 0 only asks
        return True
    except PermissionError:
        return True
    except (OSError, OverflowError, ValueError):
        return False


def _daw_engine_program(e):
    """The binary path that daw.ENGINE is running (or None)."""
    proc = getattr(e, "proc", None)
    args = getattr(proc, "args", None)
    if isinstance(args, (list, tuple)) and args:
        return args[0]
    if isinstance(args, (str, Path)) and str(args):
        return args
    binary = getattr(e, "binary", None)
    if callable(binary):
        return binary()
    return getattr(e, "_last_binary", None)


def running():
    """Is an engine from the add-on running now, started by this app process or by another (a stale marker, left by an
    engine that is gone, does not count)? Then it must not be removed or replaced."""
    try:
        from hypnomix.app import daw
        e = daw.ENGINE
        if e.mode == "engine" and e.proc is not None and e.proc.poll() is None:
            if _under_root(_daw_engine_program(e)):
                return True
    except Exception:
        pass
    for _, info in _live_root_runfiles(prune=True):
        prog = info.get("program")
        if not prog or _under_root(prog):
            return True
    return False


def _recorded(ver):
    """The SHA-256 of the archive the folder for ver was made from (its ADDON.json), or "" when nothing says."""
    try:
        d = json.loads((root() / ver / "ADDON.json").read_text(encoding="utf-8"))
        sha = d.get("sha256") if isinstance(d, dict) else ""
        return sha if isinstance(sha, str) and SHA.fullmatch(sha) else ""
    except (OSError, ValueError):
        return ""


def _stale(ver, e):
    """Was the folder for ver made from a different archive than the manifest now names for the same version (a rebuilt
    kit published under the same version string)? A folder with no record is left alone."""
    rec = _recorded(ver)
    return bool(e) and bool(rec) and rec != e["sha256"]


def _size_text(n):
    return f"{n / 1e6:.0f} MB" if n else "expected to be about 100 MB"


def _what(e, key=None):
    if not (e and e.get("size")):
        return WHAT
    sz = _size_text(e["size"])
    unpacked = " (about 105 MB once unpacked)" if _canonical_key(key) == "darwin-arm64" else ""
    return WHAT.replace("It is fetched once from ", f"It is a download of {sz}{unpacked}, fetched once from ", 1)


def state():
    """Everything a page or a command says about the add-on."""
    m, key = manifest(), _canonical_key()
    sup = studio_supported()
    e = m["platforms"].get(key) if sup else None
    have = installed_versions()
    cur = target_version(m, key)
    f = find()
    bundled = bundled_binary()
    current = bool(cur) and cur in have and not _stale(cur, e)
    rebuilt = bool(cur) and cur in have and not current
    downgrade = bool(e) and bool(have) and not current and not rebuilt and _vkey(cur) < _vkey(have[0])
    needs_update = False if bundled else (bool(e) and bool(have) and not current and not downgrade)
    selected_installed = cur if cur in have else (have[0] if have else "")
    job = dict(JOB)
    if not sup:
        msg = unavailable_message()
    elif bundled:
        msg = f"HypnoMix Studio {cur} is built in and ready."
    elif e and current:
        msg = f"HypnoMix Studio {cur} is added."
    elif e and rebuilt:
        msg = (f"A rebuilt HypnoMix Studio {cur} has been published: the one added is not the file this version of HypnoMix names. "
               "Add it to replace the old one.")
    elif e and downgrade:
        msg = (f"This version of HypnoMix works with HypnoMix Studio engine {cur}, and a newer version ({have[0]}) is already added. "
               f"You can keep using {have[0]}, or add {cur} alongside it ({have[0]} is kept).")
    elif e and needs_update:
        msg = (f"This version of HypnoMix works with HypnoMix Studio engine {cur}, and {have[0]} is what is added now. "
               "Add the new one: the old one is kept until the new one has run once.")
    elif e:
        msg = "HypnoMix Studio is not added yet: it is fetched once, on your click, from the project's release page."
    elif have:
        msg = f"HypnoMix Studio {selected_installed} is added."
    else:
        msg = unavailable_message()
    beta = bool(e and e.get("beta"))
    if beta:
        msg += (f" HypnoDAW for {'Intel Macs' if key == 'darwin-x86_64' else _place(key)} is a beta: it has not been tested on many computers yet. If it gives you"
                " trouble, HypnoMix (Plugin Suite and DAW companion) works with Live, REAPER or another DAW.")
    return dict(available=bool(e), supported=sup, beta=beta, min_os=(e.get("min_os") or "") if e else "", platform=key, version=cur, installed=selected_installed, versions=have, current=current,
                bundled=bool(bundled), bundled_program=str(bundled) if bundled else "",
                needs_update=needs_update, downgrade=downgrade, size=e["size"] if e else 0, size_text=_size_text(e["size"] if e else 0),
                where=str(root() / cur) if cur else str(root()), program=str(f) if f else "", running=running(),
                message=msg, what=_what(e, key), licence=LICENCE, job=job, busy=job["status"] in _BUSY)


_BUSY = ("downloading", "verifying", "unpacking", "checking", "installing")


def brief():
    """What the DAW view needs: is there an engine from the add-on, and is a newer one wanted."""
    try:
        s = state()
        return dict(available=s["available"], supported=s["supported"], beta=s["beta"], bundled=s["bundled"], installed=s["installed"], version=s["version"], current=s["current"],
                    needs_update=s["needs_update"], size_text=s["size_text"], job=s["job"], busy=s["busy"],
                    message=s["message"] if (s["needs_update"] or (s["available"] and not s["bundled"]) or not s["supported"]) else "")
    except Exception:
        return dict(available=False, supported=False, beta=False, bundled=False, installed="", version="", current=False, needs_update=False,
                    size_text="", job=dict(status="idle", got=0, size=0, error=""), busy=False, message="")


# ---------------------------------------------------------------- the kit check (the same as packaging/mac/check_kit.sh)
GPL_TEXT = re.compile(r"GNU GENERAL PUBLIC LICENSE")
NOTICE_TESTS = (re.compile(r"general public licen[sc]e", re.I),
                re.compile(r"version 2|v2|gpl-?2|2 or later", re.I),
                re.compile(r"source", re.I),
                re.compile(r"https?://|will be published with the first release that includes the engine", re.I),
                re.compile(r"(version|commit|revision|built from)[^A-Za-z0-9\n]+[A-Za-z0-9._-]*[0-9a-f.]{4,}", re.I))
# GitHub's build machines (runner, runneradmin) are public accounts, not a person's: prebuilt third-party libraries
# (MSYS2's rav1e and librsvg, for instance) carry their source paths, so they are not a builder's home.
HOME_PATH = re.compile(rb"/Users/(?!Shared/|runner/|runneradmin/)[A-Za-z0-9._-]+/")
_SEP = rb"(?:\\\\|[/\\])"  # one separator: /, \ or an escaped \\ (as in C strings and JSON)
HOME_PATH_WIN = re.compile(rb"(?i)[a-z]:" + _SEP + rb"users" + _SEP + rb"(?!(?:public|runneradmin|runner)" + _SEP + rb")"
                           rb"[a-z0-9._ -]+" + _SEP)
HOME_PATH_LINUX = re.compile(rb"/home/(?!runner/|runneradmin/)[A-Za-z0-9._-]+/")
NO_LICENCE = "the engine kit has no licence text: COPYING (the GNU General Public License) must be at the top of the kit"
NO_NOTICE = ("the engine kit has no source notice: SOURCE.txt must say the licence (GNU General Public License, version 2 or "
             "later), that the source is available and where or when it is published, and the version or commit it was built from")


def _builder_strings():
    out = []
    h = str(Path.home())
    if h and h not in ("/", "\\"):
        out.append(h.encode())
        if "\\" in h:
            out.append(re.compile(re.escape(h.encode()), re.I))
            out.append(re.compile(re.escape(h.replace("\\", "/").encode()), re.I))
            out.append(re.compile(re.escape(h.replace("\\", "\\\\").encode()), re.I))
    try:
        import getpass
        u = getpass.getuser()
        if len(u) >= 5 and u.lower() not in ("runner", "runneradmin"):  # GitHub's build accounts (see HOME_PATH)
            out.append(re.compile(rb"(?<![A-Za-z0-9_])" + re.escape(u.encode()) + rb"(?![A-Za-z0-9_])"))
    except Exception:
        pass
    return out


def _files(kit):
    for dirpath, dirs, files in os.walk(kit):
        for n in sorted(dirs) + sorted(files):
            yield Path(dirpath) / n


def _has(path, pat, overlap=512):
    """Does the file contain the pattern (bytes or compiled), read in chunks."""
    rx = re.compile(re.escape(pat)) if isinstance(pat, bytes) else pat
    tail = b""
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                return False
            if rx.search(tail + b):
                return True
            tail = (tail + b)[-overlap:]


def kit_problems(kit, builder=False):
    """What is wrong with an engine kit folder, one plain sentence each (an empty list: it is fit). The same checks as
    packaging/mac/check_kit.sh: the engine program (bin/ and lib/), COPYING with the GNU General Public License, SOURCE.txt
    with the notice, no symbolic links, and no home path of the person who built it inside any file. With builder=True
    this computer's own home path and login name are looked for too (that is the builder's check, made before an archive is
    written; on the computer that adds the engine they say nothing)."""
    kit, bad = Path(kit), []
    if not kit.is_dir() or kit.is_symlink():
        return [f"no engine kit folder: {kit.name}"]
    win_bin = kit / "bin" / (NAME + ".exe")
    if win_bin.is_file() and not win_bin.is_symlink():
        required = ("bin/" + NAME + ".exe",)
    else:
        required = ("bin/" + NAME, "lib/" + NAME)
    for rel in required:
        p = kit / rel
        if not (p.is_file() and not p.is_symlink() and (rel.endswith(".exe") or os.access(p, os.X_OK))):
            return [f"this is not a HypnoMix Studio engine kit (no {rel})"]
    try:
        lic = kit / "COPYING"
        if lic.is_symlink() or not lic.is_file() or lic.stat().st_size == 0 or not GPL_TEXT.search(lic.read_text(encoding="utf-8", errors="ignore")):
            bad.append(NO_LICENCE)
        src = kit / "SOURCE.txt"
        text = src.read_text(encoding="utf-8", errors="ignore") if src.is_file() and not src.is_symlink() else ""
        if not text.strip() or not all(t.search(text) for t in NOTICE_TESTS):
            bad.append(NO_NOTICE)
        odd = sorted({p.relative_to(kit).as_posix() for p in _files(kit)
                      if any(unicodedata.category(ch) in ("Cc", "Cf") for ch in p.name)})
        if odd:                                                   # a name that can hide itself or rewrite a line the person reads
            bad.append("the engine kit has a file name with a control or invisible character in it: "
                       + ", ".join(repr(o) for o in odd[:3]) + (" and more" if len(odd) > 3 else ""))
        links = [p for p in _files(kit) if p.is_symlink()]
        if links:
            bad.append("the engine kit has symbolic links (a link could point out of the folder it is added to)")
        pats = [HOME_PATH, HOME_PATH_WIN, HOME_PATH_LINUX] + (_builder_strings() if builder else [])
        hits = sorted({str(p.relative_to(kit)) for p in _files(kit) if p.is_file() and not p.is_symlink()
                       and any(_has(p, q) for q in pats)})
        if hits:
            bad.append("the engine kit has the builder's home path or login name inside it (a public download must not): "
                       + ", ".join(hits[:5]) + (" and more" if len(hits) > 5 else ""))
    except OSError as e:
        bad.append(f"the engine kit could not be read ({e.strerror or e})")
    return bad


# ---------------------------------------------------------------- adding it
def _is_active_incoming(p):
    """True when staging folder p holds a live installer marker (.installing/.lock/LOCK)."""
    try:
        for name in (".installing", ".lock", "LOCK"):
            marker = p / name
            if marker.exists() or marker.is_symlink():
                try:
                    d = json.loads(marker.read_text(encoding="utf-8"))
                    if isinstance(d, dict) and "pid" in d:
                        pid = _parse_pid(d.get("pid"))
                        if pid and _pid_alive(pid):
                            return True
                        continue
                except (OSError, ValueError):
                    pass
                try:
                    if time.time() - marker.stat().st_mtime <= STALE_S:
                        return True
                except OSError:
                    return True
    except OSError:
        return True
    return False


def _tidy_staging(older_than=STALE_S):
    """Remove half-made folders (.incoming-*, .old-*) left by an add that was cut off. They are only ever made here."""
    try:
        entries = list(root().iterdir())
    except OSError:
        return
    for p in entries:
        try:
            if p.name.startswith(".incoming-") and p.is_dir() and not p.is_symlink() and _is_active_incoming(p):
                continue
            if p.name.startswith((".incoming-", ".old-")) and (older_than is None or time.time() - p.stat().st_mtime > older_than):
                _rm(p)
        except OSError:
            pass


def _rm(p):
    p = Path(p)
    if p.is_symlink() or p.is_file():
        p.unlink()
    elif p.is_dir():
        shutil.rmtree(p, ignore_errors=True)


def _free(need, where):
    from hypnomix.store import install as I
    try:
        I.check_space(need, where)
    except I.StoreError as e:
        raise AddonError(str(e))


def install(progress=None, cancel=None):
    """Add HypnoMix Studio for this computer -> state(). AddonError (one plain sentence) when it cannot be added; then
    nothing is half-added and it can be run again. Needs the shipped manifest to name an archive for this platform; an
    engine already added and whole is left as it is."""
    if not LOCK.acquire(blocking=False):
        raise AddonError("HypnoMix Studio is being added or removed right now: wait for it to finish.")
    _INSTALL_DONE.clear()
    cancelled = [False]

    def _cancelled():
        if _CANCEL.is_set() or (cancel and cancel()):
            cancelled[0] = True
        return cancelled[0]

    try:
        if not entry():
            msg = unavailable_message()
            JOB.update(status="error", error=msg)
            raise AddonError(msg)
        with _addon_lock(create=True):
            _install(progress, _cancelled)
    except BaseException as e:
        if cancelled[0]:
            JOB.update(status="idle", got=0, size=0, error="")
        else:
            JOB.update(status="error", error=str(e) if isinstance(e, AddonError) else f"adding HypnoMix Studio failed: {e}")
        raise
    finally:
        _CANCEL.clear()
        LOCK.release()
        _INSTALL_DONE.set()
    return state()


def _install(progress, cancel):
    from hypnomix.core import paths
    from hypnomix.store import install as I
    m, e = manifest(), entry()
    JOB.update(status="downloading", got=0, size=e["size"] if e else 0, error="")
    if not e:
        raise AddonError(unavailable_message())
    ver = target_version(m)
    final = root() / ver
    if not kit_problems(final) and _runnable(program(ver)) and not _stale(ver, e):
        try:
            # App's Lua copy deliberately wins over the copy CI bundled in the kit (app and Lua ship together).
            from hypnomix.ardour import sync_studio_scripts
            sync_studio_scripts(final, ignore_errors=True)
        except Exception as ex:
            print(f"hypnomix: warning: could not sync Studio scripts into {final}: {ex}", file=sys.stderr)
        JOB.update(status="done")                                   # already there, whole and the file the manifest names: nothing to fetch
        return
    if (final.exists() or final.is_symlink()) and (running() or _is_active_version(final)):
        raise AddonError("HypnoMix Studio is running: close the DAW view (or stop the engine there) first, then add it again.")
    if cancel and cancel():
        raise AddonError("cancelled: nothing was added")
    paths.private_dir(root())
    _tidy_staging()
    _free(e["size"] * 3 + (256 << 20), root())
    stage = root() / f".incoming-{secrets.token_hex(4)}"
    deadline = time.monotonic() + DEADLINE_S
    try:
        from urllib.parse import urlsplit
        stage.mkdir(mode=0o700)
        (stage / ".installing").write_text(json.dumps({"pid": os.getpid(), "engine": ver, "started": time.time()}), encoding="utf-8")
        is_zip = urlsplit(e["url"]).path.lower().endswith(".zip")
        arc = stage / ("engine.zip" if is_zip else "engine.tar.gz")

        def tick(what, got, total):
            JOB.update(got=got, size=total or e["size"])
            if progress:
                progress(what, got, total or e["size"])

        if cancel and cancel():
            raise AddonError("cancelled: nothing was added")
        try:
            digest = I.download(e["url"], arc, None, e["size"], tick, e["size"] + SLACK, deadline, cancel)
        except I.StoreError as ex:
            raise AddonError(f"{ex}")
        if cancel and cancel():
            raise AddonError("cancelled: nothing was added")
        JOB.update(status="verifying")
        if digest != e["sha256"]:                                   # BEFORE anything is unpacked
            _rm(arc)
            raise AddonError("The download is not the file the project published (its SHA-256 fingerprint does not match), "
                             "so it was deleted and nothing was added. Try again later.")
        if e.get("signature"):                                      # BEFORE anything is unpacked
            if not verify_signature(arc, digest, e["signature"], m.get("public_key")):
                _rm(arc)
                raise AddonError("The download's signature could not be verified, so it was deleted and nothing was added. "
                                 "Try again later.")
        if cancel and cancel():
            raise AddonError("cancelled: nothing was added")
        JOB.update(status="unpacking")
        kit = stage / "kit"
        try:
            I.unpack(arc, kit, I.Budget(arc.stat().st_size, deadline, cancel, MAX_UNPACKED, MAX_ENTRIES))
        except I.StoreError as ex:
            raise AddonError(f"The engine archive was refused: {ex}")
        except (KeyError, ValueError, EOFError, tarfile.TarError, zipfile.BadZipFile, zlib.error) as ex:    # a damaged archive that passed the fingerprint
            raise AddonError(f"The engine archive was refused: it is damaged and could not be unpacked ({type(ex).__name__}).")
        _rm(arc)
        if cancel and cancel():
            raise AddonError("cancelled: nothing was added")
        JOB.update(status="checking")
        why = kit_problems(kit)
        if why:
            raise AddonError("The engine archive is not a complete kit, so nothing was added: " + "; ".join(why))
        (kit / "ADDON.json").write_text(json.dumps(dict(engine=ver, sha256=e["sha256"], platform=platform_key(),
                                                        added=time.strftime("%Y-%m-%d %H:%M")), indent=1), encoding="utf-8")
        try:
            # App's Lua copy deliberately wins over the copy CI bundled in the kit (app and Lua ship together).
            from hypnomix.ardour import sync_studio_scripts
            sync_studio_scripts(kit)
        except Exception as ex:
            print(f"hypnomix: warning: could not sync Studio scripts into {kit}: {ex}", file=sys.stderr)
        if cancel and cancel():
            raise AddonError("cancelled: nothing was added")
        with _START_LOCK:
            if (final.exists() or final.is_symlink()) and (running() or _is_active_version(final)):
                raise AddonError("HypnoMix Studio is running: close the DAW view (or stop the engine there) first, then add it again.")
            JOB.update(status="installing")
            try:
                _swap(kit, final)
            except OSError as e:
                raise AddonError(f"Could not move HypnoMix Studio into place ({e.strerror or e}). Close any program using that folder and try again.") from e
            JOB.update(status="done")
    finally:
        _rm(stage)


def _swap(kit, final):
    """Put the checked kit at final in one step. A kit already there (a second add, or a damaged one) is moved aside first
    and put back if the new one cannot be placed."""
    from hypnomix.core import atomic
    if final.exists() or final.is_symlink():
        if running() or _is_active_version(final):
            raise AddonError("HypnoMix Studio is running: close the DAW view (or stop the engine there) first, then add it again.")
        old = final.with_name(f".old-{secrets.token_hex(4)}")
        atomic.replace(final, old)
        try:
            atomic.replace(kit, final)
        except OSError:
            try:
                atomic.replace(old, final)
            except OSError:
                pass
            raise
        _rm(old)
    else:
        atomic.replace(kit, final)


def start_install():
    """The app's click: add it in the background -> state() with the job running. Nothing when one is already running."""
    with _START_LOCK:
        if JOB["status"] in _BUSY:
            return state()
        if LOCK.locked() or _other_process_locked():
            raise AddonError("HypnoMix Studio is being added or removed right now: wait for it to finish.")
        e = entry()
        if not e:
            raise AddonError(unavailable_message())
        _CANCEL.clear()
        _INSTALL_DONE.clear()
        JOB.update(status="downloading", got=0, size=e["size"], error="")

    def run():
        try:
            install()
        except BaseException as exc:
            if JOB["status"] in _BUSY:
                JOB.update(status="error", error=str(exc) if isinstance(exc, AddonError) else f"adding HypnoMix Studio failed: {exc}")
        finally:
            _INSTALL_DONE.set()
    try:
        threading.Thread(target=run, daemon=True).start()
    except BaseException:
        _INSTALL_DONE.set()
        JOB.update(status="error", error="adding HypnoMix Studio failed: could not start background task")
        raise
    return state()


def cancel_install(wait=5.0):
    """Cooperatively cancel an in-flight download/install and wait briefly for cleanup -> state()."""
    if JOB.get("status") in _BUSY or LOCK.locked():
        _CANCEL.set()
        if wait and not _INSTALL_DONE.is_set():
            _INSTALL_DONE.wait(timeout=wait)
    return state()


# ---------------------------------------------------------------- removing it, and tidying old versions
def remove():
    """Remove every engine this add-on put on the computer -> state(). Refused, with one sentence, while the engine runs."""
    if running():                                                       # say the real reason first (checked again under the lock)
        raise AddonError("HypnoMix Studio is running: close the DAW view (or stop the engine there) first, then remove it.")
    if not LOCK.acquire(blocking=False):
        raise AddonError("HypnoMix Studio is being added or removed right now: wait for it to finish.")
    try:
        if not root().exists():
            if running():
                raise AddonError("HypnoMix Studio is running: close the DAW view (or stop the engine there) first, then remove it.")
            JOB.update(status="idle", got=0, size=0, error="")
            return state()
        with _addon_lock(create=False):
            if running():                                               # from any process: the app's own, or the marker another process left
                raise AddonError("HypnoMix Studio is running: close the DAW view (or stop the engine there) first, then remove it.")
            try:
                entries = list(root().iterdir())
            except OSError:
                entries = []
            for p in entries:
                if p.name == ".addon.lock":
                    continue
                if VERSION.fullmatch(p.name):
                    if p.is_dir() and not p.is_symlink() and _is_active_version(p):
                        continue
                    _rm(p)
                elif p.name.startswith(".incoming-"):
                    if p.is_dir() and not p.is_symlink() and _is_active_incoming(p):
                        continue
                    _rm(p)
                elif p.name.startswith((".old-", RUNFILE)):
                    _rm(p)
            JOB.update(status="idle", got=0, size=0, error="")
        try:
            root().rmdir()                                          # only when nothing else is in it
        except OSError:
            pass
    finally:
        LOCK.release()
    return state()


def _is_active_version(p):
    """True when version folder p holds a lock, installation marker, or active running marker."""
    try:
        for name in ("LOCK", ".lock", ".installing"):
            marker = p / name
            if marker.exists() or marker.is_symlink():
                return True
        for rf in p.iterdir():
            if not _is_runfile_name(rf.name):
                continue
            if rf.is_symlink():
                return True
            try:
                d = json.loads(rf.read_text(encoding="utf-8"))
                if isinstance(d, dict) and "pid" in d:
                    pid = _parse_pid(d.get("pid"))
                    if pid and _alive(pid):
                        return True
                else:
                    return True
            except (OSError, ValueError):
                return True
    except OSError:
        return True
    rp = os.path.normcase(os.path.realpath(str(p)))
    rp_prefix = rp.rstrip(os.sep) + os.sep
    for _, info in _live_root_runfiles(prune=False):
        prog = info.get("program")
        if prog:
            try:
                rq = os.path.normcase(os.path.realpath(prog))
                if rq == rp or rq.startswith(rp_prefix):
                    return True
            except OSError:
                pass
    try:
        from hypnomix.app import daw
        e = daw.ENGINE
        if e.mode == "engine" and e.proc is not None and e.proc.poll() is None:
            prog = _daw_engine_program(e)
            if prog:
                rq = os.path.normcase(os.path.realpath(str(prog)))
                if rq == rp or rq.startswith(rp_prefix):
                    return True
    except Exception:
        pass
    return False


def note_ran(prog):
    """The engine at prog reached READY. When it is the version this app names, the older versions are removed: they were
    kept only until the new one had run once; a NEWER version (added by a newer app) is never removed. Returns the versions
    removed. Never raises."""
    locked = False
    try:
        if not LOCK.acquire(blocking=False):
            return []
        locked = True
        if JOB.get("status") in _BUSY or not root().exists():
            return []
        if (root() / "LOCK").exists() or (root() / "LOCK").is_symlink():
            return []
        r = os.path.realpath(root())
        q = os.path.realpath(str(prog))
        r_norm = os.path.normcase(r).rstrip(os.sep) + os.sep
        if not os.path.normcase(q).startswith(r_norm):
            return []
        parts = Path(os.path.relpath(q, r)).parts
        if not parts:
            return []
        ver = parts[0]
        if not VERSION.fullmatch(ver):
            return []
        gone = []
        with _addon_lock(create=False):
            if ver == target_version():
                for p in root().iterdir():
                    # only OLDER versions: a newer one belongs to a newer app (someone who opened an older copy of HypnoMix
                    # must not lose the engine the newer app added)
                    try:
                        if (p.name != ver and VERSION.fullmatch(p.name) and _vkey(p.name) < _vkey(ver)
                                and p.is_dir() and not p.is_symlink()):
                            if _is_active_version(p):
                                continue
                            shutil.rmtree(p)
                            if not p.exists() and not p.is_symlink():
                                gone.append(p.name)
                    except Exception:
                        pass
        return gone
    except Exception:
        return []
    finally:
        if locked:
            try:
                LOCK.release()
            except Exception:
                pass


# ---------------------------------------------------------------- making an archive (the owner's side; nothing is uploaded)
def pack(kit, out):
    """Write the kit as one .tar.gz, the same bytes for the same kit: sorted entries, one fixed time, no owners, plain
    modes, no file name or time in the gzip header. The kit is checked first, the builder's own home path and login
    name included. -> dict(path, size, sha256, entries). AddonError when the kit is not fit."""
    kit, out = Path(kit), Path(out)
    why = kit_problems(kit, builder=True)
    if why:
        raise AddonError("; ".join(why))
    if out.exists():
        raise AddonError(f"{out} already exists: it is never overwritten")
    items = sorted(p.relative_to(kit).as_posix() for p in _files(kit))
    part = out.with_name(out.name + ".part")
    try:
        with open(part, "wb") as raw:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=9, mtime=0) as gz:
                with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as t:
                    for rel in items:
                        p = kit / rel
                        ti = tarfile.TarInfo(rel)
                        ti.mtime, ti.uid, ti.gid, ti.uname, ti.gname = FIXED_TIME, 0, 0, "", ""
                        if p.is_dir():
                            ti.type, ti.mode = tarfile.DIRTYPE, 0o755
                            t.addfile(ti)
                        else:
                            ti.type, ti.size = tarfile.REGTYPE, p.stat().st_size
                            ti.mode = 0o755 if p.stat().st_mode & 0o111 else 0o644
                            with open(p, "rb") as f:
                                t.addfile(ti, f)
        h = hashlib.sha256()
        with open(part, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
        os.replace(part, out)
    finally:
        if part.exists():
            part.unlink()
    return dict(path=str(out), size=out.stat().st_size, sha256=h.hexdigest(), entries=len(items))


# ---------------------------------------------------------------- the command
def _parser():
    ap = argparse.ArgumentParser(prog="hypnomix engine", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                 allow_abbrev=False)
    ap.add_argument("action", nargs="?", default="status", choices=["status", "install", "remove", "where"])
    ap.add_argument("--yes", action="store_true", help="really do it (install or remove); without it the command only reports")
    return ap


def _report(s):
    print(s["message"])
    print(f"  platform:   {s['platform'] or 'not one HypnoMix Studio is made for'}")
    print(f"  engine:     {s['version'] or 'none named'}   added: {', '.join(s['versions']) or 'none'}")
    print(f"  where:      {s['where']}")
    if s["running"]:
        print("  running:    yes (it cannot be removed or replaced until the DAW view is closed)")
    if s["available"]:
        print(f"  size:       {s['size_text']} (fetched once; checked against a SHA-256 fingerprint before it is used)")
    print(f"  {LICENCE}")


def main():
    a = _parser().parse_args()
    s = state()
    if a.action == "status":
        _report(s)
        print("Nothing was downloaded or changed.")
        return
    if a.action == "where":
        print(s["where"])
        return
    if a.action == "install":
        if not s["available"]:
            sys.exit(s["message"])
        if s["current"] and not a.yes:
            print(f"HypnoMix Studio {s['version']} is already added in {s['where']}. Nothing to do.")
            return
        e = entry()
        if not a.yes:
            from urllib.parse import urlsplit
            u = urlsplit(e["url"])
            print(f"Would add HypnoMix Studio {s['version']} ({s['size_text']}):")
            print(f"  fetch      https://{u.hostname}{u.path}")
            print(f"  check      SHA-256 {e['sha256']}")
            print(f"  into       {s['where']}")
            print(f"  {LICENCE}")
            print("Nothing was downloaded or changed. Run it again with --yes to add it.")
            return
        last = [-10]

        def say(what, got, total):
            pct = int(100 * got / total) if total else 0
            if pct >= last[0] + 10:
                last[0] = pct
                print(f"  downloading… {pct}%", flush=True)
        try:
            install(progress=say)
        except AddonError as ex:
            sys.exit(str(ex))
        print(f"HypnoMix Studio {s['version']} is added in {s['where']}.")
        return
    if not s["versions"]:                                           # remove
        print("HypnoMix Studio is not added: nothing to remove.")
        return
    if not a.yes:
        print(f"Would remove HypnoMix Studio ({', '.join(s['versions'])}) from {root()}."
              + (" The engine is running right now, so it would be refused: close the DAW view in the app first."
                 if s["running"] else " Close the DAW view in the app first: it is refused while the engine runs."))
        print("Nothing was changed. Run it again with --yes to remove it.")
        return
    try:
        remove()
    except AddonError as ex:
        sys.exit(str(ex))
    print("HypnoMix Studio is removed.")


if __name__ == "__main__":
    main()
