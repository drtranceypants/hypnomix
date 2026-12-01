"""The store's catalogue (catalogue.json next to this file): load it, check it, search it.

Every item says what it is (kind), who makes it (vendor), its exact licence and whether it is open source, its
formats, whether it runs natively on Apple Silicon (true, false, or null for "not checked"), its homepage, and
where it is downloaded from:

  {"type": "github", "repo": "owner/name", "asset": "<regex>", "tag": "<optional tag, else the latest release>",
   "sha256": "<optional; only meaningful with a tag>"}
  {"type": "url", "url": "https://…", "version": "…", "sha256": "<optional>"}
  {"type": "page", "note": "…"}         the publisher does not allow direct downloads: the store opens the page

Optional fields: "size" ("190 MB", "3 GB": about how big the download is; it sets the store's download limit and its
free-space check) and "credit" (the credit line a licence REQUIRES, e.g. CC-BY; it is shown in the item's details and
is mandatory for the CC-BY licences). Personal names appear only there; elsewhere use the project or organisation.
Also optional: "note" (one or two plain sentences a person should know BEFORE installing: an old nightly build, an
unsigned build that needs approval in System Settings, an installer that installs for all users and asks for a password;
shown in the item's details), "mpe" (true only where the maker documents MPE, per-note pitch bend, pressure and slide from
controllers that send them; leave it out otherwise) and "mpe_note" (one sentence: what the maker documents and how MPE is
switched on in that instrument; required when "mpe" is true) and "mpe_level" (only with "mpe": leave it out for an
instrument whose maker documents MPE and how to switch it on; "partial" where the maker only hints at it or you have to
build the MPE part yourself; "tool" for something that is not an instrument, such as a MIDI plug-in that makes MPE).

A catalogue is checked when it is loaded (validate below): a bad one is refused, not used.
"""
import json
import re
import unicodedata
import urllib.parse
from pathlib import Path

HERE = Path(__file__).with_name("catalogue.json")

KINDS = ("effect", "instrument", "synth", "drum kit", "sample pack", "sfz instrument")
CONTENT_KINDS = ("drum kit", "sample pack", "sfz instrument")          # files, not plug-ins
CATEGORIES = ("synth", "instrument", "effect", "mixing", "mastering", "drum kit", "sample pack", "loops", "clips", "sfz instrument")
DAWS = ("Ableton Live", "REAPER", "HypnoMix Studio")
_CATEGORY_ALIASES = {
    "synths": "synth",
    "synthesizer": "synth",
    "synthesizers": "synth",
    "instruments": "instrument",
    "effects": "effect",
    "fx": "effect",
    "mix": "mixing",
    "master": "mastering",
    "drum kits": "drum kit",
    "drums": "drum kit",
    "soundpack": "sample pack",
    "soundpacks": "sample pack",
    "sound pack": "sample pack",
    "sound packs": "sample pack",
    "sample packs": "sample pack",
    "samples": "sample pack",
    "loop": "loops",
    "clip": "clips",
    "sfz": "sfz instrument",
}
FORMATS = ("VST3", "AU", "CLAP", "LV2", "VST", "AAX", "SFZ", "SF2", "WAV", "FLAC")
METHODS = ("bundles", "pkg", "content", "page")
# SPDX ids (and "freeware" for closed, free-to-use software). Add to this list when a new licence appears.
LICENCES = ("GPL-2.0", "GPL-2.0-or-later", "GPL-3.0", "AGPL-3.0", "LGPL-2.1", "LGPL-3.0", "MIT", "BSD-2-Clause",
            "BSD-3-Clause", "ISC", "Apache-2.0", "MPL-2.0", "CC0-1.0", "CC-BY-3.0", "CC-BY-4.0", "CC-BY-SA-3.0",
            "CC-BY-SA-4.0", "freeware")
OPEN = {"GPL-2.0", "GPL-2.0-or-later", "GPL-3.0", "AGPL-3.0", "LGPL-2.1", "LGPL-3.0", "MIT", "BSD-2-Clause",
        "BSD-3-Clause", "ISC", "Apache-2.0", "MPL-2.0", "CC0-1.0", "CC-BY-3.0", "CC-BY-4.0", "CC-BY-SA-3.0", "CC-BY-SA-4.0"}
MPE_LEVELS = {"partial": "MPE (partial)", "tool": "MPE tool"}   # what the mark reads; no level reads "MPE"


def mpe_mark(it):
    """The short mark for an item: "MPE" (the maker documents it), "MPE (partial)" (hinted at, or you build it yourself),
    "MPE tool" (not an instrument), or "" when the item has no MPE field."""
    return (MPE_LEVELS.get(it.get("mpe_level"), "MPE")) if it.get("mpe") else ""


TEXT_MAX = {"note": 500, "mpe_note": 400}        # longest optional free text, in characters
REQUIRED = ("id", "name", "kind", "vendor", "licence", "open_source", "formats", "macos_arm64", "homepage", "about",
            "source", "method")


class CatalogueError(ValueError):
    """The catalogue file is not valid (the message lists every problem)."""


def load(path=None, check=True):
    """The catalogue as a dict. It is validated first (ids and names must be safe as path parts, downloads https
    only), because the installer uses them to build folders and file names. check=False is for `store check`, which
    lists the problems itself."""
    data = json.loads(Path(path or HERE).read_text(encoding="utf-8"))
    if check:
        errs = validate(data)
        if errs:
            raise CatalogueError("the store's catalogue is not valid, so nothing was used from it: " + "; ".join(errs[:6])
                                 + (f" (and {len(errs) - 6} more)" if len(errs) > 6 else ""))
    return data


def items(path=None):
    return load(path)["items"]


def get(item_id, path=None):
    for it in items(path):
        if it["id"] == item_id:
            return it
    raise KeyError(f"no item {item_id!r} in the store's catalogue")


def safe_part(name):
    """True when name is fine as one file or folder name: not empty, not . or .., not a hidden name (nor just an
    extension such as ".pkg"), no slash, backslash, colon, and no control or invisible formatting character (the kind
    that can make a name display backwards)."""
    name = str(name)
    return (bool(name.strip()) and name.strip() not in (".", "..") and not name.startswith(".")
            and not re.search(r"[/\\:\x00-\x1f]", name) and name == name.strip()
            and not any(unicodedata.category(ch) in ("Cc", "Cf") for ch in name))


def url_filename(url):
    """The file name a download URL ends in, decoded (%2F stays a slash so it can be refused) -> str or ''."""
    return urllib.parse.unquote(urllib.parse.urlparse(str(url)).path.rsplit("/", 1)[-1])


_SIZE = re.compile(r"^(\d+(?:\.\d+)?) ?(KB|MB|GB)$")


def size_bytes(item):
    """The catalogue's rough size for an item ("190 MB", "3 GB") in bytes, or 0 when it does not say."""
    m = _SIZE.match(str(item.get("size", "")).strip())
    return int(float(m.group(1)) * {"KB": 1e3, "MB": 1e6, "GB": 1e9}[m.group(2)]) if m else 0


def verification(item):
    """How a download of this item can be checked before it is trusted:
       "pinned"  the catalogue holds the publisher's sha256 (url items, or a github item with a fixed tag)
       "github"  checked against the fingerprint GitHub publishes for the release file, when it publishes one
       "none"    nothing to check it against: the person must confirm, in plain words, that it is not verified"""
    s = item["source"]
    if s.get("sha256"):
        return "pinned"
    return "github" if s.get("type") == "github" else "none"


def _https_ok(url):
    """True for an https URL with a host and no user:password@ part (a link like https://good.example@evil.example/x
    would otherwise look right at a glance)."""
    try:
        p = urllib.parse.urlparse(str(url))
        return str(url).startswith("https://") and bool(p.hostname) and "@" not in p.netloc
    except ValueError:
        return False


def validate(data):
    """-> a list of problems (empty when the catalogue is good)."""
    errs = []
    if not isinstance(data, dict):
        return ["the catalogue must be a JSON object"]
    if data.get("schema") != 1:
        errs.append("schema must be 1")
    if not re.match(r"^\d{4}\.\d{1,2}\.\d{1,2}$", str(data.get("version", ""))):
        errs.append("version must look like 2026.11.26")
    seen = set()
    if not isinstance(data.get("items"), list):
        return errs + ["items must be a list"]
    for n, it in enumerate(data["items"]):
        if not isinstance(it, dict):
            errs.append(f"item {n}: must be an object")
            continue
        where = str(it.get("id") or f"item {n}")
        if not isinstance(it.get("source"), dict):
            errs.append(f"{where}: source must be an object")
            continue
        for k in REQUIRED:
            if k not in it:
                errs.append(f"{where}: missing {k}")
        if errs and errs[-1].startswith(f"{where}: missing"):
            continue
        if not isinstance(it["id"], str) or not re.match(r"^[a-z0-9][a-z0-9-]*$", it["id"]):
            errs.append(f"{where}: id must be a string of lower-case letters, digits and dashes")
            continue
        if not isinstance(it["name"], str) or not safe_part(it["name"]) or it["name"].startswith((".", "~")):
            errs.append(f"{where}: name must be usable as a folder name (not empty, not starting with . or ~, no / \\ : or control characters)")
        if "size" in it and not _SIZE.match(str(it["size"]).strip()):
            errs.append(f"{where}: size must look like '190 MB' or '3 GB'")
        if "credit" in it and not (isinstance(it["credit"], str) and it["credit"].strip()):
            errs.append(f"{where}: credit must be a non-empty line of text")
        for k, most in TEXT_MAX.items():
            if k in it and not (isinstance(it[k], str) and it[k].strip() and len(it[k]) <= most and "\n" not in it[k]):
                errs.append(f"{where}: {k} must be one short paragraph of text (1 to {most} characters)")
        if "mpe" in it and it["mpe"] is not True:
            errs.append(f"{where}: mpe must be true (leave it out when the maker does not document MPE)")
        if it.get("mpe") is True and not isinstance(it.get("mpe_note"), str):
            errs.append(f"{where}: an item with mpe true needs an mpe_note (what the maker documents, and how it is switched on)")
        if "mpe_level" in it and (it.get("mpe") is not True or it["mpe_level"] not in MPE_LEVELS):
            errs.append(f"{where}: mpe_level is partial or tool, and only for items with mpe true")
        if "mpe_note" in it and it.get("mpe") is not True:
            errs.append(f"{where}: mpe_note is only for items with mpe true")
        if str(it["licence"]).startswith("CC-BY") and not str(it.get("credit", "")).strip():
            errs.append(f"{where}: the licence {it['licence']} requires a credit: add a 'credit' field")
        if it["id"] in seen:
            errs.append(f"{where}: duplicate id")
        seen.add(it["id"])
        if it["kind"] not in KINDS:
            errs.append(f"{where}: kind {it['kind']!r} is not one of {KINDS}")
        if "category" in it and it["category"] not in CATEGORIES:
            errs.append(f"{where}: category {it['category']!r} is not one of {CATEGORIES}")
        if "tags" in it and (not isinstance(it["tags"], list) or not all(isinstance(t, str) and t.strip() and t == t.lower() for t in it["tags"])):
            errs.append(f"{where}: tags must be a list of non-empty lower-case strings")
        if "daws" in it and (not isinstance(it["daws"], list) or not it["daws"] or any(d not in DAWS for d in it["daws"])):
            errs.append(f"{where}: daws must be some of {DAWS}")
        if it["licence"] not in LICENCES:
            errs.append(f"{where}: licence {it['licence']!r} is not a known SPDX id (or 'freeware')")
        if not isinstance(it["open_source"], bool) or it["open_source"] != (it["licence"] in OPEN):
            errs.append(f"{where}: open_source must be {it['licence'] in OPEN} for {it['licence']}")
        if not isinstance(it["formats"], list) or not it["formats"] or any(f not in FORMATS for f in it["formats"]):
            errs.append(f"{where}: formats must be some of {FORMATS}")
        if it["macos_arm64"] not in (True, False, None):
            errs.append(f"{where}: macos_arm64 must be true, false or null")
        if not _https_ok(it["homepage"]):
            errs.append(f"{where}: homepage must be https, with a host and no user name or password in it")
        if it["method"] not in METHODS:
            errs.append(f"{where}: method must be one of {METHODS}")
        if it["method"] != "page" and (it["kind"] in CONTENT_KINDS) != (it["method"] == "content"):
            errs.append(f"{where}: content kinds (and only they) install as method 'content'")
        s = it["source"]
        t = s.get("type")
        if t == "github":
            if not re.match(r"^[\w.-]+/[\w.-]+$", str(s.get("repo", ""))) or ".." in str(s.get("repo", "")):
                errs.append(f"{where}: github source needs repo 'owner/name'")
            if "tag" in s and not re.match(r"^[\w.+-]+$", str(s["tag"])):
                errs.append(f"{where}: github tag must be letters, digits and . _ + - only")
            if s.get("sha256") and (not s.get("tag") or not re.match(r"^[0-9a-f]{64}$", str(s["sha256"]))):
                errs.append(f"{where}: a github sha256 must be 64 lower-case hex digits and needs a fixed tag")
            try:
                re.compile(str(s.get("asset", "")))
                if not s.get("asset"):
                    raise re.error("empty")
            except re.error as e:
                errs.append(f"{where}: asset pattern: {e}")
        elif t == "url":
            if not _https_ok(s.get("url", "")):
                errs.append(f"{where}: url sources must be https, with a host and no user name or password in it")
            elif not safe_part(url_filename(s["url"])):
                errs.append(f"{where}: the download's file name ({url_filename(s['url'])!r}) is not a plain file name")
            if not s.get("version"):
                errs.append(f"{where}: url sources need a version")
            if s.get("sha256") and not re.match(r"^[0-9a-f]{64}$", str(s["sha256"])):
                errs.append(f"{where}: sha256 must be 64 lower-case hex digits")
        elif t == "page":
            if it["method"] != "page":
                errs.append(f"{where}: a page source installs as method 'page'")
        else:
            errs.append(f"{where}: source type must be github, url or page")
    return errs


def item_category(it):
    """The item's normalized category (falls back to its kind when no explicit category is set)."""
    return it.get("category") or it["kind"]


def _normalize_category(category):
    c = str(category or "").strip().lower()
    return _CATEGORY_ALIASES.get(c, c)


def by_category(its):
    """Group items into an ordered dict keyed by normalized category."""
    groups = {}
    for cat in CATEGORIES:
        matched = [it for it in its if item_category(it) == cat]
        if matched:
            groups[cat] = matched
    for it in its:
        cat = item_category(it)
        if cat not in groups:
            groups.setdefault(cat, []).append(it)
    return groups


def search(its, q="", kind="", fmt="", licence="", open_source=None, mpe=None, category="", tag="", daw=""):
    """Filter items. q matches name, vendor, about, kind, category, tags, daws, formats and licence;
    category filters by normalized type/category (accepting plural/common aliases like 'synths', 'soundpacks',
    'loops', 'mixing', 'mastering'); tag filters by a tag; daw filters by DAW compatibility
    (e.g. 'Ableton Live', 'REAPER', 'HypnoMix Studio'); licence 'open' / 'freeware' or an exact id;
    mpe=True keeps only the items with an MPE mark (MPE, MPE (partial) or MPE tool)."""
    words = [w for w in q.lower().split() if w]
    cat_want = _normalize_category(category)
    tag_want = str(tag or "").strip().lower()
    daw_want = str(daw or "").strip().lower()
    out = []
    for it in its:
        tags = [t.lower() for t in it.get("tags", [])]
        daws = [d.lower() for d in it.get("daws", [])]
        cat = item_category(it).lower()
        hay = " ".join([
            it["name"], it["vendor"], it["about"], it["kind"], cat,
            " ".join(tags), " ".join(daws), " ".join(it["formats"]), it["licence"],
        ]).lower()
        if any(w not in hay for w in words):
            continue
        if kind and it["kind"] != kind:
            continue
        if cat_want and cat != cat_want and it["kind"].lower() != cat_want and cat_want not in tags:
            continue
        if tag_want and tag_want not in tags:
            continue
        if daw_want and not any(daw_want == d or daw_want in d for d in daws):
            continue
        if fmt and fmt not in it["formats"]:
            continue
        if licence == "open" and not it["open_source"] or licence == "freeware" and it["open_source"]:
            continue
        if licence not in ("", "open", "freeware") and it["licence"] != licence:
            continue
        if open_source is not None and it["open_source"] != open_source:
            continue
        if mpe and not it.get("mpe"):
            continue
        out.append(it)
    return out
