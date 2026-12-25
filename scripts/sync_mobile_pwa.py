#!/usr/bin/env python3
"""Copy the phone page (the HypnoDAW Mobile Companion) into the app, so every install has it without the internet.

The page is written in the collab site's own repository (sites/hypnomix-collab/public). The app serves the copy in
hypnomix/app/daw/mobile/. Edit the site, never the copy, then run this and commit both.

    python scripts/sync_mobile_pwa.py              copy, remove what no longer belongs, check the result
    python scripts/sync_mobile_pwa.py --check      change nothing; exit 1 when the copy is damaged or out of date

The site is looked for in --source, then HYPNOMIX_COLLAB_SITE, then an ai-producer checkout beside this repository.
Where there is none (an ordinary clone, the CI runners), --check still checks that the copy is complete and sound, and
says that it could not compare it with the site. With --source or HYPNOMIX_COLLAB_SITE set, a missing site is an error.

Exit codes: 0 in order, 1 out of date or damaged, 2 the site (or a file in it) is missing.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEST = REPO / "hypnomix" / "app" / "daw" / "mobile"
SITE_ENV = "HYPNOMIX_COLLAB_SITE"

# Exactly what the phone page needs. The site's desktop page (index.html, styles.css, js/app.js) stays on the site.
FILES = (
    "mobile.html",
    "mobile.css",
    "mobile.js",
    "manifest.json",
    "sw.js",
    "icons/icon-192.png",
    "icons/icon-192.svg",
    "icons/icon-512.png",
    "icons/icon-512.svg",
    "js/audio-engine.js",
    "js/collab-api.js",
    "js/offline-queue.js",
    "js/recorder-worklet.js",
    "js/wav-encoder.js",
)
PNG = b"\x89PNG\r\n\x1a\n"
IGNORED = {".DS_Store", "Thumbs.db", "desktop.ini"}         # left by a file manager, not by us

_EXTERNAL = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//|#)", re.I)
_JS_IMPORT = re.compile(r"""(?:\bimport\s*(?:[\w*{}\s,$]+?\bfrom\s*)?|\bexport\s+[\w*{}\s,$]+?\bfrom\s*|\bimport\s*\(\s*)["'](\.{1,2}/[^"']+)["']""")
_JS_LOAD = re.compile(r"""(?:new\s+URL|\.register|addModule|importScripts)\(\s*["'](\.{1,2}/[^"']+)["']""")
_SHELL = re.compile(r"SHELL_ASSETS\s*=\s*\[(.*?)\]", re.S)


class SyncError(Exception):
    """The site, or a file the page needs, is not there."""


def find_source(given=None):
    """The site's public folder, or None. A place that was named on purpose must be right."""
    named = given or os.environ.get(SITE_ENV)
    if named:
        base = Path(named).expanduser()
        for d in (base, base / "public"):
            if (d / "mobile.html").is_file():
                return d
        raise SyncError(f"no mobile.html in {base} or its public folder")
    for parent in list(REPO.parents)[:3]:
        d = parent / "ai-producer" / "sites" / "hypnomix-collab" / "public"
        if (d / "mobile.html").is_file():
            return d
    return None


class _Refs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        url = a.get("href") if tag == "link" else a.get("src") if tag in ("script", "img", "audio", "source") else None
        if url:
            self.found.append(url)


def html_refs(text):
    """The files a page asks for with <script>, <link>, <img> and the like; addresses elsewhere are left out."""
    p = _Refs()
    p.feed(text)
    return [u for u in p.found if not _EXTERNAL.match(u)]


def js_refs(text):
    """The files a script imports, registers or loads by a plain relative name."""
    return [m.group(1) for rx in (_JS_IMPORT, _JS_LOAD) for m in rx.finditer(text)]


def shell_assets(text):
    """The files the service worker keeps for offline use (SHELL_ASSETS in sw.js)."""
    m = _SHELL.search(text)
    return re.findall(r"""["']([^"']+)["']""", m.group(1)) if m else []


def _missing(root, base, url):
    """Why `url`, asked for by a file in the folder `base`, is not in the bundle; None when it is."""
    target = (base / re.split(r"[?#]", url, maxsplit=1)[0]).resolve()
    if root.resolve() not in target.parents:
        return "is outside the bundle"
    return None if target.is_file() else "is not in the bundle"


def problems_in(dest):
    """Everything wrong with the copy on its own, without the site: a list of sentences, empty when it is sound."""
    dest = Path(dest)
    bad = []
    present = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file() and p.name not in IGNORED} if dest.is_dir() else set()
    bad += [f"{rel} is missing" for rel in FILES if rel not in present]
    bad += [f"{rel} does not belong here" for rel in sorted(present - set(FILES))]
    texts = {}
    for rel in FILES:
        if rel not in present:
            continue
        data = (dest / rel).read_bytes()
        if not data:
            bad.append(f"{rel} is empty")
        elif rel.endswith(".png"):
            if not data.startswith(PNG):
                bad.append(f"{rel} is not a PNG picture")
            else:
                size = tuple(int.from_bytes(data[i:i + 4], "big") for i in (16, 20))
                want = int(re.search(r"(\d+)\.png$", rel).group(1))
                if size != (want, want):
                    bad.append(f"{rel} is {size[0]}x{size[1]}, not {want}x{want}")
        else:
            try:
                texts[rel] = data.decode("utf-8")
            except UnicodeDecodeError:
                bad.append(f"{rel} is not UTF-8 text")

    def check(rel, urls):
        for u in dict.fromkeys(urls):
            why = _missing(dest, (dest / rel).parent, u)
            if why:
                bad.append(f"{rel} asks for {u}, which {why}")

    if "mobile.html" in texts:
        check("mobile.html", html_refs(texts["mobile.html"]))
    for rel, text in texts.items():
        if rel.endswith(".js"):
            check(rel, js_refs(text))
    if "sw.js" in texts:
        assets = shell_assets(texts["sw.js"])
        if not assets:
            bad.append("sw.js has no SHELL_ASSETS list, so nothing is kept for offline use")
        check("sw.js", assets)
    if "manifest.json" in texts:
        try:
            m = json.loads(texts["manifest.json"])
        except ValueError as e:
            bad.append(f"manifest.json is not JSON: {e}")
        else:
            m = m if isinstance(m, dict) else {}
            icons = [i for i in m.get("icons") or [] if isinstance(i, dict)]
            for key in ("name", "short_name", "start_url", "display"):
                if not m.get(key):
                    bad.append(f"manifest.json has no {key}")
            sizes = {s for i in icons for s in str(i.get("sizes", "")).split()}
            for want in ("192x192", "512x512"):                # what Android asks for before it offers to install the page
                if want not in sizes:
                    bad.append(f"manifest.json has no {want} icon")
            check("manifest.json", [str(i.get("src", "")) for i in icons] + ([m["start_url"]] if m.get("start_url") else []))
    return bad


def differences(source, dest):
    """The files whose copy is not the site's, byte for byte."""
    out = []
    for rel in FILES:
        s, d = Path(source) / rel, Path(dest) / rel
        if not s.is_file():
            raise SyncError(f"the site has no {rel} (looked in {source})")
        if not d.is_file() or d.read_bytes() != s.read_bytes():
            out.append(rel)
    return out


def _write(path, data):
    """Whole or not at all: a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".sync-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def sync(source, dest):
    """Make `dest` the site's copy. Returns (files written, files removed)."""
    source, dest = Path(source), Path(dest)
    changed = differences(source, dest)                       # reads every source file first: nothing is written when one is missing
    for rel in changed:
        _write(dest / rel, (source / rel).read_bytes())
    removed = []
    for p in sorted(dest.rglob("*"), reverse=True):
        rel = p.relative_to(dest).as_posix()
        if p.is_file() and rel not in FILES and p.name not in IGNORED:
            p.unlink()
            removed.append(rel)
        elif p.is_dir() and not any(p.iterdir()):
            p.rmdir()
    return changed, removed


def main(argv=None):
    ap = argparse.ArgumentParser(description="Copy the phone page from the collab site into the app.")
    ap.add_argument("--check", action="store_true", help="change nothing; exit 1 when the copy is out of date or damaged")
    ap.add_argument("--source", help="the collab site's folder (or its public folder)")
    args = ap.parse_args(argv)
    dest = DEST                                               # never an option: files that do not belong there are removed
    try:
        source = find_source(args.source)
        if args.check:
            stale = differences(source, dest) if source else []
        elif source is None:
            raise SyncError(f"the collab site was not found: use --source or set {SITE_ENV}")
        else:
            changed, removed = sync(source, dest)
            print(f"{len(changed)} written, {len(removed)} removed, {len(FILES) - len(changed)} already up to date")
            stale = []
    except SyncError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    bad = [f"{rel} is not the same as the site's" for rel in stale if (dest / rel).is_file()] + problems_in(dest)
    if bad:
        print("The phone page in the app is not in order:", file=sys.stderr)
        for b in bad:
            print(f"  - {b}", file=sys.stderr)
        print("Fix: python scripts/sync_mobile_pwa.py", file=sys.stderr)
        return 1
    print(f"OK: {len(FILES)} files, complete" + (" and the same as the site's" if source else
          " (the collab site is not here, so it was not compared with it)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
