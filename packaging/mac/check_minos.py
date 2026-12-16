#!/usr/bin/env python3
"""Fail when any Mach-O under the given paths needs a newer macOS than --max-minos or lacks --arch.

  python3 packaging/mac/check_minos.py --max-minos 12.0 --arch x86_64 Hypnomix.app

Used by packaging/mac/build_dmg.sh so a Python wheel or binary bump cannot silently break
macOS 12 (Monterey) compatibility. Universal2 binaries (x86_64 + arm64) pass as long as the
requested architecture slice is present and its own minos is <= --max-minos.
"""
import argparse
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

MAGICS = (b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca")
_BUILD_VER = re.compile(r"cmd LC_BUILD_VERSION\n(?:.*\n){0,3}?\s*minos (\d+)\.(\d+)")
_OLD_MIN = re.compile(r"cmd LC_VERSION_MIN_MACOSX\n(?:.*\n){0,2}?\s*version (\d+)\.(\d+)")


def is_macho(path):
    try:
        with open(path, "rb") as f:
            return f.read(4) in MAGICS
    except OSError:
        return False


def iter_machos(paths, excludes=()):
    norm_ex = [Path(e).as_posix().strip("/") for e in (excludes or ()) if e]
    for raw in paths:
        root = Path(raw)
        items = [root] if root.is_file() else sorted(root.rglob("*"))
        for p in items:
            if not (p.is_file() and not p.is_symlink()):
                continue
            if norm_ex and root.is_dir():
                rel = p.relative_to(root).as_posix()
                if any(rel == ex or rel.startswith(ex + "/") for ex in norm_ex):
                    continue
            if is_macho(p):
                yield p


def parse_minos(otool_output):
    """Return highest (major, minor) minos found in otool -l output, or None."""
    found = []
    for m in _BUILD_VER.finditer(otool_output):
        found.append((int(m.group(1)), int(m.group(2))))
    for m in _OLD_MIN.finditer(otool_output):
        found.append((int(m.group(1)), int(m.group(2))))
    return max(found) if found else None


def read_archs(path):
    r = subprocess.run(["lipo", "-archs", str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout.split() if r.returncode == 0 else []


def read_minos(path, arch=None):
    cmd = ["otool"]
    if arch:
        cmd += ["-arch", arch]
    cmd += ["-l", str(path)]
    # otool prints the file's path first: decoded as UTF-8 whatever the build machine's locale (LC_ALL=C on CI)
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        return None
    return parse_minos(r.stdout)


def parse_version(text):
    parts = [int(x) for x in str(text).split(".")[:2]]
    if len(parts) == 1:
        parts.append(0)
    return tuple(parts)


def check_paths(paths, max_minos, arch=None, strict_single_arch=False, excludes=()):
    limit = parse_version(max_minos)
    counts, bad = Counter(), []
    for p in iter_machos(paths, excludes=excludes):
        ar = read_archs(p)
        if arch:
            if strict_single_arch and ar != [arch]:
                bad.append(f"{p}: archs {ar}, expected [{arch}]")
                continue
            if arch not in ar:
                bad.append(f"{p}: archs {ar}, missing {arch}")
                continue
        v = read_minos(p, arch=arch if arch in ar else None)
        counts["unknown" if v is None else f"{v[0]}.{v[1]}"] += 1
        if v is None:
            bad.append(f"{p}: no minimum macOS recorded")
        elif v > limit:
            bad.append(f"{p}: minos {v[0]}.{v[1]} > {max_minos}")
    return counts, bad


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--max-minos", required=True, help="highest allowed minimum macOS, e.g. 12.0")
    ap.add_argument("--arch", help="required architecture slice (arm64 or x86_64)")
    ap.add_argument("--strict-single-arch", action="store_true", help="reject universal2 binaries")
    ap.add_argument("--exclude", action="append", default=[], help="relative subpath(s) under checked directory to exclude")
    ap.add_argument("paths", nargs="+")
    args = ap.parse_args(argv)

    counts, bad = check_paths(args.paths, args.max_minos, arch=args.arch, strict_single_arch=args.strict_single_arch, excludes=args.exclude)
    total = sum(counts.values())
    dist = ", ".join(f"{k}: {n}" for k, n in sorted(counts.items(), key=lambda kv: (kv[0] == "unknown", kv[0])))
    print(f"{total} Mach-O files; minos {dist or 'none'}")
    if total == 0:
        print("no Mach-O files found", file=sys.stderr)
        return 1
    for item in bad:
        print(f"MINOS CHECK FAIL: {item}", file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
