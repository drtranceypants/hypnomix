"""The Review view's intake: a few plain-words questions before the scan, and "Train on my taste".

Intake answers (genre, polish, pitch, timing, loudness, vocal level, brightness, reference tracks, scan type) are
saved per song and remembered as the next song's defaults (the most common of the last five answers, so a default the
person keeps changing becomes their default). Each answer is mapped onto something the tools already have:

  pitch   Barely / Gentle / Firm       -> taste.tuning_amount 35 / 70 / 100  (where the Amount slider of a tuning fix starts)
  timing  Leave it / Tighten gently    -> taste.timing "off" / taste.timing_amount 75
  loudness Streaming / Loud / Dynamic  -> the mix check's target: -14 / -9 / -16 LUFS (true peak stays at the saved ceiling)
  polish  Keep it raw ... Radio polish -> where every fix's strength starts (50 / 70 / 85 / 100 %) and, in Simple mode,
                                          the pitch and timing answers the person did not give
  references                           -> `hypnomix scan --like` (the first one; needs the mix bounce)
  genre, vocal level, brightness,
  favorite artists                     -> style words in intake.json `notes`: part of the question when the Listener is asked
                                          (guided_review.listen_question)

The scan folder gets `intake.json`: the answers, the preference overlay (`prefs`) the Review reads for fix amounts, the
loudness `targets` the mix check reads, and the kept taste `anchors`. Nothing here changes a saved preference.

Train on my taste: Ableton sets go through `hypnomix.workflow.library.read_set` (the sets themselves, no audio) and
`hypnomix.workflow.taste.across`; finished songs (audio) through `hypnomix.session.profile` (measure). The result is a
short list of plain-language traits, each with a keep switch, saved under HYPNOMIX_HOME/review-taste.json. A kept trait
is an ANCHOR: a target moves half-way toward the person's own number (never past 2 LU / 2 dB from the default).
"""
import math
import os
import re
import threading
import time
from pathlib import Path

from hypnomix.core import atomic

SCAN_TYPES = ("quick_mix", "quick", "mastering")
POLISH = {                      # id: (label, start strength %, pitch, timing)
    "raw": ("Keep it raw", 50, "barely", "leave"),
    "light": ("Light touch", 70, "barely", "gentle"),
    "polished": ("Polished", 85, "gentle", "gentle"),
    "radio": ("Radio polish", 100, "firm", "gentle"),
}
PITCH = {"barely": 35, "gentle": 70, "firm": 100}                  # -> taste.tuning_amount
TIMING = ("leave", "gentle")                                      # leave -> taste.timing off; gentle -> amount 75
TIMING_AMOUNT = 75
LOUDNESS = {"streaming": -14.0, "loud": -9.0, "dynamic": -16.0}   # -> LUFS target
VOCAL = ("tucked", "balanced", "upfront")
BRIGHT = ("warm", "neutral", "bright")
VOCAL_WORDS = {"tucked": "vocals tucked into the mix", "balanced": "vocals balanced with the band",
               "upfront": "vocals up front"}
BRIGHT_WORDS = {"warm": "warm, softer top end", "neutral": "natural brightness", "bright": "bright, open top end"}
GENRES = ["Pop", "Rock", "Country / Folk", "Singer-songwriter / Ballad", "Hip-hop / R&B", "House / Dance",
          "Trance / Techno", "Drum & Bass", "Dubstep", "Ambient / Cinematic", "Jazz / Soul"]
RECENT = 5
AUDIO_EXT = {".wav", ".wave", ".aif", ".aiff", ".flac", ".mp3", ".ogg", ".m4a", ".aac"}
SET_EXT = {".als", ".rpp", ".ardour"}
DEFAULTS = dict(genre="", polish="light", pitch="gentle", timing="gentle", loudness="streaming", vocal="balanced",
                brightness="neutral", scan_type="quick_mix", work_with_me=False, references=[],
                pitch_amount=None, timing_amount=None, lufs=None, critic_rounds=3, favorite_artists="")
ENUMS = dict(polish=tuple(POLISH), pitch=tuple(PITCH), timing=TIMING, loudness=tuple(LOUDNESS), vocal=VOCAL,
             brightness=BRIGHT, scan_type=SCAN_TYPES)
REMEMBERED = ("polish", "pitch", "timing", "loudness", "vocal", "brightness", "scan_type", "work_with_me", "critic_rounds", "favorite_artists")


def home():
    return Path(os.environ.get("HYPNOMIX_HOME", "~/.hypnomix")).expanduser()


def store_path():
    return home() / "review-intake.json"


def taste_path():
    return home() / "review-taste.json"


def song_key(session):
    return re.sub(r"[^A-Za-z0-9._ -]+", "_", Path(str(session)).stem).strip()[:80] or "song"


_LOCK = threading.Lock()         # one read-change-write of a saved file at a time (two requests must not lose an answer)


def _num(v):
    """A real, finite number (not True / False, not NaN or infinity)."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _user_path(text):
    """The path a person gave, with ~ opened; a ~name that is not a user of this computer is a ValueError."""
    try:
        return Path(text).expanduser()
    except (RuntimeError, ValueError):
        raise ValueError(f"{text} is not there") from None


def _store():
    s = atomic.load_json(store_path(), {}, warn=False)
    if not isinstance(s, dict):
        return {}
    for k in ("songs", "recent"):       # a hand-edited or cut-off file: a part of the wrong shape counts as empty
        if k in s and not isinstance(s[k], dict):
            s[k] = {}
    return s


def _recent_vals(recent, field):
    """The recent answers saved for a field: only the ones that are still allowed values."""
    vals = recent.get(field) if isinstance(recent, dict) else None
    if not isinstance(vals, list):
        return []
    if field == "work_with_me":
        return [v for v in vals if isinstance(v, bool)]
    if field == "critic_rounds":
        return [int(v) for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool) and 1 <= int(v) <= 4]
    if field == "favorite_artists":
        return [v for v in vals if isinstance(v, str) and v.strip()]
    allowed = ENUMS.get(field, ())
    return [v for v in vals if isinstance(v, str) and v in allowed]


# ---------------------------------------------------------------- answers
def clean(raw):
    """Only the known fields, each checked; anything else is dropped. A value that is not allowed is a ValueError."""
    if not isinstance(raw, dict):
        raise ValueError("answers must be an object")
    out = {}
    for k, allowed in ENUMS.items():
        if raw.get(k) is not None:
            if raw[k] not in allowed:
                raise ValueError(f"{k} must be one of: {', '.join(allowed)}")
            out[k] = raw[k]
    if raw.get("genre") is not None:
        if not isinstance(raw["genre"], str):
            raise ValueError("genre must be text")
        out["genre"] = re.sub(r"\s+", " ", raw["genre"]).strip()[:60]
    if raw.get("favorite_artists") is not None:
        if not isinstance(raw["favorite_artists"], str):
            raise ValueError("favorite_artists must be text")
        out["favorite_artists"] = re.sub(r"\s+", " ", raw["favorite_artists"]).strip()[:180]
    if raw.get("work_with_me") is not None:
        out["work_with_me"] = raw["work_with_me"] is True
    if raw.get("references") is not None:
        refs = raw["references"]
        if not isinstance(refs, list) or len(refs) > 5 or not all(isinstance(r, str) for r in refs):
            raise ValueError("references must be a list of up to 5 audio files")
        good = []
        for r in refs:
            p = _user_path(r)
            if p.suffix.lower() not in AUDIO_EXT:
                raise ValueError(f"{p.name} is not an audio file the scan can compare with")
            if not p.is_file():
                raise ValueError(f"{p.name} is not there")
            good.append(str(p))
        out["references"] = good
    for k, lo, hi in (("pitch_amount", 0, 100), ("timing_amount", 0, 100), ("lufs", -40, -1), ("critic_rounds", 1, 4)):
        v = raw.get(k)
        if v is not None:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
                raise ValueError(f"{k} must be a number from {lo} to {hi}")
            out[k] = float(v) if k == "lufs" else int(round(v))
    return out


def _mode(vals, fallback):
    """The most common of the recent answers; a tie goes to the latest."""
    if not vals:
        return fallback
    best = max(set(vals), key=lambda x: (vals.count(x), len(vals) - 1 - vals[::-1].index(x)))
    return best


def remembered():
    """The defaults for a new song: per field the most common of the last answers, else the built-in one."""
    recent = _store().get("recent", {})
    d = dict(DEFAULTS)
    for k in REMEMBERED:
        d[k] = _mode(_recent_vals(recent, k), d[k])
    return d


GENRE_DEFAULTS = [      # (words in the genre, loudness, brightness): only pre-filled starting points the person can change
    (r"hip.?hop|trap|\brap\b|r&b", "loud", "neutral"),
    (r"ambient|cinematic|downtempo|classical|orchestral", "dynamic", "neutral"),
    (r"rock|metal|punk", "streaming", "neutral"),
    (r"folk|acoustic|country|singer|ballad|jazz|soul|blues", "dynamic", "warm"),
    (r"dubstep|drum ?(&|and) ?bass|dnb|house|dance|trance|techno|edm|electronic|club", "loud", "bright"),
    (r"pop", "streaming", "neutral"),
]


def genre_suggestion(genre):
    """{loudness, brightness} that usually suit this genre ({} when the genre is not recognised)."""
    g = genre.lower() if isinstance(genre, str) else ""
    for pat, loud, bright in GENRE_DEFAULTS:
        if re.search(pat, g):
            return dict(loudness=loud, brightness=bright)
    return {}


def _habit(field, strong=3):
    """The person's own most common recent answer for a field when it is clearly a habit (3 of the last 5), else None."""
    vals = _recent_vals(_store().get("recent", {}), field)
    if not vals:
        return None
    best = _mode(vals, None)
    return best if vals.count(best) >= strong else None


def prefilled(session, guess=""):
    """What the intake shows for this song: its own saved answers, over the genre's usual loudness and brightness
    (unless the person has a clear habit of their own), over the remembered defaults."""
    a = remembered()
    mine = _store().get("songs", {}).get(song_key(session))
    if not isinstance(mine, dict):
        mine = None
    own_genre = mine.get("genre") if mine else None
    sug = genre_suggestion((own_genre if isinstance(own_genre, str) else "") or guess)
    for k, v in sug.items():
        if _habit(k) is None and not (mine is not None and k in mine):
            a[k] = v
    if mine is not None:
        for k, v in mine.items():                   # field by field: one saved answer that is no longer allowed
            if k == "references":                   # (or a reference that has moved) must not drop the rest
                continue
            try:
                a.update(clean({k: v}))
            except ValueError:
                pass
        refs = mine.get("references")
        a["references"] = [r for r in (refs if isinstance(refs, list) else []) if isinstance(r, str) and Path(r).is_file()]
    return a


def resolve(answers, simple=False):
    """The full answer set for a scan: given fields, else the polish preset (Simple), else the remembered default."""
    a = remembered()
    given = clean(answers)
    for k, v in genre_suggestion(given.get("genre")).items():       # the genre's usual loudness / brightness, unless the
        if k not in given and _habit(k) is None:                    # person answered, or has a habit of their own
            a[k] = v
    if simple:
        pre = POLISH[given.get("polish") or a["polish"]]
        for k, v in (("pitch", pre[2]), ("timing", pre[3])):
            if k not in given:
                a[k] = v
        if "scan_type" not in given:
            a["scan_type"] = "mastering"            # "release-ready" is the full scan; Advanced can pick a faster one
    a.update(given)
    a.setdefault("references", [])
    return a


def save(session, answers, simple=False):
    """Remember the answers for this song and for the next one. Returns the full set."""
    full = resolve(answers, simple)
    given = clean(answers)
    with _LOCK:
        s = _store()
        s.setdefault("songs", {})[song_key(session)] = dict(full, saved=time.time())
        recent = s.setdefault("recent", {})
        for k in REMEMBERED:
            if k in given:                  # only what the person answered (Simple mode's presets are not answers)
                recent[k] = _recent_vals(recent, k)[-(RECENT - 1):] + [full[k]]
        atomic.write_json(store_path(), s)
    return full


# ---------------------------------------------------------------- genre guess
def guess_genre(session):
    """(genre text, why) from the session, or ("", "") when nothing can be guessed. Only ever shown as a question."""
    try:
        from hypnomix.workflow import library as L
        p = Path(str(session))
        if p.suffix.lower() == ".als" and p.is_file():
            g = L.read_set(p).get("genre_guess") or {}
            return g.get("guess", ""), g.get("why", "")
        from hypnomix import project as PJ
        proj = PJ.load(p)
        roles = {}
        for t in proj.tracks:
            if getattr(t, "kind", "") not in ("audio", "midi"):
                continue
            n = t.name.lower()
            r = ("lead" if re.search(r"lead|vox|vocal", n) and not re.search(r"harm|back|bv", n) else
                 "harmony" if re.search(r"harm|backing|bv\b", n) else
                 "drums" if re.search(r"drum|kick|snare|hat|perc", n) else
                 "bass" if "bass" in n else
                 "keys/guitar/synth" if re.search(r"key|piano|gtr|guitar|synth|pad|organ", n) else "other")
            roles[r] = roles.get(r, 0) + 1
        g = L.guess_genre(dict(tempo=float(proj.music_tempo or 120), roles=roles, instruments=[], plugins=[], samples={},
                               drum_racks=0))
        return g["guess"], g["why"]
    except Exception:
        return "", ""


# ---------------------------------------------------------------- answers -> the tools' own options
def anchors():
    """The kept taste traits for the tools: {key: {median, lo, hi}} or {key: {sub: {median, lo, hi}}}."""
    t = atomic.load_json(taste_path(), {}, warn=False)
    if not isinstance(t, dict):
        return {}
    out, kept = {}, _kept(t)
    for tr in _traits(t):
        key, val = tr.get("key"), tr.get("value")
        if not (kept.get(tr["id"], True) and isinstance(key, str) and key and _num(val)):
            continue                                  # a target only ever moves toward a real number
        v = dict(median=val, lo=tr["lo"] if _num(tr.get("lo")) else val, hi=tr["hi"] if _num(tr.get("hi")) else val)
        if isinstance(tr.get("sub"), str):
            slot = out.get(key)
            if not isinstance(slot, dict) or "median" in slot:
                slot = out[key] = {}
            slot[tr["sub"]] = v
        else:
            out[key] = v
    return out


def toward(default, own, limit=2.0, lo=None, hi=None):
    """A target moved toward the person's own range: unchanged when it is already inside [lo, hi]; else half-way to the
    nearest edge (with no range: to their median), never more than `limit` from the default and never past that edge."""
    from hypnomix.workflow.intake import toward_range
    if lo is not None and hi is not None:
        return round(toward_range(default, lo, hi, 0.5, limit), 1)
    return round(default + max(-limit, min(limit, (own - default) / 2.0)), 1)


def derive(a):
    """What the scan folder's intake.json carries besides the answers."""
    pre = POLISH[a["polish"]]
    prefs = {"taste": {"tuning_amount": a["pitch_amount"] if a.get("pitch_amount") is not None else PITCH[a["pitch"]]}}
    if a["timing"] == "leave":
        prefs["taste"]["timing"] = "off"
    else:
        prefs["taste"]["timing_amount"] = a["timing_amount"] if a.get("timing_amount") is not None else TIMING_AMOUNT
    an = anchors()
    lufs = a["lufs"] if a.get("lufs") is not None else LOUDNESS[a["loudness"]]
    own = an.get("lufs")
    if isinstance(own, dict) and _num(own.get("median")):
        lufs = toward(lufs, own["median"], lo=own.get("lo"), hi=own.get("hi"))
    notes = [VOCAL_WORDS[a["vocal"]], BRIGHT_WORDS[a["brightness"]]] + ([a["genre"]] if a.get("genre") else [])
    if a.get("favorite_artists"):
        notes.append(f"favorite artists / references: {a['favorite_artists']}")
    return dict(prefs=prefs, targets={"lufs": lufs}, strength=pre[1], notes=notes, anchors=an)


def write_intake(d, a, simple=False):
    """intake.json into the scan folder; returns the derived part."""
    der = derive(a)
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    atomic.write_json(d / "intake.json", dict(answers=a, simple=bool(simple), when=time.time(), **der))
    return der


def read_intake(d):
    x = atomic.load_json(Path(d) / "intake.json", {}, warn=False)
    return x if isinstance(x, dict) else {}


def prefs_for(d):
    """The saved preferences with this scan's intake laid over them (for fix amounts); None when it has no intake."""
    ov = read_intake(d).get("prefs")
    if not isinstance(ov, dict):
        return None
    import copy
    from hypnomix.workflow import prefs as P
    base = copy.deepcopy(P.load())
    for sect, vals in ov.items():
        if isinstance(vals, dict):
            base.setdefault(sect, {})
            if isinstance(base[sect], dict):
                base[sect].update(vals)
    return base


def scan_targets(od):
    """The loudness target this scan was asked for ({} when it has none); read by the mix check."""
    t = read_intake(od).get("targets")
    return {k: float(v) for k, v in t.items() if _num(v)} if isinstance(t, dict) else {}


def scan_args(a, need_mix):
    """Extra `hypnomix scan` arguments for these answers (existing options only)."""
    argv = []
    refs = [r for r in (a.get("references") or []) if isinstance(r, str) and Path(r).is_file()]
    if refs and need_mix:
        argv += ["--like", refs[0]]
    return argv


# ---------------------------------------------------------------- train on my taste
KIND_WORDS = {"harmony": "harmonies", "drums": "drums", "bass": "bass", "keys/guitar/synth": "keys and guitars",
              "strings/other": "strings and other parts", "lead": "lead vocals"}
ROUND = lambda x: int(round(x))


def traits_from(prof, audio):
    """Plain-language traits from a taste profile (workflow.taste.across) and an audio profile (session.profile).
    Each: id, group, text, key/sub/value (what a tool may anchor on)."""
    out = []

    def add(i, group, text, key=None, sub=None, value=None, rng=None):
        t = dict(id=i, group=group, text=text, key=key, sub=sub, value=value)
        if rng and rng[0] is not None and rng[1] is not None:
            t.update(lo=rng[0], hi=rng[1])            # the person's own range: what a tool may move a default toward
        out.append(t)

    lh = lambda x: (x.get("low"), x.get("high"))      # a taste summary's range across songs
    for k, x in (prof or {}).get("level_vs_lead", {}).items():
        if not x:
            continue
        m, w = x["median"], KIND_WORDS.get(k, k)
        if abs(m) < 0.75:
            add(f"level:{k}", "Levels", f"Your {w} sit level with your lead vocal.", "level_vs_lead", k, m, lh(x))
        else:
            add(f"level:{k}", "Levels", f"Your {w} sit about {abs(m):.0f} dB {'above' if m > 0 else 'below'} your lead vocal.",
                "level_vs_lead", k, m, lh(x))
    for k, x in (prof or {}).get("pan_width", {}).items():
        if not x or k == "lead":
            continue
        w = KIND_WORDS.get(k, k)
        if x["median"] >= 0.5:
            add(f"pan:{k}", "Space", f"You pan {w} wide.", "pan_width", k, x["median"], lh(x))
        elif x["median"] <= 0.05:
            add(f"pan:{k}", "Space", f"You keep {w} in the centre.", "pan_width", k, x["median"], lh(x))
        else:
            add(f"pan:{k}", "Space", f"You pan {w} a little off centre.", "pan_width", k, x["median"], lh(x))
    for k in ("lead", "harmony"):
        x = (prof or {}).get("reverb_send_db", {}).get(k)
        if x and x["median"] > -60:
            add(f"reverb:{k}", "Ambience", f"Your {KIND_WORDS.get(k, k)} get a reverb send around {x['median']:+.0f} dB.",
                "reverb_send_db", k, x["median"], lh(x))
    x = (prof or {}).get("harmony_timing_ms")
    if x:
        feel = "tight" if x["median"] < 25 else "loose and natural"
        add("harmony_timing", "Vocals", f"Your harmonies follow the lead within about {x['median']:.0f} ms, {feel}.",
            "harmony_timing_ms", None, x["median"], lh(x))
    main = (prof or {}).get("main_chain") or []
    if main:
        add("main_chain", "Chains", "On the master you reach for " + ", ".join(d for d, _ in main[:3]) + ".")
    a = audio or {}

    def med(k):
        v = a.get(k)
        m = v.get("median") if isinstance(v, dict) else None
        return m if _num(m) else None                 # a silent song measures as -infinity or NaN: no trait from that

    def iqr(k):
        v = a.get(k)
        return (v.get("p25"), v.get("p75")) if isinstance(v, dict) else None
    if med("integrated_lufs") is not None:
        add("lufs", "Loudness", f"Your finished songs land around {med('integrated_lufs'):.0f} LUFS.", "lufs", None, med("integrated_lufs"), iqr("integrated_lufs"))
    if med("true_peak_dbtp") is not None:
        add("true_peak", "Loudness", f"You leave about {abs(med('true_peak_dbtp')):.1f} dB of true-peak headroom.",
            "true_peak", None, med("true_peak_dbtp"), iqr("true_peak_dbtp"))
    if med("crest_factor_db") is not None:
        c = med("crest_factor_db")
        add("crest", "Dynamics", f"Your mixes keep a {'punchy' if c >= 12 else 'moderate' if c >= 9 else 'dense'} dynamic range (crest about {c:.0f} dB).",
            "crest_factor_db", None, c, iqr("crest_factor_db"))
    if med("spectral_centroid_hz") is not None:
        add("tone", "Tone", f"Your songs centre their tone around {ROUND(med('spectral_centroid_hz')):d} Hz.",
            "spectral_centroid_hz", None, med("spectral_centroid_hz"), iqr("spectral_centroid_hz"))
    if med("side_to_mid_db") is not None:
        s = med("side_to_mid_db")
        add("width", "Space", f"Your mixes are {'wide' if s > -8 else 'moderately wide' if s > -14 else 'narrow'} (sides {s:+.0f} dB against the middle).",
            "side_to_mid_db", None, s, iqr("side_to_mid_db"))
    return out


def _kind_of_name(name):
    """The taste kind of a track from its name, or None (a part that is not one of the kinds taste.py counts)."""
    n = name.lower()
    if re.search(r"harm|backing|\bbv\b|choir|double|stack", n):
        return "harmony"
    if re.search(r"lead|\bvox\b|vocal|voice|sing", n):
        return "lead"
    if re.search(r"drum|kick|snare|\bhat|perc|\btom|cymbal|\boh\b", n):
        return "drums"
    if re.search(r"bass|\b808\b|\bsub\b", n):
        return "bass"
    if re.search(r"key|piano|gtr|guitar|synth|pad|organ|pluck|rhodes", n):
        return "keys/guitar/synth"
    if re.search(r"string|violin|cello|brass|horn|\bfx\b", n):
        return "strings/other"
    return None


def taste_song_from_project(path):
    """A taste summary (the shape workflow.taste.song returns) from a REAPER project or HypnoDAW session, read
    through the shared project model: fader, pan and plug-in names per kind of track. Sends are not in that model, so
    reverb and delay come only from reverb / delay plug-ins on the tracks. Tracks are sorted into kinds by their names."""
    import collections
    import math
    import statistics
    from hypnomix import project as PJ
    p = PJ.load(path)
    db = lambda lin: 20 * math.log10(lin) if lin and lin > 1e-6 else -70.0
    rows = []
    for t in p.tracks:
        if getattr(t, "kind", "") not in ("audio", "midi") or t.muted:
            continue
        k = _kind_of_name(t.name)
        if k is None:
            continue
        names = [d.name for d in t.devices]
        rows.append(dict(kind=k, fader=db(t.volume), pan=float(t.pan), chain=names,
                         rev=any(re.search(r"reverb|verb", n, re.I) for n in names),
                         dly=any(re.search(r"delay|echo", n, re.I) for n in names), env=bool(t.envelopes),
                         comped=bool(getattr(t, "take_lanes", None) and t.comped)))
    lead = [r for r in rows if r["kind"] == "lead"]
    if not lead:
        return dict(song=Path(path).stem, skipped="no lead vocal found by track names")
    by = collections.defaultdict(list)
    for r in rows:
        by[r["kind"]].append(r)
    med = lambda xs: round(float(statistics.median(xs)), 2)
    lead_db = med([r["fader"] for r in lead])
    master = next((t for t in p.tracks if getattr(t, "kind", "") == "master"), None)
    out = dict(song=Path(path).stem, tempo=round(float(p.music_tempo or 120), 1), parts={k: len(v) for k, v in by.items()},
               returns=[], main_chain=[d.name for d in master.devices] if master else [], return_chains={})
    out["level_vs_lead"] = {k: round(med([r["fader"] for r in v]) - lead_db, 1) for k, v in by.items() if k != "lead"}
    out["pan_width"] = {k: round(med([abs(r["pan"]) for r in v]), 2) for k, v in by.items()}
    out["hard_panned"] = {k: round(sum(abs(r["pan"]) >= 0.8 for r in v) / len(v), 2) for k, v in by.items()}
    hp = [r["pan"] for r in by.get("harmony", [])]
    out["harmony_spread"] = round(max(hp) - min(hp), 2) if len(hp) >= 2 else None
    out["reverb_send_db"], out["delay_send_db"] = {}, {}
    out["chains"] = {k: collections.Counter(n for r in v for n in r["chain"]).most_common(6) for k, v in by.items()}
    out["insert_reverb"] = {k: round(sum(r["rev"] for r in v) / len(v), 2) for k, v in by.items()}
    out["insert_delay"] = {k: round(sum(r["dly"] for r in v) / len(v), 2) for k, v in by.items()}
    out["automated_tracks"] = {k: round(sum(r["env"] for r in v) / len(v), 2) for k, v in by.items()}
    voc = by.get("lead", []) + by.get("harmony", [])
    out["vocals_comped"] = round(sum(r["comped"] for r in voc) / len(voc), 2) if voc else None
    out["vocal_warp_modes"] = {}
    out["harmony_timing_ms"] = None
    return out


def train_state():
    t = atomic.load_json(taste_path(), {}, warn=False)
    return t if isinstance(t, dict) else {}


def _traits(t):
    """The saved traits that are whole (an object with a text id); a hand-edited or cut-off file gives fewer, not a crash."""
    tr = t.get("traits") if isinstance(t, dict) else None
    return [x for x in (tr if isinstance(tr, list) else []) if isinstance(x, dict) and isinstance(x.get("id"), str)]


def _kept(t):
    k = t.get("kept") if isinstance(t, dict) else None
    return k if isinstance(k, dict) else {}


def taste_view():
    t = train_state()
    kept, traits = _kept(t), _traits(t)
    lst = lambda v: v if isinstance(v, list) else []
    return dict(trained=bool(traits), when=t.get("when"), sources=lst(t.get("sources")), skipped=lst(t.get("skipped")),
                traits=[dict(id=x["id"], group=str(x.get("group") or ""), text=str(x.get("text") or ""),
                             kept=bool(kept.get(x["id"], True))) for x in traits])


def set_kept(kept):
    if not isinstance(kept, dict) or not all(isinstance(k, str) and isinstance(v, bool) for k, v in kept.items()):
        raise ValueError("kept must map a trait id to true or false")
    with _LOCK:
        t = train_state()
        ids = {x["id"] for x in _traits(t)}
        if not ids:
            raise ValueError("train on your taste first")
        t["kept"] = dict(_kept(t), **{k: v for k, v in kept.items() if k in ids})
        atomic.write_json(taste_path(), t)
    return taste_view()


def forget_taste():
    try:
        taste_path().unlink()
    except FileNotFoundError:
        pass


def clean_taste_files(files):
    if not isinstance(files, list) or not files or len(files) > 40 or not all(isinstance(f, str) for f in files):
        raise ValueError("files must be a list of 1 to 40 project files or songs")
    sets, audio = [], []
    for f in files:
        p = _user_path(f)
        if not p.is_file() and not (p.suffix.lower() == ".ardour" and p.exists()):
            raise ValueError(f"{p.name} is not there")
        ext = p.suffix.lower()
        if ext in SET_EXT:
            sets.append(p)
        elif ext in AUDIO_EXT:
            audio.append(p)
        else:
            raise ValueError(f"{p.name}: give a project (.als, .rpp, .ardour) or a finished song (audio)")
    return sets, audio


def start_training(srv, files):
    """Run the training as one job (progress in GET /api/job); the result is saved when the last step ends."""
    sets, audio = clean_taste_files(files)
    songs, rows, skipped = [], {}, []

    def read_set(p):
        def go():
            if p.suffix.lower() != ".als":
                try:
                    s = taste_song_from_project(p)
                except Exception as e:
                    s = dict(skipped=f"could not be read ({type(e).__name__})")
                if s.get("skipped"):
                    skipped.append(f"{p.name}: {s['skipped']}")
                    srv.JOB["log"].append(f"skipped {p.name}: {s['skipped']}")
                    return
                songs.append(s)
                srv.JOB["log"].append(f"read {p.name} (faders, pans and plug-ins; sends are not read from this kind of project)")
                return
            from hypnomix.workflow import library as L
            s = (L.read_set(p) or {}).get("taste") or {}
            if s.get("skipped"):
                skipped.append(f"{p.name}: {s['skipped']}")
                srv.JOB["log"].append(f"skipped {p.name}: {s['skipped']}")
                return
            songs.append(s)
            srv.JOB["log"].append(f"read {p.name}")
        return go

    def measure(p):
        def go():
            from hypnomix.ears.measure import measure as M
            from hypnomix.session import profile as PR
            rows[p.stem] = PR.audio_metrics(M(p))
            srv.JOB["log"].append(f"measured {p.name}")
        return go

    def finish():
        from hypnomix.session import profile as PR
        from hypnomix.workflow import taste as T
        prof = T.across(songs) if songs else None
        keys = list(dict.fromkeys(k for r in rows.values() for k in r))      # every measure, whichever song has it
        audio_prof = {k: PR.stats([r[k] for r in rows.values() if _num(r.get(k))]) for k in keys} if rows else None
        traits = traits_from(prof, audio_prof)
        if not traits:
            raise RuntimeError("nothing could be read from those files" + (": " + "; ".join(skipped) if skipped else ""))
        with _LOCK:                                   # a keep switch flipped while this ran is not lost
            old = _kept(train_state())
            atomic.write_json(taste_path(), dict(
                when=time.time(), sources=[p.name for p in sets + audio], skipped=skipped, traits=traits,
                kept={t["id"]: bool(old.get(t["id"], True)) for t in traits}))
        srv.JOB["log"].append(f"found {len(traits)} traits of your taste")
    steps = ([(f"Reading {p.name}", read_set(p), False) for p in sets]
             + [(f"Measuring {p.name}", measure(p), False) for p in audio]
             + [("Working out your traits", finish, True)])
    srv.run_job("taste", "Train on my taste", steps, str(home()))
    return {"job": srv.JOB["id"], "files": len(sets) + len(audio)}
