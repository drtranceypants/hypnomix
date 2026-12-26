"""Where an added part sits beside the song's own parts: one measurement for every feature that adds one.

A new part is set from level with the song's own part of the same kind to about 3 dB under it, never over. Both are
measured where they play together, after their effects, in LU (the loudness the ear hears, ITU-R BS.1770), bar by bar:

  the same kind of part       new guitar layer    -> your guitar
  no such part: its group     new strings         -> one part of your guitars and keys, on average
  no group either             a new layer         -> under the lead voice
  only a finished song        any new part        -> 7 dB under it, about where one part of a band sits in its own mix

A quiet verse and a loud chorus each get their own small offset, which changes only at the section's edge, over one bar: it
follows the song without pumping. Then the lead voice: in 1 to 4 kHz, where words are understood, everything new together
stays at least 3 dB under it, and what is in the way goes down there.

  hypnomix levels NEW.wav --beside YOURS.wav [--lead VOICE.wav] [--under 2]

Nothing here moves a fader. It says where one should start; a fader the person has moved since is theirs.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys

UNDER_LU = 2.0                    # where a part starts under yours when nobody said otherwise
UNDER_RANGE = (0.0, 3.0)          # level with yours .. about 3 dB under
SONG_UNDER_LU = 7.0               # beside a finished song in one file: where one part of a band sits in its mix
LEAD_CLEAR_DB = 3.0               # everything new together stays this far under the voice in 1-4 kHz
QUIET_LU = -55.0                  # below this a bar is silence
GATE_LU = 20.0                    # a bar this far under the part's loudest is a tail, not playing
MAX_UP_DB, MAX_DOWN_DB = 3.0, 18.0          # how far one section may move from the part's own level
STEP_DB = 0.5                     # smaller section moves are left out

SAME_KIND = {
    "drums": "drums", "percussion": "drums", "sub_bass": "bass", "wobble_bass": "bass", "synth_bass": "bass", "bass": "bass",
    "guitar_chops": "guitars", "reverse_guitar": "guitars", "beat_shifted": "guitars", "guitar": "guitars", "guitars": "guitars",
    "pad": "keys_pads", "pads": "keys_pads", "reverse_pad": "keys_pads", "keys": "keys_pads", "keys_pads": "keys_pads",
    "strings_swells": "strings", "strings": "strings", "vocal_chops": "vocals", "harmony": "vocals", "vocals": "vocals", "song": "song",
}
MELODIC = ("guitars", "keys_pads", "strings", "other")
YOURS = {"drums": "your drums", "bass": "your bass", "guitars": "your guitar", "keys_pads": "your keys",
         "strings": "your strings", "vocals": "your voice"}
NEW = {"drums": "beat", "sub_bass": "sub bass", "wobble_bass": "synth bass", "guitar_chops": "guitar chops",
       "reverse_guitar": "reversed guitar", "beat_shifted": "shifted guitar", "pad": "pad", "reverse_pad": "reversed pad",
       "strings_swells": "strings", "vocal_chops": "vocal chops", "fx": "effects", "keys": "keys"}


def _lu(ms):
    import numpy as np
    return -0.691 + 10.0 * np.log10(np.maximum(ms, 1e-12))


def _k_weight(x, sr):
    """The two filters of BS.1770 for any sample rate."""
    from scipy.signal import lfilter
    for kind, f0, q, gain in (("shelf", 1681.974450955533, 0.7071752369554196, 3.999843853973347),
                              ("high", 38.13547087602444, 0.5003270373238773, 0.0)):
        k = math.tan(math.pi * f0 / sr)
        a0 = 1.0 + k / q + k * k
        a = [1.0, 2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0]
        if kind == "shelf":
            vh = 10.0 ** (gain / 20.0)
            vb = vh ** 0.4996667741545416
            b = [(vh + vb * k / q + k * k) / a0, 2.0 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0]
        else:
            b = [1.0, -2.0, 1.0]
        x = lfilter(b, a, x, axis=0)
    return x


def profile(audio, sr, bar_s, bars=None):
    """One part, bar by bar: {"k": loudness energy, "mid": energy in 1-4 kHz}. The audio itself is not needed after this."""
    import numpy as np
    from scipy.signal import butter, sosfilt
    y = np.asarray(audio, dtype=np.float64)
    if y.ndim == 1:
        y = np.stack([y, y], axis=1)
    n_bar = max(1, int(round(bar_s * sr)))
    count = int(bars) if bars else max(1, int(math.ceil(len(y) / n_bar)))
    if len(y) < 32:
        return {"k": np.zeros(count), "mid": np.zeros(count)}
    hi = min(4000.0, sr * 0.45)
    sos = butter(2, [min(1000.0, hi * 0.5) / (sr / 2), hi / (sr / 2)], btype="bandpass", output="sos")
    out = {"k": _k_weight(y, sr), "mid": sosfilt(sos, y, axis=0)}
    edges = [int(round(i * bar_s * sr)) for i in range(count + 1)]
    for name, z in out.items():
        e = np.concatenate([[0.0], np.cumsum(np.sum(z * z, axis=1))])
        out[name] = np.array([(e[min(b, len(y))] - e[min(a, len(y))]) / max(1, b - a) for a, b in zip(edges, edges[1:])])
    return out


def _plays(k):
    """The bars this part plays in: not silent, and not only the tail of the bars before."""
    import numpy as np
    lu = _lu(k)
    top = float(np.max(lu)) if len(lu) else -120.0
    return lu > max(QUIET_LU, top - GATE_LU)


def _mean_lu(k, where):
    import numpy as np
    return float(_lu(np.mean(k[where]))) if bool(np.any(where)) else None


def _reference(role, own, new_plays):
    """(relation, energy per bar, the bars it plays, whose it is) of the song's own part this one belongs beside."""
    import numpy as np
    kind = SAME_KIND.get(role)

    def both(e, p):
        return int(np.sum(p & new_plays)) >= min(2, max(1, int(np.sum(new_plays))))

    if kind in own and both(own[kind]["k"], own[kind]["plays"]):
        return "part", own[kind]["k"], own[kind]["plays"], own[kind].get("name") or YOURS.get(kind, "your part")
    group = [own[r] for r in MELODIC if r in own] if kind not in ("drums", "bass", "vocals") else \
            [own[r] for r in ("drums", "bass") if r in own and r != kind]
    if group:
        n = np.sum([g["plays"] for g in group], axis=0)
        e = np.sum([g["k"] * g["plays"] for g in group], axis=0) / np.maximum(1, n)      # as loud as one of them, on average
        if both(e, n > 0):
            whose = "your other instruments" if len(group) > 1 else group[0].get("name") or "your other instruments"
            return "group", e, n > 0, whose
    if "vocals" in own and both(own["vocals"]["k"], own["vocals"]["plays"]):
        return "lead", own["vocals"]["k"], own["vocals"]["plays"], own["vocals"].get("name") or "your voice"
    if own:
        e = np.sum([g["k"] for g in own.values()], axis=0)
        p = np.any([g["plays"] for g in own.values()], axis=0)
        if both(e, p):
            return "song", e, p, "the song"
    return None


def section_bars(section):
    """A section's first bar and the bar after its last one, both counted from 0. A remix plan counts its bars from 0, a list
    someone wrote by hand from 1; `start_beat` means the same in both, so it decides where it is given."""
    def number(key):
        v = section.get(key)
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None

    beat, start, end, bars = (number(k) for k in ("start_beat", "start_bar", "end_bar", "bars"))
    first = int(round(beat / 4.0)) if beat is not None else int(start) - 1 if start else 0
    first = max(0, first)
    last = number("end_beat")
    stop = int(round(last / 4.0)) if last is not None else int(first + bars) if bars and beat is not None else \
        int(end) if end is not None else int(first + (bars or 4))
    return first, max(first + 1, stop)


def _sections(sections, bars):
    out = []
    for i, s in enumerate(sections or []):
        if not isinstance(s, dict):
            continue
        a, b = section_bars(s)
        b = min(bars, b)
        if b > a:
            out.append((str(s.get("name") or s.get("label") or f"Part {i + 1}"), a, b))
    return out or [("Song", 0, bars)]


def group_by_kind(parts):
    """[{"role", "name", "profile"}] -> {kind: energies added up, with the bars it plays}. Two guitars are one "your guitars"."""
    out = {}
    for p in parts or []:
        kind = SAME_KIND.get(p.get("role"), "other")
        g = out.get(kind)
        if g is None:
            out[kind] = {"k": p["profile"]["k"].copy(), "mid": p["profile"]["mid"].copy(), "name": p.get("name") or ""}
        else:
            g["k"] += p["profile"]["k"]
            g["mid"] += p["profile"]["mid"]
            g["name"] = ""
    for g in out.values():
        g["plays"] = _plays(g["k"])
    return out


def place(new, own_parts, sections=None, under=UNDER_LU, called=None):
    """Where each new part starts. new: {role: profile}; own_parts: [{"role", "name", "profile"}] as the song plays them;
    under: LU under yours, one number or {role: number}; it is held to 0..3, so a part never starts over yours.
    called: {role: what the sentence calls the part}, when it is not what the role says (a "guitar" flip made of keys).

    -> {role: {"gain_db", "ceiling_db" (as loud as yours; beside a finished song 3 dB under it), "under_lu", "beside", "relation",
               "sections": [{"name", "start_bar", "end_bar", "db"}], "held_for_voice_db", "words"}}
    A part with nothing to measure against, or that never plays, is left out: it keeps the start it had."""
    import numpy as np
    own = group_by_kind(own_parts)
    if not new or not own:
        return {}
    bars = len(next(iter(new.values()))["k"])
    secs = _sections(sections, bars)
    out = {}
    for role, prof in new.items():
        plays = _plays(prof["k"])
        ref = _reference(role, own, plays) if bool(np.any(plays)) else None
        if ref is None:
            continue
        relation, energy, ref_plays, whose = ref
        want = under.get(role, UNDER_LU) if isinstance(under, dict) else under
        want = min(UNDER_RANGE[1], max(UNDER_RANGE[0], float(want)))
        if relation == "song":
            want = SONG_UNDER_LU
        elif relation == "lead" or SAME_KIND.get(role) == "vocals":
            want = UNDER_RANGE[1]                       # beside a voice "a little under" is the most it may be
        both = plays & ref_plays
        yours, mine = _mean_lu(energy, both), _mean_lu(prof["k"], both)
        gain = yours - want - mine
        env = np.zeros(bars)
        for _, a, b in secs:
            here = np.zeros(bars, dtype=bool)
            here[a:b] = both[a:b]
            if not np.any(here):
                continue
            db = (_mean_lu(energy, here) - want) - (_mean_lu(prof["k"], here) + gain)
            env[a:b] = max(-MAX_DOWN_DB, min(MAX_UP_DB, db)) if abs(db) >= STEP_DB else 0.0
        out[role] = {"gain_db": gain, "env": env, "want": want, "both": both, "energy": energy, "relation": relation,
                     "beside": whose, "held": np.zeros(bars)}
    if not out:
        return {}
    _clear_the_voice(new, own, out, secs)
    return {role: _tell(role, new[role], p, secs, (called or {}).get(role)) for role, p in out.items()}


def _clear_the_voice(new, own, placed, secs):
    """In 1-4 kHz everything new together stays LEAD_CLEAR_DB under the lead voice, section by section."""
    import numpy as np
    lead = own.get("vocals")
    if lead is None:
        return
    for _, a, b in secs:
        here = np.zeros(len(lead["k"]), dtype=bool)
        here[a:b] = lead["plays"][a:b]
        if not np.any(here):
            continue
        mids = {r: float(np.mean((new[r]["mid"] * 10.0 ** ((p["gain_db"] + p["env"]) / 10.0))[here])) for r, p in placed.items()}
        room = 10.0 * math.log10(max(1e-12, float(np.mean(lead["mid"][here]))) / max(1e-12, sum(mids.values())))
        if room >= LEAD_CLEAR_DB:
            continue
        for r, p in placed.items():
            if mids[r] >= 0.1 * sum(mids.values()):          # a sub bass is not what covers a voice
                p["env"][a:b] -= LEAD_CLEAR_DB - room
                p["held"][a:b] = LEAD_CLEAR_DB - room


def _tell(role, prof, p, secs, called=None):
    import numpy as np
    heard = prof["k"] * 10.0 ** ((p["gain_db"] + p["env"]) / 10.0)
    under = _mean_lu(p["energy"], p["both"]) - _mean_lu(heard, p["both"])
    held = float(np.max(p["held"]))
    name = called or NEW.get(role) or str(role).replace("_", " ")
    be = "sits" if not name.endswith("s") or name == "sub bass" or name == "synth bass" else "sit"
    n = int(round(under))
    where = f"level with {p['beside']}" if n <= 0 else f"{n} dB under {p['beside']}"
    words = f"The new {name} {be} {where}" + (", lower where the voice needs the room." if held >= 1.0 else ".")
    return {
        "gain_db": round(p["gain_db"], 2), "ceiling_db": round(p["gain_db"] + p["want"] - (UNDER_RANGE[1] if p["relation"] == "song" else 0.0), 2), "under_lu": round(under, 2),
        "beside": p["beside"], "relation": p["relation"], "held_for_voice_db": round(held, 2), "words": words,
        "sections": [{"name": s, "start_bar": a + 1, "end_bar": b, "db": round(float(p["env"][a]), 2)} for s, a, b in secs],
    }


def ride(audio, sr, bar_s, sections):
    """The section offsets of `place` on the part's audio: one value a section, moved over the last bar before each edge."""
    import numpy as np
    if not any(abs(s["db"]) >= 0.01 for s in sections):
        return audio
    y = np.asarray(audio)
    at, db = [0.0], [sections[0]["db"]]
    for prev, s in zip(sections, sections[1:]):
        edge = (s["start_bar"] - 1) * bar_s
        # down before a quieter section begins, up only once a louder one has: never over yours on the way
        a, b = (edge - bar_s, edge) if s["db"] < prev["db"] else (edge, edge + bar_s)
        at += [max(at[-1], a), max(at[-1], b)]
        db += [prev["db"], s["db"]]
    g = 10.0 ** (np.interp(np.arange(len(y)) / float(sr), at, db) / 20.0)
    return (y * (g if y.ndim == 1 else g[:, None])).astype(y.dtype)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hypnomix levels", description="How far to turn an added part so it sits level with the "
                                 "song's own part, or a little under it. Measures only; no file is changed.")
    ap.add_argument("new", help="the added part (an audio file as long as the song, after its effects)")
    ap.add_argument("--beside", required=True, action="append", metavar="FILE", help="your own part it belongs beside (more than one: their sum)")
    ap.add_argument("--lead", metavar="FILE", help="the lead voice: the added part is kept clear of it")
    ap.add_argument("--under", type=float, default=UNDER_LU, help="how many dB under yours, 0 to 3 (default 2)")
    ap.add_argument("--json", action="store_true", help="print one JSON document")
    a = ap.parse_args(argv)
    if not 0 <= a.under <= 3:
        ap.error("--under is a number from 0 (level with your part) to 3 (3 dB under it)")

    def failed(why):
        print(json.dumps({"ok": False, "error": why}, ensure_ascii=False) if a.json else why, file=sys.stdout if a.json else sys.stderr)
        return 1
    import soundfile as sf
    got = {}
    for f in [a.new, *a.beside, *([a.lead] if a.lead else [])]:
        if not os.path.isfile(f):
            return failed(f"There is no file {f}")
        try:
            got[f] = sf.read(f, always_2d=True)
        except (OSError, RuntimeError):
            return failed(f"Can't read {f} as audio. WAV, AIFF, FLAC, MP3 and OGG files work.")
    bar_s = 2.0                                          # without a tempo: two-second steps
    bars = max(1, max(int(math.ceil(len(y) / sr / bar_s)) for y, sr in got.values()))
    prof = {f: profile(y[:, :2], sr, bar_s, bars) for f, (y, sr) in got.items()}
    parts = [{"role": "guitars", "name": "your part", "profile": prof[f]} for f in a.beside]
    if a.lead:
        parts.append({"role": "vocals", "name": "your voice", "profile": prof[a.lead]})
    r = place({"guitar": prof[a.new]}, parts, under=a.under).get("guitar")
    if r is None:
        return failed("The two never play together, so there is nothing to compare.")
    turn = round(r["gain_db"] + r["sections"][0]["db"], 1)
    if a.json:
        print(json.dumps({"ok": True, "gain_db": turn, "under_db": r["under_lu"], "held_for_voice_db": r["held_for_voice_db"]}))
    else:
        how = f"Turn it {'up' if turn > 0 else 'down'} {abs(turn):g} dB" if abs(turn) >= 0.5 else "Leave it where it is"
        print(f"{how}: then it plays {r['under_lu']:.1f} dB under your part"
              + (", lower than asked so the voice stays clear." if r["held_for_voice_db"] >= 0.5 else "."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
