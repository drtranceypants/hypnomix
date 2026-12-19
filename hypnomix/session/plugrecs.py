#!/usr/bin/env python3
"""Recommend plug-ins for each track and for Main, from what the song needs and what is installed. Advice only:
nothing is written into your set, and the only files written are the two reports.

  hypnomix plugrecs SONG.als|.rpp|.ardour             what each track could use that it does not already have
  hypnomix plugrecs SONG --scan DIR                   also use a scan folder: the track roles HypnoMix worked out
                                                      (raw/names/names.json) and the findings (findings.json)
  hypnomix plugrecs SONG --out DIR                    where the two files go (default: the scan folder if you gave
                                                      one, else hypnomix-out/plugrecs/<song name>/)
  hypnomix plugrecs SONG --json                       print the result as data instead of the short summary

Needs come from the track's role (a lead vocal or harmony wants a compressor and a de-esser, bass a compressor,
Main a limiter and a meter) and from the scan's findings on that track (harsh S, hiss, rumble, a compressor that
barely touches the signal, a true peak over the ceiling). A job is left out when a switched-on device on the track
already does it. For each job that is left, the list says what you have installed (offered only in a format your
DAW hosts, the best first, three at most), what your DAW has built in, and, only when you have nothing installed
for it, a free plug-in from the HypnoMix store.

  --with-defaults   count the HypnoMix default devices as covering what they provide (on Live: EQ, compressor,
                    limiter and meter on Main; on REAPER: the meter on Main; on HypnoMix Studio: only the limiter
                    on Main, since the inserted ACE EQ and ACE Compressor start at neutral settings and still get
                    advice). It is on by itself when Main already carries HypnoMix Main; give the flag to force it
  --rescan-plugins  look for plug-ins again now, instead of using the list saved in your preferences
                    (`hypnomix plugins --save`)

Writes plugrecs.json (what the app reads) and PLUGRECS.md (the same in plain sentences), a new pair each run.
Exit code 0 even when nothing is recommended; 2 when the song cannot be read.
"""
import argparse, json, re, sys
from pathlib import Path

from hypnomix.session import plugins as PL

JOBS = ("eq", "compressor", "deess", "limiter", "meter", "denoise")
LABEL = {"eq": "EQ", "compressor": "compressor", "deess": "de-esser", "limiter": "limiter",
         "meter": "loudness meter", "denoise": "noise reduction"}
ROLE_WHY = {
    ("lead vocal", "compressor"): "A lead vocal usually needs a compressor to even out its level.",
    ("lead vocal", "deess"): "A lead vocal usually needs a de-esser to soften harsh S sounds.",
    ("harmony", "compressor"): "A harmony usually needs a compressor so it sits evenly under the lead.",
    ("harmony", "deess"): "A harmony usually needs a de-esser so its S sounds do not stick out.",
    ("bass", "compressor"): "Bass usually needs a compressor to keep its level steady.",
    ("master", "limiter"): "Main needs a limiter so the loudest peaks stay under the ceiling.",
    ("master", "meter"): "Main needs a meter so you can see its loudness while you work.",
}

# ------------------------------------------------------------------ coverage: which devices do which job
# Generic words and free or built-in devices only. Paid products are recognised by fingerprint (KNOWN, below), so
# no product name is written in this repository (tests/test_repo_rules.py). `tok` keys match a whole word of the
# device name (longer ones also as the start of a word); `sub` keys match anywhere in the name with spaces and
# punctuation removed. Short keys are words only, so "EQ" never hits "Loudness".
JOB_KEYS = {
    "eq": dict(tok=["eq", "eq8", "equalizer", "equaliser", "nova"],
               sub=["eqeight", "reaeq", "aceeq", "channeleq"]),
    "compressor": dict(tok=["compressor", "comp", "glue", "kotelnikov", "vca"],
                       sub=["reacomp", "acecomp"]),
    "deess": dict(tok=["deess", "deesser"],
                  sub=["deess", "sibil", "multibanddynamics"]),
    "limiter": dict(tok=["limiter", "maximizer", "loudmax"],
                    sub=["realimit", "hypnomaster"]),
    "meter": dict(tok=["meter", "youlean", "loudness", "span"],
                  sub=["hypnomixmain", "hypnomixprobe", "youlean"]),
    "denoise": dict(tok=["denoise", "noiserepellent"],
                    sub=["denoise", "noiserepellent", "noisesuppression"]),
}


def _tokens(name):
    out = set()
    camel = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name or "")      # Live's tags: GlueCompressor, MultibandDynamics
    for w in re.findall(r"[a-z0-9]+", (name or "").lower()) + re.findall(r"[a-z0-9]+", camel.lower()):
        out.add(w)
        out.update(re.findall(r"[a-z]+|[0-9]+", w))
    return out


def _hit(name, keys):
    n = PL.norm(name)
    toks = _tokens(name)
    for k in keys.get("tok", []):
        if k in toks or (len(k) >= 5 and any(t.startswith(k) for t in toks)):
            return True
    return any(k in n for k in keys.get("sub", []))


def does_job(name, job):
    """True when a device or plug-in with this name does this job."""
    if _hit(name, JOB_KEYS[job]):
        return True
    k = _known_for(name)
    return bool(k and job in k[1])


PLUGIN_NAME = ("./PluginDesc/AuPluginInfo/Name", "./PluginDesc/Vst3PluginInfo/Name", "./PluginDesc/VstPluginInfo/PlugName",
               "./PluginDesc/ClapPluginInfo/Name")


def device_name(d):
    """What a person calls a device: a Live set stores a third-party plug-in as AuPluginDevice / PluginDevice, with
    its real name inside; a renamed Live device keeps its own name too ("Low-mid dip")."""
    el = getattr(d, "native", None)
    if el is not None and hasattr(el, "find") and hasattr(el, "tag"):
        for path in PLUGIN_NAME:
            e = el.find(path)
            if e is not None and e.get("Value"):
                return e.get("Value")
    return d.name


def match_names(d):
    """[(name, known)] to match one device against the jobs. A third-party plug-in is matched by its real name,
    against the job words and the known products; one of Live's own devices by what it is (its tag), never by the
    name you gave it: an EQ renamed after the limiter that follows it is still an EQ. A rack or a Max for Live
    device has only your name to go by, so that is matched against the job words alone, not the products."""
    el = getattr(d, "native", None)
    if el is None or not hasattr(el, "find") or not hasattr(el, "tag"):
        return [(d.name, True)]
    if any(el.find(q) is not None and el.find(q).get("Value") for q in PLUGIN_NAME):
        return [(device_name(d), True)]
    if el.find("./Branches") is not None or el.tag.startswith("MxDevice"):
        return [(d.name, False), (_live_label(el), False)]
    return [(el.tag, True)]


RACK_DEPTH = 8


def _live_label(el):
    """The name of one device element of a Live set: the plug-in's real name, else the name you gave it, else its tag;
    the HypnoMix devices (Max for Live, named by their file) by their own names."""
    def v(path):
        e = el.find(path)
        return e.get("Value", "") if e is not None else ""
    label = next((el.find(q).get("Value") for q in PLUGIN_NAME if el.find(q) is not None and el.find(q).get("Value")),
                 "") or v("./UserName") or el.tag
    if el.find("./Branches") is None:                        # a rack's own blob would hold every device inside it
        blob = PL.norm(json.dumps([e.attrib for e in el.iter()]))
        for key, nice in (("hypnomixmain", "HypnoMix Main"), ("hypnomixprobe", "HypnoMix Probe")):
            if key in blob or key in PL.norm(label):
                label = nice
    return label


def _live_on(el):
    e = el.find("./On/Manual")
    return e is None or e.get("Value", "").lower() != "false"


def _live_inside(el, depth=0):
    """The devices inside a Live rack (Audio Effect Rack, and racks in racks), as Device rows: a device counts as on
    only when it, its chain and every rack around it are switched on. [] for a device that is not a rack."""
    from hypnomix.project.model import Device
    out = []
    if depth >= RACK_DEPTH or el is None or not hasattr(el, "find") or not hasattr(el, "tag"):
        return out
    rack_on = _live_on(el)
    for br in el.findall("./Branches/*"):
        sp = br.find("./MixerDevice/Speaker/Manual")         # the chain's own activator
        chain_on = rack_on and (sp is None or sp.get("Value", "").lower() != "false")
        for chain in br.findall("./DeviceChain/*/Devices"):
            for d in list(chain):
                on = chain_on and _live_on(d)
                out.append(Device(name=_live_label(d), on=on, native=d))
                out += [Device(name=x.name, on=on and x.on, native=x.native) for x in _live_inside(d, depth + 1)]
    return out


def working_devices(track_devices):
    """The switched-on devices of a chain, with the switched-on devices inside its racks."""
    out = []
    for d in track_devices:
        if not d.on:
            continue
        out.append(d)
        out += [x for x in _live_inside(getattr(d, "native", None)) if x.on]
    return out


def is_hm_main(name):
    return "hypnomixmain" in PL.norm(name)


# ------------------------------------------------------------------ the plug-ins people own
# Well-known paid plug-ins, by the fingerprint of a word or joined words of their name (the first 12 hex digits of the
# SHA-256 of the lower-case key, as in tests/test_repo_rules.py): what the advice shows is the name of the plug-in as
# it is installed on this computer, never a name written here. rank: lower = better. only: "main" (Main only),
# "vocal" (vocal tracks only), "track" (not Main). To add one, fingerprint its key with
#   python -c "import hashlib; print(hashlib.sha256('key'.encode()).hexdigest()[:12])"
KNOWN = {
    "e87890af62a0": dict(jobs=("eq",), rank=1),
    "403f054255fb": dict(jobs=("deess",), rank=1),
    "6826219bc688": dict(jobs=("compressor", "deess",), rank=4),
    "38b5e9981955": dict(jobs=("compressor",), rank=1),
    "b3e0b06c45bd": dict(jobs=("limiter",), rank=1),
    "bb2bd7ca4a32": dict(jobs=("eq", "compressor", "limiter", "meter",), rank=2, only="main"),
    "445ca6eb84d2": dict(jobs=("eq", "compressor", "deess",), rank=2, only="vocal"),
    "37e1d3b95593": dict(jobs=("eq", "compressor",), rank=3, only="track"),
    "501bdc4f8cb2": dict(jobs=("denoise",), rank=2),
    "e43ba08557cb": dict(jobs=("meter",), rank=3),
    "020570fef6bd": dict(jobs=("deess",), rank=1),
    "f1092e9e1d4c": dict(jobs=("deess",), rank=1),
    "6638c4e8793f": dict(jobs=("deess",), rank=3),
    "81a69a111e29": dict(jobs=("deess",), rank=3),
    "98b3437d0132": dict(jobs=("compressor",), rank=3),
    "37c1200b2a73": dict(jobs=("compressor",), rank=3),
    "1471f17c4b79": dict(jobs=("compressor",), rank=3),
    "08becba9ae8e": dict(jobs=("compressor",), rank=3),
    "2804bad6fe94": dict(jobs=("limiter",), rank=4),
    "8a1cee436cba": dict(jobs=("limiter",), rank=4),
    "10dacdccfe87": dict(jobs=("limiter",), rank=4),
    "397914a0b7c9": dict(jobs=("meter",), rank=3),
    "74e9f3d8efbd": dict(jobs=("compressor",), rank=3),
    "95eaee6afe28": dict(jobs=("compressor",), rank=3),
    "6199bca8d588": dict(jobs=("eq",), rank=3),
    "411d722572e0": dict(jobs=("limiter",), rank=3),
    "dc5a2e46e9ef": dict(jobs=("compressor",), rank=4),
}
FREE_JOBS = {"TDR Nova": (["eq", "deess"], 5), "TDR Kotelnikov": (["compressor"], 5), "LoudMax": (["limiter"], 5),
             "Youlean Loudness Meter 2": (["meter"], 2), "SPAN": (["meter"], 4)}
# The free Store items the advice itself points to: once installed they are something you have (never offered again
# from the Store) and they do their job on a track. Matched on the plug-in's name as installed; \b keeps a
# "Master Meter" from reading as the mastering chain. (shown key, pattern, jobs, rank, only)
STORE_JOBS = [
    ("ZL Equalizer", re.compile(r"\bzl[\s_-]*equali[sz]er", re.I), ["eq"], 5, None),
    ("ZL Compressor", re.compile(r"\bzl[\s_-]*compressor", re.I), ["compressor"], 5, None),
    ("master_me", re.compile(r"\bmaster[\s_-]?me\b", re.I), ["eq", "compressor", "limiter"], 5, "main"),
    ("Noise Repellent", re.compile(r"\bnoise[\s_-]*repellent", re.I), ["denoise"], 5, None),
]
FORMAT_ORDER = ("vst3", "au", "clap", "lv2")
FORMAT_SHOW = {"vst3": "VST3", "au": "AU", "clap": "CLAP", "lv2": "LV2"}
HOSTS = {"live": ("vst3", "au"), "reaper": ("vst3", "au", "clap", "lv2"), "ardour": ("vst3", "au", "lv2")}
DAW_NAME = {"live": "Live", "reaper": "REAPER", "ardour": "HypnoMix Studio"}
STOCK = {
    "live": {"eq": "EQ Eight", "compressor": "Compressor", "deess": "Multiband Dynamics (high band only, as a de-esser)",
             "limiter": "Limiter", "meter": None, "denoise": None},
    "reaper": {"eq": "ReaEQ", "compressor": "ReaComp", "deess": "ReaXcomp (one high band)",
               "limiter": "JS: Master Limiter", "meter": "JS: Loudness Meter", "denoise": "ReaFir (subtract mode)"},
    "ardour": {"eq": "ACE EQ", "compressor": "ACE Compressor", "deess": None, "limiter": None, "meter": None,
               "denoise": None},
}
STORE = {"eq": "zl-equalizer-2", "compressor": "zl-compressor", "limiter": "master-me", "denoise": "noise-repellent"}
VOCAL = ("lead vocal", "harmony")
GROUP_DEPTH = 64


def fingerprint(key):
    import hashlib
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def name_keys(name):
    """Every word of a plug-in name and every run of two or three neighbouring words joined ("Mix-Q 3" -> mix, q, 3,
    mixq, q3, mixq3), from the name as written and with CamelCase split."""
    keys = set()
    camel = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name or "")
    for text in (name or "", camel):
        seq = re.findall(r"[a-z]+|[0-9]+", text.lower())
        keys.update(re.findall(r"[a-z0-9]+", text.lower()))
        for n in (1, 2, 3):
            keys.update("".join(seq[i:i + n]) for i in range(len(seq) - n + 1))
    return keys


def _known_for(name):
    """(product key, jobs, rank, only, paid) for a plug-in name, or None. The key groups the formats and the
    modules of one product; it is a fingerprint for a paid one and the free list's name for a free one."""
    hits = [(h, KNOWN[h]) for h in map(fingerprint, name_keys(name)) if h in KNOWN]
    if hits:
        h, e = min(hits, key=lambda x: (x[1]["rank"], x[0]))
        return h, list(e["jobs"]), e["rank"], e.get("only"), True
    f = PL.free_match(name)
    if f and f["name"] in FREE_JOBS:
        jobs, rank = FREE_JOBS[f["name"]]
        return f["name"], jobs, rank, None, False
    for key, rx, jobs, rank, only in STORE_JOBS:
        if rx.search(name or ""):
            return key, list(jobs), rank, only, False
    return None


def installed_products(found, daw):
    """{shown name: dict(formats, paid, rank, jobs, only)} from the found rows the DAW can host. One product is one
    entry (its VST3 and AU, its modules), shown by the shortest installed name it has ("Suite 10", not "Suite 10 Imager")."""
    hosted = HOSTS.get(daw, HOSTS["live"])
    by_key = {}
    for r in found or []:
        fmt = str(r.get("format", "")).lower()
        if fmt not in hosted or r.get("loads") is False or r.get("kind") == "instrument":
            continue
        name = str(r.get("name", "")).strip()
        k = _known_for(name)
        if not k:
            continue
        key, jobs, rank, only, paid = k
        p = by_key.setdefault(key, dict(names=set(), formats=set(), paid=paid, rank=rank, jobs=jobs, only=only))
        p["names"].add(name)
        p["formats"].add(fmt)
    out = {}
    for p in by_key.values():
        shown = min(p.pop("names"), key=lambda n: (len(n), n.lower()))
        out[shown] = p
    return out


# ------------------------------------------------------------------ roles and needs
def guess_role(name):
    words = [re.sub(r"[0-9]+$", "", w) for w in re.findall(r"[a-z0-9]+", (name or "").lower())]

    def has(*keys, pre=()):
        return any(w in keys or any(len(p) >= 4 and w.startswith(p) for p in pre) for w in words)
    # instruments first: a doubled guitar, a double bass and a harmonica are not harmony vocals
    if has("bass", "sub"):
        return "bass"
    if has("kick", "snare", "oh", "tom", "toms", "hat", "hats", "perc", pre=("drum", "overhead", "cymbal")):
        return "drums"
    if has("gtr", "gtrs", pre=("guitar",)):
        return "guitar"
    if has("keys", "pad", "pads", pre=("piano", "synth", "organ", "rhodes")):
        return "keys"
    if has("harmonica", "harmonium"):
        return "other"
    if has("bv", "bvs", "bgv", "bgvs", "harm", "harms", "harmony", "harmonies", "double", "doubles", "doubled", "dbl",
           "stack", "stacks", "stacked") \
            or (has("backing", "backings") and not has("track", "tracks")):          # "Backing Track" is a bounce
        return "harmony"
    if has("vox", "lead", "vocal", "vocals", "singer"):
        return "lead vocal"
    return "other"


def role_of(track_name, label=None):
    r = guess_role(label) if label else "other"
    return r if r != "other" else guess_role(track_name)


def read_roles(scan_dir):
    """{track name: label} from DIR/raw/names/names.json (what `hypnomix name` wrote), or {}."""
    p = Path(scan_dir) / "raw" / "names" / "names.json"
    try:
        rows = json.loads(p.read_text(encoding="utf-8")).get("tracks", [])
        if not isinstance(rows, list):
            return {}
        return {r["old"]: str(r.get("final") or r.get("label") or "") for r in rows
                if isinstance(r, dict) and isinstance(r.get("old"), str) and r["old"]}
    except Exception:
        return {}


def read_findings(scan_dir):
    p = Path(scan_dir) / "findings.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return []
    if isinstance(d, dict):
        d = d.get("findings", [])
    return [f for f in d if isinstance(f, dict)] if isinstance(d, list) else []


FINDING_NEEDS = [
    ("deess", re.compile(r"sibil|harsh s|esses", re.I)),
    ("denoise", re.compile(r"hiss|noise floor|noisy", re.I)),
    ("eq", re.compile(r"low cut|under 80 ?hz|rumble", re.I)),
    ("compressor", re.compile(r"barely touches|squash|compress", re.I)),
]
MAIN_NEEDS = [("limiter", re.compile(r"true peak|ceiling|over -?1", re.I))]
MAIN_NAMES = {"", "main", "master", "mix", "main out", "master out"}


def finding_needs(findings, track_name, is_main):
    """{job: [finding ids]} for the findings on this track (Main also takes the mix-wide ones)."""
    out = {}
    low = track_name.lower()
    for f in findings:
        t = str(f.get("track") or "").strip().lower()
        if not (t == low or (is_main and t in MAIN_NAMES)):
            continue
        text = " ".join(str(f.get(k) or "") for k in ("tool", "kind", "problem"))
        fid = str(f.get("id") if f.get("id") is not None else f.get("n", ""))
        pairs = FINDING_NEEDS + (MAIN_NEEDS if is_main else [])
        for job, rx in pairs:
            if rx.search(text):
                out.setdefault(job, []).append((fid, str(f.get("problem") or "").strip()))
    return out


def _sentence(s, n=110):
    s = re.sub(r"\s+", " ", s).strip().rstrip(".")
    return (s[: n - 1].rstrip() + "…") if len(s) > n else s


# ------------------------------------------------------------------ the plan
def _live_main_devices(proj):
    """Live's model has no Main track: read its devices from the set (names only)."""
    from hypnomix.project.model import Device
    try:
        mt = proj.native.find(".//MainTrack")                # Live 12; Live 11 and older call it MasterTrack
        if mt is None:
            mt = proj.native.find(".//MasterTrack")
        chain = mt.find("./DeviceChain/DeviceChain/Devices") if mt is not None else None
        # native=d: the plan looks inside a rack on Main as it does on a track
        devs = [Device(name=_live_label(d), on=_live_on(d), native=d) for d in (list(chain) if chain is not None else [])]
        return devs
    except Exception:
        return []


def _reaper_main_devices(path):
    """REAPER keeps Main's chain in <MASTERFXLIST>; the model has no master track. Each plug-in is named by what it is
    and what it was called ("VST: ReaLimit (Cockos) Hypnomix · Limiter"), so both can say what job it does."""
    from hypnomix.project.model import Device
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    # MASTER_FX 0: the whole master chain is switched off (the track reader does the same with a track's FX line)
    chain_on = not any(re.match(r"\s*MASTER_FX\s+0\b", ln) for ln in lines)
    devs, depth, inside = [], 0, False
    boxes = []                                # the containers we are inside: is each one on?
    off = {}                                  # depth -> the BYPASS line waiting for the next plug-in at that depth
    for ln in lines:
        t = ln.strip()
        if not inside:
            if t.startswith("<MASTERFXLIST"):
                inside, depth = True, 1
            continue
        if t.startswith("<"):
            depth += 1
            if depth != len(boxes) + 2:       # a chunk inside a plug-in, not a plug-in of the chain
                continue
            if re.match(r"<CONTAINER\b", t):  # an FX container: its plug-ins are one level down, each with its own BYPASS
                boxes.append(not off.pop(depth - 1, False))
            elif re.match(r"<(VST3?|AU|JS|CLAP|LV2|DX)\b", t):
                quoted = re.findall(r'"([^"]*)"', t)
                head = t.split()[1] if len(t.split()) > 1 and not t.split()[1].startswith('"') else ""
                name = " ".join(x for x in [head] + quoted if x and not x.endswith(".dylib")).strip()
                devs.append(Device(name=name or t[1:].split()[0], on=chain_on and all(boxes) and not off.pop(depth - 1, False)))
        elif t == ">":
            if boxes and depth == len(boxes) + 1:
                boxes.pop()
            depth -= 1
            if depth == 0:
                break
        elif depth == len(boxes) + 1 and t.startswith("BYPASS"):
            f = t.split()
            off[depth] = f[1:2] == ["1"] or f[2:3] == ["1"]       # bypassed, or offline: neither works on the sound
    return devs


def _catalogue_items(catalogue):
    if catalogue is None:
        try:
            from hypnomix.store import catalogue as C
            catalogue = C.items()
        except Exception:
            return {}
    return {i["id"]: i for i in catalogue}


def plan(proj, found, roles=None, findings=None, with_defaults=None, catalogue=None, source="", keep_open=False):
    """The recommendations as the dict that goes into plugrecs.json. With `keep_open` every track also carries
    `open_jobs` (what it still needs, with the reason, even when no plug-in could be named for it) and a track with
    only such jobs is listed too (the Quick Mix & Master checklist answers them with HypnoMix's own plug-ins)."""
    from hypnomix.project.model import Track
    daw = proj.daw if proj.daw in HOSTS else "live"
    roles = roles or {}
    findings = findings or []
    products = installed_products(found, daw)
    cat = _catalogue_items(catalogue)
    hosted = {FORMAT_SHOW[f] for f in HOSTS[daw]}

    tracks = [t for t in proj.tracks if t.kind not in ("folder", "return", "master")
              and t.on and getattr(t, "active", True)]
    main = next((t for t in proj.tracks if t.kind == "master"), None)
    if main is None:
        main = Track(name="Main", index=len(proj.tracks), kind="master",
                     devices=_live_main_devices(proj) if proj.daw == "live"
                     else _reaper_main_devices(proj.path) if proj.daw == "reaper" else [])
    has_hm = any(is_hm_main(device_name(d)) or is_hm_main(d.name) for d in main.devices if d.on)
    if with_defaults is None:
        with_defaults = has_hm
    else:
        with_defaults = bool(with_defaults)

    out_tracks = []
    for t in tracks + [main]:
        is_main = t is main
        role = "master" if is_main else role_of(t.name, roles.get(t.name))
        needs = {}                                       # job -> (why list, because list)

        def add(job, why, because):
            w, b = needs.setdefault(job, ([], []))
            if why not in w:
                w.append(why)
            if because not in b:
                b.append(because)
        for job in JOBS:
            if (role, job) in ROLE_WHY:
                add(job, ROLE_WHY[(role, job)], "role")
        for job, hits in finding_needs(findings, t.name if not is_main else "Main", is_main).items():
            for fid, problem in hits:
                add(job, f"The scan found: {_sentence(problem)}." if problem else "The scan flagged this.",
                    f"finding:{fid}")
        live_devs, up, seen = working_devices(t.devices), t.parent, {id(t)}
        while up is not None and id(up) not in seen and len(seen) < GROUP_DEPTH:
            seen.add(id(up))                             # a group's chain works on every track in it; a damaged set
            live_devs += working_devices(up.devices)     # whose groups name each other must not go round for ever
            up = up.parent
        matches = [m for d in live_devs for m in match_names(d)]
        names = [n for n, _ in matches] + [d.name for d in live_devs]
        covered = set()
        for job in JOBS:
            if any(does_job(n, job) if known else _hit(n, JOB_KEYS[job]) for n, known in matches):
                covered.add(job)
        if with_defaults:
            if daw == "ardour":
                if is_main:
                    covered.add("limiter")
            elif is_main:
                covered |= {"eq", "compressor", "limiter", "meter"} if daw == "live" else {"meter"}
        if any(re.search(r"hypnomixprobe", PL.norm(n)) for n in names):
            covered.add("meter")
        recs, open_jobs = [], []
        for job in JOBS:
            if job not in needs or job in covered:
                continue
            why, because = list(needs[job][0]), needs[job][1]
            open_jobs.append(dict(job=job, why=" ".join(why)))
            if with_defaults and daw == "ardour" and t.kind != "midi" and job in ("eq", "compressor"):
                where = "Main" if is_main else "this track"
                why.insert(0, f"The copy has an {STOCK['ardour'][job]} at its neutral setting on {where}; set it or swap it.")
            cands = []
            for nm, p in products.items():
                if job not in p["jobs"]:
                    continue
                if (p["only"] == "main" and not is_main) or (p["only"] == "vocal" and role not in VOCAL) \
                        or (p["only"] == "track" and is_main):
                    continue
                cands.append((p["rank"], nm, p))
            cands.sort(key=lambda c: (c[0], c[1].lower()))
            inst = [dict(name=nm, formats=[FORMAT_SHOW[f] for f in FORMAT_ORDER if f in p["formats"]], paid=p["paid"])
                    for _, nm, p in cands[:3]]
            stock = STOCK[daw].get(job)
            if daw == "live" and job == "compressor" and is_main:
                stock = "Glue Compressor"
            store = None
            if not inst:
                sid = STORE.get(job)
                if job == "limiter" and not is_main:
                    sid = None
                it = cat.get(sid) if sid else None
                if it and (not it.get("formats") or hosted & {str(x).upper() for x in it["formats"]}):
                    store = dict(id=sid, name=it["name"])
            if not (inst or stock or store):
                continue                                 # nothing to name: a recommendation with no option is noise
            recs.append(dict(job=job, label=LABEL[job], why=" ".join(why), because=because,
                             installed=inst, stock=stock, store=store))
        if recs or (keep_open and open_jobs):
            row = dict(track="Main" if is_main else t.name, role=role, kind="master" if is_main else t.kind,
                       has=[device_name(d) for d in t.devices], recs=recs)
            if keep_open:
                row["open_jobs"] = open_jobs
            out_tracks.append(row)
    return dict(version=1, source=source, daw=daw, installed_count=len(products), with_defaults=with_defaults,
                nothing_more=not out_tracks, tracks=out_tracks)


# ------------------------------------------------------------------ words
def _join_or(parts):
    return "; or ".join(parts)


def rec_line(rec, daw):
    parts = []
    if rec["installed"]:
        names = ", ".join(i["name"] for i in rec["installed"])
        parts.append(f"you have {names}")
    if rec["stock"]:
        parts.append(f"{DAW_NAME[daw]}'s {rec['stock']}")
    if rec["store"]:
        parts.append(f"the free {rec['store']['name']} from the HypnoMix store (id {rec['store']['id']})")
    how = _join_or(parts) if parts else "nothing free is known for this one in your DAW"
    return f"{rec['label']} — {how}. {rec['why']}"


def to_markdown(doc):
    lines = ["# Plug-in recommendations", "",
             f"For {doc['source'] or 'this song'} in {DAW_NAME.get(doc['daw'], doc['daw'])}. Advice only: nothing was "
             f"changed in your set. {doc['installed_count']} of your installed plug-ins were recognised.", ""]
    if doc["nothing_more"]:
        lines.append("Nothing more is needed: every track already has what its role and the scan call for.")
    for t in doc["tracks"]:
        lines += [f"## {t['track']} ({t['role']})", ""]
        lines += [f"- {rec_line(r, doc['daw'])}" for r in t["recs"]]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def summary(doc):
    if doc["nothing_more"]:
        return "Nothing more is needed: every track already has what its role and the scan call for."
    lines = []
    for t in doc["tracks"]:
        lines.append(f"{t['track']} ({t['role']})")
        lines += [f"  {rec_line(r, doc['daw'])}" for r in t["recs"]]
    return "\n".join(lines)


# ------------------------------------------------------------------ command
def found_rows(rescan=False):
    from hypnomix.workflow import prefs as P
    rows = [] if rescan else (P.get(P.load(), "tools.plugins_found", []) or [])
    rows = [r for r in rows if isinstance(r, dict)]
    return rows if rows else PL.scan()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hypnomix plugrecs", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("song", help="the Live set (.als), REAPER project (.rpp) or HypnoMix Studio session (.ardour)")
    ap.add_argument("--scan", metavar="DIR", help="a scan folder: track roles and findings")
    ap.add_argument("--out", metavar="DIR", help="where plugrecs.json and PLUGRECS.md go")
    ap.add_argument("--json", action="store_true", help="print the result as data")
    ap.add_argument("--with-defaults", action="store_true", help="count HypnoMix Main as covering what it builds")
    ap.add_argument("--rescan-plugins", action="store_true", help="look for installed plug-ins again now")
    a = ap.parse_args(argv)
    song = Path(a.song).expanduser()
    if not song.exists():
        print(f"{a.song} does not exist: give a Live set, a REAPER project or a HypnoMix Studio session.", file=sys.stderr)
        sys.exit(2)
    scan_dir = Path(a.scan).expanduser() if a.scan else None
    if scan_dir is not None and not scan_dir.is_dir():
        print(f"{a.scan} is not a folder: give the folder a scan wrote.", file=sys.stderr)
        sys.exit(2)
    from hypnomix import project
    try:
        proj = project.load(song)
    except SystemExit as e:
        print(e.code if isinstance(e.code, str) else f"{song.name} could not be read.", file=sys.stderr)
        sys.exit(2)
    except Exception as e:
        print(f"{song.name} could not be read: {e}", file=sys.stderr)
        sys.exit(2)
    roles = read_roles(scan_dir) if scan_dir else {}
    findings = read_findings(scan_dir) if scan_dir else []
    doc = plan(proj, found_rows(a.rescan_plugins), roles, findings, True if a.with_defaults else None,
               source=song.name)
    from hypnomix.core import atomic, paths
    od = paths.out_at(a.out, "plugrecs", song.stem) if (a.out or not scan_dir) else scan_dir
    atomic.write_json(od / "plugrecs.json", doc)
    atomic.write_text(od / "PLUGRECS.md", to_markdown(doc))
    if a.json:
        print(json.dumps(doc, indent=1))
    else:
        print(summary(doc))
        print(f"→ {od / 'PLUGRECS.md'}")


if __name__ == "__main__":
    main()
