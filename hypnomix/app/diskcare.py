"""Disk care: the app clears out the bulky files HypnoMix leaves behind, so the disk doesn't fill up.

While the app is open it looks once an hour. It cleans when a week has passed since the last clean, or straight
away when the disk is nearly full (under 8% free, counted as at most 50 GB and at least 20 GB, so a big disk is not
"nearly full" with 70 GB left); then it uses shorter ages too. Nothing to set up: it's on by default and can be
switched off, previewed and run by hand from the "free" button in the app's header.

It tells you (a macOS notification) only when it freed more than 1 GB, when the disk got fuller than at its last
notice (ok -> low -> critical), or once a day while it stays low: never every hour. HYPNOMIX_DISKCARE=off in the
environment keeps the hourly look from starting at all (test and preview copies of the app use it).

What it removes, and only that:
  cache     ~/.hypnomix/cache/render and renders: rendered audio kept to speed up a re-run, idle 7 days;
            cache/teach (the Teacher tab's audio examples, made again on demand), idle 14 days
            (1 when the disk is nearly full; the pitch cache only then, idle 14 days)
  scans     audio inside HypnoMix scan folders (the app's own, and any folder in "watch") once the whole scan
            has been idle 14 days: A/B clips and renders. Findings, decisions and reports stay, so the review
            still opens; "Make A/B clips" builds the clips again
  out       audio in hypnomix-out folders (the app's own and in watched folders), idle 14 days
  temp      HypnoMix's OWN temporary folders, named hypnomix-render-…, hypnomix-work-… (and tidy, alignset, ab), in
            ~/.hypnomix/cache/tmp and in the system temp folder, idle 1 day. A command removes its own when it ends;
            these are the ones a crash, a power cut or "kill -9" left behind
  bounces   the app's master bounces older than 30 days; the newest 5 always stay
  store     the Store's leftovers in ~/.hypnomix/store: unfinished downloads (work, idle 2 days), installer packages it kept
            for you to run (idle 30 days; "Show installer" says when one was cleared), and plug-ins it moved aside when
            you confirmed a replace (trash, 60 days); all of these go sooner when the disk is nearly full
  crashes   crash records (<HypnoMix home>/crashes, written when HypnoMix hits a bug; see `hypnomix report`): listed with
            their size, and only the newest 20 are kept (older ones go, whatever their age). Nothing in them was sent anywhere
  wavs      only if you switch it on: WAV / AIFF files at the top of Desktop and Downloads, older than 30 days.
            They are moved to ~/.hypnomix/holding, not deleted, and deleted from there 14 days later
            ("Restore" puts the last batch back)

A folder in "watch" must exist inside your home folder, and not be the home folder itself, the top of the disk,
Library, or all of Music, Desktop or Documents (a folder inside those is fine): the settings refuse it and say why.
A folder saved earlier that no longer qualifies (a project folder on an external drive, say) is not cleaned any more,
but it is still READ, so the audio its projects use stays protected. The settings list it as "not cleaned" and why.

Never removed: an audio file any Live, REAPER or HypnoDAW project on this computer uses (projects under Music,
Documents, Desktop and the watched folders are read for this), a file named "final" or "master", anything
changed in the last hour, and anything while a job is running.

Older versions of devices, duck, cliplevel and tidy left their renders in the system temp folder under random names
(tmpwack_btj) that say nothing about who made them. Disk care NEVER removes those by itself: it counts the ones that
look like them (a folder named tmp plus 8 letters or digits, a day old, holding only .wav files and at most a
names.json, or only a small names.json) and offers them in its list ("Older versions left N folders ... Clear them"), with their size and a few
file names, for the person to clear with one click (`clear_old`, which removes only folders it re-checks and offers).

  python -m hypnomix.app.diskcare            what it would remove now (changes nothing)
  python -m hypnomix.app.diskcare --run      clean now
  python -m hypnomix.app.diskcare --clear-old   list the old unprefixed temp folders described above, ask, then remove them
                                                (--yes answers for you when there is no terminal)
"""
import html, json, os, re, shutil, subprocess, sys, threading, time, unicodedata
from datetime import datetime
from pathlib import Path

from hypnomix.core import atomic
from hypnomix.core.paths import private_dir

DAY = 86400
GB = 1e9
LOCK = threading.Lock()
STATE_LOCK = threading.RLock()            # every read-change-write of diskcare.json: the hourly look and a click
AUDIO = {".wav", ".aif", ".aiff", ".flac", ".mp3", ".m4a", ".ogg", ".npy", ".mov", ".mp4"}
LOOSE = {".wav", ".aif", ".aiff"}
PROTECT = re.compile(r"final|master", re.I)
ACTIVE_S = 3600
SKIP_DIRS = {".git", "node_modules", "Library", "Backup", "__pycache__", ".venv", "AppData"}
RUNNING = {"busy": False}


# ---------------------------------------------------------------- where things are (read at call time, for tests)
def user_home():
    return Path(os.environ.get("HYPNOMIX_USER_HOME", "~")).expanduser()


def hx_home():
    return Path(os.environ.get("HYPNOMIX_HOME", "~/.hypnomix")).expanduser()


def app_home():
    return Path(os.environ.get("HYPNOMIX_APP_HOME", "~/Documents/Hypnomix")).expanduser()


def state_file():
    return hx_home() / "diskcare.json"


def holding():
    return hx_home() / "holding"


def load():
    try:
        d = json.loads(state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}                      # a file that holds something else reads as no settings


def save(s):
    """Mode 0600, in the 0700 HypnoMix folder, and whole or not at all (a temporary file swapped in): a write that a
    crash cut off, or that the hourly look read half way, would otherwise read as "no settings" and the next save
    would write that back, forgetting the watched folders."""
    f = state_file()
    with STATE_LOCK:
        private_dir(f.parent)
        atomic.write_text(f, json.dumps(s, indent=1), backup=False)
        try:
            os.chmod(f, 0o600)
        except OSError:
            pass


def _num(v):
    """A saved time or size as a number, 0 when it is not one (a file edited by hand)."""
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _fsize(p):
    """A file's own size, 0 when it cannot be read (it went away since it was listed, or it is a link to nothing):
    one such file must never stop the whole plan."""
    try:
        return os.lstat(p).st_size
    except OSError:
        return 0


def _mtime(p):
    try:
        return os.lstat(p).st_mtime
    except OSError:
        return 0.0


def _free_name(folder, name, tag=""):
    """A path in `folder` for `name` that nothing occupies: the name itself, else "name (tag)", "name (tag 2)", ..."""
    dest = Path(folder) / name
    if not (dest.exists() or dest.is_symlink()):
        return dest
    stem, suf = os.path.splitext(name)
    for n in range(1, 10000):
        label = (tag if n == 1 else f"{tag} {n}").strip() if tag else str(n + 1)
        dest = Path(folder) / f"{stem} ({label}){suf}"
        if not (dest.exists() or dest.is_symlink()):
            return dest
    raise OSError(f"no free name for {name} in {folder}")


def _same(a, b):
    try:
        return os.path.samefile(a, b)                            # by identity, so case and symlinks can't dodge it
    except OSError:
        return False


def check_watch(x):
    """A folder the person asks Disk care to look in. It deletes old audio by rule inside these, so it must be an
    existing folder inside your home folder, and not one that holds everything. Returns the real path; raises
    ValueError saying why not, and what to do instead."""
    x = str(x).strip()
    try:                                     # "~someone" with no such account, a NUL, a loop of links: refused in words
        p = Path(x).expanduser()
        if not p.is_absolute():
            raise ValueError(f"'{x}' isn't a full folder path. Give the whole path, like ~/Music/Projects.")
        if not p.is_dir():
            raise ValueError(f"'{x}' isn't a folder that exists. Check the spelling, or leave it out.")
        p, home = p.resolve(), user_home().resolve()
    except RuntimeError as e:
        raise ValueError(f"'{x}' can't be read as a folder ({e}). Give the whole path, like ~/Music/Projects.") from None
    if p.parent == p:
        raise ValueError("The top of the disk can't be watched: Disk care deletes old audio inside watched folders. "
                         "Pick the folder your projects are in, for example a folder inside Music.")
    if _same(p, home):
        raise ValueError("Your whole home folder can't be watched: Disk care deletes old audio inside watched folders. "
                         "Pick the folder your projects are in, for example a folder inside Music.")
    if not any(_same(a, home) for a in p.parents):
        raise ValueError(f"'{x}' is outside your home folder. Disk care only watches folders inside it; "
                         "for projects elsewhere, run the cleanup from that folder yourself.")
    lib = home / "Library"
    if any(_same(a, lib) for a in (p, *p.parents)):
        raise ValueError("The Library folder holds other apps' files and can't be watched. "
                         "Pick the folder your projects are in, for example a folder inside Music.")
    for name in ("Music", "Desktop", "Documents"):
        if _same(p, home / name):
            raise ValueError(f"All of {name} can't be watched, because Disk care deletes old audio inside watched folders. "
                             f"Pick the folder your projects are in: a folder inside {name} is fine.")
    return p


def settings(body):
    with STATE_LOCK:
        return _settings(body)


def _settings(body):
    s = load()
    watch = None
    if "watch" in body:                                          # checked first: a refused folder changes nothing
        w = body["watch"]
        if not isinstance(w, (str, list, tuple)):
            raise ValueError("The watched folders must be a list of folders, one per line.")
        w = w.splitlines() if isinstance(w, str) else list(w)
        watch = [str(check_watch(x)) for x in w if str(x).strip()]
    if "auto" in body:
        s["auto"] = bool(body["auto"])
    if "wavs" in body:
        s["wavs"] = bool(body["wavs"])
    if watch is not None:
        s["watch"] = watch
    save(s)
    return view()


def _saved():
    w = load().get("watch", [])
    return [x for x in w if isinstance(x, str) and x.strip()] if isinstance(w, list) else []


def watched():
    """The watched folders that may be CLEANED: those that still pass check_watch. An old or hand-edited list can't
    widen what is deleted."""
    out = []
    for x in _saved():
        try:
            out.append(check_watch(x))
        except (ValueError, TypeError, OSError):
            pass
    return out


def refused():
    """Saved watch entries that no longer pass check_watch (saved by an older version, or edited by hand): [(folder,
    why)]. They are not cleaned, but see read_only()."""
    out = []
    for x in _saved():
        try:
            check_watch(x)
        except (ValueError, TypeError, OSError) as e:
            out.append((x, str(e)))
    return out


def read_only():
    """Folders only READ, never cleaned, for the 'used by a project' guard: every saved entry that is an existing
    folder, whether or not it may be cleaned (a project on an external drive still protects the audio it uses).
    Never the top of the disk, the home folder or Library: reading those whole would be slow and isn't what anyone
    saved a project folder for."""
    home, out = user_home().resolve(), []
    for x in _saved():
        try:
            p = Path(x).expanduser()
            if not p.is_absolute() or not p.is_dir():
                continue
            r = p.resolve()
            if r.parent == r or _same(r, home) or any(_same(a, home / "Library") for a in (r, *r.parents)):
                continue
            out.append(p)
        except (OSError, ValueError, RuntimeError):
            pass
    return out


# ---------------------------------------------------------------- disk space
def space():
    u = shutil.disk_usage(str(user_home()))
    return u.free, u.total


def level(free=None, total=None):
    if free is None:
        free, total = space()
    if free < max(8 * GB, min(0.03 * total, 20 * GB)):
        return "critical"
    if free < max(20 * GB, min(0.08 * total, 50 * GB)):
        return "low"
    return "ok"


# ---------------------------------------------------------------- helpers
def newest(p: Path):
    try:
        t = p.stat().st_mtime
    except OSError:
        return time.time()
    if p.is_dir():                                   # a folder is as old as its newest file (listing it changes its own time)
        t = 0
        for root, _, files in os.walk(p):
            for f in files:
                try:
                    t = max(t, os.lstat(os.path.join(root, f)).st_mtime)
                except OSError:
                    pass
        if not t:
            t = p.stat().st_mtime
    return t


def size(p: Path):
    if p.is_file():
        return p.stat().st_size
    n = 0
    for root, _, files in os.walk(p):
        for f in files:
            try:
                n += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return n


def idle_days(p):
    return (time.time() - newest(p)) / DAY


def listdir(d: Path, blocked):
    try:
        return list(d.iterdir())
    except PermissionError:
        blocked.add(str(d))
        return []
    except OSError:
        return []


def walk(root: Path, blocked, depth=6):
    """os.walk that skips hidden and heavy folders, notes folders the OS won't let us read, and stops at depth."""
    base = len(root.parts)

    def err(e):
        if isinstance(e, PermissionError):
            blocked.add(str(e.filename))

    for dirpath, dirnames, files in os.walk(root, onerror=err):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS
                       and len(Path(dirpath).parts) - base < depth]
        yield Path(dirpath), dirnames, files


REF_PAT = {".als": re.compile(rb'<(?:Path|RelativePath|Name) Value="([^"]+)"'),
           ".rpp": re.compile(rb"""FILE (?:"([^"\r\n]+)"|'([^'\r\n]+)'|`([^`\r\n]+)`|([^\s"'`]+))"""),   # it quotes a name with a " by ' or `
           ".ardour": re.compile(rb'(?:origin|name)="([^"]+)"')}


def plain_name(name):
    """A file name as it is compared: lower case, and an umlaut always spelled one way (a Mac's disk and a project may
    spell the same name with different bytes)."""
    return unicodedata.normalize("NFC", name).lower()


def _names_in(ext, data):
    """The audio file names a project's text points at. Live and HypnoDAW projects are XML: `Rock &amp; Roll.wav` is
    the file "Rock & Roll.wav"."""
    out = set()
    for m in REF_PAT[ext].finditer(data):
        x = m.group(m.lastindex).decode("utf-8", "replace")
        if ext != ".rpp":
            x = html.unescape(x)
        x = os.path.basename(x.replace("\\", "/"))
        if os.path.splitext(x)[1].lower() in AUDIO:
            out.add(plain_name(x))
    return out


def listened_to():
    """Names of the songs the person rated, approved or wrote about in the Listening Zone. None when the lists cannot be
    read: then nobody knows what was rated, and `plan` leaves every song alone."""
    from hypnomix.app import remix_desk
    try:
        return {plain_name(x) for x in remix_desk.Desk().names_kept()}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


TIMETRAVEL = ".hypnodaw_timetravel"


def project_refs(blocked):
    """Names of every audio file a Live (.als), REAPER (.rpp) or HypnoDAW (.ardour) project here points at.
    Each project's list is cached by its size and time, so only changed projects are read again."""
    cf = hx_home() / "cache" / "diskcare-refs-2.json"            # -2: the names are spelled as plain_name() does
    try:
        cache = json.loads(cf.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    if not isinstance(cache, dict):                              # only a cache: anything unexpected is read again
        cache = {}
    fresh, names = {}, set()
    roots = [user_home() / n for n in ("Music", "Documents", "Desktop")] + read_only()
    for root in roots:
        if not root.is_dir():
            continue
        for d, dirnames, files in walk(root, blocked, depth=8):
            if (d / TIMETRAVEL).is_dir():                         # the older versions of a song use audio too
                dirnames.append(TIMETRAVEL)
            for f in files:
                ext = os.path.splitext(f)[1].lower()
                if ext not in REF_PAT:
                    continue
                p = str(d / f)
                if p in fresh:
                    continue
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                key = f"{st.st_size}:{st.st_mtime}"
                hit = cache.get(p)
                if (isinstance(hit, list) and len(hit) == 2 and hit[0] == key and isinstance(hit[1], list)
                        and all(isinstance(x, str) for x in hit[1])):
                    refs = hit[1]
                else:
                    try:
                        if ext == ".als":
                            from hypnomix.core.gz import read_gz       # capped: a small crafted file can unpack to gigabytes
                            data = read_gz(p)
                        else:
                            with open(p, "rb") as fh:
                                data = fh.read()
                    except Exception:                                  # unpacks past the cap, is damaged or half written, or may not be
                        blocked.add(p)                                 # read: listed as not readable, and what it used when it could
                        if isinstance(hit, list) and len(hit) == 2 and isinstance(hit[1], list):       # still be read stays
                            fresh[p] = ["", [x for x in hit[1] if isinstance(x, str)]]
                            names.update(fresh[p][1])
                        continue
                    refs = sorted(_names_in(ext, data))
                fresh[p] = [key, refs]
                names.update(refs)
    try:
        atomic.write_text(cf, json.dumps(fresh), backup=False)    # whole or not at all: a preview and the hourly look both write it
    except OSError:
        pass
    return names


def scan_folders(blocked):
    """HypnoMix scan folders: the app's own (scan/*) and any folder with findings.json or scan.log under watch."""
    out = []
    root = app_home() / "scan"
    if root.is_dir():
        out += [d for d in listdir(root, blocked) if d.is_dir()]
    for w in watched():
        for d, dirnames, files in walk(w, blocked, depth=6):
            if "findings.json" in files or "scan.log" in files:
                out.append(d)
                dirnames[:] = []
    return out


def out_folders(blocked):
    found = [app_home() / "hypnomix-out"]
    for w in watched():
        for d, dirnames, _ in walk(w, blocked, depth=5):
            if d.name == "hypnomix-out":
                found.append(d)
                dirnames[:] = []
    return [d for d in found if d.is_dir()]


# ---------------------------------------------------------------- hypnomix's own temporary folders
def own_temp():
    """hypnomix-render-… and the like (core/tmp.py) in ~/.hypnomix/cache/tmp and the system temp folder: only names made by
    HypnoMix, real folders, owned by you. Cleaned like a cache (see plan)."""
    from hypnomix.core import tmp as TMP
    try:
        return TMP.own_folders()
    except OSError:
        return []


def old_leftovers():
    """[dict(path, bytes, wavs, idle_days, sample)]: folders in the system temp folder that LOOK like what older versions of
    devices, duck, cliplevel and tidy left (a name like tmpwack_btj holding only .wav files, or only a small names.json), a day or more old. There is no
    way to PROVE HypnoMix made one, so these are only offered to the person (`view`), and removed only by `clear_old`
    when they click. Biggest first."""
    from hypnomix.core import tmp as TMP
    out = []
    for p in TMP.old_render_folders():
        age = idle_days(p)
        if age <= 1:
            continue
        try:
            names = sorted(os.listdir(p))
        except OSError:
            continue
        out.append(dict(path=str(p), bytes=size(p), wavs=sum(1 for n in names if n.lower().endswith(".wav")),
                        idle_days=round(age, 1), sample=[n for n in names if n.lower().endswith(".wav")][:3]))
    return sorted(out, key=lambda d: -d["bytes"])


def clear_old(paths=None, job_running=lambda: False):
    """The person's click on "Clear them": remove the folders in `paths` that old_leftovers() offers. `paths` must be the
    list of folders the person was shown; anything else (None, a string, nothing) clears nothing. A path that is not in
    the offer right now, or that no longer passes the check, is ignored: nothing else can be removed through this.
    -> the view, plus cleared={count, bytes}."""
    from hypnomix.core import tmp as TMP
    if job_running():
        return dict(view(), cleared=dict(count=0, bytes=0, busy=True))
    offered = {d["path"]: d for d in old_leftovers()}
    pick = [str(x) for x in paths if str(x) in offered] if isinstance(paths, (list, tuple)) else []
    count = freed = 0
    for x in pick:
        p = Path(x)
        if not TMP.looks_like_old_render(p):                     # checked again, just before
            continue
        try:
            shutil.rmtree(p)
        except OSError:
            continue
        if not p.exists():
            count += 1
            freed += offered[x]["bytes"]
    if count:
        with STATE_LOCK:
            s = load()
            s["cleared_old"] = dict(when=time.time(), count=count, freed=freed)
            save(s)
    return dict(view(), cleared=dict(count=count, bytes=freed))


# ---------------------------------------------------------------- the plan
def plan(lvl=None):
    """What would go now: (rule, action, path, bytes) and the folders the OS wouldn't let us read."""
    lvl = lvl or level()
    low = lvl != "ok"
    s = load()
    blocked = set()
    items = []
    refs, unknown = None, False

    def used(p):
        nonlocal refs, unknown
        if refs is None:
            heard = listened_to()
            unknown, refs = heard is None, project_refs(blocked) | (heard or set())
        return unknown or plain_name(p.name) in refs

    # cache
    cache = hx_home() / "cache"
    for name, age in (("render", 1 if low else 7), ("renders", 1 if low else 7), ("pitch", 14 if low else None),
                      ("teach", 1 if low else 14)):
        d = cache / name
        if age is None or not d.is_dir():
            continue
        for e in listdir(d, blocked):
            if idle_days(e) > age:
                items.append(("cache", "delete", e, size(e)))

    # hypnomix's own temporary folders (hypnomix-render-…): a command removes its own when it ends, so what is here was
    # left by a crash or a kill. Only names made by core/tmp.py; the old unprefixed ones are offered, not cleaned (old_leftovers)
    for e in own_temp():
        if idle_days(e) > 1:
            items.append(("temp", "delete", e, size(e)))

    # scans: audio only, whole scan idle
    sage = 7 if low else 14
    for sd in scan_folders(blocked):
        if idle_days(sd) <= sage:
            continue
        for d, _, files in walk(sd, blocked, depth=6):
            for f in files:
                p = d / f
                if p.suffix.lower() in AUDIO and not used(p):
                    items.append(("scans", "delete", p, _fsize(p)))

    # hypnomix-out audio
    for od in out_folders(blocked):
        for d, _, files in walk(od, blocked, depth=8):
            for f in files:
                p = d / f
                if p.suffix.lower() in AUDIO and idle_days(p) > sage and not used(p):
                    items.append(("out", "delete", p, _fsize(p)))

    # bounces: older than 30 days, newest 5 stay
    bd = app_home() / "bounces"
    if bd.is_dir():
        bs = sorted((p for p in listdir(bd, blocked) if p.suffix.lower() in AUDIO), key=lambda p: -_mtime(p))
        for p in bs[5:]:
            if idle_days(p) > (14 if low else 30) and not used(p):
                items.append(("bounces", "delete", p, _fsize(p)))

    # assistant/attachments: orphaned copies no longer referenced by any chat, saved reference, or project
    att_root = app_home() / "assistant" / "attachments"
    if att_root.is_dir():
        try:
            from hypnomix.app import chat_attachments as CA
            att_age = 7 if low else 14
            for sub in CA.orphan_attachment_dirs(att_root):
                if idle_days(sub) <= att_age:
                    continue
                if any(p.is_file() and used(p) for p in sub.rglob("*")):
                    continue
                items.append(("attachments", "delete", sub, size(sub)))
        except Exception:
            pass

    # the Store's leftovers (quietly, like the caches): the age is the folder's own (when the item was put there), because
    # a kept installer or a moved plug-in keeps its old file times
    stdir = hx_home() / "store"
    for name, age in (("work", 1 if low else 2), ("installers", 14 if low else 30), ("trash", 30 if low else 60)):
        d = stdir / name
        if not d.is_dir():
            continue
        for e in listdir(d, blocked):
            try:
                idle = (time.time() - e.stat().st_mtime) / DAY if name != "work" else idle_days(e)
            except OSError:
                continue
            if idle > age:
                items.append(("store", "delete", e, size(e)))

    # crash records: the newest 20 stay (the writer keeps to that itself; this is the safety net)
    from hypnomix.core import report as RPT
    cdir = hx_home() / "crashes"
    if cdir.is_dir():
        recs = sorted(p for p in listdir(cdir, blocked) if p.is_file() and p.suffix == ".json" and RPT._ID_RE.match(p.stem))
        for p in recs[:-RPT.KEEP] if len(recs) > RPT.KEEP else []:
            items.append(("crashes", "delete", p, size(p)))

    # loose WAVs (switched on by the person)
    if s.get("wavs"):
        for d in (user_home() / "Desktop", user_home() / "Downloads"):
            for p in listdir(d, blocked):
                if (p.is_file() and p.suffix.lower() in LOOSE and not PROTECT.search(p.name)
                        and idle_days(p) > (14 if low else 30) and not used(p)):
                    items.append(("wavs", "hold", p, _fsize(p)))

    # the holding area's batches past their 14 days, however full the disk is: these are the person's own files, and they
    # were told they can be put back for 14 days
    if holding().is_dir():
        for b in listdir(holding(), blocked):
            if b.is_dir() and (time.time() - _mtime(b)) / DAY > 14:
                items.append(("holding", "delete", b, size(b)))

    now = time.time()
    items = [i for i in items if now - newest(i[2]) > ACTIVE_S]
    return items, sorted(blocked)


def summary(items):
    by = {}
    for rule, action, p, n in items:
        r = by.setdefault(rule, {"rule": rule, "bytes": 0, "count": 0, "top": []})
        r["bytes"] += n
        r["count"] += 1
        r["top"].append((n, str(p)))
    for r in by.values():
        r["top"] = [{"path": p, "bytes": n} for n, p in sorted(r["top"], reverse=True)[:8]]
    return list(by.values())


def _dedup_roots():
    """Project folders eligible for non-destructive copy-on-write audio deduplication."""
    candidates = [user_home() / "Music" / "HypnoMix", app_home(), *watched()]
    roots = []
    for c in candidates:
        try:
            if not c.is_dir():
                continue
            rp = c.resolve()
            if not any(_same(rp, existing) for existing in roots):
                roots.append(rp)
        except OSError:
            continue
    return roots


def dedup_projects(apply=True, job_running=lambda: False):
    """Non-destructively deduplicate exact SHA-256 identical audio files across HypnoDAW project folders
    using copy-on-write clones (APFS clonefile / Linux reflink). Never deletes, renames, or breaks sessions."""
    from hypnomix.core import cow as COW
    if job_running() or not COW.cow_supported():
        return dict(supported=COW.cow_supported(), cloned_files=0, logical_bytes=0, reclaimed_bytes=0, roots=[])
    total_cloned = total_logical = total_reclaimed = total_errors = 0
    per_root = []
    for root in _dedup_roots():
        if job_running():
            break
        res = COW.dedup_audio_tree(root, apply=apply, active_s=ACTIVE_S, stop=job_running)
        if not res.get("supported", True):
            return dict(supported=False, cloned_files=0, logical_bytes=0, reclaimed_bytes=0, roots=[])
        total_cloned += int(res.get("cloned_files", 0))
        total_logical += int(res.get("logical_bytes", 0))
        total_reclaimed += int(res.get("reclaimed_bytes", 0))
        total_errors += int(res.get("errors", 0))
        per_root.append(dict(
            target=str(root),
            cloned_files=int(res.get("cloned_files", 0)),
            logical_bytes=int(res.get("logical_bytes", 0)),
            reclaimed_bytes=int(res.get("reclaimed_bytes", 0)),
        ))
    return dict(
        supported=True,
        cloned_files=total_cloned,
        logical_bytes=total_logical,
        reclaimed_bytes=total_reclaimed,
        errors=total_errors,
        roots=per_root,
    )


# ---------------------------------------------------------------- doing it
def run(reason="by hand", job_running=lambda: False):
    with LOCK:
        if RUNNING["busy"]:
            return view()
        RUNNING["busy"] = True
    try:
        if job_running():
            return view()
        free0, total = space()
        lvl = level(free0, total)
        items, blocked = plan(lvl)
        batch = holding() / datetime.now().strftime("%Y-%m-%d_%H%M%S")
        manifest, freed, done = [], 0, 0
        for rule, action, p, n in items:
            try:
                if action == "hold":
                    batch.mkdir(parents=True, exist_ok=True)
                    # never onto a file already held: "take.wav" on the Desktop and in Downloads are two recordings
                    dest = _free_name(batch, p.name)
                    shutil.move(str(p), str(dest))
                    manifest.append({"from": str(p), "to": str(dest)})
                    # written after every file, so a clean that is cut short can still be put back with Restore
                    atomic.write_text(batch / "manifest.json", json.dumps(manifest, indent=1), backup=False)
                elif p.is_dir():
                    shutil.rmtree(p)
                    freed += n
                else:
                    p.unlink()
                    freed += n
                done += 1
            except OSError:
                pass
        dedup = dedup_projects(apply=True, job_running=job_running)
        freed += int(dedup.get("reclaimed_bytes", 0))
        free1, _ = space()
        with STATE_LOCK:
            s = load()
            s["last"] = dict(when=time.time(), reason=reason, level=lvl, freed=freed, held=sum(i[3] for i in items if i[1] == "hold"),
                             count=done, free_before=free0, free_after=free1, rules=summary(items), blocked=blocked, dedup=dedup)
            s["last_full"] = time.time()
            save(s)
        lvl1 = level(free1, total)
        if reason != "by hand" and should_notify(s, freed, lvl1):
            notify(f"Freed {freed / GB:.1f} GB. {free1 / GB:.0f} GB free." if lvl1 == "ok"
                   else f"Freed {freed / GB:.1f} GB, but only {free1 / GB:.0f} GB is free." if freed > GB
                   else f"Only {free1 / GB:.0f} GB is free: nothing of HypnoMix's was old enough to clear.")
            with STATE_LOCK:
                s = load()
                s["notified"] = dict(when=time.time(), level=lvl1)
                save(s)
        return view()
    finally:
        RUNNING["busy"] = False


def restore():
    """Put the newest holding batch back where its files came from. A file whose old place is taken (a new file of that
    name was made since) goes back beside it as "name (restored)": it is never dropped. A file that cannot be put back
    (its folder is read-only, a drive is away) stays in the batch, still listed, so Restore can be tried again."""
    bs = sorted(b for b in holding().iterdir() if (b / "manifest.json").exists()) if holding().is_dir() else []
    back = 0
    for b in reversed(bs):                                       # the newest batch whose list can be read
        try:
            man = json.loads((b / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(man, list):
            continue
        left = []
        for m in man:
            try:
                src, dst = Path(m["to"]), Path(m["from"])
            except (KeyError, TypeError):
                continue
            if os.path.abspath(src.parent) != os.path.abspath(b) or not src.exists():
                continue                                         # only this batch's own files, and only those still here
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(_free_name(dst.parent, dst.name, "restored")))
                back += 1
            except OSError:
                left.append(m)
        try:
            others = [x for x in b.iterdir() if x.name != "manifest.json"]
        except OSError:
            others = [b]
        if not others:
            shutil.rmtree(b, ignore_errors=True)
        elif left:
            try:
                atomic.write_text(b / "manifest.json", json.dumps(left, indent=1), backup=False)
            except OSError:
                pass
        else:                                                    # files nobody listed: kept until the batch's days end
            try:
                (b / "manifest.json").unlink()
            except OSError:
                pass
        break
    v = view()
    v["restored"] = back
    return v


RANK = {"ok": 0, "low": 1, "critical": 2}


def should_notify(s, freed, lvl):
    """Tell the person only when it matters: more than 1 GB freed, the disk fuller than at the last notice, or once
    a day while it stays low. Never every hour for the same news."""
    if freed > GB:
        return True
    if lvl == "ok":
        return False
    last = s.get("notified") if isinstance(s.get("notified"), dict) else {}
    was = last.get("level")
    if RANK.get(lvl, 0) > RANK.get(was if isinstance(was, str) else "", 0):
        return True
    return time.time() - _num(last.get("when")) > DAY


def notify(msg):
    if sys.platform == "darwin":
        text = str(msg).replace("\\", "\\\\").replace('"', '\\"')
        try:                                                     # a notice only: it never holds the clean (or fails it)
            subprocess.run(["osascript", "-e", f'display notification "{text}" with title "HypnoMix"'],
                           capture_output=True, timeout=15, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            pass


def view():
    s = load()
    free, total = space()
    held = [b for b in holding().iterdir() if b.is_dir()] if holding().is_dir() else []
    return dict(free=free, total=total, level=level(free, total), auto=s.get("auto", True), wavs=s.get("wavs", False),
                watch=_saved(), refused=[dict(folder=f, why=w) for f, w in refused()], last=s.get("last"), busy=RUNNING["busy"],
                holding=dict(batches=len(held), bytes=sum(size(b) for b in held)), leftovers=leftovers_view(), crashes=crashes_view())


def crashes_view():
    """The crash records folder for the popup: how many files, their size, where, and how many are kept."""
    from hypnomix.core import report as RPT
    d = hx_home() / "crashes"
    files = [p for p in d.iterdir() if p.is_file()] if d.is_dir() else []
    return dict(path=str(d), count=len(files), bytes=sum(size(p) for p in files), keeps=RPT.KEEP)


def tempfile_dir():
    from hypnomix.core import tmp as TMP
    return str(TMP.system_dir())


def leftovers_view():
    """What older versions left in the system temp folder, for the popup: count, bytes and the biggest few (never cleaned
    by itself; the person clears them with one click)."""
    try:
        found = old_leftovers()
    except OSError:
        found = []
    return dict(count=len(found), bytes=sum(d["bytes"] for d in found), items=found[:8], paths=[d["path"] for d in found])


def preview():
    items, blocked = plan()
    return dict(view(), plan=summary(items), total=sum(i[3] for i in items if i[1] == "delete"),
                held=sum(i[3] for i in items if i[1] == "hold"), blocked=blocked)


# ---------------------------------------------------------------- the hourly look while the app is open
def due():
    s = load()
    if not s.get("auto", True):
        return False
    return level() != "ok" or time.time() - _num(s.get("last_full")) > 7 * DAY


def start_in_background(job_running=lambda: False, first=120, every=3600):
    if os.environ.get("HYPNOMIX_DISKCARE", "").lower() in ("off", "0", "no", "false"):
        return                                                      # test and preview copies of the app
    def loop():
        time.sleep(first)
        while True:
            try:
                if due():
                    run("automatic", job_running)
            except Exception:
                pass
            time.sleep(every)

    threading.Thread(target=loop, daemon=True, name="diskcare").start()


# ---------------------------------------------------------------- the app's routes
def handle_get(path, q):
    if path == "/diskcare.js":
        return 200, (Path(__file__).with_name("diskcare.js")).read_bytes(), "text/javascript; charset=utf-8"
    if path == "/api/diskcare/state":
        return 200, view()
    return None


def handle_post(path, body, job_running=lambda: False):
    if path == "/api/diskcare/preview":
        return 200, preview()
    if path == "/api/diskcare/run":
        return 200, run("by hand", job_running)
    if path == "/api/diskcare/settings":
        try:
            return 200, settings(body)
        except ValueError as e:                                  # a folder that can't be watched: say why
            return 400, {"error": str(e)}
    if path == "/api/diskcare/restore":
        return 200, restore()
    if path == "/api/diskcare/clear-old":                       # the click on "Clear them": body {"paths": [the folders shown]}
        paths = body.get("paths") if isinstance(body, dict) else None
        return 200, clear_old(paths if isinstance(paths, list) else [], job_running)   # no list: nothing is cleared
    if path == "/api/diskcare/dedup":
        return 200, dict(view(), dedup=dedup_projects(apply=True, job_running=job_running))
    return None


def main():
    import argparse
    ap = argparse.ArgumentParser(prog="python -m hypnomix.app.diskcare", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", action="store_true", help="clean now (default: only show what would go)")
    ap.add_argument("--dedup", action="store_true",
                    help="non-destructively deduplicate identical project audio files via APFS/reflink copy-on-write clones")
    ap.add_argument("--clear-old", action="store_true",
                    help="list the old unprefixed temp folders that look like HypnoMix renders, then remove them after "
                         "you answer y (never part of --run)")
    ap.add_argument("--yes", action="store_true",
                    help="with --clear-old: remove them without asking (needed when there is no terminal to ask on)")
    a = ap.parse_args()
    if a.dedup:
        d = dedup_projects(apply=True)
        print(f"dedup: cloned {d['cloned_files']} duplicate audio file(s) "
              f"({d['logical_bytes'] / GB:.2f} GB logical, {d['reclaimed_bytes'] / GB:.2f} GB freed)")
        return
    if a.clear_old:
        found = old_leftovers()
        for d in found:
            what = f"{d['wavs']} WAV files: {', '.join(d['sample'])}" if d["wavs"] else "only a names.json"
            print(f"  {d['bytes'] / GB:6.2f} GB  {d['path']}  ({what})")
        if not found:
            print("no old temp folders to clear")
            return
        if not a.yes:
            if not sys.stdin.isatty():
                print("not cleared: nothing here to ask on; run it again with --yes to remove the folders listed above")
                return
            if input(f"remove these {len(found)} folder(s)? they cannot be restored [y/N] ").strip().lower() not in ("y", "yes"):
                print("not cleared")
                return
        c = clear_old([d["path"] for d in found])["cleared"]
        print(f"cleared {c['count']} old temp folder(s), {c['bytes'] / GB:.2f} GB")
        return
    r = run() if a.run else preview()
    print(f"{r['free'] / GB:.0f} GB free ({r['level']})")
    for rule in (r["last"]["rules"] if a.run else r["plan"]):
        print(f"  {rule['rule']:8} {rule['bytes'] / GB:6.2f} GB  {rule['count']} items")
        for t in rule["top"][:3]:
            print(f"             {t['path']}")
    lo = r.get("leftovers") or {}
    if lo.get("count"):
        print(f"older versions left {lo['count']} temp folder(s), {lo['bytes'] / GB:.2f} GB, in {tempfile_dir()} that look like "
              "HypnoMix renders; --clear-old lists and removes them (never done on its own)")
    if a.run:
        print(f"freed {r['last']['freed'] / GB:.2f} GB")
    elif r.get("blocked"):
        print("not read (the app has no access to them, or a project file is too big to open: "
              "give access to the folders if that is it):", ", ".join(r["blocked"]))


if __name__ == "__main__":
    main()
