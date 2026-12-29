#!/usr/bin/env python3
"""Find the frequency fights between stems: where two parts play at the same time, in the same
band, at similar levels. That is what makes a mix sound crowded or muddy even when every stem
sounds fine soloed.

For each pair it reports the band, how often they collide while both play, and which one should
give way (the less important part, by role), with a concrete cut you can make in EQ Eight.

Usage:
    hypnomix masking STEMS_DIR [--top 12] [--out REPORT.md]
A stem HypnoMix cannot measure (no audio in it, NaN samples, more than five channels) is named on stderr and left out; the
command refuses only when fewer than two usable stems remain. `balance` and `stems` do the same.
A folder that would take more than 400 MB decoded (HYPNOMIX_STEMS_LAZY_MB changes that; 0 = always) is read one stem at
a time, from disk, as each step needs it, so memory does not grow with the number of stems; the answers are the same.

Writing a cut (what `scan --deep` + `fix` do for an approved frequency-fight finding; the person decides each one):
    hypnomix masking SET.als      --apply NEW.als --findings SCAN/findings.json --ids mask-1,mask-3 [--scale 0.6]
    hypnomix masking PROJECT.rpp  --apply NEW.rpp --findings SCAN/findings.json --ids mask-1,mask-3 [--scale 0.6]
    hypnomix masking SONG.ardour  --apply NEW.ardour --findings SCAN/findings.json --ids mask-1,mask-3 [--scale 0.6]
The cut goes on the part that should give way, as a bell band on the DAW's own EQ, in a NEW file: in Live an EQ Eight
(an EQ Eight already on the track when it has a free band, else a new one at the end of the chain, named "Masking
cut (hypnomix)"); in REAPER a ReaEQ (five bands at most, else a second ReaEQ at the end of the chain); in HypnoMix
Studio a free bell band of an ACE EQ already on the track (refused with a by-hand line if none is free). The default is
gentle (2 dB for a fight that happens less than half the time, 3 dB for more) and --scale (or the approval's amount,
`fix --decide mask-1=approve@50`) makes it smaller. Nothing else on the track changes, a band that is automated is
never taken, and a cut that is already there is left alone.
"""
import argparse, itertools, json, os, re, sys
from pathlib import Path

import numpy as np

from hypnomix.core import args as A, dsp
from hypnomix.engineer import roles

# critical-band-ish analysis bands (Hz)
BANDS = [(40, 80), (80, 160), (160, 315), (315, 630), (630, 1250), (1250, 2500), (2500, 5000), (5000, 10000), (10000, 16000)]
BAND_NAMES = ["40–80 Hz (sub/kick)", "80–160 Hz (bass body)", "160–315 Hz (warmth/mud)", "315–630 Hz (boxiness)",
              "630–1.25k (honk)", "1.25–2.5k (presence)", "2.5–5k (bite/intelligibility)", "5–10k (sizzle/sibilance)",
              "10–16k (air)"]


def band_frames(y, sr, hop_s=0.25, n=4096):
    """Energy per band per frame, dB. Shape (frames, bands)."""
    if isinstance(sr, bool) or not isinstance(sr, (int, float)) or not np.isfinite(sr) or sr <= 0:
        return np.empty((0, len(BANDS)), dtype=np.float64)
    arr = np.asarray(y, dtype=np.float64)
    if arr.size == 0:
        m = np.zeros(n, dtype=np.float64)
    else:
        if not np.isfinite(arr).all():
            arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
        if arr.ndim == 1:
            m = arr
        elif arr.ndim == 2:
            m = arr.mean(axis=1) if arr.shape[1] > 0 else np.zeros(n, dtype=np.float64)
        else:
            m = arr.reshape(arr.shape[0], -1).mean(axis=1)
    hop = max(1, int(round(hop_s * sr)))
    if len(m) < n:
        m = np.pad(m, (0, n - len(m)))
    fr = np.lib.stride_tricks.sliding_window_view(m, n)[::hop] * np.hanning(n)
    P = np.abs(np.fft.rfft(fr, axis=1)) ** 2
    f = np.fft.rfftfreq(n, 1 / sr)
    E = np.stack([P[:, (f >= lo) & (f < hi)].sum(axis=1) for lo, hi in BANDS], axis=1)
    return 10 * np.log10(E + 1e-20)


LAZY_MB = 400        # a folder whose stems would take more than this much memory decoded stays on disk between passes


class StemSet:
    """The stems of a folder, read from disk as they are visited and let go of right after, so a folder of 24 five-minute
    stems needs the memory of one stem, not 24 at once (11 GB). Iterating gives (name, audio) exactly as the list
    `load_stems` returns does (the same samples, padded to one length) and can be done again: each pass reads the files
    again. `len()`, `names` and `only(names)` never read audio."""

    def __init__(self, entries, sr, n):
        self.entries, self.sr, self.n = list(entries), sr, n        # entries: [(name, path)]

    @property
    def names(self):
        return [name for name, _ in self.entries]

    def __len__(self):
        return len(self.entries)

    def __iter__(self):
        for name, path in self.entries:
            y, _ = dsp.load(path, self.sr)
            if len(y) < self.n:
                y = np.pad(y, ((0, self.n - len(y)), (0, 0)))
            yield name, y

    def only(self, keep):
        keep = set(keep)
        return StemSet([e for e in self.entries if e[0] in keep], self.sr, self.n)


def names_of(stems):
    """The stems' names, without reading any audio from a StemSet."""
    return stems.names if isinstance(stems, StemSet) else [n for n, _ in stems]


def only(stems, keep):
    """The stems whose names are in `keep`, in the same order (a StemSet stays on disk)."""
    keep = set(keep)
    return stems.only(keep) if isinstance(stems, StemSet) else [(n, y) for n, y in stems if n in keep]


def _decoded_mb(files):
    """About how much memory these files take decoded as float64, or None when one of them is not read by the built-in
    reader (mp3 and the like go through ffmpeg: decoding them again for every pass would cost more than it saves)."""
    import soundfile as sf
    total = 0
    for p in files:
        try:
            i = sf.info(str(p))
        except Exception:
            return None
        total += i.frames * min(i.channels, dsp.MAX_CHANNELS) * 8
    return total / 1e6


def load_stems(folder, sr=None, skipped=None, lazy=False):
    """[(name, audio)] for every file in the folder that has sound, padded to one length, and the sample rate.
    A file that cannot be measured (empty, too many channels, broken samples, unreadable) ends in an AudioReadError,
    unless `skipped` is a list: then it is left out and (file name, reason) is appended to it, so one bad file does not
    stop a scan of the rest. With lazy=True the stems come back as a StemSet when they would take more than LAZY_MB
    decoded (HYPNOMIX_STEMS_LAZY_MB changes that; 0 means always): the same names, samples and order, kept on disk and read one
    at a time. The default is the list."""
    files = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in dsp.AUDIO_EXT and not p.name.startswith("."))
    if lazy:
        try:
            cap = float(os.environ.get("HYPNOMIX_STEMS_LAZY_MB") or LAZY_MB)
        except ValueError:
            cap = LAZY_MB
        mb = _decoded_mb(files)
        lazy = mb is not None and mb >= cap
    stems = []
    stem_count = {}
    for p in files:
        stem_count[p.stem] = stem_count.get(p.stem, 0) + 1
    for p in files:
        # "Kick.wav" beside "Kick.flac": two stems with one name. Everything downstream keys a stem by its name, so the
        # second silently replaced the first (and was mixed alone). Such files keep their extension in the name.
        label = p.stem if stem_count[p.stem] == 1 else p.name
        try:
            y, s = dsp.load(p, sr)
        except dsp.AudioReadError as e:
            if skipped is None:
                raise
            skipped.append((p.name, str(e).split("as audio: ", 1)[-1]))
            continue
        sr = sr or s
        if skipped is not None and (not len(y) or not np.isfinite(y).all()):     # nothing to compare, or it would poison every band
            skipped.append((p.name, "it is empty or has broken samples"))
            continue
        if np.max(np.abs(y)) < 1e-5:
            continue
        if lazy:                                          # kept on disk: only its name, path and length are remembered
            stems.append((label, p, len(y)))
            del y
            continue
        stems.append((label, y))
    if lazy:
        n = max((k for _, _, k in stems), default=0)
        return StemSet([(name, p) for name, p, _ in stems], sr, n), sr
    n = max((len(y) for _, y in stems), default=0)       # no file with sound: an empty list, the caller says so
    for i, (name, y) in enumerate(stems):                # one at a time, and only a shorter stem is copied: the
        if len(y) < n:                                    # others are already the right length (no second copy of
            stems[i] = (name, np.pad(y, ((0, n - len(y)), (0, 0))))     # the whole folder in memory at once)
        del y
    return stems, sr


def load_stems_saying(folder, sr=None, say=True, lazy=False):
    """load_stems for the commands that read a folder (masking, balance): a file that cannot be measured is left out and
    named on stderr, one line each (an empty bounce of a muted track must not block the rest); the caller refuses only
    when too few stems remain."""
    skipped = []
    stems, sr = load_stems(folder, sr, skipped=skipped, lazy=lazy)
    if say:
        for name, why in skipped:
            print(f"skipped {name}: {why}", file=sys.stderr)
    return stems, sr


_RETURN_WORDS = frozenset({"verb", "echo", "wet"})
_RETURN_PREFIXES = ("reverb", "delay", "aux", "return", "send")
_FX_RETURN_COMPANIONS = frozenset({
    "bus", "buss", "channel", "ch", "track", "group", "master",
    "hall", "plate", "room", "chamber", "spring", "shimmer", "tail", "tails", "space", "ambience",
})


def is_return_stem(name):
    """True when a stem name looks like an effect return/bus (reverb, delay, aux, send, wet).

    Returns carry other tracks' signal, so comparing a vocal against its own reverb return
    creates false-positive clashes across every band.
    """
    if not name:
        return False
    tokens = [w for w in re.split(r"[\s_\-.()/\[\]:\\]+", str(name).lower()) if w]
    if not tokens:
        return False
    for w in tokens:
        if w in _RETURN_WORDS or w.startswith(_RETURN_PREFIXES):
            return True
    if any(re.fullmatch(r"fx\d+", w) for w in tokens):
        return True
    if "fx" in tokens:
        if len(tokens) == 1:
            return True
        others = [w for w in tokens if w != "fx"]
        if any(w.isascii() and w.isdigit() for w in others) or any(w in _FX_RETURN_COMPANIONS for w in others):
            return True
    return False


def compute_band_frames(stems, sr, skip_returns=True):
    """Precompute ``{stem_name: band_frames(y, sr)}`` once so ``analyse``, ``buried_parts``,
    and ``sum_deficit_db`` can share STFT/FFT results without redundant passes."""
    out = {}
    for n, y in stems:
        if skip_returns and is_return_stem(n):
            continue
        out[n] = band_frames(y, sr)
    return out


def _resolve_frames(stems, sr, skip_returns=True, frames=None):
    if frames is not None:
        return {n: v for n, v in frames.items() if not (skip_returns and is_return_stem(n))}
    return compute_band_frames(stems, sr, skip_returns=skip_returns)


def analyse(stems, sr, role_of=None, skip_returns=True, frames=None):
    """stems: [(name, y)] already at their mix levels. Returns a list of collisions, worst first."""
    role_of = role_of or {n: r for n, (r, _) in roles.classify_all(stems, sr).items()}
    frames_map = _resolve_frames(stems, sr, skip_returns=skip_returns, frames=frames)
    if len(frames_map) < 2:
        return [], role_of
    k = min(len(v) for v in frames_map.values())
    if k == 0:
        return [], role_of
    frames_map = {n: v[:k] for n, v in frames_map.items()}
    total = 10 * np.log10(sum(10 ** (v / 10) for v in frames_map.values()) + 1e-20)   # mix energy per band/frame
    out = []
    for a, b in itertools.combinations(frames_map, 2):
        A, B = frames_map[a], frames_map[b]
        # "significant": the stem carries a real share of the mix in that band (within 10 dB of the total)
        sigA, sigB = A > total - 10, B > total - 10
        close = np.abs(A - B) < 6
        both = sigA & sigB
        hit = both & close
        ownA = 10 * np.log10((10 ** (A / 10)).sum(axis=0) / (10 ** (A / 10)).sum() + 1e-20)   # band share of each stem
        ownB = 10 * np.log10((10 ** (B / 10)).sum(axis=0) / (10 ** (B / 10)).sum() + 1e-20)
        for j in range(len(BANDS)):
            if ownA[j] < -20 or ownB[j] < -20:              # a part with almost nothing in this band can't be masking in it
                continue
            playing = (A[:, j] > total[:, j] - 25) & (B[:, j] > total[:, j] - 25)
            if playing.sum() < 8:
                continue
            frac = hit[:, j].sum() / playing.sum()
            if frac < 0.25:
                continue
            ra, rb = role_of.get(a, "other"), role_of.get(b, "other")
            pa, pb = roles.preset(ra)["prio"], roles.preset(rb)["prio"]
            low = {"kick", "bass", "drums"}
            if j <= 1 and (ra in low) != (rb in low):   # below 160 Hz the low end always wins
                pa, pb = (1, 0) if ra in low else (0, 1)
            if pa == pb:                                    # tie: the louder part in that band keeps it
                pa, pb = np.median(A[:, j]), np.median(B[:, j])
            keep, give = (a, b) if pa >= pb else (b, a)
            secs = hit[:, j].sum() * 0.25
            out.append(dict(a=a, b=b, band=j, band_name=BAND_NAMES[j], frac=round(float(frac), 2), seconds=round(secs, 1),
                            keep=keep, give=give, center=float(np.sqrt(BANDS[j][0] * BANDS[j][1])),
                            score=float(frac * secs * (1 + 0.15 * (6 - j if j < 6 else 0)))))
    out.sort(key=lambda d: -d["score"])
    return out, role_of


def buried_parts(stems, sr, role_of=None, min_gap_db=6.0, max_gap_db=20.0, skip_returns=True, frames=None):
    """Find bands where a higher-priority stem (e.g. vocal) is buried 6–20 dB under a louder stem.

    Unlike ``analyse()`` (which looks for equal-level clashes within ±6 dB), this catches a lead
    or vocal that is audible enough to play but sits persistently underneath loud guitars or synths.
    """
    role_of = role_of or {n: r for n, (r, _) in roles.classify_all(stems, sr).items()}
    frames_map = _resolve_frames(stems, sr, skip_returns=skip_returns, frames=frames)
    if len(frames_map) < 2:
        return []
    k = min(len(v) for v in frames_map.values())
    if k == 0:
        return []
    frames_map = {n: v[:k] for n, v in frames_map.items()}
    total = 10 * np.log10(sum(10 ** (v / 10) for v in frames_map.values()) + 1e-20)
    out = []
    for a, b in itertools.combinations(frames_map, 2):
        pa, pb = roles.preset(role_of.get(a, "other"))["prio"], roles.preset(role_of.get(b, "other"))["prio"]
        if pa == pb:
            continue
        quiet, loud = (a, b) if pa > pb else (b, a)
        Q, L = frames_map[quiet], frames_map[loud]
        ownQ = 10 * np.log10((10 ** (Q / 10)).sum(axis=0) / (10 ** (Q / 10)).sum() + 1e-20)
        ownL = 10 * np.log10((10 ** (L / 10)).sum(axis=0) / (10 ** (L / 10)).sum() + 1e-20)
        for j in range(len(BANDS)):
            if ownQ[j] < -20 or ownL[j] < -20:
                continue
            gap = L[:, j] - Q[:, j]
            playing = (Q[:, j] > total[:, j] - 30) & (L[:, j] > total[:, j] - 12)
            if playing.sum() < 8:
                continue
            hit = playing & (gap >= float(min_gap_db)) & (gap <= float(max_gap_db))
            frac = float(hit.sum() / playing.sum())
            if frac < 0.25:
                continue
            secs = float(hit.sum() * 0.25)
            med_gap = float(np.median(gap[hit]))
            out.append(dict(
                quiet=quiet, loud=loud, band=j, band_name=BAND_NAMES[j],
                frac=round(frac, 2), seconds=round(secs, 1),
                median_gap_db=round(med_gap, 1),
                center=float(np.sqrt(BANDS[j][0] * BANDS[j][1])),
                score=float(frac * secs * (med_gap / 6.0)),
            ))
    out.sort(key=lambda d: -d["score"])
    return out


def _as_stereo_f64(y, n_samp):
    seg = np.asarray(y[:n_samp], dtype=np.float64)
    if seg.size and not np.isfinite(seg).all():
        seg = np.nan_to_num(seg, nan=0.0, posinf=0.0, neginf=0.0)
    if seg.ndim == 1:
        return np.column_stack([seg, seg])
    if seg.ndim == 2:
        if seg.shape[1] == 0:
            return np.zeros((n_samp, 2), dtype=np.float64)
        if seg.shape[1] == 1:
            return np.repeat(seg, 2, axis=1)
        return seg[:, :2]
    flat = seg.reshape(n_samp, -1)
    if flat.shape[1] == 1:
        return np.repeat(flat, 2, axis=1)
    return flat[:, :2]


def sum_deficit_db(stems, sr, mix=None, threshold_db=-3.0, skip_returns=True, frames=None):
    """Per-band phase-cancellation deficit (dB) between individual stems and their summed mix.

    Compares the linear sum of per-stem band powers against the band power of the actual summed
    signal, then subtracts the active-band median so broadband gain or limiting offsets cancel out.
    Uncorrelated tracks read near 0 dB; bands where two parts cancel (e.g. inverted-polarity kick
    and bass) read sharply negative.
    """
    if isinstance(sr, bool) or not isinstance(sr, (int, float)) or not np.isfinite(sr) or sr <= 0:
        return {"bands": [], "cancelled": [], "median_db": 0.0}
    active = [(n, y) for n, y in stems if not (skip_returns and is_return_stem(n))]
    if len(active) < 2:
        return {"bands": [], "cancelled": [], "median_db": 0.0}
    n_samp = min(len(y) for _, y in active)
    if mix is not None:
        n_samp = min(n_samp, len(mix))
    if n_samp <= 0:
        return {"bands": [], "cancelled": [], "median_db": 0.0}
    stem_power = np.zeros(len(BANDS), dtype=np.float64)
    summed = np.zeros((n_samp, 2), dtype=np.float64) if mix is None else None
    for name, y in active:
        seg = _as_stereo_f64(y, n_samp)
        # Reuse precomputed band_frames when this stem was not truncated to a shorter n_samp
        if frames is not None and name in frames and len(y) == n_samp:
            bf = frames[name]
        else:
            bf = band_frames(seg, sr)
        if bf.size == 0:
            return {"bands": [], "cancelled": [], "median_db": 0.0}
        stem_power += np.mean(10.0 ** (bf / 10.0), axis=0)
        if summed is not None:
            summed += seg
    mix_arr = _as_stereo_f64(mix, n_samp) if mix is not None else summed
    mix_bf = band_frames(mix_arr, sr)
    if mix_bf.size == 0:
        return {"bands": [], "cancelled": [], "median_db": 0.0}
    mix_power = np.mean(10.0 ** (mix_bf / 10.0), axis=0)

    raw = 10.0 * np.log10((mix_power + 1e-20) / (stem_power + 1e-20))
    live = stem_power > 1e-9
    median_db = float(np.median(raw[live])) if np.any(live) else 0.0
    deficit = [round(float(raw[j] - median_db), 2) if live[j] else 0.0 for j in range(len(BANDS))]
    bands = [
        dict(band=j, band_name=BAND_NAMES[j], center=round(float(np.sqrt(BANDS[j][0] * BANDS[j][1])), 1),
             deficit_db=deficit[j])
        for j in range(len(BANDS))
    ]
    cancelled = [b for b in bands if b["deficit_db"] <= float(threshold_db)]
    return {"bands": bands, "cancelled": cancelled, "median_db": round(median_db, 2)}


def cut_of(c):
    """(dB, Q) of the gentle default cut for one fight: 2 dB when they collide under half the time, else 3 dB."""
    return (2.0 if c["frac"] < 0.5 else 3.0), (1.4 if c["band"] >= 2 else 1.0)


def proposal(c):
    """The cut as numbers a writer can use (kept in the finding as `eq`)."""
    cut, q = cut_of(c)
    return dict(freq=round(c["center"], 1), gain_db=-cut, q=q, band=c["band"], band_name=c["band_name"], keep=c["keep"])


def advice(c):
    lo, hi = BANDS[c["band"]]
    cut, q = cut_of(c)
    if c["band"] <= 1:
        extra = "or sidechain-duck it 2–4 dB from the other (classic kick ↔ bass fix)"
    elif c["band"] in (5, 6):
        extra = "or use a dynamic EQ band keyed from the other, so the cut only happens when both play"
    else:
        extra = "or pan them apart if both are mono"
    return (f"cut **{c['give']}** {cut:.0f} dB at {c['center']:.0f} Hz (bell, Q {q}) so **{c['keep']}** owns "
            f"{lo}–{hi} Hz; {extra}")


def report(collisions, role_of, top=12, buried=None, deficit=None):
    lines = ["# Masking report", "", "Stems and the role each was given (name first, then sound):", ""]
    lines += [f"- {n}: {r}" for n, r in role_of.items()]
    lines += ["", f"## Top {min(top, len(collisions))} frequency fights", "",
              "| # | stems | band | collide while both play | fix |", "|---|---|---|---|---|"]
    for i, c in enumerate(collisions[:top], 1):
        lines.append(f"| {i} | {c['a']} ↔ {c['b']} | {c['band_name']} | {int(100 * c['frac'])}% ({c['seconds']} s) | {advice(c)} |")
    if not collisions:
        lines.append("| – | no significant collisions | | | |")
    if buried:
        lines += ["", f"## Buried leads / parts ({len(buried)})", "",
                  "| # | buried part | under | band | gap | buried while playing | fix |",
                  "|---|---|---|---|---|---|---|"]
        for i, b in enumerate(buried[:top], 1):
            lines.append(
                f"| {i} | {b['quiet']} | {b['loud']} | {b['band_name']} | {b['median_gap_db']:.1f} dB | "
                f"{int(100 * b['frac'])}% ({b['seconds']} s) | cut **{b['loud']}** 2–3 dB at {b['center']:.0f} Hz or lift **{b['quiet']}** |"
            )
    cancelled = (deficit or {}).get("cancelled") or []
    if cancelled:
        lines += ["", f"## Sum-deficit phase cancellation ({len(cancelled)} band(s))", "",
                  "| band | deficit vs mix median | check |", "|---|---|---|"]
        for b in cancelled:
            lines.append(
                f"| {b['band_name']} | {b['deficit_db']:+.1f} dB | check polarity and phase alignment between parts sharing {b['band_name']} |"
            )
    lines += ["", "Read it like an engineer: fix the top two or three, then listen again. Small cuts (2–3 dB) on the "
              "less important part usually beat boosting the important one."]
    return "\n".join(lines) + "\n"


def chosen_cuts(findings_path, ids):
    """[finding] for the masking findings named in ids, in that order. Raises SystemExit on a wrong id."""
    try:
        data = json.loads(Path(findings_path).read_text(encoding="utf-8-sig", errors="replace"))
        by = {f["id"]: f for f in data["findings"] if isinstance(f, dict) and "id" in f}
    except OSError as e:
        sys.exit(f"can't read {findings_path}: {(e.strerror or str(e)).lower()}")
    except (ValueError, LookupError, TypeError):
        sys.exit(f"{findings_path} is not a findings file (it is cut short or not from `hypnomix masking --json`)")
    out = []
    for i in ids:
        f = by.get(i)
        if f is None or f.get("tool") != "masking" or not f.get("eq"):
            sys.exit(f"{i} is not a masking finding with a cut in {findings_path}")
        out.append(f)
    return out


def write_set(src, out, items, scale=1.0, template=None):
    """Cuts into a new Live set. Returns (lines, skipped [(finding, why)], done ids)."""
    from hypnomix.engineer import eqband
    from hypnomix.session import automation as aa
    tree = aa.load(src)
    root = tree.getroot()
    lines, skipped, done = [], [], []
    for f in items:
        e = f["eq"]
        msg, why = eqband.apply_cut(root, f["track"], e["freq"], e["gain_db"] * scale, e["q"], template)
        if msg:
            lines.append(f"- {f['id']}: {msg}")
            done.append(f["id"])
        else:
            skipped.append((f, why))
    if done:
        aa.save(tree, src, out)
    return lines, skipped, done


def write_project(src, out, items, scale=1.0):
    """Cuts into a new REAPER project. Returns (lines, skipped, done ids)."""
    from hypnomix import project as PJ
    from hypnomix.project import rpp_edit as E
    p = PJ.load(src)
    lines, skipped, done = [], [], []
    for f in items:
        e = f["eq"]
        tr = next((t for t in p.tracks if t.name == f["track"]), None) or \
            next((t for t in p.tracks if t.safe_name == f["track"]), None)
        if tr is None or tr.kind != "audio":
            skipped.append((f, f"no audio track called '{f['track']}' in this project"))
            continue
        msg, why = E.add_reaeq_cut(tr, e["freq"], e["gain_db"] * scale, e["q"])
        if msg:
            lines.append(f"- {f['id']}: {msg}")
            done.append(f["id"])
        else:
            skipped.append((f, why))
    if done:
        E.save(p, out)
        errs = E.check(src, out)
        if errs:
            from hypnomix.project import rpp
            bad = rpp.free_name(Path(out).with_name(Path(out).stem + " (BROKEN, do not open).rpp"))
            Path(out).rename(bad)
            sys.exit("the written project failed its structure check (renamed " + bad.name + "): " + "; ".join(errs))
    return lines, skipped, done


def write_ardour(src, out, items, scale=1.0):
    """Cuts into a new HypnoDAW snapshot (.ardour). Returns (lines, skipped, done ids)."""
    from hypnomix import project as PJ
    from hypnomix.project import ardour_edit as E
    p = PJ.load(src)
    lines, skipped, done = [], [], []
    for f in items:
        e = f["eq"]
        tr = next((t for t in p.tracks if t.name == f["track"]), None) or \
            next((t for t in p.tracks if t.safe_name == f["track"]), None)
        if tr is None or tr.kind != "audio":
            skipped.append((f, f"no audio track called '{f['track']}' in this session"))
            continue
        msg, why = E.add_ace_eq_cut(tr, e["freq"], e["gain_db"] * scale, e["q"])
        if msg:
            lines.append(f"- {f['id']}: {msg}")
            done.append(f["id"])
        else:
            skipped.append((f, why))
    if done:
        E.save(p, out)
        errs = E.check(src, out)
        if errs:
            from hypnomix.project import rpp
            bad = rpp.free_name(Path(out).with_name(Path(out).stem + " (BROKEN, do not open).ardour"))     # never over an earlier one
            Path(out).rename(bad)
            sys.exit("the written session failed its structure check (renamed " + bad.name + "): " + "; ".join(errs))
    return lines, skipped, done


def main():
    ap = argparse.ArgumentParser(prog="hypnomix masking", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    from hypnomix.session import liveversion as LV; LV.add_force_flag(ap)
    ap.add_argument("folder", help="a folder of stems, or (with --apply) the set / project to write the cuts into")
    ap.add_argument("--top", type=A.whole(1), default=12); ap.add_argument("--out")
    ap.add_argument("--apply", metavar="NEW", help="write the cuts into NEW (a new .als, .rpp or .ardour next to the source)")
    ap.add_argument("--findings", help="with --apply: the scan's findings.json")
    ap.add_argument("--ids", default="", help="with --apply: which masking findings to write, e.g. mask-1,mask-3")
    ap.add_argument("--scale", type=float, default=1.0, help="with --apply: the share of each cut to write (default 1)")
    a = ap.parse_args()
    from hypnomix.core.paths import check_out
    check_out(a.apply or a.out)                       # an unwritable place ends here, not after the analysis
    if a.apply:
        src, out = Path(a.folder), Path(a.apply)
        ids = [x.strip() for x in a.ids.split(",") if x.strip()]
        if not a.findings or not ids:
            sys.exit("--apply needs --findings SCAN/findings.json and --ids mask-1,... (nothing is written by default)")
        if out.resolve() == src.resolve():
            sys.exit("refusing to overwrite the source: give a new file name")
        if out.exists():
            sys.exit(f"{out.name} already exists: choose a new name (nothing is ever overwritten)")
        if out.suffix.lower() != src.suffix.lower():
            sys.exit(f"write a {src.suffix} file next to the source")
        if src.suffix.lower() == ".ardour" and out.resolve().parent != src.resolve().parent:
            sys.exit("a HypnoDAW snapshot goes next to the session, in the same session folder "
                     "(that is where it finds the session's audio)")
        if not 0 < a.scale <= 1.0:
            sys.exit("--scale is a share of the cut from above 0 up to 1")
        items = chosen_cuts(a.findings, ids)
        suf = src.suffix.lower()
        run = write_project if suf == ".rpp" else write_ardour if suf == ".ardour" else write_set
        lines, skipped, done = run(src, out, items, a.scale)
        print("\n".join(lines))
        for f, why in skipped:
            print(f"- {f['id']}: not written: {why}")
        print(f"wrote {out}: {len(done)} cut(s)" if done else "nothing was written")
        sys.exit(0 if done or all(why.startswith('already there') for _, why in skipped) else 1)
    if not Path(a.folder).is_dir():
        sys.exit(f"{a.folder}: masking reads a folder of stems; "
                 + ("it does not exist (check the spelling)" if not Path(a.folder).exists()
                    else "to write cuts into a set or project use --apply, or run scan on it first"))
    stems, sr = load_stems_saying(a.folder, lazy=True)
    if len(stems) < 2:
        sys.exit("need at least two non-silent stems")
    frames = compute_band_frames(stems, sr)
    col, role_of = analyse(stems, sr, frames=frames)
    buried = buried_parts(stems, sr, role_of=role_of, frames=frames)
    deficit = sum_deficit_db(stems, sr, frames=frames)
    text = report(col, role_of, a.top, buried=buried, deficit=deficit)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
