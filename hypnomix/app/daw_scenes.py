"""Automatic unique Scene detection + sample-accurate scene slicing for HypnoDAW Session View.

Two jobs:

1. `detect_unique_scenes` finds the song's musically & lyrically distinct sections (Intro, Verse, Pre-Chorus,
   Chorus, Post-Chorus, Bridge, Outro, ...), collapses exact repeats into one scene each, and returns the full
   `arrangement_order` (every section of the song, in playback order, pointing at the scene it repeats).
   With a readable `.ardour` session it listens to the session's own audio: every heard audio track is rendered
   from its regions (`hypnomix.project.ardour.read` + `Project.render`) and measured per bar (per-track level,
   harmonic chroma, vocal syllable rhythm on a 16th-note grid). Without one it falls back to the arrangement
   (region boundaries and source ids) sent by the page.

2. `slice_session_scenes` renders, for every scene, an exact `[start_sample, start_sample + n)` WAV of every
   heard audio track into `<session_dir>/auto_scenes/scene_XX/<track>.wav`. Every clip of a scene has
   the SAME sample length, `round(bars * beats_per_bar * 60 / tempo * sr)`, and starts at the SAME arrangement
   beat, so vocals and instruments stay locked when the scene is launched from cue slots (the old way loaded whole
   regions: a 203-bar drum stem started at bar 1 while the vocal regions started at bar 49). 5 ms edge fades stop
   clicks; tracks that are silent inside a scene are left out of that scene. Nothing in the session is changed:
   the slices are new files, written only under `auto_scenes/`.
"""
from __future__ import annotations

import json
import math
import os
import re
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any

import numpy as np

SUPERCLOCK = 282240000.0
VOCAL_RE = re.compile(r"vox|vocal|voc|lead|sing|rap|lyric|voice|harm|bgv|choir|adlib|ad-lib", re.I)
STRONG_VOCAL_RE = re.compile(r"vox|vocal|voc\b|harmon|choir|bgv|adlib|ad-lib|lyric|singer|rap\b", re.I)
INSTRUMENT_RE = re.compile(r"string|guitar|gtr|pad|synth|drum|kit|bass|sub\b|keys|piano|organ|riser|\bfx\b|perc|"
                           r"808|snare|kick|hat|cymbal|brass|horn|violin|cello|orch|pluck|arp|wobble", re.I)
STEM_AUDIO_EXTS = {".wav", ".aif", ".aiff", ".flac", ".ogg", ".mp3", ".m4a"}
# Not under interchange/: the engine refuses to open a session whose interchange/ holds a folder besides
# <session>/ ("The session's interchange dir is tainted"), so the slices sit next to the session file.
AUTO_DIR = ("auto_scenes",)
MANIFEST = "manifest.json"
ENGINE_VERSION = 6                       # bump when detection / slicing output changes (invalidates the cache)

_SYSTEM_MARKER_FLAGS = frozenset({"IsSessionRange", "IsAutoLoop", "IsAutoPunch", "IsHidden"})
_USER_MARKER_FLAGS = frozenset({"IsMark", "IsRangeMarker"})
_SYSTEM_MARKER_NAMES = frozenset({
    "session", "loop", "punch", "start", "end",
    "playlooprange", "autoloop", "autopunch",
    "session start", "session end", "punch range", "loop range",
})
_TRAIL_NUM_RE = re.compile(r"^(.*?)(?:[\s_-]+|#)(\d+)$")

SILENT_PEAK_DB = -55.0                   # a slice whose peak is below this is silent ...
SILENT_RMS_DB = -62.0                    # ... or whose RMS is below this
EDGE_FADE_MS = 5.0
ACTIVE_DB = -50.0                        # a bar where a track's RMS is above this "has" that track
CONTENT_DB = -70.0                       # ... and above this it is still audible (a tail the last scene must keep)


# ====================================================================== timing helpers (sample-exact)
def beats_to_samples(beats: float, tempo: float, sr: int) -> int:
    """Arrangement beat -> timeline sample (constant tempo, beat 0 at sample 0)."""
    return int(round(float(beats) * 60.0 / float(tempo) * int(sr)))


def scene_sample_len(bars: float, tempo: float, sr: int, beats_per_bar: int = 4) -> int:
    """Exact sample length of a scene clip: round(bars * beats_per_bar * 60 / tempo * sr)."""
    return int(round(float(bars) * beats_per_bar * 60.0 / float(tempo) * int(sr)))


def follows_a_map(proj) -> bool:
    """True when the song's bars are not evenly spaced from 0:00: its tempo changes, or its first bar is a short one."""
    return bool(getattr(proj, "clock", None) or getattr(proj, "lead_in", 0))


def _bar_at(bar_s, b: float) -> float:
    """Where bar line `b` (from 0) is, in seconds. bar_s: the length of every bar, or a function of the bar number."""
    return max(0.0, bar_s(b)) if callable(bar_s) else b * bar_s


def _lead_bars(bar_at, nb: int) -> int:
    """Bars before the music's own first bar: a song laid over a recording begins with a bar or two that only fill the
    time up to there, and those are much shorter or longer than the bars of the music."""
    lens = [_bar_at(bar_at, b + 1) - _bar_at(bar_at, b) for b in range(nb)]
    if nb < 4:
        return 0
    usual, n = float(np.median(lens)), 0
    while n < 2 and not 0.75 * usual <= lens[n] <= 1.33 * usual:
        n += 1
    return n


def _on_the_view(res: dict[str, Any], seconds_at, tempo: float) -> dict[str, Any]:
    """Sections counted in beats of the music -> the page's beats. The page measures time in beats of the song's first
    tempo (js/tempogrid.js), so in a song with a tempo map a section starts at its second, not at four beats a bar."""
    done: set[int] = set()

    def move(d):
        if id(d) in done:
            return
        done.add(id(d))
        for k in ("start", "end"):
            d[k] = round(max(0.0, seconds_at(d[k])) * tempo / 60.0, 6)
        if "len" in d:
            d["len"] = round(d["end"] - d["start"], 6)

    for d in res.get("scenes") or []:
        move(d)
        for o in d.get("occurrences") or []:
            move(o)
    for d in res.get("arrangement_order") or []:
        move(d)
    return res


def safe_name(s: str, fallback: str = "track") -> str:
    out = re.sub(r"[^A-Za-z0-9._ -]+", "_", str(s or "")).strip(" ._")
    out = re.sub(r"\s+", "_", out)
    return (out or fallback)[:64]


def level_db(x: np.ndarray) -> tuple[float, float]:
    """(peak dBFS, RMS dBFS) of a mono/multichannel signal."""
    if x is None or x.size == 0:
        return -math.inf, -math.inf
    a = np.abs(x)
    pk = float(a.max())
    rms = float(np.sqrt(np.mean(np.square(x, dtype=np.float64))))
    return (20.0 * math.log10(pk) if pk > 0 else -math.inf, 20.0 * math.log10(rms) if rms > 0 else -math.inf)


def is_silent(seg: np.ndarray, peak_db: float = SILENT_PEAK_DB, rms_db: float = SILENT_RMS_DB) -> bool:
    """Effectively silent: peak below `peak_db` OR RMS below `rms_db`."""
    pk, rms = level_db(seg)
    return pk < peak_db or rms < rms_db


def apply_edge_fades(seg: np.ndarray, sr: int, ms: float = EDGE_FADE_MS) -> np.ndarray:
    """Linear fade-in / fade-out of `ms` milliseconds at both slice edges (in place on a copy)."""
    y = np.array(seg, dtype=np.float32, copy=True)
    n = len(y)
    f = min(n // 2, int(round(sr * ms / 1000.0)))
    if f > 0:
        ramp = (np.arange(f, dtype=np.float32) / f)
        if y.ndim == 2:
            ramp = ramp[:, None]
        y[:f] *= ramp
        y[n - f:] *= ramp[::-1]
    return y


def cut_exact(y: np.ndarray, start_sample: int, n: int) -> np.ndarray:
    """Exactly n samples of y from start_sample (zero padded where y has none, also before 0)."""
    out = np.zeros((n,) + y.shape[1:], dtype=np.float32)
    s0, s1 = start_sample, start_sample + n
    a, b = max(0, s0), min(len(y), s1)
    if b > a:
        out[a - s0:b - s0] = y[a:b]
    return out


# ====================================================================== section analysis (pure functions)
def bar_similarity(feats: dict[str, np.ndarray]) -> np.ndarray:
    """Bar x bar similarity in [0, 1] from per-bar features: track activity (L1), instrument chroma (cosine),
    vocal presence + vocal chroma."""
    act = feats["act"]                        # (bars, tracks) in [0, 1]
    nb = act.shape[0]
    if act.shape[1]:
        s_act = 1.0 - np.mean(np.abs(act[:, None, :] - act[None, :, :]), axis=2)
    else:
        s_act = np.ones((nb, nb))
    s = 0.62 * s_act
    w = 0.62
    ch = feats.get("chroma")
    if ch is not None and ch.shape[0] == nb:
        nrm = np.linalg.norm(ch, axis=1, keepdims=True)
        chn = ch / np.where(nrm > 1e-9, nrm, 1.0)
        s_ch = np.clip(chn @ chn.T, 0.0, 1.0)
        s_ch[(nrm[:, 0] <= 1e-9)[:, None] & (nrm[:, 0] <= 1e-9)[None, :]] = 1.0
        s = s + 0.2 * s_ch
        w += 0.2
    vp = feats.get("vocal")
    if vp is not None and len(vp) == nb:
        vpb = np.asarray(vp, dtype=float)
        s_vp = 1.0 - np.abs(vpb[:, None] - vpb[None, :])
        s = s + 0.3 * s_vp
        w += 0.3
    return s / w


def music_similarity(feats: dict[str, np.ndarray]) -> np.ndarray:
    """Bar x bar 'same music' similarity in [0, 1] for clustering: which tracks play and how loud (weighted
    Jaccard / Ruzicka: sum of minima over sum of maxima, so sparse sections are not alike just because most tracks
    are silent in both) and the instrument chroma. Vocal presence is left out: clustering checks vocals itself."""
    act = np.asarray(feats["act"], dtype=float)
    nb = act.shape[0]
    if act.shape[1]:
        mn = np.minimum(act[:, None, :], act[None, :, :]).sum(axis=2)
        mx = np.maximum(act[:, None, :], act[None, :, :]).sum(axis=2)
        s_act = np.where(mx > 1e-9, mn / np.where(mx > 1e-9, mx, 1.0), 1.0)
    else:
        s_act = np.ones((nb, nb))
    ch = feats.get("chroma")
    if ch is None or np.asarray(ch).shape[0] != nb:
        return s_act
    ch = np.asarray(ch, dtype=float)
    nrm = np.linalg.norm(ch, axis=1, keepdims=True)
    chn = ch / np.where(nrm > 1e-9, nrm, 1.0)
    s_ch = np.clip(chn @ chn.T, 0.0, 1.0)
    s_ch[(nrm[:, 0] <= 1e-9)[:, None] & (nrm[:, 0] <= 1e-9)[None, :]] = 1.0
    return 0.75 * s_act + 0.25 * s_ch


def segment_bars(sim: np.ndarray, first: int, last: int, grid: int = 4, alpha: float = 1.6,
                 boundary_bonus: np.ndarray | None = None) -> list[tuple[int, int]]:
    """Split bars [first, last) into musical phrases on a `grid`-bar lattice (4/8/12/16 bars; the last one may be
    shorter) by dynamic programming: each phrase costs its inhomogeneity (sum over its bars of 1 - mean
    similarity to the phrase) + `alpha` + a length prior that prefers 8-bar phrases."""
    if last - first <= 0:
        return []
    pts = list(range(first, last, grid)) + [last]
    pts = sorted(set(pts))
    K = len(pts)
    len_prior = {4: 0.55, 8: 0.0, 12: 0.7, 16: 0.35}
    best = [math.inf] * K
    prev = [-1] * K
    best[0] = 0.0
    for j in range(1, K):
        for i in range(max(0, j - 4), j):
            a, b = pts[i], pts[j]
            L = b - a
            if L > 16:
                continue
            block = sim[a:b, a:b]
            inhom = float(np.sum(1.0 - block.mean(axis=1)))
            lp = len_prior.get(L, 0.25 if j == K - 1 else 1.2) * alpha
            bonus = float(boundary_bonus[a]) if (boundary_bonus is not None and i > 0 and a < len(boundary_bonus)) else 0.0
            c = best[i] + inhom * 4.0 + alpha + lp - bonus
            if c < best[j]:
                best[j] = c
                prev[j] = i
    out = []
    j = K - 1
    while j > 0 and prev[j] >= 0:
        i = prev[j]
        out.append((pts[i], pts[j]))
        j = i
    return out[::-1]


def segment_similarity(sim: np.ndarray, vox_env: np.ndarray | None, vocal: np.ndarray | None,
                       a: tuple[int, int], b: tuple[int, int]) -> tuple[float, float | None]:
    """(music similarity in [0, 1], vocal-rhythm correlation or None when neither has vocals; -1 when only one has).
    Bars are compared in phase (bar k of a with bar k of b); a length mismatch lowers the score."""
    la, lb = a[1] - a[0], b[1] - b[0]
    L = min(la, lb)
    if L <= 0:
        return 0.0, None
    idx = np.arange(L)
    mus = float(np.mean(sim[a[0] + idx, b[0] + idx])) * (L / max(la, lb)) ** 0.25
    if vocal is None:
        return mus, None
    va = float(np.mean(vocal[a[0]:a[1]])) >= 0.35
    vb = float(np.mean(vocal[b[0]:b[1]])) >= 0.35
    if not va and not vb:
        return mus, None
    if va != vb:
        return mus, -1.0
    if vox_env is None:
        return mus, 1.0
    ea = vox_env[a[0]:a[0] + L].reshape(-1)
    eb = vox_env[b[0]:b[0] + L].reshape(-1)
    ea = ea - ea.mean()
    eb = eb - eb.mean()
    den = float(np.linalg.norm(ea) * np.linalg.norm(eb))
    return mus, (float(np.dot(ea, eb) / den) if den > 1e-9 else 0.0)


def cluster_segments(sim: np.ndarray, segs: list[tuple[int, int]], vox_env: np.ndarray | None = None,
                     vocal: np.ndarray | None = None, music_thresh: float = 0.86, vocal_thresh: float = 0.62,
                     max_clusters: int = 12) -> list[int]:
    """Cluster label per segment: two segments are the same scene when the music matches (>= music_thresh) AND,
    when they have vocals, the vocal syllable rhythm matches too (>= vocal_thresh: the same lyric line sung again).
    Clusters are then merged (closest first) down to `max_clusters`."""
    n = len(segs)
    if n == 0:
        return []
    pair: dict[tuple[int, int], float] = {}

    def score(i: int, j: int) -> float:
        k = (min(i, j), max(i, j))
        if k not in pair:
            mus, vc = segment_similarity(sim, vox_env, vocal, segs[i], segs[j])
            if vc is None:
                sc = mus / music_thresh
            elif vc < 0:
                sc = 0.0
            else:
                # the same lyric line sung again (vocal rhythm ~identical) is the same section even when the
                # backing changes a little (a pre-chorus after a break, a chorus with strings added)
                mt = music_thresh - 0.2 * min(1.0, max(0.0, (vc - 0.8) / 0.15))
                sc = min(mus / mt, vc / vocal_thresh)
            pair[k] = sc
        return pair[k]

    clusters: list[list[int]] = []
    for i in range(n):
        best, best_s = -1, 1.0
        for ci, members in enumerate(clusters):
            s = float(np.mean([score(i, m) for m in members]))   # average linkage
            if s >= best_s and min(score(i, m) for m in members) >= 0.8:
                best, best_s = ci, s
        if best >= 0:
            clusters[best].append(i)
        else:
            clusters.append([i])
    while len(clusters) > max(1, max_clusters):
        bp, bs = None, -1.0
        for x in range(len(clusters)):
            for y in range(x + 1, len(clusters)):
                s = float(np.mean([score(i, j) for i in clusters[x] for j in clusters[y]]))
                if s > bs:
                    bs, bp = s, (x, y)
        x, y = bp
        clusters[x].extend(clusters[y])
        clusters.pop(y)
    labels = [0] * n
    order = sorted(range(len(clusters)), key=lambda c: min(clusters[c]))
    for new, c in enumerate(order):
        for m in clusters[c]:
            labels[m] = new
    return labels


def name_sections(segs: list[tuple[int, int]], labels: list[int], vocal_frac: list[float],
                  energy: list[float]) -> dict[int, str]:
    """Musical names per cluster label from where the clusters sit in the song:
    Intro (leading, no vocals), Outro (trailing, no vocals), Chorus (the repeated vocal section with the most
    energy), Pre-Chorus (vocal section right before a chorus that itself follows another vocal section),
    Post-Chorus (right after a chorus, before the next verse / break), Bridge (one-off vocal section late in the
    song), Verse (other vocal sections), Break / Instrumental (other sections without vocals). Repeated base names
    are numbered in order of first appearance (Verse 1, Verse 2, ...)."""
    n = len(segs)
    if n == 0:
        return {}
    labs = sorted(set(labels))
    occ = {c: [i for i in range(n) if labels[i] == c] for c in labs}
    voc = {c: float(np.mean([vocal_frac[i] for i in occ[c]])) >= 0.35 for c in labs}
    en = {c: float(np.mean([energy[i] for i in occ[c]])) for c in labs}
    first_voc = next((i for i in range(n) if vocal_frac[i] >= 0.35), None)
    last_voc = max((i for i in range(n) if vocal_frac[i] >= 0.35), default=None)
    names: dict[int, str] = {}

    # Intro / Outro: leading / trailing sections without vocals
    if first_voc is None:
        first_voc, last_voc = n, -1
    for i in range(0, first_voc):
        names.setdefault(labels[i], "Intro")
    for i in range(n - 1, last_voc, -1):
        if labels[i] not in names:
            names[labels[i]] = "Outro"

    vocal_labs = [c for c in labs if voc[c] and c not in names]
    rep = [c for c in vocal_labs if len(occ[c]) >= 2]
    pool = rep or vocal_labs
    # the chorus: the vocal section heard most often (the hook). When two sections repeat about as often and one
    # follows the other, the leader is the chorus if it is about as big (chorus -> post-chorus), else the follower is
    # (verse -> chorus)
    chorus = None
    if pool:
        top = max(len(occ[c]) for c in pool)
        cands = sorted([c for c in pool if len(occ[c]) >= max(2, top - 1)] or pool,
                       key=lambda c: (-len(occ[c]), -en[c], min(occ[c])))
        chorus = cands[0]
        for c in cands[1:]:
            lead, follow = None, None
            ab = sum(1 for i in occ[chorus] if i + 1 in occ[c])
            ba = sum(1 for i in occ[c] if i + 1 in occ[chorus])
            if max(ab, ba) * 2 >= min(len(occ[c]), len(occ[chorus])):
                lead, follow = (chorus, c) if ab >= ba else (c, chorus)
            if lead is not None:
                chorus = lead if en[lead] >= 0.85 * en[follow] else follow
                break
    if chorus is not None:
        names[chorus] = "Chorus"
        ch_idx = set(occ[chorus])
        # Post-Chorus: right after a chorus, and (when sung) about as big as the chorus; a quieter sung section
        # after a chorus is the next verse
        for c in labs:
            if c in names:
                continue
            after = [i for i in occ[c] if i - 1 in ch_idx]
            if after and len(after) * 2 >= len(occ[c]):
                if not voc[c] or en[c] >= 0.85 * en[chorus]:
                    names[c] = "Post-Chorus"
        # Pre-Chorus: right before a chorus, itself after another (non-chorus) vocal section
        for c in labs:
            if c in names or not voc[c]:
                continue
            before = [i for i in occ[c] if i + 1 in ch_idx]
            if before and len(before) * 2 >= len(occ[c]):
                prev_vocal = [i for i in before if i - 1 >= 0 and vocal_frac[i - 1] >= 0.35 and (i - 1) not in ch_idx
                              and labels[i - 1] != c and names.get(labels[i - 1]) != "Post-Chorus"]
                if prev_vocal:
                    names[c] = "Pre-Chorus"
        # Bridge: one-off vocal section in the last 40 % of the song, after at least two choruses
        chorus_seen = 0
        for i in range(n):
            if labels[i] == chorus:
                chorus_seen += 1
                continue
            c = labels[i]
            if c in names or not voc[c] or len(occ[c]) != 1:
                continue
            if chorus_seen >= 2 and i >= 0.6 * n:
                names[c] = "Bridge"
    for c in labs:
        if c in names:
            continue
        names[c] = "Verse" if voc[c] else "Interlude"

    # number repeated base names in order of first appearance
    first_at = {c: min(occ[c]) for c in labs}
    by_base: dict[str, list[int]] = {}
    for c in sorted(labs, key=lambda c: first_at[c]):
        by_base.setdefault(names[c], []).append(c)
    out = {}
    for base, cs in by_base.items():
        if len(cs) == 1:
            out[cs[0]] = base
        else:
            for k, c in enumerate(cs):
                out[c] = f"{base} {k + 1}"
    return out


def clean_marker_name(raw: Any) -> str:
    """Normalize control characters and whitespace while keeping user casing, spaces, and Unicode."""
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", str(raw or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:64].strip()


def _parse_location_seconds(tok: str | None, clock, sr: int) -> float | None:
    v = (tok or "").strip()
    if not v:
        return None
    try:
        if v[0] == "a":
            return int(v[1:]) / float(clock.scps)
        if v[0] == "b":
            return float(clock.beats_to_s(int(v[1:]) / 1920.0))
        return float(v) / float(max(1, sr))
    except (ValueError, ZeroDivisionError):
        return None


def extract_markers_from_xml(
    root: ET.Element | None,
    tempo: float | None = None,
    sample_rate: int | None = None,
    beats_per_bar: float | None = None,
) -> list[dict[str, Any]]:
    """Extract user location markers (IsMark / IsRangeMarker, excluding system ranges and names) from an
    `.ardour` XML root into sorted dicts: {name, time, beat, bar, end_beat, end_bar}."""
    if root is None:
        return []
    locs = root.find("Locations")
    if locs is None:
        return []
    from hypnomix.project import ardour as AR

    sr_attr = root.get("sample-rate")
    try:
        sr_xml = int(float(sr_attr)) if sr_attr else 0
    except ValueError:
        sr_xml = 0
    sr = sr_xml if sr_xml > 0 else int(sample_rate or 48000)
    version = AR.session_version(root)
    lead = 0.0                                       # a short first bar counts as a whole one: bar lines are whole bars
    if root.find("TempoMap") is not None:
        clock, _, bpb_xml, _ = AR.tempo_map(root, sr, version, [])
        bpb = float(beats_per_bar or bpb_xml or 4)
        if version >= 7000:
            lead = float(AR.lead_in(list(root.find("TempoMap").iter("Meter"))))
    else:
        bpm_use = float(tempo or 120.0)
        bpb = float(beats_per_bar or 4)
        clock = AR.Clock(sr, int(SUPERCLOCK), [(0.0, 0.0, bpm_use)])
    if bpb <= 0:
        bpb = 4.0

    out: list[dict[str, Any]] = []
    for idx, loc in enumerate(locs.findall("Location")):
        flags = {f.strip() for f in (loc.get("flags") or "").split(",") if f.strip()}
        if flags & _SYSTEM_MARKER_FLAGS:
            continue
        if not (flags & _USER_MARKER_FLAGS):
            continue
        name = clean_marker_name(loc.get("name"))
        if not name or name.lower() in _SYSTEM_MARKER_NAMES:
            continue
        start_s = _parse_location_seconds(loc.get("start"), clock, sr)
        if start_s is None or start_s < -0.5:
            continue
        start_s = max(0.0, start_s)
        beat = lead + float(clock.s_to_beats(start_s))
        bar = beat / bpb
        end_beat = None
        end_bar = None
        if "IsRangeMarker" in flags and loc.get("end"):
            end_s = _parse_location_seconds(loc.get("end"), clock, sr)
            if end_s is not None and end_s > start_s + 1e-6:
                end_beat = lead + float(clock.s_to_beats(end_s))
                end_bar = end_beat / bpb
        out.append({
            "name": name,
            "time": start_s,
            "beat": beat,
            "bar": bar,
            "end_beat": end_beat,
            "end_bar": end_bar,
            "_idx": idx,
        })
    out.sort(key=lambda m: (m["beat"], m["_idx"]))
    deduped: list[dict[str, Any]] = []
    for m in out:
        m.pop("_idx", None)
        if deduped and abs(deduped[-1]["beat"] - m["beat"]) <= 0.05 and deduped[-1]["name"].lower() == m["name"].lower():
            continue
        deduped.append(m)
    return deduped


def extract_session_markers(
    session_path: str | Path | None = None,
    proj=None,
    tempo: float | None = None,
    sample_rate: int | None = None,
    beats_per_bar: float | None = None,
) -> list[dict[str, Any]]:
    """Read user location markers from a loaded project's XML, an `.ardour` session file, or `proj.markers`."""
    bpm = float(tempo or getattr(proj, "tempo", None) or 120.0)
    sr = int(sample_rate or getattr(proj, "sample_rate", None) or 48000)
    bpb = float(beats_per_bar or getattr(proj, "beats_per_bar", None) or 4)
    if bpb <= 0:
        bpb = 4.0

    native = getattr(proj, "native", None) if proj is not None else None
    if isinstance(native, ET.Element):
        marks = extract_markers_from_xml(native, tempo=bpm, sample_rate=sr, beats_per_bar=bpb)
        if marks:
            return marks
    elif session_path is not None:
        sp = Path(str(session_path)).expanduser()
        if sp.is_file() and sp.suffix.lower() == ".ardour":
            try:
                root = ET.parse(sp).getroot()
                marks = extract_markers_from_xml(root, tempo=bpm, sample_rate=sr, beats_per_bar=bpb)
                if marks:
                    return marks
            except Exception:
                pass

    proj_markers = getattr(proj, "markers", None) if proj is not None else None
    if proj_markers:
        out: list[dict[str, Any]] = []
        for idx, m in enumerate(proj_markers):
            raw_name = m.get("name") if isinstance(m, dict) else getattr(m, "name", "")
            name = clean_marker_name(raw_name)
            if not name or name.lower() in _SYSTEM_MARKER_NAMES:
                continue
            if isinstance(m, dict):
                if m.get("bar") is not None:
                    bar = float(m["bar"])
                    beat = bar * bpb
                    sec = beat * 60.0 / bpm
                elif m.get("beat") is not None:
                    beat = float(m["beat"])
                    bar = beat / bpb
                    sec = beat * 60.0 / bpm
                elif m.get("time") is not None:
                    sec = max(0.0, float(m["time"]))
                    beat = sec * bpm / 60.0
                    bar = beat / bpb
                else:
                    continue
                end_bar = float(m["end_bar"]) if m.get("end_bar") is not None else None
                end_beat = end_bar * bpb if end_bar is not None else None
            else:
                t_val = getattr(m, "time", None)
                if t_val is None:
                    continue
                sec = max(0.0, float(t_val))
                beat = sec * bpm / 60.0
                bar = beat / bpb
                end_beat = None
                end_bar = None
            out.append({
                "name": name,
                "time": sec,
                "beat": beat,
                "bar": bar,
                "end_beat": end_beat,
                "end_bar": end_bar,
                "_idx": idx,
            })
        out.sort(key=lambda m: (m["beat"], m["_idx"]))
        for m in out:
            m.pop("_idx", None)
        return out
    return []


def _match_markers_to_segments(segs: list[tuple[int, int]], markers: list[dict[str, Any]]) -> dict[int, str]:
    """Assign each detected segment index its closest matching user marker name (if any)."""
    if not segs or not markers:
        return {}
    best_for_seg: dict[int, tuple[tuple[int, float, int, int], str]] = {}

    def offer(seg_i: int, priority: int, dist: float, before_pen: int, m_idx: int, name: str) -> None:
        key = (priority, dist, before_pen, m_idx)
        cur = best_for_seg.get(seg_i)
        if cur is None or key < cur[0]:
            best_for_seg[seg_i] = (key, name)

    for m_idx, m in enumerate(markers):
        name = clean_marker_name(m.get("name"))
        if not name or name.lower() in _SYSTEM_MARKER_NAMES:
            continue
        m_bar = m.get("bar")
        if m_bar is None:
            continue
        m_bar = float(m_bar)
        end_bar = float(m["end_bar"]) if m.get("end_bar") is not None else None

        best_seg = None
        best_key = None
        for i, (a, b) in enumerate(segs):
            L = b - a
            if L <= 0:
                continue
            tol_after = min(2.0, max(1.0, L * 0.45))
            tol_before = min(1.0, max(0.5, L * 0.25))
            if (a - tol_before) <= m_bar <= (a + tol_after) and m_bar < b:
                k = (abs(m_bar - a), 0 if m_bar >= a else 1, i)
                if best_key is None or k < best_key:
                    best_key = k
                    best_seg = i
        if best_seg is not None:
            dist, before_pen, _ = best_key
            offer(best_seg, 0, dist, before_pen, m_idx, name)
            continue

        if end_bar is not None and end_bar > m_bar:
            for i, (a, b) in enumerate(segs):
                L = b - a
                if L <= 0:
                    continue
                ov = max(0.0, min(b, end_bar) - max(a, m_bar))
                if ov >= 0.5 * L:
                    offer(i, 1, abs(m_bar - a), 0 if m_bar >= a else 1, m_idx, name)

    return {i: val[1] for i, val in best_for_seg.items()}


def _collapse_cluster_marker_names(seg_names: list[str]) -> str:
    """Pick one clean scene name for a cluster from the marker names of its matched segments."""
    if len(seg_names) == 1:
        return seg_names[0]
    if len({n.lower() for n in seg_names}) == 1:
        return seg_names[0]
    bases: list[str] = []
    has_numbered = False
    for n in seg_names:
        m = _TRAIL_NUM_RE.match(n)
        if m and m.group(1).strip():
            bases.append(m.group(1).strip())
            has_numbered = True
        else:
            bases.append(n)
    if has_numbered and len({b.lower() for b in bases}) == 1:
        return bases[0]
    counts: dict[str, int] = {}
    first_form: dict[str, str] = {}
    for n in seg_names:
        low = n.lower()
        counts[low] = counts.get(low, 0) + 1
        first_form.setdefault(low, n)
    best_low = max(first_form.keys(), key=lambda low: counts[low])
    return first_form[best_low]


def apply_marker_names(
    segs: list[tuple[int, int]],
    labels: list[int],
    heuristic_names: dict[int, str],
    markers: list[dict[str, Any]] | None,
) -> dict[int, str]:
    """Name clusters from matched session markers, falling back to `heuristic_names` for unmarked clusters,
    and deduplicating collisions cleanly in order of first appearance."""
    if not segs or not markers:
        return dict(heuristic_names)
    seg_map = _match_markers_to_segments(segs, markers)
    if not seg_map:
        return dict(heuristic_names)

    labs = sorted(set(labels))
    occ = {c: [i for i in range(len(segs)) if labels[i] == c] for c in labs}
    first_at = {c: min(occ[c]) for c in labs}
    ordered_labs = sorted(labs, key=lambda c: first_at[c])

    marker_raw: dict[int, str] = {}
    for c in ordered_labs:
        mnames = [seg_map[i] for i in occ[c] if i in seg_map]
        if mnames:
            marker_raw[c] = _collapse_cluster_marker_names(mnames)
    if not marker_raw:
        return dict(heuristic_names)

    reserved_explicit = {nm.lower() for nm in marker_raw.values()}
    out: dict[int, str] = {}
    used: set[str] = set()

    def claim_unique(base: str) -> str:
        if base.lower() not in used:
            used.add(base.lower())
            return base
        m = _TRAIL_NUM_RE.match(base)
        stem = m.group(1).strip() if (m and m.group(1).strip()) else base
        k = 2
        while True:
            cand = f"{stem} {k}"
            if cand.lower() not in used and cand.lower() not in reserved_explicit:
                used.add(cand.lower())
                return cand
            k += 1

    for c in ordered_labs:
        if c in marker_raw:
            out[c] = claim_unique(marker_raw[c])
    for c in ordered_labs:
        if c not in out:
            base = heuristic_names.get(c, f"Scene {c + 1}")
            out[c] = claim_unique(base)
    return out


def split_by_tail(labels: list[int], segs: list[tuple[int, int]], vox_env: np.ndarray | None,
                  min_diff_db: float = 6.0) -> tuple[list[int], dict[int, tuple[int, str]]]:
    """Split a repeated section into variants by how it ENDS: when some occurrences end with a sung lead-in
    into the next section (a pickup in the last beat) and others end quiet (the line rings out before a break or
    the outro), looping one for the other cuts a word in half. Last-beat vocal level is 2-means split; groups
    more than `min_diff_db` apart become separate scenes. Returns (new labels, {new_label: (orig_label, suffix)})."""
    labels = list(labels)
    variants: dict[int, tuple[int, str]] = {}
    if vox_env is None or not len(segs):
        return labels, variants
    E = np.asarray(vox_env, dtype=float)
    nxt = max(labels) + 1 if labels else 0
    for c in sorted(set(labels)):
        members = [i for i in range(len(segs)) if labels[i] == c]
        if len(members) < 2:
            continue
        tail = {}
        for i in members:
            b = segs[i][1] - 1
            if 0 <= b < len(E):
                tail[i] = 20.0 * math.log10(float(np.mean(np.exp(E[b, 12:16]))) + 1e-9)
        if len(tail) < 2:
            continue
        vals = np.array(list(tail.values()))
        lo, hi = float(vals.min()), float(vals.max())
        if hi - lo <= min_diff_db:
            continue
        for _ in range(10):                              # 2-means on the tail level
            mid = (lo + hi) / 2.0
            a = vals[vals <= mid]
            b = vals[vals > mid]
            lo, hi = float(a.mean()), float(b.mean())
        if hi - lo <= min_diff_db:
            continue
        mid = (lo + hi) / 2.0
        quiet = [i for i in members if tail.get(i, hi) <= mid]
        loud = [i for i in members if i not in quiet]
        if not quiet or not loud:
            continue
        minority, suffix = (quiet, "(End)") if len(quiet) <= len(loud) else (loud, "(Lead-in)")
        for i in minority:
            labels[i] = nxt
        variants[nxt] = (c, suffix)
        nxt += 1
    return labels, variants


def build_scenes(segs: list[tuple[int, int]], labels: list[int], names: dict[int, str], energy: list[float],
                 vocal_frac: list[float], beats_per_bar: int = 4,
                 typicality: list[float] | None = None) -> tuple[list[dict], list[dict]]:
    """Unique scenes (one per cluster, ordered by first appearance; the clip source is the most typical full-length
    occurrence: the one most like the cluster's other occurrences, then the one with the most energy) and the
    arrangement order (every section in time order -> scene_index)."""
    labs = []
    for l in labels:
        if l not in labs:
            labs.append(l)
    scenes = []
    scene_of = {}
    for si, c in enumerate(labs):
        members = [i for i in range(len(segs)) if labels[i] == c]
        lens = [segs[i][1] - segs[i][0] for i in members]
        common = max(set(lens), key=lambda L: (lens.count(L), L))
        typ = typicality if typicality is not None else [0.0] * len(segs)
        best = max(members, key=lambda i: (segs[i][1] - segs[i][0] == common, round(typ[i], 2), energy[i], -i))
        a, b = segs[best]
        bars = b - a
        nm = names.get(c, f"Scene {si + 1}")
        scenes.append({
            "index": si,
            "name": nm,
            "label": f"{nm} ({bars}b)",
            "start": float(a * beats_per_bar),
            "end": float(b * beats_per_bar),
            "len": float(bars * beats_per_bar),
            "bars": int(bars),
            "start_bar": int(a + 1),
            "repeats": len(members),
            "occurrences": [{"start": float(segs[i][0] * beats_per_bar), "end": float(segs[i][1] * beats_per_bar),
                             "bars": int(segs[i][1] - segs[i][0])} for i in members],
            "vocal": bool(np.mean([vocal_frac[i] for i in members]) >= 0.35),
            "energy": round(float(np.mean([energy[i] for i in members])), 3),
            "loopable": True,
        })
        scene_of[c] = si
    order = []
    for step, (seg, c) in enumerate(zip(segs, labels)):
        sc = scenes[scene_of[c]]
        bars = seg[1] - seg[0]
        order.append({
            "step": step,
            "scene_index": scene_of[c],
            "name": sc["name"],
            "label": f"{sc['name']} ({bars}b)",
            "start": float(seg[0] * beats_per_bar),
            "end": float(seg[1] * beats_per_bar),
            "bars": int(bars),
            "start_bar": int(seg[0] + 1),
        })
    return scenes, order


def detect_from_features(feats: dict[str, Any], max_scenes: int = 12, beats_per_bar: int = 4) -> dict[str, Any]:
    """Whole detection from per-bar features: {act (bars x tracks), chroma (bars x 12)?, vocal (bars,) 0..1?,
    vox_env (bars x 16)?, boundary (bars,)?}."""
    act = np.asarray(feats["act"], dtype=float)
    nb = act.shape[0]
    alive = np.where(act.max(axis=1) > 0.0)[0] if act.shape[1] else np.array([], dtype=int)
    if nb == 0 or alive.size == 0:
        return {"scenes": [], "arrangement_order": [], "sections": []}
    first, last = int(alive[0]), int(alive[-1]) + 1
    first = max(first, min(int(feats.get("lead_bars") or 0), last - 1))      # phrases count from where the music starts
    vocal = feats.get("vocal")
    if feats.get("vocal_db") is not None:
        vocal = vocal_presence(feats["vocal_db"], float(feats.get("vocal_abs_db", -40.0)),
                               float(feats.get("vocal_rel_db", 18.0)))
        feats = dict(feats, vocal=vocal, boundary=boundary_hints(vocal, feats.get("region_starts")))
    sim = bar_similarity(feats)
    vocal = np.asarray(vocal, dtype=float) if vocal is not None else None
    vox_env = feats.get("vox_env")
    vox_env = np.asarray(vox_env, dtype=float) if vox_env is not None else None
    markers = feats.get("markers") or []
    bonus_raw = feats.get("boundary")
    bonus: np.ndarray | None
    if bonus_raw is not None:
        bonus = np.array(bonus_raw, dtype=float, copy=True)
    elif markers:
        bonus = np.zeros(nb, dtype=float)
    else:
        bonus = None
    if markers and bonus is not None:
        for m in markers:
            for key in ("bar", "end_bar"):
                mb = m.get(key)
                if mb is None:
                    continue
                rb = int(round(float(mb)))
                if abs(float(mb) - rb) <= 0.35 and 0 <= rb < len(bonus):
                    bonus[rb] += 3.5
    segs = segment_bars(sim, first, last, grid=4, alpha=float(feats.get("alpha", 1.6)),
                        boundary_bonus=bonus)
    # a quiet tail of a few bars after the last real section is merged into it
    if len(segs) >= 2 and segs[-1][1] - segs[-1][0] < 4:
        a, _ = segs[-2]
        segs = segs[:-2] + [(a, segs[-1][1])]
    # ... and the last section runs to the end of the audible content (a reverb / fade tail below the activity
    # threshold is not cut off): up to 4 bars more
    ce = feats.get("content_end")
    if segs and ce is not None and int(ce) > segs[-1][1]:
        segs[-1] = (segs[-1][0], min(int(ce), segs[-1][1] + 4))
    msim = music_similarity(feats)
    labels = cluster_segments(msim, segs, vox_env, vocal, max_clusters=max_scenes,
                              music_thresh=float(feats.get("music_thresh", 0.80)),
                              vocal_thresh=float(feats.get("vocal_thresh", 0.62)))
    energy = [float(act[a:b].sum(axis=1).mean()) for a, b in segs]
    vfrac = [float(np.mean(vocal[a:b])) if vocal is not None else 0.0 for a, b in segs]
    names = apply_marker_names(segs, labels, name_sections(segs, labels, vfrac, energy), markers)
    if len(set(labels)) < max_scenes:
        labels, variants = split_by_tail(labels, segs, vox_env)
        for new, (orig, suffix) in variants.items():
            names[new] = f"{names.get(orig, 'Scene')} {suffix}"
    typ = []
    for i, s in enumerate(segs):
        others = [j for j in range(len(segs)) if j != i and labels[j] == labels[i]]
        typ.append(float(np.mean([segment_similarity(msim, vox_env, vocal, s, segs[j])[0] for j in others]))
                   if others else 0.0)
    scenes, order = build_scenes(segs, labels, names, energy, vfrac, beats_per_bar, typicality=typ)
    return {"scenes": scenes, "arrangement_order": order, "sections": [list(s) for s in segs]}


# ====================================================================== session audio
def load_project(session_path: str | Path):
    from hypnomix.project import ardour as AR
    return AR.read(Path(session_path))


def heard_audio_tracks(proj) -> list:
    """Audio tracks that are heard (not muted, no muted folder above, active) and have audio regions."""
    out = []
    for t in proj.tracks:
        if t.kind != "audio" or not t.on or not getattr(t, "active", True):
            continue
        if any(c.kind == "audio" and not c.muted for c in t.clips):
            out.append(t)
    return out


def is_vocal_name(name: str, parents: list[str] | tuple = ()) -> bool:
    """A vocal track by its own name; an instrument name (Strings, Guitar, Pad, ...) wins over a vocal folder name
    ("Strings" inside a "Vocals 2" folder is not a vocal); otherwise the nearest folder decides."""
    if STRONG_VOCAL_RE.search(name or ""):
        return True
    if INSTRUMENT_RE.search(name or ""):
        return False
    if VOCAL_RE.search(name or ""):
        return True
    for p in parents:
        if INSTRUMENT_RE.search(p or "") and not STRONG_VOCAL_RE.search(p or ""):
            return False
        if VOCAL_RE.search(p or ""):
            return True
    return False


def is_vocal_track(t) -> bool:
    parents, p, seen = [], t.parent, {id(t)}
    while p is not None and id(p) not in seen:
        seen.add(id(p))
        parents.append(p.name or "")
        p = p.parent
    return is_vocal_name(t.name or "", parents)


def _bus_gain(t) -> float:
    g, p, seen = t.volume, t.parent, {id(t)}
    while p is not None and id(p) not in seen:
        seen.add(id(p))
        g *= p.volume
        p = p.parent
    return float(g)


def _bar_rms_db(y: np.ndarray, sr: int, bar_s, nb: int) -> np.ndarray:
    out = np.full(nb, -120.0)
    for b in range(nb):
        i0 = int(round(_bar_at(bar_s, b) * sr))
        i1 = int(round(_bar_at(bar_s, b + 1) * sr))
        seg = y[i0:i1]
        if len(seg):
            r = float(np.sqrt(np.mean(np.square(seg, dtype=np.float64))))
            out[b] = 20.0 * math.log10(r) if r > 1e-9 else -120.0
    return out


def _chroma_per_bar(y: np.ndarray, sr: int, bar_s, nb: int) -> np.ndarray:
    """12-bin chroma per bar (60 Hz - 2 kHz) from a mono bus, on a ~12 kHz decimated copy."""
    dec = max(1, int(sr // 12000))
    if dec > 1:
        n = (len(y) // dec) * dec
        z = y[:n].reshape(-1, dec).mean(axis=1)
    else:
        z = y
    zsr = sr / dec
    n_fft = 4096
    freqs = np.fft.rfftfreq(n_fft, 1.0 / zsr)
    band = (freqs >= 60.0) & (freqs <= 2000.0)
    pcs = (np.round(12.0 * np.log2(np.maximum(freqs[band], 1e-6) / 440.0)).astype(int) + 9) % 12
    win = np.hanning(n_fft).astype(np.float32)
    out = np.zeros((nb, 12))
    for b in range(nb):
        i0 = int(round(_bar_at(bar_s, b) * zsr))
        i1 = int(round(_bar_at(bar_s, b + 1) * zsr))
        if i1 - i0 < n_fft:
            continue
        starts = np.linspace(i0, i1 - n_fft, 8).astype(int)
        mag = np.zeros(int(band.sum()))
        for s in starts:
            seg = z[s:s + n_fft]
            if len(seg) < n_fft:
                continue
            mag += np.abs(np.fft.rfft(seg * win))[band]
        np.add.at(out[b], pcs, mag)
    return out


def _vox_env16(y: np.ndarray, sr: int, bar_s, nb: int) -> np.ndarray:
    """Log RMS of the vocal bus on a 16th-note grid: (bars, 16). The syllable rhythm of the lyric."""
    out = np.full((nb, 16), math.log(1e-4))
    for b in range(nb):
        at = _bar_at(bar_s, b)
        step = (_bar_at(bar_s, b + 1) - at) / 16.0 if callable(bar_s) else bar_s / 16.0
        for k in range(16):
            i0 = int(round((at + k * step) * sr))
            i1 = int(round((at + (k + 1) * step) * sr))
            seg = y[i0:i1]
            if len(seg):
                out[b, k] = math.log(float(np.sqrt(np.mean(np.square(seg, dtype=np.float64)))) + 1e-4)
    return out


def vocal_presence(vdb: np.ndarray, abs_db: float = -40.0, rel_db: float = 18.0) -> np.ndarray:
    """Per-bar 0/1 'the vocal is singing' from the vocal bus level per bar: above `abs_db` and within `rel_db` of
    the loud sung bars (the 90th percentile, so one hot bar does not set the bar), and not just a quiet residue."""
    vdb = np.asarray(vdb, dtype=float)
    if vdb.size == 0:
        return np.zeros(0)
    ref = float(np.percentile(vdb, 90))
    return ((vdb > abs_db) & (vdb > ref - rel_db)).astype(float)


def _decimate(y: np.ndarray, dec: int) -> np.ndarray:
    """Average every `dec` samples (a crude low-pass + downsample: plenty for levels, envelopes and chroma)."""
    if dec <= 1:
        return np.asarray(y, dtype=np.float32)
    n = (len(y) // dec) * dec
    return y[:n].reshape(-1, dec).mean(axis=1).astype(np.float32)


def session_bar_features(proj, tracks=None, progress=None) -> dict[str, Any]:
    """Render every heard audio track once (at the session rate: no resampling) and measure it per bar.
    A track named like a vocal that plays through ~the whole song (a drone / pad / stem, e.g. a 'Harmony' pad that
    never stops) is not counted as the singing."""
    sr = int(proj.sample_rate or 48000)
    tempo = float(proj.tempo or 120.0)
    bpb = int(proj.beats_per_bar or 4)
    mapped = follows_a_map(proj)
    if mapped:                                    # the bar lines are where the song's tempo map has them
        bpb = proj.beats_per_bar or 4
        bar_s = lambda b: proj.seconds_at(b * bpb)       # noqa: E731
    else:
        bar_s = bpb * 60.0 / tempo
    tracks = tracks if tracks is not None else heard_audio_tracks(proj)
    end_s = max((c.end for t in tracks for c in t.clips if not c.muted), default=0.0)
    if mapped:
        nb = int(math.ceil(proj.beats_at(end_s) / bpb - 1e-3)) if end_s > 0 else 0
    else:
        nb = int(math.ceil(end_s / bar_s)) if end_s > 0 else 0
    song_s = _bar_at(bar_s, nb)
    n_total = int(round(song_s * sr)) + 1
    dec = max(1, int(sr // 6000))                 # analysis buses at ~6 kHz
    asr = sr / dec
    inst_bus = np.zeros(n_total // dec + 1, dtype=np.float32)
    vocal_parts: list[tuple[int, np.ndarray]] = []
    act_cols, names, vocal_flags, starts = [], [], [], np.zeros(max(1, nb))
    maxdb = np.full(max(1, nb), -120.0)
    warn: list[str] = []
    for ti, t in enumerate(tracks):
        y = proj.render(t, sr, song_s, warn)[:n_total]
        db = _bar_rms_db(y, sr, bar_s, nb)
        maxdb[:nb] = np.maximum(maxdb[:nb], db)
        g = _bus_gain(t)
        voc = is_vocal_track(t)
        z = _decimate(y * g, dec)
        del y
        if voc:
            vocal_parts.append((ti, z))
        else:
            inst_bus[:len(z)] += z
        act_cols.append(np.clip((db - ACTIVE_DB) / (0.0 - ACTIVE_DB), 0.0, 1.0))
        names.append(t.name)
        vocal_flags.append(voc)
        for c in t.clips:
            if c.muted or c.kind != "audio":
                continue
            b = proj.beats_at(c.start) / bpb if mapped else c.start / bar_s
            if abs(b - round(b)) <= 0.13 and 0 <= int(round(b)) < nb:
                starts[int(round(b))] += 1.0
        if progress:
            progress(ti + 1, len(tracks), t.name)
    act = np.stack(act_cols, axis=1) if act_cols else np.zeros((nb, 0))
    alive = np.where(act.max(axis=1) > 0)[0] if act.size else np.array([], dtype=int)
    song = slice(int(alive[0]), int(alive[-1]) + 1) if alive.size else slice(0, nb)
    vox_bus = np.zeros_like(inst_bus)
    for ti, z in vocal_parts:
        if float(np.mean(act[song, ti] > 0)) >= 0.9:      # plays through the whole song: not the singing
            vocal_flags[ti] = False
            inst_bus[:len(z)] += z
        else:
            vox_bus[:len(z)] += z
    del vocal_parts
    vdb = _bar_rms_db(vox_bus, asr, bar_s, nb)
    vocal = vocal_presence(vdb)
    vox_env = _vox_env16(vox_bus, asr, bar_s, nb)
    chroma = _chroma_per_bar(inst_bus, asr, bar_s, nb)
    region_starts = np.clip(starts / max(3.0, 0.3 * max(1, len(tracks))), 0.0, 1.0)
    return {"act": act, "chroma": chroma, "vocal": vocal, "vox_env": vox_env,
            "boundary": boundary_hints(vocal, region_starts), "region_starts": region_starts,
            "track_names": names, "vocal_tracks": vocal_flags, "bars": nb, "sr": sr, "tempo": tempo,
            "vocal_db": vdb, "beats_per_bar": bpb, "lead_bars": _lead_bars(bar_s, nb) if mapped else 0,
            "warnings": list(dict.fromkeys(warn)),
            # end of the audible content (any track above -70 dBFS in the bar): reverb / fade tails included
            "content_end": int(np.where(maxdb[:nb] > CONTENT_DB)[0][-1]) + 1 if nb and (maxdb[:nb] > CONTENT_DB).any() else nb}


def boundary_hints(vocal: np.ndarray, region_starts: np.ndarray | None = None) -> np.ndarray:
    """Per-bar bonus for starting a section there: region starts many tracks share (on a bar line), and the vocal
    coming in or stopping (held for 2 bars either side). A sung pickup starts in the bar before the section's
    downbeat, a sung tail rings into the next section's first bar: the neighbouring bar gets a bonus too."""
    nb = len(vocal)
    out = np.zeros(nb) if region_starts is None else np.asarray(region_starts, dtype=float)[:nb] * 0.6
    for b in range(2, nb - 1):
        if vocal[b] == vocal[b + 1] and vocal[b - 1] == vocal[b - 2] and vocal[b] != vocal[b - 1]:
            out[b] += 1.2
            if vocal[b] > 0:
                out[b + 1] += 1.0
            else:
                out[b - 1] += 1.0
    return out


# ====================================================================== cache (per session file + mtime)
def auto_dir(session_path: str | Path) -> Path:
    return Path(session_path).expanduser().parent.joinpath(*AUTO_DIR)


def _norm_session_str(session_path: Path) -> str:
    p = Path(session_path).expanduser()
    try:
        p = p.resolve()
    except OSError:
        p = p.absolute()
    return os.path.normcase(str(p))


def _session_key(session_path: Path) -> dict[str, Any]:
    st = session_path.stat()
    return {"session": _norm_session_str(session_path), "mtime_ns": st.st_mtime_ns, "size": st.st_size, "version": ENGINE_VERSION}


def _load_manifest(session_path: Path) -> dict[str, Any] | None:
    mf = auto_dir(session_path) / MANIFEST
    try:
        d = json.loads(mf.read_text(encoding="utf-8"))
    except Exception:
        return None
    return d if isinstance(d, dict) else None


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


MAX_ARRANGEMENT_BARS = 8000       # region-layout analysis compares every bar with every other: beyond this (over four
                                  # hours at 120 bpm) a stray far-off region would ask for more memory than there is
MAX_SCENE_BEAT = MAX_ARRANGEMENT_BARS * 4.0   # a scene start past this (or longer than MAX_SCENE_BARS) is a mistake
MAX_SCENE_BARS = 1024             # one slice is held whole in memory: 1024 bars at 60 bpm is ~0.8 GB of stereo audio


# ====================================================================== public API
def detect_unique_scenes(
    session_path: str | Path | None = None,
    tracks_payload: list[dict[str, Any]] | None = None,
    tempo: float | None = None,
    max_scenes: int = 12,
    proj=None,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Unique song sections -> {scenes, arrangement_order, tempo, sample_rate, analyzed_audio, ...}.
    Audio analysis of the session when it can be read; else the arrangement payload (region layout)."""
    try:
        max_scenes = max(2, min(16, int(max_scenes or 12)))
    except (TypeError, ValueError, OverflowError):  # sent by the page: "abc" or Infinity is the default
        max_scenes = 12
    try:
        sp = Path(str(session_path)).expanduser() if session_path else None
        is_session = sp is not None and sp.is_file() and sp.suffix.lower() == ".ardour"
    except (OSError, RuntimeError, ValueError):     # "~nobody/x", a name too long for the disk
        sp, is_session = None, False
    if is_session:
        if use_cache and proj is None:
            mf = _load_manifest(sp)
            try:
                key = _session_key(sp)
            except OSError:
                key = None
            if mf and key and mf.get("key") == key and mf.get("max_scenes") == max_scenes and mf.get("scenes"):
                return {k: mf[k] for k in ("scenes", "arrangement_order", "tempo", "sample_rate", "beats_per_bar",
                                           "analyzed_audio", "sections") if k in mf} | {"ok": True, "source": "cache"}
        try:
            proj = proj if proj is not None else load_project(sp)
            feats = session_bar_features(proj)
            markers = extract_session_markers(
                sp, proj=proj, tempo=feats["tempo"], sample_rate=feats["sr"], beats_per_bar=feats["beats_per_bar"]
            )
            if markers:
                feats["markers"] = markers
            res = detect_from_features(feats, max_scenes=max_scenes, beats_per_bar=feats["beats_per_bar"])
            if follows_a_map(proj):
                feats["tempo"] = round(feats["tempo"], 2)      # as the page has it (js/tempogrid.js firstBpm)
                _on_the_view(res, proj.seconds_at, feats["tempo"])
            if res["scenes"]:
                res.update(ok=True, tempo=round(feats["tempo"], 6), sample_rate=feats["sr"],
                           beats_per_bar=feats["beats_per_bar"], analyzed_audio=True, source="detect",
                           bars_total=feats["bars"])
                return res
        except Exception as e:                       # unreadable session: fall back to the arrangement
            fallback = _detect_from_arrangement(sp, tracks_payload, tempo, max_scenes)
            fallback["warning"] = f"audio analysis failed: {type(e).__name__}: {e}"
            return fallback
    return _detect_from_arrangement(sp, tracks_payload, tempo, max_scenes)


def render_track_channels(proj, t, sr: int, length_s: float, warn: list) -> np.ndarray:
    """A track's regions as heard, float32: (n,) for mono regions, (n, 2) when its regions are stereo (a Studio
    stereo region plays one mono file per channel: source-0 = left, source-1 = right), so the slice keeps width."""
    import copy
    import types
    stereo = False
    for c in t.clips:
        tk = getattr(c, "take", None)
        if tk is not None and getattr(tk, "extra_paths", None):
            stereo = True
            break
    if not stereo:
        return np.asarray(proj.render(t, sr, length_s, warn), dtype=np.float32)
    chans = []
    for k in (0, 1):
        clips = []
        for c in t.clips:
            cc = copy.copy(c)
            if getattr(c, "takes", None):
                tks = []
                for tk in c.takes:
                    t2 = copy.copy(tk)
                    paths = [p for p in [tk.path] + list(tk.extra_paths or []) if p is not None]
                    if paths:
                        t2.path = paths[min(k, len(paths) - 1)]
                    t2.extra_paths = []
                    tks.append(t2)
                cc.takes = tks
            clips.append(cc)
        view = types.SimpleNamespace(name=t.name, clips=clips)
        chans.append(np.asarray(proj.render(view, sr, length_s, warn), dtype=np.float32))
    n = min(len(chans[0]), len(chans[1]))
    return np.stack([chans[0][:n], chans[1][:n]], axis=1)


def slice_session_scenes(
    session_path: str | Path,
    scenes: list[dict[str, Any]] | None = None,
    arrangement_order: list[dict[str, Any]] | None = None,
    tempo: float | None = None,
    sample_rate: int | None = None,
    max_scenes: int = 12,
    out_dir: str | Path | None = None,
    refresh: bool = False,
    peak_db: float = SILENT_PEAK_DB,
    rms_db: float = SILENT_RMS_DB,
    fade_ms: float = EDGE_FADE_MS,
    progress=None,
) -> dict[str, Any]:
    """Render exact-length per-track WAV slices for every scene (see the module docstring). Returns
    {ok, scenes, arrangement_order, clips:[{track_id, track_name, scene_index, slot, file, beats, bars, name,
    samples, sample_rate}], skipped, out_dir, tempo, sample_rate}."""
    import soundfile as sf
    try:                                             # "~nobody/x", a name too long for the disk: not a session
        sp = Path(str(session_path)).expanduser()
        is_session = sp.is_file() and sp.suffix.lower() == ".ardour"
    except (OSError, RuntimeError, ValueError):
        sp, is_session = Path(str(session_path)), False
    if not is_session:
        return {"ok": False, "error": f"not a session file: {sp}"}
    out = Path(out_dir).expanduser() if out_dir else auto_dir(sp)
    key = _session_key(sp)
    custom = scenes is not None
    if not refresh and not custom and not out_dir:
        mf = _load_manifest(sp)
        try:                                         # a damaged manifest is a cache miss (sliced again), never an error
            fresh = bool(mf and mf.get("key") == key and mf.get("max_scenes") == max_scenes and mf.get("clips")
                         and all(Path(c["file"]).is_file() for c in mf["clips"]))
        except (KeyError, TypeError, ValueError, OSError):
            fresh = False
        if fresh:
            return {**{k: v for k, v in mf.items() if k != "key"}, "ok": True, "source": "cache"}
    t0 = time.time()
    proj = load_project(sp)
    sr = int(proj.sample_rate or sample_rate or 48000)
    try:
        s_tempo = float(proj.tempo or tempo or 120.0)
    except (TypeError, ValueError):
        s_tempo = 120.0
    if not (math.isfinite(s_tempo) and s_tempo > 0.0):     # a NaN tempo from the page would make every scene NaN
        s_tempo = 120.0
    bpb = int(proj.beats_per_bar or 4)
    mapped = follows_a_map(proj)
    if mapped:                                       # a scene's start and end are the page's beats, its bars the song's own
        s_tempo, bpb = round(s_tempo, 2), proj.beats_per_bar or 4
    tracks = heard_audio_tracks(proj)
    det: dict[str, Any] = {}
    if not custom:
        det = detect_unique_scenes(sp, tempo=s_tempo, max_scenes=max_scenes, proj=proj, use_cache=False)
        scenes = det.get("scenes") or []
        arrangement_order = det.get("arrangement_order") or []
    try:                                             # scenes sent by the page: checked before anything is written
        scenes = [dict(s) for s in (scenes or [])]
        for i, s in enumerate(scenes):
            s.setdefault("index", i)
            s["index"] = int(s["index"])
            start = float(s["start"])
            if mapped:
                first = proj.beats_at(start * 60.0 / s_tempo)
                bars = int(s.get("bars") or max(1, round((proj.beats_at(float(s["end"]) * 60.0 / s_tempo) - first) / bpb)))
            else:
                bars = int(s.get("bars") or max(1, round((float(s["end"]) - start) / bpb)))
            if not (math.isfinite(start) and 0.0 <= start <= MAX_SCENE_BEAT and 1 <= bars <= MAX_SCENE_BARS
                    and 0 <= s["index"] < 10000):
                raise ValueError("out of range")
            s["bars"] = bars
            s["end"] = proj.seconds_at(first + bars * bpb) * s_tempo / 60.0 if mapped else start + bars * bpb
            s["len"] = float(s["end"] - start) if mapped else float(bars * bpb)
            s.setdefault("name", f"Scene {i + 1}")
            s.setdefault("label", f"{s['name']} ({bars}b)")
    except (KeyError, TypeError, ValueError, OverflowError):
        return {"ok": False, "error": "a scene needs a start and an end (or a number of bars) in beats",
                "scenes": [], "arrangement_order": [], "clips": []}
    if not arrangement_order:
        arrangement_order = [{"step": i, "scene_index": i, "name": s["name"], "label": s["label"],
                              "start": s["start"], "end": s["end"], "bars": s["bars"]} for i, s in enumerate(scenes)]
    if not scenes:
        return {"ok": False, "error": "no scenes found in this session", "scenes": [], "arrangement_order": [],
                "clips": []}

    out.mkdir(parents=True, exist_ok=True)
    fd, probe_name = tempfile.mkstemp(prefix=".slice-probe-", suffix=".tmp", dir=str(out))
    os.close(fd)
    try:
        os.unlink(probe_name)
    except OSError:
        pass
    # remove the previous run's slices (only files this module wrote, listed in its manifest)
    old = _load_manifest(sp) if not out_dir else None
    if old:
        for c in old.get("clips") or []:
            try:
                f = Path(c["file"]).resolve()
                if f.is_file() and out.resolve() in f.parents:
                    f.unlink()
            except Exception:
                pass

    plan = []
    for s in scenes:
        si = int(s["index"])
        n = scene_sample_len(s["bars"], s_tempo, sr, bpb)
        s0 = beats_to_samples(s["start"], s_tempo, sr)
        if mapped:
            n = max(1, beats_to_samples(s["end"], s_tempo, sr) - s0)
        d = out / f"scene_{si + 1:02d}"
        d.mkdir(parents=True, exist_ok=True)
        s.update(start_sample=s0, samples=n, sample_rate=sr, dir=str(d))
        plan.append((s, s0, n, d))

    used_names: dict[str, int] = {}
    file_names = {}
    for t in tracks:
        base = safe_name(t.name)
        if base in used_names:
            used_names[base] += 1
            base = f"{base}_{t.route_id or used_names[base]}"
        else:
            used_names[base] = 1
        file_names[id(t)] = base

    clips, skipped, warn = [], [], []
    end_s = max(float(s["end"]) for s in scenes) * 60.0 / s_tempo
    for ti, t in enumerate(tracks):
        # only as far as this track has regions (cut_exact pads the rest with silence): a scene past the song's end
        # used to render every track out to it, holding the whole length of silence in memory per track
        try:
            t_end = max((float(c.end) for c in t.clips if not getattr(c, "muted", False)), default=0.0)
        except (TypeError, ValueError, AttributeError):
            t_end = end_s
        t_len = min(end_s, t_end + 1.0) if math.isfinite(t_end) else end_s
        y = render_track_channels(proj, t, sr, max(t_len, 1.0 / sr), warn)
        for s, s0, n, d in plan:
            seg = cut_exact(y, s0, n)
            pk, rms = level_db(seg)
            if pk < peak_db or rms < rms_db:
                skipped.append({"scene_index": s["index"], "track_id": str(t.route_id), "track_name": t.name,
                                "reason": f"silent (peak {pk:.1f} dBFS, rms {rms:.1f} dBFS)"})
                continue
            seg = apply_edge_fades(seg, sr, fade_ms)
            f = d / f"{file_names[id(t)]}.wav"
            tmp_wav = d / f".{file_names[id(t)]}.{os.getpid()}.{threading.get_ident()}.tmp.wav"
            try:
                sf.write(str(tmp_wav), seg, sr, subtype="FLOAT")
                os.replace(tmp_wav, f)
            finally:
                try:
                    tmp_wav.unlink(missing_ok=True)
                except OSError:
                    pass
            clips.append({
                "track_id": str(t.route_id),
                "track_name": t.name,
                "scene_index": int(s["index"]),
                "slot": int(s["index"]),
                "file": str(f),
                "beats": float(s["bars"] * bpb),
                "bars": int(s["bars"]),
                "name": f"{s['name']} · {t.name}"[:60],
                "samples": int(n),
                "channels": int(seg.shape[1]) if seg.ndim == 2 else 1,
                "sample_rate": sr,
                "start_beat": float(s["start"]),
                "peak_db": round(pk, 2),
                "rms_db": round(rms, 2),
            })
        del y
        if progress:
            progress(ti + 1, len(tracks), t.name)
    for s in scenes:
        s["clip_count"] = sum(1 for c in clips if c["scene_index"] == s["index"])

    res = {
        "ok": True,
        "source": "slice",
        "session": str(sp),
        "out_dir": str(out),
        "tempo": round(s_tempo, 6),
        "sample_rate": sr,
        "beats_per_bar": bpb,
        "analyzed_audio": bool(det.get("analyzed_audio", custom is False)),
        "scenes": scenes,
        "arrangement_order": arrangement_order,
        "sections": det.get("sections"),
        "clips": clips,
        "skipped": skipped,
        "warnings": list(dict.fromkeys(warn))[:20],
        "seconds": round(time.time() - t0, 2),
        "max_scenes": max_scenes,
    }
    if not out_dir:
        _write_json(out / MANIFEST, {**res, "key": key})
    return res


# ====================================================================== arrangement-only fallback (no audio)
def _parse_ardour_time(tok: str, sr: int, bpm: float) -> float:
    tok = (tok or "").strip()
    if not tok:
        return 0.0
    if tok.startswith("a"):
        try:
            return (int(tok[1:]) / SUPERCLOCK) * (bpm / 60.0)
        except ValueError:
            return 0.0
    if tok.startswith("b"):
        try:
            return int(tok[1:]) / 1920.0
        except ValueError:
            return 0.0
    try:
        return (float(tok) / max(1, sr)) * (bpm / 60.0)
    except ValueError:
        return 0.0


def _saved_map(sp: Path | None):
    """The bars of a session file whose tempo changes or whose first bar is short: (its clock, quarter notes the first bar
    is short of a whole one, quarter notes a bar), else None (every bar has the same length from 0:00)."""
    if sp is None or not sp.is_file() or sp.suffix.lower() != ".ardour":
        return None
    try:
        from hypnomix.project import ardour as AR
        root = ET.parse(sp).getroot()
        version = AR.session_version(root)
        if version < 7000 or root.find("TempoMap") is None:
            return None
        clock, _, bpb, points = AR.tempo_map(root, AR.sample_rate(root), version, [])
        lead = float(AR.lead_in(list(root.find("TempoMap").iter("Meter"))))
        return (clock, lead, float(bpb or 4)) if points > 1 or lead else None
    except Exception:
        return None


def _arrangement_tracks(sp: Path | None, tracks_payload, bpm: float, clock=None) -> tuple[list[dict], float, int]:
    from hypnomix.project.ardour import is_holding_region_name

    parsed: list[dict[str, Any]] = []
    sr = 48000
    if sp is not None and sp.is_file() and sp.suffix.lower() == ".ardour":
        try:
            root = ET.parse(sp).getroot()
            sr = int(root.attrib.get("sample-rate", sr))
            tn = root.find(".//Tempos/Tempo")
            if tn is not None and tn.attrib.get("npm"):
                bpm = float(tn.attrib["npm"])
            for idx, pl in enumerate(root.findall(".//Playlists/Playlist")):
                clips = []
                for ci, r in enumerate(pl.findall("Region")):
                    L = r.attrib.get("length", "")
                    if is_holding_region_name(r.attrib.get("name")) or r.attrib.get("muted", "0") == "1" or "@" not in L:
                        continue
                    l_tok, p_tok = L.split("@", 1)
                    if clock is not None:
                        dur, pos = (v * bpm / 60.0 for v in clock.cnt(L))
                    else:
                        pos, dur = _parse_ardour_time(p_tok, sr, bpm), _parse_ardour_time(l_tok, sr, bpm)
                    if dur > 0.25:
                        clips.append({"id": r.attrib.get("id", f"r_{idx}_{ci}"), "name": r.attrib.get("name", ""),
                                      "source_id": r.attrib.get("source-0", ""), "start": pos, "len": dur})
                if clips:
                    parsed.append({"id": pl.attrib.get("orig-track-id", f"pl_{idx}"), "name": pl.attrib.get("name", ""),
                                   "clips": clips})
        except Exception:
            parsed = []
    if not parsed and isinstance(tracks_payload, list):
        for idx, t in enumerate(tracks_payload):
            if not isinstance(t, dict) or t.get("isMaster") or t.get("isReturn"):
                continue
            clips = []
            for ci, c in enumerate(t.get("clips") if isinstance(t.get("clips"), list) else []):
                if not isinstance(c, dict) or c.get("muted") or is_holding_region_name(c.get("name")):
                    continue
                try:                                 # sent by the page: one clip with an unusable number is left out
                    c_start, c_len = float(c.get("start", 0.0)), max(0.25, float(c.get("len", 4.0)))
                except (TypeError, ValueError):
                    continue
                if not (math.isfinite(c_start) and math.isfinite(c_len)):
                    continue
                clips.append({"id": str(c.get("id", f"c_{idx}_{ci}")), "name": str(c.get("name", "")),
                              "source_id": str(c.get("sourceId") or c.get("name") or ""),
                              "start": c_start, "len": c_len})
            if clips:
                parsed.append({"id": str(t.get("id", idx)), "name": str(t.get("name", "")), "clips": clips})
    return parsed, bpm, sr


def _detect_from_arrangement(sp: Path | None, tracks_payload, tempo, max_scenes: int) -> dict[str, Any]:
    """Region layout only: per-bar activity per track (region coverage) + a region identity hash, then the same
    segmentation / clustering / naming as the audio path."""
    try:
        bpm = float(tempo or 120.0)
    except (TypeError, ValueError):
        bpm = 120.0
    if not (math.isfinite(bpm) and bpm > 0.0):
        bpm = 120.0
    saved = _saved_map(sp)
    parsed, bpm, sr = _arrangement_tracks(sp, tracks_payload, bpm, clock=saved[0] if saved else None)
    if saved:                                        # from time to the song's own bars, four counts to each of them
        clock, lead, bpb = saved
        count = lambda v: (lead + clock.s_to_beats(max(0.0, v) * 60.0 / bpm)) * 4.0 / bpb       # noqa: E731
        for t in parsed:
            for c in t["clips"]:
                if math.isfinite(c["start"]) and math.isfinite(c["len"]):
                    a, b = count(c["start"]), count(c["start"] + c["len"])
                    c["start"], c["len"] = a, b - a
    empty = {"ok": True, "scenes": [], "arrangement_order": [], "tempo": bpm, "analyzed_audio": False,
             "source": "arrangement"}
    # only regions inside the analysed span count: one that starts hours past the song (a stray or damaged region)
    # used to size the bar-by-bar comparison, which grows with the square of the length
    limit_beats = MAX_ARRANGEMENT_BARS * 4.0
    for t in parsed:
        t["clips"] = [c for c in t["clips"]
                      if math.isfinite(c["start"]) and math.isfinite(c["len"]) and -limit_beats <= c["start"] < limit_beats]
    parsed = [t for t in parsed if t["clips"]]
    if not parsed:
        return empty
    max_end = min(limit_beats, max(c["start"] + c["len"] for t in parsed for c in t["clips"]))
    nb = int(math.ceil(max_end / 4.0))
    if nb <= 0:
        return empty
    act = np.zeros((nb, len(parsed)))
    ident = np.zeros((nb, len(parsed)))
    vocal = np.zeros(nb)
    for ti, t in enumerate(parsed):
        voc = bool(VOCAL_RE.search(t["name"]))
        for c in t["clips"]:
            b0, b1 = c["start"] / 4.0, (c["start"] + c["len"]) / 4.0
            for b in range(max(0, int(b0)), min(nb, int(math.ceil(b1)))):
                ov = min(b + 1, b1) - max(b, b0)
                if ov >= 0.25:
                    act[b, ti] = 1.0
                    key = f"{c['name']}|{c['source_id']}|{round((b - b0) % 64, 1)}"
                    ident[b, ti] = (zlib.crc32(key.encode("utf-8")) % 997) / 997.0
                    if voc:
                        vocal[b] = 1.0
    feats: dict[str, Any] = {"act": np.concatenate([act, ident * act], axis=1), "vocal": vocal}
    markers = extract_session_markers(sp, tempo=bpm, sample_rate=sr, beats_per_bar=saved[2] if saved else 4)
    if markers:
        feats["markers"] = markers
    if saved:
        bar_at = lambda b: clock.beats_to_s(b * bpb - lead)       # noqa: E731
        feats["lead_bars"] = _lead_bars(bar_at, nb)
    res = detect_from_features(feats, max_scenes=max_scenes)
    if saved:
        bpm = round(bpm, 2)                          # as the page has it (js/tempogrid.js firstBpm)
        _on_the_view(res, lambda v: bar_at(v / 4.0), bpm)
    res.update(ok=True, tempo=round(bpm, 6), sample_rate=sr, beats_per_bar=4, analyzed_audio=False,
               source="arrangement")
    return res
