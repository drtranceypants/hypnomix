"""A hand-written Standard MIDI File writer and reader (no MIDI library).

    write_smf(path, parts, timemap, ppq=480, meter=(4, 4), markers=None, name=None, end_beat=None, overwrite=False)
        Writes a format 1 file. Track 0 is the conductor: the file's name, the time signature (and its changes, when the
        TimeMap's beats_per_bar changes), a tempo event wherever the tempo changes (a ramp becomes quarter-beat steps,
        timemap.tempo_events), and optional markers [(beat, "text")]. Then one track per Part, named after it.
        Drum parts (Part.is_drum) are written on channel 10 (index 9); the other parts use each note's `chan`
        (channel 1 by default; 10 is never used for a pitched part).
        Rules the writer keeps: a note-off sorts before a note-on at the same tick; velocity is clamped to 1-127;
        a note is at least 1 tick long; a note that overlaps the next note of its pitch is cut where that note
        starts; every event is written in full (no running status). Positions are beats * ppq rounded to a tick:
        480 ppq gives 40 ticks per twelfth of a beat and about 1 ms per tick at 120 BPM.
        Refuses to replace a file that exists (overwrite=True to allow). Returns the Path.
    smf_bytes(parts, timemap, ...)   the same file as bytes.

    read_smf(path) -> (parts, timemap, meter)
        Reads format 0 and 1 (format 2 is read as format 1), running status, meta events, sysex and any ppq. One Part per
        track that has notes (a format 0 file is split by channel). Channel 10 becomes role "drums" with
        meta["drum"] True; other roles are guessed from the track name (bass, pad, keys, lead, voice) or left "".
        `timemap` is a TimeMap of steps (TimeMap.from_steps) built from the file's tempo events, with .meter and
        .beats_per_bar from its time signatures and `.markers` [(beat, text)]; `meter` is the first (numerator,
        denominator). A file with no tempo event is read as 120 BPM, with no time signature as 4/4.
        A note-on with velocity 0 is a note-off; a note never ended is closed at the end of its track.
        A file that is not MIDI, is damaged, or counts time in frames (SMPTE) ends with one plain sentence (CreateError). A last
        track that is merely shorter than its header says is read as far as it goes, and `timemap.notes` says it was cut short.

    check_notes(parts) -> [plain sentences]   what write_smf would have to change: notes with a pitch outside 0-127 (moved to
        the nearest end), a velocity outside 1-127 (clamped), a start before beat 0 (put at tick 0, so a part humanised
        a few ms early on the first downbeat loses that offset). Run.write_mid prints them as notes in the report.
"""
import math
import os
import struct
import tempfile
from pathlib import Path

from hypnomix.create import CreateError
from hypnomix.create.notes import Note, Part, deoverlap, sort_notes

VLQ_MAX = 0x0FFFFFFF
PPQ_MAX = 0x7FFF                 # the header's division: the top bit set means SMPTE frames, so ppq is 1 to 32767
ROLE_WORDS = (("drum", "drums"), ("kick", "drums"), ("bass", "bass"), ("pad", "pad"), ("piano", "keys"), ("key", "keys"),
              ("pluck", "pluck"), ("lead", "lead"), ("vocal", "voice"), ("voice", "voice"), ("choir", "voice"))


def vlq(n):
    """A variable-length quantity (7 bits per byte, high bit set on all but the last). The format holds 0 to 0x0FFFFFFF (four
    bytes): a negative number (which would never stop shifting) is 0 and a larger one is the largest."""
    n = min(VLQ_MAX, max(0, int(n)))
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def _meta(kind, data):
    return b"\xff" + bytes([kind]) + vlq(len(data)) + data


def _chunk(tag, body):
    return tag + struct.pack(">I", len(body)) + body


def _track_bytes(events):
    """events: list of (tick, order, bytes). Returns an MTrk chunk."""
    events = sorted(((max(0, int(t)), o, d) for t, o, d in events), key=lambda e: (e[0], e[1]))   # nothing before tick 0
    body, last = bytearray(), 0
    for tick, _, data in events:
        body += vlq(tick - last) + data
        last = tick
    body += vlq(0) + _meta(0x2F, b"")
    return _chunk(b"MTrk", bytes(body))


def _text(s):
    return str(s).encode("utf-8", "replace")[:250]


def _sig_bytes(num, den):
    dd = {1: 0, 2: 1, 4: 2, 8: 3, 16: 4, 32: 5}.get(int(den))
    if dd is None:
        raise CreateError(f"a time signature over {den} cannot be written (use 2, 4, 8, 16 or 32)")
    if not 1 <= int(num) <= 255:
        raise CreateError(f"a time signature of {num} beats cannot be written (use 1 to 255)")
    return _meta(0x58, bytes([int(num), dd, 24, 8]))


def channel_of(part, note):
    if part.is_drum:
        return 9
    c = int(note.chan)
    return c if 0 <= c <= 15 and c != 9 else 0


def _part_events(part, ppq):
    notes = deoverlap(part.notes, "same_pitch", 1.0 / ppq)
    evs, spans = [], {}
    for n in sort_notes(notes):
        if not (math.isfinite(float(n.start_beat)) and math.isfinite(float(n.end))):   # a broken note has no place in time
            continue
        on = max(0, int(round(n.start_beat * ppq)))
        off = max(on + 1, int(round(n.end * ppq)))
        key = (n.pitch, channel_of(part, n))
        prev = spans.get(key)
        if prev is not None and prev[1] > on:             # rounding made two notes of one pitch touch: end the first at the next start
            prev[1] = max(prev[0] + 1, on)
        rec = [on, off, n]
        spans[key] = rec
        evs.append(rec)
    out = []
    for on, off, n in evs:
        ch = channel_of(part, n)
        pitch = min(127, max(0, int(round(n.pitch))))
        vel = min(127, max(1, int(round(n.vel))))
        out.append((off, 0, bytes([0x80 | ch, pitch, 0])))
        out.append((on, 1, bytes([0x90 | ch, pitch, vel])))
    return out


def smf_bytes(parts, timemap, ppq=480, meter=(4, 4), markers=None, name=None, end_beat=None):
    parts = list(parts)
    ppq = int(ppq)
    if not 1 <= ppq <= PPQ_MAX:
        raise CreateError(f"a MIDI file can't count {ppq} ticks per beat (use 1 to {PPQ_MAX}; 480 is usual)")
    ends = [p.span()[1] for p in parts if p.notes]
    end = float(end_beat) if end_beat is not None else (max(ends) if ends else 4.0)
    cond = []
    if name:
        cond.append((0, 0, _meta(0x03, _text(name))))
    num, den = int(meter[0]), int(meter[1])
    cond.append((0, 1, _sig_bytes(num, den)))
    bpb = timemap.beats_per_bar
    if isinstance(bpb, (list, tuple)):
        seen = float(bpb[0])
        for bar in range(2, len(bpb) + 1):
            if float(bpb[bar - 1]) != seen:
                seen = float(bpb[bar - 1])
                n2 = seen * den / 4.0
                if abs(n2 - round(n2)) > 1e-9:
                    raise CreateError(f"a bar of {seen:g} beats cannot be written as a time signature over {den}")
                cond.append((int(round(timemap.bar_beat(bar) * ppq)), 1, _sig_bytes(int(round(n2)), den)))
    for beat, bpm in timemap.tempo_events(end):
        if not (bpm > 0 and math.isfinite(bpm)):                   # no tempo of zero (or NaN) can be written
            continue
        us = int(round(60_000_000 / bpm))
        us = min(0xFFFFFF, max(1, us))
        cond.append((int(round(beat * ppq)), 2, _meta(0x51, struct.pack(">I", us)[1:])))
    for beat, text in markers or ():
        if not math.isfinite(float(beat)):
            continue
        cond.append((int(round(beat * ppq)), 3, _meta(0x06, _text(text))))
    tracks = [_track_bytes(cond)]
    for p in parts:
        ev = [(0, 0, _meta(0x03, _text(p.name)))] + _part_events(p, ppq)
        tracks.append(_track_bytes(ev))
    head = _chunk(b"MThd", struct.pack(">HHH", 1, len(tracks), ppq))
    return head + b"".join(tracks)


def write_smf(path, parts, timemap, ppq=480, meter=(4, 4), markers=None, name=None, end_beat=None, overwrite=False):
    path = Path(path)
    if path.exists() and not overwrite:
        raise CreateError(f"{path.name} already exists: a Workshop tool never writes over a file (choose a new --out folder)")
    data = smf_bytes(parts, timemap, ppq, meter, markers, name, end_beat)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    except OSError as e:
        raise CreateError(f"can't write {path.name}: {e.strerror or e}")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except OSError as e:
        raise CreateError(f"can't write {path.name}: {e.strerror or e}")
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return path


def check_notes(parts):
    """Plain sentences about what the file format will change in these parts (see the module docstring)."""
    out = []
    for p in parts:
        pitch = sum(1 for n in p.notes if not 0 <= n.pitch <= 127)
        vel = sum(1 for n in p.notes if not 1 <= n.vel <= 127)
        early = sum(1 for n in p.notes if n.start_beat < 0)
        if pitch:
            out.append(f"{p.name}: {pitch} note{'s' if pitch != 1 else ''} had a pitch outside 0-127 and "
                       f"{'were' if pitch != 1 else 'was'} moved to the nearest end of the MIDI range")
        if vel:
            out.append(f"{p.name}: {vel} note{'s' if vel != 1 else ''} had a velocity outside 1-127 and "
                       f"{'were' if vel != 1 else 'was'} clamped")
        if early:
            out.append(f"{p.name}: {early} note{'s' if early != 1 else ''} start before beat 0 (played early on the first beat) "
                       f"and {'were' if early != 1 else 'was'} put at the very start of the file")
    return out


# ---------------------------------------------------------------- reading
def _guess_role(name, chan):
    if chan == 9:
        return "drums"
    low = (name or "").lower()
    for word, role in ROLE_WORDS:
        if word in low:
            return role
    return ""


def _parse_track(data, i, end):
    """Events of one track: (tick, kind, payload) with kind 'on', 'off', 'tempo', 'sig', 'name', 'marker'."""
    ev, tick, status = [], 0, None
    while i < end:
        d = 0
        for _ in range(4):
            if i >= end:
                raise CreateError("this MIDI file is cut off in the middle of a track")
            c = data[i]
            i += 1
            d = (d << 7) | (c & 0x7F)
            if not c & 0x80:
                break
        tick += d
        if i >= end:
            break
        b = data[i]
        if b == 0xFF:
            kind = data[i + 1]
            n, j = 0, i + 2
            for _ in range(4):
                c = data[j]
                j += 1
                n = (n << 7) | (c & 0x7F)
                if not c & 0x80:
                    break
            payload = data[j:j + n]
            i = j + n
            if kind == 0x51 and len(payload) == 3:
                ev.append((tick, "tempo", int.from_bytes(payload, "big")))   # a tempo of 0 is damage: read_smf says so
            elif kind == 0x58 and len(payload) >= 2:
                if payload[0] >= 1 and payload[1] <= 6:           # 0 beats or a denominator past 64 is damage: skip it
                    ev.append((tick, "sig", (payload[0], 2 ** payload[1])))
            elif kind == 0x03:
                ev.append((tick, "name", payload.decode("utf-8", "replace")))
            elif kind == 0x06:
                ev.append((tick, "marker", payload.decode("utf-8", "replace")))
            elif kind == 0x2F:
                break
            status = None if kind != 0x2F else status
            continue
        if b in (0xF0, 0xF7):
            n, j = 0, i + 1
            for _ in range(4):
                c = data[j]
                j += 1
                n = (n << 7) | (c & 0x7F)
                if not c & 0x80:
                    break
            i = j + n
            status = None
            continue
        if b & 0x80:
            status = b
            i += 1
        elif status is None:
            raise CreateError("this MIDI file has data before any status byte: it is damaged")
        hi, ch = status & 0xF0, status & 0x0F
        size = 1 if hi in (0xC0, 0xD0) else 2
        if i + size > end:
            raise CreateError("this MIDI file is cut off in the middle of a track")
        a = data[i]
        v = data[i + 1] if size == 2 else 0
        i += size
        if hi == 0x90 and v > 0:
            ev.append((tick, "on", (ch, a, v)))
        elif hi == 0x80 or (hi == 0x90 and v == 0):
            ev.append((tick, "off", (ch, a, v)))
    return ev


def read_smf(path):
    p = Path(path)
    try:
        data = p.read_bytes()
    except OSError as e:
        raise CreateError(f"can't read '{p}': {e.strerror or e}")
    if data[:4] != b"MThd" or len(data) < 14:
        raise CreateError(f"{p.name} is not a MIDI file")
    try:
        return _read_bytes(p, data)
    except (IndexError, struct.error, ValueError, ZeroDivisionError, OverflowError):
        raise CreateError(f"{p.name} is not a MIDI file or is cut short")


def _read_bytes(p, data):
    from hypnomix.create.timemap import TimeMap
    fmt, ntr, div = struct.unpack(">HHH", data[8:14])
    if div & 0x8000:
        raise CreateError(f"{p.name} counts time in frames (SMPTE), which hypnomix does not read: save it with beats (ppq)")
    ppq = div
    pos = 8 + struct.unpack(">I", data[4:8])[0]
    tracks, cut = [], False
    while pos + 8 <= len(data):
        tag, ln = data[pos:pos + 4], struct.unpack(">I", data[pos + 4:pos + 8])[0]
        body_end = min(len(data), pos + 8 + ln)
        if tag == b"MTrk" and pos + 8 + ln > len(data):
            cut = True
        if tag == b"MTrk":
            tracks.append(_parse_track(data, pos + 8, body_end))
        pos = pos + 8 + ln
    if not tracks:
        raise CreateError(f"{p.name} has no tracks")
    tempos, sigs, markers, parts = [], [], [], []
    for ti, ev in enumerate(tracks):
        name = ""
        open_, notes = {}, []
        last_tick = ev[-1][0] if ev else 0
        for tick, kind, pl in ev:
            if kind == "tempo":
                tempos.append((tick, pl))
            elif kind == "sig":
                sigs.append((tick, pl))
            elif kind == "marker":
                markers.append((tick / ppq, pl))
            elif kind == "name" and not name:
                name = pl
            elif kind == "on":
                open_.setdefault((pl[0], pl[1]), []).append((tick, pl[2]))
            elif kind == "off":
                q = open_.get((pl[0], pl[1]))
                if q:
                    on, vel = q.pop(0)
                    notes.append((on, tick, pl[1], vel, pl[0]))
        for (ch, pitch), q in open_.items():
            for on, vel in q:
                notes.append((on, max(last_tick, on + 1), pitch, vel, ch))
        if not notes:
            continue
        notes.sort()
        chans = sorted({n[4] for n in notes})
        groups = [(c, [n for n in notes if n[4] == c]) for c in chans] if fmt == 0 and len(chans) > 1 else [(None, notes)]
        for c, grp in groups:
            chs = sorted({n[4] for n in grp})
            drum = chs == [9]
            nm = name or (f"Channel {c + 1}" if c is not None else f"Track {ti + 1}")
            if c is not None and name:
                nm = f"{name} ch{c + 1}"
            part = Part(nm, _guess_role(name, 9 if drum else chs[0]),
                        [Note(on / ppq, max(1, off - on) / ppq, pitch, vel, ch) for on, off, pitch, vel, ch in grp],
                        {"drum": True} if drum else {})
            parts.append(part)
    tempos.sort()
    if tempos:
        tm = TimeMap.from_steps([(t / ppq, 60_000_000 / us) for t, us in tempos])
    else:
        tm = TimeMap.constant(120.0)
    sigs.sort()
    meter = tuple(sigs[0][1]) if sigs else (4, 4)
    first = meter[0] * 4.0 / meter[1]
    tm.beats_per_bar = int(first) if first == int(first) else first
    tm.meter = meter
    if len({s[1] for s in sigs}) > 1:                                 # meter changes: a per-bar list
        end = max([n.end for pt in parts for n in pt.notes] + [s[0] / ppq for s in sigs] + [1.0])
        lst, beat, k = [], 0.0, 0
        cur = meter[0] * 4.0 / meter[1]
        while beat < end + cur:
            while k < len(sigs) and sigs[k][0] / ppq <= beat + 1e-6:
                cur = sigs[k][1][0] * 4.0 / sigs[k][1][1]
                k += 1
            if cur <= 0:                                              # never loop forever on a bar of no length
                break
            lst.append(cur)
            beat += cur
        if lst:
            tm.beats_per_bar = lst
    tm.markers = markers
    if fmt == 2:
        tm.notes.append("a format 2 MIDI file was read as format 1")
    if cut:
        tm.notes.append("the MIDI file is cut short (a track claims more bytes than the file holds): what is there was read")
    return parts, tm, meter
