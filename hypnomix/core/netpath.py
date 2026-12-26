"""Paths out of files somebody else made, on Windows.

A project, a kit or a song can name a sound as `\\\\host\\share\\x.wav`, `//host/share/x.wav`, `\\\\?\\UNC\\host\\...` or
`file://host/...`. Windows signs in to that computer as soon as a program only asks whether the file exists, and sends
it a proof of the person's password. So such a name is asked about HERE, from its text alone, before the disk is.

    host(path)               the computer a path leads to, or None when it stays on this one (text only)
    elsewhere(path, beside)  True: do not touch this path. Never on a Mac or Linux (there it is a plain name), never for
                             a computer the song itself lies on (`beside`), never for one the person chose a file on
    local(path, beside)      the path, or, when it leads elsewhere, that file name in the folder `beside`
    remember(path)           the person chose this path in the system's own file window: its computer is known from now on
    song_hosts(song)         the computers a HypnoDAW song leads to, read before the engine opens it
"""
import html
import json
import os
import re
import threading
from pathlib import Path
from urllib.parse import unquote

WINDOWS = os.name == "nt"
KNOWN = "known_computers.json"
KNOWN_MAX = 200
_LOCK = threading.Lock()


def host(path):
    """The other computer a path leads to (lower case), "?" for a device path that could lead anywhere, or None."""
    text = str(path if path is not None else "").strip().replace("/", "\\")
    if text[:5].lower() == "file:":
        text = unquote(text[5:]).replace("/", "\\")
        if text.startswith("\\\\"):
            name, _, rest = text[2:].partition("\\")
            if name and name.lower() != "localhost":
                return None if re.fullmatch(r"[A-Za-z][:|]", name) else host("\\\\" + name + "\\" + rest)
            text = "\\" + rest                                # file:////host/share, file:///C:/x
    if not text.startswith(("\\\\", "\\??\\")):
        return None
    parts = [p for p in text.split("\\") if p]
    if not parts:
        return None
    if parts[0] in ("?", ".", "??"):
        first = parts[1] if len(parts) > 1 else ""
        if re.fullmatch(r"[A-Za-z]:", first) or first.lower().startswith("volume{"):
            return None
        return parts[2].lower() if first.lower() == "unc" and len(parts) > 2 else "?"
    return parts[0].lower()


def _known_file():
    from hypnomix.core import paths
    return Path(os.environ.get("HYPNOMIX_HOME") or paths.HOME).expanduser() / KNOWN


def _known():
    try:
        d = json.loads(_known_file().read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return []
    return [x for x in d if isinstance(x, str)] if isinstance(d, list) else []


def remember(path):
    """The person chose this path themselves: its computer may be asked for files from now on."""
    if WINDOWS:
        _remember(host(path))
    return path


def remember_hosts(names):
    """The person said that these computers may be asked for files (the question before a song is opened)."""
    for h in names:
        _remember(str(h).strip().lower())


def _remember(h):
    if h and h != "?":
        from hypnomix.core import atomic
        with _LOCK:
            known = _known()
            if h not in known:
                try:
                    atomic.write_text(_known_file(), json.dumps((known + [h])[-KNOWN_MAX:]), backup=False)
                except OSError:
                    pass


def _home_host():
    """The computer the person's own folder lies on (a firm can keep it on a server), or None."""
    try:
        return host(Path.home())
    except (OSError, RuntimeError):
        return None


def elsewhere(path, beside=None):
    if not WINDOWS:
        return False
    h = host(path)
    return h is not None and (h == "?" or h not in (host(beside), _home_host(), *_known()))


def local(path, beside):
    """`path` as it is, or, when it leads to another computer, the same file name in `beside` (where it is then simply
    missing, unless the file was put beside the project)."""
    if path is None or not elsewhere(path, beside):
        return path
    name = re.split(r"[\\/]", str(path).rstrip("\\/"))[-1]
    return Path(beside) / (re.sub(r'[\x00-\x1f:*?"<>|]', "", name)[:80].strip(" .") or "file")


SONG_MAX = 256 << 20
SIDE_FILES = (".ttl", ".sfz", ".json", ".txt")                   # what the plug-ins of a song read their sounds from
SIDE_LIMIT = 2000
_QUOTED = re.compile(r'"([^"]*)"')
_NAMED = re.compile(r'[<"]([^<>"\r\n]*)[>"]|(?:sample|default_path)\s*=\s*([^\r\n]+)')


def song_hosts(song):
    """The computers the files of a HypnoDAW song (.ardour) lead to and that are neither the song's own nor known:
    [names]. The engine opens every sound the song names, so this is read first. A song that cannot be read: []."""
    if not WINDOWS:
        return []
    song, found = Path(song), set()

    def look(value, folder):
        for v in re.split(r"[|;\r\n]", value):                 # a sampler's zones are one long text
            if elsewhere(v, folder) and len([p for p in re.split(r"[\\/]+", v) if p]) > 1:
                found.add(host(v))

    try:
        if song.stat().st_size <= SONG_MAX:
            text = song.read_text(encoding="utf-8", errors="replace")
            for m in _QUOTED.finditer(text):
                v = m[1]
                if "//" in v or "\\\\" in v or "\\??" in v or "&" in v:
                    look(html.unescape(v), song.parent)
        n = 0
        for folder in ("plugins", "externals", "interchange"):
            for base, _dirs, names in os.walk(song.parent / folder):
                for name in names:
                    if not name.lower().endswith(SIDE_FILES):
                        continue
                    n += 1
                    f = Path(base) / name
                    if n > SIDE_LIMIT or f.stat().st_size > (8 << 20):
                        continue
                    text = re.sub(r"(?i)\\u00(5c|2f)", "/", f.read_text(encoding="utf-8", errors="replace"))
                    for m in _NAMED.finditer(text):
                        v = (m[1] if m[1] is not None else m[2]).strip()
                        look(v, song.parent)
    except OSError:
        pass
    return sorted(found)


def song_question(song, hosts):
    """What is said before a song that leads to other computers is opened."""
    names = ", ".join(h for h in hosts if h != "?")
    if "?" in hosts:
        return (f"“{Path(song).stem}” names a file through a Windows device path, which can lead to another computer. "
                "HypnoDAW does not open such a song.")
    return (f"“{Path(song).stem}” uses files on another computer ({names}). It was not opened: Windows would sign in there "
            "with your account. Open it with File → Open Set… if you know that computer.")
