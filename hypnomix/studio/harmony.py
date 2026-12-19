"""The harmony under a vocal: a chord and a key for every half bar of the song, each with how sure it is.

Used by `tune` to choose where a note is pulled: a chord tone first, then a note of the section's key, then simply the
nearest semitone; and to ASK instead of moving when the nearest note clashes with a chord (or the key) that is read
clearly, or to leave the note alone when the harmony there is too unclear to say (never a guess).

How it reads (the same reader as `hypnomix chords`, see hypnomix/create/chords.py): the instrumental is cleaned of drum hits,
folded into twelve pitch classes per half bar (a beat when no tempo is known), matched with chord templates, and smoothed over
time by a Viterbi pass so the chord does not flicker; each half bar keeps the posterior margin as its confidence. MIDI clips of
the Live set (when given) count as exact evidence where they play. The key of every bar comes from the chords of the bars
around it (an eight-bar window, smoothed again, so a section that changes key gets its own key), with its own confidence.

    tl = read("INSTRUMENTAL.wav", als="Song.als")          # [{t0, t1, chord, pcs, conf, key, key_pcs, key_conf, source}]
    fr = frames(tl, n)                                       # the same on the chord-check frame grid (chords.HOP_S)
    save("harmony.npz", fr); fr = load("harmony.npz")        # chords.load() reads the same file as a plain chord check
    at(fr, t0, t1)                                           # the harmony under one note

Command line (writes the timeline as text and the frames as .npz for `tune --chords`):
    hypnomix harmony INSTRUMENTAL.wav [--set SONG.als] [--bpm 69] [--key "A minor"] --out harmony.npz
"""
import argparse
import sys
from pathlib import Path

import numpy as np

from hypnomix.studio import chords as CH

CHORD_SURE = 0.35     # a chord read with less margin than this does not decide a target (the chords tool asks below 0.6)
KEY_SURE = 0.45       # nor does a key read with less confidence than this
NAMES = CH.NAMES


def _scale(tonic, mode):
    steps = (0, 2, 4, 5, 7, 9, 11) if mode == "major" else (0, 2, 3, 5, 7, 8, 10)
    return frozenset((tonic + s) % 12 for s in steps)


def read(audio=None, als=None, bpm=None, key_text="", resolution="half"):
    """The harmony timeline of a song, in song seconds. `audio`: the instrumental (or the mix; vocals make it less sure).
    `als`: a Live set for its tempo map and MIDI clips. `bpm`: the tempo when there is no set (none: a beat grid at 120 BPM,
    so a unit is half a second). `key_text`: the key the person confirmed (then every bar uses it, fully sure)."""
    from hypnomix.create import chords as RC, params as P
    from hypnomix.create.timemap import TimeMap
    if audio is None and als is None:
        raise ValueError("give an instrumental or a Live set with MIDI clips")
    p = {k: v.default for k, v in RC.PARAMS.items()}
    p["resolution"] = resolution
    notes = []
    note = lambda *_: None
    midi_notes = RC._midi_from_set(Path(als), note) if als else []
    if als:
        tm = TimeMap.from_source(str(als), None, None)
    else:
        tm = TimeMap.constant(float(bpm or 120.0), 0.0, 4)
        if not bpm:
            p["resolution"] = "beat"
    y = fe = None
    dur = None
    if audio is not None:
        y = RC.load_mono([audio], note)
        fe = RC.audio_frontend(y, True)
        dur = len(y) / RC.AUDIO_SR
    n_bars = RC.bars_in_audio(tm, dur) if dur else 0
    if midi_notes:
        last = max(e for _, e, _, _ in midi_notes)
        while tm.bar_beat(n_bars + 1) < last - 1e-6 and n_bars < 3000:
            n_bars += 1
    sheet = RC.sheet_from_timemap("song", tm, n_bars, {"kind": "audio"}, key_text or None)
    rd = RC.read_chords(sheet, p, y, midi_notes or None, key_text, fe)
    stm = __import__("hypnomix.create.sheet", fromlist=["timemap"]).timemap(sheet)
    out = []
    for i in range(rd.units.n):
        s = int(rd.path[i])
        k = rd.keys[rd.units.bar[i] - 1]
        pcs = frozenset() if s == rd.voc.NC else frozenset(rd.voc.pcs[s])
        out.append(dict(t0=float(stm.sec(rd.units.b0[i])), t1=float(stm.sec(rd.units.b1[i])),
                        chord=rd.voc.label(s, False, None), pcs=pcs, conf=float(rd.conf[i]),
                        key=k["name"], key_pcs=_scale(k["tonic"], k["mode"]),
                        key_conf=1.0 if key_text else float(k.get("conf", 0.0)), source=rd.source[i], bar=int(rd.units.bar[i])))
    return out


def frames(tl, n_frames=None, hop_s=CH.HOP_S):
    """The timeline on the chord-check frame grid: {chroma (12, N) chord tones, chord_conf (N), key_mask (12, N), key_conf (N)}.
    `chroma` holds the chord tones, so chords.tones() and the old chord check read the same file unchanged."""
    if n_frames is None:
        n_frames = int(max((s["t1"] for s in tl), default=0.0) / hop_s) + 1
    d = dict(chroma=np.zeros((12, n_frames)), chord_conf=np.zeros(n_frames), key_mask=np.zeros((12, n_frames)),
             key_conf=np.zeros(n_frames))
    for s in tl:
        k0, k1 = max(0, int(round(s["t0"] / hop_s))), min(n_frames, int(round(s["t1"] / hop_s)))
        if k1 <= k0:
            continue
        for pc in s["pcs"]:
            d["chroma"][pc, k0:k1] = 1.0
        d["chord_conf"][k0:k1] = s["conf"]
        for pc in s["key_pcs"]:
            d["key_mask"][pc, k0:k1] = 1.0
        d["key_conf"][k0:k1] = s["key_conf"]
    return d


def take_time(fr, spans, n_frames):
    """Every array of `fr` laid out in a take file's own time (see chords.take_time): frames no clip plays stay empty."""
    out = {}
    for k, v in fr.items():
        a = np.atleast_2d(v)
        t = CH.take_time(a, spans, n_frames) if a.shape[0] == 12 else CH.take_time(np.vstack([a] * 12), spans, n_frames)[:1]
        out[k] = t if np.ndim(v) == 2 else t[0]
    return out


def save(path, fr):
    CH.savez(path, fr)                          # written whole, then renamed


def load(path):
    """Harmony frames from a .npz written by save(); None when the file holds only a plain chord check (chroma)."""
    if not str(path).endswith(".npz"):
        return None
    with np.load(str(path)) as d:               # closed again at once (Windows cannot replace an open file)
        if "key_mask" not in d.files:
            return None
        return {k: d[k] for k in d.files}


def at(fr, t0, t1, hop_s=CH.HOP_S):
    """The harmony under [t0, t1): (chord pcs, chord confidence, key pcs, key confidence). A pitch class counts when it sounds
    over at least half of the note; the confidences are the averages over the note."""
    if fr is None:
        return frozenset(), 0.0, frozenset(), 0.0
    n = fr["chord_conf"].shape[0]
    k0 = max(0, int(t0 / hop_s))
    k1 = min(n, max(k0 + 1, int(np.ceil(t1 / hop_s))))
    if k1 <= k0:
        return frozenset(), 0.0, frozenset(), 0.0
    ch = fr["chroma"][:, k0:k1].mean(1)
    km = fr["key_mask"][:, k0:k1].mean(1)
    pcs = frozenset(int(i) for i in np.flatnonzero(ch >= 0.5))
    kpcs = frozenset(int(i) for i in np.flatnonzero(km >= 0.5))
    cc = float(fr["chord_conf"][k0:k1].mean()) if pcs else 0.0
    kc = float(fr["key_conf"][k0:k1].mean()) if kpcs else 0.0
    return pcs, cc, kpcs, kc


def choose(c, chord, chord_conf, key, key_conf, chord_sure=CHORD_SURE, key_sure=KEY_SURE):
    """Where a note sung at `c` (MIDI, in the song's tuning grid) should go, from the harmony under it.

    Returns (target MIDI, why, verdict, suggestion): verdict "fix" (go to target), "ask" (the nearest note clashes with a
    clearly read chord, or is out of a clearly read key, while the other neighbour fits: suggestion = that neighbour, the note is
    left as sung) or "unclear" (no chord or key is read clearly enough there to say: left as sung). The order is: a chord tone,
    then a note of the key, then the nearest; a target is never further than the nearest semitone on either side."""
    near = int(round(c))
    other = near + (1 if c > near else -1)
    frac = abs(c - near)
    if chord and chord_conf >= chord_sure:
        a, b = near % 12 in chord, other % 12 in chord
        if a and (not b or frac < 0.4):
            return near, "chord tone", "fix", None
        if b and frac >= 0.4:                       # sung about halfway: the chord settles it
            return other, "chord tone", "fix", None
        if b:
            return near, "nearest clashes with the chord", "ask", other
    if key and key_conf >= key_sure:
        a, b = near % 12 in key, other % 12 in key
        if a and (not b or frac < 0.4):
            return near, "in key", "fix", None
        if b and frac >= 0.4:
            return other, "in key", "fix", None
        if b:
            return near, "nearest is out of key", "ask", other
        return near, "nearest (neither in chord nor key)", "fix", None
    if chord and chord_conf >= chord_sure:          # a clear chord, neither neighbour in it, no clear key: a passing note
        return near, "nearest (passing note)", "fix", None
    return near, "harmony unclear", "unclear", None


def _is_half_step_above_chord(pc, chord):
    """True when `pc` sits a minor 2nd (1 semitone) above any tone of `chord` (classic avoid-note clash, e.g. F over C maj)."""
    return any((pc - c) % 12 == 1 for c in chord)


def choose_pleasant(c, chord, chord_conf, key, key_conf, chord_sure=CHORD_SURE, key_sure=KEY_SURE,
                    max_auto_cents=65.0, chord_ordered=None):
    """Chord-context harmonic-gravity target selector: nudges toward the most pleasant-sounding chord/scale note
    rather than blindly snapping to the closest semitone.

    Weights candidates within +-1.15 semitones of `c`:
      - Chord Root / 5th:           1.00  (or 0.95 for unordered chord tones)
      - Chord 3rd:                  0.92
      - Chord 7th:                  0.80
      - Consonant scale extension:  0.72  (in key and NOT a minor 2nd above a chord tone, e.g. 9th / 6th)
      - Avoid-note scale tension:   0.26  (in key, half-step above a chord tone)
      - Out-of-key chromatic:       0.05

    Returns (target_midi, why, verdict, suggestion) matching choose()'s signature.
    """
    near = int(round(c))
    has_chord = bool(chord) and chord_conf >= chord_sure
    has_key = bool(key) and key_conf >= key_sure
    if not has_chord and not has_key:
        return near, "harmony unclear", "unclear", None

    # Build ordered chord roles when available (e.g., [root, 3rd, 5th, 7th])
    root_pc = third_pc = fifth_pc = seventh_pc = -1
    if has_chord and chord_ordered:
        cl = [int(p) % 12 for p in chord_ordered]
        root_pc = cl[0] if len(cl) >= 1 else -1
        if len(cl) == 2 and (cl[1] - root_pc) % 12 == 7:
            fifth_pc = cl[1]
        else:
            third_pc = cl[1] if len(cl) >= 2 else -1
            fifth_pc = cl[2] if len(cl) >= 3 else -1
            seventh_pc = cl[3] if len(cl) >= 4 else -1

    cands = []
    lo, hi = int(np.floor(c)) - 1, int(np.ceil(c)) + 1
    for m in range(lo, hi + 1):
        dist = abs(m - c)
        if dist > 1.15:
            continue
        pc = m % 12
        in_ch = has_chord and (pc in chord)
        in_k = has_key and (pc in key)
        if in_ch:
            if pc == root_pc or pc == fifth_pc:
                grav, why = 1.00, "chord tone"
            elif pc == third_pc:
                grav, why = 0.92, "chord tone"
            elif pc == seventh_pc:
                grav, why = 0.80, "chord tone"
            else:
                grav, why = 0.95, "chord tone"
        elif in_k:
            # Penalize true avoid-notes (half-step above the chord's 3rd or root, e.g. natural 4th over a major chord),
            # but never penalize the song's own tonic/scale degree 1 over a sus chord.
            key_tonic = key[0] if isinstance(key, (list, tuple)) and key else -1
            is_avoid = has_chord and _is_half_step_above_chord(pc, chord) and pc != key_tonic
            if is_avoid:
                grav, why = 0.32, "in key (tension)"
            else:
                grav, why = 0.74, "in key"
        else:
            grav, why = 0.05, "out of key"
        eff_cost = dist - 0.50 * (grav - 0.50)
        cands.append((eff_cost, dist, m, grav, why))

    cands.sort(key=lambda x: x[0])
    _, best_dist, best_m, best_grav, best_why = cands[0]

    # If the singer is genuinely ambiguous between two equally strong adjacent chord tones, ask
    if len(cands) >= 2:
        _, sec_dist, sec_m, sec_grav, _ = cands[1]
        if abs(best_m - sec_m) == 1 and abs(best_grav - sec_grav) < 0.15 and abs(best_dist - sec_dist) < 0.18 and best_dist > 0.35:
            return near, "ambiguous between two chord/scale tones", "ask", sec_m if best_m == near else best_m

    if best_dist * 100.0 > max_auto_cents:
        return near, f"too far from {NAMES[best_m % 12]}", "ask", best_m

    # Never pull toward an out-of-key chromatic note when a chord/key neighbor is within 75c
    if best_why == "out of key":
        good = [x for x in cands if x[4] != "out of key" and x[1] * 100.0 <= 75.0]
        if good:
            return near, "nearest is out of key", "ask", good[0][2]
        return near, "nearest (chromatic)", "fix", None

    return best_m, best_why, "fix", None


def describe(tl, limit=None):
    lines = [f"{'time':>8} {'bar':>4}  {'chord':<8} {'sure':>5}  {'key':<10} {'sure':>5}  source"]
    prev = None
    for s in tl[:limit]:
        row = (s["chord"], s["key"])
        if row == prev:
            continue
        prev = row
        lines.append(f"{int(s['t0'] // 60)}:{s['t0'] % 60:05.2f} {s['bar']:>4}  {s['chord']:<8} {s['conf']:5.2f}  "
                     f"{s['key']:<10} {s['key_conf']:5.2f}  {s['source']}")
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hypnomix harmony", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio", nargs="?", help="the instrumental (the song without vocals), or the mix")
    ap.add_argument("--set", dest="als", help="the Live set: its tempo map and MIDI clips")
    ap.add_argument("--bpm", type=float, help="the tempo, when there is no set")
    ap.add_argument("--key", default="", help='the key you confirmed, e.g. "A minor"')
    ap.add_argument("--out", help="write the frames here (.npz, for tune --chords) and the timeline beside it (.txt)")
    a = ap.parse_args(argv)
    if not a.audio and not a.als:
        sys.exit("give an instrumental (or a mix), or --set SONG.als with MIDI clips")
    tl = read(a.audio, a.als, a.bpm, a.key)
    lines = describe(tl)
    unsure = sum(s["conf"] < CHORD_SURE for s in tl)
    head = f"{len(tl)} spans; {unsure} with a chord read too unclearly to decide a note (under {CHORD_SURE:.0%} sure)"
    print(head)
    print("\n".join(lines[:40]) + (f"\n... ({len(lines) - 40} more lines)" if len(lines) > 40 else ""))
    if a.out:
        save(a.out, frames(tl))
        Path(a.out).with_suffix(".txt").write_text(head + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
        print(f"wrote {a.out} and {Path(a.out).with_suffix('.txt').name}")


if __name__ == "__main__":
    main()
