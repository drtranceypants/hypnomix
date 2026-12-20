"""Quick Mix & Master: the HypnoMix plug-ins worth adding to each track and to Main, each one a tick the person can
clear before Apply puts the rest into the open HypnoMix Studio session (hypnomix/app/dawreview.py serves these routes).

  recommendations(srv, d, source)   -> {tracks: [{track, engine_track, role, plugins: [{id, name, why, settings,
                                       checked}]}], master: {...same...} | None, count, applied}
  save_unchecked(d, items)          the ticks that were cleared, kept in the scan folder (recs-state.json) so a
                                    reload or a rescan of the same scan folder shows them as the person left them
  apply(srv, body)                  adds the ticked plug-ins to the running session: a snapshot first, then each
                                    plug-in before the fader (EQ, then compressor, then de-esser; on Main EQ, compressor,
                                    then the limiter last), at gentle settings; the steps that undo it are kept
                                    (recs-applied.json) so one click takes all of them away again
  undo(srv, body)                   removes what the last Apply added

The HypnoMix plug-ins built from native/ (HypnoChannel on instruments, HypnoVocal on vocals, HypnoMaster on Main) are
offered too, but only when the engine lists them as installed (or, with no engine running, when their bundle is in
the Plug-Ins folders). Where the Hypno strip is offered the stock EQ/compressor/de-esser for that track are not
(no stacking). HypnoMaster starts unticked. A track carrying the A/B twin marker (hypnomix-ab="A") never gets
anything: only the fixed (B) tracks do.

Only HypnoMix's own plug-ins and the ones HypnoMix Studio ships with are offered: the advice comes from
hypnomix/session/plugrecs.py (what each track's role and the scan call for, minus what a switched-on device on the
track already does), and each open job is answered with the in-house plug-in that does it. Nothing here touches the
person's own plug-ins, and a plug-in already on the track is never added a second time.
"""
import os
import re
import time
from pathlib import Path

STATE_FILE = "recs-state.json"            # {"unchecked": [{"track": ..., "id": ...}], "ticked": [...] (the ones that start cleared)}
APPLIED_FILE = "recs-applied.json"        # what the last Apply added, with the steps that undo it

# job -> the in-house plug-in that answers it. `pid` is the id the engine adds it by; `match` finds one already on a
# track; `values` are the gentle starting settings by control label (a control this engine lacks is simply skipped).
CATALOGUE = {
    "eq": dict(id="studio-eq", name="Studio EQ", pid="lv2:urn:ardour:a-eq", match=("ace eq", "a-eq", "hypnomix eq", "eq8"),
               what="a 4-band EQ"),
    "compressor": dict(id="studio-compressor", name="Studio Compressor", pid="lv2:urn:ardour:a-comp#stereo",
                       match=("ace compressor", "a-comp", "hypnomix compressor"), what="a compressor"),
    "deess": dict(id="hypnomix-deesser", name="HypnoMix De-esser", pid="lv2:urn:hypnomix:deess",
                  match=("hypnomix de-ess", "hypnomix deess", "hx-deess", "urn:hypnomix:deess"), what="a de-esser"),
    "limiter": dict(id="hypnomix-limiter", name="HypnoMix Limiter", pid="lv2:urn:hypnomix:limiter",
                    match=("hypnomix limiter", "hx-limiter", "urn:hypnomix:limiter"), what="a limiter"),
    "saturator": dict(id="hypnomix-saturator", name="HypnoMix Saturator", pid="lv2:urn:hypnomix:saturator",
                      match=("hypnomix saturator", "hx-saturator", "urn:hypnomix:saturator"), what="a saturator"),
    "utility": dict(id="hypnomix-utility", name="HypnoMix Utility", pid="lv2:urn:hypnomix:utility",
                    match=("hypnomix utility", "hx-utility", "urn:hypnomix:utility"), what="a utility"),
}
# What the engine ships was checked in its LV2 sources (hx-saturator, hx-utility, hx-deess, hx-limiter, hx-multiband,
# hx-filter, hx-chorus, hx-reverb, ...). There is no insertable de-hiss, smooth or Entrancer there (those are tools or
# a Live device), so a hiss finding stays advice in the report and is not offered as a ticked plug-in.
# The in-house plug-ins that are offered only when installed (engine id from the engine's own list). `bundle` is the
# file name of a plug-in built from native/ (native/plugins.json) or, for the engine's own LV2 ones, the `uid`.
# `covers` are the stock jobs it already does (left out of that track's card); `default_on` False: the tick starts cleared.
# Never offered at all (instruments or creative effects): HypnoBass, HypnoJam, HypnoBoard, The Hypnotizer, synths,
# samplers, looper, vocoder, shifter, tuner.
NATIVE = {
    "strip": dict(id="hypnochannel", name="HypnoChannel", bundle="HypnoChannel", match=("hypnochannel",),
                  covers=("eq", "compressor"), default_on=True),
    "vocal": dict(id="hypnovocal", name="HypnoVocal", bundle="HypnoVocal", match=("hypnovocal",),
                  covers=("eq", "compressor", "deess"), default_on=True),
    "harmony": dict(id="hypnoharmony", name="HypnoHarmony", bundle="HypnoHarmony", match=("hypnoharmony",),
                    covers=(), default_on=False),
    "meter": dict(id="hypnobalance", name="HypnoBalance", bundle="HypnoBalance", match=("hypnobalance",),
                  covers=(), default_on=True),
    "master": dict(id="hypnomaster", name="HypnoMaster", bundle="HypnoMaster", match=("hypnomaster", "com.hypnomix.master"),
                   covers=(), default_on=False),
    "eq8": dict(id="hypnomix-eq8", name="HypnoMix EQ Eight", bundle="urn:hypnomix:eq8", uid="urn:hypnomix:eq8",
                match=("eq eight", "hypnomix eq8", "urn:hypnomix:eq8"), covers=("eq",), default_on=True),
    "drumbuss": dict(id="hypnomix-drumbuss", name="HypnoMix Drum Buss", bundle="urn:hypnomix:drumbuss", uid="urn:hypnomix:drumbuss",
                     match=("drum buss", "drumbuss"), covers=(), default_on=True),
    "multiband": dict(id="hypnomix-multiband", name="HypnoMix Multiband", bundle="urn:hypnomix:multiband", uid="urn:hypnomix:multiband",
                      match=("hypnomix multiband", "hx-multiband", "urn:hypnomix:multiband"), covers=(), default_on=True),
}
ORDER = ("meter", "strip", "vocal", "eq8", "eq", "saturator", "compressor", "deess", "drumbuss", "multiband", "utility",
         "harmony", "master", "limiter")      # the signal flow: meter, strip, tone, level, S sounds, then the ceiling last
LOW_END = re.compile(r"low.?end|\bbass\b|\bsub\b|mud|boom|rumble|\bboxy\b|\blows?\b", re.I)
TONAL = re.compile(r"tonal|balance|tilt|muddy|harsh|bright|dull|thin|boomy|too much (low|high|bass)|\bEQ\b|spectr", re.I)
DRUM_BUS = re.compile(r"\b(kick|snare|drums?|drum bus|bus|group)\b", re.I)
# role -> the in-house chain, in the order the plug-ins go on the track. Steps are plain data:
#   job     what to add (a NATIVE key, or a stock-catalogue job such as the in-house saturator)
#   on      False: the tick starts cleared            tick_if: a finding on the track that turns the tick on
#   only    a role (or "lead vocal") the step is for  name: a track-name pattern the step is for
#   finding: offered only when a finding on the track matches            unless: skip when this job is already there
#   fallback: used when `job` is not installed
ROLE_CHAINS = {
    "vocal": [dict(job="vocal", fallback="strip"), dict(job="harmony", only="lead vocal", on=False)],
    "drums": [dict(job="strip"), dict(job="drumbuss", name=DRUM_BUS), dict(job="saturator", on=False)],
    "bass": [dict(job="strip"), dict(job="saturator"), dict(job="multiband", finding=LOW_END)],
    "other": [dict(job="strip"), dict(job="eq8", unless="strip"), dict(job="saturator", on=False)],
    "master": [dict(job="meter"), dict(job="multiband", on=False, tick_if=TONAL), dict(job="master", on=False)],
}
MAIN_WHY_NOTE = " Not added while HypnoMaster is ticked: it has its own limiter, so only one limiter stage runs."


def entry_of(job):
    return CATALOGUE.get(job) or NATIVE[job]


def _group(role):
    return "vocal" if role in VOCAL else role if role in ("drums", "bass") else "other"
VOCAL = ("lead vocal", "harmony")
JOB_WHY = {
    "eq": "A gentle EQ is there to shape the tone; it starts flat, so nothing changes until you move it.",
    "compressor": "A light compressor evens out the level.",
    "deess": "A de-esser softens harsh S sounds.",
    "limiter": "A limiter keeps the loudest peaks under the ceiling.",
    "saturator": "The scan found this thin or dull: a touch of soft saturation adds warmth and body.",
    "utility": "The scan found a stereo or phase problem: this keeps the lows centred and checks the width.",
    "strip": "HypnoChannel is HypnoMix's own channel strip (filter, gate, EQ and compressor in one), used here instead of a separate EQ and compressor.",
    "vocal": "HypnoVocal is HypnoMix's own vocal plug-in (level rider, de-esser, EQ and polish in one), used here instead of a separate EQ, compressor and de-esser.",
    "meter": "HypnoBalance is a meter: it shows the balance of lows, mids and highs on the whole mix and changes nothing you hear.",
    "harmony": "Optional and creative: HypnoHarmony adds harmony vocals around this part. It is never ticked for you.",
    "eq8": "HypnoMix's own 8-band EQ shapes the tone; it starts flat, so nothing changes until you move it.",
    "drumbuss": "A drum bus processor glues the drums together with a little punch and weight.",
    "multiband": "A multiband compressor evens out the lows, mids and highs separately.",
    "master": "Optional: HypnoMaster adds mastering EQ, low-end focus, an exciter and a limiter. It is left unticked while an update to it is on the way; the limiter above already guards the peaks.",
}
# Findings that call for a plug-in the shared plan does not name: (job, pattern over the finding's text)
EXTRA_NEEDS = [
    ("saturator", re.compile(r"\b(thin|dull|lifeless|lacks? (warmth|body|air)|no (warmth|body))\b", re.I)),
    ("utility", re.compile(r"phase|mono compat|wide bass|bass .{0,12}(wide|stereo)|too wide", re.I)),
]
MAIN_NAMES = {"", "main", "master", "mix", "main out", "master out"}


def gentle_values(job, role):
    """The starting settings of one plug-in, by control label: small moves only."""
    if job == "eq":
        return {"High Pass": 1.0, "High Pass Frequency": 80.0} if role in VOCAL else {}
    if job == "compressor":
        if role == "master":
            return {"Ratio": 1.5, "Threshold": -14.0, "Attack": 30.0, "Release": 200.0}
        return {"Ratio": 2.0, "Threshold": -18.0, "Attack": 15.0, "Release": 120.0}
    if job == "deess":
        return {"Frequency": 6500.0, "Range": 6.0}
    if job == "limiter":
        return {"Ceiling": -1.0, "True Peak": 1.0}
    if job == "saturator":
        return {"Drive": 3.0, "Curve": 0.0, "Mix": 35.0}       # the soft-sine curve is the gentlest
    if job == "utility":
        return {"Bass Mono": 1.0, "Bass Mono Frequency": 120.0}
    return {}


def settings_text(job, role):
    return {
        "eq": "starts flat" + (", with a gentle low cut at 80 Hz" if role in VOCAL else ""),
        "compressor": "ratio 1.5:1, glue" if role == "master" else "ratio 2:1, slow and light",
        "deess": "6.5 kHz, up to 6 dB",
        "limiter": "ceiling -1 dB, true peak on",
        "saturator": "soft curve, 3 dB drive, 35% mix",
        "utility": "bass kept centred below 120 Hz",
        "eq8": "starts flat", "drumbuss": "loads at its default settings", "multiband": "loads at its default settings",
        "meter": "analysis only, changes nothing", "harmony": "loads at its default settings",
        "strip": "loads at its default settings",
        "vocal": "loads at its default settings",
        "master": "loads at its default settings",
    }.get(job, "")


def _one_line(why, n=150):
    s = re.sub(r"\s+", " ", str(why or "")).strip()
    if len(s) <= n:
        return s
    cut = s[:n].rsplit(" ", 1)[0].rstrip(",;:")
    return cut + "…"


def _device_has(devices, entry):
    keys = entry["match"]
    return any(any(k in str(n).lower() for k in keys) for n in devices)


# A limiter stage on Main: any limiter, or HypnoMaster (it ends in a limiter). Only one is ever wanted there.
LIMITER_KEYS = ("limiter", "maximizer", "loudmax", "realimit", "hypnomaster", "com.hypnomix.master")
METER_KEYS = ("meter", "hypnobalance", "analyzer", "analyser", "lufs", "span")


def _is_limiter(name):
    n = str(name).lower()
    return any(k in n for k in LIMITER_KEYS)


def _is_meter(name):
    n = str(name).lower()
    return any(k in n for k in METER_KEYS)


def _has_limiter(devices):
    return any(_is_limiter(n) for n in devices)


def _norm_unchecked(items):
    out, seen = [], set()
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        t, i = it.get("track"), it.get("id")
        if isinstance(t, str) and isinstance(i, str) and t and i and (t, i) not in seen:
            seen.add((t, i))
            out.append({"track": t, "id": i})
    return out


def load_state(d):
    from hypnomix.core import atomic
    st = atomic.load_json(Path(d) / STATE_FILE, {}, warn=False)
    st = st if isinstance(st, dict) else {}
    return {"unchecked": _norm_unchecked(st.get("unchecked")), "ticked": _norm_unchecked(st.get("ticked"))}


def save_unchecked(d, items, ticked=None):
    """Keep the cleared ticks of this scan folder (the whole list each time: the page sends what it shows), and the
    ticks the person set on the plug-ins that start cleared (`ticked`; left as they were when not given)."""
    from hypnomix.core import atomic
    clean = _norm_unchecked(items)
    keep = _norm_unchecked(ticked) if ticked is not None else load_state(d)["ticked"]
    atomic.write_json(Path(d) / STATE_FILE, {"unchecked": clean, "ticked": keep, "saved": time.time()})
    return clean


def _is_checked(ticks, track, pid, default_on=True):
    """The tick of one plug-in: on unless cleared, or (for a plug-in that starts cleared) off unless ticked."""
    unchecked, ticked = ticks
    return (track, pid) not in unchecked if default_on else (track, pid) in ticked


def _plan(source, d, proj=None):
    """The plan of hypnomix.session.plugrecs for this session and scan folder (no search for installed plug-ins:
    only the in-house ones are offered, and those do not need it). `proj`: the session already read (it is only read)."""
    from hypnomix import project as PJ
    from hypnomix.session import plugrecs as PR
    proj = proj if proj is not None else PJ.load(Path(source))
    return PR.plan(proj, [], PR.read_roles(d), PR.read_findings(d), with_defaults=None, source=Path(source).name,
                   keep_open=True)


def _card(row, is_main, names, ticks):
    """One track's (or Main's) card from a plugrecs row, or None when no in-house plug-in is left to offer."""
    role = row.get("role") or ""
    track = row["track"]
    devices = row.get("has") or []
    plugins = []
    jobs = {r["job"]: r for r in (row.get("open_jobs") or row.get("recs") or []) if isinstance(r, dict)}
    for job in ORDER:
        if job not in jobs or job not in CATALOGUE:
            continue
        entry = CATALOGUE[job]
        if job == "limiter" and (not is_main or _has_limiter(devices)):
            continue                       # a limiter (or HypnoMaster) already on Main does that job: never a second one
        if job == "deess" and role not in VOCAL:
            continue
        if _device_has(devices, entry):
            continue                       # it is already on the track: never add a second one
        why = jobs[job].get("why") or JOB_WHY[job]
        if job == "eq" and "neutral setting" in why:
            why = JOB_WHY["eq"]
        elif job == "compressor" and "neutral setting" in why:
            why = JOB_WHY["compressor"]
        plugins.append(dict(id=entry["id"], job=job, name=entry["name"], why=_one_line(why),
                            settings=settings_text(job, role), checked=_is_checked(ticks, track, entry["id"])))
    if not plugins:
        return None
    eng = None
    if not is_main:
        low = {n.lower(): n for n in names}
        eng = low.get(track.lower())
    return dict(track="Main" if is_main else track, engine_track="Master" if is_main else eng, role=role, plugins=plugins)


def _extra_cards(d, doc_rows, names, ticks, cards):
    """Add what the findings call for beyond the shared plan: saturator (thin or dull) and utility (phase or width).
    `cards` maps a lower-case track name to its card; a track with no card yet gets one."""
    from hypnomix.session import plugrecs as PR
    found = {}
    for f in PR.read_findings(d):
        text = " ".join(str(f.get(k) or "") for k in ("tool", "kind", "problem"))
        t = str(f.get("track") or "").strip()
        is_main = t.lower() in MAIN_NAMES
        for job, rx in EXTRA_NEEDS:
            if rx.search(text):
                found.setdefault(("Main" if is_main else t, job), str(f.get("problem") or "").strip())
    low = {n.lower(): n for n in names}
    roles = PR.read_roles(d)
    for (track, job), problem in found.items():
        is_main = track == "Main"
        if not is_main and track.lower() not in low:
            continue
        card = cards.get(track.lower())
        if card is None:
            role = "master" if is_main else PR.role_of(track, roles.get(track))
            card = dict(track=track, engine_track="Master" if is_main else low[track.lower()], role=role, plugins=[])
            cards[track.lower()] = card
        entry = CATALOGUE[job]
        if any(p["id"] == entry["id"] for p in card["plugins"]):
            continue
        if any(_device_has(r.get("has") or [], entry) for r in doc_rows if str(r.get("track", "")).lower() == track.lower()):
            continue
        why = JOB_WHY[job] + (" (" + _one_line(problem, 70) + ")" if problem else "")
        card["plugins"].append(dict(id=entry["id"], job=job, name=entry["name"], why=_one_line(why, 200),
                                    settings=settings_text(job, card["role"]), checked=_is_checked(ticks, card["track"], entry["id"])))
        card["plugins"].sort(key=lambda p: ORDER.index(p["job"]))


# ---------------------------------------------------------------- the HypnoMix plug-ins built from native/
_FMT_RANK = {"clap": 0, "vst3": 1}          # the engine adds a CLAP first, then a VST3, then anything else


def native_installed(engine=None):
    """{bundle (or LV2 uid): engine pluginId or ""} of the in-house plug-ins that are really installed.
    With the engine running its own list decides (the id is the one it gave, "<format>:<unique id>"). With no engine
    (or one that cannot answer) the bundle files in the Plug-Ins folders decide for the CLAP/VST3 ones, with an empty
    id; the engine's own LV2 plug-ins cannot be told apart without it and are then not offered."""
    by_name = {e["bundle"].lower(): e["bundle"] for e in NATIVE.values() if "uid" not in e}
    by_uid = {e["uid"]: e["bundle"] for e in NATIVE.values() if "uid" in e}
    try:
        from hypnomix.app import dawreview as DR
        eng = engine if engine is not None else DR._engine()
        if eng.connected():
            res = DR._tool(eng, "plugin_list_available", {"search": "Hypno"}, timeout=20) or {}
            plugs = res.get("plugins") if isinstance(res, dict) else None
            if isinstance(plugs, list):
                best = {}
                for p in plugs:
                    if not isinstance(p, dict):
                        continue
                    nm = re.sub(r"\s*\((?:lv2|lua|vst3?|au|audiounit|ladspa|clap)\)\s*$", "", str(p.get("name") or ""), flags=re.I).strip().lower()
                    pid = str(p.get("pluginId") or "")
                    if not pid and p.get("type") and p.get("uniqueId"):
                        pid = "%s:%s" % (str(p["type"]).lower(), p["uniqueId"])
                    uid = str(p.get("uniqueId") or "")
                    key = by_uid.get(uid) or (by_uid.get(pid.split(":", 1)[1]) if ":" in pid else None) \
                        or (by_uid.get(pid[4:]) if pid.startswith("lv2:") else None) or by_name.get(nm)
                    if not key or not pid:
                        continue
                    rank = _FMT_RANK.get(pid.split(":", 1)[0].lower(), 9)
                    if key not in best or rank < best[key][0]:
                        best[key] = (rank, pid)
                return {k: v[1] for k, v in best.items()}
    except Exception:
        pass
    out = {}
    from hypnomix.app import native_plugins as NPG
    tds = NPG.target_dirs()                                     # this person's folders on macOS, Windows and Linux
    dirs = [(tds["CLAP"], ".clap"), (tds["VST3"], ".vst3")]
    roots = [Path("/Library/Audio/Plug-Ins")]
    if os.name == "nt" and os.environ.get("COMMONPROGRAMFILES"):
        dirs += [(Path(os.environ["COMMONPROGRAMFILES"]) / "CLAP", ".clap"), (Path(os.environ["COMMONPROGRAMFILES"]) / "VST3", ".vst3")]
    else:
        dirs += [(r / sub, ext) for r in roots for sub, ext in (("CLAP", ".clap"), ("VST3", ".vst3"))]
    for e in NATIVE.values():
        if "uid" in e:
            continue
        if any((d / (e["bundle"] + ext)).exists() for d, ext in dirs):
            out[e["bundle"]] = ""
    return out


def ab_twins(*sessions):
    """Lower-case names of the A/B twin tracks ("<track> (A)", marked hypnomix-ab="A") of these session files: the
    original copies that must never be changed. Read from the marker in the session and from the pairs file."""
    out = set()
    for s in sessions:
        if not s:
            continue
        p = Path(str(s))
        if p.suffix.lower() != ".ardour" or not p.exists():
            continue
        try:
            import xml.etree.ElementTree as ET
            for r in ET.parse(p).getroot().iter("Route"):
                if r.get("hypnomix-ab") == "A" and r.get("name"):
                    out.add(r.get("name").lower())
        except Exception:
            pass
        try:
            from hypnomix.app import dawreview as DR
            out |= {str(x["a_name"]).lower() for x in DR.ab_pairs(p)["pairs"]}
        except Exception:
            pass
    return out


def _finding_text(d):
    """{lower-case track name ("main" for Main): the words of its findings} from the scan folder."""
    from hypnomix.session import plugrecs as PR
    out = {}
    for f in PR.read_findings(d):
        t = str(f.get("track") or "").strip().lower()
        t = "main" if t in MAIN_NAMES else t
        out[t] = out.get(t, "") + " " + " ".join(str(f.get(k) or "") for k in ("tool", "kind", "problem"))
    return out


def _chain_for(group, track, role, text, installed, have):
    """The steps of ROLE_CHAINS[group] that apply to this track: [(job, entry, default_on)] (installed ones only)."""
    out = []
    for step in ROLE_CHAINS[group]:
        job = step["job"]
        if step.get("only") and step["only"] != role:
            continue
        if step.get("name") and not step["name"].search(track):
            continue
        if step.get("finding") and not step["finding"].search(text):
            continue
        if step.get("unless") and (step["unless"] in have or any(j == step["unless"] for j, _, _ in out)):
            continue
        entry = entry_of(job)
        if job in NATIVE and entry["bundle"] not in installed:
            fb = step.get("fallback")
            if not fb or NATIVE[fb]["bundle"] not in installed:
                continue
            job, entry = fb, NATIVE[fb]
        on = step.get("on", True)
        if step.get("tick_if"):
            on = bool(step["tick_if"].search(text))
        out.append((job, entry, on))
    return out


def _native_cards(source, d, names, twins, ticks, cards, installed, proj=None):
    """Add the in-house chain of each track's role (HypnoChannel / HypnoVocal / drum bus / multiband / ..., HypnoBalance and
    HypnoMaster on Main), each only when installed. Where an in-house plug-in does a stock job (EQ, compressor, de-esser)
    the stock one is taken off that card: the stock EQ and compressor stay as the fallback when nothing in-house is installed."""
    from hypnomix import project as PJ
    from hypnomix.session import plugrecs as PR
    low = {n.lower(): n for n in names}
    roles = PR.read_roles(d)
    texts = _finding_text(d)
    try:
        proj = proj if proj is not None else PJ.load(Path(source))
    except (Exception, SystemExit):
        return
    rows = [(t.name, [str(getattr(x, "name", "")) for x in t.devices], False)
            for t in proj.tracks if t.kind in ("audio", "midi") and t.on and getattr(t, "active", True)]
    main = next((t for t in proj.tracks if t.kind == "master"), None)
    rows.append(("Main", [str(getattr(x, "name", "")) for x in main.devices] if main is not None else [], True))
    for track, devices, is_main in rows:
        if not is_main and (track.lower() in twins or track.lower() not in low):
            continue
        role = "master" if is_main else PR.role_of(track, roles.get(track))
        group = "master" if is_main else _group(role)
        card = cards.get(track.lower())
        have = {p["job"] for p in card["plugins"]} if card else set()
        chain = [c for c in _chain_for(group, track, role, texts.get(track.lower(), ""), installed, have)
                 if not _device_has(devices, c[1]) and not (is_main and c[0] == "master" and _has_limiter(devices))]
        if not chain:
            continue
        if card is None:
            card = dict(track=track, engine_track="Master" if is_main else low[track.lower()], role=role, plugins=[])
            cards[track.lower()] = card
        for job, entry, on in chain:
            if any(p["id"] == entry["id"] for p in card["plugins"]):
                continue
            card["plugins"] = [p for p in card["plugins"] if p["job"] not in entry.get("covers", ())]
            if job == "saturator" and any(p["job"] == "saturator" for p in card["plugins"]):
                continue
            card["plugins"].append(dict(id=entry["id"], job=job, name=entry["name"], why=_one_line(JOB_WHY[job], 200),
                                        settings=settings_text(job, role), default=on,
                                        checked=_is_checked(ticks, card["track"], entry["id"], on)))
        card["plugins"].sort(key=lambda p: ORDER.index(p["job"]))
    if "urn:hypnomix:eq8" in installed:             # the in-house EQ stands in for the stock one wherever a card still has it
        for card in cards.values():
            if card["track"] != "Main" and any(p["job"] == "eq" for p in card["plugins"]) \
                    and not any(p["job"] in ("strip", "vocal", "eq8") for p in card["plugins"]):
                e = NATIVE["eq8"]
                card["plugins"] = [p for p in card["plugins"] if p["job"] != "eq"] + [dict(
                    id=e["id"], job="eq8", name=e["name"], why=_one_line(JOB_WHY["eq8"], 200), settings=settings_text("eq8", card["role"]),
                    default=True, checked=_is_checked(ticks, card["track"], e["id"]))]
                card["plugins"].sort(key=lambda p: ORDER.index(p["job"]))
    main_card = cards.get("main")                    # one limiter stage on Main: HypnoMaster has its own
    if main_card:
        ms = [p for p in main_card["plugins"] if p["job"] == "master" and p["checked"]]
        for p in main_card["plugins"]:
            if ms and p["job"] == "limiter" and p["checked"]:
                p["checked"] = False
                p["why"] = _one_line(p["why"] + MAIN_WHY_NOTE, 260)


def recommendations(srv, d, source):
    """The checklist of a Quick Mix & Master scan: {tracks, master, count, applied}. [] / None when there is
    nothing to add, and an unreadable session gives an empty list rather than an error (the findings still show)."""
    from hypnomix.core import atomic
    d = Path(d)
    empty = dict(tracks=[], master=None, count=0, applied=bool(load_applied(d)))
    if not source or not Path(source).exists():
        return empty
    try:                                           # read the session once: the plan, the names and the in-house cards share it
        from hypnomix import project as PJ
        proj = PJ.load(Path(source))
        doc = _plan(source, d, proj)
    except (Exception, SystemExit):
        return empty
    names = []
    try:
        from hypnomix.app import dawreview as DR
        names = DR._grid(source)[2]
    except (Exception, SystemExit):
        pass
    if not names:                                  # a Live or REAPER song: the track names of the song itself
        names = [t.name for t in proj.tracks if t.kind not in ("folder", "return", "master")]
    st = load_state(d)
    ticks = ({(u["track"], u["id"]) for u in st["unchecked"]}, {(u["track"], u["id"]) for u in st["ticked"]})
    twins = ab_twins(source)
    tracks, master = [], None
    for row in doc.get("tracks") or []:
        is_main = row.get("kind") == "master"
        card = _card(row, is_main, names, ticks)
        if card is None:
            continue
        if is_main:
            master = card
        else:
            tracks.append(card)
    cards = {c["track"].lower(): c for c in tracks + ([master] if master else [])}
    try:
        _extra_cards(d, doc.get("tracks") or [], names, ticks, cards)
    except Exception:
        pass
    for k in [k for k in cards if k in twins]:         # the original (A) copies of an A/B pair are never touched
        cards.pop(k)
    try:
        installed = native_installed()
        if installed:
            _native_cards(source, d, names, twins, ticks, cards, installed, proj)
    except Exception:
        pass
    master = cards.get("main")
    tracks = [c for k, c in cards.items() if k != "main"]
    n = sum(len(c["plugins"]) for c in tracks) + (len(master["plugins"]) if master else 0)
    return dict(tracks=tracks, master=master, count=n, applied=bool(load_applied(d)))


def load_applied(d):
    from hypnomix.core import atomic
    a = atomic.load_json(Path(d) / APPLIED_FILE, {}, warn=False)
    return a if isinstance(a, dict) and (a.get("items") or a.get("undo_ops")) else {}


# ---------------------------------------------------------------- Apply (the running Studio session)
UNDO_TOOL = "plugin_remove"               # the only engine tool Undo ever runs, whatever recs-applied.json says


def _undo_ops(applied):
    """The undo steps of a saved Apply that are safe to run: only `plugin_remove` with a track id and a plug-in number
    (the file sits in the scan folder, so a step of any other kind in it is ignored rather than sent to the engine)."""
    out = []
    for op in applied.get("undo_ops") or [] if isinstance(applied, dict) else []:
        args = op.get("arguments") if isinstance(op, dict) else None
        if not isinstance(args, dict) or op.get("tool") != UNDO_TOOL:
            continue
        tid, pix = args.get("id"), args.get("pluginIndex")
        if isinstance(tid, (str, int)) and not isinstance(tid, bool) and isinstance(pix, int) \
                and not isinstance(pix, bool) and pix >= 0:
            op2 = {"tool": UNDO_TOOL, "arguments": {"id": str(tid), "pluginIndex": pix}}
            if isinstance(op.get("name"), str) and op["name"].strip():
                op2["name"] = op["name"]          # what was added there: Undo checks it before it removes anything
            out.append(op2)
    return out


def _key(p):
    """How a plug-in on a track is told apart from the others: its name and its engine id."""
    return (str(p.get("name", "")) + " " + str(p.get("uniqueId", ""))).strip()


def _chain(DR, engine, tid, strict=False):
    """{plug-in number: key} of the track's plug-ins as the engine lists them now. strict: an answer with no plug-in
    list is an error, not an empty track (Undo must never decide a plug-in is gone from a reply it couldn't read)."""
    info = DR._tool(engine, "track_get_info", {"id": tid}) or {}
    if strict and not isinstance(info.get("plugins"), list):
        raise RuntimeError("left a plug-in alone: the engine did not list that track's plug-ins, so nothing was removed")
    out = {}
    for pos, x in enumerate(info.get("plugins") or []):
        if isinstance(x, dict):
            ix = x.get("index")
            out[ix if isinstance(ix, int) and not isinstance(ix, bool) else pos] = _key(x)
    return out


def _keep_limiter_last(DR, engine, tid, key, job, ix, warnings, track):
    """On Main the limiter (or HypnoMaster, which ends in one) stays the last stage. After adding `key` at number
    `ix`: a limiter goes behind everything but meters; anything else goes in front of a limiter that is already
    there. The order is read back; if it cannot be confirmed that is said in `warnings`. Returns the plug-in's number now."""
    def check(chain):
        at = [i for i, k in chain.items() if k == key]
        if len(at) != 1:
            return None, False
        i = at[0]
        if job in ("limiter", "master"):
            ok = not [j for j, k in chain.items() if j > i and not _is_limiter(k) and not _is_meter(k)]
        else:
            ok = not [j for j, k in chain.items() if j < i and _is_limiter(k)]
        return i, ok
    try:
        chain = _chain(DR, engine, tid)
        i, ok = check(chain)
        if i is None:
            raise RuntimeError("it is not in the list the engine gave back")
        if ok:
            return i
        if job in ("limiter", "master"):
            target = max(j for j, k in chain.items() if j > i and not _is_limiter(k) and not _is_meter(k))
        else:
            target = min(j for j, k in chain.items() if j < i and _is_limiter(k))
        DR._tool(engine, "plugin_reorder", {"id": tid, "fromIndex": i, "toIndex": target})
        i2, ok2 = check(_chain(DR, engine, tid))
        if i2 is None or not ok2:
            raise RuntimeError("the order read back is not the one asked for")
        return i2
    except Exception as e:
        warnings.append(dict(track=track, reason="could not make sure the limiter is last on Main (%s): "
                                                 "please check the order of the plug-ins there" % e))
        try:
            i3, _ = check(_chain(DR, engine, tid))
        except Exception:
            i3 = None
        return i3 if i3 is not None else ix


def _find_track(tracks, card):
    if card["engine_track"] == "Master":
        return next((t for t in tracks if t.get("isMaster") or str(t.get("name", "")).lower() == "master"), None)
    return next((t for t in tracks if str(t.get("name", "")) == card["engine_track"]), None)


def _set_values(DR, engine, tid, pix, values):
    """Set the gentle values by control label (what the engine describes); a control it lacks is skipped."""
    if not values:
        return
    desc = {}
    try:
        desc = DR._tool(engine, "plugin_get_description", {"id": tid, "pluginIndex": pix}) or {}
    except RuntimeError:
        return
    params = desc.get("parameters") if isinstance(desc, dict) else None
    by_lbl = {str(p.get("label") or "").strip().lower(): p for p in (params if isinstance(params, list) else [])
              if isinstance(p, dict) and p.get("isInput", True) and p.get("index") is not None}
    for lbl, val in values.items():
        p = by_lbl.get(lbl.lower())
        if p is None:
            continue
        v = float(val)
        try:                                # a range the engine gave as text or not at all: set the value as it is
            lo, hi = float(p.get("lower")), float(p.get("upper"))
            if lo <= hi:
                v = max(lo, min(hi, v))
        except (TypeError, ValueError):
            pass
        try:
            DR._tool(engine, "plugin_set_parameter_by_index_value",
                     {"id": tid, "pluginIndex": pix, "parameterIndex": p["index"], "value": v})
        except RuntimeError:
            pass


def apply(srv, body):
    """Add the ticked plug-ins to the open session as one step. `body`: {dir, unchecked?}: the ticks the page shows
    (saved first); without it the ticks saved for this scan folder are used."""
    from hypnomix.app import dawreview as DR
    from hypnomix.core import atomic
    d = DR._resolve_scan_dir(srv, body)
    if "unchecked" in body:
        if not isinstance(body["unchecked"], list):
            raise ValueError("unchecked must be a list of {track, id}")
        save_unchecked(d, body["unchecked"], body.get("ticked") if isinstance(body.get("ticked"), list) else None)
    if load_applied(d):
        raise ValueError("these plug-ins were already added: take them away first (Undo), then apply again")
    engine = DR._engine()
    if not engine.connected():
        raise RuntimeError("the engine is not running: start it and open a session first")
    DR.ensure_pristine(srv, d)             # the original for A | B, before plug-ins are added and saved
    data = atomic.load_json(d / "findings.json", {}, warn=False)
    source = data.get("set") if isinstance(data, dict) else ""
    source = source if isinstance(source, str) else ""
    recs = recommendations(srv, d, source)
    cards = recs["tracks"] + ([recs["master"]] if recs["master"] else [])
    chosen = [(c, p) for c in cards for p in c["plugins"] if p["checked"]]
    if not chosen:
        return dict(ok=True, dir=str(d), added=[], skipped=[], note="nothing is ticked")
    try:                                    # a backup first: the session as it is, beside the open one
        DR._tool(engine, "session_quick_snapshot", {"switchToSnapshot": False}, timeout=30)
        snap = True
    except RuntimeError:
        snap = False
    on = _engine_open_file(DR, engine)      # the session Apply worked on: Undo trusts "track not found" only there
    tracks = (DR._tool(engine, "tracks_list", {"includeHidden": False}) or {}).get("tracks") or []
    twins = ab_twins(source)
    try:
        twins |= ab_twins(DR.open_session()[0])
    except Exception:
        pass
    every = {str(t.get("name", "")).lower() for t in tracks}
    pids = None
    added, skipped, undo_ops, items, warnings = [], [], [], [], []
    for card in cards:
        tr = _find_track(tracks, card)
        picks = [p for p in card["plugins"] if p["checked"]]
        if not picks:
            continue
        nm = str((tr or {}).get("name", "")).lower()
        if tr is not None and not tr.get("isMaster") and (nm in twins or (nm.endswith(" (a)") and nm[:-4] in every)):
            skipped += [dict(track=card["track"], id=p["id"], reason="this is the original (A) copy of an A/B pair") for p in picks]
            continue
        if tr is None:
            skipped += [dict(track=card["track"], id=p["id"], reason="the track is not in the open session") for p in picks]
            continue
        tid = str(tr["id"])
        for p in picks:                     # ORDER is already the signal flow: EQ, compressor, de-esser, limiter
            entry = entry_of(p["job"])
            try:
                info = DR._tool(engine, "track_get_info", {"id": tid}) or {}
                have = [str(x.get("name", "")) + " " + str(x.get("uniqueId", "")) for x in info.get("plugins") or []]
                if _device_has(have, entry):
                    skipped.append(dict(track=card["track"], id=p["id"], reason="already on the track"))
                    continue
                if tr.get("isMaster") and p["job"] in ("limiter", "master") and _has_limiter(have):
                    skipped.append(dict(track=card["track"], id=p["id"],
                                        reason="Main already has a limiter, and one is enough"))
                    continue
                pid = entry.get("pid")
                if pid is None:                 # a native plug-in: the engine's own id for it, from its list
                    if pids is None:
                        pids = native_installed(engine)
                    pid = pids.get(entry["bundle"])
                    if not pid:
                        raise RuntimeError("%s is not installed in the engine" % entry["name"])
                res = DR._tool(engine, "plugin_add_by_plugin_id", {"id": tid, "pluginId": pid}, timeout=30) or {}
                pix = res.get("pluginIndex") if isinstance(res, dict) else None
                if isinstance(pix, bool) or not isinstance(pix, int):
                    info2 = DR._tool(engine, "track_get_info", {"id": tid}) or {}
                    pix = len(info2.get("plugins") or []) - 1
                    if pix < len(have):     # the chain did not grow: the last plug-in there is one of the person's own
                        raise RuntimeError("the engine did not add it")
                if pix < 0:
                    raise RuntimeError("the engine did not add it")
                try:                        # what the engine calls it, so Undo can check it is the same one later
                    key = (_chain(DR, engine, tid) or {}).get(pix)
                except Exception:
                    key = None
                # It is in the session now: note how to take it away BEFORE anything else can fail, so Undo always
                # knows about every plug-in that went in (the file is written after each one for the same reason).
                op = {"tool": UNDO_TOOL, "arguments": {"id": tid, "pluginIndex": pix}}
                if key:
                    op["name"] = key
                undo_ops.append(op)
                items.append(dict(track=card["track"], id=p["id"], name=entry["name"], engine_id=tid, plugin_index=pix,
                                  engine_name=key))
                added.append(dict(track=card["track"], id=p["id"], name=entry["name"]))
                atomic.write_json(d / APPLIED_FILE, dict(when=time.time(), snapshot=snap, session=on, items=items, undo_ops=undo_ops))
                try:                        # before the fader, like the rest of the chain; gentle settings after that
                    try:
                        DR._tool(engine, "plugin_set_position", {"id": tid, "pluginIndex": pix, "postFader": False})
                    except RuntimeError:
                        pass
                    if key and tr.get("isMaster"):         # the limiter stays last on Main
                        pix = _keep_limiter_last(DR, engine, tid, key, p["job"], pix, warnings, card["track"])
                    elif key:                              # a move can shift the number: read it back
                        at = [i for i, k in _chain(DR, engine, tid).items() if k == key]
                        pix = at[0] if len(at) == 1 else pix
                    op["arguments"]["pluginIndex"] = pix   # the number AFTER every move is the one Undo checks
                    items[-1]["plugin_index"] = pix
                    atomic.write_json(d / APPLIED_FILE, dict(when=time.time(), snapshot=snap, session=on, items=items, undo_ops=undo_ops))
                    _set_values(DR, engine, tid, pix, gentle_values(p["job"], card["role"]))
                except Exception:           # it was added; a setting that would not take is not a reason to lose track of it
                    pass
            except Exception as e:           # one plug-in failing must not undo the others that went in
                skipped.append(dict(track=card["track"], id=p["id"], reason=str(e)))
    return dict(ok=True, dir=str(d), added=added, skipped=skipped, warnings=warnings, snapshot=snap, applied=bool(items))


GONE = None                               # _checked_index answer: the plug-in is no longer on the track at all


def _recovered_name(applied, op):
    """The engine name of a saved step that has none (written by an older version), read from the saved items of the
    same track and plug-in number; None when that cannot be told."""
    args = op["arguments"]
    for it in applied.get("items") or []:
        if isinstance(it, dict) and str(it.get("engine_id")) == args["id"] and it.get("plugin_index") == args["pluginIndex"]:
            k = it.get("engine_name")
            if isinstance(k, str) and k.strip():
                return k
    return None


def _checked_index(DR, engine, op):
    """The plug-in number to remove for one saved step, after checking what sits there is what Apply added. If it
    moved, it is found again by name when exactly one plug-in has it; GONE when nothing on the track has that name any
    more (the person took it away); otherwise this refuses and removes nothing."""
    args, name = op["arguments"], op.get("name")
    if not name:
        raise RuntimeError("left a plug-in alone: it cannot be confirmed which one HypnoMix added, so nothing was removed")
    chain = _chain(DR, engine, args["id"], strict=True)
    if chain.get(args["pluginIndex"]) == name:
        return args["pluginIndex"]
    at = [i for i, k in chain.items() if k == name]
    if len(at) == 1:
        return at[0]
    who = name.split(" ")[0] or "a plug-in"
    if at:
        raise RuntimeError("left %s alone: more than one plug-in has that name, so nothing was removed" % who)
    return GONE


def _engine_open_file(DR, engine):
    """The snapshot file the engine says is open now, or "" when it does not say (no fallback to the file the engine
    was started on: after a snapshot switch that one is stale)."""
    try:
        snaps = DR._tool(engine, "session_list_snapshots") or {}
        cur = next((x for x in snaps.get("snapshots", []) if isinstance(x, dict) and x.get("current")), None)
        f = cur.get("file") if cur else ""
        return str(f) if isinstance(f, str) and f else ""
    except Exception:
        return ""


def _track_is_gone(DR, engine, d, a, tid):
    """True only when the session open now is the one Apply worked on AND the engine's full track list has no such id."""
    from hypnomix.core import atomic
    try:
        now = _engine_open_file(DR, engine)
        if not now:
            return False
        cur = Path(now).resolve()
        rec = a.get("session") if isinstance(a, dict) else ""
        if isinstance(rec, str) and rec:
            if Path(rec).resolve() != cur:
                return False
        else:                               # an older record: the scanned session file itself must be the open one
            data = atomic.load_json(d / "findings.json", {}, warn=False)
            src = data.get("set") if isinstance(data, dict) else ""
            if not (isinstance(src, str) and src and Path(src).resolve() == cur):
                return False
        tracks = (DR._tool(engine, "tracks_list", {"includeHidden": True}) or {}).get("tracks")
        if not isinstance(tracks, list) or not tracks:
            return False
        return str(tid) not in {str(t.get("id")) for t in tracks if isinstance(t, dict)}
    except Exception:
        return False


def undo(srv, body):
    """Take away what the last Apply added (the steps run in reverse, so the plug-in numbers stay right)."""
    from hypnomix.app import dawreview as DR
    d = DR._resolve_scan_dir(srv, body)
    a = load_applied(d)
    if not a:
        return dict(ok=True, dir=str(d), undone=0, errors=[])
    engine = DR._engine()
    if not engine.connected():
        raise RuntimeError("the engine is not running: start it and open a session first")
    from hypnomix.core import atomic
    errors, notes = [], []
    # the engine numbers a track's plug-ins in order: removing the highest first keeps the lower ones where they were
    ops = sorted(_undo_ops(a), key=lambda o: -o["arguments"]["pluginIndex"])
    done, left = 0, []
    for op in ops:
        try:
            args = dict(op["arguments"])
            if not op.get("name"):                # an older record: recover the name from the saved items, else drop it
                nm = _recovered_name(a, op)
                if not nm:
                    notes.append("HypnoMix could not confirm which plug-in it added on one track, so it left it alone "
                                 "and cleared the record")
                    continue
                op = dict(op, name=nm)
            try:
                ix = _checked_index(DR, engine, op)
            except RuntimeError as e:
                # the track itself was deleted (its plug-ins went with it): done, but only when the session open now
                # is the one Apply worked on; in another session the same id not being found proves nothing
                if "route not found" not in str(e).lower() or not _track_is_gone(DR, engine, d, a, args.get("id")):
                    raise
                notes.append("%s's track is no longer in the session, so there was nothing to take away"
                             % (op["name"].split(" ")[0] or "A plug-in"))
                continue
            if ix is GONE:
                notes.append("%s was already gone, so there was nothing to take away" % (op["name"].split(" ")[0] or "A plug-in"))
                continue
            args["pluginIndex"] = ix
            DR._tool(engine, UNDO_TOOL, args, timeout=15)
            done += 1
        except Exception as e:
            errors.append(str(e))
            left.append(op)
    if not left:
        (d / APPLIED_FILE).unlink(missing_ok=True)
    else:
        # Keep only the steps that did not run. A second Undo that ran the finished ones again would take away
        # whatever plug-in now sits at that number: one of the person's own.
        gone = {(o["arguments"]["id"], o["arguments"]["pluginIndex"]) for o in ops} - \
               {(o["arguments"]["id"], o["arguments"]["pluginIndex"]) for o in left}
        items = [i for i in a.get("items") or [] if not (isinstance(i, dict) and
                 (str(i.get("engine_id")), i.get("plugin_index")) in gone)]
        atomic.write_json(d / APPLIED_FILE, dict(a, items=items, undo_ops=left))
    return dict(ok=True, dir=str(d), undone=done, errors=errors, notes=notes)


# ---------------------------------------------------------------- the standalone app (Live and REAPER songs): advice only
HANDOFF_JSON = "plugins-to-add.json"
HANDOFF_MD = "PLUGINS-TO-ADD.md"


def write_ticked(d, source):
    """The ticked plug-ins of a Live or REAPER song, written into this scan's handoff folder as a list (JSON and plain
    sentences). Nothing is added to the song and nothing outside the scan folder is written."""
    from hypnomix.core import atomic
    d = Path(d)
    recs = recommendations(None, d, source)
    cards = recs["tracks"] + ([recs["master"]] if recs["master"] else [])
    rows = [dict(track=c["track"], plugin=p["name"], id=p["id"], why=p["why"], starts=p["settings"])
            for c in cards for p in c["plugins"] if p["checked"]]
    out = d / "handoff"
    out.mkdir(parents=True, exist_ok=True)
    atomic.write_json(out / HANDOFF_JSON, dict(source=Path(source).name, saved=time.time(), ticked=rows))
    lines = ["# Plug-ins to add", "",
             "Your ticked list from the review. HypnoMix did not change your song: these are for you to add by hand "
             "(or to apply in HypnoMix Studio).", ""]
    last = None
    for r in rows:
        if r["track"] != last:
            lines += ["", "## " + r["track"]]
            last = r["track"]
        lines.append("- **%s**: %s%s" % (r["plugin"], r["why"], " Starts: " + r["starts"] + "." if r["starts"] else ""))
    if not rows:
        lines.append("Nothing is ticked.")
    atomic.write_text(out / HANDOFF_MD, "\n".join(lines) + "\n")
    return dict(ok=True, count=len(rows), files=[HANDOFF_MD, HANDOFF_JSON])
