"""Collect All and Save for HypnoDAW (.ardour) sessions.

Scans a session's referenced external audio and SoundFont (.sf2/.sfz) files —
including LV2 `plugins/<id>/<state-dir>/state.ttl` SoundFont URIs — copies any
located outside `session_dir` into `session_dir/externals/` without overwriting
existing files that have different content hashes, repoints XML and `state.ttl`
references to relative `externals/...` paths, and returns a summary dict:

    {"session_dir": ..., "copied": [...], "already_local": [...], "missing": [...]}
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

from hypnomix.core import netpath
from hypnomix.project import drum_kit

MEDIA_EXTS = frozenset({
    ".wav", ".aif", ".aiff", ".flac", ".ogg", ".mp3", ".caf", ".m4a",
    ".sf2", ".sfz",
})

SF_EXTS = frozenset({".sf2", ".sfz"})

# Match LV2 Turtle path properties for SoundFonts, SFZ, hx-simpler, hx-sampler, and hx-conv IRs
_TTL_URI_PROP_RE = re.compile(
    r"(<[^>\s]*(?::sf2file|:sfzfile|urn:hypnomix:simpler:sample|urn:hypnomix:sampler:sample|urn:hypnomix:conv:ir)>\s*)<([^>\r\n]+)>"
)
_TTL_QUOTED_PATH_RE = re.compile(
    r'(<[^>\s]*(?::sf2file|:sfzfile|urn:hypnomix:simpler:sample|urn:hypnomix:sampler:sample|urn:hypnomix:conv:ir)>\s*)"((?:[^"\\]|\\.)*)"'
)
_TTL_ZONES_RE = re.compile(
    r'(<urn:hypnomix:sampler:zones>\s*)("(?:[^"\\]|\\.)*")'
)
_KNOWN_HYPNOMIX_PATH_PROPS = frozenset({
    "urn:hypnomix:simpler:sample",
    "urn:hypnomix:sampler:sample",
    "urn:hypnomix:conv:ir",
})
_SAMPLER_ZONES_PROP = "urn:hypnomix:sampler:zones"
_SFZ_DEFAULT_PATH_RE = re.compile(r"(?:^|\s)default_path\s*=\s*([^\r\n]+)", re.IGNORECASE)
_SFZ_SAMPLE_RE = re.compile(r"(?:^|\s)sample\s*=\s*([^\r\n]+)", re.IGNORECASE)
_SFZ_NEXT_OPCODE_RE = re.compile(r"\s+[a-zA-Z_][a-zA-Z0-9_]*\s*=")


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
    if netpath.elsewhere(raw, session_dir):                      # another computer is never asked
        return None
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


def _copy_file_atomic(src: Path, dest: Path) -> None:
    """Copy `src` to `dest` via a temp file in `dest.parent` so partial copies never survive failures."""
    from hypnomix.core import atomic
    fd, tmp_name = tempfile.mkstemp(prefix=".collect-", suffix=".tmp", dir=str(dest.parent))
    os.close(fd)
    try:
        shutil.copy2(src, tmp_name)
        atomic.replace(tmp_name, dest)
    finally:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass


def _copy_to_externals(src: Path, externals_dir: Path) -> Path:
    """Copy `src` into `externals_dir` without overwriting a different file."""
    externals_dir.mkdir(parents=True, exist_ok=True)
    src_resolved = src.resolve()
    src_hash = _sha256(src_resolved)
    dest = externals_dir / src.name
    if dest.is_symlink() and dest.exists() and dest.resolve() == src_resolved:
        _copy_file_atomic(src_resolved, dest)
        return dest
    if dest.exists() or dest.is_symlink():
        if not dest.is_symlink() and dest.is_file() and _sha256(dest) == src_hash:
            return dest
        # Collision with a different file: pick a hash-suffixed name
        stem, suffix = src.stem, src.suffix
        short = src_hash[:8]
        cand = externals_dir / f"{stem}-{short}{suffix}"
        n = 2
        while cand.exists() or cand.is_symlink():
            if not cand.is_symlink() and cand.is_file() and _sha256(cand) == src_hash:
                return cand
            cand = externals_dir / f"{stem}-{short}-{n}{suffix}"
            n += 1
        dest = cand
    _copy_file_atomic(src_resolved, dest)
    return dest


def _atomic_write_xml(tree: ET.ElementTree, target: Path) -> None:
    from hypnomix.core import atomic
    fd, tmp_name = tempfile.mkstemp(prefix=".collect-", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            tree.write(f, encoding="UTF-8", xml_declaration=True)
            f.flush()
            os.fsync(f.fileno())
        atomic.replace(tmp_name, target)
    finally:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass


def _atomic_write_bytes(data: bytes, target: Path) -> None:
    from hypnomix.core import atomic
    fd, tmp_name = tempfile.mkstemp(prefix=".collect-", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        atomic.replace(tmp_name, target)
    finally:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass


def _atomic_write_text(text: str, target: Path) -> None:
    _atomic_write_bytes(text.encode("utf-8"), target)


_WIN_ABS_PATH_RE = re.compile(r"^[A-Za-z]:[\\/]")
_WIN_DRIVE_NETLOC_RE = re.compile(r"^[A-Za-z]:(?:[\\/]|$)")
_LEADING_SLASH_WIN_DRIVE_RE = re.compile(r"^[/\\][A-Za-z]:(?:[\\/]|$)")


def _ttl_uri_to_path(uri: str, state_dir_path: Path) -> tuple[Path, bool] | None:
    """Decode a Turtle URI in `state.ttl` to `(path, is_absolute_uri)`.

    Returns None for empty URIs or non-file schemes (e.g. `http:`, `urn:`).
    """
    raw = uri.strip()
    if not raw:
        return None
    # Bare Windows drive path (C:\... or C:/...): do not let urlsplit mistake the drive letter for a URI scheme.
    if _WIN_ABS_PATH_RE.match(raw):
        return Path(urllib.parse.unquote(raw)), True
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme:
        if parsed.scheme.lower() != "file":
            return None
        netloc = urllib.parse.unquote(parsed.netloc)
        path_part = urllib.parse.unquote(parsed.path)
        if netloc and netloc.lower() != "localhost":
            # Tolerate non-standard 2-slash Windows file URIs like file://C:/... or file://C:\...
            if _WIN_DRIVE_NETLOC_RE.match(netloc):
                path_str = netloc + path_part
            else:
                return None
        else:
            path_str = path_part
        if not path_str:
            return None
        if _LEADING_SLASH_WIN_DRIVE_RE.match(path_str):
            path_str = path_str[1:]
        return Path(path_str), True
    path_str = urllib.parse.unquote(raw)
    p = Path(path_str)
    if p.is_absolute():
        return p, True
    return state_dir_path / p, False


def _is_lv2_path_value(el: ET.Element) -> bool:
    prop = (el.get("property") or "").strip().lower()
    if prop == _SAMPLER_ZONES_PROP:
        return True
    val = el.get("value") or ""
    if not _looks_like_path_ref(val):
        return False
    if prop in _KNOWN_HYPNOMIX_PATH_PROPS:
        return True
    lv2_type = (el.get("type") or "").lower()
    if (
        "atom#path" in lv2_type
        or "sf2" in prop
        or "sfz" in prop
        or "file" in prop
        or "path" in prop
        or "sample" in prop
        or prop.endswith(":ir")
    ):
        return True
    return any(val.lower().endswith(ext) for ext in SF_EXTS)


def _strip_sfz_value(raw_val: str) -> str:
    """Trim trailing SFZ opcodes (e.g. `lokey=36`) and inline comments from an opcode value."""
    val = raw_val.split("//", 1)[0]
    m = _SFZ_NEXT_OPCODE_RE.search(val)
    if m:
        val = val[:m.start()]
    return val.strip().strip('"').strip("'")


def _copy_to_relative_dest(src: Path, dest: Path) -> Path:
    """Copy `src` to an exact destination path inside externals/ without clobbering differing content."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    src_resolved = src.resolve()
    src_hash = _sha256(src_resolved)
    if dest.is_symlink() and dest.exists() and dest.resolve() == src_resolved:
        _copy_file_atomic(src_resolved, dest)
        return dest
    if dest.exists() or dest.is_symlink():
        if not dest.is_symlink() and dest.is_file() and _sha256(dest) == src_hash:
            return dest
        stem, suffix = dest.stem, dest.suffix
        short = src_hash[:8]
        cand = dest.parent / f"{stem}-{short}{suffix}"
        n = 2
        while cand.exists() or cand.is_symlink():
            if not cand.is_symlink() and cand.is_file() and _sha256(cand) == src_hash:
                return cand
            cand = dest.parent / f"{stem}-{short}-{n}{suffix}"
            n += 1
        dest = cand
    _copy_file_atomic(src_resolved, dest)
    return dest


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
    seen_state_ttls: set[Path] = set()
    seen_sfz: set[Path] = set()

    def _collect_sfz_dependencies(orig_sfz: Path, dest_sfz: Path) -> None:
        """Parse an .sfz file (`default_path=` + `sample=`) and copy referenced samples with preserved relative paths."""
        sfz_key = dest_sfz.resolve()
        if sfz_key in seen_sfz or not dest_sfz.is_file():
            return
        seen_sfz.add(sfz_key)
        try:
            text = dest_sfz.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return

        src_base = orig_sfz.parent
        dest_base = dest_sfz.parent
        default_path = ""
        lines = text.splitlines(keepends=True)
        out_lines: list[str] = []
        sfz_rewritten = False

        for line in lines:
            code = line.split("//", 1)[0]
            dp_m = _SFZ_DEFAULT_PATH_RE.search(code)
            if dp_m:
                raw_dp = _strip_sfz_value(dp_m.group(1)).replace("\\", "/")
                default_path = raw_dp
            sm_m = _SFZ_SAMPLE_RE.search(code)
            if not sm_m:
                out_lines.append(line)
                continue
            raw_sample = _strip_sfz_value(sm_m.group(1))
            if not raw_sample or raw_sample.startswith("*"):
                out_lines.append(line)
                continue
            norm_sample = raw_sample.replace("\\", "/")
            if netpath.elsewhere(norm_sample, root_dir) or netpath.elsewhere(default_path, root_dir):
                if raw_sample not in seen_missing:               # on another computer: never asked for it
                    seen_missing.add(raw_sample)
                    missing.append(raw_sample)
                out_lines.append(line)
                continue
            sample_p = Path(norm_sample)
            if sample_p.is_absolute():
                cand_src = sample_p
                rel_under_sfz = Path(sample_p.name)
                needs_rewrite = True
            else:
                rel_str = (default_path.rstrip("/") + "/" + norm_sample.lstrip("/")) if default_path else norm_sample
                rel_under_sfz = Path(rel_str)
                cand_src = (src_base / rel_under_sfz).resolve()
                needs_rewrite = False

            if not cand_src.is_file():
                # Check if already present relative to dest_sfz
                local_cand = (dest_base / rel_under_sfz)
                if _is_inside(local_cand, root_dir) and local_cand.is_file():
                    rel_l = local_cand.resolve().relative_to(root_dir.resolve()).as_posix()
                    if rel_l not in seen_local:
                        seen_local.add(rel_l)
                        already_local.append(rel_l)
                    out_lines.append(line)
                    continue
                miss_key = str(cand_src) if sample_p.is_absolute() else rel_under_sfz.as_posix()
                if miss_key not in seen_missing:
                    seen_missing.add(miss_key)
                    missing.append(miss_key)
                out_lines.append(line)
                continue

            if _is_inside(cand_src, root_dir):
                rel_l = cand_src.resolve().relative_to(root_dir.resolve()).as_posix()
                if rel_l not in seen_local:
                    seen_local.add(rel_l)
                    already_local.append(rel_l)
                out_lines.append(line)
                continue

            resolved_src = cand_src.resolve()
            desired_dest = (dest_base / rel_under_sfz)
            # Never allow ../ traversal outside externals_dir
            if not _is_inside(desired_dest, externals_dir):
                safe_sub = externals_dir / f"{dest_sfz.stem}_samples" / resolved_src.name
                desired_dest = safe_sub
                needs_rewrite = True

            actual_dest = _copy_to_relative_dest(resolved_src, desired_dest)
            rel_session = actual_dest.resolve().relative_to(root_dir.resolve()).as_posix()
            if resolved_src not in seen_copied:
                seen_copied[resolved_src] = rel_session
                copied.append({"source": str(resolved_src), "dest": rel_session})

            if needs_rewrite or actual_dest.resolve() != (dest_base / rel_under_sfz).resolve():
                new_rel = os.path.relpath(actual_dest.resolve(), dest_base.resolve()).replace("\\", "/")
                if default_path and new_rel.startswith(default_path.rstrip("/") + "/"):
                    new_sample_val = new_rel[len(default_path.rstrip("/") + "/"):]
                else:
                    new_sample_val = new_rel
                line = line.replace(raw_sample, new_sample_val, 1)
                sfz_rewritten = True
            out_lines.append(line)

        if sfz_rewritten:
            _atomic_write_text("".join(out_lines), dest_sfz)

    def _process_sampler_zones(raw_zones: str) -> str | None:
        """Collect all external sample paths inside an `urn:hypnomix:sampler:zones` payload (JSON or delimited text)."""
        text = raw_zones.strip()
        if not text:
            return None
        changed_any = False

        # Case 1: JSON array / object of zones (e.g. [{"path": "/ext/a.wav", ...}] or {"zones": [...]})
        if text[0] in "[{":
            try:
                parsed = json.loads(text)
            except ValueError:
                parsed = None
            if parsed is not None:
                def _walk(obj):
                    nonlocal changed_any
                    if isinstance(obj, list):
                        return [_walk(v) for v in obj]
                    if isinstance(obj, dict):
                        out_d = {}
                        for k, v in obj.items():
                            if isinstance(v, str) and _looks_like_path_ref(v):
                                nr = _process_ref(v)
                                if nr is not None and nr != v:
                                    changed_any = True
                                    out_d[k] = nr
                                else:
                                    out_d[k] = v
                            else:
                                out_d[k] = _walk(v)
                        return out_d
                    if isinstance(obj, str) and _looks_like_path_ref(obj):
                        nr = _process_ref(obj)
                        if nr is not None and nr != obj:
                            changed_any = True
                            return nr
                    return obj

                updated = _walk(parsed)
                if changed_any:
                    return json.dumps(updated, separators=(",", ":"))
                return None

        # Case 2: Line/semicolon/pipe-delimited zone spec (e.g. "36|48|/abs/kick.wav;49|60|/abs/snare.wav")
        def _repl_token(m: re.Match[str]) -> str:
            nonlocal changed_any
            tok = m.group(0)
            if not _looks_like_path_ref(tok):
                return tok
            nr = _process_ref(tok)
            if nr is not None and nr != tok:
                changed_any = True
                return nr
            return tok

        updated_text = re.sub(r'[^|;,\r\n"\'=]+(?:\.[A-Za-z0-9]{2,5})', _repl_token, raw_zones)
        return updated_text if changed_any else None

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
            if local.suffix.lower() == ".sfz":
                _collect_sfz_dependencies(local, local)
            # If the reference was an absolute path pointing inside session_dir, normalize to relative
            if Path(raw).is_absolute():
                return rel
            return None

        ext_path = None if netpath.elsewhere(raw, root_dir) else _resolve_external(root_dir, raw)
        if ext_path is not None and ext_path.is_file():
            resolved = ext_path.resolve()
            if resolved in seen_copied:
                dest_rel = seen_copied[resolved]
                if resolved.suffix.lower() == ".sfz":
                    _collect_sfz_dependencies(resolved, root_dir / dest_rel)
                return dest_rel
            dest = _copy_to_externals(resolved, externals_dir)
            rel = dest.resolve().relative_to(root_dir.resolve()).as_posix()
            seen_copied[resolved] = rel
            copied.append({"source": str(resolved), "dest": rel})
            if resolved.suffix.lower() == ".sfz":
                _collect_sfz_dependencies(resolved, dest)
            return rel

        if raw not in seen_missing:
            seen_missing.add(raw)
            missing.append(raw)
        return None

    def _process_ttl_path(uri: str, state_dir_path: Path) -> str | None:
        """Process a single LV2 path URI from `state.ttl`. Returns new Turtle URI if rewritten, else None."""
        decoded = _ttl_uri_to_path(uri, state_dir_path)
        if decoded is None:
            return None
        path, is_abs_uri = decoded
        if netpath.elsewhere(path, root_dir):                    # on another computer: never asked for it
            if uri not in seen_missing:
                seen_missing.add(uri)
                missing.append(uri)
            return None

        if _is_inside(path, root_dir) and path.is_file():
            rel = path.resolve().relative_to(root_dir.resolve()).as_posix()
            if rel not in seen_local:
                seen_local.add(rel)
                already_local.append(rel)
            if path.suffix.lower() == ".sfz":
                _collect_sfz_dependencies(path, path)
            if is_abs_uri:
                return drum_kit._ttl_path_uri(root_dir, state_dir_path, rel)
            return None

        if path.is_file():
            resolved = path.resolve()
            if resolved in seen_copied:
                rel = seen_copied[resolved]
                if resolved.suffix.lower() == ".sfz":
                    _collect_sfz_dependencies(resolved, root_dir / rel)
            else:
                dest = _copy_to_externals(resolved, externals_dir)
                rel = dest.resolve().relative_to(root_dir.resolve()).as_posix()
                seen_copied[resolved] = rel
                copied.append({"source": str(resolved), "dest": rel})
                if resolved.suffix.lower() == ".sfz":
                    _collect_sfz_dependencies(resolved, dest)
            new_uri = drum_kit._ttl_path_uri(root_dir, state_dir_path, rel)
            return new_uri if new_uri != uri else None

        missing_key = str(path) if is_abs_uri else uri
        if missing_key not in seen_missing:
            seen_missing.add(missing_key)
            missing.append(missing_key)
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

        # 2. LV2 / plugin <Value property="..." type="...atom#Path" value="..."/> (incl. hx-simpler, hx-sampler, hx-conv)
        for val_el in root.iter("Value"):
            if not _is_lv2_path_value(val_el):
                continue
            prop = (val_el.get("property") or "").strip().lower()
            raw = val_el.get("value") or ""
            if prop == _SAMPLER_ZONES_PROP:
                new_zones = _process_sampler_zones(raw)
                if new_zones is not None and new_zones != raw:
                    val_el.set("value", new_zones)
                    changed = True
                continue
            new_rel = _process_ref(raw)
            if new_rel is not None and new_rel != raw:
                val_el.set("value", new_rel)
                changed = True

        # 3. LV2 plugin state files (`plugins/<id>/<state-dir>/state.ttl`)
        pending_ttls: list[tuple[Path, str, bytes]] = []
        for proc_el in root.iter("Processor"):
            proc_id = (proc_el.get("id") or "").strip()
            if not proc_id:
                continue
            for lv2_el in proc_el.findall("lv2"):
                state_dir = (lv2_el.get("state-dir") or "").strip()
                if not state_dir:
                    continue
                state_dir_path = root_dir / "plugins" / proc_id / state_dir
                if not _is_inside(state_dir_path, root_dir):
                    continue
                state_ttl = state_dir_path / "state.ttl"
                if not state_ttl.is_file():
                    continue
                ttl_key = state_ttl.resolve()
                if ttl_key in seen_state_ttls:
                    continue
                seen_state_ttls.add(ttl_key)

                orig_bytes = state_ttl.read_bytes()
                ttl_text = orig_bytes.decode("utf-8")
                ttl_changed = False

                def _replace_uri(m: re.Match[str]) -> str:
                    nonlocal ttl_changed
                    prefix, uri = m.group(1), m.group(2)
                    new_uri = _process_ttl_path(uri, state_dir_path)
                    if new_uri is not None and new_uri != uri:
                        ttl_changed = True
                        return f"{prefix}<{new_uri}>"
                    return m.group(0)

                def _replace_quoted_path(m: re.Match[str]) -> str:
                    nonlocal ttl_changed
                    prefix, raw_esc = m.group(1), m.group(2)
                    try:
                        decoded_str = json.loads(f'"{raw_esc}"')
                    except ValueError:
                        decoded_str = raw_esc
                    new_rel = _process_ref(decoded_str)
                    if new_rel is not None and new_rel != decoded_str:
                        ttl_changed = True
                        new_esc = json.dumps(new_rel)
                        return f"{prefix}{new_esc}"
                    return m.group(0)

                def _replace_zones_literal(m: re.Match[str]) -> str:
                    nonlocal ttl_changed
                    prefix, quoted_lit = m.group(1), m.group(2)
                    try:
                        decoded_str = json.loads(quoted_lit)
                    except ValueError:
                        return m.group(0)
                    new_zones = _process_sampler_zones(decoded_str)
                    if new_zones is not None and new_zones != decoded_str:
                        ttl_changed = True
                        return f"{prefix}{json.dumps(new_zones)}"
                    return m.group(0)

                new_ttl = _TTL_URI_PROP_RE.sub(_replace_uri, ttl_text)
                new_ttl = _TTL_QUOTED_PATH_RE.sub(_replace_quoted_path, new_ttl)
                new_ttl = _TTL_ZONES_RE.sub(_replace_zones_literal, new_ttl)
                if ttl_changed:
                    pending_ttls.append((state_ttl, new_ttl, orig_bytes))

        written_ttls: list[tuple[Path, bytes]] = []
        orig_af_bytes = af.read_bytes() if changed else None
        wrote_af = False
        try:
            if changed:
                _atomic_write_xml(tree, af)
                wrote_af = True
            for state_ttl, new_ttl, orig_bytes in pending_ttls:
                _atomic_write_text(new_ttl, state_ttl)
                written_ttls.append((state_ttl, orig_bytes))
        except BaseException:
            for state_ttl, orig_bytes in reversed(written_ttls):
                try:
                    _atomic_write_bytes(orig_bytes, state_ttl)
                except OSError:
                    pass
            if wrote_af and orig_af_bytes is not None:
                try:
                    _atomic_write_bytes(orig_af_bytes, af)
                except OSError:
                    pass
            raise

    return {
        "session_dir": str(root_dir),
        "copied": copied,
        "already_local": already_local,
        "missing": missing,
    }
