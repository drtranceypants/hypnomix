#!/usr/bin/env python3
"""Render audio tracks straight from a Live set (.als) to full-length WAVs from bar 1, without opening Live:
clip gain, clip fades and straight-line warps (offset + tempo stretch) baked in; no faders or effects.

Use it to get clean stems for `hypnomix prep` / `automix`, or to re-render after replacing source files
(for example with de-hissed versions).

Usage:
    hypnomix render SET.als [--group "Vocals"] [--tracks "Lead" "Double"] [--out DIR]
                   [--sources DIR] [--tighten 35] [--sr 44100]

  --group     only the audio tracks inside this group (default: every audio track)
  --sources   folder of replacement files named like the originals (<original name>.wav), used when present
  --tighten   auto-fade each clip where it is this many dB below its own peak (silences the hiss before and
              after the performance inside each clip; 35 is a good start for vocals)

Warped clips are stretched WITHOUT changing pitch, like Live's warp modes (Rubber Band R3 when the
`rubberband` CLI is installed, `brew install rubberband`; otherwise a phase vocoder). Resampling instead
would detune them: a 3% tempo difference is 55 cents. Verified against Live 12 captures: 0 cents, +-0.05 LU.
Every clip edge gets Live's default ~3 ms fade so cuts don't click.

Clips are played like Live: from the start marker, and looped clips wrap from loop end to loop start
(missing this put whole phrases in the wrong place on sets that use looped vocal clips).

Render cache: each rendered clip is kept (HypnoMix home/cache/render, capped at HYPNOMIX_RENDER_CACHE_MB, default
6144, or 2048 on a disk with under 24 GB free) keyed by its source file, its settings, the tempo and the sample rate, so rendering the same set again only
renders what changed, bit for bit the same. --no-cache (or HYPNOMIX_NO_CACHE=1) renders everything again.

Limits: warped clips are rendered from their first and last warp markers (a straight-line stretch); clips
with several warp markers that bend the timing will drift between markers. Unwarped clips are exact.
Output is 32-bit float, so nothing clips. Write re-renders to a NEW folder: Live caches audio by file
path and keeps playing the old audio if you overwrite a file it has loaded.
"""
import argparse, collections, concurrent.futures, gzip, heapq, math, os, re, shutil, subprocess, sys, tempfile, threading, time
from hypnomix.core import netpath
from hypnomix.core.gz import read_gz
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.core.paths import out_at


def v(n, p):
    e = n.find(p) if n is not None else None
    return e.get("Value") if e is not None else None


def clip_source(c, als, sources):
    fr = c.find("./SampleRef/FileRef")
    path = v(fr, "./Path") or ""
    rel = v(fr, "./RelativePath") or ""
    home = Path(als).parent
    path, rel = str(netpath.local(path, home)), str(netpath.local(rel, home))       # another computer is never asked
    cand = Path(path) if path and Path(path).exists() else (home / rel)
    if sources:
        alt = Path(sources) / (Path(path or rel).stem + ".wav")
        if alt.exists():
            return alt
    return cand


# ---------------------------------------------------------------- render cache
# Each rendered clip is kept under <HypnoMix home>/cache/render/, keyed by a hash of: the source file (path, mtime,
# size), the clip's XML (warp markers, loop, fades, gain: everything but where it sits on the timeline), its
# length, the tempo, the sample rate, --tighten and the stretcher in use. A changed clip or file is a new key, so
# a stale render is never reused. Size cap: HYPNOMIX_RENDER_CACHE_MB (default 6144, or 2048 when the disk has under 24 GB free), oldest-used removed first,
# kept with a running total (CacheIndex below): the folder is listed once, not again every few writes.
# Off with --no-cache or HYPNOMIX_NO_CACHE=1. Clips are kept as 32-bit float (what render writes; clips on one
# Arrangement track never overlap, so the written files are bit for bit the same with or without the cache).
CACHE_VERSION = 2        # 2: clips with many warp markers keep their pitch
CACHE_STATS = {"hits": 0, "misses": 0, "writes": 0, "scans": 0}      # scans: full listings of the cache folder
_PUTS = [0]
_HAVE_RB = [bool(shutil.which("rubberband"))]       # the stretcher in use is part of every key
# Set to [False] (tests only) to skip the phase-vocoder fallback, so a multi-marker clip without Rubber Band takes
# the plain varying-speed read (exact timing, pitch moves). Left at True, nothing changes.
_ALLOW_VOCODER = [True]
# A preview of timing nudges (`hypnomix ab`) turns this on so two-marker clips also go through `_timemap_read`
# (the same way for the clip before and after a nudge). Clips with more than two markers now always use
# `_timemap_read` when Rubber Band is installed, so for those clips this switch is redundant (kept for `ab`).
# Looped clips and files that cannot be mapped keep the plain read.
WARP_TIMEMAP = [False]


def cache_dir():
    d = os.environ.get("HYPNOMIX_RENDER_CACHE")
    if d:
        return Path(d).expanduser()
    from hypnomix.core.atomic import cache_root          # the same hypnomix home as every other cache (HYPNOMIX_HOME)
    return cache_root() / "render"


def cache_enabled(flag=None):
    if flag is not None:
        return bool(flag)
    return os.environ.get("HYPNOMIX_NO_CACHE", "") in ("", "0")


def cache_key(c, src, spb, SR, tighten, beats, ls, le, start_rel, loop_on, pre_beats=0.0, xfade_out=False):
    import copy, hashlib, tempfile
    try:
        st = Path(src).stat()
    except OSError:
        return None
    if not os.environ.get("HYPNOMIX_RENDER_CACHE") and \
            str(Path(src).resolve()).startswith(str(Path(tempfile.gettempdir()).resolve())):
        return None                      # throwaway files (tests, previews) are not worth keeping
    cc = copy.deepcopy(c)
    cc.tail = None
    cc.attrib.pop("Time", None)
    for tag in ("CurrentStart", "CurrentEnd"):
        el = cc.find(tag)
        if el is not None:
            cc.remove(el)
    h = hashlib.sha256(ET.tostring(cc))
    xfade_tag = ("xfade", round(float(pre_beats or 0.0), 9), bool(xfade_out)) if (pre_beats or xfade_out) else ()
    h.update(repr((CACHE_VERSION, str(Path(src).resolve()), st.st_mtime_ns, st.st_size, round(spb, 12), SR,
                   float(tighten or 0), round(beats, 9), ls, le, start_rel, loop_on, _HAVE_RB[0])
                  + (("timemap",) if WARP_TIMEMAP[0] else ())
                  + xfade_tag).encode())
    return h.hexdigest()


def cache_get(key):
    if not key:
        return None
    p = cache_dir() / key[:2] / f"{key}.npy"
    try:
        a = np.load(p, allow_pickle=False)
    except (OSError, ValueError):
        CACHE_STATS["misses"] += 1
        return None
    try:
        os.utime(p)                      # recently used: kept longest when the cache is trimmed
    except OSError:
        pass
    CACHE_STATS["hits"] += 1
    return a


def cache_put(key, seg):
    if not key:
        return
    d = cache_dir() / key[:2]
    try:
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f".{key}.{os.getpid()}.{threading.get_ident()}.tmp.npy"
        np.save(tmp, np.asarray(seg, dtype=np.float32), allow_pickle=False)
        final = d / f"{key}.npy"
        os.replace(tmp, final)
        CACHE_STATS["writes"] += 1
    except OSError:
        return
    _PUTS[0] += 1
    _after_put(final)


class CacheIndex:
    """What the render cache holds, kept in memory so a write does not list the whole folder again: path -> (mtime,
    size), a heap of (mtime, size, path) with the least recently used first, and the running total in bytes. ONE scan
    builds it (`scan`); after that each write adds to it (`add`) and `trim` removes the oldest entries while the total
    is over the cap, checking each one on disk first (a file used or replaced since is newer now and is put back;
    one another program already removed is just forgotten). The result is the same set of removals a full scan would
    pick."""

    def __init__(self, root):
        self.root, self.files, self.heap, self.total, self.seen = Path(root), {}, [], 0, time.monotonic()
        self.lock = threading.Lock()

    def scan(self):
        files = {}
        try:
            subs = [e.path for e in os.scandir(self.root) if e.is_dir(follow_symlinks=False)]
        except OSError:
            subs = []
        for sd in subs:
            try:
                with os.scandir(sd) as it:
                    for e in it:
                        if e.name.endswith(".npy"):
                            try:
                                st = e.stat()
                                files[e.path] = (st.st_mtime, st.st_size)
                            except OSError:
                                pass
            except OSError:
                pass
        self.files = files
        self.heap = [(mt, sz, p) for p, (mt, sz) in files.items()]
        heapq.heapify(self.heap)
        self.total = sum(sz for _, sz in files.values())
        self.seen = time.monotonic()
        CACHE_STATS["scans"] = CACHE_STATS.get("scans", 0) + 1

    def add(self, path, mtime, size):
        old = self.files.get(path)
        if old:
            self.total -= old[1]
        self.files[path] = (mtime, size)
        self.total += size
        heapq.heappush(self.heap, (mtime, size, path))

    def drop(self, path):
        old = self.files.pop(path, None)
        if old:
            self.total -= old[1]

    def trim(self, cap):
        removed = 0
        while self.total > cap and self.heap:
            mt, sz, p = heapq.heappop(self.heap)
            if self.files.get(p) != (mt, sz):
                continue                                    # an old heap entry: that file was added again or is gone
            try:
                st = os.stat(p)
            except OSError:
                self.drop(p)                                # another program removed it
                continue
            if st.st_mtime != mt or st.st_size != sz:
                self.add(p, st.st_mtime, st.st_size)        # used or replaced since we looked: newer, so it waits
                continue
            try:
                os.unlink(p)
                removed += sz
            except OSError:
                pass
            self.drop(p)
        return removed


_INDEX = [None]
_INDEX_LOCK = threading.Lock()
RESCAN_S = 600.0              # look at the whole folder again after this long, for what other programs wrote or removed


def default_cap_mb():
    """A song of 40+ tracks needs 2 to 3 GB of rendered clips; a 2 GB cap made every scan of such a song throw out
    what it was about to need next (the oldest clip went first, and the oldest is the next one asked for) and render
    it again. 6 GB when the disk has room (24 GB free or more), else the old 2 GB."""
    try:
        root = cache_dir()
        probe = root if root.exists() else root.parent
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        if shutil.disk_usage(probe).free >= 24e9:
            return 6144
    except OSError:
        pass
    return 2048


def _cap_bytes(cap_mb=None):
    env = os.environ.get("HYPNOMIX_RENDER_CACHE_MB", "")
    return float(cap_mb if cap_mb is not None else (env or default_cap_mb())) * 1e6


def _after_put(final):
    """A clip was just written: keep the running total, and trim (oldest first) only when it is over the cap. The folder is
    listed once, at the first write and then at most every RESCAN_S seconds, never every few writes."""
    root = cache_dir()
    with _INDEX_LOCK:
        ix = _INDEX[0]
        if ix is None or ix.root != root or time.monotonic() - ix.seen > RESCAN_S:
            ix = _INDEX[0] = CacheIndex(root)
            ix.scan()                                       # lists the file just written too
        else:
            try:
                st = os.stat(final)
                ix.add(str(final), st.st_mtime, st.st_size)
            except OSError:
                pass
        ix.trim(_cap_bytes())


def cache_trim(cap_mb=None):
    """Remove the least recently used entries until the cache is under its cap (one full look at the folder). Returns
    bytes removed. Called once when a render command ends; writes use the running total instead (`_after_put`)."""
    root = cache_dir()
    if not root.exists():
        return 0
    with _INDEX_LOCK:
        ix = _INDEX[0] = CacheIndex(root)
        ix.scan()
        return ix.trim(_cap_bytes(cap_mb))


_STRETCH = collections.OrderedDict()      # whole-file stretches, least recently used first
_STRETCH_BYTES = [0]
_STRETCH_MAX_BYTES = 512 * 1024 * 1024    # the oldest stretches are dropped past this total
_STRETCH_LOCK = threading.Lock()          # segments render in a thread pool
_STRETCH_GATES = {}                       # one lock per (file, factor, rate): the stretch is made once


def _stretch_put(key, a):
    with _STRETCH_LOCK:
        old = _STRETCH.pop(key, None)
        if old is not None:
            _STRETCH_BYTES[0] -= old.nbytes
        _STRETCH[key] = a
        _STRETCH_BYTES[0] += a.nbytes
        while _STRETCH_BYTES[0] > _STRETCH_MAX_BYTES and len(_STRETCH) > 1:
            _, dropped = _STRETCH.popitem(last=False)
            _STRETCH_BYTES[0] -= dropped.nbytes


def stretched(src, k, SR):
    """Whole source file (mono) time-stretched by factor k (output = k x input length), pitch unchanged, at SR."""
    key = (str(src), round(k, 6), SR)
    with _STRETCH_LOCK:
        if key in _STRETCH:
            _STRETCH.move_to_end(key)
            return _STRETCH[key]
        gate = _STRETCH_GATES.setdefault(key, threading.Lock())
    with gate:                                 # clips rendering side by side that need the same stretch wait for one
        with _STRETCH_LOCK:
            if key in _STRETCH:
                _STRETCH.move_to_end(key)
                return _STRETCH[key]
        return _stretched_new(src, k, SR, key)


def _stretched_new(src, k, SR, key):
    from hypnomix.core import dsp
    # falls back to ffmpeg for formats soundfile can't read (some .aif loops). Read as float32 (half the memory of a
    # float64 copy of the whole file) and averaged in float64: the same mono samples for 16/24-bit and float files
    a, sr = dsp.load(src, dtype=np.float32)
    a = a.mean(1, dtype=np.float64)
    if abs(k - 1) >= 1e-5:
        if shutil.which("rubberband"):
            with tempfile.TemporaryDirectory(prefix="hypnomix-work-") as td:
                from hypnomix.core import tools
                fi, fo = os.path.join(td, "i.wav"), os.path.join(td, "o.wav")
                sf.write(fi, a.astype(np.float32), sr, subtype="FLOAT")
                subprocess.run(["rubberband", "-3", "-q", "-t", f"{k:.8f}", fi, fo], check=True, capture_output=True,
                               **tools.no_window_kwargs())
                a = sf.read(fo, always_2d=True, dtype="float32")[0].mean(1, dtype=np.float64)   # a float file: exact
        else:
            import librosa
            a = librosa.effects.time_stretch(a.astype(np.float32), rate=1 / k)
    if sr != SR:
        from scipy.signal import resample_poly   # loaded on first use: importing scipy.signal costs ~0.5 s
        ratio = Fraction(SR / sr).limit_denominator(2000)
        a = resample_poly(a, ratio.numerator, ratio.denominator)   # sample-rate change only: pitch-neutral
    _stretch_put(key, a)
    return a


def song_end(root):
    """(end in beats, [stray clips]) for the whole song: where the main-lane clips on playing tracks end. A clip
    or two running far past everything else (a stray loop, a forgotten take) is not the song: those are listed,
    and the song ends where the rest does."""
    ends = []
    for t in root.find(".//Tracks"):
        if t.tag not in ("AudioTrack", "MidiTrack") or v(t, "./DeviceChain/Mixer/Speaker/Manual") == "false":
            continue
        lane = t.find("./DeviceChain/MainSequencer/Sample/ArrangerAutomation/Events") if t.tag == "AudioTrack" else \
            t.find("./DeviceChain/MainSequencer/ClipTimeable/ArrangerAutomation/Events")
        for c in (list(lane) if lane is not None else []):
            if v(c, "./Disabled") != "true" and c.find("./CurrentEnd") is not None:
                ends.append((float(v(c, "./CurrentEnd")), v(t, "./Name/EffectiveName"), float(v(c, "./CurrentStart"))))
    if not ends:
        return 0.0, []
    e = np.array([x[0] for x in ends])
    p90 = float(np.percentile(e, 90))
    keep = e <= max(p90 * 1.25, p90 + 64)              # 16 bars of grace past where 9 in 10 clips end
    end = float(e[keep].max()) if keep.any() else float(e.max())
    strays = [f"{nm}: a clip from bar {cs / 4 + 1:.0f} to bar {ce / 4 + 1:.0f}" for (ce, nm, cs), k in zip(ends, keep) if not k]
    return end, strays


def _xfade_join(items, n, xf):
    """Lay (start, audio, body_len) pieces end to end into n samples. audio may run xf samples past its body: that
    tail fades out under the next piece's first xf samples (equal power), so the timing of every piece stays exact."""
    out = np.zeros(n, dtype=np.float64)
    last = len(items) - 1
    for i, (start, audio, body) in enumerate(items):
        a = np.array(audio, dtype=np.float64)
        f = min(xf, body)
        if i > 0 and f > 0:
            a[:f] *= np.sin(np.linspace(0.0, np.pi / 2.0, f))
        if i < last and len(a) > body:
            t = len(a) - body
            a[body:] *= np.cos(np.linspace(0.0, np.pi / 2.0, t))
        end = min(n, start + len(a))
        if end > start:
            out[start:end] += a[:end - start]
    return out


def _grab(srcm, a, b):
    """srcm[a:b] with zeros where it runs outside the file."""
    out = np.zeros(max(0, b - a), dtype=np.float32)
    c0, c1 = max(0, a), min(len(srcm), b)
    if c1 > c0:
        out[c0 - a:c1 - a] = srcm[c0:c1]
    return out


def _vocoder_read(srcm, SR, sec, mb, cb, spb, n):
    """Pitch-kept stretch along the markers without Rubber Band: each stretch between two markers goes through
    librosa's phase vocoder on its own, joined with short equal-power crossfades. Exactly n samples."""
    import librosa
    xf = 512
    ys = [0]
    for b_ in mb:
        if cb[0] < b_ < cb[-1]:
            y = int(round((float(b_) - float(cb[0])) * spb * SR))
            if ys[-1] + 64 <= y <= n - 64:
                ys.append(y)
    ys.append(n)
    step = float(sec[-1] - sec[-2]) if len(sec) > 1 else 0.0
    xs = [float(sec[y]) * SR if y < len(sec) else (float(sec[-1]) + step) * SR for y in ys]
    items = []
    for i in range(len(ys) - 1):
        L = ys[i + 1] - ys[i]
        rate = (xs[i + 1] - xs[i]) / L                        # source samples per output sample
        ext = xf if i < len(ys) - 2 else 0
        want = L + ext
        a0 = int(round(xs[i]))
        if rate <= 0:
            raise ValueError("markers run backwards")
        if abs(rate - 1.0) < 1e-3 or int(round(want * rate)) < 2048:
            piece = np.interp(xs[i] + np.arange(want) * rate, np.arange(len(srcm)), srcm, left=0.0, right=0.0)
        else:
            chunk = _grab(srcm, a0, a0 + int(round(want * rate)))
            st = librosa.effects.time_stretch(chunk, rate=rate)
            piece = np.pad(st, (0, max(0, want - len(st))))[:want]
        items.append((ys[i], piece, L))
    return _xfade_join(items, n, xf)


def _pitch_kept_read(srcm, SR, sec, ms, mb, cb, spb, n, warn, name):
    """n samples along the markers with the pitch kept: Rubber Band when there, else (or if it fails) the phase
    vocoder per segment; only if that also fails the old varying-speed read, with a warning."""
    seg = _timemap_read(srcm, SR, sec, ms, mb, cb, spb, n, warn, name) if _HAVE_RB[0] else None
    if seg is None:
        try:
            if not _ALLOW_VOCODER[0]:
                raise RuntimeError("phase vocoder switched off")
            seg = _vocoder_read(srcm, SR, sec, mb, cb, spb, n)
        except Exception as e_:
            if warn is not None:
                warn.append(f"{name}: could not keep the pitch along the warp markers ({type(e_).__name__}); "
                            f"the pitch of this clip may be off")
            seg = np.interp(sec * SR, np.arange(len(srcm)), srcm, left=0.0, right=0.0)
    return seg


def _timemap_read(srcm, SR, sec, ms, mb, cb, spb, clip_len, warn=None, name=""):
    """The clip's source stretched along its warp markers with Rubber Band, pitch kept, or None when it cannot be
    done (a start before the file, a stretch too short to map): the caller then reads at varying speed.
    Stretches each segment between consecutive markers individually (with window padding and a short crossfade at
    marker boundaries; unstretched 1:1 segments are copied directly) because Rubber Band's single-pass `-M` time
    map smooths ratio jumps across FFT frames and drifts 8-20+ ms on abrupt warps.
    sec = source seconds at every output sample, ms / mb = the markers (source seconds, clip beats), cb = clip beats
    at every output sample."""
    if len(sec) < 4096 or sec[0] < 0 or sec[-1] * SR > len(srcm) + 2:
        return None
    keys = [(float(sec[0]) * SR, 0.0)]
    for s_, b_ in zip(ms, mb):
        if cb[0] < b_ < cb[-1]:
            keys.append((float(s_) * SR, float((b_ - cb[0]) * spb * SR)))
    keys.append((float(sec[-1]) * SR, float(clip_len)))
    ok = [keys[0]]
    for k in keys[1:]:
        if k[0] > ok[-1][0] + 1e-6 and k[1] > ok[-1][1] + 1e-6:
            ok.append(k)
    if len(ok) < 2 or ok[-1][0] - ok[0][0] < 2048:
        return None
    # Merge neighbouring segments with near-equal stretch ratios to avoid unnecessary joins and processes
    segs = []
    for i in range(len(ok) - 1):
        x0, y0 = ok[i]
        x1, y1 = ok[i + 1]
        dx, dy = x1 - x0, y1 - y0
        if int(round(y1)) <= int(round(y0)):
            continue
        k = dy / dx
        if k < 0.05 or k > 20.0:
            return None
        if segs and abs(k - segs[-1][4]) < 1e-3:
            px0, py0 = segs[-1][0], segs[-1][1]
            segs[-1] = (px0, py0, x1, y1, (y1 - py0) / (x1 - px0))
        else:
            segs.append((x0, y0, x1, y1, k))
    if not segs:
        return None
    pad = 4096                                           # context samples on each side for Rubber Band's FFT window
    xfade = 1024                                         # ~23 ms crossfade at segment boundaries (a short one dips held
                                                         # notes: neighbouring runs come out at different phases)
    max_lag = int(round(0.012 * SR))                     # +-12 ms search covers a full half-period down to ~42 Hz
    small_lag = int(round(0.003 * SR))                   # prefer +-3 ms when correlation is already high
    trans_win = int(round(0.012 * SR))                   # 12 ms window on each side of a marker to spot a hit
    pre_xfade = min(256, xfade)                          # ~5.8 ms pre-marker fade when a marker sits on a hit
    try:
        with tempfile.TemporaryDirectory(prefix="hypnomix-work-") as td:
            def _render_seg(item):
                i, (x0, y0, x1, y1, k) = item
                oy0, oy1 = int(round(y0)), int(round(y1))
                olen = oy1 - oy0
                ext_l = (xfade + max_lag) if i > 0 else 0
                ext_r = (xfade + max_lag) if i < len(segs) - 1 else 0
                need_out = olen + ext_l + ext_r
                if abs(k - 1.0) < 1e-4:
                    idx = x0 + (np.arange(need_out) - ext_l) / k
                    seg = np.interp(idx, np.arange(len(srcm)), srcm, left=0.0, right=0.0)
                else:
                    sx0 = int(round(x0 - ext_l / k)) - pad
                    sx1 = int(round(x1 + ext_r / k)) + pad
                    chunk = np.zeros(sx1 - sx0, dtype=np.float32)
                    c0, c1 = max(0, sx0), min(len(srcm), sx1)
                    if c1 > c0:
                        chunk[c0 - sx0:c1 - sx0] = srcm[c0:c1]
                    from hypnomix.core import tools
                    fi, fo = os.path.join(td, f"i{i}.wav"), os.path.join(td, f"o{i}.wav")
                    sf.write(fi, chunk, SR, subtype="FLOAT")
                    subprocess.run(["rubberband", "-3", "-q", "-t", f"{k:.8f}", fi, fo],
                                   check=True, capture_output=True, **tools.no_window_kwargs())
                    st = sf.read(fo, always_2d=True, dtype="float32")[0].mean(1, dtype=np.float64)   # a float file: exact
                    start = int(round(pad * k))
                    seg = np.pad(st, (0, max(0, start + need_out - len(st))))[start:start + need_out]
                return x0, oy0, oy1, ext_l, ext_r, seg

            nw = min(4, os.cpu_count() or 1, len(segs))
            if nw > 1:
                with concurrent.futures.ThreadPoolExecutor(max_workers=nw) as ex:
                    rendered = list(ex.map(_render_seg, enumerate(segs)))
            else:
                rendered = [_render_seg(it) for it in enumerate(segs)]
    except Exception as e_:
        if warn is not None:
            warn.append(f"{name}: Rubber Band could not follow the warp markers ({type(e_).__name__}); "
                        f"the pitch of this clip may be off")
        return None
    out = np.zeros(clip_len, dtype=np.float64)
    for i, (x0, oy0, oy1, ext_l, ext_r, seg) in enumerate(rendered):
        olen = oy1 - oy0
        if i == 0:
            end = min(clip_len, oy1 + (min(xfade, ext_r) if len(rendered) > 1 else 0))
            n = end - oy0
            if n > 0:
                out[oy0:end] = seg[ext_l:ext_l + n]
            continue
        # If the marker sits on a transient (energy jumps sharply at x0 in the source), take the hit
        # from the incoming run with zero lag shift and crossfade just before the marker so the
        # outgoing run's extension never smears or pulls the attack early.
        ix0 = int(round(x0))
        pre_s = srcm[max(0, ix0 - trans_win):ix0]
        post_s = srcm[ix0:min(len(srcm), ix0 + trans_win)]
        pre_rms = float(np.sqrt(np.mean(pre_s * pre_s))) if len(pre_s) else 0.0
        post_rms = float(np.sqrt(np.mean(post_s * post_s))) if len(post_s) else 0.0
        if post_rms > 1e-3 and post_rms > 3.0 * max(pre_rms, 1e-6):
            pov = min(pre_xfade, oy0, ext_l)
            if pov > 0:
                fade = 0.5 - 0.5 * np.cos(np.pi * np.arange(pov) / pov)
                out[oy0 - pov:oy0] = out[oy0 - pov:oy0] * (1.0 - fade) + seg[ext_l - pov:ext_l] * fade
            rem_end = min(clip_len, oy1 + (min(xfade, ext_r) if i < len(rendered) - 1 else 0))
            n = rem_end - oy0
            if n > 0:
                avail = min(n, len(seg) - ext_l)
                if avail > 0:
                    out[oy0:oy0 + avail] = seg[ext_l:ext_l + avail]
            continue
        ov = min(xfade, olen, clip_len - oy0)
        best_lag, best_r = 0, 1.0
        if ov >= 32:
            ref = out[oy0:oy0 + ov]
            ref_e = float(np.dot(ref, ref))
            if ref_e > 1e-12:
                # Only search beyond +-3 ms when the incoming segment has no transient/onset
                # (e.g. a sustained bass or pad); any segment with a hit stays within +-3 ms.
                body = seg[ext_l:min(len(seg), ext_l + olen)].astype(np.float64)
                has_onset = False
                if len(body) >= 512:
                    # 1) Broadband 20 ms RMS jump (covers >1 period down to 50 Hz, catches kicks over saw/square beds)
                    hop20 = max(32, int(round(0.020 * SR)))
                    nf20 = len(body) // hop20
                    if nf20 >= 3:
                        frm20 = np.sqrt(np.mean(body[:nf20 * hop20].reshape(nf20, hop20) ** 2, axis=1))
                        if float(np.max(frm20)) > 1e-3 and float(np.max(frm20)) > 1.5 * float(np.median(frm20)) + 1e-6:
                            has_onset = True
                    # 2) Short-frame (~2.9 ms hop) 1.4-7 kHz spectral flux against segment median (catches clicks over noise/beds)
                    if not has_onset:
                        nfft, hop = 512, 128
                        nfr = (len(body) - nfft) // hop + 1
                        if nfr >= 5:
                            win_sf = np.hanning(nfft)
                            idx_sf = np.arange(nfft)[None, :] + (np.arange(nfr) * hop)[:, None]
                            mag = np.abs(np.fft.rfft(body[idx_sf] * win_sf, axis=1))[:, 16:80]
                            flux = np.sum(np.maximum(0.0, mag[1:] - mag[:-1]), axis=1)
                            med_f = float(np.median(flux))
                            if float(np.max(flux)) > 0.5 and float(np.max(flux)) > 3.5 * med_f + 0.1:
                                has_onset = True
                lag_lim = int(round(0.002 * SR)) if has_onset else max_lag
                lo = -min(lag_lim, ext_l)
                hi = min(lag_lim, len(seg) - (ext_l + ov))
                if hi >= lo:
                    win = seg[ext_l + lo:ext_l + hi + ov].astype(np.float64)
                    corr = np.correlate(win, ref, mode="valid")
                    cs = np.concatenate([[0.0], np.cumsum(win * win)])
                    ce = cs[ov:] - cs[:-ov]
                    denom = np.sqrt(ref_e * np.maximum(ce, 1e-18))
                    scores = np.where(ce > 1e-12, corr / denom, -2.0)
                    s_lo = max(lo, -small_lag) - lo
                    s_hi = min(hi, small_lag) - lo
                    if s_hi >= s_lo and float(np.max(scores[s_lo:s_hi + 1])) >= 0.85:
                        idx = s_lo + int(np.argmax(scores[s_lo:s_hi + 1]))
                    else:
                        idx = int(np.argmax(scores))
                    best_lag = lo + idx
                    best_r = float(np.clip(scores[idx], 0.0, 1.0))
        if ov > 0:
            fade = 0.5 - 0.5 * np.cos(np.pi * np.arange(ov) / ov)
            s_start = ext_l + best_lag
            fo = 1.0 - fade
            # keep the level through the join: equal gain where the two runs match, equal power where they do not
            g = 1.0 / np.sqrt(fo * fo + fade * fade + 2.0 * best_r * fo * fade)
            out[oy0:oy0 + ov] = out[oy0:oy0 + ov] * (fo * g) + seg[s_start:s_start + ov] * (fade * g)
        rem_start = oy0 + ov
        rem_end = min(clip_len, oy1 + (min(xfade, ext_r) if i < len(rendered) - 1 else 0))
        n = rem_end - rem_start
        if n > 0:
            s_rem = ext_l + best_lag + ov
            avail = min(n, len(seg) - s_rem)
            if avail > 0:
                out[rem_start:rem_start + avail] = seg[s_rem:s_rem + avail]
    return out


def _actual_pre_beats(c, spb, s, ls, start_rel, pre_beats):
    """Crossfade pre-roll in beats before `CurrentStart`, bounded by `>= 0` on the timeline and `>= 0` in the file."""
    pre_b = min(max(0.0, float(pre_beats or 0.0)), max(0.0, s))
    if pre_b <= 0.0:
        return 0.0
    if v(c, "./IsWarped") == "true":
        wm = c.find("./WarpMarkers")
        m = sorted((float(w.get("SecTime")), float(w.get("BeatTime"))) for w in (wm if wm is not None else ()))
        if len(m) >= 2:
            if len(m) > 2:
                (s0, b0), (s1, b1) = m[0], m[1]
            else:
                (s0, b0), (s1, b1) = m[0], m[-1]
            slope = (s1 - s0) / (b1 - b0) if b1 != b0 else spb
            if slope > 1e-9:
                if s0 < 0 and m[-1][0] > 0:
                    cb_zero = float(np.interp(0.0, [x for x, _ in m], [b for _, b in m]))
                else:
                    cb_zero = b0 - s0 / slope
                pre_b = min(pre_b, max(0.0, (ls + start_rel) - cb_zero))
            else:
                pre_b = 0.0
    else:
        max_pre_b = max(0.0, ls + start_rel) / spb if spb > 0 else 0.0
        pre_b = min(pre_b, max_pre_b)
    return max(0.0, pre_b)


def clip_audio(c, src, spb, SR, tighten, warn, s, e, ls, le, start_rel, loop_on, pre_beats=0.0, xfade_out=False):
    """One clip as Live plays it (start marker, loops, warp, clip gain, fades), length (e - eff_s) beats, or None."""
    actual_pre = _actual_pre_beats(c, spb, s, ls, start_rel, pre_beats)
    eff_s = s - actual_pre
    span_beats = e - eff_s
    warped = v(c, "./IsWarped") == "true"
    multi = None
    if warped:
        wm = c.find("./WarpMarkers")
        m = sorted((float(w.get("SecTime")), float(w.get("BeatTime"))) for w in (wm if wm is not None else ()))
        if not m:                            # warped with no marker at all (a hand-edited or damaged set): played at the
            m = [(0.0, 0.0)]                 # song's tempo from the file's start, instead of an IndexError for the track
        if len(m) > 2 or (WARP_TIMEMAP[0] and len(m) == 2 and not loop_on and _HAVE_RB[0]):
            multi = m                        # follow every marker (below), not one straight stretch
        (s0, b0), (s1, b1) = m[0], m[-1]
        slope = (s1 - s0) / (b1 - b0) if b1 != b0 else spb
        to_sec = lambda b, s0=s0, b0=b0, slope=slope: s0 + (b - b0) * slope   # clip beats -> source seconds
        per_beat = 1.0                                     # loop/start values are in beats
    else:
        slope = spb
        to_sec = lambda x: x
        per_beat = 1 / spb                                 # unwarped: loop/start values are in seconds
    k = spb / slope                          # how much longer the clip plays than it was recorded
    clip_len = int(span_beats * spb * SR)
    if multi is not None:
        # many warp markers (transient-warped drums, edited takes): every stretch between two markers keeps
        # its own timing. Stretched along the marker map with the pitch kept (Rubber Band, else a phase vocoder per
        # segment); a looped clip is rendered pass by pass and joined at the loop seams
        try:
            from hypnomix.core import dsp
            # read as float32 and made mono BEFORE the sample-rate change: one channel resampled instead of every one,
            # and no float64 copy of the whole multichannel file (the mean and the resample are both linear)
            srcy, fsr = dsp.load(src, dtype=np.float32)
            srcm = srcy.mean(1, dtype=np.float64)
            del srcy
            if fsr != SR:
                from scipy.signal import resample_poly
                g = math.gcd(int(SR), int(fsr))
                srcm = resample_poly(srcm, int(SR) // g, int(fsr) // g)
        except Exception as e_:
            if warn is not None:
                warn.append(f"could not read {Path(src).name} ({type(e_).__name__}): clip left out of the render")
            return None
        ms, mb = np.array([x for x, _ in multi]), np.array([b for _, b in multi])
        eb = np.arange(clip_len) / (spb * SR)                     # beats since the clip started playing
        if actual_pre > 0:
            raw_cb = (ls + start_rel - actual_pre) + eb
            cb = np.where(raw_cb >= le, ls + ((raw_cb - ls) % (le - ls)), raw_cb) if (loop_on and le > ls) else raw_cb
        elif loop_on and le > ls:
            cb = ls + ((start_rel + eb) % (le - ls))
        else:
            cb = ls + start_rel + eb
        lo_slope = (ms[1] - ms[0]) / max(1e-9, mb[1] - mb[0])
        hi_slope = (ms[-1] - ms[-2]) / max(1e-9, mb[-1] - mb[-2])

        def sec_of(cbx, first=False):
            sx = np.interp(cbx, mb, ms)
            sx = np.where(cbx < mb[0], ms[0] + (cbx - mb[0]) * lo_slope, sx)       # Live extends the end segments
            sx = np.where(cbx > mb[-1], ms[-1] + (cbx - mb[-1]) * hi_slope, sx)
            if first and len(sx) and -1e-7 < sx[0] < 0.0:
                sx = np.maximum(0.0, sx)
            return sx

        # more than two markers: always along the markers with the pitch kept (Rubber Band, else a phase vocoder
        # per segment); a plain read at varying speed moves the pitch of every stretch that is not at the
        # recorded speed and is only the last resort (with a warning)
        cname = Path(src).name
        wraps = np.flatnonzero(np.diff(cb) < 0) + 1 if (loop_on and le > ls) else []
        if len(wraps) == 0:
            sec = sec_of(cb, actual_pre > 0)
            seg = _pitch_kept_read(srcm, SR, sec, ms, mb, cb, spb, clip_len, warn, cname)
        else:
            # looped: render each pass between loop jumps along the markers, then join them at the seams
            xf = 256
            bounds = [0] + [int(w) for w in wraps] + [clip_len]
            runs = [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1)]
            memo = {}
            body_n = max([b - a for (a, b) in runs[1:]] + [0])

            def render_run(i):
                a, b = runs[i]
                nxt = i < len(runs) - 1
                n_i = b - a
                if i > 0:
                    if "body" not in memo:              # every later pass starts at the loop start: render it once
                        n_r = body_n + xf
                        cbx = cb[a] + np.arange(n_r) / (spb * SR)
                        memo["body"] = _pitch_kept_read(srcm, SR, sec_of(cbx), ms, mb, cbx, spb, n_r, warn, cname)
                    return (a, memo["body"][:n_i + (xf if nxt else 0)], n_i)
                n_r = n_i + (xf if nxt else 0)
                cbx = cb[a] + np.arange(n_r) / (spb * SR)
                return (a, _pitch_kept_read(srcm, SR, sec_of(cbx, actual_pre > 0), ms, mb, cbx, spb, n_r, warn, cname), n_i)

            seg = _xfade_join([render_run(i) for i in range(len(runs))], clip_len, xf)
    else:
        try:
            a = stretched(src, k, SR)        # pitch-preserving stretch of the whole source
        except Exception as e_:              # a file nothing can decode: leave this clip out, say so
            if warn is not None:
                warn.append(f"could not read {Path(src).name} ({type(e_).__name__}): clip left out of the render")
            return None
    # play it like Live: start at the start marker; a looped clip wraps from loop end back to loop start
    if multi is None:
        if actual_pre > 0:
            need = span_beats * (1.0 if warped else spb)
            pos = (ls + start_rel) - (actual_pre if warped else actual_pre * spb)
        else:
            need = (e - s) * per_beat
            pos = ls + start_rel
    else:
        need = 0.0
        pos = ls + start_rel
    parts = []
    while multi is None and need > 1e-9 and len(parts) < 10000:
        stop = le if (loop_on and le > pos) else pos + need
        take = min(need, stop - pos)
        i0, i1 = int(round(to_sec(pos) * k * SR)), int(round(to_sec(pos + take) * k * SR))
        piece = a[max(0, i0):max(0, i1)]
        if i0 < 0:
            piece = np.concatenate([np.zeros(min(-i0, i1 - i0)), piece])
        parts.append(piece)
        need -= take
        pos = ls if loop_on else pos + take
    if multi is None:
        seg = np.concatenate(parts) if parts else np.zeros(0)
    seg = np.pad(seg, (0, max(0, clip_len - len(seg))))[:clip_len]
    seg = seg * float(v(c, "./SampleVolume") or 1)
    fi = (float(v(c, "./Fades/FadeInLength") or 0) + actual_pre) * spb * SR   # Live stores clip fades in beats
    fo = float(v(c, "./Fades/FadeOutLength") or 0) * spb * SR
    seg = seg[:clip_len].copy()
    if tighten and len(seg) > SR // 10:
        env = np.sqrt(np.maximum(np.convolve(seg ** 2, np.ones(441) / 441, "same"), 0))
        edb = 20 * np.log10(env + 1e-12)
        on = np.flatnonzero(edb > edb.max() - tighten)
        if len(on):
            a0, f0 = max(0, on[0] - int(0.06 * SR)), int(0.04 * SR)
            b0, f1 = min(len(seg), on[-1] + int(0.12 * SR)), int(0.15 * SR)
            m = np.zeros(len(seg))
            m[a0:b0] = 1
            r0 = slice(max(0, a0 - f0), a0); m[r0] = np.linspace(0, 1, r0.stop - r0.start)
            r1 = slice(b0, min(len(seg), b0 + f1)); m[r1] = np.linspace(1, 0, r1.stop - r1.start)
            seg = seg * m
    # Live's default ~3 ms edge fades, unless the clip's fade was set explicitly (an unrolled loop's seams: 0)
    if v(c, "./Fades/IsDefaultFadeIn") != "false" or fi > 0:
        fi = max(fi, 0.003 * SR)
    if v(c, "./Fades/IsDefaultFadeOut") != "false" or fo > 0:
        fo = max(fo, 0.003 * SR)
    if (actual_pre > 0 or xfade_out) and fi + fo > len(seg) and (fi + fo) > 0:
        scale_f = len(seg) / (fi + fo)
        fi, fo = fi * scale_f, fo * scale_f
    kk = min(int(fi), len(seg))
    if kk > 0:
        seg[:kk] *= np.sin(np.linspace(0.0, np.pi / 2.0, kk)) if actual_pre > 0 else np.linspace(0, 1, kk)
    kk = min(int(fo), len(seg))
    if kk > 0:
        seg[len(seg) - kk:] *= np.cos(np.linspace(0.0, np.pi / 2.0, kk)) if xfade_out else np.linspace(1, 0, kk)
    return seg


def render_jobs():
    """How many clips of a track are rendered side by side (HYPNOMIX_RENDER_JOBS; default up to 4 of this
    computer's cores). Rubber Band runs as its own program, so threads overlap its work for real."""
    try:
        n = int(os.environ.get("HYPNOMIX_RENDER_JOBS", "") or 0)
    except ValueError:
        n = 0
    return max(1, n) if n > 0 else max(1, min(4, os.cpu_count() or 1))


def render_track(t, als, spb, N, SR, sources, tighten, warn, cache=None, jobs=None):
    y = np.zeros(N)
    name = v(t, "./Name/EffectiveName")
    clips = [c for c in t.findall(".//ArrangerAutomation/Events/AudioClip") if v(c, "./Disabled") != "true"]
    prev_end = None
    prev_fo_beats = 0.0
    plan = []                    # one entry per clip that has a source: where it goes and how to render it
    for idx, c in enumerate(clips):
        s, e = float(v(c, "./CurrentStart")), float(v(c, "./CurrentEnd"))
        ls, le = float(v(c, "./Loop/LoopStart")), float(v(c, "./Loop/LoopEnd"))
        start_rel = float(v(c, "./Loop/StartRelative") or 0)       # start marker, relative to the loop start
        loop_on = v(c, "./Loop/LoopOn") == "true"
        fo_beats = float(v(c, "./Fades/FadeOutLength") or 0)
        src = clip_source(c, als, sources)
        if not src.exists():
            warn.append(f"{name}: missing file {src.name}")
            prev_end, prev_fo_beats = e, 0.0
            continue
        raw_pre = (
            prev_fo_beats
            if (prev_end is not None and abs(prev_end - s) <= 1e-3 and prev_fo_beats > 0
                and int(v(c, "./Fades/CrossfadeInState") or 0) != 0)
            else 0.0
        )
        actual_pre = _actual_pre_beats(c, spb, s, ls, start_rel, raw_pre)
        xfade_out = False
        if fo_beats > 0 and idx + 1 < len(clips):
            nc = clips[idx + 1]
            ns = float(v(nc, "./CurrentStart"))
            if abs(e - ns) <= 1e-3 and int(v(nc, "./Fades/CrossfadeInState") or 0) != 0:
                nsrc = clip_source(nc, als, sources)
                if nsrc.exists():
                    nls = float(v(nc, "./Loop/LoopStart"))
                    nrel = float(v(nc, "./Loop/StartRelative") or 0)
                    xfade_out = _actual_pre_beats(nc, spb, ns, nls, nrel, fo_beats) > 0
        ck = (
            cache_key(c, src, spb, SR, tighten, e - s, ls, le, start_rel, loop_on,
                      pre_beats=actual_pre, xfade_out=xfade_out)
            if cache_enabled(cache) else None
        )
        plan.append((c, src, s, e, ls, le, start_rel, loop_on, actual_pre, xfade_out, ck))
        prev_end, prev_fo_beats = e, fo_beats

    def one(item):
        c, src, s, e, ls, le, start_rel, loop_on, actual_pre, xfade_out, ck = item
        seg = cache_get(ck)
        if seg is None:
            seg = clip_audio(c, src, spb, SR, tighten, warn, s, e, ls, le, start_rel, loop_on,
                             pre_beats=actual_pre, xfade_out=xfade_out)
            if seg is not None and ck:      # kept as 32-bit float, like the files render writes: a first and a cached run are identical
                seg = seg.astype(np.float32)
                cache_put(ck, seg)
        return seg

    nj = render_jobs() if jobs is None else max(1, int(jobs))
    if nj > 1 and len(plan) > 1:
        # clips are independent of each other: the cached ones come back at once, the rest render side by side
        with concurrent.futures.ThreadPoolExecutor(max_workers=nj) as ex:
            segs = list(ex.map(one, plan))
    else:
        segs = [one(it) for it in plan]
    for item, seg in zip(plan, segs):        # laid down in order, so the sum is the same as one clip after another
        if seg is None:
            continue
        s, actual_pre = item[2], item[8]
        eff_s = s - actual_pre
        i = int(round(eff_s * spb * SR))
        if i < 0:
            seg, i = seg[-i:], 0
        L = min(len(seg), N - i)
        if L > 0:
            y[i:i + L] += seg[:L]
    return y


def main():
    ap = argparse.ArgumentParser(prog="hypnomix render", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("als"); ap.add_argument("--group"); ap.add_argument("--tracks", nargs="*")
    ap.add_argument("--out"); ap.add_argument("--sources"); ap.add_argument("--tighten", type=float, default=0)
    ap.add_argument("--sr", type=int, default=44100)
    ap.add_argument("--no-cache", action="store_true", help="render every clip again (no render cache)")
    a = ap.parse_args()
    r = ET.fromstring(read_gz(a.als))
    tempo = float(v(r, ".//Tempo/Manual"))
    spb = 60 / tempo
    tr = list(r.find(".//Tracks"))
    pick = [t for t in tr if t.tag == "AudioTrack"]
    if a.group:
        gids = [t.get("Id") for t in tr if t.tag == "GroupTrack" and v(t, "./Name/EffectiveName") == a.group]
        if not gids:
            sys.exit(f"no group {a.group!r}; groups: {[v(t, './Name/EffectiveName') for t in tr if t.tag == 'GroupTrack']}")
        pick = [t for t in pick if v(t, "./TrackGroupId") == gids[0]]
    if a.tracks:
        want = {x.lower() for x in a.tracks}
        pick = [t for t in pick if v(t, "./Name/EffectiveName").lower() in want]
    ends = [float(v(c, "./CurrentEnd")) for t in pick for c in t.iter("AudioClip")]
    if not ends:
        sys.exit("no audio clips on the chosen tracks")
    end, strays = song_end(r)
    if strays:
        print("WARNING: clips far past the end of the song are left out of the render (the song ends at bar "
              f"{end / 4 + 1:.0f}): " + "; ".join(strays[:6]), file=sys.stderr)
    N = int((min(max(ends), end if end > 0 else max(ends)) + 8) * spb * a.sr)
    od = out_at(a.out, "render", Path(a.als).stem)
    warn = []
    for t in pick:
        n = v(t, "./Name/EffectiveName")
        y = render_track(t, a.als, spb, N, a.sr, a.sources, a.tighten, warn, cache=False if a.no_cache else None)
        if not np.any(y):
            continue
        safe = re.sub(r'[\\/:*?"<>|]', "-", n)
        sf.write(str(od / f"{safe}.wav"), y.astype(np.float32), a.sr, subtype="FLOAT")
        print(f"{n:<30} peak {20 * np.log10(np.abs(y).max() + 1e-9):6.1f} dBFS")
    for w_ in sorted(set(warn)):
        print("  !", w_, file=sys.stderr)
    if cache_enabled(False if a.no_cache else None):
        cache_trim()
        print(f"render cache: {CACHE_STATS['hits']} clip(s) reused, {CACHE_STATS['writes']} rendered and kept "
              f"({cache_dir()})")
    print(f"→ {od}")


if __name__ == "__main__":
    main()
