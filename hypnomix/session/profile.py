#!/usr/bin/env python3
"""Your sound, as numbers: build a style profile from finished songs you like (yours or references).

Every other tool can compare against it: `loop` flags a take outside your usual range,
`audit` compares a bounce with it, `automix` and `master` can aim at it instead of generic targets.

Usage:
    hypnomix profile build song1.wav song2.wav … [--sets a.als b.als …] [--name mine]
    hypnomix profile show

Writes ~/.hypnomix/profile.json and profile.md (set HYPNOMIX_HOME to change). Five or more songs give useful ranges.
"""
import argparse, json, math, statistics as st, sys
from collections import Counter
from pathlib import Path

from hypnomix.core.paths import PROFILE


def _number(x):
    """x when it is a real, finite number, else None (None, text, NaN and the infinities are "not measured")."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        try:
            x = float(x)                    # a numpy number
        except (TypeError, ValueError):
            return None
    return x if math.isfinite(x) else None


def _finite(o):
    """`o` with every number that is not finite replaced by null, so the profile is JSON any program can read."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _finite(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_finite(v) for v in o]
    return o


def stats(xs):
    # only real numbers: one NaN would make every range NaN (and the file invalid JSON), and a silent song's
    # -inf would become every range's minimum
    xs = sorted(x for x in (_number(x) for x in xs) if x is not None)
    if not xs:
        return None
    q = lambda p: xs[min(len(xs) - 1, max(0, round(p * (len(xs) - 1))))]
    return {"median": round(st.median(xs), 2), "p25": round(q(.25), 2), "p75": round(q(.75), 2),
            "min": round(xs[0], 2), "max": round(xs[-1], 2), "n": len(xs)}


def audio_metrics(m):
    """The numbers a profile keeps, from one `measure()` result. A value that could not be measured is None (a song
    too short for a short-term loudness spread, a mono file's stereo numbers, a loudness ffmpeg could not give),
    never a crash and never NaN."""
    f = m.get("ffmpeg") or {}
    st_range = m.get("short_term_p10_p95")
    lo, hi = (_number(st_range[0]), _number(st_range[1])) if isinstance(st_range, (list, tuple)) and len(st_range) == 2 \
        else (None, None)
    out = {"integrated_lufs": f.get("integrated_lufs"), "true_peak_dbtp": f.get("true_peak_dbtp"),
           "lra_lu": f.get("lra_lu"), "crest_factor_db": m.get("crest_factor_db"),
           "spectral_centroid_hz": m.get("spectral_centroid_hz"), "rolloff_85_hz": m.get("rolloff_85_hz"),
           "side_to_mid_db": m.get("stereo_side_to_mid_db"), "lr_correlation": m.get("lr_correlation"),
           "lr_corr_below_150hz": m.get("lr_correlation_below_150hz"), "duration_s": m.get("duration_s"),
           "short_term_spread_lu": hi - lo if lo is not None and hi is not None else None,
           **{f"band_{k}": v for k, v in (m.get("band_energy_db") or {}).items()}}
    return {k: _number(v) for k, v in out.items()}


def profile_ranges(path=PROFILE):
    """{metric: {p25, median, p75, …}} from the saved profile, or {} if there is none yet."""
    p = Path(path)
    if not p.exists():
        return {}
    return {k: v for k, v in json.loads(p.read_text(encoding="utf-8"))["audio"].items() if isinstance(v, dict)}


def saved_ranges(path=PROFILE):
    """`profile_ranges`, for the commands that only show the ranges beside their own numbers (`loop`, `audit`): a
    profile that is cut short or is no longer a profile is said once and treated as none, so the command still runs."""
    try:
        return profile_ranges(path)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        print("your profile could not be read, so your own ranges are left out "
              "(`hypnomix profile build ...` makes a new one)", file=sys.stderr)
        return {}


def build(files, sets=(), name="mine", out=PROFILE):
    from hypnomix.ears.measure import measure
    rows = {}
    for f in files:
        print(f"measuring {Path(f).name} …", file=sys.stderr)
        key, n = Path(f).stem, 1
        while key in rows:                  # two songs with one file name (in two folders) both count
            n += 1
            key = f"{Path(f).stem} ({n})"
        rows[key] = audio_metrics(measure(Path(f)))
    if not rows:
        sys.exit("no songs to build a profile from: hypnomix profile build song1.wav song2.wav …")
    keys = list(dict.fromkeys(k for r in rows.values() for k in r))
    prof = {"name": name, "songs": sorted(rows), "audio": {k: stats([r.get(k) for r in rows.values()]) for k in keys},
            "per_song": rows}
    if sets:
        from hypnomix.session.miner import mine
        sess = [mine(Path(s)) for s in sets]
        dev = Counter()
        faders, sends = [], []
        for s in sess:
            dev.update({k.replace(" (off)", "") for k in s["device_counts"]})
            mix = [t for t in s["tracks"] if t["type"] in ("Audio", "Midi") and not t["muted"]]
            faders += [t["volume_db"] for t in mix]
            sends += [t["sends_db"][0] for t in mix
                      if t["sends_db"] and _number(t["sends_db"][0]) is not None and t["sends_db"][0] > -60]
        prof["sessions"] = {
            "sets": [s["name"] for s in sess], "tempo": {s["name"]: round(s["tempo"], 2) for s in sess},
            "track_count": stats([len(s["tracks"]) for s in sess]), "fader_db": stats(faders),
            "send_a_db_when_used": stats(sends), "devices_by_set_count": dict(dev.most_common(60)),
            "master_chains": {s["name"]: [d for d in s["master_chain"] if not d.startswith(">")] for s in sess}}
    from hypnomix.core import atomic
    out = Path(out); out.parent.mkdir(parents=True, exist_ok=True)
    # whole or not at all: every other command reads this file, so a build that stops halfway keeps the old profile
    atomic.write_text(out, json.dumps(_finite(prof), indent=2), only_if_json=True)
    atomic.write_text(out.with_suffix(".md"), to_markdown(prof), backup=False)
    return out


def to_markdown(prof):
    lines = [f"# Profile: {prof['name']}", "", f"{len(prof['songs'])} songs: {', '.join(prof['songs'])}", "",
             "| metric | p25 | median | p75 |", "|---|---|---|---|"]
    for k, v in prof["audio"].items():
        if v:
            lines.append(f"| {k} | {v['p25']} | {v['median']} | {v['p75']} |")
    if "sessions" in prof:
        s = prof["sessions"]
        lines += ["", "## Sessions", f"Typical fader: {s['fader_db']}", "",
                  "Devices you reach for: " + ", ".join(list(s["devices_by_set_count"])[:20])]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(prog="hypnomix profile", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build"); b.add_argument("files", nargs="+"); b.add_argument("--sets", nargs="*", default=[])
    b.add_argument("--name", default="mine"); b.add_argument("--out", default=str(PROFILE))
    sub.add_parser("show")
    a = ap.parse_args()
    if a.cmd == "build":
        print(build(a.files, a.sets, a.name, a.out))
    else:
        md = PROFILE.with_suffix(".md")
        try:
            text = md.read_text(encoding="utf-8", errors="replace") if md.exists() else None
        except OSError as e:
            sys.exit(f"can't read {md}: {e.strerror or e}")
        print(text if text is not None else "no profile yet: hypnomix profile build song1.wav song2.wav …")


if __name__ == "__main__":
    main()
