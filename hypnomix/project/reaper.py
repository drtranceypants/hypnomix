"""Read a REAPER project (.rpp) into the shared model (`model.Project`).

What is read, and from where (REAPER writes everything in seconds, so nothing needs a tempo to place it):

  project   TEMPO bpm num den, SAMPLERATE, the tempo map (TEMPOENVEX), RECORD_PATH
  tracks    NAME, VOLPAN (fader, pan), MUTESOLO, IPHASE (polarity), ISBUS (folders: parent and depth),
            FX (whole chain on/off), FXCHAIN (each plug-in: name, BYPASS, offline, PRESETNAME, JS sliders)
  envelopes VOLENV2/VOLENV (volume), PANENV2/PANENV (pan), MUTEENV, PARMENV (plug-in parameters): PT lines
  items     POSITION, LENGTH, LOOP, FADEIN/FADEOUT (shape, length, auto-crossfade length), MUTE, VOLPAN
            (item volume, first take's pan and volume), each take's NAME, SOFFS, PLAYRATE (rate, keep pitch),
            TAKEVOLPAN, SOURCE (WAVE/FLAC/MP3/... FILE, SECTION, MIDI, EMPTY), stretch markers (SM)

Volume values are linear amplitude (1.0 = 0 dB), envelope points too: REAPER saves amplitudes even when the
envelope shows fader scaling (VOLTYPE 1), checked against REAPER 7.86. FADEIN/FADEOUT: shape (6 is saved as 5.1),
length, auto-crossfade length (used when set). Stretch markers are followed (each segment at its own speed); reversed sections are reported; the renderer plays such takes
straight (a warning says so).
"""
import contextvars
import math
import os
import re
from pathlib import Path

from hypnomix.project import rpp
from hypnomix.core import netpath
from hypnomix.project.model import Clip, Device, Project, Take, Track, quarters_per_bar

AUDIO_SOURCES = {"WAVE", "FLAC", "MP3", "VORBIS", "OPUS", "WAVPACK", "AIFF", "OGG", "CAF"}
FX_TAGS = {"VST", "AU", "JS", "CLAP", "DX", "LV2", "VIDEO_EFFECT"}
ENV_NAMES = {"VOLENV2": "Volume", "VOLENV": "Volume (pre-FX)", "VOLENV3": "Trim Volume", "PANENV2": "Pan",
             "PANENV": "Pan (pre-FX)", "MUTEENV": "Mute", "WIDTHENV2": "Width"}


def num(x, default=0.0):
    """A finite number from a token, else `default`: a damaged project can say "nan" or "inf" where a number goes,
    and neither is a time, a gain or a count."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


def _exists(p):
    """`Path.exists()` that answers False for a path the system will not even look at (a name longer than it takes,
    a NUL in it): a missing file, not the end of the read."""
    try:
        return Path(p).exists()
    except (OSError, ValueError):
        return False


def _foreign(text, sep=None):
    """Is this the full path of a file on the other kind of system? A drive letter (`C:/...`) read on a Mac or Linux,
    or a path from the root (`/Users/...`) read on Windows: such a file is looked for by its name in the project's
    folders, never at that place on this machine's disk. (`//server/share` on Windows is a network path, not this.)"""
    sep = os.sep if sep is None else sep
    if sep == "\\":
        return text.startswith("/") and not text.startswith("//")
    return re.match(r"^[A-Za-z]:/", text) is not None


def resolve(path, proj_dir, record_path=""):
    """Where an item's file really is: absolute, next to the project, in the recording folder, or anywhere below.
    A project saved on Windows writes `Audio\\Drums.wav` and `C:\\Users\\...`: read on another system the backslashes are
    folder separators too, and a path that starts with a drive letter is looked for by its file name."""
    if not path:
        return None
    text = str(path)
    if os.sep != "\\":
        text = text.replace("\\", "/")
        record_path = str(record_path or "").replace("\\", "/")
    text = str(netpath.local(text, proj_dir))                    # another computer is never asked
    if netpath.elsewhere(record_path, proj_dir):
        record_path = ""
    p = Path(text)
    foreign = _foreign(text)                    # a Windows path on a Mac or Linux, or the other way round
    # for an import, an absolute path outside the project folder is never touched (it may be a network share):
    # it is returned as it is, for the importer to decide about (TOUCH_OUTSIDE, set by hypnomix.project.import_reaper)
    elsewhere = p.is_absolute() and not _under(p, proj_dir) and not TOUCH_OUTSIDE.get()
    if elsewhere:
        return p
    cands = [p] if p.is_absolute() else []
    cands += ([] if foreign else [proj_dir / p])
    cands += [proj_dir / record_path / p.name, proj_dir / p.name, proj_dir / "Audio" / p.name, proj_dir / "Media" / p.name]
    if not TOUCH_OUTSIDE.get():                  # an import: a candidate outside the folder (a '..' path, an absolute
        out = [c for c in cands if not _under(c, proj_dir)]                    # recording folder) is never touched
        cands = [c for c in cands if _under(c, proj_dir)]
        for c in cands:
            if _exists(c):
                return c
        if out:
            return Path(os.path.normpath(str(out[0])))
    for c in cands:
        if _exists(c):
            return c
    hit = _index(proj_dir).get(p.name.lower()) if p.name else None      # one walk of the folder per project
    if hit:
        return hit
    missing = p if p.is_absolute() or foreign else proj_dir / p
    try:
        refused = ("\x00" in str(missing) or len(str(missing)) > 1000
                   or any(len(part.encode("utf-8")) > 255 for part in missing.parts))
        if not refused:
            missing.exists()
    except (OSError, ValueError):
        refused = True
    if refused:                         # a name the system will not look at: a missing file under a name it takes
        return proj_dir / (re.sub(r"[\x00-\x1f]", "", p.name)[:80] or "file")
    return missing


TOUCH_OUTSIDE = contextvars.ContextVar("hypnomix_reaper_touch_outside", default=True)


def _under(p, folder):
    """Is path `p` inside `folder`, from the text alone (no file is touched)?"""
    a, b = os.path.normpath(os.path.abspath(str(p))), os.path.normpath(os.path.abspath(str(folder)))
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


SEARCH_LIMIT = 20000              # entries looked at below the project folder when a file is not where it says
_INDEX = {}


def _index(proj_dir):
    """File name (lower case) -> the first such file below `proj_dir`, built once per read (see read)."""
    key = str(proj_dir)
    if key not in _INDEX:
        found, n = {}, 0
        try:
            if proj_dir.is_dir():
                for q in proj_dir.rglob("*"):
                    n += 1
                    if n > SEARCH_LIMIT:
                        break
                    if q.is_file():
                        found.setdefault(q.name.lower(), q)
        except OSError:                           # a folder that cannot be listed: what was found up to it is used
            pass
        _INDEX[key] = found
    return _INDEX[key]


def _source(ch, proj_dir, rec):
    """A <SOURCE ...> chunk -> (kind, path, section, reversed)."""
    if ch is None:
        return "empty", None, None, False
    typ = ch.tokens[1] if len(ch.tokens) > 1 else ""
    if typ == "SECTION":
        inner = ch.chunk("SOURCE")
        kind, path, _, _ = _source(inner, proj_dir, rec)
        sec = (num(ch.get("STARTPOS")), num(ch.get("LENGTH")))
        return kind, path, sec, ch.get("MODE", cast=int, default=0) in (2, 3)
    if typ in AUDIO_SOURCES:
        return "audio", resolve(ch.get("FILE", default=""), proj_dir, rec), None, False
    if typ == "MIDI":
        return "midi", None, None, False
    if typ == "EMPTY" or not typ:
        return "empty", None, None, False
    f = ch.get("FILE")
    return ("audio", resolve(f, proj_dir, rec), None, False) if f else (typ.lower(), None, None, False)


def _takes(item, proj_dir, rec, warn, where):
    """Split an <ITEM> into its takes. The first take's lines sit at the top of the item; each `TAKE` line
    starts the next one. The take marked `TAKE SEL` plays (else the first)."""
    groups, cur, active = [], [], 0
    for c in item.children:
        if isinstance(c, rpp.Line) and c.key == "TAKE":
            groups.append(cur)
            cur = [c]
            if "SEL" in c.tokens[1:]:
                active = len(groups)
        else:
            cur.append(c)
    groups.append(cur)
    takes, sm_total = [], 0
    for n, g in enumerate(groups):
        lines = {c.key: c for c in g if isinstance(c, rpp.Line)}
        src = next((c for c in g if isinstance(c, rpp.Chunk) and c.name == "SOURCE"), None)
        if n and "TAKE" in lines and "NULL" in lines["TAKE"].tokens[1:]:
            takes.append(Take(name="", kind="empty", native=g))
            continue
        kind, path, section, rev = _source(src, proj_dir, rec)
        if n == 0:
            vp = lines.get("VOLPAN")
            gain = num(vp.tokens[3], 1.0) if vp is not None and len(vp.tokens) > 3 else 1.0
        else:
            tv = lines.get("TAKEVOLPAN")
            gain = num(tv.tokens[2], 1.0) if tv is not None and len(tv.tokens) > 2 else 1.0
        pr = lines.get("PLAYRATE")
        rate = num(pr.tokens[1], 1.0) if pr is not None and len(pr.tokens) > 1 else 1.0
        keep = (pr.tokens[2] != "0") if pr is not None and len(pr.tokens) > 2 else True
        nm = lines.get("NAME")
        # stretch markers: one SM line, markers joined by "+" ("SM 0.5 0.8 + 1.5 1.2"): (take time, source seconds)
        marks = []
        for ln in (c for c in g if isinstance(c, rpp.Line) and c.key == "SM"):
            grp = []
            for tok in ln.tokens[1:] + ["+"]:
                if tok == "+":
                    if len(grp) >= 2:
                        marks.append((num(grp[0]), num(grp[1])))
                    grp = []
                else:
                    grp.append(tok)
        sm = len(marks)
        sm_total += sm if n == active else 0
        if rev and n == active:
            warn.append(f"{where}: a reversed take is rendered forwards")
        takes.append(Take(name=nm.tokens[1] if nm is not None and len(nm.tokens) > 1 else "",
                          path=path,
                          offset=num(lines["SOFFS"].tokens[1]) if "SOFFS" in lines and len(lines["SOFFS"].tokens) > 1 else 0.0,
                          gain=gain, rate=rate if rate > 0 else 1.0, preserve_pitch=keep, section=section,
                          kind=kind, stretch=sorted(marks) or None, native=g))
    return takes, min(active, len(takes) - 1), sm_total


def _fade(item, key):
    ln = item.line(key)
    if ln is None or len(ln.tokens) < 3:
        return 0.0, 0
    raw = num(ln.tokens[1])
    shape = 6 if abs(raw - 5.1) < 1e-6 else int(raw)      # REAPER saves shape 6 as "5.1"
    length = num(ln.tokens[2])
    auto = num(ln.tokens[3]) if len(ln.tokens) > 3 else 0.0
    if len(ln.tokens) > 5 and ln.tokens[5] == "1":        # equal-power crossfade (measured: sin / cos)
        shape = 7
    return (auto if auto > 0 else length), shape


def _clip(item, proj_dir, rec, warn, tname):
    item.project_dir = proj_dir                 # edits write new file paths relative to the project
    pos, length = num(item.get("POSITION")), max(0.0, num(item.get("LENGTH")))
    where = f"{tname} item at {pos:.2f} s"
    takes, active, sm = _takes(item, proj_dir, rec, warn, where)
    vp = item.line("VOLPAN")
    item_vol = num(vp.tokens[1], 1.0) if vp is not None and len(vp.tokens) > 1 else 1.0
    fi, fis = _fade(item, "FADEIN")
    fo, fos = _fade(item, "FADEOUT")
    mute = item.line("MUTE")
    name = item.get("NAME", default="") or (takes[active].name if takes else "")

    return Clip(name=name, start=pos, length=length, takes=takes, active=active, gain=item_vol,
                loop=item.get("LOOP", cast=int, default=1) == 1, fade_in=fi, fade_out=fo, fade_in_shape=fis,
                fade_out_shape=fos, muted=mute is not None and len(mute.tokens) > 1 and mute.tokens[1] == "1",
                stretch_markers=sm, native=item)


def _envelope(ch):
    pts = []
    for ln in ch.lines("PT"):
        if len(ln.tokens) >= 3:
            t, v = num(ln.tokens[1], None), num(ln.tokens[2], None)
            if t is not None and v is not None:     # a point with no finite time or value is left out
                pts.append((t, v))
    act = ch.line("ACT")
    on = act is None or (len(act.tokens) > 1 and act.tokens[1] == "1")
    return pts, on





def _devices(tr):
    chain = tr.chunk("FXCHAIN")
    out, envs = [], {}
    if chain is None:
        return out, envs
    chain_on = tr.get("FX", cast=int, default=1) != 0
    bypass, last = None, None
    for c in chain.children:
        if isinstance(c, rpp.Line):
            if c.key == "BYPASS":
                bypass = c
            elif c.key == "PRESETNAME" and last is not None:
                last.preset = c.tokens[1] if len(c.tokens) > 1 else ""
            continue
        if c.name in FX_TAGS:
            label = c.tokens[1] if len(c.tokens) > 1 else c.name
            kind = label.split(":", 1)[0] if ":" in label else c.name
            name = label.split(":", 1)[1].strip() if ":" in label else Path(label).stem
            off = bypass is not None and len(bypass.tokens) > 1 and bypass.tokens[1] == "1"
            offline = bypass is not None and len(bypass.tokens) > 2 and bypass.tokens[2] == "1"
            params = {}
            if c.name == "JS":     # JSFX keep their slider values as plain numbers on the first line
                first = next((x for x in c.children if isinstance(x, rpp.Line)), None)
                if first is not None:
                    params = {f"slider{i + 1}": float(t) for i, t in enumerate(first.tokens)
                              if t not in ("-", "") and _isnum(t)}
            last = Device(name=name, kind=kind, on=chain_on and not off and not offline, params=params, native=c)
            out.append(last)
            bypass = None
        elif c.name == "PARMENV" and last is not None:
            pts, on = _envelope(c)
            idx = c.tokens[1].split(":")[0] if len(c.tokens) > 1 else "?"
            if on:
                envs[f"{last.name}/param {idx}"] = pts
    return out, envs


def _isnum(t):
    try:
        return math.isfinite(float(t))
    except ValueError:
        return False


def read(path, media_dir=None):
    path = Path(path).expanduser().resolve()
    root = rpp.load(path)
    proj_dir = Path(media_dir).expanduser().resolve() if media_dir is not None else path.parent
    _INDEX.pop(str(proj_dir), None)               # the folder may have changed since the last read
    rec = root.get("RECORD_PATH", default="") or ""
    tempo_ln = root.line("TEMPO")
    said = num(tempo_ln.tokens[1], 120.0) if tempo_ln is not None and len(tempo_ln.tokens) > 1 else 120.0
    tempo = said if 1.0 <= said <= 999.0 else 120.0  # 0, a negative or an absurd tempo divides by zero downstream
    sig = (num(tempo_ln.tokens[2], 4) if tempo_ln is not None and len(tempo_ln.tokens) > 2 else 4,
           num(tempo_ln.tokens[3], 4) if tempo_ln is not None and len(tempo_ln.tokens) > 3 else 4)
    sig = (sig[0] if 1 <= sig[0] <= 255 else 4, sig[1] if sig[1] in (1, 2, 4, 8, 16, 32, 64) else 4)
    bpb = quarters_per_bar(*sig)                     # quarter notes per bar: 6/8 is 3
    sr = root.get("SAMPLERATE", cast=int, default=44100) or 44100     # kept as written: an import names an unreal one
    tmap = root.chunk("TEMPOENVEX")
    tchanges = len(tmap.lines("PT")) if tmap is not None else 0
    proj = Project(path=path, daw="reaper", tempo=tempo, beats_per_bar=bpb, sample_rate=sr,
                   tempo_changes=tchanges, native=root, meter=(sig[0] or 4, sig[1] or 4))
    proj.warnings = []
    stack = []
    for i, tr in enumerate(root.chunks("TRACK")):
        name = tr.get("NAME", default="") or f"Track {i + 1}"
        vp = tr.line("VOLPAN")
        ms = tr.line("MUTESOLO")
        bus = tr.line("ISBUS")
        folder = bus is not None and len(bus.tokens) > 1 and bus.tokens[1] == "1"
        delta = int(max(-1e6, min(1e6, num(bus.tokens[2])))) if bus is not None and len(bus.tokens) > 2 else 0
        clips = [_clip(it, proj_dir, rec, proj.warnings, name) for it in tr.chunks("ITEM")]
        kinds = {c.kind for c in clips}
        kind = "folder" if folder else ("midi" if kinds and kinds <= {"midi", "empty"} else "audio")
        devices, envs = _devices(tr)
        fader_envs = set()
        for ch in tr.chunks():
            if ch.name in ENV_NAMES or ch.name.startswith("AUXVOLENV"):
                pts, on = _envelope(ch)
                if on and pts:
                    lab = ENV_NAMES.get(ch.name, "Send volume")
                    envs[lab] = pts
                    if ch.get("VOLTYPE", cast=int, default=0) == 1:
                        fader_envs.add(lab)
        t = Track(name=name, index=i, kind=kind, clips=clips, devices=devices, envelopes=envs,
                  volume=num(vp.tokens[1], 1.0) if vp is not None and len(vp.tokens) > 1 else 1.0,
                  pan=num(vp.tokens[2]) if vp is not None and len(vp.tokens) > 2 else 0.0,
                  muted=ms is not None and len(ms.tokens) > 1 and ms.tokens[1] == "1",
                  solo=ms is not None and len(ms.tokens) > 2 and ms.tokens[2] not in ("0", ""),
                  polarity=tr.get("IPHASE", cast=int, default=0) == 1,
                  parent=stack[-1] if stack else None, native=tr)
        t.fader_envelopes = fader_envs           # envelopes REAPER interpolates in fader position (VOLTYPE 1)
        proj.tracks.append(t)
        if folder:
            stack.append(t)
        elif delta < 0:                          # closes that many folders (never more than are open)
            del stack[max(0, len(stack) + delta):]
    if said != tempo:
        proj.warnings.append(f"the project gives no usable tempo ({said:g}): {tempo:g} BPM is assumed")
    if tchanges > 1:
        proj.warnings.append(f"the project has a tempo map ({tchanges} points): bar numbers assume {tempo:g} BPM")
    return proj
