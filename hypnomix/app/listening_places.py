"""Which finished songs HypnoMix has made on this computer, and which song a loose sound file belongs to.

The Listening Zone (listening_api.py) shows two kinds of song. The first are the folders the person keeps songs in: that is
remix_desk.py's own work. The second are looked up here:

  loose files      sound files that lie directly in the folder the person chose
  made here        what HypnoMix itself wrote: masters, mixes, versions and release files, fixed songs from a scan, recordings of
                   the main output, and exports from HypnoDAW. Only those few folders are looked at, never the whole disk

Files that are takes of one song ("Night (automix)", "Night (master)", "Night (master 2)") become one song with a Mix and a
Master that has two versions. Nothing is opened, moved or changed: names and dates are all that is read.
"""
import json
import os
import re
from pathlib import Path

MOST_FILES = 4000                   # per look, so that a strange folder cannot hold the app up
# the word a file name ends with -> the take it is, the most telling first
TAKES = (("Instrumental", r"instrumental"), ("A cappella", r"a ?cappella|acapella"), ("TV mix", r"tv mix"), ("Radio edit", r"radio edit"),
         ("Rebalanced", r"rebalanced[^()]*"), ("Master", r"master(?:ed)?"), ("Mix", r"auto ?mix|balance mix|mix(?: ?down)?|fader [^()]*"))
MAIN, RELEASE = "Main version", "Release"
FIRST = ("Master", "Mix", MAIN)     # the takes a new song is listed with, in this order; the others follow
ANY = "|".join(p for _, p in TAKES)
BRACKETS = re.compile(rf"[\s_-]*[(\[](?P<take>{ANY})(?:\s+(?P<n>\d{{1,3}}))?[)\]]$", re.I)
PLAIN = re.compile(rf"(?:[\s_]+|\s*-\s*)(?P<take>{'|'.join(p for t, p in TAKES if t not in ('Rebalanced',))})(?:[\s_-]*(?P<n>\d{{1,3}}))?$", re.I)
NUMBER = re.compile(r"[\s_-]+[(\[]?v(?:er(?:sion)?)?[\s._]?(?P<n>\d{1,3})[)\]]?$|\s*[(\[](?P<m>\d{1,2})[)\]]$", re.I)
SMALLER = re.compile(r"[\s_-]*(?:[(\[](?:16-44|16-bit)[)\]]|16-44)$", re.I)          # the same sound once more, for a CD
QUALITY = re.compile(r"[\s_-]*[(\[]24-bit[)\]]$", re.I)
STEM = re.compile(r"_(vocals?|voice|drums?|bass|other|guitars?|piano|keys|synths?|strings|fx|music|perc(ussion)?)$", re.I)
BEST = (".wav", ".flac", ".aif", ".aiff", ".mp3", ".m4a")


def split_name(stem):
    """(the song's title, the take, the number of the version or 1) of a file name without its ending."""
    title, takes, number = stem.strip(), [], None
    while True:
        found = BRACKETS.search(title) or NUMBER.search(title) or PLAIN.search(title)
        left = title[:found.start()].strip(" _-") if found else ""
        if not left:                                                # "Master.wav" is a title, not a take of nothing
            break
        parts = found.groupdict()
        if parts.get("take"):
            takes.append(next(i for i, (_, p) in enumerate(TAKES) if re.fullmatch(p, parts["take"], re.I)))
        if number is None and (parts.get("n") or parts.get("m")):
            number = int(parts.get("n") or parts["m"])
        title = left
    return title, TAKES[min(takes)][0] if takes else MAIN, max(1, number or 1)


def _sounds(folder, endings):
    """The sound files directly in a folder: {name: entry}, without hidden ones and links."""
    out = {}
    try:
        with os.scandir(folder) as found:
            for e in found:
                if len(out) >= MOST_FILES:
                    break
                if e.name[:1] not in "._~$" and os.path.splitext(e.name)[1].lower() in endings and e.is_file(follow_symlinks=False):
                    out[e.name] = e
    except OSError:
        pass
    return out


def _one_of_each(names):
    """Without what is the same sound in another file format, a CD copy, or a stem of a song that is there."""
    best = {}
    for name in names:
        stem, ending = os.path.splitext(name)
        if SMALLER.search(stem):
            continue
        plain = QUALITY.sub("", stem)
        old = best.get(plain.casefold())
        if old is None or BEST.index(ending.lower()) < BEST.index(os.path.splitext(old)[1].lower()):
            best[plain.casefold()] = name

    def is_stem(stem):
        return any(stem[:at] in best and not stem[at + 1:].isdigit() for at in range(1, len(stem)) if stem[at] == "_") or STEM.search(stem)
    return [name for stem, name in best.items() if not is_stem(stem)]


def _found(folder, root, note, endings, title=None, take=None):
    """What a folder holds, one entry a sound: title, take, number, path, root, note, changed."""
    here = _sounds(folder, endings)
    out = []
    for name in _one_of_each(here):
        t, k, n = split_name(QUALITY.sub("", os.path.splitext(name)[0]))
        try:
            st = here[name].stat()
        except OSError:                                             # gone again
            continue
        if st.st_size:
            out.append({"title": title or t, "take": take or k, "number": n, "path": Path(folder) / name, "root": root, "note": note,
                        "changed": st.st_mtime})
    return out


def _folders(folder):
    try:
        with os.scandir(folder) as found:
            return sorted((Path(e.path) for e in found if e.name[:1] not in "._~$" and e.is_dir(follow_symlinks=False)), key=lambda p: p.name.casefold())[:1000]
    except OSError:
        return []


def _real(path):
    try:
        return Path(path).resolve()
    except (OSError, RuntimeError):
        return Path(path).absolute()


def loose(folder, endings):
    """The songs among the files that lie directly in the chosen folder."""
    return _found(folder, folder, "", endings)


def roots():
    """The few folders HypnoMix writes finished sound to: (name, folder)."""
    from hypnomix.app import diskcare as DC
    work = _real(DC.app_home())
    return {"out": work / "hypnomix-out", "scan": work / "scan", "bounces": work / "bounces", "new": work / "new versions",
            "exports": _real(DC.user_home() / "Music" / "HypnoMix Exports")}


def made(endings):
    """Every finished song HypnoMix wrote itself."""
    at, out = roots(), []
    o = at["out"]
    out += _found(o / "master", o, "Mastered in HypnoMix", endings)
    for kind, note in (("automix", "Mixed in HypnoMix"), ("versions", "Made from your mix in HypnoMix"), ("rebalance", "Rebalanced in HypnoMix"),
                       ("balance", "Balanced in HypnoMix")):
        for d in _folders(o / kind):
            out += _found(d, o, note, endings)
    for d in _folders(o / "release"):
        out += _found(d, o, "The files for your release", endings, title=_release_title(d), take=RELEASE)
    for scan in _folders(at["scan"]):
        for d in _folders(scan / "fixed"):
            if re.match(r"(master|automix|balance)\b", d.name, re.I):
                out += _found(d, at["scan"], "Made in the Review", endings)
    out += _found(at["bounces"], at["bounces"], "Recorded from your main output", endings, title="Recordings of your main output", take="Main output")
    out += _found(at["exports"], at["exports"], "Exported from HypnoDAW", endings)
    return out[:MOST_FILES]


def _release_title(folder):
    """The title the person typed for the release; the folder is called "Artist - Title"."""
    try:
        title = json.loads((folder / "release.json").read_text(encoding="utf-8")).get("title")
        if isinstance(title, str) and title.strip():
            return title.strip()
    except (OSError, ValueError, AttributeError):
        pass
    return folder.name.split(" - ", 1)[-1]


def group(found):
    """{title without case: [entries, in the order their versions get]}"""
    songs = {}
    for f in sorted(found, key=lambda f: (FIRST.index(f["take"]) if f["take"] in FIRST else len(FIRST), f["take"], f["number"], f["changed"], str(f["path"]))):
        songs.setdefault(" ".join(f["title"].casefold().split()), []).append(f)
    return songs
