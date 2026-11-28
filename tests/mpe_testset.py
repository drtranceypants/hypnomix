"""A synthetic MPE test set with exact expected values (no recording, no controller: every byte is made here).

Lower zone: manager channel 1, member channels from 2 up, member bend range 48 semitones. Five notes on four member
channels overlap, each with its own pitch bend, slide (CC 74) and channel pressure, so a stage that merges channels,
drops a kind of value or glides between points gives numbers that differ from `expected()`.

    clean()        the set-up messages (MPE configuration, bend ranges), then the notes: nothing wrong
    wrong_bend()   the same playing sent with a 12-semitone range: the octave glide sits at the very top (16383)
    merged()       every event squashed onto channel 1, as a stage that forces one channel leaves it
    no_manager()   no set-up messages and every channel one lower: notes with their own bend on channel 1
    control()      not MPE: one channel, a mod wheel, the sustain pedal and one bend for the whole channel

Each returns [(tick, bytes)] in file order; `smf()` makes the file, `write_all(folder)` writes the five files.
Channels are 0-based here, as in the bytes: channel 1 is 0. Ticks are at PPQ per quarter note.
"""
from pathlib import Path

PPQ = 480
RANGE = 48                      # member bend range, semitones
GLOBAL_RANGE = 2
MEMBERS = 15
CENTRE = 8192
SETUP_AT = 120                  # the set-up messages: after tick 0, well before the first note
END = 5280                      # the clip's length in ticks (11 beats)


def bend14(semitones, rng=RANGE):
    """Semitones -> the 14-bit pitch bend value for a bend range (8192 is no bend)."""
    return max(0, min(16383, int(round(CENTRE + semitones / rng * CENTRE))))


def semitones(value, rng=RANGE):
    return (value - CENTRE) / CENTRE * rng


def _glide(t0, t1, st0, st1, steps):
    return [(t0 + (t1 - t0) * k // steps, st0 + (st1 - st0) * k / steps) for k in range(1, steps + 1)]


# channel (0-based), key, velocity, on, off, then points [(tick, value)] that hold until the next one. The first
# point of each kind is the note's initial value, sent just before its note-on at the same tick. Bend is in semitones.
NOTES = (
    dict(ch=1, key=60, vel=100, on=960, off=2880,
         bend=[(960, 0.0), (1440, 1.0)], pressure=[(960, 0), (1200, 40), (1680, 90)], slide=[(960, 64), (1920, 100)]),
    dict(ch=2, key=64, vel=90, on=1440, off=3360,
         bend=[(1440, 0.0), (1920, -2.0)], pressure=[(1440, 0), (1500, 60)], slide=[(1440, 64), (2000, 20)]),
    dict(ch=3, key=67, vel=80, on=1920, off=3840,
         bend=[(1920, 0.0)] + _glide(2400, 3360, 0.0, 12.0, 8), pressure=[(1920, 0), (2000, 30)], slide=[(1920, 64)]),
    dict(ch=4, key=72, vel=70, on=2400, off=4320,
         bend=[(2400, 0.0)], pressure=[(2400, 0), (2880, 64), (3360, 127)], slide=[(2400, 64), (2640, 0)]),
    # the second note on channel 2: it starts already bent half a semitone down, after the first one was set back
    dict(ch=1, key=62, vel=110, on=3360, off=4800,
         bend=[(3360, -0.5)], pressure=[(3360, 0), (3600, 50)], slide=[(3360, 64)]),
)


def _b(ch, v):
    return bytes((0xE0 | ch, v & 0x7F, v >> 7))


def _cc(ch, num, val):
    return bytes((0xB0 | ch, num, val))


def setup(members=MEMBERS, member_range=RANGE, global_range=GLOBAL_RANGE, at=SETUP_AT):
    """The MPE configuration message (RPN 6) on channel 1, then RPN 0 (bend range) on it and on every member."""
    ev = [(at, _cc(0, 101, 0)), (at, _cc(0, 100, 6)), (at, _cc(0, 6, members))]
    for ch, rng in [(0, global_range)] + [(c, member_range) for c in range(1, 1 + members)]:
        ev += [(at, _cc(ch, 101, 0)), (at, _cc(ch, 100, 0)), (at, _cc(ch, 6, rng)), (at, _cc(ch, 38, 0))]
    return ev


def _note_events(n, rng=RANGE, shift=0, squash=None):
    ch = squash if squash is not None else n["ch"] + shift
    ev = []
    first = {k: n[k][0] for k in ("bend", "slide", "pressure")}
    ev += [(n["on"], _b(ch, bend14(first["bend"][1], rng))), (n["on"], _cc(ch, 74, first["slide"][1])),
           (n["on"], bytes((0xD0 | ch, first["pressure"][1]))), (n["on"], bytes((0x90 | ch, n["key"], n["vel"])))]
    for t, st in n["bend"][1:]:
        ev.append((t, _b(ch, bend14(st, rng))))
    for t, v in n["slide"][1:]:
        ev.append((t, _cc(ch, 74, v)))
    for t, v in n["pressure"][1:]:
        ev.append((t, bytes((0xD0 | ch, v))))
    # the note-off, then everything back to neutral (bend centre, pressure 0, slide 64)
    ev += [(n["off"], bytes((0x80 | ch, n["key"], 64))), (n["off"] + 1, _b(ch, CENTRE)),
           (n["off"] + 1, bytes((0xD0 | ch, 0))), (n["off"] + 1, _cc(ch, 74, 64))]
    return ev


def _ordered(ev):
    """By tick; events at one tick keep the order they were made in (initial values before their note-on)."""
    return [e for _, e in sorted(enumerate(ev), key=lambda x: (x[1][0], x[0]))]


def clean():
    return _ordered(setup() + [e for n in NOTES for e in _note_events(n)])


def wrong_bend():
    """Played on a controller set to 12 semitones (and the file says so): the octave glide ends pinned at 16383."""
    return _ordered(setup(member_range=12) + [e for n in NOTES for e in _note_events(n, rng=12)])


def merged():
    return _ordered([e for n in NOTES for e in _note_events(n, squash=0)])


def no_manager():
    return _ordered([e for n in NOTES for e in _note_events(n, shift=-1)])


def control():
    ev = [(SETUP_AT, _b(0, CENTRE)), (SETUP_AT, _cc(0, 1, 0))]
    for n in NOTES:
        ev += [(n["on"], bytes((0x90, n["key"], n["vel"]))), (n["off"], bytes((0x80, n["key"], 64)))]
    ev += [(1920, _cc(0, 1, 60)), (2400, _cc(0, 64, 127)), (2880, _b(0, bend14(1.0, 2))), (3360, _b(0, CENTRE)),
           (3840, _cc(0, 64, 0)), (4320, _cc(0, 1, 0))]
    return _ordered(ev)


SETS = {"mpe-clean": clean, "mpe-wrong-bend": wrong_bend, "mpe-merged": merged, "mpe-no-manager": no_manager,
        "control-plain": control}


def _vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.insert(0, 0x80 | (n & 0x7F))
        n >>= 7
    return bytes(out)


def smf(events, ppq=PPQ, end=END):
    """[(tick, bytes)] in file order -> a format-0 standard MIDI file that ends at `end`."""
    body, last = b"", 0
    for t, msg in events:
        body += _vlq(t - last) + msg
        last = t
    body += _vlq(max(0, end - last)) + b"\xff\x2f\x00"
    return b"MThd" + (6).to_bytes(4, "big") + (0).to_bytes(2, "big") + (1).to_bytes(2, "big") + \
        ppq.to_bytes(2, "big") + b"MTrk" + len(body).to_bytes(4, "big") + body


def write_all(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    for name, make in SETS.items():
        out[name] = folder / f"{name}.mid"
        out[name].write_bytes(smf(make()))
    return out


# ---------------------------------------------------------------- what is expected
def _at(points, tick):
    v = None
    for t, x in points:
        if t <= tick:
            v = x
    return v


def expected(tick, rng=RANGE):
    """The notes sounding at `tick` in the clean set -> [dict(ch, key, vel, bend (14-bit), semitones, pressure,
    slide)], each value the last one set at or before that tick (values hold; nothing glides between points)."""
    out = []
    for n in NOTES:
        if n["on"] <= tick < n["off"]:
            st = _at(n["bend"], tick)
            out.append(dict(ch=n["ch"], key=n["key"], vel=n["vel"], bend=bend14(st, rng), semitones=st,
                            pressure=_at(n["pressure"], tick), slide=_at(n["slide"], tick)))
    return out


PROBES = (1000, 1500, 1950, 2500, 2900, 3000, 3400, 3700, 4000, 4500)   # ticks where the tests compare numbers


def state_at(events, tick):
    """What a list of (tick, bytes) leaves at `tick`: the notes on, as (channel, key, velocity) -> the channel's
    bend, pressure and slide. The same reading as `expected`, from bytes, so any stage's output can be compared."""
    bend, pres, slide, on = {}, {}, {}, {}
    for t, m in events:
        if t > tick:
            break
        hi, ch = m[0] & 0xF0, m[0] & 0x0F
        if hi == 0x90 and m[2]:
            on[(ch, m[1])] = m[2]
        elif hi == 0x80 or hi == 0x90:
            on.pop((ch, m[1]), None)
        elif hi == 0xE0:
            bend[ch] = m[1] | (m[2] << 7)
        elif hi == 0xD0:
            pres[ch] = m[1]
        elif hi == 0xB0 and m[1] == 74:
            slide[ch] = m[2]
    return sorted((dict(ch=ch, key=key, vel=vel, bend=bend.get(ch), pressure=pres.get(ch), slide=slide.get(ch))
                   for (ch, key), vel in on.items()), key=lambda d: (d["ch"], d["key"]))


def events_of(path_or_bytes):
    """A .mid file -> [(tick, bytes)] for its channel messages, through HypnoMix's own strict reader."""
    from hypnomix.project import mpe as MP
    out = []
    for t, k, ch, a, v in MP.read_smf(path_or_bytes).events:
        if k in ("tempo", "sysex"):
            continue
        st = {"off": 0x80, "on": 0x90, "poly": 0xA0, "cc": 0xB0, "program": 0xC0, "pressure": 0xD0, "bend": 0xE0}[k] | ch
        out.append((t, bytes((st, a & 0x7F, a >> 7)) if k == "bend" else bytes((st, a)) if k in ("program", "pressure")
                    else bytes((st, a, v if k != "off" else 64))))
    return out
