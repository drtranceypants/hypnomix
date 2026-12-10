#!/usr/bin/env python3
"""Fetch, verify, and unpack a HypnoMix Studio engine kit for the DAW installer.

Usage:
  python3 packaging/fetch_engine_kit.py --platform darwin-arm64 --dest /path/to/engine
  python3 packaging/fetch_engine_kit.py --platform darwin-arm64 --dest /path/to/engine --kit /local/HypnomixEngine
  python3 packaging/fetch_engine_kit.py --platform darwin-arm64 --dest /path/to/engine --archive /local/engine.tar.gz

Reads the expected URL, SHA-256, and byte size from hypnomix/app/engine_addon.json. When the manifest
points at a draft GitHub release (HTTP 404 on unauthenticated HTTPS), falls back to `gh release download`
with GH_TOKEN / GITHUB_TOKEN if `gh` is installed. Refuses any archive whose SHA-256 does not match the
manifest, blocks path traversal or symlinks during extraction, and verifies COPYING, SOURCE.txt, and zero
builder home paths via hypnomix.app.engine_addon.kit_problems().
"""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from hypnomix.app import engine_addon as EA

_GH_REL_RE = re.compile(
    r"^https://github\.com/([^/]+/[^/]+)/releases/download/([^/]+)/([^/?#]+)$"
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_extract_tar(archive: Path, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    root_real = dest.resolve()
    count = 0
    total_bytes = 0
    with tarfile.open(archive, "r:*") as tf:
        for m in tf.getmembers():
            count += 1
            if count > EA.MAX_ENTRIES:
                raise RuntimeError(f"archive has more than {EA.MAX_ENTRIES} entries")
            if not (m.isdir() or m.isfile()):
                raise RuntimeError(f"refused non-regular archive entry: {m.name}")
            rel = Path(m.name)
            if rel.is_absolute() or ".." in rel.parts:
                raise RuntimeError(f"refused path traversal archive entry: {m.name}")
            target = (dest / rel).resolve()
            if target != root_real and root_real not in target.parents:
                raise RuntimeError(f"refused archive entry escaping destination: {m.name}")
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif m.isfile():
                total_bytes += m.size
                if total_bytes > EA.MAX_UNPACKED:
                    raise RuntimeError(f"unpacked archive exceeds {EA.MAX_UNPACKED} bytes")
                target.parent.mkdir(parents=True, exist_ok=True)
                src = tf.extractfile(m)
                if src is None:
                    raise RuntimeError(f"could not read archive member: {m.name}")
                with src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, length=1 << 20)
                if os.name != "nt":
                    mode = m.mode & 0o777
                    if mode:
                        os.chmod(target, mode)


def _download_archive(url: str, dest_file: Path, expected_size: int) -> None:
    if not str(url).startswith("https://"):
        raise RuntimeError(f"refused non-HTTPS engine URL: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "hypnomix-packaging"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r, open(dest_file, "wb") as out:
            got = 0
            limit = expected_size + EA.SLACK if expected_size > 0 else EA.MAX_UNPACKED
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                got += len(chunk)
                if got > limit:
                    raise RuntimeError(f"download exceeded size limit ({got} > {limit})")
                out.write(chunk)
        return
    except urllib.error.HTTPError as e:
        if e.code not in (403, 404):
            raise RuntimeError(f"HTTPS download failed ({e.code}) for {url}") from e
        # Draft GitHub releases return 404 to unauthenticated HTTPS; try authenticated `gh release download`.
        m = _GH_REL_RE.match(url)
        gh = shutil.which("gh")
        if not (m and gh and (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"))):
            raise RuntimeError(
                f"HTTPS download failed ({e.code}) for {url} (and no gh+GH_TOKEN available for draft release)"
            ) from e
        repo_slug, tag, asset = m.groups()
        print(f"   public URL returned {e.code}; fetching {asset} from {repo_slug}@{tag} via gh release download")
        env = dict(os.environ)
        if not env.get("GH_TOKEN") and env.get("GITHUB_TOKEN"):
            env["GH_TOKEN"] = env["GITHUB_TOKEN"]
        with tempfile.TemporaryDirectory(prefix="hx-gh-dl-") as td:
            r = subprocess.run(
                [gh, "release", "download", tag, "-R", repo_slug, "-p", asset, "-D", td],
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
                timeout=300,
            )
            if r.returncode != 0:
                raise RuntimeError(f"gh release download failed ({r.returncode}): {(r.stderr or r.stdout).strip()}")
            got_file = Path(td) / asset
            if not got_file.is_file():
                raise RuntimeError(f"gh release download did not produce {asset}")
            shutil.move(str(got_file), str(dest_file))


def _check_kit_or_fail(kit_dir: Path) -> None:
    problems = EA.kit_problems(kit_dir)
    if problems:
        shutil.rmtree(kit_dir, ignore_errors=True)
        raise RuntimeError("engine kit failed validation:\n  - " + "\n  - ".join(problems))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Fetch, verify, and unpack a HypnoMix Studio engine kit.")
    ap.add_argument("--platform", required=True, choices=["darwin-arm64", "darwin-x86_64", "windows-x64"])
    ap.add_argument("--dest", required=True, help="Destination directory for unpacked engine kit")
    ap.add_argument("--kit", default="", help="Use an existing unpacked engine kit directory instead of downloading")
    ap.add_argument("--archive", default="", help="Use a local .tar.gz archive instead of downloading")
    ap.add_argument("--allow-unlisted-archive", action="store_true", help="Skip manifest SHA-256 check for local dev --archive")
    args = ap.parse_args(argv)

    dest = Path(args.dest).resolve()
    if args.kit:
        src = Path(args.kit).resolve()
        if not src.is_dir():
            print(f"ERROR: engine kit folder not found: {src}", file=sys.stderr)
            return 1
        problems = EA.kit_problems(src)
        if problems:
            print("ERROR: local engine kit failed validation:\n  - " + "\n  - ".join(problems), file=sys.stderr)
            return 1
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest, symlinks=False)
        _check_kit_or_fail(dest)
        print(f"   staged verified local engine kit from {src} -> {dest}")
        return 0

    m = EA.manifest()
    entry = m["platforms"].get(args.platform)
    if not entry and not (args.archive and args.allow_unlisted_archive):
        print(f"ERROR: no engine archive entry in engine_addon.json for {args.platform}", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory(prefix="hx-engine-stage-") as td:
        if args.archive:
            arc = Path(args.archive).resolve()
            if not arc.is_file():
                print(f"ERROR: engine archive not found: {arc}", file=sys.stderr)
                return 1
        else:
            arc = Path(td) / Path(entry["url"]).name
            print(f"   fetching engine kit for {args.platform} ({entry['size'] / 1e6:.1f} MB)...")
            _download_archive(entry["url"], arc, entry["size"])

        if entry and not args.allow_unlisted_archive:
            got_sha = _sha256_file(arc)
            if got_sha != entry["sha256"]:
                print(
                    f"ERROR: SHA-256 mismatch for {arc.name}: got {got_sha}, expected {entry['sha256']}",
                    file=sys.stderr,
                )
                return 1
            got_size = arc.stat().st_size
            if got_size != entry["size"]:
                print(
                    f"ERROR: size mismatch for {arc.name}: got {got_size}, expected {entry['size']}",
                    file=sys.stderr,
                )
                return 1
            print(f"   SHA-256 verified ({got_sha[:16]}…, {got_size} bytes)")

        _safe_extract_tar(arc, dest)
        _check_kit_or_fail(dest)
        print(f"   unpacked and verified engine kit at {dest}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
