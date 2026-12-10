"""Read a commercial DAW's plain-text session-info export into the shared project model (`model.py`).

Read-only and fail-soft: unknown sections are skipped with a note in `project.warnings`.
Supports tab-separated tables (with or without padding spaces) and time values in:
  - minutes:seconds  (MM:SS.mmm or HH:MM:SS.mmm)
  - timecode         (HH:MM:SS:FF or HH:MM:SS;FF, using TIMECODE FORMAT and SESSION START TIMECODE)
  - samples          (integer sample count, using SAMPLE RATE)
  - bars|beats       (bar|beat|ticks at 960 ticks per beat, using TEMPO and METER if present)
"""
from pathlib import Path
import math
import re

from hypnomix.project.model import Clip, Marker, Project, Take, Track, quarters_per_bar

AUDIO_EXTS = (".wav", ".aif", ".aiff", ".flac")
TICKS_PER_BEAT = 960.0

_HEADER_KEYS = ("SESSION NAME:", "SAMPLE RATE:", "BIT DEPTH:", "SESSION START TIMECODE:")
_KNOWN_SECTIONS = {
    "FILES IN SESSION": "files",
    "ONLINE FILES IN SESSION": "files",
    "OFFLINE FILES IN SESSION": "files",
    "ONLINE CLIPS IN SESSION": "online_clips",
    "ONLINE REGIONS IN SESSION": "online_clips",
    "TRACK LISTING": "tracks",
    "MARKERS LISTING": "markers",
    "TEMPO": "tempo",
    "TEMPO MAP": "tempo",
}

_TC_RE = re.compile(r"^(\d+):(\d{2}):(\d{2})[:;](\d{2})(?:\.(\d+))?$")
_MINSEC_RE = re.compile(r"^(?:(\d+):)?(\d{1,2}):(\d{2})\.(\d+)$")
_BARS_RE = re.compile(r"^(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)$")   # "2|1|000" or padded "2| 1| 000"
_SAMPLES_RE = re.compile(r"^(\d+)(?:\s+samples?)?$", re.I)


def _norm_section(line):
    """Collapse spaced-out uppercase section titles ('T R A C K  L I S T I N G' -> 'TRACK LISTING')."""
    s = line.strip()
    if not s or "\t" in s or ":" in s:
        return None
    if not re.match(r"^[A-Z0-9][A-Z0-9 \-/]+$", s):
        return None
    # Spaced-out letters: single letters separated by single spaces, words separated by 2+ spaces
    if re.search(r"(?:^| )[A-Z] [A-Z](?: |$)", s):
        words = [re.sub(r"\s+", "", w) for w in re.split(r" {2,}", s)]
        return " ".join(w for w in words if w)
    # Plain uppercase section heading (at least two words or known single-word heading)
    if s in _KNOWN_SECTIONS or (" " in s and len(s) >= 6):
        return re.sub(r"\s+", " ", s)
    return None


def _decode_text(path):
    raw = Path(path).read_bytes()
    if not raw or b"\x00" in raw[:4096]:
        raise ValueError("empty or binary file")
    for enc in ("utf-8-sig", "utf-8", "mac_roman", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("unreadable text encoding")


def is_session_info(path):
    """True when `path` is a .txt file that starts like a session-info text export."""
    p = Path(path)
    if not p.is_file() or p.suffix.lower() != ".txt":
        return False
    try:
        raw = p.read_bytes()[:4096]
    except OSError:
        return False
    if not raw or b"\x00" in raw:
        return False
    text = raw.decode("utf-8", "replace")
    hits = sum(1 for k in _HEADER_KEYS if k in text)
    return hits >= 2


def find_session_info(folder):
    """A folder -> its session-info .txt export (None when none is present): the one named like the folder,
    or the only one, or the newest."""
    p = Path(folder)
    if not p.is_dir():
        return None
    found = sorted(x for x in p.glob("*.txt") if is_session_info(x))
    if not found:
        return None
    own = p / f"{p.name}.txt"
    if own in found:
        return own
    if len(found) > 1:
        return max(found, key=lambda x: (x.stat().st_mtime, x.name))
    return found[0]


_STATE_WORD_RE = re.compile(r"[A-Za-z][A-Za-z-]*")


def _state_words(text):
    """A STATE line or STATE cell -> its words, lower-case. Whole words only: "Unmuted" must not count as "muted",
    and "Solo Safe" must not count as "solo"."""
    return set(_STATE_WORD_RE.findall((text or "").lower()))


_TEMPO_HEAD_RE = re.compile(r"\b(?:tempo|bpm)\b")


def _tempo_column(cols):
    """A tempo table's header row -> the index of its tempo column; None when this row is not such a header."""
    if any(re.match(r"^\d+(?:\.\d+)?$", c) for c in cols):
        return None                      # a row with a number in it is data, not a header
    for i, c in enumerate(cols):
        if _TEMPO_HEAD_RE.search(c.lower()):
            return i
    return None


def _tempo_candidates(cols):
    """The cells of a tempo-table row that could be a tempo, as (index, BPM)."""
    return [(i, float(c)) for i, c in enumerate(cols)
            if re.match(r"^\d+(?:\.\d+)?$", c) and 20.0 <= float(c) <= 400.0]


def _tempo_in_row(cols, col):
    """A tempo-table row -> its BPM, or None when the row does not give one.

    `col` is the index a header row named, or None when the table has no header. A bar or location number can fall in
    the same range as a tempo ("97  97|1|000  140.000000" is 140 BPM at bar 97, not 97 BPM), so with no named column a
    row counts only when one cell alone could be a tempo.
    """
    vals = _tempo_candidates(cols)
    if col is not None:
        return next((v for i, v in vals if i == col), None)
    return vals[0][1] if len(vals) == 1 else None


def _positive(text):
    try:
        v = float(text.strip().split()[0])
        return math.isfinite(v) and v > 0
    except (ValueError, IndexError):
        return False


def extras(path):
    """What `read` leaves out that an import of the same session can use: each track's plug-in names (its
    'PLUG-INS:' line, one name per tab-separated cell), in track order as `read` lists the tracks, and whether the
    text gives a tempo and a time signature at all (`read` falls back to 120 BPM and 4/4 when it does not; the same
    lines count here). -> dict(plugins=[[names] per track], tempo_given=bool, meter_given=bool)."""
    plugins, tempo_given, meter_given, section = [], False, False, None
    tempo_col = None
    for ln in _decode_text(Path(path)).splitlines():
        norm = _norm_section(ln)
        if norm is not None:
            section = _KNOWN_SECTIONS.get(norm, "other")
            tempo_col = None
            continue
        s = ln.strip()
        key, _, val = s.partition(":")
        key = key.strip().upper()
        if section is None and key == "TEMPO" and _positive(val):
            tempo_given = True
        elif section is None and key in ("METER", "TIME SIGNATURE") and re.match(r"\s*\d+\s*/\s*\d+", val):
            meter_given = True
        elif section == "tempo" and s:
            if ":" in s and "\t" not in s:
                tempo_given = tempo_given or (key == "TEMPO" and _positive(val))
            else:
                cols = _split_row(ln)
                head = _tempo_column(cols)
                if head is not None:
                    tempo_col = head
                elif _tempo_in_row(cols, tempo_col) is not None:
                    tempo_given = True
        elif section == "tracks":
            if key == "TRACK NAME":
                plugins.append([])
            elif key == "PLUG-INS" and plugins:
                plugins[-1] += [c.strip() for c in val.split("\t") if c.strip()]
    return dict(plugins=plugins, tempo_given=tempo_given, meter_given=meter_given)


def _parse_fps(text):
    """'29.97 Drop Frame' -> (29.97, True); '24 Frame' -> (24.0, False). Unknown: 30 fps, non-drop."""
    drop = bool(text) and "drop" in text.lower() and "non" not in text.lower()
    m = re.search(r"(\d+(?:\.\d+)?)", text or "")
    v = float(m.group(1)) if m else 30.0
    return (v if math.isfinite(v) and v > 0 else 30.0), drop


def _tc_seconds(hh, mm, ss, ff, fps, drop):
    """A timecode label -> seconds. 29.97 and 23.976 count whole frames at the rounded rate and play slower;
    drop-frame skips frame labels 0 and 1 each minute except every tenth."""
    nominal = int(round(fps))
    frames = ((hh * 60 + mm) * 60 + ss) * nominal + ff
    if drop and nominal in (30, 60):
        per = nominal // 15
        minutes = hh * 60 + mm
        frames -= per * (minutes - minutes // 10)
    return frames / fps


def _parse_time(text, sr, fps, tempo, beats_per_bar, origin=0.0, is_duration=False):
    """Parse a time value in Min:Sec, Timecode, Samples, or Bars|Beats into seconds."""
    s = (text or "").strip()
    if not s:
        return None
    m = _BARS_RE.match(s)
    if m:
        bar, beat, ticks = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if is_duration:
            beats = bar * beats_per_bar + beat + ticks / TICKS_PER_BEAT
        else:
            beats = (bar - 1) * beats_per_bar + (beat - 1) + ticks / TICKS_PER_BEAT
        return max(0.0, beats * 60.0 / tempo)
    m = _TC_RE.match(s)
    if m:
        hh, mm, ss, ff = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
        sub = int(m.group(5)) / 100.0 if m.group(5) else 0.0
        fps_, drop = fps if isinstance(fps, tuple) else (fps, False)
        secs = _tc_seconds(hh, mm, ss, ff, fps_, drop or ";" in s) + sub / fps_
        return secs if is_duration else max(0.0, secs - origin)
    m = _MINSEC_RE.match(s)
    if m:
        hh = int(m.group(1)) if m.group(1) else 0
        mm, ss = int(m.group(2)), int(m.group(3))
        frac = float("0." + m.group(4))
        return hh * 3600.0 + mm * 60.0 + ss + frac
    m = _SAMPLES_RE.match(s)
    if m:
        return int(m.group(1)) / float(sr)
    return None


def _split_row(line):
    """Split a tab-separated row, trimming padding spaces around each cell."""
    return [c.strip() for c in line.split("\t")]


def _resolve_audio(clip_name, source_file, file_locs, search_dirs):
    """Find the audio file on disk for a clip, or return a best-guess Path so missing() can report it."""
    candidates = []
    if source_file:
        candidates.append(source_file)
    if clip_name and clip_name not in candidates:
        candidates.append(clip_name)
    # Strip trailing clip-edit suffixes like "-01" only as a fallback
    base_candidates = list(candidates)
    for name in base_candidates:
        stem = Path(name).stem if Path(name).suffix.lower() in AUDIO_EXTS else name
        for ext in AUDIO_EXTS:
            c = stem + ext
            if c not in candidates:
                candidates.append(c)

    # Check known file location from FILES IN SESSION first
    if source_file and source_file in file_locs:
        loc = Path(file_locs[source_file])
        p = loc / source_file
        if p.is_file():
            return p

    for d in search_dirs:
        if not d.is_dir():
            continue
        for name in candidates:
            p = d / name
            if p.is_file():
                return p
        # Case-insensitive match in directory
        by_low = {f.name.lower(): f for f in d.iterdir() if f.is_file()}
        for name in candidates:
            if name.lower() in by_low:
                return by_low[name.lower()]

    # Not found on disk: return best-guess path in primary search dir
    primary = search_dirs[0] if search_dirs else Path(".")
    fallback = source_file or (clip_name if Path(clip_name).suffix.lower() in AUDIO_EXTS else f"{clip_name}.wav")
    return primary / fallback


def _track_export(track_name, search_dirs):
    """A full-length export of a whole track ("Lead.wav" for the track "Lead"), or None. Exports made from the
    session start hold every clip of the track at its timeline position."""
    names = [track_name + ext for ext in AUDIO_EXTS]
    for d in search_dirs:
        if not d.is_dir():
            continue
        by_low = {f.name.lower(): f for f in d.iterdir() if f.is_file()}
        for n in names:
            if n.lower() in by_low:
                return by_low[n.lower()]
    return None


def read(path, audio_dir=None):
    """Parse a session-info text export into a `Project`."""
    p = Path(path).resolve()
    text = _decode_text(p)
    lines = text.splitlines()

    # Check that this looks like a session-info export
    header_hits = sum(1 for ln in lines[:40] if any(ln.strip().startswith(k) for k in _HEADER_KEYS))
    if header_hits < 2:
        raise ValueError("not a session-info text export (missing session header)")

    sr = 44100
    tempo = 120.0
    meter = (4, 4)
    fps = (30.0, False)
    start_tc_raw = ""
    warnings = []

    # First pass: header key-value lines before the first section
    i = 0
    while i < len(lines):
        ln = lines[i].strip()
        if _norm_section(ln) is not None:
            break
        if ":" in ln:
            k, v = ln.split(":", 1)
            k, v = k.strip().upper(), v.strip()
            if k == "SAMPLE RATE":
                try:
                    sr_val = float(v.split()[0])
                    sr = int(round(sr_val)) if math.isfinite(sr_val) else 0
                except (ValueError, IndexError, OverflowError):
                    sr = 0
                if sr <= 0:
                    sr = 44100
                    warnings.append(f"could not read sample rate ({v}); using 44100 Hz")
            elif k == "TIMECODE FORMAT":
                fps = _parse_fps(v)
            elif k == "SESSION START TIMECODE":
                start_tc_raw = v
            elif k == "TEMPO":
                try:
                    t_val = float(v.split()[0])
                    if math.isfinite(t_val) and t_val > 0:
                        tempo = t_val
                except (ValueError, IndexError):
                    pass
            elif k in ("METER", "TIME SIGNATURE"):
                m = re.match(r"(\d+)\s*/\s*(\d+)", v)
                if m:
                    meter = (int(m.group(1)), int(m.group(2)))
        i += 1

    beats_per_bar = quarters_per_bar(*meter)
    origin = 0.0
    if start_tc_raw and _TC_RE.match(start_tc_raw):
        origin = _parse_time(start_tc_raw, sr, fps, tempo, beats_per_bar, origin=0.0, is_duration=True) or 0.0

    # Split remaining lines into (section_name, body_lines)
    sections = []
    cur_name, cur_body = None, []
    while i < len(lines):
        norm = _norm_section(lines[i])
        if norm is not None:
            if cur_name is not None:
                sections.append((cur_name, cur_body))
            cur_name, cur_body = norm, []
        elif cur_name is not None:
            cur_body.append(lines[i])
        i += 1
    if cur_name is not None:
        sections.append((cur_name, cur_body))

    file_locs = {}
    clip_to_file = {}
    tracks = []
    markers = []
    tempo_changes = 0
    from_exports = edited = 0

    base_dir = Path(audio_dir).resolve() if audio_dir else p.parent
    search_dirs = [base_dir, base_dir / "Audio Files"]

    # Process metadata sections first (tempo, files, online_clips) so tracks can use them
    for sec_name, body in sections:
        kind = _KNOWN_SECTIONS.get(sec_name)
        if kind == "tempo":
            pts, tempo_col, unclear = 0, None, 0
            for ln in body:
                s = ln.strip()
                if not s:
                    continue
                if ":" in s and "\t" not in s:
                    k, v = s.split(":", 1)
                    if k.strip().upper() == "TEMPO":
                        try:
                            t_val = float(v.strip().split()[0])
                            if math.isfinite(t_val) and t_val > 0:
                                tempo = t_val
                        except (ValueError, IndexError):
                            pass
                    continue
                cols = _split_row(ln)
                head = _tempo_column(cols)
                if head is not None:
                    tempo_col = head
                    continue
                val = _tempo_in_row(cols, tempo_col)
                if val is None:
                    if tempo_col is None and len(_tempo_candidates(cols)) > 1:
                        unclear += 1          # two numbers that could both be a tempo, and no column to tell them apart
                    continue
                if pts == 0:
                    tempo = val
                pts += 1
            if pts > 1:
                tempo_changes = pts
            if unclear:
                warnings.append(f"{unclear} row(s) of the tempo table hold more than one number that could be a "
                                "tempo and no column named 'Tempo' to tell them apart: they were not read")
        elif kind == "files":
            for ln in body:
                if "\t" not in ln:
                    continue
                cols = _split_row(ln)
                if len(cols) >= 2 and cols[0].lower() not in ("filename", "file name"):
                    file_locs[cols[0]] = cols[1]
        elif kind == "online_clips":
            for ln in body:
                if "\t" not in ln:
                    continue
                cols = _split_row(ln)
                if len(cols) >= 2 and cols[0].lower() not in ("clip name", "region name"):
                    clip_to_file[cols[0]] = cols[1]
        elif kind is None:
            warnings.append(f"skipped unknown section: {sec_name}")

    # Process tracks and markers
    for sec_name, body in sections:
        kind = _KNOWN_SECTIONS.get(sec_name)
        if kind == "tracks":
            cur_track = None
            col_map = None
            for ln in body:
                s = ln.strip()
                if not s:
                    continue
                if s.upper().startswith("TRACK NAME:"):
                    tname = s.split(":", 1)[1].strip() or f"Track {len(tracks) + 1}"
                    cur_track = Track(name=tname, index=len(tracks), kind="audio")
                    tracks.append(cur_track)
                    col_map = None
                    continue
                if cur_track is None:
                    continue
                if s.upper().startswith("STATE:"):
                    st = _state_words(s.split(":", 1)[1])
                    cur_track.muted = "muted" in st
                    cur_track.solo = "solo" in st and "safe" not in st
                    cur_track.active = "inactive" not in st
                    continue
                if "\t" not in ln:
                    continue
                cols = _split_row(ln)
                low = [c.lower() for c in cols]
                if any(h in low for h in ("clip name", "region name")) and "start time" in low:
                    col_map = {name: idx for idx, name in enumerate(low)}
                    continue
                if col_map is None:
                    continue
                name_idx = col_map.get("clip name", col_map.get("region name"))
                start_idx = col_map.get("start time")
                end_idx = col_map.get("end time")
                dur_idx = col_map.get("duration")
                state_idx = col_map.get("state")
                if name_idx is None or start_idx is None or len(cols) <= max(name_idx, start_idx):
                    continue
                cname = cols[name_idx]
                if not cname:
                    continue
                t_start = _parse_time(cols[start_idx], sr, fps, tempo, beats_per_bar, origin=origin)
                if t_start is None:
                    warnings.append(f"{cur_track.name}: could not read start time '{cols[start_idx]}' for {cname}")
                    continue
                t_end = _parse_time(cols[end_idx], sr, fps, tempo, beats_per_bar, origin=origin) \
                    if end_idx is not None and end_idx < len(cols) else None
                t_dur = _parse_time(cols[dur_idx], sr, fps, tempo, beats_per_bar, origin=0.0, is_duration=True) \
                    if dur_idx is not None and dur_idx < len(cols) else None
                if t_end is not None and t_end > t_start:
                    length = t_end - t_start
                elif t_dur is not None and t_dur > 0:
                    length = t_dur
                else:
                    continue
                if any(abs(c.start - t_start) < 1e-6 and c.name == cname for c in cur_track.clips):
                    continue                # a stereo track lists each clip once per channel
                muted = state_idx is not None and state_idx < len(cols) \
                    and "muted" in _state_words(cols[state_idx])
                src_file = clip_to_file.get(cname, "")
                audio_path = _resolve_audio(cname, src_file, file_locs, search_dirs)
                take = Take(name=src_file or cname, path=audio_path, kind="audio")
                is_edit = bool(src_file) and Path(src_file).stem.lower() != cname.lower()
                if not audio_path.is_file() or is_edit:
                    export = _track_export(cur_track.name, search_dirs)
                    if export is not None:      # a full-length track export: play this clip's span of it
                        take = Take(name=export.name, path=export, offset=t_start, kind="audio")
                        from_exports += 1
                    elif audio_path.is_file():
                        edited += 1             # an edit of a longer file: the export gives no offset into it
                cur_track.clips.append(Clip(name=cname, start=t_start, length=length, takes=[take], muted=muted))

        elif kind == "markers":
            col_map = None
            for ln in body:
                if "\t" not in ln:
                    continue
                cols = _split_row(ln)
                low = [c.lower() for c in cols]
                if "location" in low and "name" in low:
                    col_map = {name: idx for idx, name in enumerate(low)}
                    continue
                if col_map is None:
                    continue
                loc_idx = col_map.get("location")
                ref_idx = col_map.get("time reference")
                name_idx = col_map.get("name")
                comm_idx = col_map.get("comments")
                if name_idx is None or name_idx >= len(cols):
                    continue
                m_time = None
                if loc_idx is not None and loc_idx < len(cols):
                    m_time = _parse_time(cols[loc_idx], sr, fps, tempo, beats_per_bar, origin=origin)
                if m_time is None and ref_idx is not None and ref_idx < len(cols):
                    m_time = _parse_time(cols[ref_idx], sr, fps, tempo, beats_per_bar, origin=0.0)
                if m_time is None:
                    continue
                m_name = cols[name_idx] or f"Marker {len(markers) + 1}"
                m_comment = cols[comm_idx] if comm_idx is not None and comm_idx < len(cols) else ""
                markers.append(Marker(name=m_name, time=m_time, comment=m_comment))

    if from_exports:
        warnings.append(f"{from_exports} clip(s) played from the full-length track exports in the folder (named "
                        "like the tracks), which must start at the session start")
    if edited:
        warnings.append(f"{edited} clip(s) are edits of a longer source file: the export gives no offset into the "
                        "file, so they are played from the file's start (positions are right, the audio inside may "
                        "not be; full-length track exports avoid this)")

    return Project(
        path=p,
        daw="session_info",
        tempo=tempo,
        beats_per_bar=beats_per_bar,
        sample_rate=sr,
        tracks=tracks,
        tempo_changes=tempo_changes,
        meter=meter,
        markers=markers,
        warnings=warnings,
    )
