"""Import a Live set (.als) into a NEW HypnoDAW session folder. The Live project is only read.

    hypnomix als2ardour SET.als OUTDIR [--sr 48000]

OUTDIR becomes the session folder (it must not exist yet, or be empty, and must not be inside the Live project);
the session takes OUTDIR's name: OUTDIR/<name>.ardour, the audio in OUTDIR/interchange/<name>/audiofiles, MIDI in
.../midifiles, and IMPORT-REPORT.md next to the .ardour file listing everything that was NOT carried.

The session is built in a hidden temporary folder next to OUTDIR (inside it, when OUTDIR is an empty folder you made)
and moved into place only when it is complete, so a
failure (a damaged set, a full disk, Ctrl-C) never leaves a half-made session: OUTDIR is then not created and you can
simply run it again. Only real audio files are copied (the file's own container is checked, never just its name), and
a sample that lives outside the Live project folder is listed in the report.

What is carried
  tracks      name, order, colour (Live's 70-colour palette), fader, pan, mute (track switched off), solo, and
              their automation (volume, pan, track on/off); audio tracks are stereo, like Live's
  audio clips the Arrangement's main lane as regions: position, length, start in the file, clip gain, fades
              (Live's ~3 ms edge fades included), clip switched off -> region muted, looped clips unrolled into one
              region per pass, a clip volume envelope -> the region's gain envelope
  audio files COPIED into interchange/<name>/audiofiles (split into one mono file per channel, as HypnoDAW's own
              import does; a file at another sample rate is resampled). Nothing points back into the Live project
  warping     a clip whose warp markers make one straight line plays at one speed: at the set's own tempo it is
              carried exactly; at another speed it is carried as a stretched copy (Rubber Band, pitch kept), and
              said so. Clips with real warp markers (the timing bends between markers) still play along the straight
              line from their first to last marker (and are listed with how far that drifts from what Live plays),
              while storing the markers as an editable <WarpMap> proposal in frames of the original source (not
              rendered on load; apply the warp map in HypnoDAW to hear the bends)
  MIDI clips  notes (one .mid file per clip, loops unrolled); the instrument is not carried
  groups      a Live group becomes a HypnoDAW route group of its tracks, and a bus (its children feed it) when the
              group has devices, a fader, pan, sends or automation of its own; otherwise its tracks feed the
              master (or the group above) directly
  returns     buses, with an aux send from every track that sends to them at the same level (pre/post as Live)
  devices     EQ Eight, Glue Compressor, Saturator, Utility and Limiter, on tracks, groups, returns and the Main
              track, as ACE EQ, ACE Compressor (stereo), Hypnomix Saturator, Utility and Limiter with their
              settings, in their place in the chain; what a
              plug-in cannot do is listed with it, and a device it cannot be (EQ Eight in M/S, a keyed Glue, another
              Saturator curve) is not carried (`als_devices.py`)
  tempo       the set's tempo and time signature; tempo automation as tempo points: steps exactly, and a ramp as a
              run of small constant steps (a quarter of a beat each) that are exact in time at every step, so the
              tempo map agrees with itself and a MIDI region placed in beats lands where Live plays it, to within
              the (tiny) amount the report states. Audio regions are placed in seconds exactly as Live plays them

What is NOT carried (all listed in IMPORT-REPORT.md): every other device and plug-in (never guessed: each track's
Live devices are listed), take lanes, Session-view clips, warp maps whose segments fall outside 0.25x..4x or run
backwards, device automation, MIDI instruments, and the
Live features that change what you hear and have no equivalent here: a clip's transpose (Transpose / Detune), the
Re-Pitch warp mode (speed and pitch together), track delay, split stereo pan, clip grooves, the crossfader's A / B
assignment, fade curve shapes and crossfades, MIDI note probability and controller envelopes, time-signature changes,
and locators.
"""
import argparse
import concurrent.futures
import errno
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import uuid
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.core import atomic, netpath, tools

SCPS = 282240000                 # Ardour superclock ticks per second
TICKS = 1920                     # Ardour ticks per beat
LIVE_EARLY = -1e6                # Live's "before the song" automation event time (-63072000)
SEND_OFF = 0.000316228 * 1.01    # Live's send minimum (-70 dB) = off
DEFAULT_FADE = 0.003             # Live's default clip-edge fade (as `hypnomix render` plays it)
RAMP_STEP = 0.25                 # a tempo ramp is written as constant steps this many beats long ...
RAMP_MAX_STEPS = 400             # ... at most this many per ramp (a very long ramp gets longer steps)
NAME_BYTES = 100                 # the longest file name stem we write (file systems stop at 255 bytes, with the suffixes)
TRACK_NAME_CHARS = 80            # the longest track / group name here (the report shows the full Live name)

# Live's 70 clip / track colours (Color index -> RGB), Live 10 to 12
LIVE_COLOURS = [
    0xFF94A6, 0xFFA529, 0xCC9927, 0xF7F47C, 0xBFFB00, 0x1AFF2F, 0x25FFA8, 0x5CFFE8, 0x8BC5FF, 0x5480E4,
    0x92A7FF, 0xD86CE4, 0xE553A0, 0xFFFFFF, 0xFF3636, 0xF66C03, 0x99724B, 0xFFF034, 0x87FF67, 0x3DC300,
    0x00BFAF, 0x19E9FF, 0x10A4EE, 0x007DC0, 0x886CE4, 0xB677C6, 0xFF39D4, 0xD0D0D0, 0xE2675A, 0xFFA374,
    0xD3AD71, 0xEDFFAE, 0xD2E498, 0xBAD074, 0x9BC48D, 0xD4FDE1, 0xCDF1F8, 0xB9C1E3, 0xCDBBE4, 0xAE98E5,
    0xE5DCE1, 0xA9A9A9, 0xC6928B, 0xB78256, 0x99836A, 0xBFBA69, 0xA6BE00, 0x7DB04D, 0x88C2BA, 0x9BB3C4,
    0x85A5C2, 0x8393CC, 0xA595B5, 0xBF9FBE, 0xBC7196, 0x7B7B7B, 0xAF3333, 0xA95131, 0x724F41, 0xDBC300,
    0x85961F, 0x539F31, 0x0A9C8E, 0x236384, 0x1A2F96, 0x2F52A2, 0x624BAD, 0xA34BAD, 0xCC2E6E, 0x3C3C3C,
]
DEVICE_NAMES = {
    "Eq8": "EQ Eight", "Compressor2": "Compressor", "GlueCompressor": "Glue Compressor", "StereoGain": "Utility",
    "MultibandDynamics": "Multiband Dynamics", "AutoFilter": "Auto Filter", "AutoFilter2": "Auto Filter", "Reverb": "Reverb", "Delay": "Delay",
    "FilterDelay": "Filter Delay", "Saturator": "Saturator", "Limiter": "Limiter", "Gate": "Gate",
    "AudioEffectGroupDevice": "Audio Effect Rack", "InstrumentGroupDevice": "Instrument Rack",
    "DrumGroupDevice": "Drum Rack", "MidiEffectGroupDevice": "MIDI Effect Rack", "OriginalSimpler": "Simpler",
    "MultiSampler": "Sampler", "MidiPitcher": "Pitch", "MidiVelocity": "Velocity", "Tuner": "Tuner",
    "Echo": "Echo", "Chorus2": "Chorus-Ensemble", "Drift": "Drift", "InstrumentVector": "Wavetable",
    "Operator": "Operator", "UltraAnalog": "Analog", "Collision": "Collision", "StringStudio": "Tension",
    "LoungeLizard": "Electric", "InstrumentMeld": "Meld",
    "PhaserNew": "Phaser-Flanger", "Redux2": "Redux", "DrumBuss": "Drum Buss", "Pedal": "Pedal", "Amp": "Amp",
    "Cabinet": "Cabinet", "Overdrive": "Overdrive", "Vinyl": "Vinyl Distortion", "Erosion": "Erosion",
    "ChannelEq": "Channel EQ", "SpectralTime": "Spectral Time", "Hybrid": "Hybrid Reverb", "Shifter": "Shifter",
    "Roar": "Roar", "Transmute": "Transmute", "Corpus": "Corpus", "Resonator": "Resonators",
}


# ---------------------------------------------------------------- Live XML helpers
def _v(el, path, cast=str, default=None):
    e = el.find(path) if el is not None else None
    if e is None or e.get("Value") is None:
        return default
    try:
        x = cast(e.get("Value"))
    except ValueError:
        return default
    if isinstance(x, float) and not math.isfinite(x):          # "nan" / "inf" in a damaged set: as if it were not there
        return default
    return x


def _true(x):
    return str(x).lower() == "true"


def _f(x, default=0.0):
    """A float from an attribute, or `default` when it is missing, damaged or not a finite number."""
    try:
        y = float(x)
    except (TypeError, ValueError):
        return default
    return y if math.isfinite(y) else default


METER_DENOMINATORS = (1, 2, 4, 8, 16, 32, 64)
LIVE_METER_CODES = 99 * len(METER_DENOMINATORS)     # Live keeps a meter as (numerator - 1) + 99 * log2(denominator)
MAX_SONG_BEATS = 1e6                # a clip or loop end past this (139 hours at 120 BPM) is a damaged number
FILLER_START_SLACK = 1e-3           # seconds: a region is on a sample, so the first filler region can start a
                                    # fraction of a sample before its marker; the song's own start bars earlier


def _live_meter(code):
    """Live's one-number time signature -> (numerator, denominator), or None for a number that is not one (a damaged
    set: a negative code gives a fraction for a denominator, a huge one a power of two no float holds)."""
    try:
        code = int(code)
    except (TypeError, ValueError, OverflowError):
        return None
    if not 0 <= code < LIVE_METER_CODES:
        return None
    return code % 99 + 1, 2 ** (code // 99)


def _valid_meter(num, den):
    """A time signature the session can hold, else 4/4: a bar of no beats (0/4, 4/0) divides by zero wherever a bar
    number is worked out."""
    try:
        n, d = int(num), int(den)
    except (TypeError, ValueError, OverflowError):
        return 4, 4
    return (n, d) if 1 <= n <= 99 and d in METER_DENOMINATORS else (4, 4)


def _is_file(p):
    """`Path.is_file()` that answers False for a path the system will not even look at (a name longer than it takes,
    a NUL in it): to an import that is one more missing file, not the end of the import."""
    try:
        return p is not None and Path(p).is_file()
    except (OSError, ValueError):
        return False


def device_label(d):
    user = _v(d, "./UserName", str, "")
    if user:
        return user
    for p in ("./PluginDesc//PlugName", "./PluginDesc//Name"):
        n = _v(d, p, str, "")
        if n:
            maker = _v(d, "./PluginDesc//Manufacturer", str, "")
            kind = {"AuPluginDevice": "AU", "PluginDevice": "VST"}.get(d.tag, "plug-in")
            return f"{n} ({kind}{', ' + maker if maker else ''})"
    if d.tag.startswith("MxDevice"):
        path = _v(d, ".//PatchSlot//Path", str, "") or _v(d, ".//PatchSlot//RelativePath", str, "")
        return f"{Path(path).stem} (Max device)" if path else "Max device"
    return DEVICE_NAMES.get(d.tag, d.tag)


def device_cells(tr):
    """The track table's device column: each Live device, and what a carried one became ("EQ Eight -> ACE EQ")."""
    ents = tr.get("device_entries") or []
    if len(ents) != len(tr.get("devices") or []):
        return list(tr.get("devices") or [])
    return [f"{lab} -> {e['to']}" if e["carried"] else lab for lab, e in zip(tr["devices"], ents)]


def _join_names(names):
    names = list(names)
    if len(names) <= 1:
        return names[0] if names else ""
    return ", ".join(names[:-1]) + " and " + names[-1]


def _carried_device_names():
    from hypnomix.project import als_devices as AD
    return [name for name, _ in AD.CARRIERS.values()]


def device_section(song):
    """IMPORT-REPORT.md's "Devices carried" section: per route, each carried device with its settings and what was
    left out, and the stock devices that could not be carried and why."""
    rows = [("Master (Main track)", song.get("main_entries") or [])] + \
        [(tr["name"], tr.get("device_entries") or []) for tr in song["tracks"]]
    out, plug = [], []
    for name, ents in rows:
        for e in ents:
            if e.get("kind") == "plugin":
                plug.append(f"- **{name}**: {e['label']} -> " + (f"carried: {e['summary']}" if e["carried"]
                            else "NOT carried, rebuild by hand: " + "; ".join(e["notes"])))
                plug += [f"  - {x}" for x in e["notes"]] if e["carried"] else []
            elif e["carried"]:
                out.append(f"- **{name}**: {e['label']} -> {e['to']} ({e['summary']})")
                out += [f"  - {x}" for x in e["notes"]]
            elif e.get("why"):
                out.append(f"- **{name}**: {e['label']} NOT carried: " + "; ".join(e["notes"]))
    res = []
    if out:
        from hypnomix.project import als_devices as AD
        live = _join_names(_carried_device_names())
        studio = _join_names(AD.PLUGINS.keys())
        res += ["## Devices carried", "",
                f"{live} come across as HypnoDAW's {studio}, in the same place in the chain, with their settings. "
                "Close to Live, not the same sound: compare by ear. What a plug-in could not take is listed under it.",
                "", *out, ""]
    if plug:
        res += ["## Plug-ins carried", "",
                "Each third-party VST3 or AU plug-in that is installed on this computer is loaded as the same plug-in "
                "on the same track, in the same place in the chain, with the state Live saved in the set (switched off "
                "stays switched off). One that is not installed here, or whose saved state could not be read, is "
                "listed as not carried. VST2 plug-ins are not loaded. A plug-in's parameter automation is not carried.",
                "", *plug, ""]
    return res


def devices(t):
    chain = t.find("./DeviceChain/DeviceChain/Devices")
    out = []
    for d in (list(chain) if chain is not None else []):
        on = _v(d, "./On/Manual", _true, True)
        out.append(device_label(d) + ("" if on else " (off)"))
    return out


def events(env):
    ev = env.find("./Automation/Events")
    pts = []
    for e in (list(ev) if ev is not None else []):
        if e.get("Value") is None or e.get("Time") is None:
            continue
        val = e.get("Value")
        try:
            val = (1.0 if val == "true" else 0.0) if val in ("true", "false") else float(val)
            tm = float(e.get("Time"))
        except ValueError:
            continue
        if not (math.isfinite(val) and math.isfinite(tm)):     # a damaged point is left out, never written as "nan"
            continue
        pts.append((max(0.0, tm) if tm > LIVE_EARLY else 0.0, val))
    return pts


def targets(el, ids):
    """{AutomationTarget id: label} for the mixer parameters we carry."""
    return {i.get("Id"): lab for lab, i in ids if i is not None and i.get("Id")}


def _valid_bpm(val, default=120.0):
    if val is None or isinstance(val, bool):
        return default
    try:
        v = float(val)
    except (TypeError, ValueError, OverflowError):
        return default
    return v if (math.isfinite(v) and 1.0 <= v <= 999.0) else default


class Tempo:
    """Live's tempo over beats: [(beat, bpm)] with Live's straight lines between points (a pair of points at one
    beat is a step). Beats -> seconds exactly, by integrating."""

    def __init__(self, bpm, points=None):
        bpm = _valid_bpm(bpm, 120.0)
        pts = sorted(points or [], key=lambda p: p[0])      # stable: a step is two points at one beat
        pts = [(b, v) for b, v in pts if math.isfinite(b) and math.isfinite(v) and 1.0 <= v <= 999.0]
        if not pts:
            pts = [(0.0, bpm)]
        if pts[0][0] > 0:
            pts.insert(0, (0.0, pts[0][1]))
        self.pts = pts
        self._beats = [b for b, _ in pts]
        self.bpm = [v for b, v in pts if b <= 0][-1]
        self.ramps = [(a, b) for a, b in zip(pts, pts[1:]) if b[0] > a[0] and abs(b[1] - a[1]) > 1e-6]
        self.steps = [b for a, b in zip(pts, pts[1:]) if b[0] == a[0] and abs(b[1] - a[1]) > 1e-6]
        self._cum = [0.0]
        for a, b in zip(pts, pts[1:]):
            self._cum.append(self._cum[-1] + self._seg(a, b, b[0]))

    @staticmethod
    def _seg(a, b, x):
        """Seconds from a[0] to beat x (<= b[0]) on the line a -> b."""
        db = x - a[0]
        if db <= 0:
            return 0.0
        if b[0] <= a[0] or abs(b[1] - a[1]) < 1e-9:
            return db * 60.0 / a[1]
        m = (b[1] - a[1]) / (b[0] - a[0])
        return 60.0 / m * math.log((a[1] + m * db) / a[1])

    @property
    def constant(self):
        return not self.ramps and not self.steps

    def seconds(self, beat):
        pts = self.pts
        import bisect
        i = max(0, bisect.bisect_right(self._beats, beat) - 1)   # the last point at or before `beat` (fast for many)
        if i == len(pts) - 1:
            return self._cum[i] + (beat - pts[i][0]) * 60.0 / pts[i][1]
        return self._cum[i] + self._seg(pts[i], pts[i + 1], beat)

    def bpm_at(self, beat):
        pts = self.pts
        for a, b in zip(pts, pts[1:]):
            if a[0] <= beat < b[0]:
                return a[1] + (b[1] - a[1]) * (beat - a[0]) / (b[0] - a[0])
        return pts[-1][1]

    def segments(self, step=RAMP_STEP, max_steps=RAMP_MAX_STEPS):
        """The map as constant-tempo segments [(beat, bpm)], each holding until the next one (the last for ever): what a
        tempo map of constant tempos can say. A step stays a step. A ramp becomes small steps whose tempo is chosen so
        that the time across each one is exactly Live's (the integral), so the written map agrees with itself at every
        step and nothing downstream (a MIDI region placed in beats) can drift."""
        out = []

        def put(beat, bpm):
            if out and out[-1][0] == beat:
                out[-1] = (beat, bpm)                      # two points at one beat: the later one rules
            elif not out or abs(out[-1][1] - bpm) > 1e-7 * max(1.0, bpm):
                out.append((beat, bpm))
        pts = self.pts
        for a, b in zip(pts, pts[1:]):
            if b[0] <= a[0]:
                continue
            if abs(b[1] - a[1]) <= 1e-6:
                put(a[0], a[1])
                continue
            n = max(1, min(max_steps, int(math.ceil((b[0] - a[0]) / step))))
            xs = sorted({round((a[0] + (b[0] - a[0]) * k / n) * TICKS) / TICKS for k in range(n + 1)})   # on the tick grid
            for x0, x1 in zip(xs, xs[1:]):
                dt = self.seconds(x1) - self.seconds(x0)
                put(x0, 60.0 * (x1 - x0) / dt if dt > 0 else a[1])
        put(pts[-1][0], pts[-1][1])
        return out

    def ramp_error(self, segs=None):
        """The most (in milliseconds) the stepped map can differ from Live's smooth ramps anywhere (0 with no ramp)."""
        if not self.ramps:
            return 0.0
        segs = segs or self.segments()
        worst, ramps, i = 0.0, sorted(self.ramps, key=lambda r: r[0][0]), 0
        for (b0, v0), nxt in zip(segs, segs[1:] + [None]):
            if nxt is None:
                break
            while i < len(ramps) and ramps[i][1][0] <= b0:     # ramps that end before this step: done with them
                i += 1
            for a, b in ramps[i:]:                             # only the ramps this step overlaps (both are sorted)
                if a[0] >= nxt[0]:
                    break
                lo, hi = max(a[0], b0), min(b[0], nxt[0])
                for j in range(1, 8):
                    x = lo + (hi - lo) * j / 8 if hi > lo else None
                    if x is not None:
                        worst = max(worst, abs(self.seconds(b0) + (x - b0) * 60.0 / v0 - self.seconds(x)) * 1000)
        return worst


# ---------------------------------------------------------------- reading the set
MAX_SET_ELEMENTS = 10_000_000       # elements in a set's XML (a big real set has a few million)


class XMLRefused(ValueError):
    """A project's XML declares a DTD or entities, or has too many elements: refused while parsing."""


def parse_xml(raw, max_elements=None):
    """Parse a project's XML, whatever its encoding, with expat itself: a DTD or an entity declaration is refused by
    the parser (a byte search would miss UTF-16), so no entity is ever expanded; past `max_elements` elements it
    stops. -> the root element (an ElementTree Element, as ET.fromstring gives)."""
    import pyexpat
    tb, count = ET.TreeBuilder(), [0]
    parser = pyexpat.ParserCreate()
    parser.buffer_text = True

    def refuse(*_a):
        raise XMLRefused("it declares a DTD or entities, which a project file never has")

    def start(tag, attrs):
        count[0] += 1
        if max_elements and count[0] > max_elements:
            raise XMLRefused(f"it has more than {max_elements} elements")
        tb.start(tag, attrs)
    parser.StartDoctypeDeclHandler = refuse
    parser.EntityDeclHandler = refuse
    parser.StartElementHandler = start
    parser.EndElementHandler = tb.end
    parser.CharacterDataHandler = tb.data
    try:
        for k in range(0, len(raw), 1 << 20):
            parser.Parse(raw[k:k + (1 << 20)], False)
        parser.Parse(b"", True)
    except pyexpat.ExpatError as e:
        raise ET.ParseError(str(e)) from e
    return tb.close()


def load_xml(path):
    """The set's XML root: Live writes gzip; a plain-XML .als is read too (both under the same size cap). Anything
    else stops with a message. A set saved by a later Live than HypnoMix has been tested with prints one warning line,
    as every reader does (it is only read here, so it is never refused)."""
    from hypnomix.core.gz import CAP, read_gz
    try:
        with open(path, "rb") as fh:
            gz = fh.read(2) == b"\x1f\x8b"
        if gz:
            raw = read_gz(path)                                     # a size cap on what it unpacks to
        else:
            if os.path.getsize(path) > CAP:                         # the same cap for plain XML, before reading it
                raise ValueError(f"this file is larger than {CAP >> 30} GB: it is not a project HypnoMix will open")
            raw = Path(path).read_bytes()
        root = parse_xml(raw, MAX_SET_ELEMENTS)                     # a DTD or entities are refused while parsing
    except (OSError, EOFError, ValueError, ET.ParseError) as e:
        raise SystemExit(f"{path}: not a readable Live set ({e})")
    if root.tag != "Ableton":
        raise SystemExit(f"{path}: not a Live set (top element <{root.tag}>)")
    from hypnomix.session import liveversion as LV
    LV.warn_read(root)
    return root


def read_set(path):
    """The set as plain data for the writer: tempo, time signature, tracks (main lane clips only), master."""
    path = Path(path).expanduser().resolve()
    root = load_xml(path)
    main = root.find(".//MainTrack")
    if main is None:
        main = root.find(".//MasterTrack")
    tempo_el = main.find(".//Mixer/Tempo") if main is not None else None
    raw_bpm = _v(tempo_el, "./Manual", float, None)
    if raw_bpm is None or not (math.isfinite(raw_bpm) and 1.0 <= raw_bpm <= 999.0):
        raw_bpm = _v(root, ".//Tempo/Manual", float, 120.0)
    bpm = _valid_bpm(raw_bpm, 120.0)
    ts = _live_meter(_v(main, ".//Mixer/TimeSignature/Manual", int, None)) if main is not None else None
    if ts is not None:
        num, den = ts
    else:
        num = _v(root, ".//TimeSignatures/RemoteableTimeSignature/Numerator", int, 4)
        den = _v(root, ".//TimeSignatures/RemoteableTimeSignature/Denominator", int, 4)
    num, den = _valid_meter(num, den)
    tpts = []
    if main is not None and tempo_el is not None:
        tid = tempo_el.find("./AutomationTarget")
        for env in main.findall("./AutomationEnvelopes/Envelopes/AutomationEnvelope"):
            if tid is not None and _v(env, "./EnvelopeTarget/PointeeId") == tid.get("Id"):
                tpts = events(env)
    tempo = Tempo(bpm, tpts)
    from hypnomix.session import liveversion as LV
    ver = LV.version_of(root)
    tp_el = root.find("./LiveSet/Transport")
    lp_el = root.find("./LiveSet/Loop")
    loop_on = _v(tp_el, "./LoopOn", _true, False) if tp_el is not None else False
    loop_start = _v(tp_el, "./LoopStart", float, 0.0) if tp_el is not None else 0.0
    loop_len = _v(tp_el, "./LoopLength", float, None) if tp_el is not None else None
    tp_out = _v(tp_el, "./OutMarker", float, None) if tp_el is not None else None
    loop_end = (loop_start + loop_len) if loop_len is not None else (
        tp_out if tp_out is not None else _v(tp_el, "./LoopEnd", float, loop_start)
    )
    if lp_el is not None:
        loop_on = _v(lp_el, "./LoopOn", _true, loop_on)
        loop_start = _v(lp_el, "./LoopStart", float, loop_start)
        lp_end = _v(lp_el, "./LoopEnd", float, None)
        lp_len = _v(lp_el, "./LoopLength", float, None)
        lp_out = _v(lp_el, "./OutMarker", float, None)
        if lp_end is not None:
            loop_end = lp_end
        elif lp_len is not None:
            loop_end = loop_start + lp_len
        elif lp_out is not None:
            loop_end = lp_out
    song = dict(path=path, name=path.stem, tempo=tempo, num=num, den=den, tracks=[], warnings=[], root=root,
                live=ver[3] if ver else None, live_major=ver[0] if ver else None,
                meter_changes=meter_changes(main, num, den),
                locators=locators(root),
                loop_on=bool(loop_on), loop_start=float(loop_start or 0.0), loop_end=float(loop_end or 0.0))
    song["main"] = mixer(main, "Main") if main is not None else mixer(None, "Main")
    song["groove_amount"] = _v(main, "./DeviceChain/Mixer/GlobalGrooveAmount/Manual", float, 100.0) if main is not None else 100.0
    song["crossfader"] = _v(main, "./DeviceChain/Mixer/CrossFade/Manual", float, 0.0) if main is not None else 0.0
    song["grooves"] = {g.get("Id"): (_v(g, "./Name", str, "") or "groove",
                                     any(_v(g, f"./{k}", float, 0.0) > 0 for k in ("TimingAmount", "RandomAmount", "VelocityAmount",
                                                                                   "QuantizationAmount")))
                       for g in root.findall(".//GroovePool/Grooves/Groove")}
    sends_pre = [_true(e.get("Value")) for e in root.findall(".//SendsPre/SendPreBool")]
    tracks_el = root.find("./LiveSet/Tracks")
    tracks_el = list(tracks_el) if tracks_el is not None else []
    returns = [t for t in tracks_el if t.tag == "ReturnTrack"]
    for i, t in enumerate(tracks_el):
        kind = {"AudioTrack": "audio", "MidiTrack": "midi", "GroupTrack": "group", "ReturnTrack": "return"}.get(t.tag)
        if kind is None:
            continue
        name = _v(t, "./Name/EffectiveName", str, "") or f"Track {i + 1}"
        tr = mixer(t, name)
        tr.update(kind=kind, live_id=t.get("Id"), group=_v(t, "./TrackGroupId", str, "-1"),
                  colour=_v(t, "./Color", int, None), devices=devices(t), el=t, delay=track_delay(t),
                  output=_v(t, "./DeviceChain/AudioOutputRouting/Target", str, "") or
                  _v(t, "./DeviceChain/MidiOutputRouting/Target", str, ""))
        if kind == "group":
            unfolded = _v(t, "./TrackUnfolded", _true, None)
            if unfolded is None:
                unfolded = _v(t, ".//TrackUnfolded", _true, True)
            tr["folded"] = not unfolded
        tr["return_index"] = returns.index(t) if t in returns else None
        for s in tr["sends"]:
            s["pre"] = sends_pre[s["index"]] if s["index"] < len(sends_pre) else False
        if kind == "audio":
            lane = t.find("./DeviceChain/MainSequencer/Sample/ArrangerAutomation/Events")
            tr["clips"] = [c for c in (list(lane) if lane is not None else []) if c.tag == "AudioClip"]
        elif kind == "midi":
            lane = t.find("./DeviceChain/MainSequencer/ClipTimeable/ArrangerAutomation/Events")
            tr["clips"] = [c for c in (list(lane) if lane is not None else []) if c.tag == "MidiClip"]
        else:
            tr["clips"] = []
        tr["take_lanes"] = sum(len(tl.findall(".//AudioClip")) + len(tl.findall(".//MidiClip"))
                               for tl in t.findall("./TakeLanes/TakeLanes/TakeLane"))
        tr["session_clips"] = sum(1 for cs in t.findall(".//ClipSlotList/ClipSlot")
                                  if cs.find(".//AudioClip") is not None or cs.find(".//MidiClip") is not None)
        song["tracks"].append(tr)
    return song


def meter_changes(main, num, den):
    """Time-signature changes of the arrangement: [(beat, numerator, denominator)] after the first meter (the only one
    the session gets)."""
    tid = main.find("./DeviceChain/Mixer/TimeSignature/AutomationTarget") if main is not None else None
    if tid is None or not tid.get("Id"):
        return []
    out, cur = [], (num, den)
    for env in main.findall("./AutomationEnvelopes/Envelopes/AutomationEnvelope"):
        if _v(env, "./EnvelopeTarget/PointeeId") != tid.get("Id"):
            continue
        for b, v in sorted(events(env), key=lambda p: p[0]):
            m = _live_meter(v)
            if m is None:                           # not a meter Live writes: a damaged point, left out
                continue
            if m != cur:
                out.append((b, m[0], m[1]))
                cur = m
    return out


def locators(root):
    """The set's locators [(beat, name)] in time order."""
    out = []
    for l in root.findall("./LiveSet/Locators/Locators/Locator"):
        b = _v(l, "./Time", float, None)
        if b is not None:
            out.append((b, _v(l, "./Name", str, "") or ""))
    return sorted(out)


def track_delay(t):
    """(value, in samples?) of a track's delay compensation, or None when it is zero."""
    v = _v(t, "./TrackDelay/Value", float, 0.0)
    return (v, _v(t, "./TrackDelay/IsValueSampleBased", _true, False)) if v else None


def mixer(t, name):
    """Fader, pan, on/off, solo, sends and the automation of each, from a Live track (or the main track)."""
    m = t.find("./DeviceChain/Mixer") if t is not None else None
    out = dict(name=name, volume=1.0, pan=0.0, muted=False, solo=False, sends=[], auto={}, other_auto=[],
               split_pan=None, xfade=None)
    if m is None:
        return out
    out["volume"] = _v(m, "./Volume/Manual", float, 1.0)
    out["pan"] = _v(m, "./Pan/Manual", float, 0.0)
    out["muted"] = not _v(m, "./Speaker/Manual", _true, True)
    out["solo"] = _v(m, "./SoloSink", _true, False) or _v(m, "./Solo/Manual", _true, False) or False
    if _v(m, "./PanMode", int, 0) == 1:                      # split stereo pan: left and right panned on their own
        out["split_pan"] = (_v(m, "./SplitStereoPanL/Manual", float, -1.0), _v(m, "./SplitStereoPanR/Manual", float, 1.0))
    out["xfade"] = {0: "A", 2: "B"}.get(_v(m, "./CrossFadeState/Manual", int, 1))       # the crossfader's A / B side
    ids = [("volume", m.find("./Volume/AutomationTarget")), ("pan", m.find("./Pan/AutomationTarget")),
           ("speaker", m.find("./Speaker/AutomationTarget"))]
    mods = {}
    vm = m.find("./Volume/ModulationTarget")
    if vm is not None:
        mods[vm.get("Id")] = "volume"
    for i, h in enumerate(m.findall("./Sends/TrackSendHolder")):
        val = _v(h, "./Send/Manual", float, 0.0)
        out["sends"].append(dict(index=i, value=val, auto=None))
        ids.append((f"send{i}", h.find("./Send/AutomationTarget")))
    tg = targets(m, ids)
    out["volume_mod"] = mods
    for env in t.findall("./AutomationEnvelopes/Envelopes/AutomationEnvelope"):
        pid = _v(env, "./EnvelopeTarget/PointeeId")
        pts = events(env)
        if pid in tg and pts:
            lab = tg[pid]
            if lab.startswith("send"):
                out["sends"][int(lab[4:])]["auto"] = pts
            else:
                out["auto"][lab] = pts
        elif pts:
            out["other_auto"].append(pid)
            out.setdefault("other_auto_pts", {})[pid] = pts
    settle_automated_parameters(t, out.get("other_auto_pts") or {})
    return out


def mean_of_points(pts):
    """The time-weighted mean of an automation lane (straight lines between its points, from its first point to its
    last): where the parameter sits on average over the song."""
    pts = sorted(pts)
    if len(pts) < 2:
        return pts[0][1] if pts else None
    total = span = 0.0
    for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
        if t1 > t0:
            total += (v0 + v1) / 2.0 * (t1 - t0)
            span += t1 - t0
    return total / span if span > 0 else pts[-1][1]


def settle_automated_parameters(t, lanes):
    """A device parameter that has an automation lane which is not carried plays the LANE in Live, not its knob
    (the knob's own value is only what it shows when automation is off). So the plug-in the device becomes would
    start from a value Live never plays: a reverb throw lane that sits at 0 with short pushes would be carried as
    its knob, 48% wet, all song long. Until the lane itself is carried, the parameter's knob value in the (in-memory)
    device is replaced by the lane's time-weighted mean, so the plug-in keeps the level the lane averages. On/off
    switches are left as they are. `lanes` is {automation target id: [(time, value)]}."""
    devs = t.find("./DeviceChain/DeviceChain/Devices") if t is not None else None
    if devs is None or not lanes or os.environ.get("HYPNOMIX_IMPORT_KNOBS") == "1":      # =1: the way back, knobs as before
        return
    for el in devs.iter():
        tg = el.find("./AutomationTarget")
        man = el.find("./Manual")
        if tg is None or man is None or tg.get("Id") not in lanes:
            continue
        if el.tag in ("On", "IsOn", "Speaker") or man.get("Value") in ("true", "false"):
            continue
        m = mean_of_points(lanes[tg.get("Id")])
        if m is not None and math.isfinite(m):
            man.set("Value", repr(float(m)))


# ---------------------------------------------------------------- clips -> pieces
def warp_line(markers):
    """(constant, slope sec/beat, b0, s0, worst ms off the first-to-last line)."""
    (b0, s0), (b1, s1) = markers[0], markers[-1]
    slope = (s1 - s0) / (b1 - b0) if b1 != b0 else 0.0
    worst = 0.0
    for b, s in markers[1:-1]:
        worst = max(worst, abs(s0 + (b - b0) * slope - s) * 1000)
    slopes = [(y1 - y0) / (x1 - x0) for (x0, y0), (x1, y1) in zip(markers, markers[1:]) if x1 != x0]
    constant = all(abs(sl - slope) <= 1e-6 * max(1.0, abs(slope)) for sl in slopes)
    return constant, slope, b0, s0, worst


def warp_interp(markers, beat):
    """Piecewise linear interpolation/extrapolation of Ableton WarpMarkers [(beat, sec)] -> source seconds."""
    if not markers:
        return 0.0
    if len(markers) == 1:
        return markers[0][1]
    if beat <= markers[0][0]:
        (b0, s0), (b1, s1) = markers[0], markers[1]
        return s0 + (beat - b0) * (s1 - s0) / (b1 - b0) if b1 != b0 else s0
    for (b0, s0), (b1, s1) in zip(markers, markers[1:]):
        if beat <= b1:
            return s0 + (beat - b0) * (s1 - s0) / (b1 - b0) if b1 != b0 else s0
    (b0, s0), (b1, s1) = markers[-2], markers[-1]
    return s1 + (beat - b1) * (s1 - s0) / (b1 - b0) if b1 != b0 else s1


def _local_warp_slope(markers, beat):
    """Local source-seconds-per-beat slope of WarpMarkers at `beat`."""
    if len(markers) < 2:
        return 0.0
    if beat <= markers[0][0]:
        (b0, s0), (b1, s1) = markers[0], markers[1]
        return (s1 - s0) / (b1 - b0) if b1 != b0 else 0.0
    for (b0, s0), (b1, s1) in zip(markers, markers[1:]):
        if beat <= b1:
            return (s1 - s0) / (b1 - b0) if b1 != b0 else 0.0
    (b0, s0), (b1, s1) = markers[-2], markers[-1]
    return (s1 - s0) / (b1 - b0) if b1 != b0 else 0.0


def warp_span_metrics(markers, tempo, start_pos, span_beats, start_beat):
    """Evaluate Ableton WarpMarkers against `tempo` over ONLY the clip's played beat span
    `[start_pos, start_pos + span_beats]` (timeline `[start_beat, start_beat + span_beats]`).
    Returns `(constant, rate, worst_ms)` where `rate` is source seconds per timeline second."""
    end_pos = start_pos + span_beats
    src0 = warp_interp(markers, start_pos)
    src1 = warp_interp(markers, end_pos)
    tl0 = tempo.seconds(start_beat)
    tl1 = tempo.seconds(start_beat + span_beats)
    dt_total = tl1 - tl0
    if dt_total <= 1e-9 or span_beats <= 1e-9:
        spb = 60.0 / tempo.bpm_at(start_beat)
        sl = _local_warp_slope(markers, start_pos)
        r = sl / spb if spb > 0 else 1.0
        return True, (1.0 if abs(r - 1.0) <= 1e-3 else r), 0.0
    rate = (src1 - src0) / dt_total
    bps = {start_pos, end_pos}
    for wb, _ in markers:
        if start_pos + 1e-6 < wb < end_pos - 1e-6:
            bps.add(wb)
    for tb, _ in (tempo.pts or ()):
        cb = start_pos + (tb - start_beat)
        if start_pos + 1e-6 < cb < end_pos - 1e-6:
            bps.add(cb)
    bps = sorted(bps)
    worst_ms = 0.0
    seg_rates = []
    for b in bps[1:-1]:
        s_act = warp_interp(markers, b)
        dt = tempo.seconds(start_beat + (b - start_pos)) - tl0
        s_lin = src0 + dt * rate
        worst_ms = max(worst_ms, abs(s_lin - s_act) * 1000.0)
    for b0, b1 in zip(bps, bps[1:]):
        ds = warp_interp(markers, b1) - warp_interp(markers, b0)
        dt = tempo.seconds(start_beat + (b1 - start_pos)) - tempo.seconds(start_beat + (b0 - start_pos))
        if dt > 1e-5:
            seg_rates.append(ds / dt)
    constant = (worst_ms <= 1.0) and all(
        abs(r - rate) <= 2e-3 * max(1.0, abs(rate)) for r in seg_rates
    )
    if constant and abs(rate - 1.0) <= 1e-3:
        return True, 1.0, 0.0
    return constant, rate, worst_ms


def build_warp_map(pairs, region_pos_s, region_start_s, src_len_s, sr, pad_s=0.5):
    """Build and validate a HypnoDAW WarpMap from [(source_s, timeline_s), ...].
    Returns (anchors, None) where anchors is [(natural_frame, source_frame), ...] with guard anchors
    outside the clip, or (None, reason) when a segment is outside 0.25x..4x or markers run backwards."""
    if not pairs or len(pairs) < 2:
        return None, None
    src_len_f = int(round(src_len_s * sr))
    anchors = []
    for source_s, timeline_s in pairs:
        nat = int(round((region_start_s + (timeline_s - region_pos_s)) * sr))
        src_f = int(round(source_s * sr))
        if -2 <= src_f < 0:
            src_f = 0
        elif src_len_f < src_f <= src_len_f + 2:
            src_f = src_len_f
        if src_f < 0 or src_f > src_len_f:
            return None, "warp map not carried: marker is outside the source audio"
        anchors.append((nat, src_f))
    for i in range(1, len(anchors)):
        dn = anchors[i][0] - anchors[i - 1][0]
        ds = anchors[i][1] - anchors[i - 1][1]
        if dn <= 0 or ds <= 0:
            return None, "warp map not carried: markers run backwards"
        speed = ds / dn
        if speed < 0.25 or speed > 4.0:
            return None, f"warp map not carried: segment at x{speed:.1f} is outside 0.25x..4x"
    pad_f = max(1, int(round(pad_s * sr)))
    if anchors[0][1] > 0:
        step = min(anchors[0][1], pad_f)
        anchors.insert(0, (anchors[0][0] - step, anchors[0][1] - step))
    if anchors[-1][1] < src_len_f:
        step = min(src_len_f - anchors[-1][1], pad_f)
        anchors.append((anchors[-1][0] + step, anchors[-1][1] + step))
    return anchors, None


def clip_pieces(c, tempo, pre_beats=0.0):
    """How an audio clip plays: [(timeline seconds, length seconds, source seconds, content position, start beat)] at
    speed `rate` (source seconds per timeline second), plus notes about warping. Loops are unrolled, one piece per
    pass. The content position is in the clip's own units: beats when warped, seconds when not (as Live keeps it).
    When `pre_beats > 0` (an incoming Live crossfade), the clip's start and content start extend earlier by `pre_beats`."""
    s, e = _v(c, "./CurrentStart", float), _v(c, "./CurrentEnd", float)
    ls, le = _v(c, "./Loop/LoopStart", float, 0.0), _v(c, "./Loop/LoopEnd", float, 0.0)
    rel = _v(c, "./Loop/StartRelative", float, 0.0)
    loop_on = _v(c, "./Loop/LoopOn", _true, False)
    warped = _v(c, "./IsWarped", _true, False)
    markers = sorted(m for m in ((_f(w.get("BeatTime"), None), _f(w.get("SecTime"), None))
                                 for w in c.findall("./WarpMarkers/WarpMarker"))
                     if m[0] is not None and m[1] is not None)      # a damaged marker (no number, "nan") is left out
    info = dict(warped=warped, markers=len(markers), rate=1.0, kind="unwarped", drift_ms=0.0, pre_sec=0.0)
    eff_s = max(0.0, s - max(0.0, float(pre_beats or 0.0))) if s is not None else s
    actual_pre_beats = (s - eff_s) if s is not None else 0.0
    t0_orig, t1 = tempo.seconds(s), tempo.seconds(e)
    t0 = tempo.seconds(eff_s) if actual_pre_beats > 0 else t0_orig
    pre_sec = max(0.0, t0_orig - t0)
    if warped and len(markers) >= 2:
        to_src = lambda cb: warp_interp(markers, cb)               # exact piecewise clip beats -> source seconds
        if actual_pre_beats > 0:
            local_sl = _local_warp_slope(markers, ls + rel)
            if local_sl > 1e-9:
                max_pre_b = max(0.0, to_src(ls + rel) / local_sl)
                if actual_pre_beats > max_pre_b:
                    actual_pre_beats = max_pre_b
                    eff_s = s - actual_pre_beats
                    t0 = tempo.seconds(eff_s)
                    pre_sec = max(0.0, t0_orig - t0)
        pos_unit, span_len = "beats", e - eff_s                     # loop/start values are in beats
        start_pos = (ls + rel) - actual_pre_beats
        eval_span = min(span_len, le - start_pos) if (loop_on and le > start_pos) else span_len
        constant, rate, worst = warp_span_metrics(markers, tempo, start_pos, eval_span, eff_s)
        info.update(rate=rate, drift_ms=worst, kind="straight" if constant else "bent",
                    tempo_follow=(not tempo.constant) and (not constant), warp_markers=markers, pre_sec=pre_sec)
    else:
        rate = 1.0
        to_src = lambda x: x
        if pre_sec > 0:
            max_pre_s = max(0.0, ls + rel)
            if pre_sec > max_pre_s:
                pre_sec = max_pre_s
                t0 = t0_orig - pre_sec
                spb0 = 60.0 / tempo.bpm_at(s)
                actual_pre_beats = pre_sec / spb0 if spb0 > 0 else 0.0
                eff_s = s - actual_pre_beats
        info["pre_sec"] = pre_sec
        pos_unit, span_len = "seconds", t1 - t0
        start_pos = (ls + rel) - pre_sec
    pieces = []
    pos, need, done = start_pos, span_len, 0.0
    guard = 0
    while need > 1e-9 and guard < 10000:
        guard += 1
        stop = le if (loop_on and le > pos) else pos + need
        take = min(need, stop - pos)
        if take <= 1e-12:
            break
        if pos_unit == "beats":
            ts, te = tempo.seconds(eff_s + done), tempo.seconds(eff_s + done + take)
            src = to_src(pos)
        else:
            ts, te = t0 + done, t0 + done + take
            src = pos
        pieces.append([ts, te - ts, src, pos, eff_s + done])   # + where the content is, and the beat it starts on
        done += take
        need -= take
        pos = ls if loop_on else pos + take
    info["looped"] = len(pieces) > 1
    info["truncated"] = need > 1e-9 and guard >= 10000      # a tiny loop over a long clip: the rest is not placed
    return pieces, info


def clip_fades(c, tempo, pre_sec=0.0):
    s = _v(c, "./CurrentStart", float)
    spb = 60.0 / tempo.bpm_at(s)
    fi = _v(c, "./Fades/FadeInLength", float, 0.0) * spb + max(0.0, float(pre_sec or 0.0))
    fo = _v(c, "./Fades/FadeOutLength", float, 0.0) * spb
    if _v(c, "./Fades/IsDefaultFadeIn", str, "true") != "false" or fi > 0:
        fi = max(fi, DEFAULT_FADE)
    if _v(c, "./Fades/IsDefaultFadeOut", str, "true") != "false" or fo > 0:
        fo = max(fo, DEFAULT_FADE)
    return fi, fo


def clip_source(c, als_dir):
    """The file an audio clip plays: where the set says it is, else where it is from the set's own folder. A set
    saved on Windows and opened on a Mac or Linux can write its folders with backslashes: there they are folder
    separators too (tried after the path as written, so a file whose name really holds one is still found)."""
    fr = c.find("./SampleRef/FileRef")
    p = _v(fr, "./Path", str, "")
    rel = _v(fr, "./RelativePath", str, "")
    p, rel = str(netpath.local(p, als_dir)), str(netpath.local(rel, als_dir))      # another computer is never asked
    cands = [Path(p)] if p else []
    if rel:
        cands.append(als_dir / rel)
    if os.sep != "\\":
        if "\\" in p and not re.match(r"^[A-Za-z]:", p):          # a drive letter is another machine's disk
            cands.append(Path(p.replace("\\", "/")))
        if "\\" in rel:
            cands.append(als_dir / rel.replace("\\", "/"))
    for cand in cands:
        if _is_file(cand):
            return cand
    if not cands:
        return None
    missing = cands[0]                  # not found: the report names it by its file name
    if os.sep != "\\" and "\\" in p:
        missing = Path(p.replace("\\", "/"))
    refused = ("\x00" in str(missing) or len(str(missing)) > 1000
               or any(len(part.encode("utf-8")) > 255 for part in missing.parts))
    try:
        if not refused:
            missing.is_file()
    except (OSError, ValueError):       # a path the system will not look at: named (shortened) as a missing file
        refused = True
    if refused:
        return als_dir / (re.sub(r"[\x00-\x1f]", "", re.split(r"[\\/]", p or rel)[-1])[:80] or "file")
    return missing


def clip_volume_envelope(c, track):
    """A clip envelope on the track's volume -> [(beats from the clip's content start, factor)] or None."""
    for env in c.findall("./Envelopes/Envelopes/ClipEnvelope"):
        pid = _v(env, "./EnvelopeTarget/PointeeId")
        if pid in track.get("volume_mod", {}) or pid == _v(track["el"], "./DeviceChain/Mixer/Volume/AutomationTarget",
                                                             str, None):
            return events(env)
    return None


def other_clip_envelopes(c, track):
    n = len(c.findall("./Envelopes/Envelopes/ClipEnvelope"))
    return n - (1 if clip_volume_envelope(c, track) else 0)


# ---------------------------------------------------------------- MIDI
def _vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.insert(0, (n & 0x7F) | 0x80)
        n >>= 7
    return bytes(out)


def write_smf(path, notes, length_beats):
    """notes [(beat, duration beats, key, velocity)] -> a type-0 Standard MIDI File at 1920 ticks per beat.
    Tracks active notes per (channel, pitch): if a new NoteOn arrives while (channel, pitch) is still active,
    emits a clean NoteOff at max(prev_on_tick, new_on_tick - 1) before the new NoteOn and suppresses the stale NoteOff."""
    by_cp = {}
    for idx, row in enumerate(notes):
        b, d, k, vel = row[0], row[1], row[2], row[3]
        ch = int(row[4]) & 0x0F if len(row) >= 5 and isinstance(row[4], int) else 0
        pitch = int(k) & 0x7F
        on = max(0, int(round(b * TICKS)))
        off = max(on + 1, int(round((b + max(d, 1e-3)) * TICKS)))
        vbyte = max(1, min(127, int(round(vel))))
        by_cp.setdefault((ch, pitch), []).append((on, off, vbyte, idx))
    ev = []
    for (ch, pitch), items in by_cp.items():
        items.sort(key=lambda x: (x[0], x[1], x[3]))
        active = None
        seq = 0
        for on, off, vbyte, _idx in items:
            retrig_same_tick = False
            if active is not None:
                prev_on, prev_off = active
                if prev_off > on:
                    early_off = max(prev_on, on - 1)
                    retrig_same_tick = (early_off == on)
                    ev.append((early_off, 1 if retrig_same_tick else 0, seq, bytes([0x80 | ch, pitch, 64])))
                    seq += 1
                else:
                    ev.append((prev_off, 0, seq, bytes([0x80 | ch, pitch, 64])))
                    seq += 1
            ev.append((on, 1, seq, bytes([0x90 | ch, pitch, vbyte])))
            seq += 1
            active = (on, max(on + 1, off))
        if active is not None:
            ev.append((active[1], 0, seq, bytes([0x80 | ch, pitch, 64])))
    ev.sort(key=lambda x: (x[0], x[1], x[2]))
    parts, last = [], 0
    for t, _, _, msg in ev:
        parts.append(_vlq(t - last) + msg)
        last = t
    end = max(last, int(round(length_beats * TICKS)))
    parts.append(_vlq(end - last) + b"\xff\x2f\x00")
    data = b"".join(parts)
    path.write_bytes(b"MThd" + (6).to_bytes(4, "big") + (0).to_bytes(2, "big") + (1).to_bytes(2, "big") +
                     TICKS.to_bytes(2, "big") + b"MTrk" + len(data).to_bytes(4, "big") + data)


def midi_notes(c, ids=False):
    """Notes as the clip plays them from its start: [(beat from the clip start, duration, key, velocity)]; with
    `ids`, each also carries its note id in the set (a looped clip repeats a note, and its id, once a pass)."""
    s, e = _v(c, "./CurrentStart", float), _v(c, "./CurrentEnd", float)
    ls, le = _v(c, "./Loop/LoopStart", float, 0.0), _v(c, "./Loop/LoopEnd", float, 0.0)
    rel = _v(c, "./Loop/StartRelative", float, 0.0)
    loop_on = _v(c, "./Loop/LoopOn", _true, False)
    raw = []
    for kt in c.findall("./Notes/KeyTracks/KeyTrack"):
        key = _v(kt, "./MidiKey", int, 60)
        for n in kt.findall("./Notes/MidiNoteEvent"):
            if n.get("IsEnabled", "true") == "false":
                continue
            try:
                t_, d_, v_ = float(n.get("Time")), float(n.get("Duration")), float(n.get("Velocity", 100))
            except (TypeError, ValueError):
                continue                                         # a damaged note is left out
            if math.isfinite(t_ + d_ + v_):
                raw.append((t_, d_, key, v_, n.get("NoteId")))
    out, pos, need, done = [], ls + rel, e - s, 0.0
    guard = 0
    while need > 1e-9 and guard < 10000:
        guard += 1
        stop = le if (loop_on and le > pos) else pos + need
        take = min(need, stop - pos)
        if take <= 1e-12:
            break
        first_pass = (guard == 1)
        for t, d, k, vel, nid in raw:
            if pos - 1e-9 <= t < pos + take - 1e-9:
                eff_t = max(pos, t)
                eff_d = d - (eff_t - t)
            elif first_pass and (pos - 0.125 <= t < pos - 1e-9) and (t + d > pos + 1e-4):
                eff_t = pos
                eff_d = d - (pos - t)
            else:
                continue
            if loop_on and le > eff_t:
                eff_d = min(eff_d, max(1e-4, (le - eff_t) - 1e-4))
            eff_d = min(eff_d, max(1e-4, need - (eff_t - pos)))
            out.append((done + (eff_t - pos), eff_d, k, vel) + ((nid,) if ids else ()))
        done += take
        need -= take
        pos = ls if loop_on else pos + take
    return sorted(out, key=lambda n: n[:4])


def _collect_midi_effects(track_el):
    """Collect active MidiPitcher / MidiVelocity devices from a MidiTrack (including inside racks) in chain order."""
    if track_el is None:
        return []
    devs = track_el.find("./DeviceChain/DeviceChain/Devices")
    if devs is None:
        return []
    out = []

    def walk(nodes):
        for d in nodes:
            if not _v(d, "./On/Manual", _true, True):
                continue
            if d.tag in ("MidiPitcher", "MidiVelocity"):
                out.append(d)
            elif d.tag == "MidiEffectGroupDevice":
                for br in d.findall("./Branches/MidiEffectBranch"):
                    mx = br.find("./MixerDevice")
                    if mx is not None and not _v(mx, "./Speaker/Manual", _true, True):
                        continue
                    sub = br.find("./DeviceChain/MidiToMidiDeviceChain/Devices")
                    if sub is not None:
                        walk(list(sub))
                        break
            elif d.tag == "InstrumentGroupDevice":
                for br in d.findall("./Branches/InstrumentBranch"):
                    mx = br.find("./MixerDevice")
                    if mx is not None and not _v(mx, "./Speaker/Manual", _true, True):
                        continue
                    sub = br.find("./DeviceChain/MidiToAudioDeviceChain/Devices")
                    if sub is not None:
                        walk(list(sub))
                        break

    walk(list(devs))
    return out


def _describe_midi_fx(d):
    """Return (summary, label_override) for an active MidiPitcher or MidiVelocity device."""
    if d.tag == "MidiPitcher":
        pitch = int(round(_v(d, "./Pitch/Manual", float, 0.0)))
        lowest = int(round(_v(d, "./Lowest/Manual", float, 0.0)))
        rng = int(round(_v(d, "./Range/Manual", float, 127.0)))
        lbl = f"Pitch ({pitch:+d} semitones)"
        rng_txt = f"range {lowest}..{min(127, lowest + rng)}"
        return rng_txt, lbl
    min_out = _v(d, "./MinOut/Manual", float, None)
    if min_out is None:
        min_out = _v(d, "./OutLow/Manual", float, 1.0)
    max_out = _v(d, "./MaxOut/Manual", float, None)
    if max_out is None:
        max_out = _v(d, "./OutHi/Manual", float, 127.0)
    return f"out {int(round(min_out))}..{int(round(max_out))}", None


def _apply_midi_effects(notes, midi_fx):
    """Apply active MidiPitcher (range filter + pitch transpose) and MidiVelocity shaping to MIDI notes."""
    if not midi_fx or not notes:
        return notes
    out = []
    for n in notes:
        b, d_t, k, vel = n[0], n[1], int(n[2]), float(n[3])
        rest = n[4:]
        keep = True
        for fx in midi_fx:
            if fx.tag == "MidiPitcher":
                pitch = int(round(_v(fx, "./Pitch/Manual", float, 0.0)))
                lowest = int(round(_v(fx, "./Lowest/Manual", float, 0.0)))
                rng = int(round(_v(fx, "./Range/Manual", float, 127.0)))
                if k < lowest or k > lowest + rng:
                    keep = False
                    break
                k = k + pitch
                if k < 0 or k > 127:
                    keep = False
                    break
            elif fx.tag == "MidiVelocity":
                lowest = int(round(_v(fx, "./Lowest/Manual", float, 1.0)))
                rng = int(round(_v(fx, "./Range/Manual", float, 127.0)))
                mode = int(round(_v(fx, "./Mode/Manual", float, 0.0)))
                op = int(round(_v(fx, "./Operation/Manual", float, 2.0)))
                if op == 1:
                    continue
                if mode == 1 and (vel < lowest or vel > lowest + rng):
                    keep = False
                    break
                min_out = _v(fx, "./MinOut/Manual", float, None)
                if min_out is None:
                    min_out = _v(fx, "./OutLow/Manual", float, 1.0)
                max_out = _v(fx, "./MaxOut/Manual", float, None)
                if max_out is None:
                    max_out = _v(fx, "./OutHi/Manual", float, 127.0)
                add_v = _v(fx, "./Add/Manual", float, 0.0)
                if mode == 2:
                    vel = max(1.0, min(127.0, float(max_out) + add_v))
                else:
                    v_in = max(float(lowest), min(float(lowest + rng), vel)) if mode == 0 else vel
                    x = min(1.0, max(0.0, (v_in - 1.0) / 126.0))
                    compand = max(-1.0, min(1.0, _v(fx, "./Compand/Manual", float, 0.0)))
                    if abs(compand) > 1e-6:
                        u = 2.0 * x - 1.0
                        s = 1.0 if u >= 0.0 else -1.0
                        x = 0.5 + 0.5 * s * (abs(u) ** (2.0 ** (-2.0 * compand)))
                    drive = max(-1.0, min(1.0, _v(fx, "./Drive/Manual", float, 0.0)))
                    if abs(drive) > 1e-6:
                        x = x ** (2.0 ** (-2.0 * drive))
                    vel = max(1.0, min(127.0, float(min_out) + x * (float(max_out) - float(min_out)) + add_v))
        if keep:
            out.append((b, d_t, k, vel) + rest)
    return out


def _find_stock_synth_tag(track_el):
    """Return the first Live stock synth tag in `track_el`'s active chain (or None)."""
    if track_el is None:
        return None
    from hypnomix.project import drum_kit as DK
    tags = set(DK.STOCK_SYNTH_TAGS)
    for el in track_el.iter():
        if el.tag in tags:
            return el.tag
    return None


# ---------------------------------------------------------------- audio files
BLOCK = 65536                      # frames per block when a file is copied


def audio_container(path):
    """What audio container a file really is, from its first bytes (never from its name): "wav", "aiff", "flac", "ogg",
    "mp3", "aac", "m4a", "caf", ... or None. A text file called hist.sw, or any other file that only a raw-audio
    guess would play, is None: it is not copied into the session."""
    try:
        with open(path, "rb") as fh:
            h = fh.read(16)
    except OSError:
        return None
    if h[:4] in (b"RIFF", b"RF64") and h[8:12] == b"WAVE":
        return "wav"
    if h[:4] == b"FORM" and h[8:12] in (b"AIFF", b"AIFC"):
        return "aiff"
    for magic, name in ((b"fLaC", "flac"), (b"OggS", "ogg"), (b"caff", "caf"), (b"wvpk", "wavpack"), (b"MAC ", "ape"),
                        (b".snd", "au"), (b"ID3", "mp3"), (b"\x1aE\xdf\xa3", "matroska"),
                        (b"0&\xb2u\x8ef\xcf\x11", "wma"), (b"riff\x2e\x91\xcf\x11", "w64")):
        if h.startswith(magic):
            return name
    if h[4:8] == b"ftyp":
        return "m4a"
    if len(h) >= 3 and h[0] == 0xFF and h[1] & 0xE0 == 0xE0 and Path(path).suffix.lower() in (".mp3", ".mp2", ".aac"):
        layer, bitrate, rate = (h[1] >> 1) & 3, h[2] >> 4, (h[2] >> 2) & 3
        if (h[1] >> 3) & 3 != 1 and layer != 0 and bitrate not in (0, 15) and rate != 3:
            return "mp3"                                       # an MPEG frame header, not just any 0xFF byte
        if h[1] & 0xF0 == 0xF0 and layer == 0 and (h[2] >> 2) & 0xF <= 12 and Path(path).suffix.lower() == ".aac":
            return "aac"                                       # a raw ADTS stream: sync, layer bits 00, a real sample-rate index
    return None


def short_stem(stem, limit=NAME_BYTES):
    """A file name stem cut to at most `limit` UTF-8 bytes (never in the middle of a character)."""
    b = stem.encode("utf-8")
    return stem if len(b) <= limit else b[:limit].decode("utf-8", "ignore").rstrip()


MAX_FILE_SECONDS = 4 * 3600         # a file that must be converted, or is compressed: longer is not copied in
PCM_FORMATS = ("WAV", "WAVEX", "AIFF", "W64", "RF64", "CAF")   # their size follows their length: copied at any length
MAX_MEMORY_SAMPLES = 1 << 26        # a file converted in memory (a stretch, or no ffmpeg): samples x channels at most
MAX_UPSAMPLE = 8                    # the session rate at most 8x a file's own
MAX_CONVERT_FILE = 8 << 30          # bytes ffmpeg may write for one converted file (a hard limit on the process)
DISK_MARGIN = 2 << 30               # what a copy must leave free on the disk


FFMPEG_TIMEOUT = 1800                # a conversion that takes longer than 30 minutes is stopped


def _probe_seconds(path):
    """The length of a file libsndfile cannot open (mp3, m4a ...), from ffprobe or ffmpeg when there, or None."""
    v = tools.media_info(path, timeout=30)["duration"]
    return v if v is not None and math.isfinite(v) else None


_WIN_RESERVED = frozenset({"CON", "PRN", "AUX", "NUL"} | {f"{p}{n}" for p in ("COM", "LPT") for n in range(1, 10)})


class Sources:
    """Copies each source file once into the session, one mono file per channel. Files are copied in blocks, so a long
    recording never has to fit in memory twice; only a file that needs another sample rate or a stretch is read whole
    (one channel at a time, as 32-bit floats)."""

    def __init__(self, audio_dir, sr, warn, progress=None):
        self.dir, self.sr, self.warn = audio_dir, sr, warn
        self.progress = progress
        self.done = {}           # (path, rate) -> (names, seconds)
        self.used = set()
        self.next = {}
        self._pre = {}           # (path, rate) -> ("ok", parked array file) | ("err", why): see prestretch()
        self._pre_dir = None
        self._pre_lock = threading.Lock()

    def _report(self, detail):
        if callable(self.progress):
            try:
                self.progress(detail=detail)
            except Exception:
                pass

    def _name(self, stem):
        stem = re.sub(r"[\x00-\x1f\x7f\ufffe\uffff]|[\ud800-\udfff]", "", stem)   # XML cannot hold these
        stem = short_stem(re.sub(r'[\\/:*?"<>|%]', "-", stem).strip() or "audio")
        if stem.split(".", 1)[0].rstrip(" .").upper() in _WIN_RESERVED:
            stem = short_stem("_" + stem)
        name, i = stem, self.next.get(stem.lower(), 2)
        while name.lower() in self.used:          # macOS volumes ignore case: Vox.wav would overwrite vox.wav
            name, i = f"{stem}-{i}", i + 1
        self.next[stem.lower()] = i               # a counter per stem: many files of one name stay fast
        self.used.add(name.lower())
        return name

    def _unfit(self, path, rate, info, streamed):
        """Why this file is not converted (too long, too much resampling, too big for memory or the disk), or None.
        A file that compresses well can declare hours of audio in a few kilobytes. `streamed`: ffmpeg converts it
        file to file (constant memory); otherwise it is read whole."""
        if info is not None:
            secs, fr, ch = float(info.duration), int(info.samplerate), int(info.channels)
        else:
            secs, fr, ch = _probe_seconds(path), None, 2
        if secs is None and not streamed:
            return "its length cannot be read before decoding it (ffmpeg could not read it)"
        if secs is not None and secs > MAX_FILE_SECONDS:
            return f"it is {secs / 3600:.1f} hours long; files that must be converted are taken up to " \
                   f"{MAX_FILE_SECONDS // 3600} hours"
        if fr and self.sr > fr * MAX_UPSAMPLE:
            return f"it is at {fr} Hz and would need resampling to {self.sr} Hz, more than {MAX_UPSAMPLE}x"
        if not streamed and secs * max(fr or self.sr, self.sr) * ch / max(rate, 1e-3) > MAX_MEMORY_SAMPLES:
            return f"it is too long to convert in memory ({secs / 60:.0f} minutes, {ch} channel(s))"
        if secs is not None:
            return self._no_room(secs * self.sr * ch * 4 / max(rate, 1e-3))
        return None

    def _no_room(self, need):
        try:
            free = shutil.disk_usage(self.dir).free
        except OSError:
            return None
        if need > free - DISK_MARGIN:
            return f"it would need {need / 2**30:.1f} GB in the session, more than the disk has free"
        return None

    def _ffmpeg(self, path, stem, written, label, fr=None):
        """Resample or decode with ffmpeg, file to file (constant memory, at most MAX_FILE_SECONDS and
        MAX_CONVERT_FILE bytes), then copy the result in blocks. None when ffmpeg is not there or fails."""
        import subprocess
        import tempfile
        exe = shutil.which("ffmpeg")
        if exe is None:
            return None

        def limit():                                            # a hard cap on what ffmpeg may write (never above
            import resource                                     # a lower limit already set: that one stays)
            soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
            cap = MAX_CONVERT_FILE if hard == resource.RLIM_INFINITY else min(MAX_CONVERT_FILE, hard)
            if soft != resource.RLIM_INFINITY:
                cap = min(cap, soft)
            resource.setrlimit(resource.RLIMIT_FSIZE, (cap, hard))
        # Windows has no rlimits (and no preexec_fn): there the file is bounded by -t (at most MAX_FILE_SECONDS at the
        # session rate) and by FFMPEG_TIMEOUT, and the disk room was checked before (_no_room)
        with tempfile.TemporaryDirectory(prefix="hypnomix-convert-") as td:
            tmp = Path(td) / "x.wav"
            try:
                cp = subprocess.run([exe, "-nostdin", "-y", "-loglevel", "error", "-i", str(path), "-vn",
                                     "-t", str(MAX_FILE_SECONDS), "-ar", str(self.sr), "-c:a", "pcm_f32le",
                                     "-rf64", "auto", str(tmp)], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=FFMPEG_TIMEOUT,
                                    preexec_fn=limit if os.name == "posix" else None, **tools.no_window_kwargs())
            except subprocess.TimeoutExpired as e:
                raise ValueError(f"converting it took longer than {FFMPEG_TIMEOUT // 60} minutes: stopped") from e
            except (OSError, subprocess.SubprocessError) as e:
                raise ValueError(f"ffmpeg could not be started to convert it ({type(e).__name__})") from e
            if cp.returncode != 0 or not tmp.is_file():
                return None
            info = sf.info(str(tmp))
            if info.duration >= MAX_FILE_SECONDS - 1:
                raise ValueError(f"it is longer than {MAX_FILE_SECONDS // 3600} hours")
            got = self._copy(tmp, info, stem, written)
        if fr and fr != self.sr:
            self.warn.append(f"{label}: {fr} Hz, resampled to the session's {self.sr} Hz (file to file, by ffmpeg)")
        elif not fr:
            self.warn.append(f"{label}: decoded to the session's {self.sr} Hz (file to file, by ffmpeg)")
        return got

    # ---- stretched copies made ahead, several at a time
    @staticmethod
    def _key(path, rate):
        return (str(path), round(rate, 9))

    def prestretch(self, wanted, workers=None):
        """Make the stretched audio of every (path, rate) in `wanted` ahead of time, `workers` at once, and park each
        result; add() then takes it instead of running Rubber Band itself. Only the Rubber Band work moves: add()
        still names, writes and reports every file in the same order as without this, so a session comes out the
        same. A pair that cannot be made ahead (a file add() would turn down, one too big for a single pass, no
        room to park it) is left for add(); one whose stretch fails keeps its reason, which add() raises.
        -> how many were made ahead."""
        todo, seen = [], set()
        for path, rate in wanted:
            key = self._key(path, rate)
            if key in seen or key in self._pre or key in self.done or abs(rate - 1.0) <= 1e-9:
                continue
            seen.add(key)
            todo.append((key, path, rate))
        workers = _stretch_workers() if workers is None else max(1, int(workers))
        if len(todo) < 2 or workers < 2:
            return 0                                            # nothing to win: add() does them one by one
        made = 0
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=min(workers, len(todo)),
                                                     thread_name_prefix="hypnomix-stretch")
        try:
            futs = {pool.submit(self._prestretch_one, key, path, rate): (path, rate) for key, path, rate in todo}
            for n, fut in enumerate(concurrent.futures.as_completed(futs), 1):
                path, rate = futs[fut]
                try:
                    made += 1 if fut.result() else 0
                except Exception:                               # add() meets the same file later and says why
                    pass
                self._report(f"Stretching audio {n}/{len(todo)}: {Path(path).name} ({1.0 / rate:.2f}×)…")
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
        return made

    def _prestretch_one(self, key, path, rate):
        """One (path, rate) for prestretch(), on a worker thread: the same audio into the same stretch() call as
        _convert() makes, the result parked as a file. -> True when parked or when the stretch failed (kept)."""
        if not Path(path).is_file() or audio_container(path) is None:
            return False
        try:
            info = sf.info(str(path))
        except Exception:
            return False
        if info.frames * info.channels > MAX_MEMORY_SAMPLES or self._unfit(path, rate, info, False):
            return False
        if self._no_room(2 * info.frames * info.channels * 4 / max(rate, 1e-3)):    # parked, then written
            return False
        y = sf.read(str(path), dtype="float32", always_2d=True)[0]
        try:
            y = stretch(y, info.samplerate, 1.0 / rate)
        except StretchError as e:
            with self._pre_lock:
                self._pre[key] = ("err", str(e))
            return True
        with self._pre_lock:
            if self._pre_dir is None:
                self._pre_dir = Path(tempfile.mkdtemp(prefix="hypnomix-work-"))
            f = self._pre_dir / f"{len(self._pre)}-{uuid.uuid4().hex}.npy"
        try:
            np.save(str(f), np.asarray(y, dtype=np.float32))
        except OSError:
            try:
                f.unlink()
            except OSError:
                pass
            return False
        with self._pre_lock:
            self._pre[key] = ("ok", f)
        return True

    def _prestretched(self, path, rate, channels):
        """The audio prestretch() parked for this file and speed (frames x channels), or None; StretchError when
        its stretch failed there. A parked array is handed out once (add() keeps what it wrote from it)."""
        key = self._key(path, rate)
        with self._pre_lock:
            got = self._pre.get(key)
            if got is None:
                return None
            if got[0] == "err":
                raise StretchError(got[1])
            del self._pre[key]
        try:
            y = np.load(str(got[1]), allow_pickle=False)
        except (OSError, ValueError):
            y = None
        try:
            got[1].unlink()
        except OSError:
            pass
        if y is None or y.ndim != 2 or y.shape[1] != channels:
            return None
        return y

    def close(self):
        """Remove what prestretch() parked and was not taken."""
        with self._pre_lock:
            d, self._pre_dir = self._pre_dir, None
            self._pre.clear()
        if d is not None:
            shutil.rmtree(d, ignore_errors=True)

    def add(self, path, rate=1.0):
        """-> ([file names, one per channel], length in seconds) or None when the file can't be read."""
        key = (str(path), round(rate, 9))
        if key in self.done:
            return self.done[key]
        self.done[key] = None
        stem = Path(path).stem + (f" (x{rate:.4f})" if abs(rate - 1.0) > 1e-9 else "")
        written = []
        try:
            if not Path(path).is_file():
                raise ValueError("not a file")
            container = audio_container(path)
            if container is None:
                raise ValueError("not an audio file (its contents are not a known audio container)")
            try:
                info = sf.info(str(path))
            except Exception:
                info = None
            stretchy = abs(rate - 1.0) > 1e-9
            if info is not None and not stretchy and info.samplerate == self.sr:
                why = self._no_room(info.frames * info.channels * 4)
                if not why and info.format not in PCM_FORMATS and info.duration > MAX_FILE_SECONDS:
                    why = (f"it is {info.duration / 3600:.1f} hours long; a compressed file is taken up to "
                           f"{MAX_FILE_SECONDS // 3600} hours (a few kilobytes can declare hours of silence)")
                if why:
                    raise ValueError(why)
                got = self._copy(path, info, stem, written)    # same rate, same speed: streamed, any length
            else:
                streamed = not stretchy and shutil.which("ffmpeg") is not None
                why = self._unfit(path, rate, info, streamed)
                if why:
                    raise ValueError(why)
                got = self._ffmpeg(path, stem, written, Path(path).name,
                                   info.samplerate if info is not None else None) if streamed else None
                if got is None:
                    self._drop(written)
                    why = self._unfit(path, rate, info, False) if streamed else None   # now read whole: its limits
                    if why:
                        raise ValueError(why)
                    try:
                        if info is None:
                            raise ValueError("not for libsndfile")
                        got = self._convert(path, info, rate, stem, written)
                    except (StretchError, MemoryError):
                        raise
                    except OSError as e:
                        if e.errno == errno.ENOSPC:             # the disk is full: stop, never carry on without audio
                            raise
                        got = None
                    except Exception:
                        got = None
                if got is None:                                 # not for libsndfile (mp3, m4a ...): decode with ffmpeg
                    self._drop(written)
                    from hypnomix.core import dsp
                    y, sr = dsp.load(path)
                    y = np.asarray(y, dtype=np.float32)
                    y = y[:, None] if y.ndim == 1 else y
                    got = self._write(y, sr, rate, stem, written, "FLOAT", Path(path).name)
            self.done[key] = got
        except (StretchError, MemoryError):
            self._drop(written)
            self.done.pop(key, None)
            raise
        except Exception as e:
            self._drop(written)                                 # a half-copied file is never left behind
            if isinstance(e, OSError) and e.errno == errno.ENOSPC:
                raise
            self.warn.append(f"could not read {Path(path).name} ({e if isinstance(e, ValueError) else type(e).__name__}): "
                             f"its clips are left out")
        return self.done.get(key)

    def _drop(self, written):
        for fn in written:
            try:
                (self.dir / fn).unlink()
            except OSError:
                pass
        written.clear()

    @staticmethod
    def _subtype(info):
        return info.subtype if info.subtype in ("PCM_16", "PCM_24", "PCM_32", "FLOAT", "DOUBLE") else "FLOAT"

    def _names(self, base, chans):
        sfx = [""] if chans == 1 else (["%L", "%R"] if chans == 2 else [f"%{chr(97 + i)}" for i in range(chans)])
        return [f"{base}{x}.wav" for x in sfx]

    def _copy(self, path, info, stem, written):
        """Same rate, same speed: copy block by block, keeping the file's own sample format."""
        base = self._name(stem)
        names = self._names(base, info.channels)
        subtype = self._subtype(info)
        outs = []
        try:
            for fn in names:
                outs.append(sf.SoundFile(str(self.dir / fn), "w", samplerate=self.sr, channels=1, subtype=subtype,
                                         format="WAV"))
                written.append(fn)
            frames = 0
            with sf.SoundFile(str(path)) as src:
                for blk in src.blocks(blocksize=BLOCK, dtype="float64", always_2d=True):
                    for ch, o in enumerate(outs):
                        o.write(blk[:, ch])
                    frames += len(blk)
        finally:
            for o in outs:
                o.close()
        return names, frames / self.sr

    def _convert(self, path, info, rate, stem, written):
        """Another rate or another speed: 32-bit floats.

        Multi-channel stretched clips that fit in MAX_MEMORY_SAMPLES are stretched in a single
        phase-locked Rubber Band call (2x faster and phase-coherent across stereo channels).
        """
        subtype = "FLOAT"
        base = self._name(stem)
        names = self._names(base, info.channels)
        stretchy = abs(rate - 1.0) > 1e-9
        label = Path(path).name
        if stretchy:
            self._report(f"Stretching {label} ({1.0 / rate:.2f}×)…")
        elif info.samplerate != self.sr:
            self._report(f"Resampling {label}…")
        frames = 0
        ahead = self._prestretched(path, rate, info.channels) if stretchy else None
        if ahead is not None:                                   # made ahead by prestretch(): only written here
            for ch, fn in enumerate(names):
                yc = ahead[:, ch]
                if info.samplerate != self.sr:
                    yc = self._resample(yc, info.samplerate)
                sf.write(str(self.dir / fn), yc, self.sr, subtype=subtype)
                written.append(fn)
                frames = len(yc)
        elif stretchy and info.channels > 1 and info.frames * info.channels <= MAX_MEMORY_SAMPLES:
            y = np.empty((info.frames, info.channels), dtype=np.float32)
            n = 0
            with sf.SoundFile(str(path)) as src:
                for blk in src.blocks(blocksize=BLOCK, dtype="float32", always_2d=True):
                    y[n:n + len(blk), :] = blk
                    n += len(blk)
            y = stretch(y[:n], info.samplerate, 1.0 / rate)
            for ch, fn in enumerate(names):
                yc = y[:, ch]
                if info.samplerate != self.sr:
                    yc = self._resample(yc, info.samplerate)
                sf.write(str(self.dir / fn), yc, self.sr, subtype=subtype)
                written.append(fn)
                frames = len(yc)
        else:
            for ch, fn in enumerate(names):
                y = np.empty(info.frames, dtype=np.float32)
                n = 0
                with sf.SoundFile(str(path)) as src:
                    for blk in src.blocks(blocksize=BLOCK, dtype="float32", always_2d=True):
                        y[n:n + len(blk)] = blk[:, ch]
                        n += len(blk)
                y = y[:n]
                if stretchy:
                    y = stretch(y[:, None], info.samplerate, 1.0 / rate)[:, 0]
                if info.samplerate != self.sr:
                    y = self._resample(y, info.samplerate)
                sf.write(str(self.dir / fn), y, self.sr, subtype=subtype)
                written.append(fn)
                frames = len(y)
        if info.samplerate != self.sr:
            self.warn.append(f"{label}: {info.samplerate} Hz, resampled to the session's {self.sr} Hz")
        return names, frames / self.sr

    def _resample(self, y, sr):
        from scipy.signal import resample_poly
        r = Fraction(self.sr, sr).limit_denominator(2000)
        return resample_poly(y, r.numerator, r.denominator).astype(np.float32)

    def _write(self, y, sr, rate, stem, written, subtype, label):
        """An already decoded array (ffmpeg's way in): stretch, resample, write one file per channel."""
        if abs(rate - 1.0) > 1e-9:
            y = stretch(y, sr, 1.0 / rate)
        if sr != self.sr:
            y = np.stack([self._resample(y[:, ch], sr) for ch in range(y.shape[1])], axis=1)
            self.warn.append(f"{label}: {sr} Hz, resampled to the session's {self.sr} Hz")
        base = self._name(stem)
        names = self._names(base, y.shape[1])
        for ch, fn in enumerate(names):
            sf.write(str(self.dir / fn), y[:, ch], self.sr, subtype=subtype)
            written.append(fn)
        return names, len(y) / self.sr


class StretchError(RuntimeError):
    """The stretched copy of a clip's audio could not be made (the caller places the clip unstretched and says so)."""


STRETCH_TIMEOUT = 600


def _stretch_engine_flag():
    """Choose Rubber Band R2 (-2, ~5x faster on older/low-core CPUs) vs R3 (-3, finer on multi-core)."""
    env = (os.environ.get("HYPNOMIX_STRETCH_ENGINE") or "").strip()
    if env in ("2", "-2", "r2", "R2", "fast"):
        return "-2"
    if env in ("3", "-3", "r3", "R3", "finer"):
        return "-3"
    return "-2" if (os.cpu_count() or 2) <= 4 else "-3"


def _stretch_workers():
    """How many stretches run at once when a set's stretched copies are made ahead: 2 on a computer of up to four
    cores (an older MacBook Air), 3 up to seven, 4 from eight on; HYPNOMIX_STRETCH_WORKERS sets it (1 = one by one)."""
    env = (os.environ.get("HYPNOMIX_STRETCH_WORKERS") or "").strip()
    if env.isdigit() and int(env) >= 1:
        return min(int(env), 16)
    n = os.cpu_count() or 1
    if n <= 1:
        return 1
    return 2 if n <= 4 else (3 if n < 8 else 4)


def stretch(y, sr, k):
    """Every channel `k` times longer, pitch kept (Rubber Band R2 on <=4-core CPUs, R3 otherwise)."""
    if not shutil.which("rubberband"):
        raise StretchError("the rubberband command is not installed (brew install rubberband)")
    try:
        with tempfile.TemporaryDirectory(prefix="hypnomix-work-") as td:
            fi, fo = Path(td) / "i.wav", Path(td) / "o.wav"
            sf.write(str(fi), y.astype(np.float32, copy=False), sr, subtype="FLOAT")
            subprocess.run(["rubberband", _stretch_engine_flag(), "-q", "-t", f"{k:.9f}", str(fi), str(fo)], check=True,
                           capture_output=True, timeout=STRETCH_TIMEOUT, **tools.no_window_kwargs())
            return sf.read(str(fo), always_2d=True, dtype="float32")[0]
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError, RuntimeError) as e:
        raise StretchError(str(e) or type(e).__name__) from e


def session_rate(song, override=None):
    if override:
        return int(override)
    rates = {}
    for t in song["tracks"]:
        for c in t["clips"]:
            if c.tag != "AudioClip":
                continue
            p = clip_source(c, song["path"].parent)
            if p is not None and p.is_file():
                try:
                    r = sf.info(str(p)).samplerate
                except Exception:
                    continue
                rates[r] = rates.get(r, 0) + 1
    return max(rates, key=rates.get) if rates else 48000


# ---------------------------------------------------------------- the Ardour session XML
class Ids:
    def __init__(self, start=100):
        self.n = start

    def __call__(self):
        self.n += 1
        return str(self.n)


_SR = [48000]


def a(sec):
    """Seconds -> an Ardour audio time, on a sample (Ardour keeps regions on samples; so it reads back exactly)."""
    sr = _SR[0]
    return f"a{int(round(sec * sr)) * (SCPS // sr)}" if SCPS % sr == 0 else f"a{int(round(sec * SCPS))}"


def legal(name):
    """Ardour's own rule for track names (Route::ensure_track_or_route_name): these characters become '_'. Control
    characters (which XML cannot hold) and line breaks go. A very long name is cut (the report keeps Live's full name)."""
    n = re.sub(r"[\x00-\x1f\x7f\ufffe\uffff]|[\ud800-\udfff]", " ", str(name))
    n = re.sub(r'[<>:"/\\|?*]', "_", n)[:TRACK_NAME_CHARS].rstrip(" .").strip()
    return n or "Track"


def sub(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {k.replace("_", "-"): str(v) for k, v in attrs.items()})


def alist(parent, ids, aid, pts=None, style="Linear", play=False, default=None):
    attrs = dict(automation_id=aid, id=ids(), interpolation_style=style,
                 time_domain="AudioTime", state="Play" if (play and pts) else "Off")
    if default is not None:
        attrs["default"] = str(default)
    al = sub(parent, "AutomationList", **attrs)
    if pts:
        ev = sub(al, "events")
        ev.text = "".join(f"{a(t)} {v:.12g}\n" for t, v in pts)
    return al


def dedupe_points(pts):
    """Automation: sorted by time; Live writes a jump as two points at one time, Ardour keeps both."""
    return sorted(pts, key=lambda p: p[0])


class Writer:
    def __init__(self, song, out, sr, log, name=None, stems=None, dry_midi_stems=False, post_loop_filler=False, progress=None):
        """`out` is the folder written into (a temporary one while building); `name` is the session's name (the final
        folder's name)."""
        self.song, self.out, self.sr, self.log = song, out, sr, log
        self.progress = progress
        self.stems = Path(stems).expanduser() if stems else None   # folder of audio stems exported from Live
        self.dry_midi_stems = bool(dry_midi_stems)
        self.post_loop_filler = bool(post_loop_filler)
        self.name = name or out.name
        _SR[0] = int(sr)
        self.ids = Ids()
        self.tempo = song["tempo"]
        self.at = ""                                  # what is being built now, for the message if it fails
        self.outside = {}                             # sample outside the project folder -> clips that use it
        self.report = dict(tracks=[], warped=[], warp_carried=[], bent=[], missing=[], notes=[], uncarried_env=[],
                           clamped=[], pitch=[], repitch=[], fadeshape=[], delay=[], midi_extra=[], midi_mpe=[], mpe_tracks=[],
                           split_pan=[], groove=[], crossfade=[], drum_kits=[], drum_kit_fallback=[],
                           filler=[], sidechains=[], midi_stems=[])

    # ---- small parts
    def controllables(self, rt, tr, kind):
        sub(rt, "Controllable", name="solo", id=self.ids(), flags="Toggle,RealTime", value=int(tr["solo"]),
            self_solo=int(tr["solo"]), soloed_by_upstream=0, soloed_by_downstream=0)
        sub(rt, "Controllable", name="solo-iso", id=self.ids(), flags="Toggle,RealTime", value=0, solo_isolated=0)
        sub(rt, "Controllable", name="solo-safe", id=self.ids(), flags="Toggle", value=0, solo_safe=0)

    def io(self, rt, name, direction, n, dtype, connect=None):
        io = sub(rt, "IO", name=name, id=self.ids(), direction=direction, default_type=dtype)
        word = "in" if direction == "Input" else "out"
        for i in range(n):
            p = sub(io, "Port", name=f"{name}/{dtype}_{word} {i + 1}", type=dtype, direction=direction)
            for other in (connect or {}).get(i, []):
                sub(p, "Connection", other=other)
        return io

    def pannable(self, parent, pan, pan_pts=None):
        pn = sub(parent, "Pannable")
        sub(pn, "Controllable", name="pan-azimuth", id=self.ids(), flags="", value=f"{(pan + 1) / 2:.9g}")
        sub(pn, "Controllable", name="pan-width", id=self.ids(), flags="", value=1)
        au = sub(pn, "Automation")
        pts = [(t, (v + 1) / 2) for t, v in pan_pts] if pan_pts else None
        alist(au, self.ids, "pan-azimuth", pts, "Linear", play=True)
        return pn

    def secs(self, pts):
        return dedupe_points([(self.tempo.seconds(b), v) for b, v in pts])

    # ---- routes
    def route(self, routes, tr, kind, order, out_to, n_in=2):
        """kind: audio | midi | bus | master. out_to: route name whose inputs this route feeds (None = nothing)."""
        name = tr["ardour_name"]
        flags = {"audio": "AudioTrack,OrderSet", "midi": "MidiTrack,OrderSet", "bus": "AudioBus,OrderSet",
                 "master": "MasterOut,OrderSet"}[kind]
        rid = tr.setdefault("rid", self.ids())
        attrs = dict(version="7004", id=rid, name=name, default_type="midi" if kind == "midi" else "audio",
                     strict_io="1" if kind in ("master", "midi") else "0", active="1", denormal_protection="0",
                     meter_point="MeterOutput" if kind == "master" else "MeterPostFader",
                     disk_io_point="DiskIOPreFader", meter_type="MeterK14" if kind == "master" else "MeterPeak")
        if tr.get("route_group"):
            attrs["route_group"] = tr["route_group"]
        if kind in ("audio", "midi"):
            attrs[f"{'midi' if kind == 'midi' else 'audio'}_playlist"] = tr["playlist_id"]
            attrs.update(alignment_choice="Automatic", mode="Normal")
        if kind == "master":
            attrs["volume_applies_to_output"] = "1"
        rt = sub(routes, "Route", **attrs)
        colour = tr.get("colour")
        rgba = (LIVE_COLOURS[colour] << 8 | 0xFF) if colour is not None and 0 <= colour < len(LIVE_COLOURS) else 0
        sub(rt, "PresentationInfo", order=order, flags=flags, color=rgba)
        self.controllables(rt, tr, kind)
        dtype = "midi" if kind == "midi" else "audio"
        if kind == "midi":
            self.io(rt, name, "Input", 1, "midi")
            if tr.get("_default_kit") or tr.get("_inst"):
                con = {0: [f"{out_to}/audio_in 1"], 1: [f"{out_to}/audio_in 2"]} if out_to else None
                self.io(rt, name, "Output", 2, "audio", con)
            else:
                self.io(rt, name, "Output", 1, "midi")
        else:
            self.io(rt, name, "Input", n_in, "audio", tr.get("inputs"))
            con = {0: [f"{out_to}/audio_in 1"], 1: [f"{out_to}/audio_in 2"]} if out_to else None
            self.io(rt, name, "Output", 2, "audio", con)
        sub(rt, "MuteMaster", mute_point="PostFader,Listen,Main,SurroundSend", muted=int(tr["muted"]))
        sub(rt, "Controllable", name="mute", id=self.ids(), flags="Toggle,RealTime", value=int(tr["muted"]))
        sub(rt, "Controllable", name="phase", id=self.ids(), flags="Toggle", value=0,
            phase_invert="" if kind == "midi" else "00")
        au = sub(rt, "Automation")
        mute_pts = [(t, 0.0 if v > 0.5 else 1.0) for t, v in self.secs(tr["auto"]["speaker"])] \
            if tr["auto"].get("speaker") else None
        alist(au, self.ids, "mute", mute_pts, "Discrete", play=True)
        pan_pts = self.secs(tr["auto"]["pan"]) if tr["auto"].get("pan") else None
        self.pannable(rt, tr["pan"], pan_pts)
        if kind in ("audio", "midi"):
            sub(rt, "Processor", id=self.ids(), name=f"recorder:{name}", active=1, user_latency=0,
                use_user_latency=0, type="diskwriter", record_safe=0)
            sub(rt, "Processor", id=self.ids(), name=f"player:{name}", active=1, user_latency=0,
                use_user_latency=0, type="diskreader")
        if kind == "bus" and tr.get("is_return"):
            sub(rt, "Processor", id=self.ids(), name="Return", active=1, user_latency=0, use_user_latency=0,
                type="intreturn")
        sub(rt, "Processor", id=self.ids(), name="Polarity", active=1, user_latency=0, use_user_latency=0,
            type="polarity")
        if kind != "midi":
            tp = sub(rt, "Processor", id=self.ids(), name="Amp", active=1, user_latency=0, use_user_latency=0,
                     type="trim")
            alist(sub(tp, "Automation"), self.ids, "trim", None, "Logarithmic")
            sub(tp, "Controllable", name="trimcontrol", id=self.ids(), flags="GainLike", value=1)
        if kind != "midi" or tr.get("_inst") or tr.get("_default_kit"):   # carried devices and plug-ins: where Live has them, before the sends
            from hypnomix.project import als_devices as AD
            for plan in tr.get("plans", []):
                plan._proc_el = AD.write(rt, plan, self.ids, channels=2)
        sends = tr.get("aux", []) if kind != "midi" or tr.get("_inst") or tr.get("_default_kit") else []   # no instrument: nothing to send yet
        for s in [s for s in sends if s["pre"]]:
            self.send(rt, s)
        amp = sub(rt, "Processor", id=self.ids(), name="Amp", active=1, user_latency=0, use_user_latency=0, type="amp")
        vol_pts = self.secs(tr["auto"]["volume"]) if tr["auto"].get("volume") else None
        alist(sub(amp, "Automation"), self.ids, "gain", vol_pts, "Exponential", play=True)
        vol = vol_pts[0][1] if vol_pts else tr["volume"]
        sub(amp, "Controllable", name="gaincontrol", id=self.ids(), flags="GainLike", value=f"{min(2.0, vol):.12g}")
        for s in [s for s in sends if not s["pre"]]:
            self.send(rt, s)
        sub(rt, "Processor", id=self.ids(), name=f"meter-{name}", active=1, user_latency=0, use_user_latency=0,
            type="meter")
        mo = sub(rt, "Processor", id=self.ids(), name=name, active=1, user_latency=0, use_user_latency=0,
                 own_input=1, own_output=0, output=name, type="main-outs", role="Main")
        sub(mo, "PannerShell", bypassed=0, user_panner="", linked_to_route=1)
        sub(rt, "Slavable")
        if kind in ("audio", "midi"):
            sub(rt, "Controllable", name="monitor", id=self.ids(), flags="RealTime", value=0, monitoring="")
            sub(rt, "Controllable", name="rec-safe", id=self.ids(), flags="Toggle,RealTime", value=0)
            sub(rt, "Controllable", name="rec-enable", id=self.ids(), flags="Toggle,RealTime", value=0)
        if kind == "midi":
            from hypnomix.project import drum_kit as DK
            if tr.get("_default_kit"):
                DK.attach_default_kit(rt, self.ids, tr["_default_kit"], label=tr.get("_default_kit_label") or DK.DEFAULT_KIT_LABEL, session_dir=self.out)
                if tr.get("_mpe_drum") and rt.find("MPE") is None:
                    from hypnomix.project import live_mpe as LM
                    sub(rt, "MPE", zone="lower", members=15, member_bend_range=LM.BEND_RANGE, global_bend_range=2)
            elif tr.get("_default_kit_fallback"):
                DK.attach_silent_label(rt, tr["_default_kit_fallback"])
        return rt

    @staticmethod
    def _propagate_solo(tracks, out_of):
        """Write the solo counts the engine keeps between routes. The engine only works these out when solo is pressed,
        never when a session loads, so a set saved with a track soloed inside a group would load with the group bus
        silenced by that solo (and the Master with it). A soloed route counts once on every route it feeds (its group
        buses and the returns its sends reach) and once on every route that feeds it (the tracks inside a soloed
        group), as the engine itself would have saved them."""
        soloed = [tr for tr in tracks if tr.get("solo") and tr.get("route_el") is not None]
        if not soloed:
            return
        by_name = {tr["ardour_name"]: tr for tr in tracks if tr.get("route_el") is not None}
        feeds = {}
        for tr in by_name.values():
            outs = set()
            to = out_of.get(tr["ardour_name"])
            if to in by_name:
                outs.add(to)
            for s in tr.get("aux") or []:
                if s.get("target_name") in by_name:
                    outs.add(s["target_name"])
            outs.discard(tr["ardour_name"])
            feeds[tr["ardour_name"]] = outs
        fed_by = {n: set() for n in by_name}
        for n, outs in feeds.items():
            for o in outs:
                fed_by[o].add(n)

        def reach(start, graph):
            seen, todo = set(), list(graph.get(start, ()))
            while todo:
                n = todo.pop()
                if n in seen or n == start:
                    continue
                seen.add(n)
                todo.extend(graph.get(n, ()))
            return seen

        up = {n: 0 for n in by_name}
        down = {n: 0 for n in by_name}
        for tr in soloed:
            for n in reach(tr["ardour_name"], feeds):
                up[n] += 1
            for n in reach(tr["ardour_name"], fed_by):
                down[n] += 1
        for n, tr in by_name.items():
            if not (up[n] or down[n]):
                continue
            ctl = tr["route_el"].find("./Controllable[@name='solo']")
            if ctl is not None:
                ctl.set("soloed-by-upstream", str(up[n]))
                ctl.set("soloed-by-downstream", str(down[n]))

    def send(self, rt, s):
        p = sub(rt, "Processor", id=self.ids(), name=s["target_name"], active=1, user_latency=0, use_user_latency=0,
                own_input=1, own_output=1, type="intsend", role="Aux", bitslot=s["bitslot"], selfdestruct=0,
                target=s["target_id"], allow_feedback=0)
        au = sub(p, "Automation")
        raw_pts = self.secs(s["auto"]) if s.get("auto") else None
        pts = [(t, 0.0 if v <= SEND_OFF else min(2.0, v)) for t, v in raw_pts] if raw_pts else None
        raw_val = pts[0][1] if pts else s["value"]
        val = 0.0 if raw_val <= SEND_OFF else min(2.0, raw_val)
        alist(au, self.ids, "send", pts, "Exponential", play=True, default=f"{val:.12g}")
        sh = sub(p, "PannerShell", bypassed=0, user_panner="", linked_to_route=1)
        sub(sh, "Panner", uri="http://ardour.org/plugin/panner_2in2out", type="Equal Power Stereo")
        self.pannable(p, 0.0)
        sub(p, "Controllable", name="polarity-invert", id=self.ids(), flags="Toggle", value=0)
        sub(p, "Controllable", name="gaincontrol", id=self.ids(), flags="GainLike,InlineControl",
            value=f"{val:.12g}")

    # ---- regions
    def _stretch_keys(self, tr, als_dir):
        """(path, rate) of every clip of this audio track that audio_regions() will ask a stretched copy for, in
        the clips' order (the same walk: a crossfade into a clip moves its start, and so its speed, a little)."""
        prev_end, prev_fo_beats = None, 0.0
        for c in tr.get("clips") or ():
            s_beat, e_beat = _v(c, "./CurrentStart", float), _v(c, "./CurrentEnd", float)
            if s_beat is None or e_beat is None:
                continue
            muted = _v(c, "./Disabled", _true, False)
            path = clip_source(c, als_dir)
            if path is None or not path.is_file():
                if not muted:
                    prev_end, prev_fo_beats = e_beat, 0.0
                continue
            pre_beats = (
                prev_fo_beats
                if (not muted and _v(c, "./Fades/CrossfadeInState", int, 0) != 0
                    and prev_end is not None and abs(prev_end - s_beat) <= 1e-3 and prev_fo_beats > 0)
                else 0.0
            )
            try:
                rate = clip_pieces(c, self.tempo, pre_beats=pre_beats)[1]["rate"]
            except (TypeError, ValueError, ZeroDivisionError, OverflowError):
                rate = 1.0                                      # audio_regions() meets it and says what is wrong
            if math.isfinite(rate) and rate > 0 and abs(rate - 1.0) > 1e-6:
                yield path, rate
            if not muted:
                prev_end, prev_fo_beats = e_beat, _v(c, "./Fades/FadeOutLength", float, 0.0)

    def _stretch_ahead(self, tracks, srcs):
        """Make the set's stretched copies before the tracks are written, a few at a time (Sources.prestretch):
        on a set with many warped clips nearly all of an import is Rubber Band, one clip after another."""
        als_dir = self.song["path"].parent
        wanted = []
        for tr in tracks:
            if tr.get("kind") == "audio":
                wanted.extend(self._stretch_keys(tr, als_dir))
        if len(wanted) > 1:
            self.at = "stretching warped audio"
            srcs.prestretch(wanted)

    def _filler_at_recorded_speed(self, clone, als_dir, main_keys):
        """A warped clip placed as outside-loop filler would get a stretched copy of its own: minutes of Rubber
        Band on a set with hundreds of unused takes, for material kept only for reference. Unless the song's own
        clips need that very copy anyway (then it costs nothing), the clip is rewritten here to play the same stretch
        of its file unwarped, at the speed it was recorded. -> seconds of the file it plays, or None when the clip
        stays as it is."""
        if not _v(clone, "./IsWarped", _true, False):
            return None
        path = clip_source(clone, als_dir)
        try:
            info = clip_pieces(clone, self.tempo)[1]
        except (TypeError, ValueError, ZeroDivisionError, OverflowError):
            return None
        rate, markers = info["rate"], info.get("warp_markers")
        if not markers or len(markers) < 2 or not (math.isfinite(rate) and rate > 0) or abs(rate - 1.0) <= 1e-6:
            return None
        if path is not None and Sources._key(path, rate) in main_keys:
            return None
        s_b, e_b = _v(clone, "./CurrentStart", float), _v(clone, "./CurrentEnd", float)
        ls, le = _v(clone, "./Loop/LoopStart", float, 0.0), _v(clone, "./Loop/LoopEnd", float, 0.0)
        rel = _v(clone, "./Loop/StartRelative", float, 0.0)
        loop_on = _v(clone, "./Loop/LoopOn", _true, False)
        if s_b is None or e_b is None or e_b <= s_b:
            return None
        to_src = lambda b: warp_interp(markers, b)
        pos, need, total, guard = ls + rel, e_b - s_b, 0.0, 0   # the same walk as clip_pieces(), in file seconds
        while need > 1e-9 and guard < 10000:
            guard += 1
            stop = le if (loop_on and le > pos) else pos + need
            take = min(need, stop - pos)
            if take <= 1e-12:
                break
            total += to_src(pos + take) - to_src(pos)
            need -= take
            pos = ls if loop_on else pos + take
        src0, loop0 = to_src(ls + rel), to_src(ls)
        loop1 = to_src(le) if loop_on else src0 + total
        if not (math.isfinite(total) and total > 0.02 and math.isfinite(src0) and loop0 <= src0 < loop1):
            return None
        if not loop_on:
            loop0 = src0

        def put(xpath, value):
            parent = clone
            for tag in xpath.split("/"):
                node = parent.find(f"./{tag}")
                parent = node if node is not None else ET.SubElement(parent, tag)
            parent.set("Value", value)
        put("IsWarped", "false")
        put("Loop/LoopStart", f"{loop0:.9f}")
        put("Loop/LoopEnd", f"{loop1:.9f}")
        put("Loop/StartRelative", f"{src0 - loop0:.9f}")
        for ev in clone.findall("./Envelopes/Envelopes/ClipEnvelope/Automation/Events/*"):
            try:                                                # clip envelopes: from beats to seconds of the file
                tm = float(ev.get("Time"))
            except (TypeError, ValueError):
                continue
            if math.isfinite(tm) and tm > LIVE_EARLY:
                ev.set("Time", f"{to_src(tm):.9f}")
        return total

    def audio_regions(self, tr, playlist, sources_el, regions_el, srcs):
        als_dir = self.song["path"].parent
        made = 0
        clips = list(tr["clips"])
        prev_end = None
        prev_fo_beats = 0.0
        for idx, c in enumerate(clips):
            cname = _v(c, "./Name", str, "") or "clip"
            self.at = f"track {tr['name']!r}, clip {cname!r}"
            path = clip_source(c, als_dir)
            s_beat, e_beat = _v(c, "./CurrentStart", float), _v(c, "./CurrentEnd", float)
            if s_beat is None or e_beat is None:
                self.report["notes"].append(f"{tr['name']} / {cname}: the set gives it no readable start or end: left out")
                continue
            muted = _v(c, "./Disabled", _true, False)
            fo_beats = _v(c, "./Fades/FadeOutLength", float, 0.0)
            where = f"{tr['name']} / {cname} (bar {s_beat / (self.song['num'] * 4 / self.song['den']) + 1:.0f})"
            self.groove_note(c, where)
            if path is None or not path.is_file():
                self.report["missing"].append(f"{where}: {path.name if path else 'no file'}")
                if not muted:
                    prev_end, prev_fo_beats = e_beat, 0.0
                continue
            pre_beats = (
                prev_fo_beats
                if (not muted and _v(c, "./Fades/CrossfadeInState", int, 0) != 0
                    and prev_end is not None and abs(prev_end - s_beat) <= 1e-3 and prev_fo_beats > 0)
                else 0.0
            )
            pieces, info = clip_pieces(c, self.tempo, pre_beats=pre_beats)
            rate = info["rate"]
            if not (math.isfinite(rate) and rate > 0):      # markers that stand still or run backwards over the clip
                self.report["notes"].append(f"{where}: its warp markers do not move forward through the audio here: "
                                            f"placed at normal speed")
                rate = info["rate"] = 1.0
                info["kind"] = "straight"
            if info.get("truncated") and pieces:
                placed = sum(pc[1] for pc in pieces)
                self.report["notes"].append(f"{where}: its loop is very short, so only its first {len(pieces)} passes "
                                            f"({placed:.1f} s) are placed; the rest of the clip is left out")
            straight = abs(rate - 1.0) <= 1e-6
            self.sound_changes(c, where, info, straight)
            try:
                path.resolve().relative_to(als_dir.resolve())
            except ValueError:
                self.outside[str(path)] = self.outside.get(str(path), 0) + 1
            if info["warped"] and info["markers"] >= 2:
                if info["kind"] != "bent" and not straight:
                    self.report["warped"].append(dict(where=where, rate=rate))
                if info.get("tempo_follow"):
                    self.report["notes"].append(f"{where}: warped, and the set's tempo changes: the clip is "
                                                f"placed at its start tempo's speed (Live would follow the tempo)")
            orig_for_warp = None
            warp_err = None
            want_warp = bool(info["warped"] and info["kind"] == "bent" and info.get("warp_markers"))
            if want_warp:
                orig_for_warp = srcs.add(path, 1.0)
            use_rate = 1.0 if straight else rate
            got = None
            if not straight:
                try:
                    got = srcs.add(path, use_rate)
                except Exception as e:
                    self.report["notes"].append(f"{where}: could not make the stretched copy ({e}); placed "
                                                f"unstretched")
                    use_rate = 1.0
            if got is None:
                got = srcs.add(path, 1.0)
                use_rate = 1.0
            if got is None:
                if info["warped"] and info["kind"] == "bent":
                    self.report["bent"].append(dict(where=where, markers=info["markers"], drift=info["drift_ms"],
                                                    rate=rate))
                self.report["missing"].append(f"{where}: {path.name} could not be read")
                if not muted:
                    prev_end, prev_fo_beats = e_beat, 0.0
                continue
            next_is_xfade = False
            if not muted and fo_beats > 0:
                next_act = next(
                    (nc for nc in clips[idx + 1:]
                     if not _v(nc, "./Disabled", _true, False)
                     and _v(nc, "./CurrentStart", float) is not None
                     and _v(nc, "./CurrentEnd", float) is not None),
                    None,
                )
                if next_act is not None:
                    ns_beat = _v(next_act, "./CurrentStart", float)
                    if (
                        ns_beat is not None
                        and abs(e_beat - ns_beat) <= 1e-3
                        and _v(next_act, "./Fades/CrossfadeInState", int, 0) != 0
                    ):
                        np_src = clip_source(next_act, als_dir)
                        if np_src is not None and np_src.is_file():
                            _, n_info = clip_pieces(next_act, self.tempo, pre_beats=fo_beats)
                            next_is_xfade = n_info.get("pre_sec", 0.0) > 0
            names, src_len = got
            sids = self.source_ids(names, sources_el, regions_el, src_len)
            if len(sids) == 1:
                sids = sids * 2                      # a mono file plays on both sides of the stereo track, as in Live
            fi, fo = clip_fades(c, self.tempo, pre_sec=info.get("pre_sec", 0.0))
            gain = _v(c, "./SampleVolume", float, 1.0)
            env = clip_volume_envelope(c, tr)
            if other_clip_envelopes(c, tr):
                self.report["uncarried_env"].append(f"{where}: {other_clip_envelopes(c, tr)} clip envelope(s) "
                                                    f"other than volume")
            any_warp_stored = False
            warp_sids = None                         # the warp map is in frames of the ORIGINAL file, not a stretched copy
            if want_warp and orig_for_warp is not None and use_rate != 1.0:
                warp_sids = self.source_ids(orig_for_warp[0], sources_el, regions_el, orig_for_warp[1])
                if len(warp_sids) == 1:
                    warp_sids = warp_sids * 2
            for k, (ts, length, src, cpos, cbeat) in enumerate(pieces):
                src = src / use_rate if use_rate != 1.0 else src
                if src < 0:                          # the clip starts before its file: silence until the file starts
                    ts, length, src = ts - src, length + src, 0.0
                if src + length > src_len + 1e-6:
                    cut = src + length - src_len
                    if cut > 0.005:
                        self.report["clamped"].append(f"{where}: runs {cut:.2f} s past the end of its file (silence "
                                                      f"in Live): region ends with the file")
                    length = src_len - src
                if length <= 1.0 / self.sr:
                    continue
                first, last = k == 0, k == len(pieces) - 1
                renv = None
                if env:
                    renv = self.region_envelope(env, info["warped"] and info["markers"] >= 2, cpos, cbeat,
                                                ts, length)
                w_anc = None
                if want_warp and orig_for_warp is not None and warp_err is None:
                    _, orig_len = orig_for_warp
                    all_wms = info["warp_markers"]
                    # Keep only markers spanning this piece (bounding markers + interior markers)
                    # so out-of-range warp markers from earlier/later in a long recording cannot
                    # corrupt or invalidate this region's WarpMap.
                    piece_end_b = cpos + (length / max(60.0 / self.tempo.bpm_at(cbeat), 1e-9))
                    lo_i = 0
                    for i_m, (bm, _) in enumerate(all_wms):
                        if bm <= cpos + 1e-6:
                            lo_i = i_m
                    hi_i = len(all_wms) - 1
                    for i_m in range(len(all_wms) - 1, -1, -1):
                        if all_wms[i_m][0] >= piece_end_b - 1e-6:
                            hi_i = i_m
                    local_wms = all_wms[lo_i:hi_i + 1] if hi_i > lo_i else all_wms
                    pairs = [(sec, self.tempo.seconds(cbeat + (b - cpos))) for b, sec in local_wms]
                    # natural frames count from the region's own start (timeline = position + natural - start),
                    # which is in frames of the stretched copy when one plays; source frames are the original's
                    anc, err = build_warp_map(pairs, ts, src, orig_len, self.sr,
                                              pad_s=60.0 / self.tempo.bpm_at(cbeat))
                    if err:
                        warp_err = err
                    else:
                        w_anc = anc
                        any_warp_stored = True
                xfade_in = first and info.get("pre_sec", 0.0) > 0
                xfade_out = last and next_is_xfade
                self.region(
                    playlist, cname, sids, ts, length, src, gain, muted,
                    fi if first else 0.0, fo if last else 0.0, renv,
                    warp_anchors=w_anc, warp_sids=warp_sids,
                    opaque=0 if xfade_in else 1,
                    fi_shape="power",
                    fo_shape="power",
                )
                made += 1
            if not muted:
                prev_end, prev_fo_beats = e_beat, fo_beats
            if info["warped"] and info["kind"] == "bent":
                self.report["bent"].append(dict(where=where, markers=info["markers"], drift=info["drift_ms"],
                                                rate=rate, why=warp_err))
                if any_warp_stored and warp_err is None:
                    self.report["warp_carried"].append(dict(where=where, markers=info["markers"]))
        return made

    def mixer_extras(self, tr):
        """Track settings that change what you hear and have no equivalent here (split stereo pan, the crossfader's
        A / B side): listed in the report."""
        if tr.get("split_pan"):
            left, right = tr["split_pan"]
            self.report["split_pan"].append(f"{tr['name']}: left channel panned {left:+.2f}, right channel {right:+.2f} "
                                            f"(-1 = full left, +1 = full right); here the plain Pan value is used")
        if tr.get("xfade"):
            self.report["crossfade"].append(f"{tr['name']}: assigned to crossfader side {tr['xfade']}")

    def groove_note(self, c, where):
        """A clip with a groove from Live's groove pool: Live moves its notes or audio in time (and in velocity) by the
        groove, scaled by the set's global groove amount. Not carried: the clip plays as placed."""
        gid = _v(c, "./GrooveSettings/GrooveId", str, "-1")
        if gid in (None, "-1", ""):
            return
        name, active = self.song.get("grooves", {}).get(gid, ("a groove not in the set's pool", True))
        amount = self.song.get("groove_amount", 100.0)
        if active and amount > 0:
            self.report["groove"].append(f"{where}: groove {name!r} (global groove amount {amount:g})")

    def sound_changes(self, c, where, info, straight):
        """Live settings of an audio clip that change what it sounds like and that this session does not carry."""
        pc, pf = _v(c, "./PitchCoarse", float, 0.0), _v(c, "./PitchFine", float, 0.0)
        if abs(pc) > 1e-9 or abs(pf) > 1e-9:
            self.report["pitch"].append(f"{where}: transposed {pc:+g} semitones" + (f", detune {pf:+g} cents" if pf else ""))
        if info["warped"] and info["markers"] >= 2 and not straight and _v(c, "./WarpMode", int, None) == 3:
            self.report["repitch"].append(f"{where}: Re-Pitch plays it x{info['rate']:.4f} with its pitch moving "
                                          f"{12 * math.log2(info['rate']):+.2f} semitones; here it is stretched with the pitch kept")
        if any(abs(_v(c, f"./Fades/{k}", float, 0.0)) > 1e-9 for k in
               ("FadeInCurveSkew", "FadeInCurveSlope", "FadeOutCurveSkew", "FadeOutCurveSlope")):
            self.report["fadeshape"].append(f"{where}: fade curve shape (skew / slope): straight-line fades here")
        if _v(c, "./Fades/CrossfadeInState", int, 0):
            how = "equal-power fades here" if info.get("pre_sec", 0.0) > 0 else "plain fades here"
            self.report["fadeshape"].append(f"{where}: crossfade into the clip before it: {how}")

    def region_envelope(self, env, warped, cpos, cbeat, ts, length):
        """Clip envelope points (in the clip's own time: beats when warped, seconds when not) -> region seconds.
        cpos is where in the clip's content this region starts, cbeat the song beat it starts on."""
        env = dedupe_points(env)
        if warped:
            ts_ = np.array([self.tempo.seconds(cbeat + (b - cpos)) - ts for b, _ in env])
        else:
            ts_ = np.array([b - cpos for b, _ in env])
        vs = np.array([max(0.0, min(2.0, v)) for _, v in env])
        inner = [(float(t), float(v)) for t, v in zip(ts_, vs) if 0.0 < t < length]
        pts = [(0.0, float(np.interp(0.0, ts_, vs)))] + inner + [(length, float(np.interp(length, ts_, vs)))]
        return pts

    def source_ids(self, names, sources_el, regions_el, src_len):
        key = tuple(names)
        if key in self.src_ids:
            return list(self.src_ids[key])
        ids = []
        for fn in names:
            sid = self.ids()
            sub(sources_el, "Source", name=fn, take_id="", type="audio", flags="", id=sid, natural_position="a0",
                channel=0, origin="", gain=1)
            ids.append(sid)
        attrs = dict(name=Path(names[0]).stem.split("%")[0], muted=0, opaque=1, locked=0, video_locked=0, automatic=0,
                     whole_file=1, import_=0, external=0, sync_marked=0, left_of_split=0, right_of_split=0, hidden=0,
                     position_locked=0, valid_transients=0, start="a0", length=f"{a(src_len)}@a0",
                     sync_position="a0", ancestral_start="a0", ancestral_length="a0@a0", stretch=1, shift=1,
                     layering_index=0, tags="", contents=0, rgroup=0, envelope_active=0, default_fade_in=0,
                     default_fade_out=0, fade_in_active=1, fade_out_active=1, fade_before_fx=0, scale_amplitude=1,
                     id=self.ids(), type="audio", first_edit="nothing")
        rg = sub(regions_el, "Region", **{k.rstrip("_"): v for k, v in attrs.items()})
        for i, sid in enumerate(ids):
            rg.set(f"source-{i}", sid)
            rg.set(f"master-source-{i}", sid)
        rg.set("channels", str(len(ids)))
        self.src_ids[key] = ids
        return list(ids)

    def region(self, playlist, name, sids, ts, length, src, gain, muted, fi, fo, env, warp_anchors=None, warp_sids=None,
               opaque=1, fi_shape="linear", fo_shape="linear"):
        if fi + fo > length:                       # Live never lets the two fades overlap; keep their proportion
            k = length / (fi + fo)
            fi, fo = fi * k, fo * k
        attrs = dict(name=name, muted=int(muted), opaque=int(opaque), locked=0, video_locked=0, automatic=0, whole_file=0,
                     import_=0, external=0, sync_marked=0, left_of_split=0, right_of_split=0, hidden=0,
                     position_locked=0, valid_transients=0, start=a(src), length=f"{a(length)}@{a(ts)}",
                     sync_position="a0", ancestral_start="a0", ancestral_length="a0@a0", stretch=1, shift=1,
                     layering_index=self.layer, tags="", contents=0, rgroup=0, envelope_active=int(bool(env)),
                     default_fade_in=0, default_fade_out=0, fade_in_active=int(fi > 0), fade_out_active=int(fo > 0),
                     fade_before_fx=0, scale_amplitude=f"{gain:.12g}", id=self.ids(), type="audio",
                     first_edit="nothing")
        self.layer += 1
        rg = sub(playlist, "Region", **{k.rstrip("_"): v for k, v in attrs.items()})
        for i, sid in enumerate(sids):
            rg.set(f"source-{i}", sid)
            rg.set(f"master-source-{i}", sid)
        rg.set("channels", str(len(sids)))
        e = sub(rg, "Envelope")
        if env:
            alist(e, self.ids, "envelope", env, "Exponential")
        else:
            e.set("default", "yes")
        for tag, L, rising, shape in (("FadeIn", fi, True, fi_shape), ("FadeOut", fo, False, fo_shape)):
            node = sub(rg, tag)
            if L <= 0:
                node.set("default", "yes")
                continue
            from hypnomix.project.ardour_edit import fade_curve
            curve = fade_curve(shape, n=17 if shape == "power" else 9)
            pts = (
                [(x * L, g) for x, g in curve]
                if rising
                else [(x * L, g) for (x, _), (_, g) in zip(curve, reversed(curve))]
            )
            alist(node, self.ids, "fadein" if rising else "fadeout", pts, "Curved")
        if warp_anchors:
            wm = sub(rg, "WarpMap", original_sources=" ".join(warp_sids or sids))
            for nat, src_f in warp_anchors:
                sub(wm, "Anchor", natural=nat, source=src_f)
        return rg

    def midi_extras(self, tr, c, k):
        """MIDI clip settings that shape how the notes play and are not carried (the notes themselves are)."""
        part = []
        notes = c.findall("./Notes/KeyTracks/KeyTrack/Notes/MidiNoteEvent")
        if any(_f(n.get("Probability"), 1.0) < 0.999 for n in notes):
            part.append("note probabilities below 100%")
        if any(abs(_f(n.get("VelocityDeviation"), 0.0)) > 1e-9 for n in notes):
            part.append("velocity deviations")
        envs = len(c.findall("./Envelopes/Envelopes/ClipEnvelope"))
        if envs:
            part.append(f"{envs} controller envelope(s) (pitch bend, mod wheel ...)")
        if part:
            self.report["midi_extra"].append(f"{tr['name']} / MIDI clip {k + 1}: " + ", ".join(part))

    def midi_mpe(self, tr, k, src, path, notes, expr, other, length):
        """A clip whose notes carry their own pressure, slide or bend: written as MPE (one member channel per note),
        the values set to hold, and the track's MPE mode switched on (lower zone, 15 members, bend 48 and 2)."""
        from hypnomix.project import live_mpe as LM
        from hypnomix.project import mpe as MP
        ev, facts = LM.events(notes, expr)
        path.write_bytes(LM.smf(ev, length))
        for prm in [pat.format(c=c) for c in range(16) for _, pat in MP.INTERP]:
            sub(src, "InterpolationStyle", parameter=prm, style="Discrete")
        rt = tr.get("route_el")
        if rt is not None and rt.find("MPE") is None:
            sub(rt, "MPE", zone="lower", members=15, member_bend_range=LM.BEND_RANGE, global_bend_range=2)
        line = (f"{tr['name']} / MIDI clip {k + 1}: {facts['with_expression']} of {facts['notes']} note(s) with their "
                f"own pressure, slide or bend, each on its own channel (2 to 16)")
        if facts["pooled"]:
            line += (f"; the {facts['pooled']} note(s) with no expression of their own are together on channel 16 "
                     f"(more than 15 sounding at once)")
        if facts["shared"]:
            line += f"; {facts['shared']} note(s) had to share a channel (more than 15 sounding at once)"
        if other:
            line += f"; {other} per-note list(s) for another controller left out"
        self.report["midi_mpe"].append(line)

    def midi_regions(self, tr, playlist, sources_el, midi_dir):
        made = 0
        for k, c in enumerate(tr["clips"]):
            s, e = _v(c, "./CurrentStart", float), _v(c, "./CurrentEnd", float)
            self.at = f"track {tr['name']!r}, MIDI clip {k + 1}"
            if s is None or e is None:
                self.report["notes"].append(f"{tr['name']} / MIDI clip {k + 1}: the set gives it no readable start or "
                                            f"end: left out")
                continue
            if e <= s:
                continue
            from hypnomix.project import live_mpe as LM
            try:
                expr, other = LM.clip_expression(c)
            except ValueError as err:
                expr, other = {}, 0
                if not tr.get("_plain"):
                    self.report["notes"].append(f"{tr['name']} / MIDI clip {k + 1}: its per-note pressure, slide and "
                                                   f"bend are not carried ({err}); the notes are")
            notes = _apply_midi_effects(midi_notes(c, ids=bool(expr)), tr.get("_midi_fx") or ())
            if not tr.get("_plain"):                    # the simple copy's clips were listed on the original
                self.midi_extras(tr, c, k)
                self.groove_note(c, f"{tr['name']} / MIDI clip {k + 1}")
            # not <track>-N.mid: Ardour's own capture files. Unique (case-insensitively), so two tracks whose
            # names clean to the same text (non-ASCII names, say) never share or overwrite a file
            stem = short_stem(re.sub(r'[^\w ().-]', '-', tr['ardour_name']).strip() or "MIDI")
            fn, i = f"{stem} (Live clip {k + 1}).mid", 2
            while fn.lower() in self.midi_names:
                fn, i = f"{stem} (Live clip {k + 1}) {i}.mid", i + 1
            self.midi_names.add(fn.lower())
            sid = self.ids()
            src = sub(sources_el, "Source", name=fn, take_id="", type="midi", flags="Writable,CanRename", id=sid,
                      origin="")
            if tr.get("_plain"):
                notes, expr = [n[:4] for n in notes], {}      # the simple copy: plain notes on one channel
            elif expr and _drum(tr):
                # A drum kit plays one channel and ignores per-note bend/pressure. Written as MPE the notes land on
                # channels 2-16 with a +-48 st bend range, so the kit plays them detuned. Plain notes instead.
                notes, expr = [n[:4] for n in notes], {}
                self.report["notes"].append(f"{tr['name']} / MIDI clip {k + 1}: a drum track, so its per-note "
                                               f"pressure, slide and bend were left out and the notes written "
                                               f"plainly (a drum kit does not play them)")
            if expr:
                try:
                    self.midi_mpe(tr, k, src, midi_dir / fn, notes, expr, other, e - s)
                    notes = [n[:4] for n in notes]
                except ValueError as err:               # too much to sample, or a gap a MIDI file cannot hold
                    notes, expr = [n[:4] for n in notes], {}
                    self.report["notes"].append(f"{tr['name']} / MIDI clip {k + 1}: its per-note pressure, slide "
                                                   f"and bend are not carried ({err}); the notes are")
            if not expr:
                write_smf(midi_dir / fn, notes, e - s)
            name = _v(c, "./Name", str, "") or tr["name"]
            rg = sub(playlist, "Region", name=name, muted=int(_v(c, "./Disabled", _true, False)), opaque=0, locked=0,
                     video_locked=0, automatic=0, whole_file=0, external=0, sync_marked=0, left_of_split=0,
                     right_of_split=0, hidden=0, position_locked=0, valid_transients=0, start="b0",
                     length=f"b{int(round((e - s) * TICKS))}@b{int(round(s * TICKS))}", sync_position="b0",
                     ancestral_start="b0", ancestral_length="b0@b0", stretch=1, shift=1, layering_index=self.layer,
                     tags="", contents=0, rgroup=0, id=self.ids(), type="midi", first_edit="nothing")
            rg.set("source-0", sid)
            rg.set("master-source-0", sid)
            self.layer += 1
            tr.setdefault("notes", 0)
            tr["notes"] += len(notes)
            made += 1
        return made

    # ---- MPE tracks: a plain MIDI copy and an audio stem
    def _is_mpe_capable_midi_track(self, tr):
        if not isinstance(tr, dict) or tr.get("kind") != "midi":
            return False
        if tr.get("_inst") or tr.get("_mpe_drum"):
            return True
        from hypnomix.project import drum_kit as DK
        if not DK.is_drum_track(tr):
            return True
        if tr.get("el") is not None:
            from hypnomix.project import als_devices as AD
            plans, _ = AD.chain(tr["el"], self.song.get("live_major"), tr.get("other_auto"), tempo=self.tempo.bpm)
            if any(getattr(p, "instrument", False) for p in plans):
                return True
            if DK.sfizz_available() and DK.extract_ableton_drum_pads(tr.get("el"), include_synth_pads=True):
                return True
        return False

    def has_mpe(self, tr):
        """True when at least one clip of this MIDI track is written as MPE (the same test midi_regions makes)."""
        from hypnomix.project import live_mpe as LM
        if tr["kind"] != "midi" or tr.get("_plain") or not self._is_mpe_capable_midi_track(tr):
            return False
        for c in tr["clips"]:
            s, e = _v(c, "./CurrentStart", float), _v(c, "./CurrentEnd", float)
            if s is None or e is None or e <= s:
                continue
            try:
                expr, _ = LM.clip_expression(c)
                if expr:
                    mnotes = _apply_midi_effects(midi_notes(c, ids=True), _collect_midi_effects(tr.get("el")))
                    LM.smf(LM.events(mnotes, expr)[0], e - s)
                    return True
            except ValueError:
                continue
        return False

    def _match_stem_in_dir(self, folder, name):
        """Find a readable audio stem matching `name` inside `folder`, or `(None, None)`."""
        if folder is None or not Path(folder).is_dir():
            return None, None
        try:
            have = {p.name.lower(): p for p in Path(folder).iterdir() if p.is_file()}
        except OSError:
            return None, None
        stripped = re.sub(r"^\d+[-\s]+", "", name).strip()
        cands = [name, name.replace("|", "_"), legal(name)]
        if stripped and stripped != name:
            cands.extend([stripped, legal(stripped)])
        for base in dict.fromkeys(cands):
            for sfx in ("", " (dry)", " (stem)", "_dry", "-dry"):
                for ext in (".wav", ".aif", ".aiff", ".flac"):
                    target = (base + sfx + ext).lower()
                    p = have.get(target)
                    if p is None:   # Live's "All Individual Tracks" export names each file "<export name> [N-]<track>.wav"
                        pat = re.compile(r"(?:^|[\s_-])(?:\d+[-\s]+)?" + re.escape((base + sfx + ext).lower()) + r"$")
                        hits = [q for k, q in have.items() if pat.search(k)]
                        p = min(hits, key=lambda q: len(q.name)) if hits else None
                    if p is not None:
                        try:
                            sf.info(str(p))
                        except Exception as err:
                            return None, f"{p.name} could not be read ({err})"
                        return p, None
        return None, None

    def find_stem(self, name):
        """(path, None) of the stem file for a Live track name in the --stems folder, (None, why) when there is none."""
        if self.stems is None:
            return None, None
        if not self.stems.is_dir():
            return None, f"the stems folder {self.stems} does not exist"
        return self._match_stem_in_dir(self.stems, name)

    def find_track_stem(self, tr):
        """Locate an existing stem or freeze audio file for MIDI track `tr`.
        Returns `(path, is_wet_export, why)`: checks `--stems`, FreezeSequencer clips, and project `Stems*`/`Renders*` dirs."""
        name = tr["name"]
        if self.stems is not None:
            p, why = self.find_stem(name)
            if p is not None or why is not None:
                return p, True, why
        als_dir = self.song["path"].parent
        el = tr.get("el")
        if el is not None:
            for fc in el.findall(".//FreezeSequencer//AudioClip"):
                fp = clip_source(fc, als_dir)
                if fp is not None and fp.is_file():
                    try:
                        if sf.info(str(fp)).frames > 0:
                            return fp, True, None
                    except Exception:
                        pass
        cand_dirs = []
        try:
            for item in als_dir.iterdir():
                if item.is_dir() and re.match(r"^(stems?|renders?|exports?|bounces?)\b", item.name, re.I):
                    try:
                        mt = item.stat().st_mtime
                    except OSError:
                        mt = 0.0
                    cand_dirs.append((mt, item))
        except OSError:
            pass
        freeze_dir = als_dir / "Samples" / "Processed" / "Freeze"
        if freeze_dir.is_dir():
            try:
                cand_dirs.append((freeze_dir.stat().st_mtime, freeze_dir))
            except OSError:
                pass
        # Also auto-discover Ableton-exported reference stems in project/Desktop import-reference & Stems folders
        song_stem = self.song["path"].stem
        ref_dirs = [
            als_dir / "import-reference",
            Path.home() / "Desktop" / "HypnoMix" / song_stem / "Stems",
            Path.home() / "Desktop" / "HypnoMix" / song_stem / "stems",
            Path.home() / "Desktop" / "HypnoMix" / song_stem / "import-reference",
        ]
        for rd in ref_dirs:
            if rd.is_dir():
                try:
                    cand_dirs.append((rd.stat().st_mtime - 1e6, rd))   # lower priority than explicit Stems/Freeze in project
                except OSError:
                    pass
        cand_dirs.sort(key=lambda x: x[0], reverse=True)
        for _mt, d in cand_dirs:
            p, _ = self._match_stem_in_dir(d, name)
            if p is not None:
                is_dry = bool(re.search(r"\bdry\b", d.name + " " + p.stem, re.I))
                return p, not is_dry, None
        return None, False, None

    def _track_timeline_notes_sec(self, tr):
        """Return `[(start_s, end_s, key, vel), ...]` across active main-lane MIDI clips on `tr`."""
        clips = tr.get("_main_clips") if tr.get("_main_clips") is not None else tr.get("clips", ())
        midi_fx = tr.get("_midi_fx") if tr.get("_midi_fx") is not None else _collect_midi_effects(tr.get("el"))
        out = []
        for c in clips:
            if _v(c, "./Disabled", _true, False):
                continue
            s, e = _v(c, "./CurrentStart", float), _v(c, "./CurrentEnd", float)
            if s is None or e is None or e <= s:
                continue
            for nb, nd, key, vel in _apply_midi_effects(midi_notes(c, ids=False), midi_fx):
                t0 = self.tempo.seconds(s + nb)
                t1 = self.tempo.seconds(s + nb + nd)
                if t1 > t0:
                    out.append((t0, t1, int(key), float(vel)))
        out.sort(key=lambda x: (x[0], x[2]))
        return out

    def _render_dry_midi_track_wav(self, tr, tmp_dir):
        """Synthesize or sample-render a dry stereo WAV stem for MIDI track `tr` into `tmp_dir`."""
        from hypnomix.app import daw_sounds
        from hypnomix.project import drum_kit as DK

        notes_sec = self._track_timeline_notes_sec(tr)
        arr_end_b = max(float(self.song.get("arrangement_end_beat") or 0.0), 4.0)
        end_s = max([self.tempo.seconds(arr_end_b)] + [n[1] + 0.25 for n in notes_sec])
        end_s = min(600.0, max(1.0, end_s))
        n_frames = max(self.sr, int(round(end_s * self.sr)))
        buf = np.zeros((n_frames, 2), dtype=np.float32)

        sfz_regions = {}
        kit_rel = tr.get("_default_kit")
        if kit_rel and str(kit_rel).endswith(".sfz") and (self.out / kit_rel).is_file():
            sfz_path = self.out / kit_rel
            base_dir = sfz_path.parent
            for ln in sfz_path.read_text(encoding="utf-8", errors="replace").splitlines():
                ln_s = ln.strip()
                if not ln_s.startswith("<region>"):
                    continue
                ms = re.search(r"\bsample=([^\s]+)", ln_s)
                mk = re.search(r"\bkey=(\d+)", ln_s)
                if not ms or not mk:
                    continue
                wav_p = base_dir / ms.group(1)
                if not wav_p.is_file():
                    continue
                key_i = int(mk.group(1))
                lovel = int(re.search(r"\blovel=(\d+)", ln_s).group(1)) if re.search(r"\blovel=(\d+)", ln_s) else 1
                hivel = int(re.search(r"\bhivel=(\d+)", ln_s).group(1)) if re.search(r"\bhivel=(\d+)", ln_s) else 127
                vol_db = float(re.search(r"\bvolume=([+-]?\d+(?:\.\d+)?)", ln_s).group(1)) if re.search(r"\bvolume=([+-]?\d+(?:\.\d+)?)", ln_s) else 0.0
                pan_pct = float(re.search(r"\bpan=([+-]?\d+(?:\.\d+)?)", ln_s).group(1)) if re.search(r"\bpan=([+-]?\d+(?:\.\d+)?)", ln_s) else 0.0
                off_f = int(re.search(r"\boffset=(\d+)", ln_s).group(1)) if re.search(r"\boffset=(\d+)", ln_s) else 0
                end_m = re.search(r"\bend=(\d+)", ln_s)
                end_f = int(end_m.group(1)) if end_m else None
                tr_semi = float(re.search(r"\btranspose=([+-]?\d+)", ln_s).group(1)) if re.search(r"\btranspose=([+-]?\d+)", ln_s) else 0.0
                tn_cents = float(re.search(r"\btune=([+-]?\d+)", ln_s).group(1)) if re.search(r"\btune=([+-]?\d+)", ln_s) else 0.0
                grp = int(re.search(r"\bgroup=(\d+)", ln_s).group(1)) if re.search(r"\bgroup=(\d+)", ln_s) else 0
                sfz_regions.setdefault(key_i, []).append(
                    (wav_p, lovel, hivel, vol_db, pan_pct, off_f, end_f, tr_semi + tn_cents / 100.0, grp)
                )

        wav_cache = {}
        note_cache = {}
        is_drum = bool(sfz_regions or DK.is_drum_track(tr))
        events_rendered = []

        for t0, t1, key, vel in notes_sec:
            at = int(round(t0 * self.sr))
            if at < 0 or at >= n_frames:
                continue
            v_int = max(1, min(127, int(round(vel))))
            if key in sfz_regions:
                reg = next((r for r in sfz_regions[key] if r[1] <= v_int <= r[2]), sfz_regions[key][0])
                wav_p, _lo, _hi, vol_db, pan_pct, off_f, end_f, semi_tot, grp = reg
                ckey = (str(wav_p), off_f, end_f, round(semi_tot, 3))
                snd = wav_cache.get(ckey)
                if snd is None:
                    try:
                        raw, w_sr = sf.read(str(wav_p), dtype="float32", always_2d=True)
                        s1 = (end_f + 1) if end_f is not None else len(raw)
                        snd = DK._slice_resample_f32(raw, w_sr, self.sr, off_f, s1, semi_tot)
                        if snd is not None:
                            if snd.ndim == 1:
                                snd = np.stack([snd, snd], axis=1)
                            elif snd.shape[1] == 0:
                                snd = None
                            elif snd.shape[1] == 1:
                                snd = np.stack([snd[:, 0], snd[:, 0]], axis=1)
                            elif snd.shape[1] > 2:
                                snd = snd[:, :2]
                    except Exception:
                        snd = None
                    wav_cache[ckey] = snd
                if snd is None or len(snd) == 0:
                    continue
                gain = (10.0 ** (vol_db / 20.0)) * (0.3 + 0.7 * (v_int / 127.0))
                pan = max(-1.0, min(1.0, pan_pct / 100.0))
                gl = gain * (1.0 - max(0.0, pan))
                gr = gain * (1.0 + min(0.0, pan))
                seg = np.stack([snd[:, 0] * gl, snd[:, 1] * gr], axis=1)
                events_rendered.append((at, grp, seg))
            elif is_drum:
                from hypnomix.project import stem_import as SI
                voice = SI._drum_voice_for_pitch(key)
                snd = note_cache.get(("drum", voice))
                if snd is None:
                    mono = daw_sounds.hit("clean", voice).astype(np.float32)
                    if self.sr != daw_sounds.SR:
                        mono = DK._resample_f32(mono, daw_sounds.SR, self.sr)
                    snd = np.stack([mono, mono], axis=1)
                    note_cache[("drum", voice)] = snd
                amp = (v_int / 127.0) * 0.45
                grp = 17 if key in (42, 44, 46) else 0
                events_rendered.append((at, grp, snd * amp))
            else:
                dur_s = max(0.06, min(6.0, t1 - t0))
                qdur = round(dur_s, 2)
                ckey = ("keys", key, qdur)
                snd = note_cache.get(ckey)
                if snd is None:
                    st = daw_sounds._note("keys", key, qdur).astype(np.float32)
                    if self.sr != daw_sounds.SR:
                        ch0 = DK._resample_f32(st[:, 0], daw_sounds.SR, self.sr)
                        ch1 = DK._resample_f32(st[:, 1], daw_sounds.SR, self.sr)
                        n_m = min(len(ch0), len(ch1))
                        st = np.stack([ch0[:n_m], ch1[:n_m]], axis=1)
                    snd = st
                    note_cache[ckey] = snd
                amp = (v_int / 127.0) * 0.40
                events_rendered.append((at, 0, snd * amp))

        for idx, (at, grp, seg) in enumerate(events_rendered):
            avail = min(len(seg), n_frames - at)
            if grp > 0:
                for nxt_at, nxt_grp, _ in events_rendered[idx + 1:]:
                    if nxt_grp == grp and nxt_at > at:
                        avail = min(avail, nxt_at - at)
                        break
            if avail <= 0:
                continue
            chunk = seg[:avail]
            if avail < len(seg) and avail > 8:
                fn = min(avail, max(4, int(round(0.003 * self.sr))))
                chunk = chunk.copy()
                chunk[-fn:, :] *= np.linspace(1.0, 0.0, fn, dtype=np.float32)[:, None]
            buf[at: at + avail] += chunk

        np.clip(buf, -1.0, 1.0, out=buf)
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(tr.get("ardour_name") or tr["name"] or "midi")).strip("_") or "midi"
        out_wav = Path(tmp_dir) / f"{safe}_dry_stem.wav"
        i = 2
        while out_wav.exists():
            out_wav = Path(tmp_dir) / f"{safe}_dry_stem_{i}.wav"
            i += 1
        sf.write(str(out_wav), buf, self.sr, subtype="FLOAT")
        return out_wav

    def add_mpe_extras(self, tracks):
        """After each MIDI track with MPE clips: when --stems holds that track's export (and dry_midi_stems is not
        handling all MIDI stems), an audio track "<name> (stem)" with the MPE track muted; when no stem is present,
        dry_midi_stems is off, and the track is not a drum track, a muted plain-notes copy "<name> (simple)"."""
        from hypnomix.project import drum_kit as DK
        out = []
        for tr in tracks:
            out.append(tr)
            if not self.has_mpe(tr):
                continue
            row = dict(name=tr["name"], stem_file=None, why=None, simple_made=False)
            self.report["mpe_tracks"].append(row)
            if self.dry_midi_stems:
                tr["_mpe_report_row"] = row
                continue
            path, _is_wet, why = self.find_track_stem(tr)
            row["why"] = why
            if path is not None:
                row["stem_file"] = path.name
                stem = dict(mixer(None, f"{tr['name']} (stem)"), kind="audio", live_id=f"{tr['live_id']}-stem",
                            group=tr["group"], colour=tr["colour"], devices=[], el=None, delay=None,
                            output=tr["output"], clips=[], take_lanes=0, session_clips=0, return_index=None,
                            sends=[dict(s) for s in tr["sends"]], _extra=True, _stem_path=path, regions=0)
                tr["_stem_track"] = stem
                tr["_active_stem_track"] = stem
                out.append(stem)
                tr["muted"] = True                         # the stem plays it: not doubled
                tr["auto"] = dict(tr["auto"], speaker=None)
            elif not DK.is_drum_track(tr):
                simple = dict(tr, name=f"{tr['name']} (simple)", live_id=f"{tr['live_id']}-simple", muted=True, solo=False,
                              _plain=True, _extra=True, devices=[], sends=[dict(s) for s in tr["sends"]],
                              auto=dict(tr["auto"], speaker=None), regions=0, notes=0)
                out.append(simple)
                row["simple_made"] = True
        tracks[:] = out

    def _insert_dry_midi_stem_tracks(self, tracks, used, tmp_stem_dir):
        """When `dry_midi_stems=True`, create a companion audio stem track below EVERY MIDI track (including drums
        and live VST3/AU instrument tracks). By default the audio stem is ON (unmuted) and the MIDI track stays
        OFF (muted) so playback matches Ableton immediately while keeping the full MIDI & plugin chain editable."""
        created = {}
        for tr in tracks:
            if tr["kind"] != "midi" or tr.get("_extra"):
                continue
            stem_path, is_wet_export, why = self.find_track_stem(tr)
            if stem_path is None:
                stem_path = self._render_dry_midi_track_wav(tr, tmp_stem_dir)
                is_wet_export = False
            stem_name = f"{tr['name']} (Stem)"
            base = legal(stem_name)
            aname, idx = base, 2
            while aname.lower() in {u.lower() for u in used}:
                aname, idx = f"{base} {idx}", idx + 1
            used.add(aname)
            # For dry rendered stems (not post-FX Ableton exports), carry the MIDI track's post-instrument FX chain
            # and track automation so EQ, compression, saturation, utility, and volume/pan/send automation stay active.
            if is_wet_export:
                stem_plans = []
                stem_auto = mixer(None, stem_name)["auto"]
            else:
                import copy as _copy
                stem_plans = [
                    _copy.deepcopy(pl) for pl in (tr.get("plans") or ())
                    if not getattr(pl, "instrument", False)
                ]
                stem_auto = _copy.deepcopy(tr.get("auto") or mixer(None, stem_name)["auto"])
                stem_auto["speaker"] = None
            stem_tr = dict(
                mixer(None, stem_name),
                kind="audio",
                live_id=f"{tr['live_id']}-dry-stem",
                ardour_name=aname,
                parent=tr.get("parent"),
                group=tr["group"],
                colour=tr["colour"],
                devices=[],
                plans=stem_plans,
                device_entries=[],
                el=None,
                delay=None,
                output=tr["output"],
                clips=[],
                take_lanes=0,
                session_clips=0,
                return_index=None,
                sends=[dict(s) for s in tr["sends"]],
                auto=stem_auto,
                muted=False,
                volume=1.0 if is_wet_export else tr["volume"],
                pan=0.0 if is_wet_export else tr["pan"],
                _extra=True,
                _stem_path=stem_path,
                regions=0,
            )
            tr["muted"] = True
            tr["auto"] = dict(tr["auto"], speaker=None)
            tr["_active_stem_track"] = stem_tr
            tr["_stem_track"] = stem_tr
            if tr.get("_mpe_report_row") is not None:
                tr["_mpe_report_row"]["why"] = why
                tr["_mpe_report_row"]["stem_file"] = stem_path.name
                tr["_mpe_report_row"]["stem_track"] = aname
            self.report["midi_stems"].append({
                "midi_track": tr["name"],
                "stem_track": aname,
                "midi_muted": bool(tr["muted"]),
                "stem_muted": bool(stem_tr["muted"]),
                "source": stem_path.name,
            })
            created[id(tr)] = stem_tr

        if not created:
            return
        new_tracks = []
        i = 0
        while i < len(tracks):
            cur = tracks[i]
            new_tracks.append(cur)
            if id(cur) in created:
                if i + 1 < len(tracks) and tracks[i + 1].get("_plain") and str(tracks[i + 1].get("live_id", "")).startswith(f"{cur['live_id']}-"):
                    new_tracks.append(tracks[i + 1])
                    i += 1
                new_tracks.append(created[id(cur)])
            i += 1
        tracks[:] = new_tracks

    def _prepare_post_loop_filler(self, tracks):
        """Collect clips/recordings outside the active arrangement loop brace (Session View clips, TakeLanes comping
        takes, Disabled clips, clips before LoopStart, and orphan Samples/Recorded or Samples/Processed files) and
        place them sequentially starting 4 bars after bar-aligned max(loop_end, arrangement_end)."""
        als_dir = self.song["path"].parent
        bar_q = self.song["num"] * 4.0 / self.song["den"]
        if bar_q <= 0:
            bar_q = 4.0

        referenced = set()
        for el in self.song["root"].findall(".//SampleRef/FileRef"):
            p_raw = _v(el, "./Path", str, "")
            r_raw = _v(el, "./RelativePath", str, "")
            for cand in ([Path(p_raw)] if p_raw else []) + ([als_dir / r_raw] if r_raw else []):
                try:
                    if cand.is_file():
                        referenced.add(str(cand.resolve()))
                except OSError:
                    pass

        arr_end = 0.0
        for tr in tracks:
            tr["_main_clips"] = list(tr["clips"])
            for c in tr["clips"]:
                eb = _v(c, "./CurrentEnd", float)
                if eb is not None and arr_end < eb <= MAX_SONG_BEATS:
                    arr_end = eb
        self.song["arrangement_end_beat"] = arr_end

        loop_on = bool(self.song.get("loop_on"))
        loop_start = float(self.song.get("loop_start") or 0.0)
        loop_end = float(self.song.get("loop_end") or 0.0)
        if not (abs(loop_start) <= MAX_SONG_BEATS and abs(loop_end) <= MAX_SONG_BEATS):
            loop_on, loop_start, loop_end = False, 0.0, 0.0     # a damaged loop brace: as if the set had none
        has_brace = (loop_end > loop_start) and (loop_on or loop_start > 0.0)
        brace_lo = loop_start if has_brace else 0.0
        brace_hi = loop_end if (loop_on and loop_end > loop_start) else arr_end
        base_end = max(loop_end if loop_end > loop_start else 0.0, arr_end)
        aligned_end = math.ceil(max(0.0, base_end) / bar_q - 1e-9) * bar_q if base_end > 0 else 0.0
        filler_start = aligned_end + 4.0 * bar_q

        def _beats_for_seconds(start_beat, dur_sec):
            t_start = self.tempo.seconds(start_beat)
            t_goal = t_start + max(0.05, dur_sec)
            lo_b, hi_b = start_beat, start_beat + max(4.0, dur_sec * max(self.tempo.bpm, 20.0) / 15.0)
            while self.tempo.seconds(hi_b) < t_goal and hi_b - start_beat < 100000.0:
                hi_b *= 2.0
            for _ in range(32):
                mid = 0.5 * (lo_b + hi_b)
                if self.tempo.seconds(mid) < t_goal:
                    lo_b = mid
                else:
                    hi_b = mid
            return max(0.25, hi_b - start_beat)

        def _audio_sig(c):
            p = clip_source(c, als_dir)
            if p is None or not p.is_file():
                return None
            ls = _v(c, "./Loop/LoopStart", float, 0.0)
            le = _v(c, "./Loop/LoopEnd", float, 0.0)
            return ("audio", str(p.resolve()), round(ls, 2), round(le, 2))

        def _midi_sig(c):
            s_c, e_c = _v(c, "./CurrentStart", float), _v(c, "./CurrentEnd", float)
            ls = _v(c, "./Loop/LoopStart", float, 0.0)
            le = _v(c, "./Loop/LoopEnd", float, 4.0)
            if s_c is None or e_c is None or e_c <= s_c:
                tmp_c = ET.fromstring(ET.tostring(c, encoding="unicode"))
                for tag_nm, val in (("CurrentStart", ls), ("CurrentEnd", max(ls + 0.25, le))):
                    node = tmp_c.find(f"./{tag_nm}")
                    if node is None:
                        node = ET.SubElement(tmp_c, tag_nm)
                    node.set("Value", str(val))
                ns = midi_notes(tmp_c, ids=False)
            else:
                ns = midi_notes(c, ids=False)
            if not ns:
                return None
            return ("midi", tuple((round(n[0], 3), round(n[1], 3), int(n[2])) for n in ns[:64]))

        main_keys = set()                                       # the stretched copies the song's own clips need
        for tr in tracks:
            if tr["kind"] == "audio":
                main_keys.update(Sources._key(p_main, r_main) for p_main, r_main in self._stretch_keys(tr, als_dir))

        any_filler = False
        for tr in tracks:
            if tr["kind"] not in ("audio", "midi") or tr.get("el") is None:
                continue
            seen_sigs = set()
            pre_loop_outside = []
            disabled_main = []
            kept_main = []
            for c in tr["clips"]:
                sb = _v(c, "./CurrentStart", float)
                eb = _v(c, "./CurrentEnd", float)
                dis = _v(c, "./Disabled", _true, False)
                if dis:
                    disabled_main.append(("disabled clip", c))
                    kept_main.append(c)
                    continue
                if has_brace and eb is not None and eb <= brace_lo + 1e-6:
                    pre_loop_outside.append(("pre-loop clip", c))
                    kept_main.append(c)
                    continue
                kept_main.append(c)
                if sb is not None and eb is not None and eb > brace_lo and (not loop_on or sb < brace_hi or brace_hi <= brace_lo):
                    sig = _audio_sig(c) if tr["kind"] == "audio" else _midi_sig(c)
                    if sig is not None:
                        seen_sigs.add(sig)
            tr["clips"] = kept_main
            tr["_main_clips"] = list(kept_main)

            want_tag = "AudioClip" if tr["kind"] == "audio" else "MidiClip"
            candidates = []
            for cs in tr["el"].findall(".//ClipSlotList/ClipSlot"):
                for sc in cs.findall(f".//{want_tag}"):
                    candidates.append(("Session clip", sc))
            for tl in tr["el"].findall("./TakeLanes/TakeLanes/TakeLane"):
                for tc in tl.findall(f".//{want_tag}"):
                    candidates.append(("take-lane clip", tc))
            candidates.extend(pre_loop_outside)
            candidates.extend(disabled_main)

            cursor = filler_start
            added_here = 0
            unwarped_here = 0
            for kind_lbl, raw_c in candidates:
                if added_here >= 64:
                    break
                sig = _audio_sig(raw_c) if tr["kind"] == "audio" else _midi_sig(raw_c)
                if sig is None or sig in seen_sigs:
                    continue
                seen_sigs.add(sig)
                clone = ET.fromstring(ET.tostring(raw_c, encoding="unicode"))
                s_old = _v(clone, "./CurrentStart", float)
                e_old = _v(clone, "./CurrentEnd", float)
                ls = _v(clone, "./Loop/LoopStart", float, 0.0)
                le = _v(clone, "./Loop/LoopEnd", float, 0.0)
                if s_old is not None and e_old is not None and e_old > s_old + 1e-4:
                    dur_b = e_old - s_old
                elif le > ls + 1e-4:
                    if tr["kind"] == "audio" and not _v(clone, "./IsWarped", _true, False):
                        dur_b = _beats_for_seconds(cursor, le - ls)
                    else:
                        dur_b = le - ls
                elif tr["kind"] == "audio":
                    p_src = clip_source(clone, als_dir)
                    try:
                        dur_s = float(sf.info(str(p_src)).duration) if p_src else 0.0
                    except Exception:
                        dur_s = _probe_seconds(p_src) or 0.0
                    if dur_s <= 0.02:
                        continue
                    dur_b = _beats_for_seconds(cursor, dur_s)
                    lp_node = clone.find("./Loop/LoopEnd")
                    if lp_node is not None:
                        lp_node.set("Value", str(dur_s))
                else:
                    dur_b = bar_q
                dur_b = max(0.25, min(dur_b, 512.0))
                clone.set("Time", f"{cursor:.6f}")
                for tname, val in (("CurrentStart", cursor), ("CurrentEnd", cursor + dur_b)):
                    node = clone.find(f"./{tname}")
                    if node is None:
                        node = ET.SubElement(clone, tname)
                    node.set("Value", f"{val:.6f}")
                dis_node = clone.find("./Disabled")
                if dis_node is None:
                    dis_node = ET.SubElement(clone, "Disabled")
                dis_node.set("Value", "false")
                nm_node = clone.find("./Name")
                if nm_node is not None and not (nm_node.get("Value") or "").strip():
                    nm_node.set("Value", kind_lbl)
                if tr["kind"] == "audio":
                    played_s = self._filler_at_recorded_speed(clone, als_dir, main_keys)
                    if played_s is not None:                    # its length is now that of the audio it plays
                        dur_b = max(0.25, min(_beats_for_seconds(cursor, played_s), 512.0))
                        clone.find("./CurrentEnd").set("Value", f"{cursor + dur_b:.6f}")
                        unwarped_here += 1
                tr["clips"].append(clone)
                cursor = math.ceil((cursor + dur_b + 0.25) / bar_q - 1e-9) * bar_q
                added_here += 1
                any_filler = True
            if added_here:
                self.report["filler"].append(f"{tr['name']}: {added_here} outside-loop clip(s) placed from bar {int(filler_start // bar_q) + 1}")
            if unwarped_here:
                self.report["filler"].append(f"{tr['name']}: {unwarped_here} warped outside-loop clip(s) play at the "
                                             f"speed they were recorded (no stretched copy is made for filler)")

        # Scan Samples/Recorded and Samples/Processed for unreferenced orphan audio recordings
        orphan_files = []
        seen_orphans = set()
        for sub_rel in ("Samples/Recorded", "Samples/Processed"):
            base_d = als_dir / sub_rel
            if not base_d.is_dir():
                continue
            try:
                found_paths = sorted(base_d.rglob("*"))
            except OSError:
                continue
            for fp in found_paths:
                try:
                    if not fp.is_file():
                        continue
                    if fp.suffix.lower() in (".asd", ".als", ".json", ".txt", ".md"):
                        continue
                    if "freeze" in [pt.lower() for pt in fp.relative_to(base_d).parts[:-1]]:
                        continue
                    rp = str(fp.resolve())
                    if rp in referenced or rp in seen_orphans:
                        continue
                    if audio_container(fp) is None:
                        continue
                    seen_orphans.add(rp)
                    orphan_files.append(fp)
                except OSError:
                    continue

        if orphan_files:
            orphan_clips = []
            cursor = filler_start
            for idx, fp in enumerate(orphan_files[:64], 1):
                try:
                    dur_s = float(sf.info(str(fp)).duration)
                except Exception:
                    dur_s = _probe_seconds(fp) or 0.0
                if dur_s <= 0.02:
                    continue
                dur_b = _beats_for_seconds(cursor, dur_s)
                c_el = ET.Element("AudioClip", {"Id": str(90000 + idx), "Time": f"{cursor:.6f}"})
                ET.SubElement(c_el, "Name", {"Value": fp.stem})
                ET.SubElement(c_el, "CurrentStart", {"Value": f"{cursor:.6f}"})
                ET.SubElement(c_el, "CurrentEnd", {"Value": f"{cursor + dur_b:.6f}"})
                lp = ET.SubElement(c_el, "Loop")
                ET.SubElement(lp, "LoopStart", {"Value": "0"})
                ET.SubElement(lp, "LoopEnd", {"Value": f"{dur_s:.6f}"})
                ET.SubElement(lp, "StartRelative", {"Value": "0"})
                ET.SubElement(lp, "LoopOn", {"Value": "false"})
                ET.SubElement(c_el, "IsWarped", {"Value": "false"})
                ET.SubElement(c_el, "SampleVolume", {"Value": "1"})
                ET.SubElement(c_el, "Disabled", {"Value": "false"})
                sr_el = ET.SubElement(c_el, "SampleRef")
                fr_el = ET.SubElement(sr_el, "FileRef")
                ET.SubElement(fr_el, "Path", {"Value": str(fp)})
                try:
                    rel_s = str(fp.relative_to(als_dir))
                except ValueError:
                    rel_s = fp.name
                ET.SubElement(fr_el, "RelativePath", {"Value": rel_s})
                orphan_clips.append(c_el)
                cursor = math.ceil((cursor + dur_b + 0.25) / bar_q - 1e-9) * bar_q
            if orphan_clips:
                filler_tr = dict(
                    mixer(None, "Recorded Filler (Outside Loop)"),
                    kind="audio",
                    live_id="filler-recorded-outside-loop",
                    group="-1",
                    colour=13,
                    devices=[],
                    el=None,
                    delay=None,
                    output="AudioOut/Main",
                    clips=orphan_clips,
                    _main_clips=[],
                    take_lanes=0,
                    session_clips=0,
                    return_index=None,
                    _extra=True,
                )
                tracks.append(filler_tr)
                any_filler = True
                self.report["filler"].append(
                    f"Recorded Filler (Outside Loop): {len(orphan_clips)} unreferenced recording(s) from Samples/Recorded or Samples/Processed"
                )

        return filler_start if any_filler else None

    @staticmethod
    def _extract_sc_routing(d):
        """Inspect `<SideChain>` / `<Sidechain>` on `Compressor2`, `GlueCompressor`, `Gate`, `MultibandDynamics`.
        Returns `dict(target, track_id, upper, lower, gain, post_mixer)` when sidechain is enabled, else `None`."""
        if d is None or d.tag not in ("Compressor2", "GlueCompressor", "Gate", "MultibandDynamics"):
            return None
        sc = d.find("./SideChain")
        if sc is None:
            sc = d.find("./Sidechain")
        sc_on = False
        if sc is not None:
            for sw_name in ("OnOff", "On"):
                sw = sc.find(f"./{sw_name}")
                if sw is not None:
                    man = sw.find("./Manual")
                    raw = man.get("Value") if man is not None and man.get("Value") is not None else sw.get("Value")
                    if raw is not None:
                        sc_on = _true(raw)
                        break
        if not sc_on:
            sc_on = _v(d, "./SideChainOn/Manual", _true, False)
        if not sc_on or sc is None:
            return None
        target = (
            _v(sc, ".//RoutedInput//Target", str, "")
            or _v(sc, ".//AudioFrom//Target", str, "")
            or _v(sc, "./RoutingTarget", str, "")
            or _v(sc, ".//Target", str, "")
        ).strip()
        tid = (
            _v(sc, "./TrackId", str, "")
            or _v(sc, ".//TrackId", str, "")
        ).strip()
        if not tid and target:
            m = re.search(r"Track\.(\d+)", target)
            if m:
                tid = m.group(1)
        upper = (
            _v(sc, ".//RoutedInput//UpperDisplayString", str, "")
            or _v(sc, ".//AudioFrom//UpperDisplayString", str, "")
            or _v(sc, ".//UpperDisplayString", str, "")
        ).strip()
        lower = (
            _v(sc, ".//RoutedInput//LowerDisplayString", str, "")
            or _v(sc, ".//AudioFrom//LowerDisplayString", str, "")
            or _v(sc, ".//LowerDisplayString", str, "")
        ).strip()
        gain = _v(sc, "./Volume/Manual", float, None)
        if gain is None:
            gain = _v(sc, ".//RoutedInput/Volume/Manual", float, None)
        if gain is None:
            gain = _v(sc, ".//AudioFrom/Volume/Manual", float, 1.0)
        post_mixer = bool(re.search(r"PostMixer|Post\s*Mixer", target + " " + lower, re.I))
        return {
            "target": target,
            "track_id": tid,
            "upper": upper,
            "lower": lower,
            "gain": max(0.0, float(gain if gain is not None else 1.0)),
            "post_mixer": post_mixer,
        }

    @staticmethod
    def _resolve_sc_source_track(sc_info, host_tr, by_live, tracks):
        """Resolve `sc_info` to a source track dict in `tracks`, guarding against self-keying and bus feedback."""
        if not sc_info:
            return None
        tgt = sc_info["target"]
        upper = sc_info["upper"]
        tid = sc_info["track_id"]
        src_tr = None
        if tid and tid in by_live:
            src_tr = by_live[tid]
        elif tgt and tgt != "AudioIn/None" and not tgt.endswith("/None"):
            m = re.search(r"Track\.(\d+)", tgt)
            if m and m.group(1) in by_live:
                src_tr = by_live[m.group(1)]
        if src_tr is None and upper and upper.lower() not in ("no input", "none", "ext. in", "external"):
            u_low = upper.lower()
            u_strip = re.sub(r"^\d+[-\s]+", "", u_low).strip()
            for cand in tracks:
                if cand.get("_extra"):
                    continue
                cn = cand["name"].lower()
                if cn == u_low or (u_strip and re.sub(r"^\d+[-\s]+", "", cn).strip() == u_strip):
                    src_tr = cand
                    break
        if src_tr is None or src_tr is host_tr:
            return None
        if src_tr.get("kind") == "group" and not src_tr.get("bus"):
            return None
        # Prevent feedback: host_tr must not feed src_tr (e.g. child keying its own parent group bus)
        cur = host_tr.get("parent") if isinstance(host_tr, dict) else None
        while cur is not None:
            if cur is src_tr:
                return None
            cur = cur.get("parent")
        return src_tr

    @staticmethod
    def _build_sidechain_ace_plan(d, src_tr, sc_info, live_major, macros=None):
        """Convert a sidechain-keyed `Compressor2`, `GlueCompressor`, `Gate`, or `MultibandDynamics` into
        `ACE Compressor (stereo)` (`urn:ardour:a-comp#stereo`) with `Sidechain=1` (`sidech` port 9 = 1)."""
        from hypnomix.project import als_devices as AD

        clone = ET.fromstring(ET.tostring(d, encoding="unicode"))
        for sc_tag in ("SideChain", "Sidechain"):
            sc_el = clone.find(f"./{sc_tag}")
            if sc_el is not None:
                for sw_tag in ("OnOff", "On"):
                    sw_el = sc_el.find(f"./{sw_tag}")
                    if sw_el is not None:
                        m_el = sw_el.find("./Manual")
                        if m_el is not None:
                            m_el.set("Value", "false")
                        else:
                            sw_el.set("Value", "false")
        scon = clone.find("./SideChainOn/Manual")
        if scon is not None:
            scon.set("Value", "false")

        notes = []
        active = AD._on(d)
        if d.tag == "Compressor2":
            # Force Peak/RMS compressor path (not Expand) so external sidechain maps to ACE Compressor (stereo)
            mod_el = clone.find("./Model/Manual")
            if mod_el is not None and AD._mman(clone, "Model", 0, macros) == 2:
                mod_el.set("Value", "0")
                notes.append("Expand mode with external sidechain approximated on ACE Compressor (stereo)")
            ps, summary, ns = AD.compressor(clone, macros, keyed=True)
            notes.extend(ns)
        elif d.tag == "GlueCompressor":
            ps, summary, ns = AD.glue(clone, macros)
            notes.extend(ns)
        elif d.tag == "Gate":
            thr_db = max(-60.0, min(0.0, AD._lin_to_db(AD._mman(d, "Threshold", 0.01, macros), -60.0)))
            att = max(0.1, min(100.0, AD._mman(d, "Attack", 1.0, macros)))
            rel = max(1.0, min(2000.0, AD._mman(d, "Release", 150.0, macros)))
            vals = {
                "Threshold": round(thr_db, 3), "Ratio": 10.0, "Attack": round(att, 3),
                "Release": round(rel, 3), "Knee": 0.0, "Makeup": 0.0, "Sidechain": 1, "Enable": 1,
            }
            ps = [AD.Plan("ACE Compressor (stereo)", vals, active)]
            summary = f"threshold {thr_db:.1f} dB, 10:1, attack {att:g} ms, release {rel:g} ms"
            notes.append("sidechain Gate carried on ACE Compressor (stereo)")
        else:  # MultibandDynamics
            thr_vals = [AD._mman(d, f"AboveThreshold{b}", -18.0, macros) for b in ("Low", "Mid", "High") if AD._on(d, f"Active{b}", True)]
            thr_db = max(-60.0, min(0.0, min(thr_vals) if thr_vals else -18.0))
            att = max(0.1, min(100.0, AD._mman(d, "AttackMid", 10.0, macros)))
            rel = max(1.0, min(2000.0, AD._mman(d, "ReleaseMid", 120.0, macros)))
            out_g = max(0.0, min(30.0, AD._mman(d, "OutputGain", 0.0, macros)))
            amt = min(100.0, max(0.0, AD._mman(d, "GlobalAmount", 1.0, macros) * 100.0))
            vals = {
                "Threshold": round(thr_db, 3), "Ratio": 4.0, "Attack": round(att, 3),
                "Release": round(rel, 3), "Knee": 1.0, "Makeup": round(out_g, 2),
                "Sidechain": 1, "Enable": 1,
            }
            if amt < 99.95:
                vals["Mix"] = round(amt, 2)
            ps = [AD.Plan("ACE Compressor (stereo)", vals, active)]
            summary = f"threshold {thr_db:.1f} dB, 4:1, attack {att:g} ms, release {rel:g} ms"
            notes.append("sidechain Multiband Dynamics approximated broadband on ACE Compressor (stereo)")

        if not ps:
            return None, "", []
        comp_plan = ps[0]
        comp_plan.values["Sidechain"] = 1
        raw_gain = float(sc_info["gain"])
        if raw_gain > 2.0:
            boost_db = 20.0 * math.log10(raw_gain / 2.0)
            old_thr = float(comp_plan.values.get("Threshold", -18.0))
            comp_plan.values["Threshold"] = round(max(-60.0, min(0.0, old_thr - boost_db)), 4)
            send_gain = 2.0
            notes.append(f"sidechain gain +{20.0 * math.log10(raw_gain):.1f} dB matched via +6.0 dB send and -{boost_db:.1f} dB threshold offset")
        else:
            send_gain = max(0.0, raw_gain)
        comp_plan._sidechain = {
            "src_tr": src_tr,
            "gain": send_gain,
            "post_mixer": bool(sc_info["post_mixer"]),
            "src_name": src_tr["name"],
        }
        tap_lbl = "post-fader" if sc_info["post_mixer"] else "pre-fader"
        summary = f"{summary}, keyed from '{src_tr['name']}' ({tap_lbl})"
        return ps, summary, notes

    def _plan_route_chain(self, el, host_tr, by_live, tracks, song, is_master=False):
        """Plan devices for `host_tr`, carrying external sidechain compressors (`Compressor2`, `GlueCompressor`,
        `Gate`, `MultibandDynamics`) and keeping any Limiter / Mastering processor at the very end of `Master`."""
        from hypnomix.project import als_devices as AD

        plans, entries = AD.chain(el, song.get("live_major"), host_tr.get("other_auto"), tempo=self.tempo.bpm)
        devs_el = el.find("./DeviceChain/DeviceChain/Devices") if el is not None else None
        top_devs = list(devs_el) if devs_el is not None else []

        # Re-run chain element-by-element only if any sidechain device with a valid source track is present
        has_sc_candidate = False
        for td in top_devs:
            for sub_d in ([td] if td.tag in ("Compressor2", "GlueCompressor", "Gate", "MultibandDynamics")
                          else list(td.iter())):
                sc_info = self._extract_sc_routing(sub_d)
                if sc_info and self._resolve_sc_source_track(sc_info, host_tr, by_live, tracks) is not None:
                    has_sc_candidate = True
                    break
            if has_sc_candidate:
                break

        if has_sc_candidate and len(top_devs) == len(entries):
            new_plans = []
            new_entries = []
            for td in top_devs:
                sc_info = self._extract_sc_routing(td)
                src_tr = self._resolve_sc_source_track(sc_info, host_tr, by_live, tracks) if sc_info else None
                if src_tr is not None:
                    ps, sm, ns = self._build_sidechain_ace_plan(td, src_tr, sc_info, song.get("live_major"))
                    if ps:
                        if not AD._on(td):
                            ns = ["switched off in Live: carried switched off"] + ns
                        new_plans.extend(ps)
                        new_entries.append({
                            "label": device_label(td),
                            "carried": True,
                            "to": " + ".join(p.name for p in ps),
                            "summary": sm,
                            "notes": ns,
                            "tag": td.tag,
                        })
                        self.report["sidechains"].append(f"{host_tr.get('name', 'Master')}: {device_label(td)} keyed from {src_tr['name']}")
                        continue
                elif td.tag in ("AudioEffectGroupDevice", "InstrumentGroupDevice"):
                    # Handle sidechain compressors nested inside a single-branch Audio/Instrument Rack
                    br_tag = "AudioEffectBranch" if td.tag == "AudioEffectGroupDevice" else "InstrumentBranch"
                    ch_path = "./DeviceChain/AudioToAudioDeviceChain/Devices" if td.tag == "AudioEffectGroupDevice" else "./DeviceChain/MidiToAudioDeviceChain/Devices"
                    macros = AD._rack_macros(td)
                    sel = AD._mman(td, "ChainSelector", 0.0, macros)
                    act_brs = []
                    for br in td.findall(f"./Branches/{br_tag}"):
                        g_br = AD._branch_gain(br, sel, macros) if hasattr(AD, "_branch_gain") else 1.0
                        if g_br > 1e-4:
                            act_brs.append((g_br, list(br.find(ch_path) or [])))
                    if len(act_brs) == 1:
                        sub_devs = act_brs[0][1]
                        if any(self._resolve_sc_source_track(self._extract_sc_routing(sd), host_tr, by_live, tracks) is not None for sd in sub_devs):
                            rack_on = AD._on(td)
                            r_plans, r_sums, r_notes = [], [], []
                            for sd in sub_devs:
                                sd_sc = self._extract_sc_routing(sd)
                                sd_src = self._resolve_sc_source_track(sd_sc, host_tr, by_live, tracks) if sd_sc else None
                                if sd_src is not None:
                                    sps, ssm, sns = self._build_sidechain_ace_plan(sd, sd_src, sd_sc, song.get("live_major"), macros=macros)
                                    if sps:
                                        for sp in sps:
                                            if not rack_on:
                                                sp.active = False
                                        r_plans.extend(sps)
                                        r_sums.append(f"{device_label(sd)} -> {' + '.join(sp.name for sp in sps)} ({ssm})")
                                        r_notes.extend(sns)
                                        self.report["sidechains"].append(f"{host_tr.get('name', 'Master')}: {device_label(sd)} keyed from {sd_src['name']}")
                                        continue
                                wrap = ET.Element("Track")
                                dc1 = ET.SubElement(wrap, "DeviceChain")
                                dc2 = ET.SubElement(dc1, "DeviceChain")
                                dvs = ET.SubElement(dc2, "Devices")
                                dvs.append(sd)
                                sps, sents = AD.chain(wrap, song.get("live_major"), host_tr.get("other_auto"), tempo=self.tempo.bpm)
                                for sp in sps:
                                    if not rack_on:
                                        sp.active = False
                                r_plans.extend(sps)
                                for se in sents:
                                    if se.get("carried"):
                                        r_sums.append(f"{se['label']} -> {se['to']}")
                                        r_notes.extend(se.get("notes") or [])
                            if r_plans:
                                new_plans.extend(r_plans)
                                new_entries.append({
                                    "label": device_label(td),
                                    "carried": True,
                                    "to": " + ".join(p.name for p in r_plans),
                                    "summary": "; ".join(r_sums),
                                    "notes": r_notes,
                                    "tag": td.tag,
                                })
                                continue
                wrap = ET.Element(el.tag)
                nm_el = el.find("./Name")
                if nm_el is not None:
                    wrap.append(ET.fromstring(ET.tostring(nm_el, encoding="unicode")))
                dc1 = ET.SubElement(wrap, "DeviceChain")
                dc2 = ET.SubElement(dc1, "DeviceChain")
                dvs = ET.SubElement(dc2, "Devices")
                dvs.append(td)
                sub_p, sub_e = AD.chain(wrap, song.get("live_major"), host_tr.get("other_auto"), tempo=self.tempo.bpm)
                new_plans.extend(sub_p)
                new_entries.extend(sub_e)
            plans, entries = new_plans, new_entries

        if is_master and len(plans) > 1:
            def _master_rank(p):
                txt = f"{getattr(p, 'name', '')} {getattr(p, 'label', '')}"
                if getattr(p, "name", "") == "Hypnomix Limiter" or re.search(r"\b(limit(er)?|brickwall)\b", txt, re.I):
                    return 2
                if re.search(r"\b(maxim[iu]z(er)?|master(ing)?|loudness|clipper)\b", txt, re.I):
                    return 1
                return 0

            plans = [p for _, p in sorted(enumerate(plans), key=lambda ip: (_master_rank(ip[1]), ip[0]))]
            if len(entries) > 1:
                def _entry_rank(ent):
                    if not ent.get("carried"):
                        return 0
                    txt = f"{ent.get('to', '')} {ent.get('label', '')}"
                    if ent.get("tag") == "Limiter" or "Hypnomix Limiter" in txt or re.search(r"\b(limit(er)?|brickwall)\b", txt, re.I):
                        return 2
                    if re.search(r"\b(maxim[iu]z(er)?|master(ing)?|loudness|clipper)\b", txt, re.I):
                        return 1
                    return 0

                entries = [e for _, e in sorted(enumerate(entries), key=lambda ie: (_entry_rank(ie[1]), ie[0]))]
                if len(song.get("main_devices") or []) == len(entries):
                    song["main_devices"] = [e["label"] + ("" if "switched off in Live" not in " ".join(e.get("notes") or []) else " (off)")
                                            for e in entries]

        return plans, entries

    def _wire_sidechains(self, all_routes, start_slot=0):
        """Wire `<Processor type="sidechain">` inside sidechained `ACE Compressor (stereo)` processors and
        insert pre-fader `<Processor type="send" role="Send">` feeds on their source tracks."""
        send_slot = int(start_slot)
        sc_num = 0
        for host_tr in all_routes:
            host_rt = host_tr.get("route_el")
            if host_rt is None:
                continue
            for plan in host_tr.get("plans") or ():
                sc = getattr(plan, "_sidechain", None)
                proc_el = getattr(plan, "_proc_el", None)
                if not sc or proc_el is None:
                    continue
                src_tr = sc["src_tr"]
                if src_tr.get("_active_stem_track") is not None:
                    src_tr = src_tr["_active_stem_track"]
                elif src_tr.get("kind") == "midi" and not (src_tr.get("_inst") or src_tr.get("_default_kit")):
                    if src_tr.get("_stem_track") is not None:
                        src_tr = src_tr["_stem_track"]
                src_rt = src_tr.get("route_el")
                if src_rt is None or src_rt is host_rt:
                    continue

                send_slot += 1
                sc_num += 1
                sc_io_name = f"SC {host_tr['ardour_name']}/{plan.name} {sc_num}"
                send_name = f"send {send_slot}"
                eff_gain = min(2.0, max(0.0, float(sc["gain"])))

                # 1. Sidechain IO processor inside the compressor's <Processor type="lv2">
                sc_proc = sub(
                    proc_el, "Processor",
                    id=self.ids(), name=sc_io_name, active=1,
                    user_latency=0, use_user_latency=0,
                    own_input=1, own_output=1, type="sidechain",
                )
                sc_io = sub(sc_proc, "IO", name=sc_io_name, id=self.ids(), direction="Input", default_type="audio")
                sc_port = sub(sc_io, "Port", name=f"{sc_io_name}/audio_in 1", type="audio", direction="Input")
                sub(sc_port, "Connection", other=f"{send_name}/audio_out 1")
                sub(sc_port, "Connection", other=f"{send_name}/audio_out 2")

                # 2. Pre-fader (or post-fader if Post Mixer) <Processor type="send"> on source route
                snd_proc = ET.Element("Processor", {
                    "id": str(self.ids()),
                    "name": send_name,
                    "active": "1",
                    "user-latency": "0",
                    "use-user-latency": "0",
                    "own-input": "1",
                    "own-output": "1",
                    "type": "send",
                    "role": "Send",
                    "bitslot": str(send_slot),
                    "selfdestruct": "1",
                })
                snd_io = sub(
                    snd_proc, "IO",
                    name=send_name, id=self.ids(), direction="Output", default_type="audio",
                    pretty_name=f"SC {src_tr['ardour_name']} ({send_slot})",
                )
                for ch_idx in (1, 2):
                    sp_el = sub(snd_io, "Port", name=f"{send_name}/audio_out {ch_idx}", type="audio", direction="Output")
                    sub(sp_el, "Connection", other=f"{sc_io_name}/audio_in 1")
                snd_au = sub(snd_proc, "Automation")
                alist(snd_au, self.ids, "bus-send-level", None, "Exponential", play=False, default=f"{eff_gain:.12g}")
                snd_sh = sub(snd_proc, "PannerShell", bypassed=0, user_panner="", linked_to_route=1)
                sub(snd_sh, "Panner", uri="http://ardour.org/plugin/panner_2in2out", type="Equal Power Stereo")
                self.pannable(snd_proc, 0.0)
                sub(snd_proc, "Controllable", name="polarity-invert", id=self.ids(), flags="Toggle", value=0)
                sub(snd_proc, "Controllable", name="gaincontrol", id=self.ids(), flags="GainLike,InlineControl",
                    value=f"{eff_gain:.12g}")

                children = list(src_rt)
                amp_idx = next((idx for idx, ch in enumerate(children)
                                if ch.tag == "Processor" and ch.get("type") == "amp"), None)
                if amp_idx is not None:
                    insert_at = (amp_idx + 1) if sc.get("post_mixer") else amp_idx
                    src_rt.insert(insert_at, snd_proc)
                else:
                    src_rt.append(snd_proc)

    def stem_region(self, tr, playlist, sources_el, regions_el, srcs):
        path = tr["_stem_path"]
        got = srcs.add(path, 1.0)
        if got is None:
            self.report["notes"].append(f"{tr['name']}: the stem {path.name} could not be read: the track is empty")
            return 0
        names, length = got
        sids = self.source_ids(names, sources_el, regions_el, length)
        if len(sids) == 1:
            sids = sids * 2
        self.region(playlist, path.stem, sids, 0.0, length, 0.0, 1.0, False, 0.0, 0.0, None)
        return 1

    # ---- the whole session
    def build(self):
        song, out = self.song, self.out
        audio_dir = out / "interchange" / self.name / "audiofiles"
        midi_dir = out / "interchange" / self.name / "midifiles"
        for d in (audio_dir, midi_dir, out / "analysis", out / "dead", out / "export", out / "externals",
                  out / "peaks", out / "plugins"):
            d.mkdir(parents=True, exist_ok=True)
        warn = song["warnings"]
        srcs = Sources(audio_dir, self.sr, warn, progress=self.progress)
        self.src_ids = {}
        self.midi_names = set()
        self.layer = 0
        tmp_stem_dir = Path(tempfile.mkdtemp(prefix="hypnomix-midi-stems-"))
        try:
            return self._build_session(song, out, audio_dir, midi_dir, srcs, tmp_stem_dir)
        finally:
            srcs.close()
            shutil.rmtree(tmp_stem_dir, ignore_errors=True)

    def _build_session(self, song, out, audio_dir, midi_dir, srcs, tmp_stem_dir):
        root = ET.Element("Session", version="7004", sample_rate=str(self.sr))
        root.attrib = {"version": "7004", "sample-rate": str(self.sr), "name": self.name,
                       "uuid": str(uuid.uuid4()), "session-range-is-free": "1"}
        sub(root, "ProgramVersion", created_with="hypnomix als2ardour", modified_with="hypnomix als2ardour")
        cfg = sub(root, "Config")
        sub(cfg, "Option", name="use-region-fades", value=1)
        sub(cfg, "Option", name="native-file-data-format", value="FormatFloat")
        sub(cfg, "Option", name="native-file-header-format", value="WAVE")
        sub(root, "Metadata")
        sources_el = sub(root, "Sources")
        regions_el = sub(root, "Regions")
        locations = sub(root, "Locations")
        sub(root, "Bundles")
        sub(root, "VCAManager")
        routes = sub(root, "Routes")
        playlists = sub(root, "Playlists")
        sub(root, "UnusedPlaylists")
        groups_el = sub(root, "RouteGroups")

        tracks = song["tracks"]
        arr_end = 0.0
        for tr in tracks:
            tr["_main_clips"] = list(tr["clips"])
            for c in tr["clips"]:
                eb = _v(c, "./CurrentEnd", float)
                if eb is not None and arr_end < eb <= MAX_SONG_BEATS:
                    arr_end = eb
        song["arrangement_end_beat"] = arr_end
        filler_beat = self._prepare_post_loop_filler(tracks) if self.post_loop_filler else None

        # names Ardour can use, unique
        used = {"Master"}
        self.add_mpe_extras(tracks)
        for tr in tracks:
            base = legal(tr["name"])
            n, i = base, 2
            while n.lower() in {u.lower() for u in used}:
                n, i = f"{base} {i}", i + 1
            used.add(n)
            tr["ardour_name"] = n
            if tr.get("delay"):
                v, samples = tr["delay"]
                self.report["delay"].append(f"{tr['name']}: {v:+g} {'samples' if samples else 'ms'} "
                                            f"({'later' if v > 0 else 'earlier'} than the others in Live)")
        for tr in tracks + [dict(self.song["main"], name="Main track")]:
            self.mixer_extras(tr)
        by_live = {str(tr["live_id"]): tr for tr in tracks if tr.get("live_id") is not None}
        for tr in tracks:
            tr["parent"] = by_live.get(str(tr["group"])) if tr["group"] not in (None, "-1") else None

        # groups: a bus when the group does something to the sound of its own
        for tr in tracks:
            if tr["kind"] != "group":
                continue
            own = bool(tr["devices"]) or abs(tr["volume"] - 1) > 1e-6 or abs(tr["pan"]) > 1e-6 or tr["muted"] or \
                any(s["value"] > SEND_OFF or s["auto"] for s in tr["sends"]) or any(tr["auto"].values())
            tr["bus"] = own
        returns = [tr for tr in tracks if tr["kind"] == "return"]
        for r in returns:
            r["is_return"] = True
            r["rid"] = self.ids()

        def dest(tr):
            """Which route's inputs this one feeds: the nearest group bus above it, else the master."""
            p = tr["parent"]
            while p is not None and not p.get("bus"):
                p = p["parent"]
            return p

        master = dict(song["main"], name="Master", ardour_name="Master", kind="master", colour=None,
                      rid=self.ids(), inputs={}, devices=[])
        # devices HypnoDAW's own plug-ins can take (`als_devices.py`) and the installed VST3 / AU plug-ins
        # (`als_plugins.py`): planned per route, listed in the report. A MIDI track gets its chain only when it holds a
        # plug-in instrument (the rest of a MIDI track's devices are not carried).
        from hypnomix.project import als_devices as AD
        main_el = song["root"].find(".//MainTrack")
        if main_el is None:
            main_el = song["root"].find(".//MasterTrack")
        for tr, el in [(master, main_el)] + [(x, x["el"]) for x in tracks]:
            if (tr.get("kind") == "group" and not tr.get("bus")) or el is None:
                tr["plans"], tr["device_entries"] = [], []
                continue
            tr["plans"], tr["device_entries"] = self._plan_route_chain(
                el, tr, by_live, tracks, song, is_master=(tr is master)
            )
            if tr.get("kind") == "midi":
                tr["_midi_fx"] = _collect_midi_effects(el)
                devs_el = el.find("./DeviceChain/DeviceChain/Devices")
                if devs_el is not None and len(devs_el) == len(tr["device_entries"]):
                    for sub_d, ent in zip(list(devs_el), tr["device_entries"]):
                        if sub_d.tag == "DrumGroupDevice":
                            ent["tag"] = sub_d.tag
                        elif sub_d.tag in ("MidiPitcher", "MidiVelocity") and _v(sub_d, "./On/Manual", _true, True):
                            sm, lbl_ovr = _describe_midi_fx(sub_d)
                            if lbl_ovr:
                                ent["label"] = lbl_ovr
                            ent["carried"] = True
                            ent["to"] = "applied to MIDI notes"
                            ent["summary"] = sm
                            ent["tag"] = sub_d.tag
                if any(getattr(p, "instrument", False) for p in tr["plans"]):
                    tr["_inst"] = True
            if tr.get("_extra"):
                tr["device_entries"] = []                  # listed once, on the original
        song["main_entries"] = master["device_entries"]

        built_kits_by_live_id = {}
        als_dir = song.get("project") or song["path"].parent
        for tr in tracks:
            if tr["kind"] == "group" and not tr["bus"]:
                continue
            if tr["kind"] == "midi" and not tr.get("_inst"):
                from hypnomix.project import drum_kit as DK
                from hypnomix.project import live_mpe as LM
                if tr.get("_plain"):
                    lid = str(tr.get("live_id") or "")
                    base_id = lid[:-len("-simple")] if lid.endswith("-simple") else ""
                    k_info = built_kits_by_live_id.get(base_id)
                    if k_info:
                        tr["_default_kit"] = k_info["kit_rel"]
                        tr["_kit_kind"] = k_info["kit_kind"]
                        if k_info.get("label"):
                            tr["_default_kit_label"] = k_info["label"]
                    else:
                        tr["plans"] = []
                        tr["_no_audio_out"] = True
                else:
                    has_mpe = _track_has_mpe_expr(tr)
                    use_sfizz = DK.sfizz_available()
                    pads = DK.extract_ableton_drum_pads(tr.get("el"), include_synth_pads=bool(use_sfizz))
                    if pads or DK.is_drum_track(tr):
                        try:
                            stem_cand, _, _ = self.find_track_stem(tr)
                            tl_notes = self._track_timeline_notes_sec(tr) if stem_cand is not None else None
                            built_sfz = (
                                LM.build_faithful_drum_sfz(
                                    out, tr["ardour_name"], pads, als_dir=als_dir, mpe=has_mpe,
                                    track_el=tr.get("el"), stem_path=stem_cand, timeline_notes=tl_notes,
                                )
                                if (pads and use_sfizz) else None
                            )
                            if built_sfz:
                                kit_rel, n_ok, n_tot, n_undec, n_sliced = built_sfz
                                n_syn = max(0, n_undec - n_sliced)
                                tr["_default_kit"] = kit_rel
                                tr["_kit_kind"] = "ableton_sfz_drum"
                                if n_undec > 0 or n_ok < n_tot:
                                    tr["_drum_needs_stem_playback"] = True
                                if has_mpe:
                                    tr["_mpe_drum"] = True
                                if n_undec == 0:
                                    tr["_default_kit_label"] = (
                                        f"{tr['ardour_name']} ({n_ok}/{n_tot} Ableton kit samples, MPE sampler)"
                                        if has_mpe else f"{tr['ardour_name']} ({n_ok}/{n_tot} Ableton kit samples)"
                                    )
                                elif n_sliced > 0:
                                    tr["_default_kit_label"] = (
                                        f"{tr['ardour_name']} ({n_ok}/{n_tot} pads, {n_sliced} stem-sliced, {n_syn} synthesized, MPE sampler)"
                                        if has_mpe else f"{tr['ardour_name']} ({n_ok}/{n_tot} pads, {n_sliced} stem-sliced, {n_syn} synthesized)"
                                    )
                                else:
                                    tr["_default_kit_label"] = (
                                        f"{tr['ardour_name']} ({n_ok}/{n_tot} pads, {n_syn} synthesized, MPE sampler)"
                                        if has_mpe else f"{tr['ardour_name']} ({n_ok}/{n_tot} pads, {n_syn} synthesized)"
                                    )
                                for ent in tr.get("device_entries", ()):
                                    if ent.get("tag") == "DrumGroupDevice" or ent.get("label") == "Drum Rack":
                                        ent["carried"] = True
                                        ent["to"] = "sfizz MPE drum sampler (.sfz)" if has_mpe else "sfizz drum sampler (.sfz)"
                                        extra_bits = []
                                        if n_sliced:
                                            extra_bits.append(f"{n_sliced} sliced from stem")
                                        if n_syn:
                                            extra_bits.append(f"{n_syn} synthesized")
                                        ent["summary"] = f"{n_ok}/{n_tot} pads" + (f" ({', '.join(extra_bits)})" if extra_bits else "")
                                if (
                                    not tr.get("plans")
                                    and re.search(r"(vintage|acoustic|dust|vinyl|lofi|soul|neo)", tr["name"], re.I)
                                ):
                                    tr["plans"].append(AD.Plan(
                                        "Hypnomix Saturator",
                                        {"Drive": 1.5, "Curve": 1, "Output": 0.0, "Mix": 25.0, "Enable": 1},
                                        True,
                                    ))
                                built_kits_by_live_id[str(tr.get("live_id") or "")] = {
                                    "kit_rel": kit_rel,
                                    "kit_kind": "ableton_sfz_drum",
                                    "label": tr["_default_kit_label"],
                                }
                            else:
                                any_unreadable = False
                                sliced_map = (
                                    LM.slice_isolated_stem_hits(stem_cand, tl_notes or (), {p[0] for p in pads})
                                    if stem_cand is not None else {}
                                )
                                clean_pads = []
                                from hypnomix.app import daw_sounds
                                kit_style = "dusty" if re.search(r"(fly|allee|swing|chop|lofi|vinyl|dust|vintage|soul|neo)", tr["name"], re.I) else "clean"
                                for p_idx, item in enumerate(pads):
                                    mn = item[0]
                                    meta_i = dict(item[4]) if len(item) >= 5 and isinstance(item[4], dict) else {}
                                    if meta_i.get("synth_pad"):
                                        any_unreadable = True
                                        rdata = None
                                    else:
                                        _, rdata, _ = LM.resolve_sample_path(item[1], item[2], als_dir=als_dir)
                                        if rdata is None:
                                            any_unreadable = True
                                    if rdata is None:
                                        if mn in sliced_map:
                                            hit_st, hit_sr = sliced_map[mn]
                                        else:
                                            semi_i = float(meta_i.get("transpose_semi", 0.0)) + float(meta_i.get("transpose_cents", 0.0)) / 100.0
                                            hit_st = DK._synth_pad_stereo_f32(daw_sounds, item[3], mn, semi=semi_i, kit_style=kit_style, meta=meta_i)
                                            hit_sr = daw_sounds.SR
                                        if hit_st is not None and len(hit_st) >= 32:
                                            fb_wav = tmp_stem_dir / f"fb_pad_{tr['live_id']}_{mn}_{p_idx}.wav"
                                            sf.write(str(fb_wav), hit_st, hit_sr, subtype="PCM_24")
                                            fb_meta = dict(meta_i, synth_pad=False, sample_start=None, sample_end=None, parts=None)
                                            clean_pads.append((mn, str(fb_wav), fb_wav.name, item[3], fb_meta))
                                        continue
                                    clean_pads.append(item)
                                built = DK.build_ableton_drum_kit(out, tr["ardour_name"], clean_pads, als_dir=als_dir) if clean_pads else None
                                if built:
                                    kit_rel, n_ok, _n_clean = built
                                    n_tot = len(pads)
                                    tr["_default_kit"] = kit_rel
                                    tr["_kit_kind"] = "ableton_drum"
                                    if any_unreadable or n_ok < n_tot:
                                        tr["_drum_needs_stem_playback"] = True
                                    tr["_default_kit_label"] = f"{tr['ardour_name']} ({n_ok}/{n_tot} Ableton kit samples)"
                                    self.report["drum_kits"].append(f"{tr['ardour_name']} ({n_ok}/{n_tot} Ableton samples)")
                                else:
                                    DK.ensure_session_kit(out)
                                    tr["_default_kit"] = DK.DEFAULT_KIT_REL
                                    tr["_kit_kind"] = "default_drum"
                                    tr["_drum_needs_stem_playback"] = True
                                    self.report["drum_kits"].append(tr["ardour_name"])
                                built_kits_by_live_id[str(tr.get("live_id") or "")] = {
                                    "kit_rel": tr["_default_kit"],
                                    "kit_kind": tr["_kit_kind"],
                                    "label": tr.get("_default_kit_label") or DK.DEFAULT_KIT_LABEL,
                                }
                        except RuntimeError as e:
                            tr["_default_kit_fallback"] = str(e)
                            tr["_drum_needs_stem_playback"] = True
                            self.report["drum_kit_fallback"].append((tr["ardour_name"], str(e)))
                            tr["plans"] = []
                            tr["device_entries"] = [
                                ent if ent.get("tag") in ("MidiPitcher", "MidiVelocity") and ent.get("carried")
                                else dict(ent, carried=False, to="", summary="", notes=[])
                                for ent in tr["device_entries"]
                            ]
                            tr["_no_audio_out"] = True
                    else:
                        sparts = DK.extract_ableton_sampler_parts(tr.get("el"))
                        built_s = DK.build_ableton_sampler_kit(out, tr["ardour_name"], sparts, als_dir=als_dir) if sparts else None
                        if built_s:
                            kit_rel, n_ok, n_tot = built_s
                            tr["_default_kit"] = kit_rel
                            tr["_kit_kind"] = "sampler"
                            tr["_default_kit_label"] = f"{tr['ardour_name']} ({n_ok}/{n_tot} Simpler/Sampler)"
                            built_kits_by_live_id[str(tr.get("live_id") or "")] = {
                                "kit_rel": kit_rel, "kit_kind": "sampler", "label": tr["_default_kit_label"],
                            }
                        else:
                            st = _find_stock_synth_tag(tr.get("el"))
                            if st:
                                kit_rel, voice = DK.build_stock_synth_kit(out, tr["ardour_name"], st)
                                tr["_default_kit"] = kit_rel
                                tr["_kit_kind"] = "synth"
                                tr["_default_kit_label"] = f"{tr['ardour_name']} ({DEVICE_NAMES.get(st, st)} -> {voice} synth)"
                                built_kits_by_live_id[str(tr.get("live_id") or "")] = {
                                    "kit_rel": kit_rel, "kit_kind": "synth", "label": tr["_default_kit_label"],
                                }
                            else:
                                tr["plans"] = []
                                tr["device_entries"] = [
                                    ent if ent.get("tag") in ("MidiPitcher", "MidiVelocity") and ent.get("carried")
                                    else dict(ent, carried=False, to="", summary="", notes=[])
                                    for ent in tr["device_entries"]
                                ]
                                tr["_no_audio_out"] = True

        if self.dry_midi_stems:
            self._insert_dry_midi_stem_tracks(tracks, used, tmp_stem_dir)

        master_ins = {0: [], 1: []}
        bus_ins = {}
        out_of = {}
        for tr in tracks:
            if tr["kind"] == "group" and not tr["bus"]:
                continue
            if tr.get("_no_audio_out"):
                out_of[tr["ardour_name"]] = None
                continue
            target = tr["output"] or ""
            if tr["kind"] != "return" and not tr.get("_extra") and target and not (
                target.startswith("AudioOut/GroupTrack")
                or target.startswith("AudioOut/Main")
                or target.startswith("AudioOut/Master")
                or target == "AudioOut/None"
                or target.startswith("MidiOut/")
            ):
                self.report["notes"].append(f"{tr['name']}: Live sends its output to {target!r}; here it feeds "
                                            f"the {'group' if dest(tr) else 'master'} like the others: check it")
            # a track in a group whose output Live sets to the Main track skips the group
            to_main = target.startswith("AudioOut/Main") or target.startswith("AudioOut/Master")
            d = dest(tr) if tr["kind"] != "return" and not to_main else None
            if target == "AudioOut/None":
                out_of[tr["ardour_name"]] = None
                continue
            to = d["ardour_name"] if d else "Master"
            out_of[tr["ardour_name"]] = to
            ins = master_ins if d is None else bus_ins.setdefault(to, {0: [], 1: []})
            ins[0].append(f"{tr['ardour_name']}/audio_out 1")
            ins[1].append(f"{tr['ardour_name']}/audio_out 2")
        master["inputs"] = master_ins
        for tr in tracks:
            if tr["kind"] == "group" and tr["bus"]:
                tr["inputs"] = bus_ins.get(tr["ardour_name"], {0: [], 1: []})
            elif tr["kind"] == "return":
                tr["inputs"] = {}

        # aux sends
        slot = 0
        for tr in tracks:
            tr["aux"] = []
            if tr["kind"] == "group" and not tr["bus"]:
                continue
            for s in tr["sends"]:
                if s["index"] >= len(returns) or (s["value"] <= SEND_OFF and not s["auto"]):
                    continue
                r = returns[s["index"]]
                if r is tr:
                    continue
                slot += 1
                tr["aux"].append(dict(s, target_id=r["rid"], target_name=r["ardour_name"], bitslot=slot))

        # route groups
        for tr in tracks:
            if tr["kind"] != "group":
                continue
            kids = [k for k in tracks if k["parent"] is tr]
            if not kids:
                continue
            tr["rg_id"] = self.ids()
            for k in kids:
                k["route_group"] = tr["ardour_name"]

        self._stretch_ahead(tracks, srcs)

        # routes, in Live's order (master first)
        master["route_el"] = self.route(routes, master, "master", 0, None)
        order = 1
        active_tracks = [t for t in tracks if not (t["kind"] == "group" and not t["bus"])]
        total_tracks = max(1, len(active_tracks))
        for tr_idx, tr in enumerate(active_tracks, 1):
            kind = tr["kind"]
            self.at = f"track {tr['name']!r}"
            if callable(self.progress):
                try:
                    self.progress(stage="tracks", step=tr_idx - 1, total=total_tracks,
                                  detail=f"Track {tr_idx}/{total_tracks}: {tr['name']}")
                except Exception:
                    pass
            if kind in ("audio", "midi"):
                tr["playlist_id"] = self.ids()
            rkind = {"audio": "audio", "midi": "midi", "group": "bus", "return": "bus"}[kind]
            tr["route_el"] = self.route(routes, tr, rkind, order, out_of.get(tr["ardour_name"]))
            order += 1
            if kind in ("audio", "midi"):
                pl = sub(playlists, "Playlist", id=tr["playlist_id"], name=f"{tr['ardour_name']}.1", type=kind,
                         orig_track_id=tr["rid"], pgroup_id="", shared_with_ids="", frozen=0, combine_ops=0)
                if kind == "audio":
                    tr["regions"] = self.audio_regions(tr, pl, sources_el, regions_el, srcs)
                    if tr.get("_stem_path"):
                        tr["regions"] += self.stem_region(tr, pl, sources_el, regions_el, srcs)
                else:
                    tr["regions"] = self.midi_regions(tr, pl, sources_el, midi_dir)
            if callable(self.progress):
                try:
                    self.progress(stage="tracks", step=tr_idx, total=total_tracks,
                                  detail=f"Track {tr_idx}/{total_tracks}: {tr['name']}")
                except Exception:
                    pass

        self._wire_sidechains([master] + tracks, start_slot=slot)
        self._propagate_solo(active_tracks, out_of)

        group_folded = {}
        for tr in tracks:
            if tr.get("kind") == "group":
                folded = bool(tr.get("folded", False))
                group_folded[tr["ardour_name"]] = folded
                if tr.get("rid"):
                    group_folded[str(tr["rid"])] = folded
                elif tr.get("rg_id"):
                    group_folded[str(tr["rg_id"])] = folded
            if tr.get("rg_id"):
                kids = [k for k in tracks if k["parent"] is tr and k.get("rid")]
                rgba = (LIVE_COLOURS[tr["colour"]] << 8 | 0xFF) if tr.get("colour") is not None and \
                    0 <= tr["colour"] < len(LIVE_COLOURS) else 0
                g = sub(groups_el, "RouteGroup", id=tr["rg_id"], rgba=rgba, used_to_share_gain=0, name=tr["ardour_name"],
                        relative=1, active=1, hidden=int(bool(tr.get("folded", False))), gain=0, mute=0, solo=0,
                        recenable=1, select=1, route_active=1, color=0, monitoring=1, group_master_number=-1,
                        routes=" ".join(k["rid"] for k in kids) + " ")
                g.set("sursend_enable", "1")
                if tr.get("bus"):
                    g.set("subgroup-bus", tr["rid"])

        # filler marker, session range, tempo map
        from hypnomix.project.ardour import is_holding_region_name
        t_fill = max(0.0, self.tempo.seconds(filler_beat)) if filler_beat is not None else None
        end = song_end = 0.0                # of everything placed; of the song itself (what starts before the filler)
        muted_route_ids = {str(tr["rid"]) for tr in tracks if tr.get("muted") and tr.get("rid")}
        active_starts: list[float] = []
        for pl_group in playlists.findall("Playlist"):
            pl_muted = str(pl_group.get("orig-track-id") or "") in muted_route_ids
            for pl in pl_group.iter("Region"):
                if is_holding_region_name(pl.get("name")):
                    continue
                L, at = pl.get("length").split("@")
                if L.startswith("a"):
                    r_start, r_end = int(at[1:]) / SCPS, (int(L[1:]) + int(at[1:])) / SCPS
                else:
                    r_start = self.tempo.seconds(int(at[1:]) / TICKS)
                    r_end = self.tempo.seconds((int(L[1:]) + int(at[1:])) / TICKS)
                end = max(end, r_end)
                if t_fill is None or r_start < t_fill - FILLER_START_SLACK:
                    song_end = max(song_end, r_end)
                if not pl_muted and str(pl.get("muted") or "0") != "1":
                    if t_fill is None or r_start < t_fill - FILLER_START_SLACK:
                        active_starts.append(r_start)
        if filler_beat is not None:
            sub(locations, "Location", id=self.ids(), name="Filler (Outside Loop)", start=a(t_fill), end=a(t_fill),
                flags="IsMark", locked=0, timestamp=0, cue=0)
            # The session range is the song, as it would be without the filler: outside-loop material is parked after
            # its own marker, and counting it made a 9:55 song with 460 unused takes a 63:38 session. Only a set with
            # nothing in its arrangement (Session View clips alone) keeps what was placed inside the range.
            end = song_end if song_end > 0 else max(end, t_fill)
        # Preserve Ableton's arrangement Loop Brace as Ardour's IsAutoLoop range, and ONLY advance IsSessionRange
        # start to LoopStart when there are no active unmuted clips starting before LoopStart (e.g., bar 1113
        # after empty leading bars, whereas a normal song saved with a chorus loop brace keeps its intro start).
        loop_on = bool(self.song.get("loop_on"))
        loop_start_b = float(self.song.get("loop_start") or 0.0)
        loop_end_b = float(self.song.get("loop_end") or 0.0)
        sess_start_s = 0.0
        if (loop_end_b > loop_start_b and abs(loop_start_b) <= MAX_SONG_BEATS
                and abs(loop_end_b) <= MAX_SONG_BEATS):
            t_ls = max(0.0, self.tempo.seconds(loop_start_b))
            t_le = max(t_ls + 0.1, self.tempo.seconds(loop_end_b))
            sub(locations, "Location", id=self.ids(), name="Loop", start=a(t_ls), end=a(t_le),
                flags="IsAutoLoop", locked=0, timestamp=0, cue=0)
            has_earlier_active_clip = any(rs < t_ls - 0.05 for rs in active_starts)
            if loop_on and t_ls > 0.0 and end > t_ls and not has_earlier_active_clip:
                sess_start_s = t_ls
                sub(locations, "Location", id=self.ids(), name="Song Start", start=a(t_ls), end=a(t_ls),
                    flags="IsMark", locked=0, timestamp=0, cue=0)
        sub(locations, "Location", id=self.ids(), name="session", start=a(sess_start_s),
            end=a(max(end, sess_start_s + 1.0)), flags="IsSessionRange", locked=0, timestamp=0, cue=0)
        self.tempo_map(root)
        root.set("id-counter", str(self.ids.n + 1))
        root.set("name-counter", "1")
        root.set("event-counter", "0")
        root.set("vca-counter", "1")
        # no indentation: Ardour (libxml2) keeps whitespace inside an element as a child node, and some loaders
        # (Locations, Sources) treat every child as an element
        f = out / f"{self.name}.ardour"
        atomic.write_text(f, '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n",
                          backup=False)
        atomic.write_text(out / "daw-meta.json", json.dumps({"groupFolded": group_folded}, indent=2) + "\n",
                          backup=False)
        self.master = master
        return f

    def tempo_map(self, root):
        tm = sub(root, "TempoMap", superclocks_per_second=SCPS)
        tempos = sub(tm, "Tempos")
        tp = self.tempo
        bar_q = self.song["num"] * 4.0 / self.song["den"]
        for b, v in tp.segments():                  # constant tempos only: a ramp is already a run of small exact steps
            q = int(round(b * TICKS))
            b = q / TICKS                           # the position as Ardour will hold it; its time is exact for that
            bar = int(b // bar_q)
            beat_in = b - bar * bar_q
            bbt = f"{bar + 1}|{int(beat_in * self.song['den'] / 4) + 1}|{int(round((beat_in % 1) * TICKS))}"
            sub(tempos, "Tempo", npm=f"{v:.9g}", enpm=f"{v:.9g}", note_type=4, type="Constant", locked_to_meter=0,
                continuing=0, active=1, sclock=int(round(tp.seconds(b) * SCPS)), quarters=f"{q // TICKS}:{q % TICKS}",
                bbt=bbt, omega=0)
        meters = sub(tm, "Meters")
        sub(meters, "Meter", note_value=self.song["den"], divisions_per_bar=self.song["num"], sclock=0,
            quarters="0:0", bbt="1|1|0")
        sub(tm, "MusicTimes")


# ---------------------------------------------------------------- report
def report_md(song, w, f, sr):
    tp = song["tempo"]
    barq = song["num"] * 4.0 / song["den"]
    bar = lambda beat: f"bar {beat / barq + 1:.0f}"
    L = [f"# Import report: {song['path'].name} -> {f.name}", "",
         f"Made by `hypnomix als2ardour` from `{song['path']}` (read only; nothing was written next to it)"
         + (f", a set saved by Live {song['live']}." if song.get("live") else "."),
         f"Session: {sr} Hz, {tp.bpm:g} BPM, {song['num']}/{song['den']}. Audio files were COPIED into "
         f"`interchange/{w.name}/audiofiles` (one mono file per channel), so this session does not depend on the "
         f"Live project folder.", ""]
    if not tp.constant:
        segs = tp.segments()
        L += [f"**Tempo automation:** {len(tp.steps)} step(s) and {len(tp.ramps)} ramp(s). Every audio region is "
              f"placed in seconds exactly where Live plays it, and a tempo step is written as a step."]
        if tp.ramps:
            where = ", ".join(f"{bar(a[0])} to {bar(b[0])} ({a[1]:g} to {b[1]:g} BPM)" for a, b in tp.ramps[:12])
            L += [f"Tempo ramps ({where}{', ...' if len(tp.ramps) > 12 else ''}) are written as runs of small constant "
                  f"tempos ({len(segs)} tempo points in all), each exact in time at its ends, so the tempo map agrees "
                  f"with itself and MIDI regions (which HypnoDAW keeps in beats) follow the same clock as the audio. "
                  f"Inside a ramp the written tempo differs from Live's smooth curve: a point between two steps can be "
                  f"up to {tp.ramp_error(segs):.2f} ms from where Live has it. This was not opened in HypnoDAW itself; "
                  f"check MIDI regions that follow a ramp."]
        L += [""]
    L += device_section(song)
    L += ["## Not carried: rebuild by hand", "",
          f"- **Devices are not carried**, except {_join_names(_carried_device_names())} and the installed VST3 and "
          "AU plug-ins (above). Each track's Live devices are listed below; no equivalent was guessed. Until the rest is rebuilt the "
          "session will not sound like the Live mix.",
          "- **Pan law:** Live's pan and HypnoDAW's stereo panner differ off-centre; positions are carried as they "
          "are (centred tracks are identical).",
          "- Take lanes, Session-view clips and device automation are not carried (counts below).",
          "- **MIDI tracks** carry their notes but no instrument (and so no sends yet): load one and add the sends. "
          "Only a track whose instrument is an installed VST3 or AU plug-in (above) has it, and its sends.",
          "- **Automation** keeps every point; between points HypnoDAW's curve can differ a little from Live's.",
          "- **Clip volume envelopes** become region gain envelopes (Live's value read as a gain factor); this has "
          "not been checked against Live's own playback yet.",
          "- **Master output:** if you hear nothing when it opens, connect the Master to your outputs once "
          "(Window > Audio Connections) and save.", ""]
    sc = []
    if w.report["pitch"]:
        sc += [f"- **Clip transpose / detune is NOT carried ({len(w.report['pitch'])}):** Live plays these clips "
               f"at another pitch; here they play at the recorded pitch.", *[f"  - {x}" for x in w.report["pitch"]]]
    if w.report["repitch"]:
        sc += [f"- **Re-Pitch warp mode is NOT carried ({len(w.report['repitch'])}):** in Live the speed and the pitch "
               f"change together.", *[f"  - {x}" for x in w.report["repitch"]]]
    if w.report["delay"]:
        sc += [f"- **Track delay is NOT carried ({len(w.report['delay'])}):** Live moves these tracks in time against "
               f"the rest; here they are not moved.", *[f"  - {x}" for x in w.report["delay"]]]
    if w.report["split_pan"]:
        sc += [f"- **Split stereo pan is NOT carried ({len(w.report['split_pan'])}):** Live pans these tracks' left and "
               f"right channels separately.", *[f"  - {x}" for x in w.report["split_pan"]]]
    if w.report["groove"]:
        sc += [f"- **Grooves are NOT carried ({len(w.report['groove'])}):** Live moves these clips' notes or audio in "
               f"time (and velocity) by the groove; here they play exactly as placed.",
               *[f"  - {x}" for x in w.report["groove"]]]
    if w.report["crossfade"]:
        pos = song.get("crossfader") or 0.0
        sc += [f"- **Crossfader A/B assignments are NOT carried ({len(w.report['crossfade'])}):** the crossfader is at "
               f"{pos:+.2f} in this set (-1 = side A, +1 = side B)"
               + (", so in Live it turns down the side it moves away from; here nothing is turned down."
                  if abs(pos) > 1e-3 else "; at the centre this sounds the same, but it will not once the crossfader is "
                  "moved (and nothing here takes the crossfader's automation)."),
               *[f"  - {x}" for x in w.report["crossfade"]]]
    if w.report["fadeshape"]:
        sc += [f"- **Fade curve shapes and crossfades are approximated ({len(w.report['fadeshape'])}):**",
               *[f"  - {x}" for x in w.report["fadeshape"]]]
    if w.report["midi_mpe"]:
        sc += [f"- **Per-note expression carried as MPE ({len(w.report['midi_mpe'])} clip(s)):** each note is on a "
               f"channel of its own with its pressure, slide and bend, and the track's MPE mode is on (lower zone, "
               f"bend range 48). Lines between points are carried; the curve shape of a curved segment is not (it "
               f"plays as a straight line). Load an instrument that plays MPE.",
               *[f"  - {x}" for x in w.report["midi_mpe"]]]
    if w.report["midi_extra"]:
        sc += [f"- **MIDI clip settings NOT carried ({len(w.report['midi_extra'])}):** these change how the notes "
               f"play once an instrument is loaded.", *[f"  - {x}" for x in w.report["midi_extra"]]]
    if song.get("meter_changes"):
        ch = ", ".join(f"{bar(b)} (beat {b:g}) to {n}/{d}" for b, n, d in song["meter_changes"][:12])
        sc += [f"- **Time-signature changes are NOT carried ({len(song['meter_changes'])}):** the session stays in "
               f"{song['num']}/{song['den']}; Live changes at {ch}. Audio and MIDI do not move, only the bar grid "
               f"differs from Live's from there on."]
    if song.get("locators"):
        names = ", ".join(f"{n or '(no name)'} ({bar(b)})" for b, n in song["locators"][:40])
        sc += [f"- **Locators are NOT carried ({len(song['locators'])}):** {names}"
               + (", ..." if len(song["locators"]) > 40 else "") + "."]
    if sc:
        L += ["## Live settings that change what you hear and are not carried", "", *sc, ""]
    if w.outside:
        shown = sorted(w.outside)[:40]
        L += ["## Samples from outside the Live project folder", "",
              f"{len(w.outside)} sample file(s) are not inside the set's own folder (Live's library, a pack or another "
              f"drive). They were copied into the session like the rest, so nothing here points back to them:", "",
              *[f"- `{x}` ({w.outside[x]} clip(s))" for x in shown],
              *([f"- ... and {len(w.outside) - 40} more"] if len(w.outside) > 40 else []), ""]
    if w.report["mpe_tracks"]:
        L += ["## MPE tracks", ""]
        if any(r.get("simple_made") for r in w.report["mpe_tracks"]):
            L += ["These MIDI tracks carry per-note expression (MPE) that only an MPE instrument plays. Tracks without "
                  "a stem got a MUTED plain copy (notes on one channel, no MPE) named \"(simple)\", with the same "
                  "regions, instrument, fader, pan and sends, to switch on for an instrument that is not MPE.", ""]
        else:
            L += ["These MIDI tracks carry per-note expression (MPE).", ""]
        for r in w.report["mpe_tracks"]:
            if r["stem_file"]:
                st_nm = r.get("stem_track") or f"{r['name']} (stem)"
                what = (f"stem `{r['stem_file']}` used (audio track \"{st_nm}\", from bar 1, fader 0 dB, "
                        f"same sends); the MPE MIDI track is muted so it is not doubled")
            else:
                what = ("no stem" + (f" ({r['why']})" if r["why"] else "") + "; the MPE track plays as it is. To hear it "
                        "as Live played it, export this track from Live (full length from the song start) and import "
                        "again with `--stems <folder>`, the file named after the track")
            prefix = "simple copy made (muted); " if r.get("simple_made") else ""
            L.append(f"- **{r['name']}**: {prefix}{what}.")
        L.append("")
    L += ["## Tracks", "", "| # | Track | Kind | Here | Fader | Regions | Live devices (carried ones say what as) | Other |",
          "|---|---|---|---|---|---|---|---|"]
    for i, tr in enumerate(song["tracks"], 1):
        here = {"audio": "audio track", "midi": "MIDI track (plug-in instrument)" if tr.get("_inst") else "MIDI track (no instrument)", "return": "bus + aux sends",
                "group": "route group + bus" if tr.get("bus") else "route group only"}[tr["kind"]]
        if tr["kind"] == "midi" and tr.get("_default_kit"):
            kk = tr.get("_kit_kind")
            here = "MIDI track (Simpler/Sampler)" if kk == "sampler" else (
                "MIDI track (stock synth)" if kk == "synth" else (
                    "MIDI track (sfizz MPE drum sampler)" if kk == "ableton_sfz_drum" and tr.get("_mpe_drum") else (
                        "MIDI track (sfizz drum sampler)" if kk == "ableton_sfz_drum" else "MIDI track (default drum kit)"
                    )
                )
            )
        if tr.get("parent"):
            here += f", in {tr['parent']['name']}"
        other = []
        if tr["take_lanes"]:
            other.append(f"{tr['take_lanes']} take-lane clip(s)")
        if tr["session_clips"]:
            other.append(f"{tr['session_clips']} Session clip(s)")
        if tr.get("other_auto"):
            other.append(f"{len(tr['other_auto'])} device automation lane(s)")
        if tr["kind"] == "midi":
            other.append(f"{tr.get('notes', 0)} notes carried")
        sends = [f"to {s['target_name']} {20 * math.log10(max(s['value'], 1e-9)):+.1f} dB{' pre' if s['pre'] else ''}"
                 for s in tr.get("aux", [])]
        if sends:
            other.append("sends " + ", ".join(sends))
        if tr["muted"]:
            other.append("switched off (muted)")
        fader = f"{20 * math.log10(tr['volume']):+.1f} dB" if tr["volume"] > 0 else "-inf"
        devs = ", ".join(device_cells(tr)) or "none"
        nm = tr["name"] + (f" (here: {tr['ardour_name']})" if tr.get("ardour_name", tr["name"]) != tr["name"] else "")
        esc = lambda x: x.replace("|", "\\|")
        L.append(f"| {i} | {esc(nm)} | {tr['kind']} | {esc(here)} | {fader} | {tr.get('regions', 0)} | {esc(devs)} | "
                 f"{esc('; '.join(other))} |")
    m = song["main"]
    L += ["", f"Master: fader {20 * math.log10(m['volume']) if m['volume'] > 0 else -math.inf:+.1f} dB. "
          f"Main-track devices: {', '.join(device_cells(dict(devices=song.get('main_devices', []), device_entries=song.get('main_entries', [])))) or 'none'}.", ""]
    L += ["## Warped clips", ""]
    if not w.report["warped"] and not w.report["warp_carried"] and not w.report["bent"]:
        L += ["Every warped clip plays at the set's own tempo along one straight line: carried exactly, no "
              "stretching.", ""]
    if w.report["warped"]:
        L += [f"**Plain constant ratio ({len(w.report['warped'])}):** one straight line, at another speed than "
              "recorded. Carried as a stretched copy of the file (Rubber Band, pitch kept), so timing matches; the "
              "copy is new audio, not the original file.", ""]
        L += [f"- {x['where']}: plays at x{x['rate']:.4f}" for x in w.report["warped"]] + [""]
    if w.report["warp_carried"]:
        L += [f"**Warp maps stored as editable proposals ({len(w.report['warp_carried'])}):** stored on the region "
              "as `<WarpMap>` in frames of the original source, with guard anchors outside the clip. HypnoDAW "
              "does not render imported warp maps on load, so these clips still play along the straight line from "
              "their first to last marker until you apply the warp map in HypnoDAW.", ""]
        L += [f"- {x['where']}: {x['markers']} markers" for x in w.report["warp_carried"]] + [""]
    if w.report["bent"]:
        L += [f"**Real warp markers: played along a straight line ({len(w.report['bent'])}).** These play along the "
              "straight line from their first to last marker, so their timing drifts from Live between markers by up "
              "to the amount shown. Each has a warp map stored as above, unless a reason is given:", ""]
        L += [f"- {x['where']}: {x['why']} ({x['markers']} markers, up to {x['drift']:.0f} ms off)" if x.get("why")
              else f"- {x['where']}: {x['markers']} markers, up to {x['drift']:.0f} ms off"
              for x in w.report["bent"]]
        L += [""]
    L += ["Live's own warp algorithms (Beats, Tones, Texture, Complex) are not Rubber Band, so a stretched copy "
          "sounds a little different from Live's playback of the same clip.", ""] if w.report["warped"] else []
    from hypnomix.project import drum_kit as DK
    L += DK.report_section(w.report.get("drum_kits", []), w.report.get("drum_kit_fallback", []))
    for key, title in (("midi_stems", "MIDI companion audio stems"),
                       ("sidechains", "Sidechain relationships carried"),
                       ("filler", "Outside-loop filler material placed after loop brace"),
                       ("missing", "Missing or unreadable audio (left out)"),
                       ("clamped", "Clips longer than their file"),
                       ("uncarried_env", "Clip envelopes not carried"), ("notes", "Check these")):
        if w.report[key]:
            L += [f"## {title}", ""] + [f"- {x}" for x in w.report[key]] + [""]
    if song["warnings"]:
        L += ["## Warnings", ""] + [f"- {x}" for x in song["warnings"]] + [""]
    return "\n".join(L)


# ---------------------------------------------------------------- entry
def _remove_empty(folders):
    """Take away folders this run made (deepest first), as far as they are still empty."""
    for d in folders:
        try:
            d.rmdir()
        except OSError:
            break


def _move_up(tmp, out):
    """Move what was built in `tmp` (a folder inside `out`) up into `out`, and remove `tmp`. If a move fails, what was
    already moved goes back, so `out` is left empty."""
    moved = []
    try:
        for item in sorted(tmp.iterdir()):
            os.replace(item, out / item.name)
            moved.append(item.name)
        tmp.rmdir()
    except BaseException:
        for n in moved:
            try:
                os.replace(out / n, tmp / n)
            except OSError:
                pass
        raise


def convert(als, out, sr=None, log=print, stems=None, dry_midi_stems=False, post_loop_filler=False, progress=None):
    """Make the new session at `out`. It is built in a hidden folder next to `out` and renamed into place at the end:
    on any failure nothing is left behind (`out` is not created). Returns (the .ardour file, the report, the Writer)."""
    als = Path(als).expanduser().resolve()
    out = Path(out).expanduser().resolve()
    if sr is not None and sr <= 0:
        raise SystemExit(f"--sr {sr}: the sample rate must be a positive number of Hz (for example 48000)")
    if not als.exists():
        raise SystemExit(f"{als}: no such set")
    if out.exists() and not out.is_dir():
        raise SystemExit(f"{out}: is a file, not a folder (choose a new folder)")
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out}: already exists and is not empty (choose a new folder)")
    if out == als.parent or als.parent in out.parents:
        raise SystemExit(f"{out}: inside the Live project folder; write the new session somewhere else")
    if callable(progress):
        try:
            progress(stage="read", step=0, total=0, detail=f"Reading {als.name}…")
        except Exception:
            pass
    song = read_set(als)
    main_el = song["root"].find(".//MainTrack")
    if main_el is None:
        main_el = song["root"].find(".//MasterTrack")
    song["main_devices"] = devices(main_el) if main_el is not None else []
    rate = session_rate(song, sr)
    existed = out.exists()                              # an empty folder the person made: its parent may not be writable
    made = []                                           # parent folders this run creates (taken away again on failure)
    try:
        if existed:
            tmp = out / f".hypnomix-tmp-{os.getpid()}"  # built inside it and moved up: the folder itself never goes away
        else:
            up = out.parent
            while not up.exists():
                made.append(up)
                up = up.parent
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.parent / f".{out.name}.tmp-{os.getpid()}"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir()
    except OSError as e:
        _remove_empty(made)
        raise SystemExit(f"{out}: cannot be created here ({e.strerror or e}); choose a folder you can write to") from e
    w = Writer(song, tmp, rate, log, name=out.name, stems=stems,
               dry_midi_stems=dry_midi_stems, post_loop_filler=post_loop_filler, progress=progress)
    try:
        f_tmp = w.build()
        atomic.write_text(tmp / "IMPORT-REPORT.md", report_md(song, w, out / f_tmp.name, rate), backup=False)
        if existed:
            _move_up(tmp, out)
        else:
            os.replace(tmp, out)
    except BaseException as e:
        shutil.rmtree(tmp, ignore_errors=True)
        _remove_empty(made)
        if isinstance(e, (SystemExit, KeyboardInterrupt)):
            raise
        if isinstance(e, OSError) and e.errno == errno.ENOSPC:
            why = "the disk is full"
        else:
            why = f"{type(e).__name__}: {e}"
        raise SystemExit(f"{als.name}: could not be converted ({w.at or 'reading the set'}): {why}. Nothing was "
                         f"written: {out} {'is as it was (empty)' if existed else 'was not created'}, so you can run it "
                         f"again.") from e
    return out / f_tmp.name, out / "IMPORT-REPORT.md", w


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hypnomix als2ardour", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("als", help="the Live set (.als); only read")
    ap.add_argument("out", help="the new session folder (must not exist yet, or be empty)")
    ap.add_argument("--sr", type=int, help="session sample rate in Hz (default: the rate most of the set's audio uses)")
    ap.add_argument("--stems", metavar="DIR",
                    help="a folder of audio exports from Live, one per track named like the track (<name>.wav, .aif, "
                         ".aiff or .flac, full length from the song start). For a MIDI track with per-note expression "
                         "(MPE) a stem becomes an audio track \"<name> (stem)\" and the MPE track is muted; every such "
                         "track also gets a muted plain \"<name> (simple)\" MIDI copy")
    ap.add_argument("--no-midi-stems", action="store_true",
                    help="skip exporting companion audio stem tracks for MIDI tracks (by default every MIDI track "
                         "including drums gets an unmuted '<name> (Stem)' audio track and the MIDI track stays muted)")
    a_ = ap.parse_args(argv)
    f, rep, w = convert(a_.als, a_.out, a_.sr, stems=a_.stems, dry_midi_stems=not a_.no_midi_stems)
    n = sum(tr.get("regions", 0) for tr in w.song["tracks"])
    print(f"wrote {f}")
    print(f"  {sum(1 for t in w.song['tracks'] if not t.get('_extra'))} Live tracks -> {n} regions; report: {rep}")
    for key, label in (("bent", "clips with real warp markers NOT carried as warps"),
                       ("warped", "constant-ratio warped clips carried as stretched copies"),
                       ("missing", "clips left out (missing audio)"),
                       ("pitch", "transposed clips (the transpose is NOT carried)"),
                       ("repitch", "Re-Pitch clips (not carried)"),
                       ("delay", "tracks with a track delay (not carried)"),
                       ("split_pan", "tracks in split stereo pan (not carried)"),
                       ("groove", "clips with a groove (not carried)"),
                       ("crossfade", "tracks on the crossfader's A or B side (not carried)"),
                       ("fadeshape", "clips with a fade curve shape or crossfade (approximated)"),
                       ("midi_extra", "MIDI clips with settings that are not carried")):
        if w.report[key]:
            print(f"  ! {len(w.report[key])} {label} (listed in the report)")
    for n, label in ((len(w.song.get("meter_changes") or []), "time-signature changes (not carried)"),
                     (len(w.song.get("locators") or []), "locators (not carried)"),
                     (len(w.outside), "samples from outside the project folder (copied)")):
        if n:
            print(f"  ! {n} {label} (listed in the report)")
    carried = sum(1 for tr in w.song["tracks"] for e in tr.get("device_entries", []) if e["carried"]) + \
        sum(1 for e in w.song.get("main_entries", []) if e["carried"])
    print(f"  {carried} device(s) carried as HypnoDAW plug-ins ({', '.join(_carried_device_names())}) or "
          "as the same installed VST3 / AU plug-in; every other device is listed in the report, not carried")



def _track_has_mpe_expr(tr):
    """True when `tr` is a MIDI track with per-note MPE expression (in arrangement or session clips) or an MPE Drum Rack."""
    if not isinstance(tr, dict) or tr.get("kind") != "midi":
        return False
    from hypnomix.project import live_mpe as LM
    for c in tr.get("clips") or ():
        try:
            expr, _ = LM.clip_expression(c)
            if expr:
                return True
        except ValueError:
            continue
    el = tr.get("el")
    if el is not None and el.find(".//DrumGroupDevice") is not None:
        if el.find(".//PerNoteEventList/Events/PerNoteEvent") is not None:
            return True
        if re.search(r"\bmpe\b", str(tr.get("name") or ""), re.I):
            return True
    return False


def _drum(tr):
    """A MIDI drum track with no MPE-capable instrument (it gets the default kit): its notes are written plainly."""
    if tr.get("_inst") or tr.get("_mpe_drum"):
        return False
    from hypnomix.project import drum_kit as DK
    return DK.is_drum_track(tr)


if __name__ == "__main__":
    main()
