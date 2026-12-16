"""Read a DAWproject file (.dawproject) into the import model (hypnomix.project.importer).

DAWproject is the open project format (published under the MIT licence) that several DAWs save and open (look for
File > Export > DAWproject, or Save As). It is
a zip: project.xml plus the audio. Read here:

  tracks      name, order, colour, fader, pan, mute, solo; folder and group tracks with a channel of their own become
              buses their tracks feed; effect (return) channels become buses fed by sends at their level (pre/post)
  clips       audio clips (position, length, start in the file, fades, switched off -> muted, loops unrolled) and MIDI
              clips with their notes, note channels and per-note expression (loops unrolled); clips inside clips are flattened
  expression  note-level <Points> timelines nested in a <Note>. The public schema (Project.xsd, MIT licence) names
              the expression kinds and gives <Points> a unit attribute, but states no range for any kind and does not
              say where a note's own timeline starts. So: point times are read as time after the note starts (as in
              a Live set); pressure and timbre are read as 0..1 when the unit is "normalized" or not given;
              pitchBend as semitones when the unit is "semitones" or not given (a choice, not from the schema);
              a list in any other unit, and every other kind (transpose too), is left out and counted. pressure ->
              channel pressure, timbre -> CC 74 (slide), pitchBend -> pitch bend at a 48-semitone range
              (out-of-range points clamped and counted); clips with expression are written as MPE through live_mpe
              and switch the track's MPE mode on; clips whose notes only differ by channel keep their channels
              without MPE
  warps       audio whose warp markers make one straight line at the project's own speed is placed exactly; non-straight
              warps are stored as editable warp-map proposals (clips still play unstretched from their first marker
              until applied in HypnoMix Studio, and the report lists them)
  tempo       the tempo, time signature and tempo automation (held and straight-line tempo changes); markers
  automation  mixer automation (volume, pan, mute and send volume; held or curved segments written as close linear runs)
  devices     built-in Equalizer, Compressor, Limiter and NoiseGate are carried into HypnoMix Studio's own plug-ins
              (ACE EQ, ACE Compressor, Hypnomix Limiter, ACE Expander); values out of range are clamped and listed,
              switched-off devices stay deactivated, and opaque plug-ins are listed by name, format and vendor
"""
import math
import zipfile
import zlib
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath

from hypnomix.project import als2ardour as A
from hypnomix.project import live_mpe as LM

MAX_XML = 32 * 1024 * 1024      # project.xml unpacked
MAX_ELEMENTS = 2_000_000        # elements in project.xml
MAX_UNROLL = 256                # passes of one looped clip
MIN_PASS = 0.05                 # a loop shorter than this (s) is placed once, not unrolled
MAX_DEPTH = 32                  # clips inside clips
MAX_CLIPS = 50_000              # clips in the whole project
MAX_MEDIA = 8 << 30             # one audio file inside the zip (a bigger one is left out, with a line)
MAX_MEDIA_TOTAL = 64 << 30      # all the audio unpacked from one project, and at most 40% of the free disk
MAX_RATIO = 200                 # an entry that unpacks to more than 200x its packed size ...
RATIO_FLOOR = 16 << 20          # ... and past 16 MB is left out (digital silence; the rest imports); and the same
#                                 ratio over all the entries unpacked so far (many small silent files)
# what a damaged zip member raises while it unpacks: a broken deflate stream (zlib.error), a failed CRC check
# (BadZipFile), a stream cut short (EOFError), a method or encryption zipfile cannot read, a disk that refuses the write
ZIP_MEMBER_ERRORS = (zlib.error, zipfile.BadZipFile, EOFError, NotImplementedError, RuntimeError, OSError)


def _f(x, d=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def _whole(x, d):
    """A whole number from project text; `d` for none, NaN or infinity (int() raises on those)."""
    v = _f(x, d)
    return int(v) if v is not None and math.isfinite(v) else d


def _tempo(v, d=120.0):
    """A tempo in BPM, or `d` when it is not a usable one (zero, negative, NaN, infinite or past 999)."""
    return v if isinstance(v, (int, float)) and math.isfinite(v) and 1.0 <= v <= 999.0 else d


def _b(x, d=False):
    return d if x is None else str(x).lower() in ("true", "1")


def _colour(c):
    try:
        c = c.lstrip("#")
        if len(c) >= 6:
            return int(c[:6], 16) << 8 | 0xFF
    except (AttributeError, ValueError):
        pass
    return None


def _gain(el):
    """A Volume / send level (RealParameter) as a linear gain."""
    if el is None:
        return 1.0
    v, unit = _f(el.get("value"), 1.0), (el.get("unit") or "linear")
    if unit == "decibel":
        return 10 ** (v / 20.0)
    if unit == "normalized":                      # 0..1 of min..max (linear)
        lo, hi = _f(el.get("min"), 0.0), _f(el.get("max"), 2.0)
        return lo + v * (hi - lo)
    return v


def _pan(el):
    if el is None:
        return 0.0
    v, unit = _f(el.get("value"), 0.5), (el.get("unit") or "normalized")
    if unit == "normalized":
        return max(-1.0, min(1.0, v * 2 - 1))
    if unit == "percent":
        return max(-1.0, min(1.0, v / 100.0))
    lo, hi = _f(el.get("min"), -1.0), _f(el.get("max"), 1.0)
    return max(-1.0, min(1.0, (v - lo) / (hi - lo) * 2 - 1)) if hi > lo else 0.0


_PLUGIN_KINDS = {"Vst3Plugin": "VST3", "Vst2Plugin": "VST2", "ClapPlugin": "CLAP", "AuPlugin": "AU"}


def _opaque_label(dev):
    name = dev.get("deviceName") or dev.get("name") or dev.tag
    kind = _PLUGIN_KINDS.get(dev.tag)
    vendor = (dev.get("deviceVendor") or "").strip()
    meta = ", ".join(x for x in (kind, vendor) if x)
    return f"{name} ({meta})" if meta else name


def _fin(x, d):
    """A device value as a finite number (a broken one, such as NaN or inf, keeps the default)."""
    v = _f(x, d)
    return v if v is not None and math.isfinite(v) else d


def _dev_enabled(dev):
    en = dev.find("Enabled")
    return _b(en.get("value"), True) if en is not None else True


def _param_db(dev, tag, default=0.0):
    el = dev.find(tag)
    if el is None:
        return None
    v = _fin(el.get("value"), default)
    if v is None:
        return None
    unit = (el.get("unit") or "decibel").lower()
    if unit == "linear":
        return -120.0 if v <= 0 else 20.0 * math.log10(v)
    return v


def _param_ms(dev, tag, default=None):
    el = dev.find(tag)
    if el is None:
        return default
    v = _fin(el.get("value"), None)
    if v is None:
        return default                                   # the default is in ms already
    unit = (el.get("unit") or "seconds").lower()
    return v if unit in ("milliseconds", "ms") else v * 1000.0


def _param_ratio(dev, tag, default=4.0):
    el = dev.find(tag)
    if el is None:
        return default
    v = _fin(el.get("value"), default)
    unit = (el.get("unit") or "linear").lower()
    if unit == "percent":
        return (100.0 / v) if v > 0 else 20.0
    return v


def _clamp_val(v, lo, hi, what, notes, fmt="{:g}"):
    if v < lo or v > hi:
        c = min(hi, max(lo, v))
        notes.append(f"{what} {fmt.format(v)} is outside the plug-in's range: set to {fmt.format(c)}")
        return c
    return v


def _map_equalizer(dev):
    from hypnomix.project import als_devices as AD
    notes = []
    active = _dev_enabled(dev)
    bands = []
    off = 0
    for i, b in enumerate(dev.findall("Band"), 1):
        if not _dev_enabled(b):
            off += 1
            continue
        btype = (b.get("type") or "bell").strip()
        freq = _fin(b.find("Freq").get("value"), 1000.0) if b.find("Freq") is not None else 1000.0
        gain = _param_db(b, "Gain", 0.0)
        gain = 0.0 if gain is None else gain
        q = _fin(b.find("Q").get("value"), AD.BUTTERWORTH_Q) if b.find("Q") is not None else AD.BUTTERWORTH_Q
        order = int(max(1.0, min(16.0, _fin(b.get("order"), 2))))
        bands.append(dict(n=i, type=btype, freq=freq, gain=gain, q=q, order=order))
    if off:
        notes.append(f"Equalizer: {off} switched-off band(s) left out")
    hp = [b for b in bands if b["type"] == "highPass"]
    lp = [b for b in bands if b["type"] == "lowPass"]
    ls = [b for b in bands if b["type"] == "lowShelf"]
    hs = [b for b in bands if b["type"] == "highShelf"]
    bells = [b for b in bands if b["type"] == "bell"]
    for b in [b for b in bands if b["type"] not in ("highPass", "lowPass", "lowShelf", "highShelf", "bell")]:
        notes.append(f"Equalizer: band {b['n']} ({b['type']} at {b['freq']:.0f} Hz) is not carried: ACE EQ has no {b['type']}")
    for kind, lst in (("low cut", hp), ("high cut", lp), ("low shelf", ls), ("high shelf", hs)):
        for b in lst[1:]:
            notes.append(f"Equalizer: band {b['n']}, a second {kind} at {b['freq']:.0f} Hz, is not carried: ACE EQ has one")
    out_gain = _param_db(dev, "OutputGain", 0.0)
    in_gain = _param_db(dev, "InputGain", 0.0)
    master_gain = (out_gain or 0.0) + (in_gain or 0.0)
    base = {"Master Gain": _clamp_val(master_gain, -20.0, 20.0, "Equalizer gain", notes, "{:+.1f} dB"), "Enable": 1}
    for word, lst in (("High Pass", hp), ("Low Pass", lp)):
        if lst:
            b = lst[0]
            base[word] = 1
            base[f"{word} Frequency"] = _clamp_val(b["freq"], 10.0, 20000.0, f"Equalizer band {b['n']} frequency", notes, "{:.0f} Hz")
            slope = 48 if b["order"] >= 6 else 12
            base[f"{word} Slope"] = slope
            if slope != 6 * b["order"]:
                notes.append(f"Equalizer: band {b['n']}'s {6 * b['order']} dB/oct slope is carried as {slope} dB/oct "
                             "(ACE EQ's cuts are 12 or 48 dB/oct)")
    for k, lst in (("L", ls), ("H", hs)):
        if lst:
            b = lst[0]
            base[f"Filter {k}"] = 1
            base[f"Frequency {k}"] = _clamp_val(b["freq"], 20.0, 20000.0, f"Equalizer band {b['n']} frequency", notes, "{:.0f} Hz")
            base[f"Gain {k}"] = _clamp_val(b["gain"], -20.0, 20.0, f"Equalizer band {b['n']} gain", notes, "{:+.1f} dB")
        else:
            base[f"Filter {k}"] = 0
    specs = []
    for k in range(0, max(1, len(bells)), 4):
        part = bells[k:k + 4]
        pv = dict(base) if k == 0 else {"Filter L": 0, "Filter H": 0, "Master Gain": 0.0, "Enable": 1}
        for n in range(1, 5):
            if n <= len(part):
                b = part[n - 1]
                pv[f"Filter {n}"] = 1
                pv[f"Frequency {n}"] = _clamp_val(b["freq"], 20.0, 20000.0, f"Equalizer band {b['n']} frequency", notes, "{:.0f} Hz")
                pv[f"Gain {n}"] = _clamp_val(b["gain"], -20.0, 20.0, f"Equalizer band {b['n']} gain", notes, "{:+.1f} dB")
                pv[f"Bandwidth {n}"] = round(_clamp_val(AD.q_to_octaves(b["q"]), 0.1, 4.0,
                                                        f"Equalizer band {b['n']} width (Q {b['q']:.2f})",
                                                        notes, "{:.2f} octaves"), 4)
            else:
                pv[f"Filter {n}"] = 0
        specs.append(dict(uri="urn:ardour:a-eq", name="ACE EQ", ports=pv, active=active))
    if not active:
        notes.insert(0, "Equalizer: switched off in the project, carried deactivated")
    return specs, notes


def _map_compressor(dev):
    notes = []
    active = _dev_enabled(dev)
    thr = _param_db(dev, "Threshold", -10.0)
    thr = -10.0 if thr is None else thr
    ratio = _param_ratio(dev, "Ratio", 4.0)
    att = _param_ms(dev, "Attack", 10.0)
    rel = _param_ms(dev, "Release", 80.0)
    makeup = _param_db(dev, "OutputGain", 0.0)
    makeup = 0.0 if makeup is None else makeup
    ports = {
        "Threshold": _clamp_val(thr, -60.0, 0.0, "Compressor threshold", notes, "{:.1f} dB"),
        "Ratio": _clamp_val(ratio, 1.0, 20.0, "Compressor ratio", notes, "{:g}:1"),
        "Attack": _clamp_val(att, 0.1, 100.0, "Compressor attack", notes, "{:g} ms"),
        "Release": _clamp_val(rel, 1.0, 2000.0, "Compressor release", notes, "{:g} ms"),
        "Makeup": _clamp_val(makeup, 0.0, 30.0, "Compressor makeup", notes, "{:+.1f} dB"),
        "Sidechain": 0,
        "Enable": 1,
    }
    if not active:
        notes.insert(0, "Compressor: switched off in the project, carried deactivated")
    return [dict(uri="urn:ardour:a-comp#stereo", name="ACE Compressor (stereo)", ports=ports, active=active)], notes


def _map_limiter(dev):
    notes = []
    active = _dev_enabled(dev)
    gain = _param_db(dev, "InputGain", 0.0)
    gain = 0.0 if gain is None else gain
    ceil = _param_db(dev, "Threshold", None)
    if ceil is None:
        ceil = _param_db(dev, "Ceiling", -1.0)
    ceil = -1.0 if ceil is None else ceil
    rel = _param_ms(dev, "Release", 100.0)
    att = _param_ms(dev, "Attack", None)
    ports = {
        "Gain": _clamp_val(gain, -12.0, 24.0, "Limiter gain", notes, "{:+.1f} dB"),
        "Ceiling": _clamp_val(ceil, -12.0, 0.0, "Limiter ceiling", notes, "{:.1f} dB"),
        "Release": _clamp_val(rel, 5.0, 1000.0, "Limiter release", notes, "{:g} ms"),
        "True Peak": 1,
        "Enable": 1,
    }
    if att is not None:
        ports["Lookahead"] = _clamp_val(att, 0.5, 10.0, "Limiter lookahead", notes, "{:g} ms")
    if not active:
        notes.insert(0, "Limiter: switched off in the project, carried deactivated")
    return [dict(uri="urn:hypnomix:limiter", name="Hypnomix Limiter", ports=ports, active=active)], notes


def _map_noisegate(dev):
    notes = []
    active = _dev_enabled(dev)
    thr = _param_db(dev, "Threshold", -40.0)
    thr = -40.0 if thr is None else thr
    ratio = _param_ratio(dev, "Ratio", 10.0)
    att = _param_ms(dev, "Attack", 10.0)
    rel = _param_ms(dev, "Release", 80.0)
    ports = {
        "Threshold": _clamp_val(thr, -60.0, 0.0, "NoiseGate threshold", notes, "{:.1f} dB"),
        "Ratio": _clamp_val(ratio, 1.0, 100.0, "NoiseGate ratio", notes, "{:g}:1"),
        "Attack": _clamp_val(att, 0.1, 100.0, "NoiseGate attack", notes, "{:g} ms"),
        "Release": _clamp_val(rel, 1.0, 2000.0, "NoiseGate release", notes, "{:g} ms"),
        "Sidechain": 0,
        "Enable": 1,
    }
    if dev.find("Range") is not None:
        notes.append("NoiseGate: Range/floor is not carried (ACE Expander uses its ratio instead)")
    if not active:
        notes.insert(0, "NoiseGate: switched off in the project, carried deactivated")
    return [dict(uri="urn:ardour:a-exp#stereo", name="ACE Expander (stereo)", ports=ports, active=active)], notes


_BUILTIN_DEVICES = {
    "Equalizer": _map_equalizer,
    "Compressor": _map_compressor,
    "Limiter": _map_limiter,
    "NoiseGate": _map_noisegate,
}


def channel_devices(ch):
    """Channel's <Devices> -> (plugins, notes). Built-in devices become {uri, name, ports, active} dicts; opaque
    plug-ins stay strings with name, format and vendor."""
    plugins, notes = [], []
    d = ch.find("Devices") if ch is not None else None
    for dev in (list(d) if d is not None else []):
        mapper = _BUILTIN_DEVICES.get(dev.tag)
        if mapper is not None:
            specs, dnotes = mapper(dev)
            plugins.extend(specs)
            notes.extend(dnotes)
        else:
            plugins.append(_opaque_label(dev))
    return plugins, notes


def devices(ch):
    out = []
    d = ch.find("Devices") if ch is not None else None
    for dev in (list(d) if d is not None else []):
        out.append(_opaque_label(dev))
    return out


class Reader:
    def __init__(self, path, media):
        from hypnomix.project.importer import Budget
        self.path, self.media = path, media
        self.not_carried, self.warped = [], []
        self.budget = Budget(path.name)
        self.skipped = {}
        self.packed = 0
        self.param_targets = {}
        self.shaped_auto = 0

    def skip(self, what, n=1):
        """Count something left out; the report gets one line per kind (see read)."""
        self.skipped[what] = self.skipped.get(what, 0) + n

    def open(self):
        try:
            self.zip = zipfile.ZipFile(self.path)
        except (zipfile.BadZipFile, OSError) as e:
            raise SystemExit(f"{self.path.name}: not a DAWproject file (it is not a zip: {e})") from e
        try:
            info = self.zip.getinfo("project.xml")
        except KeyError as e:
            raise SystemExit(f"{self.path.name}: not a DAWproject file (no project.xml inside)") from e
        if info.file_size > MAX_XML:
            raise SystemExit(f"{self.path.name}: project.xml is too big to read ({info.file_size // 2**20} MB)")
        try:
            with self.zip.open(info) as fh:                   # the size in the zip's header can lie: cap the read
                raw = fh.read(MAX_XML + 1)
        except ZIP_MEMBER_ERRORS as e:                        # project.xml itself is the project: nothing to import
            raise SystemExit(f"{self.path.name}: project.xml is damaged inside the zip ({e})") from e
        if len(raw) > MAX_XML:
            raise SystemExit(f"{self.path.name}: project.xml unpacks to more than {MAX_XML >> 20} MB")
        try:                                                  # a DTD or entities are refused inside the parser
            self.root = A.parse_xml(raw, MAX_ELEMENTS)        # (any encoding), and so are too many elements
        except A.XMLRefused as e:
            raise SystemExit(f"{self.path.name}: project.xml is refused: {e}") from e
        except ET.ParseError as e:
            raise SystemExit(f"{self.path.name}: project.xml is damaged ({e})") from e
        self.unpacked, self.nclips = 0, 0
        import shutil
        try:
            free = shutil.disk_usage(self.media).free
        except OSError:
            free = MAX_MEDIA_TOTAL
        self.media_budget = min(MAX_MEDIA_TOTAL, int(free * 0.4))

    def file(self, el):
        """A FileReference -> a real path (files inside the zip are extracted into the media folder)."""
        if el is None or not el.get("path"):
            return None
        p = el.get("path")
        if _b(el.get("external")):                  # a file outside the zip (the writer only takes it from inside
            q = Path(p)                             # the project's folder, unless audio from outside is allowed)
            return q if q.is_absolute() else (self.path.parent / q)
        name = zip_name(p)
        if name is None:
            self.not_carried.append(f"a file inside the project with a name that is not a plain zip path "
                                    f"({A.legal(p)[:80]!r}): left out")
            return None
        dest = self.media / name
        if dest.resolve() != self.media.resolve() and self.media.resolve() not in dest.resolve().parents:
            return None
        if dest.exists():
            return dest
        info = None
        for member in (name, name.replace("/", "\\")):  # a zip made on Windows can store backslash member names
            try:
                info = self.zip.getinfo(member)
                break
            except KeyError:
                continue
        if info is None:
            return dest                             # not in the zip: a path that is not there, named in the report
        shown = A.legal(name)[:80]
        if info.file_size > MAX_MEDIA:
            self.not_carried.append(f"{shown}: unpacks to more than {MAX_MEDIA >> 30} GB; left out")
            return None
        if info.file_size > RATIO_FLOOR and info.file_size > MAX_RATIO * max(1, info.compress_size):
            self.not_carried.append(f"{shown}: unpacks to {info.file_size // max(1, info.compress_size)}x its packed "
                                    f"size (digital silence, or not real audio); left out")
            return None
        total_after = self.unpacked + info.file_size
        if total_after > RATIO_FLOOR and total_after > MAX_RATIO * max(1, self.packed + info.compress_size):
            self.not_carried.append(f"{shown}: the audio unpacked so far is more than {MAX_RATIO}x its packed size "
                                    f"(digital silence, or not real audio); left out")
            return None
        if total_after > self.media_budget:
            self.not_carried.append(f"{shown}: the project's audio would unpack to more than "
                                    f"{self.media_budget / 2**30:.1f} GB (the disk's room for it); left out")
            return None
        dest.parent.mkdir(parents=True, exist_ok=True)
        total = 0
        try:
            with self.zip.open(info) as src, open(dest, "wb") as out:
                first = True
                while True:
                    blk = src.read(1 << 20)
                    if not blk:
                        break
                    total += len(blk)
                    if total > info.file_size or total > MAX_MEDIA:     # the zip's header lied: stop at its word
                        raise ValueError("more than its zip entry says")
                    out.write(blk)
                    if first:                           # not audio: stop before unpacking the rest
                        out.flush()
                        first = False
                        if A.audio_container(dest) is None:
                            raise ValueError("not an audio file")
        except ValueError as e:
            dest.unlink(missing_ok=True)
            self.not_carried.append(f"{shown}: inside the project but {e}; left out")
            return None
        except ZIP_MEMBER_ERRORS as e:              # one damaged audio file: leave it out, import the rest
            dest.unlink(missing_ok=True)
            self.not_carried.append(f"{shown}: inside the project but damaged in the zip "
                                    f"({type(e).__name__}: {str(e)[:120]}); left out")
            return None
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
        self.unpacked += total
        self.packed += info.compress_size
        return dest

    # ---- time
    def secs_after(self, x, u, at):
        """`x` in unit `u` from beat `at` on -> seconds (a length or an offset inside a clip, at the clip's tempo)."""
        return x if u == "seconds" else self.tempo.seconds(at + x) - self.tempo.seconds(at)

    def beats_after(self, x, u, at):
        """`x` in unit `u` from beat `at` on -> beats."""
        return x if u == "beats" else self.beats(self.tempo.seconds(at) + x, "seconds") - at

    def secs(self, t, unit):
        return self.tempo.seconds(t) if unit == "beats" else t

    def beats(self, t, unit):
        if unit == "beats":
            return t
        lo, hi = 0.0, max(1.0, t * 8)                 # seconds -> beats on the tempo map
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if self.tempo.seconds(mid) < t else (lo, mid)
        return (lo + hi) / 2

    # ---- read
    def read(self):
        self.open()
        r = self.root
        app = r.find("Application")
        daw = f"{app.get('name')} {app.get('version') or ''}".strip() if app is not None else "DAWproject"
        tr = r.find("Transport")
        bpm = _f(tr.find("Tempo").get("value"), 120.0) if tr is not None and tr.find("Tempo") is not None else 120.0
        bpm = _tempo(bpm, 120.0)                                 # a 0, negative or NaN tempo would divide by zero
        ts = tr.find("TimeSignature") if tr is not None else None
        num, den = (_whole(ts.get("numerator"), 4), _whole(ts.get("denominator"), 4)) if ts is not None else (4, 4)
        num = num if 1 <= num <= 99 else 4
        den = den if den in (1, 2, 4, 8, 16, 32, 64) else 4
        arr = r.find("Arrangement")
        pts = self.tempo_points(arr, bpm)
        self.tempo = A.Tempo(bpm, pts)
        if arr is not None and arr.find("TimeSignatureAutomation") is not None and \
                len(arr.find("TimeSignatureAutomation").findall("TimeSignaturePoint")) > 1:
            self.not_carried.append("time signature changes (the first one is used)")

        # structure: tracks, channels, buses
        self.tracks, self.by_track, self.by_channel = [], {}, {}
        master = None
        st = r.find("Structure")
        for el in (list(st) if st is not None else []):
            if el.tag == "Track":
                self.track(el, None)
            elif el.tag == "Channel":
                if el.get("role") == "master" and master is None:
                    master = el
                else:
                    self.channel_bus(el, el.get("name") or "Bus")
        for t in self.tracks:
            if t["el"].find("Channel") is not None and t["el"].find("Channel").get("role") == "master" and master is None:
                master = t["el"].find("Channel")
        self.tracks = [t for t in self.tracks if t["channel_el"] is not master]
        master_id = master.get("id") if master is not None else None
        for t in self.tracks:
            ch = t["channel_el"]
            dest = ch.get("destination") if ch is not None else None
            if dest and dest != master_id and dest in self.by_channel and self.by_channel[dest] is not t:
                t["output"] = self.by_channel[dest]["key"]
            elif t.get("parent") is not None and t["parent"]["kind"] == "bus" and not dest:
                t["output"] = t["parent"]["key"]
            for s in (ch.findall("Sends/Send") if ch is not None else []):
                b = self.by_channel.get(s.get("destination"))
                en = s.find("Enable")
                if en is not None and not _b(en.get("value"), True):
                    self.skip("switched-off send(s)")
                    continue
                if b is None or b is t:
                    self.skip("send(s) to a channel that is not a bus here")
                    continue
                send_dict = dict(bus=b["key"], gain=_gain(s.find("Volume")), pre=s.get("type") == "pre")
                vol_el = s.find("Volume")
                if vol_el is not None and vol_el.get("id"):
                    self.param_targets[vol_el.get("id")] = (t, "send", vol_el, send_dict)
                t.setdefault("sends", []).append(send_dict)

        if arr is not None and arr.find("Lanes") is not None:
            self.lanes(arr.find("Lanes"), "beats", None)
        markers = []
        if arr is not None:
            mk = arr.find("Markers")
            unit = (mk.get("timeUnit") if mk is not None else None) or "beats"
            for m in (mk.findall("Marker") if mk is not None else []):
                markers.append(dict(name=m.get("name") or "marker", time=self.secs(_f(m.get("time")), unit)))
        if r.find("Scenes") is not None and len(r.find("Scenes")):
            self.not_carried.append(f"{len(r.find('Scenes'))} scene(s) of clip slots (only the arrangement is carried)")
        for w in self.warped:
            self.not_carried.append(w)
        for what, n in self.skipped.items():
            self.not_carried.append(f"{n} {what}: not carried")
        master_plugins = []
        if master is not None:
            mplugs, mnotes = channel_devices(master)
            master_plugins = [x for x in mplugs if isinstance(x, dict)]
            mopaque = [x for x in mplugs if isinstance(x, str)]
            if mopaque:
                self.not_carried.append("the master's devices: " + ", ".join(mopaque))
            for mn in mnotes:
                self.not_carried.append(f"Master: {mn}")
        if self.shaped_auto:
            self.not_carried.append(f"{self.shaped_auto} held or curved automation segment(s): written as close linear runs")
        self.not_carried += ["opaque plug-in and instrument settings (built-in Equalizer, Compressor, Limiter and "
                             "NoiseGate are carried; other devices are listed)",
                             "automation of plug-in parameters and MIDI controllers"]
        out = []
        for t in self.tracks:
            t.pop("el", None)
            t.pop("channel_el", None)
            t.pop("parent", None)
            if t["kind"] == "bus" or t["regions"] or t["midi"] or t["kind"] in ("audio", "midi"):
                out.append(t)
        mv = _gain(master.find("Volume")) if master is not None else 1.0
        return dict(name=self.path.stem, source=self.path, daw=f"{daw} (DAWproject)", rate=None, bpm=bpm, tempo=[],
                    tempo_points=pts, num=num, den=den, markers=markers, tracks=out, not_carried=self.not_carried,
                    warnings=[], master_volume=mv, master_plugins=master_plugins, media_dir=self.media)

    def tempo_points(self, arr, bpm):
        ta = arr.find("TempoAutomation") if arr is not None else None
        if ta is None:
            return [(0.0, bpm)]
        unit = ta.get("timeUnit") or "beats"
        raw = sorted(((_f(p.get("time")), _tempo(_f(p.get("value"), bpm), bpm), p.get("interpolation") or "hold")
                      for p in ta.findall("RealPoint") if math.isfinite(_f(p.get("time"), math.nan))),
                     key=lambda x: x[0])               # a point with no finite time is left out; a bad tempo holds
        if unit == "seconds":                       # seconds on a map we are making: walk it at the held tempos
            beat, out, last_t, last_v = 0.0, [], 0.0, bpm
            for t, v, i in raw:
                beat += (t - last_t) * last_v / 60.0
                out.append((beat, v, i))
                last_t, last_v = t, v
            raw = out
        pts = []
        for k, (b, v, interp) in enumerate(raw):
            if not pts:
                pts.append((max(0.0, b), v))
                continue
            prev_interp = raw[k - 1][2]
            if prev_interp == "linear":
                pts.append((b, v))                       # a straight line from the last point
            else:
                pts.append((b, pts[-1][1]))              # hold, then step
                pts.append((b, v))
        if not pts:
            pts = [(0.0, bpm)]
        if pts[0][0] > 0:
            pts.insert(0, (0.0, pts[0][1]))
        return pts

    def _register_channel_params(self, ch, track):
        if ch is None:
            return
        for tag, kind in (("Volume", "volume"), ("Pan", "pan"), ("Mute", "mute")):
            el = ch.find(tag)
            if el is not None and el.get("id"):
                self.param_targets[el.get("id")] = (track, kind, el, None)

    def channel_bus(self, ch, name):
        self.budget.add(tracks=1)
        plugs, dnotes = channel_devices(ch)
        t = dict(name=name, kind="bus", volume=_gain(ch.find("Volume")), pan=_pan(ch.find("Pan")),
                 muted=_b(ch.find("Mute").get("value")) if ch.find("Mute") is not None else False,
                 solo=_b(ch.get("solo")), regions=[], midi=[], notes=dnotes, plugins=plugs, el=ch, channel_el=ch,
                 key=f"k{len(self.tracks)}")
        self._register_channel_params(ch, t)
        self.tracks.append(t)
        if ch.get("id"):
            self.by_channel[ch.get("id")] = t
        return t

    def track(self, el, parent):
        ch = el.find("Channel")
        kinds = (el.get("contentType") or "").replace(",", " ").split()
        name = el.get("name") or "Track"
        if kinds and set(kinds) <= {"video"}:                # a video track: nothing of it is carried
            self.skip("video track(s)")
            return dict(kind="video")
        if "tracks" in kinds or (ch is not None and ch.get("role") in ("submix", "effect")):
            kind = "bus"
        elif "notes" in kinds:
            kind = "midi"
        else:
            kind = "audio"
        self.budget.add(tracks=1)
        plugs, dnotes = channel_devices(ch)
        t = dict(name=name, kind=kind, rgba=_colour(el.get("color")), regions=[], midi=[], notes=dnotes,
                 plugins=plugs, el=el, channel_el=ch, parent=parent, key=f"k{len(self.tracks)}-{id(el)}")
        if ch is not None:
            t.update(volume=_gain(ch.find("Volume")), pan=_pan(ch.find("Pan")), solo=_b(ch.get("solo")),
                     muted=_b(ch.find("Mute").get("value")) if ch.find("Mute") is not None else False)
            if ch.get("role") == "vca":
                t["notes"].append("a VCA in the source: made a bus here; its control of other faders is not carried")
            if ch.get("id"):
                self.by_channel[ch.get("id")] = t
            self._register_channel_params(ch, t)
        if kind == "bus" and ch is None:                  # a folder that does nothing to the sound: no bus
            t["kind"] = "folder"
        self.tracks.append(t)
        if el.get("id"):
            self.by_track[el.get("id")] = t
        for kid in el.findall("Track"):
            k = self.track(kid, t if t["kind"] == "bus" else parent)
            if t["kind"] == "folder" and k.get("kind") != "video":
                k["group"] = name
        if t["kind"] == "folder":
            self.tracks.remove(t)
        return t

    def lanes(self, el, unit, track):
        unit = el.get("timeUnit") or unit
        if el.get("track") and el.get("track") not in self.by_track:
            self.skip("clip(s) on a track that is not in the project (or a video track)", len(el.findall(".//Clip")))
            return
        track = self.by_track.get(el.get("track"), track)
        for kid in el:
            if kid.tag == "Lanes":
                self.lanes(kid, unit, track)
            elif kid.tag == "Clips" and track is None:
                self.skip("clip(s) on a track that is not in the project (or a video track)", len(kid.findall("Clip")))
            elif kid.tag == "Clips" and track is not None:
                cu = kid.get("timeUnit") or unit              # a timeline may name its own unit
                for c in kid.findall("Clip"):
                    self.clip(c, cu, track, 0.0, 0.0, None)
            elif kid.tag == "Points":
                self._points(kid, unit, track)

    def _param_value(self, raw_v, kind, el):
        if kind == "pan":
            unit = (el.get("unit") or "normalized") if el is not None else "normalized"
            if unit == "normalized":
                return max(-1.0, min(1.0, raw_v * 2 - 1))
            if unit == "percent":
                return max(-1.0, min(1.0, raw_v / 100.0))
            lo = _f(el.get("min"), -1.0) if el is not None else -1.0
            hi = _f(el.get("max"), 1.0) if el is not None else 1.0
            return max(-1.0, min(1.0, (raw_v - lo) / (hi - lo) * 2 - 1)) if hi > lo else 0.0
        unit = (el.get("unit") or "linear") if el is not None else "linear"
        if unit == "decibel":
            return max(0.0, min(2.0, 10 ** (raw_v / 20.0)))
        if unit == "normalized":
            lo = _f(el.get("min"), 0.0) if el is not None else 0.0
            hi = _f(el.get("max"), 2.0) if el is not None else 2.0
            return max(0.0, min(2.0, lo + raw_v * (hi - lo)))
        return max(0.0, min(2.0, raw_v))

    def _points(self, el, unit, track):
        tgt = el.find("Target")
        pid = tgt.get("parameter") if tgt is not None else None
        if pid and pid in self.param_targets:
            target_tr, kind, param_el, send_dict = self.param_targets[pid]
            pu = el.get("timeUnit") or unit
            if kind == "mute":
                pts = []
                for pt in el.findall("BoolPoint"):
                    pts.append((self.secs(_f(pt.get("time")), pu), _b(pt.get("value"))))
                if not pts:
                    for pt in el.findall("RealPoint"):
                        pts.append((self.secs(_f(pt.get("time")), pu), _f(pt.get("value")) >= 0.5))
                if pts:
                    pts.sort(key=lambda x: x[0])
                    target_tr.setdefault("automation", {})["mute"] = pts
                return
            raw = []
            for pt in el.findall("RealPoint"):
                t = self.secs(_f(pt.get("time")), pu)
                v = self._param_value(_f(pt.get("value")), kind, param_el)
                interp = (pt.get("interpolation") or "linear").lower()
                raw.append((t, v, interp))
            if not raw:
                return
            raw.sort(key=lambda x: x[0])
            out = [(raw[0][0], raw[0][1])]
            for (t0, v0, i0), (t1, v1, _) in zip(raw, raw[1:]):
                if t1 <= t0:
                    out.append((t1, v1))
                    continue
                if i0 == "linear":
                    out.append((t1, v1))
                elif i0 == "hold":
                    self.shaped_auto += 1
                    if t1 - t0 > 2e-4:
                        out.append((t1 - 1e-4, v0))
                    out.append((t1, v1))
                else:
                    self.shaped_auto += 1
                    out.append((t1, v1))
            if kind == "send" and send_dict is not None:
                send_dict["automation"] = out
            else:
                target_tr.setdefault("automation", {})[kind] = out
            return
        if track is not None:
            what = tgt.get("expression") or "a parameter" if tgt is not None else "a parameter"
            note = f"automation of {what} (not carried)"
            if note not in track["notes"]:
                track["notes"].append(note)

    def clip(self, c, unit, track, offset, content0, window, muted=False, depth=0):
        """One Clip. `offset`: where (in `unit`) the parent's content timeline sits; `window`: the parent's visible
        part [start, end) of that timeline in `unit`, or None; `muted`: a clip around it is switched off."""
        self.nclips += 1
        if self.nclips > MAX_CLIPS:
            raise SystemExit(f"{self.path.name}: has more than {MAX_CLIPS} clips, more than an import carries")
        if depth > MAX_DEPTH:
            raise SystemExit(f"{self.path.name}: clips nested more than {MAX_DEPTH} deep")
        t0 = _f(c.get("time"))
        cu = c.get("contentTimeUnit") or unit
        ps = _f(c.get("playStart"), 0.0)
        dur = c.get("duration")
        dur = _f(dur) if dur is not None else max(0.0, _f(c.get("playStop"), ps) - ps)
        start, end = offset + t0 - content0, offset + t0 - content0 + dur
        if window is not None:
            start, end = max(start, window[0]), min(end, window[1])
        if end <= start:
            self.skip("clip(s) of zero length, or wholly outside the clip around them")
            return
        name = c.get("name") or ""
        muted = muted or not _b(c.get("enable"), True)
        fu = c.get("fadeTimeUnit") or unit
        fade_in, fade_out = _f(c.get("fadeInTime")), _f(c.get("fadeOutTime"))
        ls, le = c.get("loopStart"), c.get("loopEnd")
        loop = (_f(ls), _f(le)) if ls is not None and le is not None and _f(le) > _f(ls) else None
        for content in c:
            if content.tag in ("Clips",):
                # inner clips sit on this clip's content timeline; the visible part is this clip's window
                if cu != unit:
                    self.warped.append(f"{track['name']} / {name or 'clip'}: clips inside a clip on another time "
                                       f"unit: placed approximately")
                for inner in content.findall("Clip"):
                    self.clip(inner, content.get("timeUnit") or unit, track, start - (ps if cu == unit else 0.0), 0.0,
                              (start, end), muted, depth + 1)
            elif content.tag == "Notes":
                self.notes(content, track, start, end, unit, cu, ps, loop, name, muted)
            elif content.tag in ("Audio", "Warps"):
                self.audio(content, track, start, end, unit, cu, ps, loop, name, muted,
                           self.secs_len(fade_in, fu, start, unit), self.secs_len(fade_out, fu, end, unit, back=True))
            elif content.tag not in ("Clips", "Notes", "Audio", "Warps", "Lanes"):
                self.skip(f"clip(s) holding {content.tag} content (not audio or notes)")
            elif content.tag == "Lanes":                 # only this clip's own lanes: never a walk of every clip below
                for sub, su in self.lane_clips(content, unit):
                    self.clip(sub, su, track, start - ps, 0.0, (start, end), muted, depth + 1)

    def lane_clips(self, el, unit, depth=0):
        """The Clip elements of a Lanes inside a clip ([Lanes/]Clips/Clip), with their time unit."""
        if depth > MAX_DEPTH:
            raise SystemExit(f"{self.path.name}: lanes nested more than {MAX_DEPTH} deep")
        unit = el.get("timeUnit") or unit
        for kid in el:
            if kid.tag == "Lanes":
                yield from self.lane_clips(kid, unit, depth + 1)
            elif kid.tag == "Clips":
                for c in kid.findall("Clip"):
                    yield c, kid.get("timeUnit") or unit

    def secs_len(self, L, u, at, unit, back=False):
        if L <= 0:
            return 0.0
        if u == "seconds":
            return L
        a = self.beats(self.secs(at, unit), "seconds")
        return abs(self.tempo.seconds(a + (-L if back else L)) - self.tempo.seconds(a))

    def passes(self, start, end, ps, loop, short=None):
        """The pieces of a clip's visible part: [(timeline start, timeline end, content start)]. Everything is on one
        scale (seconds for audio, beats for notes): the callers convert first. A loop shorter than `short` is
        played once (the report says so)."""
        if loop is None:
            return [(start, end, ps)]
        ls, le = loop
        if short is not None and le - ls < short:
            self.not_carried.append("a looped clip shorter than 50 ms: placed once, not repeated")
            return [(start, min(end, start + max(0.0, le - ps)), ps)]
        out, t, c = [], start, ps
        while t < end - 1e-9 and len(out) < MAX_UNROLL:
            if c >= le:
                c = ls + (c - le) % (le - ls)
            piece = min(end - t, le - c)
            out.append((t, t + piece, c))
            t, c = t + piece, ls
        if t < end - 1e-9:
            self.not_carried.append(f"a looped clip with more than {MAX_UNROLL} passes: only the first {MAX_UNROLL} are "
                                    f"placed")
        return out

    def _note_points(self, el, unit):
        """Yield (Points element, timeUnit) nested inside a <Note> (directly or inside <Lanes>)."""
        for kid in el:
            if kid.tag == "Points":
                yield kid, kid.get("timeUnit") or unit
            elif kid.tag == "Lanes":
                yield from self._note_points(kid, kid.get("timeUnit") or unit)

    def _note_expr(self, n, at_beat, nu):
        """Read note-level <Points> timelines on a <Note> -> (dict for live_mpe, clamped_bend_count, other_lists,
        lists in a unit not read)."""
        mine, clamped, other, odd_unit = {}, 0, 0, 0
        for pts_el, pu in self._note_points(n, nu):
            tgt = pts_el.find("Target")
            expr_name = tgt.get("expression") if tgt is not None else None
            if not expr_name:
                continue
            kind = {"pressure": LM.PRESSURE, "timbre": LM.SLIDE, "pitchBend": LM.BEND}.get(expr_name)
            if kind is None:
                other += 1
                continue
            if pts_el.get("unit") not in (None, "semitones" if kind == LM.BEND else "normalized"):
                odd_unit += 1
                continue
            pts = []
            for pt in pts_el.findall("RealPoint"):
                t, v = _f(pt.get("time"), None), _f(pt.get("value"), None)
                if t is None or v is None or not (math.isfinite(t) and math.isfinite(v)) or t < 0:
                    continue
                dt = self.beats_after(t, pu, at_beat)
                if kind == LM.BEND:
                    if v < -LM.BEND_RANGE or v > LM.BEND_RANGE:
                        clamped += 1
                        v = max(-float(LM.BEND_RANGE), min(float(LM.BEND_RANGE), v))
                    val = v / LM.BEND_RANGE * 8192.0
                else:
                    val = max(0.0, min(1.0, v)) * 127.0
                pts.append((dt, val))
            if pts:
                mine[kind] = sorted(pts)
        return mine, clamped, other, odd_unit

    def notes(self, el, track, start, end, unit, cu, ps, loop, name, muted):
        """MIDI notes, all in beats: the clip's place on its timeline, and the loop and the notes on its content
        timeline (in the content's own unit, converted at the clip's place)."""
        sb, eb = self.beats(self.secs(start, unit), "seconds"), self.beats(self.secs(end, unit), "seconds")
        nu = el.get("timeUnit") or cu
        cb = lambda x, u: self.beats_after(x, u, sb)               # noqa: E731  content -> beats from the clip
        notes, expr, clamped, other, odd_unit = [], {}, 0, 0, 0
        for idx, n in enumerate(el.findall("Note")):
            t, d = _f(n.get("time")), _f(n.get("duration"))
            tb = cb(t, nu)
            ch = max(0, min(15, int(_f(n.get("channel"), 0))))
            nid = str(idx)
            mine, cl, oth, odd = self._note_expr(n, sb + tb, nu)
            clamped += cl
            other += oth
            odd_unit += odd
            if mine:
                expr[nid] = mine
            notes.append((tb, cb(t + d, nu) - tb, int(_f(n.get("key"))), _f(n.get("vel"), 0.8), ch, nid))
        loop_b = (cb(loop[0], cu), cb(loop[1], cu)) if loop else None
        out, emitted = [], []
        self.budget.add(regions=1)
        for a, b, c in self.passes(sb, eb, cb(ps, cu), loop_b, short=1e-3):
            before = len(out)
            for t, d, k, v, ch, nid in notes:
                if c <= t < c + (b - a):
                    pos = a - sb + t - c
                    dur = min(d, (b - a) - (t - c))
                    vel = v * 127 if v <= 1.0 else v
                    out.append((pos, dur, k, vel))
                    emitted.append((pos, dur, k, vel, ch, nid))
            self.budget.add(notes=len(out) - before)            # counted pass by pass: stops before it grows
        reg = dict(name=name or track["name"], position=sb, length=eb - sb, notes=out, muted=muted)
        has_expr = any(nid in expr for _, _, _, _, _, nid in emitted)
        if has_expr:
            ev, facts = LM.events([(a, d, k, v, nid) for a, d, k, v, _, nid in emitted], expr)
            reg["smf"] = LM.smf(ev, eb - sb)
            reg["expressive"] = True
            track["mpe"] = True
            line = (f"{name or track['name']}: {facts['with_expression']} of {facts['notes']} note(s) with per-note "
                    f"expression carried as MPE (channels 2 to 16)")
            if facts["shared"]:
                line += f"; {facts['shared']} note(s) had to share a channel (more than 15 sounding at once)"
            if clamped:
                line += f"; {clamped} pitch bend point(s) past +/-{LM.BEND_RANGE} semitones clamped"
        else:
            line = None
            if any(ch != 0 for _, _, _, _, ch, _ in emitted):
                reg["smf"] = _channels_smf([(a, d, k, v, ch) for a, d, k, v, ch, _ in emitted], eb - sb)
                reg["expressive"] = False
        if other or odd_unit:                               # said even when nothing else in the clip was carried
            line = (line + "; " if line else f"{name or track['name']}: ")
            parts = []
            if other:
                parts.append(f"{other} other per-note expression list(s) left out")
            if odd_unit:
                parts.append(f"{odd_unit} per-note list(s) in a unit this reader does not convert left out (pitch "
                             f"bend is read in semitones, pressure and timbre as 0 to 1)")
            line += "; ".join(parts)
        if line:
            track["notes"].append(line)
        track["midi"].append(reg)

    def audio(self, el, track, start, end, unit, cu, ps, loop, name, muted, fade_in, fade_out):
        """Audio, all in seconds: the clip's place, its content (playStart, loop, warps) converted at the clip's
        place, so a tempo change before the clip changes nothing inside it."""
        audio = el if el.tag == "Audio" else el.find("Audio")
        f = self.file(audio.find("File")) if audio is not None else None
        sa, se = self.secs(start, unit), self.secs(end, unit)
        at = self.beats(sa, "seconds")
        cs = lambda x, u: self.secs_after(x, u, at)                # noqa: E731  content -> seconds from the clip
        to_file = lambda c: c                                      # noqa: E731  content seconds -> seconds in the file
        warp_xy = None
        if el.tag == "Warps":
            warps = sorted(((_f(w.get("time")), _f(w.get("contentTime"))) for w in el.findall("Warp")))
            wu, wcu = el.get("timeUnit") or cu, el.get("contentTimeUnit") or "seconds"
            if len(warps) >= 2:
                xs = [cs(t, wu) for t, _ in warps]
                ys = [cs(ct, wcu) for _, ct in warps]
                k = (ys[-1] - ys[0]) / (xs[-1] - xs[0]) if xs[-1] > xs[0] else 1.0
                bent = any(abs((ys[i] - ys[0]) - k * (xs[i] - xs[0])) > 0.002 for i in range(len(xs)))
                if bent:
                    warp_xy = list(zip(xs, ys))
                    self.warped.append(f"{track['name']} / {name or (f.name if f else 'clip')}: warp markers that bend "
                                       f"the timing: plays unstretched; a warp map proposal is stored only if its segments are valid (a line below says when not)")
                elif abs(k - 1.0) > 1e-4:
                    self.warped.append(f"{track['name']} / {name or (f.name if f else 'clip')}: plays at x{k:.4f} "
                                       f"speed in the source: placed at its own speed (re-stretch it here)")
                x0, y0 = xs[0], ys[0]
                to_file = lambda c: y0 + (c - x0) * k               # noqa: E731
            cu = wu
        loop_s = (cs(loop[0], cu), cs(loop[1], cu)) if loop else None
        pieces = self.passes(sa, se, cs(ps, cu), loop_s, short=MIN_PASS)
        self.budget.add(regions=len(pieces))                    # counted before they are built
        for a, b, c in pieces:
            reg = dict(name=name or (f.stem if f else "clip"), file=f, position=a,
                       start=max(0.0, to_file(c)), length=b - a, muted=muted,
                       fade_in=fade_in if a == sa else 0.0, fade_out=fade_out if b == se else 0.0)
            if warp_xy:
                reg["warp"] = [(y, a + (x - c)) for x, y in warp_xy]
            track["regions"].append(reg)


def _channels_smf(notes, length_beats):
    """notes [(beat, length, key, velocity, ch)] -> a format-0 SMF keeping each note's MIDI channel."""
    ev = []
    for b, d, k, vel, ch in notes:
        on = int(round(b * LM.TICKS))
        off = max(on + 1, int(round((b + max(d, 1e-3)) * LM.TICKS)))
        ev.append((on, 1, bytes((0x90 | (ch & 0x0F), k & 0x7F, max(1, min(127, int(round(vel))))))))
        ev.append((off, 0, bytes((0x80 | (ch & 0x0F), k & 0x7F, 64))))
    ev.sort(key=lambda x: (x[0], x[1]))
    return LM.smf([(t, m) for t, _, m in ev], length_beats)


def zip_name(p):
    """A FileReference path inside the zip -> the zip member name, or None when it is not a plain relative zip path
    (a drive, a leading backslash, '.', '..' or an empty part): on Windows such a name would escape the folder.
    Backslashes between parts (a project written on Windows) are read as folder separators."""
    if not p or p.startswith("\\") or ":" in p:          # a root or a share (\\server, \\Windows) or a drive
        return None
    p = p.replace("\\", "/")                                 # a project written on Windows: audio\take.wav
    parts = PurePosixPath(p.lstrip("/")).parts
    if not parts or any(x in ("", ".", "..") for x in parts):
        return None
    return "/".join(parts)


def read(path, media_dir=None):
    path = Path(path).expanduser().resolve()
    media = Path(media_dir) if media_dir else Path(tempfile.mkdtemp(prefix="hypnomix-dawproject-"))
    media.mkdir(parents=True, exist_ok=True)
    return Reader(path, media).read()
