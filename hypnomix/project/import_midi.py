"""Read a standard MIDI file (.mid / .midi) into the import model (hypnomix.project.importer).

Every track chunk that holds channel messages becomes one MIDI track with one region at the start. The region keeps
the track's channel messages byte for byte (note channels, pitch bend, every controller, channel pressure, poly
pressure, program changes) as a small format-0 file of its own: that is what MPE needs, each note on its own channel
with its own bend, CC 74 and pressure. The region's `notes` are only for counting and the report. Formats 0 and 1 are
read; format 2 and SMPTE time are refused. Sysex, later time signatures and an SMPTE offset are counted, not carried.
"""
from pathlib import Path

from hypnomix.project import mpe

MAX_BYTES = mpe.MAX_BYTES
MAX_DELTA = 0x0FFFFFFF           # the longest time between two events the format can hold (four bytes)


def _varlen(b, i, end):
    v = 0
    for _ in range(4):
        if i >= end:
            raise ValueError("the MIDI file is cut off in the middle of a number")
        c = b[i]
        i += 1
        v = (v << 7) | (c & 0x7F)
        if not c & 0x80:
            return v, i
    raise ValueError("the MIDI file has a number longer than four bytes, which the format does not allow")


def _header(b):
    if len(b) < 14 or b[:4] != b"MThd":
        raise ValueError("this is not a standard MIDI file (it does not start with MThd)")
    hlen = int.from_bytes(b[4:8], "big")
    if hlen < 6 or 8 + hlen > len(b):
        raise ValueError("the MIDI file's header is cut off")
    fmt, ntrk, div = (int.from_bytes(b[8 + 2 * k:10 + 2 * k], "big") for k in range(3))
    if fmt == 2:
        raise ValueError("this MIDI file is format 2 (independent sequences), which is not imported; save it as "
                         "format 0 or 1")
    if fmt > 2:
        raise ValueError(f"the MIDI file says it is format {fmt}; only formats 0, 1 and 2 exist")
    if div & 0x8000 or div == 0:
        raise ValueError("this MIDI file counts time in SMPTE frames, which is not imported")
    return ntrk, div, 8 + hlen


def _track(b, i, end, st):
    """One MTrk body b[i:end] -> dict(name, msgs [(tick, bytes)], last tick). Tempo and time signature go in `st`."""
    tick, status, msgs, name = 0, 0, [], None
    while i < end:
        d, i = _varlen(b, i, end)
        tick += d
        if i >= end:
            raise ValueError("the MIDI file's track is cut off after a time")
        c = b[i]
        if c == 0xFF:
            if i + 1 >= end:
                raise ValueError("the MIDI file is cut off in a meta event")
            kind = b[i + 1]
            ln, j = _varlen(b, i + 2, end)
            if j + ln > end:
                raise ValueError("the MIDI file is cut off in a meta event")
            data = b[j:j + ln]
            i, status = j + ln, 0
            if kind == 0x2F:
                break
            if kind == 0x03 and name is None:
                name = data.decode("utf-8", "replace").strip("\x00 ")
            elif kind == 0x51 and ln == 3:
                st["tempo"].append((tick, 60e6 / max(1, int.from_bytes(data, "big"))))
            elif kind == 0x58 and ln >= 2:
                if st["sig"] is None:
                    st["sig"] = (data[0], 2 ** min(data[1], 8), tick)
                elif (data[0], 2 ** min(data[1], 8)) != st["sig"][:2]:
                    st["sig_later"] += 1
            elif kind == 0x54:
                st["smpte"] += 1
        elif c in (0xF0, 0xF7):
            ln, j = _varlen(b, i + 1, end)
            if j + ln > end:
                raise ValueError("the MIDI file is cut off in a system exclusive message")
            i, status = j + ln, 0
            st["sysex"] += 1
        else:
            if c & 0x80:
                if c >= 0xF0:
                    raise ValueError(f"the MIDI file has a system message (0x{c:02X}) a file may not hold")
                status, i = c, i + 1
            elif not status:
                raise ValueError("the MIDI file has a data byte with no status before it")
            size = 1 if status & 0xF0 in (0xC0, 0xD0) else 2
            if i + size > end:
                raise ValueError("the MIDI file is cut off in a channel message")
            d2 = b[i:i + size]
            if any(x & 0x80 for x in d2):
                raise ValueError("the MIDI file has a status byte where a data byte belongs")
            i += size
            st["events"] = st.get("events", 0) + 1
            if st["events"] > mpe.MAX_EVENTS:
                raise ValueError(f"the MIDI file holds more than {mpe.MAX_EVENTS:,} events, so it is not read")
            msgs.append((tick, bytes((status,)) + d2))
    return dict(name=name, msgs=msgs, last=tick)


def parse(b):
    """The file's bytes -> (ppq, [track dict], state). Raises ValueError, in one sentence, on a file it cannot read."""
    if len(b) > MAX_BYTES:
        raise ValueError(f"the MIDI file is larger than {MAX_BYTES // (1024 * 1024)} MB, so it is not read")
    ntrk, ppq, i = _header(b)
    st = dict(tempo=[], sig=None, sig_later=0, sysex=0, smpte=0, events=0)
    tracks = []
    while i + 8 <= len(b) and len(tracks) < ntrk:
        size = int.from_bytes(b[i + 4:i + 8], "big")
        if b[i:i + 4] == b"MTrk":
            if i + 8 + size > len(b):
                raise ValueError("the MIDI file is cut off in the middle of a track")
            tracks.append(_track(b, i + 8, i + 8 + size, st))
        i += 8 + size
    if len(tracks) < ntrk:
        raise ValueError(f"the MIDI file says it has {ntrk} track(s) but holds {len(tracks)}")
    return ppq, tracks, st


def _vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.insert(0, 0x80 | (n & 0x7F))
        n >>= 7
    return bytes(out)


def _gap(d):
    """A time of any length. The meta events left out (text, markers) can leave a gap longer than the format's four
    bytes hold: such a gap is written in steps, with an empty text event at each."""
    out = []
    while d > MAX_DELTA:
        out.append(_vlq(MAX_DELTA) + b"\xff\x01\x00")
        d -= MAX_DELTA
    out.append(_vlq(d))
    return b"".join(out)


def track_smf(msgs, ppq, end_tick):
    """A format-0 file of exactly these channel messages at their ticks, ending at `end_tick`."""
    parts, last = [], 0
    for t, m in msgs:
        parts.append(_gap(t - last) + m)
        last = t
    parts.append(_gap(max(0, end_tick - last)) + b"\xff\x2f\x00")
    body = b"".join(parts)
    return b"MThd" + (6).to_bytes(4, "big") + (0).to_bytes(2, "big") + (1).to_bytes(2, "big") + \
        ppq.to_bytes(2, "big") + b"MTrk" + len(body).to_bytes(4, "big") + body


def _notes(msgs, ppq):
    """Note-ons paired with the next note-off of the same channel and key -> [(beat, length, key, velocity)]."""
    open_, out = {}, []
    for t, m in msgs:
        hi, ch = m[0] & 0xF0, m[0] & 0x0F
        if hi == 0x90 and m[2]:
            open_.setdefault((ch, m[1]), []).append((t, m[2]))
        elif hi in (0x80, 0x90) and open_.get((ch, m[1])):
            t0, vel = open_[(ch, m[1])].pop(0)
            out.append((t0 / ppq, max(t - t0, 1) / ppq, m[1], vel))
    for (ch, key), rest in open_.items():
        out += [(t0 / ppq, 1.0, key, vel) for t0, vel in rest]
    return sorted(out)


def _counts(msgs):
    c = dict(bend=0, slide=0, pressure=0, poly=0, notes={})
    for _, m in msgs:
        hi, ch = m[0] & 0xF0, m[0] & 0x0F
        if hi == 0x90 and m[2]:
            c["notes"][ch] = c["notes"].get(ch, 0) + 1
        elif hi == 0xE0:
            c["bend"] += 1
        elif hi == 0xD0:
            c["pressure"] += 1
        elif hi == 0xA0:
            c["poly"] += 1
        elif hi == 0xB0 and m[1] == 74:
            c["slide"] += 1
    return c


def _notes_lines(c, mpe_like):
    ch = ", ".join(f"{k + 1} ({n} note{'s' if n != 1 else ''})" for k, n in sorted(c["notes"].items())) or "none"
    lines = [f"channels with notes: {ch}; kept as they were: {c['bend']} pitch bend, {c['slide']} CC 74, "
             f"{c['pressure']} channel pressure, {c['poly']} poly pressure event(s)"]
    if mpe_like:
        lines.append("This track looks like MPE (per-note bend, pressure and slide). Its values are kept as they were "
                     "and set to hold between points. Switch the track's MPE mode on in HypnoMix Studio (ask the "
                     "Assistant: set MPE on this track) so the instrument is told.")
    return lines


def _tempo(st, ppq):
    """Tempo events (tick, bpm) -> (first bpm, [(beat, bpm)] for the later ones)."""
    ev = sorted(st["tempo"])
    bpm = ev[0][1] if ev else 120.0
    return bpm, [(t / ppq, v) for t, v in ev[1:] if v != bpm or t]


def read(path):
    path = Path(path).expanduser().resolve()
    if path.stat().st_size > MAX_BYTES:
        raise ValueError(f"{path.name} is larger than {MAX_BYTES // (1024 * 1024)} MB, so it is not read")
    ppq, tracks, st = parse(path.read_bytes())
    from hypnomix.project.importer import Budget
    budget = Budget(path.name)
    out = []
    for t in tracks:
        if not t["msgs"]:
            continue
        beats = max(1, -(-t["last"] // ppq))
        smf = track_smf(t["msgs"], ppq, beats * ppq)
        notes = _notes(t["msgs"], ppq)
        c = _counts(t["msgs"])
        budget.add(tracks=1, regions=1, notes=len(notes))
        name = t["name"] or f"MIDI {len(out) + 1}"
        expressive = bool(c["bend"] or c["pressure"] or c["poly"] or c["slide"])
        like = mpe.looks_like_mpe(smf)
        out.append(dict(name=name, kind="midi", regions=[], notes=_notes_lines(c, like),
                        midi=[dict(name=name, position=0.0, length=float(beats), notes=notes, smf=smf,
                                   expressive=expressive)]))
    if not out:
        raise ValueError("the MIDI file holds no channel messages (no notes or controllers), so there is nothing "
                         "to import")
    bpm, later = _tempo(st, ppq)
    num, den = (st["sig"][0], st["sig"][1]) if st["sig"] else (4, 4)
    not_carried = []
    if st["sig_later"]:
        not_carried.append(f"{st['sig_later']} later time signature change(s): the first one is used")
    if st["sysex"]:
        not_carried.append(f"{st['sysex']} system exclusive message(s): not carried")
    if st["smpte"]:
        not_carried.append(f"{st['smpte']} SMPTE offset event(s): not carried")
    not_carried.append("meta events other than the track name, tempo and time signature (text, key signature, "
                       "markers) and the instrument: a MIDI file has no sounds; load an instrument on each track")
    return dict(name=path.stem, source=path, daw=".mid file", rate=None, bpm=bpm, tempo=later, num=num, den=den,
                markers=[], tracks=out, not_carried=not_carried, warnings=[], roots=[], tempo_assumed=not st["tempo"])
