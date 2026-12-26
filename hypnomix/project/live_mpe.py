"""Per-note expression in a Live set's MIDI clip -> MPE in a standard MIDI file.

A Live clip keeps each note's pressure, slide and pitch bend as lists of points on the note itself, with no MIDI
channel. A MIDI file has no such thing: MPE gives every sounding note a channel of its own instead. So each note is
given a member channel of the lower zone (2 to 16; the one that has been free longest), and its points become channel
pressure, CC 74 and pitch bend on that channel:

    CC="-1"   pressure, 0 to 127
    CC="74"   slide, 0 to 127
    CC="-2"   pitch bend, -8192 to 8191 over 48 semitones each way (the MPE default range)

Live draws a line between two points, so the line is sampled every STEP ticks and each value then holds (the session
stores them as Discrete). The curve shape between two points is not read: a curved segment plays as a straight line.
Read from a set saved by Live 12.4 for pressure and slide; the pitch bend scale follows the format as documented by
others and has only been checked with a made-up clip.
"""
import math

from hypnomix.core import netpath

TICKS = 1920                     # ticks per beat, as the session's MIDI files use
STEP = 48                        # a point every 1/40 beat along a moving line (12.5 ms at 120 BPM)
MEMBERS = tuple(range(1, 16))    # the lower zone's member channels, 0-based
BEND_RANGE = 48
PRESSURE, SLIDE, BEND = "-1", "74", "-2"
NEUTRAL = {PRESSURE: 0, SLIDE: 64, BEND: 0}
MAX_POINTS = 2000000
MAX_OFFSET = 1e6                 # beats after its note-on: a point later than this is damage, and is left out
LIMITS = {PRESSURE: (0.0, 127.0), SLIDE: (0.0, 127.0), BEND: (-8192.0, 8191.0)}
MAX_SAMPLES = 2000000            # values one clip's lines may be sampled into
SEG_MAX = 4096                   # samples along one line between two points; a longer line is sampled more widely
MAX_DELTA = 0x0FFFFFFF           # the longest time between two events a MIDI file can hold (four bytes)


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def clip_expression(c):
    """A MidiClip element -> {note id: {kind: [(beats after the note starts, value)]}}; kinds "-1", "74", "-2".
    Other controller numbers are counted under "other" and left out."""
    out, other, total = {}, 0, 0
    for lst in c.findall("./Notes/PerNoteEventStore/EventLists/PerNoteEventList"):
        kind, nid = lst.get("CC"), lst.get("NoteId")
        if kind not in NEUTRAL:
            other += 1
            continue
        pts = []
        for e in lst.findall("./Events/PerNoteEvent"):
            t, v = _f(e.get("TimeOffset")), _f(e.get("Value"))
            if t is None or v is None or t < 0 or t > MAX_OFFSET:
                continue
            pts.append((t, max(LIMITS[kind][0], min(LIMITS[kind][1], v))))
            total += 1
            if total > MAX_POINTS:
                raise ValueError(f"a MIDI clip holds more than {MAX_POINTS} per-note points, so it is not read")
        if pts and nid is not None:
            out.setdefault(nid, {})[kind] = sorted(pts, key=lambda q: q[0])     # two points at one time keep their order
    return out, other


def _value(kind, v):
    if kind == BEND:
        return max(0, min(16383, 8192 + int(round(v))))
    return max(0, min(127, int(round(v))))


def _msg(kind, ch, val):
    if kind == BEND:
        return bytes((0xE0 | ch, val & 0x7F, val >> 7))
    if kind == PRESSURE:
        return bytes((0xD0 | ch, val))
    return bytes((0xB0 | ch, 74, val))


def _line(kind, pts, on, off, budget=None):
    """Points [(beats after the note-on, value)] -> [(tick, value)] from the note-on up to its end: the value at the
    note-on first (the first point's, if the list starts later; the last one's, when several sit on the note-on),
    then the line between points sampled every STEP ticks (more widely along a line longer than SEG_MAX samples),
    values that repeat left out. `budget` is a one-item list of the samples still allowed: past it, ValueError."""
    tk = [(on + int(round(t * TICKS)), v) for t, v in pts]
    out = [(on, _value(kind, tk[0][1]))]

    def put(t, val):
        if t <= on or t == out[-1][0]:                  # the same moment: the later value is the one that stays
            out[-1] = (out[-1][0], val)
            if len(out) > 1 and out[-2][1] == val:
                out.pop()
        elif val != out[-1][1]:
            out.append((t, val))

    def spend(n):
        if budget is not None:
            budget[0] -= n
            if budget[0] < 0:
                raise ValueError(f"its per-note lines come to more than {MAX_SAMPLES:,} values")

    for (t0, v0), (t1, v1) in zip(tk, tk[1:]):
        if t0 >= off:
            break
        end = min(t1, off)
        a, b = _value(kind, v0), _value(kind, v1)
        if a != b and end - t0 > STEP:                  # a line that holds one value needs no samples
            step = STEP if (end - t0) // STEP <= SEG_MAX else -(-(end - t0) // SEG_MAX)
            spend((end - t0) // step)
            t = t0 + step
            while t < end:
                put(t, _value(kind, v0 + (v1 - v0) * (t - t0) / (t1 - t0)))
                t += step
        if t1 < off:
            spend(1)
            put(t1, b)
    return out


def _crowded(spans):
    """More notes sounding at one moment than there are member channels? A note that ends where another starts
    is not sounding with it."""
    marks = sorted([(on, 1) for on, _ in spans] + [(off, -1) for _, off in spans])
    n = peak = 0
    for _, d in marks:
        n += d
        peak = max(peak, n)
    return peak > len(MEMBERS)


def _outlived(placed):
    """The notes whose channel still has another note sounding when they end (a shared channel): their values must
    not go back to neutral there, or the note still held would lose its own."""
    import bisect
    by_ch, out = {}, set()
    for i, (ch, on, off) in enumerate(placed):
        by_ch.setdefault(ch, []).append((on, off, i))
    for rows in by_ch.values():
        rows.sort()
        ons, top, tops = [r[0] for r in rows], -1, []
        for r in rows:
            top = max(top, r[1])
            tops.append(top)                            # the latest end among the notes that start up to here
        for on, off, i in rows:
            k = bisect.bisect_left(ons, off)            # notes that start before this one ends
            if k and tops[k - 1] > off:
                out.add(i)
    return out


def events(notes, expr):
    """notes [(beat, length, key, velocity, note id)] and clip_expression's dict -> ([(tick, bytes)] in file order,
    facts). One member channel per note. When more than 15 notes sound at once, the notes with no expression of
    their own all go on the last member channel (they only ever need the neutral values: facts["pooled"]), and a
    note that still finds no free channel takes the one whose note ends soonest and shares its values
    (facts["shared"]). On a shared channel the values go back to neutral only when its last note ends."""
    rows = []
    for b, d, key, vel, nid in sorted(notes, key=lambda n: (n[0], n[2])):
        on = int(round(b * TICKS))
        rows.append((on, max(on + 1, int(round((b + max(d, 1e-3)) * TICKS))), key, vel, expr.get(nid, {})))
    pool = MEMBERS[-1] if _crowded([r[:2] for r in rows]) and any(not r[4] for r in rows) else None
    members = [ch for ch in MEMBERS if ch != pool]
    free_at = {ch: -1 for ch in members}            # the tick each channel's last note ended
    placed, shared, pooled, with_expr = [], 0, 0, 0
    for on, off, key, vel, mine in rows:
        if pool is not None and not mine:
            ch = pool
            pooled += 1
        else:
            idle = [c for c in members if free_at[c] <= on]
            if idle:
                ch = min(idle, key=lambda c: (free_at[c], c))
            else:
                ch = min(members, key=lambda c: (free_at[c], c))
                shared += 1
            free_at[ch] = max(free_at[ch], off)
        placed.append((ch, on, off))
        with_expr += bool(mine)
    held, budget, raw_ev = _outlived(placed), [MAX_SAMPLES], []
    for i, ((on, off, key, vel, mine), (ch, _, _)) in enumerate(zip(rows, placed)):
        for kind in (BEND, SLIDE, PRESSURE):
            pts = _line(kind, mine[kind], on, off, budget) if mine.get(kind) else [(on, _value(kind, NEUTRAL[kind]))]
            raw_ev.append((on, 2, _msg(kind, ch, pts[0][1]), None))
            raw_ev += [(t, 4, _msg(kind, ch, v), None) for t, v in pts[1:]]
            if i not in held:
                raw_ev.append((off, 1, _msg(kind, ch, _value(kind, NEUTRAL[kind])), None))
        raw_ev.append((on, 3, bytes((0x90 | ch, key & 0x7F, max(1, min(127, int(round(vel)))))), ("on", ch, key & 0x7F, i)))
        raw_ev.append((off, 0, bytes((0x80 | ch, key & 0x7F, 64)), ("off", ch, key & 0x7F, i)))
    raw_ev.sort(key=lambda x: (x[0], x[1]))         # at one tick: note-off, back to neutral, starting values, note-on
    active_notes, staged, seq = {}, [], 0
    for t, kind_ord, m, tag in raw_ev:
        if tag is None:
            staged.append((t, kind_ord, seq, m))
            seq += 1
            continue
        op, ch, pitch, nidx = tag
        ck = (ch, pitch)
        if op == "on":
            if ck in active_notes:
                prev_on, _ = active_notes[ck]
                early = max(prev_on, t - 1)
                staged.append((early, 3 if early == t else 0, seq, bytes((0x80 | ch, pitch, 64))))
                seq += 1
            active_notes[ck] = (t, nidx)
            staged.append((t, 3, seq, m))
            seq += 1
        else:
            if active_notes.get(ck, (None, None))[1] == nidx:
                del active_notes[ck]
                staged.append((t, 0, seq, m))
                seq += 1
    staged.sort(key=lambda x: (x[0], x[1], x[2]))
    ev = [(t, m) for t, _, _, m in staged]
    return ev, dict(shared=shared, pooled=pooled, with_expression=with_expr, notes=len(notes))


def is_encrypted_aifc(path):
    """True when `path` is an AIFC container using proprietary 'able' compression."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(256)
    except OSError:
        return False
    return len(head) >= 16 and head[:4] == b"FORM" and head[8:12] == b"AIFC" and b"able" in head[12:]


def decode_readable_sample(path):
    """Verify `path` is genuinely decodable audio (not 'able'-encrypted AIFC or corrupt) and return
    `(stereo_or_mono_f32_2d, native_sr)` at the file's native sample rate, or `(None, None)`."""
    import os
    import shutil
    import subprocess
    import sys
    import tempfile
    import wave
    from pathlib import Path
    import numpy as np

    p = Path(path)
    try:
        if not p.is_file() or is_encrypted_aifc(p):
            return None, None
    except OSError:
        return None, None

    try:
        import soundfile as sf
        info = sf.info(str(p))
        if info.frames > 0 and info.samplerate > 0 and info.channels > 0:
            data, sr = sf.read(str(p), dtype="float32", always_2d=True)
            if len(data) > 0 and sr > 0:
                return (data[:, :2] if data.shape[1] > 2 else data), int(sr)
    except Exception:
        pass

    try:
        with wave.open(str(p), "rb") as wf:
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            sr = wf.getframerate()
            nf = wf.getnframes()
            if ch > 0 and sr > 0 and nf > 0 and sw in (1, 2, 3, 4):
                raw = wf.readframes(nf)
                if sw == 1:
                    arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
                elif sw == 2:
                    arr = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
                elif sw == 4:
                    arr = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
                else:
                    b3 = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
                    i32 = (b3[:, 0].astype(np.int32) | (b3[:, 1].astype(np.int32) << 8)
                           | (b3[:, 2].astype(np.int8).astype(np.int32) << 16))
                    arr = i32.astype(np.float32) / 8388608.0
                n_ok = len(arr) // ch
                if n_ok > 0:
                    arr = arr[: n_ok * ch].reshape(n_ok, ch)
                    return (arr[:, :2] if ch > 2 else arr), int(sr)
    except Exception:
        pass

    if sys.platform == "darwin" and Path("/usr/bin/afconvert").is_file():
        tmp_wav = None
        try:
            import soundfile as sf
            fd, tmp_name = tempfile.mkstemp(suffix=".wav", prefix="hx-af-")
            os.close(fd)
            tmp_wav = Path(tmp_name)
            subprocess.run(
                ["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEF32", str(p), str(tmp_wav)],
                check=True, capture_output=True, timeout=15,
            )
            data, sr = sf.read(str(tmp_wav), dtype="float32", always_2d=True)
            if len(data) > 0 and sr > 0:
                return (data[:, :2] if data.shape[1] > 2 else data), int(sr)
        except Exception:
            pass
        finally:
            if tmp_wav is not None:
                try:
                    tmp_wav.unlink(missing_ok=True)
                except OSError:
                    pass

    ff = shutil.which("ffmpeg")
    if ff:
        tmp_wav = None
        try:
            import soundfile as sf
            fd, tmp_name = tempfile.mkstemp(suffix=".wav", prefix="hx-ff-")
            os.close(fd)
            tmp_wav = Path(tmp_name)
            subprocess.run(
                [ff, "-nostdin", "-y", "-v", "error", "-i", str(p), "-t", "30", "-c:a", "pcm_f32le", str(tmp_wav)],
                check=True, capture_output=True, timeout=20,
            )
            data, sr = sf.read(str(tmp_wav), dtype="float32", always_2d=True)
            if len(data) > 0 and sr > 0:
                return (data[:, :2] if data.shape[1] > 2 else data), int(sr)
        except Exception:
            pass
        finally:
            if tmp_wav is not None:
                try:
                    tmp_wav.unlink(missing_ok=True)
                except OSError:
                    pass

    return None, None


def resolve_sample_path(abs_p, rel_p, als_dir=None):
    """Search project dir, `Path`, `RelativePath`, User Library, Core Library, and Factory Packs.
    Returns `(path, readable_data_2d, native_sr)` when a readable sample is found, else `(fallback_path, None, None)`."""
    import os
    from pathlib import Path
    from hypnomix.project import drum_kit as DK

    abs_far = netpath.elsewhere(abs_p, als_dir)
    rel_far = netpath.elsewhere(rel_p, als_dir)
    if abs_far:
        abs_p = str(netpath.local(abs_p, als_dir)) if als_dir is not None else ""
    if rel_far:
        rel_p = netpath.local(rel_p, als_dir).name if als_dir is not None else ""
    cands = []
    norm_abs = (abs_p or "").replace("\\", "/").strip()
    norm_rel = (rel_p or "").replace("\\", "/").strip()
    if als_dir is not None:
        cands.extend(DK._local_pad_candidates(als_dir, norm_abs, norm_rel))
    if norm_abs:
        cands.append(Path(abs_p))
        for marker in ("/Music/Ableton/", "/Documents/Ableton/"):
            if marker in norm_abs:
                tail = norm_abs.split(marker, 1)[1]
                cands.append(Path.home() / "Music" / "Ableton" / tail)
                up = os.environ.get("USERPROFILE")
                if up:
                    cands.append(Path(up) / "Documents" / "Ableton" / tail)
    fname = Path(norm_rel or norm_abs).name
    for root in DK._library_roots(str(Path.home()), os.environ.get("USERPROFILE", "")):
        if norm_rel and not rel_far and not norm_rel.startswith("/"):
            cands.append(root / norm_rel)
            if norm_rel.startswith("Samples/"):
                cands.append(root / "Samples" / norm_rel[len("Samples/"):])
            else:
                cands.append(root / "Samples" / norm_rel)
        if fname:
            for sub in ("Samples/Drums", "Samples/One Shots", "Samples"):
                d = root / sub
                if d.is_dir():
                    direct = d / fname
                    if direct.is_file():
                        cands.append(direct)

    seen = set()
    first_existing = None
    for cand in cands:
        if netpath.elsewhere(cand, als_dir):                     # another computer is never asked
            continue
        try:
            key = str(cand)
            if key in seen:
                continue
            seen.add(key)
            if not cand.is_file():
                continue
            if first_existing is None:
                first_existing = cand
            data, sr = decode_readable_sample(cand)
            if data is not None and sr:
                return cand, data, sr
        except OSError:
            continue
    return first_existing, None, None


def slice_isolated_stem_hits(stem_path, timeline_notes, target_keys=None):
    """Slice clean isolated single-note drum hits from a rendered stem audio file for `target_keys`.
    `timeline_notes`: `[(start_s, end_s, key, vel), ...]` across the arrangement.
    Returns `{midi_note: (stereo_f32, sr)}` for every key that had a clean non-overlapping hit with real audio."""
    import numpy as np

    if not stem_path or not timeline_notes:
        return {}
    if target_keys is None:
        target_keys = {int(n[2]) for n in timeline_notes}
    if not target_keys:
        return {}
    data, sr = decode_readable_sample(stem_path)
    if data is None or not sr or len(data) < 64:
        return {}
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    stem_dur = len(data) / float(sr)

    valid = sorted(
        [(float(t0), float(t1), int(k), float(v)) for t0, t1, k, v in timeline_notes if 0.0 <= t0 < stem_dur - 0.04],
        key=lambda x: (x[0], x[2]),
    )
    if not valid:
        return {}
    onsets = [n[0] for n in valid]
    want = set(int(k) for k in target_keys)
    best = {}

    for idx, (t0, _t1, key, vel) in enumerate(valid):
        if key not in want:
            continue
        # Check if any other note starts nearly simultaneously (within 25 ms before or 55 ms after)
        simultaneous = False
        prev_onset = 0.0
        next_onset = stem_dur
        for j, (ot0, ot1, okey, _ovel) in enumerate(valid):
            if j == idx:
                continue
            if abs(ot0 - t0) < 0.025 and okey != key:
                simultaneous = True
                break
            if ot0 < t0:
                prev_onset = max(prev_onset, ot0)
                if okey != key and ot1 > t0 + 0.015 and (t0 - ot0) < 0.12:
                    simultaneous = True
                    break
            elif ot0 > t0:
                next_onset = min(next_onset, ot0)
                break
        if simultaneous:
            continue
        gap_after = min(1.5, next_onset - t0 - 0.005)
        gap_before = t0 - prev_onset if idx > 0 else 1.0
        if gap_after < 0.06 or gap_before < 0.05:
            continue
        s0 = max(0, int(round((t0 - 0.002) * sr)))
        s1 = min(len(data), int(round((t0 + gap_after) * sr)))
        if s1 - s0 < int(0.05 * sr):
            continue
        probe = data[s0: min(s1, s0 + int(0.20 * sr))]
        peak = float(np.max(np.abs(probe))) if len(probe) else 0.0
        if peak < 0.004:
            continue
        score = min(gap_after, 0.6) * (0.5 + 0.5 * (vel / 127.0)) * min(peak, 0.8)
        if key not in best or score > best[key][0]:
            best[key] = (score, s0, s1, vel, peak)

    sliced = {}
    for key, (_score, s0, s1, vel, peak) in best.items():
        seg = data[s0:s1].copy()
        fi_n = min(len(seg) // 4, max(4, int(round(0.002 * sr))))
        fo_n = min(len(seg) // 3, max(8, int(round(0.008 * sr))))
        if fi_n > 1:
            seg[:fi_n, :] *= np.linspace(0.0, 1.0, fi_n, dtype=np.float32)[:, None]
        if fo_n > 1:
            seg[-fo_n:, :] *= np.linspace(1.0, 0.0, fo_n, dtype=np.float32)[:, None]
        # Gently normalize soft velocity hits toward full-velocity reference without clipping
        if 20.0 <= vel < 110.0 and peak > 0.01:
            scale = min(2.0, 100.0 / max(vel, 40.0))
            if peak * scale > 0.94:
                scale = 0.94 / peak
            seg *= scale
        sliced[key] = (np.clip(seg, -1.0, 1.0).astype(np.float32), int(sr))
    return sliced


def _extra_pad_opcodes(track_el):
    """Extract additional Simpler parameters (`hold_ms`, `vel_track`) keyed by MIDI note from `track_el`."""
    from hypnomix.project import drum_kit as DK
    out = {}
    if track_el is None:
        return out
    dg = track_el.find(".//DrumGroupDevice")
    if dg is None:
        return out
    for br in dg.findall("./Branches/DrumBranch"):
        rec = br.find("./BranchInfo/ReceivingNote")
        if rec is None or rec.get("Value") is None:
            continue
        try:
            midi_note = 128 - int(rec.get("Value"))
        except (TypeError, ValueError):
            continue
        sampler_el = br.find(".//OriginalSimpler") or br.find(".//MultiSampler")
        if sampler_el is None:
            continue
        env_el = (sampler_el.find("./VolumeAndPan/Envelope")
                  or sampler_el.find("./AmplitudeEnvelope")
                  or sampler_el.find("./SimplerEnvelope")
                  or sampler_el.find("./VolumeAndPan/VolumeEnvelope"))
        hold_ms = max(0.0, DK._el_float(env_el, "./HoldTime", DK._el_float(env_el, "./Hold", 0.0))) if env_el is not None else 0.0
        vp = sampler_el.find("./VolumeAndPan")
        vel_raw = None
        for parent in (vp, sampler_el):
            if parent is None:
                continue
            for pth in ("./VolumeVelScale", "./VelScale", "./VelocityToVolume"):
                v = DK._el_float(parent, pth, None)
                if v is not None:
                    vel_raw = v
                    break
            if vel_raw is not None:
                break
        if vel_raw is None:
            vel_pct = 70.0
        elif vel_raw <= 1.05:
            vel_pct = max(0.0, min(100.0, vel_raw * 100.0))
        else:
            vel_pct = max(0.0, min(100.0, vel_raw))
        out[midi_note] = {"hold_ms": float(hold_ms), "vel_track": float(vel_pct)}
    return out


def build_faithful_drum_sfz(out_dir, track_name, drum_pads, als_dir=None, mpe=True, track_el=None,
                            stem_path=None, timeline_notes=None):
    """Build an SFZ drum kit (`externals/<slug>-kit.sfz` + sample WAVs in `externals/<slug>-kit/`) with:
      - Real readable samples copied into the session's kit sample folder at native sample rate,
      - Faithful SFZ opcodes (`volume`, `pan`, `transpose`, `tune`, `offset`, `end`, `ampeg_attack`,
        `ampeg_hold`, `ampeg_decay`, `ampeg_sustain`, `ampeg_release`, `cutoff`, `resonance`,
        `amp_veltrack`, and `ChokeGroup` -> `group`/`off_by`),
      - Clean isolated single-note hits sliced from `stem_path` whenever a pad's pack file is
        proprietary/'able'-encrypted or missing, falling back to warm studio synthesis only if needed.
    Returns `(kit_rel, loaded_pads, total_pads, undecodable_pads, stem_sliced_pads)` or `None`."""
    import re
    import shutil
    from pathlib import Path
    import numpy as np
    import soundfile as sf
    from hypnomix.app import daw_sounds
    from hypnomix.project import drum_kit as DK

    if not drum_pads:
        return None

    slug = re.sub(r"[^a-z0-9]+", "-", str(track_name or "drum-rack").lower()).strip("-") or "drum-rack"
    kit_dir_name = f"{slug}-kit"
    kit_rel = f"externals/{kit_dir_name}.sfz"
    wav_dir = Path(out_dir) / "externals" / kit_dir_name
    wav_dir.mkdir(parents=True, exist_ok=True)
    kit_style = "dusty" if re.search(r"(fly|allee|swing|chop|lofi|vinyl|dust|vintage|soul|neo)", str(track_name or ""), re.I) else "clean"
    extra_ops = _extra_pad_opcodes(track_el)

    # First pass: inspect which pads have genuinely readable samples vs need stem slicing / synth fallback
    pad_items = []
    need_slice_keys = []
    for item in sorted(drum_pads, key=lambda x: x[0]):
        if len(item) >= 5 and isinstance(item[4], dict):
            midi_note, abs_p, rel_p, label, meta = item[0], item[1], item[2], item[3], dict(item[4])
        else:
            midi_note, abs_p, rel_p, label = item[:4]
            meta = {}
        if midi_note in extra_ops:
            meta.setdefault("hold_ms", extra_ops[midi_note]["hold_ms"])
            meta.setdefault("vel_track", extra_ops[midi_note]["vel_track"])
        parts = meta.get("parts") or [{
            "abs_p": abs_p, "rel_p": rel_p, "name": label,
            "vel_lo": 1, "vel_hi": 127,
            "sample_start": meta.get("sample_start"), "sample_end": meta.get("sample_end"),
            "target_frames": meta.get("target_frames"),
            "gain": meta.get("gain", 1.0), "pan": meta.get("pan", 0.0),
        }]
        resolved_parts = []
        any_unreadable = bool(meta.get("synth_pad"))
        if not meta.get("synth_pad"):
            for part in parts:
                rpath, rdata, rsr = resolve_sample_path(part.get("abs_p", ""), part.get("rel_p", ""), als_dir=als_dir)
                resolved_parts.append((part, rpath, rdata, rsr))
                if rdata is None:
                    any_unreadable = True
        if any_unreadable:
            need_slice_keys.append(midi_note)
        pad_items.append((midi_note, abs_p, rel_p, label, meta, resolved_parts, any_unreadable))

    sliced_hits = slice_isolated_stem_hits(stem_path, timeline_notes, need_slice_keys) if need_slice_keys and stem_path else {}

    used_wavs = set()

    def _unique_wav(midi_note, part_idx, stem_text):
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem_text or f"pad{midi_note}").strip("_") or f"pad{midi_note}"
        base = f"{midi_note:03d}-{part_idx}-{safe[:32]}" if part_idx > 0 else f"{midi_note:03d}-{safe[:36]}"
        cand = f"{base}.wav"
        i = 2
        while cand.lower() in used_wavs:
            cand = f"{base}-{i}.wav"
            i += 1
        used_wavs.add(cand.lower())
        return cand

    def _fmt_opcodes(sample_rel, midi_note, vlo, vhi, vol_db, pan_pct, semi_int, cents_int,
                     offset_f, end_f, meta, grp):
        att_s = max(0.0, float(meta.get("attack_ms", 0.0) or 0.0)) / 1000.0
        hold_s = max(0.0, float(meta.get("hold_ms", 0.0) or 0.0)) / 1000.0
        dec_s = max(0.0, float(meta.get("decay_ms", 0.0) or 0.0)) / 1000.0
        sus_raw = meta.get("sustain_lvl")
        sus_pct = max(0.0, min(100.0, (1.0 if sus_raw is None else float(sus_raw)) * 100.0))
        rel_s = max(0.005, float(meta.get("release_ms", 50.0) if meta.get("release_ms") is not None else 50.0) / 1000.0)
        vel_trk = max(0.0, min(100.0, float(meta.get("vel_track", 100.0) if meta.get("vel_track") is not None else 100.0)))
        if meta.get("filter_on"):
            cutoff = max(20.0, min(20000.0, float(meta.get("filter_freq", 20000.0))))
            res_db = max(0.0, min(24.0, float(meta.get("filter_res", 0.0)) * 24.0))
        else:
            cutoff = 20000.0
            res_db = 0.0
        ops = [
            f"<region> sample={sample_rel}",
            f"key={midi_note}",
            f"lovel={vlo}",
            f"hivel={vhi}",
            f"volume={vol_db:.2f}",
            f"pan={pan_pct:.1f}",
            f"transpose={semi_int}",
            f"tune={cents_int}",
            f"offset={max(0, int(offset_f))}",
            f"end={max(0, int(end_f))}",
            f"ampeg_attack={att_s:.4f}",
            f"ampeg_hold={hold_s:.4f}",
            f"ampeg_decay={dec_s:.4f}",
            f"ampeg_sustain={sus_pct:.1f}",
            f"ampeg_release={rel_s:.4f}",
            f"cutoff={cutoff:.1f}",
            f"resonance={res_db:.2f}",
            f"amp_veltrack={vel_trk:.1f}",
        ]
        if grp > 0:
            ops.append(f"group={grp} off_by={grp} off_mode=fast")
        return " ".join(ops)

    regions = []
    loaded_pads = 0
    undecodable_pads = 0
    stem_sliced_pads = 0

    for midi_note, abs_p, rel_p, label, meta, resolved_parts, any_unreadable in pad_items:
        raw_semi = float(meta.get("transpose_semi", 0.0) or 0.0)
        raw_cents = float(meta.get("transpose_cents", 0.0) or 0.0)
        total_cents = raw_semi * 100.0 + raw_cents
        semi_int = int(round(total_cents / 100.0))
        cents_int = int(round(total_cents - semi_int * 100.0))
        choke = max(0, min(16, int(meta.get("choke_group", 0) or 0)))
        low_lbl = str(label or "").lower()
        default_grp = choke if choke > 0 else (17 if (midi_note in (42, 44, 46) or re.search(r"hi-?hat|\bhat\b|\bhh\b", low_lbl)) else 0)

        if any_unreadable:
            undecodable_pads += 1

        if not meta.get("synth_pad") and resolved_parts and all(rdata is not None for _, _, rdata, _ in resolved_parts):
            pad_ok = False
            for p_idx, (part, rpath, rdata, rsr) in enumerate(resolved_parts):
                y_out = rdata
                has_fx = bool(meta.get("pad_fx") or meta.get("bit_12"))
                ss = part.get("sample_start")
                se = part.get("sample_end")
                n_frames = len(y_out)
                off_f = max(0, min(n_frames - 1, int(ss or 0))) if ss is not None else 0
                end_f = max(off_f, min(n_frames - 1, int(se) - 1)) if (se is not None and int(se) > 0) else (n_frames - 1)
                if has_fx:
                    cropped = y_out[off_f: end_f + 1].copy()
                    fx_meta = dict(meta, filter_on=False, attack_ms=0.0, decay_ms=0.0, sustain_lvl=1.0)
                    y_out = DK._apply_pad_fx_stereo(cropped, rsr, fx_meta)
                    off_f, end_f = 0, max(0, len(y_out) - 1)
                wav_name = _unique_wav(midi_note, p_idx, str(part.get("name") or label or (rpath.stem if rpath else f"pad{midi_note}")))
                sf.write(str(wav_dir / wav_name), y_out, int(rsr), subtype="PCM_24")
                vlo = max(1, min(127, int(part.get("vel_lo", 1) or 1)))
                vhi = max(1, min(127, int(part.get("vel_hi", 127) or 127)))
                if vlo > vhi:
                    vlo, vhi = vhi, vlo
                vol_db = DK._sfz_volume_db(part.get("gain", 1.0))
                pan_pct = min(1.0, max(-1.0, float(part.get("pan", 0.0)))) * 100.0
                p_low = (low_lbl + " " + str(part.get("name") or "") + " " + (rpath.stem.lower() if rpath else "")).lower()
                grp = choke if choke > 0 else (17 if (midi_note in (42, 44, 46) or re.search(r"hi-?hat|\bhat\b|\bhh\b", p_low)) else 0)
                regions.append(_fmt_opcodes(
                    f"{kit_dir_name}/{wav_name}", midi_note, vlo, vhi, vol_db, pan_pct,
                    semi_int, cents_int, off_f, end_f, meta, grp,
                ))
                pad_ok = True
            if pad_ok:
                loaded_pads += 1
            continue

        # Pad had undecodable/'able'/missing sample or synth device: prefer isolated hit sliced from stem WAV!
        if midi_note in sliced_hits:
            y_slice, slice_sr = sliced_hits[midi_note]
            wav_name = _unique_wav(midi_note, 0, f"{label or f'pad{midi_note}'}_stem")
            sf.write(str(wav_dir / wav_name), y_slice, int(slice_sr), subtype="PCM_24")
            slice_meta = dict(meta, filter_on=False, attack_ms=0.0, hold_ms=0.0, decay_ms=0.0, sustain_lvl=1.0)
            regions.append(_fmt_opcodes(
                f"{kit_dir_name}/{wav_name}", midi_note, 1, 127, 0.0, 0.0,
                0, 0, 0, max(0, len(y_slice) - 1), slice_meta, default_grp,
            ))
            loaded_pads += 1
            stem_sliced_pads += 1
            continue

        # Final fallback: studio synthesis with per-pad FX
        semi_total = raw_semi + raw_cents / 100.0
        hint_lbl = str(label or "") + (" " + Path(abs_p or rel_p).stem if (abs_p or rel_p) else "")
        y_st = DK._synth_pad_stereo_f32(daw_sounds, hint_lbl, midi_note, semi=semi_total, kit_style=kit_style, meta=meta)
        if y_st is None or len(y_st) < 32:
            continue
        y_st = DK._apply_pad_fx_stereo(y_st, daw_sounds.SR, meta)
        wav_name = _unique_wav(midi_note, 0, label or f"pad{midi_note}")
        sf.write(str(wav_dir / wav_name), y_st, daw_sounds.SR, subtype="PCM_24")
        vol_db = DK._sfz_volume_db(meta.get("gain", 1.0))
        pan_pct = min(1.0, max(-1.0, float(meta.get("pan", 0.0)))) * 100.0
        synth_meta = dict(meta, filter_on=False)
        regions.append(_fmt_opcodes(
            f"{kit_dir_name}/{wav_name}", midi_note, 1, 127, vol_db, pan_pct,
            0, 0, 0, max(0, len(y_st) - 1), synth_meta, default_grp,
        ))
        loaded_pads += 1

    if loaded_pads == 0:
        shutil.rmtree(wav_dir, ignore_errors=True)
        return None

    lines = [
        "// Generated by HypnoDAW Drum Sampler Importer",
        "<global>",
        "loop_mode=one_shot",
        f"bend_up={4800 if mpe else 200}",
        f"bend_down={-4800 if mpe else -200}",
        "amp_veltrack=100",
    ]
    if mpe:
        lines.extend([
            "fil_type=lpf_2p",
            "cutoff=16000",
            "cutoff_cc74=9600",
            "cutoff_chanaft=2400",
            "amplitude_oncc11=100",
        ])
    lines.append("")
    lines.extend(regions)
    lines.append("")

    sfz_dest = Path(out_dir) / kit_rel
    sfz_dest.parent.mkdir(parents=True, exist_ok=True)
    sfz_dest.write_text("\n".join(lines), encoding="utf-8")
    return kit_rel, loaded_pads, len(drum_pads), undecodable_pads, stem_sliced_pads


def _vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.insert(0, (n & 0x7F) | 0x80)
        n >>= 7
    return bytes(out)


def smf(ev, length_beats):
    """The events as a format-0 file. ValueError when a gap is longer than a MIDI file can hold."""
    parts, last = [], 0
    end = max(ev[-1][0] if ev else 0, int(round(length_beats * TICKS)))
    for t, m in list(ev) + [(end, b"\xff\x2f\x00")]:
        if t - last > MAX_DELTA:
            raise ValueError(f"it has a gap of more than {MAX_DELTA // TICKS:,} beats, which a MIDI file cannot hold")
        parts.append(_vlq(t - last) + m)
        last = t
    data = b"".join(parts)
    return b"MThd" + (6).to_bytes(4, "big") + (0).to_bytes(2, "big") + (1).to_bytes(2, "big") + \
        TICKS.to_bytes(2, "big") + b"MTrk" + len(data).to_bytes(4, "big") + data
