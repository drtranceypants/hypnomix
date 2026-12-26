"""The song's own tracks, as the session plays them, for the tools that listen to the song or cut pieces from it.

The page sends `host_mix`: one entry for every clip that is heard, with its track's name, where it plays (`start_s`), from
where in its file (`offset_s`), for how long (`length_s`), how loud and on which side, and the file or the two files (left
and right) the engine keeps for it. The files alone do not say this: read from its start, a clip that was cut or moved is
heard at the wrong place, and a stereo recording is two half recordings.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

HARMONIC, DRUMS, VOCALS = "harmonic", "drums", "vocals"
MAX_CLIPS = 1000


def _finite(v: Any, default: float = 0.0) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError, OverflowError):
        return default
    return x if x == x and abs(x) != float("inf") else default


def _files(entry: dict[str, Any]) -> list[Path]:
    pair = entry.get("paths")
    raw = list(pair)[:2] if isinstance(pair, (list, tuple)) and len(pair) > 1 else [entry.get("path")]
    out = []
    for r in raw:
        text = str(r or "").strip()
        try:
            p = Path(text).expanduser() if text and "\x00" not in text else None
            if p is None or not p.is_file():
                return []
        except (OSError, RuntimeError, ValueError):
            return []
        out.append(p)
    return out


def role(entry: dict[str, Any]) -> str:
    """What the clip's track plays, in the sample flip's words: its name says so, else the name of its file."""
    from hypnomix.app import daw_sample_flip as DSF

    if entry.get("vocal"):
        return "vocals"
    by_name = DSF._classify_stem_path(str(entry.get("name") or "")) if entry.get("name") else "other"
    if by_name != "other":
        return by_name
    pair = entry.get("paths")
    return DSF._classify_stem_path(str(entry.get("path") or (pair[0] if isinstance(pair, (list, tuple)) and pair else "")))


def kind(entry: dict[str, Any]) -> str:
    r = role(entry)
    return r if r in (DRUMS, VOCALS) else HARMONIC


def clips(host_mix: Any) -> list[dict[str, Any]]:
    """The clips whose audio is there to be read."""
    if not isinstance(host_mix, list):
        return []
    return [x for x in host_mix[:MAX_CLIPS] if isinstance(x, dict) and not x.get("muted") and _files(x)]


def _track(entry: dict[str, Any]) -> str:
    return str(entry.get("track") or entry.get("name") or entry.get("path") or "")


def sources(song: list[dict[str, Any]], want: str, first_track_only: bool = False) -> list[dict[str, Any]]:
    """The clips of one kind as the analysis reads them (one entry a file), at the level the track plays them."""
    picked = [x for x in song if kind(x) == want]
    if first_track_only and picked:
        picked = [x for x in picked if _track(x) == _track(picked[0])]
    out = []
    for x in picked:
        files = _files(x)
        weight = 10.0 ** (max(-120.0, min(24.0, _finite(x.get("gain_db")))) / 20.0) / max(1, len(files))
        start, offset, length = _finite(x.get("start_s")), max(0.0, _finite(x.get("offset_s"))), _finite(x.get("length_s"))
        if start < 0:                                       # it began before bar 1: only what is left of it plays
            offset, length, start = offset - start, length + start if length > 0 else 0.0, 0.0
            if _finite(x.get("length_s")) > 0 and length <= 0:
                continue
        out += [{"path": f, "start_sec": start, "src_offset_sec": offset, "length_sec": length if length > 0 else None,
                 "name": str(x.get("name") or f.stem), "weight": weight} for f in files]
    return out


def write_parts(song: list[dict[str, Any]], folder: Path, sr: int, seconds: float, leave_out: Any = None,
                ) -> tuple[list[str], list[str], int]:
    """The parts the sample flip cuts from, one file a track, in song time: every voice, and the first track of each other
    kind (those are the ones it reads). Returns (all files, the voices among them, how many clips `leave_out` refused).
    A track the person marked as not to be touched (`keep`) is not cut from."""
    import numpy as np
    import soundfile as sf

    from hypnomix.app import daw_render as DREN

    tracks: dict[str, list[dict[str, Any]]] = {}
    refused = 0
    for x in song:
        if x.get("keep"):
            continue
        if leave_out is not None and any(leave_out(f) for f in _files(x)):
            refused += 1
            continue
        tracks.setdefault(_track(x), []).append(x)
    files: list[str] = []
    voices: list[str] = []
    have: set[str] = set()
    for i, xs in enumerate(tracks.values()):
        r = role(xs[0])
        if r != "vocals" and r in have:
            continue
        audio, _ = DREN._load_and_sum_host_audio(xs, None, sr=sr, target_len=max(1, int(round(seconds * sr))), with_lufs=False)
        if audio is None or float(np.max(np.abs(audio))) < 1e-5:
            continue
        have.add(r)
        name = re.sub(r"[^\w .()-]+", "-", str(xs[0].get("name") or "")).strip(" .")[:60]
        dest = folder / str(i) / (f"{name}.wav" if r != "other" and role({"name": name}) == r else f"{r} {name}".strip() + ".wav")
        dest.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(dest), audio.astype("float32"), sr, subtype="FLOAT")
        files.append(str(dest))
        if r == "vocals":
            voices.append(str(dest))
    return files, voices, refused
