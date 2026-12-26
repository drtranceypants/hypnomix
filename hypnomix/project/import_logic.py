"""Read a .logicx project (a package; a .band too) into the import model (hypnomix.project.importer).

The package keeps the project in Alternatives/NNN/ProjectData, a binary file its maker does not document. This reader
decodes the parts below, worked out on real packages saved by version 10.7 and compared with the window image each
package stores of itself (fader readouts, mutes, plug-in names, region places; the program itself was not run), with
community notes on the format as a guide (no code taken). It only reads.

  file      a 24-byte header, then records: tag (4 bytes, reversed), version, class, group (u16 @0x0a), index
            (u32 @0x0e), payload length (u64 @0x1c); the payload follows the 36-byte record header
  tempo     EvSq class 3: 32-byte events, position (u32 @4, ticks + 38400), tempo (u32 @0x10, BPM x 10000)
  meter     EvSq class 1: denominator exponent @0x0b, numerator @0x0c
  tracks    the arrangement's MSeq is followed by its Trak rows (in order); a row's channel is u32 @8, the Envi
            (environment object) of that group: its name (u16 + text @0x9e) is the track name, the byte after the
            name is the audio channel number, which picks the mixer strip (AuCO, group 0x24, index channel - 1)
  mixer     AuCO: fader u32 @0x74 / 2^24 on Logic's 0..127 scale, dB = 40 log10(v / 90) (90 = 0 dB, 127 = +6 dB);
            pan byte @0x59 (0..127, 64 = centre); muted = bit 0 of @0x5a, soloed = bit 0 of @0x58 (bit 1 of @0x5a is
            "muted because another track is soloed", so neither byte may be tested whole)
  plug-ins  AuCU records of a strip (header index) starting ?? 01 00 00 01 00: name, insert position (u16 @6); a
            third-party AU insert's record then holds, from @172, the XML class-info property list the AU saves of
            itself (keys type, subtype, manufacturer as four-character codes, data, name, version: an .aupreset's
            contents), which is its state; stock plug-ins have none there
  audio     AuFl (group g): file name (UTF-16, u16 count @8, text @0x0a); AuRg (group g, index i): start in the file
            (u64 @6) and length (u64 @0x16) in samples, name (u16 + text @0x4a)
  placement the arrangement EvSq: 80-byte events of type 0x24 (audio): position (u32 @4 ticks + u16 @2 / 65536,
            from 34560), track row (u8 @0x14, from 1, counting every Trak row of the arrangement: in the packages
            checked, rows of other kinds only came after the audio rows, so this was not told apart from counting
            audio rows only; a package with another row first gets a warning), region index (u32 @0x28), file
            group (u32 @0x2c);
            looped length (u32 @0x1c, ticks from the position; 0x3fffffff = not looped);
            region gain (signed byte @0x34, dB), fade-out (u16 @0x48, ms) and fade-in (u16 @0x4c, ms);
            type 0x20 (a MIDI region or folder): the MSeq / EvSq group it plays (u32 @0x20)
  MIDI      notes in that EvSq: events of type 0x90, position (u32 @4, ticks + 38400, from the region's start),
            velocity @0x0b, key @0x0c, length (u32 @0x1c); 960 ticks per quarter note. The sequence is a run of
            16-byte lines (79 user projects, Logic 10.x, 2018-2024: every payload a multiple of 16). A line whose
            byte 7 has its top bit set (0x89, 0xa3, 0xa4, ...) belongs to the event before it; any other line starts
            an event, its kind in byte 0 with the MIDI channel in the low nibble (0x9n notes, 0xan poly pressure,
            0xbn controllers, 0xen pitch bend, 0x5n, ...). A note line (0x9n, every channel) is ALWAYS followed by
            an 0x89 line holding its length at +0x0c (250,701 of 250,701 note lines in those projects), so the
            reader steps line by line, reads each note with its 0x89 line, and passes over every other kind
            without needing its size. A note line without its 0x89 line is not read, and counted

The record walk (header, records, end) also read, without an error, the templates and demo projects that come with
the program, saved by versions 10.0.5 to 11.0.0: structure only, no value in them was compared with anything.

Where a value not read yet is kept (markers, automation, aux sends, plug-in settings) is found the A/B
way: save a small package, change only that one thing, save it again, and list what differs with
`python tools/logicx_abdiff.py A.logicx B.logicx` (ab_diff below). An offset goes into this docstring only with the
version that saved the two packages; region gain, the two fades, solo and output routing were found this way (below).

Output routing (@0x5c and @0x5e of AuCO, u16 each: the bus id this strip's output feeds, and the bus id arriving on
it; 0xffff = nothing assigned, and 0 = the main output, which is INFERRED, not read from a figure) was measured on the
sumstack-A / sumstack-B pair (version 13.0). B differs from A by one change: one of two audio tracks folded into a
summing stack. The child's @0x5c went 0 -> 1 and the parent aux's @0x5e went 0xffff -> 1, the same id at both ends, so
a child is matched to its parent by that number. Stacking and routing changed together in that pair, so a second,
control pair settles it: routeout-A/-B (version 13.0) differ by one change, Audio 2's output slot set to Bus 1, with no
stack and NO new track row, and the same two ids move. So the field is the output destination and has nothing to do
with stacks; a stack is a strip plus a row (its own Envi and Trak records), not a kind of routing. In that pair the
aux Logic made has an Envi object but no Trak row, so there is no row to become a bus and the track is left feeding
the master with a warning -- the refusal path, on a real package. Which strip is a bus is
NOT read, because nothing found yet tells an aux from an audio strip -- @0x56 is set on two plain audio tracks and
clear on one aux of the 2021 project, and every Envi object is cls 0x14 -- and @0x5e is the physical input number on
an audio strip, so the ids alone would route a track that records from input 7 into a track whose output feeds bus 7.
A row is taken as a destination only when it holds no regions of its own AND is the one row whose @0x5e matches;
anything else feeds the master and is reported. On the 2021 project the rule picked out both summing stacks and all
nine of their children, matching the indented row order, with no stray match.

Region gain, the two fades and solo come from the offsets above, each measured on an A/B pair of real packages
(version 13.0) against the figure the program itself showed: gain 0 -> 6 dB, fade-out 0 -> 1000 ms, fade-in 0 -> 500 ms,
and the S button on one track of a pair. That the gain byte is SIGNED was settled on a real 2021 project of 281
placements, whose gain bytes fall only in 0..9 and 243..255 (-13..-1 dB) with nothing between. A loop's fade-in goes
on its first pass and its fade-out on its last. Negative gain was not read back from a figure Logic showed.

A MIDI sequence's own layout is the biggest hole left. To decode it, save a package with ONE MIDI region of two
notes a bar apart, save another with three, and diff them (tools/logicx_abdiff.py): the stride between the note
events is the event size, and what sits between them is the kind the walk stops at. Until then a region whose
sequence holds such a kind comes in short, and says so.

Not carried yet (the report says so): Flex Time and Flex Pitch, take folders other than the
active comp, sends and bus routing, markers, automation, software instruments and the settings of Logic's own
plug-ins (an engine plug-in stands in for one of Logic's effects, switched off and at its defaults; the rest are
listed by name). A plug-in's name, its maker and whether it is one of Logic's own are read from fixed fields of its
record (0x78, 0x84, 0x88), which hold in every version checked. A third-party AU insert that is installed on this
computer is carried as that AU with its saved state, written switched on (whether it was switched off is not read);
one not installed is listed with its codes. Packages saved by other versions may differ: the record walk
and the header are checked, and the report warns when the package was saved by a version this was not checked on.
"""
import math
import plistlib
import re
import struct
from xml.parsers.expat import ExpatError
from pathlib import Path

from hypnomix.core import netpath

PPQ = 960
REGION_ORIGIN = 34560            # 9 bars of 4/4 at 960 PPQ: placement positions count from here
TEMPO_ORIGIN = 38400             # tempo, meter and note positions count from here
MAGIC = b"#G\xc0\xab"
MAX_BYTES = 512 * 1024 * 1024
SEARCH_LIMIT = 20000
NO_LOOP = 0x3FFFFFFF            # a placement's loop length when the region does not loop
GAIN_AT = 0x34                  # a placement's region gain: one signed byte of dB
FADE_OUT_AT, FADE_IN_AT = 0x48, 0x4c    # a placement's fades: u16 milliseconds each
MUTED, SOLOED = 0x01, 0x01
OUT_AT, SRC_AT = 0x5c, 0x5e
SEND_RE = re.compile(rb"\x01(.)\x00\x00(.)\x00\x00\x00(....)\x40", re.S)   # one aux send in an AuCU record     # AuCO: the bus id a strip's output feeds, and the bus id arriving on it (u16 each)
NO_ROUTE, MAIN_OUT = 0xffff, 0  # at either offset: nothing assigned, and the project's main output      # AuCO: bit 0 of @0x5a is muted, bit 0 of @0x58 is soloed
MAX_PASSES = 256                # passes of one looped region; more are not placed (the report says so)
MIN_PASS = 0.05                 # a looped region shorter than this (s) is placed once, not unrolled
CHECKED_VERSIONS = ("10.7",)    # LastSavedFrom versions this reader was checked on
# what plistlib raises on a damaged property list: a binary one (InvalidFileException, a ValueError), a cut-short or
# broken XML one (ExpatError, which is not a ValueError), a nesting too deep to read (RecursionError)
PLIST_ERRORS = (OSError, plistlib.InvalidFileException, ValueError, ExpatError, RecursionError)


class Record:
    __slots__ = ("tag", "cls", "group", "index", "sub", "data", "pos")

    def __init__(self, tag, cls, group, index, sub, data, pos):
        self.tag, self.cls, self.group, self.index, self.sub, self.data, self.pos = tag, cls, group, index, sub, data, pos


def records(buf):
    if len(buf) < 0x18 or buf[:4] != MAGIC:
        raise SystemExit("not a .logicx ProjectData file (its header is not the one these files start with)")
    out, pos = [], 0x18
    while pos + 36 <= len(buf):
        tag = buf[pos:pos + 4][::-1].decode("latin1")
        cls = struct.unpack_from("<H", buf, pos + 6)[0]
        group = struct.unpack_from("<H", buf, pos + 0x0a)[0]
        index = struct.unpack_from("<I", buf, pos + 0x0e)[0]
        sub = struct.unpack_from("<I", buf, pos + 0x12)[0]
        n = struct.unpack_from("<Q", buf, pos + 0x1c)[0]
        if n > len(buf) - pos - 36:
            raise SystemExit(f"the project data is damaged or saved by a version this reader does not know "
                             f"(a record at byte {pos} runs past the end)")
        out.append(Record(tag, cls, group, index, sub, buf[pos + 36:pos + 36 + n], pos))
        pos += 36 + n
    if pos != len(buf):
        raise SystemExit("the project data does not end where its records say (saved by a version this reader does not know)")
    return out


def _i8(b, o, d=0):
    return struct.unpack_from("<b", b, o)[0] if len(b) > o else d


def _u16(b, o, d=0):
    return struct.unpack_from("<H", b, o)[0] if len(b) >= o + 2 else d


def _u32(b, o, d=0):
    return struct.unpack_from("<I", b, o)[0] if len(b) >= o + 4 else d


def _u64(b, o, d=0):
    return struct.unpack_from("<Q", b, o)[0] if len(b) >= o + 8 else d


def _text(b, o, n):
    return b[o:o + n].split(b"\0")[0].decode("utf-8", "replace")


def walk(data, size_of):
    """The events of an EvSq payload: ([(offset, type)], where the walk stopped).

    The second value is the offset of an event whose kind has no known size -- the walk cannot step over it, so
    everything after it is unread -- or None when the walk reached the sequence's end marker or its last byte."""
    out, o = [], 0
    while o + 4 <= len(data):
        t = data[o]
        if t == 0xF1:
            return out, None
        size = size_of(t, data, o)
        if not size:
            return out, o
        out.append((o, t))
        o += size
    return out, None


def events(data, size_of):
    """The events of an EvSq payload, up to the 0xF1 end marker: [(offset, type)]."""
    return walk(data, size_of)[0]


def _evsize(t, data, o):
    return {0x24: 80, 0x20: 80, 0x60: 32, 0x30: 48, 0x12: 48, 0x11: 16, 0x10: 16, 0x90: 32}.get(t)


def fader_gain(v):
    """Logic's fader position (0..127, 90 = 0 dB) -> linear gain: dB = 40 log10(v / 90)."""
    return 0.0 if v <= 0 else (v / 90.0) ** 2


def pick_alternative(bundle):
    alts = sorted((p for p in (bundle / "Alternatives").glob("*") if (p / "ProjectData").is_file()), key=lambda p: p.name)
    if not alts:
        raise SystemExit(f"{bundle.name}: no project data inside (Alternatives/*/ProjectData)")
    try:
        info = plistlib.loads((bundle / "Resources" / "ProjectInformation.plist").read_bytes())
        if isinstance(info, dict):
            active = info.get("ActiveVariant")
            if isinstance(active, int) and not isinstance(active, bool):
                want = bundle / "Alternatives" / f"{active:03d}"
                if (want / "ProjectData").is_file():
                    return want
    except PLIST_ERRORS:
        pass
    return alts[0]


class Reader:
    def __init__(self, bundle, project_data=None, meta_path=None):
        self.bundle = bundle
        if project_data is not None:
            data = Path(project_data)
            self.alt = data.parent
        else:
            self.alt = pick_alternative(bundle)
            data = self.alt / "ProjectData"
        if data.stat().st_size > MAX_BYTES:
            raise SystemExit(f"{bundle.name}: the project data is too big to read")
        self.recs = records(data.read_bytes())
        self.meta = {}
        meta_cands = [Path(meta_path)] if meta_path is not None else [self.alt / "MetaData.plist", bundle / "MetaData.plist"]
        for mp in meta_cands:
            try:
                meta = plistlib.loads(mp.read_bytes())
                if isinstance(meta, dict):
                    self.meta = meta
                    break
            except PLIST_ERRORS:
                continue
        self.not_carried, self.warn = [], []
        self.cut_seqs = 0                 # MIDI sequences holding a note line with no length line after it
        self._index = None

    def _extra_media_dirs(self):
        return ()

    def _carry_plugin(self, x):
        return carry_au(x)

    def _prepare_audio(self, p):
        return p

    # ---- files
    def locate(self, name):
        if Path(name).is_absolute() or ".." in Path(name).parts:     # never touched here: the importer decides
            return Path(name) if Path(name).is_absolute() else None
        for d in (self.bundle / "Media" / "Audio Files", self.bundle / "Audio Files", self.bundle.parent / "Audio Files",
                  self.bundle / "Media", *self._extra_media_dirs(), self.bundle.parent):
            p = d / name
            if p.is_file():
                return p
        if self._index is None:
            self._index, n = {}, 0
            for p in self.bundle.rglob("*"):
                n += 1
                if n > SEARCH_LIMIT:
                    break
                if p.is_file():
                    self._index.setdefault(p.name.lower(), p)
        return self._index.get(name.lower())

    def files(self):
        out = {}
        for r in self.recs:
            if r.tag != "AuFl":
                continue
            n = _u16(r.data, 8)
            name = r.data[0x0a:0x0a + 2 * n].decode("utf-16-le", "replace")
            out[r.group] = (name, self.locate(name) if name else None)
        return out

    def regions(self):
        out = {}
        for r in self.recs:
            if r.tag != "AuRg":
                continue
            n = _u16(r.data, 0x4a)
            out[(r.group, r.index)] = dict(start=_u64(r.data, 6), length=_u64(r.data, 0x16),
                                           name=_text(r.data, 0x4c, n))
        return out

    # ---- mixer
    def strips(self):
        out = {}
        for r in self.recs:
            if r.tag == "AuCO" and r.group == 0x24 and len(r.data) >= 0x78:
                # Both flag bytes are read bit by bit, not as "any bit set". Soloing one track writes 0x02 into
                # @0x5a on every OTHER strip (muted because something else is soloed) and 0x01 into @0x58 on the
                # soloed one, so a whole byte test here would import every unsoloed track muted. 0x02 at @0x58
                # appears with no solo anywhere, so that byte is not a plain solo flag either. Measured on the
                # solo-A / solo-B pair (version 13.0) and against the three muted tracks of a real 10.6.2 project.
                out[r.index] = dict(name=_text(r.data, 0x3d, 15), fader=_u32(r.data, 0x74) / 2 ** 24,
                                    pan=r.data[0x59], mute=bool(r.data[0x5a] & MUTED),
                                    solo=bool(r.data[0x58] & SOLOED),
                                    out=_u16(r.data, OUT_AT), src=_u16(r.data, SRC_AT))
        return out

    def sends(self):
        """Mixer strip -> [(slot byte, level in dB)] for its aux sends, loudest first.

        A send is a 13-byte run in an `AuCU` record of the source strip: `01 <level> 00 00 <slot> 00 00 00
        <word> 40`. The level is encoded EXACTLY like a fader: the word is 8.24 fixed point, so
        `word / 2**24` is a fader position and `fader_gain` turns it into a level. Measured against the
        figures Logic itself displayed, on the sendlevel-A/B/C and twosend-B fixtures (version 13.0):
        -95.0, -12.0, -6.0 and -24.0 all read back within 0.01 dB. A zero word is -inf (silence), which is
        what an untouched new send holds -- NOT 0 dB; -95.0 is a knob that was moved, not the default.

        `<level>` is the integer part of the same word, so `level == word >> 24` by construction. That is
        used here as a validity gate, because the 13-byte run on its own is short and generic: a record
        that fails it is not a send and is skipped. The gate also says the run is NOT 13.0-only -- it holds
        on 19 of 19 hits in a real 2021 project saved by a much older version, which a chance match
        would not do.

        What is NOT read: which bus the send feeds. `<slot>` is the only candidate and it does not survive
        a second project -- in the fixtures it is the destination's bus id plus one, but in that older
        project the slots are 20, 21 and 22 while the five auxes carry bus ids 9, 10, 11, 12 and 22. The
        `AuCO` tail (`length == base + 4 * @0x1a` words) holds no bus id in either. So sends are reported
        and not carried: a level put on the wrong bus is silently worse than no send at all."""
        out = {}
        for r in self.recs:
            if r.tag != "AuCU":
                continue
            for m in SEND_RE.finditer(r.data):
                level, slot, word = m.group(1)[0], m.group(2)[0], _u32(m.group(3), 0)
                if level != word >> 24:
                    continue
                # A zero word is a send pulled all the way down: silence, NOT 0 dB. Logic shows -inf for an
                # untouched new send (measured on the busfive-B fixture, whose knob was never moved), so a
                # zero here must not come back as unity -- that would report a silent send as full level.
                db = -math.inf if word == 0 else round(40 * math.log10((word / 2 ** 24) / 90.0), 1)
                out.setdefault(r.index, []).append((slot, db))
        return {i: sorted(v, key=lambda x: -x[1]) for i, v in out.items()}   # loudest first

    def plugins(self):
        """Strip index -> its insert plug-ins, in insert order, each dict(name, vendor, kind, stock, preset, params,
        bypassed) and, for a third-party AU, au=codes and state=its class-info plist bytes. `params` is what the
        plug-in's controls were set to (None when the record does not vouch for itself; see `plugin_params`). A plug-in record of a strip (AuCU, the strip's
        index in the header) starts with ?? 01 00 00 01 00 and holds its insert position (u16 @6); records starting
        otherwise are the strip's own settings (Smart Controls, the channel strip patch)."""
        out = {}
        for r in self.recs:
            d = r.data
            if r.tag != "AuCU" or r.group != 0x24 or len(d) < 16 or d[1:6] != b"\x01\x00\x00\x01\x00":
                continue
            au = au_class_info(d)
            ident = plugin_identity(d)
            name = ident["name"]
            if not name:                                      # the field could not be read: the old guess by text
                words = [w.decode("latin1") for w in re.findall(rb"[\x20-\x7e]{3,}", d[:600])]
                words = [w for w in words
                         if not re.search(r"\.(aupreset|pst|patch|cst)$|^#|^GAME|^Untitled|^bplist", w)]
                name = words[0].strip() if words else ""
                if name:
                    self.guessed_names = True
            if not name:
                continue
            x = dict(name=name, vendor=ident["vendor"], kind=ident["kind"], stock=ident["stock"],
                     preset=ident["preset"], params=plugin_params(d, name),
                     bypassed=len(d) > BYPASS_AT and d[BYPASS_AT] == 1)
            if au is not None:
                x.update(au=au[0], state=au[1])
            out.setdefault(r.index, {})[_u16(d, 6)] = x
        return {k: [v[s] for s in sorted(v)] for k, v in out.items()}

    def channels(self):
        """Envi group -> (name, mixer strip number or 0): the strip is that number minus one.

        The number is a u16, not a byte. Read as a byte it is right for every ordinary track (a project has fewer than
        256 audio strips) but WRONG for the master and the main output, whose numbers run past 255: Master is 269 in
        the version 13.0 fixtures and 322 in a real 2021 project, so the low byte alone (13 and 66) landed on whatever
        bus happened to sit at that index and the master row reported a bus's fader, pan and mute. Settled on the
        masterfader and stereoout pairs, where typing -6 dB into one strip moves only the record at number-1."""
        out = {}
        for r in self.recs:
            if r.tag != "Envi" or len(r.data) < 0xa2:
                continue
            n = _u16(r.data, 0x9e)
            name = _text(r.data, 0xa0, n)
            after = 0xa0 + n + (n & 1)
            ch = _u16(r.data, after) if after + 1 < len(r.data) else 0
            out[r.group] = (name, ch)
        return out

    # ---- time
    def tempo(self):
        pts = []
        for r in self.recs:
            if r.tag == "EvSq" and r.cls == 3:
                for o, t in events(r.data, _evsize):
                    if t == 0x60:
                        tick = _u32(r.data, o + 4) - TEMPO_ORIGIN
                        bpm = _u32(r.data, o + 0x10) / 10000.0
                        if 5 <= bpm <= 999:
                            pts.append((max(0, tick) / PPQ, bpm))
                break
        if not pts:
            bpm = 120.0
            raw_bpm = self.meta.get("BeatsPerMinute") if isinstance(self.meta, dict) else None
            if raw_bpm is not None and not isinstance(raw_bpm, bool):
                try:
                    cand = float(raw_bpm)
                    if math.isfinite(cand) and 10.0 <= cand <= 999.0:
                        bpm = cand
                except (TypeError, ValueError, OverflowError):
                    pass
            pts = [(0.0, bpm)]
        return sorted(pts)

    def meter(self):
        for r in self.recs:
            if r.tag == "EvSq" and r.cls == 1 and len(r.data) > 0x0c:
                exp, num = r.data[0x0b], r.data[0x0c]
                if 0 <= exp <= 6 and 1 <= num <= 64:
                    return num, 2 ** exp
        meta = self.meta if isinstance(self.meta, dict) else {}
        try:
            num = int(meta.get("SongSignatureNumerator") or 4)
        except (TypeError, ValueError, OverflowError):
            num = 4
        try:
            den = int(meta.get("SongSignatureDenominator") or 4)
        except (TypeError, ValueError, OverflowError):
            den = 4
        return (num if 1 <= num <= 64 else 4), (den if den in (1, 2, 4, 8, 16, 32, 64) else 4)

    def automation(self, chans, tempo, all_ev):
        """Decode Logic Track Automation Root Folder (`0x50` events) -> {envi_ch: dict(volume=..., pan=..., mute=...)}.

        CC 7 = volume (8.24 fixed point fader position), CC 10 = pan (0..127, 64 center), CC 9 = mute.
        Dense automation curves (e.g. 6,000+ drawn fade points) are simplified while keeping every >= 0.004 gain step
        and inflection so session XML stays fast and exact."""
        auto_grp, auto_rows, in_auto = None, [], False
        for r in self.recs:
            if r.tag == "MSeq":
                in_auto = False
                if r.cls == 0x17:
                    words = re.findall(rb"[\x20-\x7e]{3,}", r.data[:120])
                    if words and words[0].decode("latin1").startswith("Track Automation Root Folder"):
                        auto_grp, in_auto = r.group, True
            elif r.tag == "Trak" and in_auto and len(r.data) >= 12:
                auto_rows.append((r.data[0], _u32(r.data, 8)))
        if auto_grp is None or auto_grp not in all_ev or not auto_rows:
            return {}
        root_ev = all_ev[auto_grp]

        def _simplify(pts, tol=0.004):
            if len(pts) <= 2:
                return pts
            out = [pts[0]]
            for i in range(1, len(pts) - 1):
                t, v = pts[i]
                pt, pv = out[-1]
                nt, nv = pts[i + 1]
                if abs(v - pv) >= tol or (v - pv) * (nv - v) < 0 or (abs(v - pv) > 1e-6 and abs(nv - v) < 1e-6):
                    out.append((t, v))
            out.append(pts[-1])
            return out

        out = {}
        d = root_ev.data
        for o, t in events(d, _evsize):
            row = d[o + 0x14]
            if not (1 <= row <= len(auto_rows)):
                continue
            gid = _u32(d, o + 0x20)
            child = all_ev.get(gid)
            if child is None or len(child.data) <= 16:
                continue
            ch = auto_rows[row - 1][1]
            cd = child.data
            vol, pan, mute = [], [], []
            for co in range(0, len(cd) - 15, 16):
                if cd[co] != 0x50:
                    continue
                tick = _u32(cd, co + 4) - REGION_ORIGIN
                sec = tempo.seconds(max(0.0, tick) / PPQ)
                val = _u32(cd, co + 8) / 2 ** 24
                cc = cd[co + 12]
                if cc == 7:
                    vol.append((sec, fader_gain(val)))
                elif cc == 10:
                    pan.append((sec, max(-1.0, min(1.0, (val - 64.0) / 63.0))))
                elif cc == 9:
                    mute.append((sec, val >= 0.5))
            lane = {}
            if len(vol) >= 2 and (max(v for _, v in vol) - min(v for _, v in vol)) > 1e-4:
                lane["volume"] = _simplify(sorted(vol, key=lambda x: x[0]))
            if len(pan) >= 2 and (max(v for _, v in pan) - min(v for _, v in pan)) > 1e-3:
                lane["pan"] = _simplify(sorted(pan, key=lambda x: x[0]), tol=0.01)
            if len(mute) >= 2 and len({v for _, v in mute}) > 1:
                lane["mute"] = sorted(mute, key=lambda x: x[0])
            if lane:
                out[ch] = lane
        return out

    # ---- the arrangement
    def arrangement(self):
        """(the arrangement's MSeq group, [Trak channel groups in order]). The arrangement is the class-0x17 MSeq whose
        EvSq holds audio or region placements and whose name is not one of Logic's own housekeeping sequences."""
        skip = ("TRASH", "Track Automation Root Folder", "Track Alternatives", "*Automation")
        seqs, cur = [], None
        for r in self.recs:
            if r.tag == "MSeq":
                cur = None
                if r.cls == 0x17:
                    words = re.findall(rb"[\x20-\x7e]{3,}", r.data)
                    name = words[0].decode("latin1") if words else ""
                    if not any(name.startswith(s) for s in skip):
                        cur = dict(group=r.group, name=name, rows=[])
                        seqs.append(cur)
            elif r.tag == "Trak" and cur is not None and len(r.data) >= 12:
                cur["rows"].append((r.data[0], _u32(r.data, 8)))
        ev = {r.group: r for r in self.recs if r.tag == "EvSq" and r.cls == 0x17}
        for s in seqs:
            e = ev.get(s["group"])
            if e is not None and any(t in (0x24, 0x20) for _, t in events(e.data, _evsize)) and s["rows"]:
                return s, e, ev
        for s in seqs:
            if s["rows"]:
                return s, ev.get(s["group"]), ev
        raise SystemExit("could not find the project's arrangement in the project data")

    def read(self):
        bundle = self.bundle
        files, regs, strips, plugs, chans = self.files(), self.regions(), self.strips(), self.plugins(), self.channels()
        tpts = self.tempo()
        num, den = self.meter()
        raw_sr = self.meta.get("SampleRate") if isinstance(self.meta, dict) else None
        rate = 48000
        if raw_sr is not None and not isinstance(raw_sr, bool):
            try:
                sr_f = float(raw_sr)
                if math.isfinite(sr_f):
                    sr_i = int(round(sr_f))
                    if 8000 <= sr_i <= 384000:
                        rate = sr_i
            except (TypeError, ValueError, OverflowError):
                pass
        seq, evsq, all_ev = self.arrangement()
        from hypnomix.project import als2ardour as A
        from hypnomix.project import importer
        pts = importer.tempo_points(tpts[0][1], tpts)          # Logic's tempo events are steps, as the writer writes them
        tempo = A.Tempo(tpts[0][1], pts)

        rows = [(kind, ch) for kind, ch in seq["rows"] if kind == 1]
        from hypnomix.project.importer import Budget
        Budget(bundle.name).add(tracks=len(rows))             # before a track is built
        other_rows = len(seq["rows"]) - len(rows)
        first_audio = next((i for i, (kind, _) in enumerate(seq["rows"]) if kind == 1), 0)
        if any(kind != 1 for kind, _ in seq["rows"][:first_audio]) or \
                any(kind != 1 for kind, _ in seq["rows"][first_audio:first_audio + len(rows)]):
            self.warn.append("this package has a folder or other row before or between its audio rows: placements are "
                             "matched to rows counting every row, which was not checked on such a package; check that "
                             "each region is on the right track")
        sends, sent = self.sends(), 0
        # Discover non-row Aux strips (reverb/delay return buses) so sends targeting them can be wired.
        row_strip_idxs = {chans.get(ch, ("", 0))[1] - 1 for _, ch in rows if chans.get(ch, ("", 0))[1]}
        aux_by_src = {}
        envi_by_strip = {num - 1: name for name, num in chans.values() if num}
        for sidx, st in sorted(strips.items()):
            if sidx in row_strip_idxs:
                continue
            if st["name"].startswith("Aux ") and st["src"] not in (0, NO_ROUTE, MAIN_OUT):
                aux_by_src[st["src"]] = (sidx, envi_by_strip.get(sidx) or st["name"], st)

        def _match_aux_src(slot):
            if slot in aux_by_src:
                return slot
            if 11 <= slot - 9 <= 19 and (slot - 9) in aux_by_src:
                return slot - 9
            return None

        auto_by_ch = self.automation(chans, tempo, all_ev)
        used_aux_srcs = set()
        tracks, routing = [], {}
        for k, (kind, ch) in enumerate(rows):
            name, number = chans.get(ch, (f"Track {k + 1}", 0))
            strip = strips.get(number - 1) if number else None
            tr = dict(name=name or f"Track {k + 1}", kind="audio", regions=[], midi=[], notes=[], plugins=[],
                      sends=[], key=f"row{k + 1}")      # two rows can carry the same name; `output` below points at a key
            if ch in auto_by_ch:
                tr["automation"] = auto_by_ch[ch]
            if strip is not None:
                tr.update(volume=fader_gain(strip["fader"]), pan=max(-1.0, min(1.0, (strip["pan"] - 64) / 63.0)),
                          muted=strip["mute"], solo=strip["solo"])
                routing[k] = (strip["out"], strip["src"])
                mine = sends.get(number - 1, [])
                unmatched = []
                for slot, db in mine:
                    asrc = _match_aux_src(slot)
                    if asrc is not None and db > -math.inf:
                        used_aux_srcs.add(asrc)
                        tr["sends"].append(dict(bus=f"aux{asrc}", gain=10.0 ** (db / 20.0), pre=False))
                    else:
                        unmatched.append((slot, db))
                if unmatched:
                    sent += len(unmatched)
                    levels = ", ".join("silent (-inf)" if db == -math.inf else f"{db:+.1f} dB"
                                      for _, db in unmatched)
                    tr["notes"].append(f"{len(unmatched)} aux send(s) at {levels}: NOT carried -- the level is read "
                                       f"but which bus each one feeds is not, so nothing is sent here. Set these "
                                       f"up by hand against the original")
                carried_plugs, stock_notes = [], []
                for x in plugs.get(number - 1, []):
                    got, note = self._carry_plugin(x)
                    if got is not None:
                        carried_plugs.append(got)
                    if note:
                        stock_notes.append(note)
                tr["plugins"] = carried_plugs
                carried = [x["name"] for x in tr["plugins"] if isinstance(x, dict) and x.get("au")]
                if carried:
                    tr["notes"].append(f"carried as the installed AU with its saved state, switched on: "
                                       f"{', '.join(carried)}")
                tr["notes"].extend(stock_notes)
            else:
                tr["notes"].append("its mixer strip could not be found: fader, pan and mute left at their defaults")
            tracks.append(tr)
        by_row, n = {}, 0                                     # row number (from 1, every row) -> its track
        for i, (kind, ch) in enumerate(seq["rows"], 1):
            if kind == 1:
                by_row[i] = tracks[n]
                n += 1

        mseq_len = {r.group: _u32(r.data, 0x54) for r in self.recs
                    if r.tag == "MSeq" and r.cls == 0x17 and len(r.data) >= 0x58}
        from hypnomix.project.importer import Budget
        budget = Budget(bundle.name)
        missing_regions, off_rows, odd_events = 0, 0, 0
        looped, short_loops, cut_loops = 0, 0, 0
        note_cache, empty_midi = {}, 0
        midi_events = 0
        if evsq is not None:
            for o, t in events(evsq.data, _evsize):
                d = evsq.data
                if t not in (0x24, 0x20) or o + 0x14 >= len(d):
                    odd_events += 1
                    continue
                tick = _u32(d, o + 4) + _u16(d, o + 2) / 65536.0 - REGION_ORIGIN
                row = d[o + 0x14]
                tr = by_row.get(row)
                if tr is None:
                    off_rows += 1
                    continue
                beat = max(0.0, tick) / PPQ
                if t == 0x24:
                    key = (_u32(d, o + 0x2c), _u32(d, o + 0x28))
                    rg = regs.get(key)
                    f = files.get(key[0])
                    if rg is None or f is None:
                        missing_regions += 1
                        continue
                    fname, fpath = f
                    if fpath is None:                              # not found: a path that is surely not there, so
                        fpath = bundle / "Media" / "Audio Files" / Path(fname).name   # the report names the file
                    else:
                        fpath = self._prepare_audio(fpath)
                    fr = self.file_rate(fpath) or rate or 48000
                    pos = tempo.seconds(beat)
                    one = rg["length"] / fr
                    loop = _u32(d, o + 0x1c)                       # a looped region: its whole length in ticks
                    end = tempo.seconds(beat + loop / PPQ) if loop != NO_LOOP and loop > 0 else pos + one
                    if one < MIN_PASS and end - pos > one:     # a tiny region looped: placed once
                        end = pos + one
                        short_loops += 1
                    if one > 0:                                    # counted before anything is built
                        budget.add(regions=min(MAX_PASSES, max(1, math.ceil((end - pos) / one - 1e-9))))
                    gain = 10.0 ** (_i8(d, o + GAIN_AT) / 20.0)     # the region's own gain, in dB
                    fade_in = _u16(d, o + FADE_IN_AT) / 1000.0
                    fade_out = _u16(d, o + FADE_OUT_AT) / 1000.0
                    reg_muted = bool(d[o + 0x0c] & 1)               # region mute dot (verified against Logic 10.6.2)
                    reg_xfade = bool(d[o + 0x43])                   # crossfade mode (0x05 = X/EqP crossfade)
                    k = 0
                    while pos < end - 1e-6 and one > 0 and k < MAX_PASSES:   # one region per pass, the last cut
                        last = pos + one >= end - 1e-6
                        # A loop's fades belong to the whole thing, not to each pass: the fade-in to the first pass
                        # and the fade-out to the last, or the unrolled passes would fade in and out all through it.
                        tr["regions"].append(dict(name=rg["name"] or fname, file=fpath,
                                                  position=pos, start=rg["start"] / fr, length=min(one, end - pos),
                                                  gain=gain, muted=reg_muted,
                                                  fade_in=fade_in if k == 0 else 0.0,
                                                  fade_out=fade_out if last else 0.0,
                                                  _xfade=reg_xfade and last,
                                                  _loop_pass=k > 0))
                        pos, k = pos + one, k + 1
                    if pos < end - 1e-6 and k >= MAX_PASSES:
                        cut_loops += 1
                    if k > 1:
                        looped += 1
                elif t == 0x20:
                    gid = _u32(d, o + 0x20)
                    if gid not in note_cache:                       # one note list per sequence, however often placed
                        child = all_ev.get(gid)
                        note_cache[gid] = self.notes(child) if child is not None else []
                    notes = note_cache[gid]
                    if not notes:
                        empty_midi += 1
                    if notes:
                        one_ticks = mseq_len.get(gid, 0)
                        one = one_ticks / PPQ if one_ticks > 0 else max(n[0] + n[1] for n in notes)
                        trimmed = [(a, min(dur, one - a), key, vel) for a, dur, key, vel in notes if a < one - 1e-6]
                        if not trimmed:
                            empty_midi += 1
                            continue
                        loop = _u32(d, o + 0x1c)
                        total = loop / PPQ if loop != NO_LOOP and loop > 0 else one
                        pos, k = beat, 0
                        tr["kind"] = "midi"
                        while pos < beat + total - 1e-6 and one > 0 and k < MAX_PASSES:
                            pass_len = min(one, beat + total - pos)
                            pass_notes = [(a, min(dur, pass_len - a), key, vel)
                                          for a, dur, key, vel in trimmed if a < pass_len - 1e-6]
                            if pass_notes:
                                budget.add(regions=1, notes=len(pass_notes))
                                tr["midi"].append(dict(name=tr["name"], position=pos, length=pass_len, notes=pass_notes))
                                midi_events += len(pass_notes)
                            pos, k = pos + one, k + 1
                        if pos < beat + total - 1e-6 and k >= MAX_PASSES:
                            cut_loops += 1
                        if k > 1:
                            looped += 1
        # Convert Logic abutting crossfades (_xfade=True) into true overlapping Ardour crossfades so there is
        # no volume dip or click at region splices, and add a tiny 5 ms de-click fade on raw hard cuts.
        for tr in tracks:
            regs_t = sorted(tr.get("regions", []), key=lambda r: r["position"])
            for i in range(len(regs_t) - 1):
                a, b = regs_t[i], regs_t[i + 1]
                if a.get("muted") or b.get("muted"):
                    continue
                gap = b["position"] - (a["position"] + a["length"])
                if a.get("_xfade") and abs(gap) < 0.05 and a.get("fade_out", 0.0) > 0.0:
                    half = min(a["fade_out"] * 0.5, b["start"], a["length"] * 0.49, b["length"] * 0.49)
                    if half > 0.001:
                        a["length"] += half
                        a["fade_out"] = 2.0 * half
                        a["opaque"] = 0
                        b["position"] -= half
                        b["start"] -= half
                        b["length"] += half
                        b["fade_in"] = max(b.get("fade_in", 0.0), 2.0 * half)
                        b["opaque"] = 0
                elif abs(gap) < 0.02 and not b.get("_loop_pass"):
                    if a.get("fade_out", 0.0) < 0.010:
                        a["fade_out"] = min(0.010, a["length"] * 0.25)
                    if b.get("fade_in", 0.0) < 0.010:
                        b["fade_in"] = min(0.010, b["length"] * 0.25)
            for r in regs_t:
                r.pop("_xfade", None)
                r.pop("_loop_pass", None)
            tr["regions"] = regs_t

        # Output routing. A strip that does not feed the main output holds the id of the bus it feeds at OUT_AT, and
        # the strip that bus arrives on holds the SAME id at SRC_AT; that is how a summing stack's children reach their
        # parent. Which strip is a bus is NOT read from the package: no byte found so far tells an aux from an audio
        # strip (@0x56 is set on two plain audio tracks and clear on one aux of the 2021 project, and every Envi object
        # is cls 0x14), so a row is only taken as the destination when it carries no regions of its own AND is the one
        # row whose SRC_AT matches. Anything else is reported and left feeding the master, rather than guessed at: a
        # wrong guess would route tracks into a silent track, which is worse than the too-loud it replaces.
        # Measured on the sumstack-A / sumstack-B pair (version 13.0), where stacking a track changed both ids at once,
        # so this is output routing in general and not "stacks"; that MAIN_OUT means the main output is inferred.
        parents = {}
        for k, tr in enumerate(tracks):
            o, src = routing.get(k, (NO_ROUTE, NO_ROUTE))
            if src not in (NO_ROUTE, MAIN_OUT) and not tr["regions"] and not tr["midi"]:
                parents.setdefault(src, []).append(tr)
        grouped, stray = 0, 0
        for k, tr in enumerate(tracks):
            o = routing.get(k, (NO_ROUTE, NO_ROUTE))[0]
            if o in (NO_ROUTE, MAIN_OUT):
                continue
            found = [x for x in parents.get(o, []) if x is not tr]
            if len(found) == 1:
                tr["output"] = found[0]["key"]
                found[0]["kind"] = "bus"
                grouped += 1
            else:
                stray += 1
                tr["notes"].append("its output goes to a bus this reader could not match to a track row: it feeds the "
                                   "master here, so its level is the one the bus would have set")
        if grouped:
            buses = sorted({x["name"] for x in tracks if x["kind"] == "bus"})
            self.not_carried.append(f"{grouped} track(s) feed another track rather than the main output (a summing "
                                    f"stack or an aux): carried as buses here ({', '.join(buses)}), each with its own "
                                    f"fader and plug-ins, so the level and the chain are where they were -- no track "
                                    f"is routed by this reader unless exactly one empty row matched it")
        if sent:
            self.warn.append(f"{sent} aux send(s) across the project are reported on their tracks and NOT carried: "
                             f"their levels are read, but the bus each feeds is not decoded. Reverb and delay sent "
                             f"this way will be MISSING here, so the song will sound drier than the original")
        if stray:
            self.warn.append(f"{stray} track(s) feed a bus that is not a track row of its own (a hardware output, or a "
                             f"bus with no row): they feed the master here, WITHOUT whatever that bus did to their "
                             f"level -- check them against the original")
        if looped:
            self.not_carried.append(f"{looped} looped region(s): unrolled into one region per pass (the source loops "
                                    f"audio in its own time; with a tempo change inside a loop the passes follow the "
                                    f"region's own length)")
        if short_loops:
            self.not_carried.append(f"{short_loops} looped region(s) shorter than {MIN_PASS * 1000:.0f} ms: placed once, "
                                    f"not repeated")
        if cut_loops:
            self.not_carried.append(f"{cut_loops} looped region(s) with more than {MAX_PASSES} passes: only the first "
                                    f"{MAX_PASSES} are placed")
        if other_rows:
            self.not_carried.append(f"{other_rows} track row(s) of another kind (folders, or rows this reader does not "
                                    f"know): not read")
        if off_rows:
            self.not_carried.append(f"{off_rows} placement(s) on a row that is not an audio track (or past the last "
                                    f"row): not carried")
        if self.cut_seqs:
            self.not_carried.append(f"{self.cut_seqs} MIDI sequence(s) hold a note line without the length line "
                                    f"that always follows one: those notes were NOT read, so those regions are "
                                    f"missing notes -- check them against the original")
        if empty_midi:
            self.not_carried.append(f"{empty_midi} folder or MIDI region placement(s) with no notes this reader can "
                                    f"read: not carried")
        if odd_events:
            self.not_carried.append(f"{odd_events} arrangement event(s) of a type this reader does not know: not read")
        if missing_regions:
            self.warn.append(f"{missing_regions} placement(s) point at a region or file this reader could not find")
        if midi_events:
            self.not_carried.append("MIDI regions are read from the note events (this part of the reader is new and "
                                    "not checked on a real project: check the notes); software instruments are not "
                                    "carried")
        self.not_carried += [
            "MIDI controllers and per-note expression are not read from .logicx projects",
            "Flex Time and Flex Pitch, take folders other than the active comp",
            "aux sends (each one's LEVEL is read and reported on its track; which bus it feeds is not, so "
            "no send is made here), automation, and the settings of Logic's own plug-ins and "
            "instruments (where an engine plug-in stands in for one of Logic's effects it is put in the same slot "
            "SWITCHED OFF and at its defaults, so the chain is there to dial in but nothing invented is in the mix; "
            "a Logic plug-in with no stand-in, and an instrument, are listed by name; third-party AUs installed here "
            "are carried with their saved state, switched on: whether one was switched off is not read)",
            "markers: not read from .logicx projects yet"]
        if getattr(self, "guessed_names", False):              # only then is a name a guess, and able to be wrong
            self.not_carried.append("some insert records do not hold the plug-in name where it is read from, so those "
                                    "names are guessed from the text of the record: they may be wrong")
        saved = self.last_saved()
        if not any(v in saved for v in CHECKED_VERSIONS):
            self.warn.append(f"saved by {saved!r}: this reader was checked on packages saved by version "
                             f"{', '.join(CHECKED_VERSIONS)} only; check the session against the original")
        # Stereo Out / Master strip: carry output fader, automation, and insert plug-ins onto the session's Master bus.
        master_volume = 1.0
        master_plugins = []
        master_automation = {}
        for cgrp, (cname, cnum) in chans.items():
            if not cnum:
                continue
            cstrip = strips.get(cnum - 1)
            if cstrip is None:
                continue
            if cname in ("Stereo Out", "Output 1-2"):
                master_volume *= fader_gain(cstrip["fader"])
                if cgrp in auto_by_ch and not master_automation:
                    master_automation = auto_by_ch[cgrp]
                for x in plugs.get(cnum - 1, []):
                    got, note = self._carry_plugin(x)
                    if got is not None:
                        master_plugins.append(got)
                    if note:
                        self.not_carried.append(f"Master ({cname}): {note}")
            elif cname == "Master":
                master_volume *= fader_gain(cstrip["fader"])
                if cgrp in auto_by_ch:
                    master_automation = auto_by_ch[cgrp]
        tracks = [tr for tr in tracks if not (tr["name"] in ("Stereo Out", "Output 1-2")
                                              and not tr["regions"] and not tr["midi"] and tr["kind"] != "bus")]
        # Create Aux return buses for every matched aux send target.
        for asrc in sorted(used_aux_srcs):
            sidx, aname, ast = aux_by_src[asrc]
            aux_plugs, aux_notes = [], []
            for x in plugs.get(sidx, []):
                got, note = self._carry_plugin(x)
                if isinstance(got, dict) and got.get("uri") == "urn:hypnomix:reverb" and not x.get("bypassed"):
                    # Aux reverb return: 100% wet, warm vintage hall filtering, decay from preset name (e.g. "0.4s", "3.9s").
                    m_dec = re.search(r"(\d+(?:\.\d+)?)\s*s\b", x.get("preset") or "")
                    decay = max(0.2, min(30.0, float(m_dec.group(1)))) if m_dec else 2.2
                    got["ports"] = {"Pre-delay": 32.0, "Decay Time": decay, "Dry/Wet": 100.0, "Low Cut": 280.0,
                                    "High Cut": 5200.0, "High Damping Freq": 2500.0, "High Damping Ratio": 0.78,
                                    "Early Reflections": 18.0, "Diffusion": 85.0, "Stereo Width": 100.0, "Enable": 1}
                    got["active"] = True
                    note = f"{x['name']} ({x.get('preset') or 'aux'}): HypnoMix Reverb stands in 100% wet ({decay:g}s decay)"
                if got is not None:
                    aux_plugs.append(got)
                if note:
                    aux_notes.append(note)
            tracks.append(dict(
                name=aname, kind="bus", key=f"aux{asrc}", regions=[], midi=[], sends=[],
                volume=fader_gain(ast["fader"]),
                pan=max(-1.0, min(1.0, (ast["pan"] - 64) / 63.0)),
                muted=ast["mute"], solo=ast["solo"], plugins=aux_plugs, notes=aux_notes,
            ))

        # Enable non-bypassed insert Space D / ChromaVerb stand-ins on tracks/buses/master with warm, subtle wet mix,
        # leaving explicitly bypassed reverbs switched off and updating the import report notes to match.
        for tr in tracks:
            if tr.get("key", "").startswith("aux"):
                for p_ent in tr.get("plugins", []):
                    if isinstance(p_ent, dict):
                        p_ent.pop("bypassed", None)
                continue
            activated_reverb = False
            for p_ent in tr.get("plugins", []):
                if not isinstance(p_ent, dict):
                    continue
                was_bypassed = bool(p_ent.pop("bypassed", False))
                if p_ent.get("uri") == "urn:hypnomix:reverb" and not p_ent.get("active") and not was_bypassed:
                    p_ent["ports"] = {"Pre-delay": 35.0, "Decay Time": 2.2, "Dry/Wet": 10.0, "Low Cut": 300.0,
                                      "High Cut": 5200.0, "High Damping Freq": 2600.0, "High Damping Ratio": 0.78,
                                      "Early Reflections": 18.0, "Diffusion": 80.0, "Stereo Width": 100.0, "Enable": 1}
                    p_ent["active"] = True
                    activated_reverb = True
            if activated_reverb and tr.get("notes"):
                tr["notes"] = [
                    n.replace("switched off and at its defaults", "switched on with warm 10% wet mix (2.2s decay)")
                    if "HypnoMix Reverb stands in for it, switched off and at its defaults" in n else n
                    for n in tr["notes"]
                ]
        activated_master_reverb = False
        for p_ent in master_plugins:
            if not isinstance(p_ent, dict):
                continue
            was_bypassed = bool(p_ent.pop("bypassed", False))
            if p_ent.get("uri") == "urn:hypnomix:reverb" and not p_ent.get("active") and not was_bypassed:
                p_ent["ports"] = {"Pre-delay": 20.0, "Decay Time": 1.4, "Dry/Wet": 6.0, "Low Cut": 250.0,
                                  "High Cut": 6500.0, "High Damping Freq": 3000.0, "High Damping Ratio": 0.7,
                                  "Early Reflections": 15.0, "Diffusion": 75.0, "Stereo Width": 100.0, "Enable": 1}
                p_ent["active"] = True
                activated_master_reverb = True
        if activated_master_reverb and self.not_carried:
            self.not_carried = [
                n.replace("switched off and at its defaults", "switched on with warm 6% wet mix (1.4s decay)")
                if n.startswith("Master (") and "HypnoMix Reverb stands in for it, switched off and at its defaults" in n else n
                for n in self.not_carried
            ]

        # Add a Song Start marker when audio regions start well past bar 1 (e.g. cycle-offset arrangements).
        markers = []
        audio_starts = [r["position"] for tr in tracks for r in tr.get("regions", []) if not tr.get("muted")]
        if audio_starts and min(audio_starts) > 10.0:
            markers.append(dict(name="Song Start", time=min(audio_starts)))

        mname = self.meta.get("SongKey")
        name = bundle.stem
        return dict(name=name, source=bundle, daw=f"{saved} (.logicx)", rate=rate, bpm=tpts[0][1],
                    tempo=[], tempo_points=pts, num=num, den=den, markers=markers, tracks=tracks,
                    master_volume=master_volume, master_plugins=master_plugins,
                    master_automation=master_automation or None,
                    not_carried=self.not_carried, warnings=self.warn, key=mname)

    def notes(self, ev):
        """(beat, length in beats, key, velocity) for every note in an EvSq payload, on every MIDI channel (the
        channel is not carried: the notes of all channels land on the one track). Controllers, pitch bend,
        pressure and every other kind are passed over line by line (see the module docstring)."""
        out, d, short = [], ev.data, False
        for o in range(0, len(d) - 15, 16):
            t = d[o]
            if d[o + 7] & 0x80:                                  # a line of the event before it
                continue
            if t == 0xF1:
                break
            if t & 0xF0 != 0x90:
                continue
            if o + 32 > len(d) or d[o + 0x17] != 0x89:          # no length line: the note cannot be read whole
                short = True
                continue
            pos = (_u32(d, o + 4) - TEMPO_ORIGIN) / PPQ
            length = _u32(d, o + 0x1c) / PPQ
            vel, key = d[o + 0x0b], d[o + 0x0c]
            if pos < 0 or not 0 < vel < 128 or key > 127 or length <= 0:
                continue
            out.append((pos, length, key, vel))
        if short:
            self.cut_seqs += 1
        return out

    def file_rate(self, p):
        if p is None or netpath.elsewhere(p, self.bundle) or not Path(p).is_file():
            return None
        try:
            import soundfile as sf
            return sf.info(str(p)).samplerate
        except Exception:
            return None

    def last_saved(self):
        try:
            info = plistlib.loads((self.bundle / "Resources" / "ProjectInformation.plist").read_bytes())
            if not isinstance(info, dict):
                return "version unknown"
            return str(info.get("LastSavedFrom") or "version unknown")
        except PLIST_ERRORS:
            return "version unknown"


def read(path):
    path = Path(path).expanduser().resolve()
    if not path.is_dir():
        raise SystemExit(f"{path.name}: a .logicx project is a folder (package)")
    return Reader(path).read()


def _keyed(recs):
    """Records keyed by (tag, class, group, index, sub, n): n counts records that share the rest of the key."""
    seen, out = {}, {}
    for r in recs:
        k = (r.tag, r.cls, r.group, r.index, r.sub)
        n = seen.get(k, 0)
        seen[k] = n + 1
        out[k + (n,)] = r
    return out


def au_class_info(d):
    """A third-party AU insert's record -> (codes {type, subtype, manufacturer}, the class-info plist bytes), or None
    (a stock plug-in, whose record holds no such property list)."""
    i = d.find(b"<?xml")
    j = d.find(b"</plist>", i) if i >= 0 else -1
    if j < 0:
        return None
    raw = d[i:j + len(b"</plist>")]
    try:
        info = plistlib.loads(raw)
    except Exception:
        return None
    if not isinstance(info, dict):
        return None
    from hypnomix.project import als_plugins as P
    codes = {k: P._fourcc(info.get(k, 0)) if isinstance(info.get(k), int) else "" for k in ("type", "subtype",
                                                                                           "manufacturer")}
    if not all(len(c) == 4 and c.isprintable() for c in codes.values()):
        return None
    return codes, raw


# A plug-in insert record carries its own identity at fixed offsets, in every Logic version checked (10.6.2 and
# 13.0, 85 records): the plug-in name in a 12-byte NUL-padded field at 0x78, so 11 characters at most. That is the
# name LOGIC keeps, not always the full one: a third-party AU whose name is longer is cut to fit, and
# Logic's own missing-plug-in dialog shows exactly the same cut, while Logic's own plug-ins have a short name that is not a cut at all
# ("Space D" for Space Designer, which would be "Space Desig" if it were). So match on what is read, never on a
# spelling worked out from the full name. Then two little-endian four-character codes,
# the manufacturer at 0x84 and the AU type at 0x88. "EMAG" is Emagic, the maker of Logic before Apple, and marks a
# plug-in built into Logic; those carry no class-info property list and leave the type code zero. For a third-party AU
# both codes repeat what its property list says: checked on 8 records (the codes "iZtp" and "Roli") with no mismatch,
# two encodings of the same fact in the same file.
NAME_AT, VENDOR_AT, KIND_AT = 0x78, 0x84, 0x88
NAME_LEN = 12
STOCK_VENDOR = "EMAG"


def _fourcc_at(d, off):
    """The four bytes at `off` read as a little-endian four-character code, or "" if they are not printable."""
    c = d[off:off + 4][::-1]
    return c.decode("ascii") if len(c) == 4 and all(32 <= b < 127 for b in c) else ""


def plugin_identity(d):
    """An insert record -> dict(name, vendor, kind, stock, preset). `name` is "" when the field cannot be read, so the
    caller can fall back. `kind` is the AU type code ("aufx" an effect, "aumu" an instrument) and is "" for a built-in
    plug-in, which has no type code. Reads only."""
    name = preset = ""
    if len(d) >= NAME_AT + NAME_LEN:
        raw = d[NAME_AT:NAME_AT + NAME_LEN].split(b"\x00")[0]
        if raw and all(32 <= b < 127 for b in raw):
            name = raw.decode("ascii")
    if len(d) >= 0x0e:
        raw = d[0x0e:0x4e].split(b"\x00")[0]
        if raw and all(32 <= b < 127 for b in raw):
            preset = raw.decode("ascii")
    vendor = _fourcc_at(d, VENDOR_AT) if len(d) >= VENDOR_AT + 4 else ""
    kind = _fourcc_at(d, KIND_AT) if len(d) >= KIND_AT + 4 else ""
    return dict(name=name, vendor=vendor, kind=kind, stock=vendor == STOCK_VENDOR, preset=preset)


# ---- what a built-in plug-in's controls are set to -----------------------------------------------
# An insert record describes its own payload: a layout id (u16 @0x92) that is constant for a plug-in, the payload
# length (u32 @0x98), and that same length repeated as a u32 at 0xac. The controls themselves are a plain array of
# little-endian f32 starting at 0xc8, one per parameter -- no property list, no NSKeyedArchiver.
#
# An earlier note here said these offsets come back as "denormal rubbish". That was reading past the end of a
# plug-in's array, or reading a record laid out some other way. The size repeated at 0xac is what tells those apart:
# where it disagrees with the length at 0x98, the floats are meaningless, and that is exactly the set of records that
# read as rubbish (a Space Designer, a Chorus and an oversized Channel EQ in one 10.6.2 package, plus every
# third-party AU, whose bytes there are the head of an XML property list).
#
# The payload starts at 0xac in both versions read so far, and the controls begin 0x1c into it, at 0xc8. Version 13.0
# then APPENDS a 20-byte trailer past the payload's declared end, and that trailer is not controls: it is where the
# floats turn into things like -7.2e+29. So the count has to be bounded by the declared length and not by the end of
# the record. Doing that also makes the two versions agree -- the Compressor reads the same 30 controls in both,
# where taking the whole record made 13.0 look as though it had 35.
LAYOUT_AT, PAYLOAD_LEN_AT, PAYLOAD_LEN_AGAIN_AT = 0x92, 0x98, 0xac
PARAMS_AT = 0xc8
BYPASS_AT = 0x70

# (layout id, payload length) pairs that have been read off a real package AND had a value checked against what
# Logic itself displayed. A record whose pair is not here is left alone, because passing the size check is not
# enough: one package holds a record naming itself "Compressor" whose layout id is 10015 rather than 15, and its
# floats mean nothing at these offsets. Add a row only with a value confirmed against Logic's own display.
STOCK_LAYOUTS = {
    "Gain": {(40, 64)},
    "Channel EQ": {(81, 236), (81, 240)},   # 10.6.2 carries one control fewer than 13.0; the bands do not move
    "Compressor": {(15, 148)},
}


def plugin_params(d, name):
    """A built-in plug-in's insert record -> its controls as a list of floats, or None when this reader cannot vouch
    for the record: too short, the two copies of the payload length disagree, or the plug-in's layout is not one a
    value has been confirmed for. None means the caller carries the stand-in at its defaults, as it always did."""
    if len(d) < PAYLOAD_LEN_AGAIN_AT + 4:
        return None
    size = _u32(d, PAYLOAD_LEN_AT)
    if size != _u32(d, PAYLOAD_LEN_AGAIN_AT):               # the record is laid out some other way
        return None
    if (_u16(d, LAYOUT_AT), size) not in STOCK_LAYOUTS.get(name, ()):
        return None
    n = min(PAYLOAD_LEN_AGAIN_AT + size, len(d)) - PARAMS_AT       # never past what the record says it holds
    n //= 4
    return [struct.unpack_from("<f", d, PARAMS_AT + 4 * i)[0] for i in range(n)] if n > 0 else None


def _in_range(v, lo, hi, what, notes, fmt="{:g}"):
    """`v` kept inside the engine plug-in's own range, with a note when it had to move. Logic's ranges are not the
    engine's, so a value can be legal in the mix and still not reachable here; the report has to say so."""
    if v < lo or v > hi:
        c = min(hi, max(lo, v))
        notes.append(f"{what} {fmt.format(v)} is outside the stand-in's range: set to {fmt.format(c)}")
        return c
    return v


def _gain_ports(p, notes):
    """Logic's Gain -> the Utility's controls. Parameter 0 is the gain in dB: the gainplug A/B pair moved it from
    0.0 to 3.0 and Logic showed `+3.0 dB`. The rest of the Utility is left where it sits, so only the gain carries."""
    db = _in_range(p[0], -70.0, 35.0, "Gain", notes, "{:+.1f} dB")
    return ({"Gain": round(db, 4), "Width": 100.0, "Mono": 0, "Bass Mono": 0, "Bass Mono Frequency": 120.0,
             "Phase Invert L": 0, "Phase Invert R": 0, "DC Filter": 0, "Mute": 0, "Balance": 0.0, "Enable": 1}, True)


# Logic's Channel EQ is eight bands of four numbers each, from 0xc8: (on, frequency, gain or slope, Q).
#
# CONFIRMED against what Logic displayed: the band grid itself, its frequency and its gain. The chaneq A/B pair
# changed one band and it reads 6.0 at 1040.0, while Logic displayed `+6.0 dB` at `1040 Hz`.
#
# CONFIRMED by that pair's flat default: the outer two bands are a high-pass and a low-pass whose third number is
# NOT a gain. Every gain band reads exactly 0.0 at the default while those two read 2 and 4, so reading them as dB
# would invent a boost nobody dialled in.
#
# INFERRED, and the report says so: that the third number of those outer bands is 6 dB/oct per step. 2 and 4 fit
# 12 and 24 dB/oct, which are the figures Logic offers -- but they would fit an index into Logic's list of slopes
# just as well, which would make them 18 and 36. Nobody has read a slope off the program's own display yet.
# INFERRED too: that the fourth number is Q. It sits where Q goes in the grid and its values look like Q
# (0.71, 0.41, 1.1), but it has not been checked against a figure either.
#
# The fit onto ACE EQ is nearly one for one: Logic's low shelf is its Filter L, Logic's four middle bands are its
# Filter 1 to 4, Logic's high shelf is its Filter H, and the outer two are its own High Pass and Low Pass.
EQ_BANDS = 8
EQ_FIELDS = 4


def _eq_ports(p, notes):
    """Logic's Channel EQ -> ACE EQ's controls. A band Logic had switched off is left switched off here."""
    from hypnomix.project import als_devices as AD
    if len(p) < EQ_BANDS * EQ_FIELDS:
        return None
    bands = [tuple(p[i * EQ_FIELDS:(i + 1) * EQ_FIELDS]) for i in range(EQ_BANDS)]
    # Logic's master gain has not been found in this array, so it is left alone rather than guessed at.
    v = {"Master Gain": 0.0, "Enable": 1}
    for word, (on, freq, order, _q) in (("High Pass", bands[0]), ("Low Pass", bands[7])):
        v[word] = 1 if on else 0
        if on:
            v[f"{word} Frequency"] = round(_in_range(freq, 10.0, 20000.0, f"Channel EQ {word.lower()}",
                                                     notes, "{:.0f} Hz"), 4)
            v[f"{word} Slope"] = _in_range(6.0 * order, 12.0, 48.0, f"Channel EQ {word.lower()} slope",
                                           notes, "{:.0f} dB/oct")
    for key, (on, freq, gain, q) in (("L", bands[1]), ("H", bands[6])):
        v[f"Filter {key}"] = 1 if on else 0
        if on:
            v[f"Frequency {key}"] = round(_in_range(freq, 20.0, 20000.0, f"Channel EQ shelf {key}",
                                                    notes, "{:.0f} Hz"), 4)
            v[f"Gain {key}"] = round(_in_range(gain, -20.0, 20.0, f"Channel EQ shelf {key} gain",
                                               notes, "{:+.1f} dB"), 4)
    for n, (on, freq, gain, q) in enumerate(bands[2:6], 1):
        v[f"Filter {n}"] = 1 if on else 0
        if on:
            v[f"Frequency {n}"] = round(_in_range(freq, 20.0, 20000.0, f"Channel EQ band {n}",
                                                  notes, "{:.0f} Hz"), 4)
            v[f"Gain {n}"] = round(_in_range(gain, -20.0, 20.0, f"Channel EQ band {n} gain",
                                             notes, "{:+.1f} dB"), 4)
            v[f"Bandwidth {n}"] = round(_in_range(AD.q_to_octaves(q), 0.1, 4.0,
                                                  f"Channel EQ band {n} width (Q {q:.2f})",
                                                  notes, "{:.2f} octaves"), 4)
    notes.append("Channel EQ: every band's switch, frequency, gain, Q and cut slope was read off the plug-in's own "
                 "window and matches the figures Logic showed. Turning a Q into a bandwidth in octaves still "
                 "assumes Logic means Q the usual way. The plug-in's own output gain is not carried")
    return v, True


# Logic's Compressor: parameter 0 is the threshold in dB and parameter 1 the ratio. Both are confirmed -- the comp
# A/B pair moves the ratio from 2.1 to 3.9 and Logic displayed `3.9:1` (it snaps a typed 4 to 3.9), and the
# threshold reads -20.0 in both halves, which is the figure Logic showed for the Platinum Digital default.
#
# Parameters 2, 3, 4, 7 and 13 were then read off the plug-in's own window on a scratch copy (Logic 13.0): one
# knob moved at a time, the figure Logic displayed noted, the package saved and the float compared. Attack 15 ->
# 59.0 ms at +0xd0, release 51 -> 180.0 ms at +0xd4, make up 0 -> 6.5 dB at +0xd8 -- all three in the plug-in's own
# units, no scaling. Parameter 7 at +0xe4 is AUTO GAIN, not the circuit type: it reads 2 at the default, which is
# the "-12 dB" button Logic lights, and 0 with that row set to Off. Parameter 13 at +0xfc is the release AUTO
# button, 1 at the default and 0 switched off. Parameter 5 went 0.7 -> 0.1 in the same pair, which fits the knee
# dial's 0..1 -- but no figure was read off the display for it, so it is an inference and it is NOT carried: the
# stand-in's own knee runs 0..8 and passing a 0..1 number through would be a different setting, not the same one.
#
# AUTO GAIN is why this plug-in still does not switch itself on. At "-12 dB" Logic adds make-up of its own on top
# of the knob, and HOW MUCH has not been worked out -- the button's own value is all that has been read, not the
# gain it stands for. So the settings come across and the stand-in is switched ON only where Auto Gain reads Off,
# where the make-up knob IS the whole make-up. On the 2021 song this fires on 1 of 18 Compressors; the other 17
# arrive with every figure filled in and switched off, and the report says that Auto Gain is the reason.
#
# Auto Gain is not the only level control in this record that has not been decoded: a real song moves the ones at
# indices 11 (down to -9), 24 (off 100) and others, any of which could be an output gain or a mix. So switching on
# also requires every float this reader cannot name to still read what Logic's own default record holds. That is a
# fail-closed gate: a Compressor somebody turned down 9 dB stays off rather than arriving 9 dB too loud. The one
# Compressor in the 2021 song that switches on passes it with nothing to spare -- none of its undecoded floats has
# moved at all.
#
# The circuit type (Platinum Digital, Studio VCA, ...) has not been located and the stand-in has no equivalent.
COMP_AUTO_GAIN, COMP_AUTO_RELEASE = 7, 13

# Logic's own Platinum Digital default, read off `comp-A` (13.0). The 2021 song's records agree with it at every
# index nobody touched, which is what makes it usable as the "untouched" reading for 10.6.2 as well.
COMP_DEFAULTS = (-20.0, 2.1, 15.0, 51.0, 0.0, 0.7, 1.0, 2.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0,
                 0.0, 0.0, 7040.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 100.0, 0.0, 0.0, 0.0, 0.0, 0.0)
COMP_DECODED = frozenset({0, 1, 2, 3, 4, 5, 6, 8, 9, 11, 12, 15, 17, 18, 19, 24, 25, 26, 27,
                          COMP_AUTO_GAIN, COMP_AUTO_RELEASE})

COMP_PARTIAL = ("Logic AUTO GAIN was active: static auto-makeup was approximated and added to Makeup "
                "(check track level against Logic)")
COMP_UNKNOWN = ("a control this reader cannot name has been moved away from Logic's default, and one of those is "
                "an output level, so this stays switched off rather than risk arriving at the wrong level")


def _comp_ports(p, notes):
    """Logic's Compressor -> ACE Compressor's controls. Returns (ports, may_switch_on)."""
    if len(p) <= COMP_AUTO_RELEASE:
        return None
    auto_release = 1 if p[COMP_AUTO_RELEASE] else 0
    thr = _in_range(p[0], -60.0, 0.0, "Compressor threshold", notes, "{:.1f} dB")
    rat = _in_range(p[1], 1.0, 20.0, "Compressor ratio", notes, "{:g}:1")
    mkp = float(p[4])
    ag = p[COMP_AUTO_GAIN]
    mix_scale = max(0.0, min(1.0, float(p[24]) / 100.0)) if len(p) > 24 else 1.0
    if ag == 1.0:                                             # Logic Auto Gain "0 dB"
        mkp += min(18.0, max(0.0, abs(thr) * (1.0 - 1.0 / max(1.0, rat)) * mix_scale))
        notes.append(COMP_PARTIAL)
    elif ag == 2.0:                                           # Logic Auto Gain "-12 dB"
        mkp += min(12.0, max(0.0, (abs(thr) - 12.0) * (1.0 - 1.0 / max(1.0, rat)) * mix_scale))
        notes.append(COMP_PARTIAL)
    if len(p) > 11 and p[11] < 0.0:                           # fold negative output trim/gain into Makeup
        mkp += float(p[11])
    v = {"Threshold": round(thr, 4),
         "Ratio": round(rat, 4),
         "Attack": round(_in_range(p[2], 0.1, 100.0, "Compressor attack", notes, "{:g} ms"), 4),
         "Release": round(_in_range(p[3], 1.0, 2000.0, "Compressor release", notes, "{:g} ms"), 4),
         "Makeup": round(_in_range(mkp, 0.0, 30.0, "Compressor make-up gain", notes, "{:+.1f} dB"), 4),
         "Auto Release": auto_release, "Enable": 1}
    if any(i not in COMP_DECODED and i < len(p) and p[i] != d for i, d in enumerate(COMP_DEFAULTS)):
        notes.append(COMP_UNKNOWN)
        return v, False
    notes.append("the knee and the circuit type are not carried -- the knee because Logic's dial runs "
                 "0 to 1 and the stand-in's runs 0 to 8, the circuit type because the stand-in has none")
    return v, True


# How to turn a built-in plug-in's float array into the stand-in's controls. A plug-in with no entry here still gets
# the right kind of plug-in in the right slot, switched off at its defaults -- just as every stand-in used to.
STOCK_PORTS = {
    "Gain": _gain_ports,
    "Channel EQ": _eq_ports,
    "Compressor": _comp_ports,
}


# Logic's own effects that an engine plug-in stands in for. ONLY names seen in a real package are here: a key that
# was never read off disk would never match, and inventing the spelling of one is the same mistake as inventing a
# setting. Add a row when a package turns the name up. A stand-in with no entry in STOCK_PORTS is carried SWITCHED
# OFF with its controls at their defaults: the right kind of plug-in, in the right slot, ready to be dialled in --
# and nothing invented in the sound.
STOCK_STAND_INS = {
    "Compressor": ("urn:ardour:a-comp#stereo", "ACE Compressor (stereo)"),
    "Channel EQ": ("urn:ardour:a-eq", "ACE EQ"),
    "Chorus": ("urn:hypnomix:chorus", "HypnoMix Chorus"),
    "ChromaVerb": ("urn:hypnomix:reverb", "HypnoMix Reverb"),
    # "Space D" is Space Designer: its records hold the path of the .SDIR impulse response it loads. It is a
    # convolution reverb and the stand-in is not, so the stand-in is only the shape of the chain, nothing more.
    "Space D": ("urn:hypnomix:reverb", "HypnoMix Reverb"),
    # Exciter adds harmonics above a crossover. The saturator is the same kind of thing -- it makes harmonics
    # from the signal -- so it is the right shape of chain. It is not the same circuit, and like every other
    # stand-in it arrives switched off at its defaults, so nothing is invented in the sound.
    "Exciter": ("urn:hypnomix:saturator", "Hypnomix Saturator"),
    "Gain": ("urn:hypnomix:utility", "Hypnomix Utility"),
}
METRONOME = "Klopfgeist"


def carry_stock(x):
    """A built-in Logic plug-in from `plugins()` -> (what the import model carries, a note or None). A plug-in with a
    stand-in becomes dict(uri, name, ports, active); one without stays its name, so the report still says it was
    there. The metronome click becomes (None, None) and is dropped.

    `ports` holds what Logic had the controls set to where those have been confirmed (STOCK_PORTS), and is empty
    otherwise -- in which case the stand-in arrives at its defaults, as every stand-in once did. `active` is False
    when the plug-in looks bypassed in Logic, and when its mapper says the settings alone do not reproduce what
    Logic was doing -- the Compressor under Auto Gain, where Logic was adding make-up of its own."""
    name = x["name"]
    if name == METRONOME:
        return None, None
    hit = STOCK_STAND_INS.get(name)
    if hit is None:
        return f"{name} (a Logic plug-in with no stand-in here)", None
    uri, label = hit
    params, to_ports = x.get("params"), STOCK_PORTS.get(name)
    notes = []
    carried = to_ports(params, notes) if params and to_ports is not None else None
    if carried is None:                                     # no settings to carry, or fewer than the mapper needs
        ent = dict(uri=uri, name=label, ports={}, active=False)
        if x.get("bypassed"):
            ent["bypassed"] = True
        return (ent,
                f"{name}: {label} stands in for it, switched off and at its defaults -- Logic's own settings for a "
                f"built-in plug-in are not read from this package")
    ports, may_switch_on = carried
    # A plug-in that looks bypassed stays bypassed: its settings are carried, but it is not switched on. The bypass
    # byte at +0x70 was first measured on a third-party AU and has since been measured on an Apple plug-in too (the
    # Compressor, switched off with its own power button on a scratch copy), so for a built-in this is now a
    # reading and no longer an inference.
    off = x.get("bypassed", False) or not may_switch_on
    what = ("carried switched off, as it was in Logic" if x.get("bypassed")
            else "with the settings below" if not may_switch_on else "with its settings")
    return (dict(uri=uri, name=label, ports=ports, active=not off),
            "; ".join([f"{name}: {label} stands in for it, {what}"] + notes))


def carry_au(x):
    """A plug-in from `plugins()` -> (what the import model carries, a note or None). An installed AU keeps its own
    saved state, as dict(au, state, name, active). A built-in Logic plug-in goes through `carry_stock`. An AU that is
    not installed here stays its name, with why. (None, None) means drop it."""
    if isinstance(x, str):                                    # a name alone, from an older model
        return x, None
    if x.get("stock"):
        return carry_stock(x)
    if not isinstance(x.get("au"), dict):
        return x["name"], None
    from hypnomix.project import als_plugins as P
    uid = "-".join(x["au"][k] for k in ("type", "subtype", "manufacturer"))
    is_inst = (x.get("kind") or x["au"].get("type") or "") == "aumu"
    scanned_aus = P._au_scanned()
    au_ok = bool(P.au_installed(x["au"])) and (not scanned_aus or uid in scanned_aus)
    if not au_ok:
        cid = P._vst3_twin_for_name(x["name"])
        if cid:
            chunk, nbytes = P._vst3_state_from_au_raw(cid, x.get("state"))
            note = (f"{x['name']}: loaded via installed VST3 twin ({cid})"
                    + (f" with {nbytes} bytes of converted JUCE state" if nbytes else " at defaults"))
            return dict(vst3=cid, state=chunk, name=x["name"], instrument=is_inst, active=True), note
        if not P.au_installed(x["au"]):
            what = ", an instrument" if is_inst else ""      # no stand-in can sound like someone else's synth
            return f"{x['name']} (AU {uid}{what}: not installed on this computer)", None
    return dict(au=x["au"], state=x["state"], name=x["name"], active=True), None


def ab_diff(a, b):
    """What differs between two packages saved one change apart (the A/B way to find where a value is kept): the
    records only one has, and for records both have, each run of changed bytes as (offset in the payload, old bytes,
    new bytes). -> list of dicts {key, what, offset, old, new} in record order. Reads only."""
    ra = _keyed(Reader(Path(a).expanduser().resolve()).recs)
    rb = _keyed(Reader(Path(b).expanduser().resolve()).recs)
    out = []
    for k in list(ra) + [k for k in rb if k not in ra]:
        x, y = ra.get(k), rb.get(k)
        if x is None or y is None:
            out.append(dict(key=k, what="only in B" if x is None else "only in A", offset=None, old=None, new=None))
            continue
        if x.data == y.data:
            continue
        if len(x.data) != len(y.data):
            out.append(dict(key=k, what=f"length {len(x.data)} -> {len(y.data)}", offset=None, old=None, new=None))
        n, o = min(len(x.data), len(y.data)), 0
        while o < n:
            if x.data[o] == y.data[o]:
                o += 1
                continue
            s = o
            while o < n and x.data[o] != y.data[o]:
                o += 1
            out.append(dict(key=k, what="changed", offset=s, old=x.data[s:o], new=y.data[s:o]))
    return out
