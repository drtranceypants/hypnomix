"""Collect All and Save for HypnoMix Studio (.ardour) sessions.

Scans a session's referenced external audio and SoundFont (.sf2/.sfz) files,
copies any located outside `session_dir` into `session_dir/externals/` without
overwriting existing files that have different content hashes, repoints the
XML references to relative `externals/...` paths, and returns a summary dict:

    {"session_dir": ..., "copied": [...], "already_local": [...], "missing": [...]}
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

MEDIA_EXTS = frozenset({
    ".wav", ".aif", ".aiff", ".flac", ".ogg", ".mp3", ".caf", ".m4a",
    ".sf2", ".sfz",
})

SF_EXTS = frozenset({".sf2", ".sfz"})


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _looks_like_path_ref(raw: str) -> bool:
    if not raw or not raw.strip():
        return False
    low = raw.strip().lower()
    return any(low.endswith(ext) for ext in MEDIA_EXTS)


def _find_local_candidate(session_dir: Path, raw: str) -> Path | None:
    """Return an existing Path inside `session_dir` if `raw` already resolves locally."""
    p = Path(raw)
    if p.is_absolute():
        if _is_inside(p, session_dir) and p.is_file():
            return p
        return None

    direct = (session_dir / p)
    if _is_inside(direct, session_dir) and direct.is_file():
        return direct

    # Ardour stores session-local audio/MIDI by basename under interchange/<session>/audiofiles|midifiles
    if "/" not in raw and "\\" not in raw:
        inter = session_dir / "interchange"
        if inter.is_dir():
            for sub in ("audiofiles", "midifiles"):
                for cand in inter.glob(f"*/{sub}/{raw}"):
                    if cand.is_file():
                        return cand
        ext_cand = session_dir / "externals" / raw
        if ext_cand.is_file():
            return ext_cand
    return None


def _resolve_external(session_dir: Path, raw: str) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p
    return (session_dir / p).resolve()


def _copy_to_externals(src: Path, externals_dir: Path) -> Path:
    """Copy `src` into `externals_dir` without overwriting a different file."""
    externals_dir.mkdir(parents=True, exist_ok=True)
    src_hash = _sha256(src)
    dest = externals_dir / src.name
    if dest.exists():
        if dest.is_file() and _sha256(dest) == src_hash:
            return dest
        # Collision with a different file: pick a hash-suffixed name
        stem, suffix = src.stem, src.suffix
        short = src_hash[:8]
        cand = externals_dir / f"{stem}-{short}{suffix}"
        n = 2
        while cand.exists():
            if cand.is_file() and _sha256(cand) == src_hash:
                return cand
            cand = externals_dir / f"{stem}-{short}-{n}{suffix}"
            n += 1
        dest = cand
    shutil.copy2(src, dest)
    return dest


def _atomic_write_xml(tree: ET.ElementTree, target: Path) -> None:
    from hypnomix.core import atomic
    fd, tmp_name = tempfile.mkstemp(prefix=".collect-", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            tree.write(f, encoding="UTF-8", xml_declaration=True)
        atomic.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _is_lv2_path_value(el: ET.Element) -> bool:
    val = el.get("value") or ""
    if not _looks_like_path_ref(val):
        return False
    lv2_type = (el.get("type") or "").lower()
    prop = (el.get("property") or "").lower()
    if "atom#path" in lv2_type or "sf2" in prop or "sfz" in prop or "file" in prop or "path" in prop:
        return True
    return any(val.lower().endswith(ext) for ext in SF_EXTS)


def collect_all_and_save(session_dir: str | Path) -> dict:
    """Scan a session's referenced external audio/SF2 files, copy any outside
    `session_dir` into `session_dir/externals/` (preserving existing files with
    different hashes), repoint relative paths, and return a summary.
    """
    target = Path(session_dir).expanduser()
    if not target.exists():
        raise FileNotFoundError(f"session path does not exist: {target}")

    if target.is_file() and target.suffix.lower() == ".ardour":
        ardour_files = [target]
        root_dir = target.parent
    elif target.is_dir():
        root_dir = target
        ardour_files = sorted(root_dir.glob("*.ardour"))
    else:
        raise ValueError(f"expected a session directory or .ardour file: {target}")

    externals_dir = root_dir / "externals"
    copied: list[dict[str, str]] = []
    already_local: list[str] = []
    missing: list[str] = []
    seen_copied: dict[Path, str] = {}
    seen_local: set[str] = set()
    seen_missing: set[str] = set()

    def _process_ref(raw: str) -> str | None:
        """Process a single path reference. Returns new relative path if repointed, else None."""
        raw = raw.strip()
        if not raw or not _looks_like_path_ref(raw):
            return None

        local = _find_local_candidate(root_dir, raw)
        if local is not None:
            rel = local.resolve().relative_to(root_dir.resolve()).as_posix()
            if rel not in seen_local:
                seen_local.add(rel)
                already_local.append(rel)
            # If the reference was an absolute path pointing inside session_dir, normalize to relative
            if Path(raw).is_absolute():
                return rel
            return None

        ext_path = _resolve_external(root_dir, raw)
        if ext_path.is_file():
            resolved = ext_path.resolve()
            if resolved in seen_copied:
                return seen_copied[resolved]
            dest = _copy_to_externals(resolved, externals_dir)
            rel = dest.resolve().relative_to(root_dir.resolve()).as_posix()
            seen_copied[resolved] = rel
            copied.append({"source": str(resolved), "dest": rel})
            return rel

        if raw not in seen_missing:
            seen_missing.add(raw)
            missing.append(raw)
        return None

    for af in ardour_files:
        tree = ET.parse(af)
        root = tree.getroot()
        changed = False

        # 1. <Sources>/<Source name="..." origin="...">
        sources_el = root.find("Sources")
        if sources_el is not None:
            for src_el in sources_el.findall("Source"):
                for attr in ("name", "origin"):
                    raw = src_el.get(attr)
                    if not raw:
                        continue
                    new_rel = _process_ref(raw)
                    if new_rel is not None and new_rel != raw:
                        src_el.set(attr, new_rel)
                        changed = True

        # 2. LV2 / plugin <Value property="..." type="...atom#Path" value="..."/>
        for val_el in root.iter("Value"):
            if not _is_lv2_path_value(val_el):
                continue
            raw = val_el.get("value") or ""
            new_rel = _process_ref(raw)
            if new_rel is not None and new_rel != raw:
                val_el.set("value", new_rel)
                changed = True

        if changed:
            _atomic_write_xml(tree, af)

    return {
        "session_dir": str(root_dir),
        "copied": copied,
        "already_local": already_local,
        "missing": missing,
    }
