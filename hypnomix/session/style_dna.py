"""Producer Style-DNA Analyzer: the musical and arrangement habits found in a folder of DAW projects.

Reads, never writes, these project files:
  - Ableton Live sets (`.als`, gzipped XML)
  - REAPER projects (`.rpp`, plain-text chunks)
  - FLP projects (`.flp`, the binary `FLhd` + `FLdt` event format of the pattern-based DAW)
  - HypnoMix / JSON project files (`.hypnomix`, `.json`)

Then it sums them up (tempo sweet spot, meters, keys, track density, signature plug-ins, section structure) and can write
a `MUSIC.md`: a producer style guide in the spirit of a "DESIGN.md for my musical taste", meant to be handed to the
Assistant and kept as Taste Memory context.

Python standard library only. Safe on untrusted files: every read is capped at MAX_PROJECT_BYTES (a gzip bomb is
refused), XML with a DOCTYPE or ENTITY declaration is refused before it is parsed, symbolic links and reparse points are
never followed, a walk stops after `max_files` project files, and a damaged file is skipped, never fatal.

Run:  python -m hypnomix.session.style_dna FOLDER [--json] [--music-md PATH] [--max-files N] [--producer NAME]
"""
from __future__ import annotations

import argparse
import collections
import gzip
import json
import os
import re
import secrets
import stat
import statistics
import struct
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

MAX_PROJECT_BYTES = 25 * 1024 * 1024  # 25 MB safety cap per file (also the cap on what one .als may decompress to)
DEFAULT_MAX_FILES = 2000
SUPPORTED_EXTS = frozenset({".als", ".rpp", ".flp", ".hypnomix", ".json"})
MAX_SECTIONS = 32
MAX_NAMES = 128
BPM_MIN, BPM_MAX = 20.0, 400.0
# Folders that hold copies of projects (they would count one song many times) or nothing musical at all.
SKIP_DIRS = frozenset({"backup", "backups", "__pycache__", "node_modules", "ableton project info"})
_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

# FLP event ids (the event id's range decides the size of its value: <64 one byte, <128 two, <192 four, else sized data).
FLP_TIMESIG_NUM = 17
FLP_TIMESIG_DEN = 18
FLP_NEW_CHANNEL = 64
FLP_LEGACY_TEMPO = 66
FLP_FINE_TEMPO = 156
FLP_PATTERN_NAME = 193
FLP_TITLE = 194
FLP_VERSION = 199
FLP_PLUGIN_NAME = 201
FLP_CHANNEL_NAME = 203
FLP_MARKER_NAME = 205


@dataclass
class ProjectFingerprint:
    path: str
    daw: str
    bpm: float | None = None
    meter: str = ""
    key: str = ""
    track_count: int = 0
    plugins: list[str] = field(default_factory=list)
    sections: list[str] = field(default_factory=list)
    track_names: list[str] = field(default_factory=list)
    title: str = ""


@dataclass
class StyleDNAReport:
    root: str
    projects_scanned: int
    daws: dict[str, int]
    bpm_median: float | None
    bpm_min: float | None
    bpm_max: float | None
    bpm_buckets: dict[str, int]
    top_meters: list[tuple[str, int]]
    top_keys: list[tuple[str, int]]
    avg_track_count: float
    top_plugins: list[tuple[str, int]]
    top_sections: list[tuple[str, int]]
    projects: list[ProjectFingerprint] = field(default_factory=list)
    bpm_sweet_spot: tuple[float, float] | None = None
    track_count_median: float | None = None
    track_count_min: int | None = None
    track_count_max: int | None = None
    top_track_names: list[tuple[str, int]] = field(default_factory=list)
    top_openers: list[tuple[str, int]] = field(default_factory=list)
    top_closers: list[tuple[str, int]] = field(default_factory=list)
    top_flows: list[tuple[str, int]] = field(default_factory=list)
    files_skipped: int = 0
    truncated: bool = False


# ---------------------------------------------------------------------------------------------------- small helpers
def _is_link_or_reparse(st: os.stat_result) -> bool:
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & _REPARSE)


def _clean(s: Any, limit: int = 120) -> str:
    """One line of printable text, at most `limit` characters."""
    if not isinstance(s, str):
        return ""
    s = "".join(ch if ch.isprintable() else " " for ch in s)
    return re.sub(r"\s+", " ", s).strip()[:limit]


def _uniq(items, limit: int = MAX_NAMES) -> list[str]:
    seen, out = set(), []
    for it in items:
        v = _clean(it)
        if v and v.lower() not in seen:
            seen.add(v.lower())
            out.append(v)
            if len(out) >= limit:
                break
    return out


def _valid_bpm(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    v = float(v)
    return round(v, 2) if BPM_MIN <= v <= BPM_MAX else None


def _valid_meter(num: Any, den: Any) -> str:
    try:
        n, d = int(num), int(den)
    except (TypeError, ValueError):
        return ""
    return f"{n}/{d}" if 1 <= n <= 64 and d in (1, 2, 4, 8, 16, 32, 64) else ""


def _read_capped(path: Path) -> bytes:
    """The file's bytes; a file larger than MAX_PROJECT_BYTES is refused (ValueError)."""
    with open(path, "rb") as fh:
        raw = fh.read(MAX_PROJECT_BYTES + 1)
    if len(raw) > MAX_PROJECT_BYTES:
        raise ValueError(f"{path.name} is larger than {MAX_PROJECT_BYTES} bytes")
    return raw


def normalize_section(name: str) -> str:
    """'verse 2', 'VERSE_1', 'Verse #3' -> 'Verse' (so recurring parts count together)."""
    s = _clean(name, 60)
    s = re.sub(r"[\s_#\-.:]*\(?\d+\)?$", "", s).strip(" _-.:#")
    return s.title() if s else ""


# ---------------------------------------------------------------------------------------------------- Ableton .als
def _parse_als(path: Path) -> ProjectFingerprint:
    fp = ProjectFingerprint(path=str(path), daw="ableton")
    with open(path, "rb") as fh:
        magic = fh.read(2)
    if magic == b"\x1f\x8b":
        with gzip.open(path, "rb") as fh:
            raw = fh.read(MAX_PROJECT_BYTES + 1)        # never decompress more than the cap: a gzip bomb stops here
    else:
        raw = _read_capped(path)                        # an uncompressed set (some tools save them so)
    if len(raw) > MAX_PROJECT_BYTES:
        raise ValueError(f"{path.name} decompresses to more than {MAX_PROJECT_BYTES} bytes")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16")
    elif raw.startswith(b"\xef\xbb\xbf"):
        text = raw.decode("utf-8-sig")
    else:
        text = raw.decode("utf-8")
    low = text.lower()
    if "<!doctype" in low or "<!entity" in low:        # no DTDs, no entity expansion (UTF-8 and UTF-16 both caught)
        raise ValueError(f"{path.name} declares a DOCTYPE or ENTITY; refused")
    del low
    root = ET.fromstring(text.encode("utf-8"))

    tempo_el = root.find(".//MasterTrack//Tempo/Manual")
    if tempo_el is None:
        tempo_el = root.find(".//Tempo/Manual")
    if tempo_el is not None and tempo_el.attrib.get("Value"):
        try:
            fp.bpm = _valid_bpm(float(tempo_el.attrib["Value"]))
        except ValueError:
            pass

    ts = root.find(".//RemoteableTimeSignature")
    if ts is not None:
        num, den = ts.find("Numerator"), ts.find("Denominator")
        if num is not None and den is not None:
            fp.meter = _valid_meter(num.attrib.get("Value"), den.attrib.get("Value"))

    fp.key = _als_key(root)

    tracks = root.findall(".//Tracks/*")
    fp.track_count = len(tracks)
    names = []
    for t in tracks:
        el = t.find("Name/EffectiveName")
        if el is None:
            el = t.find("Name/UserName")
        if el is not None:
            names.append(el.attrib.get("Value") or "")
    fp.track_names = _uniq(names)

    plugins: list[str] = []
    for tag in ("PlugName", "Vst3PluginInfo/Name", "AuPluginInfo/Name"):
        for el in root.findall(f".//{tag}"):
            v = _clean(el.attrib.get("Value") or "")
            if v:
                plugins.append(v)
    fp.plugins = sorted(set(plugins), key=str.lower)[:MAX_NAMES]

    fp.sections = [v for v in (_clean(el.attrib.get("Value") or "") for el in root.findall(".//Locator/Name")) if v][:MAX_SECTIONS]
    return fp


_NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def _als_key(root: ET.Element) -> str:
    """The most common key of the clips that say they are 'in key' (Live 12's scale awareness), else ''."""
    keys: collections.Counter = collections.Counter()
    for parent in root.iter():
        in_key = parent.find("IsInKey")
        scale = parent.find("ScaleInformation")
        if in_key is None or scale is None or (in_key.attrib.get("Value") or "").lower() != "true":
            continue
        rn, nm = scale.find("RootNote"), scale.find("Name")
        try:
            note = _NOTE_NAMES[int(rn.attrib.get("Value", "")) % 12] if rn is not None else ""
        except ValueError:
            note = ""
        mode = _clean(nm.attrib.get("Value") or "", 24) if nm is not None else ""
        if note:
            keys[f"{note} {mode}".strip()] += 1
    return keys.most_common(1)[0][0] if keys else ""


# ---------------------------------------------------------------------------------------------------- REAPER .rpp
_RPP_NAME = re.compile(r'^\s*NAME\s+(?:"([^"]*)"|(\S+))')
_RPP_MARKER = re.compile(r'^\s*MARKER\s+\d+\s+[-0-9.eE]+\s+(?:"([^"]*)"|(\S+))')
_RPP_TEMPO = re.compile(r"^\s*TEMPO\s+([0-9]+(?:\.[0-9]+)?)\s+(\d+)\s+(\d+)")
_RPP_PLUG = re.compile(r'^\s*<(?:VST|AU|CLAP|JS|DX)\s+(?:"([^"]+)"|(\S+))')


def _parse_rpp(path: Path) -> ProjectFingerprint:
    fp = ProjectFingerprint(path=str(path), daw="reaper")
    text = _read_capped(path).decode("utf-8", errors="replace")
    stack: list[str] = []
    plugins, markers, names = [], [], []
    tracks = 0
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("<"):
            tag = s[1:].split(None, 1)[0].upper() if len(s) > 1 else ""
            if tag == "TRACK":
                tracks += 1
            m = _RPP_PLUG.match(s)
            if m:
                plugins.append(m.group(1) or m.group(2) or "")
            stack.append(tag)
            continue
        if s == ">":
            if stack:
                stack.pop()
            continue
        if not stack or stack[-1] == "REAPER_PROJECT":
            m = _RPP_TEMPO.match(s)
            if m and fp.bpm is None:
                fp.bpm = _valid_bpm(float(m.group(1)))
                fp.meter = _valid_meter(m.group(2), m.group(3))
                continue
            m = _RPP_MARKER.match(s)
            if m:
                markers.append(m.group(1) if m.group(1) is not None else m.group(2))
                continue
        if stack and stack[-1] == "TRACK":
            m = _RPP_NAME.match(s)
            if m:
                names.append(m.group(1) if m.group(1) is not None else m.group(2))
    fp.track_count = tracks
    clean_plugs = []
    for p in plugins:
        p = p.split(":", 1)[-1].strip()                           # "VST3: Name (Maker)" -> "Name (Maker)"
        p = re.sub(r"\s*\([^()]*\)\s*$", "", p).strip()           # -> "Name"
        if p:
            clean_plugs.append(p)
    fp.plugins = sorted(set(_uniq(clean_plugs)), key=str.lower)
    fp.sections = [m for m in (_clean(x) for x in markers) if m][:MAX_SECTIONS]
    fp.track_names = _uniq(names)
    return fp


# ---------------------------------------------------------------------------------------------------- FLP (binary)
def _flp_text(data: bytes) -> str:
    """A text event's value: UTF-16LE (newer projects) or UTF-8 / Latin-1 (older ones), trailing NULs dropped."""
    if not data:
        return ""
    if len(data) >= 2 and len(data) % 2 == 0:
        odd_zero = sum(1 for b in data[1::2] if b == 0)
        utf16 = odd_zero * 10 >= len(data) // 2 * 6                # most high bytes zero: Latin text in UTF-16LE
        if not utf16 and data.endswith(b"\x00\x00"):                 # a UTF-16 NUL and no valid UTF-8: other scripts
            try:
                data.rstrip(b"\x00").decode("utf-8")
            except UnicodeDecodeError:
                utf16 = True
        if utf16:
            try:
                return _clean(data.decode("utf-16-le").rstrip("\x00").split("\x00", 1)[0], 200)
            except UnicodeDecodeError:
                pass
    data = data.rstrip(b"\x00").split(b"\x00", 1)[0]
    try:
        return _clean(data.decode("utf-8"), 200)
    except UnicodeDecodeError:
        return _clean(data.decode("latin-1"), 200)


def iter_flp_events(data: bytes):
    """(event id, value) for each event of an FLP file's bytes: value is an int for fixed-size events and bytes for
    sized ones. A truncated or damaged stream ends the iteration quietly; a file that is not an FLP raises ValueError."""
    if len(data) < 14 or data[:4] != b"FLhd":
        raise ValueError("not an FLP project (no FLhd header)")
    (hlen,) = struct.unpack_from("<I", data, 4)
    if hlen < 6 or 8 + hlen > len(data):
        raise ValueError("damaged FLP header")
    pos = 8 + hlen
    while pos + 8 <= len(data) and data[pos:pos + 4] != b"FLdt":     # skip any unknown chunk before the data
        (clen,) = struct.unpack_from("<I", data, pos + 4)
        pos += 8 + clen
    if pos + 8 > len(data):
        raise ValueError("FLP project without an FLdt chunk")
    (dlen,) = struct.unpack_from("<I", data, pos + 4)
    pos += 8
    end = min(len(data), pos + dlen)                              # a truncated file: read what is there
    while pos < end:
        eid = data[pos]
        pos += 1
        if eid < 64:
            if pos + 1 > end:
                return
            yield eid, data[pos]
            pos += 1
        elif eid < 128:
            if pos + 2 > end:
                return
            yield eid, struct.unpack_from("<H", data, pos)[0]
            pos += 2
        elif eid < 192:
            if pos + 4 > end:
                return
            yield eid, struct.unpack_from("<I", data, pos)[0]
            pos += 4
        else:
            size, shift = 0, 0
            while True:                                           # variable-length size, 7 bits a byte, low bits first
                if pos >= end or shift > 28:
                    return
                b = data[pos]
                pos += 1
                size |= (b & 0x7F) << shift
                shift += 7
                if not b & 0x80:
                    break
            if pos + size > end:
                return
            yield eid, data[pos:pos + size]
            pos += size


def _parse_flp(path: Path) -> ProjectFingerprint:
    fp = ProjectFingerprint(path=str(path), daw="flp")
    data = _read_capped(path)
    header_channels = struct.unpack_from("<H", data, 10)[0] if len(data) >= 14 and data[:4] == b"FLhd" else 0
    fine = legacy = None
    num = den = None
    channels = 0
    plugins, channel_names, markers = [], [], []
    for eid, val in iter_flp_events(data):
        if eid == FLP_TIMESIG_NUM:
            num = val
        elif eid == FLP_TIMESIG_DEN:
            den = val
        elif eid == FLP_NEW_CHANNEL:
            channels += 1
        elif eid == FLP_LEGACY_TEMPO:
            legacy = _valid_bpm(val)
        elif eid == FLP_FINE_TEMPO:
            fine = _valid_bpm(val / 1000.0) or fine
        elif eid == FLP_TITLE:
            fp.title = _flp_text(val)
        elif eid == FLP_PLUGIN_NAME:
            plugins.append(_flp_text(val))
        elif eid == FLP_CHANNEL_NAME:
            channel_names.append(_flp_text(val))
        elif eid == FLP_MARKER_NAME:
            markers.append(_flp_text(val))
    fp.bpm = fine if fine is not None else legacy
    if num is not None and den is not None:
        fp.meter = _valid_meter(num, den)
    fp.track_count = channels or (header_channels if 0 < header_channels <= 4096 else 0)
    fp.plugins = sorted(set(_uniq(plugins)), key=str.lower)
    fp.track_names = _uniq(channel_names)
    fp.sections = [m for m in markers if m][:MAX_SECTIONS]
    return fp


# ---------------------------------------------------------------------------------------------------- HypnoMix / JSON
def _name_of(x: Any) -> str:
    if isinstance(x, dict):
        return _clean(x.get("name") if isinstance(x.get("name"), str) else "")
    return _clean(x) if isinstance(x, str) else ""


def _parse_json_project(path: Path) -> ProjectFingerprint:
    fp = ProjectFingerprint(path=str(path), daw="hypnomix")
    data = json.loads(_read_capped(path).decode("utf-8", errors="replace"))
    if not isinstance(data, dict):
        return fp
    fp.bpm = _valid_bpm(data.get("bpm")) or _valid_bpm(data.get("tempo"))
    meter = data.get("meter") or data.get("time_signature")
    if isinstance(meter, str):
        fp.meter = _clean(meter, 12)
    elif isinstance(meter, (list, tuple)) and len(meter) == 2:
        fp.meter = _valid_meter(meter[0], meter[1])
    key = data.get("key") or data.get("musical_key")
    if isinstance(key, str):
        fp.key = _clean(key, 24)
    title = data.get("title") or data.get("name")
    if isinstance(title, str):
        fp.title = _clean(title)
    tracks = data.get("tracks")
    if isinstance(tracks, list):
        fp.track_count = len(tracks)
        plugs: list[str] = []
        names: list[str] = []
        for t in tracks[:4096]:
            if not isinstance(t, dict):
                continue
            names.append(_name_of(t))
            fx = t.get("plugins") or t.get("fx") or []
            if isinstance(fx, list):
                plugs.extend(_name_of(pl) for pl in fx[:256])
        fp.plugins = sorted(set(_uniq(plugs)), key=str.lower)
        fp.track_names = _uniq(names)
    sections = data.get("sections") or data.get("markers")
    if isinstance(sections, list):
        fp.sections = [s for s in (_name_of(x) for x in sections[:1024]) if s][:MAX_SECTIONS]
    return fp


PARSERS = {".als": _parse_als, ".rpp": _parse_rpp, ".flp": _parse_flp, ".hypnomix": _parse_json_project, ".json": _parse_json_project}


def parse_project(path: Path) -> ProjectFingerprint | None:
    """One project's fingerprint, or None for an unsupported file or a JSON file that is not a project."""
    path = Path(path)
    parser = PARSERS.get(path.suffix.lower())
    if parser is None:
        return None
    fp = parser(path)
    if parser is _parse_json_project and not (fp.bpm or fp.track_count or fp.plugins or fp.key):
        return None
    return fp


# ---------------------------------------------------------------------------------------------------- the walk
def iter_project_files(root: Path, max_files: int = DEFAULT_MAX_FILES, deadline: float | None = None):
    """Project files under `root` (never through a symbolic link or reparse point), in a stable order, at most
    `max_files`. Yields (path, None) for each file and, if the cap or the deadline cut the walk short, a last
    (None, "truncated")."""
    root = Path(root)
    found = 0
    for dirpath, dirs, filenames in os.walk(root, followlinks=False):
        keep = []
        for d in sorted(dirs):
            if d.startswith(".") or d.lower() in SKIP_DIRS:
                continue
            try:
                if _is_link_or_reparse(os.lstat(os.path.join(dirpath, d))):
                    continue
            except OSError:
                continue
            keep.append(d)
        dirs[:] = keep
        for fn in sorted(filenames):
            if fn.startswith(".") or os.path.splitext(fn)[1].lower() not in SUPPORTED_EXTS:
                continue
            p = os.path.join(dirpath, fn)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if _is_link_or_reparse(st) or not stat.S_ISREG(st.st_mode) or st.st_size == 0 or st.st_size > MAX_PROJECT_BYTES:
                continue
            if found >= max_files or (deadline is not None and time.monotonic() > deadline):
                yield None, "truncated"
                return
            found += 1
            yield Path(p), None


def _bucket(b: float) -> str:
    lo = int(b // 10) * 10
    return f"{lo}-{lo + 9} BPM"


def _flow(sections: list[str]) -> list[str]:
    out: list[str] = []
    for s in sections:
        n = normalize_section(s)
        if n and (not out or out[-1] != n):
            out.append(n)
    return out


def summarize(root: str, fps: list[ProjectFingerprint], files_skipped: int = 0, truncated: bool = False) -> StyleDNAReport:
    daws = collections.Counter(f.daw for f in fps)
    bpms = [f.bpm for f in fps if f.bpm is not None]
    buckets = collections.Counter(_bucket(b) for b in bpms)
    meters = collections.Counter(f.meter for f in fps if f.meter)
    keys = collections.Counter(f.key for f in fps if f.key)
    plugins = collections.Counter(pl for f in fps for pl in set(f.plugins))
    track_names = collections.Counter(n.title() for f in fps for n in {normalize_section(x) for x in f.track_names} if n)
    flows = [_flow(f.sections) for f in fps]
    sections = collections.Counter(s for fl in flows for s in set(fl))
    openers = collections.Counter(fl[0] for fl in flows if fl)
    closers = collections.Counter(fl[-1] for fl in flows if len(fl) >= 2)
    full_flows = collections.Counter(" > ".join(fl) for fl in flows if len(fl) >= 2)
    counts = [f.track_count for f in fps if f.track_count]
    sweet = None
    if len(bpms) >= 4:
        q = statistics.quantiles(bpms, n=4)
        sweet = (round(q[0], 1), round(q[2], 1))
    elif bpms:
        sweet = (round(min(bpms), 1), round(max(bpms), 1))
    return StyleDNAReport(
        root=str(root),
        projects_scanned=len(fps),
        daws=dict(daws.most_common()),
        bpm_median=round(statistics.median(bpms), 1) if bpms else None,
        bpm_min=round(min(bpms), 1) if bpms else None,
        bpm_max=round(max(bpms), 1) if bpms else None,
        bpm_buckets=dict(sorted(buckets.items(), key=lambda kv: int(kv[0].split("-", 1)[0]))),
        top_meters=meters.most_common(5),
        top_keys=keys.most_common(8),
        avg_track_count=round(statistics.mean(counts), 1) if counts else 0.0,
        top_plugins=plugins.most_common(15),
        top_sections=sections.most_common(12),
        projects=fps,
        bpm_sweet_spot=sweet,
        track_count_median=round(statistics.median(counts), 1) if counts else None,
        track_count_min=min(counts) if counts else None,
        track_count_max=max(counts) if counts else None,
        top_track_names=track_names.most_common(12),
        top_openers=openers.most_common(3),
        top_closers=closers.most_common(3),
        top_flows=[(k, v) for k, v in full_flows.most_common(3)],
        files_skipped=files_skipped,
        truncated=truncated,
    )


def analyze_folder(folder, max_files: int = DEFAULT_MAX_FILES, budget_sec: float | None = None) -> StyleDNAReport:
    """The Style-DNA of every project file under `folder` (at most `max_files`, and at most `budget_sec` seconds of
    walking when given). A folder that does not exist raises FileNotFoundError; a file, NotADirectoryError."""
    root = Path(folder).expanduser()
    if not root.exists():
        raise FileNotFoundError(f"no such folder: {root}")
    if not root.is_dir():
        raise NotADirectoryError(f"not a folder: {root}")
    root = root.resolve()
    max_files = max(1, int(max_files))
    deadline = time.monotonic() + budget_sec if budget_sec else None
    fps: list[ProjectFingerprint] = []
    skipped = 0
    truncated = False
    for p, flag in iter_project_files(root, max_files=max_files, deadline=deadline):
        if flag:
            truncated = True
            break
        try:
            fp = parse_project(p)
        except Exception:                                # a damaged, hostile or unreadable file is skipped, never fatal
            skipped += 1
            continue
        if fp is None:
            skipped += 1
            continue
        fps.append(fp)
    return summarize(str(root), fps, files_skipped=skipped, truncated=truncated)


def scan_projects(root: Path, max_files: int = DEFAULT_MAX_FILES) -> StyleDNAReport:
    """Kept for callers of the first version: the same as analyze_folder."""
    return analyze_folder(root, max_files=max_files)


def report_to_dict(rep: StyleDNAReport) -> dict:
    """The report as plain JSON-ready data (tuples become lists)."""
    return json.loads(json.dumps(asdict(rep)))


# ---------------------------------------------------------------------------------------------------- rendering
def render_markdown(rep: StyleDNAReport) -> str:
    """A short summary (the first version's output)."""
    lines = [
        f"# Producer Style-DNA Report - `{rep.root}`",
        "",
        f"- **Projects analyzed:** {rep.projects_scanned} ({', '.join(f'{k}: {v}' for k, v in rep.daws.items()) or 'none'})",
        f"- **Tempo (BPM):** median `{rep.bpm_median}` (range `{rep.bpm_min}`-`{rep.bpm_max}`)",
        f"- **Avg track density:** `{rep.avg_track_count}` tracks/project",
    ]
    if rep.top_meters:
        lines.append("- **Meters:** " + ", ".join(f"{m} ({c})" for m, c in rep.top_meters))
    if rep.top_keys:
        lines.append("- **Top keys:** " + ", ".join(f"{k} ({c})" for k, c in rep.top_keys))
    if rep.top_plugins:
        lines.append("- **Signature plugins:** " + ", ".join(f"{p} ({c})" for p, c in rep.top_plugins[:10]))
    if rep.top_sections:
        lines.append("- **Common sections:** " + ", ".join(f"{s} ({c})" for s, c in rep.top_sections[:10]))
    return "\n".join(lines) + "\n"


DAW_LABELS = {"ableton": "Ableton Live (.als)", "reaper": "REAPER (.rpp)", "flp": "FLP projects (.flp)", "hypnomix": "HypnoMix / JSON"}


def _md(s: Any) -> str:
    """Text safe inside a Markdown table cell or list item."""
    return (
        _clean(str(s), 160)
        .replace("|", "/")
        .replace("`", "'")
        .replace("<", "(")
        .replace("[", "(")
        .replace("]", ")")
    )


def _pct(n: int, total: int) -> str:
    return f"{round(100.0 * n / total)}%" if total else "0%"


def _density(avg: float) -> str:
    if avg <= 0:
        return "unknown"
    if avg < 8:
        return "sparse / minimal"
    if avg <= 24:
        return "moderate"
    if avg <= 48:
        return "dense"
    return "very dense / orchestral"


def render_music_md(report: StyleDNAReport, producer_name: str = "") -> str:
    """A `MUSIC.md` producer style guide: the taste in the projects, written for a person and for the Assistant."""
    rep = report
    who = _md(producer_name) or "Producer"
    n = rep.projects_scanned
    bpm_total = sum(rep.bpm_buckets.values())
    out = [
        f"# MUSIC.md - {who} style guide",
        "",
        f"> Producer Style-DNA from **{n}** project{'s' if n != 1 else ''}, generated by HypnoMix on "
        f"{time.strftime('%Y-%m-%d')}. A taste profile in the spirit of a DESIGN.md: give it to the Assistant "
        "(Taste Memory) so suggestions start from how this producer actually works.",
        "",
    ]
    if n == 0:
        out += ["_No readable projects were found (supported: .als, .rpp, .flp, .hypnomix, .json)._", ""]
        return "\n".join(out)

    out += ["## At a glance", "", "| Trait | Value |", "| --- | --- |"]
    if rep.bpm_median is not None:
        sweet = f" (sweet spot {rep.bpm_sweet_spot[0]:g}-{rep.bpm_sweet_spot[1]:g})" if rep.bpm_sweet_spot else ""
        out.append(f"| Tempo | {rep.bpm_median:g} BPM median{sweet} |")
    if rep.top_meters:
        out.append(f"| Meter | {_md(rep.top_meters[0][0])} |")
    if rep.top_keys:
        out.append(f"| Key | {_md(rep.top_keys[0][0])} |")
    if rep.avg_track_count:
        out.append(f"| Tracks per project | {rep.avg_track_count:g} on average ({_density(rep.avg_track_count)}) |")
    if rep.top_plugins:
        out.append(f"| Go-to plug-in | {_md(rep.top_plugins[0][0])} |")
    if rep.top_flows:
        out.append(f"| Typical form | {_md(rep.top_flows[0][0])} |")
    out.append("")

    out += ["## DAW breakdown", ""]
    for daw, c in rep.daws.items():
        out.append(f"- **{_md(DAW_LABELS.get(daw, daw))}:** {c} ({_pct(c, n)})")
    if rep.files_skipped:
        out.append(f"- _{rep.files_skipped} file(s) skipped (damaged, not a project, or refused as unsafe)._")
    if rep.truncated:
        out.append("- _The scan stopped at its file or time limit; a smaller folder gives a complete picture._")
    out.append("")

    out += ["## Tempo", ""]
    if rep.bpm_median is None:
        out += ["_No tempo found._", ""]
    else:
        out.append(f"- **Median:** {rep.bpm_median:g} BPM; range {rep.bpm_min:g}-{rep.bpm_max:g} BPM")
        if rep.bpm_sweet_spot:
            out.append(f"- **Sweet spot (middle half of projects):** {rep.bpm_sweet_spot[0]:g}-{rep.bpm_sweet_spot[1]:g} BPM")
        out += ["", "```text"]
        peak = max(rep.bpm_buckets.values()) if rep.bpm_buckets else 1
        for label, c in rep.bpm_buckets.items():
            bar = "#" * max(1, round(24 * c / peak))
            out.append(f"{label:>13} | {bar} {c} ({_pct(c, bpm_total)})")
        out += ["```", ""]

    out += ["## Meter & key", ""]
    if rep.top_meters:
        out.append("- **Time signatures:** " + ", ".join(f"{_md(m)} ({_pct(c, n)})" for m, c in rep.top_meters))
    else:
        out.append("- **Time signatures:** not stated in these projects")
    if rep.top_keys:
        out.append("- **Keys:** " + ", ".join(f"{_md(k)} ({c})" for k, c in rep.top_keys))
    else:
        out.append("- **Keys:** not stated in these projects (most DAW files do not store one)")
    out.append("")

    out += ["## Arrangement density", ""]
    if rep.avg_track_count:
        out.append(f"- **Tracks / channels per project:** {rep.avg_track_count:g} average, {rep.track_count_median:g} median "
                   f"(smallest {rep.track_count_min}, largest {rep.track_count_max}) - {_density(rep.avg_track_count)}")
    if rep.top_track_names:
        out.append("- **Recurring tracks / instrument roles:** " + ", ".join(f"{_md(t)} ({c})" for t, c in rep.top_track_names))
    out.append("")

    out += ["## Signature plug-ins & synths", ""]
    if rep.top_plugins:
        for p, c in rep.top_plugins:
            out.append(f"- **{_md(p)}** - in {c} project{'s' if c != 1 else ''} ({_pct(c, n)})")
    else:
        out.append("_No third-party or named plug-ins found._")
    out.append("")

    out += ["## Song structure", ""]
    if rep.top_sections:
        out.append("- **Recurring sections / markers:** " + ", ".join(f"{_md(s)} ({c})" for s, c in rep.top_sections))
        if rep.top_openers:
            out.append("- **Usually opens with:** " + ", ".join(f"{_md(s)} ({c})" for s, c in rep.top_openers))
        if rep.top_closers:
            out.append("- **Usually ends with:** " + ", ".join(f"{_md(s)} ({c})" for s, c in rep.top_closers))
        for flow, c in rep.top_flows:
            out.append(f"- **Form seen {c}x:** {_md(flow)}")
    else:
        out.append("_No section markers or locators found._")
    out.append("")

    out += ["## Producer notes (for the Assistant / Taste Memory)", ""]
    notes = []
    if rep.bpm_median is not None:
        lo, hi = rep.bpm_sweet_spot or (rep.bpm_median, rep.bpm_median)
        notes.append(f"Start new ideas at **{rep.bpm_median:g} BPM**; stay within {lo:g}-{hi:g} BPM unless asked otherwise.")
    if rep.top_meters:
        notes.append(f"Default to **{_md(rep.top_meters[0][0])}**" + (
            f"; {_md(rep.top_meters[1][0])} shows up too." if len(rep.top_meters) > 1 else "."))
    if rep.top_keys:
        notes.append("Favour the keys " + ", ".join(_md(k) for k, _ in rep.top_keys[:3]) + " when suggesting harmony.")
    if rep.avg_track_count:
        notes.append(f"Expect about **{round(rep.avg_track_count)} tracks**: keep suggestions {_density(rep.avg_track_count)} in scope.")
    if rep.top_plugins:
        notes.append("Reach for " + ", ".join(f"**{_md(p)}**" for p, _ in rep.top_plugins[:5]) + " first when proposing sounds or chains.")
    if rep.top_track_names:
        notes.append("Typical roles to fill: " + ", ".join(_md(t) for t, _ in rep.top_track_names[:6]) + ".")
    if rep.top_flows:
        notes.append(f"Lay arrangements out as **{_md(rep.top_flows[0][0])}**.")
    elif rep.top_sections:
        notes.append("Name sections like the producer does: " + ", ".join(_md(s) for s, _ in rep.top_sections[:6]) + ".")
    notes.append("Treat this profile as a starting point, not a rule: ask before breaking a habit on purpose.")
    out += [f"- {x}" for x in notes] + [""]

    out += ["## Projects analyzed", "", "| Project | DAW | BPM | Meter | Tracks |", "| --- | --- | --- | --- | --- |"]
    for f in rep.projects[:25]:
        try:
            name = os.path.relpath(f.path, rep.root)
        except ValueError:
            name = os.path.basename(f.path)
        out.append(f"| {_md(name)} | {_md(f.daw)} | {f.bpm if f.bpm is not None else '-'} | {_md(f.meter) or '-'} | {f.track_count} |")
    if len(rep.projects) > 25:
        out.append(f"| ... and {len(rep.projects) - 25} more | | | | |")
    out.append("")
    return "\n".join(out)


def save_music_md(report, dest: Path, producer_name: str = "") -> Path:
    """Write `MUSIC.md` to `dest` atomically (a temporary file beside it, then os.replace). `report` is a StyleDNAReport
    or already-rendered text. A `dest` that is a symbolic link, a reparse point or a folder is refused (ValueError /
    IsADirectoryError); os.replace renames over the path itself, so a link made after the check is replaced, never
    followed."""
    text = report if isinstance(report, str) else render_music_md(report, producer_name)
    dest = Path(dest)
    try:
        st = os.lstat(dest)
    except FileNotFoundError:
        st = None
    if st is not None:
        if _is_link_or_reparse(st):
            raise ValueError(f"refusing to write through a symbolic link: {dest}")
        if stat.S_ISDIR(st.st_mode):
            raise IsADirectoryError(f"{dest} is a folder")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.parent / f".{dest.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(str(tmp), flags, 0o644)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(str(tmp), str(dest))
    except BaseException:
        try:
            os.unlink(str(tmp))
        except OSError:
            pass
        raise
    return dest


# ---------------------------------------------------------------------------------------------------- command line
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m hypnomix.session.style_dna",
                                 description="Analyze a folder of DAW projects for Producer Style-DNA.")
    ap.add_argument("folder", help="folder holding .als, .rpp, .flp, .hypnomix or .json projects")
    ap.add_argument("--json", action="store_true", dest="as_json", help="print the report as JSON")
    ap.add_argument("--music-md", metavar="PATH", help="also write a MUSIC.md producer style guide to PATH")
    ap.add_argument("--max-files", type=int, default=DEFAULT_MAX_FILES, help=f"stop after this many project files (default {DEFAULT_MAX_FILES})")
    ap.add_argument("--producer", default="", help="producer name for the MUSIC.md title")
    args = ap.parse_args(argv)
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        rep = analyze_folder(Path(args.folder), max_files=args.max_files)
    except (FileNotFoundError, NotADirectoryError) as e:
        print(f"style_dna: {e}", file=sys.stderr)
        return 2
    if args.music_md:
        try:
            out = save_music_md(rep, Path(args.music_md).expanduser(), producer_name=args.producer)
        except (OSError, ValueError) as e:
            print(f"style_dna: could not write MUSIC.md: {e}", file=sys.stderr)
            return 1
        print(f"wrote {out}", file=sys.stderr)
    if args.as_json:
        print(json.dumps(report_to_dict(rep), indent=2))
    elif not args.music_md:
        print(render_markdown(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
