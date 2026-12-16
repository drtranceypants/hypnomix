#!/usr/bin/env python3
"""Song-part detection (Intro / Verse / Chorus / Bridge / Outro) and tune/timing window scoring.

Used by `hypnomix.session.loopset` (both stems mode and takes mode, audio and MIDI) so Session
scenes are labeled by musical section (e.g. `Chorus 1 · 4b`), ordered by song part then rank, and
ranked with pitch-accuracy and groove-consistency scores alongside seam and section quality.
"""
import math
import re

import numpy as np

PART_NAMES = ("Intro", "Verse", "Chorus", "Bridge", "Outro")
PART_ORDER = {p: i for i, p in enumerate(PART_NAMES)}

SR_FEAT = 22050
HOP_ONSET = 128
NFFT_PITCH = 8192
HOP_PITCH = 1024


def scene_name(part, index, bars, variant=None):
    """Format a Session scene name like `Chorus 1 · 4b` (no accidental BPM/meter text)."""
    clean_part = re.sub(r"\bbpm\b", "", str(part or "Verse"), flags=re.I).strip() or "Verse"
    clean_part = re.sub(r"\b\d{1,2}\s*/\s*(?:1|2|4|8|16|32)\b", "", clean_part).strip() or "Verse"
    head = f"{clean_part} {int(index)}"
    if variant:
        clean_var = re.sub(r"\bbpm\b", "", str(variant), flags=re.I).strip()
        if clean_var:
            head += f" {clean_var}"
    return f"{head} · {int(bars)}b"


# ---------------------------------------------------------------- bar features (audio & MIDI)
def _norm_vec(v):
    v = np.asarray(v, dtype=np.float64)
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else np.zeros_like(v)


def _positive(x):
    """`x` as a float when it is a finite number above zero, else None (a tempo of 0, a NaN bar length, a sample rate
    that was never read: nothing to divide by, so the caller answers "nothing found" instead of crashing)."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v > 0 else None


def _finite_audio(m):
    """`m` with NaN and infinite samples (a damaged float file) set to silence; unchanged, and not copied, when clean."""
    if m.size and not np.isfinite(m).all():
        return np.nan_to_num(m, nan=0.0, posinf=0.0, neginf=0.0)
    return m


def _resample_feat(mono, sr):
    """Mono float32 resample to SR_FEAT for bar features, onsets, and pitch frames (no-op when already SR_FEAT)."""
    m = np.asarray(mono, dtype=np.float32)
    if m.ndim > 1:
        m = m.mean(axis=1)
    sr_i = int(sr)
    if sr_i == SR_FEAT or len(m) == 0:
        return m
    import librosa
    return librosa.resample(m, orig_sr=sr_i, target_sr=SR_FEAT)


def _bar_chroma_fft(seg, sr):
    if len(seg) < 64:
        return np.zeros(12, dtype=np.float64)
    n = min(len(seg), 1 << 17)
    S = np.abs(np.fft.rfft(seg[:n] * np.hanning(n))) ** 2
    f = np.fft.rfftfreq(n, 1.0 / sr)
    ok = (f >= 55.0) & (f <= 5000.0)
    if not ok.any():
        return np.zeros(12, dtype=np.float64)
    pc = np.round(12.0 * np.log2(f[ok] / 440.0)).astype(int) % 12
    return np.bincount(pc, weights=S[ok], minlength=12).astype(np.float64)


def _bar_timbre_fft(seg, sr):
    """12 log-spaced spectral shape bands (mean-centred) as a fast fallback when librosa MFCC fails."""
    if len(seg) < 64:
        return np.zeros(12, dtype=np.float64)
    n = min(len(seg), 1 << 16)
    S = np.abs(np.fft.rfft(seg[:n] * np.hanning(n)))
    f = np.fft.rfftfreq(n, 1.0 / sr)
    edges = np.geomspace(60.0, min(10000.0, sr / 2.0 - 1.0), 13)
    v = np.array([
        float(S[(f >= a) & (f < b)].mean()) if ((f >= a) & (f < b)).any() else 0.0
        for a, b in zip(edges[:-1], edges[1:])
    ], dtype=np.float64)
    v = 20.0 * np.log10(v + 1e-7)
    return v - v.mean()


def bar_features_audio(mono, sr, bpm, downbeat, bpb, nbars=None):
    """Compute per-bar chroma + MFCC combined feature matrix `F` (nbars, 24), `energies_db`, and
    bar self-similarity matrix `S` (nbars, nbars)."""
    empty = (np.zeros((0, 24), dtype=np.float64), np.zeros(0, dtype=np.float64), np.zeros((0, 0), dtype=np.float64))
    m = np.asarray(mono, dtype=np.float32)
    if m.ndim > 1:
        m = m.mean(axis=1)
    bpm_f, bpb_f, sr_f = _positive(bpm), _positive(bpb), _positive(sr)
    try:
        downbeat = float(downbeat)
    except (TypeError, ValueError):
        downbeat = float("nan")
    if bpm_f is None or bpb_f is None or sr_f is None or not math.isfinite(downbeat):
        return empty                                       # no tempo, no bar length or no sample rate: no bars to measure
    m = _finite_audio(m)
    bar_s = 60.0 / bpm_f * bpb_f
    if nbars is None:
        nbars = max(0, int((len(m) / sr_f - downbeat) // bar_s))
    if nbars <= 0:
        return empty

    # Resample once to SR_FEAT for fast chroma + MFCC computation (sharing one STFT)
    try:
        import librosa
        y = _resample_feat(m, sr)
        hop = 512
        n_fft = 2048
        if len(y) >= n_fft:
            S_pow = np.abs(librosa.stft(y, n_fft=n_fft, hop_length=hop)) ** 2
            C_all = librosa.feature.chroma_stft(S=S_pow, sr=SR_FEAT, n_fft=n_fft, hop_length=hop)
            mel_S = librosa.feature.melspectrogram(S=S_pow, sr=SR_FEAT, n_fft=n_fft, hop_length=hop)
            M_all = librosa.feature.mfcc(S=librosa.power_to_db(mel_S), n_mfcc=13)[1:]  # c1..c12
            fps = SR_FEAT / float(hop)
        else:
            C_all = M_all = None
            fps = 0.0
    except Exception:
        C_all = M_all = None
        fps = 0.0

    feats = []
    energies = []
    for i in range(nbars):
        t0 = float(downbeat) + i * bar_s
        t1 = t0 + bar_s
        s0 = max(0, int(round(t0 * sr)))
        s1 = max(s0, min(len(m), int(round(t1 * sr))))    # a bar before the audio starts is empty (a negative end would
        seg = m[s0:s1]                                    # count from the END of the song and take nearly all of it)
        r = float(np.sqrt(np.mean(np.square(seg, dtype=np.float64)))) if len(seg) else 0.0
        energies.append(20.0 * math.log10(r + 1e-6))

        if C_all is not None and C_all.shape[1] > 0:
            f0 = max(0, min(C_all.shape[1] - 1, int(round(t0 * fps))))
            f1 = max(f0 + 1, min(C_all.shape[1], int(round(t1 * fps))))
            ch = C_all[:, f0:f1].mean(axis=1)
            mf = M_all[:, f0:f1].mean(axis=1)
        else:
            ch = _bar_chroma_fft(seg, sr)
            mf = _bar_timbre_fft(seg, sr)

        ch_n = _norm_vec(ch)
        mf_n = _norm_vec(mf)
        vec = _norm_vec(np.concatenate([0.65 * ch_n, 0.35 * mf_n]))
        feats.append(vec)

    F = np.stack(feats, axis=0)
    E = np.asarray(energies, dtype=np.float64)
    S = F @ F.T
    return F, E, S


def bar_features_midi(notes, bpb, nbars, start_beat=0.0):
    """Compute per-bar pitch-class + register/density feature matrix `F` (nbars, 16), `energies_db`,
    and self-similarity matrix `S` from MIDI notes `(pitch, beat, dur, vel)`."""
    if nbars <= 0:
        return np.zeros((0, 16), dtype=np.float64), np.zeros(0, dtype=np.float64), np.zeros((0, 0), dtype=np.float64)
    feats = []
    energies = []
    # The notes as columns, read once: each bar then picks its notes with one comparison over the whole column, instead
    # of a Python loop over every note for every bar (minutes on a long MIDI take). np.bincount adds the weights in note
    # order, so every sum is the one the loop made.
    rows = [tuple(n[:4]) for n in notes]
    cols = np.asarray(rows, dtype=np.float64).reshape(len(rows), 4) if rows else np.zeros((0, 4), dtype=np.float64)
    P, S, D, V = cols[:, 0], cols[:, 1], cols[:, 2], cols[:, 3]
    ends = S + D
    held = S + np.maximum(D, 0.05)
    weight_v = np.maximum(V, 1.0) / 127.0
    with np.errstate(invalid="ignore"):
        pc = np.nan_to_num(P, nan=0.0, posinf=0.0, neginf=0.0).astype(np.int64) % 12
    ri_all = np.where(P < 48, 0, np.where(P < 60, 1, np.where(P < 72, 2, 3)))
    one = np.zeros(len(rows), dtype=np.int64)
    for i in range(nbars):
        b0 = float(start_beat) + i * float(bpb)
        b1 = b0 + float(bpb)
        sel = ~((ends <= b0 + 1e-9) | (S >= b1 - 1e-9))
        if sel.any():
            s_in = S[sel]
            ov = np.minimum(b1, held[sel]) - np.maximum(b0, s_in)
            w = np.maximum(ov, 0.05) * weight_v[sel]
            ch = np.bincount(pc[sel], weights=w, minlength=12).astype(np.float64)
            reg = np.bincount(ri_all[sel], weights=w, minlength=4).astype(np.float64)
            energy = float(np.bincount(one[: len(w)], weights=w, minlength=1)[0])
        else:
            ch = np.zeros(12, dtype=np.float64)
            reg = np.zeros(4, dtype=np.float64)
            energy = 0.0
        if not math.isfinite(energy) or energy < 0:
            energy = 0.0                                  # a note with a NaN time or velocity adds nothing
        energies.append(20.0 * math.log10(energy / max(float(bpb), 1.0) + 1e-4))
        vec = _norm_vec(np.concatenate([0.75 * _norm_vec(ch), 0.25 * _norm_vec(reg)]))
        feats.append(vec)
    F = np.stack(feats, axis=0)
    E = np.asarray(energies, dtype=np.float64)
    S = F @ F.T
    return F, E, S


# ---------------------------------------------------------------- clustering & part labeling
def _strict_period(seq, min_repeats=3):
    """Smallest period p >= 2 with >=2 distinct clusters where `seq` is strictly periodic with
    at least `min_repeats` full cycles; else None."""
    n = len(seq)
    for p in range(2, n // min_repeats + 1):
        if len(set(seq[:p])) < 2:
            continue
        if all(seq[i] == seq[i % p] for i in range(n)):
            return p
    return None


def label_bars(F, energies_db, block_bars=None):
    """Segment `nbars` into contiguous sections from bar features `F` and `energies_db`, and label
    each section Intro / Verse / Chorus / Bridge / Outro from repetition + energy.

    Rules:
    - Bars are grouped into phrase blocks (4 bars for >=16-bar material, else 2 bars, else 1).
    - Blocks are clustered by cosine self-similarity (>=0.78) and energy closeness (<=4.5 dB).
    - Strictly periodic looped sequences (e.g. ABABAB... with >=3 repeats) regroup with block = period
      and are treated as a single section instead of alternating Chorus/Verse.
    - Adjacent blocks of the same cluster collapse into contiguous section occurrences.
    - Most repeated high-energy cluster -> Chorus; repeated lower-energy cluster(s) -> Verse;
      one-off section between choruses (or after the first chorus inside the song) -> Bridge;
      quiet/short one-off opening block -> Intro; quiet/short one-off closing block -> Outro.
    """
    nbars = len(F)
    if nbars == 0:
        return {"bars": [], "sections": [], "energies_db": []}

    E = np.asarray(energies_db, dtype=np.float64)
    if block_bars is None:
        blk = 4 if nbars >= 16 else (2 if nbars >= 6 else 1)
    else:
        blk = max(1, int(block_bars))

    # Partition into phrase blocks
    spans = []
    i = 0
    while i < nbars:
        j = min(nbars, i + blk)
        if spans and (j - i) < max(1, blk // 2):
            spans[-1] = (spans[-1][0], j)
        else:
            spans.append((i, j))
        i = j

    # Block centroids + mean energy
    b_vecs = [_norm_vec(F[a:b].mean(axis=0)) for a, b in spans]
    b_eng = [float(E[a:b].mean()) for a, b in spans]

    # Greedy centroid clustering using self-similarity + energy proximity
    clusters_v = []
    clusters_e = []
    clusters_n = []
    assign = []
    for bv, be in zip(b_vecs, b_eng):
        best_k, best_sim = None, -1.0
        for k, (cv, ce) in enumerate(zip(clusters_v, clusters_e)):
            sim = float(bv @ _norm_vec(cv))
            if sim >= 0.78 and abs(be - ce) <= 4.5 and sim > best_sim:
                best_k, best_sim = k, sim
        if best_k is None:
            best_k = len(clusters_v)
            clusters_v.append(bv.copy())
            clusters_e.append(be)
            clusters_n.append(1)
        else:
            n = clusters_n[best_k]
            clusters_v[best_k] = clusters_v[best_k] + bv
            clusters_e[best_k] = (clusters_e[best_k] * n + be) / (n + 1)
            clusters_n[best_k] = n + 1
        assign.append(best_k)

    # Strictly periodic looped material (e.g. ABABAB... with >=3 repeats) is one repeating phrase,
    # not alternating Chorus/Verse sections: regroup with block = period and treat as one section.
    if block_bars is None and _strict_period(assign, min_repeats=3) is not None:
        spans = [(0, nbars)]
        assign = [0]

    # Collapse adjacent blocks with the same cluster into contiguous sections
    secs = []
    for (a, b), cid in zip(spans, assign):
        if secs and secs[-1]["cluster"] == cid:
            secs[-1]["end0"] = b
        else:
            secs.append({"start0": a, "end0": b, "cluster": cid})

    for s in secs:
        a, b = s["start0"], s["end0"]
        s["start_bar"] = a + 1
        s["end_bar"] = b
        s["bars"] = b - a
        s["energy_db"] = round(float(E[a:b].mean()), 2)

    # Cluster statistics across contiguous occurrences
    occ = {}
    c_eng_list = {}
    for s in secs:
        cid = s["cluster"]
        occ[cid] = occ.get(cid, 0) + 1
        c_eng_list.setdefault(cid, []).append(s["energy_db"])
    c_eng = {cid: float(np.mean(vs)) for cid, vs in c_eng_list.items()}

    M = len(secs)
    repeated = [cid for cid, cnt in occ.items() if cnt >= 2]
    chorus_cid = None

    if M == 1:
        secs[0]["part"] = "Verse"
    else:
        if repeated:
            max_occ = max(occ[cid] for cid in repeated)
            min_e = min(c_eng[cid] for cid in repeated)
            max_e = max(c_eng[cid] for cid in repeated)
            denom = max(3.0, max_e - min_e)
            chorus_cid = max(
                repeated,
                key=lambda cid: ((c_eng[cid] - min_e) / denom) + 0.6 * (occ[cid] / max_occ),
            )
            chorus_e = c_eng[chorus_cid]
        else:
            # No repeated cluster: pick highest-energy interior section (or overall loudest) as Chorus
            interior = [idx for idx in range(1, M - 1)] if M >= 3 else list(range(M))
            best_idx = max(interior, key=lambda idx: secs[idx]["energy_db"])
            chorus_cid = secs[best_idx]["cluster"]
            chorus_e = secs[best_idx]["energy_db"]

        chorus_idxs = [idx for idx, s in enumerate(secs) if s["cluster"] == chorus_cid]
        cid_idxs = {}
        for idx, s in enumerate(secs):
            cid_idxs.setdefault(s["cluster"], []).append(idx)

        for idx, s in enumerate(secs):
            cid = s["cluster"]
            is_first = idx == 0
            is_last = idx == M - 1
            # A cluster that ONLY appears at the song's opening and/or closing edges is an Intro/Outro bookend
            is_bookend = cid != chorus_cid and set(cid_idxs[cid]).issubset({0, M - 1})
            if cid == chorus_cid:
                s["part"] = "Chorus"
            elif is_bookend and is_first and (s["energy_db"] <= chorus_e - 1.0 or s["bars"] <= max(blk * 2, 8)):
                s["part"] = "Intro"
            elif is_bookend and is_last and (s["energy_db"] <= chorus_e - 1.0 or s["bars"] <= max(blk * 2, 8)):
                s["part"] = "Outro"
            elif occ[cid] >= 2:
                s["part"] = "Verse"
            else:
                # One-off interior section: Bridge if between/after choruses, else Verse
                between_choruses = (
                    len(chorus_idxs) >= 2 and chorus_idxs[0] < idx < chorus_idxs[-1]
                )
                after_chorus_interior = (
                    len(chorus_idxs) >= 1 and idx > chorus_idxs[0] and not is_last
                )
                if between_choruses or after_chorus_interior:
                    s["part"] = "Bridge"
                else:
                    s["part"] = "Verse"

    bar_labels = ["Verse"] * nbars
    out_secs = []
    for s in secs:
        for bi in range(s["start0"], s["end0"]):
            bar_labels[bi] = s["part"]
        out_secs.append({
            "part": s["part"],
            "start_bar": s["start_bar"],
            "end_bar": s["end_bar"],
            "bars": s["bars"],
            "energy_db": s["energy_db"],
            "cluster": s["cluster"],
        })

    return {
        "bars": bar_labels,
        "sections": out_secs,
        "energies_db": [round(float(x), 2) for x in E],
    }


def detect_audio(mono, sr, bpm, downbeat, bpb, nbars=None, block_bars=None):
    """Detect song parts per bar from mono (or multi-channel) audio."""
    F, E, _ = bar_features_audio(mono, sr, bpm, downbeat, bpb, nbars=nbars)
    return label_bars(F, E, block_bars=block_bars)


def detect_midi(notes, bpb, nbars, start_beat=0.0, block_bars=None):
    """Detect song parts per bar from MIDI notes `(pitch, beat, dur, vel)`."""
    F, E, _ = bar_features_midi(notes, bpb, nbars, start_beat=start_beat)
    return label_bars(F, E, block_bars=block_bars)


def window_part(bar_labels, start_bar_0idx, length_bars):
    """Majority part label for the window `[start_bar_0idx, start_bar_0idx + length_bars)`."""
    if not bar_labels:
        return "Verse"
    a = max(0, min(len(bar_labels) - 1, int(start_bar_0idx)))
    b = max(a + 1, min(len(bar_labels), a + int(length_bars)))
    sub = bar_labels[a:b]
    counts = {}
    for p in sub:
        counts[p] = counts.get(p, 0) + 1
    # Tie-break toward the starting bar's part
    return max(counts, key=lambda p: (counts[p], p == sub[0]))


# ---------------------------------------------------------------- groove timing & pitch-tune scoring
_ONSET_WIN = None
_ONSET_MEL = None


def _fast_onset_strength(y):
    """Chunked float32 STFT + mel onset_strength matching librosa.onset.onset_strength(sr=SR_FEAT, hop_length=HOP_ONSET)."""
    global _ONSET_WIN, _ONSET_MEL
    import librosa
    from scipy import fft as sp_fft
    n_fft = 2048
    if _ONSET_WIN is None or _ONSET_MEL is None:
        _ONSET_WIN = np.hanning(n_fft + 1)[:n_fft].astype(np.float32)
        _ONSET_MEL = librosa.filters.mel(sr=SR_FEAT, n_fft=n_fft, n_mels=128, dtype=np.float32)
    pad = n_fft // 2
    yp = np.pad(np.asarray(y, dtype=np.float32), pad, mode="constant")
    frames = np.lib.stride_tricks.sliding_window_view(yp, n_fft)[::HOP_ONSET]
    chunks = []
    for i in range(0, len(frames), 2048):
        S = np.abs(sp_fft.rfft(frames[i:i + 2048] * _ONSET_WIN, axis=1))
        chunks.append(_ONSET_MEL @ (S * S).T)
    M = np.hstack(chunks) if chunks else np.zeros((128, 0), dtype=np.float32)
    return librosa.onset.onset_strength(
        S=librosa.power_to_db(M, ref=np.max), sr=SR_FEAT, hop_length=HOP_ONSET
    )


def audio_onsets_beats(mono, sr, downbeat, spb):
    """Detect onset beat positions (relative to `downbeat`) from mono audio."""
    m = np.asarray(mono, dtype=np.float32)
    if m.ndim > 1:
        m = (m[:, 0] + m[:, 1]) * np.float32(0.5) if m.shape[1] == 2 else m.mean(axis=1)
    spb_f = _positive(spb)
    if spb_f is None or _positive(sr) is None:
        return np.zeros(0, dtype=np.float64)                # no tempo: there are no beat positions to give
    m = _finite_audio(m)
    if len(m) < 256 or float(np.sqrt(np.dot(m, m) / len(m))) < 1e-4:
        return np.zeros(0, dtype=np.float64)
    try:
        import librosa
        y = _resample_feat(m, sr)
        if len(y) >= 16384:
            env = _fast_onset_strength(y)
        else:
            env = librosa.onset.onset_strength(y=y, sr=SR_FEAT, hop_length=HOP_ONSET)
        if not len(env) or float(env.max()) <= 1e-6:
            return np.zeros(0, dtype=np.float64)
        frames = librosa.onset.onset_detect(
            onset_envelope=env, sr=SR_FEAT, hop_length=HOP_ONSET, backtrack=True, units="frames"
        )
        secs = frames * (HOP_ONSET / float(SR_FEAT))
    except Exception:
        return np.zeros(0, dtype=np.float64)
    return (secs - float(downbeat)) / spb_f


def groove_template(beat_positions, bpb=4):
    """Extract the track's OWN 1-bar groove template (median offset per 16th slot AND per 8th-triplet
    slot) from all its onset/note beat positions. Measuring against this template rewards consistency
    with the player's own pocket rather than punishing human swing or lay-back."""
    pos = np.asarray(beat_positions, dtype=np.float64)
    n16 = max(4, int(round(bpb * 4)))
    n12 = max(3, int(round(bpb * 3)))
    tmpl16 = np.zeros(n16, dtype=np.float64)
    tmpl12 = np.zeros(n12, dtype=np.float64)
    has16 = np.zeros(n16, dtype=bool)
    has12 = np.zeros(n12, dtype=bool)
    if not len(pos):
        return {"tmpl16": tmpl16, "has16": has16, "tmpl12": tmpl12, "has12": has12, "n16": n16, "n12": n12}

    s16 = np.round(pos * 4.0)
    off16 = pos - s16 / 4.0
    s12 = np.round(pos * 3.0)
    off12 = pos - s12 / 3.0

    for k in range(n16):
        sel = (np.abs(off16) <= 0.125) & (np.mod(s16.astype(int), n16) == k)
        if sel.sum() >= 2:
            tmpl16[k] = float(np.median(off16[sel]))
            has16[k] = True

    for k in range(n12):
        sel = (np.abs(off12) <= 1.0 / 6.0) & (np.mod(s12.astype(int), n12) == k)
        if sel.sum() >= 2:
            tmpl12[k] = float(np.median(off12[sel]))
            has12[k] = True

    return {"tmpl16": tmpl16, "has16": has16, "tmpl12": tmpl12, "has12": has12, "n16": n16, "n12": n12}


def window_timing_score(beat_positions, tmpl, spb, start_beat, end_beat):
    """Score timing consistency of onsets/notes inside `[start_beat, end_beat)` against the track's
    own groove template `tmpl`. Returns `(timing_score, dev_ms)` or `(None, None)` if < 2 hits."""
    pos = np.asarray(beat_positions, dtype=np.float64)
    lo_b = float(start_beat) - 0.125
    hi_b = float(end_beat) - 1e-6
    if len(pos) > 64 and bool(np.all(pos[:-1] <= pos[1:])):
        i0 = int(np.searchsorted(pos, lo_b, side="left"))
        i1 = int(np.searchsorted(pos, hi_b, side="left"))
        win = pos[i0:i1]
    else:
        win = pos[(pos >= lo_b) & (pos < hi_b)]
    if len(win) < 2:
        return None, None

    n16, tmpl16 = tmpl["n16"], tmpl["tmpl16"]
    n12, tmpl12 = tmpl["n12"], tmpl["tmpl12"]
    s16 = np.rint(win * 4.0).astype(np.int64)
    d16 = np.abs((win - s16 / 4.0) - tmpl16[s16 % n16])
    s12 = np.rint(win * 3.0).astype(np.int64)
    d12 = np.abs((win - s12 / 3.0) - tmpl12[s12 % n12])
    use12 = tmpl["has12"][s12 % n12] & (d12 < 0.75 * d16)
    devs = np.where(use12, d12, d16)

    dev_ms = float(np.median(devs)) * float(spb) * 1000.0
    score = math.exp(-dev_ms / 25.0)
    return round(score, 3), round(dev_ms, 1)


def _circular_median_cents(vals):
    """Circular median of signed cent offsets wrapped mod 100 into [-50, +50)."""
    arr = np.asarray(vals, dtype=np.float64)
    if not len(arr):
        return 0.0
    ang = arr * (2.0 * math.pi / 100.0)
    mean_ang = math.atan2(float(np.mean(np.sin(ang))), float(np.mean(np.cos(ang))))
    ref0 = mean_ang * (100.0 / (2.0 * math.pi))
    diffs = ((arr - ref0 + 50.0) % 100.0) - 50.0
    return float(((ref0 + float(np.median(diffs)) + 50.0) % 100.0) - 50.0)


def _circ_med_small(vals):
    """Fast scalar circular median for 1..4 cent values matching _circular_median_cents."""
    n = len(vals)
    if n == 1:
        return ((vals[0] + 50.0) % 100.0) - 50.0
    k = 2.0 * math.pi / 100.0
    s = 0.0
    c = 0.0
    for v in vals:
        a = v * k
        s += math.sin(a)
        c += math.cos(a)
    ref0 = math.atan2(s / n, c / n) * (100.0 / (2.0 * math.pi))
    diffs = sorted(((v - ref0 + 50.0) % 100.0) - 50.0 for v in vals)
    mid = n >> 1
    med = diffs[mid] if (n & 1) else 0.5 * (diffs[mid - 1] + diffs[mid])
    return ((ref0 + med + 50.0) % 100.0) - 50.0


def tune_reference(signed_cents):
    """Track's own tuning reference: circular median signed offset in [-50, +50) cents relative
    to A440. Scoring windows against this reference keeps tracks tuned off 440 Hz (or detuned
    synths) from being penalized uniformly."""
    return _circular_median_cents(signed_cents)


def audio_pitch_frames(mono, sr):
    """Per-frame signed pitch offset in [-50, +50) cents from the nearest equal-tempered semitone
    (A4 = 440 Hz) for tonal frames, using parabolic-interpolated STFT log-magnitude peaks in
    55..2000 Hz.

    Returns `(times_s, signed_cents_arr)` for frames with clear tonal peaks (works for both
    monophonic bass/lead and polyphonic synth/keys/chords).
    """
    m = np.asarray(mono, dtype=np.float32)
    if m.ndim > 1:
        m = (m[:, 0] + m[:, 1]) * np.float32(0.5) if m.shape[1] == 2 else m.mean(axis=1)
    if len(m) < 1024 or float(np.sqrt(np.dot(m, m) / len(m))) < 1e-4:
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)

    try:
        import librosa
        y = _resample_feat(m, sr)
        n_fft = min(NFFT_PITCH, max(1024, 1 << int(math.floor(math.log2(max(len(y), 1024))))))
        S = np.abs(librosa.stft(y, n_fft=n_fft, hop_length=HOP_PITCH, center=True))
        sr_u = SR_FEAT
    except Exception:
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)

    freqs = np.fft.rfftfreq(n_fft, 1.0 / sr_u)
    lo_bin = max(1, int(np.searchsorted(freqs, 55.0)))
    hi_bin = min(len(freqs) - 2, int(np.searchsorted(freqs, 2000.0)))
    if hi_bin <= lo_bin + 2:
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)

    band = S[lo_bin:hi_bin + 1, :]
    frame_e = np.sqrt(np.mean(band * band, axis=0))
    nz = frame_e[frame_e > 1e-6]
    if not len(nz):
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)
    e_thr = max(1e-5, 0.15 * float(np.median(nz)))

    keep_idx = np.flatnonzero(frame_e >= e_thr)
    if not len(keep_idx):
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)

    band_k = band[:, keep_idx]
    mean_c = band_k.mean(axis=0, dtype=np.float64) + 1e-12
    flat = np.exp(np.log(band_k.astype(np.float64) + 1e-12).mean(axis=0)) / mean_c
    pk_max = band_k.max(axis=0)
    ok2 = (flat <= 0.35) & (pk_max > 1e-6)
    if not ok2.any():
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)

    valid_fis = keep_idx[ok2]
    band_v = band_k[:, ok2]
    pk_v = pk_max[ok2]

    mid = band_v[1:-1, :]
    is_pk = (mid > band_v[:-2, :]) & (mid >= band_v[2:, :]) & (mid >= (0.25 * pk_v)[None, :])
    has_pk = np.flatnonzero(is_pk.any(axis=0))
    if not len(has_pk):
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)

    times = []
    cents_out = []
    fps = sr_u / float(HOP_PITCH)
    scale = sr_u / float(n_fft)
    S_band_ext = S[lo_bin - 1:hi_bin + 2, :][:, valid_fis]
    for ci in has_pk:
        idxs = np.flatnonzero(is_pk[:, ci]) + 1
        if len(idxs) > 4:
            idxs = idxs[np.argsort(-band_v[idxs, ci])[:4]]
        scol = S_band_ext[:, ci]
        frame_cents = []
        for rel_k in idxs:
            ek = int(rel_k) + 1
            a = math.log(float(scol[ek - 1]) + 1e-12)
            b = math.log(float(scol[ek]) + 1e-12)
            c = math.log(float(scol[ek + 1]) + 1e-12)
            denom = a - 2.0 * b + c
            delta = 0.5 * (a - c) / denom if abs(denom) > 1e-12 else 0.0
            if delta < -0.5:
                delta = -0.5
            elif delta > 0.5:
                delta = 0.5
            f_pk = (lo_bin + int(rel_k) + delta) * scale
            if f_pk <= 20.0:
                continue
            midi_f = 69.0 + 12.0 * math.log2(f_pk / 440.0)
            frame_cents.append((midi_f - round(midi_f)) * 100.0)
        if frame_cents:
            times.append(int(valid_fis[ci]) / fps)
            cents_out.append(_circ_med_small(frame_cents))

    return np.asarray(times, dtype=np.float64), np.asarray(cents_out, dtype=np.float64)


def window_tune_score(pitch_frames, start_s, end_s, ref_cents=None):
    """Score pitch accuracy (deviation from the track's own tuning reference in cents) over
    `[start_s, end_s)`. Returns `(tune_score, dev_cents)` or `(None, None)` when unpitched /
    too few tonal frames."""
    times, signed_cents = pitch_frames
    if not len(times):
        return None, None
    s0, s1 = float(start_s), float(end_s)
    if len(times) > 64 and bool(np.all(times[:-1] <= times[1:])):
        i0 = int(np.searchsorted(times, s0, side="left"))
        i1 = int(np.searchsorted(times, s1, side="left"))
        if i1 - i0 < 3:
            return None, None
        sub = signed_cents[i0:i1]
    else:
        sel = (times >= s0) & (times < s1)
        if int(sel.sum()) < 3:
            return None, None
        sub = signed_cents[sel]
    ref = tune_reference(signed_cents) if ref_cents is None else float(ref_cents)
    rel = np.abs(((sub - ref + 50.0) % 100.0) - 50.0)
    dev = float(np.median(rel))
    score = math.exp(-dev / 25.0)
    return round(score, 3), round(dev, 1)


def fold_performance_score(seam, quality, tune_score=None, timing_score=None):
    """Combine seam, section quality, and optional tune/timing performance scores into [0, 1]."""
    perf_vals = [x for x in (tune_score, timing_score) if x is not None]
    if not perf_vals:
        return round(0.4 * seam + 0.6 * quality, 3)
    perf = float(np.mean(perf_vals))
    return round(0.30 * seam + 0.45 * quality + 0.25 * perf, 3)
