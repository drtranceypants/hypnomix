"""Where the faders of new tracks start, so that they sit level with the song's own parts or a little under them.

A rendered stem is measured from its file (daw_remix._level_beside). A new instrument track has no file: how loud it is
depends on the synth or the drum kit the engine plays it with. So a few bars of every new track are played into files,
before its fader, and set beside the song's own tracks with the same rule (session/part_levels.py).

    POST /api/daw/parts/levels
    {"parts": [{"id": "12", "role": "drums", "muted": false, "bars": [0, 1, 2]}], "bar_sec": [0.0, 2.5, …],
     "origin_s": 0.0, "host_mix": [clips as the session plays them], "companion_balance": "tucked", "taste": {…}}
    -> {"ok": true, "levels": {"12": {"fader_db": -3.4, "words": "The new beat sits 2 dB under your drums."}}}

`bar_sec` says where each bar starts in the session, `bars` in which of them a part has notes, `origin_s` from where
`host_mix` counts. A part with `like` ({"path", "start_s", "fader_db"}) is set as loud as that stem of the remix instead: it is
the same part once more, as notes. A part that can't be measured is left out. Nothing in the song is changed; the page
sets the faders.

    POST /api/daw/parts/loudness
    {"tracks": [{"id": "5", "spans": [[0.0, 41.2]]}], "host_mix": [clips as the session plays them]}
    -> {"ok": true, "loudness": {"5": -23.1}, "at": [[8.0, 16.0, ["5"]]]}

How loud tracks are after their effects and before their faders, in a few seconds in which they play: asked before and after
new effects go on them, with the `at` of the first answer the second time, it says what the effects did to the level.
"""
from __future__ import annotations

import math
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

ROUTE = "/api/daw/parts/levels"
LOUDNESS_ROUTE = "/api/daw/parts/loudness"
STEP_S = 2.0                     # the "bars" a track's loudness is measured in: it needs no tempo
WINDOW_BARS = 4                  # enough for a steady level, and quick to play
MAX_WINDOWS = 3                  # more only when parts never play together
MAX_PARTS = 48
MAX_BARS = 1024
_WAIT_S = 180.0
ROLES = {"sub": "sub_bass", "wobble": "wobble_bass", "bass": "synth_bass", "riser": "fx", "risers": "fx", "chords": "pad",
         "pads": "pad", "lead": "keys", "arp": "keys"}


def _number(v: Any, what: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"{what} must be a number")
    return float(v)


def read_request(body: Any) -> tuple[list[dict[str, Any]], list[float], float]:
    """The parts, where each bar starts (one more than there are bars), and where the song's clips count from."""
    b = body if isinstance(body, dict) else {}
    raw = b.get("bar_sec")
    if not isinstance(raw, list) or not 2 <= len(raw) <= MAX_BARS + 1:
        raise ValueError("bar_sec must list where each bar starts, and where the last one ends")
    bar_sec = [_number(x, "bar_sec") for x in raw]
    if bar_sec[0] < 0 or any(c - a <= 0.05 for a, c in zip(bar_sec, bar_sec[1:])):
        raise ValueError("bar_sec must rise from bar to bar")
    rows = b.get("parts")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_PARTS:
        raise ValueError(f"parts must list 1 to {MAX_PARTS} tracks")
    parts = []
    for r in rows:
        if not isinstance(r, dict) or not str(r.get("id") or "").strip():
            raise ValueError("a part needs the id of its track")
        role = str(r.get("role") or "").strip().lower()
        bars = {int(x) for x in r.get("bars") or [] if isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x < len(raw) - 1}
        like = r.get("like") if isinstance(r.get("like"), dict) and r["like"].get("path") else None
        if like is not None:
            like = {"path": str(like["path"]), "start_s": _number(like.get("start_s") or 0.0, "start_s"),
                    "fader_db": _number(like.get("fader_db") or 0.0, "fader_db")}
        parts.append({"id": str(r["id"]).strip(), "role": ROLES.get(role, role), "muted": bool(r.get("muted")), "bars": bars, "like": like})
    return parts, bar_sec, _number(b.get("origin_s") or 0.0, "origin_s")


def song_bars(host_mix: list[dict[str, Any]], bar_sec: list[float], origin_s: float) -> set[int]:
    """The bars in which a clip of the song is there to be compared with."""
    from hypnomix.app.daw_song_parts import _finite
    out = set()
    for x in host_mix:
        a = _finite(x.get("start_s")) + origin_s
        length = _finite(x.get("length_s"))
        z = a + length if length > 0 else math.inf
        out |= {i for i in range(len(bar_sec) - 1) if bar_sec[i] < z - 0.05 and bar_sec[i + 1] > a + 0.05}
    return out


def windows(plays: dict[str, set[int]], bars: int) -> list[tuple[int, int, list[str]]]:
    """A few short stretches in which every part plays at least once: [(first bar, end bar, ids of the parts)]."""
    size = min(WINDOW_BARS, bars)
    left = {k: v for k, v in plays.items() if v}
    out = []
    while left and len(out) < MAX_WINDOWS:
        def worth(first: int) -> tuple[int, int]:
            here = set(range(first, first + size))
            hit = [len(v & here) for v in left.values()]
            return sum(1 for n, v in zip(hit, left.values()) if n >= min(2, len(v))), sum(hit)
        first = max(range(bars - size + 1), key=worth)
        here = set(range(first, first + size))
        ids = [k for k, v in left.items() if len(v & here) >= min(2, len(v))]
        if not ids:
            break
        out.append((first, first + size, ids))
        for k in ids:
            del left[k]
    return out


def _play_into_files(engine: Any, ids: list[str], rate: int, a: float, b: float, folder: Path) -> dict[str, Path]:
    from hypnomix.app.daw_measure_render import _engine_tool
    r = _engine_tool(engine, "stems_export", {
        "tracks": ids, "tap": "pre_fader", "folder": str(folder), "name_pattern": "{index}", "bit_depth": 32,
        "start_samples": int(round(a * rate)), "end_samples": int(round(b * rate)), "wait_ms": int(_WAIT_S * 1000)}, timeout=_WAIT_S + 15.0)
    job, until = r.get("jobId"), time.monotonic() + _WAIT_S
    while r.get("state") == "running" and job and time.monotonic() < until:
        time.sleep(0.25)
        r = _engine_tool(engine, "export_status", {"job_id": job}, timeout=15.0)
    if r.get("state") not in ("done", "ok"):
        raise RuntimeError(str(r.get("error") or "the engine did not play the new tracks"))
    out = {}
    for st in r.get("stems") or []:
        p = Path(str(st.get("path") or ""))
        if p.is_file() and folder in p.parents:
            out[str(st.get("trackId"))] = p
    return out


def _like(like: dict[str, Any], mine: dict[str, Any], a: float, bar_s: float, count: int) -> dict[str, Any] | None:
    """The fader at which a track is as loud as the stem that plays the same part."""
    import numpy as np
    import soundfile as sf

    from hypnomix.app import daw_remix as DR
    from hypnomix.session import part_levels as PL
    with sf.SoundFile(like["path"]) as fh:
        at = int(round((a - like["start_s"]) * fh.samplerate))
        if at >= fh.frames:
            return None
        fh.seek(max(0, at))
        y = fh.read(max(0, int(round(count * bar_s * fh.samplerate)) + min(0, at)), dtype="float32", always_2d=True)
        if at < 0:
            y = np.concatenate([np.zeros((-at, y.shape[1]), dtype=y.dtype), y])
        stem = PL.profile(y, fh.samplerate, bar_s, count)
    both = PL._plays(stem["k"]) & PL._plays(mine["k"])
    theirs, ours = PL._mean_lu(stem["k"], both), PL._mean_lu(mine["k"], both)
    if theirs is None or ours is None:
        return None
    return {"fader_db": round(max(-60.0, min(DR.FADER_MAX_DB, like["fader_db"] + theirs - ours)), 2), "words": ""}


def levels(engine: Any, body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    import numpy as np
    import soundfile as sf

    from hypnomix.app import daw_remix as DR
    from hypnomix.app import daw_render as DREN
    from hypnomix.app import daw_song_parts as SP
    from hypnomix.app.daw_measure_render import _engine_tool
    from hypnomix.session import part_levels as PL

    parts, bar_sec, origin = read_request(body)
    song = SP.clips(body.get("host_mix"))
    beside = song_bars(song, bar_sec, origin)
    todo = windows({p["id"]: p["bars"] if p["like"] else p["bars"] & beside for p in parts}, len(bar_sec) - 1)
    if not todo:
        return {}
    info = _engine_tool(engine, "session_get_info", {}, timeout=15.0)
    rate = int(_number(info.get("sampleRate") or 48000, "sampleRate"))
    role_of = {p["id"]: p["role"] for p in parts}
    muted = {p["id"] for p in parts if p["muted"]}
    like = {p["id"]: p["like"] for p in parts if p["like"]}
    base = DR._UNDER_BY_BALANCE.get(str(body.get("companion_balance") or "tucked"), 0.0)
    taste = DR._taste_faders(body.get("taste"))
    out: dict[str, dict[str, Any]] = {}
    for first, end, ids in todo:
        a, b = bar_sec[first], bar_sec[end]
        count, bar_s = end - first, (b - a) / (end - first)
        folder = Path(tempfile.mkdtemp(prefix="hypnomix-levels-")).resolve()
        try:
            new = {}
            for tid, path in _play_into_files(engine, ids, rate, a, b, folder).items():
                y, sr = sf.read(str(path), dtype="float32", always_2d=True)
                if tid in role_of and y.size and float(np.max(np.abs(y))) > 1e-5:
                    new[tid] = PL.profile(y, sr, bar_s, count)
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        for tid in [t for t in new if t in like]:
            got_like = _like(like[tid], new.pop(tid), a, bar_s, count)
            if got_like is not None:
                out[tid] = got_like
        if not new or not song:
            continue
        here = [dict(x, start_s=SP._finite(x.get("start_s")) + origin - a) for x in song]
        own = DR._own_profiles({"host_mix": here}, [], None, DREN, rate, int(round((b - a) * rate)), bar_s, count)
        if not own:
            continue
        together: dict[str, str] = {}                  # what is heard at once shares the room the voice leaves; the rest is ready for when it is switched on
        for tid in new:
            if tid not in muted:
                together.setdefault(role_of[tid], tid)
        for group in [list(together.values()), *([t] for t in new if t not in together.values())]:
            profiles = {role_of[t]: new[t] for t in group}
            got = PL.place(profiles, own, None, {r: base - taste.get(r, 0.0) for r in profiles}) if profiles else {}
            for t in group:
                if (r := got.get(role_of[t])) is not None:
                    fader = r["gain_db"] + r["sections"][0]["db"]
                    out[t] = {"fader_db": round(max(-60.0, min(DR.FADER_MAX_DB, fader)), 2), "words": r["words"]}
    return out


def _sounding(song: list[dict[str, Any]], count: int) -> dict[str, set[int]]:
    """In which steps of the song each track's own recordings are heard: a stem runs from the first bar to the last, however
    little of it is played. {track id: steps}"""
    import numpy as np
    import soundfile as sf

    from hypnomix.app.daw_song_parts import _files, _finite
    from hypnomix.session import part_levels as PL
    energy: dict[str, Any] = {}
    for x, path in [(x, f) for x in song for f in _files(x)]:
        start, length = _finite(x.get("start_s")), _finite(x.get("length_s"))
        try:
            with sf.SoundFile(str(path)) as fh:
                size = int(round(STEP_S * fh.samplerate))
                fh.seek(min(fh.frames, max(0, int(round(_finite(x.get("offset_s")) * fh.samplerate)))))
                left = int(round(length * fh.samplerate)) if length > 0 else fh.frames
                k = energy.setdefault(str(x.get("track") or ""), np.zeros(count))
                step = start / STEP_S
                while left > 0 and step < count:
                    y = fh.read(min(size, left), dtype="float32", always_2d=True)
                    if not len(y):
                        break
                    if step >= -0.5:
                        k[min(count - 1, max(0, int(round(step))))] += float(np.sum(np.square(y))) / size
                    left -= len(y)
                    step += 1
        except (OSError, RuntimeError):
            continue
    return {t: {int(i) for i in np.flatnonzero(PL._plays(k))} for t, k in energy.items() if k.any()}


def loudness(engine: Any, body: dict[str, Any]) -> dict[str, Any]:
    import soundfile as sf

    from hypnomix.app import daw_song_parts as SP
    from hypnomix.app.daw_measure_render import _engine_tool
    from hypnomix.session import part_levels as PL

    rows = body.get("tracks")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_PARTS or not all(isinstance(r, dict) and str(r.get("id") or "").strip() for r in rows):
        raise ValueError(f"tracks must list 1 to {MAX_PARTS} tracks, each with its id")
    ids = [str(r["id"]).strip() for r in rows]
    if isinstance(body.get("at"), list):
        at = []
        for w in body["at"][:MAX_WINDOWS]:
            if not isinstance(w, (list, tuple)) or len(w) != 3 or not isinstance(w[2], list):
                raise ValueError("at must list [from, to, track ids]")
            a, b = _number(w[0], "at"), _number(w[1], "at")
            if not 0 <= a < b <= a + 60:
                raise ValueError("at must list short stretches of the song")
            at.append((a, b, [t for t in ids if t in w[2]]))
    else:
        plays: dict[str, set[int]] = {}
        for r in rows:
            for span in r.get("spans") or []:
                if not isinstance(span, (list, tuple)) or len(span) != 2:
                    raise ValueError("spans must list [from, to] in seconds")
                a, b = max(0.0, _number(span[0], "spans")), _number(span[1], "spans")
                plays.setdefault(str(r["id"]).strip(), set()).update(range(int(math.ceil(a / STEP_S - 0.05)), min(MAX_BARS, int(b / STEP_S + 0.05))))
        count = max((max(v) + 1 for v in plays.values() if v), default=0)
        if not count:
            return {"loudness": {}, "at": []}
        for t, heard in _sounding(SP.clips(body.get("host_mix")), count).items():
            if t in plays:
                plays[t] = (plays[t] & heard) or plays[t]
        at = [(first * STEP_S, end * STEP_S, who) for first, end, who in windows(plays, count)]
    info = _engine_tool(engine, "session_get_info", {}, timeout=15.0)
    rate = int(_number(info.get("sampleRate") or 48000, "sampleRate"))
    out: dict[str, float] = {}
    for a, b, who in at:
        if not who:
            continue
        folder = Path(tempfile.mkdtemp(prefix="hypnomix-levels-")).resolve()
        try:
            for tid, path in _play_into_files(engine, who, rate, a, b, folder).items():
                y, sr = sf.read(str(path), dtype="float32", always_2d=True)
                k = PL.profile(y, sr, b - a, 1)["k"]
                if tid in who and k[0] > 0 and (lu := PL._mean_lu(k, k > 0)) is not None and lu > PL.QUIET_LU:
                    out[tid] = round(lu, 2)
        finally:
            shutil.rmtree(folder, ignore_errors=True)
    return {"loudness": out, "at": [list(w) for w in at]}


def handle_post(path: str, body: dict[str, Any] | None, engine: Any = None) -> tuple[int, dict[str, Any]] | None:
    if path not in (ROUTE, LOUDNESS_ROUTE):
        return None
    if engine is None:
        return 503, {"ok": False, "error": "the audio engine is not running"}
    try:
        body = body if isinstance(body, dict) else {}
        return 200, {"ok": True, **(loudness(engine, body) if path == LOUDNESS_ROUTE else {"levels": levels(engine, body)})}
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}
    except Exception as e:                             # the engine refused or went away: the page keeps its own start levels
        return 502, {"ok": False, "error": f"The tracks could not be measured: {e}"}
