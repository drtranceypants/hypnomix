"""Remote Support (Tier 1 Read-Only Diagnostics + Tier 2 Ed25519-Signed Hotfixes).

Allows a user to opt into a 15-minute support session from Help -> Remote Support...
generating a one-time 6-character pairing code (e.g. HX-4K9-M2P) backed by the
hypnodaw.bradfieldenterprises.org Cloudflare Worker relay:

  - Tier 1 (Diagnostics): collects sanitized runtime state (engine state/backend/log,
    macOS audio device list, sanitized daw.json with secrets stripped, OS/arch, engine
    backend binary info, and the latest hypnomix-engine crash log tail).
  - Tier 2 (Signed Hotfix): polls for an Ed25519-signed hotfix bundle (verified locally
    against ``hypnomix.app.update.PUBLISHER_PUBLIC_KEY`` via ``_ed25519.verify``).
    Never applies automatically — presents the exact file list & summary to the user,
    backs up originals under ``~/.hypnomix/hotfix-backups/<id>/`` with 1-click revert,
    and writes only allowlisted relative paths inside the ``hypnomix`` package tree.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import os
import platform
import secrets
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from hypnomix.app import _ed25519, update as _update
from hypnomix.core import atomic, paths, report

DEFAULT_RELAY_URL = os.environ.get("HYPNOMIX_SUPPORT_URL") or "https://hypnodaw.bradfieldenterprises.org"
ALLOWED_ROOT_SUBDIRS = ("app", "core", "create", "ears", "engineer", "live", "logic", "project", "reaper", "session", "store", "studio", "workflow")
ALLOWED_EXTENSIONS = {".py", ".js", ".css", ".html", ".json"}
MAX_HOTFIX_FILES = 24
MAX_FILE_BYTES = 1024 * 1024  # 1 MB per file
HOTFIX_MAX_AGE = dt.timedelta(days=7)
HOTFIX_CLOCK_SLACK = dt.timedelta(days=1)   # the clocks of two computers are never the same

_SECRET_KEY_RE = re.compile(r"(token|secret|api[_-]?key|password|passwd|auth|cookie|bearer|private[_-]?key|cred)", re.I)
_SECRET_VAL_RE = re.compile(r"(sk-[A-Za-z0-9_-]{16,}|AIza[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]+)")


def sanitize_value(obj: Any, *, depth: int = 0, scrubber: Any = None) -> Any:
    """Recursively scrub keys, sign-ins, e-mail addresses and the home folder before uploading Tier 1 diagnostics."""
    if depth > 8:
        return "[truncated]"
    scrubber = scrubber or report.Scrubber(keep_names=True)      # hides the same things the problem reports hide
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            ks = str(k)
            if _SECRET_KEY_RE.search(ks):
                out[ks] = "[redacted]"
            else:
                out[ks] = sanitize_value(v, depth=depth + 1, scrubber=scrubber)
        return out
    if isinstance(obj, list):
        return [sanitize_value(item, depth=depth + 1, scrubber=scrubber) for item in obj[:200]]
    if isinstance(obj, str):
        return report.hide_secrets(_SECRET_VAL_RE.sub("[redacted]", obj), scrubber)
    return obj


def _safe_run(cmd: list[str], timeout: float = 8.0) -> str:
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
        out = (r.stdout or "").strip()
        err = (r.stderr or "").strip()
        return out if out else err
    except Exception as e:
        return f"(unavailable: {e})"


def _latest_engine_crash_excerpt() -> dict[str, Any] | None:
    """Return metadata + top 60 lines of the most recent hypnomix-engine crash log, if any."""
    candidates: list[Path] = []
    search_dirs = [
        Path.home() / "Library" / "Logs" / "DiagnosticReports",
        paths.HOME / "crashes",
    ]
    for d in search_dirs:
        if not d.is_dir():
            continue
        try:
            for p in d.iterdir():
                if p.is_file() and ("hypnomix" in p.name.lower() or "ardour" in p.name.lower()):
                    candidates.append(p)
        except OSError:
            continue
    dated: list[tuple[float, Path]] = []
    for p in candidates:
        try:                                # a report the system rotates away between the listing and here is skipped
            dated.append((p.stat().st_mtime, p))
        except OSError:
            continue
    if not dated:
        return None
    mtime, newest = max(dated, key=lambda t: t[0])
    try:
        raw = newest.read_text(encoding="utf-8", errors="replace")
        lines = raw.splitlines()[:60]
        return {
            "file": newest.name,
            "mtime": dt.datetime.fromtimestamp(mtime, tz=dt.timezone.utc).isoformat(),
            "excerpt": sanitize_value("\n".join(lines)[:8000]),
        }
    except OSError:
        return None


# A 24-hour Live Help session sends diagnostics every 15 s. The slow, system-wide parts (system_profiler, a fresh
# Core Audio device scan) run only on a full collection: when the session opens, on a manual refresh or bug report,
# and every FULL_DIAG_EVERY seconds from the background stream, so a day-long session does not keep the CPU busy.
STREAM_DIAG_EVERY = 15.0
FULL_DIAG_EVERY = 600.0


def collect_diagnostics(engine: Any = None, full: bool = True) -> dict[str, Any]:
    """Collect a Tier 1 read-only diagnostics bundle (strictly sanitized). full=False skips the slow system scans."""
    from hypnomix.app import daw_audio

    diag: dict[str, Any] = {
        "collected_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "app_version": _update.current(),
        "install_kind": _update.kind() or "source",
        "platform": sys.platform,
        "arch": platform.machine(),
        "os_version": platform.platform(),
        "python_version": sys.version.split()[0],
        "full": bool(full),
    }

    if not full:
        pass
    elif sys.platform == "darwin":
        diag["sw_vers"] = _safe_run(["sw_vers"], timeout=4.0)
        diag["audio_devices"] = daw_audio.list_system_audio_devices(refresh=True)
        diag["system_profiler_audio"] = _safe_run(["/usr/sbin/system_profiler", "SPAudioDataType"], timeout=10.0)[:16000]
        # Check bundled engine backend binaries if running inside Hypnomix.app
        try:
            root = _update.app_root()
            backends_dir = root / "Contents" / "Resources" / "engine" / "lib" / "backends"
            if backends_dir.is_dir():
                files = sorted(str(p) for p in backends_dir.iterdir() if p.is_file())
                diag["engine_backends"] = _safe_run(["file", *files], timeout=5.0) if files else "(empty)"
        except Exception:
            pass
    else:
        diag["audio_devices"] = daw_audio.list_system_audio_devices(refresh=True)

    # Sanitized daw.json
    try:
        conf_p = daw_audio.conf_path()
        if conf_p.is_file():
            diag["daw_json"] = sanitize_value(atomic.load_json(conf_p, {}, warn=False))
    except Exception:
        pass

    # Live engine status + last 120 log lines
    if engine is not None:
        try:
            st = engine.status() if callable(getattr(engine, "status", None)) else {}
            log_lines = list(st.get("log") or [])[-120:] if isinstance(st, dict) else []
            diag["engine"] = sanitize_value({
                "state": st.get("state") if isinstance(st, dict) else getattr(engine, "state", None),
                "mode": st.get("mode") if isinstance(st, dict) else getattr(engine, "mode", None),
                "connected": st.get("connected") if isinstance(st, dict) else False,
                "backend": st.get("backend") if isinstance(st, dict) else getattr(engine, "backend", ""),
                "dummy": bool(getattr(engine, "dummy", False)),
                "error": st.get("error") if isinstance(st, dict) else getattr(engine, "error", ""),
                "notice": st.get("notice") if isinstance(st, dict) else getattr(engine, "notice", ""),
                "active_output_device": getattr(engine, "_active_output_device", ""),
                "log_tail": log_lines,
            })
        except Exception as e:
            diag["engine"] = {"error": f"could not inspect engine: {e}"}

    # Active / recent DAW import jobs (so stuck or slow .als imports are immediately visible)
    try:
        from hypnomix.app import daw as _daw
        with _daw.IMPORT_LOCK:
            jobs = list(_daw.IMPORT_JOBS.values())[-5:]
        diag["import_jobs"] = sanitize_value([
            {
                "job": j.get("job"),
                "state": j.get("state"),
                "name": j.get("name"),
                "mode": j.get("mode"),
                "stage": j.get("stage"),
                "step": j.get("step"),
                "total": j.get("total"),
                "detail": j.get("detail"),
                "error": j.get("error"),
                "elapsed_s": max(0, int(time.time() - j["started"])) if j.get("started") else 0,
            }
            for j in jobs
        ])
    except Exception:
        pass

    crash = _latest_engine_crash_excerpt()
    if crash:
        diag["latest_crash"] = crash

    return sanitize_value(diag)


# ---------------------------------------------------------------- Tier 2: Ed25519-signed hotfix engine


def validate_hotfix_relpath(relpath: str) -> str:
    """Validate that a hotfix file path is strictly inside allowed hypnomix/ subdirs with safe extensions."""
    raw = str(relpath or "").replace("\\", "/").strip()
    if not raw or raw.startswith("/") or ".." in raw.split("/"):
        raise ValueError(f"disallowed hotfix path: {relpath!r}")
    parts = [p for p in raw.split("/") if p]
    if len(parts) < 2:
        raise ValueError(f"hotfix path must be inside a package subdir: {relpath!r}")
    if parts[0] == "hypnomix":
        parts = parts[1:]
    if len(parts) < 2 or parts[0] not in ALLOWED_ROOT_SUBDIRS:
        raise ValueError(f"hotfix path outside allowed subdirectories: {relpath!r}")
    if any(p in (".", "..") or p.startswith(".") for p in parts):
        raise ValueError(f"invalid path segment in hotfix: {relpath!r}")
    ext = Path(parts[-1]).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(f"disallowed file extension in hotfix: {ext!r}")
    return "/".join(parts)


def build_signed_hotfix_bundle(
    files_map: dict[str, bytes],
    *,
    summary: str,
    private_seed_hex: str,
    min_version: str = "",
) -> dict[str, Any]:
    """Create and Ed25519-sign a Tier 2 hotfix bundle (used by tools/support_cli.py)."""
    if not files_map or len(files_map) > MAX_HOTFIX_FILES:
        raise ValueError(f"hotfix must contain 1..{MAX_HOTFIX_FILES} files")
    seed = bytes.fromhex(private_seed_hex.strip())
    if len(seed) != 32:
        raise ValueError("Ed25519 private seed must be 32 bytes (64 hex chars)")

    manifest_files: list[dict[str, Any]] = []
    encoded_files: dict[str, str] = {}
    for raw_path in sorted(files_map.keys()):
        rel = validate_hotfix_relpath(raw_path)
        data = files_map[raw_path]
        if not isinstance(data, (bytes, bytearray)) or len(data) > MAX_FILE_BYTES:
            raise ValueError(f"{rel}: file exceeds {MAX_FILE_BYTES} byte limit")
        digest = hashlib.sha256(data).hexdigest()
        manifest_files.append({"path": rel, "sha256": digest, "size": len(data)})
        encoded_files[rel] = base64.b64encode(data).decode("ascii")

    manifest = {
        "schema": "hypnomix-hotfix-v1",
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "summary": str(summary or "Remote support hotfix").strip()[:240],
        "min_version": str(min_version or "").strip()[:32],
        "files": manifest_files,
    }
    manifest_json = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
    sig = _ed25519.sign(seed, manifest_json.encode("utf-8"))
    return {
        "manifest_json": manifest_json,
        "signature_hex": sig.hex(),
        "files": encoded_files,
    }


def verify_hotfix_bundle(
    bundle: dict[str, Any],
    *,
    public_key_hex: str | None = None,
) -> tuple[bool, str, dict[str, Any] | None]:
    """Verify Ed25519 signature, path allowlist, and SHA-256 digests of a Tier 2 hotfix bundle."""
    if not isinstance(bundle, dict):
        return False, "hotfix bundle must be a JSON object", None
    manifest_json = bundle.get("manifest_json")
    sig_hex = str(bundle.get("signature_hex") or "").strip()
    files_b64 = bundle.get("files")
    if not isinstance(manifest_json, str) or not sig_hex or not isinstance(files_b64, dict):
        return False, "hotfix bundle is missing manifest_json, signature_hex, or files", None

    pub_hex = (public_key_hex or _update.PUBLISHER_PUBLIC_KEY).strip()
    try:
        pubkey = bytes.fromhex(pub_hex)
        sig = bytes.fromhex(sig_hex)
    except ValueError:
        return False, "invalid hex in public key or signature", None

    if len(pubkey) != 32 or len(sig) != 64:
        return False, "invalid Ed25519 key or signature length", None
    if not _ed25519.verify(pubkey, manifest_json.encode("utf-8"), sig):
        return False, "Ed25519 signature verification failed — refusing untrusted hotfix", None

    try:
        manifest = json.loads(manifest_json)
    except json.JSONDecodeError as e:
        return False, f"invalid manifest JSON: {e}", None

    if not isinstance(manifest, dict) or manifest.get("schema") != "hypnomix-hotfix-v1":
        return False, "unsupported hotfix schema", None

    # A signature never runs out, so an old repair could be sent again years later and put old files back.
    need = str(manifest.get("min_version") or "").strip()
    if need and _update.vkey(need) > _update.vkey(_update.current()):
        return False, f"this repair needs version {need} or newer; update the app first", None
    try:
        made = dt.datetime.fromisoformat(str(manifest.get("created_at") or "").replace("Z", "+00:00"))
        age = dt.datetime.now(dt.timezone.utc) - (made if made.tzinfo else made.replace(tzinfo=dt.timezone.utc))
    except (ValueError, OverflowError):
        return False, "this repair does not say when it was made", None
    if age > HOTFIX_MAX_AGE:
        return False, f"this repair is more than {HOTFIX_MAX_AGE.days} days old; ask for a new one", None
    if age < -HOTFIX_CLOCK_SLACK:
        return False, "this repair is dated in the future; check the date and time of this computer", None

    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries or len(entries) > MAX_HOTFIX_FILES:
        return False, "hotfix manifest has invalid file list", None

    verified_files: dict[str, bytes] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            return False, "invalid manifest entry", None
        try:
            rel = validate_hotfix_relpath(str(entry.get("path") or ""))
        except ValueError as e:
            return False, str(e), None
        if rel not in files_b64 or not isinstance(files_b64[rel], str):
            return False, f"missing payload for {rel}", None
        try:
            raw = base64.b64decode(files_b64[rel], validate=True)
        except Exception:
            return False, f"corrupt base64 payload for {rel}", None
        if len(raw) > MAX_FILE_BYTES:
            return False, f"{rel} exceeds max file size", None
        if hashlib.sha256(raw).hexdigest() != str(entry.get("sha256") or "").lower():
            return False, f"SHA-256 mismatch for {rel}", None
        verified_files[rel] = raw

    return True, "", {
        "summary": str(manifest.get("summary") or "Verified hotfix"),
        "created_at": str(manifest.get("created_at") or ""),
        "files": [{"path": k, "size": len(v)} for k, v in verified_files.items()],
        "_payload": verified_files,
    }


def package_root() -> Path:
    """Resolve the active ``hypnomix`` package directory (works in both installed app and source checkout)."""
    return Path(__file__).resolve().parents[1]


def backup_base_dir() -> Path:
    return paths.HOME / "hotfix-backups"


def list_hotfix_backups(backup_root: Path | None = None) -> list[dict[str, Any]]:
    root = Path(backup_root) if backup_root is not None else backup_base_dir()
    if not root.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for d in sorted(root.iterdir(), reverse=True):
        mf = d / "backup-manifest.json"
        if d.is_dir() and mf.is_file():
            meta = atomic.load_json(mf, {}, warn=False)
            if isinstance(meta, dict):
                meta.setdefault("id", d.name)
                out.append(meta)
    return out


def apply_hotfix_bundle(
    bundle: dict[str, Any],
    *,
    target_root: Path | None = None,
    backup_root: Path | None = None,
    public_key_hex: str | None = None,
) -> dict[str, Any]:
    """Verify signature, back up originals, and atomically apply a Tier 2 hotfix bundle."""
    ok, err, parsed = verify_hotfix_bundle(bundle, public_key_hex=public_key_hex)
    if not ok or parsed is None:
        raise ValueError(err or "hotfix verification failed")

    pkg_root = (Path(target_root) if target_root is not None else package_root()).resolve()
    b_root = Path(backup_root) if backup_root is not None else backup_base_dir()
    backup_id = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    b_dir = b_root / backup_id
    suffix = 2
    while b_dir.exists():
        b_dir = b_root / f"{backup_id}-{suffix}"
        suffix += 1
    b_dir.mkdir(parents=True, exist_ok=True)

    payload: dict[str, bytes] = parsed["_payload"]
    # Pre-validate ALL target paths and symlinks before touching disk
    validated: list[tuple[str, Path, bytes]] = []
    for rel, content in payload.items():
        dest = (pkg_root / rel).resolve()
        if pkg_root not in dest.parents:
            raise ValueError(f"path escape blocked: {rel}")
        if dest.is_symlink():
            raise ValueError(f"refusing to overwrite symlink: {rel}")
        validated.append((rel, dest, content))

    backup_records: list[dict[str, Any]] = []
    applied: list[str] = []
    try:
        for rel, dest, content in validated:
            existed = dest.is_file()
            if existed:
                b_file = b_dir / rel
                b_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, b_file)
            backup_records.append({"path": rel, "existed": existed})

            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(f".{dest.name}.{secrets.token_hex(4)}.hotfix.tmp")
            try:
                tmp.write_bytes(content)
                os.replace(tmp, dest)
            except BaseException:
                tmp.unlink(missing_ok=True)
                raise
            applied.append(rel)

            # Clear stale bytecode cache for patched .py files
            if dest.suffix == ".py":
                pycache = dest.parent / "__pycache__"
                if pycache.is_dir():
                    for pyc in pycache.glob(f"{dest.stem}.*.pyc"):
                        try:
                            pyc.unlink()
                        except OSError:
                            pass
    except BaseException:
        # Roll back any already-applied files so a mid-loop failure never leaves a half-patched app
        for rec in reversed(backup_records):
            rel = rec["path"]
            dest = (pkg_root / rel).resolve()
            if rec["existed"]:
                b_file = b_dir / rel
                if b_file.is_file():
                    try:
                        shutil.copy2(b_file, dest)
                    except OSError:
                        pass
            else:
                try:
                    dest.unlink(missing_ok=True)
                except OSError:
                    pass
        raise

    atomic.write_json(b_dir / "backup-manifest.json", {
        "id": b_dir.name,
        "applied_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "summary": parsed["summary"],
        "files": backup_records,
    })
    return {"ok": True, "backup_id": b_dir.name, "summary": parsed["summary"], "applied_files": applied}


def revert_last_hotfix(
    *,
    target_root: Path | None = None,
    backup_root: Path | None = None,
) -> dict[str, Any]:
    """Restore the most recently applied hotfix backup atomically."""
    pkg_root = (Path(target_root) if target_root is not None else package_root()).resolve()
    b_root = Path(backup_root) if backup_root is not None else backup_base_dir()
    backups = list_hotfix_backups(b_root)
    if not backups:
        raise ValueError("no hotfix backup found to revert")

    latest = backups[0]
    b_dir = b_root / str(latest["id"])
    restored: list[str] = []
    for rec in latest.get("files") or []:
        rel = validate_hotfix_relpath(str(rec.get("path") or ""))
        dest = (pkg_root / rel).resolve()
        if pkg_root not in dest.parents:
            raise ValueError(f"path escape blocked on revert: {rel}")
        if rec.get("existed"):
            src = b_dir / rel
            if not src.is_file():
                raise ValueError(f"backup file missing: {rel}")
            tmp = dest.with_name(f".{dest.name}.revert.tmp")
            shutil.copy2(src, tmp)
            os.replace(tmp, dest)
        else:
            if dest.exists():
                dest.unlink()
        restored.append(rel)
        if dest.suffix == ".py":
            pycache = dest.parent / "__pycache__"
            if pycache.is_dir():
                for pyc in pycache.glob(f"{dest.stem}.*.pyc"):
                    try:
                        pyc.unlink()
                    except OSError:
                        pass

    shutil.rmtree(b_dir, ignore_errors=True)
    return {"ok": True, "reverted_id": latest["id"], "restored_files": restored}


# ---------------------------------------------------------------- Live Support Session Manager

# Relay answers that mean this session is over for good (closed by the helper, expired, or its code or host token no
# longer accepted): the session is cleared locally instead of being retried every few seconds for the rest of the day.
_SESSION_GONE = ("(401)", "(403)", "(404)", "(410)")


def _session_gone(e: BaseException) -> bool:
    return any(c in str(e) for c in _SESSION_GONE)


_HTTP_HINTS = {
    401: "the support session's key was not accepted",
    403: "the support session was refused (it ended, or its code is no longer valid)",
    404: "the support session was not found (it may have expired)",
    410: "the support session has ended",
    413: "what was sent was too large for the support relay",
    429: "the support relay is busy; try again in a minute",
}


class _SameHostRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect is followed only to the same scheme and host: the session's host token (a request header) is never
    sent on to another server."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        from urllib.parse import urljoin, urlsplit
        a, b = urlsplit(req.full_url), urlsplit(urljoin(req.full_url, newurl))
        if (a.scheme, (a.hostname or "").lower(), a.port) != (b.scheme, (b.hostname or "").lower(), b.port):
            raise urllib.error.HTTPError(req.full_url, code, "the support relay redirected to another server, so it was not followed",
                                         headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_SameHostRedirects())


class SupportSession:
    """Manages an active opt-in Remote Support session on the user's machine."""

    def __init__(self, relay_url: str | None = None):
        self.relay_url = (relay_url or DEFAULT_RELAY_URL).rstrip("/")
        self._lock = threading.RLock()
        self.active = False
        self.code = ""
        self.display_code = ""
        self.host_token = ""
        self.expires_at = 0.0
        self.pending_bundle: dict[str, Any] | None = None
        self.pending_preview: dict[str, Any] | None = None
        self.last_error = ""
        self.mode = "15m"
        self._engine: Any = None
        self._event_queue: list[dict[str, str]] = []
        self._stream_thread: threading.Thread | None = None
        self._stream_code = ""
        self._restored = False

    @staticmethod
    def _session_file() -> Path:
        return paths.HOME / "support_session.json"

    def _save_persisted(self) -> None:
        p = self._session_file()
        if not self.active or self.mode != "24h" or not self.code or not self.host_token:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
            return
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            data = json.dumps({
                "code": self.code,
                "display_code": self.display_code,
                "host_token": self.host_token,
                "expires_at": self.expires_at,
                "mode": self.mode,
            })
            # the host token is a secret: the file is made owner-only before anything is written into it
            tmp = p.with_name(p.name + ".tmp")
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(data)
                os.chmod(tmp, 0o600)
                os.replace(tmp, p)
            except Exception:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
        except Exception:
            pass

    def restore_if_active(self, engine: Any = None) -> None:
        """Auto-resume an active 24h Live Support session across app restarts."""
        with self._lock:
            if engine is not None:
                self._engine = engine
            if self._restored or self.active:
                return
            self._restored = True
            p = self._session_file()
            if not p.is_file():
                return
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                exp = float(d.get("expires_at") or 0)
                if exp <= time.time() + 15 or not d.get("code") or not d.get("host_token"):
                    p.unlink(missing_ok=True)
                    return
                self.active = True
                self.code = str(d["code"])
                self.display_code = str(d.get("display_code") or self.code)
                self.host_token = str(d["host_token"])
                self.expires_at = exp
                self.mode = str(d.get("mode") or "24h")
                self._ensure_streamer()
            except Exception:
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass

    def record_event(self, level: str, source: str, message: str) -> None:
        """Queue a sanitized live log or bug event for streaming when a session is active."""
        with self._lock:
            if not self.active or not self.code:
                return
            ev = {
                "ts": dt.datetime.now(dt.timezone.utc).isoformat(),
                "level": str(level or "info")[:16],
                "source": str(source or "app")[:32],
                "message": str(sanitize_value(str(message or "")))[:1000],
            }
            self._event_queue.append(ev)
            if len(self._event_queue) > 200:
                self._event_queue = self._event_queue[-200:]

    def flush_events(self) -> int:
        with self._lock:
            if not self.active or not self.code or not self._event_queue:
                return 0
            batch = self._event_queue[:100]
            self._event_queue = self._event_queue[100:]
            hdrs = self._auth_headers()
            code = self.code
        try:
            self._http("POST", f"/api/support/logs?code={code}", {"events": batch}, headers=hdrs)
            return len(batch)
        except RuntimeError as e:
            if _session_gone(e):
                with self._lock:
                    if self.code == code:
                        self._clear_local()
            return 0
        except Exception:
            return 0

    def _ensure_streamer(self) -> None:
        # a streamer left from a replaced session stops by itself (its code no longer matches): start one for this code
        if self._stream_thread is not None and self._stream_thread.is_alive() and self._stream_code == self.code:
            return
        self._stream_code = self.code
        t = threading.Thread(target=self._stream_loop, args=(self.code,), name="hypnomix-support-stream", daemon=True)
        self._stream_thread = t
        t.start()

    def _stream_loop(self, code: str = "") -> None:
        last_diag = time.time()            # open() / restore just ran (or will run) a full collection
        last_full = time.time()
        code = code or self.code
        while True:
            time.sleep(5.0)
            with self._lock:
                if not self.active or not self.code or self.code != code:
                    return                 # closed, or a new session has its own streamer
                if time.time() > self.expires_at:
                    self._clear_local()
                    return
                eng = self._engine
            try:
                self.flush_events()
                now = time.time()
                if now - last_diag >= STREAM_DIAG_EVERY:
                    last_diag = now
                    full = now - last_full >= FULL_DIAG_EVERY
                    if full:
                        last_full = now
                    self.refresh_diagnostics(engine=eng, full=full)
            except RuntimeError as e:
                # the relay ended the session (closed by the helper, expired there, or a stale code after a restart):
                # stop here instead of calling it every few seconds for the rest of the day
                if _session_gone(e):
                    with self._lock:
                        if self.code == code:
                            self._clear_local()
                    return
            except Exception:
                pass

    def _http(self, method: str, path: str, body: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> dict[str, Any]:
        url = f"{self.relay_url}{path}"
        hdrs = {"User-Agent": f"HypnoDAW/{_update.current()}", "Accept": "application/json"}
        if headers:
            hdrs.update(headers)
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with _OPENER.open(req, timeout=15) as resp:
                out = json.loads(resp.read(8 << 20).decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            raw, msg = "", ""
            try:
                raw = (e.read(64 << 10) if e.fp is not None else b"").decode("utf-8", errors="replace")
                j = json.loads(raw)
                msg = str(j.get("error") or "") if isinstance(j, dict) else ""
            except Exception:
                msg = ""
            if not msg:                    # an HTML error page (a proxy, Cloudflare) is not shown whole
                msg = (_HTTP_HINTS.get(e.code) or (str(e.reason or e) if 300 <= e.code < 400 else None)
                       or ("the support relay had a problem" if e.code >= 500 else (raw.strip() or str(e.reason or e))))
            raise RuntimeError(f"Support relay error ({e.code}): {msg[:300]}") from e
        except Exception as e:
            raise RuntimeError(f"Could not reach support relay: {e}") from e
        if not isinstance(out, dict):
            raise RuntimeError("Support relay error: the relay sent an answer this app cannot read")
        return out

    def _auth_headers(self) -> dict[str, str]:
        return {"X-Support-Code": self.code, "X-Support-Host-Token": self.host_token}

    def open(self, engine: Any = None, mode: str = "15m") -> dict[str, Any]:
        req_mode = "24h" if str(mode or "").strip().lower() in ("24h", "24", "live", "extended") else "15m"
        with self._lock:
            self._engine = engine
            old = (self._auth_headers(), self.code) if self.active and self.code else None
        if old:                            # a new code replaces the old one: end the old one on the relay too
            try:
                self._http("POST", f"/api/support/close?code={old[1]}", {}, headers=old[0])
            except Exception:
                pass
        # the relay call runs without the lock, so status() and the stream never wait up to 15 s behind it
        res = self._http("POST", "/api/support/open", {
            "app_version": _update.current(),
            "platform": sys.platform,
            "arch": platform.machine(),
            "mode": req_mode,
        })
        if not res.get("code") or not res.get("host_token"):
            raise RuntimeError("Support relay error: the relay did not give a session code; try again in a minute")
        with self._lock:
            self.active = True
            self.code = str(res["code"])
            self.display_code = str(res.get("display_code") or self.code)
            self.host_token = str(res["host_token"])
            self.expires_at = time.time() + float(res.get("expires_in") or (86400 if req_mode == "24h" else 900))
            self.mode = str(res.get("mode") or req_mode)
            self.pending_bundle = None
            self.pending_preview = None
            self.last_error = ""
            self._event_queue.clear()
            self._save_persisted()
            self._ensure_streamer()
        self.refresh_diagnostics(engine=engine)
        return self.status()

    def refresh_diagnostics(self, engine: Any = None, full: bool = True) -> dict[str, Any]:
        with self._lock:
            if not self.active or not self.code:
                raise RuntimeError("No active support session")
            hdrs = self._auth_headers()
            code = self.code
        diag = collect_diagnostics(engine=engine, full=full)
        try:
            self._http("POST", f"/api/support/diagnostics?code={code}", diag, headers=hdrs)
        except RuntimeError as e:
            if "(413)" not in str(e):
                raise
            for k in ("system_profiler_audio", "engine_backends", "latest_crash", "daw_json"):
                diag.pop(k, None)
            eng = diag.get("engine")
            if isinstance(eng, dict) and isinstance(eng.get("log_tail"), list):
                eng["log_tail"] = eng["log_tail"][-30:]
            diag["trimmed"] = True
            self._http("POST", f"/api/support/diagnostics?code={code}", diag, headers=hdrs)
        return self.status()

    def poll(self) -> dict[str, Any]:
        with self._lock:
            if not self.active or not self.code:
                return self.status()
            if time.time() > self.expires_at:
                self._clear_local()
                return self.status()
            hdrs = self._auth_headers()
            code = self.code
        try:
            res = self._http("GET", f"/api/support/poll?code={code}", headers=hdrs)
        except RuntimeError as e:
            with self._lock:
                self.last_error = str(e)
                if _session_gone(e) and self.code == code:
                    self._clear_local()
            return self.status()

        raw_patch = res.get("hotfix")
        with self._lock:
            self.last_error = ""
            if raw_patch:
                ok, err, parsed = verify_hotfix_bundle(raw_patch)
                if ok and parsed:
                    self.pending_bundle = raw_patch
                    self.pending_preview = {
                        "summary": parsed["summary"],
                        "created_at": parsed["created_at"],
                        "files": parsed["files"],
                        "verified": True,
                    }
                else:
                    self.pending_bundle = None
                    self.pending_preview = None
                    self.last_error = f"Blocked unverified hotfix: {err}"
            else:
                self.pending_bundle = None
                self.pending_preview = None
        return self.status()

    def approve_and_apply(self) -> dict[str, Any]:
        with self._lock:
            if not self.active or not self.pending_bundle:
                raise RuntimeError("No verified pending hotfix to apply")
            bundle = self.pending_bundle
            hdrs = self._auth_headers()
            code = self.code
        result = apply_hotfix_bundle(bundle)
        with self._lock:
            self.pending_bundle = None
            self.pending_preview = None
        try:
            self._http("POST", f"/api/support/status?code={code}", {
                "status": "applied",
                "detail": f"Applied {len(result['applied_files'])} file(s): {', '.join(result['applied_files'])}",
                "clear_patch": True,
            }, headers=hdrs)
        except Exception:
            pass
        return {**self.status(), **result}

    def decline(self) -> dict[str, Any]:
        with self._lock:
            if not self.active or not self.code:
                return self.status()
            hdrs = self._auth_headers()
            code = self.code
            self.pending_bundle = None
            self.pending_preview = None
        try:
            self._http("POST", f"/api/support/status?code={code}", {
                "status": "declined",
                "detail": "User declined hotfix",
                "clear_patch": True,
            }, headers=hdrs)
        except Exception:
            pass
        return self.status()

    def close(self) -> dict[str, Any]:
        with self._lock:
            was_active = self.active and bool(self.code)
            hdrs = self._auth_headers()
            code = self.code
            self._clear_local()
        if was_active:
            try:
                self._http("POST", f"/api/support/close?code={code}", {}, headers=hdrs)
            except Exception:
                pass
        return self.status()

    def _clear_local(self) -> None:
        self.active = False
        self.code = ""
        self.display_code = ""
        self.host_token = ""
        self.expires_at = 0.0
        self.mode = "15m"
        self.pending_bundle = None
        self.pending_preview = None
        self._event_queue.clear()
        self._save_persisted()

    def status(self) -> dict[str, Any]:
        with self._lock:
            if self.active and time.time() > self.expires_at:
                self._clear_local()
            backups = list_hotfix_backups()
            return {
                "ok": True,
                "active": self.active,
                "code": self.code,
                "display_code": self.display_code,
                "mode": self.mode,
                "expires_in": max(0, int(self.expires_at - time.time())) if self.active else 0,
                "pending_hotfix": self.pending_preview,
                "has_backup": bool(backups),
                "latest_backup": backups[0] if backups else None,
                "error": self.last_error,
            }


SESSION = SupportSession()
