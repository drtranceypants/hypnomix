"""Producer Style-DNA Analyzer — extract musical & arrangement habits from a folder of DAW projects.

Supports:
  - Ableton Live (`.als`, gzipped XML)
  - REAPER (`.rpp`, plain-text project chunks)
  - HypnoMix / JSON project files (`.hypnomix`, `.json`)

Zero external dependencies beyond Python stdlib; read-only and symlink-safe.
Run: python3 -m hypnomix.session.style_dna /path/to/projects [--json]
"""
from __future__ import annotations

import argparse
import collections
import gzip
import json
import os
import re
import statistics
import sys
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

MAX_PROJECT_BYTES = 25 * 1024 * 1024  # 25 MB safety cap per file
SUPPORTED_EXTS = frozenset({".als", ".rpp", ".hypnomix", ".json"})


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


def _parse_als(path: Path) -> ProjectFingerprint:
    fp = ProjectFingerprint(path=str(path), daw="ableton")
    with gzip.open(path, "rb") as fh:
        raw = fh.read(MAX_PROJECT_BYTES)
    root = ET.fromstring(raw)
    tempo_el = root.find(".//MasterTrack//Tempo/Manual")
    if tempo_el is None:
        tempo_el = root.find(".//Tempo/Manual")
    if tempo_el is not None and tempo_el.attrib.get("Value"):
        try:
            fp.bpm = round(float(tempo_el.attrib["Value"]), 2)
        except ValueError:
            pass
    tracks = root.findall(".//Tracks/*")
    fp.track_count = len(tracks)
    plugins: list[str] = []
    for tag in ("PlugName", "VstPluginInfo/PlugName", "AuPluginInfo/Name"):
        for el in root.findall(f".//{tag}"):
            v = (el.attrib.get("Value") or "").strip()
            if v:
                plugins.append(v)
    fp.plugins = sorted(set(plugins))
    locators = [
        (el.attrib.get("Value") or "").strip()
        for el in root.findall(".//Locator/Name")
        if (el.attrib.get("Value") or "").strip()
    ]
    fp.sections = locators[:32]
    return fp


def _parse_rpp(path: Path) -> ProjectFingerprint:
    fp = ProjectFingerprint(path=str(path), daw="reaper")
    text = path.read_bytes()[:MAX_PROJECT_BYTES].decode("utf-8", errors="ignore")
    m = re.search(r"^\s*TEMPO\s+([0-9]+(?:\.[0-9]+)?)\s+(\d+)\s+(\d+)", text, re.M)
    if m:
        fp.bpm = round(float(m.group(1)), 2)
        fp.meter = f"{m.group(2)}/{m.group(3)}"
    fp.track_count = len(re.findall(r"^\s*<TRACK\b", text, re.M))
    plugs = re.findall(r'^\s*<(?:VST|AU|CLAP|JS)\s+"([^"]+)"', text, re.M)
    fp.plugins = sorted({p.split(":", 1)[-1].strip() for p in plugs if p.strip()})
    markers = re.findall(r'^\s*MARKER\s+\d+\s+[0-9.]+\s+"([^"]+)"', text, re.M)
    fp.sections = [mk.strip() for mk in markers if mk.strip()][:32]
    return fp


def _parse_json_project(path: Path) -> ProjectFingerprint:
    fp = ProjectFingerprint(path=str(path), daw="hypnomix")
    data = json.loads(path.read_bytes()[:MAX_PROJECT_BYTES].decode("utf-8", errors="ignore"))
    if not isinstance(data, dict):
        return fp
    bpm = data.get("bpm") or data.get("tempo")
    if isinstance(bpm, (int, float)) and 20 <= float(bpm) <= 320:
        fp.bpm = round(float(bpm), 2)
    meter = data.get("meter") or data.get("time_signature")
    if isinstance(meter, str):
        fp.meter = meter.strip()
    key = data.get("key") or data.get("musical_key")
    if isinstance(key, str):
        fp.key = key.strip()
    tracks = data.get("tracks")
    if isinstance(tracks, list):
        fp.track_count = len(tracks)
        plugs: set[str] = set()
        for t in tracks:
            if isinstance(t, dict):
                for pl in (t.get("plugins") or t.get("fx") or []):
                    name = pl.get("name") if isinstance(pl, dict) else str(pl)
                    if name and name.strip():
                        plugs.add(name.strip())
        fp.plugins = sorted(plugs)
    sections = data.get("sections") or data.get("markers")
    if isinstance(sections, list):
        fp.sections = [
            (s.get("name") if isinstance(s, dict) else str(s)).strip()
            for s in sections
            if (s.get("name") if isinstance(s, dict) else str(s)).strip()
        ][:32]
    return fp


def scan_projects(root: Path, max_files: int = 500) -> StyleDNAReport:
    root = Path(root).expanduser().resolve()
    fps: list[ProjectFingerprint] = []
    for dirpath, _dirs, filenames in os.walk(root, followlinks=False):
        for fn in sorted(filenames):
            p = Path(dirpath) / fn
            if p.suffix.lower() not in SUPPORTED_EXTS or p.is_symlink():
                continue
            if len(fps) >= max_files:
                break
            try:
                if p.stat().st_size > MAX_PROJECT_BYTES:
                    continue
                ext = p.suffix.lower()
                if ext == ".als":
                    fps.append(_parse_als(p))
                elif ext == ".rpp":
                    fps.append(_parse_rpp(p))
                else:
                    cand = _parse_json_project(p)
                    if cand.bpm or cand.track_count or cand.plugins or cand.key:
                        fps.append(cand)
            except Exception:
                continue

    daws = collections.Counter(f.daw for f in fps)
    bpms = [f.bpm for f in fps if f.bpm is not None]
    buckets = collections.Counter(f"{int(b // 10) * 10}-{int(b // 10) * 10 + 9} BPM" for b in bpms)
    meters = collections.Counter(f.meter for f in fps if f.meter)
    keys = collections.Counter(f.key for f in fps if f.key)
    plugins = collections.Counter(pl for f in fps for pl in f.plugins)
    sections = collections.Counter(sec for f in fps for sec in f.sections)
    avg_tracks = round(statistics.mean(f.track_count for f in fps), 1) if fps else 0.0

    return StyleDNAReport(
        root=str(root),
        projects_scanned=len(fps),
        daws=dict(daws),
        bpm_median=round(statistics.median(bpms), 1) if bpms else None,
        bpm_min=round(min(bpms), 1) if bpms else None,
        bpm_max=round(max(bpms), 1) if bpms else None,
        bpm_buckets=dict(sorted(buckets.items())),
        top_meters=meters.most_common(5),
        top_keys=keys.most_common(8),
        avg_track_count=avg_tracks,
        top_plugins=plugins.most_common(15),
        top_sections=sections.most_common(12),
        projects=fps,
    )


def render_markdown(rep: StyleDNAReport) -> str:
    lines = [
        f"# Producer Style-DNA Report — `{rep.root}`",
        "",
        f"- **Projects analyzed:** {rep.projects_scanned} ({', '.join(f'{k}: {v}' for k, v in rep.daws.items()) or 'none'})",
        f"- **Tempo (BPM):** median `{rep.bpm_median}` (range `{rep.bpm_min}`–`{rep.bpm_max}`)",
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Analyze a folder of DAW projects for Producer Style-DNA.")
    ap.add_argument("folder", help="Root folder containing .als, .rpp, or .hypnomix/.json projects")
    ap.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON instead of Markdown")
    args = ap.parse_args(argv)
    rep = scan_projects(Path(args.folder))
    if args.as_json:
        print(json.dumps(asdict(rep), indent=2))
    else:
        print(render_markdown(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
